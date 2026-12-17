"""Pure decision logic shared by preflight (predict) and explain (classify).

Both sides use the same outcome classes, and `matches` defines when a prediction
agrees with an observed result.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional


class Outcome(str, Enum):
    SPONSORED_OK = "SPONSORED_OK"
    REJECTED_BY_SPONSOR = "REJECTED_BY_SPONSOR"  # prediction only: the sponsor will not pay
    REJECTED_PRE_INCLUSION = "REJECTED_PRE_INCLUSION"
    REJECTED_INCLUDED = "REJECTED_INCLUDED"
    APP_REVERT_QUOTA_BURNED = "APP_REVERT_QUOTA_BURNED"
    NOT_SPONSORED = "NOT_SPONSORED"
    UNKNOWN = "UNKNOWN"


@dataclass
class Facts:
    account_exists: Optional[bool]
    willpay: Optional[int]
    charge: int  # gas limit x maxFeePerGas, in wei
    allowance_remaining: Optional[int] = None
    app_call_reverts: Optional[bool] = None
    decision: Optional[str] = None  # ChallengeSponsor.checkPayment decision name
    max_fee: Optional[int] = None
    base_fee: Optional[int] = None  # baseFeePerGas of the latest block
    vault_cap: Optional[int] = None  # registry gas-price cap of the payer
    gas_limit: Optional[int] = None
    estimated_gas: Optional[int] = None
    measured_gas: Optional[int] = None  # highest gas used in measured calls through this sponsor
    max_gas_limit: Optional[int] = None  # the sponsor's own gas-limit cap, when it has one
    # ---- read and simulation record. All default to "not part of these facts".
    require_all: bool = False  # True when every read was attempted; a missing value is then UNKNOWN
    unknown_reads: Dict[str, str] = field(
        default_factory=dict
    )  # check id -> why the read gave no answer
    chain_id_seen: Optional[int] = None
    nonce_given: Optional[int] = None
    nonce_pending: Optional[int] = None  # the node's next nonce, counting unmined transactions
    nonce_used: Optional[int] = None  # max(given, node's next nonce)
    vault_status: Optional[str] = None  # OK, WARN or BLOCKED from vault.judge_vault
    vault_reason: str = ""
    vault_locked_wei: Optional[int] = None
    vault_water_wei: Optional[int] = None  # an estimate: gas-price cap x gas units
    vault_exit_wei: Optional[int] = None
    vault_paused: Optional[bool] = None
    vault_source: Optional[str] = None  # "sponsor" (vaultStatus) or "registry"
    gas_units: Optional[int] = None
    target_sim: Optional[str] = None  # SUCCEEDED, EXEC_FAILED, UNKNOWN or NOT_APPLICABLE
    target_sim_detail: str = ""
    sponsored_sim: Optional[str] = None  # SUCCEEDED, EXEC_FAILED or UNKNOWN
    sponsored_sim_detail: str = ""
    estimate_status: Optional[str] = None  # status of the eth_estimateGas read


@dataclass
class Verdict:
    outcome: Outcome
    reasons: List[str] = field(default_factory=list)
    quota_charge: int = 0  # wei of sponsor quota consumed (or expected to be)


from .checks import CHARGE_NOTE, SPONSORED_GAS_FLOOR, evaluate, outcome_of  # noqa: E402,F401

# Highest gas used by a sponsored self-send measured on Atlantic (first send in a period: 58,730).
# SPONSORED_GAS_FLOOR lives in checks and is re-exported here.


def predict(f: Facts) -> Verdict:
    """The one decision function. It derives the verdict from the checklist.

    The first failing check names the outcome. With no failure, any unknown read gives UNKNOWN.
    UNKNOWN is never turned into a safe-looking answer.
    """
    checks = evaluate(f)
    name, deciding = outcome_of(checks)
    outcome = Outcome(name)
    if deciding is None:
        warns = [n for c in checks if c.status == "WARN" for n in (c.notes or [c.detail])]
        return Verdict(Outcome.SPONSORED_OK, [CHARGE_NOTE.format(wei=f.charge)] + warns, f.charge)
    if outcome == Outcome.UNKNOWN:
        return Verdict(
            outcome, [c.detail for c in checks if c.status == "UNKNOWN"][:1] or [deciding.detail]
        )
    if outcome != Outcome.APP_REVERT_QUOTA_BURNED:
        return Verdict(outcome, [deciding.detail])
    reasons = [deciding.detail, CHARGE_NOTE.format(wei=f.charge)]
    if deciding.id != "gas-size":
        reasons += [n for c in checks if c.status == "WARN" for n in (c.notes or [c.detail])]
    earlier = [c for c in checks[: checks.index(deciding)] if c.status == "UNKNOWN"]
    if earlier:
        reasons.append(
            f"'{earlier[0].id}' could not be read, so whether the sponsor pays is unconfirmed"
        )
    return Verdict(outcome, reasons, f.charge)


def classify(obs: dict, sponsor: Optional[str] = None) -> Verdict:
    """obs: {"send_error": {...}} or {"receipt": {...}, "quota_charged": int}"""
    err = obs.get("send_error")
    if err:
        label = err.get("errname") or err.get("message") or "unknown error"
        return Verdict(
            Outcome.REJECTED_PRE_INCLUSION,
            [f"the node refused the transaction before inclusion: {label}"],
        )
    rc = obs.get("receipt")
    if not rc:
        return Verdict(Outcome.UNKNOWN, ["no receipt yet"])
    if rc.get("type") is None:
        return Verdict(Outcome.UNKNOWN, ["the receipt carries no transaction type"])
    if rc.get("type") != "0x53":
        return Verdict(Outcome.NOT_SPONSORED, ["ordinary transaction: the sender pays its own gas"])
    events = obs.get("approval_events") or []
    ok = rc.get("status") in ("0x1", 1)
    if events:
        charged = events[0].get("charged", 0)
        if ok:
            return Verdict(
                Outcome.SPONSORED_OK,
                ["the sponsor logged an approval and the call succeeded; the sponsor paid the gas"],
                charged,
            )
        return Verdict(
            Outcome.APP_REVERT_QUOTA_BURNED,
            [
                "the sponsor logged an approval, then the call failed; the quota reservation stays"
                " consumed and the sponsor pays gas"
            ],
            charged,
        )
    # No approval log. receipt.payer names the requested payer even on a decline, so it is
    # never used
    # here: only the sender's own balance can show that the sender paid.
    delta = obs.get("sender_delta_wei")
    used, price = rc.get("gasUsed"), rc.get("effectiveGasPrice")
    if delta is not None and used and price:
        fee = int(used, 16) * int(price, 16)
        if fee and delta == -fee:
            return Verdict(
                Outcome.REJECTED_INCLUDED,
                [
                    "included with no sponsor approval log and the sender's balance fell by the"
                    " fee: the sender paid"
                ],
            )
    return Verdict(
        Outcome.UNKNOWN,
        ["no sponsor approval log, and the sender's balance change does not show who paid"],
    )


def matches(predicted: Outcome, observed: Outcome) -> bool:
    if predicted == Outcome.REJECTED_BY_SPONSOR:
        return observed in (Outcome.REJECTED_PRE_INCLUSION, Outcome.REJECTED_INCLUDED)
    return predicted == observed
