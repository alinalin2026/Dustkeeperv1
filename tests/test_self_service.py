"""The false-positive class the first real scan surfaced.

WETH's withdraw(uint256) sent ETH back to 70 different callers across 118
payouts -- diverse callers, repeated activity, exactly the shape a keeper
scan is built to find. But every payout is a user unwrapping the WETH they
deposited themselves, not an arbitrary caller being paid. unique_callers alone
cannot tell the two apart; this can, because a fixed bounty pays roughly the
same amount every time while a self-service withdrawal pays back whatever that
specific caller put in.
"""

import unittest

from dustkeeper.magnifier import (
    looks_self_service,
    reward_coefficient_of_variation,
    summarize_methods,
)
from dustkeeper.models import RewardEvent


def event(reward, caller, fn="settle()", method_id="0x1111"):
    return RewardEvent(
        tx_hash="0x", block_number=1, timestamp=1, caller=caller, method_id=method_id,
        function_name=fn, reward_wei=reward, gas_used=100_000, gas_cost_wei=0,
        net_wei=reward, caller_sent_native=False,
    )


class NameDetectionTests(unittest.TestCase):
    def test_recognises_withdrawal_shaped_names(self):
        for name in ("withdraw(uint256)", "withdrawEth(uint256 _amount)",
                     "unwrap(uint256)", "redeemShares(uint256)",
                     "exit()", "unstake(uint256)"):
            self.assertTrue(looks_self_service(name), name)

    def test_does_not_flag_unrelated_names(self):
        for name in ("settle(uint256)", "harvest()", "liquidate(address)", "poke()"):
            self.assertFalse(looks_self_service(name), name)


class VarianceTests(unittest.TestCase):
    def test_fixed_fee_has_low_variance(self):
        cv = reward_coefficient_of_variation([10**15] * 10)
        self.assertEqual(cv, 0.0)

    def test_individual_balances_have_high_variance(self):
        cv = reward_coefficient_of_variation([10**15, 5 * 10**17, 2 * 10**16, 3 * 10**18])
        self.assertGreater(cv, 0.5)

    def test_single_payout_is_undefined_not_a_false_signal(self):
        self.assertEqual(reward_coefficient_of_variation([10**18]), 0.0)


class SummaryIntegrationTests(unittest.TestCase):
    def test_weth_shaped_withdrawals_are_flagged_self_service(self):
        # Same shape as the live WETH row: many callers, wildly different amounts.
        events = [
            event(int(1.7 * 10**17), "0xa", fn="withdraw(uint256)"),
            event(int(29 * 10**18), "0xb", fn="withdraw(uint256)"),
            event(int(3 * 10**16), "0xc", fn="withdraw(uint256)"),
            event(int(5 * 10**18), "0xd", fn="withdraw(uint256)"),
            event(int(2 * 10**14), "0xe", fn="withdraw(uint256)"),
        ]
        summary = summarize_methods(events, "")[0]
        self.assertTrue(summary.self_service)
        self.assertIn("withdrawing their own deposited funds", summary.warnings[0])

    def test_fixed_bounty_with_a_withdrawal_name_is_not_flagged(self):
        # Same name shape, but a consistent fee -- not the WETH pattern.
        events = [event(10**15, addr, fn="withdrawReward()") for addr in "abcdef"]
        summary = summarize_methods(events, "")[0]
        self.assertFalse(summary.self_service)

    def test_high_variance_non_withdrawal_name_is_not_flagged(self):
        # Variance alone is not the signal; the name has to look self-service too.
        events = [
            event(10**15, "0xa", fn="settle(uint256)"),
            event(10**18, "0xb", fn="settle(uint256)"),
        ]
        summary = summarize_methods(events, "")[0]
        self.assertFalse(summary.self_service)

    def test_self_service_ranks_below_an_otherwise_equal_method(self):
        withdrawals = [
            event(int(1.7 * 10**17), "0xa", fn="withdraw(uint256)", method_id="0x2e1a7d4d"),
            event(int(29 * 10**18), "0xb", fn="withdraw(uint256)", method_id="0x2e1a7d4d"),
            event(int(3 * 10**16), "0xc", fn="withdraw(uint256)", method_id="0x2e1a7d4d"),
        ]
        bounty = [
            event(10**15, "0xd", fn="settle(uint256)", method_id="0x1111"),
            event(10**15, "0xe", fn="settle(uint256)", method_id="0x1111"),
            event(10**15, "0xf", fn="settle(uint256)", method_id="0x1111"),
        ]
        summaries = summarize_methods(withdrawals + bounty, "")
        self.assertEqual(summaries[0].method_id, "0x1111")


if __name__ == "__main__":
    unittest.main()
