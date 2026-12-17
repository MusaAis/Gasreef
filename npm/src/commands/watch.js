import {toJson} from "../json.js";
import {SPONSORS} from "../networks.js";
import {collect, evaluate, formatReport, formatStatus} from "../watch.js";
import {advise} from "../gas.js";
import {DEFAULT_GAS_UNITS} from "../vault.js";

export async function run(argv, io) {
  const options = {accounts: {}, window: 5000, gasPrice: 1_000_000_000n};
  let sponsorName = "challenge";
  let json = false;
  for (let i = 0; i < argv.length; i++) {
    const token = argv[i];
    if (token === "--json") json = true;
    else if (token === "--sponsor") sponsorName = argv[++i];
    else if (token === "--block") options.block = Number(argv[++i]);
    else if (token === "--window") options.window = Number(argv[++i]);
    else if (token === "--gas") options.gas = Number(argv[++i]);
    else if (token === "--max-fee") options.gasPrice = BigInt(argv[++i]);
    else if (token === "--gas-price") options.gasPrice = BigInt(argv[++i]);
    else if (token === "--gas-units") options.gas_units = BigInt(argv[++i]);
    else if (token === "--min-calls") options.min_calls = Number(argv[++i]);
    else if (token === "--min-vault") options.min_vault_wei = BigInt(argv[++i]) * 10n ** 18n;
    else if (token === "--allow-empty") {
      options.allow_empty = [...(options.allow_empty || []), argv[++i]];
    }
    else if (token === "--account") {
      const [label, address] = argv[++i].split("=", 2);
      if (!label || !/^0x[0-9a-f]{40}$/i.test(address || "")) {
        throw new TypeError("--account must be LABEL=0x followed by 40 hex digits");
      }
      options.accounts[label] = address;
    } else {
      io.err(`watch: unknown option ${token}\n`);
      return 2;
    }
  }
  const sponsor = SPONSORS[sponsorName] || sponsorName;
  options.gas ||= advise(sponsor, null).gas_limit;
  const report = await collect(io.rpc, sponsor, options.accounts, options);
  const result = evaluate(report, options);
  const watch = {...result, gas_units: options.gas_units ?? DEFAULT_GAS_UNITS};
  const output = {
    ...report,
    alerts: result.alerts,
    status: result.status,
    watch,
  };
  if (json) io.out(toJson(output, 2) + "\n");
  else {
    io.out(`${formatReport(report)}\n${formatStatus(result)}\n`);
    for (const alert of result.alerts) io.out(`alert: ${alert}\n`);
  }
  return result.exit_code;
}
