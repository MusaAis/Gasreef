"""Send one sponsored transaction and wait for its receipt; take account/budget snapshots."""
import time
from typing import Dict, Optional

from eth_keys import keys

from .abi import Call
from .challenge import remaining_budget
from .networks import CHAIN_ID
from .rpc import Rpc, RpcError
from .tx import SponsoredTx, sign


def address_of(private_key_hex: str) -> str:
    return keys.PrivateKey(bytes.fromhex(private_key_hex.removeprefix("0x"))).public_key.to_checksum_address()


def snapshot(rpc: Rpc, sponsor: str, accounts: Dict[str, str]) -> dict:
    """Balances, nonces and ChallengeSponsor budgets for the labelled accounts, at one block."""
    block = int(rpc.call("eth_blockNumber"), 16)
    snap = {"block": block, "balances": {}, "nonces": {}, "budgets": {}}
    for label, addr in accounts.items():
        snap["balances"][label] = int(rpc.call("eth_getBalance", [addr, hex(block)]), 16)
        snap["nonces"][label] = int(rpc.call("eth_getTransactionCount", [addr, hex(block)]), 16)
        snap["budgets"][label] = remaining_budget(rpc, sponsor, addr, hex(block))
    return snap


def send_sponsored(rpc: Rpc, private_key: str, sponsor: str, call: Call, gas: int, max_fee: int, payer_data: bytes = b"", wait_seconds: int = 90) -> dict:
    sender = address_of(private_key)
    nonce = int(rpc.call("eth_getTransactionCount", [sender, "latest"]), 16)
    tx = SponsoredTx(CHAIN_ID, nonce, 0, max_fee, gas, call.to, call.value, call.data, sponsor, payer_data)
    signed = sign(tx, private_key)
    out: dict = {"hash": signed.hash, "nonce": nonce, "send_error": None, "timeout": False, "receipt": None}
    try:
        rpc.call("eth_sendRawTransaction", ["0x" + signed.raw.hex()])
    except RpcError as e:
        out["send_error"] = {"code": e.code, "errcode": e.errcode, "errname": e.errname, "message": e.message}
        return out
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        time.sleep(1.5)
        rc = rpc.call("eth_getTransactionReceipt", [signed.hash])
        if rc:
            out["receipt"] = rc
            return out
    out["timeout"] = True
    return out
