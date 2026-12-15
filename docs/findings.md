# Findings

Source: [`proof/run-20261214T214457Z.json`](../proof/run-20261214T214457Z.json). Environment: Pharos Atlantic Testnet, ChallengeSponsor, 6 transactions, version 0.3.2, 2026-12-14 (UTC).

The [run of 2026-12-11](proofs.md) recorded the same outcomes and gas used.

## The payer field names the sponsor on a decline

All four declined receipts show the ChallengeSponsor in `payer`. Each has status `0x0` and no `QuotaReserved` log. Each sender's balance fell by exactly gas used times gas price.

| Decline | Transaction | Gas used | Sender balance change (PROS) |
|---|---|---|---|
| C claims A's identity | `0x1d8a32b4ee50062d1e45da8cac209db58ed9890511c8ed7856d851d4aedc1f9f` | 29,120 | -0.000029120 |
| Value of 1 wei | `0x2cdae2c635ab1704ecf8f6611794de078636cd7a661e905beeb73867df080fbb` | 27,399 | -0.000027399 |
| Gas limit above the cap | `0xd57694bee4c5a6e1209c1f293279df260636b8e10b0cf1504dea4deab41be768` | 28,318 | -0.000028318 |
| Other selector | `0x123c197b83996453e0a2b7dbc5c4342a94b47a77783b9b59f084993496376b6f` | 27,983 | -0.000027983 |

So `payer` names the requested payer. It does not show who paid.

## The reservation is larger than the receipt fee

Both approved calls set a gas limit of 150,000 at 1 gwei, so each reserved 0.000150000 PROS. Each sender's balance stayed unchanged.

| Approved call | Transaction | Reserved (PROS) | Receipt fee (PROS) | Ratio |
|---|---|---|---|---|
| `run(0)`, reverted | `0xcfe41bc01b68bb03e2f82c2ffd07d11eb7a396e00a8855b7cb8f5c6da851afc4` | 0.000150000 | 0.000034233 | 4.38 |
| `run(1)`, succeeded | `0x285165724e5ac7b0fc6c96296b4c9c1a7498984ec8ad979f49389c27c51627c6` | 0.000150000 | 0.000034266 | 4.38 |
| Both | | 0.000300000 | 0.000068499 | 4.38 |

The reverted call used the same reservation as the successful call.

## A declined request is included in a block

The [sponsored transaction proposal](https://github.com/PharosNetwork/pharos-proposal/blob/main/proposals/sponsored_transaction.md) says a transaction that fails payer authorization is invalid. It says such a transaction must not be included, and must not charge a fee.

On Atlantic, the four declines in the table above are in blocks, with status `0x0`, and each sender paid gas. A client cannot assume that a decline is free.

## The pattern holds across 20 runs

On 2026-12-15 the six scenarios ran 20 more times, 120 transactions in all. All 80 declined requests were included in blocks, and the senders paid 0.002256400 PROS of gas for them. The 40 approved calls, 20 reverts and 20 controls, reserved 0.006000000 PROS of quota, 0.00015 PROS each. Every prediction matched. See [Proofs](proofs.md).

## The vault agrees with the receipts

A vault audit of the six transactions of 2026-12-11 returns `MATCHED` for all six blocks. Fees owed and vault change are both 0.000068499 PROS. Quota reserved is 0.000300000 PROS, 4.38 times the fees. The result is in [`report.json`](../proof/audit/report.json).

See [Vault audit](audit.md), [Fee attribution](fee-attribution.md) and the [documentation index](README.md).
