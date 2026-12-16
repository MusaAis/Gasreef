"""explain labels every conclusion VERIFIED, INFERRED or UNOBSERVABLE."""

import io
import json
import pathlib

import pytest

from gasreef import mcp_server
from gasreef.abi import keccak256
from gasreef.decide import Outcome
from gasreef.events import QUOTA_RESERVED_TOPIC, TARGETED_SPONSORED_TOPIC
from gasreef.explain import INFERRED, LABELS, UNOBSERVABLE, VERIFIED, explain, format_explanation
from gasreef.networks import CHALLENGE_SPONSOR, CORE_SPONSOR
from gasreef.rpc import Rpc

GWEI = 10**9
SENDER = "0x" + "aa" * 20
OTHER = "0x" + "bb" * 20
UNKNOWN_SPONSOR = "0x" + "cc" * 20
APP = "0x8c8bd92385a2945b1c9dc3e6e33b4b24e09c0983"
ROOT = pathlib.Path(__file__).parent.parent
W = lambda v: format(v, "064x")  # noqa: E731


def h(n):
    return "0x" + keccak256(str(n).encode()).hex()


def quota_log(sponsor=CHALLENGE_SPONSOR, charged=150_000 * GWEI, remaining=10**15):
    return {
        "address": sponsor,
        "topics": [QUOTA_RESERVED_TOPIC, "0x" + "00" * 12 + SENDER[2:], "0x" + W(4)],
        "data": "0x" + W(charged) + W(remaining),
    }


class TxChain:
    """Answers the few reads explain makes, from tables the tests fill in."""

    def __init__(self):
        self.txs, self.receipts, self.balances, self.blocks = {}, {}, {}, {}
        self.block_fail = False
        self.balance_fail = set()
        self.methods = []

    def add(
        self,
        n,
        *,
        sender=SENDER,
        to=APP,
        value=0,
        status="0x1",
        logs=(),
        block=100,
        gas_used=30_000,
        price=GWEI,
        payer=UNKNOWN_SPONSOR,
        kind="0x53",
        before=10**18,
        after=None,
        others=(),
    ):
        tx_hash = h(n)
        self.txs[tx_hash] = {
            "hash": tx_hash,
            "type": kind,
            "from": sender,
            "to": to,
            "value": hex(value),
            "gas": hex(150_000),
            "maxFeePerGas": hex(GWEI),
        }
        self.receipts[tx_hash] = {
            "status": status,
            "type": kind,
            "payer": payer,
            "blockNumber": hex(block),
            "gasUsed": hex(gas_used),
            "effectiveGasPrice": hex(price),
            "logs": list(logs),
        }
        self.balances[(sender.lower(), block - 1)] = before
        self.balances[(sender.lower(), block)] = before if after is None else after
        self.blocks[block] = [self.txs[tx_hash], *others]
        return tx_hash

    def transport(self, url, body, timeout):
        req = json.loads(body)
        method, p = req["method"], req.get("params", [])
        self.methods.append((method, p))
        if method == "eth_getTransactionByHash":
            return 200, json.dumps({"result": self.txs.get(p[0])})
        if method == "eth_getTransactionReceipt":
            return 200, json.dumps({"result": self.receipts.get(p[0])})
        if method == "eth_getBalance":
            key = (p[0].lower(), int(p[1], 16))
            if key[0] in self.balance_fail or key not in self.balances:
                return 200, json.dumps({"error": {"code": -32000, "message": "missing trie node"}})
            return 200, json.dumps({"result": hex(self.balances[key])})
        if method == "eth_getBlockByNumber":
            if self.block_fail:
                return 200, json.dumps({"error": {"code": -32603, "message": "internal error"}})
            return 200, json.dumps({"result": {"transactions": self.blocks.get(int(p[0], 16))}})
        return 200, json.dumps({"error": {"code": -32601, "message": "no such method"}})

    def rpc(self):
        return Rpc("http://fake", transport=self.transport, sleep=lambda s: None)

    def block_reads(self):
        return [m for m, _ in self.methods if m == "eth_getBlockByNumber"]


def by_fact(result):
    return {e["fact"]: e for e in result["evidence"]}


@pytest.fixture
def chain():
    return TxChain()


# ---- VERIFIED -----------------------------------------------------------------------------------


def test_an_approval_log_makes_the_conclusions_verified(chain):
    tx = chain.add(1, logs=[quota_log()], payer=CHALLENGE_SPONSOR)
    out = explain(chain.rpc(), tx, CHALLENGE_SPONSOR)
    assert out["verdict"].outcome == Outcome.SPONSORED_OK
    ev = by_fact(out)
    assert ev["outcome"]["label"] == VERIFIED and ev["payer"]["conclusion"] == "sponsor"
    assert ev["payer"]["label"] == VERIFIED
    assert ev["quota_charge"]["label"] == VERIFIED
    assert ev["quota_charge"]["conclusion"] == f"{150_000 * GWEI} wei"
    assert not chain.block_reads()  # a verified result needs no block read


def test_a_reverted_approved_call_is_verified(chain):
    tx = chain.add(2, status="0x0", logs=[quota_log()], payer=CHALLENGE_SPONSOR)
    out = explain(chain.rpc(), tx, CHALLENGE_SPONSOR)
    assert out["verdict"].outcome == Outcome.APP_REVERT_QUOTA_BURNED
    assert {e["label"] for e in out["evidence"]} == {VERIFIED}


def test_an_ordinary_transaction_is_verified_as_sender_paid(chain):
    tx = chain.add(3, kind="0x2")
    out = explain(chain.rpc(), tx)
    assert out["verdict"].outcome == Outcome.NOT_SPONSORED
    ev = by_fact(out)
    assert ev["payer"]["conclusion"] == "sender" and ev["payer"]["label"] == VERIFIED
    assert "quota_charge" not in ev


def test_a_decline_shows_the_sender_paid_from_the_balance(chain):
    fee = 29_120 * GWEI
    tx = chain.add(
        4, status="0x0", gas_used=29_120, before=10**18, after=10**18 - fee, payer=CHALLENGE_SPONSOR
    )
    out = explain(chain.rpc(), tx, CHALLENGE_SPONSOR)
    assert out["verdict"].outcome == Outcome.REJECTED_INCLUDED and out["sender_delta_wei"] == -fee
    ev = by_fact(out)
    assert ev["payer"]["conclusion"] == "sender" and ev["payer"]["label"] == VERIFIED
    assert "balance fell by exactly gas used x gas price" in ev["payer"]["basis"]
    assert ev["quota_charge"]["conclusion"] == "none" and ev["quota_charge"]["label"] == INFERRED
    assert not chain.block_reads()


def test_a_decline_by_an_unknown_sponsor_cannot_show_the_quota(chain):
    fee = 29_120 * GWEI
    tx = chain.add(5, status="0x0", gas_used=29_120, after=10**18 - fee, payer=UNKNOWN_SPONSOR)
    ev = by_fact(explain(chain.rpc(), tx))
    assert ev["payer"]["label"] == VERIFIED
    assert ev["quota_charge"]["label"] == UNOBSERVABLE


# ---- INFERRED -----------------------------------------------------------------------------------


def test_a_successful_call_with_no_log_and_an_unchanged_balance_is_inferred(chain):
    tx = chain.add(6)
    out = explain(chain.rpc(), tx)
    assert out["verdict"].outcome == Outcome.SPONSORED_OK
    assert "inferred from balances" in out["verdict"].reasons[0]
    ev = by_fact(out)
    assert ev["outcome"]["label"] == INFERRED and ev["payer"]["label"] == INFERRED
    assert ev["payer"]["conclusion"] == "sponsor"
    assert len(chain.block_reads()) == 1


def test_the_fall_may_equal_the_call_value_but_not_exceed_it(chain):
    value = 7 * 10**15
    ok = chain.add(7, value=value, after=10**18 - value, block=101)
    assert explain(chain.rpc(), ok)["verdict"].outcome == Outcome.SPONSORED_OK
    fee = 30_000 * GWEI
    bad = chain.add(8, value=value, after=10**18 - value - fee, block=102)
    out = explain(chain.rpc(), bad)
    assert out["verdict"].outcome == Outcome.UNKNOWN
    assert by_fact(out)["payer"]["label"] == UNOBSERVABLE


def test_a_rising_balance_is_not_a_fee_paid_by_the_sender(chain):
    tx = chain.add(9, after=10**18 + 5)
    assert explain(chain.rpc(), tx)["verdict"].outcome == Outcome.SPONSORED_OK


# ---- stays UNKNOWN ------------------------------------------------------------------------------


def test_another_transaction_from_the_sender_in_the_block_keeps_it_unknown(chain):
    tx = chain.add(10, others=[{"hash": h(99), "from": SENDER, "to": OTHER}])
    out = explain(chain.rpc(), tx)
    assert out["verdict"].outcome == Outcome.UNKNOWN
    ev = by_fact(out)
    assert ev["payer"]["label"] == UNOBSERVABLE and "another transaction" in ev["payer"]["basis"]


def test_a_transfer_to_the_sender_in_the_block_keeps_it_unknown(chain):
    tx = chain.add(
        11, others=[{"hash": h(98), "from": OTHER, "to": SENDER.upper().replace("X", "x")}]
    )
    assert explain(chain.rpc(), tx)["verdict"].outcome == Outcome.UNKNOWN


def test_traffic_between_other_accounts_does_not_block_the_inference(chain):
    tx = chain.add(12, others=[{"hash": h(97), "from": OTHER, "to": "0x" + "dd" * 20}])
    assert explain(chain.rpc(), tx)["verdict"].outcome == Outcome.SPONSORED_OK


def test_an_unreadable_block_keeps_it_unknown(chain):
    tx = chain.add(13)
    chain.block_fail = True
    out = explain(chain.rpc(), tx)
    assert out["verdict"].outcome == Outcome.UNKNOWN
    assert "could not be read" in by_fact(out)["payer"]["basis"]


def test_a_block_without_a_transaction_list_keeps_it_unknown(chain):
    tx = chain.add(14)
    chain.blocks[100] = None
    out = explain(chain.rpc(), tx)
    assert out["verdict"].outcome == Outcome.UNKNOWN
    assert "did not list its transactions" in by_fact(out)["payer"]["basis"]


def test_an_unreadable_balance_keeps_it_unknown(chain):
    tx = chain.add(15)
    chain.balance_fail.add(SENDER.lower())
    assert explain(chain.rpc(), tx)["verdict"].outcome == Outcome.UNKNOWN
    assert not chain.block_reads()


def test_a_failed_call_with_no_log_is_never_inferred(chain):
    tx = chain.add(16, status="0x0")
    out = explain(chain.rpc(), tx)
    assert out["verdict"].outcome == Outcome.UNKNOWN
    assert "did not succeed" in by_fact(out)["payer"]["basis"]


def test_a_zero_fee_cannot_show_who_paid(chain):
    tx = chain.add(17, price=0)
    out = explain(chain.rpc(), tx)
    assert out["verdict"].outcome == Outcome.UNKNOWN
    assert "fee is zero" in by_fact(out)["payer"]["basis"]


def test_no_receipt_is_unobservable_so_far(chain):
    tx = chain.add(18)
    del chain.receipts[tx]
    out = explain(chain.rpc(), tx)
    assert out["verdict"].outcome == Outcome.UNKNOWN
    assert by_fact(out)["outcome"]["label"] == UNOBSERVABLE
    assert explain(chain.rpc(), h(404))["error"] == "transaction not found"


# ---- UNOBSERVABLE -------------------------------------------------------------------------------


def test_a_targeted_sponsor_log_carries_no_quota_amount(chain):
    log = {
        "address": CORE_SPONSOR,
        "topics": [TARGETED_SPONSORED_TOPIC, "0x" + "00" * 12 + SENDER[2:]],
        "data": "0x",
    }
    tx = chain.add(19, logs=[log], payer=CORE_SPONSOR)
    out = explain(chain.rpc(), tx, CORE_SPONSOR)
    ev = by_fact(out)
    assert ev["payer"]["label"] == VERIFIED
    assert (
        ev["quota_charge"]["label"] == UNOBSERVABLE
        and ev["quota_charge"]["conclusion"] == "unknown"
    )


def test_a_sponsor_without_a_log_hides_its_quota_charge(chain):
    ev = by_fact(explain(chain.rpc(), chain.add(20)))
    assert ev["quota_charge"]["label"] == UNOBSERVABLE


# ---- the evidence field and its text ------------------------------------------------------------


def test_every_result_labels_every_conclusion(chain):
    hashes = [
        chain.add(30, logs=[quota_log()], payer=CHALLENGE_SPONSOR),
        chain.add(31),
        chain.add(32, status="0x0"),
        chain.add(33, kind="0x2"),
    ]
    for tx in hashes:
        out = explain(chain.rpc(), tx)
        assert out["evidence"] and all(e["label"] in LABELS for e in out["evidence"])
        assert {"fact", "conclusion", "label", "basis"} == set(out["evidence"][0])
        assert out["evidence"][0]["fact"] == "outcome"


def test_the_text_shows_the_label_and_keeps_the_old_lines(chain):
    tx = chain.add(40, logs=[quota_log()], payer=CHALLENGE_SPONSOR)
    text = format_explanation(explain(chain.rpc(), tx, CHALLENGE_SPONSOR))
    assert text.startswith(f"tx {tx}  type 0x53") and "outcome: SPONSORED_OK" in text
    assert "sponsor quota: charged 0.000150000 PROS" in text
    assert "VERIFIED      payer: sponsor" in text
    inferred = format_explanation(explain(chain.rpc(), chain.add(41)))
    assert "INFERRED      payer: sponsor" in inferred and "UNOBSERVABLE  quota_charge" in inferred
    assert (
        format_explanation({"hash": "0x1", "error": "transaction not found"})
        == "transaction not found"
    )


def test_the_mcp_explain_tool_returns_the_evidence(chain):
    tx = chain.add(42)
    out = io.StringIO()
    line = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "explain", "arguments": {"hash": tx}},
        }
    )
    mcp_server.serve([line], out, chain.rpc())
    body = json.loads(json.loads(out.getvalue())["result"]["content"][0]["text"])
    assert body["verdict"]["outcome"] == "SPONSORED_OK"
    assert body["evidence"][1] == {
        "fact": "payer",
        "conclusion": "sponsor",
        "label": "INFERRED",
        "basis": body["evidence"][1]["basis"],
    }


# ---- the six recorded transactions keep their results -------------------------------------------


def _recorded():
    ev = json.loads((ROOT / "proof" / "run-20261211T174630Z.json").read_text())
    return [s for s in ev["scenarios"] if s["tx"].get("hash")]


@pytest.mark.parametrize("s", _recorded(), ids=lambda s: s["id"])
def test_recorded_explain_results_do_not_change(s):
    rec = s["explain"]
    chain = TxChain()
    block = s["pre"]["block"] + 1
    logs = []
    for a in s.get("approvals", []):
        logs.append(quota_log(a["sponsor"], a["charged"], a["remaining"]))
        logs[-1]["topics"][1] = "0x" + "00" * 12 + a["account"][2:]
        logs[-1]["topics"][2] = "0x" + W(a["nonce"])
    chain.add(
        1,
        sender=rec["from"],
        to=s["call"]["to"],
        value=s["call"]["value"],
        status=rec["status"],
        logs=logs,
        block=block,
        gas_used=rec["gas_used"],
        price=rec["effective_gas_price"],
        payer=rec["payer"],
        before=rec["sender_balance_before"],
        after=rec["sender_balance_after"],
    )
    tx_hash = h(1)
    chain.txs[tx_hash].update(
        hash=s["tx"]["hash"], gas=hex(s["gas"]), maxFeePerGas=hex(s["max_fee"])
    )
    chain.txs[s["tx"]["hash"]] = chain.txs.pop(tx_hash)
    chain.receipts[s["tx"]["hash"]] = chain.receipts.pop(tx_hash)
    out = explain(chain.rpc(), s["tx"]["hash"], s["sponsor"] if "sponsor" in s else None)
    assert out["verdict"].outcome.value == rec["outcome"] == s["observed"]
    for key in (
        "status",
        "payer",
        "gas_limit",
        "gas_used",
        "effective_gas_price",
        "fee_wei",
        "sender_balance_before",
        "sender_balance_after",
        "sender_delta_wei",
    ):
        assert out[key] == rec[key], key
    assert out.get("charge_equals_gas_limit_x_max_fee") == rec.get(
        "charge_equals_gas_limit_x_max_fee"
    )
    assert (out["quota"] or {}).get("charged") == (rec["quota"] or {}).get("charged")
    assert all(
        e["label"] == VERIFIED or e["label"] == INFERRED or e["label"] == UNOBSERVABLE
        for e in out["evidence"]
    )
    assert by_fact(out)["outcome"]["label"] == VERIFIED  # an existing result stays verified
