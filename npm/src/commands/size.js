import {SPONSORS} from "../networks.js";
import {makeCall, sizeRequest} from "../sizer.js";
import {toJson} from "../json.js";

function bytes(hex) {
  const body = hex.replace(/^0x/, "");
  if (body.length % 2 || !/^[0-9a-f]*$/i.test(body)) throw new TypeError("invalid hex data");
  return Uint8Array.from(body.match(/.{2}/g)?.map(byte => parseInt(byte, 16)) || []);
}

function parse(argv) {
  const options = {sponsor: "challenge", gas: 100_000, maxFee: 1_000_000_000n,
    margin: 1.2, gasUnits: 20_000_000_000n, value: 0n};
  for (let i = 0; i < argv.length; i++) {
    const token = argv[i];
    if (token === "--json") options.json = true;
    else if (token === "--from") options.sender = argv[++i];
    else if (token === "--sponsor") options.sponsor = argv[++i];
    else if (token === "--gas") options.gas = Number(argv[++i]);
    else if (token === "--max-fee") options.maxFee = BigInt(argv[++i]);
    else if (token === "--gas-margin") options.margin = Number(argv[++i]);
    else if (token === "--gas-units") options.gasUnits = BigInt(argv[++i]);
    else if (token === "--app-run") options.appRun = BigInt(argv[++i]);
    else if (token === "--nonce") options.nonce = Number(argv[++i]);
    else if (token === "--to") options.to = argv[++i];
    else if (token === "--value") options.value = BigInt(argv[++i]);
    else if (token === "--data") options.data = argv[++i];
    else if (token === "--payer-data") options.payerData = bytes(argv[++i]);
  }
  return options;
}

export async function run(argv, io) {
  const options = parse(argv);
  if (!options.sender) {
    io.err("size: --from is required\n");
    return 4;
  }
  const sponsor = SPONSORS[options.sponsor] || options.sponsor;
  const report = await sizeRequest(io.rpc, options.sender, sponsor, makeCall(options), options);
  io.out(toJson(report, 2) + "\n");
  if (report.recommended) return 0;
  return report.outcome === "UNKNOWN" ? 4 : 2;
}
