import unittest
from unittest import mock

from dustkeeper import sampler
from dustkeeper.sampler import (
    collect_selector_activity,
    sample_block_windows,
    find_block_by_timestamp,
    parse_date,
    rank_keeper_shaped,
    sample_block_numbers,
    unique_addresses,
)


def tx(to, sender, selector="0x11112222", value="0x0"):
    return {"to": to, "from": sender, "input": selector + "00" * 32, "value": value}


def block(txs):
    return {"transactions": txs, "timestamp": "0x0"}


class DateAndRangeTests(unittest.TestCase):
    def test_date_parses_as_utc(self):
        self.assertEqual(parse_date("1970-01-02"), 86400)

    def test_sampling_is_evenly_spaced_and_inclusive(self):
        numbers = sample_block_numbers(1000, 2000, 5)
        self.assertEqual(numbers[0], 1000)
        self.assertEqual(numbers[-1], 2000)
        self.assertEqual(len(numbers), 5)

    def test_sampling_never_exceeds_the_available_blocks(self):
        self.assertEqual(sample_block_numbers(10, 13, 500), [10, 11, 12, 13])

    def test_reversed_range_is_tolerated(self):
        self.assertEqual(sample_block_numbers(2000, 1000, 3)[0], 1000)


class BlockSearchTests(unittest.TestCase):
    def test_binary_search_finds_first_block_at_or_after_target(self):
        # Block N has timestamp N * 10.
        with mock.patch.object(sampler, "rpc", side_effect=lambda u, m, p=None, timeout=30:
                               {"timestamp": hex(int(p[0], 16) * 10)}):
            self.assertEqual(find_block_by_timestamp("http://rpc", 5000, 10_000), 500)

    def test_search_is_logarithmic_not_linear(self):
        calls = []

        def counting(url, method, params=None, timeout=30):
            calls.append(params[0])
            return {"timestamp": hex(int(params[0], 16) * 10)}

        with mock.patch.object(sampler, "rpc", side_effect=counting):
            find_block_by_timestamp("http://rpc", 5000, 1_000_000)
        self.assertLess(len(calls), 40)


class WindowTests(unittest.TestCase):
    def test_windows_are_contiguous(self):
        numbers = sample_block_windows(1000, 2000, 4, 5)
        self.assertEqual(numbers[:5], [1000, 1001, 1002, 1003, 1004])
        self.assertEqual(len(numbers), 20)

    def test_windows_stay_inside_the_era(self):
        numbers = sample_block_windows(1000, 2000, 4, 5)
        self.assertGreaterEqual(min(numbers), 1000)
        self.assertLessEqual(max(numbers), 2000)

    def test_a_tiny_era_does_not_explode(self):
        numbers = sample_block_windows(100, 103, 10, 12)
        self.assertEqual(numbers, [100, 101, 102, 103])


class ActivityTests(unittest.TestCase):
    def _collect(self, blocks):
        with mock.patch.object(sampler, "rpc", side_effect=lambda u, m, p=None, timeout=30:
                               blocks[int(p[0], 16)]):
            return collect_selector_activity("http://rpc", sorted(blocks))

    def test_distinct_senders_accumulate_across_blocks(self):
        activity = self._collect({
            1: block([tx("0xC", "0xa"), tx("0xC", "0xb")]),
            2: block([tx("0xC", "0xc")]),
        })
        entry = activity[("0xc", "0x11112222")]
        self.assertEqual((entry.calls, entry.distinct_senders), (3, 3))

    def test_currency_sent_in_is_tracked_separately(self):
        activity = self._collect({
            1: block([tx("0xC", "0xa"), tx("0xC", "0xb", value="0x64")]),
        })
        entry = activity[("0xc", "0x11112222")]
        self.assertEqual((entry.calls, entry.zero_value_calls), (2, 1))

    def test_plain_transfers_are_ignored(self):
        activity = self._collect({1: block([{"to": "0xC", "from": "0xa", "input": "0x"}])})
        self.assertEqual(activity, {})

    def test_contract_creations_are_ignored(self):
        activity = self._collect({1: block([{"to": None, "from": "0xa", "input": "0x6060"}])})
        self.assertEqual(activity, {})

    def test_a_failed_block_fetch_does_not_abort_the_sample(self):
        def flaky(url, method, params=None, timeout=30):
            if int(params[0], 16) == 1:
                raise RuntimeError("timeout")
            return block([tx("0xC", "0xa")])

        with mock.patch.object(sampler, "rpc", side_effect=flaky):
            activity = collect_selector_activity("http://rpc", [1, 2])
        self.assertEqual(len(activity), 1)


class RankingTests(unittest.TestCase):
    def _activity(self, spec, calls=None):
        out = {}
        for (addr, sel), senders in spec.items():
            entry = sampler.SelectorActivity(address=addr, selector=sel)
            entry.senders = set(senders)
            entry.calls = calls if calls is not None else len(senders)
            entry.zero_value_calls = entry.calls
            out[(addr, sel)] = entry
        return out

    def test_single_sender_selectors_are_dropped(self):
        # One operator repeating a call proves nothing about permissionlessness.
        activity = self._activity({("0xa", "0x1"): ["0xbot"]}, calls=50)
        self.assertEqual(rank_keeper_shaped(activity), [])

    def test_a_crowd_each_acting_once_is_dropped(self):
        """The failure the first real run exposed.

        USDT transfer showed 2726 senders at 1.7 calls each and Uniswap swaps
        1.05 -- a crowd of users doing a thing once, not a bounty.
        """
        activity = self._activity({("0xusdt", "0xa9059cbb"): [f"0x{i}" for i in range(2726)]},
                                  calls=4602)
        self.assertEqual(rank_keeper_shaped(activity), [])

    def test_repetition_by_a_few_addresses_ranks_highest(self):
        activity = self._activity({
            ("0xcrowd", "0x1"): [f"0x{i}" for i in range(40)],   # 40 senders, 44 calls
            ("0xbots", "0x1"): ["0xa", "0xb", "0xc"],            # 3 senders, 120 calls
        }, calls=44)
        activity[("0xbots", "0x1")].calls = 120
        self.assertEqual(rank_keeper_shaped(activity)[0].address, "0xbots")

    def test_calls_that_send_currency_in_rank_below_calls_that_do_not(self):
        activity = self._activity({
            ("0xpays", "0x1"): ["0xa", "0xb"],
            ("0xearns", "0x1"): ["0xa", "0xb"],
        }, calls=20)
        activity[("0xpays", "0x1")].zero_value_calls = 0
        activity[("0xearns", "0x1")].zero_value_calls = 20
        self.assertEqual(rank_keeper_shaped(activity)[0].address, "0xearns")

    def test_addresses_are_deduplicated_across_selectors(self):
        activity = self._activity({
            ("0xa", "0x1"): ["0x1", "0x2", "0x3", "0x4"],
            ("0xa", "0x2"): ["0x1", "0x2", "0x3"],
        }, calls=40)
        self.assertEqual(unique_addresses(rank_keeper_shaped(activity), 10), ["0xa"])

    def test_limit_is_respected(self):
        activity = self._activity({(f"0x{i}", "0x1"): ["0xa", "0xb", "0xc"] for i in range(10)},
                                  calls=30)
        self.assertEqual(len(unique_addresses(rank_keeper_shaped(activity), 4)), 4)


if __name__ == "__main__":
    unittest.main()
