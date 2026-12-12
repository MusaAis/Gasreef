# 0004 Receipt-first re-verification

## Context

A reader who re-verifies a recorded run may use an RPC endpoint that does not retain past state. A check that needs past state would fail for a reason unrelated to the evidence.

## Decision

`check-proof` runs the receipt-based checks first: hash, signer, request, approval log and budget arithmetic. It adds past-state checks when the endpoint serves them and prints `SKIP` when it does not.

## Consequences

- A record is verifiable on any endpoint that serves receipts.
- `SKIP` is visible in the summary line.
- A mismatch in past state prints `FAIL`.
