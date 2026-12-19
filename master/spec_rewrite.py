"""옛 일감의 완료 조건을 실측 케이스로 다시 쓴다 (`#1333` D4).

스펙 영역의 「완료 조건」 절만 바꾼다 — 다른 다섯 항목과 영역 밖 본문은 그대로다. 다시 쓸 때마다 사용자 승인이
필요하다: 같은 일감의 decision 질문이 **새 완료 조건 글을 그대로 담아** 등록됐고, 그 질문에 주어진 입력 ID 로
confirm 답이 기록돼 있어야 한다(보인 글과 쓰는 글이 같다는 것을 장부가 증명한다). 새 글은 `spec_cases.check` 를
통과해야 한다 — 수준·명령·기대가 빠졌거나 E2E 를 대역으로 채우면 거절이다.
"""
from __future__ import annotations

import json
import re

from master import spec_block as SB
from master import spec_cases as SC


class RewriteError(Exception):
    pass


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def replace_done(spec: str, done: str) -> str:
    """스펙 글의 완료 조건 절 본문을 `done` 으로 바꾼 새 글. 절이 없으면 RewriteError."""
    lines = (spec or "").splitlines()
    start = level = None
    for i, line in enumerate(lines):
        m = re.match(r"^\s*(#+)\s*(.*)$", line)
        if m and any(w in m.group(2) for w in SC.DONE_WORDS):
            start, level = i, len(m.group(1))
            break
    if start is None:
        raise RewriteError("스펙에 완료 조건 절이 없다")
    end = len(lines)
    for j in range(start + 1, len(lines)):
        m = re.match(r"^\s*(#+)\s", lines[j])
        if m and len(m.group(1)) <= level:
            end = j
            break
    tail = [""] + lines[end:] if end < len(lines) else []
    return "\n".join(lines[:start + 1] + ["", done.strip()] + tail)


def approval(ledger: dict, issue_id: int, done: str, prompt_id: str) -> dict | None:
    """새 완료 조건을 담은 decision 질문에 이 입력 ID 로 confirm 이 기록됐나. 그 질문(없으면 None)."""
    want = _norm(done)
    for q in reversed(ledger.get("questions") or []):
        if (q.get("issue_id") == issue_id and q.get("stage") == "decision" and q.get("status") == "answered"
                and q.get("action") == "confirm" and q.get("prompt_id") == prompt_id
                and want and want in _norm(q.get("question"))):
            return q
    return None


def rewrite(issue_id, done: str, *, prompt_id: str, getter=None, updater=None, ledger_root=None,
            project: str = "") -> dict:
    """완료 조건 절만 케이스로 다시 쓴다. 거절은 RewriteError(쓰기 0)."""
    from master import interview_ledger as L
    n = int(issue_id)
    if not (prompt_id or "").strip():
        raise RewriteError("입력 ID(prompt_id)가 없다 — 새 완료 조건을 decision 질문으로 보이고 승인받은 턴의 ID 를 준다")
    root = ledger_root if ledger_root is not None else L.default_root(project)
    try:
        ledger = json.loads(L._path(root).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise RewriteError(f"질문 장부를 못 읽었다 — {type(e).__name__}") from e
    q = approval(ledger, n, done, prompt_id)
    if q is None:
        raise RewriteError("승인 기록이 없다 — 새 완료 조건 글 전체를 담은 decision 질문을 등록해 보이고, "
                           "사용자 confirm 을 interview_answer_tool 로 기록한 뒤 같은 입력 ID 로 부른다")
    if getter is None or updater is None:
        from master import redmine
        getter = getter or redmine.get_issue
        updater = updater or (lambda i, **kw: redmine.update_issue(i, **kw))
    got = getter(n)
    if not isinstance(got, dict) or got.get("error"):
        raise RewriteError(f"일감을 읽지 못했다 — {(got or {}).get('error') if isinstance(got, dict) else got}")
    body = got.get("description") or ""
    spec = SB.parse(body)
    if not spec:
        raise RewriteError("스펙 영역이 없다 — 착수 전 인터뷰로 스펙을 먼저 쓴다")
    new_spec = replace_done(spec, done)
    try:
        cases = SC.check(new_spec)
    except SC.CaseError as e:
        raise RewriteError(str(e)) from e
    new_body = SB.put(body, new_spec)
    note = (f"[ax:spec-cases v=1]\n완료 조건을 실측 케이스로 다시 씀 (#1333) — 승인 질문 {q['id']}\n\n"
            f"## 완료 조건\n\n{done.strip()}\n\n## 사용자 답\n\n{q.get('user_answer') or q.get('pick') or 'confirm'}"
            f"\n\n{SB.digest_note(new_spec)}")                 # #1337 D2 — 승인 당시 스펙 해시
    out = str(updater(n, description=new_body, notes=note))
    if out.startswith("[주의]"):
        raise RewriteError(out)
    return {"ok": True, "issue_id": n, "cases": [c.id for c in cases], "question": q["id"]}
