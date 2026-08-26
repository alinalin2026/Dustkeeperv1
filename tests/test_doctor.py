import unittest
from unittest import mock

from dustkeeper import doctor as doc
from dustkeeper.chains import get_chain
from dustkeeper.doctor import BAD, OK, WARN, render, run_checks

ETH = get_chain("ethereum")


class DoctorTests(unittest.TestCase):
    def _run(self, env, rpc_behaviour=None, anvil=True):
        def fake_rpc(url, method, params=None, timeout=30):
            if rpc_behaviour is None:
                raise RuntimeError("no rpc configured")
            outcome = rpc_behaviour(method, params)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        class FakeEtherscan:
            def __init__(self, *a, **k):
                pass

            def normal_transactions(self, address, max_pages=3):
                if env.get("_etherscan_error"):
                    raise RuntimeError(env["_etherscan_error"])
                return []

        with mock.patch.dict("os.environ", env, clear=True), \
             mock.patch.object(doc, "rpc", side_effect=fake_rpc), \
             mock.patch.object(doc, "Etherscan", FakeEtherscan), \
             mock.patch.object(doc.shutil, "which", return_value="/usr/bin/anvil" if anvil else None):
            return {c.name: c for c in run_checks(ETH)}

    def test_missing_keys_are_named_individually(self):
        checks = self._run({})
        self.assertEqual(checks["Etherscan key"].status, BAD)
        self.assertIn("ETHERSCAN_API_KEY", checks["Etherscan key"].detail)
        self.assertEqual(checks["RPC url"].status, BAD)
        self.assertIn("RPC_URL_ETHEREUM", checks["RPC url"].detail)

    def test_invalid_key_is_distinguished_from_a_network_block(self):
        bad_key = self._run({"ETHERSCAN_API_KEY": "x", "_etherscan_error": "Invalid API Key"})
        self.assertIn("key rejected", bad_key["Etherscan"].detail)

        blocked = self._run({"ETHERSCAN_API_KEY": "x", "_etherscan_error": "Tunnel connection failed"})
        self.assertIn("network blocked", blocked["Etherscan"].detail)

    def test_rate_limit_is_a_warning_not_a_failure(self):
        checks = self._run({"ETHERSCAN_API_KEY": "x", "_etherscan_error": "Max rate limit reached"})
        self.assertEqual(checks["Etherscan"].status, WARN)

    def test_wrong_chain_endpoint_is_caught(self):
        checks = self._run(
            {"ETHERSCAN_API_KEY": "x", "RPC_URL_ETHEREUM": "http://rpc"},
            rpc_behaviour=lambda m, p: hex(8453) if m == "eth_chainId" else "0x1",
        )
        self.assertEqual(checks["RPC chain"].status, BAD)
        self.assertIn("expected 1", checks["RPC chain"].detail)

    def test_healthy_archive_node_passes(self):
        checks = self._run(
            {"ETHERSCAN_API_KEY": "x", "RPC_URL_ETHEREUM": "http://rpc"},
            rpc_behaviour=lambda m, p: hex(1) if m == "eth_chainId" else hex(21_000_000),
        )
        self.assertEqual(checks["RPC"].status, OK)
        self.assertEqual(checks["Archive state"].status, OK)

    def test_non_archive_node_warns_without_blocking(self):
        def behaviour(method, params):
            if method == "eth_chainId":
                return hex(1)
            if method == "eth_getBalance" and params[1] != "latest":
                return RuntimeError("missing trie node")
            return hex(21_000_000)

        checks = self._run(
            {"ETHERSCAN_API_KEY": "x", "RPC_URL_ETHEREUM": "http://rpc"}, rpc_behaviour=behaviour
        )
        self.assertEqual(checks["Archive state"].status, WARN)
        self.assertIn("replay --historical will not", checks["Archive state"].detail)

    def test_missing_anvil_is_only_a_warning(self):
        checks = self._run({"ETHERSCAN_API_KEY": "x"}, anvil=False)
        self.assertEqual(checks["anvil"].status, WARN)

    def test_render_summarises_blocking_problems(self):
        self.assertIn("2 blocking problem", render(list(self._run({}).values())))
        healthy = self._run(
            {"ETHERSCAN_API_KEY": "x", "RPC_URL_ETHEREUM": "http://rpc"},
            rpc_behaviour=lambda m, p: hex(1) if m == "eth_chainId" else hex(9),
        )
        self.assertIn("Ready to scan", render(list(healthy.values())))


if __name__ == "__main__":
    unittest.main()


class ChainPlanTests(unittest.TestCase):
    """A free key covers Ethereum only; scanning another chain fails uniformly.

    Forty identical failures in a row is a configuration problem, not forty
    contract problems, and it should be reported as one.
    """

    def test_plan_error_names_the_chain(self):
        from dustkeeper.chains import get_chain

        class Rejecting:
            def __init__(self, *a, **k):
                pass

            def normal_transactions(self, address, max_pages=3):
                raise RuntimeError(
                    "Etherscan error: NOTOK: Free API access is not supported for this chain."
                )

        with mock.patch.dict("os.environ", {"ETHERSCAN_API_KEY": "x"}, clear=True), \
             mock.patch.object(doc, "Etherscan", Rejecting), \
             mock.patch.object(doc.shutil, "which", return_value=None):
            checks = {c.name: c for c in run_checks(get_chain("base"))}
        self.assertEqual(checks["Etherscan"].status, BAD)
        self.assertIn("8453", checks["Etherscan"].detail)

    def test_render_names_the_chain_that_was_checked(self):
        self.assertIn("(chain: base)", render([], "base"))
        self.assertNotIn("chain:", render([]))
