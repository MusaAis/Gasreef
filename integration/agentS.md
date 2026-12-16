# Agent S integration

## Scope and assumptions

The recorder is standalone and does not change `Makefile`, `README.md`, the
changelog, or the package version. It uses the current Gasreef `--auto-gas`
defaults: 1 gwei max fee, 1.2 margin, the `challenge` sponsor, reference-app
`run(1)`, and wallet label B for the live run. A pair is two transactions from
the same public sender, one call per transaction. Pair order alternates
fixed/sized, then sized/fixed.

The run ceiling is reserved sponsor quota: at most ten requests, each bounded
by 150,000 gas at 1 gwei, or 0.0015 PROS total. The script refuses live sends
if the sized reservations exceed that ceiling or if the account's readable
ChallengeSponsor budget is below it. Receipt fees are calculated separately
from receipt gas used and effective gas price; quota reservation is not a fee
saving.

The provided `base.zip` was not present in the checkout. The patch is therefore
based on the current repository `HEAD`, not on the unavailable 0.4.0 archive.
The sponsor's approval of a smaller auto-sized request remains **UNVERIFIED**
until the owner runs the live command. No key was loaded and no transaction
was broadcast during implementation.

## Exact Makefile integration lines

These are proposed additions only; no shared Makefile was edited:

```make
FROM ?=
PAIRS ?= 5
FILE ?=
.PHONY: record-sizing run-sizing check-sizing

record-sizing:
	@test -n "$(FROM)" || (echo "set FROM to wallet B's public address"; exit 2)
	$(BIN)/python scripts/record_sizing.py --from $(FROM) --pairs $(PAIRS)

run-sizing:
	@test -n "$(FROM)" || (echo "set FROM to wallet B's public address"; exit 2)
	$(BIN)/python scripts/record_sizing.py --from $(FROM) --pairs $(PAIRS) --yes

check-sizing:
	@test -n "$(FILE)" || (echo "set FILE to a proof/sizing/run-*.json file"; exit 2)
	$(BIN)/python scripts/record_sizing.py --check $(FILE)
```

## Exact README test-count follow-up

`make docs-check` reports only that the checked-in README still says 546 tests,
while this checkout now collects 561. The merge step should change these exact
lines; the README was not edited here:

```diff
-[![tests](https://img.shields.io/badge/tests-546%20passing-brightgreen)](docs/build.md)
+[![tests](https://img.shields.io/badge/tests-561%20passing-brightgreen)](docs/build.md)
-| Tests | 546 |
+| Tests | 561 |
```

## Proposed documentation text

> In a sample of **[N pairs / 2N transactions]**, Gasreef compared one
> reference-app `run(1)` call per transaction, using one sender (wallet B).
> The fixed 150,000-gas requests reserved **[fixed quota] PROS**; the
> `--auto-gas` requests reserved **[sized quota] PROS**. The measured
> difference was **[difference] PROS of reserved sponsor quota**
> (**[ratio]x fixed-to-sized**). Receipt fees were **[fixed receipt fees]
> PROS** and **[sized receipt fees] PROS**, respectively. This is a quota
> reservation comparison, not a claim of fee savings.

Only replace the placeholders using a complete offline-checked run. Keep the
sample size, one-app/one-call shape, and single-sender scope with any published
figures. Incomplete runs or a sponsor decline are not evidence of a completed
comparison.
