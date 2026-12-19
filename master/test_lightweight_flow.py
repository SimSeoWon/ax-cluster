"""경량 플랜 전 과정 계약 테스트 — `#1198` T3.

스펙 질문(경량 선택 1번) → 경량 플랜 등록 → T1 실행·검토·완료 → T2 실행·검토·완료 → T3 작업중 → 마감 미리보기.
갈래 하나: 범위 밖 중단 실행에 「다음」 거절 → 보완 → 재실행 통과 → 다음.

실 claude CLI·Redmine·운영 장부·원격 push 를 쓰지 않는다 — 임시 git(bare origin + 클론)·임시 장부·
가짜 실행기·getter/updater/noter 주입. 실행: .venv/bin/python master/test_lightweight_flow.py
"""
from __future__ import annotations

import json
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import interview as IV               # noqa: E402
from master import interview_categories as IC    # noqa: E402
from master import interview_ledger as L         # noqa: E402
from master import issue_flow as IF              # noqa: E402
from master import issue_lock as IL              # noqa: E402
from master import lightweight_run as LR         # noqa: E402
from master import plan_block as PB              # noqa: E402
from master import plan_tools as PT              # noqa: E402
from master import testkit_issue as TK           # noqa: E402

PASS = FAIL = 0
N = 1
SIX = ("### 문제·맥락\n\n왜\n\n### 초반 분류\n\n신규\n\n### 관측 결과\n\n명령\n\n"
       "### 범위·비범위\n\n안 함\n\n### 완료 조건\n\n- K1 [E2E] 화면 · 경로: 8103 /cluster · 입력: 페이지 열기 · 기대: 지휘 상태 카드 · 명령: curl -s localhost:8103/cluster\n\n### 열린 결정\n\n없음")
PATHS = ["master/a.py", "docs/b c.md"]
CHECKS = [["python3", "master/test_a.py"], ["rg", "-n", "x|y", "master"]]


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


def sh(cwd, *args) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()


def make_repo(tmp: Path) -> Path:
    """bare origin + 클론. main 에 첫 커밋을 올리고 issue/<N> 에 서 있다."""
    bare, work = tmp / "origin.git", tmp / "work"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    subprocess.run(["git", "clone", "-q", str(bare), str(work)], check=True, capture_output=True)
    sh(work, "config", "user.email", "t@t")
    sh(work, "config", "user.name", "t")
    sh(work, "switch", "-q", "-c", "main")
    (work / "master").mkdir()
    (work / "master/a.py").write_text("A = 1\n")
    sh(work, "add", "-A")
    sh(work, "commit", "-q", "-m", "init")
    sh(work, "push", "-q", "origin", "main")
    sh(work, "switch", "-q", "-c", f"issue/{N}")
    return work


def stream(*, bash=(), result="완료") -> str:
    lines = []
    for i, cmd in enumerate(bash):
        lines.append(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": f"t{i}", "name": "Bash", "input": {"command": cmd}}]}}))
        lines.append(json.dumps({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"t{i}", "is_error": False}]}}))
    lines.append(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": result,
                             "permission_denials": [], "session_id": "s", "total_cost_usd": 0.0},
                            ensure_ascii=False))
    return "\n".join(lines) + "\n"


def runner(out: str, writes=None):
    def run(argv, *, cwd, input, timeout):
        for rel, text in (writes or {}).items():
            p = Path(cwd) / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        return SimpleNamespace(returncode=0, stdout=out, stderr="")
    return run


def spec_ready() -> TK.FakeIssue:
    """파급 측정까지 끝난 신규 기능 일감 — 다음 자리가 스펙 영역이다."""
    fi = TK.FakeIssue("## 문제\n\n본문\n", crlf=False)
    cats = IC.load()
    for step, cat in (("classify", "feature"), ("investigate", ""), ("specify", ""), ("impact", "")):
        IV.record(N, step, "결과", "맞다", category=cat, getter=fi.get, noter=fi.note, cats=cats,
                  inherited_constraints="없음" if step == "investigate" else None)   # #1190
    return fi


def approve_lightweight(fi: TK.FakeIssue, root: Path) -> str:
    pid = L.record_prompt(root, "스펙 보여줘", session="s")["id"]
    q = L.ask(root, N, "spec", "이 스펙과 범위로 경량 진행할까?", "경량 진행", ["일반 절차"], 85, prompt_id=pid,
              lightweight={"content": SIX, "paths": PATHS, "checks": CHECKS})
    time.sleep(0.01)
    pid = L.record_prompt(root, "1", session="s")["id"]
    out = IV.write_spec(N, SIX, "1", getter=fi.get, updater=fi.update, cats=IC.load(), gate=True,
                        ledger_root=root, divergence=L.NONE, divergence_reason="추천 선택",
                        answer_context={"prompt_id": pid, "action": L.CONFIRM, "option": 1})
    check("스펙 승인(1번) → 경량 플랜", out["ok"] and out["lightweight"] == q["id"] and out["next"] == "plan_start",
          str(out))
    return q["id"]


def decide(fi, root, run_id, decision, text=None):
    text = text or decision
    pid = L.record_prompt(root, text, session="s")["id"]
    return LR.review(N, run_id, decision, text, prompt_id=pid, ledger_root=root, getter=fi.get, updater=fi.update)


def t_full_flow(tmp: Path):
    root, repo = tmp / "ledger", make_repo(tmp)
    fi = spec_ready()
    qid = approve_lightweight(fi, root)
    plan = PB.parse(fi.body)
    check("경량 표지·범위", plan.lightweight_approval == qid
          and PB.lightweight_scope(plan) == {"paths": PATHS, "checks": CHECKS})
    tr = dict(getter=fi.get, updater=fi.update, ledger_root=root)
    run = dict(repo=repo, ledger_root=root, getter=fi.get)

    PT.transition(N, "T1", "작업중", **tr)
    bad = LR.run_stage(N, "T1", runner=runner(stream(), {"master/a.py": "A = 2\n", "master/z.py": "Z\n"}), **run)
    check("갈래: 범위 밖 파일 → 범위 밖 중단", bad["status"] == "범위 밖 중단" and bad["out_of_scope"] == ["master/z.py"],
          str(bad))
    check("갈래: 범위 밖 실행에 다음 거절", "통과한 실행에만" in refused(decide, fi, root, bad["run_id"], "다음"))
    check("갈래: 완료 전이 거절", "검토하지 않았다" in refused(PT.transition, N, "T1", "완료", "근거", **tr))
    decide(fi, root, bad["run_id"], "보완", "z.py 는 만들지 말고 a.py 만")
    (repo / "master/z.py").unlink()
    sh(repo, "checkout", "--", "master/a.py")
    good = LR.run_stage(N, "T1", instruction="z.py 는 만들지 말고 a.py 만",
                        runner=runner(stream(), {"master/a.py": "A = 2\n", "docs/b c.md": "문서\n"}), **run)
    check("갈래: 보완 재실행 통과", good["status"] == "통과" and good["changed"] == ["docs/b c.md", "master/a.py"],
          str(good))
    check("갈래: 보완 뒤에도 완료 거절", "검토하지 않았다" in refused(PT.transition, N, "T1", "완료", "근거", **tr))
    decide(fi, root, good["run_id"], "다음")
    PT.transition(N, "T1", "완료", f"실행 {good['run_id']} 통과·다음", **tr)
    sh(repo, "add", "-A")
    sh(repo, "commit", "-q", "-m", "T1 구현")

    PT.transition(N, "T2", "작업중", **tr)
    t2 = LR.run_stage(N, "T2", runner=runner(stream(bash=[shlex.join(c) for c in CHECKS])), **run)
    check("T2 승인 검사 전부 실행 → 통과", t2["status"] == "통과" and all(c["ran"] and not c["failed"]
                                                                    for c in t2["checks"]), str(t2))
    decide(fi, root, t2["run_id"], "다음")
    PT.transition(N, "T2", "완료", f"실행 {t2['run_id']} 통과·다음", **tr)
    PT.transition(N, "T3", "작업중", **tr)
    check("T1·T2 완료 · T3 작업중", [t.state for t in PB.parse(fi.body).tasks] == ["완료", "완료", "작업중"])

    writes, calls = len(fi.writes), []

    def noter(iid, *, notes, status_name="", done_ratio=None):
        calls.append(notes)
        return "레드마인 갱신 (notes)"
    base = sh(repo, "rev-parse", "origin/main")
    out = IF.finish(N, repo=repo, noter=noter, getter=fi.get, review_root=tmp / "twin", ledger_root=root)
    lw = out.get("lightweight") or {}
    check("마감 미리보기 → ok · 경량 근거", out["ok"] and out["confirmed"] is False and lw.get("approval") == qid
          and lw["stages"]["T1"]["run_id"] == good["run_id"] and lw["stages"]["T1"]["runs"] == 2
          and lw["stages"]["T2"]["decision"] == "다음" and lw["paths"] == PATHS, str(out)[:500])
    check("마감 미리보기 → 쓰기 0", len(fi.writes) == writes and not calls
          and sh(repo, "rev-parse", "origin/main") == base and not (tmp / "twin").exists())
    note = IF.lightweight_note(lw)
    check("근거 노트 미리 그리기", f"T1: 실행 {good['run_id']} 통과 · 결정 다음" in note and "실행 2회" in note
          and "rg -n 'x|y' master 통과" in note, note)
    check("#1201 신규 기능 일감 → 재현 근거·줄 없음", "reproduce" not in lw and "재현" not in note, str(lw)[:300])
    reviews = [x for x in fi.notes if x.startswith("[ax:lightweight-review]")]
    check("검토 노트 = 검토 횟수(3)", len(reviews) == 3, str(len(reviews)))


def t_reproduce_evidence_1201() -> None:
    """`#1201` — 버그 일감의 경량 근거에 인터뷰 재현 노트를 잇는다(없으면 표시만, 버그 아니면 줄 없음)."""
    cats = IC.load()

    def interview(category: str, *, reproduce: bool) -> TK.FakeIssue:
        fi = TK.FakeIssue("## 문제\n\n본문\n", crlf=False)
        steps = [("classify", category), ("investigate", ""), ("specify", "")]
        if reproduce:
            steps.append(("reproduce", ""))
        for step, cat in steps:
            result = "운영 main 에서 옛 라벨 출력 — 재현됨" if step == "reproduce" else "결과"
            IV.record(N, step, result, "1", category=cat, getter=fi.get, noter=fi.note, cats=cats,
                      inherited_constraints="없음" if step == "investigate" else None)   # #1190
        return fi

    bug = IF._reproduce_evidence(interview("bug", reproduce=True).get(N))
    check("#1201 버그 + 재현 노트 → 결과 요약·사용자 답", bug is not None and not bug.get("missing")
          and bug["result"] == "운영 main 에서 옛 라벨 출력 — 재현됨" and bug["answer"] == "1", str(bug))
    light = {"approval": "q", "paths": PATHS, "checks": CHECKS, "stages": {}, "reproduce": bug}
    note = IF.lightweight_note(light)
    check("#1201 경량 마감 노트에 재현 줄", "재현(인터뷰): 운영 main 에서 옛 라벨 출력 — 재현됨 · 사용자 답 1" in note, note)
    none = IF._reproduce_evidence(interview("bug", reproduce=False).get(N))
    check("#1201 버그 + 재현 노트 없음 → missing", none == {"missing": True}, str(none))
    note = IF.lightweight_note({**light, "reproduce": none})
    check("#1201 노트에 「재현 노트 없음」", "재현: 인터뷰 재현 노트 없음" in note, note)
    mod = IF._reproduce_evidence(interview("modify", reproduce=False).get(N))
    check("#1201 수정 분류 → 재현 근거 없음(None)", mod is None, str(mod))
    note = IF.lightweight_note({k: v for k, v in light.items() if k != "reproduce"})
    check("#1201 버그 아님 → 노트에 재현 줄 없음", "재현" not in note, note)
    bad = IF._reproduce_evidence({"journals": [{"notes": "[ax:interview step=classify category=없는분류 v=1]\n분류"}]})
    check("#1201 분류를 모르면 버그로 보지 않는다", bad is None, str(bad))


def _no_real_root(*a, **k):
    raise AssertionError("테스트가 운영 트윈 위치(default_root)를 불렀다")


def main() -> int:
    IL.default_root = _no_real_root               # 운영 잠금·장부 위치를 절대 쓰지 않는다
    with tempfile.TemporaryDirectory(prefix="ax-lightflow-") as d:
        try:
            t_full_flow(Path(d))
        except Exception as e:                       # noqa: BLE001
            check("t_full_flow 예외 없음", False, f"{type(e).__name__}: {e}")
    try:
        t_reproduce_evidence_1201()
    except Exception as e:                           # noqa: BLE001
        check("t_reproduce_evidence_1201 예외 없음", False, f"{type(e).__name__}: {e}")
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_lightweight_flow: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
