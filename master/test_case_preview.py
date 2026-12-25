"""마감 실측 케이스 미리보기 결과 재사용(`#1363`) — 키 다섯 개·저장 조건·일치·삭제.

실행: .venv/bin/python master/test_case_preview.py
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import case_preview as CP            # noqa: E402
from master import spec_cases as SC              # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name} — {detail}")


def git(d, *args) -> str:
    return subprocess.run(["git", *args], cwd=d, capture_output=True, text=True, check=True).stdout.strip()


def repo(d: Path) -> Path:
    r = d / "repo"
    r.mkdir()
    git(r, "init", "-q")
    git(r, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "a")
    return r


CASES = [SC.Case("K1", "통합", "- K1", {"명령": "echo a", "기대": "a"})]
OK = [{"id": "K1", "level": "통합", "rc": 0, "ok": True, "tail": ["a"]}]


def t_key():
    with tempfile.TemporaryDirectory() as d:
        r = repo(Path(d))
        k = CP.key(7, r, "s1", CASES)
        check("키 다섯 개", set(k) == {"issue_id", "end", "clean", "spec", "cases"} and k["clean"], str(k))
        check("끝 커밋 = HEAD", k["end"] == git(r, "rev-parse", "HEAD"))
        (r / "x").write_text("x")
        check("미커밋 파일 → clean False", CP.key(7, r, "s1", CASES)["clean"] is False)
        check("git 아닌 곳 → None", CP.key(7, Path(d), "s1", CASES) is None)
        check("cwd 없음 → None", CP.key(7, None, "s1", CASES) is None)
        other = [SC.Case("K1", "통합", "- K1", {"명령": "echo b", "기대": "a"})]
        check("케이스 명령이 다르면 해시가 다르다", CP.cases_digest(CASES) != CP.cases_digest(other))


def t_save_match_clear():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d) / "twin"
        r = repo(Path(d))
        k = CP.key(7, r, "s1", CASES)
        check("[중요] 전부 통과 → 저장", CP.save(root, k, OK) and (root / CP.STATE_NAME).exists())
        rec = CP.match(root, k)
        check("[중요] 같은 키 → 기록", rec is not None and rec["results"] == OK and rec["at"], str(rec))
        for f, v in (("end", "0" * 40), ("spec", "s2"), ("cases", "c2"), ("issue_id", 8)):
            check(f"키 {f} 다르면 None", CP.match(root, {**k, f: v}) is None)
        check("clean False 키 → None", CP.match(root, {**k, "clean": False}) is None)
        check("None 키 → None", CP.match(root, None) is None)
        check("[중요] 삭제", CP.clear(root, 7) and CP.match(root, k) is None)
        check("두 번째 삭제 → False", CP.clear(root, 7) is False)
        bad = [{**OK[0], "ok": False}]
        check("[중요] 실패 결과는 저장 안 함", not CP.save(root, k, bad) and CP.match(root, k) is None)
        check("더러운 트리 키는 저장 안 함", not CP.save(root, {**k, "clean": False}, OK))
        check("빈 결과 저장 안 함", not CP.save(root, k, []))
        check("없는 장부 삭제 → False", CP.clear(Path(d) / "none", 7) is False)


def t_other_issue_kept():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d) / "twin"
        r = repo(Path(d))
        k7, k8 = CP.key(7, r, "s", CASES), CP.key(8, r, "s", CASES)
        CP.save(root, k7, OK)
        CP.save(root, k8, OK)
        CP.clear(root, 7)
        check("다른 일감 기록은 남는다", CP.match(root, k8) is not None and CP.match(root, k7) is None)


def t_finish_check_1466():
    """먼저 돌리는 명령 — 더러운 트리와 다른 브랜치는 돌리지 않고, 실패는 적지 않고, 통과한 뒤에는 다시 안 돌린다."""
    from master import finish_check as FC
    from master import issue_flow as IF
    from master import issue_infra as INF
    with tempfile.TemporaryDirectory() as d:
        r = repo(Path(d))
        said, ran = [], []

        def go(gate=None, runner=lambda c, cwd: (ran.append(c), (0, "a"))[1]):
            keep = INF.cases_gate
            INF.cases_gate = gate or keep
            try:
                return FC.run(7, repo=r, getter=lambda n: {}, lock_root=Path(d) / "lk", runner=runner,
                              out=said.append)
            finally:
                INF.cases_gate = keep
        got = go()
        check("#1466 일감 브랜치가 아니면 거절", not got["ok"] and "브랜치가 아니다" in got["why"], str(got))
        git(r, "switch", "-qc", IF.branch_name(7))
        (r / "x").write_text("x")
        got = go()
        check("[중요] #1466 더러운 트리면 돌리지 않는다", not got["ok"] and not ran and got["dirty"], str(got))
        (r / "x").unlink()
        seen = {}

        def gate(n, **kw):
            seen.update(kw)
            rc, text = kw["runner"]("echo a", str(r))
            return {"ok": False, "why": "실측 케이스 0/1", "cases": [{"id": "K1", "expect": "b", "ok": False,
                                                                 "tail": [text]}]}
        got = go(gate)
        check("#1466 일감 폴더에서 돌리고 결과 자리를 준다",
              Path(seen["cwd"]) == r and seen["store_root"] == Path(d) / "lk" and not seen.get("confirm"), str(seen))
        text = "\n".join(said)
        check("#1466 실패한 케이스의 출력 끝을 보인다", not got["ok"] and "K1 실패 · 기대 「b」" in text
              and "시작 — echo a" in text, text)
        for stored in (True, False):

            def passed(n, **kw):
                kw["found"]["stored"] = stored
            said.clear()
            got = go(passed)
            check(f"[중요] #1511 저장 {stored} 에 맞게 안내", got["ok"] and got["stored"] is stored
                  and ("마감이 이 결과를 쓴다" in said[-1]) is stored
                  and ("다시 돌린다" in said[-1]) is not stored, str(said))
    check("#1466 번호가 없으면 rc2", FC.main([]) == 2)


def main() -> int:
    for fn in (t_key, t_save_match_clear, t_other_issue_kept, t_finish_check_1466):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if FAIL == 0 else 'FAIL'} test_case_preview: {PASS}/{total} 통과")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
