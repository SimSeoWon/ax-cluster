"""건강도 경고 — 검색·발주·노드 티켓·플랜 진단에 붙는 확정 H 경고와 정적 의심 고지

`#1280` H8 분리. 경고 조회 실패는 검색·발주를 막지 않는다. 호출부는 이 모듈을 직접 쓴다(`#1285` — `health_check` 재노출 철거).
"""
from __future__ import annotations

import re
from pathlib import PurePosixPath

from . import diagnostic_store as store
from .context_search.paths import ProjectPaths
from .health_common import (SOURCE_PATH, STATIC_RULE_VERSION, _git, _same_content, _tree, in_scope, log, setting,
                            target_of)
from .health_marks import _suspected


SEARCH_WARNING_NOTE = "확정 오염 코드 — 패턴을 따라 쓰지 말 것"


def search_warnings(paths: ProjectPaths, files, *, git=_git) -> dict:
    """검색 결과에 붙일 **확정** H 경고 (`#1131`). 의심·오판은 싣지 않는다 — 확정은 사람만 한다.

    `files` 는 히트의 `file_id`(컨텍스트 MD, 예 `master/health_check.md` · `Source/X/Public/Foo.md`)다.
    Python 은 `stem.py`, C++ 은 헤더·구현을 묶은 대상(`target_of`)으로 잇는다. 디렉터리 단위 MD 는 잇지 못한다.
    사람이 확정한 대상이 없으면 git 을 읽지 않는다 — 검색마다 드는 비용은 진단 DB 읽기 하나다.
    [중요] 실패는 검색을 막지 않는다 — `health_warnings_error` 로 사유만 싣는다(절대경로 없음, 전문은 로그).
    """
    if isinstance(files, (str, bytes)):                     # `#1287` R716-1 — 글자로 쪼개지 않는다
        log(f"[주의] 검색 경고 입력 불일치 {paths.name} — 히트 목록이 아니라 문자열 하나다 · 경고 계산을 멈췄다")
        return {"health_warnings": [], "health_warnings_error": "입력 불일치: 히트 목록이 아니다 — 경고 계산을 멈췄다"}
    try:                                                     # `#1287` — 목록화도 실패를 검색으로 넘기지 않는다
        items = list(files or ())                             # `#1167` 반복자도 한 번만 읽고 목록으로 쓴다
    except Exception as e:                                   # noqa: BLE001
        log(f"검색 경고 입력 읽기 실패 {paths.name} — {type(e).__name__}: {e}")
        return {"health_warnings": [], "health_warnings_error": f"{type(e).__name__}: 저장된 진단을 읽지 못했다"}
    bad = [f for f in items if not isinstance(f, str) or not f]
    if bad:                                                  # `#1167` R662-1 — 오입력은 경고 계산을 멈추고 알린다
        log(f"[주의] 검색 경고 입력 불일치 {paths.name} — 문자열 아닌·빈 히트 {len(bad)}건 · 경고 계산을 멈췄다")
        return {"health_warnings": [],
                "health_warnings_error": f"입력 불일치: 문자열 아닌 히트 {len(bad)}건 — 경고 계산을 멈췄다"}
    try:
        accepted = {path for (path, _), m in store.marks(paths).items() if m["state"] == "accepted"}
        want: dict[str, list[str]] = {}
        for f in dict.fromkeys(items):
            stem = str(PurePosixPath(f).with_suffix(""))
            for t in {stem + ".py", target_of(stem + ".h")} & accepted:
                want.setdefault(t, []).append(f)
        if not want:
            return {"health_warnings": []}
        _, _, got = _suspected(paths, sorted(want), git)
        out = [{"file": f, "label": x["label"], "number": x["number"], "target": target,
                "unit": x["unit"] or target, "reason": x.get("detail", ""), "say": x["say"],
                "note": SEARCH_WARNING_NOTE}
               for target, record in sorted(got.items()) for x in record["findings"]
               if x["status"] == "accepted" for f in want[target]]
        log(f"검색 경고 {paths.name} · 히트 {len(items)} · 확정 대상 {len(want)} · 경고 {len(out)}")
        return {"health_warnings": out}
    except Exception as e:                                   # noqa: BLE001
        log(f"검색 경고 조회 실패 {paths.name} — {type(e).__name__}: {e}")
        return {"health_warnings": [], "health_warnings_error": f"{type(e).__name__}: 저장된 진단을 읽지 못했다"}


# ── 파견 지시문의 확정 H (`#1133`) — 자동 경로라 사실형으로만 쓴다(명령형은 주입 거부 실측, 리포트 60) ──
# [중요] 지휘자 지시문 문장은 명령줄로 나가므로 ASCII 다. 세션 1 런처(`session1_conductor.HEALTH_NOTE`)·
#    `runner.HEALTH_NOTE` 와 같은 틀이다 — 여기서는 데이터(`health_marks`)만 만든다.
LANE_NOTE_HEAD = "참고(AX 마스터 건강도 기록): 아래 대상에는 사람이 확정한 코드베이스 손상 기록이 있다 — 확정 오염 코드로 기록된 패턴이다."


def dispatch_warnings(paths: ProjectPaths, files) -> dict:
    """파견 대상 소스 파일의 확정 H — 검색 경고와 같은 판정(`search_warnings`)을 소스 경로에 쓴다."""
    return search_warnings(paths, files)


def lane_note(warnings) -> str:
    """lane 프롬프트 끝에 붙이는 한글 사실 블록. 확정이 없으면 빈 글 — 프롬프트 글자가 그대로다."""
    if not warnings:
        return ""
    rows = [f"- {w['label']} {w['file']}: {w['reason']}".rstrip(": ") for w in warnings]
    return "\n".join([LANE_NOTE_HEAD, *rows])


def health_marks(warnings) -> list[dict]:
    """지휘자 지시문용 데이터 — `[{file, label}]`. 명령줄 ASCII 계약에 안 맞는 경로는 뺀다."""
    out, seen = [], set()
    for w in warnings or ():
        key = (w["file"], w["label"])
        if key in seen or not all(s.isascii() for s in key):
            continue
        seen.add(key)
        out.append({"file": w["file"], "label": w["label"]})
    return out


# 경로 안의 <이름>을 먼저 토큰에 포함시켜, 그 뒤 파일명만 경고 대상으로 잡지 않는다.
# #1303 R675-1 — 닫히지 않은 < · 짝 없는 > 도 토큰에 묶어 그 토큰 전체를 뺀다.
_PATH_TOKEN_RE = re.compile(r"(?:[\w./<>-]|<[^<>\r\n]*>)+")
_PATH_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]*\.(?:py|h|hpp|cpp|cc|cs|ts|js)\b")


def plan_target_files(body: str) -> list[str]:
    """일감 본문 플랜의 대상 칸에서 소스 경로를 뽑는다(`#1133`). 플랜이 없거나 못 읽으면 빈 목록."""
    from . import plan_block as _PB
    try:
        plan = _PB.parse(body or "")
    except Exception:                                        # noqa: BLE001
        return []
    found = set()
    for task in plan.tasks if plan else ():
        for token in _PATH_TOKEN_RE.findall(task.target or ""):
            if "<" not in token and ">" not in token:
                found.update(_PATH_RE.findall(token))
    return sorted(found)


def ticket_warnings(body: str, *, resolve=None) -> dict:
    """노드 티켓 응답에 실을 확정 H — 플랜 대상 칸 파일 기준. 실패는 `health_warnings_error`(응답은 계속)."""
    files = plan_target_files(body)
    if not files:
        return {"health_warnings": []}
    try:
        if resolve is None:
            from .context_search.paths import resolve_mounted_only as resolve
        return search_warnings(resolve(), files)
    except Exception as e:                                   # noqa: BLE001
        print(f"[dispatch] [주의] 노드 티켓 건강도 경고 생략 — {type(e).__name__}", flush=True)
        return {"health_warnings": [], "health_warnings_error": f"{type(e).__name__}: 저장된 진단을 읽지 못했다"}


PLAN_NOTE = {"accepted": SEARCH_WARNING_NOTE, "open": "모델의 예측 — 확정 아님, 확정은 사람만"}   # `#1132` 플랜 진단 표지
STATIC_NOTE = "LLM 없는 1차 선별 — 확정 아님, 상세 검사 권함"
STATIC_LABELS = {"S1": "코드 양·복잡도", "S2": "불필요 주석", "S3": "레거시", "S4": "의존성", "S5": "중요도",
                 "S6": "중복", "S7": "린터 경고", "S8": "잦은 변경"}  # `#1321` hc-static:2


def _static_notice(paths: ProjectPaths, targets, git=_git) -> dict | None:
    """Return the stored static suspicion of `targets` for the plan notice (`#1211`).

    Read records only; never score here. Mark a record stale when the file
    changed after its static screening. Return None outside the static
    project or when no target has a static signal.
    """
    if paths.name != setting("STATIC_PROJECT"):
        return None
    got = store.latest_checked(paths, STATIC_RULE_VERSION)
    flagged = {t: got[t] for t in targets if got.get(t, {}).get("findings")}
    if not flagged:
        return None
    head = git(paths.repo, "rev-parse", "--verify", "HEAD^{commit}").strip()
    tree = _tree(paths, head, git)
    now = {t: tree[t] for t in flagged if t in tree}
    same = _same_content(paths, now, git)
    files = []
    for path, record in flagged.items():
        if path not in now:
            continue
        signals = [{"signal": f.get("signal", ""), "label": STATIC_LABELS.get(f.get("signal", ""), f.get("signal", "")),
                    "score": round(f.get("score", 0), 2), "detail": f.get("detail", "")}
                   for f in record["findings"]]
        files.append({"path": path, "score": round(sum(s["score"] for s in signals), 2), "signals": signals,
                      "revision": record["revision"][:12], "stale": not same(path, record["revision"])})
    if not files:
        return None
    files.sort(key=lambda x: (-x["score"], x["path"]))
    return {"summary": f"정적 1차 의심 {len(files)}개 (대상 {len(targets)}개 중)", "files": files,
            "note": STATIC_NOTE}


def preflight(paths: ProjectPaths, texts, *, git=_git) -> dict | None:
    """플랜 대상 칸(`texts`)에 적힌 기존 파일의 의심 기록과 검사가 필요한 파일. 대상이 없으면 None — 검사는 하지 않는다."""
    named = sorted({m.removeprefix("./") for t in texts for m in SOURCE_PATH.findall(t or "")})
    named = [n for n in named if in_scope(paths, n)]
    if not named:
        return None
    head, targets, got = _suspected(paths, sorted({target_of(n) for n in named}), git)
    if not targets:
        return None
    present = _tree(paths, head, git)                        # R644-8 — HEAD 에 있는 파일만 검사 대상으로
    need = [n for n in named if (t := target_of(n)) in targets and n in present.get(t, {})
            and (t not in got or got[t]["stale"])]
    files = [{**x, "findings": [{**f, "note": PLAN_NOTE.get(f["status"], "")} for f in x["findings"]
                                if f["status"] != "applied"]} for x in got.values()]
    files = [x for x in files if x["findings"]]
    out = {"summary": f"대상 {len(targets)}개 중 {len(got)}개 검사 기록 있음 · 의심 {sum(len(x['findings']) for x in files)}",
           "files": files, "need_check": need}
    static = _static_notice(paths, targets, git)     # `#1211` — 알리기만 한다. 전략 질문은 files 만 센다
    if static:
        out["static"] = static
    flagged = {x["path"] for x in static["files"]} if static else set()
    if need:
        shown = [f"{n} (정적 의심)" if target_of(n) in flagged else n for n in need]
        out["ask"] = f"검사 기록이 없거나 검사 뒤 바뀐 파일 {len(need)}개: {', '.join(shown)} — 검사할까요?"
        out["command"] = (f"AX_PROJECTS_ROOT={paths.root.parent} .venv/bin/python -m master.health_check run "
                          f"{paths.name} --paths {' '.join(need)}")
    log(f"착수 전 조회 {paths.name} @ {head[:12]} · {out['summary']} · 검사 필요 {len(need)}"
        + (f" · {static['summary']}" if static else ""))
    return out
