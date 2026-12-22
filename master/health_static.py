"""LLM 없이 Python 파일의 건강도 선별 점수와 근거를 계산한다."""

from __future__ import annotations

import ast
from collections import Counter, defaultdict
import io
import math
from pathlib import PurePosixPath
import re
import textwrap
import tokenize

from .graph import pyparse


CONFIG_SUFFIXES = frozenset({
    ".cfg", ".cmd", ".conf", ".ini", ".json", ".ps1", ".service", ".sh",
    ".timer", ".toml", ".yaml", ".yml",
})
_WEIGHTS = {"S1": 5, "S2": 5, "S3": 15, "S4": 10, "S5": 10, "S6": 5, "S7": 5, "S8": 5}
_FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
_IDENTIFIER = re.compile(r"[^\W\d]\w*")
_TODO = re.compile(r"^#\s*(?:TODO|FIXME|XXX|HACK)\b")
_CODE_STATEMENTS = (
    ast.AnnAssign, ast.Assign, ast.AsyncFor, ast.AsyncWith, ast.AugAssign,
    ast.ClassDef, ast.Delete, ast.For, ast.FunctionDef, ast.AsyncFunctionDef,
    ast.If, ast.Import, ast.ImportFrom, ast.Match, ast.Raise, ast.Return, ast.Try,
    ast.While, ast.With,
)
_BUILTIN_METHOD_DECORATORS = {"classmethod", "staticmethod", "property"}
IMPORTANCE_CAP = 2        # `#1321` 중요도 배수 상한 (D1 사용자 결정 2026-12-23; S6~S8 가중 5 도 같은 결정)


def _test_path(path):
    return pyparse.is_test_file(path) or "tests" in PurePosixPath(path).parts


def _parse(source):
    try:
        return ast.parse(source)
    except (SyntaxError, ValueError):
        return None


def _references(tree):
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            names.add(node.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
            names.add(node.attr)
        elif isinstance(node, ast.alias):
            names.update(node.name.split("."))
            if node.asname:
                names.add(node.asname)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            names.update(_IDENTIFIER.findall(node.value))
        elif isinstance(node, ast.keyword) and node.arg:
            names.add(node.arg)
    return names


def _external_imports(path, tree, known):
    names = set()
    for statement in tree.body:
        if not isinstance(statement, (ast.Import, ast.ImportFrom)):
            continue
        for alias in statement.names:
            source = ast.unparse(
                ast.Import(names=[alias]) if isinstance(statement, ast.Import) else
                ast.ImportFrom(module=statement.module, names=[alias], level=statement.level)
            )
            if not pyparse.resolve_imports(path, source, known):
                if not isinstance(statement, ast.ImportFrom) or not statement.level:
                    names.add(alias.asname or alias.name.partition(".")[0])
    return names


def _root_name(node):
    while isinstance(node, (ast.Attribute, ast.Subscript)):
        node = node.value
    return node.id if isinstance(node, ast.Name) else ""


def _registered(node):
    return any(
        not isinstance(decorator, ast.Name) or decorator.id not in _BUILTIN_METHOD_DECORATORS
        for decorator in node.decorator_list
    )


def _candidate(node):
    return not (
        (node.name.startswith("__") and node.name.endswith("__"))
        or node.name == "main"
        or node.name.startswith("test_")
        or _registered(node)
    )


def _dynamic_name(node):
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        if isinstance(node.left, ast.Constant) and isinstance(node.left.value, str):
            if not isinstance(node.right, ast.Constant):
                return node.left.value, ""
        if isinstance(node.right, ast.Constant) and isinstance(node.right.value, str):
            if not isinstance(node.left, ast.Constant):
                return "", node.right.value
    if isinstance(node, ast.JoinedStr) and node.values:
        parts = node.values
        prefix = parts[0].value if isinstance(parts[0], ast.Constant) else ""
        suffix = parts[-1].value if isinstance(parts[-1], ast.Constant) else ""
        return prefix, suffix
    return "", ""


def _dynamic_methods(cls, methods):
    dynamic = set()
    for node in ast.walk(cls):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "getattr" and len(node.args) >= 2):
            continue
        receiver, name = node.args[:2]
        if not isinstance(receiver, ast.Name) or receiver.id not in {"self", "cls", cls.name}:
            continue
        prefix, suffix = _dynamic_name(name)
        if prefix or suffix:
            dynamic.update(
                method for method in methods
                if method.startswith(prefix) and method.endswith(suffix)
            )
    return dynamic


def _legacy_symbols(path, tree, known, referenced, test_referenced, *, external=None):
    if external is None:
        external = _external_imports(path, tree, known)
    missing = []
    test_only = 0
    for node in tree.body:
        if not isinstance(node, (*_FUNCTIONS, ast.ClassDef)):
            continue
        symbols = [(node, node.name)]
        if isinstance(node, ast.ClassDef) and not any(
            _root_name(base) in external for base in node.bases
        ):
            methods = {m.name: m for m in node.body if isinstance(m, _FUNCTIONS)}
            excluded = _dynamic_methods(node, methods)
            # The external embedding protocol is structural and needs no base class.
            if {"__call__", "embed_documents", "embed_query"} <= methods.keys():
                excluded.update({"name", "embed_documents", "embed_query"})
            symbols.extend(
                (method, f"{node.name}.{name}") for name, method in methods.items()
                if name not in excluded
            )
        for symbol, label in symbols:
            if not _candidate(symbol) or symbol.name in referenced:
                continue
            if symbol.name in test_referenced:
                test_only += 1
            else:
                missing.append(label)
    return missing, test_only


def _comment_score(source):
    standalone = {}
    markers = 0
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type != tokenize.COMMENT:
            continue
        if _TODO.match(token.string):
            markers += 1
        elif not token.line[:token.start[1]].strip():
            standalone[token.start[0]] = token.string[1:]
    lines = 0
    block = []
    first = 0
    for number, content in standalone.items():
        if block and number != first + len(block):
            lines += _code_block_size(block)
            block = []
        if not block:
            first = number
        block.append(content)
    return lines + _code_block_size(block), markers


def _code_block_size(block):
    if len(block) < 2:
        return 0
    tree = _parse(textwrap.dedent("\n".join(block)))
    if tree is None:
        return 0
    if any(
        isinstance(node, _CODE_STATEMENTS) or
        (isinstance(node, ast.Expr) and isinstance(node.value, ast.Call))
        for node in tree.body
    ):
        return sum(bool(line.strip()) for line in block)
    return 0


def _cyclic(edges):
    """Return nodes in strongly connected components with multiple files."""
    reverse = defaultdict(set)
    for path, imports in edges.items():
        for imported in imports:
            reverse[imported].add(path)
    visited = set()
    finished = []
    for path in edges:
        stack = [(path, False)]
        while stack:
            node, expanded = stack.pop()
            if expanded:
                finished.append(node)
            elif node not in visited:
                visited.add(node)
                stack.append((node, True))
                stack.extend((child, False) for child in edges[node])
    visited.clear()
    cyclic = set()
    for path in reversed(finished):
        component = set()
        stack = [path]
        while stack:
            node = stack.pop()
            if node not in visited:
                visited.add(node)
                component.add(node)
                stack.extend(reverse[node])
        if len(component) > 1:
            cyclic.update(component)
    return cyclic


def _p90(values):
    ordered = sorted(values)
    return max(1, ordered[math.ceil(len(ordered) * 0.9) - 1]) if ordered else 1


def _p90_ratio(values):
    ordered = sorted(value for value in values if value > 0)
    return ordered[math.ceil(len(ordered) * 0.9) - 1] if ordered else 0


def _entry(signal, strength, detail):
    return {"signal": signal, "strength": strength,
            "score": _WEIGHTS[signal] * strength, "detail": detail}


def _size(source, tree):
    """Return S1 from every per-file metric over its limit (`#1321`: size, complexity, logs, comments).

    A file without any function or class carries only description, so its
    comment ratio is not counted.
    """
    from .health_common import LIMITS
    from .health_metrics import metrics

    found = metrics(source)
    if not any(isinstance(node, (*_FUNCTIONS, ast.ClassDef)) for node in ast.walk(tree)):
        found = [item for item in found if item["metric"] != "comment_ratio"]
    if found:
        strength = max(item["value"] / LIMITS[item["metric"]] for item in found)
        return _entry("S1", strength, " · ".join(item["detail"] for item in found))
    return None


def _duplicates(python, operating):
    """Return S6 per operating file from duplicate blocks among operating files (`#1321`)."""
    from .health_metrics import duplicates

    out = {}
    for path, blocks in duplicates({path: python[path] for path in sorted(operating)}).items():
        if blocks:
            where = blocks[0]["detail"].partition("다른 위치 ")[2]
            out[path] = _entry("S6", len(blocks) / 3,
                               f"중복 블록 {len(blocks)}곳 (첫 줄 {blocks[0]['line']} · 다른 위치 {where})")
    return out


def _transitive(consumers, operating):
    """Return the number of operating files that reach each file through imports."""
    out = {}
    for path in operating:
        seen, stack = set(), list(consumers.get(path, ()))
        while stack:
            node = stack.pop()
            if node not in seen and node != path:
                seen.add(node)
                stack.extend(consumers.get(node, ()))
        out[path] = len(seen)
    return out


def _importance(signals, fanin, reach, p90_in, p90_reach):
    """Scale symptom scores by importance (`#1321`); importance alone is never a suspicion.

    Return `[]` when no symptom has a positive score. Otherwise multiply every
    symptom score by `1 + (fan-in/p90 + reach/p90) / 2`, capped at
    `IMPORTANCE_CAP`, and add S5 as a zero-score display entry.
    """
    if not any(item["score"] > 0 for item in signals):
        return []
    factor = min(IMPORTANCE_CAP, 1 + (fanin / p90_in + reach / p90_reach) / 2)
    out = [{**item, "score": item["score"] * factor} for item in signals]
    out.append({"signal": "S5", "strength": factor, "score": 0,
                "detail": f"중요도 ×{factor:.2f} — 운영 파일 팬인 {fanin} (상위 기준 {p90_in}) · "
                          f"전이 소비자 {reach} (상위 기준 {p90_reach})"})
    return out


def _lint_entry(found):
    """Return S7 from pyflakes findings of one file (`#1321`)."""
    kinds = Counter(item.get("cls", "") for item in found)
    top = " · ".join(f"{kind} {count}" for kind, count in kinds.most_common(3))
    return _entry("S7", len(found) / 5, f"pyflakes 경고 {len(found)}건 ({top})")


def _churn_ratios(python, operating, churn):
    """Return `{path: (changed lines, current lines, ratio)}` for files older than the window."""
    out = {}
    for path in operating:
        lines = sum(1 for line in python[path].splitlines() if line.strip())
        changed = churn["changes"].get(path, 0)
        if lines and changed and path not in churn["new"]:
            out[path] = (changed, lines, changed / lines)
    return out


def score(texts, targets, *, operating=None, lint=None, lint_error="", churn=None):
    """Score selected parsed Python files against the revision-wide index.

    Return an empty list for a parsed target without signals. Omit targets that
    could not be parsed, so callers can report them as failed. `lint` maps a
    path to its pyflakes findings (S7); `lint_error` marks S7 unmeasured.
    `churn` holds recent changed lines and files new in its window (S8).
    """
    python = {path: source for path, source in texts.items() if path.endswith(".py")}
    trees = {
        path: tree for path, source in python.items() if (tree := _parse(source)) is not None
    }
    known = set(python)
    if operating is None:
        operating = {path for path in trees if not _test_path(path)}
    else:
        operating = set(operating) & trees.keys()

    referenced = set()
    test_referenced = set()
    for path, tree in trees.items():
        names = test_referenced if _test_path(path) else referenced
        names.update(_references(tree))
    for path, source in texts.items():
        if PurePosixPath(path).suffix in CONFIG_SUFFIXES:
            referenced.update(_IDENTIFIER.findall(source))

    fanout = {}
    fanin = Counter()
    consumers = defaultdict(set)
    top = {path: set() for path in trees}
    for path, tree in trees.items():
        imports = pyparse.resolve_imports(path, python[path], known)
        fanout[path] = len(imports)
        if path in operating:
            fanin.update(imports)
            for imported in imports:
                consumers[imported].add(path)
        eager = "\n".join(
            ast.unparse(node) for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom))
        )
        if eager:
            top[path].update(pyparse.resolve_imports(path, eager, known))
            top[path].intersection_update(trees)
    p90_out = _p90(fanout[path] for path in operating)
    duplicated = _duplicates(python, operating)
    ratios = _churn_ratios(python, operating, churn) if churn else {}
    p90_churn = _p90_ratio(r for _, _, r in ratios.values())
    p90_in = _p90(fanin[path] for path in operating)
    cyclic = _cyclic(top)
    reach = _transitive(consumers, operating)
    p90_reach = _p90(reach.values())

    results = {}
    for path in sorted(set(targets) & operating):
        source = python[path]
        signals = []
        size = _size(source, trees[path])
        if size is not None:
            signals.append(size)
        lines, markers = _comment_score(source)
        if lines or markers:
            signals.append(_entry("S2", lines / 10 + markers / 5,
                                  f"주석 처리된 코드 {lines}줄 · 할 일 표지 {markers}개"))
        legacy, test_only = _legacy_symbols(
            path, trees[path], known, referenced, test_referenced
        )
        if legacy:
            detail = f"참조 없는 이름 {len(legacy)}개 ({', '.join(legacy)}) · 테스트 전용 {test_only}개"
            signals.append(_entry("S3", len(legacy) / 3, detail))
        if duplicated.get(path):
            signals.append(duplicated[path])
        if fanout[path] >= p90_out or path in cyclic:
            cycle_detail = " · 모듈 최상위 import 순환" if path in cyclic else ""
            signals.append(_entry("S4", fanout[path] / p90_out + (path in cyclic),
                                  f"팬아웃 {fanout[path]} (상위 기준 {p90_out}){cycle_detail}"))
        if lint and lint.get(path):
            signals.append(_lint_entry(lint[path]))
        if path in ratios and p90_churn and ratios[path][2] >= p90_churn:
            changed, lines, ratio = ratios[path]
            signals.append(_entry("S8", ratio / p90_churn,
                                  f"최근 {churn['days']}일 변경 {changed}줄 / 현재 {lines}줄 = {ratio:.2f}"
                                  f" (상위 기준 {p90_churn:.2f})"))
        if lint_error and signals:
            signals.append({"signal": "S7", "strength": 0, "score": 0,
                            "detail": f"pyflakes 미측정 — {lint_error[:120]}"})
        results[path] = _importance(signals, fanin[path], reach[path], p90_in, p90_reach)
    return results
