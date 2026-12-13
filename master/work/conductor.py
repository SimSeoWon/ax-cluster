"""마스터 담당 기록과 워커 모드 조회. 담당 기록은 프로세스 생존 판정이나 잠금이 아니다."""
from __future__ import annotations
import json
import csv
import ntpath
import os
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from . import mode

STATE = Path.home() / ".cache/ax-dispatch/conductor.json"


def _windows_codex_registration(facts, project, read, run_shell):
    """실제 `/IT LIMITED` 런처 등록을 읽는다. Codex 실행 성공 검사는 별도다."""
    from client.init import residency as R

    name = R.conductor_task_name(project)
    # 프로젝트 이름이 SSH cmd.exe 명령으로 해석되는 것을 허용하지 않는다.
    if any(c in name for c in '\"&|<>^%\r\n'):
        return ["예약 작업 이름에 허용되지 않은 문자가 있다"]
    rc, out = run_shell(facts.host, facts.user,
                        f'schtasks /query /tn "{name}" /xml', timeout=30)
    if rc != 0:
        return ["Codex 예약 런처 조회 실패: " + ((out or f"exit {rc}")[-240:])]
    try:
        xml = ET.fromstring((out or "").lstrip('\ufeff').strip())
    except ET.ParseError:
        return ["Codex 예약 런처 XML 형식 오류"]
    if xml.tag.split('}')[-1] != 'Task':
        return ["Codex 예약 런처 XML에 Task가 없다"]
    principals = xml.findall('./{*}Principals/{*}Principal')
    actions = xml.findall('./{*}Actions/*')
    if len(principals) != 1 or len(actions) != 1 or actions[0].tag.split('}')[-1] != 'Exec':
        return ["Codex 예약 런처 principal/Exec 구성이 계약과 다르다"]
    principal, action = principals[0], actions[0]
    def value(element, field):
        return (element.findtext('{*}' + field) or '').strip()
    problems = []
    if value(principal, 'LogonType') != 'InteractiveToken':
        problems.append("Codex 예약 런처가 로그인 사용자 세션 전용(InteractiveToken)이 아니다")
    # Task Scheduler는 기본 LeastPrivilege/Enabled=true 요소를 XML에서 생략한다.
    if (value(principal, 'RunLevel') or 'LeastPrivilege') != 'LeastPrivilege':
        problems.append("Codex 예약 런처가 LIMITED(LeastPrivilege)가 아니다")
    context = xml.find('./{*}Actions').get('Context', '')
    if context and context != principal.get('id', ''):
        problems.append("Codex 예약 런처 Actions 실행 주체가 Principal과 다르다")
    enabled = (xml.findtext('./{*}Settings/{*}Enabled') or 'true').strip().lower()
    if enabled != 'true':
        problems.append("Codex 예약 런처가 비활성화됐다")
    # UserId는 SID 또는 DOMAIN\\user다. SSH 계정의 실제 SID와 함께 대조한다.
    rc, identity = run_shell(facts.host, facts.user, 'whoami /user /fo csv /nh', timeout=30)
    try:
        rows = list(csv.reader((identity or '').strip().splitlines(), strict=True))
        account, sid = rows[0] if rc == 0 and len(rows) == 1 else ('', '')
    except (ValueError, csv.Error):
        account, sid = '', ''
    account, sid = account.strip(), sid.strip()
    expected_user = facts.user.casefold()
    account_ok = (account.casefold() == expected_user if '\\' in facts.user else
                  account.rsplit('\\', 1)[-1].casefold() == expected_user)
    registered_user = value(principal, 'UserId').casefold()
    allowed_users = {account.casefold(), sid.casefold(), account.rsplit('\\', 1)[-1].casefold()}
    if not account or not sid.startswith('S-1-') or not account_ok or registered_user not in allowed_users:
        problems.append("Codex 예약 런처 실행 계정이 SSH 워커 계정과 일치하지 않는다")
    command = value(action, 'Command').strip('"')
    if (not ntpath.isabs(command) or not ntpath.splitdrive(command)[0] or
            ntpath.basename(command).casefold() not in ('pythonw.exe', 'python.exe')):
        problems.append("Codex 예약 런처 실행 파일이 절대경로 Python 인터프리터가 아니다")
    script = ntpath.join(facts.path, R.CONDUCTOR_REL.replace('/', '\\'))
    arguments = value(action, 'Arguments')
    if arguments.startswith('"') and arguments.endswith('"'):
        arguments = arguments[1:-1]
    if ntpath.normcase(ntpath.normpath(arguments)) != ntpath.normcase(ntpath.normpath(script)):
        problems.append("Codex 예약 런처 실행 경로가 프로젝트 배달물과 다르다")
    if not (read(facts, script) or '').strip():
        problems.append(f"Codex 예약 런처 파일을 읽지 못했다: {script}")
    return problems


def worker_mode_readiness(selected, project="", *, registry=None, prober=None,
                          reader=None, shell_probe=None, writer=None, auth_checker=None):
    """선택한 지휘자의 배달물과 실제 파견 경로 등록을 호스트별로 확인한다.

    파일 존재만으로 통과시키지 않는다. 2026-09-11 `.2`에는 `ax-work`가 있었지만
    Codex command runner가 Session 0에서 죽어 읽지 못했다(`#401`).
    """
    selected = mode._check(selected)
    if selected == "lane":
        return {"ok": True, "mode": selected, "project": project or "", "hosts": []}

    from ..client import bundle, spec
    from ..projects.config import Registry

    reg = registry or Registry.load()
    target = project or reg.active
    if not target:
        return {"ok": False, "mode": selected, "project": "",
                "reason": "active 프로젝트가 없어 지휘자 준비 상태를 잴 수 없다", "hosts": []}
    probe = prober or bundle.probe
    read = reader or bundle._remote_read
    run_shell = shell_probe or bundle._ssh
    rows = []
    for host, user, path, driven, role, dispatch in bundle.workshops(target):
        if driven != "ssh" or role != "worker" or dispatch == "never":
            continue
        facts = probe(host, user, path, driven, role, dispatch)
        problems = []
        version = facts.claude if selected == "claude" else facts.codex
        if not version:
            problems.append(f"{selected} 실행 파일/버전을 확인하지 못했다")
        skill = ((ntpath.join(facts.path, spec.project_skill_rel('ax-work').replace('/', '\\'))
                  if facts.windows else f"{facts.path}/{spec.project_skill_rel('ax-work')}")
                 if selected == "codex" else
                 f"{facts.home}\\.claude\\skills\\ax-work\\SKILL.md" if facts.windows else
                 f"{facts.home}/.{selected}/skills/ax-work/SKILL.md")
        if not (read(facts, skill) or "").strip():
            problems.append(f"필수 스킬을 읽지 못했다: {skill}")
        if selected in ("codex", "claude") and facts.windows and not problems:
            # SSH Session 0에서 Codex를 실행하면 실제 /IT 파견과 다른 경로를 잰다.
            # 조회만 한다. 셸 읽기·apply_patch·결과 회수는 실제 런처에서 별도 검증한다.
            # `#832` — Windows claude 도 같은 세션 1 런처로 파견되므로 같은 등록을 요구한다.
            problems.extend(_windows_codex_registration(facts, target, read, run_shell))
        auth = None
        if selected == "claude" and not problems:
            from .conductor_auth import check_claude_auth
            auth = (auth_checker or check_claude_auth)(
                facts, reader=read, writer=writer, shell_probe=run_shell)
            if not auth["ok"]:
                problems.append(auth["reason"])
        rows.append({"host": host, "ok": not problems, "version": version,
                     "problems": problems, **({"auth": auth} if auth is not None else {})})
    if not rows:
        return {"ok": False, "mode": selected, "project": target,
                "reason": "검사할 SSH 워커가 없다", "hosts": []}
    bad = [r for r in rows if not r["ok"]]
    return {"ok": not bad, "mode": selected, "project": target, "hosts": rows,
            **({"note": "배달물·예약 런처 등록 검사다. 로그인 상태와 실제 Codex 셸 읽기·"
                        "apply_patch·결과 회수 성공은 별도 실행 검증이 필요하다"}
               if selected == "codex" else {}),
            **({"reason": "준비되지 않은 워커: " + ", ".join(r["host"] for r in bad)
                + " — 배달물 누락은 `python -m master.client deliver <프로젝트>`, "
                  "실행 probe 실패는 해당 지휘자 런타임을 복구한 뒤 다시 검사할 것"}
               if bad else {})}

def master_record():
    try:
        data = json.loads(STATE.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("담당 기록 형식 오류")
        agent = data.get("agent")
        if agent in ("agy", "antigravity"):
            return {"agent": "unknown", "retired_agent": agent,
                    "note": "Antigravity 마스터 지휘는 폐기됐다(#829). 기존 기록은 보존하며 새 담당 인수가 필요하다"}
        if agent not in ("claude", "codex"):
            raise ValueError("담당 기록 형식 오류")
        return data
    except FileNotFoundError:
        return {"agent": "unknown", "note": "담당 기록 없음"}
    except (OSError, ValueError) as exc:
        return {"agent": "unknown", "note": str(exc)}

def record_master(agent, why, by=""):
    if agent not in ("claude", "codex"):
        raise ValueError("마스터 담당은 claude 또는 codex만 허용한다(#829). Argon은 서브에이전트 전용이다")
    if not isinstance(why, str) or not why.strip():
        raise ValueError("담당 기록 사유가 필요하다")
    if not isinstance(by, str):
        raise ValueError("기록자는 문자열이어야 한다")
    data = {"agent": agent, "why": why.strip(), "by": by.strip(),
            "at": datetime.now().astimezone().isoformat(timespec="seconds")}
    STATE.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".conductor-", dir=STATE.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(data, out, ensure_ascii=False)
            out.write("\n")
        os.replace(name, STATE)
    finally:
        if os.path.exists(name):
            os.unlink(name)
    return {"ok": True, "master": data}

HANDOFF_PATH = "docs/orchestrator-handoff.md"
ISSUE_READ_FAILED = "활성 일감 잠금·인계서 이력을 읽지 못했다 — 마스터 로그·잠금 장부를 직접 본다"


def _handoff_commits(repo, start_rev, branch, run=None):
    """`start_rev..branch` 중 인계서를 바꾼 커밋 `[{sha, subject}]` (최신 먼저)."""
    import subprocess
    run = run or (lambda argv: subprocess.run(argv, capture_output=True, text=True, timeout=20))
    r = run(["git", "-C", str(repo), "log", "--format=%H%x09%s", f"{start_rev}..{branch}", "--", HANDOFF_PATH])
    if r.returncode != 0:
        raise OSError(f"git log rc={r.returncode}: {(r.stderr or '').strip()[:200]}")
    rows = [line.split("\t", 1) for line in (r.stdout or "").splitlines() if line.strip()]
    return [{"sha": sha[:12], "subject": subject} for sha, subject in rows]


def verify_holds(root) -> list[dict]:
    """`#1195` — 실측 점유 일감 `[{"issue_id", "since", "items": [{"id", "item", "when"}]}]`(번호순).

    세션 시작 보고 제안 ①의 재료다 — 이 일감의 실측이 끝나기 전에는 다른 일감 시작이 거절된다.
    """
    from .. import issue_lock
    out = []
    for n, rec in sorted(issue_lock.verifying(root).items()):
        items = [{k: i[k] for k in ("id", "item", "when", "from_issue") if k in i} for i in rec.get("items", [])]
        out.append({"issue_id": n, "since": rec.get("since", ""), "items": items})
    return out


def issue_handoff(*, lock_root=None, workspace=None, run=None):
    """활성 일감의 인계 위치 (`#1055`) — 일감 도중 인계서가 작업 브랜치에만 커밋된 경우를 알린다.

    잠금이 없으면 `{"active": None, "verify": [...]}`. 있으면 일감·브랜치·시작 리비전·worktree 와
    `handoff_commits`(start_rev..branch 중 `docs/orchestrator-handoff.md` 변경 커밋) · `newer_handoff`.
    [주의] 읽기 실패는 이 조회를 죽이지 않는다 — `error` 에 **고정 문구**만(경로·예외 문자열 없음).
    주입점: lock_root(잠금 장부 위치) · workspace(`() -> (repo, worktree_root|None, why)`) · run(git).
    """
    import sys
    try:
        from .. import issue_lock
        root = lock_root if lock_root is not None else issue_lock.default_root()
        verify = verify_holds(root)
        cur = issue_lock.current(root)
        if not cur:
            return {"active": None, "verify": verify}
        if workspace is None:
            from .. import issue_flow
            workspace = issue_flow._workspace
            repo, wt_root, _why = workspace(None, None)
        else:
            repo, wt_root, _why = workspace()
        n = int(cur["issue_id"])
        branch = str(cur.get("branch") or f"issue/{n}")
        start_rev = str(cur.get("start_rev") or "")
        worktree = str(Path(wt_root) / str(n)) if wt_root else None
        if worktree and not Path(worktree).is_dir():
            worktree = None
        commits = _handoff_commits(repo, start_rev, branch, run=run) if start_rev else []
        return {"active": n, "branch": branch, "start_rev": start_rev[:12], "worktree": worktree,
                "handoff_path": HANDOFF_PATH, "handoff_commits": commits, "newer_handoff": bool(commits),
                "verify": verify}
    except Exception as exc:                                  # noqa: BLE001 — 조회 표면은 살아 있어야 한다
        print(f"[conductor] 활성 일감 인계 조회 실패 — {type(exc).__name__}: {exc}", file=sys.stderr)
        return {"error": ISSUE_READ_FAILED}


CLIENT_TAG_FIX = ("AX_PROJECTS_ROOT=/home/sim/ax-cluster .venv/bin/python -m master.client master-local --apply"
                  " → --check (운영 저장소에서 · 사용자 승인 뒤)")


def client_tag(*, mounted=None, config=None):
    """마운트와 마스터 로컬 ax-client 태그 대조 (`#1197`) — 읽기 전용, 쓰지 않는다.

    `mounted` 는 마운트를 돌려주는 호출 가능한 값(기본 `master_local.mounted_project`), `config` 는 로컬
    `.ax/config.json` 경로(기본 `Paths.default().root`). 읽기 실패는 `error` 로 싣고 일치·불일치를 단정하지 않는다
    — 문구에 절대 경로를 싣지 않는다.
    """
    out = {"mount": None, "local": None, "match": None, "fix": CLIENT_TAG_FIX}
    try:
        from master.client import master_local as ml
        mount = ((mounted or ml.mounted_project)() or "").strip()
        if not mount:
            out["error"] = "마운트(projects.yaml active)가 비어 있다"
            return out
        out["mount"] = mount
        path = Path(config) if config is not None else ml.Paths.default().root / ".ax" / "config.json"
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            out["error"] = "마스터 로컬 ax-client 설정(.ax/config.json)이 없다"
            return out
        data = json.loads(text or "{}")
        local = (data.get("project") if isinstance(data, dict) else None) or ""
        if not str(local).strip():
            out["error"] = "마스터 로컬 ax-client 설정에 project 가 없다"
            return out
        out["local"] = str(local).strip()
        out["match"] = out["local"] == mount
    except Exception as exc:                                  # noqa: BLE001 — 조회 표면은 살아 있어야 한다
        print(f"[conductor] 클라이언트 태그 조회 실패 — {type(exc).__name__}: {exc}", file=sys.stderr)
        out["error"] = f"클라이언트 태그 조회 실패 ({type(exc).__name__})"
        return out
    if not out["match"]:
        print(f"[conductor] 클라이언트 태그 불일치 — 마운트 {out['mount']} · 로컬 {out['local']}", file=sys.stderr)
    return out


def snapshot(*, issue=None, leftovers=False, client_tag_check=False):
    """지휘 상태. `leftovers`(`#1193`)는 세션 시작 입구만 켠다 — 웹·ax-mode·set_worker 는 기본값.

    True 면 `leftovers.collect()`(워커 SSH 포함 수 초) · 호출 가능한 값이면 그 결과(검사 주입점).
    `client_tag_check`(`#1197`)도 세션 시작 입구만 켠다 — True 면 `client_tag()`, 호출 가능한 값이면 그 결과.
    """
    selected, source = mode.current()
    out = {"ok": True, "master": master_record(),
           "worker": {"mode": selected, "source": source, "state": mode.read_state()},
           "issue": issue() if issue is not None else issue_handoff(),
           "note": "마스터는 마지막 담당 기록이며 실행 중임을 보증하지 않는다"}
    if callable(leftovers):
        out["leftovers"] = leftovers()
    elif leftovers:
        from . import leftovers as leftovers_mod
        out["leftovers"] = leftovers_mod.collect()
    if callable(client_tag_check):
        out["client_tag"] = client_tag_check()
    elif client_tag_check:
        out["client_tag"] = client_tag()
    return out

# [DOC] #392 ② (사용자 결정 2026-10-05 · 2026-10-11 A안) — **이 work 만** 지휘자를 바꾼다.
#       전역 `set_worker` 와 같은 검사(문자열 · 사유 필수 · 준비 검사)를 거치고, 추가로:
#         ① 파견이 도는 중이면 거절 — `autodispatch.dispatch_locked(work_id)` 가 True
#         ② 큐 PATCH `/api/v1/works/<id>` 에 `{"project": <work 의 project>, "worker_mode": 새 값}`
#            을 보내고, 응답이 ok:false 면 그 reason/error 로 거절(ValueError)
#       적용 시점은 **다음 파견부터**다 — 도는 파견에 소급하지 않는다(#389).
#       거절은 전부 ValueError(사유 문장). 성공하면 한 줄을 로그로 남긴다(stderr, `[work-mode]` 머리):
#         `[work-mode] <work_id> <이전>→<새> · by=<by> · why=<why> · 다음 파견부터 적용`
#       반환: {"ok": True, "work_id", "previous", "mode", "applies": "next_dispatch", "readiness"}
#       주입점: api(기본 `runner._api`) · readiness(기본 `worker_mode_readiness(selected, project)`) ·
#       locked(기본 `autodispatch.dispatch_locked`) — 테스트가 실 큐·실 잠금·SSH 를 안 두드리게.
def set_work_worker_mode(work_id, selected, why, by="", *, api=None, readiness=None,
                         locked=None):
    import sys
    from . import autodispatch, runner

    if not all(isinstance(value, str) for value in (work_id, selected, by)):
        raise ValueError("work_id·모드·기록자는 문자열이어야 한다")
    work_id = work_id.strip()
    if not work_id:
        raise ValueError("work_id가 필요하다")
    if not isinstance(why, str) or not why.strip():
        raise ValueError("워커 모드 변경 사유가 필요하다")
    selected = mode._check(selected)
    if (locked or autodispatch.dispatch_locked)(work_id):
        raise ValueError("파견이 도는 중이라 바꾸지 않는다 — 다음 파견 전에 다시 시도할 것")
    call = api or runner._api
    path = f"/api/v1/works/{work_id}"
    response = call("GET", path)
    work = response.get("work") if isinstance(response, dict) else None
    if not isinstance(work, dict) or not work:
        raise ValueError("work가 없다")
    previous, project = work.get("worker_mode", ""), work.get("project", "")
    ready = readiness if readiness is not None else worker_mode_readiness(selected, project)
    if not ready.get("ok"):
        raise ValueError("지휘자 모드를 바꾸지 않았다 — " + ready.get("reason", "준비 검사 실패"))
    response = call("PATCH", path, {"project": project, "worker_mode": selected})
    if not isinstance(response, dict) or not response.get("ok"):
        reason = (response.get("reason") or response.get("error")) if isinstance(response, dict) else None
        raise ValueError(reason or "work 워커 모드 변경 실패")
    print(f"[work-mode] {work_id} {previous}→{selected} · by={by.strip()} · "
          f"why={why.strip()} · 다음 파견부터 적용", file=sys.stderr, flush=True)
    return {"ok": True, "work_id": work_id, "previous": previous, "mode": selected,
            "applies": "next_dispatch", "readiness": ready}


def set_worker(selected, why, by="", *, readiness=None):
    if not isinstance(selected, str) or not isinstance(by, str):
        raise ValueError("모드와 기록자는 문자열이어야 한다")
    if not isinstance(why, str) or not why.strip():
        raise ValueError("워커 모드 변경 사유가 필요하다")
    ready = readiness if readiness is not None else worker_mode_readiness(selected)
    if not ready.get("ok"):
        raise ValueError("지휘자 모드를 바꾸지 않았다 — " + ready.get("reason", "준비 검사 실패"))
    saved = mode.set_mode(selected, why=why, by=by)
    selected_now, source = mode.current()
    return {**snapshot(), "saved": saved, "readiness": ready,
            "mode": selected_now, "source": source, "describe": mode.describe()}
