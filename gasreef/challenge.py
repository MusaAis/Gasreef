"""ChallengeSponsor reads: budgets, policy configuration, checkPayment preview, vault status.

Contract rules (public source in the organizers' kit): exactly one call, to the allowed target,
allowed selector, zero value, gas limit at most maxGasLimitPerTx; each sender spends its own
budget and approval reserves gasLimit x maxFeePerGas.
"""

from dataclasses import dataclass
from typing import Dict, Optional, Tuple

from .abi import PaymentContext, addr_word, encode_will_pay, keccak256, parse_words
from .networks import REGISTRY
from .rpc import Rpc, RpcError

DECISIONS = [
    "Approved",
    "Paused",
    "WrongChain",
    "SenderMismatch",
    "NotSingleCall",
    "WrongTarget",
    "NonZeroValue",
    "WrongSelector",
    "GasLimitTooHigh",
    "InsufficientBudget",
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
LOCKED_BALANCE_OF = selector("lockedBalanceOf(address)")  # SponsorRegistry; reads below
MAX_GAS_PRICE_OF = selector("maxGasPriceOf(address)")
WITHDRAWAL_OF = selector("withdrawalOf(address)")
QUOTA_RESERVED_TOPIC = "0x" + keccak256(b"QuotaReserved(address,uint64,uint256,uint256)").hex()


def _call(rpc: Rpc, to: str, data: str, block="latest"):
    try:
        return rpc.call("eth_call", [{"to": to, "data": data}, block])
    except RpcError:
        return None


def remaining_budget(rpc: Rpc, sponsor: str, account: str, block="latest") -> Optional[int]:
    words = parse_words(_call(rpc, sponsor, REMAINING_BUDGET + addr_word(account), block))
    return words[0] if words else None


def policy_config(rpc: Rpc, sponsor: str, block="latest") -> Dict:
    def w(sel):
        words = parse_words(_call(rpc, sponsor, sel, block))
        return words[0] if words else None

    vault = parse_words(_call(rpc, sponsor, VAULT_STATUS, block))
    target = w(ALLOWED_TARGET)
    sel = _call(rpc, sponsor, ALLOWED_SELECTOR, block)
    paused = w(PAUSED)
    return {
        "paused": None if paused is None else bool(paused),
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


@dataclass
class VaultRead:
    """The sponsor's vault as read from the chain (wei). `source` says which contract answered."""

    locked_wei: int
    max_gas_price_wei: int
    pending_exit_wei: int
    paused: Optional[bool]  # None when the pause state is not read for this source
    source: str  # "sponsor" (vaultStatus) or "registry"


def _registry_word(
    rpc: Rpc, selector_hex: str, sponsor: str, block="latest"
) -> Tuple[Optional[int], str]:
    try:
        words = parse_words(
            rpc.call(
                "eth_call", [{"to": REGISTRY, "data": selector_hex + addr_word(sponsor)}, block]
            )
        )
    except RpcError as e:
        return None, f"{selector_hex} on the registry: {e}"
    if not words:
        return None, f"{selector_hex} on the registry returned no value"
    return words[0], ""


def read_vault(
    rpc: Rpc, sponsor: str, cfg: Optional[Dict] = None, block="latest"
) -> Tuple[Optional[VaultRead], str]:
    """Read locked balance, gas-price cap, exit amount and (where it exists) the pause flag.

    With `cfg` (the result of `policy_config`) the sponsor's own `vaultStatus` and `paused` answer.
    Without it the SponsorRegistry answers `lockedBalanceOf`, `maxGasPriceOf` and `withdrawalOf`.
    Returns (None, why) when any needed value is missing: a missing value is never a default.
    """
    if cfg is not None:
        missing = [
            name
            for name, key in (("vaultStatus()", "vault_locked_wei"), ("paused()", "paused"))
            if cfg.get(key) is None
        ]
        if missing:
            return None, f"{' and '.join(missing)} on the sponsor returned no value"
        return (
            VaultRead(
                cfg["vault_locked_wei"],
                cfg["vault_max_gas_price_wei"],
                cfg["vault_pending_exit_wei"],
                bool(cfg["paused"]),
                "sponsor",
            ),
            "",
        )
    values = []
    for sel in (LOCKED_BALANCE_OF, MAX_GAS_PRICE_OF, WITHDRAWAL_OF):
        value, why = _registry_word(rpc, sel, sponsor, block)
        if value is None:
            return None, why
        values.append(value)
    return VaultRead(values[0], values[1], values[2], None, "registry"), ""
