"""PC 한 대의 ComfyUI — 켜고 끄고, 워크플로를 돌리고, 출력 폴더에 넣고 지운다 (`#1530`).

ComfyUI 는 그 PC 의 127.0.0.1 로만 열려 있어 SSH 통로로 부른다. 끄는 것은 이 기능이 켠 것뿐이다:
예약 작업으로 켠 ComfyUI 의 명령에는 `--disable-auto-launch` 가 있고, 사용자가 켠 것에는 없다(`#1528` 실측).
"""
from __future__ import annotations

import base64
import json
import logging
import socket
import subprocess
import time
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field

from ..source_text import decode

log = logging.getLogger("ax-comfy")
SSH = ("ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8")
START_SEC, STOP_SEC, MAKE_SEC = 240, 60, 900
_STATE = r"""
$ProgressPreference = 'SilentlyContinue'
$p = Get-CimInstance Win32_Process
$comfy = @($p | ? { $_.Name -match '^python' -and $_.CommandLine -match 'ComfyUI.main\.py' })
ConvertTo-Json -Compress @{
  busy = @($p | ? { $_.Name -match '^(BUSY)' } | % { $_.Name } | Sort-Object -Unique)
  ours = @($comfy | ? { $_.CommandLine -match '--disable-auto-launch' }).Count
  port = @(Get-NetTCPConnection -State Listen -LocalPort PORT -EA SilentlyContinue).Count
  user = @($p | ? { $_.Name -eq 'explorer.exe' }).Count
}
"""


class PCError(RuntimeError):
    """이 PC 로는 일을 할 수 없다."""


@dataclass
class PC:
    """`pcs.yaml` 의 PC 한 줄과 지금 열어 둔 통로."""

    name: str
    ssh: str
    can: list[str]
    comfy: str
    task: str
    port: int
    quit: str
    yield_to: list[str]
    blender: str = ""
    started: bool = False                           # 이번 실행이 ComfyUI 를 켰다
    _door: int = 0
    _tunnel: subprocess.Popen | None = field(default=None, repr=False)

    # ── 연결 ──────────────────────────────────────────────────────────────

    def run(self, command: str) -> str:
        """이 PC 에서 한 줄을 돌린다 → 표준 출력."""
        try:
            r = subprocess.run([*SSH, self.ssh, command], stdin=subprocess.DEVNULL, capture_output=True, timeout=90)
        except subprocess.TimeoutExpired as e:
            raise PCError(f"{self.name}: 명령이 90초 안에 끝나지 않았다") from e
        if r.returncode == 255:                     # ssh 자신의 실패. 원격 명령의 실패는 부른 쪽이 결과로 본다
            raise PCError(f"{self.name}: SSH 로 닿지 않는다 — {decode(r.stderr).text.strip()[-200:]}")
        return decode(r.stdout).text.strip()

    def state(self) -> dict:
        """지금 켜져 있는 것 — 양보할 프로그램, 우리가 켠 ComfyUI, 열린 포트, 로그인한 세션."""
        script = _STATE.replace("BUSY", "|".join(self.yield_to)).replace("PORT", str(self.port))
        out = self.run("powershell -NoProfile -EncodedCommand " + base64.b64encode(script.encode("utf-16le")).decode())
        try:
            return json.loads(out)
        except ValueError as e:
            raise PCError(f"{self.name}: 상태를 읽지 못했다 — {out[:200]!r}") from e

    @property
    def connected(self) -> bool:
        return self._tunnel is not None and self._tunnel.poll() is None

    def connect(self) -> None:
        """ComfyUI 로 가는 SSH 통로를 연다. 이미 열려 있으면 그대로 쓴다."""
        if self.connected:
            return
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self._door = s.getsockname()[1]
        self._tunnel = subprocess.Popen(
            [*SSH, "-N", "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=15",
             "-L", f"127.0.0.1:{self._door}:127.0.0.1:{self.port}", self.ssh], stdin=subprocess.DEVNULL)
        until = time.monotonic() + 20
        while time.monotonic() < until and self._tunnel.poll() is None:
            try:
                socket.create_connection(("127.0.0.1", self._door), timeout=2).close()
                return
            except OSError:
                time.sleep(0.3)
        self.disconnect()
        raise PCError(f"{self.name}: SSH 통로를 열지 못했다")

    def disconnect(self) -> None:
        if self._tunnel:
            self._tunnel.terminate()
            self._tunnel.wait(timeout=10)
        self._tunnel = None

    def call(self, path: str, body=None, *, method: str | None = None, headers=None, timeout: float = 60) -> bytes:
        """ComfyUI 를 부른다. 본문이 dict 면 JSON 으로 보낸다."""
        data = json.dumps(body).encode() if isinstance(body, dict) else body
        req = urllib.request.Request(f"http://127.0.0.1:{self._door}{path}", data,
                                     headers or {"Content-Type": "application/json"}, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.read()

    # ── 켜고 끄기 ─────────────────────────────────────────────────────────

    def busy(self) -> str:
        """일을 맡기면 안 되는 까닭. 비어 있으면 맡겨도 된다."""
        now = self.state()
        if now["busy"]:
            return f"{', '.join(now['busy'])} 사용 중"
        if now["port"]:
            self.connect()
            jobs = json.loads(self.call("/queue"))
            if jobs["queue_running"] or jobs["queue_pending"]:
                return "ComfyUI 가 다른 작업 중"
        elif not now["user"]:
            return "로그인한 사용자가 없다"
        return ""

    def open(self) -> None:
        """ComfyUI 가 답할 때까지 준비한다. 꺼져 있으면 켠다."""
        now = self.state()
        if not now["port"]:
            if not now["user"]:
                raise PCError(f"{self.name}: 로그인한 사용자가 없어 ComfyUI 를 켤 수 없다")
            log.info("%s: ComfyUI 를 켠다", self.name)
            self.run(f"schtasks /run /tn {self.task}")
            self.started = True
        self.connect()
        began = time.monotonic()
        while time.monotonic() - began < START_SEC:
            try:
                self.call("/system_stats", timeout=5)
                log.info("%s: ComfyUI 준비됨 (%.0f초)", self.name, time.monotonic() - began)
                return
            except OSError:
                time.sleep(2)
        raise PCError(f"{self.name}: {START_SEC}초 안에 ComfyUI 가 답하지 않았다")

    def stop(self) -> bool:
        """우리가 켠 ComfyUI 를 끈다 → 껐는가. 사용자가 켠 것은 두고 거짓을 준다."""
        if not self.state()["ours"]:
            return False
        self.run(f"schtasks /end /tn {self.task}")
        until = time.monotonic() + STOP_SEC
        while self.state()["ours"]:
            if time.monotonic() > until:
                raise PCError(f"{self.name}: {STOP_SEC}초 안에 ComfyUI 가 꺼지지 않았다")
            time.sleep(2)
        log.info("%s: ComfyUI 를 껐다", self.name)
        return True

    def rest(self) -> None:
        """올려 둔 모델을 내려 그래픽 메모리를 비운다. ComfyUI 는 켜 둔다."""
        self.call("/free", {"unload_models": True, "free_memory": True})

    # ── 만들기와 파일 ─────────────────────────────────────────────────────

    def make(self, prompt: dict) -> dict[str, list[bytes]]:
        """워크플로를 돌린다 → 저장 노드마다 나온 파일들."""
        job = json.loads(self.call("/prompt", {"prompt": prompt}))["prompt_id"]
        until = time.monotonic() + MAKE_SEC
        while not (entry := json.loads(self.call(f"/history/{job}")).get(job)):
            if time.monotonic() > until:
                self.call("/queue", {"delete": [job]})
                self.call("/interrupt", {"prompt_id": job})
                raise PCError(f"{self.name}: {MAKE_SEC}초 안에 만들지 못했다")
            time.sleep(1)
        if entry["status"]["status_str"] != "success":
            raise PCError(f"{self.name}: {json.dumps(entry['status']['messages'][-1:], ensure_ascii=False)[:500]}")
        return {node: [self._view(f) for files in out.values() for f in files
                       if isinstance(f, dict) and f.get("type") == "output"]
                for node, out in entry["outputs"].items()}

    def _view(self, made: dict) -> bytes:
        query = urllib.parse.urlencode({k: made[k] for k in ("filename", "subfolder", "type")})
        return self.call(f"/view?{query}", timeout=120)

    def _assets(self, folder: str) -> list[dict]:
        """출력 폴더 안 `folder` 의 파일, 화면처럼 새것부터. 파일 이름이 폴더 이름으로 시작하는 것을 전제한다."""
        query = urllib.parse.urlencode({"include_tags": "output", "limit": 500, "name_contains": folder.split("/")[-1]})
        found = json.loads(self.call(f"/api/assets?{query}"))["assets"]
        return [a for a in found if a["display_name"].startswith(folder + "/")]

    def listed(self, folder: str) -> list[str]:
        return [a["name"] for a in self._assets(folder)]

    def put(self, folder: str, name: str, data: bytes) -> None:
        """그림이나 모델 파일 하나를 출력 폴더의 `folder` 에 넣는다. 내용까지 같은 파일이 있으면 그대로 둔다."""
        mark = uuid.uuid4().hex
        fields = "".join(f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'
                         for k, v in (("type", "output"), ("subfolder", folder)))
        head = (f'{fields}--{mark}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\n'
                f"Content-Type: {'image/png' if name.endswith('.png') else 'application/octet-stream'}\r\n\r\n")
        self.call("/upload/image", head.encode() + data + f"\r\n--{mark}--\r\n".encode(),
                  headers={"Content-Type": f"multipart/form-data; boundary={mark}"})

    def drop(self, folder: str) -> int:
        """출력 폴더의 `folder` 를 목록과 디스크에서 지운다 → 목록에서 뺀 수."""
        assets = self._assets(folder)
        for asset in assets:
            self.call(f"/api/assets/{asset['id']}", method="DELETE")
        parts = folder.split("/")
        disk = "\\".join([self.comfy, "output", *parts])
        self.run(f"rmdir /s /q {disk}")
        for up in range(len(parts) - 1, 0, -1):     # 비어 있는 위 폴더만 지워진다
            self.run("rmdir " + "\\".join([self.comfy, "output", *parts[:up]]))
        if self.run(f"if exist {disk} echo yes"):
            raise PCError(f"{self.name}: {disk} 를 지우지 못했다")
        return len(assets)
