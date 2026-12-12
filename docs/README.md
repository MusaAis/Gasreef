# Documentation

- [Outcomes and evidence](outcomes.md): the outcome classes and the on-chain transaction behind each.
- [Fee attribution](fee-attribution.md): how Gasreef decides who paid, and why `receipt.payer` is not enough.
- [How preflight decides](how-preflight-decides.md): the inputs and the order of the checks.
- [Limits](limits.md): what the tool reads, what it does not enforce, and the size of the samples.

The recorded run is in [SUBMISSION_PROOF.md](../SUBMISSION_PROOF.md). `gasreef check-proof proof/run-20261211T174630Z.json` re-verifies it from chain data.
