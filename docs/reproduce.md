# Reproduce the proof offline

A reader can check the recorded run without a network connection and without a key. The check replays saved RPC answers.

## Replay

```sh
python scripts/reproduce.py
```

The script blocks connections, answers each read from the saved record and prints the check count. It exits 0 only when every check passes.

| Exit code | Meaning |
|---|---|
| 0 | Every check passed |
| 1 | A check failed or was skipped |
| 2 | The record or the proof file cannot be used |

A request that the record cannot answer is an error. The script never falls back to the network.

The script also refuses a proof file that differs from the one the record was made from. It compares the digest of the file.

## Record

Recording needs an RPC endpoint. It reads the chain and sends nothing.

```sh
python scripts/record_proof.py
python scripts/record_proof.py --rpc env
```

The second line takes the endpoint from `GASREEF_RPC_URL` in `.env`. The script keeps to the public rate limit.

The script writes `rpc.json` and `report.json` to `proof/replay`. It then replays the record with connections blocked. It compares both reports byte for byte.

## What the record holds

- The method, parameters and answer of each read.
- No RPC URL. Addresses of nodes are removed from error text.
- Only reads of fixed blocks. A request with a moving block tag is refused.

## Check a record

`gasreef check-proof --replay proof/replay` runs the same checks from that record, with no network. It selects the run that the record covers. See [Proofs](proofs.md) for what each check covers.
