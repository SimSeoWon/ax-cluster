"""`#1400` 웨이파인더 노드 갱신 — 바뀐 노드 내용을 일감과 Root 지도에 함께 반영하고 완료 노드를 모두 다시 본다.

    propose_renew   전후 보기(쓰기 0)
    apply_renew     동의 뒤 일감 → Root 순서로 쓴다. 완료 노드는 모두 재검증이 된다(일감은 다시 열지 않는다)
    review_table    재검증 노드 전부를 표 하나로 판정한다. 맞음은 완료, 틀림은 재검증에 남긴다

일감을 먼저 쓰고 Root 를 나중에 쓴다. 그 사이에 끊기면 제목이 달라져 다음 노드로 가는 길이 막히고
(`wayfinder.title_gaps`), 같은 제안을 다시 적용하면 남은 쓰기만 한다.
"""
from __future__ import annotations

import hashlib
import re

from master import map_block as MB
from master import wayfinder as WF

RIGHT, WRONG = "맞음", "틀림"
TAG_RE = re.compile(r"^<!-- ax:", re.M)
RETRY = "같은 제안(proposal)으로 wayfinder_renew_apply_tool 을 다시 부르면 남은 쓰기만 한다"


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _split(body: str) -> tuple[str, str]:
    """일감 본문 → (사람이 쓴 앞부분, 도구가 관리하는 나머지). 나머지는 근거 줄·노드 표지·스펙·플랜 영역부터다."""
    masked = MB._mask_quotes(body)
    cuts = []
    tag = TAG_RE.search(masked)
    if tag:
        cut = tag.start()
        head = body[:cut].rstrip()
        line = head.rfind("\n") + 1
        if not masked.startswith("<!-- ax:node", cut) and head[line:].startswith("#"):
            cut = line                                             # 영역 바로 위의 제목 줄은 영역의 것이다
        cuts.append(cut)
    basis = MB.BASIS_LINE_RE.search(masked.replace("\r", " "))
    if basis:
        cuts.append(basis.start())
    cut = min(cuts, default=len(body))
    return body[:cut], body[cut:]


def _text(body: str) -> str:
    return _split(body)[0].replace("\r\n", "\n").strip()


def _with_text(body: str, text: str) -> str:
    """앞부분만 `text` 로 바꾼 본문. 나머지는 한 글자도 바꾸지 않는다."""
    nl = "\r\n" if "\r\n" in body else "\n"
    tail = _split(body)[1]
    return text.replace("\n", nl) + (nl + nl + tail if tail else "")


def _open(rm, root_id, log) -> tuple[int, str, MB.MapBlock]:
    rid = WF._issue_id(root_id, "Root")
    body, block = WF._load(rm, rid)
    return rid, body, block


def _gate(rm, rid: int, block: MB.MapBlock, nid, busy: dict) -> str:
    """갱신을 거절할 사유. 없으면 빈 글."""
    if block.halt or block.restart:
        return f"{WF.restart_gate_why(block)} — 목적지를 다시 정하는 절차가 모든 노드를 다시 본다"
    if block.node(nid) is None:
        return f"{MB.label(nid)} 는 Root #{rid} 지도의 노드가 아니다"
    if nid in busy:
        return f"{MB.label(nid)} 는 분산으로 워커에 맡긴 노드다 — 검수가 끝난 뒤 갱신한다"
    diffs = WF._differences(rm, rid, block)
    return f"Root #{rid} 지도와 Redmine 이 어긋난다 — {' / '.join(diffs)}" if diffs else ""


def _done(block: MB.MapBlock) -> list:
    return sorted((n.id for n in block.nodes if n.state == WF.DONE), key=MB.id_key)


def propose_renew(root_id, node_id, *, title="", summary=None, description=None, reason="", rm=None, logf=None,
                  lock_root=None) -> dict:
    """노드 갱신의 전후를 만든다. Redmine 쓰기는 0건이다.

    `title` 을 비우면 지금 일감 제목(예정 노드는 지도 제목)을 쓴다. `summary` 와 `description` 은 주지 않으면
    그대로 둔다. `description` 은 일감 본문에서 사람이 쓴 앞부분만 바꾼다. 글이 이미 맞으면 재검증만 한다.
    """
    rid = WF._issue_id(root_id, "Root")
    nid = WF._node_ref(node_id, "노드")
    busy = WF._distributed_nodes(rid, rm, lock_root)
    log, rm = WF._log_of(logf), WF._port(rm)
    rid, body, block = _open(rm, rid, log)
    why = _gate(rm, rid, block, nid, busy)
    if why:
        return WF._refuse(log, why)
    node, planned = block.node(nid), MB.is_planned(nid)
    issue = {} if planned else WF._get(rm, nid)
    old_title = node.title if planned else str(issue.get("subject") or "").strip()
    old_body = issue.get("description") or ""
    try:
        reason = WF._check_text(str(reason or "").strip(), "이유", required=True)
        title = WF._check_text(str(title or "").strip() or old_title, "제목", required=True)
        summary = node.summary if summary is None else WF._check_text(str(summary).strip(), "요약", required=False)
    except WF.WayfinderError as e:
        return WF._refuse(log, str(e))
    if len(title) > 250:
        return WF._refuse(log, f"제목: 250자를 넘는다 ({len(title)}자)")
    text = old_text = _text(old_body)
    if description is not None:
        text = str(description).replace("\r\n", "\n").strip()
        if planned:
            return WF._refuse(log, f"{nid} 는 아직 일감이 없는 예정 노드다 — 본문 대신 제목과 요약만 바꾼다")
        if not text:
            return WF._refuse(log, "본문: 비었다")
        if TAG_RE.search(text) or MB.BASIS_LINE_RE.search(text):
            return WF._refuse(log, "본문: 도구가 관리하는 표지나 근거 줄은 넣지 않는다 — 앞부분 설명만 준다")
    new_body = old_body if text == old_text else _with_text(old_body, text)
    turned = _done(block)
    proposal = {
        "root": rid, "node": nid, "reason": reason,
        "issue": None if planned else {"before": {"title": old_title, "text": old_text},
                                       "after": {"title": title, "text": text}},
        "map": {"before": {"title": node.title, "summary": node.summary},
                "after": {"title": title, "summary": summary}},
        "reverify": turned,
        "stamp": {"root": _digest(body), "before": _digest(old_title + "\0" + old_body),
                  "after": _digest(title + "\0" + new_body)}}
    same = proposal["map"]["before"] == proposal["map"]["after"] and title == old_title and new_body == old_body
    if same and not turned:
        return WF._refuse(log, f"{MB.label(nid)} 는 바뀌는 글도 다시 볼 완료 노드도 없다")
    log(f"갱신 제안 Root #{rid} {MB.label(nid)} — 지도 「{node.title}」 → 「{title}」 · 재검증 {len(turned)}개 · 쓰기 0건")
    kept = [] if planned else [ln for ln in _split(old_body)[1].splitlines() if ln.startswith("#")]
    return {"ok": True, "proposal": proposal, "kept_sections": kept, "log": log.lines,
            "say": "글은 이미 맞다 — 완료 노드 재검증만 한다" if same else "전후를 사용자에게 보이고 동의를 받는다"}


def _write_issue(rm, p: dict, log) -> dict | None:
    """일감을 새 글로 쓴다. 이미 새 글이면 넘어간다 → 멈출 응답 또는 None. `p["written"]` 에 썼는지 적는다."""
    nid, issue = p["node"], WF._get(rm, p["node"])
    title, body = str(issue.get("subject") or "").strip(), issue.get("description") or ""
    now, after = _digest(title + "\0" + body), p["issue"]["after"]
    if now == p["stamp"]["after"]:
        log(f"일감 #{nid} 는 이미 새 글이다 — 쓰지 않는다")
        return None
    new_body = body if after["text"] == _text(body) else _with_text(body, after["text"])
    if now != p["stamp"]["before"] or _digest(after["title"] + "\0" + new_body) != p["stamp"]["after"]:
        return WF._refuse(log, f"일감 #{nid} 가 제안 뒤 바뀌었다 — 쓰지 않는다. 전후 보기부터 다시 한다")
    out = rm.update_issue(nid, subject=after["title"] if after["title"] != title else "",
                          description=new_body if new_body != body else "",
                          notes=f"웨이파인더 노드 갱신 — 맵 Root #{p['root']}: {p['reason']}")
    if str(out).startswith("[주의]"):
        return WF._stopped(log, f"일감 #{nid}", str(out), [], issue_written=False, retry=RETRY)
    p["written"] = True
    log(f"쓰기 — 일감 #{nid} 갱신")
    return None


def _renew_note(p: dict, cleared: list[str], user_answer: str) -> str:
    m, i = p["map"], p["issue"]
    lines = [f"노드 갱신 {MB.label(p['node'])} — {p['reason']}",
             f"제목: {m['before']['title']} → {m['after']['title']}",
             f"요약: {m['before']['summary'] or '없음'} → {m['after']['summary'] or '없음'}"]
    if i and i["before"]["title"] not in (m["before"]["title"], i["after"]["title"]):
        lines.append(f"일감 제목: {i['before']['title']} → {i['after']['title']}")
    if i and i["before"]["text"] != i["after"]["text"]:
        lines += ["", "일감 본문 전:", "", i["before"]["text"], "", "일감 본문 후:", "", i["after"]["text"], ""]
    lines.append("재검증으로 돌린 완료 노드: " + (", ".join(MB.label(x) for x in p["reverify"]) or "없음"))
    if cleared:
        lines.append("영향 판정 대기를 걷었다(완료 노드를 모두 다시 본다): " + " / ".join(cleared))
    return "\n".join([*lines, f"사용자 답: {user_answer}"])


@WF._root_locked
def apply_renew(root_id, proposal, *, user_answer, rm=None, logf=None, lock_root=None) -> dict:
    """동의한 갱신을 적용한다 — 일감 → Root 한 번. 제안 뒤 지도나 일감이 바뀌었으면 쓰지 않는다."""
    log = WF._log_of(logf)
    rid = WF._issue_id(root_id, "Root")
    if not str(user_answer or "").strip():
        return WF._refuse(log, "사용자 답(user_answer)이 없다 — 노드를 갱신하지 않는다")
    if not isinstance(proposal, dict) or not {"root", "node", "reason", "issue", "map", "reverify", "stamp"} <= set(proposal):
        return WF._refuse(log, "proposal 은 wayfinder_renew_propose_tool 응답의 proposal 그대로다")
    if proposal["root"] != rid:
        return WF._refuse(log, f"제안의 Root #{proposal['root']} ≠ #{rid}")
    p = {**proposal, "node": WF._node_ref(proposal["node"], "노드"), "written": False}
    busy, rm = WF._distributed_nodes(rid, rm, lock_root), WF._port(rm)
    rid, body, block = _open(rm, rid, log)
    why = _gate(rm, rid, block, p["node"], busy)
    if why:
        return WF._refuse(log, why)
    if _digest(body) != p["stamp"]["root"]:
        return WF._refuse(log, f"Root #{rid} 본문이 제안 뒤 바뀌었다 — 쓰지 않는다. 전후 보기부터 다시 한다")
    node, after = block.node(p["node"]), p["map"]["after"]
    node.title, node.summary = after["title"], after["summary"]
    for n in block.nodes:
        if n.state == WF.DONE:
            n.state = WF.REVERIFY
    cleared = [MB.pending_text(x) for x in block.pending]
    block.pending = []
    try:
        new = WF.compute_states(block)
        WF._map_call(MB.put, body, new)                        # 지도에 못 쓸 글이면 일감을 쓰기 전에 멈춘다
    except WF.WayfinderError as e:
        return WF._refuse(log, str(e))
    if p["issue"]:
        stop = _write_issue(rm, p, log)
        if stop:
            return stop
    try:
        WF._write_root(rm, rid, body, new, _renew_note(p, cleared, user_answer), log)
    except WF.WayfinderTransportError as e:
        return WF._stopped(log, "Root 본문", str(e), [], issue_written=p["written"], retry=RETRY)
    return {"ok": True, "id": p["node"], "issue_written": p["written"], "reverify": p["reverify"],
            "next": _next(rm, new, log), "log": log.lines}


def _next(rm, block: MB.MapBlock, log) -> dict:
    nxt = WF.next_action(block)
    if nxt["kind"] == "reverify":
        nxt = {**nxt, "options": ["wayfinder_renew_review_tool", *nxt["options"]],
               "say": f"{nxt['say']} · 여럿이면 wayfinder_renew_review_tool 로 표 하나에서 한 번에 확인한다"}
    try:
        return WF.with_title_gaps(nxt, WF.title_gaps(rm, block))
    except WF.WayfinderTransportError as e:
        log(f"[주의] 제목 대조를 못 했다 — {e}")
        return nxt


def _rows_problem(rows, want: list) -> tuple[dict, str]:
    """표의 행을 판정한다 → ({노드: (판정, 근거)}, 거절 사유)."""
    got: dict = {}
    for r in rows:
        if not isinstance(r, dict):
            return {}, "rows 항목은 {node, verdict, evidence} 다"
        nid = WF._node_ref(r.get("node"), "노드")
        evidence = " ".join(str(r.get("evidence") or "").split())
        if nid not in want:
            return {}, f"{MB.label(nid)} 는 재검증 상태의 노드가 아니다"
        if nid in got:
            return {}, f"{MB.label(nid)} 행이 겹친다"
        if r.get("verdict") not in (RIGHT, WRONG):
            return {}, f"{MB.label(nid)} 판정은 {RIGHT} 또는 {WRONG} 이다: {r.get('verdict')!r}"
        if not evidence:
            return {}, f"{MB.label(nid)} 근거가 없다"
        got[nid] = (r["verdict"], evidence)
    left = [x for x in want if x not in got]
    return got, f"표에 빠진 재검증 노드: {', '.join(MB.label(x) for x in left)}" if left else ""


@WF._root_locked
def review_table(root_id, rows=None, *, confirm=False, user_answer="", rm=None, logf=None, lock_root=None) -> dict:
    """재검증 노드를 표 하나로 판정한다. 행 없이 부르면 볼 노드를, `confirm=False` 면 미리보기를 준다(쓰기 0).

    `rows` 는 `{"node", "verdict": 맞음|틀림, "evidence"}` 이고 재검증 노드 전부를 담는다. 맞음은 Root 쓰기 한 번으로
    완료가 되고, 틀림은 재검증에 남아 기존 재작업(`wayfinder.rework`)으로 다시 연다.
    """
    log, rm = WF._log_of(logf), WF._port(rm)
    rid, body, block = _open(rm, root_id, log)
    if block.halt or block.restart:
        return WF._refuse(log, WF.restart_gate_why(block))
    nodes = sorted((n for n in block.nodes if n.state == WF.REVERIFY), key=lambda n: MB.id_key(n.id))
    if not nodes:
        return WF._refuse(log, f"Root #{rid} 지도에 재검증 노드가 없다")
    view = [{"id": n.id, "title": n.title, "type": n.type, "summary": n.summary, "deps": list(n.deps)} for n in nodes]
    if not rows:
        log(f"재검증 표 Root #{rid} — 볼 노드 {len(view)}개 · 쓰기 0건")
        return {"ok": True, "root_id": rid, "nodes": view, "log": log.lines,
                "say": "노드마다 결론이 아직 맞는지와 근거를 적어 rows 로 준다"}
    got, why = _rows_problem(rows, [n.id for n in nodes])
    if why:
        return WF._refuse(log, why)
    table = [{**v, "verdict": got[v["id"]][0], "evidence": got[v["id"]][1]} for v in view]
    wrong = [v["id"] for v in table if v["verdict"] == WRONG]
    if not confirm:
        log(f"재검증 표 미리보기 Root #{rid} — 맞음 {len(table) - len(wrong)} · 틀림 {len(wrong)} · 쓰기 0건")
        return {"ok": True, "root_id": rid, "table": table, "wrong": wrong, "log": log.lines,
                "say": "표를 사용자에게 보이고 동의를 받은 뒤 confirm=True 와 user_answer 로 다시 부른다"}
    if not str(user_answer or "").strip():
        return WF._refuse(log, "사용자 답(user_answer)이 없다 — 재검증 결과를 적지 않는다")
    for n in nodes:
        if got[n.id][0] == RIGHT:
            n.state = WF.DONE
    new = WF.compute_states(block)
    note = "\n".join([f"재검증 표 — 맞음 {len(table) - len(wrong)} · 틀림 {len(wrong)}", "",
                      *(f"* {MB.label(v['id'])} {v['title']}: {v['verdict']} — {v['evidence']}" for v in table), "",
                      f"사용자 답: {user_answer}"])
    try:
        WF._write_root(rm, rid, body, new, note, log)
    except WF.WayfinderTransportError as e:
        return WF._stopped(log, "Root 본문", str(e), [])
    nxt = _next(rm, new, log)
    say = nxt["say"] if not wrong else (
        "틀린 노드: " + ", ".join(MB.label(x) for x in wrong)
        + " — 사용자와 정한 뒤 wayfinder_rework_tool 로 그 일감을 다시 연다. 나머지는 완료로 돌아갔다")
    return {"ok": True, "root_id": rid, "table": table, "wrong": wrong, "say": say, "next": nxt, "log": log.lines}
