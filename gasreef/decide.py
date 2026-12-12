"""Pure decision logic shared by preflight (predict) and explain (classify).

Both sides use the same outcome classes, and `matches` defines when a prediction
agrees with an observed result.
"""
from dataclasses import dataclass, field
from enum import Enum
from typing import List, Optional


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
    vault_cap: Optional[int] = None  # registry gas-price cap of the payer
    gas_limit: Optional[int] = None
    estimated_gas: Optional[int] = None
    measured_gas: Optional[int] = None  # highest gas used in measured calls through this sponsor
    max_gas_limit: Optional[int] = None  # the sponsor's own gas-limit cap, when it has one


@dataclass
class Verdict:
    outcome: Outcome
    reasons: List[str] = field(default_factory=list)
    quota_charge: int = 0  # wei of sponsor quota consumed (or expected to be)


from .gas import recommend_gas  # noqa: E402

# Highest gas used by a sponsored self-send measured on Atlantic (first send in a period: 58,730).
SPONSORED_GAS_FLOOR = 60_000

CHARGE_NOTE = "quota is charged on the gas limit x maxFeePerGas ({wei} wei), not on gas used"


def predict(f: Facts) -> Verdict:
    if f.account_exists is False:
        return Verdict(
            Outcome.REJECTED_PRE_INCLUSION,
            ["sender account does not exist on-chain; the node refuses it before inclusion (errcode 80004 INVALID_ACCOUNT_ADDRESS)"],
        )
    if f.vault_cap is not None and f.max_fee is not None and f.max_fee > f.vault_cap:
        return Verdict(
            Outcome.REJECTED_PRE_INCLUSION,
            [f"maxFeePerGas {f.max_fee} exceeds the payer's registry gas-price cap {f.vault_cap}; the node refuses it before inclusion (TX_SPONSOR_GASPRICE_TOO_HIGH)"],
        )
    if f.decision is not None:
        if f.decision != "Approved":
            return Verdict(Outcome.REJECTED_BY_SPONSOR, [f"the sponsor's checkPayment decision is {f.decision}"])
    elif f.willpay is None:
        return Verdict(Outcome.UNKNOWN, ["the sponsor's willPay could not be evaluated"])
    elif f.willpay == 0:
        return Verdict(Outcome.REJECTED_BY_SPONSOR, ["the sponsor's willPay returned reject"])
    if f.allowance_remaining is not None and f.allowance_remaining < f.charge:
        return Verdict(
            Outcome.REJECTED_BY_SPONSOR,
            [f"remaining allowance {f.allowance_remaining} wei is below the charge {f.charge} wei"],
        )
    reasons = [CHARGE_NOTE.format(wei=f.charge)]
    if (f.estimated_gas or f.measured_gas) and f.gas_limit:
        needed = max(f.estimated_gas or 0, f.measured_gas or SPONSORED_GAS_FLOOR)
        ratio = f.gas_limit / needed
        if f.estimated_gas and f.gas_limit < f.estimated_gas:
            return Verdict(
                Outcome.APP_REVERT_QUOTA_BURNED,
                [f"gas limit {f.gas_limit} is below the estimate {f.estimated_gas}: the call would run out of gas and the reservation would still be consumed"] + reasons,
                f.charge,
            )
        if ratio > 2.0:
            unused = int(100 * (1 - 1 / ratio))
            if f.measured_gas:
                suggested = recommend_gas(needed, cap=f.max_gas_limit)
                reasons.append(
                    f"gas limit is {ratio:.1f}x the gas this sponsor has used in measured calls (highest {f.measured_gas}, node estimate {f.estimated_gas}); "
                    f"up to about {unused}% of the reservation is likely unused. A limit near {suggested} (1.2x) covers the measured use"
                )
            else:
                suggested = max(int(f.estimated_gas * 1.2) + 1, SPONSORED_GAS_FLOOR)
                reasons.append(
                    f"gas limit is {ratio:.1f}x the expected need (estimate {f.estimated_gas}, sponsored sends have used up to {SPONSORED_GAS_FLOOR - 1270} gas); "
                    f"up to about {unused}% of the reservation is likely unused. A limit near {suggested} would suffice"
                )
        elif f.measured_gas and f.gas_limit < f.measured_gas:
            reasons.append(f"gas limit {f.gas_limit} is below the {f.measured_gas} gas used in this sponsor's measured calls; the call may run out of gas")
    if f.app_call_reverts:
        reasons.insert(0, "the sponsor approves, but the call reverts: the quota charge is still consumed and the payer pays gas")
        return Verdict(Outcome.APP_REVERT_QUOTA_BURNED, reasons, f.charge)
    return Verdict(Outcome.SPONSORED_OK, reasons, f.charge)


def classify(obs: dict, sponsor: Optional[str] = None) -> Verdict:
    """obs: {"send_error": {...}} or {"receipt": {...}, "quota_charged": int}"""
    err = obs.get("send_error")
    if err:
        label = err.get("errname") or err.get("message") or "unknown error"
        return Verdict(Outcome.REJECTED_PRE_INCLUSION, [f"the node refused the transaction before inclusion: {label}"])
    rc = obs.get("receipt")
    if not rc:
        return Verdict(Outcome.UNKNOWN, ["no receipt yet"])
    if rc.get("type") != "0x53":
        return Verdict(Outcome.NOT_SPONSORED, ["ordinary transaction: the sender pays its own gas"])
    events = obs.get("approval_events") or []
    ok = rc.get("status") in ("0x1", 1)
    if events or obs.get("event_based"):
        if events:
            charged = events[0].get("charged", 0)
            if ok:
                return Verdict(Outcome.SPONSORED_OK, ["the sponsor logged an approval and the call succeeded; the sponsor paid the gas"], charged)
            return Verdict(
                Outcome.APP_REVERT_QUOTA_BURNED,
                ["the sponsor logged an approval, then the call failed; the quota reservation stays consumed and the sponsor pays gas"],
                charged,
            )
        return Verdict(Outcome.REJECTED_INCLUDED, ["included with no sponsor approval log: the sponsor declined and the sender pays gas"])
    payer = (rc.get("payer") or "").lower()
    sender = (rc.get("from") or "").lower()
    charged = obs.get("quota_charged", 0)
    if payer and payer != sender and (not sponsor or payer == sponsor.lower()):
        if ok:
            return Verdict(Outcome.SPONSORED_OK, [f"gas paid by the sponsor {payer}"], charged)
        return Verdict(
            Outcome.APP_REVERT_QUOTA_BURNED,
            [f"the call reverted; the sponsor {payer} still paid and the quota charge was consumed"],
            charged,
        )
    if payer in ("", sender):
        return Verdict(Outcome.REJECTED_INCLUDED, ["included on-chain with the sender as the payer"])
    return Verdict(Outcome.UNKNOWN, [f"payer {payer} is not the expected sponsor"])


def matches(predicted: Outcome, observed: Outcome) -> bool:
    if predicted == Outcome.REJECTED_BY_SPONSOR:
        return observed in (Outcome.REJECTED_PRE_INCLUSION, Outcome.REJECTED_INCLUDED)
    return predicted == observed
