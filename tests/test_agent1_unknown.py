"""BUG-01: a failed simulation or a failed required read is never a success (contract C1)."""

import pytest

from gasreef import Call, guarded_send
from gasreef.decide import Outcome
from gasreef.networks import CHALLENGE_SPONSOR, REFERENCE_APP
from gasreef.preflight import build_context, preflight
from gasreef.probe import run_data

from test_agent1_support import GWEI, make_world

RUN1 = Call(REFERENCE_APP, 0, run_data(1))
GAS = 45_000


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr("gasreef.runner.time.sleep", lambda s: None)


def run_preflight(rpc, addr, gas=GAS):
    ctx = build_context(addr["A"], 1, gas, GWEI, [RUN1])
    return preflight(rpc, ctx, CHALLENGE_SPONSOR)


def status_of(res, check_id):
    return next(c["status"] for c in res["checks"] if c["id"] == check_id)


EXEC_FAILED_CASES = [
    dict(code=3, message="execution reverted"),
    dict(code=-32015, message="The execution has run out of gas."),
    dict(code=-32000, message="invalid opcode: INVALID"),
]
UNKNOWN_CASES = [
    dict(code=-32603, message="internal error"),
    dict(code=-32005, message="rate limit exceeded"),
    dict(timeout=True),
    dict(empty=True),
]


@pytest.mark.parametrize("failure", EXEC_FAILED_CASES)
def test_execution_failures_mean_the_call_fails(failure):
    chain, rpc, keys, addr = make_world()
    chain.fail_rpc("eth_call", to=REFERENCE_APP, **failure)
    res = run_preflight(rpc, addr)
    assert res["verdict"].outcome == Outcome.APP_REVERT_QUOTA_BURNED
    assert status_of(res, "target-sim") == "FAIL"
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=GAS, max_fee=GWEI)
    assert (r.sent, r.state, r.hash) == (False, "refused", None) and not chain.sent()


@pytest.mark.parametrize("failure", UNKNOWN_CASES)
def test_other_failures_are_unknown_and_never_broadcast(failure):
    chain, rpc, keys, addr = make_world()
    chain.fail_rpc("eth_call", to=REFERENCE_APP, **failure)
    res = run_preflight(rpc, addr)
    assert res["verdict"].outcome == Outcome.UNKNOWN
    assert (
        status_of(res, "target-sim") == "UNKNOWN" and status_of(res, "sponsored-sim") == "UNKNOWN"
    )
    assert res["headline"].startswith("Unknown:")
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=GAS, max_fee=GWEI)
    assert (r.sent, r.state, r.predicted) == (False, "refused", Outcome.UNKNOWN)
    assert not chain.sent() and not chain.txs


def test_unknown_names_the_failing_read_and_the_rpc_error():
    chain, rpc, _, addr = make_world()
    chain.fail_rpc("eth_call", to=REFERENCE_APP, code=-32603, message="internal error")
    res = run_preflight(rpc, addr)
    assert (
        "simulation of the call" in res["verdict"].reasons[0]
        and "internal error" in res["verdict"].reasons[0]
    )
    assert "simulation of the call" in res["headline"] and "internal error" in res["headline"]


def test_a_failed_target_simulation_is_not_a_plain_revert_message_match():
    """Before the fix only the word 'revert' counted; other failures passed."""
    chain, rpc, _, addr = make_world()
    chain.fail_rpc("eth_call", to=REFERENCE_APP, code=-32000, message="something odd happened")
    assert run_preflight(rpc, addr)["verdict"].outcome == Outcome.UNKNOWN


REQUIRED_READS = [
    ("chain", dict(method="eth_chainId", code=-32603, message="internal error")),
    ("activated", dict(method="eth_getProof", code=-32603, message="internal error")),
    ("activated", dict(method="eth_getProof", empty=True)),
    ("nonce", dict(method="eth_getTransactionCount", code=-32603, message="internal error")),
    (
        "vault",
        dict(method="eth_call", selector="0x" + "00" * 4),
    ),  # replaced below with the vaultStatus selector
]


def _rule(chain, name, spec):
    spec = dict(spec)
    if name == "vault":
        from gasreef.challenge import VAULT_STATUS

        spec = dict(method="eth_call", selector=VAULT_STATUS, code=-32603, message="internal error")
    chain.fail_rpc(spec.pop("method"), **spec)


@pytest.mark.parametrize("name,spec", REQUIRED_READS)
def test_a_failed_required_read_is_unknown_and_named(name, spec):
    chain, rpc, keys, addr = make_world()
    _rule(chain, name, spec)
    res = run_preflight(rpc, addr)
    assert res["verdict"].outcome == Outcome.UNKNOWN
    assert status_of(res, name) == "UNKNOWN"
    assert res["headline"].startswith("Unknown:") and "could not" in res["headline"]
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=GAS, max_fee=GWEI)
    assert r.state == "refused" and not chain.sent()


def test_missing_sponsor_decision_is_unknown():
    from gasreef.challenge import CHECK_PAYMENT

    chain, rpc, _, addr = make_world()
    chain.fail_rpc("eth_call", selector=CHECK_PAYMENT, code=-32603, message="internal error")
    res = run_preflight(rpc, addr)
    assert (
        res["verdict"].outcome == Outcome.UNKNOWN
        and status_of(res, "sponsor-decision") == "UNKNOWN"
    )


def test_a_missing_account_proof_value_is_unknown():
    chain, rpc, _, addr = make_world()
    orig = chain.handle
    chain.handle = lambda m, p: {"balance": "0x1"} if m == "eth_getProof" else orig(m, p)
    res = run_preflight(rpc, addr)
    assert res["verdict"].outcome == Outcome.UNKNOWN and status_of(res, "activated") == "UNKNOWN"


def test_an_unreadable_gas_estimate_warns_but_the_simulations_decide():
    chain, rpc, _, addr = make_world()
    chain.fail_rpc("eth_estimateGas", code=-32603, message="internal error")
    res = run_preflight(rpc, addr, gas=150_000)
    assert res["verdict"].outcome == Outcome.SPONSORED_OK
    assert status_of(res, "gas-size") == "WARN"


def test_unknown_after_a_definite_failure_keeps_the_failure():
    chain, rpc, _, addr = make_world()
    chain.fail_rpc("eth_call", to=REFERENCE_APP, code=-32603, message="internal error")
    ctx = build_context(addr["C"], 1, GAS, GWEI, [RUN1])  # C has no budget: the sponsor declines
    res = preflight(rpc, ctx, CHALLENGE_SPONSOR)
    assert res["verdict"].outcome == Outcome.REJECTED_BY_SPONSOR


def test_no_unknown_state_reaches_a_broadcast_for_any_read_failure():
    """Fail each method in turn. Nothing may be sent unless the verdict is a success."""
    methods = ["eth_chainId", "eth_getProof", "eth_getTransactionCount", "eth_call"]
    for method in methods:
        chain, rpc, keys, _ = make_world()
        chain.fail_rpc(method, code=-32603, message="internal error")
        r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=GAS, max_fee=GWEI)
        assert not chain.sent(), method
        assert r.state in ("refused",), method
