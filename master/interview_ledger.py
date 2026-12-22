"""대화 장부 — 질문 장부와 입력 장부, 그리고 답 판정 (`#1040`).

사용자 결정(2026-11-28, #1040 인터뷰 노트): 인터뷰·플랜 단계는 **사용자와 실제 문답이 있었을 때만** 기록된다.
산문 규칙(「명시적 「예」」)은 지휘 모델이 「해당 없음」으로 넘길 수 있어서 #1037(11-27 22:15)에서
승인 아닌 답이 분류 승인으로 기록됐다. 이 모듈은 그 판정을 코드로 옮긴다.

    질문 장부   ask(issue, stage, question, recommended, alternatives, confidence, gaps)
                — 단계마다 묻기 전에 등록한다. 추천 1번 필수 · 대안 0~3 · 확신도 0~100.
    입력 장부   record_prompt(text, session, source)
                — `UserPromptSubmit` 훅이 사용자의 **실제 입력 원문**을 적는다(모델이 쓰지 않는다).
    판정        assess_answer(issue, stage, user_answer, prompt_id, action, divergence, divergence_reason)
                — 입력 훅의 현재 턴 ID로 같은 세션의 질문과 원문을 대조한다.
                — 에이전트가 문맥을 해석해 확정, 후속 질문, 중단을 제출한다.
                  장부는 판단 근거를 보존하고 확신도를 계산한다.

[주의] 확신도 점수로 진행을 막지 않는다. 장부는 질문 등록, 원문 일치, 선택지와 등급 일관성을 검증한다.
[주의] 깎는 폭은 첫 값이다 — 실사용하며 고친다(사용자 결정, #1040 열린 결정).

관문은 프로젝트 트윈 `config.yaml` 의 `interview_gate: enforce` 일 때만 켜진다(기본 꺼짐). 훅 배달이
서버 조임보다 먼저다(`docs/13` §13.6) — 배달·check 를 확인한 뒤 켠다.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from master import json_state as JS

SCHEMA = 1
STATE_NAME = "interview_ledger.json"
LOCK_NAME = ".interview_ledger.lock"
CAP = 300                                   # 질문·입력 각각 최근 N 건만 남긴다

STEPS = ("classify", "investigate", "specify", "reproduce", "impact")
STAGES = STEPS + ("spec", "plan", "decision")   # decision = 인터뷰 밖 진행 중 결정(멈춤 사유로도 쓴다)
GATED = STEPS + ("spec", "plan", "decision")   # #1057 — decision 답도 기록 전 턴 종료를 막는다
MAX_ALTERNATIVES = 3
GAPS_BELOW = 70                             # 이보다 낮으면 「빈 것」을 적어야 한다

NONE, ADD, REVISE, FLIP = "none", "add", "revise", "flip"
DIVERGENCE = {NONE: "어긋남 없음", ADD: "보강", REVISE: "수정", FLIP: "뒤집기"}
CONFIRM, FOLLOWUP, STOP = "confirm", "followup", "stop"
# 승인 질문(`#1336`, 사용자 2026-12-20) — 승인 대상 작업을 칸으로 싣고 객관식 Y/N 으로만 묻는다.
# 가드(`pre_tool_guard`)는 질문 문장 낱말이 아니라 이 칸과 최신 답(Y=1번 확정)만 본다.
# #1337 D1 — post-e2e(재기동 뒤 E2E 정리) · spec-rewrite(완료 조건 다시 쓰기)도 같은 Y/N 승인 칸으로 받는다.
# 가드(guard_ledger.GIT_KINDS)의 목록은 git 작업 종류만 따로 들고 있다 — 이 둘은 각 명령(post_e2e·spec_rewrite)이 읽는다.
APPROVE_KINDS = ("commit", "push", "force", "reset", "branch-delete", "tag-delete", "rebase",
                 "post-e2e", "spec-rewrite", "unresolved")
GIT_KINDS = ("commit", "push", "force", "reset", "branch-delete", "tag-delete", "rebase")   # #1339 — 저장소·브랜치 칸 필수
REF_KINDS = ("force", "branch-delete", "tag-delete")     # #1343 R1121-25 — 지우거나 덮을 참조(scope.refs)도 필수
YES, NO = "Y", "N"
RAISE = 20                                  # 추천 선택·어긋남 없음

GATE_KEY, GATE_ON = "interview_gate", "enforce"


class LedgerError(ValueError):
    """장부 규칙 거절 — 사유 문장을 담는다. 아무것도 쓰지 않았다."""


# ── 저장 ────────────────────────────────────────────────────────────────────

def default_root(project: str = "") -> Path:
    from master import issue_lock as IL
    return IL.default_root(project) if project else IL.default_root()


def _path(root) -> Path:
    return Path(root) / STATE_NAME


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="microseconds")


def _load(root) -> dict:
    p = _path(root)
    if not p.exists():
        return {"schema": SCHEMA, "questions": [], "prompts": [], "failures": [], "runs": []}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise LedgerError(f"대화 장부를 못 읽었다 ({p}: {type(e).__name__}) — 덮어쓰지 않았다") from e
    if (not isinstance(data, dict) or data.get("schema") != SCHEMA
            or not isinstance(data.get("questions"), list) or not isinstance(data.get("prompts"), list)
            or not isinstance(data.setdefault("failures", []), list)
            or not isinstance(data.setdefault("runs", []), list)):
        raise LedgerError(f"대화 장부 형식이 아니다 ({p}) — 덮어쓰지 않았다")
    return data


GUARD_KEEP_SEC = 600                        # 가드 승인 유효 시간(guard_ledger.APPROVAL_SEC — 가드 승인 장부, #1341) — 그 안의 소비 기록은 지우지 않는다


def _trim_consumed(rows: list) -> list:
    """가드 소비 기록 — {id, at} 는 승인 유효 시간 안이면 남기고, 옛 문자열 기록은 최근 CAP 건만 (#1343 R1121-44)."""
    now = datetime.now().astimezone()
    legacy = [r for r in rows if isinstance(r, str)][-CAP:]
    keep = []
    for r in rows:
        if isinstance(r, dict):
            try:
                if (now - datetime.fromisoformat(str(r.get("at")))).total_seconds() <= GUARD_KEEP_SEC:
                    keep.append(r)
            except (TypeError, ValueError):
                keep.append(r)
    return legacy + keep


def _save(root, data: dict) -> None:
    for key in ("questions", "prompts", "failures", "guard_failures"):
        if isinstance(data.get(key), list) and len(data[key]) > CAP:
            del data[key][:len(data[key]) - CAP]
    if isinstance(data.get("guard_consumed"), list):
        data["guard_consumed"] = _trim_consumed(data["guard_consumed"])
    _trim_runs(data.setdefault("runs", []))
    JS.write_json(_path(root), data)


def _locked(root):
    return JS.locked(root, LOCK_NAME)


def gate_enabled(project: str = "", *, registry=None) -> bool:
    """프로젝트 트윈 `config.yaml` 의 `interview_gate: enforce` — 기본 꺼짐. 못 읽으면 꺼짐(종전 동작)."""
    try:
        if registry is None:
            from master.projects.config import Registry
            registry = Registry.load()
        name = project or registry.active
        return str(registry.config_of(name).raw.get(GATE_KEY, "")).strip() == GATE_ON
    except Exception:                                    # noqa: BLE001 — 설정 못 읽음 = 관문 꺼짐
        return False


# ── 질문 장부 ────────────────────────────────────────────────────────────────

def _text(value, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise LedgerError(f"{what} 이(가) 비었다")
    return value.strip()


def _norm_ref(ref: str) -> str:
    """참조 비교용 — refs/heads/·refs/tags/ 접두를 뗀다(가드 guard_ledger.norm_ref 와 같다)."""
    for p in ("refs/heads/", "refs/tags/"):
        if ref.startswith(p):
            return ref[len(p):]
    return ref


def _git_dir(repo: str) -> str:
    """저장소의 실제 git 디렉터리 — 못 풀면 LedgerError (#1343 R1121-27, 가드가 실행 대상과 대조한다)."""
    import subprocess
    try:
        r = subprocess.run(["git", "-C", repo, "rev-parse", "--absolute-git-dir"], capture_output=True, text=True,
                           timeout=10)
    except (OSError, subprocess.SubprocessError) as exc:
        raise LedgerError(f"scope.repo 의 git 디렉터리를 조회하지 못했다 — {type(exc).__name__}") from exc
    if r.returncode != 0 or not r.stdout.strip():
        raise LedgerError(f"scope.repo 가 git 저장소가 아니다 — {repo}")
    return os.path.realpath(r.stdout.strip())


def _approve_scope(kinds: list, scope) -> dict:
    """승인 범위 칸 검증 (`#1339` T5) — git 종류는 {repo, branch}, unresolved 는 {command} 하나.

    `#1343` — 등록 때 저장소의 git 디렉터리(gitdir)를 풀어 같이 적고, force·branch-delete·tag-delete 는
    지우거나 덮을 참조 목록 refs 가 필수다(가드가 명령의 실제 대상과 대조한다).
    """
    git = [k for k in kinds if k in GIT_KINDS]
    if "unresolved" in kinds:
        if len(kinds) != 1:
            raise LedgerError("판정 불가 명령 승인(unresolved)은 다른 승인 대상과 함께 싣지 않는다")
        if not isinstance(scope, dict) or set(scope) != {"command"} or not isinstance(scope["command"], str) \
                or not scope["command"].strip():
            raise LedgerError("unresolved 승인은 scope={command: 명령 원문} 이 필요하다 — 가드가 원문 그대로 대조한다")
        return {"command": scope["command"]}
    if not git:
        if scope is not None:
            raise LedgerError(f"범위(scope)는 git 승인·unresolved 에만 싣는다 — 받은 대상 {kinds}")
        return {}
    need_refs = any(k in REF_KINDS for k in git)
    keys = {"repo", "branch", "refs"} if need_refs else {"repo", "branch"}
    if not isinstance(scope, dict) or set(scope) != keys:
        if need_refs:
            raise LedgerError("force·branch-delete·tag-delete 승인은 scope={repo, branch, refs: [지우거나 덮을 참조]} "
                              "가 필요하다 (#1343)")
        raise LedgerError("git 승인은 scope={repo: 저장소 절대 경로, branch: 브랜치} 가 필요하다 (#1339)")
    repo, branch = scope["repo"], scope["branch"]
    if not isinstance(repo, str) or not repo.startswith("/") or not isinstance(branch, str) or not branch.strip():
        raise LedgerError("scope.repo 는 절대 경로, scope.branch 는 빈 값이 아닌 브랜치 이름이다")
    out = {"repo": os.path.realpath(repo), "branch": branch.strip()}
    if need_refs:
        refs = scope["refs"]
        if not isinstance(refs, list) or not refs or not all(isinstance(r, str) and r.strip() for r in refs):
            raise LedgerError("scope.refs 는 빈 값이 아닌 참조 이름 목록이다")
        out["refs"] = sorted({_norm_ref(r.strip()) for r in refs})
    out["gitdir"] = _git_dir(out["repo"])
    return out


def ask(root, issue_id, stage: str, question: str, recommended: str, alternatives=(), confidence=None,
        gaps: str = "", *, prompt_id: str = "", require_prompt: bool = False,
        lightweight: dict | None = None, content: str = "", approves=None, scope=None) -> dict:
    """질문 하나를 등록한다. 같은 일감·단계의 답 안 받은 앞 질문은 이 질문으로 대체된다.

    `#1336` — `approves`(승인 대상 작업 목록, `APPROVE_KINDS`)를 실은 질문은 decision 단계의 객관식 Y/N 이다:
    추천 1번은 「Y」, 대안은 「N」 하나뿐이어야 한다.

    `#1273` — 스펙(spec) 질문은 보일 스펙 본문(`content`)을 함께 받아 여섯 항목 제목을 등록 때 본다.
    승인을 받은 뒤에야 제목 누락으로 기록이 거절되는 일을 막는다.

    `#1339` — git 승인(`GIT_KINDS`)은 `scope={repo, branch}`(실제 저장소 절대 경로·브랜치)가 필수다. 가드는 실행할
    명령의 저장소·브랜치와 이 칸을 대조한다(`#1343` — 등록 때 git 디렉터리를 풀어 같이 적고, force·branch-delete·
    tag-delete 는 지우거나 덮을 참조 목록 `refs` 도 필수다). `unresolved`(판정 불가 명령) 승인은 `scope={command}`(명령 원문 그대로)
    하나만 담고, 가드가 같은 원문을 한 번 통과시킨 뒤 소비 기록을 남긴다. 범위는 질문 끝에 붙어 보인다.
    """
    n = int(issue_id)
    item = _ask_item(n, stage, question, recommended, alternatives, confidence, gaps)
    if approves is not None:
        _ask_approval(item, approves, scope, content)
    elif scope is not None:
        raise LedgerError("범위(scope)는 승인 질문(approves)에만 싣는다")
    if stage == "spec" and lightweight is None:
        item["content"] = _ask_spec_body(content)
    if lightweight is not None:
        _ask_lightweight(item, lightweight, prompt_id)
    _ask_store(root, item, prompt_id, require_prompt)
    return {"ok": True, **item,
            "log": [f"[ledger] #{n} {stage} 질문 등록 — 확신도 {item['confidence']} · 대안 {len(item['alternatives'])}"]}


def _ask_item(n: int, stage: str, question: str, recommended: str, alternatives, confidence, gaps: str) -> dict:
    """`ask` 의 기본 칸 검증 — 단계·질문·추천·대안·확신도·빈 것. 통과하면 열린 질문 항목을 만든다."""
    if stage not in STAGES:
        raise LedgerError(f"모르는 단계 {stage!r} — {list(STAGES)}")
    q = _text(question, "질문")
    rec = _text(recommended, "추천 1번")
    alts = list(alternatives or [])
    if len(alts) > MAX_ALTERNATIVES:
        raise LedgerError(f"대안은 {MAX_ALTERNATIVES}개까지다 — 받은 {len(alts)}개")
    alts = [_text(a, f"대안 {i + 2}번") for i, a in enumerate(alts)]
    if isinstance(confidence, bool) or not isinstance(confidence, int) or not 0 <= confidence <= 100:
        raise LedgerError("확신도는 0~100 정수다")
    gaps = (gaps or "").strip()
    if confidence < GAPS_BELOW and not gaps:
        raise LedgerError(f"확신도 {confidence} < {GAPS_BELOW} — 무엇이 비었는지(gaps)를 적는다")
    return {"id": uuid4().hex[:12], "issue_id": n, "stage": stage, "at": _now(), "question": q,
            "recommended": rec, "alternatives": alts, "confidence": confidence, "gaps": gaps,
            "status": "open"}


def _ask_approval(item: dict, approves, scope, content: str) -> None:
    """`ask` 의 승인 칸(`#1336`·`#1337`·`#1339`) — 객관식 Y/N 확인, 승인 대상·범위를 항목에 싣는다."""
    kinds = list(approves) if isinstance(approves, (list, tuple)) else None
    if not kinds or any(k not in APPROVE_KINDS for k in kinds):
        raise LedgerError(f"승인 대상(approves)은 {list(APPROVE_KINDS)} 중에서 하나 이상이다 — 받은 {approves!r}")
    if item["stage"] != "decision" or item["recommended"] != YES or item["alternatives"] != [NO]:
        raise LedgerError("승인 질문은 decision 단계의 객관식 Y/N 이다 — 추천 「Y」, 대안 「N」 하나만 (#1336)")
    item["approves"] = sorted(set(kinds))
    if "spec-rewrite" in kinds:                    # #1337 — 승인 대상 완료 조건 원문을 칸으로 둔다(정확 대조)
        item["content"] = _text(content, "새 완료 조건 원문(content)").strip()
        item["question"] = f"{item['question']}\n\n{item['content']}"
    item["scope"] = _approve_scope(item["approves"], scope)
    if not item["scope"]:
        del item["scope"]
        return
    shown = (f"명령 원문:\n{item['scope']['command']}" if "command" in item["scope"]
             else f"대상: 저장소 {item['scope']['repo']} · 브랜치 {item['scope']['branch']}"
             + (f" · 참조 {', '.join(item['scope']['refs'])}" if item["scope"].get("refs") else ""))
    item["question"] = f"{item['question']}\n\n{shown}"


def _ask_spec_body(content: str) -> str:
    """스펙(spec) 질문의 보일 본문 — 여섯 항목 제목·기록 단계 규칙·완료 조건 케이스를 보이기 전에 본다(`#1273`)."""
    from master import spec_block as SB
    from master import spec_cases as SC

    body = _text(content, "스펙 본문(content)")
    missing = SB.missing(body)
    if missing:
        raise LedgerError(f"스펙 여섯 항목 중 빠진 것 {missing} — 보이기 전에 채운다 (#1273)")
    try:
        SB.put("", body)                           # #1306 F — 기록 단계가 거절할 본문은 보이기 전에 거절
        SC.check(body)                             # #1333 — 완료 조건 실측 케이스
    except (SB.SpecError, SC.CaseError) as exc:
        raise LedgerError(str(exc)) from exc
    return body


def _ask_lightweight(item: dict, lightweight, prompt_id: str) -> None:
    """경량 선택(`#1198`) — 스펙·파일·검사 범위를 검증해 항목에 싣고 질문 끝에 실행 범위를 보인다."""
    from master import plan_block as PB
    from master import spec_block as SB
    from master import spec_cases as SC

    if item["stage"] != "spec" or not item["alternatives"] or not prompt_id:
        raise LedgerError("경량 선택은 현재 입력 ID와 일반 절차 보기가 있는 스펙 질문에서 등록한다")
    if not isinstance(lightweight, dict) or lightweight.keys() != {"content", "paths", "checks"}:
        raise LedgerError("경량 선택에는 스펙(content), 파일(paths), 검사(checks)가 필요하다")
    content = _text(lightweight["content"], "확정할 스펙")
    missing = SB.missing(content)
    if missing:
        raise LedgerError(f"스펙 여섯 항목 중 빠진 것 {missing}")
    try:
        SB.put("", content)
        SC.check(content)                          # #1333
        PB.validate_lightweight_scope(lightweight["paths"], lightweight["checks"])
    except (SB.SpecError, SC.CaseError, PB.PlanError) as exc:
        raise LedgerError(str(exc)) from exc
    item["lightweight"] = {**lightweight, "content": content}
    visible_scope = json.dumps({"paths": lightweight["paths"], "checks": lightweight["checks"]},
                               ensure_ascii=False)
    item["question"] = f"{item['question']}\n\n{content}\n\n경량 선택(1번)의 실행 범위\n{visible_scope}"


def _ask_store(root, item: dict, prompt_id: str, require_prompt: bool) -> None:
    """질문을 장부에 넣는다 — 현재 입력의 세션을 붙이고, 같은 일감·단계·세션의 열린 앞 질문은 대체한다."""
    with _locked(root):
        data = _load(root)
        if prompt_id or require_prompt:
            prompt = _current_prompt(data, prompt_id)
            item.update(session=prompt["session"], opened_by=prompt["id"])
        for old in data["questions"]:
            if (old["issue_id"] == item["issue_id"] and old["stage"] == item["stage"] and old["status"] == "open"
                    and old.get("session") == item.get("session")):
                old["status"] = "replaced"
        data["questions"].append(item)
        _save(root, data)


def open_questions(root, issue_id=None) -> list[dict]:
    """답을 기다리는 질문 — 질문 뒤에 사용자 입력이 아직 없는 것."""
    with _locked(root):
        data = _load(root)
    last_prompt = data["prompts"][-1]["at"] if data["prompts"] else ""
    out = []
    for q in data["questions"]:
        if q["status"] != "open" or (issue_id is not None and q["issue_id"] != int(issue_id)):
            continue
        if not last_prompt or last_prompt < q["at"]:
            out.append(dict(q))
    return out


# ── 입력 장부 ────────────────────────────────────────────────────────────────

PROMPT_KINDS = ("input", "choice")    # #1340 — 채팅 입력 · 선택지 창(AskUserQuestion) 선택


def record_prompt(root, text: str, *, session: str = "", source: str = "", kind: str = "input") -> dict:
    """사용자 입력 원문 한 건 — 훅만 부른다. 빈 입력은 남기지 않는다.

    kind="choice" 는 선택지 창에서 고른 보기 글이다(#1340, PostToolUse 훅이 적는다). 답 대조는
    채팅 입력과 같은 원문 일치이고, 승인 질문(approves)의 답으로는 받지 않는다.
    """
    if not isinstance(text, str) or not text.strip():
        return {"ok": False, "why": "빈 입력"}
    if kind not in PROMPT_KINDS:
        return {"ok": False, "why": f"입력 종류는 {'·'.join(PROMPT_KINDS)} 중 하나다"}
    item = {"id": uuid4().hex, "at": _now(), "text": text, "session": str(session or "")[:80],
            "source": str(source or "")[:40]}
    if kind != "input":
        item["kind"] = kind
    with _locked(root):
        data = _load(root)
        data["prompts"].append(item)
        data.setdefault("stop_blocks", {}).pop(item["session"] or "-", None)   # 새 입력 = 연속 차단 초기화
        _save(root, data)
    return {"ok": True, "id": item["id"], "at": item["at"]}


def _current_prompt(data: dict, prompt_id: str) -> dict:
    """훅이 발급한 현재 턴의 입력 ID에서 세션을 확인한다."""
    if not prompt_id:
        raise LedgerError("입력 훅에서 받은 현재 턴의 prompt_id가 필요하다")
    seen: set[str] = set()
    for prompt in reversed(data["prompts"]):
        session = prompt.get("session")
        if not session or session in seen:
            continue
        if prompt["id"] == prompt_id:
            return prompt
        seen.add(session)
    raise LedgerError("입력 장부에서 해당 세션의 현재 사용자 입력을 확인할 수 없다")


def current_prompt(root, prompt_id: str) -> dict:
    """Return the recorded user input of the current turn for ``prompt_id`` (`#1236`).

    The entry must be the latest input of its session, as for answers.  Raise
    ``LedgerError`` when the id is empty or is not that latest input.  Read only.
    """
    with _locked(root):
        data = _load(root)
    return dict(_current_prompt(data, prompt_id))

def assess_answer(root, issue_id, stage: str, user_answer: str, *, prompt_id: str, action: str,
                  divergence: str, divergence_reason: str, option: int = 0,
                  spec_content: str = "", on_lightweight=None) -> dict:
    """LLM이 해석한 답을 장부에 대조하고 확정·후속 질문·중단 상태를 기록한다."""
    n = int(issue_id)
    reason = _text(divergence_reason, "답변 해석 근거")
    if action not in (CONFIRM, FOLLOWUP, STOP):
        raise LedgerError("답변 해석은 confirm, followup, stop 중 하나다")
    if divergence not in DIVERGENCE:
        raise LedgerError("답변의 어긋남 등급(divergence)이 필요하다")
    with _locked(root):
        data = _load(root)
        prompt = _current_prompt(data, prompt_id)
        if prompt["text"] != user_answer:
            raise LedgerError("답변 원문이 현재 턴의 실제 사용자 입력과 일치하지 않는다")
        q = next((entry for entry in reversed(data["questions"])
                  if entry["issue_id"] == n and entry["stage"] == stage
                  and entry.get("session") == prompt["session"] and entry["status"] == "open"), None)
        if q is None or prompt["at"] <= q["at"]:
            raise LedgerError(f"#{n} {stage}: 같은 세션에 답변보다 먼저 등록된 질문이 없다")
        if any(entry.get("prompt_id") == prompt_id for entry in data["questions"]):
            raise LedgerError("같은 턴의 사용자 답변이 이미 처리됐다")
        if type(option) is not int or not 0 <= option <= len(q["alternatives"]) + 1:
            raise LedgerError("선택 번호가 등록된 보기 범위를 벗어난다")
        if q.get("approves"):                           # #1336 — 승인 질문은 Y/N 만 확정한다
            if prompt.get("kind") == "choice":           # #1340 — 승인은 채팅 Y/N 만(선택지 창 제외)
                raise LedgerError("승인 질문은 선택지 창 답으로 확정하지 않는다 — 채팅으로 Y/N 을 받는다")
            want = {CONFIRM: 1, STOP: 2, FOLLOWUP: 0}[action]
            if option != want:
                raise LedgerError("승인 질문(Y/N): Y 는 1번+confirm, N 은 2번+stop, Y/N 이 아닌 답은 "
                                  "보기 없이 followup 으로 기록하고 다시 묻는다")
        elif option > 1 and divergence == NONE:
            raise LedgerError("대안 선택에는 추천안과의 차이를 기록한다")
        after = confidence_after(q["confidence"], divergence)
        line = f"확신도 {q['confidence']} → {after} · {DIVERGENCE[divergence]} — {reason}"
        status = {CONFIRM: "answered", FOLLOWUP: "followup_required", STOP: "stopped"}[action]
        lightweight = q.get("lightweight") if action == CONFIRM else None
        if lightweight is not None:
            if spec_content.strip() != lightweight["content"]:
                raise LedgerError("승인 질문에 등록한 스펙과 다르다 — 변경한 내용으로 다시 묻는다")
            numeric = re.fullmatch(r"(\d+)\s*(?:번)?[.!]?", user_answer.strip())
            if not option or (numeric and int(numeric[1]) != option):
                raise LedgerError("들어갈 절차를 사람의 선택과 일치하는 보기 번호로 확인한다")
            if option == 1:
                if divergence != NONE or on_lightweight is None:
                    raise LedgerError("경량 실행 범위의 변경은 다시 승인받아야 한다")
                # Redmine 전송 오류에서는 질문을 열린 채로 두어 동일 입력으로 안전하게 재시도한다.
                on_lightweight(q["id"], lightweight, line)
        q.update(status=status, answered_at=_now(), prompt_id=prompt_id, pick=option,
                 action=action, divergence=divergence, divergence_reason=reason, confidence_after=after)
        _save(root, data)
    result = {"ok": True, "status": status, "question_id": q["id"], "user_answer": user_answer,
              "note_line": line, "pick": option, "question": q["question"], "recommended": q["recommended"],
              "alternatives": list(q["alternatives"]), "action": action}
    if lightweight is not None and option == 1:
        result["lightweight_approval"] = q["id"]
    return result


# ── 답 판정 ──────────────────────────────────────────────────────────────────

def confidence_after(before: int, divergence: str) -> int:
    if divergence == NONE:
        return min(100, before + RAISE)
    if divergence == ADD:
        return max(0, before - 10)
    if divergence == REVISE:
        return before // 2
    return 0


def check_answer(issue_id, stage: str, user_answer: str, *, divergence: str = "", divergence_reason: str = "",
                 project: str = "", root=None, enabled=None, answer_context: dict | None = None,
                 spec_content: str = "", on_lightweight=None) -> dict | None:
    """관문이 켜진 프로젝트에서 질문, 실제 원문, LLM의 해석을 대조한다."""
    if enabled is None:
        enabled = gate_enabled(project)
    if not enabled:
        return None
    if not isinstance(answer_context, dict):
        raise LedgerError("현재 입력 ID와 답변 해석을 answer_context에 적는다")
    return assess_answer(default_root(project) if root is None else root, issue_id, stage, user_answer,
                         prompt_id=answer_context.get("prompt_id", ""), action=answer_context.get("action", ""),
                         option=answer_context.get("option", 0), divergence=divergence,
                         divergence_reason=divergence_reason,
                         spec_content=spec_content, on_lightweight=on_lightweight)


# ── 실패 장부 (③, T4) ─────────────────────────────────────────────────────────
# 공용 규칙 §1.1(「실패하면 보고하고 멈춘다」)과 `plan_start` 의 resume 이 부딪혔다(#1039 00:35): 판정에 실패
# 정보가 없어서 모델이 둘 중 하나를 골랐다. 여기 적힌 실패를 `plan_tools.start` 가 읽어 갈라 준다 —
# 실패 경로가 **이번 일감의 변경**(시작 리비전 이후 커밋 + 미커밋) 안이면 resume(고치고 계속), 밖이거나
# 경로를 모르면 stop(보고). [주의] 「미커밋만」으로 보면 00:35 사례(T1 에 커밋된 SKILL.md)가 stop 이 된다.

def record_check(root, issue_id, check: str, rc: int, *, paths=(), summary: str = "") -> dict:
    """검사 결과 한 건. rc 0 이면 같은 검사의 열린 실패를 닫고, 아니면 열린 실패로 남긴다(같은 검사는 교체)."""
    n = int(issue_id)
    name = _text(check, "검사 이름")
    if isinstance(rc, bool) or not isinstance(rc, int):
        raise LedgerError("rc 는 정수다")
    clean = sorted({str(x).strip().lstrip("./") for x in (paths or []) if str(x).strip()})
    with _locked(root):
        data = _load(root)
        closed = 0
        for f in data["failures"]:
            if f["issue_id"] == n and f["check"] == name and f["status"] == "open":
                f["status"] = "passed" if rc == 0 else "replaced"
                f["closed_at"] = _now()
                closed += 1
        if rc != 0:
            data["failures"].append({"id": uuid4().hex[:12], "issue_id": n, "check": name, "rc": rc,
                                     "paths": clean, "summary": (summary or "").strip()[:500], "at": _now(),
                                     "status": "open"})
        _save(root, data)
    return {"ok": True, "issue_id": n, "check": name, "rc": rc, "closed": closed, "open": rc != 0}


def open_failures(root, issue_id) -> list[dict]:
    with _locked(root):
        data = _load(root)
    return [dict(f) for f in data["failures"] if f["issue_id"] == int(issue_id) and f["status"] == "open"]


def split_failures(failures: list[dict], changed) -> tuple[list[dict], list[dict]]:
    """(이번 일감 변경 안의 실패, 그 밖의 실패). 경로가 없거나 변경 목록을 모르면(`changed=None`) 밖으로 친다."""
    if changed is None:
        return [], list(failures)
    changed = {str(c).strip().lstrip("./") for c in changed}
    own, foreign = [], []
    for f in failures:
        (own if f["paths"] and all(p in changed for p in f["paths"]) else foreign).append(f)
    return own, foreign


# ── 경량 실행 장부 (#1198 T2) ─────────────────────────────────────────────────
# 사용자 결정(2026-12-12, 결정 질문 05a0397b636c 1번): 경량 플랜의 T1·T2 는 헤드리스 서브 에이전트가 실행하고,
# 단계 전진(태스크 → 완료)은 그 태스크의 **최신 실행**에 사람의 결정(보완·재실행·다음)이 기록된 뒤에만 열린다.
# 「다음」은 통과한 실행에만 받는다. 실행 기록은 질문·입력과 같은 파일·잠금을 쓴다.
RUN_DECISIONS = ("보완", "재실행", "다음")
RUN_PASS, RUN_FAIL, RUN_OUT_OF_SCOPE = "통과", "실패", "범위 밖 중단"


def _trim_runs(runs: list) -> None:
    """실행 기록을 CAP 건으로 줄인다 — 일감·태스크마다 최신 실행은 지우지 않는다."""
    if len(runs) <= CAP:
        return
    latest = {}
    for item in runs:
        latest[(item.get("issue_id"), item.get("task"))] = item.get("id")
    keep = set(latest.values())
    excess = len(runs) - CAP
    out = []
    for item in runs:
        if excess and item.get("id") not in keep:
            excess -= 1
            continue
        out.append(item)
    runs[:] = out


def _latest(data: dict, issue_id: int, task_id: str) -> dict | None:
    return next((r for r in reversed(data["runs"]) if r["issue_id"] == issue_id and r["task"] == task_id), None)


def record_run(root, item: dict) -> dict:
    """경량 실행 한 건을 남긴다. `id`·`issue_id`·`task`·`status` 가 필요하다. 검토는 비운 채 들어간다."""
    if not isinstance(item, dict) or not item.get("id") or not item.get("task"):
        raise LedgerError("실행 기록에는 id·task 가 필요하다")
    if item.get("status") not in (RUN_PASS, RUN_FAIL, RUN_OUT_OF_SCOPE):
        raise LedgerError(f"모르는 실행 결과 {item.get('status')!r}")
    entry = {**item, "issue_id": int(item["issue_id"]), "at": item.get("at") or _now(), "review": None}
    with _locked(root):
        data = _load(root)
        if any(r["id"] == entry["id"] for r in data["runs"]):
            raise LedgerError(f"실행 {entry['id']} 가 이미 있다")
        data["runs"].append(entry)
        _save(root, data)
    return dict(entry)


def latest_run(root, issue_id, task_id: str) -> dict | None:
    """그 일감·태스크의 가장 최근 실행. 없으면 None."""
    with _locked(root):
        data = _load(root)
    got = _latest(data, int(issue_id), task_id)
    return dict(got) if got else None


def runs_of(root, issue_id) -> list[dict]:
    """그 일감의 실행 기록(오래된 것부터)."""
    with _locked(root):
        data = _load(root)
    return [dict(r) for r in data["runs"] if r["issue_id"] == int(issue_id)]


def review_run(root, issue_id, run_id: str, decision: str, user_answer: str, prompt_id: str, *,
               on_review=None) -> dict:
    """최신 실행에 사람의 결정을 남긴다. 거절이면 `LedgerError` — 아무것도 쓰지 않았다.

    `prompt_id` 는 입력 훅이 발급한 현재 턴의 ID이고, 그 원문이 `user_answer` 와 같아야 한다(앞뒤 공백 무시).
    `on_review(run, review)` 는 검증 뒤·저장 전에 부른다 — 예외가 나면 저장하지 않아 같은 입력으로 다시 부를 수 있다.
    """
    n = int(issue_id)
    if decision not in RUN_DECISIONS:
        raise LedgerError(f"결정은 {' · '.join(RUN_DECISIONS)} 중 하나다 — 받은 {decision!r}")
    answer = _text(user_answer, "사용자 답")
    with _locked(root):
        data = _load(root)
        run = next((r for r in data["runs"] if r["id"] == run_id and r["issue_id"] == n), None)
        if run is None:
            raise LedgerError(f"#{n} 에 실행 {run_id} 가 없다")
        latest = _latest(data, n, run["task"])
        if latest is not run:
            raise LedgerError(f"실행 {run_id} 는 {run['task']} 의 최신 실행이 아니다(최신 {latest['id']})")
        if run.get("review"):
            raise LedgerError(f"실행 {run_id} 는 이미 검토됐다({run['review']['decision']})")
        if decision == "다음" and run["status"] != RUN_PASS:
            raise LedgerError(f"실행 {run_id} 는 {run['status']} 이다 — 「다음」은 통과한 실행에만 받는다")
        prompt = _current_prompt(data, prompt_id)
        if prompt["text"].strip() != answer:
            raise LedgerError("사용자 답이 현재 턴의 실제 사용자 입력과 일치하지 않는다")
        if any((r.get("review") or {}).get("prompt_id") == prompt_id for r in data["runs"]):
            raise LedgerError("같은 턴의 사용자 입력으로 이미 다른 실행을 검토했다")
        review = {"decision": decision, "user_answer": answer, "prompt_id": prompt_id,
                  "session": prompt["session"], "at": _now()}
        if on_review is not None:
            on_review(dict(run), dict(review))
        run["review"] = review
        _save(root, data)
    return dict(run)


def stage_gate(root, issue_id, task_id: str) -> str:
    """경량 단계를 「완료」로 옮겨도 되면 "", 아니면 사유 문장."""
    run = latest_run(root, issue_id, task_id)
    if run is None:
        return (f"#{int(issue_id)} {task_id}: 경량 실행 기록이 없다 — master.lightweight_run run 으로 실행하고 "
                "사람의 결정(다음)을 받은 뒤 완료한다")
    review = run.get("review")
    if not review:
        return f"#{int(issue_id)} {task_id}: 최신 실행 {run['id']}({run['status']})을 아직 검토하지 않았다"
    if review["decision"] != "다음" or run["status"] != RUN_PASS:
        return (f"#{int(issue_id)} {task_id}: 최신 실행 {run['id']}({run['status']})의 결정이 "
                f"「{review['decision']}」이다 — 통과한 실행에 「다음」이 기록돼야 완료한다")
    return ""


# ── 멈춤 판정 (②, T5) ─────────────────────────────────────────────────────────
# #1039 00:27: plan_start 가 resume 을 줬는데 지휘자가 「재개했다」고 말하고 턴을 끝냈다. 막는 장치가 없었다.
# Stop 훅은 같은 세션의 미처리 인터뷰 답과 활성 작업의 resume/next를 함께 확인한다.
# [중요] 사유 문장은 사실만 적는다 — 훅 경로 글의 명령형은 주입으로 거부된다(CLAUDE.md). 무엇을 할지는 스킬이 말한다.
STOP_WORDS = ("멈춰", "멈추", "멈춤", "중단", "그만", "스톱", "stop", "보류", "마무리", "인수인계", "끝내", "기다려",
              "잠깐", "나중에")
MAX_BLOCKS = 3                                        # 같은 세션 연속 차단 상한 — 넘으면 통과시키고 기록한다


def stop_check(root, *, active_issue, verdict: dict | None, session: str = "") -> dict:
    """`{"block": bool, "reason": str, ...}`. 판정을 못 하면 막지 않는다(fail-open).

    `#1339` ④ — PreToolUse 가드가 최상위 예외로 통과시킨 기록(`guard_failures`) 중 이 세션 것이 아직 안 보였으면
    `guard_notice`·`guard_notice_ids` 로 싣는다. 막는 판정과는 무관하다.
    `#1343` R1121-56 — 실을 때는 표시하지 않는다. Stop 훅이 출력한 뒤 그 ID 를 `guard_seen` 으로 돌려줘야
    보인 것으로 적힌다 — 못 돌려주면 다음 Stop 에 다시 실린다.
    """
    got = _stop_check(root, active_issue=active_issue, verdict=verdict, session=session)
    try:
        notice, ids = _guard_notice(root, str(session or "")[:80])
    except Exception:                                   # noqa: BLE001 — 고지 실패가 계산한 판정을 지우지 않는다(R1121-57)
        notice, ids = "", []
    if notice:
        got["guard_notice"] = notice
        got["guard_notice_ids"] = ids
    return got


def _guard_row_id(r: dict) -> str:
    """가드 실패 기록의 ID — 옛 기록(id 없음)은 시각으로 대신한다."""
    return str(r.get("id") or r.get("at") or "")


def _guard_notice(root, session: str):
    """(고지 문장, 실린 기록 ID 목록) — 아직 안 보인 이 세션 기록. 읽기만 한다."""
    if not session:
        return "", []
    data = _load(root)
    rows = data.get("guard_failures")
    fresh = [r for r in rows if isinstance(r, dict) and r.get("session") == session and not r.get("shown")] \
        if isinstance(rows, list) else []
    if not fresh:
        return "", []
    lines = [f"{r.get('at', '')} {r.get('tool', '')} — {r.get('error', '')}" for r in fresh[-3:]]
    return (f"[AX 가드] PreToolUse 판정 실패로 통과시킨 도구 호출 {len(fresh)}건 — 장부 guard_failures: "
            + " · ".join(lines)), [_guard_row_id(r) for r in fresh]


def guard_seen(root, session: str, ids) -> int:
    """Stop 훅이 출력한 가드 실패 고지를 보인 것으로 적는다 — 적은 건수 (`#1343` R1121-56)."""
    session = str(session or "")[:80]
    want = {str(i) for i in (ids or []) if str(i)}
    if not session or not want:
        return 0
    with _locked(root):
        data = _load(root)
        rows = data.get("guard_failures") if isinstance(data.get("guard_failures"), list) else []
        hit = [r for r in rows if isinstance(r, dict) and r.get("session") == session and not r.get("shown")
               and _guard_row_id(r) in want]
        for r in hit:
            r["shown"] = True
        if hit:
            _save(root, data)
    return len(hit)


def _stop_check(root, *, active_issue, verdict: dict | None, session: str = "") -> dict:
    """멈춤 판정 본체 — `stop_check` 가 가드 실패 고지를 덧붙인다."""
    n = int(active_issue) if active_issue else None
    v = (verdict or {}).get("verdict", "")
    tasks = (verdict or {}).get("tasks") or []
    session = str(session or "")[:80]
    if not session and (n is None or v not in ("resume", "next")):
        return {"block": False, "reason": f"#{n} 판정 {v or '모름'}" if n else "활성 일감 없음"}
    with _locked(root):
        data = _load(root)
        last = next((p for p in reversed(data["prompts"]) if session and p.get("session") == session), None)
        question = next((q for q in reversed(data["questions"]) if session and q.get("session") == session), None)
        if question and question["status"] == "stopped" and last and question.get("prompt_id") == last["id"]:
            return {"block": False, "reason": f"#{question['issue_id']} 사용자 멈춤 지시"}
        # #1273 — 다음 질문을 등록해도 같은 일감의 앞 질문에 기록 안 된 답이 있으면 가려지지 않는다
        mine = [q for q in data["questions"]
                if question and q.get("session") == session and q["issue_id"] == question["issue_id"]]
        # 같은 단계에 뒤 질문(후속 질문)이 있으면 앞 질문은 그것으로 넘어갔다
        hidden = question and last and next(
            (q for i, q in reversed(list(enumerate(mine)))
             if q is not question and q["stage"] in GATED and q["status"] in ("open", "followup_required")
             and last["at"] > q["at"] and not any(o["stage"] == q["stage"] for o in mine[i + 1:])),
            None)
        if (not hidden and question and question["status"] == "open"
                and (last is None or last["at"] < question["at"])
                and (question["stage"] in GATED or question["issue_id"] == n)):
            return {"block": False, "reason": f"#{question['issue_id']} 답 대기 질문 {question['stage']}"}
        post = [r for r in data.get("post_e2e", []) if r.get("status") == "open"]
        if post and not hidden:                          # #1333 — 재기동 뒤 E2E 실패는 사람이 Y/N 으로 정리할 때까지 멈춘다
            reason = post_e2e_reason(post[0])
            blocks = data.setdefault("stop_blocks", {})
            key = session or "-"
            count = int(blocks.get(key, 0)) + 1
            if count > MAX_BLOCKS:
                blocks[key] = 0
                _save(root, data)
                return {"block": False, "reason": f"{reason} — 연속 차단 상한 {MAX_BLOCKS}(기록됨)", "overflow": True}
            blocks[key] = count
            _save(root, data)
            return {"block": True, "reason": f"{reason} ({count}/{MAX_BLOCKS})", "issue_id": post[0]["issue_id"],
                    "verdict": "post_e2e", "tasks": [], "session_bound": True}
        if hidden:
            question = hidden
        pending = (question and question["stage"] in GATED and last and last["at"] > question["at"]
                   and question["status"] in ("open", "followup_required"))
        if pending:
            n = question["issue_id"]
            text = last["text"].strip().casefold()
            # decision 은 진행 중 결정이라 일감 진행과 같은 부분 일치로 멈춤 지시를 본다(#1057).
            if (text in STOP_WORDS if question["stage"] != "decision"
                    else any(w in text for w in STOP_WORDS)):
                return {"block": False, "reason": f"#{n} 사용자 멈춤 지시"}
            v, tasks = "interview", []
            where = "결정 질문" if question["stage"] == "decision" else f"{question['stage']} 인터뷰"
            reason = f"[AX 멈춤 판정] #{n} {where}에 같은 세션의 미처리 답변이 있음"
        else:
            if n is None:
                return {"block": False, "reason": "활성 일감 없음"}
            if v not in ("resume", "next"):
                return {"block": False, "reason": f"#{n} 판정 {v or '모름'}"}
            if last and any(w in last["text"].casefold() for w in STOP_WORDS):
                return {"block": False, "reason": f"#{n} 사용자 멈춤 지시"}
            reason = (f"[AX 멈춤 판정] #{n} 일감 잠금 활성 · plan_start 판정 {v} · 대상 태스크 "
                      f"{', '.join(tasks) or '-'} · 답 대기 질문 없음 · 실패 장부 stop 아님 · 사용자 멈춤 지시 없음")
        blocks = data.setdefault("stop_blocks", {})
        key = session or "-"
        count = int(blocks.get(key, 0)) + 1
        if count > MAX_BLOCKS:
            blocks[key] = 0
            _save(root, data)
            return {"block": False, "reason": f"#{n} 연속 차단 상한 {MAX_BLOCKS} — 통과(기록됨)", "overflow": True}
        blocks[key] = count
        _save(root, data)
    return {"block": True, "reason": f"{reason} ({count}/{MAX_BLOCKS})", "issue_id": n,
            "verdict": v, "tasks": tasks, "session_bound": bool(pending)}


def record_post_e2e(root, issue_id, failed: list, *, occupant=None) -> dict:
    """`#1333` — 재기동 뒤 E2E 가 실패한 마감 일감을 적는다. 잠금·Redmine 은 바꾸지 않는다(사용자 결정 2026-12-19).

    같은 일감의 열린 기록이 있으면 새 기록으로 바꾼다(처리 중인 기록은 남긴다). 기록마다 `rid` 가 붙는다(`#1337`).
    정리는 사람이 Y/N 으로 답한 뒤 `claim_post_e2e` → `close_post_e2e`.
    """
    n = int(issue_id)
    item = {"rid": uuid4().hex[:12], "issue_id": n, "at": _now(), "status": "open",
            "occupant": int(occupant) if occupant else None, "steps": [],
            "failed": [{k: f.get(k) for k in ("id", "level", "command", "expect", "rc", "tail")} for f in failed]}
    with _locked(root):
        data = _load(root)
        rows = data.setdefault("post_e2e", [])
        rows[:] = [r for r in rows
                   if not (r.get("issue_id") == n and r.get("status") == "open" and not r.get("claim"))]
        rows.append(item)
        closed = [i for i, r in enumerate(rows) if r.get("status") != "open"]   # #1337 — 열린 기록은 남긴다
        drop = set(closed[:max(0, len(rows) - CAP)])
        rows[:] = [r for i, r in enumerate(rows) if i not in drop]
        _save(root, data)
    return item


def open_post_e2e(root) -> list[dict]:
    """열린 재기동 뒤 E2E 실패 기록(오래된 것부터)."""
    with _locked(root):
        return [dict(r) for r in _load(root).get("post_e2e", []) if r.get("status") == "open"]


def claim_post_e2e(root, rid: str, question_id: str) -> dict:
    """`#1337` — 열린 기록 하나를 승인 질문 하나에 묶는다(처리 권한).

    `#1362` — 다른 질문이 잡고 있어도 이 질문이 **더 늦게 등록**됐으면 넘겨받는다(사람이 다시 답한 것이다).
    더 이르거나 같은 시각·장부에 없는 질문이면 거절한다. 끝난 단계(`steps`)는 그대로 둔다.
    """
    with _locked(root):
        data = _load(root)
        row = next((r for r in data.get("post_e2e", []) if r.get("rid") == rid), None)
        if row is None or row.get("status") != "open":
            raise LedgerError(f"열린 재기동 뒤 E2E 실패 기록 {rid} 가 없다")
        held = row.get("claim")
        if held and held != question_id:
            ats = {q.get("id"): str(q.get("at") or "") for q in data["questions"]}
            if not (ats.get(question_id) and ats[question_id] > ats.get(held, "")):
                raise LedgerError(f"기록 {rid} 는 다른 승인 질문({held})이 처리 중이다")
            row.setdefault("claims", []).append({"from": held, "to": question_id, "at": _now()})
        row["claim"] = question_id
        row.setdefault("steps", [])
        _save(root, data)
        return dict(row)


def release_post_e2e(root, rid: str, question_id: str) -> bool:
    """`#1362` — 처리가 아무 단계도 남기지 못하고 실패했으면 그 질문의 claim 을 푼다. 단계가 있으면 그대로(재시도용)."""
    with _locked(root):
        data = _load(root)
        for r in data.get("post_e2e", []):
            if r.get("rid") == rid and r.get("status") == "open" and r.get("claim") == question_id:
                if r.get("steps"):
                    return False
                r.pop("claim", None)
                _save(root, data)
                return True
    return False


def reoccupy_post_e2e(root, rid: str, occupant) -> dict | None:
    """`#1362` — 점유 일감이 바뀌었다: 기록의 occupant 를 지금 값으로 바꾸고 바뀐 시각을 남긴다.

    그 시각 뒤에 등록된 post-e2e 승인만 이 기록에 쓰인다(`post_e2e._approval`). 잠금·일감은 건드리지 않는다.
    """
    with _locked(root):
        data = _load(root)
        for r in data.get("post_e2e", []):
            if r.get("rid") == rid and r.get("status") == "open":
                r.setdefault("occupants", []).append({"from": r.get("occupant"), "to": occupant, "at": _now()})
                r["occupant"] = int(occupant) if occupant else None
                r["occupant_at"] = r["occupants"][-1]["at"]
                _save(root, data)
                return dict(r)
    return None


def step_post_e2e(root, rid: str, step: str) -> None:
    """`#1337` — 처리 단계를 기록에 남긴다(재시도 때 끝난 단계를 건너뛴다)."""
    with _locked(root):
        data = _load(root)
        for r in data.get("post_e2e", []):
            if r.get("rid") == rid:
                r.setdefault("steps", []).append(step)
                _save(root, data)
                return


def consume_question(root, question_id: str, by: str) -> None:
    """`#1337` — 승인 질문을 한 번 쓰고 닫는다. 이미 쓴 질문이면 LedgerError."""
    with _locked(root):
        data = _load(root)
        q = next((x for x in data["questions"] if x.get("id") == question_id), None)
        if q is None:
            raise LedgerError(f"질문 {question_id} 가 장부에 없다")
        if q.get("consumed"):
            raise LedgerError(f"승인 질문 {question_id} 는 이미 쓰였다({q['consumed']}) — 다시 승인받는다")
        q["consumed"] = f"{by} {_now()}"
        _save(root, data)


def release_question(root, question_id: str) -> None:
    """쓰기가 실패했을 때 `consume_question` 을 되돌린다."""
    with _locked(root):
        data = _load(root)
        for q in data["questions"]:
            if q.get("id") == question_id:
                q.pop("consumed", None)
                _save(root, data)
                return


def close_post_e2e(root, issue_id, decision: str, *, question_id: str = "", rid: str = "") -> dict | None:
    """열린 기록을 닫는다(`decision` = yes|no). `rid` 를 주면 그 기록만. 없으면 None."""
    n = int(issue_id)
    with _locked(root):
        data = _load(root)
        for r in data.get("post_e2e", []):
            if r.get("issue_id") == n and r.get("status") == "open" and (not rid or r.get("rid") == rid):
                r.update(status="closed", decision=decision, question=question_id, closed_at=_now())
                _save(root, data)
                return dict(r)
    return None


def post_e2e_reason(row: dict) -> str:
    """멈춤 사유 — 사실만 싣는다(자동 경로 명령형 금지, CLAUDE.md)."""
    n, m = row["issue_id"], row.get("occupant")
    fails = " · ".join(f"{f['id']}[{f.get('level')}] rc={f.get('rc')} 기대 「{f.get('expect')}」"
                       for f in row.get("failed", [])) or "항목 미기록"
    where = (f"지금 점유 #{m} — #{m} 보류 후 #{n} 복귀 여부(Y/N) 답 대기" if m and m != n
             else f"점유 일감 없음 — #{n} 다시 열기 여부(Y/N) 답 대기")
    return f"[AX 마감 뒤 E2E 실패] #{n} 재기동 뒤 E2E 실패: {fails} · {where}"


def reset_stop_blocks(root, session: str = "") -> None:
    """사용자 입력이 들어오면 그 세션의 연속 차단 수를 0 으로."""
    with _locked(root):
        data = _load(root)
        blocks = data.setdefault("stop_blocks", {})
        if blocks.pop(str(session or "-")[:80], None) is not None:
            _save(root, data)
