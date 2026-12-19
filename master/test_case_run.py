"""마감 관문 실측 케이스 실행(`#1333`) — 명령을 실제로 돌려 기대 관측과 맞아야 통과하는가.

실행: .venv/bin/python master/test_case_run.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import case_run as CR                # noqa: E402
from master import issue_infra as INF            # noqa: E402
from master import spec_block as SB              # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name} — {detail}")


def spec(done: str) -> str:
    return ("## 문제·맥락\n\n왜\n\n## 초반 분류\n\n수정\n\n## 관측 결과\n\n화면\n\n"
            f"## 범위·비범위\n\n안 함\n\n## 완료 조건\n\n{done}\n\n## 열린 결정\n\n없음")


def body(done: str) -> str:
    return SB.put("본문\n", spec(done))


# #1337 — E2E 명령은 경로 칸의 운영 경로를 부른다(여기서는 /bin/echo 를 운영 경로로 적은 시험 데이터)
OK_CASE = "- K1 [E2E] 인사 · 경로: /bin/echo · 입력: echo · 기대: hello-1333 · 명령: /bin/echo hello-1333"
BAD_CASE = "- K2 [E2E] 틀린 기대 · 경로: /bin/echo · 입력: echo · 기대: 다른글 · 명령: /bin/echo hello-1333"
RC_CASE = "- K3 [통합] 실패 종료코드 기대 · 기대: rc=3 · 명령: sh -c 'echo nope; exit 3'"


def t_matching():
    check("rc 없음 → 0 요구 · 글", CR.expect_parts("deny 문구") == (0, "deny 문구"))
    check("rc 표지 분리", CR.expect_parts("rc=2 · 거절") == (2, "거절"))
    check("글 포함 · rc0 → 통과", CR.matches("Hello", 0, "say hello world"))
    check("rc 다르면 실패", not CR.matches("hello", 1, "hello"))
    check("글 없으면 실패", not CR.matches("bye", 0, "hello"))
    check("rc 만 기대 → 글 무관", CR.matches("rc=3", 3, "anything"))


def t_from_body():
    cases, why = CR.from_body("스펙 없음")
    check("스펙 영역 없음 → 거절", not cases and "스펙 영역이 없다" in why, why)
    cases, why = CR.from_body(body("검사 통과"))
    check("[중요] 옛 완료 조건(케이스 아님) → 거절 · 다시 쓰기 안내", not cases and "spec_cases_tool" in why, why)
    cases, why = CR.from_body(body(OK_CASE))
    check("케이스 읽기", [c.id for c in cases] == ["K1"] and not why, why)


def t_run_real():
    with tempfile.TemporaryDirectory() as d:
        cases, _ = CR.from_body(body("\n".join([OK_CASE, BAD_CASE, RC_CASE])))
        res = CR.run(cases, cwd=d)
        check("[중요] 실제 셸 실행 — 맞는 기대 통과", res[0]["ok"] and res[0]["rc"] == 0, str(res[0]))
        check("[중요] 실제 셸 실행 — 틀린 기대 실패", not res[1]["ok"] and res[1]["tail"] == ["hello-1333"], str(res[1]))
        check("rc=3 기대 통과", res[2]["ok"] and res[2]["rc"] == 3, str(res[2]))
        line = CR.summary(res)
        check("요약 줄", line.startswith("실측 케이스 2/3 통과 — 실패: K2[E2E] rc=0"), line)
        only = CR.run(cases, cwd=d, levels=("통합",))
        check("수준 골라 돌리기", [r["id"] for r in only] == ["K3"])
        check("시간 초과 → 124", CR.default_runner("sleep 5", d, timeout=1)[0] == 124)


def t_gate():
    log = INF.Log("finish", 1333, tag="test")
    good = {"description": body(OK_CASE)}
    bad = {"description": body(BAD_CASE)}
    with tempfile.TemporaryDirectory() as d:
        r = INF.cases_gate(1333, getter=lambda n: good, injected=False, log=log, cwd=d)
        check("[중요] 관문 — 실제 실행 통과 → None", r is None, str(r))
        r = INF.cases_gate(1333, getter=lambda n: bad, injected=False, log=log, cwd=d)
        check("[중요] 관문 — 기대 불일치 → 거절 · 케이스 결과", r and r["step"] == "cases" and not r["ok"]
              and r["cases"][0]["id"] == "K2" and "1/1" not in r["why"], str(r)[:300])
        r = INF.cases_gate(1333, getter=lambda n: {"description": body("검사")}, injected=False, log=log, cwd=d)
        check("관문 — 옛 스펙 거절", r and "케이스" in r["why"], str(r)[:300])
        r = INF.cases_gate(1333, getter=lambda n: 1 / 0, injected=False, log=log, cwd=d)
        check("관문 — 읽기 실패 거절(fail-closed)", r and "읽지 못해" in r["why"], str(r)[:300])
        r = INF.cases_gate(1333, getter=lambda n: bad, injected=True, log=log, cwd=d)
        check("관문 — 대역 실행 · runner 없음 → 생략 로그", r is None and any("관문 생략" in x for x in log.lines))
        seen = []
        r = INF.cases_gate(1333, getter=lambda n: good, injected=True, log=log, cwd=d,
                           runner=lambda c, cwd: (seen.append((c, cwd)) or (0, "hello-1333")))
        check("관문 — 주입 runner 는 명령·cwd 를 받는다", r is None and seen == [("/bin/echo hello-1333", d)], str(seen))


def main() -> int:
    for fn in (t_matching, t_from_body, t_run_real, t_gate):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if FAIL == 0 else 'FAIL'} test_case_run: {PASS}/{total} 통과")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
