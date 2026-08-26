"""Economics over time: which mechanisms were abandoned for reasons that expired.

Two questions history can answer that a snapshot cannot.

**Resurrection.** A reward pays a fixed amount of native currency; the cost of
claiming it is gas. Divide one by the other and you get the gas price at which
the job breaks even. A mechanism whose break-even sat just above the prevailing
gas price when its keeper quit, and sits far above today's, was not abandoned
because the queue emptied — it was abandoned because it stopped paying, and that
reason has since expired.

**Ramping.** Some mechanisms pay more the longer nobody acts. That inverts the
usual objection to this whole thesis: for a ramping reward, three years of
silence makes the prize *larger*, not the queue emptier. The signature is
visible in history without reading any bytecode — if payout size rises with the
gap since the previous payout, the reward is a function of elapsed time.
"""

from __future__ import annotations

import statistics
from dataclasses import asdict, dataclass
from typing import Any

from .models import RewardEvent

MIN_EVENTS_FOR_RAMP = 5
RAMP_THRESHOLD = 0.5
# Was it marginal when the keeper quit, and comfortable now?
MARGINAL_MULTIPLE = 1.5
COMFORTABLE_MULTIPLE = 3.0


@dataclass
class Economics:
    break_even_gas_wei: int = 0
    gas_price_at_last_payout: int = 0
    current_gas_price_wei: int = 0
    margin_at_last_payout: float = 0.0
    margin_now: float = 0.0
    profitable_now: bool = False
    resurrection: bool = False
    ramp: str = "unknown"  # ramping | flat | inverse | unknown
    ramp_correlation: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _rank(values: list[float]) -> list[float]:
    """Average ranks, so ties do not distort the correlation."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        shared = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = shared
        i = j + 1
    return ranks


def spearman(xs: list[float], ys: list[float]) -> float:
    """Rank correlation. Implemented here to keep the project dependency-free."""
    if len(xs) < 2 or len(xs) != len(ys):
        return 0.0
    rx, ry = _rank(xs), _rank(ys)
    try:
        sx, sy = statistics.pstdev(rx), statistics.pstdev(ry)
    except statistics.StatisticsError:
        return 0.0
    if sx == 0 or sy == 0:
        return 0.0
    mx, my = statistics.fmean(rx), statistics.fmean(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry)) / len(rx)
    return max(-1.0, min(1.0, cov / (sx * sy)))


def detect_ramp(events: list[RewardEvent]) -> tuple[str, float]:
    """Does payout size rise with the delay since the previous payout?"""
    ordered = sorted(events, key=lambda e: e.timestamp)
    gaps: list[float] = []
    rewards: list[float] = []
    for previous, current in zip(ordered, ordered[1:]):
        gap = current.timestamp - previous.timestamp
        if gap <= 0 or current.reward_wei <= 0:
            continue
        gaps.append(float(gap))
        rewards.append(float(current.reward_wei))

    if len(gaps) < MIN_EVENTS_FOR_RAMP:
        return "unknown", 0.0
    correlation = spearman(gaps, rewards)
    if correlation >= RAMP_THRESHOLD:
        return "ramping", round(correlation, 3)
    if correlation <= -RAMP_THRESHOLD:
        return "inverse", round(correlation, 3)
    return "flat", round(correlation, 3)


def analyse(events: list[RewardEvent], current_gas_price_wei: int = 0) -> Economics:
    usable = [e for e in events if e.gas_used > 0 and e.reward_wei > 0]
    if not usable:
        return Economics(current_gas_price_wei=current_gas_price_wei)

    ordered = sorted(usable, key=lambda e: e.timestamp)
    break_even = int(statistics.median(e.reward_wei / e.gas_used for e in ordered))
    last = ordered[-1]
    gas_price_then = last.gas_cost_wei // last.gas_used if last.gas_used else 0

    margin_then = break_even / gas_price_then if gas_price_then else 0.0
    margin_now = break_even / current_gas_price_wei if current_gas_price_wei else 0.0
    ramp, correlation = detect_ramp(ordered)

    return Economics(
        break_even_gas_wei=break_even,
        gas_price_at_last_payout=gas_price_then,
        current_gas_price_wei=current_gas_price_wei,
        margin_at_last_payout=round(margin_then, 3),
        margin_now=round(margin_now, 3),
        profitable_now=margin_now > 1.0,
        resurrection=bool(
            0 < margin_then < MARGINAL_MULTIPLE and margin_now >= COMFORTABLE_MULTIPLE
        ),
        ramp=ramp,
        ramp_correlation=correlation,
    )
