"""Command line interface: doctor, preflight, explain, send."""
import argparse
import json
import pathlib
import sys
import time

from eth_keys import keys

from . import __version__
from .abi import ALLOWANCE_OF_SELECTOR, Call, addr_word, parse_words
from .decide import Outcome, matches
from .explain import explain
from .networks import APP_RUN_SELECTOR, CHAIN_ID, PUBLIC_RPC, REFERENCE_APP, SPONSORS
from .preflight import build_context, preflight
from .rpc import Rpc, RpcError
from .tx import SponsoredTx, sign


def load_env(path=".env") -> dict:
    env = {}
    p = pathlib.Path(path)
    if p.exists():
        for line in p.read_text().splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def wallet(env: dict, label: str):
    k = env.get(f"GASREEF_KEY_{label}", "")
    if not k:
        return None, None
    pk = keys.PrivateKey(bytes.fromhex(k.removeprefix("0x")))
    return k, pk.public_key.to_checksum_address()


def make_rpc(args, env) -> Rpc:
    url = PUBLIC_RPC if args.rpc == "public" else env.get("GASREEF_RPC_URL") or PUBLIC_RPC
    return Rpc(url)


def phrs(wei) -> str:
    return "n/a" if wei is None else f"{wei / 1e18:.9f} PHRS"


def hexint(v):
    return int(v, 16) if isinstance(v, str) and v.startswith("0x") else None


def _calls(args, sender):
    if args.app_run is not None:
        return [Call(REFERENCE_APP, 0, bytes.fromhex(APP_RUN_SELECTOR[2:]) + args.app_run.to_bytes(32, "big"))]
    to = args.to or sender
    data = bytes.fromhex(args.data[2:]) if args.data else b""
    return [Call(to, args.value, data)]


def _print_verdict(v):
    print(f"outcome: {v.outcome.value}")
    for r in v.reasons:
        print(f"  - {r}")
    if v.quota_charge:
        print(f"  quota charge: {phrs(v.quota_charge)}")


def cmd_doctor(args, env):
    rpc = make_rpc(args, env)
    t0 = time.time()
    cid = hexint(rpc.call("eth_chainId"))
    block = hexint(rpc.call("eth_blockNumber"))
    print(f"gasreef {__version__}")
    print(f"rpc: {args.rpc}   chainId: {cid} {'(expected)' if cid == CHAIN_ID else '(UNEXPECTED, expected %d)' % CHAIN_ID}   block: {block}   latency: {int((time.time() - t0) * 1000)} ms")
    for label in ("DEV", "A", "B", "C"):
        _, addr = wallet(env, label)
        if not addr:
            continue
        proof = rpc.call("eth_getProof", [addr, [], "latest"])
        exists = proof.get("isExist") if isinstance(proof, dict) else None
        bal = hexint(proof.get("balance")) if isinstance(proof, dict) else None
        al = parse_words(rpc.call("eth_call", [{"to": SPONSORS["warmup"], "data": ALLOWANCE_OF_SELECTOR + addr_word(addr)}, "latest"]))
        print(f"wallet {label}: {addr}  exists={exists}  balance={phrs(bal)}  faucet allowance={phrs(al[0]) if al else 'n/a'} (period {al[1] if len(al) > 1 else 'n/a'})")
        if exists is False:
            print("  note: this account does not exist on-chain yet; sponsored sends are refused with errcode 80004 until it is activated")
    return 0


def _setup_send(args, env, rpc):
    key, sender = wallet(env, args.key)
    if not key:
        print(f"GASREEF_KEY_{args.key} is not set in .env")
        return None
    sponsor = SPONSORS[args.sponsor]
    nonce = hexint(rpc.call("eth_getTransactionCount", [sender, "latest"])) or 0
    calls = _calls(args, sender)
    ctx = build_context(sender, nonce, args.gas, args.max_fee, calls)
    return key, sender, sponsor, ctx, calls


def cmd_preflight(args, env):
    rpc = make_rpc(args, env)
    setup = _setup_send(args, env, rpc)
    if not setup:
        return 1
    _, sender, sponsor, ctx, calls = setup
    res = preflight(rpc, ctx, sponsor)
    f = res["facts"]
    if args.json:
        print(json.dumps({"sender": sender, "sponsor": sponsor, "facts": f.__dict__, "outcome": res["verdict"].outcome.value, "reasons": res["verdict"].reasons}, indent=2))
        return 0
    print(f"sender: {sender}   sponsor: {args.sponsor} ({sponsor})")
    print(f"facts: account exists={f.account_exists}  willPay={f.willpay}  allowance remaining={phrs(f.allowance_remaining)}  app call reverts={f.app_call_reverts}")
    _print_verdict(res["verdict"])
    return 0


def cmd_explain(args, env):
    rpc = make_rpc(args, env)
    sponsor = SPONSORS.get(args.sponsor) if args.sponsor else None
    out = explain(rpc, args.hash, sponsor)
    if args.json:
        out = {k: (v if k != "verdict" else {"outcome": v.outcome.value, "reasons": v.reasons, "quota_charge": v.quota_charge}) for k, v in out.items()}
        print(json.dumps(out, indent=2))
        return 0
    if "error" in out:
        print(out["error"])
        return 1
    print(f"tx {out['hash']}  type {out['type']}  from {out['from']}")
    if "status" in out:
        print(f"status {out['status']}   payer {out.get('payer')}")
        print(f"gas limit {out['gas_limit']}   gas used {out['gas_used']}   fee by gas used x price: {phrs(out['fee_wei'])}")
        q = out.get("quota")
        if q:
            print(f"sponsor quota: charged {phrs(q['charged'])}, remaining {phrs(q['remaining'])} (period {q['period']})")
            print(f"charge equals gas limit x maxFeePerGas: {out.get('charge_equals_gas_limit_x_max_fee')}")
        print(f"sender balance before/after: {phrs(out.get('sender_balance_before'))} -> {phrs(out.get('sender_balance_after'))}")
    _print_verdict(out["verdict"])
    return 0


def cmd_send(args, env):
    rpc = make_rpc(args, env)
    setup = _setup_send(args, env, rpc)
    if not setup:
        return 1
    key, sender, sponsor, ctx, calls = setup
    res = preflight(rpc, ctx, sponsor)
    print(f"sender {sender}  sponsor {args.sponsor}  nonce {ctx.nonce}")
    print("preflight:")
    _print_verdict(res["verdict"])
    predicted = res["verdict"].outcome
    if predicted != Outcome.SPONSORED_OK and not args.force:
        print("not sent: preflight does not predict a sponsored success. Use --force to send anyway.")
        return 2
    if not args.yes:
        print("dry run only. Add --yes to broadcast ONE transaction.")
        return 0
    c = calls[0]
    tx = SponsoredTx(CHAIN_ID, ctx.nonce, 0, args.max_fee, args.gas, c.to, c.value, c.data, sponsor)
    signed = sign(tx, key)
    print(f"sending type 0x53, hash {signed.hash}")
    observed = None
    try:
        rpc.call("eth_sendRawTransaction", ["0x" + signed.raw.hex()])
    except RpcError as e:
        from .decide import classify
        observed = classify({"send_error": {"errcode": e.errcode, "errname": e.errname, "message": e.message}})
        print(f"node refused the transaction: {e}")
    if observed is None:
        for _ in range(40):
            time.sleep(1.5)
            if rpc.call("eth_getTransactionReceipt", [signed.hash]):
                break
        out = explain(rpc, signed.hash, sponsor)
        observed = out["verdict"]
        print(f"observed: status {out.get('status')}  gas used {out.get('gas_used')}  payer {out.get('payer')}")
        if out.get("quota"):
            print(f"quota charged {phrs(out['quota']['charged'])}, remaining {phrs(out['quota']['remaining'])}")
        print(f"sender balance before/after: {phrs(out.get('sender_balance_before'))} -> {phrs(out.get('sender_balance_after'))}")
    print("observed outcome:")
    _print_verdict(observed)
    print(f"prediction {'matched' if matches(predicted, observed.outcome) else 'DID NOT MATCH'}: predicted {predicted.value}, observed {observed.outcome.value}")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="gasreef", description="Preflight, explain and verify Pharos native sponsored transactions")
    p.add_argument("--rpc", choices=["public", "env"], default="public", help="public RPC, or GASREEF_RPC_URL from .env")
    sub = p.add_subparsers(dest="cmd", required=True)

    def tx_args(sp):
        sp.add_argument("--key", choices=["DEV", "A", "B", "C"], default="DEV")
        sp.add_argument("--sponsor", choices=list(SPONSORS), default="warmup")
        sp.add_argument("--to", help="target address (default: the sender, a self-send)")
        sp.add_argument("--data", help="call data as 0x hex")
        sp.add_argument("--value", type=int, default=0)
        sp.add_argument("--app-run", type=int, help="call the reference app's run(uint256) with this value")
        sp.add_argument("--gas", type=int, default=100000)
        sp.add_argument("--max-fee", type=int, default=10**9)

    sub.add_parser("doctor", help="check the RPC, wallets and activation")
    sp = sub.add_parser("preflight", help="predict the outcome without sending")
    tx_args(sp)
    sp.add_argument("--json", action="store_true")
    se = sub.add_parser("explain", help="explain a transaction: who paid and what quota was charged")
    se.add_argument("hash")
    se.add_argument("--sponsor", choices=list(SPONSORS))
    se.add_argument("--json", action="store_true")
    ss = sub.add_parser("send", help="preflight, then send ONE sponsored transaction")
    tx_args(ss)
    ss.add_argument("--yes", action="store_true", help="actually broadcast")
    ss.add_argument("--force", action="store_true", help="send even if preflight predicts failure")

    args = p.parse_args(argv)
    env = load_env()
    try:
        return {"doctor": cmd_doctor, "preflight": cmd_preflight, "explain": cmd_explain, "send": cmd_send}[args.cmd](args, env)
    except RpcError as e:
        print(f"RPC error: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
