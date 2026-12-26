"""master.sweep 회귀 (`#965`) — 수치 형식 A·B·C · rc 판정 · 병렬 · 타임아웃 · CLI 설정 출처.

실제 자식 프로세스는 임시 디렉터리의 가짜 검사 파일로만 돌린다(실 저장소 전수를 돌리지 않는다).
"""
from __future__ import annotations

import os
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from master import testkit_tmp  # noqa: E402 — `#970` D14: 만든 임시 디렉터리를 끝날 때 지운다
testkit_tmp.track()
from master import sweep as S  # noqa: E402
from master import changed_tests as CT  # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def test_parse_counts() -> None:
    c = S.parse_counts("x\n3/4 통과\n...\n10/10 통과\n")
    check("형식 A 는 마지막 것", c == {"format": "A", "passed": 10, "total": 10}, str(c))
    c = S.parse_counts("통과 5\n통과 7 · 실패 2\n")
    check("형식 B 통과+실패", c == {"format": "B", "passed": 7, "total": 9}, str(c))
    c = S.parse_counts("통과 4\n")
    check("형식 B 실패 없음", c == {"format": "B", "passed": 4, "total": 4}, str(c))
    c = S.parse_counts("A 가 B 보다 먼저: 통과 1\n2/3 통과\n")
    check("A 가 있으면 A", c["format"] == "A" and c["total"] == 3, str(c))
    c = S.parse_counts("....\nRan 12 tests in 0.5s\n\nOK (skipped=1)\n")
    check("형식 C unittest OK", c == {"format": "C", "passed": 12, "total": 12}, str(c))
    c = S.parse_counts("Ran 3 tests in 0.1s\n\nFAILED (failures=1)\n")
    check("형식 C FAILED 는 통과 0", c == {"format": "C", "passed": 0, "total": 3}, str(c))
    c = S.parse_counts("아무 수치 없음\n")
    check("못 읽으면 format None", c["format"] is None, str(c))


def _fixture(files: dict) -> Path:
    root = Path(tempfile.mkdtemp(prefix="ax-sweep-test-"))
    (root / "master").mkdir()
    for name, code in files.items():
        (root / "master" / name).write_text(code, encoding="utf-8")
    return root


def test_sweep_real_children() -> None:
    root = _fixture({
        "test_a.py": "print('5/5 통과')\n",
        "test_b.py": "print('통과 3 · 실패 0')\n",
        "test_c.py": "import unittest\nclass T(unittest.TestCase):\n    def test_x(self): pass\n"
                     "unittest.main()\n",
        "test_crash.py": "print('9/9 통과')\nraise SystemExit(3)\n",
        "test_none.py": "print('hello')\n",
        "helper.py": "raise SystemExit(1)\n",
    })
    logs = []
    s = S.sweep(root, jobs=3, python=sys.executable, timeout=60, log=logs.append)
    check("test_*.py 만 대상", s["files"] == 5, str(s["files"]))
    check("A·B 합계(크래시 파일 수치도 종전처럼 더함)",
          (s["ab_passed"], s["ab_total"]) == (17, 17), str((s["ab_passed"], s["ab_total"])))
    check("unittest 는 따로", (s["c_passed"], s["c_total"]) == (1, 1), str((s["c_passed"], s["c_total"])))
    crash_path = str(Path("master") / "test_crash.py")
    check("rc≠0 은 수치가 있어도 실패", s["failed"] == [crash_path], str(s["failed"]))
    check("수치 못 읽음 목록", s["unread"] == [str(Path("master") / "test_none.py")], str(s["unread"]))
    check("SWEEP 요약 줄", any(m.startswith("SWEEP 5파일 · 17/17 통과(형식 A·B) · unittest 1/1 · 실패 파일 1개")
                               for m in logs), "\n".join(logs))
    check("실패 로그 줄", any(f"[중요] 실패 {crash_path} — rc=3" in m for m in logs), "\n".join(logs))
    check("시작 로그에 병렬 개수", any(m.startswith("[sweep] 5파일 · 병렬 3") for m in logs), logs[0])
    only = S.sweep(root, jobs=1, python=sys.executable, timeout=60, only=["a", "test_b.py"],
                   log=lambda m: None)
    check("--only 는 접두어·확장자 생략 가능", only["files"] == 2 and not only["failed"], str(only["files"]))


def test_listed_verdict_1466() -> None:
    """`#1466` — 통합 목록에 있는 검사는 rc 0 이어도 통과 건수가 안 맞으면 실패다. 목록 밖은 종료코드로 본다."""
    root = _fixture({
        "test_good.py": "import os\nprint('ROOT', os.environ['AX_PROJECTS_ROOT'])\nprint('5/5 통과')\n",
        "test_short.py": "print('4/5 통과')\n",
        "test_quiet.py": "print('hello')\n",
        "test_free.py": "print('4/5 통과')\n",
    })
    manifest = root / S.MANIFEST
    manifest.parent.mkdir(parents=True)
    pattern = r"(?m)^(?P<count>\d+)/(?P<total>\d+) 통과$"
    manifest.write_text(json.dumps([{"path": f"master/test_{n}.py", "count_pattern": pattern}
                                    for n in ("good", "short", "quiet")]), encoding="utf-8")
    logs = []
    s = S.sweep(root, jobs=2, python=sys.executable, timeout=60, log=logs.append)
    check("[중요] #1466 rc 0 이라도 건수가 모자라거나 없으면 실패",
          s["failed"] == ["master/test_quiet.py", "master/test_short.py"], str(s["failed"]))
    good = next(r for r in s["results"] if r["path"].endswith("test_good.py"))
    check("#1466 목록 검사는 격리 루트에서 돈다", "ROOT" in good["tail"] and "ax-integration-check-" in good["tail"],
          good["tail"])
    check("#1466 어느 판정인지 로그", any("통합 판정(통과 건수·완료 신호) 3파일 · 종료코드 판정 1파일" in m for m in logs),
          "\n".join(logs))
    manifest.write_text("{", encoding="utf-8")
    err = io.StringIO()
    with patch.object(S, "ROOT", root), contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        rc = S.main(["--jobs", "1"])
    check("#1466 목록이 깨졌으면 돌리지 않고 rc2", rc == 2 and "못 읽었다" in err.getvalue(), f"{rc} {err.getvalue()}")


def test_parallel_is_actually_parallel() -> None:
    root = _fixture({f"test_s{i}.py": "import time\ntime.sleep(1)\nprint('1/1 통과')\n" for i in range(4)})
    t0 = time.monotonic()
    s = S.sweep(root, jobs=4, python=sys.executable, timeout=60, log=lambda m: None)
    took = time.monotonic() - t0
    check("4파일 1초씩 · 병렬 4 는 순차(4초)보다 확실히 짧다", took < 3.0 and s["ab_passed"] == 4, f"{took:.1f}s")


def test_timeout_and_child_env() -> None:
    root = _fixture({
        "test_slow.py": "import time\ntime.sleep(5)\nprint('1/1 통과')\n",
        "test_env.py": "import os, sys\nassert os.environ.get('PYTHONDONTWRITEBYTECODE') == '1'\n"
                       "assert sys.flags.dont_write_bytecode\nprint('1/1 통과')\n",
    })
    s = S.sweep(root, jobs=2, python=sys.executable, timeout=1, log=lambda m: None)
    slow = next(r for r in s["results"] if r["path"].endswith("test_slow.py"))
    check("타임아웃은 실패 · 사유", not slow["ok"] and slow["reason"].startswith("타임아웃"), str(slow["reason"]))
    env = next(r for r in s["results"] if r["path"].endswith("test_env.py"))
    check("자식은 -B · PYTHONDONTWRITEBYTECODE", env["ok"], env["tail"][-300:])
    check("__pycache__ 를 만들지 않는다", not list(root.rglob("__pycache__")))


def test_unittest_ok_variants_and_timeout_bytes_970() -> None:
    """`#970` D13 (R422-3·4 · R416-1·2) — `OK (expected failures=N)` 도 읽고, 시간 초과의 bytes 출력도 버리지 않는다."""
    c = S.parse_counts("Ran 4 tests in 0.2s\n\nOK (skipped=1, expected failures=1)\n")
    check("D13 expected failures 가 있어도 통과로 읽는다", c == {"format": "C", "passed": 4, "total": 4}, str(c))
    c = S.parse_counts("Ran 2 tests in 0.2s\n\nOK (unexpected successes=1)\n")
    check("D13 unexpected successes 도 읽는다", c["passed"] == 2, str(c))

    def runner(argv, **kw):
        raise subprocess.TimeoutExpired(argv, 1, output=b"3/9 \xed\x86\xb5\xea\xb3\xbc\n", stderr=b"boom\n")
    r = S.run_file(Path(__file__), Path(__file__).resolve().parents[1], python=sys.executable, timeout=1,
                   runner=runner)
    check("D13 시간 초과의 bytes 출력이 꼬리에 남는다", "boom" in r["tail"] and "통과" in r["tail"], r["tail"])


def test_child_tmpdir_is_isolated_and_removed_970() -> None:
    """`#970` T10 — 검사 파일마다 전용 TMPDIR 을 주고 끝나면 지운다. 남긴 항목 수는 결과·로그에 남는다."""
    root = _fixture({"test_leak.py": "import tempfile, os\n"
                                     "d = tempfile.mkdtemp(prefix='ax-leak-')\n"
                                     "print('TMP', d)\n"
                                     "print('1/1 통과')\n"})
    logs = []
    s = S.sweep(root, jobs=1, python=sys.executable, timeout=60, log=logs.append)
    r = s["results"][0]
    made = next((ln.split(" ", 1)[1] for ln in r["tail"].splitlines() if ln.startswith("TMP ")), "")
    check("T10 자식의 임시 디렉터리는 시스템 /tmp 가 아니다", made and not made.startswith("/tmp/ax-leak-"), made)
    check("T10 끝나면 지워진다", made and not Path(made).exists(), made)
    check("T10 남긴 항목 수가 결과에 실린다", r.get("tmp_left") == 1, str(r.get("tmp_left")))
    check("T10 요약 로그에 정리 건수", any("임시 정리" in m for m in logs), "\n".join(logs[-3:]))


def test_child_dispatch_spool_is_isolated_1524() -> None:
    """`#1524` — 검사가 쓰는 파견 신호는 그 파일의 임시 폴더에 남고, 부모가 지정한 폴더로 가지 않는다."""
    root = _fixture({"test_signal.py": "import os\nfrom pathlib import Path\n"
                                       "d = Path(os.environ['AX_DISPATCH_SPOOL'])\n"
                                       "d.mkdir(parents=True, exist_ok=True)\n(d / 'w.json').write_text('{}')\n"
                                       "print('SPOOL', d)\nprint('1/1 통과')\n"})
    parent = root / "parent-spool"
    with patch.dict(os.environ, AX_DISPATCH_SPOOL=str(parent)):
        r = S.sweep(root, jobs=1, python=sys.executable, timeout=60, log=lambda m: None)["results"][0]
    used = next((ln.split(" ", 1)[1] for ln in r["tail"].splitlines() if ln.startswith("SPOOL ")), "")
    check("#1524 신호 폴더는 검사별 임시 폴더 안이다", r["ok"] and "ax-sweep-tmp-" in used, r["tail"])
    check("#1524 끝나면 신호 폴더도 지워진다", used and not Path(used).exists(), used)
    check("#1524 부모가 지정한 폴더에는 쓰지 않는다", not parent.exists(), str(parent))


def test_cli_projects_root_warning() -> None:
    warning = "[sweep] [주의] AX_PROJECTS_ROOT 미설정 — 운영 루트에 기대는 검사(예 test_sandbox)가 실패할 수 있다"
    for value in (None, "", " \t\n", " C:/ax-root "):
        env = dict(os.environ)
        env.pop("AX_PROJECTS_ROOT", None)
        if value is not None:
            env["AX_PROJECTS_ROOT"] = value
        for failed in ([], ["master/test_fake.py"]):
            out = io.StringIO()
            with patch.dict(os.environ, env, clear=True), \
                    patch.object(S, "parallel_jobs", return_value={"jobs": 2, "source": "test", "reason": "설정 사유"}), \
                    patch.object(S, "sweep", return_value={"results": [], "failed": failed}) as sweep, \
                    contextlib.redirect_stdout(out):
                rc = S.main(["--timeout", "7", "--only", "fake"])
                check(f"운영 루트 환경 보존 {value!r}", dict(os.environ) == env)
            lines = out.getvalue().splitlines()
            missing = value is None or not value.strip()
            expected = ([warning] if missing else []) + ["[sweep] 설정 사유", "[sweep] 병렬 개수 출처: test"]
            check(f"운영 루트 경고와 출력 순서 {value!r}", lines == expected, out.getvalue())
            check(f"운영 루트 경고는 종료코드 불변 {value!r}", rc == bool(failed), str(rc))
            check(f"운영 루트 경고는 실행 인자 불변 {value!r}",
                  sweep.call_args.args == (S.ROOT,) and
                  sweep.call_args.kwargs == {"jobs": 2, "timeout": 7, "only": ["fake"]})


def test_cli_setting_source() -> None:
    """CLI 는 실제 저장소 설정을 읽는다 — `--only` 로 이 파일 하나(재귀 방지: 가벼운 대상)만."""
    repo = Path(__file__).resolve().parents[1]
    env = dict(os.environ, AX_TEST_JOBS="2")
    p = subprocess.run([sys.executable, "-B", "-m", "master.sweep", "--only", "test_verdict"],
                       cwd=str(repo), capture_output=True, text=True, env=env, timeout=120)
    check("CLI rc0", p.returncode == 0, p.stdout[-500:] + p.stderr[-500:])
    check("환경변수 출처를 찍는다", "병렬 개수 출처: env AX_TEST_JOBS" in p.stdout, p.stdout[-500:])
    check("병렬 2", "병렬 2" in p.stdout, p.stdout[-500:])
    env["AX_TEST_JOBS"] = "zero"
    p = subprocess.run([sys.executable, "-B", "-m", "master.sweep", "--only", "test_verdict"],
                       cwd=str(repo), capture_output=True, text=True, env=env, timeout=120)
    check("잘못된 값은 사유를 찍고 순차", "양의 정수가 아니다" in p.stdout and "병렬 1" in p.stdout,
          p.stdout[-500:])
    p = subprocess.run([sys.executable, "-B", "-m", "master.sweep", "--jobs", "-1"],
                       cwd=str(repo), capture_output=True, text=True, timeout=60)
    check("--jobs 음수는 rc2", p.returncode == 2, str(p.returncode))


def _import_fixture() -> Path:
    """`#1205` — 직접·간접·상대·패키지 import 가 섞인 작은 저장소(git 커밋 하나)."""
    root = Path(tempfile.mkdtemp(prefix="ax-sweep-changed-"))
    files = {
        "master/__init__.py": "",
        "master/a.py": "X = 1\n",
        "master/b.py": "from master import a\n",
        "master/gone.py": "Y = 2\n",
        "master/pkg/__init__.py": "",
        "master/pkg/c.py": "Z = 3\n",
        "master/pkg/d.py": "from . import c\n",
        "master/test_a.py": "from master import a\n",
        "master/test_b.py": "import master.b\n",
        "master/test_x.py": "print('x')\n",
        "master/test_c.py": "from master.pkg import c\n",
        "master/test_d.py": "from master.pkg.d import c\n",
        "master/test_g.py": "from master.gone import Y\n",
        "client/runtime/e.py": "from master import a\n",
        "docs/x.md": "doc\n",
    }
    for rel, code in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(code, encoding="utf-8")
    for args in (["init", "-q"], ["add", "-A"],
                 ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base"]):
        subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)
    return root


def test_changed_selection_1205() -> None:
    root = _import_fixture()
    t = lambda changed: CT.select(root, changed)["tests"]  # noqa: E731
    got = t(["master/a.py"])
    check("#1466 직접 import 만 — a 를 쓰는 b 를 거친 test_b 는 안 고른다",
          got == {"master/test_a.py": "← master.a"}, str(got))
    r = CT.select(root, ["master/pkg/d.py", "client/runtime/e.py"])
    check("#1466 직접 쓰는 검사가 없는 모듈을 알린다",
          set(r["tests"]) == {"master/test_d.py"} and r["bare"] == ["client.runtime.e"], str(r))
    got = t(["master/test_x.py"])
    check("바뀐 test 파일은 그대로", got == {"master/test_x.py": "변경"}, str(got))
    r = CT.select(root, ["docs/x.md"])
    check("비파이썬만 바뀌면 0건 · other 에 남는다", r["tests"] == {} and r["other"] == ["docs/x.md"], str(r))
    got = t(["master/pkg/c.py"])
    check("패키지 모듈 — from 패키지 import", set(got) == {"master/test_c.py"}, str(got))
    got = t(["master/pkg/__init__.py"])
    check("패키지 __init__ 변경은 그 아래를 쓰는 쪽까지",
          set(got) == {"master/test_c.py", "master/test_d.py"}, str(got))
    (root / "master/gone.py").unlink()
    got = t(["master/gone.py"])
    check("지워진 모듈을 import 하던 test 도 고른다", got == {"master/test_g.py": "← master.gone"}, str(got))
    (root / "master/a.py").write_text("X = 2\n", encoding="utf-8")
    (root / "master/test_new.py").write_text("import master.a\n", encoding="utf-8")
    base = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True,
                          text=True).stdout.strip()
    res = CT.plan(root, base)
    check("미커밋·새 파일·삭제를 모두 센다",
          {"master/a.py", "master/test_new.py", "master/gone.py"} <= set(res["changed"]), str(res["changed"]))
    check("새 test 파일도 고른다", res["tests"].get("master/test_new.py") == "변경", str(res["tests"]))
    line = CT.summary_line(res)
    check("근거 한 줄", line.count("\n") == 0 and "고른 검사" in line and "test_a(← master" in line, line)


def test_cli_changed_1205() -> None:
    """`--changed` 배선 — 고른 것만 sweep 에 넘기고, 0건이면 돌리지 않고 rc 0 · 옵션 충돌은 rc 2."""
    root = _import_fixture()
    (root / "master/a.py").write_text("X = 9\n", encoding="utf-8")
    base = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True,
                          text=True).stdout.strip()
    seen = {}

    def fake_sweep(r, **kw):
        seen["only"] = list(kw.get("only") or ())
        return {"results": [], "failed": []}

    out = io.StringIO()
    with patch.object(S, "ROOT", root), patch.object(S, "sweep", fake_sweep), \
            contextlib.redirect_stdout(out):
        rc = S.main(["--changed", "--base", base, "--jobs", "1"])
    check("--changed rc0", rc == 0, out.getvalue()[-400:])
    check("고른 것만 넘긴다", seen.get("only") == ["test_a"], str(seen))
    check("근거 한 줄을 찍는다", "고른 검사 1: test_a(← master.a)" in out.getvalue(), out.getvalue()[-400:])
    (root / "master/a.py").write_text("X = 1\n", encoding="utf-8")
    (root / "docs/x.md").write_text("doc2\n", encoding="utf-8")
    seen.clear()
    out = io.StringIO()
    with patch.object(S, "ROOT", root), patch.object(S, "sweep", fake_sweep), \
            contextlib.redirect_stdout(out):
        rc = S.main(["--changed", "--base", base, "--jobs", "1"])
    check("0건이면 돌리지 않고 rc0", rc == 0 and "only" not in seen, str(seen))
    check("0건이면 전수를 권한다", "고른 검사 0건" in out.getvalue() and "파이썬 모듈이 아닌 변경 1개" in out.getvalue(),
          out.getvalue()[-400:])
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        check("--base 단독은 rc2", S.main(["--base", base]) == 2)
        check("--changed + --only 는 rc2", S.main(["--changed", "--only", "x"]) == 2)


def test_changed_files_odd_paths_1303() -> None:
    """R781-1·R782-1 — 공백·한글 경로를 -z 로 그대로 받는다(쪼개지거나 따옴표·8진수가 되지 않는다)."""
    import subprocess
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        repo = Path(d)

        def g(*a):
            return subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=True).stdout
        g("init", "-q")
        for n in ("a b.py", "한글.py"):
            (repo / n).write_text("x\n", encoding="utf-8")
        g("add", "-A")
        g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "i")
        base = g("rev-parse", "HEAD").strip()
        (repo / "a b.py").write_text("y\n", encoding="utf-8")
        (repo / "새 파일.py").write_text("z\n", encoding="utf-8")
        got = CT.changed_files(repo, base)
        check("#1303 changed_files 공백·한글 경로 그대로", got == ["a b.py", "새 파일.py"], str(got))


def main() -> int:
    for t in (test_changed_files_odd_paths_1303, test_parse_counts, test_sweep_real_children, test_listed_verdict_1466, test_parallel_is_actually_parallel,
              test_timeout_and_child_env, test_unittest_ok_variants_and_timeout_bytes_970, test_child_tmpdir_is_isolated_and_removed_970,
              test_child_dispatch_spool_is_isolated_1524,
              test_cli_projects_root_warning, test_cli_setting_source, test_changed_selection_1205,
              test_cli_changed_1205):
        t()
    print(f"\n{PASS}/{PASS + FAIL} 통과")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
