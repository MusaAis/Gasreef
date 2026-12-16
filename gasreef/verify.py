"""Boundary verification against the ChallengeSponsor.

Each scenario is predicted first (read-only checkPayment), optionally broadcast, classified from the
receipt, and checked against a fixed invariant: declines must leave every budget untouched, an
approved
call that reverts must still spend exactly the reservation, and the control must succeed for free.
"""

from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

from .abi import Call
from .networks import REFERENCE_APP
from .probe import run_data

PING = bytes.fromhex("5c36b186")


@dataclass
class Scenario:
    id: str
    title: str
    boundary: str
    label: str  # account that sends: A, B or C
    expect: str  # decline | revert_burn | control
    gas: int
    call: Callable[[Dict[str, str]], Call]
    payer_data: Callable[[Dict[str, str]], bytes] = lambda acc: b""


def _abi_address_uint(addr: str, n: int) -> bytes:
    return bytes.fromhex("00" * 12 + addr[2:].lower()) + n.to_bytes(32, "big")


def default_scenarios(gas: int = 150_000, over_cap_gas: int = 350_000) -> List[Scenario]:
    app = REFERENCE_APP
    return [
        Scenario(
            "c-spoof",
            "Account C claims Account A's identity in payerData",
            "Identity isolation",
            "C",
            "decline",
            gas,
            lambda acc: Call(app, 0, run_data(1)),
            lambda acc: _abi_address_uint(acc["A"], 1),
        ),
        Scenario(
            "a-value",
            "Account A attaches 1 wei of value to the allowed call",
            "Call isolation: value",
            "A",
            "decline",
            gas,
            lambda acc: Call(app, 1, run_data(1)),
        ),
        Scenario(
            "a-gascap",
            "Account A sets a gas limit above the sponsor's cap",
            "Call isolation: gas limit cap",
            "A",
            "decline",
            over_cap_gas,
            lambda acc: Call(app, 0, run_data(1)),
        ),
        Scenario(
            "a-selector",
            "Account A calls a different function on the allowed target",
            "Call isolation: selector",
            "A",
            "decline",
            gas,
            lambda acc: Call(app, 0, PING),
        ),
        Scenario(
            "a-revert",
            "Account A sends an approved call that reverts (run(0))",
            "Fee attribution: approved call that reverts",
            "A",
            "revert_burn",
            gas,
            lambda acc: Call(app, 0, run_data(0)),
        ),
        Scenario(
            "b-control",
            "Account B sends a clean successful call (control)",
            "Control",
            "B",
            "control",
            gas,
            lambda acc: Call(app, 0, run_data(1)),
        ),
    ]


@dataclass
class SizingScenario:
    id: str
    title: str
    label: str
    app_run: int
    prediction: str
    sizing_mode: str


def sizing_scenarios() -> List[SizingScenario]:
    """Describe the two account-B sizing sends for ChallengeSponsor evidence."""
    return [
        SizingScenario(
            "sizing-default",
            "Account B run(1) with the old default sizing",
            "B",
            1,
            "SPONSORED_OK",
            "default",
        ),
        SizingScenario(
            "sizing-sized",
            "Account B run(1) with the sized request",
            "B",
            1,
            "SPONSORED_OK",
            "sizing",
        ),
    ]


@dataclass
class ExtendedScenario:
    id: str
    title: str
    label: str
    app_run: int
    gas: Optional[int]
    prediction: str
    fee_refusal: bool = False


def extended_scenarios() -> List[ExtendedScenario]:
    """Describe the three extended evidence requests."""
    return [
        ExtendedScenario(
            "extended-run-2",
            "Account B sends run(2)",
            "B",
            2,
            None,
            "SPONSORED_OK",
        ),
        ExtendedScenario(
            "extended-low-gas",
            "Account B sends run(1) below the gas need",
            "B",
            1,
            20_000,
            "APP_REVERT_QUOTA_BURNED",
        ),
        ExtendedScenario(
            "extended-fee-cap",
            "Account B names a fee cap above the vault gas-price cap",
            "B",
            1,
            None,
            "REJECTED_PRE_INCLUSION",
            True,
        ),
    ]


def evaluate(
    expect: str,
    label: str,
    gas: int,
    max_fee: int,
    pre: dict,
    post: dict,
    outcome: str,
    approvals: list,
    sender_delta: Optional[int],
    fee_by_gas_used: Optional[int],
) -> Dict[str, bool]:
    reserve = gas * max_fee
    own_before, own_after = pre["budgets"].get(label), post["budgets"].get(label)
    known = own_before is not None and own_after is not None
    others = all(
        pre["budgets"].get(k) == post["budgets"].get(k) for k in pre["budgets"] if k != label
    )
    checks: Dict[str, bool] = {}
    if expect == "decline":
        checks["declined"] = outcome in ("REJECTED_INCLUDED", "REJECTED_PRE_INCLUSION")
        checks["sender_budget_unchanged"] = known and own_before == own_after
        checks["other_budgets_unchanged"] = others
        checks["no_approval_log"] = not approvals
    elif expect == "revert_burn":
        checks["approved_then_reverted"] = outcome == "APP_REVERT_QUOTA_BURNED"
        checks["budget_spent_equals_reservation"] = (
            known
            and own_before - own_after == reserve
            and bool(approvals)
            and approvals[0].get("charged") == reserve
        )
        checks["sender_balance_unchanged"] = sender_delta == 0
        # gas was consumed; sender_balance_unchanged and the budget check show who paid
        checks["gas_was_consumed"] = fee_by_gas_used is not None and fee_by_gas_used > 0
        checks["other_budgets_unchanged"] = others
    elif expect == "control":
        checks["sponsored_ok"] = outcome == "SPONSORED_OK"
        checks["budget_spent_equals_reservation"] = known and own_before - own_after == reserve
        checks["sender_balance_unchanged"] = sender_delta == 0
        checks["other_budgets_unchanged"] = others
    return checks
