"""유휴 배치 — 자리(소 3.4.4 · `#192`) + 첫 배치(소 3.4.2 · `#161`).

검증하는 것:

    ① 시간 게이트 조건 다섯 — 각각이 **단독으로** 막는다 (원전 순서 그대로)
    ② [중요] 안 도는 이유가 **항상 있다** (고장과 구별되려면)
    ③ 마커 — 쓰고 읽고, 최소 간격이 실제로 막는다
    ④ [중요] 마커는 **성공했을 때만** 쓴다 (실패하면 다음 회차에 다시 온다)
    ⑤ [중요] `force` 는 시각·요일·간격·입력최소치를 넘지만 **활성 플래그·일시 중지 게이트는 못 넘는다**
    ⑥ 배치 하나가 죽어도 나머지가 돌고, **조용히 넘어가지 않는다**
    ⑦ 분석기 — 표본이 얇으면 [중요] **판단을 보류**한다 (오판이 무판정보다 비싸다)
    ⑧ 분석기 — 채널 필드가 있으면 RRF 시뮬레이션이 실제로 돈다

`.venv/bin/python master/test_batch.py`
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master.batch import gates, run as R                          # noqa: E402
from master.context_search import search_log_analyzer as A        # noqa: E402

PASS = FAIL = 0

# 일요일 23시 — `RAG_ANALYSIS` 게이트가 통과하는 시점
SUNDAY_23 = datetime(2026, 8, 16, 23, 30)


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


@dataclass
class Paths:
    root: Path
    name: str = "T"

    @property
    def search_log(self) -> Path:
        return self.root / "search_log.jsonl"

    @property
    def config(self) -> Path:
        return self.root / "config.yaml"


def _paths(tmp) -> Paths:
    p = Paths(root=Path(tmp) / "proj")
    p.root.mkdir(parents=True, exist_ok=True)
    return p


# ── ①② 게이트 ───────────────────────────────────────────────────────────────

def test_each_condition_blocks_alone():
    with tempfile.TemporaryDirectory() as tmp:
        p = _paths(tmp)
        S = gates.RAG_ANALYSIS

        v = gates.should_run(S, {}, p.root, input_count=50, now=SUNDAY_23)
        check("① 전부 충족하면 돈다", v.run, v.reason)

        v = gates.should_run(S, {"batch": {"rag_analysis": False}}, p.root,
                             input_count=50, now=SUNDAY_23)
        check("① 활성 조건이 단독으로 막는다", not v.run and "꺼져" in v.reason, v.reason)

        v = gates.should_run(S, {}, p.root, input_count=3, now=SUNDAY_23)
        check("① 입력 최소치가 단독으로 막는다", not v.run and "입력 부족" in v.reason, v.reason)

        v = gates.should_run(S, {}, p.root, input_count=50,
                             now=SUNDAY_23.replace(hour=9))
        check("① 시각이 단독으로 막는다", not v.run and "시각 미달" in v.reason, v.reason)

        v = gates.should_run(S, {}, p.root, input_count=50,
                             now=SUNDAY_23 - timedelta(days=2))   # 금요일
        check("① 요일이 단독으로 막는다", not v.run and "요일 불일치" in v.reason, v.reason)

        # ② 어떤 판정이든 이유가 비지 않는다
        for kwargs in ({"input_count": 50}, {"input_count": 0}):
            v = gates.should_run(S, {}, p.root, now=SUNDAY_23, **kwargs)
            check("② 이유가 항상 있다", bool(v.reason.strip()), repr(v.reason))


def test_config_overrides_use_origin_key_names():
    with tempfile.TemporaryDirectory() as tmp:
        p = _paths(tmp)
        cfg = {"batch": {"rag_analysis_hour": 1, "rag_analysis_schedule": "daily",
                         "rag_analysis_min_entries": 2}}
        v = gates.should_run(gates.RAG_ANALYSIS, cfg, p.root, input_count=3,
                            now=SUNDAY_23.replace(hour=2))
        check("① config 로 시각·스케줄·최소치를 덮는다", v.run, v.reason)


def test_marker_gap_blocks():
    with tempfile.TemporaryDirectory() as tmp:
        p = _paths(tmp)
        m = gates.write_marker(p.root, "rag_analysis", now=SUNDAY_23)
        check("③ 마커를 썼다", m["ok"], str(m))
        back = gates.read_marker(p.root, "rag_analysis")
        check("③ 마커를 읽는다", back is not None and back.hour == 23, str(back))

        # [주의] 같은 일요일 안에 머물러야 한다 — 자정을 넘기면 **요일·시각 게이트가 먼저**
        #    막아 간격 게이트를 재지 못한다(원전 순서상 정상 동작이고, 첫 판이 거기 걸렸다).
        v = gates.should_run(gates.RAG_ANALYSIS, {}, p.root, input_count=50,
                             now=SUNDAY_23 + timedelta(minutes=20))
        check("③ [중요] 최소 간격이 막는다", not v.run and "간격 미달" in v.reason, v.reason)

        v = gates.should_run(gates.RAG_ANALYSIS, {}, p.root, input_count=50,
                             now=SUNDAY_23 + timedelta(days=7))
        check("③ 간격이 지나면 다시 돈다", v.run, v.reason)


def test_broken_marker_is_treated_as_absent():
    with tempfile.TemporaryDirectory() as tmp:
        p = _paths(tmp)
        mp = gates.marker_path(p.root, "rag_analysis")
        mp.parent.mkdir(parents=True, exist_ok=True)
        mp.write_text("깨진 타임스탬프", encoding="utf-8")
        check("③ 깨진 마커는 없는 것으로 본다 (한 번 더 도는 쪽이 안전)",
              gates.read_marker(p.root, "rag_analysis") is None)


# ── ④⑤⑥ 구동 ────────────────────────────────────────────────────────────────

def _fake_batch(*, ok=True, boom=False, key="rag_analysis"):
    def execute(paths):
        if boom:
            raise RuntimeError("배치가 터졌다")
        return {"ok": ok, "reason": "" if ok else "내부 실패", "entries": 7}
    return R.BatchDef(schedule=gates.Schedule(key=key, hour=0, schedule="daily",
                                              min_entries=1),
                      label="가짜", count_input=lambda p: 5, execute=execute)


def test_marker_only_on_success():
    with tempfile.TemporaryDirectory() as tmp:
        p = _paths(tmp)
        orig = R.BATCHES
        try:
            R.BATCHES = [_fake_batch(ok=False)]
            out = R.run(p, {}, now=SUNDAY_23)
            check("④ 실패는 error 로 보고된다", bool(out[0].error), str(out[0].result))
            check("④ [중요] 실패하면 마커를 쓰지 않는다",
                  gates.read_marker(p.root, "rag_analysis") is None)

            R.BATCHES = [_fake_batch(ok=True)]
            out = R.run(p, {}, now=SUNDAY_23)
            check("④ 성공하면 돌았다고 보고", out[0].ran and out[0].ok, str(out[0].error))
            check("④ 성공 시 마커를 쓴다",
                  gates.read_marker(p.root, "rag_analysis") is not None)
        finally:
            R.BATCHES = orig


def test_exception_is_not_swallowed():
    with tempfile.TemporaryDirectory() as tmp:
        p = _paths(tmp)
        orig = R.BATCHES
        try:
            R.BATCHES = [_fake_batch(boom=True), _fake_batch(ok=True, key="other")]
            out = R.run(p, {}, now=SUNDAY_23)
            check("⑥ 죽은 배치가 error 로 남는다",
                  "터졌다" in (out[0].error or ""), out[0].error)
            check("⑥ 나머지는 돌았다", out[1].ran, str(out[1].error))
        finally:
            R.BATCHES = orig


def test_force_skips_time_gate_only():
    with tempfile.TemporaryDirectory() as tmp:
        p = _paths(tmp)
        orig = R.BATCHES
        try:
            # 시각을 못 넘기는 게이트
            b = _fake_batch(ok=True)
            b = R.BatchDef(schedule=gates.Schedule(key="rag_analysis", hour=23,
                                                   schedule="weekly", day="sunday",
                                                   min_entries=1),
                           label=b.label, count_input=b.count_input, execute=b.execute)
            R.BATCHES = [b]
            out = R.run(p, {}, now=SUNDAY_23.replace(hour=5))
            check("⑤ 시각 미달이면 안 돈다", not out[0].ran, out[0].verdict)
            out = R.run(p, {}, now=SUNDAY_23.replace(hour=5), force=True)
            check("⑤ force 면 시간 게이트를 넘는다", out[0].ran, out[0].verdict)
            check("⑤ force 를 이유에 남긴다", "force" in out[0].verdict, out[0].verdict)

            # [중요] force 도 활성 플래그는 못 넘는다 — 운영자가 끈 것을 되살리지 않는다
            out = R.run(p, {"batch": {"rag_analysis": False}},
                        now=SUNDAY_23.replace(hour=5), force=True)
            check("⑤ [중요] force 가 활성 플래그를 넘지 못한다", not out[0].ran, out[0].verdict)
            check("⑤ 그 사실을 이유에 적는다", "force 무시됨" in out[0].verdict,
                  out[0].verdict)
        finally:
            R.BATCHES = orig


def test_plan_has_no_side_effects():
    with tempfile.TemporaryDirectory() as tmp:
        p = _paths(tmp)
        orig = R.BATCHES
        try:
            R.BATCHES = [_fake_batch(ok=True)]
            out = R.plan(p, {}, now=SUNDAY_23)
            check("plan 은 돌 것을 알려 준다", out[0].result.get("would_run") is True,
                  str(out[0].result))
            check("[중요] plan 은 마커를 쓰지 않는다",
                  gates.read_marker(p.root, "rag_analysis") is None)
        finally:
            R.BATCHES = orig


# ── ⑦⑧ 분석기 ───────────────────────────────────────────────────────────────

def _write_log(p: Paths, entries: list) -> None:
    p.search_log.parent.mkdir(parents=True, exist_ok=True)
    p.search_log.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in entries)
                            + "\n", encoding="utf-8")


def _entry(query, lang, files, *, both=True, zero=False):
    details = []
    for i, f in enumerate(files, start=1):
        d = {"file": f, "source": "vector+bm25" if both else "vector",
             "rrf_score": 0.03, "vec_rank": i}
        if both:
            d["bm25_rank"] = i
        details.append(d)
    e = {"ts": "2026-08-14T23:00:00", "results": files, "query": query, "lang": lang,
         "result_details": details}
    if zero:
        e["zero_hit"] = True
    return e


def test_thin_sample_withholds_verdict():
    with tempfile.TemporaryDirectory() as tmp:
        p = _paths(tmp)
        _write_log(p, [_entry("MissionTask", "en", ["Source/A.md"])])
        res = A.run_for_project(p)
        check("⑦ 리포트가 생성됐다", res["ok"], str(res))
        body = (Path(p.root) / "analysis" / A.CHANNEL_REPORT).read_text(encoding="utf-8")
        check("⑦ [중요] 표본 부족을 명시한다", "표본" in body and "판단 보류" in body,
              body[:200])
        check("⑦ 수치는 그대로 낸다 (참고용)", "채널 기여도" in body, body[:200])


def test_rrf_simulation_runs_with_channel_fields():
    entries = [_entry(f"Q{i}", "en", [f"Source/{i}_a.md", f"Source/{i}_b.md"])
               for i in range(A.MIN_TOTAL_SAMPLE + 2)]
    rrf = A.rrf_simulate(entries)
    check("⑧ RRF 시뮬레이션이 엔트리를 봤다",
          rrf["entries_analyzed"] == len(entries), str(rrf["entries_analyzed"]))
    check("⑧ k 별 결과가 있다", set(rrf["by_k"]) == {40, 60, 80}, str(rrf["by_k"]))
    check("⑧ k=60 은 자기 자신과 overlap 1.0",
          rrf["by_k"][60]["avg_overlap_with_k60"] == 1.0, str(rrf["by_k"][60]))


def test_channel_fields_absent_means_empty_rrf():
    """[중요] `to_dict()` 로 로그를 적었다면 이 자리가 통째로 빈다 — 그 사실을 고정한다."""
    entries = [{"ts": "2026-08-14T23:00:00", "query": "x", "lang": "en",
                "result_details": [{"file": "a.md", "source": "vector+bm25"}]}]
    rrf = A.rrf_simulate(entries)
    check("⑧ 채널 필드가 없으면 overlap 이 비거나 0 이다",
          rrf["by_k"][40]["avg_overlap_with_k60"] in (None, 1.0), str(rrf["by_k"][40]))


def test_thesaurus_candidates_need_repetition():
    base = {"ts": "2026-08-14T23:00:00", "lang": "ko", "zero_hit": True,
            "result_details": []}
    once = [dict(base, query="미션연출")]
    twice = [dict(base, query="미션연출"), dict(base, query="미션연출")]
    check("⑦ 1회는 후보가 아니다",
          A.thesaurus_alias_candidates(once)["candidates"] == [])
    check("⑦ 반복되면 후보다 (검색 습관)",
          A.thesaurus_alias_candidates(twice)["candidates"] == [("미션연출", 2)])
    # 영문 0건은 제외한다 (별칭 갭 신호가 약하다 — 원전 판단)
    en = [dict(base, query="MissionTask", lang="en"),
          dict(base, query="MissionTask", lang="en")]
    check("⑦ 영문 0건은 후보에서 제외",
          A.thesaurus_alias_candidates(en)["candidates"] == [])


# ── ⑨ 주간 플랜 (#628) ──────────────────────────────────────────────────────

SATURDAY_10 = datetime(2026, 9, 12, 10, 0)     # 토요일 오전 — 원전 게이트는 시각 조건이 없다


def test_weekly_plan_gate_is_origin_shape():
    with tempfile.TemporaryDirectory() as tmp:
        p = _paths(tmp)
        S = gates.WEEKLY_PLAN
        run = lambda cfg=None, n=3, now=SATURDAY_10: gates.should_run_weekly_plan(   # noqa: E731
            S, cfg or {}, p.root, input_count=n, now=now)

        v = run()
        check("⑨ 작성자 디렉토리가 없으면 안 돈다", not v.run and "작성자" in v.reason, v.reason)
        (p.root / "reviews" / "Simkung").mkdir(parents=True)
        (p.root / "reviews" / "_archive").mkdir(parents=True)
        v = run()
        check("⑨ 토요일 오전 · 요약 없음이면 돈다 (시각 조건 없음)",
              v.run and "Simkung" in v.reason and "_archive" not in v.reason, v.reason)
        check("⑨ 일요일은 늘 허용", run(now=SATURDAY_10 + timedelta(days=1)).run)
        v = run(now=SATURDAY_10 - timedelta(days=1))
        check("⑨ 금요일은 막는다", not v.run and "요일 불일치" in v.reason, v.reason)
        check("⑨ weekly_plan_day 로 지정일을 바꾼다",
              run({"batch": {"weekly_plan_day": "friday"}},
                  now=SATURDAY_10 - timedelta(days=1)).run)
        v = run(n=0)
        check("⑨ 리뷰가 없으면 안 돈다", not v.run and "입력 부족" in v.reason, v.reason)
        v = run({"batch": {"weekly_plan": False}})
        check("⑨ 끄면 안 돈다", not v.run and "꺼져" in v.reason, v.reason)

        week = SATURDAY_10.strftime("%Y-W%W")
        s = p.root / "plans" / "Simkung" / week
        s.mkdir(parents=True)
        (s / "_summary.md").write_text("요약", encoding="utf-8")
        v = run()
        check("⑨ [중요] 이번 주 요약이 있으면 안 돈다 (간격 노릇)",
              not v.run and week in v.reason, v.reason)
        check("⑨ 다음 주에는 다시 돈다", run(now=SATURDAY_10 + timedelta(days=7)).run)


def test_weekly_plan_batch_is_wired_without_redmine():
    b = next((x for x in R.BATCHES if x.schedule.key == "weekly_plan"), None)
    check("⑨ 주간 플랜이 BATCHES 에 있다", b is not None)
    if b is None:
        return
    check("⑨ 전용 게이트를 쓴다", b.gate is gates.should_run_weekly_plan)
    with tempfile.TemporaryDirectory() as tmp:
        p = _paths(tmp)
        d = p.root / "reviews" / "Simkung"
        d.mkdir(parents=True)
        (d / "2026-09-12_1000_aaaaaaaa.md").write_text(
            "# 자동 코드 리뷰\n\n- 커밋: `" + "a" * 40 + "`\n", encoding="utf-8")
        (d / "_note.md").write_text("리뷰 아님", encoding="utf-8")
        check("⑨ 입력은 작성자 디렉토리의 리뷰 수", R._plan_count(p) == 1, str(R._plan_count(p)))

        from master.context_synth import planner
        seen = {}
        orig = planner.run_weekly_plans
        planner.run_weekly_plans = lambda paths, **kw: seen.update(kw) or True
        try:
            res = R._plan_run(p)
        finally:
            planner.run_weekly_plans = orig
        check("⑨ [중요] 레드마인 등록을 끄고 부른다 (#632 전까지)",
              seen.get("redmine") is False, str(seen))
        check("⑨ 실행 뒤 번호가 붙는다", res["ok"] and res["assigned"] == ["R1"], str(res))


def test_cloud_revalidation_counts_tasks_and_runs_both_halves():
    """#840 T2 — 문서 + 조각(정산 → 후보) 둘 다 돌고 결과가 갈려 남는다. LLM 0 (가짜 주입)."""
    b = next((x for x in R.BATCHES if x.schedule.key == "cloud_revalidation"), None)
    check("⑩ 재검증 배치가 BATCHES 에 있다", b is not None)
    if b is None:
        return
    check("⑩ 라벨이 조각까지 말한다", "조각" in b.label and "문서" in b.label, b.label)
    from master.work import revalidation as RV
    with tempfile.TemporaryDirectory() as tmp:
        p = _paths(tmp)
        check("⑩ 기록 없음 → 입력 0", R._revalidation_count(p) == 0)
        RV.mark(p.root, "task", "T1", fingerprint="a", metadata={})
        RV.mark(p.root, "task", "T2", fingerprint="b", metadata={})
        RV.set_candidate(p.root, "task", "T2", fingerprint="b", candidate={"branch": "x", "head": "h"})
        RV.mark(p.root, "context", "doc", fingerprint="c", metadata={})
        check("⑩ 입력 = 조각 기록 전부(후보 포함) · 문서 기록 표기는 문서 쪽이 센다",
              R._revalidation_count(p) == 2, str(R._revalidation_count(p)))

        order = []

        def half(name, result):
            def fn(paths):
                order.append(name)
                if isinstance(result, Exception):
                    raise result
                return result
            return fn
        ok = {"ok": True, "entries": 1, "reason": ""}
        res = R._revalidation_run(p, documents=half("doc", dict(ok)),
                                  settle=half("settle", dict(ok, summary="adopted 1")),
                                  tasks=half("tasks", dict(ok, calls=1, waiting=0)))
        check("⑩ 순서 — 문서 → 정산 → 후보", order == ["doc", "settle", "tasks"], str(order))
        check("⑩ 결과가 갈려 남는다", res["ok"] and res["documents"]["entries"] == 1
              and res["tasks"]["settle"]["summary"] == "adopted 1"
              and res["tasks"]["run"]["calls"] == 1 and res["entries"] == 3, str(res))

        order.clear()
        res = R._revalidation_run(p, documents=half("doc", RuntimeError("synth down")),
                                  settle=half("settle", dict(ok)), tasks=half("tasks", dict(ok)))
        check("⑩ 문서 예외 → 조각은 그래도 돈다 · 전체 실패",
              order == ["doc", "settle", "tasks"] and not res["ok"]
              and "synth down" in res["documents"]["reason"] and res["tasks"]["run"]["ok"]
              and "문서" in res["reason"], str(res))

        order.clear()
        res = R._revalidation_run(p, documents=half("doc", dict(ok)),
                                  settle=half("settle", {"ok": False, "reason": "fetch 실패"}),
                                  tasks=half("tasks", {"ok": False, "reason": "T1: 소진"}))
        check("⑩ 조각 실패 → 문서 성공을 가리지 않고 둘 다 보고",
              not res["ok"] and res["documents"]["ok"] and "정산: fetch 실패" in res["reason"]
              and "조각: T1: 소진" in res["reason"], str(res))

        # 배치 정의를 통해 execute 가 그대로 쓰인다 — 실제 run() 경로에서 마커는 성공 때만
        calls = []
        orig = (RV.run_documents, RV.settle_tasks, RV.run_tasks)
        RV.run_documents = lambda paths, **kw: calls.append(("doc", kw)) or dict(ok)
        RV.settle_tasks = lambda paths, **kw: calls.append(("settle", kw)) or dict(ok)
        RV.run_tasks = lambda paths, **kw: calls.append(("tasks", kw)) or dict(ok)
        try:
            res = b.execute(p)
        finally:
            RV.run_documents, RV.settle_tasks, RV.run_tasks = orig
        check("⑩ 기본 배선 — 세 반쪽 · 각 limit 2",
              [c[0] for c in calls] == ["doc", "settle", "tasks"]
              and calls[0][1].get("limit") == 2 and calls[2][1].get("limit") == 2 and res["ok"],
              str(calls))


def test_recipe_synthesis_batch_is_wired():
    """#383 — 합성기(#157)는 있었는데 구동 주체가 없었다. 게이트·입력 세기·실행 배선. LLM 0."""
    b = next((x for x in R.BATCHES if x.schedule.key == "recipe_synthesis"), None)
    check("⑪ [중요] 레시피 합성이 BATCHES 에 있다", b is not None)
    if b is None:
        return
    S = gates.RECIPE_SYNTHESIS
    sat22 = datetime(2026, 11, 14, 22, 5)                 # 토요일 22시
    from master.context_synth import recipes_synthesizer as RS, signals as SG
    with tempfile.TemporaryDirectory() as tmp:
        p = _paths(tmp)
        check("⑪ 신호 파일 없음 → 입력 0", b.count_input(p) == 0)
        v = gates.should_run(S, {}, p.root, input_count=0, now=sat22)
        check("⑪ 신호 0건이면 안 돈다", not v.run and "입력 부족" in v.reason, v.reason)
        for i in range(3):
            SG.append_signal(p, SG.make_record(intent=f"작업 {i}", source="pipeline"))
        with SG.signals_path(p).open("a", encoding="utf-8") as f:
            f.write("{깨진 줄\n")
        check("⑪ 입력 = 신호 줄 수 (깨진 줄 제외)", b.count_input(p) == 3, str(b.count_input(p)))

        v = gates.should_run(S, {}, p.root, input_count=3, now=sat22)
        check("⑪ 토요일 22시 · 신호 1건 이상이면 돈다", v.run, v.reason)
        v = gates.should_run(S, {}, p.root, input_count=3, now=sat22 - timedelta(days=1))
        check("⑪ 평일에는 안 돈다 (주 1회 — 사용자 결정)", not v.run and "요일" in v.reason, v.reason)
        v = gates.should_run(S, {}, p.root, input_count=3, now=sat22.replace(hour=21))
        check("⑪ 22시 전에는 안 돈다", not v.run and "시각" in v.reason, v.reason)
        v = gates.should_run(S, {"batch": {"recipe_synthesis_schedule": "daily"}}, p.root,
                             input_count=3, now=sat22 - timedelta(days=1))
        check("⑪ config 로 원전 기본(daily)으로 되돌릴 수 있다", v.run, v.reason)

        seen = {}
        orig = RS.run_recipe_synthesis

        def fake(paths, **kw):
            seen["paths"] = paths
            seen["logf"] = callable(kw.get("logf"))
            seen["chat"] = kw.get("chat")
            SG.signals_path(paths).write_text("", encoding="utf-8")   # 전부 아카이브된 셈
            return 1

        RS.run_recipe_synthesis = fake
        try:
            res = b.execute(p)
        finally:
            RS.run_recipe_synthesis = orig
        check("⑪ 합성기를 그 프로젝트 경로·로그 함수와 함께 부른다 (chat 은 주입하지 않는다 = 운영 체인)",
              seen.get("paths") is p and seen.get("logf") and seen.get("chat") is None, str(seen))
        check("⑪ 결과에 생성 수·입력·잔여가 남는다",
              res == {"ok": True, "entries": 3, "created": 1, "remaining": 0}, str(res))


def test_health_batch_weekly_ledger_1137():
    """#1137 — 마감 범위 수집 → 기준선 전 파일만 검사·제거 → 남은 것은 다음 토요일 · 기준선 뒤는 다음 주."""
    from unittest.mock import patch

    from master import health_check, layer2_verify
    from master.batch import health
    from master.context_search.paths import ProjectPaths, SourceScope

    KST = timezone(timedelta(hours=9))

    def git(paths, *args):
        return subprocess.run(["git", "-C", str(paths.repo), *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(paths, entries):
        for name, body in entries.items():
            (paths.repo / "pkg" / name).write_text(body, encoding="utf-8")
        git(paths, "add", "pkg")
        git(paths, "-c", "user.name=AX Test", "-c", "user.email=ax@test", "commit", "-qm", "c")
        return git(paths, "rev-parse", "HEAD")

    clean = '{"units": [{"name": "", "score": 0.1, "line": 1, "reason": "단순하다"}]}'
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "active"
        paths = ProjectPaths("active", root, scope=SourceScope(roots=("pkg",)))
        (paths.repo / "pkg").mkdir(parents=True)
        git(paths, "init", "-q", "-b", "main")
        c0 = commit(paths, {"keep.py": "k = 0\n"})
        c1 = commit(paths, {f"f{i}.py": f"v = {i}\n" for i in range(4)} | {"test_x.py": "t = 1\n"})
        tue = datetime(2026, 12, 1, 15, tzinfo=KST)
        sat = datetime(2026, 12, 5, 2, 30, tzinfo=KST)

        check("주간: 빈 목록이면 검사할 파일 0", health.count_input(paths, now=tue) == 0)
        health.add_range(root, issue=7, base=c0, end=c1, now=tue)
        health.add_range(root, issue=7, base=c0, end=c1, now=tue)
        check("주간: 같은 일감·범위는 한 번만 적힌다", len(health.read_ledger(root)["ranges"]) == 1)
        n_tue = health.count_input(paths, now=tue + timedelta(hours=1))
        check("주간: 평일 세기가 범위를 검사 대상 파일로 푼다(테스트 제외)",
              n_tue == 4
              and sorted(health.read_ledger(root)["files"]) == [f"pkg/f{i}.py" for i in range(4)]
              and health.read_ledger(root)["ranges"] == [], str((n_tue, health.read_ledger(root))))
        c2 = commit(paths, {"f0.py": "v = 10\n"})
        health.add_range(root, issue=8, base=c1, end=c2, now=tue + timedelta(days=1))
        health.count_input(paths, now=tue + timedelta(days=1))
        f0 = health.read_ledger(root)["files"]["pkg/f0.py"]
        check("주간: 같은 파일은 한 항목, 시각·일감은 최신", f0["issue"] == 8 and len(health.read_ledger(root)["files"]) == 4)

        callers = {"codex": lambda prompt: (clean, "")}
        with patch.object(health, "_now", lambda now=None: gates.health_time(now or sat)):
            # 기준선 뒤에 들어온 것은 다음 주 몫
            first = health.execute(paths, callers=callers, file_limit=3, call_limit=3)
            data = health.read_ledger(root)
            check("주간: 첫 회차가 기준선을 적고 상한만큼 검사한 뒤 목록에서 지운다",
                  data["baseline"] == "2026-12-05T02:30:00" and first["checked"] == 3
                  and len(first["remaining"]) == 1 and not first["complete"] and data["last_checked"] == "", str(first))
            later = commit(paths, {"late.py": "x = 1\n"})
            health.add_range(root, issue=9, base=c2, end=later, now=sat + timedelta(minutes=10))
            second = health.execute(paths, callers=callers, file_limit=3, call_limit=3)
            data = health.read_ledger(root)
            check("주간: 기준선 뒤 들어온 것은 남기고 그 주 몫을 끝내면 마지막 점검일을 적는다",
                  second["complete"] and second["checked"] == 1 and list(data["files"]) == ["pkg/late.py"]
                  and data["last_checked"] == "2026-12-05", str((second, data["files"])))
            check("주간: 그 주를 끝냈으면 다시 돌지 않는다",
                  health.week_done(root) and not gates.should_run_weekly_health(
                      gates.WEEKLY_HEALTH, {"batch": {"weekly_health": True}}, root, input_count=1,
                      now=sat + timedelta(hours=1)).run)
        nxt = sat + timedelta(days=7)
        with patch.object(health, "_now", lambda now=None: gates.health_time(now or nxt)):
            fresh = health.execute(paths, callers={"codex": lambda p: (None, "429 quota exhausted")},
                                   file_limit=3, call_limit=1)
            check("주간: 다음 주 기준선 전이 된 것을 검사 — 실패하면 목록에 남는다",
                  fresh["entries"] == 1 and fresh["checked"] == 0 and fresh["remaining"] == ["pkg/late.py"]
                  and "pkg/late.py" in health.read_ledger(root)["files"], str(fresh))
            # 이미 같은 내용으로 검사된 파일은 다시 검사하지 않고 지운다
            health.add_range(root, issue=10, base=c0, end=c1, now=nxt - timedelta(days=1))
            health.count_input(paths, now=nxt)
            seen = []
            again = health.execute(paths, callers={"codex": lambda p: (seen.append(p), (clean, ""))[1]},
                                   file_limit=5, call_limit=5)
            check("주간: 이미 같은 내용으로 검사된 파일은 호출 없이 지운다(f1~f3) · 바뀐 것만 검사",
                  again["complete"] and len(seen) == 1 and health.read_ledger(root)["files"] == {}, str((again, len(seen), health.read_ledger(root))))


def test_health_batch_failed_files_go_last_1298():
    """#1298 R673-1·R674-1 — 실패한 파일은 횟수를 세어 뒤로 민다. 다음 회차는 정상 대상부터 · 미룬 것은 세지 않는다."""
    from unittest.mock import patch

    from master.batch import health
    from master.context_search.paths import ProjectPaths, SourceScope

    KST = timezone(timedelta(hours=9))

    def git(paths, *args):
        return subprocess.run(["git", "-C", str(paths.repo), *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(paths, entries):
        for name, body in entries.items():
            (paths.repo / "pkg" / name).write_text(body, encoding="utf-8")
        git(paths, "add", "pkg")
        git(paths, "-c", "user.name=AX Test", "-c", "user.email=ax@test", "commit", "-qm", "c")
        return git(paths, "rev-parse", "HEAD")

    clean = '{"units": [{"name": "", "score": 0.1, "line": 1, "reason": "단순하다"}]}'
    bad = {"pkg/a0.py", "pkg/a1.py", "pkg/a2.py"}
    seen = []

    def lane(prompt):
        target = prompt.rsplit("TARGET: ", 1)[1].split("\n", 1)[0]
        seen.append(target)
        return (None, "boom") if target in bad else (clean, "")

    callers = {"agy": lane, "codex": lane, "claude": lane}
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "active"
        paths = ProjectPaths("active", root, scope=SourceScope(roots=("pkg",)))
        (paths.repo / "pkg").mkdir(parents=True)
        git(paths, "init", "-q", "-b", "main")
        c0 = commit(paths, {"keep.py": "k = 0\n"})
        c1 = commit(paths, {f"a{i}.py": f"v = {i}\n" for i in range(3)})
        c2 = commit(paths, {"z_ok.py": "z = 1\n"})
        tue = datetime(2026, 12, 1, 15, tzinfo=KST)
        sat = datetime(2026, 12, 5, 2, 30, tzinfo=KST)
        health.add_range(root, issue=7, base=c0, end=c1, now=tue)
        health.add_range(root, issue=8, base=c1, end=c2, now=tue + timedelta(hours=1))
        health.count_input(paths, now=tue + timedelta(hours=2))
        data = health.read_ledger(root)
        check("#1298 옛 장부 항목(실패 횟수 없음)도 그대로 읽힌다",
              all("fails" not in f for f in data["files"].values()) and len(health.due(data, "9999")) == 4, str(data))
        with patch.object(health, "_now", lambda now=None: gates.health_time(now or sat)):
            first = health.execute(paths, callers=callers, file_limit=3, call_limit=9)
            data = health.read_ledger(root)
            check("#1298 첫 회차: 먼저 들어온 실패 3개를 검사하고 실패 횟수 1",
                  sorted(first["failed"]) == sorted(bad)
                  and all(data["files"][t].get("fails") == 1 for t in bad), str((first, data["files"])))
            seen.clear()
            second = health.execute(paths, callers=callers, file_limit=1, call_limit=9)
            data = health.read_ledger(root)
            check("#1298 다음 회차는 실패 이력 없는 정상 대상부터(고착 없음)",
                  seen == ["pkg/z_ok.py"] and second["checked"] == 1 and "pkg/z_ok.py" not in data["files"],
                  str((seen, second, data["files"])))
            seen.clear()
            third = health.execute(paths, callers=callers, file_limit=3, call_limit=1)
            data = health.read_ledger(root)
            counts = {t: data["files"][t].get("fails") for t in bad}
            check("#1298 호출 상한으로 미룬 것은 실패 횟수를 올리지 않는다",
                  third["deferred"] and not third["failed"] and sorted(counts.values()) == [1, 1, 1], str((third, counts)))


def test_health_batch_schedule():
    on = {"batch": {"weekly_health": True}}
    schedule = gates.WEEKLY_HEALTH
    with tempfile.TemporaryDirectory() as tmp:
        paths = _paths(tmp)
        before = datetime(2026, 12, 4, 16, 59, tzinfo=timezone.utc)
        after = before + timedelta(minutes=1)
        check("주말 건강도: 토요일 02시 KST 이전에는 차단", not gates.should_run_weekly_health(
            schedule, on, paths.root, input_count=1, now=before).run)
        check("주말 건강도: 토요일 02시 KST부터 실행", gates.should_run_weekly_health(
            schedule, on, paths.root, input_count=1, now=after).run)
        check("주말 건강도: 설정으로 켜지 않으면 돌지 않음", not gates.should_run_weekly_health(
            schedule, {}, paths.root, input_count=1, now=after).run)
        check("주말 건강도: 일요일에는 실행하지 않음", not gates.should_run_weekly_health(
            schedule, on, paths.root, input_count=1, now=after + timedelta(days=1)).run)
        check("주말 건강도: 목록이 비면 돌지 않음", not gates.should_run_weekly_health(
            schedule, on, paths.root, input_count=0, now=after).run)
        gates.write_marker(paths.root, schedule.key, now=gates.health_time(after))
        check("주말 건강도: 마커가 있어도 그 주 목록을 못 끝냈으면 매시간 이어 간다", gates.should_run_weekly_health(
            schedule, on, paths.root, input_count=1, now=after + timedelta(hours=1)).run)


def test_health_batch_static_removes_only_stored_results():
    """#1209 — HTML and CLI read the same persisted results without model calls."""
    from master import diagnostic_store, health_check, layer2_verify
    from master.batch import health
    from master.context_search.paths import ProjectPaths, SourceScope

    with tempfile.TemporaryDirectory() as tmp:
        paths = ProjectPaths(health_check.STATIC_PROJECT, Path(tmp), scope=SourceScope(roots=("pkg",)))
        pkg = paths.repo / "pkg"
        pkg.mkdir(parents=True)

        def git(*args):
            return subprocess.run(["git", "-C", str(paths.repo), *args], check=True,
                                  capture_output=True, text=True).stdout.strip()

        def commit():
            git("add", "-A")
            git("-c", "user.name=AX Test", "-c", "user.email=ax@test", "commit", "-qm", "c")
            return git("rev-parse", "HEAD")

        git("init", "-q", "-b", "main")
        (pkg / "unchanged.py").write_text("# TODO: 이전 파일\nx = 0\n", encoding="utf-8")
        base = commit()
        good = pkg / "한 글.py"
        good.write_text("# TODO: 대상\nx = 1\n", encoding="utf-8")
        bad = pkg / "bad.py"
        bad.write_text("def broken(:\n", encoding="utf-8")
        change = commit()
        saturday = datetime(2026, 12, 5, 2, 30)
        health.add_range(paths.root, issue=1209, base=base, end=change, now=saturday - timedelta(days=2))

        with patch.object(health, "_now", return_value=saturday), \
                patch.object(layer2_verify, "call_codex_why", side_effect=AssertionError("LLM 호출")), \
                patch.object(layer2_verify, "call_claude_why", side_effect=AssertionError("LLM 호출")):
            first = health.execute_local(paths)
            stored = diagnostic_store.latest_checked(paths, health_check.STATIC_RULE_VERSION)
            check("정적 주말 검사: 저장 성공한 한글 경로만 제거 · 파싱 실패는 잔여 · 호출 0",
                  first["entries"] == 2 and first["checked"] == 1 and first["calls"] == 0
                  and first["remaining"] == ["pkg/bad.py"] and set(stored) == {"pkg/한 글.py"},
                  str(first))
            bad.write_text("x = 2\n", encoding="utf-8")
            commit()
            retry = health.execute_local(paths)
            check("정적 주말 검사: 실패분을 다음 회차에 저장하고 나면 주간 목록 완료",
                  retry["complete"] and retry["checked"] == 1 and retry["calls"] == 0
                  and health.read_ledger(paths.root)["last_checked"] == "2026-12-05", str(retry))


def test_health_batch_static_skips_same_content_without_file_cap_1215():
    """#1215 — 정적 주간 경로는 같은 내용 hc-static 기록을 빼고, 회당 파일 상한 없이 한 회차에 끝낸다."""
    from master import diagnostic_store, health_check, layer2_verify
    from master.batch import health
    from master.context_search.paths import ProjectPaths, SourceScope

    with tempfile.TemporaryDirectory() as tmp:
        paths = ProjectPaths(health_check.STATIC_PROJECT, Path(tmp), scope=SourceScope(roots=("pkg",)))
        pkg = paths.repo / "pkg"
        pkg.mkdir(parents=True)

        def git(*args):
            return subprocess.run(["git", "-C", str(paths.repo), *args], check=True,
                                  capture_output=True, text=True).stdout.strip()

        def commit():
            git("add", "-A")
            git("-c", "user.name=AX Test", "-c", "user.email=ax@test", "commit", "-qm", "c")
            return git("rev-parse", "HEAD")

        git("init", "-q", "-b", "main")
        (pkg / "keep.txt").write_text("base\n", encoding="utf-8")
        base = commit()
        names = [f"pkg/m{i}.py" for i in range(5)]
        for i, name in enumerate(names):
            (paths.repo / name).write_text(f"# TODO: {i}\nx = {i}\n", encoding="utf-8")
        first_end = commit()
        week1 = datetime(2026, 12, 5, 2, 30)
        health.add_range(paths.root, issue=1, base=base, end=first_end, now=week1 - timedelta(days=2))

        with patch.object(layer2_verify, "call_codex_why", side_effect=AssertionError("LLM 호출")), \
                patch.object(layer2_verify, "call_claude_why", side_effect=AssertionError("LLM 호출")):
            with patch.object(health, "_now", return_value=week1):
                first = health.execute_local(paths)
            check("#1215 정적 주간: 상한 3 을 넘는 5개도 한 회차에 끝난다",
                  first["complete"] and first["entries"] == 5 and first["checked"] == 5
                  and first["remaining"] == [] and first["calls"] == 0, str(first))

            (paths.repo / names[2]).write_text("# TODO: 바뀜\nx = 20\n", encoding="utf-8")
            second_end = commit()
            week2 = datetime(2026, 12, 12, 2, 30)
            health.add_range(paths.root, issue=2, base=base, end=second_end, now=week2 - timedelta(days=2))
            with patch.object(health, "_now", return_value=week2):
                second = health.execute_local(paths)
            stored = diagnostic_store.latest_checked(paths, health_check.STATIC_RULE_VERSION)
            check("#1215 정적 주간: 같은 내용 hc-static 기록 4개는 빼고 바뀐 1개만 채점",
                  second["complete"] and second["entries"] == 1 and second["checked"] == 1
                  and stored[names[2]]["revision"] == second_end
                  and all(stored[n]["revision"] == first_end for n in names if n != names[2]), str(second))


def test_candidates_run_last_within_unit_timeout():
    """`#1110` — 남은 시간을 다 쓰는 배치가 맨 뒤이고, 유닛 제한 전에 끝낼 시각을 받는다."""
    last = R.BATCHES[-1]
    check("기각 후보 수집이 배치 맨 뒤다", last.schedule.key == gates.DISMISSAL_CANDIDATES.key)
    unit = (Path(R.__file__).parents[1] / "systemd" / "ax-batch.service").read_text(encoding="utf-8")
    limit = int(re.search(r"^TimeoutStartSec=(\d+)", unit, re.M).group(1))
    check("배치 마감이 유닛 제한보다 앞이다", R.RUN_SECONDS < limit)
    seen = []

    def collect(paths, *, deadline):
        seen.append(deadline - time.monotonic())
        return {"ok": True, "complete": False, "unjudged": [], "judged": 1}

    with tempfile.TemporaryDirectory() as d, \
            patch.object(R, "BATCHES", [replace(last, gate=None, count_input=lambda _: 1)]), \
            patch.object(gates, "should_run", lambda *a, **k: gates.Verdict(True, "검사", last.schedule.key)), \
            patch("master.context_synth.dismissal_candidates.collect", collect):
        out = R.run(Paths(Path(d)), {})
    check("수집에 배치 마감 시각을 넘긴다", len(seen) == 1 and 0 < seen[0] <= R.RUN_SECONDS)
    check("미완료는 오류가 아니다", out[0].ran and not out[0].error)


def test_health_batch_claude_fallback_is_read_only_1135():
    """#1135 — 주말 배치가 codex 와 claude(격리 workdir) 두 호출기를 준다. agy 는 주지 않는다."""
    from master import layer2_verify
    from master.batch import health
    seen = {}

    def fake_execute(paths, *, callers, deadline):
        seen["lanes"] = sorted(callers)
        callers["claude"]("prompt")
        return {}

    def claude(prompt, *, workdir, timeout):
        seen["claude"] = (workdir, timeout)
        return "ok", ""

    with patch.object(health, "execute", fake_execute), patch.object(layer2_verify, "call_claude_why", claude):
        health.execute_local(type("Paths", (), {"name": "Other"})())
    workdir, timeout = seen["claude"]
    check("#1135 주말 배치 호출기 = codex·claude (agy 없음)", seen["lanes"] == ["claude", "codex"], str(seen))
    check("#1135 claude 에 격리 workdir·호출 시간 상한", "ax-weekly-health-" in workdir
          and 0 < timeout <= health.SECONDS_PER_CALL, str(seen["claude"]))


def test_health_batch_line_1214():
    """#1214 — 주간 건강도 결과 줄은 execute 반환 계약(baseline·revision)으로 찍힌다(base 없음)."""
    shapes = {
        "진행 중": {"ok": True, "complete": False, "entries": 76, "baseline": "2026-12-12T22:18:22",
                  "revision": "b3cdd8052d5787fe5010", "checked": 3, "failed": {}, "deferred": {},
                  "remaining": ["a.py"] * 73, "calls": 0},
        "완료": {"ok": True, "complete": True, "entries": 0, "baseline": "2026-12-12T22:18:22",
               "revision": "b3cdd8052d5787fe5010", "checked": 0, "failed": {}, "deferred": {},
               "remaining": [], "calls": 0},
    }
    for name, result in shapes.items():
        o = R.Outcome(key=gates.WEEKLY_HEALTH.key, label="주말", ran=True, result=result)
        try:
            line = o.line()
        except Exception as e:  # noqa: BLE001 — 출력 실패 자체가 판정 대상
            line = f"{type(e).__name__}: {e}"
        check(f"#1214 주간 결과 줄({name}) 기준선·리비전", "기준선 2026-12-12T22:18:22 · 리비전 b3cdd8052d57" in line, line)
        check(f"#1214 주간 결과 줄({name}) 집계", f"대상 {result['entries']}건" in line
              and f"남은 {len(result['remaining'])}" in line
              and ("범위 완료" if result["complete"] else "이어서 검사") in line, line)


def test_health_batch_review_fixes_1303():
    """#1303 — 장부 형식(A)·이월 표시(B·C)·못 푼 범위 보류(F)·잠금 밖 git(G)·지운 파일 제외(J)."""
    import fcntl
    from unittest.mock import patch

    from master import health_check, health_common
    from master.batch import health
    from master.context_search.paths import ProjectPaths, SourceScope

    KST = timezone(timedelta(hours=9))

    def git(paths, *args):
        return subprocess.run(["git", "-C", str(paths.repo), *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "active"
        root.mkdir()
        # A — 객체가 아닌 장부는 형식 오류(ValueError)
        for broken in ("null", "[]", '"x"'):
            (root / health.LEDGER).write_text(broken, encoding="utf-8")
            try:
                health.read_ledger(root)
                got = "통과"
            except Exception as e:                           # noqa: BLE001 — 고치기 전 모양
                got = type(e).__name__
            check(f"#1303 A 장부 {broken} → ValueError", got == "ValueError", got)
        (root / health.LEDGER).unlink()

        # B — 결과 줄에 이월 건수
        o = R.Outcome(key=gates.WEEKLY_HEALTH.key, label="주말", ran=True, result={
            "ok": True, "complete": False, "entries": 3, "baseline": "b", "revision": "r" * 12, "checked": 0,
            "failed": {}, "deferred": {"a.py": "x", "b.py": "y"}, "remaining": ["a.py", "b.py", "c.py"], "calls": 0})
        check("#1303 B 결과 줄에 이월 2", "이월 2" in o.line(), o.line())

        paths = ProjectPaths("active", root, scope=SourceScope(roots=("pkg",)))
        (paths.repo / "pkg").mkdir(parents=True)
        git(paths, "init", "-q", "-b", "main")
        for name in ("a.py", "b.py"):
            (paths.repo / "pkg" / name).write_text("v = 1\n", encoding="utf-8")
        git(paths, "add", "pkg")
        git(paths, "-c", "user.name=AX Test", "-c", "user.email=ax@test", "commit", "-qm", "c")

        # F — 못 푼 범위는 첫 실패만 경고, 상한을 넘으면 보류(held)로 옮기고 지우지 않는다
        logs = []
        bad = {"issue": 1, "base": "a" * 40, "end": "b" * 40, "at": "2026-12-01T00:00:00"}
        data = {**health.empty(), "ranges": [dict(bad)]}

        def no_rev(*a, **k):
            raise health_common.HealthError("없는 리비전")
        with patch.object(health, "log", logs.append):
            for _ in range(health.HOLD_AFTER + 1):
                health.expand(paths, data, git=no_rev)
        check("#1303 F 첫 실패만 [주의] 경고", sum("[주의]" in m for m in logs) == 1, str(logs[:3]))
        check("#1303 F 상한 넘으면 held 로(삭제 없음) · [중요] 1회",
              data["ranges"] == [] and [(h["issue"], h["base"]) for h in data["held"]] == [(1, bad["base"])]
              and sum("[중요]" in m for m in logs) == 1, str((data, logs[-2:])))

        # G — git 조회 동안 장부 잠금을 쥐지 않는다 · 그 사이 마감이 넣은 범위는 보존된다
        c0 = git(paths, "rev-parse", "HEAD")
        (paths.repo / "pkg" / "a.py").write_text("v = 2\n", encoding="utf-8")
        git(paths, "-c", "user.name=AX Test", "-c", "user.email=ax@test", "commit", "-qam", "c2")
        c1 = git(paths, "rev-parse", "HEAD")
        tue = datetime(2026, 12, 1, 15, tzinfo=KST)
        health.add_range(root, issue=5, base=c0, end=c1, now=tue)
        held, added = [], []

        def probe(repo, *args):
            with (root / ".health_week.lock").open("a") as f:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    fcntl.flock(f, fcntl.LOCK_UN)
                    held.append(False)
                except BlockingIOError:
                    held.append(True)
            if args[0] == "diff" and not added:
                added.append(1)
                health.add_range(root, issue=6, base=c0, end=c1, now=tue + timedelta(minutes=1))
            return health_common._git(repo, *args)
        health.count_input(paths, now=tue + timedelta(hours=1), git=probe)
        led = health.read_ledger(root)
        check("#1303 G count_input 의 git 조회 동안 잠금 없음", held and not any(held), str(held))
        check("#1303 G 그 사이 마감이 넣은 범위가 남는다", [r["issue"] for r in led["ranges"]] == [6]
              and "pkg/a.py" in led["files"], str(led))

        # J — HEAD 에서 지운 파일은 수동 정적 검사 대상이 아니다(장부는 그대로)
        data = health.read_ledger(root)
        data["files"]["pkg/gone.py"] = {"at": "2026-11-01T00:00:00", "issue": 1}
        health.save_ledger(root, data)
        _, targets = health.screening_input(paths, now=tue + timedelta(days=30))
        check("#1303 J 지운 파일 제외 · 장부 유지", "pkg/gone.py" not in targets
              and "pkg/gone.py" in health.read_ledger(root)["files"], str(targets))

        # C — 대상이 모두 이월이면 「대상 없음」 과 구분된 로그
        seen = []
        with patch.object(health_check, "log", seen.append):
            scope = health_common.Scope(revision=c1, base="", targets=["pkg/a.py"], excluded={}, deleted=[],
                                        label="이월")
            res = health_check.run_scope(paths, scope, callers={"codex": lambda p: (None, "x")}, run_id="r1303",
                                         budget=health_check.CallBudget(1, time.monotonic() - 1))
        check("#1303 C 모두 이월 → 이월 로그(대상 없음 아님)", res.deferred and any("이월" in m for m in seen)
              and not any("검사 대상이 없다" in m for m in seen), str((res.deferred, seen[-2:])))


def main() -> int:
    for fn in (test_health_batch_review_fixes_1303, test_health_batch_failed_files_go_last_1298,
               test_health_batch_static_skips_same_content_without_file_cap_1215, test_health_batch_line_1214, test_health_batch_claude_fallback_is_read_only_1135, test_candidates_run_last_within_unit_timeout,
               test_health_batch_weekly_ledger_1137, test_health_batch_schedule,
               test_health_batch_static_removes_only_stored_results,
               test_recipe_synthesis_batch_is_wired,
               test_cloud_revalidation_counts_tasks_and_runs_both_halves,
               test_weekly_plan_gate_is_origin_shape,
               test_weekly_plan_batch_is_wired_without_redmine,
               test_each_condition_blocks_alone, test_config_overrides_use_origin_key_names,
               test_marker_gap_blocks, test_broken_marker_is_treated_as_absent,
               test_marker_only_on_success, test_exception_is_not_swallowed,
               test_force_skips_time_gate_only, test_plan_has_no_side_effects,
               test_thin_sample_withholds_verdict, test_rrf_simulation_runs_with_channel_fields,
               test_channel_fields_absent_means_empty_rrf,
               test_thesaurus_candidates_need_repetition):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_batch: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
