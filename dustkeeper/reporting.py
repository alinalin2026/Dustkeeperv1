from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def eth(wei: int) -> str:
    return f"{wei / 10**18:.8f}"


def fmt_time(ts: int) -> str:
    if not ts:
        return "n/a"
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def print_report(report: dict[str, Any]) -> None:
    print("\n🐀 DUSTKEEPER MAGNIFYING GLASS")
    print("=" * 68)
    print(f"Chain:         {report['chain']}")
    print(f"Contract:      {report['address']}")
    print(f"Name:          {report.get('contract_name') or 'unknown/unverified'}")
    print(f"Verified:      {'yes' if report.get('verified_source') else 'no'}")
    print(f"Txs examined:  {report['normal_transactions_examined']}")
    print(f"Internal txs:  {report['internal_transactions_examined']}")
    print(f"Caller payouts:{len(report['reward_events'])}")
    print()

    methods = report.get("method_summaries", [])
    if not methods:
        print("No historical native-currency caller-payout pattern found in this sample.")
    for i, m in enumerate(methods[:10], 1):
        fn = m.get("function_name") or "unknown selector"
        print(f"#{i} {fn}  [{m['method_id']}]")
        print(f"   payouts={m['events']} unique_callers={m['unique_callers']} keyword_score={m['keyword_score']}")
        print(f"   median_reward={eth(m['median_reward_wei'])} native")
        print(f"   last_seen={fmt_time(m['last_seen'])}")
        if m.get("warnings"):
            print(f"   caution: {'; '.join(m['warnings'][:3])}")
        print()

    cands = report.get("abi_candidates", [])
    if cands:
        print("Source/ABI reward-like functions:")
        for c in cands[:10]:
            args = ", ".join(c.get("inputs", []))
            print(f"  - {c['name']}({args}) score={c['keyword_score']}")


# Column order puts the three questions that kill a candidate first: is the
# contract alive, is it funded, and is there work right now. Payout history is
# context for those answers, not a substitute for them.
TABLE_COLUMNS = [
    "chain",
    "address",
    "contract",
    "function",
    "alive",
    "balance",
    "work_now",
    "idle_days",
    "ramp",
    "breakeven_gwei",
    "method_id",
    "payouts",
    "unique_callers",
    "total_reward",
    "median_reward",
    "historical_net",
    "keyword_score",
    "replay",
    "alt_replay",
    "flags",
]


def _tick(value: bool | None) -> str:
    if value is None:
        return "-"
    return "yes" if value else "no"


def _gwei(wei: int) -> str:
    return f"{wei / 10**9:.2f}" if wei else "-"


def _idle_days(last_seen: int, now: int | None = None) -> str:
    if not last_seen:
        return "?"
    now = now if now is not None else int(datetime.now(timezone.utc).timestamp())
    return str(max(0, (now - last_seen) // 86400))


def build_candidate_rows(
    scans: list[dict[str, Any]],
    replays_by_key: dict[tuple[str, str], dict[str, dict[str, Any]]],
    probes_by_key: dict[tuple[str, str], dict[str, Any]] | None = None,
    *,
    min_callers: int = 1,
    min_payouts: int = 1,
    only_live: bool = False,
    min_idle_days: int = 0,
    now: int | None = None,
) -> list[dict[str, Any]]:
    """Flatten stored scans, probes and replay outcomes into the V1 evidence table.

    One row per (contract, function selector) that historically paid a caller,
    annotated with current-state evidence first — alive, funded, work available
    now — and only then with the historical replay outcome.

    `only_live` drops rows that current-state probing has already killed: no
    runtime code, no balance, or an explicit empty-queue signal. Unprobed
    contracts are kept, since absence of a probe is not a negative result.

    `min_idle_days` is the abandonment filter, and it matters more than it
    looks. Seed sampling selects for contracts that were *busy* in the chosen
    era, and busy contracts are usually still busy — large, live systems whose
    balances belong to their users. A mechanism that paid a caller last week
    has a keeper; the thesis is about the ones that do not.
    """
    probes_by_key = probes_by_key or {}
    rows: list[dict[str, Any]] = []
    for scan in scans:
        report = scan.get("report", {})
        chain = str(report.get("chain") or scan.get("chain") or "")
        address = str(report.get("address") or scan.get("address") or "")
        outcomes = replays_by_key.get((chain, address.lower()), {})
        probe = probes_by_key.get((chain, address.lower()))

        if only_live and probe:
            if not probe.get("has_code") or probe.get("balance_wei", 0) == 0:
                continue
            # "precursor" means blocked on something, not consumed -- a lead.
            if probe.get("work_signal") == "no":
                continue
        for method in report.get("method_summaries", []):
            if method.get("unique_callers", 0) < min_callers:
                continue
            if method.get("events", 0) < min_payouts:
                continue
            idle = _idle_days(method.get("last_seen", 0), now)
            if min_idle_days and (idle == "?" or int(idle) < min_idle_days):
                continue
            outcome = outcomes.get(str(method.get("method_id", "")), {})
            flags = []
            if method.get("net_excludes_l1_data_fee"):
                flags.append("no-l1-fee")
            if any("access-control" in w for w in method.get("warnings", [])):
                flags.append("access-control-clue")
            if any("sent native currency into" in w for w in method.get("warnings", [])):
                flags.append("refund-like")
            if idle != "?" and int(idle) < 90:
                flags.append("still-active")
            if method.get("self_service"):
                flags.append("self-service")
            if method.get("unique_callers", 0) <= 1:
                flags.append("single-caller")
            economics = method.get("economics") or {}
            if economics.get("resurrection"):
                flags.append("resurrected")
            if economics.get("ramp") == "ramping":
                flags.append("ramping")
            if probe and probe.get("kill_reason"):
                flags.append("killed")
            if not probe:
                flags.append("unprobed")
            rows.append(
                {
                    "chain": chain,
                    "address": address,
                    "contract": scan.get("contract_name") or report.get("contract_name") or "",
                    "function": (method.get("function_name") or "").split("(")[0] or "unknown",
                    "alive": "-" if not probe else ("yes" if probe.get("has_code") else "no"),
                    "balance": "-" if not probe else eth(probe.get("balance_wei", 0)),
                    "work_now": "-" if not probe else str(probe.get("work_signal", "unknown")),
                    "idle_days": idle,
                    "ramp": (method.get("economics") or {}).get("ramp", "unknown"),
                    "breakeven_gwei": _gwei((method.get("economics") or {}).get("break_even_gas_wei", 0)),
                    "method_id": method.get("method_id", ""),
                    "payouts": method.get("events", 0),
                    "unique_callers": method.get("unique_callers", 0),
                    "total_reward": eth(method.get("total_reward_wei", 0)),
                    "median_reward": eth(method.get("median_reward_wei", 0)),
                    "historical_net": eth(method.get("total_historical_net_wei", 0)),
                    "keyword_score": method.get("keyword_score", 0),
                    "replay": _tick(outcome.get("original_success") if outcome else None),
                    "alt_replay": _tick(outcome.get("alt_success") if outcome else None),
                    "flags": ",".join(flags) or "-",
                }
            )

    def rank(row: dict[str, Any]) -> tuple[int, ...]:
        # Current-state evidence outranks history: a contract that says it has
        # work right now beats one with a decade of payouts and an empty queue.
        return (
            1 if row["work_now"] == "yes" else 0,
            1 if row["work_now"] == "precursor" else 0,
            # Waiting makes a ramping reward bigger, not the queue emptier.
            1 if "ramping" in row["flags"] else 0,
            1 if "resurrected" in row["flags"] else 0,
            # A single caller is almost always the owner withdrawing their own
            # funds, not a permissionless mechanism -- demoted, not dropped,
            # since a genuinely rare one-off bounty would look the same.
            0 if "single-caller" in row["flags"] else 1,
            0 if "self-service" in row["flags"] else 1,
            0 if row["alive"] == "no" else 1,
            1 if row["balance"] not in ("-", "0.00000000") else 0,
            1 if row["alt_replay"] == "yes" else 0,
            1 if row["replay"] == "yes" else 0,
            int(row["keyword_score"]),
            int(row["unique_callers"]),
        )

    return sorted(rows, key=rank, reverse=True)


# Any one of these means the row is explained by something other than "a
# stranger can collect this": the caller's own money, a single known address,
# a live keeper, or a mechanism probing has already found consumed/gated.
GOLD_DISQUALIFYING_FLAGS = {
    "self-service", "single-caller", "still-active", "refund-like",
    "access-control-clue", "killed",
}


def is_gold(row: dict[str, Any]) -> bool:
    """True only when a fresh wallet was empirically shown to collect real money.

    `alt_replay == "yes"` used to mean only "the call did not revert" -- a call
    can succeed and still transfer nothing, which is exactly what happens when
    old calldata no longer matches any live job. That bug is fixed at the
    source (Database.replay_outcomes), so by the time a row reaches here,
    `alt_replay == "yes"` means a real, nonzero reward actually moved to an
    address that had never touched the contract. Everything else in the table
    is a clue pointing at a candidate worth testing; this is the one thing
    the tool exists to prove, so nothing else substitutes for it.
    """
    if row.get("alt_replay") != "yes":
        return False
    flags = set(str(row.get("flags", "")).split(","))
    return not (flags & GOLD_DISQUALIFYING_FLAGS)


def render_markdown_table(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "No candidate rows. Run `dustkeeper magnify` or `dustkeeper scan-many` first."
    header = "| " + " | ".join(TABLE_COLUMNS) + " |"
    divider = "| " + " | ".join("---" for _ in TABLE_COLUMNS) + " |"
    body = ["| " + " | ".join(str(row[c]) for c in TABLE_COLUMNS) + " |" for row in rows]
    return "\n".join([header, divider, *body])


def render_csv_table(rows: list[dict[str, Any]]) -> str:
    import csv
    import io

    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=TABLE_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()
