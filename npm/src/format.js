// The same text the Python command line prints.
const py = value => value === undefined || value === null ? "None"
  : value === true ? "True" : value === false ? "False" : String(value);

export function pros9(wei) {
  if (wei === undefined || wei === null) return "n/a";
  const value = BigInt(wei);
  const size = value < 0n ? -value : value;
  let units = size / 1_000_000_000n;
  const rest = size % 1_000_000_000n;
  if (rest * 2n > 1_000_000_000n || (rest * 2n === 1_000_000_000n && units % 2n === 1n)) units += 1n;
  const sign = value < 0n && units ? "-" : "";
  return `${sign}${units / 1_000_000_000n}.${String(units % 1_000_000_000n).padStart(9, "0")}`;
}

const amount = wei => wei === undefined || wei === null ? "n/a" : `${pros9(wei)} PROS`;

export function formatExplanation(result) {
  if (result.error) return String(result.error);
  const lines = [`tx ${result.hash}  type ${py(result.type)}  from ${py(result.from)}`];
  if ("status" in result) {
    lines.push(`status ${py(result.status)}   payer ${py(result.payer)}`);
    lines.push(`gas limit ${py(result.gas_limit)}   gas used ${py(result.gas_used)}   fee by gas used x price: ${amount(result.fee_wei)}`);
    const quota = result.quota;
    if (quota) {
      const period = "period" in quota ? ` (period ${py(quota.period)})` : "";
      lines.push(`sponsor quota: charged ${amount(quota.charged)}, remaining ${amount(quota.remaining)}${period}`);
      lines.push(`charge equals gas limit x maxFeePerGas: ${py(result.charge_equals_gas_limit_x_max_fee)}`);
    }
    lines.push(`sender balance before/after: ${amount(result.sender_balance_before)} -> ${amount(result.sender_balance_after)}`);
  }
  const verdict = result.verdict;
  lines.push(`outcome: ${verdict.outcome}`);
  for (const reason of verdict.reasons) lines.push(`  - ${reason}`);
  if (verdict.quota_charge) lines.push(`  quota charge: ${amount(verdict.quota_charge)}`);
  for (const item of result.evidence || []) {
    lines.push(`  ${item.label.padEnd(12)}  ${item.fact}: ${item.conclusion}  (${item.basis})`);
  }
  return lines.join("\n");
}

export function formatPreflight(output) {
  const lines = [output.headline];
  for (const check of output.checks) {
    lines.push(`  [${check.status}] ${check.id}: ${check.detail}`);
    if (check.fix) lines.push(`         fix: ${check.fix}`);
  }
  lines.push(`sender: ${output.sender}   sponsor: ${output.sponsor}   nonce: ${output.nonce}`);
  lines.push(`outcome: ${output.outcome}`);
  return lines.join("\n");
}
