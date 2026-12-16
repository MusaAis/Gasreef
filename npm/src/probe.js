import {encodeWillPay, parseWords} from "./abi.js";
import {ADDRESSES} from "./networks.js";
import {buildContext} from "./preflight.js";
import {RpcError} from "./rpc.js";

const dataForRun = value => Uint8Array.from(
  (SELECTORS.app_run + BigInt(value).toString(16).padStart(64, "0"))
    .slice(2).match(/.{2}/g).map(byte => parseInt(byte, 16)),
);
const call = (to, value = 0n, data = new Uint8Array()) => ({to, value: BigInt(value), data});

export async function willPay(rpc, sponsor, ctx) {
  try {
    const result = await rpc.call("eth_call", [
      {from: ctx.sender, to: sponsor, data: encodeWillPay(ctx)},
      "latest",
    ]);
    return parseWords(result)[0] ?? null;
  } catch (error) {
    if (error instanceof RpcError) return null;
    throw error;
  }
}

export async function findGasCap(rpc, sponsor, sender, nonce, calls, maxFee,
  start = 100_000, limit = 100_000_000) {
  const accepted = async gas => (await willPay(
    rpc, sponsor, buildContext(sender, nonce, gas, maxFee, calls),
  )) === 1n;
  if (!await accepted(start)) return [null, start];
  let low = start;
  let high = null;
  while (low < limit) {
    const next = low * 2;
    if (await accepted(next)) low = next;
    else {
      high = next;
      break;
    }
  }
  if (high === null) return [low, null];
  while (high - low > 1000) {
    const middle = Math.floor((low + high) / 2);
    if (await accepted(middle)) low = middle;
    else high = middle;
  }
  return [low, high];
}

export async function probePolicy(rpc, sponsor, label, accounts, nonce, gas = 150_000,
  maxFee = 1_000_000_000n) {
  const sender = accounts[label];
  const baseline = call(ADDRESSES.reference_app, 0n, dataForRun(1));
  const rows = [];
  const ask = async (name, tag, who = sender, calls = [baseline], limit = gas,
    payerData = new Uint8Array()) => {
    const ctx = buildContext(who, nonce, limit, maxFee, calls, 0, payerData);
    rows.push({name, result: await willPay(rpc, sponsor, ctx), tag});
  };
  await ask(`${label}: reference app run(1), gas ${gas}`, "baseline");
  await ask(`${label}: reference app run(0) (app would revert)`, "app_revert", sender,
    [call(ADDRESSES.reference_app, 0n, dataForRun(0))]);
  await ask(`${label}: reference app ping()`, "ping", sender,
    [call(ADDRESSES.reference_app, 0n, Uint8Array.from([0x5c, 0x36, 0xb1, 0x86]))]);
  await ask(`${label}: unknown selector 0xdeadbeef`, "unknown_selector", sender,
    [call(ADDRESSES.reference_app, 0n, Uint8Array.from([0xde, 0xad, 0xbe, 0xef]))]);
  await ask(`${label}: nonzero value 1 wei`, "value", sender,
    [call(ADDRESSES.reference_app, 1n, dataForRun(1))]);
  await ask(`${label}: different target (self)`, "other_target", sender,
    [call(sender, 0n, dataForRun(1))]);
  await ask(`${label}: no call data (self-send)`, "empty", sender, [call(sender)]);
  for (const limit of [30_000, 500_000, 5_000_000]) {
    await ask(`${label}: gas limit ${limit}`, limit >= 500_000 ? "gas_high" : "gas_low",
      sender, [baseline], limit);
  }
  for (const [other, address] of Object.entries(accounts)) {
    if (other === label) continue;
    await ask(`${other} sends run(1)`, "other_sender", address);
    await ask(`${other} claims ${label} via payerData (20 bytes)`, "claim", address,
      [baseline], gas, Uint8Array.from(sender.slice(2).match(/.{2}/g).map(b => parseInt(b, 16))));
    await ask(`${other} claims ${label} via payerData (32 bytes)`, "claim", address,
      [baseline], gas,
      Uint8Array.from(("0".repeat(24) + sender.slice(2)).match(/.{2}/g).map(b => parseInt(b, 16))));
  }
  return rows;
}

export function summarize(rows, gasCap = [null, null]) {
  const groups = new Map();
  for (const row of rows) {
    const values = groups.get(row.tag) || [];
    values.push(row.result);
    groups.set(row.tag, values);
  }
  const approved = tag => groups.has(tag) && groups.get(tag).every(value => value === 1n);
  const rejected = tag => groups.has(tag) && groups.get(tag).every(value => value === 0n);
  const [low, high] = gasCap;
  const results = [];
  if (approved("other_sender")) {
    results.push("willPay approves requests from every sender tested, including accounts with no authorization record; it does not check the sender.");
  }
  if (approved("claim")) {
    results.push("willPay ignores payerData: a claim of another account's identity is not checked by willPay.");
  }
  if (approved("unknown_selector") && approved("ping")) {
    results.push("willPay approves any function selector on the allowlisted target.");
  }
  if (approved("value")) results.push("willPay approves a nonzero value.");
  if (approved("gas_high") && high === null && low) {
    results.push(`No per-call gas cap seen up to ${low} gas. Quota is charged on gas limit x maxFeePerGas, so one request can reserve a very large share of a quota.`);
  } else if (low && high) results.push(`Gas cap: about ${low} gas accepted, about ${high} rejected.`);
  if (rejected("other_target") || rejected("empty")) {
    results.push("willPay rejects targets that are not allowlisted.");
  }
  if (approved("app_revert")) {
    results.push("willPay approves a call that will revert (run(0)); the revert is only visible when the transaction executes.");
  }
  results.push("These are statements about willPay only. A sponsor may be designed this way (for example a target allowlist with no per-sender quota), and the node or registry may enforce more. Compare with the sponsor's documented policy and confirm with a real send.");
  return results;
}
