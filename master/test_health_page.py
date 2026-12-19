"""코드 건강도 화면 검사 — 임시 트윈·실제 git·실제 SQLite (`#1115`)."""
import asyncio
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from master import diagnostic_store as store
from master import health_marks as hmk
from master import health_check as hc
from master.test_health_check import SMALL, Base, quiet
from master.webui import app, health_page


def finding(score, detail="이유", unit=""):
    return {"unit": unit, "score": score, "verdict": "의심" if score >= 0.6 else "", "line": 1,
            "detail": detail, "family": "agy"}


class HealthPageTests(Base):
    def render(self, project=""):
        return quiet(health_page.render, project, registry=self.registry)

    def test_worst_first_with_all_reasons_and_stale(self):
        self.write("pkg/b.py", SMALL)
        rev = self.commit("b")
        store.record(self.paths, store.Attempt("r", rev, hc.RULE_VERSION, 1, "success", checked={
            "pkg/a.py": [finding(0.7, "<b>섞였다</b>"), finding(0.65, "함수가 크다", "Big")],
            "pkg/b.py": [finding(0.9)], "pkg/gone.py": [finding(0.2)]}))
        self.write("pkg/a.py", SMALL + "# 바뀜\n")
        self.commit("변경")
        status, text = self.render()
        self.assertEqual(status, 200)
        self.assertLess(text.index(">b.py"), text.index(">a.py"))
        self.assertEqual(text.count('<details class="hc">'), 2)
        self.assertEqual(text.count("검사 뒤 바뀜</span>"), 1)
        self.assertIn("&lt;b&gt;섞였다", text)
        self.assertIn("함수가 크다", text)
        self.assertIn('class="item on" href="/health-check"', text)

    def test_unchecked_project_is_not_shown_as_healthy(self):
        status, text = self.render("Other")
        self.assertEqual(status, 200)
        self.assertIn("아직 검사하지 않았다", text)
        self.assertIn('class="on" href="/health-check?project=Other"', text)
        self.assertFalse(self.paths.diagnostic_db.exists())

    def test_class_review_is_shown_with_state_and_escaped(self):
        store.record(self.paths, store.Attempt("r", self.c0, hc.RULE_VERSION, 1, "success", checked={
            "pkg/a.py": [finding(0.75, unit="A"), finding(0.8, unit="B")]}))
        units = quiet(hmk.suspects, self.paths)["files"][0]["findings"]
        a, b = (f["label"] for f in units)
        self.assertNotEqual(a, b)
        review = quiet(hmk.record_review, self.paths, b, revision=self.c0, verdict="supported", severity="high",
                       impact="<공유 흐름>", side_effects="<입력 기본값>", evidence=["pkg/a.py:1 <근거>"])
        self.assertTrue(review["ok"])
        status, text = self.render()
        self.assertEqual(status, 200)
        self.assertIn(f"{b} 의심 · 심각도 높음", text)
        for escaped in ("&lt;공유 흐름&gt;", "&lt;입력 기본값&gt;", "&lt;근거&gt;"):
            self.assertIn(escaped, text)
        self.assertIn(f'data-copy="{a}"', text)
        self.assertIn(f'data-copy="{b}"', text)

    def test_failure_hides_internal_path(self):
        with patch.object(store, "latest_checked", side_effect=OSError("/home/secret")):
            status, text = self.render()
        self.assertEqual(status, 500)
        self.assertNotIn("secret", text)

    def test_static_results_appear_alone_and_alongside_detailed_findings(self):
        signals = [{"signal": "S2", "strength": 0.4, "score": 2.0, "detail": "<주석>"},
                   {"signal": "S4", "strength": 1.5, "score": 15.0, "detail": "순환"}]
        store.record(self.paths, store.Attempt("static", self.c0, hc.STATIC_RULE_VERSION, 1, "success",
                                              checked={"pkg/a.py": signals, "pkg/gone.py": []}))
        with patch.object(hc, "STATIC_PROJECT", self.paths.name):
            status, text = self.render()
            self.assertEqual(status, 200)
            for element in ("정적 의심", "17.00", "불필요 주석", "&lt;주석&gt;", "상세 검사 기록이 없습니다."):
                self.assertIn(element, text)
            self.assertNotIn("pkg/gone.py", text)
            store.record(self.paths, store.Attempt("detailed", self.c0, hc.RULE_VERSION, 1, "success",
                                                  checked={"pkg/a.py": [finding(0.8, unit="A")]}))
            label = quiet(hmk.suspects, self.paths)["files"][0]["findings"][0]["label"]
            status, text = self.render()
            self.assertEqual(status, 200)
            self.assertIn("정적 의심", text)
            self.assertIn("<h2>상세 검사</h2>", text)
            self.assertIn(f'data-copy="{label}"', text)

    def test_route(self):
        sent = []

        async def send(message):
            sent.append(message)

        with patch.object(health_page, "page", side_effect=lambda project: (200, project.encode())):
            asyncio.run(app.WebUI(lambda: self.paths)({"type": "http", "method": "GET", "path": "/health-check",
                                                       "query_string": b"project=Other"}, None, send))
        self.assertEqual((sent[0]["status"], sent[1]["body"]), (200, b"Other"))
        self.assertIn("/health-check", app.PREFIXES)

    def test_route_renders_off_event_loop_thread_1307(self):
        """R648-3 — 건강도 화면(git 서브프로세스)은 이벤트 루프 밖 스레드에서 렌더한다."""
        import threading
        seen, sent = [], []

        async def send(message):
            sent.append(message)

        def page(project):
            seen.append(threading.get_ident())
            return 200, b"ok"
        with patch.object(health_page, "page", side_effect=page):
            asyncio.run(app.WebUI(lambda: self.paths)({"type": "http", "method": "GET", "path": "/health-check",
                                                       "query_string": b""}, None, send))
        self.assertEqual(sent[0]["status"], 200)
        self.assertEqual(len(seen), 1)
        self.assertNotEqual(seen[0], threading.get_ident())


if __name__ == "__main__":
    unittest.main()
