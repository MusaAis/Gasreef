import {approvalEvents} from "./events.js";
import {Outcome, classify} from "./decide.js";
import {SPONSORS} from "./networks.js";
import {RpcError} from "./rpc.js";

const VERIFIED = "VERIFIED";
const INFERRED = "INFERRED";
const UNOBSERVABLE = "UNOBSERVABLE";

function intHex(value) {
  return typeof value === "string" && value.startsWith("0x") ? BigInt(value) : null;
}

async function balanceAt(rpc, address, block) {
  try {
    return intHex(await rpc.call("eth_getBalance", [address, `0x${block.toString(16)}`]));
  } catch (error) {
    if (error instanceof RpcError) return null;
    throw error;
  }
}

async function sameBlockTraffic(rpc, block, hash, sender) {
  let value;
  try {
    value = await rpc.call("eth_getBlockByNumber", [`0x${block.toString(16)}`, true]);
  } catch (error) {
    if (error instanceof RpcError) return [false, `block ${block} could not be read to check for other transactions`];
    throw error;
  }
  const transactions = value?.transactions;
  if (!Array.isArray(transactions) || transactions.some(tx => !tx || typeof tx !== "object")) {
    return [false, `block ${block} did not list its transactions`];
  }
  for (const tx of transactions) {
    if (tx.hash?.toLowerCase() === hash.toLowerCase()) continue;
    if (tx.from?.toLowerCase() === sender.toLowerCase() ||
        tx.to?.toLowerCase() === sender.toLowerCase()) {
      return [false, `block ${block} holds another transaction from or to the sender`];
    }
  }
  return [true, ""];
}

async function inferSponsorPaid(rpc, hash, tx, receipt, block, before, after) {
  if (receipt.status !== "0x1" && receipt.status !== 1) return [null, "the call did not succeed"];
  const used = intHex(receipt.gasUsed);
  const price = intHex(receipt.effectiveGasPrice);
  if (!used || !price) return [null, "the fee is zero or unknown, so a fee paid by the sender would not show"];
  if (block === null || before === null || after === null) {
    return [null, "the sender's balance before or after the block could not be read"];
  }
  const value = intHex(tx.value) || 0;
  if (before - after > value) return [null, "the sender's balance fell by more than the call value"];
  const [clean, reason] = await sameBlockTraffic(rpc, block, hash, tx.from);
  if (!clean) return [null, reason];
  return [{
    outcome: Outcome.SPONSORED_OK,
    reasons: ["the call succeeded, no approval log was read, and the sender's balance fell by no more than the call value: the sponsor paid the gas (inferred from balances)"],
    quota_charge: 0n,
  }, ""];
}

function evidence(kind, verdict, events, receipt, sponsor, note) {
  const entry = (fact, conclusion, label, basis) => ({fact, conclusion, label, basis});
  const outcome = verdict.outcome;
  if (kind === "no_receipt") {
    return [entry("outcome", outcome, UNOBSERVABLE, "the transaction has no receipt yet")];
  }
  if (kind === "ordinary") {
    const basis = "the receipt type is not 0x53, so no sponsor is involved";
    return [entry("outcome", outcome, VERIFIED, basis), entry("payer", "sender", VERIFIED, basis)];
  }
  if (kind === "approval_log") {
    const basis = "the sponsor's approval log is in the receipt";
    const first = events[0];
    const quota = first.kind === "TargetedSponsored"
      ? entry("quota_charge", "unknown", UNOBSERVABLE, "the TargetedSponsored log carries no quota amount")
      : entry("quota_charge", `${first.charged} wei`, VERIFIED, `the ${first.kind} log in the receipt states the amount`);
    return [
      entry("outcome", outcome, VERIFIED, basis),
      entry("payer", "sponsor", VERIFIED, basis),
      quota,
    ];
  }
  if (kind === "sender_fee") {
    const basis = "no approval log, and the sender's balance fell by exactly gas used x gas price";
    const known = (sponsor || receipt?.payer || "").toLowerCase();
    const knownSponsors = new Set(Object.values(SPONSORS).map(address => address.toLowerCase()));
    const quota = knownSponsors.has(known)
      ? entry("quota_charge", "none", INFERRED, "this sponsor logs every approval and the receipt holds none")
      : entry("quota_charge", "unknown", UNOBSERVABLE, "this sponsor's approval logs are not known, so a charge cannot be seen");
    return [entry("outcome", outcome, VERIFIED, basis), entry("payer", "sender", VERIFIED, basis), quota];
  }
  if (kind === "inferred_sponsor") {
    const basis = "the call succeeded and the sender's balance fell by no more than the call value; no other transaction in the block touches the sender";
    return [
      entry("outcome", outcome, INFERRED, basis),
      entry("payer", "sponsor", INFERRED, basis),
      entry("quota_charge", "unknown", UNOBSERVABLE, "this sponsor emits no approval log that Gasreef reads"),
    ];
  }
  const basis = `no approval log, and the sender's balance change does not show who paid${note ? ` (${note})` : ""}`;
  return [
    entry("outcome", outcome, UNOBSERVABLE, basis),
    entry("payer", "unknown", UNOBSERVABLE, basis),
    entry("quota_charge", "unknown", UNOBSERVABLE, "without an approval log a quota charge cannot be read from chain data"),
  ];
}

export async function explainTransaction(rpc, hash, sponsor = null) {
  const tx = await rpc.call("eth_getTransactionByHash", [hash]);
  if (!tx) return {hash, error: "transaction not found"};
  let receipt = await rpc.call("eth_getTransactionReceipt", [hash]);
  if (receipt && (receipt.type ?? null) === null && (tx.type ?? null) !== null) {
    receipt = {...receipt, type: tx.type};
  }
  const events = receipt ? approvalEvents(receipt, sponsor || undefined) : [];
  const blockValue = receipt ? intHex(receipt.blockNumber) : null;
  const block = blockValue === null ? null : Number(blockValue);
  let before = null;
  let after = null;
  let delta = null;
  if (block) {
    before = await balanceAt(rpc, tx.from, block - 1);
    after = await balanceAt(rpc, tx.from, block);
    if (before !== null && after !== null) delta = after - before;
  }
  let verdict = classify({receipt, approval_events: events, sender_delta_wei: delta}, sponsor);
  let kind;
  let note = "";
  if (!receipt) kind = "no_receipt";
  else if ((receipt.type ?? null) === null) {
    kind = "unresolved";
    note = "the receipt carries no transaction type";
  } else if (receipt.type !== "0x53") kind = "ordinary";
  else if (events.length) kind = "approval_log";
  else if (verdict.outcome === Outcome.REJECTED_INCLUDED) kind = "sender_fee";
  else {
    const [inferred, why] = await inferSponsorPaid(rpc, hash, tx, receipt, block, before, after);
    if (inferred) {
      verdict = inferred;
      kind = "inferred_sponsor";
    } else {
      kind = "unresolved";
      note = why;
    }
  }
  const result = {
    hash,
    type: tx.type,
    from: tx.from,
    verdict,
    evidence: evidence(kind, verdict, events, receipt, sponsor, note),
  };
  if (!receipt) return result;
  const gasUsed = intHex(receipt.gasUsed);
  const effectiveGasPrice = intHex(receipt.effectiveGasPrice);
  Object.assign(result, {
    status: receipt.status,
    payer: receipt.payer,
    gas_limit: intHex(tx.gas),
    gas_used: gasUsed,
    effective_gas_price: effectiveGasPrice,
    fee_wei: gasUsed !== null && effectiveGasPrice !== null ? gasUsed * effectiveGasPrice : null,
    quota: events[0] || null,
  });
  if (events.length && tx.gas && tx.maxFeePerGas) {
    const limit = intHex(tx.gas);
    const maxFee = intHex(tx.maxFeePerGas);
    if (limit !== null && maxFee !== null && events[0].charged !== null) {
      result.charge_equals_gas_limit_x_max_fee = events[0].charged === limit * maxFee;
    }
  }
  if (block) {
    Object.assign(result, {
      sender_balance_before: before,
      sender_balance_after: after,
      sender_delta_wei: delta,
    });
  }
  return result;
}
