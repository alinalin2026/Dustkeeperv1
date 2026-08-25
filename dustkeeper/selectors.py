"""Known selectors, computed rather than hardcoded.

Every entry is derived from its signature through keccak at import, so the table
cannot drift from the hashes the rest of the tool computes, and a typo shows up
as a wrong name rather than a silently wrong filter.

The noise set exists because seed sampling keeps rediscovering token mechanics.
A handful of addresses calling `transfer` on a token contract hundreds of times
is an exchange hot wallet, a payout script or an airdrop — automation, certainly,
but automation moving its *own* funds. Nobody is paying those callers, which is
the opposite of what this tool is looking for.
"""

from __future__ import annotations

from .keccak import selector

# Token and ownership mechanics: user actions and admin actions, never bounties.
NOISE_SIGNATURES = (
    "transfer(address,uint256)",
    "transferFrom(address,address,uint256)",
    "approve(address,uint256)",
    "increaseAllowance(address,uint256)",
    "decreaseAllowance(address,uint256)",
    "safeTransferFrom(address,address,uint256)",
    "safeTransferFrom(address,address,uint256,bytes)",
    "safeTransferFrom(address,address,uint256,uint256,bytes)",
    "safeBatchTransferFrom(address,address,uint256[],uint256[],bytes)",
    "setApprovalForAll(address,bool)",
    "transferOwnership(address)",
    "renounceOwnership()",
    "mint(address,uint256)",
    "mint(uint256)",
    "burn(uint256)",
    "burn(address,uint256)",
    "deposit()",
    "deposit(uint256)",
    "withdraw(uint256)",
    "permit(address,address,uint256,uint256,uint8,bytes32,bytes32)",
)

# Names worth showing when they turn up, so output is legible without Etherscan.
INTEREST_SIGNATURES = (
    "performUpkeep(bytes)",
    "checkUpkeep(bytes)",
    "work()",
    "workable()",
    "poke()",
    "harvest()",
    "settle()",
    "finalize()",
    "checkpoint()",
    "sync()",
    "skim(address)",
    "getReward()",
    "notifyRewardAmount(uint256)",
    "distribute()",
    "rebalance()",
    "compound()",
    "claim()",
    "execute()",
    "update()",
)

NOISE_SELECTORS = {selector(sig): sig for sig in NOISE_SIGNATURES}
KNOWN_SELECTORS = {**NOISE_SELECTORS, **{selector(sig): sig for sig in INTEREST_SIGNATURES}}


def is_noise(sel: str) -> bool:
    return sel.lower() in NOISE_SELECTORS


def describe(sel: str) -> str:
    """Signature when recognised, otherwise the raw selector."""
    return KNOWN_SELECTORS.get(sel.lower(), sel)
