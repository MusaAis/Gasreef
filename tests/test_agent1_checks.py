"""FEAT-01 and FEAT-02: the checklist, the plain headline, and the decision that both share."""

import json

import pytest

from gasreef import Call
from gasreef import checks as cl
from gasreef.decide import Facts, Outcome, predict
from gasreef.networks import CHALLENGE_SPONSOR, REFERENCE_APP
from gasreef.preflight import build_context, preflight
from gasreef.probe import run_data

from test_agent1_support import GWEI, make_world

PROS = 10**18
RUN1 = Call(REFERENCE_APP, 0, run_data(1))
RUN0 = Call(REFERENCE_APP, 0, run_data(0))


def pf(rpc, addr, label="A", call=RUN1, gas=45_000, fee=GWEI):
    return preflight(rpc, build_context(addr[label], 1, gas, fee, [call]), CHALLENGE_SPONSOR)


def by_id(res):
    return {c["id"]: c for c in res["checks"]}


def test_checklist_has_every_id_in_contract_order():
    _, rpc, _, addr = make_world()
    res = pf(rpc, addr)
    assert (
        [c["id"] for c in res["checks"]]
        == list(cl.IDS)
        == [
            "chain",
            "activated",
            "nonce",
            "fee-cap",
            "vault",
            "exit",
            "sponsor-decision",
            "quota",
            "target-sim",
            "sponsored-sim",
            "gas-size",
        ]
    )
    for c in res["checks"]:
        assert set(c) == {"id", "status", "detail", "fix"}
        assert c["status"] in ("PASS", "WARN", "FAIL", "UNKNOWN")
        assert (c["fix"] is None) == (c["status"] == "PASS")


def test_success_headline_says_the_sponsor_pays_and_gives_the_budget():
    _, rpc, _, addr = make_world()
    res = pf(rpc, addr, gas=45_000)
    h = res["headline"]
    assert h.startswith("Sponsored:") and "the sponsor pays" in h
    assert (
        "0.000045 PROS" in h and "more sends" in h
    )  # reservation 45,000 x 1 gwei and the sends left
    assert res["verdict"].outcome == Outcome.SPONSORED_OK


def test_decline_headline_says_who_pays_and_the_fix_is_specific():
    _, rpc, _, addr = make_world()
    res = pf(rpc, addr, label="C")  # no budget
    assert res["headline"].startswith(
        "Declined: the sponsor will not pay. If you send it anyway, you pay gas."
    )
    c = by_id(res)["sponsor-decision"]
    assert c["status"] == "FAIL" and "InsufficientBudget" in c["detail"] and "budget" in c["fix"]


def test_app_revert_headline_names_the_reservation():
    _, rpc, _, addr = make_world()
    res = pf(rpc, addr, call=RUN0, gas=150_000)
    assert res["headline"].startswith("App reverts:") and "0.00015 PROS" in res["headline"]
    assert by_id(res)["target-sim"]["status"] == "FAIL" and by_id(res)["target-sim"]["fix"]


def test_pre_inclusion_headline_for_a_fee_cap_over_the_vault_cap():
    _, rpc, _, addr = make_world()
    res = pf(rpc, addr, fee=30 * GWEI)
    assert res["headline"].startswith("Rejected before inclusion:")
    c = by_id(res)["fee-cap"]
    assert (
        c["status"] == "FAIL"
        and "TX_SPONSOR_GASPRICE_TOO_HIGH" in c["detail"]
        and str(20 * GWEI) in c["fix"]
    )


def test_unknown_headline_prefix():
    chain, rpc, _, addr = make_world()
    chain.fail_rpc("eth_chainId", code=-32603, message="internal error")
    h = pf(rpc, addr)["headline"]
    assert h.startswith("Unknown:") and "chain id" in h


def test_every_headline_starts_with_a_contract_prefix():
    prefixes = ("Sponsored:", "Declined:", "App reverts:", "Rejected before inclusion:", "Unknown:")
    chain, rpc, _, addr = make_world()
    for kw in (dict(), dict(label="C"), dict(call=RUN0, gas=150_000), dict(fee=30 * GWEI)):
        assert pf(rpc, addr, **kw)["headline"].startswith(prefixes)


def test_a_check_with_a_fail_outranks_a_warn_and_a_warn_never_blocks():
    _, rpc, _, addr = make_world()
    res = pf(rpc, addr)
    assert (
        by_id(res)["vault"]["status"] == "WARN" and res["verdict"].outcome == Outcome.SPONSORED_OK
    )


def test_one_send_over_a_quarter_of_the_budget_warns():
    _, rpc, _, addr = make_world(budgets=None)
    # A has 0.02 PROS. 300,000 gas x 1 gwei = 0.0003 PROS: 1%. Use a bigger reservation instead.
    res = pf(rpc, addr, gas=300_000, fee=20 * GWEI)  # 0.006 PROS = 30% of 0.02 PROS
    g = by_id(res)["gas-size"]
    assert g["status"] == "WARN" and "30% of the remaining budget" in " ".join(
        res["verdict"].reasons
    )


def test_fewer_than_ten_sends_left_warns():
    chain, rpc, _, addr = make_world()
    chain.budget[addr["A"].lower()] = chain.bhist[1000][addr["A"].lower()] = 3 * 10**15
    res = pf(rpc, addr, gas=300_000)  # reserves 3e14: 9 sends remain after this one
    assert by_id(res)["gas-size"]["status"] == "WARN"
    assert any("only 9 sends" in r for r in res["verdict"].reasons)


def test_checks_agree_with_predict_for_a_matrix_of_facts():
    cases = [
        Facts(True, 1, 10**14),
        Facts(False, 1, 10**14),
        Facts(True, 0, 10**14),
        Facts(True, None, 10**14),
        Facts(True, 1, 10**14, allowance_remaining=10**13),
        Facts(True, 1, 10**14, app_call_reverts=True),
        Facts(True, 1, 10**14, decision="WrongTarget"),
        Facts(True, 1, 10**14, max_fee=3, vault_cap=2),
        Facts(
            True,
            1,
            10**14,
            vault_status="BLOCKED",
            vault_reason="locked balance is 0",
            vault_locked_wei=0,
            vault_water_wei=5,
            gas_units=1,
        ),
        Facts(True, 1, 10**14, target_sim="UNKNOWN", target_sim_detail="x"),
        Facts(True, 1, 10**14, require_all=True),
    ]
    for f in cases:
        name, _ = cl.outcome_of(cl.evaluate(f))
        assert predict(f).outcome.value == name


def test_missing_values_are_unknown_when_all_reads_are_required():
    f = Facts(True, 1, 10**14, require_all=True)
    statuses = {c.id: c.status for c in cl.evaluate(f)}
    assert statuses["vault"] == statuses["nonce"] == statuses["chain"] == "UNKNOWN"
    assert predict(f).outcome == Outcome.UNKNOWN


def test_check_needs_a_fix_text_unless_it_passes():
    with pytest.raises(ValueError):
        cl.Check("vault", "FAIL", "x")
    assert cl.Check("vault", "PASS", "x", "ignored").fix is None


def test_pros_formatting_is_exact():
    assert cl.pros(10**18) == "1" and cl.pros(45_000 * GWEI) == "0.000045" and cl.pros(0) == "0"
    assert cl.pros(None) == "n/a" and cl.pros(10**18 + 1) == "1.000000000000000001"


def test_cli_preflight_json_has_headline_and_checks(monkeypatch, tmp_path, capsys):
    from gasreef import cli
    from gasreef.rpc import Rpc

    chain, _, keys, addr = make_world()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        cli,
        "make_rpc",
        lambda args, env: Rpc("http://fake", transport=chain.transport, sleep=lambda s: None),
    )
    code = cli.main(
        [
            "preflight",
            "--from",
            addr["A"],
            "--sponsor",
            "challenge",
            "--app-run",
            "1",
            "--gas",
            "45000",
            "--json",
        ]
    )
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["headline"].startswith("Sponsored:") and len(out["checks"]) == 11
    assert out["outcome"] == "SPONSORED_OK" and "facts" in out and out["nonce"] == 1
    cli.main(
        [
            "preflight",
            "--from",
            addr["A"],
            "--sponsor",
            "challenge",
            "--app-run",
            "1",
            "--gas",
            "45000",
        ]
    )
    text = capsys.readouterr().out.splitlines()
    assert text[0].startswith("Sponsored:") and text[1].startswith("  [PASS] chain")
