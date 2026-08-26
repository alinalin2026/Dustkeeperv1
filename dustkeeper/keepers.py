"""Follow the skeletons of creatures that used to collect pennies.

Scanning contracts to find ones that paid arbitrary callers is expensive and
biased: it can only rank what already has a rich history, and a rich history
correlates with an emptied queue. Inverting the search is cheaper and the
evidence is stronger.

Every caller in a detected payout is, by construction, a wallet that was paid
for calling a contract. Pull that wallet's own history and it names every other
contract it serviced — contracts nobody had to guess at, that demonstrably paid
an arbitrary address, and that were profitable enough for somebody to automate.
One seed contract expands into a candidate set.

The discriminator that matters is *how* a keeper stopped:

- **abandoned** — the wallet went silent everywhere. The operator quit. Its old
  feeding grounds may still have unclaimed work. This is the interesting case.
- **migrated** — the wallet is still active but no longer calls those contracts.
  It deliberately stopped, which usually means there was nothing left to take.
  That is evidence *against* its old targets, not for them.

Conflating those two is the fastest way to spend a month digging empty holes.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any

DAY = 86400


@dataclass
class KeeperProfile:
    address: str
    total_calls: int
    distinct_targets: int
    distinct_selectors: int
    top_selector: str
    top_selector_share: float
    first_seen: int
    last_seen: int
    silent_days: int
    verdict: str  # abandoned | migrated | active | not_keeper
    targets: list[str] = field(default_factory=list)
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _selector(tx: dict[str, Any]) -> str:
    return str(tx.get("methodId") or str(tx.get("input", ""))[:10] or "0x")


def profile_keeper(
    address: str,
    txs: list[dict[str, Any]],
    *,
    now: int,
    serviced: set[str] | None = None,
    min_calls: int = 25,
    silence_days: int = 180,
    max_selector_diversity: int = 8,
    min_repetition: float = 0.4,
) -> KeeperProfile:
    """Classify a wallet from its outgoing transaction history.

    `serviced` is the set of contracts this wallet was seen being paid by. It is
    what separates a wallet that quit entirely from one that merely moved on.
    """
    address = address.lower()
    outgoing = [
        t for t in txs
        if str(t.get("from", "")).lower() == address
        and t.get("to")
        and str(t.get("isError", "0")) != "1"
    ]

    if not outgoing:
        return KeeperProfile(
            address=address, total_calls=0, distinct_targets=0, distinct_selectors=0,
            top_selector="0x", top_selector_share=0.0, first_seen=0, last_seen=0,
            silent_days=0, verdict="not_keeper", reason="no successful outgoing calls found",
        )

    # Contract calls only: a bare value transfer carries no selector.
    calls = [t for t in outgoing if len(str(t.get("input", "0x"))) > 10]
    if not calls:
        calls = outgoing

    timestamps = [int(t.get("timeStamp") or 0) for t in calls]
    targets = Counter(str(t.get("to", "")).lower() for t in calls)
    selectors = Counter(_selector(t) for t in calls)
    top_selector, top_count = selectors.most_common(1)[0]
    share = top_count / len(calls)
    last_anywhere = max(timestamps)

    # Silence is measured against the contracts that paid this wallet, not
    # against the wallet's activity in general. A bot that moved to new work
    # is not silent, but it has still stopped feeding here.
    serviced_lower = {s.lower() for s in (serviced or set())}
    last_here = max(
        (int(t.get("timeStamp") or 0) for t in calls if str(t.get("to", "")).lower() in serviced_lower),
        default=0,
    )
    last_seen = last_here if serviced_lower and last_here else last_anywhere
    silent_days = max(0, (now - last_seen) // DAY)

    looks_automated = (
        len(calls) >= min_calls
        and (len(selectors) <= max_selector_diversity or share >= min_repetition)
    )

    profile = KeeperProfile(
        address=address,
        total_calls=len(calls),
        distinct_targets=len(targets),
        distinct_selectors=len(selectors),
        top_selector=top_selector,
        top_selector_share=round(share, 3),
        first_seen=min(timestamps),
        last_seen=last_seen,
        silent_days=silent_days,
        verdict="not_keeper",
        targets=[a for a, _ in targets.most_common()],
    )

    if not looks_automated:
        profile.reason = (
            f"{len(calls)} calls across {len(selectors)} selectors does not look automated"
        )
        return profile

    if silent_days < silence_days:
        profile.verdict = "active"
        profile.reason = f"still working its paying contracts {silent_days} days ago"
        return profile

    # It stopped feeding here. Whether the operator quit or simply moved on is
    # the difference between a lead and a dead end.
    wallet_silent_days = max(0, (now - last_anywhere) // DAY)
    if wallet_silent_days < silence_days:
        profile.verdict = "migrated"
        profile.reason = (
            f"wallet still active {wallet_silent_days} days ago but stopped calling "
            f"the contracts that paid it {silent_days} days ago"
        )
        return profile

    profile.verdict = "abandoned"
    profile.reason = f"automated caller silent everywhere for {wallet_silent_days} days"
    return profile


def new_targets(profiles: list[KeeperProfile], known: set[str], *, abandoned_only: bool = True) -> list[str]:
    """Contracts these keepers serviced that have not been scanned yet."""
    known = {a.lower() for a in known}
    out: list[str] = []
    seen: set[str] = set()
    for profile in profiles:
        if abandoned_only and profile.verdict != "abandoned":
            continue
        for target in profile.targets:
            if target in known or target in seen:
                continue
            seen.add(target)
            out.append(target)
    return out
