# Web page

The page in [`web/`](../web/) is static and read-only. It takes no key and signs nothing.
It is served at [gasreef.vercel.app](https://gasreef.vercel.app/).

## Who paid

The page reads the transaction, the receipt and two sender balances from the RPC.
It applies the same rules as [`classify`](../gasreef/decide.py).
A failed live read shows recorded data for sample transactions, labelled as recorded.

## Check an address

The page uses read-only calls like [`preflight`](../gasreef/preflight.py).
It predicts one `run(n)` call on ChallengeSponsor with a fixed gas limit and fee.
It does not run the vault or signed-field simulation checks. Use the command line for those.

## Pool health

The page reads `vaultStatus()` and `paused()` from the sponsor.

## Proof runs

This view reads a copy of the [proof file](../proof/run-20261211T174630Z.json).

## Limits

- The page reads one transaction at a time.
- A prediction can differ from the result if chain state changes.
- Old balances depend on the history that the RPC serves.

## Tests

```bash
node --test web/test/
make test
```
