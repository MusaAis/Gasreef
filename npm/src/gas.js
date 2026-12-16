import {SPONSORS} from "./networks.js";

export const MARGIN = 1.2;
export const FALLBACK_GAS = 60_000;

export const MEASURED = Object.freeze({
  [SPONSORS.warmup.toLowerCase()]: {
    description: "FaucetSponsor, self-send",
    samples: [
      ["0xc6468be6db73b359786de9a11a3c879127bb4c69739dd06dc5e7d65098d8ffff", 58730],
      ["0x80afe95811db142d76035318406ef190a281d78d3199a862b338071b256795bd", 41995],
      ["0x00c363bafe0fec329f0fec4ca2e9b040af55e39251a97278c690bfc0f9fd0824", 41995],
      ["0xd0277526f9b504007839d4ffe487696adf3ffc4a9fef6389f3a8893bc9e61d2e", 41995],
    ],
  },
  [SPONSORS.core.toLowerCase()]: {
    description: "TargetedSponsor, reference app run(1)",
    samples: [["0x3cebffcb1df0f09f2f558236f5a5b92282c7347d072c98e69098778cd2b92855", 36575]],
  },
  [SPONSORS.challenge.toLowerCase()]: {
    description: "ChallengeSponsor, reference app run(1) and run(0)",
    samples: [
      ["0x58702c67f84cc78e14590c79c788cefc0acf2e5956a5f4b6337217fa545ac06d", 34266],
      ["0x15143c4bce7b569e83bd0bf05329555e3d49f72ebffe5bb96424a41a698319ff", 34233],
    ],
  },
});

export function measuredMax(sponsor) {
  const row = MEASURED[sponsor.toLowerCase()];
  return row ? Math.max(...row.samples.map(([, gas]) => gas)) : null;
}

export function recommendGas(baseline, margin = MARGIN, cap = null) {
  const gas = Math.ceil(Number(baseline) * margin);
  return cap ? Math.min(gas, Number(cap)) : gas;
}

export function advise(sponsor, estimate, margin = MARGIN, cap = null) {
  const measured = measuredMax(sponsor);
  const baseline = Math.max(Number(estimate || 0), measured || FALLBACK_GAS);
  return {
    estimate,
    measured,
    baseline,
    gas_limit: recommendGas(baseline, margin, cap),
  };
}

export async function verifySamples(rpc, samples) {
  const result = [];
  for (const [hash, expected] of samples) {
    const receipt = await rpc.call("eth_getTransactionReceipt", [hash]);
    if (!receipt) {
      result.push([hash, expected, null, "SKIP"]);
      continue;
    }
    const used = Number.parseInt(receipt.gasUsed, 16);
    result.push([hash, expected, used,
      used === expected && receipt.type === "0x53" ? "PASS" : "FAIL"]);
  }
  return result;
}
