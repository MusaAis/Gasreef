#!/bin/sh
# Repeat the six boundary scenarios. Each round sends 6 transactions and is re-read from the chain
# before the next round starts. It stops at the first round that has a failed check.
# Usage: sh scripts/scale.sh [ROUNDS]            dry run: predictions only, nothing sent
#        BROADCAST=1 sh scripts/scale.sh [ROUNDS]  sends ROUNDS x 6 transactions
set -e
N=${1:-2}
BIN=${BIN:-.venv/bin}
OUT=${OUT:-proof/scale}
RPC=${RPC:-public}
mkdir -p "$OUT"
if [ "$BROADCAST" != 1 ]; then
  "$BIN/gasreef" --rpc "$RPC" verify --out "$OUT" --proof-md /dev/null
  echo "dry run: $N round(s) would send $((N * 6)) transactions"
  echo "quota per round: account A and account B each reserve 0.00015 PROS"
  echo "send with: BROADCAST=1 sh scripts/scale.sh $N"
  exit 0
fi
i=1
while [ "$i" -le "$N" ]; do
  echo "round $i of $N"
  "$BIN/gasreef" --rpc "$RPC" verify --broadcast --out "$OUT" --proof-md /tmp/gasreef-scale.md || {
    echo "stopped: a check failed in round $i"
    exit 2
  }
  F=$(ls -t "$OUT"/run-*.json | head -1)
  "$BIN/gasreef" --rpc "$RPC" check-proof "$F" >/tmp/gasreef-scale-check.txt || {
    tail -5 /tmp/gasreef-scale-check.txt
    echo "stopped: check-proof failed for $F"
    exit 2
  }
  tail -1 /tmp/gasreef-scale-check.txt
  i=$((i + 1))
done
echo "done: $(ls "$OUT"/run-*.json | wc -l) runs in $OUT"
