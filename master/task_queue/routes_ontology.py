"""Ontology, workshop and thesaurus routes for the task queue HTTP server (`#1228`).

Ontology edits and staging, workshop listing and cleanliness checks, and
thesaurus resolution, aliases and not-a-class marks. Methods, paths, request
models, responses and status codes are those of the routes formerly declared
in `server.py`; only the registration point moved (`#1218` D2).
"""

from fastapi import FastAPI

from .gates import ServerContext
from .models import AliasReq, NotAClassReq
from .ontology_proxy import (
    CreateDomainReq, DomainReq, EditDomainFieldReq, EditItemReq, LockItemReq,
    ProjectReq, RemoveItemReq, RemoveLogTagReq, RenameClassReq, RenameDomainReq,
    RequiredDomainReq, ResolveTermsReq, SetLogTagReq, SyncReq, UnassignedReq,
)
from .persistence import _tq_log


def register(app: FastAPI, ctx: ServerContext) -> None:
    """Declare the twenty-two ontology, workshop and thesaurus routes on `app`."""
    # 옮겨 온 본문이 글자 그대로 쓰는 이름 — 로그 기록 위치(#1228)
    root = ctx.root

    @app.post("/api/v1/ontology/create-domain")
    def create_domain_ep(req: CreateDomainReq):
        return ctx._ontology_proxy(req, "create-domain")

    @app.post("/api/v1/ontology/edit-item")
    def edit_ontology_item_ep(req: EditItemReq):
        return ctx._ontology_proxy(req, "edit-item")

    @app.post("/api/v1/ontology/remove-item")
    def remove_ontology_item_ep(req: RemoveItemReq):
        return ctx._ontology_proxy(req, "remove-item")

    @app.post("/api/v1/ontology/lock-item")
    def lock_ontology_item_ep(req: LockItemReq):
        return ctx._ontology_proxy(req, "lock-item")

    @app.post("/api/v1/ontology/list-locked")
    def list_locked_ep(req: DomainReq):
        return ctx._ontology_proxy(req, "list-locked")

    @app.post("/api/v1/ontology/unassigned-classes")
    def unassigned_classes_ep(req: UnassignedReq):
        return ctx._ontology_proxy(req, "unassigned-classes")

    @app.post("/api/v1/ontology/sync")
    def sync_ontology_ep(req: SyncReq):
        return ctx._ontology_proxy(req, "sync")

    @app.post("/api/v1/workshops/list")
    def list_workshops_ep(req: ProjectReq):
        return ctx._workshops_proxy(req, check=False)

    @app.post("/api/v1/workshops/check-clean")
    def check_workshops_clean_ep(req: ProjectReq):
        return ctx._workshops_proxy(req, check=True)

    @app.post("/api/v1/thesaurus/resolve")
    def resolve_terms_ep(req: ResolveTermsReq):
        return ctx._ontology_proxy(req, "resolve-terms")

    @app.post("/api/v1/ontology/edit-domain-field")
    def edit_domain_field_ep(req: EditDomainFieldReq):
        return ctx._ontology_proxy(req, "edit-domain-field")

    @app.post("/api/v1/ontology/list-log-tags")
    def list_log_tags_ep(req: RequiredDomainReq):
        return ctx._ontology_proxy(req, "list-log-tags")

    @app.post("/api/v1/ontology/set-log-tag")
    def set_log_tag_ep(req: SetLogTagReq):
        return ctx._ontology_proxy(req, "set-log-tag")

    @app.post("/api/v1/ontology/remove-log-tag")
    def remove_log_tag_ep(req: RemoveLogTagReq):
        return ctx._ontology_proxy(req, "remove-log-tag")

    @app.post("/api/v1/ontology/staging-begin")
    def staging_begin_ep(req: RequiredDomainReq):
        return ctx._ontology_proxy(req, "staging-begin")

    @app.post("/api/v1/ontology/staging-commit")
    def staging_commit_ep(req: RequiredDomainReq):
        return ctx._ontology_proxy(req, "staging-commit")

    @app.post("/api/v1/ontology/staging-discard")
    def staging_discard_ep(req: RequiredDomainReq):
        return ctx._ontology_proxy(req, "staging-discard")

    @app.post("/api/v1/ontology/staging-status")
    def staging_status_ep(req: DomainReq):
        return ctx._ontology_proxy(req, "staging-status")

    @app.post("/api/v1/ontology/rename-domain")
    def rename_domain_ep(req: RenameDomainReq):
        return ctx._ontology_proxy(req, "rename-domain")

    @app.post("/api/v1/ontology/rename-class")
    def rename_class_ep(req: RenameClassReq):
        return ctx._ontology_proxy(req, "rename-class")

    @app.post("/api/v1/thesaurus/alias")
    def thesaurus_alias_ep(req: AliasReq):
        """사용자가 확인해 준 별칭을 등록한다 — 요청자(`.33`) 대행 (2026-08-20).

        [중요] **판정을 여기서 다시 하지 않는다.** 범용어 가드(#213)는
        `thesaurus.register` 안에 있고, 두 벌이 되면 다음에 갈라진다 —
        `redmine/note`·`signals` 와 같은 얇은 대행이다.
        [주의] 거부도 **200 + ok:false** 로 말한다. 조용히 무시하면 사용자는 등록된 줄 안다.
        """
        from ..context_search import thesaurus as th
        from ..projects.config import ConfigError
        bad, _ = ctx._mount_gate(req.project, require=True)     # 태그 없음도 거절 (사용자 2026-08-22)
        if bad:
            _tq_log(f"[thesaurus] 거부 — {bad['status']}", root)
            return {**bad, "class": req.class_name, "term": req.term}
        try:
            paths = ctx._mounted_paths(req.project)
        except ConfigError as e:
            _tq_log(f"[thesaurus] 거부 — {e}", root)
            return {"ok": False, "status": "not_mounted", "reason": str(e),
                    "class": req.class_name, "term": req.term, "project": req.project}
        # 별칭은 라이브 패키지를 직접 쓰므로 세션 교체로 유실되지 않게 먼저 거절한다.
        from ..ontology import staging
        try:
            sessions = staging.status(paths).get("sessions")
        except Exception as e:
            return {"ok": False, "status": "session_check_failed", "reason": str(e),
                    "project": paths.name}
        if sessions:
            return {"ok": False, "status": "editing_session_active",
                    "reason": "편집 세션이 있다 — commit/discard 후 별칭을 등록할 것",
                    "project": paths.name}
        status = th.register(paths, req.class_name, req.term)
        ok = status.startswith("added") or status == "noop"
        _tq_log(f"[thesaurus] alias {req.class_name} ← '{req.term}' "
                f"→ {status.split(':')[0]} ({paths.name})", root)
        return {"ok": ok, "status": status, "class": req.class_name,
                "term": req.term, "project": paths.name}

    @app.post("/api/v1/thesaurus/not-a-class")
    def thesaurus_not_a_class_ep(req: NotAClassReq):
        """`그건 클래스가 아니다` 를 기억한다 — 다음부터 묻지 않는다."""
        from ..context_search import thesaurus as th
        from ..projects.config import ConfigError
        bad, _ = ctx._mount_gate(req.project, require=True)     # 태그 없음도 거절 (사용자 2026-08-22)
        if bad:
            _tq_log(f"[thesaurus] 거부 — {bad['status']}", root)
            return {**bad, "term": req.term}
        try:
            paths = ctx._mounted_paths(req.project)
        except ConfigError as e:
            _tq_log(f"[thesaurus] 거부 — {e}", root)
            return {"ok": False, "status": "not_mounted", "reason": str(e),
                    "term": req.term, "project": req.project}
        status = th.ignore(paths, req.term)
        _tq_log(f"[thesaurus] not-a-class '{req.term}' → {status} ({paths.name})", root)
        return {"ok": status != "not_found", "status": status,
                "term": req.term, "project": paths.name}
