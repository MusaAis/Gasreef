"""Preflight: gather facts with read-only calls, then decide."""
from typing import List

from .abi import ALLOWANCE_OF_SELECTOR, Call, PaymentContext, addr_word, encode_will_pay, parse_words
from .gas import measured_max
from .decide import Facts, Verdict, predict
from .challenge import check_payment, policy_config, remaining_budget
from .networks import CHAIN_ID, CORE_SPONSOR, WARMUP_SPONSOR
from .rpc import Rpc, RpcError


def build_context(sender: str, nonce: int, gas: int, max_fee: int, calls: List[Call], max_priority_fee: int = 0, payer_data: bytes = b"") -> PaymentContext:
    return PaymentContext(CHAIN_ID, sender, nonce, gas, max_fee, max_priority_fee, calls, payer_data)


def estimate_gas(rpc: Rpc, ctx: PaymentContext, sponsor: str):
    """eth_estimateGas for the single call, passing the payer so the node sizes a sponsored tx."""
    if len(ctx.calls) != 1:
        return None
    c = ctx.calls[0]
    base = {"from": ctx.sender, "to": c.to, "data": "0x" + c.data.hex(), "value": hex(c.value),
            "maxFeePerGas": hex(ctx.max_fee_per_gas), "maxPriorityFeePerGas": hex(ctx.max_priority_fee_per_gas)}
    for extra in ({"payer": sponsor, "payerData": "0x" + ctx.payer_data.hex()}, {}):
        try:
            return int(rpc.call("eth_estimateGas", [dict(base, **extra), "latest"]), 16)
        except RpcError:
            continue
    return None


def collect_facts(rpc: Rpc, ctx: PaymentContext, sponsor: str) -> Facts:
    exists = None
    try:
        proof = rpc.call("eth_getProof", [ctx.sender, [], "latest"])
        if isinstance(proof, dict) and proof.get("isExist") is not None:
            exists = bool(proof["isExist"])
    except RpcError:
        pass
    willpay = None
    try:
        res = rpc.call("eth_call", [{"from": ctx.sender, "to": sponsor, "data": encode_will_pay(ctx)}, "latest"])
        words = parse_words(res)
        willpay = words[0] if words else None
    except RpcError:
        pass
    allowance = None
    if sponsor.lower() == WARMUP_SPONSOR.lower():
        try:
            words = parse_words(rpc.call("eth_call", [{"to": sponsor, "data": ALLOWANCE_OF_SELECTOR + addr_word(ctx.sender)}, "latest"]))
            allowance = words[0] if words else None
        except RpcError:
            pass
    reverts = None
    if all(not c.data for c in ctx.calls):
        reverts = False  # plain transfers cannot revert at application level
    elif len(ctx.calls) == 1:
        c = ctx.calls[0]
        try:
            rpc.call("eth_call", [{"from": ctx.sender, "to": c.to, "data": "0x" + c.data.hex(), "value": hex(c.value)}, "latest"])
            reverts = False
        except RpcError as e:
            reverts = True if e.is_revert else None
    facts = Facts(exists, willpay, ctx.gas * ctx.max_fee_per_gas, allowance, reverts)
    facts.max_fee, facts.gas_limit = ctx.max_fee_per_gas, ctx.gas
    if sponsor.lower() not in (WARMUP_SPONSOR.lower(), CORE_SPONSOR.lower()):  # ChallengeSponsor-style views, if present
        cp = check_payment(rpc, sponsor, ctx)
        if cp:
            facts.decision, facts.willpay = cp[0], 1 if cp[0] == "Approved" else 0
            facts.allowance_remaining = cp[2]
        cfg = policy_config(rpc, sponsor)
        facts.vault_cap, facts.max_gas_limit = cfg.get("vault_max_gas_price_wei"), cfg.get("max_gas_limit")
    facts.measured_gas = measured_max(sponsor)
    if facts.decision in (None, "Approved"):
        facts.estimated_gas = estimate_gas(rpc, ctx, sponsor)
    return facts


def preflight(rpc: Rpc, ctx: PaymentContext, sponsor: str) -> dict:
    facts = collect_facts(rpc, ctx, sponsor)
    return {"facts": facts, "verdict": predict(facts)}
