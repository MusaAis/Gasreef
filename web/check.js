// Mirrors abi.py encoding, preflight.py facts and decide.py::predict for ChallengeSponsor.
export const SPONSOR = "0xfa219F1493D5ee63cEbC266327E40F0A299D431B";
export const APP = "0x8c8bd92385a2945b1c9dc3e6e33b4b24e09c0983";
export const GAS = 150000n, MAX_FEE = 1000000000n, MEASURED = 34266n;
export const SEL = {"willPay": "0x1e0cf379", "checkPayment": "0xba6e0dc6", "budget": "0x41c354d9", "vaultStatus": "0x24a8166e", "paused": "0x5c975abb", "run": "0xa444f5e9"};
const DECISIONS = ["Approved", "Paused", "WrongChain", "SenderMismatch", "NotSingleCall", "WrongTarget", "NonZeroValue", "WrongSelector", "GasLimitTooHigh", "InsufficientBudget"];

const word = v => v.toString(16).padStart(64, "0");
const addr = a => "0".repeat(24) + a.slice(2).toLowerCase();
export const words = r =>
  typeof r === "string" && /^0x([0-9a-fA-F]{64})+$/.test(r)
    ? r.slice(2).match(/.{64}/g).map(h => BigInt("0x" + h)) : [];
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

// Mirrors gasreef/simclass.py. Only an execution failure says anything about the call.
export function classifySimError(code, message) {
  if (code === 3 || code === -32015) return "EXEC_FAILED";
  const text = typeof message === "string" ? message.toLowerCase() : "";
  return ["revert", "out of gas", "invalid opcode"].some(t => text.includes(t))
    ? "EXEC_FAILED" : "UNKNOWN";
}

// One read with a three-way result. `parse` returns undefined for a missing or malformed value.
async function read(call, method, params, parse) {
  try {
    const value = parse(await call(method, params));
    return value === undefined
      ? { status: "UNKNOWN", value: null, error: "missing or malformed value" }
      : { status: "SUCCEEDED", value, error: null };
  } catch (e) {
    const status = e.transport ? "UNKNOWN" : classifySimError(e.code ?? null, e.message);
    return { status, value: null, error: e.message };
  }
}

const quantity = r =>
  typeof r === "string" && /^0x[0-9a-fA-F]+$/.test(r) ? BigInt(r) : undefined;
const atLeast = n => r => { const w = words(r); return w.length >= n ? w : undefined; };
const view = (call, data, size, from) => read(call, "eth_call",
  [{ ...(from && { from }), to: SPONSOR, data }, "latest"], atLeast(size));

// Mirrors gasreef/vault.py. All amounts are BigInt wei.
export const DEFAULT_GAS_UNITS = 20000000000n;

export function judgeVault(lockedWei, maxGasPriceWei, pendingExitWei = 0n, paused = false,
  gasUnits = DEFAULT_GAS_UNITS, minVaultWei = null) {
  if (maxGasPriceWei < 0n || gasUnits < 0n) throw new RangeError("negative input");
  const water = maxGasPriceWei * gasUnits;
  const v = (status, reason) => ({ status, reason, water, locked: lockedWei });
  if (paused) return v("BLOCKED", "registry is paused");
  if (pendingExitWei > 0n) return v("BLOCKED", "a sponsor exit is pending");
  if (maxGasPriceWei === 0n) return v("BLOCKED", "gas-price cap is 0");
  if (lockedWei <= 0n) return v("BLOCKED", "locked balance is 0");
  if (lockedWei < water)
    return v("BLOCKED", "locked balance is below the estimated water level");
  if (lockedWei * 100n < water * 105n)
    return v("WARN", "locked balance is less than 5% above the estimated water level");
  if (minVaultWei !== null && lockedWei < minVaultWei)
    return v("WARN", "locked balance is below the configured minimum");
  return v("OK", "locked balance covers the estimated water level");
}

async function readPool(call) {
  const vault = await view(call, SEL.vaultStatus, 3);
  const paused = await view(call, SEL.paused, 1);
  return { vault, paused };
}

export async function pool(call) {
  const { vault, paused } = await readPool(call);
  const [locked = null, cap = null, exit = null] = vault.value ?? [];
  return { locked, cap, exit, paused: paused.value ? paused.value[0] !== 0n : null };
}

// Status of a pool reading. A missing value never reads as healthy.
export function judgePool(p, gasUnits = DEFAULT_GAS_UNITS) {
  const unknown = { status: "UNKNOWN", reason: "a pool value could not be read",
    water: p.cap === null ? null : p.cap * gasUnits, locked: p.locked };
  if (p.locked === null || p.cap === null || p.exit === null) return unknown;
  const verdict = judgeVault(p.locked, p.cap, p.exit, p.paused === true, gasUnits);
  return p.paused === null && verdict.status !== "BLOCKED" ? unknown : verdict;
}

export const TOTAL_CHECKS = 11;
const OUTCOME_OF = {
  "chain": "REJECTED_PRE_INCLUSION", "activated": "REJECTED_PRE_INCLUSION",
  "fee-cap": "REJECTED_PRE_INCLUSION", "vault": "REJECTED_PRE_INCLUSION",
  "exit": "REJECTED_PRE_INCLUSION", "sponsor-decision": "REJECTED_BY_SPONSOR",
  "quota": "REJECTED_BY_SPONSOR", "target-sim": "APP_REVERT_QUOTA_BURNED",
};
const PREFIX = {
  REJECTED_PRE_INCLUSION: "Rejected before inclusion:",
  REJECTED_BY_SPONSOR: "Declined:", APP_REVERT_QUOTA_BURNED: "App reverts:",
};

// Contract C4: the first FAIL decides, then any UNKNOWN blocks. WARN never blocks.
export function overall(checks) {
  const fail = checks.find(c => c.status === "FAIL");
  if (fail) {
    const outcome = OUTCOME_OF[fail.id];
    return { outcome, reason: fail.detail, headline: `${PREFIX[outcome]} ${fail.detail}` };
  }
  const unknown = checks.find(c => c.status === "UNKNOWN");
  if (unknown)
    return { outcome: "UNKNOWN", reason: unknown.detail, headline: `Unknown: ${unknown.detail}` };
  const reason = "Every check that the page runs allows this call.";
  return { outcome: "SPONSORED_OK", reason, headline: `Sponsored: ${reason}` };
}

const item = (id, status, detail, fix = null) => ({ id, status, detail, fix });
const unread = (id, what, r) =>
  item(id, "UNKNOWN", `The ${what} could not be read: ${r.error}.`,
    "Try again, or set another RPC URL.");
const judge = (id, r, what, test) =>
  r.status === "SUCCEEDED" ? test(r.value) : unread(id, what, r);

export async function check(call, sender, n, { gasUnits = DEFAULT_GAS_UNITS } = {}) {
  const chain = await read(call, "eth_chainId", [], quantity);
  const nonce = await read(call, "eth_getTransactionCount", [sender, "pending"], quantity);
  const account = await read(call, "eth_getProof", [sender, [], "latest"],
    r => (typeof r?.isExist === "boolean" ? r.isExist : undefined));
  const cp = nonce.status === "SUCCEEDED"
    ? await view(call, encode(SEL.checkPayment, sender, nonce.value, n), 3, sender)
    : { status: "UNKNOWN", value: null, error: `no nonce (${nonce.error})` };
  const budgetRead = await view(call, SEL.budget + addr(sender), 1);
  const { vault, paused } = await readPool(call);
  const target = await read(call, "eth_call", [{ from: sender, to: APP, data: SEL.run + word(n),
    value: "0x0", gas: "0x" + GAS.toString(16) }, "latest"],
    r => (typeof r === "string" && r.startsWith("0x") ? r : undefined));

  const reservation = GAS * MAX_FEE;
  const budget = budgetRead.value?.[0] ?? null;
  const [locked, cap, exit] = vault.value ?? [];

  const vaultCheck = () => {
    const isPaused = paused.value ? paused.value[0] !== 0n : null;
    // The sponsor's paused flag is reported by sponsor-decision, not as a node rejection.
    const x = judgeVault(locked, cap, exit, false, gasUnits);
    const note = x.reason.includes("estimated") ? "" : " The water level is an estimate.";
    const detail = `Vault: ${x.reason}.${note}`;
    if (x.status === "BLOCKED") return item("vault", "FAIL", detail,
      "Ask the sponsor to add to the vault or cancel the exit.");
    if (isPaused === null) return unread("vault", "paused flag", paused);
    return x.status === "WARN"
      ? item("vault", "WARN", detail, "Ask the sponsor to add to the vault.")
      : item("vault", "PASS", detail);
  };

  const checks = [
    judge("chain", chain, "chain ID", id => id === 688689n
      ? item("chain", "PASS", "The RPC serves chain 688689.")
      : item("chain", "FAIL", `The RPC serves chain ${id}, not 688689.`,
        "Use a Pharos Atlantic Testnet RPC URL.")),
    judge("activated", account, "account state", exists => exists
      ? item("activated", "PASS", "The sender account exists on-chain.")
      : item("activated", "FAIL", "The sender account does not exist on-chain.",
        "Send any amount to this address first.")),
    judge("fee-cap", vault, "registry gas-price cap", () => MAX_FEE <= cap
      ? item("fee-cap", "PASS", `maxFeePerGas ${MAX_FEE} wei is within the cap ${cap} wei.`)
      : item("fee-cap", "FAIL", `maxFeePerGas ${MAX_FEE} wei is above the cap ${cap} wei.`,
        "Lower maxFeePerGas.")),
    judge("vault", vault, "sponsor vault", vaultCheck),
    judge("exit", vault, "sponsor exit state", () => exit === 0n
      ? item("exit", "PASS", "No sponsor exit is open.")
      : item("exit", "FAIL", "A sponsor exit is open on the vault.",
        "Wait for the sponsor to cancel the exit.")),
    judge("sponsor-decision", cp, "sponsor decision", w => {
      const d = DECISIONS[Number(w[0])] ?? `Unknown(${w[0]})`;
      return d === "Approved"
        ? item("sponsor-decision", "PASS", "checkPayment returns Approved.")
        : item("sponsor-decision", "FAIL", `The sponsor's decision is ${d}.`,
          "Change the request to match the sponsor's rules.");
    }),
    judge("quota", budgetRead, "remaining budget", w => w[0] >= reservation
      ? item("quota", "PASS", "The budget covers the reservation.")
      : item("quota", "FAIL", "The remaining budget is below the reservation.",
        "Use an account with budget left.")),
    target.status === "EXEC_FAILED"
      ? item("target-sim", "FAIL", `The call fails in simulation: ${target.error}.`,
        "Change the call so that it succeeds.")
      : judge("target-sim", target, "target simulation",
        () => item("target-sim", "PASS", "The call succeeds in simulation.")),
  ];
  return { ...overall(checks), checks, budget, reservation };
}
