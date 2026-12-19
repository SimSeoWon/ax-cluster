"""건강도 H 번호의 상태·검토·일감 연결 — 저장된 예측 읽기·확정/오판/고침·연결 H 재검사 판정

`#1280` H8 분리. 호출부는 이 모듈을 직접 쓴다(`#1285` — `health_check` 재노출 철거).
"""
from __future__ import annotations

import hashlib
import re

from . import diagnostic_store as store
from .context_search.paths import ProjectPaths
from .health_common import (HealthError, REVIEW_SEVERITIES, REVIEW_VERDICTS, STATE_LABEL, SUSPECT_AT, _git, _same_content,
                            _tree, log, setting)


def _state(mark: dict | None, run_id: str, unchanged: bool) -> str:
    """확정은 사람이 바꿀 때까지, 오판은 코드가 바뀔 때까지, 고침은 다시 검사할 때까지 남는다."""
    if mark:
        state = mark["state"]
        if (state == "accepted" or (state == "applied" and mark["run_id"] == run_id)
                or (state == "dismissed" and unchanged)):
            return state
    return "open"


def _suspected(paths: ProjectPaths, targets: list | None = None, git=_git, *, include_hidden=False) -> tuple:
    """`(HEAD, 지금 있는 대상, 대상 → 검사 기록)`. 지적 하나가 클래스 또는 파일 전체의 H 번호를 가진다.

    검사 뒤 파일이 바뀌었으면 `stale` 이다 — 조금 고쳤다고 나아진 것은 아니므로 의심은 계속 보인다.
    사용자가 오판으로 정한 것은 그 파일이 바뀔 때까지 뺀다. 확정한 것은 검사 결과와 상관없이 남는다(`#1116`).
    """
    got = store.latest_checked(paths, setting("RULE_VERSION"))
    head = git(paths.repo, "rev-parse", "--verify", "HEAD^{commit}").strip()
    now = _tree(paths, head, git)
    now = {t: now[t] for t in (got if targets is None else targets) if t in now}
    same = _same_content(paths, now, git)
    if not now.keys() & got.keys():
        return head, sorted(now), {}
    numbers, decided, reviews = store.numbers(paths), store.marks(paths), store.reviews(paths)
    units: dict[str, dict[str, int]] = {}
    for (path, unit), number in numbers.items():
        if path in now:
            units.setdefault(path, {})[unit] = number
    out = {}
    for path in sorted(now.keys() & got.keys()):
        r = got[path]
        current = {f["unit"]: f for f in r["findings"] if f["verdict"]}
        findings = []
        for unit, number in units.get(path, {}).items():
            mark = decided.get((path, unit))
            unchanged = bool(mark and mark["state"] == "dismissed" and same(path, mark["revision"]))
            state = _state(mark, r["run_id"], unchanged)
            finding = current.get(unit)
            source_revision = r["revision"]
            if not finding and mark and state in ("accepted", "applied", "dismissed"):
                finding = next(iter(mark["findings"]), None)
                if finding:
                    source_revision = finding.get("source_revision", mark["revision"])
            if not finding:
                continue
            if state == "dismissed" and not include_hidden:
                continue
            label = f"H{number}"
            name = unit or path
            if state == "accepted":
                say = f"{label} {name} 의 코드베이스가 망가졌다 [{finding['score']:g}]"
            else:
                say = f"{name} 의 코드베이스가 망가진 것으로 의심 [{finding['score']:g}]"
            finding_id = hashlib.sha256(f"{path}\0{unit}".encode()).hexdigest()[:10]
            entry = {**finding, "id": finding_id, "label": label, "number": number,
                     "status": state, "state": STATE_LABEL[state], "say": say, "source_revision": source_revision}
            review = reviews.get((path, unit))
            if review:
                entry["review"] = {**review, "stale": review["revision"] != head,
                                   "verdict_label": REVIEW_VERDICTS[review["verdict"]],
                                   "severity_label": REVIEW_SEVERITIES.get(review["severity"])}
            if mark and mark.get("issue"):
                entry["issue"] = mark["issue"]                 # #1281 — 대응 일감
            if include_hidden:
                entry["mark_id"] = mark["id"] if mark else None
            findings.append(entry)
        out[path] = {"path": path, "run_id": r["run_id"], "revision": r["revision"][:12],
                     "stale": not same(path, r["revision"]), "findings": findings}
    return head, sorted(now), out


def suspects(paths: ProjectPaths, *, git=_git) -> dict:
    """저장된 의심을 프로젝트 전체로 모아 확정한 것부터, 망가진 정도가 큰 순서로 보인다(`#1107`). 검사는 실행하지 않는다."""
    head, targets, got = _suspected(paths, None, git)
    files = sorted((x for x in got.values() if x["findings"]),
                   key=lambda x: (not any(f["status"] == "accepted" for f in x["findings"]),
                                  -max(f["score"] for f in x["findings"])))
    out = {"summary": f"검사 기록이 있는 파일 {len(targets)}개 중 {len(files)}개 의심 · 확정 "
                      f"{sum(f['status'] == 'accepted' for x in files for f in x['findings'])}개 · "
                      f"검사 뒤 바뀐 것 {sum(x['stale'] for x in files)}개",
           "files": files, "note": "검사한 파일만 보인다 — 목록에 없는 파일이 정상이라는 뜻은 아니다. 확정은 사람만 한다"}
    log(f"의심 목록 {paths.name} @ {head[:12]} · {out['summary']}")
    return out


def _number(serial) -> int:
    m = re.fullmatch(r"\s*[Hh]?(\d+)\s*", str(serial))
    if not m:
        raise HealthError(f"H 번호 형식이 아니다: {serial!r} (예: H12)")
    return int(m.group(1))


def _lookup(paths: ProjectPaths, serial, git=_git) -> tuple:
    """`(HEAD, 대상 기록, 클래스 지적)` — 지금 H 번호로 읽을 수 있는 기록."""
    n = _number(serial)
    target = next((path for (path, _), k in store.numbers(paths).items() if k == n), None)
    if target is None:
        raise HealthError(f"H{n} 는 없는 번호다")
    head, _, got = _suspected(paths, [target], git, include_hidden=True)
    record = got.get(target, {})
    finding = next((f for f in record.get("findings", ()) if f["number"] == n), None)
    if finding is None:
        raise HealthError(f"H{n} ({target}) 는 지금 리비전에 없거나 지금 기준의 의심 기록이 없다")
    return head, record, finding


def set_state(paths: ProjectPaths, serial, state: str, *, note: str = "", by: str = "", branch: str = "",
              commit: str = "", git=_git) -> dict:
    """사람이 정한 상태를 H 번호로 남긴다(`#1116`). 거절은 `ok:false` + 사유다.

        accepted  확정 — 이유 필수. 고칠 때까지 남는다
        dismissed 오판 — 이유 필수. 그 코드가 바뀔 때까지 목록에서 빠진다
        applied   수정 완료 — 확정한 것만. 다시 검사하면 그 결과를 따른다
        open      되돌리기 — H 번호의 사람 상태를 초기화한다
    """
    if state not in STATE_LABEL:
        return {"ok": False, "reason": f"H 번호의 상태는 {' · '.join(STATE_LABEL)} 중 하나다 (받은 값 {state!r})"}
    if state in ("accepted", "dismissed") and not note.strip():
        return {"ok": False, "reason": f"{state} 는 이유(note)가 필요하다"}
    if not by.strip():
        return {"ok": False, "reason": "누가 정했는지(by)가 필요하다"}
    try:
        head, record, finding = _lookup(paths, serial, git)
    except HealthError as e:
        return {"ok": False, "reason": str(e)}
    label, target = finding["label"], record["path"]
    if state == "applied" and finding["status"] != "accepted":
        return {"ok": False, "reason": f"{label} 는 확정되지 않았다 — 확정한 것만 고친다"}
    evidence = {k: finding[k] for k in ("unit", "score", "verdict", "line", "detail", "family", "source_revision")}
    if not store.mark(paths, target, finding["unit"], state, run_id=record["run_id"], revision=head,
                      findings=[evidence], note=note, by=by, previous=finding["mark_id"], branch=branch, commit=commit):
        return {"ok": False, "reason": f"{label} 상태가 바뀌었다. 다시 조회한 뒤 결정한다"}
    log(f"상태 {paths.name} · {label} {target} → {STATE_LABEL[state]} · {by.strip()[:40]} · {note.strip()[:120]}")
    return {"ok": True, "id": label, "path": target, "state": state}


def linkable(paths: ProjectPaths, serial, issue: int | None = None, *, git=_git) -> dict:
    """확정 H 를 대응 일감에 연결할 수 있는지 본다(`#1281`, 읽기만).

    확정이 아니거나 다른 일감에 연결돼 있으면 `ok: false` 와 사유다. 같은 일감에 이미 연결돼 있으면
    `already: true` 다. `issue` 를 비우면 새 일감을 만들 자리로 본다.
    """
    try:
        _, record, finding = _lookup(paths, serial, git)
    except HealthError as e:
        return {"ok": False, "reason": str(e)}
    label, linked = finding["label"], finding.get("issue")
    out = {"id": label, "path": record["path"], "unit": finding["unit"], "issue": linked,
           "status": finding["status"], "description": finding["detail"], "line": finding["line"]}
    if finding["status"] != "accepted":
        return {**out, "ok": False, "reason": f"{label} 는 {finding['state']} 상태다 — 확정한 것만 일감으로 만든다"}
    if linked and linked != issue:
        return {**out, "ok": False, "reason": f"{label} 는 다른 일감 #{linked} 에 연결돼 있다"}
    return {**out, "ok": True, "already": bool(linked and linked == issue)}


def link_issue(paths: ProjectPaths, serial, issue: int, *, by: str, git=_git) -> dict:
    """확정 H 에 대응 일감 번호를 남긴다(`#1281`). 상태는 확정 그대로다. 거절은 `ok: false` + 사유다."""
    if type(issue) is not int or issue <= 0:
        return {"ok": False, "reason": f"issue 는 양의 일감 번호다 (받은 값 {issue!r})"}
    if not by.strip():
        return {"ok": False, "reason": "누가 연결했는지(by)가 필요하다"}
    try:
        head, record, finding = _lookup(paths, serial, git)
    except HealthError as e:
        return {"ok": False, "reason": str(e)}
    check = linkable(paths, serial, issue, git=git)
    if not check["ok"] or check["already"]:
        return check
    evidence = {k: finding[k] for k in ("unit", "score", "verdict", "line", "detail", "family", "source_revision")}
    if not store.mark(paths, record["path"], finding["unit"], "accepted", run_id=record["run_id"], revision=head,
                      findings=[evidence], note=f"리뷰 대응 일감 #{issue}", by=by, previous=finding["mark_id"],
                      issue=issue):
        return {"ok": False, "reason": f"{finding['label']} 상태가 바뀌었다. 다시 조회한 뒤 연결한다"}
    log(f"연결 {paths.name} · {finding['label']} {record['path']} → 일감 #{issue} · {by.strip()[:40]}")
    return {"ok": True, "id": finding["label"], "path": record["path"], "issue": issue}


def linked_for_issue(paths: ProjectPaths, issue: int) -> dict:
    """`#1282` — 이 일감에 연결된 확정 H(읽기만). `{ok, items:[{id, path, unit, score}], paths}` · 실패는 `ok: false`."""
    try:
        numbers, decided = store.numbers(paths), store.marks(paths)
    except Exception as e:                              # noqa: BLE001 — 마감은 이 실패로 막히지 않는다
        return {"ok": False, "reason": f"건강도 기록을 못 읽었다 — {type(e).__name__}: {e}"}
    items = []
    for (path, unit), mark in decided.items():
        if mark.get("issue") != issue or mark["state"] != "accepted" or (path, unit) not in numbers:
            continue
        score = next(iter(mark["findings"]), {}).get("score")
        items.append({"id": f"H{numbers[path, unit]}", "path": path, "unit": unit, "score": score})
    items.sort(key=lambda x: int(x["id"][1:]))
    return {"ok": True, "items": items, "paths": sorted({x["path"] for x in items})}


def linked_status(paths: ProjectPaths, issue: int) -> dict:
    """`#1282` — 연결 확정 H 의 재검사 판정(읽기만). 상태는 쓰지 않는다 — 고침 기록은 사람이 `set_state` 로 한다.

        재검사 전        연결 뒤 그 파일의 새 검사가 없다
        고침 기록 제안   새 검사에서 그 클래스 지적이 없거나 점수가 SUSPECT_AT 미만
        확정 유지        새 검사 점수가 SUSPECT_AT 이상
    """
    got = linked_for_issue(paths, issue)
    if not got["ok"]:
        return got
    try:
        decided, latest = store.marks(paths), store.latest_checked(paths, setting("RULE_VERSION"))
    except Exception as e:                              # noqa: BLE001
        return {"ok": False, "reason": f"건강도 기록을 못 읽었다 — {type(e).__name__}: {e}"}
    out = []
    for item in got["items"]:
        mark, run = decided[item["path"], item["unit"]], latest.get(item["path"])
        row = {**item, "before": item["score"]}
        if run is None or run["run_id"] == mark["run_id"]:
            out.append({**row, "verdict": "재검사 전"})
            continue
        now = next((f for f in run["findings"] if f["unit"] == item["unit"]), None)    # 기준 미만은 verdict 가 비어도 점수가 있다
        score = now["score"] if now else 0.0
        verdict = "고침 기록 제안" if score < SUSPECT_AT else "확정 유지"
        out.append({**row, "score": score, "run_id": run["run_id"], "revision": run["revision"][:12], "verdict": verdict})
    return {"ok": True, "issue": issue, "items": out}


def report_linked(res: dict) -> str:
    if not res["ok"]:
        return f"[health] 거절: {res['reason']}"
    if not res["items"]:
        return f"[health] #{res['issue']} 에 연결된 확정 H 없음"
    lines = [f"[health] #{res['issue']} 연결 확정 H {len(res['items'])}건 — 상태 기록은 사람이 health_set_state 로 한다"]
    for x in res["items"]:
        # R954-2 — 재검사 전에는 지금 점수가 기존 점수 그대로라 화살표를 쓰지 않는다
        score = (f"전 {x['before']} → 지금 {x['score']} · 재검사 {x['run_id']} @{x['revision']}" if "run_id" in x
                 else f"전 {x['before']}")
        lines.append(f"- {x['id']} {x['path']}{' · ' + x['unit'] if x['unit'] else ''} — {x['verdict']} ({score})")
    return "\n".join(lines)


def record_review(paths: ProjectPaths, serial: str, *, revision: str, verdict: str, impact: str, side_effects: str,
                  evidence: list[str], severity: str | None = None, git=_git) -> dict:
    """검토자가 확인한 코드 근거·영향·심각도를 기록한다. 사람의 상태 결정은 set_state가 기록한다."""
    if verdict not in REVIEW_VERDICTS:
        return {"ok": False, "reason": "검토 결론은 supported · unsupported · uncertain 중 하나다"}
    if severity is not None and severity not in REVIEW_SEVERITIES:
        return {"ok": False, "reason": "심각도는 high · mid · low 중 하나다"}
    if (verdict == "supported") != (severity is not None):
        return {"ok": False, "reason": "의심 근거가 있을 때 심각도를 정하고, 근거 없음·판단 보류면 비운다"}
    facts = [fact.strip() for fact in evidence if fact.strip()]
    if (not impact.strip() or not side_effects.strip() or (verdict != "uncertain" and not facts)):
        return {"ok": False, "reason": "영향 범위와 수정 부작용을 적고, 결론을 냈으면 확인한 코드 근거도 적는다"}
    try:
        head, record, finding = _lookup(paths, serial, git)
    except HealthError as e:
        return {"ok": False, "reason": str(e)}
    if revision.strip().lower() != head:
        return {"ok": False, "reason": f"검토 리비전이 현재 {head[:12]}와 다르다. 최신 코드를 다시 대조한다"}
    review = {"verdict": verdict, "severity": severity, "impact": impact.strip(), "side_effects": side_effects.strip(),
              "evidence": facts}
    store.record_review(paths, record["path"], finding["unit"], head, review)
    return {"ok": True, "id": finding["label"], "state": finding["status"], "review": {**review, "revision": head}}


def dismiss(paths: ProjectPaths, finding_id: str, reason: str, user_answer: str, *, git=_git) -> dict:
    """기존 지적 ID로 오판을 기록한다(`#1108`). 쓰기는 `set_state` 하나다(`#1134`) — 오판 표를 따로 두지 않는다."""
    if not reason.strip() or not user_answer.strip():
        raise ValueError("오판 처리에는 이유(reason)와 사용자 답(user_answer)이 필요하다")
    hit = next(((x["path"], f) for x in suspects(paths, git=git)["files"] for f in x["findings"]
                if f["id"] == finding_id and f["status"] == "open"), None)
    if hit is None:
        raise HealthError(f"지금 목록에 없는 의심이다: {finding_id!r} — 의심 목록의 id 를 싣는다")
    path, f = hit
    got = set_state(paths, f["label"], "dismissed", note=reason, by=user_answer, git=git)
    if not got.get("ok"):
        raise HealthError(got.get("reason") or f"{f['label']} 오판 기록 실패")
    return {"id": f["label"], "path": path, "unit": f["unit"], "line": f["line"], "detail": f["detail"]}


def get(paths: ProjectPaths, serial, *, git=_git) -> dict:
    """H 번호 하나 — 대상 파일·의심 이유·상태. `.33` 의 ax-fix 가 내려받는 자리다(`#1116`)."""
    try:
        head, record, finding = _lookup(paths, serial, git)
    except HealthError as e:
        return {"ok": False, "reason": str(e)}
    target = record["path"]
    tree = _tree(paths, head, git)
    files = list(tree[target])
    revision = finding["source_revision"]
    stale = not _same_content(paths, tree, git)(target, revision)
    label, unit = finding["label"], finding["unit"] or "파일 전체"
    item = {"id": label, "file": files[0], "line": finding["line"], "unit": unit,
            "score": finding["score"], "description": finding["detail"]}
    body = [f"# {label} {target} · {unit} — {finding['state']}", "",
            f"- 대상 파일: {', '.join(files)}", f"- 검사 리비전: {revision[:12]}"
            + (" (검사 뒤 바뀌었다)" if stale else ""), "", "## 이유", "",
            f"- [{finding['score']:g}] {unit}: {finding['detail']}"]
    if finding.get("issue"):
        body[3:3] = [f"- 대응 일감: #{finding['issue']}"]
    review = finding.get("review")
    if review:
        body.extend(["", "## 진위 검토", "",
                     f"- 결론: {review['verdict_label']} · 심각도: {review['severity_label'] or '미지정'}",
                     f"- 검토 리비전: {review['revision'][:12]}" + (" (검토 뒤 변경 있음)" if review["stale"] else ""),
                     f"- 영향 범위: {review['impact']}", f"- 수정 부작용: {review['side_effects']}"])
        body.extend(f"- 코드 근거: {ref}" for ref in review["evidence"])
    return {"ok": True, "serial": label, "kind": "health", "path": target, "state": finding["state"],
            "status": finding["status"], "items": 1, "items_detail": [item], "target_file": ",".join(files),
            "revision": revision[:12], "current_revision": head, "stale": stale, "review": review,
            "issue": finding.get("issue"), "body": "\n".join(body) + "\n"}
