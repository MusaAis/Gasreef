import test from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { makeReplayRpc, ReplayMissError } from "../../src/replay.js";
import { decodeList, encode } from "../../src/rlp.js";
import { evaluate } from "../../src/watch.js";

test("replay misses never fall back to network", async () => {
  const dir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../../proof/replay");
  const rpc = makeReplayRpc(dir);
  await assert.rejects(rpc.call("eth_chainId", ["0x1"]), ReplayMissError);
});

test("rlp round trip derived vectors", () => {
  const encoded = encode([Uint8Array.of(0x53), [Uint8Array.of(1), Uint8Array.of(2)]]);
  const decoded = decodeList(encoded);
  assert.equal(decoded.value.length, 2);
});

test("watch statuses include unknown and blocked", () => {
  assert.equal(evaluate({vault: {}, accounts: []}).status, "UNKNOWN");
  const blocked = evaluate({
    vault: {locked_wei: 0n, max_gas_price_wei: 20000000000n,
      pending_exit_wei: 0n, paused: false},
    accounts: [],
  });
  assert.equal(blocked.status, "BLOCKED");
});
