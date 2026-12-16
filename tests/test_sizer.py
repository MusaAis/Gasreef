"""size: gas limit and fee cap, checked against the sponsor."""

import json

import pytest

from gasreef import cli, size
from gasreef.abi import Call
from gasreef.decide import Outcome
from gasreef.gas import recommend_gas
from gasreef.networks import APP_RUN_SELECTOR, CHALLENGE_SPONSOR, REFERENCE_APP
from gasreef.probe import run_data

from fakes_guard import GWEI, make_world

RUN1 = Call(REFERENCE_APP, 0, run_data(1))
RUN0 = Call(REFERENCE_APP, 0, run_data(0))
NEED = recommend_gas(36575)  # the fake node estimates 36575, above the highest measured 34266


def test_normal_case_sizes_below_the_current_flags():
    chain, rpc, _, addr = make_world()
    chain.base_fee = 7 * GWEI // 10  # 0.7 gwei
    s = size(rpc, addr["A"], CHALLENGE_SPONSOR, RUN1)
    assert s.ok and s.outcome == Outcome.SPONSORED_OK and s.decision == "Approved"
    assert s.gas_limit == NEED and s.max_fee_per_gas == 14 * GWEI // 10
    assert s.reservation_wei == NEED * 14 * GWEI // 10
    assert s.expected_gas == 36575 and s.expected_fee_wei == 36575 * 7 * GWEI // 10
    assert (
        s.current_reservation_wei == 100_000 * GWEI
        and s.reservation_wei < s.current_reservation_wei
    )
    assert any("can be refused if the base fee rises" in n for n in s.notes)
    assert not chain.sent()


def test_reservation_at_the_current_flags_follows_the_flags():
    chain, rpc, _, addr = make_world()
    s = size(rpc, addr["A"], CHALLENGE_SPONSOR, RUN1, gas=150_000, max_fee=3 * GWEI)
    assert (s.current_gas, s.current_max_fee, s.current_reservation_wei) == (
        150_000,
        3 * GWEI,
        450_000 * GWEI,
    )


def test_fee_cap_is_clamped_to_the_vault_gas_price_cap():
    chain, rpc, _, addr = make_world()
    chain.base_fee = 15 * GWEI  # 2x = 30 gwei, the fake vault caps at 20 gwei
    s = size(rpc, addr["A"], CHALLENGE_SPONSOR, RUN1)
    assert s.ok and s.max_fee_per_gas == 20 * GWEI and s.base_fee_wei == 15 * GWEI
    assert any("sponsor's gas-price cap" in n for n in s.notes)
    assert s.expected_fee_wei == 36575 * 15 * GWEI


def test_fee_cap_below_the_base_fee_is_not_recommended():
    chain, rpc, _, addr = make_world()
    chain.base_fee = 30 * GWEI  # the clamped cap of 20 gwei is below it
    s = size(rpc, addr["A"], CHALLENGE_SPONSOR, RUN1)
    assert (
        not s.ok and s.gas_limit is None and s.max_fee_per_gas is None and s.reservation_wei is None
    )
    assert "below the latest base fee" in s.reasons[0] and s.tried_max_fee == 20 * GWEI


def test_gas_limit_is_held_at_the_sponsor_cap_and_not_recommended_when_too_low():
    chain, rpc, _, addr = make_world()
    chain.estimate = 400_000  # the sponsor's cap is 300,000
    s = size(rpc, addr["A"], CHALLENGE_SPONSOR, RUN1)
    assert s.tried_gas_limit == 300_000 and any(
        "held at the sponsor's cap of 300000" in n for n in s.notes
    )
    assert not s.ok and s.outcome == Outcome.APP_REVERT_QUOTA_BURNED and s.gas_limit is None


def test_a_decline_is_never_recommended():
    chain, rpc, _, addr = make_world()
    s = size(rpc, addr["C"], CHALLENGE_SPONSOR, RUN1)  # C has no budget
    assert (
        not s.ok and s.outcome == Outcome.REJECTED_BY_SPONSOR and s.decision == "InsufficientBudget"
    )
    assert s.gas_limit is None and s.max_fee_per_gas is None and s.reservation_wei is None
    assert s.tried_gas_limit == NEED


def test_a_budget_below_the_sized_reservation_is_declined():
    chain, rpc, _, addr = make_world()
    chain.budget[addr["A"].lower()] = (
        NEED * GWEI // 2 - 1
    )  # below the sized reservation at 0.5 gwei x 2
    s = size(rpc, addr["A"], CHALLENGE_SPONSOR, RUN1)
    assert not s.ok and s.decision == "InsufficientBudget"


def test_wrong_target_is_declined_by_name():
    chain, rpc, _, addr = make_world()
    s = size(
        rpc,
        addr["A"],
        CHALLENGE_SPONSOR,
        Call(addr["B"], 0, bytes.fromhex(APP_RUN_SELECTOR[2:]) + b"\0" * 32),
    )
    assert not s.ok and s.decision == "WrongTarget"


def test_a_reverting_call_is_not_recommended():
    chain, rpc, _, addr = make_world()
    s = size(rpc, addr["A"], CHALLENGE_SPONSOR, RUN0)
    assert not s.ok and s.outcome == Outcome.APP_REVERT_QUOTA_BURNED and s.decision == "Approved"


def test_missing_base_fee_keeps_the_flag_fee_and_says_so():
    chain, rpc, _, addr = make_world()
    chain.base_fee = None
    s = size(rpc, addr["A"], CHALLENGE_SPONSOR, RUN1)
    assert (
        s.ok and s.max_fee_per_gas == GWEI and s.base_fee_wei is None and s.expected_fee_wei is None
    )
    assert any("base fee could not be read" in n for n in s.notes)


def test_unreadable_base_fee_is_treated_as_missing():
    chain, rpc, _, addr = make_world()
    chain.fail["eth_getBlockByNumber"] = "boom"
    s = size(rpc, addr["A"], CHALLENGE_SPONSOR, RUN1, max_fee=2 * GWEI)
    assert s.ok and s.max_fee_per_gas == 2 * GWEI and s.base_fee_wei is None


def test_missing_base_fee_keeps_the_flag_fee_but_not_above_the_vault_cap():
    chain, rpc, _, addr = make_world()
    chain.base_fee = None
    s = size(rpc, addr["A"], CHALLENGE_SPONSOR, RUN1, max_fee=50 * GWEI)
    assert s.max_fee_per_gas == 20 * GWEI


@pytest.mark.parametrize("raw", ["0x0", "0xzz", "", None])
def test_a_zero_or_malformed_base_fee_counts_as_missing(raw):
    chain, rpc, _, addr = make_world()
    chain.base_fee = None
    orig = chain.handle
    chain.handle = lambda m, p: (
        {"baseFeePerGas": raw} if m == "eth_getBlockByNumber" and p[0] == "latest" else orig(m, p)
    )
    assert size(rpc, addr["A"], CHALLENGE_SPONSOR, RUN1).base_fee_wei is None


def test_size_fails_closed_when_the_sponsor_cannot_be_read():
    chain, rpc, _, addr = make_world()
    chain.fail["eth_call"] = "node unavailable"
    s = size(rpc, addr["A"], CHALLENGE_SPONSOR, RUN1)
    assert not s.ok and s.outcome != Outcome.SPONSORED_OK


def test_to_dict_is_json():
    chain, rpc, _, addr = make_world()
    d = size(rpc, addr["A"], CHALLENGE_SPONSOR, RUN1).to_dict()
    assert json.loads(json.dumps(d))["recommended"] is True and d["current"]["gas_limit"] == 100_000


# ---- CLI ----------------------------------------------------------------------------------------


@pytest.fixture
def cli_world(tmp_path, monkeypatch):
    chain, rpc, keys, addr = make_world()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "make_rpc", lambda args, env: rpc)
    return chain, addr


def test_cli_size_text(cli_world, capsys):
    chain, addr = cli_world
    assert cli.main(["size", "--from", addr["A"], "--app-run", "1"]) == 0
    out = capsys.readouterr().out
    assert f"gas limit:       {NEED}" in out and "reservation:" in out and "expected fee:" in out
    assert "at the current flags: gas limit 100000" in out and "sponsor decision: Approved" in out
    assert "can be refused if the base fee rises" in out
    assert not chain.sent()


def test_cli_size_defaults_to_the_challenge_sponsor_and_prints_json(cli_world, capsys):
    chain, addr = cli_world
    assert cli.main(["size", "--from", addr["A"], "--app-run", "1", "--json"]) == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["sponsor"] == CHALLENGE_SPONSOR and rep["recommended"] and rep["gas_limit"] == NEED


def test_cli_size_decline_exits_2_and_recommends_nothing(cli_world, capsys):
    chain, addr = cli_world
    assert cli.main(["size", "--from", addr["C"], "--app-run", "1"]) == 2
    out = capsys.readouterr().out
    assert (
        "no size recommended" in out
        and "InsufficientBudget" in out
        and "gas limit:       " not in out
    )
    assert cli.main(["size", "--from", addr["C"], "--app-run", "1", "--json"]) == 2
    rep = json.loads(capsys.readouterr().out)
    assert (
        rep["recommended"] is False
        and rep["gas_limit"] is None
        and rep["checked"]["gas_limit"] == NEED
    )


def test_cli_size_without_a_base_fee_says_so(cli_world, capsys):
    chain, addr = cli_world
    chain.base_fee = None
    assert cli.main(["size", "--from", addr["A"], "--app-run", "1"]) == 0
    out = capsys.readouterr().out
    assert "base fee could not be read" in out and "base fee unknown" in out


def test_cli_size_needs_a_valid_from_and_takes_no_key(cli_world, capsys):
    chain, addr = cli_world
    for argv in (
        ["size"],
        ["size", "--from", "0x12"],
        ["size", "--from", addr["A"], "--key", "A"],
        ["size", "--from", addr["A"], "--auto-gas"],
    ):
        with pytest.raises(SystemExit) as e:
            cli.main(argv)
        assert e.value.code == 2
    capsys.readouterr()
