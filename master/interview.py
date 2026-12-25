"""착수 전 인터뷰 — 단계 기록과 진행 판정 (`#960` T2).

사용자 결정(2026-11-15, #960 인터뷰 노트): 인터뷰를 파라미터나 문서 서술로 두지 않고 **과정을 단계로 넣어
Python 이 거쳤는지 체크한다.** 질문 내용은 고정하지 않는다 — 내용은 세션의 LLM 이 만들고, 이 모듈은
**순서와 기록 여부**만 집행한다.

    분류(classify) → 조사(investigate) → 명세(specify) → 재현(reproduce) → 파급 측정(impact) → 스펙 영역

- 순서는 고정이다. 분류 뒤 단계 중 무엇을 하는지는 분류 문서 머리말 `steps` 가 정한다
  (`master/interview_categories.py`). 적용하지 않는 단계는 **이 모듈이 건너뜀 노트를 남긴다.**
- 각 단계는 결과 제시 → 사용자 확인 → **단계 노트**로 끝난다. 노트 첫 줄의 표지를 이 모듈이 붙인다:

      [ax:interview step=investigate category=bug v=1]

- 거절: 모르는 단계 · 순서 건너뜀 · 결과/사용자 답 빈칸 · 분류 전 다른 단계 · 플랜이 이미 있는 일감.
- `#1190` — 조사 단계는 **이어받은 제약 목록**(`inherited_constraints`)이 있어야 기록된다. 앞선 일감·결정의
  거절 근거를 금지 대상 확인 없이 전제로 옮기는 일을 막는다(사례 #1178). 항목마다 `source`(근거 출처)·
  `forbids`(정확히 무엇을 막나)가 필수, `allows`(일 자체와 겹칠 때 허용 범위)는 선택이다. 이어받은 제약이 없으면
  문자열 「없음」을 명시한다 — 빠뜨린 것과 없는 것을 가른다. 다른 단계에 주면 거절한다(조용히 버리지 않는다).
- 이미 거친 단계를 다시 기록할 수 있다(사용자가 「다르다」고 했을 때). 그러면 **최신 노트가 기준**이고,
  그 뒤 단계의 기록은 무효가 된다(앞 단계가 바뀌면 그 위에 쌓은 것도 다시 한다).
- 진행 상태는 **노트에서만** 복원한다 — 중단돼도 노트를 읽어 이어 간다(사용자: 「중간에 중단되어도
  해당 내용을 보고 추적할 수 있을 것 같네」).
- 사용자 답이 진짜인지는 판정하지 않는다(비범위) — 과정이 있었는지만 본다.
  🔴 `#1040` 이 그 비범위를 닫았다(사용자 결정 2026-11-28): 관문(`interview_gate: enforce`)이 켜진 프로젝트는
  `master/interview_ledger.py` 가 「그 단계 질문이 등록됐나 · 답이 질문 뒤 실제 입력과 원문으로 같은가 ·
  보기 선택이나 명시적 긍정인가」를 쓰기 직전에 판정하고, 확신도 변화를 노트에 남긴다. 꺼진 프로젝트는 종전대로.
- 모든 단계를 거치면 `write_spec` 으로 스펙 영역(`master/spec_block.py`)을 쓴다 — 파급 측정 뒤에만 열린다.
  스펙 영역이 생기면 단계 기록은 닫힌다(인터뷰가 끝났다). 스펙을 고칠 때는 `write_spec` 을 다시 부른다.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from master import interview_categories as IC
from master import plan_block as PB
from master import plan_proposal as PP
from master import spec_block as SB
from master import spec_cases as SC

CLASSIFY = "classify"
ORDER: tuple[str, ...] = (CLASSIFY,) + IC.STEPS
# `#982` 트리거 A — 분류 응답에 싣는 질문(사실·선택지 서술). 답은 사용자에게서 받는다.
WAYFINDER_ASK = {
    "question": "이 신규 기능을 웨이파인더(맵 Root + 노드 일감)로 진행할까요? 아니면 단일 플로우로 진행할까요?",
    "how": "수락이면 ax-wayfinder 스킬 · 거절이면 이어서 조사 단계",
}
LABELS = {"classify": "분류", "investigate": "조사", "specify": "명세", "reproduce": "재현", "impact": "파급 측정"}
SPEC = "spec"                         # 모든 단계 뒤에 오는 자리 — 스펙 영역 기록(T3)
PLAN = "plan"                         # 플랜 등록 질문 — 인터뷰 순서 밖이다
VERSION = 1
MARK = re.compile(r"^\[ax:interview ([^\]]*)\]")
INVESTIGATE = "investigate"
NO_CONSTRAINTS = "없음"                # `#1190` — 이어받은 제약이 없음을 명시하는 값


class InterviewError(ValueError):
    """인터뷰 단계 기록 거절."""


class InterviewTransportError(InterviewError):
    """Redmine 읽기·쓰기 실패 — 판정이 아니다."""


@dataclass
class Record:
    step: str
    category: str
    skipped: bool
    text: str
    at: str = ""


@dataclass
class State:
    category: str = ""                                 # 분류가 아직 없으면 ""
    records: dict[str, Record] = field(default_factory=dict)   # 유효한 최신 기록 — ORDER 순
    next: str = CLASSIFY                               # 다음에 기록할 단계, 다 거쳤으면 SPEC
    problems: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"category": self.category, "next": self.next,
                "next_label": LABELS.get(self.next, "스펙 영역"),
                "done": [s for s in ORDER if s in self.records and not self.records[s].skipped],
                "skipped": [s for s in ORDER if s in self.records and self.records[s].skipped],
                "problems": self.problems}


def _attrs(line: str) -> dict | None:
    m = MARK.match(line.strip())
    if not m:
        return None
    return dict(kv.split("=", 1) for kv in m.group(1).split() if "=" in kv)


def render(step: str, category: str, *, result: str = "", user_answer: str = "", skip_reason: str = "",
           confidence: str = "", constraints: str = "") -> str:
    head = f"[ax:interview step={step} category={category}{' skipped=1' if skip_reason else ''} v={VERSION}]"
    title = f"착수 전 인터뷰 — {LABELS[step]}"
    if skip_reason:
        return f"{head}\n{title} · 건너뜀\n\n사유: {skip_reason}"
    out = f"{head}\n{title}\n\n## 결과\n\n{result.strip()}"
    if constraints:
        out += f"\n\n## 이어받은 제약\n\n{constraints}"
    out += f"\n\n## 사용자 답\n\n{user_answer}"
    return out + (f"\n\n## 확신도\n\n{confidence}" if confidence else "")


def constraints_text(step: str, value) -> str:
    """`#1190` — 이어받은 제약 입력을 검사해 노트에 실을 글로 바꾼다. 조사 밖 단계는 ""(값이 있으면 거절).

    조사 단계: 문자열 「없음」 또는 항목 목록(`source`·`forbids` 필수 · `allows` 선택). 그 밖은 거절한다.
    """
    given = value not in (None, "", [])
    if step != INVESTIGATE:
        if given:
            raise InterviewError(f"{LABELS.get(step, step)}: 이어받은 제약(inherited_constraints)은 조사 단계에서만 받는다")
        return ""
    hint = ("항목 목록 [{source: 근거 출처, forbids: 정확히 무엇을 막나, allows: 일 자체와 겹칠 때 허용 범위(선택)}]"
            f" 또는 이어받은 제약이 없으면 「{NO_CONSTRAINTS}」")
    if not given:
        raise InterviewError(f"조사: 이어받은 제약 목록이 없다 — {hint}")
    if isinstance(value, str):
        if value.strip() == NO_CONSTRAINTS:
            return NO_CONSTRAINTS
        raise InterviewError(f"조사: 이어받은 제약은 문자열 「{NO_CONSTRAINTS}」 아니면 목록이다 — {hint}")
    if not isinstance(value, list):
        raise InterviewError(f"조사: 이어받은 제약 형식 {type(value).__name__} — {hint}")
    lines = []
    for i, item in enumerate(value, 1):
        if not isinstance(item, dict):
            raise InterviewError(f"조사: 이어받은 제약 {i}번이 항목(객체)이 아니다 — {hint}")
        extra = sorted(set(item) - {"source", "forbids", "allows"})
        if extra:
            raise InterviewError(f"조사: 이어받은 제약 {i}번에 모르는 칸 {extra} — {hint}")
        for key in ("source", "forbids"):
            if not isinstance(item.get(key), str) or not item[key].strip():
                raise InterviewError(f"조사: 이어받은 제약 {i}번의 {key} 가 비었다 — {hint}")
        allows = item.get("allows", "")
        if not isinstance(allows, str):
            raise InterviewError(f"조사: 이어받은 제약 {i}번의 allows 는 문자열이다 — {hint}")
        line = f"{i}. 출처: {item['source'].strip()} · 금지 대상: {item['forbids'].strip()}"
        lines.append(line + (f" · 허용 범위: {allows.strip()}" if allows.strip() else ""))
    return "\n".join(lines)


def _invalidate_after(records: dict[str, Record], step: str) -> None:
    for s in ORDER[ORDER.index(step) + 1:]:
        records.pop(s, None)


def _applies(category: str, step: str, cats: dict) -> bool:
    cat = cats.get(category)
    return cat is None or cat.applies(step)


def _next(category: str, records: dict[str, Record], cats: dict) -> str:
    # `#969` ① — 분류 문서가 적용하지 않는 단계는 노트가 없어도 다음 단계가 아니다. 종전에는 건너뜀 노트
    #    (본 노트 뒤 두 번째 쓰기)만 빠져도 그 단계를 내놓아 기록이 양쪽으로 거절됐다(교착).
    if CLASSIFY not in records:
        return CLASSIFY
    for s in IC.STEPS:
        if s not in records and _applies(category, s, cats):
            return s
    return SPEC


def _missing_skips(category: str, records: dict[str, Record], cats: dict, nxt: str) -> list[str]:
    """다음 단계 앞인데 건너뜀 노트가 없는 미적용 단계 — 고장은 아니지만 기록이 빠졌음을 알린다."""
    before = IC.STEPS[:IC.STEPS.index(nxt)] if nxt in IC.STEPS else IC.STEPS
    return [s for s in before if s not in records and not _applies(category, s, cats)]


def state_of(journals: list, cats: dict | None = None) -> State:
    """노트(시간순)에서 인터뷰 진행 상태를 복원한다. 분류 문서가 깨졌으면 `CategoryError`."""
    cats = cats if cats is not None else IC.load()
    st = State()
    for j in journals or []:
        text = (j.get("notes") if isinstance(j, dict) else str(j)) or ""
        lines = text.replace("\r\n", "\n").split("\n", 1)
        a = _attrs(lines[0])
        if a is None:
            continue
        step, cat = a.get("step", ""), a.get("category", "")
        if step not in ORDER:
            st.problems.append(f"모르는 단계 표지 {step!r} — 무시")
            continue
        if step != CLASSIFY and cat != st.category:
            st.problems.append(f"{step}: 분류 {cat!r} ≠ 현재 분류 {st.category!r} — 무시")
            continue
        if step == CLASSIFY:
            if cat not in cats:
                st.problems.append(f"분류 노트의 분류 {cat!r} 가 분류 문서에 없다 — 무시")
                continue
            if cat != st.category:
                st.records.clear()
            st.category = cat
        _invalidate_after(st.records, step)
        st.records[step] = Record(step, cat, a.get("skipped") == "1", text, (j or {}).get("created_on", "")
                                  if isinstance(j, dict) else "")
    st.next = _next(st.category, st.records, cats)
    if st.category:
        for s in _missing_skips(st.category, st.records, cats, st.next):
            st.problems.append(f"{s}: 분류 {st.category!r} 가 적용하지 않는 단계인데 건너뜀 노트가 없다 "
                               "— 다음 단계 판정에는 영향이 없다(#969)")
    return st


def _plan_exists(body: str) -> bool:
    try:
        return PB.parse(body or "") is not None
    except PB.PlanError:
        return True


def _spec_exists(body: str) -> bool:
    try:
        return SB.exists(body or "")
    except SB.SpecError:
        return True


def _default_getter(issue_id):
    from master import redmine
    return redmine.get_issue(issue_id)


def _default_updater(issue_id, *, description: str, notes: str) -> str:
    from master import redmine
    return redmine.update_issue(issue_id, description=description, notes=notes)


def _default_noter(issue_id, notes: str) -> str:
    from master import redmine
    return redmine.update_issue(issue_id, notes=notes)


def _read(issue_id, getter) -> dict:
    got = getter(issue_id)
    if not isinstance(got, dict) or got.get("error"):
        reason = got.get("error") if isinstance(got, dict) else "응답 형식이 아니다"
        raise InterviewTransportError(f"#{issue_id} 를 읽지 못했다 — {reason}")
    return got


def _note(issue_id, text: str, noter) -> str:
    out = str(noter(issue_id, text))
    if out.startswith("[주의]"):
        raise InterviewTransportError(out)
    return out


def status(issue_id, *, getter=None, cats=None) -> dict:
    """읽기 전용 — 인터뷰가 어디까지 왔고 다음 단계가 무엇인지."""
    got = _read(issue_id, getter or _default_getter)
    cats = cats if cats is not None else IC.load()
    st = state_of(got.get("journals") or [], cats)
    body = got.get("description") or ""
    out = {"issue_id": issue_id, **st.as_dict(), "plan_exists": _plan_exists(body), "spec_exists": _spec_exists(body),
           "categories": [c.as_dict() for c in cats.values()]}
    if st.category:
        out["category_doc"] = cats[st.category].as_dict()["doc"]
        out["guide"] = cats[st.category].body      # 분류 문서 본문 — 파일을 못 읽는 표면(.33)도 같은 안내를 받는다
    return out


def _shut(got: dict, stage: str) -> str:
    """이 일감에서 그 단계의 답을 기록할 수 없는 까닭 (`#1502`). 기록할 수 있으면 빈 글이다.

    기록 도구가 답을 거절하는 조건이다. 등록과 닫기도 이것으로 정한다. 결정(decision)은 언제나 기록할 수 있다.
    """
    body = got.get("description") or ""
    light = _lightweight_prev(body)
    if stage in ORDER:
        if _plan_exists(body):
            return "플랜 영역이 이미 있다 — 인터뷰가 아니라 플랜대로 진행한다. 물을 것은 decision 질문으로 묻는다"
        if _spec_exists(body):
            return "스펙 영역이 이미 있다 — 인터뷰는 끝났다. 스펙을 고치려면 spec 질문으로 묻는다"
    if stage == SPEC:
        if light is None and _plan_exists(body):
            return ("플랜 영역이 이미 있다 — 스펙 영역은 플랜 전에 쓴다. 완료 조건은 마스터의 spec_cases_tool 로 바꾼다"
                    "(approves [\"spec-rewrite\"] 인 decision 질문)")
        if light is not None and any(t.id == "T3" and t.state == "완료" for t in light.tasks):
            return "경량 플랜은 이미 마감됐다 — 재승인하지 않는다"
    if stage == PLAN:
        if light is not None:
            return "경량 플랜이다 — 승인한 실행 범위는 spec 질문으로 다시 승인받는다"
        if not _plan_exists(body) and not _spec_exists(body):
            return "스펙 영역이 없다 — 착수 전 인터뷰로 스펙을 먼저 쓴다"
        if not PP.proposals(got.get("journals") or []):
            return "플랜 제안이 없다 — 플랜 제안(plan_propose)을 먼저 남긴다"
    return ""


def ask_order(issue_id, stage: str, *, getter=None, cats=None) -> None:
    """`#1273` — 인터뷰 단계·스펙 질문은 이미 기록한 단계(다시 묻기)나 바로 다음 단계만 등록한다.

    앞 단계 기록이 거절된 채 다음 질문을 등록하면 기록 안 된 답이 가려진다. 상태를 못 읽으면
    등록하지 않는다(fail-closed, D1). `plan` 은 순서를 보지 않는다. 답을 기록할 수 없는 질문은
    등록하지 않는다(`_shut`, `#1502`). `decision` 은 보지 않는다.
    """
    if stage not in ORDER and stage not in (SPEC, PLAN):
        return
    got = _read(issue_id, getter or _default_getter)
    shut = _shut(got, stage)
    if shut:
        raise InterviewError(f"#{issue_id} 에는 {stage} 질문의 답을 기록할 수 없다 — {shut} (#1502)")
    if stage == PLAN:
        return
    st = state_of(got.get("journals") or [], cats if cats is not None else IC.load())
    if stage == st.next or (stage in ORDER and stage in st.records and not st.records[stage].skipped):   # #1306 G
        return
    raise InterviewError(f"질문 순서 — #{issue_id} 의 다음 단계는 {LABELS.get(st.next, '스펙 영역')}({st.next})다. "
                         f"{LABELS.get(stage, '스펙 영역')}({stage}) 질문은 앞 단계를 기록한 뒤 등록한다 (#1273)")


def record(issue_id, step: str, result: str, user_answer: str, *, category: str = "",
           getter=None, noter=None, cats=None, divergence: str = "", divergence_reason: str = "",
           project: str = "", ledger_root=None, gate=None, answer_context: dict | None = None,
           inherited_constraints=None) -> dict:
    """단계 하나를 기록한다. 적용하지 않는 뒤 단계는 건너뜀 노트로 이어서 남긴다.

    `category` 는 분류 단계에서만 받는다(다른 단계는 노트의 분류를 쓴다).
    `inherited_constraints`(`#1190`)는 조사 단계에서만 받고, 거기서는 필수다 — `constraints_text`.
    """
    log: list[str] = []
    getter, noter = getter or _default_getter, noter or _default_noter
    cats = cats if cats is not None else IC.load()
    if step not in ORDER:
        raise InterviewError(f"모르는 단계 {step!r} — {list(ORDER)}")
    if not (result or "").strip():
        raise InterviewError(f"{LABELS[step]}: 결과가 비었다 — 사용자에게 보인 결과를 적는다")
    if not (user_answer or "").strip():
        raise InterviewError(f"{LABELS[step]}: 사용자 답이 비었다 — 결과를 보이고 확인받은 뒤 기록한다")
    got = _read(issue_id, getter)
    shut = _shut(got, step)
    if shut:
        raise InterviewError(f"#{issue_id}: {shut}")
    st = state_of(got.get("journals") or [], cats)
    if step == CLASSIFY:
        if category not in cats:
            raise InterviewError(f"분류 {category!r} 가 없다 — 등록된 분류 {sorted(cats)}")
        cat = category
    else:
        if category and category != st.category:
            raise InterviewError(f"분류는 분류 단계에서만 바꾼다 — 지금 {st.category!r}, 받은 값 {category!r}")
        if not st.category:
            raise InterviewError("분류가 먼저다 — 첫 질문으로 분류를 확정해 기록한다")
        cat = st.category
        if not cats[cat].applies(step):
            raise InterviewError(f"{LABELS[step]}: 분류 {cat!r} 문서가 이 단계를 적용하지 않는다")
    redo = step in st.records and not st.records[step].skipped
    if not redo and step != st.next:
        raise InterviewError(f"순서 건너뜀 — 다음 단계는 {LABELS.get(st.next, '스펙 영역')}({st.next}), "
                             f"받은 단계 {LABELS[step]}({step})")
    if step == CLASSIFY and st.records and st.category != cat:
        log.append(f"[interview] #{issue_id} 분류 변경 {st.category} → {cat} — 뒤 단계 기록 무효")
    elif redo:
        log.append(f"[interview] #{issue_id} {step} 재기록 — 최신 노트가 기준, 뒤 단계 기록 무효")
    constraints = constraints_text(step, inherited_constraints)    # 장부 판정 전에 거절 — 답을 소비하지 않는다
    written = [step]
    judged = _ledger(issue_id, step, user_answer, divergence, divergence_reason, project, ledger_root,
                     gate if gate is not None else (None if getter is _default_getter else False), answer_context)
    if judged and judged["status"] != "answered":
        return {**judged, "issue_id": issue_id, "step": step, "next": step, "written": []}
    _note(issue_id, render(step, cat, result=result, user_answer=user_answer,
                           confidence=judged["note_line"] if judged else "", constraints=constraints), noter)
    log.append(f"[interview] #{issue_id} {step} 기록 (분류 {cat})")
    # 기록 뒤 상태 — 적용하지 않는 단계를 건너뜀 노트로 남긴다
    records = dict(st.records)
    if step == CLASSIFY and st.category != cat:
        records.clear()
    _invalidate_after(records, step)
    records[step] = Record(step, cat, False, "")
    for s in IC.STEPS[IC.STEPS.index(step) + 1 if step in IC.STEPS else 0:]:
        if s in records or cats[cat].applies(s):
            break
        _note(issue_id, render(s, cat, skip_reason=f"분류 문서({cat})의 steps 에 이 단계가 없다"), noter)
        records[s] = Record(s, cat, True, "")
        written.append(f"{s}(건너뜀)")
        log.append(f"[interview] #{issue_id} {s} 건너뜀 — 분류 {cat}")
    nxt = _next(cat, records, cats)
    if judged:
        log.append(f"[interview] #{issue_id} {step} 관문 통과 — {judged['note_line']}")
    out = {"ok": True, "issue_id": issue_id, "step": step, "category": cat, "written": written,
           "next": nxt, "next_label": LABELS.get(nxt, "스펙 영역"),
           "category_doc": cats[cat].as_dict()["doc"], "guide": cats[cat].body, "log": log}
    # `#982` 트리거 A — 분류 문서 머리말 `wayfinder_ask` 가 참인 분류(신규 기능)만 확정 직후 묻는다.
    # [중요] 자동 경로로 모델에게 가는 글이라 명령형이 아니라 사실·선택지로 쓴다(명령형은 주입으로 거부된다).
    # `#1024` — 이미 지도의 노드인 일감(`ax:node` 표지)은 Root 가 될 수 없어 묻지 않는다. 표지가 깨졌으면
    #    노드로 만들려던 흔적이라 역시 묻지 않고 경고만 남긴다(깨진 노드를 Root 로 바꾸는 쪽이 더 위험하다).
    #    판독은 `map_block.parse_node` 한 벌 — 위에서 이미 읽은 본문을 쓴다(추가 조회 없음).
    if step == CLASSIFY and cats[cat].wayfinder_ask:
        skip = _node_skip(got.get("description") or "")
        if skip:
            log.append(f"[interview] #{issue_id} {skip}")
        else:
            out["wayfinder_ask"] = dict(WAYFINDER_ASK)
            log.append(f"[interview] #{issue_id} 분류 {cat} — 웨이파인더 진행 여부 질문 첨부(wayfinder_ask)")
    return out


def _ledger(issue_id, stage, user_answer, divergence, divergence_reason, project, root, gate, answer_context,
            *, spec_content: str = "", on_lightweight=None):
    """`#1040` 관문 — 꺼졌으면 None. 거절은 `InterviewError`(사유 그대로)로 바꿔 같은 모양으로 돌려준다.

    [주의] 관문 설정(`interview_gate`)은 **실 Redmine 경로(getter 주입 없음)에서만** 읽는다. 가짜 getter 를 주입한
    호출(검사)은 `gate=True` 로 명시해야 켜진다 — 실 트윈 설정을 켜도 기존 검사가 갑자기 막히지 않게 한다.
    """
    from master import interview_ledger as L
    try:
        return L.check_answer(issue_id, stage, user_answer, divergence=divergence,
                              divergence_reason=divergence_reason, project=project, root=root, enabled=gate,
                              answer_context=answer_context, spec_content=spec_content,
                              on_lightweight=on_lightweight)
    except L.LedgerError as e:
        raise InterviewError(str(e)) from e


DECISION_MARK = "[ax:decision v=1]"


def record_decision(issue_id, user_answer: str, *, answer_context: dict | None, divergence: str,
                    divergence_reason: str, project: str = "", ledger_root=None, noter=None) -> dict:
    """진행 중 결정(decision) 질문의 답을 장부에 닫고 일감에 결정 기록 노트를 남긴다 (`#1057`).

    판정은 `interview_ledger.assess_answer` 한 벌이다 — 같은 세션의 열린 decision 질문, 현재 턴의 실제 입력
    원문, 보기 범위, 중복 처리를 인터뷰 단계와 같은 규칙으로 본다. 장부를 닫은 뒤 노트 쓰기가 실패하면
    `InterviewTransportError` 로 알린다(장부는 이미 닫혔다).
    """
    from master import interview_ledger as L
    if not (user_answer or "").strip():
        raise InterviewError("결정: 사용자 답이 비었다 — 질문을 보이고 받은 답 원문을 적는다")
    if not isinstance(answer_context, dict):
        raise InterviewError("현재 입력 ID와 답변 해석을 answer_context에 적는다")
    root = L.default_root(project) if ledger_root is None else ledger_root
    try:
        got = L.assess_answer(root, issue_id, "decision", user_answer,
                              prompt_id=answer_context.get("prompt_id", ""),
                              action=answer_context.get("action", ""), option=answer_context.get("option", 0),
                              divergence=divergence, divergence_reason=divergence_reason)
    except L.LedgerError as e:
        raise InterviewError(str(e)) from e
    lines = [DECISION_MARK, f"**결정 기록** — {got['question']}", f"추천(1): {got['recommended']}"]
    lines += [f"대안({i + 2}): {a}" for i, a in enumerate(got["alternatives"])]
    pick = f" · 선택 {got['pick']}" if got["pick"] else ""
    lines += [f"사용자 답(원문): {user_answer}{pick}",
              f"해석: {got['action']} → {got['status']} · {got['note_line']}"]
    try:
        _note(issue_id, "\n".join(lines), noter or _default_noter)
    except InterviewTransportError as e:
        raise InterviewTransportError(f"장부는 {got['status']} 로 닫혔고 노트 쓰기만 실패했다 — {e}") from e
    return {"ok": True, "issue_id": issue_id, "status": got["status"], "question_id": got["question_id"],
            "pick": got["pick"], "note_line": got["note_line"],
            "log": [f"[interview] #{issue_id} decision 답 기록 — {got['status']} · {got['note_line']}"]}


CLOSE_MARK = "[ax:question-closed v=1]"


def close_question(issue_id, question_id: str, why: str, *, prompt_id: str, project: str = "", ledger_root=None,
                   getter=None, noter=None) -> dict:
    """답을 기록할 길이 없는 질문을 까닭과 함께 닫고 일감에 노트를 남긴다 (`#1502`).

    닫는 것은 둘이다: 기록 도구가 답을 거절하는 질문(`_shut`), 닫힌 일감에 다른 세션이 남긴 질문. 그 밖은
    거절한다 — 답을 빠뜨린 채 닫지 않는다. `prompt_id` 는 현재 턴의 입력 ID 이고 세션을 가리는 데 쓴다.
    """
    from master import interview_ledger as L
    from master import tickets
    if not (why or "").strip():
        raise InterviewError("질문 닫기: 까닭이 비었다")
    root = L.default_root(project) if ledger_root is None else ledger_root
    try:
        session = L.current_prompt(root, prompt_id)["session"]
        q = L.unrecorded(root, issue_id, question_id)
    except L.LedgerError as e:
        raise InterviewError(str(e)) from e
    got = _read(issue_id, getter or _default_getter)
    reason = _shut(got, q["stage"])
    if not reason:
        if got.get("status") != tickets.CLOSED or q.get("session") == session:
            raise InterviewError(f"질문 {question_id}({q['stage']}) 의 답은 기록할 수 있다 — 닫지 않고 그 단계의 기록 도구로 "
                                 "기록한다")
        reason = "닫힌 일감에 다른 세션이 남긴 질문이다"
    try:
        L.close_question(root, issue_id, question_id, f"{why.strip()} ({reason})")
    except L.LedgerError as e:
        raise InterviewError(str(e)) from e
    try:
        _note(issue_id, f"{CLOSE_MARK}\n**질문 닫음** — {q['question']}\n질문 {question_id} · {q['stage']}\n"
                        f"까닭: {why.strip()}\n기록할 수 없던 까닭: {reason}", noter or _default_noter)
    except InterviewTransportError as e:
        raise InterviewTransportError(f"질문은 닫혔고 노트 쓰기만 실패했다 — {e}") from e
    return {"ok": True, "issue_id": issue_id, "question_id": question_id, "stage": q["stage"], "reason": reason,
            "log": [f"[interview] #{issue_id} {q['stage']} 질문 {question_id} 닫음 — {reason}"]}


def _node_skip(body: str) -> str:
    """노드 일감이면 웨이파인더 질문을 생략하는 사유 한 줄, 아니면 빈 문자열 (`#1024`)."""
    from master import map_block as MB
    try:
        marker = MB.parse_node(body)
    except MB.MapError as e:
        return f"[주의] 노드 표지 형식 오류 — 웨이파인더 질문 생략({e})"
    if marker is None:
        return ""
    return f"노드 일감(Root #{marker.root}) — 웨이파인더 질문 생략"


def _swap_approval(body: str, old: str, new: str) -> str:
    """플랜 시작 표지의 경량 승인 질문 ID만 바꾼다(`#1263`). 표지 밖 글자는 그대로 둔다."""
    start = body.find("<!-- ax:plan:begin")
    end = body.find("-->", start)
    if start < 0 or end < 0:
        raise PB.PlanError("플랜 시작 표지를 못 찾았다")
    tag = body[start:end]
    if f"lightweight={old}" not in tag:
        raise PB.PlanError("플랜 시작 표지에 경량 승인 질문이 없다")
    return body[:start] + tag.replace(f"lightweight={old}", f"lightweight={new}", 1) + body[end:]


def _lightweight_prev(body: str):
    """본문의 플랜이 경량이면 그 플랜, 아니면(없음·일반·깨짐) None."""
    try:
        plan = PB.parse(body or "")
    except PB.PlanError:
        return None
    return plan if plan is not None and plan.lightweight_approval else None


def _lightweight_body(body: str, question_id: str, approved: dict) -> str:
    """스펙을 넣은 본문 끝에 승인한 범위 그대로의 경량 플랜(T1 구현 · T2 검증 · T3 마감)을 붙인다.

    붙인 뒤 다시 읽어 승인 범위가 글자 그대로 보존됐는지, 상태 규칙을 어기지 않는지 확인한다.
    """
    from master import plan_state as PS

    wait = PS.WAITING
    tasks = [
        PB.IssuePlanTask("T1", wait, "승인 범위 구현", json.dumps(approved["paths"], ensure_ascii=False), [], ""),
        PB.IssuePlanTask("T2", wait, "승인 검사 실행", "", ["T1"],
                         json.dumps(approved["checks"], ensure_ascii=False)),
        PB.IssuePlanTask("T3", wait, "마감", "", ["T2"], ""),
    ]
    try:
        prev = PB.parse(body)
        if prev is None:
            out = PB.append(body, tasks, lightweight=question_id)
        elif prev.lightweight_approval:
            # #1263 — 스펙 인터뷰 재승인: 기존 경량 플랜을 새 범위·새 승인 질문으로 교체한다
            out = _swap_approval(PB.replace(body, tasks, checklist=[]), prev.lightweight_approval, question_id)
        else:
            raise PB.PlanError("경량이 아닌 플랜 영역이 이미 있다")
        plan = PB.parse(out)
        scope = PB.lightweight_scope(plan)
    except PB.PlanError as e:
        raise InterviewError(f"경량 플랜을 만들 수 없다 — {e}") from e
    if plan.lightweight_approval != question_id:
        raise InterviewError("경량 플랜 표지가 이번 승인 질문을 가리키지 않는다")
    if scope != {"paths": approved["paths"], "checks": approved["checks"]}:
        raise InterviewError("경량 플랜이 승인한 실행 범위를 그대로 담지 못했다")
    bad = PS.violations(plan)
    if bad:
        raise InterviewError("경량 플랜이 규칙을 어긴다 — " + " · ".join(bad))
    return out


PRESERVE_CATEGORIES = ("refactor",)    # #1283 — 동작 불변 리팩터: 완료 조건에 동작 보존 확인이 있어야 스펙을 쓴다
PRESERVE_WORD = "동작 보존"


def _done_section(content: str) -> str:
    """스펙 글의 「완료 조건」 절 본문(`#1283`). 제목 열쇠말은 plan_start.SPEC_SECTIONS 의 done 과 같다."""
    from master.plan_start import SPEC_SECTIONS
    words = dict(SPEC_SECTIONS)["done"]
    out, level, fence = [], 0, ""                     # level 0 = 절 밖 · #1306 I 제목 레벨·펜스를 본다
    for line in (content or "").splitlines():
        s = line.lstrip()
        if fence or s.startswith(("```", "~~~")):      # 펜스 안 줄은 제목이 아니다 — 절 안이면 그대로 싣는다
            if fence and s.startswith(fence):
                fence = ""
            elif not fence:
                fence = s[:3]
            if level:
                out.append(line)
            continue
        if s.startswith("#"):
            n = len(s) - len(s.lstrip("#"))
            head = s.lstrip("#").strip().lower()
            if level and n > level:                    # 완료 조건 아래 하위 제목 — 절 안이다
                out.append(line)
                continue
            level = n if any(w in head for w in words) else 0
            continue
        if level:
            out.append(line)
    return "\n".join(out)


def write_spec(issue_id, content: str, user_answer: str, *, getter=None, updater=None, cats=None,
               divergence: str = "", divergence_reason: str = "", project: str = "", ledger_root=None,
               gate=None, answer_context: dict | None = None, executable: bool = False) -> dict:
    """인터뷰 마지막 — 확정 스펙(여섯 항목)을 스펙 영역에 쓴다. 본문의 영역 밖 글자는 그대로 둔다.

    파급 측정까지 모든 단계(또는 건너뜀)가 노트로 있어야 열린다. `user_answer` 는 요약을 보인 뒤 받은
    사용자 승인이다 — 비면 거절한다(진위는 판정하지 않는다).
    """
    getter, updater = getter or _default_getter, updater or _default_updater
    cats = cats if cats is not None else IC.load()
    if not (user_answer or "").strip():
        raise InterviewError("스펙 영역: 사용자 답이 비었다 — 요약을 보이고 승인받은 뒤 기록한다")
    got = _read(issue_id, getter)
    body = got.get("description") or ""
    light_prev = _lightweight_prev(body)
    shut = _shut(got, SPEC)
    if shut:
        raise InterviewError(f"#{issue_id}: {shut}")
    st = state_of(got.get("journals") or [], cats)
    if st.next != SPEC:
        raise InterviewError(f"스펙 영역은 모든 단계 뒤에 쓴다 — 다음 단계는 "
                             f"{LABELS.get(st.next, st.next)}({st.next})")
    lack = SB.missing(content)
    if lack:
        raise InterviewError(f"스펙 여섯 항목 중 빠진 것 {lack} — docs/issue-spec.md §2 제목으로 쓴다")
    if st.category in PRESERVE_CATEGORIES and PRESERVE_WORD not in _done_section(content):
        raise InterviewError(f"「{cats[st.category].label.split(' — ')[0]}」 스펙은 완료 조건에 「{PRESERVE_WORD}」 확인 줄이 "
                             "있어야 한다 — 도구·스키마 스냅샷 비교 · AST·호출자 대조 · 기존 검사 기대값 불변 중 무엇으로 "
                             "볼지 적는다 (#1283)")
    try:
        SC.check(content, executable=executable)         # #1333 — 완료 조건 실측 케이스 · #1366 실행 가능성
    except SC.CaseError as e:
        raise InterviewError(str(e)) from e
    try:
        new_body = SB.put(body, content)
    except SB.SpecError as e:
        raise InterviewError(str(e)) from e
    replaced = SB.exists(body)
    written: dict = {}

    def on_lightweight(question_id: str, approved: dict, note_line: str) -> None:
        # `#1198` T1 — 장부가 경량(1번) 승인을 확인한 직후, 장부 저장 전에 스펙과 플랜을 한 번에 쓴다.
        #   전송이 실패하면 예외가 장부 저장을 막아 질문이 열린 채 남고, 같은 입력으로 다시 부를 수 있다.
        full = _lightweight_body(new_body, question_id, approved)
        scope = json.dumps({"paths": approved["paths"], "checks": approved["checks"]}, ensure_ascii=False)
        note = (f"[ax:interview-spec v={SB.FORMAT_VERSION}]\n착수 전 인터뷰 — 스펙 영역 "
                f"{'갱신' if replaced else '기록'} + 경량 플랜 등록 (분류 {st.category})\n\n"
                f"## 경량 승인\n\n질문 {question_id}\n실행 범위 {scope}\n\n"
                f"## 사용자 답\n\n{user_answer}\n\n## 확신도\n\n{note_line}\n\n{SB.digest_note(content)}")
        out = str(updater(issue_id, description=full, notes=note))
        if out.startswith("[주의]"):
            raise InterviewTransportError(out)
        written["approval"] = question_id

    judged = _ledger(issue_id, "spec", user_answer, divergence, divergence_reason, project, ledger_root,
                     gate if gate is not None else (None if getter is _default_getter else False), answer_context,
                     spec_content=content, on_lightweight=on_lightweight)
    if judged and judged["status"] != "answered":
        return {**judged, "issue_id": issue_id, "next": "spec"}
    if light_prev is not None and not written:
        # #1263 — 경량 플랜이 있는 일감은 경량 재승인(1번)으로만 스펙·범위를 바꾼다(플랜과 어긋난 스펙 금지)
        raise InterviewError(f"#{issue_id} 에 경량 플랜이 있다 — 범위 변경은 경량 재승인(1번)으로만 한다, "
                             "스펙만 따로 바꾸지 않는다")
    if written:
        qid = written["approval"]
        return {"ok": True, "issue_id": issue_id, "category": st.category, "replaced": replaced,
                "lightweight": qid, "next": "plan_start",
                "log": [f"[interview] #{issue_id} 스펙 영역 {'갱신' if replaced else '기록'}",
                        f"[interview] #{issue_id} 경량 플랜 등록 — 승인 질문 {qid} (T1 구현 · T2 검증 · T3 마감)"]}
    note = (f"[ax:interview-spec v={SB.FORMAT_VERSION}]\n착수 전 인터뷰 — 스펙 영역 "
            f"{'갱신' if replaced else '기록'} (분류 {st.category})\n\n## 사용자 답\n\n{user_answer}"
            + (f"\n\n## 확신도\n\n{judged['note_line']}" if judged else "")
            + f"\n\n{SB.digest_note(content)}")                 # #1337 D2 — 승인 당시 스펙 해시
    out = str(updater(issue_id, description=new_body, notes=note))
    if out.startswith("[주의]"):
        raise InterviewTransportError(out)
    return {"ok": True, "issue_id": issue_id, "category": st.category, "replaced": replaced,
            "next": "plan", "log": [f"[interview] #{issue_id} 스펙 영역 {'갱신' if replaced else '기록'}"]}
