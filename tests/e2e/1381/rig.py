"""`#1381` 검사 틀 — 임시 프로젝트 · 임시 Git 원격 · 실제 큐 앱(소켓 없음)에서 등록과 파견을 돌린다.

운영 큐 · 워커 · Redmine 에 닿지 않는다. 큐가 스스로 만드는 일감은 `posted` 에 적기만 한다.
옛 코드에도 그대로 쓴다(k3_compare) — `#1381` 이 더한 이름을 import 하지 않는다.
"""
from __future__ import annotations

import os
import subprocess
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

PROJECT = "Demo"
QUEUE = "http://queue"
TOKEN = "m" * 40


def git(cwd, *args: str) -> str:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "init.defaultBranch=main"]
    when = "2026-12-24T00:00:00+0900"              # 날짜를 고정해 몇 번을 돌려도 같은 리비전이 나온다
    env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
    return subprocess.run(["git", *who, *args], cwd=cwd, env=env, check=True, capture_output=True,
                          text=True).stdout.strip()


class Rig:
    """`work_ids` 를 주면 큐가 그 번호를 차례로 쓴다. 다 쓰면 끝 번호에 순번이 붙는다."""

    def __init__(self, tmp: Path, *, requester: str = "master", work_id: str = "20261224_0000_demo"):
        self.tmp, self.posted, self.ran, self.calls = tmp, [], [], []
        self.bare = tmp / "bare.git"
        twin = tmp / PROJECT
        self.repo = twin / "repo"
        twin.mkdir(parents=True)
        git(tmp, "init", "-q", "--bare", str(self.bare))
        git(tmp, "clone", "-q", str(self.bare), str(self.repo))
        (self.repo / "pkg").mkdir()
        for name in "abc":
            (self.repo / f"pkg/{name}.py").write_text(f"def {name}():\n    return None\n", encoding="utf-8")
        self.main = self.commit("첫 커밋")
        git(self.repo, "push", "-q", "origin", "HEAD:refs/heads/main")
        git(self.repo, "remote", "add", "gitea-write", str(self.bare))
        (tmp / "projects.yaml").write_text(f"version: 1\nactive: {PROJECT}\nprojects: [{PROJECT}]\n", encoding="utf-8")
        (twin / "config.yaml").write_text(
            f"version: 1\nname: {PROJECT}\ntrack:\n  bare_path: {self.bare}\n  branch: main\n  local_clone: repo\n"
            f"index:\n  last_indexed_commit: {self.main}\nredmine:\n  project: ax-cluster\n"
            "source:\n  roots: [pkg]\n  exts: [.py]\n"
            + (f"requester: {requester}\n" if requester else ""), encoding="utf-8")
        self._ids = {"work": 0, "task": 0}
        self._work_id = work_id

    def commit(self, msg: str) -> str:
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", msg)
        return git(self.repo, "rev-parse", "HEAD")

    def push_base(self, work_id: str, *, start: str = "") -> str:
        """골조 커밋을 작업 브랜치로 올린다."""
        git(self.repo, "checkout", "-q", "--detach", start or self.main)
        (self.repo / "pkg/a.py").write_text("def a():\n    # [PSEUDO] A1\n    ...\n", encoding="utf-8")
        rev = self.commit("골조")
        git(self.repo, "push", "-q", "origin", f"HEAD:refs/heads/task/{work_id}/base")
        return rev

    def _next(self, kind: str) -> str:
        self._ids[kind] += 1
        n = self._ids[kind]
        return f"{n:08x}" if kind == "task" else self._work_id + ("" if n == 1 else f"_{n}")

    @contextmanager
    def running(self):
        from fastapi.testclient import TestClient
        from master.projects import profile
        from master.task_queue import logic, logic_cleanup, server
        from master.task_queue.persistence import TaskIndex
        from master.work import attempt, autodispatch
        root = self.tmp / "queue"
        root.mkdir(exist_ok=True)
        self.idx = TaskIndex(root)

        def post_issue(cfg, subject, description, fixed_version=""):
            self.posted.append({"subject": subject, "description": description, "version": fixed_version})
            return 900 + len(self.posted)

        with patch.dict(os.environ, {"AX_PROJECTS_ROOT": str(self.tmp)}), \
                patch.object(server, "TaskIndex", return_value=self.idx), \
                patch.object(server, "_bootstrap_log_rotation"), patch.object(server, "load_token", return_value=TOKEN), \
                patch("master.auth.load_role_token", return_value=""), \
                patch("threading.Thread.start"), patch("uvicorn.run") as run:
            server._run_http_server(root, 0, "127.0.0.1")
        with patch.dict(os.environ, {"AX_PROJECTS_ROOT": str(self.tmp)}), \
                patch.object(logic, "_gen_work_id", lambda slug="": self._next("work")), \
                patch.object(logic, "_gen_task_id", lambda: self._next("task")), \
                patch.object(logic, "is_live_queue_root", lambda root: False), \
                patch.object(logic_cleanup, "_spawn_redmine_job", lambda root, job: job()), \
                patch.object(logic_cleanup, "_read_redmine_config",
                             lambda *a: {"url": "http://fake", "api_key": "k", "project": "ax-cluster"}), \
                patch.object(logic_cleanup, "_redmine_post_issue", post_issue), \
                patch.object(logic_cleanup, "_redmine_add_note", lambda *a, **kw: True), \
                patch.object(profile, "blockers", lambda project: []), \
                patch.object(profile, "target_violations", lambda project, files: []), \
                patch.object(autodispatch, "LOCK_DIR", self.tmp / "locks"), \
                patch.object(autodispatch, "hold_active", lambda: (False, "")):
            attempt.install_hook(self.paths())
            self.graph()
            self.client = TestClient(run.call_args.args[0], headers={"Authorization": f"Bearer {TOKEN}"})
            yield self

    # ── 큐 호출 — 운영의 두 호출자와 같은 모양 ─────────────────────────────
    def _call(self, method: str, path: str, payload=None):
        self.calls.append([method, path, payload])
        r = self.client.request(method, path, json=payload)
        if r.status_code >= 400:
            raise RuntimeError(f"HTTP {r.status_code}: {r.text}")
        return r.json()

    def api(self, method, path, payload=None, *, timeout=0):
        return self._call(method, path, payload)

    def post(self, url, payload):
        return self._call("POST", url.removeprefix(QUEUE), payload)

    def patch_(self, url, payload):
        return self._call("PATCH", url.removeprefix(QUEUE), payload)

    # ── 등록과 파견 ─────────────────────────────────────────────────────
    def graph(self, uses: dict | None = None) -> None:
        """의존 그래프를 다시 만든다. `{"b": "a"}` 는 pkg/b.py 가 pkg/a.py 를 쓰게 한다."""
        from master.graph import dependency
        for user, used in (uses or {}).items():
            (self.repo / f"pkg/{user}.py").write_text(f"from pkg.{used} import {used}\n", encoding="utf-8")
        dependency.build_full(self.paths())

    def set_head(self, branch: str, rev: str) -> None:
        """원격 브랜치를 옮긴다 — 쓰기 가드가 막는 남의 push 를 흉내 낸다."""
        git(self.bare, "fetch", "-q", str(self.repo), rev)
        git(self.bare, "update-ref", f"refs/heads/{branch}", rev)

    def heads(self) -> dict:
        """원격 브랜치 → 리비전."""
        rows = (ln.split("\t") for ln in git(self.repo, "ls-remote", "--heads", "origin").splitlines())
        return {ref.removeprefix("refs/heads/"): rev for rev, ref in rows}

    def paths(self):
        from master.context_search.paths import resolve
        return resolve(PROJECT)

    def register(self, specs: list[dict], title: str = "시험 작업", **kw):
        from master.work.register import TaskSpec, register_work
        return register_work(title, [TaskSpec(**s) for s in specs], paths=self.paths(), target_repo="Sim/demo",
                             queue_url=QUEUE, poster=self.post, patch=self.patch_, **{"original_request": "원 요청", **kw})

    def route(self, payload: dict, *, improve: bool = False) -> dict:
        """`.33` 이 쓰는 등록 통로 — 큐 호출만 임시 앱으로 돌린다. 실제 Redmine 으로는 티켓을 내지 못한다."""
        from master import tickets
        from master.projects import register_route
        from master.work import register

        def post(url, body, *, token=None, method="POST"):
            return self._call(method, url.removeprefix(register.DEFAULT_QUEUE), body or None)

        def blocked(*args, **kw):
            raise AssertionError("시험이 실제 Redmine 으로 티켓을 내려 했다")

        with patch.object(register, "_post", post), patch.object(tickets, "publish", blocked):
            return register_route._run({"project": PROJECT, **payload}, improve=improve)

    def dispatch(self, work_id: str, **kw) -> dict:
        """파견 — 워커 대신 `ran` 에 인자만 적는다."""
        from master.work import autodispatch

        def runner(paths, **kw):
            self.ran.append(kw)
            return SimpleNamespace(note="", items=[], skipped=[])

        return autodispatch.dispatch(self.paths(), work_id, api=self.api, runner_many=runner, **kw)

    def work(self, work_id: str) -> dict:
        return dict(self.idx.works[work_id])

    def tasks(self) -> list[dict]:
        return [{**t, "task_data": self.idx.task_data.get(i)} for i, t in self.idx.tasks.items()]


def spec(name: str, **kw) -> dict:
    return {"stem": name, "contracts": f"{name} 의 이름을 바꾸지 않는다", "instruction": f"{name} 를 채운다",
            "target_files": [f"pkg/{name}.py"], **kw}
