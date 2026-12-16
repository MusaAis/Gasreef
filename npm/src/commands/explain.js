import {explainTransaction} from "../explain.js";
import {toJson} from "../json.js";
import {SPONSORS} from "../networks.js";

export async function run(argv, io) {
  let hash;
  let sponsor = null;
  let json = false;
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === "--json") json = true;
    else if (argv[i] === "--sponsor") sponsor = argv[++i];
    else if (!argv[i].startsWith("--")) hash = argv[i];
  }
  if (!hash) {
    io.err("explain: transaction hash is required\n");
    return 1;
  }
  const result = await explainTransaction(io.rpc, hash, sponsor ? SPONSORS[sponsor] || sponsor : null);
  if (json) io.out(toJson(result, 2) + "\n");
  else io.out(`${result.error || result.verdict.outcome}\n`);
  return result.error ? 1 : 0;
}
