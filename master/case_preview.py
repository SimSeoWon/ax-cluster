"""마감 실측 케이스의 미리보기 결과 재사용 (`#1363`).

마감 관문(`issue_infra.cases_gate`)은 미리보기(`confirm=False`)와 확정(`confirm=True`)에서 각각 스펙 케이스를
돌렸다. 전수·통합 검사를 케이스로 둔 일감은 같은 실행을 두 번 했다(#1362 마감 약 10분). 이 모듈은 미리보기가
**전부 통과한** 결과를 키 다섯 개와 함께 적어 두고, 확정 때 키가 모두 같으면 그 결과를 다시 쓰게 한다.

    키         일감 번호 · 끝 커밋(HEAD) · 작업 트리 깨끗함 · 스펙 해시 · 케이스 목록 해시
    저장       미리보기가 전부 통과하고 작업 트리가 깨끗할 때만
    재사용     확정 때 키가 모두 같을 때만 — 하나라도 다르거나 기록이 없으면 지금처럼 실행한다
    삭제       확정 마감이 끝나면 그 일감 기록을 지운다
    위치       잠금 장부(`issue_lock.json`)와 같은 트윈 폴더 · 파일 `case_preview.json` · flock 직렬화

유효 시간 상한은 없다(사용자 2026-12-22). 운영 코드 확인은 재기동 뒤 `issue_wrapup` 의 E2E 재실행이 맡는다.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import subprocess
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

STATE_NAME = "case_preview.json"
LOCK_NAME = ".case_preview.lock"


def _git(cwd, *args) -> tuple[int, str]:
    try:
        p = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, f"{type(e).__name__}: {e}"
    return p.returncode, (p.stdout or "").strip()


def cases_digest(cases) -> str:
    """케이스 목록(ID·수준·명령·기대)의 해시."""
    rows = [[c.id, c.level, c.command, c.expect] for c in cases]
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode("utf-8")).hexdigest()


def key(issue_id, cwd, spec_digest: str, cases) -> dict | None:
    """키 다섯 개. git 을 못 읽으면 None — 저장도 재사용도 하지 않는다."""
    if cwd is None:
        return None
    rc, head = _git(cwd, "rev-parse", "HEAD")
    if rc != 0 or not head:
        return None
    rc, status = _git(cwd, "status", "--porcelain")
    if rc != 0:
        return None
    return {"issue_id": int(issue_id), "end": head, "clean": not status,
            "spec": spec_digest, "cases": cases_digest(cases)}


def _path(root) -> Path:
    return Path(root) / STATE_NAME


@contextmanager
def _locked(root):
    d = Path(root)
    d.mkdir(parents=True, exist_ok=True)
    with open(d / LOCK_NAME, "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def _load(root) -> dict:
    try:
        data = json.loads(_path(root).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    return data if isinstance(data, dict) else {}


def _save(root, data: dict) -> None:
    p = _path(root)
    tmp = p.with_name(f"{STATE_NAME}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(tmp, p)


def save(root, k: dict | None, results: list[dict]) -> bool:
    """미리보기 결과를 적는다. 키가 없거나 작업 트리가 더럽거나 하나라도 실패면 적지 않는다(False)."""
    if not k or not k.get("clean") or not results or not all(r.get("ok") for r in results):
        return False
    rec = {"key": k, "results": results, "at": datetime.now().astimezone().isoformat(timespec="seconds")}
    with _locked(root):
        data = _load(root)
        data[str(k["issue_id"])] = rec
        _save(root, data)
    return True


def match(root, k: dict | None) -> dict | None:
    """키가 모두 같은 통과 기록 또는 None."""
    if not k or not k.get("clean"):
        return None
    with _locked(root):
        rec = _load(root).get(str(k["issue_id"]))
    if not isinstance(rec, dict) or rec.get("key") != k:
        return None
    results = rec.get("results") or []
    if not results or not all(isinstance(r, dict) and r.get("ok") for r in results):
        return None
    return rec


def clear(root, issue_id) -> bool:
    """그 일감 기록을 지운다. 지운 것이 있으면 True."""
    if not _path(root).exists():
        return False
    with _locked(root):
        data = _load(root)
        if data.pop(str(int(issue_id)), None) is None:
            return False
        _save(root, data)
    return True
