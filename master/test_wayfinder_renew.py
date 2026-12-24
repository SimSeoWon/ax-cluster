"""`#1400` 노드 갱신 검사 — 일감과 지도의 제목이 다르면 막고, 갱신하면 둘을 함께 바꾸고 완료 노드를 모두 다시 보는가.

실 Redmine 없이 `test_wayfinder` 의 메모리 대역으로 돈다.
실행: .venv/bin/python master/test_wayfinder_renew.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent)]

import test_wayfinder as T                                         # noqa: E402
from master import issue_lock as IL                                # noqa: E402
from master import plan_block as PB                                # noqa: E402
from master import map_block as MB, spec_block as SB               # noqa: E402
from master import wayfinder as WF, wayfinder_dispatch as WD       # noqa: E402
try:
    from master import wayfinder_renew as WR                       # noqa: E402
except ImportError:                                                # 고치기 전 — 갱신 기능이 없다
    WR = None

PASS = FAIL = 0
ROOT = T.ROOT
NEW = "사용자가 바꾼 새 제목"


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


class Redmine(T.FakeRedmine):
    """제목 쓰기까지 하는 대역 — 부모 클래스는 제목 인자를 흘려버린다."""

    def update_issue(self, issue_id, *, subject="", **kw):
        out = super().update_issue(issue_id, **kw)
        self.calls[-1][2]["subject"] = subject
        if subject and not str(out).startswith("[주의]"):
            self.issues[int(issue_id)]["subject"] = subject
        return out


def quiet():
    return T._quiet()[1]


def made():
    """프리필 하나와 작업 둘이 완료, 검증 노드가 Frontier 인 지도 → (대역, 이름별 번호)."""
    with patch.object(T, "FakeRedmine", Redmine):
        rm, c = T._made()
    for key in ("pre", "hud", "inv"):
        assert WF.claim(ROOT, c[key], "claude", rm=rm, logf=quiet())["ok"]
        rm.issues[c[key]]["status"] = "완료"
        assert WF.on_node_closed(c[key], rm=rm, logf=quiet())["ok"]
        block = T._map(rm)
        block.pending = []
        rm.issues[ROOT]["description"] = MB.put(rm.issues[ROOT]["description"], block)
    return rm, c


def states(rm):
    return {n.id: n.state for n in T._map(rm).nodes}


def test_title_gate():
    """재현 — 제목이 달라지면 알리고 다음 노드로 가는 길 셋을 막는다. 마감은 막지 않는다."""
    rm, c = made()
    same = WF.check(ROOT, rm=rm, logf=quiet())
    check("제목이 같으면 차이 없음", same["ok"] and same.get("title_gaps") == [], str(same))
    rm.issues[c["pre"]]["subject"] = NEW
    got = WF.check(ROOT, rm=rm, logf=quiet())
    check("대조가 제목 차이를 알린다", not got["ok"] and [g["id"] for g in got.get("title_gaps", [])] == [c["pre"]], str(got))
    before = len(rm.writes())
    out = WF.claim(ROOT, c["ver"], "claude", rm=rm, logf=quiet())
    check("선점을 막고 갱신을 안내한다", not out["ok"] and "ax-wayfinder-renew" in out.get("why", ""), str(out))
    out = WF.claim(ROOT, c["ver"], prepare_only=True, rm=rm, logf=quiet())
    check("분산 준비도 막는다", not out["ok"] and "ax-wayfinder-renew" in out.get("why", ""), str(out))
    p = WF.propose_node(ROOT, "다음 일", "프리필", "Root", rm=rm, logf=quiet())
    out = WF.register_node(ROOT, p["proposal"], user_answer="응", rm=rm, logf=quiet())
    check("등록을 막는다", not out["ok"] and "ax-wayfinder-renew" in out.get("why", ""), str(out))
    with tempfile.TemporaryDirectory() as tmp:
        out = WD.candidates(ROOT, [c["ver"]], rm=rm, lock_root=Path(tmp))
    check("분산 발주를 막는다", not out["ok"] and "ax-wayfinder-renew" in out.get("why", ""), str(out))
    check("막을 때 쓰기 0건", len(rm.writes()) == before)


def test_close_not_blocked():
    rm, c = made()
    assert WF.claim(ROOT, c["ver"], "claude", rm=rm, logf=quiet())["ok"]
    rm.issues[c["ver"]].update(subject=NEW, status="완료")
    out = WF.on_node_closed(c["ver"], rm=rm, logf=quiet())
    check("마감은 막지 않는다", out["ok"] and states(rm)[c["ver"]] == "완료", str(out))
    check("마감 응답이 갱신을 알린다", out["next"]["kind"] == "renew" and "ax-wayfinder-renew" in out["next"]["say"],
          str(out["next"]))


def propose(rm, node, **kw):
    kw.setdefault("reason", "원하던 일이 아니었다")
    return WR.propose_renew(ROOT, node, rm=rm, logf=quiet(), **kw)


def apply(rm, p, answer="응", **kw):
    return WR.apply_renew(ROOT, p["proposal"], user_answer=answer, rm=rm, logf=quiet(), **kw)


def test_renew():
    """전후 보기는 쓰기 0, 적용하면 일감과 지도가 함께 바뀌고 완료 노드가 모두 재검증이 된다."""
    rm, c = made()
    body = SB.put("옛 설명\n\n둘째 줄\n\n" + rm.issues[c["pre"]]["description"], "## 문제\n\n옛 스펙")
    body = PB.append(body, [PB.IssuePlanTask("T1", "대기", "일")])
    rm.issues[c["pre"]]["description"] = body
    tail = body[body.index("<!-- ax:node"):]
    n = len(rm.writes())
    p = propose(rm, c["pre"], title=NEW, summary="새 요약", description="새 설명")
    check("전후 보기 쓰기 0건", p["ok"] and len(rm.writes()) == n, str(p))
    pr = p["proposal"]
    check("일감과 지도의 전후를 준다", pr["issue"]["before"]["title"] == "사전조사 HUD" and pr["issue"]["after"]["title"] == NEW
          and "옛 설명" in pr["issue"]["before"]["text"] and pr["issue"]["after"]["text"] == "새 설명"
          and pr["map"]["before"]["summary"] == "HUD 기능 범위" and pr["map"]["after"] == {"title": NEW, "summary": "새 요약"},
          str(pr))
    check("재검증할 노드를 미리 준다", pr["reverify"] == sorted([c["pre"], c["hud"], c["inv"]]), str(pr))
    out = apply(rm, p, "")
    check("동의 없이는 쓰지 않는다", not out["ok"] and len(rm.writes()) == n)
    out = apply(rm, p)
    iss, node = rm.issues[c["pre"]], T._map(rm).node(c["pre"])
    check("일감과 지도의 글이 함께 바뀐다", out["ok"] and iss["subject"] == NEW and node.title == NEW and node.summary == "새 요약", str(out))
    check("본문 설명만 바뀌고 표지와 스펙과 플랜은 그대로", iss["description"] == "새 설명\n\n" + tail, iss["description"])
    check("다이어그램도 새 제목", NEW in rm.issues[ROOT]["description"].split("<pre>")[1].split("</pre>")[0]
          and "사전조사 HUD" not in rm.issues[ROOT]["description"])
    check("완료 노드가 모두 재검증", [states(rm)[c[k]] for k in ("pre", "hud", "inv")] == ["재검증"] * 3, str(states(rm)))
    check("닫힌 일감은 다시 열지 않는다", all(rm.issues[c[k]]["status"] == "완료" for k in ("pre", "hud", "inv")))
    note = T._last_note(rm)
    check("이유와 전후가 Root 에 남는다", all(x in note for x in ("원하던 일이 아니었다", "사전조사 HUD", NEW, "HUD 기능 범위",
                                                "새 요약", "옛 설명", "새 설명", "사용자 답: 응")), note)
    check("갱신 뒤 대조 통과", WF.check(ROOT, rm=rm, logf=quiet())["ok"])
    out = apply(rm, p)
    check("같은 제안을 두 번 적용하지 않는다", not out["ok"] and "바뀌었다" in out["why"], str(out))


def test_body_split():
    """본문 앞부분만 나눈다 — CRLF 와 근거 줄, 인용한 표지, 제목 줄이 있는 영역."""
    basis = MB.basis_line("리포트 1", "무엇을")
    for name, head, tail in (("근거 줄", "설명", basis + "\n\n<!-- ax:node v=1 root=1 type=작업 -->\n"),
                             ("인용한 표지", "설명 `<!-- ax:node` 글", "<!-- ax:node v=1 root=1 type=작업 -->\n"),
                             ("플랜 제목", "## 문제\n\n설명", "## 플랜\n\n<!-- ax:plan:begin v=1 -->\n"),
                             ("표지 없음", "설명", "")):
        for nl in ("\n", "\r\n"):
            body = (head + "\n\n" + tail).replace("\n", nl)
            check(f"본문 나누기 {name} {nl!r}", WR._text(body) == head
                  and WR._with_text(body, "새 글") == "새 글" + ((nl * 2 + tail.replace("\n", nl)) if tail else ""), repr(body))


def test_issue_already_changed():
    """일감을 먼저 고친 경우(#1396) — 지도만 맞춘다. 영향 판정 대기는 전부 다시 보므로 걷는다."""
    rm, c = made()
    rm.issues[c["pre"]]["subject"] = NEW
    block = T._map(rm)
    block.pending = [MB.Pending(c["hud"], f"#{c['inv']} 마감", "선행")]
    rm.issues[ROOT]["description"] = MB.put(rm.issues[ROOT]["description"], block)
    p = propose(rm, c["pre"], summary="새 요약")
    out = apply(rm, p)
    writes = [x[1] for x in rm.writes()][-1:]
    check("지도만 쓴다", out["ok"] and writes == [ROOT] and out["issue_written"] is False
          and T._map(rm).node(c["pre"]).title == NEW, str(out))
    check("영향 판정 대기를 걷고 알린다", T._map(rm).pending == [] and out["next"]["kind"] == "reverify"
          and "영향 판정 대기" in T._last_note(rm), T._last_note(rm))


def test_body_already_changed():
    rm, c = made()
    p = propose(rm, c["pre"])
    check("글이 이미 맞으면 재검증만 제안한다", p["ok"] and p["proposal"]["issue"]["before"] == p["proposal"]["issue"]["after"]
          and len(p["proposal"]["reverify"]) == 3, str(p))
    apply(rm, p)
    p = propose(rm, c["pre"])
    check("바뀌는 것도 볼 것도 없으면 거절", not p["ok"] and p["refused"], str(p))


def test_resume():
    """Root 쓰기에서 끊기면 어디까지 됐는지 알리고, 같은 제안으로 이어 한다."""
    rm, c = made()
    p = propose(rm, c["pre"], title=NEW, summary="새 요약")
    rm.fail["update_issue"] = rm.counts.get("update_issue", 0) + 2
    out = apply(rm, p)
    check("끊긴 자리를 알린다", not out["ok"] and out["step"] == "Root 본문" and out["issue_written"] and "같은 제안" in out["retry"], str(out))
    check("끊긴 동안 선점은 막힌다", not WF.claim(ROOT, c["ver"], "claude", rm=rm, logf=quiet())["ok"])
    rm.fail.clear()
    n = sum(1 for x in rm.writes() if x[1] == c["pre"])
    out = apply(rm, p)
    check("이어 하면 지도만 쓴다", out["ok"] and sum(1 for x in rm.writes() if x[1] == c["pre"]) == n
          and T._map(rm).node(c["pre"]).title == NEW, str(out))
    rm, c = made()
    p = propose(rm, c["pre"], title=NEW)
    rm.fail["update_issue"] = rm.counts.get("update_issue", 0) + 1
    out = apply(rm, p)
    check("일감 쓰기 실패면 지도는 그대로", not out["ok"] and not out["issue_written"] and states(rm)[c["pre"]] == "완료", str(out))


def test_changed_after_propose():
    rm, c = made()
    p = propose(rm, c["pre"], title=NEW)
    rm.issues[c["pre"]]["subject"] = "다른 사람이 바꾼 제목"
    n = len(rm.writes())
    out = apply(rm, p)
    check("제안 뒤 일감이 바뀌면 거절", not out["ok"] and "바뀌었다" in out["why"] and len(rm.writes()) == n, str(out))


def test_planned():
    with patch.object(T, "FakeRedmine", Redmine):
        rm = T._fresh()
        c = T._build(rm, "HUD 를 붙인다", T.SPECS)
    p = propose(rm, c["pre"], title=NEW)
    out = apply(rm, p)
    check("일감 없는 예정 노드는 지도만 바꾼다", out["ok"] and T._map(rm).node(c["pre"]).title == NEW
          and {x[1] for x in rm.writes()} == {ROOT}, str(out))
    out = propose(rm, c["pre"], description="설명")
    check("예정 노드의 본문은 거절", not out["ok"], str(out))


def test_refusals():
    rm, c = made()
    n = len(rm.writes())
    for name, kw, word in (("이유 없음", {"title": NEW, "reason": " "}, "이유"), ("표를 깨는 제목", {"title": "a|b"}, "|"),
                           ("본문에 표지", {"description": "x\n<!-- ax:node v=1 root=1 type=작업 -->"}, "표지")):
        out = propose(rm, c["pre"], **kw)
        check(f"{name} 거절", not out["ok"] and word in out["why"], str(out))
    check("없는 노드 거절", not propose(rm, 9999, title=NEW)["ok"])
    p = propose(rm, c["ver"], title=NEW)
    with tempfile.TemporaryDirectory() as tmp:
        busy = {c["ver"]: {"root_id": ROOT, "worker": "w", "state": IL.NODE_RUNNING}}
        with patch.object(WF, "_distributed_nodes", lambda *a: busy):
            a, b = propose(rm, c["ver"], title=NEW), apply(rm, p, lock_root=Path(tmp))
    check("워커가 작업 중인 노드는 거절", not a["ok"] and not b["ok"] and "분산" in a["why"] and "분산" in b["why"], f"{a} {b}")
    block = T._map(rm)
    block.halt = "골이 틀렸다"
    rm.issues[ROOT]["description"] = MB.put(rm.issues[ROOT]["description"], block)
    a, b = propose(rm, c["pre"], title=NEW), apply(rm, p)
    check("정지한 지도는 거절", not a["ok"] and not b["ok"] and "정지" in a["why"], f"{a} {b}")
    check("거절은 모두 쓰기 0건", len(rm.writes()) == n)


def test_table():
    """표 하나로 확인 — 모든 재검증 노드를 한 번에 판정한다."""
    rm, c = made()
    apply(rm, propose(rm, c["pre"], title=NEW))
    n = len(rm.writes())
    out = WR.review_table(ROOT, rm=rm, logf=quiet())
    check("행 없이 부르면 볼 노드를 준다", out["ok"] and [x["id"] for x in out["nodes"]] == sorted([c["pre"], c["hud"], c["inv"]])
          and len(rm.writes()) == n, str(out))
    row = lambda k, v="맞음", e="리포트로 확인": {"node": c[k], "verdict": v, "evidence": e}  # noqa: E731
    run = lambda rows, **kw: WR.review_table(ROOT, rows, rm=rm, logf=quiet(), **kw)       # noqa: E731
    out = run([row("pre"), row("hud")], confirm=True, user_answer="응")
    check("빠진 노드가 있으면 거절", not out["ok"] and str(c["inv"]) in out["why"], str(out))
    check("근거 없으면 거절", not run([row("pre"), row("hud", e=""), row("inv")])["ok"])
    check("모르는 판정 거절", not run([row("pre"), row("hud", "글쎄"), row("inv")])["ok"])
    check("겹친 행 거절", not run([row("pre"), row("pre"), row("hud"), row("inv")])["ok"])
    check("재검증이 아닌 노드 거절", not run([row("pre"), row("hud"), row("inv"), row("ver")])["ok"])
    rows = [row("pre"), row("hud", "틀림", "새 제목과 맞지 않는다"), row("inv")]
    check("미리보기는 쓰기 0건", run(rows)["ok"] and not run(rows, confirm=True)["ok"] and len(rm.writes()) == n)
    out = run(rows, confirm=True, user_answer="응")
    st = states(rm)
    check("맞는 노드는 한 번에 완료", out["ok"] and len(rm.writes()) == n + 1 and st[c["pre"]] == st[c["inv"]] == "완료", str(out))
    check("틀린 노드만 남고 재작업을 안내한다", st[c["hud"]] == "재검증" and out["wrong"] == [c["hud"]]
          and "wayfinder_rework_tool" in out["say"], str(out))
    check("표가 Root 에 남는다", "새 제목과 맞지 않는다" in T._last_note(rm) and "리포트로 확인" in T._last_note(rm))
    out = WF.rework(ROOT, c["hud"], "새 제목과 맞지 않는다", owner="claude", user_answer="응", rm=rm, logf=quiet())
    check("틀린 노드는 기존 재작업으로 다시 연다", out["ok"] and rm.issues[c["hud"]]["status"] == "진행", str(out))


def test_all_right_then_next():
    rm, c = made()
    apply(rm, propose(rm, c["pre"], title=NEW))
    rows = [{"node": c[k], "verdict": "맞음", "evidence": "확인"} for k in ("pre", "hud", "inv")]
    out = WR.review_table(ROOT, rows, confirm=True, user_answer="응", rm=rm, logf=quiet())
    check("모두 맞으면 다음 노드가 열린다", out["ok"] and out["next"]["kind"] == "frontier", str(out))
    check("다음 노드를 선점한다", WF.claim(ROOT, c["ver"], "claude", rm=rm, logf=quiet())["ok"])


def main() -> int:
    for name, fn in list(globals().items()):
        if not name.startswith("test_") or not callable(fn):
            continue
        try:
            fn()
        except Exception as e:                       # noqa: BLE001 — 한 검사의 예외가 나머지를 가리지 않게
            check(name, False, f"{type(e).__name__}: {e}")
    total = PASS + FAIL
    print(("OK" if not FAIL else "실패") + f" test_wayfinder_renew: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
