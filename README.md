<p align="center">
  <img src="docs/assets/logo.png" alt="Gasreef" width="420">
</p>

# Gasreef

**On Pharos Atlantic, a declined sponsored transaction still lands in a block and charges the sender. Gasreef tells you who pays before you send, and proves it afterwards.**

Guard and audit Pharos sponsored transactions: before the send, after it, and against the vault.

[![ci](https://github.com/MusaAis/Gasreef/actions/workflows/ci.yml/badge.svg)](https://github.com/MusaAis/Gasreef/actions/workflows/ci.yml)
[![license](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
[![network](https://img.shields.io/badge/network-Pharos%20Atlantic%20Testnet-18e0f0)](https://atlantic.pharosscan.xyz)
[![tests](https://img.shields.io/badge/tests-583%20passing-brightgreen)](docs/build.md)
[![python](https://img.shields.io/badge/python-3.10%2B-blue)](pyproject.toml)
[![release](https://img.shields.io/github/v/tag/MusaAis/Gasreef?label=release)](https://github.com/MusaAis/Gasreef/tags)

Gasreef is a Python library and command line tool for Pharos native sponsored transactions (type `0x53`). It predicts who pays before a send, explains what the chain recorded, and re-verifies recorded runs from chain data.

**Web page:** [gasreef.vercel.app](https://gasreef.vercel.app/) shows who paid for a transaction, with no install and no key.

**Demo:** `make demo` replays six boundary scenarios against an in-memory model of the sponsor. It is a model, not the live chain.

## Why it matters

| Finding | Evidence |
|---|---|
| 4 of 4 declined requests were included in blocks with status `0x0`, and the sender paid gas | Atlantic Testnet, 6 transactions, 2026-12-14, version 0.3.2 |
| The receipt `payer` field named the sponsor on all 4 declines, so it cannot show who paid | Same run |
| Two approved calls each reserved 0.000150 PROS, for one successful call and one reverted call | Same run, 2 approved calls |
| 80 of 80 declined requests were included in blocks, and the senders paid gas | Atlantic Testnet, 20 runs, 120 transactions, 2026-12-15, commit `d5a12f8` |

- A sponsor pays only for requests that match its rules. A declined request still lands in a block.
- An approved call that reverts still spends the sponsor's reserved quota.
- Gasreef answers "who pays" before sending and proves the answer afterwards.

Transaction hashes in [Findings](docs/findings.md). Method in [Fee attribution](docs/fee-attribution.md).

## How it works

<p align="center"><img src="docs/assets/how-it-works.svg" alt="Gasreef flow from request to preflight, send, explain and verify" width="420"></p>

- **Preflight** reads the sponsor's preview, account state and a call simulation, then predicts an outcome class.
- **Guarded send** signs only after a sponsored success is predicted. **Size** finds a gas limit the sponsor approves.
- **Explain** classifies a receipt from the approval log, balances and sponsor budgets.
- **Verify** and **check-proof** send boundary scenarios and re-read recorded runs.
- **Audit** compares the sponsor vault with the receipts, block by block.
- **Watch** tracks the vault level. The **MCP server** gives AI agents read-only tools, with no key.

More in [How it works](docs/how-it-works.md).

## Technology

| Technology | Use in Gasreef |
|---|---|
| Sponsored transactions (type `0x53`) | Built, signed and verified locally; hash and signer are recomputed |
| ChallengeSponsor `checkPayment` | Names the reason a request is declined before it is sent |
| ChallengeSponsor `remainingBudgetWei` | Gives per-account budgets at any block, the basis of the invariants |
| `QuotaReserved` and `Sponsored` logs | Mark an approval and its charge; a decline has none |
| Registry and `vaultStatus` | Supply the gas-price cap and the vault level that `watch` tracks |
| JSON-RPC | Reads state at any block, scans logs and estimates gas |

| Fact | Value |
|---|---|
| Version | 0.4.1 |
| Tests | 583 |
| Web tests | 98 |
| Python | >=3.10 |
| rlp | >=4.0 |
| eth-keys | >=0.5 |
| pycryptodome | >=3.20 |

Network: Pharos Atlantic Testnet, chain ID 688689. More in [Architecture](docs/architecture.md) and [Build](docs/build.md).

## Quick start

No account and no key. Python 3.10 or newer.

| Do | See |
|---|---|
| `pip install gasreef` | The `gasreef` command |
| `gasreef explain 0x2cdae2c635ab1704ecf8f6611794de078636cd7a661e905beeb73867df080fbb` | A decline that the sender paid for |
| `make install` | A `.venv` folder with the package |
| `make try` | A keyless preflight with eleven checks, nothing sent |
| `make test` | All tests pass |
| `make check-proof` | A summary line with 0 FAIL, read from the public RPC |

More in [Preflight checks](docs/preflight-checks.md), [SDK](docs/sdk.md), [MCP server](docs/mcp.md) and [Deployment](docs/deployment.md).

**Node:** run `cd npm && npm ci && node bin/gasreef.mjs --help` from a checkout. The Node commands are read-only and need no key.

## Verified results

| Date (UTC) | Result | Environment | Sample | Version |
|---|---|---|---|---|
| 2026-12-11 | Every prediction matched, every invariant held | Atlantic Testnet, ChallengeSponsor | 6 transactions | commit `5b40528` |
| 2026-12-14 | Every prediction matched, every invariant held | Atlantic Testnet, ChallengeSponsor | 6 transactions | 0.3.2 |
| 2026-12-12 | Re-verification of that run: 0 failures | Public RPC | 84 checks | commit `db125f9` |
| 2026-12-12 | Automatic gas limit sponsored, status 1 | Atlantic Testnet | 1 transaction | commit `2c86ae8` |
| 2026-12-12 | Measured gas receipts re-read: all match | Public RPC | 7 receipts | commit `2c86ae8` |
| 2026-12-13 | Vault audit of the recorded run: 6 of 6 blocks matched | Public RPC | 6 transactions | 0.2.0 |
| 2026-12-15 | Vault audit of a 50,000-block range: 13 of 13 blocks matched, no unexplained vault change | Public RPC | 13 blocks | 0.3.4 |
| 2026-12-15 | Six boundary scenarios, 20 rounds, 3 accounts: predictions matched in 120 of 120 transactions | Atlantic Testnet, ChallengeSponsor | 120 transactions | commit `d5a12f8` |
| 2026-12-15 | Vault audit over 200,000 blocks: ChallengeSponsor 95 of 95 blocks matched | Public RPC | 95 blocks, 91 transactions | commit `d5a12f8` |
| 2026-12-17 | Same call: the automatic gas limit reserved 2.80 times less quota than 150,000, at the same receipt fee | Atlantic Testnet, ChallengeSponsor, one app, one sender | 10 transactions, 5 pairs | commit `92bf6fe` |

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

- More gas samples across reference-app calls.
- The concurrent-request scenario from the challenge starter kit.
- `--json` output for `verify`.
- Network profiles for other Pharos networks, including mainnet.

Details in [Roadmap](docs/roadmap.md).

## Prior code, license and model

- Independent implementation: Gasreef is written in Python from scratch. It does not copy source code from the challenge starter kit. It uses the sponsor contracts' public interfaces and the published challenge rules.
- Credits: the challenge publishes the sponsor and registry addresses. The `checkPayment` decision names come from the ChallengeSponsor contract source. One approval-log topic comes from the starter kit's topic list.
- License: Apache-2.0, see [LICENSE](LICENSE).
- Model: Gasreef is open-source tooling for apps and sponsors that run Pharos sponsored transactions.

Full index in [Documentation](docs/README.md).
