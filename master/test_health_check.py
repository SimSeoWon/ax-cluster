"""health_check 검사 — 임시 트윈·실제 git·실제 SQLite, LLM 은 대역 (`#1103`)."""
import hashlib
import io
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from master import diagnostic_store as store
from master import health_check as hc
from master.context_search.paths import resolve

RULES = """version: 1
rules:
  - id: R1
    title: 공개 경로에 예외 문자열을 내지 않는다
    description: 예외 문자열은 절대경로를 싣는다.
    source: CLAUDE.md
  - id: R2
    title: 백틱 글을 셸로 넘기지 않는다
    description: 파일로 넘긴다.
    source: sim-desktop.md
"""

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
        (self.twin / hc.RULES_FILE).write_text(RULES, encoding="utf-8")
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


class RuleTests(Base):
    def test_load_and_version(self):
        rules = hc.load_rules(self.twin / hc.RULES_FILE)
        self.assertEqual(rules.ids(), {"R1", "R2"})
        v = rules.version()
        self.assertTrue(v.startswith(hc.ANALYZER_VERSION + ":"))
        self.assertEqual(v, hc.load_rules(self.twin / hc.RULES_FILE).version())
        self.assertTrue(rules.version(llm=False).endswith(":nollm"))
        (self.twin / hc.RULES_FILE).write_text(RULES.replace("파일로 넘긴다", "파일로만"), encoding="utf-8")
        self.assertNotEqual(v, hc.load_rules(self.twin / hc.RULES_FILE).version())

    def test_rejects_bad_files(self):
        p = self.twin / hc.RULES_FILE
        for text in (RULES.replace("id: R2", "id: R1"), RULES.replace("source: sim-desktop.md", "source: ''"),
                     RULES.replace("id: R2", "id: X2"), "version: 1\nrules: []\n"):
            p.write_text(text, encoding="utf-8")
            with self.assertRaises(hc.HealthError):
                hc.load_rules(p)
        p.unlink()
        with self.assertRaises(hc.HealthError):
            hc.load_rules(p)


class ScopeTests(Base):
    def test_base_range(self):
        self.write("pkg/a.py", SMALL + "\n# changed\n")
        self.write("pkg/new.py", SMALL)
        self.write("pkg/notes.txt", "x")
        self.write("docs/x.py", SMALL + "# changed\n")
        (self.repo / "pkg/gone.py").unlink()
        c1 = self.commit("c1")
        s = hc.resolve_scope(self.paths, base=self.c0)
        self.assertEqual(s.revision, c1)
        self.assertEqual(s.base, self.c0)
        self.assertEqual(s.targets, ["pkg/a.py", "pkg/new.py"])
        self.assertEqual(list(s.excluded), ["docs/x.py"])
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


class MetricTests(unittest.TestCase):
    def test_metrics_only_suspect(self):
        found = hc.metrics(branchy(20))
        self.assertTrue(found)
        self.assertTrue(all(f["verdict"] == hc.SUSPECTED for f in found))
        cc = [f for f in found if f["metric"] == "function_complexity"]
        self.assertEqual(cc[0]["value"], 21)
        self.assertEqual(hc.metrics(SMALL), [])

    def test_comment_ratio(self):
        text = '"""doc\nmore\nmore"""\n# a\n# b\nx = 1\n'
        found = hc.metrics(text)
        self.assertEqual([f["metric"] for f in found], ["comment_ratio"])

    def test_duplicates_across_files(self):
        out = hc.duplicates({"a.py": dup_block("f"), "b.py": dup_block("g"), "c.py": SMALL})
        self.assertEqual(sorted(out), ["a.py", "b.py"])
        self.assertTrue(all(f["metric"] == "duplicate_block" and f["verdict"] == hc.SUSPECTED
                            for fs in out.values() for f in fs))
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
OK = '{"findings": [{"rule": "R1", "line": 1, "evidence": "def ok", "reason": "위반"},' \
     ' {"rule": "R9", "line": 2, "evidence": "x", "reason": "모름"}, {"rule": "", "line": 2}]}'


class JudgeTests(Base):
    def setUp(self):
        super().setUp()
        self.rules = hc.load_rules(self.twin / hc.RULES_FILE)

    def judge(self, calls):
        return quiet(hc.judge, "pkg/a.py", SMALL, self.rules, calls.callers())

    def test_agy_first_and_verdicts(self):
        calls = Calls(agy=("ok", "```json\n" + OK + "\n```"), codex=("ok", OK), claude=("ok", OK))
        found, why, attempts = self.judge(calls)
        self.assertEqual(calls.seen, ["agy"])
        self.assertEqual([f["verdict"] for f in found], [hc.CONFIRMED, hc.SUSPECTED, hc.SUSPECTED])
        self.assertEqual(found[1]["cited"], "R9")
        self.assertEqual({f["family"] for f in found}, {"agy"})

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

    def test_format_falls_to_codex(self):
        calls = Calls(agy=("ok", "no json here"), codex=("ok", '{"findings": []}'), claude=("ok", OK))
        found, _, _ = self.judge(calls)
        self.assertEqual(found, [])
        self.assertEqual(calls.seen, ["agy", "codex"])

    def test_prompt_has_rules_and_numbered_file(self):
        p = hc.build_prompt("pkg/a.py", SMALL, self.rules)
        self.assertIn("R1: 공개 경로", p)
        self.assertIn("    1| def ok(x):", p)


class PreflightTests(Base):
    def check(self, *texts):
        return quiet(hc.preflight, self.paths, texts)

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
        self.assertIn("확인 2", got["summary"])
        self.assertNotIn("ask", got)

        self.write("pkg/a.py", SMALL + "# 바뀜\n")
        self.commit("내용 변경")
        self.assertEqual(self.check(target)["need_check"], ["pkg/a.py"])
        (self.twin / hc.RULES_FILE).write_text(RULES.replace("파일로 넘긴다", "파일로만"), encoding="utf-8")
        self.assertEqual(self.check(target)["need_check"], ["pkg/a.py", "pkg/gone.py"])

    def test_duplicate_finding_says_as_of_check(self):
        self.write("pkg/a.py", dup_block("one"))
        self.write("pkg/b.py", dup_block("two"))
        self.commit("중복")
        calls = Calls(agy=("ok", OK), codex=("ok", OK), claude=("ok", OK))
        quiet(hc.run, self.paths, only=("pkg/a.py", "pkg/b.py"), callers=calls.callers())
        self.assertIn("검사 당시 기준", self.check("pkg/a.py")["note"])

    def test_nothing_to_ask(self):
        self.assertIsNone(self.check("reports/", "", "pkg/new.py", "docs/x.py"))
        (self.twin / hc.RULES_FILE).unlink()
        self.assertIsNone(self.check("pkg/a.py"))


class SuspectsTests(Base):
    def list(self):
        return quiet(hc.suspects, self.paths)

    def test_list_marks_stale_and_drops_deleted(self):
        self.assertEqual(self.list()["files"], [])
        self.assertFalse(self.paths.diagnostic_db.exists())
        self.write("pkg/a.py", branchy(20))
        self.write("pkg/b.py", SMALL)
        self.commit("복잡")
        calls = Calls(agy=("ok", OK), codex=("ok", OK), claude=("ok", OK))
        quiet(hc.run, self.paths, only=("pkg/a.py", "pkg/b.py", "pkg/gone.py"), callers=calls.callers())
        seen = list(calls.seen)
        got = self.list()
        self.assertEqual([(f["path"], f["stale"]) for f in got["files"]],
                         [("pkg/a.py", False), ("pkg/b.py", False), ("pkg/gone.py", False)])
        verdicts = [f["verdict"] for f in got["files"][0]["findings"]]
        self.assertEqual((verdicts[0], set(verdicts[1:])), (hc.CONFIRMED, {hc.SUSPECTED}))

        self.write("pkg/b.py", SMALL + "# 바뀜\n")
        (self.repo / "pkg/gone.py").unlink()
        self.commit("변경·삭제")
        self.assertEqual([(f["path"], f["stale"]) for f in self.list()["files"]],
                         [("pkg/a.py", False), ("pkg/b.py", True)])
        (self.twin / hc.RULES_FILE).write_text(RULES.replace("파일로 넘긴다", "파일로만"), encoding="utf-8")
        self.assertTrue(all(f["stale"] for f in self.list()["files"]))
        self.assertEqual(calls.seen, seen)


class CarryTests(Base):
    """재검사에서 빠진 「확인」의 유지 (`#1108`)."""
    OLD = '{"findings": [{"rule": "R1", "line": 2, "evidence": "return  x + 1", "reason": "문제"}]}'
    NONE = '{"findings": []}'

    def scan(self, out):
        calls = Calls(agy=("ok", out), codex=("ok", out), claude=("ok", out))
        quiet(hc.run, self.paths, only=("pkg/a.py",), callers=calls.callers())

    def confirmed(self):
        pre = quiet(hc.preflight, self.paths, ["pkg/a.py"])
        sus = quiet(hc.suspects, self.paths)
        a, b = ([f["rule"] for x in got["files"] for f in x["findings"] if f["verdict"] == hc.CONFIRMED]
                for got in (pre, sus))
        self.assertEqual(a, b)
        return a

    def test_kept_until_code_is_fixed(self):
        self.scan(self.OLD)
        self.assertEqual(self.confirmed(), ["R1"])
        self.scan(self.OLD.replace('"R1"', '""'))          # 같은 문제를 규칙 없이 다시 지적
        self.assertEqual(self.confirmed(), ["R1"])
        self.scan(self.NONE)
        self.assertEqual(self.confirmed(), ["R1"])
        self.scan(self.OLD)                                # 다시 지적해도 한 건
        self.assertEqual(self.confirmed(), ["R1"])

        self.write("pkg/a.py", "# 다른 부분\n" + SMALL)
        self.commit("다른 부분")
        pre = quiet(hc.preflight, self.paths, ["pkg/a.py"])
        self.assertEqual((pre["need_check"], pre["files"][0]["stale"]), (["pkg/a.py"], True))
        self.assertEqual(self.confirmed(), ["R1"])
        self.scan(self.NONE)
        self.assertEqual(self.confirmed(), ["R1"])

        self.write("pkg/a.py", SMALL.replace("x + 1", "x + 2"))
        self.commit("고침")
        self.assertEqual(self.confirmed(), [])

    def dismiss(self, fid, reason="의도한 동작이다", answer="이건 오판이야"):
        return quiet(hc.dismiss, self.paths, fid, reason, answer)

    def test_dismissed_until_code_changes(self):
        self.scan(self.OLD)
        fid = quiet(hc.suspects, self.paths)["files"][0]["findings"][0]["id"]
        for args in ((fid, " "), (fid, "이유", "")):
            with self.assertRaises(ValueError):
                self.dismiss(*args)
        with self.assertRaises(hc.HealthError):
            self.dismiss("없는id")
        self.assertEqual(self.confirmed(), ["R1"])

        self.assertEqual(self.dismiss(fid)["path"], "pkg/a.py")
        self.assertEqual(self.confirmed(), [])
        for again in (self.OLD, self.OLD.replace('"R1"', '""')):       # 같은 규칙 · 규칙 없는 재지적
            self.scan(again)
            self.assertEqual(quiet(hc.suspects, self.paths)["files"], [])
        self.scan(self.OLD.replace('"R1"', '"R2"'))                    # 다른 규칙은 새 지적이다
        self.assertEqual(self.confirmed(), ["R2"])

        self.write("pkg/a.py", "# 다른 부분\n" + SMALL)
        self.commit("다른 부분")
        self.scan(self.OLD)
        self.assertEqual(self.confirmed(), ["R2"])
        self.write("pkg/a.py", SMALL.replace("x + 1", "x + 2"))
        self.commit("코드 변경")
        self.scan(self.OLD.replace("x + 1", "x + 2"))
        self.assertEqual(self.confirmed(), ["R1"])

    def test_rule_change_needs_recheck(self):
        self.scan(self.OLD)
        self.scan(self.NONE)
        (self.twin / hc.RULES_FILE).write_text(RULES.replace("파일로 넘긴다", "파일로만"), encoding="utf-8")
        self.assertEqual(self.confirmed(), [])
        self.assertEqual(quiet(hc.preflight, self.paths, ["pkg/a.py"])["need_check"], ["pkg/a.py"])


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
        self.assertIn("확인 1", out)
        self.assertIn("[health] 실행", err)
        rules = hc.load_rules(self.twin / hc.RULES_FILE)
        got = store.lookup(self.paths, c1, rules.version(), ["pkg/a.py"])
        self.assertEqual(got["status"], "applicable")
        kinds = {f["kind"] for f in got["results"]["pkg/a.py"]["findings"]}
        self.assertEqual(kinds, {"metric", "drift"})
        after = {n: hashlib.sha256((self.twin / n).read_bytes()).hexdigest() for n in before}
        self.assertEqual(before, after)

    def test_partial_and_resend(self):
        self.write("pkg/a.py", SMALL + "# x\n")
        self.write("pkg/bad.py", "def broken(:\n")
        c1 = self.commit("c1")
        res = quiet(hc.run, self.paths, base=self.c0, llm=False, run_id="r1")
        self.assertEqual(res.status, "partial")
        self.assertIn("pkg/bad.py", res.failed)
        self.assertTrue(res.recorded)
        again = store.Attempt("r1", c1, res.rule_version, 1, "partial", checked=res.checked,
                              failed=res.failed, excluded=res.scope.excluded, base_revision=self.c0)
        self.assertFalse(store.record(self.paths, again))
        rules = hc.load_rules(self.twin / hc.RULES_FILE)
        self.assertEqual(store.lookup(self.paths, c1, rules.version(llm=False),
                                      ["pkg/a.py", "pkg/bad.py"])["status"], "partial")

    def test_all_failed(self):
        calls = Calls(agy=("fail", "boom"), codex=("fail", "boom"), claude=("ok", OK))
        res = quiet(hc.run, self.paths, only=("pkg/a.py",), callers=calls.callers())
        self.assertEqual(res.status, "failed")
        self.assertNotIn("claude", calls.seen)

    def test_bounded_scope_counts_fallback_and_checkpoints(self):
        scope = hc.resolve_scope(self.paths, only=("pkg",))
        rules = hc.load_rules(self.twin / hc.RULES_FILE)
        calls = Calls(agy=("fail", "boom"), codex=("ok", OK), claude=("ok", OK))
        result = quiet(hc.run_scope, self.paths, scope, rules, run_id="weekly",
                       callers=calls.callers(), budget=hc.CallBudget(2, float("inf")))
        self.assertEqual(calls.seen, ["agy", "codex"])
        self.assertEqual(list(result.checked), ["pkg/a.py"])
        self.assertEqual(result.deferred, {"pkg/gone.py": hc.CALL_LIMIT})
        self.assertEqual(result.failed, {})
        self.assertEqual(list(store.history(self.paths, "weekly")[0]["checked"]), ["pkg/a.py"])

        timed_out = quiet(hc.run_scope, self.paths, scope, rules, run_id="late",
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


if __name__ == "__main__":
    unittest.main()
