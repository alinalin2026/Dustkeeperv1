from __future__ import annotations

import time
from typing import Any

from .net import get_json


class EtherscanConfigError(RuntimeError):
    """A key or plan problem: every subsequent request will fail the same way.

    Distinguished from a per-contract error so a batch can stop immediately
    rather than repeating a doomed request for every address in the list.
    """


API = "https://api.etherscan.io/v2/api"

# Etherscan serves at most 10,000 rows across a paged account query, so
# page * offset beyond that returns an error rather than more history.
MAX_ROWS = 10_000
PAGE_SIZE = 1000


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
            text = f"{data.get('message')}: {result}"
            lowered = str(result).lower()
            if "not supported for this chain" in lowered or "upgrade your api plan" in lowered:
                raise EtherscanConfigError(
                    f"this Etherscan plan does not cover chain id {self.chain_id}. "
                    "Free keys cover Ethereum mainnet: pass --chain ethereum, or upgrade the plan."
                )
            if "invalid api key" in lowered:
                raise EtherscanConfigError(
                    "Etherscan rejected the API key. Check ETHERSCAN_API_KEY in .env for stray spaces."
                )
            raise RuntimeError(f"Etherscan error: {text}")
        return data.get("result")

    def source(self, address: str) -> dict[str, Any]:
        result = self._call(module="contract", action="getsourcecode", address=address)
        return result[0] if result else {}

    def resolved_source(self, address: str) -> tuple[dict[str, Any], str, str]:
        """Return (proxy metadata, source to score, address the source came from).

        A proxy's own source is a few lines of delegatecall and contains none of
        the reward vocabulary the scorer looks for, so the implementation source
        is fetched and scored instead when Etherscan reports one.
        """
        meta = self.source(address)
        source = str(meta.get("SourceCode", ""))
        implementation = str(meta.get("Implementation", "")).strip()
        is_proxy = str(meta.get("Proxy", "")).strip() in ("1", "true", "True")
        if not (is_proxy and implementation and implementation.lower() != address.lower()):
            return meta, source, address
        impl_meta = self.source(implementation)
        impl_source = str(impl_meta.get("SourceCode", ""))
        if not impl_source:
            return meta, source, address
        meta = dict(meta)
        meta["ImplementationContractName"] = impl_meta.get("ContractName", "")
        meta["ImplementationABI"] = impl_meta.get("ABI", "")
        return meta, impl_source, implementation

    def _paged_account(
        self, action: str, address: str, max_pages: int, offset: int = PAGE_SIZE, sort: str = "asc"
    ) -> list[dict[str, Any]]:
        allowed = max(1, MAX_ROWS // offset)
        pages = min(max_pages, allowed)
        rows: list[dict[str, Any]] = []
        for page in range(1, pages + 1):
            chunk = self._call(
                module="account",
                action=action,
                address=address,
                startblock=0,
                endblock=9999999999,
                page=page,
                offset=offset,
                sort=sort,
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

    def recent_transactions(self, address: str, max_pages: int = 3) -> list[dict[str, Any]]:
        """Newest-first history, for profiling a wallet cheaply.

        A keeper bot can have tens of thousands of transactions. Sorting
        descending puts the most recent activity — which is what decides whether
        the wallet went silent — on the first page.
        """
        return self._paged_account("txlist", address, max_pages=max_pages, sort="desc")


def pagination_truncated(max_pages: int, offset: int = PAGE_SIZE) -> bool:
    return max_pages * offset > MAX_ROWS
