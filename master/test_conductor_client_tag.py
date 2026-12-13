"""세션 시작 조회의 마운트·마스터 로컬 ax-client 태그 대조 (`#1197`).

2026-12-11 #272 마감 뒤 마운트는 AXCluster 로 돌아왔는데 로컬 태그가 ModularStage 로 남았고, 세션 시작 조회
(`conductor.snapshot`)는 그 대조 칸이 없어 알리지 못했다. 임시 파일만 쓴다(운영 설정 무변경).

    ① 마운트 AXCluster · 로컬 ModularStage → match False · 두 값 · 복구 명령 (재현 소멸)
    ② 일치 → match True · error 없음
    ③ 설정 파일 없음 · JSON 오류 · project 없음 · 마운트 빈 값 · 마운트 읽기 예외 → error · match None
    ④ 대조는 읽기만 한다 — 설정 파일 바이트·mtime 불변
    ⑤ 기본값 snapshot() 은 client_tag 를 싣지 않는다 · 켜면 싣는다

`.venv/bin/python master/test_conductor_client_tag.py`
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from master.work import conductor as C                            # noqa: E402


class ClientTagTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = Path(self.tmp.name) / "config.json"

    def _write(self, data):
        self.cfg.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")

    def tag(self, mount="AXCluster"):
        return C.client_tag(mounted=lambda: mount, config=self.cfg)

    def test_mismatch_reports_both_values(self):
        self._write({"project": "ModularStage"})
        t = self.tag()
        self.assertIs(t["match"], False)
        self.assertEqual((t["mount"], t["local"]), ("AXCluster", "ModularStage"))
        self.assertIn("master-local --apply", t["fix"])
        self.assertNotIn("error", t)

    def test_match(self):
        self._write({"project": "AXCluster", "master": {"host": "x"}})
        t = self.tag()
        self.assertIs(t["match"], True)
        self.assertNotIn("error", t)

    def test_read_failures_are_errors_not_verdicts(self):
        cases = {"없음": None, "JSON": "{not json", "project 없음": {"master": {}}}
        for name, data in cases.items():
            with self.subTest(name):
                if self.cfg.exists():
                    self.cfg.unlink()
                if data is not None:
                    self._write(data)
                t = self.tag()
                self.assertIn("error", t)
                self.assertIsNone(t["match"])
                self.assertNotIn(self.tmp.name, t["error"])

    def test_mount_failures(self):
        self._write({"project": "AXCluster"})
        t = self.tag(mount="")
        self.assertIn("error", t)
        self.assertIsNone(t["match"])

        def boom():
            raise OSError(f"{self.tmp.name}/projects.yaml 읽기 실패")
        t = C.client_tag(mounted=boom, config=self.cfg)
        self.assertIn("error", t)
        self.assertIsNone(t["match"])
        self.assertNotIn(self.tmp.name, t["error"])

    def test_read_only(self):
        self._write({"project": "ModularStage"})
        before = (self.cfg.read_bytes(), os.stat(self.cfg).st_mtime_ns)
        self.tag()
        self.assertEqual(before, (self.cfg.read_bytes(), os.stat(self.cfg).st_mtime_ns))

    def test_snapshot_default_omits_and_flag_carries(self):
        issue = lambda: {"active": None}                                # noqa: E731
        self.assertNotIn("client_tag", C.snapshot(issue=issue))
        self._write({"project": "ModularStage"})
        snap = C.snapshot(issue=issue, client_tag_check=self.tag)
        self.assertIs(snap["client_tag"]["match"], False)
        for key in ("ok", "master", "worker", "issue", "note"):
            self.assertIn(key, snap)


if __name__ == "__main__":
    unittest.main()
