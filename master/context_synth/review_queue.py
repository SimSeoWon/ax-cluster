"""리뷰 큐 — 리뷰를 색인 스레드에서 떼어 낸다 (`#634` · 설계안 `docs/17-review-queue.md`).

사용자 확정 2026-09-19: *"단일 쓰레드에서 컨텍스트 생성과 리뷰를 동시에 하다 보니 리뷰의
퀄리티가 떨어진다"* · *"원자 단위는 커밋"*.

## [중요] 이 모듈이 닫는 것 — 색인 인라인 리뷰의 결함 넷

    ⓐ 리뷰 실패 = 영구 유실 (뒤에서 워터마크가 전진한다)
    ⓑ 색인이 상용 콜 240초를 기다린다
    ⓒ 형식 위반 파일이 재리뷰를 영구 차단 — 가드가 **파일 존재**로 판정했다
    ⓓ `todo` 가 비면 리뷰가 아예 안 돈다 + 재시도 회차엔 부분 파일 목록만 본다

핵심은 **판정 근거를 파일 존재에서 상태로 옮기는 것**이다. ⓒⓓ 가 거기서 닫힌다.

## [중요] 재시도 상한은 새 정책이 아니다 — 원전 값 + `revise.py` 의 기존 갈래

    ENV(실행파일 없음·PATH)      1 즉시 중단   `work/revise.py` ENV_MARKERS
    결정적(diff 못 읽음)          1 즉시 중단   `#615` 의 여섯 번째 갈래
    QUOTA(429·session limit)    카운트 미소비 · 지연 후 재큐
    일시적(응답 없음·타임아웃)     3            원전 `verifier.py:55` _DEFAULT_MAX_ATTEMPTS
    형식 위반(format_ok=False)    3            원전의 revise 정책
    대기(미러 미도착, `#880`)      12           회차당 1번(`drain` exclude) — 색인기 fetch 를 기다린다
    대기(범위 플랜, `#639`)        12           같은 갈래 — 범위 안 커밋 리뷰가 끝나기를 기다린다

🔴 실측이 이 배분을 받친다 — 카나리 `review-lost` 31행 중 **27건이 ENV, 3건이 결정적**이었다.
갈래 구분이 없어 결정적 실패를 계속 재시도한 결과다. 이 설계면 4행으로 줄었다.

[주의] **큐를 `reviews/` 안에 두지 않는다** — `plan_archive` 가 그 디렉토리를 `_archive/` 로
옮긴다(`fix_index` 가 번호를 경로 아닌 커밋에 묶은 것과 같은 이유).
[주의] 쓰는 쪽이 여럿이다(색인기·큐 소비자·8101) — 쓰기는 전부 `review_queue/.lock` 을 잡는다.
[중요] **깨진 큐를 빈 것으로 덮지 않는다** — 덮으면 대기 중인 항목이 조용히 사라진다.
못 읽으면 `ReviewQueueError` 로 멈춘다 (`fix_index` 와 같은 규약).

🔴 [중요] **주인 없는 `running` 은 회수한다** (`#749`, 사용자 결정 2026-10-05). 소비자가 끝나지
   못하면(systemd `TimeoutStartSec` · 재부팅 · OOM) 항목이 `running` 으로 남고, `claim` 은 `pending`
   만 집으므로 그 커밋 리뷰가 **조용히 영구 누락**됐다(실측 `075bbba2`, 15:45 시간 제한 종료).
   판정은 시간(리스)이 아니라 **사실**로 한다 — 소비자는 실행 내내 `.consumer.lock` 을 잡고,
   그 잠금을 얻은 소비자가 보는 `running` 은 살아 있는 주인이 없다(죽은 프로세스의 `flock` 은
   커널이 놓는다 — 이벤트 스풀 `consumer.lock` 과 같은 규약). 회수는 일시적 실패 한 번으로 센다 —
   매번 시간 제한에 걸리는 항목이 무한히 돌지 않고 상한(3)에서 `abandoned` 로 멈춘다.
"""
from __future__ import annotations

import fcntl
import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

QUEUE_DIRNAME = "review_queue"
QUEUE_NAME = "queue.json"
SCHEMA = 1

STATES = ("pending", "running", "done", "failed", "abandoned")
KINDS = ("commit", "scope", "range")  # range = 일감 시작~끝 (`#879`)

# ── 실패 갈래와 상한 ─────────────────────────────────────────────────────────
#
# [중요] 마커는 `work/revise.py` 에서 가져온다 — **같은 판정을 두 벌 두지 않는다.**
# 거기 주석이 근거를 갖고 있다(ENV: *"재시도는 토큰만 쓴다 — 첫 번째에 멈춘다"* ·
# QUOTA: *"한도가 공용 자원이라 조각을 죽이지 않는다"*).
ENV = "env"
DETERMINISTIC = "deterministic"
QUOTA = "quota"
TRANSIENT = "transient"
FORMAT = "format"
WAIT = "wait"           # `#880` — 입력이 아직 안 왔다(범위 끝 커밋이 미러에 없음). 회차당 1번 · 상한 12
AUTH = "auth"           # `#1072` — 리뷰어 로그인 만료. 재시도로 낫지 않고 사람이 재로그인해야 한다

MAX_ATTEMPTS = {
    ENV: 1,             # 재시도는 토큰만 쓴다
    DETERMINISTIC: 1,   # 몇 번을 돌려도 같다
    TRANSIENT: 3,       # 원전 _DEFAULT_MAX_ATTEMPTS
    FORMAT: 3,
    # `#880` (사용자 결정 2026-11-03) — 색인기 fetch 는 push 뒤 27분이 걸린 적이 있다(23:13→23:40).
    #    회차(약 10분)당 1번이므로 12 ≈ 2시간. 끝내 안 오는 커밋(강제 push 등)도 언젠가 종결된다.
    WAIT: 12,
    # QUOTA·AUTH 는 여기 없다 — 시도 횟수를 소비하지 않는다 (아래 `keeps_attempts`)
}

# 🔴 `#1072` — 리뷰어 인증 만료 표지. 실측 문구 그대로다(2026-11-29):
#    agy   「Error: Please sign in to view available models. Launch the CLI without arguments to sign in.」
#          (리뷰 큐 이력 61건 · 11-17·25·26·27·29 — 전부 transient 로 3회를 태우고 14건이 abandoned)
#    codex 「unexpected status 401 Unauthorized: Missing bearer or basic authentication in header」
#          (빈 CODEX_HOME 으로 codex exec 를 돌려 얻은 로그아웃 문구)
#    [중요] 공용 `work/revise.AUTH_MARKERS` 에 넣지 않는다 — 그 목록은 runner(Claude 인증 캐시 무효화)·
#    workmodel(조각 실패 종류)이 Claude OAuth 뜻으로 쓴다. `#847` model cooldown 과 같은 리뷰 큐 로컬 규칙이다.
#    항목 하나는 「전부 들어 있어야 하는」 문구 묶음이다(401 한 단어로는 판정하지 않는다).
REVIEWER_AUTH_MARKERS = (
    ("agy", ("Please sign in",)),
    ("codex", ("401 Unauthorized", "Missing bearer")),
)
AUTH_HOLD_ENV = "AX_REVIEW_AUTH_HOLD"       # 검사가 상태 파일 위치를 바꿔 끼운다
AUTH_HOLD_DEFAULT = Path.home() / ".cache" / "ax-review-queue" / "auth_hold.json"

# 결정적 실패 — 재시도가 의미 없는 사유. 실측 3건이 전부 이 문구였다.
DETERMINISTIC_MARKERS = (
    "diff 를 읽지 못했다",
    "diff를 읽지 못했다",
    "커밋을 찾지 못했다",
    "unknown revision",
    "bad object",
    "범위 대상을 해석하지 못했다",   # scope_plan.run_scope (`#639`) — 잘못된 대상·범위에 소스 없음
)


WAIT_MARKERS = (
    "미러에 아직 없다",       # review_runner.run_range — 범위 끝 커밋이 색인기 fetch 전
    "커밋 리뷰를 기다린다",   # scope_plan.run_scope (`#639`) — 범위 안 커밋 리뷰가 아직 안 끝났다
)


class ReviewQueueError(RuntimeError):
    """사람에게 보고하고 멈출 사유. [중요] 깨진 큐를 덮지 않는다."""


def classify(why: str) -> str:
    """실패 사유 문자열을 갈래로 가른다.

    [중요] **ENV·QUOTA 판정은 `work/revise.py` 의 마커를 그대로 쓴다.** 같은 판정을 두 벌
    두면 한쪽만 고쳐져 갈라진다(`#285` 가 「응답 없음」으로 PATH 를 감춘 것과 같은 병).
    """
    from ..work import revise as _rv
    text = why or ""
    low = text.lower()
    if auth_reviewer(text):
        return AUTH
    # `#1114` — 마커 단순 비교는 사유 속 커밋 해시의 `429` 를 한도로 읽었다. 판정 자체를 공용 함수에 맡긴다.
    if _rv.quota_exhausted([text]):
        return QUOTA
    # 🔴 `#847` — agy 쿨다운(`agy_models`: 「<모델>: model cooldown Ns」)은 호출 **전에** 막힌 것이고
    #    쿨다운은 실제 소진에서만 걸린다(`#845`). 공용 마커에 넣으면 레인·작업 조각 동작이 바뀌어
    #    (사용자 결정 (가)) 리뷰 큐에만 둔다 — 아래 `실행파일 없음` 과 같은 로컬 규칙이다.
    if "model cooldown" in low:
        return QUOTA
    if any(m.lower() in low for m in _rv.ENV_MARKERS):
        return ENV
    # PATH·실행파일 부재는 `#285` 가 남긴 우리 쪽 문구다 — 환경 실패다.
    if "실행파일 없음" in text or "PATH 미등록" in text:
        return ENV
    if any(m in text for m in WAIT_MARKERS):
        return WAIT
    if any(m in text for m in DETERMINISTIC_MARKERS):
        return DETERMINISTIC
    return TRANSIENT


def auth_reviewer(why: str) -> str:
    """`#1072` 실패 사유가 리뷰어 인증 만료면 그 리뷰어(`agy`·`codex`), 아니면 빈 문자열."""
    text = why or ""
    for reviewer, needles in REVIEWER_AUTH_MARKERS:
        if all(n in text for n in needles):
            return reviewer
    return ""


def is_quota(kind: str) -> bool:
    """한도 소진은 시도 횟수를 **소비하지 않는다** — 지연 후 재큐."""
    return kind == QUOTA


def keeps_attempts(kind: str) -> bool:
    """시도 횟수를 소비하지 않는 갈래 — 한도 소진(공용 자원)과 인증 만료(사람이 재로그인할 때까지 대기)."""
    return kind in (QUOTA, AUTH)


# ── `#1072` 인증 대기 상태 파일 — 입력 훅(`prompt_ledger`)이 읽어 사람에게 사실 한 줄을 싣는다 ─────

def auth_hold_path() -> Path:
    import os
    return Path(os.environ.get(AUTH_HOLD_ENV) or AUTH_HOLD_DEFAULT)


def read_auth_hold() -> dict:
    """없거나 깨졌으면 `{}` — 알림 보조 파일이라 큐 판정에 쓰지 않는다."""
    try:
        data = json.loads(auth_hold_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_auth_hold(hold: dict, log) -> None:
    f = auth_hold_path()
    try:
        if not hold.get("reviewers"):
            if f.exists():
                f.unlink()
                log(f"[리뷰큐] 인증 대기 해제 — 상태 파일 삭제 {f}")
            return
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(hold, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(f)
    except OSError as e:
        log(f"[리뷰큐] [주의] 인증 대기 상태 파일을 쓰지 못했다 — {type(e).__name__}: {e}")


def _auth_waiting(data: dict, reviewer: str) -> int:
    return sum(1 for x in data["items"] if x.get("state") == "pending" and x.get("last_kind") == AUTH
               and auth_reviewer(x.get("last_why") or "") == reviewer)


def _note_auth(data: dict, reviewer: str, why: str, log) -> None:
    hold = read_auth_hold()
    rows = hold.setdefault("reviewers", {})
    row = rows.setdefault(reviewer, {"first_at": _now()})
    row.update(last_at=_now(), waiting=_auth_waiting(data, reviewer), why=(why or "")[-200:])
    _write_auth_hold(hold, log)


def note_auth(root, reviewer: str, why: str, *, logf=None) -> None:
    """`#1072` 러너가 대체 리뷰어로 넘기기 전에 부른다 — 대체가 성공해도 사람은 그 리뷰어가 만료된 걸 알아야 한다."""
    try:
        data = _read(root)
    except ReviewQueueError:
        data = {"items": []}
    _note_auth(data, reviewer, why, logf or (lambda m: None))


def clear_auth(reviewer: str, *, logf=None) -> bool:
    """그 리뷰어로 리뷰가 성공하면 부른다 — 인증이 돌아왔다. 지운 것이 있으면 True."""
    log = logf or (lambda m: None)
    hold = read_auth_hold()
    if reviewer not in (hold.get("reviewers") or {}):
        return False
    del hold["reviewers"][reviewer]
    log(f"[리뷰큐] {reviewer} 인증 회복 — 성공 리뷰 확인")
    _write_auth_hold(hold, log)
    return True


def cap(kind: str) -> int:
    return MAX_ATTEMPTS.get(kind, MAX_ATTEMPTS[TRANSIENT])


# ── 저장 ────────────────────────────────────────────────────────────────────

def queue_dir(root) -> Path:
    return Path(root) / QUEUE_DIRNAME


def queue_path(root) -> Path:
    return queue_dir(root) / QUEUE_NAME


@contextmanager
def _locked(root):
    d = queue_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    with open(d / ".lock", "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _read(root) -> dict:
    """[중요] 없으면 빈 큐, **깨졌으면 예외.** 덮으면 대기 항목이 조용히 사라진다."""
    f = queue_path(root)
    if not f.is_file():
        return {"schema": SCHEMA, "items": []}
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise ReviewQueueError(
            f"리뷰 큐를 읽지 못했다 ({type(e).__name__}) — 빈 것으로 덮지 않는다: {f}") from e
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise ReviewQueueError(f"리뷰 큐 형식이 아니다 — 덮지 않는다: {f}")
    return data


def _write(root, data: dict) -> None:
    """원자적 교체 — 쓰다 죽어도 반쪽 파일이 남지 않는다."""
    f = queue_path(root)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, f)


@contextmanager
def consumer_lock(root):
    """소비자 단일 실행 잠금(비차단). 얻으면 True, 다른 소비자가 돌고 있으면 False 를 내준다.

    [주의] 쓰기 잠금(`.lock`)과 다르다 — 그것은 한 번의 읽고-쓰기만 감싸고, 이것은 소비자
    **실행 전체**를 감싼다. 프로세스가 죽으면 커널이 놓으므로 스테일 잠금이 남지 않는다.
    """
    d = queue_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    fd = os.open(d / ".consumer.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


ORPHAN_WHY = "소비자가 끝나지 못했다 — 주인 없는 running 회수 (시간 제한·재부팅 등)"


def reclaim_orphans(root, *, logf=None) -> list:
    """주인 없는 `running` 을 일시적 실패 한 번으로 돌린다. 반환: 회수한 항목들.

    [중요] **`consumer_lock` 을 쥔 소비자만 부른다** — 그래야 `running` 의 주인이 없다는 것이
    사실이 된다. 판정·상한은 `finish` 의 것을 그대로 쓴다(같은 판정을 두 벌 두지 않는다).
    """
    log = logf or (lambda m: None)
    orphans = [it["id"] for it in items(root, state="running")]
    out = []
    for iid in orphans:
        it = finish(root, iid, ok=False, why=ORPHAN_WHY, logf=log)
        log(f"[리뷰큐] 회수 {_short(it['key'])} running → {it['state']} "
            f"(시도 {it.get('attempts')}/{cap(it.get('last_kind') or TRANSIENT)})")
        out.append(it)
    return out


def _short(key: str) -> str:
    """로그용 짧은 키 — 범위(`a..b`)는 양 끝을 8자씩 보인다(앞 12자면 끝이 안 보인다)."""
    base, sep, end = (key or "").partition("..")
    return f"{base[:8]}..{end[:8]}" if sep else (key or "")[:12]


def item_id(kind: str, key: str) -> str:
    """큐 항목 id — `<kind>:<key>`."""
    return f"{kind}:{key}"


# #917(R240-1·2): 다른 모듈이 부르는 공개 이름. 밑줄 이름은 모듈 안 호출부를 위한 별칭으로 남긴다.
_item_id = item_id


# ── 공개 API ────────────────────────────────────────────────────────────────

def enqueue(root, *, kind: str = "commit", key: str = "", files=None,
            requester: str = "", priority: int = 0, meta: dict | None = None,
            logf=None) -> dict:
    """항목을 등재한다. **이미 있으면 그대로 둔다**(커밋당 리뷰 한 번).

    `kind="commit"` 이면 `key` 는 커밋 해시, `kind="scope"` 면 대상(디렉토리·도메인)이다.
    `kind="range"`(`#879`) 면 `key` 는 `<시작>..<끝>` 전체 해시이고 `meta` 에 `issue_id`·`base`·`end`
    가 실린다 — 소비자가 리뷰 뒤 그 일감에 노트를 남긴다. 그 둘이 없으면 거절한다.
    `priority` 가 크면 먼저 꺼낸다 — 사람 요청(`#638`)이 자동 등재보다 앞선다.

    [중요] **등재는 파일 쓰기 한 번이다** — 색인 경로에서 불려도 LLM 을 기다리지 않는다(ⓑ).
    [중요] 종결된 항목(`done`)이 있으면 다시 넣지 않는다. 그러나 `abandoned`·`failed` 는
    **다시 넣을 수 있다** — 사람이 요청 창구로 부르는 복구 경로가 그것이다(`#638`).
    """
    log = logf or (lambda m: None)
    if kind not in KINDS:
        raise ReviewQueueError(f"알 수 없는 kind: {kind}")
    if not key:
        raise ReviewQueueError("key 가 비었다")
    meta = dict(meta or {})
    if kind == "range":
        base, _, end = key.partition("..")
        if not (base and end) or meta.get("base") != base or meta.get("end") != end \
                or not str(meta.get("issue_id") or "").isdigit():
            raise ReviewQueueError("range 항목은 key=<시작>..<끝> 과 meta(issue_id·base·end)가 맞아야 한다")
    iid = _item_id(kind, key)
    with _locked(root):
        data = _read(root)
        for it in data["items"]:
            if it.get("id") == iid and it.get("state") in ("pending", "running", "done"):
                log(f"[리뷰큐] 등재 생략 {iid} — 이미 {it.get('state')}")
                return it
        # 재등재: 종전 실패 항목은 자리를 비켜 준다
        data["items"] = [it for it in data["items"] if it.get("id") != iid]
        item = {
            "id": iid, "kind": kind, "key": key,
            "files": list(files or []),
            "state": "pending", "attempts": 0,
            "requester": requester, "priority": int(priority),
            "created_at": _now(), "updated_at": _now(),
            "last_kind": "", "last_why": "", "history": [],
        }
        if meta:
            item["meta"] = meta
        data["items"].append(item)
        _write(root, data)
    log(f"[리뷰큐] 등재 {kind}={_short(key)} 파일 {len(item['files'])}건"
        + (f" 요청자={requester}" if requester else ""))
    return item


def claim(root, *, exclude=(), logf=None) -> dict | None:
    """`pending` 하나를 `running` 으로 바꿔 돌려준다. 없으면 `None`.

    우선순위 → 등재 순. [중요] **잠금 안에서 상태를 바꾼다** — 두 소비자가 같은 항목을
    집으면 리뷰가 두 번 난다(2026-09-13 NS 에서 같은 커밋 리뷰 150개가 났던 사고의 결).
    `exclude`(`#880`) — 이 id 들은 꺼내지 않는다. `drain` 이 **이번 회차에 이미 꺼낸 항목**을 넘긴다:
    실패해 `pending` 으로 돌아간 항목은 우선순위가 그대로라 곧바로 다시 1순위가 되고, LLM 없이
    즉시 끝나는 실패(미러 미도착 등)는 한 회차에 상한을 다 써 버렸다(실측 2026-11-03 23:37, 수 초에 3/3).
    """
    log = logf or (lambda m: None)
    skip = set(exclude or ())
    with _locked(root):
        data = _read(root)
        cands = [it for it in data["items"]
                 if it.get("state") == "pending" and it.get("id") not in skip]
        if not cands:
            return None
        cands.sort(key=lambda it: (-int(it.get("priority") or 0), it.get("created_at") or ""))
        it = cands[0]
        it["state"] = "running"
        it["attempts"] = int(it.get("attempts") or 0) + 1
        it["updated_at"] = _now()
        _write(root, data)
    limit = cap(it.get("last_kind") or TRANSIENT)
    log(f"[리뷰큐] 꺼냄 {it['kind']}={_short(it['key'])} 시도 {it['attempts']}/{limit}")
    return it


def finish(root, item_id: str, *, ok: bool, why: str = "", note: str = "",
           logf=None) -> dict:
    """한 회차의 결과를 적는다.

    성공이면 `done`. 실패면 **갈래를 가려** 상한과 비교한다:

        QUOTA        시도 횟수를 되돌리고 `pending` 으로 — 한도는 공용 자원이다
        상한 도달     `abandoned` — 사람에게 넘긴다 (요청 창구가 복구 경로)
        그 외        `pending` 으로 되돌려 다음 회차가 집는다
    """
    log = logf or (lambda m: None)
    with _locked(root):
        data = _read(root)
        it = next((x for x in data["items"] if x.get("id") == item_id), None)
        if it is None:
            raise ReviewQueueError(f"큐에 없는 항목: {item_id}")
        it["updated_at"] = _now()
        if ok:
            it["state"] = "done"
            it["last_kind"] = ""
            it["last_why"] = ""
            it["history"].append({"at": _now(), "result": "done", "note": note})
            _write(root, data)
            log(f"[리뷰큐] 완료 {it['kind']}={_short(it['key'])}" + (f" — {note}" if note else ""))
            return it

        k = classify(why)
        it["last_kind"] = k
        it["last_why"] = why
        it["history"].append({"at": _now(), "result": "failed", "kind": k, "why": why})
        if keeps_attempts(k):
            # [중요] 횟수를 되돌린다 — 한도 소진·인증 만료는 이 항목의 잘못이 아니다.
            it["attempts"] = max(0, int(it.get("attempts") or 1) - 1)
            it["state"] = "pending"
            _write(root, data)
            if k == AUTH:
                who = auth_reviewer(why)
                _note_auth(data, who, why, log)
                log(f"[리뷰큐] 인증 만료 — {who} · {_short(it['key'])} 시도 미소비 · 대기 유지(재로그인은 사람 몫)")
            else:
                log(f"[리뷰큐] 한도 — {_short(it['key'])} 시도 미소비 · 재큐 ({why[:60]})")
            return it
        limit = cap(k)
        if int(it.get("attempts") or 0) >= limit:
            it["state"] = "abandoned"
            _write(root, data)
            log(f"[리뷰큐] 포기 {_short(it['key'])} 갈래={k} 상한 {limit} 초과 — {why[:70]}")
            return it
        it["state"] = "pending"
        _write(root, data)
    log(f"[리뷰큐] 실패 {_short(it['key'])} 시도 {it['attempts']}/{limit} 갈래={k} — {why[:70]}")
    return it


def set_meta(root, item_id: str, **kv) -> dict:
    """항목의 `meta` 에 값을 더한다 — 범위 리뷰의 일감 노트 상태(`#879` T4)가 쓴다. 상태는 안 바꾼다."""
    with _locked(root):
        data = _read(root)
        it = next((x for x in data["items"] if x.get("id") == item_id), None)
        if it is None:
            raise ReviewQueueError(f"큐에 없는 항목: {item_id}")
        it.setdefault("meta", {}).update(kv)
        it["updated_at"] = _now()
        _write(root, data)
        return it


def set_priority(root, item_id: str, priority: int, *, meta: dict | None = None,
                 logf=None) -> dict:
    """항목의 우선순위를 **올리기만** 하고 `meta` 를 합친다 (`#884` T2). 상태는 안 바꾼다.

    일감 마감에 등록된 해시의 커밋 리뷰를 사람 요청과 같은 10 으로 올리는 자리다 — 색인기가
    먼저 0 으로 넣은 항목도 앞으로 당긴다. [중요] **낮추지 않는다** — 사람 요청(10)으로 들어온
    항목을 다른 경로가 0 으로 끌어내리면 `#638` 의 약속이 깨진다. 같거나 낮은 값이면 우선순위는
    그대로 두고 `meta` 만 합친다. 없는 항목은 `ReviewQueueError`.
    """
    log = logf or (lambda m: None)
    want = int(priority)
    with _locked(root):
        data = _read(root)
        it = next((x for x in data["items"] if x.get("id") == item_id), None)
        if it is None:
            raise ReviewQueueError(f"큐에 없는 항목: {item_id}")
        cur = int(it.get("priority") or 0)
        if want > cur:
            it["priority"] = want
        if meta:
            it.setdefault("meta", {}).update(meta)
        it["updated_at"] = _now()
        _write(root, data)
    log(f"[리뷰큐] 우선순위 {_short(it['key'])} {cur}→{it['priority']}"
        + ("" if want > cur else f" (요청 {want} — 낮추지 않는다)")
        + (f" · meta {sorted(meta)}" if meta else ""))
    return it


def counts(root) -> dict:
    """상태별 건수. 읽기만 한다."""
    data = _read(root)
    out = {s: 0 for s in STATES}
    for it in data["items"]:
        s = it.get("state")
        if s in out:
            out[s] += 1
    return out


def items(root, *, state: str = "") -> list:
    data = _read(root)
    return [it for it in data["items"] if not state or it.get("state") == state]


def auth_abandoned(data: dict) -> list:
    """`#1072` 인증 만료로만 포기된 항목 — 실패 이력이 전부 리뷰어 인증 만료 문구다(갈래 기록과 무관하게 다시 판정)."""
    out = []
    for it in data["items"]:
        if it.get("state") != "abandoned":
            continue
        fails = [h for h in it.get("history") or () if h.get("result") == "failed"]
        if fails and all(auth_reviewer(h.get("why") or "") for h in fails):
            out.append(it)
    return out


AGY_POLICY_MARKER = "agy model policy"     # #1320 — agy_models 가 호출 전에 거절한 실패
# #1320 D2 — 되살리는 것은 2026-12-19 agy 1.6.1 표시명 거절뿐이다. 같은 접두의 다른 정책 실패
#    (2026-12-01~03 「absent from agy models」 등)는 사용자가 고르지 않았다.
AGY_LABEL_MARKER = "non-Neon catalog label"


def agy_policy_abandoned(data: dict) -> list:
    """`#1320` agy 1.6.1 표시명 거절로만 포기된 항목 — 실패 이력이 전부 그 정책 문구다."""
    out = []
    for it in data["items"]:
        if it.get("state") != "abandoned":
            continue
        fails = [h for h in it.get("history") or () if h.get("result") == "failed"]
        # 인증 만료 실문구도 같은 접두(agy models 단계 실패)를 단다 — 그건 revive-auth 몫이다
        # 쿼터 소진(시도 소비 없음)이 앞에 섞인 항목도 같은 묶음이다 — 둘 다 #1320 D1 대체 사유다
        whys = [h.get("why") or "" for h in fails]
        label = [w for w in whys if AGY_LABEL_MARKER in w and not auth_reviewer(w)]
        if label and all(w in label or classify(w) == QUOTA for w in whys):
            out.append(it)
    return out


def revive_auth(root, *, confirm: bool = False, logf=None) -> dict:
    """`#1072` 인증 만료로만 포기된 항목을 `pending`·시도 0 으로 되돌린다. 기본은 미리보기(쓰기 0).

    다른 갈래가 하나라도 섞인 항목은 건드리지 않는다 — 그건 인증이 아니라 그 항목의 문제일 수 있다.
    """
    return _revive(root, auth_abandoned, "#1072 인증 만료로만 포기된 항목을 되살렸다",
                   "인증 만료 포기", confirm=confirm, logf=logf)


def revive_agy_policy(root, *, confirm: bool = False, logf=None) -> dict:
    """`#1320` agy 모델 정책 실패로만 포기된 항목을 되살린다. 기본은 미리보기(쓰기 0)."""
    return _revive(root, agy_policy_abandoned, "#1320 agy 모델 정책 실패로만 포기된 항목을 되살렸다",
                   "agy 모델 정책 실패 포기", confirm=confirm, logf=logf)


def _revive(root, pick, note: str, what: str, *, confirm: bool, logf) -> dict:
    """Move picked abandoned items back to pending with zero attempts; preview by default."""
    log = logf or (lambda m: None)
    with _locked(root):
        data = _read(root)
        picked = pick(data)
        rows = [{"id": it["id"], "kind": it.get("kind"), "key": it.get("key"),
                 "fails": len([h for h in it.get("history") or () if h.get("result") == "failed"]),
                 "updated_at": it.get("updated_at")} for it in picked]
        if confirm and picked:
            for it in picked:
                it["state"], it["attempts"], it["last_kind"], it["last_why"] = "pending", 0, "", ""
                it["updated_at"] = _now()
                it["history"].append({"at": _now(), "result": "revived", "note": note})
            _write(root, data)
    log(f"[리뷰큐] {what} 되살리기 {'적용' if confirm else '미리보기'} — {len(rows)}건"
        + "".join(f"\n  {r['kind']}={_short(str(r['key']))} 실패 {r['fails']}회" for r in rows))
    return {"ok": True, "confirmed": confirm, "items": rows}


def _main(argv=None) -> int:
    """사람용 표면: `python -m master.context_synth.review_queue revive-auth|revive-agy-policy [--project P] [--confirm]`."""
    import argparse
    import sys

    from ..context_search.paths import resolve

    ap = argparse.ArgumentParser(prog="python -m master.context_synth.review_queue")
    ap.add_argument("op", choices=("revive-auth", "revive-agy-policy", "auth-hold"))
    ap.add_argument("--project", default="AXCluster")
    ap.add_argument("--confirm", action="store_true")
    a = ap.parse_args(argv)
    if a.op == "auth-hold":
        print(json.dumps(read_auth_hold(), ensure_ascii=False, indent=1))
        return 0
    revive = revive_agy_policy if a.op == "revive-agy-policy" else revive_auth
    out = revive(resolve(a.project).root, confirm=a.confirm,
                      logf=lambda m: print(m, file=sys.stderr, flush=True))
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    import sys as _sys
    _sys.exit(_main())
