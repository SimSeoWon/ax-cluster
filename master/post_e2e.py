"""재기동 뒤 E2E 실패의 Y/N 정리 (`#1333`, 사용자 결정 2026-12-19).

`issue_wrapup` 이 재기동 뒤 E2E 실패를 장부에 적으면 Stop 훅이 세션을 멈춘다. 사람이 Y/N 으로 답한 뒤에만 이 명령이
상태를 바꾼다 — 코드가 스스로 잠금·일감을 건드리지 않는다.

    Y   지금 점유 일감 #M 이 있으면 보류(issue_flow.pause) → #N 을 Redmine 「진행」으로 다시 연다(노트에 실패 목록)
    N   둘 다 그대로 두고 사유만 #N 노트에 남긴다

승인 근거(`#1337`): 그 실패 기록 뒤에 등록된 `approves: ["post-e2e"]` Y/N 질문의 최신 답이 주어진 입력 ID 의 것이고,
그 답(Y/N)이 요청한 yes|no 와 같아야 한다. 기록마다 `rid` 로 처리 권한·단계를 남긴다.

    python -m master.post_e2e <N> yes|no --prompt-id <입력 ID> [--answer-file <답 원문 파일>]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REOPEN_STATUS = "진행"


class PostE2EError(Exception):
    pass


def _approval(ledger: dict, row: dict, prompt_id: str) -> dict | None:
    """`#1337` — 이 기록 뒤에 등록된 post-e2e 승인 질문(Y/N)의 **최신 답**이 이 입력 ID 의 것인가. 그 질문(없으면 None).

    `#1362` — 점유가 바뀌어 기록이 갱신됐으면(`occupant_at`) 그 뒤에 등록된 질문만 센다.
    """
    n = row["issue_id"]
    since = max(str(row.get("at") or ""), str(row.get("occupant_at") or ""))
    qs = [q for q in ledger.get("questions") or []
          if q.get("issue_id") == n and q.get("stage") == "decision" and "post-e2e" in (q.get("approves") or [])
          and q.get("status") in ("answered", "stopped") and str(q.get("at") or "") > since]
    if not qs:
        return None
    last = max(qs, key=lambda q: str(q.get("answered_at") or q.get("at") or ""))
    return last if last.get("prompt_id") == prompt_id else None


def _answer_decision(q: dict) -> str:
    """승인 질문의 기록된 답 → yes|no (Y = 1번+confirm, N = 2번+stop)."""
    if q.get("action") == "confirm" and q.get("pick") == 1:
        return "yes"
    if q.get("action") == "stop" and q.get("pick") == 2:
        return "no"
    return ""


def _fails(row: dict) -> str:
    return "\n".join(f"- {f['id']}[{f.get('level')}] rc={f.get('rc')} 기대 「{f.get('expect')}」 · 명령 `{f.get('command')}`"
                     f" · 끝줄 {(f.get('tail') or [''])[-1][:200]}" for f in row.get("failed", []))


def resolve(issue_id, decision: str, *, prompt_id: str, answer: str = "", ledger_root=None, lock_root=None,
            noter=None, pause=None, current=None) -> dict:
    """사람이 Y/N 으로 답한 재기동 뒤 E2E 실패 기록 하나를 정리한다.

    `#1337` — 승인은 `approves: ["post-e2e"]` Y/N 질문의 최신 답이고 기록(`rid`) 뒤에 등록돼야 한다. 요청한 결정이
    기록된 답과 다르면 거절. 기록은 그 질문이 잡고(`claim`) 단계를 남긴다 — 재시도는 끝난 단계(보류)를 건너뛴다.
    Y 의 보류 대상은 기록 당시 점유 일감과 같아야 한다(바뀌었으면 다시 결정받는다).
    `#1362` — 단계 없이 실패하면 claim 을 푼다 · 더 늦게 등록된 승인이 claim 을 넘겨받는다(N 이면 기록을 닫는다) ·
    점유가 바뀌면 기록을 새 점유로 갱신하고 거절한다 — 그 뒤 등록된 Y/N 만 유효하다.
    """
    from master import interview_ledger as L
    n = int(issue_id)
    if decision not in ("yes", "no"):
        raise PostE2EError("decision 은 yes|no")
    root = ledger_root if ledger_root is not None else L.default_root("AXCluster")
    rows = [r for r in L.open_post_e2e(root) if r["issue_id"] == n]
    if not rows:
        raise PostE2EError(f"#{n} 의 열린 재기동 뒤 E2E 실패 기록이 없다")
    row = rows[-1]
    ledger = json.loads(L._path(root).read_text(encoding="utf-8"))
    q = _approval(ledger, row, prompt_id)
    if q is None:
        raise PostE2EError("승인 기록이 없다 — 이 실패 기록 뒤에 approves [\"post-e2e\"] Y/N 질문을 등록해 보이고 답을 "
                           "interview_answer_tool 로 기록한 뒤 같은 입력 ID 로 부른다 (#1337)")
    got_dec = _answer_decision(q)
    if got_dec != decision:
        raise PostE2EError(f"기록된 답({got_dec or '확정 아님'})과 요청한 결정({decision})이 다르다 — 쓰기 0 (#1337)")
    rid = row.get("rid") or ""
    try:
        row = L.claim_post_e2e(root, rid, q["id"]) if rid else row
    except L.LedgerError as e:
        raise PostE2EError(str(e)) from e
    try:
        return _apply(root, L, n, row, q, rid, decision, answer, lock_root, noter, pause, current)
    except Exception:
        if rid:
            L.release_post_e2e(root, rid, q["id"])     # #1362 — 단계 없이 실패면 claim 을 푼다
        raise


def _apply(root, L, n, row, q, rid, decision, answer, lock_root, noter, pause, current) -> dict:
    """claim 을 잡은 뒤의 처리 — 보류(Y) · Redmine 노트 · 기록 닫기."""
    steps = list(row.get("steps") or [])
    if noter is None:
        from master import issue_infra as INF
        noter = INF.default_noter
    done = [s for s in steps if s.startswith("#")]
    if decision == "yes":
        if not any(s.endswith(" 보류") for s in steps):
            if current is None:
                from master import issue_lock as IL
                root_l = lock_root if lock_root is not None else IL.default_root()
                current = lambda: IL.current(root_l)      # noqa: E731
            act = current()
            m = (act or {}).get("issue_id")
            if m and m != n:
                if m != row.get("occupant"):
                    if rid:
                        L.reoccupy_post_e2e(root, rid, m)     # #1362 — 새 점유로 갱신, 그 뒤 승인만 유효
                    raise PostE2EError(f"점유 일감이 바뀌었다 — 기록 당시 #{row.get('occupant')} · 지금 #{m}. "
                                       f"기록을 #{m} 으로 갱신했다 — #{m} 보류 여부를 새 post-e2e Y/N 으로 다시 "
                                       f"결정받는다 (#1337·#1362)")
                if pause is None:
                    from master import issue_flow as IF
                    pause = lambda k: IF.pause(k)          # noqa: E731
                got = pause(m)
                if not (isinstance(got, dict) and got.get("ok")):
                    raise PostE2EError(f"#{m} 보류 실패 — {(got or {}).get('why') if isinstance(got, dict) else got} · "
                                       f"#{n} 는 다시 열지 않았다")
                done.append(f"#{m} 보류")
                if rid:
                    L.step_post_e2e(root, rid, f"#{m} 보류")
        notes = (f"[ax:post-e2e v=1] 재기동 뒤 E2E 실패 — 다시 연다 (#1333)\n\n{_fails(row)}\n\n"
                 f"사용자 답: {answer or 'Y'}" + (f"\n{done[0]}" if done else ""))
        res = str(noter(n, notes=notes, status_name=REOPEN_STATUS))
    else:
        notes = (f"[ax:post-e2e v=1] 재기동 뒤 E2E 실패 — 그대로 둔다 (#1333)\n\n{_fails(row)}\n\n"
                 f"사용자 답: {answer or 'N'}")
        res = str(noter(n, notes=notes))
    if res.startswith("[주의]"):
        raise PostE2EError(f"Redmine 기록 실패 — {res}" + (f" ({done[0]} 는 이미 했다 · 다시 부르면 건너뛴다)"
                                                          if done else ""))
    done.append(f"#{n} 「{REOPEN_STATUS}」" if decision == "yes" else f"#{n} 노트")
    L.close_post_e2e(root, n, decision, question_id=q["id"], rid=rid)
    return {"ok": True, "issue_id": n, "decision": decision, "done": done, "rid": rid,
            "next": ("plan_propose → 동의 → plan_set 으로 고칠 태스크를 더하고 issue_start 로 다시 잡는다"
                     if decision == "yes" else "")}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m master.post_e2e", description=__doc__.splitlines()[0])
    ap.add_argument("issue_id", type=int)
    ap.add_argument("decision", choices=("yes", "no"))
    ap.add_argument("--prompt-id", required=True)
    ap.add_argument("--answer-file", default="")
    a = ap.parse_args(argv)
    answer = Path(a.answer_file).read_text(encoding="utf-8").strip() if a.answer_file else ""
    try:
        out = resolve(a.issue_id, a.decision, prompt_id=a.prompt_id, answer=answer)
    except PostE2EError as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        return 1
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
