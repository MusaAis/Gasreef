# Vault audit

The audit answers one question: does the sponsor's vault agree with the receipts? It only reads the chain.

## Run it

Audit a block range:

```sh
gasreef audit \
  --from-block 34433826 --to-block 34433911
```

Audit chosen transactions or blocks, for example a decline. `TX` holds a transaction hash.

```sh
gasreef audit --tx "$TX"
gasreef audit --blocks 34433894 --json
```

Save the RPC answers, then repeat the audit from that record alone:

```sh
gasreef audit --tx "$TX" --record saved
gasreef audit --replay saved
```

`python scripts/record_audit.py` records the six transactions of the [recorded run](proofs.md). It then replays them with connections blocked and compares both outputs byte for byte.

## Method

For each block N the audit compares two numbers.

- Vault change: the locked balance of `vaultStatus` at block N-1, minus the locked balance at block N.
- Owed: the sum of `gasUsed x effectiveGasPrice` over sponsored transactions that the sponsor approved.

A transaction counts as owed when it has type `0x53`, names the sponsor as payer and carries the sponsor's approval log. A call that reverts after approval counts.

| Case | Treatment |
|---|---|
| Decline: status `0x0`, no approval log | Not owed. "sender paid" appears only when the sender's balance fell by exactly the fee |
| Several declines by one sender in a block | The balance fall must equal the sum of their fees |
| Direct `willPay` call | Listed as a reservation that settles nothing |
| Successful sponsored transaction without an approval log | The block is `UNKNOWN` |

A range audit finds blocks through the sponsor's `QuotaReserved` logs, read in spans of 1,000 blocks. It also compares the vault across the whole range. A change outside the audited blocks keeps the result from being all matched.

## Verdicts

Each block gets the first verdict that applies.

| Verdict | Meaning |
|---|---|
| `UNKNOWN` | A read failed or an input cannot be established |
| `NOT_RECONCILABLE` | Another write to the vault or the registry is possible |
| `MATCHED` | The vault change equals the amount owed |
| `UNEXPLAINED` | The two differ and no other write is visible |

Another write is possible when any of these appear in the block:

- A successful call to the SponsorRegistry, or a sponsor call other than a direct `willPay`.
- A log from the SponsorRegistry.
- A sponsor log that is not an approval.
- An approval log from an ordinary call that is not a direct `willPay`.
- A change of the exit amount or the gas-price cap in `vaultStatus`.

## Totals

The totals cover the blocks that were read in full. They give fees owed, vault change, and quota reserved. The JSON output adds the ratio of reserved to owed, which follows the gas limits and fee caps that senders chose. Reservations by direct calls are a separate figure.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | At least one block was audited, and everything matched |
| 1 | Any other result, including a range with no activity |
| 2 | Usage error, unusable record, replay miss or another chain |

## Record and replay

A record is one file, `rpc.json`, with every request and answer in order. It holds no RPC URL. Recording refuses moving block tags and any method that is not a read. A replay answers only from the file, and a missing answer stops the command.

## Wide survey

`make survey` audits `warmup`, `core` and `challenge` over the last 200,000 blocks in chunks of 25,000. Pass `SURVEY="--sponsor core --blocks 500000"` to change it. Each chunk is saved in `proof/survey/`, and a saved chunk is skipped when the command runs again. `python3 scripts/survey.py --summary` adds up the chunks of one run with no network. The totals list sponsored transactions, declines, distinct senders, the amount owed and the vault change.

Range discovery reads the approval log of every sponsor kind: `QuotaReserved`, `Sponsored` and the targeted `Sponsored`.

## Limits

| Limit | What bounds it |
|---|---|
| A write from an inner call that emits no log is not visible | It changes the vault figure, so the block is `UNEXPLAINED` unless the writes cancel exactly |
| Range discovery misses a block that holds only declines | Pass `--tx` or `--blocks` |
| A balance that moved for a second reason hides who paid a decline | The line says that the balance does not show the payer |
| Past-block reads need an RPC that retains state | A failed read gives `UNKNOWN` |
| The RPC endpoint is trusted for every answer | A replay repeats the arithmetic on recorded answers. It does not prove them |
| The public RPC limits the request rate | The audit sends at most 1.5 requests per second |

Return to the [documentation index](README.md) or see [Findings](findings.md).
