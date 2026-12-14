// Queued JSON-RPC client: one request at a time, at most two per second.
// A failure that is not a JSON-RPC error is marked `transport`, so it never reads as a revert.
const transport = message => Object.assign(new Error(message), { transport: true });

export function makeCall(url, { fetcher = (...a) => fetch(...a), gapMs = 500,
  timeoutMs = 15000 } = {}) {
  let queue = Promise.resolve();

  async function send(method, params) {
    await new Promise(r => setTimeout(r, gapMs));
    let body;
    try {
      const res = await fetcher(url(), {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ jsonrpc: "2.0", id: 1, method, params }),
        signal: AbortSignal.timeout(timeoutMs),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      body = await res.json();
    } catch (e) {
      throw transport(`request failed (${e.message})`);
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
