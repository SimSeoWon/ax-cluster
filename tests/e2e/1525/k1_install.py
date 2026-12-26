"""`#1525` K1 — .2 에 설치된 ComfyUI 와 모델이 ax-comfy 의 manifest.json 과 같은가. 읽기만 한다."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from on2 import PC, live_test, on2                  # noqa: E402

READ = r'''
import hashlib, json, os, pathlib, re
repo = pathlib.Path(r"C:\trunk\ax-comfy")
app = pathlib.Path(r"C:\ComfyUI\ComfyUI_windows_portable\ComfyUI")
want = json.loads((repo / "manifest.json").read_text(encoding="utf-8"))
def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()
out = {"want": want["comfyui"]["version"], "models": {}, "links": {}}
found = re.search(r'__version__\s*=\s*"([^"]+)"', (app / "comfyui_version.py").read_text(encoding="utf-8"))
out["version"] = found.group(1) if found else ""
for m in want["models"]:
    p = app / "models" / m["folder"] / m["file"]
    out["models"][m["file"]] = p.is_file() and sha(p) == m["sha256"]
for link in ("custom_nodes/ax-comfy", "user/default/workflows/ax-comfy"):
    out["links"][link] = os.readlink(app / link).removeprefix("\\\\?\\")
print("FACTS " + json.dumps(out))
'''
LINKS = {"custom_nodes/ax-comfy": "C:\\trunk\\ax-comfy\\nodes",
         "user/default/workflows/ax-comfy": "C:\\trunk\\ax-comfy\\workflows"}


def collect() -> dict:
    rc, out = on2("py -3 -", stdin=READ, timeout=900)
    print(out, flush=True)
    line = next((ln for ln in out.splitlines() if ln.startswith("FACTS ")), "FACTS {}")
    return {"rc": rc, **json.loads(line[6:])}


def judge(facts: dict) -> dict[str, bool]:
    models = facts.get("models", {})
    return {"버전이 같다": bool(facts.get("version")) and facts["version"] == facts["want"],
            f"모델 {len(models)}개의 해시가 같다": len(models) == 8 and all(models.values()),
            "노드와 워크플로가 ax-comfy 에 연결됐다": facts.get("links") == LINKS}


if __name__ == "__main__":
    sys.exit(live_test.main(__file__, [PC], collect, judge, done="K1 통과"))
