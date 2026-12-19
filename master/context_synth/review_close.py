"""`#1269` — 리뷰 항목(R)을 사람이 직접 닫을 때의 관문.

`update_fix_status`(8101 `/fixes/{item}/status`)로 리뷰 항목을 applied·dismissed·stale 로 닫으면
원 일감 Redmine 에 코멘트를 먼저 남기고, 그 코멘트가 성공해야 상태를 쓴다. 원 일감은 리뷰 문서에서
찾는다 — 커밋 리뷰는 그 커밋을 담은 마감 추적 라운드(`issue_track.round_of_hash_any`), 범위 리뷰는
문서 머리 「일감: #N」 또는 라운드 `summary.serial`. 못 찾으면 호출자가 `note_issue` 를 줘야 한다(사용자 결정 2026-12-18).

거절은 예외가 아니라 `ok:false` + 사유이고, 거절이면 상태도 노트도 쓰지 않는다.
`fix_index.set_status` 자체는 바꾸지 않는다 — 마감 트레일러(`#1169`)와 일괄 기각(`#967`)이
직접 부른다.

`#1297` — 닫기에 성공하면 같은 일감 다른 리뷰의 같은 지적(짝 후보, `review_pairs`)을 응답 `pairs`·
`pairs_line` 으로 보인다. **보이기만 한다** — 짝을 닫는 것은 사람이 그 번호로 다시 부르는 일이다.
"""
from __future__ import annotations

from pathlib import Path

from . import fix_index as FX
from . import issue_track as IT

CLOSE_STATES = ("applied", "dismissed", "stale")


def handles(item_id: str, state: str) -> bool:
    """이 관문이 맡는 요청인가 — 리뷰 항목을 applied·dismissed·stale 로 옮길 때만."""
    pid = FX.parse_id(item_id or "")
    return bool(pid) and pid[0] == "R" and state in CLOSE_STATES


def _refuse(log, item_id, reason: str) -> dict:
    log(f"[review_close] {item_id} 거절 — {reason}")
    return {"ok": False, "reason": reason}


def _round_of_serial(root, serial: str) -> dict | None:
    """범위 리뷰 번호를 종합 리뷰로 단 라운드(가장 최근 등록)."""
    with IT._locked(root):
        data = IT._load(root)
    hits = [r for rs in data["records"].values() for r in rs
            if (r.get("summary") or {}).get("serial") == serial]
    hits.sort(key=lambda r: (r.get("registered_at", ""), r["issue_id"], r["round"]))
    return hits[-1] if hits else None


def original_issue(root, serial: str, doc: dict) -> int | None:
    """리뷰 문서의 원 일감 번호 — 못 찾으면 None.

    범위 리뷰는 문서 머리 「일감: #N」(색인의 `issue_id`)이 먼저이고, 없으면 라운드 `summary.serial` 이다.
    """
    if int((doc or {}).get("issue_id") or 0) > 0:
        return int(doc["issue_id"])
    commit = (doc or {}).get("commit") or ""
    rnd = IT.round_of_hash_any(root, commit) if commit else _round_of_serial(root, serial)
    if rnd is None and commit:
        rnd = _round_of_serial(root, serial)
    return int(rnd["issue_id"]) if rnd else None


def _note_text(key: str, state: str, *, note: str, commit: str, by: str, linked) -> str:
    lines = [f"[리뷰 항목 직접 닫기] {key} → {state}"]
    if note:
        lines.append(f"- 사유: {note}")
    if commit:
        lines.append(f"- 커밋: {commit}")
    if linked:
        lines.append(f"- 대응 일감: #{linked}")
    lines.append(f"- 기록자: {by or '미상'}")
    return "\n".join(lines)


def _default_noter(issue_id, text):
    from .. import redmine
    return redmine.update_issue(issue_id, notes=text)


def close_item(root, item_id: str, state: str, *, note: str = "", by: str = "", branch: str = "",
               commit: str = "", note_issue=None, noter=None, logf=None) -> dict:
    """원 일감 노트 → 상태 기록. 노트가 실패하거나 조건이 안 맞으면 아무것도 쓰지 않는다."""
    log = logf or (lambda m: None)
    root = Path(root)
    if not handles(item_id, state):
        return _refuse(log, item_id, "리뷰 항목의 applied·dismissed·stale 만 이 관문이 받는다")
    if note_issue is not None and (type(note_issue) is not int or note_issue <= 0):
        return _refuse(log, item_id, f"note_issue 는 양의 정수 일감 번호다 — {note_issue!r}")
    if state == "dismissed" and not (note or "").strip():
        return _refuse(log, item_id, "dismissed 는 사유(note)가 필요하다 — 왜 고치지 않는지 적는다")
    _kind, num, row = FX.parse_id(item_id)
    serial = f"R{num}"
    FX.sweep(root, logf=log)
    data = FX.load(root)
    doc = data["docs"].get(serial)
    if not doc:
        return _refuse(log, item_id, f"{serial} 는 없는 번호다")
    if row is None:
        return _refuse(log, item_id, f"리뷰는 행 번호까지 준다 (예: {serial}-1)")
    n = len(FX._review_items(root, doc, serial, {}))
    if not 1 <= row <= n:
        return _refuse(log, item_id, f"{serial} 의 항목은 1~{n} 이다 (받은 값 {row})")
    key = f"{serial}-{row}"
    linked = (data["status"].get(key) or {}).get("issue")
    if state == "applied" and not (commit or "").strip() and not linked:
        return _refuse(log, key, "applied 는 고친 커밋(commit)이나 연결된 대응 일감이 필요하다")
    orig = original_issue(root, serial, doc)
    if orig is None and note_issue is None:
        return _refuse(log, key, f"{serial} 의 원 일감을 찾지 못했다(마감 추적 밖 리뷰) — "
                                 "코멘트를 남길 일감 번호를 note_issue 로 준다")
    if orig is not None and note_issue is not None and note_issue != orig:
        return _refuse(log, key, f"{serial} 의 원 일감은 #{orig} 다 — 다른 일감(#{note_issue})에 남기지 않는다")
    target = orig if orig is not None else note_issue
    text = _note_text(key, state, note=(note or "").strip(), commit=(commit or "").strip(),
                      by=by, linked=linked)
    send = noter or _default_noter
    try:
        res = send(target, text)
    except Exception as e:  # noqa: BLE001 — 노트 실패는 거절 사유로 돌려준다
        return _refuse(log, key, f"원 일감 #{target} 코멘트 실패 — {type(e).__name__}: {e}"[:300])
    if not isinstance(res, str) or res.startswith("[주의]"):
        return _refuse(log, key, f"원 일감 #{target} 코멘트 실패 — {res}"[:300])
    log(f"[review_close] {key} → #{target} 코멘트")
    out = FX.set_status(root, key, state, note=note, by=by, branch=branch, commit=commit, logf=log)
    out["noted_issue"] = target
    if not out.get("ok"):
        out["reason"] = f"{out.get('reason', '')} (원 일감 #{target} 코멘트는 남았다)"
        return out
    from . import review_pairs as RP
    got = RP.pairs_for(root, [key], logf=log)
    line = RP.summary_line(got)
    if line:
        out["pairs"], out["pairs_line"] = got.get("pairs") or [], line
    return out
