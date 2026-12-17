# State

Version: 0.4.2
Released: 2026-12-17
Tag: v0.4.2
Network: Pharos Atlantic Testnet (chain ID 688689)

## Shipped

- Commands: `doctor`, `budget`, `preflight`, `probe`, `explain`, `send`, `verify`, `check-proof`, `gas`, `watch`, `scan`, `size`, `audit`.
- `watch` reads the FaucetSponsor, the TargetedSponsor and the ChallengeSponsor.
- The Node package in `npm/` runs the read-only commands. `send`, `verify` and `scan` run in the Python package.
- Library: `guarded_send` and `size`. Server: `gasreef-mcp`. Web page: `web/`.
- Sponsors: FaucetSponsor, TargetedSponsor and ChallengeSponsor, plus any `0x` sponsor address with ChallengeSponsor-style views.
- Scripts: `survey.py` (read-only audit of every sponsor over a long range), `scale.sh` (repeated boundary runs) and `run_summary.py` (offline totals).
- Evidence: the recorded runs, the survey, measured gas receipts and one automatic-gas transaction, and the reservation sizing run. See [Proofs](proofs.md).

## Next

Planned work is in the [roadmap](roadmap.md). Release history is in the [changelog](CHANGELOG.md).
