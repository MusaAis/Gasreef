# Outcomes and evidence

Gasreef sorts every sponsored transaction into one outcome class. Preflight predicts the class. `explain` reads it from the receipt. Both use `gasreef/decide.py`.

| Class | Meaning | On-chain evidence |
|---|---|---|
| `SPONSORED_OK` | The sponsor paid and the call succeeded | Account B control `0x58702c67f84cc78e14590c79c788cefc0acf2e5956a5f4b6337217fa545ac06d`; Account A with an automatic gas limit `0x8c585438ae6dbbff8f1d28b96d97752446ef3560721cb5dfa1293de25220047e` |
| `REJECTED_INCLUDED` | The transaction is in a block, the sponsor logged no approval, the sender paid its own gas and its balance fell by the fee. Every budget stayed unchanged | C claims A's identity: `0xb83a91a72a48bb56fa7460ffedd0a1e6804beb36c3add2d54dcf28db3b2694ce`. Value of 1 wei: `0x09eb62c42258bbc41fbc99d1dc85252eb37ea28d767b54a2789485eb1fb1d26f`. Gas limit above the cap: `0x12128b13e70151f6d589910cf4baaca0630f1d5b2cb98c3115db1b5195a7806b`. Other selector: `0x16f09c7acfd35abcc859ee55172641540da530848071e733408b9d7d237d8de3` |
| `APP_REVERT_QUOTA_BURNED` | The sponsor approved and paid, the call reverted, the reservation stays spent | `run(0)` from Account A: `0x15143c4bce7b569e83bd0bf05329555e3d49f72ebffe5bb96424a41a698319ff` |
| `REJECTED_PRE_INCLUSION` | The node refuses the transaction before any block includes it | A sender that never received funds gets `errcode 80004 INVALID_ACCOUNT_ADDRESS`. No receipt exists and the allowance is unchanged |
| `REJECTED_BY_SPONSOR` | Prediction only: the sponsor's own preview says no | Every `REJECTED_INCLUDED` row above was predicted as this class first |
| `NOT_SPONSORED` | An ordinary transaction, not type `0x53` | `classify` returns this class for any other type (`tests/test_core.py`, `test_classify_receipts`) |
| `UNKNOWN` | Facts are missing or unclear: no receipt yet, an unreadable preview or balance, an unexplained balance change, or an approval log from another contract | Returned instead of a guess |

The ledger is in [Proofs](proofs.md). Inspect any hash with:

```sh
gasreef explain 0xHASH --sponsor challenge
```

Re-check the recorded run with `make check-proof`. See [Fee attribution](fee-attribution.md) for the method.
