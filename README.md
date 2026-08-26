# 🐀 Dustkeeper V1

A read-only research tool for **EVM reward archaeology**.

Dustkeeper looks for historical transactions where a smart contract paid native currency back to the caller, then helps replay those transactions on a **local Anvil fork**. The objective is to discover old permissionless keeper/executor reward mechanisms without racing live bots or risking funds.

## The order that matters

Payout history answers *"did this mechanism ever pay a caller"*. That is not the
question that decides whether a candidate is worth anything. Two contracts with
identical, rich histories differ entirely on whether any job is still unclaimed
and whether the contract still holds a balance to pay from.

So the funnel puts the cheap kill-shot questions first:

```
sample-era  ->  scan-many  ->  trace-keepers  ->  probe     ->  replay   ->  table
find seeds      history        follow the         alive?        still        ranked
from old                       dead bots          funded?       works?       evidence
blocks              ^                             work now?
                    |                                 |
                    +---- new candidate contracts <---+
```

`probe` costs two RPC calls to kill a dead or empty candidate, and only
survivors justify a fork replay. `table --only-live` shows what is left.

## Finding a seed with no prior knowledge

Starting a hunt needs a contract that once paid callers, and picking one by hand
means already knowing the answer. `sample-era` reads blocks from a chosen period
and looks for the automation shape in raw block data — **a few addresses calling
the same selector over and over** — before any Etherscan call is made:

```bash
python -m dustkeeper sample-era --chain ethereum \
  --from-date 2020-01-01 --to-date 2021-06-30
```

Dates are resolved to block numbers by binary search on block timestamps, so
nothing is hardcoded and nothing goes stale.

### What the first real run taught this command

Ranking by distinct sender count returns the busiest contracts on the chain:

| contract | senders | calls | calls/sender |
| --- | --- | --- | --- |
| USDT `transfer` | 2726 | 4602 | 1.7 |
| Uniswap V2 `swapExactETHForTokens` | 839 | 883 | **1.05** |

One call per sender is a crowd of people each doing a thing once — users acting
for themselves, and the most picked-over contracts in existence. Automation is
the opposite shape: **a handful of addresses, each calling repeatedly.** So the
ratio is the signal and the crowd is what has to be excluded:

- `--min-senders` (2) — one operator's private bot proves nothing about whether
  anyone else may call it.
- `--max-senders` (60) — thousands of callers means a token transfer or a router
  hop, not a bounty.
- `--min-repeat` (2.0) — calls per sender, the automation signature itself.

The second run then returned token `transfer` in nine of fifteen rows, at up to
22.7 calls per sender. Those pass every test above — an exchange hot wallet or a
payout script calling `transfer` hundreds of times **is** automation — but it is
automation moving its own funds, and nobody is paying those callers. Standard
token and ownership selectors are therefore dropped outright, overridable with
`--include-token-calls`.

The selector table in `dustkeeper/selectors.py` is computed from signatures
through keccak at import rather than hardcoded as hex, so it cannot drift from
the hashes the rest of the tool computes, and recognised selectors are printed
by name.

### Two false-positive classes the first real scan surfaced

Both pass the money-first filter — the contract sends native currency to
whoever called it — but neither is a permissionless caller reward.

**Owner withdrawal.** `withdrawEth(uint256)`, `claimProfits()` and similar
showed up with exactly one payout to exactly one caller. That is the contract
owner taking their own money out, not an arbitrary caller earning a fee.
`unique_callers <= 1` is flagged `single-caller` and demoted in ranking rather
than dropped, since a genuinely rare one-off bounty would look identical from
the outside and should stay visible under `--min-callers`.

**Self-service withdrawal.** The sharper case: WETH's `withdraw(uint256)`
returned in the same scan with 70 distinct callers across 118 payouts —
diverse, repeated, exactly the shape a keeper scan looks for. Every one of
those payouts was a user unwrapping WETH they had deposited themselves.
`unique_callers` cannot tell this apart from a real bounty; the payout amounts
can. A fixed bounty pays roughly the same amount every time. A self-service
withdrawal pays back whatever that specific caller happened to put in, so the
variance is high. Dustkeeper computes the coefficient of variation of payout
size per method and flags `self_service` when a withdrawal-shaped name
(`withdraw`, `unwrap`, `redeem`, `exit`, `unstake`) combines with high variance.
Both signals are demotions in ranking, not exclusions — the heuristic can be
wrong in either direction, so the row stays visible rather than disappearing.

A live run also found the coefficient-of-variation check alone missing a real
case: CryptoPunksMarket's `withdraw()` -- an address-keyed balance from selling
punks or losing a bid, one of the most famous stuck-fund patterns on Ethereum,
excluded under `CONCEPT.md` as "another wallet's claim" all the same. Its
payouts happened to vary little enough to slip past the variance threshold. The
fix does not need variance at all: a **zero-argument** function has no
calldata to say which job or address to pay, so the only place the amount can
come from is a balance the contract already tracks against `msg.sender`. That
makes it self-service by construction whenever the name also looks
withdrawal-shaped, independent of how flat the historical payouts look.
A function taking an argument (`withdrawBidForPunk(uint256)`) still needs the
variance signal, since the argument could in principle name an arbitrary
target.

### The sampling bias, stated plainly

`sample-era` selects contracts that were **busy** in the chosen era. Busy
contracts are usually still busy — large, live systems that never lost their
keeper. The first real scan bore this out: 15 of 40 seeds showed caller payouts,
and the biggest held over 15,000 ETH, which is not the balance of a forgotten
contract.

That is the opposite of what this project is looking for, so the abandonment
filter is not optional:

```bash
python -m dustkeeper table --min-idle-days 365 --only-live
```

A mechanism that paid a caller last week has a keeper. Rows paying within 90
days are flagged `still-active` regardless of what else they score.

**A live contract's balance is not unclaimed.** `work_now=yes` on a busy
exchange or vault almost always means pending balances that belong to its
users — explicitly out of bounds under `CONCEPT.md`. Treat a work signal on a
`still-active` contract as a false positive, not a find.

### What this command can and cannot do

It reads block data, which shows who called what. It cannot see native currency
moving *back* to the caller — that needs receipts or traces. So it is a cheap
noise filter that produces plausible candidates, not a test of whether anything
paid. `scan-many` and the magnifier are that test, by joining internal
transactions to callers. Do not expect `sample-era` output to be full of
bounties; expect it to be worth scanning.

Sampling had a second flaw the same run exposed. Blocks spread evenly across
eighteen months sit ~17,000 apart, so a keeper firing every block still appears
**once**, and repetition is invisible by construction. The command now reads
`--windows` runs of `--window-size` consecutive blocks instead, at the same
total block-read cost.

Output feeds straight into `scan-many`.

## Following dead keepers instead of enumerating contracts

Scanning contracts to find ones that paid arbitrary callers is expensive and
biased: it can only rank what already has a rich history, and a rich history
correlates with an emptied queue.

Inverting the search is cheaper and the evidence is stronger. Every caller in a
detected payout is, by construction, a wallet somebody automated because calling
that contract paid. Pull that wallet's own history and it names every other
contract it serviced — contracts that demonstrably paid an arbitrary address,
were profitable enough to automate, and that nobody had to guess at.

```bash
python -m dustkeeper trace-keepers --chain ethereum --output candidates.txt
python -m dustkeeper scan-many candidates.txt --chain ethereum
```

One seed contract expands into a candidate set, and each scan yields more
callers to follow. It also removes the need to hand-assemble a starting list.

### The distinction that decides whether this works

A keeper that stopped is not automatically a lead. What matters is **how** it
stopped:

| verdict | meaning | worth following? |
| --- | --- | --- |
| `abandoned` | the wallet went silent everywhere — the operator quit | **yes** — its feeding grounds may still hold work |
| `migrated` | still running, but stopped calling the contracts that paid it | **no** — it chose to stop, usually because nothing was left |
| `active` | still working those contracts | no — still covered |
| `not_keeper` | too few calls, or too varied to be automated | no |

Silence is measured against **the contracts that paid the wallet**, not the
wallet's activity in general — a bot that moved to new work is not silent, but
it has still stopped feeding here. Only `abandoned` keepers' targets are emitted
by default; `--include-active` overrides that.

Conflating `abandoned` with `migrated` is the fastest way to spend a month
digging empty holes, because a bot that walks away from a contract is direct
evidence about that contract.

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
- Profiles the wallets that were paid and follows them to the other contracts
  they serviced, distinguishing an abandoned bot from one that merely moved on.
- Probes current state: runtime code, native balance, standard keeper
  interfaces (`checkUpkeep`, `workable`, `checker`) and ABI-derived queue views.
- Renders the V1 evidence table joining current state, payout history and
  replay outcomes.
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

Requires Python 3.11+. On a fresh machine:

```bash
bash setup.sh
```

It checks the Python version, prompts for your keys, writes a `600`-mode
`.env` (git-ignored), and runs the checks below. To do it by hand instead:

```bash
cp .env.example .env
# add ETHERSCAN_API_KEY and at least one RPC_URL_... value
```

## Check before you scan

```bash
python -m dustkeeper doctor --chain ethereum
```

Every check answers one question that would otherwise surface as an opaque
traceback halfway through a long run: is the key present, does the host answer,
is the key valid, is the RPC pointed at the chain you think, does it serve
archive state, and is `anvil` installed.

The report names the chain it checked, since a key valid for one chain is not
necessarily valid for another.

Only missing or rejected keys, a plan that does not cover the chain, and an
unreachable or wrong-chain RPC block a scan. A non-archive node is a warning: `scan-many`, `trace-keepers` and `probe`
all work without archive access, and only `replay --historical` needs it.

For historical fork replay, install Foundry so `anvil` is available. Official docs: https://getfoundry.sh/

## First run without any keys

The repo contains fake fixture data so you can verify the magnifier immediately:

```bash
python -m dustkeeper demo
```

## Magnify a real contract

```bash
python -m dustkeeper magnify 0xYOUR_CONTRACT --max-pages 2
```

Every command defaults to `--chain ethereum`. A free Etherscan key covers
Ethereum mainnet only; other chains need a paid plan, and the error says so
rather than repeating a doomed request for every address in a batch.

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

The fork's EVM hardfork is pinned to London regardless of which block it forks
from. Anvil's `eth_sendTransaction` always builds an EIP-1559 transaction, and
a fork left to auto-detect its hardfork from a pre-London block (before ~April
2021 — most of the archaeology era) then rejects its own transaction with "not
supported by the current hardfork." Pinning keeps the *state* historical while
letting the EVM accept the shape Anvil constructs; it does not change
application logic, and the gas-cost differences between hardforks are already
covered by doubling the estimated gas limit before sending.

### `--historical` is not optional, and forgetting it invalidates the test

Omitting `--historical` forks at **today's** chain head and replays old
calldata against it. Whatever job or round that calldata refers to has almost
always already been consumed since the original call, years ago, so the
replay reports zero regardless of whether the mechanism was ever
permissionless. A batch of manual replays run without `--historical` will
uniformly show `inferred_gross_native_reward_wei: 0` — that is not evidence
the candidates are dead, it is evidence the test never looked at the right
moment. `replay` prints a loud warning to stderr whenever `--historical` is
left off, specifically so this failure mode cannot happen silently again.

## Batch scanning

```bash
python -m dustkeeper scan-many contracts.txt --chain ethereum --max-pages 2
```

One address per line; `#` comments and blank lines are ignored. Addresses already
present in the database are skipped, so an interrupted run resumes for free.
Use `--force` to re-scan.

## Probing for work that exists right now

This is the stage that kills most candidates, and it runs before any replay:

```bash
python -m dustkeeper probe --chain ethereum --only-with-payouts
```

Each contract fires several RPC calls in a row — a code check, a balance
check, up to six keeper-interface probes, up to 25 state-view reads, and a
reward-call replay — with nothing pacing them by default. Across hundreds of
contracts that can burst well past a free-tier RPC provider's
requests-per-second limit (Alchemy's free tier caps throughput at 300/s) even
though the *total* call count is well within the monthly quota. If a provider
dashboard shows a throughput spike, add `--sleep`:

```bash
python -m dustkeeper probe --chain ethereum --only-with-payouts --sleep 0.05
```

A provider that starts throttling (HTTP 429) is already retried with backoff
by `net.py`, so a burst does not corrupt results — it just slows down while
the retries absorb it. `--sleep` avoids triggering the throttle in the first
place, which is faster in practice than paying the retry cost repeatedly.

For every stored scan it checks, in order:

1. **Runtime code** — `eth_getCode` empty means self-destructed. Dead, stop.
2. **Native balance** — zero means nothing to pay a native reward from.
3. **Work signal** — call standard keeper entrypoints and any zero-argument
   view whose name suggests a queue.

It also re-runs each historical reward call today, as a static `eth_call` from
an address that is not the original caller, and reads **why** it fails.

### Revert reasons are evidence, not errors

Every terminal-reward scanner treats a reverting call as a dead end. The reason
string says otherwise:

| revert says | classification | meaning |
| --- | --- | --- |
| call succeeds | `callable` | satisfiable from an arbitrary address right now |
| `already settled` | `done` | that job is consumed |
| `epoch not closed`, `too early`, `cooldown` | **`precursor`** | the reward is real and something else must happen first |
| `only keeper`, `caller is not owner` | `permissioned` | not permissionless; killed |
| `Pausable: paused` | `paused` | switched off |

`precursor` is the interesting one, and it is why `work_now` has four states
rather than two. A contract whose reward function reverts with *"epoch not
closed"* is not empty — it is **waiting on an action that itself pays nothing**,
which is exactly why nobody has done it. That is the cheap, tractable end of
chasing multi-step opportunities: rather than searching forward through
sequences of harmless actions, work backward from a reward that is already
known to pay and ask what is blocking it.

`--only-live` keeps `precursor` rows. Only a consumed queue is a kill.

The work signal is otherwise deliberately conservative. `work_now=yes` requires
a reward call that succeeds, a standard keeper interface returning true
(`checkUpkeep`, `workable`, `checker`, `canExec`), or a **strong** state view
returning non-zero — a name containing
`pending`, `unclaimed`, `claimable`, `outstanding`, `due`, `ready`. Names like
`count`, `total` or `length` are recorded but treated as **weak**: a lifetime
total says nothing about what is still open. `work_now=unknown` means nothing
was callable, which is not the same as an empty queue.

Only zero-argument views are probed. Calling `pendingAt(uint256)` would need a
guessed job id, and a wrong guess reverts indistinguishably from an empty queue.

Probing needs only an RPC endpoint — the view candidates are extracted from the
ABI during `magnify`, so no second Etherscan call is made.

## The V1 evidence table

This is the artefact `V1_SPEC.md` defines success by. It joins every stored scan
to every stored replay, one row per contract/function that historically paid a
caller:

```bash
python -m dustkeeper table --chain ethereum --only-live
python -m dustkeeper table --format csv --output reports/candidates.csv
python -m dustkeeper table --min-callers 3 --min-payouts 5 --limit 25
```

Rows are ranked with **current state ahead of history**: work available now,
then alive, then funded, then proven alternate-caller replay, then historical
replay, then keyword score and caller diversity. A contract with a decade of
payouts and an empty queue ranks below one that says it has work today.

`--only-live` drops rows that probing already killed — no code, no balance, or
an explicit empty-queue signal. Unprobed contracts are kept, because absence of
a probe is not a negative result.

### `--gold-only`: rows with a real, confirmed payout

Every other filter and flag in this table is a clue pointing at a candidate
worth testing. `--gold-only` shows only rows that have actually cleared the
one test that matters — `replay --historical --alt-caller` was run, and it
paid real money to an address that had never touched the contract:

```bash
python -m dustkeeper table --gold-only
```

A row qualifies only when `alt_replay == yes` **and** none of `self-service`,
`single-caller`, `still-active`, `refund-like`, `access-control-clue`, or
`killed` are set. Nothing before that step counts, however good it looks —
a candidate with clean flags, a long idle period, and a funded balance is
still a guess until an alt-caller replay actually pays it.

`alt_replay == yes` itself used to mean only "the call did not revert" — which
a call can do while transferring nothing, e.g. when old calldata no longer
matches any live job. That was fixed at the source: `alt_replay` now requires
the alternate caller's simulated payout to be strictly greater than zero.
Recomputing `--gold-only` needs no rescanning, since it reads from replay
results already stored.

The `flags` column marks rows that need care:

| flag | meaning |
| --- | --- |
| `refund-like` | some callers sent native currency in; the payout may be a refund, not a reward |
| `access-control-clue` | the function's source context mentions `onlyOwner`/`onlyKeeper`/similar |
| `no-l1-fee` | OP-stack chain scanned without `--with-l1-fee`; net profit is overstated |
| `ramping` | payouts grow with delay — waiting increases the prize |
| `resurrected` | was marginal when abandoned, comfortably profitable at today's gas |
| `still-active` | paid a caller within 90 days — it has a keeper, it is not forgotten |
| `single-caller` | only one address has ever been paid — almost always the owner withdrawing their own funds |
| `self-service` | payout size varies with the caller on a withdrawal-shaped name — likely their own deposited funds, not a bounty |
| `killed` | probing found no code or no balance |
| `unprobed` | current state unknown; run `dustkeeper probe` |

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
