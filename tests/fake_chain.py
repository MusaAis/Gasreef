"""A small in-memory model of the ChallengeSponsor and node, for testing the verify flow offline."""

import json

import rlp
from eth_keys import keys

from gasreef.abi import ALLOWANCE_OF_SELECTOR, WILLPAY_SELECTOR, keccak256
from gasreef.challenge import (
    ALLOWED_SELECTOR,
    ALLOWED_TARGET,
    CHECK_PAYMENT,
    LOCKED_BALANCE_OF,
    MAX_GAS_LIMIT,
    MAX_GAS_PRICE_OF,
    PAUSED,
    QUOTA_RESERVED_TOPIC,
    REMAINING_BUDGET,
    VAULT_STATUS,
    WITHDRAWAL_OF,
)
from gasreef.networks import (
    APP_RUN_SELECTOR,
    CHAIN_ID,
    CHALLENGE_SPONSOR,
    CORE_SPONSOR,
    REFERENCE_APP,
    REGISTRY,
    WARMUP_SPONSOR,
)


def W(v):
    return format(v, "064x")


def words(data_hex):
    h = data_hex[2:]
    return [int(h[i : i + 64], 16) for i in range(0, len(h), 64)]


class FakeChain:
    def __init__(self, accounts, budgets):
        self.block = 1000
        self.bal = {a.lower(): 2 * 10**16 for a in accounts}
        self.hist = {1000: dict(self.bal)}
        self.budget = {a.lower(): b for a, b in budgets.items()}
        self.nonce = {a.lower(): 1 for a in accounts}
        self.bhist = {1000: dict(self.budget)}
        self.vault = 410 * 10**18
        self.vhist = {1000: self.vault}
        # Optional switches. Every default keeps the behaviour the earlier tests rely on.
        self.vault_cap = 20 * 10**9  # gas-price cap the vault reports
        self.pending_exit = 0  # wei the sponsor has asked to withdraw
        self.paused = False
        self.unmined = {}  # address -> number of transactions known to the node but not mined
        self.sim_gas_floor = None  # eth_call with a "gas" field below this fails with code -32015
        # block number -> floor, overrides sim_gas_floor for that block
        self.sim_floor_by_block = {}
        self.rpc_failures = []  # rules added by fail_rpc()
        self.eth_call_blocks = []  # (block tag, has a "gas" field) of every eth_call, in order
        self.allowance = 10**17  # FaucetSponsor allowanceOf, wei
        self.logs = []
        self.txs, self.receipts = {}, {}

    # ---- policy mirror of ChallengeSponsor._evaluate
    def decide(self, chain_id, sender, gas, max_fee, calls):
        avail = self.budget.get(sender.lower(), 0)
        if self.paused:
            return 1, 0, avail
        if chain_id != CHAIN_ID:
            return 2, 0, avail
        if len(calls) != 1:
            return 4, 0, avail
        to, value, data = calls[0]
        if to.lower() != REFERENCE_APP.lower():
            return 5, 0, avail
        if value != 0:
            return 6, 0, avail
        if data[:4].hex() != APP_RUN_SELECTOR[2:]:
            return 7, 0, avail
        if gas > 300000:
            return 8, 0, avail
        reserve = gas * max_fee
        if avail == 0 or avail < reserve:
            return 9, reserve, avail
        return 0, reserve, avail

    def parse_ctx(self, data_hex):
        b = bytes.fromhex(data_hex[10:])

        def w(i):
            return int.from_bytes(b[32 * i : 32 * i + 32], "big")

        t = 32  # tuple starts after the offset word
        chain, sender, _nonce, gas, fee = (
            w(1),
            "0x" + b[32 * 2 + 12 : 32 * 3].hex(),
            w(3),
            w(4),
            w(5),
        )
        calls_at = t + int.from_bytes(b[t + 32 * 6 : t + 32 * 7], "big")
        n = int.from_bytes(b[calls_at : calls_at + 32], "big")
        calls = []
        for i in range(n):
            off = int.from_bytes(b[calls_at + 32 + 32 * i : calls_at + 64 + 32 * i], "big")
            e = calls_at + 32 + off
            to = "0x" + b[e + 12 : e + 32].hex()
            value = int.from_bytes(b[e + 32 : e + 64], "big")
            doff = int.from_bytes(b[e + 64 : e + 96], "big")
            ln = int.from_bytes(b[e + doff : e + doff + 32], "big")
            calls.append((to, value, b[e + doff + 32 : e + doff + 32 + ln]))
        return chain, sender, gas, fee, calls

    # ---- failure injection (additive)
    def fail_rpc(
        self,
        method,
        *,
        code=None,
        message=None,
        timeout=False,
        empty=False,
        selector=None,
        to=None,
        field=None,
        without=None,
        skip=0,
        times=None,
    ):
        """Make matching requests fail. selector: first 4 data bytes (0x..), to: call target,
        field / without: a call parameter that must be present / absent, skip: matches to let
        through first. timeout=True makes the transport raise; empty=True answers with no result.
        times limits the failures."""
        self.rpc_failures.append(
            {
                "method": method,
                "code": code,
                "message": message,
                "timeout": timeout,
                "empty": empty,
                "selector": selector,
                "to": to,
                "field": field,
                "without": without,
                "skip": skip,
                "times": times,
            }
        )

    def _injected_failure(self, method, params):
        for rule in self.rpc_failures:
            if rule["method"] != method or rule["times"] == 0:
                continue
            c = params[0] if params and isinstance(params[0], dict) else {}
            if (
                rule["selector"]
                and not str(c.get("data", ""))[:10].lower() == rule["selector"].lower()
            ):
                continue
            if rule["to"] and str(c.get("to", "")).lower() != rule["to"].lower():
                continue
            if rule["field"] and rule["field"] not in c:
                continue
            if rule["without"] and rule["without"] in c:
                continue
            if rule["skip"]:
                rule["skip"] -= 1
                continue
            if rule["times"] is not None:
                rule["times"] -= 1
            return rule
        return None

    # ---- node
    def handle(self, method, params):
        rule = self._injected_failure(method, params)
        if rule:
            if rule["timeout"]:
                raise TimeoutError("injected timeout")
            if rule["empty"]:
                return None
            raise InjectedError(rule["code"], rule["message"])
        if method == "eth_chainId":
            return hex(CHAIN_ID)
        if method == "eth_blockNumber":
            return hex(self.block)
        if method == "eth_getBalance":
            blk = int(params[1], 16) if params[1] != "latest" else self.block
            snap = self.hist[max(k for k in self.hist if k <= blk)]
            return hex(snap.get(params[0].lower(), 0))
        if method == "eth_getTransactionCount":
            extra = (
                self.unmined.get(params[0].lower(), 0)
                if len(params) > 1 and params[1] == "pending"
                else 0
            )
            return hex(self.nonce.get(params[0].lower(), 0) + extra)
        if method == "eth_getProof":
            return {
                "isExist": True,
                "balance": hex(self.bal.get(params[0].lower(), 0)),
                "nonce": "0x1",
            }
        if method == "eth_estimateGas":
            return hex(36575)
        if method == "eth_call":
            c = params[0]
            to, data = c["to"].lower(), c["data"]
            self.eth_call_blocks.append((params[1] if len(params) > 1 else None, "gas" in c))
            if "gas" in c and (self.sim_gas_floor is not None or self.sim_floor_by_block):
                blk = params[1] if len(params) > 1 else "latest"
                key = int(blk, 16) if isinstance(blk, str) and blk.startswith("0x") else None
                floor = self.sim_floor_by_block.get(key, self.sim_gas_floor)
                if floor is not None and int(c["gas"], 16) < floor:
                    raise InjectedError(-32015, "The execution has run out of gas.")
            if to in (WARMUP_SPONSOR.lower(), CORE_SPONSOR.lower()):
                if data[:10] == WILLPAY_SELECTOR:
                    return "0x" + W(1)
                if data[:10] == ALLOWANCE_OF_SELECTOR:
                    return "0x" + W(self.allowance) + W(1)
            if to == REGISTRY.lower():
                sel = data[:10]
                if sel == LOCKED_BALANCE_OF:
                    return "0x" + W(self.vault)
                if sel == MAX_GAS_PRICE_OF:
                    return "0x" + W(self.vault_cap)
                if sel == WITHDRAWAL_OF:
                    return "0x" + W(self.pending_exit)
            if to == REFERENCE_APP.lower():
                if data == APP_RUN_SELECTOR + W(0):
                    raise_revert()
                return "0x"
            sel = data[:10]
            if sel == REMAINING_BUDGET:
                blk = self.block if params[1] == "latest" else int(params[1], 16)
                snap = self.bhist[max(k for k in self.bhist if k <= blk)]
                return "0x" + W(snap.get("0x" + data[34:74].lower(), 0))
            if sel == PAUSED:
                return "0x" + W(1 if self.paused else 0)
            if sel == ALLOWED_TARGET:
                return "0x" + W(int(REFERENCE_APP, 16))
            if sel == ALLOWED_SELECTOR:
                return "0x" + APP_RUN_SELECTOR[2:] + "00" * 28
            if sel == MAX_GAS_LIMIT:
                return "0x" + W(300000)
            if sel == VAULT_STATUS:
                blk = self.block if params[1] == "latest" else int(params[1], 16)
                keys_ = [k for k in self.vhist if k <= blk] or [min(self.vhist)]
                return (
                    "0x"
                    + W(self.vhist[max(keys_)])
                    + W(self.vault_cap)
                    + W(self.pending_exit)
                    + W(0)
                )
            if sel == CHECK_PAYMENT:
                d, r, a = self.decide(*self.parse_ctx(data)[:2][:1], *self.parse_ctx(data)[1:])
                return "0x" + W(d) + W(r) + W(a)
            return "0x"
        if method == "eth_getBlockByNumber":
            if params[0] == "latest":
                return {"baseFeePerGas": hex(10**9)}
            return {"timestamp": hex(1_000_000 + 2 * int(params[0], 16))}
        if method == "eth_getLogs":
            f = params[0]
            lo, hi = int(f["fromBlock"], 16), int(f["toBlock"], 16)
            assert hi - lo < 1000
            return [g for g in self.logs if lo <= int(g["blockNumber"], 16) <= hi]
        if method == "eth_sendRawTransaction":
            return self.send(bytes.fromhex(params[0][2:]))
        if method == "eth_getTransactionByHash":
            return self.txs.get(params[0])
        if method == "eth_getTransactionReceipt":
            return self.receipts.get(params[0])
        raise KeyError(method)

    def send(self, raw):
        f = rlp.decode(raw[1:])

        def n(x):
            return int.from_bytes(x, "big")

        chain, nonce, tip, fee, gas, to, value, data = (
            n(f[0]),
            n(f[1]),
            n(f[2]),
            n(f[3]),
            n(f[4]),
            "0x" + f[5].hex(),
            n(f[6]),
            f[7],
        )
        h = "0x" + keccak256(raw).hex()
        from gasreef.tx import TX_TYPE

        sig = keys.Signature(vrs=(n(f[11]), n(f[12]), n(f[13])))
        sender = (
            sig.recover_public_key_from_msg_hash(keccak256(bytes([TX_TYPE]) + rlp.encode(f[:11])))
            .to_checksum_address()
            .lower()
        )
        d, reserve, avail = self.decide(chain, sender, gas, fee, [(to, value, data)])
        approved = d == 0
        reverts = approved and data == bytes.fromhex(APP_RUN_SELECTOR[2:]) + (0).to_bytes(32, "big")
        used = 30000 if reverts else (36575 if approved else 25000)
        self.block += 3
        logs = []
        if approved:
            self.budget[sender] = avail - reserve
            logs.append(
                {
                    "address": CHALLENGE_SPONSOR,
                    "topics": [
                        QUOTA_RESERVED_TOPIC,
                        "0x" + "00" * 12 + sender[2:],
                        "0x" + W(nonce),
                    ],
                    "data": "0x" + W(reserve) + W(avail - reserve),
                }
            )
        else:
            self.bal[sender] -= used * 10**9
        self.bhist[self.block] = dict(self.budget)
        if approved:
            self.vault -= used * 10**9
            self.vhist[self.block] = self.vault
            self.logs.append(dict(logs[-1], blockNumber=hex(self.block)))
        self.nonce[sender] += 1
        self.hist[self.block] = dict(self.bal)
        self.txs[h] = {
            "hash": h,
            "type": "0x53",
            "from": sender,
            "gas": hex(gas),
            "maxFeePerGas": hex(fee),
            "nonce": hex(nonce),
            "chainId": hex(chain),
            "maxPriorityFeePerGas": hex(tip),
            "to": to,
            "value": hex(value),
            "input": "0x" + data.hex(),
            "payer": "0x" + f[9].hex(),
            "payerData": "0x" + f[10].hex(),
            "v": hex(n(f[11])),
            "r": hex(n(f[12])),
            "s": hex(n(f[13])),
        }
        self.receipts[h] = {
            "status": "0x0" if (reverts or not approved) else "0x1",
            "gasUsed": hex(used),
            "effectiveGasPrice": hex(10**9),
            "type": "0x53",
            "from": sender,
            "to": to,
            "blockNumber": hex(self.block),
            "logs": logs,
            "payer": CHALLENGE_SPONSOR.lower(),
        }
        return h

    def transport(self, url, body, timeout):
        req = json.loads(body)
        try:
            return 200, json.dumps({"result": self.handle(req["method"], req.get("params", []))})
        except RevertError:
            return 200, json.dumps({"error": {"code": 3, "message": "execution reverted: "}})
        except InjectedError as e:
            return 200, json.dumps({"error": {"code": e.code, "message": e.message}})


class InjectedError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code, self.message = code, message


class RevertError(Exception):
    pass


def raise_revert():
    raise RevertError()
