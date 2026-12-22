"""상태 파일 공용 헬퍼 — 원자적 JSON 쓰기와 flock 잠금 (`#1364`).

질문 장부(`interview_ledger`)·일감 잠금(`issue_lock`)·리뷰 추적(`context_synth/issue_track`)·케이스 미리보기
(`case_preview`)가 같은 모양의 `_save`·`_locked` 를 따로 들고 있던 것을 모았다. 각 모듈은 같은 이름의 얇은
래퍼를 남긴다 — 파일 형식(정렬 여부)·임시 파일 이름·잠금 파일 이름은 모듈마다 그대로다. 워커 훅(`guard_ledger`)은
이 모듈을 import 하지 않고 같은 잠금 파일 이름으로 잠그므로 이름을 바꾸면 안 된다.
"""
from __future__ import annotations

import fcntl
import json
import os
import threading
from contextlib import contextmanager
from pathlib import Path


def write_json(path, data, *, sort_keys: bool = False, per_thread: bool = False) -> None:
    """`data` 를 `path` 에 원자적으로 쓴다 — 같은 폴더 임시 파일에 쓴 뒤 `os.replace`.

    임시 파일 이름은 `<파일 이름>.<pid>.tmp` 이고, `per_thread` 면 스레드 ID 를 더한다(한 프로세스의 여러 스레드가
    같은 파일을 쓰는 리뷰 추적용).
    """
    p = Path(path)
    tag = f".{threading.get_ident()}" if per_thread else ""
    tmp = p.with_name(f"{p.name}.{os.getpid()}{tag}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=sort_keys), encoding="utf-8")
    os.replace(tmp, p)


@contextmanager
def locked(root, lock_name: str):
    """`root` 아래 `lock_name` 파일에 배타 flock 을 건다 — 폴더가 없으면 만든다."""
    d = Path(root)
    d.mkdir(parents=True, exist_ok=True)
    with open(d / lock_name, "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)
