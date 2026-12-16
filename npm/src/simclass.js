export const SimStatus = Object.freeze({
  SUCCEEDED: "SUCCEEDED",
  EXEC_FAILED: "EXEC_FAILED",
  UNKNOWN: "UNKNOWN",
});

const EXEC_FAILED_CODES = new Set([3, -32015]);
const EXEC_FAILED_TEXT = ["revert", "out of gas", "invalid opcode"];

export function classifySimError(code, message) {
  if (EXEC_FAILED_CODES.has(code)) return SimStatus.EXEC_FAILED;
  const text = typeof message === "string" ? message.toLowerCase() : "";
  return EXEC_FAILED_TEXT.some(part => text.includes(part))
    ? SimStatus.EXEC_FAILED
    : SimStatus.UNKNOWN;
}
