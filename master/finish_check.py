"""마감 검사를 먼저 한 번 돌려 두는 명령 (`#1466`).

    .venv/bin/python -m master.finish_check <일감 번호>          일감 worktree 에서

마감 도구(`issue_finish_tool`)는 스펙 케이스를 MCP 호출 안에서 돌렸다. 검사가 300초를 넘으면 연결이 끊겨 결과를
다시 물어야 했다. 이 명령은 같은 관문(`issue_infra.cases_gate`)을 밖에서 돌리고 결과를 `case_preview` 장부에 적는다.
미리보기와 확정은 끝 커밋·작업 트리·스펙·케이스가 모두 같을 때만 그 결과를 쓰고, 아니면 지금처럼 직접 돌린다.

- 커밋한 뒤에 부른다. 작업 트리가 깨끗하지 않으면 결과를 쓸 수 없으므로 돌리지 않고 거절한다.
- 스펙에 전체 검사(`master.sweep`)가 없으면 더해 돌린다(`#1511`).
- 같은 키의 통과 기록이 이미 있으면 다시 돌리지 않는다.
- 케이스마다 시작·결과·걸린 시간을 찍는다. 실패하면 그 케이스의 출력 끝 줄을 함께 보인다.

종료 코드: 0 전부 통과 · 1 실패·거절 · 2 사용법.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from master import case_run as CR               # noqa: E402
from master import issue_flow as IF             # noqa: E402
from master import issue_infra as INF           # noqa: E402


def _timed(runner, say):
    """케이스마다 시작과 걸린 시간을 찍는 실행기."""
    def run(command: str, cwd):
        say(f"시작 — {command}")
        t0 = time.monotonic()
        rc, text = runner(command, cwd)
        say(f"끝 {time.monotonic() - t0:.1f}초 · {'시간 초과' if rc is None else f'rc={rc}'}")
        return rc, text
    return run


def run(issue_id, *, repo=None, worktree_root=None, getter=None, lock_root=None, runner=None,
        project: str = IF.WORKSPACE_PROJECT, out=print) -> dict:
    """마감 관문의 케이스를 돌려 결과를 적는다. `{ok, why, cases}` — 대역은 `getter`·`lock_root`·`runner` 로 준다."""
    n = int(issue_id)

    def say(msg: str) -> None:
        out(f"[finish_check] #{n} {msg}")

    repo, wt_root, why = IF._workspace(repo, worktree_root, project)
    if why:
        say(f"거절 — {why}")
        return {"ok": False, "why": why}
    where = IF._wt_path(wt_root, n) if wt_root is not None else repo
    if IF._wt_branch(where) != IF.branch_name(n):
        why = f"{where} 가 {IF.branch_name(n)} 브랜치가 아니다 — 일감을 시작한 뒤 부른다"
        say(f"거절 — {why}")
        return {"ok": False, "why": why}
    clean, dirty = IF._clean(where)
    if not clean:
        why = "작업 트리가 깨끗하지 않다 — 커밋한 뒤 부른다(지금 결과는 마감이 쓰지 못한다)"
        say(f"거절 — {why}: {', '.join(dirty[:5])}")
        return {"ok": False, "why": why, "dirty": dirty}
    log = IF._Log("finish_check", n, events_path=IF._resolve_events(None, getter is not None),
                  logf=lambda line: out(line))
    t0 = time.monotonic()
    found: dict = {}
    bad = INF.cases_gate(n, getter=getter, injected=getter is not None, log=log, cwd=where,
                         runner=_timed(runner or CR.default_runner, say),
                         store_root=lock_root or IF._resolve_lock(None, False), found=found)
    if bad:
        for r in bad.get("cases") or []:
            if not r["ok"]:
                say(f"{r['id']} 실패 · 기대 「{r['expect']}」 · 전체 로그 {r.get('log') or '남기지 못함'} · 출력 끝:\n  "
                    + "\n  ".join(r["tail"]))
        say(f"실패 {time.monotonic() - t0:.1f}초 — {bad['why']}")
        return {"ok": False, "why": bad["why"], "cases": bad.get("cases")}
    stored = bool(found.get("stored"))
    say(f"통과 {time.monotonic() - t0:.1f}초 — " + (
        "마감이 이 결과를 쓴다. 커밋이나 스펙이 바뀌면 다시 부른다" if stored
        else "[주의] 결과를 저장하지 못해 마감 때 같은 검사를 다시 돌린다. 까닭은 위 로그에 있다"))
    return {"ok": True, "why": "", "stored": stored}


def main(argv=None) -> int:
    """명령줄 입구. `AX_PROJECTS_ROOT` 가 없으면 worktree 의 본 저장소(운영 저장소)를 쓴다."""
    ap = argparse.ArgumentParser(prog="python -m master.finish_check", description=__doc__.splitlines()[0])
    ap.add_argument("issue_id", type=int)
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    if not os.environ.get("AX_PROJECTS_ROOT", "").strip():
        rc, common = IF._git(IF.REPO, "rev-parse", "--path-format=absolute", "--git-common-dir")
        if rc != 0:
            print(f"[finish_check] 운영 저장소를 못 찾았다 — {common}", file=sys.stderr)
            return 1
        os.environ["AX_PROJECTS_ROOT"] = str(Path(common).parent)
    return 0 if run(args.issue_id, out=lambda m: print(m, flush=True))["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
