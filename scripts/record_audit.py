#!/usr/bin/env python3
"""Record an audit of the six transactions of the recorded run, then replay it with no network.

Read-only: it sends nothing and needs no key. Exit 0 when the replay equals the live output and every block
matched, 1 when the outputs are equal but a block did not match, 2 on any failure.
"""
import argparse
import contextlib
import io
import json
import pathlib
import socket
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gasreef import audit_cli  # noqa: E402
from gasreef.cli import load_env  # noqa: E402

DEFAULT_PROOF = ROOT / "proof" / "run-20261211T174630Z.json"
DEFAULT_OUT = ROOT / "proof" / "audit"


@contextlib.contextmanager
def no_network():
    """Make every connection attempt in this process fail."""

    def refuse(*a, **k):
        raise AssertionError("network access during replay")

    saved = socket.socket.connect, socket.create_connection, socket.getaddrinfo
    socket.socket.connect, socket.create_connection, socket.getaddrinfo = refuse, refuse, refuse
    try:
        yield
    finally:
        socket.socket.connect, socket.create_connection, socket.getaddrinfo = saved


def _audit(argv, env, transport=None):
    p = argparse.ArgumentParser()
    p.add_argument("--rpc", default="public")
    audit_cli.add_arguments(p)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = audit_cli.run(p.parse_args(argv), env, transport=transport)
    return code, out.getvalue()


def main(argv=None, transport=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--rpc", choices=["public", "env"], default="public")
    p.add_argument("--proof", default=str(DEFAULT_PROOF))
    p.add_argument("--out", default=str(DEFAULT_OUT))
    args = p.parse_args(argv)
    ev = json.loads(pathlib.Path(args.proof).read_text())
    txs = ",".join(s["tx"]["hash"] for s in ev["scenarios"] if s["tx"].get("hash"))
    live_code, live = _audit(["--rpc", args.rpc, "--sponsor", ev["sponsor"], "--tx", txs, "--record", args.out, "--json"],
                             load_env(), transport)
    if live_code == 2:
        print("record failed")
        return 2
    with no_network():
        replay_code, replayed = _audit(["--replay", args.out, "--json"], {})
    report = pathlib.Path(args.out) / "report.json"
    report.write_bytes(live.encode())
    if replay_code != live_code or replayed.encode() != report.read_bytes():
        print("replay differs from the live output")
        return 2
    rep = json.loads(live)
    for b in rep["blocks"]:
        print(f"block {b['block']}  {b['verdict']}")
    t = rep["totals"]
    print(f"owed {t['owed_wei']} wei, vault change {t['vault_change_wei']} wei, reserved {t['reserved_wei']} wei")
    print("replay: identical to the live output")
    print(f"result: {'all matched' if rep['all_matched'] else 'not all matched'}")
    return live_code


if __name__ == "__main__":
    sys.exit(main())
