# How it works

![Gasreef flow](assets/how-it-works.svg)

## Preflight

`preflight` reads facts with read-only calls. Then `predict()` in `gasreef/decide.py` applies these checks in order. The first match decides.

1. The sender account does not exist (`eth_getProof`, `isExist`): `REJECTED_PRE_INCLUSION`.
2. `maxFeePerGas` is above the payer's registry gas-price cap (read for the ChallengeSponsor): `REJECTED_PRE_INCLUSION`.
3. The sponsor's own preview declines: `REJECTED_BY_SPONSOR`. The ChallengeSponsor names the reason through `checkPayment`. Other sponsors answer through `willPay`.
4. The remaining allowance is below the charge: `REJECTED_BY_SPONSOR`.
5. The gas limit is below the node's gas estimate: `APP_REVERT_QUOTA_BURNED`.
6. A simulation of the call (`eth_call`) reverts: `APP_REVERT_QUOTA_BURNED`.
7. Otherwise: `SPONSORED_OK`.

A preview that cannot be read returns `UNKNOWN`. Advice lines never change the outcome: the charge note, a gas limit far above the need, and a limit below the measured gas.

## Explain

`explain` reads the transaction and receipt. It classifies from the receipt type and status, the sponsor's approval log, the sender's balance before and after, and the charge in the log. See [Fee attribution](fee-attribution.md).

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

`check-proof` re-checks a recorded run without keys or sending. For each transaction it rebuilds the hash from the signed fields and recovers the signer. It compares the request with the record and re-classifies the outcome from the approval log. It checks the `QuotaReserved` arithmetic and the block order.

When the RPC serves past blocks, it also re-reads `remainingBudgetWei` and the sender balance at the recorded blocks. Checks that need past blocks print `SKIP` when the RPC does not serve them.

## Gas advice

The sponsor reserves `gas limit x maxFeePerGas` whether or not the gas is used. `gasreef gas` lists the gas used by measured sponsored transactions and re-reads each receipt. `--auto-gas` sets the limit to 1.2 times the larger of the node estimate and the highest measured gas for that sponsor. For the ChallengeSponsor the limit never exceeds the sponsor's own cap. Measured receipts are in [Proofs](proofs.md).

## Pool monitor

`watch` reads the sponsor's `vaultStatus` now and at the start of a block window. It reads the `QuotaReserved` logs of the window in 1,000-block spans. It reports the vault change, per-account budgets, calls left and a depletion estimate. It exits 1 when an alert fires: a paused sponsor, a non-zero exit amount, a low vault, or an account with few calls left.

See [API](api.md) for every command and option.
