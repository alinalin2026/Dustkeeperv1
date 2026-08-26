"""Pure-Python Keccak-256, as used by the EVM for function selectors.

`hashlib.sha3_256` is NOT interchangeable: SHA3-256 pads with 0x06 where the
original Keccak submission pads with 0x01, so it produces different digests.
Ethereum uses the original padding. Dustkeeper has no third-party runtime
dependencies, so the permutation is implemented here rather than pulled in.

Correctness is pinned by known-answer tests in tests/test_keccak.py, including
selectors any Ethereum developer can verify independently (transfer(address,
uint256) is 0xa9059cbb).
"""

from __future__ import annotations

MASK = (1 << 64) - 1
RATE_BYTES = 136  # 1600 - 2*256 bits

ROUND_CONSTANTS = (
    0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000,
    0x000000000000808B, 0x0000000080000001, 0x8000000080008081, 0x8000000000008009,
    0x000000000000008A, 0x0000000000000088, 0x0000000080008009, 0x000000008000000A,
    0x000000008000808B, 0x800000000000008B, 0x8000000000008089, 0x8000000000008003,
    0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
    0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008,
)

ROTATION_OFFSETS = (
    (0, 36, 3, 41, 18),
    (1, 44, 10, 45, 2),
    (62, 6, 43, 15, 61),
    (28, 55, 25, 21, 56),
    (27, 20, 39, 8, 14),
)


def _rol(value: int, shift: int) -> int:
    shift %= 64
    return ((value << shift) | (value >> (64 - shift))) & MASK


def _keccak_f(state: list[list[int]]) -> None:
    for rnd in range(24):
        # theta
        c = [state[x][0] ^ state[x][1] ^ state[x][2] ^ state[x][3] ^ state[x][4] for x in range(5)]
        d = [c[(x - 1) % 5] ^ _rol(c[(x + 1) % 5], 1) for x in range(5)]
        for x in range(5):
            for y in range(5):
                state[x][y] ^= d[x]
        # rho + pi
        b = [[0] * 5 for _ in range(5)]
        for x in range(5):
            for y in range(5):
                b[y][(2 * x + 3 * y) % 5] = _rol(state[x][y], ROTATION_OFFSETS[x][y])
        # chi
        for x in range(5):
            for y in range(5):
                state[x][y] = b[x][y] ^ ((~b[(x + 1) % 5][y] & MASK) & b[(x + 2) % 5][y])
        # iota
        state[0][0] ^= ROUND_CONSTANTS[rnd]


def keccak256(data: bytes) -> bytes:
    state = [[0] * 5 for _ in range(5)]

    # pad10*1 with the original Keccak domain byte
    padded = bytearray(data)
    padded.append(0x01)
    while len(padded) % RATE_BYTES != 0:
        padded.append(0x00)
    padded[-1] |= 0x80

    for offset in range(0, len(padded), RATE_BYTES):
        block = padded[offset : offset + RATE_BYTES]
        for i in range(RATE_BYTES // 8):
            lane = int.from_bytes(block[i * 8 : i * 8 + 8], "little")
            state[i % 5][i // 5] ^= lane
        _keccak_f(state)

    out = bytearray()
    while len(out) < 32:
        for i in range(RATE_BYTES // 8):
            if len(out) >= 32:
                break
            out += state[i % 5][i // 5].to_bytes(8, "little")
        if len(out) < 32:
            _keccak_f(state)
    return bytes(out[:32])


def selector(signature: str) -> str:
    """Return the 4-byte function selector for a canonical signature, e.g. 'settle(uint256)'."""
    return "0x" + keccak256(signature.encode()).hex()[:8]
