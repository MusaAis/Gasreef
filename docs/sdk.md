# SDK

The package root exports `size`, `guarded_send` and a keyless `preflight`. Each section below is "do X, see Y".

Terms: the fee cap is `maxFeePerGas`. The reservation is gas limit x fee cap. The sponsor reserves it from quota when it approves.

## Preflight without a key

Do: run `preflight` with a public address.

```sh
ADDR=0x...   # any public address
gasreef preflight --from $ADDR --sponsor challenge --app-run 1
```

See: `outcome: SPONSORED_OK`, or the outcome class and the reasons.

- `--from` takes the sender's public address. No `.env` key is read.
- `--from` and `--key` exclude each other. A malformed address exits with code 2.
- The nonce comes from the chain. Every other flag works as before, including `--auto-gas` and `--json`.
- `send` never accepts `--from`. Signing needs a key.

The keyless verdict equals the keyed verdict for the same sender. A test runs both and compares the JSON.

```python
from gasreef import Call, Rpc, build_context, preflight
from gasreef.networks import CHALLENGE_SPONSOR, PUBLIC_RPC, REFERENCE_APP
from gasreef.probe import run_data

rpc = Rpc(PUBLIC_RPC)
ctx = build_context(addr, nonce, 150_000, 10**9, [Call(REFERENCE_APP, 0, run_data(1))])
verdict = preflight(rpc, ctx, CHALLENGE_SPONSOR)["verdict"]
```

## Size a request

Do: ask for a size.

```sh
gasreef size --from $ADDR --app-run 1
```

See: the gas limit, the fee cap, the reservation, the expected fee, and the reservation at the current flags.

`size` sends nothing. It uses the same call flags as `preflight`. `--sponsor` defaults to `challenge`.

- Gas limit: `advise` in `gasreef/gas.py`. It applies a margin to the larger of the node estimate and the highest gas measured for the sponsor. The sponsor's gas cap is respected.
- Fee cap: twice the latest block `baseFeePerGas`, never above the vault gas-price cap.
- Unknown base fee: the fee cap stays at `--max-fee`, and the output says so.
- Check: the sized request goes through the same preflight as any other. `checkPayment` answers for the ChallengeSponsor, and `willPay` answers for the other sponsors.
- Recommendation: a size is recommended only when the outcome is `SPONSORED_OK` and the fee cap is not below the base fee. A decline, a reverting call or an unreadable sponsor gives no size and exit code 2.

A fee cap near the base fee can be refused if the base fee rises. The sized cap leaves headroom, and the output repeats this note.

The expected fee is the expected gas times the price the sponsor pays at the current base fee. It is unknown when the base fee is unreadable.

```python
from gasreef import Call, Rpc, size
from gasreef.networks import CHALLENGE_SPONSOR, PUBLIC_RPC

sized = size(Rpc(PUBLIC_RPC), addr, CHALLENGE_SPONSOR, Call(app, 0, data))
if sized.ok:
    print(sized.gas_limit, sized.max_fee_per_gas, sized.reservation_wei)
```

| `Sizing` field | Meaning |
|---|---|
| `ok` | The sponsor approves the sized request |
| `gas_limit`, `max_fee_per_gas`, `reservation_wei` | The recommendation; `None` unless `ok` |
| `expected_gas`, `expected_fee_wei`, `base_fee_wei` | The basis of the estimate; the last two can be `None` |
| `decision` | The `checkPayment` decision name; `None` for sponsors that offer only `willPay` |
| `current_*` | The request the flags describe now, for comparison |
| `checked` (`tried_*`) | The request that was checked, kept so a decline can be read |
| `reasons`, `notes` | Why the outcome applies, and what the caller should know |

## Guarded send

Do: send one sponsored self-send through the permissionless sponsor.

```sh
export GASREEF_KEY=0x...   # a funded test key
python examples/guarded_send.py
```

See: `state: confirmed`, the predicted and observed outcome classes, and the reasons. The example is in [examples/guarded_send.py](../examples/guarded_send.py).

```python
from gasreef import guarded_send

result = guarded_send(rpc, key, sponsor, call)  # gas and max_fee default to size()
```

`guarded_send` runs preflight and signs only when the outcome is `SPONSORED_OK`. There is no force option. A `gas` or `max_fee` left out is filled from `size`.

It broadcasts at most once. The RPC client can repeat the same signed bytes after a lost reply, and the node treats that as a duplicate. The function never signs a second transaction.

| `state` | `sent` | Meaning |
|---|---|---|
| `refused` | `False` | Preflight did not predict `SPONSORED_OK`. Nothing was signed. `hash` is `None`. |
| `node_refused` | `False` | The node refused the transaction before inclusion. `hash` names it. |
| `unconfirmed` | `True` | Broadcast, but no receipt could be read. Do not resend. Run `gasreef explain HASH`. |
| `confirmed` | `True` | The receipt was read and classified. `observed` and `matched` are set. |

`quota_charge` is the wei the sponsor consumed. It is 0 when nothing was sent and `None` when it cannot be read yet. The result never contains the key.

An invalid key raises `ValueError` without echoing the key. See [How it works](how-it-works.md) for the outcome classes and [API](api.md) for the other functions.
