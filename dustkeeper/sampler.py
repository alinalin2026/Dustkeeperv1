"""Find seed contracts from raw chain history, with no prior knowledge.

Starting a hunt needs a contract that once paid callers, and picking one by
hand means already knowing the answer. This samples blocks from a chosen era
and looks for the keeper shape directly in block data: one function selector,
called by many different addresses, repeatedly.

Two things the first real run made obvious.

**Sample windows, not scattered blocks.** Blocks spread evenly across eighteen
months sit ~17,000 apart, so a keeper firing every single block still appears
exactly once. Repetition -- the whole automation signature -- is invisible by
construction. Contiguous windows make it visible at the same block-read cost.

**Rank by calls per sender, not by sender count.** Ranking on distinct senders
surfaces the busiest contracts on the chain: USDT transfers at 1.7 calls per
sender, Uniswap swaps at 1.05. That is a crowd of people each doing a thing
once. Automation is the opposite shape -- a handful of addresses, each calling
the same selector over and over -- so the ratio is the discriminator and the
crowd is what has to be excluded.

Dates are resolved to block numbers by binary search on block timestamps rather
than a hardcoded table, so nothing has to be remembered or kept up to date.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from .net import rpc
from .selectors import is_noise


@dataclass
class SelectorActivity:
    address: str
    selector: str
    calls: int = 0
    zero_value_calls: int = 0
    senders: set[str] = field(default_factory=set)

    @property
    def distinct_senders(self) -> int:
        return len(self.senders)

    @property
    def calls_per_sender(self) -> float:
        return self.calls / len(self.senders) if self.senders else 0.0

    @property
    def zero_value_ratio(self) -> float:
        # A keeper is paid for calling; it does not send currency in.
        return self.zero_value_calls / self.calls if self.calls else 0.0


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


def sample_block_windows(start: int, end: int, windows: int, window_size: int) -> list[int]:
    """Contiguous runs of blocks, spread across the era.

    Repetition within a window is what separates a bot from a crowd, and a
    scattered sample cannot see it however many blocks it reads.
    """
    if end < start:
        start, end = end, start
    window_size = max(1, window_size)
    anchors = sample_block_numbers(start, max(start, end - window_size + 1), windows)
    numbers: set[int] = set()
    for anchor in anchors:
        numbers.update(range(anchor, min(anchor + window_size, end + 1)))
    return sorted(numbers)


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
            if int(str(tx.get("value") or "0x0"), 16) == 0:
                entry.zero_value_calls += 1
        if progress:
            progress(index, len(block_numbers), len(activity))
    return activity


def rank_keeper_shaped(
    activity: dict[tuple[str, str], SelectorActivity],
    *,
    min_senders: int = 2,
    max_senders: int = 60,
    min_calls_per_sender: float = 2.0,
    drop_token_calls: bool = True,
) -> list[SelectorActivity]:
    """Selectors that a small set of addresses called repeatedly.

    Three constraints, each removing a different false positive:

    - at least `min_senders` distinct callers, because one operator's private
      bot proves nothing about whether anyone else may call it;
    - at most `max_senders`, because thousands of callers means a token
      transfer or a router hop, not a bounty;
    - at least `min_calls_per_sender`, because a crowd each acting once is
      users doing things for themselves, while automation repeats.

    Standard token and ownership selectors are dropped outright. They pass all
    three tests -- an exchange hot wallet calling `transfer` hundreds of times
    is automation by any measure -- but it is automation moving its own funds,
    and nobody is paying it.
    """
    candidates = [
        entry
        for entry in activity.values()
        if min_senders <= entry.distinct_senders <= max_senders
        and entry.calls_per_sender >= min_calls_per_sender
        and not (drop_token_calls and is_noise(entry.selector))
    ]
    return sorted(
        candidates,
        key=lambda e: (round(e.calls_per_sender, 2), e.zero_value_ratio, e.distinct_senders),
        reverse=True,
    )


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
