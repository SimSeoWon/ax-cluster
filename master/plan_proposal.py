"""플랜 확정 — **제안 → 동의 → 등록** (`#963` T2).

사용자 결정(2026-11-15, #963 스펙 영역): 플랜 작성 한 자리에서 처리하던 것을 스펙 확정(#960)과 **플랜 확정**
두 단계로 나눈다. 플랜 확정은 세 칸이다.

    제안   propose(issue, tasks, checklist, why, autonomy)  → 표지 노트 [ax:plan-proposal v=1]
    동의   사용자가 표를 보고 동의하거나 고친다 — 고치면 다시 propose, **최신 제안이 기준**
    등록   plan_tools.set_plan(…, user_answer=…)            → 최신 제안과 같은 목록일 때만

- 제안 노트에는 사람이 읽는 표와, 대조에 쓰는 JSON 이 함께 실린다. 진행 상태는 노트에서만 복원한다.
- 제안은 **태스크 목록 + 개발 완료 체크리스트 + 자율성 값**(기본 0.5 · `#948` 이 세밀도를 정한다)이다.
- [중요] 제안 흐름에 들어온 일감(제안 노트가 하나라도 있거나 새 플랜)은 `set_plan` 이 제안과 대조한다. 제안 노트가
  하나도 없는 **옛 플랜 편집은 지금처럼** 동작한다(비범위: 소급).
- 플랜을 만드는 중에 모호하거나 정보가 없으면 사용자에게 묻는다 — 이 모듈이 그것을 대신하지 않는다.
"""
from __future__ import annotations

import json
import re

from master import distribute_ask, interview_ledger
from master import plan_block as PB
from master import spec_block as SB

VERSION = 1
MARK = f"[ax:plan-proposal v={VERSION}]"
MARK_RE = re.compile(r"^\[ax:plan-proposal v=(\d+)\]")
JSON_RE = re.compile(r"```json\s*\n(.*?)\n```", re.S)


# `#1107`·`#1111` — 코드베이스가 망가진 것으로 의심되는 파일을 고칠 때 사용자가 고르는 전략과, `how` 에 적을 것(#1098 보고서).
FIRST = "선행 구조 개선"
STRATEGIES = {
    "기존 구조 유지": "최소 수정 범위와 회귀 검사",
    "국소 개선": "고칠 범위 · 유지할 동작 · 따라 쓰지 않을 문제 패턴",
    FIRST: "영향받는 호출자 · 동작 보존 확인(tasks 에 구조 개선 태스크 ID)",
}
STRATEGY_ID = "C0"                  # 체크리스트의 전략 항목 — 서버가 쓴다

# `#1056` — 스펙 「열린 결정」에서 플랜·구현으로 미룬 줄(D1..Dn)의 처리. 새 플랜 등록은 줄마다 지정이 있어야 한다.
DECIDE_HOW = {"plan": "이 플랜에서 정함(answer = 사용자 답)", "task": "태스크에서 묻고 정함(task = T<n>)"}


def _diag_findings(diag, own=frozenset()) -> tuple[dict, list]:
    """`#1167` — 진단 응답을 검증한 뒤 `(suspected, asks)` 를 **한 번에** 만든다.

    `#1283` — `own`(이 일감에 연결된 H 번호)은 이 일감이 고칠 대상이라 전략 질문에서 뺀다. 진단 표시에는
    `own: true` 와 안내 `note` 로 남긴다.

    오입력(사전 아닌 항목 · 문자열 아닌 say/unit · 문자열/None 아닌 note · 같은 (파일, 단위) 중복)은 모호한 상태다 —
    부분 상태를 남긴 채 제안하지 않고 `ProposalError` 로 멈춘다(쓰기 0). 사유에 파일·단위·칸을 싣는다.
    """
    def bad(where: str, why: str):
        raise ProposalError(f"건강도 진단 입력 불일치 — {where}: {why}. 플랜 제안을 멈췄다(쓰지 않았다) — "
                            f"건강도 기록을 확인한 뒤 다시 제안한다 (#1167)")
    if diag is None:
        return {}, []
    if not isinstance(diag, dict) or not isinstance(diag.get("files", []), list):
        bad("진단 응답", "files 가 목록이 아니다")
    suspected, asks, seen = {}, [], set()
    own = frozenset(x for x in own if isinstance(x, str) and x.strip())   # #1306 K — 빈 값·비문자열은 버린다
    for x in diag.get("files", []):
        if not isinstance(x, dict) or not isinstance(x.get("path"), str) or not isinstance(x.get("findings"), list):
            bad("진단 응답", "파일 항목에 path(문자열)·findings(목록)가 없다")
        for f in x["findings"]:
            if not isinstance(f, dict):
                bad(x["path"], "진단 항목이 사전이 아니다")
            unit = f.get("unit")
            where = f"{x['path']} {unit if isinstance(unit, str) else ''}".strip()
            if not isinstance(unit, str):
                bad(where, "unit 칸이 문자열이 아니다")
            if not isinstance(f.get("say"), str) or not f["say"].strip():
                bad(where, "say 칸이 비었거나 문자열이 아니다")
            if f.get("note") is not None and not isinstance(f["note"], str):
                bad(where, f"note 칸이 문자열이 아니다({type(f['note']).__name__})")
            label = f.get("label")
            if label is not None and not isinstance(label, str):
                bad(where, f"label 칸이 문자열이 아니다({type(label).__name__})")   # #1306 K
            if where in seen:                              # #1306 J — own 항목도 중복 판정에 넣는다
                bad(where, "같은 파일·단위 진단이 중복됐다")
            seen.add(where)
            if isinstance(label, str) and label.strip() and label in own:
                f["own"] = True
                f["note"] = "이 일감이 고치는 H — 전략 질문 대상이 아니다 (#1283)"
                continue
            suspected[where] = f["say"]
            # `#1132` — 묻는 글에만 표지(확정: 모방 금지 · 의심: 예측)를 잇는다. 전략 비교 키(suspected)는 say 그대로.
            asks.append(" — ".join(filter(None, (f["say"], f.get("note")))))
    return suspected, asks


class ProposalError(PB.PlanError):
    """제안·대조 규칙 거절 — `PlanError` 계열이라 기존 표면이 같은 모양(plan_refused)으로 돌려준다."""


def _deps_of(raw) -> list[str]:
    if isinstance(raw, str):
        return [d.strip() for d in re.split(r"[·,]", raw) if d.strip() and d.strip() != PB.NO_DEPS]
    return [str(d).strip() for d in (raw or []) if str(d).strip()]


def _steps_of(raw) -> list[int]:
    if isinstance(raw, str):
        return sorted({int(x) for x in re.split(r"[·,]", raw) if x.strip().isdigit()})
    return sorted({int(x) for x in (raw or [])})


def normalize_tasks(tasks) -> list[dict]:
    """대조용 태스크 목록 — 상태·근거는 받지 않는다(set_plan 과 같은 규칙)."""
    if not isinstance(tasks, list) or not tasks:
        raise ProposalError("tasks 가 비었다")
    out = []
    for raw in tasks:
        if not isinstance(raw, dict):
            raise ProposalError(f"태스크 항목이 객체가 아니다: {raw!r}")
        banned = [k for k in ("state", "evidence") if k in raw]
        if banned:
            raise ProposalError(f"{raw.get('id', '?')}: {', '.join(banned)} 는 제안에 넣지 않는다 — 상태는 전이 도구로만")
        tid, goal = str(raw.get("id") or "").strip(), str(raw.get("goal") or "").strip()
        if not tid or not goal:
            raise ProposalError(f"id·goal 은 필수다: {raw!r}")
        out.append({"id": tid, "goal": goal, "target": str(raw.get("target") or "").strip(),
                    "deps": _deps_of(raw.get("deps")), "check": str(raw.get("check") or "").strip(),
                    "steps": _steps_of(raw.get("steps"))})
    return out


def normalize_checklist(items) -> list[dict]:
    """체크리스트 — 문자열 목록이거나 {id?, item} 목록. ID 가 없으면 C1… 순서로 붙인다."""
    out = []
    for i, raw in enumerate(items or [], 1):
        if isinstance(raw, str):
            cid, item = f"C{i}", raw.strip()
        elif isinstance(raw, dict):
            cid, item = str(raw.get("id") or "").strip() or f"C{i}", str(raw.get("item") or "").strip()   # #970 D10
        else:
            raise ProposalError(f"체크리스트 항목이 문자열·객체가 아니다: {raw!r}")
        if not item:
            raise ProposalError(f"{cid}: 체크리스트 항목이 비었다")
        out.append({"id": cid, "item": item})
    return out


def normalize_strategy(raw, tasks: list[dict]) -> dict:
    """사용자가 고른 전략. 선행 구조 개선은 나머지 태스크가 모두 구조 개선 태스크 뒤에 와야 한다."""
    if not isinstance(raw, dict):
        raise ProposalError(f"strategy 는 객체다(choice·why·how): {raw!r}")
    out = {k: " ".join(str(raw.get(k) or "").split()) for k in ("choice", "why", "how")}
    if out["choice"] not in STRATEGIES:
        raise ProposalError(f"모르는 전략 {out['choice']!r} (허용 {' · '.join(STRATEGIES)})")
    if not out["why"] or not out["how"]:
        raise ProposalError(f"전략 「{out['choice']}」에는 why(고른 이유)와 how({STRATEGIES[out['choice']]})가 필요하다")
    if out["choice"] != FIRST:
        return out
    first, deps = set(_deps_of(raw.get("tasks"))), {t["id"]: set(t["deps"]) for t in tasks}
    if not first or not first < deps.keys():
        raise ProposalError(f"{FIRST}: strategy.tasks 에 구조 개선 태스크 ID 를 적고, 원래 작업 태스크를 따로 둔다")
    unknown = sorted(set().union(*deps.values()) - deps.keys())
    if unknown:                                              # R624-1 — KeyError 대신 거절
        raise ProposalError(f"{FIRST}: tasks 에 없는 선행 ID {', '.join(unknown)}")
    for tid in deps:
        seen, todo = set(), [tid]
        while todo:
            new = deps[todo.pop()] - seen
            seen |= new
            todo += new
        if (tid in first and seen - first) or (tid not in first and not first <= seen):
            raise ProposalError(f"{FIRST}: {tid} 의 선행이 맞지 않다 — 원래 작업은 구조 개선 태스크"
                                f"({', '.join(sorted(first))}) 뒤에 온다")
    return {**out, "tasks": sorted(first)}


def deferred(body: str, *, strict: bool = True) -> list[str]:
    """본문 스펙 영역에서 플랜·구현으로 미룬 열린 결정 줄(`#1056`). 영역이 없으면 빈 목록.

    `#1306` — 스펙 태그가 깨졌으면 새 플랜 경로(`strict`)는 `ProposalError` 로 거절하고, 이미 플랜이 있는
    일감의 재제안·자율성 변경(소급 없음)은 빈 목록으로 진행한다.
    """
    try:
        return SB.deferred_decisions(SB.parse(body or "") or "")
    except SB.SpecError as e:
        if strict:
            raise ProposalError(f"스펙 영역이 깨졌다 — {e}") from e
        return []


def normalize_open_decisions(raw, lines: list[str], tasks: list[dict]) -> list[dict]:
    """미룬 줄 처리 지정을 검증한다 — 빠진 줄은 여기서 막지 않는다(`missing_decisions` 가 센다)."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ProposalError(f"open_decisions 는 목록이다([{{id, how, answer|task}}]): {raw!r}")
    ids, task_ids, out = {f"D{i}" for i in range(1, len(lines) + 1)}, {t["id"] for t in tasks}, {}
    for item in raw:
        if not isinstance(item, dict):
            raise ProposalError(f"open_decisions 항목은 객체다(id·how·answer|task): {item!r}")
        did = str(item.get("id") or "").strip().upper()
        how = str(item.get("how") or "").strip()
        if did not in ids:
            raise ProposalError(f"모르는 미룬 결정 {did or '(빈 id)'} — 이 스펙의 미룬 줄은 "
                                f"{', '.join(sorted(ids, key=lambda x: int(x[1:]))) or '없음'}")
        if did in out:
            raise ProposalError(f"미룬 결정 {did} 가 두 번 지정됐다")
        if how not in DECIDE_HOW:
            raise ProposalError(f"{did}: how 는 {' · '.join(f'{k}({v})' for k, v in DECIDE_HOW.items())}")
        if how == "plan":
            answer = " ".join(str(item.get("answer") or "").split())
            if not answer:
                raise ProposalError(f"{did}: how=plan 이면 answer(사용자가 정한 답)가 필요하다")
            out[did] = {"id": did, "how": how, "answer": answer}
        else:
            task = str(item.get("task") or "").strip().upper()
            if task not in task_ids:
                raise ProposalError(f"{did}: how=task 의 task {task or '(빈 값)'} 가 제안 태스크에 없다")
            out[did] = {"id": did, "how": how, "task": task}
    return [out[k] for k in sorted(out, key=lambda x: int(x[1:]))]


def missing_decisions(prop: dict) -> list[str]:
    """제안의 미룬 줄 중 처리 지정이 없는 것의 ID."""
    done = {d["id"] for d in prop.get("open_decisions") or []}
    return [f"D{i}" for i in range(1, len(prop.get("deferred") or []) + 1) if f"D{i}" not in done]


def _proposal(tasks: list[dict], checklist: list[dict], autonomy: float, *, strategy=None, suspected=(),
              prev: dict | None = None, lines=(), open_decisions=None) -> dict:
    """제안 객체. 새 의심이 없으면 직전 제안의 전략을 이어받고, 전략은 체크리스트 항목으로도 싣는다.

    `#1056` — 미룬 줄(`lines`)이 직전 제안과 같으면 `open_decisions` 를 비워도 직전 지정을 이어받는다(태스크가
    빠진 지정은 버린다 — 다시 지정할 대상이 된다).
    """
    prev = prev or {}
    lines = list(lines)
    if lines:
        if open_decisions is None and prev.get("deferred") == lines:
            ids = {t["id"] for t in tasks}
            open_decisions = [d for d in prev.get("open_decisions") or []
                              if isinstance(d, dict) and (d.get("how") != "task" or d.get("task") in ids)]
    if strategy is None and set(suspected) <= set(prev.get("suspected") or []):
        strategy = prev.get("strategy")
    prop = {"tasks": tasks, "checklist": [c for c in checklist if c["id"] != STRATEGY_ID], "autonomy": autonomy}
    if lines:
        prop["deferred"] = lines
        prop["open_decisions"] = normalize_open_decisions(open_decisions, lines, tasks)
    elif open_decisions is not None:                   # 미룬 줄이 없는데 지정을 실었다 — 오입력은 알린다(#1306 C)
        normalize_open_decisions(open_decisions, [], tasks)
    if suspected:
        prop["suspected"] = list(suspected)
    if strategy is not None:
        prop["strategy"] = s = normalize_strategy(strategy, tasks)
        prop["checklist"].insert(0, {"id": STRATEGY_ID, "item": f"전략 「{s['choice']}」 준수 — {s['how']} "
                                                               f"(이유: {s['why']})"})
    return prop


def to_tasks(norm: list[dict], old: dict) -> list[PB.IssuePlanTask]:
    """정규화 목록 → Task. 이미 있던 태스크는 상태·근거를 지킨다."""
    from master import plan_state as PS
    return [PB.IssuePlanTask(t["id"], old[t["id"]].state if t["id"] in old else PS.WAITING, t["goal"], t["target"],
                    list(t["deps"]), t["check"], old[t["id"]].evidence if t["id"] in old else "", list(t["steps"]))
            for t in norm]


def to_checklist(norm: list[dict], old: list[PB.IssuePlanCheck]) -> list[PB.IssuePlanCheck]:
    prev = {c.id: c for c in old}
    return [PB.IssuePlanCheck(c["id"], prev[c["id"]].state if c["id"] in prev else "미확인", c["item"],
                     prev[c["id"]].evidence if c["id"] in prev else "") for c in norm]


def _draft(body: str, tasks: list[dict], checklist: list[dict], autonomy: float) -> str:
    """제안이 실제 플랜 형식으로 성립하는지 — 선행·ID 규칙은 plan_block 이 판정한다."""
    current = PB.parse(body)
    old = {t.id: t for t in (current.tasks if current else [])}
    new = to_tasks(tasks, old)
    cl = to_checklist(checklist, current.checklist if current else [])
    out = PB.replace(body, new, checklist=cl, autonomy=autonomy) if current else \
        PB.append(body, new, checklist=cl, autonomy=autonomy)
    PB.parse(out)
    return out


def render_note(prop: dict, why: str, *, gated: bool = True) -> str:
    rows = ["| ID | 목표 | 대상 | 선행 | 검증 |", "|---|---|---|---|---|"]
    for t in prop["tasks"]:
        rows.append(f"| {t['id']} | {t['goal']} | {t['target']} | {'·'.join(t['deps']) or PB.NO_DEPS} | {t['check']} |")
    checks = [f"- {c['id']} {c['item']}" for c in prop["checklist"]] or ["- (없음)"]
    data = json.dumps(prop, ensure_ascii=False, indent=1)
    return (f"{MARK}\n플랜 제안 — 태스크 {len(prop['tasks'])} · 체크리스트 {len(prop['checklist'])} · "
            f"자율성 {prop['autonomy']:g}\n\n사유: {why.strip()}\n\n" + "\n".join(rows)
            + "\n\n개발 완료 체크리스트\n\n" + "\n".join(checks) + _decisions_text(prop, gated)
            + f"\n\n```json\n{data}\n```")


def _decisions_text(prop: dict, gated: bool = True) -> str:
    """제안 노트의 「미룬 결정 처리」 절(`#1056`). 미룬 줄이 없으면 빈 글.

    `#1306` — 「(등록 거절 대상)」 은 새 플랜(`gated`)에만 붙인다. 기존 플랜은 소급하지 않는다.
    """
    lines = prop.get("deferred") or []
    if not lines:
        return ""
    got = {d["id"]: d for d in prop.get("open_decisions") or []}
    rows = []
    for i, text in enumerate(lines, 1):
        d = got.get(f"D{i}")
        how = (("처리 미지정(등록 거절 대상)" if gated else "처리 미지정") if d is None else
               f"이 플랜에서 정함 — {d['answer']}" if d["how"] == "plan" else f"{d['task']} 에서 묻고 정함")
        rows.append(f"- D{i} {text} → {how}")
    return "\n\n미룬 결정 처리 (#1056)\n\n" + "\n".join(rows)


def proposals(journals) -> list[dict]:
    """노트(시간순) 속 제안들. 표지는 있는데 JSON 이 깨진 것은 `broken` 으로 싣는다."""
    out = []
    for j in journals or []:
        text = ((j.get("notes") if isinstance(j, dict) else str(j)) or "").replace("\r\n", "\n")
        if not MARK_RE.match(text):
            continue
        m = JSON_RE.search(text)
        try:
            data = json.loads(m.group(1)) if m else None
        except json.JSONDecodeError:
            data = None
        # `#969` ③ — 객체여도 필수 키가 빠지면 깨진 제안이다(종전: 대조 자리에서 KeyError)
        ok = isinstance(data, dict) and isinstance(data.get("tasks"), list) \
            and isinstance(data.get("checklist"), list) and "autonomy" in data
        out.append(data if ok else {"broken": True})
    return out


def latest(journals) -> dict | None:
    got = proposals(journals)
    return got[-1] if got else None


def _default_getter(issue_id):
    from master import redmine
    return redmine.get_issue(issue_id)


def _default_noter(issue_id, notes: str) -> str:
    from master import redmine
    return redmine.update_issue(issue_id, notes=notes)


def _read(issue_id, getter) -> dict:
    got = getter(issue_id)
    if not isinstance(got, dict) or got.get("error"):
        reason = got.get("error") if isinstance(got, dict) else "응답 형식이 아니다"
        raise PB.PlanError(f"#{issue_id} 를 읽지 못했다 — {reason}")
    return got


def _default_linked(project: str, issue_id: int) -> list[str]:
    """`#1283` — 이 일감에 연결된 확정 H 번호(`#1281` marks.issue). 읽기 실패는 예외다."""
    from master import health_marks
    from master.context_search.paths import resolve_mounted_only
    got = health_marks.linked_for_issue(resolve_mounted_only(project), int(issue_id))
    if not got["ok"]:
        raise RuntimeError(got["reason"])
    return [x["id"] for x in got["items"]]


def _default_diagnose(project: str, targets: list[str]) -> dict | None:
    from master import health_warnings
    from master.context_search.paths import resolve_mounted_only
    return health_warnings.preflight(resolve_mounted_only(project), targets)


def propose(issue_id, tasks, checklist, why: str, *, autonomy=None, getter=None, noter=None,
            project: str = "", diagnose=None, strategy: dict | None = None, open_decisions=None,
            linked=None, prompt_id: str = "") -> dict:
    """플랜 제안을 노트로 남긴다. `autonomy` 를 비우면 지금 플랜 값(없으면 0.5).

    `#1106` — 태스크 대상 파일의 기존 건강도 진단을 응답 `diagnostics` 에 싣는다(`ask` 가 있으면 사용자에게
    검사할지 묻는다). 물을 것이 없으면 키가 없다. 조회 실패는 제안을 막지 않고 `diagnostics.error` 로 보인다.
    `#1107`·`#1111` — 대상에 코드베이스 의심 기록이 있으면 사용자가 고른 `strategy`(choice·why·how, 선행 개선은 tasks)가 있어야
    등록된다. 없으면 제안은 남고 `diagnostics.strategy_ask` 로 묻는다.
    `project` 를 비우면 마운트된 프로젝트. 대역 호출(getter·noter 주입)은 `diagnose` 를 줄 때만 조회한다.
    `#1056` — 스펙 「열린 결정」에 플랜·구현으로 미룬 줄(D1..Dn)이 있으면 새 플랜은 줄마다 처리 지정
    `open_decisions=[{id, how: plan, answer} | {id, how: task, task}]` 이 있어야 등록된다. 빠지면 제안은 남고
    응답 `open_decisions_ask` 로 묻는다. 이미 플랜이 있는 일감의 재제안은 지정을 기록만 한다(소급 없음).
    `#1283` — `linked(project, issue_id)`(기본 `_default_linked`)가 돌려준 H 는 이 일감이 고칠 대상이라 전략 질문에서
    뺀다. 읽기 실패면 빼지 않고 지금처럼 묻는다(`diagnostics.linked_error`). 대역 호출은 `linked` 를 줄 때만 읽는다.
    `#1474` — 작업할 클래스가 둘 이상이면 응답 `distribute_ask` 가 플랜에 동의받은 뒤 물을 것을 싣는다.
    `#1479` — `prompt_id` 를 주면 그 창에 물을 것을 줬다고 적는다. 그 뒤에 한 말이 시작할 때 쓸 답이다.
    """
    if diagnose is None and getter is None and noter is None:
        diagnose = _default_diagnose
        linked = linked or _default_linked
    getter, noter = getter or _default_getter, noter or _default_noter
    if not (why or "").strip():
        raise ProposalError("why 가 비었다 — 무엇을 근거로 이 표를 제안하는지 노트로 남긴다")
    norm = normalize_tasks(tasks)
    cl = normalize_checklist(checklist)
    got = _read(issue_id, getter)
    body = got.get("description") or ""
    current = PB.parse(body)
    if current is None:
        try:
            has_spec = SB.exists(body)
        except SB.SpecError as e:
            raise ProposalError(f"스펙 영역이 깨졌다 — {e}") from e
        if not has_spec:
            raise ProposalError("스펙 영역이 없다 — 착수 전 인터뷰를 마친 뒤 플랜을 제안한다 (#960)")
    value = PB.autonomy_value(autonomy) if autonomy is not None else (current.autonomy if current else
                                                                      PB.DEFAULT_AUTONOMY)
    diag, suspected, asks = None, {}, []
    if diagnose is not None:
        try:
            diag = diagnose(project, [t["target"] for t in norm])
        except Exception as e:                           # noqa: BLE001 — 조회 실패로 제안을 막지 않는다
            diag = {"error": f"건강도 진단을 조회하지 못했다 — {type(e).__name__}: {e}"}
        else:
            own, why_not = frozenset(), ""
            if linked is not None and diag:
                try:
                    own = frozenset(linked(project, issue_id))
                except Exception as e:                   # noqa: BLE001 — 빼지 않고 지금처럼 묻는다
                    why_not = f"연결 H 를 읽지 못해 전략 질문에서 빼지 않았다 — {type(e).__name__}: {e}"
            suspected, asks = _diag_findings(diag, own)  # `#1167` — 오입력은 여기서 멈춘다(쓰기 0)
            if why_not:
                diag["linked_error"] = why_not
    lines = deferred(body, strict=current is None)
    prop = _proposal(norm, cl, value, strategy=strategy, suspected=suspected, prev=latest(got.get("journals")),
                     lines=lines, open_decisions=open_decisions)
    cl = prop["checklist"]
    _draft(body, norm, cl, value)                     # 형식·선행 규칙을 지금 판정한다
    gap = missing_decisions(prop) if lines else []          # #1306 B — 재제안도 실제 수를 센다
    if suspected and "strategy" not in prop:
        diag["strategy_ask"] = " · ".join(asks) + " — 어떻게 진행할까요? " + " / ".join(STRATEGIES)
    out = str(noter(issue_id, render_note(prop, why, gated=current is None)))
    if out.startswith("[주의]"):
        raise PB.PlanError(out)
    res = {"ok": True, "issue_id": issue_id, "tasks": [t["id"] for t in norm],
           "checklist": [c["id"] for c in cl], "autonomy": value, "next": "동의를 받아 plan_set(user_answer=…)",
           "log": [f"[plan_proposal] #{issue_id} 제안 — 태스크 {len(norm)} · 체크리스트 {len(cl)} · 자율성 {value:g}"]}
    need = distribute_ask.ask(t["target"] for t in norm)     # #1474 — 클래스가 둘 이상이면 분산 작업을 묻는다
    if need:
        res["distribute_ask"] = need
        if prompt_id:
            why_not = distribute_ask.shown(interview_ledger.default_root(project), issue_id, need, prompt_id)
            res["log"] += [f"[plan_proposal] #{issue_id} 분산을 물었다고 적지 못했다 — {why_not}"] if why_not else []
    if diagnose is not None:
        if diag:
            res["diagnostics"] = diag
        res["log"].append(f"[plan_proposal] #{issue_id} 건강도 진단 — "
                          + ((diag.get("error") or diag["summary"]) if diag else "대상 없음"))
    if suspected or "strategy" in prop:
        res["log"].append(f"[plan_proposal] #{issue_id} 전략 — 의심 {len(suspected)}건 · "
                          + (prop["strategy"]["choice"] if "strategy" in prop else "미선택(등록 거절 대상)"))
    if lines:
        if gap and current is None:
            res["open_decisions_ask"] = {
                "items": [{"id": d, "line": lines[int(d[1:]) - 1]} for d in gap],
                "say": f"스펙 열린 결정에 플랜·구현으로 미룬 줄 {len(gap)}건 — 줄마다 이 플랜에서 정할지(답) "
                       f"어느 태스크에서 묻고 정할지 사용자에게 묻고 open_decisions 로 실어 다시 제안한다",
                "how": DECIDE_HOW}
        res["log"].append(f"[plan_proposal] #{issue_id} 미룬 결정 — {len(lines)}건 · 지정 "
                          f"{len(prop['open_decisions'])} · 미지정 {len(gap)}"
                          + (" (등록 거절 대상)" if gap and current is None else "")
                          + (" · 기존 플랜 재제안 — 기록만" if current is not None else ""))
    return res


def gate(journals, body: str, tasks, user_answer: str) -> dict | None:
    """`set_plan` 이 부른다. 제안 흐름이면 대조 뒤 등록할 제안을, 옛 플랜 편집이면 None.

    제안 흐름 = 새 플랜이거나 제안 노트가 하나라도 있는 일감.
    """
    current = PB.parse(body)
    props = proposals(journals)
    if current is not None and not props:
        return None                                    # 옛 플랜 편집 — 지금처럼(비범위: 소급)
    if not props:
        raise ProposalError("플랜 제안이 없다 — 표를 보이고 plan_propose 로 제안을 남긴 뒤 동의를 받아 등록한다 (#963)")
    prop = props[-1]
    if prop.get("broken"):
        raise ProposalError("최신 플랜 제안 노트의 JSON 이 깨졌다 — 다시 제안한다")
    if prop.get("suspected") and not prop.get("strategy"):
        raise ProposalError(f"코드베이스 의심 기록이 있는데 전략이 없다({', '.join(prop['suspected'])}) — 사용자에게 "
                            f"{' · '.join(STRATEGIES)} 중 무엇으로 할지 묻고 strategy 를 실어 다시 제안한다 (#1107)")
    if current is None:                                # #1056 — 새 플랜만(이미 플랜이 있는 일감은 소급 없음)
        lines = deferred(body)
        if lines and prop.get("deferred") != lines:
            raise ProposalError("스펙 열린 결정의 미룬 줄이 최신 제안과 다르다 — 다시 제안해 D1..Dn 처리를 지정한다 (#1056)")
        gap = missing_decisions(prop) if lines else []
        if gap:
            raise ProposalError(f"처리 지정 없는 미룬 결정 {len(gap)}건({', '.join(gap)}) — 스펙 열린 결정에서 플랜·구현으로 "
                                f"미룬 줄마다 이 플랜에서 정할지 어느 태스크에서 정할지 사용자에게 묻고 open_decisions 를 "
                                f"실어 다시 제안한다 (#1056)")
    if not (user_answer or "").strip():
        raise ProposalError("사용자 답이 비었다 — 최신 제안에 대한 사용자 동의를 user_answer 로 싣는다")
    norm = normalize_tasks(tasks)
    if norm != prop["tasks"]:
        want, got_ids = [t["id"] for t in prop["tasks"]], [t["id"] for t in norm]
        diff = next((t["id"] for t, p in zip(norm, prop["tasks"]) if t != p), None)
        raise ProposalError(f"최신 제안과 다른 목록이다 — 제안 {want} · 받은 것 {got_ids}"
                            + (f" · 처음 다른 태스크 {diff}" if diff else "") + " — 바꾸려면 다시 제안한다")
    return prop


# ── 자율성 변경과 재플랜 (`#963` T5) ─────────────────────────────────────────────────────────────

AUTONOMY_MARK = f"[ax:plan-autonomy v={VERSION}]"


def _task_dict(t: PB.IssuePlanTask) -> dict:
    return {"id": t.id, "goal": t.goal, "target": t.target, "deps": list(t.deps), "check": t.check,
            "steps": list(t.steps)}


def change_autonomy(issue_id, value, why: str, *, tasks=None, getter=None, noter=None) -> dict:
    """자율성 값을 바꾸고 **대기 태스크만** 다시 짠 플랜 제안을 남긴다 — 등록은 동의 뒤 `set_plan`.

    `tasks` 는 세션이 사용자와 다시 짠 **대기 태스크 목록**이다(비우면 지금 대기 태스크 그대로 재제안). 시작된
    태스크(작업중·완료·차단·해당없음)와 근거, 개발 완료 체크리스트는 그대로 제안에 옮긴다. 값↔세밀도 대응은
    `#948` 의 몫이라 이 함수는 태스크를 스스로 쪼개거나 묶지 않는다.
    """
    from master import plan_state as PS
    getter, noter = getter or _default_getter, noter or _default_noter
    if not (why or "").strip():
        raise ProposalError("why 가 비었다 — 자율성을 왜 바꾸는지 노트로 남긴다")
    new_value = PB.autonomy_value(value)
    got = _read(issue_id, getter)
    body = got.get("description") or ""
    plan = PB.parse(body)
    if plan is None:
        raise ProposalError("플랜 영역이 없다 — 자율성은 플랜 제안(plan_propose)의 autonomy 로 정한다")
    started = [t for t in plan.tasks if t.state != PS.WAITING]
    kept = [_task_dict(t) for t in started]
    if tasks is None:
        waiting = [_task_dict(t) for t in plan.tasks if t.state == PS.WAITING]
    else:
        waiting = normalize_tasks(tasks) if tasks else []
        clash = sorted({t["id"] for t in waiting} & {t.id for t in started})
        if clash:
            raise ProposalError(f"시작된 태스크 ID 를 대기 목록에 쓸 수 없다: {', '.join(clash)} — 시작된 태스크는 그대로 둔다")
    full = kept + waiting
    if not full:
        raise ProposalError("태스크가 하나도 없다 — 대기 태스크 목록을 준다")
    cl = [{"id": c.id, "item": c.item} for c in plan.checklist]
    prev = latest(got.get("journals")) or {}
    prop = _proposal(full, cl, new_value, suspected=prev.get("suspected") or [], prev=prev,
                     lines=deferred(body, strict=False))
    cl = prop["checklist"]
    _draft(body, full, cl, new_value)                 # 선행·ID 규칙 판정(시작된 태스크 상태 보존 포함)
    old_value = plan.autonomy
    hist = (f"{AUTONOMY_MARK}\n자율성 {old_value:g} → {new_value:g}\n\n사유: {why.strip()}\n"
            f"보존: 시작된 태스크 {', '.join(t.id for t in started) or '없음'} · 체크리스트 {len(cl)}개\n"
            f"재제안: 대기 태스크 {', '.join(t['id'] for t in waiting) or '없음'}")
    out = str(noter(issue_id, hist))
    if out.startswith("[주의]"):
        raise PB.PlanError(out)
    out = str(noter(issue_id, render_note(prop, f"자율성 {old_value:g} → {new_value:g} 재플랜 — {why.strip()}", gated=False)))
    if out.startswith("[주의]"):
        raise PB.PlanError(out)
    return {"ok": True, "issue_id": issue_id, "autonomy": {"from": old_value, "to": new_value},
            "kept": [t["id"] for t in kept], "replanned": [t["id"] for t in waiting], "tasks": [t["id"] for t in full],
            "next": "제안 표를 보이고 동의를 받아 plan_set(tasks=제안 목록, user_answer=…)",
            "log": [f"[plan_proposal] #{issue_id} 자율성 {old_value:g} → {new_value:g} · 보존 {len(kept)} · 재제안 {len(waiting)}"]}
