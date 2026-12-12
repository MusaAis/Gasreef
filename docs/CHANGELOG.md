# Changelog

## [0.1.0] - 2026-12-12

### Added
- Type `0x53` transaction encoding, signing and verification.
- `preflight`, `explain` and `send` with one shared decision module.
- ChallengeSponsor support: `budget`, `checkPayment` preview, `QuotaReserved` decoding and registry gas-price cap check.
- `verify`: six boundary scenarios with invariants and a generated proof ledger.
- `check-proof`: re-verification of a recorded run from chain data.
- `gas` and `--auto-gas`: gas-limit advice from measured receipts.
- `watch`: pool monitor with burn rate, depletion estimate and alerts.
- `probe`, `doctor` and `scan`.
- Offline demo against an in-memory model of the sponsor.
- Documentation set and a docs check.
