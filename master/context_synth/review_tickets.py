"""선택한 리뷰 항목을 문서별로 묶어 Redmine 일감을 만든다."""
from __future__ import annotations

import re
import subprocess

from .. import redmine
from . import fix_index as FX

_HASH = re.compile(r"[0-9a-f]{7,40}")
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
    lines.extend(["", "수정한 항목만 해당 커밋의 `Fixes-Review:` 트레일러에 행 번호까지 적는다.",
                  "", f"Review-Items: {ids}"])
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


def _preview(paths, data, serial, items, rejected, commit_title):
    group = {"review": serial, "items": items}
    pending = data.get(_PENDING, {})
    if not isinstance(pending, dict) or serial in pending:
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


def _create_group(paths, data, group: dict, *, project: str, by: str, create, milestone: str = "") -> dict:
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
    skipped = [str(s) for s in result.get("skipped") or ()]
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
        return {**group, "status": "created", "issue": issue, **({"skipped": skipped} if skipped else {})}
    return {**group, "status": "failed", "reason": f"Redmine 생성 거절: {error}"}


def create_review_tickets(paths, items, *, confirm: bool = False, by: str = "", milestone: str = "",
                          create=None, project_lookup=None, commit_title=None, versions=None) -> dict:
    """선택 항목의 미리보기를 돌려주고, 확인된 요청에서만 일감을 만들고 색인을 갱신한다.

    `#1183` — 일감은 사람이 고른 마일스톤에 속한다. 미리보기는 그 Redmine 프로젝트의 열린 버전
    (`milestones`)과 추천(`milestone_recommended`, 이름에 「버그」)을 싣는다. 생성은 `milestone` 이
    비었거나 열린 버전이 아니면 쓰기 0 으로 거절한다 — 묻지 않고 만드는 것을 코드가 막는다.
    """
    preview = confirm is not True
    out = {"ok": False, "preview": preview, "redmine_project": "", "groups": [], "rejected": []}
    if not isinstance(items, (list, tuple)) or not items:
        return {**out, "reason": "선택한 리뷰 항목이 없다"}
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
    groups, out["rejected"] = _selection(items)
    title = commit_title or _commit_title
    if preview:
        data = FX.load(paths.root)
        out["groups"] = [_preview(paths, data, serial, list(ids), out["rejected"], title)
                         for serial, ids in groups.items()]
    else:
        for serial, ids in groups.items():
            with FX._locked(paths.root):
                data = FX.load(paths.root)
                group = _preview(paths, data, serial, list(ids), out["rejected"], title)
                if group["status"] == "preview":
                    group = _create_group(paths, data, group, project=project, by=by,
                                          create=create or redmine.create_issue, milestone=milestone)
            out["groups"].append(group)
    out["ok"] = not out["rejected"] and all(group["status"] not in ("failed", "pending")
                                            for group in out["groups"])
    # R711-1 — 마일스톤 등이 붙지 않은 일감을 최상위에서도 알린다(최상위 milestone 은 요청값이다)
    unattached = [f"{g['review']} #{g.get('issue')}: {s}" for g in out["groups"] for s in g.get("skipped") or ()]
    if unattached:
        out["skipped"] = unattached
    return out
