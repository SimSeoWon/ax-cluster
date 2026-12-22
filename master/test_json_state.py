"""상태 파일 공용 헬퍼(`#1364`) — 원자적 JSON 쓰기·임시 파일 이름·flock 잠금·네 모듈 래퍼.

실행: .venv/bin/python master/test_json_state.py
"""
from __future__ import annotations

import fcntl
import json
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import case_preview, interview_ledger, issue_lock  # noqa: E402
from master import json_state as JS  # noqa: E402
from master.context_synth import issue_track  # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name} — {detail}")


def _held(path: Path) -> bool:
    """다른 파일 서술자로 비차단 잠금을 시도해 이미 잠겨 있는지 본다."""
    with open(path, "a+") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fh, fcntl.LOCK_UN)
        return False


def t_write(tmp: Path) -> None:
    p = tmp / "a.json"
    JS.write_json(p, {"z": 1, "a": "한글"})
    text = p.read_text(encoding="utf-8")
    check("쓰기: 순서 유지(sort_keys 없음)", text.index('"z"') < text.index('"a"'), text)
    check("쓰기: 한글 그대로(ensure_ascii 끔)", "한글" in text, text)
    check("쓰기: 들여쓰기 1", text == json.dumps({"z": 1, "a": "한글"}, ensure_ascii=False, indent=1), text)
    JS.write_json(p, {"z": 1, "a": 2}, sort_keys=True)
    text = p.read_text(encoding="utf-8")
    check("쓰기: sort_keys 면 정렬", text.index('"a"') < text.index('"z"'), text)
    check("쓰기: 임시 파일이 남지 않는다", sorted(x.name for x in tmp.iterdir()) == ["a.json"], str(list(tmp.iterdir())))


def t_tmp_names(tmp: Path) -> None:
    seen = []
    real = JS.os.replace

    def spy(src, dst):
        seen.append(Path(src).name)
        real(src, dst)

    JS.os.replace = spy
    try:
        JS.write_json(tmp / "b.json", {})
        JS.write_json(tmp / "b.json", {}, per_thread=True)
    finally:
        JS.os.replace = real
    pid = JS.os.getpid()
    check("임시 이름: <파일>.<pid>.tmp", seen[0] == f"b.json.{pid}.tmp", str(seen))
    check("임시 이름: per_thread 면 스레드 ID", seen[1] == f"b.json.{pid}.{threading.get_ident()}.tmp", str(seen))


def t_locked(tmp: Path) -> None:
    d = tmp / "new" / "deep"
    with JS.locked(d, ".x.lock"):
        check("잠금: 폴더를 만든다", d.is_dir(), str(d))
        check("잠금: 잡는 동안 다른 서술자는 못 잡는다", _held(d / ".x.lock"))
    check("잠금: 나오면 풀린다", not _held(d / ".x.lock"))
    try:
        with JS.locked(d, ".x.lock"):
            raise RuntimeError("boom")
    except RuntimeError:
        pass
    check("잠금: 예외로 나와도 풀린다", not _held(d / ".x.lock"))


def t_wrappers(tmp: Path) -> None:
    for mod in (interview_ledger, issue_lock, issue_track, case_preview):
        root = tmp / mod.__name__
        with mod._locked(root):
            check(f"래퍼 {mod.__name__}: 모듈 잠금 이름 그대로", _held(root / mod.LOCK_NAME), mod.LOCK_NAME)
        check(f"래퍼 {mod.__name__}: 풀린다", not _held(root / mod.LOCK_NAME))
        mod._save(root, {"schema": 1, "questions": [], "prompts": [], "failures": [], "runs": [], "records": {}})
        check(f"래퍼 {mod.__name__}: 상태 파일 이름 그대로", (root / mod.STATE_NAME).exists(), mod.STATE_NAME)


def main() -> int:
    for t in (t_write, t_tmp_names, t_locked, t_wrappers):
        with tempfile.TemporaryDirectory(prefix="ax-json-state-") as d:
            t(Path(d))
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_json_state: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
