"""health_check 검사 — 임시 트윈·실제 git·실제 SQLite, LLM 은 대역 (`#1103`)."""
import ast
import builtins
import hashlib
import io
import json
from contextlib import closing, nullcontext, redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from master import diagnostic_store as store
from master import health_common as hcom
from master import health_marks as hmk
from master import health_metrics as hmet
from master import health_check as hc
from master import health_warnings as hw
from master import health_static
from master.context_search.paths import resolve
from master.graph import class_graph, db as graph_db

CONFIG = """track:
  local_clone: repo
source:
  roots: [pkg]
  exts: [.py]
"""

SMALL = "def ok(x):\n    return x + 1\n"


def branchy(n: int) -> str:
    body = "".join(f"    if x == {i}:\n        return {i}\n" for i in range(n))
    return f"def many(x):\n{body}    return -1\n"


def dup_block(tag: str) -> str:
    lines = "".join(f"    value_{i} = compute_something_long(alpha, beta, gamma, {i})\n" for i in range(9))
    return f"def {tag}(alpha, beta, gamma):\n{lines}    return value_0\n"


class FakeRegistry:
    def __init__(self, root: Path, names, active):
        self.root, self.names, self.active = root, list(names), active

    def dir_of(self, name):
        return self.root / name


def quiet(fn, *a, **kw):
    with redirect_stderr(io.StringIO()):
        return fn(*a, **kw)


class Base(unittest.TestCase):
    def setUp(self):
        d = TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.base = Path(d.name)
        self.twin = self.base / "AX"
        (self.twin / "repo" / "pkg").mkdir(parents=True)
        (self.twin / "config.yaml").write_text(CONFIG, encoding="utf-8")
        self.registry = FakeRegistry(self.base, ["AX", "Other"], "AX")
        self.paths = resolve("AX", registry=self.registry)
        self.repo = self.paths.repo
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "t@t")
        self.git("config", "user.name", "t")
        self.write("pkg/a.py", SMALL)
        self.write("pkg/gone.py", SMALL)
        self.write("docs/x.py", SMALL)
        self.c0 = self.commit("c0")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def write(self, rel, text):
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def commit(self, msg):
        self.git("add", "-A")
        self.git("commit", "-qm", msg)
        return self.git("rev-parse", "HEAD")


class ScopeTests(Base):
    def test_base_range(self):
        self.write("pkg/a.py", SMALL + "\n# changed\n")
        self.write("pkg/new.py", SMALL)
        self.write("pkg/notes.txt", "x")
        self.write("docs/x.py", SMALL + "# changed\n")
        self.write("pkg/test_a.py", SMALL)
        self.write("pkg/tests/b.py", SMALL)
        (self.repo / "pkg/gone.py").unlink()
        c1 = self.commit("c1")
        s = hc.resolve_scope(self.paths, base=self.c0)
        self.assertEqual(s.revision, c1)
        self.assertEqual(s.base, self.c0)
        self.assertEqual(s.targets, ["pkg/a.py", "pkg/new.py"])
        self.assertEqual(list(s.excluded), ["docs/x.py", "pkg/test_a.py", "pkg/tests/b.py"])
        self.assertEqual(s.deleted, ["pkg/gone.py"])

    def test_paths_and_missing(self):
        s = hc.resolve_scope(self.paths, only=("pkg",))
        self.assertEqual(s.targets, ["pkg/a.py", "pkg/gone.py"])
        self.assertEqual(s.base, "")
        self.assertIn("기준 없음", s.label)
        with self.assertRaises(hc.HealthError):
            hc.resolve_scope(self.paths)
        with self.assertRaises(hc.HealthError):
            hc.resolve_scope(self.paths, only=("nope",))


class StaticScoreTests(unittest.TestCase):
    def test_scores_all_five_signals_without_capping_strength(self):
        body = "    print(1)\n" * 360
        texts = {
            "pkg/a.py": "from pkg import b\n# x = 1\n# print(x)\n# TODO: 추적\n"
                        f"def retired():\n{body}",
            "pkg/b.py": "from pkg import a\n",
        }
        result = health_static.score(texts, ["pkg/a.py"])
        signals = {item["signal"]: item for item in result["pkg/a.py"]}
        self.assertEqual(list(result), ["pkg/a.py"])
        self.assertEqual(set(signals), {"S1", "S2", "S3", "S4", "S5"})
        self.assertGreater(signals["S1"]["strength"], 2)
        # #1321 — 중요도는 징후 점수를 곱한다(팬인·전이 소비자 모두 상위 기준 → 상한 2). S5 자체는 0점 표시
        self.assertEqual(signals["S5"]["score"], 0)
        self.assertEqual(signals["S5"]["strength"], 2)
        self.assertIn("중요도 ×2.00", signals["S5"]["detail"])
        self.assertEqual(signals["S2"]["score"], 2 * 2)
        self.assertEqual(signals["S3"]["score"], 5 * 2)
        self.assertIn("최상위 import 순환", signals["S4"]["detail"])

    def test_importance_alone_is_not_a_suspicion(self):
        texts = {f"pkg/user{i}.py": f"from pkg import shared\nshared.run({i})\n" for i in range(5)}
        texts["pkg/shared.py"] = "def run(x):\n    return x\n"
        texts["pkg/hub.py"] = "from pkg import shared, user0, user1\nshared.run(user0, user1)\n"
        texts["pkg/messy.py"] = "from pkg import shared\n# TODO: 정리\nshared.run(0)\n"
        result = health_static.score(texts, list(texts))
        self.assertEqual(result["pkg/shared.py"], [])
        messy = {item["signal"]: item for item in result["pkg/messy.py"]}
        self.assertEqual(set(messy), {"S2", "S5"})
        self.assertEqual(messy["S5"]["strength"], 1)
        self.assertEqual(messy["S2"]["score"], 1)

    def test_s1_includes_complexity_logs_and_comment_ratio(self):
        branches = "".join(f"    if x == {i}:\n        x += 1\n" for i in range(45))
        logs = "".join(f"    print({i})\n" for i in range(12))
        texts = {
            "pkg/branchy.py": f"def run(x):\n{branches}    return x\n\nrun(1)\n",
            "pkg/chatty.py": f"def run():\n{logs}\nrun()\n",
            "pkg/wordy.py": "# a\n# b\n# c\ndef value():\n    return 1\n",
            "pkg/__init__.py": '"""설명만 있는 패키지."""\n# 더 설명\n',
        }
        result = health_static.score(texts, list(texts))
        s1 = {path: item for path, found in result.items() for item in found if item["signal"] == "S1"}
        self.assertIn("분기 복잡도 46", s1["pkg/branchy.py"]["detail"])
        self.assertAlmostEqual(s1["pkg/branchy.py"]["strength"], 46 / 40)
        self.assertIn("로그·출력 12번", s1["pkg/chatty.py"]["detail"])
        self.assertIn("주석·docstring 줄 비율 0.6", s1["pkg/wordy.py"]["detail"])
        self.assertNotIn("pkg/__init__.py", s1)

    def test_s6_counts_duplicate_blocks_among_operating_files(self):
        block = "".join(f"    value_{i} = compute_something_long(argument_{i}, option_{i})\n" for i in range(8))
        texts = {
            "pkg/a.py": f"def first():\n{block}\nfirst()\n",
            "pkg/b.py": f"def second():\n{block}\nsecond()\n",
            "pkg/test_c.py": f"def test_third():\n{block}",
            "pkg/c.py": "def third():\n    return 1\n\nthird()\n",
        }
        result = health_static.score(texts, ["pkg/a.py", "pkg/c.py"])
        dup = next(item for item in result["pkg/a.py"] if item["signal"] == "S6")
        self.assertEqual(dup["strength"], 1 / 3)
        self.assertIn("중복 블록 1곳", dup["detail"])
        self.assertIn("pkg/b.py:2", dup["detail"])
        self.assertNotIn("test_c", dup["detail"])
        self.assertFalse(any(item["signal"] == "S6" for item in result["pkg/c.py"]))

    def test_s7_lint_findings_and_unmeasured_mark(self):
        texts = {"pkg/a.py": "import os\n", "pkg/b.py": "def f():\n    return 1\n\nf()\n"}
        lint = {"pkg/a.py": [{"cls": "UnusedImport", "line": 1, "msg": "'os' imported but unused"}] * 2}
        result = health_static.score(texts, list(texts), lint=lint)
        s7 = next(item for item in result["pkg/a.py"] if item["signal"] == "S7")
        self.assertAlmostEqual(s7["strength"], 2 / 5)
        self.assertIn("pyflakes 경고 2건 (UnusedImport 2)", s7["detail"])
        self.assertEqual(result["pkg/b.py"], [])
        failed = health_static.score(texts, list(texts), lint=None, lint_error="pyflakes 타임아웃 300초")
        self.assertEqual(failed["pkg/b.py"], [])
        found, error = hc._lint(texts, ["pkg/a.py", "pkg/b.py"])
        self.assertEqual(error, "")
        self.assertEqual([f["cls"] for f in found["pkg/a.py"]], ["UnusedImport"])
        self.assertNotIn("pkg/b.py", found)

    def test_s7_unmeasured_mark_rides_on_files_with_other_signals(self):
        texts = {"pkg/a.py": "# TODO: 확인\ndef f():\n    return 1\n\nf()\n"}
        result = health_static.score(texts, list(texts), lint=None, lint_error="pyflakes 를 돌리지 못했다")
        mark = next(item for item in result["pkg/a.py"] if item["signal"] == "S7")
        self.assertEqual(mark["score"], 0)
        self.assertIn("미측정", mark["detail"])

    def test_s8_relative_churn_skips_files_new_in_window(self):
        body = "def f():\n" + "    x = 1\n" * 9 + "\nf()\n"
        texts = {f"pkg/m{i}.py": body for i in range(10)}
        changes = {f"pkg/m{i}.py": i + 1 for i in range(10)}
        changes["pkg/m9.py"] = 50
        churn = {"days": 90, "changes": changes, "new": {"pkg/m8.py"}}
        result = health_static.score(texts, list(texts), churn=churn)
        flagged = {path for path, found in result.items() if any(f["signal"] == "S8" for f in found)}
        self.assertEqual(flagged, {"pkg/m9.py"})
        s8 = next(item for item in result["pkg/m9.py"] if item["signal"] == "S8")
        self.assertIn("최근 90일 변경 50줄 / 현재 11줄", s8["detail"])
        self.assertEqual(s8["strength"], 1)

    def test_legacy_uses_repository_references_and_excludes_protocol_dispatch(self):
        texts = {
            "pkg/source.py": """\
from external import Interface

class Adapter(Interface):
    def protocol_callback(self): pass

class Embedding:
    def __call__(self): pass
    def embed_documents(self): pass
    def embed_query(self): pass
    def other_method(self): pass

class Parser:
    def _claude(self): pass
    def _codex(self): pass
    def parse(self, engine):
        return getattr(self, '_' + engine)()

def referenced_elsewhere(): pass
def configured(): pass
def test_support(): pass
def only_test(): pass
def disconnected(): pass

Adapter()
Embedding()
Parser().parse('codex')
""",
            "external_scope/use.py": "from pkg.source import referenced_elsewhere\n",
            "pkg/test_source.py": "from pkg.source import only_test\n",
            "config/run.toml": 'callback = "configured"\n',
        }
        result = health_static.score(texts, ["pkg/source.py"], operating={"pkg/source.py"})
        legacy = next(item for item in result["pkg/source.py"] if item["signal"] == "S3")
        self.assertEqual(legacy["strength"], 2 / 3, legacy["detail"])
        self.assertIn("Embedding.other_method, disconnected", legacy["detail"])
        self.assertIn("테스트 전용 1개", legacy["detail"])

    def test_delayed_import_is_not_cyclic_and_bad_source_is_omitted(self):
        texts = {
            "pkg/a.py": "from pkg import b\n",
            "pkg/b.py": "def load():\n    from pkg import a\n",
            "pkg/bad.py": "def ???",
            "pkg/clean.py": "# 설명이다\n# table of results\n",
        }
        result = health_static.score(texts, ["pkg/a.py", "pkg/bad.py", "pkg/clean.py"])
        self.assertEqual(list(result), ["pkg/a.py", "pkg/clean.py"])
        self.assertEqual(result["pkg/clean.py"], [])
        dep = next(item for item in result["pkg/a.py"] if item["signal"] == "S4")
        self.assertNotIn("순환", dep["detail"])


class StaticCommandTests(Base):
    def test_screen_stores_only_weekly_targets_without_editing_ledger(self):
        from master.batch import health

        self.write("pkg/a.py", "# TODO: 확인\n" + SMALL)
        self.write("pkg/test_week.py", SMALL)
        self.write("docs/x.py", "# TODO: 범위 밖\n" + SMALL)
        revision = self.commit("주간 변경")
        health.add_range(self.paths.root, issue=1209, base=self.c0, end=revision,
                         now=datetime(2020, 1, 1))
        ledger = self.paths.root / health.LEDGER
        before = ledger.read_bytes()
        out = io.StringIO()
        with patch.object(hc, "resolve_mounted_only", return_value=self.paths), \
                patch.object(hc, "default_callers", side_effect=AssertionError("LLM 호출")), \
                redirect_stdout(out):
            rc = hc.main(["screen", hc.STATIC_PROJECT])
        self.assertEqual(rc, 0)
        self.assertIn("검사 1 · 의심 1 · 실패 0 · LLM 호출 0", out.getvalue())
        self.assertEqual(ledger.read_bytes(), before)
        stored = store.latest_checked(self.paths, hc.STATIC_RULE_VERSION)
        self.assertEqual(list(stored), ["pkg/a.py"])
        self.assertEqual(stored["pkg/a.py"]["revision"], revision)
        self.assertEqual(store.latest_checked(self.paths, hc.RULE_VERSION), {})

    def screen(self, *args):
        """Run `screen` with the weekly ledger and LLM callers forbidden (`#1210`)."""
        from master.batch import health

        out, err = io.StringIO(), io.StringIO()
        with patch.object(hc, "resolve_mounted_only", return_value=self.paths), \
                patch.object(hc, "default_callers", side_effect=AssertionError("LLM 호출")), \
                patch.object(health, "screening_input", side_effect=AssertionError("주간 목록")), \
                redirect_stdout(out), redirect_stderr(err):
            rc = hc.main(["screen", hc.STATIC_PROJECT, *args])
        return rc, out.getvalue(), err.getvalue()

    def test_screen_all_scores_every_operating_python(self):
        self.write("pkg/b.py", "# TODO: 확인\n" + SMALL)
        self.write("pkg/test_b.py", SMALL)
        revision = self.commit("전체")
        rc, out, _ = self.screen("--all")
        self.assertEqual(rc, 0)
        expected = ["pkg/a.py", "pkg/b.py", "pkg/gone.py"]
        self.assertEqual(hc.static_all(self.paths, revision), expected)
        stored = store.latest_checked(self.paths, hc.STATIC_RULE_VERSION)
        self.assertEqual(sorted(stored), expected)
        self.assertTrue(all(v["run_id"].startswith("static-all-") for v in stored.values()))
        # SMALL 의 `ok` 는 참조가 없어 세 파일 모두 레거시 신호를 받는다 — b.py 만 할 일 표지가 더 있다.
        self.assertIn("범위 운영 Python 전체 · 검사 3 · 의심 3 · 실패 0 · LLM 호출 0", out)
        self.assertIn("  1. 6.00 pkg/b.py", out)

    def test_screen_all_lists_top_twenty(self):
        for i in range(22):
            self.write(f"pkg/m{i:02d}.py", "# TODO: 확인\n" + SMALL)
        self.commit("많음")
        rc, out, _ = self.screen("--all")
        self.assertEqual(rc, 0)
        self.assertIn(" 20. ", out)
        self.assertNotIn(" 21. ", out)
        self.assertIn("외 4개", out)                     # 22 + 기본 a.py·gone.py

    def test_screen_class_scores_every_defining_file(self):
        self.write("pkg/b.py", "class Foo:\n    pass\n")
        self.write("pkg/c.py", "def f():\n    class Foo:\n        pass\n    return Foo\n")
        self.write("pkg/d.py", "class Bar:\n    pass\n")
        self.write("pkg/test_e.py", "class Foo:\n    pass\n")
        self.write("docs/y.py", "class Foo:\n    pass\n")
        self.commit("클래스")
        rc, out, _ = self.screen("--class", "Foo")
        self.assertEqual(rc, 0)
        stored = store.latest_checked(self.paths, hc.STATIC_RULE_VERSION)
        self.assertEqual(sorted(stored), ["pkg/b.py", "pkg/c.py"])
        self.assertTrue(all(v["run_id"].startswith("static-class-") for v in stored.values()))
        self.assertIn("범위 클래스 Foo · 검사 2", out)

    def test_screen_class_rejects_missing_names_without_record(self):
        self.write("pkg/b.py", "class Foo:\n    pass\n")
        self.commit("클래스")
        rc, out, err = self.screen("--class", "Foo", "Nope", "Gone")
        self.assertEqual(rc, 2)
        self.assertEqual(out, "")
        self.assertIn("Gone, Nope", err)
        self.assertEqual(store.latest_checked(self.paths, hc.STATIC_RULE_VERSION), {})

    def test_screen_all_and_class_are_exclusive(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
            hc.main(["screen", hc.STATIC_PROJECT, "--all", "--class", "Foo"])
        self.assertEqual(cm.exception.code, 2)


class StaticFilesCommandTests(Base):
    def screen_files(self, rev, *names):
        """Invoke the explicit-file command with diagnostic writes forbidden."""
        from master.batch import health

        out, err = io.StringIO(), io.StringIO()
        with patch.object(hc, "resolve_mounted_only", return_value=self.paths), \
                patch.object(hc, "default_callers", side_effect=AssertionError("LLM 호출")), \
                patch.object(health, "screening_input", side_effect=AssertionError("주간 목록")), \
                patch.object(store, "record", side_effect=AssertionError("진단 장부 기록")), \
                redirect_stdout(out), redirect_stderr(err):
            rc = hc.main(["screen-files", hc.STATIC_PROJECT, "--rev", rev, "--paths", *names])
        return rc, out.getvalue(), err.getvalue()

    def test_screen_files_reads_selected_paths_at_requested_commit(self):
        self.write("pkg/a.py", "# TODO: 확인\n" + SMALL)
        self.write("pkg/clean.py", "# 설명이다\n")
        revision = self.commit("검사 리비전")
        self.write("pkg/a.py", "def ???")
        self.commit("이후 변경")

        rc, out, err = self.screen_files(revision[:12], "pkg/a.py", "pkg/clean.py", "pkg/a.py")

        self.assertEqual((rc, err), (0, ""))
        report = json.loads(out)
        self.assertEqual(report["revision"], revision)
        self.assertEqual(report["rule_version"], hc.STATIC_RULE_VERSION)
        self.assertEqual(set(report["checked"]), {"pkg/a.py", "pkg/clean.py"})
        self.assertTrue(report["checked"]["pkg/a.py"])
        self.assertEqual(report["checked"]["pkg/clean.py"], [])
        self.assertEqual(report["unexamined"], {})

    def test_screen_files_reports_unexamined_paths_and_invalid_commit(self):
        self.write("pkg/bad.py", "def ???")
        self.write("pkg/test_a.py", SMALL)
        revision = self.commit("부분 실패")
        unexamined = ("pkg/bad.py", "pkg/missing.py", "pkg/test_a.py", "docs/x.py", "pkg")

        rc, out, err = self.screen_files(revision, "pkg/a.py", *unexamined)

        self.assertEqual((rc, err), (1, ""))
        report = json.loads(out)
        self.assertEqual(set(report["checked"]), {"pkg/a.py"})
        self.assertEqual(set(report["unexamined"]), set(unexamined))

        rc, out, err = self.screen_files("missing-revision", "pkg/a.py")
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("git rev-parse", err)


class MetricTests(Base):
    def test_metrics_are_evidence(self):
        self.assertEqual([(f["metric"], f["value"]) for f in hmet.metrics(branchy(50))], [("function_complexity", 51)])
        noisy = "def f():\n" + "    print(1)\n" * 11
        self.assertEqual([(f["metric"], f["value"]) for f in hmet.metrics(noisy)], [("function_logs", 11)])
        self.assertEqual(hmet.metrics(SMALL), [])

    def test_signals_find_copies_outside_the_targets(self):
        self.write("pkg/a.py", dup_block("one"))
        self.write("pkg/b.py", dup_block("two"))
        self.write("pkg/bad.py", "def broken(:\n")
        got = quiet(hc.signals, self.paths, self.commit("중복"))
        self.assertEqual(sorted(got), ["pkg/a.py", "pkg/b.py", "pkg/gone.py"])
        self.assertIn("pkg/b.py:", got["pkg/a.py"][0]["detail"])

    def test_comment_ratio(self):
        text = '"""doc\nmore\nmore"""\n# a\n# b\nx = 1\n'
        found = hmet.metrics(text)
        self.assertEqual([f["metric"] for f in found], ["comment_ratio"])

    def test_duplicates_across_files(self):
        out = hmet.duplicates({"a.py": dup_block("f"), "b.py": dup_block("g"), "c.py": SMALL})
        self.assertEqual(sorted(out), ["a.py", "b.py"])
        self.assertTrue(all(f["metric"] == "duplicate_block" for fs in out.values() for f in fs))
        self.assertIn("b.py:", out["a.py"][0]["detail"])


class Calls:
    """대역 호출부 — 계열마다 응답(문자열) 또는 실패 사유를 순서대로 돌려준다."""

    def __init__(self, **plans):
        self.plans = plans
        self.seen = []

    def callers(self):
        def make(lane):
            def call(prompt):
                self.seen.append(lane)
                kind, value = self.plans[lane]
                return (value, "") if kind == "ok" else (None, value)
            return call
        return {lane: make(lane) for lane in ("agy", "codex", "claude")}


QUOTA = "429 Too Many Requests: quota exhausted, rate limit reached"


def unit(score, name="", reason="한 함수가 여러 일을 한다"):
    return {"name": name, "score": score, "line": 1, "reason": reason}


def answer(*units):
    return json.dumps({"units": list(units)}, ensure_ascii=False)


OK = answer(unit(0.7))


class JudgeTests(Base):
    def judge(self, calls):
        return quiet(hc.judge, "pkg/a.py", {"pkg/a.py": SMALL}, [], calls.callers())

    def test_agy_first_and_never_confirms(self):
        calls = Calls(agy=("ok", "```json\n" + OK + "\n```"), codex=("ok", OK), claude=("ok", OK))
        found, why, attempts = self.judge(calls)
        self.assertEqual(calls.seen, ["agy"])
        self.assertEqual([(f["unit"], f["score"], f["verdict"], f["family"]) for f in found],
                         [("", 0.7, hc.SUSPECTED, "agy")])

    def test_suspect_boundary_and_classes(self):
        classes = hc.class_names({"a.py": "class Big:\n    pass\n"})
        found = hc.parse_units(answer(unit(0.59), unit(0.6, "Big")), classes, "codex")
        self.assertEqual([(f["unit"], f["verdict"]) for f in found], [("", ""), ("Big", hc.SUSPECTED)])

    def test_bad_answers_are_rejected(self):
        for bad in (answer(), answer(unit(0.5), unit(0.6)), answer(unit(0.5), unit(0.5, "None")), answer(unit(1.1)),
                    answer(unit(-0.1)), answer(unit(True)), answer(unit("0.5")), answer(unit(0.5, reason=" ")),
                    '{"units": [1]}', '{"findings": []}', "no json"):
            with self.assertRaises(ValueError, msg=bad):
                hc.parse_units(bad, set(), "agy")

    def test_quota_falls_forward_to_claude(self):
        calls = Calls(agy=("fail", QUOTA), codex=("fail", QUOTA), claude=("ok", OK))
        found, _, attempts = self.judge(calls)
        self.assertEqual(calls.seen, ["agy", "codex", "claude"])
        self.assertEqual({f["family"] for f in found}, {"claude"})
        self.assertEqual([a["kind"] for a in attempts], ["quota", "quota", "success"])

    def test_error_does_not_open_claude(self):
        calls = Calls(agy=("fail", "boom"), codex=("ok", "not json"), claude=("ok", OK))
        found, why, attempts = self.judge(calls)
        self.assertIsNone(found)
        self.assertEqual(calls.seen, ["agy", "codex"])
        self.assertIn("소진", why)
        self.assertEqual([a["kind"] for a in attempts], ["error", "format"])

    def test_batch_without_agy_opens_claude_after_codex_quota_1135(self):
        budget = lambda: hc.CallBudget(6, float("inf"))
        for codex, want_seen, want_family in ((("fail", QUOTA), ["codex", "claude"], {"claude"}),
                                              (("fail", "boom"), ["codex"], None),
                                              (("ok", "not json"), ["codex"], None)):
            calls = Calls(agy=("ok", OK), codex=codex, claude=("ok", OK))
            cs = calls.callers()
            cs.pop("agy")
            found, _, _ = quiet(hc.judge, "pkg/a.py", {"pkg/a.py": SMALL}, [], cs, budget=budget())
            self.assertEqual(calls.seen, want_seen, codex)
            self.assertEqual(want_family, found and {f["family"] for f in found})

    def test_format_falls_to_codex(self):
        calls = Calls(agy=("ok", "no json here"), codex=("ok", answer(unit(0))), claude=("ok", OK))
        found, _, _ = self.judge(calls)
        self.assertEqual([f["verdict"] for f in found], [""])
        self.assertEqual(calls.seen, ["agy", "codex"])

    def test_prompt_has_evidence_and_numbered_file(self):
        p = hc.build_prompt("pkg/a.py", {"pkg/a.py": SMALL}, [{"line": 3, "detail": "함수 f 200줄"}])
        self.assertIn("- line 3: 함수 f 200줄", p)
        self.assertIn("    1| def ok(x):", p)


HEADER = """#pragma once
UCLASS()
class GAME_API UAccountManager : public UManagerBase
{
    GENERATED_BODY()
public:
    virtual void Init() override;
    int32 GetGold() const;
};
"""
BODY = """#include "AccountManager.h"
// 계정 정보를 읽는다
void UAccountManager::Init()
{
""" + '    UE_LOG(LogTemp, Log, TEXT("x"));\n' * 11 + "}\n"
WALLET = HEADER.replace("UAccountManager", "UWalletManager").replace("virtual void Init() override;", "void SetGold(int32 V);")


class CppTests(Base):
    """`#1112` — 헤더와 구현이 한 대상이고, 같은 부모를 둔 클래스를 함께 보여 준다."""

    def setUp(self):
        super().setUp()
        (self.twin / "config.yaml").write_text("track:\n  local_clone: repo\n", encoding="utf-8")
        self.paths = resolve("AX", registry=self.registry)
        self.write("Source/G/Public/AccountManager.h", HEADER)
        body = self.repo / "Source/G/Private/AccountManager.cpp"
        body.parent.mkdir(parents=True)
        body.write_bytes(BODY.encode("cp949"))
        self.write("Source/G/WalletManager.h", WALLET)
        self.commit("C++")

    def scan(self, *only):
        prompts = []

        def agy(prompt):
            prompts.append(prompt)
            return answer(unit(0.7), unit(0.8, "UAccountManager")), ""
        result = quiet(hc.run, self.paths, only=only, callers={"agy": agy})
        return result, prompts

    def test_pair_is_one_target_with_evidence_and_siblings(self):
        class_graph.build_full(self.paths)
        result, (prompt,) = self.scan("Source/G/Public", "Source/G/Private")
        self.assertEqual(list(result.checked), ["Source/G/AccountManager"])
        self.assertEqual([f["unit"] for f in result.checked["Source/G/AccountManager"]], ["", "UAccountManager"])
        self.assertLess(prompt.index("FILE: Source/G/Public/AccountManager.h"), prompt.index("FILE: Source/G/Private/"))
        self.assertIn("계정 정보를 읽는다", prompt)
        self.assertIn("- line 3: AccountManager.cpp 함수 UAccountManager::Init 로그·출력 11번", prompt)
        self.assertIn("- UWalletManager: GetGold, SetGold", prompt)

    def test_siblings_by_exact_or_shared_base_1136(self):
        rows = {"UMine": ["UBase", "IA"], "UExact": ["UBase", "IA"], "UBaseKin": ["UBase", "IB"],
                "UEngineMine": ["UObject", "IA"], "UEngineExact": ["UObject", "IA"], "UEngineOther": ["UObject", "IC"],
                "UIfaceOnly": ["UOther", "IA"]}
        with closing(graph_db.connect(self.paths)) as conn, conn:
            for n, ps in rows.items():
                conn.execute("INSERT INTO classes(name, parent, parents_json) VALUES (?, ?, ?)", (n, ps[0], json.dumps(ps)))
            conn.execute("INSERT INTO methods(class_name, method_name) VALUES ('UBaseKin', 'Tick')")
        self.assertEqual(hc.siblings_of(self.paths, {"UMine"}), {"UExact": [], "UBaseKin": ["Tick"]})
        self.assertEqual(hc.siblings_of(self.paths, {"UEngineMine"}), {"UEngineExact": []})
        self.assertNotIn("UIfaceOnly", hc.siblings_of(self.paths, {"UMine"}))

    def test_sibling_graph_mismatch_stops_that_class_1167(self):
        """#1167 R671-2 — 첫 부모가 비었거나 목록과 다르면 그 클래스 형제 비교를 멈추고 알린다. 다른 클래스는 그대로."""
        rows = (("UMine", "", ["UBase"]), ("UOdd", "UOther", ["UBase"]), ("UOrphanA", "", []), ("UOrphanB", "", ["X"]),
                ("UOk", "UBase", ["UBase", "IA"]), ("UOkKin", "UBase", ["UBase", "IB"]))
        with closing(graph_db.connect(self.paths)) as conn, conn:
            for n, p, ps in rows:
                conn.execute("INSERT INTO classes(name, parent, parents_json) VALUES (?, ?, ?)", (n, p, json.dumps(ps)))
        bad: list = []
        self.assertEqual(hc.siblings_of(self.paths, {"UMine", "UOdd"}, bad), {})
        self.assertEqual(bad, ["UMine", "UOdd"])
        bad = []
        self.assertEqual(hc.siblings_of(self.paths, {"UOk", "UMine"}, bad), {"UOkKin": []})
        self.assertEqual(bad, ["UMine"])
        self.assertEqual(hc.siblings_of(self.paths, {"UOk"}), {"UOkKin": []})
        res = hc.Result("r", "abc", "v", hc.Scope("abc", "", [], {}, [], "t"), graph_mismatch={"Source/G/X": ["UMine"]})
        self.assertIn("[그래프 불일치] Source/G/X — UMine", hc.report(res))

    def test_either_file_makes_the_record_stale(self):
        self.scan("Source/G/Public/AccountManager.h")
        target = ["Source/G/Private/AccountManager.cpp 의 Init"]
        self.assertEqual(quiet(hw.preflight, self.paths, target)["need_check"], [])
        self.write("Source/G/Public/AccountManager.h", HEADER + "// 바뀜\n")
        self.commit("헤더만")
        got = quiet(hw.preflight, self.paths, target)
        self.assertEqual((got["need_check"], got["files"][0]["stale"]), (["Source/G/Private/AccountManager.cpp"], True))

    def test_preflight_skips_files_missing_at_head_1303(self):
        # R644-8 — 짝 대상이 있어도 HEAD 에 없는 파일(.hpp 미커밋)은 need_check·command 에 넣지 않는다
        self.scan("Source/G/Public/AccountManager.h")
        self.write("Source/G/Public/AccountManager.h", HEADER + "// 바뀜\n")
        self.commit("헤더만")
        got = quiet(hw.preflight, self.paths, ["Source/G/Private/AccountManager.cpp · Source/G/Public/AccountManager.hpp"])
        self.assertEqual(got["need_check"], ["Source/G/Private/AccountManager.cpp"])
        self.assertNotIn("AccountManager.hpp", got["command"])

    def test_cpp_ratio_counts_macro_lines_1303(self):
        # R643-6·R644-6 — 매크로 줄도 비어 있지 않은 줄로 센다(원문 기준 주석 비율 0.4 < 상한 0.5)
        found = hmet.cpp_metrics("// c1\n// c2\nUPROPERTY()\nUPROPERTY()\nint a;\n")
        self.assertEqual([f["metric"] for f in found], [])

    def test_metrics(self):
        branches = "".join(f"  if (x == {i} && y) {{ return; }}\n" for i in range(25))
        found = hmet.cpp_metrics("void F(int x, bool y)\n{\n" + branches + "}\n")
        self.assertEqual([(f["metric"], f["value"]) for f in found], [("function_complexity", 51)])


class PreflightTests(Base):
    def check(self, *texts):
        return quiet(hw.preflight, self.paths, texts)

    def test_missing_then_checked_then_changed(self):
        target = "pkg/a.py, pkg/new.py, docs/x.py 및 기존 pkg/gone.py에서"
        got = self.check(target)
        self.assertEqual(got["need_check"], ["pkg/a.py", "pkg/gone.py"])
        self.assertIn("검사할까요?", got["ask"])
        self.assertTrue(got["command"].endswith("run AX --paths pkg/a.py pkg/gone.py"))
        self.assertFalse(self.paths.diagnostic_db.exists())

        calls = Calls(agy=("ok", OK), codex=("ok", OK), claude=("ok", OK))
        quiet(hc.run, self.paths, only=tuple(got["need_check"]), callers=calls.callers())
        self.write("docs/note.md", "x")
        self.commit("문서만")
        got = self.check(target)
        self.assertEqual([f["path"] for f in got["files"]], ["pkg/a.py", "pkg/gone.py"])
        self.assertEqual(got["files"][0]["revision"], self.c0[:12])
        self.assertIn("의심 2", got["summary"])
        self.assertEqual(got["files"][0]["findings"][0]["say"], "pkg/a.py 의 코드베이스가 망가진 것으로 의심 [0.7]")
        self.assertEqual(got["files"][0]["findings"][0]["note"], "모델의 예측 — 확정 아님, 확정은 사람만")
        self.assertNotIn("ask", got)

        self.write("pkg/a.py", SMALL + "# 바뀜\n")
        self.commit("내용 변경")
        got = self.check(target)
        self.assertEqual((got["need_check"], got["files"][0]["stale"]), (["pkg/a.py"], True))
        with patch.object(hc, "RULE_VERSION", "새 기준"):
            got = self.check(target)
            self.assertEqual((got["need_check"], got["files"]), (["pkg/a.py", "pkg/gone.py"], []))

    def test_notes_by_state(self):
        """`#1132` — 확정은 모방 금지, 의심은 예측 표지, 오판은 숨김, 수정 완료는 빠진다. 공유 say 는 그대로."""
        for name in ("b", "c", "d"):
            self.write(f"pkg/{name}.py", SMALL)
        self.commit("bcd")
        calls = Calls(agy=("ok", OK), codex=("ok", OK), claude=("ok", OK))
        quiet(hc.run, self.paths, only=("pkg/a.py", "pkg/b.py", "pkg/c.py", "pkg/d.py"), callers=calls.callers())
        lab = {f["path"]: f["findings"][0]["label"] for f in quiet(hmk.suspects, self.paths)["files"]}
        quiet(hmk.set_state, self.paths, lab["pkg/a.py"], "accepted", note="확정", by="사용자")
        quiet(hmk.set_state, self.paths, lab["pkg/b.py"], "dismissed", note="오판", by="사용자")
        quiet(hmk.set_state, self.paths, lab["pkg/d.py"], "accepted", note="확정", by="사용자")
        quiet(hmk.set_state, self.paths, lab["pkg/d.py"], "applied", note="고침", by="사용자")
        got = self.check("pkg/a.py pkg/b.py pkg/c.py pkg/d.py")
        seen = {x["path"]: (f["state"], f["note"], f["say"]) for x in got["files"] for f in x["findings"]}
        self.assertEqual(set(seen), {"pkg/a.py", "pkg/c.py"})
        self.assertEqual(seen["pkg/a.py"][:2], ("확정", hw.SEARCH_WARNING_NOTE))
        self.assertIn("망가졌다", seen["pkg/a.py"][2])
        self.assertEqual(seen["pkg/c.py"][:2], ("의심", "모델의 예측 — 확정 아님, 확정은 사람만"))
        self.assertNotIn("모델의 예측", seen["pkg/c.py"][2])

    def test_nothing_to_ask(self):
        self.assertIsNone(self.check("reports/", "", "pkg/new.py", "docs/x.py", "pkg/test_a.py"))

    def static_record(self, revision, checked):
        store.record(self.paths, store.Attempt(f"static-{revision[:6]}", revision, hc.STATIC_RULE_VERSION, 1,
                                               "success", checked=checked))

    def test_static_notice_1211(self):
        """`#1211` — 저장된 정적 의심을 알리기만 한다: 징후 있는 대상만 · 바뀌면 stale · 전략용 files 는 그대로."""
        signal = {"signal": "S2", "score": 0.7, "detail": "주석 처리된 코드 7줄 · 할 일 표지 0개"}
        self.static_record(self.c0, {"pkg/a.py": [signal], "pkg/gone.py": []})
        with patch.object(hc, "STATIC_PROJECT", "AX"):
            got = self.check("pkg/a.py pkg/gone.py")
            static = got["static"]
            self.assertEqual([x["path"] for x in static["files"]], ["pkg/a.py"])
            row = static["files"][0]
            self.assertEqual((row["score"], row["revision"], row["stale"]), (0.7, self.c0[:12], False))
            self.assertEqual(row["signals"], [{"signal": "S2", "label": "불필요 주석", "score": 0.7,
                                               "detail": signal["detail"]}])
            self.assertEqual(static["note"], hw.STATIC_NOTE)
            self.assertEqual(got["files"], [])
            self.assertIn("pkg/a.py (정적 의심), pkg/gone.py — 검사할까요?", got["ask"])
            self.assertIsNone(quiet(hw.preflight, self.paths, ["pkg/gone.py"]).get("static"))

            self.write("pkg/a.py", SMALL + "# 바뀜\n")
            self.commit("바뀜")
            self.assertTrue(self.check("pkg/a.py")["static"]["files"][0]["stale"])
        self.assertNotIn("static", self.check("pkg/a.py"))      # 정적 선별 프로젝트가 아니면 싣지 않는다


class SuspectsTests(Base):
    def list(self):
        return quiet(hmk.suspects, self.paths)

    def scan(self, path, *units):
        out = ("ok", answer(*units))
        quiet(hc.run, self.paths, only=(path,), callers=Calls(agy=out, codex=out, claude=out).callers())

    def test_worst_first_stale_and_deleted(self):
        self.assertEqual(self.list()["files"], [])
        self.assertFalse(self.paths.diagnostic_db.exists())
        self.write("pkg/b.py", SMALL)
        self.commit("b")
        for path, score in (("pkg/a.py", 0.7), ("pkg/b.py", 0.9), ("pkg/gone.py", 0.2)):
            self.scan(path, unit(score))
        self.assertEqual([(f["path"], f["stale"]) for f in self.list()["files"]], [("pkg/b.py", False), ("pkg/a.py", False)])
        self.write("pkg/a.py", SMALL + "# 바뀜\n")
        (self.repo / "pkg/b.py").unlink()
        self.commit("변경·삭제")
        self.assertEqual([(f["path"], f["stale"]) for f in self.list()["files"]], [("pkg/a.py", True)])
        self.scan("pkg/a.py", unit(0.1))
        self.assertEqual(self.list()["files"], [])

    def test_old_rule_records_are_not_used(self):
        store.record(self.paths, store.Attempt("old", self.c0, "hc1:x", 1, "success", checked={
            "pkg/a.py": [{"kind": "drift", "verdict": "확인", "rule": "R8", "line": 1, "evidence": "x"}]}))
        self.assertEqual(self.list()["files"], [])
        self.assertEqual(quiet(hw.preflight, self.paths, ["pkg/a.py"])["need_check"], ["pkg/a.py"])

    def test_dismissed_until_file_changes(self):
        self.scan("pkg/a.py", unit(0.8))
        fid = self.list()["files"][0]["findings"][0]["id"]
        for args in ((fid, " ", "오판이야"), (fid, "이유", "")):
            with self.assertRaises(ValueError):
                quiet(hmk.dismiss, self.paths, *args)
        with self.assertRaises(hc.HealthError):
            quiet(hmk.dismiss, self.paths, "없는id", "이유", "오판이야")
        got = quiet(hmk.dismiss, self.paths, fid, "의도한 구조다", "오판이야")
        self.assertEqual(got["path"], "pkg/a.py")
        # #1134 — 오판은 marks 한 곳에만 남고, set_state 로 기록한 오판과 같은 상태로 보인다
        mark = store.marks(self.paths)[("pkg/a.py", got["unit"])]
        self.assertEqual(mark["state"], "dismissed")
        self.assertTrue(got["id"].startswith("H"))
        self.assertEqual(quiet(hmk.get, self.paths, got["id"])["state"], hcom.STATE_LABEL["dismissed"])
        conn = store._read(self.paths)
        try:
            self.assertIsNone(conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'dismissals'").fetchone())
        finally:
            conn.close()
        self.scan("pkg/a.py", unit(0.8))
        self.assertEqual(self.list()["files"], [])
        # 두 입구를 번갈아 — 마지막 결정 하나
        quiet(hmk.set_state, self.paths, got["id"], "open", by="사용자")
        self.assertEqual(len(self.list()["files"]), 1)
        fid2 = self.list()["files"][0]["findings"][0]["id"]
        quiet(hmk.dismiss, self.paths, fid2, "다시 오판", "오판이야")
        self.assertEqual(self.list()["files"], [])
        self.write("pkg/a.py", SMALL + "# 바뀜\n")
        self.commit("변경")
        self.assertEqual(len(self.list()["files"]), 1)

    def test_review_revision_and_human_state(self):
        self.scan("pkg/a.py", unit(0.8))
        label = self.list()["files"][0]["findings"][0]["label"]
        payload = {"revision": self.c0, "verdict": "supported", "severity": "mid",
                   "impact": "공유 계산 호출", "side_effects": "입력 기본값의 기존 동작", "evidence": ["pkg/a.py:1 계산 경로"]}
        bad = quiet(hmk.record_review, self.paths, label, **{**payload, "severity": None})
        self.assertFalse(bad["ok"])
        self.assertIsNone(quiet(hmk.get, self.paths, label)["review"])
        self.assertTrue(quiet(hmk.record_review, self.paths, label, **payload)["ok"])
        got = quiet(hmk.get, self.paths, label)
        self.assertEqual((got["state"], got["current_revision"]), ("의심", self.c0))
        self.assertEqual(got["review"]["severity_label"], "중간")
        self.assertIn("입력 기본값의 기존 동작", got["body"])
        self.assertTrue(quiet(hmk.set_state, self.paths, label, "accepted", note="근거 확인", by="사용자")["ok"])
        self.assertTrue(quiet(hmk.set_state, self.paths, label, "applied", by="사용자")["ok"])
        self.assertEqual(quiet(hmk.get, self.paths, label)["state"], "수정 완료")

        self.write("pkg/gone.py", SMALL + "# 호출 경로 변경\n")
        head = self.commit("다른 파일 변경")
        self.assertFalse(quiet(hmk.record_review, self.paths, label, **payload)["ok"])
        self.assertTrue(quiet(hmk.get, self.paths, label)["review"]["stale"])
        fresh = {**payload, "revision": head, "verdict": "uncertain", "severity": None, "evidence": []}
        self.assertTrue(quiet(hmk.record_review, self.paths, label, **fresh)["ok"])
        got = quiet(hmk.get, self.paths, label)
        self.assertEqual(got["state"], "수정 완료")
        self.assertEqual(got["review"]["verdict_label"], "판단 보류")
        self.assertFalse(got["review"]["stale"])


class LinkIssueTests(Base):
    """`#1281` — 확정 H 에 대응 일감 번호를 남기고 보존한다."""

    list = SuspectsTests.list
    scan = SuspectsTests.scan

    def accepted(self):
        self.scan("pkg/a.py", unit(0.8))
        label = self.list()["files"][0]["findings"][0]["label"]
        self.assertTrue(quiet(hmk.set_state, self.paths, label, "accepted", note="고친다", by="사용자")["ok"])
        return label

    def test_only_accepted_and_one_issue(self):
        self.scan("pkg/a.py", unit(0.8))
        label = self.list()["files"][0]["findings"][0]["label"]
        got = quiet(hmk.link_issue, self.paths, label, 7, by="사용자")
        self.assertFalse(got["ok"])
        self.assertIn("확정한 것만", got["reason"])
        self.assertNotIn("issue", self.list()["files"][0]["findings"][0])
        self.assertTrue(quiet(hmk.set_state, self.paths, label, "accepted", note="고친다", by="사용자")["ok"])
        for bad in (0, -1, True, "7"):
            self.assertFalse(quiet(hmk.link_issue, self.paths, label, bad, by="사용자")["ok"])
        self.assertFalse(quiet(hmk.link_issue, self.paths, label, 7, by=" ")["ok"])
        self.assertEqual(quiet(hmk.link_issue, self.paths, label, 7, by="사용자"),
                         {"ok": True, "id": label, "path": "pkg/a.py", "issue": 7})
        again = quiet(hmk.linkable, self.paths, label, 7)
        self.assertTrue(again["ok"] and again["already"])
        self.assertTrue(quiet(hmk.link_issue, self.paths, label, 7, by="사용자")["already"])
        other = quiet(hmk.linkable, self.paths, label, 8)
        self.assertFalse(other["ok"])
        self.assertIn("#7", other["reason"])
        self.assertIn("#7", quiet(hmk.linkable, self.paths, label)["reason"])     # 새 일감 자리도 거절
        finding = self.list()["files"][0]["findings"][0]
        self.assertEqual((finding["issue"], finding["status"]), (7, "accepted"))
        got = quiet(hmk.get, self.paths, label)
        self.assertEqual(got["issue"], 7)
        self.assertIn("- 대응 일감: #7", got["body"])

    def test_issue_survives_later_states(self):
        label = self.accepted()
        self.assertTrue(quiet(hmk.link_issue, self.paths, label, 9, by="사용자")["ok"])
        self.assertTrue(quiet(hmk.set_state, self.paths, label, "applied", by="사용자", commit="abc1234")["ok"])
        mark = next(iter(store.marks(self.paths).values()))
        self.assertEqual((mark["state"], mark["issue"]), ("applied", 9))

    def test_old_marks_table_without_issue_column(self):
        """칸 없는 옛 DB — 읽기는 그대로, 첫 쓰기에서 issue 열을 더한다."""
        label = self.accepted()
        conn = sqlite3.connect(self.paths.diagnostic_db)
        try:
            conn.execute("ALTER TABLE marks DROP COLUMN issue")
            conn.commit()
        finally:
            conn.close()
        self.assertNotIn("issue", self.list()["files"][0]["findings"][0])
        self.assertIsNone(quiet(hmk.get, self.paths, label)["issue"])
        self.assertTrue(quiet(hmk.link_issue, self.paths, label, 11, by="사용자")["ok"])
        self.assertEqual(self.list()["files"][0]["findings"][0]["issue"], 11)


class LinkedStatusTests(Base):
    """`#1282` — 일감에 연결된 확정 H 수집과 재검사 판정(읽기만 · 상태 쓰기 0)."""

    list = SuspectsTests.list
    scan = SuspectsTests.scan
    accepted = LinkIssueTests.accepted

    def test_collect_only_accepted_and_this_issue(self):
        self.assertEqual(hmk.linked_for_issue(self.paths, 5), {"ok": True, "items": [], "paths": []})
        label = self.accepted()
        self.assertEqual(hmk.linked_for_issue(self.paths, 5)["items"], [])          # 확정이지만 연결 없음
        quiet(hmk.link_issue, self.paths, label, 5, by="사용자")
        got = hmk.linked_for_issue(self.paths, 5)
        self.assertEqual(got, {"ok": True, "paths": ["pkg/a.py"],
                               "items": [{"id": label, "path": "pkg/a.py", "unit": "", "score": 0.8}]})
        self.assertEqual(hmk.linked_for_issue(self.paths, 6)["items"], [])
        quiet(hmk.set_state, self.paths, label, "applied", by="사용자", commit="abc1234")
        self.assertEqual(hmk.linked_for_issue(self.paths, 5)["items"], [])          # 고침 뒤엔 안 모은다

    def test_status_before_and_after_rescan(self):
        label = self.accepted()
        quiet(hmk.link_issue, self.paths, label, 5, by="사용자")
        before = store.marks(self.paths)
        got = hc.linked_status(self.paths, 5)
        self.assertEqual([(x["id"], x["verdict"]) for x in got["items"]], [(label, "재검사 전")])
        self.assertIn("재검사 전", hc.report_linked(got))
        # R954-2·R957-2 — 재검사 전에는 화살표(→ 지금) 없이 기존 점수만
        self.assertIn("(전 0.8)", hc.report_linked(got))
        self.assertNotIn("→", hc.report_linked(got))
        self.write("pkg/a.py", SMALL + "# 고침\n")
        self.commit("fix")
        self.scan("pkg/a.py", unit(0.3))
        item = hc.linked_status(self.paths, 5)["items"][0]
        self.assertEqual((item["verdict"], item["before"], item["score"]), ("고침 기록 제안", 0.8, 0.3))
        self.scan("pkg/a.py", unit(hc.SUSPECT_AT))
        self.assertEqual(hc.linked_status(self.paths, 5)["items"][0]["verdict"], "확정 유지")   # 경계는 유지
        empty = {"pkg/a.py": {"run_id": "hc-new", "revision": "f" * 40, "findings": []}}
        with patch.object(store, "latest_checked", return_value=empty):        # 그 단위 지적 없음
            item = hc.linked_status(self.paths, 5)["items"][0]
        self.assertEqual((item["verdict"], item["score"]), ("고침 기록 제안", 0.0))
        self.assertEqual(store.marks(self.paths), before)                         # 상태 쓰기 0
        self.assertIn("health_set_state", hc.report_linked(hc.linked_status(self.paths, 5)))
        self.assertIn("없음", hc.report_linked(hc.linked_status(self.paths, 6)))

    def test_read_failure_is_reason(self):
        with patch.object(store, "marks", side_effect=OSError("잠김")):
            got = hc.linked_status(self.paths, 5)
        self.assertFalse(got["ok"])
        self.assertIn("잠김", got["reason"])
        self.assertIn("거절", hc.report_linked(got))


class SearchWarningTests(Base):
    """검색 응답의 확정 H 경고 (`#1131`) — 확정만 · 실패는 검색을 막지 않는다."""

    list = SuspectsTests.list
    scan = SuspectsTests.scan

    def setUp(self):
        super().setUp()
        for name in ("b", "c"):
            self.write(f"pkg/{name}.py", SMALL)
        self.commit("bc")
        for name in ("a", "b", "c"):
            self.scan(f"pkg/{name}.py", unit(0.8, reason=f"{name} 는 여러 일을 섞는다"))
        self.labels = {f["path"]: f["findings"][0]["label"] for f in self.list()["files"]}
        quiet(hmk.set_state, self.paths, self.labels["pkg/a.py"], "accepted", note="확정", by="사용자")
        quiet(hmk.set_state, self.paths, self.labels["pkg/b.py"], "dismissed", note="오판", by="사용자")

    def warn(self, files, git=hc._git):
        return quiet(hw.search_warnings, self.paths, files, git=git)

    def test_only_accepted_is_warned(self):
        got = self.warn(["pkg/a.md", "pkg/b.md", "pkg/c.md", "pkg/a.md", "pkg.md"])
        self.assertNotIn("health_warnings_error", got)
        self.assertEqual([(w["file"], w["label"], w["target"]) for w in got["health_warnings"]],
                         [("pkg/a.md", self.labels["pkg/a.py"], "pkg/a.py")])
        w = got["health_warnings"][0]
        self.assertIn("a 는 여러 일을 섞는다", w["reason"])
        self.assertIn("망가졌다", w["say"])
        self.assertEqual(w["note"], hw.SEARCH_WARNING_NOTE)

    def test_input_mismatch_stops_warnings_1167(self):
        """#1167 R662-1 — 반복자는 정상 처리, 문자열 아닌·빈 원소는 경고 계산을 멈추고 원인을 싣는다."""
        self.assertEqual(len(self.warn(iter(["pkg/a.md"]))["health_warnings"]), 1)
        self.assertEqual(len(self.warn((f for f in ["pkg/a.md"]))["health_warnings"]), 1)
        for bad, n in ((["pkg/a.md", None], 1), (["pkg/a.md", "", 3], 2)):
            got = self.warn(bad)
            self.assertEqual(got["health_warnings"], [])
            self.assertEqual(got["health_warnings_error"], f"입력 불일치: 문자열 아닌 히트 {n}건 — 경고 계산을 멈췄다")

    def test_input_shape_never_raises_1287(self):
        """#1287 R716-1 — 단일 문자열은 입력 불일치, 비반복·반복 중 예외는 사유만 싣고 밖으로 던지지 않는다."""
        for one in ("pkg/a.md", b"pkg/a.md"):
            got = self.warn(one)
            self.assertEqual(got["health_warnings"], [])
            self.assertEqual(got["health_warnings_error"], "입력 불일치: 히트 목록이 아니다 — 경고 계산을 멈췄다")

        def broken():
            yield "pkg/a.md"
            raise RuntimeError("반복 중 실패")
        for bad, kind in ((42, "TypeError"), (broken(), "RuntimeError")):
            got = self.warn(bad)
            self.assertEqual(got["health_warnings"], [])
            self.assertEqual(got["health_warnings_error"], f"{kind}: 저장된 진단을 읽지 못했다")

    def test_no_accepted_hit_reads_no_git(self):
        def boom(*a):
            raise AssertionError("git 을 읽으면 안 된다")
        self.assertEqual(self.warn(["pkg/c.md", "x/y.md"], git=boom), {"health_warnings": []})
        self.assertEqual(self.warn([]), {"health_warnings": []})

    def test_failure_is_reported_without_path(self):
        def boom(*a):
            raise OSError(f"{self.repo} 를 읽지 못했다")
        got = self.warn(["pkg/a.md"], git=boom)
        self.assertEqual(got["health_warnings"], [])
        self.assertIn("OSError", got["health_warnings_error"])
        self.assertNotIn(str(self.base), got["health_warnings_error"])

    def entrances(self, warning_patch=None):
        """두 입구(마스터 MCP · 8103 웹) 응답 — 검색기는 대역, 진단은 임시 트윈의 실제 기록."""
        from master.context_search import search as search_mod
        from master.context_search import paths as paths_mod
        from master.context_search.search import Hit
        from master.projects import mcp_server
        from master.webui import routes
        import master.context_search as cs

        hits = [Hit("pkg/c.md", "bm25", 0.03, bm25_score=2.0, excerpt="c"),
                Hit("pkg/a.md", "vector+bm25", 0.02, similarity=0.4, excerpt="a")]

        class Searcher:
            last_log_result = {"ok": True, "search_id": 1, "request_id": "r"}

            def __init__(self, *a):
                pass

            def search(self, q, limit=10):
                return list(hits)

        with patch.object(paths_mod, "resolve", lambda *a, **k: self.paths), \
                patch.object(search_mod, "open_search", lambda *a: Searcher()), \
                patch.object(cs, "ContextSearch", Searcher), \
                patch.object(routes, "_search_row", lambda p, h: {"file": h.file_id, "score": h.rrf_score}):
            with warning_patch or nullcontext():
                mcp = json.loads(quiet(mcp_server._search_context, "질의", 5))
                web = quiet(routes._api_search, self.paths, "질의", 5)
            with patch.object(hw, "search_warnings", lambda *a, **k: {}):
                base = (json.loads(quiet(mcp_server._search_context, "질의", 5)), quiet(routes._api_search, self.paths, "질의", 5))
        return mcp, web, base

    def test_both_entrances_carry_accepted_only_and_keep_hits(self):
        mcp, web, (mcp0, web0) = self.entrances()
        for got in (mcp, web):
            self.assertEqual([(w["file"], w["label"]) for w in got["health_warnings"]],
                             [("pkg/a.md", self.labels["pkg/a.py"])])
            self.assertNotIn("health_warnings_error", got)
        self.assertEqual(mcp["hits"], mcp0["hits"])
        self.assertEqual(web["results"], web0["results"])
        self.assertEqual([h["file_id"] for h in mcp["hits"]], ["pkg/c.md", "pkg/a.md"])

    def test_both_entrances_fail_open(self):
        warning_patch = patch.object(hc.store, "marks", side_effect=OSError("읽기 실패"))
        self.assert_search_survives_warning_failure(warning_patch, "OSError")

    def assert_search_survives_warning_failure(self, warning_patch, error_type):
        mcp, web, (mcp0, web0) = self.entrances(warning_patch)
        self.assertTrue(mcp["ok"])
        self.assertEqual((mcp["hits"], web["results"]), (mcp0["hits"], web0["results"]))
        for got in (mcp, web):
            self.assertEqual(got["health_warnings"], [])
            self.assertEqual(got["health_warnings_error"], f"{error_type}: 저장된 진단을 읽지 못했다")

    def test_both_entrances_keep_hits_when_warning_import_fails(self):
        original_import = builtins.__import__

        def fail_health_import(name, globals=None, locals=None, fromlist=(), level=0):
            if level in (1, 2) and "health_warnings" in (fromlist or ()) and (globals or {}).get("__name__") in {
                "master.projects.mcp_server", "master.webui.routes", "master.search_warning_fields",
            }:
                raise ImportError(f"{self.repo}에서 건강도 모듈을 불러올 수 없다")
            return original_import(name, globals, locals, fromlist, level)

        warning_patch = patch.object(builtins, "__import__", side_effect=fail_health_import)
        with self.assertLogs("master.search_warning_fields", level="WARNING") as logs:
            self.assert_search_survives_warning_failure(warning_patch, "ImportError")
        self.assertEqual(len(logs.output), 2)

    def test_both_entrances_keep_hits_when_warning_lookup_raises(self):
        warning_patch = patch.object(hw, "search_warnings", side_effect=RuntimeError(f"{self.repo} 읽기 실패"))
        with self.assertLogs("master.search_warning_fields", level="WARNING") as logs:
            self.assert_search_survives_warning_failure(warning_patch, "RuntimeError")
        self.assertEqual(len(logs.output), 2)

    def test_mcp_search_survives_webui_import_failure_1302(self):
        # R675-4·R676-4 — MCP 검색은 웹 UI(routes) 모듈 import 실패와 무관하게 결과·경고를 낸다.
        mcp, _, (mcp0, _) = self.entrances(patch.dict(sys.modules, {"master.webui.routes": None}))
        self.assertTrue(mcp["ok"], mcp)
        self.assertEqual(mcp["hits"], mcp0["hits"])
        self.assertEqual([(w["file"], w["label"]) for w in mcp["health_warnings"]],
                         [("pkg/a.md", self.labels["pkg/a.py"])])

    def test_dispatch_note_and_marks_1133(self):
        got = quiet(hw.dispatch_warnings, self.paths, ["pkg/a.py", "pkg/b.py", "pkg/c.py"])["health_warnings"]
        self.assertEqual([(w["file"], w["label"]) for w in got], [("pkg/a.py", self.labels["pkg/a.py"])])
        note = hw.lane_note(got)
        self.assertTrue(note.startswith(hw.LANE_NOTE_HEAD))
        self.assertIn(f"- {self.labels['pkg/a.py']} pkg/a.py: a 는 여러 일을 섞는다", note)
        self.assertEqual(hw.health_marks(got + got), [{"file": "pkg/a.py", "label": self.labels["pkg/a.py"]}])
        self.assertEqual(hw.health_marks([{"file": "pkg/한글.py", "label": "H9"}]), [])
        self.assertEqual((hw.lane_note([]), hw.health_marks([])), ("", []))

    def test_plan_targets_skip_unclosed_placeholder_1303(self):
        # R675-1·R676-1 — 닫히지 않은 < · 짝 없는 > 가 든 토큰은 뒤쪽 조각도 경로로 뽑지 않는다
        body = ("<!-- ax:plan:begin v=1 -->\n| ID | 상태 | 목표 | 대상 | 선행 | 검증 | 근거 |\n|---|---|---|---|---|---|---|\n"
                "| T1 | 대기 | x | pkg/<name/a.py · pkg/ok.py | — | y | |\n"
                "| T2 | 대기 | x | pkg/x>/b.py | — | y | |\n"
                "<!-- ax:plan:end -->")
        self.assertEqual(hw.plan_target_files(body), ["pkg/ok.py"])

    def test_tree_keeps_non_ascii_paths_1303(self):
        # R802-1 — ls-tree 를 -z 로 읽어 한글·공백 경로가 원문 키로 잡힌다
        from master import health_common as hcm
        for name in ("pkg/한 글.py", "pkg/plain.py"):
            p = self.repo / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(self.repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "k"],
                       check=True)
        got = hcm._tree(self.paths, "HEAD")
        self.assertIn("pkg/한 글.py", got)
        self.assertIn("pkg/plain.py", got)

    def test_ticket_warnings_from_plan_targets_1133(self):
        body = ("<!-- ax:plan:begin v=1 -->\n| ID | 상태 | 목표 | 대상 | 선행 | 검증 | 근거 |\n|---|---|---|---|---|---|---|\n"
                "| T1 | 대기 | x | `pkg/a.py`, (pkg/b.py) · `Source/G/Private/Foo.cpp` | — | y | |\n"
                "| T2 | 대기 | z | pkg/<번호>/a.py · `<root>/loose.hpp` · pkg/stub.py<종류> · reports/<번호>-x.md | T1 | y | |\n"
                "<!-- ax:plan:end -->")
        self.assertEqual(hw.plan_target_files(body), ["Source/G/Private/Foo.cpp", "pkg/a.py", "pkg/b.py"])
        got = quiet(hw.ticket_warnings, body, resolve=lambda: self.paths)
        self.assertEqual([w["file"] for w in got["health_warnings"]], ["pkg/a.py"])
        self.assertEqual(hw.ticket_warnings("플랜 없음"), {"health_warnings": []})
        def boom():
            raise RuntimeError("x")
        bad = quiet(hw.ticket_warnings, body, resolve=boom)
        self.assertEqual(bad["health_warnings"], [])
        self.assertIn("RuntimeError", bad["health_warnings_error"])

    def test_cpp_context_paths_map_to_class_target(self):
        stem = "Source/G/Public/Foo"
        self.assertEqual(hc.target_of(stem + ".h"), "Source/G/Foo")
        self.assertEqual(hc.target_of("Source/G/Private/Foo.cpp"), "Source/G/Foo")


class FindTests(Base):
    """`#1113` — 검사할 대상을 먼저 보이고, 검사 뒤 바뀌지 않은 것은 다시 검사하지 않는다."""

    def main(self, *args, callers=None):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            rc = hc.main(list(args), registry=self.registry, callers=callers)
        self.assertEqual(rc, 0, out.getvalue())
        return out.getvalue()

    def test_topic_uses_search_and_well_covered_domains(self):
        for name in ("b", "c", "d", "e", "f"):
            self.write(f"pkg/{name}.py", SMALL)
        self.commit("파일")
        domains = {"Mission": ["a", "b", "c"], "Ui": ["a", "d", "e", "f"]}
        hits = [SimpleNamespace(file_id=f) for f in ("pkg/a.md", "pkg/없음.md", "Content/x.md", "pkg/b.md")]
        # `#272` — 문서→소스는 머리말 `sources` 만 본다. pkg/b.md 는 칸이 없어 대응 불명(검색 대상 아님).
        (self.paths.context / "pkg").mkdir(parents=True, exist_ok=True)
        (self.paths.context / "pkg/a.md").write_text(
            '---\ntags: []\nsources: ["pkg/a.py"]\n---\n본문\n', encoding="utf-8")
        (self.paths.context / "pkg/b.md").write_text("---\ntags: []\n---\n본문\n", encoding="utf-8")
        with patch("master.context_search.search.ContextSearch") as search, \
                patch("master.context_search.infer.membership", return_value={"A": "Mission", "B": "Ui"}), \
                patch("master.ontology.collect.members_of",
                      side_effect=lambda _, d: {n: f"pkg/{n}.py" for n in domains[d]}):
            search.return_value.search.return_value = hits
            out = self.main("find", "AX", "미션 시스템")
            self.assertIn("검사할 것 3개", out)
            self.assertIn("1. pkg/a.py — 검색", out)
            self.assertIn("2. pkg/b.py — 온톨로지 Mission", out)
            self.assertTrue(out.strip().endswith("run AX --paths pkg/a.py pkg/b.py pkg/c.py"), out)
            calls = Calls(agy=("ok", OK), codex=("ok", OK), claude=("ok", OK))
            self.main("run", "AX", "--paths", "pkg/a.py", "pkg/b.py", "pkg/c.py", callers=calls.callers())
            again = self.main("find", "AX", "미션 시스템")
            self.assertIn("검사할 것 0개", again)
            self.assertIn("이미 검사: pkg/a.py 의심 [0.7]", again)
            self.assertNotIn("검사 명령", again)

    def test_all_resumes_after_interruption(self):
        for name in ("b", "c"):
            self.write(f"pkg/{name}.py", branchy(50 if name == "b" else 90))
        self.commit("복잡")
        seen = []

        def stop_at_second(prompt):
            seen.append(prompt)
            if len(seen) == 2:
                raise KeyboardInterrupt
            return OK, ""
        self.assertIn("1. pkg/c.py", self.main("find", "AX"))
        with self.assertRaises(KeyboardInterrupt):
            self.main("run", "AX", "--all", callers={"agy": stop_at_second})
        self.assertIn("1. pkg/b.py", self.main("find", "AX"))
        self.main("run", "AX", "--all", callers={"agy": stop_at_second})
        self.assertEqual(len(seen), 3)
        self.assertIn("검사할 것 0개", self.main("find", "AX"))


class RunTests(Base):
    def run_main(self, *args, calls=None):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = hc.main(["run", *args], registry=self.registry,
                         callers=calls.callers() if calls else None)
        return rc, out.getvalue(), err.getvalue()

    def test_success_records_and_lookup(self):
        (self.twin / "bm25.db").write_bytes(b"index")
        (self.twin / "context_digest.json").write_text("{}", encoding="utf-8")
        before = {n: hashlib.sha256((self.twin / n).read_bytes()).hexdigest()
                  for n in ("bm25.db", "context_digest.json")}
        self.write("pkg/a.py", branchy(20))
        c1 = self.commit("c1")
        calls = Calls(agy=("ok", OK), codex=("ok", OK), claude=("ok", OK))
        rc, out, err = self.run_main("AX", "--base", self.c0, calls=calls)
        self.assertEqual(rc, 0, out + err)
        self.assertIn("[0.7] 의심 pkg/a.py:1 파일 전체", out)
        self.assertIn("[health] 실행", err)
        self.assertEqual(store.latest_checked(self.paths, hc.RULE_VERSION)["pkg/a.py"]["revision"], c1)
        after = {n: hashlib.sha256((self.twin / n).read_bytes()).hexdigest() for n in before}
        self.assertEqual(before, after)

    def test_partial(self):
        self.write("pkg/a.py", SMALL + "# x\n")
        self.write("pkg/bad.py", "def broken(:\n")
        self.commit("c1")
        calls = Calls(agy=("ok", OK), codex=("ok", OK), claude=("ok", OK))
        res = quiet(hc.run, self.paths, base=self.c0, run_id="r1", callers=calls.callers())
        self.assertEqual(res.status, "partial")
        self.assertIn("pkg/bad.py", res.failed)
        self.assertEqual(list(store.latest_checked(self.paths, hc.RULE_VERSION)), ["pkg/a.py"])

    def test_all_failed(self):
        calls = Calls(agy=("fail", "boom"), codex=("fail", "boom"), claude=("ok", OK))
        res = quiet(hc.run, self.paths, only=("pkg/a.py",), callers=calls.callers())
        self.assertEqual(res.status, "failed")
        self.assertNotIn("claude", calls.seen)

    def test_bounded_scope_counts_fallback_and_checkpoints(self):
        scope = hc.resolve_scope(self.paths, only=("pkg",))
        calls = Calls(agy=("fail", "boom"), codex=("ok", OK), claude=("ok", OK))
        result = quiet(hc.run_scope, self.paths, scope, run_id="weekly",
                       callers=calls.callers(), budget=hc.CallBudget(2, float("inf")))
        self.assertEqual(calls.seen, ["agy", "codex"])
        self.assertEqual(list(result.checked), ["pkg/a.py"])
        self.assertEqual(result.deferred, {"pkg/gone.py": hc.CALL_LIMIT})
        self.assertEqual(result.failed, {})
        self.assertEqual(list(store.history(self.paths, "weekly")[0]["checked"]), ["pkg/a.py"])

        timed_out = quiet(hc.run_scope, self.paths, scope, run_id="late",
                          callers=calls.callers(), budget=hc.CallBudget(6, 0))
        self.assertEqual(calls.seen, ["agy", "codex"])
        self.assertEqual(set(timed_out.deferred.values()), {hc.TIME_LIMIT})
        self.assertEqual(store.history(self.paths, "late"), [])

    def test_dry_run_and_mount(self):
        calls = Calls(agy=("ok", OK), codex=("ok", OK), claude=("ok", OK))
        rc, out, _ = self.run_main("AX", "--paths", "pkg", "--dry-run", calls=calls)
        self.assertEqual(rc, 0)
        self.assertIn("예상 상용 호출 2회", out)
        self.assertEqual(calls.seen, [])
        self.assertFalse(self.paths.diagnostic_db.exists())
        rc, _, err = self.run_main("Other", "--paths", "pkg")
        self.assertEqual(rc, 2)
        self.assertIn("마운트되지 않은", err)
        self.assertFalse(self.paths.diagnostic_db.exists())

    def test_all_refuses_scope_arguments_1298(self):
        # R645-2·R647-2 — --all 과 --rev·--base·--paths 를 함께 주면 조용히 무시하지 않고 거절한다
        calls = Calls(agy=("ok", OK), codex=("ok", OK), claude=("ok", OK))
        for extra in (["--rev", self.c0], ["--base", self.c0], ["--paths", "pkg"]):
            err = io.StringIO()
            with redirect_stdout(io.StringIO()), redirect_stderr(err), self.assertRaises(SystemExit) as cm:
                hc.main(["run", "AX", "--all", *extra], registry=self.registry, callers=calls.callers())
            self.assertEqual(cm.exception.code, 2, extra)
            self.assertIn("--all", err.getvalue())
            self.assertIn(extra[0], err.getvalue())
        self.assertEqual(calls.seen, [])
        self.assertFalse(self.paths.diagnostic_db.exists())
        rc, out, _ = self.run_main("AX", "--all", "--dry-run", calls=calls)
        self.assertEqual(rc, 0, out)
        self.assertIn("수치가 기준을 넘은 것 전체", out)
        rc, out, _ = self.run_main("AX", "--base", self.c0, "--paths", "pkg", "--dry-run", calls=calls)
        self.assertEqual(rc, 0, out)
        self.assertEqual(calls.seen, [])


class Review610Tests(Base):
    """`#1292` — R610-4·5·7·8 회귀."""

    def test_korean_path_in_scope_and_deleted(self):
        self.write("pkg/한글.py", SMALL)
        c1 = self.commit("c1")
        self.assertIn("pkg/한글.py", hc.resolve_scope(self.paths, base=self.c0).targets)
        self.assertIn("pkg/한글.py", hc.resolve_scope(self.paths, only=("pkg",)).targets)
        (self.repo / "pkg/한글.py").unlink()
        self.commit("c2")
        self.assertIn("pkg/한글.py", hc.resolve_scope(self.paths, base=c1).deleted)

    def test_base_and_paths_intersect(self):
        self.write("pkg/a.py", SMALL + "# c\n")
        self.write("pkg/b.py", SMALL)
        self.commit("c1")
        s = hc.resolve_scope(self.paths, base=self.c0, only=("pkg/a.py",))
        self.assertEqual(s.targets, ["pkg/a.py"])
        self.assertIn("pkg/a.py", s.label)

    def test_complexity_skips_nested_definitions(self):
        inner = "".join(f"        if x == {i}:\n            return {i}\n" for i in range(10))
        src = (f"def outer(x):\n    def inner(x):\n{inner}        return 0\n"
               "    f = lambda y: 1 if y else 2\n    return inner(x)\n")
        outer = ast.parse(src).body[0]
        self.assertEqual(hmet._complexity(outer), 1)
        self.assertEqual(hmet._complexity(outer.body[0]), 11)

    def test_duplicates_keep_three_others(self):
        import tracemalloc
        texts = {f"pkg/m{i}.py": dup_block("f") for i in range(600)}
        tracemalloc.start()
        out = hmet.duplicates(texts)
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        self.assertEqual(len(out), 600)
        detail = out["pkg/m0.py"][0]["detail"]
        self.assertEqual(detail.count("pkg/m"), 3, detail)
        self.assertLess(peak, 8_000_000, f"{peak / 1e6:.1f}MB")


if __name__ == "__main__":
    unittest.main()
