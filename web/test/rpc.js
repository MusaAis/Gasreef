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
  const call = client(async (...a) => {
    if (n++ === 0) throw new Error("offline");
    return reply({ result: "ok" })(...a);
  });
  const first = call("m", []);
  const second = call("m", []);
  await assert.rejects(first);
  assert.equal(await second, "ok");
});
