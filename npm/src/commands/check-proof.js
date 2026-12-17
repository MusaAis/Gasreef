import fs from "node:fs";
import path from "node:path";
import { checkProof, renderJson, runForRecord } from "../checkproof.js";

export async function run(argv, io) {
  let replay = io.replay;
  let json = false;
  let history = true;
  let proof;
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === "--replay") replay = argv[++i];
    else if (argv[i] === "--json") json = true;
    else if (argv[i] === "--no-history") history = false;
    else if (!argv[i].startsWith("--")) proof = argv[i];
  }
  if (!proof) {
    const files = fs.existsSync("proof")
      ? fs.readdirSync("proof").filter(name => /^run-.*\.json$/.test(name)).sort()
      : [];
    const paths = files.map(name => path.join("proof", name));
    proof = (replay && runForRecord(paths, replay)) || paths.at(-1) || null;
  }
  if (!proof) {
    io.err("check-proof: no proof file found\n");
    return 1;
  }
  const report = await checkProof(proof, {replay, rpc: io.rpc, history});
  io.out(json ? renderJson(report) : `summary: ${report.passed} PASS, ${report.failed} FAIL, ${report.skipped} SKIP\n`);
  return report.failed ? 2 : 0;
}
