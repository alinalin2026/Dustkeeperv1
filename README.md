# 🐀 Dustkeeper V1

A read-only research tool for **EVM reward archaeology**.

Dustkeeper looks for historical transactions where a smart contract paid native currency back to the caller, then helps replay those transactions on a **local Anvil fork**. The objective is to discover old permissionless keeper/executor reward mechanisms without racing live bots or risking funds.

## What V1 does

- Etherscan V2 source + ABI retrieval.
- Historical normal/internal transaction collection.
- Detects `contract -> outer caller` native payouts.
- Groups payout patterns by function selector and caller diversity.
- Scores reward-like source/ABI clues.
- Follows a proxy to its implementation so upgradeable contracts are scored on real logic.
- Subtracts the OP-stack L1 data fee so net profit on Base/Optimism is not overstated.
- Saves JSON reports + SQLite history for both scans and replays.
- Replays a historical transaction on a local Anvil fork.
- Can replay from an alternate caller to test whether `msg.sender` appears permissionless.
- Batch-scans a list of contracts, resuming where a previous run stopped.
- Renders the V1 evidence table joining payout history to replay outcomes.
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

The transaction is executed only inside a local Anvil fork, and the outcome is
saved to the database so `dustkeeper table` can report it.

`--historical` forks at the block before the original transaction, which needs
an **archive-capable RPC endpoint**. A standard node will fail with a missing
trie node error on old blocks.

## Batch scanning

```bash
python -m dustkeeper scan-many contracts.txt --chain ethereum --max-pages 2
```

One address per line; `#` comments and blank lines are ignored. Addresses already
present in the database are skipped, so an interrupted run resumes for free.
Use `--force` to re-scan.

## The V1 evidence table

This is the artefact `V1_SPEC.md` defines success by. It joins every stored scan
to every stored replay, one row per contract/function that historically paid a
caller:

```bash
python -m dustkeeper table --chain ethereum
python -m dustkeeper table --format csv --output reports/candidates.csv
python -m dustkeeper table --min-callers 3 --min-payouts 5 --limit 25
```

Rows are ranked by proven alternate-caller replay first, then successful
historical replay, then keyword score and caller diversity. The `flags` column
marks rows that need care:

| flag | meaning |
| --- | --- |
| `refund-like` | some callers sent native currency in; the payout may be a refund, not a reward |
| `access-control-clue` | the function's source context mentions `onlyOwner`/`onlyKeeper`/similar |
| `no-l1-fee` | OP-stack chain scanned without `--with-l1-fee`; net profit is overstated |

## L2 gas accuracy

On Base and Optimism, `gasUsed * gasPrice` omits the L1 data fee, which was
historically often larger than L2 execution cost. Pass `--with-l1-fee` to fetch
it from receipts (one RPC call per payout, capped by `--l1-fee-limit`):

```bash
python -m dustkeeper magnify 0xCONTRACT --chain base --with-l1-fee
```

Arbitrum prices its L1 cost into `gasUsed` already, so it needs no enrichment.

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
