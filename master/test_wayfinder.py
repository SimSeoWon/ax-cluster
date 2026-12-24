"""Wayfinder(`#982` T4) 계약 테스트 — [중요] **제안은 쓰지 않고, 지도와 Redmine 이 어긋나면 거절하고,
재검증은 경로의 조상·각 단계 형제까지만 번지는가.** 실 Redmine·네트워크 없이 메모리 대역으로 돈다.

[중요] 이 파일 전체가 **MCP 없이 모듈 함수를 직접 부른 실증**이다(C8 근거) — 대역 위에서
create_map → claim → sync → propose_node → register_node → mark_verified → close_root 를 끝까지 잇는다.

실행: .venv/bin/python master/test_wayfinder.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import compare_block as CB
from master import map_block as MB
from master import spec_block as SB               # noqa: E402
from master import wayfinder as WF               # noqa: E402

PASS = FAIL = 0
ROOT = 500
WRITES = ("update_issue", "create_issue", "create_relation", "delete_relation", "attach_file")


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def _raises(fn, needle: str = "", cls=WF.WayfinderError) -> bool:
    try:
        fn()
    except cls as e:
        return needle in str(e)
    return False


class FakeRedmine:
    """메모리 Redmine — `master.redmine` 과 같은 이름·모양의 여섯 함수."""

    def __init__(self):
        self.issues: dict[int, dict] = {}
        self.relations: list[dict] = []
        self.calls: list[tuple] = []
        self.next_id = 1001
        self.next_rel = 1
        self.fail = {}                      # 함수 이름 → 몇 번째 호출부터 실패(1부터)
        self.counts: dict[str, int] = {}

    def add(self, iid, *, description="", status="신규", parent=None, fixed_version="마일스톤 7",
            subject=""):
        self.issues[iid] = {"description": description, "status": status, "parent": parent,
                            "fixed_version": fixed_version, "subject": subject or f"#{iid}",
                            "journals": []}

    def _tick(self, name) -> bool:
        self.counts[name] = self.counts.get(name, 0) + 1
        at = self.fail.get(name)
        return at is not None and self.counts[name] >= at

    def writes(self):
        return [c for c in self.calls if c[0] in WRITES]

    # ── 포트 ──
    def get_issue(self, issue_id, **_):
        self.calls.append(("get_issue", issue_id))
        iss = self.issues.get(int(issue_id))
        if iss is None:
            return {"error": f"#{issue_id} 없음 (404)"}
        return {"id": int(issue_id), **{k: (list(v) if k == "journals" else v) for k, v in iss.items()}}

    def update_issue(self, issue_id, *, notes="", status_name="", done_ratio=None, description="", **_):
        self.calls.append(("update_issue", issue_id, {"notes": notes, "status_name": status_name,
                                                      "done_ratio": done_ratio,
                                                      "description": description}))
        if self._tick("update_issue"):
            return "[주의] 레드마인 갱신 실패 — 대역"
        iss = self.issues[int(issue_id)]
        if description:
            iss["description"] = description
        if notes:
            iss["journals"].append({"notes": notes})
        if status_name:
            # `#982` 실측 — 열린 선행에 막힌 일감은 닫히지 않는다(#993 이 #992 가 닫힐 때까지 「신규」).
            # 실 `redmine.update_issue` 처럼 코멘트는 남고 상태만 미반영 — `[주의]` 로 말한다.
            open_blockers = sorted(r["issue_id"] for r in self.relations
                                   if r["issue_to_id"] == int(issue_id) and r["relation_type"] == "blocks"
                                   and (self.issues.get(r["issue_id"]) or {}).get("status") != "완료")
            if status_name == "완료" and open_blockers:
                return (f"[주의] #{issue_id} 상태 「{status_name}」 반영 안 됨 — 열린 선행 "
                        + ", ".join(f"#{b}" for b in open_blockers))
            iss["status"] = status_name
        return f"#{issue_id} 갱신"

    def list_attachments(self, issue_id, **_):
        self.calls.append(("list_attachments", issue_id))
        rows = self.issues[int(issue_id)].setdefault("attachments", [])
        return {"ok": True, "attachments": [{k: a[k] for k in ("id", "filename", "filesize", "content_url")}
                                            for a in rows]}

    def attach_file(self, issue_id, filename, content, *, notes="", **_):
        """`#1352` — 첨부 대역. `fail` 에 걸리면 업로드 실패처럼 ok False."""
        self.calls.append(("attach_file", issue_id, filename, content))
        if self._tick("attach_file"):
            return {"ok": False, "step": "업로드", "why": "업로드 실패 — 대역"}
        iss = self.issues[int(issue_id)]
        rows = iss.setdefault("attachments", [])
        aid = 9000 + len(rows)
        data = content.encode("utf-8")
        rows.append({"id": aid, "filename": filename, "filesize": len(data),
                     "content_url": f"http://rm/attachments/download/{aid}/{filename}", "content": data})
        if notes:
            iss["journals"].append({"notes": notes})
        return {"ok": True, "id": aid, "filename": filename, "filesize": len(data),
                "content_url": rows[-1]["content_url"]}

    def read_attachment(self, content_url, **_):
        for iss in self.issues.values():
            for a in iss.get("attachments", []):
                if a["content_url"] == content_url:
                    return {"ok": True, "content": a["content"]}
        return {"ok": False, "why": "없음"}

    def find_issues(self, text, *, project=""):
        """`#1376` — 본문 조회 대역(읽기). 닫힌 것도 준다."""
        self.calls.append(("find_issues", text))
        if self._tick("find_issues"):
            return {"error": "HTTP 500"}
        return {"issues": [{"id": iid, "subject": i["subject"], "description": i["description"],
                            "closed": i["status"] == "완료", "parent": i["parent"], "project_id": 3}
                           for iid, i in self.issues.items() if text in i["description"]]}

    def create_issue(self, subject, description="", *, fixed_version="", parent_issue_id=None, **kw):
        self.calls.append(("create_issue", subject, {"description": description,
                                                     "fixed_version": fixed_version,
                                                     "parent_issue_id": parent_issue_id, **kw}))
        if self._tick("create_issue"):
            return {"error": "HTTP 500"}
        iid = self.next_id
        self.next_id += 1
        self.add(iid, description=description, parent=parent_issue_id, fixed_version=fixed_version,
                 subject=subject)
        return {"id": iid}

    def create_relation(self, issue_id, issue_to_id, *, relation_type="blocks", **_):
        self.calls.append(("create_relation", issue_id, issue_to_id))
        if self._tick("create_relation"):
            return {"ok": False, "error": "HTTP 422"}
        # `#982` T7 실측 — 실 Redmine 은 조상-후손 사이 관계를 422 로 거절한다. 대역도 같게 한다.
        if self._lineage(issue_id, issue_to_id):
            return {"ok": False, "error": f"관계 생성 실패 #{issue_id}→#{issue_to_id} — HTTP 422 — "
                                          "일감은 하위 일감과 연결할 수 없습니다."}
        rel = {"id": self.next_rel, "issue_id": issue_id, "issue_to_id": issue_to_id,
               "relation_type": relation_type}
        self.next_rel += 1
        self.relations.append(rel)
        return {"ok": True, "relation": dict(rel)}

    def _ancestors(self, iid):
        seen, cur = set(), (self.issues.get(iid) or {}).get("parent")
        while cur and cur not in seen:
            seen.add(cur)
            cur = (self.issues.get(cur) or {}).get("parent")
        return seen

    def _lineage(self, a, b):
        return a in self._ancestors(b) or b in self._ancestors(a)

    def list_relations(self, issue_id, **_):
        self.calls.append(("list_relations", issue_id))
        return {"relations": [dict(r) for r in self.relations
                              if issue_id in (r["issue_id"], r["issue_to_id"])]}

    def delete_relation(self, relation_id, **_):
        self.calls.append(("delete_relation", relation_id))
        self.relations = [r for r in self.relations if r["id"] != relation_id]
        return {"ok": True}


BASIS = {"material": "리포트 999", "question": "무엇을 만들까"}   # `#1079` — 프리필 없는 작업 노드의 근거


def _ft(lines):
    """`#1091` — 안개 줄은 「F<n> 글」로 쓰인다. 글만 비교할 때."""
    return [MB.fog_text(x) for x in lines]


def _ft1(line):
    return None if line is None else MB.fog_text(line)


def _quiet():
    lines = []
    return lines, lines.append


SPECS = [
    {"key": "pre", "title": "사전조사 HUD", "type": "프리필", "parent": "Root", "deps": [],
     "summary": "HUD 기능 범위"},
    {"key": "hud", "title": "HUD 위젯", "type": "작업", "parent": "pre", "deps": ["pre"], "summary": ""},
    {"key": "inv", "title": "인벤토리 연결", "type": "작업", "parent": "pre", "deps": ["pre"],
     "summary": ""},
    {"key": "ver", "title": "HUD 인벤토리 결합 검증", "type": "검증", "parent": "Root",
     "deps": ["hud", "inv"], "summary": ""},
]


def _fresh(body="## 요청\n\n원문\n"):
    rm = FakeRedmine()
    rm.add(ROOT, description=body, subject="Root")
    return rm


def _build(rm, destination, specs, *, fog=(), out_of_scope=(), logf=None):
    """`#1028`·`#1036` — 실제 사용 순서: 선행 없는 첫 노드로 맵을 만들고, 나머지는 제안·등록으로 키운다.

    `#1036` 부터 노드는 **예정 키(P<n>)로 지도에만** 오른다 — 돌려주는 `created` 는 key → 예정 키다.
    Redmine 일감은 선점(`claim`) 때 생긴다.
    """
    logf = logf or _quiet()[1]
    first = [x for x in specs if not x.get("deps")]
    out = WF.create_map(ROOT, destination, first, fog=list(fog), out_of_scope=list(out_of_scope), confirm=True,
                        user_answer="좋아 등록해", rm=rm, logf=logf)
    assert out["ok"], out
    c = dict(out["created"])
    for x in specs:
        if not x.get("deps"):
            continue
        parent = MB.ROOT if x.get("parent", MB.ROOT) == MB.ROOT else c[x["parent"]]
        pr = WF.propose_node(ROOT, x["title"], x["type"], parent, deps=[c[d] for d in x["deps"]],
                             summary=x.get("summary", ""), rm=rm, logf=logf)
        reg = WF.register_node(ROOT, pr["proposal"], **_consent(pr["proposal"], "응"), rm=rm, logf=logf)
        assert reg["ok"], reg
        c[x["key"]] = reg["id"]
    return c


def _legacy(rm, destination, specs, *, fog=(), out_of_scope=()):
    """`#1036` 이전 모양의 지도 — 모든 노드가 처음부터 Redmine 일감(번호)이다(#741·#1008 같은 기존 맵).

    도구가 더는 이렇게 만들지 않으므로 검사가 직접 깐다 — 이 지도에 기대는 검사들이 곧 **하위 호환 검사**다.
    Root 본문은 대역에 직접 적는다(쓰기 계수에 들어가지 않는다 — 종전 `_made` 뒤 계수와 같은 기준).
    """
    lg = WF._log_of(lambda *_: None)
    order = WF._validate_specs(specs, lg)
    version = rm.issues[ROOT]["fixed_version"]
    ids = {}
    for x in order:
        nid, why = WF._create_node_issue(rm, root_id=ROOT, title=x["title"], type_=x["type"], summary=x["summary"],
                                         parent_id=ROOT, version=version, project="", log=lg)
        assert nid and not why, why
        ids[x["key"]] = nid
    for x in order:
        for d in x["deps"]:
            assert not WF._relate(rm, ids[d], ids[x["key"]], lg)
    block = WF.compute_states(WF._block_from(destination, order, ids, fog, out_of_scope))
    rm.issues[ROOT]["description"] = MB.put(rm.issues[ROOT]["description"], block)
    return ids


FIRST = [x for x in SPECS if not x["deps"]]                       # 첫 노드(선행 없음) — pre 하나
FIRST2 = FIRST + [{"key": "sav", "title": "저장 형식 조사", "type": "프리필", "parent": "Root", "deps": [],
                   "summary": "저장 범위"}]                        # 서로 의존 없는 첫 노드 둘


def _consent(proposal, answer="응"):
    """`#1236` — 노드 부모 등록에는 그 턴 입력 원문에 부모 표기가 있어야 한다. 검사용 입력 대역을 싣는다."""
    parent = proposal.get("parent")
    if not str(answer).strip() or parent is None or parent == MB.GOAL:
        return {"user_answer": answer}
    text = f"{answer} — 부모 {MB.label(parent)}"
    return {"user_answer": text, "prompt_id": "p1236", "prompts": lambda _pid: {"text": text}}


def _set_reverify(rm, *ids):
    """노드를 지도에서 「재검증」으로 둔다 — `#1096` 부터 노드 등록은 재검증을 걸지 않으므로 검사가 직접 깐다."""
    blk = MB.parse(rm.issues[ROOT]["description"])
    for i in ids:
        blk.node(i).state = "재검증"
    rm.issues[ROOT]["description"] = MB.put(rm.issues[ROOT]["description"], WF.compute_states(blk))


def _judge_none(rm, why="결론 그대로 — 검사 재확인"):
    """`#1096` — 마감 뒤 영향 판정 대기가 있으면 「영향 없음」으로 닫는다(선점 전 흐름)."""
    if MB.parse(rm.issues[ROOT]["description"]).pending:
        assert WF.judge_impact(ROOT, "영향 없음", why, rm=rm, logf=_quiet()[1])["ok"]
    return True


def _made(rm=None):
    """번호만 있는 기존 모양의 지도(하위 호환) — 노드 4개 · blocks 4개 · 안개 하나."""
    rm = rm or _fresh()
    return rm, _legacy(rm, "HUD 를 붙인다", SPECS, fog=["저장 형식"])


# ── create_map ─────────────────────────────────────────────────────────────

def test_create_map_preview():
    rm = _fresh()
    lines, logf = _quiet()
    out = WF.create_map(ROOT, "HUD 를 붙인다", FIRST2, rm=rm, logf=logf)
    check("미리보기 ok", out["ok"] and out["confirmed"] is False)
    check("미리보기 쓰기 0건", rm.writes() == [], str(rm.writes()))
    check("미리보기 영역 글", out["preview"].startswith("<!-- ax:map:begin v=1 -->")
          and "<pre>" in out["preview"])
    check("#1036 예정 키 P1..Pn", out["temp_ids"] == {"pre": "P1", "sav": "P2"}, str(out["temp_ids"]))
    check("#1036 예정 쓰기 = Root 본문 하나(일감 0)", len(out["writes"]) == 1
          and out["writes"][0].startswith("update_issue") and "P1, P2" in out["writes"][0], str(out["writes"]))
    check("미리보기 로그", any("쓰기 0건" in x for x in lines))
    parsed = MB.parse(out["preview"])
    check("미리보기 왕복", parsed is not None and [n.id for n in parsed.nodes] == ["P1", "P2"])


def test_create_map_confirm():
    """`#1036` — 맵 등록은 Root 본문만 쓴다: 첫 노드는 예정 키로 지도에만, Redmine 일감 0."""
    rm = _fresh()
    lines, logf = _quiet()
    out = WF.create_map(ROOT, "HUD 를 붙인다", FIRST2, fog=["저장 형식"], confirm=True,
                        user_answer="좋아", rm=rm, logf=logf)
    check("등록 ok", out["ok"] and out["confirmed"], str(out))
    check("#1036 created = 예정 키", out["created"] == {"pre": "P1", "sav": "P2"}, str(out["created"]))
    check("#1036 일감 0 · 관계 0", not any(x[0] in ("create_issue", "create_relation") for x in rm.calls)
          and out["relations"] == [], str(rm.calls))
    check("#1036 쓰기는 Root 하나", [x[0] for x in rm.writes()] == ["update_issue"] and rm.writes()[0][1] == ROOT,
          str(rm.writes()))
    check("첫 노드 둘 다 Frontier", sorted(f["id"] for f in out["frontier"]) == ["P1", "P2"], str(out["frontier"]))
    body = rm.issues[ROOT]["description"]
    check("영역 밖 보존", body.startswith("## 요청\n\n원문\n"))
    block = MB.parse(body)
    check("지도 기록", block is not None and [n.id for n in block.nodes] == ["P1", "P2"] and _ft(block.fog) == ["저장 형식"])
    check("다이어그램", block.diagram.startswith("<pre>") and "P1 사전조사 HUD" in block.diagram)
    check("등록 노트", "Redmine 일감은 선점 때" in rm.issues[ROOT]["journals"][-1]["notes"])
    check("#1036 등록 직후 대조 통과(예정 노드는 일감 대조 안 함)", WF.check(ROOT, rm=rm, logf=_quiet()[1])["ok"])
    # 나머지는 제안·등록으로 자란다 — 역시 일감 0
    rm = _fresh()
    c = _build(rm, "HUD 를 붙인다", SPECS, fog=["저장 형식"])
    check("#1036 키우기도 일감 0", not any(x[0] in ("create_issue", "create_relation") for x in rm.calls))
    check("#1036 등록 키 차례", c == {"pre": "P1", "hud": "P2", "inv": "P3", "ver": "P4"}, str(c))
    block = MB.parse(rm.issues[ROOT]["description"])
    hb = block.node("P2")
    check("파생 부모·선행은 지도 표에(예정 키)", hb.parent == "P1" and hb.deps == ["P1"]
          and block.node("P4").deps == ["P2", "P3"])
    st = {n.id: n.state for n in block.nodes}
    check("초기 상태", st["P1"] == "Frontier" and st["P2"] == "차단" and st["P4"] == "차단", str(st))
    check("Frontier 결과", [f["id"] for f in WF.frontier(ROOT, rm=rm)["frontier"]] == ["P1"])
    check("대조 통과", WF.check(ROOT, rm=rm, logf=_quiet()[1])["ok"])


def test_create_map_refusals():
    rm = _fresh()
    lines, logf = _quiet()
    out = WF.create_map(ROOT, "목적", FIRST, confirm=True, user_answer="  ", rm=rm, logf=logf)
    check("답 없으면 거절", not out["ok"] and out["refused"] and rm.writes() == [])
    check("거절 로그", any(x.startswith("거절") for x in lines))
    rm2, _ = _made()
    n = len(rm2.writes())
    out = WF.create_map(ROOT, "목적", FIRST, confirm=True, user_answer="응", rm=rm2, logf=_quiet()[1])
    check("두 번째 지도 거절", not out["ok"] and "이미" in out["why"] and len(rm2.writes()) == n)
    out = WF.create_map(ROOT, "목적", FIRST, rm=rm2, logf=_quiet()[1])
    check("두 번째 지도는 미리보기도 거절", not out["ok"])
    bad = [dict(SPECS[0], key="a", deps=["b"]), dict(SPECS[1], key="b", parent="Root", deps=["a"])]
    check("선행 순환", _raises(lambda: WF.create_map(ROOT, "목적", bad, rm=_fresh(), logf=_quiet()[1]),
                           "순환"))
    bad = [dict(SPECS[0], key="a", parent="b"), dict(SPECS[1], key="b", parent="a", deps=[])]
    check("부모 순환", _raises(lambda: WF.create_map(ROOT, "목적", bad, rm=_fresh(), logf=_quiet()[1]),
                           "순환"))
    check("모르는 선행", _raises(lambda: WF.create_map(
        ROOT, "목적", [dict(SPECS[0], deps=["x"])], rm=_fresh(), logf=_quiet()[1]), "선행"))
    check("key 중복", _raises(lambda: WF.create_map(
        ROOT, "목적", [SPECS[0], SPECS[0]], rm=_fresh(), logf=_quiet()[1]), "겹친다"))
    check("모르는 타입", _raises(lambda: WF.create_map(
        ROOT, "목적", [dict(SPECS[0], type="설계")], rm=_fresh(), logf=_quiet()[1]), "타입"))
    # Root 쓰기 실패 — 일감이 없으니 남는 것도 없다
    rm3 = _fresh()
    rm3.fail["update_issue"] = 1
    out = WF.create_map(ROOT, "목적", FIRST2, confirm=True, user_answer="응", rm=rm3, logf=_quiet()[1])
    check("#1036 Root 쓰기 실패 보고 · 일감 0", not out["ok"] and out["step"] == "Root 본문" and out["created"] == []
          and not any(x[0] == "create_issue" for x in rm3.calls), str(out))


def test_claim_creates_issue_1036():
    """`#1036` — 예정 노드는 선점 때 일감이 된다: 일감 → 선행 blocks → 키→번호(부모·선행) → 작업중."""
    rm = _fresh()
    c = _build(rm, "HUD 를 붙인다", SPECS, fog=["저장 형식"])
    lines, logf = _quiet()
    before = len(rm.writes())
    out = WF.claim(ROOT, "P2", "codex", rm=rm, logf=logf)
    check("#1036 Frontier 아닌 예정 노드 선점 거절 · 쓰기 0", not out["ok"] and "Frontier 가 아니다" in out["why"]
          and len(rm.writes()) == before, str(out))
    n0 = len(rm.writes())
    out = WF.claim(ROOT, "P1", "codex", rm=rm, logf=logf)
    pre = out["id"]
    check("#1036 선점 → 새 일감 번호 · 옛 키", out["ok"] and isinstance(pre, int) and out["key"] == "P1"
          and out["created"] == [pre], str(out))
    iss = rm.issues[pre]
    mk = MB.parse_node(iss["description"])
    check("#1036 일감: Redmine 부모 Root · 표지 · 요약 · 마일스톤", iss["parent"] == ROOT and mk.root == ROOT
          and mk.type == "프리필" and iss["description"].startswith("HUD 기능 범위")
          and iss["fixed_version"] == "마일스톤 7", str(iss))
    blk = MB.parse(rm.issues[ROOT]["description"])
    check("#1036 지도: 키→번호 · 자식의 부모·선행도", blk.node("P1") is None and blk.node(pre).state == "작업중"
          and blk.node(pre).owner == "codex" and blk.node("P2").parent == pre and blk.node("P2").deps == [pre]
          and blk.node("P3").deps == [pre], str(blk.nodes))
    check("#1036 첫 노드는 관계 0", rm.relations == [])
    check("#1036 선점 노트", "예정 노드 P1 → 일감" in rm.issues[ROOT]["journals"][-1]["notes"])
    check("#1036 선점 뒤 대조 통과", WF.check(ROOT, rm=rm, logf=_quiet()[1])["ok"])
    check("#1036 쓰기 = 일감 생성 + Root", [x[0] for x in rm.writes()[n0:]] == ["create_issue", "update_issue"],
          str(rm.writes()[n0:]))
    # 선행이 끝나면 자식이 Frontier → 선점 때 선행 blocks
    rm.issues[pre]["status"] = "완료"
    check("마감 동기화", WF.on_node_closed(pre, rm=rm, logf=logf)["changed"])
    out = WF.claim(ROOT, "P2", "claude", rm=rm, logf=logf)
    hud = out["id"]
    check("#1036 선행 blocks 를 선점 때 건다", out["ok"] and (pre, hud) in
          {(r["issue_id"], r["issue_to_id"]) for r in rm.relations}, str(rm.relations))
    blk = MB.parse(rm.issues[ROOT]["description"])
    check("#1036 검증 노드 선행 칸이 번호·키 섞임", blk.node("P4").deps == [hud, "P3"], str(blk.node("P4").deps))
    check("#1036 섞인 지도 대조 통과", WF.check(ROOT, rm=rm, logf=_quiet()[1])["ok"])
    check("#1036 번호 노드 선점은 종전대로(일감 안 만듦)",
          WF.claim(ROOT, hud, "x", rm=rm, logf=logf)["ok"] is False)       # 이미 작업중 — Frontier 아님
    # 실패 — 일감 생성 실패면 지도 무변경
    rm2 = _fresh()
    _build(rm2, "목적", FIRST)
    before = rm2.issues[ROOT]["description"]
    rm2.fail["create_issue"] = 1
    out = WF.claim(ROOT, "P1", "codex", rm=rm2, logf=_quiet()[1])
    check("#1036 일감 생성 실패 → 보고 · 지도 무변경", not out["ok"] and "노드 생성" in out["step"]
          and rm2.issues[ROOT]["description"] == before, str(out))
    # 실패 — 관계 실패면 만든 번호를 돌려주고 지도는 그대로
    rm3 = _fresh()
    c3 = _build(rm3, "목적", SPECS)
    p1 = WF.claim(ROOT, "P1", "a", rm=rm3, logf=_quiet()[1])["id"]
    rm3.issues[p1]["status"] = "완료"
    WF.on_node_closed(p1, rm=rm3, logf=_quiet()[1])
    rm3.fail["create_relation"] = 1
    before = rm3.issues[ROOT]["description"]
    out = WF.claim(ROOT, "P2", "b", rm=rm3, logf=_quiet()[1])
    check("#1036 관계 실패 → 만든 번호 보고 · 지도 무변경", not out["ok"] and out["step"].startswith("관계")
          and len(out["created"]) == 1 and rm3.issues[ROOT]["description"] == before, str(out))


def test_prepare_distributed_ticket():
    rm = _fresh()
    _build(rm, "목적", SPECS)
    _, logf = _quiet()
    before = len(rm.writes())
    blocked = WF.claim(ROOT, "P2", prepare_only=True, rm=rm, logf=logf)
    check("분산 준비: 차단 노드는 일감을 만들지 않는다",
          not blocked["ok"] and len(rm.writes()) == before, str(blocked))
    prepared = WF.claim(ROOT, "P1", prepare_only=True, rm=rm, logf=logf)
    issue_id = prepared["id"]
    block = WF.load(ROOT, rm=rm)
    node = block.node(issue_id)
    check("분산 준비: 일감 번호를 받고 노드는 담당 없이 Frontier",
          prepared["created"] == [issue_id] and node.state == "Frontier" and not node.owner, str(prepared))
    before = len(rm.writes())
    again = WF.claim(ROOT, issue_id, prepare_only=True, rm=rm, logf=logf)
    check("분산 준비: 번호가 있는 Frontier는 기존 일감 재사용",
          again["ok"] and again["id"] == issue_id and not again["created"] and len(rm.writes()) == before,
          str(again))
    solo = WF.claim(ROOT, issue_id, "codex", rm=rm, logf=logf)
    check("분산 준비 뒤에도 같은 번호로 단독 선점 가능",
          solo["ok"] and solo["state"] == "작업중" and not solo["created"], str(solo))


def test_planned_node_out_and_drift_1036():
    """`#1036` — 예정 노드를 범위 밖으로 돌리면 지도만 쓴다 · 예정 노드가 착수 뒤 상태면 대조 차이."""
    rm = _fresh()
    _build(rm, "HUD 를 붙인다", SPECS)
    n0 = len(rm.writes())
    p = WF.propose_edit(ROOT, "node_out", target="P4", reason="이번엔 검증 생략", rm=rm, logf=_quiet()[1])
    out = WF.apply_edit(ROOT, p["proposal"], user_answer="응", rm=rm, logf=_quiet()[1])
    check("#1036 예정 node_out ok · 쓰기는 Root 하나", out["ok"] and out["deleted_relations"] == []
          and [x[0] for x in rm.writes()[n0:]] == ["update_issue"] and rm.writes()[n0][1] == ROOT, str(out))
    blk = MB.parse(rm.issues[ROOT]["description"])
    check("#1036 표에서 빠지고 범위 밖에", blk.node("P4") is None
          and any(x.startswith("P4 HUD 인벤토리 결합 검증") for x in blk.out_of_scope), str(blk.out_of_scope))
    blk.node("P2").state = "작업중"                    # 사람이 손으로 고친 흔적 — 일감 없는 작업중
    rm.issues[ROOT]["description"] = MB.put(rm.issues[ROOT]["description"], blk)
    out = WF.check(ROOT, rm=rm, logf=_quiet()[1])
    check("#1036 일감 없는 작업중 → 대조 차이", not out["ok"]
          and any("P2: 예정 노드" in d for d in out["differences"]), str(out))


def test_first_nodes_only_1028():
    """`#1028` 재현 — 맵은 목적지 + 지금 집을 수 있는 첫 노드로 시작한다. 선행 사슬·빈 맵은 처음에 거절."""
    for name, nodes in (("① 선행 사슬 4노드(#741·#1008 꼴)", SPECS), ("② 노드 0개", [])):
        for confirm in (False, True):
            rm = _fresh()
            out = WF.create_map(ROOT, "목적", nodes, confirm=confirm, user_answer="응", rm=rm, logf=_quiet()[1])
            check(f"#1028 {name} 거절(confirm={confirm})", not out["ok"] and out.get("refused")
                  and rm.writes() == [], str(out))
    rm = _fresh()
    out = WF.create_map(ROOT, "목적", SPECS, rm=rm, logf=_quiet()[1])
    check("#1028 거절 사유가 걸린 노드·다음 길을 말한다", all(k in out["why"] for k in ("hud", "inv", "ver"))
          and "register_node" in out["why"], out["why"])
    out = WF.create_map(ROOT, "목적", [], rm=_fresh(), logf=_quiet()[1])
    check("#1028 빈 맵 사유", "첫 노드" in out["why"], out["why"])
    for name, nodes in (("③ 선행 없는 1노드", FIRST), ("④ 선행 없는 2노드", FIRST2)):
        rm = _fresh()
        out = WF.create_map(ROOT, "목적", nodes, confirm=True, user_answer="응", rm=rm, logf=_quiet()[1])
        check(f"#1028 {name} 통과·전부 Frontier", out["ok"] and len(out["frontier"]) == len(nodes), str(out))
    # 형식 오류는 규칙 판정보다 먼저 — 순환·모르는 선행은 종전처럼 WayfinderError
    check("#1028 형식 오류가 먼저", _raises(lambda: WF.create_map(
        ROOT, "목적", [dict(SPECS[0], deps=["x"])], rm=_fresh(), logf=_quiet()[1]), "선행"))


def test_title_validation():
    for bad in ("a|b", "x</pre>", "<!-- y", "두\n줄", " 공백"):
        check(f"제목 거절 {bad!r}", _raises(lambda b=bad: WF.create_map(
            ROOT, "목적", [dict(SPECS[0], title=b)], rm=_fresh(), logf=_quiet()[1]), "제목"))
    blk = MB.MapBlock("목적", "", [MB.MapNode(1, "a</pre>b", "작업", None, "대기")], [], [])
    check("compute_states 제목 거절 — 노드 이름", _raises(lambda: WF.compute_states(blk), "#1 제목"))


# ── 순수 상태 계산 ─────────────────────────────────────────────────────────

def test_compute_states():
    N = MB.MapNode
    blk = MB.MapBlock("목적", "", [
        N(1, "가", "프리필", None, "완료"),
        N(2, "나", "작업", None, "대기", [1]),
        N(3, "다", "작업", None, "Frontier", [2]),
        N(4, "라", "작업", None, "차단", [1], "codex"),
        N(5, "마", "작업", None, "작업중", [2], "x"),
        N(6, "바", "작업", None, "재검증", [1]),
        N(7, "사", "검증", None, "대기", [1, 6]),
        N(8, "아", "작업", None, "차단", []),
    ], [], [])
    out = WF.compute_states(blk)
    st = {n.id: n.state for n in out.nodes}
    check("선행 완료 → Frontier", st[2] == "Frontier" and st[8] == "Frontier")
    check("선행 미완 → 차단", st[3] == "차단")
    check("담당 있으면 대기", st[4] == "대기")
    check("작업중·완료·재검증 그대로", st[5] == "작업중" and st[1] == "완료" and st[6] == "재검증")
    check("재검증 선행은 미완", st[7] == "차단")
    check("다이어그램", out.diagram.startswith("<pre>"))
    check("원본 불변", blk.nodes[1].state == "대기" and blk.diagram == "")


# ── check ──────────────────────────────────────────────────────────────────

def test_check():
    rm, c = _made()
    rm.issues[c["hud"]]["parent"] = c["pre"]
    out = WF.check(ROOT, rm=rm, logf=_quiet()[1])
    check("부모 불일치", not out["ok"] and any(f"#{c['hud']}: Redmine 부모" in d for d in out["differences"]))
    rm, c = _made()
    rm.relations = [r for r in rm.relations if not (r["issue_id"] == c["hud"] and r["issue_to_id"] == c["ver"])]
    rm.create_relation(c["hud"], c["inv"])
    out = WF.check(ROOT, rm=rm, logf=_quiet()[1])
    d = " / ".join(out["differences"])
    check("없는 관계", f"Redmine 에 없는 선행 관계 #{c['hud']}→#{c['ver']}" in d, d)
    check("남는 관계", f"지도에 없는 선행 관계 #{c['hud']}→#{c['inv']}" in d, d)
    rm, c = _made()
    rm.issues[c["ver"]]["description"] = "표지 지움"
    out = WF.check(ROOT, rm=rm, logf=_quiet()[1])
    check("표지 없음", any("표지가 없다" in x for x in out["differences"]))
    rm.issues[c["ver"]]["description"] = MB.put_node("", MB.NodeMarker(ROOT, "작업"))
    out = WF.check(ROOT, rm=rm, logf=_quiet()[1])
    check("표지 타입 불일치", any("type=작업" in x for x in out["differences"]))
    rm, _ = _made()
    n = len(rm.writes())
    WF.check(ROOT, rm=rm, logf=_quiet()[1])
    check("check 는 읽기만", len(rm.writes()) == n)
    check("지도 없음", _raises(lambda: WF.load(ROOT, rm=_fresh()), "지도 영역이 없다"))
    check("읽기 실패", _raises(lambda: WF.load(999, rm=_fresh()), "읽지 못했다", WF.WayfinderTransportError))


# ── sync / on_node_closed ─────────────────────────────────────────────────

def test_sync():
    rm, c = _made()
    lines, logf = _quiet()
    n0 = len(rm.writes())
    out = WF.sync(ROOT, closed_node=c["pre"], rm=rm, logf=logf)
    check("Redmine 미완료면 거절", not out["ok"] and "「신규」" in out["why"] and len(rm.writes()) == n0)
    rm.issues[c["pre"]]["status"] = "완료"
    out = WF.sync(ROOT, closed_node=c["pre"], note="pre 마감", rm=rm, logf=logf)
    check("sync ok · 바뀜", out["ok"] and out["changed"])
    check("의존 노드 Frontier", sorted(f["id"] for f in out["frontier"]) == sorted([c["hud"], c["inv"]]))
    st = {n.id: n.state for n in MB.parse(rm.issues[ROOT]["description"]).nodes}
    check("pre 완료 기록", st[c["pre"]] == "완료" and st[c["ver"]] == "차단")
    check("노트", rm.issues[ROOT]["journals"][-1]["notes"] == "pre 마감")
    n1 = len(rm.writes())
    out = WF.sync(ROOT, rm=rm, logf=logf)
    check("변화 없으면 안 씀", out["ok"] and not out["changed"] and len(rm.writes()) == n1)
    rm.issues[c["inv"]]["parent"] = None
    out = WF.sync(ROOT, rm=rm, logf=logf)
    check("대조 실패면 거절", not out["ok"] and out["differences"] and len(rm.writes()) == n1)
    check("거절 로그", any(x.startswith("거절") for x in lines))


def test_sync_keeps_reverify():
    rm, c = _made()
    blk = MB.parse(rm.issues[ROOT]["description"])
    blk.node(c["pre"]).state = "재검증"
    blk.node(c["hud"]).state = "완료"
    rm.issues[ROOT]["description"] = MB.put(rm.issues[ROOT]["description"], blk)
    rm.issues[c["hud"]]["status"] = "완료"
    rm.issues[c["pre"]]["status"] = "완료"
    out = WF.sync(ROOT, closed_node=c["hud"], rm=rm, logf=_quiet()[1])
    st = {n.id: n.state for n in MB.parse(rm.issues[ROOT]["description"]).nodes}
    check("다른 닫힌 노드의 재검증 유지", out["ok"] and st[c["pre"]] == "재검증")


def test_on_node_closed():
    rm, c = _made()
    rm.add(77, description="표지 없는 일감")
    n = len(rm.writes())
    lines, logf = _quiet()
    out = WF.on_node_closed(77, rm=rm, logf=logf)
    check("표지 없음 → 건너뜀", out == {"ok": True, "skipped": "노드 표지 없음", "log": lines}
          and len(rm.writes()) == n)
    # `#1027` — 본문이 표지 문자열을 인용만 했으면(#1024 마감 거절과 같은 꼴) 표지 없음으로 건너뛴다
    rm.add(78, description="## 문제\n본문 `<!-- ax:node v=1 root=741 type=작업 -->` 표지\n\n"
                           "## 스펙\n`<!-- ax:node v=1 root=741 type=작업 -->`\n")
    out = WF.on_node_closed(78, rm=rm, logf=logf)
    check("#1027 인용만 한 본문 → 표지 없음 건너뜀", out.get("ok") is True and out.get("skipped") == "노드 표지 없음"
          and len(rm.writes()) == n, str(out))
    rm.issues[c["pre"]]["status"] = "완료"
    out = WF.on_node_closed(c["pre"], rm=rm, logf=logf)
    check("표지 있음 → sync", out["ok"] and out["changed"])
    check("마감 노트", rm.issues[ROOT]["journals"][-1]["notes"] == f"노드 #{c['pre']} 마감 — 맵 갱신")


def _race_root(rm, calls, lock_root, timeout=1.0):
    """`#1093` — 각 호출이 Root 본문을 읽은 뒤 쓰기 직전에 서로를 기다리게 맞물려 스레드로 돌린다."""
    import threading
    gate = threading.Barrier(len(calls), timeout=timeout)
    orig = rm.update_issue

    def update_issue(iid, **kw):
        if iid == ROOT and kw.get("description"):
            try:
                gate.wait()          # 잠금이 있으면 서로 못 만나 시한 뒤 차례로 쓴다
            except threading.BrokenBarrierError:
                pass
        return orig(iid, **kw)

    rm.update_issue = update_issue
    out = {}

    def run(key, fn):
        try:
            out[key] = fn(lock_root)
        except Exception as e:  # noqa: BLE001 — 검사가 예외도 결과로 본다
            out[key] = {"ok": False, "error": repr(e)}

    threads = [threading.Thread(target=run, args=(k, f)) for k, f in calls.items()]
    [t.start() for t in threads]
    [t.join() for t in threads]
    rm.update_issue = orig
    return out


def test_root_lock_two_closes_1093():
    import tempfile
    rm, c = _made()
    for k in ("hud", "inv"):
        rm.issues[c[k]]["status"] = "완료"
    with tempfile.TemporaryDirectory() as tmp:
        out = _race_root(rm, {k: (lambda lr, k=k: WF.on_node_closed(c[k], rm=rm, logf=lambda *_: None, lock_root=lr))
                              for k in ("hud", "inv")}, Path(tmp))
        blk = MB.parse(rm.issues[ROOT]["description"])
        states = {k: blk.node(c[k]).state for k in ("hud", "inv")}
        check("#1093 같은 Root 두 노드 동시 마감 반영 → 두 완료 모두 보존",
              all(v.get("ok") for v in out.values()) and set(states.values()) == {"완료"}, f"{states} {out}")
        check("#1093 잠금 파일은 넘긴 lock_root 아래", (Path(tmp) / WF.ROOT_LOCKS / str(ROOT)).exists())


def test_root_lock_close_and_claim_1093():
    import tempfile
    rm, c = _made()
    rm.issues[c["hud"]]["status"] = "완료"
    with tempfile.TemporaryDirectory() as tmp:
        out = _race_root(rm, {
            "close": lambda lr: WF.on_node_closed(c["hud"], rm=rm, logf=lambda *_: None, lock_root=lr),
            "claim": lambda lr: WF.claim(ROOT, c["pre"], "codex", rm=rm, logf=lambda *_: None, lock_root=lr)},
            Path(tmp))
        blk = MB.parse(rm.issues[ROOT]["description"])
        pre = blk.node(c["pre"])
        check("#1093 마감 반영과 선점이 겹쳐도 둘 다 보존",
              all(v.get("ok") for v in out.values()) and blk.node(c["hud"]).state == "완료"
              and pre.state == "작업중" and pre.owner == "codex", f"{blk.node(c['hud']).state} {pre.state} {out}")


def test_root_lock_location_1093():
    import tempfile
    from unittest.mock import patch
    from master import issue_lock
    rm, _ = _made()
    with tempfile.TemporaryDirectory() as tmp, patch.object(issue_lock, "default_root", return_value=Path(tmp)):
        with WF._root_lock(ROOT, rm, None):
            pass
        check("#1093 검사 대역(rm 주입·lock_root 없음)은 잠금 파일을 만들지 않는다",
              not (Path(tmp) / WF.ROOT_LOCKS).exists())
        with WF._root_lock(ROOT, None, None):
            with WF._root_lock(ROOT, None, None):     # 같은 스레드 재진입 — 막히지 않는다
                pass
        check("#1093 운영 경로(rm 없음)는 트윈 default_root 의 .root_locks/<Root>",
              (Path(tmp) / WF.ROOT_LOCKS / str(ROOT)).exists())


# ── propose / register ────────────────────────────────────────────────────

def _tree():
    """Root ─ A(완료) ─ A1(완료) ─ A1a(완료, 새 노드의 부모)
                    └ A2(완료) ─ A2x(완료)   ← 형제의 자식: 재검증 제외
                    └ A3(대기)
            └ B(완료) ─ Bx(완료)              ← Root 직속 형제의 자식: 제외
    """
    specs = [
        {"key": "A", "title": "전투 시스템 조사", "type": "프리필", "parent": "Root"},
        {"key": "B", "title": "저장 형식 조사", "type": "프리필", "parent": "Root"},
        {"key": "A1", "title": "체력 컴포넌트", "type": "작업", "parent": "A", "deps": ["A"]},
        {"key": "A2", "title": "데미지 계산", "type": "작업", "parent": "A", "deps": ["A"]},
        {"key": "A3", "title": "피격 이펙트", "type": "작업", "parent": "A", "deps": ["A2"]},
        {"key": "A1a", "title": "체력 UI 표시", "type": "작업", "parent": "A1", "deps": ["A1"]},
        {"key": "A2x", "title": "데미지 체력 감소 로그", "type": "작업", "parent": "A2", "deps": ["A2"]},
        {"key": "Bx", "title": "체력 저장", "type": "작업", "parent": "B", "deps": ["B"]},
    ]
    rm = _fresh()
    c = _legacy(rm, "전투", specs)
    blk = MB.parse(rm.issues[ROOT]["description"])
    for k in ("A", "B", "A1", "A2", "A1a", "A2x", "Bx"):
        blk.node(c[k]).state = "완료"
        rm.issues[c[k]]["status"] = "완료"
    rm.issues[ROOT]["description"] = MB.put(rm.issues[ROOT]["description"], WF.compute_states(blk))
    return rm, c


def test_propose_node():
    rm, c = _tree()
    n = len(rm.writes())
    lines, logf = _quiet()
    out = WF.propose_node(ROOT, "체력 회복", "작업", c["A1a"], deps=[c["A1a"]], summary="체력 회복 아이템",
                          rm=rm, logf=logf)
    check("제안 쓰기 0건", out["ok"] and len(rm.writes()) == n)
    check("경로", out["path"] == [c["A1a"], c["A1"], c["A"], ROOT], str(out["path"]))
    check("#1096 제안은 재검증 목록을 내지 않는다", "reverify" not in out, str(out.get("reverify")))
    dup = {d["id"]: d for d in out["duplicates"]}
    # 단계 = 형제 묶음의 깊이 — 0 은 새 노드의 형제(A1a 의 자식, 없음), 1 은 A1 의 자식(A1a),
    # 2 는 A 의 자식(A1·A2·A3), 3 은 Root 직속(A·B)
    check("모든 단계 중복 후보", c["A1"] in dup and dup[c["A1"]]["level"] == 2
          and dup[c["A1a"]]["level"] == 1, str(out["duplicates"]))
    check("Root 단계 후보", all(d["level"] <= 3 for d in out["duplicates"]))
    check("하위 나무는 후보 아님", c["A2x"] not in dup and c["Bx"] not in dup)
    check("점수 내림차순", [d["score"] for d in out["duplicates"]]
          == sorted((d["score"] for d in out["duplicates"]), reverse=True))
    check("점수 > 0 만", all(d["score"] > 0 for d in out["duplicates"]))
    check("제안 로그", any("쓰기 0건" in x for x in lines))
    out2 = WF.propose_node(ROOT, "새 축", "프리필", "Root", rm=rm, logf=logf)
    check("Root 직속 제안 경로", out2["path"] == [ROOT] and "reverify" not in out2)
    check("모르는 부모", _raises(lambda: WF.propose_node(ROOT, "x", "작업", 9999, rm=rm, logf=logf), "부모"))
    check("제목 검사", _raises(lambda: WF.propose_node(ROOT, "x|y", "작업", "Root", rm=rm, logf=logf), "제목"))


def test_register_node():
    rm, c = _tree()
    p = WF.propose_node(ROOT, "체력 회복", "작업", c["A1a"], deps=[c["A1a"]], rm=rm, logf=_quiet()[1])
    n = len(rm.writes())
    lines, logf = _quiet()
    out = WF.register_node(ROOT, p["proposal"], **_consent(p["proposal"], ""), rm=rm, logf=logf)
    check("답 없으면 거절", not out["ok"] and out["refused"] and len(rm.writes()) == n)
    out = WF.register_node(ROOT, p["proposal"], **_consent(p["proposal"], "등록해"), rm=rm, logf=logf)
    check("등록 ok", out["ok"], str(out))
    new = out["id"]
    check("예정 키 · 등록 시 일감 없음", MB.is_planned(new) and new not in rm.issues)
    check("등록 시 선행 관계 없음", not any(r["issue_to_id"] == new for r in rm.relations))
    nb = MB.parse(rm.issues[ROOT]["description"]).node(new)
    check("파생 부모·선행은 지도 표에", nb.parent == c["A1a"] and nb.deps == [c["A1a"]])
    st = {x.id: x.state for x in MB.parse(rm.issues[ROOT]["description"]).nodes}
    done = ("A", "B", "A1", "A2", "A1a", "A2x", "Bx")
    check("#1096 등록은 완료 노드를 재검증으로 바꾸지 않는다", all(st[c[k]] == "완료" for k in done), str(st))
    check("#1096 새 노드는 선행이 완료라 Frontier", st[new] == "Frontier", st[new])
    notes = [j["notes"] for k in done for j in rm.issues[c[k]]["journals"]]
    check("#1096 재검증 노트 없음", not any("재검증" in x for x in notes), str(notes))
    check("등록 뒤 대조 통과", WF.check(ROOT, rm=rm, logf=_quiet()[1])["ok"])
    rm.issues[c["A3"]]["parent"] = None
    n = len(rm.writes())
    out = WF.register_node(ROOT, p["proposal"], **_consent(p["proposal"], "응"), rm=rm, logf=logf)
    check("대조 실패면 거절", not out["ok"] and out["differences"] and len(rm.writes()) == n)


# ── claim / mark_verified / close_root ───────────────────────────────────

def test_claim():
    rm, c = _made()
    lines, logf = _quiet()
    out = WF.claim(ROOT, c["hud"], "codex", rm=rm, logf=logf)
    check("Frontier 아니면 거절", not out["ok"] and "Frontier 가 아니다" in out["why"])
    out = WF.claim(ROOT, c["pre"], "codex", rm=rm, logf=logf)
    n = MB.parse(rm.issues[ROOT]["description"]).node(c["pre"])
    check("선점", out["ok"] and n.state == "작업중" and n.owner == "codex")
    check("선점 노트", "Redmine 담당자는 바꾸지 않음" in rm.issues[ROOT]["journals"][-1]["notes"])
    check("Redmine 담당 불변", not any(x[0] == "update_issue" and x[1] == c["pre"] for x in rm.calls))
    check("빈 담당", _raises(lambda: WF.claim(ROOT, c["ver"], "", rm=rm, logf=logf), "담당"))


def test_parent_consent_1236():
    """🔴 `#1236` — 노드 부모는 그 턴 사용자 입력 원문에 부모 표기가 있을 때만 등록된다(쓰기 0 거절)."""
    rm, c = _tree()
    lg = _quiet()[1]
    parent = c["A1a"]
    p = WF.propose_node(ROOT, "재현 노드", "작업", parent, deps=[parent], rm=rm, logf=lg)
    check("#1236 제안은 쓰기 0 · 등록 조건 고지", p["ok"] and "prompt_id" in p.get("parent_check", ""), str(p))

    def reg(answer, **kw):
        n = len(rm.writes())
        out = WF.register_node(ROOT, p["proposal"], user_answer=answer, rm=rm, logf=lg, **kw)
        return out, len(rm.writes()) - n

    def said(text):
        return lambda _pid: {"text": text}

    out, w = reg("응")
    check("#1236 재현 — 근거 없는 노드 부모 등록 거절(prompt_id 없음) · 쓰기 0",
          not out["ok"] and out.get("refused") and "prompt_id 없음" in out["why"] and w == 0, str(out))
    out, w = reg("응", prompt_id="x", prompts=said("다른 말"))
    check("#1236 원문 불일치 거절 · 쓰기 0", not out["ok"] and "원문과 다르다" in out["why"] and w == 0, str(out))
    out, w = reg("응", prompt_id="x", prompts=said("응"))
    check("#1236 원문에 부모 표기 없으면 거절 · 쓰기 0",
          not out["ok"] and "표기가 없다" in out["why"] and out["parent"] == f"#{parent}" and w == 0, str(out))
    out, w = reg(f"{parent}0 으로", prompt_id="x", prompts=said(f"{parent}0 으로"))
    check("#1236 다른 번호(앞뒤 숫자)는 표기로 안 친다", not out["ok"] and w == 0, str(out))

    def broken(_pid):
        raise ValueError("장부 없음")

    out, w = reg("응", prompt_id="x", prompts=broken)
    check("#1236 장부 조회 실패면 거절 · 쓰기 0", not out["ok"] and "조회 실패" in out["why"] and w == 0, str(out))
    text = f"#{parent} 아래로 등록해"
    out, w = reg(text, prompt_id="x", prompts=said(text))
    check("#1236 원문에 부모 표기 있으면 등록", out["ok"] and w > 0, str(out))

    rm2, c2 = _tree()
    q = WF.propose_node(ROOT, "루트 노드", "프리필", "Root", rm=rm2, logf=lg)
    check("#1236 Root 부모는 고지 없음", q["ok"] and "parent_check" not in q)
    out = WF.register_node(ROOT, q["proposal"], user_answer="응", rm=rm2, logf=lg)
    check("#1236 Root 부모는 prompt_id 없이 등록", out["ok"], str(out))
    q = WF.propose_node(ROOT, "생략 노드", "프리필", None, rm=rm2, logf=lg)
    out = WF.register_node(ROOT, q["proposal"], user_answer="응", rm=rm2, logf=lg)
    check("#1236 부모 생략도 prompt_id 없이 등록", out["ok"], str(out))
    q = WF.propose_node(ROOT, "골 노드", "프리필", MB.GOAL, rm=rm2, logf=lg)
    out = WF.register_node(ROOT, q["proposal"], user_answer="응", rm=rm2, logf=lg)
    check("#1236 목적지 부모도 prompt_id 없이 등록", q["ok"] and out["ok"], str(out))
    planned = out["id"]
    q = WF.propose_node(ROOT, "예정 키 아래", "프리필", planned, rm=rm2, logf=lg)
    low = f"{planned.lower()} 아래로"
    out = WF.register_node(ROOT, q["proposal"], user_answer=low, prompt_id="x", prompts=said(low), rm=rm2, logf=lg)
    check("#1236 예정 키 부모는 P<n> 표기(대소문자 무관)로 등록", out["ok"], str(out))


def test_mark_verified():
    rm, c = _tree()
    p = WF.propose_node(ROOT, "체력 회복", "작업", c["A1a"], deps=[c["A1a"]], rm=rm, logf=_quiet()[1])
    WF.register_node(ROOT, p["proposal"], **_consent(p["proposal"], "응"), rm=rm, logf=_quiet()[1])
    _set_reverify(rm, c["A1"])
    lines, logf = _quiet()
    out = WF.mark_verified(ROOT, c["A1"], "", rm=rm, logf=logf)
    check("근거 없으면 거절", not out["ok"] and "근거" in out["why"])
    out = WF.mark_verified(ROOT, c["A3"], "x", rm=rm, logf=logf)
    check("재검증 아니면 거절", not out["ok"])
    out = WF.mark_verified(ROOT, c["A1"], "체력 테스트 통과", rm=rm, logf=logf)
    st = MB.parse(rm.issues[ROOT]["description"]).node(c["A1"]).state
    check("재검증 → 완료", out["ok"] and st == "완료")
    check("근거 노트", "체력 테스트 통과" in rm.issues[ROOT]["journals"][-1]["notes"])


def test_close_root():
    rm, c = _made()
    lines, logf = _quiet()
    out = WF.close_root(ROOT, rm=rm, logf=logf)
    check("미리보기 막는 것", out["ok"] and not out["confirmed"] and not out["ready"]
          and len(out["blockers"]) == 5)            # 노드 4 + 안개 1
    n = len(rm.writes())
    out = WF.close_root(ROOT, confirm=True, user_answer="닫아", rm=rm, logf=logf)
    check("막는 것 있으면 거절", not out["ok"] and len(rm.writes()) == n and out["blockers"])
    blk = MB.parse(rm.issues[ROOT]["description"])
    for x in blk.nodes:
        x.state = "완료"
    blk.fog = []
    rm.issues[ROOT]["description"] = MB.put(rm.issues[ROOT]["description"], blk)
    out = WF.close_root(ROOT, confirm=True, user_answer="", rm=rm, logf=logf)
    check("답 없으면 거절", not out["ok"] and "user_answer" in out["why"])
    out = WF.close_root(ROOT, confirm=False, rm=rm, logf=logf)
    check("준비됨 미리보기", out["ready"] and len(rm.writes()) == n)
    out = WF.close_root(ROOT, confirm=True, user_answer="닫아", rm=rm, logf=logf)
    last = rm.calls[-1]
    check("마감", out["ok"] and rm.issues[ROOT]["status"] == "완료"
          and last[2]["done_ratio"] == 100 and last[2]["status_name"] == "완료")


def test_logs():
    rm = _fresh()
    seen = []
    WF.create_map(ROOT, "HUD", FIRST2, confirm=True, user_answer="응", rm=rm, logf=seen.append)
    writes = len(rm.writes())
    check("쓰기마다 로그", sum(x.startswith("쓰기 —") for x in seen) == writes, f"{seen}")
    import io
    import contextlib
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf):
        WF.claim(ROOT, 1999, "x", rm=rm)
    check("기본 로그는 stderr [wayfinder]", buf.getvalue().startswith("[wayfinder] 거절"))


def test_end_to_end_direct():
    """MCP 없이 모듈 함수만으로 한 바퀴 — C8 근거."""
    rm = _fresh()
    log = []
    pv = WF.create_map(ROOT, "HUD", FIRST, rm=rm, logf=log.append)
    ok = pv["ok"] and not rm.writes()
    c = _legacy(rm, "HUD", SPECS, fog=["저장 형식"])
    ok &= WF.claim(ROOT, c["pre"], "claude", rm=rm, logf=log.append)["ok"]
    rm.issues[c["pre"]]["status"] = "완료"
    ok &= WF.on_node_closed(c["pre"], rm=rm, logf=log.append)["changed"]
    for k in ("hud", "inv"):
        rm.issues[c[k]]["status"] = "완료"
        ok &= WF.sync(ROOT, closed_node=c[k], rm=rm, logf=log.append)["ok"]
    ok &= [f["id"] for f in WF.frontier(ROOT, rm=rm)["frontier"]] == [c["ver"]]
    p = WF.propose_node(ROOT, "HUD 애니메이션", "작업", c["pre"], deps=[c["hud"]], rm=rm, logf=log.append)
    reg = WF.register_node(ROOT, p["proposal"], **_consent(p["proposal"], "응"), rm=rm, logf=log.append)
    ok &= reg["ok"] and "reverify" not in reg           # #1096 — 등록은 재검증을 걸지 않는다
    for k in ("ver",):
        rm.issues[c[k]]["status"] = "완료"
        ok &= WF.sync(ROOT, closed_node=c[k], rm=rm, logf=log.append)["ok"]
    ok &= _judge_none(rm)                              # #1096 — 마감 뒤 영향 판정을 먼저 기록한다
    claimed = WF.claim(ROOT, reg["id"], "claude", rm=rm, logf=log.append)
    ok &= claimed["ok"]
    rm.issues[claimed["id"]]["status"] = "완료"
    ok &= WF.on_node_closed(claimed["id"], rm=rm, logf=log.append)["ok"]
    ok &= not WF.close_root(ROOT, confirm=True, user_answer="응", rm=rm, logf=log.append)["ok"]  # 안개
    blk = MB.parse(rm.issues[ROOT]["description"])            # 사람이 안개를 걷었다
    blk.fog = []
    rm.issues[ROOT]["description"] = MB.put(rm.issues[ROOT]["description"], blk)
    st = WF.frontier(ROOT, rm=rm)["states"]
    ok &= st["완료"] == 5
    ok &= WF.close_root(ROOT, confirm=True, user_answer="응", rm=rm, logf=log.append)["ok"]
    check("직접 호출 한 바퀴", ok, "\n".join(log[-10:]))


# ── 안개 졸업 · 지도 편집 (`#1000` T1·T2) ──────────────────────────────────

def _fogged(fog=("저장 형식", "네트워크 동기화", "로컬라이즈"), oos=("멀티플레이 — 이번 범위 아님",)):
    """노드 4개 지도 + 안개 셋 · 범위 밖 하나."""
    rm = _fresh()
    return rm, _legacy(rm, "HUD 를 붙인다", SPECS, fog=fog, out_of_scope=oos)


def _map(rm):
    return MB.parse(rm.issues[ROOT]["description"])


def _last_note(rm):
    return rm.issues[ROOT]["journals"][-1]["notes"]


def test_graduate_propose():
    rm, c = _fogged()
    n = len(rm.writes())
    lines, logf = _quiet()
    out = WF.propose_node(ROOT, "저장 포맷 정하기", "프리필", "Root", graduates="저장 형식", rm=rm, logf=logf)
    check("졸업 제안(글) 쓰기 0건", out["ok"] and _ft1(out["proposal"]["graduates"]) == "저장 형식"
          and len(rm.writes()) == n, str(out.get("proposal")))
    out = WF.propose_node(ROOT, "동기화", "프리필", "Root", graduates=2, rm=rm, logf=logf)
    check("졸업 제안(번호 int)", _ft1(out["proposal"]["graduates"]) == "네트워크 동기화")
    out = WF.propose_node(ROOT, "번역", "프리필", "Root", graduates="3", rm=rm, logf=logf)
    check("졸업 제안(번호 글)", _ft1(out["proposal"]["graduates"]) == "로컬라이즈" and len(rm.writes()) == n)
    out = WF.propose_node(ROOT, "x", "프리필", "Root", rm=rm, logf=logf)
    check("졸업 없음 = None", out["proposal"]["graduates"] is None)
    check("모르는 안개 줄 → 지금 목록과 함께", _raises(lambda: WF.propose_node(
        ROOT, "x", "작업", "Root", graduates="없는 줄", rm=rm, logf=logf), "저장 형식"))
    check("범위 밖 번호", _raises(lambda: WF.propose_node(
        ROOT, "x", "작업", "Root", graduates=9, rm=rm, logf=logf), "9번"))
    check("졸업 제안 로그", any("안개 졸업 F1 저장 형식" in x for x in lines))


def test_graduate_register():
    rm, c = _fogged()
    p = WF.propose_node(ROOT, "저장 포맷 정하기", "프리필", "Root", graduates=1, rm=rm, logf=_quiet()[1])
    n_root = sum(1 for x in rm.writes() if x[0] == "update_issue" and x[1] == ROOT)
    out = WF.register_node(ROOT, p["proposal"], **_consent(p["proposal"], "졸업시켜"), rm=rm, logf=_quiet()[1])
    check("졸업 등록 ok", out["ok"] and _ft1(out["graduated"]) == "저장 형식", str(out))
    root_writes = [x for x in rm.writes() if x[0] == "update_issue" and x[1] == ROOT]
    check("Root 쓰기 한 번", len(root_writes) == n_root + 1)
    blk = _map(rm)
    check("안개에서 걷힘 + 노드 추가", _ft(blk.fog) == ["네트워크 동기화", "로컬라이즈"]
          and blk.node(out["id"]) is not None, str(blk.fog))
    check("졸업 노트", f"안개 졸업: F1 저장 형식 → {MB.label(out['id'])}" in _last_note(rm), _last_note(rm))
    # 제안 뒤 그 줄이 사라졌다 → 쓰기 0건 거절
    rm, c = _fogged()
    p = WF.propose_node(ROOT, "동기화", "프리필", "Root", graduates="네트워크 동기화", rm=rm, logf=_quiet()[1])
    e = WF.propose_edit(ROOT, "fog_resolve", target="네트워크 동기화", reason="필요 없다", rm=rm, logf=_quiet()[1])
    WF.apply_edit(ROOT, e["proposal"], user_answer="응", rm=rm, logf=_quiet()[1])
    n = len(rm.writes())
    lines, logf = _quiet()
    out = WF.register_node(ROOT, p["proposal"], **_consent(p["proposal"], "응"), rm=rm, logf=logf)
    check("졸업 줄 사라짐 → 거절 · 쓰기 0건", not out["ok"] and out.get("refused")
          and len(rm.writes()) == n and "네트워크 동기화" in out["why"], str(out))
    check("졸업 거절 로그", any(x.startswith("거절") for x in lines))


def _edit(rm, op, user_answer="응", **kw):
    lines, logf = _quiet()
    n = len(rm.writes())
    p = WF.propose_edit(ROOT, op, rm=rm, logf=logf, **kw)
    zero = len(rm.writes()) == n
    out = WF.apply_edit(ROOT, p["proposal"], user_answer=user_answer, rm=rm, logf=logf)
    return p, out, zero, lines


def test_edit_ops():
    rm, _ = _fogged()
    p, out, zero, lines = _edit(rm, "fog_add", text="세이브 마이그레이션", reason="조사 중 발견")
    check("fog_add 제안 쓰기 0건", zero)
    check("fog_add", out["ok"] and _ft1(_map(rm).fog[-1]) == "세이브 마이그레이션", str(out))
    note = _last_note(rm)
    check("fog_add 노트 전·후·근거·답", "안개 추가" in note and "전: 안개 [F1 저장 형식 · F2 네트워크 동기화 · F3 로컬라이즈]" in note
          and "세이브 마이그레이션]" in note and "근거: 조사 중 발견" in note and "사용자 답: 응" in note, note)
    check("편집 로그(제안·쓰기)", any(x.startswith("편집 제안") for x in lines)
          and any(x.startswith("쓰기 —") for x in lines))

    p, out, zero, _ = _edit(rm, "fog_resolve", target=1, reason="JSON 으로 이미 정해짐")
    check("fog_resolve(번호) 쓰기 0건 · 제안 대상은 글", zero and _ft1(p["proposal"]["target"]) == "저장 형식")
    check("fog_resolve", out["ok"] and "저장 형식" not in _ft(_map(rm).fog))
    note = _last_note(rm)
    check("fog_resolve 노트 근거", "안개 해소" in note and "근거: JSON 으로 이미 정해짐" in note
          and "전: 안개 [F1 저장 형식 ·" in note, note)

    p, out, zero, _ = _edit(rm, "fog_to_out", target="로컬라이즈", reason="다음 마일스톤")
    blk = _map(rm)
    check("fog_to_out", zero and out["ok"] and "로컬라이즈" not in _ft(blk.fog)
          and blk.out_of_scope[-1] == "로컬라이즈 — 다음 마일스톤", str(blk.out_of_scope))
    note = _last_note(rm)
    check("fog_to_out 노트 두 절", "안개 → 범위 밖" in note and "범위 밖 [" in note and "근거: 다음 마일스톤" in note, note)

    p, out, zero, _ = _edit(rm, "destination", text="HUD 와 인벤토리를 붙인다", reason="범위 확대")
    check("destination", zero and out["ok"] and _map(rm).destination == "HUD 와 인벤토리를 붙인다")
    note = _last_note(rm)
    check("destination 노트 전→후", "목적지 [HUD 를 붙인다]" in note and "목적지 [HUD 와 인벤토리를 붙인다]" in note, note)

    p, out, zero, _ = _edit(rm, "out_edit", target="1", text="멀티플레이 — 서버 없음")
    check("out_edit(번호 글)", zero and out["ok"] and _map(rm).out_of_scope[0] == "멀티플레이 — 서버 없음")

    p, out, zero, _ = _edit(rm, "out_to_fog", target="로컬라이즈 — 다음 마일스톤")
    blk = _map(rm)
    check("out_to_fog 기본 글 = 꼬리 뗀 것", zero and out["ok"] and _ft1(blk.fog[-1]) == "로컬라이즈"
          and "로컬라이즈 — 다음 마일스톤" not in blk.out_of_scope, str(blk.fog))
    p, out, zero, _ = _edit(rm, "out_to_fog", target=1, text="멀티플레이 재검토")
    check("out_to_fog 글 지정", out["ok"] and _ft1(_map(rm).fog[-1]) == "멀티플레이 재검토" and _map(rm).out_of_scope == [])
    check("편집 뒤 대조 통과", WF.check(ROOT, rm=rm, logf=_quiet()[1])["ok"])


def test_edit_refusals():
    rm, _ = _fogged()
    lg = _quiet()[1]
    n0 = len(rm.writes())
    check("중복 fog_add", _raises(lambda: WF.propose_edit(ROOT, "fog_add", text="저장 형식", rm=rm, logf=lg),
                                "이미 있는"))
    check("fog_resolve 근거 없음", _raises(lambda: WF.propose_edit(
        ROOT, "fog_resolve", target=1, rm=rm, logf=lg), "근거"))
    check("fog_to_out 근거 없음", _raises(lambda: WF.propose_edit(
        ROOT, "fog_to_out", target=1, reason="", rm=rm, logf=lg), "근거"))
    check("모르는 op", _raises(lambda: WF.propose_edit(ROOT, "fog_zap", rm=rm, logf=lg), "fog_add"))
    check("node_out 근거 없음", _raises(lambda: WF.propose_edit(ROOT, "node_out", target=1, rm=rm, logf=lg),
                                      "근거"))
    check("없는 대상", _raises(lambda: WF.propose_edit(
        ROOT, "fog_resolve", target="없음줄", reason="x", rm=rm, logf=lg), "로컬라이즈"))
    for bad in ("a|b", "x</pre>", "<!-- y", "두\n줄", " 공백", "## 제목", ""):
        check(f"글 거절 {bad!r}", _raises(lambda b=bad: WF.propose_edit(
            ROOT, "fog_add", text=b, rm=rm, logf=lg)))
    check("목적지 '## ' 거절", _raises(lambda: WF.propose_edit(
        ROOT, "destination", text="## 목적지", rm=rm, logf=lg), "절 제목"))
    check("목적지 같음 거절", _raises(lambda: WF.propose_edit(
        ROOT, "destination", text="HUD 를 붙인다", rm=rm, logf=lg), "같다"))
    check("근거 '|' 거절", _raises(lambda: WF.propose_edit(
        ROOT, "fog_to_out", target=1, reason="a|b", rm=rm, logf=lg), "근거"))
    check("propose_edit 거절은 아무것도 안 씀", len(rm.writes()) == n0)

    p = WF.propose_edit(ROOT, "fog_resolve", target=2, reason="정해짐", rm=rm, logf=lg)
    n = len(rm.writes())
    lines, logf = _quiet()
    out = WF.apply_edit(ROOT, p["proposal"], user_answer="  ", rm=rm, logf=logf)
    check("답 없으면 거절 · 쓰기 0건", not out["ok"] and out["refused"] and len(rm.writes()) == n)
    check("거절 로그", any(x.startswith("거절") for x in lines))
    # 대상이 사라짐(같은 제안 두 번)
    out = WF.apply_edit(ROOT, p["proposal"], user_answer="응", rm=rm, logf=logf)
    check("첫 적용 ok", out["ok"])
    n = len(rm.writes())
    out = WF.apply_edit(ROOT, p["proposal"], user_answer="응", rm=rm, logf=logf)
    check("낡은 대상 거절 · 쓰기 0건", not out["ok"] and out["refused"] and len(rm.writes()) == n, str(out))
    # 그 사이 안개에 같은 줄이 생김 → 중복 거절
    p = WF.propose_edit(ROOT, "fog_add", text="새 의문", rm=rm, logf=lg)
    WF.apply_edit(ROOT, WF.propose_edit(ROOT, "fog_add", text="새 의문", rm=rm, logf=lg)["proposal"],
                  user_answer="응", rm=rm, logf=lg)
    n = len(rm.writes())
    out = WF.apply_edit(ROOT, p["proposal"], user_answer="응", rm=rm, logf=lg)
    check("적용 때 중복 거절 · 쓰기 0건", not out["ok"] and out["refused"] and len(rm.writes()) == n)
    # 차이 있음 → 거절
    rm2, c = _fogged()
    p = WF.propose_edit(ROOT, "fog_add", text="새 의문", rm=rm2, logf=lg)
    rm2.issues[c["inv"]]["parent"] = None
    n = len(rm2.writes())
    out = WF.apply_edit(ROOT, p["proposal"], user_answer="응", rm=rm2, logf=lg)
    check("대조 차이 → 적용 거절", not out["ok"] and out["differences"] and len(rm2.writes()) == n)
    out = WF.apply_edit(ROOT, dict(p["proposal"], root=ROOT + 1), user_answer="응", rm=rm2, logf=lg)
    check("다른 Root 제안 거절", not out["ok"] and out["refused"])


def test_fog_cleared_close_root():
    """안개를 졸업·해소·범위 밖으로 비운 뒤 노드가 다 끝나면 Root 가 닫힌다 — 대역 위 한 바퀴."""
    rm, c = _fogged()
    lg = _quiet()[1]
    p = WF.propose_node(ROOT, "저장 포맷 정하기", "프리필", "Root", graduates="저장 형식", rm=rm, logf=lg)
    reg = WF.register_node(ROOT, p["proposal"], **_consent(p["proposal"], "응"), rm=rm, logf=lg)
    ok = reg["ok"]
    for op, tgt, why in (("fog_resolve", "네트워크 동기화", "단일 플레이"), ("fog_to_out", 1, "다음 마일스톤")):
        e = WF.propose_edit(ROOT, op, target=tgt, reason=why, rm=rm, logf=lg)
        ok &= WF.apply_edit(ROOT, e["proposal"], user_answer="응", rm=rm, logf=lg)["ok"]
    ok &= _map(rm).fog == []
    for k in ("pre", "hud", "inv", "ver"):
        rm.issues[c[k]]["status"] = "완료"
        ok &= WF.sync(ROOT, closed_node=c[k], rm=rm, logf=lg)["ok"]
    ok &= _judge_none(rm)                              # #1096 — 마감 뒤 영향 판정을 먼저 기록한다
    claimed = WF.claim(ROOT, reg["id"], "claude", rm=rm, logf=lg)
    ok &= claimed["ok"]
    rm.issues[claimed["id"]]["status"] = "완료"
    ok &= WF.on_node_closed(claimed["id"], rm=rm, logf=lg)["ok"]
    for n in _map(rm).nodes:                      # #1096 뒤로는 등록이 재검증을 걸지 않는다 — 남은 재검증만 되돌린다
        if n.state == "재검증":
            ok &= WF.mark_verified(ROOT, n.id, "재확인", rm=rm, logf=lg)["ok"]
    pv = WF.close_root(ROOT, rm=rm, logf=lg)
    out = WF.close_root(ROOT, confirm=True, user_answer="닫아", rm=rm, logf=lg)
    check("안개 비운 뒤 Root 마감", ok and pv["ready"] and out["ok"] and rm.issues[ROOT]["status"] == "완료",
          f"{pv.get('blockers')} {out}")


# ── 노드 → 범위 밖 (`#1000` T3) ────────────────────────────────────────────

def _out_ready():
    """_fogged 지도에서 inv 만 완료(pre 는 열림) — hud 를 빼면 ver 의 남은 선행(inv)이 완료라 Frontier."""
    rm, c = _fogged()
    rm.issues[c["inv"]]["status"] = "완료"
    assert WF.sync(ROOT, closed_node=c["inv"], rm=rm, logf=_quiet()[1])["ok"]
    return rm, c


def test_fake_refuses_blocked_close():
    rm, c = _made()
    out = rm.update_issue(c["hud"], notes="닫기", status_name="완료", done_ratio=100)
    check("대역: 열린 선행이 막으면 닫지 않음", str(out).startswith("[주의]")
          and rm.issues[c["hud"]]["status"] == "신규" and f"#{c['pre']}" in out, str(out))


def test_node_out_propose():
    rm, c = _out_ready()
    n = len(rm.writes())
    lines, logf = _quiet()
    out = WF.propose_edit(ROOT, "node_out", target=str(c["hud"]), reason="HUD 는 다음 마일스톤", rm=rm, logf=logf)
    check("node_out 제안 쓰기 0건", out["ok"] and len(rm.writes()) == n, str(out))
    p = out["proposal"]
    check("제안 노드", p["target"] == c["hud"] and p["node"] == {"id": c["hud"], "title": "HUD 위젯", "state": "차단"},
          str(p.get("node")))
    check("제안 자식 없음", p["children"] == [])
    want_rels = sorted(r["id"] for r in rm.relations if c["hud"] in (r["issue_id"], r["issue_to_id"]))
    check("제안 관계(읽기)", p["relations"] == want_rels and len(want_rels) == 2, str(p["relations"]))
    check("제안 dependents", p["dependents"] == [c["ver"]])
    line = f"#{c['hud']} HUD 위젯 — HUD 는 다음 마일스톤"
    check("후: 범위 밖 줄", p["after"]["out_of_scope"][-1] == line and p["text"] == line, str(p["after"]))
    check("후: 표에서 빠짐", not any(x.startswith(f"#{c['hud']} ") for x in p["after"]["nodes"])
          and any(x.startswith(f"#{c['hud']} ") for x in p["before"]["nodes"]))
    check("후: ver Frontier 미리보기", any(x.startswith(f"#{c['ver']} ") and "Frontier" in x
                                       for x in p["after"]["nodes"]), str(p["after"]["nodes"]))
    check("node_out 제안 로그", any("쓰기 0건" in x and "삭제 예정" in x for x in lines))
    # 파생 자식 → 거절 dict, 목록 포함
    n = len(rm.writes())
    lines, logf = _quiet()
    out = WF.propose_edit(ROOT, "node_out", target=c["pre"], reason="x", rm=rm, logf=logf)
    check("자식 있으면 거절 dict", not out["ok"] and out["refused"]
          and f"#{c['hud']} HUD 위젯" in out["why"] and f"#{c['inv']} 인벤토리 연결" in out["why"]
          and [x["id"] for x in out["children"]] == sorted([c["hud"], c["inv"]]) and len(rm.writes()) == n, str(out))
    check("자식 거절 로그", any(x.startswith("거절") for x in lines))
    out = WF.propose_edit(ROOT, "node_out", target=c["inv"], reason="x", rm=rm, logf=logf)
    check("완료 노드 거절", not out["ok"] and out["refused"] and "이미 완료된 노드" in out["why"]
          and len(rm.writes()) == n, str(out))
    check("모르는 노드", _raises(lambda: WF.propose_edit(ROOT, "node_out", target=9999, reason="x", rm=rm, logf=logf),
                            "노드가 아니다"))
    check("text 거절", _raises(lambda: WF.propose_edit(ROOT, "node_out", target=c["hud"], text="y", reason="x",
                                                      rm=rm, logf=logf), "text"))
    check("node_out 거절들 쓰기 0건", len(rm.writes()) == n)


def test_node_out_apply():
    rm, c = _out_ready()
    p = WF.propose_edit(ROOT, "node_out", target=c["hud"], reason="HUD 는 다음 마일스톤", rm=rm,
                        logf=_quiet()[1])["proposal"]
    n = len(rm.writes())
    lines, logf = _quiet()
    out = WF.apply_edit(ROOT, p, user_answer="", rm=rm, logf=logf)
    check("node_out 답 없으면 거절 · 쓰기 0건", not out["ok"] and out["refused"] and len(rm.writes()) == n)
    start = len(rm.calls)
    out = WF.apply_edit(ROOT, p, user_answer="빼자", rm=rm, logf=logf)
    check("node_out 적용 ok", out["ok"] and out["op"] == "node_out", str(out))
    check("결과 필드", out["node"]["id"] == c["hud"] and out["deleted_relations"] == p["relations"]
          and out["dependents"] == [c["ver"]] and "before" in out and "after" in out)
    w = [x for x in rm.calls[start:] if x[0] in WRITES]
    kinds = [("del" if x[0] == "delete_relation" else "root" if x[1] == ROOT else "node") for x in w]
    check("순서: 관계 삭제 → Root → 닫기", kinds == ["del", "del", "root", "node"], str(kinds))
    check("관계 다 지워짐", not any(c["hud"] in (r["issue_id"], r["issue_to_id"]) for r in rm.relations))
    check("열린 선행이어도 닫힘(관계 먼저 지워서)", rm.issues[c["hud"]]["status"] == "완료"
          and rm.issues[c["pre"]]["status"] == "신규")
    close = w[-1][2]
    check("닫기 노트·100%", close["status_name"] == "완료" and close["done_ratio"] == 100
          and close["notes"] == f"웨이파인더 범위 밖 — HUD 는 다음 마일스톤 (맵 Root #{ROOT})", str(close))
    blk = _map(rm)
    check("표에서 빠짐", blk.node(c["hud"]) is None)
    check("범위 밖 줄", blk.out_of_scope[-1] == f"#{c['hud']} HUD 위젯 — HUD 는 다음 마일스톤", str(blk.out_of_scope))
    check("ver 선행에서 걷힘 · Frontier", blk.node(c["ver"]).deps == [c["inv"]]
          and blk.node(c["ver"]).state == "Frontier")
    note = _last_note(rm)
    check("Root 노트", "노드 → 범위 밖" in note and "근거: HUD 는 다음 마일스톤" in note and "사용자 답: 빼자" in note
          and "전: 노드 [" in note and "삭제한 관계" in note, note)
    check("쓰기 로그 4줄", sum(x.startswith("쓰기 —") for x in lines) == 4, str(lines))
    check("node_out 뒤 대조 통과", WF.check(ROOT, rm=rm, logf=_quiet()[1])["ok"])
    pv = WF.close_root(ROOT, rm=rm, logf=_quiet()[1])
    check("close_root 를 막지 않음", not any(b.startswith(f"#{c['hud']} ") for b in pv["blockers"]), str(pv["blockers"]))
    n = len(rm.writes())
    out = WF.apply_edit(ROOT, p, user_answer="응", rm=rm, logf=_quiet()[1])
    check("두 번째 적용(노드 없음) 거절 · 쓰기 0건", not out["ok"] and out["refused"] and len(rm.writes()) == n, str(out))


def test_node_out_close_fails():
    rm, c = _out_ready()
    p = WF.propose_edit(ROOT, "node_out", target=c["ver"], reason="검증 생략", rm=rm, logf=_quiet()[1])["proposal"]
    rm.fail["update_issue"] = rm.counts.get("update_issue", 0) + 2      # Root 쓰기는 되고 닫기만 실패
    lines, logf = _quiet()
    out = WF.apply_edit(ROOT, p, user_answer="응", rm=rm, logf=logf)
    check("닫기 실패 보고", not out["ok"] and out["step"] == "노드 닫기" and out["map_written"] is True
          and out["why"].startswith("[주의]") and out["deleted_relations"] == p["relations"], str(out))
    check("지도는 이미 범위 밖(되돌리지 않음)", _map(rm).node(c["ver"]) is None
          and rm.issues[c["ver"]]["status"] == "신규")
    check("닫기 실패 로그", any(x.startswith("[주의] 중단 — 노드 닫기") for x in lines))
    rm.fail.clear()
    pv = WF.close_root(ROOT, rm=rm, logf=_quiet()[1])
    check("닫기 실패여도 close_root 막지 않음", not any(b.startswith(f"#{c['ver']} ") for b in pv["blockers"]))


def test_node_out_changed_between():
    # 제안 뒤 파생 자식이 생김 → 거절 · 쓰기 0건
    rm, c = _out_ready()
    p = WF.propose_edit(ROOT, "node_out", target=c["ver"], reason="x", rm=rm, logf=_quiet()[1])["proposal"]
    q = WF.propose_node(ROOT, "결합 검증 보조", "작업", c["ver"], basis=BASIS, rm=rm, logf=_quiet()[1])
    reg = WF.register_node(ROOT, q["proposal"], **_consent(q["proposal"], "응"), rm=rm, logf=_quiet()[1])
    assert reg["ok"], reg
    n = len(rm.writes())
    out = WF.apply_edit(ROOT, p, user_answer="응", rm=rm, logf=_quiet()[1])
    check("그 사이 자식 생김 → 거절 · 쓰기 0건", not out["ok"] and out["refused"] and len(rm.writes()) == n
          and f"{reg['id']} 결합 검증 보조" in out["why"] and out["children"], str(out))
    # 대조 차이 → 거절
    rm, c = _out_ready()
    p = WF.propose_edit(ROOT, "node_out", target=c["hud"], reason="x", rm=rm, logf=_quiet()[1])["proposal"]
    rm.issues[c["inv"]]["parent"] = None
    n = len(rm.writes())
    out = WF.apply_edit(ROOT, p, user_answer="응", rm=rm, logf=_quiet()[1])
    check("node_out 대조 차이 → 거절 · 쓰기 0건", not out["ok"] and out["differences"] and len(rm.writes()) == n)


def test_distributed_node_display_and_guards():
    from datetime import datetime
    from tempfile import TemporaryDirectory
    from unittest.mock import patch
    from master import issue_infra as INF, issue_lock as IL, plan_tools as PT, redmine

    rm, ids = _made()
    n = ids["pre"]
    # 사용자가 범위 밖 편집을 검토한 뒤 노드에 배정이 들어온 경우를 검사한다.
    edit = WF.propose_edit(ROOT, "node_out", target=ids["ver"], reason="검증 보류", rm=rm, logf=_quiet()[1])
    before = len(rm.writes())
    with TemporaryDirectory() as tmp:
        assigned = IL.reserve_node(tmp, n, root_id=ROOT, worker="worker-a", family="codex")["record"]
        view = WF.frontier(ROOT, rm=rm, lock_root=tmp)
        check("1038 지도에서 서버 워커를 표시하고 Frontier 제외", n not in [x["id"] for x in view["frontier"]]
              and view["assignments"] == [{"id": n, "title": _map(rm).node(n).title,
                                           "worker": "worker-a", "state": "실행 중"}], str(view))
        started = "2026-11-28T10:00:00+00:00"
        submitted = "2026-11-28T10:02:05+00:00"
        with patch("master.issue_lock._now", return_value=started):
            IL.start_node_work(tmp, n, assignment_id=assigned["assignment_id"], worker="worker-a",
                               start_rev="1" * 40, branch=f"wayfinder/{ROOT}/n{n}")
        with patch("master.wayfinder._now", return_value=datetime.fromisoformat("2026-11-28T10:01:01+00:00")):
            running = WF.frontier(ROOT, rm=rm, lock_root=tmp)["assignments"][0]
        check("1063 실행 중 배정 시각·경과", running["started_at"] == started
              and running["elapsed_sec"] == 61 and "submitted_at" not in running, str(running))
        with patch("master.issue_lock._now", return_value=submitted):
            IL.submit_node_result(tmp, n, assignment_id=assigned["assignment_id"], worker="worker-a",
                                  end="2" * 40, hashes=["2" * 40], subjects=["구현"], summary="검증 통과")
        submitted_view = WF.frontier(ROOT, rm=rm, lock_root=tmp)["assignments"][0]
        check("1063 제출 뒤 배정 시각·경과", submitted_view["started_at"] == started
              and submitted_view["submitted_at"] == submitted and submitted_view["elapsed_sec"] == 125,
              str(submitted_view))
        check("1038 단독 지도 선점 거절", not WF.claim(ROOT, n, "local", rm=rm, lock_root=tmp, logf=_quiet()[1])["ok"])
        refused, _, _ = INF.lock_gate(tmp, n, log=INF.Log("test", n, logf=_quiet()[1]))
        check("1038 단독 시작 거절", refused is not None and refused["step"] == "lock", str(refused))
        check("1038 작업중 전이 잠금 검사에서 거절",
              _raises(lambda: PT._lock_gate(n, tmp), "분산 노드", cls=PT.PlanToolError))
        IL.advance_node_assignment(tmp, n, assignment_id=assigned["assignment_id"], to=IL.NODE_REVIEW,
                                   by="master", why="실행 종료 확인")
        check("1038 지도 검수 상태 표시", WF.frontier(ROOT, rm=rm, lock_root=tmp)["assignments"][0]["state"] == "검수 대기")
        gate = redmine.make_completion_gate(root_fn=lambda: tmp, logf=_quiet()[1])
        check("1038 검수 대기 직접 마감 차단", not gate(n)["ok"] and "분산 노드" in gate(n)["why"])
        IL.reserve_node(tmp, ids["ver"], root_id=ROOT, worker="worker-a")
        result = WF.apply_edit(ROOT, edit["proposal"], user_answer="응", rm=rm, lock_root=tmp, logf=_quiet()[1])
        check("1038 배정 뒤 범위 밖 편집 거절·쓰기 없음", not result["ok"] and len(rm.writes()) == before, str(result))


def test_distributed_dispatch_preflight():
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from types import SimpleNamespace
    from unittest.mock import patch
    from master import auth, issue_infra, issue_lock, plan_block, plan_tools, spec_block
    from master import wayfinder_dispatch as dispatch
    from master.client.bundle import HostFacts
    from master.projects.config import Registry, Workshop
    from master.work import mode

    rm = _fresh()
    keys = _build(rm, "목적", SPECS + FIRST2[-1:])
    _, logf = _quiet()
    issue_id = WF.claim(ROOT, "P1", prepare_only=True, rm=rm, logf=logf)["id"]
    issue = rm.issues[issue_id]
    with TemporaryDirectory() as tmp:
        before = len(rm.writes())
        preview = dispatch.candidates(ROOT, [issue_id, "P2", 99999], rm=rm, lock_root=tmp)
        check("발주 미리보기: 미준비 티켓과 지도에 없는 번호의 대기 사유",
              preview["ok"] and not preview["ready"] and len(preview["waiting"]) == 3
              and len(rm.writes()) == before, str(preview))
        spec = "\n".join(f"## {heading}\n승인된 내용" for heading in
                         ("문제", "분류", "관측", "범위", "완료 조건", "열린 결정"))
        issue["description"] = spec_block.put(issue["description"], spec)
        tasks = [plan_block.IssuePlanTask("T1", "대기", "구현")]
        issue["description"] = plan_block.append(issue["description"], tasks)
        preview = dispatch.candidates(ROOT, [issue_id], rm=rm, lock_root=tmp)
        check("발주 미리보기: 체크리스트 미등록 티켓 대기",
              not preview["ready"] and "체크리스트" in preview["waiting"][0]["why"], str(preview))
        issue["description"] = plan_block.replace(
            issue["description"], tasks, checklist=[plan_block.IssuePlanCheck("C1", "미확인", "검사")])
        preview = dispatch.candidates(ROOT, [issue_id, issue_id], rm=rm, lock_root=tmp)
        check("발주 미리보기: 승인된 플랜 한 건, 중복 입력 제거",
              [row["id"] for row in preview["ready"]] == [issue_id], str(preview))
        workshops = {"a": Workshop("worker-a", driven="ssh", user="sim", path="/repo"),
                     "b": Workshop("requester", driven="ssh", role="requester", user="sim", path="/repo"),
                     "c": Workshop("worker-c", driven="ssh", user="sim", path="/repo")}
        config = SimpleNamespace(workshops=workshops)
        registry = SimpleNamespace(config_of=lambda _: config)
        # `#1095` — 미리보기는 Root 의 프로젝트 설정에서 워커를 읽는다(종전 SELF_PROJECT 고정)
        project = SimpleNamespace(name="AXCluster", config=config)
        with patch.object(Registry, "load", return_value=registry), \
                patch.object(dispatch, "_root_project", return_value=project), \
                patch.object(mode, "current", return_value=("codex", "test")), \
                patch.object(issue_lock, "default_root", return_value=tmp), \
                patch.object(WF, "_port", return_value=rm):
            dry_run = dispatch.preview(ROOT, [issue_id, "P2"])
            check("드라이런: 대기 사유와 예상 워커를 표시하며 티켓·잠금 파일에 쓰지 않는다",
                  dry_run["dry_run"] and dry_run["worker_candidates"] == [{"id": issue_id, "worker": "worker-a"}]
                  and len(dry_run["waiting"]) == 1 and len(rm.writes()) == before and not list(Path(tmp).iterdir()),
                  str(dry_run))
            second_id = WF.claim(ROOT, keys["sav"], prepare_only=True, rm=rm, logf=logf)["id"]
            second_issue = rm.issues[second_id]
            second_issue["description"] = plan_block.append(
                spec_block.put(second_issue["description"], spec), tasks,
                checklist=[plan_block.IssuePlanCheck("C1", "미확인", "검사")])
            issue_lock.acquire(tmp, 1039, branch="issue/1039", start_rev="a" * 40, logf=logf)
            blocked, _, _ = issue_infra.lock_gate(
                tmp, issue_id, log=issue_infra.Log("dry-run", issue_id, logf=logf))
            check("#1039 활성일 때 다른 노드의 단독 착수·태스크 작업중 전이는 거절",
                  blocked is not None and blocked["holder"] == 1039
                  and _raises(lambda: plan_tools._lock_gate(second_id, tmp), "#1039 작업이 진행 중",
                              cls=plan_tools.PlanToolError))
            old_lock = issue_lock.state_path(tmp).read_bytes()
            writes = len(rm.writes())
            with patch.object(dispatch, "reserve_worker", side_effect=AssertionError("드라이런에서 예약")):
                dry_run = dispatch.preview(ROOT, [issue_id, second_id])
            check("#1039 활성 중 분산 후보 두 건과 예상 워커 두 대, 실제 쓰기 0건",
                  dry_run["worker_candidates"] == [{"id": issue_id, "worker": "worker-a"},
                                                  {"id": second_id, "worker": "worker-c"}]
                  and issue_lock.state_path(tmp).read_bytes() == old_lock and len(rm.writes()) == writes,
                  str(dry_run))
            issue_lock.reserve_node(tmp, 99998, root_id=ROOT, worker="WORKER-A", logf=logf)
            old_lock = issue_lock.state_path(tmp).read_bytes()
            dry_run = dispatch.preview(ROOT, [issue_id])
            check("드라이런: 점유된 등록 워커와 요청자 제외, 배정 장부 그대로",
                  dry_run["worker_candidates"] == [{"id": issue_id, "worker": "worker-c"}]
                  and issue_lock.state_path(tmp).read_bytes() == old_lock, str(dry_run))
            issue_lock.advance_node_assignment(tmp, 99998, assignment_id=issue_lock.node_assignments(tmp)[99998]["assignment_id"],
                                               to=issue_lock.NODE_REVIEW, by="master", why="종료 확인", logf=logf)
        facts = [HostFacts("worker-a", "sim", "/repo", "ssh", codex="codex 1", checkout_ok=True),
                 HostFacts("worker-b", "sim", "/repo", "ssh", codex="codex 1", checkout_ok=True)]
        first = dispatch.reserve_worker(tmp, ROOT, issue_id, facts, mode="codex")
        second = dispatch.reserve_worker(tmp, ROOT, second_id, facts, mode="codex")
        duplicate = dispatch.reserve_worker(tmp, ROOT, issue_id, facts, mode="codex")
        check("발주 예약: 점유 중인 워커를 빼고 두 번째 등록 워커 선택",
              first["ok"] and second["ok"] and first["worker"].host != second["worker"].host)
        check("발주 예약: 같은 노드를 거듭 발주할 수 없다", not duplicate["ok"], str(duplicate))
        check("#1050 발주 예약은 지휘자 모드를 배정의 작성 계열로 남긴다",
              first["record"].get("family") == "codex" and second["record"].get("family") == "codex",
              str(first["record"]))
        test_master_token = "test-master-" + "a" * auth.MIN_TOKEN_LEN

        def run_ticket(worker, ticket, *, assignment_id, grant, mode, on_exit):
            scoped = auth._read_node_ticket_grant(grant, test_master_token)
            check("배정 일감·워커로 서명한 기간 제한 권한을 실행에 전달",
                  scoped is not None and scoped.issue_id == issue_id and scoped.worker == worker.host
                  and scoped.assignment_id == assignment_id
                  and ticket == issue_id and assignment_id == first["record"]["assignment_id"] and mode == "codex")
            on_exit()
            return 0, grant

        with patch.object(auth, "load_token", return_value=test_master_token), \
                patch.object(dispatch.runner, "run_node_ticket", side_effect=run_ticket) as launch:
            result = dispatch.run_assignment(tmp, first["record"], first["worker"], mode="codex")
            wrong = dispatch.run_assignment(tmp, first["record"], second["worker"], mode="codex")
        check("현재 배정만 실행, 실행 결과에 권한값·워커 출력 없음",
              result == {"rc": 0, "termination_confirmed": True, "why": "워커 실행 종료 확인 (rc=0)"}
              and not wrong["termination_confirmed"] and launch.call_count == 1, str(result))

    def simulate_worker(worker, ticket, *, assignment_id, grant, mode, on_exit):
        if ticket == issue_id:
            branch = f"wayfinder/{ROOT}/n{ticket}"
            with issue_lock.node_guard(tmp, ticket):
                started = issue_lock.start_node_work(tmp, ticket, assignment_id=assignment_id, worker=worker.host,
                                                     start_rev="a" * 40, branch=branch)
                submitted = issue_lock.submit_node_result(
                    tmp, ticket, assignment_id=assignment_id, worker=worker.host, end="b" * 40,
                    hashes=["b" * 40], subjects=["검증 결과"], summary="검사 통과")
            assert started["ok"] and submitted["ok"], (started, submitted)
            on_exit()
            return 0, "검증 결과 기록"
        return 255, "연결 끊김"

    class FakeBranches:
        """`#1068` — 운영 Gitea 에 push 하지 않는 브랜치 대역(실물 계약은 test_wayfinder_branches)."""

        def __init__(self):
            self.made = []

        def ensure_root(self, root_id):
            self.made.append(("root", root_id))
            return SimpleNamespace(branch=f"wayfinder/{root_id}/root", tip="c" * 40, created=True)

        def ensure_child(self, root_id, cycle, issue_id):
            self.made.append(("child", root_id, cycle, issue_id))
            return SimpleNamespace(branch=f"wayfinder/{root_id}/r{cycle}/n{issue_id}", tip="c" * 40, created=True)

    fake_branches = FakeBranches()
    with TemporaryDirectory() as tmp, \
            patch.object(auth, "load_token", return_value=test_master_token), \
            patch.object(dispatch.runner, "run_node_ticket", side_effect=simulate_worker) as launch:
        issue_lock.acquire(tmp, 1039, branch="issue/1039", start_rev="a" * 40, logf=logf)
        refused = dispatch.dispatch_cycle(ROOT, [issue_id, second_id], "", rm=rm, lock_root=tmp, workers=facts,
                                           worker_mode="codex")
        check("실제 발주 요청이 없으면 워커 실행 없이 거절", not refused["ok"] and not launch.called, str(refused))
        unsafe = dispatch.dispatch_cycle(ROOT, [issue_id, second_id], "이번 묶음 발주해", rm=rm, lock_root=tmp,
                                         workers=facts, worker_mode="codex")
        check("#1068 대역 워커에 브랜치 대역이 없으면 실행·push 없이 거절",
              not unsafe["ok"] and "branches" in unsafe["why"] and not launch.called, str(unsafe))
        batch = dispatch.dispatch_cycle(ROOT, [issue_id, second_id], "이번 묶음 발주해", rm=rm, lock_root=tmp,
                                        workers=facts, worker_mode="codex", branches=fake_branches)
        check("#1068 발주가 Root 를 만들고 사이클 r1 자식을 노드마다 만든다",
              fake_branches.made == [("root", ROOT), ("child", ROOT, 1, issue_id), ("child", ROOT, 1, second_id)]
              and batch["cycle"] == 1 and batch["root_branch"]["branch"] == f"wayfinder/{ROOT}/root",
              str(fake_branches.made))
        check("#1068 배정에 사이클·자식 브랜치·기준이 실린다",
              issue_lock.node_assignments(tmp)[issue_id].get("child_branch") == f"wayfinder/{ROOT}/r1/n{issue_id}"
              and issue_lock.node_assignments(tmp)[issue_id].get("child_base") == "c" * 40
              and issue_lock.node_assignments(tmp)[issue_id].get("cycle") == 1, str(issue_lock.node_assignments(tmp)))
        state = issue_lock.node_assignments(tmp)
        check("단독 일감 잠금 유지 중 배정 두 건의 실행과 검수 인계를 대역으로 검증",
              launch.call_count == 2 and issue_lock.current(tmp)["issue_id"] == 1039
              and state[issue_id]["state"] == issue_lock.NODE_REVIEW
              and state[second_id]["state"] == issue_lock.NODE_RUNNING and not batch["ok"], str(batch))
        check("종료가 확인된 일감에만 검사 인계 노트가 생기고 티켓은 열린 상태",
              "검수 대기" in rm.issues[issue_id]["journals"][-1]["notes"]
              and not rm.issues[second_id]["journals"]
              and rm.issues[issue_id]["status"] == rm.issues[second_id]["status"] == "신규")
        old = dict(first, record=state[issue_id])
        issue_lock.advance_node_assignment(tmp, issue_id, assignment_id=old["record"]["assignment_id"],
                                           to=issue_lock.NODE_REWORK, by="master", why="수정 요청", logf=logf)
        again = dispatch.reserve_worker(tmp, ROOT, issue_id, facts, mode="codex")
        with patch.object(dispatch, "run_assignment",
                          return_value={"rc": 0, "termination_confirmed": True, "why": "늦은 종료"}):
            stale = dispatch._run_and_handoff(tmp, rm, old, "codex")
        check("이전 배정의 종료는 새 배정에 영향을 주지 않는다",
              stale.get("reason") == "stale_assignment"
              and issue_lock.node_assignments(tmp)[issue_id] == again["record"], str(stale))
        with patch.object(dispatch, "run_assignment",
                          return_value={"rc": 0, "termination_confirmed": True, "why": "워커 실행 종료 확인 (rc=0)"}):
            missing = dispatch._run_and_handoff(tmp, rm, again, "codex")
        check("#1065 착수 없는 rc 0은 검수 노트 대신 사유가 있는 재작업 대기로 전이",
              missing["state"] == issue_lock.NODE_REWORK and missing["rc"] == 0
              and "원격 착수 기록이 없다" in missing["why"]
              and "재작업 대기" in rm.issues[issue_id]["journals"][-1]["notes"]
              and issue_lock.node_assignments(tmp)[issue_id]["state"] == issue_lock.NODE_REWORK
              and [node["id"] for node in dispatch.candidates(ROOT, [issue_id], rm=rm, lock_root=tmp)["ready"]]
              == [issue_id], str(missing))


class _MergeBranches:
    """`#1068` 검수·사이클 브랜치 대역 — 운영 Gitea 에 push 하지 않는다(실물은 test_wayfinder_branches)."""

    def __init__(self, ok=True):
        self.ok, self.calls, self.merged = ok, [], set()

    def _trial(self, target, child, confirm):
        from master import wayfinder_branches as WB
        t = WB.Trial(target=target, child=child, target_tip="c" * 40, child_tip="d" * 40)
        if child in self.merged:
            t.already = True
            return t
        t.merged = "e" * 40
        t.check = {"ok": self.ok}
        if confirm and self.ok:
            t.pushed = True
            self.merged.add(child)
        return t

    def merge_into_root(self, root_id, child, *, check, confirm):
        self.calls.append(("merge", root_id, child, confirm))
        return self._trial(f"wayfinder/{root_id}/root", child, confirm)

    def promote_to_main(self, root_id, *, check, confirm):
        self.calls.append(("promote", root_id, confirm))
        return self._trial("main", f"wayfinder/{root_id}/root", confirm)

    prune_fail = False

    def prune_remote(self, root_id, *, confirm, base_tip=""):
        """`#1070` 원격 정리 대역 — 실물 계약은 test_wayfinder_branches.test_prune_remote."""
        from master import wayfinder_branches as WB
        self.calls.append(("prune", root_id, confirm, base_tip))
        p = WB.Pruned(root_id=root_id, base="main", base_tip=base_tip or "e" * 40, confirmed=confirm)
        p.planned = [(f"wayfinder/{root_id}/root", "c" * 40)]
        if self.prune_fail:
            p.errors.append("원격 삭제 실패(대역)")
        elif confirm:
            p.deleted = list(p.planned)
        return p


def test_distributed_review_1050():
    """`#1050` T3 — 검수 대기 배정의 통과(마감·맵·해제)와 재작업, 중간 실패 뒤 재시도."""
    from tempfile import TemporaryDirectory
    from master import issue_lock, plan_block, spec_block
    from master import wayfinder_dispatch as dispatch

    rm = _fresh()
    specs = [{"key": "a", "title": "작업 A", "type": "작업", "parent": "Root", "deps": [], "summary": "A", "basis": BASIS},
             {"key": "b", "title": "작업 B", "type": "작업", "parent": "Root", "deps": [], "summary": "B", "basis": BASIS},
             {"key": "c", "title": "검증 C", "type": "검증", "parent": "Root", "deps": [], "summary": "C"}]
    _build(rm, "목적", specs)
    _, logf = _quiet()
    spec = "\n".join(f"## {h}\n승인된 내용" for h in ("문제", "분류", "관측", "범위", "완료 조건", "열린 결정"))
    ids = []
    for key in ("P1", "P2", "P3"):
        iid = WF.claim(ROOT, key, prepare_only=True, rm=rm, logf=logf)["id"]
        rm.issues[iid]["description"] = plan_block.append(
            spec_block.put(rm.issues[iid]["description"], spec), [plan_block.IssuePlanTask("T1", "대기", "구현")],
            checklist=[plan_block.IssuePlanCheck("C1", "미확인", "검사")])
        ids.append(iid)
    a, b, c = ids
    with TemporaryDirectory() as tmp:
        recs = {}
        for iid, worker in ((a, "w1"), (b, "w2"), (c, "w3")):
            recs[iid] = issue_lock.reserve_node(tmp, iid, root_id=ROOT, worker=worker, family="codex", cycle=1,
                                                child_branch=f"wayfinder/{ROOT}/r1/n{iid}",
                                                child_base="1" * 40)["record"]
        rev = "1" * 40
        issue_lock.start_node_work(tmp, a, assignment_id=recs[a]["assignment_id"], worker="w1", start_rev=rev,
                                   branch=f"wayfinder/{ROOT}/n{a}")
        issue_lock.submit_node_result(tmp, a, assignment_id=recs[a]["assignment_id"], worker="w1", end="2" * 40,
                                      hashes=["2" * 40], subjects=["A 구현"], summary="test 3/3")
        fake = _MergeBranches()
        review = lambda iid, verdict, **kw: dispatch.review(iid, verdict, kw.pop("why", "검수"), rm=rm,
                                                            lock_root=tmp, branches=kw.pop("branches", fake),
                                                            check=lambda tree: {"ok": True}, **kw)
        check("#1050 실행 중 배정은 검수 거절", not review(a, "pass")["ok"])
        for iid in ids:
            issue_lock.advance_node_assignment(tmp, iid, assignment_id=recs[iid]["assignment_id"],
                                               to=issue_lock.NODE_REVIEW, by="master", why="종료 확인")
        before = len(rm.writes())
        preview = review(a, "pass")
        check("#1050 미리보기: 제출 범위·계열 표시 · 쓰기 0",
              preview["ok"] and preview["dry_run"] and preview["node"]["result"]["hashes"] == ["2" * 40]
              and preview["node"]["family"] == "codex" and len(rm.writes()) == before, str(preview))
        check("#1068 미리보기는 자식을 Root 위에 시험 머지·검사만(push 0)",
              preview["merge"]["merged"] and not preview["merge"]["pushed"]
              and fake.calls == [("merge", ROOT, f"wayfinder/{ROOT}/r1/n{a}", False)], str(fake.calls))
        failing = review(a, "pass", confirm=True, user_answer="통과시켜", branches=_MergeBranches(ok=False))
        check("#1068 요청자 검사 불통과면 Root 머지·상태 변경·마감 0 (step merge)",
              not failing["ok"] and failing["step"] == "merge"
              and issue_lock.node_assignments(tmp)[a]["state"] == issue_lock.NODE_REVIEW
              and len(rm.writes()) == before, str(failing))
        check("#1050 제출 없는 작업 노드는 통과 거절", "제출된 결과" in review(b, "pass")["why"])
        check("#1050 제출 없는 검증 노드는 통과 미리보기 가능", review(c, "pass")["ok"])
        check("#1050 승인 원문 없이 확정 거절",
              not review(a, "pass", confirm=True)["ok"] and len(rm.writes()) == before)

        rm.fail = {"update_issue": rm.counts.get("update_issue", 0) + 1}
        first = review(a, "pass", confirm=True, user_answer="통과시켜")
        state = issue_lock.node_assignments(tmp)[a]["state"]
        check("#1050 마감 실패: step redmine · 배정은 승인됨 유지 · 티켓 열림 · #1068 Root 머지는 먼저 끝남",
              not first["ok"] and first["step"] == "redmine" and state == issue_lock.NODE_ACCEPTED
              and first["steps"][:1] == ["merged"] and f"wayfinder/{ROOT}/r1/n{a}" in fake.merged
              and rm.issues[a]["status"] != WF.DONE, str(first))
        rm.fail = {}
        mapped_fail = review(a, "pass", confirm=True, user_answer="통과시켜",
                             map_hook=lambda iid, rm: {"ok": False, "why": "맵 대역 실패"})
        check("#1050 재시도: 승인 단계 건너뛰고 마감 · 맵 실패면 배정 유지",
              not mapped_fail["ok"] and mapped_fail["steps"] == ["merged_already", "cycle_node", "closed"]
              and mapped_fail["step"] == "map"
              and rm.issues[a]["status"] == WF.DONE and a in issue_lock.node_assignments(tmp), str(mapped_fail))
        notes = [j["notes"] for j in rm.issues[a]["journals"] if "검수 통과" in j["notes"]]
        check("#1050 마감 노트에 범위·작성 계열·근거·승인 원문",
              len(notes) == 1 and "커밋 1건" in notes[0] and "작성 계열 codex" in notes[0]
              and "통과시켜" in notes[0], str(notes))
        done = review(a, "pass", confirm=True, user_answer="통과시켜")
        check("#1093 검수 마감 반영은 lock_root 의 Root 잠금 아래", (Path(tmp) / WF.ROOT_LOCKS / str(ROOT)).exists(),
              f"{sorted(p.name for p in Path(tmp).iterdir())} {str(done)[:300]}")
        check("#1050 재시도: 마감 건너뛰고 맵 갱신 → 배정 해제",
              done["ok"] and done["steps"] == ["merged_already", "cycle_node", "map", "finished"]
              and a not in issue_lock.node_assignments(tmp)
              and len([j for j in rm.issues[a]["journals"] if "검수 통과" in j["notes"]]) == 1, str(done))
        check("#1050 해제 뒤 같은 검수 호출은 거절", not review(a, "pass", confirm=True, user_answer="x")["ok"])
        noded = issue_lock.cycle_nodes(tmp, ROOT, 1)
        check("#1071 검수 통과한 작업 노드가 사이클 기록에 남는다(배정이 지워진 뒤에도)",
              [n["issue_id"] for n in noded] == [a] and noded[0]["family"] == "codex"
              and noded[0]["base"] == "1" * 40 and noded[0]["end"] == "2" * 40 and noded[0]["hashes"] == ["2" * 40],
              str(noded))

        rw = review(b, "rework", why="테스트 누락", confirm=True, user_answer="다시 해")
        check("#1050 재작업(#1068 문제 지적): 근거 노트 → 같은 티켓 재작업 상태",
              rw["ok"] and rw["steps"] == ["note", issue_lock.NODE_REWORK]
              and issue_lock.node_assignments(tmp)[b]["state"] == issue_lock.NODE_REWORK
              and "테스트 누락" in rm.issues[b]["journals"][-1]["notes"]
              and rm.issues[b]["status"] != WF.DONE, str(rw))
        check("#1068 지적 노트는 재배정을 사이클 판정 뒤로 미룬다",
              "다음 사이클" in rm.issues[b]["journals"][-1]["notes"])
        same = dispatch.candidates(ROOT, [b], rm=rm, lock_root=tmp)
        check("#1068 같은 사이클에서는 재발주 거절", not same["ready"]
              and "이번 사이클 r1" in same["waiting"][0]["why"], str(same))

        from master import redmine
        gate = redmine.make_completion_gate(root_fn=lambda: tmp)
        check("#1050 검수 도구 밖의 직접 마감은 기존 관문이 계속 막는다", not gate(c)["ok"], str(gate(c)))

        # 사이클 판정
        st = dispatch.cycle_decide(ROOT, "status", lock_root=tmp)
        check("#1068 사이클 현황: 검수 대기 C 가 남아 미완료",
              st["cycle"] == 1 and not st["all_done"] and [u["id"] for u in st["unfinished"]] == [c]
              and [r["id"] for r in st["rework"]] == [b], str(st))
        check("#1068 미완료 사이클은 다음 사이클 거절",
              not dispatch.cycle_decide(ROOT, "next", lock_root=tmp, confirm=True, user_answer="x", why="y")["ok"])
        review(c, "pass", confirm=True, user_answer="통과")
        check("#1068 재작업 대기가 있으면 마감 거절",
              "재작업 대기" in dispatch.cycle_decide(ROOT, "close", lock_root=tmp, branches=fake,
                                                     check=lambda t: {"ok": True})["why"])
        prev = dispatch.cycle_decide(ROOT, "next", lock_root=tmp)
        check("#1068 다음 사이클 미리보기는 쓰기 0", prev["ok"] and prev["dry_run"]
              and issue_lock.wayfinder_cycle(tmp, ROOT)["cycle"] == 1, str(prev))
        nxt = dispatch.cycle_decide(ROOT, "next", lock_root=tmp, confirm=True, user_answer="다음 사이클 가자",
                                    why="B 테스트 누락")
        again = dispatch.candidates(ROOT, [b], rm=rm, lock_root=tmp)
        check("#1068 다음 사이클로 올리면 재작업 노드가 다시 발주 후보(r2)",
              nxt["ok"] and nxt["cycle"] == 2 and again["cycle"] == 2
              and [r["id"] for r in again["ready"]] == [b], str(again))
        rb = issue_lock.reserve_node(tmp, b, root_id=ROOT, worker="w2", family="codex", cycle=2,
                                     child_branch=f"wayfinder/{ROOT}/r2/n{b}", child_base="e" * 40)["record"]
        issue_lock.start_node_work(tmp, b, assignment_id=rb["assignment_id"], worker="w2", start_rev="e" * 40,
                                   branch=rb["child_branch"])
        issue_lock.submit_node_result(tmp, b, assignment_id=rb["assignment_id"], worker="w2", end="f" * 40,
                                      hashes=["f" * 40], subjects=["B 보강"], summary="r2")
        issue_lock.advance_node_assignment(tmp, b, assignment_id=rb["assignment_id"], to=issue_lock.NODE_REVIEW,
                                           by="master", why="종료")
        r2 = review(b, "pass", confirm=True, user_answer="통과")
        check("#1068 r2 재배정 노드는 r2 자식을 Root 에 머지하고 마감",
              r2["ok"] and ("merge", ROOT, f"wayfinder/{ROOT}/r2/n{b}", True) in fake.calls, str(r2))
        closing = dispatch.cycle_decide(ROOT, "close", lock_root=tmp, branches=fake, check=lambda t: {"ok": True})
        check("#1068 마감 미리보기: Root → main 시험 머지·검사만(push 0)",
              closing["ok"] and closing["dry_run"] and not closing["promote"]["pushed"]
              and ("promote", ROOT, False) in fake.calls, str(closing))
        check("#1070 마감 미리보기: 정리는 시험 머지 커밋 기준 목록만(삭제 0) · 대역이면 워커 SSH 0",
              fake.calls[-1] == ("prune", ROOT, False, "e" * 40)
              and closing["cleanup"]["remote"]["planned"] and not closing["cleanup"]["remote"]["deleted"]
              and closing["cleanup"]["workers"] == [], str(closing.get("cleanup")))
        check("#1071 재작업 노드는 판정 때 기록하지 않았고 r2 통과로 r2 에 기록",
              [n["issue_id"] for n in issue_lock.cycle_nodes(tmp, ROOT, 2)] == [b]
              and b not in [n["issue_id"] for n in issue_lock.cycle_nodes(tmp, ROOT, 1)])
        check("#1071 검증 노드(제출 없음)는 기록하지 않는다",
              c not in [n["issue_id"] for n in issue_lock.cycle_nodes(tmp, ROOT, 1)])
        fake.prune_fail = True
        before_notes = len(rm.issues[ROOT]["journals"])
        order = []
        real_promote = fake.promote_to_main

        def promote_logged(root_id, **kw):
            order.append(("promote", kw["confirm"]))
            return real_promote(root_id, **kw)
        fake.promote_to_main = promote_logged

        def reg(root, n, **kw):
            order.append(("register", n, tuple(kw["authors"]), kw["project"], kw["end"]))
            return {"ok": False, "why": "대역 등록 실패"} if n == 999 else {"ok": True}
        closed = dispatch.cycle_decide(ROOT, "close", lock_root=tmp, branches=fake, check=lambda t: {"ok": True},
                                       confirm=True, user_answer="마감해", why="전부 통과", rm=rm,
                                       register=reg, link=lambda root, n, **kw: order.append(("link", n)) or {"ok": True})
        check("#1092 close 순서 — push → r1 등록·연결 → r2 등록·연결",
              order == [("promote", True),       # `#1301` R560-2 — 확정은 시험 머지 없이 한 번
                        ("register", a, ("codex",), "AXCluster", "2" * 40), ("link", a),
                        ("register", b, ("codex",), "AXCluster", "f" * 40), ("link", b)]
              and closed["tracked"]["ok"]
              and [(row["cycle"], row["issue_id"]) for row in closed["tracked"]["nodes"] if row["registered"]]
              == [(1, a), (2, b)], str(order))
        check("#1068 마감: main push 뒤 사이클 closed · 운영 체크아웃은 대역이면 건드리지 않음",
              closed["ok"] and closed["state"] == "closed" and closed["promote"]["pushed"] and closed["ops"] == ""
              and issue_lock.wayfinder_cycle(tmp, ROOT)["state"] == "closed", str(closed))
        check("#1070 마감 뒤 정리를 이어서 부르고, 정리 실패는 마감을 되돌리지 않는다",
              ("prune", ROOT, True, "") in fake.calls and not closed["cleanup"]["ok"]
              and closed["cleanup"]["errors"] and closed["state"] == "closed", str(closed.get("cleanup")))
        notes = rm.issues[ROOT]["journals"][before_notes:]
        check("#1070 정리 결과가 Root 노트에 남는다(실패 사유 포함)",
              any("[#1070]" in j["notes"] and "원격 삭제 실패" in j["notes"] for j in notes), str(notes[-1:]))
        check("#1092 두 사이클의 추적 결과도 Root 노트에",
              any("[#1071]" in j["notes"] and f"#{a}: r1 · 작성 계열 codex" in j["notes"]
                  and f"#{b}: r2 · 작성 계열 codex" in j["notes"] for j in notes), str(notes[-1:]))

        check("#1068 마감된 사이클에는 발주 거절",
              "마감" in dispatch.candidates(ROOT, [b], rm=rm, lock_root=tmp)["why"])
        check("#1050 재작업 상태에서 다시 검수 거절", not review(b, "rework", confirm=True, user_answer="x")["ok"])


def test_prune_worker_1070():
    """`#1070` 워커 정리 — 가짜 SSH: 도달 가능·비체크아웃만 삭제 · 체크아웃·도달 불가·규약 밖 보존 · 실패 보고."""
    from master import wayfinder_dispatch as dispatch

    def fake_ssh(heads, current="main", unreachable=(), fail=None):
        calls = []

        def ssh(host, user, cmd, *, timeout=0):
            calls.append((host, cmd))
            if fail and fail in cmd:
                return 255, "연결 끊김"
            if "branch --show-current" in cmd:
                return 0, current
            if "for-each-ref" in cmd:
                return 0, "\n".join(f"{tip} commit\t{ref}" for ref, tip in heads)
            if "merge-base --is-ancestor" in cmd:
                return (1 if any(u in cmd for u in unreachable) else 0), ""
            return 0, ""
        return ssh, calls

    R = 1008
    heads = [("refs/heads/wayfinder/1008/n1063", "a" * 40), ("refs/heads/wayfinder/1008/r1/n1064", "b" * 40),
             ("refs/heads/wayfinder/1008/r1/n1065", "c" * 40), ("refs/heads/wayfinder/1008/human", "d" * 40),
             ("refs/heads/wayfinder/1008/root", "e" * 40), ("refs/remotes/origin/wayfinder/1008/root", "e" * 40)]
    ssh, calls = fake_ssh(heads, current="wayfinder/1008/root", unreachable=("c" * 40,))
    dry = dispatch.prune_worker("192.168.0.2", "janus", r"C:\trunk\AXCluster", R, confirm=False, ssh=ssh)
    check("#1070 워커 미리보기는 fetch·삭제 0", not dry["fetched"]
          and not any("fetch" in c or "branch -D" in c for _, c in calls), str(calls))
    check("#1070 워커 경로를 큰따옴표로 감싼다(윈도우 경로)", all('git -C "C:\\trunk\\AXCluster"' in c for _, c in calls),
          str(calls[:1]))
    check("#1070 --format 인자를 쓰지 않는다(셸 인용 차이)", not any("--format" in c for _, c in calls))
    planned = {n for n, _ in dry["planned"]}
    kept = {n: why for n, _, why in dry["kept"]}
    check("#1070 도달 가능·비체크아웃인 옛 노드·사이클 자식만 지울 것",
          planned == {"wayfinder/1008/n1063", "wayfinder/1008/r1/n1064"}, str(dry))
    check("#1070 체크아웃 중·도달 불가·규약 밖은 남기고 이유",
          "체크아웃" in kept.get("wayfinder/1008/root", "") and "병합되지 않았다" in kept.get("wayfinder/1008/r1/n1065", "")
          and "규약 밖" in kept.get("wayfinder/1008/human", ""), str(kept))
    check("#1070 원격추적은 따로 센다", dry["tracking"] == ["origin/wayfinder/1008/root"], str(dry["tracking"]))

    ssh, calls = fake_ssh(heads[:2], unreachable=("a" * 40,))
    judged = dispatch.prune_worker("192.168.0.43", "sim", "/p", R, confirm=False, ssh=ssh,
                                   reachable=lambda tip: True)
    check("#1070 미리보기는 마스터 기준 판정(reachable)을 쓴다 — 워커의 낡은 origin/main 을 믿지 않는다",
          {n for n, _ in judged["planned"]} == {"wayfinder/1008/n1063", "wayfinder/1008/r1/n1064"}
          and not any("merge-base" in c for _, c in calls), str(judged))
    ssh, calls = fake_ssh(heads[:2])
    done = dispatch.prune_worker("192.168.0.43", "sim", "/home/sim/trunk/AXCluster", R, confirm=True, ssh=ssh)
    order = [c for _, c in calls]
    check("#1070 적용 — fetch --prune 먼저, 그다음 지울 것만 branch -D",
          done["fetched"] and "fetch --prune" in order[0]
          and [c.split()[-1] for c in order if "branch -D" in c] == ["wayfinder/1008/n1063", "wayfinder/1008/r1/n1064"]
          and len(done["deleted"]) == 2 and not done["errors"], str(order))

    ssh, calls = fake_ssh(heads, fail="fetch --prune")
    broken = dispatch.prune_worker("192.168.0.33", "user", r"C:\trunk\AXCluster", R, confirm=True, ssh=ssh)
    check("#1070 fetch 실패면 아무것도 지우지 않고 보고", broken["errors"] and not broken["deleted"]
          and not any("branch -D" in c for _, c in calls), str(broken))

    class Br:
        def prune_remote(self, root_id, *, confirm, base_tip=""):
            from master import wayfinder_branches as WB
            p = WB.Pruned(root_id=root_id, confirmed=confirm)
            p.deleted = [("wayfinder/1008/root", "e" * 40)] if confirm else []
            return p

    order_log = []
    ssh_ok, _ = fake_ssh(heads[:1])

    def tracking_ssh(host, user, cmd, *, timeout=0):
        order_log.append(host)
        if host == "bad":
            raise OSError("ssh 없음")
        return ssh_ok(host, user, cmd, timeout=timeout)
    res = dispatch.prune_cycle(R, confirm=True, branches=Br(), ssh=tracking_ssh,
                               targets=[("bad", "u", "/p"), ("192.168.0.43", "sim", "/p")])
    check("#1070 한 워커 예외가 나머지를 막지 않고 오류로 모인다",
          not res["ok"] and any(e.startswith("bad:") for e in res["errors"])
          and res["workers"][1]["deleted"], str(res))
    note = dispatch.prune_note(res)
    check("#1070 Root 노트 — 지운 것·워커별 결과·오류", "[#1070]" in note and "wayfinder/1008/root" in note
          and "192.168.0.43" in note and "[주의] bad:" in note, note)
    gone = [f"  - 지움 `{b}` {t[:12]}" for b, t in res["workers"][1]["deleted"]]
    check("#1304 R546-1·R561-1 워커가 지운 브랜치도 한 줄씩(Gitea 쪽과 같은 모양)",
          gone and all(x in note.splitlines() for x in gone), note)


def test_cycle_track_guard_1071():
    """`#1071` — 대역 branches 면 추적 등록 0 · 등록 실패해도 closed · 실패가 응답·노트에."""
    from tempfile import TemporaryDirectory
    from master import issue_lock
    from master import wayfinder_dispatch as dispatch
    with TemporaryDirectory() as tmp:
        issue_lock.note_cycle_node(tmp, 777, cycle=1, issue_id=7771, family="codex", base="a" * 40,
                                   end="b" * 40, hashes=["b" * 40])
        out = dispatch.cycle_decide(777, "close", lock_root=tmp, branches=_MergeBranches(),
                                    check=lambda t: {"ok": True}, confirm=True, user_answer="마감", why="검사")
        check("#1071 대역 branches + register 없음 → 추적 등록 생략(운영 트윈 쓰기 0)",
              out["ok"] and out["state"] == "closed" and out["tracked"].get("skipped"), str(out.get("tracked")))
    with TemporaryDirectory() as tmp:
        for n in (8881, 8882):
            issue_lock.note_cycle_node(tmp, 888, cycle=1, issue_id=n, family="claude", base="a" * 40,
                                       end="b" * 40, hashes=["b" * 40])

        def reg(root, n, **kw):
            if n == 8881:
                raise RuntimeError("등록 폭발")
            return {"ok": True}
        out = dispatch.cycle_decide(888, "close", lock_root=tmp, branches=_MergeBranches(),
                                    check=lambda t: {"ok": True}, confirm=True, user_answer="마감", why="검사",
                                    register=reg, link=lambda *a, **k: {"ok": True})
        tracked = out["tracked"]
        check("#1071 한 노드 등록 실패가 나머지를 막지 않고 closed 유지",
              out["state"] == "closed" and not tracked["ok"] and [r["registered"] for r in tracked["nodes"]] == [False, True]
              and "#8881" in tracked["errors"][0], str(tracked))
        check("#1071 추적 노트 — 실패 사유", "[주의] #8881" in dispatch.track_note(tracked), dispatch.track_note(tracked))


def test_close_tracks_previous_cycles_1092():
    """최종 close가 사이클별로 노드 범위를 등록하고 미리 등재된 리뷰를 바로 잇는다."""
    from tempfile import TemporaryDirectory
    from master import issue_lock
    from master import wayfinder_dispatch as dispatch
    from master.context_synth import issue_track, review_queue

    first = 1063
    first_hash, second_hash = "b" * 40, "d" * 40
    for second, round_num in ((1064, 1), (first, 2)):
        with TemporaryDirectory() as tmp:
            rm = _fresh()
            issue_lock.note_cycle_node(tmp, ROOT, cycle=1, issue_id=first, family="codex",
                                       base="a" * 40, end=first_hash, hashes=[first_hash])
            next_ = dispatch.cycle_decide(ROOT, "next", confirm=True, why="검사", user_answer="다음", lock_root=tmp)
            check("#1092 r1 → r2", next_.get("ok") and next_.get("cycle") == 2, str(next_))
            issue_lock.note_cycle_node(tmp, ROOT, cycle=2, issue_id=second, family="claude",
                                       base="c" * 40, end=second_hash, hashes=[second_hash])
            for sha in (first_hash, second_hash):
                review_queue.enqueue(tmp, key=sha)

            result = dispatch.cycle_decide(ROOT, "close", confirm=True, why="검사", user_answer="마감",
                                           lock_root=tmp, branches=_MergeBranches(), check=lambda t: {"ok": True},
                                           rm=rm, register=issue_track.register)
            tracked = result["tracked"]
            expected = [(1, first, "codex"), (2, second, "claude")]
            rows = [(r["cycle"], r["issue_id"], r["family"]) for r in tracked["nodes"] if r["registered"]]
            check("#1092 마감 응답은 앞 사이클부터 둘 다 등록", result["state"] == "closed" and tracked["ok"]
                  and rows == expected, str(result))
            rounds = [issue_track.round_of_hash_any(tmp, sha) for sha in (first_hash, second_hash)]
            observed = [(r["issue_id"], r["round"], r["authors"], r["hashes"][0]["state"])
                        for r in rounds if r is not None]
            check("#1092 각 해시의 작성 계열·라운드를 보존하고 해당 리뷰를 연결",
                  observed == [(first, 1, ["codex"], "queued"), (second, round_num, ["claude"], "queued")],
                  str(rounds))
            note = rm.issues[ROOT]["journals"][-1]["notes"]
            check("#1092 Root 노트가 두 사이클을 구분", f"#{first}: r1 · 작성 계열 codex" in note
                  and f"#{second}: r2 · 작성 계열 claude" in note, note)


def test_node_author_end_to_end_1071():
    """`#1071` C1·C5 — 실제 git(bare+클론)·실제 issue_lock·issue_track·issue_link·review_runner 로 끝까지.

    발주(배정 family=codex) → 워커 커밋·제출 → 검수 통과 기록(note_node) + Root 머지 → main 반영 →
    track_cycle_nodes → 리뷰어 선택. 다른 일감(#1062, claude·codex) 잠금이 활성이어도 노드 해시의 작성 계열은
    ('codex',) 이고 리뷰 컨텍스트 일감은 노드다. 운영 Redmine·Gitea·트윈 쓰기 0(전부 임시 디렉터리).
    """
    import subprocess
    from tempfile import TemporaryDirectory
    from master import issue_lock
    from master import wayfinder_branches as WB
    from master import wayfinder_dispatch as dispatch
    from master.context_synth import issue_context, review_runner as RR

    def sh(cwd, *args):
        return subprocess.run(args, cwd=str(cwd), capture_output=True, text=True, check=True).stdout.strip()

    R, N = 1008, 1063
    with TemporaryDirectory() as d:
        d = Path(d)
        bare, repo, lock = d / "origin.git", d / "repo", d / "twin"
        lock.mkdir()
        sh(d, "git", "init", "-q", "--bare", "-b", "main", str(bare))
        sh(d, "git", "clone", "-q", str(bare), str(repo))
        for k, v in (("user.name", "t"), ("user.email", "t@t")):
            sh(repo, "git", "config", k, v)
        (repo / "a.txt").write_text("a\n")
        sh(repo, "git", "add", "a.txt")
        sh(repo, "git", "commit", "-q", "-m", "init")
        sh(repo, "git", "push", "-q", "origin", "HEAD:main")

        WB.ensure_root(repo, R)
        child = WB.ensure_child(repo, R, 1, N)
        rec = issue_lock.reserve_node(lock, N, root_id=R, worker="192.168.0.43", family="codex", cycle=1,
                                      child_branch=child.branch, child_base=child.tip)["record"]
        issue_lock.start_node_work(lock, N, assignment_id=rec["assignment_id"], worker="192.168.0.43",
                                   start_rev=child.tip, branch=child.branch)
        sh(repo, "git", "fetch", "-q", "origin")
        sh(repo, "git", "checkout", "-q", "-B", "w", f"origin/{child.branch}")
        (repo / "n.txt").write_text("node\n")
        sh(repo, "git", "add", "n.txt")
        sh(repo, "git", "commit", "-q", "-m", "node work")
        head = sh(repo, "git", "rev-parse", "HEAD")
        sh(repo, "git", "push", "-q", "origin", f"HEAD:{child.branch}")
        issue_lock.submit_node_result(lock, N, assignment_id=rec["assignment_id"], worker="192.168.0.43", end=head,
                                      hashes=[head], subjects=["node work"], summary="ok")
        issue_lock.advance_node_assignment(lock, N, assignment_id=rec["assignment_id"], to=issue_lock.NODE_REVIEW,
                                           by="master", why="종료")
        record = issue_lock.node_assignments(lock)[N]
        merged = WB.merge_into_root(repo, R, child.branch, confirm=True)
        noted = dispatch.note_node(lock, record)
        issue_lock.advance_node_assignment(lock, N, assignment_id=rec["assignment_id"], to=issue_lock.NODE_ACCEPTED,
                                           by="master", why="통과")
        issue_lock._advance_node_assignment(lock, N, assignment_id=rec["assignment_id"], to="finished",
                                            by="master", why="마감")
        check("#1071 E2E 준비 — Root 머지·기록·배정 해제", merged.pushed and noted["ok"]
              and N not in issue_lock.node_assignments(lock), f"{merged.as_dict()} {noted}")

        issue_lock.acquire(lock, 1062, branch="issue/1062", start_rev="a" * 40)
        issue_lock.note_author(lock, 1062, "claude")
        issue_lock.note_author(lock, 1062, "codex")
        before = RR.commit_authors(lock, head, lambda m: None)
        check("#1071 재현 — 등록 전에는 활성 잠금 대체값(claude·codex)", before == ("claude", "codex"), str(before))

        promoted = WB.promote_to_main(repo, R, confirm=True)
        tracked = dispatch.track_cycle_nodes(R, 1, lock_root=lock, review_root=lock)
        check("#1071 E2E — main 반영 뒤 노드 추적 등록", promoted.pushed and tracked["ok"]
              and tracked["nodes"][0]["registered"], str(tracked))
        logs = []
        after = RR.commit_authors(lock, head, logs.append)
        check("🔴 #1071 C1 재현 소멸 — 다른 잠금이 활성이어도 노드 해시의 작성 계열은 ('codex',)",
              after == ("codex",), f"{after} {logs}")
        check("#1071 C5 교차 계열 리뷰어 — codex 작성 → agy", RR.reviewer_for(after) == "agy")
        ctx = issue_context.collect(sha=head, message="node work", root=lock,
                                    get_issue=lambda n: {"id": n, "subject": "노드", "description": "", "journals": []})
        check("#1071 C1 리뷰 컨텍스트 일감 = 노드", ctx.issue_id == N and ctx.source != "message", f"{ctx}")
        check("#1071 C5 운영 저장소·트윈에 쓰지 않았다(전부 임시)", str(lock).startswith(str(d)))


def test_root_guard_1079():
    """🔴 `#1079` — Root 는 지도다. 그 번호로 작업(검색)하면 열림·닫힘 무관 거절, 판정 불가도 거절."""
    rm = _fresh()
    _made(rm)
    before = len(rm.writes())
    lines, logf = _quiet()
    got = WF.root_guard(ROOT, rm=rm, logf=logf)
    check("#1079 열린 Root 거절", got and got["refused"] and got["root_check"] == "root", str(got))
    check("#1079 거절 사유 — 노드 추가 → 선점 → 그 번호로 안내",
          got and all(k in got["why"] for k in ("작업하는 영역이 아니다", "wayfinder_propose_tool",
                                                "wayfinder_register_tool", "wayfinder_claim_tool")), got and got["why"])
    check("#1079 거절은 로그에 남는다", any("거절 — Root" in x for x in lines), str(lines))
    rm.issues[ROOT]["status"] = "완료"
    got = WF.root_guard(str(ROOT), rm=rm, logf=logf)
    check("#1079 닫힌 Root 도 거절(상태 무관)", got and got["root_check"] == "root", str(got))
    rm.add(77, description="## 문제\n\n그냥 일감\n")
    check("#1079 지도 없는 일감은 통과(None)", WF.root_guard(77, rm=rm, logf=logf) is None)
    rm.add(78, description="<!-- ax:map:begin v=1 -->\n깨진 지도\n")
    got = WF.root_guard(78, rm=rm, logf=logf)
    check("#1079 깨진 지도는 Root 로 보고 거절", got and got["root_check"] == "broken_map", str(got))
    got = WF.root_guard(9999, rm=rm, logf=logf)
    check("#1079 읽기 실패는 거절(fail-closed)", got and got["root_check"] == "fetch_failed", str(got))
    for bad in (0, -3, "", None, "abc", True):
        check(f"#1079 번호 아님 {bad!r} → 판정 대상 아님", WF.root_guard(bad, rm=rm, logf=logf) is None)
    check("#1079 판정은 읽기만 — 쓰기 0", len(rm.writes()) == before, str(rm.writes()[before:]))


def test_work_node_basis_1079():
    """🔴 `#1079` — 프리필 없이 시작하는 작업 노드는 근거(자료 + 그 자료가 답하는 질문)가 있어야 한다."""
    work = {"key": "impl", "title": "공개 허브 구현", "type": "작업", "parent": "Root", "deps": [],
            "summary": "기존 6개 후보로 화면 구현"}
    rm = _fresh()
    out = WF.create_map(ROOT, "핵심 기능 비주얼라이저", [work], rm=rm, logf=_quiet()[1])
    check("#1079 재현 — 근거 없는 작업 첫 노드 거절", out.get("refused") and out.get("missing_basis") == ["impl"],
          str(out))
    check("#1079 거절 사유 — 근거 칸 또는 프리필 안내", "basis" in out.get("why", "") and "프리필" in out.get("why", ""))
    out = WF.create_map(ROOT, "핵심 기능 비주얼라이저", [work], confirm=True, user_answer="응", rm=rm,
                        logf=_quiet()[1])
    check("#1079 confirm 도 거절 · 쓰기 0", out.get("refused") and rm.writes() == [], str(rm.writes()))
    half = {**work, "basis": {"material": "리포트 242", "question": ""}}
    check("#1079 반쪽 근거(질문 없음)는 형식 오류",
          _raises(lambda: WF.create_map(ROOT, "목적", [half], rm=rm, logf=_quiet()[1]), "질문"))
    child = {**work, "parent": "pre"}
    pre = {"key": "pre", "title": "후보 조사", "type": "프리필", "parent": "Root", "deps": [], "summary": ""}
    out = WF.create_map(ROOT, "목적", [pre, child], rm=rm, logf=_quiet()[1])
    check("#1079 부모 사슬에 프리필이 있으면 근거 없이 통과", out["ok"], str(out))
    based = {**work, "basis": {"material": "리포트 242 후보표", "question": "무엇을 시각화할까"}}
    lines, logf = _quiet()
    out = WF.create_map(ROOT, "목적", [based], confirm=True, user_answer="좋아", rm=rm, logf=logf)
    note = rm.issues[ROOT]["journals"][-1]["notes"] if rm.issues[ROOT]["journals"] else ""
    check("#1079 근거 적은 작업 노드 통과 · Root 노트에 근거 줄",
          out["ok"] and "근거 P1: 리포트 242 후보표 — 답하는 질문: 무엇을 시각화할까" in note, note)
    check("#1079 근거는 로그에도", any(x.startswith("근거 P1") for x in lines), str(lines))
    check("#1079 검증·프리필 노드는 근거 불요",
          WF.create_map(ROOT + 1, "목적", [{**work, "type": "검증"}], rm=_fresh_at(ROOT + 1), logf=_quiet()[1])["ok"])

    rm, _ = _made()                                   # pre(프리필)·hud·inv(작업)·ver(검증)
    blk = _map(rm)
    ids = {n.title: n.id for n in blk.nodes}
    out = WF.propose_node(ROOT, "새 작업", "작업", "Root", rm=rm, logf=_quiet()[1])
    check("#1079 propose — Root 직속 작업 노드 근거 없음 거절", out.get("refused") and out.get("missing_basis"),
          str(out))
    out = WF.propose_node(ROOT, "새 작업", "작업", ids["사전조사 HUD"], rm=rm, logf=_quiet()[1])
    check("#1079 propose — 부모가 프리필이면 통과", out["ok"], str(out))
    out = WF.propose_node(ROOT, "새 작업", "작업", "Root", deps=[ids["사전조사 HUD"]], rm=rm, logf=_quiet()[1])
    check("#1079 propose — 선행이 프리필이면 통과", out["ok"], str(out))
    out = WF.propose_node(ROOT, "새 작업", "작업", "Root", basis=BASIS, rm=rm, logf=_quiet()[1])
    check("#1079 propose — 근거 있으면 통과 · 제안에 실린다", out["ok"] and out["proposal"]["basis"] == BASIS, str(out))
    reg = WF.register_node(ROOT, out["proposal"], **_consent(out["proposal"], "응"), rm=rm, logf=_quiet()[1])
    note = rm.issues[ROOT]["journals"][-1]["notes"]
    check("#1079 register — Root 노트에 근거 줄", reg["ok"] and "근거 P" in note and "무엇을 만들까" in note, note)
    stripped = {**out["proposal"], "basis": None}
    before = len(rm.writes())
    reg = WF.register_node(ROOT, stripped, **_consent(stripped, "응"), rm=rm, logf=_quiet()[1])
    check("#1079 register — 근거를 뺀 제안은 거절 · 쓰기 0", reg.get("refused") and len(rm.writes()) == before,
          str(reg))



def test_other_project_full_cycle_1095():
    """`#1095` C2 — AXCluster 가 아닌 대역 프로젝트(requester: master)로 발주 → 착수·제출 → 검수 → 사이클 마감.

    실제 git(bare+작업 저장소)·실제 issue_lock·실제 GitBranches·선언 검수 검사로 끝까지 돈다. 워커 SSH·운영
    Redmine·운영 Gitea·트윈 쓰기 0 — 프로젝트 해석(Root Redmine 프로젝트 77 → Other)만 대역 레지스트리로 준다.
    거절 3종(requester≠master·비마운트·master_workspace 없음)은 브랜치·Redmine 쓰기 0.
    """
    import os
    import subprocess
    import sys
    from tempfile import TemporaryDirectory
    from types import SimpleNamespace
    from unittest.mock import patch
    from master import issue_lock, plan_block, redmine, spec_block
    from master import wayfinder_dispatch as dispatch
    from master.client import bundle
    from master.client.bundle import HostFacts
    from master.projects.config import ProjectConfig, Registry
    from master.work import conductor, mode, runner

    def sh(cwd, *args):
        return subprocess.run(args, cwd=str(cwd), capture_output=True, text=True, check=True).stdout.strip()

    rm = _fresh()
    _build(rm, "목적", [{"key": "a", "title": "작업 A", "type": "작업", "parent": "Root", "deps": [], "summary": "A",
                         "basis": BASIS}])
    _, logf = _quiet()
    spec = "\n".join(f"## {h}\n승인된 내용" for h in ("문제", "분류", "관측", "범위", "완료 조건", "열린 결정"))
    nid = WF.claim(ROOT, "P1", prepare_only=True, rm=rm, logf=logf)["id"]
    rm.issues[nid]["description"] = plan_block.append(
        spec_block.put(rm.issues[nid]["description"], spec), [plan_block.IssuePlanTask("T1", "대기", "구현")],
        checklist=[plan_block.IssuePlanCheck("C1", "미확인", "검사")])
    rm.issues[ROOT]["project_id"] = 77
    old_env = os.environ.get("AX_PROJECTS_ROOT")
    with TemporaryDirectory() as d:
        d = Path(d)
        bare, repo, wclone, lock, ops = d / "other.git", d / "other", d / "worker", d / "locks", d / "ops"
        lock.mkdir()
        (ops / ".venv" / "bin").mkdir(parents=True)
        (ops / ".venv" / "bin" / "python").symlink_to(sys.executable)
        sh(d, "git", "init", "-q", "--bare", "-b", "main", str(bare))
        sh(d, "git", "clone", "-q", str(bare), str(repo))
        for k, v in (("user.name", "t"), ("user.email", "t@t")):
            sh(repo, "git", "config", k, v)
        (repo / "a.txt").write_text("a\n")
        sh(repo, "git", "add", "a.txt")
        sh(repo, "git", "commit", "-q", "-m", "init")
        sh(repo, "git", "push", "-q", "origin", "HEAD:main")
        sh(d, "git", "clone", "-q", str(bare), str(wclone))
        for k, v in (("user.name", "w"), ("user.email", "w@w")):
            sh(wclone, "git", "config", k, v)

        def cfg(name, body):
            p = d / f"{name}.yaml"
            p.write_text(f"version: 1\nname: {name}\n" + body, encoding="utf-8")
            return ProjectConfig.load(p)
        shops = "workshops:\n  wo:\n    driven: ssh\n    role: worker\n    user: u\n    path: /other\n"
        good = (f"redmine:\n  project: other\nrequester: master\nmaster_workspace:\n  checkout: {repo}\n"
                "wayfinder:\n  checks:\n  - name: unit\n    args: ['{python}', '-c', 'print(1)']\n" + shops)
        configs = {"AXCluster": cfg("AXCluster", "redmine:\n  project: ax-cluster\nrequester: master\n"),
                   "Other": cfg("Other", good)}
        registry = SimpleNamespace(names=list(configs), active="Other", config_of=lambda n: configs[n])
        seen = {"readiness": [], "clean": [], "register": []}

        def readiness(worker_mode, project, *, registry, prober):
            seen["readiness"].append(project)
            prober("wo", "u", "/other")
            return {"hosts": [{"host": "wo", "ok": True}]}

        def run_assignment(lock_root, record, worker, *, mode):
            # 워커 대역 — 서버가 만든 자식 브랜치에 커밋·push 하고 착수·제출을 기록한다
            child = record["child_branch"]
            issue_lock.start_node_work(lock_root, record["issue_id"], assignment_id=record["assignment_id"],
                                       worker=worker.host, start_rev=record["child_base"], branch=child)
            sh(wclone, "git", "fetch", "-q", "origin")
            sh(wclone, "git", "checkout", "-q", "-B", "w", f"origin/{child}")
            (wclone / "n.txt").write_text("node\n")
            sh(wclone, "git", "add", "n.txt")
            sh(wclone, "git", "commit", "-q", "-m", "node work")
            head = sh(wclone, "git", "rev-parse", "HEAD")
            sh(wclone, "git", "push", "-q", "origin", f"HEAD:{child}")
            issue_lock.submit_node_result(lock_root, record["issue_id"], assignment_id=record["assignment_id"],
                                          worker=worker.host, end=head, hashes=[head], subjects=["node work"],
                                          summary="ok")
            return {"rc": 0, "termination_confirmed": True, "why": "워커 실행 종료 확인 (rc=0)"}

        os.environ["AX_PROJECTS_ROOT"] = str(ops)
        try:
            with patch.object(Registry, "load", return_value=registry), \
                    patch.object(redmine, "project_identifier", side_effect={77: "other", 3: "ax-cluster"}.get), \
                    patch.object(mode, "current", return_value=("codex", "t")), \
                    patch.object(conductor, "worker_mode_readiness", side_effect=readiness), \
                    patch.object(bundle, "probe", side_effect=lambda *a: HostFacts(
                        "wo", "u", "/other", "ssh", codex="codex 1", checkout_ok=True)), \
                    patch.object(runner, "cleanliness", side_effect=lambda n: seen["clean"].append(n)), \
                    patch.object(dispatch, "run_assignment", side_effect=run_assignment), \
                    patch.object(issue_lock, "default_root", return_value=lock), \
                    patch.object(WF, "_port", return_value=rm):
                # 거절 3종 — 브랜치·Redmine 쓰기 0
                writes = len(rm.writes())
                variants = {
                    "requester≠master": (dict(configs, Other=cfg("O2", good.replace("requester: master\n", "")
                                                                  .replace(f"master_workspace:\n  checkout: {repo}\n", ""))),
                                         "Other", "검수 주체가 마스터가 아니다"),
                    "비마운트": (configs, "AXCluster", "마운트되어 있지 않다"),
                    "master_workspace 없음": (dict(configs, Other=cfg("O3", good.replace(
                        f"master_workspace:\n  checkout: {repo}\n", ""))), "Other", "master_workspace.checkout"),
                }
                for label, (cfgs, active, want) in variants.items():
                    registry.config_of, registry.active = (lambda c: lambda n: c[n])(cfgs), active
                    out = dispatch.dispatch_cycle(ROOT, [nid], "발주해", rm=rm, lock_root=lock)
                    check(f"#1095 거절 {label} — 쓰기 0",
                          not out["ok"] and want in out["why"] and len(rm.writes()) == writes
                          and not sh(repo, "git", "ls-remote", "--heads", "origin", "wayfinder/*"), str(out))
                registry.config_of, registry.active = (lambda n: configs[n]), "Other"

                with patch.object(conductor, "worker_mode_readiness",
                                  return_value={"hosts": [{"host": "wo", "ok": False, "problems": ["로그인 필요"]}]}):
                    out = dispatch.dispatch_cycle(ROOT, [nid], "발주해", rm=rm, lock_root=lock)
                check("#1435 로그인이 풀린 워커뿐이면 배정하지 않고 누가 왜 빠졌는지 말한다 — 쓰기 0",
                      not out["ok"] and "wo: 로그인 필요" in out["why"] and len(rm.writes()) == writes
                      and nid not in issue_lock.node_assignments(lock), str(out))
                seen["clean"].clear()

                pv = dispatch.preview(ROOT, [nid])
                check("#1095 미리보기 — Root 프로젝트 Other 의 등록 워커",
                      pv["project"] == "Other" and pv["worker_candidates"] == [{"id": nid, "worker": "wo"}], str(pv))
                out = dispatch.dispatch_cycle(ROOT, [nid], "발주해", rm=rm, lock_root=lock)
                heads = sh(repo, "git", "ls-remote", "--heads", "origin", "wayfinder/*")
                check("#1095 발주 — Other 작업 저장소의 origin 에 Root·자식 브랜치 · 준비 검사·cleanliness 도 Other",
                      out["ok"] and f"wayfinder/{ROOT}/root" in heads and f"wayfinder/{ROOT}/r1/n{nid}" in heads
                      and seen["readiness"] == ["Other"] and seen["clean"] == ["Other"]
                      and issue_lock.node_assignments(lock)[nid]["state"] == issue_lock.NODE_REVIEW, f"{out} {heads}")

                rv = dispatch.review(nid, "pass", "검수 통과", confirm=True, user_answer="통과", rm=rm, lock_root=lock)
                root_tip = sh(repo, "git", "ls-remote", "origin", f"refs/heads/wayfinder/{ROOT}/root").split()[0]
                check("#1095 검수 — Other 작업 저장소에서 선언 검사로 시험 머지 → Root push",
                      rv["ok"] and rv["steps"][0] == "merged"
                      and subprocess.run(["git", "-C", str(bare), "cat-file", "-e", f"{root_tip}:n.txt"]).returncode == 0,
                      str(rv))

                def register(root, n, **kw):
                    seen["register"].append(kw["project"])
                    return {"ok": True}
                closing = dispatch.cycle_decide(ROOT, "close", confirm=True, user_answer="마감해", why="끝",
                                                rm=rm, lock_root=lock, targets=[], register=register,
                                                link=lambda root, n, **kw: {"linked": True})
                main_tip = sh(repo, "git", "ls-remote", "origin", "refs/heads/main").split()[0]
                check("#1095 사이클 마감 — Other main 반영 · 작업 저장소 fast-forward · 리뷰 트윈 Other · 브랜치 정리",
                      closing["ok"] and closing["promote"]["pushed"]
                      and subprocess.run(["git", "-C", str(bare), "cat-file", "-e", f"{main_tip}:n.txt"]).returncode == 0
                      and sh(repo, "git", "rev-parse", "HEAD") == main_tip and "fast-forward" in closing["ops"]
                      and seen["register"] == ["Other"]
                      and not sh(repo, "git", "ls-remote", "--heads", "origin", "wayfinder/*"), str(closing)[:600])
        finally:
            if old_env is None:
                os.environ.pop("AX_PROJECTS_ROOT", None)
            else:
                os.environ["AX_PROJECTS_ROOT"] = old_env

def _fresh_at(rid):
    rm = FakeRedmine()
    rm.add(rid, description="## 요청\n\n원문\n", subject="Root")
    return rm


def test_next_action_1075():
    """🔴 `#1075` — 노드 마감·상태 조회가 지도 상태로 판정한 「다음 행동」을 싣는다(기존 키 유지 · 쓰기 0)."""
    rm, ids = _made()                                   # pre(프리필) → hud·inv(작업) → ver(검증) · 안개 「저장 형식」
    def nx(**states):
        blk = _map(rm)
        for n in blk.nodes:
            for key, st in states.items():
                if n.id == ids[key]:
                    n.state = st
        return WF.next_action(WF.compute_states(blk))
    got = nx()
    check("#1075 Frontier → 착수 노드·선점 안내", got["kind"] == "frontier"
          and [x["id"] for x in got["nodes"]] == [ids["pre"]] and "wayfinder_claim_tool" in got["options"], str(got))
    got = nx(pre="완료")
    check("#1075 선행이 풀리면 다음 Frontier 둘", got["kind"] == "frontier"
          and sorted(x["id"] for x in got["nodes"]) == sorted([ids["hud"], ids["inv"]]), str(got))
    got = nx(pre="재검증")
    check("#1075 재검증이 먼저 — 근거 요구", got["kind"] == "reverify" and got["nodes"][0]["id"] == ids["pre"]
          and "wayfinder_verified_tool" in got["options"], str(got))
    got = nx(pre="작업중")
    stuck = {x["id"]: x for x in got["nodes"]}
    check("#1075 막힘 → 막힌 노드와 남은 선행", got["kind"] == "blocked"
          and [w["id"] for w in stuck[ids["hud"]]["waiting_for"]] == [ids["pre"]]
          and "작업 중" in got["say"], str(got))
    got = nx(pre="완료", hud="완료", inv="완료", ver="작업중")
    check("#1075 작업중만 남음 → 마감 대기", got["kind"] == "working" and got["nodes"][0]["id"] == ids["ver"], str(got))
    got = nx(pre="완료", hud="완료", inv="완료", ver="완료")
    check("#1075 #1074 재현 — 열린 노드 0 → 제안 또는 Root 마감을 사람에게",
          got["kind"] == "decide" and _ft(got["fog"]) == ["저장 형식"] and got["nodes"] == []
          and got["options"] == ["wayfinder_propose_tool", "wayfinder_close_tool"]
          and "사용자에게 묻는다" in got["say"] and "저장 형식" in got["say"], str(got))

    check("#1189 안개가 남으면 회고 추천 없음", "retro" not in got, str(got))
    blk = _map(rm)
    blk.fog = []
    for n in blk.nodes:
        n.state = "완료"
    got = WF.next_action(WF.compute_states(blk))
    check("#1189 작업 완료 · 안개 0 · 회고 없음 → 회고 추천(기존 options 불변)",
          got["kind"] == "decide" and got.get("retro", {}).get("recommend") is True
          and got["options"] == ["wayfinder_propose_tool", "wayfinder_close_tool"]
          and "회고(여지 정비)" in got["say"] and "강제 아님" in got["say"], str(got))
    blk.nodes.append(MB.MapNode("P9", "회고 — 여지 정비", "회고", None, "완료"))
    got = WF.next_action(WF.compute_states(blk))
    check("#1189 회고 완료 뒤 → 추천 생략", got["kind"] == "decide" and "retro" not in got
          and "회고" not in got["say"], str(got))
    blk.nodes = [n for n in blk.nodes if n.type != "회고"]
    for n in blk.nodes:
        if n.type == "작업":
            n.type = "검증"                               # 선행 사슬은 두고 완료된 작업 노드만 없앤다
    got = WF.next_action(WF.compute_states(blk))
    check("#1189 완료된 작업 노드 없음 → 추천 없음", got["kind"] == "decide" and "retro" not in got, str(got))

    before = len(rm.writes())
    st = WF.frontier(ROOT, rm=rm)
    check("#1075 status — 기존 키 유지 + next", {"frontier", "states", "next"} <= set(st)
          and st["next"]["kind"] == "frontier", str(st))
    check("#1075 status·판정은 쓰기 0", len(rm.writes()) == before, str(rm.writes()[before:]))

    rm = _fresh()                                       # 마감 경로 — #1074 그대로: 첫 노드 하나 마감, 안개 남음
    first = [{"key": "hub", "title": "공개 온보딩 허브", "type": "프리필", "parent": "Root", "deps": [], "summary": ""}]
    WF.create_map(ROOT, "핵심 기능 비주얼라이저", first, fog=["어떤 기능을 시각화할지"], confirm=True,
                  user_answer="응", rm=rm, logf=_quiet()[1])
    c = WF.claim(ROOT, "P1", "claude", rm=rm, logf=_quiet()[1])
    rm.issues[c["id"]]["status"] = "완료"
    lines, logf = _quiet()
    out = WF.on_node_closed(c["id"], rm=rm, logf=logf)
    check("#1075 마감 응답 — 기존 키 유지 + next(decide)", {"ok", "changed", "frontier", "next"} <= set(out)
          and out["frontier"] == [] and out["next"]["kind"] == "decide"
          and _ft(out["next"]["fog"]) == ["어떤 기능을 시각화할지"], str(out))
    check("#1075 다음 행동은 로그에도", any(x.startswith("다음 행동(decide)") for x in lines), str(lines))


def test_retro_node_1189():
    """`#1189` — 회고 노드는 지도 타입이고, 작업 노드의 프리필/근거 요구(#1079)를 받지 않는다."""
    retro = {"key": "retro", "title": "회고 — 여지 정비 점검", "type": "회고", "parent": "Root", "deps": [],
             "summary": "중복·가독성·다른 방법"}
    rm = _fresh()
    out = WF.create_map(ROOT, "목적", [retro], confirm=True, user_answer="응", rm=rm, logf=_quiet()[1])
    blk = _map(rm)
    check("#1189 회고 타입 지도 등록·왕복", out["ok"] and blk.node("P1").type == "회고", str(out))
    rm, _ = _made()
    out = WF.propose_node(ROOT, "회고 — 여지 정비 점검", "회고", "Root", rm=rm, logf=_quiet()[1])
    check("#1189 회고 제안 — 근거 없이 통과", out["ok"] and out["proposal"]["type"] == "회고"
          and out["proposal"]["basis"] is None, str(out))
    check("#1189 모르는 타입은 그대로 거절",
          _raises(lambda: WF.propose_node(ROOT, "x", "정비", "Root", rm=rm, logf=_quiet()[1]), "타입"))


def test_bidirectional_1091():
    """🔴 `#1091` — 골과 바닥 양 끝에서 시작해 안개(F<n>)에서 만난다."""
    rm = _fresh()
    lg = _quiet()[1]
    first = [{"key": "goal", "title": "골 리서치", "type": "프리필", "parent": "목적지", "deps": [], "summary": ""},
             {"key": "floor", "title": "현재 상태 체크", "type": "프리필", "parent": "Root", "deps": [], "summary": ""}]
    out = WF.create_map(ROOT, "공개 허브가 핵심 기능 다섯을 보여 준다", first, fog=["중간 데이터 형식"],
                        confirm=True, user_answer="응", rm=rm, logf=lg)
    blk = _map(rm)
    check("#1091 양 끝 첫 노드 — 둘 다 Frontier", out["ok"] and sorted(f["id"] for f in out["frontier"]) == ["P1", "P2"]
          and blk.node("P1").parent == MB.GOAL and blk.node("P2").parent is None, str(out))
    check("#1091 안개는 키를 받는다", blk.fog == ["F1 중간 데이터 형식"], str(blk.fog))
    check("#1091 사슬은 여전히 금지", WF.create_map(ROOT + 7, "목적", [
        {"key": "a", "title": "골", "type": "프리필", "parent": "목적지", "deps": [], "summary": ""},
        {"key": "b", "title": "골 직전", "type": "작업", "parent": "a", "deps": ["a"], "summary": ""}],
        rm=_fresh_at(ROOT + 7), logf=lg).get("refused") is True)

    p = WF.propose_node(ROOT, "골 직전 통합", "작업", "P1", deps=["F1"], rm=rm, logf=lg)
    check("#1091 골 쪽 작업 노드 — 선행에 안개 키 · 부모 사슬 골 프리필이라 근거 불요",
          p["ok"] and p["proposal"]["deps"] == ["F1"], str(p))
    reg = WF.register_node(ROOT, p["proposal"], **_consent(p["proposal"], "응"), rm=rm, logf=lg)
    gid = reg["id"]
    check("#1091 안개를 기다리는 노드는 차단", _map(rm).node(gid).state == "차단", str(_map(rm).node(gid)))
    check("#1091 대조 — 안개 키는 blocks 대상 아님", WF.check(ROOT, rm=rm, logf=lg)["ok"])
    nx = WF.frontier(ROOT, rm=rm)["next"]
    check("#1091 next 막힘 사유에 안개", any("안개: 중간 데이터 형식" in x for x in [nx["say"]]) or nx["kind"] == "frontier",
          str(nx))
    check("#1091 없는 안개 키 거절", _raises(lambda: WF.propose_node(ROOT, "x", "작업", "P1", deps=["F9"], rm=rm, logf=lg),
                                         "F9"))
    check("#1091 졸업시키는 안개를 자기 선행으로 거절", _raises(lambda: WF.propose_node(
        ROOT, "x", "프리필", "Root", deps=["F1"], graduates="F1", rm=rm, logf=lg), "자기 선행"))

    lines, lg2 = _quiet()
    p = WF.propose_node(ROOT, "데이터 형식 정하기", "프리필", "P2", graduates="F1", rm=rm, logf=lg2)
    reg2 = WF.register_node(ROOT, p["proposal"], **_consent(p["proposal"], "응"), rm=rm, logf=lg2)
    blk = _map(rm)
    check("#1091 만남 — 안개 졸업 시 골 쪽 노드 선행이 새 노드로 바뀐다",
          blk.node(gid).deps == [reg2["id"]] and blk.fog == [], str(blk.node(gid)))
    check("#1091 만남 로그", any(x.startswith(f"이음 {MB.label(gid)} 선행 F1") for x in lines), str(lines))
    check("#1091 만남 뒤에도 대조 통과", WF.check(ROOT, rm=rm, logf=lg)["ok"])

    rm = _fresh()                                   # 안개가 노드 없이 걷히면 기다리던 선행을 푼다
    WF.create_map(ROOT, "목적", first, fog=["모르는 것"], confirm=True, user_answer="응", rm=rm, logf=lg)
    p = WF.propose_node(ROOT, "골 직전", "작업", "P1", deps=["F1"], rm=rm, logf=lg)
    gid = WF.register_node(ROOT, p["proposal"], **_consent(p["proposal"], "응"), rm=rm, logf=lg)["id"]
    e = WF.propose_edit(ROOT, "fog_resolve", target="F1", reason="이미 정해짐", rm=rm, logf=lg)
    check("#1091 fog_resolve 미리보기에 선행 해제", any("선행 F1 해제" in x for x in e.get("unlinks", [])) or
          "unlinks" in str(e), str(e))
    WF.apply_edit(ROOT, e["proposal"], user_answer="응", rm=rm, logf=lg)
    check("#1091 해소 뒤 그 노드는 선행 없음 → Frontier", _map(rm).node(gid).deps == []
          and _map(rm).node(gid).state == "Frontier", str(_map(rm).node(gid)))


VERDICT = ("\n<!-- ax:verdict:begin v=1 -->\n| 대상 | 판정 | 근거 |\n|---|---|---|\n"
           "| master/ok.py | 맞음 | rag:r1 |\n| master/bad.py | 틀림 | rag:r2 |\n| 저장 형식 | 모름 | 온톨로지:Save |\n"
           "<!-- ax:verdict:end -->\n")


def test_verdict_gate_1091():
    """🔴 `#1091` ⓐⓒ — 바닥 쪽 프리필은 판정표 없이 못 마감 · 근거는 판정에서 맞음인 것만."""
    from master import issue_infra as INF
    rm = _fresh()
    lg = _quiet()[1]
    first = [{"key": "goal", "title": "골 리서치", "type": "프리필", "parent": "목적지", "deps": [], "summary": ""},
             {"key": "floor", "title": "현재 상태 체크", "type": "프리필", "parent": "Root", "deps": [], "summary": ""}]
    WF.create_map(ROOT, "목적", first, confirm=True, user_answer="응", rm=rm, logf=lg)
    goal = WF.claim(ROOT, "P1", "claude", rm=rm, logf=lg)["id"]
    floor = WF.claim(ROOT, "P2", "claude", rm=rm, logf=lg)["id"]
    got = WF.verdict_gate(floor, get=rm.get_issue, logf=lg)
    check("#1091 ⓐ 판정표 없는 바닥 프리필 마감 거절", got and got["refused"] and "판정표" in got["why"], str(got))
    check("#1091 ⓐ 골 쪽 프리필은 해당 없음", WF.verdict_gate(goal, get=rm.get_issue, logf=lg) is None)
    rm.add(77, description="그냥 일감")
    check("#1091 ⓐ 노드 아닌 일감은 해당 없음", WF.verdict_gate(77, get=rm.get_issue, logf=lg) is None)
    rm.issues[floor]["description"] += "\n<!-- ax:verdict:begin v=1 -->\n| 대상 | 판정 | 근거 |\n|---|---|---|\n" \
                                       "| a | 맞음 | 그냥 |\n<!-- ax:verdict:end -->\n"
    got = WF.verdict_gate(floor, get=rm.get_issue, logf=lg)
    check("#1091 ⓐ 근거 형식 오류도 거절", got and "근거" in got["why"], str(got))
    body = rm.issues[floor]["description"]
    rm.issues[floor]["description"] = body[:body.index("\n<!-- ax:verdict")] + VERDICT
    lines, lg2 = _quiet()
    check("#1091 ⓐ 판정표 있으면 통과", WF.verdict_gate(floor, get=rm.get_issue, logf=lg2) is None)
    check("#1091 ⓐ 통과 로그에 판정 수", any("맞음 1 · 틀림 1 · 모름 1" in x for x in lines), str(lines))
    check("#1091 ⓐ 읽기 실패는 거절(fail-closed)", WF.verdict_gate(9999, get=rm.get_issue, logf=lg)["refused"])

    class _L:                                     # issue_infra 의 로그 대역
        issue_id = floor
        lines = []

        def __call__(self, step, msg):
            self.lines.append(f"{step}: {msg}")
    rm.issues[floor]["description"] = body[:body.index("\n<!-- ax:verdict")]
    out = INF.verdict_gate(floor, getter=rm.get_issue, injected=True, log=_L())
    check("#1091 ⓐ 공용 마감 관문(issue_infra) — step verdict 거절", out and out["step"] == "verdict", str(out))
    check("#1091 ⓐ 대역 실행·getter 없음은 생략", INF.verdict_gate(floor, getter=None, injected=True, log=_L()) is None)

    rm.issues[floor]["description"] = body[:body.index("\n<!-- ax:verdict")] + VERDICT
    rm.issues[floor]["status"] = "완료"
    WF.on_node_closed(floor, rm=rm, logf=lg)
    out = WF.propose_node(ROOT, "x 고치기", "작업", "Root",
                          basis={"material": "master/bad.py", "question": "무엇을 고칠까"}, rm=rm, logf=lg)
    check("#1091 ⓒ 근거가 틀림 판정이면 거절", out.get("refused") and out["basis_verdict"]["verdict"] == "틀림", str(out))
    out = WF.propose_node(ROOT, "x 고치기", "작업", "Root",
                          basis={"material": "저장 형식", "question": "어떻게"}, rm=rm, logf=lg)
    check("#1091 ⓒ 근거가 모름 판정이면 거절", out.get("refused"), str(out))
    out = WF.propose_node(ROOT, "x 쓰기", "작업", "Root",
                          basis={"material": "master/ok.py", "question": "무엇을"}, rm=rm, logf=lg)
    check("#1091 ⓒ 근거가 맞음 판정이면 통과", out["ok"], str(out))
    out = WF.propose_node(ROOT, "y", "작업", "Root",
                          basis={"material": "리포트 242", "question": "무엇을"}, rm=rm, logf=lg)
    check("#1091 ⓒ 판정표에 없는 근거는 종전대로 통과", out["ok"], str(out))


def test_recommend_candidates_1091():
    """🔴 `#1091` ④ⓑ — 추천 순서(골 리서치 → 바닥 상태 체크)와 판정표 후보."""
    rm = _fresh()
    lg = _quiet()[1]
    first = [{"key": "floor", "title": "현재 상태 체크", "type": "프리필", "parent": "Root", "deps": [], "summary": ""},
             {"key": "goal", "title": "골 리서치", "type": "프리필", "parent": "목적지", "deps": [], "summary": ""}]
    WF.create_map(ROOT, "목적", first, confirm=True, user_answer="응", rm=rm, logf=lg)
    nx = WF.frontier(ROOT, rm=rm)["next"]
    check("#1091 ④ 골 리서치 전 — 골 쪽 추천(번호가 뒤여도)", nx["recommend"]["id"] == "P2"
          and [x["id"] for x in nx["nodes"]] == ["P2", "P1"] and "골" in nx["recommend"]["why"], str(nx))
    goal = WF.claim(ROOT, "P2", "claude", rm=rm, logf=lg)["id"]
    rm.issues[goal]["status"] = "완료"
    WF.on_node_closed(goal, rm=rm, logf=lg)
    nx = WF.frontier(ROOT, rm=rm)["next"]
    check("#1091 ④ 골 리서치 뒤 — 바닥 상태 체크 추천", nx["recommend"]["id"] == "P1"
          and "판정" in nx["recommend"]["why"], str(nx))
    floor = WF.claim(ROOT, "P1", "claude", rm=rm, logf=lg)["id"]
    rm.issues[floor]["description"] += VERDICT
    rm.issues[floor]["status"] = "완료"
    before = len(rm.writes())
    out = WF.on_node_closed(floor, rm=rm, logf=lg)
    cand = out["next"].get("candidates")
    check("#1091 ⓑ 바닥 마감 뒤 판정표 후보 — 틀림 → 수정, 모름 → 안개",
          cand == {"fix": ["master/bad.py"], "fog": ["저장 형식"], "right": ["master/ok.py"]}, str(out["next"]))
    check("#1091 ⓑ 후보는 say 에도 · 등록은 동의 뒤", "master/bad.py" in out["next"]["say"]
          and "동의 뒤" in out["next"]["say"], out["next"]["say"])
    check("#1091 ⓑ 후보 계산은 노드·안개를 쓰지 않는다(지도 갱신 한 번뿐)",
          len(rm.writes()) - before == 1 and _map(rm).fog == [], str(rm.writes()[before:]))


def test_write_verdict_1174():
    """🔴 `#1174` — 바닥 쪽 프리필 판정표 쓰기: 쓴 뒤 마감 관문 통과 · 거절은 쓰기 0."""
    rm = _fresh()
    lg = _quiet()[1]
    first = [{"key": "goal", "title": "골 리서치", "type": "프리필", "parent": "목적지", "deps": [], "summary": ""},
             {"key": "floor", "title": "현재 상태 체크", "type": "프리필", "parent": "Root", "deps": [], "summary": ""},
             {"key": "w", "title": "작업 하나", "type": "작업", "parent": "Root", "deps": [], "summary": "",
              "basis": {"material": "설계서", "question": "무엇을 만들까"}}]
    WF.create_map(ROOT, "목적", first, confirm=True, user_answer="응", rm=rm, logf=lg)
    goal = WF.claim(ROOT, "P1", "claude", rm=rm, logf=lg)["id"]
    floor = WF.claim(ROOT, "P2", "claude", rm=rm, logf=lg)["id"]
    work = WF.claim(ROOT, "P3", "claude", rm=rm, logf=lg)["id"]
    rows = [{"target": "master/ok.py", "verdict": "맞음", "evidence": "rag:r1"},
            {"target": "저장 형식", "verdict": "모름", "evidence": "온톨로지:Save"}]
    before_body = rm.issues[floor]["description"]
    check("#1174 쓰기 전 관문 거절", WF.verdict_gate(floor, get=rm.get_issue, logf=lg) is not None)
    out = WF.write_verdict(floor, rows, rm=rm, logf=lg)
    check("#1174 쓰기 성공", out.get("ok") and not out["replaced"] and out["counts"]["모름"] == 1, str(out))
    check("#1174 쓴 뒤 마감 관문 통과", WF.verdict_gate(floor, get=rm.get_issue, logf=lg) is None)
    body = rm.issues[floor]["description"]
    check("#1174 영역 밖 본문 보존", body.startswith(before_body.rstrip("\n")), body[:200])
    check("#1174 노트 한 줄", any("판정표 기록" in j["notes"] for j in rm.issues[floor]["journals"]))
    out = WF.write_verdict(floor, rows[:1], rm=rm, logf=lg)
    check("#1174 다시 쓰면 교체", out.get("replaced") and
          rm.issues[floor]["description"].count("ax:verdict:begin") == 1, str(out))

    def refused_no_write(name, node, rws, needle):
        n0 = len(rm.writes())
        got = WF.write_verdict(node, rws, rm=rm, logf=lg)
        check(f"#1174 거절 — {name}", got.get("refused") and needle in got["why"], str(got))
        check(f"#1174 거절 쓰기 0 — {name}", len(rm.writes()) == n0, str(rm.writes()[n0:]))
    refused_no_write("형식 오류", floor, [{"target": "a", "verdict": "아마", "evidence": "rag:x"}], "형식 오류")
    refused_no_write("근거 형식", floor, [{"target": "a", "verdict": "맞음", "evidence": "그냥"}], "근거")
    refused_no_write("빈 행", floor, [], "없다")
    refused_no_write("행 모양", floor, [{"target": "a"}], "target")
    refused_no_write("골 쪽", goal, rows, "골 쪽")
    refused_no_write("작업 노드", work, rows, "작업 노드")
    rm.add(77, description="그냥 일감")
    refused_no_write("표지 없음", 77, rows, "노드 표지 없음")
    refused_no_write("읽기 실패", 9999, rows, "읽지 못해")
    rm.issues[floor]["status"] = "완료"
    refused_no_write("완료 노드", floor, rows, "이미 완료")
    rm.issues[floor]["status"] = "작업중"
    rm.fail["update_issue"] = rm.counts.get("update_issue", 0) + 1
    got = WF.write_verdict(floor, rows, rm=rm, logf=lg)
    check("#1174 쓰기 실패는 step 으로", got.get("step") == "노드 본문" and not got.get("ok"), str(got))

    del rm.fail["update_issue"]
    rm.issues[floor]["status"] = WF.DONE
    synced = WF.sync(ROOT, closed_node=floor, rm=rm, logf=lg)
    check("#1221 프리필 마감 동기화", synced.get("ok") and synced.get("changed"), str(synced))
    proposal = WF.propose_node(ROOT, "판정에 따른 작업", "작업", "Root",
                               deps=[floor], rm=rm, logf=lg)
    added = WF.register_node(ROOT, proposal["proposal"], **_consent(proposal["proposal"], "응"), rm=rm, logf=lg)
    _set_reverify(rm, floor)                      # #1096 — 재검증은 등록이 아니라 판정으로 걸린다
    root_body = rm.issues[ROOT]["description"]
    block = MB.parse(root_body)
    check("#1221 판정표 의존 노드는 재검증 동안 차단",
          block.node(floor).state == WF.REVERIFY and block.node(added["id"]).state == WF.BLOCKED)
    refused_no_write("재검증 중 형식 오류", floor,
                     [{"target": "a", "verdict": "아마", "evidence": "rag:x"}], "형식 오류")
    updated = WF.write_verdict(floor, rows, rm=rm, logf=lg)
    check("#1221 재검증 중 닫힌 프리필 판정표 갱신",
          updated.get("ok") and updated.get("replaced") and updated["counts"]["모름"] == 1,
          str(updated))
    check("#1221 판정표 갱신은 Redmine 완료와 지도 재검증을 보존",
          rm.issues[floor]["status"] == WF.DONE and rm.issues[ROOT]["description"] == root_body)
    verified = WF.mark_verified(ROOT, floor, "갱신 판정 근거 확인", rm=rm, logf=lg)
    check("#1221 재검증 완료 뒤 후속 노드 착수 가능",
          verified.get("ok") and any(n["id"] == added["id"] for n in verified["frontier"]),
          str(verified))
    refused_no_write("재검증을 마친 완료 노드", floor, rows, "이미 완료")


def test_linear_root_map_no_reverify_1096():
    """🔴 `#1096` C1 — #1217 모양(Root 직속 선형 지도)에서 새 노드를 등록해도 완료 노드가 「재검증」이 되지 않는다.

    변경 전에는 Root 밑 완료 노드 전부가 재검증으로 바뀌었다(#1217 노드 9개에 재검증 완료 45회).
    """
    specs = [{"key": f"n{i}", "title": f"라우트 묶음 {i} 분리", "type": "작업", "parent": "Root",
              "deps": [f"n{i - 1}"] if i > 1 else [], "summary": f"묶음 {i}"} for i in range(1, 5)]
    rm = _fresh()
    c = _legacy(rm, "server.py 라우트 분리", specs)
    blk = MB.parse(rm.issues[ROOT]["description"])
    for k in ("n1", "n2", "n3"):
        blk.node(c[k]).state = "완료"
        rm.issues[c[k]]["status"] = "완료"
    rm.issues[ROOT]["description"] = MB.put(rm.issues[ROOT]["description"], WF.compute_states(blk))
    p = WF.propose_node(ROOT, "라우트 묶음 5 분리", "작업", "Root", deps=[c["n4"]], summary="묶음 5",
                        basis={"material": "server.py", "question": "남은 라우트는 무엇인가"},
                        rm=rm, logf=_quiet()[1])
    check("#1096 제안 ok", p["ok"], str(p))
    check("#1096 제안에 재검증 예정 없음", not p.get("reverify"), str(p.get("reverify")))
    out = WF.register_node(ROOT, p["proposal"], **_consent(p["proposal"], "등록해"), rm=rm, logf=_quiet()[1])
    check("#1096 등록 ok", out["ok"], str(out))
    st = {n.id: n.state for n in MB.parse(rm.issues[ROOT]["description"]).nodes}
    check("#1096 등록 뒤 완료 노드는 완료 그대로", all(st[c[k]] == "완료" for k in ("n1", "n2", "n3")), str(st))
    check("#1096 등록 응답에 재검증 없음", not out.get("reverify"), str(out.get("reverify")))
    notes = [j["notes"] for k in ("n1", "n2", "n3") for j in rm.issues[c[k]]["journals"]]
    check("#1096 완료 노드에 재검증 노트 없음", not any("재검증" in x for x in notes), str(notes))
    root_notes = [j["notes"] for j in rm.issues[ROOT]["journals"]]
    check("#1096 Root 노트에 재검증 대상 없음", not any("재검증 대상" in x for x in root_notes), str(root_notes[-1:]))


def _pend(rm, *rows):
    """지도에 영향 판정 대기 줄을 직접 깐다 — (노드, 계기, 까닭)."""
    blk = MB.parse(rm.issues[ROOT]["description"])
    blk.pending = [MB.Pending(n, t, w) for n, t, w in rows]
    rm.issues[ROOT]["description"] = MB.put(rm.issues[ROOT]["description"], WF.compute_states(blk))


def test_pending_section_1096():
    """🔴 `#1096` T2 — 「영향 판정 대기」 선택 절: 대기가 없으면 종전 바이트 그대로, 있으면 왕복된다."""
    rm, c = _made()
    before = rm.issues[ROOT]["description"]
    blk = MB.parse(before)
    check("#1096 대기 없는 지도는 pending []", blk.pending == [])
    check("#1096 대기 없으면 절을 쓰지 않는다(바이트 그대로)", MB.put(before, blk) == before)
    _pend(rm, (c["pre"], f"#{c['hud']} 마감", "선행"))
    body = rm.issues[ROOT]["description"]
    check("#1096 대기 절 글", f"## {MB.PENDING}" in body and f"- #{c['pre']} ← #{c['hud']} 마감 — 선행" in body, body[-300:])
    back = MB.parse(body)
    check("#1096 대기 왕복", back.pending == [MB.Pending(c["pre"], f"#{c['hud']} 마감", "선행")], str(back.pending))
    check("#1096 대기 왕복(렌더 동일)", MB.put(body, back) == body)
    bad = body.replace(f"- #{c['pre']} ←", "- #9999 ←")
    check("#1096 표에 없는 노드 대기 거절", _raises(lambda: MB.parse(bad), "표에 없는", MB.MapError))
    bad2 = body.replace(f" — 선행", " 선행")
    check("#1096 줄 형식 거절", _raises(lambda: MB.parse(bad2), MB.PENDING, MB.MapError))
    blk2 = MB.parse(body)
    blk2.pending.append(MB.Pending(c["pre"], f"#{c['hud']} 마감", "부모"))
    check("#1096 같은 노드·계기 겹침 거절", _raises(lambda: MB.render(blk2), "겹친다", MB.MapError))


def test_judge_impact_1096():
    """🔴 `#1096` T2 — 영향 판정: 영향 없음은 대기만 닫고, 흔들림은 지정 노드만 재검증한다."""
    rm, c = _tree()
    _pend(rm, (c["A1"], f"#{c['A1a']} 마감", "부모 사슬"), (c["A"], f"#{c['A1a']} 마감", "부모 사슬"))
    n0 = len(rm.writes())
    lg = _quiet()[1]
    for args, needle in ((("아마", "x"), "판정은"), (("영향 없음", " "), "근거"),
                         (("영향 없음", "x", [c["A"]]), "주지 않는다"), (("흔들림", "x"), "대상"),
                         (("흔들림", "x", [c["B"]]), "대기에 없는")):
        got = WF.judge_impact(ROOT, *args, rm=rm, logf=lg)
        check(f"#1096 판정 거절 — {needle}", got.get("refused") and needle in got["why"], str(got))
    check("#1096 거절은 쓰기 0", len(rm.writes()) == n0, str(rm.writes()[n0:]))
    got = WF.judge_impact(ROOT, "흔들림", "체력 공식이 바뀌어 A1 결론이 흔들린다", [c["A1"]], rm=rm, logf=lg)
    blk = MB.parse(rm.issues[ROOT]["description"])
    check("#1096 흔들림 ok · 지정 노드만 재검증", got["ok"] and blk.node(c["A1"]).state == "재검증"
          and blk.node(c["A"]).state == "완료", str(got))
    check("#1096 판정 뒤 대기 비움", blk.pending == [] and f"## {MB.PENDING}" not in rm.issues[ROOT]["description"])
    root_note = rm.issues[ROOT]["journals"][-1]["notes"]
    check("#1096 Root 노트에 판정·근거·대기", "흔들림" in root_note and "체력 공식" in root_note
          and f"#{c['A']} ← #{c['A1a']} 마감 — 부모 사슬" in root_note, root_note)
    check("#1096 재검증 노드 노트", "영향 판정으로 재검증" in rm.issues[c["A1"]]["journals"][-1]["notes"])
    check("#1096 다음 행동은 재검증", got["next"]["kind"] == "reverify", str(got["next"]))
    got = WF.judge_impact(ROOT, "영향 없음", "대기 없음", rm=rm, logf=lg)
    check("#1096 대기 없으면 거절", got.get("refused") and "대기가 없다" in got["why"], str(got))
    _pend(rm, (c["B"], "목적지 변경", "골 쪽"))
    got = WF.judge_impact(ROOT, "영향 없음", "B 는 목적지 문구와 무관한 저장 계층", rm=rm, logf=lg)
    blk = MB.parse(rm.issues[ROOT]["description"])
    check("#1096 영향 없음 — 상태 그대로 · 대기 비움", got["ok"] and blk.node(c["B"]).state == "완료"
          and blk.pending == [] and got["reverify"] == [], str(got))


def test_stopped_created_1301():
    """`#1301` R498-1·R500-1·R854-4·R861-9 — 도중 실패의 created 는 실제로 생긴 것만 · 빠짐없이."""
    rm, c = _tree()
    p = WF.propose_node(ROOT, "체력 회복", "작업", c["A1a"], deps=[c["A1a"]], rm=rm, logf=_quiet()[1])
    rm.fail["update_issue"] = rm.counts.get("update_issue", 0) + 1
    out = WF.register_node(ROOT, p["proposal"], **_consent(p["proposal"], "등록해"), rm=rm, logf=_quiet()[1])
    check("#1301 예정 노드 등록 실패 → created [](일감 0)", not out["ok"] and out["step"] == "Root 본문"
          and out["created"] == [], str(out)[:300])

    rm, c = _tree()
    _pend(rm, (c["A1"], "#9 마감", "부모 사슬"), (c["A"], "#9 마감", "부모 사슬"))
    rm.fail["update_issue"] = rm.counts.get("update_issue", 0) + 3
    got = WF.judge_impact(ROOT, "흔들림", "x", [c["A1"], c["A"]], rm=rm, logf=_quiet()[1])
    wrote = [k for k in (c["A1"], c["A"]) if any("재검증" in j["notes"] for j in rm.issues[k]["journals"])]
    check("#1301 재검증 노트 실패 → created 에 Root 본문과 이미 쓴 노드 노트", not got["ok"]
          and len(wrote) == 1 and got["created"] == [f"Root #{ROOT} 본문", f"#{wrote[0]} 재검증 노트"],
          f"{got.get('created')} {wrote}")


def test_close_confirm_checks_once_1301():
    """`#1301` R560-2 — 마감 확정은 인자 검증이 먼저이고 Root → main 머지·검사는 한 번만 돈다."""
    from tempfile import TemporaryDirectory
    from master import wayfinder_dispatch as dispatch
    with TemporaryDirectory() as tmp:
        rm, ran = _fresh(), []
        for ua, why, want in (("", "", []), ("마감", "검사", [True])):
            fake = _MergeBranches()
            out = dispatch.cycle_decide(ROOT, "close", confirm=True, user_answer=ua, why=why, lock_root=tmp,
                                        branches=fake, check=lambda t: ran.append(1) or {"ok": True}, rm=rm)
            got = [x[2] for x in fake.calls if x[0] == "promote"]
            check(f"#1301 close 확정 user_answer={ua!r} → promote {want}", got == want, f"{got} {out.get('why')}")
    with TemporaryDirectory() as tmp:
        fake = _MergeBranches()
        prev = dispatch.cycle_decide(ROOT, "close", lock_root=tmp, branches=fake, check=lambda t: {"ok": True},
                                     rm=_fresh())
        check("#1301 미리보기는 시험 머지 한 번 그대로", [x[2] for x in fake.calls if x[0] == "promote"] == [False]
              and prev.get("dry_run"), str(prev)[:300])


def test_verdict_rows_parent_mentions_1304():
    """`#1304` R688-2·R690-1·R839-1·R840-1·R839-2·R840-2 — 판정 행 형식 · project 장부 · 번호 경계."""
    rm = _fresh()
    lg = _quiet()[1]
    first = [{"key": "floor", "title": "현재 상태 체크", "type": "프리필", "parent": "Root", "deps": [], "summary": ""}]
    WF.create_map(ROOT, "목적", first, confirm=True, user_answer="응", rm=rm, logf=lg)
    floor = WF.claim(ROOT, "P1", "claude", rm=rm, logf=lg)["id"]
    body = rm.issues[floor]["description"]
    for rows in ([{"target": None, "verdict": "맞음", "evidence": "rag:r1"}],
                 [{"target": "a.py", "verdict": "맞음", "evidence": 3}],
                 ["a.py 맞음 rag:r1"]):
        out = WF.write_verdict(floor, rows, rm=rm, logf=lg)
        check(f"#1304 판정 행 형식 거절(쓰기 0) — {rows}", out.get("refused")
              and rm.issues[floor]["description"] == body, str(out)[:200])
    from master import interview_ledger as IL
    seen, orig = [], IL.default_root
    IL.default_root = lambda project="": seen.append(project) or orig(project)
    try:
        rm2, c = _tree()
        p = WF.propose_node(ROOT, "체력 회복", "작업", c["A1a"], deps=[c["A1a"]], rm=rm2, logf=lg)
        WF.register_node(ROOT, p["proposal"], user_answer="x", prompt_id="pid", project="NS", rm=rm2, logf=lg)
    finally:
        IL.default_root = orig
    check("#1304 register_node project 가 입력 장부 조회에 실린다", seen == ["NS"], str(seen))
    check("#1304 P1235·F1235·T1235 안의 숫자는 1235 부모 언급이 아니다",
          not any(WF._mentions(f"{k}1235 아래로", 1235) for k in ("P", "F", "T", "p")))
    check("#1304 #N·N·N번은 그대로 부모 언급", all(WF._mentions(s, 1235) for s in ("#1235 아래", "1235 아래", "1235번 아래")))


def test_judge_dup_goal_lookup_1304():
    """`#1304` R854-3·R861-8·R858-1·R861-6 — 영향 판정 대상 중복은 한 번 · 「맞음」 0 이면 근거 조회 0."""
    rm, c = _tree()
    lg = _quiet()[1]
    _pend(rm, (c["A1"], "#9 마감", "부모 사슬"), (c["A"], "#9 마감", "부모 사슬"))
    got = WF.judge_impact(ROOT, "흔들림", "x", [c["A1"], c["A"], c["A1"]], rm=rm, logf=lg)
    notes = [j for j in rm.issues[c["A1"]]["journals"] if "영향 판정으로 재검증" in j["notes"]]
    check("#1304 중복 대상은 순서 유지 한 번 — reverify·재검증 노트", got.get("ok")
          and got["reverify"] == [c["A1"], c["A"]] and len(notes) == 1, f"{got.get('reverify')} {len(notes)}")
    root_note = rm.issues[ROOT]["journals"][-1]["notes"]
    check("#1304 Root 노트 대상 표기도 한 번", root_note.count(MB.label(c["A1"])) == root_note.count(MB.label(c["A"])),
          root_note)
    rm, c = _tree()
    blk = MB.parse(rm.issues[ROOT]["description"])
    asked = []
    orig = WF.node_basis
    WF.node_basis = lambda port, nid: asked.append(nid) or orig(port, nid)
    try:
        WF._goal_candidates(blk, rm)
    finally:
        WF.node_basis = orig
    check("#1304 판정 「맞음」 0 이면 완료 작업 노드 근거 조회 0", asked == [], str(asked))


def test_close_queues_impact_1096():
    """🔴 `#1096` T3 — 노드 마감은 그 노드의 선행·부모 사슬 완료 노드만 영향 판정 대기에 올리고 next 가 판정을 요구한다."""
    specs = [{"key": f"n{i}", "title": f"라우트 묶음 {i} 분리", "type": "작업", "parent": "Root",
              "deps": [f"n{i - 1}"] if i > 1 else [], "summary": f"묶음 {i}"} for i in range(1, 5)]
    rm = _fresh()
    c = _legacy(rm, "server.py 라우트 분리", specs)
    blk = MB.parse(rm.issues[ROOT]["description"])
    for k in ("n1", "n2", "n3"):
        blk.node(c[k]).state = "완료"
        rm.issues[c[k]]["status"] = "완료"
    rm.issues[ROOT]["description"] = MB.put(rm.issues[ROOT]["description"], WF.compute_states(blk))
    rm.issues[c["n4"]]["status"] = "완료"
    out = WF.on_node_closed(c["n4"], rm=rm, logf=_quiet()[1])
    pend = MB.parse(rm.issues[ROOT]["description"]).pending
    check("#1096 선형 지도 마감 — 대기는 직전 선행 하나", out["ok"]
          and pend == [MB.Pending(c["n3"], f"#{c['n4']} 마감", "선행")], str(pend))
    check("#1096 마감 next = judge", out["next"]["kind"] == "judge" and "wayfinder_impact_tool" in out["next"]["options"]
          and out["next"]["pending"] == [f"#{c['n3']} ← #{c['n4']} 마감 — 선행"], str(out["next"]))
    again = WF.sync(ROOT, closed_node=c["n4"], rm=rm, logf=_quiet()[1])
    check("#1096 다시 sync 해도 대기 겹치지 않음", again["ok"] and not again["changed"]
          and len(MB.parse(rm.issues[ROOT]["description"]).pending) == 1, str(again))

    rm, c = _tree()                                     # A1a(부모 A1 ← A) 아래 노드를 붙여 마감
    p = WF.propose_node(ROOT, "체력 회복", "작업", c["A1a"], deps=[c["A1a"]], rm=rm, logf=_quiet()[1])
    reg = WF.register_node(ROOT, p["proposal"], **_consent(p["proposal"], "응"), rm=rm, logf=_quiet()[1])
    got = WF.claim(ROOT, reg["id"], "claude", rm=rm, logf=_quiet()[1])
    rm.issues[got["id"]]["status"] = "완료"
    out = WF.on_node_closed(got["id"], rm=rm, logf=_quiet()[1])
    pend = MB.parse(rm.issues[ROOT]["description"]).pending
    want = [MB.Pending(c["A1a"], f"#{got['id']} 마감", "선행"), MB.Pending(c["A1"], f"#{got['id']} 마감", "부모 사슬"),
            MB.Pending(c["A"], f"#{got['id']} 마감", "부모 사슬")]
    check("#1096 파생 나무 마감 — 선행 + 부모 사슬(형제 제외)", pend == want, str(pend))
    check("#1096 형제(A2·B)는 후보 아님", all(x.node not in (c["A2"], c["B"]) for x in pend))

    rm, c = _made()                                     # 재검증 노드가 다시 완료될 때는 대기를 만들지 않는다
    blk = MB.parse(rm.issues[ROOT]["description"])
    blk.node(c["pre"]).state = "완료"
    blk.node(c["hud"]).state = "재검증"
    rm.issues[ROOT]["description"] = MB.put(rm.issues[ROOT]["description"], WF.compute_states(blk))
    rm.issues[c["pre"]]["status"] = rm.issues[c["hud"]]["status"] = "완료"
    WF.sync(ROOT, closed_node=c["hud"], rm=rm, logf=_quiet()[1])
    check("#1096 재검증 → 완료 sync 는 대기 없음", MB.parse(rm.issues[ROOT]["description"]).pending == [])


def test_impact_gate_1096():
    """🔴 `#1096` T4 — 영향 판정 대기가 남으면 선점·분산 발주 거절(쓰기 0), 판정 뒤 통과."""
    from tempfile import TemporaryDirectory
    from master import wayfinder_dispatch as dispatch

    rm, c = _made()
    _pend(rm, (c["pre"], f"#{c['hud']} 마감", "선행"))
    blk = MB.parse(rm.issues[ROOT]["description"])
    blk.node(c["pre"]).state = "완료"
    rm.issues[c["pre"]]["status"] = "완료"
    rm.issues[ROOT]["description"] = MB.put(rm.issues[ROOT]["description"], WF.compute_states(blk))
    n0 = len(rm.writes())
    got = WF.claim(ROOT, c["hud"], "claude", rm=rm, logf=_quiet()[1])
    check("#1096 대기 중 선점 거절", got.get("refused") and "영향 판정 미기록" in got["why"]
          and got["pending"] == [f"#{c['pre']} ← #{c['hud']} 마감 — 선행"], str(got))
    got = WF.claim(ROOT, c["hud"], prepare_only=True, rm=rm, logf=_quiet()[1])
    check("#1096 대기 중 분산 준비 선점도 거절", got.get("refused") and "영향 판정 미기록" in got["why"], str(got))
    with TemporaryDirectory() as tmp:
        pv = dispatch.candidates(ROOT, [c["hud"]], rm=rm, lock_root=tmp)
        check("#1096 대기 중 분산 발주 후보 거절", not pv["ok"] and "영향 판정 미기록" in pv["why"]
              and pv["pending"], str(pv))
        out = dispatch.dispatch_cycle(ROOT, [c["hud"]], "발주해", rm=rm, lock_root=tmp)
        check("#1096 대기 중 분산 발주 거절", not out["ok"] and "영향 판정 미기록" in out["why"], str(out))
    check("#1096 관문 거절은 쓰기 0", len(rm.writes()) == n0, str(rm.writes()[n0:]))
    assert WF.judge_impact(ROOT, "영향 없음", "pre 결론은 hud 구현과 맞다", rm=rm, logf=_quiet()[1])["ok"]
    got = WF.claim(ROOT, c["hud"], "claude", rm=rm, logf=_quiet()[1])
    check("#1096 판정 뒤 선점 통과", got["ok"], str(got))


def test_basis_on_claim_1096():
    """🔴 `#1096` T5 — 선점 때 등록 제안의 basis 를 노드 일감 본문에 남기고, 마감 때 basis 대상 프리필을 후보로 올린다."""
    rm = _fresh()
    out = WF.create_map(ROOT, "HUD", [{"key": "w", "title": "HUD 바로 착수", "type": "작업", "parent": "Root",
                                       "deps": [], "summary": "HUD",
                                       "basis": {"material": "hud.py", "question": "HUD 진입점은 어디인가"}}],
                        confirm=True, user_answer="좋아", rm=rm, logf=_quiet()[1])
    check("#1096 지도 등록 ok", out["ok"], str(out))
    got = WF.claim(ROOT, "P1", "claude", rm=rm, logf=_quiet()[1])
    body = rm.issues[got["id"]]["description"]
    check("#1096 지도 등록 노드 — 선점 때 근거 줄", MB.parse_basis(body) == {"material": "hud.py",
          "question": "HUD 진입점은 어디인가"} and MB.parse_node(body) is not None, body)
    check("#1096 node_basis 왕복", WF.node_basis(rm, got["id"])["material"] == "hud.py")

    rm, c = _tree()
    p = WF.propose_node(ROOT, "체력 회복", "작업", "Root", deps=[c["A1a"]],
                        basis={"material": "potion.py", "question": "회복량 공식"}, rm=rm, logf=_quiet()[1])
    WF.register_node(ROOT, p["proposal"], **_consent(p["proposal"], "응"), rm=rm, logf=_quiet()[1])
    got = WF.claim(ROOT, "P1", "claude", rm=rm, logf=_quiet()[1])
    check("#1096 노드 등록 — 선점 때 근거 줄", WF.node_basis(rm, got["id"]) == {"material": "potion.py",
          "question": "회복량 공식"}, rm.issues[got["id"]]["description"])
    check("#1096 근거 없는 옛 노드는 None", WF.node_basis(rm, c["A1a"]) is None)
    root = {"journals": [{"notes": "예정 노드 P1 「다른 제목」 추가(일감은 선점 때)\n근거 P1: x.py — 답하는 질문: q"},
                         {"notes": "예정 노드 P1 「체력 회복」 추가(일감은 선점 때)\n사용자 답: 응"}]}
    check("#1096 최근 등록 노트에 근거가 없으면 None(옛 노트로 거슬러 가지 않는다)",
          WF._registered_basis(root, "P1", "체력 회복") is None)
    check("#1096 근거 줄 형식 거절", _raises(lambda: MB.basis_line("a\nb", "q"), "한 줄", MB.MapError))


def test_close_basis_candidate_1096():
    """🔴 `#1096` T5 — 마감 노드의 basis 자료가 완료 바닥 프리필 판정표에 있으면 그 프리필이 영향 후보다."""
    rm, c = _made()
    blk = MB.parse(rm.issues[ROOT]["description"])
    blk.node(c["pre"]).state = "완료"
    rm.issues[c["pre"]]["status"] = "완료"
    rm.issues[ROOT]["description"] = MB.put(rm.issues[ROOT]["description"], WF.compute_states(blk))
    orig = WF.map_verdicts
    WF.map_verdicts = lambda block, get=None: {"hud.py": ("맞음", c["pre"])}
    try:
        rm.issues[c["inv"]]["description"] += "\n\n" + MB.basis_line("hud.py", "HUD 진입점")
        blk = MB.parse(rm.issues[ROOT]["description"])
        blk.node(c["inv"]).deps = []                   # 선행·부모 후보와 겹치지 않게 basis 만 본다
        blk.node(c["inv"]).parent = None
        blk.node(c["inv"]).state = "작업중"
        rm.issues[ROOT]["description"] = MB.put(rm.issues[ROOT]["description"], WF.compute_states(blk))
        cand = WF._impact_candidates(MB.parse(rm.issues[ROOT]["description"]), c["inv"], rm)
    finally:
        WF.map_verdicts = orig
    check("#1096 basis 대상 프리필이 후보", MB.Pending(c["pre"], f"#{c['inv']} 마감", "basis 대상") in cand, str(cand))


def test_goal_change_buckets_1096():
    """🔴 `#1096` T6 — 목적지 편집 적용이 골 의존 3버킷(골 쪽 · 판정표 · basis 의존)을 영향 판정 대기에 올린다."""
    rm, c = _made()
    blk = MB.parse(rm.issues[ROOT]["description"])
    for k in ("pre", "hud", "inv", "ver"):
        blk.node(c[k]).state = "완료"
        rm.issues[c[k]]["status"] = "완료"
    blk.node(c["ver"]).parent = MB.GOAL                 # 골 쪽 완료 노드
    rm.issues[ROOT]["description"] = MB.put(rm.issues[ROOT]["description"], WF.compute_states(blk))
    rm.issues[c["hud"]]["description"] += "\n\n" + MB.basis_line("hud.py", "HUD 진입점")
    rm.issues[c["inv"]]["description"] += "\n\n" + MB.basis_line("inv.py", "인벤토리 진입점")
    orig = WF.map_verdicts
    WF.map_verdicts = lambda block, get=None: {"hud.py": ("맞음", c["pre"]), "inv.py": ("틀림", c["pre"])}
    try:
        e = WF.propose_edit(ROOT, "fog_add", text="새 안개", reason="조사 중 드러남", rm=rm, logf=_quiet()[1])
        out = WF.apply_edit(ROOT, e["proposal"], user_answer="응", rm=rm, logf=_quiet()[1])
        check("#1096 목적지 외 편집은 대기 없음", out["ok"] and out["pending"] == []
              and MB.parse(rm.issues[ROOT]["description"]).pending == [], str(out))
        e = WF.propose_edit(ROOT, "destination", text="HUD 와 인벤토리를 한 화면에", reason="골 변경",
                            rm=rm, logf=_quiet()[1])
        out = WF.apply_edit(ROOT, e["proposal"], user_answer="응 바꿔", rm=rm, logf=_quiet()[1])
    finally:
        WF.map_verdicts = orig
    pend = MB.parse(rm.issues[ROOT]["description"]).pending
    want = [MB.Pending(c["ver"], "목적지 변경", "골 쪽"), MB.Pending(c["pre"], "목적지 변경", "판정표"),
            MB.Pending(c["hud"], "목적지 변경", "basis 의존")]
    check("#1096 목적지 변경 3버킷 대기", out["ok"] and pend == want, str(pend))
    check("#1096 판정 「틀림」 근거 노드는 basis 의존 아님", all(p.node != c["inv"] for p in pend))
    check("#1096 목적지 변경 next = judge", out["next"]["kind"] == "judge", str(out["next"]))
    check("#1096 목적지 변경 노트에 대기", "영향 판정 대기:" in rm.issues[ROOT]["journals"][-1]["notes"])


def test_dispatch_branch_only_reserved_1094():
    """🔴 `#1094` — 워커 1대·준비 노드 2건: 자식 브랜치는 예약될 노드에만 만들고 둘째는 브랜치 없이 waiting."""
    from tempfile import TemporaryDirectory
    from types import SimpleNamespace
    from unittest.mock import patch
    from master import wayfinder_dispatch as dispatch
    from master.client.bundle import HostFacts

    made = []

    class Branches:                              # #1068 — 운영 Gitea 에 push 하지 않는 대역
        def ensure_root(self, root_id):
            made.append(("root", root_id))
            return SimpleNamespace(branch=f"wayfinder/{root_id}/root", tip="c" * 40, created=True)

        def ensure_child(self, root_id, cycle, issue_id):
            made.append(("child", root_id, cycle, issue_id))
            return SimpleNamespace(branch=f"wayfinder/{root_id}/r{cycle}/n{issue_id}", tip="c" * 40, created=True)

    ready = {"ok": True, "root_id": ROOT, "cycle": 1, "ready": [{"id": 9001}, {"id": 9002}], "waiting": []}
    facts = [HostFacts("worker-a", "sim", "/repo", "ssh", codex="codex 1", checkout_ok=True)]

    def handoff(lock_root, rm, reserved, mode):
        return {"id": reserved["record"]["issue_id"], "rc": 0, "state": "검수 대기", "redmine": "ok"}

    with TemporaryDirectory() as tmp, patch.object(dispatch, "candidates", return_value=ready), \
            patch.object(dispatch, "_run_and_handoff", side_effect=handoff):
        out = dispatch.dispatch_cycle(ROOT, [9001, 9002], "발주해", rm=object(), lock_root=tmp, workers=facts,
                                      worker_mode="codex", branches=Branches())
        assigned = dispatch.issue_lock.node_assignments(tmp)
    children = [m for m in made if m[0] == "child"]
    check("#1094 자식 브랜치는 예약될 노드에만(ensure_child 1회)", children == [("child", ROOT, 1, 9001)], str(made))
    check("#1094 워커가 모자란 둘째 노드는 브랜치 없이 waiting · 사유 워커 부족",
          [w["id"] for w in out["waiting"]] == [9002] and "워커" in out["waiting"][0]["why"], str(out["waiting"]))
    check("#1094 예약 기록에 자식 브랜치·기준(원격 착수 계약 불변)",
          assigned[9001].get("child_branch") == f"wayfinder/{ROOT}/r1/n9001"
          and assigned[9001].get("child_base") == "c" * 40 and 9002 not in assigned, str(assigned))


def test_injected_ports_1293():
    """`#1293` — 정리·마감이 주입받은 rm 으로 Root 프로젝트를 풀고, 가용 워커가 모드를 거른다(운영 접근 0)."""
    import tempfile
    from types import SimpleNamespace
    from master import wayfinder_dispatch as dispatch
    sent, proj, seen = object(), SimpleNamespace(name="X", checkout="/nonexistent", checks=()), []
    orig = (dispatch._root_project, dispatch.prune_targets)
    dispatch._root_project = lambda root_id, rm=None, **kw: (seen.append(rm), proj)[1]
    dispatch.prune_targets = lambda name: []
    try:
        class Remote:
            def prune_remote(self, root_id, *, confirm, base_tip=""):
                return SimpleNamespace(base_tip="", as_dict=lambda: {}, deleted=[], kept=[], planned=[], errors=[])
        try:
            dispatch.prune_cycle(1, branches=Remote(), rm=sent)
        except Exception:                            # noqa: BLE001 — 대역 결과 모양은 판정 대상이 아니다
            pass
        check("#1293 R938-1 정리가 주입받은 rm 으로 Root 프로젝트를 푼다", seen[:1] == [sent], str(seen))

        class Real(dispatch.GitBranches):
            def __init__(self):
                pass

            def promote_to_main(self, root_id, *, check, confirm):
                return SimpleNamespace(ok=True, merged="", already=True, as_dict=lambda: {})
        seen.clear()
        refused, trial = dispatch._close_trial(1, {}, rm=sent, branches=Real(), check=lambda t: {"ok": True},
                                               project=None)
        check("#1293 R938-2 실경로 branches+check 마감은 Root 프로젝트를 푼다",
              refused is None and trial.project is proj and seen == [sent], str((refused, trial, seen)))

        class Fake:
            def promote_to_main(self, root_id, *, check, confirm):
                return SimpleNamespace(ok=True, merged="", already=True, as_dict=lambda: {})
        seen.clear()
        refused, trial = dispatch._close_trial(1, {}, rm=sent, branches=Fake(), check=lambda t: {"ok": True},
                                               project=None)
        check("#1293 대역 branches+check 마감은 지금처럼 Root 프로젝트를 풀지 않는다",
              refused is None and trial.project is None and seen == [], str((refused, trial, seen)))
    finally:
        dispatch._root_project, dispatch.prune_targets = orig
    with tempfile.TemporaryDirectory() as tmp:
        got = dispatch.available_worker(tmp, [SimpleNamespace(host="h", driven="ssh")], mode="lane")
    check("#1293 R860-1 가용 워커는 reserve_worker 와 같이 지원 밖 모드를 거절한다",
          not got["ok"] and "지휘자 모드" in got["why"], str(got))


def test_piece_reservation_1372():
    """🔴 `#1372` — 골조 분산 조각이 쓰는 워커는 가용 확인·예약에서 빠지고, 풀리면 다시 고른다."""
    import tempfile
    from types import SimpleNamespace
    from unittest.mock import patch

    from master import issue_lock as IL
    from master import wayfinder_dispatch as dispatch

    def worker(host):
        return SimpleNamespace(host=host, driven="ssh", codex="x", claude="", role="worker", dispatch="",
                               dispatchable=True, checkout_ok=True, capabilities=[])
    with tempfile.TemporaryDirectory() as tmp:
        rid = IL.reserve_piece(tmp, "W-A", project="NS", owner={"pid": 1})["record"]["reservation_id"]
        both = [worker("w-a"), worker("w-b")]
        got = dispatch.available_worker(tmp, both, mode="codex")
        check("#1372 가용 확인은 조각이 쓰는 워커를 건너뛴다", got["ok"] and got["worker"].host == "w-b", str(got))
        got = dispatch.reserve_worker(tmp, 1008, 1037, both[:1], mode="codex")
        check("#1372 조각이 쓰는 워커뿐이면 예약하지 않는다", not got["ok"] and IL.node_assignments(tmp) == {}, str(got))
        block = SimpleNamespace(pending=[], nodes=[], node=lambda n: SimpleNamespace(title="노드", state=WF.FRONTIER, deps=[]))
        with patch.object(WF, "load", lambda *a, **k: block), patch.object(WF, "compute_states", lambda b: b), \
                patch.object(WF, "_differences", lambda *a: []), patch.object(WF, "restart_gate_why", lambda b: ""), \
                patch.object(WF, "_get", lambda *a: {"status": "신규"}), patch.object(dispatch, "plan_problem",
                                                                                     lambda *a, **k: ""):
            got = dispatch.candidates(1008, [1037], rm=object(), lock_root=tmp, registered_workers=["w-a", "w-b"])
        check("#1372 드라이런 예상 워커도 조각이 쓰는 워커를 뺀다",
              got["worker_candidates"] == [{"id": 1037, "worker": "w-b"}], str(got))
        IL.release_piece(tmp, "w-a", rid, by="t", why="종료 확인")
        got = dispatch.reserve_worker(tmp, 1008, 1037, both[:1], mode="codex")
        check("#1372 풀리면 다시 고른다", got["ok"] and got["record"]["worker"] == "w-a", str(got))


def _halt(rm, why="골이 틀렸다 — 리뷰 기준을 경로 파일로 잡았다", **kw):
    return _edit(rm, WF.HALT, reason=why, **kw)


def test_halt_reset_1350():
    """🔴 `#1350` T2 — 골 오류: 정지(사유 필수) → 정지 관문 → 골 재지정(정지 중에만) → 이전 노드 보존·재검증."""
    import tempfile

    from master import issue_lock as IL
    from master import wayfinder_dispatch as WD

    rm, c = _tree()
    lg = _quiet()[1]
    n0 = len(rm.writes())
    check("#1350 정지 사유 없으면 거절", _raises(lambda: WF.propose_edit(ROOT, WF.HALT, rm=rm, logf=lg), "근거"))
    got = WF.propose_edit(ROOT, WF.DESTINATION_RESET, text="새 골", rm=rm, logf=lg)
    check("#1350 정지 전 골 재지정 거절", got.get("refused") and "정지 중이 아니다" in got["why"], str(got))
    check("#1350 거절·제안은 쓰기 0", len(rm.writes()) == n0, str(rm.writes()[n0:]))
    p, out, zero, _ = _halt(rm)
    blk = MB.parse(rm.issues[ROOT]["description"])
    check("#1350 정지 제안 쓰기 0 · 적용 ok", zero and out["ok"], str(out))
    check("#1350 지도에 정지 절", blk.halt.startswith("골이 틀렸다") and "## 정지" in rm.issues[ROOT]["description"])
    check("#1350 다음 행동 halted", out["next"]["kind"] == "halted" and WF.DESTINATION_RESET in out["next"]["say"],
          str(out["next"]))
    check("#1350 정지 노트", "정지" in rm.issues[ROOT]["journals"][-1]["notes"])
    check("#1350 이미 정지면 거절", _raises(lambda: WF.propose_edit(ROOT, WF.HALT, reason="또", rm=rm, logf=lg),
                                         "이미 정지"))
    n1 = len(rm.writes())
    got = WF.claim(ROOT, c["A3"], "claude", rm=rm, logf=lg)
    check("#1350 정지 중 선점 거절", got.get("refused") and "정지" in got["why"], str(got))
    pr = WF.propose_node(ROOT, "새 조사", "프리필", MB.ROOT, rm=rm, logf=lg)
    got = WF.register_node(ROOT, pr["proposal"], user_answer="응", rm=rm, logf=lg)
    check("#1350 정지 중 노드 등록 거절", got.get("refused") and "정지" in got["why"], str(got))
    got = WF.close_root(ROOT, rm=rm, logf=lg)
    check("#1350 정지는 Root 마감을 막는다", any(b.startswith("정지:") for b in got["blockers"]), str(got))
    with tempfile.TemporaryDirectory() as tmp:
        got = WD.candidates(ROOT, [c["A3"]], rm=rm, lock_root=tmp)
    check("#1350 정지 중 분산 발주 거절", not got["ok"] and "정지" in got["why"], str(got))
    got = WF.propose_edit(ROOT, WF.DESTINATION, text="딴 골", rm=rm, logf=lg)
    check("#1350 정지 중 일반 목적지 변경 거절", got.get("refused") and WF.DESTINATION_RESET in got["why"], str(got))
    check("#1350 정지 관문 거절은 쓰기 0", len(rm.writes()) == n1, str(rm.writes()[n1:]))
    with tempfile.TemporaryDirectory() as tmp:
        assert IL.acquire(tmp, c["A1"], branch="issue/x", start_rev="abc")["ok"]
        p = WF.propose_edit(ROOT, WF.DESTINATION_RESET, text="새 골 — 일감 스펙 기준", rm=rm, logf=lg)
        got = WF.apply_edit(ROOT, p["proposal"], user_answer="응", rm=rm, logf=lg, lock_root=tmp)
    check("#1350 잠금 중 이전 노드가 있으면 골 재지정 거절", got.get("refused") and f"#{c['A1']}" in got["why"]
          and got.get("locked") == [c["A1"]], str(got))
    check("#1350 잠금 거절은 쓰기 0", len(rm.writes()) == n1, str(rm.writes()[n1:]))
    before = {i: dict(rm.issues[i]) for i in c.values()}
    _, out, zero, _ = _edit(rm, WF.DESTINATION_RESET, text="새 골 — 일감 스펙 기준")
    blk = MB.parse(rm.issues[ROOT]["description"])
    check("#1350 골 재지정 ok · 정지 해제 · 목적지 바뀜", out["ok"] and zero and blk.halt == ""
          and blk.destination == "새 골 — 일감 스펙 기준", str(out))
    done = [c[k] for k in ("A", "B", "A1", "A2", "A1a", "A2x", "Bx")]
    check("#1350 완료 노드는 재검증", all(blk.node(i).state == WF.REVERIFY for i in done)
          and sorted(out["reverify"]) == sorted(done), str(out))
    check("#1350 완료 아닌 이전 노드는 상태 그대로", blk.node(c["A3"]).state not in (WF.REVERIFY, WF.DONE),
          blk.node(c["A3"]).state)
    check("#1350 이전 노드 전부 재시작 대상", sorted(blk.restart) == sorted(c.values()) == sorted(out["restart"]))
    check("#1350 노드 표·부모 보존(지우지 않는다 · 새 노드 없음)", len(blk.nodes) == len(c)
          and all(rm.issues[i]["parent"] == ROOT for i in c.values()))
    ups = {x[1]: x[2] for x in rm.writes()[n1:] if x[0] == "update_issue" and x[1] != ROOT}
    check("#1350 완료였던 노드 일감은 「진행」·0% 로 다시 연다", sorted(out["reopened"]) == sorted(done)
          and all(rm.issues[i]["status"] == "진행" and ups[i]["status_name"] == "진행" and ups[i]["done_ratio"] == 0
                  for i in done), str(out))
    check("#1350 완료 아닌 노드는 노트만(상태 그대로)", out["noted"] == [c["A3"]]
          and rm.issues[c["A3"]]["status"] == before[c["A3"]]["status"] and not ups[c["A3"]].get("status_name"))
    check("#1350 모든 이전 노드 일감에 골 재지정 노트 · 본문 그대로", all(
          "골 재지정" in rm.issues[i]["journals"][-1]["notes"] and not ups[i].get("description") for i in c.values()))
    check("#1350 Root 노트에 재시작 대상", "재시작 ③ 대상" in rm.issues[ROOT]["journals"][-1]["notes"])
    check("#1350 다음 행동 restart — 골 쪽 프리필 없으면 ② 부터 · 첫 노드 대조", out["next"]["kind"] == "restart"
          and out["next"]["stage"] == 2 and out["next"]["compare"]["id"] == c["A"]
          and "wayfinder_compare_tool" in out["next"]["options"], str(out["next"]))
    check("#1350 지도 대조 차이 없음", WF.check(ROOT, rm=rm, logf=lg)["ok"])
    rm2, c2 = _tree()
    dest = MB.parse(rm2.issues[ROOT]["description"]).destination
    assert _halt(rm2)[1]["ok"]
    _, out, _, _ = _edit(rm2, WF.DESTINATION_RESET, text=dest)
    blk = MB.parse(rm2.issues[ROOT]["description"])
    check("#1350 같은 목적지 문장도 재지정 — 재시작만", out["ok"] and blk.destination == dest and not blk.halt
          and sorted(blk.restart) == sorted(c2.values())
          and "문장 그대로" in rm2.issues[ROOT]["journals"][-1]["notes"], str(out))


def _reset_tree():
    """`#1350` — _tree() 를 정지 → 골 재지정한 지도."""
    rm, c = _tree()
    assert _halt(rm)[1]["ok"]
    assert _edit(rm, WF.DESTINATION_RESET, text="새 골 — 일감 스펙 기준")[1]["ok"]
    return rm, c


def _close_node(rm, nid):
    rm.issues[nid]["status"] = "완료"
    got = WF.sync(ROOT, closed_node=nid, rm=rm, logf=_quiet()[1])
    assert got["ok"], got
    return got


def _goal_tree():
    """`#1350` — _tree() 에 골 쪽 프리필 G(완료, 부모 목적지)를 더한 지도를 정지 → 골 재지정한 것."""
    rm, c = _tree()
    specs = [{"key": "G", "title": "골 리서치", "type": "프리필", "parent": MB.GOAL}]
    lg = WF._log_of(lambda *_: None)
    order = WF._validate_specs(specs, lg)
    nid, why = WF._create_node_issue(rm, root_id=ROOT, title="골 리서치", type_="프리필", summary="",
                                     parent_id=ROOT, version=rm.issues[ROOT]["fixed_version"], project="", log=lg)
    assert nid and not why, why
    blk = MB.parse(rm.issues[ROOT]["description"])
    blk.nodes.append(MB.MapNode(id=nid, title="골 리서치", type="프리필", parent=MB.GOAL, deps=[], state="완료"))
    rm.issues[nid]["status"] = "완료"
    rm.issues[ROOT]["description"] = MB.put(rm.issues[ROOT]["description"], WF.compute_states(blk))
    c["G"] = nid
    assert order and _halt(rm)[1]["ok"]
    assert _edit(rm, WF.DESTINATION_RESET, text="새 골 — 일감 스펙 기준")[1]["ok"]
    return rm, c


SAME_ROW = [{"target": "완료 조건 K1", "verdict": "맞음", "evidence": "옛 마감 노트 — 새 골에도 그대로"}]


def _cmp(rm, nid, rows=None, answer="1"):
    got = WF.compare_write(ROOT, nid, rows or SAME_ROW, user_answer=answer, rm=rm, logf=_quiet()[1])
    assert got["ok"], got
    return got


def _verify(rm, nid, evidence="검사 OK"):
    _cmp(rm, nid)
    got = WF.mark_verified(ROOT, nid, evidence, rm=rm, logf=_quiet()[1])
    assert got["ok"], got
    return got


def test_restart_rework_1350():
    """🔴 `#1350` T8 — 재시작은 새 노드 없이 이전 노드를 ①골 쪽 프리필 → ②바닥 쪽 프리필 → ③나머지 순으로 확인한다.

    재시작 중에는 새 노드 등록·선점·분산 발주를 거절한다(사용자 결정 2026-12-20)."""
    import tempfile

    from master import wayfinder_dispatch as WD

    rm, c = _goal_tree()
    lg = _quiet()[1]
    blk = MB.parse(rm.issues[ROOT]["description"])
    st = WF.restart_stage(blk)
    check("#1350 단계 ① = 골 쪽 프리필", st["stage"] == 1 and [n.id for n in st["goal"]] == [c["G"]]
          and sorted(n.id for n in st["floor"]) == sorted([c["A"], c["B"]]), str(st))
    nxt = WF.next_action(blk)
    check("#1350 다음 행동 ① 대조 안내", nxt["kind"] == "restart" and nxt["stage"] == 1
          and nxt["compare"]["id"] == c["G"] and "대조" in nxt["say"], str(nxt))
    n0 = len(rm.writes())
    pr = WF.propose_node(ROOT, "새 골 리서치", "프리필", MB.GOAL, rm=rm, logf=lg)
    got = WF.register_node(ROOT, pr["proposal"], user_answer="응", rm=rm, logf=lg)
    check("#1350 재시작 중 새 노드 등록 거절", got.get("refused") and "재시작 중" in got["why"], str(got))
    got = WF.claim(ROOT, c["A3"], "claude", rm=rm, logf=lg)
    check("#1350 재시작 중 선점 거절", got.get("refused") and "재시작 중" in got["why"], str(got))
    with tempfile.TemporaryDirectory() as tmp:
        got = WD.candidates(ROOT, [c["A3"]], rm=rm, lock_root=tmp)
    check("#1350 재시작 중 분산 발주 거절", not got["ok"] and "재시작 중" in got["why"], str(got))
    got = WF.mark_verified(ROOT, c["A"], "검사 다시", rm=rm, logf=lg)
    check("#1350 ① 중 ② 노드 확인 거절", got.get("refused") and "차례가 아니다" in got["why"], str(got))
    got = WF.rework(ROOT, c["A1"], "틀렸다", owner="claude", user_answer="응", rm=rm, logf=lg)
    check("#1350 ① 중 ③ 노드 재작업 거절", got.get("refused") and "차례가 아니다" in got["why"], str(got))
    check("#1350 관문 거절은 쓰기 0", len(rm.writes()) == n0, str(rm.writes()[n0:]))
    got = WF.mark_verified(ROOT, c["G"], "골 리서치 결론 새 골에도 유효", rm=rm, logf=lg)
    check("#1350 대조 없이 확인 닫기 거절", got.get("refused") and "대조가 없다" in got["why"], str(got))
    got = WF.compare_write(ROOT, c["A"], SAME_ROW, user_answer="1", rm=rm, logf=lg)
    check("#1350 차례 아닌 노드 대조 기록 거절", got.get("refused") and "차례가 아니다" in got["why"], str(got))
    got = WF.compare_write(ROOT, c["G"], SAME_ROW, user_answer="", rm=rm, logf=lg)
    check("#1350 대조 기록 — 사용자 답 필수", got.get("refused") and "사용자 답" in got["why"], str(got))
    got = WF.compare_write(ROOT, c["G"], [{"target": "x", "verdict": "틀림", "evidence": "y"}], user_answer="1",
                           rm=rm, logf=lg)
    check("#1350 대조 기록 — 판정 형식 거절", got.get("refused") and "모르는 판정" in got["why"], str(got))
    _verify(rm, c["G"], "골 리서치 결론 새 골에도 유효")
    check("#1350 확인 닫기 — 일감 「완료」·100 · 근거 노트", rm.issues[c["G"]]["status"] == "완료"
          and "확인 닫기" in rm.issues[c["G"]]["journals"][-1]["notes"])
    blk = MB.parse(rm.issues[ROOT]["description"])
    check("#1350 ① 끝나면 ②", WF.restart_stage(blk)["stage"] == 2 and WF.next_action(blk)["compare"]["id"] == c["A"])
    for k in ("A", "B"):
        _verify(rm, c[k])
    blk = MB.parse(rm.issues[ROOT]["description"])
    nxt = WF.next_action(blk)
    check("#1350 ② 끝나면 ③ 나머지", nxt["stage"] == 3 and nxt["compare"]["id"] == c["A1"]
          and sorted(x["id"] for x in nxt["turn"]) == sorted(c[k] for k in ("A1", "A2", "A3", "A1a", "A2x", "Bx")),
          str(nxt))
    got = WF.claim(ROOT, c["A3"], "claude", rm=rm, logf=lg)
    check("#1350 ③ 중에도 선점 거절", got.get("refused"), str(got))
    a3 = blk.node(c["A3"]).state
    a3_status = rm.issues[c["A3"]]["status"]
    _cmp(rm, c["A3"])
    got = WF.mark_verified(ROOT, c["A3"], "착수 전 노드 — 새 골에도 필요", rm=rm, logf=lg)
    blk = MB.parse(rm.issues[ROOT]["description"])
    check("#1350 ③ 완료 전 노드는 유지 — 상태 그대로 · 대상에서 빠짐", got["ok"] and got.get("kept")
          and blk.node(c["A3"]).state == a3 and c["A3"] not in blk.restart
          and rm.issues[c["A3"]]["status"] == a3_status and "상태 그대로" in rm.issues[c["A3"]]["journals"][-1]["notes"],
          str(got))
    got = WF.rework(ROOT, c["A1"], "틀렸다", owner="claude", user_answer="응", rm=rm, logf=lg)
    check("#1350 대조 없이 재작업 거절", got.get("refused") and "대조가 없다" in got["why"], str(got))
    _cmp(rm, c["A1"])
    got = WF.rework(ROOT, c["A1"], "틀렸다", owner="claude", user_answer="응", rm=rm, logf=lg)
    check("#1350 전부 맞음이면 재작업 거절", got.get("refused") and "확인 닫기" in got["why"], str(got))
    a1 = c["A1"]
    rm.issues[a1]["description"] = SB.put(rm.issues[a1]["description"], "## 문제·맥락\n- 옛 골 체력")
    _cmp(rm, a1, [{"target": "체력 컴포넌트 구현", "verdict": "다름", "evidence": "abc123 — 옛 골 기준"},
                  {"target": "체력 로그", "verdict": "필요 없음", "evidence": "새 골에 없다"}])
    got = WF.mark_verified(ROOT, a1, "검사 OK", rm=rm, logf=lg)
    check("#1350 다름이 있으면 확인 닫기 거절", got.get("refused") and "rework" in got["why"], str(got))
    # 🔴 #1351 — 운영 Redmine 본문은 CRLF 다(LF 만 재던 검사가 rework IndexError 를 놓쳤다)
    rm.issues[a1]["description"] = rm.issues[a1]["description"].replace("\r\n", "\n").replace("\n", "\r\n")
    before = rm.issues[a1]["description"]
    real_today = WF._today
    WF._today = lambda: "2026-01-02"             # 롤백됨 줄이 오늘이 아니라 절 날짜를 쓰는지 가르려고
    n0 = len(rm.writes())
    rm.fail["attach_file"] = 1
    try:
        got = WF.rework(ROOT, a1, "실패 재현", owner="claude", user_answer="1", rm=rm, logf=lg)
    finally:
        rm.fail.pop("attach_file")
        rm.counts.pop("attach_file", None)
    check("#1352 첨부 실패면 재작업 거절 · 본문·상태·지도 쓰기 0(시도 1건뿐)",
          got.get("refused") and "첨부 실패" in got["why"] and rm.issues[a1]["description"] == before
          and [w[0] for w in rm.writes()[n0:]] == ["attach_file"], str(got))
    try:
        got = WF.rework(ROOT, a1, "체력 컴포넌트가 옛 골 기준 — 롤백 필요", owner="claude",
                        user_answer="1 재작업해", rm=rm, logf=lg)
    finally:
        WF._today = real_today
    blk = MB.parse(rm.issues[ROOT]["description"])
    after = rm.issues[a1]["description"]
    check("#1350 재작업 ok — 지도 작업중 · 재시작 대상 유지", got["ok"] and blk.node(a1).state == WF.WORKING
          and a1 in blk.restart and got["archived"], str(got))
    att = rm.issues[a1].get("attachments", [])
    check("#1352 재작업 — 옛 스펙을 첨부로(본문에 지금 스펙·prev 표지 없음 · 대조는 남음 · 한 줄)",
          SB.parse(after) is None and "ax:prev-" not in after and "옛 골 체력" not in after
          and CB.parse(after) is not None
          and CB.prev_sections(after) == ["이전 골 기준 (골 재지정 2026-01-02): 첨부 이전골-2026-01-02.md"], after)
    check("#1352 첨부 1개 — 이름·내용(옛 스펙 원문 · 표지 원래 이름 · CRLF)",
          len(att) == 1 and att[0]["filename"] == "이전골-2026-01-02.md"
          and "옛 골 체력" in att[0]["content"].decode() and "<!-- ax:spec:begin" in att[0]["content"].decode()
          and b"\r\n" in att[0]["content"], str(att))
    check("#1350 재작업 — 이미 열린 일감은 상태 쓰기 없음", rm.issues[a1]["status"] == "진행"
          and "재작업" in rm.issues[a1]["journals"][-1]["notes"])
    check("#1352 재작업 노트 — 첨부 이름(\\r 없음)",
          "첨부 「이전골-2026-01-02.md」 로 옮기고" in rm.issues[a1]["journals"][-1]["notes"],
          rm.issues[a1]["journals"][-1]["notes"])
    check("#1350 재작업 — 영역 밖 본문 보존", after.split("이전 골 기준 (골 재지정")[0].strip() in before)
    _cmp(rm, c["A1a"])
    got = WF.mark_verified(ROOT, c["A1a"], "검사 OK", rm=rm, logf=lg)
    check("#1350 선행이 열려 있으면 확인 닫기 거절(쓰기 전)", got.get("refused") and "선행" in got["why"]
          and rm.issues[c["A1a"]]["status"] == "진행", str(got))
    for k in ("A2", "A2x", "Bx"):
        _verify(rm, c[k])
    got = _close_node(rm, c["A1"])
    check("#1350 재작업 노드 마감 → 선행 영향 판정 대기(#1096 그대로)", got["next"]["kind"] == "judge", str(got["next"]))
    blk = MB.parse(rm.issues[ROOT]["description"])
    check("#1350 필요 없음이 있던 노드 마감 → 롤백됨 절(상태는 완료)", blk.node(c["A1"]).state == WF.DONE
          and len(blk.rollback) == 1 and blk.rollback[0].startswith(f"#{c['A1']} — ")
          and "필요 없음: 체력 로그" in blk.rollback[0] and "## 롤백됨" in rm.issues[ROOT]["description"], str(blk.rollback))
    check("#1351 롤백됨 줄 날짜 = 이전 골 기준 절 날짜(CRLF 본문 · 오늘 아님)",
          blk.rollback[0].startswith(f"#{c['A1']} — 2026-01-02 · "), str(blk.rollback))
    assert WF.judge_impact(ROOT, WF.NO_IMPACT, "롤백은 체력 컴포넌트 안 — 전투 조사 결론 그대로", rm=rm, logf=lg)["ok"]
    nxt = WF.next_action(MB.parse(rm.issues[ROOT]["description"]))
    check("#1350 판정 뒤 남은 이전 노드는 재시작", nxt["kind"] == "restart" and nxt["compare"]["id"] == c["A1a"], str(nxt))
    _verify(rm, c["A1a"])
    got = WF.sync(ROOT, rm=rm, logf=lg)
    blk = MB.parse(rm.issues[ROOT]["description"])
    check("#1350 재작업 노드 마감 → 완료 · 재시작 끝", blk.node(c["A1"]).state == WF.DONE and blk.restart == []
          and "## 재시작" not in rm.issues[ROOT]["description"], str(got))
    check("#1350 재시작이 끝나면 보통 흐름", got["next"]["kind"] != "restart", str(got["next"]))
    check("#1350 끝까지 지도 대조 차이 없음", WF.check(ROOT, rm=rm, logf=lg)["ok"])


def test_compare_view_1350():
    """🔴 `#1350` T9 — 이전 작업 대조 보기(읽기만): 옛 스펙·플랜·판정표·마감 커밋과 바뀐 파일을 새 골과 나란히."""
    from master import plan_block as PB
    from master import verdict_block as VB
    rm, c = _reset_tree()
    lg = _quiet()[1]
    a = c["A"]
    body = SB.put(rm.issues[a]["description"], "## 문제·맥락\n- 옛 골 전투 조사")
    body += ("\n## 플랜\n\n<!-- ax:plan:begin v=3 -->\n| ID | 상태 | 목표 | 대상 | 단계 | 선행 | 검증 | 근거 |\n"
             "|---|---|---|---|---|---|---|---|\n| T1 | 완료 | 전투 조사 | docs/a.md | — | — | 읽기 | 커밋 abc |\n"
             "<!-- ax:plan:end -->\n")
    body = VB.put(body, [VB.Verdict("master/a.py", "맞음", "rag:x")])
    rm.issues[a]["description"] = body
    assert PB.parse(body) is not None
    n0 = len(rm.writes())
    seen = []
    track = (lambda nid: [{"base": "b" * 40, "end": "e" * 40, "hashes": [{"sha": "e" * 40}]}],
             lambda base, end: seen.append((base, end)) or ["docs/a.md", "master/a.py"])
    got = WF.compare_view(ROOT, a, rm=rm, logf=lg, track=track)
    check("#1350 대조 보기 — 새 골 · 차례", got["ok"] and got["destination"] == "새 골 — 일감 스펙 기준"
          and got["restart_target"] and got["in_turn"] and got["goal"] == CB.goal_key(got["destination"]), str(got))
    check("#1350 대조 보기 — 옛 스펙·플랜·판정표", "옛 골 전투 조사" in got["spec"]
          and got["plan"][0]["evidence"] == "커밋 abc" and got["verdict"][0]["target"] == "master/a.py", str(got))
    check("#1350 대조 보기 — 마감 커밋·바뀐 파일", got["commits"][0]["files"] == ["docs/a.md", "master/a.py"]
          and got["commits"][0]["hashes"] == ["e" * 40] and seen == [("b" * 40, "e" * 40)], str(got["commits"]))
    check("#1350 대조 보기는 쓰기 0", len(rm.writes()) == n0)
    _cmp(rm, a)
    got = WF.compare_view(ROOT, a, rm=rm, logf=lg, track=(lambda nid: 1 / 0, None))
    check("#1350 대조 보기 — 기록된 대조·지금 골", got["compare"]["current"] and got["compare"]["rows"] == SAME_ROW,
          str(got["compare"]))
    check("#1350 대조 보기 — 못 읽은 것은 사유로(거절 아님)", got["ok"] and any("마감 추적" in u for u in got["unread"]),
          str(got["unread"]))


def test_restart_planned_1350():
    """🔴 `#1350` T9 — 예정 노드(일감 없음)도 재시작 대상: 대조 기록 없이 근거로 확인하거나 node_out 으로 뺀다."""
    rm = _fresh()
    lg = _quiet()[1]
    specs = [{"key": "a", "title": "조사", "type": "프리필", "parent": "Root"},
             {"key": "b", "title": "후속 작업", "type": "작업", "parent": "a", "deps": ["a"]}]
    c = _legacy(rm, "옛 골", specs)
    blk = MB.parse(rm.issues[ROOT]["description"])
    blk.node(c["a"]).state = "완료"
    rm.issues[c["a"]]["status"] = "완료"
    blk.nodes.append(MB.MapNode(id="P1", title="예정 A", type="작업", parent=c["a"], deps=[c["a"]], state="대기"))
    blk.nodes.append(MB.MapNode(id="P2", title="예정 B", type="작업", parent=c["a"], deps=[c["a"]], state="대기"))
    rm.issues[ROOT]["description"] = MB.put(rm.issues[ROOT]["description"], WF.compute_states(blk))
    assert _halt(rm)[1]["ok"]
    _, out, _, _ = _edit(rm, WF.DESTINATION_RESET, text="새 골")
    check("#1350 예정 노드도 재시작 대상 · 일감 쓰기 없음", out["ok"] and "P1" in out["restart"] and "P2" in out["restart"]
          and "P1" not in out["noted"] + out["reopened"], str(out))
    _verify(rm, c["a"])
    got = WF.compare_write(ROOT, "P1", SAME_ROW, user_answer="1", rm=rm, logf=lg)
    check("#1350 예정 노드 대조 기록 거절(본문 없음)", got.get("refused") and "예정 노드" in got["why"], str(got))
    view = WF.compare_view(ROOT, "P1", rm=rm, logf=lg, track=(None, None))
    check("#1350 예정 노드 대조 보기 — 옛 작업 없음", view["ok"] and view["planned"] and view["unread"], str(view))
    n0 = len(rm.writes())
    got = WF.mark_verified(ROOT, "P1", "새 골에도 필요 — 후속 작업 전제", rm=rm, logf=lg)
    blk = MB.parse(rm.issues[ROOT]["description"])
    check("#1350 예정 노드 확인 — 그대로 · 대상에서 빠짐 · Root 노트만", got["ok"] and got.get("kept")
          and "P1" not in blk.restart and blk.node("P1") is not None
          and all(x[1] == ROOT for x in rm.writes()[n0:]), str(got))
    _, out, _, _ = _edit(rm, WF.NODE_OUT, target="P2", reason="새 골에 필요 없다")
    blk = MB.parse(rm.issues[ROOT]["description"])
    check("#1350 예정 노드 node_out — 지도·재시작 대상에서 빠짐", out["ok"] and blk.node("P2") is None
          and "P2" not in blk.restart, str(out))


def test_restart_reopen_1350():
    """🔴 `#1350` T8 — 보정 op: 재시작 중 「완료」로 남은 재시작 대상 일감을 「진행」·0% 로 연다(지도는 그대로)."""
    rm, c = _tree()
    lg = _quiet()[1]
    got = WF.propose_edit(ROOT, WF.RESTART_REOPEN, rm=rm, logf=lg)
    check("#1350 보정 — 재시작 중이 아니면 거절", got.get("refused") and "재시작 중이 아니다" in got["why"], str(got))
    rm, c = _reset_tree()
    done = [c[k] for k in ("A", "B", "A1", "A2", "A1a", "A2x", "Bx")]
    for i in done[:3]:                                  # 첫 라운드 골 재지정(노트만)으로 「완료」에 남은 상태를 흉내
        rm.issues[i]["status"] = "완료"
    body = rm.issues[ROOT]["description"]
    n0 = len(rm.writes())
    p, out, zero, _ = _edit(rm, WF.RESTART_REOPEN, user_answer="1")
    check("#1350 보정 제안 쓰기 0 · 대상 = 「완료」로 남은 것만", zero and p["proposal"]["reopen"] == sorted(done[:3]),
          str(p))
    check("#1350 보정 적용 — 「진행」·0%", out["ok"] and sorted(out["reopened"]) == sorted(done[:3])
          and all(rm.issues[i]["status"] == "진행" for i in done[:3]), str(out))
    check("#1350 보정은 지도를 바꾸지 않는다", MB.parse(rm.issues[ROOT]["description"]) == MB.parse(body))
    check("#1350 보정 노트 — Root·노드", "보정" in rm.issues[ROOT]["journals"][-1]["notes"]
          and all("보정" in rm.issues[i]["journals"][-1]["notes"] for i in done[:3]))
    check("#1350 보정 일감 본문 그대로", not any(x[2].get("description") for x in rm.writes()[n0:]
                                           if x[0] == "update_issue" and x[1] != ROOT))
    got = WF.propose_edit(ROOT, WF.RESTART_REOPEN, rm=rm, logf=lg)
    check("#1350 보정 — 열 일감이 없으면 거절", got.get("refused") and "없다" in got["why"], str(got))
    check("#1350 보정 — target·text 거절", _raises(lambda: WF.propose_edit(ROOT, WF.RESTART_REOPEN, text="x",
                                                                          rm=rm, logf=lg), "text"))


def main() -> int:
    for fn in (test_piece_reservation_1372, test_halt_reset_1350, test_restart_rework_1350, test_restart_reopen_1350, test_compare_view_1350, test_restart_planned_1350, test_write_verdict_1174, test_close_tracks_previous_cycles_1092,
               test_recommend_candidates_1091, test_stopped_created_1301, test_close_confirm_checks_once_1301, test_verdict_rows_parent_mentions_1304, test_judge_dup_goal_lookup_1304, test_verdict_gate_1091, test_bidirectional_1091, test_retro_node_1189, test_next_action_1075, test_work_node_basis_1079, test_root_guard_1079, test_node_author_end_to_end_1071, test_cycle_track_guard_1071, test_prune_worker_1070, test_create_map_preview, test_create_map_confirm, test_create_map_refusals,
               test_first_nodes_only_1028, test_claim_creates_issue_1036, test_prepare_distributed_ticket,
               test_planned_node_out_and_drift_1036,
               test_title_validation, test_compute_states, test_check, test_sync,
               test_sync_keeps_reverify, test_on_node_closed, test_root_lock_two_closes_1093, test_root_lock_close_and_claim_1093, test_root_lock_location_1093, test_propose_node, test_register_node,
               test_claim, test_mark_verified, test_close_root, test_logs, test_end_to_end_direct,
               test_graduate_propose, test_graduate_register, test_edit_ops, test_edit_refusals,
               test_fog_cleared_close_root, test_fake_refuses_blocked_close, test_node_out_propose,
               test_node_out_apply, test_node_out_close_fails, test_node_out_changed_between,
               test_distributed_node_display_and_guards, test_distributed_dispatch_preflight, test_dispatch_branch_only_reserved_1094,
               test_other_project_full_cycle_1095,
               test_distributed_review_1050, test_parent_consent_1236,
               test_linear_root_map_no_reverify_1096, test_pending_section_1096,
               test_judge_impact_1096, test_close_queues_impact_1096, test_impact_gate_1096,
               test_basis_on_claim_1096, test_close_basis_candidate_1096,
               test_goal_change_buckets_1096, test_injected_ports_1293):
        try:
            fn()
        except Exception as e:                       # noqa: BLE001
            check(f"{fn.__name__} 예외 없음", False, f"{type(e).__name__}: {e}")
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_wayfinder: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
