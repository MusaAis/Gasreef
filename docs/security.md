# Security

Gasreef reads Pharos Atlantic Testnet. It sends transactions only on an explicit command.

## Threat model

| Threat | Control |
|---|---|
| A private key leaks through output or the repository | Keys are read from environment configuration. They are never printed or written to evidence files. `make scan` checks tracked files for configured keys, key-like assignments, recovery phrases and URLs with a password. It matches patterns, so it can miss other forms |
| A transaction is broadcast by accident | Commands run as a dry run by default. Sending needs `--yes`, or `--broadcast` for `verify`. `send` refuses unless preflight predicts `SPONSORED_OK`. `--force` overrides a predicted failure, never an `UNKNOWN` result. `guarded_send` has no override |
| A failed read or simulation passes as a success | Each ends as `SUCCEEDED`, `EXEC_FAILED` or `UNKNOWN`. `UNKNOWN` blocks the send |
| The sponsor vault is empty or exiting | Preflight refuses a blocked vault. The water level is an estimate |
| A scenario spends a fixed budget by mistake | `verify` skips a scenario whose prediction does not fit its intent and stops at the first failed check. Preflight prints the reservation before any send |
| Fees are attributed to the wrong party | Attribution uses the approval log, balances and sponsor budgets, not `receipt.payer`. With no approval log the class is `UNKNOWN` unless the sender's balance fell by the fee. See [Fee attribution](fee-attribution.md) |
| A contract other than the sponsor emits an approval event | An approval log counts only when the sponsor address emitted it |
| A reply to a broadcast is lost | `submit` checks whether the hash is visible and waits for the receipt. `send` exits 3 and prints the hash when none arrives |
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
| `watch` extrapolates one window of approvals | `--window` sets the span. Alerts use thresholds, not forecasts |
| The vault audit reads the `vaultStatus()` view of the sponsor | A block of a sponsor whose vault cannot be read is `UNKNOWN`, and the survey still counts its transactions |
| A range audit lists declines only in blocks that contain an approval | `audit --blocks` audits chosen blocks, and `explain` classifies any single transaction |
| The scenarios use one reference app and two call arguments | The covered arguments are listed in [Proofs](proofs.md) |
| Atlantic Testnet only | `doctor` compares the chain ID with the expected value |
| A prediction compares the sponsor's preview with the same sponsor's behavior | The call simulation and the node-rule checks are independent signals. The budget readings come from the contract's own state |
| Predictions are stored in the local record and have no external timestamp | The record keeps the block of the snapshot taken before each send. `make check-proof` re-reads the budgets at that block |
| The vault change is a net value, so a top-up can hide spending | The reservations of the window are printed beside it |
| The gas floor is the highest measured sample, so a limit below it is refused although a typical call may fit | `make gas` lists the samples. `--force` overrides |
| Custom sponsors need ChallengeSponsor-style views and approval events with known signatures | Without the views, preflight returns `UNKNOWN`. An unknown event leaves the class `UNKNOWN` |
| `verify` covers the ChallengeSponsor and its reference app | The scenarios are listed in [How it works](how-it-works.md) |
| A recorded run holds six transactions from one run | Each is re-verifiable with `make check-proof`. More scenarios are on the [roadmap](roadmap.md) |

Return to the [documentation index](README.md) or see [How it works](how-it-works.md).
