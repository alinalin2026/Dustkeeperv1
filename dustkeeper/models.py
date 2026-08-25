from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass
class RewardEvent:
    tx_hash: str
    block_number: int
    timestamp: int
    caller: str
    method_id: str
    function_name: str
    reward_wei: int
    gas_cost_wei: int
    net_wei: int
    caller_sent_native: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MethodSummary:
    method_id: str
    function_name: str
    events: int
    unique_callers: int
    total_reward_wei: int
    median_reward_wei: int
    total_historical_net_wei: int
    first_seen: int
    last_seen: int
    median_gap_seconds: int | None
    keyword_score: int
    warnings: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
