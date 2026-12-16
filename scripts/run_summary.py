#!/usr/bin/env python3
"""Offline summary of recorded boundary runs. Reads run files only; no network and no key.

Usage: python3 scripts/run_summary.py [FILES...]   (default: proof/scale/run-*.json)
"""

import glob
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def summarize(records: list) -> dict:
    steps = [s for r in records for s in r["scenarios"]]
    hashes = [s["tx"]["hash"] for s in steps if s["tx"].get("hash")]
    outcomes: dict = {}
    for s in steps:
        outcomes[s["observed"]] = outcomes.get(s["observed"], 0) + 1
    return {
        "runs": len(records),
        "transactions": len(hashes),
        "distinct_hashes": len(set(hashes)),
        "passed": sum(bool(s["passed"]) for s in steps),
        "prediction_matched": sum(bool(s["prediction_matched"]) for s in steps),
        "outcomes": dict(sorted(outcomes.items())),
        "senders": len({s["sender"].lower() for s in steps}),
        "chains": sorted({r["chain_id"] for r in records}),
        "first": min(r["generated_at"] for r in records),
        "last": max(r["generated_at"] for r in records),
        "decline_fee_wei": sum(-s["sender_delta_wei"] for s in steps if s["expect"] == "decline"),
        "reserved_wei": sum(
            s["reservation_wei"] for s in steps if s["observed"] != "REJECTED_INCLUDED"
        ),
    }


def main(argv=None) -> int:
    files = (argv if argv is not None else sys.argv[1:]) or sorted(
        glob.glob(str(ROOT / "proof" / "scale" / "run-*.json"))
    )
    if not files:
        print("no run files found")
        return 1
    s = summarize([json.loads(pathlib.Path(f).read_text()) for f in files])
    print(f"{s['runs']} runs from {s['first']} to {s['last']}, chain {s['chains']}")
    print(
        f"{s['transactions']} transactions ({s['distinct_hashes']} distinct hashes), "
        f"{s['senders']} senders"
    )
    print(f"{s['passed']} passed, {s['prediction_matched']} predictions matched")
    print(f"outcomes {s['outcomes']}")
    print(
        f"declines cost the senders {s['decline_fee_wei'] / 1e18:.9f} PROS; "
        f"approved calls reserved {s['reserved_wei'] / 1e18:.9f} PROS of quota"
    )
    return 0 if s["passed"] == s["transactions"] == s["prediction_matched"] else 2


if __name__ == "__main__":
    sys.exit(main())
