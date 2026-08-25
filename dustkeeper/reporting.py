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


TABLE_COLUMNS = [
    "chain",
    "address",
    "contract",
    "method_id",
    "function",
    "payouts",
    "unique_callers",
    "total_reward",
    "median_reward",
    "historical_net",
    "last_seen",
    "keyword_score",
    "replay",
    "alt_replay",
    "flags",
]


def _tick(value: bool | None) -> str:
    if value is None:
        return "-"
    return "yes" if value else "no"


def build_candidate_rows(
    scans: list[dict[str, Any]],
    replays_by_key: dict[tuple[str, str], dict[str, dict[str, Any]]],
    *,
    min_callers: int = 1,
    min_payouts: int = 1,
) -> list[dict[str, Any]]:
    """Flatten stored scans and replay outcomes into the V1 evidence table.

    One row per (contract, function selector) that historically paid a caller,
    annotated with whether the historical replay and the alternate-caller
    replay reproduced it locally.
    """
    rows: list[dict[str, Any]] = []
    for scan in scans:
        report = scan.get("report", {})
        chain = str(report.get("chain") or scan.get("chain") or "")
        address = str(report.get("address") or scan.get("address") or "")
        outcomes = replays_by_key.get((chain, address.lower()), {})
        for method in report.get("method_summaries", []):
            if method.get("unique_callers", 0) < min_callers:
                continue
            if method.get("events", 0) < min_payouts:
                continue
            outcome = outcomes.get(str(method.get("method_id", "")), {})
            flags = []
            if method.get("net_excludes_l1_data_fee"):
                flags.append("no-l1-fee")
            if any("access-control" in w for w in method.get("warnings", [])):
                flags.append("access-control-clue")
            if any("sent native currency into" in w for w in method.get("warnings", [])):
                flags.append("refund-like")
            rows.append(
                {
                    "chain": chain,
                    "address": address,
                    "contract": scan.get("contract_name") or report.get("contract_name") or "",
                    "method_id": method.get("method_id", ""),
                    "function": (method.get("function_name") or "").split("(")[0] or "unknown",
                    "payouts": method.get("events", 0),
                    "unique_callers": method.get("unique_callers", 0),
                    "total_reward": eth(method.get("total_reward_wei", 0)),
                    "median_reward": eth(method.get("median_reward_wei", 0)),
                    "historical_net": eth(method.get("total_historical_net_wei", 0)),
                    "last_seen": fmt_time(method.get("last_seen", 0)),
                    "keyword_score": method.get("keyword_score", 0),
                    "replay": _tick(outcome.get("original_success") if outcome else None),
                    "alt_replay": _tick(outcome.get("alt_success") if outcome else None),
                    "flags": ",".join(flags) or "-",
                }
            )

    def rank(row: dict[str, Any]) -> tuple[int, int, int, int]:
        return (
            1 if row["alt_replay"] == "yes" else 0,
            1 if row["replay"] == "yes" else 0,
            int(row["keyword_score"]),
            int(row["unique_callers"]),
        )

    return sorted(rows, key=rank, reverse=True)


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
