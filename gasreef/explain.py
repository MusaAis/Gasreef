"""Explain: who paid, what quota was charged, and which outcome class applies.

Every conclusion carries an evidence label:

- `VERIFIED`: seen directly, in a receipt log or in the receipt itself.
- `INFERRED`: concluded from balances or from a missing log.
- `UNOBSERVABLE`: chain data cannot show it.

The result has an `evidence` list. Each entry has `fact` (`outcome`, `payer` or `quota_charge`),
`conclusion`, `label` and `basis`. Outcomes and fields that existed before stay as they were.
"""
from typing import Dict, List, Optional, Tuple

from .checks import pros9
from .decide import Outcome, Verdict, classify
from .events import approval_events
from .networks import SPONSORS
from .rpc import Rpc, RpcError

VERIFIED, INFERRED, UNOBSERVABLE = "VERIFIED", "INFERRED", "UNOBSERVABLE"
LABELS = (VERIFIED, INFERRED, UNOBSERVABLE)

# How a verdict was reached. It decides the evidence label of each conclusion.
APPROVAL_LOG = "approval_log"
ORDINARY = "ordinary"
SENDER_FEE = "sender_fee"
INFERRED_SPONSOR = "inferred_sponsor"
UNRESOLVED = "unresolved"
NO_RECEIPT = "no_receipt"


def _int(v) -> Optional[int]:
    return int(v, 16) if isinstance(v, str) and v.startswith("0x") else None


def _balance_at(rpc: Rpc, addr: str, block: int) -> Optional[int]:
    try:
        return _int(rpc.call("eth_getBalance", [addr, hex(block)]))
    except RpcError:
        return None


def _same_block_traffic(rpc: Rpc, block: int, tx_hash: str, sender: str) -> Tuple[bool, str]:
    """(True, "") when the block holds no other transaction from or to the sender.

    Fails closed: a block whose transactions cannot be read counts as not clean.
    """
    try:
        blk = rpc.call("eth_getBlockByNumber", [hex(block), True])
    except RpcError:
        return False, f"block {block} could not be read to check for other transactions"
    txs = blk.get("transactions") if isinstance(blk, dict) else None
    if not isinstance(txs, list) or any(not isinstance(t, dict) for t in txs):
        return False, f"block {block} did not list its transactions"
    me = sender.lower()
    for t in txs:
        if (t.get("hash") or "").lower() == tx_hash.lower():
            continue
        if (t.get("from") or "").lower() == me or (t.get("to") or "").lower() == me:
            return False, f"block {block} holds another transaction from or to the sender"
    return True, ""


def _infer_sponsor_paid(
    rpc: Rpc,
    tx_hash: str,
    tx: dict,
    rc: dict,
    block: Optional[int],
    before: Optional[int],
    after: Optional[int],
) -> Tuple[Optional[Verdict], str]:
    """A successful sponsored call with no approval log: did the sponsor pay?

    Yes, as an inference, when the sender's balance fell by no more than the call value and nothing
    else in the block touched the sender's balance. Otherwise the answer stays UNKNOWN.
    """
    if rc.get("status") not in ("0x1", 1):
        return None, "the call did not succeed"
    used, price = _int(rc.get("gasUsed")), _int(rc.get("effectiveGasPrice"))
    if not used or not price:
        return None, "the fee is zero or unknown, so a fee paid by the sender would not show"
    if block is None or before is None or after is None:
        return None, "the sender's balance before or after the block could not be read"
    value = _int(tx.get("value")) or 0
    if before - after > value:
        return None, "the sender's balance fell by more than the call value"
    clean, why = _same_block_traffic(rpc, block, tx_hash, tx["from"])
    if not clean:
        return None, why
    return Verdict(
        Outcome.SPONSORED_OK,
        ["the call succeeded, no approval log was read, and the sender's balance fell by no more "
         "than the call value: the sponsor paid the gas (inferred from balances)"],
        0,
    ), ""


def _known_sponsor(rc: dict, sponsor: Optional[str]) -> bool:
    known = {a.lower() for a in SPONSORS.values()}
    return (sponsor or rc.get("payer") or "").lower() in known


def _evidence(kind: str, verdict: Verdict, events: list, rc: Optional[dict], sponsor: Optional[str],
              note: str) -> List[Dict[str, str]]:
    def entry(fact: str, conclusion: str, label: str, basis: str) -> Dict[str, str]:
        return {"fact": fact, "conclusion": conclusion, "label": label, "basis": basis}

    outcome = verdict.outcome.value
    if kind == NO_RECEIPT:
        return [entry("outcome", outcome, UNOBSERVABLE, "the transaction has no receipt yet")]
    if kind == ORDINARY:
        basis = "the receipt type is not 0x53, so no sponsor is involved"
        return [entry("outcome", outcome, VERIFIED, basis),
                entry("payer", "sender", VERIFIED, basis)]
    if kind == APPROVAL_LOG:
        basis = "the sponsor's approval log is in the receipt"
        first = events[0]
        if first.get("kind") == "TargetedSponsored":
            quota = entry("quota_charge", "unknown", UNOBSERVABLE,
                          "the TargetedSponsored log carries no quota amount")
        else:
            quota = entry("quota_charge", f"{first.get('charged', 0)} wei", VERIFIED,
                          f"the {first.get('kind')} log in the receipt states the amount")
        return [entry("outcome", outcome, VERIFIED, basis),
                entry("payer", "sponsor", VERIFIED, basis), quota]
    if kind == SENDER_FEE:
        basis = "no approval log, and the sender's balance fell by exactly gas used x gas price"
        if _known_sponsor(rc or {}, sponsor):
            quota = entry("quota_charge", "none", INFERRED,
                          "this sponsor logs every approval and the receipt holds none")
        else:
            quota = entry("quota_charge", "unknown", UNOBSERVABLE,
                          "this sponsor's approval logs are not known, so a charge cannot be seen")
        return [entry("outcome", outcome, VERIFIED, basis),
                entry("payer", "sender", VERIFIED, basis), quota]
    if kind == INFERRED_SPONSOR:
        basis = ("the call succeeded and the sender's balance fell by no more than the call value; "
                 "no other transaction in the block touches the sender")
        return [entry("outcome", outcome, INFERRED, basis),
                entry("payer", "sponsor", INFERRED, basis),
                entry("quota_charge", "unknown", UNOBSERVABLE,
                      "this sponsor emits no approval log that Gasreef reads")]
    basis = ("no approval log, and the sender's balance change does not show who paid"
             + (f" ({note})" if note else ""))
    return [entry("outcome", outcome, UNOBSERVABLE, basis),
            entry("payer", "unknown", UNOBSERVABLE, basis),
            entry("quota_charge", "unknown", UNOBSERVABLE,
                  "without an approval log a quota charge cannot be read from chain data")]


def explain(rpc: Rpc, tx_hash: str, sponsor: Optional[str] = None) -> dict:
    tx = rpc.call("eth_getTransactionByHash", [tx_hash])
    if not tx:
        return {"hash": tx_hash, "error": "transaction not found"}
    rc = rpc.call("eth_getTransactionReceipt", [tx_hash])
    if rc and rc.get("type") is None and tx.get("type") is not None:
        rc = {**rc, "type": tx["type"]}
    events = (approval_events(rc, sponsor) if sponsor else approval_events(rc)) if rc else []
    quota = events[0] if events else None
    block = _int(rc.get("blockNumber")) if rc else None
    before = after = delta = None
    if block:
        before = _balance_at(rpc, tx["from"], block - 1)
        after = _balance_at(rpc, tx["from"], block)
        delta = None if before is None or after is None else after - before
    obs = {"receipt": rc, "approval_events": events, "sender_delta_wei": delta}
    verdict = classify(obs, sponsor)
    if not rc:
        kind, note = NO_RECEIPT, ""
    elif rc.get("type") is None:
        kind, note = UNRESOLVED, "the receipt carries no transaction type"
    elif rc.get("type") != "0x53":
        kind, note = ORDINARY, ""
    elif events:
        kind, note = APPROVAL_LOG, ""
    elif verdict.outcome == Outcome.REJECTED_INCLUDED:
        kind, note = SENDER_FEE, ""
    else:
        inferred, note = _infer_sponsor_paid(rpc, tx_hash, tx, rc, block, before, after)
        if inferred is not None:
            verdict, kind = inferred, INFERRED_SPONSOR
        else:
            kind = UNRESOLVED
    out = {"hash": tx_hash, "type": tx.get("type"), "from": tx.get("from"), "verdict": verdict}
    out["evidence"] = _evidence(kind, verdict, events, rc, sponsor, note)
    if not rc:
        return out
    gas_used, price = _int(rc.get("gasUsed")), _int(rc.get("effectiveGasPrice"))
    out.update(
        status=rc.get("status"),
        payer=rc.get("payer"),
        gas_limit=_int(tx.get("gas")),
        gas_used=gas_used,
        effective_gas_price=price,
        fee_wei=gas_used * price if gas_used is not None and price is not None else None,
        quota=quota,
    )
    if quota and tx.get("gas") and tx.get("maxFeePerGas"):
        limit, max_fee = _int(tx["gas"]), _int(tx["maxFeePerGas"])
        if limit is not None and max_fee is not None:
            out["charge_equals_gas_limit_x_max_fee"] = quota["charged"] == limit * max_fee
    if block:
        out["sender_balance_before"], out["sender_balance_after"] = before, after
        out["sender_delta_wei"] = delta
    return out


def _pros(wei) -> str:
    return "n/a" if wei is None else f"{pros9(wei)} PROS"


def format_explanation(result: dict) -> str:
    """The text the CLI prints for an explain result, with an evidence label on each conclusion."""
    if "error" in result:
        return str(result["error"])
    lines = [f"tx {result['hash']}  type {result['type']}  from {result['from']}"]
    if "status" in result:
        lines.append(f"status {result['status']}   payer {result.get('payer')}")
        lines.append(f"gas limit {result['gas_limit']}   gas used {result['gas_used']}   "
                     f"fee by gas used x price: {_pros(result['fee_wei'])}")
        q = result.get("quota")
        if q:
            period = f" (period {q['period']})" if "period" in q else ""
            lines.append(f"sponsor quota: charged {_pros(q['charged'])}, "
                         f"remaining {_pros(q['remaining'])}{period}")
            lines.append("charge equals gas limit x maxFeePerGas: "
                         f"{result.get('charge_equals_gas_limit_x_max_fee')}")
        lines.append(f"sender balance before/after: {_pros(result.get('sender_balance_before'))}"
                     f" -> {_pros(result.get('sender_balance_after'))}")
    v = result["verdict"]
    lines.append(f"outcome: {v.outcome.value}")
    lines.extend(f"  - {r}" for r in v.reasons)
    if v.quota_charge:
        lines.append(f"  quota charge: {_pros(v.quota_charge)}")
    for e in result.get("evidence", []):
        lines.append(f"  {e['label']:12}  {e['fact']}: {e['conclusion']}  ({e['basis']})")
    return "\n".join(lines)
