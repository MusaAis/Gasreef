import json
import os


from gasreef import cli
from gasreef.challenge import check_payment
from gasreef.abi import Call, PaymentContext
from gasreef.decide import Facts, Outcome, classify, predict
from gasreef.networks import CHAIN_ID, CHALLENGE_SPONSOR, REFERENCE_APP
from gasreef.probe import run_data
from gasreef.rpc import Rpc
from gasreef.verify import evaluate





def test_budget_command(world, capsys):
    chain, addr, _ = world
    assert cli.main(["budget"]) == 0
    out = capsys.readouterr().out
    assert "max gas limit=300000" in out and "A " in out


def test_checkpayment_decisions(world):
    chain, addr, _ = world
    rpc = Rpc("http://fake", transport=chain.transport, sleep=lambda s: None)
    good = PaymentContext(
        CHAIN_ID, addr["A"], 1, 150000, 10**9, 0, [Call(REFERENCE_APP, 0, run_data(1))]
    )
    assert check_payment(rpc, CHALLENGE_SPONSOR, good)[0] == "Approved"
    c = PaymentContext(
        CHAIN_ID, addr["C"], 1, 150000, 10**9, 0, [Call(REFERENCE_APP, 0, run_data(1))]
    )
    assert check_payment(rpc, CHALLENGE_SPONSOR, c)[0] == "InsufficientBudget"
    over = PaymentContext(
        CHAIN_ID, addr["A"], 1, 350000, 10**9, 0, [Call(REFERENCE_APP, 0, run_data(1))]
    )
    assert check_payment(rpc, CHALLENGE_SPONSOR, over)[0] == "GasLimitTooHigh"
    val = PaymentContext(
        CHAIN_ID, addr["A"], 1, 150000, 10**9, 0, [Call(REFERENCE_APP, 1, run_data(1))]
    )
    assert check_payment(rpc, CHALLENGE_SPONSOR, val)[0] == "NonZeroValue"


def test_verify_dry_run_sends_nothing(world, capsys):
    chain, addr, _ = world
    assert cli.main(["verify"]) == 0
    out = capsys.readouterr().out
    assert "dry run only" in out and "c-spoof" in out and not chain.txs


def test_sizing_evidence_set_is_a_dry_run(world, capsys):
    chain, _, _ = world
    assert cli.main(["verify", "--set", "sizing"]) == 0
    out = capsys.readouterr().out
    assert "sizing-default: predicted SPONSORED_OK" in out
    assert "sizing-sized: predicted SPONSORED_OK" in out
    assert "dry run only" in out and not chain.txs


def test_extended_evidence_set_records_each_prediction_before_sends(world, capsys):
    chain, _, _ = world
    assert cli.main(["verify", "--set", "extended"]) == 0
    out = capsys.readouterr().out
    assert "extended-run-2: predicted SPONSORED_OK" in out
    assert "extended-low-gas: predicted APP_REVERT_QUOTA_BURNED" in out
    assert "extended-fee-cap: predicted REJECTED_PRE_INCLUSION" in out
    assert "dry run only" in out and not chain.txs


def test_verify_broadcast_end_to_end(world, capsys):
    chain, addr, tmp = world
    code = cli.main(
        ["verify", "--broadcast", "--out", str(tmp / "proof"), "--proof-md", str(tmp / "PROOF.md")]
    )
    out = capsys.readouterr().out
    assert code == 0, out
    ev = json.loads(next((tmp / "proof").glob("run-*.json")).read_text())
    assert [s["id"] for s in ev["scenarios"]] == [
        "c-spoof",
        "a-value",
        "a-gascap",
        "a-selector",
        "a-revert",
        "b-control",
    ]
    assert all(s["passed"] and s["prediction_matched"] for s in ev["scenarios"])
    # declines left budgets untouched; the revert spent the reservation; control is free for B
    first = ev["scenarios"][0]
    assert first["pre"]["budgets"] == first["post"]["budgets"]
    revert = next(s for s in ev["scenarios"] if s["id"] == "a-revert")
    assert revert["pre"]["budgets"]["A"] - revert["post"]["budgets"]["A"] == 150000 * 10**9
    md = (tmp / "PROOF.md").read_text()
    assert (
        ev["scenarios"][-1]["tx"]["hash"] in md
        and "Budget ledger" in md
        and "Fee attribution" in md
    )
    assert "GASREEF_KEY" not in md and all(
        k not in md for k in open(tmp / ".env").read().split("=0x")[1:2]
    )


def test_classify_challenge_receipts():
    reserved = {"kind": "QuotaReserved", "charged": 10, "remaining": 5}
    base = {"type": "0x53", "from": "0x" + "11" * 20}
    assert (
        classify({"receipt": dict(base, status="0x1"), "approval_events": [reserved]}).outcome
        == Outcome.SPONSORED_OK
    )
    assert (
        classify({"receipt": dict(base, status="0x0"), "approval_events": [reserved]}).outcome
        == Outcome.APP_REVERT_QUOTA_BURNED
    )
    declined = dict(base, status="0x0", gasUsed="0xa", effectiveGasPrice="0x1")
    assert (
        classify({"receipt": declined, "approval_events": [], "sender_delta_wei": -10}).outcome
        == Outcome.REJECTED_INCLUDED
    )


def test_predict_challenge_and_gas_bloat():
    assert (
        predict(Facts(True, 0, 10**14, decision="WrongSelector")).outcome
        == Outcome.REJECTED_BY_SPONSOR
    )
    cap = predict(
        Facts(True, 1, 10**14, decision="Approved", max_fee=30 * 10**9, vault_cap=20 * 10**9)
    )
    assert (
        cap.outcome == Outcome.REJECTED_PRE_INCLUSION
        and "TX_SPONSOR_GASPRICE_TOO_HIGH" in cap.reasons[0]
    )
    bloat = predict(
        Facts(True, 1, 10**14, decision="Approved", gas_limit=300000, estimated_gas=36575)
    )
    assert bloat.outcome == Outcome.SPONSORED_OK and any(
        "x the expected need" in r and "60000" in r for r in bloat.reasons
    )
    low = predict(Facts(True, 1, 10**14, decision="Approved", gas_limit=20000, estimated_gas=36575))
    assert low.outcome == Outcome.APP_REVERT_QUOTA_BURNED


def test_evaluate_flags_a_leaking_decline():
    pre = {"budgets": {"A": 100, "B": 50, "C": 0}}
    post_ok = {"budgets": {"A": 100, "B": 50, "C": 0}}
    post_bad = {"budgets": {"A": 90, "B": 50, "C": 0}}
    assert all(
        evaluate("decline", "A", 10, 1, pre, post_ok, "REJECTED_INCLUDED", [], -5, 0).values()
    )
    assert not all(
        evaluate("decline", "A", 10, 1, pre, post_bad, "REJECTED_INCLUDED", [], -5, 0).values()
    )


def test_scan_flags_keys_and_ignores_env(tmp_path, monkeypatch):
    from gasreef.scan import scan

    key = "0x" + os.urandom(32).hex()
    (tmp_path / ".env").write_text(f"GASREEF_KEY_A={key}\n")
    (tmp_path / "ok.md").write_text("tx hash 0x" + os.urandom(32).hex() + " is public\n")
    n, hits = scan(str(tmp_path), [key])
    assert hits == [] and n == 1
    (tmp_path / "bad.txt").write_text(f"oops {key}\n")
    (tmp_path / "bad2.txt").write_text("PRIVATE_KEY_X=0x" + os.urandom(32).hex() + "\n")
    _, hits = scan(str(tmp_path), [key])
    assert {h[0] for h in hits} == {"bad.txt", "bad2.txt"}
