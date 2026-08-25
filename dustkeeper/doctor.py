"""Pre-flight checks, so a failed scan names its own cause.

Debugging a scan over SSH on a phone is miserable. Every check here answers one
question that would otherwise surface as an opaque traceback halfway through a
long run: is the key present, does the host answer, is the key valid, is the RPC
pointed at the chain you think, does it serve archive state, and is anvil
installed for replay.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass

from .chains import Chain
from .etherscan import Etherscan
from .net import rpc

OK, WARN, BAD = "ok", "warn", "fail"

# Any long-finalised block works; the point is only that it is far behind head.
ARCHIVE_PROBE_BLOCK = 1_000_000


@dataclass
class Check:
    name: str
    status: str
    detail: str


def _etherscan_checks(chain: Chain) -> list[Check]:
    key = os.getenv("ETHERSCAN_API_KEY", "").strip()
    if not key:
        return [Check("Etherscan key", BAD, "ETHERSCAN_API_KEY is not set in .env")]
    try:
        client = Etherscan(key, chain.chain_id)
        client.normal_transactions("0x0000000000000000000000000000000000000000", max_pages=1)
        return [Check("Etherscan", OK, f"key accepted for chain id {chain.chain_id}")]
    except Exception as exc:
        text = str(exc)
        if "Invalid API Key" in text or "invalid api key" in text.lower():
            return [Check("Etherscan", BAD, "key rejected — check for stray spaces in .env")]
        if "not supported for this chain" in text or "upgrade your api plan" in text:
            return [
                Check(
                    "Etherscan",
                    BAD,
                    f"plan does not cover chain id {chain.chain_id}; free keys cover ethereum",
                )
            ]
        if "rate limit" in text.lower():
            return [Check("Etherscan", WARN, "rate limited right now; the key itself works")]
        if "403" in text or "Tunnel connection failed" in text:
            return [Check("Etherscan", BAD, f"network blocked api.etherscan.io ({text[:60]})")]
        return [Check("Etherscan", BAD, text[:120])]


def _rpc_checks(chain: Chain) -> list[Check]:
    url = os.getenv(chain.rpc_env, "").strip()
    if not url:
        return [Check("RPC url", BAD, f"{chain.rpc_env} is not set in .env")]

    checks: list[Check] = []
    try:
        chain_id = int(rpc(url, "eth_chainId"), 16)
    except Exception as exc:
        text = str(exc)
        hint = "network blocked the RPC host" if "403" in text else text[:100]
        return [Check("RPC", BAD, hint)]

    if chain_id != chain.chain_id:
        checks.append(
            Check("RPC chain", BAD, f"endpoint is chain {chain_id}, expected {chain.chain_id} ({chain.slug})")
        )
        return checks
    checks.append(Check("RPC", OK, f"connected to chain {chain_id} ({chain.slug})"))

    try:
        head = int(rpc(url, "eth_blockNumber"), 16)
        checks.append(Check("RPC head", OK, f"latest block {head:,}"))
    except Exception as exc:
        checks.append(Check("RPC head", WARN, str(exc)[:100]))

    # Historical replay forks at an old block, which a non-archive node cannot serve.
    try:
        rpc(url, "eth_getBalance", ["0x0000000000000000000000000000000000000000", hex(ARCHIVE_PROBE_BLOCK)])
        checks.append(Check("Archive state", OK, f"served block {ARCHIVE_PROBE_BLOCK:,}; replay --historical will work"))
    except Exception as exc:
        checks.append(
            Check(
                "Archive state",
                WARN,
                "old blocks unavailable — scan and probe still work, replay --historical will not",
            )
        )
    return checks


def _tooling_checks() -> list[Check]:
    if shutil.which("anvil"):
        return [Check("anvil", OK, "found; fork replay available")]
    return [
        Check("anvil", WARN, "not installed — only needed for replay: curl -L https://foundry.paradigm.xyz | bash")
    ]


def run_checks(chain: Chain) -> list[Check]:
    return [*_etherscan_checks(chain), *_rpc_checks(chain), *_tooling_checks()]


def render(checks: list[Check], chain_slug: str = "") -> str:
    chain_note = f"  (chain: {chain_slug})" if chain_slug else ""
    marks = {OK: "  OK  ", WARN: " WARN ", BAD: " FAIL "}
    lines = ["", f"DUSTKEEPER DOCTOR{chain_note}", "=" * 60]
    lines += [f"[{marks[c.status]}] {c.name:<14} {c.detail}" for c in checks]
    lines.append("=" * 60)

    failed = [c for c in checks if c.status == BAD]
    if failed:
        lines.append(f"{len(failed)} blocking problem(s). Fix these before scanning.")
    else:
        lines.append("No blocking problems. Ready to scan.")
    return "\n".join(lines)
