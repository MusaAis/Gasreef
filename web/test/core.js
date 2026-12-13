import test from "node:test";
import assert from "node:assert";
import { readFileSync } from "node:fs";
import { approvals, classify, explain } from "../core.js";

const cases = JSON.parse(readFileSync(new URL("../fixtures/classify.json", import.meta.url)));
for (const c of cases) test(c.name, () => {
  const ev = c.receipt ? approvals(c.receipt) : [];
  const r = classify(c.receipt, ev, c.delta === null ? null : BigInt(c.delta));
  assert.equal(r.outcome, c.outcome);
  assert.equal(r.charge, BigInt(c.charge));
});

test("missing transaction throws", async () => {
  await assert.rejects(explain(async () => null, "0x0"), /not found/);
});

test("failed balance read gives UNKNOWN", async () => {
  const rc = cases.find(c => c.name === "declined").receipt;
  const call = async m => {
    if (m === "eth_getBalance") throw new Error("down");
    return m === "eth_getTransactionReceipt" ? { ...rc, blockNumber: "0x5" } : { from: "0x1" };
  };
  assert.equal((await explain(call, "0x0")).outcome, "UNKNOWN");
});
