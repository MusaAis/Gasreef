import assert from "node:assert/strict";
import test from "node:test";
import {classify, predict} from "../src/decide.js";
import {advise, recommendGas} from "../src/gas.js";
import {classifySimError} from "../src/simclass.js";
import {judgeVault} from "../src/vault.js";
import {evaluate as evaluateWatch} from "../src/watch.js";
import {fixture, normalizeFixture} from "./helpers/fixtures.js";

function assertSame(actual, expected, message) {
  assert.deepEqual(normalizeFixture(actual), normalizeFixture(expected), message);
}

test("gas advice matches the shared fixture set", () => {
  for (const scenario of fixture("gas.json").cases) {
    const input = scenario.input;
    const actual = Object.hasOwn(input, "sponsor")
      ? advise(input.sponsor, input.estimate, input.margin, input.cap)
      : recommendGas(input.baseline, input.margin, input.cap);
    assertSame(actual, scenario.expect, scenario.name);
  }
});

test("prediction and receipt classification match the shared fixtures", () => {
  for (const scenario of fixture("classify.json").cases) {
    const input = scenario.input;
    const actual = input.kind === "predict"
      ? predict(input.facts)
      : classify(input.obs, input.sponsor);
    assertSame(actual, scenario.expect, scenario.name);
  }
});

test("simulation errors match the shared fixture set", () => {
  for (const scenario of fixture("sim.json").cases) {
    const actual = classifySimError(scenario.input.code, scenario.input.message);
    assertSame({status: actual}, scenario.expect, scenario.name);
  }
});

test("vault status matches the shared fixture set", () => {
  for (const scenario of fixture("vault.json").cases) {
    const input = scenario.input;
    const actual = judgeVault(
      BigInt(input.locked_wei),
      BigInt(input.cap_wei),
      BigInt(input.exit_wei),
      input.paused,
      input.gas_units,
      input.min_vault_wei === null ? null : BigInt(input.min_vault_wei),
    );
    assert.equal(actual.status, scenario.expect.status, scenario.name);
    assert.equal(actual.reason, scenario.expect.reason, scenario.name);
  }
});

test("watch evaluation matches the shared fixtures", () => {
  for (const scenario of fixture("watch.json").cases) {
    if (scenario.input.kind !== "evaluate") continue;
    const actual = evaluateWatch(scenario.input.report, scenario.input.options);
    assertSame(actual, scenario.expect, scenario.name);
  }
});
