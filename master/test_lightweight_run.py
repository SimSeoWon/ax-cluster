"""경량 플랜 단계 실행(`#1198` T2) 계약 테스트 — 승인 범위 밖이면 「범위 밖 중단」이 되는가,
사람의 결정 없이 단계가 전진하지 못하는가.

실 claude CLI·Redmine·운영 장부를 쓰지 않는다 — 임시 git 저장소·임시 장부·가짜 실행기·getter/updater 주입.
실행: .venv/bin/python master/test_lightweight_run.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import interview_ledger as L    # noqa: E402
from master import lightweight_run as LR    # noqa: E402
from master import plan_block as PB    # noqa: E402
from master import plan_tools as PT    # noqa: E402
from master import testkit_issue as TK    # noqa: E402

PASS = FAIL = 0
ISSUE = 1198
QID = "05a0397b636c"
PATHS = ["master/a.py"]
CHECKS = [["python3", "master/test_a.py"], ["git", "status", "--short"]]


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def refused(fn, *a, **kw) -> str:
    try:
        fn(*a, **kw)
    except (LR.LightweightError, PB.PlanError) as e:
        return str(e)
    return ""


def _issue(t1="작업중", t2="대기", lightweight=True) -> TK.FakeIssue:
    tasks = [PB.IssuePlanTask("T1", t1, "승인 범위 구현", json.dumps(PATHS), [], ""),
             PB.IssuePlanTask("T2", t2, "승인 검사 실행", "", ["T1"], json.dumps(CHECKS)),
             PB.IssuePlanTask("T3", "대기", "마감", "", ["T2"], "")]
    if t2 != "대기":
        tasks[0].state, tasks[0].evidence = "완료", "실행 근거"
    return TK.FakeIssue(PB.append(TK.spec_body(), tasks, lightweight=QID if lightweight else None))


def _git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


def _repo(base: Path, branch: str = f"issue/{ISSUE}") -> Path:
    repo = base / "repo"
    (repo / "master").mkdir(parents=True)
    _git(repo, "init", "-q", "-b", branch)
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    (repo / "master/a.py").write_text("A = 1\n")
    (repo / "master/b.py").write_text("B = 1\n")
    (repo / "pre.txt").write_text("기존\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "init")
    (repo / "pre.txt").write_text("기존 변경 — 실행 전부터 더럽다\n")
    return repo


def _line(ev) -> str:
    return json.dumps(ev, ensure_ascii=False)


def _stream(*, bash=(), result="완료", is_error=False, denials=(), final=True) -> str:
    """bash: (명령, 실패 여부) 목록."""
    out = [_line({"type": "system", "subtype": "init"}), "깨진 줄 {"]
    for i, (cmd, err) in enumerate(bash):
        tid = f"tu{i}"
        out.append(_line({"type": "assistant", "message": {"content": [
            {"type": "text", "text": "실행"},
            {"type": "tool_use", "id": tid, "name": "Bash", "input": {"command": cmd}}]}}))
        out.append(_line({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": tid, "is_error": err, "content": "출력"}]}}))
    if final:
        out.append(_line({"type": "result", "subtype": "success", "is_error": is_error, "result": result,
                          "permission_denials": list(denials), "session_id": "s1", "total_cost_usd": 0.01,
                          "num_turns": 3}))
    return "\n".join(out) + "\n"


def _runner(stdout: str, *, writes=None, rc=0, seen=None):
    def run(argv, *, cwd, input, timeout):
        if seen is not None:
            seen.update(argv=argv, input=input, cwd=cwd)
        for rel, text in (writes or {}).items():
            p = Path(cwd) / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        return SimpleNamespace(returncode=rc, stdout=stdout, stderr="")
    return run


def _prompt(root, text, session="s"):
    return L.record_prompt(root, text, session=session, source="test")["id"]


def _run(iss, repo, ledger, task="T1", **kw):
    return LR.run_stage(ISSUE, task, repo=repo, ledger_root=ledger, getter=iss.get, **kw)


def _review(iss, ledger, run_id, decision, text="응답"):
    pid = _prompt(ledger, text)
    return LR.review(ISSUE, run_id, decision, text, prompt_id=pid, ledger_root=ledger, getter=iss.get,
                     updater=iss.update)


def t_argv():
    scope = {"paths": PATHS, "checks": CHECKS}
    a1 = LR.build_argv("T1", scope)
    a2 = LR.build_argv("T2", scope)
    for name, argv in (("T1", a1), ("T2", a2)):
        check(f"{name} argv: dontAsk", argv[argv.index("--permission-mode") + 1] == "dontAsk", str(argv))
        check(f"{name} argv: permission-prompts none", argv[argv.index("--permission-prompts") + 1] == "none")
        check(f"{name} argv: strict-mcp-config·stream-json·verbose", "--strict-mcp-config" in argv
              and argv[argv.index("--output-format") + 1] == "stream-json" and "--verbose" in argv)
        check(f"{name} argv: 위험 옵션 없음", not any("bypass" in a or "dangerously" in a for a in argv), str(argv))
        check(f"{name} argv: --tools 는 --allowedTools 앞", argv.index("--tools") < argv.index("--allowedTools"),
              str(argv))
    check("T1 --tools = 읽기·검색 + Edit·Write", a1[a1.index("--tools") + 1] == "Read,Glob,Grep,Edit,Write", str(a1))
    check("T2 --tools = 읽기·검색 + Bash", a2[a2.index("--tools") + 1] == "Read,Glob,Grep,Bash", str(a2))
    tools1 = a1[a1.index("--allowedTools") + 1:]
    tools2 = a2[a2.index("--allowedTools") + 1:]
    check("T1 허용 목록 = 기본 + 승인 파일 Edit·Write", tools1 == ["Read", "Glob", "Grep", "Edit(master/a.py)",
                                                                 "Write(master/a.py)"], str(tools1))
    check("T2 허용 목록 = 기본 + 승인 명령 Bash", tools2 == ["Read", "Glob", "Grep", "Bash(python3 master/test_a.py)",
                                                              "Bash(git status --short)"], str(tools2))
    check("T3 거절", "T1·T2" in refused(LR.build_argv, "T3", scope))
    p = LR.build_prompt(ISSUE, "T2", "### 스펙", scope, "더 보라")
    check("지시문: 명령·범위 밖 표지·커밋 금지·보완", "git status --short" in p and "「범위 밖:」" in p
          and "커밋하지 않는다" in p and "더 보라" in p and "권한 요청을 할 수 없다" in p
          and "허용 명령만 실행되는 Bash" in p, p)
    p1 = LR.build_prompt(ISSUE, "T1", "### 스펙", scope)
    check("지시문 T1: Bash 없음·상태 확인은 읽기 도구", "Bash 는 없다" in p1 and "Read/Glob/Grep" in p1
          and "Edit/Write" in p1, p1)


def t_refusals(base: Path):
    repo, ledger = _repo(base), base / "ledger"
    run = _runner(_stream())
    plain = _issue(lightweight=False)
    check("일반 플랜 거절", "경량 플랜이 아니다" in refused(_run, plain, repo, ledger, runner=run))
    check("작업중 아님 거절", "작업중" in refused(_run, _issue(t1="대기"), repo, ledger, runner=run))
    check("T3 거절", "T1·T2" in refused(_run, _issue(), repo, ledger, task="T3", runner=run))
    other = _repo(base / "o", branch="main")
    check("브랜치 거절", "issue/1198" in refused(_run, _issue(), other, ledger, runner=run))
    check("작업 트리 아님 거절", "작업 트리" in refused(_run, _issue(), base / "ledger-none", ledger, runner=run))
    check("거절은 장부를 쓰지 않는다", not (ledger / L.STATE_NAME).exists())
    iss = _issue()
    first = _run(iss, repo, ledger, runner=_runner(_stream(), writes={"master/a.py": "A = 2\n"}))
    why = refused(_run, iss, repo, ledger, runner=run)
    check("검토 안 한 이전 실행 거절", "먼저 검토" in why and first["run_id"] in why, why)


def t_t1_pass(base: Path):
    repo, ledger = _repo(base), base / "ledger"
    seen = {}
    iss = _issue()
    out = _run(iss, repo, ledger, runner=_runner(_stream(result="구현했다"), writes={"master/a.py": "A = 2\n"},
                                                    seen=seen))
    check("T1 통과", out["status"] == "통과" and out["changed"] == ["master/a.py"] and not out["reasons"], str(out))
    check("기존 변경은 변경으로 세지 않는다", "pre.txt" not in out["changed"])
    check("지시문은 stdin 으로", "master/a.py" in seen["input"] and seen["input"] not in seen["argv"])
    check("원본 스트림 저장", Path(out["raw_path"]).read_text().count("\n") >= 3
          and Path(out["raw_path"]).parent == ledger / "lightweight_runs")
    rec = L.latest_run(ledger, ISSUE, "T1")
    check("장부 기록", rec and rec["id"] == out["run_id"] and rec["review"] is None and rec["status"] == "통과")
    check("다음 할 일 안내", "보완·재실행·다음" in out["next"])
    check("요약·비용", out["summary"] == "구현했다" and out["cost"] == 0.01 and out["session_id"] == "s1")


def t_t1_out_of_scope(base: Path):
    cases = (
        ("범위 밖 파일 변경", dict(writes={"master/a.py": "A = 2\n", "master/b.py": "B = 2\n"}), "master/b.py"),
        ("새 파일", dict(writes={"master/new.py": "x\n"}), "master/new.py"),
        ("권한 거부", dict(denials=[{"tool_name": "Write", "tool_use_id": "x",
                                     "tool_input": {"file_path": "master/b.py"}}]), "권한 거부"),
        ("범위 밖: 줄", dict(result="못 했다\n범위 밖: master/b.py 도 고쳐야 한다"), "범위 밖 작업"),
        ("범위 밖: 사유 있는 줄", dict(result="범위 밖: b.txt 수정 필요"), "범위 밖 작업"),
    )
    for i, (name, kw, needle) in enumerate(cases):
        repo, ledger = _repo(base / str(i)), base / str(i) / "ledger"
        writes = kw.pop("writes", {"master/a.py": "A = 3\n"})
        out = _run(_issue(), repo, ledger, runner=_runner(_stream(**kw), writes=writes))
        check(f"T1 {name} → 범위 밖 중단", out["status"] == "범위 밖 중단"
              and any(needle in r for r in out["reasons"]), str(out))
    repo, ledger = _repo(base / "head"), base / "head" / "ledger"

    def committing(argv, *, cwd, input, timeout):
        (Path(cwd) / "master/a.py").write_text("A = 9\n")
        _git(cwd, "commit", "-qam", "커밋")
        return SimpleNamespace(returncode=0, stdout=_stream(), stderr="")
    out = _run(_issue(), repo, ledger, runner=committing)
    check("HEAD 이동 → 범위 밖 중단", out["status"] == "범위 밖 중단" and any("HEAD" in r for r in out["reasons"]),
          str(out))
    denied = L.latest_run(ledger, ISSUE, "T1")
    check("범위 밖 중단도 장부에 남는다", denied and denied["status"] == "범위 밖 중단")


def t_no_reason_marker(base: Path):
    """라이브 실측 — 정상 실행이 「범위 밖: 없음」을 적어도 멈춤이 아니다."""
    for i, text in enumerate(("구현했다\n범위 밖: 없음", "범위 밖: none", "범위 밖: 해당 없음.", "범위 밖: N/A",
                              "범위 밖:", "범위 밖: —")):
        repo, ledger = _repo(base / str(i)), base / str(i) / "ledger"
        out = _run(_issue(), repo, ledger, runner=_runner(_stream(result=text), writes={"master/a.py": "A = 2\n"}))
        check(f"사유 없는 표지 {text!r} → 통과", out["status"] == "통과", str(out))
    p = LR.build_prompt(ISSUE, "T1", "### 스펙", {"paths": PATHS, "checks": CHECKS})
    check("지시문: 범위 밖 줄은 멈출 때만", "멈출 때만" in p and "쓰지 않는다" in p, p)


def t_t2(base: Path):
    ok = [("python3 master/test_a.py", False), ("git status --short", False)]
    cases = (
        ("모두 통과", dict(bash=ok), "통과", ""),
        ("명령 누락", dict(bash=ok[:1]), "실패", "실행 안 된"),
        ("명령 실패", dict(bash=[ok[0], ("git status --short", True)]), "실패", "실패한 승인 명령"),
        ("결과 이벤트 없음", dict(bash=ok, final=False), "실패", "결과 이벤트"),
        ("is_error", dict(bash=ok, is_error=True), "실패", "결과 오류"),
    )
    for i, (name, kw, want, needle) in enumerate(cases):
        repo, ledger = _repo(base / str(i)), base / str(i) / "ledger"
        out = _run(_issue(t2="작업중"), repo, ledger, task="T2", runner=_runner(_stream(**kw)))
        check(f"T2 {name} → {want}", out["status"] == want and (not needle or any(needle in r for r in out["reasons"])),
              str(out))
    c = out["checks"]
    check("T2 checks 칸", c and c[0]["argv"] == CHECKS[0] and c[0]["ran"] and not c[0]["failed"], str(c))
    repo, ledger = _repo(base / "rc"), base / "rc" / "ledger"
    out = _run(_issue(t2="작업중"), repo, ledger, task="T2", runner=_runner(_stream(bash=ok), rc=1))
    check("T2 rc≠0 → 실패", out["status"] == "실패" and any("종료 코드" in r for r in out["reasons"]), str(out))
    repo, ledger = _repo(base / "w"), base / "w" / "ledger"
    out = _run(_issue(t2="작업중"), repo, ledger, task="T2",
               runner=_runner(_stream(bash=ok), writes={"master/a.py": "A = 5\n"}))
    check("T2 파일 변경 → 범위 밖 중단", out["status"] == "범위 밖 중단", str(out))


def t_review_and_gate(base: Path):
    repo, ledger = _repo(base), base / "ledger"
    iss = _issue()
    good = _run(iss, repo, ledger, runner=_runner(_stream(), writes={"master/a.py": "A = 2\n"}))
    gate = dict(getter=iss.get, updater=iss.update, ledger_root=ledger)
    why = refused(PT.transition, ISSUE, "T1", "완료", "근거", **gate)
    check("관문: 검토 전 완료 거절", "검토하지 않았다" in why and "완료" not in PB.parse(iss.body).tasks[0].state, why)
    check("검토: 빈 답 거절", "비었다" in refused(LR.review, ISSUE, good["run_id"], "다음", " ",
                                              prompt_id=_prompt(ledger, "x"), ledger_root=ledger,
                                              getter=iss.get, updater=iss.update))
    check("검토: 모르는 결정 거절", "중 하나" in refused(_review, iss, ledger, good["run_id"], "글쎄"))
    check("검토: 모르는 실행 거절", "없다" in refused(_review, iss, ledger, "nope", "다음"))
    pid = _prompt(ledger, "다른 말")
    check("검토: 답이 실제 입력과 다르면 거절", "일치하지" in refused(
        LR.review, ISSUE, good["run_id"], "다음", "다음", prompt_id=pid, ledger_root=ledger, getter=iss.get,
        updater=iss.update))
    _prompt(ledger, "그 뒤 입력")
    check("검토: 현재 입력이 아닌 prompt 거절", "현재 사용자 입력" in refused(
        LR.review, ISSUE, good["run_id"], "다음", "다른 말", prompt_id=pid, ledger_root=ledger, getter=iss.get,
        updater=iss.update))
    notes_before = len(iss.notes)
    check("검토 거절은 노트를 남기지 않는다", len(iss.notes) == notes_before and not L.latest_run(
        ledger, ISSUE, "T1")["review"])
    body_before = iss.body
    out = _review(iss, ledger, good["run_id"], "보완", "a.py 주석도 고쳐")
    check("검토: 보완 기록·다시 실행 안내", out["ok"] and "run_stage 다시" in out["next"], str(out))
    check("검토 노트 한 건 · 본문 그대로", len(iss.notes) == notes_before + 1 and iss.body == body_before
          and good["run_id"] in iss.notes[-1] and "a.py 주석도 고쳐" in iss.notes[-1] and "보완" in iss.notes[-1],
          iss.notes[-1])
    check("검토: 두 번 거절", "이미 검토" in refused(_review, iss, ledger, good["run_id"], "다음"))
    why = refused(PT.transition, ISSUE, "T1", "완료", "근거", **gate)
    check("관문: 보완 뒤 완료 거절", "보완" in why, why)
    bad = _run(iss, repo, ledger, runner=_runner(_stream(), writes={"master/b.py": "B = 9\n"}))
    check("두 번째 실행은 범위 밖", bad["status"] == "범위 밖 중단", str(bad))
    check("검토: 옛 실행 거절", "최신 실행이 아니다" in refused(_review, iss, ledger, good["run_id"], "다음"))
    check("검토: 범위 밖 실행에 다음 거절", "통과한 실행에만" in refused(_review, iss, ledger, bad["run_id"], "다음"))
    _review(iss, ledger, bad["run_id"], "재실행")
    (repo / "master/b.py").write_text("B = 1\n")
    third = _run(iss, repo, ledger, runner=_runner(_stream(), writes={"master/a.py": "A = 7\n"}))
    check("세 번째 실행 통과", third["status"] == "통과", str(third))
    why = refused(PT.transition, ISSUE, "T1", "완료", "근거", **gate)
    check("관문: 최신 실행 검토 전 거절", third["run_id"] in why, why)
    out = _review(iss, ledger, third["run_id"], "다음", "다음")
    check("검토: 다음 → 완료 전이 안내", "plan_transition_tool" in out["next"] and third["run_id"] in out["next"],
          str(out))
    done = PT.transition(ISSUE, "T1", "완료", f"실행 {third['run_id']} 통과·다음", **gate)
    check("관문: 다음 뒤 완료 허용", done["ok"] and PB.parse(iss.body).tasks[0].state == "완료", str(done))
    st = LR.status(ISSUE, ledger_root=ledger)
    check("status: 태스크별 실행 3건", [r["review"] for r in st["runs"]["T1"]] == ["보완", "재실행", "다음"], str(st))


def t_older_run_gate(base: Path):
    """다음까지 받은 실행 뒤에 새 실행이 생기면 관문은 새 실행을 본다."""
    repo, ledger = _repo(base), base / "ledger"
    iss = _issue()
    first = _run(iss, repo, ledger, runner=_runner(_stream(), writes={"master/a.py": "A = 2\n"}))
    _review(iss, ledger, first["run_id"], "다음", "다음")
    _run(iss, repo, ledger, runner=_runner(_stream(), writes={"master/a.py": "A = 3\n"}))
    why = refused(PT.transition, ISSUE, "T1", "완료", "근거", getter=iss.get, updater=iss.update, ledger_root=ledger)
    check("관문: 옛 실행의 다음으로는 완료 못 함", "검토하지 않았다" in why, why)
    why = refused(PT.transition, ISSUE, "T1", "완료", "근거", getter=iss.get, updater=iss.update,
                  ledger_root=base / "empty")
    check("관문: 실행 기록 없음 거절", "기록이 없다" in why, why)


def t_plain_plan_unchanged(base: Path):
    iss = TK.issue_with_plan([{"id": "T1", "goal": "읽기", "check": "단위"}])
    PT.transition(1, "T1", "작업중", getter=iss.get, updater=iss.update)
    out = PT.transition(1, "T1", "완료", "검사 3/3 통과", getter=iss.get, updater=iss.update,
                        ledger_root=base / "empty")
    check("일반 플랜 완료는 관문 없음", out["ok"] and out["to"] == "완료", str(out))
    iss = _issue()
    out = PT.transition(ISSUE, "T1", "대기", getter=iss.get, updater=iss.update, ledger_root=base / "empty")
    check("경량 플랜의 완료 밖 전이는 관문 없음", out["ok"], str(out))


def t_parse_stream_types_1306():
    """#1306 A — input 이 dict 아님 · id/tool_use_id 비문자열이면 예외 없이 그 블록을 무시한다."""
    evs = [{"type": "assistant", "message": {"content": [
               {"type": "tool_use", "name": "Bash", "input": "ls", "id": "a"},
               {"type": "tool_use", "name": "Bash", "input": {"command": "ls"}, "id": ["x"]},
               {"type": "tool_use", "name": "Bash", "input": {"command": "pwd"}, "id": "ok"}]}},
           {"type": "user", "message": {"content": [
               {"type": "tool_result", "tool_use_id": ["x"], "is_error": False},
               {"type": "tool_result", "tool_use_id": "ok", "is_error": False}]}}]
    try:
        got = LR.parse_stream("\n".join(json.dumps(e) for e in evs))
    except Exception as e:                               # noqa: BLE001 — 고치기 전 모양
        check("#1306 A 비정상 타입에 예외 없음", False, f"{type(e).__name__}: {e}")
        return
    check("#1306 A 정상 블록만 남는다", got["bash"] == [{"id": "ok", "command": "pwd"}] and got["results"] == {"ok": False},
          str(got))


def main() -> int:
    t_argv()
    t_parse_stream_types_1306()
    for fn in (t_refusals, t_t1_pass, t_t1_out_of_scope, t_no_reason_marker, t_t2, t_review_and_gate, t_older_run_gate,
               t_plain_plan_unchanged):
        with tempfile.TemporaryDirectory(prefix="ax-lightweight-") as d:
            try:
                fn(Path(d))
            except Exception as e:                       # noqa: BLE001
                check(f"{fn.__name__} 예외 없음", False, f"{type(e).__name__}: {e}")
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_lightweight_run: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
