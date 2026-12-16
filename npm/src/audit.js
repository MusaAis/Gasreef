import {parseWords, WILLPAY_SELECTOR} from "./abi.js";
import {approvalEvents, SPONSORED_TOPIC, TARGETED_SPONSORED_TOPIC} from "./events.js";
import {CHAIN_ID, ADDRESSES, SELECTORS, TOPICS} from "./networks.js";
import {RpcError} from "./rpc.js";
import {LOG_SPAN} from "./watch.js";

export const MATCHED = "MATCHED";
export const NOT_RECONCILABLE = "NOT_RECONCILABLE";
export const UNEXPLAINED = "UNEXPLAINED";
export const UNKNOWN = "UNKNOWN";

const APPROVAL_TOPICS = [
  SPONSORED_TOPIC,
  TOPICS.quota_reserved,
  TARGETED_SPONSORED_TOPIC,
].map(topic => topic.toLowerCase()).sort();

function hexInt(value) {
  return typeof value === "string" && value.startsWith("0x") ? BigInt(value) : null;
}

function lower(value) {
  return typeof value === "string" ? value.toLowerCase() : null;
}

async function read(rpc, method, params) {
  try {
    return await rpc.call(method, params);
  } catch (error) {
    if (error instanceof RpcError) return null;
    throw error;
  }
}

async function logs(rpc, address, from, to, topics = null) {
  const filter = {address, fromBlock: `0x${from.toString(16)}`, toBlock: `0x${to.toString(16)}`};
  if (topics) filter.topics = topics;
  return read(rpc, "eth_getLogs", [filter]);
}

async function vaultStatus(rpc, sponsor, block) {
  const data = await read(rpc, "eth_call", [
    {to: sponsor, data: SELECTORS.vault_status},
    block,
  ]);
  const values = parseWords(data);
  return values.length >= 3
    ? {locked_wei: values[0], max_gas_price_wei: values[1], pending_exit_wei: values[2]}
    : null;
}

export async function findActivity(rpc, sponsor, start, end) {
  const found = new Map();
  const failed = [];
  const reasons = [];
  for (let from = start; from <= end; from += LOG_SPAN) {
    const to = Math.min(from + LOG_SPAN - 1, end);
    let rows;
    try {
      rows = await rpc.call("eth_getLogs", [{
        address: sponsor,
        fromBlock: `0x${from.toString(16)}`,
        toBlock: `0x${to.toString(16)}`,
        topics: [APPROVAL_TOPICS],
      }]);
    } catch (error) {
      if (!(error instanceof RpcError)) throw error;
      const reason = `log read failed: ${String(error).slice(0, 140)}`;
      if (!reasons.includes(reason)) reasons.push(reason);
      rows = null;
    }
    if (rows === null) {
      failed.push([from, to]);
      continue;
    }
    for (const log of rows || []) {
      const block = hexInt(log.blockNumber);
      const hash = lower(log.transactionHash);
      if (block === null) {
        failed.push([from, to]);
        continue;
      }
      const key = Number(block);
      const hashes = found.get(key) || new Set();
      if (hash) hashes.add(hash);
      found.set(key, hashes);
    }
  }
  return {found, failed, reasons};
}

async function locate(rpc, hashes) {
  const found = new Map();
  const missing = [];
  for (const hash of hashes) {
    const receipt = await read(rpc, "eth_getTransactionReceipt", [hash]);
    const block = receipt ? hexInt(receipt.blockNumber) : null;
    if (block === null) {
      missing.push(hash);
      continue;
    }
    const key = Number(block);
    const values = found.get(key) || new Set();
    values.add(hash.toLowerCase());
    found.set(key, values);
  }
  return {found, missing};
}

function directWillPay(tx, sponsor) {
  return lower(tx.to) === sponsor && (tx.input || "").toLowerCase().startsWith(WILLPAY_SELECTOR);
}

class BlockAudit {
  constructor(sponsor, number) {
    this.sponsor = sponsor;
    this.number = number;
    this.sponsored = [];
    this.declined = [];
    this.direct = [];
    this.missing = [];
    this.writes = [];
  }

  addTransaction(tx, receipt) {
    const hash = lower(tx.hash);
    const to = lower(tx.to);
    const status = receipt.status;
    let events;
    try {
      events = approvalEvents(receipt, this.sponsor);
    } catch {
      this.missing.push(`an approval log of ${hash} could not be decoded`);
      return;
    }
    if (status !== "0x0" && status !== "0x1") {
      this.missing.push(`the status of ${hash} could not be read`);
      return;
    }
    const sponsoredType = tx.type === "0x53";
    const payer = lower(receipt.payer) || lower(tx.payer);
    const direct = directWillPay(tx, this.sponsor);
    const reserved = events.reduce((total, event) =>
      total + BigInt(event.charged || 0), 0n);
    if (sponsoredType && payer === null) {
      this.missing.push(`the payer of ${hash} could not be read`);
    } else if (sponsoredType && payer === this.sponsor) {
      this.addSponsored(tx, receipt, events, reserved);
    } else if (events.length) {
      this.direct.push({hash, reserved_wei: reserved, direct_will_pay: direct});
      if (!direct) this.writes.push(`${hash} logged an approval but is not a direct willPay call`);
    }
    if (status === "0x1") {
      if (to === ADDRESSES.registry.toLowerCase()) this.writes.push(`${hash} is a call to the SponsorRegistry`);
      else if (to === this.sponsor && !direct) this.writes.push(`${hash} is a call to the sponsor contract`);
    }
  }

  addSponsored(tx, receipt, events, reserved) {
    const hash = lower(tx.hash);
    const used = hexInt(receipt.gasUsed);
    const price = hexInt(receipt.effectiveGasPrice);
    if (used === null || price === null) {
      this.missing.push(`the fee of ${hash} could not be read`);
      return;
    }
    const row = {hash, from: lower(tx.from), fee_wei: used * price};
    if (events.length) this.sponsored.push({...row, status: receipt.status, reserved_wei: reserved});
    else if (receipt.status === "0x0") this.declined.push({...row, sender_delta_wei: null, sender_paid: null});
    else this.missing.push(`${hash} succeeded with no approval log, so its payer is not established`);
  }

  async checkDeclines(rpc) {
    const senders = [...new Set(this.declined.map(row => row.from))].sort();
    for (const sender of senders) {
      const rows = this.declined.filter(row => row.from === sender);
      const before = hexInt(await read(rpc, "eth_getBalance", [sender, `0x${(this.number - 1).toString(16)}`]));
      const after = hexInt(await read(rpc, "eth_getBalance", [sender, `0x${this.number.toString(16)}`]));
      if (before === null || after === null) {
        this.missing.push(`the balance of ${sender} could not be read`);
        continue;
      }
      const paid = after - before === -rows.reduce((total, row) => total + row.fee_wei, 0n);
      for (const row of rows) {
        row.sender_delta_wei = after - before;
        row.sender_paid = paid;
      }
    }
  }
}

export async function auditBlock(rpc, sponsor, number, expected = []) {
  sponsor = sponsor.toLowerCase();
  const blockAudit = new BlockAudit(sponsor, number);
  const before = await vaultStatus(rpc, sponsor, `0x${(number - 1).toString(16)}`);
  const after = await vaultStatus(rpc, sponsor, `0x${number.toString(16)}`);
  if (!before) blockAudit.missing.push(`the vault at block ${number - 1} could not be read`);
  if (!after) blockAudit.missing.push(`the vault at block ${number} could not be read`);

  const block = await read(rpc, "eth_getBlockByNumber", [`0x${number.toString(16)}`, true]);
  let txs = block?.transactions;
  if (!Array.isArray(txs) || txs.some(tx => !tx || typeof tx !== "object" || !tx.type || !tx.hash)) {
    blockAudit.missing.push(`the transactions of block ${number} could not be read`);
    txs = [];
  }
  const inBlock = new Set(txs.map(tx => tx.hash.toLowerCase()));
  const logged = new Set();
  for (const [name, address] of [["sponsor", sponsor], ["SponsorRegistry", ADDRESSES.registry]]) {
    const rows = await logs(rpc, address, number, number);
    if (rows === null) {
      blockAudit.missing.push(`the ${name} logs of block ${number} could not be read`);
      continue;
    }
    for (const log of rows) {
      const hash = lower(log.transactionHash);
      const topic = lower(log.topics?.[0] || "");
      if (hash === null || !inBlock.has(hash)) {
        blockAudit.missing.push(`a ${name} log names a transaction that block ${number} does not list`);
        continue;
      }
      logged.add(hash);
      if (name === "SponsorRegistry") blockAudit.writes.push(`the SponsorRegistry emitted a log in ${hash}`);
      else if (!APPROVAL_TOPICS.includes(topic)) blockAudit.writes.push(`the sponsor emitted a log that is not an approval in ${hash}`);
    }
  }
  const wanted = new Set([...expected].map(hash => hash.toLowerCase()));
  for (const hash of [...wanted].filter(hash => !inBlock.has(hash)).sort()) {
    blockAudit.missing.push(`${hash} is not listed in block ${number}`);
  }
  const watched = new Set([sponsor, ADDRESSES.registry.toLowerCase()]);
  for (const tx of txs) {
    const hash = tx.hash.toLowerCase();
    const candidate = tx.type === "0x53" && [null, sponsor].includes(lower(tx.payer));
    if (!(candidate || watched.has(lower(tx.to)) || logged.has(hash) || wanted.has(hash))) continue;
    const receipt = await read(rpc, "eth_getTransactionReceipt", [hash]);
    if (!receipt || hexInt(receipt.blockNumber) !== BigInt(number)) {
      blockAudit.missing.push(`the receipt of ${hash} could not be read`);
      continue;
    }
    blockAudit.addTransaction(tx, receipt);
  }
  await blockAudit.checkDeclines(rpc);
  if (before && after) {
    for (const [key, label] of [["pending_exit_wei", "exit amount"],
      ["max_gas_price_wei", "gas-price cap"]]) {
      if (before[key] !== after[key]) blockAudit.writes.push(`the vault ${label} changed in this block`);
    }
  }
  const change = before && after ? before.locked_wei - after.locked_wei : null;
  const owed = blockAudit.sponsored.reduce((total, row) => total + row.fee_wei, 0n);
  let verdict;
  let reasons;
  if (blockAudit.missing.length) {
    verdict = UNKNOWN;
    reasons = [...blockAudit.missing, ...blockAudit.writes];
  } else if (blockAudit.writes.length) {
    verdict = NOT_RECONCILABLE;
    reasons = blockAudit.writes;
  } else if (change === owed) {
    verdict = MATCHED;
    reasons = [];
  } else {
    verdict = UNEXPLAINED;
    reasons = [`the vault changed by ${change} wei and the receipts owe ${owed} wei`];
  }
  return {
    block: number,
    verdict,
    reasons,
    vault_change_wei: change,
    owed_wei: owed,
    reserved_wei: blockAudit.sponsored.reduce((total, row) => total + row.reserved_wei, 0n),
    sponsored: blockAudit.sponsored,
    declined: blockAudit.declined,
    direct_reservations: blockAudit.direct,
  };
}

export function totals(blocks) {
  const readable = blocks.filter(row => row.verdict !== UNKNOWN);
  const owed = readable.reduce((total, row) => total + row.owed_wei, 0n);
  const reserved = readable.reduce((total, row) => total + row.reserved_wei, 0n);
  const vaultChange = readable.reduce((total, row) => total + row.vault_change_wei, 0n);
  return {
    blocks: blocks.length,
    blocks_summed: readable.length,
    verdicts: Object.fromEntries([MATCHED, NOT_RECONCILABLE, UNEXPLAINED, UNKNOWN]
      .map(verdict => [verdict, blocks.filter(row => row.verdict === verdict).length])),
    owed_wei: owed,
    vault_change_wei: vaultChange,
    reserved_wei: reserved,
    direct_reserved_wei: readable.reduce((total, row) =>
      total + row.direct_reservations.reduce((sum, item) => sum + item.reserved_wei, 0n), 0n),
    reserved_to_owed: owed ? Math.round(Number(reserved) / Number(owed) * 10_000) / 10_000 : null,
  };
}

async function outsideChange(rpc, sponsor, start, end, rows) {
  const first = await vaultStatus(rpc, sponsor, `0x${(start - 1).toString(16)}`);
  const last = await vaultStatus(rpc, sponsor, `0x${end.toString(16)}`);
  const changes = rows.filter(row => start <= row.block && row.block <= end)
    .map(row => row.vault_change_wei);
  if (!first || !last || changes.some(value => value === null)) return null;
  return first.locked_wei - last.locked_wei - changes.reduce((total, value) => total + value, 0n);
}

export async function audit(rpc, sponsor, fromBlock = null, toBlock = null, txs = [], blocks = []) {
  sponsor = sponsor.toLowerCase();
  const problems = [];
  const chain = hexInt(await read(rpc, "eth_chainId", []));
  if (chain === null) problems.push("the chain ID could not be read");
  else if (chain !== BigInt(CHAIN_ID)) throw new Error(`the RPC serves chain ${chain}, expected ${CHAIN_ID}`);
  const targets = new Map(blocks.map(number => [Number(number), new Set()]));
  let failedSpans = [];
  if (fromBlock !== null && toBlock !== null) {
    const activity = await findActivity(rpc, sponsor, fromBlock, toBlock);
    failedSpans = activity.failed;
    problems.push(...activity.reasons);
    for (const [block, hashes] of activity.found) {
      const current = targets.get(block) || new Set();
      for (const hash of hashes) current.add(hash);
      targets.set(block, current);
    }
  }
  const located = await locate(rpc, txs);
  for (const [block, hashes] of located.found) {
    const current = targets.get(block) || new Set();
    for (const hash of hashes) current.add(hash);
    targets.set(block, current);
  }
  const rows = [];
  for (const block of [...targets.keys()].sort((a, b) => a - b)) {
    rows.push(await auditBlock(rpc, sponsor, block, targets.get(block)));
  }
  const ranged = fromBlock !== null && toBlock !== null;
  const outside = ranged ? await outsideChange(rpc, sponsor, fromBlock, toBlock, rows) : null;
  const allMatched = rows.length > 0 && rows.every(row => row.verdict === MATCHED) &&
    !problems.length && !failedSpans.length && !located.missing.length &&
    (!ranged || outside === 0n);
  return {
    sponsor,
    chain_id: CHAIN_ID,
    range: ranged ? {from_block: fromBlock, to_block: toBlock} : null,
    blocks: rows,
    totals: totals(rows),
    outside_audited_blocks_wei: outside,
    failed_log_spans: failedSpans,
    unresolved_transactions: located.missing,
    problems,
    all_matched: allMatched,
  };
}

export function formatReport(report) {
  const pros = value => value === null ? "n/a" : `${(Number(value) / 1e18).toFixed(9)} PROS`;
  const lines = [`audit of sponsor ${report.sponsor}  chain ${report.chain_id}`];
  if (report.range) lines.push(`range ${report.range.from_block} to ${report.range.to_block}`);
  for (const row of report.blocks) {
    lines.push(`block ${row.block}  ${row.verdict}  vault change ${pros(row.vault_change_wei)}, owed ${pros(row.owed_wei)}`);
    for (const tx of row.sponsored) lines.push(`  sponsored ${tx.hash}  fee ${pros(tx.fee_wei)}, reserved ${pros(tx.reserved_wei)}`);
    for (const tx of row.declined) lines.push(`  declined  ${tx.hash}  fee ${pros(tx.fee_wei)}, ${tx.sender_paid ? "sender paid" : "payer not shown by the sender balance"}`);
    for (const tx of row.direct_reservations) lines.push(`  reserved, nothing settled  ${tx.hash}  ${pros(tx.reserved_wei)}`);
    lines.push(...row.reasons.map(reason => `  - ${reason}`));
  }
  lines.push(`totals over ${report.totals.blocks_summed} of ${report.totals.blocks} blocks: owed ${pros(report.totals.owed_wei)}, vault change ${pros(report.totals.vault_change_wei)}`);
  lines.push("result: " + (report.all_matched ? "all matched" : "not all matched"));
  return lines.join("\n");
}
