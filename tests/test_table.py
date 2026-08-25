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


if __name__ == "__main__":
    unittest.main()
