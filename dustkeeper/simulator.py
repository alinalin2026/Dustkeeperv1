from __future__ import annotations

import json
import shutil
import socket
import subprocess
import time
import urllib.error
from dataclasses import asdict, dataclass
from typing import Any

from .net import rpc


TEST_CALLER = "0x00000000000000000000000000000000dEaDBeef"


@dataclass
class SimulationResult:
    success: bool
    caller: str
    block_number: int | None
    tx_hash: str | None
    gas_used: int
    effective_gas_price: int
    gas_cost_wei: int
    caller_balance_delta_wei: int
    inferred_gross_native_reward_wei: int
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class AnvilFork:
    # Anvil's eth_sendTransaction always populates EIP-1559 fee fields
    # (maxFeePerGas / maxPriorityFeePerGas) regardless of which block it forked
    # from. Left to auto-detect, Anvil sets its active hardfork from the forked
    # block number, and any block before London (~April 2021) then rejects
    # those fields with "not supported by the current hardfork" -- which fails
    # every historical replay against the pre-2021 era this project is for.
    # Pinning execution to a post-London hardfork keeps the *state* historical
    # (from --fork-block-number) while making the EVM accept the transaction
    # shape Anvil itself constructs. It does not touch application logic; the
    # gas-cost deltas between hardforks are already covered by doubling the
    # estimated gas limit before sending.
    HARDFORK = "london"

    def __init__(self, upstream_rpc: str, block_number: int | None):
        self.upstream_rpc = upstream_rpc
        self.block_number = block_number
        self.port = _free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.proc: subprocess.Popen[str] | None = None

    def __enter__(self) -> "AnvilFork":
        anvil = shutil.which("anvil")
        if not anvil:
            raise RuntimeError(
                "anvil not found. Install Foundry first; V1 deliberately uses a local fork rather than a paid simulation API."
            )
        cmd = [
            anvil, "--fork-url", self.upstream_rpc, "--port", str(self.port),
            "--silent", "--auto-impersonate", "--hardfork", self.HARDFORK,
        ]
        if self.block_number is not None:
            cmd += ["--fork-block-number", str(self.block_number)]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        deadline = time.time() + 15
        while time.time() < deadline:
            if self.proc.poll() is not None:
                stderr = self.proc.stderr.read() if self.proc.stderr else ""
                raise RuntimeError(f"anvil exited early: {stderr}")
            try:
                rpc(self.url, "eth_chainId")
                return self
            except Exception:
                time.sleep(0.2)
        raise RuntimeError("anvil did not start within 15 seconds")

    def __exit__(self, exc_type, exc, tb) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.proc.kill()


def simulate_transaction(
    upstream_rpc: str,
    tx: dict[str, Any],
    *,
    fork_block: int | None,
    alternate_caller: bool = False,
) -> SimulationResult:
    """Replay transaction on an isolated Anvil fork.

    Safety properties:
    - no private key
    - no public-chain sendRawTransaction
    - target tx must carry zero native value
    - optional alternate caller tests whether msg.sender can be replaced
    """
    value = int(str(tx.get("value", "0x0")), 16) if str(tx.get("value", "0x0")).startswith("0x") else int(tx.get("value", 0))
    if value != 0:
        raise RuntimeError("V1 refuses to replay transactions that send native value into the target contract.")

    original_caller = str(tx.get("from"))
    caller = TEST_CALLER if alternate_caller else original_caller
    to = str(tx.get("to"))
    data = str(tx.get("input") or tx.get("data") or "0x")

    with AnvilFork(upstream_rpc, fork_block) as fork:
        rich_balance = hex(10_000 * 10**18)
        rpc(fork.url, "anvil_setBalance", [caller, rich_balance])
        rpc(fork.url, "anvil_impersonateAccount", [caller])
        before = int(rpc(fork.url, "eth_getBalance", [caller, "latest"]), 16)
        try:
            gas = rpc(fork.url, "eth_estimateGas", [{"from": caller, "to": to, "data": data, "value": "0x0"}])
            gas_limit = hex(int(gas, 16) * 2)
            tx_hash = rpc(
                fork.url,
                "eth_sendTransaction",
                [{"from": caller, "to": to, "data": data, "value": "0x0", "gas": gas_limit}],
            )
            # A fresh fork can return the tx hash before the receipt is
            # queryable yet, especially while it is still fetching remote
            # state for the accounts touched. A short retry avoids surfacing
            # that timing gap as a bare crash.
            receipt = None
            for _ in range(10):
                receipt = rpc(fork.url, "eth_getTransactionReceipt", [tx_hash])
                if receipt is not None:
                    break
                time.sleep(0.2)
            if receipt is None:
                raise RuntimeError(f"no receipt for {tx_hash} after sending; the fork may still be syncing")
            after = int(rpc(fork.url, "eth_getBalance", [caller, "latest"]), 16)
            gas_used = int(receipt.get("gasUsed", "0x0"), 16)
            gas_price_hex = receipt.get("effectiveGasPrice") or "0x0"
            gas_price = int(gas_price_hex, 16)
            gas_cost = gas_used * gas_price
            delta = after - before
            gross_reward = delta + gas_cost
            status = int(receipt.get("status", "0x0"), 16)
            return SimulationResult(
                success=status == 1,
                caller=caller,
                block_number=int(receipt.get("blockNumber", "0x0"), 16),
                tx_hash=tx_hash,
                gas_used=gas_used,
                effective_gas_price=gas_price,
                gas_cost_wei=gas_cost,
                caller_balance_delta_wei=delta,
                inferred_gross_native_reward_wei=max(0, gross_reward),
                error=None if status == 1 else "transaction reverted",
            )
        except Exception as exc:
            return SimulationResult(
                success=False,
                caller=caller,
                block_number=fork_block,
                tx_hash=None,
                gas_used=0,
                effective_gas_price=0,
                gas_cost_wei=0,
                caller_balance_delta_wei=0,
                inferred_gross_native_reward_wei=0,
                error=str(exc),
            )
