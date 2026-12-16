# Agent J integration

`agentJ.patch` is a source patch against this checkout's Git `HEAD`. Apply it
at the repository root:

```sh
git apply agentJ.patch
```

The patch includes the Python evidence/monitor updates and the Node.js 0.4.0
package. The Node package can also be installed from the included
`gasreef-0.4.0.tgz`; from a project using npm, install that tarball and run
`gasreef --help` or `gasreef-mcp`.

Run the local checks from the repository root:

```sh
make test
make web-test
make docs-check
.venv/bin/ruff check gasreef tests scripts
.venv/bin/mypy
(cd npm && npm install && npm test && npm run parity)
```

The Node implementation intentionally keeps `send`, `verify`, and `scan`
Python-only. Node commands are read-only; replay mode does not fall back to
network access. No live chain broadcast or key-based operation is part of this
patch.

The archive and Agent 1/Agent 3 input patches were not available in this
checkout. Apply the patch only to the matching repository `HEAD`, or reconcile
it against the intended base before applying elsewhere.
