import {addrWord, parseWords} from "./abi.js";
import {allowanceOf, policyConfig, readVault, remainingBudget} from "./challenge.js";
import {decodeQuotaReserved, decodeSponsored, decodeTargetedSponsored} from "./events.js";
import {ADDRESSES, SPONSORS, SELECTORS, TOPICS} from "./networks.js";
import {RpcError} from "./rpc.js";
import {BLOCKED, DEFAULT_GAS_UNITS, judgeVault, OK, WARN} from "./vault.js";
import {advise} from "./gas.js";

export const LOG_SPAN = 1000;
export const EXIT_CODES = Object.freeze({OK: 0, WARN: 2, BLOCKED: 3, UNKNOWN: 4});

function p(wei) {
  return wei === null || wei === undefined ? "n/a" : `${(Number(wei) / 1e18).toFixed(9)} PROS`;
}

function hex(block) {
  return `0x${Number(block).toString(16)}`;
}

function sponsorKind(sponsor) {
  const lowered = sponsor.toLowerCase();
  if (lowered === SPONSORS.warmup.toLowerCase()) return "warmup";
  if (lowered === SPONSORS.core.toLowerCase()) return "core";
  return "challenge";
}

function approvalTopic(kind) {
  if (kind === "warmup") return TOPICS.sponsored;
  if (kind === "core") return TOPICS.targeted_sponsored;
  return TOPICS.quota_reserved;
}

function decodeApproval(kind, log) {
  if (kind === "warmup") return decodeSponsored(log);
  if (kind === "core") return decodeTargetedSponsored(log);
  return decodeQuotaReserved(log);
}

async function blockTimestamp(rpc, block) {
  try {
    const result = await rpc.call("eth_getBlockByNumber", [hex(block), false]);
    return result?.timestamp ? Number.parseInt(result.timestamp, 16) : null;
  } catch (error) {
    if (error instanceof RpcError) return null;
    throw error;
  }
}

async function readChallengeVault(rpc, sponsor, tag) {
  try {
    const raw = await rpc.call("eth_call", [
      {to: sponsor, data: SELECTORS.vault_status},
      tag,
    ]);
    const values = parseWords(raw);
    return values.length >= 3 ? {
      locked_wei: values[0],
      max_gas_price_wei: values[1],
      pending_exit_wei: values[2],
    } : null;
  } catch (error) {
    if (error instanceof RpcError) return null;
    throw error;
  }
}

async function approvalLogs(rpc, sponsor, kind, start, end) {
  const logs = [];
  let failed = 0;
  for (let from = start; from <= end; from += LOG_SPAN) {
    const to = Math.min(from + LOG_SPAN - 1, end);
    try {
      const entries = await rpc.call("eth_getLogs", [{
        address: sponsor,
        fromBlock: hex(from),
        toBlock: hex(to),
        topics: [approvalTopic(kind)],
      }]);
      for (const log of entries || []) logs.push(decodeApproval(kind, log));
    } catch (error) {
      if (!(error instanceof RpcError)) throw error;
      failed++;
    }
  }
  return {logs, failed};
}

export async function collect(rpc, sponsor, accounts = {}, options = {}) {
  const kind = sponsorKind(sponsor);
  let latest;
  let blockReadFailed = false;
  if (options.block === undefined || options.block === null) {
    try {
      latest = Number.parseInt(await rpc.call("eth_blockNumber"), 16);
      if (!Number.isSafeInteger(latest) || latest < 0) throw new TypeError("invalid block number");
    } catch (error) {
      if (error instanceof RpcError) throw error;
      latest = 0;
      blockReadFailed = true;
    }
  } else {
    latest = Number(options.block);
    if (!Number.isSafeInteger(latest) || latest < 0) throw new RangeError("block must be non-negative");
  }
  const window = options.window ?? 1000;
  if (!Number.isSafeInteger(window) || window < 0) throw new RangeError("window must be non-negative");
  const start = Math.max(0, latest - window);
  const endTime = await blockTimestamp(rpc, latest);
  const startTime = await blockTimestamp(rpc, start);
  const seconds = endTime !== null && startTime !== null && endTime > startTime
    ? endTime - startTime : null;
  const perHour = wei => seconds ? Number(wei) * 3600 / seconds : null;
  // A pinned run reads every value at that block. A live run reads the head.
  const head = options.block === undefined || options.block === null ? "latest" : hex(latest);
  let config = null;
  let now = null;
  let then = null;
  let paused = null;
  if (kind === "challenge") {
    config = await policyConfig(rpc, sponsor, head);
    now = blockReadFailed ? null : await readChallengeVault(rpc, sponsor, head);
    then = latest ? await readChallengeVault(rpc, sponsor, hex(start)) : null;
    paused = config.paused;
  } else {
    if (!blockReadFailed) {
      const result = await readVault(rpc, sponsor, null, head);
      now = result.vault;
    }
  }
  const {logs, failed} = latest
    ? await approvalLogs(rpc, sponsor, kind, start + 1, latest)
    : {logs: [], failed: 0};
  const byAccount = new Map();
  for (const event of logs) {
    const key = event.account.toLowerCase();
    const row = byAccount.get(key) || {count: 0, reserved_wei: kind === "core" ? null : 0n};
    row.count++;
    if (kind !== "core" && event.charged !== null) row.reserved_wei += BigInt(event.charged);
    byAccount.set(key, row);
  }
  const vault = {
    locked_wei: now?.locked_wei ?? null,
    max_gas_price_wei: now?.max_gas_price_wei ?? null,
    pending_exit_wei: now?.pending_exit_wei ?? null,
    paused,
  };
  if (now && then) {
    const burn = BigInt(then.locked_wei) - BigInt(now.locked_wei);
    const rate = perHour(burn);
    vault.burn_wei = burn;
    vault.burn_wei_per_hour = rate;
    vault.hours_to_empty = rate > 0 ? Number(now.locked_wei) / rate : null;
  }
  const gas = options.gas ?? 150_000;
  const gasPrice = BigInt(options.gasPrice ?? 1_000_000_000);
  const perCallCost = BigInt(gas) * gasPrice;
  const accountRows = [];
  if (kind !== "core") {
    for (const [label, address] of Object.entries(accounts)) {
      const budget = kind === "challenge"
        ? await remainingBudget(rpc, sponsor, address, head)
        : await allowanceOf(rpc, sponsor, address, head);
      const used = byAccount.get(address.toLowerCase()) ||
        {count: 0, reserved_wei: kind === "core" ? null : 0n};
      const rate = used.reserved_wei === null ? null : perHour(used.reserved_wei);
      accountRows.push({
        label,
        address,
        budget_wei: budget,
        calls_left: budget === null ? null : BigInt(budget) / perCallCost,
        recent_reservations: used.count,
        recent_reserved_wei: used.reserved_wei,
        reserved_wei_per_hour: rate,
        hours_to_empty: budget && rate ? Number(budget) / rate : null,
      });
    }
  }
  const watched = new Set(Object.values(accounts).map(address => address.toLowerCase()));
  const otherAccounts = [...byAccount.entries()]
    .filter(([address]) => !watched.has(address))
    .sort(([, a], [, b]) => {
      if (a.reserved_wei === null) return b.reserved_wei === null ? b.count - a.count : 1;
      if (b.reserved_wei === null) return -1;
      return a.reserved_wei === b.reserved_wei
        ? b.count - a.count
        : a.reserved_wei > b.reserved_wei ? -1 : 1;
    })
    .slice(0, 5)
    .map(([address, values]) => ({address, ...values}));
  const report = {
    sponsor,
    block: latest,
    window_blocks: latest - start,
    window_seconds: seconds,
    seconds_per_block: seconds && latest > start ? seconds / (latest - start) : null,
    gas_per_call: gas,
    gas_price_wei: gasPrice,
    vault,
    accounts: accountRows,
    reservations_in_window: logs.length,
    reserved_wei_in_window: kind === "core" ? null :
      logs.reduce((total, event) => total + BigInt(event.charged || 0), 0n),
    log_windows_failed: failed,
    other_accounts: otherAccounts,
  };
  if (kind !== "challenge") report.sponsor_kind = kind;
  if (blockReadFailed) report.block_read_failed = true;
  return report;
}

export function evaluate(report, options = {}) {
  const vault = report.vault || {};
  const locked = vault.locked_wei == null ? null : BigInt(vault.locked_wei);
  const cap = vault.max_gas_price_wei == null ? null : BigInt(vault.max_gas_price_wei);
  const pending = vault.pending_exit_wei == null ? null : BigInt(vault.pending_exit_wei);
  const paused = vault.paused ?? null;
  const kind = report.sponsor_kind || "challenge";
  const required = [["locked balance", locked], ["gas-price cap", cap], ["pending exit", pending]];
  if (kind === "challenge") required.push(["paused state", paused]);
  const unreadable = required.filter(([, value]) => value === null).map(([name]) => name);
  const verdict = locked !== null && cap !== null
    ? judgeVault(locked, cap, pending ?? 0n, Boolean(paused),
      options.gas_units ?? options.gasUnits ?? DEFAULT_GAS_UNITS,
      options.min_vault_wei ?? options.minVaultWei ?? null)
    : null;
  let status;
  if (verdict?.status === BLOCKED) status = BLOCKED;
  else if (unreadable.length) status = "UNKNOWN";
  else status = verdict?.status || "UNKNOWN";
  const alerts = [];
  if (verdict && verdict.status !== OK) {
    alerts.push(`vault ${verdict.status}: ${verdict.reason} (locked ${p(verdict.locked_wei)}, estimated water level ${p(verdict.water_level_wei)})`);
  }
  if (kind === "challenge" && paused === null) alerts.push("the paused state could not be read");
  if (locked === null || cap === null || pending === null) alerts.push("the vault could not be read");
  else if (!Object.hasOwn(vault, "burn_wei")) alerts.push("the past vault balance could not be read, so burn is unknown");
  if (report.log_windows_failed) {
    alerts.push(`${report.log_windows_failed} log windows failed, so usage is undercounted`);
  }
  const minCalls = options.min_calls ?? options.minCalls ?? 10;
  const allowEmpty = new Set(options.allow_empty ?? options.allowEmpty ?? []);
  const alertEmpty = options.alert_empty ?? options.alertEmpty ?? true;
  for (const account of report.accounts || []) {
    if (account.budget_wei === null || account.budget_wei === undefined) {
      alerts.push(`${account.label}: budget could not be read`);
    } else if (BigInt(account.budget_wei) === 0n) {
      if (alertEmpty && !allowEmpty.has(account.label)) alerts.push(`${account.label}: no budget left`);
    } else if (account.calls_left !== null && account.calls_left !== undefined &&
        BigInt(account.calls_left) < BigInt(minCalls)) {
      alerts.push(`${account.label}: ${account.calls_left} calls left, below ${minCalls}`);
    }
  }
  if (status === OK && alerts.length) status = WARN;
  return {
    status,
    exit_code: EXIT_CODES[status],
    vault_reason: verdict?.reason || "the vault could not be read",
    water_level_wei: verdict?.water_level_wei ?? null,
    water_level_is_estimate: true,
    unreadable,
    alerts,
  };
}

export async function watch(rpc, options = {}) {
  const sponsor = options.sponsor || SPONSORS.challenge;
  const resolved = {
    ...options,
    gas: options.gas || advise(sponsor, null).gas_limit,
    window: options.window ?? 5000,
    gasPrice: options.gasPrice ?? 1_000_000_000n,
  };
  const report = await collect(rpc, sponsor, options.accounts || {}, resolved);
  return {...report, ...evaluate(report, options)};
}

export function formatStatus(result) {
  const header = `status: ${result.status}`;
  if (!result.water_level_is_estimate || result.water_level_wei === null) {
    return `${header} (${result.vault_reason})`;
  }
  return `${header} (${result.vault_reason})\nestimated water level: ${p(result.water_level_wei)} (gas-price cap x gas units; an estimate)`;
}

export function formatReport(report) {
  const lines = [
    `sponsor ${report.sponsor}  block ${report.block}`,
    `window ${report.window_blocks} blocks${report.window_seconds === null ? " (block times unavailable)" : ` = ${report.window_seconds} s`}`,
    `vault: locked ${p(report.vault.locked_wei)}, gas-price cap ${report.vault.max_gas_price_wei ?? "n/a"} wei, pending exit ${p(report.vault.pending_exit_wei)}, paused ${report.vault.paused}`,
  ];
  if (Object.hasOwn(report.vault, "burn_wei")) {
    const burn = BigInt(report.vault.burn_wei);
    const rate = report.vault.burn_wei_per_hour;
    lines.push(`vault change over the window: ${burn > 0n ? "-" : burn < 0n ? "+" : ""}${p(burn < 0n ? -burn : burn)}${rate > 0 ? ` (${p(rate)}/h); at this rate it empties in ${(report.vault.hours_to_empty / 24).toFixed(1)} days` : ""}`);
  }
  lines.push(`quota reservations in the window: ${report.reservations_in_window} (${p(report.reserved_wei_in_window)} reserved)`);
  for (const account of report.accounts) {
    lines.push(`  ${account.label} ${account.address}  budget ${p(account.budget_wei)} = ${account.calls_left ?? "n/a"} calls at gas ${report.gas_per_call}; ${account.recent_reservations} recent reservations`);
  }
  for (const account of report.other_accounts) {
    lines.push(`  other ${account.address}  ${account.count} reservations, ${p(account.reserved_wei)} reserved`);
  }
  return lines.join("\n");
}
