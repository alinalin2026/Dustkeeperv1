import json
import unittest
from pathlib import Path

from dustkeeper.magnifier import find_native_caller_rewards, summarize_methods


class MagnifierTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[1]
        self.normal = json.loads((root / "fixtures/normal_txs.json").read_text())
        self.internal = json.loads((root / "fixtures/internal_txs.json").read_text())
        self.source = (root / "fixtures/RewardMachine.sol").read_text()
        self.address = "0x1111111111111111111111111111111111111111"

    def test_detects_historical_caller_payouts(self):
        events = find_native_caller_rewards(self.address, self.normal, self.internal)
        self.assertEqual(len(events), 3)
        summaries = summarize_methods(events, self.source)
        settle = next(x for x in summaries if x.method_id == "0x11112222")
        self.assertEqual(settle.events, 2)
        self.assertEqual(settle.unique_callers, 2)
        self.assertGreater(settle.keyword_score, 0)

    def test_refund_like_call_is_flagged(self):
        events = find_native_caller_rewards(self.address, self.normal, self.internal)
        refund = next(x for x in events if x.method_id == "0x99990000")
        self.assertTrue(refund.caller_sent_native)
        self.assertLess(refund.net_wei, 0)


if __name__ == "__main__":
    unittest.main()
