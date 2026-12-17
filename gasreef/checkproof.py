"""check-proof: re-verify a recorded verify run from chain data. Needs no keys and sends nothing.

Each scenario is re-checked from the receipt alone (hash, signer, request, approval log, budget
arithmetic) and, when the RPC serves past blocks, from the sponsor's own budget readings and the
sender's balance at the recorded blocks. Checks that need past state report SKIP if it is
unavailable.
"""

import json
import pathlib
import re
from typing import List, Optional, Tuple

from .challenge import remaining_budget
from .decide import Outcome, classify, matches
from .events import approval_events
from .replay import Replayer
from .rpc import Rpc, RpcError
from .tx import rpc_hash, rpc_sender
from .verify import default_scenarios, extended_scenarios, sizing_scenarios

PASS, FAIL, SKIP = "PASS", "FAIL", "SKIP"


def _hx(v) -> Optional[int]:
    return int(v, 16) if isinstance(v, str) and v.startswith("0x") else None


def _balance(rpc: Rpc, addr: str, block: int) -> Optional[int]:
    try:
        return _hx(rpc.call("eth_getBalance", [addr, hex(block)]))
    except RpcError:
        return None


def history_available(rpc: Rpc, ev: dict) -> Tuple[bool, str]:
    """True if the RPC answers eth_call at the run's first recorded block."""
    got = remaining_budget(rpc, ev["sponsor"], ev["accounts"]["A"], hex(ev["initial"]["block"]))
    if got is None:
        return False, "the RPC did not serve eth_call at a past block (state not retained)"
    return True, ""


class _Checks:
    def __init__(self):
        self.rows: List[dict] = []

    def add(self, name: str, ok: bool, detail: str = "", skip: bool = False):
        self.rows.append(
            {"check": name, "status": SKIP if skip else (PASS if ok else FAIL), "detail": detail}
        )


def _history_checks(
    c: _Checks, rpc: Rpc, ev: dict, s: dict, hist: Tuple[bool, str], blk: Optional[int]
):
    if not hist[0]:
        c.add("budgets_at_recorded_blocks", True, hist[1], skip=True)
        c.add("sender_balance_delta_on_chain", True, hist[1], skip=True)
        return
    bad, unreadable = [], False
    for snap in (s["pre"], s["post"]):
        for lab, addr in ev["accounts"].items():
            got = remaining_budget(rpc, ev["sponsor"], addr, hex(snap["block"]))
            if got is None:
                unreadable = True
            elif got != snap["budgets"][lab]:
                bad.append(f"{lab}@{snap['block']}: chain {got} vs record {snap['budgets'][lab]}")
    if unreadable:
        c.add("budgets_at_recorded_blocks", True, "a past-block read failed", skip=True)
    else:
        c.add(
            "budgets_at_recorded_blocks",
            not bad,
            "; ".join(bad)
            or f"remainingBudgetWei matches at blocks {s['pre']['block']} and {s['post']['block']}",
        )
    if blk is None:
        c.add("sender_balance_delta_on_chain", True, "no receipt block", skip=True)
        return
    before, after = _balance(rpc, s["sender"], blk - 1), _balance(rpc, s["sender"], blk)
    if before is None or after is None:
        c.add("sender_balance_delta_on_chain", True, "past balance not served", skip=True)
    else:
        rec = s.get("sender_delta_wei")
        c.add(
            "sender_balance_delta_on_chain",
            after - before == rec,
            f"chain {after - before} vs record {rec}",
        )


def check_scenario(rpc: Rpc, ev: dict, s: dict, hist: Tuple[bool, str]) -> List[dict]:
    c = _Checks()
    sponsor, lab = ev["sponsor"].lower(), s["label"]
    h: str = s["tx"].get("hash") or ""
    tx = rpc.call("eth_getTransactionByHash", [h]) if h else None
    rc = rpc.call("eth_getTransactionReceipt", [h]) if h else None
    others = all(
        s["pre"]["budgets"][k] == s["post"]["budgets"][k] for k in s["pre"]["budgets"] if k != lab
    )
    if s.get("observed") == "REJECTED_PRE_INCLUSION":
        c.add(
            "no_transaction_on_chain",
            tx is None and rc is None,
            "the node refused it before inclusion",
        )
        c.add("budgets_unchanged_in_record", s["pre"]["budgets"] == s["post"]["budgets"])
        _history_checks(c, rpc, ev, s, hist, None)
        return c.rows
    if not tx or not rc:
        c.add("tx_found", False, "transaction or receipt not returned by the RPC")
        _history_checks(c, rpc, ev, s, hist, None)
        return c.rows
    blk = _hx(rc.get("blockNumber"))
    c.add("tx_found", True, f"block {blk}")
    try:
        c.add(
            "hash_recomputed",
            rpc_hash(tx).lower() == h.lower(),
            "hash rebuilt from the signed fields",
        )
        signer = rpc_sender(tx)
        if signer is None:
            raise ValueError("no signer")
        c.add("sender_recovered", signer.lower() == s["sender"].lower(), f"signer {signer}")
    except Exception as e:  # malformed tx object
        c.add("hash_recomputed", False, f"cannot rebuild: {type(e).__name__}")
    call = s["call"]
    same = (
        _hx(tx.get("gas")) == s["gas"]
        and _hx(tx.get("maxFeePerGas")) == s["max_fee"]
        and (tx.get("to") or "").lower() == call["to"].lower()
        and _hx(tx.get("value")) == call["value"]
        and (tx.get("input") or "0x").lower() == call["data"].lower()
        and (tx.get("payerData") or "0x").lower() == s["payer_data"].lower()
        and (tx.get("payer") or "").lower() == sponsor
    )
    c.add("request_matches_record", same, "gas, maxFee, call, payerData and payer equal the record")
    events = approval_events(rc, sponsor)
    delta = s.get("sender_delta_wei")
    blk_no = _hx(rc.get("blockNumber"))
    if hist[0] and blk_no:  # prefer the chain's balances over the record's
        b0, b1 = _balance(rpc, s["sender"], blk_no - 1), _balance(rpc, s["sender"], blk_no)
        if b0 is not None and b1 is not None:
            delta = b1 - b0
    v = classify(
        {"receipt": rc, "approval_events": events, "sender_delta_wei": delta}, ev["sponsor"]
    )
    c.add(
        "outcome_reclassified",
        v.outcome.value == s["observed"],
        f"{v.outcome.value} (recorded {s['observed']})",
    )
    c.add(
        "prediction_matched",
        matches(Outcome(s["predicted"]), v.outcome),
        f"predicted {s['predicted']}",
    )
    c.add(
        "block_within_snapshots",
        s["pre"]["block"] < (blk or 0) <= s["post"]["block"],
        f"{s['pre']['block']} < {blk} <= {s['post']['block']}",
    )
    used, price = _hx(rc.get("gasUsed")), _hx(rc.get("effectiveGasPrice"))
    fee = used * price if used is not None and price is not None else None
    x = s.get("explain") or {}
    c.add(
        "fee_matches_record",
        fee is not None and fee == x.get("fee_wei") and used == x.get("gas_used"),
        f"gas used {used} x price {price}",
    )
    c.add("other_budgets_unchanged", others)
    if events:
        first = events[0]
        ok = (
            first["charged"] == s["reservation_wei"] == s["gas"] * s["max_fee"]
            and first["remaining"] == s["post"]["budgets"][lab]
            and first["remaining"] + first["charged"] == s["pre"]["budgets"][lab]
            and first["account"].lower() == s["sender"].lower()
        )
        c.add(
            "log_budget_arithmetic",
            ok,
            f"charged {first['charged']}, remaining {first['remaining']}",
        )
        c.add(
            "recorded_sender_delta_zero", s.get("sender_delta_wei") == 0, "the sponsor paid the gas"
        )
    else:
        c.add("no_approval_log", True, "no QuotaReserved log in the receipt")
        c.add(
            "sender_budget_unchanged_in_record",
            s["pre"]["budgets"][lab] == s["post"]["budgets"][lab],
        )
        c.add(
            "recorded_sender_delta_is_fee",
            fee is not None and s.get("sender_delta_wei") == -fee,
            "the sender paid its own gas",
        )
    evidence_set = ev.get("set") or ev.get("evidence_set")
    if evidence_set in ("sizing", "extended"):
        reserve = s.get("reservation_wei")
        if reserve is None:
            reserve = s.get("gas", 0) * s.get("max_fee", 0)
        c.add(
            "reservation_equals_limit_times_fee_cap",
            reserve == s.get("gas", 0) * s.get("max_fee", 0),
            f"{reserve} wei = {s.get('gas')} gas x {s.get('max_fee')} wei",
        )
        before = s.get("pre", {}).get("budgets", {}).get(lab)
        after = s.get("post", {}).get("budgets", {}).get(lab)
        c.add(
            "quota_before_after",
            before is not None and after is not None and before - after == reserve,
            f"quota changed from {before} to {after}",
        )
    _history_checks(c, rpc, ev, s, hist, blk)
    return c.rows


def check_ledger(ev: dict) -> List[dict]:
    """Checks on the recorded snapshots only: continuity between steps and total budget spent."""
    c = _Checks()
    evidence_set = ev.get("set") or ev.get("evidence_set") or "default"
    if evidence_set == "sizing":
        expected = [s.id for s in sizing_scenarios()]
    elif evidence_set == "extended":
        expected = [s.id for s in extended_scenarios()]
    else:
        expected = [s.id for s in default_scenarios()]
    expected = ev.get("selected_scenarios", expected)
    got = [s["id"] for s in ev["scenarios"]]
    c.add(
        "full_scenario_list",
        got == expected,
        f"record holds {len(got)} of {len(expected)} scenarios: {', '.join(got)}",
    )
    prev = ev["initial"]
    broken = []
    for s in ev["scenarios"]:
        for key in ("budgets", "balances", "nonces"):
            if s["pre"][key] != prev[key]:
                broken.append(f"{s['id']}: {key} differ from the previous snapshot")
        prev = s["post"]
    c.add(
        "snapshots_continuous",
        not broken,
        "; ".join(broken) or "each step starts where the previous one ended",
    )
    spent = {k: 0 for k in ev["accounts"]}
    for s in ev["scenarios"]:
        if s.get("approvals"):
            spent[s["label"]] += s["approvals"][0]["charged"]
    last = ev["scenarios"][-1]["post"]["budgets"]
    ok = all(ev["initial"]["budgets"][k] - last[k] == spent[k] for k in spent)
    c.add(
        "total_spent_equals_reservations",
        ok,
        "initial minus final budget equals the sum of logged reservations per account",
    )
    if evidence_set == "sizing" and len(ev["scenarios"]) == 2:
        first, second = ev["scenarios"]
        expected_ratio = (
            first.get("reservation_wei", 0) / second.get("reservation_wei", 0)
            if second.get("reservation_wei")
            else None
        )
        recorded_ratio = ev.get("ratio")
        c.add(
            "sizing_reservation_ratio",
            expected_ratio is not None
            and recorded_ratio is not None
            and abs(expected_ratio - recorded_ratio) < 1e-12
            and second.get("ratio") == recorded_ratio,
            f"recorded ratio {recorded_ratio}, recomputed ratio {expected_ratio}",
        )
    return c.rows


def check_run(rpc: Rpc, ev: dict, history: bool = True) -> dict:
    hist = (
        history_available(rpc, ev) if history else (False, "history checks disabled (--no-history)")
    )
    results = [
        {"id": s["id"], "tx": s["tx"].get("hash"), "checks": check_scenario(rpc, ev, s, hist)}
        for s in ev["scenarios"]
    ]
    results.append({"id": "ledger", "tx": None, "checks": check_ledger(ev)})
    n = {PASS: 0, FAIL: 0, SKIP: 0}
    for r in results:
        for k in r["checks"]:
            n[k["status"]] += 1
    return {
        "sponsor": ev["sponsor"],
        "chain_id": ev["chain_id"],
        "history_available": hist[0],
        "results": results,
        "passed": n[PASS],
        "failed": n[FAIL],
        "skipped": n[SKIP],
    }


def format_report(rep: dict, name: str) -> str:
    L = [f"{name}  sponsor {rep['sponsor']}  chain {rep['chain_id']}"]
    for r in rep["results"]:
        L.append(f"{r['id']}" + (f"  tx {r['tx']}" if r["tx"] else ""))
        for k in r["checks"]:
            L.append(
                f"  {k['status']:4}  {k['check']}" + (f"  {k['detail']}" if k["detail"] else "")
            )
    L.append(f"summary: {rep['passed']} PASS, {rep['failed']} FAIL, {rep['skipped']} SKIP")
    return "\n".join(L)


def render_json(rep: dict) -> str:
    """The report as stable JSON text: sorted keys, so two runs compare byte for byte."""
    return json.dumps(rep, indent=2, sort_keys=True)


def replay_rpc(directory) -> Rpc:
    """An Rpc that answers only from the record in `directory`. It never opens a connection."""
    return Rpc("replay", max_rps=10**9, transport=Replayer(directory), sleep=lambda s: None)


def check_with_transport(ev: dict, transport, history: bool = True, url: str = "replay") -> dict:
    """Run `check_run` over any transport, such as a `Replayer`.

    The transport replaces the network. It needs no key, and `cli.py` is not involved.
    """
    rpc = Rpc(url, max_rps=10**9, transport=transport, sleep=lambda s: None)
    return check_run(rpc, ev, history=history)


def run_for_record(files, record_dir):
    """The newest run file whose transaction hashes all appear in the record, or None."""
    try:
        record = (pathlib.Path(record_dir) / "rpc.json").read_text().lower()
    except OSError:
        return None
    for path in sorted(files, reverse=True):
        hashes = re.findall(r'"hash":\s*"(0x[0-9a-fA-F]{64})"', pathlib.Path(path).read_text())
        if hashes and all(h.lower() in record for h in hashes):
            return path
    return None
