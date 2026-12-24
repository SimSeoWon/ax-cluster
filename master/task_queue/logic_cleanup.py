"""task_queue logic 분리 (2026-07-18) — work 종결 후처리: auto-cleanup·통합 빌드·Redmine (facade = logic.py).

lifecycle → cleanup 단방향 의존 — 이 모듈은 logic_lifecycle 을 import 하지 않는다.
"""
# [DOC] import 는 이 모듈이 실제로 쓰는 이름만 둔다 (#815 pyflakes 정리).
import json
import threading
from pathlib import Path
from typing import Optional
from .persistence import (
    TaskIndex, _tq_log, is_live_queue_root
)
from .logic_persist import update_work_meta, _save_work, _save_task
from .persistence import _now_iso


def _record_notification_outcome(idx: TaskIndex, work_id: str, round_no: int,
                                 *, error: str = "", status: str = ""):
    """Persist notification failure for requester hooks; never discard successful work."""
    with idx.lock:
        work = idx.works.get(work_id)
        if not work or int(work.get("round") or 1) != round_no:
            return
        work["notification_error"] = str(error)[:500]
        work["notification_at"] = _now_iso()
        work["termination_required"] = bool(error) and work.get("merge_status") not in (
            "merged", "rejected", "cancelled")
        if not error:
            work["noticed_status"] = status
            # `#891` — 성공 표시와 대기 표시 해제를 **한 번에** 저장한다. 따로 쓰면 그 사이에
            #    끝났을 때 「보냈는데 대기」(중복) 또는 「대기 해제됐는데 멱등 표시 없음」이 남는다.
            work["noticed_round"] = int(round_no)
            work.pop("notice_pending", None)
        _save_work(idx, work_id)


def _read_redmine_config(root: Path, project: str = "") -> dict:
    """redmine 설정. 큐 루트 `config.json` → 없으면 **마스터의 정본 해석자**로 폴백.

    [중요] **폴백이 없으면 이 이식본은 리눅스에서 영구히 침묵한다** (실측 2026-09-03):
    원전은 인프라 PC 의 `config.json` 에 redmine 3종을 적어 두는 배포 형태였는데, 우리
    큐 루트(`/home/sim/ax-state`)에는 그 파일이 **없다**. 그래서 `rm_cfg` 가 빈 dict 가 되고
    ⑹ 완료 통보가 *"config.redmine_url 미설정"* 으로 조용히 반환됐다.

    폴백 출처는 이미 있는 것들이다 — 새로 만들지 않았다:
        url      `redmine.base_url()`  (env `AX_REDMINE_URL` → 기본값)
        api_key  `redmine.api_key()`   (env → **컨테이너 DB**. `#347` 이 지적한 그 경로)
        project  `redmine.project_of(<work 의 project>)` — 레지스트리의 `redmine.project`

    [주의] `project_of` 는 **폴백하지 않는다**(`#293`) — 미설정이면 빈 문자열이고, 그때는
    이슈를 만들지 않는다. 조용히 `modularstage` 로 떨어지면 남의 프로젝트를 오염시킨다.
    """
    cfg_path = root / "config.json"
    cfg = {}
    if cfg_path.exists():
        try:
            with open(cfg_path, encoding='utf-8-sig') as f:
                cfg = json.load(f)
        except Exception:
            cfg = {}
    url = (cfg.get("redmine_url") or "").rstrip("/")
    key = cfg.get("redmine_api_key") or ""
    proj = cfg.get("redmine_project") or ""
    if not (url and key and proj):
        # 🔴 [중요] **폴백은 라이브 큐 루트에서만** (실측 2026-09-13). 이 폴백은 `~/ax-state` 에
        #    `config.json` 이 없어서 넣은 것인데 **모든 루트**에 걸려 있었다 — 테스트가 임시 루트로
        #    `register_work` 를 부르면, 셸에 `AX_PROJECTS_ROOT` 가 있을 때 진짜 키로 **진짜 이슈**가
        #    났다(NS 에 198건). 임시 루트는 원전과 같이 `config.json` 만 본다 — 없으면 건너뛴다.
        pinned = getattr(_PIN, "live", None)
        live = pinned if pinned is not None else is_live_queue_root(root)
        if not live:
            return {"url": url, "api_key": key, "project": proj}
        try:
            from ..redmine import base_url, api_key, project_of
            url = url or base_url()
            key = key or api_key()
            proj = proj or (project_of(project) if project else "")
        except Exception:                                    # noqa: BLE001
            pass
    return {"url": url, "api_key": key, "project": proj}


# 🔴 `#973` — 비동기 레드마인 작업의 라이브 판정은 **예약 시점(호출 스레드)** 에 고정한다.
#    종전에는 스레드 안의 `_read_redmine_config` 가 늦게 판정했다. 테스트가 같은 임시 루트를
#    `AX_TASK_QUEUE_ROOT` 로 라이브 선언한 틈에 늦게 돈 등재 스레드가 진짜 키로 **진짜 이슈**를
#    만들었다(NS #974, 2026-11-16 실측 · #872 동일 제목). 서비스는 늘 라이브 루트라 동작이 같다.
_PIN = threading.local()
REDMINE_JOB_THREAD = "ax-redmine-job"   # 테스트가 이 이름으로 남은 작업을 기다린다(격리)


def _spawn_redmine_job(root, job) -> None:
    """`job` 을 데몬 스레드로 돌리되, 그 스레드의 라이브 판정을 지금(예약 시점) 값으로 고정한다."""
    live = is_live_queue_root(root)

    def _run():
        _PIN.live = live
        try:
            job()
        finally:
            _PIN.live = None

    threading.Thread(target=_run, daemon=True, name=REDMINE_JOB_THREAD).start()


def _work_branch(root: Path, work_id: str, wmeta: dict) -> str:
    """이 work 의 작업 브랜치 — 규칙은 `review.work_base_branch` 하나다 (`#814`).

    저장된 `target_branch` 가 이기고, 없으면 work_id 에서 유도한다(`task/<work>/base`).
    [주의] 종전에는 저장값이 없으면 `(unknown)` 을 찍었다 — 요청자가 `target_branch` 를 비워
    등재하는 것이 정상 경로인데(유도가 정본), 공지가 실재하는 브랜치를 모른다고 적었다.
    """
    try:
        from ..work.review import work_base_branch               # noqa: PLC0415
        name = work_base_branch(work_id, wmeta)
    except Exception as e:                                    # noqa: BLE001
        _tq_log(f"[redmine] {work_id} 작업 브랜치 유도 실패: {e}", root)
        name = (wmeta.get("target_branch") or "").strip()
    return name or "(unknown)"


def _host_label(host: str) -> str:
    """`192.168.0.33` → `.33` — 공지가 써 온 표기. 사설 IPv4 가 아니면 그대로."""
    parts = host.split(".")
    if len(parts) == 4 and host.startswith("192.168.") and all(x.isdigit() for x in parts):
        return f".{parts[3]}"
    return host


def _requester_profile(root: Path, work_id: str, project: str) -> dict:
    """이 work 의 요청자가 누구인가 — 트윈 `config.yaml` 에서 읽는다 (`#814`, 사용자 결정 2026-10-17).

        master     `requester: master`                         → 마스터가 ⑦ 준비(`ax-followup.timer`)
        workshop   `role: requester` 작업장이 있다             → 그 호스트(`.33` 등)
        unset      둘 다 없음 · 모르는 `requester:` 값 · 설정을 못 읽음 → 기계를 가리키지 않는다

    [중요] **`.33` 으로 기본값을 두지 않는다** — 종전 공지는 요청자가 마스터인 AXCluster 에도
    `.33` 절차를 적었다. 해석 경로는 레드마인 폴백과 같다(`Registry.load().config_of(project)`).
    판정과 사유는 **항상 로그로 남긴다** — 미지정으로 떨어진 이유가 침묵하지 않게.
    """
    prof = {"kind": "unset", "hosts": [], "why": "missing", "value": ""}
    if not (project or "").strip():
        prof["why"] = "unreadable"
        _tq_log(f"[redmine] {work_id} 요청자 판정: unset — work.project 가 비었다", root)
        return prof
    try:
        from ..projects.config import Registry                   # noqa: PLC0415
        cfg = Registry.load().config_of(project)
    except Exception as e:                                    # noqa: BLE001
        prof["why"] = "unreadable"
        _tq_log(f"[redmine] {work_id} 요청자 판정: unset — 트윈 설정을 못 읽었다 "
                f"(project={project!r}): {e}", root)
        return prof
    if cfg.requester_is_master:
        prof.update(kind="master", why="")
    elif cfg.requester:
        # 모르는 값은 마스터로 추정하지 않는다 — 작업장 역할로도 내려가지 않는다(명시가 틀렸다)
        prof.update(why="unknown_value", value=cfg.requester)
    elif cfg.requester_hosts():
        prof.update(kind="workshop", why="", hosts=cfg.requester_hosts())
    _tq_log(f"[redmine] {work_id} 요청자 판정: {prof['kind']}"
            + (f" hosts={prof['hosts']}" if prof["hosts"] else "")
            + (f" — 사유 {prof['why']}" if prof["why"] else "")
            + (f" (requester={prof['value']!r} 는 인식하지 않는 값)" if prof["value"] else "")
            + f" (project={project!r})", root)
    return prof


def _unset_reason_line(prof: dict) -> str:
    """미지정 사유 한 줄 — 절대 경로·예외 문자열은 싣지 않는다(레드마인에 남는다)."""
    if prof.get("why") == "unknown_value":
        return (f"트윈 설정의 `requester: {prof.get('value')}` 는 인식하지 않는 값이다 "
                "(인식하는 값은 `master` 하나다).")
    if prof.get("why") == "unreadable":
        return "트윈 설정(`config.yaml`)을 읽지 못해 요청자를 판정하지 않았다."
    return ("트윈 설정(`config.yaml`)에 요청자가 지정돼 있지 않다 — "
            "`requester:` 키도 `role: requester` 작업장도 없다.")


def _redmine_post_issue(rm_cfg: dict, subject: str, description: str,
                        fixed_version: str = "") -> Optional[int]:
    """큐에서 해석한 접속 설정으로 이슈를 만들고, 성공하면 이슈 번호를 반환한다."""
    if not (rm_cfg.get("url") and rm_cfg.get("api_key") and rm_cfg.get("project")):
        return None
    from ..redmine import create_issue

    try:
        result = create_issue(subject, description, project=rm_cfg["project"],
                              fixed_version=(fixed_version or "").strip(),
                              key=rm_cfg["api_key"], url=rm_cfg["url"])
    except (AttributeError, TypeError, ValueError):    # 구문은 맞지만 생성 응답의 형태가 잘못됨
        return None
    return result.get("id")


def _redmine_add_note(rm_cfg: dict, issue_id: int, notes: str,
                      status_name: str = "") -> bool:
    """기존 이슈에 **노트**를 붙인다 (필요하면 상태도). 성공 여부만 돌려준다.

    [중요] 사건마다 이슈를 새로 만들지 않는다 — work 하나에 이슈 하나이고, 라운드·전진·
    추가 개선·마감이 **그 이슈의 노트**로 쌓인다 (사용자 2026-09-04).
    """
    if not (rm_cfg.get("url") and rm_cfg.get("api_key") and issue_id):
        return False
    from ..redmine import update_issue

    result = update_issue(issue_id, notes=notes, status_name=status_name,
                          key=rm_cfg["api_key"], url=rm_cfg["url"])
    return result.startswith("레드마인 #")


def create_work_issue_async(idx: TaskIndex, work_id: str):
    """🔴 **등재 시점에** 그 분산 작업의 레드마인 이슈를 만든다 (사용자 2026-09-04:
    *"완료시 만들지말고 작업 등재할때 만들라고"*).

    [주의] 종전에는 **라운드가 끝나야** 이슈가 났다. 그래서 ⑺ 에서 「추가 개선을 하기로 했다」
    같은 결정이 생겨도 적을 자리가 없었고, 기입이 전부 마지막에 몰렸다 — 타이밍이 안 맞았다.

    [중요] 실패는 등재를 막지 않는다 — 큐가 정본이고 레드마인은 기록이다. 다만 **왜 못 만들었는지
    는 찍는다**(조용한 침묵이 이 저장소가 가장 비싸게 치른 부류다).
    """
    def _job():
        try:
            with idx.lock:
                wmeta = idx.works.get(work_id)
                if not wmeta or wmeta.get("redmine_issue_id"):
                    return
                title = wmeta.get("title", work_id)
                target_branch = _work_branch(idx.root, work_id, wmeta)
                project = wmeta.get("project") or ""
                # 🔴 등재가 스탬프한 마일스톤 (`#652`). 빈 값이면 종전과 같이 무버전이다
                fixed_version = str(wmeta.get("fixed_version") or "")
            rm_cfg = _read_redmine_config(idx.root, project)
            missing = [n for n, v in (("url", rm_cfg.get("url")),
                                      ("api_key", rm_cfg.get("api_key")),
                                      ("project", rm_cfg.get("project"))) if not v]
            if missing:
                _tq_log(f"[redmine] {work_id} 이슈 생성 스킵 — 없는 것: {', '.join(missing)} "
                        f"(work.project={project!r})", idx.root)
                return
            # 🔴 ③ 줄은 요청자에 따라 갈린다 (`#814`) — `.33` 을 기본값으로 박지 않는다
            prof = _requester_profile(idx.root, work_id, project)
            if prof["kind"] == "master":
                step3 = ("3. 요청자는 마스터다 — `ax-followup.timer` 가 격리 worktree 에서 서브 브랜치를 "
                         "작업 브랜치에 머지·검사해 ⑦ 을 준비하고, 사람 승인 뒤 "
                         "`review.advance_work(..., confirm=True)` 가 전진시킨다")
            elif prof["kind"] == "workshop":
                who = " · ".join(f"`{_host_label(h)}`" for h in prof["hosts"])
                step3 = f"3. {who} 이 `ax-advance` 로 서브 브랜치를 작업 브랜치에 머지·빌드하고 전진시킨다"
            else:
                step3 = ("3. 요청자가 서브 브랜치를 작업 브랜치에 머지·검사하고 전진시킨다 "
                         "(`review.advance_work`) — " + _unset_reason_line(prof))
            desc = "\n".join([
                "분산 작업 등재 — 이 이슈에 라운드마다 기록이 쌓인다",
                "",
                f"- work_id: {work_id}",
                f"- 작업 브랜치: `{target_branch}`",
                f"- 프로젝트: {project}",
                "",
                "## 진행 방식",
                "",
                "1. 마스터가 조각을 워커에 파견하고, 조각마다 서브 브랜치에 커밋한다",
                "2. 전부 끝나면 이 이슈에 **라운드 완료** 노트가 붙는다",
                step3,
                "4. 더 고칠 것이 있으면 그 내용을 여기 적고 다음 라운드를 등재한다",
                "5. 마감하면 `main` 머지 뒤 이 이슈를 닫는다",
            ])
            iid = _redmine_post_issue(rm_cfg, f"[분산 작업] {title}", desc, fixed_version)
            if not iid:
                _tq_log(f"[redmine] {work_id} 이슈 생성 실패 (네트워크/인증/필수필드 확인)",
                        idx.root)
                return
            update_work_meta(idx, work_id, redmine_issue_id=iid)
            # [중요] **마일스톤이 붙었는지도 찍는다** (`#652`) — 「붙인 줄 알았는데 무버전」이
            #    바로 이 프로젝트가 한 달을 보낸 상태다. 조용한 생략을 로그로 깬다.
            if (fixed_version or "").strip():
                from ..redmine import resolve_version_id
                ok = bool(resolve_version_id(fixed_version.strip(), project=rm_cfg["project"],
                                             key=rm_cfg["api_key"], url=rm_cfg["url"]))
                _tq_log(f"[redmine] {work_id} 등재 이슈 생성: #{iid} · 마일스톤 "
                        f"{fixed_version!r} → {'붙었다' if ok else '못 찾아 생략'}", idx.root)
            else:
                _tq_log(f"[redmine] {work_id} 등재 이슈 생성: #{iid} · 마일스톤 없음 "
                        f"(등재가 fixed_version 을 안 실었다)", idx.root)
        except Exception as e:                               # noqa: BLE001
            _tq_log(f"[redmine] {work_id} 등재 이슈 예외: {e}", idx.root)

    _spawn_redmine_job(idx.root, _job)


def _ticket_note(work: dict, prof: dict, branch: str, done: list, lost: list, more: list) -> str:
    """티켓으로 도는 작업의 사이클이 끝났을 때 Root 티켓에 적는 글 (`#1474`).

    `done` 은 `(태스크 브랜치, 파일)`, `lost` 는 `(파일, 사유)` 다. 자동 경로로 세션에 닿으므로 사실만 적는다.
    """
    wid, failed = work.get("work_id"), len(lost)
    here = f'"<backends.python>" .ax/lib/axmaster/clientside/ticket_close.py show {wid}'
    there = f"python -m master.work.prefill_close show {wid} --repo <운영 저장소>"
    on_master = f"- 결과 보기: `{there}` · 순서는 `master/skills/ax-plan/reference/prefill.md`"
    on_shop = f"- 결과 보기: 체크아웃에서 `{here}` · 순서는 `ax-advance` 스킬의 `reference/ticket-close.md`"
    if prof["kind"] == "master":
        where = ["요청자는 마스터다.", on_master]
    elif prof["kind"] == "workshop":
        where = [f"요청자는 {' · '.join(f'`{_host_label(h)}`' for h in prof['hosts'])} 다.", on_shop]
    else:
        where = [_unset_reason_line(prof), f"{on_master} (마스터가 요청자일 때)", f"{on_shop} (작업 PC 가 요청자일 때)"]
    lines = [
        f"사이클 {int(work.get('round') or 1)} 의 티켓이 모두 끝났다" + (" — 일부는 실패했다" if failed else ""),
        "",
        f"- work_id: {wid}",
        f"- 분산작업 브랜치: `{branch}`",
        f"- 성공한 티켓 {len(done)}개, 실패한 티켓 {failed}개." + (" 실패한 티켓을 버리면 나머지를 머지할 수 있다." if failed else ""),
        "",
        "커밋은 태스크 브랜치에만 있다. 티켓과 맞는지와 합친 상태의 검사는 분산작업 브랜치에 머지하기 전에 한 번에 본다.",
        "메인 브랜치는 바뀌지 않았다.",
        "",
        "## 태스크 브랜치",
        "",
        *(f"- `{name}` — `{path}`" for name, path in done),
    ]
    if lost:
        lines += ["", "## 실패 사유", "", *(f"- {path}: {why or '사유 없음'}" for path, why in lost)]
    return "\n".join([*lines, *more, "", "## 결과를 보는 곳", "", *where])


def _try_create_review_issue_async(idx: TaskIndex, work_id: str,
                                    build_status: str = "passed",
                                    build_log_tail: str = "",
                                    build_error: str = ""):
    """라운드 완료·실패 종결·build_failed 통보 (백그라운드).
    전송 실패는 work에 기록하고 cleanup 흐름은 중단하지 않는다 (#701).

    Args:
        build_status: "passed" (default) 또는 "failed" — 통합 빌드 결과
        build_log_tail: 빌드 실패 시 마지막 로그 일부 (이슈 본문에 첨부)
        build_error: 빌드 실패 시 짧은 에러 요약
    """
    def _job():
        _r = 0
        try:
            with idx.lock:
                wmeta = idx.works.get(work_id)
                if not wmeta:
                    return
                # [중요] 이슈는 **등재 때** 만들어져 있다 — 라운드 완료는 그 이슈에 **노트**로
                #    붙인다 (사용자 2026-09-04). 없으면(등재 때 실패) 여기서 만든다.
                issue_id = wmeta.get("redmine_issue_id")
                # 멱등 — 같은 라운드의 완료를 두 번 적지 않는다
                _r = int(wmeta.get("round", 1) or 1)
                merge_status = wmeta.get("merge_status") or "ready_for_review"
                if (int(wmeta.get("noticed_round", 0) or 0) >= _r
                        and (wmeta.get("noticed_status") or "ready_for_review") == merge_status):
                    if wmeta.pop("notice_pending", None) is not None:      # `#891`
                        _save_work(idx, work_id)
                    return
                title = wmeta.get("title", work_id)
                target_branch = _work_branch(idx.root, work_id, wmeta)
                # [중요] 레드마인 프로젝트는 **work 의 project 축**에서 온다 (`#293`) —
                #    상수로 박으면 NS 의 완료가 ModularStage 에 등재된다.
                work_project = wmeta.get("project") or ""
                # verified / failed / cancelled 분리
                tasks_all = [t for t in idx.tasks.values() if t.get("work_id") == work_id]
                # 🔴 [중요] **이번 라운드 것만 알린다.** work 하나가 여러 라운드를 돌고,
                #    지난 라운드 조각은 ⑺ 에서 이미 작업 브랜치로 들어갔다. 다 실으면
                #    `.33` 이 「이번에 머지할 것」을 목록에서 가려낼 수 없다.
                _round = int(wmeta.get("round", 1) or 1)
                if any(int(t.get("round") or 0) > 0 for t in tasks_all):
                    tasks_all = [t for t in tasks_all
                                 if int(t.get("round") or 0) in (0, _round)]
                tasks_v = [t for t in tasks_all if t.get("status") == "verified"]
                # 🔴 `#821` — 인프라 판단 불가(`infra_undecided`)는 「미완성 파일(failed)」에
                #    섞지 않는다. 코드 판정이 아니라 마스터 검증 인프라가 판정을 못 낸 조각이다.
                tasks_iu = [t for t in tasks_all
                            if t.get("status") == "failed" and t.get("infra_undecided")]
                tasks_f = [t for t in tasks_all
                           if t.get("status") == "failed" and not t.get("infra_undecided")]
                # 🔴 [중요] `cancelled` 를 **둘로 가른다** (사용자 결정 2026-09-04).
                #    `no_work` = *"골조에 `[PSEUDO]` 가 0개 = 이미 완성된 파일"* 이고 실패도
                #    취소도 아니다. 뭉뚱그리면 공지에서 실패로 읽힌다 — 공지 본문이 사실과
                #    다른 말을 하는 것을 사용자가 「눈속임」이라 불렀다(2026-09-03).
                tasks_cx = [t for t in tasks_all if t.get("status") == "cancelled"]
                tasks_nw = [t for t in tasks_cx if t.get("no_work")]
                # [중요] 요청자 인계(`#757` · 사용자 결정 2026-10-09 ①)도 「취소」가 아니다 —
                #    ⑦ 에서 사람이 채운다. 「취소된 파일」에 섞으면 접은 조각으로 읽힌다.
                tasks_ho = [t for t in tasks_cx
                            if not t.get("no_work") and t.get("requester_handoff")]
                tasks_c = [t for t in tasks_cx
                           if not t.get("no_work") and not t.get("requester_handoff")]
                files_v = sorted({t.get("target_file", "") for t in tasks_v if t.get("target_file")})
                files_c = sorted({t.get("target_file", "") for t in tasks_c if t.get("target_file")})
                nw_details = [(t.get("target_file", "?"),
                               str(t.get("cancel_reason") or "")[:200]) for t in tasks_nw]
                ho_details = [(t.get("target_file", "?"),
                               str(t.get("cancel_reason") or "")[:200]) for t in tasks_ho]
                # failed task 의 reason 도 같이 — 사용자 진단용
                fail_details = []
                for t in tasks_f:
                    rf = t.get("target_file", "?")
                    last_fb = (t.get("fail_detail") or t.get("last_feedback") or
                               t.get("verdict_feedback") or t.get("fail_reason") or "")
                    fail_details.append((rf, str(last_fb)[:200]))
                # 산출물은 마스터 스풀(트윈 루트 기준 `responses/<work>/<task>.json`,
                # `infer.spool_path`)에 있다 — 절대 경로는 싣지 않는다.
                iu_details = []
                for t in tasks_iu:
                    tid = str(t.get("task_id") or "?")
                    files = [str(f) for f in (t.get("target_file"), t.get("header_file")) if f]
                    iu_details.append((tid, ", ".join(f"`{f}`" for f in files) or "?",
                                       str(t.get("fail_reason") or "")[:200],
                                       f"responses/{work_id}/{tid}.json"))
                from ..work import workmodel as WM
                execution = WM.Work.from_record(wmeta, tasks_all).execution_summary()
                success_evidence = [
                    (t.get("task_id") or "?", t.get("submitted_branch") or t.get("branch") or "기록 없음")
                    for t in tasks_v
                ]

            rm_cfg = _read_redmine_config(idx.root, work_project)
            # [중요] **무엇이 없어서 안 갔는지 찍는다.** 종전에는 url 하나만 보고 한 문구로
            #    반환해서, 키가 없는 것과 프로젝트가 없는 것이 같은 침묵으로 보였다.
            missing = [n for n, v in (("url", rm_cfg.get("url")),
                                      ("api_key", rm_cfg.get("api_key")),
                                      ("project", rm_cfg.get("project"))) if not v]
            if missing:
                _record_notification_outcome(idx, work_id, _r,
                    error="Redmine 통보 설정 누락: " + ", ".join(missing))
                _tq_log(f"[redmine] {work_id} 스킵 — 없는 것: {', '.join(missing)} "
                        f"(work.project={work_project!r})", idx.root)
                return

            # [주의] **`no_work` 는 미완성이 아니다** — 제목에 「일부 미완성」을 붙이지
            #    않는다. 골조가 완성본이라 채울 것이 없었던 조각이고, 그것은 정상 결과다.
            #    [주의] 요청자 인계분은 **미완성이다** — 사람이 ⑦ 에서 채워야 한다(`#757`).
            partial = bool(tasks_f or tasks_c or tasks_ho or tasks_iu)
            build_failed = (build_status == "failed")
            if build_failed:
                subject_prefix = "[빌드 실패] 통합 빌드 게이트 차단"
            elif partial:
                subject_prefix = "[리뷰 요청 — 일부 미완성]"
            else:
                subject_prefix = "[리뷰 요청]"
            subject = f"{subject_prefix} {title}"
            # [중요] **여기서 「검증 통과」·「빌드 통과」를 주장하지 않는다** (사용자 지적
            #    2026-09-03). 조각 하나씩 도장을 찍는 것은 값이 없고, 마스터는 애초에 빌드를
            #    하지 않는다. 조각의 `verified` 는 *"그 조각 작업이 끝났다"* 는 신호일 뿐이다.
            #    **실제 검사는 `.33` 이 서브 브랜치를 전부 머지한 뒤 한 곳에서 한다.**
            #    [주의] 종전 문구는 `통합 빌드: [완료] 통과` 를 **무조건** 찍었다 — 아무도
            #    빌드하지 않았는데 통과라고 적는 거짓말이었다.
            header_line = f"라운드 {_r} 완료 — 통합·검사·전진 판단 요청"
            lines = [
                header_line,
                "",
                f"- work_id: {work_id}",
                f"- 작업 브랜치: `origin/{target_branch}`",
                f"- 완료된 조각: {len(tasks_v)}건"
                + (f" / 실패: {len(tasks_f)}건" if tasks_f else "")
                + (f" / 인프라 판단 불가: {len(tasks_iu)}건" if tasks_iu else "")
                + (f" / 할 일 없음: {len(tasks_nw)}건" if tasks_nw else "")
                + (f" / 요청자 인계: {len(tasks_ho)}건" if tasks_ho else "")
                + (f" / 취소: {len(tasks_c)}건" if tasks_c else ""),
                "",
                "[중요] **아직 아무것도 검증되지 않았다.** 조각은 각자 자기 서브 브랜치에",
                "커밋만 된 상태다 — 통합 빌드도, 교차 파일 정합성 검사도 하지 않았다.",
                "그 검사는 아래 ⑴ 에서 **전부 머지한 뒤 한 번** 한다.",
                "",
                "## 서브 브랜치 (머지 대상)",
            ]
            # [중요] **이름을 여기서 조립하지 않는다** — 규약은 `branch_names.durable_branch`
            #    하나다. 실측 2026-09-05: 여기서 `task/{work}/{task}` 로 만들어 라운드
            #    (`r1/`)가 빠졌고, 사람이 읽는 목록이 **실물과 다른 브랜치**를 가리켰다.
            def _branch_of(t) -> str:
                if t.get("branch"):
                    return str(t["branch"])
                try:
                    from ..work.branch_names import durable_branch     # noqa: PLC0415
                    return durable_branch(work_id, str(t.get("task_id", "")),
                                          int(t.get("round") or 0))
                except Exception:                                      # noqa: BLE001
                    return f"task/{work_id}/{t.get('task_id','')}"

            for t in tasks_v:
                b = _branch_of(t)
                lines.append(f"- `{b}` — `{t.get('target_file','')}`")
            lines.append("")
            lines.append("## 구현 파일")
            for f in files_v[:50]:
                lines.append(f"- `{f}`")
            if len(files_v) > 50:
                lines.append(f"- … 외 {len(files_v) - 50}건")

            if tasks_f:
                lines += ["", "##  미완성 파일 (failed) — 수동 보완 필요"]
                for rf, fb in fail_details[:30]:
                    if fb:
                        lines.append(f"- `{rf}` — {fb}")
                    else:
                        lines.append(f"- `{rf}`")
                if len(fail_details) > 30:
                    lines.append(f"- … 외 {len(fail_details) - 30}건")

            # 🔴 `#821` 절 — 사실만 싣는다(자동 경로로 요청자 LLM 세션에 닿는다, 리포트 60).
            iu_section = []
            if tasks_iu:
                iu_section = ["", f"## 인프라 판단 불가 — 마스터 검증 인프라 오동작 ({len(tasks_iu)}건)",
                              "",
                              "이 조각들은 코드 판정이 아니다. 마스터의 층2 검증이 판정을 내지 못해",
                              "커밋되지 않았고, 큐 상태는 `failed`(infra_undecided) 이다(#821).",
                              "작성된 파일 내용은 마스터 스풀(트윈 루트 기준 경로)에 남아 있다.",
                              "이 조각들은 라운드를 반려(rejected)로 만들지 않았다.",
                              ""]
                for tid, files, why, spool_rel in iu_details[:30]:
                    iu_section.append(f"- {tid} — {files} — 사유: {why or '기록 없음'} — "
                                      f"스풀 `{spool_rel}`")
                if len(iu_details) > 30:
                    iu_section.append(f"- … 외 {len(iu_details) - 30}건")
            lines += iu_section

            if tasks_nw:
                lines += ["", f"## 할 일 없음 — 골조가 이미 완성본이다 ({len(tasks_nw)}건)", "",
                          "[중요] 실패가 아니다. 이 조각들은 골조에 `[PSEUDO]` 가 0개라",
                          "채울 본문이 없었고 **파견하지 않았다**(추론 비용 0). 원전도 그 경우",
                          "태스크를 skip 한다. 서브 브랜치도 없으므로 머지 대상이 아니다.",
                          "[주의] 의도한 것이 아니라면 **골조에 `[PSEUDO]` 를 넣어** 다시 등재한다.",
                          ""]
                for rf, why in nw_details[:30]:
                    lines.append(f"- `{rf}`" + (f" — {why}" if why else ""))
                if len(nw_details) > 30:
                    lines.append(f"- … 외 {len(nw_details) - 30}건")

            if tasks_ho:
                lines += ["", f"## 요청자가 맡은 조각 — ⑦ 통합에서 손으로 채운다 ({len(tasks_ho)}건)",
                          "",
                          "[중요] 서브 브랜치가 없으므로 머지 대상이 아니다. 통합 트리에서",
                          "이 파일의 본문을 직접 채운 뒤 한 번 검사한다(`#757`).",
                          ""]
                for rf, why in ho_details[:30]:
                    lines.append(f"- `{rf}`" + (f" — {why}" if why else ""))
                if len(ho_details) > 30:
                    lines.append(f"- … 외 {len(ho_details) - 30}건")

            if tasks_c:
                lines += ["", "## 취소된 파일 (cancelled)"]
                for f in files_c[:30]:
                    lines.append(f"- `{f}`")

            if build_failed:
                lines += ["", "## [실패] 통합 빌드 실패 로그 (마지막 부분)"]
                if build_error:
                    lines.append(f"- 요약: {build_error}")
                if build_log_tail:
                    lines.append("```")
                    lines.append(build_log_tail[-2500:])
                    lines.append("```")

            # [중요] **지시는 받는 사람이 실제로 칠 수 있는 것이어야 한다.** 원전 문구는
            #    `master_orchestrator --finalize` 였는데 그 exe 는 `.33` 에 없다 — 있지도
            #    않은 명령을 지시하는 절차서가 원전 이식에서 값을 치른 그 부류(`#297`)다.
            #    🔴 우리 정본 ⑺ 은 요청자(`.33`)가 **`ax-advance`** 로 서브 브랜치를 작업
#    브랜치에 머지·빌드하고 「버그냐 구조냐」를 판단해 **한 칸 전진**시키는 것이다.
#    [주의] `ax-review`(main 반영)와 **다른 단계**다 — 그 둘을 섞어 오지시를 냈다
#    (2026-09-04, 사용자: *"리뷰 요청은 왜한건데? 전혀 다른 스킬을 요청한거 같은데"*).
            # 🔴 `#814` — 요청자는 **트윈 설정에서** 읽는다(`_requester_profile`). 세 갈래 모두
            #    사실만 적는다: 이 노트는 자동 경로로 세션에 닿고, 명령형은 주입으로 거부된다(리포트 60).
            prof = _requester_profile(idx.root, work_id, work_project)
            if prof["kind"] == "master":
                lines += [
                    "",
                    "## 다음 단계 — 요청자는 마스터다 (트윈 설정 `requester: master` · 정본 ⑺ · 라운드 종결)",
                    "",
                    "[중요] **`main` 에 올리는 단계가 아니다.** 여기서 움직이는 것은 이 work 의",
                    f"작업 브랜치 `{target_branch}` 하나이고, 한 칸 **전진**시키는 것이다.",
                    "",
                    "1. 마스터의 `ax-followup.timer`(1분 주기)가 이 라운드의 ⑦ 을 준비한다 —",
                    "   격리 worktree 에서 서브 브랜치를 **전부 작업 브랜치에 머지**하고, 통합 검사와",
                    "   이번 라운드가 건드린 파일의 회귀 검사를 **한 번** 돌린다.",
                    "   사람의 워킹트리와 `main` 은 건드리지 않는다.",
                    "2. 준비 결과(at_gate · stopped · error)는 이 이슈에 노트로 붙는다. 준비는",
                    "   `review.advance_work(confirm=False)` 까지이고 push 하지 않는다.",
                    "3. at_gate 에서 「버그인가, 구조를 고쳐야 하는가」는 **사람이 판단한다.**",
                    "   · 이상 없음 → 승인 발화로 `advance_work(..., confirm=True)` 가 돌아 작업 브랜치가 **전진**(push)한다",
                    "   · 버그      → 그 트리에서 고쳐 커밋하거나, 다음 라운드로 넘긴다",
                    "   · 구조 수정  → **전진 보류** · 지시 주석을 남긴 골조로 다음 라운드가 등재된다",
                    "4. 다음 라운드는 `improve_work(work_id, round=현재+1)` 이고 —",
                    "   서브태스크 브랜치가 전진한 tip 에서 다시 갈라진다.",
                ]
            elif prof["kind"] == "workshop":
                who = " · ".join(f"`{_host_label(h)}`" for h in prof["hosts"])
                lines += [
                    "",
                    f"## 다음 단계 — 요청자 {who} 에서 한다 (정본 ⑺ · 라운드 종결)",
                    "",
                    "[중요] **`main` 에 올리는 단계가 아니다.** 여기서 움직이는 것은 이 work 의",
                    f"작업 브랜치 `{target_branch}` 하나이고, 한 칸 **전진**시키는 것이다.",
                    "",
                    f"1. {who} 체크아웃에서 `claude` 를 열고 **`work {work_id} 라운드 종결`**",
                    "   (또는 `전진시켜`) — **`ax-advance`** 스킬이 잡는다.",
                    "   [주의] `#N 리뷰`·`머지 검토`는 **다른 스킬**(`ax-review`)이고 그건 `main`",
                    "   반영 단계다 — 라운드 직후에 부르는 것이 아니다.",
                    "2. 서브 브랜치를 **전부 작업 브랜치에 머지한다** — 옆에 세운 worktree 에서.",
                    "   [중요] 사람의 워킹트리는 건드리지 않는다. `main` 도 만지지 않는다.",
                    "3. **거기서 한 번 통합 빌드한다** — 조각별로 나눠 보지 않는다:",
                    "   교차 파일 정합성은 전부 모아 놓고 세워야 드러난다.",
                    "4. 결과를 보고 **「버그인가, 구조를 고쳐야 하는가」를 판단한다.**",
                    "   · 이상 없음 → 승인해 `advance_work(..., confirm=True)` 로 **전진**(push)",
                    "   · 버그      → 그 트리에서 고쳐 커밋하거나, 주석 남기고 다음 라운드",
                    "   · 구조 수정  → **전진 보류** · `.h`/`.cpp` 에 지시 주석 → 다음 라운드 등재",
                    "5. 다음 라운드는 `target_branch` 에 **전진한 그 브랜치**를 실어 재등재한다 —",
                    "   서브태스크 브랜치가 전진한 tip 에서 다시 갈라진다.",
                ]
            else:
                lines += [
                    "",
                    "## 다음 단계 — 요청자 미지정 (정본 ⑺ · 라운드 종결)",
                    "",
                    _unset_reason_line(prof),
                    "그래서 이 노트는 ⑦ 을 수행할 기계를 적지 않는다.",
                    "",
                    "[중요] **`main` 에 올리는 단계가 아니다.** 여기서 움직이는 것은 이 work 의",
                    f"작업 브랜치 `{target_branch}` 하나이고, 한 칸 **전진**시키는 것이다.",
                    "",
                    "⑦ 은 서브 브랜치를 전부 작업 브랜치에 머지해 격리 트리에서 한 번 검사하고,",
                    "「버그인가, 구조를 고쳐야 하는가」를 사람이 판단한 뒤",
                    "`review.advance_work(..., confirm=True)` 로 전진하는 단계다(요청자 스킬 `ax-advance`).",
                    "`confirm=False` 가 기본이고, 그때는 push 하지 않는다.",
                ]
            if partial:
                lines.append("")
                lines.append("[주의] 실패·취소분이 있다 — 그 조각은 머지 대상이 아니다. "
                             "손으로 채우거나 task 를 재등재해 워커를 다시 돌린다.")
            lines += [
                "",
                "## 작업 전체가 끝났으면 — 그때가 `main` 이다",
                "",
                "전진을 여러 번 해서 목표에 닿았을 때만 `ax-review` → "
                "`review.finalize_work(..., confirm=True)`. "
                "[중요] `main` 을 옮기는 것은 사람의 자리다.",
            ]
            description = "\n".join(lines)
            if merge_status in ("rejected", "cancelled"):
                subject = f"[분산 작업 종결 — {merge_status}] {title}"
                description = "\n".join([
                    f"라운드 {_r} 종결 — {merge_status}",
                    f"- work_id: {work_id}",
                    f"- 완료 {len(tasks_v)} / 실패 {len(tasks_f)} / 취소 {len(tasks_c)} / 할 일 없음 {len(tasks_nw)}"
                    + (f" / 요청자 인계 {len(tasks_ho)}" if tasks_ho else "")
                    + (f" / 인프라 판단 불가 {len(tasks_iu)}" if tasks_iu else ""),
                    "작업은 실패·취소로 종결됐으며 통합·전진 대기 대상이 아니다.",
                    "하위 태스크의 verified 이력은 보존한다.",
                    # 🔴 `#821` (사용자 결정 2026-10-13) — 반려 work 의 브랜치는 지우지 않는다.
                    #    취소(cancelled) work 은 종전대로 마스터 정리 주기(#787)가 지운다.
                    ("이 work 의 원격 브랜치 task/<work>/* 는 지우지 않고 그대로 남아 있다 "
                     "(#821 — 반려 work 브랜치 보존). 서브 브랜치는 분리돼 있어 main 은 영향받지 않았다."
                     if merge_status == "rejected" else
                     "이 work 의 원격 브랜치 task/<work>/* 는 마스터의 정리 주기(#787)가 지우고, "
                     "지운 ref·tip 해시를 이 이슈에 노트로 남긴다(해시로 복원 가능)."),
                    "사람의 워킹트리·main은 변경하지 않았다.",
                    "", "## 실패 사유",
                    *[f"- {name}: {feedback or '사유 없음'}" for name, feedback in fail_details],
                    "", "## 취소된 파일",
                    *[f"- {t.get('target_file') or '?'}: {t.get('cancel_reason') or '사유 없음'}"
                      for t in tasks_c],
                    *iu_section,
                ])

            # `#1474` — 티켓 작업은 골조 방식과 머지하는 곳도 명령도 다르다. 성공한 티켓이 없거나 취소된 작업은 위의 글 그대로다
            tickets = wmeta.get("tickets") and tasks_v and merge_status != "cancelled"
            if tickets:
                more = iu_section
                if build_failed:
                    more = [*more, "", "## 합친 상태의 검사 실패", "", build_error or "사유 기록 없음", "```", build_log_tail[-2500:], "```"]
                description = _ticket_note(
                    {**wmeta, "work_id": work_id}, prof, target_branch,
                    [(_branch_of(t), t.get("target_file", "")) for t in tasks_v],
                    [*fail_details, *((files, why) for _, files, why, _ in iu_details)], more)

            if execution["rework_required"] and not tickets:
                description += "\n\n" + "\n".join([
                    "## 골조 수정 후 재작업 필요",
                    "할당 가능한 조각과 실행 중인 조각이 없다. 골조 실패 조각의 재작업 판단이 필요하다.",
                    *[f"- {t['task_id']}: {t['reason']}" for t in execution["rework_tasks"]],
                    "", "## 성공 조각의 커밋 증거",
                    "성공 조각의 제출 브랜치와 태스크 본문의 submit_meta 커밋 기록은 보존한다.",
                    *[f"- {tid}: 제출 브랜치 `{branch}`" for tid, branch in success_evidence],
                ])

            if issue_id:
                if not _redmine_add_note(rm_cfg, int(issue_id), description):
                    _record_notification_outcome(idx, work_id, _r,
                        error=f"Redmine #{issue_id} 라운드 {_r} 노트 전송 실패")
                    _tq_log(f"[redmine] {work_id} 라운드 {_r} 노트 실패 — #{issue_id}", idx.root)
                    return
                _record_notification_outcome(idx, work_id, _r, status=merge_status)
                update_work_meta(idx, work_id, noticed_round=_r)
                _tq_log(f"[redmine] {work_id} 라운드 {_r} 완료 노트 → #{issue_id}", idx.root)
            else:
                # 등재 때 못 만들었다 — 여기서 만든다 (제목은 등재분과 같은 규약)
                issue_id = _redmine_post_issue(rm_cfg, subject, description)
                if not issue_id:
                    _record_notification_outcome(idx, work_id, _r,
                        error="Redmine 종결 통보 이슈 생성 실패")
                    _tq_log(f"[redmine] {work_id} 이슈 생성 실패 (네트워크/인증/필수필드 확인)",
                            idx.root)
                    return
                _record_notification_outcome(idx, work_id, _r, status=merge_status)
                update_work_meta(idx, work_id, redmine_issue_id=issue_id, noticed_round=_r)
                _tq_log(f"[redmine] {work_id} 이슈 생성: #{issue_id} "
                        f"[주의] 등재 때 만들어졌어야 한다", idx.root)
        except Exception as e:
            if _r:
                _record_notification_outcome(idx, work_id, _r,
                    error=f"종결 통보 예외: {type(e).__name__}: {e}")
            _tq_log(f"[redmine] {work_id} 예외: {e}", idx.root)

    _spawn_redmine_job(idx.root, _job)


_TERMINAL = ("verified", "failed", "cancelled")


def _record_piece_fail_notice(idx: TaskIndex, task_id: str, *, error: str = "",
                              issue_id=None):
    """조각 실패 즉시 통보의 결과를 **그 조각 레코드에** 남긴다 (`#780`).

    [주의] work 의 `notification_error`·`termination_required` 는 라운드 공지의 계약이다
    (`#701`, 요청자 훅이 읽는다) — 라운드 진행 중 통보 실패로 그 표시를 켜면 「라운드가
    끝났는데 통보가 안 갔다」로 읽힌다. 그래서 여기는 조각 쪽 필드만 쓴다.
    """
    with idx.lock:
        t = idx.tasks.get(task_id)
        if not t:
            return
        t.pop("fail_notice_pending", None)
        t["fail_notice_at"] = _now_iso()
        t["fail_notice_error"] = str(error)[:500]
        if issue_id:
            t["fail_notice_issue"] = int(issue_id)
        _save_task(idx, task_id)


def _notify_piece_failed_async(idx: TaskIndex, task_id: str, *, resend: bool = False) -> bool:
    """비치명 래퍼 — 통보 준비 단계의 예외도 실패 전이를 깨지 않는다(`#780`)."""
    try:
        return _notify_piece_failed(idx, task_id, resend=resend)
    except Exception as e:                                   # noqa: BLE001
        try:
            _tq_log(f"[piece-fail] task={task_id} 즉시 통보 준비 예외: {e}", idx.root)
        except Exception:                                    # noqa: BLE001
            pass
        return False


def _notify_piece_failed(idx: TaskIndex, task_id: str, *, resend: bool = False) -> bool:
    """조각 하나가 terminal `failed` 가 된 **그 순간** 통보한다 (`#780`, 사용자 설계
    「즉시 통보, 나머지 계속」). 돌려주는 값은 *"통보를 걸었다"* 이다.

    실측(`#777`): 조각 하나가 03:41 에 층2 → wcommit BLOCKED 로 종결됐는데 다른 조각이
    03:48 까지 돌았고, 라운드 공지는 **전부 종결된 뒤에만** 나가므로 7분간 아무도 몰랐다.

    - 저널 한 줄은 **동기**로 찍는다 — Redmine 이 죽어도 사건은 남는다.
    - 노트는 등재 때 만든 그 work 이슈(`redmine_issue_id`)에만 붙인다. 이슈를 새로 만들지
      않는다(없으면 사유를 기록하고 끝).
    - 다른 조각을 멈추거나 취소하지 않는다.
    - 같은 조각에 두 번 보내지 않는다 — `fail_notice_at` 이 있으면 건너뛴다(재검증 뒤
      다시 실패해도 같다). 전송 실패도 기록이 남으므로 재전송하지 않는다.
    - **마지막 비종결 조각이면 건너뛴다** — 같은 순간 라운드 공지가 같은 실패 사유를 싣고
      나가므로 즉시 노트는 중복이다.
    🔴 [중요] 본문은 **사실만** 쓴다 — 자동 경로로 LLM 세션에 닿는 명령형은 주입으로
    거부된다(리포트 60).
    """
    with idx.lock:
        t = idx.tasks.get(task_id)
        if not t or t.get("status") != "failed":
            return False
        from ..work import workmodel as WM
        if WM.stored_kind(t.get("fail_detail") or "") == WM.SKELETON:
            # 골조 실패는 기록만 남기고, 다른 조각을 소진한 뒤 Work가 종합 고지한다.
            return False
        if t.get("infra_undecided"):
            # 🔴 `#821` (사용자 결정 2026-10-13) — 인프라 판단 불가 조각은 즉시 통보하지 않는다.
            #    라운드가 전부 종결된 뒤 라운드 공지의 자기 절에만 실린다.
            _tq_log(f"[piece-fail] {t.get('work_id')} task={task_id} 즉시 노트 생략 — "
                    f"인프라 판단 불가(#821), 라운드 공지에 싣는다", idx.root)
            return False
        # `#969` ⑤ — 기동 복구(`resend=True`)는 디스크에 남은 대기 표시를 **지우지 않고** 다시 건다.
        #    종전에는 복구가 표시를 먼저 지우고 저장한 뒤 여기를 불러, 그 사이 죽으면 표시도 보낸 기록도
        #    없는 조각이 남았다(재현 2026-11-15). 보낸 기록(`fail_notice_at`)이 있으면 언제나 건너뛴다.
        if t.get("fail_notice_at") or (t.get("fail_notice_pending") and not resend):
            return False
        work_id = t.get("work_id")
        wmeta = idx.works.get(work_id) if work_id else None
        if not wmeta:
            return False
        round_no = int(wmeta.get("round", 1) or 1)
        # 라운드 공지와 같은 규칙 — 이번 라운드 조각만 센다(지난 라운드 잔여는 무관).
        siblings = [o for k, o in idx.tasks.items()
                    if o.get("work_id") == work_id and k != task_id]
        if any(int(o.get("round") or 0) > 0 for o in siblings + [t]):
            siblings = [o for o in siblings if int(o.get("round") or 0) in (0, round_no)]
        running = [o for o in siblings if o.get("status") not in _TERMINAL]
        target_file = t.get("target_file") or "?"
        reason = str(t.get("fail_reason") or "")
        detail = str(t.get("fail_detail") or t.get("verdict_feedback") or "")
        why = (f"{reason}: {detail}" if reason and detail else (reason or detail or "(사유 없음)"))
        why = " ".join(why.split())[:200]
        _tq_log(f"[piece-fail] {work_id} task={task_id} file={target_file} "
                f"round={round_no} 진행 중 조각={len(running)} 사유={why}", idx.root)
        if not running:
            _tq_log(f"[piece-fail] {work_id} task={task_id} 즉시 노트 생략 — 마지막 비종결 "
                    f"조각이라 라운드 공지가 같은 사유를 싣는다", idx.root)
            return False
        t["fail_notice_pending"] = True
        # 🔴 `#902` — 표시를 **보내기 전에 디스크에** 남긴다(#891 의 `notice_pending` 과 같은 순서).
        #    종전엔 메모리에만 세워, 노트 스레드가 큐와 함께 죽으면 흔적 없이 조기 경보가
        #    사라졌다(드라이런 재현 2026-11-07). 기동 복구 `recover_piece_fail_notices` 가 읽는다.
        _save_task(idx, task_id)
        issue_id = wmeta.get("redmine_issue_id")
        work_project = wmeta.get("project") or ""
        running_files = sorted({o.get("target_file") or o.get("task_id", "?") for o in running})
        note = "\n".join([
            f"조각 실패 — 라운드 {round_no} 진행 중",
            "",
            f"- work_id: {work_id}",
            f"- 실패 조각: {task_id} ({target_file})",
            f"- 사유: {why}",
            "- 이 조각은 terminal failed 이며 큐가 재시도하지 않는다.",
            f"- 나머지 조각 {len(running)}건은 계속 진행 중이다: {', '.join(running_files)}",
            "- 라운드 공지는 이번 라운드의 조각이 전부 종결되면 이 이슈에 노트로 붙는다.",
        ])

    def _job():
        try:
            if not issue_id:
                _record_piece_fail_notice(idx, task_id, error="등재 이슈 없음 (redmine_issue_id)")
                _tq_log(f"[piece-fail] {work_id} task={task_id} 노트 스킵 — 등재 이슈 없음",
                        idx.root)
                return
            rm_cfg = _read_redmine_config(idx.root, work_project)
            missing = [n for n, v in (("url", rm_cfg.get("url")),
                                      ("api_key", rm_cfg.get("api_key"))) if not v]
            if missing:
                _record_piece_fail_notice(idx, task_id, issue_id=issue_id,
                                          error="Redmine 통보 설정 누락: " + ", ".join(missing))
                _tq_log(f"[piece-fail] {work_id} task={task_id} 노트 스킵 — 없는 것: "
                        f"{', '.join(missing)}", idx.root)
                return
            if _redmine_add_note(rm_cfg, int(issue_id), note):
                _record_piece_fail_notice(idx, task_id, issue_id=issue_id)
                _tq_log(f"[piece-fail] {work_id} task={task_id} 즉시 노트 → #{issue_id}",
                        idx.root)
            else:
                _record_piece_fail_notice(idx, task_id, issue_id=issue_id,
                                          error=f"Redmine 노트 실패 #{issue_id}")
                _tq_log(f"[piece-fail] {work_id} task={task_id} 노트 실패 — #{issue_id}",
                        idx.root)
        except Exception as e:                               # noqa: BLE001
            _record_piece_fail_notice(idx, task_id, issue_id=issue_id,
                                      error=f"즉시 통보 예외: {type(e).__name__}: {e}")
            _tq_log(f"[piece-fail] {work_id} task={task_id} 예외: {e}", idx.root)

    _spawn_redmine_job(idx.root, _job)
    return True


def recover_piece_fail_notices(idx: TaskIndex) -> dict:
    """`#902` — 큐 기동 1회: 보내기 전에 끝난 조각 즉시 통보(#780)를 처리한다.

    대상은 `fail_notice_pending` 이 디스크에 남고 `fail_notice_at` 이 없는 조각이다(스레드가
    큐와 함께 죽었다). [중요] 전송 **실패**는 `fail_notice_at` 이 남으므로 대상이 아니다 —
    「전송 실패는 재전송하지 않는다」(#780)는 그대로다.

        라운드가 아직 돈다(work in_progress · 이번 라운드 조각)  → 표시를 풀고 즉시 통보를 다시 건다
        라운드가 끝났거나 지난 라운드다                         → 보내지 않는다. 라운드 공지가 같은
                                                                  사유를 실었다 — 생략 사유를 기록한다

    호출자는 `recover_stuck_works` 이고, 라운드 전이(`_flip_if_all_terminal`)를 **먼저** 마친 뒤
    부른다 — 그래야 「끝났나」 판정이 기동 시점의 사실과 맞는다. 반환 `{"resend": [...], "skip": [...]}`.
    """
    resend: list[str] = []
    skip: list[tuple[str, str]] = []
    with idx.lock:
        for tid, t in list(idx.tasks.items()):
            if not t.get("fail_notice_pending") or t.get("fail_notice_at"):
                continue
            wid = t.get("work_id")
            wmeta = idx.works.get(wid) if wid else None
            cur = int((wmeta or {}).get("round", 1) or 1)
            t_round = int(t.get("round") or 0)
            if not wmeta:
                skip.append((tid, "work 없음"))
            elif wmeta.get("merge_status") != "in_progress":
                skip.append((tid, f"라운드 종결({wmeta.get('merge_status')}) — 라운드 공지가 사유를 실었다"))
            elif t_round and t_round != cur:
                skip.append((tid, f"지난 라운드(r{t_round} < r{cur})"))
            else:
                resend.append(tid)                    # `#969` ⑤ 표시는 그대로 둔다 — 통보가 지운다
    for tid, why in skip:
        _record_piece_fail_notice(idx, tid, error=f"기동 복구 생략(#902): {why}")
        _tq_log(f"[boot-renotice-piece] task={tid} 즉시 노트 생략 — {why}", idx.root)
    refused = []
    for tid in resend:
        started = _notify_piece_failed_async(idx, tid, resend=True)
        _tq_log(f"[boot-renotice-piece] task={tid} 즉시 노트 다시 건다 — "
                f"{'시작' if started else '생략(통보 판정이 거절, 위 [piece-fail] 줄 참조)'}", idx.root)
        if not started:
            refused.append(tid)
            with idx.lock:
                t = idx.tasks.get(tid) or {}
                sent = t.get("fail_notice_at")
            if not sent:
                _record_piece_fail_notice(idx, tid, error="기동 복구 생략(#902): 통보 판정이 거절")
    # `#969` ⑤ (R262-3) — 거절된 건은 재전송이 아니라 생략이다(요약·반환이 실제와 맞게)
    resend = [tid for tid in resend if tid not in refused]
    skip += [(tid, "통보 판정이 거절") for tid in refused]
    if resend or skip:
        _tq_log(f"[boot-renotice-piece] 조각 즉시 통보 표시 {len(resend) + len(skip)}건 — "
                f"재전송 {len(resend)} · 생략 {len(skip)} (#902)", idx.root)
    return {"resend": resend, "skip": [tid for tid, _ in skip]}


# [중요] **여기 있던 `_run_integration_build` 와 `_do_auto_cleanup` 을 지웠다**
# (사용자 확정 2026-09-03, 반복 지시: *"통합자 필요 없다"*).
#
# 원전은 인프라 PC 의 큐 루트가 **git 저장소**이고 거기서 `master_orchestrator.exe` 로 통합
# 빌드까지 돌리는 배포였다. 우리 큐 루트(`/home/sim/ax-state`)는 git 저장소가 아니라서
# `_do_auto_cleanup` 은 초입에서 *"git repo 없음"* 으로 반환했고 — **완료 공지가 그 함수
# 안에 들어 있었기 때문에 공지도 같이 죽었다**(실측 2026-09-03 22:38:59).
#
# 게다가 그 함수의 ⑶단계가 통합 빌드 게이트였다. 정본 ⑺ 은 *"서브 브랜치를 딴 것은 `.33`
# 메인 작업 컴퓨터에서 머지한다"* 이므로 마스터에 그 자리는 없다.
#
# 남긴 것은 **공지 하나**다 — 조각이 전부 terminal 이면 `.33` 에 알린다. 그게 마스터의 끝이다.

def _history_paths(idx: TaskIndex, work: dict):
    """rejected 기록이 갈 트윈. 🔴 **라이브 큐 루트에서만** 실트윈을 푼다 — 임시 루트의 테스트가
    등록된 프로젝트의 `history/` 에 쓰지 않게(`is_live_queue_root` 의 세 번째 자리). 아니면 `None`."""
    if not is_live_queue_root(idx.root):
        return None
    from ..context_search.paths import resolve
    return resolve((work or {}).get("project") or "")


def mark_history_recorded(idx: TaskIndex, work_id: str, round_no: int) -> None:
    """이 라운드의 종결 기록을 남겼다는 표시 — 같은 라운드에 두 번 쓰지 않게 한다 (`#943`)."""
    with idx.lock:
        work = idx.works.get(work_id)
        if not work:
            return
        work["history_round"] = int(round_no)
        _save_work(idx, work_id)


def _record_rejected_history(idx: TaskIndex, work_id: str) -> str:
    """큐가 **스스로** 라운드를 `rejected` 로 끝냈을 때의 히스토리 기록 (`#943`).

    종결 기록(`history_gen.record_work_terminal`)의 호출부는 PATCH 훅 하나였는데, 조각 실패로 큐가
    뒤집는 전이(`_flip_if_all_terminal` — post-fail·post-verify·post-cancel·boot-recover)는 그
    라우트를 지나지 않아 기록이 한 건도 없었다(실측 2026-11-14: rejected work 8 · 기록 0).
    네 경로가 모두 지나는 `_auto_cleanup_work_async` 에서 부른다.

    사용자 결정 2026-11-14: `rejected` 만(취소는 안 적는다) · 재작업으로 다시 열려도 라운드별로
    남긴다 · 과거 work 소급 없음. 같은 라운드의 중복(기동 복구의 재공지)은 `history_round` 가 막는다.
    [중요] fail-soft — 기록이 죽어도 공지는 간다. 조용히 넘기지 않고 로그로 말한다.
    반환: 쓴 경로(안 썼으면 빈 문자열).
    """
    try:
        with idx.lock:
            work = idx.works.get(work_id)
            if not work or work.get("merge_status") != "rejected":
                return ""
            round_no = int(work.get("round") or 1)
            if int(work.get("history_round") or 0) == round_no:
                _tq_log(f"[history] {work_id} 라운드 {round_no} rejected 기록은 이미 있다 — 생략",
                        idx.root)
                return ""
            snapshot = dict(work)
            tasks = [dict(t) for t in idx.tasks.values() if t.get("work_id") == work_id
                     and int(t.get("round") or 0) in (0, round_no)]
        failures = []
        for t in tasks:
            if t.get("status") != "failed":
                continue
            why = (t.get("fail_detail") or t.get("last_feedback") or
                   t.get("verdict_feedback") or t.get("fail_reason") or "")
            if t.get("infra_undecided"):
                why = f"(인프라 판단 불가 #821) {why}".strip()
            failures.append((t.get("target_file") or t.get("task_id") or "?", str(why)[:200]))
        paths = _history_paths(idx, snapshot)
        if paths is None:
            _tq_log(f"[history] {work_id} 라운드 {round_no} rejected 기록 생략 — 라이브 큐 루트가 아니다",
                    idx.root)
            return ""
        from ..context_synth import history_gen as HG
        stored = HG.record_work_terminal(paths, snapshot, tasks, "rejected",
                                         round_no=round_no, failures=failures)
        mark_history_recorded(idx, work_id, round_no)
        _tq_log(f"[history] {work_id} 라운드 {round_no} rejected(큐 내부 종결) → {stored} "
                f"(조각 {len(tasks)} · 실패 {len(failures)})", idx.root)
        return stored
    except Exception as e:                                   # noqa: BLE001
        _tq_log(f"[history] [주의] {work_id} rejected 기록 실패: {e}", idx.root)
        return ""


def _auto_cleanup_work_async(idx: TaskIndex, work_id: str):
    """조각이 전부 끝났다 — **요청자(`.33`)에 완료를 공지한다.** 그리고 라운드가 `rejected` 면
    그 사실을 히스토리에 한 번 적는다(`#943`).

    [중요] 이름은 호출부(`logic_lifecycle`·`logic`) 계약을 지키려고 남겼다. 하는 일은
    **공지 하나**다: git 도 안 만지고 빌드도 안 한다. 통합은 `.33` 이 `ax-review` 로 한다.
    """
    _record_rejected_history(idx, work_id)       # `#943` — rejected 일 때만 쓴다 · fail-soft
    _tq_log(f"[notify] {work_id} 조각 전부 종결 — 요청자에 완료 공지", idx.root)
    _try_create_review_issue_async(idx, work_id)
    # [중요] **요청자에게 미는 채널을 여기서 만들지 않는다** (사용자 2026-09-05: *"훅이
    #    있다는거야? 그거써"*). `.33` 은 `SessionStart` 와 **`UserPromptSubmit`(매 턴)** 에
    #    `pending_works.py` 훅이 등록돼 있고(실측: 그 기계 `settings.json`), 열린 work 이
    #    있으면 그 턴에 「라운드 종결 대기」를 세션에 주입한다.
    #    [주의] 내가 `msg.exe` → 윈도우 토스트를 배선했다가 둘 다 물렸다 — *"에러창처럼
    #    띄우는 사람이 어디있어"* · *"그런거 안쓰는데"*. **있는 것을 쓴다.**
