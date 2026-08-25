# Dustkeeper — concept frozen at V1

## The metaphor

Dustkeeper is an internet creature that bends down for permissionless blockchain rewards too small, too old, or too obscure for normal operators to care about.

It is **not** a trading bot and it does **not** search for accidentally exposed balances. The target is an intentionally programmed reward where the protocol rules say an arbitrary eligible caller may perform an action and receive compensation.

## The archaeology thesis

The strongest version is not “be the fastest liquidation bot.” It is:

1. Find old contracts that historically paid arbitrary callers for performing work.
2. Detect where the old keeper/executor activity disappeared.
3. Reconstruct exactly which function produced the payment.
4. Replay historical calls in a private local fork.
5. Try the same historical state with a different caller to test whether the mechanism was actually permissionless.
6. Later, search current state for still-actionable instances.

Interesting causes of forgotten value include:

- the original keeper bot stopped running;
- a protocol moved to V2 but V1 remains alive;
- rewards were uneconomic when created but gas economics changed;
- a reward token appreciated;
- a clone/fork preserved a reward mechanism without preserving keeper infrastructure;
- tiny rewards fall below professional bots' minimum economic threshold.

## Non-negotiable boundary

Dustkeeper only treats value as rat food when the contract/protocol intentionally provides compensation to the caller for an authorized action.

Not targets:

- another wallet's claim;
- accidental transfers to a contract;
- exposed private keys;
- bugs that allow draining someone else's funds;
- bypassing authorization/access control.

“Callable” is not the same as “ours.” V1 therefore does not execute anything on a public chain.
