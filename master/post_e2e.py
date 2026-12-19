"""재기동 뒤 E2E 실패의 Y/N 정리 (`#1333`, 사용자 결정 2026-12-19).

`issue_wrapup` 이 재기동 뒤 E2E 실패를 장부에 적으면 Stop 훅이 세션을 멈춘다. 사람이 Y/N 으로 답한 뒤에만 이 명령이
상태를 바꾼다 — 코드가 스스로 잠금·일감을 건드리지 않는다.

    Y   지금 점유 일감 #M 이 있으면 보류(issue_flow.pause) → #N 을 Redmine 「진행」으로 다시 연다(노트에 실패 목록)
    N   둘 다 그대로 두고 사유만 #N 노트에 남긴다

승인 근거: 같은 일감(#N)의 decision 질문(「E2E」를 담은)에 주어진 입력 ID 로 답이 기록돼 있어야 한다.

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


def _approved(ledger: dict, n: int, prompt_id: str) -> dict | None:
    for q in reversed(ledger.get("questions") or []):
        if (q.get("issue_id") == n and q.get("stage") == "decision" and q.get("status") == "answered"
                and q.get("prompt_id") == prompt_id and "E2E" in str(q.get("question") or "")):
            return q
    return None


def _fails(row: dict) -> str:
    return "\n".join(f"- {f['id']}[{f.get('level')}] rc={f.get('rc')} 기대 「{f.get('expect')}」 · 명령 `{f.get('command')}`"
                     f" · 끝줄 {(f.get('tail') or [''])[-1][:200]}" for f in row.get("failed", []))


def resolve(issue_id, decision: str, *, prompt_id: str, answer: str = "", ledger_root=None, lock_root=None,
            noter=None, pause=None, current=None) -> dict:
    from master import interview_ledger as L
    n = int(issue_id)
    if decision not in ("yes", "no"):
        raise PostE2EError("decision 은 yes|no")
    root = ledger_root if ledger_root is not None else L.default_root("AXCluster")
    row = next((r for r in L.open_post_e2e(root) if r["issue_id"] == n), None)
    if row is None:
        raise PostE2EError(f"#{n} 의 열린 재기동 뒤 E2E 실패 기록이 없다")
    ledger = json.loads(L._path(root).read_text(encoding="utf-8"))
    q = _approved(ledger, n, prompt_id)
    if q is None:
        raise PostE2EError("승인 기록이 없다 — 「E2E」 실패를 담은 decision 질문을 등록해 보이고 답을 "
                           "interview_answer_tool 로 기록한 뒤 같은 입력 ID 로 부른다")
    if noter is None:
        from master import issue_infra as INF
        noter = INF.default_noter
    done = []
    if decision == "yes":
        if current is None:
            from master import issue_lock as IL
            root_l = lock_root if lock_root is not None else IL.default_root()
            current = lambda: IL.current(root_l)      # noqa: E731
        act = current()
        m = (act or {}).get("issue_id")
        if m and m != n:
            if pause is None:
                from master import issue_flow as IF
                pause = lambda k: IF.pause(k)          # noqa: E731
            got = pause(m)
            if not (isinstance(got, dict) and got.get("ok")):
                raise PostE2EError(f"#{m} 보류 실패 — {(got or {}).get('why') if isinstance(got, dict) else got} · "
                                   f"#{n} 는 다시 열지 않았다")
            done.append(f"#{m} 보류")
        notes = (f"[ax:post-e2e v=1] 재기동 뒤 E2E 실패 — 다시 연다 (#1333)\n\n{_fails(row)}\n\n"
                 f"사용자 답: {answer or q.get('pick') or 'Y'}" + (f"\n{done[0]}" if done else ""))
        res = str(noter(n, notes=notes, status_name=REOPEN_STATUS))
    else:
        notes = (f"[ax:post-e2e v=1] 재기동 뒤 E2E 실패 — 그대로 둔다 (#1333)\n\n{_fails(row)}\n\n"
                 f"사용자 답: {answer or q.get('pick') or 'N'}")
        res = str(noter(n, notes=notes))
    if res.startswith("[주의]"):
        raise PostE2EError(f"Redmine 기록 실패 — {res}" + (f" ({done[0]} 는 이미 했다)" if done else ""))
    done.append(f"#{n} 「{REOPEN_STATUS}」" if decision == "yes" else f"#{n} 노트")
    L.close_post_e2e(root, n, decision, question_id=q["id"])
    return {"ok": True, "issue_id": n, "decision": decision, "done": done,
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
