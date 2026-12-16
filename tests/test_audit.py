import argparse
import json
import os
import pathlib
import socket
import sys

import pytest

from gasreef import audit as A
from gasreef import audit_cli
from gasreef.abi import WILLPAY_SELECTOR
from gasreef.challenge import QUOTA_RESERVED_TOPIC, VAULT_STATUS
from gasreef.networks import APP_RUN_SELECTOR, CHAIN_ID, CHALLENGE_SPONSOR, REFERENCE_APP, REGISTRY
from gasreef.replay import RECORD_FILE, Recorder, Replayer, ReplayError, ReplayMiss, check_fixed
from gasreef.rpc import Rpc
from gasreef.runner import address_of
from gasreef.tx import SponsoredTx, sign

from fake_chain import FakeChain, W

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "scripts"))
import record_audit  # noqa: E402

SPONSOR = CHALLENGE_SPONSOR.lower()
OTHER = "0x" + "77" * 20
PRICE = 10**9


def _topic_match(first, wanted):
    """JSON-RPC: the first topic position is one value or a list of alternatives."""
    if not wanted or wanted[0] is None:
        return True
    return first in wanted[0] if isinstance(wanted[0], list) else first == wanted[0]


class AuditChain(FakeChain):
    """FakeChain with full blocks, filtered logs, extra writes and failing reads."""

    def __init__(self):
        self.keys = {name: "0x" + os.urandom(32).hex() for name in "ABC"}
        self.addr = {n: address_of(k).lower() for n, k in self.keys.items()}
        super().__init__(self.addr.values(), {self.addr["A"]: 2 * 10**16, self.addr["B"]: 10**16})
        self.in_block = {}
        self.broken = lambda method, params: False
        self.calls = []
        self.exit_hist = {}

    def place(self, block, h):
        self.in_block.setdefault(block, []).append(h)

    def send_call(self, who, arg=1, block=None, gas=150000):
        if block:
            self.block = block - 3
        nonce = self.nonce[self.addr[who]]
        data = bytes.fromhex(APP_RUN_SELECTOR[2:]) + arg.to_bytes(32, "big")
        tx = SponsoredTx(CHAIN_ID, nonce, 0, PRICE, gas, REFERENCE_APP, 0, data, CHALLENGE_SPONSOR)
        h = self.send(sign(tx, self.keys[who]).raw)
        self.place(self.block, h)
        self.receipts[h]["blockNumber"] = hex(self.block)
        for lg in self.receipts[h]["logs"]:
            lg["transactionHash"] = h
        if self.logs and self.logs[-1].get("transactionHash") is None:
            self.logs[-1]["transactionHash"] = h
        return h, self.block

    def plain(self, block, to, data="0x", logs=(), status="0x1"):
        """An ordinary transaction, with optional (address, topic, data) logs."""
        h = "0x" + os.urandom(32).hex()
        entries = [
            {
                "address": a,
                "topics": [t, "0x" + W(int(OTHER, 16)), "0x" + W(1)],
                "data": d,
                "blockNumber": hex(block),
                "transactionHash": h,
            }
            for a, t, d in logs
        ]
        self.txs[h] = {"hash": h, "type": "0x2", "from": OTHER, "to": to, "input": data}
        self.receipts[h] = {
            "status": status,
            "type": "0x2",
            "blockNumber": hex(block),
            "logs": entries,
            "gasUsed": "0x5208",
            "effectiveGasPrice": hex(PRICE),
        }
        self.logs.extend(entries)
        self.place(block, h)
        self.block = max(self.block, block)
        return h

    def direct_will_pay(self, block, reserve=10**14):
        log = (CHALLENGE_SPONSOR, QUOTA_RESERVED_TOPIC, "0x" + W(reserve) + W(0))
        return self.plain(block, CHALLENGE_SPONSOR, WILLPAY_SELECTOR + W(0x20), [log])

    def move_vault(self, block, delta):
        level = self.vhist[max(k for k in self.vhist if k <= block)]
        for k in [k for k in self.vhist if k >= block]:
            self.vhist[k] += delta
        self.vhist.setdefault(block, level + delta)
        self.block = max(self.block, block)

    def handle(self, method, params):
        self.calls.append(method)
        if self.broken(method, params):
            raise RuntimeError("down")
        if method == "eth_getBlockByNumber" and len(params) > 1 and params[1]:
            n = int(params[0], 16)
            return {
                "number": params[0],
                "transactions": [self.txs[h] for h in self.in_block.get(n, [])],
            }
        if method == "eth_getLogs":
            f = params[0]
            lo, hi = int(f["fromBlock"], 16), int(f["toBlock"], 16)
            assert hi - lo < 1000
            return [
                g
                for g in self.logs
                if lo <= int(g["blockNumber"], 16) <= hi
                and g["address"].lower() == f["address"].lower()
                and _topic_match(g["topics"][0], f.get("topics"))
            ]
        if method == "eth_call" and params[0]["data"][:10] == VAULT_STATUS:
            blk = int(params[1], 16)
            res = super().handle(method, params)
            left = self.exit_hist.get(blk, 0)
            return res[: 2 + 128] + W(left) + W(0)
        return super().handle(method, params)

    def transport(self, url, body, timeout):
        try:
            return super().transport(url, body, timeout)
        except RuntimeError:
            return 200, json.dumps(
                {"error": {"code": -32000, "message": f"state unavailable at {url}"}}
            )


@pytest.fixture
def chain():
    return AuditChain()


def rpc_for(chain):
    return Rpc("http://fake", max_rps=10**9, transport=chain.transport, sleep=lambda s: None)


def run_audit(chain, **kw):
    return A.audit(rpc_for(chain), CHALLENGE_SPONSOR, **kw)


def only(rep):
    assert len(rep["blocks"]) == 1
    return rep["blocks"][0]


def test_matched_success_and_revert(chain):
    ok, b1 = chain.send_call("B")
    bad, b2 = chain.send_call("A", arg=0)
    rep = run_audit(chain, from_block=1001, to_block=chain.block)
    assert [b["verdict"] for b in rep["blocks"]] == [A.MATCHED, A.MATCHED]
    t = rep["totals"]
    assert t["owed_wei"] == t["vault_change_wei"] == (36575 + 30000) * PRICE
    assert t["reserved_wei"] == 2 * 150000 * PRICE and t["reserved_to_owed"] == round(
        300000 / 66575, 4
    )
    assert rep["outside_audited_blocks_wei"] == 0 and rep["all_matched"]


def test_vault_written_by_another_transaction(chain):
    _, block = chain.send_call("B")
    chain.plain(block, REGISTRY)
    chain.move_vault(block, 10**18)
    b = only(run_audit(chain, blocks=[block]))
    assert b["verdict"] == A.NOT_RECONCILABLE and "SponsorRegistry" in b["reasons"][0]


@pytest.mark.parametrize(
    "address,word", [(REGISTRY, "SponsorRegistry"), (CHALLENGE_SPONSOR, "not an approval")]
)
def test_log_from_registry_or_sponsor_marks_a_possible_write(chain, address, word):
    _, block = chain.send_call("B")
    chain.plain(block, OTHER, logs=[(address, "0x" + "ab" * 32, "0x")])
    b = only(run_audit(chain, blocks=[block]))
    assert b["verdict"] == A.NOT_RECONCILABLE and word in b["reasons"][0]


def test_call_to_the_sponsor_and_changed_exit_amount(chain):
    _, block = chain.send_call("B")
    chain.plain(block, CHALLENGE_SPONSOR, "0x12345678")
    assert only(run_audit(chain, blocks=[block]))["verdict"] == A.NOT_RECONCILABLE
    _, other = chain.send_call("B")
    chain.exit_hist[other] = 5
    b = only(run_audit(chain, blocks=[other]))
    assert b["verdict"] == A.NOT_RECONCILABLE and "exit amount" in b["reasons"][0]


def test_unexplained_difference(chain):
    _, block = chain.send_call("B")
    chain.move_vault(block, -12345)
    b = only(run_audit(chain, blocks=[block]))
    assert b["verdict"] == A.UNEXPLAINED and b["vault_change_wei"] - b["owed_wei"] == 12345


def test_decline_inside_a_block_is_excluded(chain):
    _, block = chain.send_call("B")
    declined, _ = chain.send_call("C", block=block)
    b = only(run_audit(chain, blocks=[block]))
    assert b["verdict"] == A.MATCHED and b["owed_wei"] == 36575 * PRICE
    assert [d["hash"] for d in b["declined"]] == [declined] and b["declined"][0][
        "sender_paid"
    ] is True


def test_decline_without_a_matching_balance_fall_is_not_called_sender_paid(chain):
    h, block = chain.send_call("C")
    chain.hist[block][chain.addr["C"]] += 1
    rep = run_audit(chain, txs=[h])
    assert only(rep)["declined"][0]["sender_paid"] is False
    assert "payer not shown" in A.format_report(rep) and "sender paid" not in A.format_report(rep)


def test_two_declines_of_one_sender_in_one_block(chain):
    _, block = chain.send_call("C")
    chain.send_call("C", block=block)
    b = only(run_audit(chain, blocks=[block]))
    assert [d["sender_paid"] for d in b["declined"]] == [True, True]


def test_direct_will_pay_is_listed_and_settles_nothing(chain):
    _, block = chain.send_call("B")
    h = chain.direct_will_pay(block)
    rep = run_audit(chain, blocks=[block])
    b = only(rep)
    assert (
        b["verdict"] == A.MATCHED
        and b["owed_wei"] == 36575 * PRICE
        and b["reserved_wei"] == 150000 * PRICE
    )
    assert b["direct_reservations"] == [
        {"hash": h, "reserved_wei": 10**14, "direct_will_pay": True}
    ]
    assert rep["totals"]["direct_reserved_wei"] == 10**14
    assert "reserved, nothing settled" in A.format_report(rep)


def test_approval_from_an_indirect_call_is_a_possible_write(chain):
    log = (CHALLENGE_SPONSOR, QUOTA_RESERVED_TOPIC, "0x" + W(1) + W(0))
    chain.plain(1005, OTHER, "0xdeadbeef", [log])
    b = only(run_audit(chain, from_block=1001, to_block=1010))
    assert b["verdict"] == A.NOT_RECONCILABLE


def test_success_without_approval_log_is_unknown(chain):
    h, block = chain.send_call("C")
    chain.receipts[h]["status"] = "0x1"
    b = only(run_audit(chain, blocks=[block]))
    assert b["verdict"] == A.UNKNOWN and "not established" in b["reasons"][0]


def _is_vault(offset):
    return lambda block: (
        lambda m, p: (
            m == "eth_call" and p[0]["data"] == VAULT_STATUS and int(p[1], 16) == block + offset
        )
    )


FAILURES = {
    "vault before": _is_vault(-1),
    "vault after": _is_vault(0),
    "block": lambda block: lambda m, p: m == "eth_getBlockByNumber",
    "sponsor logs": lambda block: lambda m, p: m == "eth_getLogs" and p[0]["address"] == SPONSOR,
    "registry logs": lambda block: lambda m, p: m == "eth_getLogs" and p[0]["address"] == REGISTRY,
    "receipt": lambda block: lambda m, p: m == "eth_getTransactionReceipt",
    "balance": lambda block: lambda m, p: m == "eth_getBalance",
}


@pytest.mark.parametrize("name", FAILURES)
def test_any_failed_read_gives_unknown(chain, name):
    _, block = chain.send_call("B")
    chain.send_call("C", block=block)
    chain.broken = FAILURES[name](block)
    rep = run_audit(chain, blocks=[block])
    assert only(rep)["verdict"] == A.UNKNOWN and not rep["all_matched"]
    assert rep["totals"]["blocks_summed"] == 0


def test_failed_log_span_and_unresolved_hash_are_never_all_matched(chain):
    h, block = chain.send_call("B")
    rep = run_audit(chain, txs=[h, "0x" + "00" * 32])
    assert (
        only(rep)["verdict"] == A.MATCHED
        and rep["unresolved_transactions"]
        and not rep["all_matched"]
    )
    chain.broken = lambda m, p: m == "eth_getLogs" and "topics" in p[0]
    rep = run_audit(chain, from_block=1001, to_block=chain.block)
    assert rep["failed_log_spans"] == [[1001, chain.block]] and not rep["all_matched"]
    assert any(x.startswith("log read failed") for x in rep["problems"])


def test_range_is_read_in_spans_and_shows_change_outside_blocks(chain):
    chain.send_call("B")
    chain.move_vault(2500, -999)
    rep = run_audit(chain, from_block=1001, to_block=3200)
    assert only(rep)["verdict"] == A.MATCHED
    assert rep["outside_audited_blocks_wei"] == 999 and not rep["all_matched"]


def test_empty_range_is_not_all_matched(chain):
    rep = run_audit(chain, from_block=1001, to_block=1002)
    assert rep["blocks"] == [] and not rep["all_matched"]


def test_wrong_chain_is_refused(chain, monkeypatch):
    real = chain.handle
    monkeypatch.setattr(chain, "handle", lambda m, p: "0x1" if m == "eth_chainId" else real(m, p))
    with pytest.raises(A.AuditError):
        run_audit(chain, blocks=[1001])


# ---- command line, record and replay


def parse(argv):
    p = argparse.ArgumentParser()
    audit_cli.register(p.add_subparsers(dest="cmd"))
    return p.parse_args(["audit"] + argv)


def cli(argv, chain=None, env=None):
    return audit_cli.run(parse(argv), env or {}, transport=chain.transport if chain else None)


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(audit_cli, "MAX_RPS", 10**9)


@pytest.fixture
def offline(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("network used")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


def test_exit_codes(chain, capsys):
    h, block = chain.send_call("B")
    assert cli(["--tx", h], chain) == 0 and "result: all matched" in capsys.readouterr().out
    chain.move_vault(block, -1)
    assert cli(["--blocks", str(block), "--json"], chain) == 1
    assert json.loads(capsys.readouterr().out)["blocks"][0]["verdict"] == A.UNEXPLAINED


@pytest.mark.parametrize(
    "argv", [[], ["--from-block", "5"], ["--from-block", "9", "--to-block", "5"]]
)
def test_usage_errors_return_2(chain, argv, capsys):
    assert cli(argv, chain) == 2 and "audit:" in capsys.readouterr().err


@pytest.mark.parametrize(
    "argv", [["--blocks", "0"], ["--tx", "0x12"], ["--record", "a", "--replay", "b"]]
)
def test_parser_rejects_bad_values(argv):
    with pytest.raises(SystemExit) as e:
        parse(argv)
    assert e.value.code == 2


def test_record_then_replay_is_identical_without_network(chain, tmp_path, capsys, offline):
    ok, block = chain.send_call("B")
    declined, _ = chain.send_call("C")
    url = "https://node.example/v1/SECRETKEY"
    chain.broken = lambda m, p: m == "eth_getBalance"  # its error text echoes the URL
    d = str(tmp_path / "rec")
    args = ["--tx", f"{ok},{declined}", "--record", d, "--json"]
    ns = parse(args)
    ns.rpc = "env"
    assert audit_cli.run(ns, {"GASREEF_RPC_URL": url}, transport=chain.transport) == 1
    live = capsys.readouterr().out
    text = (tmp_path / "rec" / RECORD_FILE).read_text()
    assert "SECRETKEY" not in text and "node.example" not in text and "<url>" in text
    assert cli(["--replay", d, "--json"]) == 1
    assert capsys.readouterr().out == live


def test_replay_miss_is_an_error(chain, tmp_path, capsys, offline):
    h, block = chain.send_call("B")
    d = str(tmp_path)
    assert cli(["--blocks", str(block), "--record", d], chain) == 0
    capsys.readouterr()
    assert cli(["--replay", d, "--blocks", str(block + 1)]) == 2
    out = capsys.readouterr()
    assert out.out == "" and "no answer" in out.err
    with pytest.raises(ReplayMiss):
        Rpc("replay", transport=Replayer(d), sleep=lambda s: None).call(
            "eth_getBalance", [OTHER, "0x1"]
        )


def test_missing_or_broken_record_returns_2(tmp_path, capsys):
    assert cli(["--replay", str(tmp_path)]) == 2
    (tmp_path / RECORD_FILE).write_text("{}")
    assert cli(["--replay", str(tmp_path)]) == 2
    assert "cannot read the record" in capsys.readouterr().err
    Recorder().save(tmp_path, {})
    assert cli(["--replay", str(tmp_path)]) == 2
    assert "holds no request" in capsys.readouterr().err


@pytest.mark.parametrize(
    "method,params",
    [
        ("eth_getBalance", [OTHER, "latest"]),
        ("eth_call", [{"to": OTHER}, "pending"]),
        ("eth_call", [{"to": OTHER}]),
        ("eth_getLogs", [{"address": OTHER}]),
        ("eth_blockNumber", []),
        ("eth_sendRawTransaction", ["0x00"]),
    ],
)
def test_recorder_refuses_moving_and_write_requests(method, params):
    sent = []
    rec = Recorder(lambda *a: sent.append(a))
    with pytest.raises(ReplayError):
        Rpc("http://fake", transport=rec, sleep=lambda s: None).call(method, params)
    assert not sent
    with pytest.raises(ReplayError):
        check_fixed(method, params)


def test_network_errors_and_retries_replay_in_order(tmp_path):
    answers = iter([OSError(), (429, ""), (200, '{"result":"0x1"}'), (502, "<html>")])

    def flaky(url, body, timeout):
        a = next(answers)
        if isinstance(a, Exception):
            raise a
        return a

    rec = Recorder(flaky)
    assert Rpc("u", transport=rec, sleep=lambda s: None).call("eth_chainId") == "0x1"
    rec.save(tmp_path, {})
    again = Rpc("replay", transport=Replayer(tmp_path), sleep=lambda s: None)
    assert again.call("eth_chainId") == "0x1" and again.requests == 3


def test_record_script_records_and_replays(chain, tmp_path, capsys):
    hashes = [chain.send_call("B")[0], chain.send_call("C")[0], chain.send_call("A", arg=0)[0]]
    proof = tmp_path / "run.json"
    proof.write_text(
        json.dumps(
            {"sponsor": CHALLENGE_SPONSOR, "scenarios": [{"tx": {"hash": h}} for h in hashes]}
        )
    )
    out = tmp_path / "audit"
    assert (
        record_audit.main(["--proof", str(proof), "--out", str(out)], transport=chain.transport)
        == 0
    )
    printed = capsys.readouterr().out
    assert "replay: identical" in printed and printed.count("MATCHED") == 3
    assert json.loads((out / "report.json").read_text())["all_matched"]
    assert set(chain.calls) - {"eth_sendRawTransaction"} <= {
        "eth_chainId",
        "eth_getBlockByNumber",
        "eth_getLogs",
        "eth_call",
        "eth_getTransactionReceipt",
        "eth_getBalance",
    }


def test_record_script_reports_a_failed_record(tmp_path, chain, monkeypatch, capsys):
    proof = tmp_path / "run.json"
    proof.write_text(
        json.dumps(
            {"sponsor": CHALLENGE_SPONSOR, "scenarios": [{"tx": {"hash": "0x" + "11" * 32}}]}
        )
    )
    real = chain.handle
    monkeypatch.setattr(chain, "handle", lambda m, p: "0x1" if m == "eth_chainId" else real(m, p))
    assert (
        record_audit.main(
            ["--proof", str(proof), "--out", str(tmp_path / "x")], transport=chain.transport
        )
        == 2
    )
    assert not (tmp_path / "x").exists()


def test_module_entry_point(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert audit_cli.main(["--replay", str(tmp_path)]) == 2


def test_range_finds_the_approval_logs_of_every_sponsor_kind(chain):
    topic = A.SPONSORED_TOPIC
    chain.plain(1500, CHALLENGE_SPONSOR, logs=[(CHALLENGE_SPONSOR, topic, "0x" + W(1))])
    rep = run_audit(chain, from_block=1001, to_block=2000)
    assert [b["block"] for b in rep["blocks"]] == [1500]
