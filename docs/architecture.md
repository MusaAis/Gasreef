# Architecture

Gasreef reads chain state through JSON-RPC. It signs a transaction only when a command is told to send.

## Modules

| Module | Purpose |
|---|---|
| `gasreef/abi.py` | Encodes `willPay` and `checkPayment` calldata for a payment context |
| `gasreef/tx.py` | Builds, signs and verifies type `0x53` transactions |
| `gasreef/events.py` | Decodes sponsor approval logs |
| `gasreef/decide.py` | `predict` and `classify`: the one decision module |
| `gasreef/preflight.py` | Gathers facts with read-only calls |
| `gasreef/challenge.py` | ChallengeSponsor reads: budgets, policy, preview, vault |
| `gasreef/explain.py` | Explains a transaction from its receipt |
| `gasreef/probe.py` | Asks `willPay` about many request variants |
| `gasreef/runner.py` | Sends one transaction and takes snapshots |
| `gasreef/verify.py` | Boundary scenarios and invariants |
| `gasreef/proof.py` | Renders the proof ledger |
| `gasreef/checkproof.py` | Re-verifies a recorded run from chain data |
| `gasreef/gas.py` | Measured gas and gas-limit advice |
| `gasreef/watch.py` | Pool monitor |
| `gasreef/scan.py` | Secret scan of tracked files |
| `gasreef/rpc.py` | Rate-limited JSON-RPC client |
| `gasreef/cli.py` | Command line |

## Data flow

- The read path uses `eth_call`, `eth_getProof`, `eth_getLogs`, `eth_estimateGas`, `eth_getBalance` and block lookups.
- The write path uses `eth_sendRawTransaction` and runs only from `send` and `verify --broadcast`.
- `predict` and `classify` share one module, so a prediction and an observation use the same classes.
- The proof ledger is built from snapshots taken before and after each transaction.

## Trust boundaries

The RPC endpoint supplies state, receipts and logs. The sponsor contract supplies decisions. Gasreef recomputes transaction hashes and signers locally.

Details are in [Security](security.md). The flows are described in [How it works](how-it-works.md).
