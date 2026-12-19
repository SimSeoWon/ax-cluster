"""용어 해소·컨텍스트 검색·RAG 라벨·검색 감사 도구 (ax-projects MCP, #1279 분할)."""
from __future__ import annotations

import json

from .app import _fail, mcp


# ── 시소러스 (중 1.4) — [중요] **마스터는 사람에게 묻지 않는다. 물을 재료를 준다.** ─────────
#
# 작업 PC 의 Claude 가 이 도구로 대괄호 토큰을 먼저 조회하고, **미등록이면 사용자에게
# 묻는다.** 마스터가 입력을 기다리면 서비스가 멈춘다(§2 — 인프라지 작업장이 아니다).
#
#   Claude: resolve_terms(["몬스터", "미션시스템"])
#     → known: {"미션시스템": "AlphaManager_Mission"}
#     → unresolved: [{term:"몬스터", question:"…혹시 `AMonster`·`MonsterCharacter` 인가?"}]
#   Claude → 사용자에게 그 질문을 던진다
#   사용자 → "AMonster 맞아"
#   Claude: add_alias("AMonster", "몬스터")   → 다음 검색부터 자동 확장, 영구히 남는다

@mcp.tool()
def resolve_terms_tool(terms: list[str]) -> str:
    """`[대괄호]` 토큰이 시소러스에 있는지 조회하고, **없으면 후보를 붙여 돌려준다.**

    사용자에게 묻는 것은 **호출자(Claude)의 몫**이다 — `unresolved[].question` 을 그대로
    쓰면 된다. 후보는 클래스 그래프 실측과 검색 결과에서만 만든다(지어내지 않는다).
    """
    try:
        from ...context_search import thesaurus as th
        from ...context_search.paths import resolve as resolve_paths
        from ...context_search.search import open_search

        paths = resolve_paths("")
        try:
            searcher = open_search("")
        except Exception:                                # noqa: BLE001
            searcher = None                              # 색인이 없어도 별칭 조회는 된다
        r = th.resolve(paths, list(terms or []), searcher=searcher)
        return json.dumps({
            "ok": True,
            "project": paths.name,
            "known": r.known,
            "expansion": r.expansion,
            "needs_user": r.needs_user,
            "unresolved": [
                {"term": u.term,
                 "question": u.question,
                 "candidates": [{"class": c.class_name, "why": c.why, "file": c.file}
                                for c in u.candidates]}
                for u in r.unresolved
            ],
            "summary": r.summary,
        }, ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def add_alias_tool(class_name: str, term: str) -> str:
    """사용자가 확인해 준 별칭을 등록한다. **기존 별칭에 합친다 — 덮어쓰지 않는다.**

    [중요] 사용자가 **명시로 확인한 것만** 부를 것. 추측으로 등록하면 검색이 조용히 오염된다
    (원본 규약: silently auto-add 금지).
    """
    try:
        from ...context_search import thesaurus as th
        from ...context_search.paths import resolve as resolve_paths

        paths = resolve_paths("")
        status = th.register(paths, class_name, term)
        notes = {
            "added": "등록했다(온톨로지 yaml). 다음 검색부터 자동 확장된다",
            "added_unmeasured": "등록했다 — [주의] DF 를 잴 수 없어 범용어 판정은 못 했다",
            "added_side": "등록했다(폴백 저장소 — 그 클래스의 온톨로지 yaml 이 아직 없다). "
                          "다음 검색부터 자동 확장된다",
            "added_side_unmeasured": "등록했다(폴백 저장소) — [주의] DF 를 잴 수 없어 "
                                     "범용어 판정은 못 했다",
            "noop": "이미 등록돼 있다",
            "not_found": f"`{class_name}` 은 클래스 그래프에 없다 — 클래스명을 확인하라",
        }
        # rejected_short / rejected_generic 은 status 자체가 사유 문장을 담는다
        return json.dumps({
            "ok": status.startswith("added") or status == "noop",
            "status": status,
            "class": class_name,
            "term": term,
            "note": notes.get(status, status),
        }, ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def mark_not_a_class_tool(term: str) -> str:
    """사용자가 "그건 클래스가 아니다" 라고 답했을 때 기억한다. **다음부터 묻지 않는다.**

    [중요] 실측으로 필요해진 도구다 — `[완료]`·`[연출]` 같은 **상태·개념**은 대응 클래스가
    없는데 후보 생성기가 어휘상 가까운 무관한 클래스를 내민다. 기록하지 않으면 같은 말을
    매번 다시 묻게 되고, 그러면 사용자가 이 기능을 꺼 버린다.
    """
    try:
        from ...context_search import thesaurus as th
        from ...context_search.paths import resolve as resolve_paths

        paths = resolve_paths("")
        status = th.ignore(paths, term)
        return json.dumps({
            "ok": status != "not_found",
            "status": status,
            "term": term,
            "note": "다음부터 이 표현은 묻지 않는다" if status == "added" else "이미 기록돼 있다",
        }, ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def search_context_tool(query: str, limit: int = 8, *, task_type: str = "",
                        user_request: str | None = None, request_id: str = "",
                        session_id: str = "", work_id: str = "", issue_id: int = 0,
                        purpose: str = "") -> str:
    """[중요] **검색 입구는 이것 하나다.** 대괄호 해석 → 시소러스 확장 → 검색을 한 번에 한다.

    작업장의 Claude 는 이 도구만 부르면 된다. 순서를 스스로 조립할 필요가 없다 —
    따로 두면 순서를 틀리거나 시소러스를 건너뛴다.

        query: "[미션시스템]에서 [완료]시 [연출] 부분이 어디야?"
          ① 대괄호 토큰 추출        → ["미션시스템","완료","연출"]
          ② 시소러스 조회           → known / unresolved(+후보)
          ③ 아는 별칭을 질의에 덧붙임 → "미션시스템 완료 연출 UAlphaManager_Mission"
          ④ 벡터+BM25 융합 검색

    사용자 명령으로 검색하면 task_type='user_command', user_request에는 실제 명령을
    요약하지 않고 그대로 넣는다. 같은 명령의 후속 검색에는 반환 request_id를 재사용한다.
    자동 리뷰 등은 task_type='automatic_review'처럼 작업을 분류하고 원문을 만들지 않는다.

    반환에 `ask` 가 있으면 **그 문장을 사용자에게 그대로 물어라.** 답을 받으면
    `add_alias_tool(클래스, 표현)` 으로 등록한다 — 다음 검색부터 자동 확장된다.
    클래스가 아니라고 하면 `mark_not_a_class_tool(표현)`.
    [중요] **대괄호는 클래스에만 쓴다** — 상태·개념(`[완료]`)에 쓰면 매번 되묻게 된다.

    등록은 **검색을 막지 않는다.** 모르는 별칭이 있어도 결과는 그대로 돌려준다 —
    사람을 기다리는 인프라를 만들지 않는다(§2).

    `issue_id`·`purpose` (`#855`) — 이 검색이 어느 일감의 무엇을 찾는지. `issue_id` 를 비우면 진행 중 일감
    잠금(`issue_start`)에서 관측값을 찍고, 잠금이 없으면 비운다(지어내지 않는다). `purpose` 는 이 검색 하나의
    목적(예: 「원인 코드 위치」)을 한 줄로 — 같은 요청 안에서도 검색마다 다르다.
    연결된 일감이 있으면 그 시점 제목·「문제·맥락」·작업중 태스크를 로그에 함께 남긴다(`#979`).
    """
    # 🔴 #1079: a wayfinder Root is a map, never a work area — refuse before searching or logging.
    if _issue_number(issue_id) > 0:
        from ... import wayfinder
        refused = wayfinder.root_guard(_issue_number(issue_id))
        if refused is not None:
            return json.dumps(refused, ensure_ascii=False)
    # #837: user_request is the original command, never a paraphrase of query.
    # Native MCP callers supply it explicitly; only input hooks can mark it captured.
    from ...context_search import search_log
    with search_log.search_context(caller="mcp_direct", task_type=task_type or "unclassified",
                                   user_request=user_request,
                                   user_request_source="provided" if user_request is not None else "missing",
                                   request_id=request_id, session_id=session_id, work_id=work_id,
                                   llm_query=query, **_search_links(issue_id, purpose)):
        return _search_context(query, limit)


def _issue_number(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _search_links(issue_id=0, purpose: str = "", *, source: str = "provided") -> dict:
    """🔴 `#855` — 검색 로그에 남길 **관측 가능한** 연결. 빈 값은 키 자체를 넣지 않는다.

    `issue_id` 가 오면 그 값(`issue_id_source` = `source`), 없으면 마운트된 프로젝트의 진행 중 일감 잠금
    (`issue_lock.current`) — 둘 다 없으면 연결 없음이다. 원문 속 숫자로 추정하지 않는다(그건 화면의 후보 표시 몫).
    잠금 조회 실패는 검색을 막지 않는다 — 연결을 못 찍은 것이지 검색 실패가 아니다.
    """
    out: dict = {}
    try:
        n = int(issue_id or 0)
    except (TypeError, ValueError):
        n = 0
    if n > 0:
        out.update(issue_id=n, issue_id_source=source)
    else:
        try:
            from ... import issue_lock
            from ...context_search.paths import resolve as resolve_paths
            cur = issue_lock.current(resolve_paths("").root)
            if cur and int(cur.get("issue_id") or 0) > 0:
                out.update(issue_id=int(cur["issue_id"]), issue_id_source="issue_lock")
        except Exception:                                    # noqa: BLE001 — 연결 없음으로 둔다
            pass
    if out.get("issue_id"):
        # 🔴 `#979` — 번호만으로는 「N번 진행하자」가 무엇이었는지 모른다. 그 시점 제목·「문제·맥락」·작업중
        #    태스크를 함께 남긴다. 조회 실패는 `status: fetch_failed` 로 남고 검색은 막지 않는다.
        #    연결이 없으면(잠금 없음) 이 키도 없다 — `issue_id` 부재가 곧 「연결 없음」이다.
        try:
            from ... import issue_snapshot
            out["issue_snapshot"] = issue_snapshot.snapshot(out["issue_id"])
        except Exception as e:                               # noqa: BLE001 — 기록 실패로만 남긴다
            out["issue_snapshot"] = {"issue_id": out["issue_id"], "status": "fetch_failed",
                                     "why": f"{type(e).__name__}: {str(e)[:120]}"}
    if (purpose or "").strip():
        out["purpose"] = purpose.strip()[:200]
    return out



@mcp.tool()
def rag_label_tool(evidence: str, adoption: str, search_id: str = "", request_id: str = "",
                   status: str = "후보", basis: list[str] | None = None, reviewer: str = "",
                   note: str = "") -> str:
    """RAG 검색·요청 하나에 **평가 판정**을 남긴다 (`#855`) — 원본 검색 로그는 바꾸지 않는다.

    대상은 `search_id`(검색 하나) 또는 `request_id`(요청 묶음) 중 하나. 마운트된 프로젝트 트윈의
    `rag_labels/labels.jsonl` 에 덧붙이고 같은 대상은 최신 판정이 유효하다.
        evidence  근거 제공: 있음 · 일부 · 없음 · 확인불가
        adoption  채택: 직접 · 간접 · 확인불가
        status    후보 · 확정(확정은 reviewer 와 basis 필수)
    [중요] 「직접」 채택은 basis 에 산출물 근거(커밋 해시 · `#N T#` · `파일:줄`)가 있어야 한다 — 같은 모듈이
    나중에 수정됐다는 사실이나 자기 보고는 직접 증거가 아니다. 판정이 어려우면 「확인불가」로 남긴다.
    """
    from ...context_search import rag_labels as RL
    from ...context_search.paths import resolve as resolve_paths
    if bool(search_id) == bool(request_id):
        return json.dumps({"ok": False, "error": "search_id 와 request_id 중 하나만 준다"}, ensure_ascii=False)
    try:
        rec = RL.add(resolve_paths(""), target="search" if search_id else "request",
                     target_id=search_id or request_id, evidence=evidence, adoption=adoption,
                     status=status, basis=basis or [], reviewer=reviewer, note=note)
    except RL.LabelError as e:
        return json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False)
    except Exception as e:                                   # noqa: BLE001 — R448-4 마운트·I/O 도 ok:false 계약
        return json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"}, ensure_ascii=False)
    return json.dumps({"ok": True, "label": rec}, ensure_ascii=False)


@mcp.tool()
def rag_labels_tool(issue_id: int = 0, request_id: str = "", task_type: str = "user_command") -> str:
    """RAG 평가 판정 조회 (`#855`) — 분모(요청·검색·문서)·행별 판정·요약 집계와 일치 검사 결과.

    `issue_id` 면 그 일감에 **관측 연결된** 검색만 분모로 센다. `request_id` 면 그 요청의 판정 행만 돌려준다.
    `problems` 가 비어 있지 않으면 집계가 행별 판정과 어긋난 것이다 — 수치를 쓰기 전에 본다.
    [주의] 「결과 있음」 비율은 적중률·반영률이 아니다 — 판정된 것(labeled)과 아닌 것(unlabeled)을 나눠 읽는다.
    """
    from ...context_search import rag_labels as RL
    from ...context_search.paths import resolve as resolve_paths
    rep = RL.summary(resolve_paths(""), issue_id=issue_id, task_type=task_type)
    problems = RL.check(rep)
    if request_id:
        rep["rows"] = [r for r in rep["rows"] if r.get("request_id") == request_id]
    return json.dumps({"ok": True, **rep, "problems": problems}, ensure_ascii=False)

def _search_context(query: str, limit: int) -> str:
    paths = None
    searcher = None
    try:
        from ...context_search import thesaurus as th
        from ...context_search.paths import resolve as resolve_paths
        from ...context_search.search import focus, open_search
        from ...search_warning_fields import search_warning_fields   # #1302 — 웹 UI 와 분리

        paths = resolve_paths("")
        searcher = open_search("")
        terms = [t for t in focus(query).split() if t] if query else []
        bracketed = focus(query) != (query or "")

        res = th.resolve(paths, terms, searcher=searcher) if bracketed else th.Resolution()
        # ③ 아는 별칭을 덧붙인다 — 대괄호를 안 썼으면 원문 그대로 간다.
        q = " ".join([focus(query)] + res.expansion) if bracketed else query
        hits = searcher.search(q, limit=limit)

        # ⑤ [중요] **실증 로그** (소 3.4.5 · `#193`) — 원전도 MCP/HTTP **표면**에서 기록한다.
        #    기록하는 질의는 **받은 그대로**(`query`)다 — 원전 `combined_search` 가 확장 전
        #    파라미터를 넘기는 것과 같다. 기록 실패는 **검색을 막지 않는다**(fail-open)지만
        #    조용하지도 않다 — 응답의 `logged` 로 나간다.
        logged = getattr(searcher, "last_log_result", {"ok": False})

        return json.dumps({
            "ok": True,
            "project": paths.name,
            "query_used": q,
            "bracket_terms": terms if bracketed else [],
            "thesaurus": {
                "known": res.known,
                "expansion": res.expansion,
                "summary": res.summary,
            },
            # [중요] 사용자에게 물을 문장. 비어 있으면 물을 것이 없다.
            "ask": [u.question for u in res.unresolved],
            "unresolved_terms": [u.term for u in res.unresolved],
            "hits": [h.to_dict() for h in hits],
            # 확정 H 경고(`#1131`) — 순위·로그 뒤, 히트 밖 별도 필드. 실패는 검색을 막지 않는다.
            **search_warning_fields(paths, hits),
            # [주의] 기록이 실패하면 사유를 그대로 실어 보낸다 — 조용히 사라지지 않게.
            "logged": logged.get("ok", False),
            "search_id": logged.get("search_id"),
            "request_id": logged.get("request_id"),
            **({"log_error": logged.get("reason", "")} if not logged.get("ok") else {}),
        }, ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        if paths is not None and not getattr(searcher, "last_log_result", None):
            from ...context_search import search_log
            logged = search_log.log_search(paths, query=query, error=f"{type(e).__name__}: {e}")
            if not logged.get("ok"):
                import logging
                logging.getLogger(__name__).error("RAG log write failed: %s", logged.get("reason"))
        return _fail(e)


@mcp.tool()
def audit_context_tool(sample: int = 5, repair: bool = False) -> str:
    """트윈 문서(컨텍스트 MD) 건강 진단 — [중요] **읽기 전용이 기본, LLM 0** (소 3.4.1).

    원전 `audit_context_md` 이식. 8분류로 나눈다:

        valid · pence_wrapped · natural_prefix · shell_only · empty_summary
        no_frontmatter · dir_named · [중요] orphan_stem (대응 소스가 없는 좀비 문서)

    `repair=True` 를 주면 **LLM 0 으로 고칠 수 있는 것만**(펜스·자연어 도입부) 고친다.
    [중요] `dir_named`·`orphan_stem` 은 **절대 옮기지 않는다** — 트윈 문서를 이동하는 것은
    사람의 판단이다(`work/cleanup.py` 와 같은 결).

    [주의] 걷어낸 뒤 **다시 분류해서 나아지는 것만** 고친다 — 고쳐서 더 나빠지는 것을 막는다.
    """
    try:
        from ...context_search import context_audit as ca
        from ...context_search.paths import resolve as resolve_paths

        paths = resolve_paths("")
        result = ca.audit(paths.context, paths.repo)
        if result.get("error"):
            return json.dumps({"ok": False, "error": result["error"]}, ensure_ascii=False)

        payload = {
            "ok": True,
            "project": paths.name,
            "total": result["total"],
            "counts": {k: len(v) for k, v in result["categories"].items()},
            "unreadable": result["unreadable"][:sample],
            "samples": {k: v[:sample] for k, v in result["categories"].items()
                        if v and k != "valid"},
            "report": ca.format_report(result, sample_per_cat=sample),
        }
        plan = ca.plan_repair(paths.context, result)
        payload["repair_plan"] = {"fixable": len(plan["fixable"]),
                                  "refused": plan["refused"][:sample]}
        if repair:
            applied = ca.apply_repair(paths.context, plan)
            payload["repaired"] = {"fixed": len(applied["fixed"]),
                                   "failed": applied["failed"][:sample]}
        return json.dumps(payload, ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def analyze_search_log_tool(since: str = "", until: str = "", compare_at: str = "") -> str:
    """검색 로그 분석 리포트 — 채널 기여도·언어 갭·RRF k 튜닝 (소 3.4.2, **stdlib·LLM 0**).

    원전 `audit_tools.analyze_search_log` 이식. [중요] **표본이 30건 미만이면 판단을 보류**하고
    수치만 낸다 — 얇은 데이터로 채널 결론을 내리지 않는다.

    `compare_at` 에 날짜를 주면 그 시점 기준 **Pre/Post 두 창**으로 비교한다(색인·가중치를
    바꾼 뒤 효과를 보는 자리).
    """
    try:
        from ...context_search import search_log_analyzer as sla
        from ...context_search.paths import resolve as resolve_paths

        paths = resolve_paths("")
        return json.dumps({
            "ok": True,
            "project": paths.name,
            "log": str(paths.search_log),
            "report": sla.analyze(paths.search_log, since=since, until=until,
                                  compare_at=compare_at),
        }, ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)
