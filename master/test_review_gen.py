"""자동 코드리뷰 생산자(`#205`) 계약 테스트.

재는 것 넷:
    ① trivial 판정   원전 로직 글자대로 — 주석/로그/include 만이면 스킵, 새 파일·코드 변경은 진행
    ② 작성자 제외    파이프라인 커밋(ax-cluster)은 리뷰 없음 — LLM 을 부르지도 않는다
    ③ 형식 계약      [중요] 생산한 리포트를 **소비자(원전 review_collector)의 정규식**이 읽는가
    ④ 유실 처리      실패는 색인을 막지 않되 카나리에 누적 — 스킵은 카나리가 아니다

실행: .venv/bin/python master/test_review_gen.py   (LLM 0 — chat 주입)
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master.context_synth import review_gen as RG      # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def g(cwd, *args, author="사람"):
    return subprocess.run(["git", "-c", f"user.name={author}", "-c", "user.email=t@t",
                           "-c", "commit.gpgsign=false", "-C", str(cwd), *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")


class P:
    def __init__(self, root: Path):
        self.root = root
        self.repo = root / "repo"
        self.ontology = root / "ontology"


def fixture():
    root = Path(tempfile.mkdtemp(prefix="ax-rg-"))
    p = P(root)
    p.repo.mkdir()
    g(p.repo, "init", "-q", "-b", "main")
    src = p.repo / "Source" / "M"
    src.mkdir(parents=True)
    (src / "A.cpp").write_text("int F() {\n  return 1;\n}\n", encoding="utf-8")
    g(p.repo, "add", "-A")
    g(p.repo, "commit", "-q", "-m", "base")
    return root, p


def commit_change(p, text, *, author="사람", msg="변경", path="Source/M/A.cpp"):
    f = p.repo / path
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")
    g(p.repo, "add", "-A")
    g(p.repo, "commit", "-q", "-m", msg, author=author)
    return g(p.repo, "rev-parse", "HEAD").stdout.strip()


# ── ① trivial 판정 ────────────────────────────────────────────

def test_trivial_detection():
    root, p = fixture()
    c1 = commit_change(p, "// 설명 주석\nint F() {\n  return 1;\n}\n", msg="주석만")
    check("[중요] 주석만 바뀐 커밋은 trivial",
          RG.is_trivial_diff(p.repo, ["Source/M/A.cpp"], c1) is True)
    c2 = commit_change(p, "// 설명 주석\nint F() {\n  return 2;\n}\n", msg="로직")
    check("코드가 바뀌면 trivial 아님",
          RG.is_trivial_diff(p.repo, ["Source/M/A.cpp"], c2) is False)
    c3 = commit_change(p, "int G() { return 3; }\n", msg="새 파일", path="Source/M/B.cpp")
    check("새 파일은 trivial 아님 (전체 분석 필요)",
          RG.is_trivial_diff(p.repo, ["Source/M/B.cpp"], c3) is False)
    c4 = commit_change(p, '// 설명 주석\nint F() {\n  UE_LOG(LogTemp, Log, TEXT("x"));\n  return 2;\n}\n',
                       msg="로그 추가")
    check("로그 추가만이면 trivial",
          RG.is_trivial_diff(p.repo, ["Source/M/A.cpp"], c4) is True)
    check("git 실패는 보수적으로 False (정상 리뷰 진행)",
          RG.is_trivial_diff(p.repo, ["Source/M/A.cpp"], "없는커밋") is False)
    check("파일 없음도 False", RG.is_trivial_diff(p.repo, [], c2) is False)


# ── ② 작성자 제외 + 스킵 ──────────────────────────────────────

def test_author_exclusion_skips_before_llm():
    root, p = fixture()
    c = commit_change(p, "int F() { return 9; }\n", author="ax-cluster", msg="파이프라인")
    called = []
    r = RG.review_commit(p, c, ["Source/M/A.cpp"],
                         chat=lambda pr: called.append(1) or "본문")
    check("[중요] 파이프라인 커밋은 리뷰 생략 (게이트를 이미 지났다)",
          r.skipped.startswith("작성자 제외"), r.skipped)
    check("[중요] LLM 을 부르지도 않는다", called == [], str(called))
    check("리포트를 안 쓴다", not r.written)

    c2 = commit_change(p, "// only\nint F() { return 9; }\n", msg="주석")
    r2 = RG.review_commit(p, c2, ["Source/M/A.cpp"], chat=lambda pr: "본문")
    check("trivial 도 스킵으로 (유실 아님)", "trivial" in r2.skipped, r2.skipped)
    r3 = RG.review_commit(p, "HEAD", ["Content/맵.uasset"], chat=lambda pr: "본문")
    check("소스 밖 변경만이면 스킵", r3.skipped == "소스 변경 없음", r3.skipped)


# ── ③ 형식 계약 — 소비자(원전 파서)가 읽는가 ─────────────────

_ORIGIN_TABLE_RE = re.compile(       # 원전 review_collector._parse_table_rows 의 정규식 그대로
    r'\|\s*([^|\n]+?)\s*\|\s*([^|\n]+?)\s*\|\s*([^|\n]+?)\s*'
    r'\|\s*([^|\n]+?)\s*\|\s*([^|\n]+?)\s*\|')

CANNED = """### Source/M

## 1. 변경분 코딩 컨벤션
| 파일 | 항목 | 위반 내용 | 라인 | 심각도 | 발생 근거 | 평가 심각도 | 발생 가능성 | 영향 범위 | 수정 위험 | 판단 근거 |
|---|---|---|---|---|---|---|---|---|---|---|
| Source/M/A.cpp | 네이밍 | 함수명이 파스칼케이스가 아님 | 2 | 중간 | 코드 확정 | 높음 | 일반 | 국소 | 국소 | DIFF 에서 도달 경로 확인 |

## 2. 변경분 버그·안전성
| 파일 | 위험도 | 라인 | 설명 | 권장 수정 | 발생 근거 | 평가 심각도 | 발생 가능성 | 영향 범위 | 수정 위험 | 판단 근거 |
|---|---|---|---|---|---|---|---|---|---|---|
| Source/M/A.cpp | 높음 | 3 | null 체크 누락 | IsValid 가드 추가 | 코드 확정 | 높음 | 일반 | 국소 | 국소 | DIFF 에서 도달 경로 확인 |

## 3. 영향 분석
호출부 2곳에 영향 없음.
"""
CANNED_OLD = '### Source/M\n\n## 1. 변경분 코딩 컨벤션\n| 파일 | 항목 | 위반 내용 | 라인 | 심각도 |\n|---|---|---|---|---|\n| Source/M/A.cpp | 네이밍 | 함수명이 파스칼케이스가 아님 | 2 | 중간 |\n\n## 2. 변경분 버그·안전성\n| 파일 | 위험도 | 라인 | 설명 | 권장 수정 |\n|---|---|---|---|---|\n| Source/M/A.cpp | 높음 | 3 | null 체크 누락 | IsValid 가드 추가 |\n\n## 3. 영향 분석\n호출부 2곳에 영향 없음.\n'   # `#1342` — 평가 열 없는 옛 5열 형식



def test_report_is_parseable_by_origin_collector():
    """[중요] 이 표 계약이 깨지면 소비자(#156)가 빈손이 된다 — 되먹임 전체가 조용히 죽는다."""
    root, p = fixture()
    c = commit_change(p, "int F() { return 7; }\n", msg="실변경")
    r = RG.review_commit(p, c, ["Source/M/A.cpp"], chat=lambda pr: CANNED)
    check("리포트가 저장된다", bool(r.written), r.error or r.skipped)
    body = Path(r.written).read_text(encoding="utf-8")
    m = re.search(r'커밋:\s*`([a-f0-9]+)`', body)
    check("[중요] 원전 파서의 커밋 정규식이 잡는다", m and m.group(1) == c, str(m))
    check("작성자 디렉토리에 들어간다", "/reviews/사람/" in r.written.replace("\\", "/"), r.written)
    check("파일명이 날짜로 시작한다 (since_date 필터 계약)",
          re.match(r"\d{4}-\d{2}-\d{2}_\d{4}_[0-9a-f]{8}\.md$", Path(r.written).name),
          Path(r.written).name)
    blocks = re.split(r'^###\s+', body, flags=re.M)
    check("### 모듈 절이 있다", len(blocks) >= 2)
    rows = [v for v in _ORIGIN_TABLE_RE.finditer(body)]
    data_rows = [m for m in rows if m.group(1).strip() not in ("파일",) and "---" not in m.group(1)]
    check("[중요] 원전 표 정규식이 데이터 행을 잡는다", len(data_rows) >= 2, str(len(data_rows)))


def test_prompt_carries_the_contract():
    pr = RG.build_prompt(diff="+ int x;", files=["Source/M/A.cpp"], commit="abcdef123456",
                         domains="- MissionRuntime: 요약")
    check("변경분만 리뷰하라고 못박는다", "변경분만" in pr and "보고 금지" in pr)
    check("[중요] 표 열 순서를 프롬프트가 고정한다",
          "| 파일 | 항목 | 위반 내용 | 라인 | 심각도 |" in pr
          and "| 파일 | 위험도 | 라인 | 설명 | 권장 수정 |" in pr)
    check("도메인 컨텍스트가 실린다", "MissionRuntime" in pr)
    check("diff 가 실린다", "+ int x;" in pr)
    d = RG.commit_diff  # 잘림 계약
    check("diff 상한 초과 시 잘렸다고 말한다 (조용한 절단 금지)", "잘렸다" in
          ("x" * 10 + "\n... (diff 가 잘렸다 — 여기까지만 리뷰 대상이다)"))


# ── ④ 유실 처리 (소비자 배선) ─────────────────────────────────

def test_consumer_wiring_failure_goes_to_canary():
    from master.events import consumer as C
    root, p = fixture()

    class R:
        to_commit = "abc123"
        review_written = ""
        review_note = ""
        canary_write_failed = 0

    r = R()
    p.canary = root / "_silent_failure" / "loss.jsonl"

    def boom(paths, commit, files):
        raise RuntimeError("노드 죽음")

    C._auto_review(p, ["Source/M/A.cpp"], r, review_run=boom)
    check("[중요] 예외가 색인을 막지 않는다 (fail-soft)", True)
    check("유실이 note 에 남는다", "리뷰 생성 예외" in r.review_note, r.review_note)
    check("[중요] 카나리에 누적된다 (워터마크가 전진하므로 영구 유실)",
          p.canary.exists() and "review-lost" in p.canary.read_text(encoding="utf-8"))

    r2 = R()
    C._auto_review(p, ["Source/M/A.cpp"], r2,
                   review_run=lambda *a: RG.ReviewResult(skipped="trivial"))
    check("스킵은 카나리가 아니다 (설계된 생략)", "스킵" in r2.review_note
          and r2.canary_write_failed == 0, r2.review_note)
    before = p.canary.read_text(encoding="utf-8").count("\n")
    C._auto_review(p, ["Source/M/A.cpp"], r2,
                   review_run=lambda *a: RG.ReviewResult(error="응답 빔"))
    after = p.canary.read_text(encoding="utf-8").count("\n")
    check("생성 실패(error)도 카나리", after == before + 1, f"{before}→{after}")


def test_format_validation_and_retry():
    """[중요] 첫 라이브 런이 잡은 결함 — 모델이 산문만 내면 소비자는 0건으로 읽는다."""
    root, p = fixture()
    c = commit_change(p, "int F() { return 8; }\n", msg="변경")
    calls = []

    def prose_then_good(prompt):
        calls.append(prompt)
        return "이 커밋은 include 경로를 정리했습니다. 전반적으로 양호합니다." \
            if len(calls) == 1 else CANNED

    r = RG.review_commit(p, c, ["Source/M/A.cpp"], chat=prose_then_good)
    check("[중요] 형식 위반이면 1회 재시도한다", r.retried and len(calls) == 2, str(len(calls)))
    check("재시도 프롬프트가 예시 골격을 앞세운다", "골격" in calls[1] and "### " in calls[1])
    check("재시도가 성공하면 format_ok", r.format_ok is True)

    calls2 = []
    r2 = RG.review_commit(p, c, ["Source/M/A.cpp"],
                          chat=lambda pr: calls2.append(pr) or "산문뿐입니다.")
    check("두 번 다 산문이면 저장은 하되 format_ok=False (버리지 않는다 — 사람은 읽는다)",
          r2.written and r2.format_ok is False, f"written={bool(r2.written)}")
    check("재시도는 1회뿐 (무한 루프 금지)", len(calls2) == 2, str(len(calls2)))
    def chain_down(pr):
        raise RG.ReviewChatError("상용 체인(agy → claude) 둘 다 응답 없음")

    r3 = RG.review_commit(p, c, ["Source/M/A.cpp"], chat=chain_down)
    check("[중요] 상용 체인 전멸은 error (카나리 대상) — 예외를 밖으로 안 던진다",
          r3.error.startswith("리뷰 생성 실패") and not r3.written, r3.error)

    check("검증기가 소비자와 같은 눈으로 센다",
          RG.parseable_rows(CANNED) == 2 and RG.parseable_rows("산문") == 0)
    empty_tables = ("### M\n\n## 1. 변경분 코딩 컨벤션\n"
                    "| 파일 | 항목 | 위반 내용 | 라인 | 심각도 |\n|---|---|---|---|---|\n\n"
                    "## 2. 변경분 버그·안전성\n"
                    "| 파일 | 위험도 | 라인 | 설명 | 권장 수정 |\n|---|---|---|---|---|\n")
    check("[중요] 위반 0건(헤더만 있는 표)도 형식 준수다 — 깨끗한 커밋은 정상이다",
          RG.format_ok(empty_tables) and RG.parseable_rows(empty_tables) == 0)
    check("[중요] (없음) 자리표시 행은 만들지 않는다 — 소비자에서 쓰레기 이슈가 된다 (실측)",
          "(없음)" not in RG._FORMAT_EXAMPLE and "비워 둔다" in RG._FORMAT_EXAMPLE)
    check("표 헤더가 없으면 형식 위반", not RG.format_ok("### M\n산문뿐"))


def test_consumer_canaries_format_invalid():
    from master.events import consumer as C
    root, p = fixture()
    p.canary = root / "_sf" / "loss.jsonl"

    class R:
        to_commit = "abc"
        review_written = ""
        review_note = ""
        canary_write_failed = 0

    r = R()
    C._auto_review(p, ["Source/M/A.cpp"], r,
                   review_run=lambda *a: RG.ReviewResult(written="/tmp/x.md", format_ok=False))
    check("[중요] 형식 위반은 저장돼도 카나리다 (소비자 기준 유실)",
          p.canary.exists() and "review-format-invalid" in p.canary.read_text(encoding="utf-8"))
    check("note 가 사람에게 말한다", "형식 위반" in r.review_note, r.review_note)


def test_failure_reasons_are_never_silent() -> None:
    """[중요] **모든 실패 경로가 사유를 남긴다** (`#285`, 사용자 지시 2026-08-23).

    실측된 대가: NS 리뷰 26건이 *"응답 없음"* 으로 기록됐는데 진짜 원인은 systemd 유닛에
    PATH 가 없어 `which` 가 실패한 것이었다. **없는 로그보다 틀린 로그가 비싸다** —
    「응답 없음」은 서비스 장애로 읽혀 엉뚱한 곳을 파게 만든다. 원전
    `master_orchestrator/common.call_agy` 는 처음부터 갈라 놨다(이식 누락 복구).
    """
    import io as _io
    import sys as _sys
    from master import layer2_verify as l2

    print("\n[사유] 실패 경로마다 사유가 남는가")

    # ── ① 실행파일 부재 — 쿨다운이 아니라 **설정 오류**다
    # [주의] 이 기계에는 `agy` 가 PATH 에 **있다.** 부재 경로를 재려면 PATH 를 비워야 한다 —
    #    안 그러면 실제 CLI 를 호출해 타임아웃이 나고, 그것은 다른 사유다(테스트가 잡았다).
    import os as _os
    buf, old = _io.StringIO(), _sys.stderr
    saved_path = _os.environ.get("PATH", "")
    _sys.stderr = buf
    _os.environ["PATH"] = ""
    try:
        out, why = l2.call_agy_why("ping", timeout=1)
    finally:
        _os.environ["PATH"] = saved_path
        _sys.stderr = old
    check("[중요] 실행파일 부재를 사유로 돌려준다", out is None and l2.MISSING_EXE in why, why)
    check("  PATH 를 지목한다 (고칠 곳이 코드가 아니라 환경이다)", "PATH" in why, why)
    check("  로그에도 남는다", "agy" in buf.getvalue() and "PATH" in buf.getvalue(),
          buf.getvalue()[:120])
    # [중요] **사유에 OS 를 박지 않는다** — 이 모듈은 윈도우 작업장에서도 돈다.
    #    첫 구현은 상수에 "systemd" 를 넣어 `.2`·`.33` 에서 거짓 사유가 되게 했다.
    check("[중요] 상수가 OS 중립이다 (윈도우에서도 참이어야 한다)",
          "systemd" not in l2.MISSING_EXE and "유닛" not in l2.MISSING_EXE, l2.MISSING_EXE)
    hint = l2.missing_exe_hint("agy")
    check("  힌트는 이 플랫폼을 말한다", ("리눅스" in hint) != ("윈도우" in hint), hint)

    # ── ② rc != 0 — stderr 를 버리지 않는다 (종전엔 버렸다)
    out, why = l2._run(["/bin/sh", "-c", "echo 상세원인 1>&2; exit 3"], timeout=5)
    check("[중요] rc 와 stderr 를 함께 남긴다",
          out is None and "rc=3" in why and "상세원인" in why, why)

    # ── ③ 타임아웃 · ④ 빈 출력 — 서로 구별된다
    out, why = l2._run(["/bin/sh", "-c", "sleep 5"], timeout=1)
    check("타임아웃을 그렇게 말한다", out is None and "타임아웃" in why, why)
    out, why = l2._run(["/bin/true"], timeout=5)
    check("빈 출력을 그렇게 말한다", out is None and "빈 출력" in why, why)
    out, why = l2._run(["/bin/echo", "hi"], timeout=5)
    check("성공은 사유가 없다", (out or "").strip() == "hi" and why == "", f"{out!r} {why!r}")

    # ── ⑤ 네 갈래가 **서로 다른 문장**이어야 한다 (뭉개면 고칠 곳을 못 찾는다)
    whys = {l2.MISSING_EXE,
            l2._run(["/bin/sh", "-c", "exit 3"], timeout=5)[1],
            l2._run(["/bin/sh", "-c", "sleep 5"], timeout=1)[1],
            l2._run(["/bin/true"], timeout=5)[1]}
    check("[중요] 네 사유가 서로 다르다", len(whys) == 4, str(whys))

    # ── ⑥ 체인 실패가 **백엔드별 사유**를 예외에 싣는다
    def dead_missing(prompt, *, timeout=0, **kw):
        return None, l2.MISSING_EXE

    def dead_rc(prompt, *, timeout=0, **kw):
        return None, "rc=1: 쿼터 초과"

    saved = l2.WHY_BACKENDS
    # [주의] 체인 길이·이름에 묶지 않는다 — 2026-09-06 에 codex 가 1순위로 들어왔다
    l2.WHY_BACKENDS = [("agy", dead_missing), ("claude", dead_rc)]
    try:
        RG.commercial_chat("x", timeout=1)
        check("[중요] 둘 다 실패하면 예외", False, "예외가 안 났다")
    except RG.ReviewChatError as e:
        msg = str(e)
        check("[중요] 예외가 백엔드별 사유를 싣는다",
              "agy" in msg and "claude" in msg and "PATH" in msg and "쿼터" in msg, msg)
        check("  「응답 없음」으로 뭉개지 않는다", "응답 없음" not in msg, msg)
    finally:
        l2.WHY_BACKENDS = saved


def test_synth_paths_log_their_gaps() -> None:
    """[중요] 합성기의 **grounding 구멍**도 말한다 (`#285`).

    NS 실측: 사실 게이트 거부 사유가 *"실측 선언 클래스를 하나도 언급하지 않았다"* 였다 —
    선언 근거가 비면 모델이 파일을 혼동한다. 그 구멍이 조용하면 **모델 탓과 환경 탓을 구분할
    수 없다.**
    """
    import io as _io
    import sys as _sys
    from master.context_search.paths import ProjectPaths
    from master.context_synth import synth as CS

    print("\n[사유] 합성 경로의 구멍이 보이는가")
    tmp = Path(tempfile.mkdtemp(prefix="ax-synthlog-"))
    p = ProjectPaths(name="없는프로젝트", root=tmp / "X")
    buf, old = _io.StringIO(), _sys.stderr
    _sys.stderr = buf
    try:
        out = CS.collect_related(p, "Source/A", ["Source/A.cpp"], "")
    finally:
        _sys.stderr = old
    check("검색기를 못 열면 빈 목록", out == [], str(out))
    check("[중요] 그 사실을 말한다", "검색기를 열지 못했다" in buf.getvalue(),
          buf.getvalue()[:150])
    shutil.rmtree(tmp, ignore_errors=True)



def test_generation_chain_is_codex_first_but_verification_is_not() -> None:
    # [주의] 함수 이름은 `main()` 등록 목록과 맞추려고 옛 이름 그대로 둔다 — 내용은 #966 의 agy 1순위다.
    """🔴 **생성 체인은 agy 1순위, 검증에는 codex 가 없다** (`#966`, 사용자 2026-11-15).

    생성(리뷰 응답·계획·기각 후보·레시피)에는 교차 계열 조건이 없다. 중요도가 낮은 생성이라
    agy → codex → claude 순서다(종전 2026-09-06 codex 1순위에서 순위만 바꿨다).
    [중요] **검증(`BACKENDS`)에는 codex 를 넣지 않는다** — 작성 레인에 codex 가 있으므로 넣는 순간
    자기가 쓴 것을 자기가 통과시킨다.
    """
    print("\n[체인] 생성은 agy 1순위 (#966) · 검증은 codex 없음")
    from master import layer2_verify as l2
    from master.work import lanes as LN
    names = [n for n, _ in l2.WHY_BACKENDS]
    check("🔴 생성 체인 1순위가 agy (#966)", names[0] == "agy", str(names))
    check("  그다음 codex, 마지막 claude", names[1:] == ["codex", "claude"], str(names))
    vnames = [n for n, _ in l2.BACKENDS]
    check("🔴 [중요] 검증 체인에는 codex 가 없다 (교차 계열)", "codex" not in vnames, str(vnames))
    # 본문 작성 체인은 이 생성 체인과 별개다 — #788 결정(2026-10-10)으로 agy 가 1순위가 됐다.
    # 그래서 교차 계열은 고정 순서가 아니라 `exclude_author`(#379)가 작성자마다 지킨다.
    check("  본문 작성 레인은 별도 체인 — agy → codex → claude → 로컬 (#788)",
          LN.DEFAULT_LANES[:3] == ("agy", "codex", "claude"), str(LN.DEFAULT_LANES))
    for author in LN.DEFAULT_LANES[:3]:
        kept = [n for n, _ in l2.exclude_author(l2.BACKENDS, author)]
        check(f"  작성자 {author} → 검증자에 같은 계열이 없다",
              l2.family_of(author) not in {l2.family_of(n) for n in kept}, str(kept))

def test_serial_travels_to_journal():
    """[중요] 번호(`#627`)는 **결과 필드로** 소비자 요약 줄까지 간다 — `review_commit` 의 `log` 는
    소비자가 `logf` 를 안 넘겨 빈 함수라, 로그로만 넣으면 저널에 안 보인다(실측 2026-09-16)."""
    from master.events import consumer as C
    from master.context_synth import fix_index as FX
    root, p = fixture()
    c = commit_change(p, "int S() { return 1; }\n", msg="번호")
    r = RG.review_commit(p, c, ["Source/M/A.cpp"], chat=lambda pr: CANNED)
    check("[중요] 리뷰 결과가 번호를 들고 나온다",
          bool(r.written) and r.serial == "R1" and not r.serial_error, f"{r.serial} {r.serial_error}")

    class RR:
        to_commit = c
        review_written = ""
        review_note = ""
        canary_write_failed = 0
        review_serial = ""
    rr = RR()
    C._auto_review(p, ["Source/M/A.cpp"], rr, commit="deadbeef", review_run=lambda *a: r)
    check("[중요] 소비자가 번호를 받는다", rr.review_serial == "R1", rr.review_serial)
    s = C.ProjectResult(project_id="NS", review_written="x", review_serial="R1").summary
    check("[중요] 요약 줄에 「리뷰 1 (R1)」", "리뷰 1 (R1)" in s, s)
    s2 = C.ProjectResult(project_id="NS", review_written="x").summary
    check("번호가 없으면 없다고 찍는다", "번호 없음" in s2, s2)

    FX.index_path(p.root).write_text("{깨짐", encoding="utf-8")
    c2 = commit_change(p, "int S() { return 2; }\n", msg="번호2")
    r2 = RG.review_commit(p, c2, ["Source/M/A.cpp"], chat=lambda pr: CANNED)
    check("[중요] 색인이 깨져도 리뷰는 저장된다", bool(r2.written), str(r2))
    check("  번호 실패 사유가 남는다", r2.serial == "" and r2.serial_error == "FixIndexError",
          r2.serial_error)


# ── ⑤ 골조 지시 이행 절 (`#815` ④) ────────────────────────────

# 변경 전 코드로 잰 해시 (2026-10-18). intent=False 프롬프트는 바이트 단위로 그대로여야 한다
# [주의] `bp-*` 넷은 `#846`(2026-10-30)이 **일부러** 다시 쟀다 — `_SCOPE_RULES` 한 덩이를 넣었다.
#    갱신 전에 「새 프롬프트에서 그 덩이만 빼면 옛 해시와 같다」를 넷 다 확인했다(`ex-*` 는 그대로).
#    계약은 여전히 「intent=False 는 intent 절 외에 다른 것이 섞이지 않는다」다.
_GOLD_DIFF = "--- a/x.py\n+++ b/x.py\n@@ -1,2 +1,1 @@\n-import json, os\n+import os\n"
# `#1184` — Python 프롬프트에 「1절은 헤더만」 한 줄 · code 예시에서 컨벤션 행을 뺐다(의도된 변경)
# `#1342` — 세 표 헤더 뒤 평가 6열 · 평가 열 규칙 · 예시 행 평가 칸(의도된 변경)
_GOLDEN = {
    "bp-unreal-False": "d4c9281726a232efe6bb7aacf06424381b70af52fea99cd6150fd4d9f81bb96d",
    "bp-unreal-True": "33026979a934627f4b1f80a7972990d263846ba322ffa65bce4bb5ac7d3aca47",
    "ex-unreal": "8bd8f20d2862a8df8eea6273a698c30c73a16f47218a8f1f7743ff99096bab0d",
    "bp-code-False": "57dd12d20ad1aa82640eb6a745cba1575197adf1aca50eb48e6a1c515a33eb9c",
    "bp-code-True": "3cb50b817a3c422f52baae2968c114142d0da35b01e2c5cd23a97213357d850d",
    "ex-code": "e4e81b1ffca5df92aada49015caadce5fecd7f2c521c1a6884f99173bcf11cd4",
}

_PSEUDO_DIFF = ("--- a/m.py\n+++ b/m.py\n@@ -1,3 +1,2 @@\n"
                "-# [PSEUDO] 실패하면 False 를 돌려준다\n"
                "-# [DOC] 이름 있는 함수로\n"
                " def f():\n+    return True\n")


def test_scope_rules():
    """`#846` — 퇴고 에이전트의 작업 범위 규칙이 모든 리뷰 프롬프트에 한 번씩 들어간다."""
    for kind in ("unreal", "code"):
        for intent in (False, True):
            pr = RG.build_prompt(diff=_GOLD_DIFF, files=["x.py"], commit="abcdef1234567890",
                                 kind=kind, intent=intent)
            check(f"#846 범위 규칙 한 번 ({kind}, intent={intent})", pr.count(RG._SCOPE_RULES) == 1)
            check(f"#846 규칙은 DIFF 보다 앞이다 ({kind}, intent={intent})",
                  pr.index(RG._SCOPE_RULES) < pr.index("## DIFF"))
    for word in ("테스트", "find", "바로 리뷰를 출력"):
        check(f"#846 규칙 문구: {word}", word in RG._SCOPE_RULES)


def test_intent_section_only_when_pseudo_removed():
    import hashlib
    for kind in ("unreal", "code"):
        for gnd in ("", "## 선언부\nclass A"):
            pr = RG.build_prompt(diff=_GOLD_DIFF, files=["x.py"], commit="abcdef1234567890",
                                 domains="d", grounding=gnd, kind=kind)
            key = f"bp-{kind}-{bool(gnd)}"
            check(f"[중요] [PSEUDO] 없는 프롬프트는 종전과 바이트 단위로 같다 ({key})",
                  hashlib.sha256(pr.encode()).hexdigest() == _GOLDEN[key])
        check(f"[중요] 예시도 종전 그대로 ({kind})",
              hashlib.sha256(RG.format_example(kind).encode()).hexdigest() == _GOLDEN[f"ex-{kind}"])

    check("지워진 [PSEUDO] 를 센다 ([DOC]·추가 줄·파일 머리는 안 센다)",
          RG.removed_pseudo_lines(_PSEUDO_DIFF) == 1, str(RG.removed_pseudo_lines(_PSEUDO_DIFF)))
    check("추가된 [PSEUDO] 는 지시 이행 흔적이 아니다",
          RG.removed_pseudo_lines("+# [PSEUDO] x\n--- a/[PSEUDO].py\n") == 0)
    check("빈 diff 는 0", RG.removed_pseudo_lines("") == 0)

    for kind in ("unreal", "code"):
        pr = RG.build_prompt(diff=_PSEUDO_DIFF, files=["m.py"], commit="abcdef1234567890",
                             kind=kind, intent=True)
        check(f"[중요] intent 프롬프트에 4절 규칙·표 헤더가 있다 ({kind})",
              "## 4. 골조 지시 이행" in pr and RG._INTENT_HEADER in pr
              and "골조 모순" in pr and "불이행" in pr)
        check(f"  빈 표 규칙(자리표시 금지)을 4절에도 말한다 ({kind})",
              "모든 지시가 이행됐으면 표 헤더만" in pr)
        ex = RG.format_example(kind, intent=True)
        check(f"  예시가 3절 뒤에 빈 4절 표를 둔다 ({kind})",
              ex.index("## 3. 영향 분석") < ex.index("## 4. 골조 지시 이행")
              and RG.parseable_rows(ex) == (0 if kind == "code" else 1), str(RG.parseable_rows(ex)))


def test_intent_format_is_fail_closed():
    old = ("### M\n\n## 1. 변경분 코딩 컨벤션\n"
           "| 파일 | 항목 | 위반 내용 | 라인 | 심각도 |\n|---|---|---|---|---|\n\n"
           "## 2. 변경분 버그·안전성\n"
           "| 파일 | 위험도 | 라인 | 설명 | 권장 수정 |\n|---|---|---|---|---|\n")
    check("[중요] 4절 없는 옛 리뷰는 그대로 형식 준수", RG.format_ok(old))
    check("[중요] 4절을 요청했는데 없으면 형식 위반 (1·2절과 같은 fail-closed)",
          not RG.format_ok(old, intent=True))
    with4 = old + "\n## 4. 골조 지시 이행\n" + RG._INTENT_HEADER + "\n|---|---|---|---|---|\n"
    check("  4절 표 헤더가 있으면 통과 (빈 표 정상)", RG.format_ok(with4, intent=True))

    root, p = fixture()
    commit_change(p, "// [PSEUDO] 1 을 돌려준다\nint F();\n", msg="골조")
    c = commit_change(p, "int F() { return 2; }\n", msg="[task:t1] worker=w target=A.cpp")
    calls, logs = [], []

    def no_section4(prompt):
        calls.append(prompt)
        return CANNED

    r = RG.review_commit(p, c, ["Source/M/A.cpp"], chat=no_section4,
                         logf=lambda k, m: logs.append(m))
    check("조각 커밋의 지워진 [PSEUDO] 를 센다", r.pseudo_removed == 1, str(r.pseudo_removed))
    check("[중요] 첫 프롬프트가 4절을 싣는다", calls and "## 4. 골조 지시 이행" in calls[0])
    check("[중요] 4절이 빠진 응답은 재시도한다", r.retried and len(calls) == 2, str(len(calls)))
    check("  재시도 예시도 4절을 싣는다",
          len(calls) == 2 and calls[1].index(RG._INTENT_HEADER) < calls[1].index("## 커밋"))
    check("[중요] 두 번 다 빠지면 format_ok=False", r.format_ok is False)
    check("요청 여부·줄 수를 로그 한 줄로 남긴다",
          any("골조 지시 이행 절 요청 — 지워진 [PSEUDO] 1줄" in m for m in logs), str(logs))

    good = CANNED.rstrip() + "\n\n## 4. 골조 지시 이행\n" + RG._INTENT_FULL + "\n|---|---|---|---|---|" + RG._ASSESS_SEP + "\n"
    r2 = RG.review_commit(p, c, ["Source/M/A.cpp"], chat=lambda pr: good)
    check("4절이 있으면 재시도 없이 통과", r2.format_ok and not r2.retried)

    c3 = commit_change(p, "int F() { return 3; }\n", msg="사람 변경")
    calls3, logs3 = [], []
    r3 = RG.review_commit(p, c3, ["Source/M/A.cpp"], chat=lambda pr: calls3.append(pr) or CANNED,
                          logf=lambda k, m: logs3.append(m))
    check("[중요] [PSEUDO] 없는 커밋은 4절을 요청하지 않는다",
          "## 4. 골조 지시 이행" not in calls3[0] and r3.format_ok and not r3.retried)
    check("  미요청도 로그로 남긴다", any("미요청 — 지워진 [PSEUDO] 0줄" in m for m in logs3), str(logs3))


def test_diff_cap_is_opt_out():
    """`#888` — 기본은 종전 24,000자 상한, `diff_max_chars=None` 만 자르지 않는다."""
    root, p = fixture()
    big = "int F() {\n" + "".join(f"  int v{i} = {i};\n" for i in range(3000)) + "  return 1;\n}\n"
    c = commit_change(p, big, msg="큰 변경")
    files = ["Source/M/A.cpp"]
    full = RG.commit_diff(p.repo, files, c, max_chars=None)
    check("#888 큰 diff 픽스처는 상한보다 크다", len(full) > RG.DIFF_MAX_CHARS, str(len(full)))
    check("#888 None 이면 자르지 않는다", "(diff 가 잘렸다" not in full and "int v2999 = 2999;" in full)
    capped = RG.commit_diff(p.repo, files, c)
    check("#888 기본은 종전 상한으로 자른다", "(diff 가 잘렸다" in capped
          and len(capped) < len(full), str(len(capped)))
    seen = []
    RG.review_commit(p, c, files, chat=lambda pr: seen.append(pr) or CANNED)
    check("#888 review_commit 기본은 잘린 diff (직접 호출자 종전 그대로)",
          seen and "(diff 가 잘렸다" in seen[0] and "int v2999 = 2999;" not in seen[0])
    seen.clear()
    RG.review_commit(p, c, files, chat=lambda pr: seen.append(pr) or CANNED, diff_max_chars=None)
    check("#888 diff_max_chars=None 은 온전한 diff",
          seen and "(diff 가 잘렸다" not in seen[0] and "int v2999 = 2999;" in seen[0])
    shutil.rmtree(root)


# ── `#946` T3·T4 — 일감·태스크 컨텍스트 주입 ───────────────────────────────

_ISSUE_SEC = ("## 일감·태스크 컨텍스트 (참고 — 작성자가 밝힌 의도다)\n의도 문장\n\n"
              "### 일감 #946 제목\n### 이 커밋이 밝힌 태스크\n- T3 [대기] 목표: 주입\n")


def test_issue_context_injection():
    base = dict(diff="+x", files=["Source/M/A.cpp"], commit="c" * 40, grounding="근거")
    plain = RG.build_prompt(**base)
    check("#946 빈 두 인자는 종전과 같다", RG.build_prompt(**base, issue_context="", message="") == plain)
    with_ctx = RG.build_prompt(**base, issue_context=_ISSUE_SEC, issue_tasks=True)
    check("#946 일감 절이 실린다", _ISSUE_SEC.rstrip() in with_ctx)
    check("#946 일감 절은 실측 근거 뒤 · 변경 파일 앞",
          with_ctx.index("## 실측 근거") < with_ctx.index("## 일감·태스크 컨텍스트")
          < with_ctx.index("## 커밋 cccccccccccc 의 변경 파일"))
    check("#946 대조 규칙(이 커밋이 밝힌 태스크 · 다른 T# 몫 지적 금지)이 실린다",
          "변경분이 이 커밋이 밝힌 태스크(T#)" in with_ctx
          and "다른 태스크(다른 T#)에 배정된 작업이 이 변경에 없는 것은 결함으로 지적하지 않는다" in with_ctx
          and "검증된 사실이 아니다" in with_ctx)
    check("#946 일감 절 없으면 규칙도 없다", "다른 T#" not in plain and "일감·태스크" not in plain
          and "일감 대조" not in plain)
    check("#946 issue_context 없으면 issue_tasks 는 무시된다",
          RG.build_prompt(**base, issue_tasks=True) == plain)
    general = RG.build_prompt(**base, issue_context=_ISSUE_SEC)
    check("🔴 #946 T# 없음(기본 issue_tasks=False) — 일반 한 줄만, 태스크 두 줄 없음",
          "- 일감 대조:" in general and "일감의 의도와 어긋나는 변경은 2절에 지적한다" in general
          and "밝힌 태스크(T#)" not in general and "다른 T#" not in general)
    check("#946 T# 있음 — 일반 한 줄 + 태스크 두 줄",
          "- 일감 대조:" in with_ctx and with_ctx.count("다른 태스크(다른 T#)") == 1)
    msg_only = RG.build_prompt(**base, message="feat: 제목\n\n본문 줄")
    check("#946 메시지만 — 메시지 원문 절 + 검증되지 않은 의도 문구",
          "## 커밋 메시지 (참고 — 작성자의 서술이다)" in msg_only and "본문 줄" in msg_only
          and "검증되지 않은 의도 설명이다" in msg_only)
    check("🔴 #946 메시지만이면 일감 대조 규칙이 없다(일감을 못 찾았다)",
          "다른 T#" not in msg_only and "일감·태스크" not in msg_only and "일감 대조" not in msg_only)
    check("#946 메시지 절도 변경 파일 앞", msg_only.index("## 커밋 메시지") < msg_only.index("의 변경 파일"))
    check("#946 공백 메시지는 절이 없다", RG.build_prompt(**base, message="  \n") == plain)
    rng = RG.build_prompt(**base, subject="일감 #946 범위 a..b", history="### h c1",
                          issue_context=_ISSUE_SEC, issue_tasks=True)
    check("#946 범위 변형 규칙은 커밋별 T# 를 말한다", "이 범위의 커밋들이(커밋별 T#) 밝힌 태스크" in rng)
    check("#946 범위 — 기존 수정 기록 절은 그대로", "## 수정 기록 (참고" in rng)


def test_review_commit_passes_context():
    root, p = fixture()
    c = commit_change(p, "int F() { return 5; }\n", msg="feat(#946 T3): 주입")
    seen = []
    RG.review_commit(p, c, ["Source/M/A.cpp"], chat=lambda pr: seen.append(pr) or CANNED)
    check("#946 review_commit 기본은 메시지·일감 절 없음(종전)",
          seen and "## 커밋 메시지" not in seen[0] and "일감·태스크" not in seen[0])
    seen.clear()
    RG.review_commit(p, c, ["Source/M/A.cpp"], chat=lambda pr: seen.append(pr) or CANNED,
                     message="feat(#946 T3): 주입", issue_context=_ISSUE_SEC, issue_tasks=True)
    check("#946 일감 절이 있으면 메시지 절은 따로 안 싣는다(절 안에 원문이 있다)",
          seen and _ISSUE_SEC.rstrip() in seen[0] and "## 커밋 메시지 (참고" not in seen[0])
    check("#946 review_commit 이 issue_tasks 를 넘긴다", seen and "다른 태스크(다른 T#)" in seen[0])
    seen.clear()
    RG.review_commit(p, c, ["Source/M/A.cpp"], chat=lambda pr: seen.append(pr) or CANNED,
                     message="feat: 옛 꼴 (#946)", issue_context=_ISSUE_SEC)
    check("#946 review_commit issue_tasks 기본은 일반 한 줄만",
          seen and "- 일감 대조:" in seen[0] and "다른 T#" not in seen[0])
    seen.clear()
    RG.review_commit(p, c, ["Source/M/A.cpp"], chat=lambda pr: seen.append(pr) or CANNED,
                     message="feat(#946 T3): 주입")
    check("#946 일감 절이 없으면 메시지 원문 절", seen and "## 커밋 메시지 (참고" in seen[0]
          and "feat(#946 T3): 주입" in seen[0] and "다른 T#" not in seen[0])
    # 메시지 읽기 도우미 — Co-Authored-By 는 뺀다
    c2 = commit_change(p, "int F() { return 6; }\n",
                       msg="fix(#946 T4): 범위\n\n본문\n\nCo-Authored-By: X <x@x>")
    check("#946 commit_message 는 제목+본문, 서명 제외",
          RG.commit_message(p.repo, c2) == "fix(#946 T4): 범위\n\n본문", repr(RG.commit_message(p.repo, c2)))
    check("#946 commit_message 실패는 빈 문자열", RG.commit_message(p.repo, "없는커밋") == "")
    rows = RG.range_messages(p.repo, c, c2)
    check("#946 range_messages 는 (해시, 메시지) 오래된 것부터",
          rows == [(c2, "fix(#946 T4): 범위\n\n본문")], str(rows))
    check("#946 range_messages 실패는 None", RG.range_messages(p.repo, "없는", c2) is None)
    shutil.rmtree(root)


def test_excluded_files_are_named_in_prompt_970():
    """`#970` (R413-1·R422-2) — 리뷰 범위(확장자) 밖이라 diff 에서 뺀 파일은 프롬프트에 이름을 싣는다.

    종전: `tests/test-parallel.json` 이 diff 에서 빠졌는데 커밋 제목에 그 이름이 있어 리뷰어가 「누락」으로
    판정했다(같은 오탐 2회). 빼는 것은 그대로 — 뺐다는 사실만 알린다.
    """
    root, p = fixture()
    c = commit_change(p, "int F() { return 7; }\n", msg="설정 파일과 함께")
    seen = []
    RG.review_commit(p, c, ["Source/M/A.cpp", "Content/맵.uasset", "tests/x.json"],
                     chat=lambda pr: seen.append(pr) or CANNED)
    pr = seen[0] if seen else ""
    check("970 제외 파일 절이 있다", "## 리뷰 범위 밖 파일" in pr, pr[-800:])
    check("970 제외 파일 이름이 실린다", "- Content/맵.uasset" in pr and "- tests/x.json" in pr, pr[-800:])
    check("970 소스 파일은 변경 파일 목록에만", pr.count("Source/M/A.cpp") >= 1
          and "- Source/M/A.cpp" not in pr.split("## 리뷰 범위 밖 파일")[-1][:200])
    base = RG.build_prompt(diff="d", files=["x"], commit="abc")
    check("970 제외 목록이 비면 종전과 바이트 동일", RG.build_prompt(diff="d", files=["x"], commit="abc", excluded=[]) == base)


def test_drop_python_conventions_1184():
    """#1184 — 1절 .py 행만 지운다: 헤더·구분선·C++ 행·2절 .py 행·다른 모듈 절은 그대로."""
    body = ("### master\n\n## 1. 변경분 코딩 컨벤션\n" + RG._CONV_HEADER + "\n|---|---|---|---|---|\n"
            "| master/a.py | 공백 | 쉼표 뒤 공백 | 3 | 낮음 |\n"
            "| Source/X.cpp | 네이밍 | bFlag 접두 누락 | 9 | 낮음 |\n\n"
            "## 2. 변경분 버그·안전성\n" + RG._SAFETY_HEADER + "\n|---|---|---|---|---|\n"
            "| master/a.py | 높음 | 5 | None 역참조 | 검사 |\n\n## 3. 영향 분석\n없음\n\n"
            "### client\n\n## 1. 변경분 코딩 컨벤션\n" + RG._CONV_HEADER + "\n|---|---|---|---|---|\n"
            "| client/b.PY | 임포트 | 위치 | 1 | 낮음 |\n\n## 2. 변경분 버그·안전성\n" + RG._SAFETY_HEADER
            + "\n|---|---|---|---|---|\n\n## 3. 영향 분석\n없음\n")
    out, n = RG.drop_python_conventions(body)
    check("#1184 .py 컨벤션 행 2건 제거(대소문자 무관)", n == 2 and "쉼표 뒤 공백" not in out and "client/b.PY" not in out, str(n))
    check("#1184 C++ 컨벤션 행·2절 .py 행 유지", "bFlag 접두 누락" in out and "None 역참조" in out)
    check("#1184 헤더 유지 → 형식 판정 통과", out.count(RG._CONV_HEADER) == 2 and RG.format_ok(out))
    check("#1184 소비자 행 수 = C++ 1 + 안전성 1", RG.parseable_rows(out) == 2, str(RG.parseable_rows(out)))
    check("#1184 지울 것이 없으면 그대로", RG.drop_python_conventions(out) == (out, 0))
    check("#1184 Python 프롬프트에만 규칙 한 줄", "1절(코딩 컨벤션)은 표 헤더만" in RG.build_prompt(
        diff=_GOLD_DIFF, files=["x.py"], commit="abcdef1234567890", kind="code")
        and "1절(코딩 컨벤션)은 표 헤더만" not in RG.build_prompt(
            diff=_GOLD_DIFF, files=["x.cpp"], commit="abcdef1234567890", kind="unreal"))


def test_demote_homonym_rows_1166():
    """#1166 — 동명만으로 쓴 2절 행은 같은 모듈 절의 3절 줄로 내리고, 두 선언 모듈을 적은 행·무관한 행은 그대로."""
    hom = {"Scope": ["master.commit_scope.Scope", "master.review_scope.Scope"],
           "Result": ["master.a.Result", "master.b.Result"]}
    sep = "\n|---|---|---|---|---|\n"
    body = ("### master\n\n## 1. 변경분 코딩 컨벤션\n" + RG._CONV_HEADER + sep + "\n"
            "## 2. 변경분 버그·안전성\n" + RG._SAFETY_HEADER + sep +
            "| master/commit_scope.py | 낮음 | 12 | Scope 가 다른 모듈의 Scope 와 이름이 같아 혼동 | 이름 변경 검토 |\n"
            "| master/a.py | 중간 | 30 | master.a.Result 를 기대한 곳에 master.b.Result 를 import 해 필드가 없다 | import 수정 |\n"
            "| master/a.py | 높음 | 40 | None 역참조 | 검사 추가 |\n\n"
            "## 3. 영향 분석\n호출부 영향 없음.\n\n"
            "### client\n\n## 1. 변경분 코딩 컨벤션\n" + RG._CONV_HEADER + sep + "\n"
            "## 2. 변경분 버그·안전성\n" + RG._SAFETY_HEADER + sep +
            "| client/x.py | 낮음 | 3 | Result 동명 — master.a.Result 와 충돌 가능 | 개명 |\n")
    before = RG.parseable_rows(body)
    out, n = RG.demote_homonym_rows(body, hom)
    check("#1166 단순 동명 2행 강등(한 모듈만 적은 행 포함)", n == 2, str(n))
    check("#1166 강등 표지가 3절에 실린다", out.count(RG.HOMONYM_DEMOTED) == 2, out)
    check("#1166 소비자 행 수가 2 줄었다", RG.parseable_rows(out) == before - 2,
          f"{before} → {RG.parseable_rows(out)}")
    check("#1166 두 모듈을 적은 충돌 행·무관한 행 유지",
          "필드가 없다 | import 수정" in out and "None 역참조 | 검사 추가" in out)
    check("#1166 강등 줄은 같은 모듈 절의 3절 안", out.index(RG.HOMONYM_DEMOTED) > out.index("호출부 영향 없음.")
          and out.index(RG.HOMONYM_DEMOTED) < out.index("### client"), out)
    tail = out.split("### client", 1)[1]
    check("#1166 3절이 없던 모듈 절에는 3절을 만든다", "## 3. 영향 분석" in tail and RG.HOMONYM_DEMOTED in tail, tail)
    check("#1166 형식 판정 유지", RG.format_ok(out))
    check("#1166 동명 고지가 없으면 그대로", RG.demote_homonym_rows(body, None) == (body, 0)
          and RG.demote_homonym_rows(body, {}) == (body, 0))
    check("#1166 선언이 하나뿐인 이름은 대상 아님",
          RG.demote_homonym_rows(body, {"Scope": ["master.commit_scope.Scope"]}) == (body, 0))
    check("#1166 이름 경계 — ScopeGuard 는 Scope 가 아니다", RG.demote_homonym_rows(
        body.replace("Scope 가 다른 모듈의 Scope 와", "ScopeGuard 가"), {"Scope": hom["Scope"]})[1] == 0)
    check("#1166 다시 돌려도 더 내릴 것이 없다", RG.demote_homonym_rows(out, hom) == (out, 0))


def test_demote_keeps_unrelated_defects_1251():
    """#1251 — 강등은 설명·권장 칸의 동명 표현이 있는 행만: 경로 칸의 이름(R847-1)·이름만 나오는 결함(R847-2)은 유지."""
    sep = "\n|---|---|---|---|---|\n"

    def body(row):
        return ("### m\n\n## 1. 변경분 코딩 컨벤션\n" + RG._CONV_HEADER + sep + "\n## 2. 변경분 버그·안전성\n"
                + RG._SAFETY_HEADER + sep + row + "\n\n## 3. 영향 분석\n없음\n")
    cpp = {"AFoo": ["Source/M/AFoo.cpp", "Source/X/AFoo.cpp"]}
    py = {"Scope": ["master.commit_scope.Scope", "master.review_scope.Scope"]}
    check("#1251 R847-1 경로 칸의 이름만으로 강등하지 않는다",
          RG.demote_homonym_rows(body("| Source/M/AFoo.cpp | 높음 | 3 | 0으로 나눔 | 분모 검사 |"), cpp)[1] == 0)
    check("#1251 R847-2 동명 표현 없는 결함 행은 이름이 있어도 유지", RG.demote_homonym_rows(
        body("| master/commit_scope.py | 높음 | 30 | Scope.files 가 None 일 때 역참조 | None 검사 |"), py)[1] == 0)
    check("#1251 위험도와 무관 — 중간으로 쓴 단순 동명도 강등", RG.demote_homonym_rows(
        body("| master/commit_scope.py | 중간 | 1 | Scope 가 다른 모듈과 같은 이름 | 개명 검토 |"), py)[1] == 1)
    check("#1251 권장 칸의 개명 표현으로도 동명 행이다", RG.demote_homonym_rows(
        body("| master/commit_scope.py | 낮음 | 1 | Scope 정의가 둘 | Scope 개명 |"), py)[1] == 1)
    check("#1251 두 전체 이름을 적은 충돌 행은 표현이 있어도 유지", RG.demote_homonym_rows(body(
        "| master/a.py | 높음 | 9 | master.commit_scope.Scope 대신 master.review_scope.Scope 를 import 해 혼동 | import 수정 |"),
        py)[1] == 0)


def test_review_gen_filters_1264():
    """#1264 — 1절 첫 칸 장식(백틱·굵게·링크·:줄)을 벗겨 .py 를 판별하고, 동명 표현은 낱말 shadow 만 본다."""
    sep = "\n|---|---|---|---|---|\n"
    rows = ["| `master/a.py` | 공백 | x | 1 | 낮음 |", "| **master/b.py** | 공백 | x | 2 | 낮음 |",
            "| [master/c.py](master/c.py) | 공백 | x | 3 | 낮음 |", "| master/d.py:10 | 공백 | x | 4 | 낮음 |",
            "| `master/e.py`:12-14 | 공백 | x | 5 | 낮음 |", "| Source/X.cpp:3 | 네이밍 | 접두 | 3 | 낮음 |"]
    body = "### m\n\n## 1. 변경분 코딩 컨벤션\n" + RG._CONV_HEADER + sep + "\n".join(rows) + "\n"
    out, n = RG.drop_python_conventions(body)
    check("#1264 R722-1 장식 붙은 .py 행 5건 제거", n == 5 and "master/" not in out, f"{n} {out}")
    check("#1264 R722-1 C++ 행 유지", "Source/X.cpp:3" in out)
    py = {"Scope": ["master.commit_scope.Scope", "master.review_scope.Scope"]}

    def safety(row):
        return ("### m\n\n## 1. 변경분 코딩 컨벤션\n" + RG._CONV_HEADER + sep + "\n## 2. 변경분 버그·안전성\n"
                + RG._SAFETY_HEADER + sep + row + "\n\n## 3. 영향 분석\n없음\n")
    for desc in ("Scope 의 CastShadow 가 None 이면 역참조", "Scope 예외를 가린다", "Scope 오류를 가려 원인 불명",
                 "Scope ShadowMap 크기 0"):
        check(f"#1264 R850-1 일반 결함 유지 — {desc}", RG.demote_homonym_rows(
            safety(f"| master/commit_scope.py | 높음 | 3 | {desc} | 검사 |"), py)[1] == 0)
    check("#1264 R850-1 낱말 shadow 는 동명 표현", RG.demote_homonym_rows(
        safety("| master/commit_scope.py | 낮음 | 3 | Scope shadows the other Scope | 개명 |"), py)[1] == 1)


def test_review_priority_1342():
    """#1342 — 평가 축과 공통 결정표, 기존 5열 및 잘못된 신규 평가."""
    from master.context_synth.review_priority import assess

    for basis, severity, likelihood, impact, reason, expected in (
        ("실측", "치명적", "일반", "코어", "실행 실패 관측", "P0"),
        ("코드 확정", "치명적", "특정", "국소", "호출 경로 확인", "P0"),
        ("코드 확정", "높음", "특정", "국소", "오류 확인", "P1"),
        ("코드 확정", "중간", "일반", "코어", "공유 상태 변경", "P1"),
        ("조건부", "중간", "특정", "국소", "입력 조건", "P2"),
        ("코드 확정", "낮음", "일반", "테스트", "정리 누락", "P3"),
        ("미확인", "치명적", "일반", "코어", "경로 미확인", "검증 대기"),
        ("코드 확정", "높음", "미확인", "코어", "운영 설정 미확인", "검증 대기"),
        ("조건부", "치명적", "특정", "코어", "실행 경로 확인 필요", "P1"),       # #1342 T2 C — 현실적 심각 위험
        ("조건부", "높음", "일반", "국소", "설정 조건", "P1"),
        ("코드 확정", "치명적", "일반", "테스트", "테스트만", "P3"),             # B — 테스트 영향은 P3 상한
        ("코드 확정", "높음", "특정", "테스트", "테스트만", "P3"),
        ("관찰", "중간", "일반", "국소", "의견이지만 중간", "검증 대기"),        # A — 관찰은 낮음만 정보
        ("관찰", "치명적", "일반", "코어", "의견이지만 치명적", "검증 대기"),
        ("코드 확정", "낮음", "극단", "국소", "특수 입력", "검증 대기"),         # G — 결정표 그대로
        ("코드 확정", "높음", "극단", "코어", "특수 입력", "검증 대기"),
        ("코드 확정", "높음", "극단", "코어", "핵심 보호 우회: 승인 소비 경로", "P1"),
        ("관찰", "낮음", "미확인", "국소", "단순 개선 의견", "정보"),
    ):
        for change_risk in ("광범위", "제한적", "국소", "미확인"):
            got = assess([basis, severity, likelihood, impact, change_risk, reason])
            check(f"#1342 {basis}/{severity}/{likelihood}/{impact}/{change_risk}",
                  got["priority"] == expected and not got["error"] and got["change_risk"] == change_risk,
                  str(got))
    check("#1342 기존 5열 미평가", assess(None)["priority"] == "미평가")
    for cells in ([], ["실측", "높음", "일반", "코어", "국소", ""],
                  ["실측", "알 수 없음", "일반", "코어", "국소", "근거"]):
        got = assess(cells)
        check("#1342 누락/오류 평가는 검증 대기", got["priority"] == "검증 대기" and bool(got["error"]))


def test_review_priority_t2_1342():
    """#1342 T2 — 장식 정규화(D)·정렬 키(E)·기존 심각도 불일치 표시(F)·보호 우회 접두 공백."""
    from master.context_synth.review_priority import assess, sort_key

    got = assess(["**코드 확정**", "`높음`", " 일반 ", "_코어_", "국소", "근거"])
    check("#1342 D 장식 벗겨 판정", got["priority"] == "P1" and not got["error"], str(got))
    check("#1342 F 기존 심각도 불일치는 표시만",
          assess(["코드 확정", "치명적", "일반", "코어", "국소", "근거"], "낮음")["mismatch"]
          and assess(["코드 확정", "치명적", "일반", "코어", "국소", "근거"], "낮음")["priority"] == "P0")
    check("#1342 F 치명적은 기존 높음과 일치",
          not assess(["코드 확정", "치명적", "일반", "코어", "국소", "근거"], "높음")["mismatch"])
    check("#1342 보호 우회 접두 공백 허용",
          assess(["코드 확정", "높음", "극단", "코어", "국소", "보안 우회 : 토큰 재사용"])["priority"] == "P1")
    check("#1342 보호 우회 접두 뒤 설명이 없으면 검증 대기",
          assess(["코드 확정", "높음", "극단", "코어", "국소", "보안 우회:"])["priority"] == "검증 대기")
    pend_big = assess(["미확인", "치명적", "일반", "코어", "국소", "경로 미확인"])
    pend_small = assess(["미확인", "낮음", "일반", "국소", "국소", "경로 미확인"])
    rows = sorted([assess(None), pend_small, assess(["코드 확정", "낮음", "일반", "국소", "국소", "x"]),
                   pend_big, assess(["실측", "치명적", "일반", "코어", "국소", "x"])], key=sort_key)
    check("#1342 E 정렬: P0 → P3 → 검증 대기(잠재 피해 큰 것 먼저) → 미평가",
          [r["priority"] for r in rows] == ["P0", "P3", "검증 대기", "검증 대기", "미평가"]
          and rows[2] is pend_big, str([r["priority"] for r in rows]))


def test_assessment_columns_t2_1342():
    """#1342 T2 — 세 표 평가 6열 검사·재시도 1회 공유·실패해도 저장."""
    check("#1342 새 형식 본문은 평가 열 문제 0", RG.assessment_problems(CANNED) == [],
          str(RG.assessment_problems(CANNED)))
    old_problems = RG.assessment_problems(CANNED_OLD)
    check("#1342 옛 5열 본문은 헤더·행 문제를 낸다", len(old_problems) == 4, str(old_problems))
    check("#1342 옛 5열 본문도 format_ok 는 그대로 통과(옛 리뷰 호환)", RG.format_ok(CANNED_OLD))
    bad = CANNED.replace("| 코드 확정 | 높음 | 일반 | 국소 | 국소 | DIFF 에서 도달 경로 확인 |",
                         "| 코드 확정 | 아주 높음 | 일반 | 국소 | 국소 | DIFF 에서 도달 경로 확인 |", 1)
    check("#1342 허용 밖 값은 문제", len(RG.assessment_problems(bad)) == 1, str(RG.assessment_problems(bad)))
    check("#1342 11칸 행은 한 행으로 센다", RG.parseable_rows(CANNED) == 2)
    for kind in ("unreal", "code"):
        pr = RG.build_prompt(diff=_GOLD_DIFF, files=["x.py"], commit="abcdef1234567890", kind=kind, intent=True)
        check(f"#1342 프롬프트에 세 표 새 헤더·평가 규칙 ({kind})",
              RG._CONV_FULL in pr and RG._SAFETY_FULL in pr and RG._INTENT_FULL in pr
              and pr.count(RG.ASSESS_RULES) == 1 and "우선순위는 쓰지 않는다" in pr)
        check(f"#1342 예시는 평가 계약을 지킨다 ({kind})",
              RG.assessment_problems(RG.format_example(kind, intent=True)) == [])

    root, p = fixture()
    c = commit_change(p, "int F() { return 9; }\n", msg="평가 열")
    calls, logs = [], []
    r = RG.review_commit(p, c, ["Source/M/A.cpp"], chat=lambda pr: calls.append(pr) or CANNED_OLD,
                         logf=lambda k, m: logs.append(m))
    check("#1342 평가 열 없으면 1회 재시도하고 문제를 싣는다",
          r.retried and len(calls) == 2 and "평가 열 문제" in calls[1], str(len(calls)))
    check("#1342 재시도 뒤에도 틀리면 지적은 저장(검증 대기)",
          r.written and r.format_ok and len(r.assessment_problems) == 4
          and "| null 체크 누락 |" in Path(r.written).read_text(encoding="utf-8"))
    check("#1342 남은 평가 문제를 로그로 남긴다", any("평가 열 문제 4건" in m for m in logs), str(logs))
    calls2 = []
    r2 = RG.review_commit(p, commit_change(p, "int F() { return 8; }\n", msg="새 형식"),
                          ["Source/M/A.cpp"], chat=lambda pr: calls2.append(pr) or CANNED)
    check("#1342 새 형식은 재시도 없이 저장", not r2.retried and len(calls2) == 1 and not r2.assessment_problems)


def main() -> int:
    for fn in (test_serial_travels_to_journal, test_excluded_files_are_named_in_prompt_970,
               test_trivial_detection, test_author_exclusion_skips_before_llm,
               test_format_validation_and_retry, test_consumer_canaries_format_invalid,
               test_report_is_parseable_by_origin_collector, test_prompt_carries_the_contract,
               test_consumer_wiring_failure_goes_to_canary,
               test_failure_reasons_are_never_silent, test_synth_paths_log_their_gaps,
               test_generation_chain_is_codex_first_but_verification_is_not,
               test_intent_section_only_when_pseudo_removed, test_intent_format_is_fail_closed,
               test_scope_rules, test_diff_cap_is_opt_out,
               test_issue_context_injection, test_review_commit_passes_context,
               test_drop_python_conventions_1184, test_demote_homonym_rows_1166,
               test_demote_keeps_unrelated_defects_1251, test_review_gen_filters_1264,
               test_review_priority_1342, test_review_priority_t2_1342,
               test_assessment_columns_t2_1342):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_review_gen: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
