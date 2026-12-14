"""Offline fakes shared by the agent 2 tests. FakeChain is subclassed, not edited."""
import argparse
import json
import os

from fake_chain import FakeChain, RevertError, W

from gasreef import watch_cli
from gasreef.challenge import PAUSED, VAULT_STATUS
from gasreef.rpc import Rpc
from gasreef.runner import address_of

GWEI = 10**9
PROS = 10**18


class NodeError(Exception):
    def __init__(self, message, code=-32000):
        super().__init__(message)
        self.message, self.code = message, code


class MonitorChain(FakeChain):
    """FakeChain with a vault whose cap, exit and paused state tests can set, and failing reads."""

    def __init__(self, accounts, budgets):
        super().__init__(accounts, budgets)
        self.cap = 20 * GWEI
        self.exit_wei = 0
        self.paused = False
        self.fail_selectors = set()  # eth_call selectors that answer with a node error
        self.fail_methods = set()
        self.calls = []

    def set_vault(self, pros):
        self.vault = int(pros * PROS)
        self.vhist = {k: self.vault for k in self.vhist}

    def handle(self, method, params):
        self.calls.append((method, params))
        if method in self.fail_methods:
            raise NodeError("internal error", -32603)
        if method == "eth_call":
            sel = params[0].get("data", "")[:10]
            if sel in self.fail_selectors:
                raise NodeError("internal error", -32603)
            if sel == PAUSED:
                return "0x" + W(int(self.paused))
            if sel == VAULT_STATUS:
                locked = int(super().handle(method, params)[2:66], 16)
                return "0x" + W(locked) + W(self.cap) + W(self.exit_wei) + W(0)
        return super().handle(method, params)

    def transport(self, url, body, timeout):
        req = json.loads(body)
        try:
            return 200, json.dumps({"result": self.handle(req["method"], req.get("params", []))})
        except NodeError as e:
            return 200, json.dumps({"error": {"code": e.code, "message": e.message}})
        except RevertError:
            return 200, json.dumps({"error": {"code": 3, "message": "execution reverted: "}})

    def rpc(self):
        return Rpc("http://fake", transport=self.transport, sleep=lambda s: None)

    def methods(self):
        return [m for m, _ in self.calls]


def make_monitor(vault_pros=1000):
    """Three random keys A, B, C (A and B funded) and a chain with a healthy vault."""
    keys = {label: "0x" + os.urandom(32).hex() for label in "ABC"}
    addr = {label: address_of(k) for label, k in keys.items()}
    chain = MonitorChain(addr.values(), {addr["A"]: 2 * 10**16, addr["B"]: 10**16})
    chain.set_vault(vault_pros)
    env = {f"GASREEF_KEY_{label}": k for label, k in keys.items()}
    return chain, addr, env


def run_watch(chain, env, *argv):
    """Parse watch flags the way the CLI does, then run against the fake chain."""
    p = argparse.ArgumentParser()
    watch_cli.add_arguments(p)
    return watch_cli.run(p.parse_args(["--window", "40", *argv]), env, transport=chain.transport)
