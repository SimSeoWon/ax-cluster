"""선택한 리뷰 항목을 문서별로 묶어 Redmine 일감을 만든다.

`#1268` — `subject` 를 주면 여러 문서를 일감 하나로 묶고, `issue` 를 주면 이미 있는 일감에 연결만 한다.
리뷰 대응 일감은 이 경로로만 만든다 — 일반 일감 생성은 본문 `Review-Items` 줄을 거절하고,
일감 착수는 본문 항목이 그 일감에 연결되지 않았으면 거절한다.

`#1281` — 사람이 확정한 건강도 H 번호(`H4`)도 받는다. 확정이 아니거나 다른 일감에 연결된 H 는 거절하고,
연결은 fix_index 가 아니라 건강도 저장소(`health_marks.link_issue`)에 남긴다.
"""
from __future__ import annotations

import re
import subprocess

from .. import redmine
from . import fix_index as FX

_HASH = re.compile(r"[0-9a-f]{7,40}")
_HEALTH = re.compile(r"^\s*[Hh](\d+)\s*$")
_PENDING = "review_ticket_pending"
# create_issue는 이 HTTP 오류와 POST 전의 입력 오류를 문자열로 돌려준다.
_REJECTED = {"HTTP 400", "HTTP 401", "HTTP 403", "HTTP 404", "HTTP 405",
             "HTTP 409", "HTTP 413", "HTTP 415", "HTTP 422", "HTTP 429"}


def _commit_title(repo, commit: str) -> str:
    """설정된 미러의 로컬 커밋만 읽는다."""
    try:
        result = subprocess.run(["git", "-C", str(repo), "log", "-1", "--format=%s",
                                 "--end-of-options", f"{commit}^{{commit}}", "--"],
                                capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def _title(paths, doc: dict, commit_title) -> str:
    commit = doc.get("commit") or ""
    if commit:
        return commit_title(paths.repo, commit) if _HASH.fullmatch(commit) else ""
    base, _, end = (doc.get("range") or "").partition("..")
    if not (_HASH.fullmatch(base) and _HASH.fullmatch(end)):
        return ""
    title = commit_title(paths.repo, end)
    if title:
        return title
    issue = doc.get("issue_id")
    prefix = f"일감 #{issue} " if type(issue) is int and issue > 0 else ""
    return f"{prefix}범위 {base[:12]}..{end[:12]}"


def _body(rows: list[dict]) -> str:
    # 리뷰의 줄바꿈을 접어 본문 안에 별도의 트레일러 줄이 생기지 않게 한다.
    lines = []
    for row in rows:
        filename = " ".join(str(row["file"]).split())
        line = " ".join(str(row["line"] or "").split())
        location = f"{filename}:{line}" if line else filename
        description = " ".join(row["description"].split())
        lines.append(f"- {row['id']} `{location}` — {description}")
        if row["recommendation"]:
            recommendation = " ".join(row["recommendation"].split())
            lines.append(f"  - 권장 수정: {recommendation}")
    ids = ", ".join(row["id"] for row in rows)
    guide = []
    if any(not row["id"].startswith("H") for row in rows):
        guide.append("수정한 항목만 해당 커밋의 `Fixes-Review:` 트레일러에 행 번호까지 적는다.")
    if any(row["id"].startswith("H") for row in rows):      # #1281 — H 는 트레일러 대상이 아니다
        guide.append("건강도 항목(H)은 `Fixes-Review:` 트레일러 대상이 아니다 — 고친 뒤 재검사로 정리한다.")
    lines.extend(["", *guide, "", f"Review-Items: {ids}"])
    return "\n".join(lines)


def _selection(items):
    groups, rejected = {}, []
    for raw in items:
        try:
            parsed = FX.parse_id(raw) if isinstance(raw, str) else None
        except ValueError:
            parsed = None
        if not parsed or parsed[0] != "R" or not (parsed[1] and parsed[2]):
            rejected.append({"item": raw, "reason": "리뷰 항목 번호는 R12-3 형식이어야 한다"})
            continue
        serial = f"R{parsed[1]}"
        item = f"{serial}-{parsed[2]}"
        groups.setdefault(serial, {})[item] = None
    return groups, rejected


def _split_health(items) -> tuple[list, list]:
    """`#1281` — 건강도 H 번호(`H4`)를 떼어 낸다(등장 순·중복 제거). 나머지는 R 규칙(`_selection`)으로 간다."""
    health, rest = [], []
    for raw in items:
        m = _HEALTH.match(raw) if isinstance(raw, str) else None
        if m is None:
            rest.append(raw)
        elif f"H{int(m.group(1))}" not in health:
            health.append(f"H{int(m.group(1))}")
    return health, rest


def _health_module(health):
    """H 연결의 읽기·쓰기 자리 — 검사가 대역을 넣지 않으면 `master.health_marks` 다."""
    if health is None:
        from .. import health_marks as health
    return health


def _health_rows(paths, ids, rejected, health, issue=None) -> tuple[list, list]:
    """`#1281` — 확정 H 만 `(연결할 번호, 본문 행)`. 확정 아님·다른 일감 연결은 `rejected` 에 싣는다.

    `issue` 를 주면 그 일감에 이미 연결된 번호는 `already` 로 따로 돌려준다(행 없음).
    """
    valid, rows, already = [], [], []
    for item in ids:
        got = health.linkable(paths, item, issue)
        if not got.get("ok"):
            rejected.append({"item": item, "reason": got.get("reason") or "확인하지 못했다"})
        elif got.get("already"):
            already.append(item)
        else:
            valid.append(item)
            rows.append({"id": item, "file": got["path"], "line": got.get("line") or "",
                         "description": f"[건강도] {got.get('description') or ''}", "recommendation": ""})
    return (valid, rows, already) if issue is not None else (valid, rows)


def _link_health(paths, ids, issue: int, by: str, health) -> list:
    """확정 H 에 일감 번호를 남긴다. 실패한 번호와 사유 목록(성공이면 빈 목록)."""
    failed = []
    for item in ids:
        got = health.link_issue(paths, item, issue, by=by or "create_review_tickets")
        if not got.get("ok"):
            failed.append({"item": item, "reason": got.get("reason") or "기록하지 못했다"})
    return failed


def _pending_serials(pending: dict) -> set:
    """미확인 생성 기록의 리뷰 문서 시리얼 — 묶음 키 'R1+R2' 는 시리얼로 쪼갠다 (#1274 R903-3·R906-4)."""
    return {part for key in pending for part in str(key).split("+") if part}


def _preview(paths, data, serial, items, rejected, commit_title):
    group = {"review": serial, "items": items}
    pending = data.get(_PENDING, {})
    if not isinstance(pending, dict) or serial in _pending_serials(pending):
        return {**group, "status": "pending", "reason": "이전 생성 결과를 Redmine에서 확인해야 한다"}
    doc = data["docs"].get(serial)
    if not doc or doc.get("kind") != "review":
        return {**group, "status": "failed", "reason": "색인에 없는 리뷰 문서"}

    links = {item: entry["issue"] for item, entry in data["status"].items()
             if item.startswith(f"{serial}-") and entry and entry.get("issue")}
    issue_ids = set(links.values())
    if len(issue_ids) > 1:
        return {**group, "status": "failed", "reason": "리뷰 문서에 서로 다른 일감이 연결돼 있다"}

    rows_by_id = {row["id"]: row for row in FX._review_items(paths.root, doc, serial, {})}
    valid_ids = []
    for item in items:
        if item in rows_by_id or item in links:
            valid_ids.append(item)
        else:
            rejected.append({"item": item, "reason": "리뷰 문서에서 항목을 찾을 수 없다"})
    if not valid_ids:
        return {**group, "status": "failed", "reason": "처리할 리뷰 항목을 찾을 수 없다"}

    group["items"] = valid_ids
    if issue_ids:
        return {**group, "status": "existing", "issue": next(iter(issue_ids)),
                "unlinked": [item for item in valid_ids if item not in links]}

    title = " ".join(_title(paths, doc, commit_title).split())
    if not title:
        return {**group, "status": "failed", "reason": "리뷰의 커밋 제목을 읽지 못했다"}
    return {**group, "status": "preview", "subject": f"[리뷰 대응] {serial} — {title}"[:250],
            "description": _body([rows_by_id[item] for item in valid_ids])}


def _preview_bundle(paths, data, groups: dict, rejected: list, subject: str, health=((), ())) -> dict:
    """`#1268` — 여러 리뷰 문서의 항목을 일감 하나로 묶는 미리보기. 제목은 사람이 준 `subject` 다.

    이미 일감이 연결된 항목은 묶지 않고 거절한다(그 일감에 이어 붙이려면 `issue` 연결을 쓴다).
    결론 난 항목(applied·dismissed)도 거절한다 — 사람의 결정을 덮지 않는다(#1169 · #1274 R903-1).
    """
    serials = sorted(groups)
    key = "+".join(serials + list(health[0]))                   # #1281 — 확정 H 도 묶는다
    group = {"review": key, "items": [item for ids in groups.values() for item in ids] + list(health[0])}
    pending = data.get(_PENDING, {})
    if not isinstance(pending, dict) or key in pending or any(s in _pending_serials(pending)
                                                              for s in serials + list(health[0])):
        return {**group, "status": "pending", "reason": "이전 생성 결과를 Redmine에서 확인해야 한다"}
    valid, rows = [], []
    for serial in serials:
        doc = data["docs"].get(serial)
        if not doc or doc.get("kind") != "review":
            rejected.extend({"item": item, "reason": "색인에 없는 리뷰 문서"} for item in groups[serial])
            continue
        rows_by_id = {row["id"]: row for row in FX._review_items(paths.root, doc, serial, {})}
        for item in groups[serial]:
            entry = data["status"].get(item) or {}
            linked, state = entry.get("issue"), entry.get("state", "open")
            if linked:
                rejected.append({"item": item, "reason": f"이미 일감 #{linked} 에 연결됐다 — 그 일감에 붙이려면 issue={linked}"})
            elif state in ("applied", "dismissed"):
                rejected.append({"item": item, "reason": f"결론 난 항목({state}) — 묶지 않는다"})
            elif item not in rows_by_id:
                rejected.append({"item": item, "reason": "리뷰 문서에서 항목을 찾을 수 없다"})
            else:
                valid.append(item)
                rows.append(rows_by_id[item])
    valid, rows = valid + list(health[0]), rows + list(health[1])
    if not valid:
        return {**group, "status": "failed", "reason": "처리할 리뷰 항목을 찾을 수 없다"}
    return {**group, "items": valid, "status": "preview", "subject": f"[리뷰 대응] {subject}"[:250],
            "description": _body(rows)}


def _skipped(raw) -> list[str]:
    """`skipped` 를 문자열 목록으로 — 목록·튜플만 펼치고, 문자열은 한 항목, 그 밖은 형식 오류 한 줄 (R891-1·R893-2)."""
    if not raw:
        return []
    if isinstance(raw, str):
        return [raw]
    if isinstance(raw, (list, tuple)):
        return [str(s) for s in raw]
    return [f"skipped 형식 오류 — {type(raw).__name__} {str(raw)[:80]}"]


def _with_pairs(paths, out: dict, items) -> dict:
    """`#1297` — 고른 R 항목의 짝 후보(같은 일감 다른 리뷰의 같은 지적·미결) 중 **고르지 않은 것**을
    `pairs`·`pairs_line` 으로 보인다. 선택 목록·생성·연결·`ok` 는 바꾸지 않는다. 짝이 없으면 그대로."""
    from . import review_pairs as RP
    picked = [str(i).strip() for i in items or () if str(i or "").strip().upper().startswith("R")]
    if not picked:
        return out
    got = RP.pairs_for(paths.root, picked, exclude=picked)
    line = RP.summary_line(got)
    if line:
        out["pairs"], out["pairs_line"] = got.get("pairs") or [], line
    return out


def link_review_items(paths, items, *, issue: int, confirm: bool = False, by: str = "",
                      issue_get=None, health=None) -> dict:
    """`#1268` — 이미 있는 일감에 리뷰 항목을 연결만 한다(새 일감 0). 기본은 미리보기다.

    연결 = `accepted` + 그 일감 번호. 결론 난 항목(applied·dismissed)과 다른 일감에 연결된 항목은
    덮지 않고 거절한다 — 사람의 결정을 덮지 않는다(`#1169` 상태 규칙).
    확정은 전부 아니면 무다(#1274 R903-2): 거절 항목이 하나라도 있으면 아무것도 저장하지 않고
    연결될 뻔한 항목은 `not_linked` 로 돌려준다 — `ok: false` 는 쓰기 0 이다.
    """
    preview = confirm is not True
    out = {"ok": False, "preview": preview, "issue": issue, "linked": [], "already": [], "rejected": []}
    hids, rest = _split_health(items)                   # #1281 — 확정 H 도 연결한다
    groups, out["rejected"] = _selection(rest)
    if not groups and not hids:
        return {**out, "reason": "연결할 리뷰 항목이 없다"}
    got = (issue_get or redmine.get_issue)(issue)
    if not isinstance(got, dict) or got.get("error") or not got.get("id"):
        why = got.get("error") if isinstance(got, dict) else ""
        return {**out, "reason": f"일감 #{issue} 을 Redmine 에서 확인하지 못했다{' — ' + str(why) if why else ''}"}
    hmod = _health_module(health) if hids else None
    hlink = []
    if hids:
        hlink, _, hal = _health_rows(paths, hids, out["rejected"], hmod, issue)
        out["linked"].extend(hlink)
        out["already"].extend(hal)
    with FX._locked(paths.root):
        data = FX.load(paths.root)
        for serial, ids in groups.items():
            doc = data["docs"].get(serial)
            if not doc or doc.get("kind") != "review":
                out["rejected"].extend({"item": item, "reason": "색인에 없는 리뷰 문서"} for item in ids)
                continue
            known = {row["id"] for row in FX._review_items(paths.root, doc, serial, {})}
            for item in ids:
                entry = data["status"].get(item) or {}
                state, linked = entry.get("state", "open"), entry.get("issue")
                if item not in known:
                    out["rejected"].append({"item": item, "reason": "리뷰 문서에서 항목을 찾을 수 없다"})
                elif linked == issue:
                    out["already"].append(item)
                elif linked:
                    out["rejected"].append({"item": item, "reason": f"다른 일감 #{linked} 에 연결돼 있다"})
                elif state in ("applied", "dismissed"):
                    out["rejected"].append({"item": item, "reason": f"결론 난 항목({state}) — 연결하지 않는다"})
                else:
                    out["linked"].append(item)
        if not preview and out["rejected"]:
            out["not_linked"], out["linked"] = out["linked"], []
            out["reason"] = f"거절 항목 {len(out['rejected'])}건 — 아무것도 연결하지 않았다(전부 아니면 무)"
        elif not preview and out["linked"]:
            # `#1289` — H 를 먼저 잇는다. 하나라도 실패하면 R 은 저장하지 않는다(전부 아니면 무 · 쓰기 0).
            # H 쓰기는 되돌리는 함수가 없어 앞서 성공한 H 는 남는다 — linked 에 그대로 드러낸다.
            failed = _link_health(paths, hlink, issue, by, hmod) if hlink else []
            if failed:
                bad = {row["item"] for row in failed}
                out["health_failed"] = failed
                out["not_linked"] = [item for item in out["linked"] if not item.startswith("H")]
                out["linked"] = [item for item in hlink if item not in bad]
                out["reason"] = (f"건강도 연결 실패 {len(failed)}건 — 리뷰 항목 {len(out['not_linked'])}건은 "
                                 "저장하지 않았다(전부 아니면 무)")
            else:
                entry = FX._status_entry("accepted", by=by, note=f"리뷰 대응 일감 #{issue}", issue=issue)
                for item in out["linked"]:
                    if not item.startswith("H"):        # H 는 건강도 저장소에 남긴다(#1281)
                        data["status"][item] = dict(entry)
                FX._save(paths.root, data)
    out["ok"] = not out["rejected"] and not out.get("health_failed") and bool(out["linked"] or out["already"])
    return _with_pairs(paths, out, items)


def _open_milestones(project: str, versions) -> list:
    """그 Redmine 프로젝트의 열린 버전 이름 (`#1183`). 조회 실패는 빈 목록이다."""
    try:
        got = (versions or (lambda p: redmine.list_versions(project=p)))(project) or []
    except Exception:                                    # noqa: BLE001 — 조회 실패 = 후보 없음
        got = []
    return [str(v.get("name")) for v in got
            if isinstance(v, dict) and v.get("name") and v.get("status", "open") == "open"]


def _recommend(names: list) -> str:
    """추천 = 이름에 「버그」가 든 열린 버전 중 마지막(Redmine 목록 순서상 최신). 없으면 빈 값 (`#1183`)."""
    hits = [n for n in names if "버그" in n]
    return hits[-1] if hits else ""


def _create_group(paths, data, group: dict, *, project: str, by: str, create, milestone: str = "",
                  health=None) -> dict:
    serial = group["review"]
    pending = data.setdefault(_PENDING, {})
    pending[serial] = {"items": group["items"], "project": project, "subject": group["subject"]}
    try:
        FX._save(paths.root, data)
    except OSError:
        return {**group, "status": "failed", "reason": "일감 생성 시도를 색인에 기록하지 못했다"}

    cause = ""
    try:
        created = create(group["subject"], group["description"], project=project, fixed_version=milestone)
    except Exception as e:                               # POST가 서버에 도달했는지 알 수 없다.
        created, cause = {}, f"{type(e).__name__}: {e}"[:200]     # R700-5 — 원인을 남긴다
    result = created if isinstance(created, dict) else {}
    issue, error = result.get("id"), result.get("error")
    # R711-1 — create_issue 는 마일스톤 해석이 실패하면 그 필드만 빼고 만든 뒤 사유를 skipped 에 싣는다
    skipped = _skipped(result.get("skipped"))
    if type(issue) is not int or issue <= 0:
        if not (isinstance(error, str) and (error in _REJECTED or error.startswith("API 키가 없다"))):
            cause = cause or (str(error)[:200] if error else "")
            if cause:
                pending[serial]["cause"] = cause
                try:
                    FX._save(paths.root, data)
                except OSError:
                    pass                                 # 예약은 이미 기록됐다 — 원인은 응답으로 남는다
            return {**group, "status": "pending",
                    "reason": "생성 결과를 Redmine에서 확인해야 한다" + (f" — {cause}" if cause else "")}
    else:
        entry = FX._status_entry("accepted", by=by, note=f"리뷰 대응 일감 #{issue}", issue=issue)
        for item in group["items"]:
            if not item.startswith("H"):                # H 는 건강도 저장소에 남긴다(#1281)
                data["status"][item] = entry

    # POST 결과가 확실할 때만 예약을 해제한다. 성공한 묶음의 항목은 한 번에 기록한다.
    del pending[serial]
    if not pending:
        del data[_PENDING]
    try:
        FX._save(paths.root, data)
    except OSError:
        out = {**group, "status": "pending", "reason": "최종 색인 기록 실패 — Redmine 결과 확인 필요"}
        if type(issue) is int and issue > 0:
            out["issue"] = issue
        if skipped:
            out["skipped"] = skipped
        return out
    if type(issue) is int and issue > 0:
        hids = [item for item in group["items"] if item.startswith("H")]
        failed = _link_health(paths, hids, issue, by, _health_module(health)) if hids else []
        return {**group, "status": "created", "issue": issue, **({"skipped": skipped} if skipped else {}),
                **({"health_failed": failed} if failed else {})}
    return {**group, "status": "failed", "reason": f"Redmine 생성 거절: {error}"}


def _preview_health(paths, data, item: str, rejected: list, health) -> dict:
    """`#1281` — 확정 H 하나를 일감 하나로 만드는 미리보기."""
    group = {"review": item, "items": [item]}
    pending = data.get(_PENDING, {})
    if not isinstance(pending, dict) or item in _pending_serials(pending):
        return {**group, "status": "pending", "reason": "이전 생성 결과를 Redmine에서 확인해야 한다"}
    valid, rows = _health_rows(paths, [item], rejected, health)
    if not valid:
        return {**group, "status": "failed", "reason": "처리할 건강도 항목이 없다"}
    return {**group, "status": "preview", "subject": f"[건강도 대응] {item} — {rows[0]['file']}"[:250],
            "description": _body(rows)}


def create_review_tickets(paths, items, *, confirm: bool = False, by: str = "", milestone: str = "",
                          subject: str = "", issue: int = 0, create=None, project_lookup=None,
                          commit_title=None, versions=None, issue_get=None, health=None) -> dict:
    """선택 항목의 미리보기를 돌려주고, 확인된 요청에서만 일감을 만들고 색인을 갱신한다.

    `#1183` — 일감은 사람이 고른 마일스톤에 속한다. 미리보기는 그 Redmine 프로젝트의 열린 버전
    (`milestones`)과 추천(`milestone_recommended`, 이름에 「버그」)을 싣는다. 생성은 `milestone` 이
    비었거나 열린 버전이 아니면 쓰기 0 으로 거절한다 — 묻지 않고 만드는 것을 코드가 막는다.

    `#1268` — `subject` 를 주면 여러 리뷰 문서의 항목을 그 제목의 일감 **하나**로 묶는다(`groups` 1개).
    `issue` 를 주면 새 일감 없이 그 일감에 항목을 연결만 한다(`link_review_items`).
    """
    subject = " ".join(str(subject or "").split())
    if not isinstance(items, (list, tuple)) or not items:       # #1274 R906-5 — issue 연결보다 먼저
        out = {"ok": False, "preview": confirm is not True, "rejected": [], "reason": "선택한 리뷰 항목이 없다"}
        # #1305 R923-1 — 생성 경로의 반환 키를 유지한다(연결 경로는 그 응답 모양 그대로)
        return out if issue else {**out, "redmine_project": "", "groups": []}
    if issue:
        if type(issue) is not int or issue <= 0:
            return {"ok": False, "preview": confirm is not True, "reason": f"issue 는 양의 일감 번호다 (받은 값 {issue!r})"}
        if subject:
            return {"ok": False, "preview": confirm is not True, "reason": "subject(묶음 생성)와 issue(연결)는 함께 줄 수 없다"}
        return link_review_items(paths, items, issue=issue, confirm=confirm, by=by, issue_get=issue_get,
                                 health=health)
    preview = confirm is not True
    out = {"ok": False, "preview": preview, "redmine_project": "", "groups": [], "rejected": []}
    project = (project_lookup or redmine.project_of)(paths.name)
    if not project:
        return {**out, "reason": "대상 프로젝트의 Redmine 매핑이 없다"}
    out["redmine_project"] = project
    names = _open_milestones(project, versions)
    out["milestones"], out["milestone_recommended"] = names, _recommend(names)
    milestone = str(milestone or "").strip()
    if not preview:
        if not milestone:
            return {**out, "reason": "마일스톤이 없다 — 미리보기의 milestones 중 하나를 사람에게 물어 milestone 으로 싣는다"}
        if milestone not in names:
            return {**out, "reason": f"열린 버전이 아니다: {milestone!r} — 후보 {names or '없음(조회 실패 또는 열린 버전 없음)'}"}
        out["milestone"] = milestone
    hids, rest = _split_health(items)                   # #1281 — 확정 H 는 건강도 저장소로 확인한다
    groups, out["rejected"] = _selection(rest)
    hmod = _health_module(health) if hids else None
    title = commit_title or _commit_title
    if subject and (groups or hids):
        with FX._locked(paths.root):
            data = FX.load(paths.root)
            hrows = _health_rows(paths, hids, out["rejected"], hmod) if hids else ((), ())
            group = _preview_bundle(paths, data, {s: list(ids) for s, ids in groups.items()},
                                    out["rejected"], subject, hrows)
            if not preview and group["status"] == "preview":
                group = _create_group(paths, data, group, project=project, by=by,
                                      create=create or redmine.create_issue, milestone=milestone, health=hmod)
        out["groups"].append(group)
    elif preview:
        data = FX.load(paths.root)
        out["groups"] = [_preview(paths, data, serial, list(ids), out["rejected"], title)
                         for serial, ids in groups.items()]
        out["groups"] += [_preview_health(paths, data, item, out["rejected"], hmod) for item in hids]
    else:
        for serial, ids in groups.items():
            with FX._locked(paths.root):
                data = FX.load(paths.root)
                group = _preview(paths, data, serial, list(ids), out["rejected"], title)
                if group["status"] == "preview":
                    group = _create_group(paths, data, group, project=project, by=by,
                                          create=create or redmine.create_issue, milestone=milestone)
            out["groups"].append(group)
        for item in hids:
            with FX._locked(paths.root):
                data = FX.load(paths.root)
                group = _preview_health(paths, data, item, out["rejected"], hmod)
                if group["status"] == "preview":
                    group = _create_group(paths, data, group, project=project, by=by,
                                          create=create or redmine.create_issue, milestone=milestone, health=hmod)
            out["groups"].append(group)
    out["ok"] = not out["rejected"] and all(group["status"] not in ("failed", "pending")
                                            and not group.get("health_failed") for group in out["groups"])
    # R711-1 — 마일스톤 등이 붙지 않은 일감을 최상위에서도 알린다(최상위 milestone 은 요청값이다)
    unattached = [f"{g['review']} #{g.get('issue')}: {s}" for g in out["groups"] for s in g.get("skipped") or ()]
    if unattached:
        out["skipped"] = unattached
    return _with_pairs(paths, out, items)
