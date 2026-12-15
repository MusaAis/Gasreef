VENV := .venv
BIN := $(VENV)/bin
RPC ?= public
PROOF ?= proof/run-20261211T174630Z.json

.PHONY: web-test reproduce record-proof repro audit-replay try size audit-record install test demo check-proof gas watch budget verify verify-broadcast scan docs-check survey scale check-scale scale-summary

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

ADDR ?= 0xa948284A74a00613aa3cF1F33FEE3b359047f61C
TX ?= 0x58702c67f84cc78e14590c79c788cefc0acf2e5956a5f4b6337217fa545ac06d

try:
	$(BIN)/gasreef --rpc $(RPC) preflight --from $(ADDR) \
		--sponsor challenge --app-run 1
	$(BIN)/gasreef --rpc $(RPC) explain $(TX)

size:
	$(BIN)/gasreef --rpc $(RPC) size --from $(ADDR) --app-run 1

audit-record:
	$(BIN)/python scripts/record_audit.py --rpc $(RPC)

audit-replay:
	$(BIN)/gasreef audit --replay proof/audit

repro:
	$(BIN)/python repro.py

web-test:
	node --test web/test/index.js

reproduce:
	$(BIN)/python scripts/reproduce.py

record-proof:
	$(BIN)/python scripts/record_proof.py --rpc $(RPC)

survey:
	$(BIN)/python scripts/survey.py $(SURVEY)

scale:
	sh scripts/scale.sh $(ROUNDS)

check-scale:
	$(BIN)/gasreef --rpc $(RPC) check-proof $$(ls proof/scale/run-*.json)

scale-summary:
	$(BIN)/python scripts/run_summary.py
