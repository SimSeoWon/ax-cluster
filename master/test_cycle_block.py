"""`#1381` 분산 작업 전용 섹션 계약 — 사이클이 쌓이고, 지난 사이클과 섹션 밖의 글은 그대로다.

실 Redmine 을 두드리지 않는다. 실행: python3 master/test_cycle_block.py
"""
from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import cycle_block as CB    # noqa: E402
from master import ticket_block as TB   # noqa: E402

PASS = FAIL = 0
A, B, C = "a1" * 20, "b2" * 20, "c3" * 20
ONE = CB.Cycle(1, CB.DONE, A, B, (CB.Work(11, "task/w/r1/a", "머지됨"), CB.Work(12, "task/w/r1/b|c", "실패\n충돌")),
               "빌드 | 통과\n둘째 줄", "로그: 부족하다", "고친 뒤 다음 사이클")
TWO = CB.Cycle(2, CB.RUNNING, B, "", (CB.Work(15, "task/w/r2/a"),))
BOTH = CB.Section("task/w/base", (ONE, TWO))
FIRST = CB.Section("task/w/base", (CB.Cycle(1),))
PARENT = TB.Parent("w1", "원 요청", "AXCluster", ".57", A, "1. 계획\n\n```\n<!-- ax:cycles:begin v=1 -->\n```")


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def refused(name: str, fn, needle: str) -> None:
    try:
        got = fn()
    except TB.TicketError as e:
        check(name, needle in str(e), str(e))
    else:
        check(name, False, f"거절하지 않았다: {got!r}"[:200])


class FakeRM:
    """메모리 Redmine 한 건 — 본문을 CRLF 로 저장한다(실물과 같게)."""

    def __init__(self, body: str):
        self.body, self.writes = body.replace("\n", "\r\n"), 0
        self.read_error = self.write_error = ""
        self.lossy = False

    def get_issue(self, iid):
        return {"error": self.read_error} if self.read_error else {"id": iid, "description": self.body}

    def update_issue(self, iid, *, description=""):
        if self.write_error:
            return self.write_error
        self.writes += 1
        if not self.lossy:
            self.body = description.replace("\r\n", "\n").replace("\n", "\r\n")
        return f"레드마인 #{iid} 갱신 (description)"


def test_round_trip():
    for name, s in (("첫 사이클", FIRST), ("둘", BOTH), ("시작 전 취소", CB.Section("b", (CB.Cycle(1, CB.CANCELLED),)))):
        text = CB.render(s)
        check(f"왕복 — {name}", CB.read(text) == s)
        check(f"CRLF 왕복 — {name}", CB.read(text.replace("\n", "\r\n")) == s)
    zero = CB.Section("b", (replace(ONE, phase=TB.PREFILL), TWO))
    text = CB.render(zero)
    check("0단계 왕복", CB.read(text) == zero and text.count("- 종류: 0단계\n- 상태: 완료") == 1, text)
    check("보통 사이클에는 그 줄이 없다", "종류:" not in CB.render(BOTH))
    refused("모르는 종류", lambda: CB.read(text.replace("종류: 0단계", "종류: x")), "모르는 종류")
    check("섹션 없음", CB.read("보통 본문") is None and CB.read("") is None)
    check("사람이 고친 글을 읽는다",
          CB.read(CB.render(BOTH).replace("로그: 부족하다", "사람이 고침")).cycles[0].opinion == "사람이 고침")


def test_ticket_with_section():
    body = CB.put(TB.render(PARENT), BOTH)
    check("섹션이 붙어도 티켓이 읽힌다", TB.parse(body) == PARENT and CB.read(body) == BOTH)
    check("CRLF 도 같다", TB.parse(body.replace("\n", "\r\n")) == PARENT)
    refused("티켓 표지 뒤의 다른 글은 여전히 거절", lambda: TB.parse(body + "덧붙임"), "표지 뒤")


def test_refusals():
    text = CB.render(BOTH)

    def swap(old, new):
        assert old in text, old
        return lambda: CB.read(text.replace(old, new, 1))

    refused("모르는 상태", swap("상태: 진행 중", "상태: 대기"), "모르는 상태")
    refused("빠진 줄", swap("- 결정: —\n", ""), "줄이 다르다")
    refused("모르는 글", swap("### 사이클 2", "메모\n\n### 사이클 2"), "표 줄이 아니다")
    refused("짧은 리비전", swap(A, "abc1234"), "40자리")
    refused("번호 건너뜀", swap("### 사이클 2", "### 사이클 3"), "하나씩")
    refused("번호가 아닌 일감", swap("| #15 |", "| 15 |"), "번호가 아니다")
    refused("빠진 끝 표지", swap(TB.CYCLES_END, ""), "한 쌍")
    refused("섹션 둘", lambda: CB.read(text + "\n" + text), "한 쌍")
    refused("머리 제목 없음", swap(CB.HEAD, "## 다른 제목"), "로 시작한다")
    for name, cycles, needle in (
            ("사이클 없음", (), "하나는"), ("하위 없는 진행 중", (CB.Cycle(1, CB.RUNNING, A),), "하위 일감"),
            ("리비전 없는 진행 중", (CB.Cycle(1, CB.RUNNING, works=TWO.works),), "시작 리비전"),
            ("끝 리비전 없는 완료", (replace(ONE, end_rev=""),), "끝 리비전"),
            ("안 끝난 사이클 뒤", (replace(TWO, no=1), TWO), "끝나지 않은"),
            ("겹친 하위", (replace(TWO, no=1, works=TWO.works * 2),), "겹친다"),
            ("되읽어 달라지는 글", (replace(ONE, opinion="a<br>b"),), "달라진다")):
        refused(f"쓰기 — {name}", lambda c=cycles: CB.render(CB.Section("b", c)), needle)


def test_put_keeps_rest():
    head, tail = "앞 글 `코드`  \n\n", "\n\n뒤 글\n끝줄 없음"
    for nl in ("\n", "\r\n"):
        body = (head + CB.render(BOTH) + tail).replace("\n", nl)
        new = CB.put(body, CB.revise(BOTH, state=CB.MERGE_WAIT))
        check(f"앞뒤 글 그대로 {nl!r}", new.startswith(head.replace("\n", nl)) and new.endswith(tail.replace("\n", nl)))
        cut = "### 사이클 2"
        check(f"지난 블록 그대로 {nl!r}", new.split(cut)[0] == body.split(cut)[0] and new != body)
        check(f"같은 값이면 글자까지 같다 {nl!r}", CB.put(body, BOTH) == body)
    refused("지난 사이클 고침", lambda: CB.put(CB.render(BOTH), replace(BOTH, cycles=(replace(ONE, result="x"), TWO))),
            "지우거나 고치지")
    refused("사이클 지움", lambda: CB.put(CB.render(BOTH), replace(BOTH, cycles=(ONE,))), "지우거나 고치지")
    refused("끝난 마지막 사이클 고침", lambda: CB.put(CB.render(CB.Section("b", (ONE,))),
                                              CB.Section("b", (replace(ONE, decision="x"),))), "지우거나 고치지")
    refused("메인 브랜치 바꿈", lambda: CB.put(CB.render(BOTH), replace(BOTH, main_branch="x")), "바꾸지 않는다")
    refused("깨진 섹션에 쓰기", lambda: CB.put(CB.render(BOTH).replace("상태: 완료", "상태: 끝"), BOTH), "모르는 상태")


def test_add():
    s = CB.add(CB.Section("b", (ONE,)), state=CB.READY)
    check("다음 사이클", s.cycles == (ONE, CB.Cycle(2)))
    refused("안 끝났는데 다음", lambda: CB.add(BOTH), "끝난 뒤에")


def test_save():
    logs: list[str] = []
    rm = FakeRM(TB.render(PARENT))

    def save(change):
        return CB.save(7, change, rm=rm, logf=logs.append)

    check("처음 만든다", save(lambda old: old or FIRST)["changed"] and rm.writes == 1)
    out = save(lambda old: old or FIRST)
    check("같으면 쓰지 않는다", out["ok"] and not out["changed"] and rm.writes == 1)
    out = save(lambda old: CB.revise(old, state=CB.RUNNING, start_rev=A, works=ONE.works))
    check("상태를 바꾼다", out["ok"] and CB.read(rm.body).cycles[0].state == CB.RUNNING and TB.parse(rm.body) == PARENT)
    check("바꿀 때마다 로그 한 줄", len(logs) == 2 and "진행 중" in logs[-1], str(logs))
    before, writes = rm.body, rm.writes
    check("규칙 위반은 쓰지 않는다", not save(lambda old: CB.add(old))["ok"] and rm.writes == writes)
    rm.write_error = "[주의] 실패"
    out = save(lambda old: CB.revise(old, state=CB.MERGE_WAIT))
    check("쓰기 실패", not out["ok"] and "[주의] 실패" in out["why"] and rm.body == before)
    rm.write_error, rm.lossy = "", True
    check("쓴 것이 안 남으면 실패", "다르다" in save(lambda old: CB.revise(old, state=CB.MERGE_WAIT))["why"])
    rm.read_error = "HTTP 500"
    check("읽기 실패", "HTTP 500" in save(lambda old: old)["why"])


def main() -> int:
    for fn in (test_round_trip, test_ticket_with_section, test_refusals, test_put_keeps_rest, test_add, test_save):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_cycle_block: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
