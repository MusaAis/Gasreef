# CI gate and agent skill

## Gate a pull request

Copy [`gasreef-preflight.yml`](../examples/ci/gasreef-preflight.yml) into `.github/workflows/`.
The workflow uses the Python package. Set `SENDER` to a public address. No key or secret is needed.

| Do | See |
|---|---|
| Open a pull request | A `gasreef-preflight` job that reads the chain |
| Use a request the sponsor pays for | The job passes |
| Use a request the sponsor declines | The job fails |
| Point it at a chain that cannot be read | The job fails |

The job stops on any exit code other than `0`. It also requires the outcome `SPONSORED_OK`.

| Exit code | `preflight` result |
|---|---|
| `0` | Predicted sponsored success |
| `2` | Predicted failure |
| `4` | Could not determine |

The job installs a tagged release from GitHub. Change the tag to the version that you tested.

## Teach an agent

The skill is [`SKILL.md`](../skills/gasreef/SKILL.md). It uses the [MCP server](mcp.md).

| Do | See |
|---|---|
| Copy `skills/gasreef/` into the skills folder of the agent | The skill in its list |
| Connect the MCP server | Five read-only tools |
| Ask who pays for a request | A `preflight` call and its outcome |

The skill tells the agent to stop unless the outcome is `SPONSORED_OK`.
