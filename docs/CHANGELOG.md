# Changelog

## [0.4.3] - 2026-12-17

### Fixed
- The Python client resends the original request after a rate-limit reply.
- A reply with no result is an error, and a receipt with no type reads as `UNKNOWN`.
- `check-proof --replay` selects the run that the record covers.
- The Node `explain` and `preflight` commands print the same detail as the Python commands.
- Usage errors in the Node command line exit with code 2.

### Changed
- `audit` text output no longer prints the reserved-to-owed ratio.
- `scan` also finds short key names, recovery phrases and URLs with a password.
- `gasreef --version` works in Python.

## [0.4.2] - 2026-12-17

### Changed
- The Python and Node packages share one version number.
- The Node package names its repository, and its README shows the `npx` command.

## [0.4.1] - 2026-12-17

### Added
- `scripts/record_sizing.py` sends one call with a fixed and an automatic gas limit, and checks the record offline.
- A recorded comparison of 10 transactions in `proof/`.

## [0.4.0] - 2026-12-16

### Added
- A Node package in `npm/` with the read-only commands, an API and an MCP server.
- `watch` reads the FaucetSponsor and the TargetedSponsor, and can pin every read to one block.
- `scripts/record_watch.py` records a monitor run for replay.

### Changed
- The README states the sample size of the reservation and repeatability results.

## [0.3.5] - 2026-12-15

### Added
- `make survey` audits three sponsors over a long block range with no key and sends nothing. It reports transactions, senders and the vault arithmetic.
- `make scale` repeats the six boundary scenarios and re-reads each round from the chain. `make scale-summary` adds the saved rounds up offline.

### Fixed
- Range audits find the approval logs of every sponsor kind, not only `QuotaReserved`.
- The web page tries a failed live read up to two more times and names the cause of a failure.
- The Check tab keeps the status label on one line, the Pool tab shows nine decimals, and the page glow is a plain gradient.

### Changed
- The README is restructured. It and the proof pages record the survey and the repeated runs of 2026-12-15.

## [0.3.4] - 2026-12-14

### Fixed
- An unreadable `checkPayment` is `UNKNOWN`. `willPay` no longer stands in for it.
- A paused sponsor is `REJECTED_BY_SPONSOR` in the command line and on the web page.
- A fee cap below the latest base fee is `UNKNOWN` and blocks the send.

### Changed
- The web page runs all eleven checks, tested with the same fixtures as the command line.
- `preflight` and `send` print the checklist once, without the older facts block.
- The README and the proof pages record the run of 2026-12-14 and the package install.

## [0.3.3] - 2026-12-14

### Fixed
- The sponsored gas estimate carries a gas ceiling. On Atlantic Testnet the node reverted the estimate for run(1) without one, and the plain fallback returned 29,022 where the sponsored estimate is 44,564.
- A revert in the sponsored estimate is no longer replaced by the plain estimate.
- A failed log read in a range audit reports the node's reason in `problems`.

## [0.3.2] - 2026-12-14

### Fixed
- The package page shows the README images and links, because the publish workflow makes them absolute.

## [0.3.1] - 2026-12-14

### Fixed
- The web test count is the same on Node 20 and Node 22, and CI runs the web tests once.
- The package homepage points to the web page at gasreef.vercel.app.

### Changed
- The README opens with the recorded findings.
- Test files and code comments use names that describe what they cover.
- A test fails if build-process labels appear in tracked files.

## [0.3.0] - 2026-12-14

### Fixed
- A failed or unclear simulation or read is `UNKNOWN` and blocks the send.
- `preflight` judges the sponsor vault and reads the nonce with unmined transactions.
- `watch` reports `BLOCKED` below the estimated water level, when paused or when an exit is requested.

### Added
- An eleven-step preflight checklist with a headline, and exit codes 0, 2, 3 and 4.
- `--payer-data`, and a gas limit found by simulation.
- `explain` labels each conclusion `VERIFIED`, `INFERRED` or `UNOBSERVABLE`.
- Offline replay for `check-proof`.
- A CI example, an agent skill, lint and type checks, and a redesigned web page.

## [0.2.0] - 2026-12-13

### Added
- `preflight --from ADDRESS`: preflight for a public address, with no key.
- `gasreef size` and `size()`: a gas limit and fee cap that the sponsor approves.
- `guarded_send()`: send only after a `SPONSORED_OK` prediction, at most once.
- `gasreef-mcp`: read-only MCP tools `preflight`, `explain`, `size`, `budget` and `watch`.
- `gasreef audit`: vault against receipts, with record and replay.
- A static web page for payer lookup, address checks, pool health and proof runs.

## [0.1.1] - 2026-12-13

### Fixed
- A declined transaction is no longer classified from `receipt.payer`. Without an approval log from the sponsor, the class is `REJECTED_INCLUDED` only when the sender's balance fell by the fee. Otherwise it is `UNKNOWN`.
- Approval logs emitted by other contracts are ignored.
- A gas limit below the highest gas measured for a sponsor now predicts `APP_REVERT_QUOTA_BURNED`, and `send` refuses it unless `--force` is given.
- A lost reply to a broadcast is no longer treated as a refusal. `send` waits for the receipt and exits 3 with the hash when none arrives.
- `watch` alerts on unreadable values, failed log windows and empty budgets.
- `scan` finds `GASREEF_KEY_` assignments, and CI runs it.

### Changed
- `explain` returns `UNKNOWN` when past balances cannot be read.
- `make watch` marks account C as expected to be empty with `--allow-empty C`.
- `check-proof` requires the full scenario list in a record.
- The revert scenario check `payer_paid_gas` is named `gas_was_consumed`.
- The package root exports a stable set of imports.

### Added
- `--sponsor` accepts a `0x` address on every command that takes it, including `watch` and `budget`.
- A README credits line and an independent-implementation statement.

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
