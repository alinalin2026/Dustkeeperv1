import unittest
from unittest import mock

from dustkeeper import l1fee
from dustkeeper.etherscan import Etherscan, pagination_truncated
from dustkeeper.magnifier import find_native_caller_rewards, summarize_methods
from dustkeeper.models import RewardEvent


def event(tx_hash="0xaaa", net=1000, l1_known=False):
    return RewardEvent(
        tx_hash=tx_hash, block_number=1, timestamp=1, caller="0xc", method_id="0x1111",
        function_name="settle()", reward_wei=5000, gas_used=100, gas_cost_wei=4000, net_wei=net,
        caller_sent_native=False, l1_fee_known=l1_known,
    )


class L1FeeTests(unittest.TestCase):
    def test_l1_fee_is_subtracted_from_net(self):
        events = [event(net=1000)]
        with mock.patch.object(l1fee, "rpc", return_value={"l1Fee": hex(600)}):
            enriched, errors = l1fee.enrich_l1_fees("http://rpc", events, limit=10)
        self.assertEqual((enriched, errors), (1, []))
        self.assertEqual(events[0].l1_fee_wei, 600)
        self.assertEqual(events[0].net_wei, 400)

    def test_l1_fee_can_flip_a_payout_to_a_loss(self):
        events = [event(net=100)]
        with mock.patch.object(l1fee, "rpc", return_value={"l1Fee": hex(900)}):
            l1fee.enrich_l1_fees("http://rpc", events, limit=10)
        self.assertLess(events[0].net_wei, 0)

    def test_rpc_failure_does_not_abort_the_scan(self):
        events = [event()]
        with mock.patch.object(l1fee, "rpc", side_effect=RuntimeError("boom")):
            enriched, errors = l1fee.enrich_l1_fees("http://rpc", events, limit=10)
        self.assertEqual(enriched, 0)
        self.assertEqual(len(errors), 1)
        self.assertEqual(events[0].net_wei, 1000)

    def test_limit_caps_receipt_lookups(self):
        events = [event(tx_hash=f"0x{i}") for i in range(5)]
        with mock.patch.object(l1fee, "rpc", return_value={"l1Fee": "0x1"}) as call:
            enriched, _ = l1fee.enrich_l1_fees("http://rpc", events, limit=2)
        self.assertEqual((enriched, call.call_count), (2, 2))


class OpStackWarningTests(unittest.TestCase):
    def test_unknown_l1_fee_is_flagged_on_the_summary(self):
        events = find_native_caller_rewards(
            "0x1111111111111111111111111111111111111111",
            [{"hash": "0xa", "from": "0xcaller", "to": "0x1111111111111111111111111111111111111111",
              "value": "0", "gasPrice": "1", "gasUsed": "1", "isError": "0", "methodId": "0x1111"}],
            [{"hash": "0xa", "from": "0x1111111111111111111111111111111111111111",
              "to": "0xcaller", "value": "500", "isError": "0"}],
            l1_fee_known=False,
        )
        summary = summarize_methods(events, "")[0]
        self.assertTrue(summary.net_excludes_l1_data_fee)
        self.assertTrue(any("L1 data fee" in w for w in summary.warnings))


class ProxyResolutionTests(unittest.TestCase):
    def _client(self, responses):
        client = Etherscan("key", 1)
        client.source = lambda address: responses[address.lower()]  # type: ignore[method-assign]
        return client

    def test_implementation_source_is_scored_for_a_proxy(self):
        client = self._client({
            "0xproxy": {"SourceCode": "contract Proxy { fallback() external {} }", "Proxy": "1",
                        "Implementation": "0xIMPL", "ContractName": "Proxy"},
            "0ximpl": {"SourceCode": "function settle() { payable(msg.sender).transfer(reward); }",
                       "ABI": "[]", "ContractName": "Logic"},
        })
        meta, source, origin = client.resolved_source("0xPROXY")
        self.assertIn("settle", source)
        self.assertEqual(origin, "0xIMPL")
        self.assertEqual(meta["ImplementationContractName"], "Logic")

    def test_non_proxy_keeps_its_own_source(self):
        client = self._client({"0xplain": {"SourceCode": "contract A {}", "Proxy": "0", "Implementation": ""}})
        meta, source, origin = client.resolved_source("0xPLAIN")
        self.assertEqual(source, "contract A {}")
        self.assertEqual(origin, "0xPLAIN")

    def test_unverified_implementation_falls_back_to_the_proxy(self):
        client = self._client({
            "0xproxy": {"SourceCode": "contract Proxy {}", "Proxy": "1", "Implementation": "0xIMPL"},
            "0ximpl": {"SourceCode": "", "ContractName": ""},
        })
        _, source, origin = client.resolved_source("0xPROXY")
        self.assertEqual(source, "contract Proxy {}")
        self.assertEqual(origin, "0xPROXY")


class PaginationTests(unittest.TestCase):
    def test_truncation_is_detected_past_the_ten_thousand_row_cap(self):
        self.assertFalse(pagination_truncated(10))
        self.assertTrue(pagination_truncated(11))

    def test_pages_are_capped_so_etherscan_does_not_error(self):
        client = Etherscan("key", 1)
        calls = []

        def fake_call(**params):
            calls.append(params["page"])
            return [{"hash": f"0x{params['page']}"}] * 1000

        client._call = fake_call  # type: ignore[method-assign]
        client.normal_transactions("0xabc", max_pages=50)
        self.assertEqual(max(calls), 10)


if __name__ == "__main__":
    unittest.main()


class ConfigErrorTests(unittest.TestCase):
    """Key and plan failures are permanent; a batch must stop, not retry each row."""

    def _raise(self, result_text):
        from dustkeeper.etherscan import Etherscan

        client = Etherscan("key", 8453)
        with mock.patch(
            "dustkeeper.etherscan.get_json",
            return_value={"status": "0", "message": "NOTOK", "result": result_text},
        ):
            return client.normal_transactions("0xabc", max_pages=1)

    def test_unsupported_chain_raises_a_config_error(self):
        from dustkeeper.etherscan import EtherscanConfigError

        with self.assertRaises(EtherscanConfigError) as ctx:
            self._raise("Free API access is not supported for this chain. Please upgrade your api plan")
        self.assertIn("8453", str(ctx.exception))
        self.assertIn("--chain ethereum", str(ctx.exception))

    def test_invalid_key_raises_a_config_error(self):
        from dustkeeper.etherscan import EtherscanConfigError

        with self.assertRaises(EtherscanConfigError):
            self._raise("Invalid API Key")

    def test_ordinary_errors_stay_ordinary(self):
        from dustkeeper.etherscan import EtherscanConfigError

        with self.assertRaises(RuntimeError) as ctx:
            self._raise("Something else went wrong")
        self.assertNotIsInstance(ctx.exception, EtherscanConfigError)

    def test_empty_results_are_still_not_errors(self):
        self.assertEqual(self._raise("No transactions found"), [])
