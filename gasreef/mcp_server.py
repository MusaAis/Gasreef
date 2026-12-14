"""gasreef-mcp: a Model Context Protocol server over stdio.

Newline-delimited JSON-RPC 2.0, standard library only. The server offers five read-only tools:
preflight, explain, size, budget and watch. It has no send tool, loads no private key, and reads no
.env file. Only protocol messages go to stdout; diagnostics go to stderr.

A nonce that is predicted or signed is read with the block tag "pending" (contract C5).
"""

import argparse
import inspect
import json
import os
import re
import sys
from typing import Any, Callable, Dict, Iterable, List, Optional, TextIO

from . import __version__
from .abi import Call
from .challenge import policy_config, remaining_budget
from .explain import explain
from .gas import advise
from .networks import (
    APP_RUN_SELECTOR,
    PUBLIC_RPC,
    REFERENCE_APP,
    SPONSORS,
    CORE_SPONSOR,
    WARMUP_SPONSOR,
)
from .preflight import build_context, estimate_gas, preflight
from .rpc import Rpc, RpcError
from .sizer import DEFAULT_GAS, DEFAULT_MAX_FEE, size
from .vault import DEFAULT_GAS_UNITS
from .watch import UNKNOWN, collect as watch_collect, evaluate as watch_evaluate

FALLBACK_PROTOCOL_VERSION = "2024-11-05"
DEFAULT_SPONSOR = "challenge"
MAX_ACCOUNTS = 20
MAX_WINDOW = 20_000  # blocks; the log scan makes one request per 1,000 blocks
MAX_ERROR_CHARS = 300

PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS = -32700, -32600, -32601, -32602

ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}")
TX_HASH = re.compile(r"0x[0-9a-fA-F]{64}")
HEX_DATA = re.compile(r"0x([0-9a-fA-F]{2})*")


class ToolError(Exception):
    """A problem with a tool's arguments; its message is shown to the caller."""


class ToolFailure(Exception):
    """A tool that ran but could not reach a verdict; `payload` is returned with isError set."""

    def __init__(self, payload: dict):
        super().__init__("tool failure")
        self.payload = payload


# ---- argument parsing ------------------------------------------------------------------------


def _address(args: dict, name: str) -> str:
    """A required address argument."""
    v = _optional_address(args, name)
    if v is None:
        raise ToolError(f"'{name}' is required")
    return v


def _optional_address(args: dict, name: str) -> Optional[str]:
    v = args.get(name)
    if v is None:
        return None
    if not isinstance(v, str) or not ADDRESS.fullmatch(v):
        raise ToolError(f"'{name}' must be an address: 0x followed by 40 hex digits")
    return v


def _sponsor(args: dict) -> str:
    v = args.get("sponsor", DEFAULT_SPONSOR)
    if isinstance(v, str) and v in SPONSORS:
        return SPONSORS[v]
    if isinstance(v, str) and ADDRESS.fullmatch(v):
        return v
    raise ToolError(f"'sponsor' must be one of {', '.join(SPONSORS)} or a 0x address")


def _int(
    args: dict, name: str, default: Optional[int], minimum: int = 0, maximum: Optional[int] = None
) -> Optional[int]:
    v = args.get(name)
    if v is None:
        return default
    if isinstance(v, bool):
        raise ToolError(f"'{name}' must be an integer")
    if isinstance(v, str) and re.fullmatch(r"\d+", v):
        v = int(v)
    if not isinstance(v, int):
        raise ToolError(f"'{name}' must be an integer")
    if v < minimum or (maximum is not None and v > maximum):
        limit = f" and at most {maximum}" if maximum is not None else ""
        raise ToolError(f"'{name}' must be at least {minimum}{limit}")
    return v


def _req_int(
    args: dict, name: str, default: int, minimum: int = 0, maximum: Optional[int] = None
) -> int:
    """An integer argument with a default, so the result is never None."""
    v = _int(args, name, default, minimum, maximum)
    return default if v is None else v


def _number(args: dict, name: str, default: float, minimum: float = 0.0) -> float:
    v = args.get(name)
    if v is None:
        return default
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v < minimum:
        raise ToolError(f"'{name}' must be a number of at least {minimum}")
    return float(v)


def _bool(args: dict, name: str) -> bool:
    v = args.get(name, False)
    if not isinstance(v, bool):
        raise ToolError(f"'{name}' must be true or false")
    return v


def _hex_data(args: dict, name: str) -> Optional[bytes]:
    v = args.get(name)
    if v is None:
        return None
    if not isinstance(v, str) or not HEX_DATA.fullmatch(v):
        raise ToolError(f"'{name}' must be hex with a 0x prefix and an even number of digits")
    return bytes.fromhex(v[2:])


def _accounts(args: dict) -> List[str]:
    v = args.get("accounts", [])
    if not isinstance(v, list) or len(v) > MAX_ACCOUNTS:
        raise ToolError(f"'accounts' must be a list of at most {MAX_ACCOUNTS} addresses")
    if any(not isinstance(a, str) or not ADDRESS.fullmatch(a) for a in v):
        raise ToolError("'accounts' must hold addresses: 0x followed by 40 hex digits")
    return v


def _call(args: dict, sender: str) -> Call:
    app_run = args.get("app_run")
    if app_run is not None:
        if any(args.get(k) is not None for k in ("to", "data", "value")):
            raise ToolError("'app_run' cannot be combined with 'to', 'data' or 'value'")
        n = _req_int(args, "app_run", 0, 0, 2**256 - 1)
        return Call(REFERENCE_APP, 0, bytes.fromhex(APP_RUN_SELECTOR[2:]) + n.to_bytes(32, "big"))
    to = _optional_address(args, "to") or sender
    data = _hex_data(args, "data")
    return Call(to, _req_int(args, "value", 0), data or b"")


def _verdict(v) -> dict:
    return {"outcome": v.outcome.value, "reasons": list(v.reasons), "quota_charge": v.quota_charge}


def _pending_nonce(rpc: Rpc, sender: str, supplied: Optional[int] = None) -> int:
    """The nonce a new transaction would use: the larger of the caller's and the node's pending one.

    The tag is "pending" so that a transaction still waiting in the pool is counted (contract C5).
    """
    node = int(rpc.call("eth_getTransactionCount", [sender, "pending"]), 16)
    return node if supplied is None else max(supplied, node)


def _supported(fn: Callable[..., Any], **candidates: Any) -> dict:
    """Keep only the keyword arguments `fn` accepts, so an older library signature still works."""
    names = inspect.signature(fn).parameters
    return {k: v for k, v in candidates.items() if k in names}


# ---- tools -----------------------------------------------------------------------------------


def tool_preflight(rpc: Rpc, args: dict) -> dict:
    sender, sponsor = _address(args, "from"), _sponsor(args)
    call = _call(args, sender)
    gas = _req_int(args, "gas", DEFAULT_GAS, 1)
    max_fee = _req_int(args, "max_fee", DEFAULT_MAX_FEE, 1)
    payer_data = _hex_data(args, "payer_data")
    supplied = _int(args, "nonce", None, 0)
    nonce = _pending_nonce(rpc, sender, supplied)
    extra: Dict[str, Any] = {}
    if payer_data is not None:
        extra["payer_data"] = payer_data
    if supplied is not None:
        extra["nonce"] = supplied
    ctx = build_context(sender, nonce, gas, max_fee, [call], payer_data=payer_data or b"")
    if _bool(args, "auto_gas"):
        has_views = sponsor.lower() not in (WARMUP_SPONSOR.lower(), CORE_SPONSOR.lower())
        cap = policy_config(rpc, sponsor).get("max_gas_limit") if has_views else None
        margin = _number(args, "margin", 1.2, 1.0)
        gas = advise(sponsor, estimate_gas(rpc, ctx, sponsor), margin, cap)["gas_limit"]
        ctx = build_context(sender, nonce, gas, max_fee, [call], payer_data=payer_data or b"")
    res = preflight(rpc, ctx, sponsor, **_supported(preflight, **extra))
    out = {
        "sender": sender,
        "sponsor": sponsor,
        "nonce": nonce,
        "gas_limit": gas,
        "max_fee_per_gas": max_fee,
        **_verdict(res["verdict"]),
        "facts": dict(res["facts"].__dict__),
    }
    for key in ("headline", "checks"):  # present when the library returns the checklist (C4)
        if key in res:
            out[key] = res[key]
    return out


def tool_explain(rpc: Rpc, args: dict) -> dict:
    tx_hash = args.get("hash")
    if not isinstance(tx_hash, str) or not TX_HASH.fullmatch(tx_hash):
        raise ToolError("'hash' must be a transaction hash: 0x followed by 64 hex digits")
    sponsor = _sponsor(args) if args.get("sponsor") is not None else None
    out = explain(rpc, tx_hash, sponsor)
    if "error" in out:
        raise ToolError(out["error"])
    return {k: (_verdict(v) if k == "verdict" else v) for k, v in out.items()}


def tool_size(rpc: Rpc, args: dict) -> dict:
    sender, sponsor = _address(args, "from"), _sponsor(args)
    call = _call(args, sender)
    sized = size(
        rpc,
        sender,
        sponsor,
        call,
        margin=_number(args, "margin", 1.2, 1.0),
        gas=_req_int(args, "gas", DEFAULT_GAS, 1),
        max_fee=_req_int(args, "max_fee", DEFAULT_MAX_FEE, 1),
        nonce=_pending_nonce(rpc, sender),
    )
    return sized.to_dict()


def tool_budget(rpc: Rpc, args: dict) -> dict:
    sponsor = _sponsor(args)
    gas, max_fee = _req_int(args, "gas", 150_000, 1), _req_int(args, "max_fee", DEFAULT_MAX_FEE, 1)
    per_call = gas * max_fee
    rows = []
    for addr in _accounts(args):
        b = remaining_budget(rpc, sponsor, addr)
        rows.append(
            {"address": addr, "budget_wei": b, "calls_left": None if b is None else b // per_call}
        )
    return {
        "sponsor": sponsor,
        "policy": policy_config(rpc, sponsor),
        "gas_per_call": gas,
        "max_fee_per_gas": max_fee,
        "accounts": rows,
        "note": "null means the value could not be read, including sponsors without "
        "ChallengeSponsor-style views",
    }


WATER_LEVEL_NOTE = (
    "The water level is an estimate: the gas-price cap times gas_units. "
    "It is not read from the sponsor."
)


def tool_watch(rpc: Rpc, args: dict) -> dict:
    sponsor = _sponsor(args)
    window = _req_int(args, "window", 5000, 1, MAX_WINDOW)
    max_fee = _req_int(args, "max_fee", DEFAULT_MAX_FEE, 1)
    gas = _int(args, "gas", None, 1) or advise(sponsor, None)["gas_limit"]
    gas_units = _req_int(args, "gas_units", DEFAULT_GAS_UNITS, 1)
    accounts = {f"X{i}": a for i, a in enumerate(_accounts(args), 1)}
    floor = args.get("min_vault")
    min_vault_wei = None if floor is None else int(_number(args, "min_vault", 0.0) * 10**18)
    rep = watch_collect(rpc, sponsor, accounts, window, gas, max_fee)
    result = watch_evaluate(
        rep,
        min_vault_wei=min_vault_wei,
        gas_units=gas_units,
        min_calls=_req_int(args, "min_calls", 10, 0),
    )
    rep.update(
        status=result.status,
        vault_reason=result.to_dict()["vault_reason"],
        water_level_wei=result.to_dict()["water_level_wei"],
        gas_units=gas_units,
        water_level_note=WATER_LEVEL_NOTE,
        alerts=result.alerts,
    )
    if result.status == UNKNOWN:  # unknown is never healthy: the caller sees an error result
        raise ToolFailure(rep)
    return rep


_ADDRESS_SCHEMA = {"type": "string", "pattern": "^0x[0-9a-fA-F]{40}$"}
_SPONSOR_SCHEMA = {
    "type": "string",
    "description": "warmup, core, challenge or a 0x address. Default: challenge.",
}
_CALL_PROPS: Dict[str, Any] = {
    "to": dict(_ADDRESS_SCHEMA, description="Target address. Default: the sender, a self-send."),
    "data": {"type": "string", "description": "Call data as 0x hex."},
    "value": {"type": ["integer", "string"], "description": "Value in wei. Default 0."},
    "app_run": {
        "type": ["integer", "string"],
        "description": "Call the reference app's run(uint256) with this value. "
        "Excludes to, data and value.",
    },
}

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "preflight",
        "description": "Predict who pays for a sponsored transaction before it is sent. "
        "Returns the outcome, a headline and a checklist when the library "
        "provides them. Read-only: sends nothing and needs no key.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["from"],
            "properties": {
                "from": dict(_ADDRESS_SCHEMA, description="Public sender address."),
                "sponsor": _SPONSOR_SCHEMA,
                **_CALL_PROPS,
                "gas": {
                    "type": ["integer", "string"],
                    "description": f"Gas limit. Default {DEFAULT_GAS}.",
                },
                "max_fee": {
                    "type": ["integer", "string"],
                    "description": "maxFeePerGas in wei. Default 1000000000.",
                },
                "payer_data": {
                    "type": "string",
                    "description": "Sponsor payerData as 0x hex. Default: empty.",
                },
                "nonce": {
                    "type": ["integer", "string"],
                    "description": "Nonce of the planned transaction. The larger of this and "
                    "the node's unmined (pending) nonce is used.",
                },
                "auto_gas": {
                    "type": "boolean",
                    "description": "Set the gas limit from the node estimate and measured gas.",
                },
                "margin": {"type": "number", "description": "Margin for auto_gas. Default 1.2."},
            },
        },
    },
    {
        "name": "explain",
        "description": "Explain a past transaction: who paid, what quota the sponsor charged, "
        "and the outcome class. Read-only.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["hash"],
            "properties": {
                "hash": {
                    "type": "string",
                    "pattern": "^0x[0-9a-fA-F]{64}$",
                    "description": "Transaction hash.",
                },
                "sponsor": {
                    "type": "string",
                    "description": "warmup, core, challenge or a 0x address. "
                    "Narrows approval logs to this sponsor.",
                },
            },
        },
    },
    {
        "name": "size",
        "description": "Size the gas limit and fee cap for one call so the sponsor reserves less "
        "quota. Recommends a size only when the sponsor approves it. Read-only.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["from"],
            "properties": {
                "from": dict(_ADDRESS_SCHEMA, description="Public sender address."),
                "sponsor": _SPONSOR_SCHEMA,
                **_CALL_PROPS,
                "gas": {
                    "type": ["integer", "string"],
                    "description": "Current gas limit, used for the comparison. "
                f"Default {DEFAULT_GAS}.",
                },
                "max_fee": {
                    "type": ["integer", "string"],
                    "description": "Current maxFeePerGas in wei, also the fee cap when the base "
                    "fee is unknown. Default 1000000000.",
                },
                "margin": {
                    "type": "number",
                    "description": "Gas margin over the expected use. Default 1.2.",
                },
            },
        },
    },
    {
        "name": "budget",
        "description": "Read a sponsor's policy (paused, target, selector, gas cap, vault) and the "
        "remaining budget of given accounts. Read-only.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "sponsor": _SPONSOR_SCHEMA,
                "accounts": {
                    "type": "array",
                    "maxItems": MAX_ACCOUNTS,
                    "items": _ADDRESS_SCHEMA,
                    "description": "Addresses to read budgets for.",
                },
                "gas": {
                    "type": ["integer", "string"],
                    "description": "Gas limit per call for calls_left. Default 150000.",
                },
                "max_fee": {
                    "type": ["integer", "string"],
                    "description": "maxFeePerGas in wei for calls_left. Default 1000000000.",
                },
            },
        },
    },
    {
        "name": "watch",
        "description": "Pool monitor. Returns a status (OK, WARN, BLOCKED), the estimated water "
        "level, the vault, account budgets, recent burn and alert lines. A vault that "
        "cannot be read is an error result. Read-only.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "sponsor": _SPONSOR_SCHEMA,
                "accounts": {
                    "type": "array",
                    "maxItems": MAX_ACCOUNTS,
                    "items": _ADDRESS_SCHEMA,
                    "description": "Addresses to watch.",
                },
                "window": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": MAX_WINDOW,
                    "description": "Blocks to look back. Default 5000.",
                },
                "gas": {
                    "type": ["integer", "string"],
                    "description": "Gas limit per call for calls_left. Default: the advised limit.",
                },
                "max_fee": {
                    "type": ["integer", "string"],
                    "description": "maxFeePerGas in wei. Default 1000000000.",
                },
                "min_calls": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Warn below this many calls left. Default 10.",
                },
                "gas_units": {
                    "type": ["integer", "string"],
                    "description": "Gas units behind the water-level estimate. "
                    f"Default {DEFAULT_GAS_UNITS}.",
                },
                "min_vault": {
                    "type": "number",
                    "minimum": 0,
                    "description": "Optional extra floor: warn below this many PROS in the "
                    "vault. Default: none.",
                },
            },
        },
    },
]
for _t in TOOLS:
    _t["annotations"] = {
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": True,
    }

HANDLERS: Dict[str, Callable[[Rpc, dict], dict]] = {
    "preflight": tool_preflight,
    "explain": tool_explain,
    "size": tool_size,
    "budget": tool_budget,
    "watch": tool_watch,
}


# ---- protocol --------------------------------------------------------------------------------


def _error(req_id: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def _tool_result(text: str, is_error: bool = False) -> dict:
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def call_tool(rpc: Rpc, name: str, args: dict) -> dict:
    """Run one tool; a failure becomes an isError result with a short message."""
    try:
        return _tool_result(json.dumps(HANDLERS[name](rpc, args), indent=2, default=str))
    except ToolError as e:
        return _tool_result(str(e), True)
    except ToolFailure as e:
        return _tool_result(json.dumps(e.payload, indent=2, default=str), True)
    except RpcError as e:
        return _tool_result(f"RPC error: {e}"[:MAX_ERROR_CHARS], True)
    except Exception as e:  # never leak internals or arguments
        return _tool_result(f"internal error: {type(e).__name__}", True)


def handle_message(msg: Any, rpc: Rpc) -> Optional[dict]:
    """One JSON-RPC message in, one response out; None for a notification."""
    if (
        not isinstance(msg, dict)
        or msg.get("jsonrpc") != "2.0"
        or not isinstance(msg.get("method"), str)
    ):
        return _error(
            msg.get("id") if isinstance(msg, dict) else None, INVALID_REQUEST, "invalid request"
        )
    method, params = msg["method"], msg.get("params")
    if "id" not in msg:
        return None  # notifications, including notifications/initialized, get no response
    rid = msg["id"]
    if params is not None and not isinstance(params, dict):
        return _error(rid, INVALID_PARAMS, "params must be an object")
    params = params or {}
    if method == "initialize":
        version = params.get("protocolVersion")
        return {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "protocolVersion": version
                if isinstance(version, str) and version
                else FALLBACK_PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "gasreef", "version": __version__},
                "instructions": "Read-only Gasreef tools for Pharos sponsored transactions. "
                "The server holds no key and sends nothing.",
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        name, args = params.get("name"), params.get("arguments", {})
        if not isinstance(name, str) or name not in HANDLERS:
            return _error(rid, INVALID_PARAMS, f"unknown tool: {str(name)[:60]}")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return {
                "jsonrpc": "2.0",
                "id": rid,
                "result": _tool_result("arguments must be an object", True),
            }
        return {"jsonrpc": "2.0", "id": rid, "result": call_tool(rpc, name, args)}
    return _error(rid, METHOD_NOT_FOUND, f"method not found: {method[:60]}")


def handle_line(line: str, rpc: Rpc) -> Optional[str]:
    """One input line in, one output line out (None when nothing is sent back)."""
    try:
        msg = json.loads(line)
    except ValueError:
        return json.dumps(_error(None, PARSE_ERROR, "parse error"))
    if isinstance(msg, list):  # a batch
        if not msg:
            return json.dumps(_error(None, INVALID_REQUEST, "empty batch"))
        replies = [r for r in (handle_message(m, rpc) for m in msg) if r is not None]
        return json.dumps(replies) if replies else None
    reply = handle_message(msg, rpc)
    return None if reply is None else json.dumps(reply)


def serve(lines: Iterable[str], out: TextIO, rpc: Rpc) -> None:
    """Answer each non-empty input line on `out`, flushing after every reply."""
    for line in lines:
        if not line.strip():
            continue
        reply = handle_line(line, rpc)
        if reply is not None:
            out.write(reply + "\n")
            out.flush()


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(
        prog="gasreef-mcp",
        description="Gasreef MCP server over stdio: read-only tools, no key, no send",
    )
    p.add_argument(
        "--rpc-url",
        help="JSON-RPC endpoint (default: GASREEF_RPC_URL, else the public RPC)",
    )
    p.add_argument("--version", action="version", version=f"gasreef-mcp {__version__}")
    args = p.parse_args(argv)
    rpc = Rpc(args.rpc_url or os.environ.get("GASREEF_RPC_URL") or PUBLIC_RPC)
    # A stray print can never corrupt the protocol stream: stdout now points at stderr.
    protocol_out, sys.stdout = sys.stdout, sys.stderr
    for stream in (sys.stdin, protocol_out):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8")
            except ValueError:
                pass
    try:
        serve(sys.stdin, protocol_out, rpc)
    except (BrokenPipeError, KeyboardInterrupt):
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
