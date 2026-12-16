import fs from "node:fs";
import path from "node:path";
import {fileURLToPath} from "node:url";
import {makeRpc} from "../../src/rpc.js";
import {Replayer} from "../../src/replay.js";
import {parseJson, normalize} from "../../src/json.js";

const here = path.dirname(fileURLToPath(import.meta.url));
export const ROOT = path.resolve(here, "../../../");
export const FIXTURES = path.join(ROOT, "fixtures/shared");

export function fixture(name) {
  return parseJson(fs.readFileSync(path.join(FIXTURES, name), "utf8"));
}

export function rpcFor(caseData) {
  const record = {
    format: 1,
    request: {},
    entries: caseData.rpc?.entries || [],
  };
  const replay = new Replayer(record);
  return makeRpc("replay", {
    maxRps: 1e9,
    retries: 0,
    transport: replay.transport.bind(replay),
    now: () => 1,
    sleep: async () => {},
  });
}

export function normalizeFixture(value) {
  return normalize(value);
}
