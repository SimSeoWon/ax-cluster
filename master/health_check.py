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
from pathlib import Path, PurePosixPath

from . import diagnostic_store as store, source_text
from .context_synth import md as md_mod
from .context_search.paths import ProjectPaths, resolve_mounted_only
from .graph import db as graph_db, parse as cpp

EXTS = (".py", *sorted(cpp.PARSE_EXTS))
SOURCE_PATH = re.compile(r"[\w./-]+\.(?:" + "|".join(e[1:] for e in EXTS) + r")\b", re.ASCII)

# 이 값을 넘으면 판단 근거로 모델에 알린다.
LIMITS = {
    "file_lines": 800,
    "class_lines": 400,
    "class_methods": 30,
    "function_lines": 120,
    "function_complexity": 40,
    "function_logs": 10,
    "comment_ratio": 0.5,
}
SEARCH_LIMIT = 30       # 주제 하나로 찾는 문서 수
DUP_WINDOW = 8          # 중복으로 볼 연속 정규화 줄 수
DUP_MIN_CHARS = 120     # 창 전체 글자 수가 이보다 적으면 중복으로 세지 않는다(import 묶음·괄호 줄)

LOG_CALLS = {"print", "log", "logf", "_log", "debug", "info", "warning", "error", "exception",
             "UE_LOG", "UE_LOGFMT", "AddOnScreenDebugMessage"}

SUSPECTED = "의심"
SUSPECT_AT = 0.6
CRITERIA = """\
Score how strongly this code would mislead or burden ANOTHER coding agent that later reads it, imitates it as the
project's convention, or edits it. Judge context pollution, not correctness: bugs, security and missing error handling
are handled by a separate review and must not raise the score.

Raises the score:
- a class, function or file so large or mixed that its responsibilities cannot be told apart
- one function doing several unrelated jobs
- copied blocks, or several competing implementations of the same thing, so it is unclear which one to follow
- temporary, workaround or bypass code that looks like the normal way to do it
- dead code and leftovers of an abandoned approach
- log or print calls, or comments, that bury the logic; comments that contradict the code

Does not raise the score by itself: length with one clear job, generated code or data tables, necessary domain
complexity, short comments that explain why.

Scale: 0.0-0.2 safe to imitate | 0.3-0.4 some friction | 0.5-0.6 likely to mislead | 0.7-0.8 clearly degraded |
0.9-1.0 collapsed, must not be used as an example."""
SIBLINGS = """\
SIBLING CLASSES (other classes with the same parent, and the functions they declare). Having many siblings, or
overriding the same lifecycle functions, is the normal pattern and must not raise the score. Raise it only when a
sibling manages the same data or responsibility, so it is unclear which one to use; name that sibling in the reason."""
RULE_VERSION = "hc2:" + hashlib.sha256(f"{SUSPECT_AT}\n{CRITERIA}\n{SIBLINGS}".encode()).hexdigest()[:16]
STATIC_PROJECT = "AXCluster"
STATIC_RULE_VERSION = "hc-static:1"


def log(msg: str) -> None:
    print(f"[health] {msg}", file=sys.stderr, flush=True)


class HealthError(Exception):
    """사용자에게 보일 거절·설정 오류."""


# ── 범위 ─────────────────────────────────────────────────────────────────────────


def _git(repo: Path, *args: str) -> str:
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if p.returncode != 0:
        raise HealthError(f"git {' '.join(args)} 실패: {p.stderr.strip()}")
    return p.stdout


def _texts(repo: Path, rev: str, names: list, *, blobs: dict | None = None) -> dict:
    """리비전의 파일들 → 본문. 게임 소스에는 CP949 파일이 섞여 있어 바이트로 읽고 푼다."""
    requests = (blobs[name] if blobs is not None else f"{rev}:{name}" for name in names)
    p = subprocess.run(["git", "-C", str(repo), "cat-file", "--batch"], capture_output=True,
                       input="".join(f"{request}\n" for request in requests).encode())
    if p.returncode != 0:
        raise HealthError(f"git cat-file 실패: {p.stderr.decode(errors='replace').strip()}")
    out, pos = {}, 0
    for name in names:
        end = p.stdout.index(b"\n", pos)
        head = p.stdout[pos:end].split()
        if head[-1] == b"missing":
            raise HealthError(f"{rev[:12]} 에 없는 파일이다: {name}")
        start = end + 1
        pos = start + int(head[-1]) + 1
        out[name] = source_text.decode(p.stdout[start:pos - 1]).text
    return out


@dataclass
class Scope:
    revision: str
    base: str
    targets: list
    excluded: dict          # 범위에 걸렸지만 검사 경계 밖인 파일 → 사유
    deleted: list           # base..rev 사이에 지워진 파일 (기록 대상 아님 — 보고만)
    label: str


def in_scope(paths: ProjectPaths, name: str) -> bool:
    """검사할 파일인가 — `source:` 경계 안의 파이썬·C++ 이고 테스트가 아니다."""
    *dirs, base = name.split("/")
    return (name.endswith(EXTS) and not base.startswith("test_") and "tests" not in dirs
            and paths.scope.contains(name, exts=EXTS))


def target_of(name: str) -> str:
    """파일 → 검사 대상. C++ 는 헤더와 구현을 묶는다(`Public/`·`Private/` 로 갈라 둔 것도)."""
    if name.endswith(".py"):
        return name
    path = PurePosixPath(name).with_suffix("")
    return str(PurePosixPath(*(d for d in path.parts[:-1] if d not in ("Public", "Private")), path.name))


def _tree(paths: ProjectPaths, rev: str, git=_git) -> dict:
    """리비전의 검사 대상 → `{파일: blob}`. 헤더가 먼저 온다."""
    out: dict = {}
    for row in git(paths.repo, "ls-tree", "-r", rev).splitlines():
        meta, _, name = row.partition("\t")
        if in_scope(paths, name):
            out.setdefault(target_of(name), {})[name] = meta.split()[2]
    return {t: dict(sorted(files.items(), key=lambda f: (not f[0].endswith((".h", ".hpp")), f[0])))
            for t, files in out.items()}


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
    targets, excluded = set(), {}
    for name in sorted(set(candidates)):
        if in_scope(paths, name):
            targets.add(target_of(name))
        elif name.endswith(EXTS):
            excluded[name] = "검사 경계(source:) 밖이거나 테스트"
    return Scope(revision, base_sha, sorted(targets), excluded, sorted(deleted), label)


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
    return {"metric": name, "value": value, "line": line, "detail": detail}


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
    """파일 하나에서 기준을 넘은 수치. 파싱할 수 없으면 SyntaxError 를 그대로 올린다."""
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
            logs = sum(isinstance(c, ast.Call) and getattr(c.func, "id", getattr(c.func, "attr", "")) in LOG_CALLS
                       for c in ast.walk(node))
            if logs > LIMITS["function_logs"]:
                out.append(_metric("function_logs", logs, node.lineno, f"함수 {node.name} 로그·출력 {logs}번"))
    return out


_CPP_BRANCHES = {"if_statement", "for_statement", "for_range_loop", "while_statement", "do_statement",
                 "case_statement", "conditional_expression", "catch_clause", "&&", "||"}


def cpp_metrics(text: str) -> list:
    """`metrics` 의 C++ 판. UE 매크로는 줄 번호가 밀리지 않게 공백으로 지운다."""
    cpp.require()
    for macro in (cpp._UE_API_RE, cpp._UE_ATTR_RE, cpp._GENERATED_RE):
        text = macro.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), text)
    src = text.encode()
    out, comments = [], set()

    def span(node):
        return node.end_point[0] - node.start_point[0] + 1

    def visit(node, function):
        if node.type == "comment":
            comments.update(range(node.start_point[0], node.end_point[0] + 1))
        elif node.type == "function_definition" and function is None:
            function = {"line": node.start_point[0] + 1, "cc": 1, "logs": 0}
            for child in node.children:
                visit(child, function)
            declarator = cpp._find_function_declarator(node) or node
            name = src[declarator.start_byte:declarator.end_byte].decode().partition("(")[0].strip()
            for metric, value, unit in (("function_lines", span(node), "줄"), ("function_complexity", function["cc"], ""),
                                        ("function_logs", function["logs"], "번")):
                if value > LIMITS[metric]:
                    label = {"function_complexity": "분기 복잡도 ", "function_logs": "로그·출력 "}.get(metric, "")
                    out.append(_metric(metric, value, function["line"], f"함수 {name} {label}{value}{unit}"))
            return
        elif node.type in ("class_specifier", "struct_specifier") and node.child_by_field_name("body"):
            name = node.child_by_field_name("name")
            name = src[name.start_byte:name.end_byte].decode() if name else "(이름 없음)"
            methods = len(cpp._extract_methods_from_body(node.child_by_field_name("body"), src))
            if span(node) > LIMITS["class_lines"]:
                out.append(_metric("class_lines", span(node), node.start_point[0] + 1, f"클래스 {name} {span(node)}줄"))
            if methods > LIMITS["class_methods"]:
                out.append(_metric("class_methods", methods, node.start_point[0] + 1, f"클래스 {name} 메서드 {methods}개"))
        elif function is not None:
            function["cc"] += node.type in _CPP_BRANCHES
            if node.type == "call_expression":
                callee = node.child_by_field_name("function")
                function["logs"] += re.split(r"\W+", src[callee.start_byte:callee.end_byte].decode())[-1] in LOG_CALLS
        for child in node.children:
            visit(child, function)

    visit(cpp.Parser(cpp._CPP_LANG).parse(src).root_node, None)
    total = sum(bool(line.strip()) for line in text.splitlines())
    if total > LIMITS["file_lines"]:
        out.append(_metric("file_lines", total, 1, f"비어 있지 않은 줄 {total}"))
    if total and len(comments) / total > LIMITS["comment_ratio"]:
        out.append(_metric("comment_ratio", round(len(comments) / total, 3), 1, f"주석 줄 비율 {len(comments) / total:.3f}"))
    return out


def _windows(text: str):
    norm = []
    for no, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if s and not s.startswith(("#", "//")):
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
    return health_static.score(texts, selected, operating=operating)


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


def signals(paths: ProjectPaths, revision: str, *, git=_git) -> dict:
    """리비전의 검사 대상 → 기준을 넘은 수치(LLM 0). 중복은 저장소 전체에서 찾는다. 파싱할 수 없는 파일은 뺀다."""
    tree = _tree(paths, revision, git)
    texts = _texts(paths.repo, revision, [n for files in tree.values() for n in files])
    dups = duplicates(texts)
    out = {}
    for target, files in tree.items():
        try:
            found = {n: (metrics if n.endswith(".py") else cpp_metrics)(texts[n]) + dups.get(n, []) for n in files}
        except SyntaxError as e:
            log(f"{target} — 수치를 재지 못했다: {e.msg} (줄 {e.lineno})")
            continue
        out[target] = [{**m, "detail": f"{PurePosixPath(n).name} {m['detail']}"} if len(files) > 1 else m
                       for n, ms in found.items() for m in ms]
    return out


def severity(found: list) -> float:
    """파일 하나의 수치가 기준을 얼마나 넘었나 — 주말 검사의 순서에만 쓴다."""
    return sum(m["value"] / LIMITS.get(m["metric"], DUP_WINDOW) for m in found)


def worst_first(paths: ProjectPaths, revision: str, *, git=_git) -> list:
    """수치가 기준을 넘은 대상을 심한 순서로."""
    order = {t: severity(found) for t, found in signals(paths, revision, git=git).items() if found}
    return sorted(order, key=lambda t: -order[t])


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


# ── 저장된 예측 조회 (`#1106`·`#1107`) — LLM 0 · 검사 기록 0 ──────────────────────────


def _same_content(paths: ProjectPaths, now: dict, git=_git):
    """`same(대상, 리비전)` — 그 리비전의 파일 내용이 지금(`now`)과 같은가. 리비전마다 한 번만 읽는다."""
    seen: dict = {}

    def same(target: str, rev: str) -> bool:
        if rev not in seen:
            try:
                seen[rev] = _tree(paths, rev, git)
            except HealthError as e:            # 저장소에 없는 리비전의 기록은 오래된 것으로 남는다
                log(f"저장된 예측 조회: {rev[:12]} 를 읽지 못했다 — {e}")
                seen[rev] = {}
        return seen[rev].get(target) == now[target]
    return same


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


STATE_LABEL = {"accepted": "확정", "dismissed": "오판", "applied": "수정 완료", "open": "의심"}
REVIEW_VERDICTS = {"supported": "의심 근거 있음", "unsupported": "의심 근거 없음", "uncertain": "판단 보류"}
REVIEW_SEVERITIES = {"high": "높음", "mid": "중간", "low": "낮음"}


def _state(mark: dict | None, run_id: str, unchanged: bool) -> str:
    """확정은 사람이 바꿀 때까지, 오판은 코드가 바뀔 때까지, 고침은 다시 검사할 때까지 남는다."""
    if mark:
        state = mark["state"]
        if (state == "accepted" or (state == "applied" and mark["run_id"] == run_id)
                or (state == "dismissed" and unchanged)):
            return state
    return "open"


def _suspected(paths: ProjectPaths, targets: list | None = None, git=_git, *, include_hidden=False) -> tuple:
    """`(HEAD, 지금 있는 대상, 대상 → 검사 기록)`. 지적 하나가 클래스 또는 파일 전체의 H 번호를 가진다.

    검사 뒤 파일이 바뀌었으면 `stale` 이다 — 조금 고쳤다고 나아진 것은 아니므로 의심은 계속 보인다.
    사용자가 오판으로 정한 것은 그 파일이 바뀔 때까지 뺀다. 확정한 것은 검사 결과와 상관없이 남는다(`#1116`).
    """
    got = store.latest_checked(paths, RULE_VERSION)
    head = git(paths.repo, "rev-parse", "--verify", "HEAD^{commit}").strip()
    now = _tree(paths, head, git)
    now = {t: now[t] for t in (got if targets is None else targets) if t in now}
    same = _same_content(paths, now, git)
    if not now.keys() & got.keys():
        return head, sorted(now), {}
    numbers, decided, reviews = store.numbers(paths), store.marks(paths), store.reviews(paths)
    units: dict[str, dict[str, int]] = {}
    for (path, unit), number in numbers.items():
        if path in now:
            units.setdefault(path, {})[unit] = number
    out = {}
    for path in sorted(now.keys() & got.keys()):
        r = got[path]
        current = {f["unit"]: f for f in r["findings"] if f["verdict"]}
        findings = []
        for unit, number in units.get(path, {}).items():
            mark = decided.get((path, unit))
            unchanged = bool(mark and mark["state"] == "dismissed" and same(path, mark["revision"]))
            state = _state(mark, r["run_id"], unchanged)
            finding = current.get(unit)
            source_revision = r["revision"]
            if not finding and mark and state in ("accepted", "applied", "dismissed"):
                finding = next(iter(mark["findings"]), None)
                if finding:
                    source_revision = finding.get("source_revision", mark["revision"])
            if not finding:
                continue
            if state == "dismissed" and not include_hidden:
                continue
            label = f"H{number}"
            name = unit or path
            if state == "accepted":
                say = f"{label} {name} 의 코드베이스가 망가졌다 [{finding['score']:g}]"
            else:
                say = f"{name} 의 코드베이스가 망가진 것으로 의심 [{finding['score']:g}]"
            finding_id = hashlib.sha256(f"{path}\0{unit}".encode()).hexdigest()[:10]
            entry = {**finding, "id": finding_id, "label": label, "number": number,
                     "status": state, "state": STATE_LABEL[state], "say": say, "source_revision": source_revision}
            review = reviews.get((path, unit))
            if review:
                entry["review"] = {**review, "stale": review["revision"] != head,
                                   "verdict_label": REVIEW_VERDICTS[review["verdict"]],
                                   "severity_label": REVIEW_SEVERITIES.get(review["severity"])}
            if mark and mark.get("issue"):
                entry["issue"] = mark["issue"]                 # #1281 — 대응 일감
            if include_hidden:
                entry["mark_id"] = mark["id"] if mark else None
            findings.append(entry)
        out[path] = {"path": path, "run_id": r["run_id"], "revision": r["revision"][:12],
                     "stale": not same(path, r["revision"]), "findings": findings}
    return head, sorted(now), out


SEARCH_WARNING_NOTE = "확정 오염 코드 — 패턴을 따라 쓰지 말 것"


def search_warnings(paths: ProjectPaths, files, *, git=_git) -> dict:
    """검색 결과에 붙일 **확정** H 경고 (`#1131`). 의심·오판은 싣지 않는다 — 확정은 사람만 한다.

    `files` 는 히트의 `file_id`(컨텍스트 MD, 예 `master/health_check.md` · `Source/X/Public/Foo.md`)다.
    Python 은 `stem.py`, C++ 은 헤더·구현을 묶은 대상(`target_of`)으로 잇는다. 디렉터리 단위 MD 는 잇지 못한다.
    사람이 확정한 대상이 없으면 git 을 읽지 않는다 — 검색마다 드는 비용은 진단 DB 읽기 하나다.
    [중요] 실패는 검색을 막지 않는다 — `health_warnings_error` 로 사유만 싣는다(절대경로 없음, 전문은 로그).
    """
    items = list(files or ())                                 # `#1167` 반복자도 한 번만 읽고 목록으로 쓴다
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
_PATH_TOKEN_RE = re.compile(r"(?:[\w./-]|<[^<>\r\n]*>)+")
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
            if "<" not in token:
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
STATIC_LABELS = {"S1": "코드 양", "S2": "불필요 주석", "S3": "레거시", "S4": "의존성", "S5": "코어 가중"}


def _static_notice(paths: ProjectPaths, targets, git=_git) -> dict | None:
    """Return the stored static suspicion of `targets` for the plan notice (`#1211`).

    Read records only; never score here. Mark a record stale when the file
    changed after its static screening. Return None outside the static
    project or when no target has a static signal.
    """
    if paths.name != STATIC_PROJECT:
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
    need = [n for n in named if (t := target_of(n)) in targets and (t not in got or got[t]["stale"])]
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


def suspects(paths: ProjectPaths, *, git=_git) -> dict:
    """저장된 의심을 프로젝트 전체로 모아 확정한 것부터, 망가진 정도가 큰 순서로 보인다(`#1107`). 검사는 실행하지 않는다."""
    head, targets, got = _suspected(paths, None, git)
    files = sorted((x for x in got.values() if x["findings"]),
                   key=lambda x: (not any(f["status"] == "accepted" for f in x["findings"]),
                                  -max(f["score"] for f in x["findings"])))
    out = {"summary": f"검사 기록이 있는 파일 {len(targets)}개 중 {len(files)}개 의심 · 확정 "
                      f"{sum(f['status'] == 'accepted' for x in files for f in x['findings'])}개 · "
                      f"검사 뒤 바뀐 것 {sum(x['stale'] for x in files)}개",
           "files": files, "note": "검사한 파일만 보인다 — 목록에 없는 파일이 정상이라는 뜻은 아니다. 확정은 사람만 한다"}
    log(f"의심 목록 {paths.name} @ {head[:12]} · {out['summary']}")
    return out


def _number(serial) -> int:
    m = re.fullmatch(r"\s*[Hh]?(\d+)\s*", str(serial))
    if not m:
        raise HealthError(f"H 번호 형식이 아니다: {serial!r} (예: H12)")
    return int(m.group(1))


def _lookup(paths: ProjectPaths, serial, git=_git) -> tuple:
    """`(HEAD, 대상 기록, 클래스 지적)` — 지금 H 번호로 읽을 수 있는 기록."""
    n = _number(serial)
    target = next((path for (path, _), k in store.numbers(paths).items() if k == n), None)
    if target is None:
        raise HealthError(f"H{n} 는 없는 번호다")
    head, _, got = _suspected(paths, [target], git, include_hidden=True)
    record = got.get(target, {})
    finding = next((f for f in record.get("findings", ()) if f["number"] == n), None)
    if finding is None:
        raise HealthError(f"H{n} ({target}) 는 지금 리비전에 없거나 지금 기준의 의심 기록이 없다")
    return head, record, finding


def set_state(paths: ProjectPaths, serial, state: str, *, note: str = "", by: str = "", branch: str = "",
              commit: str = "", git=_git) -> dict:
    """사람이 정한 상태를 H 번호로 남긴다(`#1116`). 거절은 `ok:false` + 사유다.

        accepted  확정 — 이유 필수. 고칠 때까지 남는다
        dismissed 오판 — 이유 필수. 그 코드가 바뀔 때까지 목록에서 빠진다
        applied   수정 완료 — 확정한 것만. 다시 검사하면 그 결과를 따른다
        open      되돌리기 — H 번호의 사람 상태를 초기화한다
    """
    if state not in STATE_LABEL:
        return {"ok": False, "reason": f"H 번호의 상태는 {' · '.join(STATE_LABEL)} 중 하나다 (받은 값 {state!r})"}
    if state in ("accepted", "dismissed") and not note.strip():
        return {"ok": False, "reason": f"{state} 는 이유(note)가 필요하다"}
    if not by.strip():
        return {"ok": False, "reason": "누가 정했는지(by)가 필요하다"}
    try:
        head, record, finding = _lookup(paths, serial, git)
    except HealthError as e:
        return {"ok": False, "reason": str(e)}
    label, target = finding["label"], record["path"]
    if state == "applied" and finding["status"] != "accepted":
        return {"ok": False, "reason": f"{label} 는 확정되지 않았다 — 확정한 것만 고친다"}
    evidence = {k: finding[k] for k in ("unit", "score", "verdict", "line", "detail", "family", "source_revision")}
    if not store.mark(paths, target, finding["unit"], state, run_id=record["run_id"], revision=head,
                      findings=[evidence], note=note, by=by, previous=finding["mark_id"], branch=branch, commit=commit):
        return {"ok": False, "reason": f"{label} 상태가 바뀌었다. 다시 조회한 뒤 결정한다"}
    log(f"상태 {paths.name} · {label} {target} → {STATE_LABEL[state]} · {by.strip()[:40]} · {note.strip()[:120]}")
    return {"ok": True, "id": label, "path": target, "state": state}


def linkable(paths: ProjectPaths, serial, issue: int | None = None, *, git=_git) -> dict:
    """확정 H 를 대응 일감에 연결할 수 있는지 본다(`#1281`, 읽기만).

    확정이 아니거나 다른 일감에 연결돼 있으면 `ok: false` 와 사유다. 같은 일감에 이미 연결돼 있으면
    `already: true` 다. `issue` 를 비우면 새 일감을 만들 자리로 본다.
    """
    try:
        _, record, finding = _lookup(paths, serial, git)
    except HealthError as e:
        return {"ok": False, "reason": str(e)}
    label, linked = finding["label"], finding.get("issue")
    out = {"id": label, "path": record["path"], "unit": finding["unit"], "issue": linked,
           "status": finding["status"], "description": finding["detail"], "line": finding["line"]}
    if finding["status"] != "accepted":
        return {**out, "ok": False, "reason": f"{label} 는 {finding['state']} 상태다 — 확정한 것만 일감으로 만든다"}
    if linked and linked != issue:
        return {**out, "ok": False, "reason": f"{label} 는 다른 일감 #{linked} 에 연결돼 있다"}
    return {**out, "ok": True, "already": bool(linked and linked == issue)}


def link_issue(paths: ProjectPaths, serial, issue: int, *, by: str, git=_git) -> dict:
    """확정 H 에 대응 일감 번호를 남긴다(`#1281`). 상태는 확정 그대로다. 거절은 `ok: false` + 사유다."""
    if type(issue) is not int or issue <= 0:
        return {"ok": False, "reason": f"issue 는 양의 일감 번호다 (받은 값 {issue!r})"}
    if not by.strip():
        return {"ok": False, "reason": "누가 연결했는지(by)가 필요하다"}
    try:
        head, record, finding = _lookup(paths, serial, git)
    except HealthError as e:
        return {"ok": False, "reason": str(e)}
    check = linkable(paths, serial, issue, git=git)
    if not check["ok"] or check["already"]:
        return check
    evidence = {k: finding[k] for k in ("unit", "score", "verdict", "line", "detail", "family", "source_revision")}
    if not store.mark(paths, record["path"], finding["unit"], "accepted", run_id=record["run_id"], revision=head,
                      findings=[evidence], note=f"리뷰 대응 일감 #{issue}", by=by, previous=finding["mark_id"],
                      issue=issue):
        return {"ok": False, "reason": f"{finding['label']} 상태가 바뀌었다. 다시 조회한 뒤 연결한다"}
    log(f"연결 {paths.name} · {finding['label']} {record['path']} → 일감 #{issue} · {by.strip()[:40]}")
    return {"ok": True, "id": finding["label"], "path": record["path"], "issue": issue}


def linked_for_issue(paths: ProjectPaths, issue: int) -> dict:
    """`#1282` — 이 일감에 연결된 확정 H(읽기만). `{ok, items:[{id, path, unit, score}], paths}` · 실패는 `ok: false`."""
    try:
        numbers, decided = store.numbers(paths), store.marks(paths)
    except Exception as e:                              # noqa: BLE001 — 마감은 이 실패로 막히지 않는다
        return {"ok": False, "reason": f"건강도 기록을 못 읽었다 — {type(e).__name__}: {e}"}
    items = []
    for (path, unit), mark in decided.items():
        if mark.get("issue") != issue or mark["state"] != "accepted" or (path, unit) not in numbers:
            continue
        score = next(iter(mark["findings"]), {}).get("score")
        items.append({"id": f"H{numbers[path, unit]}", "path": path, "unit": unit, "score": score})
    items.sort(key=lambda x: int(x["id"][1:]))
    return {"ok": True, "items": items, "paths": sorted({x["path"] for x in items})}


def linked_status(paths: ProjectPaths, issue: int) -> dict:
    """`#1282` — 연결 확정 H 의 재검사 판정(읽기만). 상태는 쓰지 않는다 — 고침 기록은 사람이 `set_state` 로 한다.

        재검사 전        연결 뒤 그 파일의 새 검사가 없다
        고침 기록 제안   새 검사에서 그 클래스 지적이 없거나 점수가 SUSPECT_AT 미만
        확정 유지        새 검사 점수가 SUSPECT_AT 이상
    """
    got = linked_for_issue(paths, issue)
    if not got["ok"]:
        return got
    try:
        decided, latest = store.marks(paths), store.latest_checked(paths, RULE_VERSION)
    except Exception as e:                              # noqa: BLE001
        return {"ok": False, "reason": f"건강도 기록을 못 읽었다 — {type(e).__name__}: {e}"}
    out = []
    for item in got["items"]:
        mark, run = decided[item["path"], item["unit"]], latest.get(item["path"])
        row = {**item, "before": item["score"]}
        if run is None or run["run_id"] == mark["run_id"]:
            out.append({**row, "verdict": "재검사 전"})
            continue
        now = next((f for f in run["findings"] if f["unit"] == item["unit"]), None)    # 기준 미만은 verdict 가 비어도 점수가 있다
        score = now["score"] if now else 0.0
        verdict = "고침 기록 제안" if score < SUSPECT_AT else "확정 유지"
        out.append({**row, "score": score, "run_id": run["run_id"], "revision": run["revision"][:12], "verdict": verdict})
    return {"ok": True, "issue": issue, "items": out}


def report_linked(res: dict) -> str:
    if not res["ok"]:
        return f"[health] 거절: {res['reason']}"
    if not res["items"]:
        return f"[health] #{res['issue']} 에 연결된 확정 H 없음"
    lines = [f"[health] #{res['issue']} 연결 확정 H {len(res['items'])}건 — 상태 기록은 사람이 health_set_state 로 한다"]
    for x in res["items"]:
        at = f" · 재검사 {x['run_id']} @{x['revision']}" if "run_id" in x else ""
        lines.append(f"- {x['id']} {x['path']}{' · ' + x['unit'] if x['unit'] else ''} — {x['verdict']}"
                     f" (전 {x['before']} → 지금 {x['score']}{at})")
    return "\n".join(lines)


def record_review(paths: ProjectPaths, serial: str, *, revision: str, verdict: str, impact: str, side_effects: str,
                  evidence: list[str], severity: str | None = None, git=_git) -> dict:
    """검토자가 확인한 코드 근거·영향·심각도를 기록한다. 사람의 상태 결정은 set_state가 기록한다."""
    if verdict not in REVIEW_VERDICTS:
        return {"ok": False, "reason": "검토 결론은 supported · unsupported · uncertain 중 하나다"}
    if severity is not None and severity not in REVIEW_SEVERITIES:
        return {"ok": False, "reason": "심각도는 high · mid · low 중 하나다"}
    if (verdict == "supported") != (severity is not None):
        return {"ok": False, "reason": "의심 근거가 있을 때 심각도를 정하고, 근거 없음·판단 보류면 비운다"}
    facts = [fact.strip() for fact in evidence if fact.strip()]
    if (not impact.strip() or not side_effects.strip() or (verdict != "uncertain" and not facts)):
        return {"ok": False, "reason": "영향 범위와 수정 부작용을 적고, 결론을 냈으면 확인한 코드 근거도 적는다"}
    try:
        head, record, finding = _lookup(paths, serial, git)
    except HealthError as e:
        return {"ok": False, "reason": str(e)}
    if revision.strip().lower() != head:
        return {"ok": False, "reason": f"검토 리비전이 현재 {head[:12]}와 다르다. 최신 코드를 다시 대조한다"}
    review = {"verdict": verdict, "severity": severity, "impact": impact.strip(), "side_effects": side_effects.strip(),
              "evidence": facts}
    store.record_review(paths, record["path"], finding["unit"], head, review)
    return {"ok": True, "id": finding["label"], "state": finding["status"], "review": {**review, "revision": head}}


def dismiss(paths: ProjectPaths, finding_id: str, reason: str, user_answer: str, *, git=_git) -> dict:
    """기존 지적 ID로 오판을 기록한다(`#1108`). 쓰기는 `set_state` 하나다(`#1134`) — 오판 표를 따로 두지 않는다."""
    if not reason.strip() or not user_answer.strip():
        raise ValueError("오판 처리에는 이유(reason)와 사용자 답(user_answer)이 필요하다")
    hit = next(((x["path"], f) for x in suspects(paths, git=git)["files"] for f in x["findings"]
                if f["id"] == finding_id and f["status"] == "open"), None)
    if hit is None:
        raise HealthError(f"지금 목록에 없는 의심이다: {finding_id!r} — 의심 목록의 id 를 싣는다")
    path, f = hit
    got = set_state(paths, f["label"], "dismissed", note=reason, by=user_answer, git=git)
    if not got.get("ok"):
        raise HealthError(got.get("reason") or f"{f['label']} 오판 기록 실패")
    return {"id": f["label"], "path": path, "unit": f["unit"], "line": f["line"], "detail": f["detail"]}


def get(paths: ProjectPaths, serial, *, git=_git) -> dict:
    """H 번호 하나 — 대상 파일·의심 이유·상태. `.33` 의 ax-fix 가 내려받는 자리다(`#1116`)."""
    try:
        head, record, finding = _lookup(paths, serial, git)
    except HealthError as e:
        return {"ok": False, "reason": str(e)}
    target = record["path"]
    tree = _tree(paths, head, git)
    files = list(tree[target])
    revision = finding["source_revision"]
    stale = not _same_content(paths, tree, git)(target, revision)
    label, unit = finding["label"], finding["unit"] or "파일 전체"
    item = {"id": label, "file": files[0], "line": finding["line"], "unit": unit,
            "score": finding["score"], "description": finding["detail"]}
    body = [f"# {label} {target} · {unit} — {finding['state']}", "",
            f"- 대상 파일: {', '.join(files)}", f"- 검사 리비전: {revision[:12]}"
            + (" (검사 뒤 바뀌었다)" if stale else ""), "", "## 이유", "",
            f"- [{finding['score']:g}] {unit}: {finding['detail']}"]
    if finding.get("issue"):
        body[3:3] = [f"- 대응 일감: #{finding['issue']}"]
    review = finding.get("review")
    if review:
        body.extend(["", "## 진위 검토", "",
                     f"- 결론: {review['verdict_label']} · 심각도: {review['severity_label'] or '미지정'}",
                     f"- 검토 리비전: {review['revision'][:12]}" + (" (검토 뒤 변경 있음)" if review["stale"] else ""),
                     f"- 영향 범위: {review['impact']}", f"- 수정 부작용: {review['side_effects']}"])
        body.extend(f"- 코드 근거: {ref}" for ref in review["evidence"])
    return {"ok": True, "serial": label, "kind": "health", "path": target, "state": finding["state"],
            "status": finding["status"], "items": 1, "items_detail": [item], "target_file": ",".join(files),
            "revision": revision[:12], "current_revision": head, "stale": stale, "review": review,
            "issue": finding.get("issue"), "body": "\n".join(body) + "\n"}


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
