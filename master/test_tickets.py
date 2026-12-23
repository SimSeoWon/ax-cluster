"""`#1376` 티켓 양식·발행 계약 — 깨진 본문은 거절하고, 끊긴 발행은 빠진 것만 만든다.

실 Redmine 을 두드리지 않는다. 실행: python3 master/test_tickets.py
"""
from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import redmine as RM        # noqa: E402
from master import ticket_block as TB   # noqa: E402
from master import tickets as TK        # noqa: E402

PASS = FAIL = 0
SHA = "a1" * 20
ITEM = TB.Item("A1", "수정", "함수", ("master/__init__.py", "b|c.py"), "def f(a: int | None)", "고친다.\n\n- 둘째 줄",
               "def f(a: int | None):\n    '''\n## 작업 항목\n```\n    '''")
CHILD = TB.Child("w1:r1:a", 1, "task/w1/base", SHA, "task/w1/r1/a", (ITEM, replace(ITEM, id="A2", code="")),
                 "이름을 바꾸지 않는다", "### 소제목도 된다")
PARENT = TB.Parent("w1", "원 요청", "AXCluster", ".57", SHA, "task/w1/base", "1. 계획",
                   (TB.Cycle(1, SHA, "빌드 | 실패\n충돌", "다시", "티켓 추가", "abcdef1"), TB.Cycle(2, SHA)))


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
    """메모리 Redmine — 본문을 CRLF 로 저장한다(실물과 같게)."""

    def __init__(self):
        self.issues: dict[int, dict] = {}
        self.created = 0
        self.find_error = self.skip = self.update = ""
        self.fail_at = 0

    def find_issues(self, text, *, project=""):
        if self.find_error:
            return {"error": self.find_error}
        return {"issues": [dict(i) for i in self.issues.values()
                           if text in i["description"] and i["project"] == project]}

    def create_issue(self, title, body, *, fixed_version="", parent_issue_id=None, project=""):
        self.created += 1
        if self.created == self.fail_at:
            return {"error": "HTTP 500"}
        iid = 100 + self.created
        self.issues[iid] = {"id": iid, "subject": title, "description": body.replace("\n", "\r\n"),
                            "parent": None if self.skip else parent_issue_id, "project": project, "closed": False}
        return {"id": iid, "skipped": [self.skip]} if self.skip else {"id": iid}

    def get_issue(self, iid):
        return dict(self.issues[iid])

    def update_issue(self, iid, *, notes=""):
        return self.update or f"레드마인 #{iid} 갱신 (notes)"


def publish(rm, ticket=CHILD, **kw):
    args = {"title": "제목", "project": "ax-cluster", "parent_id": 7, "rm": rm, "logf": lambda _: None, **kw}
    return TK.publish(ticket, **args)


def test_round_trip():
    for t in (PARENT, CHILD, replace(PARENT, cycles=()), replace(CHILD, keep="", background="")):
        body = TB.render(t)
        check("왕복", TB.parse(body) == t)
        check("CRLF 왕복", TB.parse(body.replace("\n", "\r\n")) == t)
    edited = TB.render(CHILD).replace("이름을 바꾸지 않는다", "사람이 고친 글")
    check("사람이 고친 글을 읽는다", TB.parse(edited).keep == "사람이 고친 글")
    check("티켓 아님", TB.parse("보통 본문") is None and TB.marker("") is None)
    check("인용한 표지는 표지가 아니다", TB.marker("```\n<!-- ax:ticket v=1 kind=child key=x -->\n```") is None)


def test_refusals():
    body = TB.render(CHILD)

    def swap(old, new):
        assert old in body, old
        return lambda: TB.parse(body.replace(old, new, 1))

    refused("모르는 타입", swap("| A1 | 수정", "| A1 | 이동"), "모르는 타입")
    refused("모르는 대상 종류", swap("수정 | 함수", "수정 | 파일"), "모르는 대상 종류")
    refused("겹친 번호", swap("| A2 |", "| A1 |"), "겹친다")
    refused("빈 필수 칸", swap(f"- 기준 리비전: `{SHA}`", "- 기준 리비전:"), "모르는 줄")
    refused("빠진 필수 칸", swap(f"- 기준 리비전: `{SHA}`", ""), "빈 칸이 있다: 기준 리비전")
    refused("짧은 리비전", swap(SHA, "abc1234"), "40자리")
    refused("빈 할 일", swap(f"### A2 할 일\n\n{ITEM.todo}", "### A2 할 일"), "비울 수 없다")
    refused("표에 없는 항목", swap("### A2 할 일", "### B9 할 일"), "표에 없는 항목")
    refused("빠진 구획", swap("## 지킬 것", "지킬 것"), "구획 제목")
    refused("모르는 판", swap("v=1", "v=2"), "모르는 티켓 형식")
    refused("깨진 표지", swap("kind=child", "kind=side"), "표지 형식")
    refused("표지 둘", lambda: TB.parse(body + body), "표지가 2개")
    refused("표지 뒤 글", lambda: TB.parse(body + "덧붙임"), "표지 뒤")
    refused("빠진 칸", swap("| 타입 |", "|"), "머리줄")
    refused("쓰기 — 항목 없음", lambda: TB.render(replace(CHILD, items=())), "작업 항목이 없다")
    refused("쓰기 — 구획 제목이 든 글", lambda: TB.render(replace(CHILD, keep="## 배경")), "구획 제목")
    refused("쓰기 — 되읽어 달라지는 글",
            lambda: TB.render(replace(CHILD, items=(replace(ITEM, todo="a\n### A1 선언과 최소 본문\nb"),))), "겹친다")
    refused("쓰기 — 키", lambda: TB.render(replace(CHILD, key="a b")), "키로 쓸 수 없다")
    refused("쓰기 — 사이클 건너뜀", lambda: TB.render(replace(PARENT, cycles=(TB.Cycle(2, SHA),))), "하나씩")


def test_publish_resume():
    rm = FakeRM()
    keys = ["w1:r1:a", "w1:r1:b", "w1:r1:c"]
    rm.fail_at = 2
    first = [publish(rm, replace(CHILD, key=k)) for k in keys[:2]]
    check("첫 장 생성 · 둘째 끊김", first[0]["ok"] and not first[0]["reused"] and first[1]["step"] == "생성", str(first))
    rm.issues[101]["closed"] = True
    rm.issues[101]["description"] = edited = rm.issues[101]["description"].replace("이름을 바꾸지", "사람이 고친")
    again = [publish(rm, replace(CHILD, key=k)) for k in keys]
    check("빠진 것만 만든다", [x["reused"] for x in again] == [True, False, False] and len(rm.issues) == 3, str(again))
    check("이어 쓸 때 본문 그대로", rm.issues[101]["description"] == edited)
    check("부모·하위 키는 따로 센다", publish(rm, replace(PARENT, key=keys[0]), parent_id=None)["reused"] is False)


def test_publish_stops():
    rm = FakeRM()
    for name, kw in (("프로젝트 없음", {"project": " "}), ("제목 없음", {"title": ""}), ("부모 없음", {"parent_id": None}),
                     ("부모가 번호 아님", {"ticket": PARENT, "parent_id": "7"})):
        out = publish(rm, **kw)
        check(name, out["step"] == "입력" and rm.created == 0, str(out))
    check("양식 오류", publish(rm, replace(CHILD, items=()))["step"] == "양식" and rm.created == 0)
    rm.find_error = "HTTP 500"
    out = publish(rm)
    check("조회 실패면 만들지 않는다", out["step"] == "조회" and out["why"] == "HTTP 500" and rm.created == 0, str(out))
    rm.find_error, rm.skip = "", "부모 이슈 번호가 아니다"
    out = publish(rm)
    check("부모 안 붙음", out["step"] == "부모" and out["id"] == 101, str(out))
    rm.skip = ""
    out = publish(rm)
    check("부모 없는 티켓을 다시 만들지 않는다", out["step"] == "부모" and rm.created == 1, str(out))
    rm.issues[101]["parent"] = 7
    rm.issues[555] = {**rm.issues[101], "id": 555}
    out = publish(rm)
    check("같은 키 둘", out["step"] == "중복" and out["candidates"] == [101, 555] and rm.created == 1, str(out))
    del rm.issues[555]
    rm.issues[101]["description"] = rm.issues[101]["description"].replace("v=1", "v=9")
    out = publish(rm)
    check("표지가 깨진 같은 키", out["step"] == "조회" and "#101" in out["why"] and rm.created == 1, str(out))


def test_publish_verifies():
    class Lossy(FakeRM):
        change: dict = {}

        def get_issue(self, iid):
            return {**super().get_issue(iid), **self.change}

    for name, change, step in (("부모 유실", {"parent": None}, "부모"), ("읽기 실패", {"error": "HTTP 500"}, "확인"),
                               ("본문 유실", {"description": ""}, "확인"),
                               ("본문 깨짐", {"description": TB.render(CHILD).replace("## 배경", "")}, "확인")):
        rm = Lossy()
        rm.change = change
        out = publish(rm)
        check(name, not out["ok"] and out["step"] == step and out["id"] == 101, str(out))


def test_note():
    rm, lines = FakeRM(), []
    check("노트", TK.note(5, "글", rm=rm, logf=lines.append) == {"ok": True, "why": ""} and len(lines) == 1)
    rm.update = "[주의] 실패"
    check("노트 실패", TK.note(5, "글", rm=rm, logf=lines.append) == {"ok": False, "why": "[주의] 실패"})
    check("빈 노트", TK.note(5, " ", rm=rm)["ok"] is False)


def row(iid, closed=False):
    return {"id": iid, "subject": f"s{iid}", "description": "d", "parent": {"id": 7}, "project": {"id": 3},
            "status": {"id": 4, "name": "완료", "is_closed": True} if closed else {"id": 1, "name": "신규"}}


def test_find_issues():
    calls = []

    def sender(method, url, payload=None):
        q = parse_qs(urlsplit(url).query)
        calls.append((method, q))
        return {"total_count": 3, "issues": [row(1), row(2, True)] if q["offset"] == ["0"] else [row(3)]}

    got = RM.find_issues("key=a&b", project="ax-cluster", key="k", sender=sender)
    check("쪽을 넘겨 전부", [i["id"] for i in got["issues"]] == [1, 2, 3] and len(calls) == 2, str(got))
    check("닫힘·부모", got["issues"][1]["closed"] and not got["issues"][0]["closed"] and got["issues"][0]["parent"] == 7)
    method, q = calls[0]
    check("닫힌 것 포함 · 본문 필터", method == "GET" and q["op[status_id]"] == ["*"]
          and q["v[description][]"] == ["key=a&b"] and q["project_id"] == ["ax-cluster"], str(q))
    short = RM.find_issues("x", key="k", sender=lambda *_: {"total_count": 2, "issues": []})
    check("덜 읽히면 오류", "끊겼다" in short.get("error", ""), str(short))
    check("형식 오류", "error" in RM.find_issues("x", key="k", sender=lambda *_: {}))
    check("빈 글", "error" in RM.find_issues(" ", key="k", sender=sender) and len(calls) == 2)


def main() -> int:
    for fn in (test_round_trip, test_refusals, test_publish_resume, test_publish_stops, test_publish_verifies,
               test_note, test_find_issues):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_tickets: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
