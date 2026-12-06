"""리뷰 지적 수정 트레일러 → 원본 R 항목 applied (`#1169` T1).

검증하는 것:

    ① 트레일러 파싱 — 줄 머리 `Fixes-Review:` 만 · 대소문자·쉼표·공백 · 행 번호 없는 토큰은 bad · 본문 언급 무시
    ② 같은 항목이 여러 커밋에 있으면 범위의 마지막 커밋
    ③ 상태 규칙 — open→applied(커밋 연결) · 같은 커밋 applied→already · dismissed·다른 커밋 applied→conflict
       · 없는 번호·행→rejected · 쓰기 예외→pending · 색인 읽기 실패→전부 pending
    ④ 재실행해도 중복 기록 없음(already)
    ⑤ 실제 git 범위 읽기 — 트레일러 없는 커밋은 쓰기 0

`/home/sim/ax-cluster/.venv/bin/python master/test_review_fixes.py`
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master.context_synth import fix_index as F                   # noqa: E402
from master.context_synth import review_fixes as R                # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def review_text(commit: str, rows: int = 2) -> str:
    """`test_fix_index.review_text` 와 같은 형식 — 1. 컨벤션 1행 + 2. 안전성 rows 행."""
    rows_md = "\n".join(f"| master/a.py | high | {10 + i} | 설명{i} | 고친다 |" for i in range(rows))
    return (f"# 자동 코드 리뷰 — {commit[:12]}\n\n- 커밋: `{commit}`\n- 작성자: Sim\n"
            f"- 파일: 1개\n- 생성: 2026-12-01 10:00\n\n"
            "### master\n\n## 1. 변경분 코딩 컨벤션\n"
            "| 파일 | 항목 | 위반 내용 | 라인 | 심각도 |\n|---|---|---|---|---|\n"
            "| master/a.py | 명명 | 접두 누락 | 5 | low |\n\n"
            "## 2. 변경분 버그·안전성\n| 파일 | 위험도 | 라인 | 설명 | 권장 수정 |\n"
            "|---|---|---|---|---|\n" + rows_md + "\n")


def make_root() -> Path:
    root = Path(tempfile.mkdtemp(prefix="revfix-"))
    d = root / "reviews" / "Sim"
    d.mkdir(parents=True)
    (d / "2026-12-01_1000_aaaaaaaa.md").write_text(review_text("a" * 40, 2), encoding="utf-8")
    (d / "2026-12-01_1001_bbbbbbbb.md").write_text(review_text("b" * 40, 1), encoding="utf-8")
    F.sweep(root)
    return root


def state(root, item):
    return (F.load(root)["status"].get(item) or {"state": "open"})


def t_parse():
    items, bad = R.parse_trailers("fix: 고침\n\n본문에서 R9-9 언급, 참고 Fixes-Review: R8-8\n\n"
                                  "Fixes-Review: R660-1, r662-4  R12\nfixes-review:R660-1,R7-2\n"
                                  "Co-Authored-By: x")
    check("① 항목 정규형·중복 제거·순서", items == ["R660-1", "R662-4", "R7-2"], str(items))
    check("① 행 번호 없는 토큰은 bad", bad == ["R12"], str(bad))
    check("① 트레일러 없으면 빈 목록", R.parse_trailers("그냥 커밋\nR1-1 고침") == ([], []))


def t_plan_entries():
    got = R.plan_entries([{"commit": "c1", "items": ["R1-1", "R2-1"]}, {"commit": "c2", "items": ["R1-1"]}])
    check("② 마지막 커밋이 이긴다", {x["item"]: x["commit"] for x in got} == {"R1-1": "c2", "R2-1": "c1"}, str(got))


def t_rules():
    root = make_root()
    try:
        F.set_status(root, "R1-2", "dismissed", note="오탐")
        F.set_status(root, "R2-1", "applied", commit="d" * 40)
        entries = [{"item": "R1-1", "commit": "e" * 40}, {"item": "R1-2", "commit": "e" * 40},
                   {"item": "R2-1", "commit": "e" * 40}, {"item": "R9-1", "commit": "e" * 40},
                   {"item": "R1-7", "commit": "e" * 40}]
        out = R.apply(root, entries, issue_id=1169, branch="issue/1169", by="test")
        res = {r["item"]: r["result"] for r in out["results"]}
        check("③ open → applied", res["R1-1"] == "applied", str(res))
        s = state(root, "R1-1")
        check("③ applied 에 커밋·브랜치·by 연결", s.get("state") == "applied" and s.get("commit") == "e" * 40
              and s.get("branch") == "issue/1169" and s.get("by") == "test", str(s))
        check("③ dismissed → conflict, 상태 그대로", res["R1-2"] == "conflict"
              and state(root, "R1-2")["state"] == "dismissed")
        check("③ 다른 커밋 applied → conflict, 커밋 그대로", res["R2-1"] == "conflict"
              and state(root, "R2-1").get("commit") == "d" * 40)
        check("③ 없는 번호 → rejected", res["R9-1"] == "rejected")
        check("③ 범위 밖 행 → rejected", res["R1-7"] == "rejected")
        check("③ ok=False (충돌·거절 있음)", out["ok"] is False)
        again = R.apply(root, [{"item": "R1-1", "commit": "e" * 12}], issue_id=1169)
        check("④ 재실행 → already(접두 해시도 같은 커밋)", again["results"][0]["result"] == "already"
              and again["ok"] is True, str(again))
        line = R.summary_line(out)
        check("요약 줄에 건수·충돌 사유", "applied 1" in line and "충돌 2" in line and "R1-2(" in line, line)
    finally:
        shutil.rmtree(root, ignore_errors=True)


def t_failures():
    root = make_root()
    try:
        def boom(*a, **k):
            raise OSError("잠금 실패")
        out = R.apply(root, [{"item": "R1-1", "commit": "e" * 40}], set_status=boom)
        check("③ 쓰기 예외 → pending", out["results"][0]["result"] == "pending" and len(out["pending"]) == 1)
        check("③ pending 이면 상태 그대로", state(root, "R1-1")["state"] == "open")

        def bad_load(_root):
            raise F.FixIndexError("깨짐")
        out = R.apply(root, [{"item": "R1-1", "commit": "e" * 40}, {"item": "R2-1", "commit": "e" * 40}],
                      load=bad_load)
        check("③ 색인 읽기 실패 → 전부 pending", [r["result"] for r in out["results"]] == ["pending", "pending"])
    finally:
        shutil.rmtree(root, ignore_errors=True)


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


def t_git_range():
    root, repo = make_root(), Path(tempfile.mkdtemp(prefix="revfix-git-"))
    try:
        git(repo, "init", "-q")
        git(repo, "config", "user.email", "t@example.invalid")
        git(repo, "config", "user.name", "t")
        git(repo, "commit", "-q", "--allow-empty", "-m", "base")
        base = git(repo, "rev-parse", "HEAD")
        git(repo, "commit", "-q", "--allow-empty", "-m", "트레일러 없음\n\n본문에 R1-1 언급")
        end0 = git(repo, "rev-parse", "HEAD")
        out = R.scan_and_apply(root, repo, base, end0, issue_id=1)
        check("⑤ 트레일러 없는 범위 → 쓰기 0", out["entries"] == [] and F.load(root)["status"] == {}, str(out))
        git(repo, "commit", "-q", "--allow-empty", "-m", "fix 1\n\nFixes-Review: R1-1")
        c1 = git(repo, "rev-parse", "HEAD")
        git(repo, "commit", "-q", "--allow-empty", "-m", "fix 2\n\nFixes-Review: R1-2, R1\nCo-Authored-By: x")
        c2 = git(repo, "rev-parse", "HEAD")
        out = R.scan_and_apply(root, repo, base, c2, issue_id=1, branch="issue/1")
        check("⑤ 커밋별 연결", state(root, "R1-1").get("commit") == c1 and state(root, "R1-2").get("commit") == c2,
              str(F.load(root)["status"]))
        check("⑤ 형식 아닌 토큰 보고 · ok=False", out["bad"] == [{"commit": c2, "token": "R1"}] and out["ok"] is False,
              str(out["bad"]))
        out = R.scan_and_apply(root, repo, base, "0" * 40, issue_id=1)
        check("⑤ 범위를 못 읽으면 scan_error · 쓰기 없음", bool(out.get("scan_error")) and out["entries"] == [])
    finally:
        shutil.rmtree(root, ignore_errors=True)
        shutil.rmtree(repo, ignore_errors=True)


def t_review_items_1176():
    body = ("설명 R9-9 는 본문 언급이라 무시\nReview-Items: R1-1, R1-2\n  review-items: R2-1 R1\n"
            "Fixes-Review: R7-7\n")
    items, bad = R.parse_review_items(body)
    check("#1176 Review-Items 여러 줄 합침·대소문자", items == ["R1-1", "R1-2", "R2-1"] and bad == ["R1"], f"{items} {bad}")
    check("#1176 본문 다른 R 번호·Fixes-Review 줄은 안 읽음", "R9-9" not in items and "R7-7" not in items)
    out = {"entries": [{"item": "R1-1", "commit": "c"}, {"item": "R5-5", "commit": "c"}]}
    line = R.missing_line(body, out)
    check("#1176 누락 줄", line.startswith("리뷰 항목 누락") and "R1-2, R2-1" in line and "R1-1" not in line
          and "R5-5" not in line and "형식 아닌 토큰 R1" in line, line)
    check("#1176 줄 없음 → 빈 줄", R.missing_line("그냥 본문 R1-1", out) == "")
    full = {"entries": [{"item": x, "commit": "c"} for x in ("R1-1", "R1-2", "R2-1")]}
    check("#1176 모두 있음 → 빈 줄", R.missing_line("Review-Items: R1-1, R1-2, R2-1", full) == "")
    check("#1176 트레일러 없음 → 전부 누락", R.missing_line("Review-Items: R3-1", {"entries": []}).endswith("R3-1"))
    check("#1176 범위 못 읽음 → 대조 안 함", R.missing_line("Review-Items: R3-1", {"scan_error": "x", "entries": []}) == "")
    check("#1176 None 본문", R.missing_line(None, out) == "")


if __name__ == "__main__":
    for t in (t_parse, t_plan_entries, t_rules, t_failures, t_git_range, t_review_items_1176):
        t()
    print(f"{PASS}/{PASS + FAIL} 통과")
    sys.exit(1 if FAIL else 0)
