# How preflight decides

`gasreef preflight` reads facts with read-only calls, then `predict()` in `gasreef/decide.py` applies these checks in order. The first match decides.

1. The sender account does not exist (`eth_getProof`, `isExist`): `REJECTED_PRE_INCLUSION`.
2. `maxFeePerGas` is above the payer's gas-price cap in the registry (read for the ChallengeSponsor): `REJECTED_PRE_INCLUSION`.
3. The sponsor's own preview declines: `REJECTED_BY_SPONSOR`. For the ChallengeSponsor this is `checkPayment`, which names the reason (`WrongSelector`, `NonZeroValue`, `GasLimitTooHigh`, `InsufficientBudget` and others). For the other sponsors it is `willPay`.
4. The remaining allowance is below the charge: `REJECTED_BY_SPONSOR`.
5. The gas limit is below the node's gas estimate: `APP_REVERT_QUOTA_BURNED`, because the call would run out of gas after the reservation.
6. A simulation of the call (`eth_call`) reverts: `APP_REVERT_QUOTA_BURNED`.
7. Otherwise: `SPONSORED_OK`.

If the sponsor's preview cannot be read, the result is `UNKNOWN`.

## Advice that does not change the outcome

- The charge note: quota is charged on `gas limit x maxFeePerGas`.
- A gas limit far above the need. The limit suggested is 1.2x the larger of the node estimate and the highest gas measured for that sponsor (`gasreef gas`).
- A gas limit below the measured gas: the call may run out of gas.

## One decision module

`explain` classifies receipts with the same module. `tests/test_core.py` checks that the outcome predicted from the facts before sending agrees with what the chain recorded for real sponsored transactions.

Gasreef does not enforce any rule. The sponsor contract decides, and Gasreef reports what the contract's own preview and the chain say.
