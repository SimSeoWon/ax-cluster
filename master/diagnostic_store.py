"""프로젝트 트윈의 검사 실행 이력과 작업 범위별 적용 가능성."""
from __future__ import annotations

from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field
import json
import sqlite3

from . import sqlite_util
from .context_search.paths import ProjectPaths


_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    sequence INTEGER PRIMARY KEY,
    run_id TEXT NOT NULL UNIQUE,
    revision TEXT NOT NULL,
    rule_version TEXT NOT NULL,
    base_revision TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS run_version ON runs(revision, rule_version);
CREATE TABLE IF NOT EXISTS attempts (
    run_sequence INTEGER NOT NULL REFERENCES runs(sequence),
    number INTEGER NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('success', 'partial', 'failed')),
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    payload TEXT NOT NULL,
    PRIMARY KEY (run_sequence, number)
);
CREATE TABLE IF NOT EXISTS targets (
    run_sequence INTEGER NOT NULL,
    number INTEGER NOT NULL,
    target TEXT NOT NULL,
    PRIMARY KEY (run_sequence, number, target),
    FOREIGN KEY (run_sequence, number) REFERENCES attempts(run_sequence, number)
);
CREATE INDEX IF NOT EXISTS target_lookup ON targets(target, run_sequence, number);
"""

# 검사 기록과 따로 둔다(`#1108`). 이미 있는 버전 1 DB 에 첫 오판 기록 때 더한다 — 검사 기록은 바꾸지 않는다.
_DISMISSALS = """
CREATE TABLE IF NOT EXISTS dismissals (
    id INTEGER PRIMARY KEY,
    target TEXT NOT NULL,
    rule TEXT NOT NULL,
    line INTEGER NOT NULL,
    evidence TEXT NOT NULL,
    revision TEXT NOT NULL,
    reason TEXT NOT NULL,
    user_answer TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
)"""


@dataclass(frozen=True)
class Attempt:
    """검사 결과 한 번. checked의 빈 판정 목록은 검사 완료·문제 미발견이다."""

    run_id: str
    revision: str
    rule_version: str
    number: int
    status: str
    checked: dict[str, list[dict]] = field(default_factory=dict)
    failed: dict[str, str] = field(default_factory=dict)
    excluded: dict[str, str] = field(default_factory=dict)
    base_revision: str = ""


def _read(paths: ProjectPaths) -> sqlite3.Connection | None:
    path = paths.diagnostic_db
    try:
        path.stat()
    except FileNotFoundError:
        return None
    conn = sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True,
                           timeout=sqlite_util.BUSY_TIMEOUT_MS / 1000)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("BEGIN")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version == 1:
            return conn
        if version != 0:
            raise ValueError(f"지원하지 않는 진단 DB 스키마 버전: {version}")
    except Exception:
        conn.close()
        raise
    conn.close()
    return None


def record(paths: ProjectPaths, attempt: Attempt) -> bool:
    """완료된 시도를 저장한다. 같은 실행·시도의 동일 재전송은 False다."""
    if not all((attempt.run_id, attempt.revision, attempt.rule_version)) or attempt.number < 1:
        raise ValueError("실행 ID, 리비전, 규칙 버전, 양의 시도 번호가 필요하다")
    checked, failed, excluded = map(set, (attempt.checked, attempt.failed, attempt.excluded))
    if "" in checked | failed | excluded or checked & failed or checked & excluded or failed & excluded:
        raise ValueError("검사·실패·제외 대상은 비어 있거나 중복될 수 없다")
    if not (
        (attempt.status == "success" and checked and not failed)
        or (attempt.status == "partial" and checked and failed)
        or (attempt.status == "failed" and failed and not checked)
    ):
        raise ValueError("시도 상태와 검사·실패 범위가 맞지 않는다")
    payload = json.dumps({"checked": attempt.checked, "failed": attempt.failed,
                          "excluded": attempt.excluded}, ensure_ascii=False,
                         sort_keys=True, allow_nan=False)
    identity = (attempt.revision, attempt.rule_version, attempt.base_revision)
    with closing(sqlite3.connect(paths.diagnostic_db)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        sqlite_util.apply(conn)
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            conn.executescript("BEGIN IMMEDIATE;\n" + _SCHEMA + "\nPRAGMA user_version = 1;\nCOMMIT;")
        elif version != 1:
            raise ValueError(f"지원하지 않는 진단 DB 스키마 버전: {version}")
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "INSERT INTO runs(run_id, revision, rule_version, base_revision) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(run_id) DO NOTHING", (attempt.run_id, *identity),
            )
            sequence, *stored = conn.execute(
                "SELECT sequence, revision, rule_version, base_revision FROM runs WHERE run_id = ?",
                (attempt.run_id,),
            ).fetchone()
            if tuple(stored) != identity:
                raise ValueError("같은 실행 ID의 리비전 또는 규칙 버전이 다르다")
            old = conn.execute(
                "SELECT status, payload FROM attempts WHERE run_sequence = ? AND number = ?",
                (sequence, attempt.number),
            ).fetchone()
            if old is not None:
                if old != (attempt.status, payload):
                    raise ValueError("같은 실행·시도 번호에 다른 결과가 이미 있다")
                return False
            conn.execute(
                "INSERT INTO attempts(run_sequence, number, status, payload) VALUES (?, ?, ?, ?)",
                (sequence, attempt.number, attempt.status, payload),
            )
            conn.executemany(
                "INSERT INTO targets(run_sequence, number, target) VALUES (?, ?, ?)",
                ((sequence, attempt.number, target) for target in checked | failed | excluded),
            )
    return True


def history(paths: ProjectPaths, run_id: str) -> list[dict]:
    conn = _read(paths)
    if conn is None:
        return []
    with closing(conn):
        rows = conn.execute(
            """SELECT run_id, revision, rule_version, base_revision, number, status, recorded_at, payload
                 FROM runs JOIN attempts ON sequence = run_sequence
                WHERE run_id = ? ORDER BY number""", (run_id,),
        )
        return [_result(row) for row in rows]


def _result(row: sqlite3.Row) -> dict:
    result = dict(row)
    result.update(json.loads(result.pop("payload")))
    return result


def latest_success(paths: ProjectPaths, rule_version: str) -> dict | None:
    """최근 등록된 성공 실행을 찾는다. 기존 실행의 재시도는 순서를 바꾸지 않는다."""
    conn = _read(paths)
    if conn is None:
        return None
    with closing(conn):
        row = conn.execute(
            """SELECT run_id, revision, rule_version, base_revision, number, status, recorded_at, payload
                 FROM runs JOIN attempts ON sequence = run_sequence
                WHERE rule_version = ? AND status = 'success'
                ORDER BY sequence DESC, number DESC LIMIT 1""", (rule_version,),
        ).fetchone()
        return _result(row) if row is not None else None


def latest_checked(paths: ProjectPaths, rule_version: str) -> dict[str, dict]:
    """대상마다 가장 최근 검사 결과 하나. 지금 규칙 버전의 결과가 있으면 그것을 먼저 고른다(`#1107`)."""
    conn = _read(paths)
    if conn is None:
        return {}
    out: dict[str, dict] = {}
    with closing(conn):
        for row in conn.execute(
            """SELECT run_id, revision, rule_version, number, payload
                 FROM runs JOIN attempts ON sequence = run_sequence
                ORDER BY rule_version = ? DESC, sequence DESC, number DESC""", (rule_version,),
        ):
            for target, findings in json.loads(row["payload"])["checked"].items():
                out.setdefault(target, {"run_id": row["run_id"], "revision": row["revision"],
                                        "rule_version": row["rule_version"], "findings": findings})
    return out


def checked_history(paths: ProjectPaths, rule_version: str) -> dict[str, list[dict]]:
    """대상마다 이 규칙 버전의 모든 검사 결과, 최신 먼저(`#1108`) — 재검사에서 빠진 「확인」을 찾는 재료다."""
    conn = _read(paths)
    if conn is None:
        return {}
    out: dict[str, list[dict]] = {}
    with closing(conn):
        for revision, payload in conn.execute(
            """SELECT revision, payload FROM runs JOIN attempts ON sequence = run_sequence
                WHERE rule_version = ? ORDER BY sequence DESC, number DESC""", (rule_version,),
        ):
            for target, findings in json.loads(payload)["checked"].items():
                out.setdefault(target, []).append({"revision": revision, "findings": findings})
    return out


def dismiss(paths: ProjectPaths, target: str, finding: dict, revision: str, reason: str, user_answer: str) -> None:
    """사용자가 오판으로 정한 지적을 남긴다(`#1108`)."""
    if not reason.strip() or not user_answer.strip():
        raise ValueError("오판 처리에는 이유(reason)와 사용자 답(user_answer)이 필요하다")
    with closing(sqlite3.connect(paths.diagnostic_db)) as conn:
        sqlite_util.apply(conn)
        with conn:
            conn.execute(_DISMISSALS)
            conn.execute(
                "INSERT INTO dismissals(target, rule, line, evidence, revision, reason, user_answer) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (target, finding["rule"], finding["line"], finding["evidence"], revision,
                 reason.strip(), user_answer.strip()))


def dismissals(paths: ProjectPaths) -> dict[str, list[dict]]:
    """대상마다 오판으로 정한 지적."""
    conn = _read(paths)
    if conn is None:
        return {}
    out: dict[str, list[dict]] = {}
    with closing(conn):
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'dismissals'").fetchone():
            for row in conn.execute("SELECT * FROM dismissals ORDER BY id"):
                out.setdefault(row["target"], []).append(dict(row))
    return out


def lookup(paths: ProjectPaths, revision: str, rule_version: str, targets: list[str], *,
           same_content: Callable[[str, str], bool] | None = None) -> dict:
    """맞는 버전의 검사 결과만 제공하고, 오래된 기록과 미검사를 구분한다.

    `same_content(target, 기록 리비전)` 이 참이면 리비전이 달라도 그 파일의 결과를 쓴다(`#1106`) — 커밋은 매일
    쌓이지만 파일은 대부분 그대로다. 비우면 리비전이 정확히 같은 결과만 쓴다. 규칙 버전은 늘 같아야 한다.
    """
    requested = sorted(set(targets))
    if not revision or not rule_version or not requested or "" in requested:
        raise ValueError("리비전, 규칙 버전, 검사 대상이 필요하다")
    found = {}
    unverified = set()
    older = set()
    conn = _read(paths)
    if conn is not None:
        with closing(conn):
            rows = conn.execute(
                """SELECT target, run_id, revision, rule_version, attempts.number, payload
                     FROM json_each(?) AS wanted JOIN targets ON target = wanted.value
                     JOIN runs ON sequence = targets.run_sequence
                     JOIN attempts ON attempts.run_sequence = targets.run_sequence
                                  AND attempts.number = targets.number
                    ORDER BY sequence DESC, attempts.number DESC""",
                (json.dumps(requested),),
            )
            payloads = {}
            for target, run_id, stored_rev, stored_rules, number, payload in rows:
                if target in found:
                    continue
                if stored_rules != rule_version or (
                        stored_rev != revision
                        and not (same_content is not None and same_content(target, stored_rev))):
                    older.add(target)
                    continue
                key = (run_id, number)
                if key not in payloads:
                    payloads[key] = json.loads(payload)
                checked = payloads[key]["checked"]
                if target in checked:
                    found[target] = {"run_id": run_id, "attempt": number, "revision": stored_rev,
                                     "findings": checked[target]}
                else:
                    unverified.add(target)
    missing = set(requested) - found.keys()
    if not missing:
        status = "applicable"
    elif found or unverified:
        status = "partial"
    elif older:
        status = "stale"
    else:
        status = "missing"
    return {"status": status, "results": found, "unverified": sorted(missing & unverified),
            "stale": sorted((missing & older) - unverified),
            "missing": sorted(missing - unverified - older)}
