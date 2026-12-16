import assert from "node:assert/strict";
import test from "node:test";
import {COMMANDS, main} from "../src/cli.js";
import {fixture} from "./helpers/fixtures.js";

test("the Node command registry matches the shared fixture", () => {
  const expected = fixture("cli.json").cases[0].expect;
  assert.deepEqual(COMMANDS, expected.commands);
});

test("key-handling commands remain explicitly Python-only", async () => {
  for (const command of ["send", "verify", "scan"]) {
    const errors = [];
    const status = await main([command], {
      out: () => {},
      err: text => errors.push(text),
      env: {},
    });
    assert.equal(status, 2);
    assert.match(errors.join(""), /Python package only/);
  }
});
