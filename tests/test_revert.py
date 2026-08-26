"""Revert reasons are evidence, not errors.

"already settled" means a job is consumed. "epoch not closed" means the reward
is real and something else has to happen first. Collapsing both into "call
failed" throws away the only cheap signal that distinguishes a dead end from a
lead, which is what every terminal-reward scanner does.
"""

import unittest
from unittest import mock

from dustkeeper import probe as probe_mod
from dustkeeper.abi import decode_revert
from dustkeeper.net import RpcError
from dustkeeper.probe import classify_revert, probe_contract, probe_reward_calls


def error_string(message: str) -> str:
    raw = message.encode()
    return (
        "0x08c379a0"
        + (32).to_bytes(32, "big").hex()
        + len(raw).to_bytes(32, "big").hex()
        + raw.hex().ljust(((len(raw) + 31) // 32) * 64, "0")
    )


class DecodeTests(unittest.TestCase):
    def test_decodes_require_message(self):
        self.assertEqual(decode_revert(error_string("epoch not closed")), "epoch not closed")

    def test_decodes_from_nested_node_payloads(self):
        payload = error_string("already settled")
        self.assertEqual(decode_revert({"data": payload}), "already settled")
        self.assertEqual(
            decode_revert({"originalError": {"data": payload}}), "already settled"
        )

    def test_decodes_panic_code(self):
        self.assertEqual(decode_revert("0x4e487b71" + (17).to_bytes(32, "big").hex()), "panic(0x11)")

    def test_unknown_payloads_do_not_raise(self):
        for value in ("0xdeadbeef", "0x", "", None, 42, {}):
            self.assertIsNone(decode_revert(value))

    def test_long_message_survives_padding(self):
        message = "settlement period has not elapsed for this epoch yet, try later"
        self.assertEqual(decode_revert(error_string(message)), message)


class ClassifyTests(unittest.TestCase):
    def test_consumed_job(self):
        for text in ("already settled", "Already claimed", "nothing to harvest"):
            self.assertEqual(classify_revert(text), "done", text)

    def test_precursor_blockers(self):
        for text in ("epoch not closed", "too early", "cooldown active", "oracle is stale"):
            self.assertEqual(classify_revert(text), "precursor", text)

    def test_permission_gates(self):
        for text in ("only keeper", "caller is not the owner", "NOT_WHITELISTED"):
            self.assertEqual(classify_revert(text), "permissioned", text)

    def test_paused_contract(self):
        self.assertEqual(classify_revert("Pausable: paused"), "paused")

    def test_unrecognised_and_missing(self):
        self.assertEqual(classify_revert("SafeMath: subtraction overflow"), "unknown")
        self.assertEqual(classify_revert(None), "unknown")


class RewardCallProbeTests(unittest.TestCase):
    def _probe(self, behaviour):
        def fake_rpc(url, method, params=None, timeout=30):
            outcome = behaviour(params[0]["data"])
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        with mock.patch.object(probe_mod, "rpc", side_effect=fake_rpc):
            return probe_reward_calls("http://rpc", "0xabc", [("0x1111", "0x1111" + "00" * 32)])

    def test_successful_call_from_a_fresh_address_is_callable(self):
        result = self._probe(lambda data: "0x")[0]
        self.assertTrue(result["succeeded"])
        self.assertEqual(result["classification"], "callable")

    def test_revert_reason_is_captured_and_classified(self):
        result = self._probe(
            lambda data: RpcError("eth_call", {"message": "execution reverted",
                                               "data": error_string("epoch not closed")})
        )[0]
        self.assertFalse(result["succeeded"])
        self.assertEqual(result["revert_reason"], "epoch not closed")
        self.assertEqual(result["classification"], "precursor")

    def test_falls_back_to_the_rpc_message_when_undecodable(self):
        result = self._probe(
            lambda data: RpcError("eth_call", {"message": "execution reverted: only keeper"})
        )[0]
        self.assertEqual(result["classification"], "permissioned")

    def test_empty_calldata_is_skipped(self):
        with mock.patch.object(probe_mod, "rpc") as call:
            self.assertEqual(probe_reward_calls("http://rpc", "0xabc", [("0x1111", "")]), [])
            call.assert_not_called()


class WorkSignalTests(unittest.TestCase):
    def _run(self, reward_behaviour):
        def fake_rpc(url, method, params=None, timeout=30):
            if method == "eth_getCode":
                return "0x60"
            if method == "eth_getBalance":
                return hex(10**18)
            outcome = reward_behaviour(params[0].get("data", ""))
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        with mock.patch.object(probe_mod, "rpc", side_effect=fake_rpc):
            return probe_contract(
                "http://rpc", "base", "0xabc", None, [("0x1111", "0x1111" + "00" * 32)]
            )

    def test_callable_reward_is_the_strongest_signal(self):
        self.assertEqual(self._run(lambda d: "0x").work_signal, "yes")

    def test_blocked_reward_yields_precursor_not_no(self):
        result = self._run(
            lambda d: RpcError("eth_call", {"data": error_string("epoch not closed")})
        )
        self.assertEqual(result.work_signal, "precursor")

    def test_consumed_reward_yields_no(self):
        result = self._run(lambda d: RpcError("eth_call", {"data": error_string("already settled")}))
        self.assertEqual(result.work_signal, "no")

    def test_fully_permissioned_contract_is_killed(self):
        result = self._run(lambda d: RpcError("eth_call", {"data": error_string("only keeper")}))
        self.assertIn("permission-gated", result.kill_reason)


if __name__ == "__main__":
    unittest.main()


class SenderBoundRewardTests(unittest.TestCase):
    """The real case a live run surfaced: 28 distinct historical callers across
    a contract's whole history, yet each individual call is restricted to the
    one address that created that specific job. Diverse callers over time is
    not the same claim as any one call being open to an arbitrary caller."""

    def test_invalid_withdrawal_sender_is_permissioned(self):
        self.assertEqual(classify_revert("Invalid withdrawal sender"), "permissioned")

    def test_recipient_and_beneficiary_checks_are_permissioned(self):
        for text in ("invalid recipient", "beneficiary mismatch", "wrong recipient"):
            self.assertEqual(classify_revert(text), "permissioned", text)
