"""`#1494` K2 — 마운트 전환 결과가 마스터 로컬 설정의 어긋남을 알린다. 맞으면 알리지 않고, 읽지 못하면 까닭을 알린다.

임시 프로젝트 목록과 임시 홈만 쓴다 — 운영 마운트와 실제 설정을 건드리지 않는다.
실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1494/k2_mount.py
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
TWINS = Path("/home/sim/ax-cluster")
ok = 0
tmp = Path(tempfile.mkdtemp(prefix="ax-1494-"))
root, home = tmp / "projects", tmp / "home"
config = home / ".local" / "share" / "ax-client" / ".ax" / "config.json"
try:
    for name in ("NS", "AXCluster"):
        (root / name).mkdir(parents=True)
        shutil.copy(TWINS / name / "config.yaml", root / name / "config.yaml")
    config.parent.mkdir(parents=True)
    os.environ.update(AX_PROJECTS_ROOT=str(root), HOME=str(home))
    from master.projects import logic as L
    from master.projects.config import Registry

    for name, local in (("어긋남", "NS"), ("맞음", "AXCluster"), ("읽지 못함", None)):
        (root / "projects.yaml").write_text("version: 1\nactive: NS\nprojects:\n- AXCluster\n- NS\n",
                                            encoding="utf-8")
        config.unlink(missing_ok=True)
        if local:
            config.write_text(json.dumps({"project": local}), encoding="utf-8")
        got = L.set_active("AXCluster", works_fetcher=lambda: [], sync=False, handover_fn=lambda _of: {})
        tag = got.get("client_tag")
        good = got["ok"] and Registry.load().active == "AXCluster"
        if name == "어긋남":
            good = good and tag["mount"] == "AXCluster" and tag["local"] == "NS" and "master-local --apply" in tag["fix"]
            good = good and json.loads(config.read_text(encoding="utf-8"))["project"] == "NS"
        elif name == "맞음":
            good = good and tag is None
        else:
            good = good and tag["match"] is None and "없다" in tag["error"] and str(tmp) not in json.dumps(tag)
        ok += bool(good)
        print(f"{name}: {'맞음' if good else '틀림'} — {json.dumps(tag, ensure_ascii=False)}")
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print(f"전환 결과 {ok}/3")
sys.exit(0 if ok == 3 else 1)
