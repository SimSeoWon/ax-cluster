"""MCP 서버 모듈 회귀 테스트 — pytest 없이 그대로 실행한다.

    .venv/bin/python master/test_mcp_servers.py

[중요] **이 테스트가 존재하는 이유.** 2026-08-08 까지 `task_queue/mcp_server.py` 가
`mcp.server.fastmcp` 를 import 하고 있었는데 설치본은 `mcp` 2.0.0 이라 그 경로가 없다.
stdio 모드가 **import 단계에서 죽어 있었는데도 아무도 몰랐다** — HTTP `--serve` 는 이 모듈을
지연 import 하고, 어떤 테스트도 이 모듈을 건드리지 않았기 때문이다.

그래서 여기서 검사하는 것은 로직이 아니라 **모듈이 import 되고 도구가 실제로 등록되는가**다.
SDK 를 올리거나 도구를 추가할 때 이 테스트가 먼저 깨져야 한다.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

# 실제 저장소와 프로젝트 레지스트리를 건드리지 않는다.
_TMP = Path(tempfile.mkdtemp(prefix="ax-mcp-test-"))
os.environ["AX_GITEA_REPO_ROOT"] = str(_TMP / "gitea")
os.environ["AX_PROJECTS_ROOT"] = str(_TMP / "projects")

_passed = 0
_failed = 0


def check(label: str, cond: bool, detail: str = "") -> None:
    global _passed, _failed
    if cond:
        _passed += 1
        print(f"  [완료] {label}")
    else:
        _failed += 1
        print(f"  [실패] {label}" + (f" — {detail}" if detail else ""))


def tool_names(server) -> list[str]:
    """MCPServer.list_tools() 는 코루틴이다 (2.0.0)."""
    return [t.name for t in asyncio.run(server.list_tools())]


print("\n[1] mcp SDK — 고수준 API 경로")
try:
    from mcp.server import MCPServer
    check("mcp.server.MCPServer 가 있다", True)
except ImportError as e:  # pragma: no cover - 환경 문제
    check("mcp.server.MCPServer 가 있다", False, str(e))
    sys.exit(1)

# 옛 경로를 쓰면 안 된다는 것을 명시적으로 남긴다.
try:
    import mcp.server.fastmcp  # noqa: F401
    _has_fastmcp = True
except ImportError:
    _has_fastmcp = False
check("설치본에 mcp.server.fastmcp 는 없다 (있다면 SDK 가 바뀐 것)", not _has_fastmcp)


print("\n[2] task_queue — stdio MCP 서버")
from master.task_queue import mcp_server as tq  # noqa: E402

check("모듈 import", True)
check("MCPServer 인스턴스", type(tq.mcp).__name__ == "MCPServer", type(tq.mcp).__name__)
_tq = tool_names(tq.mcp)
check("도구 6종 등록", len(_tq) == 6, f"실제 {len(_tq)}종: {_tq}")
for name in ("register_work_tool", "register_task_tool", "claim_task_tool",
             "list_tasks_tool", "list_works_tool", "status_summary_tool"):
    check(f"  {name}", name in _tq)
check("run_stdio 가 호출 가능", callable(tq.run_stdio))


def _check_queue_isolation() -> None:
    """임시 큐를 라이브로 선언하지 않고 Redmine 설정 폴백을 검사한다."""
    from unittest.mock import DEFAULT, patch

    from master import redmine
    from master.task_queue import logic_cleanup, persistence

    queue_root = _TMP / "state"
    queue_root.mkdir()
    # 환경변수는 운영의 라이브 판정에 사용하므로 stdio 큐 초기화에만 경로를 주입한다.
    with (
        patch.object(tq, "_project_root", return_value=queue_root),
        patch.object(tq, "_mcp_idx", None),
        patch.multiple(redmine, base_url=DEFAULT, api_key=DEFAULT, project_of=DEFAULT) as resolvers,
    ):
        index = tq._ensure_mcp_idx()
        check("  #977 stdio 큐가 임시 경로를 사용", index.root == queue_root)
        check("  #977 임시 stdio 큐는 비라이브", not persistence.is_live_queue_root(index.root))
        logic_cleanup._read_redmine_config(index.root, "AXCluster")
        called = [name for name, resolver in resolvers.items() if resolver.called]
        check("  #977 실제 Redmine 설정 해석자 호출 0회", not called, str(called))


_check_queue_isolation()

print("\n[3] projects — 프로젝트 레지스트리 MCP 서버")
from master.projects import mcp_server as pj  # noqa: E402

check("모듈 import", True)
check("MCPServer 인스턴스", type(pj.mcp).__name__ == "MCPServer", type(pj.mcp).__name__)
_pj = tool_names(pj.mcp)
_master_schema = next(t.input_schema for t in asyncio.run(pj.mcp.list_tools())
                      if t.name == "record_master_conductor_tool")
check("#829 마스터 담당 MCP 타입은 claude/codex만",
      _master_schema["properties"]["agent"]["enum"] == ["claude", "codex"], str(_master_schema))
# [주의] **이 숫자는 도구를 더할 때 같이 고친다.** 실측 2026-09-10: `54a0669` 가 지휘 상태
#   2종(`get_orchestration_tool`·`record_master_conductor_tool`)을 더하고 이 값을 안 고쳐
#   **회귀가 이틀 내내 빨간 채로 있었다.** 상시 빨간 회귀는 진짜 실패를 묻는다.
# [DOC] #734: `get_code` 가 골조에서 걷혀 도구는 38종이었다. #826 T5 가 플랜 도구 3종을, #879 T5 가 일감 흐름 2종을, #883 T5 가 보류·취소 2종을 더했다.
check("도구 84종 등록 (#1502 질문 닫기 1종 · #1405 다음 사이클 1종 · #1400 노드 갱신 3종 · #1350 이전 작업 대조 1종 · #1350 재작업 1종 · #1333 완료 조건 케이스 다시 쓰기 1종 · #1096 영향 판정 1종 · #1174 판정표 쓰기 1종 · #1116 건강도 조회·상태·검토 기록 3종 · "
      "get_manifest 철거 2026-09-02 · 지휘자 모드 2종 09-08 · "
      "지휘 상태 2종 09-08 · **프로필 2종 09-20 `#650`** · "
      "get_code 철거 2026-10-11 #734 · 플랜 3종 2026-10-31 #826 · 일감 흐름 2종 2026-11-03 #879 · 보류·취소 2종 2026-11-04 #883 · 범위 플랜 1종 2026-11-12 #639 · 인터뷰 2종 2026-11-15 #960 · 플랜 제안·자율성 2종 2026-11-15 #963 · RAG 평가 라벨 2종 2026-11-16 #855 · 웨이파인더 8종 2026-11-18 #982 · 맵 편집 2종 2026-11-19 #1000 · 분산 발주 1종 #1039 · 질문 장부·실패 장부 2종 #1040 · 분산 검수 1종 #1050 · 사이클 판정 1종 #1068 · 의심 목록 1종 #1107 · 오판 기록 1종 #1108 · decision 답 기록 1종 #1057)",
      len(_pj) == 84, f"실제 {len(_pj)}종: {_pj}")
for _t in ("plan_start_tool", "plan_set_tool", "plan_transition_tool",
           "issue_start_tool", "issue_finish_tool", "issue_pause_tool", "issue_cancel_tool",
           "interview_step_tool", "interview_spec_tool", "interview_ask_tool", "interview_close_tool", "plan_propose_tool",
           "plan_autonomy_tool"):
    check(f"  플랜 도구: {_t}", _t in _pj, str(_pj))
_ask_schema = next(t.input_schema for t in asyncio.run(pj.mcp.list_tools()) if t.name == "interview_ask_tool")
check("  #1198 interview_ask_tool 경량 선택 인자(선택)", "lightweight" in _ask_schema["properties"]
      and "lightweight" not in _ask_schema.get("required", []), str(_ask_schema))
check("  범위 플랜 요청: request_scope_plan_tool (#639)", "request_scope_plan_tool" in _pj, str(_pj))

# #1273 — 인터뷰 도구 넷은 객체를 돌려준다(맨 위 ok) · 질문 등록은 앞 단계 미기록이면 거절
import tempfile as _tf  # noqa: E402
from pathlib import Path as _P  # noqa: E402
from master import interview as _iv  # noqa: E402
from master import interview_ledger as _il  # noqa: E402
_iv_get, _il_root, _il_gate = _iv._default_getter, _il.default_root, _il.gate_enabled
with _tf.TemporaryDirectory() as _led:
    try:
        _iv._default_getter = lambda n: {"description": "## 문제\n\n본문\n", "journals": []}
        _il.default_root = lambda *a, **k: _P(_led)
        _il.gate_enabled = lambda *a, **k: False
        _bad = pj.interview_ask_tool(7, "investigate", "조사?", "기록", 80)
        check("  #1273 분류 미기록 investigate 질문 → 객체 ok:false · 순서 사유",
              isinstance(_bad, dict) and _bad.get("ok") is False and "질문 순서" in _bad.get("error", ""), repr(_bad))
        _ok = pj.interview_ask_tool(7, "classify", "분류?", "버그", 80)
        check("  #1273 classify 질문 → 객체 ok:true", isinstance(_ok, dict) and _ok.get("ok") is True, repr(_ok))
        _st = pj.interview_step_tool(7, "classify", "결과", "버그로")
        check("  #1273 step 실패도 객체 ok:false", isinstance(_st, dict) and _st.get("ok") is False, repr(_st))
        _an = pj.interview_answer_tool(7, "1", {}, "none", "x")
        check("  #1273 answer 실패도 객체 ok:false", isinstance(_an, dict) and _an.get("ok") is False, repr(_an))
        _sp = pj.interview_spec_tool(7, "## 문제\n\nx", "좋아")
        check("  #1273 spec 실패도 객체 ok:false", isinstance(_sp, dict) and _sp.get("ok") is False, repr(_sp))
        _call = asyncio.run(pj.mcp.call_tool("interview_ask_tool", {"issue_id": 7, "stage": "specify",
                                                                     "question": "q", "recommended": "r",
                                                                     "confidence": 80}))
        _texts = [c.text for c in getattr(_call, "content", []) if getattr(c, "type", "") == "text"]
        _top = json.loads(_texts[0]) if _texts else None
        _sc = getattr(_call, "structured_content", None)
        check("  #1273 MCP 호출 결과가 맨 위 ok 인 객체 — 구조화 출력에 문자열 포장(result) 없음",
              isinstance(_top, dict) and _top.get("ok") is False
              and not (isinstance(_sc, dict) and isinstance(_sc.get("result"), str)), repr(_call)[:300])
    finally:
        _iv._default_getter, _il.default_root, _il.gate_enabled = _iv_get, _il_root, _il_gate
for _t in ("wayfinder_create_tool", "wayfinder_status_tool", "wayfinder_sync_tool", "wayfinder_propose_tool",
           "wayfinder_register_tool", "wayfinder_claim_tool", "wayfinder_verified_tool", "wayfinder_close_tool",
           "wayfinder_edit_propose_tool", "wayfinder_edit_apply_tool", "wayfinder_verdict_tool"):
    check(f"  웨이파인더 (#982): {_t}", _t in _pj, str(_pj))
for _t in ("wayfinder_renew_propose_tool", "wayfinder_renew_apply_tool", "wayfinder_renew_review_tool"):
    check(f"  #1400 노드 갱신: {_t}", _t in _pj, str(_pj))
check("  #1096 영향 판정: wayfinder_impact_tool", "wayfinder_impact_tool" in _pj, str(_pj))
check("  #1350 재작업: wayfinder_rework_tool", "wayfinder_rework_tool" in _pj, str(_pj))
check("  #1350 이전 작업 대조: wayfinder_compare_tool", "wayfinder_compare_tool" in _pj, str(_pj))
check("  #1039 분산 발주 미리보기", "wayfinder_dispatch_preview_tool" in _pj)
check("  #1039 분산 발주", "wayfinder_dispatch_tool" in _pj)
check("  #1107 의심 목록", "health_suspects_tool" in _pj)
check("  #1108 오판 기록", "health_dismiss_tool" in _pj)
check("  #1116 H 번호 조회", "health_get_tool" in _pj)
check("  #1116 H 번호 상태 기록", "health_set_state_tool" in _pj)
check("  #1116 H 번호 검토 결과 기록", "health_record_review_tool" in _pj)


def _dismiss_tool() -> None:
    from unittest.mock import patch
    from master import health_marks
    from master.context_search import paths
    from master.projects import mcp_server as ms
    with patch.object(paths, "resolve_mounted_only", side_effect=lambda p: f"트윈:{p}"), \
            patch.object(health_marks, "dismiss", side_effect=lambda *a: {"got": list(a)}):
        got = json.loads(ms.health_dismiss_tool("id1", "이유", "오판이야", "AX"))
    check("  #1108 도구 → health_marks.dismiss", got == {"ok": True, "got": ["트윈:AX", "id1", "이유", "오판이야"]}, str(got))


_dismiss_tool()


def _health_tools() -> None:
    from unittest.mock import patch
    from master import health_marks
    from master.context_search import paths
    with patch.object(paths, "resolve_mounted_only", return_value="트윈:AX"), \
            patch.object(health_marks, "get", return_value={"ok": True, "serial": "H12"}) as get, \
            patch.object(health_marks, "set_state", return_value={"ok": True, "id": "H12"}) as set_state, \
            patch.object(health_marks, "record_review", return_value={"ok": True, "id": "H12"}) as record_review:
        got = json.loads(pj.health_get_tool("H12", "AX"))
        check("  #1116 조회 인자와 응답", got.get("serial") == "H12" and get.call_args.args == ("트윈:AX", "H12"))
        bad = json.loads(pj.health_set_state_tool("H12", "accepted", "이유", "", "AX"))
        check("  #1116 사용자 답이 없으면 거절", bad.get("ok") is False and not set_state.called)
        got = json.loads(pj.health_set_state_tool("H12", "accepted", "이유", "확정해", "AX"))
        check("  #1116 확정 인자와 응답", got.get("id") == "H12"
              and set_state.call_args.args == ("트윈:AX", "H12", "accepted")
              and set_state.call_args.kwargs == {"note": "이유", "by": "확정해"})
        payload = {"revision": "a" * 40, "verdict": "supported", "severity": "mid",
                   "impact": "공유 흐름", "side_effects": "입력 계약", "evidence": ["a.py:1"]}
        got = json.loads(pj.health_record_review_tool("H12", project="AX", **payload))
        check("  #1116 검토 인자와 응답", got.get("ok") is True
              and record_review.call_args.args == ("트윈:AX", "H12")
              and record_review.call_args.kwargs == payload
              and set_state.call_count == 1)
        got = json.loads(pj.health_set_state_tool("H12", "applied", "재검사 0.35", "고침으로 기록해", "AX",
                                                  commit=" 9367eb8 ", branch="issue/1280"))
        check("  #1284 수정 완료 인자(commit·branch) 전달", got.get("id") == "H12"
              and set_state.call_args.args == ("트윈:AX", "H12", "applied")
              and set_state.call_args.kwargs == {"note": "재검사 0.35", "by": "고침으로 기록해",
                                                 "commit": "9367eb8", "branch": "issue/1280"})
        calls = set_state.call_count
        bad = json.loads(pj.health_set_state_tool("H12", "applied", "", "고침으로 기록해", "AX", commit="9367eb8"))
        check("  #1284 수정 완료도 이유가 없으면 거절", bad.get("ok") is False and set_state.call_count == calls)
        set_state.return_value = {"ok": False, "reason": "H12 는 확정되지 않았다 — 확정한 것만 고친다"}
        bad = json.loads(pj.health_set_state_tool("H12", "applied", "이유", "고침", "AX"))
        check("  #1284 미확정 거절은 set_state 응답 그대로", bad.get("ok") is False and "확정되지 않았다" in bad.get("reason", ""))


_health_tools()
check("  #1068 분산 사이클 판정", "wayfinder_cycle_tool" in _pj)
# `#1107` — 전략이 작업장 도구 → 실제 8101 앱 → plan_proposal.propose, 그리고 마스터 MCP → propose 로 간다.
_strategy = {"choice": "국소 개선", "why": "이유", "how": "고칠 범위"}


def _strategy_paths() -> None:
    from unittest.mock import patch
    from client.runtime import client_mcp as cm
    from master import plan_proposal as pp
    from master.test_tagging import _live_queue
    enum = next(t for t in cm.TOOLS if t["name"] == "plan_propose")["inputSchema"]["properties"]["strategy"][
        "properties"]["choice"]["enum"]
    check("  #1107 작업장 도구의 전략 이름 = 마스터의 전략 이름", enum == list(pp.STRATEGIES), str(enum))
    seen: list = []
    with tempfile.TemporaryDirectory() as d:
        root = Path(d) / "projects"
        (root / "AXCluster").mkdir(parents=True)
        (root / "projects.yaml").write_text("version: 1\nactive: AXCluster\nprojects:\n- AXCluster\n",
                                            encoding="utf-8")
        with patch.dict(os.environ, {"AX_PROJECTS_ROOT": str(root)}), \
                patch.object(pp, "propose", lambda *a, **kw: seen.append((kw["strategy"], kw.get("open_decisions")))
                             or {"ok": True}):
            client, _m, token, _w = _live_queue(Path(d))

            def api(method, path, payload=None):
                return client.request(method, path, json={**payload, "project": "AXCluster"},
                                      headers={"Authorization": f"Bearer {token}"}).json()
            decide = [{"id": "D1", "how": "task", "task": "T1"}]
            args = {"issue_id": 7, "tasks": [{"id": "T1", "goal": "g"}], "why": "x", "strategy": _strategy,
                    "open_decisions": decide}
            cm.dispatch_tool("plan_propose", args, api=api, root=Path(d))
            pj.plan_propose_tool(7, args["tasks"], [], "x", strategy=_strategy, open_decisions=decide)
    check("  #1107·#1056 두 경로 모두 전략·미룬 결정 지정이 제안까지 간다",
          seen == [(_strategy, decide), (_strategy, decide)], str(seen))


_strategy_paths()
for _t in ("rag_label_tool", "rag_labels_tool"):
    check(f"  RAG 평가 라벨 (#855): {_t}", _t in _pj, str(_pj))
# [중요] **워커 지휘자 모드 창구 둘** (`#385`, 2026-09-08) — 모드를 고르는 표면은 **서버의
#   이 한 벌**이고 Claude 스킬·Codex 스킬이 **같은 것**을 부른다(`ax-mode`). 도구마다 로직을
#   따로 두면 두 벌이 갈라진다. [주의] 개수만 세면 「하나 빠지고 하나 늘어난」 것을 못 잡으므로
#   이름으로도 확인한다.
for _t in ("get_worker_mode_tool", "set_worker_mode_tool"):
    check(f"  [중요] 지휘자 모드 창구: {_t}", _t in _pj, str(_pj))
check("  [중요] 도메인 필드 편집: edit_domain_field_tool", "edit_domain_field_tool" in _pj)
# [중요] **서술 조회 창구** (소 3.1.4, 원전 η.7.4) — 서술을 만들어 두고 읽는 곳이 없으면
#   그 산출물은 없는 것과 같다. 원전은 라우트·도구 둘 다 갖고 있었다(리포트 14 §7.5).
check("  [중요] 서술 조회: get_layer_description_tool", "get_layer_description_tool" in _pj, str(_pj))
# [중요] **감사 창구 둘** (소 3.4.1·3.4.2, 2026-08-14) — 원전은 감사를 **요청 시** 부르는 도구로
#   뒀다(`audit_context_md` · `analyze_search_log`). 유휴 배치가 아니다.
for _t in ("audit_context_tool", "analyze_search_log_tool"):
    check(f"  [중요] 감사 창구: {_t}", _t in _pj, str(_pj))
# [중요] **버전 핸드셰이크** (소 3.1.8, κ.9 계약 표면) — 이것이 없으면 소비자가 어느 마스터와
#   말하는지 확인할 방법이 없다(원전이 get_server_version 을 만든 계기와 같은 상태).
check("  [중요] 버전 핸드셰이크: get_master_version_tool", "get_master_version_tool" in _pj, str(_pj))
# [중요] 개수만 세면 다음에 또 깨진다 — **요청자가 실제로 부를 것**이 있는지 이름으로 본다.
#   `.33` 은 이것들이 없으면 개념을 추가·수정·제거할 수단이 아예 없다(2026-08-09 실측:
#   어휘(별칭)만 다룰 수 있고 개념은 마스터 CLI 에만 있었다).
for _t in ("create_domain_tool", "edit_ontology_item_tool", "remove_ontology_item_tool",
           "lock_ontology_item_tool", "list_locked_tool", "unassigned_classes_tool",
           "sync_ontology_tool", "protect_ontology_tool", "list_protected_tool", "drift_audit_tool", "infer_domain_tool"):
    check(f"  [중요] 요청자 창구: {_t}", _t in _pj, str(_pj))
for name in ("register_project_tool", "set_active_tool",
             "list_projects_tool", "check_registry_tool",
             # 워크숍 (§5.5.4)
             "set_workshop_tool", "remove_workshop_tool", "list_workshops_tool",
             "check_workshops_clean_tool",
             # 워크플로우 (§4.7) — 작업장이 부르는 두 창구
             "register_work_tool", "improve_work_tool"):
    check(f"  {name}", name in _pj)
check("  [중요] get_code 철거 유지", "get_code" not in _pj, str(_pj))

# `#982` — 웨이파인더 도구 배선(네트워크 0): 본체 함수를 대역으로 바꿔 인자 전달·결합·실패 포장을 본다.
import json as _json  # noqa: E402
from master import wayfinder as _wf  # noqa: E402
_wf_seen: dict = {}
_wf_orig = {n: getattr(_wf, n) for n in ("frontier", "check", "propose_node", "create_map", "close_root",
                                         "propose_edit", "apply_edit")}
try:
    _wf.frontier = lambda rid: {"frontier": [{"id": 11}], "states": {"Frontier": 1}}
    _wf.check = lambda rid: {"ok": False, "differences": ["#11 부모 다름"], "log": []}
    _wf.propose_node = lambda rid, title, type, parent, deps=(), summary="", graduates=None, basis=None: (  # noqa: A002
        _wf_seen.update(parent=parent, deps=deps, graduates=graduates, basis=basis) or {"ok": True})
    _wf.propose_edit = lambda rid, op, target=None, text="", reason="": (
        _wf_seen.update(edit=(op, target, text, reason)) or {"ok": True})
    _wf.apply_edit = lambda rid, proposal, user_answer: (
        _wf_seen.update(apply=(proposal, user_answer)) or {"ok": True})
    _wf.create_map = lambda *a, **k: _wf_seen.update(create=k) or {"ok": True}
    def _boom(*a, **k):
        raise _wf.WayfinderError("형식 오류")
    _wf.close_root = _boom
    _st = _json.loads(pj.wayfinder_status_tool(7))
    check("  #982 status = frontier + check 결합(읽기)", _st["frontier"] == [{"id": 11}]
          and _st["check"]["differences"] == ["#11 부모 다름"], str(_st))
    pj.wayfinder_propose_tool(7, "새 노드", "작업", "12")
    check("  #982 propose parent 숫자 글자 → int", _wf_seen.get("parent") == 12, str(_wf_seen))
    pj.wayfinder_propose_tool(7, "새 노드", "작업", "Root")
    check("  #982 propose parent Root 유지 · deps 기본 ()", _wf_seen.get("parent") == "Root"
          and _wf_seen.get("deps") == (), str(_wf_seen))
    check("  #1000 propose graduates 기본 None", _wf_seen.get("graduates") is None, str(_wf_seen))
    pj.wayfinder_propose_tool(7, "새 노드", "작업", "Root", graduates="2")
    check("  #1000 propose graduates 전달", _wf_seen.get("graduates") == "2", str(_wf_seen))
    check("  #1079 propose basis 기본 None", _wf_seen.get("basis") is None, str(_wf_seen))
    pj.wayfinder_propose_tool(7, "새 노드", "작업", "Root", basis={"material": "리포트 242", "question": "무엇을"})
    check("  #1079 propose basis 전달", _wf_seen.get("basis") == {"material": "리포트 242", "question": "무엇을"},
          str(_wf_seen))
    pj.wayfinder_edit_propose_tool(7, "fog_resolve", target="1", reason="기획서 확정")
    check("  #1000 edit_propose 인자 전달", _wf_seen.get("edit") == ("fog_resolve", "1", "", "기획서 확정"), str(_wf_seen))
    pj.wayfinder_edit_propose_tool(7, "fog_add", text="사운드")
    check("  #1000 edit_propose 빈 target → None", _wf_seen.get("edit") == ("fog_add", None, "사운드", ""), str(_wf_seen))
    pj.wayfinder_edit_apply_tool(7, {"op": "fog_add"}, "좋아")
    check("  #1000 edit_apply 인자 전달", _wf_seen.get("apply") == ({"op": "fog_add"}, "좋아"), str(_wf_seen))
    pj.wayfinder_create_tool(7, "목적지", [])
    check("  #982 create 기본은 미리보기(confirm=False)", _wf_seen["create"].get("confirm") is False
          and _wf_seen["create"].get("fog") == (), str(_wf_seen))
    _cl = _json.loads(pj.wayfinder_close_tool(7, confirm=True, user_answer="닫자"))
    check("  #982 WayfinderError → ok:false 포장", _cl.get("ok") is False and "형식 오류" in _cl.get("error", ""), str(_cl))
finally:
    for _n, _f in _wf_orig.items():
        setattr(_wf, _n, _f)


print("\n[4] 두 서버가 같은 SDK 경로를 쓴다")
check("같은 MCPServer 클래스", type(tq.mcp) is type(pj.mcp))


print("\n[5] 스키마가 생성된다 — 까다로운 인자 포함")
_schemas = {t.name: t.input_schema for t in asyncio.run(tq.mcp.list_tools())}
_rt = _schemas["register_task_tool"]
check("register_task_tool 필수 인자", _rt.get("required") == ["work_id", "type", "task_data"],
      str(_rt.get("required")))
for arg in ("task_data", "depends_on", "requires"):
    check(f"  {arg} 스키마 생성됨", arg in _rt.get("properties", {}))


print("\n" + "=" * 46)
print(f"통과 {_passed} · 실패 {_failed}")
print("=" * 46)
sys.exit(1 if _failed else 0)
