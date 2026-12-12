# Fee attribution

Gasreef decides who paid from five signals, all read from the chain.

1. The receipt type (`0x53`) and status.
2. The sponsor's approval log: `QuotaReserved` for the ChallengeSponsor, `Sponsored` for the FaucetSponsor. A decline has none.
3. The sender's own balance at the block before and the block of the receipt.
4. The sponsor's `remainingBudgetWei` for each account before and after.
5. The charge in the log: it equals `gas limit x maxFeePerGas`, not gas used.

The shared registry or vault balance is not used as evidence, because other participants spend from it.

## Why `receipt.payer` is not enough

In the four declined receipts, `payer` shows the sponsor's address. The sender's balance still fell by gas used x price. The decline is identified by the missing approval log and the balance change.

| Scenario | Gas used | Sender balance change (PROS) | Approval log |
|---|---|---|---|
| C claims A's identity | 29,120 | -0.000029120 | none |
| Value of 1 wei | 27,399 | -0.000027399 | none |
| Gas limit above the cap | 28,318 | -0.000028318 | none |
| Other selector | 27,983 | -0.000027983 | none |
| `run(0)` reverts | 34,233 | 0 | yes |
| B control, `run(1)` | 34,266 | 0 | yes |

## Quota

The reservation is `gas limit x maxFeePerGas` and the unused part is not refunded. The run used 150,000 gas at 1 gwei, so each approved call reserved 0.00015 PROS. With a limit of 41,120 the reservation was 0.00004112 PROS.

A call that reverts after approval spends the same reservation as a call that succeeds. Preflight predicts this when a simulation of the call reverts.

## Reproduce

```
gasreef check-proof proof/run-20261211T174630Z.json
gasreef explain 0xHASH --sponsor challenge
```
