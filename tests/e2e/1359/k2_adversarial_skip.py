"""#1359 E2E — 리뷰 저장 직후 실경로(review_runner.threat_pass → review_threat_pass.apply).

인자: review_runner.py 경로(일감 worktree 기준). 임시 리뷰 MD 하나에 운영 함수를 그대로 돌린다.
"""
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

runner = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(runner.parents[2]))
from master.context_synth import review_runner as RR  # noqa: E402
from master.context_synth import review_collector as RC  # noqa: E402

assert Path(RR.__file__).resolve() == runner, RR.__file__
HEAD = ("| 파일 | 위험도 | 라인 | 설명 | 권장 수정 | 발생 근거 | 평가 심각도 | 발생 가능성 | 영향 범위 "
        "| 수정 위험 | 판단 근거 |\n|---|---|---|---|---|---|---|---|---|---|---|\n")
ROW = "| b.py | 높음 | 20 | 조작 입력 우회 | 고친다 | 코드 확정 | 높음 | 일반 | 국소 | 국소 | 우회가 통과한다 |\n"
MARK = "적대적"
d = Path(tempfile.mkdtemp(prefix="e2e1359-"))
p = d / "2026-12-22_0000_issue9_a-b.md"
p.write_text("# 자동 범위 리뷰\n\n<!-- ax:threat-model " + MARK + " -->\n\n### m\n\n## 2. 변경분 버그·안전성\n"
             + HEAD + ROW + "\n## 3. 영향 분석\n\n없음\n", encoding="utf-8")
before = p.read_text(encoding="utf-8")
calls = []


def ask(prompt, **_kw):
    calls.append(prompt)
    return "1 | 조작한 입력 | 일부러 꾸민 입력"


logs = []
RR.threat_pass(SimpleNamespace(error="", written=str(p), format_ok=True), ask,
               "## 일감 #9\n\n- 위협 모델: " + MARK + "\n", logs.append)
pri = {i.file: (i.assessment or {}).get("priority") for i in RC.parse_review_reports(d, "0000-00-00")}
for m in logs:
    print(m)
print(f"{MARK} 호출{len(calls)} {pri.get('b.py')} 파일{'불변' if p.read_text(encoding='utf-8') == before else '변경'}")
ok = not calls and pri.get("b.py") == "P1" and p.read_text(encoding="utf-8") == before
if MARK == "적대적" and ok:
    print(f"결과: 적대적 건너뜀 호출{len(calls)} {pri.get('b.py')}")
else:
    print("결과:", "통과" if ok else "실패")
sys.exit(0 if ok else 1)
