"""Current-state probing: is there claimable work RIGHT NOW?

Everything else in Dustkeeper measures history. History answers "did this
mechanism ever pay a caller", which is not the question that decides whether a
candidate is worth anything. Two contracts with identical, rich payout histories
differ entirely on whether any job remains unclaimed and whether the contract
still holds a balance to pay from.

Most candidates die here, cheaply, on three checks that cost two RPC calls:

1. no runtime code      -> self-destructed, nothing to call
2. zero native balance  -> nothing to pay a native reward from
3. no work signal       -> the queue is empty even if the mechanism is alive

Only survivors justify a fork replay.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any

from .abi import (
    canonical_signature,
    decode_bool,
    decode_uint,
    encode_empty_bytes_arg,
    encode_no_args,
    is_empty_return,
)
from .net import rpc

# Standard keeper entrypoints. A truthy first return word means the protocol
# itself is saying there is work available right now, which is the single
# strongest signal V1 can obtain without executing anything.
KEEPER_INTERFACES = (
    ("checkUpkeep(bytes)", "chainlink-automation", "bytes"),
    ("workable()", "keep3r", "none"),
    ("checker()", "gelato", "none"),
    ("canExec()", "generic", "none"),
    ("canExecute()", "generic", "none"),
    ("shouldExecute()", "generic", "none"),
)

# A non-zero value from one of these reads as inventory waiting to be claimed.
STRONG_STATE_WORDS = (
    "pending", "unclaimed", "claimable", "workable", "outstanding",
    "redeemable", "unsettled", "unprocessed", "due", "ready", "available",
)

# A non-zero value here is context, not evidence: a lifetime total or an array
# length says nothing about whether anything is still open.
WEAK_STATE_WORDS = (
    "count", "length", "total", "next", "queue", "jobs", "active", "size", "last",
)


@dataclass
class ProbeResult:
    chain: str
    address: str
    has_code: bool
    balance_wei: int
    keeper_hits: list[dict[str, Any]] = field(default_factory=list)
    state_reads: list[dict[str, Any]] = field(default_factory=list)
    work_signal: str = "unknown"  # yes | no | unknown
    kill_reason: str | None = None
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _call(rpc_url: str, address: str, data: str) -> str | None:
    """eth_call that treats a revert as a plain negative rather than an error."""
    try:
        return rpc(rpc_url, "eth_call", [{"to": address, "data": data}, "latest"])
    except Exception:
        return None


def _classify(name: str) -> str:
    lowered = name.lower().replace("_", "")
    if any(word in lowered for word in STRONG_STATE_WORDS):
        return "strong"
    if any(word in lowered for word in WEAK_STATE_WORDS):
        return "weak"
    return "ignore"


def candidate_state_views(abi_text: str) -> list[tuple[str, str]]:
    """Zero-argument view functions whose name suggests queue or inventory state.

    Zero-argument only: probing a function that takes a job id would require
    guessing the id, and a wrong guess produces a revert indistinguishable from
    an empty queue.
    """
    try:
        abi = json.loads(abi_text) if abi_text else []
    except json.JSONDecodeError:
        return []
    if not isinstance(abi, list):
        return []

    found: list[tuple[str, str]] = []
    for item in abi:
        if item.get("type") != "function":
            continue
        if item.get("stateMutability") not in ("view", "pure"):
            continue
        if item.get("inputs"):
            continue
        outputs = item.get("outputs") or []
        if len(outputs) != 1 or str(outputs[0].get("type", "")) not in ("uint256", "uint128", "uint64", "bool"):
            continue
        tier = _classify(str(item.get("name", "")))
        if tier == "ignore":
            continue
        found.append((canonical_signature(item), tier))
    return found


def probe_contract(
    rpc_url: str,
    chain: str,
    address: str,
    state_views: list[tuple[str, str]] | None = None,
    *,
    max_state_reads: int = 25,
) -> ProbeResult:
    """Probe one contract. `state_views` comes from candidate_state_views at scan
    time, so probing needs no Etherscan key and no second ABI fetch."""
    result = ProbeResult(chain=chain, address=address.lower(), has_code=False, balance_wei=0)

    try:
        code = rpc(rpc_url, "eth_getCode", [address, "latest"])
        result.has_code = bool(code) and code not in ("0x", "0x0")
    except Exception as exc:
        result.errors.append(f"eth_getCode: {exc}")
        return result

    if not result.has_code:
        result.kill_reason = "no runtime code at this address (self-destructed or never deployed)"
        result.work_signal = "no"
        return result

    try:
        result.balance_wei = int(rpc(rpc_url, "eth_getBalance", [address, "latest"]), 16)
    except Exception as exc:
        result.errors.append(f"eth_getBalance: {exc}")

    if result.balance_wei == 0:
        # Still probe for work: an ERC-20-funded reward is invisible to V1 but
        # a positive work signal is worth recording for V1.1.
        result.kill_reason = "zero native balance; cannot pay a native caller reward"

    for signature, family, arg_kind in KEEPER_INTERFACES:
        data = encode_empty_bytes_arg(signature) if arg_kind == "bytes" else encode_no_args(signature)
        returned = _call(rpc_url, address, data)
        if is_empty_return(returned):
            continue  # not implemented, or reverted
        flag = decode_bool(returned or "0x", 0)
        result.keeper_hits.append(
            {"signature": signature, "family": family, "work_available": bool(flag), "raw": (returned or "")[:66]}
        )

    for signature, tier in (state_views or [])[:max_state_reads]:
        returned = _call(rpc_url, address, encode_no_args(signature))
        if is_empty_return(returned):
            continue
        value = decode_uint(returned or "0x", 0)
        if value is None:
            continue
        result.state_reads.append(
            {"signature": signature, "tier": tier, "value": str(value), "nonzero": value != 0}
        )

    result.work_signal = _work_signal(result)
    return result


def _work_signal(result: ProbeResult) -> str:
    if any(hit["work_available"] for hit in result.keeper_hits):
        return "yes"
    if any(read["tier"] == "strong" and read["nonzero"] for read in result.state_reads):
        return "yes"
    if result.keeper_hits or result.state_reads:
        return "no"
    return "unknown"
