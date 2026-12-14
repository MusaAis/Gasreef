"""Pure vault rules shared by preflight, watch and the web page (contract C3).

No network access. All amounts are integers in wei.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

DEFAULT_GAS_UNITS = 20_000_000_000  # estimate, configurable
THIN_MARGIN_PERCENT = 5

OK = "OK"
WARN = "WARN"
BLOCKED = "BLOCKED"


def water_level_wei(max_gas_price_wei: int, gas_units: int = DEFAULT_GAS_UNITS) -> int:
    if max_gas_price_wei < 0 or gas_units < 0:
        raise ValueError("negative input")
    return max_gas_price_wei * gas_units


@dataclass(frozen=True)
class VaultVerdict:
    status: str
    reason: str
    water_level_wei: int
    locked_wei: int


def judge_vault(
    locked_wei: int,
    max_gas_price_wei: int,
    pending_exit_wei: int = 0,
    paused: bool = False,
    gas_units: int = DEFAULT_GAS_UNITS,
    min_vault_wei: Optional[int] = None,
) -> VaultVerdict:
    water = water_level_wei(max_gas_price_wei, gas_units)

    def verdict(status: str, reason: str) -> VaultVerdict:
        return VaultVerdict(status, reason, water, locked_wei)

    if paused:
        return verdict(BLOCKED, "registry is paused")
    if pending_exit_wei > 0:
        return verdict(BLOCKED, "a sponsor exit is pending")
    if max_gas_price_wei == 0:
        return verdict(BLOCKED, "gas-price cap is 0")
    if locked_wei <= 0:
        return verdict(BLOCKED, "locked balance is 0")
    if locked_wei < water:
        return verdict(BLOCKED, "locked balance is below the estimated water level")
    if locked_wei * 100 < water * (100 + THIN_MARGIN_PERCENT):
        return verdict(WARN, "locked balance is less than 5% above the estimated water level")
    if min_vault_wei is not None and locked_wei < min_vault_wei:
        return verdict(WARN, "locked balance is below the configured minimum")
    return verdict(OK, "locked balance covers the estimated water level")
