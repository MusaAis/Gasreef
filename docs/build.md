# Build

## Test

```sh
make install
make test
```

The tests use real transaction fixtures from `tests/fixtures/` and an in-memory model of the ChallengeSponsor in `tests/fake_chain.py`. The test count is in the README facts table.

The Node package has its own tests. Do `cd npm && npm ci && npm test`. See a summary with no failures. CI runs them in a Node job.

## Docs check

`make docs-check` runs `scripts/check_docs.py` on `README.md` and `docs/`. Each check has a failing fixture and a passing fixture in `tests/test_docs_check.py`.

| Check | What it covers | What it does not cover |
|---|---|---|
| Banned words and private terms | Exact words and patterns in all text | The meaning of a sentence |
| Sentence length | Prose sentences of at most 25 words | Tables, headings and code blocks |
| Command length | Lines in code blocks tagged `sh` or `bash` | Commands in prose or in untagged blocks |
| README length and section links | Word count and a `docs/` link in each section | Whether the linked page answers the section |
| Relative links | The target file exists | Heading anchors |
| Transaction hashes | Each hash appears in `proof/*.json` or `gasreef/gas.py` | Whether the chain agrees. Use `make check-proof` and `make gas` |
| Version and test count | `pyproject.toml`, `gasreef/__init__.py`, changelog, state file, README facts table and badge | Anything beyond names and numbers |
| Release tags | Tag date against the changelog date in UTC, latest tag against versions | Tag contents |

## CI

`.github/workflows/ci.yml` runs `make install`, `make test`, `make docs-check`, `make demo` and `make scan` on every push.

## Release

1. Update the version in `pyproject.toml` and `gasreef/__init__.py`.
2. Add a changelog section and update `docs/STATE.md` and the README facts table.
3. Run `make test` and `make docs-check`.
4. Create an annotated tag `vX.Y.Z` on the same UTC date as the changelog entry.

See [Security](security.md) for the checks that protect the repository.

## Lock files

`requirements.lock` and `requirements-dev.lock` pin every Python dependency. `make install` installs from `requirements-dev.lock`. `make lock` rewrites both files. `make lock-check` fails when a file differs from `pyproject.toml`.

## Shared fixtures

`make fixtures` writes `fixtures/shared/` from the Python code. Each file holds cases with an input and the expected output. Command cases also hold the RPC answers that the command read. `tests/test_shared_fixtures.py` fails when a file is stale. Another implementation of the commands can read the same files.
