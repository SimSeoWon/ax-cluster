"""일감 흐름의 인프라 쪽(`#884` T6) — `.33` 요청자가 8101 로 부르는 `infra_*` 계약 테스트.

[중요] 대부분은 git 이 없다 — 요청자가 보낸 값(브랜치·리비전·해시)만으로 플랜·잠금·마감 추적·노트가 마스터 로컬
흐름과 같은 규칙으로 도는가. `t_verify`(`#933`)만 **임시 git 저장소**를 실제로 만들어 마감 범위 검증을 본다. 잠금·추적은 **임시 트윈 루트**(lock_root)에, Redmine 은 대역(getter/noter)이다.
실 Redmine·실 트윈을 두드리지 않는다.

    .venv/bin/python master/test_issue_infra.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import issue_infra as INF                  # noqa: E402
from master import issue_lock as IL                    # noqa: E402
from master.context_synth import issue_track as IT     # noqa: E402
from master.test_issue_flow import Issue, PLAN, SPEC, checklist_issue   # noqa: E402
from master import plan_tools as PT                    # noqa: E402

PASS = FAIL = 0
P = "Game"
R1, R2, R3, R4 = "1" * 40, "2" * 40, "3" * 40, "4" * 40


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def run(fn):
    with tempfile.TemporaryDirectory() as d:
        fn(Path(d))


def t_project_and_input(tmp):
    iss = Issue(SPEC + PLAN)
    r = INF.infra_start("", 7, check_only=True, getter=iss.get, noter=iss.note, lock_root=tmp)
    check("프로젝트 없음 → 거절(project)", not r["ok"] and r["step"] == "project", str(r)[:200])
    r = INF.infra_start(P, "x", getter=iss.get, noter=iss.note, lock_root=tmp)
    check("일감 번호 아님 → 거절(input)", not r["ok"] and r["step"] == "input", str(r)[:200])
    r = INF.infra_pause(P, 7, noter=iss.note)
    check("pause — 대역에 lock_root 없음 → 거절(운영 잠금 안 건드림)", not r["ok"] and r["step"] == "lock", str(r)[:200])
    check("거절은 노트 0", iss.notes == [])


def t_start(tmp):
    lk = tmp / "twin"
    ev = tmp / "ev.jsonl"
    iss = Issue(SPEC)                                   # 플랜 없음
    r = INF.infra_start(P, 7, check_only=True, getter=iss.get, noter=iss.note, lock_root=lk)
    check("플랜 없음 → 거절(plan) · 노트 0", not r["ok"] and r["step"] == "plan" and not iss.notes, str(r)[:200])

    iss = Issue(SPEC + PLAN)
    r = INF.infra_start(P, 7, check_only=True, getter=iss.get, noter=iss.note, lock_root=lk, events_path=ev)
    check("check_only → ok · 판정 next · 잠금 free · 쓰기 0", r["ok"] and r["check_only"] and r["verdict"] == "next"
          and r["lock_state"] == "free" and not iss.notes and IL.current(lk) is None, str(r)[:300])
    r = INF.infra_start(P, 7, branch="issue/8", start_rev=R1, getter=iss.get, noter=iss.note, lock_root=lk)
    check("브랜치 이름 어긋남 → 거절(branch)", not r["ok"] and r["step"] == "branch" and not iss.notes, str(r)[:200])
    r = INF.infra_start(P, 7, branch="issue/7", start_rev="abc", getter=iss.get, noter=iss.note, lock_root=lk)
    check("start_rev 40자리 아님 → 거절(rev) · 잠금 없음", not r["ok"] and r["step"] == "rev"
          and IL.current(lk) is None and not iss.notes, str(r)[:200])
    r = INF.infra_start(P, 7, branch="issue/7", start_rev=R1.upper().replace("1", "A"), getter=iss.get,
                        noter=iss.note, lock_root=lk, events_path=ev)
    check("시작 → ok · 잠금 acquired · 노트에 리비전 · 신규→진행",
          r["ok"] and r["lock"] == "acquired" and (IL.current(lk) or {}).get("issue_id") == 7
          and "a" * 40 in iss.notes[-1][0] and iss.notes[-1][1] == "진행", str(r)[:300])
    check("잠금 기록의 브랜치·리비전", (IL.current(lk) or {}).get("branch") == "issue/7"
          and (IL.current(lk) or {}).get("start_rev") == "a" * 40, str(IL.current(lk)))
    steps = [json.loads(x)["step"] for x in ev.read_text().splitlines()]
    check("단계 로그(jsonl)", steps[-4:] == ["plan", "lock", "redmine", "lock"] and "check" in steps, str(steps))
    n0 = len(iss.notes)
    r = INF.infra_start(P, 7, branch="issue/7", start_rev=R2, getter=iss.get, noter=iss.note, lock_root=lk)
    check("재호출(같은 N 활성) → already · 노트 추가 없음 · 리비전 다름 경고",
          r["ok"] and r["already"] and len(iss.notes) == n0 and r["start_rev"] == "a" * 40
          and "warning" in r, str(r)[:300])

    other = Issue(SPEC + PLAN)
    r = INF.infra_start(P, 8, check_only=True, getter=other.get, noter=other.note, lock_root=lk)
    check("다른 일감 활성 → check_only 도 거절(lock · holder)", not r["ok"] and r["step"] == "lock"
          and r.get("holder") == 7 and "#7 작업이 진행 중이다" in r["why"], str(r)[:300])
    check("거절 응답에 project", r.get("project") == P)

    fail = Issue(SPEC + PLAN, answer="[주의] 레드마인 실패")
    IL.release(lk, 7, op="cancel")
    r = INF.infra_start(P, 9, branch="issue/9", start_rev=R3, getter=fail.get, noter=fail.note, lock_root=lk)
    check("노트 실패 → 거절(redmine) · 잠금 안 잡음", not r["ok"] and r["step"] == "redmine"
          and IL.current(lk) is None, str(r)[:300])


def t_pause_resume(tmp):
    lk = tmp / "twin"
    iss = Issue(SPEC + PLAN)
    INF.infra_start(P, 7, branch="issue/7", start_rev=R1, getter=iss.get, noter=iss.note, lock_root=lk)
    r = INF.infra_pause(P, 7, end="zz", noter=iss.note, lock_root=lk)
    check("보류 end 형식 오류 → 거절(rev) · 잠금 그대로", not r["ok"] and r["step"] == "rev"
          and (IL.current(lk) or {}).get("issue_id") == 7, str(r)[:200])
    r = INF.infra_pause(P, 7, end=R2, noter=iss.note, lock_root=lk)
    check("보류 → ok · 잠금 비고 보류 · 노트", r["ok"] and IL.current(lk) is None and 7 in IL.paused(lk)
          and "보류" in iss.notes[-1][0] and R2 in iss.notes[-1][0], str(r)[:300])
    r = INF.infra_pause(P, 7, noter=iss.note, lock_root=lk)
    check("보류 중 다시 보류 → 거절(lock)", not r["ok"] and r["step"] == "lock", str(r)[:200])

    r = INF.infra_finish(P, 7, base=R1, end=R2, hashes=[R2], noter=iss.note, lock_root=lk)
    check("보류 중 finish → 거절(lock)", not r["ok"] and r["step"] == "lock" and "보류" in r["why"], str(r)[:200])

    r = INF.infra_start(P, 7, check_only=True, getter=iss.get, noter=iss.note, lock_root=lk)
    check("check_only — lock_state paused · 보류 기록", r["ok"] and r["lock_state"] == "paused"
          and r["paused"]["start_rev"] == R1, str(r)[:300])
    fail = Issue(SPEC + PLAN, answer="[주의] 실패")
    r = INF.infra_start(P, 7, branch="issue/7", start_rev=R1, getter=fail.get, noter=fail.note, lock_root=lk)
    check("재개 노트 실패 → 다시 보류(relocked)", not r["ok"] and r["step"] == "redmine" and r["relocked"]
          and IL.current(lk) is None and 7 in IL.paused(lk), str(r)[:300])
    r = INF.infra_start(P, 7, branch="issue/7", start_rev=R3, getter=iss.get, noter=iss.note, lock_root=lk)
    check("재개 → resumed · 잠금 기록 리비전 유지 · 재개 노트", r["ok"] and r["resumed"] and r["start_rev"] == R1
          and (IL.current(lk) or {}).get("issue_id") == 7 and "재개" in iss.notes[-1][0], str(r)[:300])


def t_finish(tmp):
    lk = tmp / "twin"
    iss = Issue(SPEC + PLAN)
    INF.infra_start(P, 7, branch="issue/7", start_rev=R1, getter=iss.get, noter=iss.note, lock_root=lk)
    bad = [
        ("base 형식", dict(base="x", end=R3, hashes=[R2, R3])),
        ("해시 없음", dict(base=R1, end=R3, hashes=[])),
        ("해시 형식", dict(base=R1, end=R3, hashes=["zz", R3])),
        ("마지막 ≠ end", dict(base=R1, end=R3, hashes=[R3, R2])),
        ("base 가 목록 안", dict(base=R1, end=R3, hashes=[R1, R3])),
        ("subjects 수 다름", dict(base=R1, end=R3, hashes=[R2, R3], subjects=["a"])),
    ]
    n0 = len(iss.notes)
    for label, kw in bad:
        r = INF.infra_finish(P, 7, noter=iss.note, lock_root=lk, **kw)
        check(f"finish {label} → 거절(span)", not r["ok"] and r["step"] == "span", str(r)[:200])
    check("span 거절은 노트·추적·잠금 변화 0", len(iss.notes) == n0 and not IT.state_path(lk).exists()
          and (IL.current(lk) or {}).get("issue_id") == 7)

    def reg_fail(root, n, **kw):
        return {"ok": False, "reason": "bad_sha", "why": "대역 거절"}
    r = INF.infra_finish(P, 7, base=R1, end=R3, hashes=[R2, R3], noter=iss.note, register=reg_fail, lock_root=lk)
    check("등록 실패 → ok False · 잠금 유지 · 노트에 실패·유지", not r["ok"] and not r["registered"]
          and (IL.current(lk) or {}).get("issue_id") == 7 and "등록 실패" in iss.notes[-1][0]
          and "유지" in iss.notes[-1][0], str(r)[:300])
    check("#889 등록 실패 → 닫지 않는다(노트만 · 열어 둔다)", iss.notes[-1][1] == "" and r.get("closed") is False
          and "일감 상태: 열어 둔다" in iss.notes[-1][0], str((iss.notes[-1][1], r.get("closed"))))

    r = INF.infra_finish(P, 7, base=R1.upper(), end=R3, hashes=[R2, R3], subjects=["첫 커밋", "둘째\n본문"],
                         noter=iss.note, lock_root=lk)
    note = iss.notes[-1][0]
    check("finish → ok · 등록 · 잠금 해제", r["ok"] and r["registered"] and r["round"] == 1 and r["lock_released"]
          and IL.current(lk) is None and not IL.is_tracked(lk, 7), str(r)[:400])
    rnd = IT.current(lk, 7) or {}
    check("마감 추적 — 프로젝트·범위·해시 순서", rnd.get("project") == P and rnd.get("base") == R1
          and rnd.get("end") == R3 and [h["sha"] for h in rnd.get("hashes", [])] == [R2, R3], str(rnd)[:300])
    check("노트 — 로컬 finish 와 같은 틀(리뷰 요청·범위·커밋 제목·추적·잠금)",
          note.startswith(f"리뷰 요청: `{R1}..{R3}` (커밋 2건)") and "첫 커밋" in note and "둘째" in note
          and "본문" not in note and "마감 추적: 라운드 1 에 해시 2개 등록" in note
          and "일감 잠금: 해제(finish)" in note and INF.REMOTE_DELETED in note, note)
    check("done 순서", r["done"] == ["register", "link", "release", "close", "redmine"], str(r["done"]))
    check("#889 등록 성공 → 「완료」·100 · closed", iss.notes[-1][1] == "완료" and iss.ratios[-1] == 100
          and r.get("closed") is True and "일감 상태: 「완료」·100" in note, str((iss.notes[-1][1], r.get("closed"))))

    class Refuse(Issue):
        def note(self, iid, *, notes, status_name="", done_ratio=None):
            super().note(iid, notes=notes, status_name=status_name, done_ratio=done_ratio)
            return "[주의] 레드마인 #7 완료 거절 — 대역" if status_name else "레드마인 #7 갱신 (notes)"
    rf = Refuse(SPEC + PLAN)
    lk2 = tmp / "twin2"
    INF.infra_start(P, 7, branch="issue/7", start_rev=R1, getter=rf.get, noter=rf.note, lock_root=lk2)
    r = INF.infra_finish(P, 7, base=R1, end=R3, hashes=[R2, R3], noter=rf.note, lock_root=lk2)
    check("#889 닫기 거절 → 노트만 다시 · problems · closed False", not r["ok"] and r.get("closed") is False
          and len(rf.notes) >= 2 and rf.notes[-1][1] == "" and "닫기 실패" in rf.notes[-1][0]
          and "Redmine 닫기" in r["why"] and "redmine" in r["done"], str(r)[:400])
    r = INF.infra_finish(P, 7, base=R1, end=R3, hashes=[R2, R3], noter=iss.note, lock_root=lk)
    check("같은 범위 재호출 → already · 잠금 기록 없음 경고로 진행", r["registered"]
          and "이미 등록" in " ".join(r["log"]) and any("잠금 기록 없음" in x for x in r["log"]), str(r)[:300])

    other = Issue(SPEC + PLAN)
    INF.infra_start(P, 8, branch="issue/8", start_rev=R1, getter=other.get, noter=other.note, lock_root=lk)
    r = INF.infra_finish(P, 7, base=R1, end=R3, hashes=[R2, R3], noter=iss.note, lock_root=lk)
    check("다른 일감 활성 중 finish → 거절(lock · holder)", not r["ok"] and r["step"] == "lock"
          and r.get("holder") == 8, str(r)[:200])


def _mkrepo(root: Path):
    """임시 저장소 — main 에 c1·c2·c3, main 밖 가지에 side. `(git 실행기, c1, c2, c3, side)`."""
    root.mkdir(parents=True)
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
           "PATH": __import__("os").environ.get("PATH", "")}

    def g(*a):
        return subprocess.run(["git", "-C", str(root), *a], capture_output=True, text=True, env=env,
                              check=True).stdout.strip()
    g("init", "-q", "-b", "main")
    out = []
    for name in ("첫 커밋", "둘째 커밋", "셋째 커밋"):
        (root / "f.txt").write_text(name, encoding="utf-8")
        g("add", "f.txt")
        g("commit", "-q", "-m", name)
        out.append(g("rev-parse", "HEAD"))
    g("checkout", "-q", "-b", "side", out[0])
    (root / "s.txt").write_text("side", encoding="utf-8")
    g("add", "s.txt")
    g("commit", "-q", "-m", "가지 커밋")
    side = g("rev-parse", "HEAD")
    g("checkout", "-q", "main")
    gd = root / ".git"
    return (lambda *a: INF._run_git(gd, *a)), out[0], out[1], out[2], side


def t_finish_checklist(tmp):
    """#963 T4 — .33 경로(infra_finish)도 미확인이면 멈춘다 · 잠금·추적·노트 무변경."""
    lk = tmp / "twin"
    iss = Issue(SPEC + PLAN)
    INF.infra_start(P, 7, branch="issue/7", start_rev=R1, getter=iss.get, noter=iss.note, lock_root=lk)
    ck = checklist_issue(("마감 경로 멈춤",))
    n0 = len(iss.notes)
    r = INF.infra_finish(P, 7, base=R1, end=R2, hashes=[R2], noter=iss.note, getter=ck.get, lock_root=lk)
    check(".33 미확인 → 거절(checklist)", not r["ok"] and r["step"] == "checklist" and r.get("project") == P
          and r["checklist"]["pending"] == [{"id": "C1", "item": "마감 경로 멈춤"}], str(r)[:300])
    check(".33 거절 → 잠금 유지 · 추적·노트 0", (IL.current(lk) or {}).get("issue_id") == 7
          and not IT.state_path(lk).exists() and len(iss.notes) == n0)
    PT.transition(1, "C1", "충족", "관측: 두 경로 멈춤 확인", getter=ck.get, updater=ck.update)
    r = INF.infra_finish(P, 7, base=R1, end=R2, hashes=[R2], noter=iss.note, getter=ck.get, lock_root=lk,
                         check_only=True)
    check(".33 표시 뒤 → 진행(check_only ok)", r["ok"], str(r)[:300])


def t_finish_pending_live_1060(tmp):
    """#1060 — 실측 대기는 마감을 막지 않고 로그·「리뷰 요청」 노트에 목록으로 남는다(두 경로 공용 부품)."""
    ck = checklist_issue(("단위 검사", "실물 확인"))
    PT.transition(1, "C1", "충족", "커밋 abc1234 · 검사 rc0", getter=ck.get, updater=ck.update)
    PT.transition(1, "C2", "실측 대기", "대역 통과 · 실측: 마감 뒤", user_answer="1", getter=ck.get, updater=ck.update)
    lines, found = [], {}
    bad = INF.checklist_gate(1, getter=ck.get, injected=True, log=lambda s, m: lines.append(f"{s} {m}"), found=found)
    check("[중요] 실측 대기만 남음 → 관문 통과", bad is None, str(bad))
    check("관문 로그에 실측 대기 목록", any("실측 대기 1건: C2(마감 뒤)" in x for x in lines), str(lines))
    check("found 에 목록", [x["id"] for x in found.get("live", [])] == ["C2"], str(found))
    note = INF._finish_note("상태", base=R1, end=R2, commits=[f"{R2} 수정"], branch="issue/1", deleted="",
                            track="t", lock="l", fixes=None, live=found["live"])
    check("[중요] 리뷰 요청 노트 끝에 실측 대기 줄", note.rstrip().endswith(
        "실측 대기 1건: C2(마감 뒤) — 실측 뒤 plan_transition 으로 충족(실물 근거)"), note[-200:])
    plain = INF._finish_note("상태", base=R1, end=R2, commits=[f"{R2} 수정"], branch="issue/1", deleted="",
                             track="t", lock="l", fixes=None)
    check("목록 없으면 노트에 실측 줄 없음", "실측 대기" not in plain)
    with tempfile.TemporaryDirectory() as d:          # 마감 뒤 — 다른 일감이 잠금을 잡아도 충족 전이는 된다
        IL.acquire(Path(d), 9, branch="issue/9", start_rev="r")
        out = PT.transition(1, "C2", "충족", "마감 뒤 실물 확인 — 장부 answered", getter=ck.get, updater=ck.update,
                            lock_root=Path(d))
        check("[중요] 마감 뒤 실측 대기→충족(잠금 무관)", out["ok"] and out["from"] == "실측 대기", str(out))


def t_verify(tmp):
    """`#933` — 마감 범위를 git 에서 확인·도출한다. 실제 임시 저장소."""
    git, c1, c2, c3, side = _mkrepo(tmp / "repo")
    got = INF.verify_span(git, base=c1, end=c3)
    check("verify_span — 해시·제목을 git 에서 구한다(오래된 것부터)", got["hashes"] == [c2, c3]
          and got["subjects"] == ["둘째 커밋", "셋째 커밋"], str(got))
    check("verify_span — 보고 해시가 같으면 통과", INF.verify_span(git, base=c1, end=c3, hashes=[c2, c3])["hashes"] == [c2, c3])
    check("verify_span — refs/heads/ 접두 브랜치·대문자 해시도 정규화해 통과",
          INF.verify_span(git, base=c1.upper(), end=c3.upper(),
                          hashes=[c2.upper(), c3.upper()], branch="refs/heads/main")["hashes"] == [c2, c3])

    def kind(**kw):
        try:
            INF.verify_span(kw.pop("g", git), **kw)
        except INF.SpanError as x:
            return x.kind, x.why
        return "", ""
    fake = c3[:7] + "f5ad081c7847c50a2718104d41fa9a5e8"        # `#929` — 앞 7자만 실제인 해시
    k, why = kind(base=c1, end=fake)
    check("🔴 #929 재현 — 앞 7자만 같은 없는 해시 → mismatch", k == "mismatch" and "없는 커밋" in why, why)
    check("없는 base → mismatch", kind(base=R1, end=c3)[0] == "mismatch")
    check("보고 해시 목록이 다르다 → mismatch", kind(base=c1, end=c3, hashes=[c3])[0] == "mismatch")
    check("보고 해시 순서가 다르다 → mismatch", kind(base=c1, end=c3, hashes=[c3, c2])[0] == "mismatch")
    check("base 가 end 의 조상이 아니다 → mismatch", kind(base=c3, end=c1)[0] == "mismatch")
    k, why = kind(base=c1, end=side)
    check("end 가 main 밖 → mismatch(push 전)", k == "mismatch" and "도달 가능하지 않다" in why, why)
    check("base == end → mismatch(마칠 것 없음)", kind(base=c3, end=c3)[0] == "mismatch")
    nogit = lambda *a: INF._run_git(tmp / "없는저장소", *a)                     # noqa: E731
    check("저장소를 못 읽는다 → lookup", kind(g=nogit, base=c1, end=c3)[0] == "lookup")

    lk = tmp / "twin"
    iss = Issue(SPEC + PLAN)
    INF.infra_start(P, 7, branch="issue/7", start_rev=c1, getter=iss.get, noter=iss.note, lock_root=lk)
    n0 = len(iss.notes)
    for label, kw, vk in (
            ("없는 end", dict(base=c1, end=fake, hashes=[fake]), "mismatch"),
            ("해시 목록 불일치", dict(base=c1, end=c3, hashes=[c3]), "mismatch"),
            ("main 밖 end", dict(base=c1, end=side), "mismatch"),
            ("조회 실패", dict(base=c1, end=c3, git=nogit), "lookup")):
        r = INF.infra_finish(P, 7, noter=iss.note, lock_root=lk, **{"git": git, **kw})
        check(f"finish {label} → 거절(verify · {vk})", not r["ok"] and r["step"] == "verify"
              and r.get("verify") == vk, str(r)[:300])
    check("🔴 verify 거절은 노트·추적·잠금 변화 0", len(iss.notes) == n0 and not IT.state_path(lk).exists()
          and (IL.current(lk) or {}).get("issue_id") == 7)
    r = INF.infra_finish(P, 7, base=c1, end=c3, git=nogit, noter=iss.note, lock_root=lk)
    check("조회 실패 사유에 「등록하지 않는다」", "등록하지 않는다" in r.get("why", ""), r.get("why", ""))
    r = INF.infra_finish(P, 7, end=c3, hashes=[c1, c2, c3], noter=iss.note, lock_root=lk)
    check("base 생략 + 잠금 시작 리비전이 해시 목록 안 → 거절(span) · 노트·추적·잠금 무변경",
          not r["ok"] and r["step"] == "span" and "해시 목록 안에 있다" in r.get("why", "")
          and len(iss.notes) == n0 and not IT.state_path(lk).exists()
          and (IL.current(lk) or {}).get("issue_id") == 7, str(r)[:300])

    r = INF.infra_finish(P, 7, end=c3, check_only=True, git=git, noter=iss.note, lock_root=lk)
    check("check_only · base 생략 → 잠금의 시작 리비전 · git 도출 · 쓰기 0", r["ok"] and r["check_only"]
          and r["base"] == c1 and [c[:40] for c in r["commits"]] == [c2, c3] and r["verified"]
          and len(iss.notes) == n0 and not IT.state_path(lk).exists()
          and (IL.current(lk) or {}).get("issue_id") == 7, str(r)[:400])
    r = INF.infra_finish(P, 7, end=c3, git=git, noter=iss.note, lock_root=lk)
    note = iss.notes[-1][0]
    rnd = IT.current(lk, 7) or {}
    check("end 만으로 마감 → 등록 · 해시는 git 것", r["ok"] and r["registered"] and r["base"] == c1
          and [h["sha"] for h in rnd.get("hashes", [])] == [c2, c3] and IL.current(lk) is None, str(r)[:400])
    check("노트의 커밋 제목은 git 것", "둘째 커밋" in note and "셋째 커밋" in note
          and note.startswith(f"리뷰 요청: `{c1}..{c3}` (커밋 2건)"), note)
    check("로그 — 검증 대상·결과가 남는다", any("verify" in x and "git 에서 확인한다" in x for x in r["log"])
          and any("verify" in x and "git 에서 구함" in x for x in r["log"]), str(r["log"]))

    lk2 = tmp / "twin2"
    r = INF.infra_finish(P, 9, end=c3, git=git, noter=iss.note, lock_root=lk2)
    check("base 생략인데 잠금이 없다 → 거절(span)", not r["ok"] and r["step"] == "span"
          and "시작 리비전이 없다" in r["why"], str(r)[:300])
    r = INF.infra_finish(P, 9, base=c1, end=c3, check_only=True, git=git, noter=iss.note, lock_root=lk2)
    check("check_only · 잠금 없음 · base 명시 → 도출만", r["ok"] and r["check_only"] and not r["lock_held"]
          and [c[:40] for c in r["commits"]] == [c2, c3] and not IT.state_path(lk2).exists(), str(r)[:300])
    r = INF.infra_finish(P, 7, base=R1, end=R3, hashes=[R2, R3], noter=iss.note, lock_root=tmp / "twin3")
    check("대역 주입 + git 없음 → 검증 건너뜀을 로그에 남긴다",
          any("git 검증 미사용" in x for x in r["log"]), str(r["log"]))


def t_span_source():
    """운영 경로의 저장소 해석 — 못 풀면 lookup 으로 거절(fail-closed)."""
    try:
        INF.span_source("등록되지-않은-프로젝트-933")
        ok = False
    except INF.SpanError as x:
        ok = x.kind == "lookup"
    check("span_source — 미등록 프로젝트 → SpanError(lookup)", ok)


def t_requester(tmp):
    """🔴 `#931` — `requester: master` 프로젝트는 네 호출 모두 거절 · 잠금·추적·노트 무변경 · 설정 못 읽으면 거절."""
    import os
    iss = Issue(SPEC + PLAN)
    lk = tmp / "twin"
    yes, no = (lambda p: True), (lambda p: False)

    def boom(p):
        raise OSError("설정 없음")
    tools = {"start": "issue_start_tool", "finish": "issue_finish_tool", "pause": "issue_pause_tool",
             "cancel": "issue_cancel_tool"}

    def calls(chk, root):
        return {
            "start": INF.infra_start(P, 7, branch="issue/7", start_rev=R1, getter=iss.get, noter=iss.note,
                                     lock_root=root, requester_check=chk),
            "start(check_only)": INF.infra_start(P, 7, check_only=True, getter=iss.get, noter=iss.note,
                                                 lock_root=root, requester_check=chk),
            "finish": INF.infra_finish(P, 7, base=R1, end=R3, hashes=[R2, R3], noter=iss.note, lock_root=root,
                                       requester_check=chk),
            "finish(check_only)": INF.infra_finish(P, 7, base=R1, end=R3, check_only=True, noter=iss.note,
                                                   lock_root=root, requester_check=chk),
            "pause": INF.infra_pause(P, 7, end=R2, noter=iss.note, lock_root=root, requester_check=chk),
            "cancel": INF.infra_cancel(P, 7, confirm=True, noter=iss.note, lock_root=root, requester_check=chk),
        }
    for name, r in calls(yes, lk).items():
        op = name.split("(")[0]
        check(f"🔴 #931 master 요청자 {name} → 거절(requester) · ax-projects 도구 안내",
              r["ok"] is False and r["step"] == "requester" and f"ax-projects:{tools[op]}" in r["why"]
              and r.get("requester") == "master", str(r)[:300])
    check("🔴 #931 거절은 노트 0 · 잠금 파일 없음 · 추적 없음", iss.notes == [] and not IL.state_path(lk).exists()
          and IT.current(lk, 7) is None, f"{iss.notes} {IL.state_path(lk).exists()}")
    for name, r in calls(boom, lk).items():
        check(f"#931 설정 못 읽음 {name} → 거절(requester · fail-closed)",
              r["ok"] is False and r["step"] == "requester" and "못 읽었다" in r["why"], str(r)[:300])
    check("#931 설정 못 읽음도 노트 0 · 잠금 없음", iss.notes == [] and not IL.state_path(lk).exists())
    # 이미 잡힌 잠금(마스터 정규 경로가 잡은 것과 같은 모양)도 이 표면으로는 못 건드린다
    lk2 = tmp / "twin2"
    r = INF.infra_start(P, 7, branch="issue/7", start_rev=R1, getter=iss.get, noter=iss.note, lock_root=lk2,
                        requester_check=no)
    check("#931 요청자가 master 아님 → 종전대로 시작(잠금·노트)", r["ok"] and IL.current(lk2)["issue_id"] == 7
          and any("requester.통과" in x.replace(": 요청자 판정", ".통과") or "requester:" in x for x in r["log"]),
          str(r)[:300])
    before, n_notes = IL.state_path(lk2).read_text(encoding="utf-8"), len(iss.notes)
    got = calls(yes, lk2)
    check("🔴 #931 활성 잠금이 있어도 네 호출 거절 · 잠금 파일 바이트 동일 · 노트 무변경",
          all(r["ok"] is False and r["step"] == "requester" for r in got.values())
          and IL.state_path(lk2).read_text(encoding="utf-8") == before and len(iss.notes) == n_notes
          and IT.current(lk2, 7) is None)
    r = INF.infra_start(P, 7, check_only=True, getter=iss.get, noter=iss.note, lock_root=lk2)
    check("대역 주입 실행이 requester_check 를 안 주면 판정을 건너뛴다(운영 설정을 읽지 않는다)",
          r["ok"] and not any("requester" in x for x in r["log"]), str(r)[:200])
    # 운영 판정 — 실제 config.yaml 을 읽는다
    proots = tmp / "projects"
    for n in ("Mine", "Game", "Broken"):
        (proots / n).mkdir(parents=True)
    (proots / "projects.yaml").write_text("version: 1\nactive: Mine\nprojects:\n- Mine\n- Game\n- Broken\n",
                                          encoding="utf-8")
    (proots / "Mine" / "config.yaml").write_text("version: 1\nname: Mine\nrequester: master\n", encoding="utf-8")
    (proots / "Game" / "config.yaml").write_text("version: 1\nname: Game\n", encoding="utf-8")
    old = os.environ.get("AX_PROJECTS_ROOT")
    os.environ["AX_PROJECTS_ROOT"] = str(proots)
    try:
        check("#931 requester_is_master — `requester: master` → 참", INF.requester_is_master("Mine") is True)
        check("#931 requester_is_master — requester 없음 → 거짓", INF.requester_is_master("Game") is False)
        try:
            INF.requester_is_master("Broken")
            raised = False
        except Exception:                               # noqa: BLE001
            raised = True
        check("#931 requester_is_master — config 없음 → 예외(호출자가 거절)", raised)
        r = INF.infra_start("Mine", 7, check_only=True, getter=iss.get, noter=iss.note,
                            lock_root=tmp / "twin3", requester_check=INF.requester_is_master)
        check("🔴 #931 실제 설정으로 거절 — Mine(requester: master)", r["ok"] is False and r["step"] == "requester",
              str(r)[:200])
        r = INF.infra_start("Broken", 7, check_only=True, getter=iss.get, noter=iss.note,
                            lock_root=tmp / "twin3", requester_check=INF.requester_is_master)
        check("#931 실제 설정 못 읽음 → 거절", r["ok"] is False and r["step"] == "requester", str(r)[:200])
        r = INF.infra_start("Game", 7, check_only=True, getter=iss.get, noter=iss.note,
                            lock_root=tmp / "twin3", requester_check=INF.requester_is_master)
        check("#931 실제 설정 — Game(요청자 작업장) → 통과", r["ok"] is True, str(r)[:200])
    finally:
        if old is None:
            os.environ.pop("AX_PROJECTS_ROOT", None)
        else:
            os.environ["AX_PROJECTS_ROOT"] = old
    from master import issue_remote                     # #1239 — 원격 공통 준비는 issue_remote 로 옮겼다
    src = Path(issue_remote.__file__).read_text(encoding="utf-8")
    i = src.index("def _remote_setup(")
    body = src[i:src.index("\ndef ", i + 10) if "\ndef " in src[i + 10:] else len(src)]
    check("🔴 #931 운영 실행(대역 아님)의 기본 판정은 requester_is_master 다",
          "(None if injected else requester_is_master)" in body)
    check("🔴 #931 판정이 잠금 위치를 풀기 전에 온다", body.index("requester_gate(") < body.index("resolve_lock("))


def t_cancel(tmp):
    lk = tmp / "twin"
    iss = Issue(SPEC + PLAN)
    r = INF.infra_cancel(P, 7, branch_exists=False, noter=iss.note, lock_root=lk)
    check("잠금도 브랜치도 없음 → 거절", not r["ok"] and r["step"] == "lock", str(r)[:200])
    INF.infra_start(P, 7, branch="issue/7", start_rev=R1, getter=iss.get, noter=iss.note, lock_root=lk)
    before = IL.state_path(lk).read_text()
    n0 = len(iss.notes)
    commits = [f"{R2} 하나", f"{R3} 둘"]
    r = INF.infra_cancel(P, 7, commits=commits, local_only=[R3], delete_branch=True, noter=iss.note, lock_root=lk)
    check("미리보기 → 쓰기 0 · 경고(원격 없음)", r["ok"] and not r["confirmed"] and r["lock_state"] == "active"
          and IL.state_path(lk).read_text() == before and len(iss.notes) == n0 and "되살릴 수 없다" in r["warning"],
          str(r)[:300])
    fail = Issue(SPEC + PLAN, answer="[주의] 실패")
    r = INF.infra_cancel(P, 7, confirm=True, commits=commits, local_only=[R3], delete_branch=True,
                         noter=fail.note, lock_root=lk)
    check("노트 실패 → branch_delete_allowed False · 잠금은 해제됨", not r["ok"] and r["step"] == "redmine"
          and r["branch_delete_allowed"] is False and IL.current(lk) is None, str(r)[:300])
    INF.infra_start(P, 7, branch="issue/7", start_rev=R1, getter=iss.get, noter=iss.note, lock_root=lk)
    r = INF.infra_cancel(P, 7, confirm=True, commits=commits, local_only=[R3], delete_branch=True,
                         noter=iss.note, lock_root=lk)
    note = iss.notes[-1][0]
    check("승인 → 잠금 해제 · 노트(커밋·로컬에만·삭제) · 삭제 허용", r["ok"] and r["branch_delete_allowed"]
          and not IL.is_tracked(lk, 7) and "삭제(branch -D)" in note and "(로컬에만)" in note and "하나" in note,
          note)
    INF.infra_start(P, 7, branch="issue/7", start_rev=R1, getter=iss.get, noter=iss.note, lock_root=lk)
    r = INF.infra_cancel(P, 7, confirm=True, commits=commits, noter=iss.note, lock_root=lk)
    check("delete_branch 없음 → 유지 · 삭제 불허", r["ok"] and r["branch_delete_allowed"] is False
          and "유지" in iss.notes[-1][0], str(r)[:200])


def t_shared_with_local():
    """[중요] 로컬 흐름과 **같은 함수·같은 문장**이다 — 두 벌이 아니다."""
    from master import issue_flow as IF
    check("FINISH_NOTE 하나", IF.FINISH_NOTE is INF.FINISH_NOTE)
    check("START/PAUSE/RESUME/CANCEL 노트 하나", IF.START_NOTE is INF.START_NOTE and IF.PAUSE_NOTE is INF.PAUSE_NOTE
          and IF.RESUME_NOTE is INF.RESUME_NOTE and IF.CANCEL_NOTE is INF.CANCEL_NOTE)
    check("로그·거절·Redmine 호출 하나", IF._Log is INF.Log and IF._refuse is INF.refuse
          and IF._call_redmine is INF.call_redmine)
    import inspect
    src = inspect.getsource(IF)
    for fn in ("plan_gate", "lock_gate", "start_note", "resume_record", "finish_lock_check", "finish_record",
               "pause_lock", "pause_note", "cancel_state", "cancel_record", "finish_no_code_record"):
        check(f"issue_flow 가 INF.{fn} 를 부른다", f"INF.{fn}(" in src)
    for dup in ("IL.release(", "IL.acquire(lroot, n, branch=branch, start_rev=start_rev",
                "it.register(", "TRACK_OK.format("):
        check(f"issue_flow 에 기록 로직 사본이 없다: {dup}", dup not in src)


def t_finish_map_hook(tmp):
    """`#982` T5 — 맵 갱신 훅은 닫기가 성공한 뒤에만 불리고, 실패해도 마감을 되돌리거나 problems 에 넣지 않는다."""
    def ok_reg(root, n, **kw):
        return {"ok": True, "round": 1}

    def ok_link(root, n, logf=None):
        return {"ok": True, "linked": [], "untouched": []}

    def record(iss, hook, reg=ok_reg):
        log = INF.Log("finish", 7, tag="test")
        done, problems = [], []
        got = INF.finish_record(7, project=P, track_root_fn=lambda: tmp, lroot=INF.NO_LOCK, lock_held=False,
                                base=R1, end=R3, commits=[f"{R2} 첫", f"{R3} 둘"], branch="issue/7",
                                deleted="", register=reg, link=ok_link, noter=iss.note, log=log,
                                done=done, problems=problems, by="test", map_hook=hook)
        return got, done, problems, log.lines

    calls = []

    def hook(n, logf=None):
        calls.append(n)
        logf("대역 sync")
        return {"ok": True, "changed": True}
    got, done, problems, lines = record(Issue(SPEC + PLAN), hook)
    check("#982 닫힘 → 훅 1회 · done 에 map · 결과 실림", calls == [7] and "map" in done
          and got["map"] == {"ok": True, "changed": True} and not problems, str((calls, done, got.get("map"))))
    check("#982 훅 로그가 단계 로그에 남는다", any("map: 대역 sync" in x for x in lines), str(lines[-3:]))

    calls.clear()
    got, done, problems, _ = record(Issue(SPEC + PLAN), hook,
                                    reg=lambda root, n, **kw: {"ok": False, "reason": "x", "why": "대역"})
    check("#982 등록 실패(열어 둠) → 훅 안 부름", calls == [] and got["map"] is None and got["closed"] is False)

    def boom(n, logf=None):
        raise RuntimeError("레드마인 끊김")
    got, done, problems, lines = record(Issue(SPEC + PLAN), boom)
    check("#982 훅 예외 → 마감 그대로(closed) · problems 0 · map.ok False · [주의] 로그",
          got["closed"] is True and not problems and got["map"]["ok"] is False
          and "레드마인 끊김" in got["map"]["why"] and any("[주의] 맵 갱신 실패" in x for x in lines),
          str((got.get("map"), problems)))
    got, done, problems, lines = record(Issue(SPEC + PLAN), lambda n, logf=None: {"ok": True, "skipped": "노드 표지 없음"})
    check("#982 표지 없음 → 건너뜀 로그 · done 에 map 없음", "map" not in done
          and any("건너뜀 — 노드 표지 없음" in x for x in lines), str(lines[-2:]))
    got, *_ = record(Issue(SPEC + PLAN), None)
    check("#982 훅 없음 → map None(종전과 동일)", got["map"] is None and got["closed"] is True)


def t_finish_health_hook_1137(tmp):
    """`#1137` — 주간 목록 수집 훅은 등록 성공 때만 불리고, 실패해도 마감을 막지 않는다. 실제 훅은 트윈 루트에 범위를 쌓는다."""
    from master.batch import health

    def ok_link(root, n, logf=None):
        return {"ok": True, "linked": [], "untouched": []}

    def record(reg, hook):
        log = INF.Log("finish", 7, tag="test")
        done, problems = [], []
        got = INF.finish_record(7, project=P, track_root_fn=lambda: tmp, lroot=INF.NO_LOCK, lock_held=False,
                                base=R1, end=R3, commits=[f"{R2} 첫", f"{R3} 둘"], branch="issue/7",
                                deleted="", register=reg, link=ok_link, noter=Issue(SPEC + PLAN).note, log=log,
                                done=done, problems=problems, by="test", health_hook=hook)
        return got, problems, log.lines

    ok = lambda root, n, **kw: {"ok": True, "round": 1}
    got, problems, lines = record(ok, INF.default_health_hook)
    data = health.read_ledger(tmp)
    check("#1137 등록 성공 → 주간 목록에 범위 1건(일감·base·end)",
          [(r["issue"], r["base"], r["end"]) for r in data["ranges"]] == [(7, R1, R3)] and got["closed"] is True,
          str(data))
    calls = []
    record(lambda root, n, **kw: {"ok": False, "reason": "x", "why": "대역"},
           lambda *a, **k: calls.append(a))
    check("#1137 등록 실패 → 수집 안 함", calls == [])

    def boom(*a, **k):
        raise OSError("디스크")
    got, problems, lines = record(ok, boom)
    check("#1137 수집 예외 → 마감 그대로 · problems 0 · [주의] 로그",
          got["closed"] is True and not problems and any("주간 목록 수집 실패" in x for x in lines), str(lines[-3:]))


def t_finish_fixes_hook_1169(tmp):
    """`#1169` — 리뷰 지적 처리 훅: 등록 성공 때만 · 라운드 번호 전달 · 노트에 한 줄 · 실패는 problems 한 줄(마감 그대로)."""
    import inspect

    def ok_link(root, n, logf=None):
        return {"ok": True, "linked": [], "untouched": []}

    def record(reg, hook):
        log = INF.Log("finish", 7, tag="test")
        done, problems = [], []
        iss = Issue(SPEC + PLAN)
        got = INF.finish_record(7, project=P, track_root_fn=lambda: tmp, lroot=INF.NO_LOCK, lock_held=False,
                                base=R1, end=R3, commits=[f"{R2} 첫", f"{R3} 둘"], branch="issue/7",
                                deleted="", register=reg, link=ok_link, noter=iss.note, log=log,
                                done=done, problems=problems, by="test", fixes_hook=hook)
        return got, problems, iss.notes[-1][0], log.lines

    ok = lambda root, n, **kw: {"ok": True, "round": 3}
    seen = []

    def good(root, n, *, base, end, branch, round, logf):  # noqa: A002
        seen.append((n, base, end, branch, round))
        logf("대역 적용")
        return {"ok": True, "line": "리뷰 지적 처리(Fixes-Review): applied 2"}
    got, problems, note, lines = record(ok, good)
    check("#1169 훅 인자(일감·범위·브랜치·라운드) · 노트 끝 한 줄 · problems 0",
          seen == [(7, R1, R3, "issue/7", 3)] and note.endswith("리뷰 지적 처리(Fixes-Review): applied 2")
          and not problems and got["fixes"]["ok"] is True and got["closed"] is True, str((seen, note[-80:], problems)))
    check("#1169 훅 로그가 단계 로그에 남는다", any("fixes: 대역 적용" in x for x in lines), str(lines[-3:]))
    got, problems, note, _ = record(ok, lambda *a, **k: {"ok": False, "line": "리뷰 지적 처리: 충돌 1"})
    check("#1169 not ok → problems 한 줄 · 마감 그대로", got["closed"] is True
          and problems == ["리뷰 지적 처리: 충돌 1"], str(problems))

    def boom(*a, **k):
        raise OSError("디스크")
    got, problems, note, _ = record(ok, boom)
    check("#1169 훅 예외 → problems · 노트에 사유 · 마감 그대로", got["closed"] is True
          and problems and "디스크" in problems[0] and "디스크" in note, str(problems))
    seen.clear()
    got, problems, note, _ = record(lambda root, n, **kw: {"ok": False, "reason": "x", "why": "대역"}, good)
    check("#1169 등록 실패 → 훅 안 부름", seen == [] and got["fixes"] is None)
    got, problems, note, _ = record(ok, None)
    check("#1169 훅 없음 → fixes None · 노트 형식 종전과 같다", got["fixes"] is None
          and note.rstrip().splitlines()[-1].startswith("일감 상태:"), note[-120:])
    src = inspect.getsource(INF.infra_finish)
    check("#1171 infra_finish 는 운영 경로에서 범위 저장소 훅을 넘긴다", "infra_fixes_hook(src)" in src
          and "not injected" in src and "fixes_hook=fixes_hook" in src)


def t_imperative_free():
    """자동 경로 노트에 세션을 향한 명령형을 싣지 않는다(CLAUDE.md) — 「…하라·하세요·해라」."""
    texts = [INF.START_NOTE, INF.RESUME_NOTE, INF.PAUSE_NOTE, INF.CANCEL_NOTE, INF.FINISH_NOTE, INF.TRACK_OK,
             INF.TRACK_FAIL, INF.REMOTE_DELETED]
    for t in texts:
        check(f"명령형 없음: {t[:20]}", not any(x in t for x in ("하라", "하세요", "해라", "하십시오", "해 주세요")))



def t_infra_fixes_1171(tmp):
    """`#1171` — .33 마감(infra_finish)도 범위를 확인한 Gitea 저장소의 트레일러로 R 항목을 처리한다. 실제 bare 저장소."""
    import os
    from master.context_synth import fix_index as FX
    from master.test_issue_flow import _seed_review
    work, bare = tmp / "work", tmp / "bare.git"
    work.mkdir()
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}

    def g(*a, cwd=work):
        return subprocess.run(["git", "-C", str(cwd), *a], capture_output=True, text=True, env=env,
                              check=True).stdout.strip()
    g("init", "-q", "-b", "main")
    (work / "a.txt").write_text("a")
    g("add", "a.txt")
    g("commit", "-q", "-m", "기준")
    base = g("rev-parse", "HEAD")
    (work / "a.txt").write_text("b")
    g("add", "a.txt")
    g("commit", "-q", "-m", "fix a\n\n본문 언급 R1-2\n\nFixes-Review: R1-1, R1-3, R9-1")
    end = g("rev-parse", "HEAD")
    subprocess.run(["git", "clone", "-q", "--bare", str(work), str(bare)], check=True, env=env,
                   capture_output=True)
    git = lambda *a: INF._run_git(bare, *a)                                        # noqa: E731

    def setup(name):
        lk = tmp / name
        _seed_review(lk)
        FX.set_status(lk, "R1-3", "dismissed", note="오탐")
        iss = Issue(SPEC + PLAN)
        INF.infra_start(P, 7, branch="issue/7", start_rev=base, getter=iss.get, noter=iss.note, lock_root=lk)
        return lk, iss

    def state(lk, item):
        return (FX.load(lk)["status"].get(item) or {"state": "open"})

    hook = INF.infra_fixes_hook(bare)
    lk, iss = setup("twin")
    r = INF.infra_finish(P, 7, end=end, git=git, check_only=True, noter=iss.note, lock_root=lk, fixes_hook=hook)
    check("#1171 check_only → R 상태 쓰기 0", r["ok"] and state(lk, "R1-1")["state"] == "open", str(r)[:200])
    r = INF.infra_finish(P, 7, end=end, git=git, noter=iss.note, lock_root=lk, fixes_hook=hook)
    s1 = state(lk, "R1-1")
    check("#1171 마감 → R1-1 applied · 수정 커밋 · 브랜치 issue/7", s1["state"] == "applied"
          and s1.get("commit") == end and s1.get("branch") == "issue/7", str(s1))
    check("#1171 본문 언급 R1-2 무시 · dismissed R1-3 유지", state(lk, "R1-2")["state"] == "open"
          and state(lk, "R1-3")["state"] == "dismissed")
    note = iss.notes[-1][0]
    check("#1171 마감 노트 끝 줄 · 충돌·거절은 problems · 마감은 그대로",
          "리뷰 지적 처리(Fixes-Review)" in note.splitlines()[-1] and r["closed"] is True and r["ok"] is False
          and any("리뷰 지적 처리" in p for p in r["why"].split(" · ")), note[-200:] + " / " + r["why"][:200])
    items = {x["item"]: x["result"] for x in IT.current(lk, 7)["fixes"]["items"]}
    check("#1171 라운드 fixes 기록", items == {"R1-1": "applied", "R1-3": "conflict", "R9-1": "rejected"}, str(items))

    lk2, iss2 = setup("twin2")
    r = INF.infra_finish(P, 7, end=end, git=git, noter=iss2.note, lock_root=lk2)
    check("#1171 대역 주입 · 훅 미지정 → 기본 훅 없음 · R 상태 그대로", r["fixes"] is None
          and state(lk2, "R1-1")["state"] == "open", str(r.get("fixes")))

    lk3, iss3 = setup("twin3")
    r = INF.infra_finish(P, 7, end=end, git=git, noter=iss3.note, lock_root=lk3, fixes_hook=hook,
                         register=lambda root, n, **kw: {"ok": False, "reason": "x", "why": "대역"})
    check("#1171 등록 실패 → 훅 안 부름 · R 상태 그대로", r["fixes"] is None and state(lk3, "R1-1")["state"] == "open")

    # `#1176` — .33 경로: 본문 Review-Items 대비 트레일러 누락 경고(경고만)
    lk4, iss4 = setup("twin4")
    iss4.body += "\nReview-Items: R1-1, R1-2, R2\n"
    r = INF.infra_finish(P, 7, end=end, git=git, noter=iss4.note, getter=iss4.get, lock_root=lk4, fixes_hook=hook)
    last = iss4.notes[-1][0].splitlines()[-1]
    check("#1176 .33 — 누락 R1-2 · 형식 아닌 토큰 R2 를 마감 노트 끝 줄에", "리뷰 항목 누락" in last and "R1-2" in last
          and "형식 아닌 토큰 R2" in last, last)
    check("#1176 .33 — 경고는 problems 에 없다 · R1-2 상태 그대로", "리뷰 항목 누락" not in r["why"]
          and state(lk4, "R1-2")["state"] == "open", r["why"][:300])

    lk5, iss5 = setup("twin5")
    bad_get = lambda i: {"error": "읽기 실패 대역"}                                 # noqa: E731
    calls = {"n": 0}

    def flaky_get(i):                       # 관문(체크리스트·판정표) 읽기는 통과, 그 뒤 본문 읽기만 실패
        calls["n"] += 1
        return iss5.get(i) if calls["n"] <= 2 else bad_get(i)
    r = INF.infra_finish(P, 7, end=end, git=git, noter=iss5.note, getter=flaky_get, lock_root=lk5, fixes_hook=hook)
    check("#1176 .33 — 본문 못 읽음 → [주의] 한 줄 · 마감은 그대로", r["closed"] is True
          and "본문을 못 읽어 Review-Items 대조" in iss5.notes[-1][0], iss5.notes[-1][0][-300:])

def t_finish_verify_hold_1195(tmp):
    """`#1195` — 마감 뒤 실측이 남으면 잠금을 풀지 않고 실측 점유로 옮기고, 시작·작업중 전이가 거절된다."""
    def ok_reg(root, n, **kw):
        return {"ok": True, "round": 1}

    def ok_link(root, n, logf=None):
        return {"ok": True, "linked": [], "untouched": []}

    live = [{"id": "C4", "item": "새 세션 실측", "when": "마감 뒤"}, {"id": "C5", "item": "다른 일감 뒤", "when": "#1300"}]
    IL.acquire(tmp, 1193, branch="issue/1193", start_rev=R1)
    log = INF.Log("finish", 1193, tag="test")
    done, problems = [], []
    iss = Issue(SPEC + PLAN)
    got = INF.finish_record(1193, project=P, track_root_fn=lambda: tmp, lroot=tmp, lock_held=True,
                            base=R1, end=R3, commits=[f"{R2} 첫", f"{R3} 둘"], branch="issue/1193",
                            deleted="", register=ok_reg, link=ok_link, noter=iss.note, log=log,
                            done=done, problems=problems, by="test", live=live)
    held = IL.verifying(tmp)
    check("#1195 마감 → 실측 점유(마감 뒤 항목만) · 활성 비움 · 닫힘", got["closed"] and "verify" in done
          and "release" not in done and IL.current(tmp) is None
          and [i["id"] for i in held.get(1193, {}).get("items", [])] == ["C4"], str((done, held, problems)))
    check("#1195 노트 잠금 문구 = 실측 점유", any("실측 점유(C4)" in n for n, _s in iss.notes), str(iss.notes[-1:]))
    bad, _a, _p = INF.lock_gate(tmp, 1194, log=INF.Log("start", 1194, tag="test"))
    check("#1195 [중요] 다른 일감 시작 관문 거절 — 실측 대기 사유", bad is not None and "실측 대기" in bad["why"]
          and bad.get("holder") == 1193, str(bad))
    check("#1195 같은 일감은 시작 관문 통과(실측 실패 재개)", INF.lock_gate(tmp, 1193, log=INF.Log("start", 1193, tag="test"))[0] is None)
    try:
        PT._lock_gate(1194, tmp)
        check("#1195 다른 일감 작업중 전이 거절", False)
    except PT.PlanToolError as e:
        check("#1195 다른 일감 작업중 전이 거절", "실측 대기" in str(e), str(e))
    IL.clear_verify(tmp, 1193, done=["C4"])
    check("#1195 충족 뒤 시작 관문 통과", INF.lock_gate(tmp, 1194, log=INF.Log("start", 1194, tag="test"))[0] is None)

    IL.acquire(tmp, 1200, branch="issue/1200", start_rev=R1)
    done2: list = []
    txt = INF._finish_lock_text(tmp, 1200, lock_held=True, registered=True, round=1, log=INF.Log("f", 1200),
                                done=done2, problems=[], by="t", live=[{"id": "C1", "when": "#1300"}])
    check("#1195 「실측: #N」 만 남음 → 점유 없이 해제(종전)", "release" in done2 and IL.verifying(tmp) == {}
          and txt.startswith("해제(finish)"), str((done2, txt)))
    check("#1195 T4 노트에 넘김 줄 · 장부에 넘겨받기", "C1 → #1300 마감 때 실측 차례" in txt
          and acq_ok(tmp, 1300), txt)
    done3: list = []
    txt3 = INF._finish_lock_text(tmp, 1300, lock_held=True, registered=True, round=1, log=INF.Log("f", 1300),
                                 done=done3, problems=[], by="t", live=[])
    held = IL.verifying(tmp)
    check("[중요] #1195 T4 #1300 마감 → #1200 실측 점유 · 노트 「실측 차례」", "release" in done3
          and [i["id"] for i in held.get(1200, {}).get("items", [])] == ["C1"]
          and "#1200 C1 실측 차례" in txt3 and IL.take_handover(tmp, 1300) == [], str((held, txt3)))
    b = IL.acquire(tmp, 1301, branch="issue/1301", start_rev=R1)
    check("#1195 T4 넘겨받은 실측도 다른 일감 시작을 막는다 — #1193 C5(#1300 뒤)도 같은 차례",
          not b["ok"] and b["reason"] == "verify_pending" and b["holder"] == 1193
          and [i["id"] for i in held[1193]["items"]] == ["C5"], str((b, held)))


def acq_ok(root, n) -> bool:
    """활성으로 잡았다가 바로 푼다 — 자리가 비어 있는지 본다."""
    got = IL.acquire(root, n, branch=f"issue/{n}", start_rev=R1)
    return bool(got.get("ok"))


def t_handover_preview_1200(tmp):
    """`#1200` — 게임 요청자 점검 모드도 넘김을 보이고, 공용 도우미는 장부를 바꾸지 않는다."""
    lines: list = []
    log = lambda s, m: lines.append(f"{s} {m}")       # noqa: E731
    check("#1200 넘김 없음 → None · 로그 없음", INF.handover_preview(tmp, 7, live=[], log=log) is None and not lines)
    check("#1200 잠금 없는 경로 → 넘겨받기 조회 안 함",
          INF.handover_preview(INF.NO_LOCK, 7, live=None, log=log) is None and not lines)
    lk = tmp / "twin"
    iss = Issue(SPEC + PLAN)
    INF.infra_start(P, 7, branch="issue/7", start_rev=R1, getter=iss.get, noter=iss.note, lock_root=lk)
    IL.note_handover(lk, 7, 1193, [{"id": "C5", "item": "실측", "when": "#7"}])
    ck = checklist_issue(("구현", "실물 확인"))
    PT.transition(1, "C1", "충족", "커밋 abc1234 · 검사 rc0", getter=ck.get, updater=ck.update)
    PT.transition(1, "C2", "실측 대기", "대역 통과 · 실측: #1300", user_answer="1", getter=ck.get, updater=ck.update)
    n0 = len(iss.notes)
    r = INF.infra_finish(P, 7, base=R1, end=R2, hashes=[R2], noter=iss.note, getter=ck.get, lock_root=lk,
                         check_only=True)
    ho = r.get("handover") or {}
    check("[중요] #1200 check_only → 양방향", r["ok"] and r["check_only"]
          and [(i["issue_id"], i["id"]) for i in ho.get("incoming", [])] == [(1193, "C5")]
          and [(i["to"], i["id"]) for i in ho.get("outgoing", [])] == [(1300, "C2")], str(r)[:400])
    check("#1200 check_only 로그 두 줄", any("#1193 C5 실측 차례" in x for x in r["log"])
          and any("C2 → #1300 마감 때 실측 차례" in x for x in r["log"]), str(r["log"])[-300:])
    check("#1200 check_only → 장부·노트 그대로", len(IL.peek_handover(lk, 7)) == 1 and len(iss.notes) == n0
          and (IL.current(lk) or {}).get("issue_id") == 7)
    r = INF.infra_finish(P, 7, base=R1, end=R2, hashes=[R2], noter=iss.note, lock_root=lk, check_only=True)
    check("#1200 체크리스트 없음 → 넘겨받기만", r["ok"] and not (r.get("handover") or {}).get("outgoing")
          and len((r.get("handover") or {}).get("incoming", [])) == 1, str(r)[:300])


def t_release_lock_text_1240(tmp):
    """`#1240` — 잠금 해제 뒤 처리 공용 함수와 두 마감 경로의 잠금 문구가 종전과 같다."""
    from master import issue_record as IR
    log = INF.Log("f", 1240, tag="test")
    a = tmp / "a"
    IL.acquire(a, 1240, branch="issue/1240", start_rev=R1)
    done, problems = [], []
    ok, txt = IR._release_lock_text(a, 1240, why="w", plain="일반 해제", log=log, done=done, problems=problems,
                                    by="t", live=[])
    check("#1240 해제 성공 → (True, plain) · release", ok and txt == "일반 해제" and done == ["release"]
          and not problems, str((ok, txt, done, problems)))

    b = tmp / "b"
    IL.acquire(b, 1240, branch="issue/1240", start_rev=R1)
    done, problems = [], []
    ok, txt = IR._release_lock_text(b, 1240, why="w", plain="일반 해제", log=log, done=done, problems=problems,
                                    by="t", live=[{"id": "C5", "item": "재기동", "when": "마감 뒤"}])
    check("#1240 실측 점유 → VERIFY_LOCK_TEXT · verify", ok and txt == INF.VERIFY_LOCK_TEXT.format(ids="C5")
          and done == ["verify"], str((ok, txt, done)))

    c = tmp / "c"
    IL.acquire(c, 1240, branch="issue/1240", start_rev=R1)
    done, problems = [], []
    ok, txt = IR._release_lock_text(c, 1240, why="w", plain="일반 해제", log=log, done=done, problems=problems,
                                    by="t", live=[{"id": "C2", "when": "#1300"}])
    check("#1240 인계 줄 「\\n- 」 · 장부에 넘겨받기", ok and txt == "일반 해제\n- 실측 넘김: C2 → #1300 마감 때 실측 차례"
          and len(IL.peek_handover(c, 1300)) == 1, txt)

    d = tmp / "d"
    IL.acquire(d, 1500, branch="issue/1500", start_rev=R1)
    IL.note_handover(d, 1241, 1193, [{"id": "C9", "item": "실측", "when": "#1241"}])
    done, problems = [], []
    ok, txt = IR._release_lock_text(d, 1241, why="w", plain="일반 해제", log=log, done=done, problems=problems,
                                    by="t", live=[])
    check("#1240 해제 실패 → (False, 「해제 실패 — 사유」) · 인계 줄 없음 · 넘겨받기 미소비", not ok
          and txt.startswith("해제 실패 — ") and "\n- " not in txt and done == [] and len(problems) == 1
          and len(IL.peek_handover(d, 1241)) == 1, str((ok, txt, done, problems)))

    e = tmp / "e"
    IL.acquire(e, 1240, branch="issue/1240", start_rev=R1)
    txt = INF._finish_lock_text(e, 1240, lock_held=True, registered=True, round=2, log=log, done=[], problems=[],
                                by="t", live=[{"id": "C2", "when": "#1300"}])
    check("#1240 코드 변경 경로 문구 종전 그대로",
          txt == "해제(finish) — 다음 일감을 시작할 수 있다\n- 실측 넘김: C2 → #1300 마감 때 실측 차례", txt)

    f = tmp / "f"
    IL.acquire(f, 1240, branch="issue/1240", start_rev=R1)
    iss = Issue(SPEC + PLAN)
    done = []
    got = INF.finish_no_code_record(1240, category="verify", branch="issue/1240", deleted=True, lroot=f,
                                    lock_held=True, noter=iss.note, log=log, done=done, problems=[], by="t",
                                    live=[{"id": "C2", "when": "#1300"}])
    note = iss.notes[-1][0]
    check("#1240 코드 무변경 경로 문구 종전 그대로 · 닫힘", got["closed"] and got["lock_released"]
          and "· 잠금 해제(finish)\n- 실측 넘김: C2 → #1300 마감 때 실측 차례" in note, note[-300:])

    g = tmp / "g"
    IL.acquire(g, 1500, branch="issue/1500", start_rev=R1)
    iss = Issue(SPEC + PLAN)
    got = INF.finish_no_code_record(1241, category="verify", branch="issue/1241", deleted=True, lroot=g,
                                    lock_held=True, noter=iss.note, log=log, done=[], problems=[], by="t", live=[])
    check("#1240 코드 무변경 경로 해제 실패 → 열어 둔다", not got["closed"] and not got["lock_released"]
          and "해제 실패 — " in iss.notes[-1][0] and "열어 둔다" in iss.notes[-1][0], iss.notes[-1][0][-300:])


def t_no_code_note_states_1265(tmp):
    """`#1265` R652-2·R651-1·R652-3 — 코드 무변경 마감 노트는 상태 문구 하나만 · 닫기 거절이면 노트만 다시 보낸다."""
    log = INF.Log("finish", 1265, tag="test")
    g = tmp / "g1265"
    IL.acquire(g, 1500, branch="issue/1500", start_rev=R1)
    iss = Issue(SPEC + PLAN)
    got = INF.finish_no_code_record(1241, category="verify", branch="issue/1241", deleted=True, lroot=g,
                                    lock_held=True, noter=iss.note, log=log, done=[], problems=[], by="t", live=[])
    note = iss.notes[-1][0]
    check("#1265 해제 실패 → 「열어 둔다」만 · 「완료」·100 없음", not got["closed"] and "열어 둔다" in note
          and "「완료」·100" not in note, note[-300:])

    iss = Issue(SPEC + PLAN)
    INF.finish_no_code_record(1242, category="verify", branch="issue/1242", deleted=True, lroot=INF.NO_LOCK,
                              lock_held=False, noter=iss.note, log=log, done=[], problems=[], by="t", live=[])
    note = iss.notes[-1][0]
    check("#1265 닫기 성공 → 「완료」·100 · 「열어 둔다」 없음", "「완료」·100" in note and "열어 둔다" not in note,
          note[-300:])

    calls: list = []

    def refuse(iid, *, notes, status_name="", done_ratio=None):
        calls.append((status_name, notes))
        return "[주의] 거절(test)" if status_name else "ok"
    problems: list = []
    got = INF.finish_no_code_record(1243, category="verify", branch="issue/1243", deleted=True, lroot=INF.NO_LOCK,
                                    lock_held=False, noter=refuse, log=log, done=[], problems=problems, by="t",
                                    live=[])
    last = calls[-1][1] if calls else ""
    check("[중요] #1265 닫기 거절 → 상태 없이 노트만 다시 보낸다 · 사유 · 「완료」·100 없음",
          not got["closed"] and len(calls) == 2 and calls[1][0] == "" and "닫기 실패 — " in last
          and "거절(test)" in last and "「완료」·100" not in last and len(problems) == 1, str((calls, problems))[:400])

    # #1272 R901-1 — 노트만 다시 보낸 결과도 done·log 에 남는다(_close_or_note 와 같은 규칙)
    log2, done2, problems2 = INF.Log("finish", 1272, tag="test"), [], []
    INF.finish_no_code_record(1244, category="verify", branch="issue/1244", deleted=True, lroot=INF.NO_LOCK,
                              lock_held=False, noter=refuse, log=log2, done=done2, problems=problems2, by="t",
                              live=[])
    check("#1272 닫기 거절 · 노트 재전송 성공 → done 에 redmine · log 한 줄", done2 == ["redmine"]
          and any("finish.redmine: 마감 노트" in s for s in log2.lines) and len(problems2) == 1,
          str((done2, log2.lines, problems2)))

    def refuse_all(iid, *, notes, status_name="", done_ratio=None):
        return "[주의] 거절(test)"
    log3, done3, problems3 = INF.Log("finish", 1272, tag="test"), [], []
    INF.finish_no_code_record(1245, category="verify", branch="issue/1245", deleted=True, lroot=INF.NO_LOCK,
                              lock_held=False, noter=refuse_all, log=log3, done=done3, problems=problems3, by="t",
                              live=[])
    check("#1272 노트 재전송도 실패 → done 없음 · problems 2 · 실패 log", done3 == [] and len(problems3) == 2
          and any("finish.redmine: 기록 실패" in s for s in log3.lines), str((done3, log3.lines, problems3)))
    log4, done4 = INF.Log("finish", 1272, tag="test"), []
    INF.finish_no_code_record(1246, category="verify", branch="issue/1246", deleted=True, lroot=INF.NO_LOCK,
                              lock_held=False, noter=Issue(SPEC + PLAN).note, log=log4, done=done4, problems=[],
                              by="t", live=[])
    check("#1272 닫기 성공 경로는 그대로 — done close·redmine · redmine log 없음", done4 == ["close", "redmine"]
          and not any("finish.redmine" in s for s in log4.lines), str((done4, log4.lines)))


def t_handover_preview_gate_1265(tmp):
    """`#1265` R784-1·2·3 — 미리보기는 실제 넘김 조건(잠금 사용 · 잠금 기록 있음)에서만 넘김을 보인다."""
    live = [{"id": "C2", "item": "x", "when": "#1300"}]
    check("#1265 NO_LOCK → 미리보기 None(실제 pass_handover 도 [])",
          INF.handover_preview(INF.NO_LOCK, 7, live=live, log=lambda s, m: None) is None
          and INF.pass_handover(INF.NO_LOCK, 7, live=live, log=lambda s, m: None, problems=[], by="t") == [])
    lk = tmp / "twin1265"
    lk.mkdir()
    ck = checklist_issue(("구현", "실물 확인"))
    PT.transition(1, "C1", "충족", "커밋 abc1234 · 검사 rc0", getter=ck.get, updater=ck.update)
    PT.transition(1, "C2", "실측 대기", "대역 통과 · 실측: #1300", user_answer="1", getter=ck.get, updater=ck.update)
    iss = Issue(SPEC + PLAN)
    r = INF.infra_finish(P, 8, base=R1, end=R2, hashes=[R2], noter=iss.note, getter=ck.get, lock_root=lk,
                         check_only=True)
    check("[중요] #1265 잠금 기록 없음 check_only → 넘김 미리보기 없음(실제 마감도 넘기지 않는다)",
          r.get("ok") and r.get("lock_held") is False and "handover" not in r, str(r)[:400])


def t_review_link_gate_1268(tmp):
    """`#1268` — 본문 Review-Items 의 열린 항목이 이 일감에 연결 안 됐으면 착수 거절 · 연결 뒤 통과."""
    from unittest.mock import patch
    from master.context_synth import fix_index as FX
    twin = tmp / "twin1268"
    (twin / FX.FIXES_DIRNAME).mkdir(parents=True)
    data = FX._empty()
    data["status"] = {"R5-1": {"state": "open"}, "R5-2": {"state": "dismissed", "note": "기각"},
                      "R6-1": {"state": "accepted", "issue": 99}}
    FX._save(twin, data)
    lk = tmp / "lock1268"
    lk.mkdir()
    body = SPEC + PLAN + "\nReview-Items: R5-1, R5-2, R6-1\n"
    with patch.object(INF, "project_root", lambda _p: twin):
        iss = Issue(body)
        r = INF.infra_start(P, 7, check_only=True, getter=iss.get, noter=iss.note, lock_root=lk)
        check("[중요] #1268 .33 착수 — 미연결 열린 항목 거절(결론 난 R5-2 제외 · 다른 일감 #99 표시)",
              r.get("ok") is False and r.get("step") == "review" and r.get("unlinked") == ["R5-1", "R6-1(#99)"]
              and "create_review_tickets" in r.get("why", ""), str(r)[:300])
        data["status"]["R5-1"] = {"state": "accepted", "issue": 7}
        data["status"]["R6-1"] = {"state": "applied", "issue": 99}
        FX._save(twin, data)
        r = INF.infra_start(P, 7, check_only=True, getter=iss.get, noter=iss.note, lock_root=lk)
        check("#1268 연결 뒤 착수 점검 통과", r.get("ok") is True, str(r)[:300])
        plain = Issue(SPEC + PLAN)
        with patch.object(INF, "project_root", lambda _p: (_ for _ in ()).throw(AssertionError("읽으면 안 된다"))):
            r = INF.infra_start(P, 7, check_only=True, getter=plain.get, noter=plain.note, lock_root=lk)
        check("#1268 Review-Items 없는 일감은 색인을 읽지 않고 통과", r.get("ok") is True, str(r)[:300])


def t_review_link_gate_health_1281(tmp):
    """`#1281` — 본문 Review-Items 의 확정 H 가 이 일감에 연결 안 됐으면 착수 거절 · 확정 아닌 H 는 보지 않는다."""
    from unittest.mock import patch
    from master.context_synth import fix_index as FX
    twin = tmp / "twin1281"
    (twin / FX.FIXES_DIRNAME).mkdir(parents=True)
    FX._save(twin, FX._empty())
    lk = tmp / "lock1281"
    lk.mkdir()
    # `#1286` — 대역은 실물 계약대로: 확정·미연결은 ok:true(연결 가능)·already:false 다
    marks = {"H4": {"ok": True, "already": False, "status": "accepted", "issue": None},
             "H5": {"ok": False, "status": "accepted", "issue": 99, "reason": "다른 일감"},
             "H6": {"ok": False, "status": "applied", "issue": 7, "reason": "수정 완료"},
             "H9": {"ok": False, "reason": "H9 는 없는 번호다"}}
    seen = []

    def linkable(_paths, item, issue=None):
        seen.append((item, issue))
        return marks[item]

    body = SPEC + PLAN + "\nReview-Items: H4, H5, H6, H9\n"
    with patch.object(INF, "project_root", lambda _p: twin), \
            patch("master.context_search.paths.resolve", lambda _p: "PATHS"), \
            patch("master.health_marks.linkable", linkable):
        iss = Issue(body)
        r = INF.infra_start(P, 7, check_only=True, getter=iss.get, noter=iss.note, lock_root=lk)
        check("[중요] #1281 미연결 확정 H 거절(다른 일감 표시 · 확정 아닌 H6 제외 · 없는 번호는 확인 불가)",
              r.get("ok") is False and r.get("step") == "review"
              and r.get("unlinked") == ["H4", "H5(#99)", "H9(확인 불가)"], str(r)[:400])
        check("#1281 이 일감 번호로 대조", all(issue == 7 for _, issue in seen), str(seen))
        marks.update(H4={"ok": True, "already": True}, H5={"ok": True, "already": True},
                     H9={"ok": False, "status": "dismissed", "reason": "오판"})
        r = INF.infra_start(P, 7, check_only=True, getter=iss.get, noter=iss.note, lock_root=lk)
        check("#1281 연결 뒤 착수 점검 통과", r.get("ok") is True, str(r)[:300])


def t_unlinked_health_real_linkable_1286(tmp):
    """`#1286` — 실물 linkable 로 대조한다: 확정·미연결 H 는 거절 목록에, 이 일감에 연결된 H 는 통과."""
    from unittest.mock import patch
    from master import health_marks
    rec = {"path": "master/x.py"}
    finding = {"label": "H4", "unit": "X", "status": "accepted", "state": "확정", "issue": None,
               "detail": "d", "line": 1}
    with patch.object(health_marks, "_lookup", lambda _p, _s, _g: ("HEAD", rec, finding)), \
            patch("master.context_search.paths.resolve", lambda _p: "PATHS"):
        got = INF._unlinked_health(P, ["H4"], 7)
        check("[중요] #1286 실물 linkable — 확정·미연결 H 는 착수 거절 목록", got == ["H4"], str(got))
        finding["issue"] = 7
        got = INF._unlinked_health(P, ["H4"], 7)
        check("#1286 이 일감에 연결된 확정 H 는 통과", got == [], str(got))
        finding["issue"] = 99
        got = INF._unlinked_health(P, ["H4"], 7)
        check("#1286 다른 일감에 연결된 확정 H 는 그 번호와 함께 거절", got == ["H4(#99)"], str(got))


def t_verify_handover_gaps_1263(tmp):
    """`#1263` — 복수 점유에서 당사자 시작 관문 통과 · 넘김 거절은 실패로 · 점유 실패한 넘김 항목은 장부에 되돌린다."""
    from unittest.mock import patch
    from master import issue_record as IR
    log = INF.Log("start", 5, tag="test")
    v = tmp / "v"
    IL.hold_verify(v, 5, [{"id": "C1"}])
    IL.hold_verify(v, 6, [{"id": "C2"}])
    bad, _a, _p = INF.lock_gate(v, 5, log=log)
    check("[중요] #1263 다른 점유가 있어도 점유 당사자 시작 관문 통과", bad is None, str(bad))
    bad, _a, _p = INF.lock_gate(v, 7, log=INF.Log("start", 7, tag="test"))
    check("#1263 점유 밖 일감은 실측 대기로 거절 유지", bad is not None and "실측 대기" in bad["why"], str(bad))
    IL.acquire(v, 5, branch="issue/5", start_rev=R1)
    bad, _a, _p = INF.lock_gate(v, 5, log=log)
    check("#1263 재개해 활성이 된 당사자 재시작도 통과", bad is None, str(bad))

    h = tmp / "h"
    IL.note_handover(h, 9, 3, [{"id": "C1", "item": "실측", "when": "#9"}])
    problems: list = []
    with patch.object(IL, "hold_verify", lambda *a, **k: {"ok": False, "why": "busy"}):
        lines = IR.pass_handover(h, 9, live=[], log=INF.Log("finish", 9, tag="test"), problems=problems, by="t")
    check("[중요] #1263 넘겨받은 항목 점유 실패 → 넘겨받기 장부에 되돌린다(유실 0)",
          [(i["issue_id"], i["id"]) for i in IL.peek_handover(h, 9)] == [(3, "C1")] and 3 not in IL.verifying(h),
          str(IL.peek_handover(h, 9)))
    check("#1263 점유 실패는 problems·주의 줄", problems and "되돌림" in problems[0]
          and any(x.startswith("[주의]") for x in lines), f"{problems} {lines}")

    n = tmp / "n"
    problems = []
    with patch.object(IL, "note_handover", lambda *a, **k: {"ok": False, "why": "거절"}):
        lines = IR.pass_handover(n, 9, live=[{"id": "C1", "item": "x", "when": "#12"}],
                                 log=INF.Log("finish", 9, tag="test"), problems=problems, by="t")
    check("[중요] #1263 넘김 거절을 성공 문구로 적지 않는다", problems == ["실측 넘김 #12: 거절"]
          and not any(x.startswith("실측 넘김:") for x in lines) and "실측 넘김 실패" in lines[0], f"{problems} {lines}")


def t_handover_exception_scope_1299(tmp):
    """`#1299` R886-1·R886-2·R887-2·R887-3 — 실측 넘김 예외를 일감마다 가둔다(나머지 진행 · 유실 0)."""
    from unittest.mock import patch
    from master import issue_record as IR
    log = INF.Log("finish", 9, tag="test")
    a = tmp / "a"
    IL.note_handover(a, 9, 4, [{"id": "C9", "item": "실측", "when": "#9"}])
    real_note = IL.note_handover

    def note_k5_raises(lroot, k, n, items, **kw):
        if k == 5:
            raise OSError("lock busy")
        return real_note(lroot, k, n, items, **kw)
    problems: list = []
    with patch.object(IL, "note_handover", note_k5_raises):
        IR.pass_handover(a, 9, live=[{"id": "C2", "item": "x", "when": "#5"}, {"id": "C3", "item": "y", "when": "#6"}],
                         log=log, problems=problems, by="t")
    check("[중요] #1299 넘김 #5 예외 → #6 넘김은 진행",
          [(i["issue_id"], i["id"]) for i in IL.peek_handover(a, 6)] == [(9, "C3")], str(IL.peek_handover(a, 6)))
    check("[중요] #1299 넘김 예외 → 이 마감의 넘겨받기도 진행(#4 실측 점유)", 4 in IL.verifying(a)
          and not IL.peek_handover(a, 9), f"{IL.verifying(a)} {IL.peek_handover(a, 9)}")
    check("#1299 넘김 예외는 problems 에 일감 번호와 함께", any("#5" in p and "OSError" in p for p in problems), str(problems))

    b = tmp / "b"
    IL.note_handover(b, 9, 7, [{"id": "C1", "item": "실측", "when": "#9"}])
    IL.note_handover(b, 9, 8, [{"id": "C4", "item": "실측", "when": "#9"}])
    real_hold = IL.hold_verify

    def hold_7_raises(lroot, m, items, **kw):
        if m == 7:
            raise OSError("io")
        return real_hold(lroot, m, items, **kw)

    def note_back_raises(lroot, k, n, items, **kw):
        raise OSError("lock busy")
    problems = []
    with patch.object(IL, "hold_verify", hold_7_raises), patch.object(IL, "note_handover", note_back_raises):
        lines = IR.pass_handover(b, 9, live=[], log=log, problems=problems, by="t")
    check("[중요] #1299 #7 점유·되돌림 둘 다 예외 → #8 은 실측 점유로 전환(유실 0)", 8 in IL.verifying(b),
          str(IL.verifying(b)))
    check("[중요] #1299 되돌림 예외는 「되돌림도 실패」로 problems·주의 줄", any("#7" in p and "되돌림도 실패" in p for p in problems)
          and any(x.startswith("[주의]") and "#7" in x for x in lines), f"{problems} {lines}")


def t_review_link_gate_getter_1274(tmp):
    """`#1274` R905-1·R906-6 — 본문 읽기 예외는 전파하지 않고 착수 거절(step review)로 바꾼다."""
    def boom(_issue_id):
        raise ConnectionError("redmine down")
    try:
        r = INF.review_link_gate(7, getter=boom, project="AXCluster", log=INF.Log("start", 7, tag="test"))
    except Exception as e:                                  # noqa: BLE001 — 전파 자체가 결함
        r = {"raised": f"{type(e).__name__}: {e}"}
    check("[중요] #1274 review_link_gate — getter 예외가 거절(review)로 바뀐다",
          isinstance(r, dict) and r.get("ok") is False and r.get("step") == "review"
          and "ConnectionError" in r.get("why", ""), str(r)[:300])


def main() -> int:
    for fn in (t_project_and_input, t_start, t_pause_resume, t_finish, t_finish_checklist, t_finish_pending_live_1060, t_verify, t_requester, t_cancel,
               t_finish_map_hook, t_finish_health_hook_1137, t_finish_fixes_hook_1169,
               t_infra_fixes_1171, t_finish_verify_hold_1195, t_handover_preview_1200, t_release_lock_text_1240, t_no_code_note_states_1265, t_handover_preview_gate_1265, t_review_link_gate_1268, t_review_link_gate_getter_1274, t_handover_exception_scope_1299, t_review_link_gate_health_1281, t_unlinked_health_real_linkable_1286,
               t_verify_handover_gaps_1263):
        run(fn)
    t_span_source()
    t_shared_with_local()
    t_imperative_free()
    print(f"{'OK' if not FAIL else 'FAIL'} test_issue_infra: {PASS}/{PASS + FAIL} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
