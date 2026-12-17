# API

## Commands

The global option `--rpc public|env` selects the public RPC or `GASREEF_RPC_URL`. An RPC error exits 4 for `preflight`, `send` and `size`, and 1 for other commands.

| Command | Options | Purpose | Exit codes |
|---|---|---|---|
| `doctor` | none | Chain ID, block, wallets, activation, faucet allowance | 0 |
| `budget` | none | ChallengeSponsor policy, vault and account budgets | 0 |
| `preflight` | `--key --from --sponsor --to --data --value --app-run --gas --max-fee --auto-gas --gas-margin --payer-data --gas-units --json` | Predict the outcome and print the checklist | 0 success predicted, 2 failure predicted, 4 not determined |
| `size` | `--from --sponsor --to --data --value --app-run --gas --max-fee --gas-margin --payer-data --gas-units --json` | Size the gas limit and fee cap; sends nothing | 0, 2 no size, 4 not determined |
| `audit` | `--from-block --to-block --tx --blocks --sponsor --record --replay --json` | Reconcile the vault with the receipts | 0 all matched, 1 other result, 2 usage or replay miss |
| `probe` | `--key --sponsor` | Ask `willPay` about request variants | 0, 1 key missing |
| `explain HASH` | `--sponsor --json` | Explain who paid and what quota was charged | 0, 1 not found |
| `send` | preflight options, `--yes --force` | Preflight, then send one transaction | 0 success observed, 2 not a sponsored success, 3 no receipt yet, 4 not determined |
| `verify` | `--broadcast --only --gas --max-fee --force --out --proof-md` | Run the boundary scenarios | 0 passed, 1 nothing run, 2 a check failed |
| `check-proof` | `FILES --replay --no-history --json` | Re-verify a recorded run | 0, 1 no file, 2 a check failed |
| `gas` | `--margin --no-verify` | Measured gas and recommended limit | 0, 2 a receipt differs |
| `watch` | `--sponsor --window --gas --max-fee --account --min-calls --min-vault --gas-units --allow-empty --interval --block --replay --json` | Vault status, budgets and burn rate | 0 OK, 2 WARN, 3 BLOCKED, 4 could not read |
| `scan` | none | Secret scan of tracked files | 0, 2 hit |

`--key` and `--from` exclude each other. `size` defaults `--sponsor` to `challenge`.
`--sponsor` takes `warmup`, `core`, `challenge` or a `0x` address. `budget` and `watch` also take it.
A custom address needs ChallengeSponsor-style views. `verify` covers the ChallengeSponsor only.

## Python functions

| Module | Function | Purpose | Called by |
|---|---|---|---|
| `abi` | `encode_will_pay(ctx)` | Calldata for `willPay` and `checkPayment` | `preflight`, `probe`, `challenge` |
| `tx` | `sign(tx, key)` | Build and sign a type `0x53` transaction | `send`, `verify` |
| `tx` | `rpc_hash(j)`, `rpc_sender(j)` | Recompute the hash and recover the signer from an RPC object | `check-proof` |
| `events` | `approval_events(receipt, sponsor)` | Decode the approval logs that the sponsor emitted | `explain`, `verify`, `check-proof` |
| `challenge` | `remaining_budget(rpc, sponsor, account, block)` | Read a sender's budget at a block | `budget`, `verify`, `check-proof`, `watch` |
| `challenge` | `policy_config(rpc, sponsor)` | Read target, selector, gas cap and vault | `budget`, `verify`, `watch` |
| `challenge` | `check_payment(rpc, sponsor, ctx)` | Read the sponsor's decision preview | `preflight` |
| `challenge` | `vault_status(rpc, sponsor, block)` | Read locked balance, gas-price cap and exit amount | `watch` |
| `decide` | `predict(facts)` | Predict the outcome class | `preflight`, `send`, `verify` |
| `decide` | `classify(obs, sponsor)` | Classify an observed result | `explain`, `send`, `check-proof` |
| `decide` | `matches(predicted, observed)` | Decide whether a prediction agrees | `send`, `verify`, `check-proof` |
| `preflight` | `preflight(rpc, ctx, sponsor)` | Gather facts and predict | `preflight`, `send`, `verify` |
| `preflight` | `estimate_gas(rpc, ctx, sponsor)` | Node gas estimate with the payer | `--auto-gas` |
| `explain` | `explain(rpc, hash, sponsor)` | Explain one transaction | `explain`, `send`, `verify` |
| `runner` | `snapshot(rpc, sponsor, accounts)` | Balances, nonces and budgets at one block | `verify` |
| `runner` | `submit(rpc, signed)` | Broadcast without mistaking a lost reply for a refusal | `send`, `verify` |
| `runner` | `send_sponsored(rpc, key, sponsor, call, gas, max_fee)` | Send one transaction and wait for the receipt | `verify` |
| `verify` | `default_scenarios(gas)`, `evaluate(...)` | Scenario list and invariants | `verify` |
| `proof` | `render(evidence)` | Render the proof ledger | `verify` |
| `checkproof` | `check_run(rpc, record, history)` | Re-verify a record | `check-proof` |
| `gas` | `advise(sponsor, estimate, margin, cap)` | Gas limit from measured gas | `--auto-gas` |
| `gas` | `verify_samples(rpc, samples)` | Re-read measured receipts | `gas` |
| `watch` | `collect(rpc, sponsor, accounts, window, gas)` | Vault, budgets, burn and runway | `watch` |
| `watch` | `alerts(report, min_calls, min_vault, alert_empty, allow_empty)` | Alert lines | `watch` |
| `scan` | `scan(root, secrets)` | Find keys in tracked files | `scan` |
| `sizer` | `size(rpc, sender, sponsor, call, margin, gas, max_fee)` | Gas limit and fee cap that the sponsor approves | `size` |
| `guard` | `guarded_send(rpc, key, sponsor, call, gas, max_fee, wait_seconds)` | Preflight, then send at most once | library |
| `mcp_server` | `serve(lines, out, rpc)`, `handle_line(line, rpc)` | MCP over stdio | `gasreef-mcp` |
| `audit` | `audit(rpc, sponsor, from_block, to_block, txs, blocks)` | Reconcile block by block | `audit` |
| `watch` | `evaluate(report, min_vault_wei, gas_units)` | Status and alerts for a report | `watch` |
| `explain` | `format_explanation(result)` | Text output with evidence labels | `explain` |
| `checkproof` | `check_with_transport`, `replay_rpc` | Check a run against a record | `scripts/reproduce.py` |
| `replay` | `Recorder`, `Replayer` | Record RPC answers and answer from them | `audit` |
| `rpc` | `Rpc(url)` | Rate-limited JSON-RPC client | every command |

## Package imports

The package root exports `Call`, `PaymentContext`, `Facts`, `Outcome`, `Verdict`, `classify`, `matches`, `predict`, `explain`, `build_context`, `preflight`, `Rpc`, `RpcError`, `size`, `Sizing`, `guarded_send` and `GuardedResult`.

## Events

| Event | Sponsor | Fields |
|---|---|---|
| `Sponsored(address,uint32,uint64,uint256,uint256)` | FaucetSponsor | indexed account and period; nonce, amount charged, remaining |
| `QuotaReserved(address,uint64,uint256,uint256)` | ChallengeSponsor | indexed sender and nonce; reserved wei, remaining wei |
| `TargetedSponsored` | TargetedSponsor | indexed account; topic constant `TARGETED_SPONSORED_TOPIC` in `gasreef/events.py` |

## Sponsor decisions

`checkPayment` returns a decision index, the reservation and the remaining budget. `DECISIONS` in `gasreef/challenge.py` lists the names.

| Decision | Meaning |
|---|---|
| `Approved` | The sponsor will pay and reserve |
| `Paused` | The sponsor is paused |
| `WrongChain` | The chain ID differs |
| `SenderMismatch` | The context sender differs from the caller |
| `NotSingleCall` | The request is not exactly one call |
| `WrongTarget` | The call target is not the allowed app |
| `NonZeroValue` | The call carries value |
| `WrongSelector` | The function selector is not allowed |
| `GasLimitTooHigh` | The gas limit is above the sponsor cap |
| `InsufficientBudget` | The sender's budget is below the reservation |

## Error reasons

| Reason | Source | Gasreef behavior |
|---|---|---|
| `errcode 80004 INVALID_ACCOUNT_ADDRESS` | Node | Classified as `REJECTED_PRE_INCLUSION` |
| `TX_SPONSOR_GASPRICE_TOO_HIGH` | Node, named in the challenge starter kit | Predicted as `REJECTED_PRE_INCLUSION` when the fee exceeds the registry cap |
| `-32011 cu limit exceeded` | RPC provider | Retried with backoff |
| HTTP 429, 502, 503, 504 | RPC provider | Retried with backoff |
| `execution reverted` in an `eth_call` error | Node | The simulated call is marked as reverting |

Outcome classes are in [Outcomes](outcomes.md). The flows are in [How it works](how-it-works.md).
