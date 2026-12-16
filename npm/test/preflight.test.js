import assert from "node:assert/strict";
import test from "node:test";
import {main} from "../src/cli.js";
import {fixture, normalizeFixture, rpcFor} from "./helpers/fixtures.js";

test("preflight matches the shared behavior fixtures", async () => {
  for (const scenario of fixture("checks.json").cases) {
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
});
