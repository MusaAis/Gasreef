# Fee attribution

Gasreef decides who paid from five signals read from the chain.

1. The receipt type (`0x53`) and status.
2. The sponsor's approval log: `QuotaReserved` for the ChallengeSponsor, `Sponsored` for the FaucetSponsor. A decline has none.
3. The sender's balance at the block before the receipt and at its block.
4. The sponsor's `remainingBudgetWei` for each account before and after.
5. The charge in the log, which equals `gas limit x maxFeePerGas` and not the gas used.

The shared registry and vault balances are not evidence, because other accounts spend from them.

## Why `receipt.payer` is not enough

In every declined receipt of the recorded run, `payer` shows the sponsor's address. The sender's balance still fell by gas used times price. A decline is identified by the missing approval log and the balance change. See [decision record 0002](adr/0002-fee-attribution-source.md).

The classification rules are:

- An approval log emitted by the sponsor means the sponsor approved. Logs from other contracts are ignored.
- Without such a log, the class is `REJECTED_INCLUDED` only when the sender's balance fell by exactly gas used times price.
- Anything else is `UNKNOWN`, for example an unreadable balance or a second balance change in the same block.

| Scenario | Gas used | Sender balance change (PROS) | Approval log |
|---|---|---|---|
| C claims A's identity | 29,120 | -0.000029120 | none |
| Value of 1 wei | 27,399 | -0.000027399 | none |
| Gas limit above the cap | 28,318 | -0.000028318 | none |
| Other selector | 27,983 | -0.000027983 | none |
| `run(0)` reverts | 34,233 | 0 | yes |
| B control, `run(1)` | 34,266 | 0 | yes |

Source: recorded run of 2026-12-11, Atlantic Testnet, 6 transactions, commit `5b40528`.

## Quota

The reservation is `gas limit x maxFeePerGas`. The unused part is not refunded. A call that reverts after approval spends the same reservation as a call that succeeds. Preflight predicts this when a simulation of the call reverts. The reservation of each call is in the ledger in [Proofs](proofs.md).

Re-check the table with `make check-proof`. See [Outcomes](outcomes.md) for the classes.
