"""Offline demo: refusals first, then one sponsored send, then the six boundary scenarios.

No network and no wallet are used. The keys are random and exist only for this run.
This is a model run, not the live chain. The live record is in docs/proofs.md.
"""

import os
import pathlib
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from fake_chain import FakeChain  # noqa: E402
from gasreef import Call, cli, guarded_send  # noqa: E402
from gasreef.challenge import VAULT_STATUS  # noqa: E402
from gasreef.networks import CHALLENGE_SPONSOR, REFERENCE_APP  # noqa: E402
from gasreef.probe import run_data  # noqa: E402
from gasreef.rpc import Rpc  # noqa: E402
from gasreef.runner import address_of  # noqa: E402

GWEI = 10**9
RUN1 = Call(REFERENCE_APP, 0, run_data(1))


def model(key: str):
    sender = address_of(key)
    chain = FakeChain([sender], {sender: 2 * 10**16})
    return chain, Rpc("http://model", transport=chain.transport, sleep=lambda s: None)


def attempt(title: str, key: str, setup=None) -> None:
    chain, rpc = model(key)
    if setup:
        setup(chain)
    result = guarded_send(rpc, key, CHALLENGE_SPONSOR, RUN1, gas=45_000, max_fee=GWEI)
    print(f"- {title}")
    print(f"    {result.state}: broadcast={bool(chain.txs)}")
    print(f"    {result.headline}")


def empty_vault(chain: FakeChain) -> None:
    chain.vault = chain.vhist[1000] = 0


def refusals_then_success() -> None:
    key = "0x" + os.urandom(32).hex()
    print("Refusals first. Each case sends nothing.")
    attempt(
        "a required read fails",
        key,
        lambda c: c.fail_rpc(
            "eth_call", selector=VAULT_STATUS, code=-32603, message="internal error"
        ),
    )
    attempt("the sponsor vault is empty", key, empty_vault)
    attempt(
        "the simulation fails",
        key,
        lambda c: c.fail_rpc("eth_call", to=REFERENCE_APP, code=-32015, message="out of gas"),
    )
    print("Then one sponsored send.")
    attempt("every check passes", key)


def main() -> int:
    print(
        "MODEL RUN: in-memory model of the ChallengeSponsor."
        " No network, no wallet, not the live chain."
    )
    refusals_then_success()
    print("The six boundary scenarios.")
    keys = {label: "0x" + os.urandom(32).hex() for label in "ABC"}
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)
        pathlib.Path(".env").write_text("".join(f"GASREEF_KEY_{k}={v}\n" for k, v in keys.items()))
        addr = {k: address_of(v) for k, v in keys.items()}
        chain = FakeChain(addr.values(), {addr["A"]: 2 * 10**16, addr["B"]: 10**16})
        cli.make_rpc = lambda args, env: Rpc(
            "http://model", transport=chain.transport, sleep=lambda s: None
        )
        time.sleep = lambda s: None
        return cli.main(
            ["verify", "--broadcast", "--out", f"{tmp}/proof", "--proof-md", f"{tmp}/PROOF.md"]
        )


if __name__ == "__main__":
    sys.exit(main())
