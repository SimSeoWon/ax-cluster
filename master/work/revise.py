"""상한 있는 재시도 — 막힌 태스크를 다시 맡길지, 다른 워커에 넘길지, 끝낼지 가르는 판정 (`#388`).

사유가 있다고 곧바로 끝내지 않는다. 기본은 다시 맡기는 것이고, 시도가 `MAX_ATTEMPTS` 에 닿으면 끝낸다. 사유는 티켓에
적어 다음 워커가 읽는다(`ticket_run.feedback`). 한도 소진·인증·실행 환경 실패와 같은 출력의 반복은 다시 맡겨도
소용없으므로 따로 가른다.

[중요] 상한은 협상 대상이 아니다. 무한 재시도는 만들지 않는다.
"""
from __future__ import annotations

import hashlib

from . import branch_names

# 🔴 원전 `_DEFAULT_MAX_ATTEMPTS` 와 같은 값이다. 바꾸려면 원전 근거부터 바꾼다.
MAX_ATTEMPTS = 3

PASS, REVISE, REJECT = "pass", "revise", "reject"

# [중요] 주석 여는 줄은 **판정 표식**이다 — 다음 시도에서 이전 잔재를 걷어낼 때 이것으로 찾는다.
#    원전과 같은 문자열을 쓴다(`/* AUTO-VERIFY FEEDBACK`).
FEEDBACK_OPEN = "/* AUTO-VERIFY FEEDBACK"
FEEDBACK_CLOSE = "*/"
# 🔴 [중요] **`.py` 는 C 주석을 못 쓴다** (`#806`, 실측 2026-10-11 — `SyntaxError: invalid
#    character '—'`). 원전은 UE5/C++ 만 받아서 C 모양 하나였다. `#695` 로 `.py` 조각이 생겨
#    확장자로 고른다 — `.py` 는 `#` 줄 주석 블록, 나머지는 원전 모양 그대로다.
PY_FEEDBACK_OPEN = "# AUTO-VERIFY FEEDBACK"
PY_FEEDBACK_CLOSE = "# END AUTO-VERIFY FEEDBACK"
# [중요] 피드백 커밋의 제목 접두어 — **워커에게 가는 지시**이지 결과가 아니다. 재작업 통합
#    (`review.integrate_durables(rework=True)`)이 이 접두어로 결과 커밋과 가른다(#805).
#    단일 정본은 `branch_names.FEEDBACK_COMMIT_PREFIX` 다. 이제 이 커밋을 만들지 않는다(`#1519`) —
#    옛 브랜치에 남은 것을 `review` 가 가르는 데만 쓴다. 여기 이름은 기존 호출자를 위한 재수출이다.
#    [주의] `review.py` 는 요청자에 배달되고 이 파일은 아니다 — 상수를 여기 두면 배달 폐포가 깨진다.
FEEDBACK_COMMIT_PREFIX = branch_names.FEEDBACK_COMMIT_PREFIX


# 🔴 **실행 환경이 죽은 신호** (`#391` 완결 · 실측 2026-09-12) ─────────────────────────
#
# [중요] **환경 실패를 코드 실패로 읽으면 상한을 태운다.** `#391` 이 이미 적어 둔 것이
# 그대로 재현됐다 — *"실패의 「받을 곳」이 셋인데 갈래가 둘뿐이라 환경 실패가 코드 실패로
# 위장돼 상한 3회를 태웠다"*. 2026-09-12 실물: `.2` 의 codex 가 SSH(세션 0)에서
# `ax-work` SKILL.md 조차 못 읽고(`0xC0000142`) 계약 없이 본문을 썼고, 층1 이 `[PSEUDO]`
# 잔재로 막았다. 시스템은 그것을 「코드를 덜 썼다」로 읽고 **세 번 더 태웠다.**
#
# [중요] **피드백으로 고칠 수 없는 실패다.** 워커에게 *"[PSEUDO] 를 채워라"* 를 다시 보내도
# 그 기계에서는 스킬을 읽을 수 없다. 재시도는 토큰만 쓴다 — 그래서 **첫 번째에 멈춘다.**
# [주의] 판정 근거는 **지휘자가 자기 입으로 한 말**이다(`#391` 이 남기게 만든 그 출력).
#    새 신호를 지어내지 않는다.
ENV_MARKERS = (
    "0xC0000142",          # DLL 초기화 실패 — Windows Session 0 에서 샌드박스 자식이 죽는다
    "-1073741502",         # 같은 값의 10진 표현 (`exit_code` 필드에 이렇게 찍힌다)
    "CreateProcessAsUserW failed",
    "connecting runner pipe-in",   # elevated runner 가 세션 9 파이프를 못 잡을 때
)

# 🔴 **자원이 떨어진 신호** (사용자 지적 2026-09-12: *"토큰 부족이라던지 하는 상황에도
# 동일한 배선이 필요해보여"*) ────────────────────────────────────────────────────
#
# [중요] **환경 실패와 같은 부류다** — 코드 실패가 아니고, 재시도하면 **한도를 더 태운다.**
# 실측 2026-09-04(`lanes.py` 머리말): *"`429 You've hit your session limit` 을 맞자 4조각 중
# 3이 동시에 죽고 라운드가 02:30 까지 보류됐다"* — 한도가 **공용 자원**이라 그렇다.
#
# 🔴 [중요] **환경 실패와 다른 점 하나: 조각을 죽이지 않는다.** 다른 워커는 멀쩡할 수 있으므로
# `pending` 으로 되돌려 남이 집게 한다. 큐가 이미 그 동작을 갖고 있다 —
# `logic_lifecycle.py:196` 이 `reason == "quota_exhausted"` 를 받으면 `pending` 으로 되돌리고
# 그 워커를 **5시간 차단**한다(`quota_blocked_workers`).
#
# 🔴 [주의] **그런데 그 사유를 아무도 보내지 않고 있었다** — 배관은 있는데 만드는 코드가
# 0건이었다. `#388` 이 `needs_revision` 에서 겪은 것과 **같은 병**이고, `revise.py` 주석이
# 그 사실을 적어 두기까지 했다. 이 상수가 그 빈 칸을 메운다.
QUOTA_MARKERS = (
    "429",                          # HTTP 상태 — claude/codex 공통
    "session limit",                # `You've hit your session limit`
    "usage limit",
    "rate limit",
    "quota",
    "insufficient_quota",
)

QUOTA = "quota"            # 다섯 번째 갈래 — 죽이지 않고 **다른 워커에게 넘긴다**


def quota_exhausted(texts) -> str:
    """지휘자 출력에서 **자원이 떨어진 증거**를 찾는다. 없으면 빈 문자열.

    [주의] `429` 는 흔한 숫자라 오탐이 날 수 있다 — 그래서 **`\"429\"` 로 굳어진 형태**나
    상태 코드 문맥만 본다. 나머지 표지는 문구 자체가 충분히 특정적이다.
    """
    for t in texts or ():
        s = str(t or "")
        low = s.lower()
        for m in QUOTA_MARKERS:
            if m == "429":
                if "429" in s and any(k in low for k in ("limit", "quota", "too many", "retry")):
                    return "429"
                continue
            if m in low:
                return m
    return ""


ENV = "environment"        # `pass`/`revise`/`reject` 와 나란한 네 번째 갈래


AUTH_MARKERS = (
    "AX_CLAUDE_AUTH_FAILED",
    "Failed to authenticate: OAuth session expired and could not be refreshed",
)


def authentication_failure(texts) -> str:
    """AX 사전 검사 표식과 실제 Claude OAuth 만료 오류만 판정한다."""
    for text in texts or ():
        for marker in AUTH_MARKERS:
            if marker in str(text or ""):
                return marker
    return ""


def environment_failure(texts) -> str:
    """지휘자 출력에서 **실행 환경이 죽은 증거**를 찾는다. 없으면 빈 문자열.

    [중요] **텍스트 매칭이다** — 이 값들은 OS·codex 가 내는 고정 문자열이고, 우리가 만드는
    것이 아니다. 다른 신호를 지어내지 않는다.
    """
    for t in texts or ():
        s = str(t or "")
        for m in ENV_MARKERS:
            if m in s:
                return m
    return ""


# 🔴 **출력이 직전 시도와 같으면 재시도는 무의미하다** (`#615` · 사용자 결정 2026-10-03 (가)) ──
#
# [DOC] 실측 2026-09-12(`#401` 라운드 1·2): 지휘자가 승인을 요구하며 `RESULT: BLOCKED` 했고,
#    **세 시도의 출력이 글자도 토큰 수도 동일**했다 — 조각 2건 × 3시도 = 6회를 같은 거절에 썼다.
#    한도(QUOTA)·환경(ENV) 어느 갈래에도 안 걸려 `classify` 로 떨어졌기 때문이다.
# [DOC] 원인 표지 목록을 두지 않는다(그건 (나)안 — 기각). 원인과 무관하게 「직전과 같은 출력」
#    하나로 멈춘다. 다음에 올 다른 종류의 거절에도 같은 규칙이 듣는다.
# [DOC] 지문은 큐가 이미 저장하는 `last_feedback`(submit_fail detail 의 앞 600자, revise 일 때만)
#    에 실려 다음 시도로 넘어간다 — 큐 스키마를 바꾸지 않는다. 형식은 `FP_PREFIX` + 12 hex + `]`.
FP_PREFIX = "[fp:"
REPEAT = "repeat"          # 여섯 번째 갈래 — 같은 출력의 반복이다. 재시도하지 않고 종결한다


def output_fingerprint(texts) -> str:
    """지휘자 출력의 지문 — 정규화한 본문의 sha256 앞 12자리. 출력이 비면 빈 문자열.

    [DOC] 정규화: 각 항목을 str 로 바꾸고 공백 연속을 한 칸으로 접어 앞뒤를 다듬은 뒤, 빈 항목을
       버리고 줄바꿈으로 잇는다. 남은 것이 없으면 `""` — **빈 출력은 비교하지 않는다**(지문 없음 =
       판정 안 함). 같은 글자의 출력은 언제나 같은 지문이어야 한다.
    """
    parts = [" ".join(str(t if t is not None else "").split()) for t in (texts or ())]
    parts = [p for p in parts if p]
    if not parts:
        return ""
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()[:12]


def repeated_output(prev_feedback: str, fp: str) -> bool:
    """직전 시도의 `last_feedback` 에 **같은 지문**이 실려 있는가.

    [DOC] `fp` 가 비면 False(판정 안 함). `prev_feedback` 이 `FP_PREFIX` 로 시작하고 그 뒤 12자가
       `fp` 와 같을 때만 True. 지문이 없는 옛 피드백·형식이 다른 문자열은 False — 모르는 것을
       반복으로 접지 않는다.
    """
    prev = str(prev_feedback or "")
    if not fp or not prev.startswith(FP_PREFIX):
        return False
    start = len(FP_PREFIX)
    return prev[start:start + 12] == fp and prev[start + 12:start + 13] == "]"


def tag_detail(detail: str, fp: str, limit: int = 500) -> str:
    """submit_fail detail 앞에 지문을 붙인다 — `[fp:<12hex>] ` + 요약(최대 `limit` 자).

    [DOC] 서버는 detail 의 **앞 600자**를 `last_feedback` 으로, 러너는 **뒤 2000자**를 보낸다.
       요약을 `limit`(500) 자로 잘라 둘 다에서 지문이 살아남게 한다. `fp` 가 비면 detail 을
       그대로 돌려준다(자르지도 않는다 — 종전 동작).
    """
    if not fp:
        return detail
    return f"{FP_PREFIX}{fp}] " + str(detail or "")[:limit]


def classify(issues, attempt_count: int = 1, max_attempts: int = MAX_ATTEMPTS) -> str:
    """이슈 목록 → `pass` / `revise` / `reject`. **원전 `_classify_verify_issues` 이식.**

    [중요] **기본이 `revise` 다.** 이슈가 있다고 곧바로 죽이지 않는다 — 층1 이 내는 사유는
    *"[PSEUDO] 가 남았다"* 처럼 **명시하면 고칠 수 있는** 것들이다.
    [중요] `pass` 는 이슈가 **비었을 때만**이다. 모르는 것을 통과로 접지 않는다.
    """
    if not issues:
        return PASS
    if int(attempt_count or 0) >= int(max_attempts or MAX_ATTEMPTS):
        return REJECT
    return REVISE


