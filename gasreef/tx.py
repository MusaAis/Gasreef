"""Native sponsored transaction (type 0x53): build, sign, encode and verify.

Signing payload:  0x53 || rlp([chainId, nonce, maxPriorityFeePerGas, maxFeePerGas,
                  gas, to, value, data, accessList, payer, payerData])
Raw transaction: 0x53 || rlp(fields + [yParity, r, s])
"""

from dataclasses import dataclass
from typing import Optional

import rlp
from eth_keys import keys

from .abi import keccak256

TX_TYPE = 0x53


def _int(v: int) -> bytes:
    return b"" if v == 0 else v.to_bytes((v.bit_length() + 7) // 8, "big")


def _addr(a: str) -> bytes:
    return bytes.fromhex(a[2:])


@dataclass
class SponsoredTx:
    chain_id: int
    nonce: int
    max_priority_fee_per_gas: int
    max_fee_per_gas: int
    gas: int
    to: str
    value: int
    data: bytes
    payer: str
    payer_data: bytes = b""

    def fields(self):
        return [
            _int(self.chain_id),
            _int(self.nonce),
            _int(self.max_priority_fee_per_gas),
            _int(self.max_fee_per_gas),
            _int(self.gas),
            _addr(self.to),
            _int(self.value),
            self.data,
            [],
            _addr(self.payer),
            self.payer_data,
        ]

    def signing_hash(self) -> bytes:
        return keccak256(bytes([TX_TYPE]) + rlp.encode(self.fields()))


@dataclass
class SignedTx:
    tx: SponsoredTx
    raw: bytes
    hash: str
    sender: str


def sign(tx: SponsoredTx, private_key_hex: str) -> SignedTx:
    pk = keys.PrivateKey(bytes.fromhex(private_key_hex.removeprefix("0x")))
    sig = pk.sign_msg_hash(tx.signing_hash())
    raw = bytes([TX_TYPE]) + rlp.encode(tx.fields() + [_int(sig.v), _int(sig.r), _int(sig.s)])
    return SignedTx(tx, raw, "0x" + keccak256(raw).hex(), pk.public_key.to_checksum_address())


def _h(v: str) -> int:
    return int(v, 16)


def from_rpc(j: dict) -> SponsoredTx:
    """Build a SponsoredTx from an eth_getTransactionByHash result."""
    return SponsoredTx(
        chain_id=_h(j["chainId"]),
        nonce=_h(j["nonce"]),
        max_priority_fee_per_gas=_h(j["maxPriorityFeePerGas"]),
        max_fee_per_gas=_h(j["maxFeePerGas"]),
        gas=_h(j["gas"]),
        to=j["to"],
        value=_h(j["value"]),
        data=bytes.fromhex(j["input"][2:]),
        payer=j["payer"],
        payer_data=bytes.fromhex(j["payerData"][2:]),
    )


def rpc_hash(j: dict) -> str:
    """Recompute the transaction hash from an RPC transaction object."""
    t = from_rpc(j)
    raw = bytes([TX_TYPE]) + rlp.encode(
        t.fields() + [_int(_h(j["v"])), _int(_h(j["r"])), _int(_h(j["s"]))]
    )
    return "0x" + keccak256(raw).hex()


def rpc_sender(j: dict) -> Optional[str]:
    """Recover the signer of an RPC transaction object."""
    t = from_rpc(j)
    sig = keys.Signature(vrs=(_h(j["v"]), _h(j["r"]), _h(j["s"])))
    return sig.recover_public_key_from_msg_hash(t.signing_hash()).to_checksum_address()
