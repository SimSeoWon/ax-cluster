"""Compare the Python cascade with the current scanner without storing results."""

from __future__ import annotations

import argparse
import ast
from collections import defaultdict
from dataclasses import dataclass
import json
from pathlib import Path, PurePosixPath
import sys
import time
from unittest.mock import patch

from . import health_check, health_common, health_static
from .context_search.paths import ProjectPaths, scope_of
from .graph import pyparse


RULE_VERSION = 2
# Logical lines exclude blank, comment-only and multi-line string lines and nested definitions.
LOGICAL_FUNCTION_LINES = 85
HISTORY_DAYS = 30
GRACE_DAYS = 14
DAY = 86400
SAMPLES = (
    "master/task_queue/server.py",
    "master/projects/mcp_server.py",
    "master/webui/app.py",
    "master/context_search/index.py",
)


@dataclass(frozen=True)
class Facts:
    """Parsed information whose meaning is independent of the file's path."""

    tree: ast.Module
    references: set[str]
    imports: tuple
    eager: tuple


def _facts(source):
    tree = health_static._parse(source)
    if tree is None:
        return None
    kinds = (ast.Import, ast.ImportFrom)
    return Facts(
        tree,
        health_static._references(tree),
        tuple(node for node in ast.walk(tree) if isinstance(node, kinds)),
        tuple(node for node in tree.body if isinstance(node, kinds)),
    )


def _external(path, imports, known):
    names = set()
    for statement in imports:
        if isinstance(statement, ast.ImportFrom) and statement.level:
            continue
        for alias in statement.names:
            single = (
                ast.Import(names=[alias]) if isinstance(statement, ast.Import)
                else ast.ImportFrom(module=statement.module, names=[alias], level=0)
            )
            if not pyparse.resolve_import_nodes(path, (single,), known):
                names.add(alias.asname or alias.name.partition(".")[0])
    return names


class Experiment:
    """Keep one process-local facts cache across measurements."""

    def __init__(self):
        self.cache: dict[tuple[int, str], Facts | None] = {}

    def compare(self, texts, blobs, operating, history):
        """Return unchanged global findings and the cascade's proposed notices."""
        known = {name for name in texts if name.endswith(".py")}
        parsed = set()
        facts = {}
        for path in sorted(known):
            key = RULE_VERSION, blobs[path]
            if key not in self.cache:
                parsed.add(path)
                self.cache[key] = _facts(texts[path])
            entry = self.cache[key]
            if entry is not None:
                facts[path] = entry

        referenced = set()
        test_referenced = set()
        fanout = {}
        top = {}
        for path, entry in facts.items():
            names = test_referenced if health_static._test_path(path) else referenced
            names.update(entry.references)
            fanout[path] = len(pyparse.resolve_import_nodes(path, entry.imports, known))
            top[path] = set(pyparse.resolve_import_nodes(path, entry.eager, known)) & facts.keys()
        for path, source in texts.items():
            if PurePosixPath(path).suffix in health_static.CONFIG_SUFFIXES:
                referenced.update(health_static._IDENTIFIER.findall(source))
        cyclic = health_static._cyclic(top)
        p90 = health_static._p90(fanout[path] for path in operating & facts.keys())
        global_signals = {}
        notices = set()
        candidates = set()
        structure = {}
        bloat = set()
        for path in sorted(operating & facts.keys()):
            entry = facts[path]
            external = _external(path, entry.eager, known)
            missing, test_only = health_static._legacy_symbols(
                path, entry.tree, known, referenced, test_referenced, external=external,
            )
            signals = []
            if missing:
                detail = f"참조 없는 이름 {len(missing)}개 ({', '.join(missing)}) · 테스트 전용 {test_only}개"
                signals.append(health_static._entry("S3", len(missing) / 3, detail))
            if fanout[path] >= p90 or path in cyclic:
                suffix = " · 모듈 최상위 import 순환" if path in cyclic else ""
                signals.append(health_static._entry(
                    "S4", fanout[path] / p90 + (path in cyclic),
                    f"팬아웃 {fanout[path]} (상위 기준 {p90}){suffix}",
                ))
            global_signals[path] = signals
            selected, growth = _tier_one(texts[path], history.get(path, ()))
            if growth:
                bloat.add(path)
            if selected:
                candidates.add(path)
                findings = _tier_two(entry.tree, texts[path])
                if findings:
                    structure[path] = findings
            if missing or path in cyclic or path in structure:
                notices.add(path)
        return {
            "global": global_signals,
            "notices": sorted(notices),
            "candidates": sorted(candidates),
            "structure": structure,
            "append_warnings": sorted(bloat),
            "unexamined": sorted(operating - facts.keys()),
            "parsed_operating": len(parsed & operating),
            "parsed_auxiliary": len(parsed - operating),
        }


def _tier_one(source, changes):
    """Select by independent text and history evidence, with growth as a supplement."""
    lines = [line.expandtabs(4) for line in source.splitlines() if line.strip()]
    deep = sum(len(line) - len(line.lstrip()) >= 16 for line in lines)
    mature = len(changes) >= 3 and changes[0][0] - changes[-1][0] >= GRACE_DAYS * DAY
    recent = changes[:5]
    growth = mature and len(recent) >= 4 and all(
        added > removed and 5 * (added - removed) >= 3 * (added + removed)
        for _, added, removed in recent
    ) and sum(added - removed for _, added, removed in recent) >= 150
    selected = len(lines) >= 150 or deep >= 16 or len(changes) >= 5
    return selected or (growth and len(lines) >= 100), growth


def _method_groups(methods):
    """Count components linked by self state or by direct self calls."""
    names = {method.name for method in methods}
    links = {name: set() for name in names}
    owners = defaultdict(set)
    writes = 0
    for method in methods:
        for node in ast.walk(method):
            if not (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                    and node.value.id in {"self", "cls"}):
                continue
            if node.attr in names:
                links[method.name].add(node.attr)
                links[node.attr].add(method.name)
            else:
                owners[node.attr].add(method.name)
                writes += isinstance(node.ctx, ast.Store)
    for related in owners.values():
        if related:
            anchor = min(related)
            links[anchor].update(related)
            for name in related:
                links[name].add(anchor)
    remaining = set(names)
    components = 0
    while remaining:
        components += 1
        stack = [remaining.pop()]
        while stack:
            connected = links[stack.pop()] & remaining
            remaining.difference_update(connected)
            stack.extend(connected)
    return components, writes


def _logical_lines(node, lines):
    """Count a function's own code lines, leaving out text and nested definitions."""
    first, last = node.lineno, node.end_lineno or node.lineno
    excluded = set()
    stack = list(ast.iter_child_nodes(node))
    while stack:
        child = stack.pop()
        if isinstance(child, health_static._FUNCTIONS + (ast.ClassDef,)):
            start = min([child.lineno] + [item.lineno for item in child.decorator_list])
            excluded.update(range(start, (child.end_lineno or child.lineno) + 1))
            continue
        if isinstance(child, ast.JoinedStr) or (
            isinstance(child, ast.Constant) and isinstance(child.value, str)
        ):
            if (child.end_lineno or child.lineno) > child.lineno:
                excluded.update(range(child.lineno, child.end_lineno + 1))
            continue
        stack.extend(ast.iter_child_nodes(child))
    count = 0
    for number in range(first, last + 1):
        text = lines[number - 1].strip() if number <= len(lines) else ""
        if number not in excluded and text and not text.startswith("#"):
            count += 1
    return count


def _tier_two(tree, source):
    """Report long functions and large classes with fragmented shared state."""
    findings = []
    # R837-1 — AST 줄 번호와 같은 경계(\n·\r\n·\r)로만 자른다(splitlines 는 \f·\u2028 등에서도 자른다)
    lines = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    for node in ast.walk(tree):
        if isinstance(node, health_static._FUNCTIONS):
            span = (node.end_lineno or node.lineno) - node.lineno + 1
            if span > health_common.LIMITS["function_lines"]:
                logical = _logical_lines(node, lines)
                if logical > LOGICAL_FUNCTION_LINES:
                    findings.append({"function": node.name, "lines": span, "logical": logical})
        if isinstance(node, ast.ClassDef):
            methods = [item for item in node.body if isinstance(item, health_static._FUNCTIONS)]
            if len(methods) > 20:
                groups, writes = _method_groups(methods)
                if groups >= 3 and writes:
                    findings.append({
                        "class": node.name, "methods": len(methods),
                        "components": groups, "state_writes": writes,
                    })
    return findings


def _history(paths, revision):
    """Read a bounded, reproducible Git history without changing the checkout."""
    end = int(health_common._git(paths.repo, "show", "-s", "--format=%ct", revision))
    raw = health_common._git(
        paths.repo, "log", "--first-parent", "--no-renames", "--numstat", "-z",
        "--format=%x00%ct", f"--since=@{end - HISTORY_DAYS * DAY}", revision, "--", "*.py",
    )
    history = defaultdict(list)
    stamp = end
    for field in raw.split("\0"):
        if "\t" not in field:
            if field.isdecimal():
                stamp = int(field)
            continue
        added, removed, path = field.split("\t", 2)
        added = added.lstrip("\n")
        if added.isdecimal() and removed.isdecimal():
            history[path].append((stamp, int(added), int(removed)))
    return history


def measure(paths, revision, experiment):
    """Compare full and incremental results on the same immutable Git input."""
    revision = health_common._git(paths.repo, "rev-parse", "--verify", "--end-of-options",
                                 f"{revision}^{{commit}}").strip()
    start = time.perf_counter()
    blobs, operating = health_check._static_blobs(paths, revision)
    texts = health_common._texts(paths.repo, revision, list(blobs), blobs=blobs)
    history = _history(paths, revision)
    result = experiment.compare(texts, blobs, operating, history)
    elapsed = time.perf_counter() - start

    start = time.perf_counter()
    with patch.object(ast, "parse", wraps=ast.parse) as parse:
        baseline = health_static.score(texts, operating, operating=operating)
    baseline_elapsed = time.perf_counter() - start
    expected = {
        path: [item for item in signals if item["signal"] in {"S3", "S4"}]
        for path, signals in baseline.items()
    }
    actual = result.pop("global")
    result["different_global"] = sorted(
        path for path in expected.keys() | actual.keys() if expected.get(path) != actual.get(path)
    )
    result["missing_global"] = {
        path: [item for item in signals if item not in actual.get(path, ())]
        for path, signals in expected.items()
        if any(item not in actual.get(path, ()) for item in signals)
    }
    noticed = set(result["notices"])
    result["sample"] = {
        path: {
            "noticed": path in noticed,
            "tier_two": result["structure"].get(path, []),
            "baseline": baseline.get(path),
        }
        for path in SAMPLES
    }
    result.update(
        revision=revision, operating=len(operating),
        baseline_checked=len(baseline), baseline_notices=sum(map(bool, baseline.values())),
        baseline_ast_calls=parse.call_count, baseline_scoring_seconds=baseline_elapsed,
        experiment_seconds=elapsed,
        ast_calls=result["parsed_operating"] + result["parsed_auxiliary"],
        operating_without_ast=len(operating) - result["parsed_operating"],
        notice_count=len(noticed),
    )
    return result


def main(argv=None):
    """Measure Git revisions in the supplied order and print JSON per round."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-root", type=Path, required=True)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("revisions", nargs="+")
    args = parser.parse_args(argv)
    paths = ProjectPaths("AXCluster", args.config_root.resolve(), str(args.repo.resolve()),
                         scope_of(args.config_root.resolve()))
    experiment = Experiment()
    try:
        for revision in args.revisions:
            print(json.dumps(measure(paths, revision, experiment), ensure_ascii=False), flush=True)
    except health_common.HealthError as exc:
        print(f"[health experiment] {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
