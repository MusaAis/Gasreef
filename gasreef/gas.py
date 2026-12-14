"""Gas used by sponsored transactions measured on Atlantic, and the gas-limit advice from it.

The sponsor reserves gas limit x maxFeePerGas of quota whether or not the gas is used, so a
limit close
to the real need wastes less. Every number below is a gasUsed read from a receipt; `gasreef gas`
re-reads each receipt from the chain and compares.
"""

import math
from typing import Dict, List, Optional, Tuple

from .networks import CHALLENGE_SPONSOR, CORE_SPONSOR, WARMUP_SPONSOR

MARGIN = 1.2
FALLBACK_GAS = 60_000  # used when a sponsor has no measurements

# sponsor address (lower case) -> (description, [(transaction hash, gas used)])
MEASURED: Dict[str, Tuple[str, List[Tuple[str, int]]]] = {
    WARMUP_SPONSOR.lower(): (
        "FaucetSponsor, self-send",
        [
            ("0xc6468be6db73b359786de9a11a3c879127bb4c69739dd06dc5e7d65098d8ffff", 58730),
            ("0x80afe95811db142d76035318406ef190a281d78d3199a862b338071b256795bd", 41995),
            ("0x00c363bafe0fec329f0fec4ca2e9b040af55e39251a97278c690bfc0f9fd0824", 41995),
            ("0xd0277526f9b504007839d4ffe487696adf3ffc4a9fef6389f3a8893bc9e61d2e", 41995),
        ],
    ),
    CORE_SPONSOR.lower(): (
        "TargetedSponsor, reference app run(1)",
        [
            ("0x3cebffcb1df0f09f2f558236f5a5b92282c7347d072c98e69098778cd2b92855", 36575),
        ],
    ),
    CHALLENGE_SPONSOR.lower(): (
        "ChallengeSponsor, reference app run(1) and run(0)",
        [
            ("0x58702c67f84cc78e14590c79c788cefc0acf2e5956a5f4b6337217fa545ac06d", 34266),
            ("0x15143c4bce7b569e83bd0bf05329555e3d49f72ebffe5bb96424a41a698319ff", 34233),
        ],
    ),
}


def measured_max(sponsor: str) -> Optional[int]:
    row = MEASURED.get(sponsor.lower())
    return max(g for _, g in row[1]) if row else None


def recommend_gas(baseline: int, margin: float = MARGIN, cap: Optional[int] = None) -> int:
    g = math.ceil(baseline * margin)
    return min(g, cap) if cap else g


def advise(
    sponsor: str, estimate: Optional[int], margin: float = MARGIN, cap: Optional[int] = None
) -> dict:
    """Gas limit = margin x the larger of the node estimate and the highest measured gas.

    eth_estimateGas can under-report sponsored calls, so it never lowers the baseline below a
    measurement.
    """
    measured = measured_max(sponsor)
    baseline = max(estimate or 0, measured or FALLBACK_GAS)
    return {
        "estimate": estimate,
        "measured": measured,
        "baseline": baseline,
        "gas_limit": recommend_gas(baseline, margin, cap),
    }


def verify_samples(
    rpc, samples: List[Tuple[str, int]]
) -> List[Tuple[str, int, Optional[int], str]]:
    out: List[Tuple[str, int, Optional[int], str]] = []
    for h, want in samples:
        rc = rpc.call("eth_getTransactionReceipt", [h])
        if not rc:
            out.append((h, want, None, "SKIP"))
            continue
        got = int(rc["gasUsed"], 16)
        out.append((h, want, got, "PASS" if got == want and rc.get("type") == "0x53" else "FAIL"))
    return out
