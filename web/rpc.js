// Queued JSON-RPC client: one request at a time, at most two per second.
// A timeout or a network failure is tried again, twice at most, with a growing wait. The message names which of the two happened.
// A failure that is not a JSON-RPC error is marked `transport`, so it never reads as a revert.
const transport = message => Object.assign(new Error(message), { transport: true });

export function makeCall(url, { fetcher = (...a) => fetch(...a), gapMs = 500,
  timeoutMs = 20000, retries = 2, backoffMs = 700 } = {}) {
  let queue = Promise.resolve();

  async function attempt(method, params) {
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), timeoutMs);
    try {
      const res = await fetcher(url(), {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }),
        signal: ctl.signal,
      });
      if (!res.ok) throw Object.assign(new Error(`HTTP ${res.status}`), { final: true });
      return await res.json();
    } catch (e) {
      const why = ctl.signal.aborted ? `no answer after ${timeoutMs / 1000} s` : e.message;
      throw Object.assign(new Error(why), { final: e.final === true });
    } finally {
      clearTimeout(timer);
    }
  }

  async function send(method, params) {
    await new Promise(r => setTimeout(r, gapMs));
    let body;
    for (let n = 0; ; n++) {
      try {
        body = await attempt(method, params);
        break;
      } catch (e) {
        if (e.final || n >= retries) throw transport(`request failed (${e.message})`);
        await new Promise(r => setTimeout(r, backoffMs * (n + 1)));
      }
    }
    if (body?.error)
      throw Object.assign(new Error(body.error.message), { code: body.error.code });
    if (!body || !("result" in body)) throw transport("response has no result");
    return body.result;
  }

  return function call(method, params) {
    const next = queue.then(() => send(method, params));
    queue = next.catch(() => {});
    return next;
  };
}
