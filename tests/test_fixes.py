"""Regression tests: attribution, gas floor, resend, monitor, scan and sponsors."""

import argparse
import json
import subprocess

import pytest

from gasreef import cli
from gasreef.decide import Facts, Outcome, classify, predict
from gasreef.events import QUOTA_RESERVED_TOPIC, approval_events
from gasreef.networks import CHALLENGE_SPONSOR, SPONSORS, WARMUP_SPONSOR
from gasreef.rpc import Rpc
from gasreef.runner import submit
from gasreef.scan import scan
from gasreef.watch import alerts

SENDER = "0x" + "11" * 20
DECLINED = {
    "type": "0x53",
    "status": "0x0",
    "payer": CHALLENGE_SPONSOR,
    "from": SENDER,
    "gasUsed": "0x71c0",
    "effectiveGasPrice": "0x3b9aca00",
    "logs": [],
}
FEE = 29120 * 10**9


@pytest.mark.parametrize("sponsor", [None, WARMUP_SPONSOR, CHALLENGE_SPONSOR])
def test_decline_is_never_called_sponsor_paid(sponsor):
    obs = {"receipt": DECLINED, "sender_delta_wei": -FEE}
    assert classify(obs, sponsor).outcome == Outcome.REJECTED_INCLUDED


@pytest.mark.parametrize("delta", [None, 0, -FEE - 1])
def test_unclear_payment_is_unknown(delta):
    assert classify({"receipt": DECLINED, "sender_delta_wei": delta}).outcome == Outcome.UNKNOWN


def test_approval_log_from_another_contract_is_ignored():
    log = {
        "address": "0x" + "22" * 20,
        "data": "0x" + "00" * 64,
        "topics": [QUOTA_RESERVED_TOPIC, "0x" + "00" * 32, "0x" + "00" * 32],
    }
    assert approval_events(dict(DECLINED, logs=[log])) == []
    assert len(approval_events(dict(DECLINED, logs=[dict(log, address=CHALLENGE_SPONSOR)]))) == 1


def test_gas_limit_below_measured_use_is_not_a_success():
    f = Facts(
        True,
        1,
        30_000 * 10**9,
        app_call_reverts=False,
        decision="Approved",
        gas_limit=30_000,
        estimated_gas=29_022,
        measured_gas=34_266,
    )
    assert predict(f).outcome == Outcome.APP_REVERT_QUOTA_BURNED


class Signed:
    raw, hash = b"\x53", "0x" + "ab" * 32


def _rpc(send_replies, found=None):
    replies = list(send_replies)

    def transport(url, body, timeout):
        if json.loads(body)["method"] == "eth_getTransactionByHash":
            return 200, json.dumps({"result": found})
        r = replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return 200, json.dumps({"error": {"code": -32000, "message": r}})

    return Rpc("http://x", transport=transport, sleep=lambda s: None)


def test_lost_reply_then_error_is_not_a_refusal():
    assert submit(_rpc([TimeoutError(), "nonce too low"]), Signed) is None
    assert submit(_rpc(["already known"]), Signed) is None
    assert submit(_rpc(["nonce too low"], found={"hash": Signed.hash}), Signed) is None


def test_clear_refusal_is_still_reported():
    assert (
        submit(_rpc(["errcode: 80004, errmsg: INVALID_ACCOUNT_ADDRESS"]), Signed)["errcode"]
        == 80004
    )


def test_monitor_alerts_on_unreadable_and_empty():
    rep = {
        "vault": {},
        "accounts": [{"label": "A", "budget_wei": 0, "calls_left": 0}],
        "log_windows_failed": 2,
    }
    text = " ".join(alerts(rep, 10, 10**19))
    for needle in (
        "paused state",
        "vault could not be read",
        "log windows failed",
        "A: no budget left",
    ):
        assert needle in text
    assert "no budget" not in " ".join(alerts(rep, 10, 10**19, allow_empty=("A",)))


@pytest.mark.parametrize("label", ["A", "B", "C", "DEV"])
def test_scan_finds_gasreef_keys_without_env(tmp_path, label):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / "notes.txt").write_text(f"GASREEF_KEY_{label}=0x" + "a1" * 32 + "\n")
    assert scan(str(tmp_path), [])[1]


def test_sponsor_argument():
    custom = "0x" + "Ab" * 20
    assert cli.sponsor_arg("warmup") == SPONSORS["warmup"] and cli.sponsor_arg(custom) == custom
    with pytest.raises(argparse.ArgumentTypeError):
        cli.sponsor_arg("0x1234")


def test_watch_accepts_a_custom_address(world, capsys):
    chain, _, _ = world
    chain.vault = 1000 * 10**18  # above the estimated water level, so the vault is not a WARN
    chain.vhist = {1000: chain.vault}
    custom = "0x" + "33" * 20
    assert cli.main(["watch", "--sponsor", custom, "--window", "40", "--allow-empty", "C"]) == 0
    assert custom in capsys.readouterr().out


def test_send_without_a_receipt_does_not_crash(world, capsys, monkeypatch):
    monkeypatch.setattr(cli, "wait_for_receipt", lambda *a, **k: None)
    args = [
        "send",
        "--key",
        "A",
        "--sponsor",
        "challenge",
        "--app-run",
        "1",
        "--gas",
        "150000",
        "--yes",
    ]
    assert cli.main(args) == 3
    assert "Do not resend" in capsys.readouterr().out


def test_package_root_exports_a_stable_api():
    import gasreef

    assert all(hasattr(gasreef, n) for n in gasreef.__all__)
    assert {"predict", "classify", "Outcome", "preflight", "explain", "Rpc"} <= set(gasreef.__all__)


def test_revert_check_is_named_for_what_it_checks():
    from gasreef.verify import evaluate

    pre, post = {"budgets": {"A": 150, "B": 0}}, {"budgets": {"A": 0, "B": 0}}
    checks = evaluate(
        "revert_burn", "A", 150, 1, pre, post, "APP_REVERT_QUOTA_BURNED", [{"charged": 150}], 0, 5
    )
    assert "gas_was_consumed" in checks and "payer_paid_gas" not in checks and all(checks.values())
