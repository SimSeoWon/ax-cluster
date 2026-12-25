"""Redmine 이슈 **갱신** — 원전 `executor_helpers._redmine_update_issue` 이식 (중 2.1 `#135`).

[주의] **이슈 생성은 이미 있다** — `work/integrate.py` 의 `report_to_redmine`(소 2.3.3, 빌드 실패
등재). 이 모듈은 **기존 이슈에 코멘트·상태·완료율을 붙이는** 다른 능력이다. 둘을 합치지 않은
이유: 생성은 파이프라인(통합자)이 하고, 갱신은 검수 흐름(`work/review.py`)이 한다.

## [중요] 키는 이 저장소에도 `~/.config` 에도 없다

원전은 프로젝트 `config.json` 의 `redmine_api_key` 를 읽는다. 우리는 그러지 않는다 —
키는 **마스터의 컨테이너 DB** 에만 있다(`docs/10-references.md` §10.1). 그래서:

    ① `.33`(요청자)에는 키가 없다 → 검수 도구는 **본문만 만들고** 마스터를 거친다
       (사용자 결정 2026-08-16: *"마스터 경유 (토큰 인증)"*)
    ② [중요] **키 값을 로그·문서·커밋에 적지 않는다** — 이 모듈은 값을 절대 반환하지 않는다

## [중요] 조용한 실패를 만들지 않는다 — 원전과 다른 한 곳

원전은 실패 시 `False` 를 돌려준다(*"실패는 silent"*). 우리 σ 감사가 잡는 부류라
**사유 문자열**을 돌려준다 — `report_to_redmine` 이 이미 그 관례다. *"이슈 추적이 안 된 것"*
과 *"게이트가 통과한 것"* 은 다르고, 그 차이가 보이지 않으면 나중에 구분할 수 없다.

## [중요] 상태 이름은 환경마다 다르다 — 그래서 이름→id 를 **동적 조회**한다

원전이 그렇게 해 둔 이유가 우리에게 그대로 적용된다: 이 Redmine 은 **한국어**다
(신규·진행·해결·피드백·완료). [주의] 그리고 우리 규약에서 **닫힌 상태는 「완료」뿐이고 「해결」은
아직 열린 것**이다(`CLAUDE.md`). 원전도 finalize 에서 `Closed` 로 보내지 않는다 —
*"Closed 는 사람 결정"*. 두 규약이 같은 방향이므로 기본값을 **해결**로 둔다.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote, urlencode

DEFAULT_URL = "http://192.168.0.57:8080"

# [중요] **이 Redmine 의 실제 상태 목록** (실측 2026-08-16 — 추측하지 않았다):
#
#     신규(1) · 진행(2) · 해결(3) · 검토(5) · 완료(4 = is_closed)
#
# [주의] 처음에 반려 기본값을 「피드백」으로 적어 뒀다가 **실측에 반박당했다** — 그런 상태는
#    없다. 그대로 뒀으면 상태 변경이 **영원히 조용히 건너뛰어졌을** 것이다(코드가 사유는
#    남기지만, 아무도 안 읽는 사유는 없는 것과 같다).
STATUS_ON_FINALIZE = "완료"     # 🔴 마감은 닫는다 (사용자 2026-09-04: *"레드마인 닫고
#                              메인에 머지해야지"*). [주의] 종전 값은 「해결」이었고 근거가
#                              *"닫는 것은 사람"* 이었는데, 마감 호출 자체가 사람의 승인으로만
#                              도는 자리다 — 자동으로 닫히는 것이 아니다.
# [중요] **반려에 해당하는 상태가 우리 Redmine 에 없다.** 원전은 `Rejected` 를 쓰지만 그건 그쪽
#    환경의 상태다. 없는 것을 억지로 고르면(예: 「검토」) **상태가 거짓말을 한다** — 반려된
#    일감이 「검토 중」으로 보인다. 그래서 기본은 **상태를 안 바꾸고 코멘트만** 남긴다.
#    [주의] 상태를 새로 만들지 말 것 — 트래커·상태 구성은 게임 프로젝트와 공유한다.
STATUS_ON_REJECT = ""
HTTP_TIMEOUT = 30


def base_url() -> str:
    return (os.environ.get("AX_REDMINE_URL") or DEFAULT_URL).rstrip("/")


def public_json(path: str, *, timeout: float = HTTP_TIMEOUT, opener=None) -> dict:
    """Redmine 공개 API를 익명 GET으로 읽는다. 조회 실패는 호출자에게 전달한다."""
    open_url = opener if opener is not None else urllib.request.urlopen
    with open_url(f"{base_url()}{path}", timeout=timeout) as response:
        return json.load(response)


def public_issue(issue_id: int, *, timeout: float = HTTP_TIMEOUT) -> dict:
    """공개 일감 원본을 읽는다."""
    return public_json(f"/issues/{int(issue_id)}.json", timeout=timeout)["issue"]


def api_key(*, reader=None) -> str:
    """API 키. 환경변수 → 컨테이너 DB 순. [중요] **없으면 빈 문자열** (예외를 던지지 않는다).

    [주의] [중요] **이 값을 로그에 남기지 말 것.** 호출자는 있음/없음만 보고한다.
    `reader` 는 테스트 주입 자리다 — 실 컨테이너를 두드리지 않는다.
    """
    env = (os.environ.get("AX_REDMINE_API_KEY") or "").strip()
    if env:
        return env
    if reader is not None:
        return (reader() or "").strip()
    try:
        r = subprocess.run(
            ["docker", "exec", "redmine-db-1", "psql", "-U", "redmine", "-d", "redmine",
             "-tAc", "select value from tokens where action='api' limit 1"],
            capture_output=True, text=True, timeout=20)
        return (r.stdout or "").strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _request(method: str, url: str, key: str, payload=None, *, sender=None):
    if sender is not None:
        return sender(method, url, payload)
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    req.add_header("X-Redmine-API-Key", key)
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
        body = r.read().decode("utf-8", "replace").strip()
        return json.loads(body) if body else {}


def resolve_status_id(name: str, *, key: str = "", url: str = "", sender=None):
    """상태 **이름 → id**. 못 찾으면 `None`.

    [중요] id 를 코드에 박지 않는 이유(원전 주석): 환경마다 다르다. 우리는 거기에 하나 더 있다 —
    이 Redmine 의 상태 이름이 **한국어**라 원전 기본값(`Resolved`)이 애초에 안 맞는다.
    """
    entry = _status_entry(name, key=key, url=url, sender=sender)
    return entry.get("id") if entry else None


def _status_entry(name: str, *, key: str = "", url: str = "", sender=None):
    """상태 이름 → `issue_statuses` 항목(dict) 하나. 못 찾으면 `None` (`#883` T4 — `is_closed` 를 읽으려고)."""
    if not name:
        return None
    try:
        got = _request("GET", f"{url or base_url()}/issue_statuses.json", key, sender=sender)
    except Exception:                                        # noqa: BLE001
        return None
    for s in (got or {}).get("issue_statuses") or []:
        if str(s.get("name", "")).strip() == name.strip():
            return s
    return None


def resolve_tracker_id(name: str, *, key: str = "", url: str = "", sender=None):
    """트래커 **이름 → id** (resolve_status_id 와 같은 결 — id 를 코드에 박지 않는다)."""
    if not name:
        return None
    try:
        got = _request("GET", f"{url or base_url()}/trackers.json", key, sender=sender)
    except Exception:                                        # noqa: BLE001
        return None
    for t in (got or {}).get("trackers") or []:
        if str(t.get("name", "")).strip() == name.strip():
            return t.get("id")
    return None


def project_identifier(numeric_id, *, key: str = "", url: str = "", sender=None) -> str:
    """`#1095` 프로젝트 **숫자 id → 식별자**(예 3 → `ax-cluster`). 이슈 응답의 `project_id` 는 숫자다.

    못 찾거나 조회가 실패하면 빈 문자열 — 호출자가 사유를 찍고 멈춘다(추정 없음).
    """
    if isinstance(numeric_id, bool) or not isinstance(numeric_id, int) or numeric_id <= 0:
        return ""
    try:
        if not key and sender is None:
            key = api_key()
        got = _request("GET", f"{url or base_url()}/projects/{numeric_id}.json", key, sender=sender)
    except Exception:                                        # noqa: BLE001
        return ""
    project = (got or {}).get("project") or {}
    return str(project.get("identifier") or "").strip() if project.get("id") == numeric_id else ""


def resolve_priority_id(name: str, *, key: str = "", url: str = "", sender=None):
    """우선순위 **이름 → id** (enumerations API)."""
    if not name:
        return None
    try:
        got = _request("GET", f"{url or base_url()}/enumerations/issue_priorities.json",
                       key, sender=sender)
    except Exception:                                        # noqa: BLE001
        return None
    for p in (got or {}).get("issue_priorities") or []:
        if str(p.get("name", "")).strip() == name.strip():
            return p.get("id")
    return None


# [중요] **AX 인프라 이슈의 자리 — 전용 프로젝트 `ax-cluster`** (사용자 결정 2026-09-28,
#   `docs/10` §10.1). 종전 결정(2026-08-09 「게임 프로젝트와 분리하지 않는다 · `[AX]` 접두어로
#   구분」)은 **폐기됐다** — 비UE 유틸 프로젝트(`kimodo`)가 들어오며 AX 가 한 게임의 도구가
#   아니게 됐다. 열린 `[AX]` 69건은 옮겼고, 닫힌 것은 `modularstage` 에 기록으로 남는다.
#   마일스톤 버전은 **전체 공유(`system`)** 로 바꿔 두 프로젝트에서 같은 버전을 쓴다.
#
# [주의] 이 상수는 **AX 인프라 축의 기본값**이다. 게임·유틸 소스 일감이 어디로 갈지는
#   `<트윈>/config.yaml` 의 `redmine.project` 가 정한다(`#293`) — 폴백하지 않는다.
AX_PROJECT_ID = "ax-cluster"
AX_PROJECT_NUMERIC_ID = 3
PROJECT_ID = AX_PROJECT_ID      # 하위 호환 — 기존 호출자가 이 이름을 쓴다


AX_SUBJECT = re.compile(r"\s*\[AX\]", re.IGNORECASE)


def issue_project(subject: str, target: str) -> tuple[str, str]:
    """새 일감이 들어갈 레드마인 프로젝트와, 요청한 곳과 다르면 그 까닭 (`#1494`).

    제목이 `[AX]` 로 시작하면 요청이 어느 프로젝트에서 왔든 `ax-cluster` 다(사용자 2026-09-28).
    `target` 은 `project_of` 가 정한 값이다 — 비었으면 부르기 전에 거절한다(`#293`).
    """
    if target != AX_PROJECT_ID and AX_SUBJECT.match(subject or ""):
        return AX_PROJECT_ID, (f"제목이 [AX] 로 시작해 `{target}` 가 아니라 `{AX_PROJECT_ID}` 에 등록한다 "
                               "(AX 일감은 한곳에 둔다, #1494)")
    return target, ""


def project_of(project: str, *, registry=None) -> str:
    """게임 프로젝트 이름 → 그 일감이 등재될 레드마인 프로젝트 식별자 (`#293`).

    [중요] **폴백하지 않는다.** 미설정이면 사유를 문자열로 돌려주고 호출자가 멈춘다 —
    조용히 `modularstage` 로 떨어지면 **남의 프로젝트를 오염시킨다**(`#257` 이 태그에서
    내린 것과 같은 판단: 없는 것을 가정으로 메우지 않는다).
    """
    if not (project or "").strip():
        return ""
    try:
        from .projects.config import Registry
        reg = registry or Registry.load()
        return (reg.config_of(project).redmine_project or "").strip()
    except Exception:                                        # noqa: BLE001
        return ""


def _stamp_fields(issue: dict, fixed_version: str, parent_issue_id, *,
                  project: str, key: str, base: str, sender=None) -> list:
    """마일스톤·부모를 `issue` 에 채운다. 돌려주는 것은 **못 붙인 것의 사유 목록** (`#303`).

    [중요] create 와 update 가 **같은 규칙**을 써야 한다 — 두 벌로 쓰면 한쪽만 부분 일치를
    허용하는 식으로 조용히 갈린다. 이름→id 는 `resolve_version_id` 하나뿐이다.
    """
    skipped = []
    if fixed_version:
        vid = resolve_version_id(fixed_version, project=project, key=key, url=base,
                                 sender=sender)
        if vid:
            issue["fixed_version_id"] = vid
        else:
            skipped.append(f"마일스톤 `{fixed_version}` 을 이 프로젝트(`{project}`)에서 "
                           "찾지 못해 생략")
    if parent_issue_id not in (None, "", 0):
        try:
            issue["parent_issue_id"] = int(parent_issue_id)
        except (TypeError, ValueError):
            skipped.append(f"부모 `{parent_issue_id!r}` 가 이슈 번호가 아니어서 생략")
    return skipped


def create_issue(subject: str, description: str = "", *, tracker_name: str = "",
                 priority_name: str = "", project: str = PROJECT_ID,
                 fixed_version: str = "", parent_issue_id=None,
                 key: str = "", url: str = "", sender=None) -> dict:
    """이슈를 새로 만든다. 반환: `{"id": int}` 또는 `{"error": 사유}`.

    원전 plan_register 의 생성부와 같은 결: 트래커·우선순위는 이름으로 해석하고, 해석이
    안 되면 그 필드만 생략한다 (생성 자체를 막지 않는다). [중요] update_issue 와 달리
    dict 를 돌려준다 — 호출자(플랜 등록)가 발급 id 를 frontmatter 에 되적어야 한다.

    [중요] **`fixed_version`·`parent_issue_id` 는 원전에 없던 추가다** (`#303`). 원전
    `redmine_tracker/server.py:549 create_issue` 도 버전·부모를 안 받고, 계층은 읽기
    (`list_child_issues`)만 썼다 — 사람이 UI 에서 붙이는 방식이다. 우리가 추가하는 근거는
    우리 규약이다: 「항목·진행은 레드마인만」 + 마일스톤을 **버전**으로 관리 + 「자동화를
    전제로」(사용자 2026-08-22). 안 붙이면 등재가 반쪽이고 무버전 버킷으로 떨어진다(실측 13건).
    [주의] **해석 실패는 그 필드만 생략하고 `skipped` 에 사유를 담는다** — 트래커·우선순위와
    같은 관례다. 생성 자체를 막지 않되 조용히 넘어가지도 않는다.
    """
    base = (url or base_url()).rstrip("/")
    k = key or api_key()
    if sender is None and not k:
        return {"error": "API 키가 없다 (`AX_REDMINE_API_KEY` 또는 컨테이너 DB, §10.1)"}
    if not (subject or "").strip():
        return {"error": "subject 가 비었다"}

    issue: dict = {"project_id": project, "subject": subject.strip()[:250],
                   "description": description or ""}
    tid = resolve_tracker_id(tracker_name, key=k, url=base, sender=sender)
    if tid:
        issue["tracker_id"] = tid
    pid = resolve_priority_id(priority_name, key=k, url=base, sender=sender)
    if pid:
        issue["priority_id"] = pid
    skipped = _stamp_fields(issue, fixed_version, parent_issue_id,
                            project=project, key=k, base=base, sender=sender)

    try:
        got = _request("POST", f"{base}/issues.json", k, {"issue": issue}, sender=sender)
    except urllib.error.HTTPError as e:
        return {"error": f"HTTP {e.code}"}
    except Exception as e:                                   # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}
    new_id = ((got or {}).get("issue") or {}).get("id")
    if not new_id:
        return {"error": "생성 응답에 id 없음", "raw": got}
    out = {"id": int(new_id)}
    if skipped:
        out["skipped"] = skipped        # [중요] 붙지 않은 것은 말한다 — 조용한 생략 금지
    return out


def _same_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _update_mismatches(iid: int, requested: dict, response) -> tuple[list[str], list[int]]:
    """PUT 뒤 실제 이슈 필드와 비교한다 (`#754`). 불완전한 응답은 성공 근거가 아니다."""
    actual = response.get("issue") if isinstance(response, dict) else None
    if not isinstance(actual, dict) or type(actual.get("id")) is not int:
        raise ValueError("응답에 유효한 issue/id가 없다")
    if actual["id"] != iid:
        raise ValueError(f"응답 이슈 번호 불일치: 요청 #{iid}, 실제 #{actual['id']}")
    nested = {"status_id": "status", "priority_id": "priority",
              "fixed_version_id": "fixed_version", "parent_issue_id": "parent"}
    mismatches = []
    for field, wanted in requested.items():
        if field == "notes":
            continue
        if field in nested:
            value = actual.get(nested[field])
            if field == "parent_issue_id" and wanted == "":
                wanted = None
            if value is None and field in ("parent_issue_id", "fixed_version_id"):
                pass                             # 없는 선택 필드는 Redmine이 생략하거나 null로 답한다
            elif not isinstance(value, dict) or type(value.get("id")) is not int:
                raise ValueError(f"응답의 {nested[field]}/id가 없거나 형식이 잘못됐다")
            else:
                value = value["id"]
        else:
            if field not in actual or type(actual[field]) is not type(wanted):
                raise ValueError(f"응답의 {field}가 없거나 형식이 잘못됐다")
            value = actual[field]
        if field == "description":
            # Redmine 은 본문을 CRLF 로 저장한다 — LF 로 보낸 같은 본문이 매번 미반영으로
            # 잡혔다(#826 본문 PUT 3회 전부 오탐, 되읽기로 반영 확인). 줄바꿈만 맞춰 비교한다.
            value, wanted = _same_newlines(value), _same_newlines(wanted)
        if value != wanted:
            mismatches.append(f"{field}: 요청 {repr(wanted)[:180]}, 실제 {repr(value)[:180]}")
    children = actual.get("children")
    child_ids = [c["id"] for c in children
                 if isinstance(c, dict) and type(c.get("id")) is int] \
        if isinstance(children, list) else []
    return mismatches, child_ids


# ─────────────────────────────────────────
# 「완료」 관문 — `#883` 규칙 4 (사용자 결정 2026-11-04)
#
# `issue_flow` 로 시작한 일감은 범위 리뷰가 OK 로 끝나지 않았거나 결정되지 않은 HIGH 지적이 남았으면
# 「완료」로 닫지 않는다. **관문 대상** (`#884` T5): `issue_lock` 이 추적하는 일감 **또는**
# `issue_track` 에 마감 라운드가 있는 일감 — `finish` 가 등록 뒤 잠금을 풀므로 잠금만 보면 마감한
# 일감이 전부 관문 밖으로 샌다. 판정은 `issue_review_status`(라운드가 있으면 종합 리뷰). 자리가 **이 함수**인 이유: MCP
# `redmine_note`(8101)·스킬·플랜 도구가 모두 `update_issue` 를 지나므로 우회로가 없다.
# [중요] 추적되지 않는 일감(옛 일감 · `finalize_work` 가 닫는 분산 작업)은 건드리지 않는다.
# [주의] Redmine 웹 UI 에서 사람이 닫는 것은 막지 못한다 — 수용된 한계다.
#
#     gate(issue_id) -> {"apply": bool, "ok": bool, "why": str, "release": callable | 없음}
#
# `apply` 가 거짓이면 관문 밖이다. `apply and not ok` 면 **아무것도 PUT 하지 않는다**(노트도).
# 관문 자체가 예외를 던지면 막는다(fail-closed) — 잠금·추적 파일 어느 쪽이든 못 읽으면 막는다.
# `release` 는 PUT 성공 뒤 잠금을 푸는 수단이다 — **잠금이 추적할 때만** 싣는다. 추적 기록으로만
# 관문에 든 일감은 `lock_tracked: False` 이고 풀 잠금이 없다(결과 문장에 해제 꼬리를 붙이지 않는다).
# ─────────────────────────────────────────

CLOSED_STATUS_NAME = STATUS_ON_FINALIZE      # 이 Redmine 에서 닫힌 상태는 「완료」(id 4 · is_closed) 뿐이다


def _gate_log(msg: str, logf=None) -> None:
    line = f"[redmine-gate] {msg}"
    if logf:
        logf(line)
    else:
        print(line, file=sys.stderr, flush=True)


def _is_closing(status_name: str, entry) -> bool:
    """요청 상태가 「닫기」인가 — 이름이 「완료」이거나 조회한 항목이 `is_closed` 다.

    둘 중 하나면 닫기로 본다: 이름만 보면 다른 닫힌 상태가 생겼을 때 새고, `is_closed` 만 보면
    상태 목록 응답에 그 필드가 빠졌을 때 샌다.
    """
    if (status_name or "").strip() == CLOSED_STATUS_NAME:
        return True
    return bool(isinstance(entry, dict) and entry.get("is_closed") is True)


def tracking_roots(*, registry=None) -> list:
    """「완료」 관문이 볼 트윈 루트 후보 — `[(프로젝트, 루트)]` (`#884` T6).

    등록된 프로젝트 전부의 트윈 루트 중 **잠금(`issue_lock.json`) 또는 마감 추적(`issue_track.json`)
    파일이 있는 것만** 돌려준다 — 없는 트윈은 일감 흐름을 쓴 적이 없다. 파일 유무만 보고 잠금 파일을
    새로 만들지 않는다. 레지스트리를 못 읽으면 예외가 그대로 올라간다(관문이 막는다).
    """
    from master.projects.config import Registry
    reg = registry or Registry.load()
    out = []
    for name in reg.names:
        root = Path(reg.dir_of(name))
        if (root / "issue_lock.json").is_file() or (root / "issue_track.json").is_file():
            out.append((name, root))
    return out


def make_completion_gate(*, root_fn=None, roots_fn=None, lock=None, logf=None):
    """기본 「완료」 관문을 만든다. 주입 자리(테스트): `root_fn`·`roots_fn`·`lock`·`logf`.

    🔴 **`#889` (사용자 결정 2026-11-06·11-07) — 마감은 `issue_finish` 하나다.** 개발 브랜치(main)에
    적용하는 finish 가 일감을 「완료」로 닫고, 해시별·종합 리뷰는 큐에서 끝나는 대로 **노트로만** 붙는다.
    그래서 이 관문은 **리뷰를 보지 않는다**(`#883`·`#884` 의 종합 리뷰 판정은 걷었다). 남은 일은 하나:
    **아직 작업 중인 일감(잠금 활성·보류)을 손으로 닫지 못하게 막는다** — finish·보류·취소가 먼저다.
    닫기가 잠금을 푸는 동작도 없앴다(풀 잠금이 있으면 애초에 막힌다).

    트윈 고르기(`#884` T6)는 그대로다. Redmine 일감 번호는 전역이고 잠금은 **프로젝트 트윈마다** 있다.
    기본은 등록된 트윈(`tracking_roots`)을 **전부 훑어** 그 일감을 잠금이 쥐고 있는 트윈을 찾는다:

        0개    관문 밖 — 닫힌다
        1개+   막는다 — 작업 중이다(어느 트윈인지·활성/보류를 말한다)
        어느 트윈이든 읽기 실패 · 레지스트리 실패 → 막는다(fail-closed)

    `root_fn()` 을 주면 루트 하나(테스트·단일 트윈). `roots_fn()` 은 `[(이름, 루트)]`.
    `lock` 은 `is_tracked`·`current`·`state_path` 를 가진 모듈(기본 `master.issue_lock`).
    """
    if lock is None:
        from master import issue_lock as lock
    scan = root_fn is None
    if scan and roots_fn is None:
        roots_fn = tracking_roots

    def _held(root, n, label: str):
        """`(상태 | None, 막음 | None)` — 상태는 「활성」·「보류」, 그 트윈이 잡고 있지 않으면 None."""
        lock_file = lock.state_path(root) if hasattr(lock, "state_path") else root
        try:
            if scan and hasattr(lock, "state_path") and not Path(lock_file).is_file():
                return None, None                        # 훑기 모드 — 잠금 파일을 새로 만들지 않는다
            if not lock.is_tracked(root, n):
                return None, None
            assignments = getattr(lock, "node_assignments", None)
            if assignments is not None and n in assignments(root):
                return "분산 노드 배정", None
            cur = lock.current(root) if hasattr(lock, "current") else None
            return ("활성" if cur and int(cur.get("issue_id") or 0) == n else "보류"), None
        except Exception as e:                           # noqa: BLE001
            why = (f"일감 잠금 상태를 읽지 못했다({label}) — {type(e).__name__}: {e}. 작업 중인지 모르므로 "
                   f"막는다. 복구: `{lock_file}` 를 사람이 확인·수리한다(깨진 파일은 덮어쓰지 않는다)")
            _gate_log(f"#{n} 잠금 조회 실패({label}) — 막음 · {type(e).__name__} · {lock_file}", logf)
            return None, {"apply": True, "ok": False, "why": why}

    def gate(issue_id) -> dict:
        n = int(issue_id)
        try:
            cands = [("", root_fn())] if not scan else list(roots_fn())
        except Exception as e:                               # noqa: BLE001
            what = "일감 잠금 루트(AXCluster 트윈)" if not scan else "등록된 프로젝트 트윈 목록"
            how = ("`master.context_search.paths.resolve(\"AXCluster\")`" if not scan
                   else "`projects.yaml`(`master.projects.config.Registry`)")
            why = (f"{what}를 찾지 못했다 — {type(e).__name__}: {e}. "
                   f"작업 중인지 확인할 수 없어 막는다. {how} 를 확인한다")
            _gate_log(f"#{n} 잠금 루트 실패 — 막음 · {type(e).__name__}", logf)
            return {"apply": True, "ok": False, "why": why}
        hits = []
        for name, root in cands:
            state, blocked = _held(root, n, name or str(root))
            if blocked:
                return blocked
            if state:
                hits.append((name or str(root), state))
        if not hits:
            where = f"트윈 {len(cands)}개" if scan else "잠금 루트"
            _gate_log(f"#{n} 일감 잠금 밖({where}) — 닫기 허용", logf)
            return {"apply": False, "ok": True, "why": f"#{n} 는 작업 중이 아니다(일감 잠금 밖)"}
        where = ", ".join(f"{nm} {st}" for nm, st in hits)
        why = (f"#{n} 는 아직 작업 중이다(일감 잠금 — {where}). 마감은 `issue_finish` 로 한다 — main 에 "
               "적용하면 그 자리에서 「완료」로 닫힌다(#889). 그만두려면 `issue_pause`·`issue_cancel`")
        _gate_log(f"#{n} 작업 중({where}) — 닫기 막음", logf)
        return {"apply": True, "ok": False, "why": why}

    return gate


def _run_gate(gate, iid: int) -> dict:
    """관문을 부른다 — 예외·형식 오류는 막음(fail-closed)으로 바꾼다."""
    try:
        got = gate(iid)
    except Exception as e:                                   # noqa: BLE001
        _gate_log(f"#{iid} 관문 예외 — 막음 · {type(e).__name__}: {e}")
        return {"apply": True, "ok": False,
                "why": f"완료 관문 예외 {type(e).__name__}: {e} — 확인할 수 없어 막는다"}
    if not isinstance(got, dict):
        _gate_log(f"#{iid} 관문 반환 형식 오류 — 막음 · {got!r}"[:300])
        return {"apply": True, "ok": False, "why": f"완료 관문 반환 형식 오류({type(got).__name__})"}
    return got


def update_issue(issue_id, *, notes: str = "", status_name: str = "", done_ratio=None,
                 fixed_version: str = "", parent_issue_id=None,
                 priority_name: str = "", subject: str = "", description: str = "",
                 clear_parent: bool = False,
                 project: str = PROJECT_ID, key: str = "", url: str = "",
                 sender=None, completion_gate=None) -> str:
    """기존 이슈에 코멘트·상태·완료율을 붙인다. **사람이 읽을 결과 문자열**을 돌려준다.

    [중요] 실패해도 예외를 던지지 않는다 — 검수 흐름은 이것 때문에 멈추면 안 된다. 다만
    **조용히 넘어가지도 않는다**: 무엇이 안 됐는지 문장으로 남는다.

    [주의] `fixed_version` 을 쓸 때는 `project` 도 줘야 한다 (`#303`) — 버전은 **프로젝트에
    속하므로** 기본값(AX 프로젝트)으로 `ns` 이슈의 마일스톤을 찾으면 못 찾는다. 못 찾으면
    그 필드만 생략하고 결과 문장에 사유가 붙는다.

    `priority_name`·`subject`·`description` 은 비우면 안 바꾼다 (`#752`). 우선순위는 상태와
    같은 결 — 이름으로 해석하고, 없으면 그 필드만 건너뛰고 말한다. `description` 은 본문
    **전체 교체**다(차이는 Redmine 이 저널에 남긴다).

    `clear_parent=True` 는 부모를 떼어 낸다 (`#754`). [주의] `parent_issue_id` 의 0·빈 값은
    「안 줌」이라 해제를 겸하지 않는다 — 겸하면 기존 호출자의 「안 줌」이 해제로 바뀐다.
    둘을 함께 주면 무엇을 원하는지 모르므로 갱신하지 않는다.

    코멘트 외 필드는 PUT 뒤 GET으로 반영을 확인한다 (`#754`). 미반영·확인 실패는
    `[주의]`로 시작해 호출자가 성공으로 처리하지 않게 한다. PUT은 재시도하지 않는다.

    🔴 **「완료」 관문** (`#883` 규칙 4 → `#889`): 요청 상태가 닫기(「완료」 또는 `is_closed`)이고 실제로
    `status_id` 를 실을 때만 `completion_gate(issue_id)` 를 부른다. `None` 이면 실호출
    (`sender is None`)에서만 기본 관문(`make_completion_gate()` — **일감 잠금만** 본다, 리뷰는 안 본다)을
    쓰고, `sender` 를 주입한 호출(테스트)은 관문을 걸지 않는다 — 실 트윈을 읽지 않게. 관문이 막으면
    **아무것도 PUT 하지 않는다**(노트도). 닫기는 잠금을 풀지 않는다 — 마감은 `issue_finish` 하나다.
    """
    base = (url or base_url()).rstrip("/")
    k = key or api_key()
    try:
        iid = int(issue_id)
    except (TypeError, ValueError):
        return f"[주의] 레드마인 갱신 건너뜀 — 이슈 번호가 아니다: {issue_id!r}"
    if sender is None and not k:
        return ("[주의] 레드마인 갱신 건너뜀 — API 키가 없다 "
                "(`AX_REDMINE_API_KEY` 또는 컨테이너 DB, §10.1)")
    if clear_parent and parent_issue_id not in (None, "", 0):
        return ("[주의] 레드마인 갱신 건너뜀 — 부모 지정과 부모 해제를 함께 받았다 "
                f"(parent_issue_id={parent_issue_id!r}, clear_parent=True)")

    issue: dict = {}
    if notes:
        issue["notes"] = notes
    if done_ratio is not None:
        issue["done_ratio"] = int(done_ratio)
    status_note = ""
    closing = False
    if status_name:
        entry = _status_entry(status_name, key=k, url=base, sender=sender)
        sid = entry.get("id") if entry else None
        if sid is None:
            # [주의] 원전과 같다 — 상태만 건너뛰고 코멘트는 남긴다. [중요] 다만 **말은 한다.**
            status_note = f" (상태 `{status_name}` 은 이 Redmine 에 없어 건너뜀)"
        else:
            issue["status_id"] = sid
            closing = _is_closing(status_name, entry)
    priority_note = ""
    if priority_name:
        pid = resolve_priority_id(priority_name, key=k, url=base, sender=sender)
        if pid is None:
            priority_note = f" (우선순위 `{priority_name}` 은 이 Redmine 에 없어 건너뜀)"
        else:
            issue["priority_id"] = pid
    if (subject or "").strip():
        issue["subject"] = subject.strip()[:250]       # create_issue 와 같은 한도
    if description:
        issue["description"] = description
    stamp_note = ""
    sk = _stamp_fields(issue, fixed_version, parent_issue_id,
                       project=project, key=k, base=base, sender=sender)
    if sk:
        stamp_note = " (" + " · ".join(sk) + ")"
    if clear_parent:
        issue["parent_issue_id"] = ""             # Redmine REST: 빈 값이 부모 해제다
    if not issue:
        return ("[주의] 레드마인 갱신 건너뜀 — 바꿀 것이 없다"
                + status_note + priority_note + stamp_note)

    if closing:
        gate = completion_gate
        if gate is None and sender is None:
            gate = make_completion_gate()
        if gate is not None:
            decision = _run_gate(gate, iid)
            if decision.get("apply") and not decision.get("ok"):
                why = str(decision.get("why") or "사유 없음")
                _gate_log(f"#{iid} 「{status_name}」 거절 — PUT 안 함 · {why[:200]}")
                return (f"[주의] 레드마인 #{iid} 완료 거절 — {why} "
                        "(아무것도 쓰지 않았다: 상태·노트·다른 필드 모두 PUT 안 함)")
            _gate_log(f"#{iid} 「{status_name}」 관문 통과 — PUT 진행")

    try:
        _request("PUT", f"{base}/issues/{iid}.json", k, {"issue": issue}, sender=sender)
    except urllib.error.HTTPError as e:
        return f"[주의] 레드마인 #{iid} 갱신 실패 — HTTP {e.code}"
    except Exception as e:                                   # noqa: BLE001
        return f"[주의] 레드마인 #{iid} 갱신 실패 — {type(e).__name__}: {e}"
    what = ", ".join(k2 for k2 in ("notes", "status_id", "done_ratio", "priority_id",
                                   "subject", "description",
                                   "fixed_version_id", "parent_issue_id") if k2 in issue)
    if clear_parent:
        what = what.replace("parent_issue_id", "parent_issue_id 해제")
    if any(field != "notes" for field in issue):
        # PUT 204는 접수일 뿐이다. 부모 필드 등은 Redmine이 조용히 유지할 수 있다.
        put_note = "PUT은 실행됐으며 코멘트·일부 필드는 반영됐을 수 있다. 자동 재시도하지 않음"
        extra_notes = status_note + priority_note + stamp_note
        try:
            got = _request("GET", f"{base}/issues/{iid}.json?include=children", k,
                           sender=sender)
            mismatches, children = _update_mismatches(iid, issue, got)
        except urllib.error.HTTPError as e:
            return (f"[주의] 레드마인 #{iid} 갱신 후 확인 실패 — HTTP {e.code}. "
                    f"{put_note}{extra_notes}")
        except Exception as e:                               # noqa: BLE001
            return (f"[주의] 레드마인 #{iid} 갱신 후 확인 실패 — {type(e).__name__}: {e}. "
                    f"{put_note}{extra_notes}")
        if mismatches:
            child_note = (" · 자식 이슈: " + ", ".join(f"#{cid}" for cid in children)
                          + " (미반영 원인은 별도 확인 필요)") if children else ""
            return (f"[주의] 레드마인 #{iid} 요청했으나 반영 안 됨 — "
                    + " · ".join(mismatches) + child_note + f". {put_note}{extra_notes}")
    return f"레드마인 #{iid} 갱신 ({what}){status_note}{priority_note}{stamp_note}"


# ─────────────────────────────────────────
# 읽기 — 원전 `redmine_tracker` 의 조회 도구 이식 (#226 위임 구멍 ①)
#
# [중요] **이 자리는 8103 이 아니라 큐(8101)** 다. 8103 의 `/api/v1/*` 는 무인증 공개라
#    (실측 2026-08-20: 토큰 없이 200) 일감 본문·검수 이력이 LAN 아무에게나 열린다.
#    읽기라는 사실이 「공개 표면에 두라」는 뜻이 아니다.
# [중요] 원전과 같은 **요약 형태**를 지킨다 — 이슈 원본 json 을 그대로 흘리지 않는다.
#    작업장 세션이 쓰는 필드만 남기면 컨텍스트도 아끼고, 필드 이름이 절차 문서와 어긋나지 않는다.
# ─────────────────────────────────────────

def _issue_row(iss: dict, base: str) -> dict:
    """목록 한 줄 (원전 `list_issues` 의 필드 구성 그대로)."""
    return {
        "id": iss.get("id"),
        "subject": iss.get("subject"),
        "tracker": (iss.get("tracker") or {}).get("name"),
        "status": (iss.get("status") or {}).get("name"),
        "priority": (iss.get("priority") or {}).get("name"),
        "assigned_to": (iss.get("assigned_to") or {}).get("name", ""),
        "author": (iss.get("author") or {}).get("name", ""),
        "fixed_version": (iss.get("fixed_version") or {}).get("name", ""),
        "updated_on": iss.get("updated_on"),
        # [중요] **진행률을 목록에도 싣는다** (`#366`). 없으면 목록으로 감사할 때 전부
        #    `None` 으로 보여 **닫힌 이슈가 0% 인 것처럼** 읽힌다(실측 2026-09-07: 그 착시로
        #    100건을 「진행률 미달」로 셀 뻔했다 — 개별 조회로는 전부 100 이었다).
        #    [주의] 원전 필드 구성에 없던 것을 **더한** 것이다. 화면·소비자는 모르는 키를
        #    무시하므로 안전하고, 없으면 관측이 거짓이 된다.
        "done_ratio": iss.get("done_ratio"),
        "url": f"{base}/issues/{iss.get('id')}",
    }


def list_issues(*, project: str = PROJECT_ID, status: str = "open", tracker: str = "",
                fixed_version: str = "", limit: int = 25, offset: int = 0,
                sort: str = "updated_on:desc", key: str = "", url: str = "",
                sender=None) -> dict:
    """이슈 목록. 반환 `{"total_count", "issues":[...]}` 또는 `{"error": 사유}`.

    [주의] `status` 기본값은 원전과 같은 `"open"` 이다 — 우리 규약에서 **「해결」도 열린 것**
    이므로(닫힌 상태는 「완료」뿐) 이 기본값이 규약과 같은 방향이다.
    """
    base = (url or base_url()).rstrip("/")
    k = key or api_key()
    if not k:
        return {"error": "레드마인 API 키를 찾지 못했다 — 마스터 컨테이너 DB 확인"}
    params = [f"limit={max(1, min(int(limit), 100))}", f"offset={max(0, int(offset))}",
              f"sort={sort}"]
    if project:
        params.append(f"project_id={project}")
    if status and status != "*":
        params.append(f"status_id={status}")
    if tracker:
        tid = resolve_tracker_id(tracker, key=k, url=base, sender=sender)
        if tid is None:
            # [중요] 조용히 전체를 돌려주지 않는다 — 필터가 안 걸린 목록은 거짓말이다.
            return {"error": f"트래커 `{tracker}` 를 이 Redmine 에서 찾지 못했다"}
        params.append(f"tracker_id={tid}")
    if fixed_version:
        vid = resolve_version_id(fixed_version, project=project, key=k, url=base, sender=sender)
        if vid is None:
            return {"error": f"마일스톤(버전) `{fixed_version}` 을 찾지 못했다"}
        params.append(f"fixed_version_id={vid}")
    try:
        got = _request("GET", f"{base}/issues.json?{'&'.join(params)}", k, sender=sender)
    except urllib.error.HTTPError as e:
        return {"error": f"레드마인 조회 실패 — HTTP {e.code}"}
    except Exception as e:                                   # noqa: BLE001
        return {"error": f"레드마인 조회 실패 — {type(e).__name__}: {e}"}
    rows = [_issue_row(i, base) for i in (got or {}).get("issues") or []]
    return {"total_count": (got or {}).get("total_count", len(rows)), "issues": rows}


def find_issues(text: str, *, project: str = "", key: str = "", url: str = "", sender=None) -> dict:
    """본문에 `text` 가 든 이슈를 **닫힌 것까지 전부** 찾는다 (`#1376`).

    반환 `{"issues": [{id, subject, description, closed, parent, project_id}]}` 또는 `{"error": 사유}`.
    Redmine 의 「포함」 필터는 대소문자를 가리지 않으므로 정확한 판정은 호출자가 `description` 으로 한다.
    일부만 읽혔으면 오류다 — 못 찾은 것과 없는 것을 섞지 않는다. `project` 가 비면 모든 프로젝트를 본다.
    """
    if not (text or "").strip():
        return {"error": "찾을 글이 비었다"}
    base = (url or base_url()).rstrip("/")
    k = key or api_key()
    if sender is None and not k:
        return {"error": "레드마인 API 키를 찾지 못했다 — 마스터 컨테이너 DB 확인"}
    query = [("set_filter", "1"), ("f[]", "status_id"), ("op[status_id]", "*"), ("f[]", "description"),
             ("op[description]", "~"), ("v[description][]", text), ("sort", "id"), ("limit", "100")]
    if project:
        query.append(("project_id", project))
    rows: dict[int, dict] = {}
    seen = 0
    try:
        while True:
            got = _request("GET", f"{base}/issues.json?{urlencode(query + [('offset', str(seen))])}", k,
                           sender=sender)
            total, page = got["total_count"], got["issues"]
            for iss in page:
                status = iss["status"]
                rows[iss["id"]] = {
                    "id": iss["id"], "subject": iss["subject"], "description": iss.get("description") or "",
                    "closed": _is_closing(status.get("name"), status),
                    "parent": (iss.get("parent") or {}).get("id"),
                    "project_id": (iss.get("project") or {}).get("id")}
            seen += len(page)
            if seen >= total:
                break
            if not page:
                return {"error": f"레드마인 조회가 {total}건 중 {seen}건에서 끊겼다"}
    except urllib.error.HTTPError as e:
        return {"error": f"레드마인 조회 실패 — HTTP {e.code}"}
    except Exception as e:                                   # noqa: BLE001
        return {"error": f"레드마인 조회 실패 — {type(e).__name__}: {e}"}
    return {"issues": list(rows.values())}


def get_issue(issue_id, *, key: str = "", url: str = "", sender=None, include_private: bool = True) -> dict:
    """이슈 1건 상세 + 노트 이력(원전과 같이 `journals` 중 **본문 있는 것만**)."""
    base = (url or base_url()).rstrip("/")
    k = key or api_key()
    if not k:
        return {"error": "레드마인 API 키를 찾지 못했다 — 마스터 컨테이너 DB 확인"}
    try:
        got = _request("GET", f"{base}/issues/{int(issue_id)}.json?include=journals",
                       k, sender=sender)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {"error": f"#{issue_id} 없음 (404)"}
        return {"error": f"레드마인 #{issue_id} 조회 실패 — HTTP {e.code}"}
    except Exception as e:                                   # noqa: BLE001
        return {"error": f"레드마인 #{issue_id} 조회 실패 — {type(e).__name__}: {e}"}
    iss = (got or {}).get("issue") or {}
    out = _issue_row(iss, base)
    out.update({
        "description": iss.get("description", ""),
        "project_id": (iss.get("project") or {}).get("id"),
        "done_ratio": iss.get("done_ratio", 0),
        "created_on": iss.get("created_on"),
        "parent": (iss.get("parent") or {}).get("id"),
        "journals": [{"user": (j.get("user") or {}).get("name", ""),
                      "notes": j.get("notes"),
                      "created_on": j.get("created_on")}
                     for j in iss.get("journals") or []
                     if j.get("notes") and (include_private or not j.get("private_notes"))],
    })
    return out


# ─────────────────────────────────────────
# 첨부 — `#1352` 웨이파인더 재작업이 옛 기획을 본문 대신 파일로 남긴다
#
# Redmine REST 첨부는 두 걸음이다: ① `POST /uploads.json`(본문 = 파일 바이트, octet-stream) → 토큰
# ② `PUT /issues/<N>.json` 의 `uploads: [{token, filename, content_type}]`. 🔴 호출자는 이 함수가
# `ok` 를 돌려줬을 때만 원본(본문 영역)을 지운다 — 그래서 PUT 뒤 다시 읽어 그 이름·크기가 실제로
# 붙었는지 대조한다. 실패는 예외 대신 `ok: False` + `why` 다(이 모듈의 관례).
# ─────────────────────────────────────────

def _raw(method: str, url: str, key: str, data: bytes | None, *, sender=None,
         content_type: str = "application/octet-stream"):
    """JSON 이 아닌 본문을 보내거나 받는다. `sender` 대역은 `(method, url, data)` 를 받는다."""
    if sender is not None:
        return sender(method, url, data)
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", content_type)
    req.add_header("X-Redmine-API-Key", key)
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
        return r.read()


def _as_bytes(got) -> bytes:
    if isinstance(got, bytes):
        return got
    return str(got if got is not None else "").encode("utf-8")


def list_attachments(issue_id, *, key: str = "", url: str = "", sender=None) -> dict:
    """이슈의 첨부 목록 `{ok, attachments: [{id, filename, filesize, content_url}]}` (읽기)."""
    base = (url or base_url()).rstrip("/")
    k = key or api_key()
    if sender is None and not k:
        return {"ok": False, "why": "레드마인 API 키를 찾지 못했다 — 마스터 컨테이너 DB 확인"}
    try:
        got = _request("GET", f"{base}/issues/{int(issue_id)}.json?include=attachments", k,
                       sender=sender)
    except urllib.error.HTTPError as e:
        return {"ok": False, "why": f"레드마인 #{issue_id} 첨부 조회 실패 — HTTP {e.code}"}
    except Exception as e:                                   # noqa: BLE001
        return {"ok": False, "why": f"레드마인 #{issue_id} 첨부 조회 실패 — {type(e).__name__}: {e}"}
    rows = ((got or {}).get("issue") or {}).get("attachments") or []
    return {"ok": True, "attachments": [
        {"id": a.get("id"), "filename": a.get("filename", ""), "filesize": a.get("filesize"),
         "content_url": a.get("content_url", "")} for a in rows]}


def read_attachment(content_url: str, *, key: str = "", sender=None) -> dict:
    """첨부 내용 `{ok, content: bytes}` — `list_attachments` 의 `content_url` 을 받는다 (읽기)."""
    k = key or api_key()
    if sender is None and not k:
        return {"ok": False, "why": "레드마인 API 키를 찾지 못했다 — 마스터 컨테이너 DB 확인"}
    if not str(content_url or "").startswith(("http://", "https://")):
        return {"ok": False, "why": f"첨부 주소가 아니다: {content_url!r}"}
    try:
        return {"ok": True, "content": _as_bytes(_raw("GET", content_url, k, None, sender=sender))}
    except urllib.error.HTTPError as e:
        return {"ok": False, "why": f"첨부 읽기 실패 — HTTP {e.code}"}
    except Exception as e:                                   # noqa: BLE001
        return {"ok": False, "why": f"첨부 읽기 실패 — {type(e).__name__}: {e}"}


def attach_file(issue_id, filename: str, content: str, *, notes: str = "",
                content_type: str = "text/markdown", key: str = "", url: str = "",
                sender=None) -> dict:
    """이슈에 파일 하나를 붙인다 → `{ok, id, filename, filesize}` 또는 `{ok: False, why, step}`.

    `content` 는 UTF-8 로 올린다. 업로드가 실패하면 PUT 하지 않는다. PUT 뒤 첨부 목록을 다시 읽어
    같은 이름·같은 크기의 **새** 첨부가 있어야 `ok` 다 — 없으면 PUT 이 접수됐어도 실패로 돌려준다.
    """
    base = (url or base_url()).rstrip("/")
    k = key or api_key()
    try:
        iid = int(issue_id)
    except (TypeError, ValueError):
        return {"ok": False, "step": "입력", "why": f"이슈 번호가 아니다: {issue_id!r}"}
    name = str(filename or "").strip()
    if not name or "/" in name or "\\" in name:
        return {"ok": False, "step": "입력", "why": f"파일 이름이 아니다: {filename!r}"}
    if sender is None and not k:
        return {"ok": False, "step": "입력",
                "why": "레드마인 API 키를 찾지 못했다 — 마스터 컨테이너 DB 확인"}
    data = str(content if content is not None else "").encode("utf-8")
    before = list_attachments(iid, key=k, url=base, sender=sender)
    if not before.get("ok"):
        return {"ok": False, "step": "첨부 목록", "why": before.get("why", "")}
    seen = {a.get("id") for a in before["attachments"]}
    try:
        got = _raw("POST", f"{base}/uploads.json?filename={quote(name)}", k, data, sender=sender)
        token = (json.loads(_as_bytes(got).decode("utf-8") or "{}").get("upload") or {}).get("token")
    except urllib.error.HTTPError as e:
        return {"ok": False, "step": "업로드", "why": f"업로드 실패 — HTTP {e.code}"}
    except Exception as e:                                   # noqa: BLE001
        return {"ok": False, "step": "업로드", "why": f"업로드 실패 — {type(e).__name__}: {e}"}
    if not token:
        return {"ok": False, "step": "업로드", "why": "업로드 응답에 토큰이 없다"}
    issue: dict = {"uploads": [{"token": token, "filename": name, "content_type": content_type}]}
    if notes:
        issue["notes"] = notes
    try:
        _request("PUT", f"{base}/issues/{iid}.json", k, {"issue": issue}, sender=sender)
    except urllib.error.HTTPError as e:
        return {"ok": False, "step": "첨부", "why": f"레드마인 #{iid} 첨부 실패 — HTTP {e.code}"}
    except Exception as e:                                   # noqa: BLE001
        return {"ok": False, "step": "첨부", "why": f"레드마인 #{iid} 첨부 실패 — {type(e).__name__}: {e}"}
    after = list_attachments(iid, key=k, url=base, sender=sender)
    if not after.get("ok"):
        return {"ok": False, "step": "첨부 확인", "why": after.get("why", "")}
    new = [a for a in after["attachments"] if a.get("id") not in seen
           and a.get("filename") == name and a.get("filesize") == len(data)]
    if len(new) != 1:
        return {"ok": False, "step": "첨부 확인",
                "why": f"레드마인 #{iid} 에 「{name}」({len(data)}바이트) 새 첨부가 {len(new)}개 보인다"}
    return {"ok": True, "id": new[0]["id"], "filename": name, "filesize": len(data),
            "content_url": new[0].get("content_url", "")}


# [중요] **실측값이다** (2026-09-20 `#652`) — 추측이 아니다. 255 는 통과하고 256 은
#    `422 {"errors":["설명 은 너무 깁니다 (최대 255자 까지)"]}` 로 거절된다.
DESCRIPTION_MAX = 255


def _wiki_result(got, project, endpoint):
    page = got.get("wiki_page") if isinstance(got, dict) else None
    if (not isinstance(page, dict) or not isinstance(page.get("text"), str)
            or type(page.get("version")) is not int or page["version"] < 1
            or not isinstance(page.get("title"), str) or not page["title"]):
        raise ValueError("wiki_page 본문·제목·버전 응답이 올바르지 않다")
    parent = page.get("parent")
    if parent is not None and (not isinstance(parent, dict)
                              or not isinstance(parent.get("title"), str) or not parent["title"]):
        raise ValueError("위키 부모 응답이 올바르지 않다")
    return {"ok": True, "wiki_page": page, "title": page["title"],
            "version": page["version"], "redmine_project": project,
            "url": endpoint.removesuffix(".json")}


def get_wiki_page(title: str, *, project: str, key: str = "", url: str = "", sender=None) -> dict:
    """REST WikiPages 조회. project는 라우터가 확인한 Redmine 식별자다."""
    if not isinstance(title, str) or not title.strip() or not project:
        return {"ok": False, "error": "위키 제목·프로젝트가 필요하다"}
    k = key or api_key()
    if not k:
        return {"ok": False, "error": "레드마인 API 키를 찾지 못했다"}
    endpoint = (f"{(url or base_url()).rstrip('/')}/projects/{quote(project, safe='')}"
                f"/wiki/{quote(title.strip(), safe='')}.json")
    try:
        return _wiki_result(_request("GET", endpoint, k, sender=sender), project, endpoint)
    except urllib.error.HTTPError as e:
        return {"ok": False, "error": f"위키 조회 실패 — HTTP {e.code}", "http_status": e.code}
    except Exception as e:
        return {"ok": False, "error": f"위키 조회 실패 — {type(e).__name__}: {e}"}


def put_wiki_page(title: str, text: str, *, project: str, mode: str = "append",
                  version=None, comments: str = "", key: str = "", url: str = "", sender=None) -> dict:
    """본문·부모 보존, 버전 경합 방지, 저장 후 되읽기. 자동 재시도하지 않는다."""
    if (not isinstance(title, str) or not title.strip()
            or not isinstance(text, str) or not text.strip() or not project
            or not isinstance(comments, str) or mode not in ("append", "replace")
            or (version is not None and (type(version) is not int or version < 1))):
        return {"ok": False, "error": "위키 제목·본문·mode·version·comments 입력이 올바르지 않다"}
    k = key or api_key()
    if not k:
        return {"ok": False, "error": "레드마인 API 키를 찾지 못했다"}
    endpoint = (f"{(url or base_url()).rstrip('/')}/projects/{quote(project, safe='')}"
                f"/wiki/{quote(title.strip(), safe='')}.json")
    current = get_wiki_page(title, project=project, key=k, url=url, sender=sender)
    missing = current.get("http_status") == 404
    if not current.get("ok") and not missing:
        return current
    payload = {"text": text, "comments": comments}
    if missing:
        if version is not None:
            return {"ok": False, "error": "새 페이지에는 version을 지정할 수 없다"}
    else:
        actual_version = current["version"]
        if (mode == "replace" and version is None) or (version is not None and version != actual_version):
            return {"ok": False, "error": "조회한 현재 version과 일치하는 값을 지정해야 한다",
                    "version": actual_version}
        payload["version"] = actual_version
        parent = current["wiki_page"].get("parent")
        if parent is not None:
            if not isinstance(parent, dict) or not isinstance(parent.get("title"), str) or not parent["title"]:
                return {"ok": False, "error": "위키 부모 응답이 올바르지 않다"}
            payload["parent_title"] = parent["title"]
        if mode == "append":
            old = current["wiki_page"]["text"]
            payload["text"] = old + ("\n" if old and not old.endswith("\n") else "") + text
    try:
        _request("PUT", endpoint, k, {"wiki_page": payload}, sender=sender)
    except urllib.error.HTTPError as e:
        return {"ok": False, "error": f"위키 저장 실패 — HTTP {e.code}: {_http_error_reasons(e)}",
                "http_status": e.code, "retry_safe": False}
    except Exception as e:
        return {"ok": False, "error": f"위키 저장 결과 불명 — {type(e).__name__}: {e}",
                "possibly_applied": True, "retry_safe": False}
    out = get_wiki_page(title, project=project, key=k, url=url, sender=sender)
    expected_parent = payload.get("parent_title")
    actual_parent = ((out.get("wiki_page") or {}).get("parent") or {}).get("title")
    if (not out.get("ok") or out["wiki_page"]["text"] != payload["text"]
            or actual_parent != expected_parent):
        return {"ok": False, "error": "위키 저장 후 본문·부모 확인 실패 — 반영됐을 수 있으므로 재조회 필요",
                "possibly_applied": True, "retry_safe": False, "readback": out}
    out.update(created=missing, mode=mode)
    return out


def _http_error_reasons(err) -> str:
    """레드마인 오류 본문의 `errors` 배열을 한 줄로. 못 읽으면 빈 문자열.

    [중요] **읽기 실패가 원래 오류를 덮지 않는다** — 호출자는 이미 `HTTP <code>` 를 쥐고
    있고, 이 함수는 거기에 **사유를 더하기만** 한다.
    """
    try:
        body = err.read().decode("utf-8", "replace")
    except Exception:                                        # noqa: BLE001
        return ""
    try:
        errs = (json.loads(body) or {}).get("errors")
    except ValueError:
        return body.strip()[:200]
    if isinstance(errs, list) and errs:
        return " · ".join(str(x) for x in errs)[:300]
    return body.strip()[:200]


def list_versions(*, project: str = PROJECT_ID, key: str = "", url: str = "",
                  sender=None) -> list:
    """그 프로젝트의 마일스톤(버전) 원본 목록. 실패하면 **빈 목록**이다.

    [중요] **버전은 프로젝트에 속한다** (`#652`) — 이 함수를 부르는 쪽은 언제나 어느
    프로젝트인지 말해야 한다. 종전에는 `meta` 가 이 조회를 `PROJECT_ID` 로 박아 두어,
    `ns` 작업장이 물으면 **`modularstage` 의 마일스톤 6개**가 돌아왔다(실측 2026-09-20).
    """
    try:
        got = _request("GET",
                       f"{(url or base_url()).rstrip('/')}/projects/{project}/versions.json",
                       key or api_key(), sender=sender)
    except Exception:                                        # noqa: BLE001
        return []
    return list((got or {}).get("versions") or [])


def create_version(name: str, *, project: str = PROJECT_ID, due_date: str = "",
                   description: str = "", status: str = "open", sharing: str = "none",
                   key: str = "", url: str = "", sender=None) -> dict:
    """마일스톤(버전)을 만든다. 반환: `{"id": int, "name": str}` 또는 `{"error": 사유}`.

    [중요] **원전에 없던 능력이다** (`#652`). 원전 `redmine_tracker` 는 버전을 **읽기만** 했고
    (`create_issue` 도 버전을 안 받았다) 사람이 웹 UI 에서 만드는 방식이었다. 우리가 여는 근거는
    `#303` 이 `fixed_version` 을 연 것과 **같다**: 요청자(`.33`)에게는 레드마인 키가 없고
    (키는 마스터의 컨테이너 DB 에만 있다) 마일스톤을 만들 유일한 길이 **웹 UI 를 사람이 여는
    것**뿐이면, 「항목·진행은 레드마인만」 규약이 사실상 지켜지지 않는다 — 실측이 그랬다:
    `ns` 이슈 24건 중 마일스톤이 붙은 것 **0건**.

    [중요] **같은 이름이 이미 있으면 만들지 않고 그 id 를 돌려준다** (`existing: True`).
    버전은 이름으로 참조되는데(`resolve_version_id` 가 부분 일치까지 허용한다) 동명이 둘이면
    **어느 것에 붙었는지 아무도 모른다.** 조용히 중복을 만드는 것이 여기서는 가장 비싸다.
    [주의] 이름 충돌 판정은 **정확 일치**다 — `resolve_version_id` 의 부분 일치를 쓰면
    「마일스톤 1」을 만들려는데 「마일스톤 10」이 있다고 거절한다.
    """
    nm = (name or "").strip()
    if not nm:
        return {"error": "마일스톤 이름이 비었다"}
    base = (url or base_url()).rstrip("/")
    k = key or api_key()
    if sender is None and not k:
        return {"error": "API 키가 없다 (`AX_REDMINE_API_KEY` 또는 컨테이너 DB, §10.1)"}
    if not (project or "").strip():
        return {"error": "project 가 비었다 — 버전은 프로젝트에 속한다"}
    if status not in ("open", "locked", "closed"):
        return {"error": f"status 는 open·locked·closed 중 하나다 — `{status}` 가 왔다"}
    # [중요] **설명 255자는 실측값이다** (2026-09-20, `#652`): 256자를 보내면 레드마인이
    #    `{"errors":["설명 은 너무 깁니다 (최대 255자 까지)"]}` 로 거절한다. 자르지 않고
    #    **거절한다** — 마일스톤 설명은 규약을 적는 자리라 조용히 잘리면 규약이 반쪽이 된다.
    #    [주의] 이름(60자)은 레드마인이 자르지 않고 받으므로 여기서도 건드리지 않는다.
    if len(description or "") > DESCRIPTION_MAX:
        return {"error": f"description 이 {len(description)}자다 — 레드마인 한계는 "
                         f"{DESCRIPTION_MAX}자다 (실측). 줄여서 다시 보내라"}

    for v in list_versions(project=project, key=k, url=base, sender=sender):
        if str(v.get("name", "")).strip() == nm:
            return {"id": v.get("id"), "name": nm, "existing": True,
                    "note": f"이미 있다 — `{project}` 의 마일스톤 `{nm}`. 새로 만들지 않았다"}

    ver: dict = {"name": nm[:60], "status": status, "sharing": sharing}
    if description:
        ver["description"] = description
    if (due_date or "").strip():
        # [주의] 형식이 틀리면 레드마인이 422 로 거절한다 — 여기서 **먼저** 말한다.
        #    깊은 곳의 `HTTP 422` 는 무엇이 틀렸는지 알려 주지 않는다(이 저장소 관례).
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due_date.strip()):
            return {"error": f"due_date 는 `YYYY-MM-DD` 다 — `{due_date}` 가 왔다"}
        ver["due_date"] = due_date.strip()

    try:
        got = _request("POST", f"{base}/projects/{project}/versions.json", k,
                       {"version": ver}, sender=sender)
    except urllib.error.HTTPError as e:
        # [주의] 404 는 「그 프로젝트가 없다」이고 403 은 「그 키에 권한이 없다」다 — 둘은
        #    사람이 할 일이 다르다. 코드만 흘리면 요청자가 고칠 근거가 없다.
        # 🔴 [중요] **422 는 레드마인이 사유를 본문에 담아 준다 — 버리지 않는다.**
        #    실측 2026-09-20: 설명 256자를 보냈더니 `HTTP 422` 만 돌려받아 무엇이 틀렸는지
        #    알 수 없었다. 본문에는 `{"errors":["설명 은 너무 깁니다 (최대 255자 까지)"]}`
        #    가 그대로 있었다. 이 함수의 독스트링이 *"깊은 곳의 HTTP 422 는 무엇이 틀렸는지
        #    알려 주지 않는다"* 고 적어 놓고 **정작 이 자리가 그러고 있었다.**
        hint = {404: f"레드마인에 `{project}` 프로젝트가 없다",
                403: "이 API 키에 버전 관리 권한이 없다"}.get(e.code, "")
        if not hint:
            hint = _http_error_reasons(e)
        return {"error": f"HTTP {e.code}" + (f" — {hint}" if hint else "")}
    except Exception as e:                                   # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}
    new_id = ((got or {}).get("version") or {}).get("id")
    if not new_id:
        return {"error": "생성 응답에 id 없음", "raw": got}
    return {"id": int(new_id), "name": nm, "project": project, "existing": False}


def update_version(name: str, *, project: str = PROJECT_ID, new_name: str = "",
                   description=None, due_date=None, status: str = "",
                   key: str = "", url: str = "", sender=None) -> dict:
    """마일스톤(버전)의 이름·설명·마감일을 고친다. 반환: `{"id", "name", "changed"}` 또는 error.

    🔴 [중요] **대상 해석은 `resolve_version_id` 를 쓰지 않는다 — 정확 일치다** (`#652`).
    그쪽은 부분 일치를 허용하는데(사람이 「마일스톤 6」만 친다) 그것은 **읽기·부착**의 편의다.
    이름을 **바꾸는** 자리에서 부분 일치를 허용하면 「마일스톤 1」을 고치려다 「마일스톤 10」을
    고친다. 잘못 붙은 것은 떼면 되지만 **잘못 바뀐 이름은 무엇이었는지 아무도 모른다.**
    같은 이유로 `create_version` 의 중복 판정도 정확 일치다.

    [중요] **못 찾으면 있는 이름을 같이 준다** — 요청자는 `redmine_meta` 로 목록을 보지만,
    거절 응답이 스스로 고칠 근거를 실어야 왕복이 준다(이 저장소의 거절 관례).

    [주의] `description`·`due_date` 는 **`None` 이면 안 바꾸고 `""` 이면 비운다.** 빈 문자열을
    「안 바꿈」으로 접으면 **지울 방법이 없어진다.**
    [주의] `status` 는 받되 기본은 빈 값(안 바꿈)이다 — 마일스톤을 잠그거나 닫는 것은
    사람의 결정이라 **호출자가 명시해야만** 움직인다.
    """
    cur = (name or "").strip()
    if not cur:
        return {"error": "고칠 마일스톤 이름이 비었다"}
    base = (url or base_url()).rstrip("/")
    k = key or api_key()
    if sender is None and not k:
        return {"error": "API 키가 없다 (`AX_REDMINE_API_KEY` 또는 컨테이너 DB, §10.1)"}
    if not (project or "").strip():
        return {"error": "project 가 비었다 — 버전은 프로젝트에 속한다"}

    vs = list_versions(project=project, key=k, url=base, sender=sender)
    target = next((v for v in vs if str(v.get("name", "")).strip() == cur), None)
    if target is None:
        names = [str(v.get("name", "")) for v in vs]
        return {"error": f"`{project}` 에 마일스톤 `{cur}` 이 없다 (정확히 일치해야 한다)",
                "available": names}

    ver: dict = {}
    changed = []
    nn = (new_name or "").strip()
    if nn and nn != cur:
        # [중요] 같은 이름이 이미 있으면 **바꾸지 않는다** — 레드마인도 422 로 막지만,
        #    여기서 먼저 말해야 호출자가 무엇과 부딪혔는지 안다.
        clash = next((v for v in vs if str(v.get("name", "")).strip() == nn), None)
        if clash is not None:
            return {"error": f"`{project}` 에 마일스톤 `{nn}` 이 이미 있다 (id {clash.get('id')}) "
                             "— 이름은 겹칠 수 없다"}
        ver["name"] = nn
        changed.append(f"name `{cur}` → `{nn}`")
    if description is not None:
        if len(description) > DESCRIPTION_MAX:
            return {"error": f"description 이 {len(description)}자다 — 레드마인 한계는 "
                             f"{DESCRIPTION_MAX}자다 (실측). 줄여서 다시 보내라"}
        ver["description"] = description
        changed.append("description" + (" 비움" if not description else ""))
    if due_date is not None:
        d = (due_date or "").strip()
        if d and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
            return {"error": f"due_date 는 `YYYY-MM-DD` 다 — `{due_date}` 가 왔다"}
        ver["due_date"] = d or None
        changed.append("due_date " + (d or "비움"))
    if status:
        if status not in ("open", "locked", "closed"):
            return {"error": f"status 는 open·locked·closed 중 하나다 — `{status}` 가 왔다"}
        ver["status"] = status
        changed.append(f"status → {status}")

    if not ver:
        return {"error": "바꿀 것이 없다 — new_name·description·due_date·status 중 하나는 줘야 한다",
                "id": target.get("id"), "name": cur}

    try:
        _request("PUT", f"{base}/versions/{int(target['id'])}.json", k, {"version": ver},
                 sender=sender)
    except urllib.error.HTTPError as e:
        hint = {404: f"버전 {target.get('id')} 가 없다 (경합?)",
                403: "이 API 키에 버전 관리 권한이 없다"}.get(e.code, "") or _http_error_reasons(e)
        return {"error": f"HTTP {e.code}" + (f" — {hint}" if hint else "")}
    except Exception as e:                                   # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}
    return {"id": int(target["id"]), "name": nn or cur, "project": project, "changed": changed}


def count_issues_in_version(version_id, *, project: str = PROJECT_ID, key: str = "",
                            url: str = "", sender=None) -> int:
    """그 마일스톤에 붙은 이슈 수 (**닫힌 것 포함**). 못 세면 `-1`.

    [중요] **`-1` 은 0 이 아니다.** 삭제 판정이 이 값을 쓰는데, 못 센 것을 0 으로 접으면
    **「붙은 게 없다」로 읽혀 지운다.** 미확인은 통과가 아니다(이 저장소의 관례).
    """
    try:
        got = _request("GET",
                       f"{(url or base_url()).rstrip('/')}/issues.json?project_id={project}"
                       f"&status_id=*&fixed_version_id={int(version_id)}&limit=1",
                       key or api_key(), sender=sender)
    except Exception:                                        # noqa: BLE001
        return -1
    n = (got or {}).get("total_count")
    return int(n) if isinstance(n, int) else -1


def delete_version(name: str, *, project: str = PROJECT_ID, confirm: bool = False,
                   key: str = "", url: str = "", sender=None) -> dict:
    """마일스톤(버전)을 지운다. **되돌릴 수 없다.**

    🔴 [중요] **`confirm=False` 가 기본이다** — 안 주면 **무엇이 지워질지만** 돌려주고
    지우지 않는다. `finalize_work`·`advance_work` 와 같은 관례다(사용자 결정 2026-09-04:
    승인 발화가 곧 트리거). 버전에는 이슈 같은 변경 이력이 **없어서** 지우고 나면 그것이
    무엇이었는지 남는 곳이 로그뿐이다.

    🔴 [중요] **붙은 이슈가 있으면 거절한다 — 레드마인이 이미 그런다(실측 2026-09-20).**
    그런데 그쪽의 `422` 는 **본문이 비어 있다.** 사유를 하나도 안 주므로 여기서 **먼저 세고
    먼저 말한다**: 몇 건이 걸려 있고 어떤 번호인지. [주의] 붙은 것을 **대신 떼어 주지
    않는다** — 어느 마일스톤으로 옮길지는 사람의 판단이고, 17건을 말없이 무버전으로
    떨구는 것이 이 일에서 가장 비싼 실수다.

    [주의] 대상 해석은 `update_version` 과 같은 **정확 일치**다. 지우는 자리에서 부분
    일치를 허용하면 「마일스톤 1」을 지우려다 「마일스톤 10」을 지운다.
    """
    cur = (name or "").strip()
    if not cur:
        return {"error": "지울 마일스톤 이름이 비었다"}
    base = (url or base_url()).rstrip("/")
    k = key or api_key()
    if sender is None and not k:
        return {"error": "API 키가 없다 (`AX_REDMINE_API_KEY` 또는 컨테이너 DB, §10.1)"}
    if not (project or "").strip():
        return {"error": "project 가 비었다 — 버전은 프로젝트에 속한다"}

    vs = list_versions(project=project, key=k, url=base, sender=sender)
    target = next((v for v in vs if str(v.get("name", "")).strip() == cur), None)
    if target is None:
        return {"error": f"`{project}` 에 마일스톤 `{cur}` 이 없다 (정확히 일치해야 한다)",
                "available": [str(v.get("name", "")) for v in vs]}
    vid = int(target["id"])

    n = count_issues_in_version(vid, project=project, key=k, url=base, sender=sender)
    if n < 0:
        return {"error": f"마일스톤 `{cur}` 에 붙은 이슈 수를 세지 못했다 — 세기 전에는 "
                         "지우지 않는다 (미확인은 통과가 아니다)", "id": vid}
    if n > 0:
        ids = []
        try:
            got = _request("GET", f"{base}/issues.json?project_id={project}&status_id=*"
                                  f"&fixed_version_id={vid}&limit=10", k, sender=sender)
            ids = [x.get("id") for x in (got or {}).get("issues") or []]
        except Exception:                                    # noqa: BLE001
            pass
        return {"error": f"마일스톤 `{cur}` 에 이슈 {n}건이 붙어 있어 지울 수 없다 "
                         "— 먼저 다른 마일스톤으로 옮기거나 떼어라 (여기서 대신 떼지 않는다)",
                "id": vid, "issue_count": n, "sample_issue_ids": ids}

    if not confirm:
        return {"id": vid, "name": cur, "project": project, "issue_count": 0,
                "confirm_required": True,
                "note": f"`{project}` 의 마일스톤 `{cur}` 을 지운다. 붙은 이슈 0건. "
                        "되돌릴 수 없다 — 지우려면 `confirm=true` 로 다시 불러라"}

    try:
        _request("DELETE", f"{base}/versions/{vid}.json", k, sender=sender)
    except urllib.error.HTTPError as e:
        # [주의] 실측: 붙은 이슈가 있을 때의 422 는 **본문이 비어 있다.** 위에서 세어 걸렀지만
        #    경합(세는 사이에 누가 붙임)이면 여기로 온다 — 그때도 빈 사유를 내보내지 않는다.
        hint = _http_error_reasons(e) or (
            "레드마인이 거절했다 (사유 본문이 비어 있다) — 보통 그 사이에 이슈가 붙었다는 뜻이다"
            if e.code == 422 else "")
        return {"error": f"HTTP {e.code}" + (f" — {hint}" if hint else ""), "id": vid}
    except Exception as e:                                   # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}", "id": vid}
    return {"id": vid, "name": cur, "project": project, "deleted": True}


def resolve_version_id(name: str, *, project: str = PROJECT_ID, key: str = "",
                       url: str = "", sender=None):
    """마일스톤(버전) **이름 → id**. 부분 일치를 허용한다 — 우리 버전명은
    *"마일스톤 6 — 개선·확장"* 처럼 길어서 사람이 `마일스톤 6` 만 쓴다(실측)."""
    if not name:
        return None
    vs = list_versions(project=project, key=key, url=url, sender=sender)
    for v in vs:                                             # 정확 일치 우선
        if str(v.get("name", "")).strip() == name.strip():
            return v.get("id")
    for v in vs:
        if name.strip() in str(v.get("name", "")):
            return v.get("id")
    return None


def meta(*, project: str = PROJECT_ID, key: str = "", url: str = "", sender=None) -> dict:
    """상태·트래커·우선순위·버전 카탈로그 (원전 `list_statuses`·`list_trackers` 자리).

    [중요] **한 번에 준다** — 원전은 도구 두 개였지만 절차는 늘 둘을 같이 쓴다
    (`update_issue` 전에 상태 이름을 확인하는 흐름). 나누면 왕복만 는다.

    🔴 [중요] **버전만 프로젝트 축을 탄다** (`#652`). 상태·트래커·우선순위는 레드마인 전역
    설정이라 프로젝트와 무관하지만 **버전은 프로젝트에 속한다.** 종전에는 이 한 줄이
    `PROJECT_ID` 로 박혀 있어서, `ns` 작업장의 `.33` 이 마일스톤을 물으면 **`modularstage` 의
    것 6개**가 왔고 자기 프로젝트의 1개는 안 보였다(실측 2026-09-20). 클라이언트는 그때도
    `project=` 를 보내고 있었다(`queue_api` 가 모든 GET 에 붙인다) — **받는 쪽이 없었다.**
    [주의] 그래서 응답에 `versions_project` 를 같이 싣는다: 「무엇을 봤는지 말한다」는
    `redmine/issues` 와 같은 관례다. 빈 목록이 「없다」인지 「남의 것을 봤다」인지 갈린다.
    """
    base = (url or base_url()).rstrip("/")
    k = key or api_key()
    if not k:
        return {"error": "레드마인 API 키를 찾지 못했다 — 마스터 컨테이너 DB 확인"}
    out: dict = {}
    for field, ep, arr in (("statuses", "issue_statuses.json", "issue_statuses"),
                           ("trackers", "trackers.json", "trackers"),
                           ("priorities", "enumerations/issue_priorities.json",
                            "issue_priorities")):
        try:
            got = _request("GET", f"{base}/{ep}", k, sender=sender)
            out[field] = [str(x.get("name", "")) for x in (got or {}).get(arr) or []]
        except Exception as e:                               # noqa: BLE001
            out[field] = []
            out.setdefault("errors", []).append(f"{field}: {type(e).__name__}")
    target = (project or "").strip() or PROJECT_ID
    out["versions_project"] = target          # [중요] 무엇을 봤는지 말한다
    out["versions"] = [{"name": v.get("name"), "status": v.get("status"),
                        "due_date": v.get("due_date")}
                       for v in list_versions(project=target, key=k, url=base, sender=sender)]
    # [중요] 닫힌 상태가 무엇인지 **말해 준다** — 우리 규약(「완료」만 닫힘, 「해결」은 열림)을
    #    도구 응답이 스스로 실어야 작업장 세션이 상태를 잘못 고르지 않는다.
    out["note"] = "닫힌 상태는 「완료」뿐이다 — 「해결」은 아직 열린 것으로 센다"
    return out


def link_commit(issue_id, commit_hash: str, message: str = "", *,
                key: str = "", url: str = "", sender=None) -> str:
    """커밋 해시를 이슈에 노트로 연결한다 (원전 `link_commit` 의 문구 형식 그대로).

    [주의] 새 능력이 아니라 **형식**이다 — `update_issue(notes=...)` 를 부르지만, 원전과 같은
    `커밋 연결: \\`<hash>\\`` 문장을 써야 이력을 나중에 한 규칙으로 훑을 수 있다.
    """
    h = (commit_hash or "").strip()
    if not h:
        return "[주의] 커밋 연결 건너뜀 — 해시가 비었다"
    lines = [f"커밋 연결: `{h}`"]
    if message:
        lines.append(message)
    return update_issue(issue_id, notes="\n".join(lines), key=key, url=url, sender=sender)


# ─────────────────────────────────────────
# 이슈 관계(blocks) — `#982` Wayfinder 지도
#
# 지도는 두 종류의 간선을 쓴다. **부모-자식은 이미 있다** — `parent_issue_id`(`#303`·`#754`)가
# 그 자리다. 없던 것은 **「무엇이 무엇을 막는가」(blocks)** 간선이라, Redmine REST 의 관계
# 엔드포인트(`/issues/<N>/relations.json` · `/relations/<id>.json`)를 여기 연다.
#
# 🔴 [중요] **방향을 거꾸로 읽기 쉽다.** Redmine 의 `blocks` 관계 한 줄은
#
#     {"issue_id": A, "issue_to_id": B, "relation_type": "blocks"}  =  A 가 B 를 막는다
#
# 이다 — B 는 A 가 끝나야 진행된다(B 쪽 화면에는 「blocked by A」로 보인다).
# `create_relation(A, B)` 도 같은 뜻이다: **첫 인자가 막는 쪽**, 둘째 인자가 막히는 쪽.
# [주의] 이슈 X 의 `relations.json` 은 X 가 **어느 쪽이든** 걸린 관계를 다 돌려준다 —
#    그래서 방향 판정은 `blocked_by`·`blocks_of` 가 `issue_id`/`issue_to_id` 로 한다.
#
# 오류 관례는 이 모듈 그대로다: **예외를 던지지 않고 사유를 돌려준다.** 키 값은 싣지 않는다.
# ─────────────────────────────────────────

# 이 지도가 쓰는 관계만 연다 — 나머지(duplicates·copied_to 등)는 쓸 자리가 없고,
# 잘못 고른 종류가 조용히 등록되면 지도가 거짓말을 한다.
RELATION_TYPES = ("blocks", "relates", "precedes")


def _relation_id(value):
    """양의 정수 이슈·관계 번호면 int, 아니면 None. [주의] bool 은 int 의 하위형이라 따로 막는다."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        n = int(value.strip())
        return n if n > 0 else None
    return None


def _relation_row(rel) -> dict:
    """관계 응답 한 건 → 지도가 쓰는 네 필드. 원본(`delay` 등)을 그대로 흘리지 않는다."""
    rel = rel if isinstance(rel, dict) else {}
    return {"id": rel.get("id"), "issue_id": rel.get("issue_id"),
            "issue_to_id": rel.get("issue_to_id"), "relation_type": rel.get("relation_type")}


def create_relation(issue_id, issue_to_id, *, relation_type: str = "blocks",
                    key: str = "", url: str = "", sender=None) -> dict:
    """관계 하나를 만든다. 🔴 **`issue_id` 가 `issue_to_id` 를 막는다**(blocks 일 때).

    반환: `{"ok": True, "relation": {id, issue_id, issue_to_id, relation_type}}`
    또는 `{"ok": False, "error": 사유}`.

    [중요] 입력이 틀리면 **요청을 보내지 않는다** — 모르는 종류 · 번호가 아닌 값 · 0 이하 ·
    자기 자신과의 관계. 레드마인도 422 로 막지만 그 전에 여기서 말하는 것이 이 모듈의 관례다.
    [중요] 422(이미 있음 · 순환 등)는 레드마인이 본문 `errors` 에 사유를 준다 — 버리지 않는다.
    """
    src, dst = _relation_id(issue_id), _relation_id(issue_to_id)
    if src is None or dst is None:
        return {"ok": False, "error": f"이슈 번호가 아니다 — issue_id={issue_id!r}, "
                                      f"issue_to_id={issue_to_id!r} (양의 정수여야 한다)"}
    if src == dst:
        return {"ok": False, "error": f"#{src} 를 자기 자신과 관계 지을 수 없다"}
    if relation_type not in RELATION_TYPES:
        return {"ok": False, "error": f"relation_type 은 {'·'.join(RELATION_TYPES)} 중 하나다 "
                                      f"— `{relation_type}` 가 왔다"}
    base = (url or base_url()).rstrip("/")
    k = key or api_key()
    if sender is None and not k:
        return {"ok": False, "error": "API 키가 없다 (`AX_REDMINE_API_KEY` 또는 컨테이너 DB, §10.1)"}
    payload = {"relation": {"issue_to_id": dst, "relation_type": relation_type}}
    try:
        got = _request("POST", f"{base}/issues/{src}/relations.json", k, payload, sender=sender)
    except urllib.error.HTTPError as e:
        hint = {404: f"#{src} 또는 #{dst} 가 없다",
                403: "이 API 키에 관계 관리 권한이 없다"}.get(e.code, "") or _http_error_reasons(e)
        if e.code == 422 and not hint:
            hint = "레드마인이 거절했다 (이미 있는 관계·순환 등, 사유 본문 없음)"
        return {"ok": False, "error": f"관계 생성 실패 #{src}→#{dst} — HTTP {e.code}"
                                      + (f" — {hint}" if hint else "")}
    except Exception as e:                                   # noqa: BLE001
        return {"ok": False, "error": f"관계 생성 실패 #{src}→#{dst} — {type(e).__name__}: {e}"}
    rel = (got or {}).get("relation") if isinstance(got, dict) else None
    if not isinstance(rel, dict) or rel.get("id") is None:
        return {"ok": False, "error": "관계 생성 응답에 relation/id 가 없다 — 반영됐을 수 있으므로 "
                                      f"`list_relations({src})` 로 확인"}
    row = _relation_row(rel)
    # 응답이 방향 필드를 생략해도 요청한 값으로 채운다 — 호출자는 늘 네 필드를 받는다
    row["issue_id"] = row["issue_id"] if row["issue_id"] is not None else src
    row["issue_to_id"] = row["issue_to_id"] if row["issue_to_id"] is not None else dst
    row["relation_type"] = row["relation_type"] or relation_type
    return {"ok": True, "relation": row}


def list_relations(issue_id, *, key: str = "", url: str = "", sender=None) -> dict:
    """이슈 하나에 걸린 관계 전부. 반환 `{"relations": [...]}` 또는 `{"error": 사유}`.

    [주의] 그 이슈가 **막는 쪽이든 막히는 쪽이든** 다 온다 — 방향은 `blocked_by`·`blocks_of` 로 가른다.
    """
    iid = _relation_id(issue_id)
    if iid is None:
        return {"error": f"이슈 번호가 아니다: {issue_id!r}"}
    base = (url or base_url()).rstrip("/")
    k = key or api_key()
    if sender is None and not k:
        return {"error": "레드마인 API 키를 찾지 못했다 — 마스터 컨테이너 DB 확인"}
    try:
        got = _request("GET", f"{base}/issues/{iid}/relations.json", k, sender=sender)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {"error": f"#{iid} 없음 (404)"}
        return {"error": f"레드마인 #{iid} 관계 조회 실패 — HTTP {e.code}"}
    except Exception as e:                                   # noqa: BLE001
        return {"error": f"레드마인 #{iid} 관계 조회 실패 — {type(e).__name__}: {e}"}
    rels = (got or {}).get("relations") if isinstance(got, dict) else None
    if not isinstance(rels, list):
        return {"error": f"레드마인 #{iid} 관계 응답에 relations 목록이 없다"}
    return {"relations": [_relation_row(r) for r in rels if isinstance(r, dict)]}


def delete_relation(relation_id, *, key: str = "", url: str = "", sender=None) -> dict:
    """관계 하나를 지운다(관계 번호 — 이슈 번호가 아니다). `{"ok": True}` 또는 `{"ok": False, "error"}`."""
    rid = _relation_id(relation_id)
    if rid is None:
        return {"ok": False, "error": f"관계 번호가 아니다: {relation_id!r}"}
    base = (url or base_url()).rstrip("/")
    k = key or api_key()
    if sender is None and not k:
        return {"ok": False, "error": "API 키가 없다 (`AX_REDMINE_API_KEY` 또는 컨테이너 DB, §10.1)"}
    try:
        _request("DELETE", f"{base}/relations/{rid}.json", k, sender=sender)
    except urllib.error.HTTPError as e:
        hint = {404: f"관계 {rid} 가 없다"}.get(e.code, "") or _http_error_reasons(e)
        return {"ok": False, "error": f"관계 {rid} 삭제 실패 — HTTP {e.code}"
                                      + (f" — {hint}" if hint else "")}
    except Exception as e:                                   # noqa: BLE001
        return {"ok": False, "error": f"관계 {rid} 삭제 실패 — {type(e).__name__}: {e}"}
    return {"ok": True}


def _blocks_edges(relations):
    for r in relations or []:
        if isinstance(r, dict) and r.get("relation_type") == "blocks":
            a, b = _relation_id(r.get("issue_id")), _relation_id(r.get("issue_to_id"))
            if a is not None and b is not None:
                yield a, b


def blocked_by(relations, issue_id) -> list:
    """`issue_id` 를 **막는** 이슈 번호들 (정렬·중복 제거). 순수 함수 — 요청하지 않는다.

    `blocks` 관계에서 `issue_to_id == issue_id` 인 줄의 `issue_id` 가 막는 쪽이다.
    """
    me = _relation_id(issue_id)
    return sorted({a for a, b in _blocks_edges(relations) if b == me}) if me else []


def blocks_of(relations, issue_id) -> list:
    """`issue_id` 가 **막는** 이슈 번호들 (정렬·중복 제거) — `blocked_by` 의 반대 방향."""
    me = _relation_id(issue_id)
    return sorted({b for a, b in _blocks_edges(relations) if a == me}) if me else []
