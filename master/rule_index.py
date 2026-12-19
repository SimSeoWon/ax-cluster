"""공용 지침 규칙 ↔ 강제 검사 색인 검사 (`#1328` · Root `#953`) — 계약 정본은 리포트 396 §4, 내용은 397.

색인 `docs/rule-index.yaml` 은 세 문서(`docs/orchestrator-rules.md` · `CLAUDE.md` · `AGENTS.md`)의 규칙마다
어느 검사가 강제하는지(또는 왜 판단 영역인지)를 적는다. 문서는 고치지 않는다 — 행이 문서별 「찾을 문구」(그 규칙
줄에 실제로 있는 짧은 원문, 한 문서에 줄이 여럿이면 목록)로 위치를 가리킨다. 이 검사가 색인과 문서·코드가 어긋나는 것을 막는다.

    K1  문서의 규칙 줄(굵게 시작하는 표 행·목록 줄) 중 어느 색인 문구와도 안 맞는 줄이 문서별 기준선보다 많다
    K2  check 가 가리키는 파일이 없거나 `경로:이름` 의 이름이 그 파일에 없다
    K3  색인 문구가 그 문서에서 사라졌다 — entry: both 행은 CLAUDE.md·AGENTS.md 양쪽에 문구가 있어야 한다
    K4  칸 누락 — layer 별 필수 칸(structural·static·behavioral → check · waived → decision ·
        judgment·unknown → reason) · id 중복 · 모르는 layer

[중요] 문서별 `baseline` 은 색인과 안 맞는 규칙 줄(규칙이 아닌 굵은 줄 포함)의 현재 수다. 줄면 낮춘다, 올리지 않는다.
[주의] 코드가 소유한 값(예: 작성 레인 순서)이 문서 문구와 다른 것은 이 검사가 보지 않는다 — 문구를 값 대신
정본 위치를 가리키는 한 줄로 바꾸는 것이 그 처방이다(리포트 396 S11 · 397 §5).

실행: .venv/bin/python -m master.rule_index [--all]   (--all = 기준선과 무관하게 안 맞는 규칙 줄을 전부 나열)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
INDEX = "docs/rule-index.yaml"
ENTRY_DOCS = ("CLAUDE.md", "AGENTS.md")
LAYERS = {
    "structural": "check", "static": "check", "behavioral": "check",
    "waived": "decision", "judgment": "reason", "unknown": "reason",
}
_LEAD = re.compile(r"^(?:[-|]\s*)?(?:(?:🔴|\[중요\]|\[주의\]|\[완료\])\s*)*\*\*")


class IndexError_(ValueError):
    """색인 파일을 읽지 못했다 — 사유 문장을 담는다."""


def _norm(s: str) -> str:
    return " ".join(str(s).split())


def load(root: Path = ROOT, path: str = INDEX) -> dict:
    """색인 YAML 을 읽는다. 형식이 어긋나면 `IndexError_`."""
    p = root / path
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        raise IndexError_(f"색인을 읽지 못했다 — {path}: {e}") from e
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list) \
            or not isinstance(data.get("docs"), dict):
        raise IndexError_(f"색인 형식 — {path} 에 docs(사전)·rules(목록)가 있어야 한다")
    return data


def rule_lines(text: str) -> list[tuple[int, str]]:
    """코드 펜스 밖에서 굵게 시작하는 표 행·목록 줄 (줄 번호, 원문)."""
    out, fence = [], False
    for n, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if s.startswith("```"):
            fence = not fence
            continue
        if fence or not (s.startswith("| ") or s.startswith("- ")):
            continue
        if _LEAD.match(s):
            out.append((n, s))
    return out


def _check_paths(check) -> list[str]:
    if isinstance(check, str):
        return [check]
    if isinstance(check, list):
        return [str(c) for c in check]
    return []


_FIX_NEED = {
    "check": "강제하는 검사 파일이나 정본 위치(경로 또는 경로:이름)를 적는다",
    "decision": "비강제를 정한 사용자 결정 출처(날짜·일감)를 적는다",
    "reason": "왜 코드로 가를 수 없는지(대화 맥락·의도·사람 판단) 적는다",
}


def _check_fields(r: dict, rid: str, seen: set[str], problems: list) -> str | None:
    """K4 — id·layer·layer 별 필수 칸. 필수 칸 이름(모르는 layer 면 None)을 돌려준다."""
    if not r.get("id"):
        problems.append(("K4", rid, "id 가 없다", "규칙 식별자를 적는다"))
    elif rid in seen:
        problems.append(("K4", rid, "id 가 중복이다", "식별자를 하나로 합치거나 바꾼다"))
    seen.add(rid)
    layer = r.get("layer")
    need = LAYERS.get(layer)
    if need is None:
        problems.append(("K4", rid, f"모르는 layer {layer!r}", "layer 를 " + "·".join(LAYERS) + " 중 하나로"))
    elif not r.get(need):
        problems.append(("K4", rid, f"layer {layer} 에 {need} 칸이 없다", _FIX_NEED[need]))
    return need


def _check_phrases(r: dict, rid: str, docs_cfg: dict, norm_texts: dict, phrases: dict, problems: list) -> None:
    """K3·K4 — 문서별 찾을 문구가 그 문서에 있는가, entry: both 면 두 진입 파일 모두에 있는가."""
    rdocs = r.get("docs")
    if not isinstance(rdocs, dict) or not rdocs:
        problems.append(("K4", rid, "docs 가 없다", "문서 경로: 찾을 문구 를 하나 이상 적는다"))
        rdocs = {}
    for doc, phrase in rdocs.items():
        if doc not in docs_cfg:
            problems.append(("K4", rid, f"색인 docs 목록에 없는 문서 {doc}", "머리의 docs 에 문서를 더하거나 경로를 고친다"))
            continue
        for ph in [_norm(p or "") for p in (phrase if isinstance(phrase, list) else [phrase])]:
            if not ph:
                problems.append(("K4", rid, f"{doc} 의 찾을 문구가 비었다", "그 규칙 줄의 짧은 원문을 적는다"))
                continue
            phrases[doc].append(ph)
            if doc in norm_texts and ph not in norm_texts[doc]:
                problems.append(("K3", rid, f"{doc} 에서 문구가 사라졌다: 「{ph}」",
                                 "규칙이 바뀌었으면 색인 문구를 새 원문으로, 지워졌으면 행을 지우거나 다른 문서로 옮긴다"))
    if r.get("entry") == "both":
        missing = [d for d in ENTRY_DOCS if d not in rdocs]
        if missing:
            problems.append(("K3", rid, "entry: both 인데 진입 파일 " + "·".join(missing) + " 에 문구가 없다",
                             "두 진입 파일은 각각 자족해야 한다 — 빠진 쪽에 규칙을 옮기고 색인 문구를 더한다"))


def _check_targets(check, rid: str, root: Path, problems: list) -> None:
    """K2 — check 의 파일과 `경로:이름` 의 이름이 아직 있는가."""
    for c in _check_paths(check):
        path, _, name = (s.strip() for s in c.partition(":"))
        f = root / path
        if not f.is_file():
            problems.append(("K2", rid, f"검사·정본 파일이 없다: {path}",
                             "검사를 되살리거나, 규칙이 바뀌었으면 행의 check 를 고친다"))
        elif name and not re.search(r"\b" + re.escape(name) + r"\b",
                                    f.read_text(encoding="utf-8", errors="replace")):
            problems.append(("K2", rid, f"{path} 에 이름 {name} 이 없다",
                             "이름이 바뀌었으면 check 를 고치고, 사라졌으면 강제가 사라진 것이다"))


def _check_unmatched(docs_cfg: dict, texts: dict, phrases: dict, problems: list) -> tuple[dict, dict]:
    """K1 — 어느 색인 문구와도 안 맞는 규칙 줄을 문서별 기준선과 견준다."""
    unmatched: dict[str, list[tuple[int, str]]] = {}
    lower: dict[str, int] = {}
    for doc, cfg in docs_cfg.items():
        if doc not in texts:
            continue
        base = int((cfg or {}).get("baseline", 0))
        miss = [(n, s) for n, s in rule_lines(texts[doc]) if not any(p in _norm(s) for p in phrases[doc])]
        unmatched[doc] = miss
        if len(miss) > base:
            problems.append(("K1", doc, f"색인과 안 맞는 규칙 줄 {len(miss)}개 > 기준선 {base}",
                             "새 규칙 줄이면 색인에 행을 더한다(판단 영역이면 layer: judgment + reason) · "
                             "규칙이 아닌 굵은 줄이면 사유를 남기고 baseline 을 올리지 말고 문구로 맞춘다"))
        elif len(miss) < base:
            lower[doc] = len(miss)
    return unmatched, lower


def check_index(data: dict, root: Path = ROOT) -> dict:
    """K1~K4 판정. 반환 {problems: [(K, 위치, 문장, 고칠 방향)], unmatched: {문서: [(줄, 원문)]}, lower: {문서: 수}}."""
    problems: list[tuple[str, str, str, str]] = []
    docs_cfg = data["docs"]
    texts: dict[str, str] = {}
    for doc in docs_cfg:
        try:
            texts[doc] = (root / doc).read_text(encoding="utf-8")
        except OSError as e:
            problems.append(("K3", doc, f"대상 문서를 못 읽었다: {e}", "색인 docs 의 경로를 고친다"))
    norm_texts = {d: _norm(t) for d, t in texts.items()}
    phrases: dict[str, list[str]] = {d: [] for d in docs_cfg}
    seen: set[str] = set()
    for i, r in enumerate(data["rules"]):
        if not isinstance(r, dict):
            problems.append(("K4", f"#{i + 1}", "행이 사전이 아니다", "id·docs·layer 칸을 가진 사전으로 쓴다"))
            continue
        rid = str(r.get("id") or f"#{i + 1}")
        need = _check_fields(r, rid, seen, problems)
        _check_phrases(r, rid, docs_cfg, norm_texts, phrases, problems)
        if need == "check" and r.get("check"):
            _check_targets(r["check"], rid, root, problems)
    unmatched, lower = _check_unmatched(docs_cfg, texts, phrases, problems)
    return {"problems": problems, "unmatched": unmatched, "lower": lower}


def render(res: dict, *, show_all: bool = False) -> str:
    lines = []
    for k, where, msg, fix in res["problems"]:
        lines.append(f"[차단] {k} {where} — {msg}\n       고칠 방향: {fix}")
    for doc, miss in res["unmatched"].items():
        k1 = any(p[0] == "K1" and p[1] == doc for p in res["problems"])
        if show_all or k1:
            for n, s in miss:
                lines.append(f"  {doc}:{n}  {s[:110]}")
    for doc, n in res["lower"].items():
        lines.append(f"[주의] {doc} 의 안 맞는 규칙 줄이 줄었다 — {INDEX} 의 baseline 을 {n} 로 낮춘다")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        data = load()
    except IndexError_ as e:
        print(f"FAIL rule_index: {e}")
        return 1
    res = check_index(data)
    out = render(res, show_all="--all" in argv)
    if out:
        print(out)
    n = len(res["problems"])
    print(f"{'OK' if n == 0 else 'FAIL'} rule_index: 규칙 {len(data['rules'])}행 · 위반 {n}건")
    return 0 if n == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
