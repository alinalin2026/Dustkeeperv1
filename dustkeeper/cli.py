from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from .chains import get_chain
from .config import load_dotenv, require_env
from .db import Database
from .doctor import BAD, render, run_checks
from .etherscan import Etherscan, EtherscanConfigError, pagination_truncated
from .keepers import new_targets, profile_keeper
from .l1fee import enrich_l1_fees
from .magnifier import extract_candidate_functions_from_abi, find_native_caller_rewards, summarize_methods
from .net import rpc
from .probe import candidate_state_views, probe_contract
from .selectors import describe
from .sampler import (
    collect_selector_activity,
    find_block_by_timestamp,
    parse_date,
    rank_keeper_shaped,
    sample_block_windows,
    unique_addresses,
)
from .reporting import (
    build_candidate_rows,
    eth,
    is_gold,
    print_report,
    render_csv_table,
    render_markdown_table,
)
from .simulator import simulate_transaction


def _scan_one(
    client: Etherscan,
    chain,
    address: str,
    *,
    max_pages: int,
    with_l1_fee: bool,
    l1_fee_limit: int,
) -> dict:
    """Fetch, analyse and package one contract. Returns the report dict."""
    source_meta, source, source_address = client.resolved_source(address)
    abi = str(source_meta.get("ImplementationABI") or source_meta.get("ABI", ""))
    normal = client.normal_transactions(address, max_pages=max_pages)
    internal = client.internal_transactions(address, max_pages=max_pages)

    rpc_url = os.getenv(chain.rpc_env, "").strip()
    # On OP-stack chains the L1 data fee is missing until receipts are fetched.
    l1_known = not chain.op_stack
    events = find_native_caller_rewards(address, normal, internal, l1_fee_known=l1_known)

    l1_notes: list[str] = []
    if chain.op_stack and with_l1_fee and events:
        if not rpc_url:
            l1_notes.append(f"--with-l1-fee needs {chain.rpc_env}; net still excludes the L1 data fee")
        else:
            enriched, errors = enrich_l1_fees(rpc_url, events, l1_fee_limit)
            l1_notes.append(f"L1 data fee applied to {enriched}/{len(events)} payout transactions")
            if len(events) > l1_fee_limit:
                l1_notes.append(f"only the first {l1_fee_limit} payouts were enriched (--l1-fee-limit)")
            l1_notes.extend(f"l1Fee lookup failed {e}" for e in errors[:5])

    current_gas = 0
    if rpc_url:
        try:
            current_gas = int(rpc(rpc_url, "eth_gasPrice"), 16)
        except Exception as exc:
            l1_notes.append(f"current gas price unavailable: {exc}")
    summaries = summarize_methods(events, source, current_gas)

    limits = [
        "V1 recognizes native-currency payouts to outer callers only.",
        "Payouts routed through an intermediary contract are not detected yet.",
        "Historical payout pattern is a clue, not proof of permissionless authorization.",
        "Only the fetched transaction-history pages were examined.",
    ]
    if pagination_truncated(max_pages):
        limits.append("Etherscan caps a paged account query at 10,000 rows; older history was not read.")
    limits.extend(l1_notes)

    report = {
        "chain": chain.slug,
        "chain_id": chain.chain_id,
        "address": address,
        "contract_name": source_meta.get("ContractName", ""),
        "verified_source": bool(source),
        "proxy": source_meta.get("Proxy", ""),
        "implementation": source_meta.get("Implementation", ""),
        "source_scored_from": source_address,
        "normal_transactions_examined": len(normal),
        "internal_transactions_examined": len(internal),
        "reward_events": [x.to_dict() for x in events],
        "method_summaries": [x.to_dict() for x in summaries],
        "abi_candidates": extract_candidate_functions_from_abi(abi, source),
        "state_view_candidates": candidate_state_views(abi),
        "last_activity_timestamp": max((int(t.get("timeStamp") or 0) for t in normal), default=0),
        "limits": limits,
    }

    if rpc_url:
        try:
            bal = rpc(rpc_url, "eth_getBalance", [address, "latest"])
            report["current_native_balance_wei"] = int(bal, 16)
        except Exception as exc:
            report["rpc_warning"] = str(exc)
    return report


def magnify(args: argparse.Namespace) -> int:
    chain = get_chain(args.chain)
    key = require_env("ETHERSCAN_API_KEY")
    client = Etherscan(key, chain.chain_id)
    address = args.address.lower()

    report = _scan_one(
        client,
        chain,
        address,
        max_pages=args.max_pages,
        with_l1_fee=args.with_l1_fee,
        l1_fee_limit=args.l1_fee_limit,
    )
    print_report(report)

    out = Path(args.output) if args.output else Path("reports") / f"{chain.slug}-{address}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    db = Database(args.database)
    scan_id = db.save_scan(chain.slug, address, str(report.get("contract_name", "")), report)
    db.close()
    print(f"Saved report: {out}")
    print(f"Saved database scan id: {scan_id}")
    return 0


def scan_many(args: argparse.Namespace) -> int:
    """Magnify a list of contracts, skipping ones already scanned, never aborting on one failure."""
    chain = get_chain(args.chain)
    key = require_env("ETHERSCAN_API_KEY")
    client = Etherscan(key, chain.chain_id)

    raw = Path(args.input).read_text(encoding="utf-8").splitlines()
    addresses: list[str] = []
    seen: set[str] = set()
    for line in raw:
        candidate = line.strip().split("#", 1)[0].strip().lower()
        if not candidate.startswith("0x") or len(candidate) != 42:
            continue
        if candidate not in seen:
            seen.add(candidate)
            addresses.append(candidate)
    if not addresses:
        print(f"No contract addresses found in {args.input}", file=sys.stderr)
        return 1

    db = Database(args.database)
    already = set() if args.force else db.scanned_addresses(chain.slug)
    reports_dir = Path("reports")
    reports_dir.mkdir(parents=True, exist_ok=True)

    scanned = skipped = failed = with_payouts = 0
    for index, address in enumerate(addresses, 1):
        if address in already:
            skipped += 1
            print(f"[{index}/{len(addresses)}] {address} already scanned, skipping", file=sys.stderr)
            continue
        try:
            report = _scan_one(
                client,
                chain,
                address,
                max_pages=args.max_pages,
                with_l1_fee=args.with_l1_fee,
                l1_fee_limit=args.l1_fee_limit,
            )
        except EtherscanConfigError as exc:
            db.close()
            print(f"\nStopping after {scanned} scanned: {exc}", file=sys.stderr)
            return 1
        except Exception as exc:
            failed += 1
            print(f"[{index}/{len(addresses)}] {address} FAILED: {exc}", file=sys.stderr)
            if failed >= args.max_failures and scanned == 0:
                db.close()
                print(
                    f"\nStopping: {failed} consecutive failures with nothing scanned. "
                    "Run `dustkeeper doctor --chain " + chain.slug + "` to check the setup.",
                    file=sys.stderr,
                )
                return 1
            continue
        methods = report.get("method_summaries", [])
        if methods:
            with_payouts += 1
        db.save_scan(chain.slug, address, str(report.get("contract_name", "")), report)
        (reports_dir / f"{chain.slug}-{address}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        scanned += 1
        top = methods[0] if methods else None
        label = f"{top.get('function_name') or top.get('method_id')}" if top else "no caller payouts"
        print(f"[{index}/{len(addresses)}] {address} {len(methods)} method(s); top: {label}", file=sys.stderr)
        if args.sleep:
            time.sleep(args.sleep)
    db.close()

    print(
        f"\nscanned={scanned} with_payouts={with_payouts} skipped={skipped} failed={failed} "
        f"total={len(addresses)}"
    )
    print("Next: dustkeeper table --chain " + chain.slug)
    return 0


def table(args: argparse.Namespace) -> int:
    """Render the V1 success-criterion evidence table from stored scans and replays."""
    db = Database(args.database)
    chain_filter = get_chain(args.chain).slug if args.chain else None
    scans = []
    replays_by_key: dict[tuple[str, str], dict] = {}
    for row in db.latest_scans(chain_filter):
        try:
            report = json.loads(row["report_json"])
        except json.JSONDecodeError:
            continue
        scans.append(
            {
                "chain": row["chain"],
                "address": row["address"],
                "contract_name": row["contract_name"],
                "report": report,
            }
        )
        replays_by_key[(row["chain"], str(row["address"]).lower())] = db.replay_outcomes(
            row["chain"], row["address"]
        )
    probes_by_key = db.latest_probes(chain_filter)
    db.close()

    rows = build_candidate_rows(
        scans,
        replays_by_key,
        probes_by_key,
        min_callers=args.min_callers,
        min_payouts=args.min_payouts,
        only_live=args.only_live,
        min_idle_days=args.min_idle_days,
    )
    if args.gold_only:
        rows = [r for r in rows if is_gold(r)]
    if args.limit:
        rows = rows[: args.limit]

    rendered = render_csv_table(rows) if args.format == "csv" else render_markdown_table(rows)
    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(rendered, encoding="utf-8")
        print(f"Wrote {len(rows)} row(s) to {args.output}")
    else:
        print(rendered)
    return 0


def _probe_and_store(db: Database, rpc_url: str, chain_slug: str, address: str, report: dict) -> dict:
    samples = [
        (str(m.get("method_id", "")), str(m.get("sample_calldata", "")))
        for m in report.get("method_summaries", [])
        if m.get("sample_calldata")
    ]
    result = probe_contract(
        rpc_url,
        chain_slug,
        address,
        [tuple(v) for v in report.get("state_view_candidates", [])],
        samples,
    ).to_dict()
    db.save_probe(result)
    return result


def _probe_line(address: str, result: dict) -> str:
    if result.get("kill_reason"):
        return f"{address} KILLED: {result['kill_reason']}"
    hits = [h["signature"] for h in result.get("keeper_hits", []) if h["work_available"]]
    hits += [r["signature"] for r in result.get("state_reads", []) if r["tier"] == "strong" and r["nonzero"]]
    blockers = [
        f"{c['method_id']}: {c['revert_reason']}"
        for c in result.get("reward_calls", [])
        if c["classification"] == "precursor"
    ]
    detail = f" via {', '.join(hits[:3])}" if hits else ""
    if blockers:
        detail += f" blocked on [{'; '.join(blockers[:2])}]"
    return f"{address} balance={eth(result.get('balance_wei', 0))} work={result.get('work_signal')}{detail}"


def sample_era(args: argparse.Namespace) -> int:
    """Find seed contracts by reading blocks from a chosen era.

    Looks for the keeper shape in raw block data — one selector, many distinct
    callers — so a starting point costs only block reads and requires knowing
    nothing in advance.
    """
    chain = get_chain(args.chain)
    upstream = require_env(chain.rpc_env)
    head = int(rpc(upstream, "eth_blockNumber"), 16)

    print(f"Resolving {args.from_date} .. {args.to_date} to block numbers", file=sys.stderr)
    start = find_block_by_timestamp(upstream, parse_date(args.from_date), head)
    end = find_block_by_timestamp(upstream, parse_date(args.to_date), head)
    if start >= end:
        raise RuntimeError("from-date must be earlier than to-date")
    print(f"Era spans blocks {start:,} .. {end:,}", file=sys.stderr)

    # Contiguous windows, not scattered blocks: repetition inside a window is
    # what separates a bot from a crowd, and a scattered sample cannot see it.
    numbers = sample_block_windows(start, end, args.windows, args.window_size)
    print(
        f"Reading {len(numbers)} blocks in {args.windows} windows of {args.window_size}",
        file=sys.stderr,
    )

    def progress(done: int, total: int, distinct: int) -> None:
        if done % 25 == 0 or done == total:
            print(f"  block {done}/{total}, {distinct:,} selector pairs seen", file=sys.stderr)

    activity = collect_selector_activity(upstream, numbers, progress=progress)
    ranked = rank_keeper_shaped(
        activity,
        min_senders=args.min_senders,
        max_senders=args.max_senders,
        min_calls_per_sender=args.min_repeat,
        drop_token_calls=not args.include_token_calls,
    )
    addresses = unique_addresses(ranked, args.limit)

    if not addresses:
        print("\nNo keeper-shaped activity in this sample. Try more --blocks or a wider era.")
        return 0

    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text("\n".join(addresses) + "\n", encoding="utf-8")

    print(f"\nSampled {len(numbers)} blocks; {len(activity):,} contract/selector pairs.")
    print(f"Top keeper-shaped candidates written to {args.output}:\n")
    for entry in ranked[: min(15, len(ranked))]:
        print(
            f"  {entry.address}  {entry.calls_per_sender:5.1f} calls/sender  "
            f"({entry.distinct_senders} senders, {entry.calls} calls)  {describe(entry.selector)}"
        )
    print(f"\nNext: dustkeeper scan-many {args.output} --chain {chain.slug} --max-pages 2")
    return 0


def doctor(args: argparse.Namespace) -> int:
    """Verify keys, connectivity and tooling before a long run wastes them."""
    chain = get_chain(args.chain)
    checks = run_checks(chain)
    print(render(checks, chain.slug))
    return 1 if any(c.status == BAD for c in checks) else 0


def trace_keepers(args: argparse.Namespace) -> int:
    """Profile the wallets that were paid, and follow them to what else they fed on.

    Every caller in a stored payout is a wallet somebody automated because it
    was profitable. Its own history names the other contracts it serviced, which
    is a far cheaper candidate source than enumerating contracts, and the
    evidence is stronger: those contracts demonstrably paid an arbitrary address.
    """
    chain = get_chain(args.chain)
    key = require_env("ETHERSCAN_API_KEY")
    client = Etherscan(key, chain.chain_id)
    db = Database(args.database)

    callers = db.callers_from_scans(chain.slug)
    if args.caller:
        wanted = args.caller.lower()
        callers = {wanted: callers.get(wanted, set())}
    if not callers:
        db.close()
        print("No payout callers stored. Run magnify or scan-many first.", file=sys.stderr)
        return 1

    already = set() if args.force else db.profiled_keepers(chain.slug)
    now = int(datetime.now(timezone.utc).timestamp())
    profiles = []
    counts = {"abandoned": 0, "migrated": 0, "active": 0, "not_keeper": 0}

    for index, (caller, serviced) in enumerate(sorted(callers.items()), 1):
        if caller in already:
            print(f"[{index}/{len(callers)}] {caller} already profiled, skipping", file=sys.stderr)
            continue
        try:
            txs = client.recent_transactions(caller, max_pages=args.max_pages)
        except Exception as exc:
            print(f"[{index}/{len(callers)}] {caller} FAILED: {exc}", file=sys.stderr)
            continue
        profile = profile_keeper(
            caller, txs, now=now, serviced=serviced,
            min_calls=args.min_calls, silence_days=args.silence_days,
        )
        profiles.append(profile)
        counts[profile.verdict] = counts.get(profile.verdict, 0) + 1
        db.save_keeper(chain.slug, profile.to_dict())
        print(
            f"[{index}/{len(callers)}] {caller} {profile.verdict}: {profile.total_calls} calls, "
            f"{profile.distinct_targets} targets, silent {profile.silent_days}d",
            file=sys.stderr,
        )
        if args.sleep:
            time.sleep(args.sleep)

    known = db.scanned_addresses(chain.slug) | {c.lower() for s in callers.values() for c in s}
    targets = new_targets(profiles, known, abandoned_only=not args.include_active)
    db.close()

    print(
        f"\nprofiled={len(profiles)} abandoned={counts['abandoned']} migrated={counts['migrated']} "
        f"active={counts['active']} not_keeper={counts['not_keeper']}"
    )
    if targets:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text("\n".join(targets) + "\n", encoding="utf-8")
        print(f"{len(targets)} new candidate contract(s) -> {args.output}")
        print(f"Next: dustkeeper scan-many {args.output} --chain {chain.slug}")
    else:
        print("No new candidate contracts found.")
    return 0


def probe(args: argparse.Namespace) -> int:
    """Ask stored candidates whether there is claimable work right now.

    This is the cheapest question that can kill a candidate outright, so it runs
    before any fork replay rather than after it.
    """
    chain = get_chain(args.chain)
    rpc_url = require_env(chain.rpc_env)
    db = Database(args.database)

    targets: list[tuple[str, dict]] = []
    for row in db.latest_scans(chain.slug):
        try:
            report = json.loads(row["report_json"])
        except json.JSONDecodeError:
            continue
        if args.address and str(row["address"]).lower() != args.address.lower():
            continue
        if args.only_with_payouts and not report.get("method_summaries"):
            continue
        targets.append((str(row["address"]), report))

    if not targets:
        db.close()
        print("No stored scans to probe. Run magnify or scan-many first.", file=sys.stderr)
        return 1

    already = set() if args.force else db.probed_addresses(chain.slug)
    alive = funded = working = precursors = killed = 0
    for index, (address, report) in enumerate(targets, 1):
        if address.lower() in already:
            print(f"[{index}/{len(targets)}] {address} already probed, skipping", file=sys.stderr)
            continue
        try:
            result = _probe_and_store(db, rpc_url, chain.slug, address, report)
        except Exception as exc:
            print(f"[{index}/{len(targets)}] {address} FAILED: {exc}", file=sys.stderr)
            continue
        if result["has_code"]:
            alive += 1
        if result["balance_wei"] > 0:
            funded += 1
        if result["work_signal"] == "yes":
            working += 1
        if result["work_signal"] == "precursor":
            precursors += 1
        if result.get("kill_reason"):
            killed += 1
        print(f"[{index}/{len(targets)}] {_probe_line(address, result)}", file=sys.stderr)
        if args.sleep:
            time.sleep(args.sleep)
    db.close()

    print(
        f"\nprobed={len(targets)} alive={alive} funded={funded} work_now={working} "
        f"precursor={precursors} killed={killed}"
    )
    print(f"Next: dustkeeper table --chain {chain.slug} --only-live")
    return 0


def replay(args: argparse.Namespace) -> int:
    chain = get_chain(args.chain)
    upstream = require_env(chain.rpc_env)
    tx = rpc(upstream, "eth_getTransactionByHash", [args.tx_hash])
    if not tx:
        raise RuntimeError("Transaction not found")
    block_number = int(tx["blockNumber"], 16)
    fork_block = block_number - 1 if args.historical else None
    if not args.historical:
        print(
            "WARNING: --historical was not passed. This replays the old calldata against "
            "TODAY's live chain state, not the moment the original transaction happened. "
            "Whatever job or round that calldata refers to has almost certainly already been "
            "consumed since then, so this will show zero regardless of whether the mechanism "
            "was ever real. Add --historical to test the actual moment it paid.",
            file=sys.stderr,
        )
    if str(tx.get("to", "")).lower() != args.address.lower():
        raise RuntimeError("Transaction target does not match the supplied contract address")

    original = simulate_transaction(upstream, tx, fork_block=fork_block, alternate_caller=False)
    result = {"original_caller_replay": original.to_dict()}
    if args.alt_caller:
        alt = simulate_transaction(upstream, tx, fork_block=fork_block, alternate_caller=True)
        result["alternate_caller_replay"] = alt.to_dict()
    print(json.dumps(result, indent=2))

    method_id = str(tx.get("input") or "0x")[:10]
    db = Database(args.database)
    replay_id = db.save_replay(chain.slug, args.address, args.tx_hash, method_id, fork_block, result)
    db.close()
    print(f"Saved database replay id: {replay_id}", file=sys.stderr)
    return 0


def discover_creations(args: argparse.Namespace) -> int:
    chain = get_chain(args.chain)
    upstream = require_env(chain.rpc_env)
    found: list[str] = []
    for number in range(args.start_block, args.end_block + 1):
        block = rpc(upstream, "eth_getBlockByNumber", [hex(number), True])
        if not block:
            continue
        for tx in block.get("transactions", []):
            if tx.get("to") is not None:
                continue
            receipt = rpc(upstream, "eth_getTransactionReceipt", [tx["hash"]])
            address = receipt.get("contractAddress") if receipt else None
            if address:
                found.append(address.lower())
        print(f"block {number}: cumulative creations {len(found)}", file=sys.stderr)
    Path(args.output).write_text("\n".join(found) + ("\n" if found else ""), encoding="utf-8")
    print(f"Found {len(found)} contract creations -> {args.output}")
    print("Note: only top-level deploys are seen; factory/clone deployments are missed.", file=sys.stderr)
    return 0


def demo(_: argparse.Namespace) -> int:
    fixture_dir = Path(__file__).resolve().parent.parent / "fixtures"
    normal = json.loads((fixture_dir / "normal_txs.json").read_text())
    internal = json.loads((fixture_dir / "internal_txs.json").read_text())
    source = (fixture_dir / "RewardMachine.sol").read_text()
    address = "0x1111111111111111111111111111111111111111"
    events = find_native_caller_rewards(address, normal, internal)
    summaries = summarize_methods(events, source)
    report = {
        "chain": "demo",
        "address": address,
        "contract_name": "RewardMachine",
        "verified_source": True,
        "normal_transactions_examined": len(normal),
        "internal_transactions_examined": len(internal),
        "reward_events": [x.to_dict() for x in events],
        "method_summaries": [x.to_dict() for x in summaries],
        "abi_candidates": [],
    }
    print_report(report)
    print("Evidence table for this scan:\n")
    rows = build_candidate_rows([{"chain": "demo", "address": address, "contract_name": "RewardMachine", "report": report}], {})
    print(render_markdown_table(rows))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="dustkeeper", description="Read-only EVM reward archaeology tool")
    sub = p.add_subparsers(dest="command", required=True)

    def add_scan_flags(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--chain", default="ethereum")
        parser.add_argument("--max-pages", type=int, default=3, help="Etherscan pages per transaction endpoint")
        parser.add_argument("--database", default="dustkeeper.sqlite3")
        parser.add_argument(
            "--with-l1-fee",
            action="store_true",
            help="Fetch OP-stack L1 data fees over RPC so net profit is not overstated (1 RPC call per payout)",
        )
        parser.add_argument("--l1-fee-limit", type=int, default=50, help="Cap on L1 fee receipt lookups per contract")

    m = sub.add_parser("magnify", help="Inspect one contract for historical caller-payout patterns")
    m.add_argument("address")
    m.add_argument("--output")
    add_scan_flags(m)
    m.set_defaults(func=magnify)

    sm = sub.add_parser("scan-many", help="Magnify every contract listed in a file, resuming past work")
    sm.add_argument("input", help="File with one contract address per line; # comments allowed")
    sm.add_argument("--force", action="store_true", help="Re-scan addresses already present in the database")
    sm.add_argument("--sleep", type=float, default=0.0, help="Extra seconds to wait between contracts")
    sm.add_argument(
        "--max-failures", type=int, default=3,
        help="Give up after this many failures if nothing has scanned successfully",
    )
    add_scan_flags(sm)
    sm.set_defaults(func=scan_many)

    t = sub.add_parser("table", help="Render the V1 evidence table from stored scans and replays")
    t.add_argument("--chain", default=None, help="Limit to one chain (default: all)")
    t.add_argument("--database", default="dustkeeper.sqlite3")
    t.add_argument("--format", choices=("markdown", "csv"), default="markdown")
    t.add_argument("--output", help="Write to a file instead of stdout")
    t.add_argument("--min-callers", type=int, default=1, help="Drop methods below this many unique callers")
    t.add_argument("--min-payouts", type=int, default=1, help="Drop methods below this many historical payouts")
    t.add_argument("--limit", type=int, default=0, help="Keep only the top N rows")
    t.add_argument(
        "--min-idle-days", type=int, default=0,
        help="Drop methods that paid a caller recently; they still have a keeper",
    )
    t.add_argument(
        "--only-live",
        action="store_true",
        help="Drop rows that probing already killed: no code, no balance, or an empty queue",
    )
    t.add_argument(
        "--gold-only",
        action="store_true",
        help=(
            "Show only rows with a real, empirically confirmed payout to a fresh wallet "
            "(alt_replay=yes with no self-service/single-caller/still-active/refund-like/"
            "access-control-clue/killed flag). Requires having run "
            "`replay --historical --alt-caller` on the row already."
        ),
    )
    t.set_defaults(func=table)

    pr = sub.add_parser("probe", help="Check stored candidates for claimable work right now")
    pr.add_argument("--chain", default="ethereum")
    pr.add_argument("--database", default="dustkeeper.sqlite3")
    pr.add_argument("--address", help="Probe one stored contract instead of all of them")
    pr.add_argument("--force", action="store_true", help="Re-probe contracts already probed")
    pr.add_argument(
        "--only-with-payouts",
        action="store_true",
        help="Probe only contracts where a historical caller payout was detected",
    )
    pr.add_argument(
        "--sleep", type=float, default=0.0,
        help="Extra seconds to wait between contracts; each contract fires several RPC "
             "calls with no pacing otherwise, which can burst past a free-tier RPC "
             "provider's requests-per-second limit",
    )
    pr.set_defaults(func=probe)

    r = sub.add_parser("replay", help="Replay one historical call on a local Anvil fork")
    r.add_argument("address")
    r.add_argument("--tx-hash", required=True)
    r.add_argument("--chain", default="ethereum")
    r.add_argument("--database", default="dustkeeper.sqlite3")
    r.add_argument("--historical", action="store_true", help="Fork at block immediately before original transaction")
    r.add_argument("--alt-caller", action="store_true", help="Also replay from a different address")
    r.set_defaults(func=replay)

    d = sub.add_parser("discover-creations", help="Extract contract creations from a small block range")
    d.add_argument("--chain", default="ethereum")
    d.add_argument("--start-block", type=int, required=True)
    d.add_argument("--end-block", type=int, required=True)
    d.add_argument("--output", default="contracts.txt")
    d.set_defaults(func=discover_creations)

    tk = sub.add_parser(
        "trace-keepers",
        help="Profile the wallets that were paid and follow them to the contracts they serviced",
    )
    tk.add_argument("--chain", default="ethereum")
    tk.add_argument("--database", default="dustkeeper.sqlite3")
    tk.add_argument("--caller", help="Profile one wallet instead of every stored caller")
    tk.add_argument("--force", action="store_true", help="Re-profile wallets already profiled")
    tk.add_argument("--max-pages", type=int, default=3, help="Etherscan pages of wallet history")
    tk.add_argument("--min-calls", type=int, default=25, help="Calls below which a wallet is not automated")
    tk.add_argument(
        "--silence-days", type=int, default=180, help="Days of inactivity before a keeper counts as stopped"
    )
    tk.add_argument(
        "--include-active",
        action="store_true",
        help="Also emit targets of keepers that are still running (they are usually still covered)",
    )
    tk.add_argument("--sleep", type=float, default=0.0, help="Extra seconds to wait between wallets")
    tk.add_argument("--output", default="candidates.txt")
    tk.set_defaults(func=trace_keepers)

    se = sub.add_parser(
        "sample-era", help="Find seed contracts by sampling blocks from a historical era"
    )
    se.add_argument("--chain", default="ethereum")
    se.add_argument("--from-date", required=True, help="YYYY-MM-DD")
    se.add_argument("--to-date", required=True, help="YYYY-MM-DD")
    se.add_argument("--windows", type=int, default=25, help="Sampling windows across the era")
    se.add_argument("--window-size", type=int, default=12, help="Consecutive blocks per window")
    se.add_argument("--min-senders", type=int, default=2, help="Distinct callers a selector needs")
    se.add_argument(
        "--max-senders", type=int, default=60,
        help="Drop selectors with a crowd of callers: transfers and router hops",
    )
    se.add_argument(
        "--min-repeat", type=float, default=2.0,
        help="Minimum calls per sender; a crowd each acting once is users, not automation",
    )
    se.add_argument(
        "--include-token-calls", action="store_true",
        help="Keep standard token and ownership selectors, which are normally dropped as noise",
    )
    se.add_argument("--limit", type=int, default=40, help="Maximum seed addresses to write")
    se.add_argument("--output", default="seeds.txt")
    se.set_defaults(func=sample_era)

    doc = sub.add_parser("doctor", help="Check keys, network and tooling before scanning")
    doc.add_argument("--chain", default="ethereum")
    doc.set_defaults(func=doctor)

    demo_p = sub.add_parser("demo", help="Run the magnifier on bundled fake data")
    demo_p.set_defaults(func=demo)
    return p


def main() -> int:
    load_dotenv()
    args = build_parser().parse_args()
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
