# 0002 Fee attribution source

## Context

In declined receipts of the recorded run, the `payer` field shows the sponsor although the sender paid the gas. The field names the requested payer and not the paying party.

## Decision

Attribution uses the sponsor's approval log, the sender's balance change and the sponsor's budget readings. The `payer` field is a supporting detail only. Shared vault and registry balances are not evidence.

## Consequences

- A decline is recognized by a missing approval log and a balance change.
- Attribution needs balance reads at the block before the receipt.
- Without a sponsor approval log, the class is `REJECTED_INCLUDED` only when the sender's balance fell by exactly the fee. Otherwise it is `UNKNOWN`.
- Logs emitted by other contracts are ignored.
