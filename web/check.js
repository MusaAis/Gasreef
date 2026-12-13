// Mirrors abi.py encoding, preflight.py facts and decide.py::predict for ChallengeSponsor.
export const SPONSOR = "0xfa219F1493D5ee63cEbC266327E40F0A299D431B";
export const APP = "0x8c8bd92385a2945b1c9dc3e6e33b4b24e09c0983";
export const GAS = 150000n, MAX_FEE = 1000000000n, MEASURED = 34266n;
export const SEL = {"willPay": "0x1e0cf379", "checkPayment": "0xba6e0dc6", "budget": "0x41c354d9", "vaultStatus": "0x24a8166e", "paused": "0x5c975abb", "run": "0xa444f5e9"};
const DECISIONS = ["Approved", "Paused", "WrongChain", "SenderMismatch", "NotSingleCall", "WrongTarget", "NonZeroValue", "WrongSelector", "GasLimitTooHigh", "InsufficientBudget"];

const word = v => v.toString(16).padStart(64, "0");
const addr = a => "0".repeat(24) + a.slice(2).toLowerCase();
export const words = r =>
  r && r !== "0x" ? r.slice(2).match(/.{1,64}/g).map(h => BigInt("0x" + h)) : [];
const tail = hex => word(BigInt(hex.length / 2)) + hex.padEnd(Math.ceil(hex.length / 64) * 64, "0");

export function encode(selector, sender, nonce, n) {
  const calls = word(1n) + word(32n) + addr(APP) + word(0n) + word(96n) +
    tail(SEL.run.slice(2) + word(n));
  const head = word(688689n) + addr(sender) + word(nonce) + word(GAS) + word(MAX_FEE) +
    word(0n) + word(256n) + word(256n + BigInt(calls.length / 2));
  return selector + word(32n) + head + calls + tail("");
}

export function predict(f) {
  const v = (outcome, reason) => ({ outcome, reason });
  const charge = f.gas * f.maxFee;
  if (f.exists === false)
    return v("REJECTED_PRE_INCLUSION", "The sender account does not exist on-chain.");
  if (f.cap !== null && f.maxFee > f.cap)
    return v("REJECTED_PRE_INCLUSION", "maxFeePerGas is above the registry gas-price cap.");
  if (f.decision !== null) {
    if (f.decision !== "Approved")
      return v("REJECTED_BY_SPONSOR", `The sponsor's decision is ${f.decision}.`);
  } else if (f.willpay === null) return v("UNKNOWN", "willPay could not be evaluated.");
  else if (f.willpay === 0n) return v("REJECTED_BY_SPONSOR", "willPay returned reject.");
  if (f.allowance !== null && f.allowance < charge)
    return v("REJECTED_BY_SPONSOR", "The remaining budget is below the reservation.");
  if (f.estimate && f.gas < f.estimate)
    return v("APP_REVERT_QUOTA_BURNED", "The gas limit is below the node estimate.");
  if (f.measured && f.gas < f.measured)
    return v("APP_REVERT_QUOTA_BURNED", "The gas limit is below the measured gas use.");
  if (f.reverts) return v("APP_REVERT_QUOTA_BURNED", "The call reverts and the quota is still spent.");
  return v("SPONSORED_OK", "The sponsor approves this call.");
}

const soft = p => p.catch(() => null);
const view = (call, data, from) =>
  soft(call("eth_call", [{ ...(from && { from }), to: SPONSOR, data }, "latest"]));

export async function pool(call) {
  const vault = words(await view(call, SEL.vaultStatus));
  const paused = words(await view(call, SEL.paused))[0];
  return { locked: vault[0] ?? null, cap: vault[1] ?? null, exit: vault[2] ?? null,
    paused: paused === undefined ? null : paused !== 0n };
}

export async function check(call, sender, n) {
  const nonce = BigInt(await call("eth_getTransactionCount", [sender, "latest"]));
  const proof = await soft(call("eth_getProof", [sender, [], "latest"]));
  const willpay = words(await view(call, encode(SEL.willPay, sender, nonce, n), sender))[0] ?? null;
  const cp = words(await view(call, encode(SEL.checkPayment, sender, nonce, n), sender));
  const ok = cp.length >= 3;
  const decision = ok ? DECISIONS[Number(cp[0])] ?? `Unknown(${cp[0]})` : null;
  const budget = words(await view(call, SEL.budget + addr(sender)))[0] ?? null;
  const data = SEL.run + word(n), tx = { from: sender, to: APP, data, value: "0x0" };
  let reverts = null;
  try { await call("eth_call", [tx, "latest"]); reverts = false; }
  catch (e) { if (/revert/i.test(e.message)) reverts = true; }
  let estimate = null;
  if (decision === null || decision === "Approved") {
    const base = { ...tx, maxFeePerGas: "0x" + MAX_FEE.toString(16), maxPriorityFeePerGas: "0x0" };
    for (const extra of [{ payer: SPONSOR, payerData: "0x" }, {}]) {
      const r = await soft(call("eth_estimateGas", [{ ...base, ...extra }, "latest"]));
      if (r) { estimate = BigInt(r); break; }
    }
  }
  const { cap } = await pool(call);
  const verdict = predict({ exists: proof?.isExist ?? null, cap, maxFee: MAX_FEE, gas: GAS,
    decision, willpay: ok ? BigInt(decision === "Approved") : willpay,
    allowance: ok ? cp[2] : null, estimate, measured: MEASURED, reverts });
  return { ...verdict, budget, reservation: GAS * MAX_FEE };
}
