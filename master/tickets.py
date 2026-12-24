"""티켓 발행·노트 (`#1376`) — 양식(`ticket_block`)으로 Redmine 일감을 만들고 끊긴 발행을 이어 쓴다.

티켓마다 고유 키를 본문 표지에 넣는다. 같은 키의 티켓이 있으면(닫힌 것 포함) 새로 만들지 않고 그 번호를
돌려주며 본문은 덮어쓰지 않는다 — 사람이 고친 글이 남는다. 여러 장은 차례로 부르고, 도중에 멈췄으면 처음부터
다시 부르면 빠진 것만 생긴다. 찾을 수 없거나 애매하면 만들지 않고 멈춘다.

[주의] Redmine 에는 키 중복을 막는 장치가 없다 — 같은 키를 두 곳에서 **동시에** 발행하지 않는다.
웨이파인더 노드 일감도 `create` 를 쓴다. 분산 작업 코드(`work`)는 import 하지 않는다.
"""
from __future__ import annotations

import sys

from master import cycle_block as CB
from master import ticket_block as TB

CLOSED = "완료"                      # 이 Redmine 에서 닫힌 상태는 이것뿐이다 (`redmine.CLOSED_STATUS_NAME`)


def _port(rm):
    if rm is None:
        from master import redmine
        return redmine
    return rm


def _stderr(line: str) -> None:
    print(line, file=sys.stderr, flush=True)


def create(rm, title: str, body: str, *, parent_id=None, version: str = "",
           project: str = "") -> tuple[int | None, str, list[str]]:
    """일감 하나를 만든다 → (번호, 실패 사유, 생략 사유).

    부모가 붙지 않았으면 번호와 함께 실패 사유를 준다 — 일감은 이미 생겼다.
    """
    kwargs = {"fixed_version": version, "parent_issue_id": parent_id}
    if project:
        kwargs["project"] = project
    got = rm.create_issue(title, body, **kwargs)
    if not isinstance(got, dict):
        return None, "응답 형식이 아니다", []
    if got.get("error"):
        return None, str(got["error"]), []
    try:
        iid = int(got["id"])
    except (KeyError, TypeError, ValueError):
        return None, f"응답에 id 가 없다: {got!r}", []
    skipped = list(got.get("skipped") or [])
    if any("부모" in s for s in skipped):
        return iid, "부모가 붙지 않았다 — " + "; ".join(skipped), skipped
    return iid, "", skipped


def find(rm, text: str, *, project: str = "") -> tuple[list[dict], str]:
    """본문에 `text` 가 든 일감(닫힌 것 포함) → (목록, 실패 사유)."""
    got = rm.find_issues(text, project=project)
    if isinstance(got, dict) and not got.get("error") and isinstance(got.get("issues"), list):
        return got["issues"], ""
    return [], str(got.get("error") if isinstance(got, dict) else "") or "응답 형식이 아니다"


def _same_key(rm, kind: str, key: str, project: str) -> tuple[list[dict], str]:
    rows, why = find(rm, f"kind={kind} key={key} -->", project=project)
    hits = []
    for row in rows:
        try:
            if TB.marker(row["description"]) == TB.Marker(kind, key):
                hits.append(row)
        except TB.TicketError as e:
            return [], f"#{row['id']} 본문에 같은 키가 있는데 표지가 깨졌다 — {e}"
    return hits, why


def publish(ticket: TB.Parent | TB.Child, *, title: str, project: str, version: str = "", parent_id=None,
            rm=None, logf=None) -> dict:
    """티켓 한 장을 발행한다. 같은 키가 이미 있으면 그 번호를 돌려준다.

    성공은 `{ok, id, reused, skipped}`, 실패는 `{ok: False, step, why, id, candidates}` 다. 실패인데 `id` 가
    있으면 그 일감은 이미 생긴 것이다. `project` 는 Redmine 식별자이고 비우면 거절한다(`#293`). 하위 티켓은
    `parent_id` 가 필수다. 새로 만든 티켓은 다시 읽어 부모와 내용이 보낸 것과 같은지 확인한다.
    """
    log = logf or _stderr
    rm = _port(rm)
    child = isinstance(ticket, TB.Child)
    kind = "child" if child else "parent"

    def stop(step: str, why: str, iid=None, candidates=()) -> dict:
        log(f"[tickets] 중단 {step} — {kind} {ticket.key}: {why}" + (f" (이미 생긴 일감 #{iid})" if iid else ""))
        return {"ok": False, "step": step, "why": why, "id": iid, "candidates": list(candidates)}

    if not (project or "").strip():
        return stop("입력", "프로젝트가 비었다 — 다른 프로젝트로 대신하지 않는다")
    if not (title or "").strip():
        return stop("입력", "제목이 비었다")
    if type(parent_id) is not int and (child or parent_id is not None):
        return stop("입력", f"부모 일감 번호가 아니다: {parent_id!r}")
    try:
        body = TB.render(ticket)
    except TB.TicketError as e:
        return stop("양식", str(e))
    hits, why = _same_key(rm, kind, ticket.key, project)
    if why:
        return stop("조회", why)
    if len(hits) > 1:
        ids = [h["id"] for h in hits]
        return stop("중복", "같은 키의 티켓이 둘 이상이다: " + ", ".join(f"#{i}" for i in ids), None, ids)
    if hits:
        iid, parent = hits[0]["id"], hits[0]["parent"]
        if parent != parent_id:
            return stop("부모", f"#{iid} 의 부모가 다르다 — 지금 {parent}, 필요 {parent_id}", iid)
        log(f"[tickets] 이어 씀 #{iid} — {kind} {ticket.key}")
        return {"ok": True, "id": iid, "reused": True, "skipped": []}

    iid, why, skipped = create(rm, title, body, parent_id=parent_id, version=version, project=project)
    if why:
        return stop("부모" if iid else "생성", why, iid)
    got = rm.get_issue(iid)
    if not isinstance(got, dict) or got.get("error"):
        return stop("확인", f"만든 일감을 다시 읽지 못했다 — {(got or {}).get('error')}", iid)
    if got.get("parent") != parent_id:
        return stop("부모", f"부모가 붙지 않았다 — 지금 {got.get('parent')}, 필요 {parent_id}", iid)
    try:
        same = TB.parse(got.get("description") or "") == TB.parse(body)
    except TB.TicketError as e:
        return stop("확인", f"만든 일감의 본문을 읽지 못했다 — {e}", iid)
    if not same:
        return stop("확인", "만든 일감의 본문이 보낸 것과 다르다", iid)
    log(f"[tickets] 생성 #{iid} — {kind} {ticket.key}" + (f" · 생략 {'; '.join(skipped)}" if skipped else ""))
    return {"ok": True, "id": iid, "reused": False, "skipped": skipped}


def usable_parent(issue_id: int, *, project: str, key: str = "", rm=None) -> tuple[dict, str]:
    """이미 있는 일감을 부모로 쓸 수 있나 → (읽은 일감, 못 쓰는 사유). 쓰지 않는다 (`#1396`).

    분산 작업이 이미 있으면 거절한다. 같은 `key` 이거나, 시작하기 전에 취소돼 하위 일감이 없으면 쓸 수 있다.
    """
    rm = _port(rm)
    got = rm.get_issue(issue_id)
    if not isinstance(got, dict) or got.get("error"):
        return {}, f"#{issue_id} 을 읽지 못했다 — {(got or {}).get('error') or '응답 형식이 아니다'}"
    body = got.get("description") or ""
    if got.get("status") == CLOSED:
        return got, f"#{issue_id} 은 이미 닫혔다"
    where = rm.project_identifier(got.get("project_id"))
    if where != project:
        return got, f"#{issue_id} 의 Redmine 프로젝트가 다르다 — 지금 {where or '모름'}, 필요 {project}"
    try:
        mark, section = TB.marker(body), CB.read(body)
        own = TB.work_at(TB._lf(body).split("\n")) is not None
    except TB.TicketError as e:
        return got, f"#{issue_id} 의 분산 작업 영역이 깨졌다 — {e}"
    if mark is None and section is None:
        return got, ""
    if not own:
        return got, f"#{issue_id} 은 이미 다른 분산 작업의 티켓이다"
    if key and mark == TB.Marker("parent", key):
        return got, ""
    if section and any(c.works or c.state != CB.CANCELLED for c in section.cycles):
        return got, f"#{issue_id} 에 이미 분산 작업이 있다 — 사이클 {section.cycles[-1].no} 「{section.cycles[-1].state}」"
    return got, ""


def adopt(ticket: TB.Parent, issue_id: int, *, project: str, rm=None, logf=None) -> dict:
    """이미 있는 일감의 본문에 부모 티켓 영역만 더한다 → `publish` 와 같은 모양 (`#1396`)."""
    log = logf or _stderr
    rm = _port(rm)

    def stop(step: str, why: str) -> dict:
        log(f"[tickets] 중단 {step} — parent {ticket.key} → #{issue_id}: {why}")
        return {"ok": False, "step": step, "why": why, "id": None, "candidates": []}

    issue, why = usable_parent(issue_id, project=project, key=ticket.key, rm=rm)
    if why:
        return stop("부모", why)
    before = issue.get("description") or ""
    done = {"ok": True, "id": issue_id, "reused": True, "skipped": []}
    try:
        if TB.marker(before) == TB.Marker("parent", ticket.key):
            log(f"[tickets] 이어 씀 #{issue_id} — parent {ticket.key}")
            return done
        after = TB.embed(before, ticket)
    except TB.TicketError as e:
        return stop("양식", str(e))
    said = str(rm.update_issue(issue_id, description=after))
    if said.startswith("[주의]"):
        return stop("쓰기", said)
    now = rm.get_issue(issue_id)
    if not isinstance(now, dict) or TB._lf(now.get("description") or "").strip() != TB._lf(after).strip():
        return stop("확인", "쓴 뒤 다시 읽은 본문이 다르다")
    log(f"[tickets] 부모로 씀 #{issue_id} — parent {ticket.key}")
    return {**done, "reused": False}


def note(issue_id: int, text: str, *, rm=None, logf=None) -> dict:
    """티켓에 노트 하나를 남긴다 → `{ok, why}`. 빈 글은 보내지 않는다."""
    log = logf or _stderr
    if not (text or "").strip():
        return {"ok": False, "why": "노트가 비었다"}
    out = str(_port(rm).update_issue(issue_id, notes=text))
    ok = not out.startswith("[주의]")
    log(f"[tickets] 노트 #{issue_id} — {'남김' if ok else out}")
    return {"ok": ok, "why": "" if ok else out}
