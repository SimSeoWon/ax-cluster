"""`#1285` — `health_check` 의 재노출이 되살아나면 여기서 막는다.

`#1280` 이 `health_check.py` 를 `health_common`·`health_metrics`·`health_marks`·`health_warnings` 로
나누면서 옮긴 이름을 전부 다시 노출했다. 그 재노출은 후속 에이전트를 정본 모듈 대신 `health_check` 에
기대게 했다(H8 재검사 지적). 계약 셋:

    ① `health_check.py` 에 `noqa: F401` 재노출이 없다
    ② `health_check` 가 `health_*` 모듈에서 가져온 이름은 그 파일 안에서 실제로 쓴다
    ③ 운영 코드(`master`·`client`)가 `health_check` 에서 읽는 이름은 그 모듈이 직접 정의했거나
       기준 값(`RULE_VERSION`·`STATIC_PROJECT`·`STATIC_RULE_VERSION` — `health_common.setting` 이 읽는 자리)이다

`.venv/bin/python master/test_no_health_reexport.py`
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HC = ROOT / "master" / "health_check.py"
KNOBS = {"RULE_VERSION", "STATIC_PROJECT", "STATIC_RULE_VERSION"}
PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def own_names(tree: ast.Module) -> set:
    """모듈 최상위에서 직접 정의한 이름(함수·클래스·대입)."""
    out = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            out |= {t.id for t in targets if isinstance(t, ast.Name)}
    return out


def unused_health_imports(tree: ast.Module) -> list:
    """`health_*` 모듈에서 가져왔지만 본문에서 쓰지 않는 이름."""
    imported = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("health_"):
            for a in node.names:
                imported[a.asname or a.name] = node.module
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    return sorted(name for name in imported if name not in used)


def foreign_reads(src: str, allowed: set) -> list:
    """`health_check` 별칭으로 읽는 이름 중 허용 밖인 것."""
    tree = ast.parse(src)
    aliases, out = set(), []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for a in node.names:
                if a.name == "health_check":
                    aliases.add(a.asname or a.name)
            if (node.module or "").endswith("health_check"):
                out += [a.name for a in node.names if a.name not in allowed]
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.name.endswith("health_check"):
                    aliases.add(a.asname or a.name.split(".")[-1])
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
                and node.value.id in aliases and node.attr not in allowed:
            out.append(node.attr)
    return sorted(set(out))


def _sources():
    for base in ("master", "client"):
        for p in sorted((ROOT / base).rglob("*.py")):
            if p.name.startswith("test_") or "__pycache__" in p.parts or p == HC:
                continue
            yield p


def main() -> int:
    src = HC.read_text(encoding="utf-8")
    tree = ast.parse(src)
    check("① health_check 에 noqa: F401 재노출이 없다", "noqa: F401" not in src)
    unused = unused_health_imports(tree)
    check("② health_* 에서 가져온 이름은 모두 쓴다", not unused, ", ".join(unused))
    allowed = own_names(tree) | KNOBS
    bad = {}
    for p in _sources():
        got = foreign_reads(p.read_text(encoding="utf-8"), allowed)
        if got:
            bad[str(p.relative_to(ROOT))] = got
    check("③ 운영 코드는 health_check 자기 이름·기준 값만 읽는다", not bad, str(bad))
    probe = "from master import health_check as hc\nhc.suspects(p)\nhc.run_scope(p)\n"
    check("③ 검출기가 옮긴 이름 읽기를 잡는다(대역)", foreign_reads(probe, allowed) == ["suspects"],
          str(foreign_reads(probe, allowed)))
    probe = "from .health_check import metrics, RULE_VERSION\n"
    check("③ 검출기가 from-import 도 잡는다(대역)", foreign_reads(probe, allowed) == ["metrics"])
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_no_health_reexport: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
