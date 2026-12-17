# Findings

Results from Pharos Atlantic Testnet (chain ID 688689). Each section states its date and sample. Full tables are in [Proofs](proofs.md).

| Finding | Sample |
|---|---|
| [The payer field names the sponsor on a decline](#the-payer-field-names-the-sponsor-on-a-decline) | 4 declines |
| [A declined request is included in a block](#a-declined-request-is-included-in-a-block) | 80 declines |
| [A reverted call uses quota](#a-reverted-call-uses-quota) | 2 approved calls |
| [The reservation follows the gas limit](#the-reservation-follows-the-gas-limit) | 10 transactions |
| [The outcomes repeat](#the-outcomes-repeat) | 120 transactions |
| [The vault agrees with the receipts](#the-vault-agrees-with-the-receipts) | 3 audits |

## The payer field names the sponsor on a decline

All four declined receipts show the ChallengeSponsor in `payer`. Each has status `0x0` and no `QuotaReserved` log. Each sender's balance fell by exactly gas used times gas price.

| Decline | Transaction | Gas used | Sender balance change (PROS) |
|---|---|---|---|
| C claims A's identity | `0x1d8a32b4ee50062d1e45da8cac209db58ed9890511c8ed7856d851d4aedc1f9f` | 29,120 | -0.000029120 |
| Value of 1 wei | `0x2cdae2c635ab1704ecf8f6611794de078636cd7a661e905beeb73867df080fbb` | 27,399 | -0.000027399 |
| Gas limit above the cap | `0xd57694bee4c5a6e1209c1f293279df260636b8e10b0cf1504dea4deab41be768` | 28,318 | -0.000028318 |
| Other selector | `0x123c197b83996453e0a2b7dbc5c4342a94b47a77783b9b59f084993496376b6f` | 27,983 | -0.000027983 |

So `payer` names the requested payer. It does not show who paid.

Gasreef reads the payer from other evidence:

- A sponsor approval log shows that the sponsor paid.
- Without that log, the sender paid only if its balance fell by exactly the fee.
- Any other case reads as `UNKNOWN`.

Source: [`run-20261214T214457Z.json`](../proof/run-20261214T214457Z.json), 2026-12-14 (UTC), version 0.3.2.

## A declined request is included in a block

The [sponsored transaction proposal](https://github.com/PharosNetwork/pharos-proposal/blob/main/proposals/sponsored_transaction.md) says a transaction that fails payer authorization is invalid. It says such a transaction must not be included, and must not charge a fee.

On Atlantic, declined requests are in blocks with status `0x0`, and each sender pays gas. A client cannot assume that a decline is free.

The 20 rounds of 2026-12-15 contain 80 declines. All 80 are in blocks. Their senders paid 0.002256400 PROS of gas.

## A reverted call uses quota

Both approved calls set a gas limit of 150,000 at 1 gwei. Each reserved 0.000150000 PROS, and each sender's balance stayed unchanged.

| Approved call | Transaction | Reserved (PROS) | Receipt fee (PROS) |
|---|---|---|---|
| `run(0)`, reverted | `0xcfe41bc01b68bb03e2f82c2ffd07d11eb7a396e00a8855b7cb8f5c6da851afc4` | 0.000150000 | 0.000034233 |
| `run(1)`, succeeded | `0x285165724e5ac7b0fc6c96296b4c9c1a7498984ec8ad979f49389c27c51627c6` | 0.000150000 | 0.000034266 |

The reverted call used the same reservation as the successful call.

## The reservation follows the gas limit

Quota is reserved as gas limit times fee cap, and the reservation is not refunded. The receipt fee is gas used times the effective gas price.

The same `run(1)` call ran five times with each of two gas limits, from one account.

| Per 5 transactions | Gas limit 150,000 | Gas limit 53,477 |
|---|---|---|
| Reserved quota (PROS) | 0.000750000 | 0.000267385 |
| Receipt fees (PROS) | 0.000171330 | 0.000171330 |

The fixed limit reserves 2.80 times the quota of the sized limit. Receipt fees are equal. See [reservation sizing](proofs.md#reservation-sizing).

Source: [`sizing-20261217T003010Z.json`](../proof/sizing-20261217T003010Z.json), 2026-12-17 (UTC).

## The outcomes repeat

On 2026-12-15 the six boundary scenarios ran 20 times from 3 accounts.

| Outcome | Transactions |
|---|---|
| `REJECTED_INCLUDED` | 80 |
| `APP_REVERT_QUOTA_BURNED` | 20 |
| `SPONSORED_OK` | 20 |

Every outcome matched its prediction. The 40 approved calls reserved 0.006000000 PROS of quota. See [the scale run](proofs.md#scale-run).

## The vault agrees with the receipts

Each audit compares the fees owed with the change in the sponsor's vault.

| Audit of the ChallengeSponsor | Matched blocks | Owed and vault change (PROS) | Reserved quota (PROS) |
|---|---|---|---|
| Six transactions of 2026-12-11 | 6 of 6 | 0.000068499 | 0.000300000 |
| 50,000 blocks | 13 of 13 | 0.000445260 | 0.009132900 |
| 200,000 blocks | 95 of 95 | 0.003254181 | 0.079655860 |

The ranges can overlap, so the rows do not add up to a total.

The 200,000-block range holds 91 sponsored transactions from 67 senders. Of these, 32 reverted after approval.

The `warmup` and `core` sponsors have 114 approval blocks in the same range. Their vault view is not readable, so those blocks are `UNKNOWN`.

See [Vault audit](audit.md), [Fee attribution](fee-attribution.md) and the [documentation index](README.md).
