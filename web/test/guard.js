import test from "node:test";
import assert from "node:assert";
import { readFileSync } from "node:fs";
import { TOTAL_CHECKS, check, classifySimError, judgePool, judgeVault } from "../check.js";

const load = n => JSON.parse(readFileSync(new URL(`../fixtures/${n}`, import.meta.url)));
const big = x => (x === null ? null : BigInt(x));

for (const c of load("sim.json"))
  test(`classify ${c.code} ${c.message}`, () =>
    assert.equal(classifySimError(c.code, c.message), c.status));

for (const c of load("vault.json"))
  test(`vault ${c.locked_wei} at ${c.cap_wei}: ${c.reason}`, () => {
    const v = judgeVault(BigInt(c.locked_wei), BigInt(c.cap_wei), BigInt(c.exit_wei),
      c.paused, undefined, big(c.min_vault_wei));
    assert.deepEqual([v.status, v.reason], [c.status, c.reason]);
  });

test("negative vault input throws", () =>
  assert.throws(() => judgeVault(1n, -1n), RangeError));

const fx = load("predict_new.json");
const fake = answers => async (method, params) => {
  const key = method !== "eth_call" ? method
    : params[0].payer ? "eth_call:sponsored" : `eth_call:${params[0].data.slice(0, 10)}`;
  const a = answers[key];
  if (a.error) throw Object.assign(new Error(a.error.message), { code: a.error.code });
  return a.result;
};

for (const c of fx.cases) test(`checklist: ${c.name}`, async () => {
  const r = await check(fake({ ...fx.base, ...c.answers }), fx.sender, BigInt(fx.n));
  assert.equal(r.outcome, c.outcome);
  assert.deepEqual(Object.fromEntries(r.checks.map(x => [x.id, x.status])), c.checks);
  for (const x of r.checks) assert.equal(x.fix === null, x.status === "PASS", x.id);
});

test("the page runs all 11 checks, in checklist order", async () => {
  const r = await check(fake(fx.base), fx.sender, 1n);
  assert.equal(TOTAL_CHECKS, 11);
  assert.deepEqual(r.checks.map(x => x.id), Object.keys(fx.cases[0].checks));
});

test("nonce uses the pending tag; only the sponsored simulation carries gas", async () => {
  const seen = { gas: [] };
  const inner = fake(fx.base);
  await check((m, p) => {
    if (m === "eth_getTransactionCount") seen.tag = p[1];
    if (m === "eth_call" && p[0].data.startsWith("0xa444f5e9"))
      seen.gas.push([p[0].gas, Boolean(p[0].payer)]);
    return inner(m, p);
  }, fx.sender, 1n);
  assert.deepEqual(seen, { tag: "pending", gas: [[undefined, false], ["0x249f0", true]] });
});

test("a transport error never reads as a revert", async () => {
  const inner = fake(fx.base);
  const r = await check(async (m, p) => {
    if (m === "eth_call" && p[0].data.startsWith("0xa444f5e9"))
      throw Object.assign(new Error("request failed (revert)"), { transport: true });
    return inner(m, p);
  }, fx.sender, 1n);
  assert.equal(r.outcome, "UNKNOWN");
});

const PROS = 10n ** 18n;
const reading = over => ({ locked: 100n * PROS, cap: 20000000000n, exit: 0n,
  paused: false, ...over });

test("pool: 100 PROS at a 20 gwei cap is BLOCKED", () =>
  assert.equal(judgePool(reading()).status, "BLOCKED"));
test("pool: the gas units setting moves the water level", () =>
  assert.equal(judgePool(reading(), 1000000000n).status, "OK"));
test("pool: a paused sponsor is BLOCKED", () =>
  assert.equal(judgePool(reading({ paused: true })).status, "BLOCKED"));
test("pool: a missing value is UNKNOWN", () => {
  assert.equal(judgePool(reading({ locked: null })).status, "UNKNOWN");
  assert.equal(judgePool(reading({ locked: 1000n * PROS, paused: null })).status, "UNKNOWN");
});
