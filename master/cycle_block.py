"""분산 작업 전용 섹션 (`#1381`) — 부모 일감 본문에 사이클을 차례로 쌓는다.

공용 티켓 정보(`ticket_block`) 뒤에 둔 영역이고, 분산작업 브랜치와 사이클마다 상태 · 리비전 · 하위 일감과 그
태스크 브랜치 · 결과 · 사용자 의견 · 결정을 담는다. 웨이파인더 Root 의 지도 영역과 같은 방식이다.

[중요] 끝난 사이클과 지난 사이클은 고칠 수 없고, 섹션 밖의 글은 그대로 둔다. 섹션이 깨졌으면 쓰지 않는다.
예외는 하나다. 머지한 사이클은 「되돌림」이 될 수 있다(`revert`, `#1422`).
사이클 사이에 요청자가 올린 커밋도 여기 적는다(`push`, `#1498`). 분산작업 브랜치의 끝(`end_of`)은 그 커밋까지다.
[중요] 조각의 배정 · 재시도 상태는 여기 적지 않는다 — 그 기준은 큐다(리포트 421 7절).
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass, replace

from . import ticket_block as TB
from .ticket_block import TicketError

READY, RUNNING, MERGE_WAIT, DECISION_WAIT, DONE, CANCELLED, REVERTED = (
    "준비", "진행 중", "머지 대기", "결정 대기", "완료", "취소", "되돌림")
STATES = (READY, RUNNING, MERGE_WAIT, DECISION_WAIT, DONE, CANCELLED, REVERTED)
FINISHED = (DONE, CANCELLED, REVERTED)
HEAD = "## 분산 작업 사이클"
MAIN_FIELD, OLD_MAIN_FIELD = "분산작업 브랜치", "메인 작업 브랜치"      # 옛 이름으로 적힌 일감도 읽는다 (`#1422`)
REVERT_FIELD = "되돌린 커밋"         # 되돌린 적이 있을 때만 적는 줄
CLEAN_FIELD = "브랜치 정리"          # 원격 브랜치를 지운 뒤에만 적는 줄
FIELDS = ("상태", "시작 리비전", "끝 리비전", "결과", "사용자 의견", "결정")
PUSH_HEAD = "### 요청자 커밋"         # 요청자가 올린 커밋이 있을 때만 적는 표 (`#1498`)
PUSH_COLUMNS, KEPT = ("앞 사이클", "커밋", "상태", "내용", "사용자"), "들어 있음"
WORK_COLUMNS, OLD_WORK_COLUMNS = ("하위 일감", "태스크 브랜치", "결과"), ("하위 일감", "작업 브랜치", "결과")
_CYCLE_HEAD_RE = re.compile(r"### 사이클 (\d+)")
_LINE_RE = re.compile(r"- ([^:]+): (.*)")
_REV_RE = re.compile(r"[0-9a-f]{40}")
_EMPTY = "—"


@dataclass(frozen=True)
class Work:
    """하위 일감 하나와 그 태스크 브랜치."""

    issue: int
    branch: str
    result: str = ""


@dataclass(frozen=True)
class Cycle:
    no: int
    state: str = READY
    start_rev: str = ""
    end_rev: str = ""
    works: tuple[Work, ...] = ()
    result: str = ""
    opinion: str = ""
    decision: str = ""
    phase: str = ""             # 0단계면 `TB.PREFILL`. 보통 사이클은 비운다 (`#1396`)


@dataclass(frozen=True)
class Push:
    """사이클 사이에 요청자가 분산작업 브랜치에 올린 것 하나 (`#1498`)."""

    after: int                  # 올릴 때의 마지막 사이클
    commit: str                 # 올린 뒤 분산작업 브랜치의 끝
    what: str                   # 커밋과 파일의 요약
    said: str                   # 사용자가 확인했다고 한 말
    state: str = KEPT


@dataclass(frozen=True)
class Section:
    main_branch: str
    cycles: tuple[Cycle, ...] = ()
    reverted: str = ""          # 마지막으로 되돌린 커밋
    cleaned: str = ""           # 원격 브랜치를 지운 기록
    pushes: tuple[Push, ...] = ()


# ── 양식 ────────────────────────────────────────────────────────────────

def _check(s: Section) -> None:
    if not s.main_branch or not s.cycles:
        raise TicketError("분산작업 브랜치와 사이클 하나는 있어야 한다")
    if [c.no for c in s.cycles] != list(range(1, len(s.cycles) + 1)):
        raise TicketError("사이클 번호는 1부터 하나씩 는다")
    for c in s.cycles:
        at = f"사이클 {c.no}"
        if c.state not in STATES:
            raise TicketError(f"{at}: 모르는 상태 {c.state!r} (허용 {' · '.join(STATES)})")
        if c.phase not in TB.PHASES:
            raise TicketError(f"{at}: 모르는 {TB.PHASE_FIELD} {c.phase!r} (허용 {TB.PREFILL})")
        if c.state not in FINISHED and c.no != len(s.cycles):
            raise TicketError(f"{at}: 끝나지 않은 사이클 뒤에 다음 사이클이 있다")
        for name, rev in (("시작", c.start_rev), ("끝", c.end_rev)):
            if rev and not _REV_RE.fullmatch(rev):
                raise TicketError(f"{at}: {name} 리비전은 40자리 해시다: {rev!r}")
        if c.state not in (READY, CANCELLED) and not (c.start_rev and c.works):
            raise TicketError(f"{at}: 「{c.state}」에는 시작 리비전과 하위 일감이 있어야 한다")
        if c.state in (DONE, REVERTED) and not c.end_rev:
            raise TicketError(f"{at}: 「{c.state}」에는 끝 리비전이 있어야 한다")
        if any(type(w.issue) is not int or w.issue <= 0 or not w.branch for w in c.works):
            raise TicketError(f"{at}: 하위 일감에는 번호와 태스크 브랜치가 있어야 한다")
        if len({w.issue for w in c.works}) != len(c.works) or len({w.branch for w in c.works}) != len(c.works):
            raise TicketError(f"{at}: 하위 일감이나 태스크 브랜치가 겹친다")
    if s.reverted and not _REV_RE.fullmatch(s.reverted):
        raise TicketError(f"{REVERT_FIELD}은 40자리 해시다: {s.reverted!r}")
    if bool(s.reverted) != any(x.state == REVERTED for x in (*s.cycles, *s.pushes)):
        raise TicketError(f"「{REVERTED}」과 {REVERT_FIELD}은 함께 있어야 한다")
    _check_pushes(s)


def _check_pushes(s: Section) -> None:
    states = {c.no: c.state for c in s.cycles}
    for p in s.pushes:
        at = f"요청자 커밋 {p.commit[:8]}"
        if states.get(p.after) not in FINISHED:
            raise TicketError(f"{at}: 끝난 사이클 뒤에만 올린다 — 앞 사이클 {p.after}")
        if not _REV_RE.fullmatch(p.commit):
            raise TicketError(f"{at}: 커밋은 40자리 해시다")
        if p.state not in (KEPT, REVERTED):
            raise TicketError(f"{at}: 모르는 상태 {p.state!r} (허용 {KEPT} · {REVERTED})")
        if not p.what or not p.said:
            raise TicketError(f"{at}: 내용과 사용자의 말이 있어야 한다")
    if [p.after for p in s.pushes] != sorted(p.after for p in s.pushes) or len({p.commit for p in s.pushes}) != len(s.pushes):
        raise TicketError("요청자 커밋의 순서가 어긋나거나 겹친다")


def _normal(s: Section) -> Section:
    pushes = tuple(replace(p, what=TB._prose(p.what), said=TB._prose(p.said)) for p in s.pushes)
    return replace(s, cleaned=TB._prose(s.cleaned), pushes=pushes, cycles=tuple(
        replace(c, result=TB._prose(c.result), opinion=TB._prose(c.opinion), decision=TB._prose(c.decision),
                works=tuple(replace(w, result=TB._prose(w.result)) for w in c.works)) for c in s.cycles))


def _line(name: str, value: str) -> str:
    return f"- {name}: " + (value.replace("\n", "<br>") or _EMPTY)


def render(section: Section) -> str:
    """섹션 글(LF, 시작·끝 표지 포함). 다시 읽어 같은 값이 되지 않으면 `TicketError`."""
    s = _normal(section)
    _check(s)
    top = [_line(MAIN_FIELD, TB._span(s.main_branch))]
    top += [_line(REVERT_FIELD, TB._span(s.reverted))] if s.reverted else []
    top += [_line(CLEAN_FIELD, s.cleaned)] if s.cleaned else []
    parts = [TB.CYCLES_BEGIN, HEAD, "\n".join(top)]
    if s.pushes:
        parts += [PUSH_HEAD, TB._table(PUSH_COLUMNS, [(str(p.after), TB._span(p.commit), p.state, p.what, p.said)
                                                      for p in s.pushes])]
    for c in s.cycles:
        revs = [TB._span(r) if r else "" for r in (c.start_rev, c.end_rev)]
        phase = [_line(TB.PHASE_FIELD, c.phase)] if c.phase else []
        parts += [f"### 사이클 {c.no}",
                  "\n".join([*phase, *map(_line, FIELDS, (c.state, *revs, c.result, c.opinion, c.decision))]),
                  TB._table(WORK_COLUMNS, [(f"#{w.issue}", TB._span(w.branch), w.result or _EMPTY) for w in c.works])]
    text = "\n\n".join([*parts, TB.CYCLES_END])
    if read(text) != s:
        raise TicketError("쓴 섹션을 다시 읽으면 내용이 달라진다 — 표 기호나 줄바꿈 표시와 겹치는 글이 있다")
    return text


def _values(lines: list[str], names) -> list[str]:
    got = [m.groups() if (m := _LINE_RE.fullmatch(ln.rstrip())) else (ln.strip()[:80], "")
           for ln in lines if ln.strip()]
    if tuple(n for n, _ in got) != tuple(names):
        raise TicketError(f"사이클 섹션의 줄이 다르다 — 필요 {' · '.join(names)}, "
                          f"지금 {' · '.join(n for n, _ in got) or '없음'}")
    return ["" if v == _EMPTY else v.replace("<br>", "\n") for _, v in got]


def _cycle(no: str, lines: list[str]) -> Cycle:
    split = next((i for i, ln in enumerate(lines) if ln.lstrip().startswith("|")), len(lines))
    head, phase = lines[:split], ""
    first = next((i for i, ln in enumerate(head) if ln.strip()), None)
    if first is not None and head[first].startswith(f"- {TB.PHASE_FIELD}:"):
        phase = _values([head.pop(first)], (TB.PHASE_FIELD,))[0]
    state, start, end, *said = _values(head, FIELDS)
    works, table = [], lines[split:]
    old = bool(table) and tuple(TB._cells(table[0])) == OLD_WORK_COLUMNS
    for issue, branch, result in TB._rows(table, OLD_WORK_COLUMNS if old else WORK_COLUMNS, f"사이클 {no} 하위 일감"):
        if not re.fullmatch(r"#[1-9]\d*", issue):
            raise TicketError(f"사이클 {no}: 하위 일감 번호가 아니다: {issue!r}")
        works.append(Work(int(issue[1:]), TB._unspan(branch), "" if result == _EMPTY else result))
    return Cycle(int(no), state, TB._unspan(start), TB._unspan(end), tuple(works), *said, phase)


def _pushes(lines: list[str]) -> tuple[Push, ...]:
    out = []
    for after, commit, state, what, said in TB._rows(lines, PUSH_COLUMNS, "요청자 커밋"):
        if not re.fullmatch(r"[1-9]\d*", after):
            raise TicketError(f"요청자 커밋의 앞 사이클이 번호가 아니다: {after!r}")
        out.append(Push(int(after), TB._unspan(commit), what, said, state))
    return tuple(out)


def _top(lines: list[str]) -> tuple[str, str, str]:
    """사이클 앞의 줄들 → (분산작업 브랜치, 되돌린 커밋, 브랜치 정리)."""
    lines = [ln for ln in lines if ln.strip()]
    if lines and lines[0].startswith(f"- {OLD_MAIN_FIELD}:"):
        lines[0] = lines[0].replace(OLD_MAIN_FIELD, MAIN_FIELD, 1)
    names = [MAIN_FIELD, *(n for n in (REVERT_FIELD, CLEAN_FIELD) if any(ln.startswith(f"- {n}:") for ln in lines))]
    got = dict(zip(names, _values(lines, names)))
    return TB._unspan(got[MAIN_FIELD]), TB._unspan(got.get(REVERT_FIELD, "")), got.get(CLEAN_FIELD, "")


def read(body: str) -> Section | None:
    """본문의 섹션. 없으면 None, 깨졌으면 `TicketError`."""
    lines = TB._lf(body).split("\n")
    at = TB.cycles_at(lines)
    if at is None:
        return None
    inner = lines[at[0] + 1:at[1]]
    heads = [(i, m.group(1)) for i, ln in enumerate(inner) if (m := _CYCLE_HEAD_RE.fullmatch(ln.rstrip()))]
    top = [ln for ln in inner[:heads[0][0] if heads else len(inner)] if ln.strip()]
    if not top or top[0].rstrip() != HEAD:
        raise TicketError(f"사이클 섹션은 {HEAD!r} 로 시작한다")
    ends = [i for i, _ in heads[1:]] + [len(inner)]
    split = next((i for i, ln in enumerate(top) if ln.rstrip() == PUSH_HEAD), len(top))
    main, reverted, cleaned = _top(top[1:split])
    pushes = _pushes(top[split + 1:]) if split < len(top) else ()
    s = Section(main, tuple(_cycle(no, inner[i + 1:end]) for (i, no), end in zip(heads, ends)), reverted, cleaned, pushes)
    _check(s)
    return s


# ── 갱신 ────────────────────────────────────────────────────────────────

def add(section: Section, **fields) -> Section:
    """다음 사이클을 더한다. 마지막 사이클이 끝나지 않았으면 거절한다."""
    last = section.cycles[-1]
    if section.cleaned:
        raise TicketError("브랜치를 정리한 작업이다 — 다음 사이클을 열 수 없다")
    if last.state not in FINISHED:
        raise TicketError(f"사이클 {last.no} 이 「{last.state}」다 — 끝난 뒤에 다음 사이클을 연다")
    return replace(section, cycles=section.cycles + (Cycle(last.no + 1, **fields),))


def revise(section: Section, **fields) -> Section:
    """마지막 사이클을 고친다."""
    return replace(section, cycles=section.cycles[:-1] + (replace(section.cycles[-1], **fields),))


def between(section: Section) -> Cycle:
    """사이클 사이인가 → 마지막 사이클 (`#1498`). 사이클이 돌고 있거나 정리한 작업이면 `TicketError`."""
    last = section.cycles[-1]
    if section.cleaned:
        raise TicketError("브랜치를 정리한 작업이다 — 커밋을 올릴 수 없다")
    if last.state not in FINISHED:
        raise TicketError(f"사이클 {last.no} 이 「{last.state}」다 — 끝난 뒤에 커밋을 올린다")
    return last


def push(section: Section, commit: str, what: str, said: str) -> Section:
    """요청자가 올린 커밋을 적는다 (`#1498`). 올릴 때가 아니면 `TicketError`."""
    last = between(section)
    return replace(section, pushes=(*section.pushes, Push(last.no, commit, what, said)))


def end_of(section: Section, start: str) -> str:
    """분산작업 브랜치의 끝이어야 할 커밋. 머지하거나 올린 적이 없으면 작업의 시작 리비전 `start` 다."""
    last = next((c for c in reversed(section.cycles) if c.state in (DONE, REVERTED)), None)
    if section.pushes and section.pushes[-1].after >= (last.no if last else 0):     # 마지막 머지 뒤에 올린 것
        pushed = section.pushes[-1]
        return pushed.commit if pushed.state == KEPT else section.reverted
    if last is None:
        return start
    return last.end_rev if last.state == DONE else section.reverted


def pushed_after(section: Section, to: int) -> tuple[Push, ...]:
    """사이클 `to` 가 끝난 뒤에 올려 지금 들어 있는 요청자 커밋들."""
    return tuple(p for p in section.pushes if p.after >= to and p.state == KEPT)


def undone_by(section: Section, to: int) -> tuple[Cycle, ...]:
    """사이클 `to` 가 끝난 때로 돌아가면 되돌릴 사이클들. 0 은 첫 사이클 전이다. 할 수 없으면 `TicketError`.

    그 뒤에 요청자 커밋만 있으면 빈 값이다(`pushed_after`).
    """
    last = section.cycles[-1]
    if last.state not in FINISHED:
        raise TicketError(f"사이클 {last.no} 이 「{last.state}」다 — 끝난 뒤에 되돌린다")
    if section.cleaned:
        raise TicketError("브랜치를 정리한 작업이다 — 되돌릴 수 없다")
    if to and next((c.state for c in section.cycles if c.no == to), "") != DONE:
        merged = [str(c.no) for c in section.cycles if c.state == DONE]
        raise TicketError(f"사이클 {to} 로는 돌아갈 수 없다 — 머지돼 남아 있는 사이클: {', '.join(merged) or '없음'}")
    gone = tuple(c for c in section.cycles if c.no > to and c.state == DONE)
    if not gone and not pushed_after(section, to):
        raise TicketError("그 뒤에 머지돼 남아 있는 사이클도 요청자 커밋도 없다 — 되돌릴 것이 없다")
    return gone


def revert(section: Section, to: int, commit: str, why: str) -> Section:
    """사이클 `to` 뒤의 머지한 사이클과 요청자 커밋을 「되돌림」으로 바꾼다.

    `commit` 은 되돌린 커밋, `why` 는 되돌린 사이클의 「결정」에 더할 글이다.
    """
    gone, dropped = {c.no for c in undone_by(section, to)}, pushed_after(section, to)
    pushes = tuple(replace(p, state=REVERTED) if p in dropped else p for p in section.pushes)
    return replace(section, reverted=commit, pushes=pushes, cycles=tuple(
        replace(c, state=REVERTED, decision="\n".join(filter(None, (c.decision, why)))) if c.no in gone else c
        for c in section.cycles))


def _keeps_past(old: Section, new: Section) -> None:
    if old.main_branch != new.main_branch:
        raise TicketError("분산작업 브랜치는 바꾸지 않는다")
    if old.cleaned and new != old:
        raise TicketError("브랜치를 정리한 작업의 기록은 고치지 않는다")
    fixed = old.cycles if old.cycles[-1].state in FINISHED else old.cycles[:-1]
    now = new.cycles[:len(fixed)]
    if new.reverted != old.reverted:                # 되돌린 사이클은 상태와 결정만 달라진다
        now = tuple(replace(n, state=DONE, decision=o.decision) if (o.state, n.state) == (DONE, REVERTED) else n
                    for o, n in zip(fixed, now))
    if len(new.cycles) < len(old.cycles) or now != fixed:
        raise TicketError("끝난 사이클은 지우거나 고치지 않는다")
    kept, more = new.pushes[:len(old.pushes)], new.pushes[len(old.pushes):]
    if new.reverted != old.reverted:
        kept = tuple(replace(n, state=KEPT) if (o.state, n.state) == (KEPT, REVERTED) else n for o, n in zip(old.pushes, kept))
    if kept != old.pushes:
        raise TicketError("적은 요청자 커밋은 지우거나 고치지 않는다")
    if any(p.after != old.cycles[-1].no or p.state != KEPT for p in more):
        raise TicketError("요청자 커밋은 마지막 사이클 뒤에만 더한다")


def put(body: str, section: Section) -> str:
    """본문의 섹션을 바꾼다. 없으면 끝에 더한다. 섹션 밖의 글은 글자 그대로 둔다."""
    old, text = read(body), render(section)
    nl = "\r\n" if "\r\n" in body else "\n"
    block = text.replace("\n", nl)
    if old is None:
        return body.rstrip("\r\n") + nl * 2 + block + nl if body.strip() else block + nl
    _keeps_past(old, _normal(section))
    lines = body.split("\n")
    at = TB.cycles_at([ln.rstrip("\r") for ln in lines])
    if at is None:
        raise TicketError("줄바꿈이 섞여 섹션 자리를 정할 수 없다")
    end = "\r" if lines[at[1]].endswith("\r") else ""
    return "\n".join([*lines[:at[0]], block + end, *lines[at[1] + 1:]])


class ParentError(RuntimeError):
    """부모 일감에서 사이클을 읽을 수 없다. 사유는 사람이 읽는 문장이다."""


def load(rm, issue: int, work_id: str) -> tuple[TB.Parent, Section]:
    """부모 일감의 티켓 정보와 사이클 섹션. 읽지 못하거나 이 작업의 부모가 아니면 `ParentError`."""
    got = rm.get_issue(issue)
    if not isinstance(got, dict) or got.get("error"):
        raise ParentError(f"부모 일감 #{issue} 을 읽지 못했다 — {(got or {}).get('error')}")
    body = got.get("description") or ""
    parent, section = TB.parse(body), read(body)
    if not isinstance(parent, TB.Parent) or parent.key != work_id:
        raise ParentError(f"#{issue} 은 이 작업의 부모 티켓이 아니다")
    if section is None:
        raise ParentError(f"부모 일감 #{issue} 에 사이클 섹션이 없다")
    return parent, section


def _stderr(line: str) -> None:
    print(line, file=sys.stderr, flush=True)


def port(rm=None):
    """Redmine 에 읽고 쓰는 쪽. 주지 않으면 이 저장소의 것이다."""
    if rm is None:
        try:
            from . import redmine as rm
        except ImportError as e:                          # 요청자 기계에는 키가 없다. 부르는 쪽이 넣는다
            raise TicketError("이 기계에는 Redmine 연결이 없다") from e
    return rm


def save(issue_id: int, change, *, rm=None, logf=None) -> dict:
    """부모 일감의 섹션을 읽어 `change(지금 섹션 | None)` 의 결과로 바꾼다 → `{ok, section, changed, why}`.

    같은 내용이면 쓰지 않는다. 쓴 뒤 다시 읽어 확인한다.
    """
    log = logf or _stderr
    rm = port(rm)

    def stop(why: str) -> dict:
        log(f"[cycles] 중단 #{issue_id} — {why}")
        return {"ok": False, "section": None, "changed": False, "why": why}

    def body() -> tuple[str, str]:
        got = rm.get_issue(issue_id)
        if not isinstance(got, dict) or got.get("error"):
            return "", str((got or {}).get("error") or "응답 형식이 아니다")
        return got.get("description") or "", ""

    before, why = body()
    if why:
        return stop(f"일감을 읽지 못했다 — {why}")
    try:
        old = read(before)
        want = _normal(change(old))
        if want == old:
            return {"ok": True, "section": old, "changed": False, "why": ""}
        after = put(before, want)
    except TicketError as e:
        return stop(str(e))
    out = str(rm.update_issue(issue_id, description=after))
    if out.startswith("[주의]"):
        return stop(f"쓰지 못했다 — {out}")
    now, why = body()
    if why or TB._lf(now).strip() != TB._lf(after).strip():
        return stop(f"쓴 뒤 다시 읽은 본문이 다르다{' — ' + why if why else ''}")
    last = want.cycles[-1]
    log(f"[cycles] #{issue_id} 사이클 {last.no} 「{last.state}」 · 하위 {len(last.works)}건")
    return {"ok": True, "section": want, "changed": True, "why": ""}
