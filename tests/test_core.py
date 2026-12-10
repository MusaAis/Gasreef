import json
import pathlib

import pytest

from gasreef.abi import Call, PaymentContext, WILLPAY_SELECTOR, WILLPAY_SIGNATURE, encode_will_pay, keccak256
from gasreef.decide import Facts, Outcome, classify, matches, predict
from gasreef.events import SPONSORED_TOPIC, sponsored_events
from gasreef.networks import CHAIN_ID, WARMUP_SPONSOR
from gasreef.rpc import Rpc, RpcError
from gasreef.tx import SponsoredTx, rpc_hash, rpc_sender, sign

FIX = pathlib.Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIX / name).read_text())


SPONSORED = ["sponsored_0x00c363ba.json", "sponsored_0x80afe958.json", "sponsored_0xd0277526.json"]
DIRECT = ["directcall_0x1368177f.json", "directcall_0x2da43e4d.json"]


def test_willpay_selector_matches_signature():
    assert "0x" + keccak256(WILLPAY_SIGNATURE.encode()).hex()[:8] == WILLPAY_SELECTOR


@pytest.mark.parametrize("name", DIRECT)
def test_encoder_reproduces_on_chain_calldata(name):
    tx = load(name)["tx"]
    ctx = PaymentContext(CHAIN_ID, tx["from"], int(tx["nonce"], 16), 0x30D40, 10**9, 0, [Call(tx["from"], 0, b"")])
    assert encode_will_pay(ctx) == tx["input"]


@pytest.mark.parametrize("name", SPONSORED)
def test_type_0x53_hash_and_sender_match_chain(name):
    tx = load(name)["tx"]
    assert rpc_hash(tx) == tx["hash"]
    assert rpc_sender(tx).lower() == tx["from"].lower()


def test_sign_roundtrip_recovers_sender():
    from eth_keys import keys
    import os

    pk = keys.PrivateKey(os.urandom(32))
    t = SponsoredTx(CHAIN_ID, 3, 0, 10**9, 100000, pk.public_key.to_checksum_address(), 0, b"", WARMUP_SPONSOR)
    signed = sign(t, pk.to_hex())
    assert signed.raw[0] == 0x53 and signed.sender == pk.public_key.to_checksum_address()


@pytest.mark.parametrize("name", SPONSORED)
def test_sponsored_event_decodes_and_charge_rule(name):
    d = load(name)
    ev = sponsored_events(d["receipt"])
    assert len(ev) == 1
    assert ev[0]["charged"] == int(d["tx"]["gas"], 16) * int(d["tx"]["maxFeePerGas"], 16)
    assert SPONSORED_TOPIC.startswith("0x7aeb3a6f")


def test_rejection_before_inclusion_is_recognised():
    e = RpcError(-32600, "errcode: 80004, errmsg: INVALID_ACCOUNT_ADDRESS")
    assert (e.errcode, e.errname) == (80004, "INVALID_ACCOUNT_ADDRESS")
    v = classify({"send_error": {"errcode": e.errcode, "errname": e.errname, "message": e.message}})
    assert v.outcome == Outcome.REJECTED_PRE_INCLUSION


def test_predict_rules():
    assert predict(Facts(False, 1, 10**14)).outcome == Outcome.REJECTED_PRE_INCLUSION
    assert predict(Facts(True, 0, 10**14)).outcome == Outcome.REJECTED_BY_SPONSOR
    assert predict(Facts(True, 1, 10**14, allowance_remaining=10**13)).outcome == Outcome.REJECTED_BY_SPONSOR
    assert predict(Facts(True, 1, 10**14, app_call_reverts=True)).outcome == Outcome.APP_REVERT_QUOTA_BURNED
    assert predict(Facts(True, 1, 10**14, app_call_reverts=False)).outcome == Outcome.SPONSORED_OK
    assert predict(Facts(True, None, 10**14)).outcome == Outcome.UNKNOWN


def test_classify_receipts():
    sp = WARMUP_SPONSOR
    ok = {"type": "0x53", "status": "0x1", "payer": sp.lower(), "from": "0x" + "11" * 20}
    assert classify({"receipt": ok}, sp).outcome == Outcome.SPONSORED_OK
    rev = dict(ok, status="0x0")
    assert classify({"receipt": rev}, sp).outcome == Outcome.APP_REVERT_QUOTA_BURNED
    self_paid = dict(ok, payer="0x" + "11" * 20)
    assert classify({"receipt": self_paid}, sp).outcome == Outcome.REJECTED_INCLUDED
    assert classify({"receipt": {"type": "0x2", "status": "0x1"}}, sp).outcome == Outcome.NOT_SPONSORED


# Agreement: the pre-send facts predict the same outcome class that the chain later showed.
@pytest.mark.parametrize("name", SPONSORED)
def test_prediction_agrees_with_real_sponsored_txs(name):
    d = load(name)
    tx = d["tx"]
    charge = int(tx["gas"], 16) * int(tx["maxFeePerGas"], 16)
    predicted = predict(Facts(True, 1, charge, allowance_remaining=10**16, app_call_reverts=False))
    observed = classify({"receipt": d["receipt"], "quota_charged": charge}, tx["payer"])
    assert matches(predicted.outcome, observed.outcome)


def test_prediction_agrees_with_pre_inclusion_rejection():
    predicted = predict(Facts(False, 1, 10**14, allowance_remaining=10**16))
    observed = classify({"send_error": {"errcode": 80004, "errname": "INVALID_ACCOUNT_ADDRESS", "message": ""}})
    assert matches(predicted.outcome, observed.outcome)


def test_rpc_retries_on_rate_limit():
    calls = {"n": 0}

    def transport(url, body, timeout):
        calls["n"] += 1
        if calls["n"] < 3:
            return 200, json.dumps({"error": {"code": -32011, "message": "cu limit exceeded; Request too fast per second"}})
        return 200, json.dumps({"result": "0xa8231"})

    rpc = Rpc("http://x", transport=transport, sleep=lambda s: None)
    assert rpc.call("eth_chainId") == "0xa8231" and calls["n"] == 3


def test_rpc_raises_real_errors():
    def transport(url, body, timeout):
        return 200, json.dumps({"error": {"code": -32600, "message": "errcode: 80004, errmsg: INVALID_ACCOUNT_ADDRESS"}})

    with pytest.raises(RpcError) as e:
        Rpc("http://x", transport=transport, sleep=lambda s: None).call("eth_sendRawTransaction", ["0x"])
    assert e.value.errcode == 80004
