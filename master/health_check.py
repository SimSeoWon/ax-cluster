"""코드베이스 건강도 검사 실행기 (`#1103`, Root `#1097`) — 결과를 `diagnostic_store` 에 남긴다.

    python -m master.health_check run AXCluster --base <rev> [--rev <rev>] [--no-llm] [--dry-run]
    python -m master.health_check run AXCluster --paths master/foo.py master/work

## 판정은 둘이고 무게가 다르다 (`#1098` 보고서 89–99행)

    구조 지표   LLM 0 · ast · 파일/클래스 크기 · 메서드 수 · 함수 복잡도 · 중복 블록 · 주석 비율
                → 측정값을 싣고 **「의심」만** 낸다. 지표는 의심·우선순위의 근거이지 확인 근거가 아니다.
    드리프트    상용 LLM 이 승인 규칙(`<트윈>/health_rules.yaml`)과 대조한다
                → 승인된 규칙 id 를 인용한 위반만 「확인」, 그 밖은 「의심」.

## LLM 순서 — 사용자 지시 2026-12-03: 제미나이 → 코덱스 → 클로드

`llm_policy.next_lane(allow_local=False)` 를 그대로 쓴다: agy 가 먼저, codex 는 agy 를 시도한 뒤,
claude 는 **앞 둘이 모두 quota** 일 때만 열린다. 로컬 모델은 판정에 쓰지 않는다(층2 실측 — 오탐).
상용 경로라 입력 크기·토큰 상한을 두지 않는다(`#823`).

## 범위와 기록

- 검사 대상은 `config.yaml` `source:` 경계 안의 `.py` 다. 내용은 작업 트리가 아니라 **대상 리비전의 커밋**
  에서 `git show` 로 읽는다(`#976` 과 같은 판단 — 같은 리비전이면 같은 입력).
- `rule_version` = 분석기 버전 + 규칙 파일 해시(+ `--no-llm` 이면 표지). 규칙이 바뀌면 이전 기록은
  `lookup` 에서 stale 로 보인다.
- 파일 하나라도 읽기·파싱·판정에 실패하면 그 파일은 `failed` 이고 시도 상태는 partial/failed 다 —
  일부 실패를 전체 완료로 기록하지 않는다.
- 합성 Markdown·색인 입력·재색인 지문은 건드리지 않는다(`#1101`) — 이 모듈은 `diagnostics.db` 에만 쓴다.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import io
import json
import re
import subprocess
import sys
import time
import tokenize
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from . import diagnostic_store as store
from .context_search.paths import ProjectPaths, resolve_mounted_only

ANALYZER_VERSION = "hc1"
RULES_FILE = "health_rules.yaml"
EXTS = (".py",)
RULE_ID = re.compile(r"^R\d+$")
PY_PATH = re.compile(r"[\w./-]+\.py\b", re.ASCII)

# 잠정 임계치 — 실측 뒤 별도 노드에서 확정한다. 바꾸면 ANALYZER_VERSION 을 올린다.
LIMITS = {
    "file_lines": 800,
    "class_lines": 400,
    "class_methods": 30,
    "function_lines": 120,
    "function_complexity": 15,
    "comment_ratio": 0.5,
}
DUP_WINDOW = 8          # 중복으로 볼 연속 정규화 줄 수
DUP_MIN_CHARS = 120     # 창 전체 글자 수가 이보다 적으면 중복으로 세지 않는다(import 묶음·괄호 줄)

CONFIRMED = "확인"
SUSPECTED = "의심"


def log(msg: str) -> None:
    print(f"[health] {msg}", file=sys.stderr, flush=True)


# ── 규칙 ─────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    description: str
    source: str


@dataclass(frozen=True)
class RuleSet:
    rules: tuple
    digest: str

    def ids(self) -> set:
        return {r.id for r in self.rules}

    def version(self, *, llm: bool = True) -> str:
        return f"{ANALYZER_VERSION}:{self.digest}" + ("" if llm else ":nollm")


class HealthError(Exception):
    """사용자에게 보일 거절·설정 오류."""


def load_rules(path: Path) -> RuleSet:
    import yaml
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise HealthError(f"규칙 파일이 없다: {path} — 승인된 규칙 없이 검사하지 않는다") from None
    data = yaml.safe_load(raw.decode("utf-8")) or {}
    items = data.get("rules") if isinstance(data, dict) else None
    if not isinstance(items, list) or not items:
        raise HealthError(f"규칙 파일에 rules 목록이 없다: {path}")
    rules, seen = [], set()
    for i, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise HealthError(f"규칙 {i}번이 매핑이 아니다")
        vals = {k: item.get(k) for k in ("id", "title", "description", "source")}
        empty = [k for k, v in vals.items() if not isinstance(v, str) or not v.strip()]
        if empty:
            raise HealthError(f"규칙 {i}번에 빈 칸: {', '.join(empty)}")
        rid = vals["id"].strip()
        if not RULE_ID.match(rid):
            raise HealthError(f"규칙 id 형식이 R<숫자> 가 아니다: {rid}")
        if rid in seen:
            raise HealthError(f"규칙 id 중복: {rid}")
        seen.add(rid)
        rules.append(Rule(rid, vals["title"].strip(), " ".join(vals["description"].split()),
                          vals["source"].strip()))
    return RuleSet(tuple(rules), hashlib.sha256(raw).hexdigest()[:16])


# ── 범위 ─────────────────────────────────────────────────────────────────────────


def _git(repo: Path, *args: str) -> str:
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if p.returncode != 0:
        raise HealthError(f"git {' '.join(args)} 실패: {p.stderr.strip()}")
    return p.stdout


@dataclass
class Scope:
    revision: str
    base: str
    targets: list
    excluded: dict          # 범위에 걸렸지만 검사 경계 밖인 파일 → 사유
    deleted: list           # base..rev 사이에 지워진 .py (기록 대상 아님 — 보고만)
    label: str


def resolve_scope(paths: ProjectPaths, *, rev: str = "", base: str = "", only=(),
                  git=_git) -> Scope:
    if not base and not only:
        raise HealthError("범위가 없다 — --base <리비전> 또는 --paths 를 준다")
    repo = paths.repo
    revision = git(repo, "rev-parse", "--verify", f"{rev or 'HEAD'}^{{commit}}").strip()
    if base:
        base_sha = git(repo, "rev-parse", "--verify", f"{base}^{{commit}}").strip()
        names = git(repo, "diff", "--name-status", "--no-renames", base_sha, revision).splitlines()
        candidates, deleted = [], []
        for line in names:
            status, _, name = line.partition("\t")
            if status.startswith("D"):
                if name.endswith(EXTS):
                    deleted.append(name)
            elif name:
                candidates.append(name)
        label = f"{base_sha[:12]}..{revision[:12]} 변경 파일"
    else:
        base_sha, deleted = "", []
        listed = git(repo, "ls-tree", "-r", "--name-only", revision, "--", *only).splitlines()
        candidates = [n for n in listed if n]
        if not candidates:
            raise HealthError(f"지정한 경로가 리비전 {revision[:12]} 에 없다: {' '.join(only)}")
        label = f"지정 경로 {' '.join(only)} @ {revision[:12]} (기준 없음 — 그 밖은 미검사)"
    targets, excluded = [], {}
    for name in sorted(set(candidates)):
        if paths.scope.contains(name, exts=EXTS) and name.endswith(EXTS):
            targets.append(name)
        elif name.endswith(EXTS):
            excluded[name] = "검사 경계(source:) 밖"
    return Scope(revision, base_sha, targets, excluded, sorted(deleted), label)


# ── 구조 지표 (LLM 0) ──────────────────────────────────────────────────────────────


def _complexity(node: ast.AST) -> int:
    n = 1
    for sub in ast.walk(node):
        if sub is not node and isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef,
                                                ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(sub, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.IfExp,
                            ast.ExceptHandler, ast.Assert)):
            n += 1
        elif isinstance(sub, ast.BoolOp):
            n += len(sub.values) - 1
        elif isinstance(sub, ast.comprehension):
            n += 1 + len(sub.ifs)
        elif isinstance(sub, ast.match_case):
            n += 1
    return n


def _span(node: ast.AST) -> int:
    return (getattr(node, "end_lineno", node.lineno) or node.lineno) - node.lineno + 1


def _metric(name: str, value, line: int, detail: str) -> dict:
    return {"kind": "metric", "verdict": SUSPECTED, "metric": name, "value": value,
            "threshold": LIMITS.get(name), "line": line, "detail": detail}


def _comment_lines(text: str, tree: ast.AST) -> int:
    lines = set()
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == tokenize.COMMENT:
            lines.add(tok.start[0])
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None)
            if body and isinstance(body[0], ast.Expr) and isinstance(
                    getattr(body[0], "value", None), ast.Constant) and isinstance(body[0].value.value, str):
                lines.update(range(body[0].lineno, (body[0].end_lineno or body[0].lineno) + 1))
    return len(lines)


def metrics(text: str) -> list:
    """파일 하나의 구조 지표 위반. 파싱할 수 없으면 SyntaxError 를 그대로 올린다."""
    tree = ast.parse(text)
    out = []
    code_lines = [l for l in text.splitlines() if l.strip()]
    total = len(code_lines)
    if total > LIMITS["file_lines"]:
        out.append(_metric("file_lines", total, 1, f"비어 있지 않은 줄 {total}"))
    if total:
        ratio = round(_comment_lines(text, tree) / total, 3)
        if ratio > LIMITS["comment_ratio"]:
            out.append(_metric("comment_ratio", ratio, 1, f"주석·docstring 줄 비율 {ratio}"))
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            span = _span(node)
            methods = sum(isinstance(b, (ast.FunctionDef, ast.AsyncFunctionDef)) for b in node.body)
            if span > LIMITS["class_lines"]:
                out.append(_metric("class_lines", span, node.lineno, f"클래스 {node.name} {span}줄"))
            if methods > LIMITS["class_methods"]:
                out.append(_metric("class_methods", methods, node.lineno,
                                   f"클래스 {node.name} 메서드 {methods}개"))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            span = _span(node)
            cc = _complexity(node)
            if span > LIMITS["function_lines"]:
                out.append(_metric("function_lines", span, node.lineno, f"함수 {node.name} {span}줄"))
            if cc > LIMITS["function_complexity"]:
                out.append(_metric("function_complexity", cc, node.lineno,
                                   f"함수 {node.name} 분기 복잡도 {cc}"))
    return out


def _windows(text: str):
    norm = []
    for no, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if s and not s.startswith("#"):
            norm.append((no, " ".join(s.split())))
    for i in range(len(norm) - DUP_WINDOW + 1):
        chunk = norm[i:i + DUP_WINDOW]
        body = "\n".join(t for _, t in chunk)
        if len(body) >= DUP_MIN_CHARS:
            yield chunk[0][0], hashlib.sha1(body.encode()).hexdigest()


def duplicates(texts: dict) -> dict:
    """범위 안 파일들 사이·안의 중복 블록 → {파일: [지표]}. 겹치는 창은 첫 줄 하나로 묶는다."""
    seen: dict = {}
    for path, text in texts.items():
        for line, h in _windows(text):
            seen.setdefault(h, []).append((path, line))
    found: dict = {}
    for places in seen.values():
        if len(places) < 2:
            continue
        for path, line in places:
            others = [f"{p}:{l}" for p, l in places if (p, l) != (path, line)]
            found.setdefault(path, {}).setdefault(line, others)
    out = {}
    for path, lines in found.items():
        merged, last = [], -10 ** 9
        for line in sorted(lines):
            if line - last >= DUP_WINDOW:
                merged.append(_metric("duplicate_block", DUP_WINDOW, line,
                                      f"{DUP_WINDOW}줄 이상 같은 블록 — 다른 위치 {', '.join(lines[line][:3])}"))
            last = line
        out[path] = merged
    return out


# ── 드리프트 판정 (상용 LLM) ─────────────────────────────────────────────────────────


def build_prompt(path: str, text: str, rules: RuleSet) -> str:
    rule_lines = "\n".join(f"- {r.id}: {r.title}\n  {r.description}" for r in rules.rules)
    numbered = "\n".join(f"{i:5d}| {l}" for i, l in enumerate(text.splitlines(), 1))
    return (
        "You review one Python source file of this repository for architecture drift against the\n"
        "approved project rules below. Report only concrete places in THIS file.\n\n"
        "APPROVED RULES:\n" + rule_lines + "\n\n"
        "OUTPUT: a single JSON object and nothing else, no markdown fences:\n"
        '{"findings": [{"rule": "<rule id or empty>", "line": <int>, "evidence": "<code excerpt>",\n'
        '               "reason": "<why, Korean allowed>"}]}\n'
        "- Use a rule id only when the code at that line clearly violates that approved rule.\n"
        "- A structural concern that matches no rule goes with an empty rule id.\n"
        '- No problems found: {"findings": []}\n\n'
        f"FILE: {path}\n{numbered}\n"
    )


def _strip_fence(text: str) -> str:
    t = text.strip()
    m = re.match(r"^```[a-zA-Z]*\n(.*)\n```$", t, re.S)
    return m.group(1) if m else t


def parse_findings(out: str, rules: RuleSet, family: str, nlines: int) -> list:
    """LLM 응답 → 판정 목록. 형식이 틀리면 ValueError(그 응답은 버리고 다음 계열로)."""
    text = _strip_fence(out or "")
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("JSON 객체가 없다")
    data = json.loads(text[start:end + 1])
    items = data.get("findings") if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise ValueError("findings 목록이 없다")
    found = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("findings 항목이 객체가 아니다")
        rule = str(item.get("rule") or "").strip()
        try:
            line = int(item.get("line") or 0)
        except (TypeError, ValueError):
            line = 0
        known = rule in rules.ids()
        found.append({
            "kind": "drift",
            "verdict": CONFIRMED if known and 1 <= line <= nlines else SUSPECTED,
            "rule": rule if known else "",
            "cited": rule if rule and not known else "",
            "line": line,
            "evidence": str(item.get("evidence") or "")[:400],
            "detail": str(item.get("reason") or ""),
            "family": family,
        })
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


def judge(path: str, text: str, rules: RuleSet, callers: dict, *, budget: CallBudget | None = None) -> tuple:
    """`(판정 목록, 실패 사유, 시도 목록)`. 판정 목록이 None 이면 그 파일은 실패다."""
    from .work import llm_policy
    attempts = []
    excluded = set(llm_policy.CLOUD_LANES) - callers.keys() if budget is not None else ()
    prompt = build_prompt(path, text, rules)
    nlines = len(text.splitlines())
    while True:
        lane = llm_policy.next_lane(attempts, allow_local=False, excluded=excluded)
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
            found = parse_findings(out, rules, lane, nlines)
        except (ValueError, json.JSONDecodeError) as e:
            attempts.append({"lane": lane, "kind": "format", "why": str(e)[:300]})
            log(f"{path} — {lane} 형식 위반({sec}s): {e}")
            continue
        attempts.append({"lane": lane, "kind": "success"})
        log(f"{path} — {lane} 판정 {len(found)}건 ({sec}s)")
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
    calls: list = field(default_factory=list)
    status: str = ""
    recorded: bool | None = None
    seconds: float = 0.0


def status_of(checked: dict, failed: dict) -> str:
    if checked and not failed:
        return "success"
    if checked and failed:
        return "partial"
    return "failed"


def run(paths: ProjectPaths, *, rev: str = "", base: str = "", only=(), llm: bool = True,
        dry_run: bool = False, callers: dict | None = None, run_id: str = "",
        git=_git, record=True) -> Result:
    rules = load_rules(paths.root / RULES_FILE)
    scope = resolve_scope(paths, rev=rev, base=base, only=only, git=git)
    return run_scope(paths, scope, rules, llm=llm, dry_run=dry_run, callers=callers,
                     run_id=run_id, git=git, record=record)


def run_scope(paths: ProjectPaths, scope: Scope, rules: RuleSet, *, llm: bool = True,
              dry_run: bool = False, callers: dict | None = None, run_id: str = "",
              git=_git, record: bool = True, budget: CallBudget | None = None) -> Result:
    """예산이 있는 배치는 파일마다 기록하여 서비스 중단 뒤에 이어갈 수 있다."""
    version = rules.version(llm=llm)
    rid = run_id or f"hc-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    res = Result(rid, scope.revision, version, scope)
    log(f"실행 {rid} · {paths.name} · {scope.label} · 대상 {len(scope.targets)} · 제외 "
        f"{len(scope.excluded)} · 삭제 {len(scope.deleted)} · rule_version {version}")
    if dry_run:
        return res
    t0 = time.monotonic()
    number = len(store.history(paths, rid)) if record and budget is not None else 0

    def save(checked, failed, excluded):
        nonlocal number
        number += 1
        state = status_of(checked, failed)
        attempt = store.Attempt(rid, scope.revision, version, number, state, checked=checked,
                                failed=failed, excluded=excluded, base_revision=scope.base)
        res.recorded = store.record(paths, attempt)
        log(f"기록 {paths.diagnostic_db} · 시도 {number} · {state} · "
            f"{'새로 기록' if res.recorded else '이미 같은 기록이 있다'}")

    def fail(path, reason):
        res.failed[path] = reason
        if record and budget is not None:
            save({}, {path: reason}, {})

    texts = {}
    for path in scope.targets:
        try:
            texts[path] = git(paths.repo, "show", f"{scope.revision}:{path}")
        except HealthError as e:
            fail(path, f"읽기 실패: {e}")
    dups = duplicates(texts)
    callers = callers if callers is not None else (default_callers() if llm else {})
    from .work import usage
    with usage.sink(paths.usage_log, source="health_check", task_id=rid):
        for i, (path, text) in enumerate(texts.items(), 1):
            log(f"[{i}/{len(texts)}] {path}")
            try:
                found = metrics(text) + dups.get(path, [])
            except SyntaxError as e:
                fail(path, f"파싱 실패: {e.msg} (줄 {e.lineno})")
                continue
            if llm:
                drift, why, attempts = judge(path, text, rules, callers, budget=budget)
                res.calls.extend({"path": path, **a} for a in attempts)
                if drift is None:
                    if budget is not None and why in (CALL_LIMIT, TIME_LIMIT):
                        res.deferred[path] = why
                    else:
                        fail(path, why)
                    continue
                found += drift
            res.checked[path] = sorted(found, key=lambda f: (f.get("line") or 0, f["kind"]))
            if record and budget is not None:
                save({path: res.checked[path]}, {}, {})
    res.seconds = round(time.monotonic() - t0, 1)
    if not res.checked and not res.failed:
        log("검사 대상이 없다 — 기록하지 않는다")
        return res
    res.status = status_of(res.checked, res.failed)
    if record and budget is None:
        number = len(store.history(paths, rid))
        save(res.checked, res.failed, scope.excluded)
    return res


def report(res: Result, *, dry_run: bool = False, llm: bool = True) -> str:
    s = res.scope
    lines = [f"실행 {res.run_id} · 리비전 {res.revision[:12]} · rule_version {res.rule_version}",
             f"범위: {s.label}",
             f"대상 {len(s.targets)} · 제외 {len(s.excluded)} · 삭제(기록 안 함) {len(s.deleted)}"]
    if dry_run:
        lines.append(f"[dry-run] 기록·LLM 호출 없음 · 예상 상용 호출 {len(s.targets) if llm else 0}회"
                     f"(파일당 1회, 실패 시 다음 계열로 최대 3회)")
        lines += [f"  - {p}" for p in s.targets]
        return "\n".join(lines)
    for path in sorted(res.checked):
        fs = res.checked[path]
        conf = sum(f["verdict"] == CONFIRMED for f in fs)
        lines.append(f"[확인 {conf} · 의심 {len(fs) - conf}] {path}" if fs else f"[미발견] {path}")
        for f in fs:
            where = f"{path}:{f.get('line') or '?'}"
            tag = f.get("rule") or f.get("metric") or "drift"
            fam = f" · {f['family']}" if f.get("family") else ""
            lines.append(f"    {f['verdict']} {tag}{fam} {where} — {f.get('detail', '')[:160]}")
    for path, why in sorted(res.failed.items()):
        lines.append(f"[실패] {path} — {why}")
    for path, why in sorted(s.excluded.items()):
        lines.append(f"[제외] {path} — {why}")
    fam: dict = {}
    for c in res.calls:
        fam[f"{c['lane']}={c['kind']}"] = fam.get(f"{c['lane']}={c['kind']}", 0) + 1
    lines.append(f"상태 {res.status or '기록 없음'} · {res.seconds}s · 호출 "
                 + (", ".join(f"{k} {v}" for k, v in sorted(fam.items())) or "0"))
    return "\n".join(lines)


# ── 착수 전 조회 (`#1106`) — LLM 0 · 기록 0 ─────────────────────────────────────────


def _blobs(repo: Path, rev: str, targets: list, git=_git) -> dict:
    """리비전의 파일 → blob. 리비전이 저장소에 없으면 빈 것(그 기록은 오래됨으로 남는다)."""
    try:
        rows = git(repo, "ls-tree", "-r", rev, "--", *targets).splitlines()
    except HealthError as e:
        log(f"착수 전 조회: {rev[:12]} 를 읽지 못했다 — {e}")
        return {}
    return {name: meta.split()[2] for meta, _, name in (r.partition("\t") for r in rows)}


def _same_content(repo: Path, now: dict, git=_git):
    """`same(대상, 리비전)` — 그 리비전의 파일 내용이 지금(`now`)과 같은가. 리비전마다 한 번만 읽는다."""
    seen: dict = {}

    def same(target: str, rev: str) -> bool:
        if rev not in seen:
            seen[rev] = _blobs(repo, rev, list(now), git)
        return seen[rev].get(target) == now[target]
    return same


def _code(finding: dict) -> str:
    """지적이 인용한 코드. 줄바꿈·들여쓰기 차이는 무시한다."""
    return " ".join((finding.get("evidence") or "").split())


def _finding_id(path: str, f: dict) -> str:
    key = (path, f["rule"], _code(f) or str(f["line"]))
    return hashlib.sha256("\0".join(key).encode()).hexdigest()[:10]


def _covers(by: dict, f: dict) -> bool:
    """`by` 가 이미 다룬 코드를 같은 규칙으로(또는 규칙 없이) 다시 지적한 것이 `f` 인가."""
    if f["kind"] != "drift" or f["rule"] not in ("", by["rule"]):
        return False
    old, new = _code(by), _code(f)
    return new in old if old and new else old == new and by["line"] == f["line"]


def _live(paths: ProjectPaths, rules: str, head: str, now: dict, latest: dict, same, git=_git) -> dict:
    """대상마다 지금 유효한 지적(`#1108`).

    「확인」은 재검사 결과에서 빠져도 지적한 코드가 파일에 남아 있는 동안 유지한다. 「의심」은 최신 결과(`latest`)만 쓴다.
    다른 규칙 버전의 결과는 이어받지 않고 그대로 보인다 — 다시 검사할 대상이다.
    사용자가 오판으로 정한 지적은 그 코드가 바뀔 때까지 뺀다. 남은 모델 지적에는 `dismiss` 가 받는 `id` 가 붙는다.
    """
    history = store.checked_history(paths, rules)
    dismissed = store.dismissals(paths)
    texts: dict = {}

    def present(path: str, f: dict, rev: str) -> bool:
        if same(path, rev):
            return True
        if path not in texts:
            texts[path] = " ".join(git(paths.repo, "show", f"{head}:{path}").split())
        return bool(_code(f)) and _code(f) in texts[path]

    out = {}
    for path in now:
        held: list = []
        for r in history.get(path, ()):
            newer = tuple(held)
            held += [{**f, "revision": r["revision"][:12]} for f in r["findings"]
                     if f["verdict"] == CONFIRMED and not any(_covers(n, f) for n in newer)
                     and present(path, f, r["revision"])]
        last = latest.get(path)
        current = last is not None and last.get("rule_version", rules) == rules
        found = held + [f for f in (last["findings"] if last else ()) if not current or f["verdict"] != CONFIRMED]
        wrong = [d for d in dismissed.get(path, ()) if present(path, d, d["revision"])]
        out[path] = [{**f, "id": _finding_id(path, f)} if f["kind"] == "drift" else f
                     for f in found if not any(_covers(d, f) for d in wrong)]
    return out


def preflight(paths: ProjectPaths, texts, *, git=_git) -> dict | None:
    """플랜 대상 칸(`texts`)의 기존 `.py` 파일에 쓸 수 있는 진단과 검사가 필요한 파일.

    검사 규칙이 없는 프로젝트이거나 검사 경계 안의 기존 파일이 없으면 None — 물을 것이 없다.
    파일 내용과 규칙 버전이 그대로면 이전 리비전의 진단을 쓴다. 내용이 바뀐 파일은 검사 대상으로 알리되, 문제 코드가
    남은 「확인」은 `stale` 로 함께 싣는다(`#1108`). 검사는 실행하지 않는다.
    """
    if not (paths.root / RULES_FILE).is_file():
        return None
    named = sorted({m.removeprefix("./") for t in texts for m in PY_PATH.findall(t or "")})
    named = [n for n in named if paths.scope.contains(n, exts=EXTS)]
    if not named:
        return None
    head = git(paths.repo, "rev-parse", "--verify", "HEAD^{commit}").strip()
    now = _blobs(paths.repo, head, named, git)
    targets = [n for n in named if n in now]
    if not targets:
        return None
    same = _same_content(paths.repo, now, git)
    rules = load_rules(paths.root / RULES_FILE).version()
    got = store.lookup(paths, head, rules, targets, same_content=same)
    live = _live(paths, rules, head, now, got["results"], same, git)
    need = sorted({*got["stale"], *got["missing"], *got["unverified"]})
    files = []
    for p in targets:
        if p in got["results"]:
            files.append({"path": p, "revision": got["results"][p]["revision"][:12], "findings": live[p]})
        elif live[p]:
            files.append({"path": p, "revision": live[p][0]["revision"], "stale": True, "findings": live[p]})
    found = [f for x in files for f in x["findings"]]
    conf = sum(f["verdict"] == CONFIRMED for f in found)
    out = {"summary": f"대상 {len(targets)}개 중 {len(got['results'])}개 진단 있음 · 확인 {conf} · 의심 {len(found) - conf}",
           "files": files, "need_check": need}
    if any(f.get("metric") == "duplicate_block" for f in found):
        out["note"] = "파일 간 중복 지적은 검사 당시 기준이다 — 상대 파일이 바뀌면 낡을 수 있다"
    if need:
        out["ask"] = f"진단이 없거나 내용·규칙이 바뀐 파일 {len(need)}개: {', '.join(need)} — 검사할까요?"
        out["command"] = (f"AX_PROJECTS_ROOT={paths.root.parent} .venv/bin/python -m master.health_check run "
                          f"{paths.name} --paths {' '.join(need)}")
    log(f"착수 전 조회 {paths.name} @ {head[:12]} · {out['summary']} · 검사 필요 {len(need)}")
    return out


def suspects(paths: ProjectPaths, *, git=_git) -> dict:
    """저장된 진단에서 프로젝트 전체의 확인·의심 목록을 모은다(`#1107`). 검사는 실행하지 않는다.

    검사 뒤 파일 내용이나 규칙이 바뀐 것은 `stale` 이 참이다. 지금 없는 파일의 기록은 싣지 않는다.
    """
    rules = load_rules(paths.root / RULES_FILE).version()
    got = store.latest_checked(paths, rules)
    head = git(paths.repo, "rev-parse", "--verify", "HEAD^{commit}").strip()
    now = _blobs(paths.repo, head, sorted(got), git) if got else {}
    same = _same_content(paths.repo, now, git)
    live = _live(paths, rules, head, now, got, same, git)
    files = []
    for path in sorted(now):
        r = got[path]
        if live[path]:
            files.append({"path": path, "revision": r["revision"][:12],
                          "stale": r["rule_version"] != rules or not same(path, r["revision"]),
                          "findings": sorted(live[path], key=lambda f: f["verdict"] != CONFIRMED)})
    found = [f for x in files for f in x["findings"]]
    conf = sum(f["verdict"] == CONFIRMED for f in found)
    out = {"summary": f"검사 기록이 있는 파일 {len(now)}개 중 {len(files)}개에 지적 · 확인 {conf} · "
                      f"의심 {len(found) - conf} · 오래된 기록 {sum(x['stale'] for x in files)}개",
           "files": files, "note": "검사한 파일만 보인다 — 목록에 없는 파일이 정상이라는 뜻은 아니다"}
    log(f"의심 목록 {paths.name} @ {head[:12]} · {out['summary']}")
    return out


def dismiss(paths: ProjectPaths, finding_id: str, reason: str, user_answer: str, *, git=_git) -> dict:
    """의심 목록·플랜 제안에 보인 모델 지적 하나를 오판으로 남긴다(`#1108`). 오판 여부는 사용자가 정한다."""
    hit = next(((x["path"], f) for x in suspects(paths, git=git)["files"] for f in x["findings"]
                if f.get("id") == finding_id), None)
    if hit is None:
        raise HealthError(f"지금 목록에 없는 지적이다: {finding_id!r} — 의심 목록의 id 를 싣는다(구조 지표에는 id 가 없다)")
    path, f = hit
    head = git(paths.repo, "rev-parse", "--verify", "HEAD^{commit}").strip()
    store.dismiss(paths, path, f, head, reason, user_answer)
    log(f"오판 기록 {paths.name} · {path}:{f['line']} {f['rule'] or '규칙 없음'} · {reason.strip()[:120]}")
    return {"path": path, "line": f["line"], "rule": f["rule"], "detail": f["detail"]}


def main(argv=None, *, registry=None, callers: dict | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m master.health_check")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="범위를 검사해 diagnostics.db 에 기록한다")
    r.add_argument("project", help="마운트된 프로젝트 이름")
    r.add_argument("--rev", default="", help="대상 리비전(기본 트윈 소스 클론의 HEAD)")
    r.add_argument("--base", default="", help="이 리비전 이후 바뀐 .py 만")
    r.add_argument("--paths", nargs="+", default=(), help="지정 파일·디렉터리(기준 없는 회차)")
    r.add_argument("--run-id", default="", help="같은 실행의 재시도로 기록한다")
    r.add_argument("--no-llm", action="store_true", help="구조 지표만(rule_version 에 표지)")
    r.add_argument("--dry-run", action="store_true", help="대상 수·예상 호출 수만 — 기록·LLM 0")
    a = ap.parse_args(argv)
    try:
        paths = resolve_mounted_only(a.project, registry=registry)
        res = run(paths, rev=a.rev, base=a.base, only=tuple(a.paths), llm=not a.no_llm,
                  dry_run=a.dry_run, run_id=a.run_id, callers=callers)
    except Exception as e:
        print(f"[health] 거절: {e}", file=sys.stderr)
        return 2
    print(report(res, dry_run=a.dry_run, llm=not a.no_llm))
    if a.dry_run or not res.status:
        return 0
    return 0 if res.status == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
