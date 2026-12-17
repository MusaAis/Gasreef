import {formatPreflight} from "../format.js";
import {word} from "../abi.js";
import {preflight, buildContext} from "../preflight.js";
import {SPONSORS, SELECTORS, ADDRESSES} from "../networks.js";
import {toJson} from "../json.js";

function bytes(hex) {
  const body = hex.replace(/^0x/, "");
  if (body.length % 2 || !/^[0-9a-f]*$/i.test(body)) throw new TypeError("invalid hex data");
  return Uint8Array.from(body.match(/.{2}/g)?.map(part => parseInt(part, 16)) || []);
}

function args(argv) {
  const out = {sponsor: "challenge", gas: 150_000, maxFee: 1_000_000_000n,
    gasUnits: 20_000_000_000n, value: 0n, appRun: null, payerData: new Uint8Array()};
  for (let i = 0; i < argv.length; i++) {
    const token = argv[i];
    if (token === "--json") out.json = true;
    else if (token === "--sponsor") out.sponsor = argv[++i];
    else if (token === "--from") out.sender = argv[++i];
    else if (token === "--gas") out.gas = Number(argv[++i]);
    else if (token === "--max-fee") out.maxFee = BigInt(argv[++i]);
    else if (token === "--gas-units") out.gasUnits = BigInt(argv[++i]);
    else if (token === "--value") out.value = BigInt(argv[++i]);
    else if (token === "--app-run") out.appRun = BigInt(argv[++i]);
    else if (token === "--to") out.to = argv[++i];
    else if (token === "--data") out.data = argv[++i];
    else if (token === "--payer-data") out.payerData = bytes(argv[++i]);
    else if (token === "--nonce") out.nonce = Number(argv[++i]);
    else if (token === "--min-vault") out.minVault = BigInt(argv[++i]) * 10n ** 18n;
  }
  return out;
}

function callFrom(options) {
  const to = options.to || ADDRESSES.reference_app;
  let data;
  if (options.data) data = bytes(options.data);
  else if (options.appRun !== null) data = bytes(SELECTORS.app_run + word(options.appRun));
  else data = new Uint8Array();
  return {to, value: options.value, data};
}

function exitCode(outcome) {
  if (outcome === "SPONSORED_OK") return 0;
  if (outcome === "UNKNOWN") return 4;
  return 2;
}

export async function run(argv, io) {
  const options = args(argv);
  if (!options.sender) {
    io.err("preflight: --from is required");
    return 4;
  }
  const sponsor = SPONSORS[options.sponsor] || options.sponsor;
  const [nonce] = await import("../preflight.js").then(({resolveNonce}) =>
    resolveNonce(io.rpc, options.sender, options.nonce));
  const ctx = buildContext(options.sender, nonce, options.gas, options.maxFee,
    [callFrom(options)], 0, options.payerData);
  const result = await preflight(io.rpc, ctx, sponsor, {
    nonce: options.nonce,
    gasUnits: options.gasUnits,
    minVaultWei: options.minVault,
  });
  const output = {
    sender: options.sender,
    sponsor,
    nonce: result.ctx.nonce,
    facts: result.facts,
    outcome: result.verdict.outcome,
    reasons: result.verdict.reasons,
    headline: result.headline,
    checks: result.checks,
  };
  if (options.json) io.out(toJson(output, 2) + "\n");
  else io.out(`${formatPreflight(output)}\n`);
  return exitCode(result.verdict.outcome);
}
