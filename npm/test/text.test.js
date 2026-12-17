import assert from "node:assert/strict";
import {execFileSync, spawnSync} from "node:child_process";
import test from "node:test";
import {main} from "../src/cli.js";
import {formatExplanation} from "../src/format.js";
import {explainTransaction} from "../src/explain.js";
import {fixture, rpcFor} from "./helpers/fixtures.js";

const python = `
import json, sys
from gasreef.explain import explain, format_explanation
class R:
    def __init__(self, answers): self.answers = answers
    def call(self, method, params=None):
        return self.answers[json.dumps([method, params or []], sort_keys=True)]
data = json.load(sys.stdin)
print(format_explanation(explain(R(data["answers"]), data["hash"])), end="")
`;
const interpreter = "../.venv/bin/python";
const havePython = spawnSync(interpreter, ["-c", "import gasreef"], {cwd: ".."}).status === 0
  || spawnSync(interpreter, ["-c", "import gasreef"]).status === 0;

test("explain prints the same text as the Python command", {skip: !havePython}, async () => {
  for (const scenario of fixture("explain.json").cases) {
    const argv = scenario.input.argv;
    if (argv.includes("--sponsor")) continue;
    const hash = argv.find(item => item.startsWith("0x"));
    const inner = rpcFor(scenario);
    const answers = {};
    const rpc = {call: async (method, params = []) => {
      const value = await inner.call(method, params);
      answers[JSON.stringify([method, params]).replaceAll('","', '", "')] = value;
      return value;
    }};
    const text = formatExplanation(await explainTransaction(rpc, hash));
    const script = python.replace("json.dumps([method, params or []], sort_keys=True)",
      "json.dumps([method, params or []], separators=(',', ':'))");
    const normal = Object.fromEntries(Object.entries(answers)
      .map(([key, value]) => [JSON.stringify(JSON.parse(key)), value]));
    const expected = execFileSync(interpreter, ["-c", script],
      {input: JSON.stringify({answers: normal, hash}), encoding: "utf8"});
    assert.equal(text, expected, scenario.name);
  }
});

test("usage errors exit 2", async () => {
  const io = {out: () => {}, err: () => {}, env: {}, rpc: {call: async () => null}};
  for (const argv of [[], ["explain"], ["watch", "--bogus"]]) {
    assert.equal(await main(argv, io), 2, argv.join(" "));
  }
});
