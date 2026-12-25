"""태스크 파견 — 큐에서 집어 워커에 맡기고, 끝나면 큐에 결과를 적는다.

워커가 할 일은 하위 티켓에 있다. 티켓을 읽고 태스크 브랜치에 커밋하기까지는 `ticket_run.py`·`wcommit.py` 가 한다.
여기 있는 것은 여러 태스크를 워커에 나누는 일(`run_many`)과, 한 태스크의 결과를 큐의 완료·재시도·종결로 옮기는
일(`commit_task`)이다. 티켓이 없는 태스크는 워커에 보내지 않고 이유를 남긴다 (`#1519`).

🔴 **병렬이 기본값이다** (사용자 확정 2026-09-03). 워커 2대는 12% 빠르고 90% 비쌌다(실측 2026-08-09). 그 비용을
감수할지는 사용자가 정한다.
"""
from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from ..client import bundle
from . import runner
from . import ticket_run
from . import worker_reservation as _WR

SPOOL_SUFFIX = ".json"

class DispatchError(RuntimeError):
    """파견 자체가 불가능하다 — [중요] 태스크를 집은 채로 죽지 않게 호출자가 반납한다."""


@dataclass
class Response:
    """워커 한 번의 **추론 결과**. [중요] 모르는 값을 성공으로 접지 않는다."""

    task_id: str = ""
    worker: str = ""
    status: str = runner.BLOCKED
    files: dict = field(default_factory=dict)      # {경로: 완성 본문}
    want: list = field(default_factory=list)
    notes: list = field(default_factory=list)      # [중요] 로 시작하는 것은 치명적이다
    reason: str = ""
    tail: str = ""                                 # stdout 꼬리 — 사람이 읽는다
    usage: dict = field(default_factory=dict)
    base_commit: str = ""                          # [중요] 이 응답이 어느 소스를 근거로 하나
    # 🔴 정본 ⑷ — 이 조각의 **서브 브랜치**(작업 브랜치에서 갈라진 것). 마스터가 배정하고
    #    워커는 받은 이름을 쓴다(원전 `cluster_coordinator.py:11`). ⑸ 에서 워커가 여기에
    #    커밋한다. [주의] 못 만들었으면 사유가 `subbranch_error` 에 남는다 — 빈 문자열을
    #    「없어도 된다」로 읽지 않기 위해 둘을 나눈다.
    subbranch: str = ""
    subbranch_error: str = ""
    # [중요] claim 때 받은 리스 epoch. **통합자가 제출할 때 필요하다**(소 1.4.3) — 없으면 큐의
    #    fencing 이 꺼져 좀비 제출을 못 막는다. 파견과 제출이 다른 프로세스라 스풀에 실어 둔다.
    epoch: object = None
    released: bool = False                         # 큐가 대기로 돌렸다 — 다른 워커가 집는다 (`#1435`)

    @property
    def missing(self) -> list:
        return [w for w in self.want if w not in self.files]

    @property
    def fatal(self) -> list:
        """[중요] 로 표시된 메모."""
        return [n for n in self.notes if n.startswith("[중요]")]

    @property
    def ok(self) -> bool:
        """[중요] **fail-closed.** 마커·파일·본문 셋이 다 맞아야 통합자에게 넘긴다."""
        return (self.status == runner.DONE and bool(self.files)
                and not self.missing and not self.fatal)

    @property
    def cost_usd(self) -> float:
        return float(self.usage.get("total_cost_usd") or 0.0)

    @property
    def summary(self) -> str:
        if self.ok:
            n = len(self.files)
            b = sum(len(v) for v in self.files.values())
            s = f"[완료] 파일 {n} · {b:,}자"
            if self.cost_usd:
                s += f" · ${self.cost_usd:.4f}"
            return s
        bits = [f"[중요] {self.status}"]
        if self.reason:
            bits.append(self.reason)
        if self.missing:
            bits.append(f"빠진 파일 {len(self.missing)}: {', '.join(self.missing[:3])}")
        bits += self.fatal[:3]
        return " — ".join(bits)


from . import mode as _MODE


# ── 스풀 — [중요] **돈을 낸 출력이고, 진행 상황의 유일한 사본이다** (소 1.3.2·1.3.3) ──────

def spool_dir(paths, work_id: str = ""):
    d = paths.responses / (work_id or "loose")
    return d


def spool_path(paths, task_id: str, work_id: str = ""):
    return spool_dir(paths, work_id) / f"{task_id}{SPOOL_SUFFIX}"


def spool(paths, res: Response, *, work_id: str = "", order: int = 0) -> str:
    """응답을 스풀에 **원자적으로** 쓴다. 통합자가 이걸 읽어 순서대로 적용한다.

    [중요] **실패도 쓴다.** 무엇을 시도했고 어디서 막혔는지가 사라지면 피드백을 줄 근거가 없다
    (§8.4 「실패도 커밋한다」와 같은 논지 — 다만 우리는 커밋이 아니라 스풀에 남긴다).
    """
    d = spool_dir(paths, work_id)
    d.mkdir(parents=True, exist_ok=True)
    p = spool_path(paths, res.task_id, work_id)
    rec = {
        "task_id": res.task_id, "work_id": work_id, "order": order,
        "worker": res.worker, "status": res.status, "reason": res.reason,
        "base_commit": res.base_commit, "epoch": res.epoch,
        # 🔴 정본 ⑷ — 조각의 서브 브랜치. [중요] **스풀에 실어야 통합·검수가 안다** (파견과
        #    통합은 다른 프로세스다 — `epoch` 를 여기 실은 것과 같은 이유).
        "subbranch": res.subbranch, "subbranch_error": res.subbranch_error,
        "want": res.want, "files": res.files,
        "notes": res.notes, "usage": res.usage, "tail": res.tail[-4000:],
        "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)                      # [중요] 통합자가 반쯤 쓰인 응답을 읽으면 안 된다
    return str(p)


# ── 인계 — [중요] 순서가 계약이다 (소 1.3.2) ────────────────────────────────────────

@dataclass
class Handoff:
    """통합자에게 넘기는 것. [중요] **적용 순서대로**이고, 통과분만 들어간다.

    적용 순서는 분해(`decompose`)가 정한 의존 순서다 — A 가 B 를 `#include` 하면 B 가 먼저다.
    파견은 병렬일 수 있어도 **적용은 순차**다(§4.5).
    """

    work_id: str = ""
    items: list = field(default_factory=list)       # [(순서, Response)] — 파견 순서 그대로
    skipped: list = field(default_factory=list)     # [(task_id, 사유)] — 파견조차 안 한 것
    note: str = ""
    workers: int = 0                                # 이번에 맡길 수 있던 워커 수
    logged_out: list = field(default_factory=list)  # [(host, 사유)] — 로그인이 안 돼 뺀 워커 (`#1435`)

    def ordered(self) -> list:
        """[중요] **통과분만**, 적용 순서대로. 실패는 통합자에게 넘기지 않는다."""
        return [r for _, r in sorted(self.items, key=lambda kv: kv[0]) if r.ok]

    @property
    def failed(self) -> list:
        return [r for _, r in sorted(self.items, key=lambda kv: kv[0]) if not r.ok]

    @property
    def cost_usd(self) -> float:
        return sum(r.cost_usd for _, r in self.items)

    def summary(self) -> str:
        ok = self.ordered()
        out = [f"추론 파견 — 통과 {len(ok)} / 파견 {len(self.items)}"
               + (f" · 건너뜀 {len(self.skipped)}" if self.skipped else "")
               + (f" · ${self.cost_usd:.4f}" if self.cost_usd else "")]
        for i, r in sorted(self.items, key=lambda kv: kv[0]):
            out.append(f"  [{i}] {r.task_id} → {r.worker or '-'}: {r.summary}")
        for tid, why in self.skipped:
            out.append(f"  [–] {tid}: [중요] 파견하지 않았다 — {why}")
        if self.note:
            out.append(self.note)
        return "\n".join(out)


# ── 다건 파견 (소 1.3.1) ────────────────────────────────────────────────────────

def _free_workers(facts, *, clean=None) -> tuple:
    """파견 가능한 워커 **전부**. `(고른 것들, [(host, 사유)])`.

    `pick_worker` 는 하나만 고른다 — 다건 파견은 **여러 대를 동시에** 봐야 하므로 같은 판정을
    전부에 적용해 목록으로 받는다. [중요] 판정 규칙은 하나뿐이어야 하니 `pick_worker` 를 재사용한다.
    """
    chosen: list = []
    rejected: list = []
    pool = list(facts)
    while pool:
        pick = runner.pick_worker(pool, clean=clean)
        if pick.chosen is None:
            rejected += [(h, r) for h, r in pick.rejected if "다른 워커를 먼저" not in r]
            break
        chosen.append(pick.chosen)
        pool = [f for f in pool if f is not pick.chosen]
    return chosen, rejected



def _log(msg: str) -> None:
    """[중요] **파견 로그는 `[dispatch]` 접두어 하나로 모인다** — 「걸었는지」와 「왜 안 걸었는지」를
    둘 다 찍어야 침묵이 배선 사망과 구별된다(그 침묵이 2026-08-29~31 이틀을 태웠다).
    `autodispatch._log` 와 같은 형식을 쓰는 것이 요점이다 — journalctl 에서 한 줄기로 읽힌다.
    """
    print(f"[dispatch] {msg}", flush=True)


def task_targets(task: dict) -> list[str]:
    """큐 레코드 → 이 조각이 맡는 파일 전부 (`#719`). 판정(`want=`)과 워커 지시가 이 하나에서 나온다.

    [DOC] 순서: 레코드의 `target_files` 를 먼저, 그 뒤에 `target_file`·`header_file` 을 붙인다.
       각 값은 문자열로 바꿔 앞뒤 공백을 걷고, 빈 값은 버리고, 처음 나온 순서를 지켜 중복을 없앤다.
    [DOC] `target_files` 가 없거나 비거나 리스트가 아닌 옛 레코드는 종전과 **같은 결과**여야 한다 —
       `[target_file, header_file]` 중 있는 것. 아무것도 없으면 빈 목록(호출자가 거절한다).
    """
    many = task.get("target_files")
    raw = list(many) if isinstance(many, list) else []
    raw += [task.get("target_file"), task.get("header_file")]
    out: list[str] = []
    for f in raw:
        if f is None:
            continue
        s = str(f).strip()
        if s and s not in out:
            out.append(s)
    return out


def checkout_commit(paths, task_id: str, *, base: str, sub=None, task=None,
                    git=None, logf=None) -> str:
    """워커가 체크아웃할 커밋 — **골조 기준(`base`)과 따로 정한다** (`#809`).

    🔴 실측 2026-10-11: 재시도 조각이 골조 커밋에서 다시 체크아웃돼, `revise.embed` 가 서브
    브랜치에 실어 둔 `AUTO-VERIFY FEEDBACK` 이 워커에 닿지 않았다(`tip=fdf376a4` 에는 있었다).
    그래서 서브 브랜치가 **이미 있었고** 그 tip 이 골조 기준의 후손(또는 같음)이면 tip 을 쓴다.
    [중요] 그 밖은 전부 골조 기준으로 물러난다 — 판정을 못 돌린 것도 같다(fail-closed).
    [주의] 동결 원본·짝 채우기·재사용 키·`Response.base_commit` 은 여전히 `base` 다.
    """
    log = logf or _log
    tip = str(getattr(sub, "tip", "") or "").strip()
    chosen, why = base, ""
    if not base:
        why = "골조 기준이 비었다"
    elif sub is None or not getattr(sub, "existed", False):
        why = ""                                     # 신설 — tip 이 곧 골조 기준이다
    elif not tip:
        why = "서브 브랜치 tip 을 모른다"
    elif tip == base:
        why = ""
    else:
        try:
            from .attempt import WRITE_REMOTE, _git
            from .attempt import has_commit as _has
            g, repo = (git or _git), Path(paths.repo)
            if git is None and not _has(repo, tip):
                # revise.embed 와 같은 ref 로 가져온다 — 내용이 같은 서브 브랜치다
                g(repo, "fetch", WRITE_REMOTE,
                  f"+refs/heads/{sub.branch}:refs/ax/revise/{task_id}")
            # [중요] 종료코드가 아니라 **값으로** 판정한다(`attempt.plan_remote_cleanup` 과 같은 규약)
            full = g(repo, "rev-parse", f"{base}^{{commit}}").strip()
            mb = g(repo, "merge-base", full, tip).strip()
            if full and mb == full:
                chosen = tip
            else:
                why = f"tip {tip[:8]} 이 골조 {base[:8]} 의 후손이 아니다 (merge-base={mb[:8] or '?'})"
        except Exception as e:                               # noqa: BLE001
            why = f"후손 판정을 못 돌렸다 — {type(e).__name__}: {str(e)[:160]}"
    if why:
        log(f"[subbranch] {task_id} 체크아웃은 골조 기준 {base[:8]} — {why} (#809)")
    elif chosen != base:
        log(f"[subbranch] {task_id} 체크아웃은 서브 브랜치 tip {chosen[:8]} — 골조 "
            f"{base[:8]} 의 후손이다 (재시도 피드백을 싣는다 · #809)")
    queued = str((task or {}).get("base_commit") or "").strip()
    if queued and chosen and queued != chosen:
        # [주의] 정보만 남긴다 — 처분을 바꾸지 않는다
        log(f"[subbranch] [주의] {task_id} 큐의 base_commit {queued[:8]} ≠ 체크아웃 "
            f"{chosen[:8]} (#809 · 정보)")
    return chosen


def dispatch_task(paths, facts, task, *, api=runner._api, work_id: str = "", order: int = 0,
                 runner_=None, reader=None, ssh=None, mode: str = "",
                 timeout: int = runner.DEFAULT_TIMEOUT, watch=None) -> Response:
    """집어 둔 태스크 하나를 티켓대로 시키고 결과를 스풀에 남긴다. 티켓이 없으면 보내지 않는다."""
    task_id = str(task.get("task_id") or task.get("id") or "")
    if not task_id:
        raise DispatchError(f"claim 응답에 task_id 가 없다 — {str(task)[:160]}")
    work_id = (work_id or "").strip() or str(task.get("work_id") or "")
    if not work_id:
        raise DispatchError(f"work_id 가 없다 — 분산작업 브랜치를 못 정한다 (task={task_id})")
    if not ticket_run.ticket_id(task):
        raise DispatchError(f"하위 티켓이 없는 태스크는 워커에 보내지 않는다 (task={task_id})")
    return ticket_run.dispatch(paths, facts, task, work_id=work_id, order=order, api=api, mode=mode,
                               timeout=timeout, runner_=runner_, reader=reader, ssh=ssh, watch=watch)


def _notify_blocked(task_id: str, task: dict, marker: str, summary: str,
                    *, kind: str = "env", api=runner._api) -> None:
    """환경 실패를 **그 자리에서** work 의 레드마인 이슈에 적는다 (`#391`·`#399`).

    [중요] **조각 실패는 종전에 이슈로 가지 않았다** — 라운드가 전부 끝나야 공지가 났다.
    그래서 조각이 막혀 work 이 `in_progress` 로 남는 동안 요청자는 아무것도 못 들었고,
    2026-09-12 에는 **사람이 손으로 취소해서야** 풀렸다(소프트 프리징).
    환경 실패는 **사람이 고쳐야 풀리는 것**이라 특히 즉시 알려야 한다.
    [주의] **조용히 실패하지 않는다** — 못 적으면 그 사실을 로그에 남긴다. 그리고 알림
    실패가 파견을 막지 않는다(큐가 정본이고 레드마인은 기록이다).
    """
    try:
        wid = task.get("work_id") or ""
        meta = (api("GET", f"/api/v1/works/{wid}") or {}) if wid else {}
        iid = (meta.get("work") or meta).get("redmine_issue_id")
        if not iid:
            _log(f"[{kind}] {task_id} 알림 못 보냄 — work 에 redmine_issue_id 가 없다")
            return
        from .. import redmine as _rm
        if kind == "quota":
            note = "\n".join([
                f"## 🔴 조각 `{task_id}` — **한도 소진** (재시도하지 않음 · 다른 워커가 집는다)",
                "",
                f"- 워커: `{task.get('assignee') or '?'}` — **5시간 차단**",
                f"- 신호: `{marker}`",
                "",
                "**코드 실패가 아니라 자원 문제다.** 한도는 **공용 자원**이라 다시 부르면 더",
                "태운다(실측 2026-09-04: `429` 하나로 4조각 중 3이 동시에 죽었다). 이 조각은",
                "`pending` 으로 돌아갔고 **다른 워커가 집으면 그대로 진행된다** — 사람이 할 일은",
                "없을 수 있다. 남은 워커가 전부 막히면 그때는 라운드가 멈춘다.",
            ])
        elif kind == "auth":
            note = "\n".join([
                f"## 🔴 조각 `{task_id}` — **Claude 로그인 확인 실패** (다른 워커가 이어받는다)",
                "",
                f"- 워커: `{task.get('assignee') or '?'}`",
                f"- 신호: `{marker}`",
                f"- 원인: {summary}",
                "",
                "이 조각은 대기로 돌아갔고, 이 워커에는 이 조각을 5시간 맡기지 않는다.",
                "로그아웃·만료이면 해당 워커에서 `claude auth login` 을 한다. 로그인하면 다음 조각부터 다시 쓴다.",
                "로그인돼 있으면 원인을 본다. 자동 로그인은 실행하지 않았다.",
            ])
        else:
            note = "\n".join([
                f"## 🔴 조각 `{task_id}` — **실행 환경 실패** (재시도하지 않음)",
                "",
                f"- 워커: `{task.get('assignee') or '?'}`",
                f"- 신호: `{marker}`",
                f"- 층1 판정: {summary}",
                "",
                "**코드 실패가 아니라 그 기계의 실행 환경 문제다.** 같은 기계에 다시 보내도 같은",
                "이유로 죽으므로 재시도하지 않았다 — 재시도는 토큰만 태운다. 남은 조각은 계속 돈다.",
                "",
                "[중요] Windows 워커는 SSH(**세션 0**)에서 codex 샌드박스 자식이 죽는다 —",
                "**세션 1 경유면 산다**(`#401` · 리포트 63).",
            ])
        _rm.update_issue(int(iid), notes=note)
        _log(f"[{kind}] {task_id} 요청자에게 알렸다 — 레드마인 #{iid}")
    except Exception as e:                                 # noqa: BLE001
        _log(f"[{kind}] {task_id} 알림 실패 — {type(e).__name__}: {e}")


def _notify_revalidation(work_id: str, task_id: str, metadata: dict,
                         *, api=runner._api) -> None:
    """로컬 채택의 표지와 출처를 기존 work 이슈에 기록한다."""
    try:
        meta = api("GET", f"/api/v1/works/{work_id}") or {}
        iid = (meta.get("work") or meta).get("redmine_issue_id")
        if not iid:
            _log(f"[revalidation] {task_id} 이슈 기록 생략 — redmine_issue_id 없음")
            return
        from .. import redmine
        redmine.update_issue(int(iid), notes=(
            f"조각 `{task_id}` 로컬 생성: 클라우드 재검증 필요.\n\n"
            + json.dumps(metadata, ensure_ascii=False, sort_keys=True)))
    except Exception as e:                                   # noqa: BLE001
        _log(f"[revalidation] {task_id} 이슈 기록 실패 — {type(e).__name__}: {e}")


def _health_note(paths, skel: dict, tid: str, log) -> str:
    """`#1133` — lane 프롬프트에 붙일 확정 H 사실 블록. 조회 실패는 파견을 막지 않는다(경고 생략 + 로그)."""
    try:
        from .. import health_warnings as _HW
        got = _HW.dispatch_warnings(paths, sorted(skel))
        if got.get("health_warnings_error"):
            log(f"[dispatch] {tid} 건강도 경고 생략 — {got['health_warnings_error']}")
        warn = got.get("health_warnings") or []
        if warn:
            log(f"[dispatch] {tid} 확정 H {len(warn)}건을 lane 프롬프트에 싣는다 — "
                + ", ".join(w["label"] for w in warn))
        return _HW.lane_note(warn)
    except Exception as e:                                   # noqa: BLE001
        log(f"[dispatch] {tid} 건강도 경고 생략 — {type(e).__name__}")
        return ""


def usage_line(task_id: str, rec: dict, mode: str, meta: dict | None = None) -> str:
    """`[usage]` 로그 한 줄. 종전 문구는 그대로 두고 **뒤에만** 붙인다 (`#726`).

    🔴 `#726` (사용자 결정 2026-10-09 (가)): 입력이 캐시인지 아닌지가 비용을 가른다 — 실측
    `.43` 조각은 입력 870,003 중 비캐시가 72,691 이었다. 그래서 둘 다 알 때만
    `비캐시 … · 캐시 …(…%)` 를, 세션 id 를 알 때만 `세션 <앞 8자>` 를 붙인다.
    [주의] 나눔은 `usage.input_split` 이 계열별로 한다(codex 는 입력이 캐시를 포함한다).
    모르는 값은 0 으로 적지 않고 붙이지 않는다.
    """
    from . import usage as _U                                # noqa: PLC0415
    line = (f"[usage] {task_id} lane={rec['lane'] or '?'} mode={mode} "
            f"입력 {rec['input_tokens']:,} · 출력 {rec['output_tokens']:,} · "
            + (f"${rec['cost_usd']:.4f}" if rec["cost_known"] else "비용 미상")
            + ("" if rec["measured"] else " · [주의] 토큰 미측정"))
    inner = (meta or {}).get("usage") if isinstance(meta, dict) else None
    inner = inner if isinstance(inner, dict) else {}
    split = _U.input_split(rec.get("lane") or mode, inner.get("input_tokens"),
                           inner.get("cache_read_input_tokens"),
                           inner.get("cache_creation_input_tokens"))
    if split is not None:
        uncached, cached = split
        whole = uncached + cached
        pct = f"{cached / whole * 100:.1f}" if whole else "0.0"
        line += f" · 비캐시 {uncached:,} · 캐시 {cached:,}({pct}%)"
    sid = rec.get("session_id")
    if isinstance(sid, str) and sid:
        line += f" · 세션 {sid[:8]}"
    return line


def commit_task(paths, facts, task, *, work_id: str, base: str, want, branch: str,
                api=runner._api, runner_=None, reader=None, ssh=None, mode: str = "",
                timeout: int = runner.DEFAULT_TIMEOUT, checkout: str = "", watch=None) -> Response:
    """워커에게 본문을 쓰게 하고 커밋한 뒤, 결과를 큐에 적는다.

    커밋하면 제출하고 완료로 닫는다. 실패하면 이유에 따라 다시 맡기거나 종결한다. 집은 채로 끝나면 리스 1200초 동안
    아무도 못 집으므로 실패도 반드시 반납한다. `watch` (`#1372`) 는 워커 예약의 `on_start`·`on_exit` 다.
    """
    from . import revise as _RV
    from . import wcommit
    from . import workmodel as WM

    task_id = str(task.get("task_id") or task.get("id") or "")
    epoch = task.get("epoch")
    generation = {}

    def llm(f, tid, files):
        """본문을 쓴다. [중요] **git 은 안 만진다** — 커밋은 `wcommit` 이 결정적으로 한다.

        lane 모드는 #840의 quota 전용 클라우드→로컬 정책을 따른다.
        원격 codex/claude 지휘자 모드는 기존 실행 계약을 유지한다.

        [주의] `runner_` 주입이 **가장 먼저**다 — 테스트가 그 자리를 쓴다(실 CLI·실 노드를
        두드리지 않게). 주입이 없을 때만 레인 체인이 돈다.
        """
        with runner._Beater(lambda: runner.heartbeat(tid, f.host, api=api)):
            if runner_ is not None:
                rc, out = runner_(f, tid, timeout)
                return rc, out
            # 🔴 [중요] **지휘자 모드** (`#385`, 사용자 결정 2026-09-08 — ② 병존).
            #    `lane` 이면 종전 그대로 마스터가 텍스트를 만들어 써 넣고, `claude`/`codex` 면
            #    **워커에서 지휘자가 돈다**. [주의] 출처를 함께 찍는다 — 경로가 둘 이상인데
            #    「왜 이 모드로 돌았나」를 안 밝히는 로그는 나중에 아무 도움이 안 된다.
            _m, _src = _MODE.current(mode)
            if _m != "lane":
                _log(f"[mode] {tid} 지휘자={_m} (출처 {_src}) — 워커에서 실행한다")
                _rc, _out = runner.run_worker(f, tid, files=files, runner=None, mode=_m, timeout=timeout,
                                              ticket=ticket_run.grant(task, f.host, timeout), **(watch or {}))
                # 🔴 [중요] **지휘자가 자기 입으로 한 말을 남긴다** (`#391`). 종전에는 이
                #    `_out` 을 아무도 안 받아서, 워커에서 무슨 일이 있었는지가 통째로 사라졌다.
                #    `.2` 의 codex 가 *"파일 쓰기 도구가 실패했다"* 고 말하고 있었는데 마스터에는
                #    검사 실패 한 줄만 남았고, 그 오독이 이틀을 태웠다.
                #    [주의] **rc==0 일 때도 찍는다** — 이번 사고가 정확히 `rc=0` 이었다.
                for _ln in runner.agent_report(_out, rc=_rc):
                    _log(f"[agent] {tid} @{f.host} {_ln}")
                # 🔴 **워커가 UE5 빌드를 돌렸는지 남긴다** (실측 2026-09-13) — 지시문이 막지만
                #    실제로 안 돌렸는지는 따로 잰다. `.2` 에서 샌드박스 빌드가 오류 창을 띄워 7분을 붙잡았다.
                for _bd in runner.build_attempts(_out):
                    _log(f"[agent] {tid} @{f.host} 🔴 워커가 UE5 빌드를 돌렸다 — {_bd} "
                         f"(지시문이 금지한다 · 빌드 판정은 요청자 몫)")
                # `#764` 3a — 위임 여부(codex 는 명령 이벤트 · claude 는 미상)
                for _dl in runner.delegation_notes(_out):
                    _log(f"[agent] {tid} @{f.host} {_dl}")
                generation["refused"] = ticket_run.reported(api, tid)
                if generation["refused"]:                    # 손댄 것이 있어도 커밋하지 않는다
                    return 1, generation["refused"]
                return _rc, _out
            from . import lanes as _LN
            text = ticket_run.lane_text(task)
            ticket_run.sync(api, tid, log=_log, started=True)
            skel = ticket_run.sources(paths, base, files)
            got, tried = _LN.run_chain(f, skel, timeout=timeout, logf=_log, ticket=text,
                                       note=_health_note(paths, skel, tid, _log))
            generation["attempts"] = [dict(lane=t.lane, kind=t.failure_kind or
                                           ("success" if t.ok else "error")) for t in tried]
            # 🔴 **계측을 봉투에 실어 보낸다** (`#387`). 종전에는 합성 문자열만 돌려줘서
            #    `LaneRun.usage` 가 이 자리에서 **버려졌다** — 레인 비용을 영영 못 쟀다.
            #    봉투는 `claude --output-format json` 과 같은 모양이라 받는 쪽(`wcommit`)이
            #    지휘자 갈래와 **같은 `_unwrap` 한 번**으로 푼다. 갈래를 만들지 않는다.
            from . import usage as _U
            if got is None:
                why = " / ".join(t.summary for t in tried) or "레인이 없다"
                # [중요] 실패해도 계측을 싣는다 — 태운 토큰은 실패해도 태운 것이다.
                #    시도한 레인 중 **마지막으로 계측이 잡힌 것**을 남긴다.
                last = next((t.usage for t in reversed(tried) if t.usage is not None), None)
                return 1, _U.envelope(f"RESULT: BLOCKED - all lanes failed: {why}",
                                      _U.meta_from_usage(last))
            generation.update(needs_revalidation=got.needs_revalidation,
                              model=got.lane, provenance=got.provenance,
                              skeleton=skel, prompt=_LN.build_prompt(skel, ticket=text))
            return 0, _U.envelope(f"RESULT: DONE (lane={got.lane})",
                                  _U.meta_from_usage(got.usage))

    c = ticket_run.commit(facts, task, work_id=work_id, base_commit=(checkout or base), want=want,
                          llm=llm, ssh=ssh, reader=reader, branch=branch, log=_log)

    res = Response(task_id=task_id, worker=facts.host, want=list(c.want),
                   # 되읽지 않은 본문은 빈 글이다 — 가진 척하지 않는다
                   files=dict.fromkeys(c.want, "") if c.ok else {},
                   base_commit=base, epoch=epoch)
    # 🔴 **계측을 스풀까지 옮기고 집계 로그에 한 줄 남긴다** (`#387`).
    #    [중요] **성공·실패 갈래보다 위에 둔다** — 실패한 실행도 토큰은 태웠고, 갈래 안에
    #    두면 한쪽이 빠진다(그것이 이 일감의 증상이었다: 계측이 조용히 사라졌다).
    res.usage = dict(c.usage)
    res.notes.extend(c.notes)
    try:
        from . import usage as _U                            # noqa: PLC0415
        _m, _src = _MODE.current(mode)
        _rec = _U.record(paths.usage_log, c.usage, task_id=task_id, work_id=work_id,
                         worker=facts.host, mode=_m, rc=0 if c.ok else 1, seconds=c.seconds)
        if _rec.get("error"):
            # [중요] 조용히 넘기지 않는다 — 계측이 안 남는 것 자체가 이 일감의 증상이었다.
            res.notes.append(f"[주의] 계측 기록 실패 — {_rec['error']}")
            _log(f"[usage] [주의] {task_id} 기록 실패 — {_rec['error']}")
        else:
            _log(usage_line(task_id, _rec, _m, c.usage))
    except Exception as e:                                   # noqa: BLE001
        # [주의] 계측이 파이프라인을 죽이지 않는다 (원전도 `except: pass`). 사유는 남긴다.
        _log(f"[usage] [주의] {task_id} 계측 예외 — {type(e).__name__}: {e}")
    if c.ok:
        res.status = runner.DONE
        _log(f"[wcommit] {task_id} {c.summary}")
        # [중요] **커밋이 생겼으므로 제출한다** (원전 `submit_result` 자리)
        self_check = {}
        revalidation_note = ""
        if generation.get("needs_revalidation"):
            import hashlib
            from . import revalidation

            round_no = int(task.get("round") or 0)
            identity = dict(base_commit=base, round=round_no, files=c.head,
                            want=sorted(c.want))
            fingerprint = hashlib.sha256(json.dumps(
                identity, sort_keys=True, ensure_ascii=False,
                separators=(",", ":")).encode("utf-8")).hexdigest()
            metadata = dict(generation, work_id=work_id, task_id=task_id,
                            round=round_no, base_commit=base,
                            checkout_commit=checkout or base, branch=c.branch,
                            head_commit=c.head, want=list(c.want), files={})
            revalidation.mark(paths.root, "task", task_id, fingerprint=fingerprint,
                              metadata=metadata)
            self_check = dict(needs_revalidation=True, model=generation["model"],
                              provenance=generation["provenance"], fingerprint=fingerprint)
            revalidation_note = " · needs_revalidation=true " + json.dumps(
                self_check, ensure_ascii=False, sort_keys=True)
            res.notes.append("[주의] 로컬 생성 — " + revalidation_note)
        out = runner.Outcome(status=runner.DONE, branch=c.branch, head=c.head,
                             tail=(c.reason or "")[-2000:], self_check=self_check)
        try:
            runner.submit(task_id, out, epoch=epoch, worker_id=facts.host, api=api)
            if self_check:
                _notify_revalidation(work_id, task_id, self_check, api=api)
            # [중요] **제출에서 끝내지 않는다 — 조각의 끝은 여기다.** 커밋이 생겼으므로
            #    이 조각은 끝났다. verify 까지 내야 큐에서 terminal 이 되고,
            #    조각이 전부 terminal 이 돼야 `.33` 에 완료 공지가 나간다(정본 ⑹).
            #    [주의] 종전에는 이 판정이 「통합자」 안에 있었고 통합은 사람 승인을 기다렸다 —
            #    승인하라는 공지가 통합 뒤에 나오는 **교착**이었다(실측 2026-09-03 22:30).
            try:
                runner.verify(task_id, passed=True,
                              feedback=f"조각 작업 완료 — {c.branch} ← {c.head[:8]}. "
                                       f"[주의] 검증 아님: 통합 검사는 `.33` 이 서브 브랜치를 "
                                       f"전부 머지한 뒤 한 번 한다{revalidation_note}", api=api)
                _log(f"[wcommit] {task_id} 조각 종결 — 큐에 완료 기록 (검증은 `.33`)")
            except Exception as e:                           # noqa: BLE001
                # [중요] 조용히 넘기지 않는다 — 이 한 줄이 안 나가면 공지가 통째로 멈춘다.
                res.notes.append(f"[중요] 커밋·제출은 됐는데 판정(verify)이 실패했다 — "
                                 f"{type(e).__name__}: {e}. **공지가 안 나간다**")
                _log(f"[wcommit] [중요] {task_id} verify 실패 — {e} (공지가 막힌다)")
        except Exception as e:                               # noqa: BLE001
            # [주의] 제출 실패는 **커밋을 되돌리지 않는다** — 코드는 브랜치에 안전하게 있다.
            #    사유만 남긴다(사람이 재제출한다). 조용히 성공으로 접지 않는다.
            res.notes.append(f"[중요] 커밋은 됐는데 큐 제출이 실패했다 — {type(e).__name__}: {e}")
            _log(f"[wcommit] {task_id} 제출 실패 — {e}")
    else:
        notice_args = None
        res.status = runner.BLOCKED
        res.reason = c.summary
        # [중요] **`c.notes` 를 흘리지 않는다** (`#391`) — 지휘자의 말이 여기 담겨 오고,
        #    이것이 task 레코드에 남아야 `.33` 과 다음 세션이 「왜 못 채웠나」를 안다.
        _log(f"[wcommit] {task_id} {c.summary}")
        # 🔴 **상한 있는 재시도** (`#388`) — 사유를 티켓에 적어 다시 맡기고, 상한이면 종결한다.
        issues = [c.summary]
        attempt = int(task.get("attempt_count") or 1)
        # 🔴 **환경이 죽었으면 재시도하지 않는다** (`#391` 완결 · 실측 2026-09-12).
        #    사유를 알려 줘도 그 기계에서는 스킬조차 못 읽는다 — 상한만 태운다.
        #    판정 근거는 **지휘자가 자기 입으로 한 말**(`c.notes`)이고, 그것을 남기게 만든
        #    것이 `#391` 이다. 여기서 새 신호를 지어내지 않는다.
        # 🔴 **한도 소진은 조각을 죽이지 않는다 — 다른 워커에게 넘긴다** (사용자 지적
        #    2026-09-12). 환경 실패와 같은 부류(코드 실패가 아니고 재시도가 더 태운다)지만
        #    **처분이 다르다**: 그 기계만 못 하는 것이므로 `pending` 으로 되돌린다.
        #    큐가 그 동작을 이미 갖고 있다(`logic_lifecycle.py:196` — `quota_exhausted` 면
        #    `pending` 복귀 + 그 워커 **5시간 차단**). 🔴 그런데 **그 사유를 아무도 보내지
        #    않고 있었다** — 배관은 있고 만드는 코드가 0건이었다(`#388` 과 같은 병).
        decision = WM.decide_failure(task, issues=issues, notes=c.notes, summary=c.summary,
                                     refused=generation.get("refused") or "")
        # A chain with a format/fact/call/write failure is not a quota release
        # merely because another attempt's diagnostic contains quota words.
        # 🔴 #840 ② — 비교는 `wcommit.STAGE_LLM` 으로 한다. 종전 `"llm"` 은 wcommit 이 쓰는
        #    「본문 작성」과 달라 이 가드가 운영에서 한 번도 발동하지 않았다(검사는 "llm" 주입).
        if generation.get("attempts") and c.stage == wcommit.STAGE_LLM:
            decision = WM.FailureDecision(_RV.REJECT, WM.UNKNOWN,
                                           reason="cloud generation chain failed")
        verdict, fp = decision.verdict, decision.fingerprint
        auth_hit = decision.marker if decision.kind == WM.AUTH else ""
        quota_hit = decision.marker if decision.kind == WM.QUOTA else ""
        env_hit = decision.marker if decision.kind == WM.ENVIRONMENT else ""
        if auth_hit:
            auth_detail = decision.auth_detail
            res.reason = f"Claude 인증 확인 실패 @{facts.host}: {auth_detail}"
            res.notes.append(f"[중요] {res.reason} — 코드 실패가 아니다. 대기로 돌려 다른 워커에 맡긴다 "
                             f"(이 워커는 이 조각을 5시간 못 집는다)")
            _log(f"[auth] {task_id} {res.reason} — 대기로 돌리고 다른 워커에 맡긴다")
            notice_args = (task, auth_hit, res.reason, "auth")
        elif quota_hit:
            res.notes.append(
                f"🔴 [중요] **한도 소진이다 — 코드 실패가 아니다** (`{quota_hit}`). "
                f"재시도하지 않는다 — 한도는 **공용 자원**이라 다시 부르면 더 태운다. "
                f"이 조각은 `pending` 으로 돌아가고 이 워커는 5시간 차단된다(다른 워커가 집는다).")
            _log(f"[quota] {task_id} 🔴 한도 소진 ({quota_hit}) — pending 복귀, "
                 f"워커={facts.host} 5h 차단")
            notice_args = (task, quota_hit, c.summary, "quota")
        elif env_hit:
            res.notes.append(
                f"🔴 [중요] **실행 환경 실패다 — 코드 실패가 아니다** (`{env_hit}`). "
                f"재시도하지 않는다(attempt {attempt}) — 같은 기계에서 같은 이유로 죽는다. "
                f"이 워커의 실행 경로를 고쳐야 한다(`#401`: Windows 는 SSH 세션 0 에서 codex "
                f"샌드박스 자식이 죽는다 · 세션 1 경유면 산다).")
            _log(f"[env] {task_id} 🔴 실행 환경 실패 ({env_hit}) — 재시도 없이 종결, "
                 f"워커={task.get('assignee') or '?'}")
            # 🔴 **즉시 요청자에게 알린다** — 라운드 끝까지 기다리면 그동안 요청자는
            #    아무것도 못 듣는다(`#399` · 2026-09-12 소프트 프리징의 그 자리).
            notice_args = (task, env_hit, c.summary, "env")
        elif decision.kind == WM.REFUSED:                    # `#1386` — 티켓대로는 할 수 없다
            res.reason = decision.reason
            _log(f"[ticket] {task_id} 재시도 없이 멈춘다 — {decision.reason}")
        # [DOC] 🔴 `#615` (가) — **직전 시도와 출력이 같으면 재시도는 무의미하다.** 판정 순서는
        #    한도 → 환경 → **출력 반복** → `classify` 다(앞 두 갈래는 처분이 달라 먼저 본다).
        #    지문은 지휘자의 말(`c.notes`)로 만들고, 직전 지문은 `task["last_feedback"]` 에 있다
        #    (`revise.tag_detail` 이 앞서 실어 둔 것). 출력이 비면 지문이 없어 이 갈래를 타지 않는다.
        repeat_hit = decision.kind == WM.REPEAT
        if repeat_hit:
            res.notes.append(f"🔴 [중요] 직전 시도와 출력이 같다(fp={fp}) — 재시도 무의미, 종결")
            _log(f"[repeat] {task_id} 🔴 직전 시도와 출력이 같다(fp={fp}) — 재시도 없이 종결")
        r_result = ""
        if verdict == _RV.REVISE:
            r_result = _RV.REVISE
            _log(f"[ticket] {task_id} {attempt}/{_RV.MAX_ATTEMPTS} — 사유를 티켓에 적고 다시 맡긴다")
        elif decision.kind == WM.CAP:
            res.notes.append(f"[중요] 재시도 상한 — attempt {attempt} ≥ {_RV.MAX_ATTEMPTS}, "
                             f"종결한다(원전 `reject`)")
            _log(f"[revise] {task_id} 상한 도달 attempt={attempt} → 종결")
        try:
            # [중요] 사유가 처분을 정한다 — `quota_exhausted`·`auth_failed` 는 큐가 **pending 복귀**로 받는다
            _reason = ("quota_exhausted" if quota_hit else
                       "auth_failed" if auth_hit else runner.BLOCKED)
            _detail = res.reason if auth_hit else c.summary
            _told = WM.failure_detail(_detail, decision.kind, fp)
            if decision.kind != WM.REFUSED:                  # 워커가 보고할 때 큐가 이미 닫았다
                _got = runner.submit_fail(task_id, _reason, ticket_run.feedback(_told, issues),
                                          epoch=epoch, worker_id=facts.host, api=api, result=r_result)
                res.released = bool(auth_hit and (_got or {}).get("released"))
        except Exception as e:                               # noqa: BLE001
            res.notes.append(f"[주의] 반납도 실패했다 — {type(e).__name__}: {e}")
        if notice_args:
            n_task, n_marker, n_summary, n_kind = notice_args
            _notify_blocked(task_id, n_task, n_marker, n_summary, kind=n_kind, api=api)
    ticket_run.sync(api, task_id, log=_log)
    return res


def run_many(paths, *, limit: int = 4, facts=None, project: str = "", api=runner._api,
             clean=runner.AUTO, parallel: bool = True, work_id: str = "",
             runner_=None, reader=None, ssh=None, mode: str = "",
             timeout: int = runner.DEFAULT_TIMEOUT) -> Handoff:
    """큐에서 최대 `limit` 건을 집어 추론시키고, **인계 묶음**을 돌려준다 (소 1.3.1).

    [중요] **워커가 빌 때만 집는다.** 집어놓고 못 돌리는 것이 가장 나쁘다 — `run_once` 가 이미
    같은 규칙이다(리스가 1200초 붙잡히고 사람은 *"왜 아무것도 안 도나"* 를 본다).

    🔴 [중요] **병렬이 기본값이다** (사용자 확정 2026-09-03). 정본 ⑸: *"작업을 전달받은
    **워커들은** … **각각** 지정된 서브 브랜치에 커밋하고 작업을 마치고 **다음 작업을
    요청**한다"* — 복수 워커가 동시에 돌고 각자 끝나면 다음을 집는 것이 그 문장이고,
    **클래스 단위로 쪼개는 이유가 그것**이다(`#343` 「클래스 단위 조각은 독립」).
    [주의] 종전 기본값은 `False` 였고 근거가 *"워커 2대 = 12% 빠르고 90% 비쌌다"*(실측
    2026-08-09)였다. **비용은 사용자가 판단할 것이고 내가 기본값으로 정할 것이 아니다** —
    직렬로 두면 조각을 쪼갠 값이 사라진다. 끄려면 호출자가 `parallel=False` 를 명시한다.

    [중요] **실패한 태스크의 후속(`depends_on`)은 파견하지 않는다.** 큐는 `failed` 를 의존 해소로
    **센다**(`logic_claim.py`: *"failed 도 dependents 차단 X — 영원 block 방지"*). 그 선택은
    큐 입장에서 맞지만, 뎁스 분할(`X.d1`→`X.d2`)에서는 앞 단계 없이 뒷 단계를 추론하면
    **헛일이 확실하다.** 이번 실행에서 실패한 것을 마스터가 기억해 막는다.
    """
    if facts is None:
        facts = [bundle.probe(h, u, p, d, r, dp)
                 for h, u, p, d, r, dp in bundle.workshops(project or paths.name)]
    if clean == runner.AUTO:
        clean = runner.cleanliness(project or paths.name)

    hand = Handoff(work_id=work_id)
    # `#1372` — 다른 작업(웨이파인더 노드·다른 조각)이 쓰는 워커를 먼저 뺀다. 장부를 못 읽으면 집지 않는다.
    try:
        facts, reserved = _WR.available(facts)
    except (_WR.issue_lock.IssueLockError, OSError) as e:
        hand.note = f"[중요] 워커 예약 장부를 읽을 수 없어 파견을 멈췄다 — {e}"
        _log(hand.note)
        return hand
    workers, rejected = _free_workers(facts, clean=clean)
    # `#1435` — 로그인이 풀린 워커에는 맡기지 않는다. 주입 실행기는 `run_worker` 와 같이 확인하지 않는다.
    if runner_ is None:
        from . import conductor_auth                         # noqa: PLC0415
        workers, hand.logged_out = conductor_auth.split_by_login(workers, _MODE.current(mode)[0], logf=_log)
    hand.workers = len(workers)
    rejected = reserved + rejected + hand.logged_out
    # [중요] `#318` 완료 조건 5 — 회수돼 돌아온 태스크를 **집었다는 사실**을 보고에 남긴다.
    #    claim 이 그것을 집으면서 `worker_id` 를 갱신하고 `epoch` 를 올린다(= 재파견이다).
    #    말하지 않으면 「처음 파견」과 「재파견」이 구분되지 않는다.
    try:
        _w = runner.waiting_summary(project or paths.name, api=api)
        if _w["reclaimed"]:
            hand.note = (f"[주의] 회수된 태스크 {_w['reclaimed']}건이 대기 중이다 — "
                         f"이번 파견이 그것을 다시 민다")
    except Exception:                                        # noqa: BLE001
        pass
    if not workers:
        hand.note = ("[중요] 파견할 워커가 없어 claim 조차 하지 않았다 — "
                     + ("; ".join(f"{h}: {r}" for h, r in rejected) or "후보 자체가 없다"))
        return hand
    spare: list = []
    if not parallel:
        workers, spare = workers[:1], workers[1:]     # `#1372` — 먼저 잡힌 워커면 다음으로 간다
        hand.note = ("[주의] **직렬로 돌렸다 — 호출자가 `parallel=False` 를 명시했다.** "
                     "기본값은 병렬이다(정본 ⑸, 사용자 확정 2026-09-03).")
    elif len(workers) == 1:
        # [중요] **워커가 하나면 병렬이라도 실제로는 직렬이다** — 그 사실을 숨기지 않는다.
        #    「병렬로 켰다」와 「병렬로 돌았다」는 다르고, 뒤엣것만 실측이다.
        hand.note = (f"[주의] 병렬이지만 **파견 가능한 워커가 1대**라 실제로는 직렬로 돈다"
                     + (f" — 제외: {'; '.join(f'{h}: {r}' for h, r in rejected)}"
                        if rejected else ""))

    lock = threading.Lock()
    state = {"taken": 0, "failed": set(), "stop": False,
             # [중요] `#342` — 빈손인 워커를 센다. 전원이 빈손일 때만 「큐가 비었다」다.
             "idle": set(), "workers": len(workers), "contended": [],
             # `#1435` — 이번 바퀴에 로그인 문제로 돌아온 조각 · 그래서 이번 파견에서 뺀 워커
             "limit": limit, "released": [], "dropped": set(), "broken": False}

    def step(f, hold) -> bool:
        """예약한 워커로 하나 집어 처리한다. 더 집을 것이 없으면 False."""
        with lock:
            if state["stop"] or state["taken"] >= state["limit"]:
                return False
            state["taken"] += 1
            order = state["taken"]
        task = runner.claim(f.host, f.capabilities, work_id=work_id, api=api)
        if not task:
            # [중요] **빈 claim 은 「큐가 비었다」가 아니다** (`#342`, 실측 2026-08-30).
            #    능력 라우팅이 있으면 *"나에게 줄 게 없다"* 일 수 있다. 실측: `.43`(ue5 없음)
            #    이 `requires=[ue5]` 태스크 4건 앞에서 즉시 빈 값을 받았고, 그것을 「큐가
            #    비었다」로 읽어 **`.2` 까지 세웠다** — 첫 조각만 돌고 나머지 3건이 남았다.
            #    그래서 **자기 루프만** 끝내고, 모두가 빈손일 때만 전체를 세운다.
            with lock:
                state["taken"] -= 1
                state["idle"].add(f.host)
                if len(state["idle"]) >= state["workers"]:
                    state["stop"] = True    # 전원이 빈손 — 그때가 「큐가 비었다」
            return False
        task_id = str(task.get("task_id") or task.get("id") or "")
        deps = list(task.get("depends_on") or [])
        with lock:
            blocked = [d for d in deps if d in state["failed"]]
        if blocked:
            # [중요] 앞 단계가 이번에 실패했다. 추론해도 헛일이므로 **파견하지 않고 반납한다.**
            why = f"선행 {', '.join(blocked)} 이 이번 실행에서 실패했다"
            try:
                # [중요] `#318` — 반납도 신원·epoch 게이트를 통과해야 한다. 이 태스크는
                #    방금 `f.host` 로 claim 했으므로 그것이 소유자다.
                runner.submit_fail(task_id, "선행 실패", why, api=api,
                                   epoch=task.get("epoch"), worker_id=f.host)
            except runner.QueueError as e:
                why += f" · [중요] 반납 실패({e}) — 리스 만료까지 붙잡힌다"
            with lock:
                hand.skipped.append((task_id, why))
                state["failed"].add(task_id)
            return True
        try:
            hold.took(task)
            res = dispatch_task(paths, f, task, api=api, work_id=work_id, order=order,
                               runner_=runner_, reader=reader, ssh=ssh,
                               timeout=timeout, mode=mode, watch=hold.watch())
        except Exception as e:                       # noqa: BLE001
            # [중요] 집은 태스크를 붙잡은 채 죽지 않는다. 반납이 실패해도 사유를 남긴다.
            res = Response(task_id=task_id, worker=f.host,
                           reason=f"{type(e).__name__}: {e}")
            try:
                runner.submit_fail(task_id, "파견 실패", res.reason, api=api,
                                   epoch=task.get("epoch"), worker_id=f.host)
            except Exception as e2:                  # noqa: BLE001
                res.reason += f" · [중요] 반납 실패({e2}) — 리스 만료까지 붙잡힌다"
        with lock:
            if getattr(res, "released", False):          # `#1435` — 실패가 아니다. 다른 워커가 다시 집는다
                hand.skipped.append((task_id, f"{res.reason} — 대기로 돌려 다른 워커에 맡긴다"))
                state["limit"] += 1
                state["workers"] -= 1
                state["released"].append(task_id)
                state["dropped"].add(f.host)
                return False
            hand.items.append((order, res))
            if not res.ok:
                state["failed"].add(task_id)
        return True

    def loop(f) -> bool:
        """그 워커로 집을 수 있는 만큼 돈다. 다른 작업이 먼저 잡았으면 False (`#1372`)."""
        more = True
        while more and not state["stop"] and state["taken"] < state["limit"]:
            try:
                hold = _WR.reserve(f, project=paths.name, work_id=work_id)
            except (_WR.issue_lock.IssueLockError, OSError) as e:
                with lock:
                    state["stop"] = state["broken"] = True
                    hand.note = f"[중요] 워커 예약 장부 오류로 파견을 멈췄다 — {e}"
                _log(hand.note)
                return True
            if hold is None:
                with lock:
                    state["workers"] -= 1
                    state["contended"].append(f.host)
                return False
            try:
                more = step(f, hold)
            finally:
                hold.finish()
        return True

    one = len(workers) == 1

    def run_pass(pool) -> None:
        if one or len(pool) == 1:
            for f in pool:
                if loop(f):
                    break
            return
        threads = [threading.Thread(target=loop, args=(f,), daemon=True) for f in pool]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    pool = workers + spare
    run_pass(pool)
    # `#1435` — 남은 워커로 한 바퀴 더 도는 경우 둘이다.
    #   ① 조각이 대기로 돌아왔다. 다른 워커는 이미 빈손으로 끝났을 수 있다. 돌려준 워커는 빠진다.
    #   ② 자리가 남았는데 큐에 묻지 못한 워커가 있다. 앞 워커가 묻는 동안 자리가 찼다고 보고 물러났고,
    #      앞 워커는 빈손이었다(그 조각을 5시간 못 집는 워커면 늘 그렇다). 바퀴마다 빈손이 늘어 끝난다.
    while not state["broken"]:
        if state["released"]:
            pool = again = [f for f in pool if f.host not in state["dropped"]]
            state.update(released=[], idle=set(), workers=1 if one else len(pool))
        elif not one and state["taken"] < state["limit"]:
            asked = state["idle"] | state["dropped"] | set(state["contended"])
            again = [f for f in pool if f.host not in asked]
        else:
            again = []
        if not again:
            break
        state["stop"] = False
        run_pass(again)
    if state["contended"] and not hand.items:
        hand.note = (f"[주의] {', '.join(state['contended'])} 를 다른 작업이 먼저 예약해 물러났다 — "
                     f"조각은 대기로 남고 따라잡기 타이머가 다시 파견한다")
    return hand


# [중요] **pull 회수 절(`#204` 2단계)은 걷었다** (2026-09-02). 판정 기준이 매니페스트 blob
#    sha 였고 그 문서가 없어졌으며, `#320` 이 상주를 걷은 뒤로는 **쓰는 주체가 없어 언제나
#    「결과 미도착」**이었다. 정본 ⑸ 는 워커가 커밋하므로 회수 자리가 `wcommit` 이다.


# ── CLI ──────────────────────────────────────────────────────────────────────────
#
#   python -m master.work.infer probe   [프로젝트]         누가 파견 가능한가 (큐 무접촉)
#   python -m master.work.infer run     [프로젝트] [N]     최대 N건 추론 (직렬)
#   python -m master.work.infer run-p   [프로젝트] [N]     [중요] 병렬 — 사람이 켠다
#   python -m master.work.infer spool   [프로젝트] [work]  스풀에 무엇이 있나
#
# [중요] 데몬으로 만들지 않는다(§5.5.4). 상주가 필요하면 systemd timer 로 `run` 을 부른다.

def _cli_spool(paths, work_id: str) -> int:
    d = spool_dir(paths, work_id)
    if not d.is_dir():
        print(f"스풀이 없다: {d}")
        return 0
    recs = sorted(d.glob(f"*{SPOOL_SUFFIX}"))
    print(f"스풀 {d} — {len(recs)}건")
    for p in recs:
        rec = json.loads(p.read_text(encoding="utf-8"))
        n = len(rec.get("files") or {})
        mark = "[완료]" if rec.get("status") == runner.DONE and n else "[중요]"
        print(f"  {mark} [{rec.get('order', 0)}] {rec.get('task_id')} · 파일 {n} · "
              f"기준 {(rec.get('base_commit') or '?')[:8]} · {rec.get('at', '')}"
              + (f" · {rec.get('reason')}" if rec.get("reason") else ""))
    return 0


def main(argv) -> int:
    from ..context_search.paths import resolve
    cmd = (argv[0] if argv else "probe").strip()
    project = argv[1] if len(argv) > 1 else ""
    paths = resolve(project)

    if cmd == "spool":
        return _cli_spool(paths, argv[2] if len(argv) > 2 else "")

    facts = [bundle.probe(h, u, p, d, r, dp) for h, u, p, d, r, dp in bundle.workshops(paths.name)]
    if cmd == "probe":
        free, reserved = _WR.split(facts, logf=lambda _m: None)      # `#1372` — 장부만 읽는다
        workers, rejected = _free_workers(free, clean=runner.cleanliness(paths.name))
        rejected = reserved + rejected
        print(f"프로젝트 {paths.name}")
        for f in facts:
            print("  " + f.summary)
        print(f"추론 가능: {', '.join(f.host for f in workers) or '[중요] 없다'}")
        for h, r in rejected:
            print(f"  제외 {h}: {r}")
        # [중요] `#318` 완료 조건 5 — **집히기를 기다리는 것을 보여 준다.** `reclaim` 이 되돌린
        #    태스크는 push 모델에서 **집을 주체가 없어** 마스터가 다시 밀어야 하고, 상주가
        #    철거된 지금(`#320`) 그 루프는 사람이 시작한다. 안 보이면 조용히 멈춘다.
        w = runner.waiting_summary(paths.name)
        if w["pending"] or w["stuck"]:
            print(f"\n대기: pending {w['pending']} · stuck {w['stuck']}"
                  + (f" · [주의] 회수된 것 {w['reclaimed']}건 — `infer run` 이 다시 민다"
                     if w["reclaimed"] else ""))
            for ln in w["lines"][:10]:
                print("  " + ln)
            if w["stuck"]:
                print("  [중요] `stuck` 은 재파견 대상이 아니다 — 회수 3회 초과로 큐가 손들었다. "
                      "사람이 볼 것")
        else:
            for ln in w["lines"]:
                print("  " + ln)
        return 0
    if cmd in ("run", "run-p"):
        n = int(argv[2]) if len(argv) > 2 else 4
        hand = run_many(paths, limit=n, facts=facts, parallel=(cmd == "run-p"))
        print(hand.summary())
        return 0
    print(__doc__.split("## ")[0])
    print("  probe | run | run-p | spool")
    return 2


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
