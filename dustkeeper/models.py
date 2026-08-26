from __future__ import annotations

from dataclasses import asdict, dataclass, field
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
    gas_used: int
    gas_cost_wei: int
    net_wei: int
    caller_sent_native: bool
    input_data: str = ""
    # OP-stack L1 data fee, populated only when receipts are enriched over RPC.
    l1_fee_wei: int = 0
    l1_fee_known: bool = True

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
    sample_calldata: str = ""
    economics: dict[str, Any] = field(default_factory=dict)
    reward_cv: float = 0.0
    self_service: bool = False
    warnings: list[str] = field(default_factory=list)
    net_excludes_l1_data_fee: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
