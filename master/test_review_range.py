"""일감 범위 리뷰(`#879` T2) — 큐 `kind=range` · 합친 diff · 게시판 번호 · 주간 플랜 제외.

검증하는 것:

    ① range 등재는 key=<시작>..<끝> 과 meta(issue_id·base·end) 가 맞아야 한다
    ② 소비자가 **시작~끝 합친 diff** 를 한 번 리뷰한다 (중간 커밋 변경까지 들어간다)
    ③ 결과는 `reviews/_range/` — 파일명이 `*_<끝8>.md` 로 끝나지 않는다
       (색인기의 「이미 리뷰됨」 glob 과 `find_final_review` 가 커밋 리뷰로 오인하지 않게)
    ④ `fix_index` 가 R 번호를 주고 범위·일감을 싣는다 · 커밋 리뷰 번호와 겹치지 않는다
    ⑤ 주간 플랜 수집(작성자 디렉토리)에 범위 리뷰가 안 들어간다
    ⑥ 재시도 때 이미 게시된 범위 리뷰가 있으면 모델을 다시 부르지 않는다
    ⑦ 범위를 못 읽으면 **결정적** 실패로 1회에 멈춘다
    ⑧ 범위 프롬프트의 대상 이름 · 커밋 프롬프트는 그대로
    ⑨ (T4) 끝나면 그 일감에 노트 — 번호·범위·건수·링크·지적 표 · 절대 경로 없음
    ⑩ (T4) 노트 실패는 리뷰를 되돌리지 않고 다음 회차가 다시 남긴다(LLM 0)
    ⑫ 수정 기록 절 — 커밋 순서·본문 · 「사실로 받지 말 것」 단서 · 서명 줄 제외 · DIFF 앞
    ⑬ (#880) drain — 미러 미도착 range 는 회차당 1번 · 도착하면 다음 회차에 done·노트
    ⑪ (T4) 대역 없이 임시 루트로 돌면 실 Redmine 기본 경로를 타지 않는다 — 실측 누출의 재발 방지

실 LLM 을 부르지 않는다(review_call 주입). git 은 실제 임시 저장소다.
`.venv/bin/python master/test_review_range.py`
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from master.context_synth import fix_index as FX                  # noqa: E402
from master.context_synth import issue_context as IC              # noqa: E402
from master.context_synth import planner as PL                    # noqa: E402
from master.context_synth import review_gen as RG                 # noqa: E402
from master.context_synth import review_queue as Q                # noqa: E402
from master.context_synth import review_runner as R               # noqa: E402

PASS = FAIL = 0
NOTES: list = []


def noter(issue_id, *, notes):
    """[중요] 실 Redmine 대역 — 주입하지 않으면 소비자가 진짜 일감에 노트를 쓴다(2026-11-03 실측 누출)."""
    NOTES.append((issue_id, notes))
    return f"레드마인 #{issue_id} 갱신 (notes)"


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
        self.usage_log = Path(root) / "usage_log.jsonl"


def git(repo, *a):
    return subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True)


def make_repo():
    """init → c1(A.cpp) → c2(B.cpp). 범위 = init..c2."""
    root = Path(tempfile.mkdtemp(prefix="ax-range-"))
    repo = root / "repo"
    (repo / "Source" / "M").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    git(repo, "config", "user.email", "t@e.st")
    git(repo, "config", "user.name", "테스터")
    (repo / "Source" / "M" / "A.h").write_text("class AFoo {\npublic:\n  void Bar();\n};\n")
    (repo / "Source" / "M" / "A.cpp").write_text("void AFoo::Bar() {}\n")
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "init")
    base = git(repo, "rev-parse", "HEAD").stdout.strip()
    (repo / "Source" / "M" / "A.cpp").write_text("void AFoo::Bar() {\n  int x = 1 / 0;\n}\n")
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "c1")
    (repo / "Source" / "M" / "B.cpp").write_text("int Baz() { return 42; }\n")
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "c2", "-m", "본문 둘째 줄\n\nCo-Authored-By: X <x@x>")
    end = git(repo, "rev-parse", "HEAD").stdout.strip()
    return root, base, end


BODY = """### Source/M

## 1. 변경분 코딩 컨벤션
| 파일 | 항목 | 위반 내용 | 라인 | 심각도 | 발생 근거 | 평가 심각도 | 발생 가능성 | 영향 범위 | 수정 위험 | 판단 근거 |
|---|---|---|---|---|---|---|---|---|---|---|

## 2. 변경분 버그·안전성
| 파일 | 위험도 | 라인 | 설명 | 권장 수정 | 발생 근거 | 평가 심각도 | 발생 가능성 | 영향 범위 | 수정 위험 | 판단 근거 |
|---|---|---|---|---|---|---|---|---|---|---|
| Source/M/A.cpp | 높음 | 2 | 0으로 나눔 | 분모 검사 | 코드 확정 | 높음 | 일반 | 국소 | 국소 | DIFF 에서 도달 경로 확인 |

## 3. 영향 분석
런타임 오류 위험.
"""


def enqueue_range(root, base, end, issue=879, files=None):
    return Q.enqueue(root, kind="range", key=f"{base}..{end}", files=files or [],
                     meta={"issue_id": issue, "base": base, "end": end}, requester="test")


def test_enqueue_contract():
    root, base, end = make_repo()
    for name, kw in (("meta 없음", {}),
                     ("issue 없음", {"meta": {"base": base, "end": end}}),
                     ("key 와 meta 불일치", {"meta": {"issue_id": 1, "base": end, "end": base}})):
        try:
            Q.enqueue(root, kind="range", key=f"{base}..{end}", **kw)
            check(f"① {name} → 거절", False)
        except Q.ReviewQueueError:
            check(f"① {name} → 거절", True)
    it = enqueue_range(root, base, end)
    check("① 정상 등재 · meta 보존", it["state"] == "pending" and it["meta"]["issue_id"] == 879, str(it))
    again = enqueue_range(root, base, end)
    check("① 같은 범위 재등재는 그대로", again["id"] == it["id"] and Q.counts(root)["pending"] == 1)
    shutil.rmtree(root)


def test_run_range():
    root, base, end = make_repo()
    enqueue_range(root, base, end)
    calls = []
    r = R.run_once(Paths(root), range_noter=noter, review_call=lambda p, **kw: calls.append(p) or BODY)
    check("② 한 번 부른다", len(calls) == 1, str(len(calls)))
    p = calls[0] if calls else ""
    check("② 합친 diff — 두 커밋의 변경이 다 있다", "1 / 0" in p and "return 42" in p)
    check("⑧ 대상 이름이 범위다", f"일감 #879 범위 {base[:12]}..{end[:12]} (커밋 2건)" in p
          and "아래 범위(여러 커밋을 합친 diff)의" in p, p[:200])
    check("⑧ 선언부 근거가 실린다", "선언부" in p and "AFoo" in p)
    check("⑫ 수정 기록 — 커밋 순서대로 · 단서", "## 수정 기록 (참고" in p and "사실로 받지 말고" in p
          and 0 < p.find("c1") < p.find("### ", p.find("c1")) and "c2" in p
          and p.find("## 수정 기록") < p.find("## DIFF"), p[p.find("## 수정 기록"):][:300])
    check("⑫ 서명 줄은 뺀다", "Co-Authored-By" not in p)
    check("② done", r is not None and r.state == "done" and Q.counts(root)["done"] == 1,
          f"{r and r.state} {r and r.why}")
    w = Path(r.written)
    check("③ reviews/_range/ 에 저장", w.parent == Path(root) / "reviews" / "_range" and w.is_file(), str(w))
    check("③ 파일명이 _<끝8>.md 로 끝나지 않는다", not w.name.endswith(f"_{end[:8]}.md")
          and w.name.endswith(f"_issue879_{base[:8]}-{end[:8]}.md"), w.name)
    check("③ 커밋 리뷰 glob 에 안 걸린다",
          not list((Path(root) / "reviews").glob(f"*/*_{end[:8]}.md")))
    check("③ find_final_review 가 범위 리뷰를 커밋 리뷰로 안 본다",
          R.find_final_review(Paths(root), end) is None)
    text = w.read_text(encoding="utf-8")
    check("③ 머리말 — 범위·일감, 커밋 줄 없음",
          f"- 범위: `{base}..{end}`" in text and "- 일감: #879" in text and "- 커밋:" not in text)
    # ④ 번호
    check("④ R 번호", r.serial.startswith("R"), r.serial)
    doc = FX.get_doc(root, r.serial)
    check("④ get_doc 에 범위·일감", doc.get("ok") and doc.get("range_full") == f"{base}..{end}"
          and doc.get("issue_id") == 879 and doc.get("items") == 1, str({k: doc.get(k) for k in
                                                                         ("ok", "range_full", "issue_id", "items")}))
    check("④ serial_for_range", FX.serial_for_range(root, base, end) == r.serial)
    check("④ serial_for_commit(끝) 은 범위 리뷰가 아니다", FX.serial_for_commit(root, end) == "")
    # 커밋 리뷰가 따로 생겨도 번호가 갈린다
    Q.enqueue(root, key=end, files=["Source/M/B.cpp"])
    rc = R.run_once(Paths(root), range_noter=noter, draft_call=lambda p: "없음", review_call=lambda p, **kw: BODY)
    check("④ 끝 커밋의 커밋 리뷰도 생긴다(둘 다 유지)", rc.state == "done" and "reviews/테스터/" in rc.written,
          f"{rc.state} {rc.written}")
    check("④ 번호가 겹치지 않는다", rc.serial and rc.serial != r.serial, f"{rc.serial} {r.serial}")
    # ⑤ 주간 플랜
    authors = [d.name for d in PL.list_author_dirs(Path(root) / "reviews")]
    check("⑤ 주간 플랜 작성자 목록에 _range 없음", "_range" not in authors and "테스터" in authors, str(authors))
    # ⑥ 재시도
    Q.enqueue(root, kind="range", key=f"{base}..{end}", files=[],
              meta={"issue_id": 879, "base": base, "end": end})       # done 이면 생략
    data = Q._read(root)
    for it in data["items"]:
        if it["kind"] == "range":
            it["state"] = "pending"
    Q._write(root, data)
    again = []
    r2 = R.run_once(Paths(root), range_noter=noter, review_call=lambda p, **kw: again.append(p) or BODY)
    check("⑥ 기존 범위 리뷰가 있으면 모델 0회", not again and r2.state == "done", f"{len(again)} {r2.state}")
    it2 = [x for x in Q.items(root) if x["kind"] == "range"][0]
    check("⑥ 재사용 경로도 번호를 채운다(#881 R216-1)", r2.serial == r.serial
          and it2["meta"].get("serial") == r.serial, f"{r2.serial} {it2['meta'].get('serial')} {r.serial}")
    shutil.rmtree(root)


def test_bad_range_is_deterministic():
    root, base, end = make_repo()
    bogus = "0" * 40
    Q.enqueue(root, kind="range", key=f"{bogus}..{end}", files=[],
              meta={"issue_id": 879, "base": bogus, "end": end})
    r = R.run_once(Paths(root), range_noter=noter, review_call=lambda p, **kw: BODY)
    it = [x for x in Q.items(root) if x["kind"] == "range"][0]
    check("⑦ 범위 못 읽음 → failed", r.state == "failed", r.why)
    check("⑦ 결정적 갈래 → 1회에 abandoned", it["last_kind"] == Q.DETERMINISTIC
          and it["state"] == "abandoned", f"{it['last_kind']} {it['state']}")
    shutil.rmtree(root)


def test_end_not_yet_in_mirror_is_transient():
    root, base, end = make_repo()
    missing = "f" * 40
    Q.enqueue(root, kind="range", key=f"{base}..{missing}", files=[],
              meta={"issue_id": 879, "base": base, "end": missing})
    r = R.run_once(Paths(root), range_noter=noter, review_call=lambda p, **kw: BODY)
    it = [x for x in Q.items(root) if x["kind"] == "range"][0]
    check("⑦ 끝 커밋이 미러에 없음 → 대기(WAIT, #880) · pending 으로 재시도", r.state == "failed"
          and it["last_kind"] == Q.WAIT and it["state"] == "pending", f"{it['last_kind']} {it['state']}")
    shutil.rmtree(root)


def test_notify_issue():
    """T4 — 범위 리뷰가 끝나면 그 일감에 노트 · 실패는 다음 회차 재시도 · 대역 없으면 실 경로 차단."""
    root, base, end = make_repo()
    enqueue_range(root, base, end, issue=4242)
    NOTES.clear()
    r = R.run_once(Paths(root), range_noter=noter, review_call=lambda p, **kw: BODY)
    check("⑨ 노트 1건 · 그 일감", len(NOTES) == 1 and NOTES[0][0] == 4242, str(NOTES))
    text = NOTES[0][1] if NOTES else ""
    check("⑨ 노트에 번호·범위·건수·링크·지적", r.serial in text and f"`{base[:12]}..{end[:12]}`" in text
          and "지적 1건 (높음 1" in text and f"/reviews/{r.serial}?project=" in text
          and "Source/M/A.cpp:2" in text and "0으로 나눔" in text, text)
    check("⑨ 노트에 절대 경로 없음", str(root) not in text)
    it = [x for x in Q.items(root) if x["kind"] == "range"][0]
    check("⑨ meta.noted · serial", it["meta"].get("noted") is True and it["meta"].get("serial") == r.serial,
          str(it["meta"]))
    check("⑨ 재시도 스윕은 이미 남긴 것을 다시 안 남긴다",
          R.retry_range_notes(Paths(root), noter=noter) == 0 and len(NOTES) == 1)
    shutil.rmtree(root)

    # 실패 → 재시도
    root, base, end = make_repo()
    enqueue_range(root, base, end, issue=4243)
    NOTES.clear()
    bad = lambda issue_id, *, notes: "[주의] 레드마인 #4243 갱신 실패: 503"   # noqa: E731
    r = R.run_once(Paths(root), range_noter=bad, review_call=lambda p, **kw: BODY)
    it = [x for x in Q.items(root) if x["kind"] == "range"][0]
    check("⑩ 노트 실패 → 리뷰는 done · noted False · 사유", r.state == "done"
          and it["meta"].get("noted") is False and "503" in it["meta"].get("note_error", ""), str(it["meta"]))
    check("⑩ 다음 회차 스윕이 남긴다(LLM 0)", R.retry_range_notes(Paths(root), noter=noter) == 1
          and len(NOTES) == 1 and NOTES[0][0] == 4243)
    shutil.rmtree(root)

    # 대역 없음 + 임시 루트 → 실 Redmine 경로를 안 탄다
    root, base, end = make_repo()
    enqueue_range(root, base, end, issue=4244)
    import master.context_synth.review_runner as RR
    called = []
    orig = RR._default_range_noter
    RR._default_range_noter = lambda *a, **k: called.append(a) or "레드마인 갱신"
    try:
        R.run_once(Paths(root), review_call=lambda p, **kw: BODY)
    finally:
        RR._default_range_noter = orig
    it = [x for x in Q.items(root) if x["kind"] == "range"][0]
    check("⑪ 대역 없음·임시 루트 → 기본 noter 호출 0", not called and it["meta"].get("noted") is False
          and "등록된 트윈 루트가 아니다" in it["meta"].get("note_error", ""), str(it["meta"]))
    shutil.rmtree(root)


def test_drain_waits_across_runs():
    """`#880` T3 — 미러 미도착 항목은 **회차당 1번**만 시도되고, 커밋이 도착하면 다음 회차에 끝난다.

    실측 결함(2026-11-03 23:37): 같은 회차의 drain 이 즉시 3번 다시 꺼내 수 초 만에 abandoned.
    """
    root, base, end = make_repo()
    repo = Path(root) / "repo"
    # 끝 커밋을 미러에서 숨긴다 — 다른 클론에서 만든 커밋을 아직 fetch 안 한 상태
    other = Path(root) / "other"
    subprocess.run(["git", "clone", "-q", str(repo), str(other)], check=True, capture_output=True)
    git(other, "config", "user.email", "o@o"); git(other, "config", "user.name", "다른")
    (other / "Source" / "M" / "C.cpp").write_text("int C() { return 1 / 0; }\n")
    git(other, "add", "-A"); git(other, "commit", "-qm", "c3")
    new_end = git(other, "rev-parse", "HEAD").stdout.strip()
    Q.enqueue(root, kind="range", key=f"{end}..{new_end}", files=[],
              meta={"issue_id": 880, "base": end, "end": new_end})
    Q.enqueue(root, key=end, files=["Source/M/B.cpp"])            # 같은 회차에 커밋 항목도 하나
    NOTES.clear()
    calls = []
    kw = dict(range_noter=noter, draft_call=lambda p: "없음",
              review_call=lambda p, **k: calls.append(p) or BODY)
    rs = R.drain(Paths(root), limit=5, **kw)
    it = [x for x in Q.items(root) if x["kind"] == "range"][0]
    check("⑬ 1회차 — range 는 한 번만 꺼냈다", sum(1 for r in rs if r.item_id == it["id"]) == 1
          and it["attempts"] == 1 and it["state"] == "pending" and it["last_kind"] == Q.WAIT,
          f"{[r.item_id for r in rs]} {it['attempts']} {it['state']} {it['last_kind']}")
    check("⑬ 1회차 — 커밋 항목은 그대로 처리됐다", any(r.item_id == f"commit:{end}" and r.state == "done"
                                                 for r in rs))
    R.drain(Paths(root), limit=5, **kw)
    it = [x for x in Q.items(root) if x["kind"] == "range"][0]
    check("⑬ 2회차 — 아직 없음 · 시도 2 · 대기", it["attempts"] == 2 and it["state"] == "pending")
    # 색인기 fetch 가 도착했다
    git(repo, "fetch", "-q", str(other), "HEAD")
    n_before = len(calls)
    R.drain(Paths(root), limit=5, **kw)
    it = [x for x in Q.items(root) if x["kind"] == "range"][0]
    check("⑬ 3회차 — 도착 뒤 done · 모델 1회", it["state"] == "done" and len(calls) == n_before + 1,
          f"{it['state']} {len(calls) - n_before}")
    check("⑬ 일감 노트", NOTES and NOTES[-1][0] == 880 and it["meta"].get("noted") is True, str(NOTES[-1:]))
    shutil.rmtree(root)


def test_commit_prompt_unchanged():
    a = RG.build_prompt(diff="d", files=["x"], commit="abc")
    check("⑧ 커밋 프롬프트 — 범위 문구 없음", "여러 커밋을 합친" not in a and "수정 기록" not in a and "일감 #" not in a and "## 커밋 abc 의 변경 파일" in a
          and "아래 커밋의 **변경분만**" in a)


def test_verdict_contract():
    """`#884` T4 — 종합 리뷰 프롬프트·형식·판정 파싱. 지적이 없으면 종전과 바이트 단위로 같다."""
    kw = dict(diff="d", files=["x"], commit="abc", subject="일감 #1 범위 a..b", history="h")
    check("T4 collected 비면 바이트 동일", RG.build_prompt(**kw) == RG.build_prompt(**kw, collected=""))
    check("T4 collected_section — 지적·미검토 둘 다 없으면 빈 문자열", RG.collected_section([], []) == "")
    only_unc = RG.collected_section([], [{"sha": "a" * 40, "state": "skipped", "why": "w"}])
    check("#893 지적 0 · 미검토 1 → 미검토 목록은 남는다(표 없음)",
          "aaaaaaaaaaaa 생략 — w" in only_unc and "| 원 지적 |" not in only_unc, only_unc)
    pr = RG.build_prompt(**kw, collected=only_unc, verdict=False)
    check("#909 verdict=False → 판정 규칙·판정 절·해시 지적 절 없음",
          "해시별 지적 판정" not in pr and "해시별 리뷰 지적" not in pr, pr[-600:])
    check("#909 verdict=False → 미검토 목록은 참고 절로 실린다",
          "## 리뷰 없이 지나간 커밋 (참고)" in pr and "aaaaaaaaaaaa 생략" in pr)
    check("#909 verdict 생략 → 종전(bool(collected))과 같다",
          RG.build_prompt(**kw, collected=only_unc) == RG.build_prompt(**kw, collected=only_unc, verdict=True))
    sec = RG.collected_section([{"id": "R3-1", "commit": "c" * 40, "severity": "high", "file": "A.cpp",
                                 "line": "3", "description": "a | b\n줄"}],
                               [{"sha": "d" * 40, "state": "abandoned", "why": ""}])
    check("T4 collected_section — 표·칸 안 | 치환·포기 사유 미기록", "| R3-1 | cccccccccccc | 높음 | A.cpp:3 | a / b 줄 |" in sec
          and "- dddddddddddd 포기 — 사유 미기록" in sec, sec)
    p = RG.build_prompt(**kw, collected=sec)
    check("T4 collected → 판정 규칙·절·예시", "## 해시별 리뷰 지적" in p and "- 해시별 지적 판정:" in p
          and p.count("### 해시별 지적 판정") >= 2 and p.find("## 해시별 리뷰 지적") < p.find("## DIFF"))
    check("T4 format_ok — 판정 절 없으면 verdict=True 에서 거절", RG.format_ok(BODY)
          and not RG.format_ok(BODY, verdict=True))
    vb = BODY + "\n### 해시별 지적 판정\n| 원 지적 | 판정(남음/해소) | 근거(파일:라인) |\n|---|---|---|\n" \
        "| R3-1 | 남음 | A.cpp:3 |\n| r3-2 | 해소 (뒤 커밋) | A.cpp:9 |\n| R3-1 | 해소 | 중복 |\n"
    check("T4 format_ok — 판정 절 있으면 통과", RG.format_ok(vb, verdict=True))
    v = RG.parse_verdicts(vb)
    check("T4 parse_verdicts — 번호 정규화·판정 접두·첫 행 우선", v == {"R3-1": ("남음", "A.cpp:3"),
                                                              "R3-2": ("해소", "A.cpp:9")}, str(v))
    check("T4 판정 표는 소비자 행으로 안 센다", RG.parseable_rows(vb) == RG.parseable_rows(BODY) == 1)
    check("T4 parse_verdicts — 절 없으면 빈 사전", RG.parse_verdicts(BODY) == {})
    for marker in ("`", "*", "**", "_", "__", "***`", "_ `"):
        for verdict in ("남음", "해소"):
            raw = f"{marker}{verdict}{marker[::-1]}"
            decorated = f"### 해시별 지적 판정\n| R3-1 | {raw} | A.cpp:3 |\n"
            got = RG.parse_verdicts(decorated)
            check(f"#894 꾸밈 판정 {raw}", got == {"R3-1": (verdict, "A.cpp:3")}, str(got))
    decorated = ("### 해시별 지적 판정\n"
                 "| r3-1 | `남음` (최종 코드) | A.cpp:3 |\n"
                 "| R3-2 | **해소** (뒤 커밋) | A.cpp:9 |\n"
                 "| R3-3 | **판단 불가** | A.cpp:10 |\n"
                 "| R3-4 | | A.cpp:11 |\n"
                 "| R3-1 | 해소 | 중복 |\n"
                 "### 다른 절\n| R3-5 | 남음 | 다른 절 |\n")
    got = RG.parse_verdicts(decorated)
    check("#894 꾸민 접두 설명·번호 정규화·첫 행 우선", got.get("R3-1") == ("남음", "A.cpp:3")
          and got.get("R3-2") == ("해소", "A.cpp:9"), str(got))
    check("#894 미지 판정 꾸밈 원문 보존", got.get("R3-3") == ("**판단 불가**", "A.cpp:10"), str(got))
    check("#894 빈 판정 보존", got.get("R3-4") == ("", "A.cpp:11"), str(got))
    check("#894 다음 절의 행 제외", "R3-5" not in got, str(got))
    collected = [{"id": f"R3-{i}", "severity": "high", "file": "A.cpp", "line": str(i),
                  "description": "지적"} for i in (1, 2)]
    # 회차 조회만 대역으로 둔다. 실제 파서→노트 집계 경로를 쓰며 LLM·Redmine·Git 은 호출하지 않는다.
    with patch.object(R, "track_round", return_value={"round": 1, "hashes": []}):
        note = R.track_note_text(Paths("unused"), {"meta": {"collected": collected}}, body=decorated)
    check("#894 꾸민 판정의 소비자 집계", "해시별 지적 판정 — 남음 1 · 해소 1 · 판정 없음 0" in note, note)


_PLAN = """\
<!-- ax:plan:begin v=2 -->
| ID | 상태 | 목표 | 대상 | 단계 | 선행 | 검증 | 근거 |
|---|---|---|---|---|---|---|---|
| T1 | 완료 | 첫 조각 | Source/M/A.cpp | — | — | 빌드 | |
| T2 | 작업중 | 둘째 조각 | Source/M/B.cpp | — | T1 | 빌드 | |
<!-- ax:plan:end -->"""


def make_scoped_repo(msgs=("feat(#879 T1): 첫 조각", "wip 정리", "fix(#879 T2): 둘째 조각")):
    """init → 커밋 셋(기본: `feat(#879 T1)` → 범위 없는 커밋 → `fix(#879 T2)`). 범위 = init..끝."""
    root = Path(tempfile.mkdtemp(prefix="ax-range-ctx-"))
    repo = root / "repo"
    (repo / "Source" / "M").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    git(repo, "config", "user.email", "t@e.st")
    git(repo, "config", "user.name", "테스터")
    (repo / "Source" / "M" / "A.cpp").write_text("void F() {}\n")
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "init")
    base = git(repo, "rev-parse", "HEAD").stdout.strip()
    for i, msg in enumerate(msgs):
        (repo / "Source" / "M" / f"F{i}.cpp").write_text(f"int G{i}() {{ return {i} / 0; }}\n")
        git(repo, "add", "-A"); git(repo, "commit", "-qm", msg)
    end = git(repo, "rev-parse", "HEAD").stdout.strip()
    return root, base, end


def _range_ctx(collect, *, issue=879, msgs=None):
    root, base, end = make_scoped_repo(*(() if msgs is None else (msgs,)))
    enqueue_range(root, base, end, issue=issue)
    prompts, logs = [], []
    r = R.run_once(Paths(root), range_noter=noter, logf=logs.append, context_collect=collect,
                   review_call=lambda p, **kw: prompts.append(p) or BODY)
    shutil.rmtree(root)
    return r, prompts, logs


def _norm(prompt):
    """임시 저장소마다 달라지는 커밋 해시를 지운다(같은 초에 만들지 않으면 해시가 다르다)."""
    import re
    return re.sub(r"\b[0-9a-f]{7,40}\b", "<h>", prompt)


def test_range_issue_context():
    """`#946` T4 — 범위 리뷰에 스펙 · 플랜 표 · 커밋별 T# 대응. 가짜 Redmine(네트워크 0)."""
    gets = []

    def fake_get(n):
        gets.append(n)
        return {"id": n, "subject": "범위 일감", "description": "## 배경\n범위 스펙 표지.\n\n## 플랜\n\n" + _PLAN}

    def collect(**kw):
        return IC.collect(get_issue=fake_get, track=lambda r, s: None, **kw)
    r, p, logs = _range_ctx(collect)
    check("🔴 #946 T4 범위 리뷰 완료", r.state == "done" and len(p) == 1, f"{r.state} {r.why}")
    check("#946 T4 일감은 큐 meta 의 번호(given)", gets == [879], str(gets))
    check("#946 T4 스펙 · 플랜 표 전체",
          "범위 스펙 표지" in p[0] and "- T1 [완료] 목표: 첫 조각" in p[0]
          and "- T2 [작업중] 목표: 둘째 조각" in p[0])
    check("#946 T4 커밋별 T# 대응(범위 없는 커밋은 —)",
          "[T1] feat(#879 T1): 첫 조각" in p[0] and "[—] wip 정리" in p[0]
          and "[T2] fix(#879 T2): 둘째 조각" in p[0], p[0][-1500:])
    check("#946 T4 범위 변형 대조 규칙(일반 + 태스크 두 줄)", "- 일감 대조:" in p[0]
          and "이 범위의 커밋들이(커밋별 T#) 밝힌 태스크" in p[0]
          and "다른 태스크(다른 T#)에 배정된 작업이" in p[0])
    check("#946 T4 수정 기록 절은 그대로", "## 수정 기록 (참고" in p[0])
    check("#946 T4 로그 한 줄", any("범위 #879 리뷰 컨텍스트 ok — 일감 절" in x and "커밋 3건" in x
                                  for x in logs), str(logs))

    # 범위 안 어느 커밋도 그 일감의 T# 를 밝히지 않았다(옛 꼴 · 다른 일감의 T#) — 태스크 두 줄 없음
    rn, pn, logsn = _range_ctx(collect, msgs=("feat: 옛 꼴 (#879)", "wip 정리", "fix(#12 T1): 다른 일감"))
    check("🔴 #946 T4 T# 없는 범위 — 일감 절·플랜 표는 싣고 일반 한 줄만",
          rn.state == "done" and "범위 스펙 표지" in pn[0] and "- 일감 대조:" in pn[0]
          and "밝힌 태스크(T#)" not in pn[0] and "다른 태스크(다른 T#)" not in pn[0])
    check("#946 T4 T# 없는 범위 — 커밋별 대응은 모두 —", "[—] feat: 옛 꼴 (#879)" in pn[0]
          and "[—] fix(#12 T1): 다른 일감" in pn[0], pn[0][-800:])
    check("#946 T4 T# 없는 범위 로그", any("태스크 규칙 없음" in x for x in logsn), str(logsn))

    # 기준 — 수집기 없음(기본)
    r0, p0, logs0 = _range_ctx(None)
    check("#946 T4 기본은 종전 — 일감 절·규칙 없음",
          r0.state == "done" and "일감·태스크" not in p0[0] and "다른 T#" not in p0[0]
          and not any("리뷰 컨텍스트" in x for x in logs0))

    # Redmine 오류 — 리뷰는 그대로, 프롬프트는 기본과 같다
    def err_collect(**kw):
        return IC.collect(get_issue=lambda n: {"error": "HTTP 503"}, track=lambda r, s: None, **kw)
    r1, p1, logs1 = _range_ctx(err_collect)
    check("🔴 #946 T4 Redmine 오류 — 리뷰 완료 · 프롬프트는 기본과 같다",
          r1.state == "done" and len(p1) == 1 and _norm(p1[0]) == _norm(p0[0]), f"{r1.state} {r1.why}")
    check("#946 T4 Redmine 오류 로그", any("리뷰 컨텍스트 redmine_error — 일감 절 없음" in x for x in logs1),
          str(logs1))

    # 수집기 예외 — 호출 자리에서 삼킨다
    def raising(**kw):
        raise RuntimeError("범위 수집기 폭발")
    r2, p2, logs2 = _range_ctx(raising)
    check("🔴 #946 T4 수집기 예외 — 리뷰 완료 · 프롬프트는 기본과 같다",
          r2.state == "done" and p2 and _norm(p2[0]) == _norm(p0[0]), f"{r2.state} {r2.why}")
    check("#946 T4 예외 로그", any("수집 예외 RuntimeError: 범위 수집기 폭발" in x for x in logs2), str(logs2))


def test_range_excluded_files_970():
    """`#970` (R422-2) — 범위 리뷰도 리뷰 범위 밖 파일 이름을 프롬프트에 싣는다."""
    root, base, _ = make_repo()
    repo = root / "repo"
    (repo / "tests").mkdir()
    (repo / "tests" / "cfg.json").write_text('{"jobs": 8}\n')
    (repo / "Source" / "M" / "B.cpp").write_text("int Baz() { return 7; }\n")
    git(repo, "add", "-A"); git(repo, "commit", "-qm", "c3 — tests/cfg.json 추가")
    end = git(repo, "rev-parse", "HEAD").stdout.strip()
    enqueue_range(root, base, end, issue=970)
    seen = []
    R.run_once(Paths(root), range_noter=lambda issue_id, *, notes: "ok",
               review_call=lambda p, **kw: seen.append(p) or BODY)
    pr = seen[0] if seen else ""
    check("970 범위 프롬프트에 범위 밖 파일 절", "## 리뷰 범위 밖 파일" in pr and "- tests/cfg.json" in pr,
          pr[-600:])
    shutil.rmtree(root)


def test_range_note_retry_cap():
    """`#969` 7 (R222-2) — 영구 실패하는 범위 노트는 상한까지만 다시 남긴다(종전: 회차마다 무한 재시도)."""
    root, base, end = make_repo()
    enqueue_range(root, base, end, issue=4249)
    calls = []
    bad = lambda issue_id, *, notes: calls.append(issue_id) or "[주의] 레드마인 #4249 갱신 실패: 404"   # noqa: E731
    R.run_once(Paths(root), range_noter=bad, review_call=lambda p, **kw: BODY)
    logs = []
    for _ in range(R.RANGE_NOTE_TRIES + 3):
        R.retry_range_notes(Paths(root), noter=bad, logf=logs.append)
    it = [x for x in Q.items(root) if x["kind"] == "range"][0]
    check("7 시도 횟수는 상한에서 멈춘다", len(calls) == R.RANGE_NOTE_TRIES, f"{len(calls)} {it['meta']}")
    check("7 포기 표시와 사유가 남는다", it["meta"].get("note_gave_up") is True
          and "404" in it["meta"].get("note_error", ""), str(it["meta"]))
    check("7 포기 로그는 한 번", sum("포기" in m for m in logs) == 1, str(logs))
    shutil.rmtree(root)


def test_range_homonym_notice_971():
    """`#971` — 범위 리뷰 프롬프트에도 동명 클래스 고지가 실린다(자동 개명·차단 없음)."""
    root, base, end = make_repo()
    enqueue_range(root, base, end)
    graph = {"AFoo": {"Source/M/A.cpp", "Source/X/Other.cpp"}}
    calls = []
    with patch("master.context_synth.synth.homonym_class_files", return_value=graph):
        r = R.run_once(Paths(root), range_noter=noter, review_call=lambda p, **kw: calls.append(p) or BODY)
    p = calls[0] if calls else ""
    check("971 범위 프롬프트에 고지 절", R.HOMONYM_HEADER in p
          and "`AFoo`: Source/M/A.cpp (이 변경) · Source/X/Other.cpp" in p and "이름 개선 검토 권고" in p,
          p[-600:])
    check("971 범위 리뷰는 그대로 완료", r is not None and r.state == "done", f"{r and r.state}")
    shutil.rmtree(root)


def test_range_drops_python_conventions_1184():
    """#1184 — 범위 리뷰도 저장 직전에 code 프로젝트의 .py 컨벤션 행을 지운다(C++ 행·안전성 행은 그대로)."""
    root, base, end = make_repo()
    enqueue_range(root, base, end)
    body = BODY.replace("|---|---|---|---|---|\n\n## 2.", "|---|---|---|---|---|\n"
                        "| master/a.py | 공백 | 쉼표 뒤 공백 | 3 | 낮음 |\n"
                        "| Source/M/A.cpp | 네이밍 | bFlag 접두 누락 | 1 | 낮음 |\n\n## 2.", 1)
    with patch.object(RG, "review_kind", lambda paths: "code"), \
            patch.object(RG, "review_source_files", lambda paths, files: list(files)):
        r = R.run_once(Paths(root), range_noter=noter, review_call=lambda p, **kw: body)
    text = Path(r.written).read_text(encoding="utf-8") if r and r.written else ""
    check("#1184 범위 리뷰 저장본에 .py 컨벤션 행 없음", text and "쉼표 뒤 공백" not in text, r and r.state)
    check("#1184 C++ 컨벤션·안전성 행 유지 · 헤더 유지", "bFlag 접두 누락" in text and "0으로 나눔" in text
          and RG._CONV_HEADER in text and RG.format_ok(text))
    shutil.rmtree(root, ignore_errors=True)


def test_range_demotes_homonym_rows_1166():
    """#1166 — 범위 리뷰도 저장 직전에 동명만으로 쓴 안전성 행을 영향 분석으로 내린다(결함 행은 그대로)."""
    root, base, end = make_repo()
    enqueue_range(root, base, end)
    graph = {"AFoo": {"Source/M/A.cpp", "Source/X/Other.cpp"}}
    row = "| Source/M/A.cpp | 낮음 | 1 | AFoo 동명 — 이름 혼동 가능 | 개명 검토 |\n"
    i = BODY.index("0으로 나눔")
    j = BODY.index("\n", i) + 1
    body = BODY[:j] + row + BODY[j:]
    with patch("master.context_synth.synth.homonym_class_files", return_value=graph):
        r = R.run_once(Paths(root), range_noter=noter, review_call=lambda p, **kw: body)
    text = Path(r.written).read_text(encoding="utf-8") if r and r.written else ""
    check("#1166 범위 저장본: 동명 행이 표에서 빠지고 3절에", text and "이름 혼동 가능 | 개명 검토" not in text
          and RG.HOMONYM_DEMOTED in text, text[-500:])
    check("#1166 범위 저장본: 결함 행·형식 유지", "0으로 나눔" in text and RG.format_ok(text, verdict=False))
    shutil.rmtree(root, ignore_errors=True)


def main() -> int:
    for fn in (test_range_homonym_notice_971, test_enqueue_contract, test_run_range, test_bad_range_is_deterministic,
               test_end_not_yet_in_mirror_is_transient, test_notify_issue,
               test_drain_waits_across_runs,
               test_commit_prompt_unchanged, test_verdict_contract,
               test_range_issue_context, test_range_note_retry_cap, test_range_excluded_files_970,
               test_range_drops_python_conventions_1184, test_range_demotes_homonym_rows_1166):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_review_range: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
