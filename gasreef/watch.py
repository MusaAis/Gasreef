"""Pool monitor: vault level, per-account budgets, burn rate and time to depletion.

Burn comes from two readings of the sponsor's own vaultStatus (now and `window` blocks ago) and from
the QuotaReserved logs in the same window. Everything is read-only.

`evaluate` turns a report into one status (`OK`, `WARN`, `BLOCKED` or `UNKNOWN`). The vault rule is
`vault.judge_vault`: the sponsor stops approving when the locked balance falls below the estimated
water level, so a vault that still holds 100 PROS can be blocked.
"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .challenge import (
    QUOTA_RESERVED_TOPIC,
    decode_quota_reserved,
    policy_config,
    read_vault,
    remaining_budget,
    vault_status,
)
from .events import SPONSORED_TOPIC, TARGETED_SPONSORED_TOPIC
from .abi import addr_word, parse_words
from .networks import CHALLENGE_SPONSOR, CORE_SPONSOR, WARMUP_SPONSOR
from .rpc import Rpc, RpcError
from .vault import BLOCKED, DEFAULT_GAS_UNITS, OK, WARN, VaultVerdict, judge_vault

LOG_SPAN = 1000  # eth_getLogs block span allowed by the Atlantic RPCs
UNKNOWN = "UNKNOWN"  # a read the verdict needs failed

# Process exit codes of the watch command.
EXIT_CODES = {OK: 0, WARN: 2, BLOCKED: 3, UNKNOWN: 4}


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
    out: list = []
    failed = 0
    for lo in range(start, end + 1, LOG_SPAN):
        hi = min(lo + LOG_SPAN - 1, end)
        flt = {"address": sponsor, "fromBlock": hex(lo), "toBlock": hex(hi),
               "topics": [QUOTA_RESERVED_TOPIC]}
        try:
            logs = rpc.call("eth_getLogs", [flt])
        except RpcError:
            failed += 1
            continue
        out.extend(decode_quota_reserved(lg) for lg in logs or [])
    return out, failed


def sponsor_kind(sponsor: str) -> str:
    lowered = sponsor.lower()
    if lowered == WARMUP_SPONSOR.lower():
        return "warmup"
    if lowered == CORE_SPONSOR.lower():
        return "core"
    if lowered == CHALLENGE_SPONSOR.lower():
        return "challenge"
    return "challenge"


def allowance(rpc: Rpc, sponsor: str, account: str, block="latest") -> Optional[int]:
    """Read FaucetSponsor allowanceOf(address). Unknown reads stay unknown."""
    try:
        words = parse_words(
            rpc.call(
                "eth_call",
                [{"to": sponsor, "data": "0xbfd2385e" + addr_word(account)}, block],
            )
        )
        return words[0] if words else None
    except RpcError:
        return None


def approval_topic(kind: str) -> str:
    if kind == "warmup":
        return SPONSORED_TOPIC
    if kind == "core":
        return TARGETED_SPONSORED_TOPIC
    return QUOTA_RESERVED_TOPIC


def decode_approval(kind: str, log: dict) -> dict:
    if kind == "challenge":
        event = decode_quota_reserved(log)
    elif kind == "warmup":
        data = log["data"][2:]
        words = [int(data[i:i + 64], 16) for i in range(0, len(data), 64)]
        event = {
            "account": "0x" + log["topics"][1][-40:],
            "charged": words[1],
            "nonce": words[0],
        }
    else:
        event = {
            "account": "0x" + log["topics"][1][-40:] if len(log.get("topics", [])) > 1 else "",
            "charged": None,
            "nonce": None,
        }
    return event


def approval_logs(rpc: Rpc, sponsor: str, kind: str, start: int, end: int):
    out: list = []
    failed = 0
    topic = approval_topic(kind)
    for lo in range(start, end + 1, LOG_SPAN):
        hi = min(lo + LOG_SPAN - 1, end)
        flt = {
            "address": sponsor,
            "fromBlock": hex(lo),
            "toBlock": hex(hi),
            "topics": [topic],
        }
        try:
            logs = rpc.call("eth_getLogs", [flt])
        except RpcError:
            failed += 1
            continue
        out.extend(decode_approval(kind, lg) for lg in (logs or []))
    return out, failed


def collect(
    rpc: Rpc,
    sponsor: str,
    accounts: Dict[str, str],
    window: int,
    gas: int,
    gas_price: int = 10**9,
    block: Optional[int] = None,
) -> dict:
    kind = sponsor_kind(sponsor)
    if block is None:
        try:
            latest = int(rpc.call("eth_blockNumber"), 16)
        except RpcError:
            raise
        except (TypeError, ValueError):
            latest = 0
            block_read_failed = True
        else:
            block_read_failed = False
    else:
        if block < 0:
            raise ValueError("block must be non-negative")
        latest = block
        block_read_failed = False
    start = max(0, latest - window)
    t_end, t_start = _timestamp(rpc, latest), _timestamp(rpc, start)
    secs = None
    if t_end is not None and t_start is not None and t_end > t_start:
        secs = t_end - t_start
    per_hour = (lambda wei: wei * 3600 / secs) if secs else (lambda wei: None)
    head_tag = hex(latest)
    if kind == "challenge":
        cfg = policy_config(rpc, sponsor, head_tag)
        now = None if block_read_failed else vault_status(rpc, sponsor, head_tag)
        then = vault_status(rpc, sponsor, hex(start)) if latest else None
        paused = cfg.get("paused")
    else:
        cfg = None
        read, _why = (
            (None, "")
            if block_read_failed
            else read_vault(rpc, sponsor, block=head_tag)
        )
        now = (
            {
                "locked_wei": read.locked_wei,
                "max_gas_price_wei": read.max_gas_price_wei,
                "pending_exit_wei": read.pending_exit_wei,
            }
            if read
            else None
        )
        then = None
        paused = None
    logs, failed = approval_logs(rpc, sponsor, kind, start + 1, latest) if latest else ([], 0)
    by_acct: Dict[str, dict] = {}
    for e in logs:
        r = by_acct.setdefault(
            e["account"].lower(),
            {"count": 0, "reserved_wei": None if kind == "core" else 0},
        )
        r["count"] += 1
        if kind != "core" and e["charged"] is not None:
            r["reserved_wei"] += e["charged"]
    vault = {
        "locked_wei": now and now["locked_wei"],
        "max_gas_price_wei": now and now["max_gas_price_wei"],
        "pending_exit_wei": now and now["pending_exit_wei"],
        "paused": paused,
    }
    if now and then:
        burn = then["locked_wei"] - now["locked_wei"]
        vault["burn_wei"], vault["burn_wei_per_hour"] = burn, per_hour(burn)
        rate = vault["burn_wei_per_hour"]
        vault["hours_to_empty"] = now["locked_wei"] / rate if rate and rate > 0 else None
    call_cost = gas * gas_price
    accts = []
    if kind != "core":
        for label, addr in accounts.items():
            b = (
                remaining_budget(rpc, sponsor, addr, head_tag)
                if kind == "challenge"
                else allowance(rpc, sponsor, addr, head_tag)
            )
            used = by_acct.get(
                addr.lower(), {"count": 0, "reserved_wei": None if kind == "core" else 0}
            )
            rate = (
                per_hour(used["reserved_wei"])
                if used["reserved_wei"] is not None
                else None
            )
            accts.append({
                "label": label, "address": addr, "budget_wei": b,
                "calls_left": None if b is None else b // call_cost,
                "recent_reservations": used["count"], "recent_reserved_wei": used["reserved_wei"],
                "reserved_wei_per_hour": rate,
                "hours_to_empty": b / rate if b and rate else None,
            })
    watched = {x.lower() for x in accounts.values()}
    others = sorted(
        by_acct.items(),
        key=lambda kv: (
            kv[1]["reserved_wei"] is None,
            -(kv[1]["reserved_wei"] or 0),
            -kv[1]["count"],
        ),
    )
    report = {
        "sponsor": sponsor, "block": latest, "window_blocks": latest - start,
        "window_seconds": secs,
        "seconds_per_block": secs / (latest - start) if secs and latest > start else None,
        "gas_per_call": gas, "gas_price_wei": gas_price, "vault": vault, "accounts": accts,
        "reservations_in_window": len(logs),
        "reserved_wei_in_window": (
            None if kind == "core" else sum(e["charged"] for e in logs if e["charged"] is not None)
        ),
        "log_windows_failed": failed,
        "other_accounts": [{"address": a, **v} for a, v in others if a not in watched][:5],
    }
    if kind != "challenge":
        report["sponsor_kind"] = kind
    if block_read_failed:
        report["block_read_failed"] = True
    return report


@dataclass(frozen=True)
class WatchResult:
    """The monitor's verdict on one report.

    `status` is OK, WARN, BLOCKED or UNKNOWN. `vault` is the `judge_vault` verdict, or None when the
    vault could not be read. `unreadable` names every vault read that failed.
    """

    status: str
    vault: Optional[VaultVerdict]
    alerts: List[str] = field(default_factory=list)
    unreadable: List[str] = field(default_factory=list)

    @property
    def exit_code(self) -> int:
        return EXIT_CODES[self.status]

    def to_dict(self) -> dict:
        v = self.vault
        return {
            "status": self.status,
            "exit_code": self.exit_code,
            "vault_reason": v.reason if v else "the vault could not be read",
            "water_level_wei": v.water_level_wei if v else None,
            "water_level_is_estimate": True,
            "unreadable": list(self.unreadable),
            "alerts": list(self.alerts),
        }


def _vault_line(verdict: VaultVerdict) -> str:
    return (f"vault {verdict.status}: {verdict.reason} (locked {_p(verdict.locked_wei)}, "
            f"estimated water level {_p(verdict.water_level_wei)})")


def evaluate(report: dict, *, min_vault_wei: Optional[int] = None,
             gas_units: int = DEFAULT_GAS_UNITS, min_calls: int = 10,
             alert_empty: bool = True, allow_empty=()) -> WatchResult:
    """Judge a watch report. Unknown is never healthy: an unreadable vault is UNKNOWN.

    The vault rule is `judge_vault`. Everything else that is wrong with the report (an account
    budget, an unreadable burn, failed log windows) is a WARN and never hides a BLOCKED vault.
    """
    v = report["vault"]
    locked, cap = v.get("locked_wei"), v.get("max_gas_price_wei")
    pending_exit, paused = v.get("pending_exit_wei"), v.get("paused")
    kind = report.get("sponsor_kind", "challenge")
    out: List[str] = []
    required = [
        ("locked balance", locked),
        ("gas-price cap", cap),
        ("pending exit", pending_exit),
    ]
    if kind == "challenge":
        required.append(("paused state", paused))
    unreadable = [name for name, value in required if value is None]
    verdict = None
    if locked is not None and cap is not None:
        verdict = judge_vault(locked, cap, pending_exit or 0, bool(paused), gas_units,
                              min_vault_wei)
    if verdict is not None and verdict.status == BLOCKED:
        status = BLOCKED  # blocked whatever the unreadable parts say
    elif unreadable:
        status = UNKNOWN
    else:
        status = verdict.status if verdict else UNKNOWN
    if verdict is not None and verdict.status != OK:
        out.append(_vault_line(verdict))
    if kind == "challenge" and paused is None:
        out.append("the paused state could not be read")
    if locked is None or cap is None or pending_exit is None:
        out.append("the vault could not be read")
    elif "burn_wei" not in v:
        out.append("the past vault balance could not be read, so burn is unknown")
    if report.get("log_windows_failed"):
        out.append(f"{report['log_windows_failed']} log windows failed, so usage is undercounted")
    for a in report.get("accounts", []):
        if a["budget_wei"] is None:
            out.append(f"{a['label']}: budget could not be read")
        elif a["budget_wei"] == 0:
            if alert_empty and a["label"] not in allow_empty:
                out.append(f"{a['label']}: no budget left")
        elif a["calls_left"] < min_calls:
            out.append(f"{a['label']}: {a['calls_left']} calls left, below {min_calls}")
    if status == OK and len(out) > 0:
        status = WARN
    return WatchResult(status, verdict, out, unreadable)


def alerts(rep: dict, min_calls: int, min_vault_wei: Optional[int] = None,
           alert_empty: bool = True, allow_empty=(),
           gas_units: int = DEFAULT_GAS_UNITS) -> List[str]:
    """Alert lines. Anything that could not be read is an alert: unknown is not healthy.

    `min_vault_wei` is an extra floor on the locked balance. The main vault rule is the estimated
    water level, not this floor.
    """
    return evaluate(rep, min_vault_wei=min_vault_wei, gas_units=gas_units, min_calls=min_calls,
                    alert_empty=alert_empty, allow_empty=allow_empty).alerts


def format_status(result: WatchResult) -> str:
    """One line for the status, one for the estimated water level."""
    v = result.vault
    head = f"status: {result.status}"
    if v is None:
        return head + " (" + ", ".join(result.unreadable) + " could not be read)"
    return (f"{head} ({v.reason})\n"
            f"estimated water level: {_p(v.water_level_wei)} "
            f"(gas-price cap x gas units; an estimate)")


def format_report(rep: dict) -> str:
    v = rep["vault"]
    spb = rep["seconds_per_block"]
    window = f"window {rep['window_blocks']} blocks"
    window += (f" = {rep['window_seconds']} s ({spb:.2f} s/block)" if spb
               else " (block times unavailable)")
    L = [
        f"sponsor {rep['sponsor']}  block {rep['block']}",
        window,
        f"vault: locked {_p(v['locked_wei'])}, gas-price cap {v['max_gas_price_wei']} wei, "
        f"pending exit {_p(v['pending_exit_wei'])}, paused {v['paused']}",
    ]
    if "burn_wei" in v:
        burn, rate = v["burn_wei"], v["burn_wei_per_hour"]
        sign = "-" if burn > 0 else "+" if burn < 0 else ""
        line = f"vault change over the window: {sign}{_p(abs(burn))}"
        if rate is not None and rate > 0:
            line += f" ({_p(rate)}/h); at this rate it empties in {_dur(v['hours_to_empty'])}"
        elif rate is not None:
            line += "; no net drain in the window"
        L.append(line)
    n_failed = rep["log_windows_failed"]
    failed = f"; {n_failed} log windows failed" if n_failed else ""
    L.append(f"quota reservations in the window: {rep['reservations_in_window']} "
             f"({_p(rep['reserved_wei_in_window'])} reserved){failed}")
    for a in rep["accounts"]:
        if a["budget_wei"] == 0:
            L.append(f"  {a['label']} {a['address']}  no budget")
            continue
        if a["hours_to_empty"] is not None:
            tail = f"budget empties in {_dur(a['hours_to_empty'])} at this rate"
        else:
            tail = "no recent use, so no depletion estimate"
        L.append(f"  {a['label']} {a['address']}  budget {_p(a['budget_wei'])} = "
                 f"{a['calls_left']} calls at gas {rep['gas_per_call']}; "
                 f"{a['recent_reservations']} recent reservations; {tail}")
    for o in rep["other_accounts"]:
        L.append(f"  other {o['address']}  {o['count']} reservations, "
                 f"{_p(o['reserved_wei'])} reserved")
    return "\n".join(L)
