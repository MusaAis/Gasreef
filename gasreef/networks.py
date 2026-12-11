"""Pharos Atlantic Testnet constants.

Sources: chain ID, RPC and explorer come from the challenge resources table;
the sponsor addresses come from the same table; the reference application is
the target allowlisted by the TargetedSponsor (SponsoredTargetSet event).
"""

CHAIN_ID = 688689
PUBLIC_RPC = "https://atlantic.dplabs-internal.com"
EXPLORER = "https://atlantic.pharosscan.xyz"

WARMUP_SPONSOR = "0x0873E89858D3B08da1B7Bd63a8846a12FfdB1356"  # FaucetSponsor, permissionless
CORE_SPONSOR = "0x78e4F60a08118F57b63f063bAC296cC38a4adA66"  # TargetedSponsor
REGISTRY = "0x6971878d08a820dcd2ac83a879752788ade4f6c5"
REFERENCE_APP = "0x8c8bd92385a2945b1c9dc3e6e33b4b24e09c0983"

CHALLENGE_SPONSOR = "0xfa219F1493D5ee63cEbC266327E40F0A299D431B"  # Step 2 quota exercises (A/B have budgets, C none)

SPONSORS = {"warmup": WARMUP_SPONSOR, "core": CORE_SPONSOR, "challenge": CHALLENGE_SPONSOR}

# Reference application: run(uint256) succeeds for positive values and reverts for 0.
APP_RUN_SELECTOR = "0xa444f5e9"
