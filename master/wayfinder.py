"""Wayfinder — Root 일감 본문의 지도로 탐색형 작업을 굴린다 (`#982` T4).

    create_map(root_id, destination, nodes, confirm=False)   미리보기 → 동의 뒤 노드 일감·관계·지도 등록
    load(root_id) / check(root_id) / frontier(root_id)       읽기만 한다
    sync(root_id, closed_node=None)                           노드 마감 반영 → 상태 재계산 → 바뀌었을 때만 쓰기
    on_node_closed(issue_id)                                  노드 표지가 있으면 그 Root 로 sync
    propose_node(..., graduates=) → register_node(..., user_answer)
                                                              새 노드 제안(쓰기 0) → 동의 뒤 등록 (안개 졸업 포함, `#1000` T1)
    propose_edit(root_id, op, …) → apply_edit(..., user_answer)
                                                              안개·범위 밖·목적지 편집 제안(쓰기 0) → 동의 뒤 적용 (`#1000` T2)
                                                              노드 → 범위 밖(`node_out`)도 같은 쌍이다 (`#1000` T3)
    claim / mark_verified / close_root                        선점 · 재검증 완료 · Root 마감(사람 게이트)
    write_verdict(node_id, rows)                              바닥 쪽 프리필 노드 본문의 판정표 쓰기 (`#1174`)

[중요] **지도 영역이 기록이고 Redmine 부모·관계는 그 보이는 사본이다.** 둘이 어긋나면 고쳐 쓰지
않고 차이 목록과 함께 거절한다(`check`). 쓰는 경로(`sync`·`register_node`)는 먼저 대조한다.
🔴 [중요] **Redmine 에서 노드는 모두 Root 의 직속 하위 일감이다 — 파생 트리(「부모」 칸)는 지도에만 있다**
(`#982` T7 실측 2026-11-18, 사용자 결정). 파생 트리를 Redmine 부모-자식으로 옮겼더니 두 번 막혔다:
① 조상-후손 사이 `blocks` 를 422 로 거절(「일감은 하위 일감과 연결할 수 없습니다」, #986→#987) ·
② **열린 하위 일감이 있는 부모는 닫히지 않는다**(#990 「완료」 요청 → 실제 「신규」, 자식 #991). 파생 트리에서는
부모가 먼저 끝나야 하므로 ②가 근본 충돌이다. Redmine 의 부모-자식은 「범위가 품는다」이지 「앞선 일에서 파생됐다」가
아니다. 그래서 Redmine 부모 = Root, 선행은 **전부** 형제 사이 `blocks` 로 건다. 재검증 B·Frontier 는 지도 기준 그대로다.
[중요] **간선 방향** — 지도의 선행 `B.deps = [A]` 는 Redmine 관계 `create_relation(A, B)`(= A 가 B 를
막는다)다. `check` 는 `blocked_by(list_relations(B), B) == sorted(B.deps)` 로 대조한다.
[중요] **제안은 아무것도 쓰지 않는다** — `create_map(confirm=False)`·`propose_node` 는 Redmine 읽기만
한다. 등록·마감은 사용자 답(`user_answer`)이 있어야 돈다.
[중요] **안개는 지도 생성 뒤에도 바뀐다** (`#1000`) — 졸업(새 노드로 옮김)·해소·범위 밖 이동·추가와
목적지·범위 밖 편집은 모두 제안(쓰기 0) → 사용자 답 → 적용이다. 결정 근거와 전·후는 **Root 노트에만** 남는다
(지도 형식은 그대로, 사용자 결정 A). 적용은 **지금 지도로 다시 계산한다** — 대상이 사라졌으면 쓰지 않고 거절.
[중요] **노드 → 범위 밖(`node_out`)은 관계를 먼저 지우고 지도를 쓴 뒤 노드를 닫는다** (`#1000` T3).
열린 선행에 막힌 일감은 Redmine 이 닫지 않는다(실측 #982 — #992 가 닫힐 때까지 #993 이 「신규」) — 그래서
그 노드에 걸린 관계를 전부 지운 뒤에 닫는다. 파생 자식이 있는 노드와 이미 완료된 노드는 제안 때 거절한다.
[중요] **LLM 0** — 중복 후보는 제목+요약의 정규화 토큰 겹침(Jaccard)으로 점수만 낸다. 판정은 사람 몫.
[중요] **모든 쓰기와 거절은 로그 한 줄을 남긴다** — `logf`(기본 stderr `[wayfinder] …`)로 흘리고
결과 dict 의 `"log"` 에도 담는다.

Redmine 접근은 `rm` 포트 하나다(기본 `master.redmine` 모듈). 대역은 `get_issue`·`update_issue`·
`create_issue`·`create_relation`·`list_relations`·`delete_relation` 을 같은 모양으로 구현하면 된다.

규칙 거절은 `{"ok": False, "refused": True, "why": …}` 로 돌려주고, 입력 형식 오류는 `WayfinderError`,
Redmine 읽기 실패는 `WayfinderTransportError` 로 올린다. 쓰기 도중 실패는 되돌리지 않고
`{"ok": False, "step": …, "created": […], "why": …}` 로 이미 생긴 것을 알린다.
[주의] 읽고-고치고-쓰는 사이에 사람이 Root 본문을 고치면 그 수정은 덮인다(Redmine 에 조건부 갱신이
없다) — `plan_tools` 와 같은 전제다.
"""
from __future__ import annotations

import copy
import fcntl
import functools
import inspect
import re
import sys
import threading
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from master import compare_block as CB
from master import map_block as MB
from master import map_diagram as MD
from master import tickets as TK

DONE = "완료"
FRONTIER = "Frontier"
WORKING = "작업중"
BLOCKED = "차단"
WAITING = "대기"
REVERIFY = "재검증"
RECOMPUTED = (WAITING, FRONTIER, BLOCKED)          # 이 셋만 다시 계산한다
FORBIDDEN_IN_TEXT = ("|", "</pre>", "<!--")
NOTE_DEFAULT = "맵 갱신"

# 지도 편집 연산 (`#1000` T2) — 이름 → 노트용 한국어 이름. 계획 함수는 `_EDIT_PLANNERS`.
FOG_ADD = "fog_add"
FOG_RESOLVE = "fog_resolve"
FOG_TO_OUT = "fog_to_out"
DESTINATION = "destination"
OUT_EDIT = "out_edit"
OUT_TO_FOG = "out_to_fog"
NODE_OUT = "node_out"                               # `#1000` T3 — 노드를 표에서 빼 범위 밖으로
HALT = "halt"                                       # `#1350` 골 오류 — 지도를 멈춘다(사유 필수)
DESTINATION_RESET = "destination_reset"             # `#1350` 정지 중에만 — 골 재지정 + 이전 노드 재검증
RESTART_REOPEN = "restart_reopen"                   # `#1350` 보정 — 재시작 중 「완료」로 남은 이전 노드 일감을 연다
EDIT_LABELS = {
    FOG_ADD: "안개 추가",
    FOG_RESOLVE: "안개 해소",
    FOG_TO_OUT: "안개 → 범위 밖",
    DESTINATION: "목적지 변경",
    OUT_EDIT: "범위 밖 수정",
    OUT_TO_FOG: "범위 밖 → 안개",
    NODE_OUT: "노드 → 범위 밖",
    HALT: "정지",
    DESTINATION_RESET: "골 재지정",
    RESTART_REOPEN: "재시작 일감 열기(보정)",
}
OUT_SEP = " — "                                     # 범위 밖 줄 「요지 — 이유」


class WayfinderError(ValueError):
    """입력·지도 형식이 계약에 어긋났다 — 사유 문장을 담는다."""


class WayfinderTransportError(WayfinderError):
    """Redmine 읽기·쓰기 실패 — 규칙 거절이 아니다."""


class _Conflict(WayfinderError):
    """지금 지도와 맞지 않는다(대상 없음·중복·변화 없음). 제안에서는 그대로 오르고,
    적용·등록에서는 지도가 그 사이 바뀐 것이므로 규칙 거절(`_refuse`)로 바꾼다."""


class _RuleRefusal(WayfinderError):
    """규칙이 막는다(파생 자식 있음·이미 완료) — 제안·적용 **둘 다** 규칙 거절 dict 로 돌려준다.
    사람이 그 목록을 봐야 하므로 예외로 올리지 않는다. `extra` 는 거절 dict 에 함께 싣는다."""

    def __init__(self, why: str, **extra):
        super().__init__(why)
        self.extra = extra


# ── 포트 · 로그 ───────────────────────────────────────────────────────────

def _port(rm):
    if rm is None:
        from master import redmine
        return redmine
    return rm


def _stderr(msg: str) -> None:
    print(f"[wayfinder] {msg}", file=sys.stderr)


class _Log:
    """줄을 모으면서 `logf` 로도 흘린다."""

    def __init__(self, logf=None):
        self.lines: list[str] = []
        self._f = logf or _stderr

    def __call__(self, msg: str) -> None:
        self.lines.append(msg)
        self._f(msg)


def _log_of(logf) -> _Log:
    return logf if isinstance(logf, _Log) else _Log(logf)


def _fail(log: _Log, msg: str, cls=WayfinderError):
    log(f"거절 — {msg}")
    raise cls(msg)


def _refuse(log: _Log, why: str, **extra) -> dict:
    log(f"거절 — {why}")
    return {"ok": False, "refused": True, "why": why, **extra, "log": log.lines}


def _stopped(log: _Log, step: str, why: str, created, **extra) -> dict:
    log(f"중단 — {step}: {why} (이미 생긴 것: {created or '없음'}, 되돌리지 않는다)")
    return {"ok": False, "step": step, "created": created, "why": why, **extra, "log": log.lines}


# ── Root 잠금 (`#1093`) ─────────────────────────────────────────────────

ROOT_LOCKS = ".root_locks"
_held = threading.local()


@contextmanager
def _root_lock(rid: int, rm, lock_root):
    """같은 Root 지도의 읽기→계산→쓰기를 프로세스·스레드 사이에서 직렬화한다.

    잠금 순서는 `issue_lock.node_guard` → Root 잠금 → 상태 잠금이다 — 이 안에서 node_guard 를 잡지 않는다.
    검사 대역(rm 주입)에 lock_root 가 없으면 잠그지 않는다(`_distributed_nodes` 와 같은 규약). 운영 경로는
    rm 없이(MCP·단독 마감) 트윈 `default_root` 를 쓰거나 review 처럼 lock_root 를 넘긴다.
    같은 스레드가 이미 잡은 Root 는 다시 잡지 않는다(flock 은 같은 프로세스의 두 번째 open 도 막는다).
    """
    held = getattr(_held, "rids", None)
    if held is None:
        held = _held.rids = set()
    if (rm is not None and lock_root is None) or rid in held:
        yield
        return
    from . import issue_lock as IL

    directory = Path(IL.default_root() if lock_root is None else lock_root) / ROOT_LOCKS
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / str(rid)).open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        held.add(rid)
        try:
            yield
        finally:
            held.discard(rid)
            fcntl.flock(lock, fcntl.LOCK_UN)


def _root_locked(fn):
    """첫 인자 Root 의 지도 쓰기를 `_root_lock` 으로 감싼다 — `lock_root` 키워드를 받는다."""
    takes = "lock_root" in inspect.signature(fn).parameters

    @functools.wraps(fn)
    def wrapper(root_id, *args, **kw):
        lock_root = kw.get("lock_root") if takes else kw.pop("lock_root", None)
        try:
            rid = _issue_id(root_id, "Root")
        except WayfinderError:
            return fn(root_id, *args, **kw)      # 번호 거절은 본 함수가 제 방식으로 한다
        with _root_lock(rid, kw.get("rm"), lock_root):
            return fn(root_id, *args, **kw)
    return wrapper


# ── 값 판정 ──────────────────────────────────────────────────────────────

def _issue_id(value, what: str) -> int:
    if isinstance(value, bool):
        raise WayfinderError(f"{what} 는 이슈 번호다: {value!r}")
    if isinstance(value, int):
        if value > 0:
            return value
    elif isinstance(value, str):
        s = value.strip().lstrip("#")
        if s.isdigit() and int(s) > 0:
            return int(s)
    raise WayfinderError(f"{what} 는 양의 이슈 번호다: {value!r}")


def _node_ref(value, what: str):
    """노드 참조 — 일감 번호(int, 「#12」·「12」도) 또는 예정 키 「P<n>」(`#1036`)."""
    if isinstance(value, str) and MB.is_planned(value.strip()):
        return value.strip()
    return _issue_id(value, what)


def _next_key(block: MB.MapBlock) -> str:
    """새 예정 노드 키 — 지금 지도의 가장 큰 P<n> 다음(`#1036`)."""
    nums = [int(MB.PLANNED_RE.fullmatch(n.id).group(1)) for n in block.nodes if MB.is_planned(n.id)]
    return f"{MB.PLANNED_PREFIX}{max(nums, default=0) + 1}"


def _check_text(text, what: str, *, required: bool) -> str:
    """제목·요약 한 줄 판정 — 표 칸·다이어그램·본문 표지를 깨는 글을 막는다."""
    if not isinstance(text, str):
        raise WayfinderError(f"{what}: 글이 아니다 {text!r}")
    if required and not text.strip():
        raise WayfinderError(f"{what}: 비었다")
    if text != text.strip():
        raise WayfinderError(f"{what}: 앞뒤 공백은 왕복되지 않는다: {text[:80]!r}")
    if "\n" in text or "\r" in text:
        raise WayfinderError(f"{what}: 한 줄이어야 한다: {text[:80]!r}")
    for bad in FORBIDDEN_IN_TEXT:
        if bad in text:
            raise WayfinderError(f"{what}: {bad!r} 를 넣을 수 없다: {text[:80]!r}")
    return text


def _listing(items: list[str]) -> str:
    return " · ".join(f"{i}) {x}" for i, x in enumerate(items, start=1)) or "없음"


def _pick(items: list[str], target, what: str, *, exact: bool = False) -> str:
    """목록 줄 하나를 고른다 — 글 그대로 또는 1부터 센 번호(int·숫자 글). 고른 **글**을 돌려준다.

    `exact=True` 는 글만 받는다(적용·등록의 재확인 — 번호는 지도가 바뀌면 다른 줄을 가리킨다).
    없으면 `_Conflict`(지금 목록을 사유에 싣는다), 형식이 틀리면 `WayfinderError`.
    """
    if target is None or isinstance(target, bool):
        raise WayfinderError(f"{what} 대상이 없다 — 글 또는 1부터 센 번호 (지금 {what}: {_listing(items)})")
    if isinstance(target, str):
        if target in items:
            return target
        s = target.strip()
        if what == "안개":                        # 🔴 `#1091` — 안개 줄은 「F<n> 글」: 키나 글만으로도 고른다
            hits = [x for x in items if MB.fog_key(x) == s or MB.fog_text(x) == s]
            if len(hits) == 1:
                return hits[0]
        if exact or not s.isdigit():
            raise _Conflict(f"{what} 에 없는 줄 {target!r} (지금 {what}: {_listing(items)})")
        idx = int(s)
    elif isinstance(target, int):
        if exact:
            raise WayfinderError(f"{what} 대상은 글이어야 한다: {target!r}")
        idx = target
    else:
        raise WayfinderError(f"{what} 대상은 글 또는 번호다: {target!r}")
    if 1 <= idx <= len(items):
        return items[idx - 1]
    raise _Conflict(f"{what} 에 {idx}번 줄이 없다 (지금 {what}: {_listing(items)})")


def _check_line(text, what: str) -> str:
    """안개·범위 밖·목적지 한 줄 — `_check_text` + 지도 영역이 절 제목으로 읽을 줄 거절."""
    text = _check_text(text, what, required=True)
    if text.startswith("## "):
        raise WayfinderError(f"{what}: '## ' 로 시작하는 줄은 절 제목으로 읽힌다: {text[:80]!r}")
    return text


def _validate_titles(block: MB.MapBlock) -> None:
    for n in block.nodes:
        _check_text(n.title, f"{MB.label(n.id)} 제목", required=True)


def _map_call(fn, *args):
    try:
        return fn(*args)
    except (MB.MapError, MD.DiagramError) as e:
        raise WayfinderError(str(e)) from e


# ── 순수 계산 ─────────────────────────────────────────────────────────────

def compute_states(block: MB.MapBlock) -> MB.MapBlock:
    """대기·Frontier·차단 노드의 상태를 다시 계산하고 다이어그램을 새로 그린 **사본**을 돌려준다.

    - 선행이 모두 완료 + 담당 없음 → Frontier
    - 선행 중 하나라도 완료가 아님(재검증 포함) → 차단
    - 선행이 모두 완료인데 담당이 있음 → 대기 (선점은 `claim` 이 작업중으로 옮긴다)
    작업중·완료·재검증은 손대지 않는다. 제목이 표·`<pre>`·표지를 깨면 `WayfinderError`.
    """
    out = copy.deepcopy(block)
    _validate_titles(out)
    by_id = {n.id: n for n in out.nodes}
    for n in out.nodes:
        missing = [d for d in n.deps if d not in by_id and not MB.is_fog_key(d)]
        if missing:
            raise WayfinderError(f"{MB.label(n.id)}: 표에 없는 선행 " + ", ".join(f"#{d}" for d in missing))
    for n in out.nodes:
        if n.state not in RECOMPUTED:
            continue
        # 🔴 `#1091` — 안개 키(F<n>) 선행은 「아직 모르는 중간」이다. 걷히기(그 안개를 졸업시키는 노드로 바뀌기) 전엔 차단.
        if not all(not MB.is_fog_key(d) and by_id[d].state == DONE for d in n.deps):
            n.state = BLOCKED
        elif n.owner:
            n.state = WAITING
        else:
            n.state = FRONTIER
    # `#1350` — 재시작 ③ 대상은 끝난(완료) 노드·지도에서 빠진 노드를 걷는다 — 다 걷히면 재시작이 끝난다
    out.restart = [x for x in out.restart if by_id.get(x) is not None and by_id[x].state != DONE]
    out.diagram = _map_call(MD.render, out)
    return out


def _frontier_list(block: MB.MapBlock) -> list[dict]:
    return [{"id": n.id, "title": n.title, "type": n.type}
            for n in sorted(block.nodes, key=lambda x: MB.id_key(x.id)) if n.state == FRONTIER]


def _state_counts(block: MB.MapBlock) -> dict:
    counts = {s: 0 for s in MB.STATES}
    for n in block.nodes:
        counts[n.state] = counts.get(n.state, 0) + 1
    return counts


def _brief(n: MB.MapNode) -> dict:
    return {"id": n.id, "title": n.title, "type": n.type, "state": n.state}


def _recommend(block: MB.MapBlock, frontier: list[dict]) -> dict:
    """🔴 `#1091` ④ — 양 극단은 순차일 필요가 없다. 추천 순서: 골 리서치(골 쪽 프리필)가 아직 안 끝났으면 골 쪽
    먼저(골이 더 명확하고, 바닥 판정의 기준이 된다) → 그다음 바닥 상태 체크(바닥 쪽 프리필) → 나머지는 id 순."""
    done = [n for n in block.nodes if n.state == DONE and n.type == PREFILL]
    goal_done = any(side_of(block, n.id) == "goal" for n in done)
    floor_done = any(side_of(block, n.id) == "floor" for n in done)

    def rank(x):
        side, pre = side_of(block, x["id"]), x["type"] == PREFILL
        if not goal_done:
            r = 0 if (side == "goal" and pre) else 1 if side == "goal" else 2
        elif not floor_done:
            r = 0 if (side == "floor" and pre) else 1
        else:
            r = 0
        return (r, MB.id_key(x["id"]))
    order = sorted(frontier, key=rank)
    top = order[0]
    side = side_of(block, top["id"])
    if not goal_done and side == "goal":
        why = "골 리서치가 아직 없다 — 골을 먼저 분명히 해야 바닥 상태를 판정할 기준이 생긴다"
    elif goal_done and not floor_done and side == "floor" and top["type"] == PREFILL:
        why = "골 리서치가 끝났다 — 그 골을 기준으로 지금 상태를 판정할 차례다(판정표)"
    else:
        why = "번호 순"
    return {"order": order, "why": why}


def next_action(block: MB.MapBlock) -> dict:
    """🔴 `#1075` — 지금 지도에서 **다음 행동**. 노드 마감 응답·상태 조회가 함께 싣는다(쓰기 0, 순수 계산).

    우선순위: 영향 판정 대기(`#1096`) → 재검증 → Frontier → 작업중만 남음 → 대기·차단 → 열린 노드 0. `kind` 로 갈래를, `say` 로 사람에게 보일
    한 줄을, `options` 로 쓸 도구를 준다. 열린 노드가 0 이면 목적지 도달을 코드가 판정할 수 없으므로 「다음 노드
    제안(4절)」과 「Root 마감 미리보기」를 **사람에게 묻게** 한다 — 노드를 스스로 등록하지 않는다(#1075 비범위).
    """
    nodes = sorted(block.nodes, key=lambda x: MB.id_key(x.id))
    pick = lambda *states: [_brief(n) for n in nodes if n.state in states]  # noqa: E731
    fog = list(block.fog)
    reverify, frontier, working = pick(REVERIFY), pick(FRONTIER), pick(WORKING)
    stuck = pick(WAITING, BLOCKED)
    labels = lambda xs: ", ".join(f"{MB.label(x['id'])} {x['title']}" for x in xs)  # noqa: E731
    if block.halt:                                 # 🔴 #1350 — 골 오류로 멈춘 지도: 골 재지정만 연다
        return {"kind": "halted", "nodes": [], "fog": fog, "halt": block.halt,
                "options": ["wayfinder_edit_propose_tool"],
                "say": f"지도 정지 — {block.halt}. 골 재지정 인터뷰로 새 목적지를 정해 "
                       f"wayfinder_edit_propose_tool op={DESTINATION_RESET} 로 제안 → 동의 → 적용한다. "
                       "정지 중에는 선점·분산 발주·노드 등록·Root 마감이 거절된다"}
    if block.pending:                              # 🔴 #1096 — 판정 전에는 선점·발주가 거절된다
        rows = [MB.pending_text(p) for p in block.pending]
        return {"kind": "judge", "nodes": [_brief(block.node(p.node)) for p in block.pending],
                "pending": rows, "fog": fog, "options": ["wayfinder_impact_tool"],
                "say": "영향 판정 대기: " + " / ".join(rows) + " — 방금 끝난 결과가 이 완료 노드의 결론을 흔드는지 "
                       "사용자와 판정해 wayfinder_impact_tool 로 기록한다(영향 없음+근거 · 흔들림+다시 볼 노드+사유). "
                       "판정 전에는 선점·분산 발주가 거절된다"}
    if block.restart:                              # 🔴 #1350 — 골 재지정 뒤 ①골 프리필 → ②상태 프리필 → ③이전 노드
        return _restart_action(block)
    if reverify:
        return {"kind": "reverify", "nodes": reverify, "fog": fog, "options": ["wayfinder_verified_tool"],
                "say": f"재검증할 노드가 있다: {labels(reverify)} — 결과가 아직 맞는지 확인하고 근거와 함께 "
                       "wayfinder_verified_tool 로 완료한다(그 뒤 다음 행동이 다시 계산된다)"}
    if frontier:
        rec = _recommend(block, frontier)
        return {"kind": "frontier", "nodes": rec["order"], "fog": fog, "options": ["wayfinder_claim_tool"],
                "recommend": {"id": rec["order"][0]["id"], "why": rec["why"]},
                "say": f"바로 착수할 수 있는 노드: {labels(rec['order'])} — 추천 {MB.label(rec['order'][0]['id'])}"
                       f"({rec['why']}). 어느 노드를 집을지 사용자에게 묻고 wayfinder_claim_tool 로 선점한 뒤 그 노드 "
                       "일감에서 ax-plan 으로 진행한다"}
    if working and not stuck:
        return {"kind": "working", "nodes": working, "fog": fog, "options": [],
                "say": f"작업 중인 노드만 남았다: {labels(working)} — 그 노드가 마감되면 다음 행동이 다시 계산된다"}
    if stuck:
        by_id = {n.id: n for n in block.nodes}
        detail = []
        for x in stuck:
            waits = [d for d in by_id[x["id"]].deps if MB.is_fog_key(d) or by_id[d].state != DONE]
            fogs = MB.fog_keys(block.fog)
            x["waiting_for"] = [{"fog": d, "text": MB.fog_text(fogs.get(d, d))} if MB.is_fog_key(d)
                                else _brief(by_id[d]) for d in waits]
            why = ("선행 " + ", ".join(f"{d}(안개: {MB.fog_text(fogs.get(d, d))})" if MB.is_fog_key(d)
                                      else f"{MB.label(d)}({by_id[d].state})" for d in waits)) if waits \
                else f"담당 {by_id[x['id']].owner or '—'}"
            detail.append(f"{MB.label(x['id'])} {x['title']} ← {why}")
        return {"kind": "blocked", "nodes": stuck + working, "fog": fog, "options": [],
                "say": "바로 집을 노드가 없다 — 막힌 노드와 풀 조건: " + " · ".join(detail)
                       + (f" · 작업 중: {labels(working)}" if working else "")}
    fog_txt = (" · 남은 안개: " + " / ".join(fog)) if fog else " · 안개 없음"
    out = {"kind": "decide", "nodes": [], "fog": fog,
           "options": ["wayfinder_propose_tool", "wayfinder_close_tool"],
           "say": "열린 노드가 없다" + fog_txt + " — 목적지에 닿았는지 사용자에게 묻는다: 아직이면 끝난 노드의 "
                  "결과로 드러난 다음 노드를 wayfinder_propose_tool 로 제안(동의 뒤 등록), 닿았으면 "
                  "wayfinder_close_tool 미리보기로 Root 마감을 검토한다"}
    retro = _retro_recommend(block)
    if retro is not None:
        out["retro"] = retro
        out["say"] += (" · 선택: 회고(여지 정비) 노드를 열어 중복·가독성·다른 방법을 점검할 수 있다 — "
                       f"wayfinder_propose_tool type={RETRO} (강제 아님)")
    return out


def restart_stage(block: MB.MapBlock) -> dict:
    """🔴 `#1350` — 재시작 단계. **새 노드 없이** 이전 노드(재시작 절)를 셋으로 나눈다.

    ① 골 쪽 프리필 → ② 바닥 쪽 프리필 → ③ 나머지. 재시작 절에 남은 노드가 아직 대조·확인이 안 끝난 것이다
    (다시 완료되거나 확인되면 절에서 걷힌다). 단계 = 남은 노드가 있는 가장 앞 묶음.
    {"goal", "floor", "rest": [노드…], "goal_done", "floor_done", "stage": 1|2|3}. 재시작 절이 비면 stage 0.
    """
    if not block.restart:
        return {"goal": [], "floor": [], "rest": [], "goal_done": True, "floor_done": True, "stage": 0}
    old = [block.node(x) for x in block.restart]
    old = sorted((n for n in old if n is not None and n.state != DONE), key=lambda x: MB.id_key(x.id))
    goal = [n for n in old if n.type == PREFILL and side_of(block, n.id) == "goal"]
    floor = [n for n in old if n.type == PREFILL and side_of(block, n.id) == "floor"]
    rest = [n for n in old if n not in goal and n not in floor]
    stage = 1 if goal else 2 if floor else 3
    return {"goal": goal, "floor": floor, "rest": rest, "goal_done": not goal, "floor_done": not floor,
            "stage": stage}


def restart_turn(block: MB.MapBlock) -> list:
    """`#1350` — 지금 단계에서 대조할 이전 노드 목록(번호 순)."""
    st = restart_stage(block)
    return {1: st["goal"], 2: st["floor"], 3: st["rest"]}.get(st["stage"], [])


def restart_gate_why(block: MB.MapBlock, nid=None, *, verify: bool = False) -> str:
    """🔴 `#1350` — 정지·재시작 관문. 거절 사유 글(통과면 "").

    정지 중이면 모두 거절. 재시작 중(사용자 결정 2026-12-20): 새 노드 등록·선점·분산 발주는 **전부 거절**한다 —
    이전 노드는 대조 → 확인 닫기·재작업으로만 처리하고, 새 노드는 재시작이 끝난 뒤 붙인다. `verify=True`(대조·확인
    닫기·재작업)는 그 노드가 지금 단계(①골 쪽 프리필 → ②바닥 쪽 프리필 → ③나머지)의 노드일 때만 통과.
    """
    if block.halt:
        return (f"지도 정지 중이다 — {block.halt}. 골 재지정(op {DESTINATION_RESET})으로 정지를 푼 뒤 진행한다")
    if not block.restart:
        return ""
    st = restart_stage(block)
    turn = restart_turn(block)
    turn_s = ", ".join(MB.label(n.id) for n in turn)
    if verify:
        if nid is None or nid not in block.restart or any(n.id == nid for n in turn):
            return ""
        return (f"{MB.label(nid)} 는 아직 차례가 아니다 — 지금은 재시작 {_STAGE_NAMES[st['stage']]} 단계: {turn_s}. "
                "앞 단계 노드의 대조·확인이 끝난 뒤 다음 단계로 간다")
    return (f"재시작 중이다(지금 {_STAGE_NAMES[st['stage']]}: {turn_s}) — 이전 노드 대조가 다 끝날 때까지 새 노드 "
            "등록·선점·분산 발주를 하지 않는다. 이전 노드는 wayfinder_compare_tool 로 대조한 뒤 확인 닫기·재작업한다")


_STAGE_NAMES = {1: "① 골 쪽 프리필", 2: "② 바닥 쪽 프리필", 3: "③ 나머지 이전 노드"}


def _restart_action(block: MB.MapBlock) -> dict:
    """`#1350` next_action 의 restart 갈래 — 지금 단계의 다음 이전 노드와 그 노드의 「이전 작업 대조」."""
    st = restart_stage(block)
    old = [_brief(block.node(x)) for x in block.restart]
    turn = restart_turn(block)
    fog = list(block.fog)
    nxt = turn[0]
    out = {"kind": "restart", "stage": st["stage"], "nodes": old, "fog": fog,
           "turn": [_brief(n) for n in turn], "compare": _brief(nxt),
           "options": ["wayfinder_compare_tool", "wayfinder_verified_tool", "wayfinder_rework_tool"]}
    fog_s = (" · 안개도 새 골 기준으로 다시 본다: " + " / ".join(fog)) if fog else ""
    out["say"] = (f"재시작 {_STAGE_NAMES[st['stage']]} — 다음 노드 {_node_row(nxt)}: 먼저 이전 작업 대조"
                  f"(wayfinder_compare_tool, 행 없이 = 옛 스펙·플랜·커밋·판정표를 새 골과 나란히 본다) → 항목마다 "
                  "맞음/다름/필요 없음을 사용자와 정해 기록 → 전부 맞음이면 wayfinder_verified_tool(확인 닫기) · "
                  "다름/필요 없음이 있으면 wayfinder_rework_tool(동의 — 옛 기준을 「이전 골 기준」 절로 옮기고 그 노드에서 "
                  f"새 인터뷰). 이 단계 남은 노드: {', '.join(_node_row(n) for n in turn)}" + fog_s)
    return out


def _retro_recommend(block: MB.MapBlock) -> dict | None:
    """`#1189` — decide 시점의 회고(여지 정비) 노드 추천. 조건 밖이면 None.

    조건: 완료된 작업 노드 1개 이상 · 남은 안개 0 · 완료된 회고 노드 0. 강제하지 않는다 — 추천 표지만 준다.
    """
    work_done = sum(1 for n in block.nodes if n.type == WORK and n.state == DONE)
    retro_done = any(n.type == RETRO and n.state == DONE for n in block.nodes)
    if not work_done or block.fog or retro_done:
        return None
    return {"recommend": True, "type": RETRO,
            "why": f"완료된 작업 노드 {work_done}개 · 안개 없음 · 회고 노드 아직 없음"}


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"\w+", (text or "").lower()))


def _score(a: str, b: str) -> float:
    """정규화 토큰 겹침(Jaccard) — 0~1, 소수 셋째 자리."""
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return round(len(ta & tb) / len(ta | tb), 3)


# ── 읽기 ──────────────────────────────────────────────────────────────────

def _get(rm, iid: int) -> dict:
    got = rm.get_issue(iid)
    if not isinstance(got, dict) or got.get("error"):
        reason = got.get("error") if isinstance(got, dict) else "응답 형식이 아니다"
        raise WayfinderTransportError(f"#{iid} 를 읽지 못했다 — {reason}")
    return got


def _parse_map(body: str, root_id: int) -> MB.MapBlock:
    try:
        block = MB.parse(body)
    except MB.MapError as e:
        raise WayfinderError(f"Root #{root_id} 지도 영역이 깨졌다 — {e}") from e
    if block is None:
        raise WayfinderError(f"Root #{root_id} 에 지도 영역이 없다")
    return block


def _load(rm, root_id: int) -> tuple[str, MB.MapBlock]:
    root = _get(rm, root_id)
    body = root.get("description") or ""
    return body, _parse_map(body, root_id)


def load(root_id, *, rm=None) -> MB.MapBlock:
    """Root 본문의 지도. 읽기 실패는 `WayfinderTransportError`, 영역 없음·깨짐은 `WayfinderError`."""
    return _load(_port(rm), _issue_id(root_id, "Root"))[1]


def _verdict_candidates(rm, block: MB.MapBlock, nid) -> dict | None:
    """🔴 `#1091` ⓑ — 바닥 쪽 프리필이 마감되면 그 판정표의 틀림 → 수정 노드 후보, 모름 → 안개 후보(쓰기 0)."""
    from master import verdict_block as VB
    n = block.node(nid)
    if n is None or n.type != PREFILL or side_of(block, nid) == "goal":
        return None
    try:
        items = VB.parse(_get(rm, nid).get("description") or "") or []
    except (VB.VerdictError, WayfinderError):
        return None
    if not items:
        return None
    return {"fix": [v.target for v in items if v.verdict == VB.WRONG],
            "fog": [v.target for v in items if v.verdict == VB.UNKNOWN],
            "right": [v.target for v in items if v.verdict == VB.RIGHT]}


def side_of(block: MB.MapBlock, nid) -> str:
    """`#1091` — 노드가 어느 쪽 나무인가: 부모 사슬이 「목적지」에 닿으면 "goal", 아니면(Root) "floor"."""
    cur = block.node(nid)
    seen = set()
    while cur is not None and cur.parent is not None and cur.parent != MB.GOAL and cur.id not in seen:
        seen.add(cur.id)
        cur = block.node(cur.parent)
    return "goal" if cur is not None and cur.parent == MB.GOAL else "floor"


def verdict_gate(issue_id, *, get=None, logf=None) -> dict | None:
    """🔴 `#1091` ⓐ — 바닥 쪽 프리필 노드는 일감 본문에 **판정표**(`verdict_block`)가 있어야 마감된다.

    노드 표지가 없거나 프리필이 아니거나 골 쪽이면 None(해당 없음). 바닥 쪽 프리필인데 판정표가 없거나 형식이
    어긋나면 규칙 거절 dict. 본문·Root 지도를 못 읽으면 거절(fail-closed). 판정 내용은 보지 않는다.
    """
    from master import verdict_block as VB
    log = _log_of(logf)
    get = get or (lambda i: _port(None).get_issue(i))
    try:
        iid = _issue_id(issue_id, "일감")
    except WayfinderError:
        return None
    iss = get(iid)
    if not isinstance(iss, dict) or iss.get("error"):
        return _refuse(log, f"#{iid} 를 읽지 못해 판정표 관문을 판정할 수 없다 — "
                            f"{iss.get('error') if isinstance(iss, dict) else iss}", gate="verdict")
    body = iss.get("description") or ""
    try:
        marker = MB.parse_node(body)
    except MB.MapError as e:
        return _refuse(log, f"#{iid} 노드 표지가 깨졌다 — {e}", gate="verdict")
    if marker is None or marker.type != PREFILL:
        return None
    root = get(marker.root)
    if not isinstance(root, dict) or root.get("error"):
        return _refuse(log, f"Root #{marker.root} 를 읽지 못해 판정표 관문을 판정할 수 없다", gate="verdict")
    try:
        block = _parse_map(root.get("description") or "", marker.root)
    except WayfinderError as e:
        return _refuse(log, str(e), gate="verdict")
    if block.node(iid) is None or side_of(block, iid) == "goal":
        return None
    try:
        items = VB.parse(body)
    except VB.VerdictError as e:
        return _refuse(log, f"#{iid} 판정표 형식 오류 — {e}", gate="verdict")
    if items is None:
        return _refuse(log, f"#{iid} 는 바닥 쪽 프리필(골 기준 상태 체크)이다 — 일감 본문에 판정표가 있어야 마감한다"
                            "(대상 · 맞음/틀림/모름 · 근거 rag:<request_id> 또는 온톨로지:<항목>). 기존 코드가 골과 "
                            "어긋날 수 있으므로 목록이 아니라 판정을 남긴다(#1091)", gate="verdict")
    counts = {v: sum(1 for x in items if x.verdict == v) for v in VB.VERDICTS}
    log(f"#{iid} 판정표 통과 — " + " · ".join(f"{k} {n}" for k, n in counts.items()))
    return None


def write_verdict(node_id, rows, *, rm=None, logf=None) -> dict:
    """🔴 `#1174` — 바닥 쪽 프리필 노드 일감 본문의 판정표(`verdict_block`) 영역을 통째로 쓴다.

    `rows` 는 `[{"target", "verdict", "evidence"}]`. `verdict_gate` 와 같은 기준으로 대상을 가린다 — 노드 표지가
    있고 프리필이며 바닥 쪽(부모 사슬이 「목적지」에 닿지 않음)이어야 한다. 지도·Redmine 둘 중 하나라도 「완료」면
    거절한다. 지도에서 「재검증」 중인 경우에는 Redmine 상태를 유지한 채 판정표를 갱신할 수 있다.
    형식은 `verdict_block.render` 가 보고 판정 내용은 보지 않는다(`#1091`).
    사람 게이트는 없다. 거절·읽기 실패면 쓰기 0. 영역 밖 본문은 그대로 둔다.
    """
    from master import verdict_block as VB
    log, rm = _log_of(logf), _port(rm)
    nid = _issue_id(node_id, "노드")
    if not isinstance(rows, list) or not rows:
        return _refuse(log, f"#{nid} 판정 행(rows)이 없다 — 골 기준으로 판정한 대상을 하나 이상 싣는다")
    fields = ("target", "verdict", "evidence")      # `#1304` R688-2·R690-1 — str() 로 None 을 「None」 으로 받지 않는다
    bad = [r for r in rows if not isinstance(r, dict) or not all(isinstance(r.get(k), str) for k in fields)]
    if bad:
        return _refuse(log, f"#{nid} 판정 행은 target·verdict·evidence 가 모두 문자열인 객체다 — {bad[0]!r}")
    items = [VB.Verdict(r["target"].strip(), r["verdict"].strip(), r["evidence"].strip()) for r in rows]
    iss = rm.get_issue(nid)
    if not isinstance(iss, dict) or iss.get("error"):
        return _refuse(log, f"#{nid} 를 읽지 못해 판정표를 쓰지 않는다 — "
                            f"{iss.get('error') if isinstance(iss, dict) else iss}")
    body = iss.get("description") or ""
    try:
        marker = MB.parse_node(body)
    except MB.MapError as e:
        return _refuse(log, f"#{nid} 노드 표지가 깨졌다 — {e}")
    if marker is None:
        return _refuse(log, f"#{nid} 는 웨이파인더 노드가 아니다(노드 표지 없음) — 판정표는 바닥 쪽 프리필 노드에만 쓴다")
    if marker.type != PREFILL:
        return _refuse(log, f"#{nid} 는 {marker.type} 노드다 — 판정표는 바닥 쪽 프리필 노드에만 쓴다")
    root = rm.get_issue(marker.root)
    if not isinstance(root, dict) or root.get("error"):
        return _refuse(log, f"Root #{marker.root} 를 읽지 못해 판정표를 쓰지 않는다")
    try:
        block = _parse_map(root.get("description") or "", marker.root)
    except WayfinderError as e:
        return _refuse(log, str(e))
    node = block.node(nid)
    if node is None:
        return _refuse(log, f"#{nid} 는 Root #{marker.root} 지도의 노드가 아니다")
    if side_of(block, nid) == "goal":
        return _refuse(log, f"#{nid} 는 골 쪽 프리필이다 — 판정표는 바닥 쪽(골 기준 상태 체크) 노드에만 쓴다")
    if node.state != REVERIFY and (node.state == DONE or iss.get("status") == DONE):
        return _refuse(log, f"#{nid} 는 이미 완료다 — 마감된 판정표는 바꾸지 않는다")
    try:
        new_body = VB.put(body, items)
    except VB.VerdictError as e:
        return _refuse(log, f"#{nid} 판정표 형식 오류 — {e}")
    counts = {v: sum(1 for x in items if x.verdict == v) for v in VB.VERDICTS}
    summary = " · ".join(f"{k} {n}" for k, n in counts.items())
    replaced = VB.parse(body) is not None
    out = rm.update_issue(nid, description=new_body,
                          notes=f"판정표 {'교체' if replaced else '기록'} — {summary} (맵 Root #{marker.root})")
    if isinstance(out, str) and out.startswith("[주의]"):
        return _stopped(log, "노드 본문", out, [])
    log(f"쓰기 — #{nid} 판정표 {'교체' if replaced else '기록'} ({summary})")
    return {"ok": True, "id": nid, "root": marker.root, "replaced": replaced, "counts": counts, "log": log.lines}


def map_verdicts(block: MB.MapBlock, *, get=None) -> dict:
    """`#1091` ⓒ — 지도의 완료된 바닥 쪽 프리필 노드들의 판정표를 모은다: 대상 → (판정, 노드). 읽기만 한다.
    못 읽거나 깨진 판정표는 건너뛴다(마감 관문이 이미 막는 자리다)."""
    from master import verdict_block as VB
    get = get or (lambda i: _port(None).get_issue(i))
    out: dict = {}
    for n in block.nodes:
        if n.type != PREFILL or n.state != DONE or isinstance(n.id, str) or side_of(block, n.id) == "goal":
            continue
        iss = get(n.id)
        if not isinstance(iss, dict) or iss.get("error"):
            continue
        try:
            items = VB.parse(iss.get("description") or "") or []
        except VB.VerdictError:
            continue
        for v in items:
            out[v.target] = (v.verdict, n.id)
    return out


ROOT_NOT_WORK = ("Root #{rid} 는 지도다 — 작업하는 영역이 아니다. 처리할 일이 있으면 노드를 추가하고"
                 "(wayfinder_propose_tool → 사용자 동의 → wayfinder_register_tool) 선점해"
                 "(wayfinder_claim_tool) 그 노드 번호로 진행한다")


def root_guard(issue_id, *, rm=None, logf=None) -> dict | None:
    """🔴 `#1079` — 이 일감 번호로 **작업(검색·조사)** 해도 되는가. 되면 None, 아니면 규칙 거절 dict.

    Root(본문에 지도 영역이 있는 일감)는 열림·닫힘과 무관하게 거절한다 — Root 는 지도이고 작업은 선점한
    노드 일감에서 한다(#962 에서 Root 번호로 조사를 시작한 사고). 지도가 깨졌거나 본문을 못 읽어 Root 인지
    판정할 수 없어도 거절한다(fail-closed, 사용자 결정) — 가드레일이 장애로 뚫리지 않게 한다.
    번호가 아니거나 0 이하이면 판정 대상이 아니다(None).
    """
    try:
        iid = _issue_id(issue_id, "일감")
    except WayfinderError:
        return None
    log, rm = _log_of(logf), _port(rm)
    why = ROOT_NOT_WORK.format(rid=iid)
    try:
        got = _get(rm, iid)
    except WayfinderTransportError as e:
        return _refuse(log, f"#{iid} 가 Root 인지 판정하지 못했다 — {e}. Root 판정이 안 되면 작업하지 않는다"
                            "(#1079 fail-closed)", root_check="fetch_failed", issue_id=iid)
    try:
        block = MB.parse(got.get("description") or "")
    except MB.MapError as e:
        return _refuse(log, f"#{iid} 에 깨진 지도 영역이 있다({e}) — Root 로 본다. {why}",
                       root_check="broken_map", issue_id=iid)
    if block is None:
        return None
    return _refuse(log, why, root_check="root", issue_id=iid)


def _blocked_by(relations, issue_id: int) -> list[int]:
    from master.redmine import blocked_by
    return blocked_by(relations, issue_id)


def _relations_of(rm, issue_id: int) -> list[dict]:
    """그 일감에 걸린 Redmine 관계 전부(막는 쪽·막히는 쪽 모두). 읽기 실패는 `WayfinderTransportError`."""
    rels = rm.list_relations(issue_id)
    if not isinstance(rels, dict) or rels.get("error"):
        reason = rels.get("error") if isinstance(rels, dict) else "응답 형식이 아니다"
        raise WayfinderTransportError(f"#{issue_id} 관계를 읽지 못했다 — {reason}")
    return list(rels.get("relations") or [])


def _differences(rm, root_id: int, block: MB.MapBlock) -> list[str]:
    """지도(기록)와 Redmine(사본)의 차이 — 부모 · 선행 관계 · 노드 표지."""
    diffs: list[str] = []
    for n in sorted(block.nodes, key=lambda x: MB.id_key(x.id)):
        if MB.is_planned(n.id):                       # `#1036` — 예정 노드는 일감이 없다: 착수 전 상태만 허용
            if n.state not in RECOMPUTED:
                diffs.append(f"{n.id}: 예정 노드(일감 없음)인데 상태가 {n.state} — 착수 전 상태"
                             f"({'·'.join(RECOMPUTED)})여야 한다")
            continue
        planned_deps = [d for d in n.deps if MB.is_planned(d)]
        if planned_deps:
            diffs.append(f"{MB.label(n.id)}: 일감 있는 노드의 선행에 예정 노드 " + ", ".join(planned_deps))
        iss = _get(rm, n.id)
        want_parent = root_id          # #982 T7 — Redmine 에서는 모든 노드가 Root 직속(파생 트리는 지도에만)
        got_parent = iss.get("parent")
        if got_parent != want_parent:
            diffs.append(f"{MB.label(n.id)}: Redmine 부모 {('#' + str(got_parent)) if got_parent else '없음'}"
                         f" ≠ Root #{want_parent}")
        try:
            marker = MB.parse_node(iss.get("description") or "")
        except MB.MapError as e:
            diffs.append(f"{MB.label(n.id)}: 노드 표지가 깨졌다 — {e}")
            marker = False
        if marker is None:
            diffs.append(f"{MB.label(n.id)}: 노드 표지가 없다")
        elif marker:
            if marker.root != root_id:
                diffs.append(f"{MB.label(n.id)}: 표지 root={marker.root} ≠ 지도 Root #{root_id}")
            if marker.type != n.type:
                diffs.append(f"{MB.label(n.id)}: 표지 type={marker.type} ≠ 지도 타입 {n.type}")
        got = _blocked_by(_relations_of(rm, n.id), n.id)
        want = sorted(d for d in n.deps if not MB.is_planned(d) and not MB.is_fog_key(d))   # `#1091` 안개 키는 blocks 아님
        missing = [d for d in want if d not in got]
        extra = [d for d in got if d not in want]
        if missing:
            diffs.append(f"{MB.label(n.id)}: Redmine 에 없는 선행 관계 " + ", ".join(f"#{d}→#{n.id}" for d in missing))
        if extra:
            diffs.append(f"{MB.label(n.id)}: 지도에 없는 선행 관계 " + ", ".join(f"#{d}→#{n.id}" for d in extra))
    return diffs


RENEW_SKILL = "ax-wayfinder-renew"


def title_gaps(rm, block: MB.MapBlock) -> list[dict]:
    """`#1400` — 일감 제목과 지도 제목이 다른 노드: [{"id", "issue", "map"}]. 읽기만 한다.

    `_differences` 에 넣지 않는다 — 거기 있으면 마감 갱신까지 거절된다. 등록·선점·발주만 이것으로 막는다.
    """
    out = []
    for n in sorted(block.nodes, key=lambda x: MB.id_key(x.id)):
        if MB.is_planned(n.id):
            continue
        subject = str(_get(rm, n.id).get("subject") or "").strip()
        if subject[:250] != n.title.strip()[:250]:              # Redmine 제목은 250자에서 잘린다
            out.append({"id": n.id, "issue": subject, "map": n.title})
    return out


def title_gap_why(gaps: list[dict]) -> str:
    """제목 차이를 사람에게 보일 글 — 무엇이 다르고 어떤 스킬로 맞추는지."""
    rows = " / ".join(f"{MB.label(g['id'])} 일감 「{g['issue']}」 ≠ 지도 「{g['map']}」" for g in gaps)
    return (f"일감과 지도의 제목이 다르다 — {rows}. 옛 내용으로 다음 노드를 정하지 않도록 {RENEW_SKILL} 스킬로 "
            "노드를 갱신한 뒤 등록·선점·발주한다")


def with_title_gaps(nxt: dict, gaps: list[dict]) -> dict:
    """제목 차이가 있으면 다음 행동을 갱신으로 바꾼다. 정지·재시작 중에는 그 절차가 먼저라 알리기만 한다."""
    if not gaps:
        return nxt
    if nxt["kind"] in ("halted", "restart"):
        return {**nxt, "title_gaps": gaps, "say": f"{nxt['say']} · 알림: {title_gap_why(gaps)}"}
    return {**nxt, "kind": "renew", "title_gaps": gaps, "options": ["wayfinder_renew_propose_tool"],
            "say": f"{title_gap_why(gaps)}. 갱신한 다음 할 일: {nxt['say']}"}


def _title_gate(rm, block: MB.MapBlock, log: _Log) -> dict | None:
    gaps = title_gaps(rm, block)
    return _refuse(log, title_gap_why(gaps), title_gaps=gaps) if gaps else None


def check(root_id, *, rm=None, logf=None) -> dict:
    """지도와 Redmine 부모·`blocks` 관계·노드 표지·제목을 대조한다. 읽기만 한다.

    `#1400` — 제목 차이는 `title_gaps` 에 따로 준다(`differences` 와 달리 마감 갱신을 막지 않는다).
    """
    log, rm = _log_of(logf), _port(rm)
    rid = _issue_id(root_id, "Root")
    _, block = _load(rm, rid)
    diffs, gaps = _differences(rm, rid, block), title_gaps(rm, block)
    log(f"대조 Root #{rid} — 노드 {len(block.nodes)}개 · 차이 {len(diffs)}건 · 제목 차이 {len(gaps)}건")
    return {"ok": not diffs and not gaps, "differences": diffs, "title_gaps": gaps, "log": log.lines}


def _distributed_nodes(root_id, rm, lock_root) -> dict:
    if rm is not None and lock_root is None:
        return {}
    from . import issue_lock as IL

    root = IL.default_root() if lock_root is None else lock_root
    return {n: a for n, a in IL.node_assignments(root).items() if a["root_id"] == root_id}


def _locked_nodes(root_id, rm, lock_root) -> set:
    """`#1350` — 일감 잠금(작업 중·보류) 또는 분산 배정 중인 노드 번호. 검사 대역 규약은 `_distributed_nodes` 와 같다."""
    if rm is not None and lock_root is None:
        return set()
    from . import issue_lock as IL

    root = IL.default_root() if lock_root is None else lock_root
    active, paused, assigned = IL.snapshot(root)
    out = set(paused) | {n for n, a in assigned.items() if a["root_id"] == root_id}
    if active:
        out.add(active["issue_id"])
    return out


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _assignment_times(rec: dict) -> dict:
    started = rec.get("started_at")
    if not started:
        return {}
    submitted = (rec.get("result") or {}).get("at")
    start_time = datetime.fromisoformat(started)
    end_time = datetime.fromisoformat(submitted) if submitted else _now()
    out = {"started_at": started, "elapsed_sec": int((end_time - start_time).total_seconds())}
    if submitted:
        out["submitted_at"] = submitted
    return out


def frontier(root_id, *, rm=None, lock_root=None) -> dict:
    """지금 집을 수 있는 노드와 상태별 개수. 상태는 메모리에서 다시 계산한 값이다(쓰지 않는다)."""
    from . import issue_lock as IL

    rid = _issue_id(root_id, "Root")
    block = compute_states(load(rid, rm=rm))
    records = _distributed_nodes(rid, rm, lock_root)
    labels = {IL.NODE_RUNNING: "실행 중", IL.NODE_REVIEW: "검수 대기", IL.NODE_REWORK: "재작업 대기",
              IL.NODE_ACCEPTED: "검수 통과 · 마감 중"}
    view = []
    for n in block.nodes:
        rec = records.get(n.id)
        if rec:
            view.append({"id": n.id, "title": n.title, "worker": rec["worker"], "state": labels[rec["state"]],
                         **_assignment_times(rec)})
            if n.state not in (DONE, REVERIFY):
                n.state = WORKING
    out = {"frontier": _frontier_list(block), "states": _state_counts(block), "next": next_action(block)}
    if block.halt:                                 # `#1350` — 정지 사유 · 재시작 ③ 대상
        out["halt"] = block.halt
    if block.restart:
        out["restart"] = list(block.restart)
    if view:
        out["assignments"] = view
    return out


def status(root_id) -> dict:
    """`frontier` 와 `check` 를 합친 지금 상태. 제목 차이가 있으면 `next` 가 갱신을 안내한다(`#1400`, 읽기만)."""
    out = {"ok": True, "root_id": root_id, **frontier(root_id), "check": check(root_id)}
    gaps = out["check"].get("title_gaps")
    if gaps:
        out["next"] = with_title_gaps(out["next"], gaps)
    return out


# ── 쓰기 공통 ────────────────────────────────────────────────────────────

def _write_root(rm, root_id: int, old_body: str, block: MB.MapBlock, notes: str, log: _Log) -> str:
    new_body = _map_call(MB.put, old_body, block)
    out = rm.update_issue(root_id, description=new_body, notes=notes)
    if str(out).startswith("[주의]"):
        raise WayfinderTransportError(str(out))
    log(f"쓰기 — Root #{root_id} 지도 영역 갱신 (노트: {notes.splitlines()[0] if notes else ''})")
    return new_body


def _create_node_issue(rm, *, root_id: int, title: str, type_: str, summary: str,
                       parent_id: int, version: str, project: str, log: _Log, basis: dict | None = None):
    """노드 일감 하나를 만든다 → (id, 사유). 부모가 안 붙으면 실패로 본다(지도와 어긋나므로).

    🔴 `#1096` — `basis` 가 있으면 본문에 근거 줄을 남긴다(골 변경 때 basis 의존 노드를 노드 일감에서 읽는다)."""
    text = summary
    if basis:
        line = _map_call(MB.basis_line, basis["material"], basis["question"])
        text = f"{summary}\n\n{line}" if summary else line
    desc = _map_call(MB.put_node, text, MB.NodeMarker(root_id, type_))
    nid, why, skipped = TK.create(rm, title, desc, parent_id=parent_id, version=version, project=project)
    if nid is None:
        return None, why
    log(f"쓰기 — 노드 일감 #{nid} 「{title}」 생성 (부모 #{parent_id} · 타입 {type_} · "
        f"마일스톤 {version or '없음'})")
    for s in skipped:
        log(f"[주의] #{nid} 생성에서 생략: {s}")
    return nid, why


def _reusable_issue(rm, root_id: int, node, block: MB.MapBlock, project: str) -> tuple[int | None, str]:
    """끊긴 선점이 남긴 노드 일감 → (번호, 멈출 사유). 없으면 (None, "") (`#1376`).

    같은 Root 표지 · 같은 제목 · 같은 타입 · 열림 · 지도에 없음을 모두 만족하는 일감이 하나면 그것을 쓴다.
    둘 이상이면 고르지 않고, 조회에 실패하면 없다고 보지 않는다.
    """
    want = MB.NodeMarker(root_id, node.type)
    rows, why = TK.find(rm, f"root={root_id} type={node.type} -->", project=project)
    if why:
        return None, why
    hits = []
    for row in rows:
        if row["closed"] or block.node(row["id"]) is not None or row["subject"] != node.title.strip()[:250]:
            continue
        try:
            if MB.parse_node(row["description"]) == want:
                hits.append(row)
        except MB.MapError as e:
            return None, f"#{row['id']} 는 제목이 같은데 노드 표지가 깨졌다 — {e}"
    if len(hits) > 1:
        return None, "이어 쓸 일감 후보가 둘 이상이다: " + ", ".join(f"#{r['id']}" for r in hits)
    if hits and hits[0]["parent"] != root_id:
        return None, f"이어 쓸 일감 #{hits[0]['id']} 의 부모가 Root #{root_id} 가 아니다 (지금 {hits[0]['parent']})"
    return (hits[0]["id"], "") if hits else (None, "")


def _relate(rm, dep: int, node: int, log: _Log) -> str:
    got = rm.create_relation(dep, node)
    if not isinstance(got, dict) or not got.get("ok"):
        return (got.get("error") if isinstance(got, dict) else "응답 형식이 아니다") or "실패"
    log(f"쓰기 — 관계 #{dep} blocks #{node}")
    return ""


# ── create_map ───────────────────────────────────────────────────────────

WORK, PREFILL, RETRO = "작업", "프리필", "회고"


def _basis(raw, what: str) -> dict | None:
    """🔴 `#1079` — 작업 노드의 근거: `{"material": 근거 자료, "question": 그 자료가 답하는 질문}`. 없으면 None."""
    if raw in (None, "", {}):
        return None
    if not isinstance(raw, dict):
        raise WayfinderError(f"{what} 근거(basis)는 {{material, question}} dict 다: {raw!r}")
    material = _check_text(raw.get("material", ""), f"{what} 근거 자료", required=True)
    question = _check_text(raw.get("question", ""), f"{what} 근거가 답하는 질문", required=True)
    return {"material": material, "question": question}


def _basis_missing_why(names: list[str]) -> str:
    return (f"프리필 없이 시작하는 작업 노드에 근거가 없다: {', '.join(names)} — 기존 자료가 이 노드의 질문에 이미 "
            "답한다면 basis={material: 그 자료, question: 그 자료가 답하는 질문}을 적는다. 답하는 자료가 없으면 "
            "먼저 알아낼 것을 프리필 노드로 두고 작업 노드는 그 뒤에 붙인다(#1079)")


def _basis_note(label: str, basis: dict) -> str:
    return f"근거 {label}: {basis['material']} — 답하는 질문: {basis['question']}"


def _registered_basis(root: dict, key, title: str) -> dict | None:
    """🔴 `#1096` — 예정 노드 `key` 를 등록한 **가장 최근** Root 노트에서 그 노드의 근거 줄을 읽는다.

    예정 키는 선점 뒤 다시 쓰일 수 있어(`_next_key`) 최근 등록 노트 하나만 본다 — 노드 등록이면 제목까지 같아야
    하고, 지도 등록(`create_map`)이면 그 노트가 키를 담아야 한다. 그 노트에 근거 줄이 없으면 None."""
    if not MB.is_planned(key):
        return None
    line_re = re.compile(rf"^근거 {re.escape(key)}: (\S.*?) — 답하는 질문: (\S.*)$", re.M)
    for j in reversed(root.get("journals") or []):
        note = (j.get("notes") or "").replace("\r\n", "\n")
        mine = (note.startswith(f"예정 노드 {key} 「{title}」")
                or (note.startswith("Wayfinder 지도 등록") and re.search(rf"\b{re.escape(key)}\b", note.split("\n", 1)[0])))
        if not mine:
            continue
        m = line_re.search(note)
        return {"material": m.group(1), "question": m.group(2)} if m else None
    return None


def node_basis(rm, node_id) -> dict | None:
    """🔴 `#1096` — 노드 일감 본문의 근거 줄(선점 때 남김). 예정 노드·읽기 실패·근거 없음은 None."""
    if MB.is_planned(node_id):
        return None
    got = rm.get_issue(node_id)
    if not isinstance(got, dict) or got.get("error"):
        return None
    return MB.parse_basis(got.get("description") or "")


def _validate_specs(nodes, log: _Log) -> list[dict]:
    """노드 명세를 판정하고 **부모 먼저** 순서로 돌려준다."""
    if not isinstance(nodes, (list, tuple)):
        _fail(log, "nodes 는 목록이다")
    specs: list[dict] = []
    keys: set[str] = set()
    for i, raw in enumerate(nodes):
        if not isinstance(raw, dict):
            _fail(log, f"nodes[{i}] 가 dict 가 아니다")
        key = str(raw.get("key", "")).strip()
        if not key or key == MB.ROOT:
            _fail(log, f"nodes[{i}]: key 가 비었거나 예약어 {MB.ROOT!r} 다")
        if key in keys:
            _fail(log, f"key 가 겹친다: {key!r}")
        keys.add(key)
        try:
            title = _check_text(raw.get("title", ""), f"{key} 제목", required=True)
            summary = _check_text(raw.get("summary", "") or "", f"{key} 요약", required=False)
        except WayfinderError as e:
            _fail(log, str(e))
        typ = raw.get("type", "")
        if typ not in MB.NODE_TYPES:
            _fail(log, f"{key}: 모르는 타입 {typ!r} (허용 {', '.join(MB.NODE_TYPES)})")
        parent = str(raw.get("parent", MB.ROOT) or MB.ROOT).strip()
        deps = [str(d).strip() for d in (raw.get("deps") or [])]
        try:
            basis = _basis(raw.get("basis"), key)
        except WayfinderError as e:
            _fail(log, str(e))
        specs.append({"key": key, "title": title, "type": typ, "parent": parent,
                      "deps": deps, "summary": summary, "basis": basis})
    for s in specs:
        if s["parent"] not in (MB.ROOT, MB.GOAL) and s["parent"] not in keys:
            _fail(log, f"{s['key']}: 모르는 부모 {s['parent']!r}")
        if s["parent"] == s["key"]:
            _fail(log, f"{s['key']}: 자기 자신을 부모로 둘 수 없다")
        if len(set(s["deps"])) != len(s["deps"]):
            _fail(log, f"{s['key']}: 선행이 겹친다")
        for d in s["deps"]:
            if d == s["key"]:
                _fail(log, f"{s['key']}: 자기 자신을 선행으로 둘 수 없다")
            if d not in keys:
                _fail(log, f"{s['key']}: 모르는 선행 {d!r}")
    by_key = {s["key"]: s for s in specs}
    for s in specs:                                   # 부모 순환
        seen, cur = {s["key"]}, s
        while cur["parent"] not in (MB.ROOT, MB.GOAL):
            if cur["parent"] in seen:
                _fail(log, f"{s['key']}: 부모 사슬이 순환한다 — Root 에 닿지 않는다")
            seen.add(cur["parent"])
            cur = by_key[cur["parent"]]
    state: dict[str, int] = {}                        # 선행 순환 (0 방문중 · 1 끝)

    def visit(k: str, path: list[str]) -> None:
        if state.get(k) == 1:
            return
        if state.get(k) == 0:
            cyc = path[path.index(k):] + [k]
            _fail(log, "선행이 순환한다: " + " → ".join(cyc))
        state[k] = 0
        for d in by_key[k]["deps"]:
            visit(d, path + [k])
        state[k] = 1

    for s in specs:
        visit(s["key"], [])
    order: list[dict] = []
    queue = deque(s for s in specs if s["parent"] in (MB.ROOT, MB.GOAL))
    while queue:
        s = queue.popleft()
        order.append(s)
        queue.extend(c for c in specs if c["parent"] == s["key"])
    return order


def _block_from(destination: str, order: list[dict], ids: dict, fog, oos) -> MB.MapBlock:
    nodes = [MB.MapNode(ids[s["key"]], s["title"], s["type"],
                        None if s["parent"] == MB.ROOT else MB.GOAL if s["parent"] == MB.GOAL
                        else ids[s["parent"]], WAITING,
                        [ids[d] for d in s["deps"]], "", s["summary"]) for s in order]
    return MB.MapBlock(destination=destination, diagram="", nodes=nodes,
                       fog=[str(x) for x in (fog or ())],
                       out_of_scope=[str(x) for x in (oos or ())])


@_root_locked
def create_map(root_id, destination, nodes, *, fog=(), out_of_scope=(), confirm=False,
               user_answer="", project="", rm=None, logf=None) -> dict:
    """Root 에 지도를 만든다. `confirm=False` 는 미리보기뿐 — Redmine 쓰기 0건.

    `nodes` = `[{"key", "title", "type", "parent": "Root"|<key>, "deps": [keys], "summary"}]`.
    `#1036` — **Redmine 일감은 만들지 않는다.** 노드는 지도에만 예정 노드(키 P1·P2…, 부모 먼저 순서)로
    올라가고, 일감은 선점(`claim`) 때 생긴다. `confirm=True` 는 `user_answer` 가 있어야 돈다 — 쓰기는
    Root 본문 하나다. `project` 는 받기만 한다(일감은 `claim(project=…)` 이 만든다).
    """
    log, rm = _log_of(logf), _port(rm)
    rid = _issue_id(root_id, "Root")
    order = _validate_specs(nodes, log)
    # `#1028` — 맵은 목적지 + 지금 집을 수 있는 첫 노드에서 시작해 자란다(#982 조사·리포트 206 §2).
    #    처음부터 선행 사슬을 깔면 설계서를 먼저 다 만드는 분산 작업(work) 방식으로 되돌아간다.
    if not order:
        return _refuse(log, "첫 노드가 없다 — 맵은 목적지와 지금 집을 수 있는 노드 하나 이상으로 시작한다")
    chained = [s["key"] for s in order if s["deps"]]
    if chained:
        return _refuse(log, f"선행이 걸린 노드는 처음에 만들지 않는다: {', '.join(chained)} — 처음 노드는 지금 집을 수 "
                            "있어야 하고, 나머지는 앞 노드가 끝난 뒤 제안·등록(propose_node → register_node)으로 붙인다")
    by_key = {s["key"]: s for s in order}
    bare = []
    for s in order:                                   # 🔴 #1079 — 첫 노드엔 선행이 없으니 부모 사슬만 본다
        cur, prefilled = s, False
        while cur["parent"] not in (MB.ROOT, MB.GOAL):
            cur = by_key[cur["parent"]]
            prefilled = prefilled or cur["type"] == PREFILL
        if s["type"] == WORK and not prefilled and s["basis"] is None:
            bare.append(s["key"])
    if bare:
        return _refuse(log, _basis_missing_why(bare), missing_basis=bare)
    if confirm and not str(user_answer or "").strip():
        return _refuse(log, "confirm=True 인데 사용자 답(user_answer)이 없다 — 등록하지 않는다")
    root = _get(rm, rid)
    body = root.get("description") or ""
    try:
        existing = MB.parse(body)
    except MB.MapError as e:
        return _refuse(log, f"Root #{rid} 에 깨진 지도 영역이 이미 있다 — {e}")
    if existing is not None:
        return _refuse(log, f"Root #{rid} 에 지도 영역이 이미 있다 — 두 번째 지도는 만들지 않는다")
    tmp = {s["key"]: f"{MB.PLANNED_PREFIX}{i}" for i, s in enumerate(order, start=1)}
    try:
        preview_block = compute_states(_block_from(destination, order, tmp, fog, out_of_scope))
        preview = _map_call(MB.render, preview_block)
    except WayfinderError as e:
        _fail(log, str(e))
    basis = {tmp[s["key"]]: s["basis"] for s in order if s["basis"] is not None}
    for k, b in basis.items():
        log(_basis_note(k, b))
    if not confirm:
        writes = [f"update_issue Root #{rid} — 본문에 지도 영역(예정 노드 {', '.join(tmp.values())}) + 노트"]
        log(f"미리보기 Root #{rid} — 예정 노드 {len(order)}개 · 일감 0(선점 때 생긴다) · 실제 쓰기 0건")
        return {"ok": True, "confirmed": False, "preview": preview, "temp_ids": tmp, "basis": basis,
                "note": "노드는 예정 키(P<n>)로 지도에만 오른다 — Redmine 일감은 선점(claim) 때 생긴다(#1036)",
                "writes": writes, "log": log.lines}

    log(f"등록 시작 Root #{rid} — 사용자 답: {user_answer}")
    created: dict[str, str] = dict(tmp)
    block = preview_block
    basis_lines = "".join(f"\n{_basis_note(k, b)}" for k, b in basis.items())
    notes = (f"Wayfinder 지도 등록 — 예정 노드 {len(created)}개({', '.join(created.values())}) · "
             f"Redmine 일감은 선점 때 만든다{basis_lines}\n사용자 답: {user_answer}")
    try:
        _write_root(rm, rid, body, block, notes, log)
    except WayfinderTransportError as e:
        return _stopped(log, "Root 본문", str(e), [])
    return {"ok": True, "confirmed": True, "created": created, "relations": [],
            "frontier": _frontier_list(block), "log": log.lines}


# ── sync ─────────────────────────────────────────────────────────────────

def _sync(rid: int, closed_node, note: str, rm, log: _Log) -> dict:
    body, block = _load(rm, rid)
    diffs = _differences(rm, rid, block)
    if diffs:
        return _refuse(log, f"Root #{rid} 지도와 Redmine 이 어긋난다 — 고치지 않는다 ({len(diffs)}건)",
                       differences=diffs)
    if closed_node is not None:
        cid = _issue_id(closed_node, "마감 노드")
        n = block.node(cid)
        if n is None:
            return _refuse(log, f"#{cid} 는 Root #{rid} 지도의 노드가 아니다")
        ciss = _get(rm, cid)
        status = ciss.get("status")
        if status != DONE:
            return _refuse(log, f"#{cid} 의 Redmine 상태가 「{status}」다 — 「{DONE}」일 때만 완료로 옮긴다")
        if n.state != DONE and cid in block.restart:  # 🔴 #1350 — 대조에 「필요 없음」이 있던 재시작 노드는 롤백됨 절에
            line = _rollback_line(block, cid, ciss.get("description") or "")
            if line and line not in block.rollback:
                block.rollback.append(line)
                log(f"롤백됨 + {line}")
        if n.state != DONE:
            log(f"#{cid} 상태 {n.state} → {DONE}")
            fresh = n.state != REVERIFY
            n.state = DONE
            if fresh:
                _add_pending(block, _impact_candidates(block, cid, rm), log)
    new = compute_states(block)
    new_body = _map_call(MB.put, body, new)
    changed = new_body != body
    if changed:
        try:
            _write_root(rm, rid, body, new, note or NOTE_DEFAULT, log)
        except WayfinderTransportError as e:
            return _stopped(log, "Root 본문", str(e), [])
    else:
        log(f"Root #{rid} 지도 변화 없음 — 쓰지 않는다")
    nxt = next_action(new)
    if closed_node is not None:
        cand = _verdict_candidates(rm, new, _issue_id(closed_node, "마감 노드"))
        if cand:
            nxt["candidates"] = cand
            nxt["say"] += (" · 판정표 후보 — 「현재 문제점 수정」 노드: " + (", ".join(cand["fix"]) or "없음")
                           + " / 안개: " + (", ".join(cand["fog"]) or "없음")
                           + " (등록은 제안·동의 뒤, wayfinder_propose_tool·wayfinder_edit_propose_tool fog_add)")
    try:                                           # `#1400` — 마감은 막지 않고 알린다(지도는 이미 썼다)
        nxt = with_title_gaps(nxt, title_gaps(rm, new))
    except WayfinderTransportError as e:
        log(f"[주의] 제목 대조를 못 했다 — {e}")
    log(f"다음 행동({nxt['kind']}) — {nxt['say']}")
    return {"ok": True, "changed": changed, "frontier": _frontier_list(new), "next": nxt, "log": log.lines}


def _rollback_line(block: MB.MapBlock, cid, body: str) -> str:
    """`#1350` — 마감하는 재시작 노드의 지금 골 기준 대조에 「필요 없음」이 있으면 롤백됨 절 한 줄, 없으면 ""."""
    try:
        rows = CB.parse(body)
        current = CB.goal_of(body) == CB.goal_key(block.destination)
    except CB.CompareError:
        return ""
    if not current or not CB.has_unneeded(rows):
        return ""
    heads = CB.prev_sections(body)
    m = re.search(r"\d{4}-\d{2}-\d{2}", heads[-1]) if heads else None
    gist = "필요 없음: " + ", ".join(r.target for r in rows if r.verdict == CB.UNNEEDED)
    return MB.rollback_text(cid, m.group(0) if m else _today(), gist)


def _impact_candidates(block: MB.MapBlock, cid, rm=None) -> list:
    """🔴 `#1096` — 노드 마감이 흔들 수 있는 완료 노드: 그 노드의 선행 · 부모 사슬(Root·목적지 전까지) ·
    basis 대상(노드 일감 근거 줄의 자료가 바닥 판정표에 있으면 그 프리필 노드).

    Root 직속 형제 전체는 보지 않는다 — 결론이 이어진 자리만 후보다. 각 후보는 `MB.Pending`."""
    n = block.node(cid)
    trigger = f"{MB.label(cid)} 마감"
    out: list = []
    for d in n.deps:
        if not MB.is_fog_key(d) and block.node(d) is not None and block.node(d).state == DONE:
            out.append(MB.Pending(d, trigger, "선행"))
    cur = n.parent
    while cur is not None and cur != MB.GOAL:
        p = block.node(cur)
        if p.state == DONE and all(x.node != cur for x in out):
            out.append(MB.Pending(cur, trigger, "부모 사슬"))
        cur = p.parent
    basis = node_basis(rm, cid) if rm is not None else None
    if basis:
        hit = map_verdicts(block, get=rm.get_issue).get(basis["material"])
        if hit and hit[1] != cid and all(x.node != hit[1] for x in out):
            out.append(MB.Pending(hit[1], trigger, "basis 대상"))
    return out


GOAL_CHANGE = "목적지 변경"


def _goal_candidates(block: MB.MapBlock, rm) -> list:
    """🔴 `#1096` — 목적지가 바뀌면 옛 골 기준으로 만든 완료물 세 묶음을 판정 대기 후보로 낸다.

    ① 골 쪽 완료 노드(부모 사슬이 「목적지」) ② 판정표가 있는 완료 바닥 프리필 ③ 판정 「맞음」을 basis 로 삼은
    완료 작업 노드(노드 일감 근거 줄). 노드마다 한 줄(먼저 잡힌 까닭)."""
    out: list = []
    seen: set = set()

    def add(nid, why):
        if nid not in seen:
            seen.add(nid)
            out.append(MB.Pending(nid, GOAL_CHANGE, why))

    nodes = sorted(block.nodes, key=lambda x: MB.id_key(x.id))
    for n in nodes:
        if n.state == DONE and side_of(block, n.id) == "goal":
            add(n.id, "골 쪽")
    verdicts = map_verdicts(block, get=rm.get_issue)
    for _target, (_verdict, by) in sorted(verdicts.items()):
        add(by, "판정표")
    agreed = {t for t, (v, _by) in verdicts.items() if v == "맞음"}
    for n in nodes if agreed else ():           # `#1304` R858-1·R861-6 — 「맞음」 0 이면 근거 조회 없음
        if n.state == DONE and n.type == WORK and n.id not in seen:
            basis = node_basis(rm, n.id)
            if basis and basis["material"] in agreed:
                add(n.id, "basis 의존")
    return out


def pending_gate_why(block: MB.MapBlock) -> str:
    """🔴 `#1096` 선점·분산 발주 관문의 거절 사유 — 영향 판정 대기 줄과 쓸 도구."""
    rows = " / ".join(MB.pending_text(p) for p in block.pending)
    return (f"영향 판정 미기록 — 대기: {rows}. wayfinder_impact_tool 로 판정(영향 없음+근거 · 흔들림+대상+사유)한 뒤 "
            "다음 노드를 선점·발주한다")


def _add_pending(block: MB.MapBlock, rows: list, log: _Log) -> None:
    """대기 줄을 더한다 — 같은 (노드·계기)는 한 번만."""
    have = {(p.node, p.trigger) for p in block.pending}
    for p in rows:
        if (p.node, p.trigger) in have:
            continue
        block.pending.append(p)
        have.add((p.node, p.trigger))
        log(f"영향 판정 대기 + {MB.pending_text(p)}")


@_root_locked
def sync(root_id, *, closed_node=None, note="", rm=None, logf=None) -> dict:
    """대조 → (마감 노드를 완료로) → 상태 재계산 → **바뀌었을 때만** Root 본문을 쓴다.

    대조에 차이가 있으면 아무것도 쓰지 않고 차이 목록으로 거절한다. `closed_node` 는 Redmine 상태가
    「완료」일 때만 완료로 옮긴다. 다른 노드의 재검증은 완료로 되돌리지 않는다(`mark_verified` 몫).
    """
    log, rm = _log_of(logf), _port(rm)
    return _sync(_issue_id(root_id, "Root"), closed_node, note, rm, log)


def on_node_closed(issue_id, *, rm=None, logf=None, lock_root=None) -> dict:
    """닫힌 일감에 노드 표지가 있으면 그 Root 를 sync 한다. 표지가 없으면 아무것도 쓰지 않는다.

    `#1093` — 그 sync 는 Root 잠금 안에서 한다(`_root_lock`, 잠금 위치 `lock_root`).
    """
    given, log, rm = rm, _log_of(logf), _port(rm)
    iid = _issue_id(issue_id, "일감")
    iss = _get(rm, iid)
    try:
        marker = MB.parse_node(iss.get("description") or "")
    except MB.MapError as e:
        return _refuse(log, f"#{iid} 노드 표지가 깨졌다 — {e}")
    if marker is None:
        log(f"#{iid} 노드 표지 없음 — 건너뜀")
        return {"ok": True, "skipped": "노드 표지 없음", "log": log.lines}
    with _root_lock(marker.root, given, lock_root):
        return _sync(marker.root, iid, f"노드 #{iid} 마감 — 맵 갱신", rm, log)


# ── 새 노드 ──────────────────────────────────────────────────────────────

def _proposal(block: MB.MapBlock, rid: int, title, type_, parent, deps, summary,
              graduates=None, *, exact: bool = False, basis=None, verdicts=None) -> dict:
    title = _check_text(title, "제목", required=True)
    grad = None if graduates is None else _pick(block.fog, graduates, "안개", exact=exact)
    summary = _check_text(summary or "", "요약", required=False)
    if type_ not in MB.NODE_TYPES:
        raise WayfinderError(f"모르는 타입 {type_!r} (허용 {', '.join(MB.NODE_TYPES)})")
    if parent in (None, MB.ROOT):
        parent_id = None
    elif parent == MB.GOAL:                      # 🔴 `#1091` — 골 쪽 나무의 끝(목적지에서 거꾸로 자란다)
        parent_id = MB.GOAL
    else:
        parent_id = _node_ref(parent, "부모")
        if parent_id == rid:
            parent_id = None
        elif block.node(parent_id) is None:
            raise WayfinderError(f"부모 {MB.label(parent_id)} 가 지도에 없다")
    dep_ids = []
    fogs = MB.fog_keys(block.fog)
    for d in deps or ():
        if isinstance(d, str) and MB.is_fog_key(d.strip()):  # 🔴 `#1091` — 아직 모르는 중간을 선행으로
            did = d.strip()
            if did not in fogs:
                raise WayfinderError(f"선행 안개 {did} 가 지도에 없다 (지금 안개: {_listing(block.fog)})")
            if grad is not None and MB.fog_key(grad) == did:
                raise WayfinderError(f"{did} 는 이 노드가 졸업시키는 안개다 — 자기 선행으로 걸 수 없다")
        else:
            did = _node_ref(d, "선행")
            if block.node(did) is None:
                raise WayfinderError(f"선행 {MB.label(did)} 가 지도에 없다")
        if did in dep_ids:
            raise WayfinderError(f"선행이 겹친다 {MB.label(did)}")
        dep_ids.append(did)
    path: list = []                              # 붙는 자리 → Root
    cur = parent_id
    while cur is not None and cur != MB.GOAL:
        path.append(cur)
        cur = block.node(cur).parent
    end = cur                                     # None(Root) 또는 GOAL — 이 나무의 끝
    containers: list = [*path, end]               # 각 단계의 형제 묶음(부모) — 마지막은 Root 또는 목적지
    me = f"{title} {summary}"
    duplicates = []
    for level, cont in enumerate(containers):
        for n in block.nodes:
            if n.parent != cont:
                continue
            score = _score(me, f"{n.title} {n.summary}")
            if score > 0:
                duplicates.append({"id": n.id, "title": n.title, "level": level, "score": score})
    duplicates.sort(key=lambda x: (-x["score"], x["level"], MB.id_key(x["id"])))
    basis = _basis(basis, "제안")
    # 🔴 #1079 — 작업 노드는 부모 사슬·선행에 프리필이 있거나, 기존 자료가 그 질문에 답한다는 근거가 있어야 한다.
    prefilled = any(block.node(i).type == PREFILL for i in [*path, *dep_ids] if not MB.is_fog_key(i))
    if type_ == WORK and not prefilled and basis is None:
        raise _RuleRefusal(_basis_missing_why([f"「{title}」"]), missing_basis=[title])
    # 🔴 #1091 ⓒ — 근거가 바닥 판정표의 대상이면 그 판정이 「맞음」이어야 한다(잘못 짜인 기존 코드를 근거로 삼지 않는다).
    if basis is not None and verdicts and basis["material"] in verdicts:
        got, by = verdicts[basis["material"]]
        if got != "맞음":
            raise _RuleRefusal(f"근거 「{basis['material']}」는 {MB.label(by)} 판정표에서 「{got}」이다 — 맞음인 것만 "
                               "근거가 된다. 틀림이면 그것을 고치는 노드를, 모름이면 안개를 먼저 둔다(#1091)",
                               basis_verdict={"target": basis["material"], "verdict": got, "node": by})
    return {"proposal": {"root": rid, "title": title, "type": type_, "parent": parent_id,
                         "deps": dep_ids, "summary": summary, "graduates": grad, "basis": basis},
            "duplicates": duplicates, "path": [*path, rid]}


def propose_node(root_id, title, type, parent, *, deps=(), summary="", graduates=None,  # noqa: A002
                 basis=None, rm=None, logf=None) -> dict:
    """새 노드 제안. **Redmine 쓰기 0건.**

    `graduates` = 이 노드로 **졸업**시킬 안개 한 줄 — 글 그대로 또는 1부터 센 번호(`#1000` T1).
    제안의 `"graduates"` 에는 고른 글이 담긴다(없으면 None). 모르는 줄은 지금 안개 목록과 함께
    `WayfinderError`.

    `parent` = "Root" 또는 노드 번호. 중복 후보는 붙는 자리에서 Root 까지 **모든 단계의 형제**
    (각 조상의 직속 자식, Root 직속 포함)와 비교한 점수(>0)를 높은 순으로 낸다 — 판정하지 않는다.
    🔴 `#1096` — 노드 추가는 재검증을 걸지 않는다. 재검증 후보는 노드 마감·목적지 변경 때 「영향 판정 대기」로 오른다.
    `path` = 붙는 자리부터 Root 까지의 번호.
    """
    log, rm = _log_of(logf), _port(rm)
    rid = _issue_id(root_id, "Root")
    block = compute_states(_load(rm, rid)[1])
    try:
        p = _proposal(block, rid, title, type, parent, deps, summary, graduates, basis=basis,
                      verdicts=map_verdicts(block, get=rm.get_issue) if basis else None)
    except _RuleRefusal as e:
        return _refuse(log, str(e), **e.extra)
    except WayfinderError as e:
        _fail(log, str(e))
    grad = p["proposal"]["graduates"]
    if p["proposal"]["basis"] is not None:
        log(_basis_note("제안", p["proposal"]["basis"]))
    if p["proposal"]["parent"] not in (None, MB.GOAL):     # 🔴 `#1236` — 등록 조건을 미리 알린다(쓰기 0)
        p["parent_check"] = PARENT_CHECK
        log(f"부모 {MB.label(p['proposal']['parent'])} — {PARENT_CHECK}")
    log(f"제안 Root #{rid} 「{p['proposal']['title']}」 — 중복 후보 {len(p['duplicates'])}건 · "
        f"안개 졸업 {grad if grad is not None else '없음'} · 쓰기 0건")
    return {"ok": True, **p, "log": log.lines}


PARENT_CHECK = ("부모가 노드다 — 등록 때 prompt_id(현재 턴 입력 ID)가 필요하고, 그 턴의 사용자 입력 원문에 부모 표기"
                "(#N·N·P<n>)가 있어야 등록된다(#1236). 사용자가 고르지 않았으면 부모를 Root 로 다시 제안한다")


def _mentions(text: str, parent) -> bool:
    """`#1236` — 사용자 원문이 그 부모를 가리키는가: 번호는 `#N`·`N`(앞뒤가 숫자 아님), 예정 키는 `P<n>`."""
    if isinstance(parent, str) and MB.is_planned(parent):
        pattern = rf"(?<![A-Za-z0-9]){re.escape(parent)}(?!\d)"
        return re.search(pattern, text, re.IGNORECASE) is not None
    # `#1304` R839-2·R840-2 — P1235·F1235 안의 숫자는 번호 언급이 아니다(#N·N·N번은 그대로)
    return re.search(rf"(?<![A-Za-z0-9]){int(parent)}(?!\d)", text) is not None


def _parent_consent(parent, user_answer, prompt_id, prompts, project="") -> str | None:
    """`#1236` — 노드 부모를 사용자가 골랐다는 근거를 입력 장부와 대조한다. 통과면 None, 아니면 거절 사유."""
    if parent is None or parent == MB.GOAL:
        return None
    name = MB.label(parent)
    tail = " — Root 로 다시 제안하거나 사용자에게 부모를 물어라"
    if not str(prompt_id or "").strip():
        return f"부모 {name} 은 사용자가 고른 근거가 없다 (prompt_id 없음){tail}"
    if prompts is None:
        from master import interview_ledger as IL

        def prompts(pid):
            return IL.current_prompt(IL.default_root(project), pid)     # `#1304` R839-1·R840-1
    try:
        text = str(prompts(prompt_id).get("text") or "")
    except Exception as e:                               # noqa: BLE001 — 조회 실패는 근거 없음으로 막는다
        return f"부모 {name} 은 사용자가 고른 근거가 없다 (입력 장부 조회 실패: {e}){tail}"
    if text != str(user_answer):
        return f"부모 {name} 은 사용자가 고른 근거가 없다 (user_answer 가 현재 턴 입력 원문과 다르다){tail}"
    if not _mentions(text, parent):
        return f"부모 {name} 은 사용자가 고른 근거가 없다 (입력 원문에 {name} 표기가 없다){tail}"
    return None

@_root_locked
def register_node(root_id, proposal, *, user_answer, prompt_id="", prompts=None, project="", rm=None,
                  logf=None) -> dict:
    """제안을 등록한다. `user_answer` 가 있어야 돈다. 대조에 차이가 있으면 거절.

    `#1036` — **Redmine 일감은 만들지 않는다.** 새 노드는 예정 키(P<n>)로 지도에만 오르고, 선행도 지도에만
    적힌다(일감·blocks 는 선점 `claim` 때). 순서: 상태 재계산 → Root 본문.
    🔴 `#1096` — 노드 추가는 완료 노드를 「재검증」으로 바꾸지 않는다(종전 #982 B 는 Root 직속 지도에서 완료 노드
    전부를 매번 재검증으로 보냈다). 중복 후보는 **지금 지도로 다시 계산한다**(제안 뒤 지도가 바뀌었을 수 있다).
    `proposal["graduates"]` 가 있으면 지금 안개에서 **글 그대로** 다시 찾는다 — 사라졌으면 쓰기 0건으로
    거절하고, 있으면 노드 줄과 **같은 Root 쓰기**에서 안개에서 걷는다(노트 「안개 졸업: <글> → #<새>」).
    🔴 `#1236` — 부모가 Root·목적지가 아닌 **노드**면 `prompt_id`(현재 턴 입력 ID)가 있어야 한다. 입력 장부의 그 턴
    원문이 `user_answer` 와 같고 원문에 그 부모 표기(`#N`·`N`·`P<n>`)가 있어야 등록한다 — 아니면 쓰기 0 거절.
    `prompts` 는 `prompt_id → {"text", ...}` 조회(기본 `interview_ledger.current_prompt`, 검사 대역용).
    """
    log, rm = _log_of(logf), _port(rm)
    rid = _issue_id(root_id, "Root")
    if not str(user_answer or "").strip():
        return _refuse(log, "사용자 답(user_answer)이 없다 — 노드를 등록하지 않는다")
    if not isinstance(proposal, dict):
        _fail(log, "proposal 은 propose_node 결과의 proposal dict 다")
    if proposal.get("root") not in (None, rid):
        return _refuse(log, f"제안의 Root #{proposal.get('root')} ≠ #{rid}")
    root = _get(rm, rid)
    body = root.get("description") or ""
    block = _parse_map(body, rid)
    if block.halt or block.restart:                # 🔴 #1350 — 정지·재시작 중에는 노드를 붙이지 않는다
        return _refuse(log, restart_gate_why(block))
    diffs = _differences(rm, rid, block)
    if diffs:
        return _refuse(log, f"Root #{rid} 지도와 Redmine 이 어긋난다 — 등록하지 않는다 ({len(diffs)}건)",
                       differences=diffs)
    refusal = _title_gate(rm, block, log)          # `#1400`
    if refusal:
        return refusal
    try:
        p = _proposal(compute_states(block), rid, proposal.get("title"), proposal.get("type"),
                      proposal.get("parent"), proposal.get("deps"), proposal.get("summary", ""),
                      proposal.get("graduates"), exact=True, basis=proposal.get("basis"),
                      verdicts=map_verdicts(block, get=rm.get_issue) if proposal.get("basis") else None)
    except _Conflict as e:
        return _refuse(log, f"Root #{rid} 지도가 제안 뒤 바뀌었다 — 등록하지 않는다 ({e})")
    except _RuleRefusal as e:
        return _refuse(log, str(e), **e.extra)
    except WayfinderError as e:
        _fail(log, str(e))
    pr = p["proposal"]
    why = _parent_consent(pr["parent"], user_answer, prompt_id, prompts, project)
    if why:
        return _refuse(log, why, parent=MB.label(pr["parent"]))
    nid = _next_key(block)
    log(f"예정 노드 {nid} 「{pr['title']}」 — 일감은 선점 때 만든다(#1036)")
    block.nodes.append(MB.MapNode(nid, pr["title"], pr["type"], pr["parent"], WAITING,
                                  list(pr["deps"]), "", pr["summary"]))
    if pr["graduates"] is not None:
        block.fog = [x for x in block.fog if x != pr["graduates"]]
        log(f"안개 졸업 「{pr['graduates']}」 → {MB.label(nid)}")
        gkey = MB.fog_key(pr["graduates"])
        if gkey:                                   # 🔴 `#1091` — 두 쪽이 만난다: 그 안개를 기다리던 노드가 새 노드에 이어진다
            for x in block.nodes:
                if gkey in x.deps:
                    x.deps = [nid if d == gkey else d for d in x.deps]
                    log(f"이음 {MB.label(x.id)} 선행 {gkey} → {MB.label(nid)}")
    try:
        new = compute_states(block)
    except WayfinderError as e:                    # `#1301` R498-1 — 예정 노드는 일감 0: 생긴 것이 없다
        return _stopped(log, "상태 계산", str(e), [])
    grad_note = f"\n안개 졸업: {pr['graduates']} → {MB.label(nid)}" if pr["graduates"] is not None else ""
    basis_note = f"\n{_basis_note(nid, pr['basis'])}" if pr["basis"] is not None else ""
    if basis_note:
        log(basis_note.strip())
    notes = (f"예정 노드 {nid} 「{pr['title']}」 추가(일감은 선점 때){grad_note}{basis_note}\n"
             f"사용자 답: {user_answer}")
    try:
        _write_root(rm, rid, body, new, notes, log)
    except WayfinderTransportError as e:           # `#1301` R500-1 — create_map 과 같이 []
        return _stopped(log, "Root 본문", str(e), [])
    return {"ok": True, "id": nid, "duplicates": p["duplicates"],
            "graduated": pr["graduates"], "frontier": _frontier_list(new), "log": log.lines}


# ── 지도 편집 (`#1000` T2) ────────────────────────────────────────────────

_SECTION_NAMES = {"destination": "목적지", "fog": "안개", "out_of_scope": "범위 밖", "nodes": "노드",
                  "halt": "정지", "restart": "재시작"}


def _no_text(op: str, text) -> None:
    if text not in (None, ""):
        raise WayfinderError(f"{op}: text 를 받지 않는다 — 대상(target)과 근거(reason)만 쓴다")


def _need_reason(op: str, reason: str) -> str:
    if not reason:
        raise WayfinderError(f"{op}: 결정 근거(reason)가 필요하다 — Root 노트에 남는다")
    return reason


def _no_dup(items: list[str], text: str, what: str) -> None:
    if text in items or (what == "안개" and any(MB.fog_text(x) == MB.fog_text(text) for x in items)):
        raise _Conflict(f"{what} 에 이미 있는 줄이다: {text!r}")


def _unlink_fog(b: MB.MapBlock, line: str) -> list[str]:
    """`#1091` — 안개가 노드 없이 걷히면(해소·범위 밖) 그 키를 선행으로 걸던 노드에서 키를 뺀다. 뺀 노드 목록."""
    key = MB.fog_key(line)
    out = []
    if key:
        for x in b.nodes:
            if key in x.deps:
                x.deps = [d for d in x.deps if d != key]
                out.append(f"{MB.label(x.id)} 선행 {key} 해제")
    return out


def _plan_fog_add(b: MB.MapBlock, target, text, reason, exact) -> dict:
    if target is not None:
        raise WayfinderError(f"{FOG_ADD}: target 을 받지 않는다 — 새 줄은 text 로 준다")
    text = _check_line(text, "안개")
    _no_dup(b.fog, text, "안개")
    b.fog.append(text)
    return {"target": None, "text": text, "sections": ("fog",)}


def _plan_fog_resolve(b, target, text, reason, exact) -> dict:
    _no_text(FOG_RESOLVE, text)
    _need_reason(FOG_RESOLVE, reason)
    line = _pick(b.fog, target, "안개", exact=exact)
    b.fog.remove(line)
    return {"target": line, "text": "", "sections": ("fog",), "unlinks": _unlink_fog(b, line)}


def _plan_fog_to_out(b, target, text, reason, exact) -> dict:
    _no_text(FOG_TO_OUT, text)
    _need_reason(FOG_TO_OUT, reason)
    line = _pick(b.fog, target, "안개", exact=exact)
    moved = _check_line(f"{MB.fog_text(line)}{OUT_SEP}{reason}", "범위 밖")   # `#1091` 범위 밖엔 안개 키를 옮기지 않는다
    _no_dup(b.out_of_scope, moved, "범위 밖")
    b.fog.remove(line)
    b.out_of_scope.append(moved)
    return {"target": line, "text": moved, "sections": ("fog", "out_of_scope"), "unlinks": _unlink_fog(b, line)}


def _plan_destination(b, target, text, reason, exact) -> dict:
    if b.halt:                                       # `#1350` — 정지 중의 골 변경은 골 재지정이다
        raise _RuleRefusal(f"지도 정지 중이다 — 골은 op {DESTINATION_RESET} 로 다시 정한다")
    if target is not None:
        raise WayfinderError(f"{DESTINATION}: target 을 받지 않는다 — 새 목적지는 text 로 준다")
    text = _check_line(text, "목적지")
    if text == b.destination:
        raise _Conflict("목적지가 지금과 같다 — 바뀌는 것이 없다")
    b.destination = text
    return {"target": None, "text": text, "sections": ("destination",)}


def _plan_halt(b, target, text, reason, exact) -> dict:
    """`#1350` — 골 오류로 지도를 멈춘다. 사유(reason) 한 줄이 「정지」 절에 남는다."""
    if target is not None:
        raise WayfinderError(f"{HALT}: target 을 받지 않는다 — 사유는 reason 으로 준다")
    _no_text(HALT, text)
    _need_reason(HALT, reason)
    if b.halt:
        raise _Conflict(f"이미 정지 중이다 — {b.halt}")
    b.halt = _check_line(reason, "정지 사유")
    return {"target": None, "text": b.halt, "sections": ("halt",)}


def _plan_destination_reset(b, target, text, reason, exact) -> dict:
    """`#1350` — 정지 중에만. 목적지를 바꾸고, 이전 노드는 그대로 두되 완료 노드를 「재검증」으로 돌리고
    지금 표의 노드 전부를 재시작 ③ 대상으로 적는다. 영향 판정 대기는 비운다(전부 다시 보므로). 정지를 푼다."""
    if not b.halt:
        raise _RuleRefusal(f"정지 중이 아니다 — 골 재지정은 op {HALT} 로 멈춘 뒤에 한다")
    if target is not None:
        raise WayfinderError(f"{DESTINATION_RESET}: target 을 받지 않는다 — 새 목적지는 text 로 준다")
    text = _check_line(text, "목적지")
    same = text == b.destination                 # `#1350` — 재지정의 목적은 재시작이다: 같은 문장도 받는다
    b.destination = text
    b.halt = ""
    b.pending = []
    old = sorted((n.id for n in b.nodes), key=MB.id_key)
    turned = []
    for n in b.nodes:
        if n.state == DONE:
            n.state = REVERIFY
            turned.append(n.id)
    b.restart = sorted(set(b.restart) | set(old), key=MB.id_key)
    return {"target": None, "text": text, "sections": ("destination", "halt", "nodes"),
            "extra": {"restart": list(b.restart), "reverify": turned, "same_text": same}}


def _plan_restart_reopen(b, target, text, reason, exact) -> dict:
    """`#1350` 보정 — 지도는 바꾸지 않는다. 재시작 중일 때만. 열 일감은 Redmine 을 읽어 propose/apply 가 정한다."""
    if b.halt:
        raise _RuleRefusal(f"지도 정지 중이다 — 골 재지정(op {DESTINATION_RESET})이 먼저다")
    if not b.restart:
        raise _RuleRefusal("재시작 중이 아니다 — 다시 열 이전 노드가 없다")
    if target is not None:
        raise WayfinderError(f"{RESTART_REOPEN}: target 을 받지 않는다 — 재시작 절의 노드 전부가 대상이다")
    _no_text(RESTART_REOPEN, text)
    return {"target": None, "text": "", "sections": ("restart",)}


def _reopen_targets(rm, block: MB.MapBlock) -> list:
    """`#1350` 보정 대상 — 재시작 절의 일감 있는 노드 중 지도는 재검증인데 Redmine 이 「완료」인 것(번호 순)."""
    out = []
    for nid in sorted(block.restart, key=MB.id_key):
        n = block.node(nid)
        if n is None or MB.is_planned(nid) or n.state != REVERIFY:
            continue
        if _get(rm, nid).get("status") == DONE:
            out.append(nid)
    return out


def _plan_out_edit(b, target, text, reason, exact) -> dict:
    line = _pick(b.out_of_scope, target, "범위 밖", exact=exact)
    text = _check_line(text, "범위 밖")
    if text == line:
        raise _Conflict("범위 밖 줄이 지금과 같다 — 바뀌는 것이 없다")
    _no_dup(b.out_of_scope, text, "범위 밖")
    b.out_of_scope[b.out_of_scope.index(line)] = text
    return {"target": line, "text": text, "sections": ("out_of_scope",)}


def _plan_out_to_fog(b, target, text, reason, exact) -> dict:
    line = _pick(b.out_of_scope, target, "범위 밖", exact=exact)
    if text in (None, ""):
        text = line.rsplit(OUT_SEP, 1)[0] if OUT_SEP in line else line
    text = _check_line(text, "안개")
    _no_dup(b.fog, text, "안개")
    b.out_of_scope.remove(line)
    b.fog.append(text)
    return {"target": line, "text": text, "sections": ("fog", "out_of_scope")}


def _node_row(n: MB.MapNode) -> str:
    """노드 표 한 줄의 요지 — 노트·미리보기용(`#번호 제목 — 상태 (선행 …)`)."""
    deps = f" (선행 {'·'.join(MB.label(d) for d in n.deps)})" if n.deps else ""
    return f"{MB.label(n.id)} {n.title} — {n.state}{deps}"


def _plan_node_out(b, target, text, reason, exact) -> dict:
    """노드를 표에서 빼고 범위 밖에 「#<번호> <제목> — <근거>」를 붙인다(`#1000` T3).

    다른 노드의 선행에서도 걷고 상태를 다시 계산한다(그 노드만 기다리던 노드는 Frontier 가 될 수 있다).
    파생 자식이 있으면(사용자 결정 A)·이미 완료면 `_RuleRefusal`, 지도에 없으면 `_Conflict`.
    """
    _no_text(NODE_OUT, text)
    _need_reason(NODE_OUT, reason)
    nid = _node_ref(target, "노드")
    n = b.node(nid)
    if n is None:
        now = " · ".join(f"{MB.label(x.id)} {x.title}" for x in sorted(b.nodes, key=lambda x: MB.id_key(x.id))) or "없음"
        raise _Conflict(f"{MB.label(nid)} 는 지도의 노드가 아니다 (지금 노드: {now})")
    node = {"id": n.id, "title": n.title, "state": n.state}
    if n.state == DONE:
        raise _RuleRefusal(f"{MB.label(nid)} — 이미 완료된 노드는 범위 밖으로 돌리지 않는다 — 결과가 이미 적용됐다",
                           node=node)
    children = sorted((x for x in b.nodes if x.parent == nid), key=lambda x: MB.id_key(x.id))
    if children:
        listed = " · ".join(f"{MB.label(x.id)} {x.title}" for x in children)
        raise _RuleRefusal(f"{MB.label(nid)} 에 파생 자식이 있다 — 자식부터 정리해야 범위 밖으로 돌린다: {listed}",
                           node=node, children=[{"id": x.id, "title": x.title} for x in children])
    line = _check_line(f"{MB.label(nid)} {n.title}{OUT_SEP}{reason}", "범위 밖")
    _no_dup(b.out_of_scope, line, "범위 밖")
    dependents = sorted((x.id for x in b.nodes if nid in x.deps), key=MB.id_key)
    b.nodes = [x for x in b.nodes if x.id != nid]
    for x in b.nodes:
        if nid in x.deps:
            x.deps = [d for d in x.deps if d != nid]
    b.out_of_scope.append(line)
    computed = compute_states(b)                      # 미리보기에도 바뀐 상태(Frontier)를 보인다
    b.nodes, b.diagram = computed.nodes, computed.diagram
    b.restart = computed.restart                      # `#1350` — 범위 밖으로 뺀 노드는 재시작 대상에서도 빠진다
    return {"target": nid, "text": line, "sections": ("nodes", "out_of_scope"),
            "extra": {"node": node, "children": [], "dependents": dependents}}


_EDIT_PLANNERS = {
    FOG_ADD: _plan_fog_add,
    FOG_RESOLVE: _plan_fog_resolve,
    FOG_TO_OUT: _plan_fog_to_out,
    DESTINATION: _plan_destination,
    OUT_EDIT: _plan_out_edit,
    OUT_TO_FOG: _plan_out_to_fog,
    NODE_OUT: _plan_node_out,
    HALT: _plan_halt,
    DESTINATION_RESET: _plan_destination_reset,
    RESTART_REOPEN: _plan_restart_reopen,
}


def _sections_of(b: MB.MapBlock, keys) -> dict:
    out = {}
    for k in keys:
        if k == "nodes":                              # 표는 줄 요지 글로 — 노트·제안에 그대로 싣는다
            out[k] = [_node_row(n) for n in sorted(b.nodes, key=lambda x: MB.id_key(x.id))]
        else:
            out[k] = copy.deepcopy(getattr(b, k))
    return out


def _plan_edit(block: MB.MapBlock, op, target, text, reason, *, exact: bool = False) -> dict:
    """편집 하나를 지도 **사본**에 적용한다 → {"block", "target", "text", "reason", "before", "after", "extra"}.

    대상·텍스트 판정과 `MB.render` 판정까지 여기서 끝낸다 — 쓰기 때가 아니라 제안 때 실패하도록.
    `exact=True`(적용 때)는 대상을 글로만 다시 찾는다.
    """
    if op not in _EDIT_PLANNERS:
        raise WayfinderError(f"모르는 편집 {op!r} (허용 {', '.join(_EDIT_PLANNERS)})")
    reason = _check_text(reason if reason is not None else "", "근거", required=False)
    if text is not None and not isinstance(text, str):
        raise WayfinderError(f"text 는 글이다: {text!r}")
    b = copy.deepcopy(block)
    got = _EDIT_PLANNERS[op](b, target, text if text is not None else "", reason, exact)
    _map_call(MB.render, b)
    keys = got["sections"]
    return {"block": b, "target": got["target"], "text": got["text"], "reason": reason,
            "before": _sections_of(block, keys), "after": _sections_of(b, keys),
            "extra": got.get("extra", {}), "unlinks": got.get("unlinks", [])}


def _fmt_sections(sec: dict) -> str:
    parts = []
    for k, v in sec.items():
        shown = (" · ".join(MB.label(x) if isinstance(x, int) else str(x) for x in v) or "없음") \
            if isinstance(v, list) else v
        parts.append(f"{_SECTION_NAMES.get(k, k)} [{shown}]")
    return " / ".join(parts)


def propose_edit(root_id, op, *, target=None, text="", reason="", rm=None, logf=None) -> dict:
    """지도 편집 제안 — **Redmine 쓰기 0건** (`#1000` T2).

    `op` 는 `EDIT_LABELS` 의 이름이다:
      fog_add      text(새 안개 줄) — 이미 있는 줄이면 거절
      fog_resolve  target(안개 줄) + reason(결정 근거, 필수) — 줄을 걷는다. 근거는 Root 노트에만 남는다
      fog_to_out   target(안개 줄) + reason(필수) — 범위 밖에 「<줄> — <근거>」로 옮긴다
      destination  text(새 목적지)
      out_edit     target(범위 밖 줄) + text(바꿀 글)
      out_to_fog   target(범위 밖 줄) + text(선택 — 비우면 「 — 이유」 꼬리를 뗀 글)
      node_out     target(노드 번호) + reason(필수) — 표에서 빼고 범위 밖에 「#<번호> <제목> — <근거>」.
                   제안에 `node`(번호·제목·상태) · `children`(지도 파생 자식) · `relations`(그 일감에 걸린
                   Redmine 관계 번호, 읽기만) · `dependents`(그 노드를 선행으로 둔 노드 — 선행을 잃는다)를 싣는다.
                   파생 자식이 있거나 이미 완료면 **규칙 거절 dict**(`refused`)로 돌려준다 — 목록을 봐야 하므로.
    target 은 글 그대로 또는 1부터 센 번호다(node_out 은 노드 번호). 제안의 `target` 에는 **고른 글**이 담긴다.
    """
    log, rm = _log_of(logf), _port(rm)
    rid = _issue_id(root_id, "Root")
    block = _load(rm, rid)[1]
    try:
        plan = _plan_edit(block, op, target, text, reason)
    except _RuleRefusal as e:
        return _refuse(log, f"Root #{rid} {EDIT_LABELS.get(op, op)} 거절 — {e} · 쓰기 0건", **e.extra)
    except WayfinderError as e:
        _fail(log, str(e))
    label = EDIT_LABELS[op]
    proposal = {"root": rid, "op": op, "target": plan["target"], "text": plan["text"],
                "reason": plan["reason"], "before": plan["before"], "after": plan["after"]}
    extra = ""
    if plan["unlinks"]:                           # `#1091` — 노드 없이 걷히는 안개를 기다리던 선행이 풀린다
        proposal["unlinks"] = plan["unlinks"]
        extra = " · " + " · ".join(plan["unlinks"])
    if op == RESTART_REOPEN:
        proposal["reopen"] = _reopen_targets(rm, block)
        if not proposal["reopen"]:
            return _refuse(log, f"Root #{rid} {label} 거절 — 「완료」로 남은 재시작 대상 일감이 없다 · 쓰기 0건")
        extra = " · 다시 열 일감 " + ", ".join(MB.label(x) for x in proposal["reopen"]) + f" → 「{REWORK_STATUS}」·0%"
    if op == NODE_OUT:
        rels = _relations_of(rm, plan["target"])
        proposal.update(plan["extra"], relations=sorted(r["id"] for r in rels))
        extra = (f" · 관계 {proposal['relations'] or '없음'} 삭제 예정"
                 f" · 선행을 잃는 노드 {proposal['dependents'] or '없음'}")
    log(f"편집 제안 Root #{rid} {label} — 전 {_fmt_sections(plan['before'])} → "
        f"후 {_fmt_sections(plan['after'])}{extra} · 쓰기 0건")
    return {"ok": True, "proposal": proposal, "log": log.lines}


@_root_locked
def apply_edit(root_id, proposal, *, user_answer, rm=None, logf=None, lock_root=None) -> dict:
    """편집 제안을 적용한다. `user_answer` 가 있어야 돈다. 대조에 차이가 있으면 거절.

    제안의 op·target·text·reason 으로 **지금 지도에서 다시 계산한다** — 대상이 사라졌거나 중복·변화
    없음이면 쓰기 0건으로 거절. Root 는 한 번 쓰고, 노트에 편집 이름 · 전 → 후 · 근거 · 사용자 답을 남긴다.

    node_out 은 쓰기가 셋이고 이 순서다: ① 그 노드에 걸린 관계 전부 삭제(지금 다시 읽은 목록) → ② Root
    지도(행 제거 · 다른 노드 선행에서 제거 · 범위 밖 줄 · 상태 재계산) → ③ 노드 일감 「완료」(100%) +
    노트. ①②에서 멈추면 `_stopped`(되돌리지 않는다). ③이 실패하면 지도는 이미 범위 밖이라 되돌리지 않고
    `{"ok": False, "step": "노드 닫기", "map_written": True, …}` 로 크게 알린다.
    """
    log = _log_of(logf)
    rid = _issue_id(root_id, "Root")
    if not str(user_answer or "").strip():
        return _refuse(log, "사용자 답(user_answer)이 없다 — 지도를 고치지 않는다")
    if not isinstance(proposal, dict):
        _fail(log, "proposal 은 propose_edit 결과의 proposal dict 다")
    if proposal.get("root") not in (None, rid):
        return _refuse(log, f"제안의 Root #{proposal.get('root')} ≠ #{rid}")
    op = proposal.get("op")
    if op == NODE_OUT:
        nid = _node_ref(proposal.get("target"), "노드")
        if nid in _distributed_nodes(rid, rm, lock_root):
            return _refuse(log, f"{MB.label(nid)} 는 분산 노드 배정으로 관리 중이다 — 범위 밖으로 돌리지 않는다")
    rm = _port(rm)
    body, block = _load(rm, rid)
    diffs = _differences(rm, rid, block)
    if diffs:
        return _refuse(log, f"Root #{rid} 지도와 Redmine 이 어긋난다 — 고치지 않는다 ({len(diffs)}건)",
                       differences=diffs)
    # fog_resolve·fog_to_out·node_out 의 제안 text 는 결과 표시일 뿐 입력이 아니다(out_to_fog 는 제안 때 정한 글 그대로)
    text = "" if op in (FOG_RESOLVE, FOG_TO_OUT, NODE_OUT, HALT, RESTART_REOPEN) else proposal.get("text", "")
    try:
        plan = _plan_edit(block, op, proposal.get("target"), text, proposal.get("reason", ""),
                          exact=True)
    except _RuleRefusal as e:
        return _refuse(log, f"Root #{rid} 지도가 제안 뒤 바뀌었다 — 고치지 않는다 ({e})", **e.extra)
    except _Conflict as e:
        return _refuse(log, f"Root #{rid} 지도가 제안 뒤 바뀌었다 — 고치지 않는다 ({e})")
    except WayfinderError as e:
        _fail(log, str(e))
    label = EDIT_LABELS[op]
    try:
        new = compute_states(plan["block"])
    except WayfinderError as e:
        _fail(log, str(e))
    queued: list = []
    if op == DESTINATION:                          # 🔴 #1096 — 골이 바뀌면 골 기준으로 만든 완료물을 판정 대기에
        queued = _goal_candidates(new, rm)
        _add_pending(new, queued, log)
    reopen, refusal = _restart_edit_gate(op, rid, rm, lock_root, plan, label, log)
    if refusal is not None:
        return refusal
    notes = _edit_notes(op, label, plan, queued, reopen, user_answer)
    log(f"편집 적용 Root #{rid} {label} — 사용자 답: {user_answer}")
    if op == NODE_OUT:
        return _apply_node_out(rm, rid, body, new, plan, notes, log)
    try:
        _write_root(rm, rid, body, new, notes, log)
    except WayfinderTransportError as e:
        return _stopped(log, "Root 본문", str(e), [])
    out = {"ok": True, "op": op, "before": plan["before"], "after": plan["after"],
           "pending": [MB.pending_text(p) for p in queued], "next": next_action(new), "log": log.lines}
    _restart_edit_issues(op, rm, rid, plan, reopen, user_answer, out, log)
    return out


def _restart_edit_gate(op, rid: int, rm, lock_root, plan: dict, label: str, log: _Log) -> tuple[list, dict | None]:
    """`#1350` 골 재지정·보정의 쓰기 전 관문 → (보정으로 열 일감, 거절 dict|None). 다른 op 는 ([], None)."""
    if op == DESTINATION_RESET:                    # 🔴 잠금(작업·보류·분산 배정) 중인 이전 노드가 있으면 거절
        held = sorted(set(_locked_nodes(rid, rm, lock_root)) & set(plan["extra"]["restart"]), key=MB.id_key)
        if held:
            return [], _refuse(log, "일감 잠금 중인 이전 노드가 있다 — 보류(issue_pause)·마감부터 한다: "
                               + ", ".join(MB.label(x) for x in held), locked=held)
        return [], None
    if op != RESTART_REOPEN:
        return [], None
    reopen = _reopen_targets(rm, plan["block"])    # 🔴 보정 — 지금 Redmine 으로 다시 계산한다
    if not reopen:
        return [], _refuse(log, f"Root #{rid} {label} 거절 — 「완료」로 남은 재시작 대상 일감이 없다 · 쓰기 0건")
    held = sorted(set(_locked_nodes(rid, rm, lock_root)) & set(reopen), key=MB.id_key)
    if held:
        return [], _refuse(log, "일감 잠금 중인 노드가 있다 — 보류·마감부터 한다: "
                           + ", ".join(MB.label(x) for x in held), locked=held)
    return reopen, None


def _edit_notes(op, label: str, plan: dict, queued: list, reopen: list, user_answer) -> str:
    """편집 적용의 Root 노트 — 편집 이름 · 전 → 후 · 근거 · op 별 줄 · 사용자 답."""
    lines = [f"Wayfinder 맵 편집 — {label}", f"전: {_fmt_sections(plan['before'])}",
             f"후: {_fmt_sections(plan['after'])}", f"근거: {plan['reason'] or '없음'}"]
    if plan["unlinks"]:
        lines.append(f"선행 해제: {' · '.join(plan['unlinks'])}")
    if queued:
        lines.append("영향 판정 대기: " + " / ".join(MB.pending_text(p) for p in queued))
    if op == DESTINATION_RESET:
        ex = plan["extra"]
        lines.append(f"재시작 ③ 대상(이전 노드): {' · '.join(MB.label(x) for x in ex['restart']) or '없음'}"
                     f" · 완료 → 재검증: {' · '.join(MB.label(x) for x in ex['reverify']) or '없음'}"
                     + (" · 목적지 문장 그대로 — 재시작만" if ex["same_text"] else ""))
    if op == RESTART_REOPEN:
        lines.append(f"다시 열 일감(「{REWORK_STATUS}」·0%): {' · '.join(MB.label(x) for x in reopen)}")
    lines.append(f"사용자 답: {user_answer}")
    return "\n".join(lines)


def _restart_edit_issues(op, rm, rid: int, plan: dict, reopen: list, user_answer, out: dict, log: _Log) -> None:
    """`#1350` Root 를 쓴 뒤 노드 일감 쓰기 — 골 재지정(완료였던 일감 열기·노트) · 보정(일감만 연다). 결과는 `out` 에."""
    if op == DESTINATION_RESET:                    # 🔴 완료였던 이전 노드 일감은 다시 연다 — 명세·히스토리는 그대로
        out.update(restart=plan["extra"]["restart"], reverify=plan["extra"]["reverify"],
                   **_reset_issues(rm, rid, plan, log))
    if op != RESTART_REOPEN:
        return
    done, failed = [], []                          # 지도는 그대로 — 일감만 연다(명세·플랜·노트는 그대로)
    for nid in reopen:
        err = _reopen_issue(rm, nid, rid, f"웨이파인더 재시작 보정 — 맵 Root #{rid} 골 재지정 뒤 「완료」로 남아 "
                            f"있던 이전 노드 일감을 다시 연다. 이전 작업을 새 골과 대조한 뒤 확인 닫기 또는 재작업한다\n"
                            f"사용자 답: {user_answer}", log)
        (failed if err else done).append(nid)
    out.update(reopened=done, reopen_failed=failed)
    if failed:
        out.update(ok=False, step="일감 다시 열기", map_written=True)


def _reopen_issue(rm, nid, rid: int, note: str, log: _Log) -> str:
    """`#1350` — 노드 일감을 「진행」·0% + 노트로 연다. 실패 사유 글(성공이면 "")."""
    try:
        got = rm.update_issue(nid, notes=note, status_name=REWORK_STATUS, done_ratio=0)
    except Exception as e:                           # noqa: BLE001 — 지도는 이미 썼다, 목록으로 알린다
        got = f"[주의] {type(e).__name__}: {e}"
    if str(got).startswith("[주의]"):
        log(f"[주의] #{nid} 다시 열기 실패 — {got} (지도는 이미 썼다)")
        return str(got)
    log(f"쓰기 — #{nid} 「{REWORK_STATUS}」·0% 로 다시 열기 (Root #{rid} 골 재지정)")
    return ""


def _reset_issues(rm, rid: int, plan: dict, log: _Log) -> dict:
    """🔴 `#1350` — 골 재지정 뒤 이전 노드 일감: 완료였던 노드(지도 → 재검증)는 「진행」·0% + 노트로 다시 열고,
    나머지는 노트만 남긴다. 명세·플랜·노트는 지우지 않는다(대조·롤백 근거). 실패는 지도를 되돌리지 않고 목록으로 알린다."""
    reopened, noted, failed = [], [], []
    turned = set(plan["extra"]["reverify"])
    for nid in plan["extra"]["restart"]:
        if MB.is_planned(nid):
            continue
        note = (f"웨이파인더 골 재지정 — 맵 Root #{rid} 목적지가 바뀌었다: {plan['text']}\n"
                "이 노드는 재시작 순서(①골 쪽 프리필 → ②바닥 쪽 프리필 → ③나머지)에 따라 먼저 이전 작업을 새 골과 "
                "대조한다(wayfinder_compare_tool). 옛 명세·플랜·판정표는 그대로 남아 있다")
        if nid in turned:
            err = _reopen_issue(rm, nid, rid, note, log)
            (failed if err else reopened).append(nid)
            continue
        try:
            got = rm.update_issue(nid, notes=note)
        except Exception as e:                       # noqa: BLE001
            got = f"[주의] {type(e).__name__}: {e}"
        if str(got).startswith("[주의]"):
            failed.append(nid)
            log(f"[주의] 골 재지정 노트 #{nid} 실패 — {got} (지도는 이미 썼다)")
        else:
            noted.append(nid)
            log(f"쓰기 — #{nid} 골 재지정 노트")
    return {"reopened": reopened, "noted": noted, "note_failed": failed}


def _apply_node_out(rm, rid: int, body: str, new: MB.MapBlock, plan: dict, notes: str, log: _Log) -> dict:
    """node_out 쓰기 셋 — 관계 삭제 → Root 지도 → 노드 닫기 (`#1000` T3)."""
    nid, ex = plan["target"], plan["extra"]
    result = {"op": NODE_OUT, "node": ex["node"], "dependents": ex["dependents"],
              "before": plan["before"], "after": plan["after"]}
    deleted: list[int] = []
    if MB.is_planned(nid):                            # `#1036` — 예정 노드는 일감·관계가 없다: 지도만 쓴다
        result["deleted_relations"] = deleted
        try:
            _write_root(rm, rid, body, new, notes + "\n예정 노드(일감 없음) — 관계 삭제·노드 닫기 없음", log)
        except WayfinderTransportError as e:
            return _stopped(log, "Root 본문", str(e), [], **result)
        return {"ok": True, **result, "log": log.lines}
    # ① 관계 — 열린 선행에 막힌 일감은 Redmine 이 닫지 않는다(#982 실측), 선행을 잃는 노드의 관계도 지도와 맞춘다
    for r in sorted(_relations_of(rm, nid), key=lambda x: x["id"]):
        got = rm.delete_relation(r["id"])
        if not isinstance(got, dict) or not got.get("ok"):
            why = (got.get("error") if isinstance(got, dict) else "응답 형식이 아니다") or "실패"
            return _stopped(log, f"관계 삭제 {r['id']}", why, [], **result, deleted_relations=deleted)
        deleted.append(r["id"])
        log(f"쓰기 — 관계 {r['id']} 삭제 (#{r.get('issue_id')} {r.get('relation_type', 'blocks')} "
            f"#{r.get('issue_to_id')})")
    result["deleted_relations"] = deleted
    # ② Root 지도
    try:
        _write_root(rm, rid, body, new, notes + f"\n삭제한 관계: {deleted or '없음'}", log)
    except WayfinderTransportError as e:
        return _stopped(log, "Root 본문", str(e), [], **result)
    # ③ 노드 닫기 — 실패해도 되돌리지 않는다(지도는 이미 범위 밖이라 close_root 를 막지 않는다)
    try:
        out = rm.update_issue(nid, notes=f"웨이파인더 범위 밖 — {plan['reason']} (맵 Root #{rid})",
                              status_name=DONE, done_ratio=100)
    except Exception as e:                            # noqa: BLE001 — 지도는 이미 썼다, 크게 알리고 끝낸다
        out = f"[주의] 노드 닫기 예외 — {type(e).__name__}: {e}"
    if str(out).startswith("[주의]"):
        log(f"[주의] 중단 — 노드 닫기 #{nid}: {out} (지도는 이미 범위 밖 · 관계 삭제 {deleted or '없음'} · "
            f"되돌리지 않는다 — 노드 일감을 사람이 닫아야 한다)")
        return {"ok": False, "step": "노드 닫기", "why": str(out), "map_written": True, **result,
                "log": log.lines}
    log(f"쓰기 — 노드 #{nid} 「{DONE}」 마감 (범위 밖)")
    return {"ok": True, **result, "log": log.lines}


# ── 선점 · 재검증 완료 · Root 마감 ────────────────────────────────────────

@_root_locked
def claim(root_id, node_id, owner="", *, prepare_only=False, project="", rm=None, logf=None, lock_root=None) -> dict:
    """Frontier 노드를 선점한다 — 담당을 적고 작업중으로. Redmine 담당자(assigned_to)는 바꾸지 않는다.

    `#1036` — **예정 노드(P<n>)면 이때 Redmine 일감을 만든다.** 순서: 노드 일감(부모 Root · Root 마일스톤 ·
    본문 = 요약 + 노드 표지) → 선행마다 blocks(선점은 Frontier 만 받으므로 선행은 모두 완료 = 일감 있음) →
    지도의 키를 #번호로 바꾸고 그 키를 가리키는 부모·선행도 바꾼다 → 작업중 → Root 본문. 응답의 `id` 가
    새 일감 번호, `key` 가 옛 예정 키다. 도중 실패는 되돌리지 않고 이미 만든 번호를 돌려준다.
    `#1376` — 다시 부르면 끊긴 선점이 남긴 일감을 찾아 이어 쓰고(응답 `reused`) 빠진 blocks 만 건다.
    이미 번호가 있는 노드는 종전처럼 지도만 바꾼다.
    prepare_only는 분산 사이클 인터뷰용으로 티켓만 준비한다. 노드는 Frontier에 둔다."""
    rid = _issue_id(root_id, "Root")
    nid = _node_ref(node_id, "노드")
    assignments = _distributed_nodes(rid, rm, lock_root)
    log, rm = _log_of(logf), _port(rm)
    if nid in assignments:
        return _refuse(log, f"{MB.label(nid)} 는 분산 노드 배정으로 관리 중이다")
    if prepare_only:
        if owner:
            return _refuse(log, "분산 노드 준비 단계에서는 담당을 지정하지 않는다")
    else:
        try:
            owner = _check_text(owner if isinstance(owner, str) else "", "담당", required=True)
        except WayfinderError as e:
            _fail(log, str(e))
        if owner == MB.NO_DEPS:
            _fail(log, f"담당 {MB.NO_DEPS!r} 는 '담당 없음' 과 겹친다")
    body, block = _load(rm, rid)
    block = compute_states(block)
    n = block.node(nid)
    if n is None:
        return _refuse(log, f"{MB.label(nid)} 는 Root #{rid} 지도의 노드가 아니다")
    if block.pending:                              # 🔴 #1096 — 영향 판정 전에는 다음 노드를 집지 않는다
        return _refuse(log, pending_gate_why(block), pending=[MB.pending_text(p) for p in block.pending])
    gate = restart_gate_why(block, nid)            # 🔴 #1350 — 정지·재시작 순서
    if gate:
        return _refuse(log, gate)
    if n.state != FRONTIER:
        return _refuse(log, f"{MB.label(nid)} 는 Frontier 가 아니다 (지금 {n.state}) — 선점하지 않는다")
    refusal = _title_gate(rm, block, log)          # `#1400`
    if refusal:
        return refusal
    if prepare_only:
        differences = _differences(rm, rid, block)
        if differences:
            return _refuse(log, "지도와 Redmine 대조 결과에 차이가 있다", differences=differences)
        if not MB.is_planned(nid):
            return {"ok": True, "id": nid, "key": None, "created": [], "owner": n.owner,
                    "state": n.state, "log": log.lines}
    key, created, reused = None, [], None
    if MB.is_planned(nid):
        planned_deps = [d for d in n.deps if MB.is_planned(d)]
        if planned_deps:                              # Frontier 면 선행은 완료 — 예정 노드는 완료일 수 없다
            return _refuse(log, f"{nid} 의 선행에 아직 일감이 없는 예정 노드가 있다: {', '.join(planned_deps)}")
        reused, why = _reusable_issue(rm, rid, n, block, project)
        if why:
            return _stopped(log, f"기존 일감 확인 {nid}", why, created)
        linked = []
        if reused:
            new_id = reused
            linked = _blocked_by(_relations_of(rm, new_id), new_id)
            log(f"이어 씀 — 끊긴 선점이 남긴 일감 #{new_id} 「{n.title}」 (본문은 바꾸지 않는다)")
        else:
            root = _get(rm, rid)
            basis = _registered_basis(root, nid, n.title)
            if basis:
                log(f"근거 {nid}: {basis['material']} — 노드 일감 본문에 남긴다(#1096)")
            new_id, why = _create_node_issue(rm, root_id=rid, title=n.title, type_=n.type, summary=n.summary,
                                             parent_id=rid, version=root.get("fixed_version") or "",
                                             project=project, log=log, basis=basis)
            if new_id is not None:
                created.append(new_id)
            if why:
                return _stopped(log, f"노드 생성 {nid}", why, created)
        for d in n.deps:
            if MB.is_fog_key(d) or d in linked:     # `#1091` — 안개 키는 Redmine 관계가 아니다
                continue
            why = _relate(rm, d, new_id, log)
            if why:
                return _stopped(log, f"관계 #{d}→#{new_id}", why, created)
        key = nid
        for x in block.nodes:                         # 키 → 번호 (자기 자신 · 부모 · 선행)
            if x.id == key:
                x.id = new_id
            if x.parent == key:
                x.parent = new_id
            x.deps = [new_id if d == key else d for d in x.deps]
        n, nid = block.node(new_id), new_id
        log(f"예정 노드 {key} → 일감 #{new_id}")
    if not prepare_only:
        n.owner, n.state = owner, WORKING
    new = compute_states(block)
    made = f"예정 노드 {key} → 일감 #{nid} {'이어 씀' if reused else '생성'} · " if key else ""
    note = (f"#{nid} 분산 노드 준비 — {made}인터뷰 대기" if prepare_only else
            f"#{nid} 선점 — {made}담당 {owner} (Redmine 담당자는 바꾸지 않음)")
    try:
        _write_root(rm, rid, body, new, note, log)
    except WayfinderTransportError as e:
        return _stopped(log, "Root 본문", str(e), created)
    return {"ok": True, "id": nid, "key": key, "created": created, "owner": n.owner, "state": n.state,
            **({"reused": True} if reused else {}), "log": log.lines}


# ── 이전 작업 대조 (`#1350` T9) ─────────────────────────────────────────

def _today() -> str:
    return datetime.now().astimezone().date().isoformat()


def _default_track(rid: int, rm):
    """노드 일감 번호 → 마감 추적 라운드 목록 · (base, end) → 바뀐 파일. Root 프로젝트의 트윈·작업 저장소에서 읽는다."""
    import subprocess

    from master import wayfinder_project as WP
    from master.context_synth import issue_track
    from master.issue_flow import _default_review_root
    project = WP.for_root(rid, rm=rm, require_mount=False)
    twin = _default_review_root(project.name)

    def rounds(nid):
        return issue_track.rounds(twin, nid)

    def files(base, end):
        r = subprocess.run(["git", "-C", str(project.checkout), "diff", "--name-only", "-z", base, end],
                           capture_output=True, text=True, timeout=60)
        if r.returncode:
            raise RuntimeError((r.stderr or r.stdout).strip()[-200:] or f"git diff rc {r.returncode}")
        return [x for x in r.stdout.split("\0") if x]
    return rounds, files


def _old_work(body: str, nid, rounds, files, unread: list) -> dict:
    """노드 일감 본문·마감 추적에서 옛 작업 — 스펙 글 · 플랜 태스크·체크리스트 · 판정표 · 마감 커밋과 바뀐 파일."""
    from master import plan_block as PB
    from master import spec_block as SB
    from master import verdict_block as VB
    out: dict = {"spec": None, "plan": [], "checklist": [], "verdict": [], "commits": []}
    try:
        out["spec"] = SB.parse(body)
    except Exception as e:                                   # noqa: BLE001 — 읽지 못한 것은 목록으로
        unread.append(f"스펙 영역: {e}")
    try:
        plan = PB.parse(body)
        if plan is not None:
            out["plan"] = [{"id": t.id, "state": t.state, "goal": t.goal, "target": t.target,
                            "evidence": t.evidence} for t in plan.tasks]
            out["checklist"] = [{"id": c.id, "state": c.state, "item": c.item, "evidence": c.evidence}
                                for c in plan.checklist]
    except Exception as e:                                   # noqa: BLE001
        unread.append(f"플랜 영역: {e}")
    try:
        out["verdict"] = [{"target": v.target, "verdict": v.verdict, "evidence": v.evidence}
                          for v in (VB.parse(body) or [])]
    except Exception as e:                                   # noqa: BLE001
        unread.append(f"판정표: {e}")
    try:
        for r in rounds(nid) if rounds else ():
            item = {"base": r.get("base"), "end": r.get("end"),
                    "hashes": [h.get("sha") for h in r.get("hashes") or []], "files": []}
            try:
                item["files"] = files(item["base"], item["end"]) if files else []
            except Exception as e:                           # noqa: BLE001
                unread.append(f"바뀐 파일 {str(item['base'])[:12]}..{str(item['end'])[:12]}: {e}")
            out["commits"].append(item)
    except Exception as e:                                   # noqa: BLE001
        unread.append(f"마감 추적: {e}")
    return out


def compare_view(root_id, node_id, *, rm=None, logf=None, track=None) -> dict:
    """🔴 `#1350` — 이전 작업 대조 보기(읽기만). 노드의 옛 스펙·플랜·판정표·마감 커밋과 바뀐 파일을 새 골과 나란히.

    `track` 은 (rounds(nid), files(base, end)) — 비우면 Root 프로젝트의 마감 추적·작업 저장소에서 읽는다.
    못 읽은 것은 거절하지 않고 `unread` 에 사유로 남긴다(사람이 보고 판단한다).
    """
    log, rm = _log_of(logf), _port(rm)
    rid = _issue_id(root_id, "Root")
    nid = _node_ref(node_id, "노드")
    _, block = _load(rm, rid)
    block = compute_states(block)
    n = block.node(nid)
    if n is None:
        return _refuse(log, f"{MB.label(nid)} 는 Root #{rid} 지도의 노드가 아니다")
    unread: list = []
    goal = CB.goal_key(block.destination)
    out = {"ok": True, "root": rid, "node": _brief(n), "destination": block.destination, "goal": goal,
           "restart_target": nid in block.restart, "in_turn": any(x.id == nid for x in restart_turn(block)),
           "stage": restart_stage(block)["stage"]}
    if MB.is_planned(nid):
        out.update(planned=True, spec=None, plan=[], checklist=[], verdict=[], commits=[], compare=None,
                   prev_sections=[], unread=["예정 노드 — 일감이 없어 옛 작업이 없다"], log=log.lines)
        return out
    body = _get(rm, nid).get("description") or ""
    if track is None:
        try:
            track = _default_track(rid, rm)
        except Exception as e:                               # noqa: BLE001
            unread.append(f"마감 추적·저장소를 풀지 못했다: {e}")
            track = (None, None)
    out.update(_old_work(body, nid, track[0], track[1], unread))
    try:
        rows = CB.parse(body)
        out["compare"] = None if rows is None else {
            "goal": CB.goal_of(body), "current": CB.goal_of(body) == goal,
            "rows": [{"target": r.target, "verdict": r.verdict, "evidence": r.evidence} for r in rows]}
    except CB.CompareError as e:
        out["compare"] = None
        unread.append(f"대조 영역: {e}")
    out["prev_sections"] = CB.prev_sections(body)
    out["unread"] = unread
    log(f"이전 작업 대조 보기 {MB.label(nid)} — 플랜 {len(out['plan'])} · 판정표 {len(out['verdict'])} · "
        f"마감 {len(out['commits'])}회 · 못 읽음 {len(unread)}")
    out["log"] = log.lines
    return out


def _restart_compare(rm, block: MB.MapBlock, nid) -> tuple[list | None, str]:
    """재시작 대상 노드의 지금 골 기준 대조 행 → (행|None, 거절 사유)."""
    body = _get(rm, nid).get("description") or ""
    try:
        rows = CB.parse(body)
        got_goal = CB.goal_of(body)
    except CB.CompareError as e:
        return None, f"{MB.label(nid)} 대조 영역이 깨졌다 — {e}"
    if rows is None or got_goal != CB.goal_key(block.destination):
        return None, (f"{MB.label(nid)} 는 지금 골 기준 이전 작업 대조가 없다 — wayfinder_compare_tool 로 먼저 보고 "
                      "항목마다 맞음/다름/필요 없음을 사용자와 정해 기록한다")
    return rows, ""


@_root_locked
def compare_write(root_id, node_id, rows, *, user_answer, rm=None, logf=None) -> dict:
    """🔴 `#1350` — 이전 작업 대조 결과를 노드 일감 본문 `ax:compare` 영역에 적는다(사람 게이트).

    재시작 대상·지금 단계 노드만, 일감 있는 노드만. 행은 {target, verdict(맞음/다름/필요 없음), evidence}.
    지금 골 표지로 적는다 — 다른 골의 옛 대조는 「이전 골 기준」 절로 옮겨진다(`compare_block.put`). 지도는 바꾸지 않는다.
    """
    log, rm = _log_of(logf), _port(rm)
    rid = _issue_id(root_id, "Root")
    nid = _node_ref(node_id, "노드")
    if not str(user_answer or "").strip():
        return _refuse(log, "사용자 답(user_answer)이 없다 — 대조를 기록하지 않는다")
    if not isinstance(rows, (list, tuple)) or not rows:
        return _refuse(log, "대조 행(rows)이 없다 — {target, verdict, evidence} 를 하나 이상 준다")
    try:
        items = [CB.Row(str(r.get("target", "")).strip(), str(r.get("verdict", "")).strip(),
                        str(r.get("evidence", "")).strip()) for r in rows]
    except AttributeError:
        return _refuse(log, "대조 행은 {target, verdict, evidence} dict 다")
    _, block = _load(rm, rid)
    block = compute_states(block)
    if block.node(nid) is None:
        return _refuse(log, f"{MB.label(nid)} 는 Root #{rid} 지도의 노드가 아니다")
    if nid not in block.restart:
        return _refuse(log, f"{MB.label(nid)} 는 재시작 대상이 아니다 — 이전 작업 대조는 골 재지정 뒤 이전 노드만")
    if MB.is_planned(nid):
        return _refuse(log, f"{nid} 는 일감이 없는 예정 노드다 — 대조를 적을 본문이 없다")
    gate = restart_gate_why(block, nid, verify=True)
    if gate:
        return _refuse(log, gate)
    body = _get(rm, nid).get("description") or ""
    goal = CB.goal_key(block.destination)
    try:
        new_body = CB.put(body, items, goal, date=_today())
    except CB.CompareError as e:
        return _refuse(log, f"{MB.label(nid)} 대조 기록 거절 — {e} · 쓰기 0건")
    counts = {v: sum(1 for r in items if r.verdict == v) for v in CB.VERDICTS}
    summary = " · ".join(f"{v} {k}" for v, k in counts.items())
    got = rm.update_issue(nid, description=new_body,
                          notes=f"웨이파인더 이전 작업 대조 — 맵 Root #{rid} 새 골 기준({goal}): {summary}\n"
                                f"사용자 답: {user_answer}")
    if str(got).startswith("[주의]"):
        return _stopped(log, f"대조 기록 #{nid}", str(got), [])
    same = CB.all_same(items)
    log(f"쓰기 — #{nid} 이전 작업 대조 {summary}")
    return {"ok": True, "id": nid, "goal": goal, "counts": counts, "all_same": same,
            "next": ("wayfinder_verified_tool — 전부 맞음: 확인 닫기" if same
                     else "wayfinder_rework_tool — 다름·필요 없음: 옛 기준을 이전 골 기준 절로 옮기고 새 인터뷰"),
            "log": log.lines}


@_root_locked
def mark_verified(root_id, node_id, evidence, *, rm=None, logf=None) -> dict:
    """재검증 노드를 근거와 함께 완료로 되돌린다. 근거가 없으면 거절.

    🔴 `#1350` 재시작 대상(일감 있는 노드)은 지금 골 기준 이전 작업 대조가 **전부 맞음**일 때만:
    완료였던 노드(재검증) → 지도 완료 + 일감 「완료」·100 + 근거 노트 · 완료 아니었던 노드 → 상태 그대로 두고 재시작
    대상에서만 빼며 일감엔 근거 노트만(사용자 결정 2026-12-20). 재시작 밖 재검증(`#1096`)은 종전대로 지도만.
    """
    log, rm = _log_of(logf), _port(rm)
    rid = _issue_id(root_id, "Root")
    nid = _node_ref(node_id, "노드")
    if not str(evidence or "").strip():
        return _refuse(log, f"{MB.label(nid)} 재검증 근거(evidence)가 없다")
    body, block = _load(rm, rid)
    n = block.node(nid)
    if n is None:
        return _refuse(log, f"{MB.label(nid)} 는 Root #{rid} 지도의 노드가 아니다")
    old = nid in block.restart
    gate = restart_gate_why(block, nid, verify=True) if (old or block.halt) else ""
    if gate:                                       # 🔴 #1350 — 이전 노드는 ①→②→③ 차례대로
        return _refuse(log, gate)
    if old and not MB.is_planned(nid):             # 🔴 #1350 — 대조 전부 맞음일 때만 확인 닫기
        rows, why = _restart_compare(rm, block, nid)
        if rows is None:
            return _refuse(log, why)
        if not CB.all_same(rows):
            bad = ", ".join(f"{r.target}({r.verdict})" for r in rows if r.verdict != CB.SAME)
            return _refuse(log, f"{MB.label(nid)} 대조에 맞음이 아닌 항목이 있다 — {bad}. 확인 닫기가 아니라 "
                                "wayfinder_rework_tool(재작업)로 간다")
    if old and n.state not in (REVERIFY, DONE):    # 완료 아니었던 이전 노드: 새 골에 맞으면 그대로 유지
        if not MB.is_planned(nid):
            got = rm.update_issue(nid, notes=f"웨이파인더 재시작 확인 — 맵 Root #{rid}: 이전 작업 대조 전부 맞음, "
                                             f"상태 그대로({n.state}) · 근거: {evidence}")
            if str(got).startswith("[주의]"):
                return _stopped(log, f"근거 노트 #{nid}", str(got), [])
        block.restart = [x for x in block.restart if x != nid]
        new = compute_states(block)
        try:
            _write_root(rm, rid, body, new, f"{MB.label(nid)} 재시작 확인 — 새 골에 맞아 그대로 둔다({n.state}) · "
                                            f"근거: {evidence}", log)
        except WayfinderTransportError as e:
            return _stopped(log, "Root 본문", str(e), [])
        return {"ok": True, "id": nid, "state": n.state, "kept": True, "frontier": _frontier_list(new),
                "next": next_action(new), "log": log.lines}
    if n.state != REVERIFY:
        return _refuse(log, f"{MB.label(nid)} 는 재검증 상태가 아니다 (지금 {n.state})")
    if old and not MB.is_planned(nid):            # 🔴 #1350 — 다시 열었던 일감을 근거와 함께 닫는다
        waits = [d for d in n.deps if not MB.is_fog_key(d) and (block.node(d) is None or block.node(d).state != DONE)]
        if waits:                                  # Redmine 은 열린 선행(blocks)이 있는 일감을 닫지 않는다 — 먼저 알린다
            return _refuse(log, f"{MB.label(nid)} 의 선행 " + ", ".join(MB.label(d) for d in waits)
                           + " 가 아직 완료가 아니다 — 선행이 다시 완료된 뒤 확인 닫기한다")
        got = rm.update_issue(nid, notes=f"웨이파인더 재시작 확인 닫기 — 맵 Root #{rid}: 이전 작업 대조 전부 맞음 · "
                                         f"근거: {evidence}", status_name=DONE, done_ratio=100)
        if str(got).startswith("[주의]"):
            return _stopped(log, f"노드 닫기 #{nid}", str(got), [])
        log(f"쓰기 — #{nid} 「{DONE}」·100 (재시작 확인 닫기)")
    n.state = DONE
    new = compute_states(block)
    try:
        _write_root(rm, rid, body, new, f"{MB.label(nid)} 재검증 완료 — 근거: {evidence}", log)
    except WayfinderTransportError as e:
        return _stopped(log, "Root 본문", str(e), [f"#{nid} 닫기"] if old else [])
    return {"ok": True, "id": nid, "state": DONE, "frontier": _frontier_list(new), "next": next_action(new),
            "log": log.lines}


REWORK_STATUS = "진행"                               # `#1350` D1 — 재작업 노드 일감: 「진행」 · 완료율 0


def _detach_to_attachment(rm, nid, body: str, reason: str, log) -> dict:
    """🔴 `#1352` — 옛 spec·plan·verdict 를 첨부 파일로 올리고 `{body, name}`(새 본문·첨부 이름)을 돌려준다.

    옮길 영역이 없으면 `{body: ""}`. 첨부가 올라간 것을 확인하지 못하면 거절(쓰기 0 — 본문은 그대로라 옛 기획이
    사라지지 않는다). 본문 쓰기는 호출자가 한다."""
    try:
        listed = rm.list_attachments(nid)
        if not listed.get("ok"):
            return _refuse(log, f"{MB.label(nid)} 첨부 목록을 못 읽었다 — {listed.get('why')} · 쓰기 0건")
        taken = [a.get("filename") for a in listed["attachments"]]
        new_body, name, content = CB.detach(body, date=_today(), taken=taken)
    except CB.CompareError as e:
        return _refuse(log, f"{MB.label(nid)} 옛 기준 떼기 거절 — {e} · 쓰기 0건")
    if not new_body:
        return {"body": ""}
    up = rm.attach_file(nid, name, content, notes=CB.attach_note(name, content, f"웨이파인더 재작업 — {reason}"))
    if not up.get("ok"):
        return _refuse(log, f"{MB.label(nid)} 옛 기획 첨부 실패({up.get('step')}) — {up.get('why')} · "
                            "본문은 그대로다(옛 기획 유지)")
    log(f"쓰기 — #{nid} 첨부 {name} ({up.get('filesize')}바이트)")
    return {"body": new_body, "name": name}


@_root_locked
def rework(root_id, node_id, reason, *, owner, user_answer, rm=None, logf=None) -> dict:
    """🔴 `#1350` — 이전 노드가 새 골·현재 결과에 맞지 않으면 그 노드에서 다시 작업한다(롤백 포함).

    사람 게이트: `user_answer`(동의 원문)·`reason`(무엇이 틀렸나)·`owner` 필수.
    재시작 대상(일감 있는 노드)은 지금 차례여야 하고 지금 골 기준 대조에 **다름·필요 없음이 하나 이상** 있어야 한다.
    그때 옛 스펙·플랜·판정표 영역을 첨부 파일 `이전골-<날짜>.md` 로 글자 그대로 올리고 본문에서 빼 한 줄만 남긴다
    (`#1352` — 첨부 확인 뒤에만 본문을 쓴다, 바이트 대조 — 그 노드는 새 인터뷰부터) · 일감이 「완료」면 「진행」·0% 로 연다(이미 열렸으면
    상태 쓰기 없음) → Root 지도 작업중·담당. 재시작 밖 재검증 노드는 종전대로 일감만 다시 연다.
    롤백·수정은 그 노드 일감에서 ax-plan 으로 하고 issue_finish 마감이 다시 완료로 옮긴다(sync).
    """
    log, rm = _log_of(logf), _port(rm)
    rid = _issue_id(root_id, "Root")
    nid = _node_ref(node_id, "노드")
    if not str(user_answer or "").strip():
        return _refuse(log, "사용자 답(user_answer)이 없다 — 재작업으로 돌리지 않는다")
    reason = str(reason or "").strip()
    if not reason:
        return _refuse(log, f"{MB.label(nid)} 재작업 사유(reason)가 없다 — 무엇이 새 골과 맞지 않는지 적는다")
    try:
        owner = _check_text(owner if isinstance(owner, str) else "", "담당", required=True)
    except WayfinderError as e:
        _fail(log, str(e))
    body, block = _load(rm, rid)
    n = block.node(nid)
    if n is None:
        return _refuse(log, f"{MB.label(nid)} 는 Root #{rid} 지도의 노드가 아니다")
    old = nid in block.restart
    gate = restart_gate_why(block, nid, verify=True) if (old or block.halt) else ""
    if gate:
        return _refuse(log, gate)
    if MB.is_planned(nid):
        return _refuse(log, f"{nid} 는 일감이 없는 예정 노드다 — 다시 열 작업이 없다")
    if old:
        if n.state == DONE:
            return _refuse(log, f"{MB.label(nid)} 는 이미 완료다")
        rows, why = _restart_compare(rm, block, nid)
        if rows is None:
            return _refuse(log, why)
        if CB.all_same(rows):
            return _refuse(log, f"{MB.label(nid)} 대조가 전부 맞음이다 — 재작업이 아니라 wayfinder_verified_tool(확인 닫기)")
    elif n.state != REVERIFY:
        return _refuse(log, f"{MB.label(nid)} 는 재검증 상태가 아니다 (지금 {n.state}) — 재작업은 재검증 노드만")
    diffs = _differences(rm, rid, block)
    if diffs:
        return _refuse(log, f"Root #{rid} 지도와 Redmine 이 어긋난다 — 고치지 않는다 ({len(diffs)}건)",
                       differences=diffs)
    iss = _get(rm, nid)
    kw: dict = {}
    moved = ""
    if old:
        got = _detach_to_attachment(rm, nid, iss.get("description") or "", reason, log)
        if got.get("refused"):
            return got
        if got["body"]:
            kw["description"] = got["body"]
            moved = got["name"]
    if iss.get("status") == DONE or not old:
        kw.update(status_name=REWORK_STATUS, done_ratio=0)
    out = rm.update_issue(nid, notes=f"웨이파인더 재작업 — 맵 Root #{rid}: {reason}\n"
                                     + (f"옛 스펙·플랜·판정표를 첨부 「{moved}」 로 옮기고 본문에서 뺐다(글자 그대로) — "
                                        "이 일감은 새 골 기준 인터뷰부터 다시 한다\n" if moved else "")
                                     + "롤백·수정은 이 일감에서 ax-plan 으로 하고 issue_finish 로 다시 마감한다\n"
                                     f"사용자 답: {user_answer}", **kw)
    if str(out).startswith("[주의]"):
        return _stopped(log, f"노드 다시 열기 #{nid}", str(out), [])
    log(f"쓰기 — #{nid} 재작업" + (f" · 「{REWORK_STATUS}」·0%" if "status_name" in kw else "")
        + (f" · 옛 기획 첨부 {moved}" if moved else ""))
    n.state, n.owner = WORKING, owner
    new = compute_states(block)
    try:
        _write_root(rm, rid, body, new, f"{MB.label(nid)} 재작업 — 담당 {owner} · 사유: {reason}\n"
                                        f"사용자 답: {user_answer}", log)
    except WayfinderTransportError as e:
        return _stopped(log, "Root 본문", str(e), [f"#{nid} 다시 열기"])
    return {"ok": True, "id": nid, "state": WORKING, "owner": owner, "archived": bool(moved),
            "next": next_action(new), "log": log.lines}


NO_IMPACT, SHAKEN = "영향 없음", "흔들림"


@_root_locked
def judge_impact(root_id, decision, why, targets=(), *, rm=None, logf=None) -> dict:
    """🔴 `#1096` — 영향 판정 대기를 판정한다. 대기 줄 전부를 한 번에 닫는다.

    `decision` = 「영향 없음」(`why` 에 근거) 또는 「흔들림」(`targets` = 다시 볼 대기 노드 · `why` 에 사유).
    흔들림이면 `targets` 만 「재검증」으로 바꾸고 그 노드 일감에 노트를 남긴다 — 나머지 대기 노드는 같은 판정으로
    영향 없음이다. 대기 줄은 지도에서 지우고, 줄과 판정은 Root 노트로 남는다. 근거·대상이 어긋나면 쓰기 0 거절.
    """
    log, rm = _log_of(logf), _port(rm)
    rid = _issue_id(root_id, "Root")
    why = str(why or "").strip()
    if decision not in (NO_IMPACT, SHAKEN):
        return _refuse(log, f"판정은 「{NO_IMPACT}」 또는 「{SHAKEN}」이다: {decision!r}")
    if not why:
        return _refuse(log, f"{decision} 판정의 근거·사유(why)가 없다")
    picked = []
    for t in (targets or ()):
        try:
            ref = _node_ref(t, "재검증 대상")
        except WayfinderError as e:
            return _refuse(log, str(e))
        if ref not in picked:                       # `#1304` R854-3·R861-8 — 같은 노드는 한 번(순서 유지)
            picked.append(ref)
    if decision == NO_IMPACT and picked:
        return _refuse(log, f"「{NO_IMPACT}」에는 재검증 대상을 주지 않는다 — 다시 볼 노드가 있으면 「{SHAKEN}」")
    if decision == SHAKEN and not picked:
        return _refuse(log, f"「{SHAKEN}」에는 다시 볼 대상(targets)이 있어야 한다")
    body, block = _load(rm, rid)
    if not block.pending:
        return _refuse(log, f"Root #{rid} 에 영향 판정 대기가 없다")
    waiting = {p.node for p in block.pending}
    stray = [t for t in picked if t not in waiting]
    if stray:
        return _refuse(log, "대기에 없는 노드는 재검증 대상이 아니다: " + ", ".join(MB.label(t) for t in stray))
    for t in picked:
        if block.node(t).state != DONE:
            return _refuse(log, f"{MB.label(t)} 는 완료가 아니다 (지금 {block.node(t).state}) — 재검증할 결론이 없다")
    lines = [MB.pending_text(p) for p in block.pending]
    block.pending = []
    for t in picked:
        block.node(t).state = REVERIFY
        log(f"{MB.label(t)} 완료 → {REVERIFY} (영향 판정)")
    new = compute_states(block)
    picked_s = "·".join(MB.label(t) for t in picked) or "없음"
    note = (f"영향 판정 — {decision} · 재검증 {picked_s}\n근거: {why}\n대기:\n"
            + "\n".join(f"- {x}" for x in lines))
    try:
        _write_root(rm, rid, body, new, note, log)
    except WayfinderTransportError as e:
        return _stopped(log, "Root 본문", str(e), [])
    written = [f"Root #{rid} 본문"]                  # `#1301` R854-4·R861-9 — 부분 쓰기를 빠짐없이 보고한다
    for t in picked:
        if MB.is_planned(t):
            continue
        out = rm.update_issue(t, notes=f"영향 판정으로 재검증 — 맵 Root #{rid}: {why}")
        if str(out).startswith("[주의]"):
            return _stopped(log, f"재검증 노트 #{t}", str(out), written)
        written.append(f"#{t} 재검증 노트")
        log(f"쓰기 — #{t} 재검증 노트")
    return {"ok": True, "decision": decision, "reverify": picked, "cleared": lines,
            "frontier": _frontier_list(new), "next": next_action(new), "log": log.lines}


@_root_locked
def close_root(root_id, *, confirm=False, user_answer="", rm=None, logf=None) -> dict:
    """Root 마감 — 사람 게이트. 미리보기는 막는 것(완료 아닌 노드·안개)을 보여 준다.

    `confirm=True` + `user_answer` + 막는 것 0 일 때만 Root 를 「완료」(100%)로 닫는다. 아니면 거절.
    """
    log, rm = _log_of(logf), _port(rm)
    rid = _issue_id(root_id, "Root")
    block = compute_states(_load(rm, rid)[1])
    blockers = [f"{MB.label(n.id)} {n.title} — {n.state}" for n in sorted(block.nodes, key=lambda x: MB.id_key(x.id))
                if n.state != DONE]
    blockers += [f"안개: {x}" for x in block.fog]
    if block.halt:                                 # 🔴 #1350 — 정지 중인 지도는 닫지 않는다
        blockers.append(f"정지: {block.halt}")
    if not confirm:
        log(f"Root #{rid} 마감 미리보기 — 막는 것 {len(blockers)}건 · 쓰기 0건")
        return {"ok": True, "confirmed": False, "ready": not blockers, "blockers": blockers,
                "log": log.lines}
    reasons = []
    if not str(user_answer or "").strip():
        reasons.append("사용자 답(user_answer)이 없다")
    if blockers:
        reasons.append(f"막는 것 {len(blockers)}건")
    if reasons:
        return _refuse(log, f"Root #{rid} 를 닫지 않는다 — " + " · ".join(reasons), blockers=blockers)
    out = rm.update_issue(rid, status_name=DONE, done_ratio=100,
                          notes=f"Wayfinder Root 마감 — 노드 {len(block.nodes)}개 전부 완료 · 안개 없음\n"
                                f"사용자 답: {user_answer}")
    if str(out).startswith("[주의]"):
        return _stopped(log, "Root 마감", str(out), [])
    log(f"쓰기 — Root #{rid} 「{DONE}」 마감")
    return {"ok": True, "confirmed": True, "closed": rid, "log": log.lines}


def main(argv=None) -> int:
    """`#1350` 읽기 전용 CLI — `python -m master.wayfinder status <Root>` 는 지금 지도의 상태(쓰기 0)를 JSON 으로 낸다."""
    import argparse
    import json

    ap = argparse.ArgumentParser(prog="python -m master.wayfinder", description="웨이파인더 지도 읽기(쓰기 없음)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    st = sub.add_parser("status", help="Frontier·상태 개수·다음 행동·정지·재시작·지도 대조 (상태 도구와 같은 값)")
    st.add_argument("root", type=int)
    args = ap.parse_args(argv)
    out = status(args.root)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
