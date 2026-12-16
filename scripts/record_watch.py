#!/usr/bin/env .venv/bin/python
"""Record pinned read-only watch reports and verify them offline."""

import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gasreef.cli import load_env, make_rpc  # noqa: E402
from gasreef.networks import SPONSORS  # noqa: E402
from gasreef.replay import Recorder, Replayer, ReplayError, no_network  # noqa: E402
from gasreef.rpc import Rpc, RpcError  # noqa: E402
from gasreef.watch import collect, evaluate  # noqa: E402


def record_watch(
    rpc: Rpc,
    sponsor: str,
    accounts: dict,
    block: int,
    window: int = 5000,
    gas: int = 150000,
    gas_price: int = 10**9,
) -> dict:
    report = collect(rpc, sponsor, accounts, window, gas, gas_price, block=block)
    result = evaluate(report)
    report["status"] = result.status
    report["watch"] = result.to_dict()
    return report


def _rpc_error_text(rpc: Rpc) -> str:
    try:
        return str(int(rpc.call("eth_blockNumber"), 16))
    except (RpcError, TypeError, ValueError) as error:
        raise RuntimeError(f"cannot read the head block ({type(error).__name__})") from None


def main(argv=None, transport=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rpc", choices=["public", "env"], default="public")
    parser.add_argument("--out", default=str(ROOT / "proof" / "watch"))
    parser.add_argument("--block", type=int)
    args = parser.parse_args(argv)
    env = load_env() if transport is None else {}
    source = (
        Rpc("http://fake", max_rps=10**9, transport=transport, sleep=lambda _s: None)
        if transport is not None
        else make_rpc(argparse.Namespace(rpc=args.rpc), env)
    )
    try:
        block = args.block if args.block is not None else int(_rpc_error_text(source))
        if block < 0:
            raise RuntimeError("block must be non-negative")
    except RuntimeError as error:
        print(f"record-watch: {error}", file=sys.stderr)
        return 2

    out = pathlib.Path(args.out)
    for kind, sponsor in SPONSORS.items():
        recorder = Recorder(transport)
        rpc = Rpc(source.url, max_rps=10**9, transport=recorder, sleep=lambda _s: None)
        try:
            report = record_watch(rpc, sponsor, {}, block)
            recorder.save(out / kind, {
                "kind": "watch",
                "sponsor": kind,
                "block": block,
            })
            with no_network():
                replay_rpc = Rpc(
                    "replay",
                    max_rps=10**9,
                    transport=Replayer(out / kind),
                    sleep=lambda _s: None,
                )
                replay = record_watch(replay_rpc, sponsor, {}, block)
        except (OSError, RpcError, ReplayError, ValueError, TypeError, KeyError) as error:
            print(f"record-watch: {kind} failed ({type(error).__name__})", file=sys.stderr)
            return 2
        live_text = json.dumps(report, sort_keys=True, separators=(",", ":"))
        replay_text = json.dumps(replay, sort_keys=True, separators=(",", ":"))
        if live_text != replay_text:
            print(f"record-watch: replay differs for {kind}", file=sys.stderr)
            return 2
        (out / kind / "report.json").write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n"
        )
    print(f"recorded watch reports at block {block}; offline replay matches")
    return 0


if __name__ == "__main__":
    sys.exit(main())
