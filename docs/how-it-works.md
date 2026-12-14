# How it works

![Gasreef flow](assets/how-it-works.svg)

## Preflight

`preflight` reads facts with read-only calls and runs eleven checks. The first failing check decides. A read with no usable answer is `UNKNOWN` and blocks a send. See [Preflight checks](preflight-checks.md).

## Explain

`explain` reads the transaction and receipt. It classifies from the receipt type and status, the sponsor's approval log, the sender's balance before and after, and the charge in the log. Approval logs count only when the sponsor emitted them. Without one, only the sender's balance change shows that the sender paid. Otherwise the class is `UNKNOWN`. See [Fee attribution](fee-attribution.md).

## Verify

`verify` predicts each scenario with `checkPayment`, optionally sends it, classifies the receipt and checks an invariant against `remainingBudgetWei` readings.

| Scenario | Predicted | Invariant |
|---|---|---|
| Account C claims Account A in `payerData` | `REJECTED_BY_SPONSOR` | Declined, no approval log, every budget unchanged |
| Account A attaches value | `REJECTED_BY_SPONSOR` | Declined, every budget unchanged |
| Account A exceeds the gas cap | `REJECTED_BY_SPONSOR` | Declined, every budget unchanged |
| Account A calls another selector | `REJECTED_BY_SPONSOR` | Declined, every budget unchanged |
| Account A sends `run(0)` | `APP_REVERT_QUOTA_BURNED` | Budget falls by exactly the reservation, sender balance unchanged |
| Account B control | `SPONSORED_OK` | Budget falls by the reservation, sender balance unchanged |

`verify` skips a scenario whose prediction does not fit its intent. It stops at the first failed check.

## Check-proof

`check-proof` re-checks a recorded run without keys or sending. For each transaction it rebuilds the hash from the signed fields and recovers the signer. It compares the request with the record and re-classifies the outcome from the approval log. It checks the `QuotaReserved` arithmetic and the block order. A record that holds fewer than the full scenario list fails the ledger check.

When the RPC serves past blocks, it also re-reads `remainingBudgetWei` and the sender balance at the recorded blocks. Checks that need past blocks print `SKIP` when the RPC does not serve them.

## Gas advice

The sponsor reserves `gas limit x maxFeePerGas` whether or not the gas is used. `gasreef gas` lists the gas used by measured sponsored transactions and re-reads each receipt. `--auto-gas` sets the limit to 1.2 times the larger of the node estimate and the highest measured gas for that sponsor. For the ChallengeSponsor the limit never exceeds the sponsor's own cap. Measured receipts are in [Proofs](proofs.md).

## Pool monitor

`watch` reads the sponsor's `vaultStatus` now and at the start of a block window. It reads the `QuotaReserved` logs of the window in 1,000-block spans. It reports the vault change, per-account budgets, calls left and a depletion estimate. It exits 1 when an alert fires: a paused sponsor, a non-zero exit amount, a low vault, an account with few calls or no budget, or a value it cannot read. `--allow-empty` names an account that is expected to be empty. `--sponsor` selects another sponsor with ChallengeSponsor-style views.

See [API](api.md) for every command and option.
