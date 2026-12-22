"""`#1364` K4 — 구조 지표: 분기 복잡도·함수 줄 상한과 상태 파일 헬퍼 중복(④) 소멸.

- `master/interview_ledger.py`·`master/json_state.py`·`master/stop_judge.py` 에 함수 지표 위반(분기 복잡도 40 · 함수 줄 120 초과)이 없다.
- 네 모듈(`interview_ledger`·`issue_lock`·`context_synth/issue_track`·`case_preview`)의 `_save`·`_locked` 본문끼리
  같은 8줄 창이 없다(건강도 검사의 중복 블록 기준).
- 시작 리비전..HEAD 구조 증감에 신규 위반이 없다(커밋 전에는 HEAD 가 시작 리비전이라 비교 대상이 없다).
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

from master import health_delta as hd  # noqa: E402
from master import health_metrics as hmet  # noqa: E402
from master.context_search.paths import resolve  # noqa: E402

ROOT = common.ROOT
FUNC = ("function_complexity", "function_lines")
TARGETS = ("master/interview_ledger.py", "master/json_state.py", "master/stop_judge.py")
HELPERS = ("master/interview_ledger.py", "master/issue_lock.py", "master/context_synth/issue_track.py",
           "master/case_preview.py", "master/json_state.py")


def _helper_text(path: str) -> str:
    """파일 안 `_save`·`_locked`(공용 모듈은 전부) 함수 본문만 모은다."""
    p = ROOT / path
    if not p.exists():
        return ""
    text = p.read_text(encoding="utf-8")
    lines = text.splitlines()
    out = []
    for node in ast.parse(text).body:
        if isinstance(node, ast.FunctionDef) and (path.endswith("json_state.py") or node.name in ("_save", "_locked")):
            start = min([d.lineno for d in node.decorator_list] + [node.lineno])
            out.extend(lines[start - 1:node.end_lineno])
    return "\n".join(out)


def main() -> int:
    bad = []
    for path in TARGETS:
        p = ROOT / path
        if not p.exists():
            bad.append(f"{path} 없음")
            continue
        for f in hd._metrics(path, p.read_text(encoding="utf-8")):
            if f["metric"] in FUNC:
                bad.append(f"{path}:{f['line']} {f['detail']}")
    owners: dict = {}
    for path in HELPERS:
        for line, h in hmet._windows(_helper_text(path)):
            owners.setdefault(h, set()).add(path)
    dups = sorted({" · ".join(sorted(v)) for v in owners.values() if len(v) > 1})
    bad += [f"중복 블록 — {d}" for d in dups]
    delta = hd.structure_delta(resolve("AXCluster"), str(ROOT), common.BASE, "HEAD")
    bad += [f"신규 {n['path']}:{n['line']} {n['detail']}" for n in delta["new"]]
    for b in bad:
        print("[위반]", b)
    print(f"K4 구조: 함수 지표·중복 ④·신규 위반 {len(bad)}건 — " + ("구조 목표 충족" if not bad else "미충족"))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
