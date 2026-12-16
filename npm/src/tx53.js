function hexBytes(hex) {
  const text = hex.startsWith("0x") ? hex.slice(2) : hex;
  return Uint8Array.from(text.match(/.{2}/g)?.map(v => parseInt(v, 16)) || []);
}

function bytesHex(bytes) {
  return "0x" + Array.from(bytes, b => b.toString(16).padStart(2, "0")).join("");
}

function intBytes(value) {
  let n = typeof value === "bigint" ? value : BigInt(value);
  if (n === 0n) return new Uint8Array();
  const text = n.toString(16).padStart(n.toString(16).length % 2 ? n.toString(16).length + 1 : n.toString(16).length, "0");
  return hexBytes(text);
}

export function txFields(tx) {
  return [
    intBytes(BigInt(tx.chainId)),
    intBytes(BigInt(tx.nonce)),
    intBytes(BigInt(tx.maxPriorityFeePerGas)),
    intBytes(BigInt(tx.maxFeePerGas)),
    intBytes(BigInt(tx.gas)),
    hexBytes(tx.to),
    intBytes(BigInt(tx.value)),
    hexBytes(tx.input || "0x"),
    [],
    hexBytes(tx.payer),
    hexBytes(tx.payerData || "0x"),
  ];
}

export async function signingHash(tx) {
  const { keccak_256 } = await import("@noble/hashes/sha3.js");
  const { encode } = await import("./rlp.js");
  const payload = new Uint8Array([0x53, ...encode(txFields(tx))]);
  return keccak_256(payload);
}

export async function recomputeHash(tx) {
  const { keccak_256 } = await import("@noble/hashes/sha3.js");
  const { encode } = await import("./rlp.js");
  const fields = txFields(tx).concat([
    intBytes(BigInt(tx.v)),
    intBytes(BigInt(tx.r)),
    intBytes(BigInt(tx.s)),
  ]);
  const raw = new Uint8Array([0x53, ...encode(fields)]);
  return bytesHex(keccak_256(raw));
}

export async function recoverSigner(tx) {
  const { secp256k1 } = await import("@noble/curves/secp256k1.js");
  const hash = await signingHash(tx);
  const signature = new Uint8Array(64);
  const r = intBytes(BigInt(tx.r));
  const s = intBytes(BigInt(tx.s));
  signature.set(r, 32 - r.length);
  signature.set(s, 64 - s.length);
  const v = Number(BigInt(tx.v));
  const recovery = v === 0 || v === 1 ? v : v - 27;
  const recoveredSignature = new Uint8Array(65);
  recoveredSignature[0] = recovery;
  recoveredSignature.set(signature, 1);
  const pub = secp256k1.Signature
    .fromBytes(recoveredSignature, "recovered")
    .recoverPublicKey(hash)
    .toBytes(false)
    .slice(1);
  const { keccak_256 } = await import("@noble/hashes/sha3.js");
  const address = keccak_256(pub).slice(-20);
  const hex = Array.from(address, b => b.toString(16).padStart(2, "0")).join("");
  // EIP-55 checksum casing, as the Python package prints it.
  const digest = keccak_256(new TextEncoder().encode(hex));
  return "0x" + [...hex].map((c, i) =>
    ((digest[i >> 1] >> (i % 2 ? 0 : 4)) & 15) >= 8 ? c.toUpperCase() : c).join("");
}
