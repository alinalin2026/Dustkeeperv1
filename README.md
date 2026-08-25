# 🐀 Dustkeeper V1

A read-only research tool for **EVM reward archaeology**.

Dustkeeper looks for historical transactions where a smart contract paid native currency back to the caller, then helps replay those transactions on a **local Anvil fork**. The objective is to discover old permissionless keeper/executor reward mechanisms without racing live bots or risking funds.

## What V1 does

- Etherscan V2 source + ABI retrieval.
- Historical normal/internal transaction collection.
- Detects `contract -> outer caller` native payouts.
- Groups payout patterns by function selector and caller diversity.
- Scores reward-like source/ABI clues.
- Saves JSON reports + SQLite history.
- Replays a historical transaction on a local Anvil fork.
- Can replay from an alternate caller to test whether `msg.sender` appears permissionless.
- Can extract newly-created contract addresses from a small historical block range.

## What V1 deliberately does NOT do

- No private keys.
- No public-chain transaction signing/sending.
- No liquidation racing.
- No attempt to recover other users' misplaced/unclaimed funds.
- No exploit/vulnerability execution.

## Cost

The Python code itself has **zero third-party runtime dependencies**. Etherscan and your RPC provider are external services. For an inexpensive experiment, use their free tiers and cap the number of pages/block ranges you scan.

Alchemy currently documents a 30M-compute-unit monthly free tier. Foundry/Anvil is open source and runs locally. Etherscan V2 provides source/ABI and account transaction endpoints.

## Setup

Requires Python 3.11+.

```bash
cp .env.example .env
# add ETHERSCAN_API_KEY and at least one RPC_URL_... value
```

For historical fork replay, install Foundry so `anvil` is available. Official docs: https://getfoundry.sh/

## First run without any keys

The repo contains fake fixture data so you can verify the magnifier immediately:

```bash
python -m dustkeeper demo
```

## Magnify a real contract

```bash
python -m dustkeeper magnify 0xYOUR_CONTRACT --chain base --max-pages 2
```

It creates a JSON report under `reports/` and stores the scan in `dustkeeper.sqlite3`.

## Historical replay

Take a transaction hash from a detected reward event:

```bash
python -m dustkeeper replay 0xYOUR_CONTRACT \
  --tx-hash 0xTXHASH \
  --chain base \
  --historical \
  --alt-caller
```

The transaction is executed only inside a local Anvil fork.

## Small automatic discovery experiment

Scan a small block range for contract creations:

```bash
python -m dustkeeper discover-creations \
  --chain base \
  --start-block 35000000 \
  --end-block 35000020 \
  --output contracts.txt
```

Do **small ranges first**; historical RPC reads consume provider quota.

## Next engineering steps

1. ERC-20 reward detection by joining token transfers to caller transactions.
2. Keeper-death scoring: compare historical payout cadence with current inactivity.
3. Clone/fork fingerprinting from bytecode and selectors.
4. Historical economics: token price then vs now + gas then vs now.
5. Extract live job IDs/state for candidate mechanisms.
6. Shadow earnings ledger: “would have collected X” with no real transactions.
7. Only after repeated evidence: a heavily restricted live executor.

Read `CONCEPT.md` and `V1_SPEC.md` for the frozen idea and engineering boundary.
