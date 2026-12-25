"""Redmine proxy routes for the task queue HTTP server (`#1225`).

Notes, wiki pages, issues, metadata, milestone versions and commit links.
Methods, paths, request models, responses and status codes are those of the
routes formerly declared in `server.py`; only the registration point moved
(`#1218` D2).
"""

from __future__ import annotations

from fastapi import FastAPI

from .gates import ServerContext
from .models import (
    RedmineIssueReq, RedmineLinkCommitReq, RedmineNoteReq,
    RedmineVersionDeleteReq, RedmineVersionPatchReq, RedmineVersionReq,
    RedmineWikiReq,
)
from .persistence import _tq_log


def register(app: FastAPI, ctx: ServerContext) -> None:
    """Declare the eleven Redmine proxy routes on `app`."""
    # 옮겨 온 본문이 글자 그대로 쓰는 이름 — 로그 기록 위치(#1225)
    root = ctx.root

    @app.post("/api/v1/redmine/note")
    def redmine_note_ep(req: RedmineNoteReq):
        """[중요] 검수 흐름의 Redmine 갱신을 **마스터가 대신** 한다.

        원전은 리더 PC 의 `config.json` 에 API 키를 두고 직접 쓴다. 우리 키는 마스터의
        컨테이너 DB 에만 있으므로(§10.1) 요청자는 본문만 만들고 이 자리를 부른다.
        [중요] **키 값은 응답·로그 어디에도 나가지 않는다** — 결과 문장만 돌려준다.
        """
        from ..redmine import AX_PROJECT_ID, project_of, update_issue
        # [중요] 버전은 **프로젝트에 속한다** (`#303`) — 태그가 조회 대상을 정한다. 태그가
        #    없으면 AX 프로젝트다(읽기 폴백과 같은 방향이고, 무엇을 봤는지 응답에 적는다).
        target = project_of(req.project) if (req.project or "").strip() else AX_PROJECT_ID
        if (req.project or "").strip() and not target:
            return {"ok": False, "issue_id": req.issue_id,
                    "result": f"[주의] `{req.project}` 의 config.yaml 에 `redmine.project` 가 없다"}
        result = update_issue(req.issue_id, notes=req.notes,
                              status_name=req.status_name, done_ratio=req.done_ratio,
                              fixed_version=req.fixed_version,
                              parent_issue_id=req.parent_issue_id,
                              priority_name=req.priority_name, subject=req.subject,
                              description=req.description,
                              clear_parent=req.clear_parent, project=target)
        _tq_log(f"[redmine] #{req.issue_id} work={req.work_id or '-'} → {result}", root)
        # [주의] 실패해도 200 이다 — 검수 흐름을 막지 않는다. [중요] 다만 `ok` 로 **말은 한다**
        #    (조용한 실패 금지). 호출자가 사람에게 그대로 보여 준다.
        # `#883` — 갱신은 됐지만 뒤처리(완료 뒤 일감 잠금 해제 등)가 실패하면 문장 **안에** `[주의]`
        #    가 붙는다. `ok` 는 Redmine 반영 여부 그대로 두고, 그 경고를 `warn` 으로 따로 말한다.
        ok = not result.startswith("[주의]")
        return {"ok": ok, "result": result, "issue_id": req.issue_id,
                "warn": ok and "[주의]" in result}

    # ── Redmine 조회·생성·연결 (#226 위임 구멍 ①) ─────────────────────
    # [중요] **읽기를 8103 에 두지 않았다.** 그 포트의 `/api/v1/*` 는 무인증 공개라(실측
    #    2026-08-20: 토큰 없이 200) 일감 본문·검수 이력이 LAN 아무에게나 열린다. 원전은
    #    리더 PC 가 키를 갖고 직접 읽었고, 우리는 키가 마스터에만 있으니 대행이 그 자리다.
    # [주의] 실패해도 200 + `error` 문장이다 — `redmine/note` 와 같은 관례(조용한 실패 금지,
    #    다만 흐름을 막지 않는다). 호출자가 사람에게 사유를 그대로 보여 준다.

    @app.get("/api/v1/redmine/wiki")
    def redmine_wiki_get_ep(title: str, project: str = ""):
        from ..redmine import get_wiki_page, project_of
        target = project_of(project)
        if not target:
            return {"ok": False, "error": f"`{project}` 의 redmine.project가 없다 — 폴백하지 않는다"}
        return get_wiki_page(title, project=target)

    @app.put("/api/v1/redmine/wiki")
    def redmine_wiki_put_ep(req: RedmineWikiReq):
        from ..redmine import put_wiki_page, project_of
        target = project_of(req.project)
        if not target:
            return {"ok": False, "error": f"`{req.project}` 의 redmine.project가 없다 — 폴백하지 않는다"}
        return put_wiki_page(req.title, req.text, project=target, mode=req.mode,
                             version=req.version, comments=req.comments)

    @app.get("/api/v1/redmine/issues")
    def redmine_issues_ep(status: str = "open", tracker: str = "", fixed_version: str = "",
                          limit: int = 25, offset: int = 0,
                          sort: str = "updated_on:desc", project: str = ""):
        """이슈 목록 (원전 `list_issues`). 기본 `status=open` — 우리 규약에서 「해결」도 열린 것.

        [중요] **읽기도 프로젝트 축을 받는다** (`#293`). 안 주면 AX 인프라 프로젝트를 본다 —
        읽기는 오염이 아니므로 폴백해도 되지만, **무엇을 봤는지 응답에 적는다.**
        """
        from ..redmine import AX_PROJECT_ID, list_issues, project_of
        target = project_of(project) if (project or "").strip() else AX_PROJECT_ID
        if (project or "").strip() and not target:
            return {"error": f"`{project}` 의 config.yaml 에 `redmine.project` 가 없다"}
        out = list_issues(status=status, tracker=tracker, fixed_version=fixed_version,
                          limit=limit, offset=offset, sort=sort, project=target)
        if isinstance(out, dict):
            out["redmine_project"] = target      # 무엇을 봤는지 말한다
        return out

    @app.get("/api/v1/redmine/meta")
    def redmine_meta_ep(project: str = ""):
        """상태·트래커·우선순위·버전 카탈로그 (원전 `list_statuses`+`list_trackers` 를 한 번에).

        🔴 [중요] **버전은 프로젝트에 속한다** (`#652`). 종전에는 이 함수가 인자를 아예 안 받아
        늘 AX 인프라 프로젝트의 마일스톤을 돌려줬다 — `ns` 작업장의 `.33` 이 「마일스톤이 뭐가
        있나」를 물으면 **남의 것 6개**가 오고 자기 것 1개는 안 보였다(실측 2026-09-20).
        [주의] **클라이언트는 그때도 `project=` 를 보내고 있었다** (`queue_api` 가 모든 GET 에
        붙인다) — 고장은 받는 쪽 한 줄이었다. 읽기라 폴백해도 오염은 아니지만(`redmine/issues`
        와 같은 판단) **무엇을 봤는지는 응답이 말한다**(`versions_project`).
        """
        from ..redmine import AX_PROJECT_ID, meta, project_of
        target = project_of(project) if (project or "").strip() else AX_PROJECT_ID
        if (project or "").strip() and not target:
            return {"error": f"`{project}` 의 config.yaml 에 `redmine.project` 가 없다"}
        return meta(project=target)

    @app.get("/api/v1/redmine/issue/{issue_id}")
    def redmine_issue_ep(issue_id: int):
        """이슈 1건 + 노트 이력 (원전 `get_issue`). 없는 번호는 `error` 로 **말한다**."""
        from ..redmine import get_issue
        return get_issue(issue_id)

    @app.post("/api/v1/redmine/issue")
    def redmine_create_issue_ep(req: RedmineIssueReq):
        """이슈 생성 대행 (원전 `create_issue`).

        [중요] **등재 대상은 요청의 프로젝트 태그가 정한다** (`#293`, 사용자 지적 2026-08-24).
        종전 주석은 *"프로젝트는 고정 — 새 프로젝트를 만들지 않는다"* 였는데, 사용자가 정한 것은
        「**AX 인프라 이슈**를 게임 프로젝트와 분리하지 않는다」이고(2026-08-09) 「레드마인
        프로젝트는 하나다」가 아니었다. 게임 프로젝트가 늘면 그 일감의 자리도 늘어난다.
        [주의] **폴백하지 않는다** — `config.yaml` 에 `redmine.project` 가 없으면 거부한다.
        조용히 남의 프로젝트에 쓰면 그것이 오염이다(`#257` 과 같은 판단).
        `#1494` — 제목이 `[AX]` 로 시작하면 태그가 게임이어도 `ax-cluster` 에 등록하고, 응답의
        `redmine_project`·`moved` 가 어디에 왜 들어갔는지 말한다.
        """
        from ..context_synth import review_fixes as RF
        from ..redmine import create_issue, issue_project, project_of
        # #1268 — 리뷰 대응 일감은 create_review_tickets 로만 만든다(항목↔일감 연결 accepted 가 거기서만 생긴다)
        if RF._ITEMS_LINE.search(req.description or ""):
            _tq_log(f"[redmine] [중요] 이슈 생성 거절 — 본문에 {RF.REVIEW_ITEMS} 줄 (리뷰 대응 일감은 "
                    f"create_review_tickets) project={req.project or '-'}", root)
            return {"ok": False, "error": f"본문에 {RF.REVIEW_ITEMS} 줄이 있다 — 리뷰 대응 일감은 "
                                          "create_review_tickets 로만 만든다(여러 문서 묶음은 subject, "
                                          "이미 있는 일감에 붙이려면 issue). 항목↔일감 연결이 거기서만 기록된다 (#1268)"}
        target = project_of(req.project or "")
        if not target:
            return {"error": f"`{req.project or '(태그 없음)'}` 의 config.yaml 에 "
                             "`redmine.project` 가 없다 — 폴백하지 않는다"}
        target, moved = issue_project(req.subject, target)
        r = create_issue(req.subject, req.description, tracker_name=req.tracker_name,
                         priority_name=req.priority_name, project=target,
                         fixed_version=req.fixed_version,
                         parent_issue_id=req.parent_issue_id)
        r = {**r, "redmine_project": target, **({"moved": moved} if moved else {})}
        _tq_log(f"[redmine] 이슈 생성 tag={req.project} project={target} → {r}", root)
        return r

    @app.post("/api/v1/redmine/version")
    def redmine_create_version_ep(req: RedmineVersionReq):
        """마일스톤(버전) 생성 대행 (`#652`).

        🔴 [중요] **이 경로가 없어서 `.33` 이 마일스톤을 만들 수 없었다** (사용자 지적
        2026-09-20). 이슈 생성(`#226`)·사후 스탬프(`#303`)는 이미 있었는데 **붙일 대상을
        만드는 자리**만 비어 있었고, 그래서 마일스톤 관리가 통째로 멈췄다.
        [주의] **폴백하지 않는다** — `config.yaml` 에 `redmine.project` 가 없으면 거부한다.
        이슈 생성과 같은 판단이다: 조용히 남의 프로젝트에 만들면 그것이 오염이다(`#257`).
        """
        from ..redmine import create_version, project_of
        target = project_of(req.project or "")
        if not target:
            return {"error": f"`{req.project or '(태그 없음)'}` 의 config.yaml 에 "
                             "`redmine.project` 가 없다 — 폴백하지 않는다"}
        r = create_version(req.name, project=target, due_date=req.due_date,
                           description=req.description, status=req.status)
        # [중요] **성공도 찍는다** — 「만들었다는데 왜 없나」를 쫓을 수 있어야 한다
        #    (사용자 요구: 작업마다 로그). `existing` 은 실패가 아니라 **중복 방지**다.
        _tq_log(f"[redmine] 마일스톤 생성 project={target} name={req.name!r} "
                f"due={req.due_date or '-'} → {r}", root)
        return r

    @app.patch("/api/v1/redmine/version")
    def redmine_update_version_ep(req: RedmineVersionPatchReq):
        """마일스톤(버전) 수정 — 이름·설명·마감일 (`#652` 후속, 사용자 요청 2026-09-20).

        🔴 [중요] **`PATCH` 인 것이 의도다.** 스코프 판정은 `(METHOD, 접두어)` 라
        `POST /api/v1/redmine/version/...` 같은 하위 경로를 만들면 기존 POST 스코프가
        **조용히 딸려 온다.** 메서드를 나누면 스코프를 새로 고르지 않고는 열 수 없다.
        [주의] 생성과 같이 **폴백하지 않는다** — 태그가 없으면 거부한다.
        """
        from ..redmine import project_of, update_version
        target = project_of(req.project or "")
        if not target:
            return {"error": f"`{req.project or '(태그 없음)'}` 의 config.yaml 에 "
                             "`redmine.project` 가 없다 — 폴백하지 않는다"}
        r = update_version(req.name, project=target, new_name=req.new_name,
                           description=req.description, due_date=req.due_date,
                           status=req.status)
        # [중요] **무엇을 바꿨는지 찍는다** — 이름 변경은 되돌릴 근거가 로그밖에 없다
        #    (레드마인 버전에는 이슈 같은 변경 이력이 없다).
        _tq_log(f"[redmine] 마일스톤 수정 project={target} name={req.name!r} → {r}", root)
        return r

    @app.delete("/api/v1/redmine/version")
    def redmine_delete_version_ep(req: RedmineVersionDeleteReq):
        """마일스톤(버전) 삭제 (`#652` 후속, 사용자 요청 2026-09-20). **되돌릴 수 없다.**

        🔴 [중요] **`confirm=false`(기본)면 지우지 않고 무엇이 지워질지만 말한다.**
        [중요] 붙은 이슈가 있으면 **세어서 거절한다** — 레드마인도 422 로 막지만 그 응답은
        **본문이 비어 있어**(실측 2026-09-20) 사유를 하나도 주지 않는다.
        [주의] 메서드를 `DELETE` 로 나눈 것은 `PATCH` 와 같은 이유다 — 스코프가
        `(METHOD, 접두어)` 매칭이라 POST 하위 경로를 만들면 기존 스코프가 조용히 딸려 온다.
        """
        from ..redmine import delete_version, project_of
        target = project_of(req.project or "")
        if not target:
            return {"error": f"`{req.project or '(태그 없음)'}` 의 config.yaml 에 "
                             "`redmine.project` 가 없다 — 폴백하지 않는다"}
        r = delete_version(req.name, project=target, confirm=req.confirm)
        # 🔴 [중요] **삭제는 로그가 유일한 기록이다** — 레드마인 버전에는 이력이 없다.
        _tq_log(f"[redmine] 마일스톤 삭제 project={target} name={req.name!r} "
                f"confirm={req.confirm} → {r}", root)
        return r

    @app.post("/api/v1/redmine/link-commit")
    def redmine_link_commit_ep(req: RedmineLinkCommitReq):
        """커밋 해시 연결 (원전 `link_commit` — 같은 노트 문구 형식)."""
        from ..redmine import link_commit
        result = link_commit(req.issue_id, req.commit_hash, req.message)
        _tq_log(f"[redmine] #{req.issue_id} 커밋 연결 {req.commit_hash[:12]} → {result}", root)
        return {"ok": not result.startswith("[주의]"), "result": result,
                "issue_id": req.issue_id}
