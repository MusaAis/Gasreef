#!/usr/bin/env python3
"""Re-verify the recorded run from the saved RPC answers. No network and no key.

Connections are blocked while it runs. A request the record cannot answer is an error and never a
network call. Exit 0 when every check passes, 1 when a check fails or is skipped, 2 when the record
or the proof file cannot be used.
"""

import argparse
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gasreef.checkproof import check_with_transport, render_json  # noqa: E402
from gasreef.replay import RECORD_FILE, Replayer, ReplayError, no_network  # noqa: E402

DEFAULT_PROOF = ROOT / "proof" / "run-20261211T174630Z.json"
DEFAULT_REPLAY = ROOT / "proof" / "replay"
REPORT_FILE = "report.json"


def _fail(message: str) -> int:
    print(f"reproduce: {message}", file=sys.stderr)
    return 2


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--proof", default=str(DEFAULT_PROOF))
    p.add_argument("--replay", default=str(DEFAULT_REPLAY), help="folder that holds the record")
    args = p.parse_args(argv)
    try:
        proof_bytes = pathlib.Path(args.proof).read_bytes()
        ev = json.loads(proof_bytes)
        replayer = Replayer(args.replay)
        saved = replayer.request if isinstance(replayer.request, dict) else {}
        if saved.get("proof_sha256") != hashlib.sha256(proof_bytes).hexdigest():
            return _fail("the proof file is not the one the record was made from")
        with no_network():
            rep = check_with_transport(ev, replayer, history=bool(saved.get("history", True)))
    except ReplayError as e:
        return _fail(str(e))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        return _fail(f"cannot use the record or the proof file ({type(e).__name__})")
    report = pathlib.Path(args.replay) / REPORT_FILE
    if report.exists() and report.read_text() != render_json(rep) + "\n":
        return _fail("the replay differs from the saved report")
    print(f"record {pathlib.Path(args.replay) / RECORD_FILE}  sponsor {rep['sponsor']}")
    for r in rep["results"]:
        counts = {
            s: sum(1 for k in r["checks"] if k["status"] == s) for s in ("PASS", "FAIL", "SKIP")
        }
        print(f"  {r['id']:12} {counts['PASS']} PASS, {counts['FAIL']} FAIL, {counts['SKIP']} SKIP")
    total = rep["passed"] + rep["failed"] + rep["skipped"]
    print(
        f"checks: {rep['passed']} of {total} passed, {rep['failed']} failed, "
        f"{rep['skipped']} skipped"
    )
    ok = rep["failed"] == 0 and rep["skipped"] == 0 and rep["passed"] > 0
    print(f"result: {'all checks passed' if ok else 'not all checks passed'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
