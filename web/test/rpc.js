import test from "node:test";
import assert from "node:assert";
import { makeCall } from "../rpc.js";

const reply = (body, status = 200) => async () =>
  ({ ok: status < 400, status, json: async () => body });
const client = fetcher => makeCall(() => "http://rpc.invalid", { fetcher, gapMs: 0 });

test("returns the result", async () =>
  assert.equal(await client(reply({ result: "0x1" }))("m", []), "0x1"));
test("keeps the JSON-RPC error code", async () =>
  assert.rejects(client(reply({ error: { code: 3, message: "no" } }))("m", []),
    e => e.code === 3 && !e.transport));
for (const [name, fetcher] of [
  ["network failure", async () => { throw new Error("offline"); }],
  ["HTTP 429", reply({}, 429)],
  ["no result", reply({})],
])
  test(`${name} is a transport error`, async () =>
    assert.rejects(client(fetcher)("m", []), e => e.transport === true));

test("a failed call does not stop the queue", async () => {
  let n = 0;
  const call = makeCall(() => "http://rpc.invalid", { gapMs: 0, retries: 0, fetcher: async (...a) => {
    if (n++ === 0) throw new Error("offline");
    return reply({ result: "ok" })(...a);
  } });
  const first = call("m", []);
  const second = call("m", []);
  await assert.rejects(first);
  assert.equal(await second, "ok");
});

test("a hung request ends as a transport error that names the wait", async () => {
  const hang = (_u, { signal }) => new Promise((_, rej) =>
    signal.addEventListener("abort", () => rej(new Error("Fetch is aborted"))));
  const call = makeCall(() => "http://rpc.invalid",
    { fetcher: hang, gapMs: 0, timeoutMs: 20, retries: 0 });
  await assert.rejects(call("m", []), e => e.transport && /no answer after/.test(e.message));
});

test("one retry recovers from a single network failure", async () => {
  let n = 0;
  const call = makeCall(() => "http://rpc.invalid", { gapMs: 0, backoffMs: 1, fetcher: async (...a) => {
    if (n++ === 0) throw new Error("offline");
    return reply({ result: "ok" })(...a);
  } });
  assert.equal(await call("m", []), "ok");
  assert.equal(n, 2);
});

test("an HTTP error is not retried", async () => {
  let n = 0;
  const call = makeCall(() => "http://rpc.invalid", { gapMs: 0, fetcher: async () => {
    n++;
    return { ok: false, status: 429, json: async () => ({}) };
  } });
  await assert.rejects(call("m", []), e => e.transport && /HTTP 429/.test(e.message));
  assert.equal(n, 1);
});

test("two network failures in a row are still recovered", async () => {
  let n = 0;
  const call = makeCall(() => "http://rpc.invalid", { gapMs: 0, backoffMs: 1, fetcher: async (...a) => {
    if (n++ < 2) throw new Error("Load failed");
    return reply({ result: "ok" })(...a);
  } });
  assert.equal(await call("m", []), "ok");
  assert.equal(n, 3);
});

test("a third failure is reported with its own message", async () => {
  const call = makeCall(() => "http://rpc.invalid", { gapMs: 0, backoffMs: 1, fetcher: async () => {
    throw new Error("Load failed");
  } });
  await assert.rejects(call("m", []), e => e.transport && /Load failed/.test(e.message));
});
