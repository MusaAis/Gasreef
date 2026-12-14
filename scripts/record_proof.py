#!/usr/bin/env python3
"""Record the RPC answers of `check-proof`, then replay them with the network blocked.

Read-only: it sends nothing and needs no key. The record holds methods, parameters and answers.
It holds no RPC URL. A request with a moving block tag is refused. Both outputs are compared byte
for byte. Exit 0 when they are equal and every check passed, 1 when they are equal but a check
failed or was skipped, 2 on any failure.
"""
import argparse
import hashlib
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gasreef.checkproof import check_run, check_with_transport, render_json  # noqa: E402
from gasreef.cli import load_env  # noqa: E402
from gasreef.networks import PUBLIC_RPC  # noqa: E402
from gasreef.replay import (  # noqa: E402
    RECORD_FILE,
    Recorder,
    Replayer,
    ReplayError,
    has_url,
    no_network,
)
from gasreef.rpc import Rpc  # noqa: E402

DEFAULT_PROOF = ROOT / "proof" / "run-20261211T174630Z.json"
DEFAULT_OUT = ROOT / "proof" / "replay"
MAX_RPS = 1.5  # the public endpoint allows 500 requests per 5 minutes
REPORT_FILE = "report.json"
KIND = "check-proof"


def request_for(proof_bytes: bytes, history: bool = True) -> dict:
    """What the record says it holds. The proof file is named by digest, not by path."""
    return {"kind": KIND, "proof_sha256": hashlib.sha256(proof_bytes).hexdigest(),
            "history": history}


def _summary(rep: dict) -> str:
    return f"checks: {rep['passed']} PASS, {rep['failed']} FAIL, {rep['skipped']} SKIP"


def main(argv=None, transport=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--rpc", choices=["public", "env"], default="public",
                   help="public RPC, or GASREEF_RPC_URL from .env")
    p.add_argument("--proof", default=str(DEFAULT_PROOF))
    p.add_argument("--out", default=str(DEFAULT_OUT))
    args = p.parse_args(argv)
    try:
        proof_bytes = pathlib.Path(args.proof).read_bytes()
        ev = json.loads(proof_bytes)
    except (OSError, ValueError) as e:
        print(f"record failed: cannot read the proof file ({type(e).__name__})", file=sys.stderr)
        return 2
    request = request_for(proof_bytes)
    env = load_env() if args.rpc == "env" else {}
    url = env.get("GASREEF_RPC_URL") or PUBLIC_RPC
    recorder = Recorder(transport)
    # The rate limit protects the public endpoint. An injected transport (a test) has none.
    live_net = transport is None
    rpc = Rpc(url, max_rps=MAX_RPS if live_net else 10**9, transport=recorder,
              sleep=time.sleep if live_net else (lambda s: None))
    try:
        live = check_run(rpc, ev, history=True)
        out_file = recorder.save(args.out, request)
        text = out_file.read_text()
        if has_url(text):  # the record must carry no address of a node
            out_file.unlink()
            print("record failed: the record would hold a URL", file=sys.stderr)
            return 2
        with no_network():
            replayed = check_with_transport(ev, Replayer(args.out), history=True)
    except ReplayError as e:
        print(f"record failed: {e}", file=sys.stderr)
        return 2
    except OSError as e:
        print(f"record failed: cannot write the record ({type(e).__name__})", file=sys.stderr)
        return 2
    live_text, replay_text = render_json(live), render_json(replayed)
    report = pathlib.Path(args.out) / REPORT_FILE
    report.write_text(live_text + "\n")
    if live_text != replay_text:
        print("replay differs from the live output", file=sys.stderr)
        return 2
    n = len(json.loads(text)["entries"])
    print(f"recorded {n} distinct requests in {pathlib.Path(args.out) / RECORD_FILE}")
    print(_summary(live))
    print("replay: identical to the live output")
    return 0 if live["failed"] == 0 and live["skipped"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
