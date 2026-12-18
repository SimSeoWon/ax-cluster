"""`#1069` — 웨이파인더 요청자 검수 검사(`wayfinder_checks.integration_check`)의 결과 계약.

지키는 계약: 판정은 종료코드 · 실패면 실패 검사 이름(`FAIL:`/`ERROR:` 머리줄)과 첫 실패 블록을 싣는다 ·
통과면 그 칸을 싣지 않는다 · 실행 명령은 운영 venv 로 공식 통합 한 벌. 실제 공식 통합은 돌리지 않는다(대역 runner).

`python3 master/test_wayfinder_checks.py`
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import wayfinder_checks as WC                         # noqa: E402

PASS = FAIL = 0

FAILED_STDERR = """test_01_test_a (test_axcluster.AXClusterChecks.test_01_test_a) ... ok
======================================================================
FAIL: test_13_test_events (test_axcluster.AXClusterChecks.test_13_test_events)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "tests/integration/test_axcluster.py", line 77, in test
AssertionError: False is not true : rc=1
PermissionError: [Errno 1] Operation not permitted: '/tmp/x/hook/a/dispatch'

======================================================================
ERROR: test_20_test_other (test_axcluster.AXClusterChecks.test_20_test_other)
----------------------------------------------------------------------
Ran 197 tests in 12.0s

FAILED (failures=1, errors=1)
"""


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


class Fake:
    def __init__(self, rc: int, stderr: str = "", stdout: str = ""):
        self.rc, self.stderr, self.stdout = rc, stderr, stdout
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        return subprocess.CompletedProcess(argv, self.rc, self.stdout, self.stderr)


def _ops_with_venv(root: Path) -> Path:
    py = root / ".venv" / "bin" / "python"
    py.parent.mkdir(parents=True)
    py.write_text("", encoding="utf-8")
    return root


def test_failure_detail() -> None:
    names, block = WC.failure_detail(FAILED_STDERR)
    check("실패 이름 둘(FAIL·ERROR), 순서 보존", names == ["test_13_test_events", "test_20_test_other"], str(names))
    check("블록은 첫 FAIL 머리줄부터", block.startswith("FAIL: test_13_test_events"), block[:80])
    check("블록에 원인 줄이 담긴다", "PermissionError" in block, block)
    check("블록은 상한 줄 수 안", len(block.splitlines()) <= WC.BLOCK_LINES)
    check("같은 이름 중복 제거", WC.failure_detail("FAIL: a (x)\nFAIL: a (x)\n")[0] == ["a"])
    check("실패 줄이 없으면 빈 값", WC.failure_detail("Ran 3 tests\nOK\n") == ([], ""))


def test_integration_check(tmp: Path) -> None:
    import os
    ops = _ops_with_venv(tmp / "ops")
    old = os.environ.get("AX_PROJECTS_ROOT")
    os.environ["AX_PROJECTS_ROOT"] = str(ops)
    try:
        bad = Fake(1, stderr=FAILED_STDERR)
        got = WC.integration_check(tmp, runner=bad)
        check("실패 판정은 rc", got["ok"] is False and got["rc"] == 1, str(got))
        check("실패 검사 이름이 실린다", got.get("failed") == ["test_13_test_events", "test_20_test_other"],
              str(got.get("failed")))
        check("첫 실패 블록이 실린다", "PermissionError" in got.get("detail", ""))
        check("요약 4줄은 그대로", any(s.startswith("FAILED") for s in got["summary"]), str(got["summary"]))
        argv, kw = bad.calls[0]
        check("운영 venv 로 공식 통합 한 벌", argv[0] == str(ops / ".venv" / "bin" / "python")
              and "test_axcluster.py" in argv and kw.get("cwd") == str(tmp), str(argv))
        check("AX_PROJECTS_ROOT 는 운영 루트", kw["env"]["AX_PROJECTS_ROOT"] == str(ops))

        good = WC.integration_check(tmp, runner=Fake(0, stderr="Ran 224 tests in 9.0s\n\nOK\n"))
        check("통과는 ok", good["ok"] is True and good["rc"] == 0, str(good))
        check("통과면 failed·detail 칸 없음", "failed" not in good and "detail" not in good, str(good))

        odd = WC.integration_check(tmp, runner=Fake(2, stderr="Traceback ...\nImportError: x\n"))
        check("이름을 못 읽은 실패도 실패 · 빈 목록", odd["ok"] is False and odd.get("failed") == [], str(odd))
    finally:
        if old is None:
            os.environ.pop("AX_PROJECTS_ROOT", None)
        else:
            os.environ["AX_PROJECTS_ROOT"] = old


def test_declared_check(tmp: Path) -> None:
    """`#1095` — 프로젝트 선언 검사: {python} 치환 · cwd=트리 · 첫 실패에서 멈춤 · 선언 없으면 통과 아님."""
    import os
    old = os.environ.get("AX_PROJECTS_ROOT")
    ops = tmp / "ops"
    (ops / ".venv" / "bin").mkdir(parents=True)
    (ops / ".venv" / "bin" / "python").write_text("", encoding="utf-8")
    os.environ["AX_PROJECTS_ROOT"] = str(ops)
    try:
        calls = []

        def runner(rcs):
            def run(argv, **kw):
                calls.append((argv, kw.get("cwd")))
                return subprocess.CompletedProcess(argv, rcs.pop(0), stdout="", stderr="Ran 1 tests\n\nOK\n")
            return run
        one = WC.declared_check([{"name": "integration", "args": ["{python}", "-B", "-m", "unittest"]}],
                                runner=runner([0]))(tmp)
        check("단일 선언 — {python} 을 운영 venv 로 치환 · cwd=트리 · 종전 모양",
              one["ok"] and one["name"] == "integration" and calls[-1][0][0] == str(ops / ".venv" / "bin" / "python")
              and calls[-1][0][1:] == ["-B", "-m", "unittest"] and calls[-1][1] == str(tmp), str(calls))
        calls.clear()
        many = WC.declared_check([{"name": "a", "args": ["x"]}, {"name": "b", "args": ["y"]},
                                  {"name": "c", "args": ["z"]}], runner=runner([0, 1, 0]))(tmp)
        check("여러 선언 — 첫 실패에서 멈추고 실패 검사 이름을 싣는다",
              not many["ok"] and many["failed_check"] == "b" and len(many["checks"]) == 2 and len(calls) == 2,
              str(many))
        none = WC.declared_check([], runner=runner([]))(tmp)
        check("선언 없음 → 통과 아님", none["ok"] is False and "선언된 검수 검사가 없다" in none["why"], str(none))
    finally:
        if old is None:
            os.environ.pop("AX_PROJECTS_ROOT", None)
        else:
            os.environ["AX_PROJECTS_ROOT"] = old


def main() -> int:
    test_failure_detail()
    with tempfile.TemporaryDirectory(prefix="ax-wf-declared-") as d:
        test_declared_check(Path(d))
    with tempfile.TemporaryDirectory(prefix="ax-wf-checks-") as d:
        test_integration_check(Path(d))
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_wayfinder_checks: {PASS}/{total} 통과")
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
