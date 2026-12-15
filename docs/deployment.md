# Deployment

## Requirements

- Python 3.10 or newer, `git` and `make`.
- Network access to a Pharos Atlantic Testnet RPC endpoint.

## Install

```sh
make install
make test
```

Read-only targets need no account. They use the public RPC by default.

## Configuration

Copy `.env.example` and fill in the values. Git ignores the file.

| Variable | Purpose |
|---|---|
| `GASREEF_RPC_URL` | Optional RPC endpoint, used with `RPC=env` |
| `GASREEF_KEY_A` | Account A of the challenge |
| `GASREEF_KEY_B` | Account B of the challenge |
| `GASREEF_KEY_C` | Account C of the challenge |
| `GASREEF_KEY_DEV` | Optional development account |

Select the endpoint with `make watch RPC=env`. The default is `RPC=public`.

## Make targets

| Target | Does | Needs accounts | Broadcasts |
|---|---|---|---|
| `make demo` | Six scenarios against an in-memory model | no | no |
| `make check-proof` | Re-verifies the recorded run | no | no |
| `make gas` | Re-reads the measured gas receipts | no | no |
| `make watch` | Pool monitor | optional | no |
| `make budget` | ChallengeSponsor policy and budgets | optional | no |
| `make verify` | Predicts the six scenarios | yes | no |
| `make verify-broadcast` | Sends the six scenarios | yes | yes |
| `make survey` | Audits every sponsor over a long block range, read-only | no | no |
| `make scale` | Dry run of repeated rounds of the six scenarios | yes | no |
| `make scale ROUNDS=2 BROADCAST=1` | Sends two rounds and re-reads each from the chain | yes | yes |
| `make check-scale` | Re-verifies every saved round | no | no |
| `make scale-summary` | Adds up the saved rounds offline | no | no |
| `make scan` | Secret scan | optional | no |
| `make docs-check` | Docs check | no | no |

`make watch` passes `--allow-empty C`, because account C has no budget in the challenge. Any other empty account raises an alert.

`--sponsor` accepts `warmup`, `core`, `challenge` or a `0x` address.

## What each broadcast spends

| Command | Transactions | Who pays |
|---|---|---|
| `make verify-broadcast` | Six: four declines, one approved revert, one control | The sender pays gas for each decline. The sponsor pays for the revert and the control and spends one reservation of A and one of B |
| `make scale ROUNDS=N BROADCAST=1` | Six per round, stops at the first failed check | As for `make verify-broadcast`, N times. Each round reserves 0.00015 PROS for A and for B |
| `gasreef send --yes` | One | Depends on the predicted outcome, printed before sending |

Every send prints its prediction first. Challenge budgets are fixed, so run `make budget` before and after a broadcast.

Read [Security](security.md) before broadcasting. The command list is in [API](api.md).
