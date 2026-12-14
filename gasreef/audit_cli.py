"""The `audit` command: live, recorded or replayed reconciliation of a sponsor's vault.

Runs alone as `python -m gasreef.audit_cli`, or as a subcommand added with `register(subparsers)`.
Exit codes: 0 all matched, 1 any other result, 2 usage error, unusable record or replay miss.
"""

import argparse
import json
import re
import sys

from .audit import AuditError, audit, format_report
from .networks import CHALLENGE_SPONSOR, PUBLIC_RPC, SPONSORS
from .replay import Recorder, Replayer, ReplayError
from .rpc import Rpc

MAX_RPS = 1.5  # the public endpoint allows 500 requests per 5 minutes


def _sponsor(value: str) -> str:
    if value in SPONSORS:
        return SPONSORS[value]
    if re.fullmatch(r"0x[0-9a-fA-F]{40}", value):
        return value
    raise argparse.ArgumentTypeError(f"expected one of {', '.join(SPONSORS)} or a 0x address")


def _hashes(value: str) -> list:
    out = [v.strip().lower() for v in value.split(",") if v.strip()]
    if not out or not all(re.fullmatch(r"0x[0-9a-f]{64}", h) for h in out):
        raise argparse.ArgumentTypeError("expected transaction hashes separated by commas")
    return out


def _block(value: str) -> int:
    if not value.isdigit() or int(value) < 1:
        raise argparse.ArgumentTypeError("expected a decimal block number of 1 or more")
    return int(value)


def _blocks(value: str) -> list:
    return [_block(v.strip()) for v in value.split(",")]


def add_arguments(p: argparse.ArgumentParser):
    p.add_argument("--from-block", type=_block, help="first block of a range (needs --to-block)")
    p.add_argument("--to-block", type=_block, help="last block of a range (needs --from-block)")
    p.add_argument(
        "--tx", type=_hashes, action="extend", default=[], help="transaction hashes (repeatable)"
    )
    p.add_argument(
        "--blocks", type=_blocks, action="extend", default=[], help="block numbers, comma-separated"
    )
    p.add_argument(
        "--sponsor",
        type=_sponsor,
        help="warmup, core, challenge or a 0x address (default: challenge)",
    )
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--record", metavar="DIR", help="save every RPC answer in DIR")
    mode.add_argument("--replay", metavar="DIR", help="answer only from the record in DIR")
    p.add_argument("--json", action="store_true")


def register(subparsers) -> argparse.ArgumentParser:
    p = subparsers.add_parser(
        "audit", help="reconcile the sponsor vault with the receipts (read-only)"
    )
    add_arguments(p)
    return p


def _usage(message: str) -> int:
    print(f"audit: {message}", file=sys.stderr)
    return 2


def run(args, env, transport=None) -> int:
    """`transport` replaces the network in tests."""
    request = {
        "sponsor": args.sponsor,
        "from_block": args.from_block,
        "to_block": args.to_block,
        "txs": args.tx,
        "blocks": args.blocks,
    }
    selected = bool(args.tx or args.blocks or args.from_block or args.to_block)
    recorder = None
    try:
        if args.replay:
            replayer = Replayer(args.replay)
            if not selected:  # no selection given: repeat the recorded request
                saved = replayer.request
                if not isinstance(saved, dict) or not set(request) <= set(saved):
                    return _usage("the record holds no request, so select what to audit")
                request = dict(saved, sponsor=args.sponsor or saved["sponsor"])
            rpc = Rpc("replay", max_rps=10**9, transport=replayer, sleep=lambda s: None)
        else:
            url = (
                PUBLIC_RPC
                if getattr(args, "rpc", "public") == "public"
                else env.get("GASREEF_RPC_URL") or PUBLIC_RPC
            )
            if args.record:
                recorder = transport = Recorder(transport)
            rpc = Rpc(url, max_rps=MAX_RPS, transport=transport)
        request["sponsor"] = request["sponsor"] or CHALLENGE_SPONSOR
        first, last = request["from_block"], request["to_block"]
        if (first is None) != (last is None):
            return _usage("--from-block and --to-block are used together")
        if first is not None and first > last:
            return _usage("--from-block is above --to-block")
        if first is None and not (request["txs"] or request["blocks"]):
            return _usage("select --from-block with --to-block, --tx or --blocks")
        report = audit(rpc, request["sponsor"], first, last, request["txs"], request["blocks"])
        if recorder:
            recorder.save(args.record, request)
    except (ReplayError, AuditError) as e:
        return _usage(str(e))
    except OSError as e:
        return _usage(f"cannot write the record: {type(e).__name__}")
    print(json.dumps(report, indent=2, sort_keys=True) if args.json else format_report(report))
    return 0 if report["all_matched"] else 1


def main(argv=None) -> int:
    from .cli import load_env  # imported here so that cli can import this module

    p = argparse.ArgumentParser(
        prog="python -m gasreef.audit_cli",
        description="Reconcile a sponsor vault with the receipts",
    )
    p.add_argument(
        "--rpc",
        choices=["public", "env"],
        default="public",
        help="public RPC, or GASREEF_RPC_URL from .env",
    )
    add_arguments(p)
    args = p.parse_args(argv)
    return run(args, load_env())


if __name__ == "__main__":
    sys.exit(main())
