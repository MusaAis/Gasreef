import {policyConfig} from "./challenge.js";
import {Outcome} from "./decide.js";
import {advise, recommendGas} from "./gas.js";
import {ADDRESSES, SELECTORS, SPONSORS} from "./networks.js";
import {word} from "./abi.js";
import {
  buildContext, estimateGasChecked, latestBaseFee, preflight, readPendingNonce, simulate,
  sponsoredParams,
} from "./preflight.js";
import {SimStatus} from "./simclass.js";
import {DEFAULT_GAS_UNITS} from "./vault.js";

export const DEFAULT_GAS = 100_000;
export const DEFAULT_MAX_FEE = 1_000_000_000n;
export const BASE_FEE_FACTOR = 2;
export const GAS_FLOOR = 21_000;
export const SEARCH_CEILING = 1_000_000;
export const SIM_MARGIN = 1.1;

const noPolicyReads = sponsor =>
  [SPONSORS.warmup.toLowerCase(), SPONSORS.core.toLowerCase()].includes(sponsor.toLowerCase());

export async function searchMinGas(rpc, ctx, sponsor, ceiling, floor = GAS_FLOOR) {
  if (ctx.calls.length !== 1) {
    return {status: "UNKNOWN", min_gas: null, block: null,
      reason: "more than one call cannot be simulated", simulations: 0};
  }
  let block;
  try {
    block = Number.parseInt(await rpc.call("eth_blockNumber"), 16);
  } catch (error) {
    return {status: "UNKNOWN", min_gas: null, block: null,
      reason: `the block number could not be read: ${error.message}`, simulations: 0};
  }
  const tag = `0x${block.toString(16)}`;
  let simulations = 0;
  const sim = async gas => {
    simulations++;
    return simulate(rpc, sponsoredParams({...ctx, gas}, ctx.calls[0], sponsor), tag);
  };
  let [status, reason] = await sim(ceiling);
  if (status === SimStatus.UNKNOWN) {
    return {status: "UNKNOWN", min_gas: null, block, reason, simulations};
  }
  if (status === SimStatus.EXEC_FAILED) {
    return {status: "FAILS_AT_CEILING", min_gas: null, block,
      reason: `the call fails at ${ceiling} gas: ${reason}`, simulations};
  }
  [status, reason] = await sim(floor);
  if (status === SimStatus.UNKNOWN) {
    return {status: "UNKNOWN", min_gas: null, block, reason, simulations};
  }
  if (status === SimStatus.SUCCEEDED) {
    return {status: "UNCONSTRAINED", min_gas: null, block,
      reason: `the node accepts the call at ${floor} gas, so the simulation does not constrain the gas limit`,
      simulations};
  }
  let lo = floor;
  let hi = ceiling;
  while (hi - lo > 1) {
    const mid = Math.floor((lo + hi) / 2);
    [status, reason] = await sim(mid);
    if (status === SimStatus.UNKNOWN) {
      return {status: "UNKNOWN", min_gas: null, block, reason, simulations};
    }
    if (status === SimStatus.EXEC_FAILED) lo = mid;
    else hi = mid;
  }
  return {status: "FOUND", min_gas: hi, block, reason: "", simulations};
}

export async function sizeRequest(rpc, sender, sponsor, call, options = {}) {
  const gas = options.gas ?? DEFAULT_GAS;
  const maxFee = BigInt(options.maxFee ?? DEFAULT_MAX_FEE);
  const margin = options.margin ?? 1.2;
  const gasUnits = options.gasUnits ?? DEFAULT_GAS_UNITS;
  const payerData = options.payerData || new Uint8Array();
  let nonce = options.nonce ?? 0;
  const [pending] = await readPendingNonce(rpc, sender);
  if (pending !== null) nonce = Math.max(nonce, pending);

  const config = noPolicyReads(sponsor) ? {} : await policyConfig(rpc, sponsor);
  const gasCap = config.max_gas_limit ?? null;
  const feeCeiling = config.vault_max_gas_price_wei ?? null;
  const estimateResult = await estimateGasChecked(
    rpc, buildContext(sender, nonce, gas, maxFee, [call], 0, payerData), sponsor, gasCap,
  );
  const estimate = estimateResult[0];
  const advice = advise(sponsor, estimate, margin, gasCap);
  const notes = [];
  if (gasCap && recommendGas(advice.baseline, margin) > gasCap) {
    notes.push(`the gas limit is held at the sponsor's cap of ${gasCap}`);
  }

  const baseFee = await latestBaseFee(rpc);
  let fee;
  if (baseFee === null) {
    fee = maxFee;
    notes.push(`the latest base fee could not be read, so the fee cap stays at ${fee} wei`);
  } else {
    fee = BigInt(BASE_FEE_FACTOR) * baseFee;
    notes.push(`a fee cap near the base fee can be refused if the base fee rises; this cap is ${BASE_FEE_FACTOR}x the base fee`);
  }
  if (feeCeiling && fee > BigInt(feeCeiling)) {
    notes.push(`the fee cap is held at the sponsor's gas-price cap of ${feeCeiling} wei`);
    fee = BigInt(feeCeiling);
  }

  let chosen = advice.gas_limit;
  let gasSource = "table";
  let minGas = null;
  const search = await searchMinGas(
    rpc, buildContext(sender, nonce, chosen, fee, [call], 0, payerData),
    sponsor, gasCap || SEARCH_CEILING,
  );
  if (search.status === "FOUND" && search.min_gas !== null) {
    minGas = search.min_gas;
    gasSource = "simulation";
    chosen = recommendGas(search.min_gas, SIM_MARGIN, gasCap);
    notes.push(`the gas limit is the smallest limit that simulated successfully at block ${search.block} (${search.min_gas}) plus 10%; gas use can differ when the sponsor's state changes, for example at the first send of a period`);
  } else {
    notes.push(`the gas limit comes from the table of measured gas, not from a simulation: ${search.reason || search.status}`);
  }

  const ctx = buildContext(sender, nonce, chosen, fee, [call], 0, payerData);
  const result = await preflight(rpc, ctx, sponsor, {
    payerData, nonce, gasUnits,
  });
  const facts = result.facts;
  const verdict = result.verdict;
  let recommended = verdict.outcome === Outcome.SPONSORED_OK;
  const reasons = [...verdict.reasons];
  if (recommended && baseFee !== null && fee < baseFee) {
    recommended = false;
    reasons.unshift(`the fee cap ${fee} wei is below the latest base fee ${baseFee} wei, so the transaction would not be priced for inclusion`);
  }
  const expectedGas = minGas ?? advice.baseline;
  const expectedFee = baseFee === null ? null : BigInt(expectedGas) * (fee < baseFee ? fee : baseFee);
  return {
    sender,
    sponsor,
    recommended,
    outcome: verdict.outcome,
    decision: facts.decision,
    gas_limit: recommended ? chosen : null,
    max_fee_per_gas: recommended ? fee : null,
    reservation_wei: recommended ? BigInt(chosen) * fee : null,
    expected_gas: expectedGas,
    expected_fee_wei: expectedFee,
    base_fee_wei: baseFee,
    current: {gas_limit: gas, max_fee_per_gas: maxFee, reservation_wei: BigInt(gas) * maxFee},
    checked: {gas_limit: chosen, max_fee_per_gas: fee},
    gas_source: gasSource,
    min_gas: minGas,
    reasons,
    notes,
  };
}

export function makeCall(options = {}) {
  let data = options.data || (options.appRun !== undefined
    ? `0x${SELECTORS.app_run.slice(2)}${word(options.appRun)}`
    : new Uint8Array());
  if (typeof data === "string") {
    const body = data.replace(/^0x/, "");
    if (body.length % 2 || !/^[0-9a-f]*$/i.test(body)) throw new TypeError("invalid hex data");
    data = Uint8Array.from(body.match(/.{2}/g)?.map(byte => parseInt(byte, 16)) || []);
  }
  return {
    to: options.to || ADDRESSES.reference_app,
    value: BigInt(options.value || 0),
    data,
  };
}
