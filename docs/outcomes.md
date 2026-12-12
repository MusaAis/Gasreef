# Outcomes and evidence

Gasreef sorts every sponsored transaction into one outcome class. Preflight predicts the class; `explain` reads it from the receipt. Both use `gasreef/decide.py`.

| Class | Meaning | On-chain evidence |
|---|---|---|
| `SPONSORED_OK` | The sponsor paid and the call succeeded | `0x58702c67f84cc78e14590c79c788cefc0acf2e5956a5f4b6337217fa545ac06d` (Account B, 34,266 gas, budget -0.00015 PROS); `0x8c585438ae6dbbff8f1d28b96d97752446ef3560721cb5dfa1293de25220047e` (Account A, limit 41,120, budget -0.00004112 PROS) |
| `REJECTED_INCLUDED` | The transaction is in a block, the sponsor logged no approval, the sender paid its own gas. Every budget stayed unchanged | C claims A's identity: `0xb83a91a72a48bb56fa7460ffedd0a1e6804beb36c3add2d54dcf28db3b2694ce`. Value of 1 wei: `0x09eb62c42258bbc41fbc99d1dc85252eb37ea28d767b54a2789485eb1fb1d26f`. Gas limit 350,000: `0x12128b13e70151f6d589910cf4baaca0630f1d5b2cb98c3115db1b5195a7806b`. Selector `ping()`: `0x16f09c7acfd35abcc859ee55172641540da530848071e733408b9d7d237d8de3` |
| `APP_REVERT_QUOTA_BURNED` | The sponsor approved and paid, the call reverted, the quota reservation stays spent | `0x15143c4bce7b569e83bd0bf05329555e3d49f72ebffe5bb96424a41a698319ff` (`run(0)`, Account A budget -0.00015 PROS, sender balance unchanged) |
| `REJECTED_PRE_INCLUSION` | The node refuses the transaction before any block includes it | A sender that has never received funds gets `errcode 80004 INVALID_ACCOUNT_ADDRESS`; no receipt exists and the allowance is unchanged (see the README table of verified cases) |
| `REJECTED_BY_SPONSOR` | Prediction only: the sponsor's own preview says no | Every `REJECTED_INCLUDED` row above was predicted as this class first |
| `NOT_SPONSORED` | An ordinary transaction, not type `0x53` | `tests/fixtures/directcall_0x1368177f.json` is a type `0x2` call. `classify` returns this class for any type other than `0x53` (`tests/test_core.py`, `test_classify_receipts`) |
| `UNKNOWN` | Gasreef could not evaluate the facts and does not guess | Returned when facts are missing: no receipt yet, a preview that cannot be read, or a payer that is not the expected sponsor |

The full ledger is in [SUBMISSION_PROOF.md](../SUBMISSION_PROOF.md). Inspect any hash with:

```
gasreef explain 0xHASH --sponsor challenge
```

`gasreef check-proof proof/run-20261211T174630Z.json` re-checks all six transactions from the receipts and the sponsor's own budget readings.
