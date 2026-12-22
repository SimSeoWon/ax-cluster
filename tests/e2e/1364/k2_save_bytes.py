"""`#1364` K2 — 네 모듈의 `_save` 가 쓴 파일 바이트가 분할 전과 같다.

시작 리비전의 모듈과 지금 모듈에 같은 상태 사전을 넘겨 각자의 임시 루트에 쓰게 하고 바이트를 비교한다.
장부(`interview_ledger`)는 목록 상한 다듬기가 걸리도록 상한보다 긴 목록을 넣는다. 임시 파일이 남지 않았는지도 본다.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

from master import case_preview, interview_ledger, issue_lock  # noqa: E402
from master.context_synth import issue_track  # noqa: E402

MODULES = (("master/interview_ledger.py", interview_ledger), ("master/issue_lock.py", issue_lock),
           ("master/context_synth/issue_track.py", issue_track), ("master/case_preview.py", case_preview))


def _data(cap: int) -> dict:
    rows = [{"id": f"q{i}", "at": f"2026-01-01T00:00:{i % 60:02d}", "한글": "값", "z": i, "a": [i]} for i in range(cap + 7)]
    runs = [{"id": f"r{i}", "issue_id": i % 3, "task": f"T{i % 2}", "b": 1} for i in range(cap + 5)]
    return {"schema": 1, "questions": list(rows), "prompts": list(rows), "failures": rows[:3], "guard_failures": rows[:2],
            "guard_consumed": ["old"] * 3, "runs": runs, "zeta": {"b": 2, "a": 1}, "records": {}}


def main() -> int:
    same = 0
    with tempfile.TemporaryDirectory(prefix="ax1364-k2-") as t:
        for path, new in MODULES:
            old = common.old_module(path, "old_" + Path(path).stem + "_k2")
            a, b = Path(t) / ("old-" + new.__name__), Path(t) / ("new-" + new.__name__)
            a.mkdir()
            b.mkdir()
            cap = getattr(new, "CAP", 300)
            old._save(a, _data(cap))
            new._save(b, _data(cap))
            with old._locked(a):                        # 잠금 파일 이름도 그대로여야 한다(워커 훅이 같은 잠금을 쓴다)
                pass
            with new._locked(b):
                pass
            fa, fb = sorted(p.name for p in a.iterdir()), sorted(p.name for p in b.iterdir())
            ok = fa == fb and all((a / n).read_bytes() == (b / n).read_bytes() for n in fa)
            same += ok
            print(f"{'같음' if ok else '다름'} {path} — 파일 {fb}")
    print(f"K2 _save 바이트: 바이트 동일 {same}/{len(MODULES)}")
    return 0 if same == len(MODULES) else 1


if __name__ == "__main__":
    raise SystemExit(main())
