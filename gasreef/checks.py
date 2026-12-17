"""The preflight checklist: one entry per fact the verdict depends on.

`evaluate` is pure. It reads a `Facts` value (duck-typed, so this module does not import `decide`)
and returns the checks in fixed order. `decide.predict` derives its verdict from the same list,
so the checklist and the verdict cannot disagree.

Status rules:
- FAIL names the outcome the first failing check maps to.
- UNKNOWN means a required read or simulation gave no usable answer. It blocks a send.
- WARN never blocks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .gas import recommend_gas
from .networks import CHAIN_ID
from .vault import BLOCKED, OK, WARN as VAULT_WARN

PASS, WARN, FAIL, UNKNOWN = "PASS", "WARN", "FAIL", "UNKNOWN"

IDS = (
    "chain",
    "activated",
    "nonce",
    "fee-cap",
    "vault",
    "exit",
    "sponsor-decision",
    "quota",
    "target-sim",
    "sponsored-sim",
    "gas-size",
)

PRE_INCLUSION = "REJECTED_PRE_INCLUSION"
BY_SPONSOR = "REJECTED_BY_SPONSOR"
APP_REVERT = "APP_REVERT_QUOTA_BURNED"
OUTCOME_ON_FAIL: Dict[str, str] = {
    "chain": PRE_INCLUSION,
    "activated": PRE_INCLUSION,
    "nonce": PRE_INCLUSION,
    "fee-cap": PRE_INCLUSION,
    "vault": PRE_INCLUSION,
    "exit": PRE_INCLUSION,
    "sponsor-decision": BY_SPONSOR,
    "quota": BY_SPONSOR,
    "target-sim": APP_REVERT,
    "sponsored-sim": APP_REVERT,
    "gas-size": APP_REVERT,
}

CHARGE_NOTE = "quota is charged on the gas limit x maxFeePerGas ({wei} wei), not on gas used"
SPONSORED_SIM_FIX = "retry; if it repeats, check the RPC endpoint and its rate limit"
SPONSORED_GAS_USED_MAX = 58_730  # highest gas used by a sponsored self-send measured on Atlantic
SPONSORED_GAS_FLOOR = 60_000  # that measurement, rounded up

BUDGET_SHARE_WARN_PERCENT = 25
SENDS_LEFT_WARN = 10

DECISION_FIXES = {
    "Paused": "wait until the sponsor is unpaused, or use another sponsor",
    "WrongChain": f"sign for chain {CHAIN_ID}",
    "SenderMismatch": "sign with the sender address named in the request",
    "NotSingleCall": "send exactly one call",
    "WrongTarget": "send the call to the target this sponsor allows",
    "NonZeroValue": "set the value to 0",
    "WrongSelector": "call the function this sponsor allows",
    "GasLimitTooHigh": "lower the gas limit to the sponsor's cap",
    "InsufficientBudget": "use an account that has budget, or wait for the budget to refresh",
}
DECLINE_FIX = "use another sponsor, or send without a sponsor and pay the gas yourself"


def pros(wei: Optional[int]) -> str:
    """Exact decimal PROS text for an integer wei amount."""
    if wei is None:
        return "n/a"
    whole, frac = divmod(abs(wei), 10**18)
    text = f"{whole}.{frac:018d}".rstrip("0").rstrip(".")
    return f"-{text}" if wei < 0 else text


def pros9(wei: Optional[int]) -> str:
    """PROS text with nine decimals, computed with integers only."""
    if wei is None:
        return "n/a"
    units, rest = divmod(abs(wei), 10**9)
    if rest * 2 > 10**9 or (rest * 2 == 10**9 and units % 2):
        units += 1
    whole, frac = divmod(units, 10**9)
    sign = "-" if wei < 0 and units else ""
    return f"{sign}{whole}.{frac:09d}"


@dataclass
class Check:
    id: str
    status: str
    detail: str
    fix: Optional[str] = None
    outcome: Optional[str] = None  # set on FAIL: the outcome class this check maps to
    notes: List[str] = field(default_factory=list)  # extra lines for the verdict reasons

    def __post_init__(self) -> None:
        if self.status == PASS:
            self.fix = None
        elif self.fix is None:
            raise ValueError(f"check {self.id} with status {self.status} needs a fix text")

    def to_dict(self) -> dict:
        return {"id": self.id, "status": self.status, "detail": self.detail, "fix": self.fix}


def _no_value(f, *keys: str) -> Optional[str]:
    """Why a value is missing: the recorded read error, or a note when all reads are required."""
    for key in keys:
        if key in f.unknown_reads:
            return f.unknown_reads[key]
    return "no value was read" if f.require_all else None


def _unknown(id_: str, what: str, why: str) -> Check:
    return Check(id_, UNKNOWN, f"{what} could not be read: {why}", SPONSORED_SIM_FIX)


def _skipped(id_: str) -> Check:
    return Check(id_, PASS, "not part of these facts")


def _chain(f) -> Check:
    if f.chain_id_seen is not None:
        if f.chain_id_seen != CHAIN_ID:
            return Check(
                "chain",
                FAIL,
                f"the node reports chain {f.chain_id_seen}; Atlantic is chain {CHAIN_ID}",
                "point --rpc at the Atlantic endpoint",
                PRE_INCLUSION,
            )
        return Check("chain", PASS, f"the node reports chain {CHAIN_ID}")
    why = _no_value(f, "chain")
    return _unknown("chain", "the chain id", why) if why else _skipped("chain")


def _activated(f) -> Check:
    if f.account_exists is False:
        return Check(
            "activated",
            FAIL,
            "sender account does not exist on-chain; the node refuses it before inclusion (errcode"
            " 80004 INVALID_ACCOUNT_ADDRESS)",
            "activate the account first, for example with a plain transfer to it",
            PRE_INCLUSION,
        )
    if f.account_exists:
        return Check("activated", PASS, "the sender account exists on-chain")
    why = _no_value(f, "activated")
    return (
        _unknown("activated", "whether the sender account exists", why)
        if why
        else _skipped("activated")
    )


def _nonce(f) -> Check:
    if f.nonce_used is not None and f.nonce_pending is not None:
        given = f.nonce_given if f.nonce_given is not None else f.nonce_used
        if given < f.nonce_pending:
            return Check(
                "nonce",
                WARN,
                f"nonce {given} is below the node's next nonce {f.nonce_pending}; nonce"
                f" {f.nonce_used} is used",
                "none needed: the higher nonce is already applied",
            )
        if given > f.nonce_pending:
            return Check(
                "nonce",
                WARN,
                f"nonce {given} is above the node's next nonce {f.nonce_pending}; it waits until"
                " the earlier nonces are mined",
                f"send with nonce {f.nonce_pending}, or leave the nonce unset",
            )
        return Check(
            "nonce",
            PASS,
            f"nonce {f.nonce_used} is the next nonce the node expects, counting unmined"
            " transactions",
        )
    why = _no_value(f, "nonce")
    return _unknown("nonce", "the sender's next nonce", why) if why else _skipped("nonce")


def _fee_cap(f) -> Check:
    if f.vault_cap is not None and f.max_fee is not None:
        if f.max_fee > f.vault_cap:
            return Check(
                "fee-cap",
                FAIL,
                f"maxFeePerGas {f.max_fee} exceeds the payer's registry gas-price cap"
                f" {f.vault_cap}; the node refuses it before inclusion"
                " (TX_SPONSOR_GASPRICE_TOO_HIGH)",
                f"lower the fee cap to at most {f.vault_cap} wei",
                PRE_INCLUSION,
            )
        if "base-fee" in f.unknown_reads:
            note = "the latest base fee could not be read, so the fee cap is not compared with it"
            return Check(
                "fee-cap", WARN, note, "check the RPC endpoint and its rate limit", notes=[note]
            )
        if f.base_fee is not None and f.max_fee < f.base_fee:
            return Check(
                "fee-cap",
                UNKNOWN,
                f"maxFeePerGas {f.max_fee} is below the latest base fee {f.base_fee}; whether the"
                " node accepts it is not known",
                f"set --max-fee to at least {f.base_fee}",
            )
        return Check(
            "fee-cap", PASS, f"maxFeePerGas {f.max_fee} is within the gas-price cap {f.vault_cap}"
        )
    why = _no_value(f, "fee-cap", "vault")
    return _unknown("fee-cap", "the sponsor's gas-price cap", why) if why else _skipped("fee-cap")


def _vault_fix(reason: str) -> str:
    if "paused" in reason:
        return "wait until the registry is unpaused, or use another sponsor"
    if "cap is 0" in reason:
        return "use another sponsor: this one allows no gas price"
    if "minimum" in reason:
        return "send now, or choose a sponsor with a larger vault"
    if "5% above" in reason:
        return "send now, and tell the sponsor operator that the vault is close to the water level"
    return "ask the sponsor operator to add to the vault, or use another sponsor"


def _vault(f) -> Check:
    if f.vault_status is not None:
        locked, water = f.vault_locked_wei, f.vault_water_wei
        detail = (
            f"{f.vault_reason}: locked {pros(locked)} PROS, estimated water level {pros(water)}"
            f" PROS (gas-price cap x {f.gas_units:,} gas; the water level is an estimate)"
        )
        if f.vault_source == "registry":
            detail += "; the pause state is not read for this sponsor"
        if f.vault_status == BLOCKED:
            return Check("vault", FAIL, detail, _vault_fix(f.vault_reason), PRE_INCLUSION)
        if f.vault_status == VAULT_WARN:
            return Check("vault", WARN, detail, _vault_fix(f.vault_reason))
        if f.vault_status == OK:
            return Check("vault", PASS, detail)
        return _unknown("vault", "the vault state", f"unexpected status {f.vault_status}")
    why = _no_value(f, "vault")
    return _unknown("vault", "the sponsor vault", why) if why else _skipped("vault")


def _exit(f) -> Check:
    if f.vault_exit_wei is not None:
        if f.vault_exit_wei > 0:
            return Check(
                "exit",
                FAIL,
                f"the sponsor has asked to withdraw {pros(f.vault_exit_wei)} PROS from the vault",
                "use another sponsor until the exit completes or is cancelled",
                PRE_INCLUSION,
            )
        return Check("exit", PASS, "no sponsor exit is requested")
    why = _no_value(f, "exit", "vault")
    return _unknown("exit", "the sponsor's exit request", why) if why else _skipped("exit")


def _decision(f) -> Check:
    if f.decision is not None:
        if f.decision != "Approved":
            return Check(
                "sponsor-decision",
                FAIL,
                f"the sponsor's checkPayment decision is {f.decision}",
                DECISION_FIXES.get(f.decision, DECLINE_FIX),
                BY_SPONSOR,
            )
        return Check("sponsor-decision", PASS, "the sponsor's checkPayment decision is Approved")
    if f.willpay is None:
        why = f.unknown_reads.get("sponsor-decision")
        detail = "the sponsor's decision could not be read" + (f": {why}" if why else "")
        return Check("sponsor-decision", UNKNOWN, detail, SPONSORED_SIM_FIX)
    if f.willpay == 0:
        return Check(
            "sponsor-decision",
            FAIL,
            "the sponsor's willPay returned reject",
            DECLINE_FIX,
            BY_SPONSOR,
        )
    return Check("sponsor-decision", PASS, "the sponsor's willPay returned approve")


def _quota(f) -> Check:
    if f.allowance_remaining is not None:
        if f.allowance_remaining < f.charge:
            return Check(
                "quota",
                FAIL,
                f"remaining allowance {f.allowance_remaining} wei is below the charge"
                f" {f.charge} wei",
                "lower the gas limit or fee cap, or wait for the allowance to refresh",
                BY_SPONSOR,
            )
        return Check(
            "quota",
            PASS,
            f"remaining allowance {pros(f.allowance_remaining)} PROS covers the charge"
            f" {pros(f.charge)} PROS",
        )
    why = f.unknown_reads.get("quota")
    if why:
        return _unknown("quota", "the sender's quota", why)
    return Check(
        "quota",
        PASS,
        "Gasreef has no per-account quota read for this sponsor; the sponsor decision is the"
        " source",
    )


def _sim_check(id_: str, status: Optional[str], detail: str, f, what: str) -> Check:
    if status is None:
        why = _no_value(f, id_)
        return _unknown(id_, what, why) if why else _skipped(id_)
    return _unknown(id_, what, detail or "no usable answer")


def _target_sim(f) -> Check:
    status = f.target_sim
    if status is None and f.app_call_reverts is True:  # facts built without a simulation record
        return Check(
            "target-sim",
            FAIL,
            "the sponsor approves, but the call reverts: the quota charge is still consumed and the"
            " payer pays gas",
            "fix the call so it succeeds, or send it without a sponsor",
            APP_REVERT,
        )
    if status is None and f.app_call_reverts is False:
        return Check("target-sim", PASS, "the call does not revert")
    if status in (None, "UNKNOWN"):
        return _sim_check(
            "target-sim", status, f.target_sim_detail, f, "the simulation of the call"
        )
    if status == "NOT_APPLICABLE":
        return Check("target-sim", PASS, "the call has no data: a plain transfer cannot revert")
    if status == "EXEC_FAILED":
        extra = f": {f.target_sim_detail}" if f.target_sim_detail else ""
        return Check(
            "target-sim",
            FAIL,
            "the sponsor approves, but the call reverts: the quota charge is still consumed and"
            f" the payer pays gas (simulation{extra})",
            "fix the call so it succeeds, or send it without a sponsor",
            APP_REVERT,
        )
    return Check("target-sim", PASS, "the call succeeds in simulation")


def _sponsored_sim(f) -> Check:
    status = f.sponsored_sim
    if status in (None, "UNKNOWN"):
        return _sim_check(
            "sponsored-sim", status, f.sponsored_sim_detail, f, "the sponsored simulation"
        )
    if status == "EXEC_FAILED":
        low = "out of gas" in f.sponsored_sim_detail.lower() or "-32015" in f.sponsored_sim_detail
        if low:
            return Check(
                "sponsored-sim",
                FAIL,
                f"the call runs out of gas at the gas limit {f.gas_limit}: the reservation would"
                f" still be consumed ({f.sponsored_sim_detail})",
                "raise the gas limit; `gasreef size` returns a tested value",
                APP_REVERT,
            )
        return Check(
            "sponsored-sim",
            FAIL,
            "the call fails when simulated with the signed gas limit, fee cap and payer"
            f" ({f.sponsored_sim_detail})",
            "check the gas limit and fee cap; `gasreef size` returns tested values",
            APP_REVERT,
        )
    if f.target_sim == "EXEC_FAILED":
        return Check(
            "sponsored-sim",
            WARN,
            "the sponsored simulation succeeds while the plain call fails; the node may not apply"
            " the payer fields",
            "trust the plain-call failure and fix the call",
        )
    return Check(
        "sponsored-sim",
        PASS,
        "the call succeeds when simulated with the signed gas limit, fee cap and payer",
    )


def _gas_size(f) -> Check:
    notes: List[str] = []
    if (f.estimated_gas or f.measured_gas) and f.gas_limit:
        needed = max(f.estimated_gas or 0, f.measured_gas or SPONSORED_GAS_FLOOR)
        ratio = f.gas_limit / needed
        if f.estimated_gas and f.gas_limit < f.estimated_gas:
            return Check(
                "gas-size",
                FAIL,
                f"gas limit {f.gas_limit} is below the estimate {f.estimated_gas}: the call would"
                " run out of gas and the reservation would still be consumed",
                "raise the gas limit; `gasreef size` returns a tested value",
                APP_REVERT,
            )
        if f.measured_gas and f.gas_limit < f.measured_gas:
            return Check(
                "gas-size",
                FAIL,
                f"gas limit {f.gas_limit} is below the {f.measured_gas} gas used in this sponsor's"
                " measured calls: the call risks running out of gas and the reservation would"
                " still be consumed",
                "raise the gas limit; `gasreef size` returns a tested value",
                APP_REVERT,
            )
        if ratio > 2.0:
            unused = int(100 * (1 - 1 / ratio))
            if f.measured_gas:
                suggested = recommend_gas(needed, cap=f.max_gas_limit)
                notes.append(
                    f"gas limit is {ratio:.1f}x the gas this sponsor has used in measured calls"
                    f" (highest {f.measured_gas}, node estimate {f.estimated_gas}); up to about"
                    f" {unused}% of the reservation is likely unused. A limit near {suggested}"
                    " (1.2x) covers the measured use"
                )
            else:
                suggested = max(int(f.estimated_gas * 1.2) + 1, SPONSORED_GAS_FLOOR)
                notes.append(
                    f"gas limit is {ratio:.1f}x the expected need (estimate {f.estimated_gas},"
                    f" sponsored sends have used up to {SPONSORED_GAS_USED_MAX} gas); up to"
                    f" about {unused}% of the reservation is likely unused. A limit near"
                    f" {suggested} would suffice"
                )
    if f.allowance_remaining is not None and f.charge > 0 and f.allowance_remaining >= f.charge:
        share = f.charge * 100 // f.allowance_remaining if f.allowance_remaining else 100
        left = (f.allowance_remaining - f.charge) // f.charge
        if share > BUDGET_SHARE_WARN_PERCENT:
            notes.append(f"this send reserves {share}% of the remaining budget")
        if left < SENDS_LEFT_WARN:
            notes.append(f"only {left} sends of this size remain after this one")
    if f.estimate_status == "UNKNOWN" and not f.estimated_gas:
        notes.append(
            "the node's gas estimate could not be read; the simulations decide whether the gas"
            " limit is enough"
        )
    if notes:
        return Check(
            "gas-size",
            WARN,
            notes[0],
            "lower the gas limit with `gasreef size`, or send fewer calls per period",
            notes=notes,
        )
    if not (f.estimated_gas or f.measured_gas):
        return Check("gas-size", PASS, "no estimate or measured use to compare the gas limit with")
    return Check("gas-size", PASS, "the gas limit and the reservation are in range")


def evaluate(f) -> List[Check]:
    """Every check, in fixed order."""
    return [
        _chain(f),
        _activated(f),
        _nonce(f),
        _fee_cap(f),
        _vault(f),
        _exit(f),
        _decision(f),
        _quota(f),
        _target_sim(f),
        _sponsored_sim(f),
        _gas_size(f),
    ]


def first_failure(checks: List[Check]) -> Optional[Check]:
    return next((c for c in checks if c.status == FAIL), None)


def first_unknown(checks: List[Check]) -> Optional[Check]:
    return next((c for c in checks if c.status == UNKNOWN), None)


def outcome_of(checks: List[Check]) -> Tuple[str, Optional[Check]]:
    """The first FAIL decides; else any UNKNOWN gives UNKNOWN; else SPONSORED_OK."""
    fail = first_failure(checks)
    if fail:
        return fail.outcome or "UNKNOWN", fail
    unknown = first_unknown(checks)
    if unknown:
        return "UNKNOWN", unknown
    return "SPONSORED_OK", None


def _budget_sentence(f, verb: str) -> str:
    if f.allowance_remaining is None or f.charge <= 0:
        return ""
    after = max(f.allowance_remaining - f.charge, 0)
    return (
        f" This request {verb} {pros(f.charge)} PROS of quota; {pros(after)} PROS remain after it,"
        f" about {after // f.charge} more sends of this size."
    )


def headline(f, outcome: str, checks: List[Check]) -> str:
    """One plain sentence that says who pays. Starts with one of the five fixed prefixes."""
    if outcome == "SPONSORED_OK":
        tail = (
            _budget_sentence(f, "reserves")
            or f" This request reserves {pros(f.charge)} PROS of quota;"
            " the sponsor exposes no budget read."
        )
        return "Sponsored: the sponsor pays the gas." + tail
    if outcome == BY_SPONSOR:
        return (
            "Declined: the sponsor will not pay. If you send it anyway, you pay gas."
            + _budget_sentence(f, "would reserve")
        )
    if outcome == PRE_INCLUSION:
        return (
            "Rejected before inclusion: the node will refuse this transaction, so nothing is mined"
            " and nobody pays."
            + _budget_sentence(f, "would reserve")
        )
    if outcome == APP_REVERT:
        return (
            "App reverts: the sponsor approves, the call fails, and the reservation of"
            f" {pros(f.charge)} PROS is still consumed."
        )
    unknown = first_unknown(checks)
    what = unknown.detail if unknown else "a required read gave no answer"
    return f"Unknown: {what}. Nothing is signed or sent."


def report(f, outcome: str, checks: List[Check]) -> dict:
    return {"headline": headline(f, outcome, checks), "checks": [c.to_dict() for c in checks]}
