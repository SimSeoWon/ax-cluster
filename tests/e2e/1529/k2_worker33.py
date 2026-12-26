"""`#1529` K2 — .33 의 Ollama 가 꺼져 있고 다시 켜지지 않으며, 프로그램과 모델은 남아 있는가. 읽기만 한다."""
from __future__ import annotations

import base64
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from master import live_test  # noqa: E402
from master.source_text import decode  # noqa: E402

PC = live_test.PC("192.168.0.33", "user")
STATE = r"""
$ProgressPreference = 'SilentlyContinue'
$m = "$env:USERPROFILE\.ollama\models\manifests\registry.ollama.ai\library"
ConvertTo-Json -Compress @{
  task = [string](Get-ScheduledTask -TaskName 'AX_Ollama33').State
  port = @(Get-NetTCPConnection -State Listen -LocalPort 11434 -EA SilentlyContinue).Count
  process = @(Get-Process | ? { $_.Name -match '^ollama' }).Count
  program = Test-Path "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe"
  models = @((Test-Path "$m\gemma4\e4b"), (Test-Path "$m\qwen2.5-coder\14b"))
}
"""


def collect() -> dict:
    command = "powershell -NoProfile -EncodedCommand " + base64.b64encode(STATE.encode("utf-16le")).decode()
    r = subprocess.run([*live_test.SSH, f"{PC.user}@{PC.host}", command], stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=90)
    out = json.loads(decode(r.stdout).text.strip())
    print(out, flush=True)
    return out


def judge(facts: dict) -> dict[str, bool]:
    return {"예약 작업이 사용 안 함이다": facts["task"] == "Disabled",
            "Ollama 가 돌지 않는다": facts["process"] == 0 and facts["port"] == 0,
            "프로그램이 남아 있다": facts["program"] is True,
            "모델 둘이 남아 있다": facts["models"] == [True, True]}


if __name__ == "__main__":
    sys.exit(live_test.main(__file__, [PC], collect, judge, done="K2 통과"))
