"""BUG-05 and BUG-07: the second simulation uses the signed fields; payer_data is shared."""

import pytest

from gasreef import Call, guarded_send
from gasreef.abi import encode_will_pay
from gasreef.decide import Outcome
from gasreef.networks import CHALLENGE_SPONSOR, REFERENCE_APP
from gasreef.preflight import build_context, preflight
from gasreef.probe import run_data

from test_agent1_support import GWEI, make_world

RUN1 = Call(REFERENCE_APP, 0, run_data(1))
RUN0 = Call(REFERENCE_APP, 0, run_data(0))


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr("gasreef.runner.time.sleep", lambda s: None)


def check(res, id_):
    return next(c for c in res["checks"] if c["id"] == id_)


def sim_calls(chain):
    return [
        p[0]
        for m, p in chain.calls
        if m == "eth_call" and p[0].get("to", "").lower() == REFERENCE_APP.lower()
    ]


def test_two_simulations_run_one_plain_and_one_with_the_signed_fields():
    chain, rpc, _, addr = make_world()
    res = preflight(
        rpc, build_context(addr["A"], 1, 45_000, GWEI, [RUN1], 7, b"\x01\x02"), CHALLENGE_SPONSOR
    )
    plain = [c for c in sim_calls(chain) if "gas" not in c]
    full = [c for c in sim_calls(chain) if "gas" in c]
    assert len(plain) == 1 and len(full) == 1
    assert set(plain[0]) == {"from", "to", "data", "value"}
    f = full[0]
    assert (f["gas"], f["maxFeePerGas"], f["maxPriorityFeePerGas"]) == (
        hex(45_000),
        hex(GWEI),
        hex(7),
    )
    assert f["payer"] == CHALLENGE_SPONSOR and f["payerData"] == "0x0102" and f["from"] == addr["A"]
    assert (check(res, "target-sim")["status"], check(res, "sponsored-sim")["status"]) == (
        "PASS",
        "PASS",
    )


def test_gas_limit_too_low_is_refused_by_the_simulation_not_the_table():
    chain, rpc, keys, addr = make_world()
    chain.estimate = 20_000  # the node estimate and the measured table (34,266) both allow 40,000
    chain.sim_gas_floor = 45_000  # the sponsored simulation runs out of gas below this
    res = preflight(rpc, build_context(addr["A"], 1, 40_000, GWEI, [RUN1]), CHALLENGE_SPONSOR)
    assert res["verdict"].outcome == Outcome.APP_REVERT_QUOTA_BURNED
    assert check(res, "gas-size")["status"] == "PASS"  # the table does not object
    c = check(res, "sponsored-sim")
    assert c["status"] == "FAIL" and "runs out of gas" in c["detail"] and "gasreef size" in c["fix"]
    assert res["headline"].startswith("App reverts:")
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=40_000, max_fee=GWEI)
    assert r.state == "refused" and not chain.sent()


def test_the_same_gas_limit_passes_when_the_simulation_allows_it():
    chain, rpc, _, addr = make_world()
    chain.sim_gas_floor = 45_000
    res = preflight(rpc, build_context(addr["A"], 1, 45_000, GWEI, [RUN1]), CHALLENGE_SPONSOR)
    assert res["verdict"].outcome == Outcome.SPONSORED_OK


def test_node_rejecting_the_extra_fields_is_unknown_not_success():
    chain, rpc, keys, addr = make_world()
    chain.fail_rpc(
        "eth_call", field="payer", code=-32602, message="invalid argument 0: unknown field payer"
    )
    res = preflight(rpc, build_context(addr["A"], 1, 45_000, GWEI, [RUN1]), CHALLENGE_SPONSOR)
    assert res["verdict"].outcome == Outcome.UNKNOWN
    assert (check(res, "target-sim")["status"], check(res, "sponsored-sim")["status"]) == (
        "PASS",
        "UNKNOWN",
    )
    assert (
        guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=45_000, max_fee=GWEI).state
        == "refused"
    )
    assert not chain.sent()


def test_plain_call_failing_while_the_sponsored_one_passes_still_refuses():
    chain, rpc, _, addr = make_world()
    chain.fail_rpc(
        "eth_call", to=REFERENCE_APP, without="gas", code=3, message="execution reverted"
    )
    res = preflight(rpc, build_context(addr["A"], 1, 45_000, GWEI, [RUN1]), CHALLENGE_SPONSOR)
    assert res["verdict"].outcome == Outcome.APP_REVERT_QUOTA_BURNED
    assert (
        check(res, "target-sim")["status"] == "FAIL"
        and check(res, "sponsored-sim")["status"] == "WARN"
    )


def test_app_revert_fails_both_simulations():
    chain, rpc, _, addr = make_world()
    res = preflight(rpc, build_context(addr["A"], 1, 150_000, GWEI, [RUN0]), CHALLENGE_SPONSOR)
    assert res["verdict"].outcome == Outcome.APP_REVERT_QUOTA_BURNED
    assert (check(res, "target-sim")["status"], check(res, "sponsored-sim")["status"]) == (
        "FAIL",
        "FAIL",
    )


def test_plain_transfer_skips_the_plain_simulation_only():
    chain, rpc, _, addr = make_world()
    res = preflight(
        rpc,
        build_context(addr["A"], 1, 100_000, GWEI, [Call(addr["A"], 0, b"")]),
        CHALLENGE_SPONSOR,
    )
    assert (
        res["facts"].target_sim == "NOT_APPLICABLE" and check(res, "target-sim")["status"] == "PASS"
    )
    assert res["facts"].sponsored_sim == "SUCCEEDED"


def test_a_multi_call_request_with_data_cannot_be_simulated():
    chain, rpc, _, addr = make_world()
    res = preflight(
        rpc, build_context(addr["A"], 1, 150_000, GWEI, [RUN1, RUN1]), CHALLENGE_SPONSOR
    )
    assert res["verdict"].outcome in (Outcome.UNKNOWN, Outcome.REJECTED_BY_SPONSOR)
    assert (
        check(res, "target-sim")["status"] == "UNKNOWN"
        and check(res, "sponsored-sim")["status"] == "UNKNOWN"
    )


# ---- BUG-07: payer_data reaches preflight, sizing, both simulations and the signature


def test_payer_data_is_simulated_and_signed_unchanged():
    chain, rpc, keys, addr = make_world()
    data = bytes.fromhex("deadbeef01")
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, payer_data=data)  # sizing runs too
    assert r.state == "confirmed"
    assert chain.txs[r.hash]["payerData"] == "0x" + data.hex()
    payer_fields = {c["payerData"] for c in sim_calls(chain) if "payer" in c}
    assert payer_fields == {"0x" + data.hex()}  # every sponsored simulation, sizing included
    will_pay = [
        p[0]["data"]
        for m, p in chain.calls
        if m == "eth_call" and p[0]["to"].lower() == CHALLENGE_SPONSOR.lower()
    ]
    assert will_pay and all(
        d.endswith("deadbeef01" + "00" * 27) for d in will_pay if "deadbeef01" in d
    )


def test_payer_data_defaults_to_empty_bytes():
    chain, rpc, keys, _ = make_world()
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=45_000, max_fee=GWEI)
    assert chain.txs[r.hash]["payerData"] == "0x"


def test_preflight_payer_data_argument_overrides_the_context():
    chain, rpc, _, addr = make_world()
    ctx = build_context(addr["A"], 1, 45_000, GWEI, [RUN1], payer_data=b"\x09")
    res = preflight(rpc, ctx, CHALLENGE_SPONSOR, payer_data=b"\x07\x07")
    assert res["ctx"].payer_data == b"\x07\x07"
    assert encode_will_pay(res["ctx"])[-64:].startswith("0707")
