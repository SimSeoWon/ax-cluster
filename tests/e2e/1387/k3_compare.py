"""`#1387` K3 — 티켓 없는 등록과 파견이 이 일감의 시작 커밋과 같은가.

시나리오와 대조는 `tests/e2e/1381/k3_compare.py` 를 그대로 쓰고 기준선만 바꾼다. 인자도 같다.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "1381"))

import k3_compare                                   # noqa: E402

k3_compare.BASELINE = "6418748cdf06310603a3257cf1f12b6c96b5ccee"

if __name__ == "__main__":
    sys.exit(k3_compare.main())
