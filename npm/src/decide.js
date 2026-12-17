import {approvalEvents} from "./events.js";
import {evaluate, outcomeOf} from "./checks.js";

export const Outcome = Object.freeze({
  SPONSORED_OK: "SPONSORED_OK",
  REJECTED_BY_SPONSOR: "REJECTED_BY_SPONSOR",
  REJECTED_PRE_INCLUSION: "REJECTED_PRE_INCLUSION",
  REJECTED_INCLUDED: "REJECTED_INCLUDED",
  APP_REVERT_QUOTA_BURNED: "APP_REVERT_QUOTA_BURNED",
  NOT_SPONSORED: "NOT_SPONSORED",
  UNKNOWN: "UNKNOWN",
});

export function predict(facts) {
  const checks = evaluate(facts);
  const [name, deciding] = outcomeOf(checks);
  if (!deciding) {
    const warns = checks.filter(check => check.status === "WARN")
      .flatMap(check => check.notes?.length ? check.notes : [check.detail]);
    return {
      outcome: name,
      reasons: [
        `quota is charged on the gas limit x maxFeePerGas (${facts.charge} wei), not on gas used`,
        ...warns,
      ],
      quota_charge: BigInt(facts.charge || 0),
    };
  }
  if (name === Outcome.UNKNOWN) {
    return {
      outcome: name,
      reasons: checks.filter(check => check.status === "UNKNOWN").slice(0, 1)
        .map(check => check.detail),
      quota_charge: 0n,
    };
  }
  if (name !== Outcome.APP_REVERT_QUOTA_BURNED) {
    return {outcome: name, reasons: [deciding.detail], quota_charge: 0n};
  }
  const reasons = [
    deciding.detail,
    `quota is charged on the gas limit x maxFeePerGas (${facts.charge} wei), not on gas used`,
  ];
  if (deciding.id !== "gas-size") {
    reasons.push(...checks.filter(check => check.status === "WARN")
      .flatMap(check => check.notes?.length ? check.notes : [check.detail]));
  }
  const earlier = checks.slice(0, checks.indexOf(deciding))
    .find(check => check.status === "UNKNOWN");
  if (earlier) {
    reasons.push(`'${earlier.id}' could not be read, so whether the sponsor pays is unconfirmed`);
  }
  return {outcome: name, reasons, quota_charge: BigInt(facts.charge || 0)};
}

export function classify(observation, sponsor = null) {
  const sendError = observation.send_error;
  if (sendError) {
    const label = sendError.errname || sendError.message || "unknown error";
    return {
      outcome: Outcome.REJECTED_PRE_INCLUSION,
      reasons: [`the node refused the transaction before inclusion: ${label}`],
      quota_charge: 0n,
    };
  }
  const receipt = observation.receipt;
  if (!receipt) return {outcome: Outcome.UNKNOWN, reasons: ["no receipt yet"], quota_charge: 0n};
  if (receipt.type === undefined || receipt.type === null) {
    return {outcome: Outcome.UNKNOWN, reasons: ["the receipt carries no transaction type"], quota_charge: 0n};
  }
  if (receipt.type !== "0x53") {
    return {
      outcome: Outcome.NOT_SPONSORED,
      reasons: ["ordinary transaction: the sender pays its own gas"],
      quota_charge: 0n,
    };
  }
  const events = observation.approval_events || approvalEvents(receipt, sponsor);
  const ok = receipt.status === "0x1" || receipt.status === 1;
  if (events.length) {
    const charged = BigInt(events[0].charged || 0);
    return ok
      ? {
          outcome: Outcome.SPONSORED_OK,
          reasons: ["the sponsor logged an approval and the call succeeded; the sponsor paid the gas"],
          quota_charge: charged,
        }
      : {
          outcome: Outcome.APP_REVERT_QUOTA_BURNED,
          reasons: [
            "the sponsor logged an approval, then the call failed; the quota reservation stays consumed and the sponsor pays gas",
          ],
          quota_charge: charged,
        };
  }
  const delta = observation.sender_delta_wei;
  const used = receipt.gasUsed && BigInt(receipt.gasUsed);
  const price = receipt.effectiveGasPrice && BigInt(receipt.effectiveGasPrice);
  if (delta !== null && delta !== undefined && used && price && BigInt(delta) === -(used * price)) {
    return {
      outcome: Outcome.REJECTED_INCLUDED,
      reasons: ["included with no sponsor approval log and the sender's balance fell by the fee: the sender paid"],
      quota_charge: 0n,
    };
  }
  return {
    outcome: Outcome.UNKNOWN,
    reasons: ["no sponsor approval log, and the sender's balance change does not show who paid"],
    quota_charge: 0n,
  };
}

export function matches(predicted, observed) {
  if (predicted === Outcome.REJECTED_BY_SPONSOR) {
    return [Outcome.REJECTED_PRE_INCLUSION, Outcome.REJECTED_INCLUDED].includes(observed);
  }
  return predicted === observed;
}
