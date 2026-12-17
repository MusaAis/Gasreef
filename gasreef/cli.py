"""Command line interface: doctor, preflight, size, explain, send."""

import argparse
import json
import pathlib
import re
import sys
import time

from eth_keys import keys

from . import audit_cli, watch_cli
from .abi import ALLOWANCE_OF_SELECTOR, Call, addr_word, parse_words
from .decide import Outcome, matches
from . import __version__
from .checks import pros9
from .explain import explain, format_explanation
from .networks import APP_RUN_SELECTOR, CHAIN_ID, PUBLIC_RPC, REFERENCE_APP, SPONSORS
from .preflight import build_context, estimate_gas, preflight, resolve_nonce
from .vault import DEFAULT_GAS_UNITS
from .gas import MEASURED, advise, recommend_gas, verify_samples
from .probe import find_gas_cap, probe_policy, run_data, summarize
from .rpc import Rpc, RpcError
from .tx import SponsoredTx, sign
from .challenge import policy_config, remaining_budget
from .networks import CHALLENGE_SPONSOR, CORE_SPONSOR, WARMUP_SPONSOR
from .runner import send_sponsored, snapshot, submit, wait_for_receipt
from .sizer import size as size_request
from .verify import default_scenarios, evaluate, extended_scenarios, sizing_scenarios
from . import proof as proofmod
from .events import approval_events
from .scan import scan
from .checkproof import check_run, format_report, replay_rpc, run_for_record
from .replay import ReplayError
from .decide import classify
import datetime


def sponsor_arg(value: str) -> str:
    """A known sponsor name or any 0x address; returns the address."""
    if value in SPONSORS:
        return SPONSORS[value]
    if re.fullmatch(r"0x[0-9a-fA-F]{40}", value):
        return value
    raise argparse.ArgumentTypeError(f"expected one of {', '.join(SPONSORS)} or a 0x address")


def address_arg(value: str) -> str:
    """A public 0x address (40 hex digits); anything else is rejected with exit code 2."""
    if re.fullmatch(r"0x[0-9a-fA-F]{40}", value):
        return value
    raise argparse.ArgumentTypeError(
        f"'{value}' is not an address: expected 0x followed by 40 hex digits"
    )


def has_policy_reads(sponsor: str) -> bool:
    """False for the two known sponsors without ChallengeSponsor-style views."""
    return sponsor.lower() not in (WARMUP_SPONSOR.lower(), CORE_SPONSOR.lower())


OK_EXIT, FAILED_EXIT, UNCONFIRMED_EXIT, UNDETERMINED_EXIT = 0, 2, 3, 4
TX_COMMANDS = ("preflight", "send", "size")  # these never exit with 1


def hex_bytes_arg(value: str) -> bytes:
    """0x followed by an even number of hex digits; returns the bytes."""
    if re.fullmatch(r"0x(?:[0-9a-fA-F]{2})*", value):
        return bytes.fromhex(value[2:])
    raise argparse.ArgumentTypeError(
        f"'{value}' is not hex data: expected 0x followed by an even number of hex digits"
    )


def exit_for(outcome: Outcome) -> int:
    """Predicted outcome to exit code: 0 sponsored success, 4 unknown, 2 every other outcome."""
    if outcome == Outcome.SPONSORED_OK:
        return OK_EXIT
    return UNDETERMINED_EXIT if outcome == Outcome.UNKNOWN else FAILED_EXIT


def print_checks(headline, checks):
    print(headline)
    for c in checks:
        print(f"  [{c['status']}] {c['id']}: {c['detail']}")
        if c["fix"]:
            print(f"         fix: {c['fix']}")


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
    return "n/a" if wei is None else f"{pros9(wei)} PROS"


def hexint(v):
    return int(v, 16) if isinstance(v, str) and v.startswith("0x") else None


def _calls(args, sender):
    if args.app_run is not None:
        return [
            Call(
                REFERENCE_APP,
                0,
                bytes.fromhex(APP_RUN_SELECTOR[2:]) + args.app_run.to_bytes(32, "big"),
            )
        ]
    to = args.to or sender
    data = bytes.fromhex(args.data[2:]) if args.data else b""
    return [Call(to, args.value, data)]


def _print_verdict_lines(outcome, reasons):
    print(f"outcome: {outcome.value}")
    for r in reasons:
        print(f"  - {r}")


def _print_verdict(v):
    _print_verdict_lines(v.outcome, v.reasons)
    if v.quota_charge:
        print(f"  quota charge: {phrs(v.quota_charge)}")


def cmd_doctor(args, env):
    rpc = make_rpc(args, env)
    t0 = time.time()
    cid = hexint(rpc.call("eth_chainId"))
    block = hexint(rpc.call("eth_blockNumber"))
    print(f"gasreef {__version__}")
    print(
        f"rpc: {args.rpc}   chainId: {cid}"
        f" {'(expected)' if cid == CHAIN_ID else '(UNEXPECTED, expected %d)' % CHAIN_ID}   block:"
        f" {block}   latency: {int((time.time() - t0) * 1000)} ms"
    )
    for label in ("DEV", "A", "B", "C"):
        _, addr = wallet(env, label)
        if not addr:
            continue
        proof = rpc.call("eth_getProof", [addr, [], "latest"])
        exists = proof.get("isExist") if isinstance(proof, dict) else None
        bal = hexint(proof.get("balance")) if isinstance(proof, dict) else None
        al = parse_words(
            rpc.call(
                "eth_call",
                [
                    {"to": SPONSORS["warmup"], "data": ALLOWANCE_OF_SELECTOR + addr_word(addr)},
                    "latest",
                ],
            )
        )
        print(
            f"wallet {label}: {addr}  exists={exists}  balance={phrs(bal)}  faucet"
            f" allowance={phrs(al[0]) if al else 'n/a'} (period {al[1] if len(al) > 1 else 'n/a'})"
        )
        if exists is False:
            print(
                "  note: this account does not exist on-chain yet; sponsored sends are refused with"
                " errcode 80004 until it is activated"
            )
    return 0


def _sender(args, env):
    """(key, sender). With --from the sender is a public address and no key is looked up."""
    if getattr(args, "from_addr", None):
        return None, args.from_addr
    label = args.key or "DEV"
    key, sender = wallet(env, label)
    if not key:
        print(f"GASREEF_KEY_{label} is not set in .env")
        return None
    return key, sender


def _setup_send(args, env, rpc):
    found = _sender(args, env)
    if not found:
        return None
    key, sender = found
    sponsor = args.sponsor
    nonce, _, _ = resolve_nonce(rpc, sender)  # the node's next nonce, counting unmined transactions
    calls = _calls(args, sender)
    payer_data = getattr(args, "payer_data", None) or b""
    ctx = build_context(sender, nonce, args.gas, args.max_fee, calls, payer_data=payer_data)
    if getattr(args, "auto_gas", False):
        cap = (
            policy_config(rpc, sponsor).get("max_gas_limit") if has_policy_reads(sponsor) else None
        )
        adv = advise(sponsor, estimate_gas(rpc, ctx, sponsor, cap), args.gas_margin, cap)
        args.gas = adv["gas_limit"]
        ctx = build_context(sender, nonce, args.gas, args.max_fee, calls, payer_data=payer_data)
        out = sys.stderr if getattr(args, "json", False) else sys.stdout
        print(
            f"auto gas: node estimate {adv['estimate']}, highest measured {adv['measured']} -> gas"
            f" limit {args.gas} ({args.gas_margin}x), reservation {phrs(args.gas * args.max_fee)}",
            file=out,
        )
    return key, sender, sponsor, ctx, calls


def cmd_preflight(args, env):
    rpc = make_rpc(args, env)
    setup = _setup_send(args, env, rpc)
    if not setup:
        return UNDETERMINED_EXIT
    _, sender, sponsor, ctx, calls = setup
    res = preflight(rpc, ctx, sponsor, nonce=ctx.nonce, gas_units=args.gas_units)
    f, v = res["facts"], res["verdict"]
    if args.json:
        print(
            json.dumps(
                {
                    "sender": sender,
                    "sponsor": sponsor,
                    "nonce": res["ctx"].nonce,
                    "facts": f.__dict__,
                    "outcome": v.outcome.value,
                    "reasons": v.reasons,
                    "headline": res["headline"],
                    "checks": res["checks"],
                },
                indent=2,
            )
        )
        return exit_for(v.outcome)
    print_checks(res["headline"], res["checks"])
    print(f"sender: {sender}   sponsor: {sponsor}   nonce: {res['ctx'].nonce}")
    print(f"outcome: {v.outcome.value}")
    return exit_for(v.outcome)


def _gwei(wei) -> str:
    return "n/a" if wei is None else f"{wei} wei ({wei / 1e9:g} gwei)"


def cmd_size(args, env):
    rpc = make_rpc(args, env)
    sender = args.from_addr
    call = _calls(args, sender)[0]
    sz = size_request(
        rpc,
        sender,
        args.sponsor,
        call,
        margin=args.gas_margin,
        gas=args.gas,
        max_fee=args.max_fee,
        payer_data=args.payer_data or None,
        gas_units=args.gas_units,
    )
    code = OK_EXIT if sz.ok else exit_for(sz.outcome)
    if args.json:
        print(json.dumps(sz.to_dict(), indent=2))
        return code
    print(f"sender: {sender}   sponsor: {args.sponsor}")
    if sz.ok:
        print("sized request:")
        print(f"  gas limit:       {sz.gas_limit}")
        print(f"  max fee per gas: {_gwei(sz.max_fee_per_gas)}")
        print(f"  reservation:     {phrs(sz.reservation_wei)}")
        print(
            f"  expected fee:    {phrs(sz.expected_fee_wei)}"
            + (
                f" ({sz.expected_gas} gas at the base fee)"
                if sz.expected_fee_wei is not None
                else " (base fee unknown)"
            )
        )
    else:
        print("no size recommended: the sponsor does not approve a sized request")
        print(f"  tried gas limit {sz.tried_gas_limit}, max fee per gas {_gwei(sz.tried_max_fee)}")
    print(
        f"at the current flags: gas limit {sz.current_gas}, max fee per gas"
        f" {_gwei(sz.current_max_fee)}, reservation {phrs(sz.current_reservation_wei)}"
    )
    print(f"sponsor decision: {sz.decision or 'willPay'}")
    _print_verdict_lines(sz.outcome, sz.reasons)
    for n in sz.notes:
        print(f"note: {n}")
    return code


def cmd_probe(args, env):
    rpc = make_rpc(args, env)
    accounts = {}
    for label in ("A", "B", "C", "DEV"):
        _, addr = wallet(env, label)
        if addr:
            accounts[label] = addr
    if args.key not in accounts:
        print(f"GASREEF_KEY_{args.key} is not set in .env")
        return 1
    sponsor = args.sponsor
    nonce, _, _ = resolve_nonce(rpc, accounts[args.key])
    print(f"probing sponsor {sponsor} with willPay (eth_call only, nothing sent)")
    rows = probe_policy(rpc, sponsor, args.key, accounts, nonce)
    for name, v, _ in rows:
        print(f"  {'APPROVE' if v == 1 else 'REJECT ' if v == 0 else 'ERROR  '}  {name}")
    lo, hi = find_gas_cap(
        rpc, sponsor, accounts[args.key], nonce, [Call(REFERENCE_APP, 0, run_data(1))], 10**9
    )
    if lo is None:
        print("gas cap search: even 100000 gas is rejected for the baseline call")
    elif hi is None:
        print(f"gas cap search: accepted up to at least {lo} gas")
    else:
        print(f"gas cap search: largest accepted ~{lo}, smallest rejected ~{hi}")
    print("findings:")
    for line in summarize(rows, (lo, hi)):
        print(f"  - {line}")
    return 0


def _accounts(env):
    acc = {}
    for label in ("A", "B", "C"):
        k, addr = wallet(env, label)
        if addr:
            acc[label] = addr
    return acc


def cmd_budget(args, env):
    rpc = make_rpc(args, env)
    acc = _accounts(env)
    cfg = policy_config(rpc, args.sponsor)
    print(f"sponsor {args.sponsor}")
    print(
        f"  paused={cfg['paused']}  allowed target={cfg['allowed_target']} "
        f" selector={cfg['allowed_selector']}  max gas limit={cfg['max_gas_limit']}"
    )
    print(
        f"  vault locked={phrs(cfg['vault_locked_wei'])}  gas-price"
        f" cap={cfg['vault_max_gas_price_wei']} wei  pending"
        f" exit={phrs(cfg['vault_pending_exit_wei'])}"
    )
    for label, addr in acc.items():
        b = remaining_budget(rpc, args.sponsor, addr)
        per = 150_000 * 10**9
        print(
            f"  {label} {addr}  budget {phrs(b)}  ="
            f" {('%d' % (b // per)) if b is not None else 'n/a'} calls at gas 150000 / 1 gwei"
        )
    return 0


def failed_checks(rec) -> list:
    return [k for k, ok in rec["checks"].items() if not ok]


def cmd_verify(args, env):
    rpc = make_rpc(args, env)
    if args.set != "default":
        return _cmd_verify_evidence_set(args, env, rpc)
    keysmap = {label: wallet(env, label)[0] for label in ("A", "B", "C")}
    acc = _accounts(env)
    if len(acc) < 3:
        print("GASREEF_KEY_A, GASREEF_KEY_B and GASREEF_KEY_C must be set in .env")
        return 1
    sponsor = CHALLENGE_SPONSOR
    cfg = policy_config(rpc, sponsor)
    max_fee = args.max_fee
    scenarios = [
        s for s in default_scenarios(args.gas) if not args.only or s.id in args.only.split(",")
    ]
    initial = snapshot(rpc, sponsor, acc)
    print(
        f"ChallengeSponsor {sponsor}: paused={cfg['paused']}, max gas limit {cfg['max_gas_limit']}"
    )
    print("initial budgets:", {name: phrs(v) for name, v in initial["budgets"].items()})
    results = []
    for sc in scenarios:
        sender = acc[sc.label]
        pre = snapshot(rpc, sponsor, acc)
        call = sc.call(acc)
        payer_data = sc.payer_data(acc)
        nonce, _, _ = resolve_nonce(rpc, sender)
        ctx = build_context(sender, nonce, sc.gas, max_fee, [call], 0, payer_data)
        pf = preflight(rpc, ctx, sponsor)
        v = pf["verdict"]
        want = {
            "decline": (Outcome.REJECTED_BY_SPONSOR, Outcome.REJECTED_PRE_INCLUSION),
            "revert_burn": (Outcome.APP_REVERT_QUOTA_BURNED,),
            "control": (Outcome.SPONSORED_OK,),
        }[sc.expect]
        plausible = v.outcome in want
        print(
            f"- {sc.id}: {sc.title}\n    predicted {v.outcome.value}"
            f" ({'as expected' if plausible else 'NOT the expected class'}):"
            f" {'; '.join(v.reasons)[:150]}"
        )
        rec = {
            "id": sc.id,
            "title": sc.title,
            "boundary": sc.boundary,
            "label": sc.label,
            "sender": sender,
            "expect": sc.expect,
            "gas": sc.gas,
            "max_fee": max_fee,
            "reservation_wei": sc.gas * max_fee,
            "payer_data": "0x" + payer_data.hex(),
            "call": {"to": call.to, "value": call.value, "data": "0x" + call.data.hex()},
            "predicted": v.outcome.value,
            "reasons": list(v.reasons),
            "pre": pre,
            "tx": {},
        }
        results.append((sc, rec, plausible))
        if not args.broadcast:
            continue
        if not plausible and not args.force:
            print(
                "    skipped: the prediction does not match the scenario's intent (use --force to"
                " send anyway)"
            )
            rec["skipped"] = True
            continue
        out = send_sponsored(rpc, keysmap[sc.label], sponsor, call, sc.gas, max_fee, payer_data)
        rec["tx"] = {
            "hash": out["hash"],
            "nonce": out["nonce"],
            "send_error": out["send_error"],
            "timeout": out["timeout"],
        }
        if out["send_error"]:
            e = out["send_error"]
            ver = classify({"send_error": e})
            exp = {"outcome": ver.outcome.value, "reasons": ver.reasons}
            approvals = []
            sender_delta = 0
            fee = None
        elif out["receipt"]:
            x = explain(rpc, out["hash"], sponsor)
            ver = x["verdict"]
            exp = {k: v2 for k, v2 in x.items() if k != "verdict"}
            exp["outcome"], exp["reasons"] = ver.outcome.value, ver.reasons
            approvals = approval_events(out["receipt"], sponsor)
            sender_delta = x.get("sender_delta_wei")
            fee = x.get("fee_wei")
        else:
            ver = None
            exp, approvals, sender_delta, fee = {"outcome": "INCONCLUSIVE_TIMEOUT"}, [], None, None
        post = snapshot(rpc, sponsor, acc)
        observed = exp["outcome"]
        rec.update(
            post=post,
            explain=exp,
            observed=observed,
            approvals=approvals,
            sender_delta_wei=sender_delta,
            reasons=list(exp.get("reasons", [])),
        )
        rec["prediction_matched"] = ver is not None and matches(v.outcome, ver.outcome)
        rec["checks"] = evaluate(
            sc.expect, sc.label, sc.gas, max_fee, pre, post, observed, approvals, sender_delta, fee
        )
        rec["passed"] = bool(rec["checks"]) and all(rec["checks"].values())
        print(
            f"    observed {observed}; prediction"
            f" {'matched' if rec['prediction_matched'] else 'DID NOT MATCH'}; checks"
            f" {'all passed' if rec['passed'] else 'FAILED ' + str(failed_checks(rec))}"
        )
        if not rec["passed"] and not args.force:
            print("    stopping: a check failed. Review the output before sending more.")
            break
    if not args.broadcast:
        print("dry run only. Add --broadcast to send the scenarios and write the evidence.")
        return 0
    done = [r for _, r, _ in results if r.get("observed")]
    if not done:
        return 1
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    import pathlib

    outdir = pathlib.Path(args.out)
    outdir.mkdir(parents=True, exist_ok=True)
    evfile = outdir / f"run-{stamp}.json"
    evidence = {
        "generated_at": stamp,
        "chain_id": CHAIN_ID,
        "sponsor": sponsor,
        "config": cfg,
        "accounts": acc,
        "initial": initial,
        "scenarios": done,
        "evidence_file": str(evfile),
    }
    evfile.write_text(json.dumps(evidence, indent=2, default=str))
    pathlib.Path(args.proof_md).write_text(proofmod.render(evidence))
    print(f"wrote {evfile} and {args.proof_md}")
    return 0 if all(r["passed"] for r in done) else 2


def _cmd_verify_evidence_set(args, env, rpc):
    accounts = _accounts(env)
    if "B" not in accounts:
        print("GASREEF_KEY_B must be set in .env")
        return 1
    sender = accounts["B"]
    sponsor = CHALLENGE_SPONSOR
    cfg = policy_config(rpc, sponsor)
    rows = []
    sizing_record = None

    def request(app_run, gas, max_fee):
        nonce, _, _ = resolve_nonce(rpc, sender)
        call = Call(REFERENCE_APP, 0, run_data(app_run))
        ctx = build_context(sender, nonce, gas, max_fee, [call])
        result = preflight(rpc, ctx, sponsor)
        return call, ctx, result["verdict"]

    if args.set == "sizing":
        call = Call(REFERENCE_APP, 0, run_data(1))
        sizing = size_request(
            rpc, sender, sponsor, call, gas=150_000, max_fee=args.max_fee
        )
        sizing_record = sizing.to_dict()
        if not sizing.ok or sizing.gas_limit is None or sizing.max_fee_per_gas is None:
            print(f"sizing set stopped: size returned {sizing.outcome.value}")
            print(json.dumps(sizing_record, indent=2))
            return 2
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        size_dir = pathlib.Path("proof") / "sizing"
        size_dir.mkdir(parents=True, exist_ok=True)
        size_file = size_dir / f"size-{stamp}.json"
        size_file.write_text(json.dumps(sizing_record, indent=2) + "\n")
        scenario_defs = sizing_scenarios()
        rows = [
            (scenario_defs[0].id, scenario_defs[0].app_run, 150_000, args.max_fee,
             Outcome(scenario_defs[0].prediction)),
            (scenario_defs[1].id, scenario_defs[1].app_run, sizing.gas_limit,
             sizing.max_fee_per_gas, Outcome(scenario_defs[1].prediction)),
        ]
        print(f"size output saved to {size_file}")
        print(json.dumps(sizing_record, indent=2))
    else:
        for scenario in extended_scenarios():
            fee = (
                (cfg.get("vault_max_gas_price_wei") or args.max_fee) + 1
                if scenario.fee_refusal
                else args.max_fee
            )
            if scenario.id == "extended-run-2":
                call = Call(REFERENCE_APP, 0, run_data(scenario.app_run))
                sized = size_request(rpc, sender, sponsor, call, max_fee=args.max_fee)
                gas = sized.gas_limit
                if gas is None:
                    print(f"{scenario.id}: sizing returned {sized.outcome.value}; stopping")
                    return 2
            elif scenario.gas is not None:
                gas = scenario.gas
            else:
                call = Call(REFERENCE_APP, 0, run_data(scenario.app_run))
                sized = size_request(rpc, sender, sponsor, call, max_fee=args.max_fee)
                gas = sized.gas_limit
                if gas is None:
                    print(f"{scenario.id}: sizing returned {sized.outcome.value}; stopping")
                    return 2
            rows.append((scenario.id, scenario.app_run, gas, fee, Outcome(scenario.prediction)))

    selected_ids = set(args.only.split(",")) if args.only else None
    if selected_ids is not None:
        rows = [row for row in rows if row[0] in selected_ids]
    if not rows:
        print("no scenarios selected")
        return 2
    plans = []
    for scenario_id, app_run, gas, fee, expected in rows:
        call, ctx, verdict = request(app_run, gas, fee)
        matched = matches(expected, verdict.outcome)
        plans.append((scenario_id, app_run, gas, fee, expected, call, ctx, verdict, matched))
        print(
            f"- {scenario_id}: predicted {verdict.outcome.value}; "
            f"expected {expected.value}; {'matches' if matched else 'MISMATCH'}"
        )
        if args.set == "extended" and not matched:
            print("extended set stopped before any send")
            return 2
        if args.set == "sizing" and not matched:
            print("sizing set stopped before any send")
            return 2

    if not args.broadcast:
        print("dry run only. Predictions ran before any send.")
        return 0

    print("worst-case quota reservation before first send:")
    for scenario_id, _app_run, gas, fee, *_ in plans:
        print(f"  {scenario_id}: {gas} x {fee} = {gas * fee} wei")

    keysmap = {label: wallet(env, label)[0] for label in ("B",)}
    if not keysmap["B"]:
        print("GASREEF_KEY_B must be set in .env")
        return 1
    initial = snapshot(rpc, sponsor, accounts)
    recorded = []
    mismatch = False
    for scenario_id, _app_run, gas, fee, expected, call, _ctx, predicted, _matched in plans:
        pre = snapshot(rpc, sponsor, accounts)
        out = send_sponsored(rpc, keysmap["B"], sponsor, call, gas, fee)
        tx_data = {
            "hash": out.get("hash"),
            "nonce": out.get("nonce"),
            "send_error": out.get("send_error"),
            "timeout": out.get("timeout"),
        }
        receipt = out.get("receipt")
        if out.get("send_error"):
            observed_verdict = classify({"send_error": out["send_error"]})
            explained = {"outcome": observed_verdict.outcome.value,
                         "reasons": observed_verdict.reasons}
            approvals, sender_delta = [], None
            gas_used, fee_wei, block_number = None, None, None
        elif receipt:
            detail = explain(rpc, out["hash"], sponsor)
            observed_verdict = detail["verdict"]
            explained = {key: value for key, value in detail.items() if key != "verdict"}
            explained["outcome"] = observed_verdict.outcome.value
            explained["reasons"] = observed_verdict.reasons
            approvals = approval_events(receipt, sponsor)
            sender_delta = detail.get("sender_delta_wei")
            gas_used, fee_wei = detail.get("gas_used"), detail.get("fee_wei")
            block_number = int(receipt["blockNumber"], 16)
        else:
            observed_verdict = None
            explained = {"outcome": "UNKNOWN", "reasons": ["no receipt yet"]}
            approvals, sender_delta = [], None
            gas_used, fee_wei, block_number = None, None, None
        post = snapshot(rpc, sponsor, accounts)
        item = {
            "id": scenario_id,
            "title": scenario_id,
            "label": "B",
            "sender": sender,
            "gas": gas,
            "max_fee": fee,
            "reservation_wei": gas * fee,
            "call": {"to": call.to, "value": call.value,
                     "data": "0x" + call.data.hex()},
            "payer_data": "0x",
            "predicted": predicted.outcome.value,
            "expected": expected.value,
            "observed": explained["outcome"],
            "tx": tx_data,
            "pre": pre,
            "post": post,
            "explain": explained,
            "approvals": approvals,
            "sender_delta_wei": sender_delta,
            "gas_used": gas_used,
            "fee_wei": fee_wei,
            "block": block_number,
            "prediction_matched": bool(
                observed_verdict and matches(predicted.outcome, observed_verdict.outcome)
            ),
        }
        recorded.append(item)
        if not item["prediction_matched"]:
            mismatch = True
            print(f"{scenario_id}: observed {item['observed']} differs from prediction")
            break
    if not recorded:
        return 1
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    outdir = pathlib.Path("proof") / args.set
    outdir.mkdir(parents=True, exist_ok=True)
    evidence_path = outdir / f"run-{stamp}.json"
    evidence = {
        "set": args.set,
        "generated_at": stamp,
        "chain_id": CHAIN_ID,
        "sponsor": sponsor,
        "config": cfg,
        "accounts": accounts,
        "initial": initial,
        "scenarios": recorded,
        "size": sizing_record,
        "selected_scenarios": [item["id"] for item in recorded],
    }
    if args.set == "sizing" and len(recorded) == 2:
        first, second = recorded
        ratio = (first["reservation_wei"] / second["reservation_wei"]
                 if second["reservation_wei"] else None)
        evidence["ratio"] = ratio
        second["ratio"] = ratio
    evidence_path.write_text(json.dumps(evidence, indent=2, default=str) + "\n")
    print(f"wrote {evidence_path}")
    return 2 if mismatch else 0


def cmd_check_proof(args, env):
    import glob

    runs = sorted(glob.glob("proof/run-*.json"))
    covered = run_for_record(runs, args.replay) if args.replay else None
    paths = args.files or ([covered] if covered else runs[-1:])
    if not paths:
        print("no proof file found (expected proof/run-*.json)")
        return 1
    worst = 0
    try:
        rpc = replay_rpc(args.replay) if args.replay else make_rpc(args, env)
        for p in paths:
            record = json.loads(pathlib.Path(p).read_text())
            rep = check_run(rpc, record, history=not args.no_history)
            print(json.dumps(rep, indent=2) if args.json else format_report(rep, p))
            if rep["failed"]:
                worst = 2
    except ReplayError as e:
        print(f"check-proof: {e}", file=sys.stderr)
        return 2
    return worst


def cmd_gas(args, env):
    rpc = None if args.no_verify else make_rpc(args, env)
    bad = 0
    for sponsor, (kind, samples) in MEASURED.items():
        top = max(g for _, g in samples)
        rec = recommend_gas(top, args.margin)
        print(
            f"{kind}  {sponsor}\n  highest measured gas used {top}; {args.margin}x = {rec} gas;"
            f" reservation at 1 gwei {phrs(rec * 10**9)}"
        )
        if rpc:
            for h, want, got, status in verify_samples(rpc, samples):
                print(f"  {status:4}  {h}  recorded {want}, chain {got}")
                bad += status == "FAIL"
    return 2 if bad else 0


def cmd_scan(args, env):
    secrets = [v for k, v in env.items() if k.startswith("GASREEF_KEY_") and v]
    n, hits = scan(".", secrets)
    if hits:
        for path, why in hits:
            print(f"FOUND  {path}: {why}")
        return 2
    print(
        f"no secrets found in {n} files (checked for {len(secrets)} configured keys and key-like"
        " assignments)"
    )
    return 0


def cmd_explain(args, env):
    rpc = make_rpc(args, env)
    sponsor = args.sponsor
    out = explain(rpc, args.hash, sponsor)
    if args.json:
        out = {
            k: (
                v
                if k != "verdict"
                else {
                    "outcome": v.outcome.value,
                    "reasons": v.reasons,
                    "quota_charge": v.quota_charge,
                }
            )
            for k, v in out.items()
        }
        print(json.dumps(out, indent=2))
        return 1 if "error" in out else 0
    print(format_explanation(out))
    return 1 if "error" in out else 0


def cmd_send(args, env):
    rpc = make_rpc(args, env)
    setup = _setup_send(args, env, rpc)
    if not setup:
        return UNDETERMINED_EXIT
    key, sender, sponsor, ctx, calls = setup
    res = preflight(rpc, ctx, sponsor, nonce=ctx.nonce, gas_units=args.gas_units)
    ctx = res["ctx"]  # the values that were checked are the values that are signed
    print(f"sender {sender}  sponsor {args.sponsor}  nonce {ctx.nonce}")
    print("preflight:")
    print_checks(res["headline"], res["checks"])
    print(f"outcome: {res['verdict'].outcome.value}")
    predicted = res["verdict"].outcome
    if predicted != Outcome.SPONSORED_OK and (predicted == Outcome.UNKNOWN or not args.force):
        note = (
            "--force never overrides an unknown result"
            if predicted == Outcome.UNKNOWN
            else "Use --force to send anyway"
        )
        print(f"not sent: preflight does not predict a sponsored success. {note}.")
        return exit_for(predicted)
    if not args.yes:
        print("dry run only. Add --yes to broadcast ONE transaction.")
        return exit_for(predicted)
    c = calls[0]
    tx = SponsoredTx(
        CHAIN_ID,
        ctx.nonce,
        0,
        args.max_fee,
        args.gas,
        c.to,
        c.value,
        c.data,
        sponsor,
        ctx.payer_data,
    )
    signed = sign(tx, key)
    print(f"sending type 0x53, hash {signed.hash}")
    observed = None
    err = submit(rpc, signed)
    if err:
        observed = classify({"send_error": err})
        print(f"node refused the transaction: {err['message']}")
    if observed is None:
        unconfirmed = (
            "no confirmed receipt yet. Do not resend; check later with: gasreef explain"
            f" {signed.hash} --sponsor {sponsor}"
        )
        if not wait_for_receipt(rpc, signed.hash, 60):
            print(unconfirmed)
            return UNCONFIRMED_EXIT
        try:
            out = explain(rpc, signed.hash, sponsor)
        except RpcError:
            out = {}
        if "verdict" not in out:
            print(unconfirmed)
            return UNCONFIRMED_EXIT
        observed = out["verdict"]
        print(
            f"observed: status {out.get('status')}  gas used {out.get('gas_used')}  payer"
            f" {out.get('payer')}"
        )
        if out.get("quota"):
            print(
                f"quota charged {phrs(out['quota']['charged'])}, remaining"
                f" {phrs(out['quota']['remaining'])}"
            )
        print(
            f"sender balance before/after: {phrs(out.get('sender_balance_before'))} ->"
            f" {phrs(out.get('sender_balance_after'))}"
        )
    print("observed outcome:")
    _print_verdict(observed)
    print(
        f"prediction {'matched' if matches(predicted, observed.outcome) else 'DID NOT MATCH'}:"
        f" predicted {predicted.value}, observed {observed.outcome.value}"
    )
    return exit_for(observed.outcome)  # 0 only for an observed sponsored success


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="gasreef",
        description="Preflight, explain and verify Pharos native sponsored transactions",
    )
    p.add_argument(
        "--rpc",
        choices=["public", "env"],
        default="public",
        help="public RPC, or GASREEF_RPC_URL from .env",
    )
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    def tx_args(sp, who="key", sizing=False):
        """who: "key" (--key only), "either" (--key or --from, exclusive), "from" (--from)."""
        if who == "key":
            sp.add_argument(
                "--key",
                choices=["DEV", "A", "B", "C"],
                default=None,
                help="wallet label in .env (default DEV)",
            )
        elif who == "either":
            g = sp.add_mutually_exclusive_group()
            g.add_argument(
                "--key",
                choices=["DEV", "A", "B", "C"],
                default=None,
                help="wallet label in .env (default DEV)",
            )
            g.add_argument(
                "--from",
                dest="from_addr",
                type=address_arg,
                metavar="ADDRESS",
                help="public sender address; no key is read",
            )
        else:
            sp.add_argument(
                "--from",
                dest="from_addr",
                type=address_arg,
                metavar="ADDRESS",
                required=True,
                help="public sender address; no key is read",
            )
        sp.add_argument(
            "--sponsor",
            type=sponsor_arg,
            default="warmup",
            help="warmup, core, challenge or a 0x address",
        )
        sp.add_argument("--to", help="target address (default: the sender, a self-send)")
        sp.add_argument("--data", help="call data as 0x hex")
        sp.add_argument("--value", type=int, default=0)
        sp.add_argument(
            "--app-run", type=int, help="call the reference app's run(uint256) with this value"
        )
        sp.add_argument("--gas", type=int, default=100000)
        sp.add_argument("--max-fee", type=int, default=10**9)
        if not sizing:
            sp.add_argument(
                "--auto-gas",
                action="store_true",
                help="set the gas limit from the node estimate and measured gas for this sponsor",
            )
        sp.add_argument("--gas-margin", type=float, default=1.2)
        if who != "key" or sizing is False:
            sp.add_argument(
                "--payer-data",
                type=hex_bytes_arg,
                default=b"",
                metavar="0x...",
                help="payerData bytes: simulated, sized and signed as given",
            )
            sp.add_argument(
                "--gas-units",
                type=int,
                default=DEFAULT_GAS_UNITS,
                help="gas units for the vault water-level estimate",
            )

    sub.add_parser("doctor", help="check the RPC, wallets and activation")
    sp = sub.add_parser("preflight", help="predict the outcome without sending")
    tx_args(sp, "either")
    sp.add_argument("--json", action="store_true")
    szp = sub.add_parser("size", help="size the gas limit and fee cap for one call; sends nothing")
    tx_args(szp, "from", sizing=True)
    szp.set_defaults(sponsor=CHALLENGE_SPONSOR)
    szp.add_argument("--json", action="store_true")
    spr = sub.add_parser(
        "probe", help="ask a sponsor's willPay about many request variants (no quota used)"
    )
    spr.add_argument("--key", choices=["DEV", "A", "B", "C"], default="A")
    spr.add_argument(
        "--sponsor",
        type=sponsor_arg,
        default="core",
        help="warmup, core, challenge or a 0x address",
    )
    sub.add_parser("scan", help="check that no private key is in the repository files")
    sbg = sub.add_parser(
        "budget", help="read a ChallengeSponsor-compatible policy and the A/B/C budgets"
    )
    sbg.add_argument("--sponsor", type=sponsor_arg, default="challenge")
    sv = sub.add_parser(
        "verify",
        help="run the boundary scenarios against the ChallengeSponsor (dry run unless --broadcast)",
    )
    sv.add_argument("--broadcast", action="store_true")
    sv.add_argument("--set", choices=("default", "sizing", "extended"), default="default")
    sv.add_argument("--only", help="comma-separated scenario ids")
    sv.add_argument("--gas", type=int, default=150000)
    sv.add_argument("--max-fee", type=int, default=10**9)
    sv.add_argument("--force", action="store_true")
    sv.add_argument("--out", default="proof")
    sv.add_argument("--proof-md", default="SUBMISSION_PROOF.md")
    watch_cli.register(sub)
    sg = sub.add_parser(
        "gas",
        help=(
            "show the measured gas used per sponsor and the recommended limit; re-reads the"
            " receipts"
        ),
    )
    sg.add_argument("--margin", type=float, default=1.2)
    sg.add_argument(
        "--no-verify", action="store_true", help="do not re-read the receipts from the chain"
    )
    sc = sub.add_parser(
        "check-proof", help="re-verify a recorded run from chain data (no keys, sends nothing)"
    )
    sc.add_argument("--replay", metavar="DIR", help="answer only from the record in DIR")
    sc.add_argument("files", nargs="*", help="proof/run-*.json (default: the latest)")
    sc.add_argument(
        "--no-history", action="store_true", help="skip checks that need past-block state"
    )
    sc.add_argument("--json", action="store_true")
    se = sub.add_parser(
        "explain", help="explain a transaction: who paid and what quota was charged"
    )
    se.add_argument("hash")
    se.add_argument("--sponsor", type=sponsor_arg)
    se.add_argument("--json", action="store_true")
    ss = sub.add_parser("send", help="preflight, then send ONE sponsored transaction")
    tx_args(ss)
    ss.add_argument("--yes", action="store_true", help="actually broadcast")
    ss.add_argument("--force", action="store_true", help="send even if preflight predicts failure")

    audit_cli.register(sub)

    args = p.parse_args(argv)
    env = load_env()
    try:
        return {
            "doctor": cmd_doctor,
            "preflight": cmd_preflight,
            "size": cmd_size,
            "probe": cmd_probe,
            "budget": cmd_budget,
            "scan": cmd_scan,
            "check-proof": cmd_check_proof,
            "gas": cmd_gas,
            "watch": watch_cli.run,
            "verify": cmd_verify,
            "explain": cmd_explain,
            "send": cmd_send,
            "audit": audit_cli.run,
        }[args.cmd](args, env)
    except RpcError as e:
        print(f"RPC error: {e}")
        return UNDETERMINED_EXIT if args.cmd in TX_COMMANDS else 1


if __name__ == "__main__":
    sys.exit(main())
