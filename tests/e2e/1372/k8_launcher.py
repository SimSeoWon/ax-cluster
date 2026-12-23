"""`#1372` K8 — Windows 런처가 종료가 확인된 조각에만 종료 확인을 남긴다.

실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1372/k8_launcher.py
"""
import importlib.util
import json
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, main      # noqa: E402

spec = importlib.util.spec_from_file_location("launcher", ROOT / "client" / "runtime" / "session1_conductor.py")
L = importlib.util.module_from_spec(spec)
spec.loader.exec_module(L)


def run(root, name, code, *, relay_ok=True, **job):
    d = root / name
    d.mkdir()
    (d / L.JOB).write_text(json.dumps({"task_id": "t1", "request_id": name, "timeout": 60, **job}), encoding="utf-8")
    (d / L.TICKET_GRANT).write_text("grant", encoding="ascii")
    with patch.object(L, "build_argv", lambda *a, **k: [sys.executable, "-c", code]), \
            patch.object(L, "session_check", lambda d: (1, "")), patch.object(L, "_start_relay", lambda *a: None), \
            patch.object(L, "_stop_relay", lambda *a: relay_ok):
        L.run_job(root, d)
    flag = d / L.TERMINATED
    return (d / L.DONE).read_text() == name, flag.read_text() if flag.exists() else None


def cases(root):
    return [("조각 정상 종료 → 남김", run(root, "ok", "print(1)") == (True, "ok")),
            ("조각 시간 초과 → 안 남김", run(root, "late", "import time; time.sleep(30)", timeout=1) == (True, None)),
            ("agy 중계 종료 미확인 → 안 남김", run(root, "relay", "print(1)", relay_ok=False) == (True, None)),
            ("노드 티켓 정상 종료 → 남김", run(root, "node", "print(1)", node_issue_id=7) == (True, "node"))]


main(cases, "종료 표시")
