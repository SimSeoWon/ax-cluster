"""일감 마감 뒤 단계 (`#921`) — 공용 규칙 §1.9 의 「마감 뒤」를 **코드가 순서대로** 집행한다.

    .venv/bin/python -m master.issue_wrapup <일감번호> [--dry-run] [--no-handoff] [--project AXCluster]

## 왜

2026-11-08 하루에 세 지휘자(Claude·Codex·Antigravity)가 모두 마감 뒤 단계를 한 번 이상 빠뜨렸다 —
배달 누락으로 워커 `check` rc=1(#913·#882·#820), 배달 **뒤** 인수인계 커밋으로 1커밋 뒤처짐(#916, 4회),
재기동 직전 oneshot 확인 누락(#918). 규칙은 진입 지침에 이미 있었다 — 그래서 문서가 아니라 코드다.

## 순서 (공용 규칙 §1.9)

    ① 마감 확인     — 그 일감의 마감 추적 기록(끝 커밋)이 있고, 일감 잠금이 그 일감에 잡혀 있지 않다
    ② 저장소 확인   — 운영 저장소가 main · 깨끗 · origin/main 과 같다 · 끝 커밋이 main 에 들어 있다
    ③ 신선도 판정   — `service_freshness.check()`: [중요] 옛 코드·[주의] 의존 변경으로 **판정된** 상주만 대상
    ④ 재기동        — 상주마다 그 상주를 실행 중에 쓰는 oneshot 만(`WAIT_FOR`, #922) 끝나길 따로 기다린 뒤(#1059 — 끝난 상주부터)
                      `service_restart.restart`(기동 시각·상태 검증), 상한을 넘긴 상주만 남겨 rc 1 로 보고하고,
                      재기동 뒤 그 서비스를 다시 판정한다. 판정에 없는 서비스는 건드리지 않는다
    ⑤ 인수인계 확인 — 끝 커밋 **뒤에** 인수인계서 커밋이 main 에 있어야 한다. 없으면 **배달 전에 멈춘다(rc 2)** —
                      그 자리가 사용자에게 「인수인계서를 갱신할까」를 묻는 자리다(#1203). 허락이면 지휘자가 쓰고
                      커밋·push 뒤 같은 명령을 다시 부른다(③④는 할 일이 없어 지나간다). 거절이면 `--no-handoff` 로
                      다시 불러 인계 커밋 없이 배달로 간다(노트에 「인계 생략 — 사용자 거절」). 대기 때도 그때까지의
                      재기동을 노트로 남긴다(#922)
    ⑥ 배달          — `master.client update`(마운트된 프로젝트) rc0
    ⑥-2 마스터 정렬 — `master.client master-local --apply` → `--check` rc0 (#1061 — 새 MCP 도구가 마스터
                      Claude·Codex·agy 승인 목록에 빠지지 않게. 사람의 Codex `/hooks` 승인은 보존된다)
    ⑥-3 세션 안내   — 범위 base..end 에 세션 MCP 소스(`SESSION_MCP`)가 있으면 「세션 MCP 재연결 필요」 한 줄을
                      출력·노트에(#1275). 없으면 아무것도 안 남기고, 판정 실패도 rc 를 바꾸지 않는다
    ⑦ 기록          — 그 일감 Redmine 에 결과 노트

종료 코드: 0 = 끝까지 완료 · 1 = 실패(사유를 찍고 멈춘다 — 고치지 않는다) · 2 = 인수인계서 대기.
[주의] 자동으로 고치는 것은 없다. 판정 불가(신선도 why)·잠금·더러운 트리는 **보고하고 멈춘다.**
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

REPO = Path(__file__).resolve().parent.parent
HANDOFF = "docs/orchestrator-handoff.md"
ONESHOTS = ("ax-review-queue", "ax-dispatch", "ax-indexer")
# `#922` — 재기동할 상주가 **실행 중에 쓰이는** oneshot 만 기다린다(소스 대조 2026-11-08):
#   리뷰 큐 → broker 8102(초고, review_runner) · 색인기 → broker(합성, synth) — 8101 은 시작 때 게이트 1회
#   파견(autodispatch --drain) → task-queue 8101 · ax-projects(8103)를 실행 중 부르는 oneshot 은 없다.
#   [주의] 종전에는 셋 다 기다려, 마감 push 가 깨운 색인(510초)을 ax-projects 재기동이 기다렸다(#921 실경로).
WAIT_FOR: dict = {
    "ax-broker": ("ax-review-queue", "ax-indexer"),
    "ax-task-queue": ("ax-dispatch",),
    "ax-projects": (),
}
RC_DONE, RC_FAIL, RC_HANDOFF = 0, 1, 2
WAIT_MAX = 900                       # oneshot 대기 상한(초) — 넘기면 재기동하지 않고 멈춘다
WAIT_STEP = 10


def _git(repo: Path, *args: str) -> tuple[int, str]:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


def _active_state(unit: str) -> str:
    try:
        r = subprocess.run(["systemctl", "show", f"{unit}.service", "-p", "ActiveState", "--value"],
                           capture_output=True, text=True, timeout=15)
    except Exception as e:
        raise RuntimeError(f"{unit} systemctl show 실패 ({type(e).__name__}: {e})") from e
    if r.returncode != 0:
        raise RuntimeError(f"{unit} systemctl show rc={r.returncode}: {(r.stderr or r.stdout or '').strip()}")
    state = (r.stdout or "").strip()
    if not state:
        raise RuntimeError(f"{unit}: ActiveState 빈 응답")
    return state


def _deliver(repo: Path) -> tuple[int, str]:
    env = dict(os.environ, AX_PROJECTS_ROOT=str(repo))
    r = subprocess.run([sys.executable, "-m", "master.client", "update"], cwd=str(repo), env=env,
                       capture_output=True, text=True, timeout=1800)
    return r.returncode, (r.stdout + r.stderr)


def _master_local(repo: Path, mode: str) -> tuple[int, str]:
    """`#1061` — 마스터 로컬 CLI 셋의 ax-client 등록·승인 정렬(`--apply`) 또는 대조(`--check`)."""
    env = dict(os.environ, AX_PROJECTS_ROOT=str(repo))
    r = subprocess.run([sys.executable, "-m", "master.client", "master-local", mode], cwd=str(repo), env=env,
                       capture_output=True, text=True, timeout=900)
    return r.returncode, (r.stdout + r.stderr)


def _track(issue_id: int, project: str):
    from master.context_search.paths import resolve
    from master.context_synth import issue_track as it
    return it.current(Path(resolve(project).root), issue_id)


def _lock(project: str):
    from master import issue_lock
    return issue_lock.current(issue_lock.default_root(project))


def _freshness():
    from master import service_freshness as F
    return F.check()


def _restart(unit: str):
    from master import service_restart
    return service_restart.restart(unit)


# `#1275` — 열린 대화 세션이 시작 때 한 번 읽는 MCP 소스. 바뀌면 그 세션은 재연결 전까지 옛 코드·도구 목록이다
SESSION_MCP = (("ax-client", ("client/runtime/client_mcp.py", "client/runtime/ontology_cache.py")),
               ("ax-projects", ("master/projects/mcp_server.py", "master/projects/mcp_tools/")))
# 끝이 `/` 인 항목은 그 디렉토리 아래 파일 전부다(`#1279` — ax-projects 도구 정의가 `mcp_tools/` 로 나뉘었다).


def _session_mcp(git: Callable, repo: Path, base: str, end: str) -> str:
    """범위 base..end 에 세션 MCP 소스가 있으면 안내 한 줄, 없으면 빈 문자열 (사실만 — 명령형 금지)."""
    if not base or not end:
        return "세션 MCP 재연결 판정 못 함 — 마감 추적 기록에 범위(base·end)가 없다"
    rc, out = git(repo, "diff", "--name-only", f"{base}..{end}")
    if rc:
        return f"세션 MCP 재연결 판정 못 함 — git diff rc={rc} ({out.strip()[:120]})"
    changed = set(out.split())
    hits = []
    for server, files in SESSION_MCP:
        got = sorted(f for f in changed if any(f == p or (p.endswith("/") and f.startswith(p)) for p in files))
        if got:
            hits.append(f"{server} ({', '.join(got)})")
    return f"세션 MCP 재연결 필요 — {' · '.join(hits)}" if hits else ""


def _e2e(issue_id: int, repo: Path) -> tuple[list, str, list]:
    """`#1333` — 운영 저장소에서 스펙 케이스를 다시 돌린다. (결과 목록, 못 돌린 사유, 생략한 케이스 ID).

    `#1466` — 재기동된 서비스를 부르는 E2E 와 「재기동 뒤: 다시」 케이스만이다(`Case.after_restart`). 나머지는 마감 때
    같은 커밋에서 이미 돌았고 재기동이 결과를 바꾸지 않는다.
    """
    from master import case_run as CR
    from master import issue_infra as INF
    got = INF.default_getter(issue_id)
    if not isinstance(got, dict) or got.get("error"):
        return [], f"일감을 읽지 못했다 — {(got or {}).get('error') if isinstance(got, dict) else got}", []
    cases, why = CR.from_body(got.get("description") or "")
    if why:
        return [], why, []
    again = [c for c in cases if c.after_restart]
    # #1337 — 재기동 뒤에는 mcp_call 케이스가 새로 띄운 서버가 아니라 재기동된 운영 8103 을 부른다
    results = CR.run(again, cwd=str(repo),
                     runner=lambda c, cwd: CR.default_runner(c, cwd, env={"AX_MCP_CALL_TARGET": "ops"}))
    return results, "", [c.id for c in cases if not c.after_restart]


def _post_e2e(issue_id: int, failed: list, occupant) -> None:
    from master import interview_ledger as L
    L.record_post_e2e(L.default_root("AXCluster"), issue_id, failed, occupant=occupant)


def _note(issue_id: int, notes: str) -> str:
    from master import issue_infra as INF
    return INF.default_noter(issue_id, notes=notes)


@dataclass
class Deps:
    """대역 주입 자리 — 검사가 실제 systemctl·배달·Redmine 을 건드리지 않게 한다."""
    git: Callable = _git
    track: Callable = _track
    lock: Callable = _lock
    freshness: Callable = _freshness
    restart: Callable = _restart
    active_state: Callable = _active_state
    deliver: Callable = _deliver
    master_local: Callable = _master_local
    note: Callable = _note
    sleep: Callable = time.sleep
    e2e: Callable = _e2e
    post_e2e: Callable = _post_e2e


@dataclass
class Result:
    rc: int = RC_FAIL
    lines: list = field(default_factory=list)
    restarted: list = field(default_factory=list)
    head: str = ""


def run(issue_id: int, *, project: str = "AXCluster", repo: Path | None = None, dry_run: bool = False,
        no_handoff: bool = False, deps: Deps | None = None, out=print) -> Result:
    d = deps or Deps()
    repo = Path(repo or REPO)
    res = Result()

    def say(step: str, msg: str) -> None:
        line = f"[wrapup] #{issue_id} {step}: {msg}"
        res.lines.append(line)
        out(line)

    def fail(step: str, msg: str) -> Result:
        say(step, f"[중요] 멈춘다 — {msg}")
        res.rc = RC_FAIL
        return res

    # ① 마감 확인
    try:
        track = d.track(issue_id, project)
    except Exception as e:                                          # noqa: BLE001
        return fail("finish", f"마감 추적 기록을 읽지 못했다 ({type(e).__name__}: {e})")
    if not track or not track.get("end"):
        return fail("finish", "마감 추적 기록이 없다 — `ax-projects:issue_finish_tool(confirm=True)` 가 먼저다")
    end = str(track["end"])
    try:
        lk = d.lock(project)
    except Exception as e:                                          # noqa: BLE001
        return fail("finish", f"일감 잠금을 읽지 못했다 ({type(e).__name__}: {e})")
    if lk and str(lk.get("issue_id")) == str(issue_id):
        return fail("finish", f"#{issue_id} 잠금이 아직 활성이다 — 마감(finish)이 끝나지 않았다")
    say("finish", f"마감 추적 회차 {track.get('round')} · 끝 커밋 {end[:12]}")

    # ② 저장소 확인
    rc, fetch_out = d.git(repo, "fetch", "-q", "origin")
    if rc:
        return fail("repo", f"origin fetch 실패 (rc={rc}): {fetch_out}")
    rc, branch = d.git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    if rc or branch != "main":
        return fail("repo", f"운영 저장소가 main 이 아니다 ({branch})")
    rc, dirty = d.git(repo, "status", "--porcelain")
    if rc or dirty:
        return fail("repo", f"운영 저장소가 깨끗하지 않다 ({len(dirty.splitlines())}건)")
    _, head = d.git(repo, "rev-parse", "HEAD")
    _, origin = d.git(repo, "rev-parse", "origin/main")
    if head != origin:
        return fail("repo", f"main({head[:12]}) ≠ origin/main({origin[:12]}) — push·pull 이 먼저다")
    rc, _ = d.git(repo, "merge-base", "--is-ancestor", end, "HEAD")
    if rc:
        return fail("repo", f"끝 커밋 {end[:12]} 이 main 에 없다")
    res.head = head
    say("repo", f"main=origin/main={head[:12]} · 깨끗함")

    # ③ 신선도 판정
    try:
        verdicts = d.freshness()
    except Exception as e:                                          # noqa: BLE001
        return fail("fresh", f"서비스 신선도를 재지 못했다 ({type(e).__name__}: {e})")
    unknown = [v for v in verdicts if v.why]
    if unknown:
        return fail("fresh", "판정 불가 — " + " · ".join(f"{v.unit}: {v.why}" for v in unknown))
    targets = [v.unit for v in verdicts if v.stale or v.dep_changed]
    for v in verdicts:
        tag = "[중요] 옛 코드" if v.stale else ("[주의] 의존 변경" if v.dep_changed else
                                              (f"[주의] 의존 판정 불가({v.dep_why})" if v.dep_why else "최신"))
        say("fresh", f"{v.unit}: {tag}")

    # ④ 재기동 — 판정된 것만
    if targets and dry_run:
        say("restart", f"(dry-run) 재기동 대상 {targets}")
    elif targets:
        # `#1059` — 상주마다 자기 oneshot(`WAIT_FOR`)만 기다린다. 기다릴 것이 끝난 상주부터 재기동하고,
        # 상한을 넘긴 상주만 남겨 rc 1 로 보고한다(종전: 대상 전체 합집합이 끝날 때까지 아무것도 재기동하지 않았다).
        waited, pending, done = 0, list(targets), []
        watch_of = {t: tuple(WAIT_FOR.get(t, ONESHOTS)) for t in targets}   # 모르는 상주는 전부 기다린다
        say("restart", f"기다릴 oneshot {sorted({o for t in targets for o in watch_of[t]}) or '없음'} "
                       f"(대상 {targets}) — 상주별: "
                       + " · ".join(f"{t}←{list(watch_of[t]) or '없음'}" for t in targets))

        def recheck(units):
            try:
                again = [v for v in d.freshness() if v.unit in units]
            except Exception as e:                                  # noqa: BLE001
                return f"재기동 뒤 신선도를 재지 못했다 ({type(e).__name__}: {e})"
            left = [v.unit for v in again if v.stale or v.dep_changed or v.why]
            return f"재기동 뒤에도 판정이 남았다 {left}" if left else ""

        while pending:
            units = sorted({o for t in pending for o in watch_of[t]})
            try:
                busy = {u for u in units if d.active_state(u) in ("active", "activating", "deactivating")}
            except Exception as e:                                  # noqa: BLE001
                return fail("restart", f"oneshot 상태 조회 실패 ({type(e).__name__}: {e}) — "
                                       f"재기동하지 않았다 {pending}" + (f" (재기동함 {done})" if done else ""))
            for unit in [t for t in pending if not busy.intersection(watch_of[t])]:
                try:
                    before, after = d.restart(unit)
                except Exception as e:                              # noqa: BLE001
                    return fail("restart", f"{unit} 재기동 실패 ({type(e).__name__}: {e})")
                res.restarted.append((unit, after.get("ExecMainStartTimestamp", "")))
                done.append(unit)
                pending.remove(unit)
                say("restart", f"{unit}: {before.get('ExecMainStartTimestamp', '?')} → "
                               f"{after.get('ExecMainStartTimestamp', '?')} · {after.get('ActiveState', '?')}")
            if not pending:
                break
            blocking = sorted(busy.intersection(o for t in pending for o in watch_of[t]))
            if waited >= WAIT_MAX:
                left = recheck(done) if done else ""
                return fail("restart", f"oneshot 이 {WAIT_MAX}초 넘게 돈다 {blocking} — 재기동하지 않았다 {pending}"
                                       + (f" (재기동함 {done}{' · ' + left if left else ''})" if done else "")
                                       + " — oneshot 이 끝난 뒤 같은 명령을 다시 부르면 남은 상주만 재기동한다")
            say("restart", f"oneshot 실행 중 {blocking} — {pending} 대기 · {WAIT_STEP}초(누적 {waited}초)")
            d.sleep(WAIT_STEP)
            waited += WAIT_STEP
        left = recheck(targets)
        if left:
            return fail("restart", left)
        say("restart", f"재기동 뒤 판정 깨끗 {targets}")
    else:
        say("restart", "재기동 대상 없음")

    # ④-2 🔴 재기동 뒤 E2E (#1333) — 운영 코드로 다시 돌린다. 실패면 잠금·Redmine 은 바꾸지 않고 기록만 남기고
    #   멈춘다 — Stop 훅이 세션을 멈춰 「점유 일감 보류 후 복귀」 Y/N 을 묻게 한다(사용자 결정 2026-12-19)
    if dry_run:
        say("e2e", "(dry-run) 재기동 뒤 E2E 생략")
    else:
        try:
            results, why, passed_by = d.e2e(issue_id, repo)
        except Exception as e:                                      # noqa: BLE001
            results, why, passed_by = [], f"{type(e).__name__}: {e}", []
        omit = f" · 마감 때 통과해 생략 {', '.join(passed_by)}" if passed_by else ""     # #1511 — 실패해도 남긴다
        if why:
            # #1337 — 못 돌린 것도 재기동 뒤 실측 실패로 기록한다(Stop 멈춤 · Y/N 정리가 걸리게)
            unrun = [{"id": "E2E", "level": "E2E", "command": "-", "expect": "재기동 뒤 E2E 실행", "rc": None,
                      "tail": [str(why)[:300]], "ok": False}]
            try:
                d.post_e2e(issue_id, unrun, (lk or {}).get("issue_id"))
                kept = "기록을 남겼다(다음 Stop 에서 Y/N)"
            except Exception as e:                                  # noqa: BLE001
                kept = f"기록도 실패했다 ({type(e).__name__}: {e})"
            return fail("e2e", f"재기동 뒤 E2E 를 돌리지 못했다 — {why} · 잠금·일감 상태는 그대로다. {kept}")
        bad = [r for r in results if not r["ok"]]
        if bad:
            occupant = (lk or {}).get("issue_id")
            try:
                d.post_e2e(issue_id, bad, occupant)
            except Exception as e:                                  # noqa: BLE001
                return fail("e2e", f"E2E 실패 기록 실패 ({type(e).__name__}: {e}) — 실패: "
                                   + "; ".join(f"{r['id']} rc={r['rc']}" for r in bad) + omit)
            return fail("e2e", "재기동 뒤 E2E 실패 — " + " · ".join(
                f"{r['id']} rc={r['rc']} 기대 「{r['expect']}」 끝줄 {(r['tail'] or [''])[-1][:120]}" for r in bad)
                + omit + " · 잠금·일감 상태는 그대로다. 기록을 남겼다(다음 Stop 에서 Y/N)")
        say("e2e", (f"재기동 뒤 E2E {len(results)}/{len(results)} 통과" if results
                    else "재기동 뒤 다시 돌릴 케이스 없음") + omit)

    # ⑤ 인수인계 확인 — 배달 전에. `#1203` — 사용자가 갱신을 거절했으면(--no-handoff) 확인 없이 배달로 간다
    skipped = False
    if no_handoff:
        skipped = True
        say("handoff", "인수인계서 갱신 생략 — 사용자 거절(--no-handoff) · 인계 커밋 없이 배달")
    rc, commits = (0, "skipped") if skipped else d.git(repo, "log", "--format=%h", f"{end}..HEAD", "--", HANDOFF)
    if rc:
        return fail("handoff", f"인수인계서 커밋 조회 실패 (rc={rc}): {commits}")
    if not commits.strip():
        say("handoff", f"인수인계서 대기 — 끝 커밋 {end[:12]} 뒤 `{HANDOFF}` 커밋이 main 에 없다. "
                       "배달하지 않았다(배달 뒤 커밋하면 워커가 뒤처진다 #916). "
                       "사용자에게 이번 작업을 인수인계서에 적을지 묻는다(#1203) — "
                       "허락: 인수인계서 커밋·push 뒤 같은 명령을 다시 실행하면 배달부터 이어진다 · "
                       "거절: 같은 명령에 --no-handoff 를 붙여 다시 실행한다")
        res.rc = RC_HANDOFF
        # `#922` — rc 2 에서도 그때까지의 판정·재기동을 남긴다(재실행 노트는 그 회차 것만 적는다)
        if not dry_run:
            restarted = ", ".join(f"{u} {t}" for u, t in res.restarted) or "없음"
            try:
                got = d.note(issue_id, f"마감 뒤 단계(`master.issue_wrapup`) 1단계: main {head[:12]} · "
                                       f"재기동 {restarted} · 인수인계서 대기(배달 전 정지, rc 2).")
                if isinstance(got, str) and got.startswith("[주의]"):
                    say("note", f"[주의] Redmine 노트 실패 — {got}")
                else:
                    say("note", "Redmine 노트 남김(인수인계 대기)")
            except Exception as e:                                  # noqa: BLE001
                say("note", f"[주의] Redmine 노트 실패 ({type(e).__name__}: {e})")
        return res
    if not skipped:
        say("handoff", f"인수인계서 커밋 {commits.split()[0]} (끝 커밋 뒤)")

    # ⑥ 배달
    if dry_run:
        say("deliver", "(dry-run) master.client update 생략")
        res.rc = RC_DONE
        return res
    try:
        rc, text = d.deliver(repo)
    except Exception as e:                                  # noqa: BLE001
        return fail("deliver", f"master.client update 예외 ({type(e).__name__}: {e})")
    tail = " · ".join(ln.strip() for ln in text.splitlines()[-3:] if ln.strip())
    if rc:
        return fail("deliver", f"master.client update rc={rc} — {tail[-300:]}")
    say("deliver", f"master.client update rc0 — {tail[-200:]}")

    # ⑥-2 마스터 정렬 (#1061)
    for mode in ("--apply", "--check"):
        try:
            rc, text = d.master_local(repo, mode)
        except Exception as e:                              # noqa: BLE001
            return fail("master-local", f"master-local {mode} 예외 ({type(e).__name__}: {e}) — 배달은 끝났다")
        tail = " · ".join(ln.strip() for ln in text.splitlines()[-3:] if ln.strip())
        if rc:
            return fail("master-local", f"master-local {mode} rc={rc} — {tail[-300:]} — 배달은 끝났다")
        say("master-local", f"{mode} rc0 — {tail[-160:]}")

    # ⑥-3 세션 MCP 재연결 안내 (#1275) — 판정 실패도 rc 를 바꾸지 않는다
    session = _session_mcp(d.git, repo, str(track.get("base") or ""), end)
    if session:
        say("session", session)

    # ⑦ 기록
    restarted = ", ".join(f"{u} {t}" for u, t in res.restarted) or "없음"
    note = (f"마감 뒤 단계(`master.issue_wrapup`, 공용 규칙 §1.9): main {head[:12]} · "
            f"재기동 {restarted} · 배달 master.client update rc0 · 마스터 정렬 master-local --apply·--check rc0"
            + (" · 인계 생략 — 사용자 거절(--no-handoff)." if skipped else ".")
            + (f" {session}." if session else ""))
    try:
        got = d.note(issue_id, note)
    except Exception as e:                                          # noqa: BLE001
        return fail("note", f"Redmine 노트 실패 ({type(e).__name__}: {e}) — 배달·재기동은 끝났다")
    if isinstance(got, str) and got.startswith("[주의]"):
        return fail("note", f"Redmine 노트 실패 — {got} — 배달·재기동은 끝났다")
    say("note", "Redmine 노트 남김")
    res.rc = RC_DONE
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m master.issue_wrapup",
                                 description="일감 마감 뒤 단계 — 신선도 판정·재기동·인수인계 확인·배달·기록 (#921)")
    ap.add_argument("issue_id", type=int)
    ap.add_argument("--project", default="AXCluster")
    ap.add_argument("--dry-run", action="store_true", help="판정·확인만 하고 재기동·배달·노트는 하지 않는다")
    ap.add_argument("--no-handoff", action="store_true",
                    help="사용자가 인수인계서 갱신을 거절했다 — 인계 커밋 확인 없이 배달한다(#1203)")
    a = ap.parse_args(argv)
    return run(a.issue_id, project=a.project, dry_run=a.dry_run, no_handoff=a.no_handoff).rc


if __name__ == "__main__":
    sys.exit(main())
