#!/usr/bin/env node
import readline from "node:readline";
import {createMcpRpc, handleLine} from "../src/mcp.js";

const stdin = readline.createInterface({input: process.stdin, crlfDelay: Infinity});
const rpc = createMcpRpc(process.env);
stdin.on("line", async line => {
  if (!line.trim()) return;
  const response = await handleLine(line, rpc);
  if (response !== null) process.stdout.write(response + "\n");
});
