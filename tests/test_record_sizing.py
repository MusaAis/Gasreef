import json
from types import SimpleNamespace

import pytest

from gasreef.decide import Outcome
from scripts import record_sizing as sizing


SENDER = "0x" + "11" * 20
KEY = ""


def sample_plan(gas=90_000):
    return [
        {
            "pair": 1,
            "mode": "fixed",
            "gas_limit": sizing.FIXED_GAS,
            "max_fee_per_gas": sizing.MAX_FEE,
            "requested_reservation_wei": sizing.FIXED_GAS * sizing.MAX_FEE,
            "call": sizing._call(),
        },
        {
            "pair": 1,
            "mode": "sized",
            "gas_limit": gas,
            "max_fee_per_gas": sizing.MAX_FEE,
            "requested_reservation_wei": gas * sizing.MAX_FEE,
            "call": sizing._call(),
        },
    ]


def good_record():
    rows = []
    for mode, gas in (("fixed", sizing.FIXED_GAS), ("sized", 90_000)):
        rows.append(
            {
                "pair": 1,
                "mode": mode,
                "tx_hash": "0x" + ("22" if mode == "fixed" else "33") * 32,
                "block": 100,
                "gas_limit": gas,
                "max_fee_per_gas": sizing.MAX_FEE,
                "requested_reservation_wei": gas * sizing.MAX_FEE,
                "reservation_wei": gas * sizing.MAX_FEE,
                "receipt_status": "0x1",
                "gas_used": 34_266,
                "effective_gas_price": 10**8,
                "receipt_fee_wei": 34_266 * 10**8,
                "budget_before": {"block": 99, "remaining_wei": 10**20},
                "budget_at_receipt": {"block": 100, "remaining_wei": 10**20 - gas * sizing.MAX_FEE},
                "predicted_outcome": "SPONSORED_OK",
                "observed_outcome": "SPONSORED_OK",
            }
        )
    return {
        "version": sizing.FORMAT_VERSION,
        "chain_id": sizing.CHAIN_ID,
        "sponsor": sizing.CHALLENGE_SPONSOR,
        "sample_size": 1,
        "sender": SENDER,
        "complete": True,
        "stop_reason": None,
        "spend_ceiling_wei": sizing._reservation_ceiling(1),
        "planned_reservation_wei": sum(r["reservation_wei"] for r in rows),
        "initial_budget": {"block": 99, "remaining_wei": 10**20},
        "transactions": rows,
    }


def test_plan_alternates_and_contains_both_requests_without_signing(monkeypatch, capsys):
    monkeypatch.setattr(sizing, "_auto_gas", lambda rpc, sender: 90_000)
    plan = sizing.build_plan(object(), SENDER, 3)

    assert [(row["pair"], row["mode"]) for row in plan] == [
        (1, "fixed"),
        (1, "sized"),
        (2, "sized"),
        (2, "fixed"),
        (3, "fixed"),
        (3, "sized"),
    ]
    assert all(row["call"].data == sizing._call().data for row in plan)
    sizing.print_plan(plan, 5)
    output = capsys.readouterr().out
    assert "10 x 150000 x 1000000000 = 1500000000000000 wei" in output
    assert "reserved quota, not receipt fees" in output


def test_plan_only_does_not_load_env_or_send(monkeypatch, capsys):
    monkeypatch.setattr(sizing, "_auto_gas", lambda rpc, sender: 90_000)
    monkeypatch.setattr(sizing.cli, "make_rpc", lambda args, env: FakeRpc())
    monkeypatch.setattr(
        sizing.cli, "load_env", lambda: pytest.fail("plan-only mode must not read .env")
    )
    sent = []
    monkeypatch.setattr(sizing, "send_sponsored", lambda *args, **kwargs: sent.append(True))

    code = sizing.main(["--from", SENDER, "--pairs", "1"])

    assert code == 0
    assert not sent
    output = capsys.readouterr().out
    assert "plan only; no key loaded and no transaction sent" in output


def test_check_recomputes_mode_totals_difference_and_ratio(tmp_path):
    path = tmp_path / "run.json"
    path.write_text(json.dumps(good_record()))

    code, lines = sizing.check_record(path)

    assert code == 0
    assert any(line.startswith("fixed reserved quota: 150000000000000 wei") for line in lines)
    assert any(line.startswith("sized reserved quota: 90000000000000 wei") for line in lines)
    assert any(line.startswith("fixed receipt fees: 3426600000000 wei") for line in lines)
    assert any(line.startswith("difference (fixed - sized): 60000000000000 wei") for line in lines)
    assert "ratio (fixed / sized): 1.666667" in lines


def test_check_rejects_changed_logged_reservation(tmp_path):
    record = good_record()
    record["transactions"][0]["reservation_wei"] += 1
    path = tmp_path / "run.json"
    path.write_text(json.dumps(record))

    code, lines = sizing.check_record(path)

    assert code != 0
    assert any("FAIL logged reservation" in line for line in lines)
    assert "difference (fixed - sized): UNKNOWN" in lines


def test_check_reports_missing_field_as_unknown(tmp_path):
    record = good_record()
    del record["transactions"][0]["gas_limit"]
    path = tmp_path / "run.json"
    path.write_text(json.dumps(record))

    code, lines = sizing.check_record(path)

    assert code != 0
    assert any("UNKNOWN (gas_limit)" in line for line in lines)


def test_check_rejects_incomplete_run(tmp_path):
    record = good_record()
    record["complete"] = False
    record["stop_reason"] = "missing receipt"
    path = tmp_path / "run.json"
    path.write_text(json.dumps(record))

    code, lines = sizing.check_record(path)

    assert code != 0
    assert any("INCOMPLETE (missing receipt)" in line for line in lines)


class FakeRpc:
    def call(self, method, params=None):
        if method == "eth_blockNumber":
            return "0x64"
        if method == "eth_getTransactionCount":
            return "0x1"
        raise AssertionError(f"unexpected RPC method {method}")


def install_successful_preflight(monkeypatch, outcome=Outcome.SPONSORED_OK, **facts):
    defaults = {
        "unknown_reads": {},
        "target_sim": "SUCCEEDED",
        "sponsored_sim": "SUCCEEDED",
        "estimate_status": "SUCCEEDED",
    }
    defaults.update(facts)
    monkeypatch.setattr(
        sizing,
        "preflight",
        lambda *args, **kwargs: {
            "facts": SimpleNamespace(**defaults),
            "verdict": SimpleNamespace(outcome=outcome),
        },
    )


def run_one(monkeypatch, tmp_path, *, outcome=Outcome.SPONSORED_OK, receipt=None, **facts):
    monkeypatch.setattr(sizing, "remaining_budget", lambda *args: 10**20)
    monkeypatch.setattr(
        sizing,
        "approval_events",
        lambda receipt, sponsor: [{"charged": receipt["charged"]}],
    )
    monkeypatch.setattr(
        sizing,
        "explain",
        lambda *args, **kwargs: {
            "verdict": SimpleNamespace(
                outcome=(
                    Outcome.APP_REVERT_QUOTA_BURNED
                    if receipt and receipt.get("status") == "0x0"
                    else Outcome.SPONSORED_OK
                )
            ),
            "effective_gas_price": 10**8,
        },
    )
    install_successful_preflight(monkeypatch, outcome=outcome, **facts)
    sent = []

    def send(*args, **kwargs):
        sent.append(True)
        recorded_receipt = (
            {**receipt, "charged": args[4] * args[5], "transactionHash": "0x" + "44" * 32}
            if receipt is not None
            else None
        )
        return {"hash": "0x" + "44" * 32, "receipt": recorded_receipt}

    monkeypatch.setattr(sizing, "send_sponsored", send)
    plan = sample_plan()
    path = tmp_path / "run.json"
    code = sizing.run_broadcast(FakeRpc(), SENDER, KEY, 1, plan, path)
    return code, sent, json.loads(path.read_text())


def test_run_stops_when_budget_read_is_unavailable(monkeypatch, tmp_path):
    monkeypatch.setattr(sizing, "remaining_budget", lambda *args: None)
    sent = []
    monkeypatch.setattr(sizing, "send_sponsored", lambda *args, **kwargs: sent.append(True))
    path = tmp_path / "run.json"

    code = sizing.run_broadcast(FakeRpc(), SENDER, KEY, 1, sample_plan(), path)
    record = json.loads(path.read_text())

    assert code != 0
    assert not sent
    assert not record["complete"]
    assert "unreadable" in record["stop_reason"]


def test_run_refuses_budget_below_ceiling(monkeypatch, tmp_path):
    monkeypatch.setattr(sizing, "remaining_budget", lambda *args: 1)
    sent = []
    monkeypatch.setattr(sizing, "send_sponsored", lambda *args, **kwargs: sent.append(True))
    path = tmp_path / "run.json"

    code = sizing.run_broadcast(FakeRpc(), SENDER, KEY, 1, sample_plan(), path)
    record = json.loads(path.read_text())

    assert code != 0
    assert not sent
    assert record["stop_reason"] == "remaining sponsor budget is below the spend ceiling"


def test_run_stops_on_failed_simulation_before_broadcast(monkeypatch, tmp_path):
    code, sent, record = run_one(
        monkeypatch, tmp_path, target_sim="EXEC_FAILED"
    )

    assert code != 0
    assert not sent
    assert "simulation" in record["stop_reason"]
    assert not record["complete"]


def test_run_stops_on_sponsor_decline_before_broadcast(monkeypatch, tmp_path):
    code, sent, record = run_one(
        monkeypatch, tmp_path, outcome=Outcome.REJECTED_BY_SPONSOR
    )

    assert code != 0
    assert not sent
    assert "REJECTED_BY_SPONSOR" in record["stop_reason"]
    assert record["transactions"][0]["predicted_outcome"] == "REJECTED_BY_SPONSOR"


def test_run_stops_when_receipt_is_missing(monkeypatch, tmp_path):
    code, sent, record = run_one(monkeypatch, tmp_path, receipt=None)

    assert code != 0
    assert sent
    assert "receipt" in record["stop_reason"]
    assert record["transactions"][0]["observed_outcome"] == "UNKNOWN"
    assert not record["complete"]


def test_run_stops_on_unexpected_included_status(monkeypatch, tmp_path):
    receipt = {"blockNumber": "0x65", "status": "0x0", "gasUsed": "0x5208"}
    code, sent, record = run_one(
        monkeypatch,
        tmp_path,
        receipt=receipt,
    )
    row = record["transactions"][0]

    assert code != 0
    assert sent
    assert row["receipt_status"] == "0x0"
    assert not record["complete"]


def test_run_completes_both_receipted_modes(monkeypatch, tmp_path):
    receipt = {"blockNumber": "0x65", "status": "0x1", "gasUsed": "0x5208"}
    code, sent, record = run_one(monkeypatch, tmp_path, receipt=receipt)

    assert code == 0
    assert len(sent) == 2
    assert record["complete"]
    assert [row["mode"] for row in record["transactions"]] == ["fixed", "sized"]


@pytest.mark.parametrize(
    "facts",
    [
        {"unknown_reads": {"chain": "unavailable"}},
        {"sponsored_sim": "UNKNOWN"},
    ],
)
def test_run_stops_on_preflight_read_or_simulation_unknown(monkeypatch, tmp_path, facts):
    code, sent, record = run_one(monkeypatch, tmp_path, **facts)

    assert code != 0
    assert not sent
    assert not record["complete"]


def _check(tmp_path, record):
    path = tmp_path / "run.json"
    path.write_text(json.dumps(record))
    return sizing.check_record(path)


def test_check_rejects_fixed_row_with_wrong_gas_limit(tmp_path):
    record = good_record()
    row = record["transactions"][0]
    row["gas_limit"] = 90_000
    row["reservation_wei"] = 90_000 * sizing.MAX_FEE

    code, lines = _check(tmp_path, record)

    assert code != 0
    assert any("fixed gas limit 90000" in line for line in lines)
    assert "difference (fixed - sized): UNKNOWN" in lines


def test_check_rejects_sized_row_not_below_fixed(tmp_path):
    record = good_record()
    row = record["transactions"][1]
    row["gas_limit"] = sizing.FIXED_GAS
    row["reservation_wei"] = sizing.FIXED_GAS * sizing.MAX_FEE

    code, lines = _check(tmp_path, record)

    assert code != 0
    assert any("is not below" in line for line in lines)


def test_check_rejects_swapped_mode_labels(tmp_path):
    record = good_record()
    record["transactions"][0]["mode"] = "sized"
    record["transactions"][1]["mode"] = "fixed"

    code, lines = _check(tmp_path, record)

    assert code != 0
    assert any("order must alternate" in line for line in lines)


def test_check_rejects_non_alternating_second_pair(tmp_path):
    first = good_record()["transactions"]
    second = [dict(row, pair=2, block=200) for row in first]  # fixed, sized again
    for row in second:
        row["budget_before"] = {"block": 199, "remaining_wei": 10**20}
        row["budget_at_receipt"] = {"block": 200, "remaining_wei": 10**20}
    record = good_record()
    record["sample_size"] = 2
    record["transactions"] = first + second

    code, lines = _check(tmp_path, record)

    assert code != 0
    assert any("expected pair 2 sized" in line for line in lines)


def test_check_accepts_alternating_two_pairs(tmp_path):
    first = good_record()["transactions"]
    second = [dict(row, pair=2, block=200) for row in reversed(first)]
    for row in second:
        row["budget_before"] = {"block": 199, "remaining_wei": 10**20}
        row["budget_at_receipt"] = {"block": 200, "remaining_wei": 10**20}
    record = good_record()
    record["sample_size"] = 2
    record["transactions"] = first + second

    code, _ = _check(tmp_path, record)

    assert code == 0


def test_check_rejects_budget_before_not_one_block_earlier(tmp_path):
    record = good_record()
    record["transactions"][0]["budget_before"]["block"] = 90

    code, lines = _check(tmp_path, record)

    assert code != 0
    assert any("receipt block - 1" in line for line in lines)


def test_run_reads_budget_before_at_receipt_block_minus_one(monkeypatch, tmp_path):
    receipt = {"blockNumber": "0x65", "status": "0x1", "gasUsed": "0x5208"}
    code, _, record = run_one(monkeypatch, tmp_path, receipt=receipt)

    assert code == 0
    for row in record["transactions"]:
        assert row["budget_before"]["block"] == row["block"] - 1
        assert row["budget_at_receipt"]["block"] == row["block"]
