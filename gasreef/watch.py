"""Pool monitor: vault level, per-account budgets, burn rate and time to depletion for the ChallengeSponsor.

Burn comes from two readings of the sponsor's own vaultStatus (now and `window` blocks ago) and from the
QuotaReserved logs in the same window. Everything is read-only.
"""
from typing import Dict, List, Optional

from .challenge import QUOTA_RESERVED_TOPIC, decode_quota_reserved, policy_config, remaining_budget, vault_status
from .rpc import Rpc, RpcError

LOG_SPAN = 1000  # eth_getLogs block span allowed by the Atlantic RPCs


def _p(wei) -> str:
    return "n/a" if wei is None else f"{wei / 1e18:.9f} PROS"


def _dur(hours: Optional[float]) -> str:
    if hours is None:
        return "no recent use"
    if hours < 48:
        return f"{hours:.1f} h"
    return f"{hours / 24:.1f} days" if hours / 24 <= 365 else "more than a year"


def _timestamp(rpc: Rpc, block: int) -> Optional[int]:
    try:
        b = rpc.call("eth_getBlockByNumber", [hex(block), False])
        return int(b["timestamp"], 16) if b else None
    except RpcError:
        return None


def reservations(rpc: Rpc, sponsor: str, start: int, end: int):
    out, failed = [], 0
    for lo in range(start, end + 1, LOG_SPAN):
        hi = min(lo + LOG_SPAN - 1, end)
        try:
            logs = rpc.call("eth_getLogs", [{"address": sponsor, "fromBlock": hex(lo), "toBlock": hex(hi), "topics": [QUOTA_RESERVED_TOPIC]}])
        except RpcError:
            failed += 1
            continue
        out.extend(decode_quota_reserved(lg) for lg in logs or [])
    return out, failed


def collect(rpc: Rpc, sponsor: str, accounts: Dict[str, str], window: int, gas: int, gas_price: int = 10**9) -> dict:
    latest = int(rpc.call("eth_blockNumber"), 16)
    start = max(0, latest - window)
    t_end, t_start = _timestamp(rpc, latest), _timestamp(rpc, start)
    secs = t_end - t_start if t_end is not None and t_start is not None and t_end > t_start else None
    per_hour = (lambda wei: wei * 3600 / secs) if secs else (lambda wei: None)
    cfg = policy_config(rpc, sponsor)
    now, then = vault_status(rpc, sponsor), vault_status(rpc, sponsor, hex(start))
    logs, failed = reservations(rpc, sponsor, start + 1, latest)
    by_acct: Dict[str, dict] = {}
    for e in logs:
        r = by_acct.setdefault(e["account"].lower(), {"count": 0, "reserved_wei": 0})
        r["count"] += 1
        r["reserved_wei"] += e["charged"]
    vault = {"locked_wei": now and now["locked_wei"], "max_gas_price_wei": now and now["max_gas_price_wei"],
             "pending_exit_wei": now and now["pending_exit_wei"], "paused": cfg.get("paused")}
    burn = None
    if now and then:
        burn = then["locked_wei"] - now["locked_wei"]
        vault["burn_wei"], vault["burn_wei_per_hour"] = burn, per_hour(burn)
        rate = vault["burn_wei_per_hour"]
        vault["hours_to_empty"] = now["locked_wei"] / rate if rate and rate > 0 else None
    call_cost = gas * gas_price
    accts = []
    for label, addr in accounts.items():
        b = remaining_budget(rpc, sponsor, addr)
        used = by_acct.get(addr.lower(), {"count": 0, "reserved_wei": 0})
        rate = per_hour(used["reserved_wei"])
        accts.append({"label": label, "address": addr, "budget_wei": b,
                      "calls_left": None if b is None else b // call_cost,
                      "recent_reservations": used["count"], "recent_reserved_wei": used["reserved_wei"],
                      "reserved_wei_per_hour": rate, "hours_to_empty": b / rate if b and rate else None})
    return {"sponsor": sponsor, "block": latest, "window_blocks": latest - start, "window_seconds": secs,
            "seconds_per_block": secs / (latest - start) if secs and latest > start else None,
            "gas_per_call": gas, "gas_price_wei": gas_price, "vault": vault, "accounts": accts,
            "reservations_in_window": len(logs), "reserved_wei_in_window": sum(e["charged"] for e in logs),
            "log_windows_failed": failed,
            "other_accounts": [{"address": a, **v} for a, v in sorted(by_acct.items(), key=lambda kv: -kv[1]["reserved_wei"])
                               if a not in {x.lower() for x in accounts.values()}][:5]}


def alerts(rep: dict, min_calls: int, min_vault_wei: int, alert_empty: bool = True, allow_empty=()) -> List[str]:
    """Alert lines. Anything that could not be read is an alert: unknown is not healthy."""
    out, v = [], rep["vault"]
    if v.get("paused") is None:
        out.append("the paused state could not be read")
    elif v["paused"]:
        out.append("the sponsor is paused")
    if v.get("pending_exit_wei"):
        out.append(f"the vault has a pending exit of {_p(v['pending_exit_wei'])}")
    if v.get("locked_wei") is None:
        out.append("the vault could not be read")
    else:
        if v["locked_wei"] < min_vault_wei:
            out.append(f"vault locked {_p(v['locked_wei'])} is below {_p(min_vault_wei)}")
        if "burn_wei" not in v:
            out.append("the past vault balance could not be read, so burn is unknown")
    if rep.get("log_windows_failed"):
        out.append(f"{rep['log_windows_failed']} log windows failed, so usage is undercounted")
    for a in rep["accounts"]:
        if a["budget_wei"] is None:
            out.append(f"{a['label']}: budget could not be read")
        elif a["budget_wei"] == 0:
            if alert_empty and a["label"] not in allow_empty:
                out.append(f"{a['label']}: no budget left")
        elif a["calls_left"] < min_calls:
            out.append(f"{a['label']}: {a['calls_left']} calls left, below {min_calls}")
    return out


def format_report(rep: dict) -> str:
    v = rep["vault"]
    spb = rep["seconds_per_block"]
    L = [f"sponsor {rep['sponsor']}  block {rep['block']}",
         f"window {rep['window_blocks']} blocks" + (f" = {rep['window_seconds']} s ({spb:.2f} s/block)" if spb else " (block times unavailable)"),
         f"vault: locked {_p(v['locked_wei'])}, gas-price cap {v['max_gas_price_wei']} wei, pending exit {_p(v['pending_exit_wei'])}, paused {v['paused']}"]
    if "burn_wei" in v:
        burn, rate = v["burn_wei"], v["burn_wei_per_hour"]
        sign = "-" if burn > 0 else "+" if burn < 0 else ""
        line = f"vault change over the window: {sign}{_p(abs(burn))}"
        if rate is not None and rate > 0:
            line += f" ({_p(rate)}/h); at this rate it empties in {_dur(v['hours_to_empty'])}"
        elif rate is not None:
            line += "; no net drain in the window"
        L.append(line)
    L.append(f"quota reservations in the window: {rep['reservations_in_window']} ({_p(rep['reserved_wei_in_window'])} reserved)"
             + (f"; {rep['log_windows_failed']} log windows failed" if rep["log_windows_failed"] else ""))
    for a in rep["accounts"]:
        if a["budget_wei"] == 0:
            L.append(f"  {a['label']} {a['address']}  no budget")
            continue
        L.append(f"  {a['label']} {a['address']}  budget {_p(a['budget_wei'])} = {a['calls_left']} calls at gas {rep['gas_per_call']}; "
                 f"{a['recent_reservations']} recent reservations; "
                 + (f"budget empties in {_dur(a['hours_to_empty'])} at this rate" if a["hours_to_empty"] is not None else "no recent use, so no depletion estimate"))
    for o in rep["other_accounts"]:
        L.append(f"  other {o['address']}  {o['count']} reservations, {_p(o['reserved_wei'])} reserved")
    return "\n".join(L)
