"""ChallengeSponsor reads: budgets, policy configuration, checkPayment preview, vault status.

Contract rules (public source in the organizers' kit): exactly one call, to the allowed target,
allowed selector, zero value, gas limit at most maxGasLimitPerTx; each sender spends its own
budget and approval reserves gasLimit x maxFeePerGas.
"""
from typing import Dict, Optional, Tuple

from .abi import PaymentContext, addr_word, encode_will_pay, keccak256, parse_words
from .rpc import Rpc, RpcError

DECISIONS = [
    "Approved", "Paused", "WrongChain", "SenderMismatch", "NotSingleCall",
    "WrongTarget", "NonZeroValue", "WrongSelector", "GasLimitTooHigh", "InsufficientBudget",
]

_CTX = "(uint256,address,uint64,uint64,uint256,uint256,(address,uint256,bytes)[],bytes)"


def selector(sig: str) -> str:
    return "0x" + keccak256(sig.encode()).hex()[:8]


CHECK_PAYMENT = selector(f"checkPayment({_CTX})")
REMAINING_BUDGET = selector("remainingBudgetWei(address)")
GRANTED = selector("granted(address)")
PAUSED = selector("paused()")
ALLOWED_TARGET = selector("allowedTarget()")
ALLOWED_SELECTOR = selector("allowedSelector()")
MAX_GAS_LIMIT = selector("maxGasLimitPerTx()")
VAULT_STATUS = selector("vaultStatus()")
QUOTA_RESERVED_TOPIC = "0x" + keccak256(b"QuotaReserved(address,uint64,uint256,uint256)").hex()


def _call(rpc: Rpc, to: str, data: str, block="latest"):
    try:
        return rpc.call("eth_call", [{"to": to, "data": data}, block])
    except RpcError:
        return None


def remaining_budget(rpc: Rpc, sponsor: str, account: str, block="latest") -> Optional[int]:
    words = parse_words(_call(rpc, sponsor, REMAINING_BUDGET + addr_word(account), block))
    return words[0] if words else None


def policy_config(rpc: Rpc, sponsor: str) -> Dict:
    def w(sel):
        words = parse_words(_call(rpc, sponsor, sel))
        return words[0] if words else None

    vault = parse_words(_call(rpc, sponsor, VAULT_STATUS))
    target = w(ALLOWED_TARGET)
    sel = _call(rpc, sponsor, ALLOWED_SELECTOR)
    return {
        "paused": None if w(PAUSED) is None else bool(w(PAUSED)),
        "allowed_target": None if target is None else "0x" + format(target, "040x"),
        "allowed_selector": None if not sel else "0x" + sel[2:10],
        "max_gas_limit": w(MAX_GAS_LIMIT),
        "vault_locked_wei": vault[0] if len(vault) == 4 else None,
        "vault_max_gas_price_wei": vault[1] if len(vault) == 4 else None,
        "vault_pending_exit_wei": vault[2] if len(vault) == 4 else None,
    }


def check_payment(rpc: Rpc, sponsor: str, ctx: PaymentContext) -> Optional[Tuple[str, int, int]]:
    """Read-only preview: (decision name, reserveWei, remainingWei)."""
    data = CHECK_PAYMENT + encode_will_pay(ctx)[10:]
    try:
        res = rpc.call("eth_call", [{"from": ctx.sender, "to": sponsor, "data": data}, "latest"])
    except RpcError:
        return None
    words = parse_words(res)
    if len(words) < 3:
        return None
    d = words[0]
    return (DECISIONS[d] if d < len(DECISIONS) else f"Unknown({d})", words[1], words[2])


def decode_quota_reserved(log: dict) -> dict:
    d = log["data"][2:]
    w = [int(d[i : i + 64], 16) for i in range(0, len(d), 64)]
    return {
        "kind": "QuotaReserved",
        "sponsor": log["address"],
        "account": "0x" + log["topics"][1][-40:],
        "nonce": int(log["topics"][2], 16),
        "charged": w[0],
        "remaining": w[1],
    }


def vault_status(rpc: Rpc, sponsor: str, block="latest") -> Optional[Dict]:
    """The sponsor's vault at a block: locked balance, gas-price cap, pending exit (wei)."""
    w = parse_words(_call(rpc, sponsor, VAULT_STATUS, block))
    if len(w) < 3:
        return None
    return {"locked_wei": w[0], "max_gas_price_wei": w[1], "pending_exit_wei": w[2]}
