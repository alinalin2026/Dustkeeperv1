from __future__ import annotations

import time
from typing import Any

from .net import get_json


API = "https://api.etherscan.io/v2/api"


class Etherscan:
    def __init__(self, api_key: str, chain_id: int, min_interval: float = 0.36):
        self.api_key = api_key
        self.chain_id = chain_id
        self.min_interval = min_interval
        self._last_call = 0.0

    def _call(self, **params: Any) -> Any:
        elapsed = time.monotonic() - self._last_call
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)
        merged = {"chainid": str(self.chain_id), "apikey": self.api_key, **params}
        data = get_json(API, merged)
        self._last_call = time.monotonic()
        if str(data.get("status")) == "0":
            result = data.get("result")
            # Etherscan returns status=0 for valid empty lists too.
            if result in ([], "No transactions found", "No records found"):
                return []
            raise RuntimeError(f"Etherscan error: {data.get('message')}: {result}")
        return data.get("result")

    def source(self, address: str) -> dict[str, Any]:
        result = self._call(module="contract", action="getsourcecode", address=address)
        return result[0] if result else {}

    def _paged_account(self, action: str, address: str, max_pages: int, offset: int = 1000) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for page in range(1, max_pages + 1):
            chunk = self._call(
                module="account",
                action=action,
                address=address,
                startblock=0,
                endblock=9999999999,
                page=page,
                offset=offset,
                sort="asc",
            )
            if not chunk:
                break
            rows.extend(chunk)
            if len(chunk) < offset:
                break
        return rows

    def normal_transactions(self, address: str, max_pages: int = 3) -> list[dict[str, Any]]:
        return self._paged_account("txlist", address, max_pages=max_pages)

    def internal_transactions(self, address: str, max_pages: int = 3) -> list[dict[str, Any]]:
        return self._paged_account("txlistinternal", address, max_pages=max_pages)
