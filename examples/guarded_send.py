"""Send one sponsored self-send, only if preflight predicts SPONSORED_OK.

Usage: GASREEF_KEY=0x... python examples/guarded_send.py
"""

import os
import sys

from gasreef import Call, Rpc, guarded_send
from gasreef.networks import PUBLIC_RPC, SPONSORS
from gasreef.runner import address_of

key = os.environ.get("GASREEF_KEY")
if not key:
    sys.exit("set GASREEF_KEY to a funded test key")

rpc = Rpc(PUBLIC_RPC)
call = Call(address_of(key), 0, b"")  # a self-send through the permissionless sponsor
result = guarded_send(rpc, key, SPONSORS["warmup"], call)

print(f"state: {result.state}   sent: {result.sent}   hash: {result.hash}")
print(
    f"predicted: {result.predicted.value}   observed: {result.observed and result.observed.value}"
)
for reason in result.reasons:
    print(f"  - {reason}")
if result.state == "unconfirmed":
    print("do not resend; check later with: gasreef explain", result.hash)
