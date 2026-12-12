"""Offline demo: runs the six boundary scenarios against an in-memory model of the ChallengeSponsor.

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
from gasreef import cli  # noqa: E402
from gasreef.rpc import Rpc  # noqa: E402
from gasreef.runner import address_of  # noqa: E402


def main() -> int:
    print("MODEL RUN: in-memory model of the ChallengeSponsor. No network, no wallet, not the live chain.")
    keys = {label: "0x" + os.urandom(32).hex() for label in "ABC"}
    with tempfile.TemporaryDirectory() as tmp:
        os.chdir(tmp)
        pathlib.Path(".env").write_text("".join(f"GASREEF_KEY_{k}={v}\n" for k, v in keys.items()))
        addr = {k: address_of(v) for k, v in keys.items()}
        chain = FakeChain(addr.values(), {addr["A"]: 2 * 10**16, addr["B"]: 10**16})
        cli.make_rpc = lambda args, env: Rpc("http://model", transport=chain.transport, sleep=lambda s: None)
        time.sleep = lambda s: None
        return cli.main(["verify", "--broadcast", "--out", f"{tmp}/proof", "--proof-md", f"{tmp}/PROOF.md"])


if __name__ == "__main__":
    sys.exit(main())
