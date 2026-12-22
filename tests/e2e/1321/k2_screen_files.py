"""`#1321` K2 — 읽기 전용 `screen-files` 명령이 새 규칙으로 돈다.

운영 명령(`python -m master.health_check screen-files AXCluster`)을 색인 미러의 HEAD 에 대해 부른다.
표본은 사람 확정 H 파일과 팬인이 큰 공유 모듈이다. 확인: 규칙 버전 hc-static:2 · 중요도(S5)만으로 의심이 된
파일 0 · S6~S8 근거가 표본 어딘가에 실림 · 검사 못 한 파일 0. 기록은 남기지 않는다(명령이 읽기 전용).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from master.context_search.paths import resolve  # noqa: E402

SAMPLES = ["client/runtime/client_mcp.py", "master/issue_flow.py", "master/issue_infra.py",
           "master/task_queue/server.py", "master/health_common.py", "master/context_search/paths.py"]


def main() -> int:
    repo = resolve("AXCluster").repo
    rev = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True,
                         capture_output=True, text=True).stdout.strip()
    run = subprocess.run([sys.executable, "-B", "-m", "master.health_check", "screen-files", "AXCluster",
                          "--rev", rev, "--paths", *SAMPLES], cwd=ROOT, capture_output=True, text=True,
                         env={**os.environ, "PYTHONPATH": str(ROOT)})
    if run.returncode not in (0, 1) or not run.stdout.strip().startswith("{"):
        print(run.stdout[-2000:], run.stderr[-2000:])
        print(f"screen-files 실패 rc={run.returncode}")
        return 1
    got = json.loads(run.stdout)
    bad = []
    seen = set()
    for path, found in sorted(got["checked"].items()):
        signals = {f["signal"] for f in found}
        seen |= signals
        total = sum(f["score"] for f in found)
        print(f"{total:6.2f} {path} · {' '.join(sorted(signals)) or '-'}")
        if found and sum(f["score"] for f in found if f["signal"] != "S5") <= 0:
            bad.append(f"중요도만으로 의심: {path}")
    if got["rule_version"] != "hc-static:2":
        bad.append(f"규칙 버전 {got['rule_version']}")
    if not seen & {"S6", "S7", "S8"}:
        bad.append("S6~S8 근거 없음")
    if got["unexamined"]:
        bad.append(f"검사 못 함 {got['unexamined']}")
    for b in bad:
        print(f"[실패] {b}")
    if bad:
        return 1
    print(f"리비전 {rev[:12]} · 표본 {len(SAMPLES)} · {got['rule_version']} · 팬인 단독 의심 0 · S6~S8 근거 있음")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
