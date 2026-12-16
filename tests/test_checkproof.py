import copy
import json


from gasreef import cli
from gasreef.checkproof import check_run
from gasreef.rpc import Rpc


def _run(world, capsys):
    chain, addr, tmp = world
    assert (
        cli.main(
            ["verify", "--broadcast", "--out", str(tmp / "proof"), "--proof-md", str(tmp / "P.md")]
        )
        == 0
    )
    capsys.readouterr()
    f = next((tmp / "proof").glob("run-*.json"))
    return chain, f, json.loads(f.read_text())


def _rpc(chain):
    return Rpc("http://fake", transport=chain.transport, sleep=lambda s: None)


def _statuses(rep):
    return {(r["id"], k["check"]): k["status"] for r in rep["results"] for k in r["checks"]}


def test_check_proof_passes_on_an_honest_run(world, capsys):
    chain, f, ev = _run(world, capsys)
    rep = check_run(_rpc(chain), ev)
    assert (
        rep["failed"] == 0
        and rep["skipped"] == 0
        and rep["passed"] > 50
        and rep["history_available"]
    )
    assert cli.main(["check-proof", str(f)]) == 0
    assert "summary:" in capsys.readouterr().out


def test_check_proof_no_history_skips_only_past_state_checks(world, capsys):
    chain, f, ev = _run(world, capsys)
    rep = check_run(_rpc(chain), ev, history=False)
    st = _statuses(rep)
    assert rep["failed"] == 0 and rep["skipped"] == 12
    assert all(
        v == "SKIP"
        for (i, c), v in st.items()
        if c in ("budgets_at_recorded_blocks", "sender_balance_delta_on_chain")
    )


def test_check_proof_detects_tampering(world, capsys):
    chain, f, ev = _run(world, capsys)
    bad = copy.deepcopy(ev)
    bad["scenarios"][4]["post"]["budgets"]["A"] += 1  # a-revert: claim a smaller spend
    st = _statuses(check_run(_rpc(chain), bad))
    assert (
        st[("a-revert", "log_budget_arithmetic")] == "FAIL"
        and st[("a-revert", "budgets_at_recorded_blocks")] == "FAIL"
    )
    bad = copy.deepcopy(ev)
    bad["scenarios"][0]["observed"] = "SPONSORED_OK"
    assert _statuses(check_run(_rpc(chain), bad))[("c-spoof", "outcome_reclassified")] == "FAIL"
    bad = copy.deepcopy(ev)
    bad["scenarios"][5]["tx"]["hash"] = "0x" + "ab" * 32
    assert _statuses(check_run(_rpc(chain), bad))[("b-control", "tx_found")] == "FAIL"
    bad = copy.deepcopy(ev)
    bad["scenarios"][1]["call"]["value"] = 0
    assert _statuses(check_run(_rpc(chain), bad))[("a-value", "request_matches_record")] == "FAIL"


def test_check_proof_cli_exit_code_on_failure(world, capsys, tmp_path):
    chain, f, ev = _run(world, capsys)
    ev["scenarios"][2]["gas"] = 1
    p = tmp_path / "bad.json"
    p.write_text(json.dumps(ev))
    assert cli.main(["check-proof", str(p), "--no-history"]) == 2
    assert "FAIL" in capsys.readouterr().out


def test_check_proof_reports_unavailable_history_as_skip(world, capsys):
    chain, f, ev = _run(world, capsys)
    real = chain.transport

    def no_history(url, body, timeout):
        req = json.loads(body)
        if req["method"] in ("eth_call", "eth_getBalance") and req["params"][-1] != "latest":
            return 200, json.dumps({"error": {"code": -32000, "message": "missing trie node"}})
        return real(url, body, timeout)

    rep = check_run(Rpc("http://fake", transport=no_history, sleep=lambda s: None), ev)
    assert rep["failed"] == 0 and rep["skipped"] == 12 and not rep["history_available"]


def test_check_proof_rejects_a_trimmed_record(world, capsys):
    chain, f, ev = _run(world, capsys)
    trimmed = copy.deepcopy(ev)
    trimmed["scenarios"] = trimmed["scenarios"][-2:]
    assert (
        _statuses(check_run(_rpc(chain), trimmed, history=False))[("ledger", "full_scenario_list")]
        == "FAIL"
    )
    assert (
        _statuses(check_run(_rpc(chain), ev, history=False))[("ledger", "full_scenario_list")]
        == "PASS"
    )
