#!/usr/bin/env bash
# #1341 동작 보존 — 실제 훅 출력이 분할 전 기준선(baseline.txt)과 바이트 동일한지 본다.
# 사용: bash tests/e2e/1341/snapshot.sh <훅 경로> [--write]   (--write = 기준선을 다시 뜬다, 분할 전 main 에서만)
set -u
HOOK=$(realpath "$1")
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../../.." && pwd)
PY=/home/sim/ax-cluster/.venv/bin/python
OUT=$(mktemp)
n=0
for j in "$ROOT"/tests/e2e/1339/k*.json "$ROOT"/tests/e2e/1360/k3_split.json; do
  n=$((n + 1))
  out=$(cd /tmp && "$PY" "$HOOK" --source claude < "$j")
  printf '%s rc=%s %s\n' "$(basename "$j")" "$?" "$out" >> "$OUT"
done
if [ "${2:-}" = "--write" ]; then
  cp "$OUT" "$HERE/baseline.txt"
  echo "기준선 기록 $n건"
  exit 0
fi
if diff -u "$HERE/baseline.txt" "$OUT"; then
  echo "기준선과 같다 $n/$n"
  exit 0
fi
echo "기준선과 다르다"
exit 1
