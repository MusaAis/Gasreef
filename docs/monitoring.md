# Monitoring

`gasreef watch` reads a sponsor vault and the budgets of chosen accounts. It reports one status and exits with a code a script can act on. It only reads the chain.

## Run it

```sh
gasreef watch --allow-empty C
gasreef watch --json --gas-units 20000000000
```

`--sponsor` takes `warmup`, `core`, `challenge` or a `0x` address, and defaults to `challenge`. For `warmup` and `core`, the paused state and the past vault balance are not read. `core` logs carry no amounts, so reserved quota is `null`. A read the verdict needs that fails gives `UNKNOWN`. `--block` pins the reads, `--replay` answers from a record, and `--interval` repeats the report.

`--allow-empty` names an account that is expected to have no budget. `--account` adds an address to watch. `--window` sets how many blocks the burn rate covers.

## Status

The status answers one question: will the sponsor still approve calls?

| Status | Meaning | Exit code |
|---|---|---|
| `OK` | The vault covers the estimated water level and nothing else needs attention | 0 |
| `WARN` | The vault is thin, an account is low, or a read for the report failed | 2 |
| `BLOCKED` | The sponsor will decline calls | 3 |
| `UNKNOWN` | A vault value could not be read | 4 |

Exit code 1 is not used. A failed vault read never exits 0.

`BLOCKED` means one of these holds. The registry is paused. An exit request is open. The gas-price cap is 0. The locked balance is 0 or below the estimated water level.

`WARN` means the locked balance is less than 5% above the estimated water level, or below the optional floor. It also covers a low or unreadable account budget, an unreadable burn and failed log windows. An account with no budget warns unless `--allow-empty` names it.

`BLOCKED` is never lowered by a `WARN` condition. A vault that cannot be read in part is `UNKNOWN` unless the readable part already shows `BLOCKED`.

## Water level

The sponsor reserves `gas limit x maxFeePerGas` for each call. The vault cap sets the highest fee a call may name. The vault must cover the calls in flight at that fee.

Gasreef estimates the water level as the gas-price cap times a number of gas units. The default is 20,000,000,000 gas units. A 10 gwei cap gives 200 PROS. A 20 gwei cap gives 400 PROS.

The value is an estimate. The sponsor does not publish it. Every surface says so: the JSON field `water_level_is_estimate` is `true`.

Set the gas units with `--gas-units`. Choose the number of units of gas that your pool must have in flight at one time.

```sh
gasreef watch --gas-units 10000000000
```

A vault of 410 PROS at a 20 gwei cap is `WARN`. The same vault at 10 gwei is `OK`.

## Optional floor

`--min-vault` sets an extra floor in PROS. A vault below the floor is `WARN`. The floor has no default. It adds to the water-level rule and does not replace it.

A vault of 100 PROS at a 20 gwei cap is `BLOCKED` with or without a floor.

## Output

The text report ends with the status, the estimated water level and one `ALERT:` line per finding. With `--json` the report adds these keys.

| Key | Meaning |
|---|---|
| `status` | `OK`, `WARN`, `BLOCKED` or `UNKNOWN` |
| `alerts` | The finding lines |
| `watch.exit_code` | The exit code the command returns |
| `watch.water_level_wei` | The estimate, or `null` when the vault was not read |
| `watch.water_level_is_estimate` | Always `true` |
| `watch.gas_units` | The gas units behind the estimate |

## MCP

The MCP `watch` tool returns the same status. A vault that cannot be read returns an error result that still holds the report. See [MCP](mcp.md).
