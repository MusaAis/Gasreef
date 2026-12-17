"""JSON-RPC client with rate limiting and retry, built for the public RPC limits."""

import json
import re
import time
import urllib.error
import urllib.request

from . import __version__

from .simclass import SimStatus, classify_sim_error


class RpcError(Exception):
    def __init__(self, code, message, data=None):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message or ""
        self.data = data
        self.maybe_delivered = False  # an earlier attempt got no JSON-RPC answer

    @property
    def errcode(self):
        m = re.search(r"errcode:\s*(\d+)", self.message)
        return int(m.group(1)) if m else None

    @property
    def errname(self):
        m = re.search(r"errmsg:\s*([A-Z0-9_]+)", self.message)
        return m.group(1) if m else None

    @property
    def is_duplicate(self):
        m = self.message.lower()
        return "already known" in m or "known transaction" in m

    @property
    def is_revert(self):
        return "revert" in self.message.lower()

    @property
    def sim_status(self) -> SimStatus:
        """EXEC_FAILED when the node says the execution failed, otherwise UNKNOWN."""
        return classify_sim_error(self.code if isinstance(self.code, int) else None, self.message)

    @property
    def is_rate_limit(self):
        m = self.message.lower()
        return self.code == -32011 or "too fast" in m or "rate limit" in m or "cu limit" in m


def _http(url, body, timeout):
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": f"gasreef/{__version__}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


class Rpc:
    def __init__(self, url, max_rps=4.0, retries=4, timeout=25, transport=None, sleep=time.sleep):
        self.url = url
        self.min_gap = 1.0 / max_rps
        self.retries = retries
        self.timeout = timeout
        self.transport = transport or _http
        self.sleep = sleep
        self._last = 0.0
        self.requests = 0

    def call(self, method, params=None):
        body = json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or []}
        ).encode()
        last_err = None
        unanswered = False
        for attempt in range(self.retries + 1):
            wait = self.min_gap - (time.monotonic() - self._last)
            if wait > 0:
                self.sleep(wait)
            self._last = time.monotonic()
            self.requests += 1
            try:
                status, text = self.transport(self.url, body, self.timeout)
            except Exception as e:  # network error
                last_err = RpcError(-1, f"network error: {type(e).__name__}")
                unanswered = True
                self.sleep(0.5 * 2**attempt)
                continue
            if status in (429, 502, 503, 504):
                last_err = RpcError(status, f"HTTP {status}")
                unanswered = unanswered or status != 429
                self.sleep(0.5 * 2**attempt)
                continue
            try:
                data = json.loads(text)
            except ValueError:
                last_err = RpcError(status, f"non-JSON response (HTTP {status})")
                unanswered = True
                self.sleep(0.5 * 2**attempt)
                continue
            if not isinstance(data, dict):
                last_err = RpcError(status, "the reply is not a JSON-RPC object")
                unanswered = True
                self.sleep(0.5 * 2**attempt)
                continue
            if "error" in data and data["error"]:
                error = data["error"] if isinstance(data["error"], dict) else {}
                err = RpcError(error.get("code"), error.get("message"), error.get("data"))
                if err.is_rate_limit and attempt < self.retries:
                    last_err = err
                    self.sleep(0.5 * 2**attempt)
                    continue
                err.maybe_delivered = unanswered
                raise err
            if "result" not in data:
                err = RpcError(status, "the reply holds no result")
                err.maybe_delivered = True
                raise err
            return data["result"]
        err = last_err or RpcError(-1, "request failed")
        err.maybe_delivered = unanswered
        raise err
