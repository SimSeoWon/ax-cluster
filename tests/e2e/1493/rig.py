"""`#1493` 실물 시험의 공용 환경 — 임시 프로젝트 둘, 임시 큐 서버, 가짜 Redmine. 훅은 별도 프로세스로 실제로 부른다."""
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
TWINS = Path("/home/sim/ax-cluster")
HOOKS = REPO / "master" / "client" / "workshop" / "hooks"
sys.path.insert(0, str(REPO))


class _Redmine(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        raw = json.dumps({"issue": {"id": 7, "subject": "[AX] 시험", "description": "본문", "journals": [],
                                    "status": {"id": 1, "name": "신규"},
                                    "project": {"id": 3, "name": "AX"}}}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *_a):
        pass


class Rig:
    """운영 마운트 · 장부 · 서비스를 건드리지 않는 한 벌."""

    def __init__(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ax-1493-"))
        self.root, self.ax = self.tmp / "projects", self.tmp / "ax-client"
        for name in ("NS", "AXCluster"):
            (self.root / name).mkdir(parents=True)
            shutil.copy(TWINS / name / "config.yaml", self.root / name / "config.yaml")
        (self.ax / ".ax").mkdir(parents=True)
        redmine = HTTPServer(("127.0.0.1", 0), _Redmine)
        threading.Thread(target=redmine.serve_forever, daemon=True).start()
        os.environ.update(AX_REDMINE_URL=f"http://127.0.0.1:{redmine.server_port}", AX_REDMINE_API_KEY="fake",
                          AX_PROJECTS_ROOT=str(self.root), AX_REVIEW_AUTH_HOLD=str(self.tmp / "none.json"))
        self.mount("AXCluster")
        import uvicorn

        from master.test_tagging import _live_queue
        client, _m, self.token, _w = _live_queue(self.tmp)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.server = uvicorn.Server(uvicorn.Config(client.app, host="127.0.0.1", port=self.port, log_level="error"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        while not self.server.started:
            time.sleep(0.05)
        self.tag("AXCluster")

    def mount(self, name):
        (self.root / "projects.yaml").write_text(
            f"version: 1\nactive: {name}\nprojects:\n- AXCluster\n- NS\n", encoding="utf-8")

    def tag(self, name):
        (self.ax / ".ax" / "config.json").write_text(json.dumps({"project": name, "master": {
            "host": "127.0.0.1", "services": {"task_queue": self.port}}}), encoding="utf-8")
        (self.ax / ".ax" / "token").write_text(self.token, encoding="utf-8")

    def clear(self):
        for name in ("NS", "AXCluster"):
            (self.root / name / "interview_ledger.json").unlink(missing_ok=True)

    def ids(self, name):
        path = self.root / name / "interview_ledger.json"
        return [p["id"] for p in json.loads(path.read_text(encoding="utf-8"))["prompts"]] if path.is_file() else []

    def hook(self, name, data, master=True):
        where = ["--root", str(self.ax)] if master else []
        return subprocess.run([sys.executable, str(HOOKS / name), *where, "--source", "claude"],
                              input=json.dumps({**data, "cwd": str(self.ax)}), text=True, capture_output=True,
                              timeout=60)

    def say(self, text, session="s1", master=True):
        """사용자가 한 말을 훅으로 보낸다 → (입력 번호, 세션에 보인 글, 프로세스)."""
        p = self.hook("prompt_ledger.py", {"hook_event_name": "UserPromptSubmit", "prompt": text,
                                           "session_id": session}, master)
        ctx = json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"] if p.stdout.strip() else ""
        first = ctx.split("\n")[0]
        return (first.rsplit(": ", 1)[1] if "prompt_id" in first else ""), ctx, p

    def stop_server(self):
        self.server.should_exit = True
        self.thread.join(10)

    def close(self):
        self.stop_server()
        shutil.rmtree(self.tmp, ignore_errors=True)
