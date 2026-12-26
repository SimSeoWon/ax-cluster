"""#1523 K2 — 긴 대기가 적힌 임시 기록에서 실제 Gemini 를 불러 대기가 풀리는지 본다.

운영 기록(`.ax/agy/models.json`)은 쓰지 않는다. 실제 호출 한 번을 쓴다.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from master import agy_models as A  # noqa: E402
from master import layer2_verify as L2  # noqa: E402


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="ax-1523-") as td:
        state = Path(td) / "models.json"
        state.write_text(json.dumps({"cooldowns": {A.DEFAULT_MODEL: time.time() + 62 * 3600}}))
        os.environ["AX_AGY_STATE_PATH"] = str(state)
        out, why = L2.call_agy_why("Reply with exactly: OK", timeout=180)
        saved = json.loads(state.read_text())
    left = {key: saved.get(key) for key in ("cooldowns", "probes")}
    print(f"모듈 {A.__file__}\n응답 {out!r} · 사유 {why!r} · 남은 대기 {left}")
    ok = bool(out and out.strip()) and not why and left == {"cooldowns": {}, "probes": {}}
    print("K2 통과" if ok else "K2 실패")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
