#!/usr/bin/env python3
"""Compare fixed and Gasreef auto-sized sponsored reservations for reference-app run(1)."""

import argparse
import datetime
import json
import pathlib
import sys
import tempfile
from types import SimpleNamespace
from typing import Dict, List, Optional, Tuple

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gasreef import cli  # noqa: E402
from gasreef.abi import Call  # noqa: E402
from gasreef.challenge import remaining_budget  # noqa: E402
from gasreef.decide import Outcome  # noqa: E402
from gasreef.events import approval_events  # noqa: E402
from gasreef.explain import explain  # noqa: E402
from gasreef.networks import CHAIN_ID, CHALLENGE_SPONSOR, REFERENCE_APP  # noqa: E402
from gasreef.preflight import build_context, preflight, resolve_nonce  # noqa: E402
from gasreef.probe import run_data  # noqa: E402
from gasreef.runner import send_sponsored  # noqa: E402
from gasreef.rpc import RpcError  # noqa: E402

FORMAT_VERSION = 1
FIXED_GAS = 150_000
MAX_FEE = 10**9
GWEI = 10**9
MAX_PAIRS = 5
WAIT_SECONDS = 90
EXPECTED_OUTCOME = Outcome.SPONSORED_OK
MODES = ("fixed", "sized")


class SizingRunError(Exception):
    """A read, preflight, or transaction outcome prevented a safe comparison."""


def _call() -> Call:
    return Call(REFERENCE_APP, 0, run_data(1))


def _auto_gas(rpc, sender: str) -> int:
    """Use the same helper and defaults as `gasreef send --auto-gas`."""
    args = SimpleNamespace(
        rpc="public",
        from_addr=sender,
        key=None,
        sponsor=CHALLENGE_SPONSOR,
        gas=FIXED_GAS,
        max_fee=MAX_FEE,
        gas_margin=1.2,
        gas_units=cli.DEFAULT_GAS_UNITS,
        payer_data=b"",
        auto_gas=True,
        app_run=1,
        to=None,
        data=None,
        value=0,
    )
    setup = cli._setup_send(args, {}, rpc)
    if not setup:
        raise SizingRunError("Gasreef could not prepare the auto-sized request")
    return args.gas


def build_plan(rpc, sender: str, pairs: int) -> List[dict]:
    """Construct the alternating order and both requests without loading a key or sending."""
    sized_gas = _auto_gas(rpc, sender)
    plan = []
    for pair in range(1, pairs + 1):
        order = MODES if pair % 2 else tuple(reversed(MODES))
        for mode in order:
            gas = FIXED_GAS if mode == "fixed" else sized_gas
            plan.append(
                {
                    "pair": pair,
                    "mode": mode,
                    "gas_limit": gas,
                    "max_fee_per_gas": MAX_FEE,
                    "requested_reservation_wei": gas * MAX_FEE,
                    "call": _call(),
                }
            )
    return plan


def _block_number(rpc) -> int:
    try:
        raw = rpc.call("eth_blockNumber")
        if not isinstance(raw, str) or not raw.startswith("0x"):
            raise ValueError("unusable block number")
        return int(raw, 16)
    except (RpcError, TypeError, ValueError) as error:
        raise SizingRunError(f"block number could not be read ({type(error).__name__})") from None


def _budget_at(rpc, block: int, sender: str) -> int:
    try:
        amount = remaining_budget(rpc, CHALLENGE_SPONSOR, sender, hex(block))
    except RpcError as error:
        raise SizingRunError(f"sponsor budget read failed ({type(error).__name__})") from None
    if not isinstance(amount, int) or amount < 0:
        raise SizingRunError("sponsor budget is unreadable")
    return amount


def _reservation_ceiling(pairs: int) -> int:
    return pairs * 2 * FIXED_GAS * MAX_FEE


def _pros(wei: Optional[int]) -> str:
    return "UNKNOWN" if wei is None else f"{wei / 10**18:.9f} PROS"


def print_plan(plan: List[dict], pairs: int) -> None:
    print(f"sender comparison: {pairs} pairs, one run(1) call per transaction")
    print(f"sponsor: challenge ({CHALLENGE_SPONSOR})  max fee: {MAX_FEE} wei (1 gwei)")
    for item in plan:
        print(
            f"pair {item['pair']} {item['mode']:5}  gas {item['gas_limit']}  "
            f"reservation {item['requested_reservation_wei']} wei "
            f"({_pros(item['requested_reservation_wei'])})"
        )
    ceiling = _reservation_ceiling(pairs)
    count = pairs * 2
    print(
        f"quota spend ceiling: {count} x {FIXED_GAS} x {MAX_FEE} = "
        f"{ceiling} wei ({_pros(ceiling)}); this is reserved quota, not receipt fees"
    )


def _utc_run_path(outdir: pathlib.Path, now: Optional[datetime.datetime] = None) -> pathlib.Path:
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y%m%dT%H%M%S.%fZ")
    return outdir / f"run-{stamp}.json"


def _save(path: pathlib.Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(record, indent=2, sort_keys=True) + "\n"
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
        ) as temp:
            temp_name = temp.name
            temp.write(text)
            temp.flush()
        pathlib.Path(temp_name).replace(path)
    finally:
        if temp_name and pathlib.Path(temp_name).exists():
            pathlib.Path(temp_name).unlink()


def _new_record(sender: str, pairs: int, plan: List[dict], initial: Optional[dict]) -> dict:
    return {
        "version": FORMAT_VERSION,
        "chain_id": CHAIN_ID,
        "sponsor": CHALLENGE_SPONSOR,
        "sample_size": pairs,
        "sender": sender,
        "complete": False,
        "stop_reason": None,
        "spend_ceiling_wei": _reservation_ceiling(pairs),
        "planned_reservation_wei": sum(i["requested_reservation_wei"] for i in plan),
        "initial_budget": initial,
        "transactions": [],
    }


def _transaction_record(item: dict) -> dict:
    return {
        "pair": item["pair"],
        "mode": item["mode"],
        "tx_hash": None,
        "block": None,
        "gas_limit": item["gas_limit"],
        "max_fee_per_gas": item["max_fee_per_gas"],
        "requested_reservation_wei": item["requested_reservation_wei"],
        "reservation_wei": None,
        "receipt_status": None,
        "gas_used": None,
        "effective_gas_price": None,
        "receipt_fee_wei": None,
        "budget_at_submit": None,
        "budget_before": None,
        "budget_at_receipt": None,
        "predicted_outcome": None,
        "observed_outcome": None,
    }


def _preflight_for(rpc, sender: str, item: dict) -> Tuple[int, dict]:
    nonce, pending, _ = resolve_nonce(rpc, sender)
    if pending is None:
        raise SizingRunError("sender nonce read failed")
    ctx = build_context(
        sender, nonce, item["gas_limit"], item["max_fee_per_gas"], [item["call"]]
    )
    result = preflight(rpc, ctx, CHALLENGE_SPONSOR, nonce=nonce)
    facts = result["facts"]
    if facts.unknown_reads:
        raise SizingRunError("preflight had unreadable chain data")
    if facts.target_sim != "SUCCEEDED" or facts.sponsored_sim != "SUCCEEDED":
        raise SizingRunError("preflight simulation did not succeed")
    if (
        result["verdict"].outcome == EXPECTED_OUTCOME
        and facts.estimate_status != "SUCCEEDED"
    ):
        raise SizingRunError("preflight gas estimate did not succeed")
    return nonce, result


def _stop(record: dict, reason: str) -> None:
    record["stop_reason"] = reason
    record["complete"] = False


def run_broadcast(
    rpc,
    sender: str,
    key: str,
    pairs: int,
    plan: List[dict],
    path: pathlib.Path,
) -> int:
    """Execute one-at-a-time, persist each result, and stop on the first unsafe outcome."""
    record = _new_record(sender, pairs, plan, None)
    if len(plan) != pairs * 2:
        _stop(record, "the plan does not contain exactly two transactions per pair")
        _save(path, record)
        print("not sent: incomplete comparison plan")
        return 2
    try:
        head = _block_number(rpc)
        starting_budget = _budget_at(rpc, head, sender)
    except SizingRunError as error:
        _stop(record, str(error))
        _save(path, record)
        print(f"not sent: {error}")
        return 2
    record["initial_budget"] = {"block": head, "remaining_wei": starting_budget}
    _save(path, record)
    ceiling = record["spend_ceiling_wei"]
    if starting_budget < ceiling:
        _stop(record, "remaining sponsor budget is below the spend ceiling")
        _save(path, record)
        print(
            f"not sent: budget {_pros(starting_budget)} is below the ceiling {_pros(ceiling)}"
        )
        return 2
    if record["planned_reservation_wei"] > ceiling:
        _stop(record, "planned reservations exceed the fixed comparison spend ceiling")
        _save(path, record)
        print("not sent: auto-gas reservation exceeds the fixed-mode spend ceiling")
        return 2

    for item in plan:
        row = _transaction_record(item)
        record["transactions"].append(row)
        _save(path, record)
        try:
            submit_block = _block_number(rpc)
            row["budget_at_submit"] = {
                "block": submit_block,
                "remaining_wei": _budget_at(rpc, submit_block, sender),
            }
            nonce, result = _preflight_for(rpc, sender, item)
            predicted = result["verdict"].outcome
            row["predicted_outcome"] = predicted.value
            if predicted != EXPECTED_OUTCOME:
                raise SizingRunError(f"preflight predicts {predicted.value}")
            out = send_sponsored(
                rpc,
                key,
                CHALLENGE_SPONSOR,
                item["call"],
                item["gas_limit"],
                item["max_fee_per_gas"],
                wait_seconds=WAIT_SECONDS,
                nonce=nonce,
            )
            row["tx_hash"] = out.get("hash")
            receipt = out.get("receipt")
            if out.get("send_error"):
                row["observed_outcome"] = "REJECTED_PRE_INCLUSION"
                raise SizingRunError("node refused the transaction before inclusion")
            if not receipt:
                row["observed_outcome"] = "UNKNOWN"
                raise SizingRunError("transaction receipt was not found before timeout")

            row["block"] = int(receipt["blockNumber"], 16)
            row["receipt_status"] = receipt.get("status")
            row["gas_used"] = int(receipt["gasUsed"], 16) if receipt.get("gasUsed") else None
            events = approval_events(receipt, CHALLENGE_SPONSOR)
            if events:
                row["reservation_wei"] = events[0].get("charged")
            detail = explain(rpc, row["tx_hash"], CHALLENGE_SPONSOR)
            verdict = detail.get("verdict")
            if verdict is not None:
                row["observed_outcome"] = verdict.outcome.value
            price = detail.get("effective_gas_price")
            row["effective_gas_price"] = price
            if row["gas_used"] is not None and price is not None:
                row["receipt_fee_wei"] = row["gas_used"] * price
            if row["block"] < 1:
                raise SizingRunError("receipt block has no preceding block")
            row["budget_before"] = {
                "block": row["block"] - 1,
                "remaining_wei": _budget_at(rpc, row["block"] - 1, sender),
            }
            row["budget_at_receipt"] = {
                "block": row["block"],
                "remaining_wei": _budget_at(rpc, row["block"], sender),
            }
            if (
                row["receipt_status"] != "0x1"
                or row["observed_outcome"] != EXPECTED_OUTCOME.value
                or row["reservation_wei"] != item["requested_reservation_wei"]
            ):
                raise SizingRunError("receipt outcome or sponsor reservation was unexpected")
            if row["gas_used"] is None:
                raise SizingRunError("receipt gas used is unreadable")
            if row["receipt_fee_wei"] is None:
                raise SizingRunError("receipt fee is unreadable")
        except (SizingRunError, RpcError, KeyError, TypeError, ValueError) as error:
            safe_error = error if isinstance(error, SizingRunError) else (
                f"chain operation failed ({type(error).__name__})"
            )
            _stop(record, str(safe_error))
            _save(path, record)
            print(f"stopped after {item['mode']} pair {item['pair']}: {safe_error}")
            return 2
        _save(path, record)

    record["complete"] = True
    record["stop_reason"] = None
    _save(path, record)
    print(f"wrote {path}")
    return 0


def _unknown_report(reason: str) -> Tuple[int, List[str]]:
    return 1, [f"UNKNOWN: {reason}"]


def check_record(path: pathlib.Path) -> Tuple[int, List[str]]:
    """Offline integrity and quota comparison; never creates an RPC client."""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _unknown_report("evidence file could not be read")
    if not isinstance(record, dict) or record.get("version") != FORMAT_VERSION:
        return _unknown_report("unsupported or missing evidence version")
    pairs = record.get("sample_size")
    rows = record.get("transactions")
    if not isinstance(pairs, int) or pairs < 1 or not isinstance(rows, list):
        return _unknown_report("sample size or transactions are missing")

    failures: List[str] = []
    totals: Dict[str, int] = {mode: 0 for mode in MODES}
    fees: Dict[str, int] = {mode: 0 for mode in MODES}
    counts: Dict[str, int] = {mode: 0 for mode in MODES}
    unknown_modes = set()
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            failures.append(f"transaction {index}: UNKNOWN (not an object)")
            continue
        mode = row.get("mode")
        if mode not in totals:
            failures.append(f"transaction {index}: UNKNOWN (mode)")
            continue
        counts[mode] += 1
        pair_no, slot = divmod(index - 1, 2)
        expected_order = MODES if (pair_no + 1) % 2 else tuple(reversed(MODES))
        if row.get("pair") != pair_no + 1 or mode != expected_order[slot]:
            failures.append(
                f"transaction {index}: FAIL (expected pair {pair_no + 1} {expected_order[slot]}, "
                f"found pair {row.get('pair')} {mode}; order must alternate)"
            )
            unknown_modes.add(mode)
            continue
        required = (
            "tx_hash",
            "block",
            "gas_limit",
            "max_fee_per_gas",
            "reservation_wei",
            "receipt_status",
            "gas_used",
            "effective_gas_price",
            "receipt_fee_wei",
            "budget_before",
            "budget_at_receipt",
            "predicted_outcome",
            "observed_outcome",
        )
        missing = [key for key in required if row.get(key) is None]
        if missing:
            failures.append(f"transaction {index}: UNKNOWN ({', '.join(missing)})")
            unknown_modes.add(mode)
            continue
        if not isinstance(row["tx_hash"], str) or not row["tx_hash"]:
            failures.append(f"transaction {index}: UNKNOWN (transaction hash)")
            unknown_modes.add(mode)
            continue
        if (
            row["receipt_status"] != "0x1"
            or row["predicted_outcome"] != "SPONSORED_OK"
            or row["observed_outcome"] != "SPONSORED_OK"
        ):
            failures.append(f"transaction {index}: FAIL (not a sponsored successful receipt)")
            unknown_modes.add(mode)
            continue
        gas, fee, charge = (
            row.get("gas_limit"),
            row.get("max_fee_per_gas"),
            row.get("reservation_wei"),
        )
        if (
            not isinstance(gas, int)
            or gas < 0
            or not isinstance(fee, int)
            or fee < 0
            or not isinstance(charge, int)
            or charge < 0
        ):
            failures.append(f"transaction {index}: UNKNOWN (reservation values)")
            unknown_modes.add(mode)
            continue
        if fee != MAX_FEE:
            failures.append(f"transaction {index}: FAIL (max fee {fee} != {MAX_FEE})")
            unknown_modes.add(mode)
            continue
        if mode == "fixed" and gas != FIXED_GAS:
            failures.append(f"transaction {index}: FAIL (fixed gas limit {gas} != {FIXED_GAS})")
            unknown_modes.add(mode)
            continue
        if mode == "sized" and not 0 < gas < FIXED_GAS:
            failures.append(
                f"transaction {index}: FAIL (sized gas limit {gas} is not below {FIXED_GAS})"
            )
            unknown_modes.add(mode)
            continue
        computed = gas * fee
        if computed != charge:
            failures.append(
                f"transaction {index}: FAIL logged reservation {charge} != gas x max fee {computed}"
            )
            unknown_modes.add(mode)
            continue
        used, price, recorded_fee = (
            row.get("gas_used"),
            row.get("effective_gas_price"),
            row.get("receipt_fee_wei"),
        )
        if (
            not isinstance(used, int)
            or used < 0
            or not isinstance(price, int)
            or price < 0
            or not isinstance(recorded_fee, int)
            or recorded_fee < 0
        ):
            failures.append(f"transaction {index}: UNKNOWN (receipt fee values)")
            unknown_modes.add(mode)
            continue
        if used * price != recorded_fee:
            failures.append(
                f"transaction {index}: FAIL receipt fee {recorded_fee} != gas used x price "
                f"{used * price}"
            )
            unknown_modes.add(mode)
            continue
        before, after = row.get("budget_before"), row.get("budget_at_receipt")
        if not isinstance(before, dict) or not isinstance(after, dict):
            failures.append(f"transaction {index}: UNKNOWN (budget snapshot)")
            unknown_modes.add(mode)
            continue
        valid_snapshots = True
        for label, snapshot in (("budget_before", before), ("budget_at_receipt", after)):
            block_number = snapshot.get("block")
            remaining = snapshot.get("remaining_wei")
            if (
                not isinstance(block_number, int)
                or not isinstance(remaining, int)
                or remaining < 0
            ):
                failures.append(f"transaction {index}: UNKNOWN ({label})")
                unknown_modes.add(mode)
                valid_snapshots = False
                break
        if not valid_snapshots:
            continue
        if (
            not isinstance(row["block"], int)
            or before["block"] != row["block"] - 1
        ):
            failures.append(
                f"transaction {index}: FAIL (budget_before must be read at receipt block - 1)"
            )
            unknown_modes.add(mode)
            continue
        if row["block"] != after["block"]:
            failures.append(
                f"transaction {index}: FAIL (receipt block does not match budget snapshot)"
            )
            unknown_modes.add(mode)
            continue
        else:
            totals[mode] += charge
            fees[mode] += recorded_fee

    for mode in MODES:
        if counts[mode] != pairs:
            unknown_modes.add(mode)
            failures.append(
                f"{mode}: UNKNOWN (found {counts[mode]} of {pairs} transactions)"
            )
    if record.get("complete") is not True:
        failures.append(f"run: INCOMPLETE ({record.get('stop_reason') or 'not marked complete'})")
    if len(rows) != pairs * 2:
        failures.append(f"run: UNKNOWN (expected {pairs * 2} transactions, found {len(rows)})")

    report = []
    for mode in MODES:
        value = None if mode in unknown_modes else totals[mode]
        fee_value = None if mode in unknown_modes else fees[mode]
        report.append(
            f"{mode} reserved quota: {value if value is not None else 'UNKNOWN'} wei "
            f"({_pros(value)})"
        )
        report.append(
            f"{mode} receipt fees: {fee_value if fee_value is not None else 'UNKNOWN'} "
            f"wei ({_pros(fee_value)})"
        )
    if failures:
        report.extend(["difference (fixed - sized): UNKNOWN", "ratio (fixed / sized): UNKNOWN"])
        report.extend(failures)
        return 1, report
    difference = totals["fixed"] - totals["sized"]
    ratio = totals["fixed"] / totals["sized"] if totals["sized"] else None
    report.append(f"difference (fixed - sized): {difference} wei ({_pros(difference)})")
    report.append(f"ratio (fixed / sized): {ratio:.6f}" if ratio is not None else "ratio: UNKNOWN")
    if ratio is None:
        return 1, report
    return 0, report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--from", dest="sender", type=cli.address_arg, help="public sender address (wallet B)"
    )
    parser.add_argument("--pairs", type=int, default=5, help=f"comparison pairs (1-{MAX_PAIRS})")
    parser.add_argument(
        "--yes", action="store_true", help="broadcast after preflight and budget guard"
    )
    parser.add_argument("--check", metavar="FILE", help="check a saved run offline")
    args = parser.parse_args(argv)
    if args.check:
        code, lines = check_record(pathlib.Path(args.check))
        print("\n".join(lines))
        return code
    if not args.sender:
        parser.error("--from is required")
    if not 1 <= args.pairs <= MAX_PAIRS:
        parser.error(f"--pairs must be between 1 and {MAX_PAIRS}")

    env = cli.load_env() if args.yes else {}
    if args.yes:
        try:
            key, key_sender = cli.wallet(env, "B")
        except ValueError:
            print("GASREEF_KEY_B is invalid; no transactions sent", file=sys.stderr)
            return 2
        if not key:
            print("GASREEF_KEY_B is not set; no transactions sent", file=sys.stderr)
            return 2
        if key_sender.lower() != args.sender.lower():
            print("--from does not match GASREEF_KEY_B; no transactions sent", file=sys.stderr)
            return 2
    else:
        key = None

    rpc_args = SimpleNamespace(rpc="env" if args.yes and env.get("GASREEF_RPC_URL") else "public")
    rpc = cli.make_rpc(rpc_args, env)
    try:
        plan = build_plan(rpc, args.sender, args.pairs)
    except (SizingRunError, RpcError, ValueError, TypeError) as error:
        print(f"planning failed ({type(error).__name__}); no transactions sent", file=sys.stderr)
        return 2
    print_plan(plan, args.pairs)
    ceiling = _reservation_ceiling(args.pairs)
    if sum(item["requested_reservation_wei"] for item in plan) > ceiling:
        print("not eligible to run: the sized reservation exceeds the fixed spend ceiling")
        return 2
    if not args.yes:
        print("plan only; no key loaded and no transaction sent")
        return 0

    outdir = pathlib.Path("proof") / "sizing"
    path = _utc_run_path(outdir)
    return run_broadcast(rpc, args.sender, key, args.pairs, plan, path)


if __name__ == "__main__":
    sys.exit(main())
