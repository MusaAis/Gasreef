# Gasreef

Know who pays before you send a Pharos sponsored transaction, and prove who paid after.

Gasreef is a Python toolkit and command line tool for native sponsored transactions (type `0x53`) on Pharos Atlantic Testnet. It predicts whether a sponsor will pay, explains what actually happened, and sends one transaction with a prediction check.

- Network: Pharos Atlantic Testnet, chain ID 688689, native token PROS
- Explorer: https://atlantic.pharosscan.xyz

## Install

```
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
python -m pytest -q
```

Create a `.env` file (see `.env.example`). It is never committed. Private keys stay in `.env` and are never printed.

## Verify our evidence in 2 minutes

`gasreef check-proof` re-checks a recorded run from chain data. It needs no keys and sends nothing.

```
gasreef check-proof proof/run-20261211T174630Z.json
```

For each of the six transactions it fetches the transaction and receipt, rebuilds the hash from the signed fields, recovers the signer, compares the request with the record, re-classifies the outcome from the approval log, and checks the budget arithmetic of the `QuotaReserved` log. With an RPC that serves past blocks it also re-reads `remainingBudgetWei` at the recorded blocks and the sender balance change. Checks that need past blocks print `SKIP` when the RPC does not serve them. The exit code is 2 if any check prints `FAIL`.

## Pool monitor

`gasreef watch` reads the ChallengeSponsor's vault and the budgets of the accounts in `.env` (plus any `--account ADDRESS`):

```
gasreef watch                       vault level, budgets, calls left, burn rate, time to depletion
gasreef watch --json                the same as JSON
gasreef watch --min-calls 20        exit 1 and print ALERT lines when an account has fewer calls left
```

Burn comes from two readings of the sponsor's own `vaultStatus` (now and `--window` blocks ago, default 5000) and from the `QuotaReserved` logs in that window, read in 1,000-block spans. Alerts cover a paused sponsor, a non-zero exit amount in `vaultStatus`, a vault below `--min-vault` PROS (default 10) and accounts below `--min-calls` (default 10). The exit code is 1 when any alert prints. Accounts with no budget are shown as such and alert only with `--alert-empty`.

## Gas limit advice

The sponsor reserves `gas limit x maxFeePerGas` of quota whether or not the gas is used. `gasreef gas` lists the gas used by sponsored transactions measured on Atlantic and re-reads each receipt from the chain:

| Sponsor | Highest gas used | Recommended limit (1.2x) | Receipts |
|---|---|---|---|
| ChallengeSponsor | 34,266 | 41,120 | `0x58702c67...ac06d`, `0x15143c4b...319ff` |
| TargetedSponsor | 36,575 | 43,890 | `0x3cebffcb...92855` |
| FaucetSponsor (self-send) | 58,730 | 70,476 | `0xc6468be6...8ffff` and three more in `gasreef gas` |

`preflight` and `send` accept `--auto-gas`. It sets the limit to 1.2x the larger of the node's `eth_estimateGas` and the highest gas measured for that sponsor, and never above the ChallengeSponsor's own cap. The measured value is the floor because the node estimate can be lower than the gas a sponsored call uses.

## Commands

```
gasreef doctor                          RPC check, wallet existence, balance, faucet allowance
gasreef budget                          ChallengeSponsor policy and the A/B/C budgets
gasreef preflight --key A --sponsor challenge --app-run 1
gasreef probe --key A --sponsor core    ask willPay about many variants (gas cap, value, target, selector, identity claims)
gasreef verify                          dry run of the boundary scenarios (predictions only)
gasreef verify --broadcast              send them, check the invariants, write proof/ and SUBMISSION_PROOF.md
gasreef watch                          pool monitor: vault, budgets, burn rate, time to depletion
gasreef gas                             measured gas per sponsor and the recommended limit; re-reads the receipts
gasreef check-proof proof/run-*.json    re-verify a recorded run from chain data (no keys, sends nothing)
gasreef explain 0xTRANSACTION_HASH --sponsor warmup
gasreef send --key C --sponsor warmup   dry run; add --yes to broadcast ONE transaction
```

`--rpc env` uses `GASREEF_RPC_URL` from `.env` instead of the public RPC. The client rate-limits itself and retries on rate-limit errors.

## Sponsors

| Sponsor | Policy |
|---|---|
| FaucetSponsor | Any activated sender, a small daily allowance per address |
| ChallengeSponsor | One call to the reference app's `run(uint256)`, zero value, gas limit at most `maxGasLimitPerTx`, a separate budget per sender; `checkPayment` previews the decision |
| TargetedSponsor | Any sender that calls an allowlisted contract; no per-sender quota |

`preflight` reads the sponsor's own preview (`checkPayment` for the ChallengeSponsor, `willPay` otherwise), the sender's account state, the registry gas-price cap, a simulation of the call, and `eth_estimateGas`, then reports the outcome class and why. It warns when the gas limit is far above the estimate, because the reservation is `gas limit x maxFeePerGas`.

## Verification scenarios

The recorded run, with every transaction hash, is in [SUBMISSION_PROOF.md](SUBMISSION_PROOF.md).

`gasreef verify` predicts each scenario with `checkPayment`, optionally sends it, classifies the receipt, and checks an invariant against the sponsor's own `remainingBudgetWei` readings taken before and after:

| Scenario | Invariant |
|---|---|
| Account C claims Account A in `payerData` | declined; every budget unchanged; no approval log |
| Account A attaches value | declined; every budget unchanged |
| Account A exceeds the gas cap | declined; every budget unchanged |
| Account A calls another selector | declined; every budget unchanged |
| Account A sends `run(0)` | approved, target reverts; budget falls by exactly the reservation; sender balance unchanged; sponsor pays gas |
| Account B control | succeeds; budget falls by the reservation; sender balance unchanged |

## Outcome classes

| Class | Meaning |
|---|---|
| `SPONSORED_OK` | The sponsor paid; the call succeeded |
| `REJECTED_BY_SPONSOR` | Prediction only: the sponsor's `willPay` says no |
| `REJECTED_PRE_INCLUSION` | The node refused the transaction before it entered a block |
| `REJECTED_INCLUDED` | Included on-chain with the sender as payer |
| `APP_REVERT_QUOTA_BURNED` | The sponsor paid, the call reverted, the quota charge was still consumed |
| `NOT_SPONSORED` | An ordinary transaction |

Preflight and explain use the same decision module (`gasreef/decide.py`). `tests/test_core.py` checks that the outcome predicted from pre-send facts agrees with what the chain recorded for real sponsored transactions.

## What the tests establish

The fixtures in `tests/fixtures/` are real Atlantic Testnet transactions.

- The `willPay` encoder reproduces on-chain calldata byte for byte.
- The type `0x53` encoder and signer reproduce the on-chain transaction hash and recover the on-chain sender.
- The `Sponsored` event decodes, and quota is charged on `gas limit x maxFeePerGas`, not on gas used.

## Verified on Atlantic Testnet

| Case | Evidence |
|---|---|
| Sponsored send from a wallet with 0.019979 PROS through the FaucetSponsor | tx `0xc6468be6db73b359786de9a11a3c879127bb4c69739dd06dc5e7d65098d8ffff`: status 1, `receipt.payer` = the sponsor, sender balance unchanged, allowance 0.01 -> 0.0099 PROS |
| Sponsored send through the TargetedSponsor (reference app `run(1)`) from Account B | tx `0x3cebffcb1df0f09f2f558236f5a5b92282c7347d072c98e69098778cd2b92855`: status 1, gas used 36575, payer = the sponsor, sender balance unchanged; prediction matched |
| Sponsored send from an account that does not exist yet | Refused by the node before inclusion: `errcode 80004 INVALID_ACCOUNT_ADDRESS`; allowance unchanged |
| Sponsored send through the ChallengeSponsor from Account A with `--auto-gas` (gas limit 41,120) | tx `0x8c585438ae6dbbff8f1d28b96d97752446ef3560721cb5dfa1293de25220047e`: status 1, gas used 34,266, payer = the sponsor, sender balance unchanged, budget 0.019850000 -> 0.019808880 PROS (exactly the 0.00004112 reservation); prediction matched |

## Project layout

```
gasreef/abi.py        willPay(PaymentContext) encoding
gasreef/tx.py         type 0x53 build, sign, verify
gasreef/events.py     Sponsored event decoding
gasreef/decide.py     predict() and classify()
gasreef/preflight.py  read-only fact gathering
gasreef/challenge.py  ChallengeSponsor budgets, policy and checkPayment
gasreef/verify.py     boundary scenarios and invariants
gasreef/checkproof.py re-verification of a recorded run
gasreef/gas.py        measured gas used and gas-limit advice
gasreef/watch.py      pool monitor
gasreef/proof.py      SUBMISSION_PROOF.md renderer
gasreef/runner.py     send, wait, snapshot
gasreef/explain.py    transaction explanation
gasreef/rpc.py        rate-limited JSON-RPC client
gasreef/cli.py        command line
```

## Documentation

See [docs/](docs/README.md): outcomes and evidence, fee attribution, how preflight decides, limits.

## License

Apache-2.0. See [LICENSE](LICENSE).
