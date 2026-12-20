#!/usr/bin/env bash
# #1342 K5 [E2E] — 실리뷰어 생성·저장·조회. 본체는 같은 폴더의 k5_review_priority.py (머리말 참고).
set -u
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
cd "$REPO" || exit 1
exec /home/sim/ax-cluster/.venv/bin/python -B "$REPO/tests/e2e/1342/k5_review_priority.py"
