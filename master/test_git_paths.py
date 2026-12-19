"""`git_paths_rule` 검사 (`#1313`) — git 경로 출력의 `-z` 누락을 새로 들이지 않는다.

[중요] 실제 결함 리비전 넷을 `git show` 로 꺼내 **검출**하고, 고친 판은 **통과**하는 것을 잰다 —
`#1103` · `#1205` · `#1215` · `#1259` 가 같은 결함을 리뷰 뒤에야 고쳤다. 저장소 전체는 `BASELINE` 대비로 판정한다.

실행: .venv/bin/python -B master/test_git_paths.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from master import git_paths_rule as G      # noqa: E402

PASS = FAIL = 0

# (일감, 결함 리비전, 경로, 기대 하위 명령) — 리뷰 R614-4 · R782-1 · R802-1 · R877-2 의 대상 판
DEFECTS = (
    (1103, "b7ca478625", "master/health_check.py", {"diff", "ls-tree"}),
    (1205, "9b05a49200", "master/changed_tests.py", {"diff", "ls-files"}),
    (1215, "b009e5600d", "master/health_check.py", {"diff", "ls-tree"}),
    (1259, "9a2c095d63", "client/runtime/fix_flow.py", {"diff"}),
)


def check(name: str, cond, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def _show(rev: str, path: str) -> str:
    r = subprocess.run(["git", "-C", str(ROOT), "show", f"{rev}:{path}"],
                       capture_output=True, timeout=30)
    if r.returncode != 0:
        raise RuntimeError(f"git show {rev}:{path} rc={r.returncode}")
    return r.stdout.decode("utf-8", "replace")


def test_real_defects_detected():
    for issue, rev, path, subs in DEFECTS:
        try:
            hits = G.scan_source(_show(rev, path), path)
        except RuntimeError as e:
            check(f"#{issue} 결함 판을 읽는다", False, str(e))
            continue
        got = {s for _, s in hits}
        check(f"#{issue} {path}@{rev[:7]} 결함을 잡는다", subs <= got, f"{hits}")


def test_fixed_files_pass():
    for path in ("master/health_check.py", "master/changed_tests.py"):
        hits = G.scan_source((ROOT / path).read_text(encoding="utf-8"), path)
        check(f"고친 판 {path} 은 통과한다", hits == [], f"{hits}")


def test_rule_cases():
    def scan(src):
        return G.scan_source(src)
    check("래퍼 호출도 잡는다", scan('_git(r, "diff", "--name-only", a, b)\n') == [(1, "diff")])
    check("--name-status", scan('git(r, "diff", "--name-status", a)\n') == [(1, "diff")])
    check("목록 인자", scan('run(["git", "ls-files", "--others"])\n') == [(1, "ls-files")])
    check("한 문자열 명령", scan('sh("git ls-tree -r HEAD")\n') == [(1, "ls-tree")])
    check("-z 는 통과", scan('_git(r, "diff", "--name-only", "-z", a)\n') == [])
    check("-rz 는 통과", scan('git(r, "ls-tree", "-rz", rev)\n') == [])
    check("--null 은 통과", scan('git(r, "ls-files", "--null")\n') == [])
    check("core.quotepath=false 는 통과",
          scan('git(r, "-c", "core.quotepath=false", "diff", "--name-only")\n') == [])
    check("status --porcelain 은 대상 밖", scan('git(r, "status", "--porcelain")\n') == [])
    check("경로 옵션 없는 diff 는 대상 밖", scan('git(r, "diff", "--stat", a)\n') == [])
    check("사유 있는 표지는 통과",
          scan('git(r, "ls-files", "-s", n)  # ax-git-paths: ok — 경로 하나의 mode 만 읽는다\n') == [])
    check("사유 없는 표지는 통과 못 한다", scan('git(r, "ls-files")  # ax-git-paths: ok\n') == [(1, "ls-files")])
    multi = 'x = git(r,\n        "diff", "--name-only",  # ax-git-paths: ok — 사람에게 보이는 목록\n        a)\n'
    check("여러 줄 호출의 표지", scan(multi) == [])
    try:
        scan("def (:\n")
        check("문법 오류는 확인 불가로 실패한다", False)
    except ValueError:
        check("문법 오류는 확인 불가로 실패한다", True)


def test_judge_and_render():
    found = {"a.py": [(3, "diff"), (9, "ls-tree")], "b.py": [(1, "ls-files")]}
    v = G.judge(found, {"a.py": 2, "c.py": 1})
    check("기준선 이하 파일은 통과, 새 파일은 차단", not v["ok"] and set(v["new"]) == {"b.py"}, str(v))
    check("기준선보다 준 파일은 낮추라고 알린다", v["lower"] == {"c.py": (1, 0)}, str(v["lower"]))
    text = "\n".join(G.render(v, {"a.py": 2, "c.py": 1}))
    check("진단에 파일:줄·고칠 방향·근거가 있다",
          "b.py:1 git ls-files" in text and '"-z"' in text and G.EVIDENCE in text, text)
    v2 = G.judge({"a.py": [(1, "diff"), (2, "diff"), (3, "diff")]}, {"a.py": 2})
    check("기존 파일에 하나 늘어도 차단", not v2["ok"] and "a.py" in v2["new"])


def test_repo_within_baseline():
    v = G.judge(G.scan_repo())
    check("저장소 전체가 기준선 안이다", v["ok"], "\n".join(G.render(v)))
    check("기준선 합계가 실제와 같다(낮출 것 없음)", not v["lower"], str(v["lower"]))


def main() -> int:
    for fn in (test_real_defects_detected, test_fixed_files_pass, test_rule_cases,
               test_judge_and_render, test_repo_within_baseline):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_git_paths: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
