"""`#1529` K1 — 새 설정의 브로커가 .43 하나로 두 모델을 답하고 윈도우 PC 로는 요청을 보내지 않는가.

이 작업 폴더의 브로커를 시험 포트에 따로 띄운다. 운영 브로커(8102)는 .43 이 바쁜지 볼 때만 읽는다.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from master import live_test  # noqa: E402

PC = live_test.PC("192.168.0.43", "sim")
PORT = 18102
BASE = f"http://127.0.0.1:{PORT}"
MODELS = ("gemma4:e4b", "qwen2.5-coder:14b")
WINDOWS = ("192.168.0.2:", "192.168.0.33:")
IDLE_SEC, UP_SEC, PIN_SEC = 600, 60, 480


def say(text: str) -> None:
    print(time.strftime("%H:%M:%S"), text, flush=True)


def ask(url: str, body: dict | None = None, timeout: float = 30) -> dict:
    """브로커에 토큰을 실어 묻는다 → JSON 응답."""
    token = (Path.home() / ".config/ax-cluster/token").read_text(encoding="utf-8").strip()
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body else None,
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def nodes(base: str) -> list[dict]:
    return ask(base + "/health")["endpoints"]


def wait(sec: float, ready, what: str):
    """`ready` 가 참인 값을 줄 때까지 기다린다. 시간이 다 되면 예외."""
    until = time.monotonic() + sec
    while time.monotonic() < until:
        try:
            if got := ready():
                return got
        except OSError:
            pass
        time.sleep(3)
    raise RuntimeError(f"{sec}초 안에 {what}")


def loaded() -> list[str]:
    with urllib.request.urlopen(f"http://{PC.host}:11434/api/ps", timeout=10) as r:
        return [m["name"] for m in json.loads(r.read())["models"]]


def collect() -> dict:
    out: dict = {"why": "", "answers": {}}
    say(".43 이 처리 중인 요청이 없을 때까지 기다린다")
    wait(IDLE_SEC, lambda: all(not n["inflight"] for n in nodes("http://127.0.0.1:8102") if PC.host in n["host"]),
         ".43 이 비지 않았다")
    with tempfile.TemporaryDirectory() as tmp:
        log = Path(tmp) / "broker.log"
        env = {**os.environ, "AX_BROKER_HOST": "127.0.0.1", "AX_BROKER_PORT": str(PORT), "AX_SERVICE_CODE_DIR": tmp}
        env.pop("AX_BROKER_CONFIG", None)
        with log.open("wb") as f:
            broker = subprocess.Popen([sys.executable, "-B", "-m", "master.broker"], cwd=ROOT, env=env,
                                      stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT)
        try:
            out["nodes"] = wait(UP_SEC, lambda: [n for n in nodes(BASE) if n["healthy"]] and nodes(BASE), "브로커가 뜨지 않았다")
            say(f"노드 {[(n['name'], n['host']) for n in out['nodes']]}")
            for model in MODELS:
                began = time.monotonic()
                got = ask(BASE + "/api/generate", {"model": model, "prompt": "Reply with one word: ready",
                                                   "stream": False, "options": {"num_predict": 200}}, timeout=600)
                out["answers"][model] = got.get("response", "").strip()
                say(f"{model} {time.monotonic() - began:.1f}초 {out['answers'][model][:60]!r}")
            say("합성 모델이 다시 올라올 때까지 기다린다")
            out["loaded"] = wait(PIN_SEC, lambda: [m for m in loaded() if m == MODELS[0]], "합성 모델이 다시 올라오지 않았다")
        except Exception as e:                      # noqa: BLE001 — 무엇이 나든 브로커를 끄고 판정한다
            out["why"] = f"{type(e).__name__}: {e}"
            say(out["why"])
        finally:
            broker.terminate()
            broker.wait(timeout=30)
            text = log.read_text(encoding="utf-8", errors="replace")
            out["requests"] = text.count(PC.host)
            out["windows"] = [ln for ln in text.splitlines() if any(w in ln for w in WINDOWS)]
            print(text[-4000:], flush=True)
    return out


def judge(facts: dict) -> dict[str, bool]:
    hosts = [n["host"] for n in facts.get("nodes") or []]
    return {"노드가 .43 하나다": hosts == [f"{PC.host}:11434"],
            "두 모델이 답했다": all(facts["answers"].get(m) for m in MODELS),
            "기록에 .43 요청이 있다": facts["requests"] > 0,
            "윈도우 PC 로 간 요청이 없다": facts["windows"] == [],
            "합성 모델이 다시 올라와 있다": facts.get("loaded") == [MODELS[0]]}


if __name__ == "__main__":
    sys.exit(live_test.main(__file__, [PC], collect, judge, done="K1 통과"))
