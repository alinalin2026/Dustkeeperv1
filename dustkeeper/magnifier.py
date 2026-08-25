from __future__ import annotations

import math
import re
import statistics
from collections import defaultdict
from typing import Any

from .economics import analyse
from .models import MethodSummary, RewardEvent


POSITIVE_WORDS = {
    "reward": 10,
    "keeper": 12,
    "bounty": 12,
    "executor": 8,
    "executionfee": 10,
    "gascompensation": 10,
    "settle": 6,
    "finalize": 6,
    "expire": 5,
    "cancel": 3,
    "liquidate": 8,
    "harvest": 5,
    "poke": 6,
    "msg.sender": 5,
}

# Functions where the caller receives money they deposited themselves --
# unwrapping WETH, exiting a vault, redeeming a position -- pass the same
# money-first filter as a caller reward: the contract sends native currency
# to whoever called it. The two are opposite in meaning. A fixed bounty pays
# roughly the same amount every time; a self-service withdrawal pays back
# whatever that caller happened to put in, so payout size varies with the
# caller rather than the mechanism. High variance on a withdrawal-shaped
# name is the signature of "give me my own money back," not a bounty.
SELF_SERVICE_WORDS = ("withdraw", "unwrap", "redeem", "exit", "unstake")
SELF_SERVICE_CV_THRESHOLD = 0.5

ACCESS_WORDS = (
    "onlyowner",
    "onlyrole",
    "whitelist",
    "authorized",
    "authorised",
    "keeperonly",
    "onlykeeper",
)


def _int(value: Any) -> int:
    if value in (None, ""):
        return 0
    return int(value)


def _function_context(source: str, function_name: str) -> str:
    """Return a small source window around a Solidity function definition when possible.

    Scoring an entire contract gives unrelated functions credit for a reward keyword elsewhere,
    so V1 deliberately prefers local context. If the named function is not found, only the
    function name itself is scored.
    """
    bare = function_name.split("(", 1)[0].strip()
    if not source or not bare:
        return function_name
    match = re.search(rf"\bfunction\s+{re.escape(bare)}\b", source, flags=re.IGNORECASE)
    if not match:
        return function_name
    start = max(0, match.start() - 250)
    end = min(len(source), match.start() + 1800)
    return source[start:end] + "\n" + function_name


def looks_self_service(function_name: str) -> bool:
    bare = function_name.split("(", 1)[0].lower()
    return any(word in bare for word in SELF_SERVICE_WORDS)


def _takes_no_arguments(group: list[RewardEvent]) -> bool:
    """True when every sample of calldata is a bare 4-byte selector.

    A function with no arguments cannot be told which job or address to pay --
    the only information it has is msg.sender. So a zero-argument function is
    self-service by construction whenever it merely looks withdrawal-shaped:
    there is no other place the payout amount could come from except a balance
    the contract already tracks against the caller. This is the pattern that
    catches CryptoPunksMarket's bare withdraw(), where variance in payout size
    can be low enough by chance to slip past a coefficient-of-variation check
    even though the mechanism is unambiguously self-service.
    """
    samples = [x.input_data for x in group if x.input_data]
    return bool(samples) and all(len(x) <= 10 for x in samples)


def reward_coefficient_of_variation(rewards: list[int]) -> float:
    """Spread of payout size relative to its mean, 0 when undefined."""
    if len(rewards) < 2:
        return 0.0
    mean = statistics.fmean(rewards)
    if mean <= 0:
        return 0.0
    return round(statistics.pstdev(rewards) / mean, 3)


def source_keyword_score(source: str, function_name: str = "") -> tuple[int, list[str]]:
    haystack = _function_context(source, function_name).lower().replace("_", "")
    score = 0
    for word, weight in POSITIVE_WORDS.items():
        if word.replace("_", "") in haystack:
            score += weight
    warnings = []
    for word in ACCESS_WORDS:
        if word in haystack:
            warnings.append(f"function context contains access-control clue: {word}")
    return min(score, 100), warnings


def find_native_caller_rewards(
    contract: str,
    normal_txs: list[dict[str, Any]],
    internal_txs: list[dict[str, Any]],
    *,
    l1_fee_known: bool = True,
) -> list[RewardEvent]:
    """Find historical transactions where the target contract sent native currency back to the outer caller.

    This is a *signal*, not proof of a permissionless bounty. Calls where the caller sent native
    currency into the contract are retained but explicitly flagged, because refunds are a common false positive.
    """
    c = contract.lower()
    internals_by_hash: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in internal_txs:
        h = str(item.get("hash", "")).lower()
        if h:
            internals_by_hash[h].append(item)

    events: list[RewardEvent] = []
    for tx in normal_txs:
        if str(tx.get("to", "")).lower() != c:
            continue
        if str(tx.get("isError", "0")) == "1":
            continue
        caller = str(tx.get("from", "")).lower()
        if not caller:
            continue
        sent_value = _int(tx.get("value"))
        reward = 0
        for internal in internals_by_hash.get(str(tx.get("hash", "")).lower(), []):
            if str(internal.get("isError", "0")) == "1":
                continue
            if str(internal.get("from", "")).lower() != c:
                continue
            if str(internal.get("to", "")).lower() != caller:
                continue
            reward += _int(internal.get("value"))
        if reward <= 0:
            continue

        gas_used = _int(tx.get("gasUsed"))
        gas_price = _int(tx.get("gasPrice"))
        gas_cost = gas_used * gas_price
        method_id = str(tx.get("methodId") or str(tx.get("input", ""))[:10] or "0x")
        events.append(
            RewardEvent(
                tx_hash=str(tx.get("hash", "")),
                block_number=_int(tx.get("blockNumber")),
                timestamp=_int(tx.get("timeStamp")),
                caller=caller,
                method_id=method_id,
                function_name=str(tx.get("functionName", "")),
                reward_wei=reward,
                gas_used=gas_used,
                gas_cost_wei=gas_cost,
                net_wei=reward - gas_cost - sent_value,
                caller_sent_native=sent_value > 0,
                input_data=str(tx.get("input") or ""),
                l1_fee_known=l1_fee_known,
            )
        )
    return events


def summarize_methods(
    events: list[RewardEvent], source: str, current_gas_price_wei: int = 0
) -> list[MethodSummary]:
    grouped: dict[str, list[RewardEvent]] = defaultdict(list)
    for event in events:
        grouped[event.method_id].append(event)

    summaries: list[MethodSummary] = []
    for selector, group in grouped.items():
        group.sort(key=lambda x: x.timestamp)
        rewards = [x.reward_wei for x in group]
        gaps = [b.timestamp - a.timestamp for a, b in zip(group, group[1:]) if b.timestamp >= a.timestamp]
        fn = next((x.function_name for x in group if x.function_name), "")
        keyword_score, warnings = source_keyword_score(source, fn)
        if any(x.caller_sent_native for x in group):
            warnings.append("some historical callers sent native currency into the contract")
        missing_l1 = any(not x.l1_fee_known for x in group)
        if missing_l1:
            warnings.append("net excludes the OP-stack L1 data fee; run with --with-l1-fee")

        cv = reward_coefficient_of_variation(rewards)
        self_service = looks_self_service(fn) and (
            cv > SELF_SERVICE_CV_THRESHOLD or _takes_no_arguments(group)
        )
        if self_service:
            warnings.append(
                "payout size varies with the caller on a withdrawal-shaped name -- "
                "likely callers withdrawing their own deposited funds, not a bounty"
            )
        summaries.append(
            MethodSummary(
                method_id=selector,
                function_name=fn,
                events=len(group),
                unique_callers=len({x.caller for x in group}),
                total_reward_wei=sum(rewards),
                median_reward_wei=int(statistics.median(rewards)),
                total_historical_net_wei=sum(x.net_wei for x in group),
                first_seen=group[0].timestamp,
                last_seen=group[-1].timestamp,
                median_gap_seconds=int(statistics.median(gaps)) if gaps else None,
                keyword_score=keyword_score,
                sample_calldata=next((x.input_data for x in group if x.input_data), ""),
                economics=analyse(group, current_gas_price_wei).to_dict(),
                reward_cv=cv,
                self_service=self_service,
                warnings=warnings,
                net_excludes_l1_data_fee=missing_l1,
            )
        )

    def rank(s: MethodSummary) -> tuple[int, int, int, float]:
        # Measured economics outrank a text heuristic. keyword_score is a guess
        # about what source code means; ramp and resurrection are computed from
        # what the contract actually paid, so they take strict precedence
        # rather than competing on the same scale. self_service is a demotion,
        # not an exclusion -- the heuristic can be wrong -- so it sorts below
        # otherwise-equal rows rather than being dropped.
        economics = s.economics or {}
        diversity = math.log10(max(1, s.unique_callers)) * 10
        history = math.log10(max(1, s.events)) * 10
        return (
            1 if economics.get("ramp") == "ramping" else 0,
            1 if economics.get("resurrection") else 0,
            0 if s.self_service else 1,
            s.keyword_score + diversity + history,
        )

    return sorted(summaries, key=rank, reverse=True)


def extract_candidate_functions_from_abi(abi_text: str, source: str) -> list[dict[str, Any]]:
    import json

    try:
        abi = json.loads(abi_text) if abi_text else []
    except json.JSONDecodeError:
        return []
    out = []
    for item in abi:
        if item.get("type") != "function":
            continue
        if item.get("stateMutability") in ("view", "pure"):
            continue
        name = str(item.get("name", ""))
        score, warnings = source_keyword_score(source, name)
        if score <= 0:
            continue
        out.append(
            {
                "name": name,
                "inputs": [x.get("type") for x in item.get("inputs", [])],
                "state_mutability": item.get("stateMutability"),
                "keyword_score": score,
                "warnings": warnings,
            }
        )
    return sorted(out, key=lambda x: x["keyword_score"], reverse=True)
