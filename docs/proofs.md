# Proofs

All results are from Pharos Atlantic Testnet (chain ID 688689) unless a row says otherwise. Hashes are in `proof/` and `gasreef/gas.py`.

## Results

| Date (UTC) | Result | Environment | Sample | Version |
|---|---|---|---|---|
| 2026-12-11 | Six boundary scenarios: every prediction matched, every invariant held | Atlantic Testnet, ChallengeSponsor | 6 transactions | commit `5b40528` |
| 2026-12-14 | Six boundary scenarios: every prediction matched, every invariant held | Atlantic Testnet, ChallengeSponsor | 6 transactions | 0.3.2, commit `8b4749f` |
| 2026-12-12 | Re-verification of that run: 0 failures, 0 skipped | Public RPC with past-block reads | 84 checks | commit `db125f9` |
| 2026-12-12 | Measured gas receipts re-read: all match | Public RPC | 7 receipts | commit `2c86ae8` |
| 2026-12-12 | Automatic gas limit: sponsored, status 1 | Atlantic Testnet, ChallengeSponsor | 1 transaction | commit `2c86ae8` |
| 2026-12-12 | Pool monitor read the vault and the logs, exit 0 | Public RPC | 1 run, 5,000-block window | commit `0b77bf8` |
| 2026-12-15 | Vault audit of a 50,000-block range: 13 of 13 blocks matched | Public RPC | 13 blocks | 0.3.4 |
| 2026-12-15 | Six boundary scenarios, 20 rounds, 3 accounts: predictions matched in 120 of 120 transactions | Atlantic Testnet, ChallengeSponsor | 120 transactions | commit `d5a12f8` |
| 2026-12-15 | Vault audit over 200,000 blocks: ChallengeSponsor 95 of 95 blocks matched | Public RPC | 95 blocks, 91 transactions | commit `d5a12f8` |

## Latest run

Source: [`proof/run-20261214T214457Z.json`](../proof/run-20261214T214457Z.json) and [SUBMISSION_PROOF.md](../SUBMISSION_PROOF.md). The run used a gas limit of 150,000 and a maxFeePerGas of 1 gwei, so each approved call reserved 0.00015 PROS.

| Step | Transaction | Outcome | Gas used | Budget change (PROS) |
|---|---|---|---|---|
| c-spoof | `0x1d8a32b4ee50062d1e45da8cac209db58ed9890511c8ed7856d851d4aedc1f9f` | `REJECTED_INCLUDED` | 29,120 | none |
| a-value | `0x2cdae2c635ab1704ecf8f6611794de078636cd7a661e905beeb73867df080fbb` | `REJECTED_INCLUDED` | 27,399 | none |
| a-gascap | `0xd57694bee4c5a6e1209c1f293279df260636b8e10b0cf1504dea4deab41be768` | `REJECTED_INCLUDED` | 28,318 | none |
| a-selector | `0x123c197b83996453e0a2b7dbc5c4342a94b47a77783b9b59f084993496376b6f` | `REJECTED_INCLUDED` | 27,983 | none |
| a-revert | `0xcfe41bc01b68bb03e2f82c2ffd07d11eb7a396e00a8855b7cb8f5c6da851afc4` | `APP_REVERT_QUOTA_BURNED` | 34,233 | A: -0.000150000 |
| b-control | `0x285165724e5ac7b0fc6c96296b4c9c1a7498984ec8ad979f49389c27c51627c6` | `SPONSORED_OK` | 34,266 | B: -0.000150000 |

## First run

Source: [`proof/run-20261211T174630Z.json`](../proof/run-20261211T174630Z.json). It used the same gas limit and fee. The web page and `make check-proof` read this run by default.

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

| Account | 2026-12-11 (PROS) | 2026-12-12 (PROS) | 2026-12-14 (PROS) |
|---|---|---|---|
| A `0xa948284A74a00613aa3cF1F33FEE3b359047f61C` | 0.020000000 | 0.019808880 | 0.019658880 |
| B `0xBB0e65541B385ca89021E6986842c45f82e576db` | 0.010000000 | 0.009850000 | 0.009700000 |
| C `0xa078CA5B2ceC8249d9f58662ed7673906a75bc4a` | 0.000000000 | 0.000000000 | 0.000000000 |

## Reservation sizing

The same call, `run(1)` on the reference app, runs with two gas limits from one account. The pair order alternates. Environment: Atlantic Testnet, ChallengeSponsor, 2026-12-17, commit `92bf6fe`. Sample: 10 transactions, 5 pairs.

| Per 5 transactions | Gas limit 150,000 | Automatic limit 53,477 |
|---|---|---|
| Reserved quota, PROS | 0.000750000 | 0.000267385 |
| Receipt fees, PROS | 0.000171330 | 0.000171330 |

- Every transaction uses 34,266 gas at 1 gwei.
- The account budget falls by the full reservation in each transaction's block.
- The automatic limit is 1.2 times the node estimate of 44,564.
- The result concerns reserved quota. Receipt fees are equal.

| Pair | Mode | Gas limit | Reservation, PROS | Transaction |
|---|---|---|---|---|
| 1 | fixed | 150,000 | 0.000150000 | `0x624e804d7fdd4566d40a989cc05a8c87821e656d2da6f114392cea0d433d3605` |
| 1 | sized | 53,477 | 0.000053477 | `0x10230ee494e429f2d18f1d11c1c208939e11f50db984c8cc2e477c83eefba1c2` |
| 2 | sized | 53,477 | 0.000053477 | `0x7bddae13e7a050d347e7d889d9c61e964a375b329f7065d966786a0c69bc0417` |
| 2 | fixed | 150,000 | 0.000150000 | `0xa4763e524e2ec8a581ddd770ba03e1c15450b6eaf8eff119b1495750d9000fd1` |
| 3 | fixed | 150,000 | 0.000150000 | `0xfc5177740c334341bfb2b480aa9564ad9c1bf7938f03c60e4cfcbfe2b2471b7d` |
| 3 | sized | 53,477 | 0.000053477 | `0x295c3e71082a3db2cd916ec4eec7b42dfef2b2d72a91917399b4b0bd78ccd5d2` |
| 4 | sized | 53,477 | 0.000053477 | `0xcfe7107a3ca53fdd282b4c45ee7cffa5ac178bf6227f8bda61bf4fe99d41f61b` |
| 4 | fixed | 150,000 | 0.000150000 | `0x65f2908fdc8592e992907c5536eb92686a0274c74d8b9842020e0d8946d58b1c` |
| 5 | fixed | 150,000 | 0.000150000 | `0x0947795512016a5fc15be37a2a0170ae44facdbb7803eb4d559d2d4586805966` |
| 5 | sized | 53,477 | 0.000053477 | `0xc25ee9f34bdb54c544880bb3728755169327329de827a8361e43e7f96f0169f4` |

Offline check of the [evidence file](../proof/sizing-20261217T003010Z.json):

```bash
.venv/bin/python scripts/record_sizing.py \
  --check proof/sizing-20261217T003010Z.json
```

## Reproduce

Run `make check-proof` for the first run and `make gas` for the receipts. Run `make demo` for the offline model, which is not the live chain.

The latest run is re-read with this command.

```sh
make check-proof PROOF=proof/run-20261214T214457Z.json
```

See [Outcomes](outcomes.md) and [Fee attribution](fee-attribution.md).

## Range audit

Source: `proof/audit-range/`. Version 0.3.4 made this record. Later versions query logs differently, so check this range against the live chain. The audit read sponsor `0xfa219f1493d5ee63cebc266327e40f0a299d431b` from block 34610418 to block 34660417 on chain 688689.

| Measure | Value |
|---|---|
| Blocks with sponsored transactions | 13 |
| Verdicts | MATCHED 13, NOT_RECONCILABLE 0, UNEXPLAINED 0, UNKNOWN 0 |
| Vault change and amount owed, summed | 0.000445260 PROS each |
| Vault change outside the audited blocks | 0.000000000 PROS |
| Quota reserved against amount owed | 0.009132900 PROS |
| Exit code | 0 |

Method in [Vault audit](audit.md).

## Scale run

Source: `proof/scale/`, which holds reports and no RPC record. The six boundary scenarios ran 20 times on 2026-12-15, from 12:58 to 17:24 UTC, with `make scale`. Each run was re-read from the chain with `check-proof` before the next run started. `make scale-summary` adds the saved runs up offline.

| Measure | Value |
|---|---|
| Runs | 20 |
| Transactions | 120, all with distinct hashes |
| Senders | 3 |
| Predictions matched | 120 of 120 |
| Meaning for the 80 declines | Predicted `REJECTED_BY_SPONSOR`; each was included and the sender paid |
| Steps passed | 120 of 120 |
| `REJECTED_INCLUDED` | 80 |
| `APP_REVERT_QUOTA_BURNED` | 20 |
| `SPONSORED_OK` | 20 |
| Gas paid by the senders for the 80 declines | 0.002256400 PROS |
| Quota reserved by the 40 approved calls | 0.006000000 PROS |

## Survey

Source: `proof/survey/`, which holds reports and no RPC record. `make survey` audited three sponsors over blocks 34502045 to 34702044, 200,000 blocks, in 25,000-block chunks on 2026-12-15.

| Sponsor | Approval blocks | Sponsored transactions | Reverted after approval | Senders | Verdicts |
|---|---|---|---|---|---|
| `challenge` | 95 | 91 | 32 | 67 | `MATCHED` 95 |
| `warmup` | 97 | 97 | 2 | 25 | `UNKNOWN` 97 |
| `core` | 17 | 17 | 3 | 9 | `UNKNOWN` 17 |

For the ChallengeSponsor, fees owed and vault change are both 0.003254181 PROS, and no vault change falls outside the audited blocks. Quota reserved is 0.079655860 PROS, which follows the gas limits and fee caps that senders chose.

The vault of the `warmup` and `core` sponsors could not be read at any audited block, so those blocks are `UNKNOWN`. Their transactions and senders are counted. The survey lists declines only in blocks that contain an approval, and it finds none. Method in [Vault audit](audit.md).
