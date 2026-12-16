import {addrWord, encodeWillPay, parseWords} from "./abi.js";
import {checkPayment, policyConfig, readVault, remainingBudget} from "./challenge.js";
import {evaluate, outcomeOf, pros} from "./checks.js";
import {predict} from "./decide.js";
import {measuredMax} from "./gas.js";
import {ADDRESSES, CHAIN_ID, SELECTORS, SPONSORS} from "./networks.js";
import {RpcError} from "./rpc.js";
import {classifySimError, SimStatus} from "./simclass.js";
import {DEFAULT_GAS_UNITS, judgeVault} from "./vault.js";

export const NOT_APPLICABLE = "NOT_APPLICABLE";
export const MULTI_CALL = "more than one call cannot be simulated";

export function buildContext(sender, nonce, gas, maxFeePerGas, calls,
  maxPriorityFeePerGas = 0, payerData = new Uint8Array()) {
  return {
    chain_id: CHAIN_ID,
    sender,
    nonce: Number(nonce),
    gas: Number(gas),
    max_fee_per_gas: BigInt(maxFeePerGas),
    max_priority_fee_per_gas: BigInt(maxPriorityFeePerGas),
    calls,
    payer_data: payerData,
  };
}

function bytesHex(bytes) {
  return "0x" + Array.from(bytes || [], byte => byte.toString(16).padStart(2, "0")).join("");
}
function why(error) { return `${error.code}: ${error.message}`; }

export function targetParams(ctx, call) {
  return {
    from: ctx.sender,
    to: call.to,
    data: bytesHex(call.data),
    value: `0x${BigInt(call.value).toString(16)}`,
  };
}
export function sponsoredParams(ctx, call, sponsor) {
  return {
    ...targetParams(ctx, call),
    gas: `0x${Number(ctx.gas).toString(16)}`,
    maxFeePerGas: `0x${BigInt(ctx.max_fee_per_gas).toString(16)}`,
    maxPriorityFeePerGas: `0x${BigInt(ctx.max_priority_fee_per_gas).toString(16)}`,
    payer: sponsor,
    payerData: bytesHex(ctx.payer_data),
  };
}

export async function simulate(rpc, params, block = "latest") {
  try {
    const result = await rpc.call("eth_call", [params, block]);
    return typeof result === "string" && result.startsWith("0x")
      ? [SimStatus.SUCCEEDED, ""]
      : [SimStatus.UNKNOWN, "the node returned no usable value"];
  } catch (error) {
    if (error instanceof RpcError) return [error.simStatus, why(error)];
    throw error;
  }
}

export async function estimateGasChecked(rpc, ctx, sponsor, ceiling = null) {
  if (ctx.calls.length !== 1) return [null, SimStatus.UNKNOWN, MULTI_CALL];
  const call = ctx.calls[0];
  const base = {
    from: ctx.sender,
    to: call.to,
    data: bytesHex(call.data),
    value: `0x${BigInt(call.value).toString(16)}`,
    maxFeePerGas: `0x${BigInt(ctx.max_fee_per_gas).toString(16)}`,
    maxPriorityFeePerGas: `0x${BigInt(ctx.max_priority_fee_per_gas).toString(16)}`,
  };
  let detail = "";
  for (const extra of [
    {gas: `0x${Number(ceiling || ctx.gas).toString(16)}`, payer: sponsor,
      payerData: bytesHex(ctx.payer_data)},
    {},
  ]) {
    try {
      const value = await rpc.call("eth_estimateGas", [Object.assign({}, base, extra), "latest"]);
      if (typeof value === "string" && value.startsWith("0x")) {
        return [Number.parseInt(value, 16), SimStatus.SUCCEEDED, ""];
      }
      detail = "the node returned no usable value";
    } catch (error) {
      if (!(error instanceof RpcError)) throw error;
      detail = why(error);
      if (error.simStatus === SimStatus.EXEC_FAILED) return [null, SimStatus.EXEC_FAILED, detail];
    }
  }
  return [null, SimStatus.UNKNOWN, detail];
}

export async function readPendingNonce(rpc, sender) {
  try {
    const raw = await rpc.call("eth_getTransactionCount", [sender, "pending"]);
    return [Number.parseInt(raw, 16), ""];
  } catch (error) {
    if (error instanceof RpcError) return [null, why(error)];
    throw error;
  }
}
export async function resolveNonce(rpc, sender, nonce = null) {
  const [pending, error] = await readPendingNonce(rpc, sender);
  const given = nonce === null ? 0 : Number(nonce);
  return [pending === null ? given : Math.max(given, pending), pending, error];
}

export async function latestBaseFee(rpc) {
  try {
    const block = await rpc.call("eth_getBlockByNumber", ["latest", false]);
    const value = block?.baseFeePerGas;
    if (typeof value !== "string" || !value.startsWith("0x")) return null;
    const fee = BigInt(value);
    return fee > 0n ? fee : null;
  } catch (error) {
    if (error instanceof RpcError) return null;
    throw error;
  }
}

function nullFacts(ctx, gasUnits) {
  return {
    account_exists: null, willpay: null, charge: BigInt(ctx.gas) * BigInt(ctx.max_fee_per_gas),
    allowance_remaining: null, app_call_reverts: null, decision: null,
    max_fee: BigInt(ctx.max_fee_per_gas), base_fee: null, vault_cap: null,
    gas_limit: Number(ctx.gas), estimated_gas: null, measured_gas: null,
    max_gas_limit: null, require_all: true, unknown_reads: {},
    chain_id_seen: null, nonce_given: null, nonce_pending: null, nonce_used: Number(ctx.nonce),
    vault_status: null, vault_reason: "", vault_locked_wei: null, vault_water_wei: null,
    vault_exit_wei: null, vault_paused: null, vault_source: null,
    gas_units: BigInt(gasUnits), target_sim: null, target_sim_detail: "",
    sponsored_sim: null, sponsored_sim_detail: "", estimate_status: null,
  };
}

async function collectFacts(rpc, ctx, sponsor, opts = {}) {
  const gasUnits = opts.gasUnits ?? DEFAULT_GAS_UNITS;
  const facts = nullFacts(ctx, gasUnits);
  facts.nonce_given = opts.nonceGiven ?? null;
  facts.nonce_pending = opts.noncePending;
  if (opts.noncePending == null) facts.unknown_reads.nonce = opts.nonceError || "the node's next nonce was not read";
  try {
    facts.chain_id_seen = Number.parseInt(await rpc.call("eth_chainId"), 16);
  } catch (error) {
    if (error instanceof RpcError) facts.unknown_reads.chain = why(error);
    else throw error;
  }
  try {
    const proof = await rpc.call("eth_getProof", [ctx.sender, [], "latest"]);
    if (proof && proof.isExist !== undefined) facts.account_exists = Boolean(proof.isExist);
    else facts.unknown_reads.activated = "eth_getProof returned no isExist field";
  } catch (error) {
    if (error instanceof RpcError) facts.unknown_reads.activated = why(error);
    else throw error;
  }

  try {
    const willPayData = encodeWillPay(ctx);
    const result = await rpc.call("eth_call", [
      {from: ctx.sender, to: sponsor, data: willPayData},
      "latest",
    ]);
    facts.willpay = parseWords(result)[0] ?? null;
  } catch (error) {
    if (error instanceof RpcError) facts.unknown_reads["sponsor-decision"] = why(error);
    else throw error;
  }

  if (sponsor.toLowerCase() === SPONSORS.warmup.toLowerCase()) {
    try {
      const result = await rpc.call("eth_call", [
        {to: sponsor, data: SELECTORS.allowance_of + addrWord(ctx.sender)},
        "latest",
      ]);
      facts.allowance_remaining = parseWords(result)[0] ?? null;
      if (facts.allowance_remaining === null) facts.unknown_reads.quota = "allowanceOf returned no value";
    } catch (error) {
      if (error instanceof RpcError) facts.unknown_reads.quota = why(error);
      else throw error;
    }
  }

  const challengeStyle = ![SPONSORS.warmup.toLowerCase(), SPONSORS.core.toLowerCase()]
    .includes(sponsor.toLowerCase());
  let config = null;
  if (challengeStyle) {
    const payment = await checkPayment(rpc, sponsor, ctx);
    if (payment) {
      [facts.decision, facts.allowance_remaining] = [payment[0], payment[2]];
      facts.willpay = payment[0] === "Approved" ? 1n : 0n;
    } else {
      facts.willpay = null;
      facts.unknown_reads["sponsor-decision"] = "checkPayment gave no readable answer";
      facts.allowance_remaining = await remainingBudget(rpc, sponsor, ctx.sender);
      if (facts.allowance_remaining === null) facts.unknown_reads.quota = "remainingBudgetWei gave no readable answer";
    }
    config = await policyConfig(rpc, sponsor);
    facts.max_gas_limit = config.max_gas_limit;
  }

  const {vault, reason} = await readVault(rpc, sponsor, config);
  if (!vault) facts.unknown_reads.vault = reason;
  else {
    const verdict = judgeVault(vault.locked_wei, vault.max_gas_price_wei, 0n, false,
      gasUnits, opts.minVaultWei ?? null);
    facts.vault_status = verdict.status;
    facts.vault_reason = verdict.reason;
    facts.vault_locked_wei = vault.locked_wei;
    facts.vault_water_wei = verdict.water_level_wei;
    facts.vault_exit_wei = vault.pending_exit_wei;
    facts.vault_paused = vault.paused;
    facts.vault_source = vault.source;
    facts.vault_cap = vault.max_gas_price_wei;
  }
  facts.base_fee = await latestBaseFee(rpc);
  if (facts.base_fee === null) facts.unknown_reads["base-fee"] = "the latest block gave no usable baseFeePerGas";

  if (ctx.calls.every(call => !call.data?.length)) {
    facts.target_sim = NOT_APPLICABLE;
    facts.app_call_reverts = false;
  } else if (ctx.calls.length !== 1) {
    facts.target_sim = SimStatus.UNKNOWN;
    facts.target_sim_detail = MULTI_CALL;
  } else {
    const [status, detail] = await simulate(rpc, targetParams(ctx, ctx.calls[0]));
    facts.target_sim = status;
    facts.target_sim_detail = detail;
    if (status === SimStatus.SUCCEEDED) facts.app_call_reverts = false;
    if (status === SimStatus.EXEC_FAILED) facts.app_call_reverts = true;
  }
  if (ctx.calls.length !== 1) {
    facts.sponsored_sim = SimStatus.UNKNOWN;
    facts.sponsored_sim_detail = MULTI_CALL;
  } else {
    const [status, detail] = await simulate(rpc, sponsoredParams(ctx, ctx.calls[0], sponsor));
    facts.sponsored_sim = status;
    facts.sponsored_sim_detail = detail;
  }
  facts.measured_gas = measuredMax(sponsor);
  if (facts.decision === null || facts.decision === "Approved") {
    const [estimate, status] = await estimateGasChecked(rpc, ctx, sponsor, facts.max_gas_limit);
    facts.estimated_gas = estimate;
    facts.estimate_status = status;
  }
  return facts;
}

export async function preflight(rpc, ctx, sponsor, options = {}) {
  const given = options.nonce ?? ctx.nonce;
  const [pending, nonceError] = await readPendingNonce(rpc, ctx.sender);
  const nonce = pending === null ? given : Math.max(given, pending);
  const checked = {
    ...ctx,
    nonce,
    payer_data: options.payerData ?? ctx.payer_data,
  };
  const facts = await collectFacts(rpc, checked, sponsor, {
    ...options,
    nonceGiven: given,
    noncePending: pending,
    nonceError,
  });
  const verdict = predict(facts);
  const checks = evaluate(facts);
  const outcome = verdict.outcome;
  const budgetLine = verb => facts.allowance_remaining == null || facts.charge <= 0n
    ? ""
    : ` This request ${verb} ${pros(facts.charge)} PROS of quota; ${pros(facts.allowance_remaining > facts.charge ? facts.allowance_remaining - facts.charge : 0n)} PROS remain after it, about ${(facts.allowance_remaining > facts.charge ? facts.allowance_remaining - facts.charge : 0n) / facts.charge} more sends of this size.`;
  let headline;
  if (outcome === "SPONSORED_OK") {
    headline = "Sponsored: the sponsor pays the gas." +
      (budgetLine("reserves") || ` This request reserves ${pros(facts.charge)} PROS of quota; the sponsor exposes no budget read.`);
  } else if (outcome === "REJECTED_BY_SPONSOR") {
    headline = "Declined: the sponsor will not pay. If you send it anyway, you pay gas." + budgetLine("would reserve");
  } else if (outcome === "REJECTED_PRE_INCLUSION") {
    headline = "Rejected before inclusion: the node will refuse this transaction, so nothing is mined and nobody pays." + budgetLine("would reserve");
  } else if (outcome === "APP_REVERT_QUOTA_BURNED") {
    headline = `App reverts: the sponsor approves, the call fails, and the reservation of ${pros(facts.charge)} PROS is still consumed.`;
  } else {
    const unknownCheck = checks.find(result => result.status === "UNKNOWN");
    headline = `Unknown: ${unknownCheck?.detail || "a required read gave no answer"}. Nothing is signed or sent.`;
  }
  return {
    facts,
    verdict,
    ctx: checked,
    headline,
    checks: checks.map(({id, status, detail, fix}) => ({id, status, detail, fix})),
  };
}
