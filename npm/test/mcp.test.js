import assert from "node:assert/strict";
import test from "node:test";
import {handleLine, handleRequest, TOOLS} from "../src/mcp.js";
import {fixture} from "./helpers/fixtures.js";

test("MCP tool definitions match the shared fixture", async () => {
  const expected = fixture("mcp_tools.json").cases[0].expect;
  assert.deepEqual(TOOLS, expected);
  const response = await handleRequest({jsonrpc: "2.0", id: 1, method: "tools/list"}, null);
  assert.deepEqual(response.result.tools, expected);
});

test("MCP protocol supports initialization, notifications, batches and errors", async () => {
  const init = await handleRequest({
    jsonrpc: "2.0", id: 2, method: "initialize", params: {protocolVersion: "2024-11-05"},
  }, null);
  assert.equal(init.result.serverInfo.name, "gasreef");
  assert.equal(await handleRequest({jsonrpc: "2.0", method: "notifications/initialized"}, null), null);
  const batch = JSON.parse(await handleLine(
    '[{"jsonrpc":"2.0","id":3,"method":"ping"},{"jsonrpc":"2.0","method":"notifications/initialized"}]',
    null,
  ));
  assert.equal(batch.length, 1);
  assert.equal(batch[0].id, 3);
  const bad = await handleRequest({jsonrpc: "2.0", id: 4, method: "tools/call",
    params: {name: "missing", arguments: {}}}, null);
  assert.equal(bad.error.code, -32602);
});
