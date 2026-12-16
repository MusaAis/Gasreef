import {policyConfig, remainingBudget} from "../challenge.js";
import {SPONSORS} from "../networks.js";
import {toJson} from "../json.js";

export async function run(argv, io) {
  let sponsorName = "challenge";
  let json = false;
  const accounts = [];
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === "--json") json = true;
    else if (argv[i] === "--sponsor") sponsorName = argv[++i];
    else if (argv[i] === "--account") accounts.push(argv[++i]);
  }
  const sponsor = SPONSORS[sponsorName] || sponsorName;
  const config = await policyConfig(io.rpc, sponsor);
  const budgets = [];
  for (let i = 0; i < accounts.length; i++) {
    const address = accounts[i];
    const remaining = await remainingBudget(io.rpc, sponsor, address);
    const perCall = 150_000n * 1_000_000_000n;
    budgets.push({
      label: `account-${i + 1}`,
      address,
      budget_wei: remaining,
      calls_at_default_request: remaining === null ? null : remaining / perCall,
    });
  }
  const report = {sponsor, config, accounts: budgets};
  if (json) io.out(toJson(report, 2) + "\n");
  else {
    io.out(`sponsor ${sponsor}\n`);
    io.out(`  paused=${config.paused}  allowed target=${config.allowed_target} selector=${config.allowed_selector} max gas limit=${config.max_gas_limit}\n`);
    io.out(`  vault locked=${config.vault_locked_wei ?? "n/a"} wei  gas-price cap=${config.vault_max_gas_price_wei ?? "n/a"} wei  pending exit=${config.vault_pending_exit_wei ?? "n/a"} wei\n`);
    for (const row of budgets) {
      io.out(`  ${row.label} ${row.address}  budget ${row.budget_wei ?? "n/a"} wei = ${row.calls_at_default_request ?? "n/a"} calls at gas 150000 / 1 gwei\n`);
    }
  }
  return 0;
}
