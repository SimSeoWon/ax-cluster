"""Redmine 직접 REST 호출이 master/redmine.py 밖으로 퍼지지 않게 확인한다 (#1177)."""
from __future__ import annotations

import ast
import re
import unittest
import warnings
from pathlib import Path


_MASTER = Path(__file__).resolve().parent
_REPO = _MASTER.parent
_REDMINE_ROUTE = re.compile(
    r"(?:^|/)(?:issues(?:/[^/?\s]+(?:/relations)?)?|issue_statuses|trackers|"
    r"enumerations/issue_priorities|projects(?:/[^/?\s]+/(?:versions|wiki/[^/?\s]+))?|"
    r"(?:versions|relations)/[^/?\s]+)\.json(?=$|[?&#\s])"
)
_HTTP_CALL = re.compile(
    r"(?:urllib\.request\.(?:Request|urlopen|build_opener)|"
    r"(?:requests|httpx)(?:\.\w+)*\.(?:get|post|put|patch|delete|request|Session|Client))"
)


def _import_aliases(nodes: list[ast.AST]) -> dict[str, str]:
    aliases = {}
    for node in nodes:
        if isinstance(node, ast.Import):
            for name in node.names:
                local = name.name.split(".", 1)[0]
                aliases[name.asname or local] = name.name if name.asname else local
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            for name in node.names:
                aliases[name.asname or name.name] = f"{node.module}.{name.name}"
    return aliases


def _qualified_name(node: ast.AST, aliases: dict[str, str]) -> str:
    if isinstance(node, ast.Name):
        return aliases.get(node.id, node.id)
    if isinstance(node, ast.Attribute):
        return f"{_qualified_name(node.value, aliases)}.{node.attr}"
    if isinstance(node, ast.Call):
        return _qualified_name(node.func, aliases)
    return ""


def _string_shape(node: ast.AST) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(_string_shape(part) for part in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _string_shape(node.left) + _string_shape(node.right)
    return "{}"


def _violations(source: str, filename: str = "<unknown>") -> list[tuple[int, str]]:
    """같은 모듈의 경로·전송 구문을 대조한다. 동적으로 조립된 모든 호출까지 추적하지는 않는다."""
    with warnings.catch_warnings():
        # 이 검사의 관심사는 REST 호출이다. 기존 문자열 이스케이프 경고는 숨긴다.
        warnings.filterwarnings("ignore", message="invalid escape sequence", category=DeprecationWarning)
        warnings.filterwarnings("ignore", message="invalid escape sequence", category=SyntaxWarning)
        nodes = list(ast.walk(ast.parse(source, filename)))
    aliases = _import_aliases(nodes)
    has_transport = any(
        isinstance(node, ast.Call) and _HTTP_CALL.fullmatch(_qualified_name(node.func, aliases))
        for node in nodes
    )
    standalone_strings = {node.value for node in nodes if isinstance(node, ast.Expr)}
    # #1308 R696-2 — f-string·+ 연결의 안쪽 조각은 따로 평가하지 않는다(바깥 표현식 모양 하나로 판정)
    nested = {child for node in nodes if isinstance(node, (ast.JoinedStr, ast.BinOp))
              for child in ast.walk(node) if child is not node}
    violations = set()
    for node in nodes:
        if node in standalone_strings or node in nested \
                or not isinstance(node, (ast.Constant, ast.JoinedStr, ast.BinOp)):
            continue
        value = _string_shape(node)
        if value.casefold() == "x-redmine-api-key":
            violations.add((node.lineno, "Redmine API 키 헤더"))
        elif has_transport and "/api/v1/redmine/" not in value and _REDMINE_ROUTE.search(value):
            violations.add((node.lineno, "Redmine REST 경로와 직접 HTTP 전송"))
    return sorted(violations)


class TestRedmineSingleModule(unittest.TestCase):
    def test_master_redmine_http_only_in_canonical_module(self):
        found = []
        for path in sorted(_MASTER.rglob("*.py")):
            relative = path.relative_to(_MASTER)
            if relative == Path("redmine.py") or path.name.startswith("test_") or "tests" in relative.parts:
                continue
            for line, reason in _violations(path.read_text(encoding="utf-8"), str(relative)):
                found.append(f"{path.relative_to(_REPO)}:{line}: {reason}")
        self.assertFalse(found, "\n".join(found))

    def test_detects_seeded_bypasses(self):
        examples = (
            'from urllib.request import urlopen as get\nget(f"{base}/issues/{number}.json?include=journals")',
            'import urllib.request\nurl = base + "/issues.json"\nurllib.request.Request(url, method="POST")',
            'import requests as http\nhttp.put(f"{base}/projects/{slug}/versions.json", json=payload)',
            'headers = {"X-Redmine-Api-Key": key}',
        )
        for source in examples:
            with self.subTest(source=source):
                self.assertTrue(_violations(source))

    def test_allows_the_canonical_helper_and_queue_proxy(self):
        source = '''"""문서 예시: /issues.json, X-Redmine-API-Key."""
from urllib.request import Request, urlopen
from master.redmine import public_json

def read_issues(opener=urlopen):
    # 구형 예시: urlopen("/issues.json")
    return public_json("/issues.json", opener=opener)
'''
        self.assertEqual(_violations(source), [])
        # #1308 R696-2 — 프록시 예외 사례는 _REDMINE_ROUTE 에 실제로 걸리는 .json 경로여야 예외 분기를 검증한다
        proxy = 'f"{queue}/api/v1/redmine/issues/{number}.json"'
        self.assertTrue(_REDMINE_ROUTE.search("/api/v1/redmine/issues/{}.json"))
        self.assertEqual(_violations(f'from urllib.request import Request\nRequest({proxy})'), [])
        # f-string·+ 연결 안쪽 상수(/issues.json)를 따로 평가하면 정상 프록시가 오탐된다 — 바깥 표현식만 본다
        self.assertEqual(_violations('import requests\nrequests.get(f"{queue}/api/v1/redmine/{x}/issues.json")'), [])
        self.assertEqual(_violations('import requests\nrequests.get(".../api/v1/redmine/" + "issues.json")'), [])
        self.assertEqual(_violations('import requests\nrequests.get(f"{host}/projects/usage.jsonl")'), [])


if __name__ == "__main__":
    unittest.main()
