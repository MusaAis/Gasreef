// Mirrors gasreef/decide.py::classify, events.py and explain.py.
export const TOPICS = {
  Sponsored: "0x7aeb3a6fc5527c1e9210b99d13a68b8456610b8d2d24aa64cf8ae060a911f372",
  QuotaReserved: "0x4efe7c07b1c032b2c32c584cfba83ea44201aebdfc312825258a9961cceba599",
  TargetedSponsored: "0xb0cea34ae7776e233b4853d167b84e1b3c2cf280c406f3686b704fe85a9cf47b",
};
const v = (outcome, reason, charge = 0n) => ({ outcome, reason, charge });

export function approvals(rc, sponsor) {
  const want = (sponsor || rc.payer || "").toLowerCase();
  const out = [];
  for (const lg of rc.logs || []) {
    if (want && (lg.address || "").toLowerCase() !== want) continue;
    const t = (lg.topics?.[0] || "").toLowerCase();
    const w = i => BigInt("0x" + lg.data.slice(2 + i * 64, 66 + i * 64));
    if (t === TOPICS.Sponsored) out.push({ charged: w(1) });
    else if (t === TOPICS.QuotaReserved) out.push({ charged: w(0) });
    else if (t === TOPICS.TargetedSponsored) out.push({ charged: 0n });
  }
  return out;
}

export function classify(rc, events, delta) {
  if (!rc) return v("UNKNOWN", "No receipt yet.");
  if (rc.type !== "0x53")
    return v("NOT_SPONSORED", "Ordinary transaction. The sender pays its own gas.");
  const ok = rc.status === "0x1" || rc.status === 1;
  if (events.length) {
    const c = events[0].charged;
    return ok
      ? v("SPONSORED_OK", "The sponsor logged an approval and the call succeeded.", c)
      : v("APP_REVERT_QUOTA_BURNED", "The call failed after approval. The quota stays spent.", c);
  }
  const { gasUsed: g, effectiveGasPrice: p } = rc;
  if (delta !== null && g && p) {
    const fee = BigInt(g) * BigInt(p);
    if (fee && delta === -fee)
      return v("REJECTED_INCLUDED", "No approval log, and the sender's balance fell by the fee.");
  }
  return v("UNKNOWN", "No approval log, and the balance change does not show who paid.");
}

export const payer = o =>
  o === "SPONSORED_OK" || o === "APP_REVERT_QUOTA_BURNED" ? "sponsor"
  : o === "REJECTED_INCLUDED" || o === "NOT_SPONSORED" ? "sender" : null;

export async function explain(call, hash) {
  const tx = await call("eth_getTransactionByHash", [hash]);
  if (!tx) throw new Error("Transaction not found on this network.");
  const rc = await call("eth_getTransactionReceipt", [hash]);
  const events = rc ? approvals(rc) : [];
  let before = null, after = null;
  const block = rc?.blockNumber ? BigInt(rc.blockNumber) : 0n;
  if (block) {
    const bal = b => call("eth_getBalance", [tx.from, "0x" + b.toString(16)])
      .then(BigInt, () => null);
    before = await bal(block - 1n);
    after = await bal(block);
  }
  const delta = before === null || after === null ? null : after - before;
  const gas = rc?.gasUsed ? BigInt(rc.gasUsed) : null;
  const price = rc?.effectiveGasPrice ? BigInt(rc.effectiveGasPrice) : null;
  return { ...classify(rc, events, delta), before, after, gas,
    fee: gas !== null && price !== null ? gas * price : null };
}
