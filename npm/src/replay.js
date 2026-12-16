import fs from "node:fs";
import path from "node:path";
import {makeRpc, ReplayMiss} from "./rpc.js";

export class ReplayMissError extends ReplayMiss {}
export class ReplayPolicyError extends ReplayMiss {}

export const FORMAT = 1;
export const RECORD_FILE = "rpc.json";
export const READ_METHODS = new Set([
  "eth_chainId",
  "eth_getBlockByNumber",
  "eth_getLogs",
  "eth_call",
  "eth_getTransactionByHash",
  "eth_getTransactionReceipt",
  "eth_getBalance",
]);
export const MOVING_TAGS = new Set(["latest", "pending", "safe", "finalized"]);

function stable(value) {
  if (Array.isArray(value)) return `[${value.map(stable).join(",")}]`;
  if (value && typeof value === "object") {
    return `{${Object.keys(value).sort().map(k => `${JSON.stringify(k)}:${stable(value[k])}`).join(",")}}`;
  }
  return JSON.stringify(value);
}

export function replayKey(method, params = []) {
  return stable([method, params]);
}

function containsMovingTag(value) {
  if (typeof value === "string") return MOVING_TAGS.has(value);
  if (Array.isArray(value)) return value.some(containsMovingTag);
  if (value && typeof value === "object") return Object.values(value).some(containsMovingTag);
  return false;
}

export function checkFixed(method, params = []) {
  if (!READ_METHODS.has(method)) {
    throw new ReplayPolicyError(`${method} is not a fixed read and cannot be recorded`);
  }
  if (containsMovingTag(params)) {
    throw new ReplayPolicyError(`${method} uses a moving block tag and cannot be recorded`);
  }
  if (method === "eth_getLogs" &&
      !params.every(filter => Object.hasOwn(filter, "fromBlock") &&
        Object.hasOwn(filter, "toBlock"))) {
    throw new ReplayPolicyError("eth_getLogs without a fixed block span cannot be recorded");
  }
  const blockIndex = {eth_call: 1, eth_getBalance: 1, eth_getBlockByNumber: 0}[method];
  if (blockIndex !== undefined && params.length <= blockIndex) {
    throw new ReplayPolicyError(`${method} without a block number cannot be recorded`);
  }
}

export class Recorder {
  constructor(inner) {
    this.inner = inner;
    this.entries = new Map();
  }

  add(method, params, answer) {
    const key = replayKey(method, params);
    if (!this.entries.has(key)) {
      this.entries.set(key, {method, params, answers: []});
    }
    this.entries.get(key).answers.push(answer);
  }

  async transport(url, body, timeout) {
    const request = JSON.parse(body);
    const method = request.method;
    const params = request.params || [];
    checkFixed(method, params);
    try {
      const response = await this.inner(url, body, timeout);
      const result = Array.isArray(response)
        ? {status: response[0], text: response[1]}
        : response;
      let data;
      try {
        data = JSON.parse(result.text);
      } catch {
        this.add(method, params, {status: result.status, raw: ""});
        return result;
      }
      if (data.error) {
        this.add(method, params, {
          status: result.status,
          error: {code: data.error.code, message: data.error.message},
        });
      } else {
        this.add(method, params, {status: result.status, result: data.result});
      }
      return result;
    } catch (error) {
      this.add(method, params, {network_error: true});
      throw error;
    }
  }

  record(request = {}) {
    return {
      format: FORMAT,
      request,
      entries: [...this.entries.entries()]
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([, entry]) => entry),
    };
  }

  save(directory, request = {}) {
    const target = path.join(directory, RECORD_FILE);
    fs.mkdirSync(directory, {recursive: true});
    fs.writeFileSync(target, JSON.stringify(this.record(request), null, 1) + "\n");
    return target;
  }
}

export class Replayer {
  constructor(record) {
    if (typeof record === "string") {
      const file = fs.existsSync(record) && fs.statSync(record).isDirectory()
        ? path.join(record, RECORD_FILE)
        : record;
      try {
        record = JSON.parse(fs.readFileSync(file, "utf8"));
      } catch {
        throw new ReplayMissError(`cannot read replay record ${file}`);
      }
    }
    if (record.format !== FORMAT) throw new Error(`unsupported record format ${record.format}`);
    this.request = record.request;
    this.answers = new Map(
      (record.entries || []).map(entry => [
        replayKey(entry.method, entry.params),
        entry.answers || [],
      ]),
    );
    this.used = new Map();
  }

  async transport(_url, body) {
    const {method, params = []} = JSON.parse(body);
    const key = replayKey(method, params);
    const answers = this.answers.get(key);
    if (!answers?.length) throw new ReplayMissError(
      `the record has no answer for ${method} ${JSON.stringify(params).slice(0, 200)}`,
    );
    const index = this.used.get(key) || 0;
    this.used.set(key, index + 1);
    const answer = answers[Math.min(index, answers.length - 1)];
    if (answer.network_error) throw new Error("recorded network error");
    if (answer.raw !== undefined) return {status: answer.status, text: answer.raw};
    if (answer.error) {
      return {
        status: answer.status,
        text: JSON.stringify({error: answer.error}),
      };
    }
    return {
      status: answer.status,
      text: JSON.stringify({result: answer.result}),
    };
  }
}

export function makeReplayRpc(directory) {
  const replayer = new Replayer(directory);
  return makeRpc("replay", {
    maxRps: 1e9,
    retries: 0,
    transport: replayer.transport.bind(replayer),
    sleep: async () => {},
  });
}
