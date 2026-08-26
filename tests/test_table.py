import unittest

from dustkeeper.reporting import build_candidate_rows, render_csv_table, render_markdown_table


def scan(**method):
    base = {
        "method_id": "0x1111", "function_name": "settle(uint256)", "events": 4,
        "unique_callers": 3, "total_reward_wei": 10**16, "median_reward_wei": 10**15,
        "total_historical_net_wei": 10**15, "first_seen": 1700000000, "last_seen": 1700009000,
        "median_gap_seconds": 100, "keyword_score": 30, "warnings": [],
        "net_excludes_l1_data_fee": False,
    }
    base.update(method)
    return {
        "chain": "base", "address": "0xabc", "contract_name": "C",
        "report": {"chain": "base", "address": "0xabc", "method_summaries": [base]},
    }


class TableTests(unittest.TestCase):
    def test_replay_columns_are_dashes_without_replay_data(self):
        rows = build_candidate_rows([scan()], {})
        self.assertEqual(rows[0]["replay"], "-")
        self.assertEqual(rows[0]["alt_replay"], "-")

    def test_replay_outcomes_are_joined_by_selector(self):
        replays = {("base", "0xabc"): {"0x1111": {"original_success": True, "alt_success": True}}}
        rows = build_candidate_rows([scan()], replays)
        self.assertEqual(rows[0]["replay"], "yes")
        self.assertEqual(rows[0]["alt_replay"], "yes")

    def test_alt_caller_success_ranks_first(self):
        scans = [scan(), scan(method_id="0x2222", keyword_score=99)]
        scans[1]["report"]["method_summaries"][0]["method_id"] = "0x2222"
        merged = {
            "chain": "base", "address": "0xabc", "contract_name": "C",
            "report": {"chain": "base", "address": "0xabc", "method_summaries": [
                scans[0]["report"]["method_summaries"][0],
                scans[1]["report"]["method_summaries"][0],
            ]},
        }
        replays = {("base", "0xabc"): {"0x1111": {"original_success": True, "alt_success": True}}}
        rows = build_candidate_rows([merged], replays)
        # 0x1111 has a lower keyword score but proven alt-caller replay, so it leads.
        self.assertEqual(rows[0]["method_id"], "0x1111")

    def test_flags_surface_l1_and_access_control(self):
        rows = build_candidate_rows([scan(
            net_excludes_l1_data_fee=True,
            warnings=["function context contains access-control clue: onlyowner"],
        )], {})
        self.assertIn("no-l1-fee", rows[0]["flags"])
        self.assertIn("access-control-clue", rows[0]["flags"])

    def test_thresholds_drop_thin_evidence(self):
        self.assertEqual(build_candidate_rows([scan()], {}, min_callers=4), [])
        self.assertEqual(build_candidate_rows([scan()], {}, min_payouts=5), [])

    def test_renderers_emit_all_columns(self):
        rows = build_candidate_rows([scan()], {})
        self.assertIn("| chain |", render_markdown_table(rows))
        self.assertIn("alt_replay", render_csv_table(rows).splitlines()[0])
        self.assertIn("No candidate rows", render_markdown_table([]))


class ProbeColumnTests(unittest.TestCase):
    def _probe(self, **over):
        base = {"has_code": True, "balance_wei": 10**18, "work_signal": "yes", "kill_reason": None}
        base.update(over)
        return {("base", "0xabc"): base}

    def test_probe_columns_are_populated(self):
        rows = build_candidate_rows([scan()], {}, self._probe())
        self.assertEqual(rows[0]["alive"], "yes")
        self.assertEqual(rows[0]["work_now"], "yes")
        self.assertEqual(rows[0]["balance"], "1.00000000")

    def test_unprobed_rows_are_flagged_not_hidden(self):
        rows = build_candidate_rows([scan()], {}, {})
        self.assertEqual(rows[0]["alive"], "-")
        self.assertIn("unprobed", rows[0]["flags"])

    def test_only_live_drops_dead_contracts(self):
        killed = self._probe(has_code=False, work_signal="no", kill_reason="no runtime code")
        self.assertEqual(build_candidate_rows([scan()], {}, killed, only_live=True), [])

    def test_only_live_drops_unfunded_contracts(self):
        self.assertEqual(
            build_candidate_rows([scan()], {}, self._probe(balance_wei=0), only_live=True), []
        )

    def test_only_live_drops_empty_queues(self):
        self.assertEqual(
            build_candidate_rows([scan()], {}, self._probe(work_signal="no"), only_live=True), []
        )

    def test_only_live_keeps_precursor_rows(self):
        # Blocked on something is a lead; only a consumed queue is a kill.
        rows = build_candidate_rows([scan()], {}, self._probe(work_signal="precursor"), only_live=True)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["work_now"], "precursor")

    def test_precursor_ranks_above_plain_history(self):
        other = scan()
        other["address"] = other["report"]["address"] = "0xdead"
        other["report"]["method_summaries"][0]["keyword_score"] = 99
        probes = {
            ("base", "0xabc"): {"has_code": True, "balance_wei": 10**18,
                                "work_signal": "precursor", "kill_reason": None},
            ("base", "0xdead"): {"has_code": True, "balance_wei": 10**18,
                                 "work_signal": "unknown", "kill_reason": None},
        }
        rows = build_candidate_rows([scan(), other], {}, probes)
        self.assertEqual(rows[0]["address"], "0xabc")

    def test_only_live_keeps_unprobed_rows(self):
        # Absence of a probe is not a negative result.
        self.assertEqual(len(build_candidate_rows([scan()], {}, {}, only_live=True)), 1)

    def test_work_now_outranks_a_proven_replay(self):
        rich = scan()
        rich["report"]["method_summaries"][0]["keyword_score"] = 99
        rich["address"] = "0xdead"
        rich["report"]["address"] = "0xdead"
        merged = [scan(), rich]
        replays = {("base", "0xdead"): {"0x1111": {"original_success": True, "alt_success": True}}}
        probes = {
            ("base", "0xabc"): {"has_code": True, "balance_wei": 10**18, "work_signal": "yes", "kill_reason": None},
            ("base", "0xdead"): {"has_code": True, "balance_wei": 10**18, "work_signal": "no", "kill_reason": None},
        }
        rows = build_candidate_rows(merged, replays, probes)
        # 0xdead has a higher score AND a proven alt-caller replay, but its queue
        # is empty; 0xabc says it has work right now, so it leads.
        self.assertEqual(rows[0]["address"], "0xabc")

    def test_idle_days_is_computed_from_last_payout(self):
        now = 1700009000 + 86400 * 30
        rows = build_candidate_rows([scan()], {}, {}, now=now)
        self.assertEqual(rows[0]["idle_days"], "30")


class AbandonmentTests(unittest.TestCase):
    """The filter that separates the thesis from the noise.

    Seed sampling selects contracts that were busy in the chosen era, and busy
    contracts are usually still busy: large live systems whose balances belong
    to their users. A mechanism that paid a caller last week has a keeper.
    """

    def _scan_last_paid(self, days_ago, now):
        return scan(last_seen=now - days_ago * 86400)

    def test_recently_paying_methods_are_flagged_as_still_active(self):
        now = 1_800_000_000
        rows = build_candidate_rows([self._scan_last_paid(10, now)], {}, {}, now=now)
        self.assertIn("still-active", rows[0]["flags"])

    def test_long_dormant_methods_are_not_flagged(self):
        now = 1_800_000_000
        rows = build_candidate_rows([self._scan_last_paid(900, now)], {}, {}, now=now)
        self.assertNotIn("still-active", rows[0]["flags"])

    def test_min_idle_days_drops_contracts_that_still_have_a_keeper(self):
        now = 1_800_000_000
        scans = [self._scan_last_paid(10, now)]
        self.assertEqual(build_candidate_rows(scans, {}, {}, min_idle_days=365, now=now), [])

    def test_min_idle_days_keeps_dormant_contracts(self):
        now = 1_800_000_000
        scans = [self._scan_last_paid(900, now)]
        self.assertEqual(len(build_candidate_rows(scans, {}, {}, min_idle_days=365, now=now)), 1)

    def test_unknown_last_seen_is_dropped_when_filtering_on_idleness(self):
        # An unknown age cannot be shown to be dormant.
        scans = [scan(last_seen=0)]
        self.assertEqual(build_candidate_rows(scans, {}, {}, min_idle_days=365), [])


class NewFalsePositiveFlagsTests(unittest.TestCase):
    """The two classes the first real scan exposed: owner-only withdrawals
    (unique_callers=1) and self-service withdrawals (WETH-shaped)."""

    def test_single_caller_is_flagged(self):
        rows = build_candidate_rows([scan(unique_callers=1)], {}, {})
        self.assertIn("single-caller", rows[0]["flags"])

    def test_diverse_callers_are_not_flagged_single_caller(self):
        rows = build_candidate_rows([scan(unique_callers=5)], {}, {})
        self.assertNotIn("single-caller", rows[0]["flags"])

    def test_self_service_flag_passes_through_from_the_summary(self):
        rows = build_candidate_rows([scan(self_service=True)], {}, {})
        self.assertIn("self-service", rows[0]["flags"])

    def test_single_caller_and_self_service_rank_below_a_clean_row(self):
        clean = scan()
        clean["report"]["method_summaries"][0]["method_id"] = "0xclean"
        flawed = scan(unique_callers=1, self_service=True, keyword_score=99)
        flawed["report"]["method_summaries"][0]["method_id"] = "0xflawed"
        merged = {
            "chain": "base", "address": "0xabc", "contract_name": "C",
            "report": {"chain": "base", "address": "0xabc", "method_summaries": [
                clean["report"]["method_summaries"][0],
                flawed["report"]["method_summaries"][0],
            ]},
        }
        rows = build_candidate_rows([merged], {}, {})
        self.assertEqual(rows[0]["method_id"], "0xclean")


if __name__ == "__main__":
    unittest.main()
