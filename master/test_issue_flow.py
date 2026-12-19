"""일감 작업 흐름(`#879`) 계약 테스트 — [중요] **플랜 없이 시작하지 않는가, 어긋난 기준에서
브랜치를 만들지 않는가, Redmine 기록 실패를 성공으로 보고하지 않는가.**

실 Redmine 을 두드리지 않는다(getter/noter 주입). git 은 임시 디렉토리의 **실제 저장소**와
bare origin 으로 돈다 — 주입한 git 은 계약만 시험한다(CLAUDE.md 「주입은 계약을 시험한다」).
실행: python3 master/test_issue_flow.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import issue_flow as IF    # noqa: E402
from master import issue_lock as IL    # noqa: E402
from master import plan_tools as PT    # noqa: E402
from master import testkit_issue as TK    # noqa: E402
from master.context_synth import issue_track as IT    # noqa: E402
from master.context_synth import review_queue as RQ   # noqa: E402

PASS = FAIL = 0

SPEC = "## 목적\n\n무엇을 만든다.\n\n## 플랜\n\n"
PLAN = ("<!-- ax:plan:begin v=1 -->\n"
        "| ID | 상태 | 목표 | 대상 | 선행 | 검증 | 근거 |\n"
        "|---|---|---|---|---|---|---|\n"
        "| T1 | 대기 | 한다 | x | — | y |  |\n"
        "<!-- ax:plan:end -->\n")


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def sh(cwd, *args) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


class Issue:
    def __init__(self, body: str, status: str = "신규", answer: str = "레드마인 #1 갱신 (notes)"):
        self.body, self.status, self.answer, self.notes = body, status, answer, []
        self.ratios: list = []

    def get(self, iid):
        return {"id": iid, "subject": "제목", "status": self.status, "description": self.body}

    def note(self, iid, *, notes, status_name="", done_ratio=None):
        self.notes.append((notes, status_name))
        self.ratios.append(done_ratio)
        return self.answer


_TPL: list = []      # `#965` — 한 번 만든 bare+클론을 복사해 쓴다(git 8회 → 복사 + set-url 1회)


def make_repo(tmp: Path) -> Path:
    if not _TPL:
        _TPL.append(Path(tempfile.mkdtemp(prefix="ax-issueflow-tpl-")))
        _build_repo(_TPL[0])
    for name in ("origin.git", "work"):
        shutil.copytree(_TPL[0] / name, tmp / name, symlinks=True)
    sh(tmp / "work", "remote", "set-url", "origin", str(tmp / "origin.git"))
    return tmp / "work"


def _build_repo(tmp: Path) -> Path:
    bare, work = tmp / "origin.git", tmp / "work"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    subprocess.run(["git", "clone", "-q", str(bare), str(work)], check=True,
                   capture_output=True)
    sh(work, "config", "user.email", "t@t")
    sh(work, "config", "user.name", "t")
    sh(work, "switch", "-q", "-c", "main")
    (work / "a.txt").write_text("a\n")
    sh(work, "add", "a.txt")
    sh(work, "commit", "-q", "-m", "init")
    sh(work, "push", "-q", "origin", "main")
    return work


def run(fn):
    with tempfile.TemporaryDirectory() as d:
        fn(Path(d))


def t_plan_needed_refuses(tmp):
    repo = make_repo(tmp)
    iss = Issue(SPEC)
    r = IF.start(7, repo=repo, getter=iss.get, noter=iss.note)
    check("플랜 없음 → 거절", not r["ok"] and r["step"] == "plan", str(r))
    check("플랜 없음 → 브랜치 안 만듦", sh(repo, "branch", "--list", "issue/7") == "")
    check("플랜 없음 → 노트 없음", iss.notes == [])


def t_no_spec_refuses(tmp):
    repo = make_repo(tmp)
    iss = Issue("## 플랜\n")
    r = IF.start(7, repo=repo, getter=iss.get, noter=iss.note)
    check("스펙 없음 → 인터뷰 필요로 거절 (#960)", not r["ok"] and r.get("verdict") == "interview_needed", str(r))


def t_happy_path(tmp):
    repo = make_repo(tmp)
    ev = tmp / "ev.jsonl"
    iss = Issue(SPEC + PLAN)
    head = sh(repo, "rev-parse", "HEAD")
    r = IF.start(7, repo=repo, getter=iss.get, noter=iss.note, events_path=ev)
    check("정상 → ok", r["ok"] and not r["already"], str(r))
    check("정상 → issue/7 에 서 있다", sh(repo, "rev-parse", "--abbrev-ref", "HEAD") == "issue/7")
    check("정상 → 시작 리비전 = main HEAD", r.get("start_rev") == head)
    check("정상 → 노트에 전체 해시", len(iss.notes) == 1 and head in iss.notes[0][0], str(iss.notes))
    check("신규 → 진행으로", iss.notes and iss.notes[0][1] == "진행")
    lines = [json.loads(x) for x in ev.read_text().splitlines()]
    check("단계 로그가 jsonl 에", [x["step"] for x in lines] == ["plan", "lock", "fetch", "base", "branch", "redmine"],
          str([x["step"] for x in lines]))
    # 다시 부르면 새 기록 없이 같은 시작점
    r2 = IF.start(7, repo=repo, getter=iss.get, noter=iss.note)
    check("재호출 → already · 같은 시작점", r2["ok"] and r2["already"] and r2["start_rev"] == head, str(r2))
    check("재호출 → 노트 추가 없음", len(iss.notes) == 1)


def t_status_kept_when_not_new(tmp):
    repo = make_repo(tmp)
    iss = Issue(SPEC + PLAN, status="진행")
    IF.start(7, repo=repo, getter=iss.get, noter=iss.note)
    check("진행 중 일감 → 상태 안 바꿈", iss.notes and iss.notes[0][1] == "")


def t_dirty_refuses(tmp):
    repo = make_repo(tmp)
    (repo / "b.txt").write_text("x")
    iss = Issue(SPEC + PLAN)
    r = IF.start(7, repo=repo, getter=iss.get, noter=iss.note)
    check("dirty → 거절", not r["ok"] and r["step"] == "base", str(r))
    check("dirty → 파일 보존", (repo / "b.txt").exists())
    check("dirty → 브랜치 없음", sh(repo, "branch", "--list", "issue/7") == "")


def t_not_on_main_refuses(tmp):
    repo = make_repo(tmp)
    sh(repo, "switch", "-q", "-c", "other")
    iss = Issue(SPEC + PLAN)
    r = IF.start(7, repo=repo, getter=iss.get, noter=iss.note)
    check("main 아님 → 거절", not r["ok"] and r["step"] == "base", str(r))


def t_ahead_of_origin_refuses(tmp):
    repo = make_repo(tmp)
    (repo / "a.txt").write_text("b\n")
    sh(repo, "commit", "-q", "-am", "local")
    iss = Issue(SPEC + PLAN)
    r = IF.start(7, repo=repo, getter=iss.get, noter=iss.note)
    check("origin 과 어긋남 → 거절", not r["ok"] and r["step"] == "base" and "다르다" in r["why"], str(r))


def t_existing_branch_elsewhere_refuses(tmp):
    repo = make_repo(tmp)
    sh(repo, "branch", "issue/7")
    iss = Issue(SPEC + PLAN)
    r = IF.start(7, repo=repo, getter=iss.get, noter=iss.note)
    check("다른 데 서서 기존 브랜치 → 거절", not r["ok"] and r["step"] == "branch", str(r))


def t_redmine_failure_rolls_back(tmp):
    repo = make_repo(tmp)
    iss = Issue(SPEC + PLAN, answer="[주의] 레드마인 #7 갱신 실패: 503")
    r = IF.start(7, repo=repo, getter=iss.get, noter=iss.note)
    check("기록 실패 → ok 아님", not r["ok"] and r["step"] == "redmine", str(r))
    check("기록 실패 → 브랜치 되돌림", r.get("branch_rolled_back") is True
          and sh(repo, "branch", "--list", "issue/7") == ""
          and sh(repo, "rev-parse", "--abbrev-ref", "HEAD") == "main")


def t_read_failure(tmp):
    repo = make_repo(tmp)
    r = IF.start(7, repo=repo, getter=lambda i: {"error": "404"}, noter=lambda *a, **k: "")
    check("읽기 실패 → 거절", not r["ok"] and "읽지 못했다" in r["why"], str(r))


def twin(tmp: Path) -> Path:
    """마감 추적·리뷰 큐가 사는 임시 트윈 루트 (`#884` T5 — 운영 트윈을 쓰지 않는다)."""
    return tmp / "twin"


def no_range_items(root: Path) -> bool:
    """`finish` 가 범위 리뷰를 직접 등재하지 않았다 — 큐 파일이 없거나 range 항목 0."""
    try:
        return not [x for x in RQ.items(root) if x.get("kind") == "range"]
    except Exception:                                   # noqa: BLE001
        return True


def _reg_refused(root, n, **kw):
    return {"ok": False, "reason": "bad_sha", "why": "대역 거절"}


def _reg_boom(root, n, **kw):
    raise RuntimeError("추적 파일이 깨졌다")


def started(tmp: Path):
    """시작한 상태 + 커밋 둘."""
    repo = make_repo(tmp)
    iss = Issue(SPEC + PLAN)
    IF.start(7, repo=repo, getter=iss.get, noter=iss.note)
    base = sh(repo, "rev-parse", "HEAD")
    for name in ("b.txt", "c.txt"):
        (repo / name).write_text(name)
        sh(repo, "add", name)
        sh(repo, "commit", "-q", "-m", f"add {name}")
    return repo, iss, base, sh(repo, "rev-parse", "HEAD")


def _seed_review(root: Path) -> None:
    """`#1169` — 임시 트윈에 리뷰 하나(R1: 항목 3)를 두고 번호를 매긴다."""
    from master.context_synth import fix_index as FX
    d = root / "reviews" / "Sim"
    d.mkdir(parents=True, exist_ok=True)
    rows = "\n".join(f"| a.txt | high | {i} | 설명{i} | 고친다 |" for i in (1, 2))
    (d / "2026-12-01_1000_aaaaaaaa.md").write_text(
        f"# 자동 코드 리뷰\n\n- 커밋: `{'a' * 40}`\n- 작성자: Sim\n- 파일: 1개\n- 생성: 2026-12-01 10:00\n\n"
        "### root\n\n## 1. 변경분 코딩 컨벤션\n| 파일 | 항목 | 위반 내용 | 라인 | 심각도 |\n|---|---|---|---|---|\n"
        "| a.txt | 명명 | x | 1 | low |\n\n## 2. 변경분 버그·안전성\n| 파일 | 위험도 | 라인 | 설명 | 권장 수정 |\n"
        "|---|---|---|---|---|\n" + rows + "\n", encoding="utf-8")
    FX.sweep(root)


def t_finish_fixes_1169(tmp):
    """`#1169` — 트레일러 커밋을 마감하면 그 R 항목만 applied·커밋 연결 · 미리보기는 쓰기 0 · 노트에 한 줄 · 라운드에 기록."""
    import inspect
    from functools import partial
    from master.context_synth import fix_index as FX
    from master.context_synth import review_fixes as RF
    repo, iss, base, _ = started(tmp)
    _seed_review(twin(tmp))
    FX.set_status(twin(tmp), "R1-3", "dismissed", note="오탐")
    (repo / "d.txt").write_text("d")
    sh(repo, "add", "d.txt")
    sh(repo, "commit", "-q", "-m", "fix d\n\n본문 언급 R1-2\n\nFixes-Review: R1-1, R1-3")
    fix = sh(repo, "rev-parse", "HEAD")
    hook = partial(RF.on_finish, repo=repo)
    IF.finish(7, repo=repo, noter=iss.note, review_root=twin(tmp), fixes_hook=hook)
    st = FX.load(twin(tmp))["status"]
    check("#1169 미리보기 → 원본 상태 쓰기 0", "R1-1" not in st and st["R1-3"]["state"] == "dismissed", str(st))
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, review_root=twin(tmp), fixes_hook=hook)
    st = FX.load(twin(tmp))["status"]
    check("#1169 승인 → R1-1 applied · 수정 커밋 연결", (st.get("R1-1") or {}).get("state") == "applied"
          and st["R1-1"].get("commit") == fix and st["R1-1"].get("branch") == "issue/7", str(st))
    check("#1169 본문 단순 언급 R1-2 는 그대로", "R1-2" not in st, str(st))
    check("#1169 dismissed R1-3 은 덮지 않는다(충돌)", st["R1-3"]["state"] == "dismissed", str(st))
    note = iss.notes[-1][0]
    check("#1169 마감 노트에 처리 한 줄(applied 1 · 충돌 1)", "리뷰 지적 처리" in note and "applied 1" in note
          and "충돌 1" in note and "R1-3(" in note, note)
    check("#1169 충돌은 problems·반환 fixes 에 드러난다 · 마감은 그대로(closed)",
          r.get("closed") is True and "리뷰 지적 처리" in (r.get("why") or "")
          and r.get("fixes", {}).get("counts", {}).get("conflict") == 1, str(r)[:400])
    rnd = IT.current(twin(tmp), 7)
    check("#1169 라운드 fixes 기록", [(x["item"], x["result"]) for x in rnd["fixes"]["items"]]
          == [("R1-1", "applied"), ("R1-3", "conflict")], str(rnd.get("fixes")))
    src = inspect.getsource(IF.finish)
    check("#1169 대역 주입 실행이면 기본 훅을 넘기지 않는다",
          "fixes_hook if (fixes_hook is not None or injected) else _default_fixes_hook(repo)" in src)


def t_finish_no_trailer_1169(tmp):
    """`#1169` — 트레일러 없는 일감은 원본 상태·노트 형식을 바꾸지 않는다."""
    from functools import partial
    from master.context_synth import fix_index as FX
    from master.context_synth import review_fixes as RF
    repo, iss, base, end = started(tmp)
    _seed_review(twin(tmp))
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, review_root=twin(tmp),
                  fixes_hook=partial(RF.on_finish, repo=repo))
    check("#1169 트레일러 없음 → ok · 상태 0 · 노트에 처리 줄 없음 · 라운드 fixes 없음",
          r["ok"] and FX.load(twin(tmp))["status"] == {} and "리뷰 지적 처리" not in iss.notes[-1][0]
          and "fixes" not in IT.current(twin(tmp), 7), str(r)[:300])


def t_finish_review_items_1176(tmp):
    """`#1176` — 마스터 마감: 본문 Review-Items 중 트레일러 없는 항목을 노트 한 줄로 알린다 · 경고만(ok·problems 불변)."""
    from functools import partial
    from master.context_synth import fix_index as FX
    from master.context_synth import review_fixes as RF
    repo, iss, base, _ = started(tmp)
    _seed_review(twin(tmp))
    iss.body += "\nReview-Items: R1-1, R1-2\n"
    (repo / "d.txt").write_text("d")
    sh(repo, "add", "d.txt")
    sh(repo, "commit", "-q", "-m", "fix d\n\nFixes-Review: R1-1")
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, getter=iss.get, review_root=twin(tmp),
                  fixes_hook=partial(RF.on_finish, repo=repo))
    last = iss.notes[-1][0].splitlines()[-1]
    check("#1176 마스터 — 누락 R1-2 한 줄 · 고친 R1-1 은 빠짐", "리뷰 항목 누락" in last and "R1-2" in last
          and "R1-1, " not in last.split("누락")[-1], last)
    check("#1176 마스터 — 경고만: ok · problems 에 없음 · R1-2 상태 그대로", r["ok"] and "리뷰 항목 누락" not in (r.get("why") or "")
          and "R1-2" not in FX.load(twin(tmp))["status"], str(r)[:300])
    check("#1176 마스터 — 반환 fixes.review_items", "R1-2" in (r.get("fixes") or {}).get("review_items", ""))


def t_finish_review_items_absent_1176(tmp):
    """`#1176` — Review-Items 줄이 없거나 모두 트레일러에 있으면 노트 변화 0."""
    from functools import partial
    from master.context_synth import review_fixes as RF
    repo, iss, base, _ = started(tmp)
    _seed_review(twin(tmp))
    iss.body += "\nReview-Items: R1-1\n"
    (repo / "d.txt").write_text("d")
    sh(repo, "add", "d.txt")
    sh(repo, "commit", "-q", "-m", "fix d\n\nFixes-Review: R1-1")
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, getter=iss.get, review_root=twin(tmp),
                  fixes_hook=partial(RF.on_finish, repo=repo))
    note = iss.notes[-1][0]
    check("#1176 모두 있음 → 누락 줄 없음 · ok", r["ok"] and "리뷰 항목 누락" not in note
          and "review_items" not in (r.get("fixes") or {}), note[-200:])


def t_finish_preview_writes_nothing(tmp):
    repo, iss, base, end = started(tmp)
    n0 = len(iss.notes)
    r = IF.finish(7, repo=repo, noter=iss.note, review_root=twin(tmp))
    check("종료 미리보기 → ok · 확인 전", r["ok"] and r["confirmed"] is False, str(r))
    check("미리보기 → 범위", r.get("base") == base and r.get("end") == end and len(r["commits"]) == 2)
    check("미리보기 → 원격 그대로", sh(repo, "rev-parse", "origin/main") == base)
    check("미리보기 → 브랜치·노트·등재 0", sh(repo, "rev-parse", "--abbrev-ref", "HEAD") == "issue/7"
          and len(iss.notes) == n0 and not IT.state_path(twin(tmp)).exists())
    check("미리보기 → next 에 마감 추적 등록", "마감 추적 등록(해시 2개)" in r["next"]
          and "범위 리뷰 등재" not in r["next"], r["next"])


def t_finish_structure_1138(tmp):
    """`#1138` — 구조 증감 훅: 미리보기·승인 반환과 마감 노트에 싣는다 · 범위·worktree·본문 읽기가 넘어간다."""
    repo, iss, base, end = started(tmp)
    seen = []

    def hook(n, *, repo, base, end, body_get):
        seen.append((n, repo, base, end, body_get(n) if body_get else None))
        return {"ok": True, "summary": "구조 증감(LLM 0) 대역 — 신규 1", "text": "구조 증감(LLM 0) 대역 — 신규 1\n- 신규 x"}
    r = IF.finish(7, repo=repo, noter=iss.note, getter=iss.get, review_root=twin(tmp), structure_hook=hook)
    check("#1138 미리보기 → structure 구획", (r.get("structure") or {}).get("summary") == "구조 증감(LLM 0) 대역 — 신규 1",
          str(r)[:400])
    check("#1138 훅 인자 — 일감·저장소·범위·본문", seen and seen[0][:4] == (7, repo, base, end)
          and "ax:plan:begin" in (seen[0][4] or ""), str(seen)[:300])
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, getter=iss.get, review_root=twin(tmp),
                  structure_hook=hook)
    note = iss.notes[-1][0]
    check("#1138 승인 → 마감 노트에 구조 증감 구획 · 닫힘", r.get("closed") is True and r.get("structure")
          and "구조 증감(LLM 0) 대역 — 신규 1\n- 신규 x" in note, note[-300:])


def t_finish_structure_failure_1138(tmp):
    """`#1138` — 훅 예외·형식 오류는 생략 한 줄이고 마감은 그대로(ok·closed · problems 에 넣지 않는다)."""
    repo, iss, base, end = started(tmp)

    def boom(n, **kw):
        raise RuntimeError("진단 DB 가 없다")
    r = IF.finish(7, repo=repo, noter=iss.note, review_root=twin(tmp), structure_hook=boom)
    check("#1138 예외 → 미리보기 ok · 생략 한 줄", r["ok"] and r["structure"]["ok"] is False
          and r["structure"]["text"] == "구조 증감 생략 — RuntimeError: 진단 DB 가 없다", str(r.get("structure")))
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, review_root=twin(tmp), structure_hook=boom)
    check("#1138 예외 → 마감 ok · closed · 노트에 생략 한 줄", r["ok"] and r.get("closed") is True
          and "구조 증감 생략 — RuntimeError" in iss.notes[-1][0] and "구조 증감" not in (r.get("why") or ""),
          str(r)[:400])
    repo2 = make_repo(tmp / "two")
    iss2 = Issue(SPEC + PLAN)
    IF.start(7, repo=repo2, getter=iss2.get, noter=iss2.note)
    (repo2 / "b.txt").write_text("b")
    sh(repo2, "add", "b.txt")
    sh(repo2, "commit", "-q", "-m", "b")
    r = IF.finish(7, repo=repo2, noter=iss2.note, review_root=tmp / "two" / "twin",
                  structure_hook=lambda n, **kw: {"ok": True})
    check("#1138 형식 오류 → 생략 한 줄", r["ok"] and r["structure"]["text"].startswith("구조 증감 생략 — TypeError"),
          str(r.get("structure")))
    r = IF.finish(7, repo=repo2, noter=iss2.note, review_root=tmp / "two" / "twin")
    check("#1138 대역 주입 실행에 훅이 없으면 구획도 없다(운영 트윈을 읽지 않는다)", "structure" not in r, str(r)[:300])


def t_finish_health_ask_1282(tmp):
    """`#1282` — 연결 확정 H 가 있으면 승인 응답 health_ask · 노트·로그 한 줄 · 없거나 실패면 마감 그대로."""
    repo, iss, base, end = started(tmp)
    seen = []

    def hook(n, *, project):
        seen.append((n, project))
        return {"ok": True, "items": [{"id": "H8", "path": "master/health_check.py", "unit": "", "score": 0.65}],
                "paths": ["master/health_check.py"]}
    r = IF.finish(7, repo=repo, noter=iss.note, review_root=twin(tmp), health_link_hook=hook)
    check("#1282 미리보기는 묻지 않는다(훅 안 부름)", "health_ask" not in r and seen == [], str(seen))
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, review_root=twin(tmp), health_link_hook=hook)
    ask = r.get("health_ask") or {}
    check("[중요] #1282 승인 → health_ask(항목·질문·호출 수·재검사·조회 명령)",
          r.get("closed") is True and seen == [(7, IF.REVIEW_PROJECT)] and ask.get("calls") == 1
          and [x["id"] for x in ask.get("items", [])] == ["H8"] and "재검사할까요" in ask.get("question", "")
          and ask.get("command", "").endswith(f"health_check run {IF.REVIEW_PROJECT} --paths master/health_check.py")
          and ask.get("after", "").endswith(f"health_check linked {IF.REVIEW_PROJECT} 7")
          and "handoff_ask" in r, str(r)[:600])
    check("#1282 마감 노트·로그 한 줄", "연결 확정 H H8 — 재검사 권고" in iss.notes[-1][0]
          and any("[health]" in x or "health" in x for x in r["log"] if "H8" in x), iss.notes[-1][0][-300:])
    repo2 = make_repo(tmp / "two")
    iss2 = Issue(SPEC + PLAN)
    IF.start(7, repo=repo2, getter=iss2.get, noter=iss2.note)
    (repo2 / "b.txt").write_text("b")
    sh(repo2, "add", "b.txt")
    sh(repo2, "commit", "-q", "-m", "b")

    def none(n, *, project):
        return {"ok": True, "items": [], "paths": []}
    r = IF.finish(7, confirm=True, repo=repo2, noter=iss2.note, review_root=tmp / "two" / "twin", health_link_hook=none)
    check("#1282 연결 H 없음 → 키·노트 줄 없음", r["ok"] and "health_ask" not in r
          and "재검사" not in iss2.notes[-1][0], str(r)[:300])
    repo3 = make_repo(tmp / "three")
    iss3 = Issue(SPEC + PLAN)
    IF.start(7, repo=repo3, getter=iss3.get, noter=iss3.note)
    (repo3 / "c.txt").write_text("c")
    sh(repo3, "add", "c.txt")
    sh(repo3, "commit", "-q", "-m", "c")

    def boom(n, *, project):
        raise OSError("진단 DB 잠김")
    r = IF.finish(7, confirm=True, repo=repo3, noter=iss3.note, review_root=tmp / "three" / "twin", health_link_hook=boom)
    check("#1282 수집 실패 → 생략 한 줄 · 마감 ok·closed", r["ok"] and r.get("closed") is True and "health_ask" not in r
          and "연결 H 재검사 권고 생략 — OSError: 진단 DB 잠김" in iss3.notes[-1][0], str(r)[:400])


def t_health_ask_paths_1306(tmp):
    """#1306 H — 파일 목록이 비면 항목 path 로 보완하고, 그래도 없으면 질문 없이 생략 한 줄."""
    from master import issue_record as REC
    lines = []

    def log(*a):
        lines.append(" ".join(map(str, a)))
    ask, line = REC.health_ask(lambda n, project: {"ok": True, "items": [{"id": "H1", "path": "a.py"}], "paths": []},
                               5, project="P", repo="/r", log=log)
    check("#1306 H paths 비면 항목 path 로 보완", ask is not None and ask["calls"] == 1
          and ask["command"].endswith("--paths a.py") and "0개" not in ask["question"], str(ask))
    ask, line = REC.health_ask(lambda n, project: {"ok": True, "items": [{"id": "H1"}], "paths": []},
                               5, project="P", repo="/r", log=log)
    check("#1306 H 파일 0개 → 질문 없음·생략 한 줄", ask is None and "생략" in line and "H1" in line, f"{ask} {line}")


def t_finish_structure_default_hook_1138(tmp):
    """`#1138` — 기본 훅: AXCluster 트윈을 마운트와 무관하게 resolve 하고 플랜 대상 칸을 계획 근거로 넘긴다."""
    from master import health_delta as HD
    from master import issue_record as REC
    from master.context_search import paths as P
    repo, iss, base, end = started(tmp)
    got = {}

    def fake_delta(paths, repo_, base_, end_, *, planned=()):
        got.update(paths=paths, repo=repo_, planned=list(planned))
        return {"base": base_, "end": end_, "files": 0, "new": [], "existing": 0, "accepted": [], "skipped": {}}
    body = SPEC + PLAN.replace("| x |", "| master/foo.py · master/bar.py |")
    with patch.object(P, "resolve", lambda name="", **kw: ("resolved", name)), \
            patch.object(HD, "structure_delta", fake_delta):
        out = REC.default_structure_hook(7, repo=repo, base=base, end=end, body_get=lambda n: body)
        first = list(got["planned"])
        bad = REC.default_structure_hook(7, repo=repo, base=base, end=end,
                                         body_get=lambda n: (_ for _ in ()).throw(RuntimeError("x")))
    check("#1138 기본 훅 → AXCluster 를 resolve(마운트 무관)", got.get("paths") == ("resolved", "AXCluster"), str(got))
    check("#1138 기본 훅 → 플랜 대상 칸 파일이 계획 근거", first == ["master/bar.py", "master/foo.py"], str(first))
    check("#1138 기본 훅 → 요약·구획", out["ok"] and out["text"].startswith("구조 증감(LLM 0)")
          and "신규 0 · 기존 위반 0 · 확정 H 변경 0" in out["summary"], str(out))
    check("#1138 기본 훅 → 본문 읽기 실패는 계획 판정 없음 표시", "플랜 대상 칸을 읽지 못함" in bad["text"]
          and got.get("planned") == [], str(bad))


def t_structure_report_one_line_1260(tmp):
    """`#1260` R870-5·6 — 비문자열·빈 text 와 여러 줄 예외도 마감을 멈추지 않는 생략 한 줄이다."""
    from master import issue_record as REC
    logged = []

    def run(hook):
        return REC.structure_report(hook, 7, repo=tmp, base="b", end="e", body_get=None,
                                    log=lambda *a: logged.append(a))
    for got in ({"text": 123}, {"text": "   "}, {"ok": True, "summary": "s", "text": None}):
        out = run(lambda n, _got=got, **kw: _got)
        check(f"#1260 형식 오류 {got!r} → 생략 한 줄", out["ok"] is False
              and out["text"].startswith("구조 증감 생략 — TypeError") and "\n" not in out["text"], str(out))

    def boom(n, **kw):
        raise RuntimeError("git 실패:\n  둘째 줄\r\n셋째   줄")
    out = run(boom)
    check("#1260 여러 줄 예외 → 한 줄", out["summary"] == "구조 증감 생략 — RuntimeError: git 실패: 둘째 줄 셋째 줄"
          and out["text"] == out["summary"], str(out))
    check("#1260 로그도 한 줄", logged and "\n" not in str(logged[-1][-1]), str(logged))


def t_structure_default_hook_note_on_summary_1260(tmp):
    """`#1260` R870-7 — 플랜 칸 읽기 실패 안내는 요약 줄에 붙고 항목 줄에 섞이지 않는다."""
    from master import health_delta as HD
    from master import issue_record as REC
    from master.context_search import paths as P

    def fake_delta(paths, repo_, base_, end_, *, planned=()):
        return {"base": base_, "end": end_, "files": 1, "existing": 0, "accepted": [], "skipped": {},
                "new": [{"path": "a.py", "line": 3, "metric": "function_lines", "value": 99, "detail": "함수 f 99줄"}]}
    with patch.object(P, "resolve", lambda name="", **kw: ("resolved", name)), \
            patch.object(HD, "structure_delta", fake_delta):
        out = REC.default_structure_hook(7, repo=tmp, base="b" * 40, end="e" * 40,
                                         body_get=lambda n: (_ for _ in ()).throw(RuntimeError("x")))
    lines = out["text"].splitlines()
    check("#1260 안내는 첫 줄(요약)", "플랜 대상 칸을 읽지 못함" in lines[0] and lines[0].startswith("구조 증감(LLM 0)"),
          out["text"])
    check("#1260 항목 줄은 그대로", lines[-1] == "- 신규 a.py:3 function_lines 99 — 함수 f 99줄", out["text"])


def _live_issue(category: str = ""):
    """`#1200` — 체크리스트 C1 충족 · C2 「실측: #1300」 인 일감(분류를 주면 인터뷰 분류 노트도 단다)."""
    ck = checklist_issue(("구현", "실물 확인"))
    PT.transition(1, "C1", "충족", "커밋 abc1234 · 검사 rc0", getter=ck.get, updater=ck.update)
    PT.transition(1, "C2", "실측 대기", "대역 통과 · 실측: #1300", user_answer="1", getter=ck.get, updater=ck.update)
    if not category:
        return ck.get
    note = {"notes": f"[ax:interview step=classify category={category} v=1]\n분류", "created_on": "t"}

    def get(iid):
        got = ck.get(iid)
        return {**got, "journals": list(got.get("journals") or []) + [note]}
    return get


def t_finish_preview_handover_1200(tmp):
    """`#1200` — 미리보기가 넘겨받는·넘겨주는 실측을 장부 무변경으로 보이고, 없으면 필드·로그가 없다."""
    repo = make_repo(tmp)
    lk = tmp / "lk"
    iss = Issue(SPEC + PLAN)
    IF.start(7, repo=repo, getter=iss.get, noter=iss.note, lock_root=lk)
    (repo / "b.txt").write_text("b")
    sh(repo, "add", "b.txt")
    sh(repo, "commit", "-q", "-m", "add b")
    r = IF.finish(7, repo=repo, noter=iss.note, getter=iss.get, review_root=twin(tmp), lock_root=lk)
    check("#1200 넘김 없음 → handover 필드·로그 없음", r["ok"] and "handover" not in r
          and not any("실측 차례" in x for x in r["log"]), str(r)[:300])
    IL.note_handover(lk, 7, 1193, [{"id": "C5", "item": "실측", "when": "#7"}])
    r = IF.finish(7, repo=repo, noter=iss.note, getter=_live_issue(), review_root=twin(tmp), lock_root=lk)
    ho = r.get("handover") or {}
    check("[중요] #1200 미리보기 → 넘겨받는 항목", r["ok"] and r["confirmed"] is False
          and [(i["issue_id"], i["id"]) for i in ho.get("incoming", [])] == [(1193, "C5")], str(r)[:400])
    check("#1200 미리보기 → 넘겨주는 항목", [(i["to"], i["id"]) for i in ho.get("outgoing", [])] == [(1300, "C2")],
          str(ho))
    check("#1200 로그 두 줄", any("마감하면 #1193 C5 실측 차례 — #1193 가 실측 점유를 쥔다" in x for x in r["log"])
          and any("마감하면 C2 → #1300 마감 때 실측 차례" in x for x in r["log"]), str(r["log"])[-400:])
    check("[중요] #1200 미리보기는 장부를 소비하지 않는다",
          [(i["issue_id"], i["id"]) for i in IL.peek_handover(lk, 7)] == [(1193, "C5")] and IL.verifying(lk) == {})


def t_finish_no_code_handover_1200(tmp):
    """`#1200` — 코드 무변경 마감 미리보기도 양방향을 보인다."""
    repo = make_repo(tmp)
    lk = tmp / "lk"
    iss = Classified(SPEC + PLAN, "verify")
    IF.start(7, repo=repo, getter=iss.get, noter=iss.note, lock_root=lk)
    r = IF.finish(7, repo=repo, noter=iss.note, getter=iss.get, review_root=twin(tmp), lock_root=lk,
                  map_hook=lambda n, logf=None: {"ok": True})
    check("#1200 no_code 넘김 없음 → 필드 없음", r["ok"] and r.get("no_code") and "handover" not in r, str(r)[:300])
    IL.note_handover(lk, 7, 1193, [{"id": "C5", "item": "실측", "when": "#7"}])
    r = IF.finish(7, repo=repo, noter=iss.note, getter=_live_issue("verify"), review_root=twin(tmp), lock_root=lk,
                  map_hook=lambda n, logf=None: {"ok": True})
    ho = r.get("handover") or {}
    check("[중요] #1200 no_code 미리보기 → 양방향", r["ok"] and r.get("no_code")
          and [(i["issue_id"], i["id"]) for i in ho.get("incoming", [])] == [(1193, "C5")]
          and [(i["to"], i["id"]) for i in ho.get("outgoing", [])] == [(1300, "C2")], str(r)[:400])
    check("#1200 no_code 미리보기 → 장부 그대로", len(IL.peek_handover(lk, 7)) == 1 and IL.current(lk))


def t_finish_preview_no_lock_record_1265(tmp):
    """`#1265` R784-2 — 잠금 기록이 없는 일감(실제 마감이 넘기지 않는다)의 미리보기는 넘김을 보이지 않는다."""
    repo = make_repo(tmp)
    iss = Issue(SPEC + PLAN)
    IF.start(7, repo=repo, getter=iss.get, noter=iss.note, lock_root=tmp / "held")
    (repo / "b.txt").write_text("b")
    sh(repo, "add", "b.txt")
    sh(repo, "commit", "-q", "-m", "add b")
    empty = tmp / "empty"
    r = IF.finish(7, repo=repo, noter=iss.note, getter=_live_issue(), review_root=twin(tmp), lock_root=empty)
    check("[중요] #1265 잠금 기록 없음 → 일반 마감 미리보기에 넘김 없음", r["ok"] and r["confirmed"] is False
          and "handover" not in r and not any("실측 차례" in x for x in r["log"]), str(r)[:400])
    repo2 = make_repo(tmp / "nc")
    iss2 = Classified(SPEC + PLAN, "verify")
    IF.start(7, repo=repo2, getter=iss2.get, noter=iss2.note, lock_root=tmp / "held2")
    r = IF.finish(7, repo=repo2, noter=iss2.note, getter=_live_issue("verify"), review_root=twin(tmp / "nc"),
                  lock_root=tmp / "empty2", map_hook=lambda n, logf=None: {"ok": True})
    check("[중요] #1265 잠금 기록 없음 → 무변경 마감 미리보기에 넘김 없음", r["ok"] and r.get("no_code")
          and "handover" not in r, str(r)[:400])


def checklist_issue(items=("제안 없는 등록 거절", "두 마감 경로 멈춤")):
    """#963 T4 — 체크리스트가 있는 일감(공용 픽스처가 제안 → 동의 → 등록으로 만든다)."""
    return TK.issue_with_plan([{"id": "T1", "goal": "구현"}], checklist=list(items))


def t_finish_checklist(tmp):
    """#963 T4 — 미확인 항목이 남으면 쓰기 전에 멈추고, 표시하면 진행한다(마스터 경로)."""
    repo, iss, base, end = started(tmp)
    ck = checklist_issue()
    n0 = len(iss.notes)
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, getter=ck.get, review_root=twin(tmp))
    check("체크리스트 미확인 → 거절(checklist)", not r["ok"] and r["step"] == "checklist"
          and [x["id"] for x in r["checklist"]["pending"]] == ["C1", "C2"] and "사용자에게 항목별로 묻는다" in r["why"],
          str(r)[:300])
    check("checklist 거절 → push·브랜치·노트·추적 0", sh(repo, "rev-parse", "origin/main") == base
          and sh(repo, "rev-parse", "--abbrev-ref", "HEAD") == "issue/7" and len(iss.notes) == n0
          and not IT.state_path(twin(tmp)).exists())
    r = IF.finish(7, repo=repo, noter=iss.note, getter=ck.get, review_root=twin(tmp))
    check("미리보기도 멈춘다", not r["ok"] and r["step"] == "checklist", str(r)[:200])
    PT.transition(1, "C1", "충족", "커밋 abc1234 · test_plan_proposal 25/25 통과", getter=ck.get, updater=ck.update)
    r = IF.finish(7, repo=repo, noter=iss.note, getter=ck.get, review_root=twin(tmp))
    check("하나 남으면 그 하나만", not r["ok"] and [x["id"] for x in r["checklist"]["pending"]] == ["C2"], str(r)[:200])
    PT.transition(1, "C2", "제외", "이번 범위 밖", user_answer="다음 일감으로", getter=ck.get, updater=ck.update)
    r = IF.finish(7, repo=repo, noter=iss.note, getter=ck.get, review_root=twin(tmp))
    check("모두 표시 → 미리보기 ok", r["ok"] and r["confirmed"] is False
          and any("checklist" in x and "충족 1" in x and "제외 1" in x for x in r["log"]), str(r)[:300])
    legacy = Issue(SPEC + PLAN)
    r = IF.finish(7, repo=repo, noter=iss.note, getter=legacy.get, review_root=twin(tmp))
    check("체크리스트 없는 옛 플랜 → 지금처럼", r["ok"] and any("체크리스트 없음" in x for x in r["log"]), str(r)[:300])
    r = IF.finish(7, repo=repo, noter=iss.note, getter=lambda i: {"error": "HTTP 500"}, review_root=twin(tmp))
    check("일감 읽기 실패 → 확인 못 한 채 마감 안 함", not r["ok"] and r["step"] == "checklist"
          and "읽지 못해" in r["why"], str(r)[:200])


def t_finish_confirm(tmp):
    repo, iss, base, end = started(tmp)
    ev = tmp / "ev.jsonl"
    hashes = sh(repo, "log", "--reverse", "--format=%H", f"{base}..{end}").split()
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, review_root=twin(tmp),
                  events_path=ev)
    check("승인 → ok", r["ok"], str(r))
    check("승인 → 원격 main = 끝", sh(tmp / "origin.git", "rev-parse", "main") == end)
    check("승인 → 로컬 main 에 서 있고 = 끝", sh(repo, "rev-parse", "--abbrev-ref", "HEAD") == "main"
          and sh(repo, "rev-parse", "main") == end)
    check("승인 → 로컬 브랜치 삭제", sh(repo, "branch", "--list", "issue/7") == "")
    rnd = IT.current(twin(tmp), 7)
    check("승인 → 마감 추적 라운드 1 · 해시 전부 순서대로", rnd is not None and rnd["round"] == 1
          and [h["sha"] for h in rnd["hashes"]] == hashes and len(hashes) == 2
          and rnd["base"] == base and rnd["end"] == end and rnd["project"] == "AXCluster"
          and all(h["state"] == "waiting" for h in rnd["hashes"]), str(rnd)[:400])
    check("승인 → 등록 by issue_flow.finish", rnd and "by issue_flow.finish" in rnd["history"][-1]["msg"],
          str(rnd and rnd["history"]))
    check("승인 → range 직접 등재 0", no_range_items(twin(tmp)))
    check("승인 → 반환 registered · round", r.get("registered") is True and r.get("round") == 1, str(r)[:300])
    next_cmd = r.get("next") or ""
    check("#921 승인 → 반환 next = 마감 뒤 명령", "-m master.issue_wrapup " in next_cmd, next_cmd)
    check("R298-6 next 에 실제 repo 및 --project 반영", str(repo.resolve()) in next_cmd
          and "--project AXCluster" in next_cmd, next_cmd)
    ask = r.get("handoff_ask") or {}
    check("#1203 마감 응답이 인수인계서 갱신 여부를 묻는 두 갈래를 싣는다", "인수인계서" in ask.get("question", "")
          and ask.get("yes", "").endswith(next_cmd) and ask.get("no") == f"{next_cmd} --no-handoff", str(ask))
    note = iss.notes[-1][0]
    check("승인 → 리뷰 요청 노트(범위 전체 해시·커밋 목록)", f"`{base}..{end}`" in note
          and "add b.txt" in note and "add c.txt" in note and "삭제 실패" not in note, note)
    check("승인 → 노트에 추적 등록·종합 리뷰", "마감 추적: 라운드 1 에 해시 2개 등록" in note
          and "종합 리뷰 1회" in note and "관문" not in note
          and "리뷰 큐 등재" not in note, note)
    check("승인 → #889 같은 갱신에서 「완료」·100 으로 닫는다", iss.notes[-1][1] == "완료"
          and iss.ratios[-1] == 100 and "일감 상태: 「완료」·100" in note
          and r.get("closed") is True and "close" in r.get("done", []), str((iss.notes[-1][1], iss.ratios[-1], r)))
    check("승인 → 노트에 잠금(대역 = 미사용)", "일감 잠금: 미사용" in note, note)
    steps = [json.loads(x)["step"] for x in ev.read_text().splitlines()]
    core = []
    for x in steps:                     # 같은 단계의 여러 줄(link_round 자체 로그 + 요약)은 하나로
        if x in ("push", "switch", "ff", "delete_branch", "register", "link", "release", "close", "redmine",
                 "enqueue") and (not core or core[-1] != x):
            core.append(x)
    check("단계 로그", core[-7:] == ["push", "switch", "delete_branch", "register", "link", "close",
                                    "redmine"]
          and "span" in steps and "track" in steps and "enqueue" not in steps and "ff" not in steps, str(steps))


def changed_tree(tmp):
    """옛 main과 수정·추가·삭제가 모두 다른 끝 커밋. mtime은 과거로 고정해 재쓰기를 잡는다."""
    repo = make_repo(tmp)
    (repo / "removed.txt").write_text("old\n")
    sh(repo, "add", "removed.txt")
    sh(repo, "commit", "-q", "-m", "base deletion fixture")
    sh(repo, "push", "-q", "origin", "main")
    iss = Issue(SPEC + PLAN)
    IF.start(7, repo=repo, getter=iss.get, noter=iss.note)
    (repo / "a.txt").write_text("new\n")
    (repo / "added.txt").write_text("added\n")
    (repo / "removed.txt").unlink()
    sh(repo, "add", "-A")
    sh(repo, "commit", "-q", "-m", "modify add delete")
    for name in ("a.txt", "added.txt"):
        os.utime(repo / name, ns=(1_000_000_000, 1_000_000_000))
    return repo, iss, sh(repo, "rev-parse", "HEAD")


def tree_snapshot(repo):
    result = {}
    for name in ("a.txt", "added.txt", "removed.txt"):
        p = repo / name
        result[name] = (p.read_bytes(), p.stat().st_mtime_ns) if p.exists() else None
    return result


def t_finish_tree_never_reverts(tmp):
    """Git은 실제 실행하고 각 명령 직후 작업 트리를 관측한다 (#896)."""
    repo, iss, end = changed_tree(tmp)
    before = tree_snapshot(repo)
    original, observations = IF._git, []

    def observe(cwd, *args):
        answer = original(cwd, *args)
        observations.append((args, tree_snapshot(repo)))
        return answer

    IF._git = observe
    try:
        r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, review_root=twin(tmp))
    finally:
        IF._git = original
    check("#896 finish 성공", r["ok"], str(r))
    check("#896 모든 Git 단계 뒤 수정·추가·삭제 내용과 mtime 불변", bool(observations)
          and all(tree == before for _, tree in observations), str(observations))
    check("#896 main=origin/main=끝 · main 선택", head_of(repo) == "main"
          and sh(repo, "rev-parse", "main") == sh(repo, "rev-parse", "origin/main") == end)


def t_old_finish_sequence_rewrites_tree(tmp):
    """옛 순서의 실물 대조: 중간에 옛 내용, 끝에는 내용 복원·mtime 변경."""
    repo, _, end = changed_tree(tmp)
    before = tree_snapshot(repo)
    sh(repo, "switch", "main")
    middle = tree_snapshot(repo)
    check("#896 대조 — switch 직후 옛 main 내용", middle["a.txt"][0] == b"a\n"
          and middle["added.txt"] is None and middle["removed.txt"][0] == b"old\n")
    sh(repo, "merge", "--ff-only", end)
    after = tree_snapshot(repo)
    check("#896 대조 — ff 뒤 내용 복원", all((value[0] if value else None)
          == (before[name][0] if before[name] else None) for name, value in after.items()))
    check("#896 대조 — 재작성으로 mtime 변경", after["a.txt"][1] != before["a.txt"][1]
          and after["added.txt"][1] != before["added.txt"][1])


def t_finish_main_in_other_worktree(tmp):
    """방어용 가상 조건: 다른 worktree의 main을 덮지 않는다. 운영 장애 재현은 아니다."""
    repo, iss, end = changed_tree(tmp)
    base = sh(repo, "rev-parse", "main")
    other = tmp / "main-worktree"
    sh(repo, "worktree", "add", "-q", str(other), "main")
    before = tree_snapshot(repo)
    other_before = tree_snapshot(other)
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, review_root=twin(tmp))
    check("#896 main 점유 방어 — 명시적으로 거절", not r["ok"] and r["step"] == "worktree"
          and str(other) in r["why"], str(r))
    check("#896 main 점유 — main·issue 브랜치·두 트리 보존", head_of(repo) == "issue/7"
          and sh(repo, "rev-parse", "main") == base and sh(repo, "rev-parse", "issue/7") == end
          and tree_snapshot(repo) == before and sh(other, "rev-parse", "HEAD") == base
          and tree_snapshot(other) == other_before)
    check("#896 main 점유 — push·전환·삭제·등록 미실행", not r.get("done")
          and sh(tmp / "origin.git", "rev-parse", "main") == base
          and not IT.state_path(twin(tmp)).exists())


def t_finish_worktree_query_failure(tmp):
    repo, iss, base, end = started(tmp)
    original = IF._git

    def fail_list(cwd, *args):
        return (1, "목록 조회 대역 거절") if args == ("worktree", "list", "--porcelain") else original(cwd, *args)

    IF._git = fail_list
    try:
        r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, review_root=twin(tmp))
    finally:
        IF._git = original
    check("#896 worktree 조회 실패 — 사유 보고", not r["ok"] and r["step"] == "worktree"
          and "목록 조회 대역 거절" in r["why"], str(r))
    check("#896 worktree 조회 실패 — 원격·로컬 참조 보존", head_of(repo) == "issue/7"
          and sh(repo, "rev-parse", "main") == sh(tmp / "origin.git", "rev-parse", "main") == base
          and sh(repo, "rev-parse", "issue/7") == end and not r.get("done"))


def t_finish_switch_failure_preserves_branch(tmp):
    repo, iss, end = changed_tree(tmp)
    base = sh(repo, "rev-parse", "main")
    before = tree_snapshot(repo)
    original = IF._git

    def fail_switch(cwd, *args):
        return (1, "전환 대역 거절") if args == ("switch", "-C", "main", end) else original(cwd, *args)

    IF._git = fail_switch
    try:
        r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, review_root=twin(tmp))
    finally:
        IF._git = original
    check("#896 switch 실패 — 사유 보고", not r["ok"] and "switch: 전환 대역 거절" in r["why"], str(r))
    check("#896 switch 실패 — main 참조·issue 브랜치·트리 보존", head_of(repo) == "issue/7"
          and sh(repo, "rev-parse", "main") == base and sh(repo, "rev-parse", "issue/7") == end
          and tree_snapshot(repo) == before and "switch" not in r["done"]
          and "ff" not in r["done"] and "delete_branch" not in r["done"])


def t_finish_map_hook(tmp):
    """`#982` T5 — 닫힌 뒤 map_hook 이 일감 번호로 불리고 결과가 반환 map 에 실린다. 대역 실행은 기본 훅을 안 쓴다."""
    import inspect
    repo, iss, base, end = started(tmp)
    seen = []

    def hook(n, logf=None):
        seen.append(n)
        return {"ok": True, "changed": False}
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, review_root=twin(tmp), map_hook=hook)
    check("#982 승인 → map_hook(7) · 반환 map", r["ok"] and seen == [7] and r.get("map") == {"ok": True, "changed": False},
          str((seen, r.get("map"))))
    src = inspect.getsource(IF.finish)
    check("#982 대역 주입 실행이면 기본 훅을 넘기지 않는다", "map_hook if (map_hook is not None or injected) else _default_map_hook" in src)


def t_finish_refusals(tmp):
    repo, iss, base, end = started(tmp)
    (repo / "dirty.txt").write_text("x")
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, review_root=twin(tmp))
    check("종료 dirty → 거절", not r["ok"] and r["step"] == "tree", str(r))
    (repo / "dirty.txt").unlink()
    sh(repo, "switch", "-q", "main")
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, review_root=twin(tmp))
    check("종료 다른 브랜치 → 거절", not r["ok"] and r["step"] == "branch", str(r))


def t_finish_no_commits(tmp):
    repo = make_repo(tmp)
    iss = Issue(SPEC + PLAN)
    IF.start(7, repo=repo, getter=iss.get, noter=iss.note)
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, review_root=twin(tmp))
    check("커밋 0 → 거절", not r["ok"] and r["step"] == "span", str(r))


class Classified(Issue):
    """착수 전 인터뷰 분류 노트를 단 일감 (`#1123`)."""
    def __init__(self, body: str, category: str):
        super().__init__(body)
        self.journals = [{"notes": f"[ax:interview step=classify category={category} v=1]\n분류", "created_on": "t"}]

    def get(self, iid):
        return {**super().get(iid), "journals": self.journals}


def t_finish_no_code_verify(tmp):
    """`#1123` — verify 분류 커밋 0 은 코드 무변경 마감, 그 밖 분류는 span 거절 유지."""
    repo = make_repo(tmp)
    lk = tmp / "lk"
    iss = Classified(SPEC + PLAN, "verify")
    IF.start(7, repo=repo, getter=iss.get, noter=iss.note, lock_root=lk)
    origin0 = sh(repo, "rev-parse", "origin/main")
    calls: list = []
    hook = lambda n, logf=None: calls.append(n) or {"ok": True}      # noqa: E731
    n0 = len(iss.notes)
    r = IF.finish(7, repo=repo, noter=iss.note, getter=iss.get, review_root=twin(tmp), lock_root=lk, map_hook=hook)
    check("verify 커밋 0 미리보기 → ok · no_code", r["ok"] and r["confirmed"] is False and r.get("no_code")
          and r.get("category") == "verify", str(r)[:300])
    check("미리보기 → 쓰기 0", len(iss.notes) == n0 and head_of(repo) == "issue/7" and IL.current(lk) and not calls)
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, getter=iss.get, review_root=twin(tmp), lock_root=lk,
                  map_hook=hook)
    check("verify 커밋 0 승인 → 잠금 해제·완료·맵", r["ok"] and r["closed"] and r["lock_released"] and calls == [7]
          and IL.current(lk) is None, str(r)[:400])
    check("→ 「완료」·100 노트(코드 무변경)", iss.notes[-1][1] == "완료" and iss.ratios[-1] == 100
          and "코드 무변경" in iss.notes[-1][0], str(iss.notes[-1])[:200])
    check("→ push·추적 등록 0 · 브랜치 삭제 · main", sh(repo, "rev-parse", "origin/main") == origin0
          and not IT.state_path(twin(tmp)).exists() and sh(repo, "branch", "--list", "issue/7") == ""
          and head_of(repo) == "main", str(r.get("done")))
    check("→ 건너뜀 로그", any("해당 없음" in x for x in r["log"]), str(r["log"])[:300])

    for cat in ("bug", ""):
        sub = tmp / f"c{cat or 'none'}"
        sub.mkdir()
        repo2 = make_repo(sub)
        other = Classified(SPEC + PLAN, cat) if cat else Issue(SPEC + PLAN)
        IF.start(8, repo=repo2, getter=other.get, noter=other.note, lock_root=sub / "lk")
        r = IF.finish(8, confirm=True, repo=repo2, noter=other.note, getter=other.get, review_root=twin(sub),
                      lock_root=sub / "lk", map_hook=hook)
        check(f"분류 {cat or '없음'} 커밋 0 → span 거절 유지", not r["ok"] and r["step"] == "span"
              and f"분류 {cat or '없음'}" in r["why"] and IL.current(sub / "lk"), str(r)[:300])


def t_finish_origin_moved(tmp):
    repo, iss, base, end = started(tmp)
    other = tmp / "other"
    subprocess.run(["git", "clone", "-q", str(tmp / "origin.git"), str(other)], check=True,
                   capture_output=True)
    sh(other, "config", "user.email", "o@o"); sh(other, "config", "user.name", "o")
    (other / "z.txt").write_text("z"); sh(other, "add", "z.txt"); sh(other, "commit", "-q", "-m", "z")
    sh(other, "push", "-q", "origin", "main")
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, review_root=twin(tmp))
    check("원격이 앞섬 → 거절(ff 불가 · 강제 없음)", not r["ok"] and r["step"] == "base", str(r))
    check("원격이 앞섬 → 브랜치 그대로", sh(repo, "rev-parse", "issue/7") == end)


def _origin_advances(tmp: Path, repo: Path, name: str, text: str) -> None:
    """다른 클론이 main 에 커밋·push 하고, 운영 쪽 로컬 main 도 그 끝을 따라간다(`#1058` — 잠금 중 직접 커밋)."""
    other = tmp / "other"
    subprocess.run(["git", "clone", "-q", str(tmp / "origin.git"), str(other)], check=True, capture_output=True)
    sh(other, "config", "user.email", "o@o"); sh(other, "config", "user.name", "o")
    (other / name).write_text(text); sh(other, "add", name); sh(other, "commit", "-q", "-m", f"direct {name}")
    sh(other, "push", "-q", "origin", "main")
    sh(repo, "fetch", "-q", "origin")
    sh(repo, "branch", "-f", "main", "origin/main")


def t_finish_behind_1058(tmp):
    for sub, name, overlap in (("free", "z.txt", False), ("clash", "b.txt", True)):
        root = tmp / sub
        root.mkdir()
        repo, iss, base, end = started(root)
        _origin_advances(root, repo, name, "direct")
        n0 = len(iss.notes)
        for confirm in (False, True):
            r = IF.finish(7, confirm=confirm, repo=repo, noter=iss.note, review_root=twin(root))
            inc = r.get("incoming") or {}
            check(f"#1058 {sub} confirm={confirm} → base 거절 · 들어온 커밋 1 · 파일 {name}",
                  not r["ok"] and r["step"] == "base" and len(inc.get("commits", [])) == 1
                  and inc.get("files") == [name], str(r)[:400])
            if overlap:
                check(f"#1058 겹침 → 겹친 파일 목록 · 머지 안 없음",
                      inc.get("overlap") == ["b.txt"] and "merge_offer" not in r and "겹치는 파일 1개" in r["why"],
                      str(r)[:400])
            else:
                offer = r.get("merge_offer") or {}
                check(f"#1058 겹침 없음 → 머지 안(merge_main) 제시",
                      inc.get("overlap") == [] and "merge_main=True" in offer.get("next", "")
                      and "겹치는 파일 없음" in r["why"], str(r)[:400])
            check(f"#1058 {sub} confirm={confirm} → 쓰기 0(브랜치·원격·노트 그대로)",
                  sh(repo, "rev-parse", "issue/7") == end and len(iss.notes) == n0
                  and sh(repo, "rev-parse", "origin/main") == sh(repo, "rev-parse", "main"))


def t_finish_merge_main_1058(tmp):
    from unittest.mock import patch
    root = tmp / "free"
    root.mkdir()
    repo, iss, base, end = started(root)
    r = IF.finish(7, repo=repo, noter=iss.note, review_root=twin(root), merge_main=True)
    check("#1058 ff 가능 → merge_main 거절(머지할 것 없음)", not r["ok"] and r["step"] == "merge"
          and sh(repo, "rev-parse", "issue/7") == end, str(r)[:300])
    _origin_advances(root, repo, "z.txt", "direct")
    remote = sh(repo, "rev-parse", "origin/main")
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, review_root=twin(root), merge_main=True)
    check("#1058 merge_main + confirm → 거절 · 쓰기 0", not r["ok"] and r["step"] == "merge"
          and sh(repo, "rev-parse", "issue/7") == end, str(r)[:300])
    r = IF.finish(7, repo=repo, noter=iss.note, review_root=twin(root), merge_main=True)
    merged = sh(repo, "rev-parse", "issue/7")
    parents = sh(repo, "rev-list", "--parents", "-n", "1", merged).split()[1:]
    check("#1058 merge_main → 일감 브랜치에 머지 커밋만 · push 0", r["ok"] and r["merged"] == merged
          and parents == [end, remote] and sh(repo, "rev-parse", "origin/main") == remote
          and sh(repo, "ls-remote", "origin", "refs/heads/main").split()[0] == remote, str(r)[:300])
    r = IF.finish(7, repo=repo, noter=iss.note, review_root=twin(root))
    subjects = [c.split(" ", 1)[1] for c in r.get("commits", [])]
    check("#1058 머지 뒤 미리보기 범위 = 일감 커밋 + 머지 커밋(들어온 커밋 제외)", r["ok"] and r["confirmed"] is False
          and len(subjects) == 3 and "direct z.txt" not in subjects and r["files"] == 2, str(r)[:400])
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, review_root=twin(root))
    check("#1058 머지 뒤 confirm → 평소 마감(fast-forward push)", "push" in r.get("done", [])
          and sh(repo, "ls-remote", "origin", "refs/heads/main").split()[0] == merged, str(r)[:400])

    root = tmp / "clash"
    root.mkdir()
    repo, iss, base, end = started(root)
    _origin_advances(root, repo, "b.txt", "direct")
    r = IF.finish(7, repo=repo, noter=iss.note, review_root=twin(root), merge_main=True)
    check("#1058 겹침 → merge_main 거절 · 쓰기 0", not r["ok"] and r["step"] == "merge"
          and (r.get("incoming") or {}).get("overlap") == ["b.txt"] and sh(repo, "rev-parse", "issue/7") == end,
          str(r)[:300])
    fake = {"commits": ["x direct b.txt"], "files": ["b.txt"], "overlap": []}
    with patch.object(IF, "_incoming", return_value=fake):      # 겹침 판정을 비켜 실제 충돌을 낸다
        r = IF.finish(7, repo=repo, noter=iss.note, review_root=twin(root), merge_main=True)
    status = sh(repo, "status", "--porcelain")
    check("#1058 충돌 → merge --abort 원상 · 거절", not r["ok"] and r["step"] == "merge" and "merge --abort" in r["why"]
          and sh(repo, "rev-parse", "issue/7") == end and status == ""
          and not (repo / ".git" / "MERGE_HEAD").exists(), f"{status!r} {str(r)[:300]}")


def t_finish_merge_abort_fail_1265(tmp):
    """`#1265` R867-1·R866-1 — merge --abort 가 실패하면 「되돌렸다」고 말하지 않고 실패와 출력을 싣는다."""
    from unittest.mock import patch
    root = tmp / "abort"
    root.mkdir()
    repo, iss, base, end = started(root)
    _origin_advances(root, repo, "b.txt", "direct")
    real = IF._git

    def git(target, *args):
        if args[:2] == ("merge", "--abort"):
            return 128, "fatal: abort failed (test)"
        return real(target, *args)
    fake = {"commits": ["x direct b.txt"], "files": ["b.txt"], "overlap": []}
    with patch.object(IF, "_incoming", return_value=fake), patch.object(IF, "_git", side_effect=git):
        r = IF.finish(7, repo=repo, noter=iss.note, review_root=twin(root), merge_main=True)
    real(repo, "merge", "--abort")
    why = r.get("why", "")
    check("[중요] #1265 abort 실패 → 「되돌리기 실패」 · 출력 · 「되돌렸다」 없음", not r["ok"] and r["step"] == "merge"
          and "되돌리기 실패" in why and "abort failed (test)" in why and "되돌렸다" not in why, why[:300])


def t_finish_push_rejected(tmp):
    repo, iss, base, end = started(tmp)
    hook = tmp / "origin.git" / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho 거절 >&2\nexit 1\n")
    hook.chmod(0o755)
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, review_root=twin(tmp))
    check("push 거절 → ok 아님 · step push", not r["ok"] and r["step"] == "push", str(r))
    check("push 거절 → 로컬 그대로 · 등록 0", sh(repo, "rev-parse", "--abbrev-ref", "HEAD") == "issue/7"
          and sh(repo, "rev-parse", "main") == base and not IT.state_path(twin(tmp)).exists())


def t_finish_register_failure_reported(tmp):
    repo, iss, base, end = started(tmp)
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, register=_reg_boom, review_root=twin(tmp))
    check("등록 예외 → ok 아님 · 사유", not r["ok"] and "마감 추적 등록" in r["why"]
          and "RuntimeError" in r["why"] and r.get("registered") is False, str(r))
    check("등록 예외 → push 는 이미 됨(되돌리지 않음)", "push" in r["done"]
          and sh(tmp / "origin.git", "rev-parse", "main") == end)
    check("등록 예외 → 노트에 실패 표시", "마감 추적: 등록 실패" in iss.notes[-1][0]
          and "이어지지 않는다" in iss.notes[-1][0], iss.notes[-1][0])
    check("등록 예외 → link 안 부름 · range 등재 0", "link" not in r["done"] and no_range_items(twin(tmp)))


def t_finish_injected_without_root(tmp):
    """대역 주입 실행이 review_root 를 안 주면 운영 트윈 대신 등록을 하지 않는다(실패로 다룬다)."""
    repo, iss, base, end = started(tmp)
    called = []
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note,
                  register=lambda *a, **k: called.append(a) or {"ok": True, "round": 1})
    check("review_root 없음 → register 안 부름 · ok 아님", not called and not r["ok"]
          and "review_root" in r["why"], str(r)[:300])


def t_git_stderr_not_in_value(tmp):
    """`#881` R218-1 — 성공한 git 의 stderr 는 값에 안 섞인다(GIT_TRACE 로 실제 stderr 를 낸다)."""
    import os
    repo = make_repo(tmp)
    head = sh(repo, "rev-parse", "HEAD")
    os.environ["GIT_TRACE"] = "1"
    try:
        rc, out = IF._git(repo, "rev-parse", "HEAD")
        rc2, dirty = IF._git(repo, "status", "--porcelain")
        iss = Issue(SPEC + PLAN)
        r = IF.start(7, repo=repo, getter=iss.get, noter=iss.note)
    finally:
        os.environ.pop("GIT_TRACE", None)
    check("_git 성공 — 값은 stdout 만(해시 그대로)", rc == 0 and out == head, repr(out[:120]))
    check("_git 성공 — 깨끗한 트리는 빈 문자열", rc2 == 0 and dirty == "", repr(dirty[:120]))
    check("stderr 가 많아도 start 가 깨끗한 트리로 읽는다", r["ok"] and r.get("start_rev") == head, str(r)[:300])
    rc3, why = IF._git(repo, "rev-parse", "--verify", "없는-ref")
    check("_git 실패 — 사유에 stderr", rc3 != 0 and ("없는-ref" in why or "fatal" in why), why)


def _boom(*a, **k):
    raise ConnectionError("네트워크 끊김")


def t_start_noter_exception_rolls_back(tmp):
    """`#881` R216-4·R218-2 — noter 예외여도 브랜치를 되돌리고 거절로 답한다."""
    repo = make_repo(tmp)
    iss = Issue(SPEC + PLAN)
    r = IF.start(7, repo=repo, getter=iss.get, noter=_boom)
    check("start noter 예외 → ok 아님 · step redmine", not r["ok"] and r["step"] == "redmine"
          and "ConnectionError" in r["why"], str(r)[:300])
    check("start noter 예외 → 브랜치 되돌림", r.get("branch_rolled_back") is True
          and sh(repo, "branch", "--list", "issue/7") == ""
          and sh(repo, "rev-parse", "--abbrev-ref", "HEAD") == "main")


def t_start_getter_exception(tmp):
    repo = make_repo(tmp)
    r = IF.start(7, repo=repo, getter=_boom, noter=lambda *a, **k: "ok")
    check("start getter 예외 → 거절(plan)", not r["ok"] and r["step"] == "plan"
          and "ConnectionError" in r["why"], str(r)[:300])
    check("start getter 예외 → 브랜치 없음", sh(repo, "branch", "--list", "issue/7") == "")


def t_review_link_gate_start_1268(tmp):
    """`#1268` — 마스터 착수도 본문 Review-Items 미연결이면 브랜치·노트 없이 거절한다."""
    from unittest.mock import patch
    from master.context_synth import fix_index as FX
    twin = tmp / "twin1268"
    (twin / FX.FIXES_DIRNAME).mkdir(parents=True)
    data = FX._empty()
    data["status"] = {"R5-1": {"state": "open"}}
    FX._save(twin, data)
    repo = make_repo(tmp)
    iss = Issue(SPEC + PLAN + "\nReview-Items: R5-1\n")
    with patch.object(IF.INF, "project_root", lambda _p: twin):
        r = IF.start(7, repo=repo, getter=iss.get, noter=iss.note)
        check("[중요] #1268 마스터 착수 — 미연결 항목 거절", not r["ok"] and r["step"] == "review"
              and r.get("unlinked") == ["R5-1"], str(r)[:300])
        check("#1268 거절 → 브랜치·노트 없음", sh(repo, "branch", "--list", "issue/7") == "" and iss.notes == [])
        data["status"]["R5-1"] = {"state": "accepted", "issue": 7}
        FX._save(twin, data)
        r = IF.start(7, repo=repo, getter=iss.get, noter=iss.note)
        check("#1268 연결 뒤 마스터 착수 통과", r["ok"], str(r)[:300])


def t_start_status_read_exception_still_records(tmp):
    """판정은 읽혔는데 상태 읽기만 실패 — 기록은 남기고 상태는 안 바꾼다."""
    repo = make_repo(tmp)
    iss = Issue(SPEC + PLAN)
    calls = {"n": 0}

    def flaky(iid):
        calls["n"] += 1
        if calls["n"] > 1:
            raise TimeoutError("느림")
        return iss.get(iid)
    r = IF.start(7, repo=repo, getter=flaky, noter=iss.note)
    check("상태 읽기 예외 → 시작은 성공 · 상태 미변경", r["ok"] and iss.notes and iss.notes[-1][1] == "",
          str(r)[:200])


def t_finish_noter_exception_reports(tmp):
    """`#881` R216-5 — push 뒤 noter 예외여도 done/why 로 돌려준다."""
    repo, iss, base, end = started(tmp)
    r = IF.finish(7, confirm=True, repo=repo, noter=_boom, review_root=twin(tmp))
    check("finish noter 예외 → 결과 딕셔너리 · ok 아님", isinstance(r, dict) and not r["ok"]
          and "ConnectionError" in r["why"], str(r)[:300])
    check("finish noter 예외 → push·삭제·등록은 done", all(x in r["done"] for x in
          ("push", "switch", "delete_branch", "register", "link")) and "redmine" not in r["done"], str(r.get("done")))


def t_start_already_merge_base_failure(tmp):
    """`#881` R216-6 — 기존 브랜치 경로의 merge-base 실패는 거절로 답한다(main 이 없는 저장소)."""
    repo = make_repo(tmp)
    iss = Issue(SPEC + PLAN)
    sh(repo, "switch", "-q", "--orphan", "issue/7")
    (repo / "o.txt").write_text("o"); sh(repo, "add", "o.txt"); sh(repo, "commit", "-q", "-m", "orphan")
    r = IF.start(7, repo=repo, getter=iss.get, noter=iss.note)
    check("기존 브랜치 merge-base 실패 → 거절(branch)", not r["ok"] and r["step"] == "branch"
          and "시작 리비전을 못 구했다" in r["why"], str(r)[:300])


def t_log_unserializable(tmp):
    """`#881` R218-3 — 직렬화 불가 extra 도 흐름을 바꾸지 않는다."""
    ev = tmp / "ev.jsonl"
    log = IF._Log("t", 7, events_path=ev)
    try:
        log("x", "메시지", obj=object())
        ok = True
    except Exception as e:                              # noqa: BLE001
        ok = False
        print(e)
    check("_Log 직렬화 불가 → 예외 없음 · 목록엔 남음", ok and log.lines and "메시지" in log.lines[-1])


# ── `#883` 일감 하나씩 — 잠금 배선 (lock_root 는 늘 임시 디렉토리) ─────────────────

def two(tmp: Path):
    """저장소 하나 + 잠금 + 플랜 있는 일감 둘(7·8)."""
    repo = make_repo(tmp)
    return repo, tmp / "lock", Issue(SPEC + PLAN), Issue(SPEC + PLAN)


def commit(repo: Path, name: str) -> str:
    (repo / name).write_text(name)
    sh(repo, "add", name)
    sh(repo, "commit", "-q", "-m", f"add {name}")
    return sh(repo, "rev-parse", "HEAD")


def head_of(repo):
    return sh(repo, "rev-parse", "--abbrev-ref", "HEAD")


def t_lock_busy_names_holder(tmp):
    repo, lk, a, b = two(tmp)
    r = IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    check("잠금 — 첫 시작 ok · acquired", r["ok"] and r.get("lock") == "acquired", str(r)[:300])
    check("잠금 — 7 활성", (IL.current(lk) or {}).get("issue_id") == 7)
    check("잠금 — 시작 로그에 lock 줄", any(".lock:" in x for x in r["log"]), str(r["log"]))
    sh(repo, "switch", "-q", "main")
    r = IF.start(8, repo=repo, getter=b.get, noter=b.note, lock_root=lk)
    check("잠금 — 다른 일감 거절(step lock · holder 7)", not r["ok"] and r["step"] == "lock"
          and r.get("holder") == 7 and "#7" in r["why"] and "보류" in r["why"] and "취소" in r["why"], str(r)[:300])
    check("잠금 — 거절 시 브랜치·노트 없음", sh(repo, "branch", "--list", "issue/8") == "" and b.notes == [])


def t_lock_already_on_branch(tmp):
    repo, lk, a, _ = two(tmp)
    IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    r = IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    check("잠금 — 같은 일감 재호출 already", r["ok"] and r["already"] and r.get("lock") == "already", str(r)[:300])


def t_legacy_branch_gets_tracked(tmp):
    repo, lk, a, b = two(tmp)
    sh(repo, "switch", "-q", "-c", "issue/7")          # #883 이전에 만든 브랜치(잠금 기록 없음)
    r = IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    check("옛 브랜치 — 서 있으면 잠금에 올린다", r["ok"] and r.get("lock") == "acquired"
          and IL.is_tracked(lk, 7), str(r)[:300])
    sh(repo, "switch", "-q", "main")
    r = IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    check("옛 브랜치 — 다른 데 서 있으면 기존 거절(branch)", not r["ok"] and r["step"] == "branch", str(r)[:300])


def t_legacy_branch_busy_refused(tmp):
    repo, lk, a, b = two(tmp)
    IL.acquire(lk, 8, branch="issue/8", start_rev="x")
    sh(repo, "switch", "-q", "-c", "issue/7")
    r = IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    check("옛 브랜치 — 다른 일감 활성이면 거절", not r["ok"] and r["step"] == "lock" and r.get("holder") == 8, str(r)[:300])


def t_pause_resume_cycle(tmp):
    repo, lk, a, b = two(tmp)
    ev = tmp / "ev.jsonl"
    IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    end7 = commit(repo, "p.txt")
    r = IF.pause(7, repo=repo, noter=a.note, lock_root=lk, events_path=ev)
    check("보류 — ok", r["ok"] and r["paused"] and r["end"] == end7, str(r)[:300])
    check("보류 — main 에 서 있고 브랜치 유지", head_of(repo) == "main" and sh(repo, "rev-parse", "issue/7") == end7)
    check("보류 — 잠금 비고 7 보류", IL.current(lk) is None and 7 in IL.paused(lk))
    check("보류 — 노트", "보류" in a.notes[-1][0] and "issue_start" in a.notes[-1][0] and a.notes[-1][1] == "",
          str(a.notes[-1]))
    steps = [json.loads(x)["step"] for x in ev.read_text().splitlines()]
    check("보류 — 단계 로그", steps == ["lock", "switch", "redmine"], str(steps))
    # 다른 일감 시작 가능
    r8 = IF.start(8, repo=repo, getter=b.get, noter=b.note, lock_root=lk)
    check("보류 중 다른 일감 시작 ok", r8["ok"] and head_of(repo) == "issue/8", str(r8)[:300])
    sh(repo, "switch", "-q", "main")
    r = IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    check("8 활성 중 7 재개 거절(busy)", not r["ok"] and r["step"] == "lock" and r.get("holder") == 8, str(r)[:300])
    check("거절 — main 그대로", head_of(repo) == "main")
    IL.release(lk, 8, op="complete")
    n0 = len(a.notes)
    r = IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    check("재개 — ok · resumed", r["ok"] and r.get("resumed") is True and r.get("lock") == "resumed", str(r)[:300])
    check("재개 — issue/7 로 옮김", head_of(repo) == "issue/7")
    check("재개 — 7 활성", (IL.current(lk) or {}).get("issue_id") == 7 and 7 not in IL.paused(lk))
    check("재개 — 노트 1건 · 상태 안 바꿈", len(a.notes) == n0 + 1 and "재개" in a.notes[-1][0]
          and a.notes[-1][1] == "", str(a.notes[-1]))


def t_resume_note_failure_undoes(tmp):
    repo, lk, a, _ = two(tmp)
    IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    IF.pause(7, repo=repo, noter=a.note, lock_root=lk)
    bad = Issue(SPEC + PLAN, answer="[주의] 503")
    r = IF.start(7, repo=repo, getter=bad.get, noter=bad.note, lock_root=lk)
    check("재개 노트 실패 → ok 아님 · step redmine", not r["ok"] and r["step"] == "redmine", str(r)[:300])
    check("재개 노트 실패 → main 복귀 · 다시 보류", head_of(repo) == "main" and IL.current(lk) is None
          and 7 in IL.paused(lk) and r.get("relocked") and r.get("switched_back"), str(r)[:300])
    r = IF.start(7, repo=repo, getter=_boom, noter=_boom, lock_root=lk)
    check("재개 — getter 예외는 plan 단계 거절", not r["ok"] and r["step"] == "plan")


def t_resume_dirty_refused(tmp):
    repo, lk, a, _ = two(tmp)
    IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    IF.pause(7, repo=repo, noter=a.note, lock_root=lk)
    (repo / "x.txt").write_text("x")
    r = IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    check("재개 dirty → 거절(base) · 보류 유지", not r["ok"] and r["step"] == "base"
          and 7 in IL.paused(lk) and head_of(repo) == "main", str(r)[:300])


def t_pause_refusals(tmp):
    repo, lk, a, _ = two(tmp)
    IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    (repo / "d.txt").write_text("x")
    n0 = len(a.notes)
    r = IF.pause(7, repo=repo, noter=a.note, lock_root=lk)
    check("보류 dirty → 거절(tree) · 잠금 활성 그대로", not r["ok"] and r["step"] == "tree"
          and (IL.current(lk) or {}).get("issue_id") == 7 and head_of(repo) == "issue/7"
          and len(a.notes) == n0, str(r)[:300])
    (repo / "d.txt").unlink()
    sh(repo, "switch", "-q", "main")
    r = IF.pause(7, repo=repo, noter=a.note, lock_root=lk)
    check("보류 — 브랜치 밖이면 거절(branch)", not r["ok"] and r["step"] == "branch", str(r)[:300])
    sh(repo, "switch", "-q", "-c", "issue/9")
    r = IF.pause(9, repo=repo, noter=a.note, lock_root=lk)
    check("보류 — 잠금 활성 아님 → 거절(lock)", not r["ok"] and r["step"] == "lock" and "활성 일감이 아니다" in r["why"],
          str(r)[:300])
    r = IF.pause(9, repo=repo, noter=a.note)
    check("보류 — 주입 실행에 lock_root 없음 → 거절", not r["ok"] and r["step"] == "lock", str(r)[:300])


def t_pause_note_failure_keeps_paused(tmp):
    repo, lk, a, _ = two(tmp)
    IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    r = IF.pause(7, repo=repo, noter=_boom, lock_root=lk)
    check("보류 노트 실패 → ok 아님 · 보류는 유지", not r["ok"] and r["step"] == "redmine" and r["paused"]
          and 7 in IL.paused(lk) and head_of(repo) == "main", str(r)[:300])


def t_pause_switch_failure_relocks(tmp):
    repo, lk, a, _ = two(tmp)
    IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    real = IF._git

    def fake(repo_, *args):
        if args[:2] == ("switch", "main"):
            return 1, "막힘"
        return real(repo_, *args)
    IF._git = fake
    try:
        r = IF.pause(7, repo=repo, noter=a.note, lock_root=lk)
    finally:
        IF._git = real
    check("보류 switch 실패 → 잠금 다시 활성", not r["ok"] and r["step"] == "switch" and r.get("relocked")
          and (IL.current(lk) or {}).get("issue_id") == 7 and 7 not in IL.paused(lk), str(r)[:300])


def t_cancel_preview_and_keep(tmp):
    repo, lk, a, _ = two(tmp)
    IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    c1 = commit(repo, "k.txt")
    state_before = IL.state_path(lk).read_text()
    n0 = len(a.notes)
    r = IF.cancel(7, repo=repo, noter=a.note, lock_root=lk, delete_branch=True)
    check("취소 미리보기 — ok · 확인 전", r["ok"] and r["confirmed"] is False and r["lock_state"] == "active", str(r)[:300])
    check("취소 미리보기 — 로컬 전용 커밋 · [중요] 경고", r["local_only"] == [c1] and len(r["commits"]) == 1
          and r["warning"].startswith("[중요]") and "되살릴 수 없다" in r["warning"], str(r)[:400])
    check("취소 미리보기 — 쓰기 0", IL.state_path(lk).read_text() == state_before and len(a.notes) == n0
          and head_of(repo) == "issue/7" and sh(repo, "rev-parse", "issue/7") == c1)
    check("취소 미리보기 — 무엇을 할지", "branch -D" in r["next"] and "main" in r["next"], r["next"])
    r = IF.cancel(7, confirm=True, repo=repo, noter=a.note, lock_root=lk)
    check("취소 승인(기본) — ok · 브랜치 유지", r["ok"] and r["branch_deleted"] is False
          and sh(repo, "rev-parse", "issue/7") == c1, str(r)[:300])
    check("취소 승인 — 브랜치에서 main 으로", head_of(repo) == "main" and "switch" in r["done"])
    check("취소 승인 — 잠금 해제", not IL.is_tracked(lk, 7) and IL.current(lk) is None)
    check("취소 승인 — 노트(커밋 목록 · 유지)", "취소" in a.notes[-1][0] and c1[:12] in a.notes[-1][0]
          and "유지" in a.notes[-1][0], a.notes[-1][0])
    # 잠금 없음 + 브랜치 있음 → 옛 브랜치로 받아 삭제
    r = IF.cancel(7, confirm=True, delete_branch=True, repo=repo, noter=a.note, lock_root=lk)
    check("취소 — 잠금 없는 옛 브랜치 + delete_branch → 삭제", r["ok"] and r["lock_state"] == "absent"
          and r["branch_deleted"] and sh(repo, "branch", "--list", "issue/7") == "", str(r)[:300])
    r = IF.cancel(7, repo=repo, noter=a.note, lock_root=lk)
    check("취소 — 잠금·브랜치 둘 다 없음 → 거절", not r["ok"] and r["step"] == "lock", str(r)[:300])


def t_cancel_paused_delete(tmp):
    repo, lk, a, _ = two(tmp)
    IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    commit(repo, "q.txt")
    IF.pause(7, repo=repo, noter=a.note, lock_root=lk)
    r = IF.cancel(7, confirm=True, delete_branch=True, repo=repo, noter=a.note, lock_root=lk)
    check("보류 일감 취소 + 삭제", r["ok"] and r["lock_state"] == "paused" and r["branch_deleted"]
          and sh(repo, "branch", "--list", "issue/7") == "" and not IL.is_tracked(lk, 7)
          and "switch" not in r["done"], str(r)[:300])
    check("삭제 기록 — 노트에 삭제", "삭제" in a.notes[-1][0])


def t_cancel_dirty_and_note_failure(tmp):
    repo, lk, a, _ = two(tmp)
    IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    commit(repo, "w.txt")
    (repo / "dd.txt").write_text("x")
    r = IF.cancel(7, confirm=True, repo=repo, noter=a.note, lock_root=lk)
    check("취소 dirty → 거절(tree) · 잠금 그대로", not r["ok"] and r["step"] == "tree" and IL.is_tracked(lk, 7), str(r)[:300])
    (repo / "dd.txt").unlink()
    r = IF.cancel(7, confirm=True, delete_branch=True, repo=repo, noter=_boom, lock_root=lk)
    check("취소 노트 실패 → 브랜치 안 지움", not r["ok"] and r["step"] == "redmine" and not r["branch_deleted"]
          and sh(repo, "branch", "--list", "issue/7") != "" and "release" in r["done"], str(r)[:300])


def t_finish_lock_rules(tmp):
    repo, lk, a, b = two(tmp)
    IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    commit(repo, "f.txt")
    IF.pause(7, repo=repo, noter=a.note, lock_root=lk)
    sh(repo, "switch", "-q", "issue/7")                 # 사람이 손으로 옮겼다
    r = IF.finish(7, repo=repo, noter=a.note, review_root=twin(tmp), lock_root=lk)
    check("finish — 보류 중이면 거절(lock)", not r["ok"] and r["step"] == "lock" and "재개" in r["why"], str(r)[:300])
    sh(repo, "switch", "-q", "main")
    IF.start(8, repo=repo, getter=b.get, noter=b.note, lock_root=lk)
    sh(repo, "switch", "-q", "issue/7")
    IL.release(lk, 7, op="cancel")
    r = IF.finish(7, repo=repo, noter=a.note, review_root=twin(tmp), lock_root=lk)
    check("finish — 다른 일감 활성이면 거절", not r["ok"] and r["step"] == "lock" and r.get("holder") == 8, str(r)[:300])


def t_finish_releases_lock_and_legacy(tmp):
    repo, lk, a, _ = two(tmp)
    IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    g = commit(repo, "g.txt")
    r = IF.finish(7, confirm=True, repo=repo, noter=a.note, review_root=twin(tmp), lock_root=lk)
    check("finish 승인 — ok · 잠금 해제(#884 T5)", r["ok"] and IL.current(lk) is None
          and not IL.is_tracked(lk, 7) and r.get("lock_released") is True and "release" in r["done"],
          str(r)[:300])
    hist = IL._load(lk)["history"][-1]
    check("finish 승인 — 잠금 이력 op=finish · by issue_flow.finish",
          hist["op"] == "finish" and hist["by"] == "issue_flow.finish", str(hist))
    check("finish 승인 — 등록 뒤 해제 순서", r["done"].index("register") < r["done"].index("release")
          < r["done"].index("redmine"), str(r["done"]))
    check("finish 승인 — 노트에 잠금 해제", "일감 잠금: 해제(finish)" in a.notes[-1][0], a.notes[-1][0])
    rnd = IT.current(twin(tmp), 7)
    check("finish 승인 — 해시 등록", rnd and [h["sha"] for h in rnd["hashes"]] == [g], str(rnd)[:300])
    # 다음 일감을 곧바로 시작할 수 있다
    r8 = IF.start(8, repo=repo, getter=a.get, noter=a.note, lock_root=lk, fetch=False)
    check("finish 뒤 — 다른 일감 시작 가능", r8["ok"] and (IL.current(lk) or {}).get("issue_id") == 8, str(r8)[:300])
    sh(repo, "switch", "-q", "main")
    IL.release(lk, 8, op="cancel")
    sh(repo, "branch", "-D", "issue/8")
    # 옛 시작(잠금 기록 없음)
    lk2 = tmp / "lock2"
    sh(repo, "switch", "-q", "-c", "issue/9")
    commit(repo, "h.txt")
    r = IF.finish(9, repo=repo, noter=a.note, review_root=twin(tmp), lock_root=lk2)
    check("finish — 잠금 기록 없음 → [주의] 로그 · 진행", r["ok"] and any("잠금 기록 없음" in x for x in r["log"]),
          str(r)[:300])


def t_finish_register_failure_keeps_lock(tmp):
    """등록이 실패하면 잠금을 풀지 않는다 — 리뷰가 이어지지 않은 채 다음으로 가지 않게."""
    repo, lk, a, _ = two(tmp)
    IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    commit(repo, "k.txt")
    r = IF.finish(7, confirm=True, repo=repo, noter=a.note, register=_reg_refused,
                  review_root=twin(tmp), lock_root=lk)
    check("등록 거절 → ok 아님 · 잠금 유지", not r["ok"] and IL.is_tracked(lk, 7)
          and "release" not in r["done"] and r.get("lock_released") is False, str(r)[:300])
    check("등록 거절 → 사유(reason)", "bad_sha" in r["why"], r["why"])
    note = a.notes[-1][0]
    check("등록 거절 → 노트: 등록 실패 · 잠금 유지", "마감 추적: 등록 실패 — bad_sha" in note
          and "일감 잠금: 유지" in note, note)
    check("등록 거절 → push·삭제는 됨", all(x in r["done"] for x in ("push", "switch", "delete_branch")))


def t_finish_link_failure_still_releases(tmp):
    """연결 실패는 다음 동기화 회차가 잇는다 — 등록이 됐으면 잠금은 푼다(problems 에는 적는다)."""
    repo, lk, a, _ = two(tmp)
    IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    commit(repo, "l.txt")
    r = IF.finish(7, confirm=True, repo=repo, noter=a.note, review_root=twin(tmp), lock_root=lk,
                  link=lambda root, n, **k: (_ for _ in ()).throw(OSError("큐 파일")))
    check("연결 예외 → ok 아님 · 사유", not r["ok"] and "리뷰 연결" in r["why"] and "OSError" in r["why"], str(r)[:300])
    check("연결 예외 → 등록됨 · 잠금 해제", r.get("registered") and not IL.is_tracked(lk, 7)
          and "release" in r["done"], str(r)[:300])


def t_finish_link_picks_existing_items(tmp):
    """색인기가 등록 전에 이미 넣은 commit 항목을 link_round 가 줍는다(실배선 · 임시 큐)."""
    repo, iss, base, end = started(tmp)
    hashes = sh(repo, "log", "--reverse", "--format=%H", f"{base}..{end}").split()
    root = twin(tmp)
    RQ.enqueue(root, key=hashes[0], files=["b.txt"])
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, review_root=root)
    rnd = IT.current(root, 7)
    st = {h["sha"]: h["state"] for h in rnd["hashes"]}
    item = next(x for x in RQ.items(root) if x["id"] == f"commit:{hashes[0]}")
    check("기존 항목 → queued · 우선순위 10", r["ok"] and st[hashes[0]] == "queued"
          and st[hashes[1]] == "waiting" and item["priority"] == 10, f"{st} {item.get('priority')} {r.get('why')}")
    check("기존 항목 → range 등재 0", no_range_items(root))


def t_new_branch_acquire_race_rolls_back(tmp):
    repo, lk, a, _ = two(tmp)

    class Racer(Issue):
        def note(self, iid, *, notes, status_name="", done_ratio=None):
            IL.acquire(lk, 99, branch="issue/99", start_rev="r")      # 노트 사이에 다른 일감이 잡았다
            return super().note(iid, notes=notes, status_name=status_name, done_ratio=done_ratio)
    rr = Racer(SPEC + PLAN)
    r = IF.start(7, repo=repo, getter=rr.get, noter=rr.note, lock_root=lk)
    check("경합 — ok 아님 · step lock · holder 99", not r["ok"] and r["step"] == "lock" and r.get("holder") == 99, str(r)[:300])
    check("경합 — 브랜치 되돌림 · 노트 기록됨을 알린다", r.get("branch_rolled_back") and head_of(repo) == "main"
          and sh(repo, "branch", "--list", "issue/7") == "" and "이미 기록됐다" in r["why"], str(r)[:300])


def t_paused_without_branch_refused(tmp):
    repo, lk, a, _ = two(tmp)
    IL.acquire(lk, 7, branch="issue/7", start_rev="r")
    IL.pause(lk, 7)
    r = IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    check("보류 기록만 있고 브랜치 없음 → 거절(lock)", not r["ok"] and r["step"] == "lock"
          and "issue_cancel" in r["why"] and sh(repo, "branch", "--list", "issue/7") == "", str(r)[:300])


def t_corrupt_lock_refuses(tmp):
    repo, lk, a, _ = two(tmp)
    lk.mkdir()
    IL.state_path(lk).write_text("{깨짐")
    r = IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk)
    check("깨진 잠금 → 거절(lock) · 브랜치 없음", not r["ok"] and r["step"] == "lock"
          and sh(repo, "branch", "--list", "issue/7") == "", str(r)[:300])


def t_default_repo_is_operational_checkout(tmp):
    """`#906` — 기본 작업 저장소는 이 모듈이 든 운영 저장소다. 색인 미러(`track.local_clone`)가 아니다."""
    here = Path(IF.__file__).resolve().parent.parent
    check("#906 기본 repo = 운영 저장소(REPO)", IF.default_repo() == here == IF.REPO, str(IF.default_repo()))
    src = Path(IF.__file__).read_text(encoding="utf-8")
    check("#906 기본 repo 가 track.local_clone 을 해석하지 않는다",
          'resolve("AXCluster").repo' not in src.split("def default_repo", 1)[1].split("\ndef ", 1)[0])


def _seal(repo: Path) -> None:
    sh(repo, "remote", "set-url", "--push", "origin", "DISABLED://마스터는-소스저장소에-push하지-않는다")


def t_sealed_repo_start_refused(tmp):
    """`#906` — 색인 미러처럼 origin push 가 봉인된 저장소에는 일감 브랜치를 세우지 않는다."""
    repo = make_repo(tmp)
    _seal(repo)
    iss = Issue(SPEC + PLAN)
    r = IF.start(7, repo=repo, getter=iss.get, noter=iss.note)
    check("#906 봉인 저장소 start → 거절(repo)", not r["ok"] and r["step"] == "repo"
          and "봉인" in r["why"], str(r)[:300])
    check("#906 봉인 저장소 start → 브랜치·노트 없음 · main 유지",
          sh(repo, "branch", "--list", "issue/7") == "" and iss.notes == []
          and sh(repo, "rev-parse", "--abbrev-ref", "HEAD") == "main")


def t_sealed_repo_finish_refused(tmp):
    """`#906` — 봉인된 저장소에서 마감하면 push 를 시도하기 전에 멈춘다(브랜치·커밋 보존)."""
    repo, iss, base, end = started(tmp)
    _seal(repo)
    n0 = len(iss.notes)
    r = IF.finish(7, repo=repo, confirm=True, noter=iss.note, review_root=twin(tmp))
    check("#906 봉인 저장소 finish → 거절(repo) · push 시도 없음", not r["ok"] and r["step"] == "repo"
          and "봉인" in r["why"] and not r.get("done"), str(r)[:300])
    check("#906 봉인 저장소 finish → 브랜치·원격·노트 그대로",
          sh(repo, "rev-parse", "issue/7") == end and sh(repo, "rev-parse", "origin/main") == base
          and len(iss.notes) == n0)


# ── `#907` worktree 방식 — 운영 저장소는 늘 main ─────────────────────────────────

def _wt_setup(tmp: Path):
    repo, lk, a, b = two(tmp)
    sh(repo, "config", "core.excludesFile", "/dev/null")
    return repo, lk, a, b, tmp / "wt"


def t_wt_full_cycle(tmp):
    """시작 → worktree 에서 커밋 → 보류(worktree 제거·브랜치 유지) → 재개 → 마감(운영 main ff·정리)."""
    repo, lk, a, _, root = _wt_setup(tmp)
    head = sh(repo, "rev-parse", "HEAD")
    r = IF.start(7, repo=repo, worktree_root=root, getter=a.get, noter=a.note, lock_root=lk)
    wt = root / "7"
    check("#907 start → ok · 응답 repo = worktree · checkout = 운영", r["ok"] and r["repo"] == str(wt)
          and r["checkout"] == str(repo) and r["start_rev"] == head, str(r)[:300])
    check("#907 start → 운영 저장소는 main 그대로", head_of(repo) == "main")
    check("#907 start → worktree 는 issue/7", head_of(wt) == "issue/7")
    r2 = IF.start(7, repo=repo, worktree_root=root, getter=a.get, noter=a.note, lock_root=lk)
    check("#907 재호출 → already · 같은 worktree", r2["ok"] and r2["already"] and r2["repo"] == str(wt), str(r2)[:300])
    sh(wt, "config", "user.email", "t@t")
    sh(wt, "config", "user.name", "t")
    end = commit(wt, "w.txt")
    check("#907 worktree 커밋이 운영 작업 트리에 안 나타난다", not (repo / "w.txt").exists())
    (wt / "dirty.txt").write_text("x")
    r = IF.pause(7, repo=repo, worktree_root=root, noter=a.note, lock_root=lk)
    check("#907 dirty worktree 보류 → 거절(tree) · worktree 유지", not r["ok"] and r["step"] == "tree"
          and wt.exists(), str(r)[:300])
    (wt / "dirty.txt").unlink()
    r = IF.pause(7, repo=repo, worktree_root=root, noter=a.note, lock_root=lk)
    check("#907 보류 → worktree 제거 · 브랜치 유지 · 7 보류", r["ok"] and not wt.exists()
          and sh(repo, "rev-parse", "issue/7") == end and 7 in IL.paused(lk), str(r)[:300])
    r = IF.start(7, repo=repo, worktree_root=root, getter=a.get, noter=a.note, lock_root=lk)
    check("#907 재개 → worktree 다시 · issue/7 끝 커밋", r["ok"] and r.get("resumed") and head_of(wt) == "issue/7"
          and sh(wt, "rev-parse", "HEAD") == end, str(r)[:300])
    pv = IF.finish(7, repo=repo, worktree_root=root, noter=a.note, review_root=twin(tmp), lock_root=lk)
    check("#907 finish 미리보기 → repo=worktree · next 에 운영 main ff", pv["ok"] and pv["repo"] == str(wt)
          and "운영 main fast-forward" in pv["next"], str(pv)[:400])
    r = IF.finish(7, repo=repo, worktree_root=root, confirm=True, noter=a.note, review_root=twin(tmp), lock_root=lk)
    check("#907 finish → push·ff·worktree 제거·브랜치 삭제", r["ok"] and r["done"][:4] == ["push", "ff",
          "worktree_remove", "delete_branch"], str(r)[:400])
    check("#907 finish → 운영 main = origin/main = 끝 커밋 · 파일 반영", head_of(repo) == "main"
          and sh(repo, "rev-parse", "HEAD") == end == sh(repo, "rev-parse", "origin/main")
          and (repo / "w.txt").exists())
    check("#907 finish → worktree·브랜치 없음 · 잠금 해제", not wt.exists()
          and sh(repo, "branch", "--list", "issue/7") == "" and IL.current(lk) is None)


def t_wt_refusals(tmp):
    repo, lk, a, _, root = _wt_setup(tmp)
    sh(repo, "switch", "-q", "-c", "side")
    r = IF.start(7, repo=repo, worktree_root=root, getter=a.get, noter=a.note, lock_root=lk)
    check("#907 운영 저장소가 main 아님 → 거절(base) · worktree 없음", not r["ok"] and r["step"] == "base"
          and not (root / "7").exists(), str(r)[:300])
    sh(repo, "switch", "-q", "main")
    (root / "7").mkdir(parents=True)
    r = IF.start(7, repo=repo, worktree_root=root, getter=a.get, noter=a.note, lock_root=lk)
    check("#907 같은 자리에 다른 폴더 → 거절(worktree) · 덮지 않음", not r["ok"] and r["step"] == "worktree",
          str(r)[:300])
    (root / "7").rmdir()
    _seal(repo)
    r = IF.start(7, repo=repo, worktree_root=root, getter=a.get, noter=a.note, lock_root=lk)
    check("#907 봉인 저장소 → 거절(repo)", not r["ok"] and r["step"] == "repo", str(r)[:300])


def t_wt_redmine_failure_undoes(tmp):
    repo, lk, _, _, root = _wt_setup(tmp)
    bad = Issue(SPEC + PLAN, answer="[주의] 레드마인 실패")
    r = IF.start(7, repo=repo, worktree_root=root, getter=bad.get, noter=bad.note, lock_root=lk)
    check("#907 기록 실패 → worktree·브랜치 되돌림", not r["ok"] and r["step"] == "redmine"
          and r.get("branch_rolled_back") and not (root / "7").exists()
          and sh(repo, "branch", "--list", "issue/7") == "", str(r)[:300])


def t_wt_cancel_removes_worktree(tmp):
    repo, lk, a, _, root = _wt_setup(tmp)
    IF.start(7, repo=repo, worktree_root=root, getter=a.get, noter=a.note, lock_root=lk)
    pv = IF.cancel(7, repo=repo, worktree_root=root, noter=a.note, lock_root=lk)
    check("#907 취소 미리보기 → worktree 제거 예고 · 쓰기 0", pv["ok"] and pv["worktree"] == str(root / "7")
          and "worktree" in pv["next"] and (root / "7").exists(), str(pv)[:300])
    r = IF.cancel(7, repo=repo, worktree_root=root, confirm=True, delete_branch=True, noter=a.note, lock_root=lk)
    check("#907 취소 → worktree 제거·브랜치 삭제·운영 main", r["ok"] and not (root / "7").exists()
          and sh(repo, "branch", "--list", "issue/7") == "" and head_of(repo) == "main", str(r)[:300])


def t_wt_pause_remove_failure_reports_worktree_970(tmp):
    """`#970` D6 (R271-3·R273-3) — worktree 방식 보류에서 worktree 제거가 실패하면 그 사실을 보고한다
    (종전: step=switch · 「main 으로 옮기지 못했다」)."""
    repo, lk, a, _, root = _wt_setup(tmp)
    IF.start(7, repo=repo, worktree_root=root, getter=a.get, noter=a.note, lock_root=lk)
    real = IF._wt_remove
    IF._wt_remove = lambda repo, wt: (1, "fatal: worktree 가 잠겨 있다")
    try:
        r = IF.pause(7, repo=repo, worktree_root=root, noter=a.note, lock_root=lk)
    finally:
        IF._wt_remove = real
    check("D6 step=worktree · 사유에 worktree", not r["ok"] and r.get("step") == "worktree"
          and "worktree" in r.get("why", "") and "옮기지 못했다" not in r.get("why", ""), str(r)[:300])


def t_wt_cancel_detached_refuses(tmp):
    """`#969` 17 (R271-4 · R273-4) — worktree 가 issue/N 이 아니면(분리 HEAD 등) 정리 없이 브랜치만 지우지 않는다."""
    repo, lk, a, _, root = _wt_setup(tmp)
    IF.start(7, repo=repo, worktree_root=root, getter=a.get, noter=a.note, lock_root=lk)
    sh(root / "7", "switch", "-q", "--detach")
    r = IF.cancel(7, repo=repo, worktree_root=root, confirm=True, delete_branch=True, noter=a.note, lock_root=lk)
    check("17 분리된 worktree → 거절 · 브랜치·worktree 그대로", not r["ok"] and r.get("step") == "worktree"
          and (root / "7").exists() and sh(repo, "branch", "--list", "issue/7") != "", str(r)[:300])


def _ws_project(tmp: Path, body: str, kind: str = "code") -> Path:
    """운영 호출 판정용 가짜 프로젝트 루트 — config.yaml·profile."""
    root = tmp / "projroot"
    (root / "P").mkdir(parents=True)
    (root / "projects.yaml").write_text("version: 1\nactive: P\nprojects:\n- P\n", encoding="utf-8")
    (root / "P" / "config.yaml").write_text("version: 1\nname: P\n" + body, encoding="utf-8")
    return root


def t_start_requires_mcp_client(tmp):
    """🔴 `#920` — 운영 시작은 MCP 출처가 없으면 아무것도 하지 않고 거절한다."""
    ev = tmp / "ev.jsonl"
    r = IF.start(7, events_path=ev)
    check("#920 출처 없는 운영 시작 거절", not r["ok"] and r["step"] == "client"
          and "issue_start_tool" in r["why"], str(r)[:300])
    with patch.object(IF, "_start", return_value={"ok": False, "step": "sentinel"}) as start:
        r = IF.start(7, events_path=ev, client="antigravity-client")
        check("#829 Antigravity 운영 시작 거절", not r["ok"] and r["step"] == "client"
              and "서브 작업" in r["why"], str(r)[:300])
        check("#829 거절은 준비·git·잠금·Redmine 앞", start.call_count == 0)
        for client in ("claude-code", "codex-mcp-client"):
            r = IF.start(7, events_path=ev, client=client)
            check(f"#829 {client} 운영 시작은 기존 절차 유지", r["step"] == "sentinel")
        check("#829 허용 계열만 준비 호출", start.call_count == 2)


def t_authors_reach_track_round(tmp):
    """시작의 clientInfo → 잠금 → 마감 라운드까지 계열이 이어진다. 교대하면 쌓인다."""
    from master.context_synth import issue_track as IT
    repo, lk, a, _ = two(tmp)
    r = IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk, client="antigravity-client")
    check("#920 시작 응답에 계열", r["ok"] and r["author"]["family"] == "agy", str(r)[:300])
    check("#920 잠금에 계열", IL.current(lk)["authors"] == ["agy"], str(IL.current(lk)))
    check("#920 로그에 계열 줄", any("작성 계열 agy" in x for x in r["log"]), str(r["log"]))
    IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk, client="claude-code")
    check("#920 재호출(교대)도 쌓인다", IL.current(lk)["authors"] == ["agy", "claude"], str(IL.current(lk)))
    end = commit(repo, "w.txt")
    root = twin(tmp)
    f = IF.finish(7, confirm=True, repo=repo, noter=a.note, review_root=root, lock_root=lk,
                  link=lambda *a_, **k: {"ok": True, "linked": 0, "not_in_queue": 0, "failed": 0})
    check("#920 마감 ok", f.get("registered") is True, str(f)[:400])
    check("#920 라운드에 계열", IT.authors_of_hash(root, end) == ("agy", "claude"),
          str(IT.authors_of_hash(root, end)))
    check("#920 라운드 밖 해시는 None", IT.authors_of_hash(root, "f" * 40) is None)


def t_unknown_client_warns(tmp):
    repo, lk, a, _ = two(tmp)
    r = IF.start(7, repo=repo, getter=a.get, noter=a.note, lock_root=lk, client="other-tool")
    check("#920 모르는 클라이언트 — 시작하되 경고", r["ok"] and r["author"]["family"] == "unknown"
          and "other-tool" in r.get("author_warning", ""), str(r)[:300])


def t_workspace_operational_refusals(tmp):
    """운영 호출(repo 미지정)은 config 의 master_workspace 가 정한다 — 추정 없이 거절."""
    saved = os.environ.get("AX_PROJECTS_ROOT")
    try:
        for body, want, label in (
            ("requester: master\n", "issue_worktree_root 가 없다", "값 없음"),
            ("", "requester: master", "요청자가 .33(게임 경로)"),
        ):
            sub = tmp / label.replace(" ", "_").replace("(", "").replace(")", "").replace(".", "")
            sub.mkdir()
            os.environ["AX_PROJECTS_ROOT"] = str(_ws_project(sub, body))
            _, wt_root, why = IF._workspace(None, None, "P")
            check(f"#907 운영 호출 {label} → 거절", wt_root is None and want in why, why)
        sub = tmp / "mirror"
        sub.mkdir()
        root = _ws_project(sub, "")
        mirror = root / "P" / "repo"
        (root / "P" / "config.yaml").write_text(
            f"version: 1\nname: P\nrequester: master\nmaster_workspace:\n  issue_worktree_root: {mirror}/x\n",
            encoding="utf-8")
        os.environ["AX_PROJECTS_ROOT"] = str(root)
        _, wt_root, why = IF._workspace(None, None, "P")
        check("#907 운영 호출 색인 미러 안 경로 → 거절", wt_root is None and "색인 미러" in why, why)
        sub = tmp / "okws"
        sub.mkdir()
        os.environ["AX_PROJECTS_ROOT"] = str(_ws_project(
            sub, "requester: master\nmaster_workspace:\n  issue_worktree_root: /srv/ws\n"))
        repo, wt_root, why = IF._workspace(None, None, "P")
        check("#907 운영 호출 master 프로젝트 → 운영 저장소 + 설정 경로", not why and wt_root == Path("/srv/ws")
              and repo == IF.REPO, f"{repo} {wt_root} {why}")
        r = IF.start(7, getter=Issue(SPEC + PLAN).get, noter=Issue(SPEC + PLAN).note, project="NOPE")
        check("#907 운영 호출 설정 없음 → start 거절(workspace) · git 미접촉", not r["ok"] and r["step"] == "workspace",
              str(r)[:300])
    finally:
        if saved is None:
            os.environ.pop("AX_PROJECTS_ROOT", None)
        else:
            os.environ["AX_PROJECTS_ROOT"] = saved


def _light_issue(t2: str = "완료") -> TK.FakeIssue:
    """#1198 T3 — 경량 플랜 일감(T1 완료 · T2 `t2` · T3 작업중)."""
    from master import plan_block as PB
    tasks = [PB.IssuePlanTask("T1", "완료", "승인 범위 구현", json.dumps(["b.txt"]), [], "", "실행 근거"),
             PB.IssuePlanTask("T2", t2, "승인 검사 실행", "", ["T1"], json.dumps([["git", "status"]]),
                              "실행 근거" if t2 == "완료" else ""),
             PB.IssuePlanTask("T3", "작업중" if t2 == "완료" else "대기", "마감", "", ["T2"], "")]
    return TK.FakeIssue(PB.append(TK.spec_body(), tasks, lightweight="05a0397b636c"))


def _light_ledger(root: Path, t2_decision: str = "다음") -> None:
    from master import interview_ledger as L
    for i, (task, decision) in enumerate((("T1", "다음"), ("T2", t2_decision))):
        checks = [{"argv": ["git", "status"], "ran": True, "failed": False}] if task == "T2" else []
        L.record_run(root, {"id": f"run{task}", "issue_id": 7, "task": task, "status": L.RUN_PASS,
                            "changed": ["b.txt"] if task == "T1" else [], "checks": checks})
        if decision:
            pid = L.record_prompt(root, f"{decision}{i}", session="s")["id"]
            L.review_run(root, 7, f"run{task}", decision, f"{decision}{i}", pid)


def t_finish_lightweight_no_code_1263(tmp):
    """`#1263` — 커밋 0(코드 무변경 분류) 경량 마감도 승인 뒤 근거 노트 한 건을 남긴다 · 미리보기는 쓰기 0."""
    repo = make_repo(tmp)
    lk, led = tmp / "lk", tmp / "ledger"
    iss = Classified(_light_issue().get(7)["description"], "verify")
    s = IF.start(7, repo=repo, getter=iss.get, noter=iss.note, lock_root=lk)
    check("#1263 경량 무변경 일감 시작", s["ok"], str(s)[:300])
    _light_ledger(led)
    kw = dict(repo=repo, noter=iss.note, getter=iss.get, review_root=twin(tmp), lock_root=lk, ledger_root=led,
              map_hook=lambda n, logf=None: {"ok": True})
    n0 = len(iss.notes)
    r = IF.finish(7, **kw)
    check("#1263 커밋 0 경량 미리보기 → 근거 구획 · 노트 0", r["ok"] and r.get("no_code")
          and (r.get("lightweight") or {}).get("approval") == "05a0397b636c" and len(iss.notes) == n0, str(r)[:300])
    r = IF.finish(7, confirm=True, **kw)
    light = [x for x, _ in iss.notes[n0:] if x.startswith(IF.LIGHTWEIGHT_NOTE)]
    check("[중요] #1263 커밋 0 경량 마감 → 근거 노트 정확히 한 건", r["ok"] and r.get("no_code") and len(light) == 1
          and "lightweight_note" in r.get("done", []) and "승인 질문: 05a0397b636c" in light[0],
          str([x[:40] for x, _ in iss.notes[n0:]]) + str(r)[:300])


def t_finish_lightweight_no_code_note_failure_1299(tmp):
    """`#1299` R887-1 — 커밋 0 경량 마감의 노트 실패도 일반 마감처럼 ok=False · why 에 사유(닫기는 그대로)."""
    repo = make_repo(tmp)
    lk, led = tmp / "lk", tmp / "ledger"
    iss = Classified(_light_issue().get(7)["description"], "verify")
    IF.start(7, repo=repo, getter=iss.get, noter=iss.note, lock_root=lk)
    _light_ledger(led)

    def noter(iid, *, notes, status_name="", done_ratio=None):
        if notes.startswith(IF.LIGHTWEIGHT_NOTE):
            return "[주의] 레드마인 갱신 실패 — HTTP 500"
        return iss.note(iid, notes=notes, status_name=status_name, done_ratio=done_ratio)
    r = IF.finish(7, confirm=True, repo=repo, noter=noter, getter=iss.get, review_root=twin(tmp), lock_root=lk,
                  ledger_root=led, map_hook=lambda n, logf=None: {"ok": True})
    check("[중요] #1299 커밋 0 경량 노트 실패 → ok=False · why 사유 · 닫기는 그대로",
          not r["ok"] and r.get("no_code") and "경량 마감 노트" in r.get("why", "")
          and r.get("closed") is True and "lightweight_note" not in r.get("done", []), str(r)[:400])


def t_finish_lightweight_1198(tmp):
    """#1198 T3 — 경량 플랜 마감: 단계 근거가 없으면 쓰기 0 으로 거절, 미리보기에 근거, 승인 뒤 노트 한 건."""
    repo, iss, base, end = started(tmp)
    led = tmp / "ledger"
    kw = dict(repo=repo, noter=iss.note, review_root=twin(tmp), ledger_root=led)
    n0 = len(iss.notes)
    r = IF.finish(7, getter=_light_issue("작업중").get, **kw)
    check("경량: T2 미완료 → 거절(lightweight)", not r["ok"] and r["step"] == "lightweight" and "T2" in r["why"],
          str(r)[:300])
    _light_ledger(led, t2_decision="보완")
    r = IF.finish(7, confirm=True, getter=_light_issue().get, **kw)
    check("경량: 최신 실행 결정이 보완 → 거절", not r["ok"] and r["step"] == "lightweight" and "보완" in r["why"],
          str(r)[:300])
    check("경량 거절 → push·노트·추적 0", sh(repo, "rev-parse", "origin/main") == base and len(iss.notes) == n0
          and sh(repo, "rev-parse", "--abbrev-ref", "HEAD") == "issue/7" and not IT.state_path(twin(tmp)).exists())
    r = IF.finish(7, getter=_light_issue().get, repo=repo, noter=iss.note, review_root=twin(tmp))
    check("경량: 대역 실행에 ledger_root 없음 → 거절", not r["ok"] and "ledger_root" in r["why"], str(r)[:300])
    shutil.rmtree(led)
    _light_ledger(led)
    r = IF.finish(7, getter=_light_issue().get, **kw)
    lw = r.get("lightweight") or {}
    check("경량 미리보기 → ok · 근거 구획", r["ok"] and r["confirmed"] is False and lw.get("approval") == "05a0397b636c"
          and lw.get("paths") == ["b.txt"] and lw["stages"]["T1"]["run_id"] == "runT1"
          and lw["stages"]["T2"]["decision"] == "다음" and lw["stages"]["T2"]["runs"] == 1
          and lw["stages"]["T2"]["checks"][0]["ran"] and "[ax:lightweight-close]" in r["next"], str(r)[:500])
    check("경량 미리보기 → 쓰기 0", len(iss.notes) == n0 and sh(repo, "rev-parse", "origin/main") == base)
    plain = IF.finish(7, getter=Issue(SPEC + PLAN).get, repo=repo, noter=iss.note, review_root=twin(tmp))
    check("일반 플랜 → 경량 구획·로그 없음", plain["ok"] and "lightweight" not in plain
          and not any("lightweight" in x for x in plain["log"]) and "lightweight" not in plain["next"], str(plain)[:300])
    r = IF.finish(7, confirm=True, getter=_light_issue().get, **kw)
    light_notes = [x for x, _ in iss.notes[n0:] if x.startswith(IF.LIGHTWEIGHT_NOTE)]
    check("경량 승인 → ok · push", r["ok"] and sh(tmp / "origin.git", "rev-parse", "main") == end, str(r)[:300])
    check("경량 승인 → 근거 노트 정확히 한 건 · 리뷰 요청 노트 뒤", len(light_notes) == 1
          and iss.notes[-1][0] == light_notes[0] and len(iss.notes) - n0 >= 2
          and "lightweight_note" in r["done"], str([x[:40] for x, _ in iss.notes]))
    note = light_notes[0]
    check("경량 노트 내용", "승인 질문: 05a0397b636c" in note and "승인 파일: b.txt" in note
          and "T1: 실행 runT1 통과 · 결정 다음" in note and "git status 통과" in note
          and "별도 리포트를 쓰지 않는다" in note, note)


def t_finish_lightweight_note_failure_1198(tmp):
    """#1198 T3 — 경량 노트 실패는 problems 로, 마감의 나머지(닫기)는 그대로 간다."""
    repo, iss, base, end = started(tmp)
    led = tmp / "ledger"
    _light_ledger(led)

    def noter(iid, *, notes, status_name="", done_ratio=None):
        if notes.startswith(IF.LIGHTWEIGHT_NOTE):
            return "[주의] 레드마인 갱신 실패 — HTTP 500"
        return iss.note(iid, notes=notes, status_name=status_name, done_ratio=done_ratio)
    r = IF.finish(7, confirm=True, repo=repo, noter=noter, getter=_light_issue().get, review_root=twin(tmp),
                  ledger_root=led)
    check("경량 노트 실패 → problems · 나머지 진행", not r["ok"] and "경량 마감 노트" in r["why"]
          and r.get("closed") is True and sh(tmp / "origin.git", "rev-parse", "main") == end
          and "lightweight_note" not in r["done"], str(r)[:400])


def _no_real_twin(*a, **k):
    raise AssertionError("테스트가 운영 잠금 위치(default_root)를 불렀다")


def _no_code_live(when: str):
    """`#1241` — verify 분류 · 체크리스트 C1 충족 · C2 「실측 대기 — 실측: <when>」 인 일감의 getter."""
    ck = checklist_issue(("구현", "실물 확인"))
    PT.transition(1, "C1", "충족", "커밋 abc1234 · 검사 rc0", getter=ck.get, updater=ck.update)
    PT.transition(1, "C2", "실측 대기", f"대역 통과 · 실측: {when}", user_answer="1", getter=ck.get, updater=ck.update)
    note = {"notes": "[ax:interview step=classify category=verify v=1]\n분류", "created_on": "t"}

    def get(iid):
        got = ck.get(iid)
        return {**got, "journals": list(got.get("journals") or []) + [note]}
    return get


def t_finish_no_code_live_1241(tmp):
    """`#1241` — 코드 무변경 마감 본 실행(confirm=True)의 실측 점유 · 인계 · 해제 실패 시 인계 미소비."""
    hook = lambda n, logf=None: {"ok": True}      # noqa: E731

    sub = tmp / "hold"
    sub.mkdir()
    repo, lk = make_repo(sub), sub / "lk"
    iss = Classified(SPEC + PLAN, "verify")
    IF.start(7, repo=repo, getter=iss.get, noter=iss.note, lock_root=lk)
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, getter=_no_code_live("마감 뒤"), review_root=twin(sub),
                  lock_root=lk, map_hook=hook)
    held = IL.verifying(lk)
    check("[중요] #1241 무변경 본 실행 · 마감 뒤 실측 → 실측 점유 · 닫힘", r["ok"] and r.get("no_code") and r["closed"]
          and r["verify_held"] and not r["lock_released"] and IL.current(lk) is None
          and [i["id"] for i in held.get(7, {}).get("items", [])] == ["C2"], str((r.get("done"), held))[:400])
    check("#1241 노트 잠금 문구 = 실측 점유(C2)", "잠금 실측 점유(C2)" in iss.notes[-1][0], iss.notes[-1][0][-300:])
    b = IL.acquire(lk, 8, branch="issue/8", start_rev="r")
    check("#1241 실측 점유 중 다른 일감 시작 거절", not b["ok"] and b.get("reason") == "verify_pending"
          and b.get("holder") == 7, str(b))

    sub = tmp / "handover"
    sub.mkdir()
    repo, lk = make_repo(sub), sub / "lk"
    iss = Classified(SPEC + PLAN, "verify")
    IF.start(7, repo=repo, getter=iss.get, noter=iss.note, lock_root=lk)
    IL.note_handover(lk, 7, 1193, [{"id": "C5", "item": "실측", "when": "#7"}])
    r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, getter=_no_code_live("#1300"), review_root=twin(sub),
                  lock_root=lk, map_hook=hook)
    held = IL.verifying(lk)
    note = iss.notes[-1][0]
    check("[중요] #1241 무변경 본 실행 · 「실측: #1300」 → 해제 · 넘김 장부", r["ok"] and r["closed"]
          and r["lock_released"] and not r["verify_held"]
          and [i["id"] for i in IL.peek_handover(lk, 1300)] == ["C2"], str((r.get("done"), r.get("why")))[:400])
    check("#1241 넘겨받은 #1193 C5 → #1193 실측 점유 · 넘겨받기 소비", [i["id"] for i in held.get(1193, {}).get("items", [])]
          == ["C5"] and IL.peek_handover(lk, 7) == [], str(held))
    check("#1241 노트에 넘김·차례 두 줄", "\n- 실측 넘김: C2 → #1300 마감 때 실측 차례" in note
          and "\n- #1193 C5 실측 차례" in note, note[-400:])

    sub = tmp / "fail"
    sub.mkdir()
    repo, lk = make_repo(sub), sub / "lk"
    iss = Classified(SPEC + PLAN, "verify")
    IF.start(7, repo=repo, getter=iss.get, noter=iss.note, lock_root=lk)
    IL.note_handover(lk, 7, 1193, [{"id": "C5", "item": "실측", "when": "#7"}])
    with patch.object(IL, "release", lambda *a, **k: {"ok": False, "why": "대역 해제 실패"}):
        r = IF.finish(7, confirm=True, repo=repo, noter=iss.note, getter=iss.get, review_root=twin(sub),
                      lock_root=lk, map_hook=hook)
    note = iss.notes[-1][0]
    check("[중요] #1241 무변경 본 실행 · 해제 실패 → 열어 둠 · problems", not r["ok"] and not r["closed"]
          and not r["lock_released"] and "대역 해제 실패" in r["why"] and r["map"] is None, str(r)[:400])
    check("#1241 노트 「해제 실패」·「열어 둔다」 · 「완료」 아님", "잠금 해제 실패 — 대역 해제 실패" in note
          and "열어 둔다" in note and iss.notes[-1][1] != "완료", str(iss.notes[-1])[-300:])
    check("[중요] #1241 해제 실패 → 넘겨받을 실측 미소비 · 잠금 그대로", len(IL.peek_handover(lk, 7)) == 1
          and IL.verifying(lk) == {} and (IL.current(lk) or {}).get("issue_id") == 7, str(IL.current(lk)))


def main() -> int:
    IL.default_root = _no_real_twin       # 대역 실행은 실 트윈 잠금을 절대 건드리지 않는다
    for fn in (t_plan_needed_refuses, t_no_spec_refuses, t_happy_path,
               t_status_kept_when_not_new, t_dirty_refuses, t_not_on_main_refuses,
               t_ahead_of_origin_refuses, t_existing_branch_elsewhere_refuses,
               t_redmine_failure_rolls_back, t_read_failure,
               t_finish_preview_writes_nothing, t_finish_preview_handover_1200, t_finish_no_code_handover_1200, t_finish_preview_no_lock_record_1265,
               t_finish_checklist, t_finish_confirm, t_finish_map_hook, t_finish_refusals,
               t_finish_fixes_1169, t_finish_no_trailer_1169, t_finish_review_items_1176,
               t_finish_review_items_absent_1176,
               t_finish_tree_never_reverts, t_old_finish_sequence_rewrites_tree,
               t_finish_main_in_other_worktree, t_finish_worktree_query_failure,
               t_finish_switch_failure_preserves_branch,
               t_finish_no_commits, t_finish_no_code_verify, t_finish_no_code_live_1241, t_finish_origin_moved, t_finish_behind_1058, t_finish_merge_main_1058, t_finish_merge_abort_fail_1265, t_finish_push_rejected,
               t_finish_register_failure_reported, t_finish_injected_without_root,
               t_git_stderr_not_in_value,
               t_start_noter_exception_rolls_back, t_start_getter_exception, t_review_link_gate_start_1268,
               t_start_status_read_exception_still_records, t_finish_noter_exception_reports,
               t_start_already_merge_base_failure, t_log_unserializable,
               t_lock_busy_names_holder, t_lock_already_on_branch, t_legacy_branch_gets_tracked,
               t_legacy_branch_busy_refused, t_pause_resume_cycle, t_resume_note_failure_undoes,
               t_resume_dirty_refused, t_pause_refusals, t_pause_note_failure_keeps_paused,
               t_pause_switch_failure_relocks, t_cancel_preview_and_keep, t_cancel_paused_delete,
               t_cancel_dirty_and_note_failure, t_finish_lock_rules, t_finish_releases_lock_and_legacy,
               t_finish_register_failure_keeps_lock, t_finish_link_failure_still_releases,
               t_finish_link_picks_existing_items,
               t_new_branch_acquire_race_rolls_back, t_paused_without_branch_refused,
               t_corrupt_lock_refuses, t_default_repo_is_operational_checkout,
               t_sealed_repo_start_refused, t_sealed_repo_finish_refused,
               t_wt_full_cycle, t_wt_refusals, t_wt_redmine_failure_undoes, t_wt_cancel_removes_worktree, t_wt_cancel_detached_refuses, t_wt_pause_remove_failure_reports_worktree_970,
               t_workspace_operational_refusals, t_start_requires_mcp_client,
               t_authors_reach_track_round, t_unknown_client_warns,
               t_finish_lightweight_1198, t_finish_lightweight_note_failure_1198, t_finish_lightweight_no_code_1263,
               t_finish_lightweight_no_code_note_failure_1299,
               t_finish_structure_1138, t_finish_structure_failure_1138, t_finish_structure_default_hook_1138, t_finish_health_ask_1282, t_health_ask_paths_1306,
               t_structure_report_one_line_1260, t_structure_default_hook_note_on_summary_1260):
        run(fn)
    for tpl in _TPL:
        shutil.rmtree(tpl, ignore_errors=True)
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_issue_flow: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
