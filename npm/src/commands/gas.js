import {MEASURED, recommendGas, verifySamples} from "../gas.js";
import {toJson} from "../json.js";

function pros(wei) {
  return `${(Number(wei) / 1e18).toFixed(9)} PROS`;
}

export async function run(argv, io) {
  let margin = 1.2;
  let verify = true;
  let json = false;
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === "--margin") margin = Number(argv[++i]);
    else if (argv[i] === "--no-verify") verify = false;
    else if (argv[i] === "--json") json = true;
  }
  const rows = [];
  let mismatches = 0;
  for (const [sponsor, data] of Object.entries(MEASURED)) {
    const measured = Math.max(...data.samples.map(([, gas]) => gas));
    const gasLimit = recommendGas(measured, margin);
    const row = {
      sponsor,
      description: data.description,
      measured,
      margin,
      gas_limit: gasLimit,
      reservation_wei: BigInt(gasLimit) * 1_000_000_000n,
      receipts: [],
    };
    if (verify) {
      row.receipts = await verifySamples(io.rpc, data.samples);
      mismatches += row.receipts.filter(([, , , status]) => status === "FAIL").length;
    }
    rows.push(row);
  }
  if (json) {
    io.out(toJson({rows}, 2) + "\n");
    return mismatches ? 2 : 0;
  }
  for (const row of rows) {
    io.out(`${row.description}  ${row.sponsor}\n`);
    io.out(`  highest measured gas used ${row.measured}; ${margin}x = ${row.gas_limit} gas; reservation at 1 gwei ${pros(row.reservation_wei)}\n`);
    for (const [hash, expected, actual, status] of row.receipts) {
      io.out(`  ${status.padEnd(4)}  ${hash}  recorded ${expected}, chain ${actual ?? "None"}\n`);
    }
  }
  return mismatches ? 2 : 0;
}
