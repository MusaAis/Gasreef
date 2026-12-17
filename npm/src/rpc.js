import {classifySimError} from "./simclass.js";

export class RpcError extends Error {
  constructor(code, message, data = null) {
    super(`${code}: ${message || ""}`);
    this.name = "RpcError";
    this.code = code;
    this.message = message || "";
    this.data = data;
    this.maybeDelivered = false;
  }
  get errcode() {
    const match = this.message.match(/errcode:\s*(\d+)/);
    return match ? Number(match[1]) : null;
  }
  get errname() {
    return this.message.match(/errmsg:\s*([A-Z0-9_]+)/)?.[1] || null;
  }
  get isDuplicate() {
    return /already known|known transaction/i.test(this.message);
  }
  get isRevert() {
    return /revert/i.test(this.message);
  }
  get isRateLimit() {
    return this.code === -32011 || /too fast|rate limit|cu limit/i.test(this.message);
  }
  get simStatus() {
    return classifySimError(Number.isInteger(this.code) ? this.code : null, this.message);
  }
}

export class ReplayMiss extends Error {
  constructor(message) {
    super(message);
    this.name = "ReplayMiss";
  }
}

async function defaultTransport(url, body, timeout) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeout * 1000);
  try {
    const response = await fetch(url, {
      method: "POST",
      headers: {"content-type": "application/json", "user-agent": "gasreef/0.4.3"},
      body,
      signal: controller.signal,
    });
    return {status: response.status, text: await response.text()};
  } finally {
    clearTimeout(timer);
  }
}

export function makeRpc(url, opts = {}) {
  const maxRps = opts.maxRps ?? 4;
  const retries = opts.retries ?? 4;
  const timeout = opts.timeout ?? 25;
  const transport = opts.transport || defaultTransport;
  const sleep = opts.sleep || (ms => new Promise(resolve => setTimeout(resolve, ms)));
  const now = opts.now || (() => Date.now());
  let last = 0;
  let requests = 0;

  return {
    get requests() { return requests; },
    async call(method, params = []) {
      let lastError = null;
      let unanswered = false;
      for (let attempt = 0; attempt <= retries; attempt++) {
        const wait = Math.max(0, 1000 / maxRps - (now() - last));
        if (wait) await sleep(wait);
        last = now();
        requests++;
        let response;
        try {
          response = await transport(
            url,
            JSON.stringify({jsonrpc: "2.0", id: 1, method, params}),
            timeout,
          );
        } catch (error) {
          if (error instanceof ReplayMiss) throw error;
          lastError = new RpcError(-1, `network error: ${error?.name || "Error"}`);
          unanswered = true;
          if (attempt < retries) await sleep(500 * 2 ** attempt);
          continue;
        }
        const status = response.status;
        if ([429, 502, 503, 504].includes(status)) {
          lastError = new RpcError(status, `HTTP ${status}`);
          unanswered ||= status !== 429;
          if (attempt < retries) await sleep(500 * 2 ** attempt);
          continue;
        }
        let data;
        try {
          data = JSON.parse(response.text);
        } catch {
          lastError = new RpcError(status, `non-JSON response (HTTP ${status})`);
          unanswered = true;
          if (attempt < retries) await sleep(500 * 2 ** attempt);
          continue;
        }
        if (data.error) {
          const error = new RpcError(data.error.code, data.error.message, data.error.data);
          if (error.isRateLimit && attempt < retries) {
            lastError = error;
            await sleep(500 * 2 ** attempt);
            continue;
          }
          error.maybeDelivered = unanswered;
          throw error;
        }
        if (!Object.hasOwn(data, "result")) {
          lastError = new RpcError(status, "no result");
          unanswered = true;
          if (attempt < retries) await sleep(500 * 2 ** attempt);
          continue;
        }
        return data.result;
      }
      const error = lastError || new RpcError(-1, "request failed");
      error.maybeDelivered = unanswered;
      throw error;
    },
  };
}
