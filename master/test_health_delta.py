"""health_delta 검사 — 임시 트윈·실제 git·실제 SQLite, LLM 은 부르면 실패 (`#1138`)."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from master import health_check as hc
from master import health_marks as hmk
from master import health_delta as hd
from master import test_health_check as th

CLASS_FILE = "class Foo:\n    def a(self):\n        return 1\n\n    def b(self):\n        return 2\n\n\ndef outside():\n    return 3\n"


def no_llm(*a, **kw):
    raise AssertionError("구조 증감은 모델을 부르면 안 된다")


class DeltaBase(th.Base):
    def delta(self, base, end=None, planned=()):
        with patch.object(hc, "judge", no_llm), patch.object(hc, "default_callers", no_llm):
            return hd.structure_delta(self.paths, self.repo, base, end or self.git("rev-parse", "HEAD"),
                                      planned=planned)


class NewVersusExistingTests(DeltaBase):
    def test_existing_only_is_counted_not_new(self):
        """① 기존 위반만 남은 변경 — 신규 0 · 기존 N."""
        self.write("pkg/a.py", th.branchy(50))
        self.write("pkg/x.py", th.dup_block("one"))
        self.write("pkg/y.py", th.dup_block("two"))
        base = self.commit("기존 위반")
        self.write("pkg/a.py", th.branchy(50) + "# 주석만\n")
        self.write("pkg/x.py", th.dup_block("one") + "# 주석만\n")
        self.commit("주석만")
        got = self.delta(base)
        self.assertEqual(got["new"], [])
        self.assertEqual(got["existing"], 2)
        self.assertEqual((got["files"], got["accepted"], got["skipped"]), (2, [], {}))
        self.assertIn("신규 0 · 기존 위반 2 · 확정 H 변경 0", hd.summary(got))

    def test_value_change_of_same_violation_is_existing(self):
        self.write("pkg/a.py", th.branchy(50))
        base = self.commit("기존")
        self.write("pkg/a.py", th.branchy(55))
        self.commit("더 커짐")
        got = self.delta(base)
        self.assertEqual((got["new"], got["existing"]), ([], 1))

    def test_new_threshold_and_new_duplicate(self):
        """② 신규 초과·신규 중복 — 신규에 파일:줄·지표로 잡힌다."""
        base = self.c0
        self.write("pkg/b.py", th.branchy(50))
        self.write("pkg/a.py", th.dup_block("one"))
        self.write("pkg/c.py", th.dup_block("two"))
        self.commit("신규 위반")
        got = self.delta(base)
        seen = sorted((f["path"], f["metric"]) for f in got["new"])
        self.assertEqual(seen, [("pkg/a.py", "duplicate_block"), ("pkg/b.py", "function_complexity"),
                                ("pkg/c.py", "duplicate_block")])
        self.assertEqual(got["existing"], 0)
        dup = next(f for f in got["new"] if f["path"] == "pkg/a.py")
        self.assertIn("pkg/c.py:", dup["detail"])
        self.assertEqual(dup["line"], 2)
        text = hd.render(got)
        self.assertIn("- 신규 pkg/b.py:1 function_complexity 51", text)

    def test_copy_of_unchanged_file_is_new_duplicate(self):
        """중복은 저장소 전체 기준 — 바뀌지 않은 파일을 베낀 것도 신규다."""
        self.write("pkg/x.py", th.dup_block("one"))
        base = self.commit("원본")
        self.write("pkg/a.py", th.dup_block("copy"))
        self.commit("복사")
        got = self.delta(base)
        self.assertEqual([(f["path"], f["metric"]) for f in got["new"]], [("pkg/a.py", "duplicate_block")])

    def test_out_of_scope_and_parse_failure(self):
        base = self.c0
        self.write("docs/x.py", th.branchy(50))
        self.write("pkg/test_a.py", th.branchy(50))
        self.assertEqual(self.delta(base, self.commit("경계 밖"))["files"], 0)
        self.write("pkg/bad.py", "def broken(:\n")
        got = self.delta(base, self.commit("깨짐"))
        self.assertIn("pkg/bad.py", got["skipped"])
        self.assertIn("측정 못 함 pkg/bad.py", hd.render(got))

    def test_fixed_syntax_error_is_measured(self):
        """`#1260` R870-2 — base 가 깨져 있던 파일을 고친 변경은 end 를 그대로 잰다."""
        self.write("pkg/a.py", "def broken(:\n")
        base = self.commit("깨짐")
        self.write("pkg/a.py", th.branchy(50))
        got = self.delta(base, self.commit("고침"))
        self.assertEqual(got["skipped"], {})
        self.assertEqual([(f["path"], f["metric"]) for f in got["new"]], [("pkg/a.py", "function_complexity")])

    def test_nul_byte_file_is_skipped_not_raised(self):
        """`#1260` R870-2 — NUL 이 든 파일은 ValueError 대신 「측정 못 함」이다."""
        base = self.c0
        self.write("pkg/a.py", "x = 1\n\x00\n")
        got = self.delta(base, self.commit("NUL"))
        self.assertIn("pkg/a.py", got["skipped"])
        self.assertIn("파싱 실패", got["skipped"]["pkg/a.py"])

    def test_numbered_names_are_different_violations(self):
        """`#1260` R870-3 — 이름 속 숫자는 남긴다: step1 이 있던 파일에 새 step2 는 신규다."""
        self.write("pkg/a.py", th.branchy(50).replace("def many", "def step1"))
        base = self.commit("step1")
        self.write("pkg/a.py", th.branchy(50).replace("def many", "def step1") + "\n\n"
                   + th.branchy(50).replace("def many", "def step2"))
        got = self.delta(base, self.commit("step2"))
        self.assertEqual([f["detail"] for f in got["new"]], ["함수 step2 분기 복잡도 51"])
        self.assertEqual(got["existing"], 1)

    def test_more_of_the_same_violation_counts_the_extra_as_new(self):
        """`#1260` R870-3 — 같은 키 위반이 1 → 2 로 늘면 늘어난 1 건이 신규다."""
        self.write("pkg/a.py", th.branchy(50))
        base = self.commit("하나")
        self.write("pkg/a.py", th.branchy(50) + "\n\n" + th.branchy(50))
        got = self.delta(base, self.commit("둘"))
        self.assertEqual((len(got["new"]), got["existing"]), (1, 1))

    def test_new_duplicate_right_after_existing_one_is_reported(self):
        """`#1260` R870-1 — 기존 중복 창이 신규 중복 창을 억제하지 않는다(종류마다 따로 접는다)."""
        x = [f"value_x_{i} = compute_something_long(alpha, beta, gamma, {i})\n" for i in range(8)]
        y = [f"value_y_{i} = compute_something_long(alpha, beta, gamma, {i})\n" for i in range(8)]
        self.write("pkg/a.py", "pass\n")
        self.write("pkg/x.py", "".join(x))
        self.write("pkg/y.py", "".join(x))
        base = self.commit("기존 중복")
        self.write("pkg/a.py", "".join(x + y))
        self.write("pkg/d.py", "".join(x[4:] + y))
        got = self.delta(base, self.commit("이어 붙임"))
        self.assertEqual([f["line"] for f in got["new"] if f["path"] == "pkg/a.py"], [5])
        self.assertEqual(got["existing"], 1)

    def test_many_new_are_folded(self):
        base = self.c0
        for i in range(hd.SHOW + 2):
            self.write(f"pkg/m{i:02}.py", th.branchy(50))
        got = self.delta(base, self.commit("많음"))
        self.assertEqual(len(got["new"]), hd.SHOW + 2)
        self.assertIn(f"- 신규 2건 더", hd.render(got))


class AcceptedZoneTests(DeltaBase):
    scan = th.SuspectsTests.scan
    list = th.SuspectsTests.list

    def setUp(self):
        super().setUp()
        self.write("pkg/k.py", CLASS_FILE)
        self.write("pkg/w.py", th.SMALL)
        self.base_rev = self.commit("클래스")
        self.scan("pkg/k.py", th.unit(0.2), th.unit(0.8, name="Foo", reason="Foo 가 여러 일을 섞는다"))
        self.scan("pkg/w.py", th.unit(0.8))
        labels = {(f["path"], x["unit"]): x["label"] for f in self.list()["files"] for x in f["findings"]}
        self.foo, self.whole = labels[("pkg/k.py", "Foo")], labels[("pkg/w.py", "")]
        for label in (self.foo, self.whole):
            self.assertTrue(th.quiet(hmk.set_state, self.paths, label, "accepted", note="확정", by="사용자")["ok"])

    def test_change_inside_class_names_h_and_plan(self):
        """③ 확정 H 구역 변경 — H 번호 · 계획 포함/밖."""
        self.write("pkg/k.py", CLASS_FILE.replace("return 2", "return 22"))
        self.commit("클래스 안")
        out = self.delta(self.base_rev)
        self.assertEqual([(a["label"], a["unit"], a["planned"], a["where"]) for a in out["accepted"]],
                         [(self.foo, "Foo", False, "k.py:6")])
        self.assertIn("계획 밖", hd.render(out))
        self.assertIn("확정 H 변경 1(계획 밖 1)", hd.summary(out))
        planned = self.delta(self.base_rev, planned=["./pkg/k.py"])
        self.assertTrue(planned["accepted"][0]["planned"])
        self.assertIn("계획 포함", hd.render(planned))

    def test_decorator_change_is_inside_class(self):
        """`#1260` R870-4 — 클래스 구역은 데코레이터 줄부터다."""
        self.write("pkg/k.py", "@dataclass\n" + CLASS_FILE)
        self.commit("데코레이터")
        out = self.delta(self.base_rev)
        self.assertEqual([(a["label"], a["where"]) for a in out["accepted"]], [(self.foo, "k.py:1")])

    def test_change_outside_class_is_not_a_hit(self):
        self.write("pkg/k.py", CLASS_FILE.replace("return 3", "return 33"))
        self.commit("클래스 밖")
        self.assertEqual(self.delta(self.base_rev)["accepted"], [])

    def test_whole_file_unit_and_deletion(self):
        self.write("pkg/w.py", th.SMALL + "# 바뀜\n")
        self.commit("파일 전체")
        got = self.delta(self.base_rev)["accepted"]
        self.assertEqual([(a["label"], a["unit"], a["where"]) for a in got], [(self.whole, "파일 전체", "파일 변경")])
        (self.repo / "pkg/k.py").unlink()
        self.commit("삭제")
        where = {a["path"]: a["where"] for a in self.delta(self.base_rev)["accepted"]}
        self.assertEqual(where["pkg/k.py"], "파일 삭제")

    def test_only_accepted_counts_and_state_is_untouched(self):
        th.quiet(hmk.set_state, self.paths, self.foo, "dismissed", note="오판", by="사용자")
        before = hc.store.marks(self.paths)
        self.write("pkg/k.py", CLASS_FILE.replace("return 2", "return 22"))
        self.commit("클래스 안")
        self.assertEqual(self.delta(self.base_rev)["accepted"], [])
        self.assertEqual(hc.store.marks(self.paths), before)


class ReportTests(DeltaBase):
    """`#1258` — 흐름용 진입점: 이름으로 트윈을 찾고, 실패는 생략 한 줄로 바꾼다."""

    def test_report_resolves_by_project_name(self):
        seen = []

        def resolve(name):
            seen.append(name)
            return self.paths
        self.write("pkg/b.py", th.branchy(50))
        end = self.commit("신규")
        with patch.object(hc, "judge", no_llm), patch.object(hc, "default_callers", no_llm):
            got = hd.report("AX", self.repo, self.c0, end, planned=["pkg/b.py"], resolve=resolve)
        self.assertEqual(seen, ["AX"])
        self.assertTrue(got["ok"])
        self.assertIn("신규 1", got["summary"])
        self.assertTrue(got["text"].startswith(got["summary"]))
        self.assertEqual(got["delta"]["new"][0]["path"], "pkg/b.py")

    def test_report_failures_are_one_line(self):
        def boom(name):
            raise RuntimeError("등록되지 않은 프로젝트다")
        got = hd.report("Nope", self.repo, self.c0, self.c0, resolve=boom)
        self.assertEqual((got["ok"], got["text"]), (False, "구조 증감 생략 — RuntimeError: 등록되지 않은 프로젝트다"))

        def multiline(name):
            raise RuntimeError("git 실패:\n  둘째 줄\r\n셋째   줄")
        got = hd.report("AX", self.repo, self.c0, self.c0, resolve=multiline)
        self.assertEqual(got["summary"], "구조 증감 생략 — RuntimeError: git 실패: 둘째 줄 셋째 줄")   # #1260 R873-1
        got = hd.report("", self.repo, self.c0, self.c0, resolve=lambda n: self.paths)
        self.assertEqual(got["text"], "구조 증감 생략 — ValueError: 프로젝트를 모른다")
        got = hd.report("AX", self.repo, self.c0, "없는리비전", resolve=lambda n: self.paths)
        self.assertFalse(got["ok"])
        self.assertTrue(got["text"].startswith("구조 증감 생략 — HealthError"), got["text"])


class FilesDeltaTests(DeltaBase):
    """`#1259` — push 되지 않은 본문 묶음을 미러의 base 위 임시 저장소에서 잰다."""

    def files_delta(self, base, files, planned=()):
        with patch.object(hc, "judge", no_llm), patch.object(hc, "default_callers", no_llm):
            return hd.files_delta(self.paths, base, files, planned=planned)

    def mirror_state(self):
        refs = self.git("for-each-ref", "--format=%(refname) %(objectname)")
        return refs, self.git("count-objects", "-v")

    def test_new_existing_and_delete_without_touching_mirror(self):
        self.write("pkg/a.py", th.branchy(50))
        base = self.commit("기존 위반")
        before = self.mirror_state()
        got = self.files_delta(base, {"pkg/b.py": th.branchy(50), "pkg/a.py": th.branchy(50) + "# 주석\n",
                                      "./pkg/gone.py": None})
        self.assertEqual([(f["path"], f["metric"]) for f in got["new"]], [("pkg/b.py", "function_complexity")])
        self.assertEqual((got["existing"], got["files"]), (1, 3))
        self.assertEqual(self.mirror_state(), before)
        self.assertEqual(self.git("rev-parse", "HEAD"), base)

    def test_mode_lookup_is_literal_pathspec_1303(self):
        # R874-2·R877-4 — 경로의 glob 메타문자를 패턴으로 읽지 않는다(a[1].py 가 a1.py 의 모드를 빌리지 않는다)
        calls = []
        real = hd._plumb

        def spy(repo, *args, **kw):
            calls.append(args)
            return real(repo, *args, **kw)
        with patch.object(hd, "_plumb", spy):
            self.files_delta(self.c0, {"pkg/a[1].py": "x = 1\n"})
        looked = [a for a in calls if a[:2] == ("ls-files", "-s")]
        self.assertEqual([a[-1] for a in looked], [":(literal)pkg/a[1].py"], looked)

    def test_base_missing_and_bad_paths(self):
        with self.assertRaisesRegex(hc.HealthError, "미러에 없다"):
            self.files_delta("0" * 40, {"pkg/a.py": "x = 1\n"})
        # `#1294` R874-1 — index-info 줄 입력을 깨는 값·하위 .git·부분 없는 경로도 거절한다
        for bad in ("../x.py", "/etc/x.py", ".git/config", "pkg/.git/config", ".", "./",
                    "pkg/a\nb.py", "pkg/a\rb.py", "pkg/a\x00b.py", '"pkg/a.py'):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "상대 경로"):
                self.files_delta(self.c0, {bad: "x = 1\n"})
        for good, want in (("pkg/a.py", "pkg/a.py"), ("./pkg/a.py", "pkg/a.py"), ("pkg\\b.py", "pkg/b.py")):
            self.assertEqual(hd._clean_path(good), want)


class FilesAcceptedTests(AcceptedZoneTests):
    """`#1259` — 본문 묶음으로도 확정 H 계획 포함/밖이 갈린다."""

    def test_files_hit_accepted_class(self):
        files = {"pkg/k.py": CLASS_FILE.replace("return 2", "return 22")}
        with patch.object(hc, "judge", no_llm), patch.object(hc, "default_callers", no_llm):
            off = hd.files_delta(self.paths, self.base_rev, files)
            on = hd.files_delta(self.paths, self.base_rev, files, planned=["pkg/k.py"])
        self.assertEqual([(a["label"], a["planned"], a["where"]) for a in off["accepted"]], [(self.foo, False, "k.py:6")])
        self.assertTrue(on["accepted"][0]["planned"])

    test_change_inside_class_names_h_and_plan = None
    test_change_outside_class_is_not_a_hit = None
    test_whole_file_unit_and_deletion = None
    test_only_accepted_counts_and_state_is_untouched = None


class NoChangeTests(DeltaBase):
    def test_same_revision(self):
        got = self.delta(self.c0, self.c0)
        self.assertEqual((got["files"], got["new"], got["existing"]), (0, [], 0))


if __name__ == "__main__":
    unittest.main()
