#!/usr/bin/env python3
"""Wide read-only survey: audit every approval block of the sponsors over a long block range.

Sends nothing and needs no key. The range is cut into chunks. Each chunk's audit report is saved in
the output folder, and a chunk that is already saved is skipped, so an interrupted run resumes.
`--summary` adds up the chunks of one run, by default the newest, or of the range given by
`--from-block` and `--to-block`. It needs no network.
"""

import argparse
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gasreef import audit  # noqa: E402
from gasreef.audit_cli import MAX_RPS  # noqa: E402
from gasreef.networks import PUBLIC_RPC, SPONSORS  # noqa: E402
from gasreef.rpc import Rpc, RpcError  # noqa: E402

SAFETY_BLOCKS = 10  # the newest blocks are left out


def chunks(first: int, last: int, size: int):
    return [(lo, min(lo + size - 1, last)) for lo in range(first, last + 1, size)]


def summarize(reports: list) -> dict:
    """Totals over saved audit reports of one sponsor."""
    sponsored, declined = [], []
    verdicts: dict = {}
    owed = change = reserved = 0
    seen = set()
    for rep in reports:
        for row in rep["blocks"]:
            if row["block"] in seen:  # one row per block, even when chunks overlap
                continue
            seen.add(row["block"])
            verdicts[row["verdict"]] = verdicts.get(row["verdict"], 0) + 1
            sponsored += row["sponsored"]
            declined += row["declined"]
            if row["verdict"] != audit.UNKNOWN:
                owed += row["owed_wei"]
                reserved += row["reserved_wei"]
                change += row["vault_change_wei"]
    return {
        "chunks": len(reports),
        "blocks": sum(verdicts.values()),
        "verdicts": verdicts,
        "sponsored": len(sponsored),
        "reverted_after_approval": sum(t["status"] == "0x0" for t in sponsored),
        "declined": len(declined),
        "declined_sender_paid": sum(bool(d["sender_paid"]) for d in declined),
        "senders": len({t["from"] for t in sponsored} | {d["from"] for d in declined}),
        "owed_wei": owed,
        "vault_change_wei": change,
        "reserved_wei": reserved,
        "outside_wei": sum(r["outside_audited_blocks_wei"] or 0 for r in reports),
        "chunks_not_clean": sum(not r["all_matched"] for r in reports),
    }


def load(out: pathlib.Path, sponsor: str, first: int, last: int) -> list:
    """Saved chunks of one sponsor that lie inside first..last."""
    reports = []
    for p in sorted(out.glob(f"{sponsor}-*-*.json")):
        lo, hi = (int(x) for x in p.stem.split("-")[1:3])
        if first <= lo and hi <= last:
            reports.append(json.loads(p.read_text()))
    return reports


def saved_range(out: pathlib.Path):
    """The range of the newest run, from the file the run writes first."""
    try:
        meta = json.loads((out / "last-run.json").read_text())
        return meta["first"], meta["last"]
    except (OSError, ValueError, KeyError):
        return None


def print_summary(out: pathlib.Path, names: list, first: int, last: int):
    print(f"range {first} to {last}")
    for name in names:
        reports = load(out, name, first, last)
        if not reports:
            print(f"{name}: no saved chunks")
            continue
        s = summarize(reports)
        print(
            f"{name}: {s['chunks']} chunks, {s['blocks']} approval blocks, "
            f"{s['sponsored']} sponsored transactions ({s['reverted_after_approval']} reverted), "
            f"{s['declined']} declined ({s['declined_sender_paid']} paid by the sender), "
            f"{s['senders']} senders"
        )
        print(f"  verdicts {s['verdicts']}; chunks not clean {s['chunks_not_clean']}")
        print(
            f"  owed {s['owed_wei'] / 1e18:.9f} PROS, vault change "
            f"{s['vault_change_wei'] / 1e18:.9f} PROS, reserved {s['reserved_wei'] / 1e18:.9f} "
            f"PROS, outside the audited blocks {s['outside_wei'] / 1e18:.9f} PROS"
        )


def run(args, transport=None) -> int:
    names = list(SPONSORS) if args.sponsor == "all" else [args.sponsor]
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if args.summary:
        rng = (
            (args.from_block, args.to_block)
            if args.from_block and args.to_block
            else saved_range(out)
        )
        if rng is None:
            print("survey: pass --from-block and --to-block", file=sys.stderr)
            return 2
        print_summary(out, names, *rng)
        return 0
    rpc = Rpc(PUBLIC_RPC, max_rps=MAX_RPS, transport=transport)
    try:
        head = int(rpc.call("eth_blockNumber"), 16) - SAFETY_BLOCKS
    except RpcError as e:
        print(f"survey: the head block could not be read: {str(e)[:120]}", file=sys.stderr)
        return 2
    last = args.to_block or head
    first = last - args.blocks + 1
    (out / "last-run.json").write_text(json.dumps({"first": first, "last": last}))
    print(f"range {first} to {last}, {args.chunk}-block chunks, read-only")
    for name in names:
        for lo, hi in chunks(first, last, args.chunk):
            path = out / f"{name}-{lo}-{hi}.json"
            if path.exists():
                print(f"{name} {lo}-{hi}: saved earlier, skipped")
                continue
            t0 = time.time()
            rep = audit.audit(rpc, SPONSORS[name], lo, hi)
            path.write_text(json.dumps(rep, indent=1, sort_keys=True))
            t = rep["totals"]
            print(
                f"{name} {lo}-{hi}: {t['blocks']} blocks, {t['verdicts']}, "
                f"clean={rep['all_matched']}, {time.time() - t0:.0f} s"
            )
    print_summary(out, names, first, last)
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--sponsor", choices=[*SPONSORS, "all"], default="all")
    p.add_argument("--blocks", type=int, default=200_000, help="length of the range")
    p.add_argument(
        "--to-block", type=int, help="last block of the range (default: the head minus 10)"
    )
    p.add_argument("--chunk", type=int, default=25_000)
    p.add_argument("--out", default=str(ROOT / "proof" / "survey"))
    p.add_argument("--summary", action="store_true", help="add up saved chunks, no network")
    p.add_argument(
        "--from-block", type=int, help="with --summary: first block of the run to add up"
    )
    args = p.parse_args(argv)
    if args.blocks < 1 or args.chunk < 1:
        p.error("--blocks and --chunk are 1 or more")
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
