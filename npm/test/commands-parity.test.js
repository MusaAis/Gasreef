import assert from "node:assert/strict";
import test from "node:test";
import {main} from "../src/cli.js";
import {fixture, normalizeFixture, rpcFor} from "./helpers/fixtures.js";

async function assertCommandFixture(scenario) {
  const stdout = [];
  const stderr = [];
  const status = await main(scenario.input.argv, {
    out: text => stdout.push(text),
    err: text => stderr.push(text),
    env: {},
    rpc: rpcFor(scenario),
  });
  assert.equal(status, scenario.expect.exit, `${scenario.name}: ${stderr.join("")}`);
  assert.deepEqual(
    normalizeFixture(JSON.parse(stdout.join(""))),
    normalizeFixture(scenario.expect.json),
    scenario.name,
  );
}

test("size command matches the shared behavior fixtures", async () => {
  for (const scenario of fixture("sizer.json").cases) await assertCommandFixture(scenario);
});

test("explain command matches the shared behavior fixtures", async () => {
  for (const scenario of fixture("explain.json").cases) await assertCommandFixture(scenario);
});

test("watch command matches its shared recorded-run fixture", async () => {
  const scenario = fixture("watch.json").cases.find(item => item.name === "watch-challenge-recorded");
  const argv = [
    ...scenario.input.argv,
    ...scenario.expect.json.accounts.flatMap(account =>
      ["--account", `${account.label}=${account.address}`]),
  ];
  await assertCommandFixture({...scenario, input: {...scenario.input, argv}});
});
