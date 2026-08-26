"""Economics over time.

Two signals that invert the usual reading of an idle contract: a reward that
grows while nobody acts, and one whose break-even has drifted back into profit.
"""

import unittest

from dustkeeper.economics import analyse, detect_ramp, spearman
from dustkeeper.magnifier import summarize_methods
from dustkeeper.models import RewardEvent

GWEI = 10**9


def event(ts, reward, gas_used=100_000, gas_price=10 * GWEI):
    return RewardEvent(
        tx_hash="0x", block_number=1, timestamp=ts, caller="0xc", method_id="0x1111",
        function_name="settle()", reward_wei=reward, gas_used=gas_used,
        gas_cost_wei=gas_used * gas_price, net_wei=reward - gas_used * gas_price,
        caller_sent_native=False,
    )


def series(gaps, reward_for_gap):
    events, t = [event(0, reward_for_gap(gaps[0]))], 0
    for gap in gaps:
        t += gap
        events.append(event(t, reward_for_gap(gap)))
    return events


class SpearmanTests(unittest.TestCase):
    def test_monotonic_relationships(self):
        self.assertAlmostEqual(spearman([1, 2, 3, 4], [10, 20, 30, 40]), 1.0, places=6)
        self.assertAlmostEqual(spearman([1, 2, 3, 4], [40, 30, 20, 10]), -1.0, places=6)

    def test_constant_series_is_not_a_correlation(self):
        self.assertEqual(spearman([1, 2, 3], [5, 5, 5]), 0.0)

    def test_ties_do_not_break_the_ranking(self):
        self.assertGreater(spearman([1, 1, 2, 3], [5, 5, 9, 20]), 0.8)

    def test_degenerate_inputs(self):
        self.assertEqual(spearman([], []), 0.0)
        self.assertEqual(spearman([1], [1]), 0.0)
        self.assertEqual(spearman([1, 2], [1]), 0.0)


class RampTests(unittest.TestCase):
    def test_reward_growing_with_delay_is_ramping(self):
        events = series([100, 400, 900, 1600, 3200, 6400], lambda g: g * 10**12)
        verdict, correlation = detect_ramp(events)
        self.assertEqual(verdict, "ramping")
        self.assertGreater(correlation, 0.9)

    def test_fixed_reward_is_flat(self):
        events = series([100, 400, 900, 1600, 3200, 6400], lambda g: 10**15)
        self.assertEqual(detect_ramp(events)[0], "flat")

    def test_too_few_payouts_is_unknown_not_flat(self):
        # Three points cannot distinguish a ramp from noise.
        self.assertEqual(detect_ramp(series([100, 400], lambda g: g * 10**12))[0], "unknown")

    def test_out_of_order_events_are_sorted_first(self):
        events = series([100, 400, 900, 1600, 3200, 6400], lambda g: g * 10**12)
        self.assertEqual(detect_ramp(list(reversed(events)))[0], "ramping")


class ResurrectionTests(unittest.TestCase):
    def test_break_even_is_reward_per_gas(self):
        # 1_000_000 gwei of reward over 100k gas breaks even at 10 gwei.
        result = analyse([event(0, 10 * GWEI * 100_000)], current_gas_price_wei=GWEI)
        self.assertEqual(result.break_even_gas_wei, 10 * GWEI)

    def test_marginal_then_comfortable_now_is_a_resurrection(self):
        # Paid at 10 gwei when break-even was 10 gwei; gas is 1 gwei today.
        events = [event(i, 10 * GWEI * 100_000, gas_price=10 * GWEI) for i in range(3)]
        result = analyse(events, current_gas_price_wei=GWEI)
        self.assertTrue(result.resurrection)
        self.assertTrue(result.profitable_now)
        self.assertEqual(result.margin_now, 10.0)

    def test_still_comfortable_back_then_is_not_a_resurrection(self):
        # Break-even 100 gwei while gas was 10: it was always profitable.
        events = [event(i, 100 * GWEI * 100_000, gas_price=10 * GWEI) for i in range(3)]
        self.assertFalse(analyse(events, current_gas_price_wei=GWEI).resurrection)

    def test_unprofitable_today_is_reported_as_such(self):
        events = [event(i, GWEI * 100_000, gas_price=GWEI) for i in range(3)]
        result = analyse(events, current_gas_price_wei=50 * GWEI)
        self.assertFalse(result.profitable_now)
        self.assertFalse(result.resurrection)

    def test_missing_gas_data_does_not_raise(self):
        self.assertEqual(analyse([], 0).break_even_gas_wei, 0)
        self.assertEqual(analyse([event(0, 0, gas_used=0)], GWEI).break_even_gas_wei, 0)

    def test_no_current_gas_price_leaves_margin_unset(self):
        result = analyse([event(0, 10 * GWEI * 100_000)], current_gas_price_wei=0)
        self.assertEqual(result.margin_now, 0.0)
        self.assertFalse(result.profitable_now)


class RankingTests(unittest.TestCase):
    def test_ramping_method_outranks_a_better_worded_flat_one(self):
        ramping = series([100, 400, 900, 1600, 3200, 6400], lambda g: g * 10**12)
        flat = [
            RewardEvent("0x", 1, i * 100, f"0x{i}", "0x2222", "keeperRewardBounty()",
                        10**15, 100_000, 100_000 * 10 * GWEI, 0, False)
            for i in range(6)
        ]
        source = "function keeperRewardBounty() { bounty keeper reward executor }"
        summaries = summarize_methods(ramping + flat, source, current_gas_price_wei=GWEI)
        self.assertEqual(summaries[0].method_id, "0x1111")
        self.assertEqual(summaries[0].economics["ramp"], "ramping")


if __name__ == "__main__":
    unittest.main()
