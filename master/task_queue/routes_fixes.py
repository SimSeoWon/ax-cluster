"""Review, plan and health fix routes for the task queue HTTP server (`#1223`).

The `/fixes` board, anti-pattern catalog and recipe search. Methods, paths,
request models, responses and status codes are those of the routes formerly
declared in `server.py`; only the registration point moved (`#1218` D2).
"""

from __future__ import annotations

import re

from fastapi import FastAPI

from .gates import ServerContext
from .models import (
    AntiPatternNotifyReq, FixCandidatesDismissReq, FixReviewTicketsReq,
    FixStatusReq, FixStructureReq, RecipeSearchReq,
)
from .persistence import _tasks_dir, _tq_log


def _doc_files(doc: dict) -> list:
    """Return the files a fix number targets — plan files for the structure delta (`#1259`)."""
    out = []
    names = [*str(doc.get("target_file") or "").split(","), doc.get("path") or "",
             *(it.get("file") or "" for it in doc.get("items_detail") or [])]
    for n in names:
        n = str(n).strip().strip("`")
        if n and n not in out:
            out.append(n)
    return out


_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"", "0", "false", "no", "off"}


def _flag(name: str, raw: str) -> bool:
    v = (raw or "").strip().lower()
    if v in _TRUE:
        return True
    if v in _FALSE:
        return False
    raise ValueError(f"{name} 는 true/false 다 (받은 값 {raw!r})")


def _list_filters(issue, serial, since, until, open_only, author, stale_only, priority="") -> dict:
    """`GET /fixes` 쿼리 문자열 → `filter_docs` 인자 (R701-3·R701-4, `#1307`). 형식 오류는 `ValueError`.

    공백만 든 값은 없는 것으로 본다. `serial` 은 구분자를 걷고 번호가 하나도 없으면 필터에서 뺀다 —
    걸리지 않은 필터를 회신하지 않는다.
    """
    raw_issue = (issue or "").strip()
    if raw_issue and not raw_issue.isdigit():
        raise ValueError(f"issue 는 일감 번호(정수)다 (받은 값 {issue!r})")
    tokens = [t for t in re.split(r"[,\s]+", serial or "") if t]
    # `#1342` — 우선순위는 「검증 대기」처럼 공백을 품으므로 쉼표로만 가른다. 값 검증은 filter_docs 가 한다
    prios = [t.strip() for t in str(priority or "").split(",") if t.strip()]
    return {"priority": ",".join(prios),"issue": int(raw_issue) if raw_issue else 0, "serial": ", ".join(tokens),
            "since": (since or "").strip(), "until": (until or "").strip(),
            "open_only": _flag("open_only", open_only), "author": (author or "").strip(),
            "stale_only": _flag("stale_only", stale_only)}


def register(app: FastAPI, ctx: ServerContext) -> None:
    """Declare the nine fix, anti-pattern and recipe routes on `app`."""
    # 옮겨 온 본문이 글자 그대로 쓰는 이름 — 로그 기록 위치(#1223 ⓐ)
    root = ctx.root

    @app.post("/api/v1/recipes/search")
    def recipes_ep(req: RecipeSearchReq):
        """합성된 레시피 검색 — 요청자(`.33`) 대행 (`#267`).

        [중요] **경로 권위는 마스터다.** 레시피는 마스터 트윈(`<프로젝트>/recipes/`)에 있고
        요청자 기계엔 그 디렉토리가 없다 — `signals`·`history` 와 같은 대행 구조다.
        [주의] 읽기인데 마운트를 대조하는 이유: **답의 정확성이 프로젝트에 달렸다.** 남의
        프로젝트 레시피를 돌려주면 빈 결과보다 나쁘다.
        [중요] **읽기인데 POST 인 이유는 질의가 한글이기 때문이다** (사용자 지적 2026-08-23).
        URL 에 넣으면 퍼센트 인코딩으로 저널이 못 읽게 되고 손으로 curl 하면 깨진다 —
        이 저장소 관례도 이미 본문이다(`POST /api/v1/search/combined`).
        """
        from ..context_synth import recipes_read as RR
        from ..projects.config import ConfigError
        try:
            paths = ctx._mounted_paths(req.project)
        except ConfigError as e:
            _tq_log(f"[recipes] 거부 — {e}", root)
            return {"ok": False, "status": "not_mounted", "reason": str(e),
                    "project": req.project}
        out = RR.find(paths, req.query, req.n)
        _tq_log(f"[recipes] '{req.query[:40]}' → {len(out.get('matches') or [])}건 "
                f"(총 {out.get('total_recipes')}) ({paths.name})", root)
        return {**out, "project": paths.name}

    @app.get("/api/v1/anti_patterns")
    def anti_patterns_ep(project: str = ""):
        """안티패턴 카탈로그 — *"이 프로젝트에서 거절당한 접근"* (`#267`).

        [중요] `exists=False` 로 **「없음」을 명시**한다 — 빈 값만 돌려주면 부르는 쪽이
        고장과 구분할 수 없다(원전 규약 그대로).
        """
        from ..context_synth import recipes_read as RR
        from ..projects.config import ConfigError
        try:
            paths = ctx._mounted_paths(project)
        except ConfigError as e:
            _tq_log(f"[anti-pattern] 거부 — {e}", root)
            return {"ok": False, "status": "not_mounted", "reason": str(e),
                    "project": project}
        out = RR.anti_patterns(paths)
        _tq_log(f"[anti-pattern] 카탈로그 조회 exists={out.get('exists')} ({paths.name})", root)
        return {**out, "project": paths.name}

    # ── 수정 항목 (`#629`, 사용자 요청 2026-09-16) ────────────────────────────
    #    `.33` 이 번호(`R12`·`P3`·`H12`)로 리뷰·플랜·건강도를 받아 가고 사람의 결정을 되돌린다.
    #    [중요] 경로가 `/api/v1` 밖이다 — 본문·수정 행이 실린다(`auth.REQUESTER_SCOPE` 주석).
    #    [중요] 거부는 다른 대행과 같이 **200 + `ok:false` + 사유**다(§12.5-c).
    @app.get("/fixes")
    def fixes_list_ep(project: str = "", issue: str = "", serial: str = "", since: str = "",
                      until: str = "", open_only: str = "", author: str = "",
                      stale_only: str = "", priority: str = ""):
        """번호 붙은 리뷰·플랜과 건강도 요약을 돌려준다.

        `#1180` — 쿼리 필터(일감·번호·기간·미결만 · `#1181` 작성자 · `#1270` 대조 대기만 · `#1342` 우선순위)는
        `fix_index.filter_docs` 하나가 건다. 없으면 전체다.
        """
        from .. import health_marks
        from ..context_synth import fix_index as FX
        from ..projects.config import ConfigError
        try:
            paths = ctx._mounted_paths(project)
        except ConfigError as e:
            _tq_log(f"[fix] 목록 거부 — {e}", root)
            return {"ok": False, "status": "not_mounted", "reason": str(e), "project": project}
        try:
            # R701-3 — 쿼리는 문자열로 받아 여기서 해석한다: 형식 오류도 422 가 아니라 200 + bad_filter
            parsed = _list_filters(issue, serial, since, until, open_only, author, stale_only, priority)
        except ValueError as e:
            _tq_log(f"[fix] 목록 필터 거부 — {e} ({paths.name})", root)
            return {"ok": False, "status": "bad_filter", "reason": str(e), "project": paths.name}
        try:
            out = FX.list_docs(paths.root, candidate_details=True,
                               logf=lambda m: _tq_log(f"{m} ({paths.name})", root))
        except FX.FixIndexError as e:
            _tq_log(f"[fix] [중요] 목록 실패 — {e} ({paths.name})", root)
            return {"ok": False, "status": "index_error", "reason": str(e), "project": paths.name}
        if paths.diagnostic_db.is_file():
            try:
                health = health_marks.suspects(paths)
                out["docs"].extend(
                    {"serial": f["label"], "kind": "health", "items": 1, "path": x["path"],
                     "unit": f["unit"], "score": f["score"], "states": {f["status"]: 1}, "stale": x["stale"],
                     "review": f.get("review")}
                    for x in health["files"] for f in x["findings"]
                )
            except Exception as e:                           # noqa: BLE001 — 리뷰·플랜 목록은 내보낸다
                _tq_log(f"[fix] 건강도 목록 실패 — {e} ({paths.name})", root)
                out["health_error"] = "건강도 목록을 읽지 못했다. 마스터 로그를 확인한다."
        flt = {k: v for k, v in parsed.items() if v}
        if flt:
            total = len(out["docs"])
            try:
                out["docs"] = FX.filter_docs(paths.root, out["docs"], **flt)
            except ValueError as e:
                _tq_log(f"[fix] 목록 필터 거부 — {e} ({paths.name})", root)
                return {"ok": False, "status": "bad_filter", "reason": str(e), "project": paths.name}
            out["filter"] = flt
            _tq_log(f"[fix] 목록 필터 {flt} — {total}건 중 {len(out['docs'])}건 ({paths.name})", root)
        _tq_log(f"[fix] 목록 {len(out['docs'])}건 ({paths.name})", root)
        return {"ok": True, **out, "project": paths.name}

    @app.get("/fixes/{serial}")
    def fixes_get_ep(serial: str, project: str = ""):
        """문서 하나 — 항목(파일·라인·설명·권장 수정)과 본문 전체. `.33` 이 내려받는 자리."""
        from .. import health_marks
        from ..context_synth import fix_index as FX
        from ..projects.config import ConfigError
        try:
            paths = ctx._mounted_paths(project)
        except ConfigError as e:
            _tq_log(f"[fix] 내려받기 거부 {serial} — {e}", root)
            return {"ok": False, "status": "not_mounted", "reason": str(e), "project": project}
        is_health = serial.strip().upper().startswith("H")
        try:
            if is_health:
                out = health_marks.get(paths, serial)
            else:
                out = FX.get_doc(paths.root, serial)
        except FX.FixIndexError as e:
            _tq_log(f"[fix] [중요] 내려받기 실패 {serial} — {e} ({paths.name})", root)
            return {"ok": False, "status": "index_error", "reason": str(e), "project": paths.name}
        except Exception as e:                               # noqa: BLE001
            if not is_health:
                raise
            _tq_log(f"[fix] 건강도 내려받기 실패 {serial} — {e} ({paths.name})", root)
            return {"ok": False, "status": "health_error", "reason": "건강도 기록을 읽지 못했다", "project": paths.name}
        _tq_log(f"[fix] 내려받기 {serial} → "
                f"{'항목 ' + str(out.get('items')) + '건' if out.get('ok') else out.get('reason')} "
                f"({paths.name})", root)
        return {**out, "project": paths.name}

    @app.post("/fixes/candidates/dismiss")
    def fixes_candidates_dismiss_ep(req: FixCandidatesDismissReq):
        """기각 후보 일괄 기각 (`#967`) — 사람이 고른 뒤에만 온다. 태그 없음도 거절(쓰기 대행 공통).

        [주의] `/fixes/{item}/status` 보다 **먼저** 선언한다 — 경로 모양이 달라 겹치지는 않지만
        고정 경로를 앞에 두는 것이 이 파일의 관례다.
        """
        from ..context_synth import dismissal_candidates as DC
        from ..context_synth import fix_index as FX
        bad, _ = ctx._mount_gate(req.project, require=True)
        if bad:
            _tq_log(f"[fix] 일괄 기각 거부 — {bad.get('reason')}", root)
            return bad
        paths = ctx._mounted_paths(req.project)
        _tq_log(f"[fix] 일괄 기각 요청 {len(req.items)}건 by={req.by or '-'} ({paths.name})", root)
        try:
            out = DC.dismiss_candidates(paths.root, req.items, by=req.by,
                                        logf=lambda m: _tq_log(f"{m} ({paths.name})", root))
        except FX.FixIndexError as e:
            _tq_log(f"[fix] [중요] 일괄 기각 실패 — {e} ({paths.name})", root)
            return {"ok": False, "status": "index_error", "reason": str(e), "project": paths.name}
        return {**out, "project": paths.name}

    @app.post("/fixes/review-tickets")
    def fixes_review_tickets_ep(req: FixReviewTicketsReq):
        """고른 리뷰 항목을 리뷰 문서별로 묶어 Redmine 일감을 만든다 (`#1177`) — 기본은 미리보기.

        [중요] 사람이 미리보기를 보고 승인한 뒤에만 `confirm: true` 로 다시 온다. 태그 없음·비마운트는
        다른 쓰기 대행과 같이 200 + `ok:false` 로 거절한다. 일감 쓰기는 `redmine.create_issue` 하나다.
        """
        from ..context_synth import fix_index as FX
        from ..context_synth import review_tickets as RT
        bad, _ = ctx._mount_gate(req.project, require=True)
        if bad:
            _tq_log(f"[fix] 리뷰 대응 일감 거부 — {bad.get('reason')}", root)
            return bad
        paths = ctx._mounted_paths(req.project)
        mode = ("연결" if req.issue else "생성") if req.confirm is True else "미리보기"
        _tq_log(f"[fix] 리뷰 대응 일감 {mode} 요청 {len(req.items)}건 by={req.by or '-'} "
                f"마일스톤={req.milestone or '-'} ({paths.name})", root)
        try:
            out = RT.create_review_tickets(paths, req.items, confirm=req.confirm is True, by=req.by,
                                           milestone=req.milestone, subject=req.subject,
                                           issue=req.issue)
        except FX.FixIndexError as e:
            _tq_log(f"[fix] [중요] 리뷰 대응 일감 실패 — {e} ({paths.name})", root)
            return {"ok": False, "status": "index_error", "reason": str(e), "project": paths.name}
        if req.issue:
            _tq_log(f"[fix] 리뷰 대응 일감 #{req.issue} 연결 {mode} — 연결 {len(out.get('linked') or [])}건 · "
                    f"이미 {len(out.get('already') or [])}건 · 거절 {len(out.get('rejected') or [])}건 ({paths.name})", root)
        for g in out.get("groups", []):
            _tq_log(f"[fix] 리뷰 대응 일감 {g.get('review')} {g.get('status')}"
                    f"{' #' + str(g['issue']) if g.get('issue') else ''}"
                    f" 항목 {len(g.get('items') or [])}건"
                    f"{' — ' + str(g['reason']) if g.get('reason') else ''} ({paths.name})", root)
        if out.get("reason") or out.get("rejected"):
            _tq_log(f"[fix] 리뷰 대응 일감 {mode} ok={out.get('ok')} 거절 {len(out.get('rejected') or [])}건"
                    f"{' — ' + str(out['reason']) if out.get('reason') else ''} ({paths.name})", root)
        return {**out, "project": paths.name}

    @app.post("/fixes/{serial}/structure")
    def fixes_structure_ep(serial: str, req: FixStructureReq):
        """Report the structure delta of unpushed fix work, LLM 0 (`#1259`).

        The requester sends changed file bodies on top of the branch point; the
        master measures them against the mounted twin's mirror without writing
        to it. Planned files are that number's targets. Every failure is
        200 + `ok:false` with a one-line skip notice — fix_flow never blocks.
        """
        from .. import health_delta, health_marks
        from ..context_synth import fix_index as FX
        from ..projects.config import ConfigError
        try:
            paths = ctx._mounted_paths(req.project)
        except ConfigError as e:
            _tq_log(f"[fix] 구조 증감 거부 {serial} — {e}", root)
            line = f"구조 증감 생략 — 마운트 거부: {health_delta.one_line(e)}"[:300]
            # R875-2 — 다른 실패 응답과 같은 키(summary·text)를 싣는다
            return {"ok": False, "status": "not_mounted", "reason": str(e), "project": req.project,
                    "summary": line, "text": line}
        try:
            doc = health_marks.get(paths, serial) if serial.strip().upper().startswith("H") \
                else FX.get_doc(paths.root, serial)
        except Exception as e:                               # noqa: BLE001 — 계획 칸만 비운다
            doc = {"ok": False, "reason": f"{type(e).__name__}: {e}"}
        planned = _doc_files(doc) if doc.get("ok") else []
        try:
            delta = health_delta.files_delta(paths, req.base, req.files, planned=planned)
        except Exception as e:                               # noqa: BLE001 — 보고는 흐름을 막지 않는다
            line = f"구조 증감 생략 — {type(e).__name__}: {health_delta.one_line(e)}"[:300]
            _tq_log(f"[fix] {serial} {line} ({paths.name})", root)
            return {"ok": False, "status": "structure_error", "reason": line, "summary": line, "text": line,
                    "project": paths.name}
        try:
            # R875-1 — 렌더·요약 실패도 계산 실패와 같은 생략 한 줄로 수렴한다(500 이 아니다)
            text = health_delta.render(delta)
            summary = health_delta.summary(delta)
        except Exception as e:                               # noqa: BLE001 — 보고는 흐름을 막지 않는다
            line = f"구조 증감 생략 — {type(e).__name__}: {health_delta.one_line(e)}"[:300]
            _tq_log(f"[fix] {serial} {line} ({paths.name})", root)
            return {"ok": False, "status": "structure_error", "reason": line, "summary": line, "text": line,
                    "project": paths.name}
        if not doc.get("ok"):
            text += f"\n(계획 대상을 읽지 못함 — {str(doc.get('reason'))[:120]})"
        out = {"ok": True, "summary": summary, "text": text, "planned": planned,
               "project": paths.name}
        _tq_log(f"[fix] {serial} {out['summary']} · 받은 파일 {len(req.files)} ({paths.name})", root)
        return out

    @app.post("/fixes/{item}/status")
    def fixes_status_ep(item: str, req: FixStatusReq):
        """사람이 정한 상태 또는 H 번호 검토를 기록한다. 요청 프로젝트 태그가 필요하다."""
        from .. import health_marks
        from ..context_synth import fix_index as FX
        from ..context_synth import review_close as RC
        bad, _ = ctx._mount_gate(req.project, require=True)
        if bad:
            _tq_log(f"[fix] 상태 거부 {item} — {bad.get('reason')}", root)
            return bad
        paths = ctx._mounted_paths(req.project)
        is_health = item.strip().upper().startswith("H")
        if req.note_issue is not None and (is_health or not RC.handles(item, req.state)):
            # R924-1 — 건강도 분기도 포함해 닫기 밖 요청의 note_issue 는 무시하지 않고 거절한다
            return {"ok": False, "reason": "note_issue 는 리뷰 항목을 applied·dismissed·stale 로 "
                                           "닫을 때만 받는다", "project": paths.name}
        try:
            if is_health and req.state == "review":
                if req.review is None:
                    return {"ok": False, "reason": "검토 결과(review)가 필요하다", "project": paths.name}
                out = health_marks.record_review(paths, item, **req.review.model_dump())
            elif is_health:
                out = health_marks.set_state(paths, item, req.state, note=req.note, by=req.by,
                                             branch=req.branch, commit=req.commit)
            elif RC.handles(item, req.state):
                # `#1269` — 리뷰 항목 직접 닫기는 원 일감 코멘트가 성공해야 상태를 쓴다
                out = RC.close_item(paths.root, item, req.state, note=req.note, by=req.by,
                                    branch=req.branch, commit=req.commit, note_issue=req.note_issue,
                                    logf=lambda m: _tq_log(f"{m} ({paths.name})", root))
            else:
                out = FX.set_status(paths.root, item, req.state, note=req.note, by=req.by,
                                    branch=req.branch, commit=req.commit,
                                    logf=lambda m: _tq_log(f"{m} ({paths.name})", root))
        except FX.FixIndexError as e:
            _tq_log(f"[fix] [중요] 상태 기록 실패 {item} — {e} ({paths.name})", root)
            return {"ok": False, "status": "index_error", "reason": str(e), "project": paths.name}
        except Exception as e:                               # noqa: BLE001
            if not is_health:
                raise
            _tq_log(f"[fix] 건강도 상태 기록 실패 {item} — {e} ({paths.name})", root)
            return {"ok": False, "status": "health_error", "reason": "건강도 상태를 기록하지 못했다", "project": paths.name}
        if not out.get("ok"):
            _tq_log(f"[fix] 상태 거절 {item} {req.state} — {out.get('reason')} ({paths.name})", root)
        return {**out, "project": paths.name}

    @app.post("/api/v1/anti_patterns/notify")
    def anti_patterns_notify_ep(req: AntiPatternNotifyReq):
        """리더가 머지한 _distribute_failures.md 신규 엔트리 알림.

        finalize_work_impl 가 머지 commit 에서 .claude/recipes/_distribute_failures.md
        변경 감지 시 호출. 서버는 audit log + tasks 폴더의 누적 노트 파일에 한 줄 append.
        """
        from datetime import datetime as _dt
        ts = _dt.now().isoformat(timespec='seconds')
        titles_join = ", ".join(req.titles) if req.titles else "(헤더 없음)"
        _tq_log(f"[anti-pattern] work={req.work_id} commit={req.commit_sha[:8] if req.commit_sha else '-'} "
                f"titles={titles_join} summary={req.summary[:120]!r}", root)
        # audit log 파일에 한 줄 누적
        try:
            audit_fp = _tasks_dir(root) / "_anti_patterns_audit.md"
            header = ""
            if not audit_fp.exists():
                header = ("# Anti-Pattern Audit Log\n\n"
                         "리더가 review 단계에서 발견·수정 후 메인 머지한 분산 워커 함정 기록.\n"
                         "각 줄은 work_id, commit, 추가 엔트리 제목.\n\n")
            line = (f"- `{ts}` work=`{req.work_id}` commit=`{req.commit_sha[:8] if req.commit_sha else '-'}` "
                    f"entries={titles_join}"
                    + (f" — {req.summary}" if req.summary else "")
                    + "\n")
            with open(audit_fp, 'a', encoding='utf-8') as f:
                if header:
                    f.write(header)
                f.write(line)
        except Exception as e:
            _tq_log(f"[anti-pattern] audit log write 실패: {e}", root)
        return {"ok": True, "work_id": req.work_id, "logged_at": ts,
                "titles_count": len(req.titles)}
