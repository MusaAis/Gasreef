# Findings

Source: [`proof/run-20261211T174630Z.json`](../proof/run-20261211T174630Z.json). Environment: Pharos Atlantic Testnet, ChallengeSponsor, 6 transactions, commit `5b40528`, 2026-12-11 (UTC).

## The payer field names the sponsor on a decline

All four declined receipts show the ChallengeSponsor in `payer`. Each has status `0x0` and no `QuotaReserved` log. Each sender's balance fell by exactly gas used times gas price.

| Decline | Transaction | Gas used | Sender balance change (PROS) |
|---|---|---|---|
| C claims A's identity | `0xb83a91a72a48bb56fa7460ffedd0a1e6804beb36c3add2d54dcf28db3b2694ce` | 29,120 | -0.000029120 |
| Value of 1 wei | `0x09eb62c42258bbc41fbc99d1dc85252eb37ea28d767b54a2789485eb1fb1d26f` | 27,399 | -0.000027399 |
| Gas limit above the cap | `0x12128b13e70151f6d589910cf4baaca0630f1d5b2cb98c3115db1b5195a7806b` | 28,318 | -0.000028318 |
| Other selector | `0x16f09c7acfd35abcc859ee55172641540da530848071e733408b9d7d237d8de3` | 27,983 | -0.000027983 |

So `payer` names the requested payer. It does not show who paid.

## The reservation is larger than the receipt fee

Both approved calls set a gas limit of 150,000 at 1 gwei, so each reserved 0.000150000 PROS. Each sender's balance stayed unchanged.

| Approved call | Transaction | Reserved (PROS) | Receipt fee (PROS) | Ratio |
|---|---|---|---|---|
| `run(0)`, reverted | `0x15143c4bce7b569e83bd0bf05329555e3d49f72ebffe5bb96424a41a698319ff` | 0.000150000 | 0.000034233 | 4.38 |
| `run(1)`, succeeded | `0x58702c67f84cc78e14590c79c788cefc0acf2e5956a5f4b6337217fa545ac06d` | 0.000150000 | 0.000034266 | 4.38 |
| Both | | 0.000300000 | 0.000068499 | 4.38 |

The reverted call used the same reservation as the successful call.

## A declined request is included in a block

The [sponsored transaction proposal](https://github.com/PharosNetwork/pharos-proposal/blob/main/proposals/sponsored_transaction.md) says a transaction that fails payer authorization is invalid. It says such a transaction must not be included, and must not charge a fee.

On Atlantic, the four declines in the table above are in blocks, with status `0x0`, and each sender paid gas. A client cannot assume that a decline is free.

## The vault agrees with the receipts

A vault audit of the same six transactions returns `MATCHED` for all six blocks. Fees owed and vault change are both 0.000068499 PROS. Quota reserved is 0.000300000 PROS, 4.38 times the fees. The result is in [`report.json`](../proof/audit/report.json).

See [Vault audit](audit.md), [Fee attribution](fee-attribution.md) and the [documentation index](README.md).
