"""`#1353` 일감 스펙 위협 모델 기준 — 리뷰 규칙 · 머리 표지 · 결정표.

#1346 계약 ②③④ 를 LLM 없이 확인한다.
- 일감 절에 `위협 모델:` 줄이 있을 때만 프롬프트에 「기준 밖:」 규칙이 실린다(없으면 바이트 그대로).
- 리뷰 MD 머리 표지(`<!-- ax:threat-model 값 -->`)가 있는 파일의 행만 결정표가 위협 모델을 받는다.
- 판단 근거가 「기준 밖:」 + 표지 있음 → P0/P1 금지 · P3 상한. 표지 없음 → 종전 우선순위.
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master.context_synth import review_collector as RC  # noqa: E402
from master.context_synth import review_gen as RG  # noqa: E402
from master.context_synth import review_priority as RP  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    """결과 한 줄을 찍고 센다."""
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [통과] {name}")
    else:
        FAIL += 1
        print(f"  [실패] {name} {detail}")


ISSUE_WITH = ("## 일감 #9 스펙\n\n## 범위·비범위\n\n- 범위: x\n"
              "- 위협 모델: 실수 방지\n- 작업 성격: 검사용 로그\n")
ISSUE_WITHOUT = "## 일감 #9 스펙\n\n## 범위·비범위\n\n- 범위: x\n"
ISSUE_BAD = ISSUE_WITHOUT + "- 위협 모델: 아무거나\n"


def test_threat_line() -> None:
    """위협 모델 줄 파싱 — 허용 값만 받는다."""
    check("줄 있음 → 실수 방지", RG.threat_model_of(ISSUE_WITH) == "실수 방지")
    check("적대적도 받는다",
          RG.threat_model_of(ISSUE_WITHOUT + "- 위협 모델: `적대적`\n") == "적대적")
    check("줄 없음 → 빈 값", RG.threat_model_of(ISSUE_WITHOUT) == "")
    check("허용 밖 값 → 빈 값", RG.threat_model_of(ISSUE_BAD) == "")
    check("빈 일감 절 → 빈 값", RG.threat_model_of("") == "")
    check("표지 한 줄", RG.threat_marker(ISSUE_WITH) == "<!-- ax:threat-model 실수 방지 -->\n")
    check("표지 없음", RG.threat_marker(ISSUE_WITHOUT) == "")


def test_prompt_rule() -> None:
    """규칙 한 줄은 줄이 있을 때만 — 없으면 프롬프트가 같다."""
    base = dict(diff="+x\n", files=["a.py"], commit="abc", kind="code")
    with_line = RG.build_prompt(**base, issue_context=ISSUE_WITH)
    without = RG.build_prompt(**base, issue_context=ISSUE_WITHOUT)
    bad = RG.build_prompt(**base, issue_context=ISSUE_BAD)
    check("줄 있음 → 규칙 실림", RG.THREAT_RULE in with_line)
    check("줄 없음 → 규칙 없음", RG.THREAT_RULE not in without)
    check("허용 밖 값 → 규칙 없음", RG.THREAT_RULE not in bad)
    check("줄 없음 프롬프트 = 규칙 뺀 줄 있음 프롬프트 구조",
          with_line.replace(RG.THREAT_RULE, "", 1).replace(ISSUE_WITH, ISSUE_WITHOUT) == without)
    check("규칙이 접두를 말한다", RP.OUT_OF_SCOPE_PREFIX in RG.THREAT_RULE)
    # `#1355` — 보호 우회 접두보다 기준 밖이 먼저다 · 글 안 한 줄 예 · 예시 표에는 행을 넣지 않는다
    check("규칙이 보호 우회 접두와의 우선순위를 말한다",
          all(p in RG.THREAT_RULE for p in RP.PROTECTION_PREFIXES) and "기준 밖이 먼저다" in RG.THREAT_RULE)
    check("규칙 안에 판단 근거 예 한 줄", f"예: `{RP.OUT_OF_SCOPE_PREFIX}" in RG.THREAT_RULE)
    check("예시 표에는 기준 밖 행이 없다",
          RP.OUT_OF_SCOPE_PREFIX not in RG.format_example("code")
          and with_line.count(RP.OUT_OF_SCOPE_PREFIX) == RG.THREAT_RULE.count(RP.OUT_OF_SCOPE_PREFIX))


ROW = ("| a.py | 높음 | 3 | 드문 철자 우회 | 막는다 |"
       " 코드 확정 | 높음 | 특정 | 코어 | 국소 | {reason} |")
HEAD = RG._SAFETY_FULL + "\n|---|---|---|---|---|---|---|---|---|---|---|\n"


def _doc(marker: str, reason: str) -> str:
    return ("# 자동 코드 리뷰 — abc\n\n- 커밋: `abcdef12`\n- 작성자: t\n" + marker + "\n"
            "### master/\n\n## 1. 변경분 코딩 컨벤션\n\n| 파일 | 항목 | 위반 내용 | 라인 | 심각도 |\n"
            "|---|---|---|---|---|\n\n## 2. 변경분 버그·안전성\n\n" + HEAD
            + ROW.format(reason=reason) + "\n\n## 3. 영향 분석\n\n없음\n")


def _priority_of(text: str) -> list:
    with tempfile.TemporaryDirectory() as d:
        Path(d, "2026-12-20_0000_abcdef12.md").write_text(text, encoding="utf-8")
        issues = RC.parse_review_reports(Path(d), "2026-01-01")
    return [i.assessment["priority"] for i in issues if i.assessment]


def test_collector() -> None:
    """수집기 — 표지 있는 파일의 기준 밖 행만 P3 상한."""
    marker = "<!-- ax:threat-model 실수 방지 -->"
    out = "기준 밖: 실수 방지 기준에서 일부러 조작한 입력이 있어야 되는 우회"
    prot = "특정 설정에서 가드를 넘는다"
    check("표지+기준 밖 → P3", _priority_of(_doc(marker, out)) == ["P3"],
          str(_priority_of(_doc(marker, out))))
    check("무표지+기준 밖 → 종전 P1", _priority_of(_doc("", out)) == ["P1"],
          str(_priority_of(_doc("", out))))
    check("표지+기준 안 근거 → 종전 P1", _priority_of(_doc(marker, prot)) == ["P1"],
          str(_priority_of(_doc(marker, prot))))


def test_priority_table() -> None:
    """결정표 — 표지 있고 기준 밖이면 P0/P1/P2 → P3, 나머지·표지 없음은 종전."""
    reasons = ("기준 밖: 이유", "기준밖: 이유", "기준 밖:", "보안 우회: 이유", "그냥 서술")
    bad = 0
    total = 0
    for basis in RP.BASIS:
        for sev in RP.SEVERITY:
            for lik in RP.LIKELIHOOD:
                for imp in RP.IMPACT:
                    for reason in reasons:
                        cells = [basis, sev, lik, imp, "국소", reason]
                        old = RP.assess(cells)["priority"]
                        none = RP.assess(cells, threat="")["priority"]
                        new = RP.assess(cells, threat="실수 방지")["priority"]
                        total += 1
                        if none != old:
                            bad += 1
                        out = RP._out_of_scope_reason(reason)
                        if out and old in ("P0", "P1", "P2"):
                            bad += new != "P3"
                        elif new != old:
                            bad += 1
    check(f"결정표 {total}조합 — 표지 없음 불변 · 기준 밖만 P3 상한", bad == 0, f"어긋남 {bad}")
    check("빈 이유 접두는 기준 밖 아님", not RP._out_of_scope_reason("기준 밖:"))


def main() -> int:
    """전부 돌리고 합계를 찍는다."""
    for fn in (test_threat_line, test_prompt_rule, test_collector, test_priority_table):
        print(f"[{fn.__name__}]")
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_review_threat: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
