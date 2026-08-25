from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .chains import get_chain
from .config import load_dotenv, require_env
from .db import Database
from .etherscan import Etherscan
from .magnifier import extract_candidate_functions_from_abi, find_native_caller_rewards, summarize_methods
from .net import rpc
from .reporting import print_report
from .simulator import simulate_transaction


def magnify(args: argparse.Namespace) -> int:
    chain = get_chain(args.chain)
    key = require_env("ETHERSCAN_API_KEY")
    client = Etherscan(key, chain.chain_id)
    address = args.address.lower()

    source_meta = client.source(address)
    source = str(source_meta.get("SourceCode", ""))
    abi = str(source_meta.get("ABI", ""))
    normal = client.normal_transactions(address, max_pages=args.max_pages)
    internal = client.internal_transactions(address, max_pages=args.max_pages)
    events = find_native_caller_rewards(address, normal, internal)
    summaries = summarize_methods(events, source)

    report = {
        "chain": chain.slug,
        "chain_id": chain.chain_id,
        "address": address,
        "contract_name": source_meta.get("ContractName", ""),
        "verified_source": bool(source),
        "proxy": source_meta.get("Proxy", ""),
        "implementation": source_meta.get("Implementation", ""),
        "normal_transactions_examined": len(normal),
        "internal_transactions_examined": len(internal),
        "reward_events": [x.to_dict() for x in events],
        "method_summaries": [x.to_dict() for x in summaries],
        "abi_candidates": extract_candidate_functions_from_abi(abi, source),
        "limits": [
            "V1 recognizes native-currency payouts to outer callers only.",
            "Historical payout pattern is a clue, not proof of permissionless authorization.",
            "Only the fetched transaction-history pages were examined.",
        ],
    }

    if os.getenv(chain.rpc_env):
        try:
            bal = rpc(os.environ[chain.rpc_env], "eth_getBalance", [address, "latest"])
            report["current_native_balance_wei"] = int(bal, 16)
        except Exception as exc:
            report["rpc_warning"] = str(exc)

    print_report(report)
    out = Path(args.output) if args.output else Path("reports") / f"{chain.slug}-{address}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    db = Database(args.database)
    scan_id = db.save_scan(chain.slug, address, str(source_meta.get("ContractName", "")), report)
    db.close()
    print(f"Saved report: {out}")
    print(f"Saved database scan id: {scan_id}")
    return 0


def replay(args: argparse.Namespace) -> int:
    chain = get_chain(args.chain)
    upstream = require_env(chain.rpc_env)
    tx = rpc(upstream, "eth_getTransactionByHash", [args.tx_hash])
    if not tx:
        raise RuntimeError("Transaction not found")
    block_number = int(tx["blockNumber"], 16)
    fork_block = block_number - 1 if args.historical else None
    if str(tx.get("to", "")).lower() != args.address.lower():
        raise RuntimeError("Transaction target does not match the supplied contract address")

    original = simulate_transaction(upstream, tx, fork_block=fork_block, alternate_caller=False)
    result = {"original_caller_replay": original.to_dict()}
    if args.alt_caller:
        alt = simulate_transaction(upstream, tx, fork_block=fork_block, alternate_caller=True)
        result["alternate_caller_replay"] = alt.to_dict()
    print(json.dumps(result, indent=2))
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
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="dustkeeper", description="Read-only EVM reward archaeology tool")
    sub = p.add_subparsers(dest="command", required=True)

    m = sub.add_parser("magnify", help="Inspect one contract for historical caller-payout patterns")
    m.add_argument("address")
    m.add_argument("--chain", default="base")
    m.add_argument("--max-pages", type=int, default=3, help="Etherscan pages per transaction endpoint")
    m.add_argument("--output")
    m.add_argument("--database", default="dustkeeper.sqlite3")
    m.set_defaults(func=magnify)

    r = sub.add_parser("replay", help="Replay one historical call on a local Anvil fork")
    r.add_argument("address")
    r.add_argument("--tx-hash", required=True)
    r.add_argument("--chain", default="base")
    r.add_argument("--historical", action="store_true", help="Fork at block immediately before original transaction")
    r.add_argument("--alt-caller", action="store_true", help="Also replay from a different address")
    r.set_defaults(func=replay)

    d = sub.add_parser("discover-creations", help="Extract contract creations from a small block range")
    d.add_argument("--chain", default="base")
    d.add_argument("--start-block", type=int, required=True)
    d.add_argument("--end-block", type=int, required=True)
    d.add_argument("--output", default="contracts.txt")
    d.set_defaults(func=discover_creations)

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
