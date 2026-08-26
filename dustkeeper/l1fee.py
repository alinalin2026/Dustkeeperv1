"""OP-stack L1 data fee enrichment.

On Base and Optimism the receipt carries an `l1Fee` that is not included in
`gasUsed * gasPrice`. Historically that fee was often larger than the L2
execution cost, so a net-profit figure computed without it is not just
imprecise but can flip the sign. Etherscan's txlist does not return it, so it
has to come from a receipt over RPC, one call per transaction.
"""

from __future__ import annotations

from .models import RewardEvent
from .net import rpc


def _hex_int(value: object) -> int:
    if isinstance(value, str) and value.startswith("0x"):
        return int(value, 16)
    if isinstance(value, int):
        return value
    return 0


def enrich_l1_fees(rpc_url: str, events: list[RewardEvent], limit: int) -> tuple[int, list[str]]:
    """Fill in l1_fee_wei for up to `limit` events. Returns (enriched, errors)."""
    errors: list[str] = []
    enriched = 0
    for event in events[:limit]:
        try:
            receipt = rpc(rpc_url, "eth_getTransactionReceipt", [event.tx_hash])
        except Exception as exc:  # a missing receipt must not abort a scan
            errors.append(f"{event.tx_hash}: {exc}")
            continue
        if not receipt:
            errors.append(f"{event.tx_hash}: receipt not found")
            continue
        fee = _hex_int(receipt.get("l1Fee"))
        event.l1_fee_wei = fee
        event.l1_fee_known = True
        event.net_wei -= fee
        enriched += 1
    return enriched, errors
