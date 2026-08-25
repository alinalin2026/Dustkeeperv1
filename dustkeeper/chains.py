from dataclasses import dataclass


@dataclass(frozen=True)
class Chain:
    slug: str
    chain_id: int
    native_symbol: str
    rpc_env: str
    # OP-stack chains charge a separate L1 data fee that is absent from
    # gasUsed * gasPrice, so historical net profit is overstated without it.
    # Arbitrum prices its L1 cost into gasUsed already, so it is not listed.
    op_stack: bool = False


CHAINS = {
    "ethereum": Chain("ethereum", 1, "ETH", "RPC_URL_ETHEREUM"),
    "base": Chain("base", 8453, "ETH", "RPC_URL_BASE", op_stack=True),
    "arbitrum": Chain("arbitrum", 42161, "ETH", "RPC_URL_ARBITRUM"),
    "optimism": Chain("optimism", 10, "ETH", "RPC_URL_OPTIMISM", op_stack=True),
    "polygon": Chain("polygon", 137, "POL", "RPC_URL_POLYGON"),
}


def get_chain(slug: str) -> Chain:
    try:
        return CHAINS[slug.lower()]
    except KeyError as exc:
        raise ValueError(f"Unknown chain '{slug}'. Choose: {', '.join(CHAINS)}") from exc
