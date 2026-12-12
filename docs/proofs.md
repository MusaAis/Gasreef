# Proofs

All results are from Pharos Atlantic Testnet (chain ID 688689) unless a row says otherwise. Hashes are in `proof/` and `gasreef/gas.py`.

## Results

| Date (UTC) | Result | Environment | Sample | Version |
|---|---|---|---|---|
| 2026-12-11 | Six boundary scenarios: every prediction matched, every invariant held | Atlantic Testnet, ChallengeSponsor | 6 transactions | commit `5b40528` |
| 2026-12-12 | Re-verification of that run: 0 failures, 0 skipped | Public RPC with past-block reads | 84 checks | commit `db125f9` |
| 2026-12-12 | Measured gas receipts re-read: all match | Public RPC | 7 receipts | commit `2c86ae8` |
| 2026-12-12 | Automatic gas limit: sponsored, status 1 | Atlantic Testnet, ChallengeSponsor | 1 transaction | commit `2c86ae8` |
| 2026-12-12 | Pool monitor read the vault and the logs, exit 0 | Public RPC | 1 run, 5,000-block window | commit `0b77bf8` |

## Recorded run

Source: `proof/run-20261211T174630Z.json` and [SUBMISSION_PROOF.md](../SUBMISSION_PROOF.md). The run used a gas limit of 150,000 and a maxFeePerGas of 1 gwei, so each approved call reserved 0.00015 PROS.

| Step | Transaction | Outcome | Gas used | Budget change (PROS) |
|---|---|---|---|---|
| c-spoof | `0xb83a91a72a48bb56fa7460ffedd0a1e6804beb36c3add2d54dcf28db3b2694ce` | `REJECTED_INCLUDED` | 29,120 | none |
| a-value | `0x09eb62c42258bbc41fbc99d1dc85252eb37ea28d767b54a2789485eb1fb1d26f` | `REJECTED_INCLUDED` | 27,399 | none |
| a-gascap | `0x12128b13e70151f6d589910cf4baaca0630f1d5b2cb98c3115db1b5195a7806b` | `REJECTED_INCLUDED` | 28,318 | none |
| a-selector | `0x16f09c7acfd35abcc859ee55172641540da530848071e733408b9d7d237d8de3` | `REJECTED_INCLUDED` | 27,983 | none |
| a-revert | `0x15143c4bce7b569e83bd0bf05329555e3d49f72ebffe5bb96424a41a698319ff` | `APP_REVERT_QUOTA_BURNED` | 34,233 | A: -0.000150000 |
| b-control | `0x58702c67f84cc78e14590c79c788cefc0acf2e5956a5f4b6337217fa545ac06d` | `SPONSORED_OK` | 34,266 | B: -0.000150000 |

Covered call arguments: `run(1)`, `run(0)`, the `ping()` selector, a value of 1 wei and a gas limit above the cap.

## Gas receipts

`make gas` re-reads each receipt. Source: `gasreef/gas.py`.

| Sponsor | Transaction | Gas used |
|---|---|---|
| FaucetSponsor, self-send | `0xc6468be6db73b359786de9a11a3c879127bb4c69739dd06dc5e7d65098d8ffff` | 58,730 |
| FaucetSponsor, self-send | `0x80afe95811db142d76035318406ef190a281d78d3199a862b338071b256795bd` | 41,995 |
| FaucetSponsor, self-send | `0x00c363bafe0fec329f0fec4ca2e9b040af55e39251a97278c690bfc0f9fd0824` | 41,995 |
| FaucetSponsor, self-send | `0xd0277526f9b504007839d4ffe487696adf3ffc4a9fef6389f3a8893bc9e61d2e` | 41,995 |
| TargetedSponsor, `run(1)` | `0x3cebffcb1df0f09f2f558236f5a5b92282c7347d072c98e69098778cd2b92855` | 36,575 |
| ChallengeSponsor, `run(1)` | `0x58702c67f84cc78e14590c79c788cefc0acf2e5956a5f4b6337217fa545ac06d` | 34,266 |
| ChallengeSponsor, `run(0)` | `0x15143c4bce7b569e83bd0bf05329555e3d49f72ebffe5bb96424a41a698319ff` | 34,233 |

## Automatic gas limit

Source: `proof/transactions.json`. Account A sent `run(1)` with `--auto-gas`. The node estimate was 29,022 and the highest measured gas was 34,266.

| Field | Value |
|---|---|
| Transaction | `0x8c585438ae6dbbff8f1d28b96d97752446ef3560721cb5dfa1293de25220047e` |
| Gas limit | 41,120 |
| Gas used | 34,266 |
| Status | 1 |
| Payer | ChallengeSponsor |
| Budget of A before and after (PROS) | 0.019850000 and 0.019808880 |

## Account budgets

Dated table. Read with `make budget`. The first column is the snapshot at block 34433825 of the recorded run.

| Account | 2026-12-11 (PROS) | 2026-12-12 (PROS) |
|---|---|---|
| A `0xa948284A74a00613aa3cF1F33FEE3b359047f61C` | 0.020000000 | 0.019808880 |
| B `0xBB0e65541B385ca89021E6986842c45f82e576db` | 0.010000000 | 0.009850000 |
| C `0xa078CA5B2ceC8249d9f58662ed7673906a75bc4a` | 0.000000000 | 0.000000000 |

## Reproduce

Run `make check-proof` for the recorded run and `make gas` for the receipts. Run `make demo` for the offline model, which is not the live chain.

See [Outcomes](outcomes.md) and [Fee attribution](fee-attribution.md).
