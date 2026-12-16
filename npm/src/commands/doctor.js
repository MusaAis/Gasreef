import {addrWord, parseWords} from "../abi.js";
import {CHAIN_ID, SELECTORS, SPONSORS} from "../networks.js";
import {toJson} from "../json.js";

function parse(argv) {
  const options = {accounts: []};
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === "--json") options.json = true;
    else if (argv[i] === "--account") options.accounts.push(argv[++i]);
  }
  return options;
}

export async function run(argv, io) {
  const options = parse(argv);
  const start = Date.now();
  const [chainHex, blockHex] = await Promise.all([
    io.rpc.call("eth_chainId"),
    io.rpc.call("eth_blockNumber"),
  ]);
  const chainId = Number.parseInt(chainHex, 16);
  const block = Number.parseInt(blockHex, 16);
  const accounts = [];
  for (const address of options.accounts) {
    if (!/^0x[0-9a-f]{40}$/i.test(address)) throw new TypeError(`invalid account address: ${address}`);
    const [proof, allowance] = await Promise.all([
      io.rpc.call("eth_getProof", [address, [], "latest"]),
      io.rpc.call("eth_call", [
        {to: SPONSORS.warmup, data: SELECTORS.allowance_of + addrWord(address)},
        "latest",
      ]),
    ]);
    const words = parseWords(allowance);
    accounts.push({
      address,
      exists: proof?.isExist ?? null,
      balance_wei: proof?.balance ? BigInt(proof.balance) : null,
      warmup_allowance_wei: words[0] ?? null,
      warmup_period: words[1] ?? null,
    });
  }
  const report = {version: "0.4.0", chain_id: chainId, expected_chain_id: CHAIN_ID,
    block, latency_ms: Date.now() - start, accounts};
  if (options.json) io.out(toJson(report, 2) + "\n");
  else {
    io.out(`gasreef ${report.version}\nrpc: chainId ${chainId} ${chainId === CHAIN_ID ? "(expected)" : `(UNEXPECTED, expected ${CHAIN_ID})`}  block: ${block}  latency: ${report.latency_ms} ms\n`);
    for (const [index, account] of accounts.entries()) {
      io.out(`account ${index + 1}: ${account.address}  exists=${account.exists}  balance=${account.balance_wei ?? "n/a"} wei  faucet allowance=${account.warmup_allowance_wei ?? "n/a"} wei\n`);
    }
  }
  return chainId === CHAIN_ID ? 0 : 2;
}
