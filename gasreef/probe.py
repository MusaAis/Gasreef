"""Policy probe: ask a sponsor's willPay about many request variants (eth_call only).

Nothing is sent and no quota is consumed. The answers show which requests a
sponsor accepts: gas cap, value, target, selector and identity claims.
"""

from typing import Dict, List, Optional, Tuple

from .abi import Call, PaymentContext, encode_will_pay, parse_words
from .networks import APP_RUN_SELECTOR, CHAIN_ID, REFERENCE_APP
from .rpc import Rpc, RpcError


def run_data(n: int) -> bytes:
    return bytes.fromhex(APP_RUN_SELECTOR[2:]) + n.to_bytes(32, "big")


def will_pay(rpc: Rpc, sponsor: str, ctx: PaymentContext) -> Optional[int]:
    try:
        words = parse_words(
            rpc.call(
                "eth_call",
                [{"from": ctx.sender, "to": sponsor, "data": encode_will_pay(ctx)}, "latest"],
            )
        )
        return words[0] if words else None
    except RpcError:
        return None


def find_gas_cap(
    rpc: Rpc,
    sponsor: str,
    sender: str,
    nonce: int,
    calls: List[Call],
    max_fee: int,
    start: int = 100_000,
    limit: int = 100_000_000,
) -> Tuple[Optional[int], Optional[int]]:
    """Return (largest accepted gas, smallest rejected gas) found,
    or (None, ...) if even `start` is rejected."""

    def ok(g):
        return (
            will_pay(rpc, sponsor, PaymentContext(CHAIN_ID, sender, nonce, g, max_fee, 0, calls))
            == 1
        )

    if not ok(start):
        return None, start
    lo, hi = start, None
    g = start
    while g < limit:
        g *= 2
        if ok(g):
            lo = g
        else:
            hi = g
            break
    if hi is None:
        return lo, None
    while hi - lo > 1000:
        mid = (lo + hi) // 2
        if ok(mid):
            lo = mid
        else:
            hi = mid
    return lo, hi


def probe_policy(
    rpc: Rpc,
    sponsor: str,
    label: str,
    accounts: Dict[str, str],
    nonce: int,
    gas: int = 150_000,
    max_fee: int = 10**9,
) -> List[Tuple[str, Optional[int], str]]:
    me = accounts[label]
    app = Call(REFERENCE_APP, 0, run_data(1))
    rows: List[Tuple[str, Optional[int], str]] = []

    def ask(name, tag, sender=me, calls=None, g=gas, payer_data=b""):
        ctx = PaymentContext(CHAIN_ID, sender, nonce, g, max_fee, 0, calls or [app], payer_data)
        rows.append((name, will_pay(rpc, sponsor, ctx), tag))

    ask(f"{label}: reference app run(1), gas {gas}", "baseline")
    ask(
        f"{label}: reference app run(0) (app would revert)",
        "app_revert",
        calls=[Call(REFERENCE_APP, 0, run_data(0))],
    )
    ask(
        f"{label}: reference app ping()",
        "ping",
        calls=[Call(REFERENCE_APP, 0, bytes.fromhex("5c36b186"))],
    )
    ask(
        f"{label}: unknown selector 0xdeadbeef",
        "unknown_selector",
        calls=[Call(REFERENCE_APP, 0, bytes.fromhex("deadbeef"))],
    )
    ask(f"{label}: nonzero value 1 wei", "value", calls=[Call(REFERENCE_APP, 1, run_data(1))])
    ask(f"{label}: different target (self)", "other_target", calls=[Call(me, 0, run_data(1))])
    ask(f"{label}: no call data (self-send)", "empty", calls=[Call(me, 0, b"")])
    for g in (30_000, 500_000, 5_000_000):
        ask(f"{label}: gas limit {g}", "gas_high" if g >= 500_000 else "gas_low", g=g)
    for other, addr in accounts.items():
        if other == label:
            continue
        ask(f"{other} sends run(1)", "other_sender", sender=addr)
        ask(
            f"{other} claims {label} via payerData (20 bytes)",
            "claim",
            sender=addr,
            payer_data=bytes.fromhex(me[2:]),
        )
        ask(
            f"{other} claims {label} via payerData (32 bytes)",
            "claim",
            sender=addr,
            payer_data=bytes.fromhex("00" * 12 + me[2:]),
        )
    return rows


def summarize(rows, gas_cap=(None, None)) -> List[str]:
    """Plain statements derived from the probe rows.
    willPay is one layer; other layers may apply."""
    by: dict = {}
    for _, verdict, tag in rows:
        by.setdefault(tag, []).append(verdict)

    def approved(tag):
        return bool(by.get(tag)) and all(v == 1 for v in by[tag])

    def rejected(tag):
        return bool(by.get(tag)) and all(v == 0 for v in by[tag])

    out = []
    if approved("other_sender"):
        out.append(
            "willPay approves requests from every sender tested, including accounts with no "
            "authorization record; it does not check the sender."
        )
    if approved("claim"):
        out.append(
            "willPay ignores payerData: a claim of another account's identity is not checked by "
            "willPay."
        )
    if approved("unknown_selector") and approved("ping"):
        out.append("willPay approves any function selector on the allowlisted target.")
    if approved("value"):
        out.append("willPay approves a nonzero value.")
    lo, hi = gas_cap
    if approved("gas_high") and hi is None and lo:
        out.append(
            f"No per-call gas cap seen up to {lo} gas. Quota is charged on gas limit x "
            "maxFeePerGas, so one request can reserve a very large share of a quota."
        )
    elif lo and hi:
        out.append(f"Gas cap: about {lo} gas accepted, about {hi} rejected.")
    if rejected("other_target") or rejected("empty"):
        out.append("willPay rejects targets that are not allowlisted.")
    if approved("app_revert"):
        out.append(
            "willPay approves a call that will revert (run(0)); the revert is only visible when "
            "the transaction executes."
        )
    out.append(
        "These are statements about willPay only. A sponsor may be designed this way (for "
        "example a target allowlist with no per-sender quota), and the node or registry may "
        "enforce more. Compare with the sponsor's documented policy and confirm with a real send."
    )
    return out
