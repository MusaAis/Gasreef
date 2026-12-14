<p align="center">
  <img src="docs/assets/logo.png" alt="Gasreef" width="420">
</p>

# Gasreef

**On Pharos Atlantic, a declined sponsored transaction still lands in a block and charges the sender. Gasreef tells you who pays before you send, and proves it afterwards.**

Guard and audit Pharos sponsored transactions: before the send, after it, and against the vault.

[![ci](https://github.com/MusaAis/Gasreef/actions/workflows/ci.yml/badge.svg)](https://github.com/MusaAis/Gasreef/actions/workflows/ci.yml)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
[![network](https://img.shields.io/badge/network-Pharos%20Atlantic%20Testnet-18e0f0)](https://atlantic.pharosscan.xyz)
[![tests](https://img.shields.io/badge/tests-507%20passing-brightgreen)](docs/build.md)
[![python](https://img.shields.io/badge/python-3.10%2B-blue)](pyproject.toml)
[![release](https://img.shields.io/github/v/tag/MusaAis/Gasreef?label=release)](https://github.com/MusaAis/Gasreef/tags)

## What the chain recorded

| Finding | Evidence |
|---|---|
| 4 of 4 declined requests were included in blocks, with status `0x0`, and the sender paid gas each time | Atlantic Testnet, 6 transactions, 2026-12-14, version 0.3.2 |
| The receipt `payer` field named the sponsor on all 4 declines, so it does not show who paid | Same run |
| Both approved calls reserved 4.38 times the receipt fee, and the reverted call reserved the same as the successful one | Same run |
| The vault audit matched 6 of 6 blocks of the 2026-12-11 run | Public RPC, version 0.2.0 |

Details and transaction hashes are in [Findings](docs/findings.md).

Gasreef is a Python library and command line tool for Pharos native sponsored transactions (type `0x53`). It predicts the outcome of a request, explains what the chain recorded, and re-verifies recorded runs from chain data.

**Web page:** [gasreef.vercel.app](https://gasreef.vercel.app/) shows who paid for a transaction. It needs no install and no key.

**Demo:** `make demo` replays six boundary scenarios against an in-memory model of the sponsor. It needs no network and no wallet, and it is a model, not the live chain. The live record is in [Proofs](docs/proofs.md).

## Try it in 60 seconds

No key and no clone. It needs Python 3.10 or newer.

| Do | See |
|---|---|
| `pip install gasreef` | The `gasreef` command |
| `gasreef preflight --from 0xa948284A74a00613aa3cF1F33FEE3b359047f61C --sponsor challenge --app-run 1` | Who pays, and eleven checks. Nothing is sent |
| `gasreef explain 0x2cdae2c635ab1704ecf8f6611794de078636cd7a661e905beeb73867df080fbb` | A recorded decline that the sender paid for |

More in [Preflight checks](docs/preflight-checks.md).

## Why it matters

- A sponsor pays only for requests that match its rules. A declined request still lands in a block, and the sender pays its own gas.
- An approved call that reverts still spends the sponsor's reserved quota.
- The receipt's `payer` field names the sponsor even for declined requests, so it cannot say who paid.
- Gasreef answers "who pays" before sending and proves the answer afterwards.

More in [Fee attribution](docs/fee-attribution.md).

## How it works

<p align="center"><img src="docs/assets/how-it-works.svg" alt="Gasreef flow from request to preflight, send, explain and verify" width="420"></p>

- **Preflight** reads the sponsor's own preview, account state and a call simulation, then predicts an outcome class.
- **Explain** classifies the receipt from the approval log, balances and sponsor budgets.
- **Verify** sends boundary scenarios and checks that budgets obey their invariants.
- **Check-proof** re-reads a recorded run from chain data.
- **Size** finds a gas limit and fee cap that the sponsor approves.
- **Guarded send** signs only after a sponsored success is predicted.
- **Audit** compares the sponsor vault with the receipts, block by block.
- **MCP server** gives AI agents read-only tools, with no key.

More in [How it works](docs/how-it-works.md).

## How each technology is used

| Technology | Use in Gasreef |
|---|---|
| Native sponsored transactions (type `0x53`) | Built, signed and verified locally; the hash and signer are recomputed from the fields |
| ChallengeSponsor `checkPayment` | Names the reason a request is declined before it is sent |
| ChallengeSponsor `remainingBudgetWei` | Gives per-account budget readings at any block, the basis of the invariants |
| `QuotaReserved` and `Sponsored` logs | Mark an approval and its charge; a decline has none |
| Registry and `vaultStatus` | Supply the gas-price cap and the vault level that `watch` tracks |
| JSON-RPC (`eth_call`, `eth_getLogs`, `eth_getProof`, `eth_estimateGas`) | Read state at any block, scan logs, check account existence and estimate gas |

More in [Architecture](docs/architecture.md).

## Project facts

| Fact | Value |
|---|---|
| Version | 0.3.4 |
| Tests | 507 |
| Web tests | 93 |
| Python | >=3.10 |
| rlp | >=4.0 |
| eth-keys | >=0.5 |
| pycryptodome | >=3.20 |

Network: Pharos Atlantic Testnet, chain ID 688689. More in [Build](docs/build.md).

## Quick start

| Do | See |
|---|---|
| `make install` | A `.venv` folder with the package |
| `make try` | A keyless preflight and an explained transaction, read live |
| `make test` | All tests pass |
| `make demo` | Six scenarios, each ending in "checks all passed" (model run) |
| `make check-proof` | A summary line with 0 FAIL, read from the public RPC |
| `make gas` | One PASS line per measured receipt |
| `make watch` | Vault level, burn rate and alerts |

The steps above need no account. Accounts for `make verify` are described in [Deployment](docs/deployment.md).

For any address, see [SDK](docs/sdk.md). For agents, see [MCP server](docs/mcp.md).

## Verified results

| Date (UTC) | Result | Environment | Sample | Version |
|---|---|---|---|---|
| 2026-12-11 | Every prediction matched, every invariant held | Atlantic Testnet, ChallengeSponsor | 6 transactions | commit `5b40528` |
| 2026-12-14 | Every prediction matched, every invariant held | Atlantic Testnet, ChallengeSponsor | 6 transactions | 0.3.2 |
| 2026-12-12 | Re-verification of that run: 0 failures | Public RPC | 84 checks | commit `db125f9` |
| 2026-12-12 | Automatic gas limit sponsored, status 1 | Atlantic Testnet | 1 transaction | commit `2c86ae8` |
| 2026-12-12 | Measured gas receipts re-read: all match | Public RPC | 7 receipts | commit `2c86ae8` |
| 2026-12-13 | Vault audit of the recorded run: 6 of 6 blocks matched | Public RPC | 6 transactions | 0.2.0 |

Transaction hashes and the ledger are in [Proofs](docs/proofs.md).

## Security model

- Commands run as a dry run by default. Sending needs `--yes` or `--broadcast`.
- `send` refuses unless preflight predicts a sponsored success, unless you pass `--force`. `guarded_send` has no override.
- A failed read or simulation is `UNKNOWN` and blocks the send.
- `verify` stops at the first failed check, and `watch` alerts on any value it cannot read.
- Keys are read from environment configuration and never printed or written to evidence files.
- `make scan` checks tracked files for configured keys.
- The sponsor contract enforces sponsorship rules. Gasreef reports them.

Threat model, trust and scope in [Security](docs/security.md).

## Roadmap

- Pool monitor for the FaucetSponsor and the TargetedSponsor.
- More gas samples across reference-app calls.
- A recorded vault audit over a range of blocks.
- The concurrent-request scenario from the challenge starter kit.
- `--json` output for `verify` and `check-proof`.
- Network profiles for other Pharos networks, including mainnet.

Details in [Roadmap](docs/roadmap.md).

## Disclosure, license and model

- Independent implementation: Gasreef is written in Python from scratch. It does not copy source code from the challenge starter kit. It uses the sponsor contracts' public interfaces and the published challenge rules.
- Credits: the challenge publishes the sponsor and registry addresses. The `checkPayment` decision names come from the ChallengeSponsor contract source. One approval-log topic comes from the starter kit's topic list.
- License: Apache-2.0, see [LICENSE](LICENSE).
- Model: Gasreef is open-source tooling for apps and sponsors that run Pharos sponsored transactions.

Full index in [Documentation](docs/README.md).
