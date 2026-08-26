"""Known-answer tests pinning Keccak-256.

`hashlib.sha3_256` is a different function (SHA3 pads 0x06, Keccak pads 0x01),
so a wrong implementation here would silently produce plausible-looking but
useless selectors. The selectors below are widely published and independently
checkable.
"""

import hashlib
import unittest

from dustkeeper.abi import canonical_signature
from dustkeeper.keccak import keccak256, selector


class KeccakTests(unittest.TestCase):
    def test_empty_input_vector(self):
        self.assertEqual(
            keccak256(b"").hex(),
            "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470",
        )

    def test_abc_vector(self):
        self.assertEqual(
            keccak256(b"abc").hex(),
            "4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45",
        )

    def test_is_not_sha3(self):
        self.assertNotEqual(keccak256(b""), hashlib.sha3_256(b"").digest())

    def test_well_known_erc20_selectors(self):
        for signature, expected in [
            ("transfer(address,uint256)", "0xa9059cbb"),
            ("balanceOf(address)", "0x70a08231"),
            ("approve(address,uint256)", "0x095ea7b3"),
            ("totalSupply()", "0x18160ddd"),
            ("transferFrom(address,address,uint256)", "0x23b872dd"),
        ]:
            self.assertEqual(selector(signature), expected, signature)

    def test_input_longer_than_one_rate_block(self):
        # 200 bytes exceeds the 136-byte rate, exercising multi-block absorb.
        digest = keccak256(b"x" * 200)
        self.assertEqual(len(digest), 32)
        self.assertNotEqual(digest, keccak256(b"x" * 199))

    def test_selector_matches_signature_built_from_abi(self):
        item = {"name": "transfer", "inputs": [{"type": "address"}, {"type": "uint256"}]}
        self.assertEqual(selector(canonical_signature(item)), "0xa9059cbb")


if __name__ == "__main__":
    unittest.main()
