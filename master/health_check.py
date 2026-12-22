"""코드베이스 건강도 검사 실행기 (`#1103` · 기준 `#1111`, Root `#1097`) — 결과를 `diagnostic_store` 에 남긴다.

    python -m master.health_check run AXCluster --base <rev> [--rev <rev>] [--dry-run]
    python -m master.health_check run AXCluster --paths master/foo.py master/work
    python -m master.health_check find AXCluster "작업 큐"      # 주제로 검사할 대상 찾기 (LLM 0)
    python -m master.health_check run AXCluster --all           # 수치가 기준을 넘은 것 전체
    python -m master.health_check screen AXCluster             # 주간 목록 정적 선별 (LLM 0)
    python -m master.health_check screen-files AXCluster --rev <rev> --paths master/foo.py

목적은 엉망이 된 코드가 다른 에이전트의 컨텍스트를 오염시키는 것을 막는 것이다(사용자 2026-12-05). 결함 찾기는 리뷰의 일이다.

- 상용 LLM 이 파일과 클래스마다 망가진 정도를 0~1 로 예측한다. `SUSPECT_AT` 이상이면 「의심」이다. 확정은 사람만 한다.
- 크기·복잡도·중복·로그 같은 수치(`signals`)는 LLM 0 으로 재서 판단 근거로 함께 준다. 수치만으로 의심하지 않는다.
- LLM 순서는 agy → codex → claude(`llm_policy.next_lane(allow_local=False)`). 로컬 모델은 쓰지 않는다.
- 대상은 `config.yaml` `source:` 경계 안의 파이썬과 C++(`#1112`)이고 테스트는 뺀다. 내용은 대상 리비전의 커밋에서 읽는다.
  C++ 는 헤더와 구현이 한 대상이며 이름은 확장자를 뺀 경로다. 같은 부모를 둔 클래스의 함수 목록을 함께 주어 맡은 일이 겹치는지 본다.
- 판단 기준이 바뀌면 `RULE_VERSION` 이 바뀌고 예전 기록은 쓰지 않는다.
- 의심 대상마다 바뀌지 않는 H 번호가 있고, 사람이 확정·오판·고침을 정한다(`#1116`, `set_state`).
- 일부 실패를 전체 완료로 기록하지 않는다. 합성 Markdown·색인 입력은 건드리지 않는다(`#1101`).
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from . import diagnostic_store as store
from .context_synth import md as md_mod
from .context_search.paths import ProjectPaths, resolve_mounted_only
from .graph import db as graph_db, parse as cpp
from .health_common import (
    EXTS,
    SEARCH_LIMIT,
    SUSPECTED,
    SUSPECT_AT,
    CRITERIA,
    SIBLINGS,
    RULE_VERSION,  # 기준 값 — health_common.setting() 이 이 모듈에서 읽는다(검사가 바꿔 끼운다)
    STATIC_PROJECT,
    STATIC_RULE_VERSION,
    log,
    HealthError,
    _git,
    _texts,
    Scope,
    in_scope,
    target_of,
    _tree,
    _same_content,
)
from .health_metrics import (
    signals,
    worst_first,
)
from .health_marks import (
    _suspected,
    linked_status,
    report_linked,
)


def resolve_scope(paths: ProjectPaths, *, rev: str = "", base: str = "", only=(),
                  git=_git) -> Scope:
    if not base and not only:
        raise HealthError("범위가 없다 — --base <리비전> 또는 --paths 를 준다")
    repo = paths.repo
    revision = git(repo, "rev-parse", "--verify", f"{rev or 'HEAD'}^{{commit}}").strip()
    if base:
        base_sha = git(repo, "rev-parse", "--verify", f"{base}^{{commit}}").strip()
        # `#1292` R610-4 — -z: 한글 경로를 따옴표·이스케이프 없이 원래 이름으로 받는다
        # `#1292` R610-5 — --paths 를 함께 주면 그 경로 안의 변경만(교집합)
        fields = git(repo, "diff", "--name-status", "--no-renames", "-z", base_sha, revision,
                     "--", *only).split("\0")
        candidates, deleted = [], []
        for status, name in zip(fields[0::2], fields[1::2]):
            status = status.strip()
            if status.startswith("D"):
                if name.endswith(EXTS):
                    deleted.append(name)
            elif name:
                candidates.append(name)
        label = f"{base_sha[:12]}..{revision[:12]} 변경 파일" + (f" · 지정 경로 {' '.join(only)}" if only else "")
    else:
        base_sha, deleted = "", []
        listed = git(repo, "ls-tree", "-r", "--name-only", "-z", revision, "--", *only).split("\0")
        candidates = [n for n in listed if n]
        if not candidates:
            raise HealthError(f"지정한 경로가 리비전 {revision[:12]} 에 없다: {' '.join(only)}")
        label = f"지정 경로 {' '.join(only)} @ {revision[:12]} (기준 없음 — 그 밖은 미검사)"
    targets, excluded = set(), {}
    for name in sorted(set(candidates)):
        if in_scope(paths, name):
            targets.add(target_of(name))
        elif name.endswith(EXTS):
            excluded[name] = "검사 경계(source:) 밖이거나 테스트"
    return Scope(revision, base_sha, sorted(targets), excluded, sorted(deleted), label)


# ── 판정 (상용 LLM) ─────────────────────────────────────────────────────────


def build_prompt(path: str, files: dict, signals: list, siblings: dict | None = None) -> str:
    body = "\n".join(f"FILE: {name}\n" + "\n".join(f"{i:5d}| {l}" for i, l in enumerate(text.splitlines(), 1)) + "\n"
                     for name, text in files.items())
    measured = "\n".join(f"- line {m['line']}: {m['detail']}" for m in signals) or "- none"
    others = "\n".join(f"- {name}: {', '.join(methods)}" for name, methods in (siblings or {}).items())
    return (
        f"{CRITERIA}\n\n"
        "OUTPUT: a single JSON object and nothing else, no markdown fences:\n"
        '{"units": [{"name": "<class name, or empty for the whole target>", "score": <0.0-1.0>, "line": <int>,\n'
        '            "reason": "<one or two Korean sentences naming the code that causes the score>"}]}\n'
        "- Exactly one unit with an empty name for the whole target (all files below).\n"
        f"- Add a unit for a top-level class only when the class itself scores {SUSPECT_AT} or more.\n"
        "- line is a line of the first file.\n\n"
        f"MEASURED (evidence, not a verdict):\n{measured}\n\n"
        + (f"{SIBLINGS}\n{others}\n\n" if others else "")
        + f"TARGET: {path}\n{body}"
    )


def class_names(files: dict) -> set:
    return {name for path, text in files.items() for name in (
        (n.name for n in ast.parse(text).body if isinstance(n, ast.ClassDef)) if path.endswith(".py")
        else (c["name"] for c in cpp.parse_source(text)))}


# `#1136` — 이 부모만 공유하는 것은 형제 근거가 아니다(대부분의 클래스가 공유한다). 부모 목록이 완전히 같을 때만 형제다.
ENGINE_BASES = ("UObject", "AActor", "UActorComponent", "UUserWidget")


def siblings_of(paths: ProjectPaths, names: set, mismatched: list | None = None) -> dict:
    """같은 부모를 둔 C++ 클래스 → 선언한 함수. 클래스 지도(`graph`)가 없으면 빈 것이다.

    형제 = 부모 목록이 완전히 같은 클래스 ∪ 첫 부모(기반 클래스)가 같고 그 부모가 `ENGINE_BASES` 가 아닌 클래스
    (`#1136`). 인터페이스만 공유하는 것은 형제로 보지 않는다.
    `#1167` R671-2 — 부모 목록이 있는데 첫 부모(`parent`)가 비었거나 목록 첫 원소와 다른 클래스는 지도가 어긋난 것이다.
    그 클래스의 형제 비교는 멈추고(무관한 클래스를 형제로 묶지 않는다) 이름을 `mismatched` 에 담는다. 다른 클래스는 계속한다.
    """
    if not names or not graph_db.exists(paths):
        return {}
    conn = graph_db.connect(paths)
    try:
        bad = sorted(n for n, parent, pj in conn.execute(
            "SELECT name, parent, parents_json FROM classes WHERE name IN (SELECT value FROM json_each(?))"
            " AND parents_json != '[]'", (json.dumps(sorted(names)),)).fetchall()
            if not parent or (json.loads(pj or "[]") or [None])[0] != parent)
        if mismatched is not None:
            mismatched.extend(bad)
        names = set(names) - set(bad)
        if not names:
            return {}
        rows = conn.execute(
            """SELECT DISTINCT c.name, m.method_name FROM classes mine
                 JOIN classes c ON c.name != mine.name AND (
                      c.parents_json = mine.parents_json
                      OR (mine.parent != '' AND c.parent = mine.parent
                          AND mine.parent NOT IN (SELECT value FROM json_each(?))))
                 LEFT JOIN methods m ON m.class_name = c.name
                WHERE mine.name IN (SELECT value FROM json_each(?)) AND mine.parents_json != '[]'
                ORDER BY c.name, m.method_name""", (json.dumps(ENGINE_BASES), json.dumps(sorted(names)))).fetchall()
    finally:
        conn.close()
    out: dict = {}
    for name, method in rows:
        if name not in names:
            out.setdefault(name, []).extend([method] if method else [])
    return out


def _strip_fence(text: str) -> str:
    t = text.strip()
    m = re.match(r"^```[a-zA-Z]*\n(.*)\n```$", t, re.S)
    return m.group(1) if m else t


def parse_units(out: str, classes: set, family: str) -> list:
    """LLM 응답 → 파일·클래스별 예측. 형식이 틀리면 ValueError(그 응답은 버리고 다음 계열로)."""
    body = _strip_fence(out or "")
    start, end = body.find("{"), body.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("JSON 객체가 없다")
    items = json.loads(body[start:end + 1]).get("units")
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise ValueError("units 목록이 없다")
    names = [str(i.get("name")) for i in items]
    if names.count("") != 1 or len(set(names)) != len(names) or set(names) - classes - {""}:
        raise ValueError(f"대상 이름이 맞지 않는다: {names}")
    found = []
    for item in items:
        score, reason = item.get("score"), item.get("reason")
        if type(score) not in (int, float) or not 0 <= score <= 1:
            raise ValueError(f"score 가 0~1 수치가 아니다: {score!r}")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("reason 이 비었다")
        line = item.get("line")
        found.append({"unit": str(item["name"]), "score": score, "verdict": SUSPECTED if score >= SUSPECT_AT else "",
                      "line": line if type(line) is int and line > 0 else 1, "detail": reason.strip(),
                      "family": family})
    return found


def default_callers() -> dict:
    from . import layer2_verify as L2

    def codex(prompt):
        body, _events, why = L2.call_codex_why(prompt)
        return body, why

    return {"agy": L2.call_agy_why, "codex": codex, "claude": L2.call_claude_why}


CALL_LIMIT = "상용 LLM 시도 한도에 도달"
TIME_LIMIT = "건강도 검사 시간 예산 소진"


@dataclass
class CallBudget:
    remaining: int
    deadline: float

    def blocked(self) -> str:
        if self.remaining <= 0:
            return CALL_LIMIT
        if time.monotonic() >= self.deadline:
            return TIME_LIMIT
        return ""


def judge(path: str, files: dict, signals: list, callers: dict, *, siblings: dict | None = None,
          budget: CallBudget | None = None) -> tuple:
    """`(예측 목록, 실패 사유, 시도 목록)`. 예측 목록이 None 이면 그 파일은 실패다."""
    from .work import llm_policy
    attempts = []
    # `#1135` — 호출부가 주지 않은 계열은 「진 것」(excluded)이 아니라 「없는 것」(unavailable)이다.
    #    그래야 앞 계열이 한도 소진일 때 claude 가 열린다(배치: codex quota → claude).
    unavailable = set(llm_policy.CLOUD_LANES) - callers.keys() if budget is not None else ()
    prompt, classes = build_prompt(path, files, signals, siblings), class_names(files)
    while True:
        lane = llm_policy.next_lane(attempts, allow_local=False, unavailable=unavailable)
        if lane is None:
            tried = ", ".join(f"{a['lane']}={a['kind']}" for a in attempts) or "없음"
            return None, f"판정 계열 소진 ({tried})", attempts
        if budget is not None:
            if reason := budget.blocked():
                return None, reason, attempts
            budget.remaining -= 1
        t0 = time.monotonic()
        try:
            out, why = callers[lane](prompt)
        except Exception as e:      # 호출부 예외도 그 계열의 실패로 적고 다음 판정으로 간다
            out, why = None, f"{type(e).__name__}: {e}"
        sec = round(time.monotonic() - t0, 1)
        if not out:
            kind = llm_policy.classify_failure(why or "빈 응답")
            attempts.append({"lane": lane, "kind": kind, "why": (why or "빈 응답")[:300]})
            log(f"{path} — {lane} 실패({kind}, {sec}s): {(why or '빈 응답')[:160]}")
            continue
        try:
            found = parse_units(out, classes, lane)
        except (ValueError, json.JSONDecodeError) as e:
            attempts.append({"lane": lane, "kind": "format", "why": str(e)[:300]})
            log(f"{path} — {lane} 형식 위반({sec}s): {e}")
            continue
        attempts.append({"lane": lane, "kind": "success"})
        log(f"{path} — {lane} 예측 {max(f['score'] for f in found):g} ({sec}s)")
        return found, "", attempts


# ── 실행 ─────────────────────────────────────────────────────────────────────────


@dataclass
class Result:
    run_id: str
    revision: str
    rule_version: str
    scope: Scope
    checked: dict = field(default_factory=dict)
    failed: dict = field(default_factory=dict)
    deferred: dict = field(default_factory=dict)
    graph_mismatch: dict = field(default_factory=dict)    # `#1167` 대상 → 지도가 어긋나 형제 비교를 멈춘 클래스
    calls: list = field(default_factory=list)
    status: str = ""
    seconds: float = 0.0


def status_of(checked: dict, failed: dict) -> str:
    if checked and not failed:
        return "success"
    if checked and failed:
        return "partial"
    return "failed"


def run(paths: ProjectPaths, *, rev: str = "", base: str = "", only=(), dry_run: bool = False,
        callers: dict | None = None, run_id: str = "", git=_git) -> Result:
    scope = resolve_scope(paths, rev=rev, base=base, only=only, git=git)
    return run_scope(paths, scope, dry_run=dry_run, callers=callers, run_id=run_id, git=git)


def _static_blobs(paths: ProjectPaths, revision: str, git=_git) -> tuple[dict, set]:
    """Return the revision's reference blobs and its operating Python files."""
    from . import health_static

    blobs = {}
    for entry in git(paths.repo, "ls-tree", "-rz", "--full-tree", revision).split("\0"):
        meta, _, name = entry.partition("\t")
        if not meta.startswith(("100644 blob ", "100755 blob ")):
            continue
        if name.endswith(".py") or PurePosixPath(name).suffix in health_static.CONFIG_SUFFIXES:
            blobs[name] = meta.split()[-1]
    operating = {name for name in blobs if name.endswith(".py") and in_scope(paths, name)}
    return blobs, operating


def static_all(paths: ProjectPaths, revision: str, *, git=_git) -> list:
    """Return every operating Python file of the revision (`#1210`)."""
    return sorted(_static_blobs(paths, revision, git)[1])


def static_classes(paths: ProjectPaths, revision: str, names, *, git=_git) -> list:
    """Return the operating Python files defining a class with one of `names` (`#1210`).

    Match the name exactly and keep every file that defines it. Raise
    HealthError naming the classes that no operating file defines.
    """
    wanted = set(names)
    blobs, operating = _static_blobs(paths, revision, git)
    files = sorted(operating)
    texts = _texts(paths.repo, revision, files, blobs=blobs)
    found: dict = {name: set() for name in wanted}
    for path in files:
        try:
            tree = ast.parse(texts[path])
        except (SyntaxError, ValueError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name in wanted:
                found[node.name].add(path)
    missing = sorted(name for name, where in found.items() if not where)
    if missing:
        raise HealthError(f"운영 Python 에서 클래스를 찾지 못했다: {', '.join(missing)} "
                          f"(리비전 {revision[:12]} · 정확한 이름 일치)")
    return sorted(set().union(*found.values()))


def static_scores(paths: ProjectPaths, revision: str, targets=None, *, git=_git) -> dict:
    """Read the revision's reference files and score the selected Python targets."""
    from . import health_static

    blobs, operating = _static_blobs(paths, revision, git)
    selected = operating if targets is None else operating.intersection(targets)
    if not selected:
        return {}
    texts = _texts(paths.repo, revision, list(blobs), blobs=blobs)
    lint, lint_error = _lint(texts, selected)
    return health_static.score(texts, selected, operating=operating, lint=lint, lint_error=lint_error,
                               churn=_churn(paths, revision, git))


def _lint(texts: dict, selected) -> tuple:
    """Run pyflakes on the selected revision texts in a temporary tree (`#1321` S7).

    Return `({path: [finding]}, "")`, or `(None, reason)` when pyflakes could not run.
    """
    import tempfile

    from .work import pystatic

    names = sorted(selected)
    with tempfile.TemporaryDirectory(prefix="ax-hc-lint-") as tmp:
        root = Path(tmp)
        for name in names:
            dest = root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(texts[name], encoding="utf-8")
        try:
            found = pystatic._flakes(root, names, python=sys.executable, run=pystatic._default_run)
        except pystatic.StaticSetupError as e:
            log(f"정적 선별 S7 미측정 — {e}")
            return None, str(e)
    out: dict = {}
    for item in found:
        out.setdefault(item.get("file", ""), []).append(item)
    return out, ""


def _churn(paths: ProjectPaths, revision: str, git=_git) -> dict:
    """Return recent Python changes and the files that did not exist when the window began (`#1321` S8)."""
    from . import health_common

    days = health_common.CHURN_DAYS
    changes = {path: sum(a + r for _, a, r in rows)
               for path, rows in health_common.history(paths, revision, days, git=git).items()}
    end = int(git(paths.repo, "show", "-s", "--format=%ct", revision))
    start = git(paths.repo, "rev-list", "-1", "--first-parent", f"--before=@{end - days * health_common.DAY}",
                revision).strip()
    existed = set(git(paths.repo, "ls-tree", "-rz", "--name-only", start).split("\0")) if start else set()
    return {"days": days, "changes": changes, "new": set(changes) - existed}


def run_static(paths: ProjectPaths, revision: str, targets, *, label: str = "주간 변경 Python 파일",
               kind: str = "", git=_git) -> Result:
    """Store a static screening attempt with its own rule version.

    `kind` names a requested scope (`all`, `class`) in the run id (`#1210`).
    """
    scope = Scope(revision, "", list(targets), {}, [], label)
    rid = f"static-{kind + '-' if kind else ''}{uuid.uuid4().hex}"
    res = Result(rid, revision, STATIC_RULE_VERSION, scope)
    if not scope.targets:
        return res
    res.checked = static_scores(paths, revision, scope.targets, git=git)
    res.failed = {name: "파싱 실패 또는 리비전에 파일 없음"
                  for name in scope.targets if name not in res.checked}
    res.status = status_of(res.checked, res.failed)
    store.record(paths, store.Attempt(rid, revision, STATIC_RULE_VERSION, 1, res.status,
                                     checked=res.checked, failed=res.failed))
    return res


def run_scope(paths: ProjectPaths, scope: Scope, *, dry_run: bool = False, callers: dict | None = None,
              run_id: str = "", git=_git, budget: CallBudget | None = None) -> Result:
    """대상마다 기록하므로 중단돼도 끝난 것은 남는다."""
    version = RULE_VERSION
    rid = run_id or f"hc-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    res = Result(rid, scope.revision, version, scope)
    log(f"실행 {rid} · {paths.name} · {scope.label} · 대상 {len(scope.targets)} · 제외 "
        f"{len(scope.excluded)} · 삭제 {len(scope.deleted)} · rule_version {version}")
    if dry_run:
        return res
    t0 = time.monotonic()
    number = len(store.history(paths, rid))

    def save(checked, failed):
        nonlocal number
        number += 1
        res.checked.update(checked)
        res.failed.update(failed)
        store.record(paths, store.Attempt(rid, scope.revision, version, number, status_of(checked, failed),
                                          checked=checked, failed=failed, base_revision=scope.base))

    measured = signals(paths, scope.revision, git=git) if scope.targets else {}
    tree = _tree(paths, scope.revision, git)
    callers = callers if callers is not None else default_callers()
    from .work import usage
    with usage.sink(paths.usage_log, source="health_check", task_id=rid):
        for i, path in enumerate(scope.targets, 1):
            log(f"[{i}/{len(scope.targets)}] {path}")
            if path not in measured:
                save({}, {path: "파싱 실패"})
                continue
            files = _texts(paths.repo, scope.revision, list(tree[path]))
            mismatched: list = []
            siblings = {} if path.endswith(".py") else siblings_of(paths, class_names(files), mismatched)
            if mismatched:                               # `#1167` — 어긋난 지도로 형제를 묶지 않고 알린다
                res.graph_mismatch[path] = mismatched
                log(f"[주의] 그래프 불일치: {', '.join(mismatched)} — {path} 의 그 클래스 형제 비교를 멈췄다")
            found, why, attempts = judge(path, files, measured[path], callers, siblings=siblings, budget=budget)
            res.calls.extend({"path": path, **a} for a in attempts)
            if found is None:
                if budget is not None and why in (CALL_LIMIT, TIME_LIMIT):
                    res.deferred[path] = why
                else:
                    save({}, {path: why})
                continue
            save({path: found}, {})
    res.seconds = round(time.monotonic() - t0, 1)
    if not res.checked and not res.failed:
        if res.deferred:                                     # R634-5 — 예산 소진과 대상 0건을 가른다
            log(f"예산·시간 제한으로 대상 {len(res.deferred)}개 모두 이월 — 기록하지 않는다")
        else:
            log("검사 대상이 없다 — 기록하지 않는다")
        return res
    res.status = status_of(res.checked, res.failed)
    log(f"기록 {paths.diagnostic_db} · {res.status} · 검사 {len(res.checked)} · 실패 {len(res.failed)}")
    return res


def report(res: Result, *, dry_run: bool = False) -> str:
    s = res.scope
    lines = [f"실행 {res.run_id} · 리비전 {res.revision[:12]} · rule_version {res.rule_version}",
             f"범위: {s.label}",
             f"대상 {len(s.targets)} · 제외 {len(s.excluded)} · 삭제(기록 안 함) {len(s.deleted)}"]
    if dry_run:
        lines.append(f"[dry-run] 기록·LLM 호출 없음 · 예상 상용 호출 {len(s.targets)}회"
                     f"(파일당 1회, 실패 시 다음 계열로 최대 3회)")
        lines += [f"  - {p}" for p in s.targets]
        return "\n".join(lines)
    for path, found in sorted(res.checked.items(), key=lambda c: -max(f["score"] for f in c[1])):
        for f in found:
            lines.append(f"[{f['score']:g}]{f['verdict'] and ' ' + f['verdict']} {path}:{f['line']} "
                         f"{f['unit'] or '파일 전체'} · {f['family']} — {f['detail']}")
    for path, why in sorted(res.failed.items()):
        lines.append(f"[실패] {path} — {why}")
    for path, names in sorted(res.graph_mismatch.items()):   # `#1167`
        lines.append(f"[그래프 불일치] {path} — {', '.join(names)} 의 형제 비교를 멈췄다(클래스 지도 parent·parents_json 어긋남)")
    for path, why in sorted(s.excluded.items()):
        lines.append(f"[제외] {path} — {why}")
    fam: dict = {}
    for c in res.calls:
        fam[f"{c['lane']}={c['kind']}"] = fam.get(f"{c['lane']}={c['kind']}", 0) + 1
    lines.append(f"상태 {res.status or '기록 없음'} · {res.seconds}s · 호출 "
                 + (", ".join(f"{k} {v}" for k, v in sorted(fam.items())) or "0"))
    return "\n".join(lines)


def checked_unchanged(paths: ProjectPaths, targets, git=_git, rule_version: str | None = None) -> set:
    """이 규칙 버전으로 검사한 뒤 내용이 그대로인 대상(`#1137` — 주간 목록에서 다시 검사하지 않는다).

    `rule_version` 기본은 LLM 규칙(RULE_VERSION) · 정적 주간 경로는 STATIC_RULE_VERSION 을 준다(`#1215`).
    """
    got = store.latest_checked(paths, rule_version or RULE_VERSION)
    want = [t for t in targets if t in got]
    if not want:
        return set()
    head = git(paths.repo, "rev-parse", "--verify", "HEAD^{commit}").strip()
    now = _tree(paths, head, git)
    now = {t: now[t] for t in want if t in now}
    same = _same_content(paths, now, git)
    return {t for t in now if same(t, got[t]["revision"])}


# ── 즉시 검사의 대상 (`#1113`) — LLM 0 ─────────────────────────────────────────────


def related(paths: ProjectPaths, topic: str, tree) -> dict:
    """주제와 관련된 검사 대상 → 찾은 경로. 검색이 3분의 1 이상 찾은 온톨로지 도메인은 나머지 클래스도 넣는다."""
    from .context_search import search, search_log
    from .context_search.infer import membership
    from .ontology.collect import members_of
    with search_log.search_context(caller="health_check", task_type="health_check", llm_query=topic):
        hits = search.ContextSearch(paths).search(topic, limit=SEARCH_LIMIT)
    out = {}
    for hit in hits:
        # `#272` — 문서→소스는 머리말 `sources` 만 본다. 칸이 없으면 대응 불명이라 넣지 않는다.
        try:
            doc = (paths.context / hit.file_id).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        sources = md_mod.read_sources(doc) or []
        out.update({t: "검색" for t in map(target_of, sources) if t in tree})
    found = set(out)
    for domain in sorted(set(membership(paths).values())):
        files = {target_of(f) for f in members_of(paths, domain).values() if f} & tree.keys()
        if files and 3 * len(files & found) >= len(files):
            for t in sorted(files):
                out.setdefault(t, f"온톨로지 {domain}")
    return out


def find(paths: ProjectPaths, topic: str = "", *, git=_git) -> tuple:
    """`(리비전, 검사할 대상 → 파일들, 대상 → 찾은 경로, 이미 검사해 바뀌지 않은 대상)`. 주제가 없으면 수치가 기준을 넘은 것 전체."""
    head = git(paths.repo, "rev-parse", "--verify", "HEAD^{commit}").strip()
    tree = _tree(paths, head, git)
    why = related(paths, topic, tree) if topic else dict.fromkeys(worst_first(paths, head, git=git), "수치")
    _, _, got = _suspected(paths, list(why), git)
    fresh = {t: got[t] for t in why if t in got and not got[t]["stale"]}
    return head, {t: list(tree[t]) for t in why if t not in fresh}, why, fresh


def report_find(paths: ProjectPaths, topic: str, need: dict, why: dict, fresh: dict) -> str:
    lines = [f"{topic or '수치가 기준을 넘은 것 전체'} — 대상 {len(why)}개 · 검사할 것 {len(need)}개(예상 상용 호출 {len(need)}회)"
             f" · 검사 뒤 바뀌지 않은 것 {len(fresh)}개"]
    shown = list(need) if topic else list(need)[:20]
    lines += [f"{i:3d}. {t} — {why[t]}" for i, t in enumerate(shown, 1)]
    if len(shown) < len(need):
        lines.append(f"     외 {len(need) - len(shown)}개")
    for t, x in fresh.items():
        if x["findings"]:
            lines.append(f"이미 검사: {t} 의심 [{max(f['score'] for f in x['findings']):g}]")
    if need:
        args = "--paths " + " ".join(files[0] for files in need.values()) if topic else "--all"
        lines.append(f"검사 명령: AX_PROJECTS_ROOT={paths.root.parent} .venv/bin/python -m master.health_check run "
                     f"{paths.name} {args}")
    return "\n".join(lines)


def _screen(paths: ProjectPaths, *, screen_all: bool = False, classes=(), git=_git) -> Result:
    """Resolve the requested static scope and store its screening (`#1210`)."""
    if not screen_all and not classes:
        from .batch import health

        revision, targets = health.screening_input(paths)
        return run_static(paths, revision, targets, git=git)
    revision = git(paths.repo, "rev-parse", "--verify", "HEAD^{commit}").strip()
    if screen_all:
        return run_static(paths, revision, static_all(paths, revision, git=git),
                          label="운영 Python 전체", kind="all", git=git)
    targets = static_classes(paths, revision, classes, git=git)
    return run_static(paths, revision, targets, label=f"클래스 {', '.join(classes)}",
                      kind="class", git=git)


def _screen_files(paths: ProjectPaths, rev: str, names, *, git=_git) -> dict:
    """Score exact paths at a commit without writing diagnostic records."""
    revision = git(paths.repo, "rev-parse", "--verify", "--end-of-options", f"{rev}^{{commit}}").strip()
    checked = static_scores(paths, revision, names, git=git)
    unexamined = {}
    for name in sorted(set(names) - checked.keys()):
        if name.endswith(".py") and in_scope(paths, name):
            unexamined[name] = "파싱 실패 또는 리비전에 일반 파일 없음"
        else:
            unexamined[name] = "운영 Python 검사 범위 밖"
    return {"revision": revision, "rule_version": STATIC_RULE_VERSION,
            "checked": checked, "unexamined": unexamined}


def report_static(res: Result, *, limit: int = 0) -> str:
    """Summarize a static screening with suspects by total score (`limit` 0 = all)."""
    marked = sorted(((sum(f["score"] for f in found), path)
                     for path, found in res.checked.items() if found), key=lambda x: (-x[0], x[1]))
    lines = [f"정적 선별 {res.revision[:12]} · 범위 {res.scope.label} · 검사 {len(res.checked)} "
             f"· 의심 {len(marked)} · 실패 {len(res.failed)} · LLM 호출 0"]
    shown = marked[:limit] if limit else marked
    lines += [f"{i:3d}. {score:.2f} {path}" for i, (score, path) in enumerate(shown, 1)]
    if len(shown) < len(marked):
        lines.append(f"     외 {len(marked) - len(shown)}개")
    lines += [f"[실패] {name} — {why}" for name, why in sorted(res.failed.items())]
    return "\n".join(lines)


def main(argv=None, *, registry=None, callers: dict | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m master.health_check")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="범위를 검사해 diagnostics.db 에 기록한다")
    r.add_argument("project", help="마운트된 프로젝트 이름")
    r.add_argument("--rev", default="", help="대상 리비전(기본 트윈 소스 클론의 HEAD)")
    r.add_argument("--base", default="", help="이 리비전 이후 바뀐 파일만")
    r.add_argument("--paths", nargs="+", default=(), help="지정 파일·디렉터리(기준 없는 회차)")
    r.add_argument("--all", action="store_true", help="수치가 기준을 넘은 것 전체 — 이미 검사해 바뀌지 않은 것은 뺀다")
    r.add_argument("--run-id", default="", help="같은 실행의 재시도로 기록한다")
    r.add_argument("--dry-run", action="store_true", help="대상 수·예상 호출 수만 — 기록·LLM 0")
    f = sub.add_parser("find", help="검사할 대상과 예상 호출 수를 보인다 (LLM 0)")
    f.add_argument("project", help="마운트된 프로젝트 이름")
    f.add_argument("topic", nargs="?", default="", help="주제. 비우면 수치가 기준을 넘은 것 전체")
    static = sub.add_parser("screen", help="Python 정적 선별 (LLM 0) — 기본은 주간 변경 파일")
    static.add_argument("project", choices=[STATIC_PROJECT], help="마운트된 프로젝트 이름")
    reach = static.add_mutually_exclusive_group()
    reach.add_argument("--all", dest="screen_all", action="store_true", help="운영 Python 전체 (#1210)")
    reach.add_argument("--class", dest="classes", nargs="+", default=(), metavar="NAME",
                       help="이 이름의 클래스를 정의한 운영 Python 파일 — 정확한 이름 일치 (#1210)")
    files = sub.add_parser("screen-files", help="지정 파일을 읽기 전용으로 정적 선별 (JSON · LLM 호출 0)")
    files.add_argument("project", choices=[STATIC_PROJECT], help="마운트된 프로젝트 이름")
    files.add_argument("--rev", required=True, help="대상 커밋 리비전")
    files.add_argument("--paths", nargs="+", required=True, help="정확한 저장소 상대 파일 경로")
    linked = sub.add_parser("linked", help="일감에 연결된 확정 H 의 재검사 판정 (읽기 · LLM 0, #1282)")
    linked.add_argument("project", help="마운트된 프로젝트 이름")
    linked.add_argument("issue", type=int, help="Redmine 일감 번호")
    a = ap.parse_args(argv)
    # `#1298` R645-2·R647-2 — --all 은 범위를 스스로 정한다. 함께 준 범위 인자를 조용히 버리지 않고 거절한다
    if a.cmd == "run" and a.all:
        given = [flag for flag, value in (("--rev", a.rev), ("--base", a.base), ("--paths", a.paths)) if value]
        if given:
            r.error(f"--all 은 {', '.join(given)} 와 함께 쓸 수 없다 — 범위는 --all 하나로 정하거나 --all 을 뺀다")
    try:
        paths = resolve_mounted_only(a.project, registry=registry)
        if a.cmd == "find":
            _, need, why, fresh = find(paths, a.topic)
            print(report_find(paths, a.topic, need, why, fresh))
            return 0
        if a.cmd == "screen":
            res = _screen(paths, screen_all=a.screen_all, classes=a.classes)
            print(report_static(res, limit=20 if a.screen_all else 0))
            return int(bool(res.failed))
        if a.cmd == "screen-files":
            screening = _screen_files(paths, a.rev, a.paths)
            print(json.dumps(screening, ensure_ascii=False, indent=2))
            return int(bool(screening["unexamined"]))
        if a.cmd == "linked":
            res = linked_status(paths, a.issue)
            print(report_linked(res))
            return 0 if res["ok"] else 2
        if a.all:
            head, need, _, _ = find(paths)
            res = run_scope(paths, Scope(head, "", list(need), {}, [], "수치가 기준을 넘은 것 전체"),
                            dry_run=a.dry_run, run_id=a.run_id, callers=callers)
        else:
            res = run(paths, rev=a.rev, base=a.base, only=tuple(a.paths), dry_run=a.dry_run,
                      run_id=a.run_id, callers=callers)
    except Exception as e:
        print(f"[health] 거절: {e}", file=sys.stderr)
        return 2
    print(report(res, dry_run=a.dry_run))
    if a.dry_run or not res.status:
        return 0
    return 0 if res.status == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
