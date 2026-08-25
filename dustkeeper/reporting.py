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
