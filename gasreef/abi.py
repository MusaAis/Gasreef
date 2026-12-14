"""ABI helpers: willPay(PaymentContext) encoding and small decoders."""

from dataclasses import dataclass, field
from typing import List

from Crypto.Hash import keccak

WILLPAY_SIGNATURE = (
    "willPay((uint256,address,uint64,uint64,uint256,uint256,(address,uint256,bytes)[],bytes))"
)
WILLPAY_SELECTOR = "0x1e0cf379"
ALLOWANCE_OF_SELECTOR = "0xbfd2385e"  # allowanceOf(address) -> (remaining wei, period)


def keccak256(data: bytes) -> bytes:
    return keccak.new(digest_bits=256, data=data).digest()


def word(v: int) -> str:
    return format(v, "064x")


def addr_word(a: str) -> str:
    return "0" * 24 + a[2:].lower()


def parse_words(result) -> List[int]:
    if not result or result == "0x":
        return []
    h = result[2:]
    return [int(h[i : i + 64], 16) for i in range(0, len(h), 64)]


@dataclass
class Call:
    to: str
    value: int = 0
    data: bytes = b""


@dataclass
class PaymentContext:
    chain_id: int
    sender: str
    nonce: int
    gas: int
    max_fee_per_gas: int
    max_priority_fee_per_gas: int = 0
    calls: List[Call] = field(default_factory=list)
    payer_data: bytes = b""


def _bytes_tail(data: bytes) -> str:
    pad = (-len(data)) % 32
    return word(len(data)) + (data.hex() + "00" * pad if data else "")


def encode_will_pay(ctx: PaymentContext) -> str:
    elems = []
    for c in ctx.calls:
        elems.append(addr_word(c.to) + word(c.value) + word(0x60) + _bytes_tail(c.data))
    offsets, pos = [], 32 * len(elems)
    for e in elems:
        offsets.append(word(pos))
        pos += len(e) // 2
    calls_tail = word(len(elems)) + "".join(offsets) + "".join(elems)
    payer_tail = _bytes_tail(ctx.payer_data)
    head_len = 8 * 32
    head = (
        word(ctx.chain_id)
        + addr_word(ctx.sender)
        + word(ctx.nonce)
        + word(ctx.gas)
        + word(ctx.max_fee_per_gas)
        + word(ctx.max_priority_fee_per_gas)
        + word(head_len)
        + word(head_len + len(calls_tail) // 2)
    )
    return WILLPAY_SELECTOR + word(0x20) + head + calls_tail + payer_tail
