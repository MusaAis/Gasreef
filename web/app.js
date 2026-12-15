import { explain, payer } from "./core.js";
import { DEFAULT_GAS_UNITS, TOTAL_CHECKS, check, judgePool, pool } from "./check.js";
import { makeCall } from "./rpc.js";
const $ = id => document.getElementById(id);
const EXPLORER = "https://atlantic.pharosscan.xyz/tx/";
let proof, run = 0, reading = null;

let tokens = 8, last = Date.now();
async function slot() {
  for (;;) {
    const now = Date.now();
    tokens = Math.min(8, tokens + (now - last) * 0.0015);
    last = now;
    if (tokens >= 1) { tokens--; return; }
    await new Promise(r => setTimeout(r, (1 - tokens) / 0.0015));
  }
}

const send = makeCall(() => $("rpc").value, { gapMs: 0 });
async function call(method, params) {
  await slot();
  return send(method, params);
}

const phrs = w => {
  if (w === null) return "Unknown";
  const a = w < 0n ? -w : w;
  const f = (a % 10n ** 18n).toString().padStart(18, "0").slice(0, 9).replace(/0+$/, "");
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

const make = (tag, props = {}, ...children) => {
  const el = Object.assign(document.createElement(tag), props);
  el.append(...children);
  return el;
};

const gwei = w => {
  const f = (w % 10n ** 9n).toString().padStart(9, "0").replace(/0+$/, "");
  return `${w / 10n ** 9n}${f && "." + f} gwei`;
};

// The gas units setting. An invalid entry is an error, never a silent default.
function gasUnits() {
  const text = $("gas-units").value.trim();
  if (!/^\d{1,15}$/.test(text)) throw new Error("Enter gas units as a whole number.");
  return BigInt(text);
}

function showChecks(r) {
  $("check-result").hidden = false;
  $("check-result").dataset.who =
    r.outcome === "SPONSORED_OK" ? "sponsor" : r.outcome === "UNKNOWN" ? "none" : "sender";
  $("verdict").textContent = r.headline;
  $("verdict-outcome").textContent = r.outcome;
  $("checks").replaceChildren(...r.checks.map(c => {
    const li = make("li", {}, make("strong", { textContent: c.status }),
      make("code", { textContent: c.id }), make("p", { textContent: c.detail }));
    li.dataset.status = c.status;
    if (c.fix) li.append(make("p", { className: "fix", textContent: `Fix: ${c.fix}` }));
    return li;
  }));
  list("check-facts", { "Budget": phrs(r.budget), "Reservation": phrs(r.reservation) });
}

$("predict").onclick = async () => {
  $("predict").disabled = true;
  $("check-result").hidden = true;
  try {
    const sender = $("address").value.trim(), n = $("n").value.trim();
    if (!/^0x[0-9a-fA-F]{40}$/.test(sender) || !/^\d{1,30}$/.test(n))
      throw new Error("Enter an address and a whole number.");
    const units = gasUnits();
    $("check-status").textContent = "Reading the chain.";
    const r = await check(call, sender, BigInt(n), { gasUnits: units });
    showChecks(r);
    $("check-status").textContent = r.checks.every(c => c.status === "UNKNOWN")
      ? "Live reads failed. Recorded runs are under Proof runs." : "Live from the RPC";
  } catch (err) {
    $("check-status").textContent = err.message;
  }
  $("predict").disabled = false;
};

function showPool() {
  if (!reading) return;
  const { p, source } = reading;
  let units;
  try { units = gasUnits(); }
  catch (err) {
    $("pool-verdict").hidden = true;
    $("pool-facts").replaceChildren();
    $("pool-status").textContent = err.message;
    return;
  }
  const v = judgePool(p, units);
  $("pool-verdict").hidden = false;
  $("pool-verdict").dataset.status = v.status;
  $("pool-level").textContent = v.status;
  $("pool-reason").textContent = v.reason;
  const margin = v.water === null || p.locked === null ? null : p.locked - v.water;
  list("pool-facts", {
    "Locked balance": phrs(p.locked),
    "Water level (estimate)": phrs(v.water),
    "Margin above water level": phrs(margin),
    "Gas-price cap": p.cap === null ? "Unknown" : gwei(p.cap),
    "Pending exit": phrs(p.exit),
    "Paused": p.paused === null ? "Unknown" : p.paused ? "Yes" : "No",
  });
  $("pool-status").textContent = source;
}

function recordedPool() {
  const c = proof?.config;
  if (!c) return;
  reading = { source: `Recorded data, not live (${proof.generated_at})`, p: {
    locked: BigInt(c.vault_locked_wei), cap: BigInt(c.vault_max_gas_price_wei),
    exit: BigInt(c.vault_pending_exit_wei), paused: c.paused } };
  showPool();
}

$("read-pool").onclick = async () => {
  reading = null;
  $("pool-verdict").hidden = true;
  $("pool-facts").replaceChildren();
  await guarded("read-pool", "pool-status", async () => {
    const p = await pool(call);
    if (Object.values(p).every(x => x === null)) throw new Error("No pool data returned.");
    reading = { p, source: "Live from the RPC" };
    showPool();
  });
  if (!reading) {
    const error = $("pool-status").textContent;
    recordedPool();
    if (reading) $("pool-status").textContent = `${error} ${reading.source}`;
  }
};

$("gas-units").value = String(DEFAULT_GAS_UNITS);
$("gas-units").oninput = showPool;
$("check-count").textContent = `The page runs all ${TOTAL_CHECKS} checks on one fixed call. Use the CLI for other calls.`;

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
  $("result").ariaBusy = "true";
  $("go").disabled = true;
  for (const b of $("samples").children) b.ariaPressed = String(b.dataset.hash === hash);
  $("status").textContent = "Reading the chain.";
  try {
    if (!/^0x[0-9a-fA-F]{64}$/.test(hash)) throw new Error("Enter 0x and 64 hex characters.");
    await chain();
    const r = await explain(call, hash);
    if (mine !== run) return;
    show(r, hash, "Live from the RPC");
    $("result").ariaBusy = "false";
    $("status").textContent = "";
    $("go").disabled = false;
  } catch (err) {
    if (mine !== run) return;
    $("go").disabled = false;
    $("status").textContent = `Live read failed: ${err.message}`;
    $("result").hidden = true;
    $("result").ariaBusy = "false";
    const s = proof?.scenarios.find(x => x.tx.hash === hash);
    if (s) recorded(s);
  }
}

$("go").onclick = () => lookup($("hash").value.trim());
$("hash").onkeydown = e => { if (e.key === "Enter") $("go").click(); };

fetch("./proof.json").then(r => r.json()).then(p => {
  proof = p;
  for (const s of p.scenarios) {
    const pick = async () => {
      $("hash").value = s.tx.hash;
      await lookup(s.tx.hash);
      $("result").scrollIntoView({ behavior: "smooth", block: "nearest" });
    };
    const b = Object.assign(document.createElement("button"),
      { textContent: NAMES[s.id] || s.id, onclick: pick });
    b.dataset.hash = s.tx.hash;
    $("samples").append(b);
    const li = document.createElement("li");
    const add = (tag, text) => li.appendChild(
      Object.assign(document.createElement(tag), { textContent: text }));
    li.dataset.who = payer(s.observed);
    add("h3", NAMES[s.id] || s.id);
    add("p", s.title);
    add("code", s.observed);
    add("p", `Predicted ${s.predicted}`);
    add("button", "See who paid").onclick = () => { location.hash = "#who"; pick(); };
    add("a", "Explorer").href = EXPLORER + s.tx.hash;
    $("runs").append(li);
  }
  if (!$("hash").value && p.scenarios[0]) {
    $("hash").value = p.scenarios[0].tx.hash;
    lookup(p.scenarios[0].tx.hash);
  }
}).catch(() => { $("status").textContent = "Recorded data did not load."; });

const NAMES = { "c-spoof": "Identity spoof", "a-value": "Sends value", "a-gascap": "Over gas cap",
  "a-selector": "Wrong function", "a-revert": "App reverts", "b-control": "Approved call" };

const views = [...document.querySelectorAll(".view")];
let poolSeen = false;
function view() {
  const id = views.find(v => `#${v.id}` === location.hash)?.id || "who";
  for (const v of views) v.classList.toggle("on", v.id === id);
  for (const a of document.querySelectorAll("nav a"))
    a.hash === `#${id}` ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current");
  scrollTo(0, 0);
  if (id === "pool" && !poolSeen) { poolSeen = true; $("read-pool").click(); }
}
addEventListener("hashchange", view);
view();

$("sample-address").onclick = () => { $("address").value = "0xa948284A74a00613aa3cF1F33FEE3b359047f61C"; };
