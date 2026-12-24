"""0단계(프리필) 결과를 판정한다 (`#1396`) — 클래스와 선언만 만들고 함수 안쪽은 비우는 단계.

    새 함수      설명(docstring) 뒤에 `raise NotImplementedError` 나 `...` 하나만 있어야 한다
    기존 함수    안쪽이 그대로여야 한다. 지울 수 없다
    그 밖의 줄   import · 값 · 클래스 선언만 더할 수 있다. 원래 있던 줄은 그대로여야 한다

원래 있던 선언을 바꿨는지는 `ticket_check` 가 머지하기 전에 본다. C++ 파일의 판정은 `cpp_ticket` 이 한다 (`#1453`).
"""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass

from . import cpp_ticket, pyskel

DEFS = (ast.FunctionDef, ast.AsyncFunctionDef)

# 하위 티켓의 「지킬 것」 맨 앞에 싣는다. 워커는 이 티켓만 보고 일한다
RULES = """이 티켓은 0단계다. 클래스와 함수의 선언과 설명까지만 만들고, 함수 안쪽은 비워 둔다.

- 새 함수의 안쪽은 설명과 `raise NotImplementedError` 한 줄뿐이다. `__init__` 도 같다.
- 설명에는 하는 일, 받는 값과 돌려주는 값, 실패했을 때 어떻게 하는지를 적는다. 사용자가 읽고 승인하는 글이라 첫 문단은
  이 티켓과 같은 언어로 쓴다.
- 이미 있는 함수의 안쪽과 이미 있는 다른 줄은 바꾸지 않는다.
- 다른 클래스에 요청하는 함수는 이름 · 인자 · 돌려주는 값이 양쪽에서 맞아야 한다.
- 정보가 모자라 선언을 정할 수 없으면 짐작하지 말고 할 수 없다고 보고한다."""


CPP_RULES = """이 티켓은 0단계다. 클래스와 함수의 선언과 설명까지만 만들고, 함수 안쪽은 비워 둔다.

- 새 함수는 `.h` 에 선언하고 `.cpp` 에 임시 안쪽을 만든다. 그래야 빌드된다. 언리얼이 대신 만드는 함수는 선언만 둔다.
- 값을 돌려주는 함수의 임시 안쪽은 `return {};` 한 줄이다. 참조를 돌려주면 `static const T Temp;` 와 `return Temp;` 두 줄이다.
- 돌려주는 값이 없는 함수, 생성자, 소멸자는 안쪽을 비운다. 부모 함수를 불러야 하면 `Super::` 호출만 둔다.
- 임시 안쪽에 `return false;` 나 `return nullptr;` 처럼 값을 적지 않는다. 다 만든 함수와 구별할 수 없다.
- 설명은 선언 바로 위에 주석으로 적는다. 하는 일, 받는 값과 돌려주는 값, 실패했을 때 어떻게 하는지를 적는다. 사용자가
  읽고 승인하는 글이라 첫 문단은 이 티켓과 같은 언어로 쓴다.
- 이미 있는 함수의 안쪽과 이미 있는 다른 줄은 바꾸지 않는다.
- 다른 클래스에 요청하는 함수는 이름 · 인자 · 돌려주는 값이 양쪽에서 맞아야 한다.
- 정보가 모자라 선언을 정할 수 없으면 짐작하지 말고 할 수 없다고 보고한다."""


@dataclass(frozen=True)
class Declared:
    """새로 만들거나 고친 선언 하나."""

    file: str
    name: str
    text: str
    about: str
    new: bool


def _scopes(tree) -> dict[str, list]:
    """이름 → 그 안의 문장들. 모듈은 빈 이름이고, 클래스 안의 클래스까지 내려간다."""
    out = {"": tree.body}

    def down(prefix: str, body) -> None:
        for n in body:
            if isinstance(n, ast.ClassDef):
                out[prefix + n.name] = n.body
                down(f"{prefix}{n.name}.", n.body)

    down("", tree.body)
    return out


def _named(scopes: dict, kinds) -> dict[str, list]:
    """이름 → 정의들. property 의 getter 와 setter 처럼 같은 이름이 여럿일 수 있다."""
    out: dict[str, list] = {}
    for at, body in scopes.items():
        for n in body:
            if isinstance(n, kinds):
                out.setdefault(f"{at}.{n.name}" if at else n.name, []).append(n)
    return out


def _is_text(n) -> bool:
    return isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)


def _inside(fn) -> list[str]:
    """설명을 뺀 함수 안쪽."""
    return [ast.dump(s) for i, s in enumerate(fn.body) if not (i == 0 and _is_text(s) and isinstance(s.value.value, str))]


def _type_only(n) -> bool:
    """`if TYPE_CHECKING:` 아래에 import 만 있나 — 서로 가리키는 클래스에 필요하다."""
    if not isinstance(n, ast.If) or n.orelse:
        return False
    name = n.test.attr if isinstance(n.test, ast.Attribute) else getattr(n.test, "id", "")
    return name == "TYPE_CHECKING" and all(isinstance(s, (ast.Import, ast.ImportFrom)) for s in n.body)


def _exports(n) -> bool:
    return isinstance(n, ast.Assign) and [getattr(t, "id", "") for t in n.targets] == ["__all__"]


def _loose(n) -> bool:
    """바꿔도 동작이 달라지지 않는 줄."""
    return isinstance(n, (ast.Import, ast.ImportFrom, ast.Pass)) or _is_text(n) or _type_only(n) or _exports(n)


def _value(n) -> bool:
    """값이나 필드 선언인가. 계산을 숨길 수 있는 lambda 와 반복식은 받지 않는다."""
    logic = (ast.Lambda, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
    return isinstance(n, (ast.Assign, ast.AnnAssign)) and not any(isinstance(x, logic) for x in ast.walk(n))


def _lines(old: list, new: list, at: str) -> list[str]:
    """정의가 아닌 줄을 대조한다."""
    def plain(body) -> list:
        return [n for n in body if not isinstance(n, (*DEFS, ast.ClassDef)) and not _loose(n)]

    where = f"{at}: " if at else ""
    had, have = [ast.dump(n) for n in plain(old)], [ast.dump(n) for n in plain(new)]
    out = [f"{where}원래 있던 줄을 바꾸거나 지웠다 — {ast.unparse(n)[:80]}" for n in plain(old) if ast.dump(n) not in have]
    return out + [f"{where}선언이 아닌 줄을 더했다 ({n.lineno}행) — {ast.unparse(n)[:80]}" for n in plain(new)
                  if ast.dump(n) not in had and not _value(n)]


def _one(before: str, after: str) -> list[str]:
    new_tree, why = pyskel.parse(after)
    if new_tree is None:
        return [f"구문 오류 — {why}"]
    old_tree, why = pyskel.parse(before)
    if old_tree is None:
        return [f"고치기 전 파일을 읽지 못해 대조할 수 없다 — {why}"]
    old, new = _scopes(old_tree), _scopes(new_tree)
    had, have = _named(old, DEFS), _named(new, DEFS)
    out = [f"{n}: 원래 있던 클래스를 지웠다" for n in old if n not in new]
    for name, fns in had.items():
        if name not in have:
            out.append(f"{name}: 원래 있던 함수를 지웠다")
        elif [_inside(f) for f in have[name][:len(fns)]] != [_inside(f) for f in fns]:
            out.append(f"{name}: 원래 있던 함수의 안쪽을 바꿨다")
    for name, fns in have.items():
        out += [f"{name}: 안쪽을 비우지 않았다 ({f.lineno}행) — 0단계에서는 설명과 raise NotImplementedError 만 둔다"
                for f in fns[len(had.get(name, [])):] if not pyskel._is_stub(f)]
    for at, body in new.items():
        out += _lines(old.get(at, []), body, at)
    return out


def supported(path: str) -> bool:
    """0단계와 다음 사이클이 받는 파일인가."""
    return path.endswith(".py") or cpp_ticket.is_cpp(path)


def check(files: dict, baseline) -> list[str]:
    """0단계 결과의 위반 문장들. 없으면 빈 목록. `baseline(파일)` 은 고치기 전 본문이고 없던 파일은 빈 값이다."""
    out = []
    for path, text in files.items():
        if not supported(path):
            out.append(f"{path}: 0단계는 파이썬과 C++ 파일만 받는다")
        elif baseline is None:
            out.append(f"{path}: 고치기 전 본문을 구하지 못해 대조할 수 없다")
        elif cpp_ticket.is_cpp(path):
            out += [f"{path}: {line}" for line in cpp_ticket.zero(baseline(path) or "", text)]
        else:
            out += [f"{path}: {line}" for line in _one(baseline(path) or "", text)]
    return out


# ── 머지 전에 사람이 볼 선언 ────────────────────────────────────────────

def _about(n) -> str:
    return " ".join((ast.get_docstring(n) or "").split("\n\n")[0].split())


def _head(n) -> str:
    if isinstance(n, ast.ClassDef):
        bases = ", ".join(ast.unparse(b) for b in [*n.bases, *(k.value for k in n.keywords)])
        return f"class {n.name}({bases})" if bases else f"class {n.name}"
    marks = "".join(f"@{ast.unparse(d)} " for d in n.decorator_list)
    back = f" -> {ast.unparse(n.returns)}" if n.returns else ""
    return f"{marks}{'async ' if isinstance(n, ast.AsyncFunctionDef) else ''}def {n.name}({ast.unparse(n.args)}){back}"


def _declared_cpp(files: dict, baseline) -> list[Declared]:
    """C++ 파일의 선언. 헤더에 있는 함수는 헤더 것만 적는다."""
    known = {u.name for p, t in files.items() if p.endswith(cpp_ticket.HEADERS) for u in cpp_ticket.read(t).units}
    out = []
    for path, text in files.items():
        old = baseline(path) or ""
        had = {u.name for u in cpp_ticket.read(old).units}
        out += [Declared(path, u.name, u.head, u.about, u.name not in had) for u in cpp_ticket.declared(old, text)
                if path.endswith(cpp_ticket.HEADERS) or cpp_ticket._plain(u.name) not in known]
    return out


def declared(files: dict, baseline) -> list[Declared]:
    """새로 만들거나 선언 · 설명이 바뀐 클래스와 함수. 파일에 적힌 순서다."""
    out = _declared_cpp({p: t for p, t in files.items() if cpp_ticket.is_cpp(p)}, baseline)
    for path, text in files.items():
        if cpp_ticket.is_cpp(path):
            continue
        trees = [pyskel.parse(t)[0] for t in (baseline(path) or "", text)]
        if None in trees:
            raise ValueError(f"{path} 를 읽지 못해 선언 목록을 만들 수 없다")
        old, new = (_named(_scopes(t), (*DEFS, ast.ClassDef)) for t in trees)
        found = []
        for name, nodes in new.items():
            was = [(_head(n), _about(n)) for n in old.get(name, [])]
            found += [(n.lineno, Declared(path, name, _head(n), _about(n), not was)) for n in nodes
                      if (_head(n), _about(n)) not in was]
        out += [d for _, d in sorted(found, key=lambda p: p[0])]
    return out


def render(items: list[Declared]) -> str:
    """선언 목록을 파일별로 적는다."""
    out, last = [], None
    for d in items:
        if d.file != last:
            out += ([""] if out else []) + [f"**{d.file}**", ""]
            last = d.file
        depth = "  " * (d.name.count("::") if cpp_ticket.is_cpp(d.file) else d.name.count("."))
        out.append(f"{depth}- {'신규' if d.new else '변경'} `{d.text}`" + (f" — {d.about}" if d.about else " — 설명 없음"))
    return "\n".join(out)


# ── 다음 사이클 — 비워 둔 함수를 채우고, 더하고 고친다 (`#1405`) ─────────────────────────

# 하위 티켓의 「지킬 것」 맨 앞에 싣는다
WORK_RULES = """이 티켓은 분산작업 브랜치에 이미 있는 코드에 기능을 더하거나 고친다.

- 작업 항목에 적힌 것만 한다. 항목의 종류대로 새로 만들고, 고치고, 지운다. 항목에 선언이 적혀 있으면 그대로 쓴다.
- 항목이 가리키는 함수와 새로 만든 함수는 안쪽까지 쓴다. `raise NotImplementedError` 를 남기지 않는다.
- 항목에 없는 기존 클래스와 함수는 바꾸지 않는다. 다른 티켓이 그것을 보고 동시에 일한다.
- 안에서만 쓰는 보조 함수는 더할 수 있다.
- 이 티켓에 없는 함수는 아직 비어 있을 수 있다. 채우지 말고, 선언과 설명을 믿고 부른다.
- 항목에 없는 것을 바꿔야만 할 수 있으면 짐작하지 말고 무엇을 왜 바꿔야 하는지 적어 할 수 없다고 보고한다."""

CPP_WORK_RULES = """이 티켓은 분산작업 브랜치에 이미 있는 코드에 기능을 더하거나 고친다.

- 작업 항목에 적힌 것만 한다. 항목의 종류대로 새로 만들고, 고치고, 지운다. 항목에 선언이 적혀 있으면 그대로 쓴다.
- 항목이 가리키는 함수와 새로 만든 함수는 안쪽까지 쓴다. 비워 둔 표시인 `return {};` 와 `static const T Temp;` 를 남기지
  않는다. 정말 빈 값을 돌려줄 때는 `return false;` 나 `return TArray<UItem*>();` 처럼 값을 적는다.
- 새 함수는 `.h` 의 선언과 `.cpp` 의 안쪽을 함께 만든다.
- 항목에 없는 기존 클래스와 함수는 바꾸지 않는다. 다른 티켓이 그것을 보고 동시에 일한다.
- 안에서만 쓰는 보조 함수는 더할 수 있다. 쓰는 클래스의 헤더를 `#include` 한다.
- 이 티켓에 없는 함수는 아직 비어 있을 수 있다. 채우지 말고, 선언과 설명을 믿고 부른다.
- 항목에 없는 것을 바꿔야만 할 수 있으면 짐작하지 말고 무엇을 왜 바꿔야 하는지 적어 할 수 없다고 보고한다."""


def _rules(files, python: str, cpp: str) -> str:
    """파일의 언어에 맞는 규칙. 둘이 섞였으면 둘 다 싣는다."""
    mine = [cpp] if any(map(cpp_ticket.is_cpp, files)) else []
    return "\n\n".join([python] * (not mine or any(f.endswith(".py") for f in files)) + mine)


def zero_rules(files) -> str:
    """0단계 티켓의 「지킬 것」 맨 앞에 싣는 글."""
    return _rules(files, RULES, CPP_RULES)


def work_rules(files) -> str:
    """다음 사이클 티켓의 「지킬 것」 맨 앞에 싣는 글."""
    return _rules(files, WORK_RULES, CPP_WORK_RULES)


_BLANK_ON_PURPOSE = {"abstractmethod", "overload"}


def _last(node) -> str:
    """`a.b.C[T]` 의 C."""
    while isinstance(node, (ast.Subscript, ast.Call)):
        node = node.value if isinstance(node, ast.Subscript) else node.func
    return node.attr if isinstance(node, ast.Attribute) else getattr(node, "id", "")


def empty(files: dict) -> list[Declared]:
    """안쪽이 빈 함수. 추상 함수와 Protocol 처럼 원래 비워 두는 것은 뺀다. 파이썬과 C++ 파일만 본다."""
    out = []
    for path, text in files.items():
        if cpp_ticket.is_cpp(path):
            out += [Declared(path, u.name, u.head, u.about, False) for u in cpp_ticket.empty(text or "")]
            continue
        if not path.endswith(".py"):
            continue
        tree, why = pyskel.parse(text or "")
        if tree is None:
            raise ValueError(f"{path} 를 읽지 못해 빈 함수를 찾을 수 없다 — {why}")
        scopes = _scopes(tree)
        protocols = {name for name, nodes in _named(scopes, ast.ClassDef).items()
                     if any(_last(b) == "Protocol" for n in nodes for b in n.bases)}
        found = [(f.lineno, Declared(path, name, _head(f), _about(f), False))
                 for name, fns in _named(scopes, DEFS).items() if name.rpartition(".")[0] not in protocols
                 for f in fns if pyskel._is_stub(f) and not _BLANK_ON_PURPOSE & {_last(d) for d in f.decorator_list}]
        out += [d for _, d in sorted(found, key=lambda p: p[0])]
    return out


def _targets(text: str) -> set[str]:
    """항목의 대상이 가리키는 이름들. `class Shop(Base)` · `Shop.buy(item) -> bool` · `def f(), def g()` 를 읽는다."""
    text, was = str(text or "").replace("`", ""), None
    while text != was:
        text, was = re.sub(r"\([^()]*\)|\[[^\[\]]*\]", "", text), text
    text = re.sub(r"->\s*[\w.]+", "", text)
    heads = (re.match(r"\s*(?:async\s+)?(?:class\s+|def\s+)?([^\W\d][\w.]*)", part) for part in re.split(r"[,·\n]", text))
    return {m.group(1).strip(".") for m in heads if m}


def assigned(d: Declared, items) -> bool:
    """항목이 이 함수나 그 함수를 품은 클래스를 가리키나. C++ 은 항목이 헤더만 적었어도 그 클래스를 맡은 것으로 본다."""
    if cpp_ticket.is_cpp(d.file):
        return any(any(map(cpp_ticket.is_cpp, it.get("files") or [])) and it.get("kind") != "구간"
                   and cpp_ticket.covers(cpp_ticket.targets(it.get("target")), d.name) for it in items)
    parts = d.name.split(".")
    mine = {".".join(parts[:i]) for i in range(1, len(parts) + 1)}
    return any(d.file in (it.get("files") or []) and mine & _targets(it.get("target")) for it in items)


def missed(files: dict, items) -> list[Declared]:
    """비어 있는데 어느 항목도 가리키지 않는 함수."""
    return [d for d in empty(files) if not assigned(d, items)]


def unfilled(files: dict, items, baseline) -> list[str]:
    """채우지 않은 함수의 위반 문장들 — 맡은 것과, 이번에 새로 만들고 비워 둔 것."""
    try:
        had = {(d.file, d.name) for d in empty({p: baseline(p) or "" for p in files})}
        return [f"{d.file}: {d.name}: 안쪽이 비어 있다 — 이 티켓에서 채운다" for d in empty(files)
                if assigned(d, items) or (d.file, d.name) not in had]
    except ValueError as e:
        return [str(e)]


def filled(files: dict, baseline) -> list[Declared]:
    """고치기 전에는 비어 있었고 지금은 채운 함수."""
    left = {(d.file, d.name) for d in empty(files)}
    here = {path: set(_named(_scopes(pyskel.parse(text)[0]), DEFS)) for path, text in files.items() if path.endswith(".py")}
    here |= {path: {u.name for u in cpp_ticket.read(text).units} for path, text in files.items() if cpp_ticket.is_cpp(path)}
    return [d for d in empty({p: baseline(p) or "" for p in files})
            if (d.file, d.name) not in left and d.name in here[d.file]]
