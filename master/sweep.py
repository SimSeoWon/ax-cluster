"""전수 검사 실행기 (`#965`) — `master/test_*.py` 전부를 병렬 프로세스로 돌리고 합계를 낸다.

    .venv/bin/python -m master.sweep [--jobs N] [--timeout S] [--only 이름... | --changed [--base REV]]

`#1205` — `--changed` 는 작업 중 국소 검사다: 기준(기본 `origin/main` 갈림점) 이후 바뀐 파일과 그 파일을
직접 import 하는 `master/test_*.py` 만 돈다(`master/changed_tests.py`). 정적 선택이라 동적 import·데이터
파일 의존은 못 잡는다 — 그것은 마감 때 한 번 도는 전수가 잡는다(`#1466`).

`#1466` — 전체 검사는 이 명령 하나다. `tests/integration/checks.json` 에 있는 파일은 공식 통합과 같은
`integration_checks.run_check` 로 돌려 종료코드에 더해 통과 건수·완료 신호까지 본다(격리 루트·제한 시간도 같다).
목록에 없는 파일만 아래의 종료코드 판정이다. 그래서 공식 통합을 따로 또 돌리지 않는다.

종전 `CLAUDE.md` bash 반복문과 **같은 판정**을 한다:

- 판정은 **종료코드**다 — rc≠0 이면 수치가 무엇이든 실패 파일이다(크래시는 수치를 안 찍는다).
- 수치는 형식 A(`N/M 통과`, 마지막 것) → 없으면 형식 B(`통과 N` · `실패 M`)로 읽는다.
- 그 둘로 못 읽는 파일 중 unittest(`Ran N tests` + `OK`)는 형식 C 로 따로 센다 —
  종전 반복문은 이것을 세지 않았으므로 합계를 **A·B 기준**과 **C** 로 나눠 보인다(옛 수치와 대조 가능).
- 셋 다 못 읽으면 「수치 못 읽음」으로 이름을 남긴다.

병렬 개수는 `tests/test-parallel.json` `sweep_jobs`(환경변수 `AX_TEST_JOBS` 가 덮어쓴다, 1 = 순차) —
`--jobs` 가 있으면 그것이 이긴다. 자식은 `-B` 로 돈다(병렬 `__pycache__` 쓰기 경합 방지).
종료 코드: 0 전부 통과 · 1 실패 파일 있음 · 2 사용법.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import shutil
import tempfile
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from master.integration_checks import CheckConfigError, load_checks, parallel_jobs, run_check  # noqa: E402

DEFAULT_TIMEOUT = 900
SLOWEST = 10
MANIFEST = Path("tests/integration/checks.json")
_RE_A = re.compile(r"([0-9]+)/([0-9]+) 통과")
_RE_B_PASS = re.compile(r"통과 ([0-9]+)")
_RE_B_FAIL = re.compile(r"실패 ([0-9]+)")
_RE_C_RAN = re.compile(r"^Ran ([0-9]+) tests? in", re.M)
# `#970` D13 — unittest 의 `OK (expected failures=1, unexpected successes=1)` 처럼 공백이 든 이름도 받는다
_RE_C_OK = re.compile(r"^OK(?: \((?:[a-z_ ]+=[0-9]+(?:, )?)+\))?\s*$", re.M)


def _text(v) -> str:
    if isinstance(v, bytes):
        return v.decode("utf-8", "replace")
    return v or ""


def parse_counts(out: str) -> dict:
    """출력에서 수치를 읽는다 — `{format, passed, total}`; 못 읽으면 format 이 None."""
    a = _RE_A.findall(out)
    if a:
        p, t = a[-1]
        return {"format": "A", "passed": int(p), "total": int(t)}
    bp = _RE_B_PASS.findall(out)
    if bp:
        bf = _RE_B_FAIL.findall(out)
        p = int(bp[-1])
        f = int(bf[-1]) if bf else 0
        return {"format": "B", "passed": p, "total": p + f}
    ran = _RE_C_RAN.findall(out)
    if ran:
        n = int(ran[-1])
        return {"format": "C", "passed": n if _RE_C_OK.search(out) else 0, "total": n}
    return {"format": None, "passed": 0, "total": 0}


def discover(root: Path, only=()) -> list[Path]:
    files = sorted((root / "master").glob("test_*.py"))
    if only:
        names = {n if n.startswith("test_") else f"test_{n}" for n in only}
        names = {n[:-3] if n.endswith(".py") else n for n in names}
        files = [f for f in files if f.stem in names]
    return files


def run_file(path: Path, root: Path, *, python: str, timeout: float, runner=None) -> dict:
    run = runner or subprocess.run
    rel = str(path.relative_to(root))
    t0 = time.monotonic()
    # `#970` T10 — 파일마다 전용 TMPDIR. 검사가 지우지 않은 임시 디렉터리가 /tmp 에 쌓이지 않게 끝나면 지운다
    tmp = tempfile.mkdtemp(prefix="ax-sweep-tmp-")
    # `#1524` — 파견 신호도 그 안에 쓰게 한다. 검사가 운영 파견 서비스를 깨우지 않는다
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", TMPDIR=tmp,
               AX_DISPATCH_SPOOL=os.path.join(tmp, "ax-dispatch"))
    try:
        proc = run([python, "-B", str(path)], cwd=str(root), capture_output=True, text=True,
                   encoding="utf-8", errors="replace", timeout=timeout, env=env)
        out, rc = (proc.stdout or "") + "\n" + (proc.stderr or ""), proc.returncode
        reason = "" if rc == 0 else f"rc={rc}"
    except subprocess.TimeoutExpired as e:
        out = _text(e.stdout) + "\n" + _text(e.stderr)     # `#970` D13 — 시간 초과 출력은 bytes 일 수 있다
        rc, reason = None, f"타임아웃 {timeout:g}초"
    except OSError as e:
        out, rc, reason = "", None, f"실행 실패: {type(e).__name__}"
    finally:
        try:
            left = len(os.listdir(tmp))
        except OSError:
            left = 0
        shutil.rmtree(tmp, ignore_errors=True)
    counts = parse_counts(out)
    return {"path": rel, "rc": rc, "ok": rc == 0, "reason": reason, "tmp_left": left,
            "seconds": time.monotonic() - t0, "tail": out[-3000:], **counts}


def run_listed(entry: dict, root: Path, *, python: str, timeout: float, runner=None) -> dict:
    """공식 통합 목록의 검사 하나를 그 판정으로 돌리고 `run_file` 과 같은 모양으로 돌려준다."""
    t0 = time.monotonic()
    got = run_check(root, dict(entry, timeout=min(entry["timeout"], timeout)), python=python, runner=runner)
    out = got["stdout"] + "\n" + got["stderr"]
    return {"path": entry["path"], "rc": got["rc"], "ok": got["ok"], "reason": "" if got["ok"] else got["reason"],
            "tmp_left": 0, "seconds": time.monotonic() - t0, "tail": out[-3000:], **parse_counts(out)}


def sweep(root: Path = ROOT, *, jobs: int = 1, python: str = "", timeout: float = DEFAULT_TIMEOUT,
          only=(), runner=None, log=None) -> dict:
    log = log or (lambda m: print(m, flush=True))
    files = discover(root, only)
    python = python or sys.executable
    manifest = Path(root) / MANIFEST
    listed = {e["path"]: e for e in load_checks(manifest, root)} if manifest.exists() else {}

    def one(path: Path) -> dict:
        entry = listed.get(path.relative_to(root).as_posix())
        if entry:
            return run_listed(entry, root, python=python, timeout=timeout, runner=runner)
        return run_file(path, root, python=python, timeout=timeout, runner=runner)

    t0 = time.monotonic()
    log(f"[sweep] {len(files)}파일 · 병렬 {jobs} · 파일당 제한 {timeout:g}초")
    known = sum(f.relative_to(root).as_posix() in listed for f in files)
    log(f"[sweep] 통합 판정(통과 건수·완료 신호) {known}파일 · 종료코드 판정 {len(files) - known}파일")
    results = []
    with ThreadPoolExecutor(max_workers=max(1, jobs), thread_name_prefix="ax-sweep") as pool:
        futures = [pool.submit(one, f) for f in files]
        for fut in futures:
            r = fut.result()
            results.append(r)
            if not r["ok"]:
                log(f"[sweep] [중요] 실패 {r['path']} — {r['reason']}")
    by_fmt = {"A": [0, 0], "B": [0, 0], "C": [0, 0]}
    unread = []
    for r in results:
        if r["format"] is None:
            unread.append(r["path"])
            continue
        by_fmt[r["format"]][0] += r["passed"]
        by_fmt[r["format"]][1] += r["total"]
    failed = [r for r in results if not r["ok"]]
    ab_pass = by_fmt["A"][0] + by_fmt["B"][0]
    ab_total = by_fmt["A"][1] + by_fmt["B"][1]
    summary = {"files": len(results), "jobs": jobs, "seconds": time.monotonic() - t0,
               "ab_passed": ab_pass, "ab_total": ab_total,
               "c_passed": by_fmt["C"][0], "c_total": by_fmt["C"][1],
               "failed": [r["path"] for r in failed], "unread": unread,
               "slowest": [(r["path"], round(r["seconds"], 1))
                           for r in sorted(results, key=lambda r: -r["seconds"])[:SLOWEST]],
               "results": results}
    if unread:
        log(f"[sweep] [주의] 수치 못 읽음 {len(unread)}파일: {', '.join(unread)}")
    leaky = [(r["path"], r.get("tmp_left", 0)) for r in results if r.get("tmp_left")]
    summary["tmp_left"] = sum(n for _, n in leaky)
    log(f"[sweep] 임시 정리 — 검사가 남긴 임시 항목 {summary['tmp_left']}개를 지웠다"
        + (f" (많은 순: {', '.join(f'{p} {n}' for p, n in sorted(leaky, key=lambda x: -x[1])[:5])})" if leaky else ""))
    log("[sweep] 가장 느린 파일: " + " · ".join(f"{p} {s}초" for p, s in summary["slowest"]))
    log(f"SWEEP {len(results)}파일 · {ab_pass}/{ab_total} 통과(형식 A·B) · unittest {by_fmt['C'][0]}/"
        f"{by_fmt['C'][1]} · 실패 파일 {len(failed)}개 · {summary['seconds']:.1f}초")
    return summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m master.sweep", description=__doc__.splitlines()[0])
    ap.add_argument("--jobs", type=int, default=0, help="병렬 개수(주면 설정·환경변수보다 우선)")
    ap.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="파일당 제한(초)")
    ap.add_argument("--only", nargs="*", default=(), help="이 파일만 (test_ 접두어 생략 가능)")
    ap.add_argument("--changed", action="store_true",
                    help="바뀐 파일과 그것을 직접 import 하는 검사만 (#1205·#1466 — 작업 중 국소 검사)")
    ap.add_argument("--base", default="", help="--changed 의 기준 리비전 (기본: origin/main 과의 갈림점)")
    try:
        args = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    if args.jobs < 0 or args.timeout <= 0:
        print("[sweep] --jobs 는 0 이상, --timeout 은 양수", file=sys.stderr)
        return 2
    if args.base and not args.changed:
        print("[sweep] --base 는 --changed 와 함께 쓴다", file=sys.stderr)
        return 2
    if args.changed and args.only:
        print("[sweep] --changed 와 --only 는 함께 쓰지 않는다", file=sys.stderr)
        return 2
    only = args.only
    if args.changed:
        from master import changed_tests
        try:
            picked = changed_tests.plan(ROOT, args.base or None)
        except RuntimeError as e:
            print(f"[sweep] 변경 기준 선택 실패 — {e}", file=sys.stderr)
            return 2
        print(changed_tests.summary_line(picked), flush=True)
        if picked["other"]:
            print(f"[sweep] [주의] 파이썬 모듈이 아닌 변경 {len(picked['other'])}개는 선택에 반영되지 않는다"
                  f" (예: {', '.join(picked['other'][:3])})", flush=True)
        if not picked["tests"]:
            print("[sweep] 고른 검사 0건 — 전수는 마감 때 한 번 돌린다 (python -m master.finish_check <N>)", flush=True)
            return 0
        only = [Path(p).stem for p in picked["tests"]]
    if not os.environ.get("AX_PROJECTS_ROOT", "").strip():
        print("[sweep] [주의] AX_PROJECTS_ROOT 미설정 — 운영 루트에 기대는 검사(예 test_sandbox)가 실패할 수 있다", flush=True)
    if args.jobs:
        jobs, source = args.jobs, "--jobs"
    else:
        setting = parallel_jobs("sweep_jobs", ROOT)
        if setting["reason"]:
            print(f"[sweep] {setting['reason']}", flush=True)
        jobs, source = setting["jobs"], setting["source"]
    print(f"[sweep] 병렬 개수 출처: {source}", flush=True)
    try:
        summary = sweep(ROOT, jobs=jobs, timeout=args.timeout, only=only)
    except CheckConfigError as e:
        print(f"[sweep] 통합 검사 목록을 못 읽었다 — {e}", file=sys.stderr)
        return 2
    for r in summary["results"]:
        if not r["ok"]:
            print(f"\n----- {r['path']} ({r['reason']}) 꼬리 -----\n{r['tail'][-1500:]}")
    return 1 if summary["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
