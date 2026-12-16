import fs from "node:fs";
import path from "node:path";
import {audit, formatReport} from "../audit.js";
import {parseJson, toJson} from "../json.js";
import {SPONSORS} from "../networks.js";

export async function run(argv, io) {
  let replay = io.replay;
  let json = false;
  let sponsorName;
  let fromBlock = null;
  let toBlock = null;
  let txs = [];
  let blocks = [];
  let selected = false;
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === "--replay") replay = argv[++i];
    else if (argv[i] === "--json") json = true;
    else if (argv[i] === "--sponsor") sponsorName = argv[++i];
    else if (argv[i] === "--from-block") { fromBlock = Number(argv[++i]); selected = true; }
    else if (argv[i] === "--to-block") { toBlock = Number(argv[++i]); selected = true; }
    else if (argv[i] === "--tx") { txs.push(...argv[++i].split(",")); selected = true; }
    else if (argv[i] === "--blocks") { blocks.push(...argv[++i].split(",").map(Number)); selected = true; }
  }
  if (replay && !selected) {
    const record = parseJson(fs.readFileSync(path.join(replay, "rpc.json"), "utf8"));
    const saved = record.request;
    if (!saved || typeof saved !== "object") throw new Error("the record holds no request, so select what to audit");
    fromBlock = saved.from_block ?? null;
    toBlock = saved.to_block ?? null;
    txs = saved.txs || [];
    blocks = saved.blocks || [];
    sponsorName ||= saved.sponsor;
  }
  if ((fromBlock === null) !== (toBlock === null)) throw new TypeError("--from-block and --to-block are used together");
  if (fromBlock !== null && fromBlock > toBlock) throw new TypeError("--from-block is above --to-block");
  if (fromBlock === null && txs.length === 0 && blocks.length === 0) {
    throw new TypeError("select --from-block with --to-block, --tx or --blocks");
  }
  const sponsor = SPONSORS[sponsorName || "challenge"] || sponsorName || SPONSORS.challenge;
  const report = await audit(io.rpc, sponsor, fromBlock, toBlock, txs, blocks);
  io.out(json ? toJson(report, 2) + "\n" : `${formatReport(report)}\n`);
  return report.all_matched ? 0 : 1;
}
