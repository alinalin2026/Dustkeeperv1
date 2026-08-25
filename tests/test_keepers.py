import unittest

from dustkeeper.keepers import DAY, new_targets, profile_keeper

NOW = 1_800_000_000
BOT = "0xbot"


def call(to, ts, selector="0x11112222", sender=BOT, error="0"):
    return {
        "from": sender, "to": to, "timeStamp": str(ts), "isError": error,
        "methodId": selector, "input": selector + "00" * 32,
    }


def repetitive(target, count, end_ts, selector="0x11112222", sender=BOT):
    return [call(target, end_ts - i * 3600, selector, sender=sender) for i in range(count)]


class ClassificationTests(unittest.TestCase):
    def test_silent_repetitive_caller_is_abandoned(self):
        txs = repetitive("0xc1", 200, NOW - 700 * DAY)
        profile = profile_keeper(BOT, txs, now=NOW, serviced={"0xc1"})
        self.assertEqual(profile.verdict, "abandoned")
        self.assertEqual(profile.total_calls, 200)
        self.assertGreater(profile.silent_days, 600)

    def test_recently_active_keeper_is_active(self):
        txs = repetitive("0xc1", 200, NOW - 5 * DAY)
        self.assertEqual(profile_keeper(BOT, txs, now=NOW, serviced={"0xc1"}).verdict, "active")

    def test_low_volume_wallet_is_not_a_keeper(self):
        txs = repetitive("0xc1", 4, NOW - 700 * DAY)
        profile = profile_keeper(BOT, txs, now=NOW, serviced={"0xc1"})
        self.assertEqual(profile.verdict, "not_keeper")
        self.assertIn("does not look automated", profile.reason)

    def test_diverse_wallet_is_not_a_keeper(self):
        # A human wallet: many calls, but no repeated selector.
        txs = [call("0xc%d" % i, NOW - 700 * DAY - i, f"0x{i:08x}") for i in range(60)]
        self.assertEqual(profile_keeper(BOT, txs, now=NOW, serviced=set()).verdict, "not_keeper")

    def test_wallet_still_working_elsewhere_is_migrated_not_abandoned(self):
        """The discriminator that matters.

        A wallet that quit entirely may have left work behind. A wallet still
        running that deliberately stopped calling these contracts is evidence
        those contracts have nothing left. Conflating the two sends you digging
        empty holes.
        """
        txs = repetitive("0xold", 100, NOW - 700 * DAY) + repetitive("0xnew", 100, NOW - 2 * DAY)
        profile = profile_keeper(BOT, txs, now=NOW, serviced={"0xold"})
        self.assertEqual(profile.verdict, "migrated")
        self.assertIn("stopped calling", profile.reason)

    def test_wallet_dead_everywhere_is_abandoned_even_with_several_targets(self):
        txs = repetitive("0xold", 100, NOW - 700 * DAY) + repetitive("0xnew", 100, NOW - 400 * DAY)
        profile = profile_keeper(BOT, txs, now=NOW, serviced={"0xold"})
        self.assertEqual(profile.verdict, "abandoned")

    def test_silence_is_measured_against_the_paying_contracts(self):
        # Busy elsewhere yesterday, but has not touched its payer in 700 days.
        txs = repetitive("0xold", 100, NOW - 700 * DAY) + repetitive("0xnew", 100, NOW - DAY)
        profile = profile_keeper(BOT, txs, now=NOW, serviced={"0xold"})
        self.assertGreater(profile.silent_days, 600)

    def test_failed_and_inbound_transactions_are_ignored(self):
        txs = (
            repetitive("0xc1", 200, NOW - 700 * DAY)
            + [call("0xc1", NOW - DAY, error="1")]                       # reverted
            + [call(BOT, NOW - DAY, sender="0xsomeone")]                 # inbound
        )
        profile = profile_keeper(BOT, txs, now=NOW, serviced={"0xc1"})
        self.assertEqual(profile.total_calls, 200)
        self.assertEqual(profile.verdict, "abandoned")

    def test_empty_history_is_survivable(self):
        profile = profile_keeper(BOT, [], now=NOW)
        self.assertEqual(profile.verdict, "not_keeper")
        self.assertEqual(profile.total_calls, 0)


class TargetExpansionTests(unittest.TestCase):
    def _profiles(self):
        abandoned = profile_keeper(BOT, repetitive("0xold", 100, NOW - 700 * DAY)
                                   + repetitive("0xsecret", 100, NOW - 700 * DAY),
                                   now=NOW, serviced={"0xold"})
        active = profile_keeper("0xbot2", repetitive("0xbusy", 100, NOW - DAY, sender="0xbot2"),
                                now=NOW, serviced={"0xbusy"})
        return [abandoned, active]

    def test_new_targets_expand_beyond_the_seed_contract(self):
        targets = new_targets(self._profiles(), known={"0xold"})
        self.assertIn("0xsecret", targets)
        self.assertNotIn("0xold", targets)

    def test_active_keeper_targets_are_excluded_by_default(self):
        # Contracts a live keeper still services are presumably still covered.
        self.assertNotIn("0xbusy", new_targets(self._profiles(), known=set()))

    def test_active_keeper_targets_can_be_opted_into(self):
        self.assertIn("0xbusy", new_targets(self._profiles(), known=set(), abandoned_only=False))

    def test_targets_are_deduplicated(self):
        targets = new_targets(self._profiles() * 3, known=set())
        self.assertEqual(len(targets), len(set(targets)))


if __name__ == "__main__":
    unittest.main()
