import json
import unittest
from unittest import mock

from dustkeeper import probe
from dustkeeper.probe import candidate_state_views, probe_contract

WORD = lambda n: "0x" + int(n).to_bytes(32, "big").hex()  # noqa: E731

ABI = json.dumps([
    {"type": "function", "name": "pendingJobs", "stateMutability": "view",
     "inputs": [], "outputs": [{"type": "uint256"}]},
    {"type": "function", "name": "totalProcessed", "stateMutability": "view",
     "inputs": [], "outputs": [{"type": "uint256"}]},
    {"type": "function", "name": "owner", "stateMutability": "view",
     "inputs": [], "outputs": [{"type": "address"}]},
    {"type": "function", "name": "pendingAt", "stateMutability": "view",
     "inputs": [{"type": "uint256"}], "outputs": [{"type": "uint256"}]},
    {"type": "function", "name": "settle", "stateMutability": "nonpayable",
     "inputs": [{"type": "uint256"}], "outputs": []},
])


class StateViewSelectionTests(unittest.TestCase):
    def test_only_zero_arg_numeric_views_with_stateful_names_are_probed(self):
        found = dict(candidate_state_views(ABI))
        self.assertEqual(found, {"pendingJobs()": "strong", "totalProcessed()": "weak"})

    def test_functions_taking_arguments_are_excluded(self):
        # Probing pendingAt(uint256) would need a guessed id, and a wrong guess
        # reverts indistinguishably from an empty queue.
        self.assertNotIn("pendingAt(uint256)", dict(candidate_state_views(ABI)))

    def test_malformed_abi_is_survivable(self):
        self.assertEqual(candidate_state_views("not json"), [])
        self.assertEqual(candidate_state_views(""), [])
        self.assertEqual(candidate_state_views('{"not": "a list"}'), [])


class ProbeTests(unittest.TestCase):
    def _run(self, responses, state_views=None):
        """responses: dict keyed by rpc method; eth_call keyed by selector prefix."""
        def fake_rpc(url, method, params=None, timeout=30):
            if method == "eth_call":
                data = params[0]["data"]
                for prefix, value in responses.get("eth_call", {}).items():
                    if data.startswith(prefix):
                        if isinstance(value, Exception):
                            raise value
                        return value
                raise RuntimeError("execution reverted")
            value = responses.get(method)
            if isinstance(value, Exception):
                raise value
            return value

        with mock.patch.object(probe, "rpc", side_effect=fake_rpc):
            return probe_contract("http://rpc", "base", "0xabc", state_views)

    def test_no_runtime_code_kills_immediately(self):
        result = self._run({"eth_getCode": "0x"})
        self.assertFalse(result.has_code)
        self.assertEqual(result.work_signal, "no")
        self.assertIn("self-destructed", result.kill_reason)

    def test_zero_balance_is_recorded_as_a_kill_reason(self):
        result = self._run({"eth_getCode": "0x60", "eth_getBalance": "0x0"})
        self.assertIn("zero native balance", result.kill_reason)

    def test_keeper_interface_returning_true_is_a_work_signal(self):
        from dustkeeper.keccak import selector
        result = self._run({
            "eth_getCode": "0x60",
            "eth_getBalance": hex(10**18),
            "eth_call": {selector("workable()"): WORD(1)},
        })
        self.assertEqual(result.work_signal, "yes")
        self.assertEqual(result.keeper_hits[0]["family"], "keep3r")
        self.assertTrue(result.keeper_hits[0]["work_available"])

    def test_keeper_interface_returning_false_is_not_a_work_signal(self):
        from dustkeeper.keccak import selector
        result = self._run({
            "eth_getCode": "0x60",
            "eth_getBalance": hex(10**18),
            "eth_call": {selector("workable()"): WORD(0)},
        })
        self.assertEqual(result.work_signal, "no")

    def test_strong_state_view_nonzero_is_a_work_signal(self):
        from dustkeeper.keccak import selector
        result = self._run(
            {"eth_getCode": "0x60", "eth_getBalance": hex(10**18),
             "eth_call": {selector("pendingJobs()"): WORD(3)}},
            state_views=[("pendingJobs()", "strong")],
        )
        self.assertEqual(result.work_signal, "yes")

    def test_weak_state_view_nonzero_is_not_a_work_signal(self):
        from dustkeeper.keccak import selector
        result = self._run(
            {"eth_getCode": "0x60", "eth_getBalance": hex(10**18),
             "eth_call": {selector("totalProcessed()"): WORD(9000)}},
            state_views=[("totalProcessed()", "weak")],
        )
        # A lifetime total says nothing about what is still open.
        self.assertEqual(result.work_signal, "no")

    def test_nothing_callable_yields_unknown_not_no(self):
        result = self._run({"eth_getCode": "0x60", "eth_getBalance": hex(10**18)})
        self.assertEqual(result.work_signal, "unknown")

    def test_reverting_call_is_treated_as_absent_not_fatal(self):
        from dustkeeper.keccak import selector
        result = self._run(
            {"eth_getCode": "0x60", "eth_getBalance": hex(10**18),
             "eth_call": {selector("pendingJobs()"): RuntimeError("execution reverted")}},
            state_views=[("pendingJobs()", "strong")],
        )
        self.assertEqual(result.state_reads, [])
        self.assertEqual(result.work_signal, "unknown")

    def test_rpc_failure_on_code_check_is_reported_not_raised(self):
        result = self._run({"eth_getCode": RuntimeError("node down")})
        self.assertFalse(result.has_code)
        self.assertTrue(result.errors)


if __name__ == "__main__":
    unittest.main()
