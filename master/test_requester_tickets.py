"""`#1459` — 요청자 기계(`.33`)의 등록 도구에서 마스터의 등록까지 이어서 본다.

도구(`client_mcp`)가 보낸 요청을 마스터의 통로(`register_route`)에 그대로 넣는다. 임시 큐와 임시 Git 원격, 메모리
Redmine 으로 돈다. 실행: .venv/bin/python master/test_requester_tickets.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "master"), str(REPO / "tests/e2e/1381"), str(REPO / "client/runtime")]

import client_mcp as C                                        # noqa: E402
import rig as RIG                                             # noqa: E402
from master import redmine, tickets                           # noqa: E402
from master import ticket_block as TB                         # noqa: E402
from master.projects import register_route                    # noqa: E402
from master.work import register as R                         # noqa: E402
from master.work import work_tickets as WT                    # noqa: E402
from test_work_tickets import Redmine, typed                  # noqa: E402

PASS = FAIL = 0
SHOPS = """workshops:
  192.168.0.33:
    driven: ssh
    role: requester
    user: user
    path: 'C:\\\\demo'
"""
ITEM_H = "class UItem : public UObject\n{\npublic:\n\tint32 Price() const;\n};\n"
ITEM_CPP = "#include \"Item.h\"\n\nint32 UItem::Price() const\n{\n\treturn 1;\n}\n"
FILES = ["Source/Item.h", "Source/Item.cpp"]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


class Requester:
    """요청자 기계의 도구. 보낸 내용은 `sent` 에 남고, 마스터의 통로가 임시 큐로 처리한다."""

    def __init__(self, rig, rm):
        self.rig, self.rm, self.sent = rig, rm, []

    def _api(self, root=None):
        def api(method, path, payload=None):
            self.sent.append((path, json.loads(json.dumps(payload))))
            return register_route._run({"project": RIG.PROJECT, **payload}, improve=path == register_route.PATH_IMPROVE)
        return api

    def call(self, tool: str, **args) -> dict:
        """사용자가 한마디 한 턴에 도구를 부른다. 도구가 보내기 전에 거절하면 그 말을 `error` 로 준다."""
        if any(s.get("items") for s in args.get("specs", ())) and "prompt_id" not in args:
            args["prompt_id"] = typed(self.rig, "이대로 하자")

        def post(url, body, *, token=None, method="POST"):
            return self.rig._call(method, url.removeprefix(R.DEFAULT_QUEUE), body or None)

        with patch.object(C, "projects_write_api", self._api), patch.object(R, "_post", post), \
                patch.object(tickets, "_port", lambda rm: self.rm), \
                patch.object(C, "_wait_command", lambda root, wid, no: (f"wait {wid} {no}", [])):
            try:
                return C.dispatch_tool(tool, args)
            except C.ClientError as e:
                return {"ok": False, "error": str(e)}


def game(tmp: Path, shops: str = SHOPS, **kw):
    """요청자가 `.33` 인 임시 C++ 프로젝트."""
    rig = RIG.Rig(tmp, requester="", **kw)
    path = tmp / RIG.PROJECT / "config.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("roots: [pkg]\n  exts: [.py]",
                                                             "roots: [Source]\n  exts: [.h, .cpp]") + shops, encoding="utf-8")
    (rig.repo / "Source").mkdir()
    (rig.repo / FILES[0]).write_text(ITEM_H, encoding="utf-8")
    (rig.repo / FILES[1]).write_text(ITEM_CPP, encoding="utf-8")
    rig.main = rig.commit("아이템")
    RIG.git(rig.repo, "push", "-q", "origin", "HEAD:refs/heads/main")
    return rig


def advance(rig, branch: str) -> str:
    """분산작업 브랜치에 빈 함수가 남은 결과를 올린다 → 그 리비전."""
    (rig.repo / FILES[0]).write_text(ITEM_H.replace("Price() const;", "Price() const;\n\tint32 Weight() const;"), encoding="utf-8")
    (rig.repo / FILES[1]).write_text(ITEM_CPP + "\nint32 UItem::Weight() const\n{\n\treturn {};\n}\n", encoding="utf-8")
    end = rig.commit("사이클 1 결과")
    rig.set_head(branch, end)
    return end


@contextmanager
def running(shops: str = SHOPS):
    rm = Redmine()
    with tempfile.TemporaryDirectory(prefix="ax-1459-") as td:
        rig = game(Path(td), shops)
        with rig.running(), patch.object(redmine, "get_issue", lambda iid, **_kw: rm.get_issue(iid)), \
                patch.object(redmine, "update_issue", lambda iid, **kw: rm.update_issue(iid, **kw)), \
                patch.object(redmine, "create_issue", side_effect=AssertionError("실제 Redmine 에 일감을 만들려 했다")):
            yield rig, rm, Requester(rig, rm)


def piece(stem: str = "Item", files=FILES, **item) -> dict:
    return {"stem": stem, "target_files": list(files), "contracts": "이름을 바꾸지 않는다",
            "items": [{"id": "A1", "type": "수정", "kind": "함수", "files": list(files), "target": "UItem::Price",
                       "todo": "2 를 돌려준다", **item}]}


def new_class(name: str) -> dict:
    files = [f"Source/{name}.h", f"Source/{name}.cpp"]
    return {**piece(name, files, type="신규", kind="클래스", target=f"class U{name}", todo=f"{name} 을 만든다"),
            "classes": [f"U{name}"]}


def nothing(rig, rm) -> bool:
    return not rig.idx.works and not rm.issues and list(rig.heads()) == ["main"]


def test_draft_then_confirm():
    with running() as (rig, rm, me):
        ask = {"title": "아이템 값", "specs": [piece()], "original_request": "아이템 값을 고쳐줘"}
        shown = me.call("register_work", **ask)
        check("① 초안이 먼저 나온다", shown.get("registered") is False and "UItem::Price" in shown["tickets"][0]["body"],
              str(shown))
        check("① 초안만으로는 아무것도 생기지 않는다", nothing(rig, rm) and "wait" not in shown, str(rm.issues))
        off = me.call("register_work", **{**ask, "specs": [piece(todo="3 을 돌려준다")], "draft": shown["draft"]})
        check("④ 확정한 초안과 다르면 멈춘다", off.get("ok") is False and "확정한 초안과 내용이 다르다" in off["error"] and nothing(rig, rm), str(off))
        got = me.call("register_work", **ask, draft=shown["draft"])
        check("① 확정하면 일감과 브랜치가 생긴다", got.get("ok") is True and list(rm.issues) == [101]
              and rig.heads() == {"main": rig.main, f"task/{got['work_id']}/base": rig.main}, str(got))
        check("① 확정한 응답에는 기다리는 명령이 있다", got.get("wait") == f"wait {got['work_id']} 1", str(got))
        check("① 확정한 말이 Root 티켓에 남는다", any(i == 101 and "이대로 하자" in n for i, n in rm.said), str(rm.said))
        parent = TB.parse(rm.issues[101]["description"])
        check("⑤ 요청한 곳", parent.requester == ".33", str(parent))
        check("⑤ 원문이 티켓에 남는다", parent.request == ask["original_request"], str(parent))


def test_prefill():
    with running() as (rig, rm, me):
        ask = {"title": "상점", "specs": [new_class("Shop"), {**new_class("Bag"), "separate": ["Shop"]}]}
        said = me.call("register_work", **ask)
        check("② 클래스가 둘이면 0단계를 묻게 멈춘다", said.get("ok") is False and "0단계를 쓸지" in said["error"], str(said))
        no = me.call("register_work", **ask, prefill=False)
        check("② 안 쓴다는 답도 전해진다", no.get("registered") is False and me.sent[-1][1]["prefill"] is False, str(no))
        root = rm.root("상점을 만들기로 한 인터뷰")
        yes = me.call("register_work", **ask, prefill=True, parent_issue=root)
        check("② 0단계 초안", yes.get("parent_issue") == root and "return {};" in str(yes["tickets"]), str(yes))
        got = me.call("register_work", **ask, prefill=True, parent_issue=root, draft=yes["draft"])
        check("② 0단계 등록은 그 일감을 부모로 쓴다", got.get("ok") is True and list(rm.issues) == [root]
              and TB.parse(rm.issues[root]["description"]).requester == ".33", str(got))


def test_next_cycle():
    with running() as (rig, rm, me):
        ask = {"title": "아이템 값", "specs": [piece()]}
        wid = me.call("register_work", **ask, draft=me.call("register_work", **ask)["draft"])["work_id"]
        rig.idx.works[wid]["merge_status"] = "ready_for_review"
        more = {"work_id": wid, "round": 2, "specs": [{**piece(todo="3 을 돌려준다"), "opinion": "값이 너무 싸다"}]}
        early = me.call("improve_work", **more)
        check("③ 앞 사이클을 끝내기 전에는 열지 않는다", early.get("ok") is False and "끝난 뒤에" in early["error"], str(early))
        close_cycle(rig, rm, wid, advance(rig, f"task/{wid}/base"))
        shown = me.call("improve_work", **more)
        check("③ 다음 사이클도 초안이 먼저다", shown.get("registered") is False and shown.get("cycle") == 2
              and rig.work(wid)["round"] == 1, str(shown))
        check("③ 남은 빈 함수를 알린다", "Weight" in str(shown.get("not_assigned")), str(shown))
        check("③ 사용자 의견이 티켓에 실린다", "값이 너무 싸다" in str(shown.get("tickets")), str(shown))
        got = me.call("improve_work", **more, draft=shown["draft"])
        check("③ 확정하면 사이클이 열린다", got.get("ok") is True and rig.work(wid)["round"] == 2
              and got.get("wait") == f"wait {wid} 2", str(got))
        signals = [f.name for f in (rig.tmp / "dispatch").glob("*.json")]
        check("#1524 파견 신호는 틀의 임시 폴더에 생긴다", signals == [f"{wid}.json"], str(signals))


def close_cycle(rig, rm, wid: str, end: str, root: int = 101) -> None:
    """머지를 끝낸 것으로 적는다 — 머지는 이 검사가 보는 일이 아니다."""
    from dataclasses import replace
    from master import cycle_block as CB
    done = CB.save(root, lambda old: replace(old, cycles=(replace(
        old.cycles[0], state="완료", start_rev=rig.main, end_rev=end, works=(CB.Work(102, f"task/{wid}/r1/x"),)),)), rm=rm)
    assert done["ok"], done


def test_refusals():
    with running() as (rig, rm, me):
        def say(name, needle, tool="register_work", **args):
            got = me.call(tool, **{"title": "t", "specs": [piece()], **args})
            check(name, got.get("ok") is False and needle in got.get("error", "") and nothing(rig, rm), str(got))
        say("④ 없는 함수", "수정할 UItem::Nope 이 시작 지점의", specs=[piece(target="UItem::Nope")])
        say("④ 티켓과 골조를 섞음", "항목이 없는 조각: Old", specs=[piece(), {"stem": "Old", "target_files": ["Source/Old.cpp"]}])
        say("④ 0단계인데 Root 가 없음", "parent_issue", specs=[new_class("Shop")], prefill=True)
        sent = len(me.sent)
        say("④ prefill 의 형", "true 나 false", prefill="true")
        say("④ parent_issue 의 형", "일감 번호", parent_issue="12")
        say("④ draft 의 형", "문자열", draft=7)
        check("④ 형이 틀리면 보내지 않는다", len(me.sent) == sent, str(me.sent[sent:]))
    with running(shops="") as (rig, rm, me):
        got = me.call("register_work", title="t", specs=[piece()])
        check("④ 요청자가 없는 프로젝트", "요청자가 정해지지 않았다" in got.get("error", "") and nothing(rig, rm), str(got))


def test_without_items():
    with running() as (rig, rm, me):
        old = {"stem": "Item", "target_files": list(FILES), "contracts": "고정"}
        got = me.call("register_work", title="골조", specs=[old], original_request="골조로 해줘")
        check("⑥ 작업 항목 없는 등록은 거절하고 아무것도 쓰지 않는다", "작업 항목(items)을 적어" in got.get("error", "")
              and nothing(rig, rm), str(got))
        got = me.call("improve_work", work_id="W", round=2, specs=[old])
        check("⑥ 다음 사이클도 같다", "작업 항목(items)을 적어" in got.get("error", "") and nothing(rig, rm), str(got))


def test_schema():
    tools = {t["name"]: t["inputSchema"]["properties"] for t in C.TOOLS}
    new, more = tools["register_work"], tools["improve_work"]
    item = new["specs"]["items"]["properties"]["items"]["items"]
    check("칸 이름이 마스터와 같다", set(item["properties"]) == set(WT.ITEM_FIELDS), str(sorted(item["properties"])))
    check("고를 값이 마스터와 같다", set(item["properties"]["type"]["enum"]) == set(TB.TYPES)
          and set(item["properties"]["kind"]["enum"]) == set(TB.KINDS), str(item))
    check("등록 도구의 칸", {"prefill", "parent_issue", "draft"} <= set(new))
    check("다음 사이클 도구의 칸", "draft" in more and more["specs"] is new["specs"])


def main() -> int:
    for fn in (test_draft_then_confirm, test_prefill, test_next_cycle, test_refusals, test_without_items, test_schema):
        try:
            fn()
        except Exception as e:                                # noqa: BLE001
            import traceback
            traceback.print_exc()
            check(fn.__name__, False, f"{type(e).__name__}: {e}")
    print(f"{'OK' if not FAIL else 'FAIL'} test_requester_tickets: {PASS}/{PASS + FAIL} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
