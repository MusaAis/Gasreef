"""Quota sizer: the gas limit and fee cap for one sponsored call, checked against the sponsor.

The sponsor reserves gas limit x maxFeePerGas of quota when it approves, so a smaller request leaves
more quota for later calls. `size` picks the gas limit with `gas.advise`, sets the fee cap to twice the
latest base fee (never above the vault gas-price cap), then asks the sponsor about that exact request.
It recommends a size only when the sponsor approves it. Everything here is read-only.
"""
from dataclasses import dataclass
from typing import Dict, List, Optional

from .abi import Call
from .challenge import policy_config
from .decide import Outcome
from .gas import advise, recommend_gas
from .networks import CORE_SPONSOR, WARMUP_SPONSOR
from .preflight import build_context, estimate_gas, preflight
from .rpc import Rpc, RpcError

DEFAULT_GAS = 100_000  # the CLI default gas limit, used only as the "current flags" comparison
DEFAULT_MAX_FEE = 10**9  # 1 gwei, the CLI default fee cap
BASE_FEE_FACTOR = 2  # fee cap = 2 x the latest base fee

FEE_CAP_NOTE = "a fee cap near the base fee can be refused if the base fee rises; this cap is {factor}x the base fee"


@dataclass
class Sizing:
    sender: str
    sponsor: str
    ok: bool  # True only when the sponsor approves the sized request and it can be included
    outcome: Outcome
    reasons: List[str]
    notes: List[str]
    gas_limit: Optional[int]  # None unless ok
    max_fee_per_gas: Optional[int]  # None unless ok
    reservation_wei: Optional[int]  # gas_limit x max_fee_per_gas, None unless ok
    expected_gas: int  # gas the call is expected to use: the larger of the node estimate and measured gas
    expected_fee_wei: Optional[int]  # expected_gas x the price the sponsor pays now, None when the base fee is unknown
    base_fee_wei: Optional[int]
    decision: Optional[str]  # checkPayment decision name; None when the sponsor only offers willPay
    current_gas: int
    current_max_fee: int
    current_reservation_wei: int
    tried_gas_limit: int  # the request that was checked, kept so a decline can be read
    tried_max_fee: int

    def to_dict(self) -> Dict:
        return {
            "sender": self.sender,
            "sponsor": self.sponsor,
            "recommended": self.ok,
            "outcome": self.outcome.value,
            "decision": self.decision,
            "gas_limit": self.gas_limit,
            "max_fee_per_gas": self.max_fee_per_gas,
            "reservation_wei": self.reservation_wei,
            "expected_gas": self.expected_gas,
            "expected_fee_wei": self.expected_fee_wei,
            "base_fee_wei": self.base_fee_wei,
            "current": {"gas_limit": self.current_gas, "max_fee_per_gas": self.current_max_fee, "reservation_wei": self.current_reservation_wei},
            "checked": {"gas_limit": self.tried_gas_limit, "max_fee_per_gas": self.tried_max_fee},
            "reasons": list(self.reasons),
            "notes": list(self.notes),
        }


def _has_policy_reads(sponsor: str) -> bool:
    return sponsor.lower() not in (WARMUP_SPONSOR.lower(), CORE_SPONSOR.lower())


def latest_base_fee(rpc: Rpc) -> Optional[int]:
    """baseFeePerGas of the latest block in wei, or None when it is missing, zero or unreadable."""
    try:
        block = rpc.call("eth_getBlockByNumber", ["latest", False])
    except RpcError:
        return None
    raw = block.get("baseFeePerGas") if isinstance(block, dict) else None
    if not isinstance(raw, str) or not raw.startswith("0x"):
        return None
    try:
        value = int(raw, 16)
    except ValueError:
        return None
    return value if value > 0 else None


def size(
    rpc: Rpc,
    sender: str,
    sponsor: str,
    call: Call,
    *,
    margin: float = 1.2,
    gas: int = DEFAULT_GAS,
    max_fee: int = DEFAULT_MAX_FEE,
    nonce: Optional[int] = None,
) -> Sizing:
    """Size one call for `sender` through `sponsor`.

    `gas` and `max_fee` are the request the caller would send today. They feed the comparison line, the
    node's gas estimate, and the fee cap when the base fee cannot be read.
    """
    if nonce is None:
        nonce = int(rpc.call("eth_getTransactionCount", [sender, "latest"]), 16)
    estimate = estimate_gas(rpc, build_context(sender, nonce, gas, max_fee, [call]), sponsor)
    cfg = policy_config(rpc, sponsor) if _has_policy_reads(sponsor) else {}
    gas_cap, fee_ceiling = cfg.get("max_gas_limit"), cfg.get("vault_max_gas_price_wei")

    adv = advise(sponsor, estimate, margin, gas_cap)
    notes: List[str] = []
    if gas_cap and recommend_gas(adv["baseline"], margin) > gas_cap:
        notes.append(f"the gas limit is held at the sponsor's cap of {gas_cap}")

    base_fee = latest_base_fee(rpc)
    if base_fee is None:
        fee = max_fee
        notes.append(f"the latest base fee could not be read, so the fee cap stays at {max_fee} wei")
    else:
        fee = BASE_FEE_FACTOR * base_fee
        notes.append(FEE_CAP_NOTE.format(factor=BASE_FEE_FACTOR))
    if fee_ceiling and fee > fee_ceiling:
        notes.append(f"the fee cap is held at the sponsor's gas-price cap of {fee_ceiling} wei")
        fee = fee_ceiling

    ctx = build_context(sender, nonce, adv["gas_limit"], fee, [call])
    res = preflight(rpc, ctx, sponsor)
    facts, verdict = res["facts"], res["verdict"]
    ok = verdict.outcome == Outcome.SPONSORED_OK
    reasons = list(verdict.reasons)
    if ok and base_fee is not None and fee < base_fee:
        ok = False
        reasons.insert(0, f"the fee cap {fee} wei is below the latest base fee {base_fee} wei, so the transaction would not be priced for inclusion")

    expected_fee = adv["baseline"] * min(fee, base_fee) if base_fee is not None else None
    return Sizing(
        sender=sender,
        sponsor=sponsor,
        ok=ok,
        outcome=verdict.outcome,
        reasons=reasons,
        notes=notes,
        gas_limit=adv["gas_limit"] if ok else None,
        max_fee_per_gas=fee if ok else None,
        reservation_wei=adv["gas_limit"] * fee if ok else None,
        expected_gas=adv["baseline"],
        expected_fee_wei=expected_fee,
        base_fee_wei=base_fee,
        decision=facts.decision,
        current_gas=gas,
        current_max_fee=max_fee,
        current_reservation_wei=gas * max_fee,
        tried_gas_limit=adv["gas_limit"],
        tried_max_fee=fee,
    )
