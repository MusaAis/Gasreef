import test from "node:test";
import assert from "node:assert";
import { readFileSync } from "node:fs";
import { SEL, check, encode, pool, predict } from "../check.js";

const fx = JSON.parse(readFileSync(new URL("../fixtures/predict.json", import.meta.url)));
const big = x => (x === null || x === undefined ? null : BigInt(x));

test("encoding", () => assert.equal(encode(SEL.willPay, fx.sender, 3n, 1n), fx.encoded));
for (const c of fx.cases) test(c.name, () => {
  const f = c.facts;
  assert.equal(predict({ exists: f.account_exists, willpay: big(f.willpay),
    decision: f.decision ?? null, allowance: big(f.allowance_remaining),
    cap: big(f.vault_cap), maxFee: BigInt(f.max_fee), gas: BigInt(f.gas_limit),
    estimate: big(f.estimated_gas), measured: big(f.measured_gas),
    reverts: f.app_call_reverts ?? null }).outcome, c.outcome);
});

const down = async m => {
  if (m === "eth_getTransactionCount") return "0x0";
  throw new Error("down");
};
test("failed reads give UNKNOWN", async () => {
  assert.equal((await check(down, fx.sender, 1n)).outcome, "UNKNOWN");
});
test("failed pool reads stay empty", async () => {
  assert.deepEqual(await pool(down), { locked: null, cap: null, exit: null, paused: null });
});
