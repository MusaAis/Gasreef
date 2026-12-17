import {CHAIN_ID, CHECK_IDS} from "./networks.js";
import {BLOCKED, OK, WARN as VAULT_WARN} from "./vault.js";

export const PASS = "PASS";
export const WARN = "WARN";
export const FAIL = "FAIL";
export const UNKNOWN = "UNKNOWN";
export const IDS = CHECK_IDS;
export const SPONSORED_GAS_USED_MAX = 58_730;
export const SPONSORED_GAS_FLOOR = 60_000;

const PRE = "REJECTED_PRE_INCLUSION";
const SPONSOR_DECLINE = "REJECTED_BY_SPONSOR";
const APP_REVERT = "APP_REVERT_QUOTA_BURNED";
const CHARGE_NOTE = "quota is charged on the gas limit x maxFeePerGas ({wei} wei), not on gas used";
const SIM_FIX = "retry; if it repeats, check the RPC endpoint and its rate limit";
const DECISION_FIXES = {
  Paused: "wait until the sponsor is unpaused, or use another sponsor",
  WrongChain: `sign for chain ${CHAIN_ID}`,
  SenderMismatch: "sign with the sender address named in the request",
  NotSingleCall: "send exactly one call",
  WrongTarget: "send the call to the target this sponsor allows",
  NonZeroValue: "set the value to 0",
  WrongSelector: "call the function this sponsor allows",
  GasLimitTooHigh: "lower the gas limit to the sponsor's cap",
  InsufficientBudget: "use an account that has budget, or wait for the budget to refresh",
};
const DECLINE_FIX = "use another sponsor, or send without a sponsor and pay the gas yourself";

export function pros(value) {
  if (value === null || value === undefined) return "n/a";
  const n = BigInt(value);
  const whole = n / 10n ** 18n;
  const fractional = (n % 10n ** 18n).toString().padStart(18, "0").replace(/0+$/, "");
  return fractional ? `${whole}.${fractional}` : `${whole}`;
}

function check(id, status, detail, fix = null, outcome = null, notes = []) {
  if (status !== PASS && fix === null) throw new Error(`check ${id} with status ${status} needs a fix text`);
  const result = {id, status, detail, fix};
  if (outcome !== null) result.outcome = outcome;
  if (notes.length) result.notes = notes;
  return result;
}

function noValue(f, ...keys) {
  for (const key of keys) if (Object.hasOwn(f.unknown_reads || {}, key)) return f.unknown_reads[key];
  return f.require_all ? "no value was read" : null;
}
function unknown(id, what, why) {
  return check(id, UNKNOWN, `${what} could not be read: ${why}`, SIM_FIX);
}
function skipped(id) { return check(id, PASS, "not part of these facts"); }
function chain(f) {
  if (f.chain_id_seen !== null && f.chain_id_seen !== undefined) {
    if (Number(f.chain_id_seen) !== CHAIN_ID) {
      return check("chain", FAIL,
        `the node reports chain ${f.chain_id_seen}; Atlantic is chain ${CHAIN_ID}`,
        "point --rpc at the Atlantic endpoint", PRE);
    }
    return check("chain", PASS, `the node reports chain ${CHAIN_ID}`);
  }
  const why = noValue(f, "chain");
  return why ? unknown("chain", "the chain id", why) : skipped("chain");
}
function activated(f) {
  if (f.account_exists === false) {
    return check("activated", FAIL,
      "sender account does not exist on-chain; the node refuses it before inclusion (errcode 80004 INVALID_ACCOUNT_ADDRESS)",
      "activate the account first, for example with a plain transfer to it", PRE);
  }
  if (f.account_exists) return check("activated", PASS, "the sender account exists on-chain");
  const why = noValue(f, "activated");
  return why ? unknown("activated", "whether the sender account exists", why) : skipped("activated");
}
function nonce(f) {
  if (f.nonce_used !== null && f.nonce_used !== undefined &&
      f.nonce_pending !== null && f.nonce_pending !== undefined) {
    const given = f.nonce_given ?? f.nonce_used;
    if (given < f.nonce_pending) {
      return check("nonce", WARN,
        `nonce ${given} is below the node's next nonce ${f.nonce_pending}; nonce ${f.nonce_used} is used`,
        "none needed: the higher nonce is already applied");
    }
    if (given > f.nonce_pending) {
      return check("nonce", WARN,
        `nonce ${given} is above the node's next nonce ${f.nonce_pending}; it waits until the earlier nonces are mined`,
        `send with nonce ${f.nonce_pending}, or leave the nonce unset`);
    }
    return check("nonce", PASS,
      `nonce ${f.nonce_used} is the next nonce the node expects, counting unmined transactions`);
  }
  const why = noValue(f, "nonce");
  return why ? unknown("nonce", "the sender's next nonce", why) : skipped("nonce");
}
function feeCap(f) {
  if (f.vault_cap !== null && f.vault_cap !== undefined &&
      f.max_fee !== null && f.max_fee !== undefined) {
    if (BigInt(f.max_fee) > BigInt(f.vault_cap)) {
      return check("fee-cap", FAIL,
        `maxFeePerGas ${f.max_fee} exceeds the payer's registry gas-price cap ${f.vault_cap}; the node refuses it before inclusion (TX_SPONSOR_GASPRICE_TOO_HIGH)`,
        `lower the fee cap to at most ${f.vault_cap} wei`, PRE);
    }
    if (Object.hasOwn(f.unknown_reads || {}, "base-fee")) {
      const note = "the latest base fee could not be read, so the fee cap is not compared with it";
      return check("fee-cap", WARN, note, "check the RPC endpoint and its rate limit", null, [note]);
    }
    if (f.base_fee !== null && f.base_fee !== undefined &&
        BigInt(f.max_fee) < BigInt(f.base_fee)) {
      return check("fee-cap", UNKNOWN,
        `maxFeePerGas ${f.max_fee} is below the latest base fee ${f.base_fee}; whether the node accepts it is not known`,
        `set --max-fee to at least ${f.base_fee}`);
    }
    return check("fee-cap", PASS,
      `maxFeePerGas ${f.max_fee} is within the gas-price cap ${f.vault_cap}`);
  }
  const why = noValue(f, "fee-cap", "vault");
  return why ? unknown("fee-cap", "the sponsor's gas-price cap", why) : skipped("fee-cap");
}
function vaultFix(reason) {
  if (reason.includes("paused")) return "wait until the registry is unpaused, or use another sponsor";
  if (reason.includes("cap is 0")) return "use another sponsor: this one allows no gas price";
  if (reason.includes("minimum")) return "send now, or choose a sponsor with a larger vault";
  if (reason.includes("5% above")) return "send now, and tell the sponsor operator that the vault is close to the water level";
  return "ask the sponsor operator to add to the vault, or use another sponsor";
}
function vault(f) {
  if (f.vault_status !== null && f.vault_status !== undefined) {
    let detail = `${f.vault_reason}: locked ${pros(f.vault_locked_wei)} PROS, estimated water level ${pros(f.vault_water_wei)} PROS (gas-price cap x ${Number(f.gas_units).toLocaleString("en-US")} gas; the water level is an estimate)`;
    if (f.vault_source === "registry") detail += "; the pause state is not read for this sponsor";
    if (f.vault_status === BLOCKED) return check("vault", FAIL, detail, vaultFix(f.vault_reason), PRE);
    if (f.vault_status === VAULT_WARN) return check("vault", WARN, detail, vaultFix(f.vault_reason));
    if (f.vault_status === OK) return check("vault", PASS, detail);
    return unknown("vault", "the vault state", `unexpected status ${f.vault_status}`);
  }
  const why = noValue(f, "vault");
  return why ? unknown("vault", "the sponsor vault", why) : skipped("vault");
}
function exit(f) {
  if (f.vault_exit_wei !== null && f.vault_exit_wei !== undefined) {
    if (BigInt(f.vault_exit_wei) > 0n) {
      return check("exit", FAIL,
        `the sponsor has asked to withdraw ${pros(f.vault_exit_wei)} PROS from the vault`,
        "use another sponsor until the exit completes or is cancelled", PRE);
    }
    return check("exit", PASS, "no sponsor exit is requested");
  }
  const why = noValue(f, "exit", "vault");
  return why ? unknown("exit", "the sponsor's exit request", why) : skipped("exit");
}
function decision(f) {
  if (f.decision !== null && f.decision !== undefined) {
    if (f.decision !== "Approved") {
      return check("sponsor-decision", FAIL,
        `the sponsor's checkPayment decision is ${f.decision}`,
        DECISION_FIXES[f.decision] || DECLINE_FIX, SPONSOR_DECLINE);
    }
    return check("sponsor-decision", PASS, "the sponsor's checkPayment decision is Approved");
  }
  if (f.willpay === null || f.willpay === undefined) {
    const why = f.unknown_reads?.["sponsor-decision"];
    return check("sponsor-decision", UNKNOWN,
      "the sponsor's decision could not be read" + (why ? `: ${why}` : ""), SIM_FIX);
  }
  if (Number(f.willpay) === 0) {
    return check("sponsor-decision", FAIL, "the sponsor's willPay returned reject", DECLINE_FIX, SPONSOR_DECLINE);
  }
  return check("sponsor-decision", PASS, "the sponsor's willPay returned approve");
}
function quota(f) {
  if (f.allowance_remaining !== null && f.allowance_remaining !== undefined) {
    const remaining = BigInt(f.allowance_remaining);
    const charge = BigInt(f.charge);
    if (remaining < charge) {
      return check("quota", FAIL,
        `remaining allowance ${remaining} wei is below the charge ${charge} wei`,
        "lower the gas limit or fee cap, or wait for the allowance to refresh", SPONSOR_DECLINE);
    }
    return check("quota", PASS,
      `remaining allowance ${pros(remaining)} PROS covers the charge ${pros(charge)} PROS`);
  }
  const why = f.unknown_reads?.quota;
  if (why) return unknown("quota", "the sender's quota", why);
  return check("quota", PASS,
    "Gasreef has no per-account quota read for this sponsor; the sponsor decision is the source");
}
function simUnknown(id, status, detail, f, what) {
  if (status === null || status === undefined) {
    const why = noValue(f, id);
    return why ? unknown(id, what, why) : skipped(id);
  }
  return unknown(id, what, detail || "no usable answer");
}
function targetSim(f) {
  const status = f.target_sim;
  if (status == null && f.app_call_reverts === true) {
    return check("target-sim", FAIL,
      "the sponsor approves, but the call reverts: the quota charge is still consumed and the payer pays gas",
      "fix the call so it succeeds, or send it without a sponsor", APP_REVERT);
  }
  if (status == null && f.app_call_reverts === false) return check("target-sim", PASS, "the call does not revert");
  if (status == null || status === "UNKNOWN") return simUnknown("target-sim", status, f.target_sim_detail, f, "the simulation of the call");
  if (status === "NOT_APPLICABLE") return check("target-sim", PASS, "the call has no data: a plain transfer cannot revert");
  if (status === "EXEC_FAILED") {
    const extra = f.target_sim_detail ? `: ${f.target_sim_detail}` : "";
    return check("target-sim", FAIL,
      `the sponsor approves, but the call reverts: the quota charge is still consumed and the payer pays gas (simulation${extra})`,
      "fix the call so it succeeds, or send it without a sponsor", APP_REVERT);
  }
  return check("target-sim", PASS, "the call succeeds in simulation");
}
function sponsoredSim(f) {
  const status = f.sponsored_sim;
  if (status == null || status === "UNKNOWN") return simUnknown("sponsored-sim", status, f.sponsored_sim_detail, f, "the sponsored simulation");
  if (status === "EXEC_FAILED") {
    const low = /out of gas/i.test(f.sponsored_sim_detail || "") || (f.sponsored_sim_detail || "").includes("-32015");
    if (low) {
      return check("sponsored-sim", FAIL,
        `the call runs out of gas at the gas limit ${f.gas_limit}: the reservation would still be consumed (${f.sponsored_sim_detail})`,
        "raise the gas limit; `gasreef size` returns a tested value", APP_REVERT);
    }
    return check("sponsored-sim", FAIL,
      `the call fails when simulated with the signed gas limit, fee cap and payer (${f.sponsored_sim_detail})`,
      "check the gas limit and fee cap; `gasreef size` returns tested values", APP_REVERT);
  }
  if (f.target_sim === "EXEC_FAILED") {
    return check("sponsored-sim", WARN,
      "the sponsored simulation succeeds while the plain call fails; the node may not apply the payer fields",
      "trust the plain-call failure and fix the call");
  }
  return check("sponsored-sim", PASS,
    "the call succeeds when simulated with the signed gas limit, fee cap and payer");
}
function gasSize(f) {
  const notes = [];
  const estimate = Number(f.estimated_gas || 0);
  const measured = Number(f.measured_gas || 0);
  const limit = Number(f.gas_limit || 0);
  if ((estimate || measured) && limit) {
    const needed = Math.max(estimate, measured || SPONSORED_GAS_FLOOR);
    const ratio = limit / needed;
    if (estimate && limit < estimate) {
      return check("gas-size", FAIL,
        `gas limit ${limit} is below the estimate ${estimate}: the call would run out of gas and the reservation would still be consumed`,
        "raise the gas limit; `gasreef size` returns a tested value", APP_REVERT);
    }
    if (measured && limit < measured) {
      return check("gas-size", FAIL,
        `gas limit ${limit} is below the ${measured} gas used in this sponsor's measured calls: the call risks running out of gas and the reservation would still be consumed`,
        "raise the gas limit; `gasreef size` returns a tested value", APP_REVERT);
    }
    if (ratio > 2) {
      const unused = Math.trunc(100 * (1 - 1 / ratio));
      if (measured) {
        const suggested = Math.ceil(needed * 1.2);
        const capped = f.max_gas_limit ? Math.min(suggested, Number(f.max_gas_limit)) : suggested;
        notes.push(`gas limit is ${ratio.toFixed(1)}x the gas this sponsor has used in measured calls (highest ${measured}, node estimate ${f.estimated_gas ?? "None"}); up to about ${unused}% of the reservation is likely unused. A limit near ${capped} (1.2x) covers the measured use`);
      } else {
        const suggested = Math.max(Math.trunc(estimate * 1.2) + 1, SPONSORED_GAS_FLOOR);
        notes.push(`gas limit is ${ratio.toFixed(1)}x the expected need (estimate ${f.estimated_gas}, sponsored sends have used up to ${SPONSORED_GAS_USED_MAX} gas); up to about ${unused}% of the reservation is likely unused. A limit near ${suggested} would suffice`);
      }
    }
  }
  if (f.allowance_remaining !== null && f.allowance_remaining !== undefined &&
      BigInt(f.charge) > 0n && BigInt(f.allowance_remaining) >= BigInt(f.charge)) {
    const share = Number(BigInt(f.charge) * 100n / BigInt(f.allowance_remaining));
    const left = Number((BigInt(f.allowance_remaining) - BigInt(f.charge)) / BigInt(f.charge));
    if (share > 25) notes.push(`this send reserves ${share}% of the remaining budget`);
    if (left < 10) notes.push(`only ${left} sends of this size remain after this one`);
  }
  if (f.estimate_status === "UNKNOWN" && !estimate) {
    notes.push("the node's gas estimate could not be read; the simulations decide whether the gas limit is enough");
  }
  if (notes.length) return check("gas-size", WARN, notes[0],
    "lower the gas limit with `gasreef size`, or send fewer calls per period", null, notes);
  return check("gas-size", PASS, estimate || measured
    ? "the gas limit and the reservation are in range"
    : "no estimate or measured use to compare the gas limit with");
}

export function evaluate(f) {
  return [
    chain(f), activated(f), nonce(f), feeCap(f), vault(f), exit(f), decision(f), quota(f),
    targetSim(f), sponsoredSim(f), gasSize(f),
  ];
}
export function outcomeOf(checks) {
  const failed = checks.find(result => result.status === FAIL);
  if (failed) return [failed.outcome || "UNKNOWN", failed];
  const unreadable = checks.find(result => result.status === UNKNOWN);
  if (unreadable) return ["UNKNOWN", unreadable];
  return ["SPONSORED_OK", null];
}
