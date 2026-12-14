"""Sponsor event decoding."""

from typing import Optional

from .abi import keccak256

SPONSORED_TOPIC = "0x" + keccak256(b"Sponsored(address,uint32,uint64,uint256,uint256)").hex()


def decode_sponsored(log: dict) -> dict:
    """Sponsored(address indexed account, uint32 indexed period,
    uint64 nonce, uint256 amount, uint256 remaining)."""
    d = log["data"][2:]
    w = [int(d[i : i + 64], 16) for i in range(0, len(d), 64)]
    return {
        "sponsor": log["address"],
        "account": "0x" + log["topics"][1][-40:],
        "period": int(log["topics"][2], 16),
        "nonce": w[0],
        "charged": w[1],
        "remaining": w[2],
    }


def sponsored_events(receipt: dict) -> list:
    return [
        decode_sponsored(lg)
        for lg in receipt.get("logs", [])
        if lg["topics"] and lg["topics"][0] == SPONSORED_TOPIC
    ]


QUOTA_RESERVED_TOPIC = "0x" + keccak256(b"QuotaReserved(address,uint64,uint256,uint256)").hex()
# Topic of the TargetedSponsor's approval log, taken from the organizers' verified topic list.
TARGETED_SPONSORED_TOPIC = "0xb0cea34ae7776e233b4853d167b84e1b3c2cf280c406f3686b704fe85a9cf47b"


def approval_events(receipt: dict, sponsor: Optional[str] = None) -> list:
    """Approval logs in this receipt that were emitted by the sponsor.

    Without `sponsor`, the receipt's requested payer is used,
    so another contract cannot fake an approval.
    """
    out = []
    want = (sponsor or receipt.get("payer") or "").lower()
    for lg in receipt.get("logs", []) or []:
        if want and (lg.get("address") or "").lower() != want:
            continue
        t0 = (lg["topics"][0] if lg.get("topics") else "").lower()
        if t0 == SPONSORED_TOPIC:
            e = decode_sponsored(lg)
            e["kind"] = "Sponsored"
            out.append(e)
        elif t0 == QUOTA_RESERVED_TOPIC:
            d = lg["data"][2:]
            w = [int(d[i : i + 64], 16) for i in range(0, len(d), 64)]
            out.append(
                {
                    "kind": "QuotaReserved",
                    "sponsor": lg["address"],
                    "account": "0x" + lg["topics"][1][-40:],
                    "nonce": int(lg["topics"][2], 16),
                    "charged": w[0],
                    "remaining": w[1],
                }
            )
        elif t0 == TARGETED_SPONSORED_TOPIC:
            out.append(
                {
                    "kind": "TargetedSponsored",
                    "sponsor": lg["address"],
                    "account": "0x" + lg["topics"][1][-40:],
                    "charged": 0,
                    "remaining": None,
                }
            )
    return out
