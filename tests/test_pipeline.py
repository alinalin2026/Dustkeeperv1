"""End-to-end check that scan-many -> table produces the V1 evidence table.

The Etherscan client is stubbed, so this runs with no API key and no network.
"""

import argparse
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest import mock

from dustkeeper import cli
from dustkeeper.db import Database

CONTRACT = "0x1111111111111111111111111111111111111111"
OTHER = "0x2222222222222222222222222222222222222222"
CALLER_A = "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
CALLER_B = "0xbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"

SOURCE = "function settle(uint256 id) external { payable(msg.sender).transfer(executionFee[id]); }"
ABI = json.dumps([
    {"type": "function", "name": "pendingJobs", "stateMutability": "view",
     "inputs": [], "outputs": [{"type": "uint256"}]},
    {"type": "function", "name": "settle", "stateMutability": "nonpayable",
     "inputs": [{"type": "uint256"}], "outputs": []},
])


def _tx(tx_hash, caller, to=CONTRACT):
    return {
        "hash": tx_hash, "from": caller, "to": to, "value": "0", "blockNumber": "100",
        "timeStamp": "1700000000", "gasPrice": "1000000000", "gasUsed": "50000",
        "isError": "0", "methodId": "0x11112222", "functionName": "settle(uint256 id)",
    }


def _internal(tx_hash, recipient):
    return {"hash": tx_hash, "from": CONTRACT, "to": recipient, "value": "300000000000000", "isError": "0"}


class FakeEtherscan:
    def __init__(self, *_args, **_kwargs):
        pass

    def resolved_source(self, address):
        if address.lower() == CONTRACT:
            return {"ContractName": "RewardMachine", "ABI": ABI, "Proxy": "0"}, SOURCE, address
        return {"ContractName": "Boring", "ABI": "[]", "Proxy": "0"}, "contract Boring {}", address

    def normal_transactions(self, address, max_pages=3):
        if address.lower() == CONTRACT:
            return [_tx("0xaaa", CALLER_A), _tx("0xbbb", CALLER_B)]
        return [_tx("0xccc", CALLER_A, to=OTHER)]

    def internal_transactions(self, address, max_pages=3):
        if address.lower() == CONTRACT:
            return [_internal("0xaaa", CALLER_A), _internal("0xbbb", CALLER_B)]
        return []


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.db_path = str(self.root / "t.sqlite3")
        self.list_path = self.root / "contracts.txt"
        self.list_path.write_text(
            f"{CONTRACT}\n# a comment\n{OTHER}  # trailing note\nnot-an-address\n{CONTRACT}\n"
        )
        self._cwd = Path.cwd()
        import os
        os.chdir(self.root)  # scan-many writes reports/ relative to cwd

    def tearDown(self):
        import os
        os.chdir(self._cwd)
        self.dir.cleanup()

    def _scan_args(self, **over):
        args = dict(
            input=str(self.list_path), chain="base", max_pages=1, database=self.db_path,
            with_l1_fee=False, l1_fee_limit=50, force=False, sleep=0.0, max_failures=3,
        )
        args.update(over)
        return argparse.Namespace(**args)

    def _table_args(self, **over):
        args = dict(
            chain="base", database=self.db_path, format="markdown", output=None,
            min_callers=1, min_payouts=1, limit=0, only_live=False, min_idle_days=0, gold_only=False,
        )
        args.update(over)
        return argparse.Namespace(**args)

    def _run_scan(self, **over):
        with mock.patch.object(cli, "Etherscan", FakeEtherscan), \
             mock.patch.object(cli, "require_env", return_value="key"), \
             redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
            code = cli.scan_many(self._scan_args(**over))
        return code, out.getvalue()

    def test_scan_many_then_table_yields_evidence_rows(self):
        code, out = self._run_scan()
        self.assertEqual(code, 0)
        self.assertIn("scanned=2", out)
        self.assertIn("with_payouts=1", out)

        with redirect_stdout(io.StringIO()) as table_out:
            cli.table(self._table_args())
        rendered = table_out.getvalue()
        self.assertIn("0x11112222", rendered)
        self.assertIn("RewardMachine", rendered)
        # Two unique callers were joined from the internal transactions.
        self.assertRegex(rendered, r"\|\s*2\s*\|\s*2\s*\|")

    def test_duplicate_and_malformed_lines_are_ignored(self):
        _, out = self._run_scan()
        self.assertIn("total=2", out)

    def test_second_run_resumes_instead_of_rescanning(self):
        self._run_scan()
        _, out = self._run_scan()
        self.assertIn("scanned=0", out)
        self.assertIn("skipped=2", out)

    def test_force_rescans(self):
        self._run_scan()
        _, out = self._run_scan(force=True)
        self.assertIn("scanned=2", out)

    def test_replay_outcome_appears_in_the_table(self):
        self._run_scan()
        db = Database(self.db_path)
        db.save_replay("base", CONTRACT, "0xaaa", "0x11112222", 99, {
            "original_caller_replay": {"success": True, "gas_used": 50000, "gas_cost_wei": 1,
                                       "inferred_gross_native_reward_wei": 300000000000000},
            "alternate_caller_replay": {"success": True, "gas_used": 50000, "gas_cost_wei": 1,
                                        "inferred_gross_native_reward_wei": 300000000000000},
        })
        db.close()
        with redirect_stdout(io.StringIO()) as table_out:
            cli.table(self._table_args(format="csv"))
        rows = table_out.getvalue().splitlines()
        header, first = rows[0].split(","), rows[1].split(",")
        record = dict(zip(header, first))
        self.assertEqual(record["replay"], "yes")
        self.assertEqual(record["alt_replay"], "yes")

    def test_gold_only_needs_a_real_reward_not_just_a_non_reverting_call(self):
        """The exact bug a live run hit: a replay can succeed on-chain (the
        calldata no longer matches any live job, so the call just no-ops)
        while paying the alternate caller nothing. --gold-only must not
        surface that as a find."""
        self._run_scan()
        db = Database(self.db_path)
        db.save_replay("base", CONTRACT, "0xaaa", "0x11112222", 99, {
            "original_caller_replay": {"success": True, "gas_used": 50000, "gas_cost_wei": 1,
                                       "inferred_gross_native_reward_wei": 300000000000000},
            "alternate_caller_replay": {"success": True, "gas_used": 50000, "gas_cost_wei": 1,
                                        "inferred_gross_native_reward_wei": 0},
        })
        db.close()
        with redirect_stdout(io.StringIO()) as table_out:
            cli.table(self._table_args(gold_only=True))
        self.assertIn("No candidate rows", table_out.getvalue())

    def test_gold_only_surfaces_a_real_confirmed_payout(self):
        self._run_scan()
        db = Database(self.db_path)
        db.save_replay("base", CONTRACT, "0xaaa", "0x11112222", 99, {
            "original_caller_replay": {"success": True, "gas_used": 50000, "gas_cost_wei": 1,
                                       "inferred_gross_native_reward_wei": 300000000000000},
            "alternate_caller_replay": {"success": True, "gas_used": 50000, "gas_cost_wei": 1,
                                        "inferred_gross_native_reward_wei": 300000000000000},
        })
        db.close()
        with redirect_stdout(io.StringIO()) as table_out:
            cli.table(self._table_args(format="csv", gold_only=True))
        self.assertIn("0x11112222", table_out.getvalue())

    def _probe_args(self, **over):
        args = dict(
            chain="base", database=self.db_path, address=None, force=False,
            only_with_payouts=False, sleep=0.0,
        )
        args.update(over)
        return argparse.Namespace(**args)

    def _run_probe(self, eth_call_responses, code="0x60", balance=None, **over):
        from dustkeeper import probe as probe_mod

        def fake_rpc(url, method, params=None, timeout=30):
            if method == "eth_getCode":
                return code
            if method == "eth_getBalance":
                return balance if balance is not None else hex(10**18)
            if method == "eth_call":
                data = params[0]["data"]
                for prefix, value in eth_call_responses.items():
                    if data.startswith(prefix):
                        return value
                raise RuntimeError("execution reverted")
            raise RuntimeError(method)

        with mock.patch.object(probe_mod, "rpc", side_effect=fake_rpc), \
             mock.patch.object(cli, "require_env", return_value="http://rpc"), \
             redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            code_out = cli.probe(self._probe_args(**over))
        return code_out, out.getvalue(), err.getvalue()

    def test_scan_probe_table_marks_a_live_candidate(self):
        from dustkeeper.keccak import selector

        self._run_scan()
        rc, out, _ = self._run_probe({selector("pendingJobs()"): "0x" + (4).to_bytes(32, "big").hex()})
        self.assertEqual(rc, 0)
        # Only the reward contract exposes a pending-work view; the other has an empty ABI.
        self.assertIn("probed=2 alive=2 funded=2 work_now=1", out)

        with redirect_stdout(io.StringIO()) as table_out:
            cli.table(self._table_args(format="csv"))
        record = dict(zip(*[r.split(",") for r in table_out.getvalue().splitlines()[:2]]))
        self.assertEqual(record["alive"], "yes")
        self.assertEqual(record["work_now"], "yes")
        self.assertEqual(record["balance"], "1.00000000")

    def test_self_destructed_contract_is_killed_and_filtered(self):
        self._run_scan()
        _, out, err = self._run_probe({}, code="0x")
        self.assertIn("alive=0", out)
        self.assertIn("KILLED", err)

        with redirect_stdout(io.StringIO()) as table_out:
            cli.table(self._table_args(only_live=True))
        self.assertIn("No candidate rows", table_out.getvalue())

    def test_unfunded_contract_is_filtered_by_only_live(self):
        self._run_scan()
        self._run_probe({}, balance="0x0")
        with redirect_stdout(io.StringIO()) as table_out:
            cli.table(self._table_args(only_live=True))
        self.assertIn("No candidate rows", table_out.getvalue())

    def test_probe_resumes_and_can_be_forced(self):
        self._run_scan()
        self._run_probe({})
        _, _, err = self._run_probe({})
        self.assertIn("already probed", err)
        _, _, err = self._run_probe({}, force=True)
        self.assertNotIn("already probed", err)

    def test_probe_can_be_limited_to_contracts_with_payouts(self):
        self._run_scan()
        _, out, _ = self._run_probe({}, only_with_payouts=True)
        # Only the reward contract has detected payouts; the other is skipped.
        self.assertIn("probed=1", out)

    def test_probe_without_a_scan_exits_nonzero(self):
        rc, _, _ = self._run_probe({})
        self.assertEqual(rc, 1)

    def _trace_args(self, **over):
        args = dict(
            chain="base", database=self.db_path, caller=None, force=False, max_pages=1,
            min_calls=25, silence_days=180, include_active=False,
            output=str(self.root / "candidates.txt"), sleep=0.0,
        )
        args.update(over)
        return argparse.Namespace(**args)

    def _run_trace(self, history, **over):
        class TracingEtherscan(FakeEtherscan):
            def recent_transactions(self, address, max_pages=3):
                return history.get(address.lower(), [])

        with mock.patch.object(cli, "Etherscan", TracingEtherscan), \
             mock.patch.object(cli, "require_env", return_value="key"), \
             redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            rc = cli.trace_keepers(self._trace_args(**over))
        return rc, out.getvalue(), err.getvalue()

    def _bot_history(self, last_ts, extra_target="0x9999999999999999999999999999999999999999"):
        import time
        now = int(time.time())
        return [
            {"from": CALLER_A, "to": CONTRACT, "timeStamp": str(now - last_ts),
             "isError": "0", "methodId": "0x11112222", "input": "0x11112222" + "00" * 32}
            for _ in range(60)
        ] + [
            {"from": CALLER_A, "to": extra_target, "timeStamp": str(now - last_ts),
             "isError": "0", "methodId": "0x11112222", "input": "0x11112222" + "00" * 32}
            for _ in range(60)
        ]

    def test_dead_keeper_expands_into_new_candidate_contracts(self):
        self._run_scan()
        rc, out, _ = self._run_trace({CALLER_A: self._bot_history(700 * 86400)})
        self.assertEqual(rc, 0)
        self.assertIn("abandoned=1", out)
        # The wallet's other feeding ground becomes a new candidate.
        written = (self.root / "candidates.txt").read_text().split()
        self.assertIn("0x9999999999999999999999999999999999999999", written)
        self.assertNotIn(CONTRACT, written)

    def test_live_keeper_targets_are_not_emitted(self):
        self._run_scan()
        _, out, _ = self._run_trace({CALLER_A: self._bot_history(86400)})
        self.assertIn("active=1", out)
        self.assertIn("No new candidate contracts", out)

    def test_trace_resumes_on_a_second_run(self):
        self._run_scan()
        self._run_trace({CALLER_A: self._bot_history(700 * 86400)})
        _, _, err = self._run_trace({CALLER_A: self._bot_history(700 * 86400)})
        self.assertIn("already profiled", err)

    def test_trace_without_a_scan_exits_nonzero(self):
        rc, _, _ = self._run_trace({})
        self.assertEqual(rc, 1)

    def test_a_plan_error_stops_the_batch_immediately(self):
        from dustkeeper.etherscan import EtherscanConfigError

        class Rejecting(FakeEtherscan):
            def resolved_source(self, address):
                raise EtherscanConfigError("plan does not cover chain id 8453")

        with mock.patch.object(cli, "Etherscan", Rejecting), \
             mock.patch.object(cli, "require_env", return_value="key"), \
             redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
            rc = cli.scan_many(self._scan_args())
        self.assertEqual(rc, 1)
        self.assertIn("Stopping after 0 scanned", err.getvalue())

    def test_repeated_ordinary_failures_stop_the_batch(self):
        class Broken(FakeEtherscan):
            def resolved_source(self, address):
                raise RuntimeError("boom")

        self.list_path.write_text("\n".join(f"0x{i:040x}" for i in range(10)))
        with mock.patch.object(cli, "Etherscan", Broken), \
             mock.patch.object(cli, "require_env", return_value="key"), \
             redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as err:
            rc = cli.scan_many(self._scan_args(max_failures=3))
        self.assertEqual(rc, 1)
        self.assertIn("3 consecutive failures", err.getvalue())

    def test_reports_are_written_per_contract(self):
        self._run_scan()
        written = sorted(p.name for p in (self.root / "reports").glob("*.json"))
        self.assertEqual(written, [f"base-{CONTRACT}.json", f"base-{OTHER}.json"])


if __name__ == "__main__":
    unittest.main()
