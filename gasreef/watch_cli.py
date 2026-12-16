"""The `watch` command: vault status, account budgets, burn rate. Read-only.

Runs as a subcommand added with `register(subparsers)`. Exit codes:
0 OK, 2 WARN, 3 BLOCKED, 4 the vault could not be read.
"""
import argparse
import json
import re
import sys
from typing import Dict, Optional

from eth_keys import keys

from .gas import advise
from .networks import PUBLIC_RPC, SPONSORS
from .rpc import Rpc, RpcError
from .vault import DEFAULT_GAS_UNITS
from .watch import collect, evaluate, format_report, format_status
from .replay import ReplayError, Replayer

EXIT_UNREADABLE = 4


def _sponsor(value: str) -> str:
    if value in SPONSORS:
        return SPONSORS[value]
    if re.fullmatch(r"0x[0-9a-fA-F]{40}", value):
        return value
    raise argparse.ArgumentTypeError(f"expected one of {', '.join(SPONSORS)} or a 0x address")


def _gas_units(value: str) -> int:
    if not value.isdigit() or int(value) < 1:
        raise argparse.ArgumentTypeError("expected a whole number of gas units, 1 or more")
    return int(value)


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--sponsor", type=_sponsor, default=SPONSORS["challenge"],
                   help="a ChallengeSponsor-compatible sponsor")
    p.add_argument("--window", type=int, default=5000, help="blocks to look back")
    p.add_argument("--gas", type=int,
                   help="gas limit per call used for 'calls left' (default: the advised limit)")
    p.add_argument("--max-fee", type=int, default=10**9)
    p.add_argument("--account", action="append", help="extra address to watch (repeatable)")
    p.add_argument("--min-calls", type=int, default=10,
                   help="warn when an account has fewer calls left")
    p.add_argument("--min-vault", type=float, default=None,
                   help="optional extra floor: warn when the vault holds fewer PROS")
    p.add_argument("--gas-units", type=_gas_units, default=DEFAULT_GAS_UNITS,
                   help=f"gas units behind the water-level estimate (default {DEFAULT_GAS_UNITS})")
    p.add_argument("--alert-empty", action="store_true", help=argparse.SUPPRESS)  # now the default
    p.add_argument("--allow-empty", action="append", metavar="LABEL",
                   help="account expected to have no budget (repeatable)")
    p.add_argument("--json", action="store_true")
    p.add_argument("--interval", type=float, default=None,
                   help="repeat the read-only watch report at this interval in seconds")
    p.add_argument("--block", type=int, help="pin all report reads to this block number")
    p.add_argument("--replay", metavar="DIR", help="answer all reads from a recorded run")


def register(subparsers) -> argparse.ArgumentParser:
    p = subparsers.add_parser(
        "watch",
        help="pool monitor: vault status, budgets, burn rate (exit 0 OK, 2 WARN, 3 BLOCKED)")
    add_arguments(p)
    return p


def _accounts(env: dict) -> Dict[str, str]:
    """Public addresses of the wallets A, B and C in the environment. No key is printed."""
    out: Dict[str, str] = {}
    for label in ("A", "B", "C"):
        k = env.get(f"GASREEF_KEY_{label}", "")
        if k:
            try:
                key = keys.PrivateKey(bytes.fromhex(k.removeprefix("0x")))
            except ValueError:
                raise ValueError(f"GASREEF_KEY_{label} is not a valid private key") from None
            out[label] = str(key.public_key.to_checksum_address())
    return out


def _fail(message: str) -> int:
    print(f"watch: {message}", file=sys.stderr)
    return EXIT_UNREADABLE


def run(args, env, transport=None) -> int:
    """`transport` replaces the network in tests."""
    try:
        acc = _accounts(env)
    except ValueError as e:
        return _fail(str(e))
    for i, a in enumerate(args.account or [], 1):
        acc[f"X{i}"] = a
    rpc: Optional[Rpc] = None
    if transport is not None:
        rpc = Rpc(PUBLIC_RPC, max_rps=10**9, transport=transport, sleep=lambda s: None)
    else:
        from .cli import make_rpc  # imported here so that cli can import this module
        if args.replay:
            rpc = Rpc(
                "replay",
                max_rps=10**9,
                transport=Replayer(args.replay),
                sleep=lambda s: None,
            )
        else:
            rpc = make_rpc(args, env)
    try:
        gas = args.gas or advise(args.sponsor, None)["gas_limit"]
        rep = collect(rpc, args.sponsor, acc, args.window, gas, args.max_fee, block=args.block)
    except (RpcError, ReplayError, ValueError, KeyError, TypeError) as e:
        return _fail(f"the report could not be read ({type(e).__name__})")
    if rep.get("block_read_failed"):
        return _fail("the report could not be read (RPC error)")
    floor = None if args.min_vault is None else int(args.min_vault * 10**18)
    result = evaluate(rep, min_vault_wei=floor, gas_units=args.gas_units, min_calls=args.min_calls,
                      alert_empty=True, allow_empty=tuple(args.allow_empty or ()))
    rep["alerts"] = result.alerts
    rep["status"] = result.status
    rep["watch"] = result.to_dict()
    rep["watch"]["gas_units"] = args.gas_units
    if args.json:
        print(json.dumps(rep, indent=2))
    else:
        print(format_report(rep))
        print(format_status(result))
        for line in result.alerts:
            print(f"ALERT: {line}")
    return result.exit_code


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m gasreef.watch_cli",
                                description="Pool monitor for a sponsor vault")
    p.add_argument("--rpc", choices=["public", "env"], default="public",
                   help="public RPC, or GASREEF_RPC_URL from .env")
    add_arguments(p)
    args = p.parse_args(argv)
    from .cli import load_env
    return run(args, load_env())


if __name__ == "__main__":
    sys.exit(main())
