VENV := .venv
BIN := $(VENV)/bin
RPC ?= public
PROOF ?= proof/run-20261211T174630Z.json

.PHONY: install test demo check-proof gas watch budget verify verify-broadcast scan docs-check

install:
	python3 -m venv $(VENV)
	$(BIN)/pip install -q -e ".[dev]"

test:
	$(BIN)/python -m pytest -q

demo:
	$(BIN)/python scripts/demo_offline.py

check-proof:
	$(BIN)/gasreef --rpc $(RPC) check-proof $(PROOF)

gas:
	$(BIN)/gasreef --rpc $(RPC) gas

watch:
	$(BIN)/gasreef --rpc $(RPC) watch --allow-empty C

budget:
	$(BIN)/gasreef --rpc $(RPC) budget

verify:
	$(BIN)/gasreef --rpc $(RPC) verify

verify-broadcast:
	$(BIN)/gasreef --rpc $(RPC) verify --broadcast

scan:
	$(BIN)/gasreef scan

docs-check:
	$(BIN)/python scripts/check_docs.py
