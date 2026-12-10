"""Sponsor event decoding."""
from .abi import keccak256

SPONSORED_TOPIC = "0x" + keccak256(b"Sponsored(address,uint32,uint64,uint256,uint256)").hex()


def decode_sponsored(log: dict) -> dict:
    """Sponsored(address indexed account, uint32 indexed period, uint64 nonce, uint256 amount, uint256 remaining)."""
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
    return [decode_sponsored(lg) for lg in receipt.get("logs", []) if lg["topics"] and lg["topics"][0] == SPONSORED_TOPIC]
