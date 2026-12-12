"""master.test_integration_coverage — 공식 통합 검사(checks.json) 등록 누락 방지 검사 (`#929`).

`master/test_*.py` 중 공식 통합 검사(`tests/integration/checks.json`)에 등록되지 않은 파일이 있으면 실패한다.
고의로 제외할 파일은 `EXCLUDED_FROM_INTEGRATION`에 사유와 함께 명시해야 한다(`#1204` — 파일 → 사유 dict).
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))

# 공식 통합 검사(독립 프로세스 실행)에서 고의로 제외한 테스트 파일 → 사유 (`#1204`).
# 사유 없이 넣을 수 없도록 dict 로 둔다. 26개였던 묶음 제외는 격리 3회 반복 통과를 확인하고 편입했다.
EXCLUDED_FROM_INTEGRATION: dict[str, str] = {
    "master/test_sandbox.py": (
        "실 서비스 유닛(systemd)과 운영 저장소 경로를 직접 본다 — 격리 AX_PROJECTS_ROOT 에서는"
        " 원래 돌지 않는다(격리 실측 4/14, 운영 루트에서 38/38)."
    ),
}


class TestIntegrationCoverage(unittest.TestCase):
    """checks.json 커버리지 검증."""

    def test_all_master_tests_registered_or_excluded(self):
        checks_file = _REPO / "tests" / "integration" / "checks.json"
        self.assertTrue(checks_file.is_file(), f"checks.json 파일 부재: {checks_file}")

        checks = json.loads(checks_file.read_text(encoding="utf-8"))
        registered_paths = {c["path"] for c in checks}

        master_tests = {
            f"master/{p.name}"
            for p in (_REPO / "master").glob("test_*.py")
            if p.is_file()
        }

        unaccounted = master_tests - registered_paths - EXCLUDED_FROM_INTEGRATION.keys()
        self.assertEqual(
            unaccounted,
            set(),
            f"공식 통합 검사(checks.json) 또는 제외 목록에 등록되지 않은 테스트 {len(unaccounted)}건 발견: {sorted(unaccounted)}. "
            f"신규 테스트는 checks.json에 등록하거나 제외 목록에 사유와 함께 추가해야 합니다.",
        )

    def test_excluded_files_have_reasons(self):
        """`#1204` — 제외 항목마다 비지 않은 사유가 있다."""
        self.assertIsInstance(EXCLUDED_FROM_INTEGRATION, dict)
        for path, reason in EXCLUDED_FROM_INTEGRATION.items():
            self.assertTrue(isinstance(reason, str) and reason.strip(), f"제외 사유가 비었다: {path}")

    def test_bc250_shutdown_is_registered(self):
        checks_file = _REPO / "tests" / "integration" / "checks.json"
        checks = json.loads(checks_file.read_text(encoding="utf-8"))
        registered_paths = {c["path"] for c in checks}
        self.assertIn("master/test_bc250_shutdown.py", registered_paths)


if __name__ == "__main__":
    unittest.main()
