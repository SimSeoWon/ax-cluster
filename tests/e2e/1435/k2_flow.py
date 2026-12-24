"""`#1435` K2 — 로그인이 풀린 워커를 빼고, 도중에 풀린 조각은 다른 워커가 끝낸다.

임시 큐(실제 서버 앱)와 임시 Git 원격에서 운영과 같은 파견 코드를 돌린다. 워커 둘은 이 기계의 임시 폴더다. 대역은 SSH 뿐이라
로그인 기록 읽기·쓰기와 `claude auth status` 의 판독은 실제 코드가 한다. 운영 큐·워커·Redmine 에 닿지 않는다.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO), str(REPO / "master"), str(REPO / "tests/e2e/1381")]

import rig as RIG                                   # noqa: E402
from master import layer2_verify, wayfinder_dispatch  # noqa: E402
from master.client import bundle                    # noqa: E402
from master.projects import profile                 # noqa: E402
from master.verdict import Verdict                  # noqa: E402
from master.work import autodispatch, conductor, conductor_auth, infer, runner, worker_reservation  # noqa: E402

WORK = "e2e-1435"
EXPIRED = "Failed to authenticate: OAuth session expired and could not be refreshed"
failed = 0


def check(name: str, cond: bool, detail="") -> None:
    global failed
    failed += not cond
    print(f"  [{'완료' if cond else '실패'}] {name}" + ("" if cond else f" — {str(detail)[:600]}"))


class Floor:
    """워커 둘. `login` 은 로그인 상태, `expire` 는 일하는 도중에 거절당할 워커다."""

    def __init__(self, rig):
        self.rig, self.login, self.expire = rig, {"w1": True, "w2": True}, set()
        self.asked, self.ran, self.notes = [], [], []
        self.facts = []
        for host in self.login:
            home = rig.tmp / host
            RIG.git(rig.tmp, "clone", "-q", str(rig.bare), str(home / "repo"))
            RIG.git(home / "repo", "config", "user.name", host)
            RIG.git(home / "repo", "config", "user.email", "w@example.invalid")
            self.facts.append(bundle.HostFacts(host=host, user="u", path=str(home / "repo"), driven="ssh", os="linux",
                                               home=str(home), role="worker", claude="claude", codex="codex",
                                               checkout_ok=True))

    def ssh(self, host, user, cmd, timeout=0, **_kw):
        if "claude auth status" in cmd:
            self.asked.append(host)
            return (0 if self.login[host] else 1), json.dumps({"loggedIn": self.login[host]})
        r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def write(self, facts, rel, text, *, base="home"):
        path = Path(facts.home if base == "home" else facts.path) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return str(path)

    def read(self, _facts, path):
        p = Path(path)
        return p.read_text(encoding="utf-8") if p.is_file() else ""

    def agent(self, host, user, cmd, *, on_start=None, on_exit=None, **kw):
        self.ran.append(host)
        if on_start:
            on_start({"run_id": "0" * 32, "kind": "ssh", "task_id": kw.get("task_id", "")})
        if host not in self.expire:
            repo = self.rig.tmp / host / "repo"
            for p in (repo / "pkg").glob("*.py"):
                p.write_text(p.read_text(encoding="utf-8").replace("    # [PSEUDO] A1\n    ...\n", "    return 1\n"),
                             encoding="utf-8")
        if on_exit:
            on_exit()
        if host in self.expire:
            return 1, EXPIRED
        return 0, json.dumps({"type": "result", "result": "RESULT: DONE", "is_error": False})

    def update_issue(self, issue, *, notes="", **_kw):
        self.notes.append((int(issue), notes))
        return f"레드마인 #{issue} 갱신"

    @contextmanager
    def open(self):
        with patch.dict(os.environ, {"AX_DELEGATIONS_ROOT": str(self.rig.tmp / "delegations")}), \
                patch.object(bundle, "_ssh", self.ssh), patch.object(bundle, "_remote_read", self.read), \
                patch.object(bundle, "_remote_write", self.write), patch.object(runner, "_ssh_stoppable", self.agent), \
                patch.object(runner, "_api", self.api), patch("master.redmine.update_issue", self.update_issue), \
                patch.object(profile, "load", lambda project: {"kind": "code", "work_exts": [".py"]}), \
                patch.object(worker_reservation, "default_root", lambda: self.rig.tmp / "ledger"), \
                patch.object(layer2_verify, "verify_files", lambda files, **kw: Verdict(True, None)):
            yield self

    def api(self, method, path, payload=None, *, timeout=0):
        return self.rig._call(method, path, runner._tag(method, path, payload))

    def dispatch(self, wid: str, *, facts=None, mode="claude") -> dict:
        self.asked, self.ran = [], []
        self.rig.idx.works[wid]["worker_mode"] = mode

        def many(paths, **kw):
            return infer.run_many(paths, facts=self.facts if facts is None else facts, clean=None, api=self.api, **kw)

        return autodispatch.dispatch(self.rig.paths(), wid, api=self.api, runner_many=many)


@contextmanager
def scene(title: str):
    """장면마다 새 큐·새 원격·새 워커다."""
    print(f"\n[{title}]")
    with tempfile.TemporaryDirectory(prefix="ax-1435-") as td, \
            RIG.Rig(Path(td), requester="", work_id=WORK).running() as rig, Floor(rig).open() as floor:
        conductor_auth._revoked.clear()
        got = rig.register([{"stem": "a", "contracts": "이름을 바꾸지 않는다", "instruction": "채운다",
                             "target_files": ["pkg/a.py"]}])
        if not got.ok:
            raise SystemExit(f"실패: 등록 — {got}")
        rig.push_base(WORK)
        rig.idx.works[WORK]["redmine_issue_id"] = 7
        yield rig, floor


def main() -> int:
    with scene("풀린 워커를 뺀다") as (rig, floor):
        floor.login["w1"] = False
        floor.dispatch(WORK)
        task = rig.tasks()[0]
        check("w2 가 끝낸다", floor.ran == ["w2"] and task["status"] == "verified", (floor.ran, task))
        check("w1 은 태스크를 집지도 않았다", task["attempt_count"] == 1, task)

    with scene("도중에 풀린다") as (rig, floor):
        floor.expire = {"w1"}
        floor.dispatch(WORK, facts=floor.facts[:1])
        task = rig.tasks()[0]
        check("대기로 돌아간다", task["status"] == "pending" and task["release_reason"] == "auth_failed", task)
        check("바로 알린다", len(floor.notes) == 1 and "다른 워커가 이어받는다" in floor.notes[0][1], floor.notes)
        floor.expire = set()                        # 로그인돼 있어도 그 조각은 5시간 받지 못한다
        floor.dispatch(WORK, facts=floor.facts[:1])
        check("같은 워커에는 다시 맡기지 않는다", not floor.ran and rig.tasks()[0]["status"] == "pending", floor.ran)
        check("다른 티켓은 받을 수 있다 — 로그인은 다시 확인해 통과했다", floor.asked == ["w1"], floor.asked)
        floor.dispatch(WORK)
        check("다른 워커가 끝낸다", floor.ran == ["w2"] and rig.tasks()[0]["status"] == "verified", rig.tasks())

    with scene("도중에 풀리고 다른 워커가 함께 있다") as (rig, floor):
        floor.expire = {"w1", "w2"}
        floor.dispatch(WORK)
        check("한 번의 파견에서 워커마다 한 번씩만 맡긴다", sorted(floor.ran) == ["w1", "w2"], floor.ran)
        check("둘 다 안 되면 대기로 남는다", rig.tasks()[0]["status"] == "pending", rig.tasks())

    with scene("쓸 워커가 없다") as (rig, floor):
        floor.login = {"w1": False, "w2": False}
        for _ in range(3):
            floor.dispatch(WORK)
        task = rig.tasks()[0]
        check("집지 않고 대기로 둔다", not floor.ran and task["status"] == "pending"
              and not task.get("attempt_count"), task)
        check("일감에 한 번만 알린다", [n for n, _t in floor.notes] == [7]
              and all(h in floor.notes[0][1] for h in ("w1", "w2", "claude auth login")), floor.notes)
        floor.login["w1"] = True
        floor.dispatch(WORK)
        check("다시 로그인하면 재확인 명령 없이 이어진다", floor.ran == ["w1"]
              and rig.tasks()[0]["status"] == "verified", (floor.ran, rig.tasks()))
        before = len(floor.asked)
        conductor_auth.split_by_login(floor.facts[:1], "claude")
        check("성공 기록은 다시 묻지 않는다", len(floor.asked) == before, floor.asked)

    with scene("Codex 지휘자") as (rig, floor):
        floor.login = {"w1": False, "w2": False}
        with patch.object(runner, "run_worker", lambda f, *a, **kw: floor.ran.append(f.host) or (1, "멈춤")):
            floor.dispatch(WORK, mode="codex")
        check("로그인을 묻지 않고 맡긴다", floor.ran and not floor.asked, (floor.ran, floor.asked))

    with scene("노드 분산") as (rig, floor):
        floor.login["w1"] = False
        shops = [(f.host, f.user, f.path, "ssh", "worker", "") for f in floor.facts]
        by_host = {f.host: f for f in floor.facts}
        with patch.object(bundle, "workshops", lambda project: shops):
            ready = conductor.worker_mode_readiness(
                "claude", RIG.PROJECT, registry=SimpleNamespace(active=RIG.PROJECT), prober=lambda h, *a: by_host[h],
                reader=lambda f, p: floor.read(f, p) or ("skill" if p.endswith("SKILL.md") else ""),
                writer=floor.write, shell_probe=floor.ssh)
        workers = [by_host[r["host"]] for r in ready["hosts"] if r["ok"]]
        got = wayfinder_dispatch.reserve_worker(rig.tmp / "ledger", 1, 2, workers, mode="claude")
        check("풀린 워커를 빼고 배정한다", got["ok"] and got["record"]["worker"] == "w2", (ready, got))

    print("\n로그인 분배 통과" if not failed else f"\n실패 {failed}개")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
