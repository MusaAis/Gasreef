"""Preflight: gather facts with read-only calls, then decide.

Every read and simulation ends in one of three states. A value that cannot be read is
recorded in `Facts.unknown_reads`, never replaced by a default, and the verdict becomes UNKNOWN.
"""

from dataclasses import replace
from typing import List, Optional, Tuple

from . import checks as checklist
from .abi import (
    ALLOWANCE_OF_SELECTOR,
    Call,
    PaymentContext,
    addr_word,
    encode_will_pay,
    parse_words,
)
from .challenge import check_payment, policy_config, read_vault, remaining_budget
from .decide import Facts, Verdict, predict
from .gas import measured_max
from .networks import CHAIN_ID, CORE_SPONSOR, WARMUP_SPONSOR
from .rpc import Rpc, RpcError
from .simclass import SimStatus
from .vault import DEFAULT_GAS_UNITS, judge_vault

NOT_APPLICABLE = "NOT_APPLICABLE"
MULTI_CALL = "more than one call cannot be simulated"


def build_context(
    sender: str,
    nonce: int,
    gas: int,
    max_fee: int,
    calls: List[Call],
    max_priority_fee: int = 0,
    payer_data: bytes = b"",
) -> PaymentContext:
    return PaymentContext(
        CHAIN_ID, sender, nonce, gas, max_fee, max_priority_fee, calls, payer_data
    )


def _why(e: RpcError) -> str:
    return f"{e.code}: {e.message}"


def simulate(rpc: Rpc, params: dict, block="latest") -> Tuple[SimStatus, str]:
    """One eth_call as a three-way result. A malformed or missing value is UNKNOWN."""
    try:
        res = rpc.call("eth_call", [params, block])
    except RpcError as e:
        return e.sim_status, _why(e)
    if not isinstance(res, str) or not res.startswith("0x"):
        return SimStatus.UNKNOWN, "the node returned no usable value"
    return SimStatus.SUCCEEDED, ""


def target_params(ctx: PaymentContext, call: Call) -> dict:
    """The plain call: what the application would see from the sender."""
    return {
        "from": ctx.sender,
        "to": call.to,
        "data": "0x" + call.data.hex(),
        "value": hex(call.value),
    }


def sponsored_params(ctx: PaymentContext, call: Call, sponsor: str) -> dict:
    """The call with the fields the signed transaction carries."""
    return dict(
        target_params(ctx, call),
        gas=hex(ctx.gas),
        maxFeePerGas=hex(ctx.max_fee_per_gas),
        maxPriorityFeePerGas=hex(ctx.max_priority_fee_per_gas),
        payer=sponsor,
        payerData="0x" + ctx.payer_data.hex(),
    )


def estimate_gas_checked(
    rpc: Rpc, ctx: PaymentContext, sponsor: str, ceiling: Optional[int] = None
) -> Tuple[Optional[int], SimStatus, str]:
    """eth_estimateGas for the single call, sized as a sponsored transaction.

    The sponsored estimate carries a gas ceiling: `ceiling`, else the gas limit of `ctx`. Without
    one the node applies its own default, which the sponsor's gas cap declines. A plain estimate
    (no payer) is tried only when the node cannot take a payer at all. After a revert it is not
    tried, because it would hide the sponsor's decision and returns a smaller number.
    """
    if len(ctx.calls) != 1:
        return None, SimStatus.UNKNOWN, MULTI_CALL
    c = ctx.calls[0]
    base = {
        "from": ctx.sender,
        "to": c.to,
        "data": "0x" + c.data.hex(),
        "value": hex(c.value),
        "maxFeePerGas": hex(ctx.max_fee_per_gas),
        "maxPriorityFeePerGas": hex(ctx.max_priority_fee_per_gas),
    }
    sponsored = {
        "gas": hex(ceiling or ctx.gas),
        "payer": sponsor,
        "payerData": "0x" + ctx.payer_data.hex(),
    }
    worst, why = SimStatus.UNKNOWN, ""
    for extra in (sponsored, {}):
        try:
            value = rpc.call("eth_estimateGas", [dict(base, **extra), "latest"])
            if isinstance(value, str) and value.startswith("0x"):
                return int(value, 16), SimStatus.SUCCEEDED, ""
            why = "the node returned no usable value"
        except RpcError as e:
            why = _why(e)
            if e.sim_status is SimStatus.EXEC_FAILED:
                return None, SimStatus.EXEC_FAILED, why
    return None, worst, why


def estimate_gas(
    rpc: Rpc, ctx: PaymentContext, sponsor: str, ceiling: Optional[int] = None
) -> Optional[int]:
    """eth_estimateGas for the single call, passing the payer so the node sizes a sponsored tx."""
    return estimate_gas_checked(rpc, ctx, sponsor, ceiling)[0]


def read_pending_nonce(rpc: Rpc, sender: str) -> Tuple[Optional[int], str]:
    """The sender's next nonce with block tag "pending". (value, why)."""
    try:
        value = rpc.call("eth_getTransactionCount", [sender, "pending"])
        return int(value, 16), ""
    except RpcError as e:
        return None, _why(e)
    except (TypeError, ValueError):
        return None, "the node returned no usable value"


def resolve_nonce(
    rpc: Rpc, sender: str, nonce: Optional[int] = None
) -> Tuple[int, Optional[int], str]:
    """(nonce to use, node's next nonce or None, read error): max(nonce, node's next)."""
    pending, error = read_pending_nonce(rpc, sender)
    given = 0 if nonce is None else nonce
    return (given if pending is None else max(given, pending)), pending, error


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


def _read_chain(rpc: Rpc, facts: Facts) -> None:
    try:
        facts.chain_id_seen = int(rpc.call("eth_chainId"), 16)
    except RpcError as e:
        facts.unknown_reads["chain"] = _why(e)
    except (TypeError, ValueError):
        facts.unknown_reads["chain"] = "the node returned no usable value"


def _read_activation(rpc: Rpc, ctx: PaymentContext, facts: Facts) -> None:
    try:
        proof = rpc.call("eth_getProof", [ctx.sender, [], "latest"])
    except RpcError as e:
        facts.unknown_reads["activated"] = _why(e)
        return
    if isinstance(proof, dict) and proof.get("isExist") is not None:
        facts.account_exists = bool(proof["isExist"])
    else:
        facts.unknown_reads["activated"] = "eth_getProof returned no isExist field"


def _read_vault(
    rpc: Rpc,
    sponsor: str,
    facts: Facts,
    cfg: Optional[dict],
    gas_units: int,
    min_vault_wei: Optional[int],
) -> None:
    vault, why = read_vault(rpc, sponsor, cfg)
    if vault is None:
        facts.unknown_reads["vault"] = why
        return
    # A sponsor's own pause is its decision (checkPayment returns Paused), not a node refusal,
    # so it is not judged here. The web page applies the same rule.
    verdict = judge_vault(
        vault.locked_wei, vault.max_gas_price_wei, 0, False, gas_units, min_vault_wei
    )
    facts.vault_status, facts.vault_reason = verdict.status, verdict.reason
    facts.vault_locked_wei, facts.vault_water_wei = vault.locked_wei, verdict.water_level_wei
    facts.vault_exit_wei, facts.vault_paused, facts.vault_source = (
        vault.pending_exit_wei,
        vault.paused,
        vault.source,
    )
    facts.vault_cap, facts.gas_units = vault.max_gas_price_wei, gas_units


def _read_simulations(rpc: Rpc, ctx: PaymentContext, sponsor: str, facts: Facts) -> None:
    if all(not c.data for c in ctx.calls):
        facts.target_sim, facts.app_call_reverts = (
            NOT_APPLICABLE,
            False,
        )  # plain transfers cannot revert
    elif len(ctx.calls) != 1:
        facts.target_sim, facts.target_sim_detail = SimStatus.UNKNOWN.value, MULTI_CALL
    else:
        status, why = simulate(rpc, target_params(ctx, ctx.calls[0]))
        facts.target_sim, facts.target_sim_detail = status.value, why
        facts.app_call_reverts = {SimStatus.SUCCEEDED: False, SimStatus.EXEC_FAILED: True}.get(
            status
        )
    if len(ctx.calls) != 1:
        facts.sponsored_sim, facts.sponsored_sim_detail = SimStatus.UNKNOWN.value, MULTI_CALL
    else:
        status, why = simulate(rpc, sponsored_params(ctx, ctx.calls[0], sponsor))
        facts.sponsored_sim, facts.sponsored_sim_detail = status.value, why


def collect_facts(
    rpc: Rpc,
    ctx: PaymentContext,
    sponsor: str,
    *,
    gas_units: int = DEFAULT_GAS_UNITS,
    min_vault_wei: Optional[int] = None,
    nonce_given: Optional[int] = None,
    nonce_pending: Optional[int] = None,
    nonce_error: str = "",
) -> Facts:
    facts = Facts(None, None, ctx.gas * ctx.max_fee_per_gas, require_all=True)
    facts.max_fee, facts.gas_limit = ctx.max_fee_per_gas, ctx.gas
    facts.nonce_given, facts.nonce_pending, facts.nonce_used = nonce_given, nonce_pending, ctx.nonce
    if nonce_pending is None:
        facts.unknown_reads["nonce"] = nonce_error or "the node's next nonce was not read"
    _read_chain(rpc, facts)
    _read_activation(rpc, ctx, facts)

    will_error = ""
    try:
        words = parse_words(
            rpc.call(
                "eth_call",
                [{"from": ctx.sender, "to": sponsor, "data": encode_will_pay(ctx)}, "latest"],
            )
        )
        facts.willpay = words[0] if words else None
    except RpcError as e:
        will_error = _why(e)

    if sponsor.lower() == WARMUP_SPONSOR.lower():
        try:
            words = parse_words(
                rpc.call(
                    "eth_call",
                    [
                        {"to": sponsor, "data": ALLOWANCE_OF_SELECTOR + addr_word(ctx.sender)},
                        "latest",
                    ],
                )
            )
            facts.allowance_remaining = words[0] if words else None
            if not words:
                facts.unknown_reads["quota"] = "allowanceOf returned no value"
        except RpcError as e:
            facts.unknown_reads["quota"] = _why(e)

    has_policy = sponsor.lower() not in (
        WARMUP_SPONSOR.lower(),
        CORE_SPONSOR.lower(),
    )  # ChallengeSponsor-style views
    cfg: Optional[dict] = None
    if has_policy:
        cp = check_payment(rpc, sponsor, ctx)
        if cp:
            facts.decision, facts.willpay = cp[0], 1 if cp[0] == "Approved" else 0
            facts.allowance_remaining = cp[2]
        else:
            # This sponsor's decision comes from checkPayment. willPay is not a substitute.
            facts.willpay, will_error = None, "checkPayment gave no readable answer"
            facts.allowance_remaining = remaining_budget(rpc, sponsor, ctx.sender)
            if facts.allowance_remaining is None:
                facts.unknown_reads["quota"] = "remainingBudgetWei gave no readable answer"
        cfg = policy_config(rpc, sponsor)
        facts.max_gas_limit = cfg.get("max_gas_limit")
    if facts.decision is None and facts.willpay is None:
        facts.unknown_reads["sponsor-decision"] = will_error or "willPay returned no value"
    _read_vault(rpc, sponsor, facts, cfg, gas_units, min_vault_wei)
    facts.base_fee = latest_base_fee(rpc)
    if facts.base_fee is None:
        facts.unknown_reads["base-fee"] = "the latest block gave no usable baseFeePerGas"

    _read_simulations(rpc, ctx, sponsor, facts)
    facts.measured_gas = measured_max(sponsor)
    if facts.decision in (None, "Approved"):
        facts.estimated_gas, status, _ = estimate_gas_checked(
            rpc, ctx, sponsor, facts.max_gas_limit
        )
        facts.estimate_status = status.value
    return facts


def preflight(
    rpc: Rpc,
    ctx: PaymentContext,
    sponsor: str,
    *,
    payer_data: Optional[bytes] = None,
    nonce: Optional[int] = None,
    gas_units: int = DEFAULT_GAS_UNITS,
    min_vault_wei: Optional[int] = None,
) -> dict:
    """Predict the outcome of sending `ctx` through `sponsor`. Nothing is signed or sent.

    The nonce used is max(nonce, the node's next nonce). `payer_data` replaces the context's
    bytes when
    given. The returned `ctx` carries the values that were checked: sign exactly that.
    """
    given = ctx.nonce if nonce is None else nonce
    pending, error = read_pending_nonce(rpc, ctx.sender)
    used = given if pending is None else max(given, pending)
    ctx = replace(ctx, nonce=used, payer_data=ctx.payer_data if payer_data is None else payer_data)
    facts = collect_facts(
        rpc,
        ctx,
        sponsor,
        gas_units=gas_units,
        min_vault_wei=min_vault_wei,
        nonce_given=given,
        nonce_pending=pending,
        nonce_error=error,
    )
    verdict: Verdict = predict(facts)
    results = checklist.evaluate(facts)
    return {
        "facts": facts,
        "verdict": verdict,
        "ctx": ctx,
        **checklist.report(facts, verdict.outcome.value, results),
    }
