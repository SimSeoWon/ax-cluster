"""프로젝트 트윈의 검사 실행 이력과 대상별 최근 결과."""
from __future__ import annotations

from contextlib import closing, contextmanager
from dataclasses import dataclass, field
import fcntl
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


@contextmanager
def _write_connection(paths: ProjectPaths, *, foreign_keys: bool = False):
    path = paths.diagnostic_db
    # WAL 연결 설정을 직렬화하고 쓰기 트랜잭션은 SQLite 잠금에 맡긴다.
    with closing(sqlite3.connect(path)) as conn:
        with path.with_name(f".{path.name}.wal.lock").open("ab") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if foreign_keys:
                conn.execute("PRAGMA foreign_keys = ON")
            sqlite_util.apply(conn)
        yield conn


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
    with _write_connection(paths, foreign_keys=True) as conn:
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
    """대상마다 이 규칙 버전의 가장 최근 검사 결과 하나(`#1107`). 대상이 있으면 검사했다는 뜻이다."""
    conn = _read(paths)
    if conn is None:
        return {}
    out: dict[str, dict] = {}
    with closing(conn):
        for row in conn.execute(
            """SELECT run_id, revision, payload FROM runs JOIN attempts ON sequence = run_sequence
                WHERE rule_version = ? ORDER BY sequence DESC, number DESC""", (rule_version,),
        ):
            for target, findings in json.loads(row["payload"])["checked"].items():
                out.setdefault(target, {"run_id": row["run_id"], "revision": row["revision"], "findings": findings})
    return out


def dismiss(paths: ProjectPaths, target: str, finding: dict, revision: str, reason: str, user_answer: str) -> None:
    """사용자가 오판으로 정한 지적을 남긴다(`#1108`)."""
    if not reason.strip() or not user_answer.strip():
        raise ValueError("오판 처리에는 이유(reason)와 사용자 답(user_answer)이 필요하다")
    with _write_connection(paths) as conn:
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


# ── H 번호와 사람의 상태 (`#1116`) ─────────────────────────────────────────────

_MARKS = """
CREATE TABLE IF NOT EXISTS marks (
    id INTEGER PRIMARY KEY,
    target TEXT NOT NULL,
    unit TEXT NOT NULL,
    state TEXT NOT NULL,
    run_id TEXT NOT NULL,
    revision TEXT NOT NULL,
    findings TEXT NOT NULL,
    note TEXT NOT NULL,
    by TEXT NOT NULL,
    branch TEXT NOT NULL,
    commit_sha TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
)"""


def numbers(paths: ProjectPaths) -> dict[tuple[str, str], int]:
    """(검사 대상, 클래스) → H 번호. 처음 의심으로 저장된 시도의 삽입 순서를 따른다."""
    conn = _read(paths)
    if conn is None:
        return {}
    with closing(conn):
        rows = conn.execute(
            """SELECT checked.key AS target, json_extract(finding.value, '$.unit') AS unit
                 FROM attempts AS a, json_each(a.payload, '$.checked') AS checked,
                      json_each(checked.value) AS finding
                WHERE json_type(finding.value, '$.unit') = 'text'
                  AND json_extract(finding.value, '$.verdict') <> ''
                GROUP BY target, unit
                ORDER BY MIN(a.rowid), target, unit"""
        ).fetchall()
    return {(row["target"], row["unit"]): n for n, row in enumerate(rows, 1)}


def mark(paths: ProjectPaths, target: str, unit: str, state: str, *, run_id: str, revision: str,
         findings: list, note: str, by: str, previous: int | None, branch: str = "", commit: str = "") -> bool:
    """클래스의 상태를 남긴다. 읽은 뒤 다른 상태가 기록됐으면 다시 읽도록 거절한다."""
    with _write_connection(paths) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(_MARKS)
            last = conn.execute("SELECT MAX(id) FROM marks WHERE target = ? AND unit = ?", (target, unit)).fetchone()
            if last[0] != previous:
                return False
            conn.execute(
                "INSERT INTO marks(target, unit, state, run_id, revision, findings, note, by, branch, commit_sha) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (target, unit, state, run_id, revision, json.dumps(findings, ensure_ascii=False), note.strip(), by.strip(),
                 branch.strip(), commit.strip()))
    return True


def marks(paths: ProjectPaths) -> dict[tuple[str, str], dict]:
    """클래스마다 사람이 마지막으로 정한 상태."""
    conn = _read(paths)
    if conn is None:
        return {}
    out: dict[tuple[str, str], dict] = {}
    with closing(conn):
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'marks'").fetchone():
            for row in conn.execute("SELECT * FROM marks ORDER BY id"):
                out[row["target"], row["unit"]] = {**dict(row), "findings": json.loads(row["findings"])}
    return out


_REVIEWS = """
CREATE TABLE IF NOT EXISTS health_reviews (
    id INTEGER PRIMARY KEY,
    target TEXT NOT NULL,
    unit TEXT NOT NULL,
    revision TEXT NOT NULL,
    payload TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
)"""


def record_review(paths: ProjectPaths, target: str, unit: str, revision: str, review: dict) -> None:
    """검토 기록을 클래스별로 쌓는다. 같은 결과의 연속 재전송은 한 번만 저장한다."""
    payload = json.dumps(review, ensure_ascii=False, sort_keys=True)
    with _write_connection(paths) as conn:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(_REVIEWS)
            conn.execute("CREATE INDEX IF NOT EXISTS health_review_lookup ON health_reviews(target, unit, id)")
            latest = conn.execute(
                "SELECT revision, payload FROM health_reviews WHERE target = ? AND unit = ? ORDER BY id DESC LIMIT 1",
                (target, unit),
            ).fetchone()
            if latest != (revision, payload):
                conn.execute("INSERT INTO health_reviews(target, unit, revision, payload) VALUES (?, ?, ?, ?)",
                             (target, unit, revision, payload))


def reviews(paths: ProjectPaths) -> dict[tuple[str, str], dict]:
    """클래스마다 가장 최근 검토 결과를 읽는다."""
    conn = _read(paths)
    if conn is None:
        return {}
    with closing(conn):
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'health_reviews'").fetchone():
            return {}
        rows = conn.execute(
            """SELECT target, unit, revision, payload, recorded_at FROM health_reviews
               WHERE id IN (SELECT MAX(id) FROM health_reviews GROUP BY target, unit)"""
        ).fetchall()
    return {(r["target"], r["unit"]): {**json.loads(r["payload"]), "revision": r["revision"],
                                      "recorded_at": r["recorded_at"]} for r in rows}
