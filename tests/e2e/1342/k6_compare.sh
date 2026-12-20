#!/usr/bin/env bash
# #1342 K6 — 새 평가와 옛 리뷰 비교 근거. 본체는 같은 폴더의 k6_compare.py (머리말 참고). K5 생성물이 먼저다.
set -u
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
cd "$REPO" || exit 1
exec /home/sim/ax-cluster/.venv/bin/python -B "$REPO/tests/e2e/1342/k6_compare.py"
