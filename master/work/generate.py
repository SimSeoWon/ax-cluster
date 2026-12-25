"""브로커(8102)로 로컬 모델을 부른다 — 호출 · 모델 회수 · 펜스 벗기기.

[중요] **추론은 stateless 다** (§4.2). Ollama 의 `context` 필드를 **의도적으로 재사용하지 않는다.**

[주의] **마크다운 펜스는 파이프라인이 지운다.** §4.4 실측에서 `qwen2.5-coder:14b` 의 유일한
결함이 이것이었다 — 코드 품질은 좋은데 ```cpp 로 감싸서 준다. 모델을 탓하지 말고 여기서 벗긴다.
"""
from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.request

from ..auth import auth_headers

DEFAULT_BROKER = "http://localhost:8102"
CODER = "qwen2.5-coder:14b"          # §4.4 — UE5 C++ 생성용으로 확정
GEN_TIMEOUT = 900                    # 14b 는 느리다. 짧게 끊으면 받다 만 코드가 나온다

# 앞뒤를 감싼 펜스만 벗긴다. 본문 *중간*의 펜스는 남겨서 층2 가 잡게 한다 —
# 중간 펜스는 모델이 여러 파일을 뱉었거나 설명을 섞었다는 뜻이라 조용히 지우면 안 된다.
_FENCE = re.compile(r"\A\s*```[a-zA-Z+]*\s*\n(.*?)\n?\s*```\s*\Z", re.DOTALL)


class GenerateError(Exception):
    pass


def strip_fence(text: str) -> tuple[str, bool]:
    """전체를 감싼 마크다운 펜스를 벗긴다. `(코드, 벗겼는지)`."""
    m = _FENCE.match(text or "")
    return (m.group(1), True) if m else ((text or "").strip(), False)


def call_broker(prompt: str, *, model: str = CODER, broker: str = DEFAULT_BROKER,
                token: str | None = None, timeout: int = GEN_TIMEOUT,
                num_ctx: int | None = None, caller=None, usage: dict | None = None) -> str:
    """브로커에 생성을 요청한다. **stateless** — `context` 를 주지도 받지도 않는다.

    `usage` 에 dict 를 주면 응답의 사용량을 채운다(`#713`) — `in`(prompt_eval_count) ·
    `out`(eval_count) · `ms`(total_duration). 노드가 값을 안 주면 그 키는 비운다(지어내지 않는다).

    [중요] **`num_ctx` 를 주라 — 안 주면 노드가 죽는다.** 실측 2026-08-08: BC-250 이 컨텍스트
    합성 배치 중 커널까지 멈췄다. 원인은 프롬프트 길이 자체가 아니라 **KV 할당 규모**였다:

    - 모델 `context_length = 262144`(256K). `num_ctx` 를 안 주면 그 전제로 잡는다
    - Ollama 가 요청마다 **컨텍스트 체크포인트**를 남긴다 —
      로그 실측 `created context checkpoint 1 of 32 ... size = 62.813 MiB`
    - **32 × 62.8 MiB ≈ 2.0 GB.** 그 보드의 여유가 **2.2 GB**(15.2GB 중 12.9GB 가 모델·UMA)
    - swap 은 **zram 8GB**(압축 RAM)라 물러설 곳이 없다 → 스래싱 → 커널 정지

    그래서 상한을 **요청에서** 건다. 노드 설정(`OLLAMA_KV_CACHE_TYPE=q4_0` 등)은 이미
    켜져 있었고 그것만으로는 부족했다.
    """
    options = {"temperature": 0}         # 재현성. §4.4 실측도 temperature=0 이었다
    if num_ctx:
        options["num_ctx"] = int(num_ctx)
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": options,
        # 35B 계열은 이게 없으면 사고 과정을 뱉어 토큰을 태운다 (§4.4).
        "think": False,
    }
    if caller:
        return caller(f"{broker}/api/generate", payload)
    import time as _time
    _t0 = _time.monotonic()
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{broker}/api/generate", data=body, method="POST",
        headers={"Content-Type": "application/json", **auth_headers(token)})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            res = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise GenerateError(f"브로커 HTTP {e.code}: "
                            f"{e.read().decode('utf-8', 'replace')[:200]}") from e
    except urllib.error.URLError as e:
        raise GenerateError(f"브로커에 닿지 않는다: {getattr(e, 'reason', e)}") from e
    except OSError as e:
        # [중요] 소켓 읽기 타임아웃은 `URLError` 가 아니라 `TimeoutError`(OSError 계열)로 올라온다.
        # 실측 2026-08-08: 컨텍스트 합성 배치가 이 예외로 **통째 크래시**했다 — 한 그룹이
        # 느렸을 뿐인데 남은 전부를 잃었다. 가장 흔한 실패 모드가 여기다(느린 모델).
        raise GenerateError(f"브로커 응답 대기 실패({type(e).__name__}): {e}") from e
    except (ValueError, TypeError) as e:
        # 응답이 JSON 이 아니거나 잘렸다 — 스트림이 중간에 끊긴 경우.
        raise GenerateError(f"브로커 응답을 해석할 수 없다: {e}") from e
    if res.get("error"):
        raise GenerateError(f"브로커 오류: {res['error']}")
    used: dict = {}
    for key, src in (("in", "prompt_eval_count"), ("out", "eval_count")):
        if isinstance(res.get(src), int):
            used[key] = res[src]
    if isinstance(res.get("total_duration"), int):
        used["ms"] = res["total_duration"] // 1_000_000
    if usage is not None:
        usage.update(used)
    # `#713` ① — `usage.sink(...)` 로 감싼 구간이면 그 트윈에 한 줄 남긴다. 기록 실패는 막지 않는다
    try:
        from . import usage as _usage                          # noqa: PLC0415
        rec = _usage.emit_broker(model, used, seconds=_time.monotonic() - _t0)
        if rec and rec.get("error"):
            print(f"[usage] [주의] 브로커 사용량 기록 실패 — {rec['error']}", file=sys.stderr, flush=True)
    except Exception as e:                                     # noqa: BLE001
        # [중요] 조용히 넘기지 않는다 — 계측이 안 남는 것 자체가 `#387`·`#713` 의 증상이었다
        print(f"[usage] [주의] 브로커 사용량 기록 실패 — {type(e).__name__}: {e}",
              file=sys.stderr, flush=True)
    return res.get("response") or ""


def unload_model(model: str, *, broker: str = DEFAULT_BROKER,
                 token: str | None = None, timeout: int = 120) -> None:
    """모델을 내려 노드 메모리를 회수한다 (`keep_alive: 0`).

    [중요] **BC-250 처럼 UMA 로 메모리를 나눠 쓰는 노드에서 필요하다.** 실측 2026-08-08:
    합성 요청마다 여유가 ~170MB 씩 **단조 감소**한다(Ollama 프롬프트 캐시·컨텍스트
    체크포인트 누적). 모델을 내리면 **전부 회수된다**(266 → 14,445 MB).
    다음 요청이 자동으로 다시 적재하므로 올리는 쪽은 신경 쓸 필요가 없다.
    """
    payload = {"model": model, "prompt": "", "stream": False, "keep_alive": 0}
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{broker}/api/generate", data=body, method="POST",
        headers={"Content-Type": "application/json", **auth_headers(token)})
    try:
        with urllib.request.urlopen(req, timeout=timeout):
            pass
    except (urllib.error.URLError, OSError) as e:
        raise GenerateError(f"모델 회수 실패: {e}") from e


