# 0003 Measured gas floor

## Context

The sponsor reserves `gas limit x maxFeePerGas` and does not refund the unused part. The node's gas estimate for a sponsored call was below the gas the call used.

## Decision

Gas-limit advice is a margin over the larger of the node estimate and the highest gas measured for that sponsor. Each measured value is a receipt that `make gas` re-reads.

## Consequences

- The advice never falls below observed use.
- A sponsor without measurements uses a fixed fallback floor.
- More samples raise the quality of the advice without code changes.
