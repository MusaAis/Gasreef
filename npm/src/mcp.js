import fs from "node:fs";
import path from "node:path";
import {fileURLToPath} from "node:url";
import {buildContext, estimateGasChecked, preflight, resolveNonce} from "./preflight.js";
import {policyConfig, remainingBudget} from "./challenge.js";
import {explainTransaction} from "./explain.js";
import {advise} from "./gas.js";
import {parseJson, toJson} from "./json.js";
import {PUBLIC_RPC, SPONSORS} from "./networks.js";
import {RpcError, makeRpc} from "./rpc.js";
import {makeCall, sizeRequest} from "./sizer.js";
import {collect, evaluate} from "./watch.js";
import {DEFAULT_GAS_UNITS} from "./vault.js";

const here = path.dirname(fileURLToPath(import.meta.url));
const toolFixture = path.resolve(here, "../fixtures/shared/mcp_tools.json");
export const TOOLS = parseJson(fs.readFileSync(toolFixture, "utf8")).cases[0].expect;
const MAX_ACCOUNTS = 20;
const MAX_WINDOW = 20_000;
const FALLBACK_PROTOCOL_VERSION = "2024-11-05";

export class ToolError extends Error {}
export class ToolFailure extends Error {
  constructor(payload) {
    super("tool failure");
    this.payload = payload;
  }
}

function object(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new ToolError("arguments must be an object");
  }
  return value;
}

function allowed(args, names) {
  const extra = Object.keys(args).find(key => !names.includes(key));
  if (extra) throw new ToolError(`'${extra}' is not an allowed argument`);
}

function address(args, name, optional = false) {
  const value = args[name];
  if (optional && value === undefined) return null;
  if (typeof value !== "string" || !/^0x[0-9a-f]{40}$/i.test(value)) {
    throw new ToolError(`'${name}' must be an address: 0x followed by 40 hex digits`);
  }
  return value;
}

function sponsor(args) {
  const value = args.sponsor ?? "challenge";
  if (typeof value !== "string") {
    throw new ToolError(`'sponsor' must be one of ${Object.keys(SPONSORS).join(", ")} or a 0x address`);
  }
  if (Object.hasOwn(SPONSORS, value)) return SPONSORS[value];
  if (/^0x[0-9a-f]{40}$/i.test(value)) return value;
  throw new ToolError(`'sponsor' must be one of ${Object.keys(SPONSORS).join(", ")} or a 0x address`);
}

function integer(args, name, fallback, min = 0n, max = null) {
  const raw = args[name];
  if (raw === undefined || raw === null) return fallback;
  if (typeof raw === "boolean" ||
      !(typeof raw === "number" && Number.isSafeInteger(raw)) &&
      !(typeof raw === "string" && /^\d+$/.test(raw))) {
    throw new ToolError(`'${name}' must be an integer`);
  }
  const value = BigInt(raw);
  if (value < min || (max !== null && value > max)) {
    throw new ToolError(`'${name}' must be at least ${min}${max === null ? "" : ` and at most ${max}`}`);
  }
  return value;
}

function safeInteger(args, name, fallback, min = 0, max = Number.MAX_SAFE_INTEGER) {
  const defaultValue = fallback === null || fallback === undefined ? null : BigInt(fallback);
  const value = integer(args, name, defaultValue, BigInt(min), BigInt(max));
  return value === null ? null : Number(value);
}

function numberArg(args, name, fallback, min = 0) {
  const value = args[name];
  if (value === undefined || value === null) return fallback;
  if (typeof value !== "number" || !Number.isFinite(value) || value < min) {
    throw new ToolError(`'${name}' must be a number of at least ${min}`);
  }
  return value;
}

function booleanArg(args, name) {
  const value = args[name] ?? false;
  if (typeof value !== "boolean") throw new ToolError(`'${name}' must be true or false`);
  return value;
}

function hexBytes(args, name) {
  const value = args[name];
  if (value === undefined || value === null) return null;
  if (typeof value !== "string" || !/^0x(?:[0-9a-f]{2})*$/i.test(value)) {
    throw new ToolError(`'${name}' must be hex with a 0x prefix and an even number of digits`);
  }
  return Uint8Array.from(value.slice(2).match(/.{2}/g)?.map(byte => parseInt(byte, 16)) || []);
}

function accounts(args) {
  const values = args.accounts ?? [];
  if (!Array.isArray(values) || values.length > MAX_ACCOUNTS) {
    throw new ToolError(`'accounts' must be a list of at most ${MAX_ACCOUNTS} addresses`);
  }
  return values.map((value, index) => {
    if (typeof value !== "string" || !/^0x[0-9a-f]{40}$/i.test(value)) {
      throw new ToolError("'accounts' must hold addresses: 0x followed by 40 hex digits");
    }
    return value;
  });
}

function callFrom(args, sender) {
  if (args.app_run !== undefined) {
    if (["to", "data", "value"].some(key => args[key] !== undefined)) {
      throw new ToolError("'app_run' cannot be combined with 'to', 'data' or 'value'");
    }
    return makeCall({appRun: integer(args, "app_run", 0n, 0n, (1n << 256n) - 1n)});
  }
  const target = args.to === undefined ? sender : address(args, "to");
  return {
    to: target,
    value: integer(args, "value", 0n),
    data: hexBytes(args, "data") || new Uint8Array(),
  };
}

async function toolPreflight(rpc, args) {
  allowed(args, ["from", "sponsor", "to", "data", "value", "app_run", "gas",
    "max_fee", "payer_data", "nonce", "auto_gas", "margin"]);
  const sender = address(args, "from");
  const sponsorAddress = sponsor(args);
  const call = callFrom(args, sender);
  let gas = safeInteger(args, "gas", 100_000, 1);
  const maxFee = integer(args, "max_fee", 1_000_000_000n, 1n);
  const payerData = hexBytes(args, "payer_data") || new Uint8Array();
  const suppliedNonce = args.nonce === undefined ? null : safeInteger(args, "nonce", null);
  const [nonce] = await resolveNonce(rpc, sender, suppliedNonce);
  let ctx = buildContext(sender, nonce, gas, maxFee, [call], 0, payerData);
  if (booleanArg(args, "auto_gas")) {
    const hasViews = ![SPONSORS.warmup.toLowerCase(), SPONSORS.core.toLowerCase()]
      .includes(sponsorAddress.toLowerCase());
    const cap = hasViews ? (await policyConfig(rpc, sponsorAddress)).max_gas_limit : null;
    const margin = numberArg(args, "margin", 1.2, 1);
    const [estimate] = await estimateGasChecked(rpc, ctx, sponsorAddress, cap);
    gas = advise(sponsorAddress, estimate, margin, cap).gas_limit;
    ctx = buildContext(sender, nonce, gas, maxFee, [call], 0, payerData);
  }
  const result = await preflight(rpc, ctx, sponsorAddress, {
    ...(suppliedNonce === null ? {} : {nonce: suppliedNonce}),
    payerData,
  });
  return {
    sender,
    sponsor: sponsorAddress,
    nonce: result.ctx.nonce,
    gas_limit: gas,
    max_fee_per_gas: maxFee,
    outcome: result.verdict.outcome,
    reasons: result.verdict.reasons,
    quota_charge: result.verdict.quota_charge,
    facts: result.facts,
    headline: result.headline,
    checks: result.checks,
  };
}

async function toolExplain(rpc, args) {
  allowed(args, ["hash", "sponsor"]);
  if (typeof args.hash !== "string" || !/^0x[0-9a-f]{64}$/i.test(args.hash)) {
    throw new ToolError("'hash' must be a transaction hash: 0x followed by 64 hex digits");
  }
  const sponsorAddress = args.sponsor === undefined ? null : sponsor(args);
  const result = await explainTransaction(rpc, args.hash, sponsorAddress);
  if (result.error) throw new ToolError(result.error);
  return result;
}

async function toolSize(rpc, args) {
  allowed(args, ["from", "sponsor", "to", "data", "value", "app_run", "gas", "max_fee", "margin"]);
  const sender = address(args, "from");
  const sponsorAddress = sponsor(args);
  const call = callFrom(args, sender);
  return sizeRequest(rpc, sender, sponsorAddress, call, {
    margin: numberArg(args, "margin", 1.2, 1),
    gas: safeInteger(args, "gas", 100_000, 1),
    maxFee: integer(args, "max_fee", 1_000_000_000n, 1n),
  });
}

async function toolBudget(rpc, args) {
  allowed(args, ["sponsor", "accounts", "gas", "max_fee"]);
  const sponsorAddress = sponsor(args);
  const gas = safeInteger(args, "gas", 150_000, 1);
  const maxFee = integer(args, "max_fee", 1_000_000_000n, 1n);
  const rows = [];
  for (const account of accounts(args)) {
    const budget = await remainingBudget(rpc, sponsorAddress, account);
    rows.push({
      address: account,
      budget_wei: budget,
      calls_left: budget === null ? null : BigInt(budget) / (BigInt(gas) * maxFee),
    });
  }
  return {
    sponsor: sponsorAddress,
    policy: await policyConfig(rpc, sponsorAddress),
    gas_per_call: gas,
    max_fee_per_gas: maxFee,
    accounts: rows,
    note: "null means the value could not be read, including sponsors without ChallengeSponsor-style views",
  };
}

async function toolWatch(rpc, args) {
  allowed(args, ["sponsor", "accounts", "window", "gas", "max_fee", "min_calls",
    "gas_units", "min_vault"]);
  const sponsorAddress = sponsor(args);
  const window = safeInteger(args, "window", 5000, 1, MAX_WINDOW);
  const maxFee = integer(args, "max_fee", 1_000_000_000n, 1n);
  const gas = args.gas === undefined ? advise(sponsorAddress, null).gas_limit :
    safeInteger(args, "gas", null, 1);
  const gasUnits = integer(args, "gas_units", DEFAULT_GAS_UNITS, 1n);
  const watched = Object.fromEntries(accounts(args).map((account, index) => [`X${index + 1}`, account]));
  const floor = args.min_vault === undefined ? null :
    BigInt(Math.trunc(numberArg(args, "min_vault", 0, 0) * 1e18));
  const report = await collect(rpc, sponsorAddress, watched, {
    window, gas, gasPrice: maxFee,
  });
  const result = evaluate(report, {
    min_vault_wei: floor,
    gas_units: gasUnits,
    min_calls: safeInteger(args, "min_calls", 10, 0),
  });
  const output = {
    ...report,
    status: result.status,
    vault_reason: result.vault_reason,
    water_level_wei: result.water_level_wei,
    gas_units: gasUnits,
    water_level_note: "The water level is an estimate: the gas-price cap times gas_units. It is not read from the sponsor.",
    alerts: result.alerts,
  };
  if (result.status === "UNKNOWN") throw new ToolFailure(output);
  return output;
}

const HANDLERS = Object.freeze({
  preflight: toolPreflight,
  explain: toolExplain,
  size: toolSize,
  budget: toolBudget,
  watch: toolWatch,
});

function toolResult(text, isError = false) {
  return {content: [{type: "text", text}], isError};
}

async function callTool(rpc, name, args) {
  try {
    return toolResult(toJson(await HANDLERS[name](rpc, args), 2));
  } catch (error) {
    if (error instanceof ToolFailure) return toolResult(toJson(error.payload, 2), true);
    if (error instanceof ToolError) return toolResult(error.message, true);
    if (error instanceof RpcError) return toolResult(`RPC error: ${error.code}: ${error.message}`.slice(0, 300), true);
    return toolResult(`internal error: ${error?.constructor?.name || "Error"}`, true);
  }
}

function error(id, code, message) {
  return {jsonrpc: "2.0", id, error: {code, message}};
}

export async function handleRequest(request, rpc) {
  if (!request || typeof request !== "object" || Array.isArray(request) ||
      request.jsonrpc !== "2.0" || typeof request.method !== "string") {
    return error(request && typeof request === "object" ? request.id ?? null : null, -32600, "invalid request");
  }
  if (!Object.hasOwn(request, "id")) return null;
  const id = request.id;
  const params = request.params;
  if (params !== undefined && params !== null &&
      (typeof params !== "object" || Array.isArray(params))) {
    return error(id, -32602, "params must be an object");
  }
  const values = params || {};
  if (request.method === "initialize") {
    const version = values.protocolVersion;
    return {
      jsonrpc: "2.0",
      id,
      result: {
        protocolVersion: typeof version === "string" && version
          ? version : FALLBACK_PROTOCOL_VERSION,
        capabilities: {tools: {}},
        serverInfo: {name: "gasreef", version: "0.4.2"},
        instructions: "Read-only Gasreef tools for Pharos sponsored transactions. The server holds no key and sends nothing.",
      },
    };
  }
  if (request.method === "ping") return {jsonrpc: "2.0", id, result: {}};
  if (request.method === "tools/list") return {jsonrpc: "2.0", id, result: {tools: TOOLS}};
  if (request.method === "tools/call") {
    const name = values.name;
    if (typeof name !== "string" || !Object.hasOwn(HANDLERS, name)) {
      return error(id, -32602, `unknown tool: ${String(name).slice(0, 60)}`);
    }
    const args = values.arguments ?? {};
    if (!args || typeof args !== "object" || Array.isArray(args)) {
      return {jsonrpc: "2.0", id, result: toolResult("arguments must be an object", true)};
    }
    return {jsonrpc: "2.0", id, result: await callTool(rpc, name, args)};
  }
  return error(id, -32601, `method not found: ${request.method.slice(0, 60)}`);
}

export async function handleLine(line, rpc) {
  let request;
  try {
    request = JSON.parse(line);
  } catch {
    return JSON.stringify(error(null, -32700, "parse error"));
  }
  if (Array.isArray(request)) {
    if (!request.length) return JSON.stringify(error(null, -32600, "empty batch"));
    const responses = (await Promise.all(request.map(item => handleRequest(item, rpc))))
      .filter(response => response !== null);
    return responses.length ? JSON.stringify(responses) : null;
  }
  const response = await handleRequest(request, rpc);
  return response === null ? null : JSON.stringify(response);
}

export function createMcpRpc(env = process.env) {
  return makeRpc(env.GASREEF_RPC_URL || PUBLIC_RPC);
}
