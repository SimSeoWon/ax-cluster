"""일감 하나씩 — 작업 잠금 상태(`#883` T1).

    acquire(root, N, branch=…, start_rev=…)   빈 자리면 N 을 활성으로 · 같은 N 이면 이어감
    pause(root, N)                             활성 N 을 보류로 옮기고 자리를 비운다
    release(root, N, op="complete"|"cancel"|"finish")   활성·보류에서 N 을 지운다
        finish — `issue_flow.finish` 가 main 적용·마감 추적 등록 뒤 푼다(`#884` T5, 사용자 결정
                 2026-11-04 「잠금은 마감 때 푼다 — 세션은 곧바로 다음으로 간다」)
    current(root) / is_tracked(root, N)        조회
    reserve_piece(root, 워커, …) / note_piece / release_piece   골조 분산 조각의 워커 예약(`#1372`)
        워커 하나에 실행 중 하나 — 웨이파인더 노드와 조각을 합쳐 `_worker_holder` 한 곳에서 판정한다.
        해제는 호출자가 원격 종료를 확인했거나 사람이 사유를 적었을 때만 부른다(근거 없는 해제 거절)
    (`#1195` 실측 점유·넘김은 `#1333` 에서 없앴다 — 옛 장부의 `verify`·`handover` 칸은 읽기만 하고 쓰지 않는다)

사용자 결정(2026-11-04): 일감 작업을 시작하면 그 일감이 **완료·보류·취소** 되기 전에는 다른 일감을
시작하지 않는다. **보류는 잠금을 푼다**(브랜치는 남는다) — 다시 이어가는 것은 같은 일감을 다시
시작(`acquire`)하는 것이다. 그래서 상태는 **활성 한 칸(`active`)과 보류 목록(`paused`)** 이다.

[중요] **못 읽는 상태 파일은 덮어쓰지 않는다** — 깨졌거나 형식이 다르면 `IssueLockError` 로 멈춘다
(`fix_index` 와 같은 원칙). 조용히 비우면 잠금이 사라져 두 일감이 동시에 열린다.
[중요] **모든 변경은 파일 잠금(`.issue_lock.lock` flock) 안에서 읽고 쓴다** — 쓰기는 임시 파일 +
`os.replace` 로 원자적이다. 동시에 두 `acquire` 가 와도 이기는 쪽은 하나다.
[주의] 이 모듈은 네트워크·Redmine·git 을 부르지 않는다 — 배선은 `issue_flow`(T2)·`redmine`(T4) 몫이다.
모든 변경은 `history`(최근 `HISTORY_CAP` 건)에 쌓이고 `logf` 로 한 줄씩 찍힌다.
"""
from __future__ import annotations

import fcntl
import json
import re
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from master import json_state as JS

SCHEMA = 1
STATE_NAME = "issue_lock.json"
LOCK_NAME = ".issue_lock.lock"
HISTORY_CAP = 50
RELEASE_OPS = ("complete", "cancel", "finish")
NODE_RUNNING, NODE_REVIEW, NODE_REWORK = "running", "review", "rework"
NODE_ACCEPTED = "accepted"   # `#1050` T3 — 검수 통과를 기록했고 티켓 마감·맵 갱신·해제가 남은 상태
NODE_FAMILIES = ("codex", "claude")   # `#1050` T2 — 노드 배정의 작성 계열(발주 지휘자 모드)


class IssueLockError(RuntimeError):
    """상태 파일을 믿을 수 없다 — 사유 문장을 담는다. 파일은 건드리지 않았다."""


def default_root(project: str = "AXCluster") -> Path:
    from master.context_search.paths import resolve
    return Path(resolve(project).root)


def state_path(root) -> Path:
    return Path(root) / STATE_NAME


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _empty() -> dict:
    return {"schema": SCHEMA, "active": None, "paused": {}, "history": []}


def _bad(p: Path, why: str) -> IssueLockError:
    return IssueLockError(f"일감 잠금 상태를 믿을 수 없다 ({p}: {why}) — 덮어쓰지 않았다, 사람이 확인한다")


def _check_rec(p: Path, rec, where: str) -> None:
    if not isinstance(rec, dict) or not isinstance(rec.get("issue_id"), int):
        raise _bad(p, f"{where} 기록 형식이 아니다")


def _load(root) -> dict:
    p = state_path(root)
    if not p.exists():
        return _empty()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise _bad(p, f"읽기 실패 {type(e).__name__}") from e
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise _bad(p, f"알 수 없는 형식(schema={data.get('schema') if isinstance(data, dict) else '?'})")
    active, paused, hist = data.get("active"), data.get("paused"), data.get("history")
    if active is not None:
        _check_rec(p, active, "active")
    if not isinstance(paused, dict):
        raise _bad(p, "paused 가 사전이 아니다")
    for k, rec in paused.items():
        _check_rec(p, rec, f"paused[{k}]")
        if str(rec["issue_id"]) != k:
            raise _bad(p, f"paused[{k}] 의 issue_id 가 {rec['issue_id']} 다")
    if not isinstance(hist, list):
        raise _bad(p, "history 가 목록이 아니다")
    if active is not None and str(active["issue_id"]) in paused:
        raise _bad(p, f"#{active['issue_id']} 가 활성과 보류에 동시에 있다")
    verify = data.get("verify", {})
    if not isinstance(verify, dict):
        raise _bad(p, "verify 가 사전이 아니다")
    for k, rec in verify.items():
        _check_rec(p, rec, f"verify[{k}]")
        if (str(rec["issue_id"]) != k or not isinstance(rec.get("items"), list)
                or (active is not None and str(active["issue_id"]) == k) or k in paused):
            raise _bad(p, f"verify[{k}] 기록이 잘못됐거나 활성·보류와 겹친다")
    handover = data.get("handover", {})
    if not isinstance(handover, dict) or not all(
            isinstance(v, list) and all(isinstance(i, dict) and isinstance(i.get("issue_id"), int) for i in v)
            for v in handover.values()):
        raise _bad(p, "handover 형식이 아니다")
    nodes = data.get("node_assignments", {})
    if not isinstance(nodes, dict):
        raise _bad(p, "node_assignments 가 사전이 아니다")
    running = set()
    for k, rec in nodes.items():
        _check_rec(p, rec, f"node_assignments[{k}]")
        worker = rec.get("worker")
        if (str(rec["issue_id"]) != k or rec["issue_id"] <= 0
                or type(rec.get("root_id")) is not int or rec["root_id"] <= 0
                or not isinstance(worker, str) or not worker.strip()
                or not isinstance(rec.get("assignment_id"), str) or not rec["assignment_id"]
                or rec.get("state") not in (NODE_RUNNING, NODE_REVIEW, NODE_REWORK, NODE_ACCEPTED)
                or k in paused or (active and rec["issue_id"] == active["issue_id"])):
            raise _bad(p, f"node_assignments[{k}] 기록이 잘못됐거나 단독 잠금과 겹친다")
        if rec["state"] == NODE_RUNNING:
            key = worker.casefold()
            if key in running:
                raise _bad(p, f"워커 {worker} 에 실행 중인 노드가 둘 이상이다")
            running.add(key)
    pieces = data.get("piece_reservations", {})
    if not isinstance(pieces, dict):
        raise _bad(p, "piece_reservations 가 사전이 아니다")
    for k, rec in pieces.items():
        if (not isinstance(rec, dict)
                or not all(isinstance(rec.get(f), str) and rec[f].strip()
                           for f in ("worker", "reservation_id", "project", "since"))
                or not all(isinstance(rec.get(f), str) for f in ("work_id", "task_id", "note"))
                or rec["worker"].casefold() != k
                or not isinstance(rec.get("owner"), dict)
                or not isinstance(rec.get("runs"), list)
                or not all(isinstance(r, dict) and isinstance(r.get("run_id"), str) and r["run_id"]
                           for r in rec["runs"])):
            raise _bad(p, f"piece_reservations[{k}] 기록이 잘못됐다")
        if k in running:
            raise _bad(p, f"워커 {rec['worker']} 에 실행 중인 노드와 조각이 함께 있다")
    return data


def _save(root, data: dict) -> None:
    JS.write_json(state_path(root), data, sort_keys=True)


def _locked(root):
    return JS.locked(root, LOCK_NAME)


@contextmanager
def node_guard(root, issue_id: int):
    """같은 티켓의 배정 변경과 외부 쓰기를 직렬화한다. 전역 상태 잠금보다 먼저 잡는다."""
    if type(issue_id) is not int or issue_id <= 0:
        raise ValueError("양의 정수 노드 일감 번호가 필요하다")
    directory = Path(root) / ".node_locks"
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / str(issue_id)).open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _emit(logf, issue_id, op: str, msg: str) -> str:
    line = f"[issue_lock] #{issue_id} {op}: {msg}"
    if logf:
        logf(line)
    return line


def _record(data: dict, op: str, issue_id: int, by: str, why: str) -> None:
    hist = data["history"]
    hist.append({"at": _now(), "op": op, "issue_id": issue_id, "by": by, "why": why})
    if len(hist) > HISTORY_CAP:
        del hist[:len(hist) - HISTORY_CAP]


def _refuse(logf, issue_id, op: str, reason: str, why: str, **extra) -> dict:
    line = _emit(logf, issue_id, op, f"거절({reason}) — {why}")
    return {"ok": False, "issue_id": issue_id, "reason": reason, "why": why, "log": [line], **extra}


# ── 조회 ────────────────────────────────────────────────────────────────────

def current(root) -> dict | None:
    """활성 기록(사본) 또는 None."""
    with _locked(root):
        a = _load(root)["active"]
    return dict(a) if a else None


def paused(root) -> dict:
    """보류 기록 `{issue_id(int): 기록}`."""
    with _locked(root):
        p = _load(root)["paused"]
    return {int(k): dict(v) for k, v in p.items()}


def is_tracked(root, issue_id) -> bool:
    """활성이거나 보류에 있으면 True — 「완료」 관문이 손 닫기를 막을지 정하는 데 쓴다(`#889` — 작업 중이면 막음)."""
    n = int(issue_id)
    with _locked(root):
        data = _load(root)
    a = data["active"]
    return bool(a and a["issue_id"] == n) or str(n) in data["paused"] or str(n) in data.get("node_assignments", {})


def node_assignments(root) -> dict[int, dict]:
    """분산 배정 상태의 스냅샷. 단독 잠금과 같은 파일을 대조한다."""
    if not state_path(root).exists():
        return {}
    with _locked(root):
        return {int(k): dict(v) for k, v in _load(root).get("node_assignments", {}).items()}


def snapshot(root) -> tuple[dict | None, dict[int, dict], dict[int, dict]]:
    """원자 교체되는 잠금 장부를 한 번 읽는다. 드라이런에서는 파일과 flock을 만들지 않는다."""
    data = _load(root)
    return (data["active"], {int(k): rec for k, rec in data["paused"].items()},
            {int(k): rec for k, rec in data.get("node_assignments", {}).items()})


def _worker_holder(data: dict, worker: str) -> dict | None:
    """그 워커를 지금 쓰는 작업 `{kind, holder, label}` 또는 None — 노드·조각 공통 판정(`#1372`)."""
    key = worker.strip().casefold()
    for rec in data.get("node_assignments", {}).values():
        if rec["state"] == NODE_RUNNING and rec["worker"].casefold() == key:
            return {"kind": "node", "holder": rec["issue_id"], "label": f"노드 #{rec['issue_id']}"}
    rec = data.get("piece_reservations", {}).get(key)
    if rec:
        what = rec["task_id"] or rec["work_id"] or "조각 배정 전"
        return {"kind": "piece", "holder": rec["reservation_id"], "label": f"조각 {rec['project']}/{what}"}
    return None


def busy_workers(root) -> dict[str, dict]:
    """실행 중으로 잡힌 워커 `{소문자 워커: {kind, holder, label}}` — 읽기만 하고 파일을 만들지 않는다."""
    data = _load(root)
    names = {r["worker"].casefold() for r in data.get("node_assignments", {}).values()
             if r["state"] == NODE_RUNNING} | set(data.get("piece_reservations", {}))
    return {name: _worker_holder(data, name) for name in sorted(names)}


def piece_reservations(root) -> dict[str, dict]:
    """조각 예약 `{소문자 워커: 기록}` 의 스냅샷(읽기 전용)."""
    return json.loads(json.dumps(_load(root).get("piece_reservations", {})))


# ── 변경 ────────────────────────────────────────────────────────────────────

def acquire(root, issue_id, *, branch: str, start_rev: str, by: str = "", why: str = "",
            logf=None) -> dict:
    """N 을 활성으로 — 빈 자리 · 같은 N 활성(`already`) · N 보류 중 빈 자리(`resumed`)면 ok.

    다른 일감이 활성이면 `reason="busy"` 로 거절한다. 다른 일감의 **보류**는 막지 않는다.
    """
    n = int(issue_id)
    with _locked(root):
        data = _load(root)
        if str(n) in data.get("node_assignments", {}):
            return _refuse(logf, n, "acquire", "node_assigned", f"#{n} 는 분산 노드 배정으로 관리 중이다")
        a = data["active"]
        if a and a["issue_id"] == n:
            line = _emit(logf, n, "acquire", f"이미 활성 — {a.get('branch')} · 시작 {str(a.get('start_rev'))[:12]}")
            return {"ok": True, "issue_id": n, "already": True, "record": dict(a), "log": [line]}
        if a:
            h = a["issue_id"]
            return _refuse(logf, n, "acquire", "busy",
                           f"#{h} 작업이 진행 중이다({a.get('branch')}) — 일감은 하나씩 한다. "
                           f"#{h} 를 완료하거나, 보류(pause) 또는 취소(cancel)한 뒤 시작한다",
                           holder=h, state="active")
        now = _now()
        prev = data["paused"].pop(str(n), None)
        if prev:
            rec = {**prev, "state": "active", "updated": now}
            rec.pop("paused_at", None)
            rec.setdefault("branch", branch)
            rec.setdefault("start_rev", start_rev)
            op, msg = "resume", f"보류에서 재개 — {rec.get('branch')} · 시작 {str(rec.get('start_rev'))[:12]}"
        else:
            rec = {"issue_id": n, "state": "active", "branch": branch, "start_rev": start_rev,
                   "since": now, "updated": now}
            op, msg = "acquire", f"활성 — {branch} · 시작 {str(start_rev)[:12]}"
        data["active"] = rec
        _record(data, op, n, by, why)
        _save(root, data)
        line = _emit(logf, n, op, msg)
    out = {"ok": True, "issue_id": n, "record": dict(rec), "log": [line]}
    if prev:
        out["resumed"] = True
    return out


def note_author(root, issue_id, family: str, *, client: str = "", logf=None) -> dict:
    """활성 N 의 기록에 작성 계열을 더한다(`#920`) — 중복 없이 순서대로. 활성이 N 이 아니면 거절.

    교대가 있으면 계열이 여럿 쌓인다. 보류 기록에도 그대로 남아 재개 뒤까지 이어진다.
    """
    n = int(issue_id)
    with _locked(root):
        data = _load(root)
        a = data["active"]
        if not a or a["issue_id"] != n:
            return _refuse(logf, n, "author", "not_active", f"#{n} 는 활성 일감이 아니다")
        authors = list(a.get("authors") or [])
        if family not in authors:
            authors.append(family)
        a["authors"] = authors
        a["updated"] = _now()
        _record(data, "author", n, client or "unknown", f"작성 계열 {family}")
        _save(root, data)
        line = _emit(logf, n, "author", f"작성 계열 {family} (client={client or '없음'}) · 누적 {authors}")
    return {"ok": True, "issue_id": n, "authors": authors, "log": [line]}


def pause(root, issue_id, *, by: str = "", why: str = "", logf=None) -> dict:
    """활성 N 을 보류로 옮기고 활성 자리를 비운다 — 활성이 N 이 아니면 거절."""
    n = int(issue_id)
    with _locked(root):
        data = _load(root)
        a = data["active"]
        if not a or a["issue_id"] != n:
            holder = a["issue_id"] if a else None
            state = "paused" if str(n) in data["paused"] else "absent"
            return _refuse(logf, n, "pause", "not_active",
                           f"#{n} 는 활성 일감이 아니다(지금 활성 {'#' + str(holder) if holder else '없음'}"
                           f" · #{n} 상태 {state})", holder=holder, state=state)
        now = _now()
        rec = {**a, "state": "paused", "paused_at": now, "updated": now}
        data["paused"][str(n)] = rec
        data["active"] = None
        _record(data, "pause", n, by, why)
        _save(root, data)
        line = _emit(logf, n, "pause", f"보류 — 잠금 해제 · 브랜치 {rec.get('branch')} 유지")
    return {"ok": True, "issue_id": n, "record": dict(rec), "log": [line]}


def release(root, issue_id, *, op: str, by: str = "", why: str = "", logf=None) -> dict:
    """완료·취소 — 활성 또는 보류에서 N 을 지운다. 어디에도 없으면 거절."""
    n = int(issue_id)
    if op not in RELEASE_OPS:
        return _refuse(logf, n, "release", "bad_op", f"op 는 {'/'.join(RELEASE_OPS)} 중 하나다 — {op!r}")
    with _locked(root):
        data = _load(root)
        a = data["active"]
        if a and a["issue_id"] == n:
            rec, was = a, "active"
            data["active"] = None
        elif str(n) in data["paused"]:
            rec, was = data["paused"].pop(str(n)), "paused"
        else:
            return _refuse(logf, n, op, "not_tracked", f"#{n} 는 활성·보류 어디에도 없다", state="absent")
        _record(data, op, n, by, why)
        _save(root, data)
        line = _emit(logf, n, op, f"해제({was}→없음) — 브랜치 {rec.get('branch')}")
    return {"ok": True, "issue_id": n, "op": op, "was": was, "record": dict(rec), "log": [line]}


def reserve_node(root, issue_id: int, *, root_id: int, worker: str, family: str = "", cycle: int = 0,
                 child_branch: str = "", child_base: str = "", logf=None) -> dict:
    """마스터가 발주 조건을 확인한 노드를 예약한다. 발주·SSH 호출은 이 함수 밖에서 한다.

    `family` (`#1050` T2) 는 발주한 워커 지휘자 모드(`codex`/`claude`)다 — 작성 계열은 서버가 정한 이 값에서만
    온다(워커 자기신고를 받지 않는다). 비우면 기록하지 않고, 그 배정은 원격 착수가 거절된다.
    `cycle`·`child_branch`·`child_base` (`#1068`) 는 서버가 Root 에서 만든 이번 사이클 자식 브랜치와 그 기준이다 —
    원격 착수는 이 값을 그대로 워커에 준다. 비우면 그 배정은 원격 착수가 거절된다.
    """
    if (type(issue_id) is not int or type(root_id) is not int or min(issue_id, root_id) <= 0
            or issue_id == root_id or not isinstance(worker, str) or not worker.strip()):
        return _refuse(logf, issue_id, "reserve_node", "invalid", "노드 번호·Root 번호·워커가 필요하다")
    if family not in ("",) + NODE_FAMILIES:
        return _refuse(logf, issue_id, "reserve_node", "invalid", f"작성 계열은 {'/'.join(NODE_FAMILIES)} 중 하나다")
    worker = worker.strip()
    with node_guard(root, issue_id), _locked(root):
        data = _load(root)
        active = data["active"]
        key = str(issue_id)
        nodes = data.setdefault("node_assignments", {})
        if (active and active["issue_id"] == issue_id) or key in data["paused"]:
            return _refuse(logf, issue_id, "reserve_node", "local_tracked", "단독 잠금에 이미 등록됐다")
        prev = nodes.get(key)
        if prev and (prev["state"] != NODE_REWORK or prev["root_id"] != root_id):
            return _refuse(logf, issue_id, "reserve_node", "node_busy", "이미 배정됐거나 검수 대기 중이다")
        held = _worker_holder(data, worker)
        if held:
            return _refuse(logf, issue_id, "reserve_node", "worker_busy",
                           f"{worker} 는 이미 실행 중이다({held['label']})", holder=held["holder"])
        rec = {"issue_id": issue_id, "root_id": root_id, "worker": worker, "assignment_id": uuid4().hex,
               "state": NODE_RUNNING, "updated": _now()}
        if family:
            rec["family"] = family
        if cycle and child_branch and re.fullmatch(r"[0-9a-f]{40}", child_base or ""):
            rec.update(cycle=int(cycle), child_branch=child_branch, child_base=child_base)
        if prev:
            rec["rework"] = True
        nodes[key] = rec
        _record(data, "reserve_node", issue_id, worker, rec["assignment_id"])
        _save(root, data)
    return {"ok": True, "record": dict(rec), "log": [_emit(logf, issue_id, "reserve_node", worker)]}


# ── 조각 예약 (`#1372`) ─────────────────────────────────────────────────────

def _piece_log(logf, worker: str, op: str, msg: str) -> str:
    line = f"[issue_lock] 조각 예약 {worker} {op}: {msg}"
    if logf:
        logf(line)
    return line


def _piece_refuse(logf, worker, op: str, reason: str, why: str, **extra) -> dict:
    line = _piece_log(logf, worker, op, f"거절({reason}) — {why}")
    return {"ok": False, "worker": worker, "reason": reason, "why": why, "log": [line], **extra}


def reserve_piece(root, worker: str, *, project: str, owner: dict, work_id: str = "", logf=None) -> dict:
    """골조 분산이 큐 claim **전에** 워커를 잡는다. 노드든 조각이든 실행 중이면 `worker_busy`.

    `owner` 는 파견 프로세스의 신원이다 — claim 전에 그 프로세스가 죽은 예약을 다음 파견이 가려내는 근거다.
    """
    if (not isinstance(worker, str) or not worker.strip() or not isinstance(project, str) or not project.strip()
            or not isinstance(owner, dict) or not owner):
        return _piece_refuse(logf, worker, "reserve", "invalid", "워커·프로젝트·파견 프로세스 신원이 필요하다")
    worker = worker.strip()
    with _locked(root):
        data = _load(root)
        held = _worker_holder(data, worker)
        if held:
            return _piece_refuse(logf, worker, "reserve", "worker_busy", f"{held['label']} 이 예약 중",
                                 holder=held["holder"], label=held["label"])
        now = _now()
        rec = {"worker": worker, "reservation_id": uuid4().hex, "project": project.strip(),
               "work_id": work_id or "", "task_id": "", "owner": dict(owner), "runs": [], "note": "",
               "since": now, "updated": now}
        data.setdefault("piece_reservations", {})[worker.casefold()] = rec
        _record(data, "reserve_piece", 0, worker, f"{rec['reservation_id']} {project} {work_id}".strip())
        _save(root, data)
    return {"ok": True, "record": json.loads(json.dumps(rec)),
            "log": [_piece_log(logf, worker, "reserve", f"{project} {work_id} · {rec['reservation_id'][:8]}")]}


def _current_piece(data: dict, worker: str, reservation_id: str) -> dict | None:
    rec = data.get("piece_reservations", {}).get(str(worker).strip().casefold())
    return rec if rec and reservation_id and rec["reservation_id"] == reservation_id else None


def note_piece(root, worker: str, reservation_id: str, *, task_id: str = "", work_id: str = "",
               run: dict | None = None, note: str = "", logf=None) -> dict:
    """예약에 집은 조각·원격 실행 번호·유지 사유를 더한다. 실행 번호는 **원격을 띄우기 전에** 적는다."""
    if run is not None and (not isinstance(run, dict) or not isinstance(run.get("run_id"), str) or not run["run_id"]):
        return _piece_refuse(logf, worker, "note", "invalid", "실행 번호가 필요하다")
    with _locked(root):
        data = _load(root)
        rec = _current_piece(data, worker, reservation_id)
        if rec is None:
            return _piece_refuse(logf, worker, "note", "stale_reservation", "현재 예약 번호와 다르다")
        if task_id:
            rec["task_id"] = task_id
        if work_id:
            rec["work_id"] = work_id
        if run is not None:
            rec["runs"].append(dict(run))
        if note:
            rec["note"] = note
        rec["updated"] = _now()
        _save(root, data)
        out = json.loads(json.dumps(rec))
    msg = " · ".join(x for x in (task_id, f"실행 {run['run_id'][:8]}" if run else "", note) if x)
    return {"ok": True, "record": out, "log": [_piece_log(logf, worker, "note", msg or "갱신")]}


def release_piece(root, worker: str, reservation_id: str, *, by: str, why: str, logf=None) -> dict:
    """예약을 푼다. 🔴 호출자가 원격 종료를 확인했거나 사람이 푸는 자리다 — 주체와 근거가 없으면 거절한다."""
    if not str(by or "").strip() or not str(why or "").strip():
        return _piece_refuse(logf, worker, "release", "invalid", "해제 주체와 근거가 필요하다")
    with _locked(root):
        data = _load(root)
        rec = _current_piece(data, worker, reservation_id)
        if rec is None:
            return _piece_refuse(logf, worker, "release", "stale_reservation", "현재 예약 번호와 다르다")
        del data["piece_reservations"][rec["worker"].casefold()]
        _record(data, "release_piece", 0, by, f"{rec['worker']} {reservation_id} {rec['task_id']} · {why}")
        _save(root, data)
    return {"ok": True, "record": rec, "log": [_piece_log(logf, rec["worker"], "release", f"{by} — {why}")]}


WAYFINDER_CYCLE_STATES = ("open", "closed")


def wayfinder_cycle(root, root_id: int) -> dict:
    """`#1068` — Root 의 현재 사이클 `{cycle, state}`. 기록이 없으면 사이클 1 · open.

    원자 교체되는 장부를 한 번 읽는다 — 드라이런에서 파일과 flock 을 만들지 않는다(`snapshot` 과 같다).
    """
    data = _load(root)
    rec = (data.get("wayfinder_cycles") or {}).get(str(root_id))
    if not isinstance(rec, dict) or type(rec.get("cycle")) is not int or rec.get("state") not in WAYFINDER_CYCLE_STATES:
        return {"root_id": root_id, "cycle": 1, "state": "open"}
    return {"root_id": root_id, "cycle": rec["cycle"], "state": rec["state"]}


def set_wayfinder_cycle(root, root_id: int, *, cycle: int, state: str, by: str, why: str, logf=None) -> dict:
    """`#1068` — 사람이 정한 사이클 판정(다음 사이클 · 마감)을 남긴다. 사이클은 줄지 않는다."""
    if (type(root_id) is not int or root_id <= 0 or type(cycle) is not int or cycle <= 0
            or state not in WAYFINDER_CYCLE_STATES or not by.strip() or not why.strip()):
        return _refuse(logf, root_id, "wayfinder_cycle", "invalid", "Root·사이클·상태·주체·근거가 필요하다")
    with _locked(root):
        data = _load(root)
        cycles = data.setdefault("wayfinder_cycles", {})
        cur = cycles.get(str(root_id)) or {"cycle": 1}
        if cycle < int(cur.get("cycle") or 1):
            return _refuse(logf, root_id, "wayfinder_cycle", "invalid", f"사이클은 줄지 않는다 (현재 {cur.get('cycle')})")
        # `#1071` — 노드 기록(`nodes`)은 사이클 판정이 지우지 않는다(next·close 뒤 마감 추적 등록이 그것을 읽는다)
        cycles[str(root_id)] = {"cycle": cycle, "state": state, "updated": _now(),
                                **({"nodes": cur["nodes"]} if isinstance(cur.get("nodes"), dict) else {})}
        _record(data, f"wayfinder_cycle_{state}", root_id, by, f"r{cycle} {why}")
        _save(root, data)
    return {"ok": True, "root_id": root_id, "cycle": cycle, "state": state,
            "log": [_emit(logf, root_id, "wayfinder_cycle", f"r{cycle} {state}")]}


def note_cycle_node(root, root_id: int, *, cycle: int, issue_id: int, family: str, base: str, end: str,
                    hashes, by: str = "master", logf=None) -> dict:
    """`#1071` — 검수 통과한 노드의 작성 계열과 커밋 범위를 사이클 기록에 남긴다(멱등).

    배정 기록(`node_assignments`)은 검수 마감(`finished`) 때 지워진다. 그런데 노드 커밋은 issue_finish 를
    거치지 않아 마감 추적(issue_track)에도 없으므로, 리뷰가 실제 작성 계열을 찾을 자리가 사라진다
    (실측 2026-11-29 591ee48·6059343 이 활성 잠금 #1062 의 계열로 리뷰됐다). 사이클 close 가 이 기록으로
    노드마다 추적 라운드를 등록한다. `family` 는 서버가 발주 때 정한 값(#1050)이다 — 워커 자기신고가 아니다.
    """
    sha = re.compile(r"[0-9a-f]{40}")
    hashes = [h for h in (hashes or ())]
    if (type(root_id) is not int or root_id <= 0 or type(cycle) is not int or cycle <= 0
            or type(issue_id) is not int or issue_id <= 0 or family not in NODE_FAMILIES
            or not sha.fullmatch(base or "") or not sha.fullmatch(end or "")
            or not hashes or not all(isinstance(h, str) and sha.fullmatch(h) for h in hashes)):
        return _refuse(logf, issue_id, "cycle_node", "invalid",
                       f"Root·사이클·노드·작성 계열({'/'.join(NODE_FAMILIES)})·base·end·해시(40자리)가 필요하다")
    entry = {"issue_id": issue_id, "family": family, "base": base, "end": end, "hashes": hashes}
    with _locked(root):
        data = _load(root)
        cycles = data.setdefault("wayfinder_cycles", {})
        rec = cycles.setdefault(str(root_id), {"cycle": 1, "state": "open", "updated": _now()})
        nodes = rec.setdefault("nodes", {}).setdefault(str(cycle), {})
        prev = nodes.get(str(issue_id))
        if prev and {k: prev.get(k) for k in entry} == entry:
            return {"ok": True, "already": True, "entry": entry,
                    "log": [_emit(logf, issue_id, "cycle_node", f"이미 기록됨 — Root #{root_id} r{cycle}")]}
        nodes[str(issue_id)] = {**entry, "at": _now()}
        _record(data, "cycle_node", issue_id, by, f"Root #{root_id} r{cycle} · {family} · {end[:12]} · 해시 {len(hashes)}")
        _save(root, data)
    return {"ok": True, "already": False, "entry": entry,
            "log": [_emit(logf, issue_id, "cycle_node", f"Root #{root_id} r{cycle} 기록 — {family} · {end[:12]}")]}


def _cycle_node_groups(root, root_id: int) -> dict:
    data = _load(root)
    rec = (data.get("wayfinder_cycles") or {}).get(str(root_id)) or {}
    return (rec.get("nodes") or {}) if isinstance(rec, dict) else {}


def _sorted_cycle_nodes(nodes: dict) -> list[dict]:
    return [dict(v) for _, v in sorted(nodes.items(), key=lambda kv: int(kv[0])) if isinstance(v, dict)]


def cycle_nodes(root, root_id: int, cycle: int) -> list:
    """`#1071` — 그 사이클에 검수 통과로 기록된 노드들(읽기 전용 · 파일을 만들지 않는다)."""
    groups = _cycle_node_groups(root, root_id)
    return _sorted_cycle_nodes(groups.get(str(cycle)) or {})


def cycle_nodes_through(root, root_id: int, final_cycle: int) -> list[tuple[int, dict]]:
    """`#1092` — 최종 사이클까지의 (사이클, 검수 통과 노드)를 번호 순으로 읽는다(쓰기 0)."""
    groups = _cycle_node_groups(root, root_id)
    result = []
    for key, nodes in sorted(groups.items(), key=lambda kv: int(kv[0])):
        cycle = int(key)
        if cycle > final_cycle:
            break
        result.extend((cycle, node) for node in _sorted_cycle_nodes(nodes or {}))
    return result


def advance_node_assignment(root, issue_id: int, *, assignment_id: str, to: str, by: str, why: str,
                            logf=None) -> dict:
    """마스터가 확인한 종료 → 검수, 또는 승인된 재작업·마감 결과를 기록한다."""
    if type(issue_id) is not int or issue_id <= 0:
        return _refuse(logf, issue_id, "advance_node", "invalid", "노드 번호가 필요하다")
    with node_guard(root, issue_id):
        return _advance_node_assignment(root, issue_id, assignment_id=assignment_id, to=to,
                                        by=by, why=why, logf=logf)


def record_node_exit(root, issue_id: int, *, assignment_id: str, why: str) -> dict:
    """종료가 확인된 배정의 착수 여부를 같은 잠금 안에서 확인하고 상태를 전이한다."""
    with node_guard(root, issue_id):
        return _advance_node_assignment(root, issue_id, assignment_id=assignment_id, to=None,
                                        by="master", why=why)


def _advance_node_assignment(root, issue_id: int, *, assignment_id: str, to: str | None, by: str, why: str,
                             logf=None) -> dict:
    """호출자는 해당 티켓의 node_guard를 유지한다."""
    required = {None: (NODE_RUNNING,), NODE_REVIEW: (NODE_RUNNING,), NODE_REWORK: (NODE_REVIEW,), NODE_ACCEPTED: (NODE_REVIEW,),
                "finished": (NODE_REVIEW, NODE_ACCEPTED)}
    if to not in required or not assignment_id or not by.strip() or not why.strip():
        return _refuse(logf, issue_id, "advance_node", "invalid", "배정 번호·허용 전이·주체·근거가 필요하다")
    with _locked(root):
        data = _load(root)
        nodes = data.get("node_assignments", {})
        key = str(issue_id)
        rec = nodes.get(key)
        if rec is None or rec["assignment_id"] != assignment_id:
            return _refuse(logf, issue_id, "advance_node", "stale_assignment", "현재 배정 번호와 다르다")
        if rec["state"] not in required[to]:
            return _refuse(logf, issue_id, "advance_node", "invalid_state", f"현재 상태 {rec['state']}")
        if to is None:
            to = NODE_REVIEW
            if not rec.get("start_rev"):
                to = NODE_REWORK
                why = f"{why} · 원격 착수 기록이 없다"
        updated = {**rec, "state": to, "updated": _now()}
        if to == "finished":
            del nodes[key]
        else:
            nodes[key] = updated
        _record(data, f"node_{to}", issue_id, by, why)
        _save(root, data)
    return {"ok": True, "record": updated, "why": why, "log": [_emit(logf, issue_id, "advance_node", to)]}


def _current_running(data, issue_id: int, assignment_id: str, worker: str):
    rec = data.get("node_assignments", {}).get(str(issue_id))
    if (rec is None or rec["assignment_id"] != assignment_id or rec["worker"] != worker
            or rec["state"] != NODE_RUNNING):
        return None
    return rec


def start_node_work(root, issue_id: int, *, assignment_id: str, worker: str, start_rev: str, branch: str,
                    logf=None) -> dict:
    """현재 배정의 원격 착수(`#1050` T2) — 기준 리비전·브랜치를 배정에 남긴다. 호출자가 `node_guard` 를 쥔다.

    같은 배정의 두 번째 착수는 처음 값을 그대로 돌려준다(`already`). 작성 계열이 없는 배정은 거절한다.
    """
    if not re.fullmatch(r"[0-9a-f]{40}", start_rev or "") or not branch:
        return _refuse(logf, issue_id, "node_start", "invalid", "기준 리비전(40자리)과 브랜치가 필요하다")
    with _locked(root):
        data = _load(root)
        rec = _current_running(data, issue_id, assignment_id, worker)
        if rec is None:
            return _refuse(logf, issue_id, "node_start", "stale_assignment", "현재 실행 중인 배정이 아니다")
        if rec.get("family") not in NODE_FAMILIES:
            return _refuse(logf, issue_id, "node_start", "no_family", "배정에 작성 계열이 없다 — 발주 기록을 확인한다")
        if rec.get("start_rev"):
            return {"ok": True, "already": True, "record": dict(rec),
                    "log": [_emit(logf, issue_id, "node_start", "이미 착수 — 처음 기록 유지")]}
        rec.update(start_rev=start_rev, branch=branch, started_at=_now(), updated=_now())
        _record(data, "node_start", issue_id, worker, f"{assignment_id} {branch} {start_rev[:12]}")
        _save(root, data)
    return {"ok": True, "already": False, "record": dict(rec),
            "log": [_emit(logf, issue_id, "node_start", f"{worker} · {branch} · 기준 {start_rev[:12]}")]}


def submit_node_result(root, issue_id: int, *, assignment_id: str, worker: str, end: str, hashes, subjects,
                       summary: str, logf=None) -> dict:
    """현재 배정의 결과 제출(`#1050` T2). 범위는 호출자가 git 에서 구한 값이다. 호출자가 `node_guard` 를 쥔다.

    실행 중인 배정에서는 다시 제출하면 마지막 제출이 기준이 된다(`submissions` 로 횟수를 남긴다).
    """
    if not re.fullmatch(r"[0-9a-f]{40}", end or "") or not hashes or len(hashes) != len(subjects) \
            or not isinstance(summary, str) or not summary.strip():
        return _refuse(logf, issue_id, "node_submit", "invalid", "끝 커밋·해시·제목·검증 요약이 필요하다")
    with _locked(root):
        data = _load(root)
        rec = _current_running(data, issue_id, assignment_id, worker)
        if rec is None:
            return _refuse(logf, issue_id, "node_submit", "stale_assignment", "현재 실행 중인 배정이 아니다")
        if not rec.get("start_rev"):
            return _refuse(logf, issue_id, "node_submit", "not_started", "원격 착수 기록이 없다")
        result = {"base": rec["start_rev"], "end": end, "branch": rec["branch"], "hashes": list(hashes),
                  "subjects": list(subjects), "authors": [rec["family"]], "summary": summary.strip(),
                  "at": _now()}
        rec.update(result=result, submissions=int(rec.get("submissions") or 0) + 1, updated=_now())
        _record(data, "node_submit", issue_id, worker, f"{assignment_id} {end[:12]} {len(hashes)}건")
        _save(root, data)
    return {"ok": True, "record": dict(rec),
            "log": [_emit(logf, issue_id, "node_submit", f"{worker} · {end[:12]} · 커밋 {len(hashes)}건")]}
