# Web page

The page in [`web/`](../web/) is static and read-only. It takes no key and signs nothing.
It is served at [gasreef.vercel.app](https://gasreef.vercel.app/).

## Who paid

The page reads the transaction, the receipt and two sender balances from the RPC.
It applies the same rules as [`classify`](../gasreef/decide.py).
A failed live read shows recorded data for sample transactions, labelled as recorded.

## Check an address

The page predicts one `run(n)` call on ChallengeSponsor with a fixed gas limit and fee.
It runs 8 of the 11 checks. The verdict is the page's own.

| Check | What the page reads |
|---|---|
| `chain` | `eth_chainId` |
| `activated` | `eth_getProof` for the sender |
| `fee-cap` | The gas-price cap from `vaultStatus()` |
| `vault` | `vaultStatus()` and `paused()` |
| `exit` | The exit amount from `vaultStatus()` |
| `sponsor-decision` | `checkPayment` |
| `quota` | `remainingBudgetWei` |
| `target-sim` | `eth_call` of the target with the gas limit |

The page does not run `nonce`, `sponsored-sim` or `gas-size`. Use the command line for those.

Any `FAIL` or `UNKNOWN` blocks the verdict. A `WARN` does not block it.

## Pool health

The page reads `vaultStatus()` and `paused()` from the sponsor.
It shows `OK`, `WARN` or `BLOCKED` with a reason, and `UNKNOWN` if a value is missing.

The water level is an estimate: the gas-price cap times 20,000,000,000 gas.
The rule is the same as in [`vault.py`](../gasreef/vault.py).

## Proof runs

This view reads a copy of the [proof file](../proof/run-20261211T174630Z.json).

## Limits

- The page reads one transaction at a time.
- "Who paid" shows no evidence labels. The `explain` command shows them.
- Requests go out in bursts of up to eight, then 1.5 a second.
- A prediction can differ from the result if chain state changes.
- Old balances depend on the history that the RPC serves.

## Tests

```bash
node --test web/test/index.js
make test
```
