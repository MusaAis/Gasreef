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


@dataclass
class Verdict:
    outcome: Outcome
    reasons: List[str] = field(default_factory=list)
    quota_charge: int = 0  # wei of sponsor quota consumed (or expected to be)


CHARGE_NOTE = "quota is charged on the gas limit x maxFeePerGas ({wei} wei), not on gas used"


def predict(f: Facts) -> Verdict:
    if f.account_exists is False:
        return Verdict(
            Outcome.REJECTED_PRE_INCLUSION,
            ["sender account does not exist on-chain; the node refuses it before inclusion (errcode 80004 INVALID_ACCOUNT_ADDRESS)"],
        )
    if f.willpay is None:
        return Verdict(Outcome.UNKNOWN, ["the sponsor's willPay could not be evaluated"])
    if f.willpay == 0:
        return Verdict(Outcome.REJECTED_BY_SPONSOR, ["the sponsor's willPay returned reject"])
    if f.allowance_remaining is not None and f.allowance_remaining < f.charge:
        return Verdict(
            Outcome.REJECTED_BY_SPONSOR,
            [f"remaining allowance {f.allowance_remaining} wei is below the charge {f.charge} wei"],
        )
    reasons = [CHARGE_NOTE.format(wei=f.charge)]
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
    payer = (rc.get("payer") or "").lower()
    sender = (rc.get("from") or "").lower()
    ok = rc.get("status") in ("0x1", 1)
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
