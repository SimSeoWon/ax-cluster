"""일감 흐름 공용 헬퍼 — 단계 로그·Redmine 호출·잠금 로그·잠금 미사용 표지 (`#1238`).

`issue_infra` 에서 본문 그대로 옮겼다(H7 판정 02). 시작·보류·취소·원격 진입점(`issue_infra`)과
마감 기록 계층(`issue_record`)이 함께 쓴다. 이 모듈은 둘 중 어느 것도 import 하지 않는다(순환 회피).
기존 이름(`issue_infra.Log` 등)은 `issue_infra` 가 같은 객체로 다시 노출한다.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

NO_LOCK = object()          # 주입 실행 + lock_root 없음 → 잠금 미사용


class Log:
    """단계 로그 — 목록 + jsonl + (선택) 호출자 logf."""

    def __init__(self, op: str, issue_id, *, events_path=None, logf=None, tag: str = "issue_flow"):
        self.op, self.issue_id, self.lines = op, issue_id, []
        self.events_path, self.logf, self.tag = events_path, logf, tag

    def __call__(self, step: str, msg: str, **extra) -> None:
        line = f"[{self.tag}] #{self.issue_id} {self.op}.{step}: {msg}"
        self.lines.append(line)
        if self.logf:
            self.logf(line)
        path = self.events_path
        if path is None:
            return
        rec = {"at": datetime.now().astimezone().isoformat(timespec="seconds"),
               "op": self.op, "issue_id": self.issue_id, "step": step, "msg": msg, **extra}
        try:
            path = Path(path)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except (OSError, TypeError, ValueError) as e:
            # `#881` R218-3 — 직렬화 불가 값(TypeError·ValueError)도 흐름을 바꾸지 않는다
            print(f"[{self.tag}] [주의] 이벤트 기록 실패 {path}: {type(e).__name__}: {e}", file=sys.stderr)


def call_redmine(fn, *a, **kw) -> str:
    """Redmine 호출 — 예외도 `[주의]` 문장으로 바꾼다(`#881` R216-4·R218-2·R216-5)."""
    try:
        return str(fn(*a, **kw))
    except Exception as e:                              # noqa: BLE001
        return f"[주의] Redmine 호출 예외 {type(e).__name__}: {e}"


def lock_logf(log: Log):
    """`issue_lock` 의 줄을 같은 단계 로그(`lock`)로 흘린다."""
    return lambda line: log("lock", line)
