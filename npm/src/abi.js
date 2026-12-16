import {SELECTORS} from "./networks.js";

export const WILLPAY_SELECTOR = SELECTORS.will_pay;
export const ALLOWANCE_OF_SELECTOR = SELECTORS.allowance_of;

const WORD_BYTES = 32;

export function word(value) {
  const n = typeof value === "bigint" ? value : BigInt(value);
  if (n < 0n) throw new RangeError("ABI words cannot be negative");
  return n.toString(16).padStart(64, "0");
}

export function addrWord(address) {
  if (!/^0x[0-9a-fA-F]{40}$/.test(address)) throw new TypeError("invalid address");
  return address.slice(2).toLowerCase().padStart(64, "0");
}

export function parseWords(result) {
  if (typeof result !== "string" || result === "0x") return [];
  if (!/^0x(?:[0-9a-fA-F]{64})+$/.test(result)) return [];
  const out = [];
  for (let i = 2; i < result.length; i += 64) out.push(BigInt(`0x${result.slice(i, i + 64)}`));
  return out;
}

function bytesTail(bytes) {
  const hex = bytes.replace(/^0x/, "");
  const pad = (64 - hex.length % 64) % 64;
  return word(hex.length / 2) + hex + "0".repeat(pad);
}

function bytesHex(bytes) {
  return "0x" + Array.from(bytes || [], b => b.toString(16).padStart(2, "0")).join("");
}

export function encodeWillPay(ctx) {
  const chainId = ctx.chain_id ?? ctx.chainId;
  const maxFeePerGas = ctx.max_fee_per_gas ?? ctx.maxFeePerGas;
  const maxPriorityFeePerGas = ctx.max_priority_fee_per_gas ?? ctx.maxPriorityFeePerGas ?? 0;
  const payerData = ctx.payer_data ?? ctx.payerData ?? new Uint8Array();
  const calls = ctx.calls || [];
  const elems = calls.map(call =>
    addrWord(call.to) + word(call.value) + word(96) + bytesTail(bytesHex(call.data)),
  );
  const offsets = [];
  let pos = WORD_BYTES * elems.length;
  for (const item of elems) {
    offsets.push(word(pos));
    pos += item.length / 2;
  }
  const callsTail = word(calls.length) + offsets.join("") + elems.join("");
  const payerTail = bytesTail(bytesHex(payerData));
  const headLen = 8 * WORD_BYTES;
  const head = [
    word(chainId),
    addrWord(ctx.sender),
    word(ctx.nonce),
    word(ctx.gas),
    word(maxFeePerGas),
    word(maxPriorityFeePerGas),
    word(headLen),
    word(headLen + callsTail.length / 2),
  ].join("");
  return WILLPAY_SELECTOR + word(32) + head + callsTail + payerTail;
}
