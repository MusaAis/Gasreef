"""Record the JSON-RPC traffic of an audit, then answer from the record alone.

Both classes are transports for `Rpc(transport=...)`. The record holds methods, parameters and
answers. It holds no RPC URL. Errors raised here derive from BaseException, because `Rpc.call`
treats any Exception from a transport as a network error and would retry it instead of stopping.
"""

import contextlib
import json
import pathlib
import re
import socket
from typing import Dict, Iterator, List, Optional

from .rpc import _http

FORMAT = 1
RECORD_FILE = "rpc.json"
READ_METHODS = {
    "eth_chainId",
    "eth_getBlockByNumber",
    "eth_getLogs",
    "eth_call",
    "eth_getTransactionByHash",
    "eth_getTransactionReceipt",
    "eth_getBalance",
}
MOVING_TAGS = {"latest", "pending", "safe", "finalized"}
_URL = re.compile(r"(?i)\b(?:https?|wss?)://[^\s\"']+")


class ReplayError(BaseException):
    """The record cannot be written or used."""


class ReplayMiss(ReplayError):
    """The record holds no answer for a request."""


@contextlib.contextmanager
def no_network() -> Iterator[None]:
    """Make every connection attempt in this process fail, so a replay cannot reach a node."""

    def refuse(*args, **kwargs):
        raise AssertionError("network access during replay")

    saved = socket.socket.connect, socket.create_connection, socket.getaddrinfo
    socket.socket.connect, socket.create_connection, socket.getaddrinfo = (refuse,) * 3  # type: ignore
    try:
        yield
    finally:
        socket.socket.connect, socket.create_connection, socket.getaddrinfo = saved  # type: ignore


def has_url(text: str) -> bool:
    """True when `text` holds a web address, such as an RPC endpoint."""
    return _URL.search(text) is not None


def _key(method: str, params: list) -> str:
    return json.dumps([method, params], sort_keys=True, separators=(",", ":"))


def _has_moving_tag(value) -> bool:
    if isinstance(value, str):
        return value in MOVING_TAGS
    if isinstance(value, dict):
        return any(_has_moving_tag(v) for v in value.values())
    if isinstance(value, list):
        return any(_has_moving_tag(v) for v in value)
    return False


def check_fixed(method: str, params: list):
    """Refuse any request whose answer can change later, and any method that is not a read."""
    if method not in READ_METHODS:
        raise ReplayError(f"{method} is not a fixed read and cannot be recorded")
    if _has_moving_tag(params):
        raise ReplayError(f"{method} uses a moving block tag and cannot be recorded")
    if method == "eth_getLogs" and not all("fromBlock" in f and "toBlock" in f for f in params):
        raise ReplayError("eth_getLogs without a fixed block span cannot be recorded")
    block_at = {"eth_call": 1, "eth_getBalance": 1, "eth_getBlockByNumber": 0}.get(method)
    if (
        block_at is not None and len(params) <= block_at
    ):  # the node would default to the latest block
        raise ReplayError(f"{method} without a block number cannot be recorded")


class Recorder:
    def __init__(self, inner=None):
        self.inner = inner or _http
        self.entries: Dict[str, dict] = {}

    def _add(self, method: str, params: list, answer: dict):
        entry = self.entries.setdefault(
            _key(method, params), {"method": method, "params": params, "answers": []}
        )
        entry["answers"].append(answer)

    def __call__(self, url, body, timeout):
        req = json.loads(body)
        method, params = req["method"], req.get("params", [])
        check_fixed(method, params)
        try:
            status, text = self.inner(url, body, timeout)
        except Exception:
            self._add(method, params, {"network_error": True})
            raise
        self._add(method, params, self._clean(url, status, text))
        return status, text

    @staticmethod
    def _clean(url: str, status: int, text: str) -> dict:
        """Keep the result or the error code and message. Every URL is removed from error text."""
        try:
            data = json.loads(text)
            if data.get("error"):
                e = data["error"]
                message = str(e.get("message") or "")
                if url:
                    message = message.replace(url, "<url>")
                return {
                    "status": status,
                    "error": {"code": e.get("code"), "message": _URL.sub("<url>", message)},
                }
            return {"status": status, "result": data.get("result")}
        except (ValueError, AttributeError):
            return {"status": status, "raw": ""}

    def save(self, directory, request: dict) -> pathlib.Path:
        path = pathlib.Path(directory)
        path.mkdir(parents=True, exist_ok=True)
        out = path / RECORD_FILE
        record = {
            "format": FORMAT,
            "request": request,
            "entries": [self.entries[k] for k in sorted(self.entries)],
        }
        out.write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
        return out


class Replayer:
    """Answers only from the record. It never opens a connection."""

    def __init__(self, directory):
        path = pathlib.Path(directory) / RECORD_FILE
        try:
            record = json.loads(path.read_text())
            if record["format"] != FORMAT:
                raise ReplayError(f"unsupported record format {record['format']}")
            self.request: Optional[dict] = record["request"]
            self.answers: Dict[str, List[dict]] = {
                _key(e["method"], e["params"]): list(e["answers"]) for e in record["entries"]
            }
        except (OSError, ValueError, KeyError, TypeError) as e:
            raise ReplayError(f"cannot read the record {path}: {type(e).__name__}") from None
        self._used: Dict[str, int] = {}

    def __call__(self, url, body, timeout):
        req = json.loads(body)
        method, params = req["method"], req.get("params", [])
        key = _key(method, params)
        answers = self.answers.get(key)
        if not answers:
            raise ReplayMiss(f"the record has no answer for {method} {json.dumps(params)[:200]}")
        i = self._used.get(key, 0)
        self._used[key] = i + 1
        a = answers[
            min(i, len(answers) - 1)
        ]  # in recorded order; a repeated read gets the last answer
        if a.get("network_error"):
            raise ConnectionError("recorded network error")
        if "raw" in a:
            return a["status"], a["raw"]
        if "error" in a:
            return a["status"], json.dumps({"error": a["error"]})
        return a["status"], json.dumps({"result": a.get("result")})
