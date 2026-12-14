"""Shared vectors for the simulation classifier and the vault rule. The web page runs the same cases."""

from decimal import Decimal

import pytest

from gasreef.simclass import SimStatus, classify_sim_error
from gasreef.vault import BLOCKED, OK, WARN, DEFAULT_GAS_UNITS, judge_vault, water_level_wei

PROS = 10**18
GWEI = 10**9

SIM_VECTORS = [
    (3, "execution reverted", "EXEC_FAILED"),
    (-32015, "The execution has run out of gas.", "EXEC_FAILED"),
    (-32000, "invalid opcode: INVALID", "EXEC_FAILED"),
    (-32000, "execution reverted: bad input", "EXEC_FAILED"),
    (None, "Out Of Gas", "EXEC_FAILED"),
    (-32603, "internal error", "UNKNOWN"),
    (-32005, "rate limit exceeded", "UNKNOWN"),
    (None, "timeout", "UNKNOWN"),
    (-32000, None, "UNKNOWN"),
]


@pytest.mark.parametrize("code,message,want", SIM_VECTORS)
def test_classify_sim_error_vectors(code, message, want):
    assert classify_sim_error(code, message) is SimStatus(want)


def test_non_string_message_is_unknown():
    assert classify_sim_error(-32000, 12345) is SimStatus.UNKNOWN  # type: ignore[arg-type]


def pros(text):
    return int(Decimal(text) * PROS)


VAULT_VECTORS = [
    # cap gwei, locked, exit, paused, min vault, status, reason
    (20, "100", "0", False, None, BLOCKED, "locked balance is below the estimated water level"),
    (20, "0", "0", False, None, BLOCKED, "locked balance is 0"),
    (
        20,
        "410",
        "0",
        False,
        None,
        WARN,
        "locked balance is less than 5% above the estimated water level",
    ),
    (20, "420", "0", False, None, OK, "locked balance covers the estimated water level"),
    (20, "1000", "1", False, None, BLOCKED, "a sponsor exit is pending"),
    (20, "1000", "0", True, None, BLOCKED, "registry is paused"),
    (0, "1000", "0", False, None, BLOCKED, "gas-price cap is 0"),
    (10, "1000", "0", False, None, OK, "locked balance covers the estimated water level"),
    (10, "1000", "0", False, "2000", WARN, "locked balance is below the configured minimum"),
    (10, "199.99", "0", False, None, BLOCKED, "locked balance is below the estimated water level"),
    (
        10,
        "200",
        "0",
        False,
        None,
        WARN,
        "locked balance is less than 5% above the estimated water level",
    ),
    (
        10,
        "209.9",
        "0",
        False,
        None,
        WARN,
        "locked balance is less than 5% above the estimated water level",
    ),
    (10, "210", "0", False, None, OK, "locked balance covers the estimated water level"),
]


@pytest.mark.parametrize("cap,locked,exit_,paused,minimum,status,reason", VAULT_VECTORS)
def test_judge_vault_vectors(cap, locked, exit_, paused, minimum, status, reason):
    v = judge_vault(
        pros(locked),
        cap * GWEI,
        pros(exit_),
        paused,
        min_vault_wei=None if minimum is None else pros(minimum),
    )
    assert (v.status, v.reason) == (status, reason)
    assert v.locked_wei == pros(locked)


def test_water_level_matches_the_checked_values():
    assert water_level_wei(10 * GWEI) == 200 * PROS
    assert water_level_wei(20 * GWEI) == 400 * PROS
    assert water_level_wei(10 * GWEI, gas_units=1_000) == 10 * GWEI * 1_000
    assert DEFAULT_GAS_UNITS == 20_000_000_000


def test_negative_inputs_are_refused():
    with pytest.raises(ValueError):
        water_level_wei(-1)
    with pytest.raises(ValueError):
        water_level_wei(1, gas_units=-1)


def test_gas_units_changes_the_water_level():
    cap, locked = 10 * GWEI, 10 * PROS
    assert judge_vault(locked, cap).status == BLOCKED
    assert judge_vault(locked, cap, gas_units=100_000_000).status == OK
