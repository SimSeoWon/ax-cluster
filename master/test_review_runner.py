"""리뷰 큐 소비자 (`#636`·`#638`) — 로컬 초안 → Antigravity 정형 리뷰.

검증하는 것:

    ① 로컬 초안 뒤에 Antigravity를 정확히 한 번 부른다 (Claude 자동 폴백 없음)
    ② 성공하면 초안은 제거되고 최종 정형 리뷰만 `reviews/<작성자>/`
    ③ 최종 리뷰를 기존 수집기가 읽어 주간 플랜 입력이 된다
    ④ 로컬이 「없음」이어도 Antigravity는 원본 diff를 직접 본다
    ⑤ 초고 호출 실패는 큐에 남아 재시도된다
    ⑥ diff 를 못 읽으면 **결정적**으로 갈려 1회에 멈춘다
    ⑦ trivial·소스 없음은 유실이 아니라 설계된 스킵 — done 으로 종결
    ⑧ `kind=scope` 는 범위 플랜 경로로 넘긴다 (`#639` — 상세는 `test_scope_plan.py`)
    ⑨ 선언부는 커밋에 `.h` 가 없어도 짝 헤더에서 긁는다
    ⑩ grounding 머리말이 「미검증·버려라」를 먼저 말한다 (Antigravity 검증용)
    ⑫ 기존 초안을 재사용하고 성공 시 제거한다. 실패 시에는 보존한다
    ⑪ 🔴 **`main()` 이 실제로 돈다** — 유닛이 부르는 진입점이다
    ⑬ 머지는 결합 diff(`--cc`)로 가른다 — 비면 스킵(done), 있으면 그것만 리뷰 (`#744` ①)
    ⑭ 지워진 [PSEUDO] 가 있으면 초고·퇴고 둘 다 「골조 지시 이행」을 싣는다 (`#815` ④)
    ⑮ 기본 퇴고는 빈 임시 디렉터리에서 돈다 — 원본 트리에 아무것도 안 남는다 (`#844`·`#888`)
    ⑯ agy 쿨다운은 시도를 소비하지 않고, 그 회차는 다음 항목을 꺼내지 않는다 (`#847`)
    ⑱ 퇴고는 자르지 않은 diff, 초고는 24,000자 상한 diff (`#888`)
    ⑲ 한 건 최악·회차 예산·유닛 TimeoutStartSec 이 맞물린다 (`#888`)

[중요] ⑪ 은 값을 치르고 얻었다. 첫 배포 회차가 @reg.projects@ AttributeError 로 죽었는데
(`Registry` 의 필드는 `.names` 다), **유닛 21건이 전부 통과한 상태였다** — `run_once` 만 탔고
`main()` 은 한 줄도 안 탔기 때문이다. 유닛이 부르는 경로는 유닛 테스트도 타야 한다.

`.venv/bin/python master/test_review_runner.py`
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from master import issue_lock as IL                                # noqa: E402
from master.context_synth import issue_context as IC              # noqa: E402
from master.context_synth import issue_track as IT                # noqa: E402
from master.context_synth import issue_progress as IP             # noqa: E402
from master.context_synth import review_gen as RG                 # noqa: E402
from master.context_synth import review_queue as Q                # noqa: E402
from master.context_synth import review_runner as R               # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


class Paths:
    def __init__(self, root):
        self.root = str(root)
        self.repo = str(Path(root) / "repo")
        self.ontology = str(Path(root) / "ontology")
        self.canary = Path(root) / "canary" / "permanent_loss.jsonl"
        self.usage_log = Path(root) / "usage_log.jsonl"          # `#713` ① 기록 지점


def git(root, *a):
    return subprocess.run(["git", "-C", str(root)] + list(a),
                          capture_output=True, text=True)


def make_repo() -> Path:
    """실제 git 저장소 — diff·작성자를 진짜로 읽는다 (모의하지 않는다)."""
    root = Path(tempfile.mkdtemp(prefix="ax-run-"))
    repo = root / "repo"
    (repo / "Source" / "M").mkdir(parents=True)
    git(repo.parent, "init", "-q", str(repo))
    git(repo, "config", "user.email", "t@e.st")
    git(repo, "config", "user.name", "테스터")
    (repo / "Source" / "M" / "A.h").write_text(
        "class AFoo {\npublic:\n  void Bar();\n};\n", encoding="utf-8")
    (repo / "Source" / "M" / "A.cpp").write_text("void AFoo::Bar() {}\n", encoding="utf-8")
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "init")
    (repo / "Source" / "M" / "A.cpp").write_text(
        "void AFoo::Bar() {\n  int x = 1;\n  x = x / 0;\n}\n", encoding="utf-8")
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "change")
    head = git(repo, "rev-parse", "HEAD").stdout.strip()
    return root, head


def _review_body():
    return """### Source/M

## 1. 변경분 코딩 컨벤션
| 파일 | 항목 | 위반 내용 | 라인 | 심각도 | 발생 근거 | 평가 심각도 | 발생 가능성 | 영향 범위 | 수정 위험 | 판단 근거 |
|---|---|---|---|---|---|---|---|---|---|---|

## 2. 변경분 버그·안전성
| 파일 | 위험도 | 라인 | 설명 | 권장 수정 | 발생 근거 | 평가 심각도 | 발생 가능성 | 영향 범위 | 수정 위험 | 판단 근거 |
|---|---|---|---|---|---|---|---|---|---|---|
| Source/M/A.cpp | 높음 | 3 | 0으로 나눔 | 분모 검사 | 코드 확정 | 높음 | 일반 | 국소 | 국소 | DIFF 에서 도달 경로 확인 |

## 3. 영향 분석
런타임 오류 위험.
"""


def _patched_reviewers(calls, *, codex=None):
    """기본 경로(`review_call` 없음)를 타며 실제 CLI 대신 어느 리뷰어가 불렸는지만 적는다."""
    orig = R.draft, R.agy_only, R.codex_only, R.claude_only
    R.draft = lambda *a, **kw: ("초안", "")
    R.agy_only = lambda _p, **kw: calls.append(("agy", kw)) or _review_body()
    R.codex_only = codex or (lambda _p, **kw: calls.append(("codex", kw)) or _review_body())
    R.claude_only = lambda _p, **kw: calls.append(("claude", kw)) or _review_body()   # #1338 실제 CLI 금지
    return orig


def _restore_reviewers(orig):
    R.draft, R.agy_only, R.codex_only, R.claude_only = orig


def test_antigravity_작성분은_codex가_본다():
    root, head = make_repo()
    IT.register(root, 5, project="P", base="a" * 40, end=head, hashes=[head], authors=["agy"])
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    calls, lines = [], []
    orig = _patched_reviewers(calls)
    try:
        r = R.run_once(Paths(root), logf=lines.append)
    finally:
        _restore_reviewers(orig)
    check("#920 Antigravity 작성분 → Codex 한 번", [c[0] for c in calls] == ["codex"], str(calls))
    check("#920 빈 작업 디렉터리·한도 전달", calls[0][1].get("workdir") and calls[0][1].get("timeout") == R.COMMIT_REVIEW_TIMEOUT,
          str(calls[0][1]))
    check("#920 로그에 리뷰어", any("리뷰어 Codex" in x and "agy" in x for x in lines), str(lines)[:400])
    check("#920 리뷰 출처 Codex", r.written and "Codex" in Path(r.written).read_text(encoding="utf-8"), r.written)


def test_마감_등록_전에도_잠금으로_가른다():
    """push 뒤 등록 전에 큐가 집는 틈 — 활성 잠금의 계열이 덮는다."""
    root, head = make_repo()
    IL.acquire(root, 5, branch="issue/5", start_rev="a" * 40)
    IL.note_author(root, 5, "agy")
    check("#920 등록 전 — 잠금의 계열", R.commit_authors(root, head, lambda m: None) == ("agy",))
    IL.release(root, 5, op="cancel")
    check("#920 잠금도 없으면 미상", R.commit_authors(root, head, lambda m: None) == ())
    # `#950` — 회차가 먼저 닫힌 뒤 늦게 온 해시: 닫힌 회차의 계열을 쓰고, 다른 일감의 활성 잠금보다 앞선다
    IT.register(root, 5, project="P", base="a" * 40, end=head, hashes=[head], authors=["codex"])
    IT.set_hash(root, 5, head, state="skipped")
    IT.set_summary(root, 5, state="done", item_id="range:5", serial="R9")
    IL.acquire(root, 6, branch="issue/6", start_rev="a" * 40)
    IL.note_author(root, 6, "claude")
    lines = []
    check("🔴 #950 닫힌 회차의 계열(다른 일감 잠금보다 우선)",
          R.commit_authors(root, head, lines.append) == ("codex",), str(lines))
    check("#950 닫힌 회차에서 찾았다는 로그", any("닫힌 회차 #5" in x for x in lines), str(lines))
    IL.release(root, 6, op="cancel")
    check("#920 미상은 agy", R.reviewer_for(()) == "agy")


def test_다른_계열은_agy_그대로():
    for authors in (["claude"], ["codex"], ["unknown"], []):
        root, head = make_repo()
        IT.register(root, 5, project="P", base="a" * 40, end=head, hashes=[head], authors=authors)
        Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
        calls = []
        orig = _patched_reviewers(calls)
        try:
            R.run_once(Paths(root))
        finally:
            _restore_reviewers(orig)
        check(f"#920 작성 {authors or '없음'} → agy 그대로", [c[0] for c in calls] == ["agy"], str(calls))


def test_codex_실패는_폴백하지_않는다():
    root, head = make_repo()
    IT.register(root, 5, project="P", base="a" * 40, end=head, hashes=[head], authors=["agy"])
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    calls = []

    def boom(_p, **_kw):
        calls.append(("codex", {}))
        raise RG.ReviewChatError("Codex 실패 — 한도")
    orig = _patched_reviewers(calls, codex=boom)
    try:
        r = R.run_once(Paths(root))
    finally:
        _restore_reviewers(orig)
    check("#920 Codex 실패 — 다른 리뷰어를 부르지 않는다", [c[0] for c in calls] == ["codex"], str(calls))
    check("#920 Codex 실패 — 항목은 성공이 아니다", r.state != "done", r.state)


def test_로컬뒤_antigravity가_퇴고한다():
    root, head = make_repo()
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    calls = []
    r = R.run_once(Paths(root), draft_call=lambda p: "나눗셈이 0 이다. 라인 3.",
                   review_call=lambda p: calls.append(p) or _review_body())
    check("① Antigravity 퇴고를 한 번 부른다", len(calls) == 1, str(len(calls)))
    check("① 퇴고 프롬프트에 초안과 원본 diff가 함께 있다",
          "나눗셈이 0" in calls[0] and "x = x / 0" in calls[0])
    check("② 성공한 초안은 제거", not r.draft_written
          and not list((Path(root) / "reviews" / "_drafts").rglob("*.md")))
    check("② 최종 리뷰는 작성자 디렉토리", "reviews/테스터/" in r.written
          and Path(r.written).is_file(), r.written)
    body = Path(r.written).read_text(encoding="utf-8")
    check("③ 최종 리뷰가 정형 계약", RG.format_ok(body) and RG.parseable_rows(body) == 1)
    check("③ 최종 리뷰에 모델 이력", "초안 모델: gemma4:e4b" in body
          and "검증 모델: Antigravity" in body)
    check("큐가 done 이다", Q.counts(root)["done"] == 1, str(Q.counts(root)))
    shutil.rmtree(root)


def test_커밋_리뷰도_범위밖_파일을_싣는다_970():
    """`#970` (R413-1) — 러너가 거르기 전 목록을 넘겨, 커밋 리뷰 프롬프트에 범위 밖 파일 이름이 실린다."""
    root, head = make_repo()
    Q.enqueue(root, key=head, files=["Source/M/A.cpp", "tests/cfg.json"])
    calls = []
    R.run_once(Paths(root), draft_call=lambda p: "없음", review_call=lambda p: calls.append(p) or _review_body())
    pr = calls[0] if calls else ""
    check("970 커밋 프롬프트에 범위 밖 파일 절", "## 리뷰 범위 밖 파일" in pr and "- tests/cfg.json" in pr, pr[-500:])
    check("970 소스는 그대로 리뷰된다", "x = x / 0" in pr)
    shutil.rmtree(root)


def test_range_context_annotation_970():
    """`#970` D4 (R372-1·R370-1) — range_context 는 (일감 절, T# 있음) 튜플을 돌려준다고 표기한다."""
    import inspect as _inspect
    ann = _inspect.signature(R.range_context).return_annotation
    check("D4 반환 표기가 tuple", ann in (tuple, "tuple") or "tuple" in str(ann), str(ann))


def test_로컬_없음이어도_antigravity가_본다():
    root, head = make_repo()
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    calls = []
    r = R.run_once(Paths(root), draft_call=lambda p: "없음",
                   review_call=lambda p: calls.append(p) or _review_body())
    check("④ 로컬이 없음이어도 Antigravity 호출", len(calls) == 1)
    check("④ 최종 리뷰가 저장되고 done", bool(r.written) and r.state == "done"
          and Q.counts(root)["done"] == 1)
    shutil.rmtree(root)


def test_초안_실패여도_antigravity가_마무리한다():
    root, head = make_repo()
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])

    def boom(p):
        raise RuntimeError("브로커에 닿지 않는다")

    calls = []
    r = R.run_once(Paths(root), draft_call=boom,
                   review_call=lambda p: calls.append(p) or _review_body())
    check("⑤ 로컬 초안 실패여도 Antigravity가 호출된다", len(calls) == 1)
    check("⑤ 최종 리뷰 성공으로 종결된다", r.state == "done" and bool(r.written), r.state)
    shutil.rmtree(root)


def test_기존_초안_재사용과_실패_보존():
    root, head = make_repo()
    paths = Paths(root)
    old = Path(R.write_draft(paths, head, ["Source/M/A.cpp"], "기존 초안의 0 나눗셈"))
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    local_calls = []
    prompts = []
    r = R.run_once(paths, draft_call=lambda p: local_calls.append(p) or "새 초안",
                   review_call=lambda p: prompts.append(p) or _review_body())
    check("⑫ 기존 초안이면 로컬 재호출 없음", not local_calls)
    check("⑫ 기존 초안이 Antigravity 입력", "기존 초안의 0 나눗셈" in prompts[0])
    check("⑫ 성공한 기존 초안 제거", not old.exists() and r.state == "done")
    shutil.rmtree(root)

    root, head = make_repo()
    paths = Paths(root)
    old = Path(R.write_draft(paths, head, ["Source/M/A.cpp"], "실패 때 남을 초안"))
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    r = R.run_once(paths, draft_call=lambda p: "호출되면 안 됨", review_call=lambda p: "산문")
    check("⑫ 형식 실패면 초안 보존", r.state == "failed" and old.is_file())
    check("⑫ 실패 산출물은 일반 리뷰에 없음",
          not list((Path(root) / "reviews" / "테스터").glob("*.md")))
    shutil.rmtree(root)


def test_diff를_못_읽으면_결정적이다():
    root, _ = make_repo()
    Q.enqueue(root, key="0" * 40, files=["Source/M/A.cpp"])
    r = R.run_once(Paths(root), draft_call=lambda p: "안 불린다")
    check("⑥ 실패", r.state == "failed", r.state)
    it = Q.items(root)[0]
    check("🔴 ⑥ 결정적으로 갈린다", it["last_kind"] == Q.DETERMINISTIC, it["last_kind"])
    check("🔴 ⑥ 1회에 멈춘다 (몇 번을 돌려도 같다)",
          it["state"] == "abandoned", it["state"])
    shutil.rmtree(root)


def test_설계된_스킵():
    root, head = make_repo()
    Q.enqueue(root, key=head, files=["README.md"])
    r = R.run_once(Paths(root), draft_call=lambda p: "안 불린다")
    check("⑦ 소스 변경 없음은 done", r.state == "done" and r.why == "소스 변경 없음", r.why)
    shutil.rmtree(root)

    root, head = make_repo()
    Q.enqueue(root, kind="scope", key="Source/M")
    r = R.run_once(Paths(root), draft_call=lambda p: "안 불린다")
    it = [x for x in Q.items(root) if x["kind"] == "scope"][0]
    check("⑧ kind=scope 는 범위 플랜 경로로 넘긴다 (#639) — 커밋 리뷰 등재 뒤 대기",
          r.state == "failed" and it["state"] == "pending" and it["last_kind"] == Q.WAIT
          and Q.counts(root)["pending"] >= 2, f"{r.why} {it['state']} {it['last_kind']}")
    Q.enqueue(root, kind="range", key="a..b", meta={"issue_id": 1, "base": "a", "end": "b"})
    data = Q._read(root)
    for x in data["items"]:
        if x["kind"] == "range":
            x["kind"] = "모름"
            x["priority"] = 99
    Q._write(root, data)
    r = R.run_once(Paths(root), draft_call=lambda p: "안 불린다")
    check("⑧ 모르는 kind 는 실패로 남긴다", r.state == "failed" and "kind" in (r.why or ""), r.why)
    shutil.rmtree(root)


def test_선언부():
    root, head = make_repo()
    d = R.declarations(Path(root) / "repo", ["Source/M/A.cpp"], head)
    check("🔴 ⑨ 커밋에 .h 가 없어도 짝 헤더를 긁는다", "class AFoo" in d, d[:80])
    check("⑨ 경로가 붙는다", "Source/M/A.h" in d, d[:80])
    shutil.rmtree(root)


def test_main_이_실제로_돈다():
    """🔴 ⑪ 유닛이 부르는 진입점. 레지스트리·경로 해석까지 진짜로 탄다.

    [중요] 여기서 모의하는 것은 **로컬 모델 호출 하나뿐**이다 — 나머지(레지스트리 로드,
    프로젝트 이름 해석, 트윈 경로, 큐 읽기)는 실물로 돈다. 첫 배포가 죽은 자리가 바로
    그 「나머지」였다.
    """
    import os
    root, head = make_repo()
    projects = Path(tempfile.mkdtemp(prefix="ax-reg-"))
    (projects / "projects.yaml").write_text(
        "version: 1\nactive: T\nprojects:\n  - T\n", encoding="utf-8")
    twin = projects / "T"
    twin.mkdir()
    (twin / "config.yaml").write_text(
        f"version: 1\nname: T\nrepo:\n  local_clone: repo\n", encoding="utf-8")
    shutil.copytree(Path(root) / "repo", twin / "repo")

    old_env = os.environ.get("AX_PROJECTS_ROOT")
    os.environ["AX_PROJECTS_ROOT"] = str(projects)
    calls = []
    orig_draft, orig_agy = R.draft, R.agy_only
    R.draft = lambda *a, **kw: (calls.append(1), ("나눗셈이 0 이다.", ""))[1]
    R.agy_only = lambda _p, **_kw: _review_body()
    try:
        Q.enqueue(twin, key=head, files=["Source/M/A.cpp"])
        rc = R.main(["--limit", "1"])
        check("🔴 ⑪ main() 이 rc=0 으로 끝난다", rc == 0, f"rc={rc}")
        check("⑪ 큐를 실제로 비웠다", Q.counts(twin)["done"] == 1, str(Q.counts(twin)))
        check("⑪ 초고 호출이 일어났다", len(calls) == 1, str(calls))
        rc2 = R.main(["--limit", "1"])
        check("⑪ 큐가 비면 조용히 끝난다", rc2 == 0 and len(calls) == 1, f"rc={rc2}")
    finally:
        R.draft = orig_draft
        R.agy_only = orig_agy
        if old_env is None:
            os.environ.pop("AX_PROJECTS_ROOT", None)
        else:
            os.environ["AX_PROJECTS_ROOT"] = old_env
    shutil.rmtree(root); shutil.rmtree(projects)


def test_퇴고도_사용량에_남는다():
    """⑬ `#728` — 퇴고(agy)가 초고와 **같은 task_id** 로 트윈 `usage_log.jsonl` 에 남는다.

    [중요] 퇴고는 **기본 경로(`agy_only` → `call_agy_why`)를 그대로 탄다** — PATH 앞에 둔
    가짜 `agy` 가 실측 봉투(2026-10-04)를 낸다. 초고는 브로커 대신 기록 지점을 직접 부른다.
    """
    import json
    import os
    from master.work import usage as U
    root, head = make_repo()
    paths = Paths(root)
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    bindir = Path(root) / "bin"
    bindir.mkdir()
    env = bindir / "envelope.json"
    env.write_text(json.dumps({"status": "SUCCESS", "response": _review_body(),
                               "usage": {"input_tokens": 900, "output_tokens": 120,
                                         "cache_read_tokens": 50, "total_tokens": 1020}},
                              ensure_ascii=False), encoding="utf-8")
    exe = bindir / "agy"
    exe.write_text(f'''#!/bin/sh
if [ "$1" = models ]; then
  printf '%s\\t%s\\n' 'gemini-4-neon-medium' 'Gemini 4 Neon (Medium)'
  exit 0
fi
while [ "$#" -gt 0 ]; do
  if [ "$1" = --log-file ]; then
    shift
    printf '%s\\n' 'Propagating selected model override to backend: label="Gemini 4 Neon (Medium)"' > "$1"
  fi
  shift
done
cat '{env}'
''', encoding="utf-8")
    exe.chmod(0o755)

    def draft_call(p):
        U.emit_broker("gemma4:e4b", {"in": 300, "out": 40})
        return "나눗셈이 0 이다."

    old_path = os.environ.get("PATH", "")
    os.environ["PATH"] = f"{bindir}{os.pathsep}{old_path}"
    old_agy_state = os.environ.get("AX_AGY_STATE_PATH")
    os.environ["AX_AGY_STATE_PATH"] = str(Path(root) / "agy-state.json")
    try:
        r = R.run_once(paths, draft_call=draft_call)
    finally:
        os.environ["PATH"] = old_path
        if old_agy_state is None:
            os.environ.pop("AX_AGY_STATE_PATH", None)
        else:
            os.environ["AX_AGY_STATE_PATH"] = old_agy_state
    check("⑬ 기본 퇴고 경로로 done", r.state == "done" and bool(r.written), f"{r.state} {r.why}")
    rows = [json.loads(x) for x in paths.usage_log.read_text(encoding="utf-8").splitlines()] \
        if paths.usage_log.is_file() else []
    lanes = [(x.get("lane"), x.get("source"), x.get("task_id")) for x in rows]
    check("⑬ 초고·퇴고 두 줄", lanes == [("local:gemma4:e4b", "review", head[:12]),
                                       ("agy", "review", head[:12])], str(lanes))
    fin = rows[-1] if rows else {}
    check("⑬ 퇴고 토큰이 실린다", fin.get("measured") is True and
          (fin.get("input_tokens"), fin.get("output_tokens")) == (900, 120), str(fin))
    shutil.rmtree(root)


def test_grounding_머리말():
    g = R.grounding_text("초고다", "class AFoo;")
    check("⑩ 미검증이라고 먼저 말한다", "미검증" in g and "버려라" in g, g[:90])
    check("⑩ 선언부는 실측으로 구분한다", "실측" in g, g[:90])
    check("⑩ 둘 다 비면 빈 문자열", R.grounding_text("", "") == "")


def make_merge_repo():
    """`#744` ① — 실제 git 저장소에 깨끗한 머지 · 충돌 해소 머지 · 주석만 해소한 머지 · 루트."""
    root = Path(tempfile.mkdtemp(prefix="ax-run-744-"))
    repo = root / "repo"
    (repo / "Source" / "M").mkdir(parents=True)
    git(repo.parent, "init", "-q", "-b", "main", str(repo))
    git(repo, "config", "user.email", "t@e.st")
    git(repo, "config", "user.name", "테스터")
    a, b = repo / "Source" / "M" / "A.cpp", repo / "Source" / "M" / "B.cpp"
    body = "".join(f"int v{i} = {i};\n" for i in range(1, 11))
    a.write_text(body, encoding="utf-8")
    b.write_text(body + "// note\n", encoding="utf-8")
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "root")
    rootc = git(repo, "rev-parse", "HEAD").stdout.strip()

    def commit_on(branch, path, old, new, msg):
        git(repo, "checkout", "-q", branch)
        path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
        git(repo, "commit", "-qam", msg)

    git(repo, "branch", "side")
    commit_on("side", b, "int v2 = 2;", "int v2 = 2 / 0;", "side: B")
    commit_on("main", a, "int v9 = 9;", "int v9 = 99;", "main: A")
    git(repo, "merge", "-q", "--no-ff", "--no-edit", "side")
    clean = git(repo, "rev-parse", "HEAD").stdout.strip()

    git(repo, "branch", "side2")
    commit_on("side2", a, "int v5 = 5;", "int v5 = 50;", "side2: A")
    commit_on("main", a, "int v5 = 5;", "int v5 = 500;", "main: A conflict")
    git(repo, "merge", "-q", "--no-edit", "side2")            # 충돌 — 손으로 해소한다
    text = a.read_text(encoding="utf-8")
    head, rest = text.split("<<<<<<<", 1)
    tail = rest.split(">>>>>>> side2\n", 1)[1]
    a.write_text(head + "int v5 = 5 / 0;  // 해소\n" + tail, encoding="utf-8")
    git(repo, "commit", "-qam", "merge side2 (resolved)")
    conflict = git(repo, "rev-parse", "HEAD").stdout.strip()

    git(repo, "branch", "side3")
    commit_on("side3", b, "// note", "// side note", "side3: B 주석")
    commit_on("main", b, "// note", "// main note", "main: B 주석 충돌")
    git(repo, "merge", "-q", "--no-edit", "side3")
    text = b.read_text(encoding="utf-8")
    head, rest = text.split("<<<<<<<", 1)
    tail = rest.split(">>>>>>> side3\n", 1)[1]
    b.write_text(head + "// both note\n" + tail, encoding="utf-8")   # 주석끼리의 충돌을 주석으로 해소
    git(repo, "commit", "-qam", "merge side3 (comment only)")
    comment = git(repo, "rev-parse", "HEAD").stdout.strip()
    return root, {"root": rootc, "clean": clean, "conflict": conflict, "comment": comment}


def test_머지는_결합_diff로_가른다():
    root, c = make_merge_repo()
    repo = Path(root) / "repo"
    files = ["Source/M/A.cpp", "Source/M/B.cpp"]
    check("#744 부모 수 — 루트 0 · 머지 2", RG.parent_count(repo, c["root"]) == 0
          and RG.parent_count(repo, c["clean"]) == 2)
    check("#744 부모를 못 읽으면 -1 (머지로 새지 않는다)", RG.parent_count(repo, "0" * 40) == -1)
    check("#744 루트 커밋은 일반 diff 로 리뷰 재료가 나온다",
          "int v1 = 1;" in RG.commit_diff(repo, files, c["root"]))
    check("#744 깨끗한 머지의 결합 diff 는 비어 있다", RG.commit_diff(repo, files, c["clean"]) == ""
          and RG.is_clean_merge(repo, files, c["clean"]))
    check("#744 충돌 해소 머지·루트는 깨끗한 머지가 아니다",
          not RG.is_clean_merge(repo, files, c["conflict"])
          and not RG.is_clean_merge(repo, files, c["root"]))
    orig = RG._show_diff
    RG._show_diff = lambda *a, **k: (128, "")
    try:
        check("[주의] #744 git 이 결합 diff 를 못 읽으면 깨끗한 머지로 접지 않는다",
              not RG.is_clean_merge(repo, files, c["clean"]))
    finally:
        RG._show_diff = orig
    d = RG.commit_diff(repo, files, c["conflict"])
    check("#744 충돌 해소 머지는 해소분만 + 결합 diff 머리말",
          d.startswith(RG.MERGE_DIFF_HEADER) and "5 / 0" in d and "v2 = 2 / 0" not in d, d[:300])
    check("#744 주석만으로 해소한 머지는 trivial (줄 머리가 부모 수만큼의 열)",
          RG.is_trivial_diff(repo, ["Source/M/B.cpp"], c["comment"]))
    check("#744 코드로 해소한 머지는 trivial 이 아니다",
          not RG.is_trivial_diff(repo, ["Source/M/A.cpp"], c["conflict"]))

    # ── 큐 소비자: 깨끗한 머지 → done(스킵) · 모델 호출 0 ──
    Q.enqueue(root, key=c["clean"], files=files)
    logs, calls = [], []
    r = R.run_once(Paths(root), draft_call=lambda p: calls.append(p) or "안 불린다",
                   review_call=lambda p: calls.append(p) or _review_body(), logf=logs.append)
    it = [x for x in Q.items(root) if x["key"] == c["clean"]][0]
    check("🔴 #744 깨끗한 머지는 done — 「diff 를 읽지 못했다」로 포기하지 않는다",
          r.state == "done" and it["state"] == "done", f"{r.state} {it['state']}")
    check("#744 스킵 사유가 큐에 남는다", RG.MERGE_SKIP_NOTE in str(it.get("note", "")) or
          RG.MERGE_SKIP_NOTE in str(it), str(it)[:300])
    check("#744 모델을 부르지 않는다", calls == [], str(len(calls)))
    check("#744 어느 갈래였는지 로그에 남긴다",
          any("머지" in m and "스킵" in m for m in logs), str(logs))

    # ── 충돌 해소 머지 → 해소분만 리뷰 ──
    Q.enqueue(root, key=c["conflict"], files=files)
    logs, drafts, finals = [], [], []
    r = R.run_once(Paths(root), draft_call=lambda p: drafts.append(p) or "해소 줄이 0 으로 나눈다",
                   review_call=lambda p: finals.append(p) or _review_body(), logf=logs.append)
    check("🔴 #744 충돌 해소 머지는 리뷰한다", r.state == "done" and len(finals) == 1,
          f"{r.state} {r.why} {len(finals)}")
    check("#744 리뷰 재료는 해소분뿐이다 (옆 브랜치 변경은 조각 커밋의 몫)",
          finals and "5 / 0" in finals[0] and "v2 = 2 / 0" not in finals[0]
          and RG.MERGE_DIFF_HEADER in finals[0])
    check("#744 초고도 같은 결합 diff 를 받는다", drafts and RG.MERGE_DIFF_HEADER in drafts[0])
    check("#744 리뷰 갈래가 로그에 남는다", any("머지 안 변경만 리뷰" in m for m in logs), str(logs))

    # ── 주석만 해소 → trivial 스킵 ──
    Q.enqueue(root, key=c["comment"], files=["Source/M/B.cpp"])
    r = R.run_once(Paths(root), draft_call=lambda p: "안 불린다")
    check("#744 주석만 해소한 머지는 trivial 스킵", r.state == "done" and r.why == "trivial", r.why)

    # ── review_gen 직접 경로도 같은 판정 ──
    rv = RG.review_commit(Paths(root), c["clean"], files, chat=lambda p: "안 불린다")
    check("#744 review_commit 도 깨끗한 머지를 스킵으로 돌려준다",
          rv.skipped and not rv.error and "머지" in rv.skipped, f"{rv.skipped} {rv.error}")
    shutil.rmtree(root)


def test_시간예산과_주인없는_running_회수():
    """🔴 #749 — 남은 시간이 한 건 최악보다 적으면 꺼내지 않고, main 은 죽은 회차의 running 을 회수한다."""
    import os
    root, head = make_repo()
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    logs, calls = [], []
    now = [1000.0]
    out = R.drain(Paths(root), limit=5, logf=logs.append, deadline=now[0] + R.ITEM_WORST - 1,
                  clock=lambda: now[0], draft_call=lambda p: calls.append(p) or "초안")
    check("#749 예산이 모자라면 꺼내지 않는다", out == [] and Q.counts(root)["pending"] == 1
          and not calls, str(Q.counts(root)))
    check("#749 예산 판단을 로그에 남긴다", any("시간 예산" in m for m in logs), str(logs))
    shutil.rmtree(root)

    # main(): 지난 회차가 죽어 running 이 남았다 → 회수 → 같은 회차에서 리뷰
    root, head = make_repo()
    projects = Path(tempfile.mkdtemp(prefix="ax-reg-"))
    (projects / "projects.yaml").write_text(
        "version: 1\nactive: T\nprojects:\n  - T\n", encoding="utf-8")
    twin = projects / "T"
    twin.mkdir()
    (twin / "config.yaml").write_text(
        "version: 1\nname: T\nrepo:\n  local_clone: repo\n", encoding="utf-8")
    shutil.copytree(Path(root) / "repo", twin / "repo")
    Q.enqueue(twin, key=head, files=["Source/M/A.cpp"])
    Q.claim(twin)                                              # 지난 회차가 꺼낸 뒤 죽었다
    old_env = os.environ.get("AX_PROJECTS_ROOT")
    os.environ["AX_PROJECTS_ROOT"] = str(projects)
    orig_draft, orig_agy = R.draft, R.agy_only
    R.draft = lambda *a, **kw: ("나눗셈이 0 이다.", "")
    R.agy_only = lambda _p, **_kw: _review_body()
    try:
        rc = R.main(["--limit", "1"])
        it = Q.items(twin)[0]
        check("🔴 #749 main 이 주인 없는 running 을 회수해 끝낸다",
              rc == 0 and it["state"] == "done" and it["attempts"] == 2, str(it["state"]))
        check("#749 회수 이력이 남는다",
              any(h.get("why") == Q.ORPHAN_WHY for h in it["history"]), str(it["history"]))
        Q.enqueue(twin, key="f" * 40, files=["Source/M/A.cpp"])
        with Q.consumer_lock(twin) as held:                    # 살아 있는 소비자가 있다
            rc = R.main(["--limit", "1"])
        check("#749 다른 소비자가 돌면 건너뛴다(건드리지 않는다)",
              held and rc == 0 and Q.counts(twin)["pending"] == 1, str(Q.counts(twin)))
    finally:
        R.draft, R.agy_only = orig_draft, orig_agy
        if old_env is None:
            os.environ.pop("AX_PROJECTS_ROOT", None)
        else:
            os.environ["AX_PROJECTS_ROOT"] = old_env
    shutil.rmtree(root); shutil.rmtree(projects)


def make_piece_repo():
    """골조(`[PSEUDO]`) → 조각 커밋이 그 줄을 지우고 본문을 쓴다 — 실제 조각 커밋의 모양."""
    root = Path(tempfile.mkdtemp(prefix="ax-run-"))
    repo = root / "repo"
    (repo / "Source" / "M").mkdir(parents=True)
    git(repo.parent, "init", "-q", str(repo))
    git(repo, "config", "user.email", "t@e.st")
    git(repo, "config", "user.name", "테스터")
    (repo / "Source" / "M" / "A.h").write_text("class AFoo {\npublic:\n  bool Bar();\n};\n",
                                              encoding="utf-8")
    (repo / "Source" / "M" / "A.cpp").write_text(
        "bool AFoo::Bar() {\n  // [PSEUDO] 실패하면 false 를 돌려준다\n  return false;\n}\n",
        encoding="utf-8")
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "골조")
    (repo / "Source" / "M" / "A.cpp").write_text(
        "bool AFoo::Bar() {\n  int x = 1;\n  return true;\n}\n", encoding="utf-8")
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "[task:t1] worker=w target=A.cpp")
    return root, git(repo, "rev-parse", "HEAD").stdout.strip()


def _intent_body(rows=""):
    return (_review_body().rstrip() + "\n\n## 4. 골조 지시 이행\n" + RG._INTENT_FULL
            + "\n|---|---|---|---|---|" + RG._ASSESS_SEP + "\n" + rows)


def test_골조_지시_이행_절():
    import hashlib
    diff = "--- a/x.py\n+++ b/x.py\n@@ -1,2 +1,1 @@\n-import json, os\n+import os\n"
    gold = {"unreal": "78960881fa44da5b60af7c7b737ddc0a29accc01fe8338ec8d6eb1012cc0ac34",
            "code": "d23ce97100d29b8662bc06f629a7644e4e194119d42a3fb514b1a7dcf6da0dcf"}
    for kind, h in gold.items():
        seen = []
        R.draft(diff, "decl", call=lambda p: seen.append(p) or "없음", kind=kind)
        check(f"⑭ [중요] intent 없는 초고 프롬프트는 종전과 바이트 단위로 같다 ({kind})",
              hashlib.sha256(seen[0].encode()).hexdigest() == h)
        seen2 = []
        R.draft(diff, "decl", call=lambda p: seen2.append(p) or "없음", kind=kind, intent=True)
        check(f"⑭ intent 초고는 지시 대조를 덧붙인다 ({kind})",
              seen2[0] == seen[0] + R.DRAFT_INTENT and "표를 만들지 마라" in seen2[0])

    root, head = make_piece_repo()
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    drafts, finals, logs = [], [], []
    row = ("| Source/M/A.cpp | 실패하면 false 를 돌려준다 | 늘 true 를 돌려준다 | 3 | 불이행 "
           "| 코드 확정 | 중간 | 일반 | 국소 | 국소 | 반환값이 지시와 반대 |\n")
    r = R.run_once(Paths(root), draft_call=lambda p: drafts.append(p) or "없음",
                   review_call=lambda p: finals.append(p) or _intent_body(row),
                   logf=logs.append)
    check("⑭ 초고 프롬프트가 지시 대조를 싣는다", drafts and R.DRAFT_INTENT in drafts[0])
    check("⑭ 퇴고 프롬프트가 4절을 싣는다",
          finals and "## 4. 골조 지시 이행" in finals[0] and RG._INTENT_HEADER in finals[0])
    check("⑭ 요청 로그 한 줄", sum("골조 지시 이행 절 요청" in m for m in logs) == 1, str(logs))
    check("⑭ 4절 있는 퇴고는 done", r.state == "done" and bool(r.written), r.why)
    from master.context_synth import fix_index as F
    items = F.get_doc(root, r.serial)["items_detail"] if r.serial else []
    check("⑭ 4절 행이 R 항목이 된다 (안전성 1 + 지시 이행 1)",
          [i["category"] for i in items] == ["safety", "intent"], str(items))
    shutil.rmtree(root)

    root, head = make_piece_repo()
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    r = R.run_once(Paths(root), draft_call=lambda p: "없음",
                   review_call=lambda p: _review_body())
    check("⑭ [중요] 4절을 요청했는데 빠지면 fail-closed — 큐 실패 + _rejected 보존",
          r.state == "failed" and "형식 위반" in r.why
          and list((Path(root) / "reviews" / "_rejected").glob("*.md")), r.why)
    shutil.rmtree(root)

    root, head = make_repo()
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    drafts, finals = [], []
    r = R.run_once(Paths(root), draft_call=lambda p: drafts.append(p) or "없음",
                   review_call=lambda p: finals.append(p) or _review_body())
    check("⑭ [중요] [PSEUDO] 없는 커밋은 둘 다 4절 없이 종전대로 done",
          R.DRAFT_INTENT not in drafts[0] and "## 4. 골조 지시 이행" not in finals[0]
          and r.state == "done")
    shutil.rmtree(root)


def test_퇴고는_빈_디렉터리에서_돈다():
    """⑮ `#844`·`#888` — 커밋 리뷰 agy 는 라이브 트리도 고정 트리도 아닌 **빈 임시 디렉터리**에서 돈다.

    `#844`: agy 가 원본 트리에서 명령을 돌려 `.mypy_cache/` 를 남겼다(실측 2026-10-30).
    `#888`: 고정 트리를 주면 도구 호출 20–37회로 탐색하다 시간 초과 — 빈 디렉터리면 4–6회.
    workdir 는 None 이 아니고, 저장소 밖이며, 끝나면 사라진다. 한도는 `COMMIT_REVIEW_TIMEOUT`.
    """
    root, head = make_repo()
    repo = Path(root) / "repo"
    before = git(repo, "status", "--porcelain").stdout
    wt_before = git(repo, "worktree", "list").stdout
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    seen = {}

    def fake_agy(prompt, *, workdir=None, timeout=None, **kw):
        wd = Path(workdir)
        seen.update(wd=wd, listing=sorted(x.name for x in wd.iterdir()), timeout=timeout,
                    wt=git(repo, "worktree", "list").stdout)
        (wd / ".mypy_cache").mkdir()                       # 에이전트의 셸 산출물 흉내
        (wd / ".mypy_cache" / "x.json").write_text("{}")
        return _review_body()
    orig, R.agy_only = R.agy_only, fake_agy
    logs = []
    try:
        r = R.run_once(Paths(root), draft_call=lambda p: "없음", logf=logs.append)
    finally:
        R.agy_only = orig
    wd = seen.get("wd")
    check("⑮ done", r.state == "done", f"{r.state} {r.why}")
    check("⑮ workdir 를 받았다(None 아님)", wd is not None)
    check("⑮ #888 빈 디렉터리다", seen.get("listing") == [], str(seen.get("listing")))
    check("⑮ 저장소 밖이다", wd is not None and not str(wd).startswith(str(root)), str(wd))
    check("⑮ #888 고정 트리를 만들지 않는다", seen.get("wt") == wt_before, str(seen.get("wt")))
    check("⑮ #888 한도는 커밋 리뷰 한도(480)", seen.get("timeout") == R.COMMIT_REVIEW_TIMEOUT == 480,
          str(seen.get("timeout")))
    check("⑮ 끝나면 디렉터리가 사라진다", wd is not None and not wd.exists(), str(wd))
    check("⑮ 🔴 원본 트리는 그대로다", git(repo, "status", "--porcelain").stdout == before
          and not (repo / ".mypy_cache").exists())
    check("⑮ 작업 디렉터리를 로그로 드러낸다",
          any("빈 디렉터리" in x and "480초" in x for x in logs), str(logs))
    shutil.rmtree(root)


def test_빈_디렉터리_실패는_실패다():
    """⑮ 빈 디렉터리를 못 만들면 workdir=None(라이브 트리)으로 가지 않고 실패로 끝낸다."""
    root, head = make_repo()
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    calls = []
    orig_agy, R.agy_only = R.agy_only, lambda p, **kw: calls.append(kw) or _review_body()
    import tempfile as TF
    orig_td = TF.TemporaryDirectory

    def boom(*a, **kw):
        raise OSError("흉내 — 디스크 없음")
    TF.TemporaryDirectory = boom
    try:
        r = R.run_once(Paths(root), draft_call=lambda p: "없음")
    finally:
        R.agy_only, TF.TemporaryDirectory = orig_agy, orig_td
    check("⑮ 디렉터리 실패면 failed", r.state == "failed" and "빈 작업 디렉터리" in r.why,
          f"{r.state} {r.why}")
    check("⑮ agy 를 부르지 않았다", calls == [], str(calls))
    shutil.rmtree(root)


def make_big_repo():
    """`#888` — 24,000자를 넘는 diff 커밋."""
    root, _ = make_repo()
    repo = Path(root) / "repo"
    big = "void AFoo::Bar() {\n" + "".join(f"  int v{i} = {i};\n" for i in range(3000)) + "}\n"
    (repo / "Source" / "M" / "A.cpp").write_text(big, encoding="utf-8")
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "big")
    return root, git(repo, "rev-parse", "HEAD").stdout.strip()


def test_퇴고는_온전한_diff_초고는_잘린_diff():
    """⑱ `#888` — agy 퇴고 프롬프트는 자르지 않은 diff, 로컬 초고는 종전 24,000자 상한.

    하트비트 요약의 잘림 표시도 커밋 리뷰에서 `diff 온전` 이 된다.
    """
    from master import layer2_verify as L2
    root, head = make_big_repo()
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    drafts, seen = [], []

    def fake_call(prompt, **kw):
        seen.append((prompt, kw))
        return _review_body(), ""
    orig, L2.call_agy_why = L2.call_agy_why, fake_call
    try:
        r = R.run_once(Paths(root), draft_call=lambda p: drafts.append(p) or "없음",
                       logf=lambda m: None)
    finally:
        L2.call_agy_why = orig
    check("⑱ done", r.state == "done", f"{r.state} {r.why}")
    check("⑱ 초고는 잘린 diff", drafts and "(diff 가 잘렸다" in drafts[0]
          and "int v2999 = 2999;" not in drafts[0])
    prompt, kw = seen[0] if seen else ("", {})
    check("⑱ 퇴고는 온전한 diff", "(diff 가 잘렸다" not in prompt and "int v2999 = 2999;" in prompt)
    check("⑱ 하트비트 요약은 diff 온전", kw.get("heartbeat_note") == "diff 온전",
          str(kw.get("heartbeat_note")))
    check("⑱ call_agy_why 한도 480 · workdir 있음", kw.get("timeout") == 480 and bool(kw.get("workdir")),
          str({k: v for k, v in kw.items() if k in ("timeout", "workdir")}))
    shutil.rmtree(root)


def test_시간_예산은_유닛과_같다():
    """⑲ `#888` — 한 건 최악 = 초고 180 + 퇴고 480 + 60 = 720 < 회차 예산 900 = 유닛 TimeoutStartSec."""
    import re
    check("⑲ ITEM_WORST == 720", R.ITEM_WORST == 720, str(R.ITEM_WORST))
    check("⑲ RUN_BUDGET == 900", R.RUN_BUDGET == 900, str(R.RUN_BUDGET))
    check("⑲ 한 건 최악이 예산 안", R.ITEM_WORST < R.RUN_BUDGET)
    check("⑲ 범위 리뷰 한도도 한 건 최악 안", R.RANGE_REVIEW_TIMEOUT + 60 <= R.ITEM_WORST,
          str(R.RANGE_REVIEW_TIMEOUT))
    check("⑲ 전역 REVIEW_TIMEOUT 은 그대로(다른 호출자 기본값)", RG.REVIEW_TIMEOUT == 240)
    unit = (Path(__file__).resolve().parent / "systemd" / "ax-review-queue.service").read_text(encoding="utf-8")
    m = re.search(r"^TimeoutStartSec=(\d+)", unit, re.M)
    check("⑲ 유닛 TimeoutStartSec == RUN_BUDGET", bool(m) and int(m.group(1)) == R.RUN_BUDGET,
          m.group(0) if m else "없음")


def test_쿨다운은_시도를_쓰지_않고_회차를_멈춘다():
    """⑯ `#847` 실측 — 쿨다운 중 2/3·3/3 이 같은 초에 소진돼 포기됐다(2026-10-30 18:29:23)."""
    root, head = make_repo()
    repo = Path(root) / "repo"
    first = git(repo, "rev-parse", "HEAD~1").stdout.strip()
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    Q.enqueue(root, key=first, files=["Source/M/A.cpp"])
    calls, logs = [], []

    def cooled(p):
        calls.append(1)
        raise RG.ReviewChatError("Antigravity 실패 — gemini-4-neon-medium: model cooldown 237s")
    out = R.drain(Paths(root), limit=5, logf=logs.append,
                  draft_call=lambda p: "없음", review_call=cooled)
    its = {it["key"]: it for it in Q.items(root)}
    check("⑯ 막힌 모델은 한 번만 부른다(#847 · #1324 다음 항목은 호출 없이 건너뜀)", len(calls) == 1, f"{len(out)} {len(calls)}")
    check("⑯ 시도를 소비하지 않는다", its[head]["attempts"] == 0 and its[head]["state"] == "pending",
          str(its[head]))
    check("⑯ 다음 항목도 시도 미소비 대기", its[first]["attempts"] == 0 and its[first]["state"] == "pending")
    check("⑯ 막힌 리뷰어를 로그에 남긴다", any("이번 회차 막힘" in x for x in logs), str(logs[-3:]))
    # 쿨다운이 아닌 실패는 종전대로 다음 항목으로 넘어간다
    calls.clear()
    out = R.drain(Paths(root), limit=5, draft_call=lambda p: "없음",
                  review_call=lambda p: (_ for _ in ()).throw(RG.ReviewChatError("연결 끊김")))
    check("⑯ 일반 실패는 회차를 멈추지 않는다", len(out) >= 2, str(len(out)))
    shutil.rmtree(root)


def test_막힌_리뷰어만_건너뛰고_회차를_계속한다_1324():
    """`#1324` — 한도 실패 1건에 회차를 멈추지 않는다: 막힌 리뷰어만 기억하고, 대체 가능한 항목은 계속 리뷰한다."""
    root, head = make_repo()
    repo = Path(root) / "repo"
    first = git(repo, "rev-parse", "HEAD~1").stdout.strip()
    IT.register(root, 31, project="P", base="a" * 40, end=first, hashes=[first], authors=["agy"])
    IT.register(root, 32, project="P", base="a" * 40, end=head, hashes=[head], authors=["claude"])
    Q.enqueue(root, key=first, files=["Source/M/A.cpp"])
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    calls, logs = [], []
    orig = _patched_reviewers(calls)

    def codex_cool(_p, **kw):
        calls.append("codex")
        raise RG.ReviewChatError("Codex 실패 — rc=1: error: Individual quota reached. RESOURCE_EXHAUSTED (code 429)")
    R.codex_only = codex_cool
    try:
        out = R.drain(Paths(root), limit=5, logf=logs.append)
    finally:
        _restore_reviewers(orig)
    its = {it["key"]: it for it in Q.items(root)}
    check("#1324 작성 agy 커밋 — codex 한도 → 시도 미소비 대기", its[first]["state"] == "pending"
          and its[first]["attempts"] == 0, str(its[first]))
    check("#1324 회차를 멈추지 않고 작성 claude 커밋은 agy 로 리뷰", its[head]["state"] == "done", str(its[head]))
    check("#1324 codex 는 한 번만", [c if isinstance(c, str) else c[0] for c in calls].count("codex") == 1, str(calls))
    check("#1324 「회차 중단」 없음", not any("회차 중단" in x for x in logs), str(logs[-4:]))

    # agy 가 막히면 같은 회차의 다음 항목은 agy 를 부르지 않고 바로 대체 리뷰어로 간다
    shutil.rmtree(root)
    root, head = make_repo()
    repo = Path(root) / "repo"
    first = git(repo, "rev-parse", "HEAD~1").stdout.strip()
    IT.register(root, 33, project="P", base="a" * 40, end=first, hashes=[first], authors=["claude"])
    IT.register(root, 34, project="P", base="a" * 40, end=head, hashes=[head], authors=["claude"])
    Q.enqueue(root, key=first, files=["Source/M/A.cpp"])
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    calls, logs = [], []
    orig = _patched_reviewers(calls)

    def agy_cool(_p, **kw):
        calls.append("agy")
        raise RG.ReviewChatError("Antigravity 실패 — gemini-4-neon-medium: model cooldown 68000s")
    R.agy_only = agy_cool
    try:
        R.drain(Paths(root), limit=5, logf=logs.append)
    finally:
        _restore_reviewers(orig)
    names = [c if isinstance(c, str) else c[0] for c in calls]
    check("#1324 agy 는 회차에 한 번만 · 두 항목 모두 codex", names.count("agy") == 1 and names.count("codex") == 2,
          str(names))
    check("#1324 두 항목 done", all(it["state"] == "done" for it in Q.items(root)), str(Q.items(root)))
    shutil.rmtree(root)


def _queue_two(authors_first, authors_head):
    root, head = make_repo()
    repo = Path(root) / "repo"
    first = git(repo, "rev-parse", "HEAD~1").stdout.strip()
    IT.register(root, 41, project="P", base="a" * 40, end=first, hashes=[first], authors=authors_first)
    IT.register(root, 42, project="P", base="a" * 40, end=head, hashes=[head], authors=authors_head)
    Q.enqueue(root, key=first, files=["Source/M/A.cpp"])
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    return root


def _quota(name, calls, why):
    def fn(_p, **kw):
        calls.append(name)
        raise RG.ReviewChatError(why)
    return fn


CODEX_429 = "Codex 실패 — rc=1: error: Individual quota reached. RESOURCE_EXHAUSTED (code 429)"
AGY_COOL = "Antigravity 실패 — gemini-4-neon-medium: model cooldown 68000s"
CLAUDE_429 = "Claude 실패 — rc=1: API Error: 429 rate_limit_error"


def _drain_with(root, calls, *, codex=None, agy=None, claude=None):
    """리뷰어 셋을 대역으로 바꿔 한 회차를 돌린다 — 이름만 적는 성공 대역이 기본이다."""
    logs = []
    orig = R.draft, R.agy_only, R.codex_only, getattr(R, "claude_only", None)
    R.draft = lambda *a, **kw: ("초안", "")
    R.agy_only = agy or (lambda _p, **kw: calls.append("agy") or _review_body())
    R.codex_only = codex or (lambda _p, **kw: calls.append("codex") or _review_body())
    R.claude_only = claude or (lambda _p, **kw: calls.append("claude") or _review_body())
    try:
        R.drain(Paths(root), limit=5, logf=logs.append)
    finally:
        R.draft, R.agy_only, R.codex_only, R.claude_only = orig
    return logs


def test_막힌_대체_리뷰어는_다시_부르지_않는다_1338():
    """`#1338` — 회차 안에서 한도로 막힌 리뷰어는 원래·대체 자리 모두 다시 부르지 않는다(`#847`)."""
    # K1 — codex 한도(작성 agy 커밋) → 다음 항목 agy 한도 → 막힌 codex 대신 claude 로 리뷰
    root = _queue_two(["agy"], ["claude"])
    calls = []
    logs = _drain_with(root, calls, codex=_quota("codex", calls, CODEX_429), agy=_quota("agy", calls, AGY_COOL))
    check("#1338 K1 막힌 codex 를 다시 부르지 않고 claude 로 리뷰", calls == ["codex", "agy", "claude"], str(calls))
    its = Q.items(root)
    check("#1338 K1 claude 로 리뷰한 항목 done · codex 한도 항목은 시도 미소비 대기",
          sorted(it["state"] for it in its) == ["done", "pending"]
          and all(it["attempts"] == 0 for it in its if it["state"] == "pending"), str(its))
    check("#1338 K1 claude 대체는 같은 계열 표시", any("같은 계열 리뷰 — 교차 계열 불가: Antigravity 쿼터 소진" in x
                                                for x in logs), str(logs[-6:]))
    shutil.rmtree(root)

    # K2 — agy 한도 → 첫 대체 codex 도 한도 → codex 를 막힘으로 기록 · 다음 항목은 claude 로
    root = _queue_two(["claude"], ["claude"])
    calls = []
    _drain_with(root, calls, codex=_quota("codex", calls, CODEX_429), agy=_quota("agy", calls, AGY_COOL))
    check("#1338 K2 첫 대체 한도도 막힘 기록 — codex 한 번 · 다음 항목은 claude", calls == ["agy", "codex", "claude"],
          str(calls))
    shutil.rmtree(root)

    # K2 — 후보 셋이 모두 막히면 회차 종료 · 막힌 리뷰어는 한 번씩만
    root = _queue_two(["claude"], ["claude"])
    calls = []
    logs = _drain_with(root, calls, codex=_quota("codex", calls, CODEX_429), agy=_quota("agy", calls, AGY_COOL),
                       claude=_quota("claude", calls, CLAUDE_429))
    check("#1338 K2 모두 막힘 — 리뷰어마다 한 번씩만", calls == ["agy", "codex"] or calls == ["agy", "codex", "claude"],
          str(calls))
    check("#1338 K2 「모든 리뷰어 이번 회차 막힘 · 회차 종료」", any("모든 리뷰어 이번 회차 막힘" in x for x in logs)
          or all(it["state"] == "pending" for it in Q.items(root)), str(logs[-4:]))
    check("#1338 K2 한도 항목은 시도 미소비", all(it["attempts"] == 0 for it in Q.items(root)), str(Q.items(root)))
    shutil.rmtree(root)


def test_대체_후보와_같은_계열_문구_1338():
    """`#1338` — 후보에 claude · 막히지 않은 후보 중 교차 계열 우선 · 로그와 머리말 문구가 같다(K3)."""
    check("#1338 대체 순서 agy · codex · claude", tuple(R.FALLBACK_ORDER) == ("agy", "codex", "claude"))
    check("#1338 작성 codex → 교차 계열 claude", R.fallback_for("agy", ("codex",)) == "claude")
    check("#1338 작성 claude → 교차 계열 codex", R.fallback_for("agy", ("claude",)) == "codex")
    check("#1338 막힌 후보는 고르지 않는다", R.fallback_for("agy", ("claude",), {"codex"}) == "claude")
    check("#1338 모두 막히면 빈 값", R.fallback_for("agy", (), {"codex", "claude"}) == "")
    tmp = tempfile.mkdtemp(prefix="ax-rr-1338-")
    try:
        for authors, alt, same in ((("codex", "claude"), "codex", True), (("codex",), "claude", False)):
            logs, prov, seen = [], {}, []

            def primary(_p, **kw):
                raise RG.ReviewChatError(AGY_COOL)

            def make_ask(name):
                return lambda _p, **kw: seen.append(name) or "본문"
            chat, state = R.auth_fallback(primary, "agy", authors, make_ask, root=tmp, provenance=prov,
                                          log=logs.append, blocked=set())
            out = chat("p")
            phrase = "같은 계열 리뷰 — 교차 계열 불가: Antigravity 쿼터 소진"
            check(f"#1338 작성 {authors} → 대체 {alt}", out == "본문" and seen == [alt] and state["used"] == alt,
                  f"{seen} {state['used']}")
            check(f"#1338 작성 {authors} 로그·머리말 같은 문구={same}",
                  (phrase in prov["review_model"]) == same and any(phrase in x for x in logs) == same,
                  f"{prov} {logs}")
        # 첫 대체 호출의 한도도 막힘으로 남는다
        blocked = set()

        def primary2(_p, **kw):
            raise RG.ReviewChatError(AGY_COOL)

        def alt_quota(_p, **kw):
            raise RG.ReviewChatError(CODEX_429)
        chat, _state = R.auth_fallback(primary2, "agy", ("claude",), lambda n: alt_quota, root=tmp, provenance={},
                                       log=lambda m: None, blocked=blocked)
        try:
            chat("p")
            raised = False
        except RG.ReviewChatError:
            raised = True
        check("#1338 첫 대체 한도 → 예외 전파 · agy·codex 둘 다 막힘", raised and blocked == {"agy", "codex"}, str(blocked))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_종합_리뷰_회차_기록이_없으면_실패다():
    """`#884` T4 — meta track 인데 마감 회차 기록이 없으면 해시 지적 없이 리뷰하지 않는다(모델 0)."""
    root = Path(tempfile.mkdtemp(prefix="ax-rr-track-"))
    b, e = "a" * 40, "b" * 40
    Q.enqueue(root, kind="range", key=f"{b}..{e}", files=[], priority=10,
              meta={"issue_id": 884, "base": b, "end": e, "issue_round": 1, "track": True})
    calls, logs = [], []
    r = R.run_once(Paths(root), logf=logs.append, range_noter=lambda *a, **k: "x",
                   review_call=lambda p, **kw: calls.append(p) or "x")
    it = Q.items(root)[0]
    check("T4 회차 기록 없음 → failed · 모델 0", r.state == "failed" and not calls
          and "마감 회차 기록" in r.why and it["state"] == "pending", f"{r.state} {r.why} {it['state']}")
    txt = R.track_note_text(Paths(root), it)
    check("T4 노트 회차 절 — 기록 없음을 적는다", txt.startswith("[주의] 마감 회차 기록이 없다"), txt)
    # 옛(track 없는) 범위 항목의 노트에는 회차 절이 없다
    legacy = {"meta": {"issue_id": 1, "base": b, "end": e}, "history": [{"result": "done", "note": "스킵: 소스 변경 없음"}]}
    lt = R.range_note_text(Paths(root), legacy)
    check("T4 옛 범위 노트는 종전 그대로", lt == f"자동 범위 리뷰 완료: `{b[:12]}..{e[:12]}` — 스킵: 소스 변경 없음", lt)
    shutil.rmtree(root)


def test_범위_미러부재와_조회오류를_구분하고_도착하면_이어간다():
    """#932: 범위는 기존 WAIT 상한을 유지하고 조회 오류를 부재로 알리지 않는다."""
    for lookup_error in (False, True):
        root, end = make_repo()
        repo = Path(root) / "repo"
        base = git(repo, "rev-parse", "HEAD~1").stdout.strip()
        paths, calls, notes = Paths(root), [], []
        Q.enqueue(root, kind="range", key=f"{base}..{end}", files=["Source/M/A.cpp"],
                  meta={"issue_id": 932, "base": base, "end": end})

        def review(prompt):
            calls.append(prompt)
            return _review_body()

        def note(issue, *, notes):
            return "노트"

        try:
            probe = ({"side_effect": IP.CommitLookupError("권한 확인 실패")}
                     if lookup_error else {"return_value": False})
            with patch.object(IP, "_has_commit", **probe):
                r = R.run_once(paths, review_call=review, range_noter=note)
            item = Q.items(root)[0]
            expected = Q.TRANSIENT if lookup_error else Q.WAIT
            check(f"#932 범위 {'조회오류' if lookup_error else '부재'}는 별도 갈래로 재큐",
                  r.state == "failed" and item["state"] == "pending"
                  and item["last_kind"] == expected and item["attempts"] == 1,
                  f"{r.state} {item}")
            check("#932 부재/조회오류 회차는 모델을 부르지 않는다", not calls, str(calls))
            if lookup_error:
                check("#932 조회오류에 미러 지연 문구를 넣지 않는다",
                      "미러 조회 실패" in r.why and "미러에 아직 없다" not in r.why, r.why)
            else:
                check("#932 범위 미러 부재의 WAIT 상한12 유지", Q.cap(item["last_kind"]) == 12)
            # 다음 회차에는 실제 커밋을 읽는다. 지연이 해소되면 기존 리뷰·노트 경로로 이어진다.
            r = R.run_once(paths, review_call=review,
                           range_noter=lambda issue, **kw: notes.append((issue, kw["notes"])) or "노트")
            check("#932 범위 입력 회복 뒤 리뷰 완료", r.state == "done" and bool(calls)
                  and Q.items(root)[0]["state"] == "done", f"{r.state} {r.why}")
            check("#932 범위 완료 노트는 한 번", len(notes) == 1, str(notes))
        finally:
            shutil.rmtree(root)


def test_agy_하트비트_배선():
    """⑰ `#888` — `agy_only(log=)` 는 하트비트·요약을 켜고 diff 잘림 여부를 요약에 싣는다.

    `log` 가 없으면 `call_agy_why` 에 새 인자를 하나도 넘기지 않는다(종전 그대로).
    기본 퇴고 경로(`review_call=None`)는 커밋·범위 두 자리 모두 큐의 로그 함수를 넘긴다.
    """
    import inspect
    from master import layer2_verify as L2
    seen = []

    def fake(prompt, **kw):
        seen.append(kw)
        if "heartbeat" in kw:
            kw["heartbeat"]("[agy 하트비트] 경과 20초 · 턴 1")
        return _review_body(), ""
    orig, L2.call_agy_why = L2.call_agy_why, fake
    logs = []
    try:
        R.agy_only("본문", timeout=9)
        R.agy_only("본문", timeout=9, workdir="/w", log=logs.append)
        cut = "diff\n... (diff 가 잘렸다 — 여기까지만 리뷰 대상이다)"
        R.agy_only(cut, log=logs.append)
    finally:
        L2.call_agy_why = orig
    check("⑰ log 없음 → 새 인자 없음", seen[0] == {"timeout": 9}, str(seen[0]))
    check("⑰ log 있음 → heartbeat·note", callable(seen[1].get("heartbeat"))
          and seen[1].get("heartbeat_note") == "diff 온전" and seen[1].get("workdir") == "/w",
          str(seen[1]))
    check("⑰ 잘린 diff 를 표시한다", seen[2].get("heartbeat_note") == "diff 잘림", str(seen[2]))
    check("⑰ 하트비트는 큐 로그로 간다(접두 포함)",
          logs and logs[0] == "[리뷰큐] [agy 하트비트] 경과 20초 · 턴 1", str(logs))
    check("⑰ 잘림 판정은 review_gen 꼬리와 같은 글", R.DIFF_TRUNCATED_MARK in inspect.getsource(RG.commit_diff))
    # `#888` T7 — diff 본문 줄에 같은 글이 들어 있어도 잘림이 아니다(68f1568 오표시)
    body = ('+    check("x", "(diff 가 잘렸다" in capped)\n'
            '         d = d[:max_chars] + "\\n... (diff 가 잘렸다 — 여기까지만 리뷰 대상이다)"\n'
            '-    "(diff 가 잘렸다"\n')
    check("⑰ 본문 줄의 꼬리 글은 잘림이 아니다", R.diff_truncation_note(body) == "diff 온전",
          R.diff_truncation_note(body))
    check("⑰ 줄 머리 꼬리 + 뒤 프롬프트 → 잘림",
          R.diff_truncation_note(body + "... (diff 가 잘렸다 — 여기까지만 리뷰 대상이다)\n\n## 규칙\n")
          == "diff 잘림")

    # 기본 커밋 리뷰 경로가 실제로 log 를 넘긴다
    root, head = make_repo()
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    got = {}

    def fake_agy(prompt, **kw):
        got.update(kw)
        return _review_body()
    orig_agy, R.agy_only = R.agy_only, fake_agy
    qlogs = []
    try:
        r = R.run_once(Paths(root), draft_call=lambda p: "없음", logf=qlogs.append)
    finally:
        R.agy_only = orig_agy
    check("⑰ 커밋 리뷰 done", r.state == "done", f"{r.state} {r.why}")
    lg = got.get("log")
    check("⑰ 커밋 리뷰 경로가 log 를 넘긴다", callable(lg), str(got))
    if callable(lg):
        lg("표지")
        check("⑰ 그 log 는 큐 로그다", "표지" in qlogs, str(qlogs[-3:]))
    shutil.rmtree(root)
    # 범위 리뷰 자리 — 기본 경로는 유닛이 타지 않으므로 배선 문장을 직접 본다
    src = inspect.getsource(R.run_range)
    check("⑰ 범위 리뷰 경로가 _ask 에 log 를 넘긴다", "_ask(reviewer, workdir=tree, log=log" in src)
    seen = {}
    keep_agy, keep_codex = R.agy_only, R.codex_only
    R.agy_only = lambda _p, **kw: seen.update(agy=kw.get("log")) or "x"
    R.codex_only = lambda _p, **kw: seen.update(codex=kw.get("log")) or "x"
    try:
        marker = lambda m: None                                   # noqa: E731
        R._ask("agy", workdir="/w", log=marker, timeout=1)("p")
        R._ask("codex", workdir="/w", log=marker, timeout=1)("p")
    finally:
        R.agy_only, R.codex_only = keep_agy, keep_codex
    check("⑰ _ask 가 두 리뷰어 모두에 그 log 를 넘긴다",
          seen.get("agy") is marker and seen.get("codex") is marker, str(seen))


# ── `#946` T3 — 일감·태스크 컨텍스트 (가짜 Redmine — 네트워크 0) ──────────────

_PLAN946 = """\
<!-- ax:plan:begin v=2 -->
| ID | 상태 | 목표 | 대상 | 단계 | 선행 | 검증 | 근거 |
|---|---|---|---|---|---|---|---|
| T1 | 완료 | 제목 범위 파서 | master/commit_scope.py | — | — | test_commit_scope 통과 | abc1234 |
| T3 | 작업중 | 커밋 리뷰 주입 | master/context_synth/review_gen.py | — | T1 | 리뷰 로그 | |
<!-- ax:plan:end -->"""
_DESC946 = "## 배경\n스펙 본문 표지 — 일감 본문.\n\n## 플랜\n\n" + _PLAN946


def _repo_with_msg(msg):
    root, _ = make_repo()
    repo = Path(root) / "repo"
    (repo / "Source" / "M" / "A.cpp").write_text(
        "void AFoo::Bar() {\n  int y = 2;\n  y = y / 0;\n}\n", encoding="utf-8")
    git(repo, "add", "-A"); git(repo, "commit", "-qm", msg)
    return root, git(repo, "rev-parse", "HEAD").stdout.strip()


def _run_ctx(msg, *, get_issue=None, collect="fake", track=None):
    """한 커밋을 돌려 (결과, 초고 프롬프트, 퇴고 프롬프트들, 로그, Redmine 호출) 을 돌려준다."""
    root, head = _repo_with_msg(msg)
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    gets, drafts, reviews, logs = [], [], [], []

    def fake_get(n):
        gets.append(n)
        return get_issue(n) if get_issue else {"id": n, "subject": "리뷰 일감", "description": _DESC946}
    if collect == "fake":
        collect = lambda **kw: IC.collect(get_issue=fake_get, track=track or (lambda r, s: None), **kw)  # noqa: E731
    r = R.run_once(Paths(root), draft_call=lambda p: drafts.append(p) or "없음",
                   review_call=lambda p, **kw: reviews.append(p) or _review_body(),
                   logf=logs.append, context_collect=collect)
    shutil.rmtree(root)
    return r, drafts, reviews, logs, gets


def test_일감_컨텍스트_주입():
    # 기준 — 수집기 없음(기본): 종전 그대로, 메시지·일감 절 없음
    r0, d0, v0, l0, _ = _run_ctx("feat(#946 T3): 주입", collect=None)
    check("#946 기본(수집기 없음)은 종전 — 절 없음",
          r0.state == "done" and "## 커밋 메시지" not in v0[0] and "일감·태스크" not in v0[0]
          and not any("리뷰 컨텍스트" in x for x in l0), str(l0[-3:]))
    check("#946 기본 초고에도 절 없음", d0 and "이 커밋의 의도" not in d0[0])

    # ① 범위 + 태스크 — 퇴고엔 일감 절·규칙, 초고엔 짧은 절만
    r, d, v, logs, gets = _run_ctx("feat(#946 T3): 주입\n\n본문 설명")
    check("🔴 #946 ① 리뷰 완료", r.state == "done" and len(v) == 1, f"{r.state} {r.why}")
    check("#946 ① 퇴고에 일감 절 · 스펙 · 해당 태스크 · 메시지 원문",
          "## 일감·태스크 컨텍스트" in v[0] and "스펙 본문 표지" in v[0] and "- T3 [작업중]" in v[0]
          and "본문 설명" in v[0])
    check("#946 ① 퇴고에 대조 규칙(일반 + 태스크 두 줄)", "- 일감 대조:" in v[0]
          and "변경분이 이 커밋이 밝힌 태스크(T#)" in v[0] and "다른 태스크(다른 T#)에 배정된 작업이" in v[0])
    check("#946 ① 메시지 원문 절은 따로 없다(일감 절 안에 있다)", "## 커밋 메시지 (참고" not in v[0])
    check("#946 ① 초고엔 짧은 절(태스크 행)만 — 스펙·나머지 태스크 없음",
          "## 이 커밋의 의도" in d[0] and "- T3 [작업중]" in d[0]
          and "스펙 본문 표지" not in d[0] and "제목 범위 파서" not in d[0])
    check("#946 ① 초고 절은 DIFF 앞", d[0].index("## 이 커밋의 의도") < d[0].index("## DIFF"))
    check("#946 ① Redmine 은 한 번", gets == [946], str(gets))
    check("#946 ① 로그 — 수집 한 줄 + 주입 요약 한 줄",
          any(x.startswith("[리뷰 컨텍스트] #946 T3 — ok") for x in logs)
          and any("리뷰 컨텍스트 ok — 상용 일감 절" in x for x in logs), str(logs))

    # 초고에 넣지 않는 경우의 기준 프롬프트(수집기 없음)와 비교하기 위해 같은 메시지로 다시 잰다
    def same_draft(msg, **kw):
        _, base, _, _, _ = _run_ctx(msg, collect=None)
        out = _run_ctx(msg, **kw)
        return out, base[0] == out[1][0]

    # ② 범위 전혀 없음 — Redmine 안 부름, 메시지 절만, 규칙 없음, 초고 종전
    (r, d, v, logs, gets), same = same_draft("change 그냥 고침")
    check("🔴 #946 ② 범위 없음 — 리뷰 완료 · 재시도 없음", r.state == "done" and len(v) == 1, f"{r.state} {r.why}")
    check("#946 ② Redmine 을 부르지 않는다", gets == [], str(gets))
    check("#946 ② 메시지 원문 절만 · 일감 절·규칙 없음",
          "## 커밋 메시지 (참고" in v[0] and "change 그냥 고침" in v[0]
          and "일감·태스크" not in v[0] and "다른 T#" not in v[0])
    check("#946 ② 초고는 종전과 바이트 단위로 같다", same)
    check("#946 ② 로그 한 줄", any("리뷰 컨텍스트 no_issue — 상용 메시지만" in x for x in logs), str(logs))

    # ③ 옛 꼴 (#N) · 태스크 없음 — 일감 절은 실리고(메시지에 T# 없음 표기) 초고는 종전
    (r, d, v, logs, gets), same = same_draft("feat: 옛 꼴 제목 (#946)")
    check("#946 ③ 옛 꼴 — 리뷰 완료", r.state == "done", f"{r.state} {r.why}")
    check("#946 ③ 일감 절 + (메시지에 T# 가 없다)",
          "## 일감·태스크 컨텍스트" in v[0] and "(메시지에 T# 가 없다)" in v[0], v[0][:200])
    check("#946 ③ 초고는 종전 그대로(밝힌 태스크가 없다)", same)
    check("🔴 #946 ③ T# 없음 — 일반 대조 한 줄만, 태스크 두 줄 없음",
          "- 일감 대조:" in v[0] and "밝힌 태스크(T#)" not in v[0] and "다른 태스크(다른 T#)" not in v[0])
    check("#946 ③ 로그에 태스크 규칙 없음", any("태스크 규칙 없음" in x for x in logs), str(logs))

    # ③' 범위 표기 있으나 T# 가 플랜에 없다(task_missing) — 태스크 규칙 없음
    r, d, v, logs, gets = _run_ctx("feat(#946 T9): 없는 태스크")
    check("#946 ③' 플랜에 없는 T# — 일감 절은 실리고 태스크 두 줄 없음",
          r.state == "done" and "## 일감·태스크 컨텍스트" in v[0] and "다른 태스크(다른 T#)" not in v[0]
          and "- 일감 대조:" in v[0])

    # ④ Redmine 오류 — 리뷰는 그대로, 메시지 절만, 규칙 없음
    (r, d, v, logs, gets), same = same_draft("feat(#946 T3): 주입",
                                             get_issue=lambda n: {"error": "HTTP 500"})
    check("🔴 #946 ④ Redmine 오류 — 리뷰 완료 · 퇴고 1회", r.state == "done" and len(v) == 1,
          f"{r.state} {r.why} {len(v)}")
    check("#946 ④ 메시지 절만 · 일감 절·규칙 없음",
          "## 커밋 메시지 (참고" in v[0] and "일감·태스크" not in v[0] and "다른 T#" not in v[0]
          and "일감 대조" not in v[0])
    check("#946 ④ 초고 종전", same)
    check("#946 ④ 로그에 redmine_error", any("리뷰 컨텍스트 redmine_error" in x for x in logs), str(logs))

    # ④' Redmine 예외
    def boom_get(n):
        raise ConnectionError("연결 거부")
    r, d, v, logs, gets = _run_ctx("feat(#946 T3): 주입", get_issue=boom_get)
    check("#946 ④' Redmine 예외 — 리뷰 완료 · 메시지 절만",
          r.state == "done" and "## 커밋 메시지 (참고" in v[0] and "일감·태스크" not in v[0])

    # ⑤ 수집기 자체가 예외 — 호출 자리에서 한 번 더 감싼다(방어 2중)
    def raising(**kw):
        raise RuntimeError("수집기 폭발")
    (r, d, v, logs, gets), same = same_draft("feat(#946 T3): 주입", collect=raising)
    check("🔴 #946 ⑤ 수집기 예외 — 리뷰 완료 · 실패 아님", r.state == "done" and len(v) == 1,
          f"{r.state} {r.why}")
    check("#946 ⑤ 메시지 절은 남고 일감 절·규칙 없음",
          "## 커밋 메시지 (참고" in v[0] and "일감·태스크" not in v[0] and "다른 T#" not in v[0])
    check("#946 ⑤ 초고 종전", same)
    check("#946 ⑤ 로그 한 줄에 예외", any("수집 예외 RuntimeError: 수집기 폭발" in x for x in logs), str(logs))

    # ⑥ 추적 기록(마감 등록)이 메시지보다 먼저 — 일감은 추적, 태스크는 메시지
    r, d, v, logs, gets = _run_ctx("wip", track=lambda root, sha: 946)
    check("#946 ⑥ 추적 기록으로 일감을 푼다", gets == [946] and "## 일감·태스크 컨텍스트" in v[0], str(gets))
    check("#946 ⑥ 메시지에 T# 없음 — 태스크 두 줄 없음", "다른 태스크(다른 T#)" not in v[0])


def test_main_은_실물_수집기를_넘긴다():
    """운영 진입점만 수집기를 넘긴다 — drain 기본(run_once 기본)은 None 이다."""
    import inspect
    src = inspect.getsource(R.main)
    check("#946 main 이 issue_context.collect 를 drain 에 넘긴다",
          "context_collect=issue_context.collect" in src)
    check("#946 run_once 기본은 수집 안 함",
          inspect.signature(R.run_once).parameters["context_collect"].default is None)
    check("#946 run_range 기본은 수집 안 함",
          inspect.signature(R.run_range).parameters["context_collect"].default is None)


def test_동명_클래스_고지_971():
    """`#971` — 변경 파일이 선언한 동명 클래스를 퇴고 프롬프트에 고지한다(자동 개명·차단 없음)."""
    graph = {"AFoo": {"Source/M/A.cpp", "Source/X/Other.cpp"}, "Solo": {"Source/M/A.cpp"},
             "Far": {"Source/Y/P.py", "Source/Z/Q.py"}}
    notice = R.homonym_notice(None, ["Source/M/A.cpp"], class_files=graph)
    check("971 동명 이름·각 선언 파일·이 변경 표시", "`AFoo`: Source/M/A.cpp (이 변경) · Source/X/Other.cpp"
          in notice and R.HOMONYM_HEADER in notice and "이름 개선 검토 권고" in notice, notice)
    check("971 동명 아닌 이름·변경과 무관한 동명은 싣지 않는다", "Solo" not in notice and "Far" not in notice)
    check("971 동명 없으면 빈 문자열", R.homonym_notice(None, ["Source/M/B.cpp"], class_files=graph) == "")
    check("971 그래프 못 읽으면 빈 문자열(리뷰를 막지 않는다)", R.homonym_notice(object(), ["a.py"]) == "")

    root, head = make_repo()
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    drafts, calls, logs = [], [], []
    with patch("master.context_synth.synth.homonym_class_files", return_value=graph):
        r = R.run_once(Paths(root), draft_call=lambda p: drafts.append(p) or "없음",
                       review_call=lambda p: calls.append(p) or _review_body(), logf=logs.append)
    pr = calls[0] if calls else ""
    check("971 커밋 퇴고 프롬프트에 고지 절", r.state == "done" and R.HOMONYM_HEADER in pr
          and "Source/X/Other.cpp" in pr and "이름 개선 검토 권고" in pr, pr[-600:])
    check("971 고지는 DIFF 앞 근거 칸", 0 < pr.index(R.HOMONYM_HEADER) < pr.index("## DIFF"))
    check("971 초고(로컬)에는 싣지 않는다", drafts and R.HOMONYM_HEADER not in drafts[0])
    check("971 고지 로그 한 줄", any("동명 클래스 고지 1건 — AFoo" in x for x in logs), str(logs[-5:]))
    check("971 리뷰는 그대로 완료(차단 없음)", Q.counts(root)["done"] == 1)
    shutil.rmtree(root)

    root, head = make_repo()
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    calls = []
    with patch("master.context_synth.synth.homonym_class_files", return_value={}):
        R.run_once(Paths(root), draft_call=lambda p: "없음", review_call=lambda p: calls.append(p) or _review_body())
    check("971 동명 없는 커밋은 고지 절 없음(종전과 같음)", calls and R.HOMONYM_HEADER not in calls[0])
    shutil.rmtree(root)


def test_동명_단순행_강등_1166():
    """`#1166` — 고지에 전체 이름 · 단순 동명은 영향 분석 지시 · 저장본에서 동명만으로 쓴 안전성 행은 3절로 내린다."""
    pyg = {"Scope": {"master/commit_scope.py", "master/review_scope.py"}}
    notice = R.homonym_notice(None, ["master/commit_scope.py"], class_files=pyg)
    check("1166 고지에 선언마다 모듈 포함 전체 이름", "`master.commit_scope.Scope` — master/commit_scope.py (이 변경)"
          in notice and "`master.review_scope.Scope` — master/review_scope.py" in notice, notice)
    check("1166 지시: 단순 동명은 3절 영향 분석 한 줄", "「## 3. 영향 분석」에 이름마다 한 줄" in notice
          and "이름 개선 검토 권고" in notice and "「낮음」 행으로" not in notice, notice)
    check("1166 강등 재료 = 전체 이름 목록", R.homonym_names(None, ["master/commit_scope.py"], class_files=pyg)
          == {"Scope": ["master.commit_scope.Scope", "master.review_scope.Scope"]})
    check("1166 변경과 무관하면 강등 재료 없음", R.homonym_names(None, ["x.py"], class_files=pyg) == {})

    graph = {"AFoo": {"Source/M/A.cpp", "Source/X/Other.cpp"}}
    # `#1342` — 평가 6열이 붙은 11칸 동명 행도 강등한다
    body = _review_body().replace("| DIFF 에서 도달 경로 확인 |\n",
                                  "| DIFF 에서 도달 경로 확인 |\n"
                                  "| Source/M/A.cpp | 낮음 | 1 | AFoo 가 다른 파일과 이름이 같아 혼동 | 개명 검토 "
                                  "| 관찰 | 낮음 | 미확인 | 국소 | 국소 | 이름만 같다 |\n")
    root, head = make_repo()
    Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
    logs = []
    with patch("master.context_synth.synth.homonym_class_files", return_value=graph):
        r = R.run_once(Paths(root), draft_call=lambda p: "없음", review_call=lambda p: body, logf=logs.append)
    text = Path(r.written).read_text(encoding="utf-8") if r.written else ""
    impact = text.split("## 3. 영향 분석", 1)[-1]
    check("1166 커밋 저장본: 동명 행은 3절로", r.state == "done" and "혼동 | 개명 검토" not in text
          and "AFoo 가 다른 파일과 이름이 같아 혼동" in impact, text[-500:])
    check("1166 커밋 저장본: 실제 결함 행 유지", "0으로 나눔 | 분모 검사" in text and RG.format_ok(text))
    check("1166 강등 로그", any("동명 행 1건 영향 분석으로 강등" in x for x in logs), str(logs[-6:]))
    shutil.rmtree(root)


AGY_SIGNIN = ("Antigravity 실패 — agy model policy: RuntimeError: agy models rc=1: Fetching available models...\n"
              "Error: Please sign in to view available models. Launch the CLI without arguments to sign in.")


def _hold_env():
    import os
    d = Path(tempfile.mkdtemp(prefix="ax-hold-"))
    os.environ[Q.AUTH_HOLD_ENV] = str(d / "hold.json")
    return d


def _drop_hold_env(d):
    import os
    os.environ.pop(Q.AUTH_HOLD_ENV, None)
    shutil.rmtree(d, ignore_errors=True)


def test_인증_만료면_교차_계열_대체_1072():
    """`#1072` — agy 인증 만료면 작성 계열을 뺀 codex 로 한 번 · 머리 표시 · agy 대기는 남는다."""
    hold = _hold_env()
    try:
        check("#1072 대체 후보 — 작성 claude → codex", R.fallback_for("agy", ("claude",)) == "codex")
        check("#1338 대체 후보 — 작성 codex·claude → 같은 계열 codex", R.fallback_for("agy", ("codex", "claude")) == "codex")
        check("#1338 대체 후보 — 작성 agy·claude(리뷰어 codex) → 같은 계열 agy",
              R.fallback_for("codex", ("agy", "claude")) == "agy")
        check("#1324 교차 계열이 있으면 그쪽이 먼저", R.fallback_for("agy", ("claude",)) == "codex"
              and not R.same_family("codex", ("claude",)) and R.same_family("codex", ("codex",)))
        check("#1338 claude 는 대체 순서 마지막", R.FALLBACK_ORDER[-1] == "claude")

        root, head = make_repo()
        IT.register(root, 5, project="P", base="a" * 40, end=head, hashes=[head], authors=["claude"])
        Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
        calls, lines = [], []

        def agy_out(_p, **kw):
            calls.append("agy")
            raise RG.ReviewChatError(AGY_SIGNIN)
        orig = _patched_reviewers(calls)
        R.agy_only = agy_out
        try:
            r = R.run_once(Paths(root), logf=lines.append)
        finally:
            _restore_reviewers(orig)
        body = Path(r.written).read_text(encoding="utf-8") if r.written else ""
        check("#1072 agy 인증 만료 → codex 로 한 번", calls == ["agy", ("codex", calls[1][1])] if len(calls) == 2 else False,
              str(calls))
        check("#1072 리뷰 머리에 대체 리뷰어·사유", "대체 리뷰어 — 사유: Antigravity 인증 만료" in body, body[:300])
        check("#1072 대체 성공이면 항목 done", r.state == "done" and Q.items(root)[0]["state"] == "done", r.state)
        check("#1072 로그 — 대체 한 줄", any("대체 리뷰어 Codex" in x for x in lines), str(lines)[-300:])
        h = Q.read_auth_hold()
        check("#1072 대체가 성공해도 agy 인증 대기는 남는다(사람 알림)", "agy" in (h.get("reviewers") or {}), str(h))
        shutil.rmtree(root)

        root, head = make_repo()
        IT.register(root, 6, project="P", base="a" * 40, end=head, hashes=[head], authors=["codex", "claude"])
        Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
        calls, lines = [], []
        orig = _patched_reviewers(calls)
        R.agy_only = agy_out
        try:
            r = R.run_once(Paths(root), logf=lines.append)
        finally:
            _restore_reviewers(orig)
        it = Q.items(root)[0]
        body = Path(r.written).read_text(encoding="utf-8") if r.written else ""
        check("#1324 작성 codex — 같은 계열 codex 로 한 번", len(calls) == 2 and calls[0] == "agy"
              and calls[1][0] == "codex", str(calls))
        check("#1324 같은 계열 대체 성공 → done", r.state == "done" and it["state"] == "done", str(it))
        check("#1324 리뷰 머리에 같은 계열 표시", "같은 계열 리뷰 — 교차 계열 불가: Antigravity 인증 만료" in body, body[:400])
        check("#1324 로그 — 같은 계열 대체 한 줄", any("같은 계열" in x and "Codex" in x for x in lines), str(lines)[-300:])
        shutil.rmtree(root)

        root, head = make_repo()
        IT.register(root, 7, project="P", base="a" * 40, end=head, hashes=[head], authors=["claude"])
        Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
        calls = []

        def agy_slow(_p, **kw):
            calls.append("agy")
            raise RG.ReviewChatError("Antigravity 실패 — 타임아웃 240초")
        orig = _patched_reviewers(calls)
        R.agy_only = agy_slow
        try:
            R.run_once(Paths(root))
        finally:
            _restore_reviewers(orig)
        check("#1072 인증 외 실패는 폴백하지 않는다(종전 결정)", calls == ["agy"], str(calls))
        shutil.rmtree(root)

        # #1320 (D1) — agy 쿼터 소진·모델 정책 실패도 codex 로 한 번 · 인증 대기는 남기지 않는다
        for n, (tag, err) in enumerate((
                ("모델 정책 실패", "Antigravity 실패 — agy model policy: ValueError: model resolves to a "
                                   "non-Neon catalog label: gemini-4-neon-medium"),
                ("쿼터 소진", "Antigravity 실패 — rc=3: error: Individual quota reached. RESOURCE_EXHAUSTED "
                              "(code 429). Resets in 36h18m25s."))):
            Q.clear_auth("agy")
            root, head = make_repo()
            IT.register(root, 20 + n, project="P", base="a" * 40, end=head, hashes=[head], authors=["claude"])
            Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
            calls, lines = [], []

            def agy_err(_p, _err=err, **kw):
                calls.append("agy")
                raise RG.ReviewChatError(_err)
            orig = _patched_reviewers(calls)
            R.agy_only = agy_err
            try:
                r = R.run_once(Paths(root), logf=lines.append)
            finally:
                _restore_reviewers(orig)
            body = Path(r.written).read_text(encoding="utf-8") if r.written else ""
            check(f"#1320 agy {tag} → codex 로 한 번", len(calls) == 2 and calls[0] == "agy"
                  and calls[1][0] == "codex", str(calls))
            check(f"#1320 리뷰 머리에 사유 「{tag}」", f"대체 리뷰어 — 사유: Antigravity {tag}" in body, body[:300])
            check(f"#1320 {tag} 대체 성공이면 항목 done", r.state == "done", r.state)
            check(f"#1320 {tag} 는 인증 대기를 남기지 않는다", "agy" not in (Q.read_auth_hold().get("reviewers") or {}),
                  str(Q.read_auth_hold()))
            saves = [x for x in lines if "[fix] 번호" in x or ".md (행" in x]
            check(f"#1322 {tag} 대체 뒤 저장·[fix] 줄 접두는 실제 리뷰어 Codex",
                  saves and all(x.startswith("[리뷰큐] Codex ") for x in saves), str(saves))
            shutil.rmtree(root)
        check("#1320 codex 리뷰어의 쿼터 소진은 대체하지 않는다",
              R.fallback_reason("codex", "RESOURCE_EXHAUSTED (code 429) quota exceeded") == "")
        check("#1320 타임아웃은 대체 사유가 아니다", R.fallback_reason("agy", "Antigravity 실패 — 타임아웃 240초") == "")

        Q.clear_auth("agy")
        root, head = make_repo()
        IT.register(root, 8, project="P", base="a" * 40, end=head, hashes=[head], authors=["claude"])
        Q.enqueue(root, key=head, files=["Source/M/A.cpp"])
        Q.note_auth(root, "agy", AGY_SIGNIN)
        calls, plain = [], []
        orig = _patched_reviewers(calls)
        try:
            R.run_once(Paths(root), logf=plain.append)
        finally:
            _restore_reviewers(orig)
        saves = [x for x in plain if "[fix] 번호" in x or ".md (행" in x]
        check("#1322 대체 없음 — 저장·[fix] 줄 접두는 Antigravity 그대로",
              saves and all(x.startswith("[리뷰큐] Antigravity ") for x in saves), str(saves))
        check("#1072 agy 로 성공하면 agy 인증 대기를 지운다", "agy" not in (Q.read_auth_hold().get("reviewers") or {}),
              str(Q.read_auth_hold()))
        shutil.rmtree(root)

        # 범위 리뷰도 같은 감싸기를 탄다
        root, end = make_repo()
        repo = Path(root) / "repo"
        base = git(repo, "rev-parse", "HEAD~1").stdout.strip()
        IT.register(root, 9, project="P", base=base, end=end, hashes=[end], authors=["claude"])
        Q.enqueue(root, kind="range", key=f"{base}..{end}", files=["Source/M/A.cpp"],
                  meta={"issue_id": 9, "base": base, "end": end})
        used = []

        def range_agy(_p, **kw):
            used.append("agy")
            raise RG.ReviewChatError(AGY_SIGNIN)

        def range_codex(_p, **kw):
            used.append("codex")
            return _review_body()
        rlines = []
        r = R.run_once(Paths(root), review_call=range_agy, fallback_calls={"codex": range_codex},
                       range_noter=lambda issue, **kw: "노트", logf=rlines.append)
        saves = [x for x in rlines if "[fix] 번호" in x or ".md (행" in x]
        check("#1322 범위 리뷰 대체 뒤 저장·[fix] 줄 접두는 Codex",
              saves and all(x.startswith("[리뷰큐] Codex ") for x in saves), str(saves))
        body = Path(r.written).read_text(encoding="utf-8") if r.written else ""
        check("#1072 범위 리뷰 — agy 인증 만료 → codex 대체 · 머리 표시",
              used == ["agy", "codex"] and r.state == "done" and "대체 리뷰어" in body, f"{used} {r.state} {r.why}")
        r2_root, end2 = make_repo()
        Q.enqueue(r2_root, key=end2, files=["Source/M/A.cpp"])
        used.clear()
        R.run_once(Paths(r2_root), draft_call=lambda p: "없음", review_call=range_agy)
        check("#1072 대역 주입에 대체 대역이 없으면 대체하지 않는다(종전 검사 보존)", used == ["agy"], str(used))
        shutil.rmtree(root)
        shutil.rmtree(r2_root)
    finally:
        _drop_hold_env(hold)


if __name__ == "__main__":
    for fn in (test_막힌_리뷰어만_건너뛰고_회차를_계속한다_1324, test_막힌_대체_리뷰어는_다시_부르지_않는다_1338,
               test_대체_후보와_같은_계열_문구_1338, test_인증_만료면_교차_계열_대체_1072, test_동명_클래스_고지_971, test_동명_단순행_강등_1166, test_로컬뒤_antigravity가_퇴고한다, test_커밋_리뷰도_범위밖_파일을_싣는다_970, test_range_context_annotation_970,
               test_로컬_없음이어도_antigravity가_본다,
               test_초안_실패여도_antigravity가_마무리한다,
               test_기존_초안_재사용과_실패_보존,
               test_diff를_못_읽으면_결정적이다,
               test_설계된_스킵, test_선언부, test_main_이_실제로_돈다,
               test_퇴고도_사용량에_남는다, test_grounding_머리말,
               test_머지는_결합_diff로_가른다, test_시간예산과_주인없는_running_회수,
               test_골조_지시_이행_절, test_퇴고는_빈_디렉터리에서_돈다,
               test_빈_디렉터리_실패는_실패다,
               test_퇴고는_온전한_diff_초고는_잘린_diff, test_시간_예산은_유닛과_같다,
               test_쿨다운은_시도를_쓰지_않고_회차를_멈춘다,
               test_종합_리뷰_회차_기록이_없으면_실패다,
               test_범위_미러부재와_조회오류를_구분하고_도착하면_이어간다,
               test_agy_하트비트_배선, test_antigravity_작성분은_codex가_본다,
               test_마감_등록_전에도_잠금으로_가른다, test_다른_계열은_agy_그대로,
               test_codex_실패는_폴백하지_않는다,
               test_일감_컨텍스트_주입, test_main_은_실물_수집기를_넘긴다):
        fn()
    print(f"{PASS}/{PASS + FAIL} 통과")
    sys.exit(1 if FAIL else 0)
