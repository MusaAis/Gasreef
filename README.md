# Gasreef

Know who pays before you send a Pharos sponsored transaction, and prove who paid after.

Gasreef is a Python toolkit and command line tool for native sponsored transactions (type `0x53`) on Pharos Atlantic Testnet. It predicts whether a sponsor will pay, explains what actually happened, and sends one transaction with a prediction check.

- Network: Pharos Atlantic Testnet, chain ID 688689, gas token PHRS
- Explorer: https://atlantic.pharosscan.xyz

## Install

```
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
python -m pytest -q
```

Create a `.env` file (see `.env.example`). It is never committed. Private keys stay in `.env` and are never printed.

## Commands

```
gasreef doctor                          RPC check, wallet existence, balance, faucet allowance
gasreef preflight --key A --sponsor core --app-run 1
gasreef explain 0xTRANSACTION_HASH --sponsor warmup
gasreef send --key C --sponsor warmup   dry run; add --yes to broadcast ONE transaction
```

`--rpc env` uses `GASREEF_RPC_URL` from `.env` instead of the public RPC. The client rate-limits itself and retries on rate-limit errors.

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
| Sponsored send from a wallet with 0.019979 PHRS through the FaucetSponsor | tx `0xc6468be6db73b359786de9a11a3c879127bb4c69739dd06dc5e7d65098d8ffff`: status 1, `receipt.payer` = the sponsor, sender balance unchanged, allowance 0.01 -> 0.0099 PHRS |
| Sponsored send from an account that does not exist yet | Refused by the node before inclusion: `errcode 80004 INVALID_ACCOUNT_ADDRESS`; allowance unchanged |

## Project layout

```
gasreef/abi.py        willPay(PaymentContext) encoding
gasreef/tx.py         type 0x53 build, sign, verify
gasreef/events.py     Sponsored event decoding
gasreef/decide.py     predict() and classify()
gasreef/preflight.py  read-only fact gathering
gasreef/explain.py    transaction explanation
gasreef/rpc.py        rate-limited JSON-RPC client
gasreef/cli.py        command line
```

## License

Apache-2.0. See [LICENSE](LICENSE).
