"""`#1396` 0단계 판정 — 새 함수는 비어 있고, 원래 있던 것은 그대로여야 한다.

파일이나 네트워크에 닿지 않는다. 실행: python3 master/test_work_prefill.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master.work import prefill as P    # noqa: E402

PASS = FAIL = 0
OLD = '''"""상점."""
import os

LIMIT = 3


def price(item):
    """값을 돌려준다."""
    return item.cost * 2


class Shop:
    """상점."""

    size: int = 1

    @property
    def name(self):
        return "s"

    @name.setter
    def name(self, value):
        self._n = value
'''
NEW = '''"""인벤토리."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pkg.shop import Shop

__all__ = ["Inventory"]
LIMIT = 10


@dataclass
class Inventory:
    """가진 물건을 센다."""

    items: list = field(default_factory=list)

    def add(self, item: str, count: int = 1) -> bool:
        """물건을 넣는다. 자리가 없으면 False.

        둘째 문단.
        """
        raise NotImplementedError

    async def sync(self, shop: Shop) -> None:
        raise NotImplementedError("0단계")

    class Slot:
        def free(self) -> bool: ...
'''


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def judge(after: str, before: str = "", path: str = "pkg/x.py") -> list[str]:
    return P.check({path: after}, lambda _p: before)


def passes(name: str, after: str, before: str = "") -> None:
    got = judge(after, before)
    check(f"통과 — {name}", got == [], str(got))


def blocks(name: str, needle: str, after: str, before: str = "") -> None:
    got = judge(after, before)
    check(f"거절 — {name}", len(got) == 1 and needle in got[0], str(got))


def swap(old: str, new: str) -> str:
    assert old in OLD, old
    return OLD.replace(old, new, 1)


def test_new_file():
    passes("비운 새 파일", NEW)
    blocks("구현한 메서드", "Inventory.add: 안쪽을 비우지 않았다", NEW.replace("        raise NotImplementedError\n", "        return True\n", 1))
    blocks("구현한 __init__", "A.__init__: 안쪽을", "class A:\n    def __init__(self):\n        self.x = 1\n")
    blocks("비운 줄 앞의 계산", "f: 안쪽을", "def f():\n    x = 1\n    raise NotImplementedError\n")
    blocks("pass", "f: 안쪽을", "def f():\n    pass\n")
    blocks("안쪽 클래스의 구현", "A.B.f: 안쪽을", "class A:\n    class B:\n        def f(self):\n            return 1\n")
    blocks("실행하는 줄", "선언이 아닌 줄을 더했다 (1행)", "print(1)\n")
    blocks("if 안에 숨긴 함수", "선언이 아닌 줄", "if True:\n    def f():\n        return 1\n")
    blocks("lambda", "선언이 아닌 줄", "f = lambda x: x + 1\n")
    blocks("구문 오류", "구문 오류", "def f(:\n")


def test_existing_file():
    passes("그대로", OLD, OLD)
    passes("메서드를 더함", OLD + "\n    def buy(self, item):\n        raise NotImplementedError\n", OLD)
    passes("설명만 고침", swap("값을 돌려준다.", "값을 원으로 돌려준다."), OLD)
    passes("import 와 값을 더함", swap("import os\n", "import os\nimport re\n\nMAX = 5\n"), OLD)
    blocks("안쪽을 바꿈", "price: 원래 있던 함수의 안쪽을", swap("* 2", "* 3"), OLD)
    blocks("원래 함수를 비움", "price: 원래 있던 함수의 안쪽을", swap("return item.cost * 2", "raise NotImplementedError"), OLD)
    blocks("setter 만 바꿈", "Shop.name: 원래 있던 함수의 안쪽을", swap("self._n = value", "self._n = 0"), OLD)
    blocks("함수를 지움", "price: 원래 있던 함수를 지웠다", swap('def price(item):\n    """값을 돌려준다."""\n    return item.cost * 2\n', ""), OLD)
    blocks("값을 바꿈", "원래 있던 줄을", swap("LIMIT = 3", "LIMIT = 4"), OLD)
    blocks("필드를 바꿈", "Shop: 원래 있던 줄을", swap("size: int = 1", "size: int = 2"), OLD)
    got = judge('"""상점."""\nimport os\n\nLIMIT = 3\n\n\ndef price(item):\n    return item.cost * 2\n', OLD)
    check("클래스를 지움", any("Shop: 원래 있던 클래스를 지웠다" in g for g in got), str(got))


def test_cannot_compare():
    check("파이썬도 C++ 도 아님", "파이썬과 C++ 파일만" in judge("x", path="a.md")[0])
    check("원본을 못 구함", "대조할 수 없다" in P.check({"a.py": NEW}, None)[0])
    check("원본이 깨짐", "고치기 전 파일을 읽지 못해" in judge(NEW, "def (")[0])
    check("새 파일의 원본은 없다", P.check({"a.py": NEW}, lambda _p: None) == [])


def test_declared():
    got = P.declared({"pkg/i.py": NEW}, lambda _p: "")
    check("새 선언을 순서대로", [d.name for d in got] == ["Inventory", "Inventory.add", "Inventory.sync", "Inventory.Slot",
                                                   "Inventory.Slot.free"] and all(d.new for d in got), str(got))
    text = P.render(got)
    check("선언과 설명 첫 문단", "- 신규 `class Inventory` — 가진 물건을 센다." in text
          and "  - 신규 `def add(self, item: str, count: int=1) -> bool` — 물건을 넣는다. 자리가 없으면 False.\n" in text
          and "`async def sync(self, shop: Shop) -> None` — 설명 없음" in text, text)
    after = swap("값을 돌려준다.", "값을 원으로 돌려준다.") + "\n    def buy(self):\n        raise NotImplementedError\n"
    got = P.declared({"pkg/s.py": after}, lambda _p: OLD)
    check("바뀐 것만", [(d.name, d.new) for d in got] == [("price", False), ("Shop.buy", True)], str(got))
    check("바뀐 것이 없으면 비어 있다", P.declared({"pkg/s.py": OLD}, lambda _p: OLD) == [])


FILL = '''from abc import ABC, abstractmethod
from typing import Protocol


class Store(Protocol):
    def save(self) -> None: ...


class Inventory(ABC):
    """가진 물건을 센다."""

    def add(self, item, count: int = 1) -> bool:
        """물건을 넣는다."""
        raise NotImplementedError

    def left(self) -> int:
        """남은 자리."""
        raise NotImplementedError

    def size(self) -> int:
        return 3

    @abstractmethod
    def name(self) -> str:
        raise NotImplementedError


def total(items) -> int:
    """모두 더한다."""
    raise NotImplementedError
'''


def job(target: str, file: str = "pkg/i.py") -> dict:
    return {"id": "A1", "files": [file], "target": target}


def names(found) -> list[str]:
    return [d.name for d in found]


def test_empty():
    files = {"pkg/i.py": FILL, "docs/a.md": "x"}
    check("빈 함수만 파일 순서로", names(P.empty(files)) == ["Inventory.add", "Inventory.left", "total"], str(P.empty(files)))
    every = ["Inventory.add", "Inventory.left", "total"]
    for target, left in (("class Inventory", ["total"]), ("class Inventory(ABC)", ["total"]), ("Inventory", ["total"]),
                         ("def Inventory.add(self, item, count: int = 1) -> bool", ["Inventory.left", "total"]),
                         ("`Inventory.add(x=f(1, 2)), Inventory.left()`", ["total"]), ("def total(items: list[int]) -> int", every[:2]),
                         ("async def total()", every[:2]), ("add", every), ("인벤토리 전체", every), ("class Inv", every), ("", every)):
        check(f"티켓에 없는 함수 — {target}", names(P.missed(files, [job(target)])) == left, str(P.missed(files, [job(target)])))
    check("다른 파일의 항목은 맡은 것이 아니다", names(P.missed(files, [job("class Inventory", "pkg/x.py")])) == every)
    try:
        P.empty({"pkg/i.py": "def f(:"})
        said = "읽었다"
    except ValueError as e:
        said = str(e)
    check("못 읽는 파일은 알린다", "pkg/i.py 를 읽지 못해" in said, said)


def test_unfilled():
    def left(text: str, target: str = "class Inventory", was: str = FILL) -> list[str]:
        return P.unfilled({"pkg/i.py": text}, [job(target)], lambda _p: was)

    done = FILL.replace('물건을 넣는다."""\n        raise NotImplementedError', '물건을 넣는다."""\n        return True')
    both = done.replace('남은 자리."""\n        raise NotImplementedError', '남은 자리."""\n        return 1')
    check("덜 채움", left(done) == ["pkg/i.py: Inventory.left: 안쪽이 비어 있다 — 이 티켓에서 채운다"], str(left(done)))
    check("다 채우면 통과", left(both) == [], str(left(both)))
    check("맡지 않은 빈 함수는 둔다", left(done, "Inventory.add") == [])
    helper = both + "\n\ndef helper():\n    raise NotImplementedError\n"
    check("새로 만들고 비워 둠", len(left(helper)) == 1 and "helper" in left(helper)[0], str(left(helper)))
    check("새 파일", len(left(FILL, was="")) == 3)
    check("깨진 파일", "읽지 못해" in left("def f(:")[0])
    got = P.filled({"pkg/i.py": done}, lambda _p: FILL)
    check("채운 함수", names(got) == ["Inventory.add"] and got[0].about == "물건을 넣는다.", str(got))
    check("지운 함수는 채운 것이 아니다", P.filled({"pkg/i.py": "X = 1\n"}, lambda _p: FILL) == [])


if __name__ == "__main__":
    for fn in [v for k, v in list(globals().items()) if k.startswith("test_")]:
        fn()
    print(f"{'OK' if not FAIL else 'FAIL'} test_work_prefill: {PASS}/{PASS + FAIL} 통과")
    sys.exit(1 if FAIL else 0)
