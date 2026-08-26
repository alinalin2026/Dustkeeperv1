"""Minimal ABI encoding/decoding — only what current-state probing needs.

Probing calls zero-argument view functions and a handful of standard keeper
interfaces, then reads back a single word. That is a small enough surface to
implement directly rather than depending on a full ABI library.
"""

from __future__ import annotations

from typing import Any

from .keccak import selector

WORD = 32


def canonical_signature(item: dict[str, Any]) -> str:
    """Build 'name(type1,type2)' from an ABI function entry."""
    return f"{item.get('name', '')}({','.join(_type_of(i) for i in item.get('inputs', []))})"


def _type_of(param: dict[str, Any]) -> str:
    kind = str(param.get("type", ""))
    if kind.startswith("tuple"):
        inner = ",".join(_type_of(c) for c in param.get("components", []))
        return f"({inner}){kind[len('tuple'):]}"
    return kind


def encode_no_args(signature: str) -> str:
    return selector(signature)


def encode_empty_bytes_arg(signature: str) -> str:
    """Encode f(bytes) with an empty bytes value: head offset then zero length."""
    offset = (WORD).to_bytes(WORD, "big").hex()
    length = (0).to_bytes(WORD, "big").hex()
    return selector(signature) + offset + length


def _words(data: str) -> list[bytes]:
    raw = bytes.fromhex(data[2:] if data.startswith("0x") else data)
    return [raw[i : i + WORD] for i in range(0, len(raw) - len(raw) % WORD, WORD)]


def decode_uint(data: str, index: int = 0) -> int | None:
    words = _words(data)
    if index >= len(words):
        return None
    return int.from_bytes(words[index], "big")


def decode_bool(data: str, index: int = 0) -> bool | None:
    value = decode_uint(data, index)
    return None if value is None else value != 0


def is_empty_return(data: str | None) -> bool:
    return not data or data in ("0x", "0x0")


ERROR_STRING_SELECTOR = "0x08c379a0"  # Error(string)
PANIC_SELECTOR = "0x4e487b71"  # Panic(uint256)


def decode_revert(data: Any) -> str | None:
    """Turn revert payload into the contract's own require() message when present.

    Handles the two standard encodings. Nodes vary in where they put the payload
    -- sometimes a hex string, sometimes a dict carrying one -- so both shapes
    are accepted.
    """
    if isinstance(data, dict):
        data = data.get("data") or data.get("originalError", {}).get("data")
    if not isinstance(data, str):
        return None
    payload = data if data.startswith("0x") else "0x" + data
    if payload.startswith(PANIC_SELECTOR):
        code = decode_uint(payload[len(PANIC_SELECTOR):], 0)
        return None if code is None else f"panic({hex(code)})"
    if not payload.startswith(ERROR_STRING_SELECTOR):
        return None
    body = payload[len(ERROR_STRING_SELECTOR):]
    length = decode_uint(body, 1)
    if length is None:
        return None
    raw = bytes.fromhex(body[4 * WORD : 4 * WORD + length * 2]) if length else b""
    try:
        return raw.decode("utf-8").strip() or None
    except UnicodeDecodeError:
        return None
