# 0001 Single decision module

## Context

A tool that predicts an outcome before sending and classifies it after can drift. Two code paths can disagree about what each class means.

## Decision

Prediction and classification share one module, `gasreef/decide.py`. Both use the same outcome classes. A function defines when a prediction agrees with an observation.

## Consequences

- A test checks that predictions agree with real recorded transactions.
- A new class or rule is added in one place.
- The module has no network access, so it is tested with plain values.
