"""The noise table is computed from signatures, so it verifies itself.

Two real sample-era runs both returned token transfers at the top. They pass
every automation test -- an exchange hot wallet calling transfer hundreds of
times is automation -- but it is automation moving its own funds, and nobody
pays those callers.
"""

import unittest

from dustkeeper.keccak import selector
from dustkeeper.sampler import SelectorActivity, rank_keeper_shaped
from dustkeeper.selectors import KNOWN_SELECTORS, NOISE_SELECTORS, describe, is_noise

TRANSFER = "0xa9059cbb"
APPROVE = "0x095ea7b3"


class TableTests(unittest.TestCase):
    def test_table_matches_independently_known_selectors(self):
        self.assertEqual(selector("transfer(address,uint256)"), TRANSFER)
        self.assertIn(TRANSFER, NOISE_SELECTORS)
        self.assertIn(APPROVE, NOISE_SELECTORS)

    def test_every_entry_is_a_four_byte_selector(self):
        for sel in KNOWN_SELECTORS:
            self.assertRegex(sel, r"^0x[0-9a-f]{8}$")

    def test_no_signature_collides(self):
        # A collision would silently filter the wrong function.
        self.assertEqual(len(KNOWN_SELECTORS), len(set(KNOWN_SELECTORS)))

    def test_recognised_selectors_are_named_and_others_pass_through(self):
        self.assertEqual(describe(TRANSFER), "transfer(address,uint256)")
        self.assertEqual(describe("0xae8123ba"), "0xae8123ba")

    def test_case_is_ignored(self):
        self.assertTrue(is_noise(TRANSFER.upper()))

    def test_keeper_selectors_are_named_but_not_filtered(self):
        upkeep = selector("performUpkeep(bytes)")
        self.assertFalse(is_noise(upkeep))
        self.assertEqual(describe(upkeep), "performUpkeep(bytes)")


class FilterTests(unittest.TestCase):
    def _entry(self, sel, senders=3, calls=68):
        entry = SelectorActivity(address="0xtoken", selector=sel)
        entry.senders = {f"0x{i}" for i in range(senders)}
        entry.calls = calls
        entry.zero_value_calls = calls
        return {("0xtoken", sel): entry}

    def test_repeated_token_transfers_are_dropped(self):
        # 22.7 calls/sender across 3 senders -- passes every other test.
        self.assertEqual(rank_keeper_shaped(self._entry(TRANSFER)), [])

    def test_custom_selectors_with_the_same_shape_are_kept(self):
        kept = rank_keeper_shaped(self._entry("0xae8123ba"))
        self.assertEqual(len(kept), 1)

    def test_token_calls_can_be_opted_back_in(self):
        kept = rank_keeper_shaped(self._entry(TRANSFER), drop_token_calls=False)
        self.assertEqual(len(kept), 1)


if __name__ == "__main__":
    unittest.main()
