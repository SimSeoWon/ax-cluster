"""골조 분산 조각의 워커 예약 (`#1372`) — 큐에서 집기 **전에** 워커를 잡고, 원격 종료가 확인될 때 푼다.

    available(facts)            남은 예약을 재확인한 뒤 다른 작업이 쓰는 워커를 뺀다
    reserve(facts, …) → Hold    한 워커를 잡는다. 이미 잡혔으면 None (호출자가 다음 워커로 간다)
    Hold.watch()                run_worker 에 넘길 `on_start`·`on_exit`
    Hold.finish()               시작한 실행이 모두 끝났다고 확인됐으면 해제, 아니면 사유를 남기고 유지
    recheck()                   유지된 예약과 파견 프로세스가 죽은 예약을 실행 번호로 다시 묻는다
    release_by_hand(…)          사람이 사유를 적고 푼다

장부는 `issue_lock` 하나(AXCluster)다 — 웨이파인더 노드와 같은 파일·같은 판정이라 두 공정이 서로 쓰는
워커를 고르지 않는다. 예약 단위는 워커 기계다(어느 프로젝트의 조각이든 한 번에 하나).

🔴 풀리는 길은 셋뿐이다: 띄운 실행이 없다 · 띄운 실행의 원격 종료가 전부 확인됐다 · 사람이 풀었다.
   큐의 리스 회수·취소·시간 초과는 근거가 아니다 — 원격 프로세스가 남아 있을 수 있다.
🔴 장부를 못 읽으면 `IssueLockError` 를 그대로 올린다 — 호출자가 파견을 멈춘다(예약 없이 집지 않는다).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

from .. import issue_lock

BY = "dispatch"


def default_root() -> Path:
    """장부 위치. 검사는 이 함수를 갈아 끼워 운영 장부를 건드리지 않는다."""
    return issue_lock.default_root()


def _log(msg: str) -> None:
    print(f"[dispatch] [예약] {msg}", flush=True)


def _boot_id() -> str:
    return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()


def _start_ticks(pid: int) -> str:
    """프로세스 시작 시각(부팅 뒤 틱) — pid 재사용을 가려낸다. 이름에 괄호·공백이 있어 뒤에서 자른다."""
    return Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace").rpartition(")")[2].split()[19]


def owner() -> dict:
    """이 파견 프로세스의 신원."""
    pid = os.getpid()
    return {"pid": pid, "start": _start_ticks(pid), "boot": _boot_id()}


def owner_alive(rec: dict) -> bool:
    """예약한 파견 프로세스가 아직 도는가. 판정하지 못하면 산 것으로 본다(남의 예약을 풀지 않는다)."""
    who = rec.get("owner") or {}
    try:
        if who["boot"] != _boot_id():
            return False
        return _start_ticks(int(who["pid"])) == who["start"]
    except (FileNotFoundError, ProcessLookupError):
        return False
    except (KeyError, ValueError, IndexError, OSError):
        return True


class Hold:
    """잡은 워커 하나. 한 조각을 처리하는 동안만 산다."""

    def __init__(self, root, facts, record: dict, logf):
        self.root, self.facts, self.record, self.log = root, facts, record, logf
        self.host = facts.host
        self.id = record["reservation_id"]
        self.open: list[str] = []

    def took(self, task: dict) -> None:
        """집은 조각을 예약에 적는다."""
        issue_lock.note_piece(self.root, self.host, self.id, logf=self.log,
                              task_id=str(task.get("task_id") or task.get("id") or ""),
                              work_id=str(task.get("work_id") or ""))

    def _started(self, run: dict) -> None:
        # 재확인이 등록부 없이도 닿도록 접속 정보를 함께 적는다(다른 프로젝트의 체크아웃일 수 있다)
        run = {**run, "user": getattr(self.facts, "user", ""), "path": str(getattr(self.facts, "path", "")),
               "windows": bool(getattr(self.facts, "windows", False))}
        got = issue_lock.note_piece(self.root, self.host, self.id, run=run, logf=self.log)
        if not got["ok"]:
            raise issue_lock.IssueLockError(f"{self.host} 예약이 없어졌다 — 원격을 띄우지 않는다 ({got['why']})")
        self.open.append(run["run_id"])

    def watch(self) -> dict:
        """`runner.run_worker` 에 넘길 콜백. 실행은 차례로 하나씩 돈다."""
        return {"on_start": self._started, "on_exit": lambda: self.open.pop() if self.open else None}

    def finish(self) -> bool:
        """풀었으면 True. 확인 안 된 실행이 남으면 유지한다. 장부 오류는 로그로 남기고 예약을 그대로 둔다."""
        try:
            if self.open:
                why = f"원격 종료 미확인 — 실행 {', '.join(r[:8] for r in self.open)}"
                issue_lock.note_piece(self.root, self.host, self.id, note=why)
                self.log(f"[dispatch] [예약] 🔴 유지 {self.host}: {why} · 다음 파견 때 다시 확인한다")
                return False
            return issue_lock.release_piece(self.root, self.host, self.id, by=BY, logf=self.log,
                                            why="원격 실행이 남아 있지 않다")["ok"]
        except (issue_lock.IssueLockError, OSError) as e:
            self.log(f"[dispatch] [예약] 🔴 {self.host} 해제 기록 실패 — {type(e).__name__}: {e}")
            return False


def _print(line: str) -> None:
    print(line, flush=True)


def reserve(facts, *, project: str, work_id: str = "", root=None, logf=None):
    """워커를 잡아 `Hold` 를 준다. 다른 작업이 쓰고 있으면 None."""
    root, log = root or default_root(), logf or _print
    got = issue_lock.reserve_piece(root, facts.host, project=project, work_id=work_id, owner=owner(), logf=log)
    if got["ok"]:
        return Hold(root, facts, got["record"], log)
    if got["reason"] != "worker_busy":
        raise issue_lock.IssueLockError(f"워커를 예약하지 못했다 — {got['why']}")
    return None


def recheck(root=None, *, ended=None, logf=None) -> list[dict]:
    """유지된 예약을 다시 묻고, 끝난 것은 푼다. 남은 것 중 사람이 볼 기록을 돌려준다.

    살아 있는 파견 프로세스가 쓰는 예약은 묻지 않는다 — 막 띄우는 실행을 「흔적 없음」으로 읽지 않기 위해서다.
    """
    root, log = root or default_root(), logf or _print
    if ended is None:
        from .runner import remote_ended as ended            # noqa: PLC0415 — runner 가 이 모듈을 쓴다
    left = []
    for rec in issue_lock.piece_reservations(root).values():
        if not rec["note"] and owner_alive(rec):
            continue
        waiting = []
        for run in rec["runs"]:
            facts = SimpleNamespace(host=rec["worker"], user=run.get("user", ""), path=run.get("path", ""),
                                    windows=bool(run.get("windows")))
            done, why = ended(facts, run)
            if not done:
                waiting.append(f"{run['run_id'][:8]} {why}")
        if waiting:
            why = "원격 종료 미확인 — " + " · ".join(waiting)
            issue_lock.note_piece(root, rec["worker"], rec["reservation_id"], note=why)
            log(f"[dispatch] [예약] 🔴 재확인 {rec['worker']}: {why} · 유지 "
                f"(사람이 풀기: python -m master.work.worker_reservation list)")
            left.append({**rec, "note": why})
            continue
        why = ("재확인 — 실행이 모두 끝났다" if rec["runs"] else "재확인 — 원격을 띄우기 전에 파견 프로세스가 끝났다")
        issue_lock.release_piece(root, rec["worker"], rec["reservation_id"], by=BY, why=why, logf=log)
    return left


def available(facts, *, root=None, ended=None, logf=None) -> tuple:
    """`(쓸 수 있는 워커들, [(host, 사유)])` — 재확인 뒤 노드·조각이 쓰는 워커를 뺀다."""
    root, log = root or default_root(), logf or _print
    recheck(root, ended=ended, logf=log)
    return split(facts, root=root, logf=log)


def split(facts, *, root=None, logf=None) -> tuple:
    """`available` 과 같은 답을 재확인 없이 장부만 읽어 낸다."""
    root, log = root or default_root(), logf or _print
    busy = issue_lock.busy_workers(root)
    free, out = [], []
    for f in facts:
        held = busy.get(f.host.casefold())
        if held is None:
            free.append(f)
            continue
        out.append((f.host, f"{held['label']} 이 예약 중"))
        log(f"[dispatch] [예약] 제외 {f.host}: {held['label']} 이 예약 중")
    return free, out


def release_by_hand(worker: str, reservation_id: str, why: str, *, root=None, logf=None) -> dict:
    """사람이 사유를 적고 푼다. 파견 프로세스가 쓰는 중인 예약은 거절한다."""
    root = root or default_root()
    rec = issue_lock.piece_reservations(root).get(worker.strip().casefold())
    if rec and rec["reservation_id"] == reservation_id and not rec["note"] and owner_alive(rec):
        return {"ok": False, "reason": "in_use", "why": f"파견 프로세스(pid {rec['owner'].get('pid')})가 쓰는 중이다"}
    return issue_lock.release_piece(root, worker, reservation_id, by="사람", why=why, logf=logf or _print)


def main(argv) -> int:
    """`list` — 조각 예약 전부 · `release <워커> <예약 번호> <사유>` — 사람이 푼다."""
    if argv[:1] == ["list"] and len(argv) == 1:
        rows = issue_lock.piece_reservations(default_root())
        print(f"조각 예약 {len(rows)}건")
        for rec in rows.values():
            state = "종료 미확인" if rec["note"] else "실행 중" if owner_alive(rec) else "파견 프로세스 없음"
            print(f"  {rec['worker']} · {state} · {rec['project']}/{rec['task_id'] or rec['work_id'] or '-'} · "
                  f"예약 {rec['reservation_id']} · 시작 {rec['since']}")
            for run in rec["runs"]:
                print(f"    실행 {run['run_id']} ({run.get('kind')})")
            if rec["note"]:
                print(f"    사유: {rec['note']}")
        return 0
    if argv[:1] == ["release"] and len(argv) >= 4:
        got = release_by_hand(argv[1], argv[2], " ".join(argv[3:]))
        if not got["ok"]:
            print(f"거절 — {got['why']}")
        return 0 if got["ok"] else 1
    print("python -m master.work.worker_reservation list | release <워커> <예약 번호> <사유>")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
