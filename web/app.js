import { explain, payer } from "./core.js";
import { check, pool } from "./check.js";
const $ = id => document.getElementById(id);
const EXPLORER = "https://atlantic.pharosscan.xyz/tx/";
let queue = Promise.resolve(), proof, run = 0;

function call(method, params) {
  const next = queue.then(async () => {
    await new Promise(r => setTimeout(r, 500));
    const res = await fetch($("rpc").value, {
      method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }),
    });
    const j = await res.json();
    if (j.error) throw new Error(j.error.message);
    return j.result;
  });
  queue = next.catch(() => {});
  return next;
}

const phrs = w => {
  if (w === null) return "Unknown";
  const a = w < 0n ? -w : w;
  const f = (a % 10n ** 18n).toString().padStart(18, "0").replace(/0+$/, "");
  return `${w < 0n ? "-" : ""}${a / 10n ** 18n}${f && "." + f} PROS`;
};

function list(id, rows) {
  $(id).replaceChildren(...Object.entries(rows).flatMap(([k, x]) =>
    [Object.assign(document.createElement("dt"), { textContent: k }),
     Object.assign(document.createElement("dd"), { textContent: x })]));
}

async function chain() {
  if (BigInt(await call("eth_chainId", [])) !== 688689n)
    throw new Error("This RPC is not Pharos Atlantic Testnet.");
}

async function guarded(button, status, work) {
  $(button).disabled = true;
  $(status).textContent = "Reading the chain.";
  try { await chain(); await work(); }
  catch (err) { $(status).textContent = `Live read failed: ${err.message}`; }
  $(button).disabled = false;
}

$("predict").onclick = () => guarded("predict", "check-status", async () => {
  $("check-facts").replaceChildren();
  const sender = $("address").value.trim(), n = $("n").value.trim();
  if (!/^0x[0-9a-fA-F]{40}$/.test(sender) || !/^\d+$/.test(n))
    throw new Error("Enter an address and a whole number.");
  const r = await check(call, sender, BigInt(n));
  list("check-facts", { "Predicted outcome": r.outcome, "Reason": r.reason,
    "Budget": phrs(r.budget), "Reservation": phrs(r.reservation) });
  $("check-status").textContent = "Live from the RPC";
});

function showPool(p, source) {
  list("pool-facts", { "Locked balance": phrs(p.locked),
    "Gas-price cap": p.cap === null ? "Unknown" : `${p.cap} wei`,
    "Pending exit": phrs(p.exit),
    "Paused": p.paused === null ? "Unknown" : p.paused ? "Yes" : "No" });
  $("pool-status").textContent = source;
}

$("read-pool").onclick = async () => {
  $("pool-facts").replaceChildren();
  await guarded("read-pool", "pool-status", async () => {
    const p = await pool(call);
    if (Object.values(p).every(x => x === null)) throw new Error("No pool data returned.");
    showPool(p, "Live from the RPC");
  });
  const c = proof?.config;
  if (c && !$("pool-facts").children.length)
    showPool({ locked: BigInt(c.vault_locked_wei), cap: BigInt(c.vault_max_gas_price_wei),
      exit: BigInt(c.vault_pending_exit_wei), paused: c.paused }, "Recorded data, not live");
};

function show(r, hash, source) {
  const who = payer(r.outcome);
  $("result").hidden = false;
  $("result").dataset.who = who || "none";
  $("source").textContent = source;
  $("headline").textContent = who ? `The ${who} paid` : "Payer unknown";
  $("outcome").textContent = r.outcome;
  $("reason").textContent = r.reason;
  const rows = { "Gas used": r.gas === null ? "Unknown" : String(r.gas),
    "Fee": phrs(r.fee), "Quota charged": phrs(r.charge),
    "Sender before": phrs(r.before), "Sender after": phrs(r.after) };
  list("facts", rows);
  $("link").href = EXPLORER + hash;
}

function recorded(s) {
  const e = s.explain, big = x => x == null ? null : BigInt(x);
  show({ outcome: e.outcome, reason: e.reasons[0], charge: big(e.quota?.charged ?? 0),
    gas: big(e.gas_used), fee: big(e.fee_wei), before: big(e.sender_balance_before),
    after: big(e.sender_balance_after) }, s.tx.hash, "Recorded data, not live");
}

async function lookup(hash) {
  const mine = ++run;
  $("result").hidden = true;
  $("status").textContent = "Reading the chain.";
  try {
    if (!/^0x[0-9a-fA-F]{64}$/.test(hash)) throw new Error("Enter 0x and 64 hex characters.");
    await chain();
    const r = await explain(call, hash);
    if (mine !== run) return;
    show(r, hash, "Live from the RPC");
    $("status").textContent = "";
  } catch (err) {
    if (mine !== run) return;
    $("status").textContent = `Live read failed: ${err.message}`;
    const s = proof?.scenarios.find(x => x.tx.hash === hash);
    if (s) recorded(s);
  }
}

$("go").onclick = () => lookup($("hash").value.trim());
$("hash").onkeydown = e => { if (e.key === "Enter") $("go").click(); };

fetch("./proof.json").then(r => r.json()).then(p => {
  proof = p;
  for (const s of p.scenarios) {
    const pick = () => { $("hash").value = s.tx.hash; lookup(s.tx.hash);
      $("who").scrollIntoView(); };
    const b = Object.assign(document.createElement("button"), { textContent: s.id, onclick: pick });
    $("samples").append(b);
    const li = document.createElement("li");
    const add = (tag, text) => li.appendChild(
      Object.assign(document.createElement(tag), { textContent: text }));
    add("h3", s.title);
    add("p", `Predicted ${s.predicted}`);
    add("p", `Observed ${s.observed}`);
    add("a", "Open in explorer").href = EXPLORER + s.tx.hash;
    $("runs").append(li);
  }
}).catch(() => { $("status").textContent = "Recorded data did not load."; });
