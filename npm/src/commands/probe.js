import {resolveNonce} from "../preflight.js";
import {findGasCap, probePolicy, summarize} from "../probe.js";
import {SPONSORS} from "../networks.js";
import {makeCall} from "../sizer.js";

export async function run(argv, io) {
  let sender;
  let label = "A";
  let sponsorName = "challenge";
  const accounts = {};
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === "--from") sender = argv[++i];
    else if (argv[i] === "--label") label = argv[++i];
    else if (argv[i] === "--sponsor") sponsorName = argv[++i];
    else if (argv[i] === "--account") {
      const [name, address] = argv[++i].split("=", 2);
      if (!name || !/^0x[0-9a-f]{40}$/i.test(address || "")) {
        throw new TypeError("--account must be LABEL=0x followed by 40 hex digits");
      }
      accounts[name] = address;
    }
  }
  if (!sender || !/^0x[0-9a-f]{40}$/i.test(sender)) {
    io.err("probe: --from must be a public 20-byte address\n");
    return 1;
  }
  accounts[label] = sender;
  const sponsor = SPONSORS[sponsorName] || sponsorName;
  const [nonce] = await resolveNonce(io.rpc, sender);
  io.out(`probing sponsor ${sponsor} with willPay (eth_call only, nothing sent)\n`);
  const rows = await probePolicy(io.rpc, sponsor, label, accounts, nonce);
  for (const row of rows) {
    const decision = row.result === 1n ? "APPROVE" : row.result === 0n ? "REJECT " : "ERROR  ";
    io.out(`  ${decision}  ${row.name}\n`);
  }
  const [low, high] = await findGasCap(
    io.rpc, sponsor, sender, nonce,
    [makeCall({appRun: 1})],
    1_000_000_000n,
  );
  if (low === null) io.out("gas cap search: even 100000 gas is rejected for the baseline call\n");
  else if (high === null) io.out(`gas cap search: accepted up to at least ${low} gas\n`);
  else io.out(`gas cap search: largest accepted ~${low}, smallest rejected ~${high}\n`);
  io.out("findings:\n");
  for (const line of summarize(rows, [low, high])) io.out(`  - ${line}\n`);
  return 0;
}
