"""`#1466` K3 — 재기동 뒤에는 운영 서비스를 부르는 시험과 표시한 시험만 돌고 나머지는 이름을 남긴다.

실제 `issue_wrapup._e2e` 를 부른다. 첫 케이스는 운영 8103 을 읽기로 부른다. 일감 본문만 임시 것이다.

실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1466/k3_after_restart.py
"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from master import issue_infra as INF            # noqa: E402
from master import issue_wrapup as W             # noqa: E402

with tempfile.TemporaryDirectory() as d:
    mark, args = Path(d) / "ran", Path(d) / "args.json"
    args.write_text("{}", encoding="utf-8")
    body = f"""<!-- ax:spec:begin v=1 -->
## 완료 조건

- K1 [E2E] 운영 서비스 · 경로: master/mcp_call.py · 입력: 없음 · 기대: AXCluster · 명령: {sys.executable} -m master.mcp_call list_projects_tool --args-file {args}
- K2 [E2E] 긴 시험 · 경로: tests/e2e/a.sh · 입력: 없음 · 기대: rc=0 · 명령: echo K2 >> {mark}; tests/e2e/a.sh
- K3 [통합] 표시한 시험 · 기대: K3 · 명령: echo K3 | tee -a {mark} · 재기동 뒤: 다시
- K4 [통합] 전체 검사 · 기대: rc=0 · 명령: echo K4 >> {mark}
<!-- ax:spec:end -->"""
    INF.default_getter = lambda n: {"description": body}
    results, why, skipped = W._e2e(1466, ROOT)
    ran = mark.read_text().split() if mark.exists() else []
for r in results:
    print(f"{r['id']} rc={r['rc']} ok={r['ok']} 끝줄 {(r['tail'] or [''])[-1][:120]}")
good = ([r["id"] for r in results] == ["K1", "K3"] and all(r["ok"] for r in results) and skipped == ["K2", "K4"]
        and ran == ["K3"] and not why)
print(f"돌린 것 {len(results)} · 생략 {len(skipped)}" if good else f"틀림 — {why} {skipped} {ran}")
sys.exit(0 if good else 1)
