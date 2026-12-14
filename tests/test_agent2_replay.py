"""FEAT-06: `check-proof` can be recorded once and replayed with no network and no key."""
import copy
import json
import pathlib
import sys

import pytest

from gasreef import cli
from gasreef.checkproof import check_run, check_with_transport, render_json, replay_rpc
from gasreef.replay import Replayer, ReplayError, ReplayMiss, has_url, no_network
from gasreef.rpc import Rpc

from test_verify_flow import world  # noqa: F401  (fixture)

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "scripts"))
import record_proof  # noqa: E402
import reproduce  # noqa: E402


@pytest.fixture
def run(world, capsys):  # noqa: F811
    """A fake verified run: its proof file, and the chain it was made on."""
    chain, addr, tmp = world
    assert cli.main(["verify", "--broadcast", "--out", str(tmp / "proof"),
                     "--proof-md", str(tmp / "P.md")]) == 0
    capsys.readouterr()
    proof = next((tmp / "proof").glob("run-*.json"))
    return chain, proof, tmp / "replay"


def record(chain, proof, out, transport=None):
    return record_proof.main(["--proof", str(proof), "--out", str(out)],
                             transport=transport or chain.transport)


def test_a_recorded_run_replays_with_the_network_blocked(run, capsys, monkeypatch):
    chain, proof, out = run
    assert record(chain, proof, out) == 0
    text = capsys.readouterr().out
    assert "checks:" in text and "0 FAIL, 0 SKIP" in text and "identical to the live output" in text
    # Any use of the HTTP client during the replay would be a network call.
    monkeypatch.setattr("gasreef.rpc._http", lambda *a: pytest.fail("network call"))
    monkeypatch.setattr("gasreef.replay._http", lambda *a: pytest.fail("network call"))
    assert reproduce.main(["--proof", str(proof), "--replay", str(out)]) == 0
    text = capsys.readouterr().out
    assert "result: all checks passed" in text and "a-revert" in text and "ledger" in text
    live = check_run(Rpc("http://fake", transport=chain.transport, sleep=lambda s: None),
                     json.loads(proof.read_text()))
    assert f"checks: {live['passed']} of {live['passed']} passed, 0 failed, 0 skipped" in text


def test_the_replay_report_equals_the_live_report_byte_for_byte(run):
    chain, proof, out = run
    assert record(chain, proof, out) == 0
    ev = json.loads(proof.read_text())
    live = check_run(Rpc("http://fake", transport=chain.transport, sleep=lambda s: None), ev)
    with no_network():
        replayed = check_with_transport(ev, Replayer(out))
        via_rpc = check_run(replay_rpc(out), ev)
    assert render_json(live) == render_json(replayed) == render_json(via_rpc)
    assert (out / "report.json").read_text() == render_json(live) + "\n"


def test_the_record_holds_no_url_and_no_key(run, world):
    chain, proof, out = run
    real = chain.transport
    secret = "http://secret.example/v1/abc123"

    def leaky(url, body, timeout):  # a node that echoes its address in an error
        req = json.loads(body)
        if req["method"] in ("eth_call", "eth_getBalance") and req["params"][-1] != "latest":
            return 200, json.dumps({"error": {"code": -32000, "message": f"failed at {secret}"}})
        return real(url, body, timeout)

    assert record(chain, proof, out, leaky) == 1  # the checks that need history are skipped
    text = (out / "rpc.json").read_text()
    assert "secret.example" not in text and "abc123" not in text and not has_url(text)
    assert "fake" not in text and "GASREEF_KEY" not in text
    request = json.loads(text)["request"]
    assert set(request) == {"kind", "proof_sha256", "history"} and request["kind"] == "check-proof"


def test_a_replay_miss_is_an_error_and_never_a_network_call(run, capsys, monkeypatch):
    chain, proof, out = run
    assert record(chain, proof, out) == 0
    record_file = out / "rpc.json"
    rec = json.loads(record_file.read_text())
    rec["entries"] = [e for e in rec["entries"] if e["method"] != "eth_getTransactionReceipt"][:]
    record_file.write_text(json.dumps(rec))
    capsys.readouterr()
    monkeypatch.setattr("gasreef.rpc._http", lambda *a: pytest.fail("network call"))
    assert reproduce.main(["--proof", str(proof), "--replay", str(out)]) == 2
    err = capsys.readouterr().err
    assert "the record has no answer for eth_getTransactionReceipt" in err


def test_the_replayer_raises_a_miss_for_an_unrecorded_request(run):
    chain, proof, out = run
    assert record(chain, proof, out) == 0
    transport = Replayer(out)
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "eth_getBalance",
                       "params": ["0x" + "12" * 20, "0x1"]}).encode()
    with pytest.raises(ReplayMiss):
        transport("x", body, 1)


def test_a_different_proof_file_is_refused(run, capsys, tmp_path):
    chain, proof, out = run
    assert record(chain, proof, out) == 0
    other = tmp_path / "other.json"
    ev = json.loads(proof.read_text())
    ev["scenarios"][0]["gas"] += 1
    other.write_text(json.dumps(ev))
    capsys.readouterr()
    assert reproduce.main(["--proof", str(other), "--replay", str(out)]) == 2
    assert "not the one the record was made from" in capsys.readouterr().err


def test_a_changed_report_is_refused(run, capsys):
    chain, proof, out = run
    assert record(chain, proof, out) == 0
    (out / "report.json").write_text("{}\n")
    capsys.readouterr()
    assert reproduce.main(["--proof", str(proof), "--replay", str(out)]) == 2
    assert "differs from the saved report" in capsys.readouterr().err


def test_a_missing_or_unusable_record_exits_2(run, capsys, tmp_path):
    chain, proof, out = run
    assert reproduce.main(["--proof", str(proof), "--replay", str(tmp_path / "none")]) == 2
    assert "cannot read the record" in capsys.readouterr().err
    (tmp_path / "bad").mkdir()
    (tmp_path / "bad" / "rpc.json").write_text("not json")
    assert reproduce.main(["--proof", str(proof), "--replay", str(tmp_path / "bad")]) == 2
    assert reproduce.main(["--proof", str(tmp_path / "missing.json"), "--replay", str(out)]) == 2
    assert "cannot use the record or the proof file" in capsys.readouterr().err


def test_a_failed_check_is_recorded_and_reproduced_as_a_failure(run, capsys, tmp_path):
    chain, proof, out = run
    ev = json.loads(proof.read_text())
    bad = copy.deepcopy(ev)
    bad["scenarios"][2]["gas"] = 1  # the transaction no longer matches the record
    bad_file = tmp_path / "bad-run.json"
    bad_file.write_text(json.dumps(bad))
    assert record(chain, bad_file, out) == 1
    assert "FAIL" in capsys.readouterr().out
    assert reproduce.main(["--proof", str(bad_file), "--replay", str(out)]) == 1
    assert "result: not all checks passed" in capsys.readouterr().out


def test_a_record_without_history_is_not_a_full_pass(run, capsys):
    chain, proof, out = run
    real = chain.transport

    def no_history(url, body, timeout):
        req = json.loads(body)
        if req["method"] in ("eth_call", "eth_getBalance") and req["params"][-1] != "latest":
            return 200, json.dumps({"error": {"code": -32000, "message": "missing trie node"}})
        return real(url, body, timeout)

    assert record(chain, proof, out, no_history) == 1
    assert "SKIP" in capsys.readouterr().out
    assert reproduce.main(["--proof", str(proof), "--replay", str(out)]) == 1
    assert "result: not all checks passed" in capsys.readouterr().out


def test_recording_refuses_a_moving_block_tag(run, capsys, monkeypatch):
    chain, proof, out = run

    def moving(rpc, ev, history=True):
        rpc.call("eth_getBalance", ["0x" + "12" * 20, "latest"])
        return {}

    monkeypatch.setattr(record_proof, "check_run", moving)
    assert record(chain, proof, out) == 2
    assert "moving block tag" in capsys.readouterr().err
    assert not (out / "rpc.json").exists()


def test_recording_with_an_unreadable_proof_file_exits_2(capsys, tmp_path):
    assert record_proof.main(["--proof", str(tmp_path / "none.json"),
                              "--out", str(tmp_path / "o")]) == 2
    assert "cannot read the proof file" in capsys.readouterr().err


def test_recording_sends_nothing(run):
    chain, proof, out = run
    sent_before = len(chain.txs)
    methods = []
    real = chain.transport

    def spy(url, body, timeout):
        methods.append(json.loads(body)["method"])
        return real(url, body, timeout)

    assert record(chain, proof, out, spy) == 0
    assert "eth_sendRawTransaction" not in methods and len(chain.txs) == sent_before


def test_no_network_blocks_connections():
    import socket

    with no_network():
        with pytest.raises(AssertionError):
            socket.create_connection(("127.0.0.1", 9))
    assert socket.create_connection  # restored


def test_the_replayer_rejects_a_record_it_cannot_read(tmp_path):
    (tmp_path / "rpc.json").write_text(json.dumps({"format": 99, "request": {}, "entries": []}))
    with pytest.raises(ReplayError):
        Replayer(tmp_path)
