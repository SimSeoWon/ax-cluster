"""`#1447` K4 — 1분 타이머와 확인 명령이 겹쳐도 둘 다 정상으로 끝나는지 본다.

임시 Git 원격과 임시 큐에서 실제 확인 명령(`prefill_close show`)과 실제 합치기 준비(`followup.prepare_round`)를 겹쳐 돌린다.
검사만 대역이다. 같은 상황을 고치기 전 코드(BASELINE)에서도 돌려, 그때는 실패했다는 것까지 확인한다.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
BASELINE = "3609c24"
WAIT = 20                                       # 초. 겹치지 않으면 이만큼 기다리고 넘어간다


def scenario(root: Path) -> dict:
    """`root` 의 코드로 두 가지 겹침을 만든다."""
    sys.path[:0] = [str(root), str(root / "master"), str(root / "tests/e2e/1381")]
    import test_work_tickets as T
    from master.work import followup, prefill_close, review
    assert Path(review.__file__).is_relative_to(root), review.__file__

    def show(rig, wid) -> tuple[int, str]:
        said = io.StringIO()
        with contextlib.redirect_stdout(said):
            rc = prefill_close.main(["show", wid, "--repo", str(rig.paths().repo)])
        return rc, said.getvalue().strip().splitlines()[-1]

    def start(rig, wid, out, build):
        def run():
            fu = followup.prepare_round(rig.paths().repo, wid, api=rig.api, project="Demo", build_fn=build)
            out["timer"] = [fu.state, fu.reason]
        t = threading.Thread(target=run, name="timer")
        t.start()
        return t

    def during_check() -> dict:
        """타이머가 검사하는 중에 확인한다."""
        with T.running() as (rig, rm), wired(rig):
            wid, out, on, off = T.worked(rig, rm), {}, threading.Event(), threading.Event()

            def slow(tree):
                (Path(tree) / "mark").write_text("1", encoding="utf-8")
                on.set()
                off.wait(WAIT)
                out["kept"] = (Path(tree) / "mark").exists()
                return T.passing(tree)

            t = start(rig, wid, out, slow)
            on.wait(WAIT)
            out["show"] = show(rig, wid)
            off.set()
            t.join()
            return out

    def before_merge() -> dict:
        """확인 명령이 머지하기 직전에 타이머가 폴더를 새로 만들기 시작한다."""
        with T.running() as (rig, rm), wired(rig):
            wid, out, real = T.worked(rig, rm), {}, review._git_rc
            ready, gone, back, timer = threading.Event(), threading.Event(), threading.Event(), []

            def git_rc(repo, *args, **kw):
                who = threading.current_thread().name
                if who == "timer" and args[:2] == ("worktree", "add"):
                    gone.set()
                    back.wait(WAIT)
                if who != "timer" and args[0] == "merge" and not ready.is_set():
                    ready.set()
                    timer.append(start(rig, wid, out, T.passing))
                    gone.wait(WAIT)
                return real(repo, *args, **kw)

            with patch.object(review, "_git_rc", git_rc):
                out["show"] = show(rig, wid)
                back.set()
                timer[0].join()
            return out

    @contextlib.contextmanager
    def wired(rig):
        with patch.dict(os.environ, {"AX_FOLLOWUP_STATE_DIR": str(rig.tmp / "state")}), \
                patch.object(review, "_default_api", rig.api), \
                patch.object(prefill_close, "_build_fn", lambda *_a: T.passing):
            yield

    return {"검사 중": during_check(), "머지 직전": before_merge()}


def good(got: dict) -> bool:
    return all(v["show"][0] == 0 and v["timer"][0] == "at_gate" and v.get("kept", True) for v in got.values())


def run(root: Path) -> dict:
    got = subprocess.run([sys.executable, "-B", __file__, str(root)], capture_output=True, text=True, timeout=300)
    if got.returncode:
        raise RuntimeError((got.stdout + got.stderr)[-1500:])
    return json.loads(got.stdout.splitlines()[-1])


def main() -> int:
    if len(sys.argv) > 1:
        print(json.dumps(scenario(Path(sys.argv[1])), ensure_ascii=False))
        return 0
    with tempfile.TemporaryDirectory(prefix="ax-1447-") as td:
        packed = subprocess.run(["git", "-C", str(ROOT), "archive", BASELINE], check=True, capture_output=True).stdout
        subprocess.run(["tar", "-x", "-C", td], input=packed, check=True)
        old, new = run(Path(td)), run(ROOT)
    for name, got in (("고치기 전", old), ("고친 뒤", new)):
        for when, v in got.items():
            print(f"[{name} · {when}] 확인 rc {v['show'][0]} — {v['show'][1][:220]} · 타이머 {v['timer'][0]}"
                  + ("" if v.get("kept", True) else " · 검사하던 폴더가 지워짐"))
    ok = good(new) and not good(old) and "머지 충돌" in old["머지 직전"]["show"][1]
    print("둘 다 정상" if ok else "기대와 다르다")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
