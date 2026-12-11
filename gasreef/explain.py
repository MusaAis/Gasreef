"""Explain: who paid, what quota was charged, and which outcome class applies."""
from typing import Optional

from .decide import classify
from .events import approval_events
from .networks import CHALLENGE_SPONSOR
from .rpc import Rpc, RpcError


def _int(v) -> Optional[int]:
    return int(v, 16) if isinstance(v, str) and v.startswith("0x") else None


def _balance_at(rpc: Rpc, addr: str, block: int) -> Optional[int]:
    try:
        return _int(rpc.call("eth_getBalance", [addr, hex(block)]))
    except RpcError:
        return None


def explain(rpc: Rpc, tx_hash: str, sponsor: Optional[str] = None) -> dict:
    tx = rpc.call("eth_getTransactionByHash", [tx_hash])
    if not tx:
        return {"hash": tx_hash, "error": "transaction not found"}
    rc = rpc.call("eth_getTransactionReceipt", [tx_hash])
    events = approval_events(rc) if rc else []
    quota = events[0] if events else None
    event_based = bool(sponsor and sponsor.lower() == CHALLENGE_SPONSOR.lower())
    verdict = classify({"receipt": rc, "approval_events": events, "event_based": event_based,
                        "quota_charged": quota["charged"] if quota else 0}, sponsor)
    out = {"hash": tx_hash, "type": tx.get("type"), "from": tx.get("from"), "verdict": verdict}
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
        out["charge_equals_gas_limit_x_max_fee"] = quota["charged"] == _int(tx["gas"]) * _int(tx["maxFeePerGas"])
    block = _int(rc.get("blockNumber"))
    if block:
        before, after = _balance_at(rpc, tx["from"], block - 1), _balance_at(rpc, tx["from"], block)
        out["sender_balance_before"], out["sender_balance_after"] = before, after
        out["sender_delta_wei"] = None if before is None or after is None else after - before
    return out
