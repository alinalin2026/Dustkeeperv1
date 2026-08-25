"""Find seed contracts from raw chain history, with no prior knowledge.

Starting a hunt needs a contract that once paid callers, and picking one by
hand means already knowing the answer. This samples blocks from a chosen era
and looks for the keeper shape directly in block data: one function selector,
called by many different addresses, repeatedly.

That is the same signal the magnifier looks for, computed before any Etherscan
call, so a seed costs only block reads. Dates are resolved to block numbers by
binary search on block timestamps rather than a hardcoded table, so nothing has
to be remembered or kept up to date.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from .net import rpc


@dataclass
class SelectorActivity:
    address: str
    selector: str
    calls: int = 0
    senders: set[str] = field(default_factory=set)

    @property
    def distinct_senders(self) -> int:
        return len(self.senders)


def parse_date(text: str) -> int:
    """YYYY-MM-DD to a UTC unix timestamp."""
    return int(datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())


def _block_timestamp(rpc_url: str, number: int) -> int | None:
    block = rpc(rpc_url, "eth_getBlockByNumber", [hex(number), False])
    return int(block["timestamp"], 16) if block else None


def find_block_by_timestamp(rpc_url: str, target: int, head: int) -> int:
    """Binary search for the earliest block at or after `target`."""
    low, high = 1, head
    best = head
    while low <= high:
        mid = (low + high) // 2
        ts = _block_timestamp(rpc_url, mid)
        if ts is None:
            high = mid - 1
            continue
        if ts >= target:
            best = mid
            high = mid - 1
        else:
            low = mid + 1
    return best


def sample_block_numbers(start: int, end: int, count: int) -> list[int]:
    """Evenly spaced block numbers across the range, inclusive of both ends."""
    if end < start:
        start, end = end, start
    span = end - start
    if count <= 1 or span == 0:
        return [start]
    count = min(count, span + 1)
    step = span / (count - 1)
    return sorted({start + round(i * step) for i in range(count)})


def collect_selector_activity(
    rpc_url: str,
    block_numbers: list[int],
    *,
    progress: Callable[[int, int, int], None] | None = None,
) -> dict[tuple[str, str], SelectorActivity]:
    activity: dict[tuple[str, str], SelectorActivity] = {}
    for index, number in enumerate(block_numbers, 1):
        try:
            block = rpc(rpc_url, "eth_getBlockByNumber", [hex(number), True])
        except Exception:
            continue
        if not block:
            continue
        for tx in block.get("transactions", []):
            to = tx.get("to")
            data = str(tx.get("input") or "0x")
            # Contract calls only: a bare transfer carries no selector.
            if not to or len(data) < 10:
                continue
            key = (str(to).lower(), data[:10])
            entry = activity.get(key)
            if entry is None:
                entry = activity[key] = SelectorActivity(address=key[0], selector=key[1])
            entry.calls += 1
            entry.senders.add(str(tx.get("from", "")).lower())
        if progress:
            progress(index, len(block_numbers), len(activity))
    return activity


def rank_keeper_shaped(
    activity: dict[tuple[str, str], SelectorActivity],
    *,
    min_senders: int = 3,
    max_senders: int = 5000,
) -> list[SelectorActivity]:
    """Selectors called by several distinct addresses.

    A single sender repeating a call is one operator's bot and says nothing
    about whether anyone else may call it. Many distinct senders on the same
    selector is the permissionless shape. The upper bound drops selectors so
    universal they are just transfers or router hops.
    """
    candidates = [
        entry for entry in activity.values()
        if min_senders <= entry.distinct_senders <= max_senders
    ]
    return sorted(candidates, key=lambda e: (e.distinct_senders, e.calls), reverse=True)


def unique_addresses(entries: list[SelectorActivity], limit: int) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for entry in entries:
        if entry.address in seen:
            continue
        seen.add(entry.address)
        out.append(entry.address)
        if len(out) >= limit:
            break
    return out
