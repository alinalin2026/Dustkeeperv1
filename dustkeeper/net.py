from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


class RpcError(RuntimeError):
    """A JSON-RPC error that keeps its payload.

    An eth_call that reverts carries the revert data in error.data. Collapsing
    that into a string throws away the contract's own explanation of why the
    call cannot proceed, which is the difference between "already settled" and
    "epoch not closed" -- a dead end versus a lead.
    """

    def __init__(self, method: str, error: dict[str, Any]):
        super().__init__(f"RPC {method} failed: {error}")
        self.code = error.get("code")
        self.message = str(error.get("message", ""))
        self.data = error.get("data")


RETRY_STATUS = {408, 425, 429, 500, 502, 503, 504}
MAX_ATTEMPTS = 4


def _sleep_for_attempt(attempt: int, retry_after: str | None) -> None:
    """Honour Retry-After when the server sends one, else exponential backoff."""
    if retry_after:
        try:
            time.sleep(min(30.0, float(retry_after)))
            return
        except ValueError:
            pass
    time.sleep(min(8.0, 0.5 * (2**attempt)))


def _request(req: urllib.request.Request, timeout: int) -> Any:
    last: Exception | None = None
    for attempt in range(MAX_ATTEMPTS):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code not in RETRY_STATUS or attempt == MAX_ATTEMPTS - 1:
                raise
            _sleep_for_attempt(attempt, exc.headers.get("Retry-After"))
        except (urllib.error.URLError, TimeoutError) as exc:
            last = exc
            if attempt == MAX_ATTEMPTS - 1:
                raise
            _sleep_for_attempt(attempt, None)
    raise RuntimeError(f"request failed after {MAX_ATTEMPTS} attempts: {last}")


def get_json(url: str, params: dict[str, Any], timeout: int = 30) -> Any:
    query = urllib.parse.urlencode(params)
    req = urllib.request.Request(f"{url}?{query}", headers={"User-Agent": "Dustkeeper/0.1"})
    return _request(req, timeout)


def rpc(url: str, method: str, params: list[Any] | None = None, timeout: int = 30) -> Any:
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or []}).encode()
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json", "User-Agent": "Dustkeeper/0.1"},
        method="POST",
    )
    body = _request(req, timeout)
    if "error" in body:
        raise RpcError(method, body["error"] if isinstance(body["error"], dict) else {"message": body["error"]})
    return body.get("result")
