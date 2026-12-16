"""Offline fakes shared by these tests. FakeChain is subclassed, not edited."""

import json
import os

from fake_chain import FakeChain, InjectedError, RevertError

from gasreef.abi import keccak256
from gasreef.rpc import Rpc
from gasreef.runner import address_of

GWEI = 10**9


class NodeError(Exception):
    """Makes the fake node answer with a JSON-RPC error."""

    def __init__(self, message, code=-32000):
        super().__init__(message)
        self.message, self.code = message, code


class Chain(FakeChain):
    """FakeChain plus a latest block with a base fee, and switches for failure paths."""

    def __init__(self, accounts, budgets):
        super().__init__(accounts, budgets)
        self.base_fee = GWEI // 2  # 0.5 gwei: the sized fee cap is 1 gwei
        self.estimate = 36575
        self.refuse_send = None  # message for a node refusal of eth_sendRawTransaction
        self.drop_first_send_reply = False  # deliver the transaction, then lose the reply
        self.hide_receipts = False
        self.receipt_misses = (
            0  # answer 'not yet' to this many receipt requests, then answer normally
        )
        self.fail = {}  # method -> error message
        self.calls = []  # (method, params) for every request

    def handle(self, method, params):
        self.calls.append((method, params))
        if method in self.fail:
            raise NodeError(self.fail[method])
        if method == "eth_getBlockByNumber" and params and params[0] == "latest":
            block = {"number": hex(self.block)}
            if self.base_fee is not None:
                block["baseFeePerGas"] = hex(self.base_fee)
            return block
        if method == "eth_estimateGas":
            return hex(self.estimate)
        if method == "eth_getTransactionReceipt" and self.hide_receipts:
            return None
        if method == "eth_getTransactionReceipt" and self.receipt_misses > 0:
            self.receipt_misses -= 1
            return None
        if method == "eth_sendRawTransaction":
            if self.refuse_send:
                raise NodeError(self.refuse_send)
            h = "0x" + keccak256(bytes.fromhex(params[0][2:])).hex()
            if h in self.txs:
                raise NodeError("already known")
            result = super().handle(method, params)
            if self.drop_first_send_reply:
                self.drop_first_send_reply = False
                raise ConnectionResetError("reply lost")
            return result
        return super().handle(method, params)

    def transport(self, url, body, timeout):
        req = json.loads(body)
        try:
            return 200, json.dumps({"result": self.handle(req["method"], req.get("params", []))})
        except NodeError as e:
            return 200, json.dumps({"error": {"code": e.code, "message": e.message}})
        except ConnectionResetError:
            raise
        except InjectedError as e:
            return 200, json.dumps({"error": {"code": e.code, "message": e.message}})
        except RevertError:
            return 200, json.dumps({"error": {"code": 3, "message": "execution reverted: "}})

    def sent(self):
        return [p for m, p in self.calls if m == "eth_sendRawTransaction"]

    def methods(self):
        return [m for m, _ in self.calls]


def make_world(budgets=None):
    """Three random keys A, B, C. A and B have a budget, C has none."""
    keys = {label: "0x" + os.urandom(32).hex() for label in "ABC"}
    addr = {label: address_of(k) for label, k in keys.items()}
    chain = Chain(addr.values(), budgets or {addr["A"]: 2 * 10**16, addr["B"]: 10**16})
    rpc = Rpc("http://fake", transport=chain.transport, sleep=lambda s: None)
    return chain, rpc, keys, addr
