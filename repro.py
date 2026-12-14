"""Reproduce the guard fixes offline: a fake node, a dummy key, no network.

Run from the repository root:  python3 repro.py
Each case prints whether a transaction was broadcast. The key exists only in this process.
"""

import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
time.sleep = lambda s: None  # the fake node answers at once

from fake_chain import FakeChain  # noqa: E402

from gasreef import Call, Rpc, guarded_send  # noqa: E402
from gasreef.challenge import VAULT_STATUS  # noqa: E402
from gasreef.networks import CHALLENGE_SPONSOR, REFERENCE_APP  # noqa: E402
from gasreef.probe import run_data  # noqa: E402
from gasreef.runner import address_of  # noqa: E402

KEY = "01" * 32  # dummy key: no funds, no meaning
GWEI = 10**9
CALL = Call(REFERENCE_APP, 0, run_data(1))


def world():
    sender = address_of(KEY)
    chain = FakeChain([sender], {sender: 2 * 10**16})
    calls = []
    inner = chain.handle
    chain.handle = lambda m, p: (calls.append((m, p)), inner(m, p))[1]
    rpc = Rpc("http://fake", transport=chain.transport, sleep=lambda s: None)
    return chain, rpc, calls, sender


def sent(chain):
    return len(chain.txs) > 0


def case(title, chain, rpc, **kw):
    result = guarded_send(
        rpc, KEY, CHALLENGE_SPONSOR, CALL, **{"gas": 45_000, "max_fee": GWEI, **kw}
    )
    print(
        f"{title}\n  state={result.state}  predicted={result.predicted.value}"
        f"  broadcast={sent(chain)}"
    )
    print(f"  {result.headline}")
    return result


def main() -> int:
    chain, rpc, _, _ = world()
    chain.fail_rpc("eth_call", to=REFERENCE_APP, code=-32603, message="internal error")
    case("1. the simulation cannot tell (internal error)", chain, rpc)

    chain, rpc, _, _ = world()
    chain.fail_rpc(
        "eth_call", to=REFERENCE_APP, code=-32015, message="The execution has run out of gas."
    )
    case("2. the simulation runs out of gas", chain, rpc)

    chain, rpc, _, _ = world()
    chain.vault = chain.vhist[1000] = 0
    case("3. the sponsor vault is empty", chain, rpc)

    chain, rpc, _, _ = world()
    chain.fail_rpc("eth_call", selector=VAULT_STATUS, code=-32603, message="internal error")
    case("4. the vault cannot be read", chain, rpc)

    chain, rpc, _, _ = world()
    chain.estimate, chain.sim_gas_floor = 20_000, 45_000
    case("5. the gas limit is too low for the sponsored simulation", chain, rpc, gas=40_000)

    chain, rpc, calls, sender = world()
    chain.unmined[sender.lower()] = 1
    confirmed = chain.nonce[sender.lower()]
    result = case("6. one earlier transaction is not mined yet", chain, rpc)
    tags = sorted({p[1] for m, p in calls if m == "eth_getTransactionCount"})
    print(f"  confirmed nonce={confirmed}  nonce signed={result.nonce}")
    print(f"  nonce tags read: {tags}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
