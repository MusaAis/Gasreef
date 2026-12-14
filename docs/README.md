# Documentation

Gasreef is a Python library and command line tool for Pharos native sponsored transactions.

## Understand
- [How it works](how-it-works.md): preflight, explain, verify, check-proof, gas advice and the pool monitor.
- [Architecture](architecture.md): modules, data flow and trust boundaries.
- [API](api.md): commands, functions, events and error reasons.
- [Preflight checks](preflight-checks.md): the checklist, the vault rule and exit codes.
- [SDK](sdk.md): keyless preflight, `size` and `guarded_send`.
- [MCP server](mcp.md): the read-only tools for AI agents.
- [Web page](web.md): what each view reads.
- [Monitoring](monitoring.md): the `watch` statuses, the water level and exit codes.

## Evidence
- [Proofs](proofs.md): dated results, recorded run and gas receipts.
- [Outcomes](outcomes.md): the outcome classes and the transaction behind each.
- [Fee attribution](fee-attribution.md): how Gasreef decides who paid.
- [Vault audit](audit.md): vault against receipts, verdicts, record and replay.
- [Reproduce](reproduce.md): replay the proof with no network.
- [Findings](findings.md): declines, the payer field and reservation against fee.

## Operate
- [Deployment](deployment.md): configuration, make targets and what each broadcast spends.
- [Build](build.md): tests, docs check, CI and release steps.
- [CI gate and agent skill](ci.md): fail a pull request unless the sponsor pays.
- [Security](security.md): threat model, trust, scope and limits.

## Project
- [Roadmap](roadmap.md): planned work.
- [State](STATE.md) and [Changelog](CHANGELOG.md): the current release.
- Decisions: [single decision module](adr/0001-single-decision-module.md), [fee attribution source](adr/0002-fee-attribution-source.md), [measured gas floor](adr/0003-measured-gas-floor.md), [receipt-first re-verification](adr/0004-receipt-first-reverification.md).
