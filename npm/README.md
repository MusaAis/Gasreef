# Gasreef for Node.js

Gasreef provides read-only tools for predicting sponsored-transaction outcomes,
checking sponsor budgets, sizing calls, and reconciling recorded activity on
Pharos Atlantic. It does not sign, send, or broadcast transactions. The
`send`, `verify`, and `scan` commands remain available through the Python
package.

Requires Node.js 18 or newer.

```sh
npx gasreef --help
```

From a checkout of the repository, in this directory:

```sh
npm install
npm test
npm run parity
```

Run the CLI directly with Node, or install the package in a project to use the
`gasreef` and `gasreef-mcp` executables:

```sh
node ./bin/gasreef.mjs --help
node ./bin/gasreef-mcp.mjs
```

The CLI uses the public RPC by default. `--rpc env` selects
`GASREEF_RPC_URL`; `--replay DIR` reads a fixed RPC replay and never falls back
to the network. The MCP server communicates over newline-delimited JSON-RPC on
standard input/output.

The package API is exported from `gasreef`. For example:

```js
import {buildContext, makeCall, makeRpc, preflight, SPONSORS} from "gasreef";

const rpc = makeRpc(process.env.GASREEF_RPC_URL);
const context = buildContext("0x...", 0, 100000, 1_000_000_000n, [
  makeCall({to: "0x..."}),
]);
const result = await preflight(rpc, context, SPONSORS.challenge);
```
