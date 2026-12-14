"""Guarded send: run preflight, sign only when it predicts SPONSORED_OK, and broadcast at most once.

There is no force option. A timeout or a lost reply returns the hash with state "unconfirmed"; the
transaction is never sent a second time.
"""

from dataclasses import asdict, dataclass, field
from typing import List, Optional

from .abi import Call
from .decide import Outcome, classify, matches
from .explain import explain
from .networks import CHAIN_ID
from .preflight import build_context, preflight, resolve_nonce
from .rpc import Rpc, RpcError
from .runner import address_of, submit, wait_for_receipt
from .sizer import size
from .tx import SponsoredTx, sign

REFUSED = "refused"  # preflight did not predict SPONSORED_OK; nothing was signed or sent
NODE_REFUSED = "node_refused"  # the node refused the transaction before inclusion
UNCONFIRMED = "unconfirmed"  # broadcast, but no receipt could be read; do not resend
CONFIRMED = "confirmed"  # a receipt was read and explained


@dataclass
class GuardedResult:
    """The outcome of one `guarded_send` call.

    sent: True when a transaction was broadcast and the node did not refuse it.
    hash: the transaction hash; None when nothing was signed. Set also when the node refused it.
    state: refused, node_refused, unconfirmed or confirmed.
    predicted: the preflight outcome class.
    observed: the outcome class read from the chain; None until a receipt is read.
    matched: whether the prediction agrees with the observation; None without an observation.
    reasons: why preflight refused, or what the observation shows.
    quota_charge: wei of sponsor quota consumed; 0 when nothing was sent, None when unreadable.
    headline: one sentence that says who pays, from the preflight checklist.
    checks: the preflight checklist, one dict per check (id, status, detail, fix).
    nonce: the nonce that was checked and signed; None when nothing was checked.
    """

    sent: bool
    hash: Optional[str]
    state: str
    predicted: Outcome
    observed: Optional[Outcome]
    matched: Optional[bool]
    reasons: List[str] = field(default_factory=list)
    quota_charge: Optional[int] = None
    headline: Optional[str] = None
    checks: List[dict] = field(default_factory=list)
    nonce: Optional[int] = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["predicted"] = self.predicted.value
        d["observed"] = self.observed.value if self.observed else None
        return d


def _sender(private_key: str) -> str:
    try:
        return address_of(private_key)
    except Exception:  # the message of a key parser can echo parts of its input
        raise ValueError("invalid private key: expected 32 bytes as hex") from None


def guarded_send(
    rpc: Rpc,
    private_key: str,
    sponsor: str,
    call: Call,
    *,
    gas: Optional[int] = None,
    max_fee: Optional[int] = None,
    wait_seconds: int = 90,
    payer_data: Optional[bytes] = None,
    nonce: Optional[int] = None,
) -> GuardedResult:
    """Send `call` through `sponsor` only if preflight predicts SPONSORED_OK.

    A gas limit or fee cap left as None is filled from `size`. The nonce used is max(`nonce`,
    the node's next nonce, counting unmined transactions). `payer_data` goes to sizing, both
    simulations and the
    signature. Any unknown read or simulation refuses the send. The key is used to sign and is never
    stored, printed or returned.
    """
    sender = _sender(private_key)
    used, _, _ = resolve_nonce(rpc, sender, nonce)
    if gas is None or max_fee is None:
        given = {k: v for k, v in (("gas", gas), ("max_fee", max_fee)) if v is not None}
        sized = size(rpc, sender, sponsor, call, nonce=used, payer_data=payer_data, **given)
        gas = sized.tried_gas_limit if gas is None else gas
        max_fee = sized.tried_max_fee if max_fee is None else max_fee

    ctx = build_context(sender, used, gas, max_fee, [call], payer_data=payer_data or b"")
    checked = preflight(
        rpc, ctx, sponsor, payer_data=payer_data, nonce=nonce
    )  # the caller's nonce: a lower one is reported
    verdict, ctx = checked["verdict"], checked["ctx"]
    predicted = verdict.outcome
    shown = {"headline": checked["headline"], "checks": checked["checks"], "nonce": ctx.nonce}
    if predicted != Outcome.SPONSORED_OK:
        return GuardedResult(
            False, None, REFUSED, predicted, None, None, list(verdict.reasons), 0, **shown
        )

    signed = sign(
        SponsoredTx(
            CHAIN_ID,
            ctx.nonce,
            0,
            max_fee,
            gas,
            call.to,
            call.value,
            call.data,
            sponsor,
            ctx.payer_data,
        ),
        private_key,
    )
    err = submit(rpc, signed)
    if err:
        seen = classify({"send_error": err})
        return GuardedResult(
            False,
            signed.hash,
            NODE_REFUSED,
            predicted,
            seen.outcome,
            matches(predicted, seen.outcome),
            list(seen.reasons),
            0,
            **shown,
        )

    unconfirmed = GuardedResult(
        True,
        signed.hash,
        UNCONFIRMED,
        predicted,
        None,
        None,
        [
            "no confirmed receipt yet: do not resend, and check later with: gasreef explain"
            f" {signed.hash} --sponsor {sponsor}"
        ],
        None,
        **shown,
    )
    if wait_for_receipt(rpc, signed.hash, wait_seconds) is None:
        return unconfirmed
    try:
        out = explain(rpc, signed.hash, sponsor)
    except RpcError:
        return unconfirmed
    done = out.get("verdict")
    if done is None or "status" not in out:
        return unconfirmed
    charge = None if done.outcome == Outcome.UNKNOWN else done.quota_charge  # unknown stays unknown
    return GuardedResult(
        True,
        signed.hash,
        CONFIRMED,
        predicted,
        done.outcome,
        matches(predicted, done.outcome),
        list(done.reasons),
        charge,
        **shown,
    )
