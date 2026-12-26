"""`#1525` K3 — ComfyUI 가 꺼진 뒤 .2 의 gemma 가 브로커를 거친 질문에 답하는가."""
from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from on2 import MODEL, PC, call, listening, live_test, resident  # noqa: E402
from master.auth import auth_headers                # noqa: E402

BROKER = "http://127.0.0.1:8102"
ASKS = 6                                            # 브로커가 덜 바쁜 쪽으로 나누므로 .2 에도 간다


def ask(n: int) -> bool:
    body = {"model": MODEL, "prompt": f"{n} 더하기 1 은? 숫자만 답해줘.", "stream": False, "options": {"num_predict": 200}}
    return bool(json.loads(call(BROKER + "/api/generate", body, headers=auth_headers(), timeout=300)).get("response", "").strip())


def collect() -> dict:
    out = {"comfy_off": not listening(), "resident": resident(), "since": datetime.now().strftime("%H:%M:%S")}
    with ThreadPoolExecutor(ASKS) as pool:
        out["answers"] = list(pool.map(ask, range(ASKS)))
    recent = json.loads(call(BROKER + "/health", headers=auth_headers()))["recent"]
    out["on2"] = [r for r in recent if r["endpoint"] == "rtx3060" and r["at"] >= out["since"]]
    print(json.dumps(out, ensure_ascii=False), flush=True)
    return out


def judge(facts: dict) -> dict[str, bool]:
    return {"ComfyUI 가 꺼져 있다": facts["comfy_off"], "gemma 가 올라와 있다": MODEL in facts["resident"],
            "질문에 모두 답했다": all(facts["answers"]),
            ".2 가 답한 것이 있다": any(r["ok"] for r in facts["on2"])}


if __name__ == "__main__":
    sys.exit(live_test.main(__file__, [PC], collect, judge, done="K3 통과"))
