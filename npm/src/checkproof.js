import {createHash} from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import {remainingBudget} from "./challenge.js";
import {classify, matches, Outcome} from "./decide.js";
import {approvalEvents} from "./events.js";
import {parseJson, toJson} from "./json.js";
import {makeReplayRpc} from "./replay.js";
import {recomputeHash, recoverSigner} from "./tx53.js";
import {RpcError} from "./rpc.js";

export const PASS = "PASS";
export const FAIL = "FAIL";
export const SKIP = "SKIP";

const EXPECTED_SCENARIOS = Object.freeze({
  default: ["c-spoof", "a-value", "a-gascap", "a-selector", "a-revert", "b-control"],
  sizing: ["sizing-default", "sizing-sized"],
  extended: ["extended-run-2", "extended-low-gas", "extended-fee-cap"],
});

function hexInt(value) {
  return typeof value === "string" && value.startsWith("0x") ? BigInt(value) : null;
}

function deepEqual(left, right) {
  if (typeof left === "bigint" || typeof right === "bigint") {
    try { return BigInt(left) === BigInt(right); } catch { return false; }
  }
  if (Array.isArray(left) || Array.isArray(right)) {
    return Array.isArray(left) && Array.isArray(right) && left.length === right.length &&
      left.every((value, index) => deepEqual(value, right[index]));
  }
  if (left && right && typeof left === "object" && typeof right === "object") {
    const keys = Object.keys(left);
    return keys.length === Object.keys(right).length &&
      keys.every(key => Object.hasOwn(right, key) && deepEqual(left[key], right[key]));
  }
  return left === right;
}

async function balance(rpc, address, block) {
  try {
    return hexInt(await rpc.call("eth_getBalance", [address, `0x${block.toString(16)}`]));
  } catch (error) {
    if (error instanceof RpcError) return null;
    throw error;
  }
}

async function historyAvailable(rpc, evidence) {
  const got = await remainingBudget(
    rpc,
    evidence.sponsor,
    evidence.accounts.A,
    `0x${Number(evidence.initial.block).toString(16)}`,
  );
  return got === null
    ? [false, "the RPC did not serve eth_call at a past block (state not retained)"]
    : [true, ""];
}

class Checks {
  rows = [];

  add(name, ok, detail = "", skip = false) {
    this.rows.push({check: name, status: skip ? SKIP : ok ? PASS : FAIL, detail});
  }
}

async function historyChecks(checks, rpc, evidence, scenario, history, block) {
  if (!history[0]) {
    checks.add("budgets_at_recorded_blocks", true, history[1], true);
    checks.add("sender_balance_delta_on_chain", true, history[1], true);
    return;
  }
  const bad = [];
  let unreadable = false;
  for (const snapshot of [scenario.pre, scenario.post]) {
    for (const [label, address] of Object.entries(evidence.accounts)) {
      const current = await remainingBudget(
        rpc, evidence.sponsor, address, `0x${Number(snapshot.block).toString(16)}`,
      );
      if (current === null) unreadable = true;
      else if (BigInt(current) !== BigInt(snapshot.budgets[label])) {
        bad.push(`${label}@${snapshot.block}: chain ${current} vs record ${snapshot.budgets[label]}`);
      }
    }
  }
  if (unreadable) checks.add("budgets_at_recorded_blocks", true, "a past-block read failed", true);
  else checks.add("budgets_at_recorded_blocks", !bad.length,
    bad.join("; ") || `remainingBudgetWei matches at blocks ${scenario.pre.block} and ${scenario.post.block}`);
  if (block === null) {
    checks.add("sender_balance_delta_on_chain", true, "no receipt block", true);
    return;
  }
  const before = await balance(rpc, scenario.sender, block - 1);
  const after = await balance(rpc, scenario.sender, block);
  if (before === null || after === null) {
    checks.add("sender_balance_delta_on_chain", true, "past balance not served", true);
  } else {
    const recorded = scenario.sender_delta_wei == null ? null : BigInt(scenario.sender_delta_wei);
    checks.add("sender_balance_delta_on_chain", after - before === recorded,
      `chain ${after - before} vs record ${recorded}`);
  }
}

async function checkScenario(rpc, evidence, scenario, history) {
  const checks = new Checks();
  const sponsor = evidence.sponsor.toLowerCase();
  const label = scenario.label;
  const hash = scenario.tx?.hash || "";
  const tx = hash ? await rpc.call("eth_getTransactionByHash", [hash]) : null;
  const receipt = hash ? await rpc.call("eth_getTransactionReceipt", [hash]) : null;
  const othersUnchanged = Object.entries(scenario.pre.budgets)
    .filter(([name]) => name !== label)
    .every(([name, value]) => BigInt(value) === BigInt(scenario.post.budgets[name]));

  if (scenario.observed === Outcome.REJECTED_PRE_INCLUSION) {
    checks.add("no_transaction_on_chain", tx === null && receipt === null,
      "the node refused it before inclusion");
    checks.add("budgets_unchanged_in_record",
      JSON.stringify(scenario.pre.budgets) === JSON.stringify(scenario.post.budgets));
    await historyChecks(checks, rpc, evidence, scenario, history, null);
    return checks.rows;
  }
  if (!tx || !receipt) {
    checks.add("tx_found", false, "transaction or receipt not returned by the RPC");
    await historyChecks(checks, rpc, evidence, scenario, history, null);
    return checks.rows;
  }
  const blockValue = hexInt(receipt.blockNumber);
  const block = blockValue === null ? null : Number(blockValue);
  checks.add("tx_found", true, `block ${block}`);
  try {
    const rebuilt = await recomputeHash(tx);
    checks.add("hash_recomputed", rebuilt.toLowerCase() === hash.toLowerCase(),
      "hash rebuilt from the signed fields");
    const signer = await recoverSigner(tx);
    checks.add("sender_recovered", signer.toLowerCase() === scenario.sender.toLowerCase(),
      `signer ${signer}`);
  } catch (error) {
    checks.add("hash_recomputed", false, `cannot rebuild: ${error.constructor.name}`);
    checks.add("sender_recovered", false, "cannot recover signer from transaction");
  }
  const call = scenario.call;
  const matchesRequest =
    hexInt(tx.gas) === BigInt(scenario.gas) &&
    hexInt(tx.maxFeePerGas) === BigInt(scenario.max_fee) &&
    (tx.to || "").toLowerCase() === call.to.toLowerCase() &&
    hexInt(tx.value || "0x0") === BigInt(call.value) &&
    (tx.input || "0x").toLowerCase() === call.data.toLowerCase() &&
    (tx.payerData || "0x").toLowerCase() === scenario.payer_data.toLowerCase() &&
    (tx.payer || "").toLowerCase() === sponsor;
  checks.add("request_matches_record", matchesRequest,
    "gas, maxFee, call, payerData and payer equal the record");
  const events = approvalEvents(receipt, evidence.sponsor);
  let delta = scenario.sender_delta_wei == null ? null : BigInt(scenario.sender_delta_wei);
  if (history[0] && block !== null) {
    const before = await balance(rpc, scenario.sender, block - 1);
    const after = await balance(rpc, scenario.sender, block);
    if (before !== null && after !== null) delta = after - before;
  }
  const verdict = classify({receipt, approval_events: events, sender_delta_wei: delta}, evidence.sponsor);
  checks.add("outcome_reclassified", verdict.outcome === scenario.observed,
    `${verdict.outcome} (recorded ${scenario.observed})`);
  checks.add("prediction_matched", matches(scenario.predicted, verdict.outcome),
    `predicted ${scenario.predicted}`);
  checks.add("block_within_snapshots",
    block !== null && Number(scenario.pre.block) < block && block <= Number(scenario.post.block),
    `${scenario.pre.block} < ${block} <= ${scenario.post.block}`);
  const used = hexInt(receipt.gasUsed);
  const price = hexInt(receipt.effectiveGasPrice);
  const fee = used !== null && price !== null ? used * price : null;
  const explain = scenario.explain || {};
  checks.add("fee_matches_record", fee !== null && fee === BigInt(explain.fee_wei) &&
    used === BigInt(explain.gas_used), `gas used ${used} x price ${price}`);
  checks.add("other_budgets_unchanged", othersUnchanged);
  if (events.length) {
    const first = events[0];
    const charge = BigInt(scenario.reservation_wei);
    const before = BigInt(scenario.pre.budgets[label]);
    const after = BigInt(scenario.post.budgets[label]);
    const valid = first.charged === charge && charge === BigInt(scenario.gas) * BigInt(scenario.max_fee) &&
      first.remaining === after && first.remaining + first.charged === before &&
      first.account.toLowerCase() === scenario.sender.toLowerCase();
    checks.add("log_budget_arithmetic", valid,
      `charged ${first.charged}, remaining ${first.remaining}`);
    checks.add("recorded_sender_delta_zero",
      scenario.sender_delta_wei !== null && BigInt(scenario.sender_delta_wei) === 0n,
      "the sponsor paid the gas");
  } else {
    checks.add("no_approval_log", true, "no QuotaReserved log in the receipt");
    checks.add("sender_budget_unchanged_in_record",
      BigInt(scenario.pre.budgets[label]) === BigInt(scenario.post.budgets[label]));
    checks.add("recorded_sender_delta_is_fee",
      fee !== null && scenario.sender_delta_wei !== null &&
      BigInt(scenario.sender_delta_wei) === -fee,
      "the sender paid its own gas");
  }
  const set = evidence.set || evidence.evidence_set;
  if (set === "sizing" || set === "extended") {
    const reserve = BigInt(scenario.reservation_wei ??
      BigInt(scenario.gas || 0) * BigInt(scenario.max_fee || 0));
    checks.add("reservation_equals_limit_times_fee_cap",
      reserve === BigInt(scenario.gas || 0) * BigInt(scenario.max_fee || 0),
      `${reserve} wei = ${scenario.gas} gas x ${scenario.max_fee} wei`);
    const before = scenario.pre?.budgets?.[label];
    const after = scenario.post?.budgets?.[label];
    checks.add("quota_before_after",
      before !== null && before !== undefined && after !== null && after !== undefined &&
      BigInt(before) - BigInt(after) === reserve,
      `quota changed from ${before} to ${after}`);
  }
  await historyChecks(checks, rpc, evidence, scenario, history, block);
  return checks.rows;
}

export function checkLedger(evidence) {
  const checks = new Checks();
  const set = evidence.set || evidence.evidence_set || "default";
  const expected = evidence.selected_scenarios || EXPECTED_SCENARIOS[set] || EXPECTED_SCENARIOS.default;
  const actual = evidence.scenarios.map(scenario => scenario.id);
  const complete = actual.length === expected.length &&
    actual.every((id, index) => id === expected[index]);
  checks.add("full_scenario_list", complete,
    `record holds ${actual.length} of ${expected.length} scenarios: ${actual.join(", ")}`);
  let previous = evidence.initial;
  const broken = [];
  for (const scenario of evidence.scenarios) {
    for (const key of ["budgets", "balances", "nonces"]) {
      if (!deepEqual(scenario.pre[key], previous[key])) {
        broken.push(`${scenario.id}: ${key} differ from the previous snapshot`);
      }
    }
    previous = scenario.post;
  }
  checks.add("snapshots_continuous", !broken.length,
    broken.join("; ") || "each step starts where the previous one ended");
  const spent = Object.fromEntries(Object.keys(evidence.accounts).map(label => [label, 0n]));
  for (const scenario of evidence.scenarios) {
    if (scenario.approvals?.length) {
      spent[scenario.label] += BigInt(scenario.approvals[0].charged);
    }
  }
  const last = evidence.scenarios.at(-1)?.post?.budgets || {};
  const totalMatches = Object.keys(spent).every(label =>
    BigInt(evidence.initial.budgets[label]) - BigInt(last[label]) === spent[label]);
  checks.add("total_spent_equals_reservations", totalMatches,
    "initial minus final budget equals the sum of logged reservations per account");
  if (set === "sizing" && evidence.scenarios.length === 2) {
    const [first, second] = evidence.scenarios;
    const ratio = BigInt(second.reservation_wei || 0) === 0n
      ? null
      : Number(BigInt(first.reservation_wei)) / Number(BigInt(second.reservation_wei));
    const recorded = evidence.ratio;
    const ratioValid = ratio !== null && recorded !== null && recorded !== undefined &&
      Math.abs(ratio - Number(recorded)) < 1e-12 && second.ratio === recorded;
    checks.add("sizing_reservation_ratio", ratioValid,
      `recorded ratio ${recorded}, recomputed ratio ${ratio}`);
  }
  return checks.rows;
}

export async function checkRun(rpc, evidence, history = true) {
  const historyState = history
    ? await historyAvailable(rpc, evidence)
    : [false, "history checks disabled (--no-history)"];
  const results = [];
  for (const scenario of evidence.scenarios) {
    results.push({
      id: scenario.id,
      tx: scenario.tx?.hash ?? null,
      checks: await checkScenario(rpc, evidence, scenario, historyState),
    });
  }
  results.push({id: "ledger", tx: null, checks: checkLedger(evidence)});
  const counts = {[PASS]: 0, [FAIL]: 0, [SKIP]: 0};
  for (const row of results) {
    for (const check of row.checks) counts[check.status]++;
  }
  return {
    sponsor: evidence.sponsor,
    chain_id: evidence.chain_id,
    history_available: historyState[0],
    results,
    passed: counts[PASS],
    failed: counts[FAIL],
    skipped: counts[SKIP],
  };
}

export async function checkProof(proof, options = {}) {
  const raw = typeof proof === "string" ? fs.readFileSync(proof, "utf8") : null;
  const evidence = raw === null ? proof : parseJson(raw);
  if (!options.replay && !options.rpc) throw new Error("replay directory is required");
  if (raw !== null && options.replay) {
    const record = parseJson(fs.readFileSync(path.join(options.replay, "rpc.json"), "utf8"));
    if (record.request?.kind === "check-proof") {
      const digest = createHash("sha256").update(raw).digest("hex");
      if (digest !== record.request.proof_sha256) {
        throw new Error("the proof file does not match the replay record");
      }
    }
  }
  const rpc = options.rpc || makeReplayRpc(options.replay);
  return checkRun(rpc, evidence, options.history !== false);
}

export function renderJson(report) {
  return toJson(report, 2) + "\n";
}

// The newest run file whose transaction hashes all appear in the record.
export function runForRecord(files, recordDir) {
  let record;
  try {
    record = fs.readFileSync(path.join(recordDir, "rpc.json"), "utf8").toLowerCase();
  } catch {
    return null;
  }
  for (const file of [...files].sort().reverse()) {
    const hashes = [...fs.readFileSync(file, "utf8").matchAll(/"hash":\s*"(0x[0-9a-fA-F]{64})"/g)];
    if (hashes.length && hashes.every(match => record.includes(match[1].toLowerCase()))) return file;
  }
  return null;
}
