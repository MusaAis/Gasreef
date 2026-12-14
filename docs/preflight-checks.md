# Preflight checks

`preflight` answers one question before a send: who pays? It returns a headline and a checklist. Each check names what it read and what to change. Every section below is "do X, see Y".

Gasreef does not enforce sponsorship rules. The sponsor contract does. The checklist reports what the sponsor and the node will do.

## Run the checklist

Do: run `preflight` with a public address.

```sh
ADDR=0x...   # any public address
gasreef preflight --from $ADDR --sponsor challenge --app-run 1
```

See: one headline, then eleven checks, then the outcome and its reasons.

The headline starts with one of five prefixes.

| Prefix | Meaning |
|---|---|
| `Sponsored:` | The sponsor pays the gas. |
| `Declined:` | The sponsor will not pay. If you send it anyway, you pay gas. |
| `App reverts:` | The sponsor approves, the call fails, and the reservation is still consumed. |
| `Rejected before inclusion:` | The node refuses the transaction. Nothing is mined. |
| `Unknown:` | A read or a simulation gave no usable answer. Nothing is sent. |

The headline states the reservation, the budget left after this send, and how many sends of this size remain. It leaves them out when the sponsor exposes no budget read.

`--json` returns the existing keys plus two more.

```json
{
  "headline": "Declined: the sponsor will not pay. ...",
  "checks": [
    {"id": "vault", "status": "FAIL", "detail": "...", "fix": "..."}
  ]
}
```

- `status` is `PASS`, `WARN`, `FAIL` or `UNKNOWN`.
- `fix` is `null` on `PASS`. Every other status carries a fix.
- A `WARN` never blocks a send.

## The checks

The ids come in this order. The first failing check decides the outcome.

| Id | Reads | Fails when | Outcome |
|---|---|---|---|
| `chain` | `eth_chainId` | The node reports another chain | `REJECTED_PRE_INCLUSION` |
| `activated` | `eth_getProof` | The sender account does not exist | `REJECTED_PRE_INCLUSION` |
| `nonce` | `eth_getTransactionCount` | Never fails. It warns when the nonce you pass differs from the node's next nonce | |
| `fee-cap` | The sponsor's gas-price cap | `maxFeePerGas` is above the cap. `UNKNOWN` below the latest base fee. `WARN` if the base fee is unreadable | `REJECTED_PRE_INCLUSION` |
| `vault` | The sponsor vault | The vault rule below returns `BLOCKED` | `REJECTED_PRE_INCLUSION` |
| `exit` | The sponsor's exit amount | A sponsor exit is requested | `REJECTED_PRE_INCLUSION` |
| `sponsor-decision` | `checkPayment`, or `willPay` for the FaucetSponsor and TargetedSponsor | The sponsor declines | `REJECTED_BY_SPONSOR` |
| `quota` | The sender's remaining quota | The quota is below the charge | `REJECTED_BY_SPONSOR` |
| `target-sim` | `eth_call` of the plain call | The call reverts | `APP_REVERT_QUOTA_BURNED` |
| `sponsored-sim` | `eth_call` with the signed fields | The call fails with the signed fields | `APP_REVERT_QUOTA_BURNED` |
| `gas-size` | The gas estimate and measured gas | The gas limit is below the estimate or the measured gas | `APP_REVERT_QUOTA_BURNED` |

If no check fails and a check is `UNKNOWN`, the outcome is `UNKNOWN`. Otherwise it is `SPONSORED_OK`.

`gas-size` also warns in three cases:

- One send reserves more than 25% of the remaining budget.
- Fewer than 10 sends of this size remain after this one.
- The gas limit is more than twice the expected need.

## The three-way rule

Do: read how every simulation and required read ends.

See: exactly one of three states.

| State | Meaning |
|---|---|
| `SUCCEEDED` | The call returned a value. |
| `EXEC_FAILED` | The node reports that the execution failed. |
| `UNKNOWN` | Every other error, a timeout, or a missing or malformed value. |

`EXEC_FAILED` needs error code `3` or `-32015`. A message that contains `revert`, `out of gas` or `invalid opcode` also counts, in any case. The classifier is `classify_sim_error` in `gasreef/simclass.py`.

`UNKNOWN` is never a success and never "the app reverts". It blocks the send and the check names the failing read. Retry the read, or check the RPC endpoint.

The rule covers the chain id, the account proof, the nonce, the sponsor decision, the quota, the vault and both simulations. The gas estimate only advises: an unreadable estimate gives a `WARN`, and the simulations decide.

## The vault rule

Do: read the `vault` check.

See: locked balance, estimated water level, and a status.

The water level is an estimate: the sponsor's gas-price cap times a gas-unit count. The default is 20,000,000,000 gas units. A cap of 10 gwei gives 200 PROS. A cap of 20 gwei gives 400 PROS. Every surface says it is an estimate.

| Status | When | Effect |
|---|---|---|
| `BLOCKED` | Cap is 0, locked balance is 0, or locked balance is below the water level | `REJECTED_PRE_INCLUSION` |
| `WARN` | Locked balance is less than 5% above the water level, or below `min_vault_wei` | Listed, never blocks |
| `OK` | Locked balance covers the water level | None |

A requested sponsor exit has its own `exit` check. It blocks the send.

A paused sponsor shows in `sponsor-decision` as `Paused`, with outcome `REJECTED_BY_SPONSOR`. `watch` and the web pool view show it as `BLOCKED`.

Change the gas-unit count when you know the sponsor's real volume:

```sh
gasreef preflight --from $ADDR --gas-units 1000000000 ...
```

In the library, pass `gas_units=` and `min_vault_wei=` to `preflight`.

Where the values come from:

- A sponsor with ChallengeSponsor-style views answers through `vaultStatus()` and `paused()`.
- For such a sponsor, an unreadable `checkPayment` is `UNKNOWN`. `willPay` does not replace it.
- The other sponsors answer through SponsorRegistry: `lockedBalanceOf`, `maxGasPriceOf` and `withdrawalOf`. The pause state is not read for them, and the `vault` detail says so.

A failed vault read gives `UNKNOWN` for `fee-cap`, `vault` and `exit`.

## Two simulations

Do: read `target-sim` and `sponsored-sim` together.

See: which side failed.

- `target-sim` calls the target with `from`, `to`, `data` and `value`. A call with no data cannot revert and passes.
- `sponsored-sim` adds the signed fields: `gas`, `maxFeePerGas`, `maxPriorityFeePerGas`, `payer` and `payerData`.

If only `sponsored-sim` fails, the gas limit or the fee cap is the problem. A gas limit that is too low fails here even when the stored gas table allows it. If the node rejects the extra fields, the check is `UNKNOWN`, not a success.

A request with more than one call cannot be simulated. A request with call data and more than one call is `UNKNOWN`.

## Nonce and payer data

Do: leave the nonce unset.

See: the node's next nonce, counting unmined transactions.

The nonce used is the higher of the nonce you pass and the node's next nonce. A lower value is raised and the check warns. A higher value is kept and the check warns about the gap.

Pass `--payer-data 0x...` to `preflight`, `send` and `size`. The same bytes go to sizing, both simulations, the sponsor preview and the signature.

## Smallest safe gas limit

Do: run `size`.

```sh
gasreef size --from $ADDR --app-run 1
```

See: a gas limit, with a note that names its source.

`size` searches the smallest gas limit at which the sponsored simulation succeeds. All simulations of the search run at one block number. The result gets a 10% margin and is capped at the sponsor's gas-limit cap.

- Only `EXEC_FAILED` counts as "too low". Any other error stops the search and the result is `UNKNOWN`.
- A node that accepts the call at 21,000 gas does not constrain gas. The search then gives no number.
- Without a number, `size` uses the table of measured gas and says so in its notes.

Gas use can differ when the sponsor's state changes, for example at the first send of a period. The note repeats this.

## Exit codes

| Command | 0 | 2 | 3 | 4 |
|---|---|---|---|---|
| `preflight` | Sponsored success predicted | Failure predicted | Not used | Could not determine |
| `send` | Sponsored success observed | Refused, node refusal, or mined but failed or not sponsored | Sent, not confirmed | Could not determine |
| `size` | A size is recommended | No size recommended | Not used | Could not determine |

Exit code 1 is not used by these three commands. A missing key and an RPC error that stops the command exit with 4.

`send` without `--yes` sends nothing and exits with the preflight code. `--force` never overrides an `UNKNOWN` result.
