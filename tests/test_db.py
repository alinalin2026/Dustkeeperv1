import tempfile
import unittest
from pathlib import Path

from dustkeeper.db import Database


ONE_THOUSAND_ETH = 1000 * 10**18


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.dir.name) / "t.sqlite3")

    def tearDown(self):
        self.db.close()
        self.dir.cleanup()

    def test_large_wei_values_survive_roundtrip(self):
        """Wei above 2**63 must not be truncated; the columns are TEXT for this reason."""
        self.db.save_replay(
            "base", "0xAAA", "0xtx", "0x1111", 100,
            {"original_caller_replay": {
                "success": True, "gas_used": 1, "gas_cost_wei": 0,
                "inferred_gross_native_reward_wei": ONE_THOUSAND_ETH}},
        )
        outcome = self.db.replay_outcomes("base", "0xaaa")["0x1111"]
        self.assertEqual(outcome["original_reward_wei"], ONE_THOUSAND_ETH)

    def test_latest_scan_wins_per_address(self):
        self.db.save_scan("base", "0xAAA", "Old", {"n": 1})
        self.db.save_scan("base", "0xAAA", "New", {"n": 2})
        rows = self.db.latest_scans("base")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["contract_name"], "New")

    def test_alt_caller_success_outranks_earlier_failure(self):
        base = {"success": True, "gas_used": 1, "gas_cost_wei": 0, "inferred_gross_native_reward_wei": 0}
        paid = {**base, "inferred_gross_native_reward_wei": 10**18}
        self.db.save_replay("base", "0xAAA", "0xfail", "0x1111", 1, {
            "original_caller_replay": base,
            "alternate_caller_replay": {**base, "success": False, "error": "reverted"},
        })
        self.db.save_replay("base", "0xAAA", "0xwin", "0x1111", 2, {
            "original_caller_replay": base,
            "alternate_caller_replay": paid,
        })
        outcome = self.db.replay_outcomes("base", "0xaaa")["0x1111"]
        self.assertTrue(outcome["alt_success"])
        self.assertEqual(outcome["tx_hash"], "0xwin")

    def test_alt_success_requires_an_actual_reward_not_just_no_revert(self):
        """A call can succeed on-chain and still transfer nothing -- e.g. the
        calldata no longer matches any live job. That must not read as proof
        of a permissionless payout."""
        base = {"success": True, "gas_used": 1, "gas_cost_wei": 0, "inferred_gross_native_reward_wei": 0}
        self.db.save_replay("base", "0xAAA", "0xzero", "0x1111", 1, {
            "original_caller_replay": base,
            "alternate_caller_replay": base,
        })
        outcome = self.db.replay_outcomes("base", "0xaaa")["0x1111"]
        self.assertFalse(outcome["alt_success"])

    def test_scanned_addresses_supports_resume(self):
        self.db.save_scan("base", "0xAAA", "X", {})
        self.assertEqual(self.db.scanned_addresses("base"), {"0xaaa"})
        self.assertEqual(self.db.scanned_addresses("ethereum"), set())


if __name__ == "__main__":
    unittest.main()
