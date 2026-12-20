"""수정 항목 색인 (`#627`) — 리뷰·플랜 번호와 항목 결정.

검증하는 것:

    ① 번호는 시간순으로 붙고 다시 훑어도 바뀌지 않는다 (멱등)
    ② [중요] 리뷰가 `_archive/` 로 **옮겨져도 같은 번호**다 — 번호는 커밋에 묶인다
    ③ 헤더 없는 리뷰도 파일명 8자로 같은 커밋에 묶인다
    ④ 사라진 문서는 번호를 지우지 않고 `missing` — 돌아오면 풀린다
    ⑤ [중요] 요약(8103 에 그대로 나간다)에 **본문·지적 설명·소스 경로가 없다**
    ⑥ 항목 결정 — 형식·범위·상태 거절은 `ok:false` + 사유
    ⑦ 플랜 결정은 MD frontmatter `status` 를 원전 값(acted/dismissed/pending)으로 맞춘다
    ⑧ [중요] 깨진 색인은 **덮지 않는다** (덮으면 번호가 다시 매겨진다)
    ⑨ 동시에 훑어도 번호가 겹치지 않는다 (파일 잠금)
    ⑩ 「4. 골조 지시 이행」 행도 R 항목이다 — 분류 intent · 불이행=mid · 골조 모순=low (`#815` ④)
    ⑬ 평가 6열 행의 우선순위·평가 근거 · 요약 집계 · 우선순위 필터 · 옛 리뷰 미평가 (`#1342`)

`.venv/bin/python master/test_fix_index.py`
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master.context_synth import fix_index as F                   # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


SECRET_DESC = "비밀설명_널역참조"
SECRET_PATH = "Source/NS/Hidden/Secret.cpp"


def review_text(commit: str, author: str, *, header: bool = True, rows: int = 2) -> str:
    head = (f"# 자동 코드 리뷰 — {commit[:12]}\n\n- 커밋: `{commit}`\n- 작성자: {author}\n"
            f"- 파일: 3개\n- 생성: 2026-09-13 17:07\n\n") if header else ""
    safety = "\n".join(f"| {SECRET_PATH} | high | {10 + i} | {SECRET_DESC}{i} | IsValid 추가 |"
                       for i in range(rows))
    return (head + "### Source/NS/AI\n\n## 1. 변경분 코딩 컨벤션\n"
            "| 파일 | 항목 | 위반 내용 | 라인 | 심각도 |\n|---|---|---|---|---|\n"
            f"| {SECRET_PATH} | 명명 | b 접두 누락 | 5 | low |\n\n"
            "## 2. 변경분 버그·안전성\n| 파일 | 위험도 | 라인 | 설명 | 권장 수정 |\n"
            "|---|---|---|---|---|\n" + safety + "\n")


def plan_text(status: str = "pending") -> str:
    return ("---\ntype: improvement_plan\nweek: 2026-W37\ncategory: safety\nseverity: high\n"
            f"target_file: {SECRET_PATH}\nsource_reviews:\n  - a.md\nstatus: {status}\n---\n\n"
            f"## 원본 리뷰 지적\n\n- {SECRET_DESC}\n")


def make_root() -> Path:
    root = Path(tempfile.mkdtemp(prefix="fixidx-"))
    a = root / "reviews" / "Simkung"
    b = root / "reviews" / "SimSeoWon"
    a.mkdir(parents=True)
    b.mkdir(parents=True)
    (a / "2026-09-13_1707_aaaaaaaa.md").write_text(review_text("a" * 40, "Simkung"), encoding="utf-8")
    (b / "2026-09-13_1708_bbbbbbbb.md").write_text(review_text("b" * 40, "SimSeoWon", rows=1),
                                                   encoding="utf-8")
    (a / "2026-09-13_1709_cccccccc.md").write_text(review_text("c" * 40, "Simkung", header=False),
                                                   encoding="utf-8")
    (a / "_note.md").write_text("리뷰 아님", encoding="utf-8")
    w = root / "plans" / "Simkung" / "2026-W37"
    w.mkdir(parents=True)
    (w / "high_Secret.md").write_text(plan_text(), encoding="utf-8")
    (w / "_summary.md").write_text("요약", encoding="utf-8")
    return root


def test_serials_and_idempotent():
    root = make_root()
    logs = []
    got = F.sweep(root, logf=logs.append)
    check("① 리뷰 3 + 플랜 1 에 번호", got["assigned"] == ["R1", "R2", "R3", "P1"], str(got))
    check("① `_` 접두 파일·요약은 번호가 없다", got["total"] == 4, str(got))
    check("① 번호 부여가 로그에 남는다", any("[fix] 번호 부여 4건" in m for m in logs), str(logs))
    docs = F.load(root)["docs"]
    check("① 시간순(파일명)으로 붙는다 — 작성자 무관",
          [docs[s]["commit"][:1] for s in ("R1", "R2", "R3")] == ["a", "b", "c"], str(docs))
    again = F.sweep(root)
    check("① 다시 훑어도 새 번호가 없다", again["assigned"] == [] and again["moved"] == 0, str(again))
    shutil.rmtree(root)


def test_archive_move_keeps_serial():
    root = make_root()
    F.sweep(root)
    src = root / "reviews" / "Simkung" / "2026-09-13_1707_aaaaaaaa.md"
    dst = root / "reviews" / "Simkung" / "_archive" / "2026-W37"
    dst.mkdir(parents=True)
    shutil.move(str(src), dst / src.name)
    got = F.sweep(root)
    doc = F.load(root)["docs"]["R1"]
    check("② [중요] 옮겨져도 새 번호가 없다", got["assigned"] == [], str(got))
    check("② 경로만 갱신된다", "_archive/2026-W37" in doc["file"] and got["moved"] == 1, str(doc))
    check("② 옮겨진 리뷰의 항목도 읽힌다", F.get_doc(root, "R1")["items"] == 3,
          str(F.get_doc(root, "R1").get("items")))
    shutil.rmtree(root)


def test_header_less_review_binds_by_prefix():
    root = make_root()
    F.sweep(root)
    d = F.load(root)["docs"]["R3"]
    check("③ 헤더 없는 리뷰는 파일명 8자를 커밋으로 쓴다", d["commit"] == "cccccccc", str(d))
    # 같은 커밋의 헤더 있는 리뷰가 뒤에 와도 같은 번호로 묶인다
    (root / "reviews" / "Simkung" / "2026-09-14_0101_cccccccc.md").write_text(
        review_text("c" * 40, "Simkung"), encoding="utf-8")
    got = F.sweep(root)
    check("③ 같은 커밋이면 새 번호가 없다", got["assigned"] == [], str(got))
    shutil.rmtree(root)


def test_missing_then_revived():
    root = make_root()
    F.sweep(root)
    f = root / "reviews" / "SimSeoWon" / "2026-09-13_1708_bbbbbbbb.md"
    keep = f.read_text(encoding="utf-8")
    f.unlink()
    got = F.sweep(root)
    check("④ 사라진 문서는 missing", F.load(root)["docs"]["R2"].get("missing") is True
          and got["missing"] == 1, str(got))
    f.write_text(keep, encoding="utf-8")
    F.sweep(root)
    check("④ 돌아오면 missing 이 풀린다", "missing" not in F.load(root)["docs"]["R2"])
    shutil.rmtree(root)


def test_summary_has_no_body():
    root = make_root()
    out = F.list_docs(root)
    dump = json.dumps(out, ensure_ascii=False)
    check("⑤ [중요] 요약에 지적 설명이 없다", SECRET_DESC not in dump)
    check("⑤ [중요] 요약에 소스 경로가 없다", SECRET_PATH not in dump)
    check("⑤ 요약에 file 키가 없다", all("file" not in d for d in out["docs"]), dump[:300])
    r1 = next(d for d in out["docs"] if d["serial"] == "R1")
    check("⑤ 항목 수·심각도 건수는 있다",
          r1["items"] == 3 and r1["severity"] == {"high": 2, "mid": 0, "low": 1}, str(r1))
    check("⑤ 결정 없으면 전부 open", r1["states"] == {"open": 3}, str(r1))
    order = [d["serial"] for d in out["docs"]]
    check("⑤ 최신 번호가 먼저", order == ["P1", "R3", "R2", "R1"], str(order))
    full = F.get_doc(root, "r1")
    check("⑤ get_doc 은 본문·항목을 준다 (토큰 경로 전용)",
          full["ok"] and SECRET_DESC in full["body"] and len(full["items_detail"]) == 3, str(full)[:300])
    check("⑤ 항목 번호는 R1-1 부터", full["items_detail"][0]["id"] == "R1-1", str(full["items_detail"][0]))
    # #1271 — 상태별 심각도: 결론 난 항목을 미결 심각도에서 뺄 수 있게 한다
    check("⑤ #1271 결정 없으면 상태별 심각도 = open 전체",
          r1.get("severity_by_state") == {"open": {"high": 2, "mid": 0, "low": 1}}, str(r1))
    high = [it["id"] for it in full["items_detail"] if it["severity"] == "high"]
    F.set_status(root, high[0], "applied", commit="c" * 40)
    F.set_status(root, high[1], "stale", note="지금 main 에 해당 없음")
    r1b = next(d for d in F.list_docs(root)["docs"] if d["serial"] == "R1")
    check("⑤ #1271 상태별 심각도가 결정을 따른다",
          r1b.get("severity_by_state") == {"open": {"high": 0, "mid": 0, "low": 1},
                                           "applied": {"high": 1, "mid": 0, "low": 0},
                                           "stale": {"high": 1, "mid": 0, "low": 0}}, str(r1b))
    check("⑤ #1271 기존 severity(전체)는 그대로", r1b["severity"] == {"high": 2, "mid": 0, "low": 1}, str(r1b))
    check("⑤ #1271 get_doc 에도 상태별 심각도",
          F.get_doc(root, "R1").get("severity_by_state") == r1b.get("severity_by_state"))
    p1 = next(d for d in F.list_docs(root)["docs"] if d["serial"] == "P1")
    check("⑤ #1271 플랜에는 상태별 심각도가 없다(항목 심각도 없음)", "severity_by_state" not in p1, str(p1))
    shutil.rmtree(root)


def test_status_validation():
    root = make_root()
    F.sweep(root)
    ok = F.set_status(root, "R1-2", "accepted", note="합당", by="t", branch="fix/R1")
    check("⑥ 정상 기록", ok["ok"] and ok["id"] == "R1-2", str(ok))
    st = F.get_doc(root, "R1")
    check("⑥ 상태가 항목에 붙는다", st["items_detail"][1]["status"]["state"] == "accepted"
          and st["states"] == {"accepted": 1, "open": 2}, str(st["states"]))
    for args, want in ((("R1", "accepted"), "행 번호"), (("R1-9", "accepted"), "1~3"),
                       (("R99-1", "accepted"), "없는 번호"), (("Z1", "accepted"), "형식"),
                       (("R1-1", "done"), "모르는 상태")):
        got = F.set_status(root, *args)
        check(f"⑥ 거절: {args}", got["ok"] is False and want in got["reason"], str(got))
    for note in ("", "   "):
        got = F.set_status(root, "R1-1", "dismissed", note=note)
        check(f"⑥ [중요] 사유 없는 기각은 거절 (note={note!r}) — #883",
              got["ok"] is False and "사유" in got["reason"] and "R1-1" not in F.load(root)["status"],
              str(got))
    got = F.set_status(root, "R1-1", "dismissed", note="의도된 동작")
    check("⑥ 사유 있는 기각은 기록", got["ok"]
          and F.load(root)["status"]["R1-1"]["note"] == "의도된 동작", str(got))
    F.set_status(root, "R1-2", "open")
    check("⑥ open 은 기록을 지운다", "R1-2" not in F.load(root)["status"])
    shutil.rmtree(root)


def test_plan_status_frontmatter():
    root = make_root()
    F.sweep(root)
    p = root / "plans" / "Simkung" / "2026-W37" / "high_Secret.md"
    got = F.set_status(root, "P1", "applied", commit="d" * 40)
    check("⑦ applied → acted", got.get("plan_status") == "acted" and "status: acted" in p.read_text())
    F.set_status(root, "P1", "accepted")
    check("⑦ accepted 는 frontmatter 를 안 건드린다", "status: acted" in p.read_text())
    F.set_status(root, "P1", "dismissed", note="중복 플랜")
    check("⑦ dismissed → dismissed", "status: dismissed" in p.read_text())
    F.set_status(root, "P1", "open")
    check("⑦ open → pending", "status: pending" in p.read_text())
    check("⑦ 본문은 보존", SECRET_DESC in p.read_text())
    check("⑦ 플랜 행 번호는 무시하고 문서로 기록", F.set_status(root, "P1-1", "stale")["id"] == "P1")
    shutil.rmtree(root)


def test_review_issue_link():
    root = make_root()
    try:
        for invalid in (0, -1, True, "1177"):
            result = F.set_status(root, "R1-2", "accepted", issue=invalid)
            check("⑪ 잘못된 일감 번호 거절", not result["ok"], str(result))
        result = F.set_status(root, "P1", "accepted", issue=1177)
        check("⑪ 플랜 항목에 새 일감 연결을 거절", not result["ok"], str(result))

        result = F.set_status(root, "R1-2", "accepted", issue=1177)
        check("⑪ 리뷰 항목 수용과 일감 연결을 함께 기록", result.get("issue") == 1177, str(result))
        docs = {row["serial"]: row for row in F.list_docs(root)["docs"]}
        check("⑪ 목록은 연결된 항목과 일감 번호를 표시",
              docs["R1"].get("issues") == {"R1-2": 1177}, str(docs["R1"]))
        check("⑪ 연결 없는 리뷰의 목록 형식을 유지", "issues" not in docs["R2"])

        result = F.set_status(root, "R1-2", "accepted", issue=1188)
        check("⑪ 기존 일감 번호 덮어쓰기를 거절", not result["ok"], str(result))
        for state in ("applied", "open"):
            F.set_status(root, "R1-2", state)
            status = F.get_doc(root, "R1")["items_detail"][1]["status"]
            check(f"⑪ {state} 뒤 상세 조회에도 기존 연결 유지",
                  status["state"] == state and status.get("issue") == 1177, str(status))
    finally:
        shutil.rmtree(root)


def test_broken_index_is_not_overwritten():
    root = make_root()
    F.sweep(root)
    ip = F.index_path(root)
    ip.write_text("{깨짐", encoding="utf-8")
    try:
        F.sweep(root)
        check("⑧ [중요] 깨진 색인이면 멈춘다", False)
    except F.FixIndexError as e:
        check("⑧ [중요] 깨진 색인이면 멈춘다", True)
        check("⑧ 메시지에 절대 경로가 없다", str(root) not in str(e), str(e))
    check("⑧ [중요] 파일을 덮지 않았다", ip.read_text(encoding="utf-8") == "{깨짐")
    shutil.rmtree(root)


def test_concurrent_sweeps():
    root = make_root()
    errors = []

    def run():
        try:
            F.sweep(root)
        except Exception as e:                               # noqa: BLE001
            errors.append(e)
    ts = [threading.Thread(target=run) for _ in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    data = F.load(root)
    check("⑨ 동시 훑기에 오류가 없다", not errors, str(errors))
    check("⑨ 번호가 겹치지 않고 4개뿐", sorted(data["docs"]) == ["P1", "R1", "R2", "R3"]
          and data["next"] == {"R": 4, "P": 2}, str(data["next"]))
    shutil.rmtree(root)


def _intent_section(rows: str) -> str:
    return ("\n## 3. 영향 분석\n영향 없음.\n\n## 4. 골조 지시 이행\n"
            "| 파일 | 지시([PSEUDO]) | 실제 구현 | 라인 | 구분 |\n|---|---|---|---|---|\n" + rows)


def test_intent_rows_are_items():
    root = make_root()
    a = root / "reviews" / "Simkung"
    rows = ("| m/x.py | 실패하면 False 를 돌려준다 | 늘 True 를 돌려준다 | 7 | 불이행 |\n"
            "| m/x.py | json 만 지운다 | 선언부가 json 을 요구해 남겼다 | 1 | 골조 모순 |\n")
    (a / "2026-09-13_1710_dddddddd.md").write_text(
        review_text("d" * 40, "Simkung", rows=1) + _intent_section(rows), encoding="utf-8")
    (a / "2026-09-13_1711_eeeeeeee.md").write_text(
        review_text("e" * 40, "Simkung", rows=1) + _intent_section(""), encoding="utf-8")
    before = {s: [i["id"] for i in F.get_doc(root, s)["items_detail"]] for s in ("R1", "R2", "R3")}
    F.sweep(root)
    data = F.load(root)
    serial = F.serial_for_commit(root, "d" * 40)
    items = F.get_doc(root, serial)["items_detail"]
    check("⑩ 컨벤션 1 + 안전성 1 + 지시 이행 2", [i["category"] for i in items]
          == ["convention", "safety", "intent", "intent"], str([i["category"] for i in items]))
    it = [i for i in items if i["category"] == "intent"]
    check("⑩ 불이행 → mid · 골조 모순 → low", [i["severity"] for i in it] == ["mid", "low"],
          str([i["severity"] for i in it]))
    check("⑩ 설명이 스스로 「골조 지시 이행(구분)」을 밝힌다 (목록 화면에 분류 칸이 없다)",
          it[0]["description"].startswith("골조 지시 이행(불이행): 지시 「실패하면")
          and "늘 True" in it[0]["description"] and it[0]["line"] == "7", it[0]["description"])
    check("⑩ [중요] 4절 행이 안전성으로 새지 않는다",
          sum(i["category"] == "safety" for i in items) == 1)
    check("⑩ R 번호로 상태를 기록할 수 있다",
          F.set_status(root, it[1]["id"], "dismissed", note="골조 쪽 문제")["ok"])
    s = F._summary(root, F.load(root), serial, {})[0]
    check("⑩ 요약의 심각도 집계에 들어간다", s["severity"] == {"high": 1, "mid": 1, "low": 2}, str(s))
    empty = F.get_doc(root, F.serial_for_commit(root, "e" * 40))["items_detail"]
    check("⑩ 빈 4절 표는 항목 0", [i["category"] for i in empty] == ["convention", "safety"],
          str(empty))
    after = {s: [i["id"] for i in F.get_doc(root, s)["items_detail"]] for s in ("R1", "R2", "R3")}
    check("⑩ [중요] 4절 없는 옛 리뷰의 번호·항목은 그대로", before == after, f"{before} {after}")

    from master.context_synth.review_collector import parse_review_reports
    plan_view = parse_review_reports(a, "0000-00-00")
    check("⑩ [중요] 주간 플랜 기본 수집은 4절을 빼고 읽는다 (안전성으로도 새지 않는다)",
          all(i.category != "intent" for i in plan_view)
          and sum(i.source_review.endswith("dddddddd.md") for i in plan_view) == 2,
          str([(i.source_review, i.category) for i in plan_view]))
    from master.context_synth import dismissal_candidates as DC
    ids = {i["id"] for i in DC._inputs(root)}
    check("⑩ 주말 기각 후보 입력에 4절 미결 항목이 실린다 (기각한 것은 빠진다)",
          it[0]["id"] in ids and it[1]["id"] not in ids, str(sorted(ids)))
    shutil.rmtree(root)


def test_filter_docs():
    """#1180 — 목록 필터: 번호·일감(마감 추적)·기간·미결만 · 인자 없으면 그대로 · 형식 오류는 ValueError."""
    from master.context_synth import issue_track as IT
    root = make_root()
    F.sweep(root)
    docs = F.list_docs(root, do_sweep=False)["docs"]
    check("⑫ 인자 없음 → 같은 목록 객체", F.filter_docs(root, docs) is docs)
    got = [d["serial"] for d in F.filter_docs(root, docs, serial="R1, R3-2")]
    check("⑫ 번호 필터 — 행 번호는 문서로 접힌다", got == ["R3", "R1"] or sorted(got) == ["R1", "R3"], str(got))
    sha = "b" * 40
    reg = IT.register(root, 1177, project="AX", base="1" * 40, end=sha, hashes=[sha])
    check("⑫ (준비) 마감 추적 등록", reg.get("ok") is not False, str(reg))
    IT.set_hash(root, 1177, sha, state="queued")
    mark = IT.set_hash(root, 1177, sha, state="done", serial="R2")
    check("⑫ (준비) 해시에 리뷰 번호", mark.get("ok") is not False, str(mark))
    got = [d["serial"] for d in F.filter_docs(root, docs, issue=1177)]
    check("⑫ 일감 필터 — 마감 추적 해시의 리뷰 번호", got == ["R2"], str(got))
    check("⑫ 없는 일감 → 빈 목록", F.filter_docs(root, docs, issue=99999) == [])
    days = {d["serial"]: str(d.get("created") or "")[:10] for d in docs}
    day = days["R1"]
    got = [d["serial"] for d in F.filter_docs(root, docs, since=day, until=day)]
    check("⑫ 기간 필터 — 양 끝 포함 · 날짜 없는 플랜은 빠진다",
          "P1" not in got and set(got) == {s for s, v in days.items() if v == day}, f"{got} {days}")
    check("⑫ 기간 밖 → 빈 목록", F.filter_docs(root, docs, since="2099-01-01") == [])
    for item in ("R2-1", "R2-2"):
        F.set_status(root, item, "dismissed", note="테스트")
    docs2 = F.list_docs(root, do_sweep=False)["docs"]
    got = [d["serial"] for d in F.filter_docs(root, docs2, open_only=True)]
    check("⑫ 미결만 — 항목이 모두 결정된 R2 는 빠진다", "R2" not in got and "R1" in got, str(got))
    # #1270 — stale 은 결론 아님: 미결만에 남고, stale 만 고르는 필터가 있다 · 플랜·건강도는 그대로
    F.set_status(root, "R2-1", "stale", note="지금 main 에 해당 없음")
    F.set_status(root, "P1", "stale", note="지금 main 에 해당 없음")
    docs3 = F.list_docs(root, do_sweep=False)["docs"]
    check("⑫ #1270 (준비) R2 = stale 1 · dismissed 1", (next(d for d in docs3 if d["serial"] == "R2")["states"]
          == {"stale": 1, "dismissed": 1}), str([d.get("states") for d in docs3]))
    got = [d["serial"] for d in F.filter_docs(root, docs3, open_only=True)]
    check("⑫ #1270 미결만 — stale 이 남은 리뷰 R2 는 남는다", "R2" in got and "R1" in got, str(got))
    check("⑫ #1270 미결만 — 플랜 stale 은 그대로 미결 아님", "P1" not in got, str(got))
    try:
        got = [d["serial"] for d in F.filter_docs(root, docs3, stale_only=True)]
    except TypeError as e:
        got = f"인자 없음 {e}"
    check("⑫ #1270 stale 만 — stale 있는 리뷰만(R2) · 플랜 제외", got == ["R2"], str(got))
    hs = docs3 + [{"serial": "H1", "kind": "health", "states": {"stale": 1}}]
    try:
        got = [d["serial"] for d in F.filter_docs(root, hs, stale_only=True, open_only=True)]
    except TypeError as e:
        got = f"인자 없음 {e}"
    check("⑫ #1270 stale 만 + 미결만 AND · 건강도 제외", got == ["R2"], str(got))
    # #1181 — 작성자: 쉼표 목록 · 대소문자 무시 완전 일치 · 작성자 없는 문서 제외
    got = sorted(d["serial"] for d in F.filter_docs(root, docs, author="simseowon"))
    check("⑫ #1181 작성자 — 대소문자 무시", got == ["R2"], f"{got} {[(d['serial'], d['author']) for d in docs]}")
    got = sorted(d["serial"] for d in F.filter_docs(root, docs, author=" Simkung , SimSeoWon "))
    check("⑫ #1181 작성자 목록 — 둘 다", got == ["P1", "R1", "R2", "R3"], str(got))
    check("⑫ #1181 부분 일치는 안 된다", F.filter_docs(root, docs, author="Sim") == [])
    nodoc = docs + [{"serial": "H1", "kind": "health", "states": {"open": 1}}]
    check("⑫ #1181 작성자 없는 건강도 문서는 빠진다",
          "H1" not in [d["serial"] for d in F.filter_docs(root, nodoc, author="Simkung")])
    got = [d["serial"] for d in F.filter_docs(root, docs, author="Simkung", serial="R1")]
    check("⑫ #1181 다른 필터와 AND", got == ["R1"], str(got))
    for bad in ({"since": "2026/12/01"}, {"serial": "#12"}, {"author": " , "}):
        try:
            F.filter_docs(root, docs, **bad)
            check(f"⑫ 형식 오류 거절 {bad}", False)
        except ValueError:
            check(f"⑫ 형식 오류 거절 {bad}", True)
    shutil.rmtree(root)


def test_priority_items_1342():
    """#1342 — 평가 6열 행의 우선순위·평가 · 요약 집계 · 우선순위 필터 · 옛 리뷰는 미평가·번호 그대로."""
    root = make_root()
    F.sweep(root)
    before = {s: [i["id"] for i in F.get_doc(root, s)["items_detail"]] for s in ("R1", "R2", "R3")}
    tail = " 발생 근거 | 평가 심각도 | 발생 가능성 | 영향 범위 | 수정 위험 | 판단 근거 |"
    sep = "|---|" + "---|" * 10
    body = (f"# 자동 코드 리뷰 — {'f' * 12}\n\n- 커밋: `{'f' * 40}`\n- 작성자: Simkung\n\n"
            "### m\n\n## 1. 변경분 코딩 컨벤션\n| 파일 | 항목 | 위반 내용 | 라인 | 심각도 |" + tail + "\n" + sep + "\n"
            "| m/a.py | 정리 | 테스트 정리 누락 | 3 | 낮음 | 코드 확정 | 낮음 | 일반 | 테스트 | 국소 | 정리 누락 |\n\n"
            "## 2. 변경분 버그·안전성\n| 파일 | 위험도 | 라인 | 설명 | 권장 수정 |" + tail + "\n" + sep + "\n"
            "| m/a.py | 높음 | 9 | 승인 없이 삭제 | 가드 | 실측 | 치명적 | 일반 | 코어 | 제한적 | 실행 로그로 삭제 관측 |\n"
            "| m/a.py | 중간 | 12 | 평가 칸 누락 | 확인 |\n"
            "| m/a.py | 높음 | 15 | 미확인 경로 | 추적 | 미확인 | 높음 | 미확인 | 코어 | 미확인 | 호출자 미확인 |\n\n"
            "## 4. 골조 지시 이행\n| 파일 | 지시([PSEUDO]) | 실제 구현 | 라인 | 구분 |" + tail + "\n" + sep + "\n"
            "| m/a.py | False 반환 | True 반환 | 20 | 불이행 | 코드 확정 | 중간 | 일반 | 국소 | 국소 | 반환값 반대 |\n")
    (root / "reviews" / "Simkung" / "2026-09-14_0900_ffffffff.md").write_text(body, encoding="utf-8")
    F.sweep(root)
    serial = F.serial_for_commit(root, "f" * 40)
    items = F.get_doc(root, serial)["items_detail"]
    check("⑬ 11칸 행도 지적 하나씩 — 컨벤션 1 · 안전성 3 · 지시 이행 1",
          [i["category"] for i in items] == ["convention", "safety", "safety", "safety", "intent"],
          str([i["category"] for i in items]))
    check("⑬ 우선순위 — 테스트 P3 · 실측 치명적 P0 · 평가 누락 검증 대기 · 미확인 검증 대기 · 지시 이행 P2",
          [i["priority"] for i in items] == ["P3", "P0", "검증 대기", "검증 대기", "P2"],
          str([i["priority"] for i in items]))
    check("⑬ 평가 근거·수정 위험을 항목에서 회수", items[1]["assessment"]["reason"] == "실행 로그로 삭제 관측"
          and items[1]["assessment"]["change_risk"] == "제한적" and items[1]["assessment"]["basis"] == "실측")
    check("⑬ 평가 누락은 오류 사유와 함께 지적 유지", items[2]["assessment"]["error"]
          and items[2]["description"] == "평가 칸 누락", str(items[2]))
    check("⑬ 기존 심각도 칸은 종전 그대로(high/mid/low)",
          [i["severity"] for i in items] == ["low", "high", "mid", "high", "mid"], str([i["severity"] for i in items]))
    check("⑬ 기존 심각도 불일치 표시(높음 vs 치명적은 일치)", items[1]["assessment"]["mismatch"] == "")
    old = F.get_doc(root, "R1")["items_detail"]
    check("⑬ 옛 5열 리뷰는 미평가", {i["priority"] for i in old} == {"미평가"}, str(old))
    after = {s: [i["id"] for i in F.get_doc(root, s)["items_detail"]] for s in ("R1", "R2", "R3")}
    check("⑬ [중요] 옛 리뷰의 번호·항목은 그대로", before == after, f"{before} {after}")
    docs = F.list_docs(root, do_sweep=False)["docs"]
    mine = next(d for d in docs if d["serial"] == serial)
    check("⑬ 요약 우선순위 집계", mine["priority"] == {"P3": 1, "P0": 1, "검증 대기": 2, "P2": 1}, str(mine))
    check("⑬ [중요] 요약에 판단 근거·설명 본문이 없다", "실행 로그" not in json.dumps(docs, ensure_ascii=False)
          and "평가 칸 누락" not in json.dumps(docs, ensure_ascii=False))
    got = [d["serial"] for d in F.filter_docs(root, docs, priority="P0")]
    check("⑬ 우선순위 필터 P0", got == [serial], str(got))
    got = sorted(d["serial"] for d in F.filter_docs(root, docs, priority=" P1 , 미평가 "))
    check("⑬ 우선순위 목록 — 미평가는 옛 리뷰 · 플랜 제외", got == ["R1", "R2", "R3"], str(got))
    F.set_status(root, f"{serial}-2", "dismissed", note="테스트")
    docs = F.list_docs(root, do_sweep=False)["docs"]
    check("⑬ 미결만 + P0 — 결정된 P0 은 빠진다",
          F.filter_docs(root, docs, priority="P0", open_only=True) == []
          and [d["serial"] for d in F.filter_docs(root, docs, priority="P0")] == [serial])
    check("⑬ 미결만 + 검증 대기 — 남는다",
          [d["serial"] for d in F.filter_docs(root, docs, priority="검증 대기", open_only=True)] == [serial])
    for bad in ("P9", " , ", "높음"):
        try:
            F.filter_docs(root, docs, priority=bad)
            check(f"⑬ 우선순위 값 거절 {bad!r}", False)
        except ValueError:
            check(f"⑬ 우선순위 값 거절 {bad!r}", True)
    shutil.rmtree(root)


if __name__ == "__main__":
    for fn in (test_serials_and_idempotent, test_archive_move_keeps_serial,
               test_header_less_review_binds_by_prefix, test_missing_then_revived,
               test_summary_has_no_body, test_status_validation, test_plan_status_frontmatter,
               test_review_issue_link, test_broken_index_is_not_overwritten, test_concurrent_sweeps,
               test_intent_rows_are_items, test_filter_docs, test_priority_items_1342):
        fn()
    print(f"{PASS}/{PASS + FAIL} 통과")
    sys.exit(1 if FAIL else 0)
