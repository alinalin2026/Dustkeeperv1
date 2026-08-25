# Dustkeeper V1 — Magnifying Glass + Simulator

## Goal

Answer one narrow question cheaply:

> Do old EVM contracts contain historical caller-reward mechanisms that can be identified and independently reproduced in a local fork?

V1 is evidence gathering. It has no private keys and no public-chain executor.

## Magnifying Glass

Given a contract address, V1:

1. pulls verified source + ABI from Etherscan V2;
2. pulls normal transactions to the contract;
3. pulls internal transactions;
4. joins transactions by hash;
5. finds calls where the contract sent native currency back to the outer caller;
6. groups those payouts by function selector;
7. measures payout count, unique callers, historical reward, gas and last activity;
8. scores source/ABI for reward/keeper/settlement language;
9. writes JSON + SQLite evidence.

This “money first, code second” filter avoids sending millions of contracts to AI.

## Simulator

Given a historical payout transaction, V1:

1. forks the chain locally with Anvil at the block immediately before the original transaction;
2. replays the exact calldata from the original caller;
3. measures gas and caller balance change;
4. optionally replaces `msg.sender` with a fresh test address and replays the same calldata;
5. if the alternate caller succeeds and itself receives native value, this is strong evidence of a permissionless caller-reward mechanism.

No transaction reaches the public blockchain.

## Current limitations

- Native-currency caller payouts only; ERC-20 reward reconstruction is V1.1.
- Transaction-history pagination is deliberately capped for cheap experiments.
- A historical reward does not imply an opportunity exists today.
- Alternate-caller replay can fail even for a legitimate permissionless mechanism if calldata embeds an address or current state differs.
- Source keyword scoring is a heuristic, not an authorization proof.
- Discovery of every old contract is not solved in V1; small block-range contract-creation discovery is included for experiments.

## Success criterion

V1 succeeds if it produces a table of contracts/functions for which:

- historical caller payouts are observable;
- local historical replay succeeds;
- alternate-caller historical replay succeeds in at least some cases;
- the gross reward and gas cost can be quantified.

Only after that do we build the “current crumb finder.”
