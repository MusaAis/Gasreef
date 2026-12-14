# Roadmap

Plans only. Nothing on this page is shipped.

- Pool monitor for the FaucetSponsor and the TargetedSponsor, using `allowanceOf` and their approval logs.
- Gas samples for more reference-app arguments, so the advice covers more calls.
- The concurrent-request scenario from the challenge starter kit, to measure several senders sharing one sponsor.
- `--json` output for `verify` and `check-proof`, so other tools can read the results.
- A lockfile with pinned dependency versions.
- Network profiles, so the same commands run against other Pharos networks, including mainnet.
- More boundary scenarios and more than one reference app in the recorded run.
- Replay of each prediction against the sponsor's state at the recorded pre-send block inside `check-proof`.
- A gas table that updates from new receipts.
- Parallel-safety analysis: find sponsor storage slots that force transactions to run one after another.

See the shipped features in [State](STATE.md).
