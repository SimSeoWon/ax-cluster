"""경량 플랜 단계 실행 — `#1198` T2.

경량 플랜(`plan_block` 의 `lightweight=<질문 ID>` 표지)은 스펙과 함께 승인한 실행 범위가 표 자체다:
T1 「승인 범위 구현」의 대상 = 고쳐도 되는 파일 목록, T2 「승인 검사 실행」의 검사 = 돌려도 되는 명령 인자 배열.

사용자 결정(2026-12-12, 결정 질문 05a0397b636c 1번): 각 단계는 **헤드리스 서브 에이전트**가 실행한다. 파이썬이
`claude -p --permission-mode dontAsk` 를 승인 범위로 만든 허용 목록과 함께 띄우고(T1: 승인 파일만 편집·쓰기,
T2: 승인 명령만 Bash), 끝난 뒤 git 변경 경로를 승인 목록과 대조한다. 권한 거부나 범위 밖 변경이 하나라도 있으면
결과는 「범위 밖 중단」이고 대화 장부에 남는다. 단계 전진(태스크 → 완료)은 그 태스크의 **최신 실행**에 사람의
결정(보완·재실행·다음)이 기록된 뒤에만 열리고, 「다음」은 통과한 실행에만 받는다(`plan_tools.transition` 관문).

    run_stage(N, "T1"|"T2")              실행 → 판정 → 원본 스트림 저장 → 장부 기록
    review(N, run_id, 결정, 답, prompt_id)  사람의 결정 기록 + Redmine 노트 한 건
    status(N)                            태스크별 실행 목록

실측(Claude Code 2.1.346, 이 기계, 지휘자 탐침):
- `-p --permission-mode dontAsk --permission-prompts none --strict-mcp-config --allowedTools Read "Edit(a.txt)"
  "Bash(git status)"` 에서 `Edit(a.txt)`(작업 디렉터리 기준 경로)는 a.txt 쓰기·편집을 허용했고 b.txt 쓰기·편집은
  묻지 않고 거부됐다. `git status` 와 글자가 다른 Bash(복합 명령)도 거부됐다.
- 결과 JSON 에 `permission_denials`(tool_name·tool_use_id·tool_input)·`is_error`·`result` 등이 실린다.
- 헤드리스에서는 Code 모드가 켜지지 않았다(도구는 Bash·Edit·Write 그대로).
T2 는 어떤 승인 명령이 돌았고 실패했는지를 결정적으로 알아야 하므로 `--output-format stream-json --verbose` 로
받아 이벤트 줄을 읽는다. 지시문은 argv 가 아니라 stdin 으로 넘긴다. 모르는 이벤트는 무시하고, 결과 이벤트가
없으면 「실패」다.

[중요] 범위를 넓히는 길은 여기 없다 — 범위 밖이 필요하면 멈추고 보고하며, 다시 승인받는 것은 스펙 인터뷰다.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from master import interview_ledger as L
from master import plan_block as PB
from master import plan_state as PS
from master import spec_block as SB

STAGES = ("T1", "T2")
DECISIONS = L.RUN_DECISIONS
PASS, FAIL, OUT_OF_SCOPE = L.RUN_PASS, L.RUN_FAIL, L.RUN_OUT_OF_SCOPE
OUT_MARK = "범위 밖:"
# 실측(라이브): 정상 실행이 보고 끝에 「범위 밖: 없음」을 적었다 — 사유가 없는 표지는 멈춤으로 읽지 않는다
NO_REASON = ("없음", "없다", "해당 없음", "해당없음", "none", "n/a", "no")
_STRIP = " \t.。-—–·:"
BASE_TOOLS = ("Read", "Glob", "Grep")
STAGE_TOOLS = {"T1": BASE_TOOLS + ("Edit", "Write"), "T2": BASE_TOOLS + ("Bash",)}   # --tools: 내장 도구 자체를 줄인다
SUMMARY_MAX = 4000
RUNS_DIR = "lightweight_runs"


class LightweightError(ValueError):
    """경량 실행 거절 — 사유 문장을 담는다. 아무것도 쓰지 않았다."""


# ── 명령·지시문 ───────────────────────────────────────────────────────────────

def build_argv(task_id: str, scope: dict, *, exe: str = "claude") -> list[str]:
    """헤드리스 실행 argv. 허용 목록은 승인 범위에서만 만든다 — 그 밖의 허용 옵션은 넣지 않는다."""
    if task_id not in STAGES:
        raise LightweightError(f"경량 실행 단계는 {'·'.join(STAGES)} 뿐이다 — 받은 {task_id!r}")
    tools = list(BASE_TOOLS)
    if task_id == "T1":
        for path in scope["paths"]:
            tools += [f"Edit({path})", f"Write({path})"]
    else:
        tools += [f"Bash({shlex.join(argv)})" for argv in scope["checks"]]
    # 실측(라이브 haiku): T1 에서 읽기 전용 Bash 를 시도해 거부되고 「범위 밖 중단」이 됐다 — 단계에 없는 도구는 아예 싣지 않는다
    return [exe, "-p", "--permission-mode", "dontAsk", "--permission-prompts", "none", "--strict-mcp-config",
            "--output-format", "stream-json", "--verbose", "--tools", ",".join(STAGE_TOOLS[task_id]),
            "--allowedTools", *tools]


def build_prompt(issue_id, task_id: str, spec_text: str, scope: dict, instruction: str = "") -> str:
    """서브 에이전트에게 stdin 으로 넘길 지시문(사실 위주)."""
    n = int(issue_id)
    lines = [f"Redmine 일감 #{n} 경량 플랜 {task_id} 단계 실행이다.", ""]
    if task_id == "T1":
        lines += ["목표: 아래 확정 스펙을 구현한다. 고칠 수 있는 파일은 아래 목록뿐이다.",
                  "쓸 수 있는 도구: 읽기·검색 도구(Read·Glob·Grep)와 허용 파일의 Edit/Write 만 있다. Bash 는 없다 — "
                  "상태 확인은 Read/Glob/Grep 으로 한다.",
                  "허용 파일(저장소 루트 기준):"]
        lines += [f"- {p}" for p in scope["paths"]]
    else:
        lines += ["목표: 아래 승인 명령을 각각 주어진 글자 그대로 실행하고 결과를 보고한다.",
                  "쓸 수 있는 도구: 읽기·검색 도구(Read·Glob·Grep)와 아래 허용 명령만 실행되는 Bash 다.",
                  "Bash 호출 한 번에 명령 하나만 실행한다. 명령을 잇거나(&&·;·|) 바꾸지 않는다. 파일을 고치지 않는다.",
                  "허용 명령:"]
        lines += [f"- {shlex.join(argv)}" for argv in scope["checks"]]
    lines += ["",
              "이 실행에서는 권한 요청을 할 수 없다 — 허용 목록 밖 도구 호출은 묻지 않고 거부된다.",
              f"범위 밖의 작업이 필요하면 그 자리에서 멈추고 「{OUT_MARK}」로 시작하는 줄에 사유를 적는다. "
              f"그 줄은 범위 밖 작업이 필요해 멈출 때만 쓴다 — 없으면 「{OUT_MARK}」 줄을 쓰지 않는다.",
              "커밋하지 않는다.",
              "",
              "## 확정 스펙",
              "",
              (spec_text or "(스펙 영역 없음)").strip()]
    if (instruction or "").strip():
        lines += ["", "## 사용자 보완 지시", "", instruction.strip()]
    return "\n".join(lines) + "\n"


# ── git 스냅샷 ────────────────────────────────────────────────────────────────

def _git(repo, *args) -> str:
    out = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        raise LightweightError(f"git {' '.join(args)} 실패 — {out.stderr.strip()[:200]}")
    return out.stdout


def _hash(repo: Path, rel: str) -> str:
    p = repo / rel
    if p.is_symlink():
        return "link:" + os.readlink(p)
    if p.is_dir():
        return "<dir>"
    if not p.exists():
        return "<deleted>"
    return hashlib.sha256(p.read_bytes()).hexdigest()


def snapshot(repo) -> dict:
    """`{"head": 커밋, "dirty": {경로: 내용 해시}}` — 변경·새 파일(무시 목록 제외) 전부."""
    repo = Path(repo)
    head = _git(repo, "rev-parse", "HEAD").strip()
    raw = subprocess.run(["git", "-C", str(repo), "status", "--porcelain=v1", "-z", "--untracked-files=all"],
                         capture_output=True, timeout=60)
    if raw.returncode != 0:
        raise LightweightError(f"git status 실패 — {raw.stderr.decode(errors='replace').strip()[:200]}")
    parts = raw.stdout.decode("utf-8", errors="surrogateescape").split("\0")
    dirty: dict[str, str] = {}
    i = 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if len(entry) < 4:
            continue
        code, path = entry[:2], entry[3:]
        dirty[path] = _hash(repo, path)
        if "R" in code or "C" in code:            # 이름 바꿈·복사는 다음 칸이 원래 경로다
            if i < len(parts) and parts[i]:
                dirty[parts[i]] = _hash(repo, parts[i])
            i += 1
    return {"head": head, "dirty": dirty}


def changed_paths(before: dict, after: dict) -> list[str]:
    """두 스냅샷 사이에 내용이 달라졌거나 새로 더러워진(또는 깨끗해진) 경로."""
    keys = set(before["dirty"]) | set(after["dirty"])
    return sorted(k for k in keys if before["dirty"].get(k) != after["dirty"].get(k))


# ── 스트림 판독 ───────────────────────────────────────────────────────────────

def parse_stream(text: str) -> dict:
    """stream-json 줄을 읽는다. 모르는 이벤트·깨진 줄은 무시한다.

    `{"bash": [{"id", "command"}], "results": {tool_use_id: is_error}, "final": 결과 이벤트 | None}`
    """
    bash, results, final = [], {}, None
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        kind = ev.get("type")
        if kind == "result":
            final = ev
            continue
        content = (ev.get("message") or {}).get("content") if isinstance(ev.get("message"), dict) else None
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            if kind == "assistant" and block.get("type") == "tool_use" and block.get("name") == "Bash":
                inp = block.get("input")                   # #1306 A — 비정상 타입 블록은 무시한다
                cmd = inp.get("command") if isinstance(inp, dict) else None
                if isinstance(cmd, str) and isinstance(block.get("id"), str):
                    bash.append({"id": block["id"], "command": cmd})
            elif (kind == "user" and block.get("type") == "tool_result"
                  and isinstance(block.get("tool_use_id"), str) and block["tool_use_id"]):
                results[block["tool_use_id"]] = bool(block.get("is_error"))
    return {"bash": bash, "results": results, "final": final}


def _short(value, limit: int = 200) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + "…"


def _checks(scope: dict, parsed: dict) -> list[dict]:
    out = []
    for argv in scope["checks"]:
        cmd = shlex.join(argv)
        runs = [b for b in parsed["bash"] if b["command"].strip() == cmd and b["id"] in parsed["results"]]
        ran = bool(runs)
        failed = (not ran) or parsed["results"][runs[-1]["id"]]
        out.append({"argv": list(argv), "ran": ran, "failed": bool(failed)})
    return out


def _is_stop_line(line: str) -> bool:
    """「범위 밖:」 뒤에 실제 사유가 있는 줄만 멈춤 표지다(「없음」·「none」 등은 아니다)."""
    s = line.strip()
    if not s.startswith(OUT_MARK):
        return False
    rest = s[len(OUT_MARK):].strip(_STRIP).casefold()
    return bool(rest) and rest not in NO_REASON


def judge(task_id: str, scope: dict, *, rc, parsed: dict, before: dict, after: dict) -> dict:
    """실행 결과 판정 — 범위 밖 중단 → 실패 → 통과 순."""
    final = parsed["final"]
    denials = [{"tool_name": d.get("tool_name", ""), "input": _short(d.get("tool_input", ""))}
               for d in ((final or {}).get("permission_denials") or []) if isinstance(d, dict)]
    changed = changed_paths(before, after)
    allowed = set(scope["paths"]) if task_id == "T1" else set()
    out_of_scope = [p for p in changed if p not in allowed]
    summary = str((final or {}).get("result") or "")
    reasons, status = [], PASS
    if denials:
        reasons.append(f"권한 거부 {len(denials)}건 — " + ", ".join(d["tool_name"] for d in denials))
    if out_of_scope:
        reasons.append("승인 밖 변경 — " + ", ".join(out_of_scope))
    if after["head"] != before["head"]:
        reasons.append(f"HEAD 이동 {before['head'][:10]} → {after['head'][:10]} — 커밋 금지")
    if any(_is_stop_line(ln) for ln in summary.splitlines()):
        reasons.append("에이전트가 범위 밖 작업이 필요하다고 멈췄다")
    checks = _checks(scope, parsed) if task_id == "T2" else []
    if reasons:
        status = OUT_OF_SCOPE
    else:
        if rc != 0:
            reasons.append(f"종료 코드 {rc}")
        if final is None:
            reasons.append("결과 이벤트가 없다")
        elif final.get("is_error"):
            reasons.append(f"결과 오류 ({final.get('subtype') or 'is_error'})")
        missing = [shlex.join(c["argv"]) for c in checks if not c["ran"]]
        failing = [shlex.join(c["argv"]) for c in checks if c["ran"] and c["failed"]]
        if missing:
            reasons.append("실행 안 된 승인 명령 — " + " · ".join(missing))
        if failing:
            reasons.append("실패한 승인 명령 — " + " · ".join(failing))
        status = FAIL if reasons else PASS
    if len(summary) > SUMMARY_MAX:
        summary = summary[:SUMMARY_MAX] + "…"
    return {"status": status, "reasons": reasons, "changed": changed, "out_of_scope": out_of_scope,
            "denials": denials, "checks": checks, "summary": summary,
            "cost": (final or {}).get("total_cost_usd"), "session_id": (final or {}).get("session_id", "")}


# ── 실행 ──────────────────────────────────────────────────────────────────────

def _default_getter(issue_id):
    from master import plan_tools as PT
    return PT._default_getter(issue_id)


def _default_runner(argv, *, cwd, input, timeout):
    return subprocess.run(argv, cwd=cwd, input=input, capture_output=True, text=True, timeout=timeout)


def _ledger_root(ledger_root):
    return Path(ledger_root) if ledger_root is not None else L.default_root()


def _load_plan(issue_id, getter) -> tuple[str, PB.IssuePlan, dict]:
    got = (getter or _default_getter)(issue_id)
    if not isinstance(got, dict) or got.get("error"):
        reason = got.get("error") if isinstance(got, dict) else "응답 형식이 아니다"
        raise LightweightError(f"#{issue_id} 를 읽지 못했다 — {reason}")
    body = got.get("description") or ""
    try:
        plan = PB.parse(body)
    except PB.PlanError as e:
        raise LightweightError(f"#{issue_id} 플랜 영역을 읽지 못했다 — {e}") from e
    if plan is None or not plan.lightweight_approval:
        raise LightweightError(f"#{issue_id} 는 경량 플랜이 아니다 — 일반 플랜은 이 실행기를 쓰지 않는다")
    try:
        scope = PB.lightweight_scope(plan)
    except PB.PlanError as e:
        raise LightweightError(f"#{issue_id} 경량 실행 범위를 읽지 못했다 — {e}") from e
    return body, plan, scope


def _check_repo(repo: Path, issue_id: int) -> None:
    try:
        inside = _git(repo, "rev-parse", "--is-inside-work-tree").strip()
        top = Path(_git(repo, "rev-parse", "--show-toplevel").strip()).resolve()
        branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD").strip()
    except (LightweightError, OSError, subprocess.SubprocessError) as e:
        raise LightweightError(f"{repo} 는 git 작업 트리가 아니다 — {e}") from e
    if inside != "true" or top != repo.resolve():
        raise LightweightError(f"{repo} 는 git 작업 트리의 루트가 아니다(루트 {top})")
    if branch != f"issue/{issue_id}":
        raise LightweightError(f"{repo} 의 브랜치가 {branch} 다 — issue/{issue_id} 에서만 실행한다")


def run_stage(issue_id, task_id: str, *, repo, ledger_root=None, getter=None, runner=None, exe: str = "claude",
              instruction: str = "", timeout: int = 1800) -> dict:
    """경량 플랜 한 단계를 헤드리스로 실행하고 판정·기록한다. 거절이면 `LightweightError`(아무것도 안 쓴다)."""
    n = int(issue_id)
    log = []
    if task_id not in STAGES:
        raise LightweightError(f"경량 실행 단계는 {'·'.join(STAGES)} 뿐이다 — 받은 {task_id!r}")
    body, plan, scope = _load_plan(n, getter)
    task = plan.task(task_id)
    if task.state != PS.WORKING:
        raise LightweightError(f"#{n} {task_id} 상태가 {task.state} 다 — 작업중일 때만 실행한다")
    repo = Path(repo)
    _check_repo(repo, n)
    root = _ledger_root(ledger_root)
    try:
        prev = L.latest_run(root, n, task_id)
    except L.LedgerError as e:
        raise LightweightError(str(e)) from e
    if prev is not None and not prev.get("review"):
        raise LightweightError(f"#{n} {task_id} 의 이전 실행 {prev['id']}({prev['status']})을 아직 검토하지 않았다 "
                               "— 이전 결과를 먼저 검토(review)한다")
    argv = build_argv(task_id, scope, exe=exe)
    prompt = build_prompt(n, task_id, SB.parse(body) or "", scope, instruction)
    before = snapshot(repo)
    run_id = uuid4().hex[:12]
    log.append(f"[lightweight] #{n} {task_id} 실행 {run_id} 시작 — HEAD {before['head'][:10]} · "
               f"기존 변경 {len(before['dirty'])}건 · 허용 {len(argv) - argv.index('--allowedTools') - 1}개")
    started = datetime.now()
    rc, stdout, stderr = None, "", ""
    try:
        done = (runner or _default_runner)(argv, cwd=str(repo), input=prompt, timeout=timeout)
        rc, stdout, stderr = done.returncode, done.stdout or "", done.stderr or ""
    except subprocess.TimeoutExpired as e:
        rc = "timeout"
        stdout = e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        stderr = f"시간 초과 {timeout}초"
    except OSError as e:
        raise LightweightError(f"서브 에이전트를 띄우지 못했다 — {type(e).__name__}: {e}") from e
    after = snapshot(repo)
    parsed = parse_stream(stdout)
    verdict = judge(task_id, scope, rc=rc, parsed=parsed, before=before, after=after)
    if rc == "timeout":
        verdict["reasons"].append(stderr)
        if verdict["status"] == PASS:
            verdict["status"] = FAIL
    raw_dir = root / RUNS_DIR
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_path = raw_dir / f"{run_id}.jsonl"
    raw_path.write_text(stdout, encoding="utf-8")
    if stderr.strip():
        raw_path.with_suffix(".stderr.txt").write_text(stderr, encoding="utf-8")
    item = {"id": run_id, "issue_id": n, "task": task_id, "status": verdict["status"],
            "reasons": verdict["reasons"], "changed": verdict["changed"], "out_of_scope": verdict["out_of_scope"],
            "denials": verdict["denials"], "checks": verdict["checks"], "summary": verdict["summary"],
            "cost": verdict["cost"], "session_id": verdict["session_id"], "raw_path": str(raw_path),
            "rc": rc, "head_before": before["head"], "head_after": after["head"],
            "instruction": (instruction or "").strip(),
            "duration_s": round((datetime.now() - started).total_seconds(), 1)}
    try:
        L.record_run(root, item)
    except L.LedgerError as e:
        raise LightweightError(f"실행 {run_id} 를 장부에 남기지 못했다 — {e} (원본 {raw_path})") from e
    log.append(f"[lightweight] #{n} {task_id} 실행 {run_id} 끝 — {verdict['status']} · rc {rc} · "
               f"변경 {len(verdict['changed'])}건 · 거부 {len(verdict['denials'])}건")
    log += [f"[lightweight]   사유: {r}" for r in verdict["reasons"]]
    nxt = ("결과(상태·사유·변경·요약)를 사용자에게 보이고 보완·재실행·다음 중 하나를 결정 질문으로 묻는다"
           + (" — 범위 밖 중단은 멈추고 보고한다(범위를 넓히지 않는다)" if verdict["status"] == OUT_OF_SCOPE else "")
           + f". 답을 받으면 review #{n} {run_id}")
    return {"ok": True, "issue_id": n, "task": task_id, "run_id": run_id, **verdict, "raw_path": str(raw_path),
            "next": nxt, "log": log}


# ── 검토 ──────────────────────────────────────────────────────────────────────

def _default_updater(issue_id, *, description: str, notes: str) -> str:
    from master import plan_tools as PT
    return PT._default_updater(issue_id, description=description, notes=notes)


def review(issue_id, run_id: str, decision: str, user_answer: str, *, prompt_id: str, ledger_root=None,
           getter=None, updater=None) -> dict:
    """최신 실행에 사람의 결정을 남기고 Redmine 에 노트 한 건을 단다(본문은 읽은 그대로 돌려 쓴다)."""
    n = int(issue_id)
    root = _ledger_root(ledger_root)

    def on_review(run: dict, rev: dict) -> None:
        got = (getter or _default_getter)(n)
        if not isinstance(got, dict) or got.get("error"):
            reason = got.get("error") if isinstance(got, dict) else "응답 형식이 아니다"
            raise LightweightError(f"#{n} 를 읽지 못했다 — {reason}")
        note = "\n".join([
            f"[ax:lightweight-review] 경량 플랜 {run['task']} 실행 {run['id']} — {run['status']}",
            "",
            "사유: " + (" · ".join(run.get("reasons") or []) or "없음"),
            "변경: " + (", ".join(run.get("changed") or []) or "없음"),
            f"사용자 결정: {rev['decision']}",
            "",
            "## 사용자 답",
            "",
            rev["user_answer"]])
        out = str((updater or _default_updater)(n, description=got.get("description") or "", notes=note))
        if out.startswith("[주의]"):
            raise LightweightError(out)

    try:
        run = L.review_run(root, n, run_id, decision, user_answer, prompt_id, on_review=on_review)
    except L.LedgerError as e:
        raise LightweightError(str(e)) from e
    if decision == "다음":
        nxt = f"ax-projects:plan_transition_tool #{n} {run['task']} 완료 (근거에 실행 {run_id})"
    else:
        nxt = f"run_stage 다시 — python -m master.lightweight_run run {n} {run['task']}" + (
            " --instruction-file <보완 지시>" if decision == "보완" else "")
    return {"ok": True, "issue_id": n, "run_id": run_id, "task": run["task"], "status": run["status"],
            "decision": decision, "next": nxt,
            "log": [f"[lightweight] #{n} {run['task']} 실행 {run_id} 검토 — {decision}"]}


def status(issue_id, ledger_root=None) -> dict:
    """태스크별 실행 목록(오래된 것부터)."""
    n = int(issue_id)
    try:
        runs = L.runs_of(_ledger_root(ledger_root), n)
    except L.LedgerError as e:
        raise LightweightError(str(e)) from e
    by_task: dict[str, list] = {t: [] for t in STAGES}
    for r in runs:
        by_task.setdefault(r["task"], []).append(
            {"run_id": r["id"], "at": r["at"], "status": r["status"], "reasons": r.get("reasons", []),
             "review": (r.get("review") or {}).get("decision", "")})
    return {"ok": True, "issue_id": n, "runs": by_task}


# ── CLI ───────────────────────────────────────────────────────────────────────

def default_repo(issue_id) -> Path:
    """issue_flow 와 같은 규칙으로 정한 일감 worktree(`master_workspace.issue_worktree_root/<N>`)."""
    from master import issue_flow as IF
    _, wt_root, why = IF._workspace(None, None, IF.WORKSPACE_PROJECT)
    if wt_root is None:
        raise LightweightError(why or "일감 worktree 위치를 정하지 못했다")
    return IF._wt_path(wt_root, issue_id)


def _read_file(path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError as e:
        raise LightweightError(f"{path} 를 읽지 못했다 — {e}") from e


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m master.lightweight_run", description="경량 플랜 단계 실행 (#1198)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    run_p = sub.add_parser("run")
    run_p.add_argument("issue", type=int)
    run_p.add_argument("task", choices=STAGES)
    run_p.add_argument("--repo")
    run_p.add_argument("--instruction-file")
    rev_p = sub.add_parser("review")
    rev_p.add_argument("issue", type=int)
    rev_p.add_argument("run_id")
    rev_p.add_argument("decision", choices=DECISIONS)
    rev_p.add_argument("--answer-file", required=True)
    rev_p.add_argument("--prompt-id", required=True)
    st_p = sub.add_parser("status")
    st_p.add_argument("issue", type=int)
    args = ap.parse_args(argv)
    try:
        if args.cmd == "run":
            repo = Path(args.repo) if args.repo else default_repo(args.issue)
            instruction = _read_file(args.instruction_file) if args.instruction_file else ""
            out = run_stage(args.issue, args.task, repo=repo, instruction=instruction)
        elif args.cmd == "review":
            out = review(args.issue, args.run_id, args.decision, _read_file(args.answer_file).strip(),
                         prompt_id=args.prompt_id)
        else:
            out = status(args.issue)
    except (LightweightError, PB.PlanError) as e:
        print(json.dumps({"ok": False, "why": str(e)}, ensure_ascii=False, indent=1))
        return 1
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
