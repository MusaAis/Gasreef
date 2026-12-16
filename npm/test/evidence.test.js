import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import {main} from "../src/cli.js";
import {checkLedger, checkProof} from "../src/checkproof.js";
import {parseJson} from "../src/json.js";
import {ROOT} from "./helpers/fixtures.js";
import {fixture, normalizeFixture} from "./helpers/fixtures.js";

test("audit replay recomputes the recorded report", async () => {
  const expected = parseJson(fs.readFileSync(path.join(ROOT, "proof/audit/report.json"), "utf8"));
  const scenario = fixture("audit.json").cases[0];
  const argv = [...scenario.input.argv];
  argv[argv.indexOf("--replay") + 1] = path.join(ROOT, "proof/audit");
  argv.push("--json");
  const output = [];
  const errors = [];
  const status = await main(argv, {
    out: text => output.push(text),
    err: text => errors.push(text),
    env: {},
  });
  assert.equal(status, 0, errors.join(""));
  assert.deepEqual(
    normalizeFixture(parseJson(output.join(""))),
    normalizeFixture(expected),
  );
});

test("check-proof ledger validates recorded default evidence", () => {
  for (const name of ["run-20261211T174630Z.json", "run-20261214T214457Z.json"]) {
    const evidence = parseJson(fs.readFileSync(path.join(ROOT, "proof", name), "utf8"));
    const checks = checkLedger(evidence);
    assert.ok(checks.every(check => check.status === "PASS"), name);
  }
});

test("check-proof replay verifies signed transactions and recorded evidence", async () => {
  const report = await checkProof(
    path.join(ROOT, "proof/run-20261211T174630Z.json"),
    {replay: path.join(ROOT, "proof/replay")},
  );
  assert.equal(report.failed, 0);
  assert.equal(report.passed, 85);
  assert.equal(report.skipped, 0);
});
