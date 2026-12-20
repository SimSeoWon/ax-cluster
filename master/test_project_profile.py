"""프로젝트 프로필 — **사람만 아는 것**을 받아 적립하고, 없으면 등재를 거절한다 (`#650`).

검증하는 것:

    ① 두 부류를 안 섞는다 — `measure()`(A) 의 값은 **저장되지 않는다**
    ② 필수 칸 판정 — 빈 프로필은 `missing` 이 전부이고, `game` 이면 `genre` 도 필수다
    ③ 🔴 **집행** — `blockers` 가 비지 않으면 `register_work` 가 **거절**한다
    ④ `blockers` ≠ `missing` — `engine_decided: false` 는 기록된 답이지만 등재는 막힌다
    ⑤ 검증은 fail-closed — 모르는 칸·모르는 용도·한 단어 서술은 **거절**한다
    ⑥ 부분 저장을 허용한다 (받은 것을 버리면 사람이 같은 말을 두 번 한다)
    ⑦ `{PROJECT_LINE}` 이음매 — 프로필이 비면 「비어 있다」고 말하고, 차면 그 문장이 들어간다
    ⑧ 🔴 **온보딩 판정기가 이 단계를 본다** — 선언(`spec.SERVER_STEPS`)과 판정기가 같이 있다
    ⑫ 성격·영역(`#1348`) — 선택 칸 검증 · 경로 첫 일치 · 위협 모델 상속(area→project→undeclared)

`.venv/bin/python master/test_project_profile.py`
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO))
# [중요] 테스트가 스스로 환경을 세운다 — `test_client_bundle.py` 와 같은 이유다.
os.environ.setdefault("AX_PROJECTS_ROOT", str(_REPO))

from master.client import spec                                       # noqa: E402
from master.projects import onboard, profile as PF                   # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, got: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}" + (f" — {got}" if got else ""))


class _Tmp:
    """프로필 적립처를 임시 디렉토리로 돌린다 — **저장소의 진짜 정본을 건드리지 않는다.**"""

    def __init__(self, tmp: Path):
        self.tmp, self._orig = tmp, PF.profile_dir

    def __enter__(self):
        PF.profile_dir = lambda: self.tmp
        return self

    def __exit__(self, *a):
        PF.profile_dir = self._orig


def test_two_kinds_are_not_mixed(tmp):
    print("\n① 측정(A)은 결정(B) 자리에 적립되지 않는다")
    with _Tmp(tmp):
        m = PF.measure("NS")
        check("measure 는 소스 트리를 잰다 (EngineAssociation)", "engine_association" in m, str(m)[:120])
        check("[중요] 측정값은 저장되지 않는다 — 프로필은 비어 있다", PF.load("NS") == {}, str(PF.load("NS")))
        check("  그래서 측정만으로는 `missing` 이 줄지 않는다", set(PF.REQUIRED) <= set(PF.missing("NS")))


def test_required_fields(tmp):
    print("\n② 필수 칸 · `game` 이면 장르도 필수")
    with _Tmp(tmp):
        check("빈 프로필은 필수 칸 전부가 미수집", set(PF.missing("NS")) == set(PF.REQUIRED))
        PF.save("NS", kind="unreal", engine_decided=True, engine="Unreal Engine", engine_version="5.8",
                language="C++", purpose="game", overview="이 프로젝트는 " + "가" * 50)
        check("[중요] purpose=game 이면 genre 가 남는다", PF.missing("NS") == ["genre"], str(PF.missing("NS")))
        PF.save("NS", genre="액션")
        check("  genre 를 채우면 미수집이 없다", PF.missing("NS") == [], str(PF.missing("NS")))


def test_blockers_are_not_missing(tmp):
    print("\n④ `blockers` 는 `missing` 과 다르다")
    with _Tmp(tmp):
        PF.save("NS", kind="unreal", engine_decided=False, engine="미정", engine_version="미정",
                language="C++", purpose="rnd", overview="엔진을 아직 고르는 중인 " + "탐색" * 20)
        check("[중요] 답을 다 받았으므로 미수집은 없다", PF.missing("NS") == [], str(PF.missing("NS")))
        check("🔴 그래도 등재는 막힌다 (engine_decided=false)",
              any("확정" in b for b in PF.blockers("NS")), str(PF.blockers("NS")))


def test_validation_is_fail_closed(tmp):
    print("\n⑤ 검증은 fail-closed — 조용히 무시하지 않는다")
    with _Tmp(tmp):
        for name, kw in (("모르는 칸", {"engin": "x"}),
                         ("모르는 용도", {"purpose": "mmo"}),
                         ("한 단어 서술", {"overview": "게임"}),
                         ("engine_decided 가 문자열", {"engine_decided": "yes"})):
            try:
                PF.save("NS", **kw)
                check(f"{name} 은 거절된다", False, "예외가 안 났다")
            except ValueError:
                check(f"{name} 은 거절된다", True)


def test_partial_save(tmp):
    print("\n⑥ 부분 저장을 허용한다")
    with _Tmp(tmp):
        PF.save("NS", engine="Unreal Engine")
        got = PF.save("NS", language="C++")
        check("먼저 준 값이 남아 있다", PF.load("NS").get("engine") == "Unreal Engine")
        check("[중요] 미완은 미완이라고 계속 말한다", got["missing"], str(got["missing"]))


def test_project_line_seam(tmp):
    print("\n⑦ `{PROJECT_LINE}` 이음매")
    with _Tmp(tmp):
        empty = PF.project_line("NS")
        check("[중요] 비면 「비어 있다」고 말하고 지어내지 않는다", "비어 있다" in empty, empty[:80])
        check("  채우는 길을 가리킨다", "set_project_profile" in empty)
        PF.save("NS", kind="unreal", engine_decided=True, engine="Unreal Engine", engine_version="5.8",
                language="C++ 중심", purpose="game", genre="소울라이크",
                overview="근접 전투의 방어 판정을 " + "다루는 " * 12)
        line = PF.project_line("NS")
        check("차면 사람이 준 문장이 들어간다", "소울라이크" in line and "방어 판정" in line, line[:120])
        check("[주의] 엔진·버전도 사람의 답에서 온다", "Unreal Engine 5.8" in line, line[:80])


def test_onboarding_sees_it(tmp):
    print("\n⑧ 🔴 선언과 판정기가 같이 있다")
    keys = [s.key for s in spec.SERVER_STEPS]
    check("[중요] 단계가 선언돼 있다", "profile" in keys, str(keys))
    check("  `conventions` 보다 앞이다 (그 단계가 놓는 본문을 이 값이 채운다)",
          keys.index("profile") < keys.index("conventions"), str(keys))
    check("[중요] 판정기가 붙어 있다 — 선언만 있으면 영원히 「미확인」이다",
          "profile" in onboard.PROBES)


def test_register_refuses(tmp):
    print("\n③ 🔴 집행 — 프로필이 없으면 등재를 거절한다")
    from master.work.register import RegisterError, register_work

    class _Paths:
        name = "NS"

    with _Tmp(tmp):
        try:
            register_work("제목", [object()], paths=_Paths(), target_repo="x")
            check("등재가 거절된다", False, "예외가 안 났다")
        except RegisterError as e:
            check("등재가 거절된다", True)
            check("  사유에 미수집 칸이 실린다", "프로필" in str(e), str(e)[:140])
            check("[중요] 추측 금지를 명시한다", "추측" in str(e), str(e)[-160:])
        PF.save("NS", kind="unreal", engine_decided=True, engine="Unreal Engine", engine_version="5.8",
                language="C++", purpose="tool", overview="사내 툴이다 " + "설명 " * 20)
        check("  프로필이 차면 이 게이트는 통과한다 (다음 검증으로 넘어간다)",
              PF.blockers("NS") == [], str(PF.blockers("NS")))


def test_index_only_kind(tmp):
    print("\n⑨ 🔴 `kind` — index_only 는 색인까지만 (`#693`)")
    with _Tmp(tmp):
        check("kind 가 없으면 미수집에 kind 가 있다", "kind" in PF.missing("K"), str(PF.missing("K")))
        check("  kind 가 없으면 kind_of 는 빈 값 (unreal 로 읽지 않는다)", PF.kind_of("K") == "")
        try:
            PF.save("K", kind="python")
            check("모르는 kind 는 거절한다", False, "예외가 안 났다")
        except ValueError as e:
            check("모르는 kind 는 거절한다", "kind" in str(e), str(e))
        PF.save("K", kind="index_only", language="Python · C++ 서브모듈", purpose="tool",
                overview="텍스트로 애니메이션 모션을 만드는 WebUI 래퍼다 " + "설명 " * 10)
        check("[중요] index_only 는 엔진 세 칸을 요구하지 않는다", PF.missing("K") == [],
              str(PF.missing("K")))
        check("🔴 그래도 등재는 막힌다 (분산 작업 없음)",
              any("index_only" in b for b in PF.blockers("K")), str(PF.blockers("K")))
        check("  is_index_only", PF.is_index_only("K"))
        check("  project_line 이 엔진을 지어내지 않는다",
              "색인 전용" in PF.project_line("K") and "None" not in PF.project_line("K"),
              PF.project_line("K")[:120])
        PF.save("U", kind="unreal", language="C++", purpose="tool",
                overview="엔진 칸을 아직 안 채운 언리얼 프로젝트 " + "설명 " * 10)
        check("unreal 은 엔진 세 칸이 여전히 필수",
              set(PF.ENGINE_FIELDS) <= set(PF.missing("U")), str(PF.missing("U")))


def test_code_kind(tmp):
    print("\n⑩ 🔴 `kind: code` — UE 가 아닌 소스에 분산 작업 (`#695`)")
    from master.work.register import RegisterError, TaskSpec, improve_work, register_work

    class _Paths:
        name = "C"

    ov = "텍스트로 애니메이션 모션을 만드는 WebUI 래퍼다 " + "설명 " * 10
    with _Tmp(tmp):
        PF.save("C", kind="code", language="Python WebUI", purpose="tool", overview=ov)
        check("code 는 엔진 칸을 안 묻고 work_exts · 테스트 두 칸을 묻는다 (`#695` P6)",
              PF.missing("C") == ["work_exts", "test_start_dir", "test_pattern"], str(PF.missing("C")))
        check("  work_exts 가 없으면 등재가 막힌다 (미수집)",
              any("work_exts" in b for b in PF.blockers("C")), str(PF.blockers("C")))
        for bad in (".cpp", ["cpp"], [".rs"], []):
            try:
                PF.save("C", work_exts=bad if isinstance(bad, list) else [bad])
                check(f"[중요] 게이트가 모르는 확장자는 저장 거절 {bad!r}", False, "예외가 안 났다")
            except ValueError as e:
                check(f"[중요] 게이트가 모르는 확장자는 저장 거절 {bad!r}", "work_exts" in str(e), str(e))
        PF.save("C", work_exts=[".PY"])
        check("  저장은 소문자로 맞춘다", PF.work_exts("C") == (".py",), str(PF.work_exts("C")))
        check("  테스트 칸이 비면 여전히 막힌다 (⑦ 이 무엇을 돌릴지 모른다)",
              any("test_start_dir" in b for b in PF.blockers("C")), str(PF.blockers("C")))
        PF.save("C", test_start_dir="webui/tests", test_pattern="*_test.py")
        check("🔴 code 는 등재를 막지 않는다", PF.blockers("C") == [], str(PF.blockers("C")))
        check("  is_index_only 는 False (분산 작업을 받는다)", not PF.is_index_only("C"))
        check("  is_non_unreal 은 True (UE 가 아니다)", PF.is_non_unreal("C"))
        PF.save("K", kind="index_only", language="x", purpose="tool", overview=ov)
        check("  index_only 도 is_non_unreal", PF.is_non_unreal("K"))
        PF.save("U", kind="unreal", engine_decided=True, engine="UE", engine_version="5.8",
                language="C++", purpose="tool", overview=ov)
        check("  unreal 은 is_non_unreal 이 아니다", not PF.is_non_unreal("U"))
        check("  모르는 kind 도 is_non_unreal 이 아니다 (종전 동작)", not PF.is_non_unreal("없음"))
        check("project_line 이 받는 확장자를 말한다",
              "UE 가 아닌" in PF.project_line("C") and ".py" in PF.project_line("C"),
              PF.project_line("C")[:120])

        check("target_violations — .py 만이면 통과", PF.target_violations("C", ["webui/a.py", ""]) == [])
        v = PF.target_violations("C", ["webui/a.py", "src/b.cpp", "src/b.hpp"])
        check("🔴 target_violations — .py 밖은 이름을 실어 거절",
              len(v) == 1 and "src/b.cpp" in v[0] and "src/b.hpp" in v[0], str(v))
        check("  unreal 은 확장자 게이트가 없다 (종전 그대로)",
              PF.target_violations("U", ["Source/A.cpp"]) == [])

        ok_spec = TaskSpec(stem="a", target_files=["webui/a.py"])
        bad_spec = TaskSpec(stem="b", target_file="src/b.cpp", header_file="src/b.hpp")
        try:
            register_work("제목", [ok_spec, bad_spec], paths=_Paths(), target_repo="x")
            check("🔴 등록 — .py 밖 조각이 섞이면 거절", False, "예외가 안 났다")
        except RegisterError as e:
            check("🔴 등록 — .py 밖 조각이 섞이면 거절", "src/b.cpp" in str(e), str(e)[:160])
        try:
            improve_work("w1", [bad_spec], round=2, paths=_Paths())
            check("🔴 개선요청도 같은 게이트를 탄다", False, "예외가 안 났다")
        except RegisterError as e:
            check("🔴 개선요청도 같은 게이트를 탄다", "kind: code" in str(e), str(e)[:160])
        # `.py` 만이면 이 게이트는 통과하고 다음 단계로 넘어간다 — 다음 단계의 거절은 이 게이트가 아니다
        try:
            register_work("제목", [ok_spec], paths=_Paths(), target_repo="x",
                          make_skeleton=lambda *a, **k: (_ for _ in ()).throw(RuntimeError("다음 단계")))
        except RegisterError as e:
            check("  .py 만이면 확장자 게이트는 통과한다", "kind: code" not in str(e), str(e)[:160])
        except Exception:                                            # noqa: BLE001
            check("  .py 만이면 확장자 게이트는 통과한다", True)
        else:
            check("  .py 만이면 확장자 게이트는 통과한다", True)


def test_unreal_py_and_submodules(tmp):
    print("\n⑪ 🔴 `#771` A0 — unreal 의 `.py` 거절 · 서브모듈 게이트 (사용자 결정 2026-10-09)")
    import contextlib
    import io
    from types import SimpleNamespace

    from master.context_search.paths import SourceScope
    from master.work import register as R
    from master.work.register import RegisterError, TaskSpec, improve_work, register_work

    ov = "텍스트로 애니메이션 모션을 만드는 언리얼 플러그인이다 " + "설명 " * 10
    with _Tmp(tmp):
        PF.save("U", kind="unreal", engine_decided=True, engine="UE", engine_version="5.8",
                language="C++", purpose="tool", overview=ov)
        v = PF.target_violations("U", ["Source/A.cpp", "Plugins/X/webui/app.py", "Tools/b.PY"])
        check("🔴 unreal — `.py` 는 이름을 실어 거절 (`#771` A 보류)",
              len(v) == 1 and "kind: unreal" in v[0] and "Plugins/X/webui/app.py" in v[0]
              and "Tools/b.PY" in v[0] and "Source/A.cpp" not in v[0], str(v))
        check("  unreal — .h/.cpp/.cs 는 종전 그대로 받는다",
              PF.target_violations("U", ["Source/A.h", "Source/A.cpp", "Source/A.Build.cs", ""]) == [])

        repo = tmp / "repo"
        repo.mkdir()
        (repo / ".gitmodules").write_text(
            '[submodule "vendor/kimodo.cpp"]\n\tpath = vendor/kimodo.cpp\n'
            "\turl = https://example.invalid/k.git\n", encoding="utf-8")
        P = SimpleNamespace(name="U", repo=repo, scope=SourceScope(submodules=("cfg/sub",)))
        sms, note = R._submodule_paths(P)
        check("config ∪ .gitmodules 를 합친다", set(sms) == {"cfg/sub", "vendor/kimodo.cpp"} and not note,
              f"{sms} {note!r}")
        sv = R.submodule_violations
        check("  config 선언 서브모듈 안은 거절", len(sv(["cfg/sub/a.cpp"], sms)) == 1)
        check("  .gitmodules 선언 서브모듈 안은 거절", len(sv(["vendor/kimodo.cpp/src/m.cpp"], sms)) == 1)
        check("  서브모듈 경로 그 자체도 거절", len(sv(["vendor/kimodo.cpp"], sms)) == 1)
        check("  🔴 이름만 닮은 형제는 통과 (성분 단위 비교)",
              sv(["vendor/kimodo.cpp2/x.cpp", "vendor/kimodo.cppx", "cfg/subway.h"], sms) == [])
        b = sv(["vendor\\kimodo.cpp\\src\\m.cpp", "./cfg/sub/b.h"], sms)
        check("  `\\` 구분자·앞의 `./` 를 맞춰 비교한다",
              len(b) == 2 and "서브모듈 `vendor/kimodo.cpp`" in b[0] and "`#771` B 보류" in b[0], str(b))

        spec_sub = TaskSpec(stem="s", target_file="vendor/kimodo.cpp/src/m.cpp")
        spec_ok = TaskSpec(stem="a", target_file="Source/A.cpp")
        err = io.StringIO()
        try:
            with contextlib.redirect_stderr(err):
                register_work("제목", [spec_ok, spec_sub], paths=P, target_repo="x",
                              profile_blockers=lambda n: [])
            check("🔴 등록 — 서브모듈 안 조각은 거절", False, "예외가 안 났다")
        except RegisterError as e:
            check("🔴 등록 — 서브모듈 안 조각은 거절", "서브모듈 `vendor/kimodo.cpp`" in str(e), str(e)[:160])
        check("  [kind] 줄에 서브모듈 거절 수가 찍힌다",
              "· 거절 0 · 서브모듈 거절 1" in err.getvalue(), err.getvalue()[:200])
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                improve_work("w1", [spec_sub], round=2, paths=P)
            check("🔴 개선요청도 서브모듈 게이트를 탄다", False, "예외가 안 났다")
        except RegisterError as e:
            check("🔴 개선요청도 서브모듈 게이트를 탄다", "서브모듈" in str(e), str(e)[:160])
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                improve_work("w1", [TaskSpec(stem="p", target_file="Tools/t.py")], round=2, paths=P)
            check("🔴 개선요청도 unreal `.py` 를 거절한다", False, "예외가 안 났다")
        except RegisterError as e:
            check("🔴 개선요청도 unreal `.py` 를 거절한다", "kind: unreal" in str(e), str(e)[:160])
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                register_work("제목", [spec_sub], paths=P, target_repo="x",
                              profile_blockers=lambda n: [], target_check=lambda n, f: [])
            check("  target_check 주입은 확장자 판정만 바꾼다 — 서브모듈 판정은 남는다", False, "예외 없음")
        except RegisterError as e:
            check("  target_check 주입은 확장자 판정만 바꾼다 — 서브모듈 판정은 남는다",
                  "서브모듈" in str(e), str(e)[:160])

        # 못 읽는 `.gitmodules` — 죽지 않고 config 만 적용, 메모를 남긴다
        repo2 = tmp / "repo2"
        (repo2 / ".gitmodules").mkdir(parents=True)
        P2 = SimpleNamespace(name="U", repo=repo2, scope=SourceScope(submodules=("cfg/sub",)))
        sms2, note2 = R._submodule_paths(P2)
        check("못 읽는 .gitmodules → config 만 · 메모", sms2 == ("cfg/sub",) and "못 읽음" in note2,
              f"{sms2} {note2!r}")
        err = io.StringIO()
        try:
            with contextlib.redirect_stderr(err):
                improve_work("w1", [TaskSpec(stem="c", target_file="cfg/sub/x.cpp")], round=2, paths=P2)
            check("  못 읽어도 config 서브모듈은 거절", False, "예외가 안 났다")
        except RegisterError as e:
            check("  못 읽어도 config 서브모듈은 거절", "cfg/sub" in str(e), str(e)[:160])
        check("  [kind] 줄에 못 읽은 사실이 찍힌다", ".gitmodules 못 읽음" in err.getvalue(),
              err.getvalue()[:200])
        P3 = SimpleNamespace(name="U", repo=tmp / "없음", scope=SourceScope())
        check(".gitmodules 가 없으면 서브모듈 0", R._submodule_paths(P3) == ((), ""))


def test_character_and_areas(tmp):
    print("\n⑫ 성격·영역(`#1348`) — 선택 칸 · fail-closed · 첫 일치 · 상속")
    with _Tmp(tmp):
        PF.save("C", character={"audience": "internal_team"})
        PF.save("C", character={"threat_model": "accidental_misuse"})
        check("character 는 부분 저장을 합친다",
              PF.load("C").get("character") == {"audience": "internal_team",
                                                "threat_model": "accidental_misuse"},
              str(PF.load("C").get("character")))
        PF.save("C", areas=[{"paths": ["master/hooks/*"], "role": "guard",
                             "threat_model": "adversarial", "note": "가드"},
                            {"paths": ["master/*"], "role": "core"}])
        a = PF.area_of("C", "master/hooks/pre_tool_guard.py")
        check("첫 일치 영역의 위협 모델(area)",
              (a["role"], a["threat_model"], a["source"]) == ("guard", "adversarial", "area"), str(a))
        b = PF.area_of("C", "./master/queue.py")
        check("영역에 위협 모델이 없으면 프로젝트 값을 물려받는다(project)",
              (b["role"], b["threat_model"], b["source"]) == ("core", "accidental_misuse", "project"),
              str(b))
        c = PF.area_of("C", "docs/x.md")
        check("영역 밖 경로는 영역 없음 · 프로젝트 값",
              (c["area"], c["source"]) == (None, "project"), str(c))
        d = PF.area_of("D", "master/queue.py")
        check("둘 다 없으면 undeclared",
              (d["threat_model"], d["source"]) == (None, "undeclared"), str(d))
        PF.save("C", areas=[{"paths": ["docs/*"], "role": "tool"}])
        check("areas 는 통째로 교체된다", len(PF.load("C")["areas"]) == 1, str(PF.load("C")["areas"]))
        for name, kw in (("모르는 audience", {"character": {"audience": "public"}}),
                         ("모르는 threat_model", {"character": {"threat_model": "none"}}),
                         ("character 모르는 키", {"character": {"owner": "x"}}),
                         ("모르는 role", {"areas": [{"paths": ["a/*"], "role": "misc"}]}),
                         ("빈 paths", {"areas": [{"paths": [], "role": "core"}]}),
                         ("area 모르는 키", {"areas": [{"paths": ["a/*"], "role": "core", "x": 1}]}),
                         ("area 위협 모델 밖 값", {"areas": [{"paths": ["a/*"], "role": "core",
                                                           "threat_model": "y"}]})):
            try:
                PF.save("C", **kw)
                check(f"{name} 은 거절된다", False, "예외가 안 났다")
            except ValueError:
                check(f"{name} 은 거절된다", True)
        check("선택 칸이라 missing 에 오르지 않는다",
              not {"character", "areas"} & set(PF.missing("C")), str(PF.missing("C")))


def main() -> int:
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        for fn in (test_two_kinds_are_not_mixed, test_required_fields,
                   test_blockers_are_not_missing, test_validation_is_fail_closed,
                   test_partial_save, test_project_line_seam,
                   test_onboarding_sees_it, test_register_refuses,
                   test_index_only_kind, test_code_kind,
                   test_unreal_py_and_submodules, test_character_and_areas):
            sub = Path(d) / fn.__name__
            sub.mkdir()
            fn(sub)
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_project_profile: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
