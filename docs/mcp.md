# MCP server

`gasreef-mcp` is a Model Context Protocol server over stdio. It gives an AI agent five read-only Gasreef tools.

The server has no send tool. It loads no private key and reads no `.env` file. Every tool reads from the chain and returns JSON text.

## Install and start

`make install` puts `gasreef-mcp` in `.venv/bin`. The server reads one JSON-RPC message per line on stdin and writes one per line on stdout.

```sh
REQ='{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
echo "$REQ" | .venv/bin/gasreef-mcp
```

See: one line of JSON that lists the five tools.

The endpoint is the public Atlantic RPC. Set `GASREEF_RPC_URL` in the process environment, or pass `--rpc-url`, to use another one. The server never prints the URL.

## Client configuration

Most MCP clients take a block like this. Replace the path with the path to the checkout.

```json
{
  "mcpServers": {
    "gasreef": {
      "command": "/path/to/gasreef/.venv/bin/gasreef-mcp",
      "args": []
    }
  }
}
```

To use a dedicated endpoint, add `"env": { "GASREEF_RPC_URL": "https://..." }` to the same block.

## Tools

All tools are read-only and keyless. Each tool's JSON schema lists its arguments and defaults. `sponsor` takes `warmup`, `core`, `challenge` or a `0x` address, and defaults to `challenge`.

| Tool | Arguments | Returns |
|---|---|---|
| `preflight` | `from`, `sponsor`, `to`, `data`, `value`, `app_run`, `gas`, `max_fee`, `auto_gas`, `margin` | Outcome class, reasons, quota charge and the facts behind them |
| `explain` | `hash`, `sponsor` | Who paid, the quota charged, the sender's balance change and the outcome class |
| `size` | `from`, `sponsor`, call arguments, `gas`, `max_fee`, `margin` | A recommended gas limit and fee cap, or the reason there is none |
| `budget` | `sponsor`, `accounts`, `gas`, `max_fee` | The sponsor's policy and the remaining budget and calls left of each account |
| `watch` | `sponsor`, `accounts`, `window`, `gas`, `max_fee`, `min_calls`, `min_vault` | Vault level, burn, time to depletion, budgets and alert lines |

Example questions an agent can answer with each tool:

- `preflight`: "Will the challenge sponsor pay if address 0x... calls run(1) with a gas limit of 150000?"
- `explain`: "Who paid for this transaction, and how much quota did the sponsor charge?"
- `size`: "What gas limit and fee cap should address 0x... use for run(1), so the reservation is small?"
- `budget`: "How many calls does each of these two addresses have left on the challenge sponsor?"
- `watch`: "Is the challenge sponsor pool healthy, and when would it run out at the current rate?"

`preflight` and `size` accept either `app_run` or `to`, `data` and `value`. They do not accept both.

## Behavior

- Supported methods: `initialize`, `notifications/initialized`, `ping`, `tools/list` and `tools/call`. `initialize` echoes the client's `protocolVersion`.
- A notification gets no reply. A batch gets an array of replies.
- Only protocol messages go to stdout. Diagnostics go to stderr.
- A tool failure returns `isError: true` with a short message. This covers bad arguments, RPC errors and unexpected errors.
- An unknown tool name returns the JSON-RPC error `-32602`. An unknown method returns `-32601`.
- `watch` limits its block window and `budget` and `watch` limit the account list. The schema states both limits.
- The server answers from the RPC node it is configured with. It does not check that node against a second source.

The tests feed request lines to the server function with a fake RPC and run one real stdio session. See [API](api.md) for the functions behind each tool and [Security](security.md) for the trust model.
