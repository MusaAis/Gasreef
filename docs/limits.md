# Limits

## What a prediction is

- A prediction is a read at the latest block. State can change before the transaction is included.
- Preflight predicts a quota-burning revert. It does not prevent one.
- For the FaucetSponsor and TargetedSponsor, the prediction rests on `willPay`. The node or registry may apply further rules.
- The TargetedSponsor has no per-sender quota. Approval of any sender that calls an allowlisted contract is its documented design (the organizers' starter kit README).

## Samples

- The gas table has one to four receipts per sponsor, listed in `gasreef gas`. It covers the reference app's `run(1)` and `run(0)` and one self-send.
- `eth_estimateGas` returned 29,022 for a call that used 34,266 gas. The advice therefore uses the measured value as its floor.
- The recorded run used 150,000 gas per call. One later transaction used a limit of 41,120 and the sponsor paid it (`0x8c585438ae6dbbff8f1d28b96d97752446ef3560721cb5dfa1293de25220047e`).

## Network

- Atlantic Testnet only, chain ID 688689.
- The public RPC allows 500 requests per 5 minutes and `eth_getLogs` spans of 1,000 blocks. The client throttles itself and retries rate-limit errors.
- `gasreef check-proof` and `gasreef watch` read past blocks. The public RPC served them when the run was checked (84 PASS, 0 FAIL, 0 SKIP).
- `gasreef watch` covers the ChallengeSponsor. Its depletion estimate extrapolates the burn of the chosen window and ignores later changes.

## Keys

Keys stay in `.env`, which is not committed. `gasreef scan` checks the repository for configured keys and key-like assignments.
