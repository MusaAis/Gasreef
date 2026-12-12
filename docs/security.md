# Security

Gasreef reads Pharos Atlantic Testnet. It sends transactions only on an explicit command.

## Threat model

| Threat | Control |
|---|---|
| A private key leaks through output or the repository | Keys are read from environment configuration. They are never printed or written to evidence files. `make scan` checks tracked files for configured keys and key-like assignments |
| A transaction is broadcast by accident | Commands run as a dry run by default. Sending needs `--yes`, or `--broadcast` for `verify`. `send` refuses unless preflight predicts `SPONSORED_OK`. `--force` overrides |
| A scenario spends a fixed budget by mistake | `verify` skips a scenario whose prediction does not fit its intent and stops at the first failed check. Preflight prints the reservation before any send |
| Fees are attributed to the wrong party | Attribution uses the approval log, balances and sponsor budgets, not `receipt.payer` alone. See [Fee attribution](fee-attribution.md) |
| Recorded evidence is altered | `make check-proof` rebuilds each transaction hash and signer from the signed fields and compares the record with the chain |
| The public RPC is overloaded | The client throttles requests and retries rate-limit errors with backoff |

## Trust

- The RPC endpoint is trusted for state, receipts, logs and past-block reads. Gasreef does not run a light client.
- The sponsor contract is trusted for decisions. `checkPayment` and `willPay` are read as the contract returns them.
- The scenario definitions in `gasreef/verify.py` are part of the code and are covered by tests.
- No step of the tool depends on a person approving a result. A person approves each broadcast by passing the flag.

## Scope and limits

| Limit | What bounds it |
|---|---|
| A prediction reads the latest block, and state can change before inclusion | `send` runs preflight immediately before it broadcasts. The receipt classification then reports what happened |
| Preflight predicts a reverting call. It does not prevent the revert | A simulation of the call runs before every send. `send` refuses a call predicted to revert |
| For the FaucetSponsor and TargetedSponsor the prediction rests on `willPay` | The account-existence check runs for every sponsor. The post-send classification reports the actual outcome |
| The TargetedSponsor has no per-sender quota | This is its documented design in the challenge starter kit. Gasreef reports its approvals with a charge of zero |
| The gas table has one to four receipts per sponsor | `make gas` re-reads each receipt. The factor is a flag, and the measured value is the floor |
| `eth_estimateGas` can return less than the gas a sponsored call uses | The measured gas of the sponsor is the floor of the advice |
| The public RPC limits request rate and log span | The client throttles and retries. Log scans run in 1,000-block spans. `--rpc env` selects another endpoint |
| Past-block reads need an RPC that retains state | `check-proof` prints `SKIP` for those checks and still runs the receipt checks |
| `watch` covers the ChallengeSponsor and extrapolates one window | `--window` sets the span. Alerts use thresholds, not forecasts |
| The scenarios use one reference app and two call arguments | The covered arguments are listed in [Proofs](proofs.md) |
| Atlantic Testnet only | `doctor` compares the chain ID with the expected value |

Return to the [documentation index](README.md) or see [How it works](how-it-works.md).
