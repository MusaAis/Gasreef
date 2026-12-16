"""guarded_send: preflight first, one broadcast at most, no force."""

import ast
import inspect
import json
import pathlib

import pytest

from gasreef import Call, guarded_send
from gasreef import guard
from gasreef.decide import Outcome
from gasreef.gas import recommend_gas
from gasreef.networks import CHALLENGE_SPONSOR, REFERENCE_APP
from gasreef.probe import run_data
from gasreef.rpc import RpcError

from fakes_guard import GWEI, make_world

RUN1 = Call(REFERENCE_APP, 0, run_data(1))
RUN0 = Call(REFERENCE_APP, 0, run_data(0))
NEED = recommend_gas(36575)
ROOT = pathlib.Path(__file__).parent.parent


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr("gasreef.runner.time.sleep", lambda s: None)


def test_success_sends_once_and_explains():
    chain, rpc, keys, addr = make_world()
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=NEED, max_fee=GWEI)
    assert (r.sent, r.state, r.predicted, r.observed, r.matched) == (
        True,
        "confirmed",
        Outcome.SPONSORED_OK,
        Outcome.SPONSORED_OK,
        True,
    )
    assert r.hash in chain.txs and len(chain.sent()) == 1
    assert r.quota_charge == NEED * GWEI and r.reasons
    assert chain.budget[addr["A"].lower()] == 2 * 10**16 - NEED * GWEI


def test_missing_gas_and_fee_are_sized():
    chain, rpc, keys, addr = make_world()
    chain.base_fee = 7 * GWEI // 10
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1)
    tx = chain.txs[r.hash]
    assert (
        r.state == "confirmed"
        and int(tx["gas"], 16) == NEED
        and int(tx["maxFeePerGas"], 16) == 14 * GWEI // 10
    )


def test_only_the_missing_value_is_sized():
    chain, rpc, keys, _ = make_world()
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=150_000)
    tx = chain.txs[r.hash]
    assert int(tx["gas"], 16) == 150_000 and int(tx["maxFeePerGas"], 16) == GWEI  # 2 x 0.5 gwei


def test_preflight_refusal_signs_and_sends_nothing():
    chain, rpc, keys, addr = make_world()
    r = guarded_send(
        rpc, keys["C"], CHALLENGE_SPONSOR, RUN1, gas=NEED, max_fee=GWEI
    )  # C has no budget
    assert (r.sent, r.state, r.hash, r.observed, r.matched, r.quota_charge) == (
        False,
        "refused",
        None,
        None,
        None,
        0,
    )
    assert r.predicted == Outcome.REJECTED_BY_SPONSOR and any(
        "InsufficientBudget" in x for x in r.reasons
    )
    assert not chain.sent() and not chain.txs


def test_a_reverting_call_is_refused_because_it_would_burn_quota():
    chain, rpc, keys, addr = make_world()
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN0, gas=NEED, max_fee=GWEI)
    assert (
        r.state == "refused" and r.predicted == Outcome.APP_REVERT_QUOTA_BURNED and not chain.sent()
    )
    assert chain.budget[addr["A"].lower()] == 2 * 10**16


def test_unknown_state_is_refused_not_sent():
    chain, rpc, keys, _ = make_world()
    chain.fail["eth_call"] = "node unavailable"
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=NEED, max_fee=GWEI)
    assert r.state == "refused" and r.predicted != Outcome.SPONSORED_OK and not chain.sent()


def test_there_is_no_way_to_force_a_send():
    params = inspect.signature(guarded_send).parameters
    assert not any("force" in p or "yes" in p or "skip" in p for p in params)
    assert list(params) == [
        "rpc",
        "private_key",
        "sponsor",
        "call",
        "gas",
        "max_fee",
        "wait_seconds",
        "payer_data",
        "nonce",
    ]  # added last


def test_node_refusal_is_reported_and_never_retried():
    chain, rpc, keys, _ = make_world()
    chain.refuse_send = "errcode: 80004, errmsg: INVALID_ACCOUNT_ADDRESS"
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=NEED, max_fee=GWEI)
    assert (r.sent, r.state, r.observed, r.matched, r.quota_charge) == (
        False,
        "node_refused",
        Outcome.REJECTED_PRE_INCLUSION,
        False,
        0,
    )
    assert r.hash and any("INVALID_ACCOUNT_ADDRESS" in x for x in r.reasons)
    assert len(chain.sent()) == 1 and not chain.txs


def test_timeout_returns_the_hash_unconfirmed_and_does_not_resend():
    chain, rpc, keys, _ = make_world()
    chain.hide_receipts = True
    r = guarded_send(
        rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=NEED, max_fee=GWEI, wait_seconds=0
    )
    assert (r.sent, r.state, r.observed, r.matched, r.quota_charge) == (
        True,
        "unconfirmed",
        None,
        None,
        None,
    )
    assert r.hash in chain.txs and len(chain.sent()) == 1
    assert any("do not resend" in x and r.hash in x for x in r.reasons)


def test_a_receipt_that_arrives_late_is_waited_for():
    chain, rpc, keys, _ = make_world()
    chain.receipt_misses = 3  # the first three polls find nothing
    r = guarded_send(
        rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=NEED, max_fee=GWEI, wait_seconds=30
    )
    assert r.state == "confirmed" and r.observed == Outcome.SPONSORED_OK and len(chain.sent()) == 1


def test_a_lost_reply_is_not_a_refusal_and_the_tx_is_confirmed_once():
    chain, rpc, keys, _ = make_world()
    chain.drop_first_send_reply = True  # the node takes the tx, the answer never arrives
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=NEED, max_fee=GWEI)
    assert r.state == "confirmed" and r.sent and len(chain.txs) == 1


def test_an_explain_failure_after_inclusion_is_unconfirmed(monkeypatch):
    chain, rpc, keys, _ = make_world()
    monkeypatch.setattr(
        guard, "explain", lambda *a, **k: (_ for _ in ()).throw(RpcError(-1, "network error"))
    )
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=NEED, max_fee=GWEI)
    assert r.state == "unconfirmed" and r.sent and r.hash in chain.txs and r.quota_charge is None


def test_an_explain_without_a_receipt_is_unconfirmed(monkeypatch):
    chain, rpc, keys, _ = make_world()
    monkeypatch.setattr(
        guard, "explain", lambda *a, **k: {"hash": "0x", "verdict": guard.classify({})}
    )
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=NEED, max_fee=GWEI)
    assert r.state == "unconfirmed" and r.observed is None


def test_an_unknown_observation_has_no_quota_figure(monkeypatch):
    chain, rpc, keys, _ = make_world()
    unknown = guard.classify({"receipt": {"type": "0x53", "status": "0x0"}, "approval_events": []})
    monkeypatch.setattr(guard, "explain", lambda *a, **k: {"verdict": unknown, "status": "0x0"})
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=NEED, max_fee=GWEI)
    assert (
        r.state == "confirmed"
        and r.observed == Outcome.UNKNOWN
        and r.matched is False
        and r.quota_charge is None
    )


def test_a_bad_key_is_rejected_without_echoing_it(capsys):
    chain, rpc, keys, _ = make_world()
    bad = "0x" + "zz" * 32
    with pytest.raises(ValueError) as e:
        guarded_send(rpc, bad, CHALLENGE_SPONSOR, RUN1)
    assert "zz" not in str(e.value) and not chain.sent()


def test_the_key_is_never_printed_or_returned(capsys):
    chain, rpc, keys, _ = make_world()
    r = guarded_send(rpc, keys["A"], CHALLENGE_SPONSOR, RUN1, gas=NEED, max_fee=GWEI)
    out = capsys.readouterr()
    secret = keys["A"][2:]
    assert (
        secret not in out.out + out.err
        and secret not in json.dumps(r.to_dict())
        and secret not in repr(r)
    )


def test_result_to_dict_is_json():
    chain, rpc, keys, _ = make_world()
    d = guarded_send(rpc, keys["C"], CHALLENGE_SPONSOR, RUN1, gas=NEED, max_fee=GWEI).to_dict()
    assert json.loads(json.dumps(d))["predicted"] == "REJECTED_BY_SPONSOR" and d["observed"] is None


def test_the_package_root_exports_the_new_names():
    import gasreef

    for name in ("guarded_send", "GuardedResult", "size", "Sizing"):
        assert name in gasreef.__all__ and hasattr(gasreef, name)


def test_the_example_is_short_and_parses():
    src = (ROOT / "examples" / "guarded_send.py").read_text()
    ast.parse(src)
    assert len(src.splitlines()) < 30
    assert "print(key" not in src and "print(os.environ" not in src
