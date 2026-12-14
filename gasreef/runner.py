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
    return keys.PrivateKey(
        bytes.fromhex(private_key_hex.removeprefix("0x"))
    ).public_key.to_checksum_address()


def snapshot(rpc: Rpc, sponsor: str, accounts: Dict[str, str]) -> dict:
    """Balances, nonces and ChallengeSponsor budgets for the labelled accounts, at one block."""
    block = int(rpc.call("eth_blockNumber"), 16)
    snap: dict = {"block": block, "balances": {}, "nonces": {}, "budgets": {}}
    for label, addr in accounts.items():
        snap["balances"][label] = int(rpc.call("eth_getBalance", [addr, hex(block)]), 16)
        snap["nonces"][label] = int(rpc.call("eth_getTransactionCount", [addr, hex(block)]), 16)
        snap["budgets"][label] = remaining_budget(rpc, sponsor, addr, hex(block))
    return snap


def submit(rpc: Rpc, signed) -> Optional[dict]:
    """Broadcast a signed transaction. Returns an error only when the node clearly refused it."""
    try:
        rpc.call("eth_sendRawTransaction", ["0x" + signed.raw.hex()])
    except RpcError as e:
        if e.maybe_delivered or e.is_duplicate:
            return None
        try:
            if rpc.call("eth_getTransactionByHash", [signed.hash]):
                return None
        except RpcError:
            pass
        return {"code": e.code, "errcode": e.errcode, "errname": e.errname, "message": e.message}
    return None


def wait_for_receipt(rpc: Rpc, tx_hash: str, wait_seconds: int = 90) -> Optional[dict]:
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        time.sleep(1.5)
        try:
            rc = rpc.call("eth_getTransactionReceipt", [tx_hash])
        except RpcError:
            continue
        if rc:
            return rc
    return None


def send_sponsored(
    rpc: Rpc,
    private_key: str,
    sponsor: str,
    call: Call,
    gas: int,
    max_fee: int,
    payer_data: bytes = b"",
    wait_seconds: int = 90,
    *,
    nonce: Optional[int] = None,
) -> dict:
    """Sign and broadcast one transaction. The nonce is max(nonce, the node's next nonce, counting
    unmined transactions). A failed nonce read raises RpcError before anything is signed."""
    sender = address_of(private_key)
    nonce = max(nonce or 0, int(rpc.call("eth_getTransactionCount", [sender, "pending"]), 16))
    tx = SponsoredTx(
        CHAIN_ID, nonce, 0, max_fee, gas, call.to, call.value, call.data, sponsor, payer_data
    )
    signed = sign(tx, private_key)
    out: dict = {
        "hash": signed.hash,
        "nonce": nonce,
        "send_error": None,
        "timeout": False,
        "receipt": None,
    }
    out["send_error"] = submit(rpc, signed)
    if out["send_error"]:
        return out
    out["receipt"] = wait_for_receipt(rpc, signed.hash, wait_seconds)
    out["timeout"] = out["receipt"] is None
    return out
