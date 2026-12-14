---
name: gasreef
description: Check who pays for a Pharos sponsored transaction before it is sent, and explain who paid after. Use for type 0x53 transactions on Pharos Atlantic Testnet.
---

# Gasreef

Use the Gasreef MCP tools. All of them are read-only and need no key.

| Tool | Use it to |
|---|---|
| `preflight` | Predict the outcome of one request before it is sent |
| `explain` | Find who paid for a transaction that has a hash |
| `size` | Find a gas limit and fee cap that the sponsor approves |
| `budget` | Read the sponsor policy and remaining budgets |
| `watch` | Check the vault, the budgets and the alerts |

## Before a send

1. Call `preflight` with `from` and the exact call that will be sent.
2. Read `outcome`. Continue only if it is `SPONSORED_OK`.
3. Read `headline` and `checks`, when the result has them.

Each check has an `id`, a `status`, a `detail` and a `fix`.

| Status | Meaning | Action |
|---|---|---|
| `PASS` | The check allows the call | Continue |
| `WARN` | A thin margin | Continue and tell the user |
| `FAIL` | The call is blocked | Stop and show `fix` |
| `UNKNOWN` | A read failed | Stop, name the read, try again later |

## Rules

- Never send without a fresh `SPONSORED_OK` for the same call.
- Never treat `UNKNOWN` as success or as an application revert.
- Never ask for a private key or a seed phrase.
- The water level of the vault is an estimate. Say so when you quote it.
- The sponsor contract enforces the rules. Gasreef only reports them.
- A prediction can differ from the result if chain state changes.
