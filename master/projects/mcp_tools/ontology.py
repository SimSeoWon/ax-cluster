"""온톨로지 큐레이션·로그 태그 도구 (ax-projects MCP, #1279 분할)."""
from __future__ import annotations

import json

from .app import _fail, mcp


# ── 온톨로지 큐레이션 (소 1.3.1 · 1.3.2 · 1.3.6 · 1.3.7 · 1.3.9) ─────────────
#
# [중요] **전부 사람이 시켜야 부른다.** 자동 승급은 폐기됐다(2026-06-01 영구 비활성) — 도구가
# 스스로 개념을 만들거나 지우면 그 사고가 그대로 재현된다. 요청자의 Claude 는 사용자의
# 말을 받아 부르는 창구지 판단 주체가 아니다.

def _onto_paths():
    from ...context_search.paths import resolve as resolve_paths
    return resolve_paths("")


@mcp.tool()
def create_domain_tool(name: str, tags: list = [], parent: str = "",
                       summary: str = "") -> str:
    """새 도메인의 **씨앗 MD** 를 만든다 (패키지가 아니다 — 합성이 나중에 만든다).

    [중요] **덮지 않는다.** 이미 있으면 실패한다 — 고치려면 그 파일을 편집한다.
    [중요] 이름은 **영문 PascalCase** 다. 한글은 `tags` 와 별칭으로 넣는다(그쪽이 검색에 쓰인다).
    `status: draft` 로 시작하고, 활성화는 사람이 명시한다.
    """
    try:
        from ...ontology import create as oc
        r = oc.create(_onto_paths(), name, tags=list(tags or []), parent=parent,
                      summary=summary)
        return json.dumps({"ok": True, "domain": r.domain, "path": r.path,
                           "parent": r.parent, "linked": r.linked, "notes": r.notes,
                           "next": "그 MD 의 절(특히 `## 도메인 경계`)을 채운 뒤 "
                                   "`python -m master.ontology refresh` 로 합성한다"},
                          ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def get_layer_description_tool(domain: str, layer: int = 0) -> str:
    """도메인의 **레이어별 책임 서술** — *"이 레이어가 여기서 무엇을 책임지나"* (소 3.1.4).

    `layer` 를 0 으로 두면 있는 레이어를 전부 준다. 원전 대응:
    `GET /api/v1/ontology/description/<domain>/<layer>` + `get_layer_description`.

    [중요] **읽기 전용이고 생성하지 않는다.** 초안 생성은 재합성(full)이 하거나 사람이
    `python -m master.ontology describe` 로 부른다 — 조회가 LLM 을 태우면 안 된다.
    `verified`/`protected` 를 함께 주므로 소비자가 **사람이 손본 것인지** 알 수 있다.
    """
    try:
        from ...ontology import descriptions as dm
        paths = _onto_paths()
        root = paths.ontology / "domains" / domain
        if not root.is_dir():
            return json.dumps({"ok": False, "error": f"도메인이 없다: {domain}"},
                              ensure_ascii=False)
        layers = [int(layer)] if layer else [1, 2, 3]
        out = []
        for n in layers:
            got = dm.read(root / f"L{n}" / dm.FILENAME)
            if got:
                out.append({"layer": n, "body": got["body"],
                            "verified_by_user": got["verified_by_user"],
                            "protected": got["protected"], "created": got["created"]})
        return json.dumps({"ok": True, "domain": domain, "descriptions": out,
                           "note": ("서술이 없다 — 재합성(full) 또는 "
                                    "`python -m master.ontology describe` 가 만든다")
                                   if not out else ""}, ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def edit_domain_field_tool(domain: str, parent_domain: str = None, status: str = None,
                           tags: list = None, collaborates_with: list = None,
                           summary: str = None) -> str:
    """도메인 MD 를 **필드 단위**로 고친다 (#189 — 원전 edit_domain_field 이식).

    제공한 인자만 적용: parent_domain/status/tags 는 frontmatter, collaborates_with 는
    `## 협력 도메인`, summary 는 `## 시스템 개요`. parent_domain/tags/collaborates_with 는
    manifest 직접 패치 + 인덱스 재빌드(LLM 0), summary/status 는 MD-only.
    [중요] tags 는 통째 치환이다 — 치환으로 한글 태그가 사라지면 결과에 크게 표시된다
    (가중치 3.0 검색 채널). 기존 태그를 유지하려면 결과의 목록을 도로 합쳐 다시 불러라.
    """
    try:
        from ...ontology.edit_field import edit_domain_field
        r = edit_domain_field(_onto_paths(), domain, parent_domain=parent_domain,
                              status=status, tags=list(tags) if tags is not None else None,
                              collaborates_with=(list(collaborates_with)
                                                 if collaborates_with is not None else None),
                              summary=summary)
        return json.dumps(r, ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def edit_ontology_item_tool(domain: str, kind: str, name: str, patch: dict) -> str:
    """온톨로지 항목 하나를 고친다. [중요] **고치면 곧 검수 잠금이 걸린다.**

    `kind` 는 `objects`·`actions`·`invariants`. `patch` 는 **top-level 얕은 병합**이라
    중첩 값은 키 전체를 다시 넘겨야 한다. `name`·`layer` 는 파일 경로의 근거라 바꿀 수 없다.
    없는 항목은 **만들지 않고 실패**한다.
    """
    try:
        from ...ontology import edit as oe
        r = oe.edit(_onto_paths(), domain, kind, name, dict(patch or {}))
        return json.dumps({"ok": True, "summary": r.summary, "changed": r.changed,
                           "ignored": r.ignored, "locked": r.locked,
                           "note": " 이 항목은 이제 재합성이 덮지 않는다"},
                          ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def list_log_tags_tool(domain: str) -> str:
    """도메인의 실증 테스트용 로그 태그/CVar 매핑 조회 (#169, 원전 η.12.3 — read-only).

    사이드카 `log_categories.yaml` 가 SSOT — 로그 태그 문자열을 임의로 추측하지 말고
    이걸 본다. 뷰어의 invariant 목록에도 같은 매핑이 `log_tags` 로 자동 첨부된다.
    """
    try:
        from ...ontology import log_tags as lt
        return json.dumps(lt.list_impl(_onto_paths(), domain), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def set_log_tag_tool(domain: str, tag: str, cvar: str,
                     related_invariants: list = None) -> str:
    """로그 태그/CVar 매핑 확정 기입 — tag 기준 upsert (#169).

    [중요] **저작 방향 (b) — 게임팀이 실제 코드에 CVar+태깅 로그를 구현한 뒤에만** 기입한다
    (원전 2026-07-12 확정, 자동 생성·자동 편입 없음). 제안 목록은
    `python -m master.ontology log-candidates` 리포트가 따로 만든다.
    """
    try:
        from ...ontology import log_tags as lt
        r = lt.set_impl(_onto_paths(), domain, tag, cvar,
                        related_invariants=(list(related_invariants)
                                            if related_invariants is not None else None))
        return json.dumps(r, ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def remove_log_tag_tool(domain: str, tag: str) -> str:
    """로그 태그 1건 삭제 (#169). [중요] 되돌릴 수 없다 — 지우기 전 사람에게 확정 표시."""
    try:
        from ...ontology import log_tags as lt
        return json.dumps(lt.remove_impl(_onto_paths(), domain, tag), ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def remove_ontology_item_tool(domain: str, kind: str, name: str,
                              force: bool = False) -> str:
    """온톨로지 항목 하나를 지운다. [중요] **검수 잠금이 걸린 것은 `force` 없이는 안 지운다.**

    잠금은 *"사람이 검수했다"* 는 뜻이다 — 재합성이 못 덮는 것을 삭제가 덮으면 안 된다.
    `force` 를 쓰기 전에 **사용자에게 한 번 더 확인**할 것.
    """
    try:
        from ...ontology import edit as oe
        r = oe.remove(_onto_paths(), domain, kind, name, force=bool(force))
        return json.dumps({"ok": r.removed, "summary": r.summary,
                           "was_locked": r.was_locked, "reason": r.reason},
                          ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def lock_ontology_item_tool(domain: str, kind: str, name: str,
                            locked: bool = True) -> str:
    """검수 잠금을 걸거나 푼다. [중요] **풀면 다음 재합성이 그 항목을 덮는다.**"""
    try:
        from ...ontology import edit as oe
        r = oe.set_lock(_onto_paths(), domain, kind, name, bool(locked))
        return json.dumps({"ok": True, "summary": r.summary, "locked": r.locked,
                           "note": r.note}, ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def list_locked_tool(domain: str = "") -> str:
    """지금 검수 잠금이 걸린 항목들. **무엇을 잠갔는지 못 보면 사람이 잊는다.**"""
    try:
        from ...ontology import edit as oe
        rows = oe.locked_items(_onto_paths(), domain)
        return json.dumps({"ok": True, "count": len(rows), "items": rows},
                          ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def unassigned_classes_tool(sample: int = 20) -> str:
    """어느 도메인에도 없는 클래스를 **보여준다. [중요] 자동 편입은 하지 않는다.**

    실측: 1,806개 중 배정된 것은 111(6%)뿐이라 평평한 목록은 쓸모가 없다. 그래서
    **인접**(배정된 클래스의 조상·자식·#include 이웃 — 어느 도메인에 왜 붙을지까지)과
    **고립**(어디에도 안 닿는 것, 규모 순 표본)으로 갈라 준다.
    고립이 대부분이면 그건 클래스가 하찮은 게 아니라 **도메인이 모자라다는 신호**다.
    """
    try:
        from ...ontology import unassigned as ou
        rep = ou.scan(_onto_paths(), sample=int(sample))
        return json.dumps({
            "ok": True, "summary": rep.summary,
            "total_classes": rep.total_classes, "assigned": rep.assigned,
            "adjacent": [{"name": a.name, "domain": a.domain, "why": a.why, "via": a.via}
                         for a in rep.adjacent[:int(sample)]],
            "adjacent_total": len(rep.adjacent),
            "isolated_sample": [{"name": n, "methods": m} for n, m in rep.isolated],
            "isolated_total": rep.isolated_total,
            "notes": rep.notes,
        }, ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def sync_ontology_tool(domain: str = "", apply: bool = False) -> str:
    """소스와 맞춘다 — 옮겨진 파일 경로, 선언 메서드. [중요] **기본은 계획만.**

    경로·선언은 *기계의 사실*이라 잠긴 항목에도 넣지만 **그 두 필드 말고는 안 건드린다.**
    그래프에 없는 클래스는 **지우지 않고 보고**한다(삭제됐는지 그래프가 낡았는지 모른다).
    """
    try:
        from ...ontology import sync as osync
        paths = _onto_paths()
        stats = ([osync.sync_domain(paths, domain, apply=bool(apply))] if domain
                 else osync.sync_all(paths, apply=bool(apply)))
        return json.dumps({
            "ok": True, "applied": bool(apply),
            "domains": [{"domain": s.domain, "summary": s.summary,
                         "path_fixed": s.path_fixed[:10], "missing": s.missing[:10],
                         "declared": len(s.declared_set)} for s in stats],
            "note": "" if apply else "[중요] 아무것도 쓰지 않았다. 반영하려면 apply=true",
        }, ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def protect_ontology_tool(domain: str = "", reason: str = "", kinds: list = [],
                          on: bool = True, apply: bool = False) -> str:
    """받아온 스냅샷처럼 **재생성으로 대체하면 안 되는** 항목을 일괄 표시한다. [중요] 기본은 계획만.

    [중요] **검수 잠금(`lock_ontology_item_tool`)과 다른 표식이다.** 뜻이 다르다 —
    잠금은 *"사람이 이 항목을 검수했다"*, 보호는 *"이 내용을 재생성으로 대체하지 않는다"*.
    247건에 잠금을 찍으면 나중에 **진짜로 검수한 것**을 구분할 수 없다.

    [중요] `reason` 이 필요하다(켤 때). 실측 근거: 로컬 레인 합성은 스냅샷보다 얕았고, `claude`
    레인도 깊이는 맞췄지만 **스냅샷 개념 5개 중 3개를 잃었다**(리포트 11 §20).
    [주의] **합성이 만든 것은 보호하지 말 것** — 개선돼야 한다. 보호는 *재생산 못 하는 것*에만.
    """
    try:
        from ...ontology import edit as oe
        r = oe.protect_all(_onto_paths(), domain=domain, kinds=tuple(kinds or ()),
                           reason=reason, on=bool(on), apply=bool(apply))
        return json.dumps({"ok": True, "summary": r.summary, "applied": r.applied,
                           "changed": len(r.changed), "already": r.already,
                           "base_commit": r.at,
                           "sample": [f"{d}/{k}/{n}" for d, k, n in r.changed[:10]],
                           "note": "" if apply else "[중요] 아무것도 쓰지 않았다. 반영하려면 apply=true"},
                          ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def list_protected_tool(domain: str = "") -> str:
    """무엇이 **왜, 어느 커밋 기준으로** 보호돼 있나. drift 를 볼 때 기준이 된다."""
    try:
        from ...ontology import edit as oe
        rows = oe.protected_items(_onto_paths(), domain)
        return json.dumps({"ok": True, "count": len(rows), "items": rows[:50]},
                          ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def drift_audit_tool(domain: str = "") -> str:
    """트윈과 소스가 **어긋난 곳**을 훑는다. [중요] **보고만 한다 — 아무것도 지우지 않는다.**

    [중요] 판정을 *"기준 커밋이 다르다"* 로 하지 않는다 — 커밋 하나만 지나도 전부 다르므로
    240건이 한꺼번에 떠서 아무도 안 본다. **그 사이 그 도메인의 근거 파일이 실제로 바뀌었나**
    로 좁힌다(bare 저장소 `git diff --name-only`, 읽기 전용).

    함께 모으는 것: 사실 게이트(유령 호출) · 그래프에서 사라진 클래스 · 경로 어긋남.
    [주의] **설계 규칙 서술**(호출 표기 없는 문장)은 자동으로 못 잡는다 — 그 경우 '소스 변경'이
    유일한 단서다. 무엇을 할지는 사람이 정한다: `edit` · `remove(force=true)` · 보호 해제 후 재합성.
    """
    try:
        from ...ontology import drift as dr
        rep = dr.audit(_onto_paths(), domain=domain)
        return json.dumps({
            "ok": True, "head": rep.head, "domains": len(rep.domains),
            "suspects": [{"domain": d.domain, "protected": d.protected,
                          "since": d.stale_since, "changed_files": d.changed_files[:10],
                          "ghosts": d.ghosts[:5], "missing": d.missing[:10],
                          "path_fixes": d.path_fixes} for d in rep.suspects],
            "notes": rep.notes,
            "report": rep.render(),
        }, ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)


@mcp.tool()
def infer_domain_tool(query: str) -> str:
    """질의가 **어느 도메인 얘기인지** 결정적으로 짚는다 (LLM 0).

    [중요] `search_context_tool` 과 다르다 — 그쪽은 *닮은 것*을 통계로 찾고 언제나 뭔가 낸다.
    이 도구는 **질의에 나온 클래스의 소속을 표에서 읽고**, 근거를 댄다
    (*"`UMissionTaskExecutor` 가 MissionRuntime 소속"*). 한글 질의는 시소러스 별칭을 타고 간다.

    [중요] **모르면 빈 결과다.** 산문에서 도메인 이름을 닮은 말을 찾아 추측하지 않는다 —
    추측하면 "결정적" 이라는 이 도구의 유일한 값어치가 사라진다.
    """
    try:
        from ...context_search import infer as inf_mod
        r = inf_mod.infer_for(_onto_paths(), query)
        return json.dumps({
            "ok": r.ok, "domains": r.domains, "summary": r.summary,
            "evidence": [{"class": e.cls, "domain": e.domain, "via": e.via} for e in r.evidence],
            "unassigned_candidates": r.unknown, "notes": r.notes,
        }, ensure_ascii=False)
    except Exception as e:                               # noqa: BLE001
        return _fail(e)
