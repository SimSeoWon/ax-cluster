"""ax-docsync 안내 명령의 AX_PROJECTS_ROOT (`#1191`).

`#1186` 의 쓰기 전 관문(`publish.preflight` → `issue_lock.default_root` → `projects_root`)과 운영 스냅샷의
워커 조회는 `AX_PROJECTS_ROOT` 를 요구한다(폴백 없음 — PLAN §5.5.3-④). 안내 명령에 변수가 빠지면 스킬대로
실행한 적용이 `ConfigError` 로 멈추고 스냅샷이 워커에 「닿지 않았다」가 된다 — 그래서 명령 줄을 검사한다.

    ① 두 문서에서 `master.ops_snapshot` · `master.doc_sync apply|draft` 를 부르는 줄은 모두 변수를 싣는다
    ② 그런 줄이 실제로 있다(정규식이 아무것도 못 잡아 통과하는 것을 막는다)

`.venv/bin/python master/test_docsync_commands.py`
"""
from __future__ import annotations

from pathlib import Path
import re
import unittest

REPO = Path(__file__).resolve().parents[1]
DOCS = ("master/skills/ax-docsync/SKILL.md", "docs/document-sync.md")
CALL = re.compile(r"-m master\.(ops_snapshot|doc_sync (apply|draft))\b")
ENV = "AX_PROJECTS_ROOT=/home/sim/ax-cluster "


def calls(rel: str) -> list:
    lines = (REPO / rel).read_text(encoding="utf-8").splitlines()
    return [(n, line) for n, line in enumerate(lines, 1) if CALL.search(line)]


class DocsyncCommandTests(unittest.TestCase):
    def test_every_call_carries_root(self):
        missing = [f"{rel}:{n}" for rel in DOCS for n, line in calls(rel) if ENV not in line]
        self.assertEqual(missing, [], "AX_PROJECTS_ROOT 없는 안내 명령 — " + ", ".join(missing))

    def test_calls_exist(self):
        for rel in DOCS:
            with self.subTest(rel):
                kinds = {CALL.search(line).group(1).split()[-1] for _, line in calls(rel)}
                self.assertTrue({"ops_snapshot", "apply", "draft"} <= kinds, f"{rel}: {sorted(kinds)}")


if __name__ == "__main__":
    unittest.main()
