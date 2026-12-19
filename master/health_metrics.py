"""건강도 수치(LLM 0) — 크기·복잡도·주석·로그·중복과 판정 근거 `signals`·심각도 정렬

`#1280` H8 분리. 호출부는 이 모듈을 직접 쓴다(`#1285` — `health_check` 재노출 철거).
"""
from __future__ import annotations

import ast
import hashlib
import io
import itertools
import re
import tokenize
from pathlib import PurePosixPath

from .context_search.paths import ProjectPaths
from .graph import parse as cpp
from .health_common import DUP_MIN_CHARS, DUP_WINDOW, LIMITS, LOG_CALLS, _git, _texts, _tree, log


# ── 구조 지표 (LLM 0) ──────────────────────────────────────────────────────────────


_NESTED = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


def _own_nodes(node: ast.AST):
    """`node` 와 그 자손 — 중첩 함수·클래스·람다 안으로는 내려가지 않는다(`#1292` R610-7)."""
    stack = [node]
    while stack:
        cur = stack.pop()
        yield cur
        stack.extend(child for child in ast.iter_child_nodes(cur) if not isinstance(child, _NESTED))


def _complexity(node: ast.AST) -> int:
    n = 1
    for sub in _own_nodes(node):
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
    total = sum(bool(line.strip()) for line in text.splitlines())   # R643-6 — 매크로 지우기 전 원문 줄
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
            if line in found.get(path, {}):
                continue
            # `#1292` R610-8 — 보고는 최대 3곳만 쓴다. k곳마다 k-1 목록을 만들지 않는다
            others = [f"{p}:{l}" for p, l in itertools.islice(
                ((p, l) for p, l in places if (p, l) != (path, line)), 3)]
            found.setdefault(path, {})[line] = others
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
