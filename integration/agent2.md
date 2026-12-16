# Integration lines

## cli.py

Add `--set` to the `verify` subparser:

```python
sv.add_argument(
    "--set",
    choices=("default", "sizing", "extended"),
    default="default",
)
```

Dispatch scenario evidence from `gasreef.verify`:

```python
if args.set == "sizing":
    scenarios = sizing_scenarios()
elif args.set == "extended":
    scenarios = extended_scenarios()
else:
    scenarios = default_scenarios(args.gas)
```

## Makefile

Add these targets:

```make
watch-record:
	$(BIN)/python scripts/record_watch.py --rpc $(RPC)

verify-sizing:
	$(BIN)/gasreef --rpc $(RPC) verify --set sizing

verify-extended:
	$(BIN)/gasreef --rpc $(RPC) verify --set extended
```

## README.md

Add this verification command:

```sh
gasreef check-proof proof/run-*.json --replay proof/replay
```

Add this monitor command:

```sh
gasreef watch --sponsor warmup --json
gasreef watch --sponsor core --json
gasreef watch --sponsor challenge --json
```

## Docs

Add the sponsor-kind rules to `docs/monitoring.md`.

Add the sizing and extended evidence sets to `docs/proofs.md`.
