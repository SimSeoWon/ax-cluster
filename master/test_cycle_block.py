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


def test_revert():
    three = CB.Cycle(3, CB.DONE, C, A, (CB.Work(21, "task/w/r3/a"),), "하위 1개", "좋다")
    two, off = replace(TWO, state=CB.DONE, end_rev=C), CB.Cycle(4, CB.CANCELLED)
    all_ = CB.Section("b", (ONE, two, three, off))
    check("끝은 마지막 머지", CB.end_of(all_, B) == A and CB.end_of(CB.Section("b", (off,)), B) == B)
    got = CB.revert(all_, 1, "d4" * 20, "사이클 1 로 되돌렸다 — 느리다")
    check("고른 사이클 뒤만 되돌린다", [c.state for c in got.cycles] == [CB.DONE, CB.REVERTED, CB.REVERTED, CB.CANCELLED]
          and got.cycles[0] == ONE and got.cycles[2].decision.endswith("느리다") and got.cycles[2].opinion == "좋다", str(got))
    text = CB.put(CB.render(all_), got)
    check("되돌림을 적고 다시 읽는다", CB.read(text) == got and "- 되돌린 커밋: `d4d4" in text, text)
    check("끝은 되돌린 커밋", CB.end_of(got, B) == "d4" * 20)
    more = CB.add(got, state=CB.DONE, start_rev="d4" * 20, end_rev="e5" * 20, works=(CB.Work(31, "task/w/r5/a"),))
    check("다음 사이클의 머지가 새 끝", CB.end_of(more, B) == "e5" * 20 and CB.read(CB.put(text, more)) == more)
    first = CB.revert(more, 0, "f6" * 20, "처음부터")
    check("첫 사이클 전으로", CB.end_of(first, B) == "f6" * 20 and CB.read(CB.put(CB.render(more), first)) == first
          and first.cycles[1].decision == got.cycles[1].decision and CB.DONE not in {c.state for c in first.cycles})
    for name, fn, needle in (
            ("도는 중", lambda: CB.undone_by(BOTH, 1), "끝난 뒤에 되돌린다"),
            ("이미 되돌린 사이클", lambda: CB.undone_by(got, 2), "머지돼 남아 있는 사이클: 1"),
            ("취소한 사이클", lambda: CB.undone_by(all_, 4), "머지돼 남아 있는"),
            ("없는 사이클", lambda: CB.undone_by(all_, 9), "머지돼 남아 있는"),
            ("그 뒤가 없다", lambda: CB.undone_by(all_, 3), "되돌릴 것이 없다"),
            ("커밋 없는 되돌림", lambda: CB.render(replace(got, reverted="")), "함께 있어야"),
            ("되돌림 없는 커밋", lambda: CB.render(replace(all_, reverted=A)), "함께 있어야"),
            ("커밋이 그대로인 되돌림", lambda: CB.put(text, replace(got, cycles=(replace(ONE, state=CB.REVERTED),
                                                                        *got.cycles[1:]))), "지우거나 고치지"),
            ("되돌리며 결과를 고침", lambda: CB.put(CB.render(all_), replace(got, cycles=(
                ONE, replace(got.cycles[1], result="x"), *got.cycles[2:]))), "지우거나 고치지"),
            ("되돌림을 되살림", lambda: CB.put(text, replace(all_, cycles=all_.cycles)), "지우거나 고치지")):
        refused(name, fn, needle)


def test_cleaned():
    done = replace(CB.Section("b", (ONE,)), cleaned="원격 브랜치 3개를 지웠다\n남긴 커밋 1개")
    text = CB.put(CB.render(CB.Section("b", (ONE,))), done)
    check("정리한 기록 왕복", CB.read(text) == done and "- 브랜치 정리: 원격 브랜치 3개" in text, text)
    for name, fn, needle in (("다음 사이클", lambda: CB.add(done), "열 수 없다"), ("되돌리기", lambda: CB.undone_by(done, 0), "되돌릴 수 없다"),
                             ("기록 고침", lambda: CB.put(text, replace(done, cleaned="x")), "고치지 않는다")):
        refused(f"정리한 뒤 — {name}", fn, needle)


def test_pushes():
    """사이클 사이에 올린 요청자 커밋 (`#1498`)."""
    d, e, f = "d4" * 20, "e5" * 20, "f6" * 20
    one = CB.Section("b", (ONE,))
    got = CB.push(one, C, "커밋 1개 · 파일 2개\n`Content/a|b.uasset`", "에디터에서 | 봤다\n둘째 줄")
    text = CB.put(CB.render(one), got)
    check("올린 커밋 왕복", CB.read(text) == got and CB.read(text.replace("\n", "\r\n")) == got and CB.PUSH_HEAD in text, text)
    check("올린 적이 없으면 표도 없다", CB.PUSH_HEAD not in CB.render(BOTH))
    body = CB.put(TB.render(PARENT), one)
    check("티켓도 그대로 읽힌다", TB.parse(CB.put(body, got)) == PARENT)
    check("끝은 올린 커밋", CB.end_of(got, B) == C)
    twice = CB.push(got, d, "커밋 1개", "확인 안 함")
    check("여러 번 올린다", CB.end_of(twice, A) == d and CB.read(CB.put(text, twice)) == twice)
    two = CB.add(twice, state=CB.DONE, start_rev=d, end_rev=e, works=(CB.Work(31, "task/w/r2/a"),))
    check("다음 사이클의 머지가 새 끝", CB.end_of(two, A) == e and CB.read(CB.put(CB.render(twice), two)) == two)
    off = CB.push(CB.Section("b", (CB.Cycle(1, CB.CANCELLED),)), C, "커밋 1개", "봤다")
    check("모두 버린 사이클 뒤에도 올린다", CB.end_of(off, A) == C)

    back = CB.revert(two, 1, f, "사이클 1 로")
    check("사이클과 그 앞뒤로 올린 것을 함께 되돌린다", CB.end_of(back, A) == f and CB.read(CB.put(CB.render(two), back)) == back
          and [p.state for p in back.pushes] == [CB.REVERTED] * 2 and back.cycles[1].state == CB.REVERTED)
    check("올린 것만 있으면 되돌릴 사이클은 없다", CB.undone_by(got, 1) == () and CB.pushed_after(got, 1) == got.pushes)
    only = CB.revert(got, 1, f, "에셋만")
    check("올린 것만 되돌린다", CB.end_of(only, A) == f and only.cycles == got.cycles and CB.read(CB.put(text, only)) == only)
    again = CB.push(only, d, "커밋 1개", "다시 봤다")
    check("되돌린 뒤 다시 올린다", CB.end_of(again, A) == d and CB.read(CB.put(CB.render(only), again)) == again)
    late = CB.push(two, C[:-1] + "0", "커밋 1개", "봤다")
    kept = CB.revert(late, 2, f, "사이클 2 로")
    check("고른 사이클 앞에 올린 것은 남는다", [p.state for p in kept.pushes] == [CB.KEPT, CB.KEPT, CB.REVERTED]
          and CB.end_of(kept, A) == f, str(kept.pushes))

    cleaned = replace(got, cleaned="지웠다")
    for name, fn, needle in (
            ("도는 사이클", lambda: CB.push(BOTH, C, "x", "y"), "끝난 뒤에"),
            ("정리한 작업", lambda: CB.push(cleaned, d, "x", "y"), "올릴 수 없다"),
            ("짧은 커밋", lambda: CB.render(CB.push(one, "abc", "x", "y")), "40자리"),
            ("빈 말", lambda: CB.render(CB.push(one, C, "x", " ")), "사용자의 말"),
            ("같은 커밋 두 번", lambda: CB.render(CB.push(got, C, "x", "y")), "겹친다"),
            ("모르는 상태", lambda: CB.read(text.replace(f"| {CB.KEPT} |", "| 끝 |")), "모르는 상태"),
            ("올린 것을 지움", lambda: CB.put(text, one), "지우거나 고치지"),
            ("올린 것을 고침", lambda: CB.put(text, replace(got, pushes=(replace(got.pushes[0], said="x"),))), "지우거나 고치지"),
            ("앞 사이클 뒤에 끼움", lambda: CB.put(CB.render(CB.add(one, state=CB.CANCELLED)), replace(
                CB.add(one, state=CB.CANCELLED), pushes=got.pushes)), "마지막 사이클 뒤에만"),
            ("되돌린 것이 없다", lambda: CB.undone_by(only, 1), "되돌릴 것이 없다")):
        refused(f"요청자 커밋 — {name}", fn, needle)


def test_old_names():
    """옛 칸 이름으로 적힌 일감을 읽고, 다음에 쓸 때 새 이름으로 바꾼다."""
    old = CB.render(BOTH).replace("분산작업 브랜치:", "메인 작업 브랜치:").replace("| 태스크 브랜치 |", "| 작업 브랜치 |")
    check("옛 이름으로 읽는다", "작업 브랜치 |" in old and CB.read(old) == BOTH)
    new = CB.put(old, CB.revise(BOTH, state=CB.MERGE_WAIT))
    check("새 이름으로 쓴다", "메인 작업 브랜치" not in new and "| 작업 브랜치 |" not in new and new.count("| 태스크 브랜치 |") == 2, new)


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
    for fn in (test_round_trip, test_ticket_with_section, test_refusals, test_put_keeps_rest, test_add, test_revert, test_cleaned,
               test_pushes, test_old_names, test_save):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_cycle_block: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
