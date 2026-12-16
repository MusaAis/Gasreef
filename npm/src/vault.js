export const OK = "OK";
export const WARN = "WARN";
export const BLOCKED = "BLOCKED";
export const DEFAULT_GAS_UNITS = 20_000_000_000n;
export const THIN_MARGIN_PERCENT = 5n;

export function waterLevelWei(maxGasPriceWei, gasUnits = DEFAULT_GAS_UNITS) {
  const price = BigInt(maxGasPriceWei);
  const units = BigInt(gasUnits);
  if (price < 0n || units < 0n) throw new RangeError("negative input");
  return price * units;
}

export function judgeVault(
  lockedWei,
  maxGasPriceWei,
  pendingExitWei = 0n,
  paused = false,
  gasUnits = DEFAULT_GAS_UNITS,
  minVaultWei = null,
) {
  const locked = BigInt(lockedWei);
  const cap = BigInt(maxGasPriceWei);
  const exit = BigInt(pendingExitWei);
  const water = waterLevelWei(cap, gasUnits);
  const result = (status, reason) => ({
    status,
    reason,
    water_level_wei: water,
    locked_wei: locked,
  });
  if (paused) return result(BLOCKED, "registry is paused");
  if (exit > 0n) return result(BLOCKED, "a sponsor exit is pending");
  if (cap === 0n) return result(BLOCKED, "gas-price cap is 0");
  if (locked <= 0n) return result(BLOCKED, "locked balance is 0");
  if (locked < water) return result(BLOCKED, "locked balance is below the estimated water level");
  if (locked * 100n < water * (100n + THIN_MARGIN_PERCENT)) {
    return result(WARN, "locked balance is less than 5% above the estimated water level");
  }
  if (minVaultWei !== null && locked < BigInt(minVaultWei)) {
    return result(WARN, "locked balance is below the configured minimum");
  }
  return result(OK, "locked balance covers the estimated water level");
}
