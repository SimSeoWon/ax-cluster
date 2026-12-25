"""`#1494` K1 — [AX] 일감은 ax-cluster 에, 게임 일감은 게임 프로젝트에 등록되고 설정이 없으면 거절된다.

실제 task_queue 앱과 실제 등록 도구를 쓰고, Redmine 은 127.0.0.1 의 임시 서버다 — 운영 Redmine 에 쓰지 않는다.
실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1494/k1_route.py
"""
import json
import os
import shutil
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
TWINS = Path("/home/sim/ax-cluster")                 # 프로젝트 설정의 실물 — 읽어서 복사만 한다
VERSION = "마일스톤 10 - 버그/개선"
posts: list[dict] = []


class Redmine(BaseHTTPRequestHandler):
    """마일스톤은 ax-cluster 에만 있다 — 실제 NS 도 그렇다."""

    def _send(self, obj) -> None:
        raw = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        has = "projects/ax-cluster/versions" in self.path
        self._send({"versions": [{"id": 28, "name": VERSION, "status": "open"}] if has else [],
                    "trackers": [], "issue_priorities": []})

    def do_POST(self) -> None:
        posts.append(json.loads(self.rfile.read(int(self.headers["Content-Length"])))["issue"])
        self._send({"issue": {"id": 9000 + len(posts)}})

    def log_message(self, *_args) -> None:
        pass


server = HTTPServer(("127.0.0.1", 0), Redmine)
threading.Thread(target=server.serve_forever, daemon=True).start()
tmp = Path(tempfile.mkdtemp(prefix="ax-1494-"))
ok = 0
try:
    for name in ("NS", "AXCluster"):
        (tmp / "projects" / name).mkdir(parents=True)
        shutil.copy(TWINS / name / "config.yaml", tmp / "projects" / name / "config.yaml")
    (tmp / "projects" / "projects.yaml").write_text("version: 1\nactive: NS\nprojects:\n- AXCluster\n- NS\n",
                                                    encoding="utf-8")
    os.environ.update(AX_REDMINE_URL=f"http://127.0.0.1:{server.server_port}", AX_REDMINE_API_KEY="fake",
                      AX_PROJECTS_ROOT=str(tmp / "projects"))
    from client.runtime import client_mcp as M
    from master import redmine as RM
    from master.test_tagging import _live_queue

    if not RM.base_url().startswith("http://127.0.0.1:"):
        raise SystemExit("임시 Redmine 이 아니다 — 멈춘다")
    client, _master, token, _worker = _live_queue(tmp)

    def register(tag: str, subject: str) -> tuple[dict, dict | None]:
        def api(method, path, payload=None):
            return client.request(method, path, json={**(payload or {}), "project": tag},
                                  headers={"Authorization": f"Bearer {token}"}).json()
        before = len(posts)
        got = M.tool_redmine_create_issue(api, subject, fixed_version=VERSION)
        return got, posts[-1] if len(posts) > before else None

    for name, tag, subject, want in (
            ("NS 에서 [AX] 일감", "NS", "[AX] 시험", "ax-cluster"),
            ("NS 에서 앞 공백·소문자", "NS", "  [ax] 시험", "ax-cluster"),
            ("NS 에서 게임 일감", "NS", "점프 수정", "ns"),
            ("AXCluster 에서 [AX] 일감", "AXCluster", "[AX] 시험", "ax-cluster"),
            ("설정 없는 프로젝트의 [AX] 일감", "Nope", "[AX] 시험", "")):
        got, made = register(tag, subject)
        if want:
            moved = tag == "NS" and want == "ax-cluster"
            good = (made is not None and made["project_id"] == want and got.get("redmine_project") == want
                    and bool(got.get("moved")) == moved
                    and made.get("fixed_version_id") == (28 if want == "ax-cluster" else None))
        else:
            good = made is None and "폴백하지 않는다" in str(got.get("error"))
        ok += good
        print(f"{name}: {'맞음' if good else '틀림'} — {json.dumps(got, ensure_ascii=False)}")
finally:
    server.shutdown()
    shutil.rmtree(tmp, ignore_errors=True)
print(f"등록 위치 {ok}/5")
sys.exit(0 if ok == 5 else 1)
