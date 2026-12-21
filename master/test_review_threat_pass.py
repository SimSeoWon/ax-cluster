"""`#1357` 위협 모델 2차 판정 공정 — 대역 chat 으로 행 선택·반영·실패 처리를 확인한다(LLM 0).

- 표지 + P0/P1 이면 chat 을 한 번 부르고, 「밖」 행만 판단 근거가 「기준 밖:」으로 바뀌어 수집기가 P3 로 읽는다.
- 표지 없으면 호출 0 · 파일 불변. P0/P1 이 없어도 호출 0.
- 호출 실패 · 답 형식 위반(번호 누락 · 밖 이유 없음)이면 파일 불변.
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master.context_synth import review_collector as RC  # noqa: E402
from master.context_synth import review_priority as RP  # noqa: E402
from master.context_synth import review_threat_pass as TP  # noqa: E402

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


MARK = "<!-- ax:threat-model 실수 방지 -->\n"
HEAD = ("| 파일 | 위험도 | 라인 | 설명 | 권장 수정 | 발생 근거 | 평가 심각도 | 발생 가능성 | 영향 범위 "
        "| 수정 위험 | 판단 근거 |\n|---|---|---|---|---|---|---|---|---|---|---|\n")
ROW_A = ("| a.py | 높음 | 10-12 | 서브셸 괄호 수 유실 | 고친다 | 코드 확정 | 높음 | 일반 | 국소 | 국소 "
         "| 흔한 여러 줄 서브셸에서 보호가 샌다 |\n")
ROW_B = ("| b.py | 높음 | 20 | 심볼릭 링크 실경로 미대조 | 고친다 | 코드 확정 | 높음 | 일반 | 국소 | 국소 "
         "| 링크 경유 쓰기가 통과한다 |\n")
ROW_C = ("| c.py | 낮음 | 30 | 로그 문구 | 고친다 | 코드 확정 | 낮음 | 일반 | 국소 | 국소 "
         "| 사소하다 |\n")
ISSUE = "## 일감 #9\n\n- 위협 모델: 실수 방지\n- 작업 성격: 실수 방지 가드\n"


def body(marker: str = MARK) -> str:
    """고정 리뷰 MD — P1 두 행 · 낮은 행 한 줄."""
    return ("# 자동 범위 리뷰 — 일감 #9\n\n" + marker + "\n### m\n\n## 2. 변경분 버그·안전성\n"
            + HEAD + ROW_A + ROW_B + ROW_C + "\n## 3. 영향 분석\n\n없음\n")


def write(text: str) -> Path:
    """임시 폴더에 리뷰 MD 를 쓴다."""
    d = Path(tempfile.mkdtemp(prefix="t1357-"))
    p = d / "2026-12-21_0000_issue9_a-b.md"
    p.write_text(text, encoding="utf-8")
    return p


def priorities(p: Path) -> dict:
    """운영 수집기로 읽어 {파일: 우선순위}."""
    return {i.file: (i.assessment or {}).get("priority")
            for i in RC.parse_review_reports(p.parent, "0000-00-00")}


class Chat:
    """대역 chat — 부른 횟수와 프롬프트를 기록하고 정해 둔 답을 낸다."""

    def __init__(self, answer="", error=None):
        self.answer, self.error, self.prompts = answer, error, []

    def __call__(self, prompt, **_kw):
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return self.answer


def test_fixture() -> None:
    """전제 — 고정 MD 의 두 행이 결정표에서 P1 이다."""
    p = write(body())
    pr = priorities(p)
    check("전제: a·b 는 P0/P1, c 는 아니다", pr.get("a.py") in ("P0", "P1")
          and pr.get("b.py") in ("P0", "P1") and pr.get("c.py") not in ("P0", "P1"), str(pr))


def test_marked_out() -> None:
    """표지 + P0/P1 → 한 번 묻고 밖 행만 「기준 밖:」 → 수집기 P3."""
    p = write(body())
    chat = Chat("설명 한 줄\n1 | 흔한 사용 | 여러 줄 서브셸은 평소에 쓴다\n2 | 환경에 없는 전제 | 링크를 먼저 만들어야 된다\n")
    logs = []
    r = TP.apply(p, chat=chat, issue_context=ISSUE, logf=logs.append)
    check("호출 1회", len(chat.prompts) == 1, str(len(chat.prompts)))
    check("상태 done · 2행 판정 · 밖 1", r == {"state": "done", "why": "", "asked": 2, "out": 1}, str(r))
    text = p.read_text(encoding="utf-8")
    check("b 행 판단 근거가 「기준 밖: 항목 — 근거」", f"| {RP.OUT_OF_SCOPE_PREFIX} 환경에 없는 전제 — 링크를 먼저 만들어야 된다 |" in text)
    check("a 행 판단 근거는 그대로", "| 흔한 여러 줄 서브셸에서 보호가 샌다 |" in text)
    pr = priorities(p)
    check("수집기: b → P3 · a 는 그대로 P0/P1", pr.get("b.py") == "P3" and pr.get("a.py") in ("P0", "P1"), str(pr))
    check("프롬프트에 위협 모델·작업 성격·두 행", "위협 모델: 실수 방지" in chat.prompts[0]
          and "작업 성격: 실수 방지 가드" in chat.prompts[0] and "a.py" in chat.prompts[0]
          and "b.py" in chat.prompts[0] and "c.py" not in chat.prompts[0])
    check("#1358 프롬프트에 1차 판단 근거가 없다", "보호가 샌다" not in chat.prompts[0]
          and "링크 경유 쓰기가 통과한다" not in chat.prompts[0] and "판단 근거" not in chat.prompts[0])
    check("#1358 프롬프트에 항목 넷과 설명", all(x in chat.prompts[0] for x in TP.ITEMS)
          and "서브셸 괄호 수 유실" in chat.prompts[0] and "라인: 10-12" in chat.prompts[0])
    check("로그에 반영 행이 남는다", any("b.py:20 기준 밖" in m for m in logs), str(logs))


def test_no_marker() -> None:
    """표지 없음 → 호출 0 · 파일 불변."""
    text = body(marker="")
    p = write(text)
    chat = Chat("1 | 조작한 입력 | x\n2 | 조작한 입력 | y\n")
    r = TP.apply(p, chat=chat, issue_context=ISSUE)
    check("표지 없음: 호출 0 · 불변", not chat.prompts and r["state"] == "skip"
          and p.read_text(encoding="utf-8") == text, str(r))


def test_no_candidates() -> None:
    """P0/P1 행 없음 → 호출 0."""
    text = "# r\n\n" + MARK + "\n### m\n\n## 2. 변경분 버그·안전성\n" + HEAD + ROW_C
    p = write(text)
    chat = Chat("")
    r = TP.apply(p, chat=chat, issue_context=ISSUE)
    check("P0/P1 없음: 호출 0 · 불변", not chat.prompts and r["why"] == "P0/P1 없음"
          and p.read_text(encoding="utf-8") == text, str(r))


def test_failures_keep_file() -> None:
    """호출 실패 · 형식 위반이면 파일 불변."""
    cases = {
        "호출 실패": Chat(error=RuntimeError("한도")),
        "번호 누락": Chat("2 | 조작한 입력 | 이유\n"),
        "밖 근거 없음": Chat("1 | 흔한 사용 | -\n2 | 환경에 없는 전제 | -\n"),
        "번호 중복": Chat("1 | 흔한 사용 | -\n1 | 조작한 입력 | x\n2 | 흔한 사용 | -\n"),
        "모르는 항목": Chat("1 | 흔한 사용 | a\n2 | 아마 드묾 | b\n"),
        "옛 안/밖 형식": Chat("1 | 안 | -\n2 | 밖 | 이유\n"),
        "엉뚱한 답": Chat("모두 기준 안입니다"),
    }
    for name, chat in cases.items():
        text = body()
        p = write(text)
        r = TP.apply(p, chat=chat, issue_context=ISSUE)
        check(f"{name}: failed · 파일 불변", r["state"] == "failed"
              and p.read_text(encoding="utf-8") == text, str(r))


def test_all_inside() -> None:
    """전부 흔한 사용 → 파일 불변 · done."""
    text = body()
    p = write(text)
    r = TP.apply(p, chat=Chat("1 | 흔한 사용 | a\n2 | **흔한 사용** | b\n"), issue_context=ISSUE)
    check("전부 흔한 사용(장식 포함): done · 불변", r["state"] == "done" and r["out"] == 0
          and p.read_text(encoding="utf-8") == text, str(r))


def test_adversarial_skip() -> None:
    """R1150-1 — 「적대적」은 기준 밖 항목이 없다 → 2차 판정 건너뜀(호출 0 · 파일 불변 · P0/P1 유지)."""
    text = body(marker="<!-- ax:threat-model 적대적 -->\n")
    p = write(text)
    chat = Chat("1 | 조작한 입력 | 일부러 꾸민 입력\n2 | 환경에 없는 전제 | 링크\n")
    logs = []
    r = TP.apply(p, chat=chat, issue_context=ISSUE.replace("실수 방지\n", "적대적\n", 1), logf=logs.append)
    check("적대적: 호출 0 · skip · 불변", not chat.prompts and r["state"] == "skip"
          and p.read_text(encoding="utf-8") == text, str(r))
    pr = priorities(p)
    check("적대적: a·b 는 그대로 P0/P1", pr.get("a.py") in ("P0", "P1") and pr.get("b.py") in ("P0", "P1"), str(pr))
    check("적대적: 건너뜀 로그 한 줄", sum("적대적" in m and "건너뜀" in m for m in logs) == 1, str(logs))


def test_prompt_line_colon() -> None:
    """R1150-2 — 파일 칸에 콜론이 있어도 프롬프트의 라인은 라인 칸 값이다."""
    text = body().replace("| b.py | 높음 | 20 |", "| C:/w/b.py | 높음 | 20 |")
    p = write(text)
    chat = Chat("1 | 흔한 사용 | a\n2 | 흔한 사용 | b\n")
    TP.apply(p, chat=chat, issue_context=ISSUE)
    check("콜론 파일: 「라인: 20」", chat.prompts and "파일: C:/w/b.py · 라인: 20 ·" in chat.prompts[0],
          str([ln for ln in (chat.prompts or [""])[0].splitlines() if "b.py" in ln]))


def main() -> int:
    """모든 검사를 돌리고 요약을 찍는다."""
    for t in (test_fixture, test_marked_out, test_no_marker, test_no_candidates,
              test_failures_keep_file, test_all_inside, test_adversarial_skip,
              test_prompt_line_colon):
        print(f"[{t.__name__}]")
        t()
    total = PASS + FAIL
    if FAIL:
        print(f"FAIL test_review_threat_pass: {PASS}/{total} 통과")
        return 1
    print(f"OK test_review_threat_pass: {PASS}/{total} 통과")
    return 0


if __name__ == "__main__":
    sys.exit(main())
