"""Preflight: gather facts with read-only calls, then decide."""
from typing import List

from .abi import ALLOWANCE_OF_SELECTOR, Call, PaymentContext, addr_word, encode_will_pay, parse_words
from .decide import Facts, Verdict, predict
from .networks import CHAIN_ID, WARMUP_SPONSOR
from .rpc import Rpc, RpcError


def build_context(sender: str, nonce: int, gas: int, max_fee: int, calls: List[Call], max_priority_fee: int = 0, payer_data: bytes = b"") -> PaymentContext:
    return PaymentContext(CHAIN_ID, sender, nonce, gas, max_fee, max_priority_fee, calls, payer_data)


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
    return Facts(exists, willpay, ctx.gas * ctx.max_fee_per_gas, allowance, reverts)


def preflight(rpc: Rpc, ctx: PaymentContext, sponsor: str) -> dict:
    facts = collect_facts(rpc, ctx, sponsor)
    return {"facts": facts, "verdict": predict(facts)}
