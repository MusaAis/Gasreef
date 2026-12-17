import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import {fileURLToPath} from "node:url";
import * as gasreef from "../src/index.js";
import {ROOT} from "./helpers/fixtures.js";

const here = path.dirname(fileURLToPath(import.meta.url));

test("package metadata and bundled constants stay aligned with shared fixtures", () => {
  const packageRoot = path.resolve(here, "..");
  const manifest = JSON.parse(fs.readFileSync(path.join(packageRoot, "package.json"), "utf8"));
  const bundled = JSON.parse(fs.readFileSync(path.join(packageRoot, "fixtures/shared/constants.json"), "utf8"));
  const shared = JSON.parse(fs.readFileSync(path.join(ROOT, "fixtures/shared/constants.json"), "utf8"));

  assert.equal(manifest.version, "0.4.3");
  assert.deepEqual(bundled, shared);
  assert.equal(gasreef.CHAIN_ID, shared.cases[0].expect.chain_id);
  assert.equal(typeof gasreef.preflight, "function");
  assert.equal(typeof gasreef.handleRequest, "function");
});
