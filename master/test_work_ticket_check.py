"""`#1412` 티켓 대조 — 된 것과 안 된 것, 티켓에 없는 변경, 지운 이름을 부르는 자리.

파일이나 네트워크에 닿지 않는다. 실행: python3 master/test_work_ticket_check.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master.work import ticket_check as C    # noqa: E402

PASS = FAIL = 0
SHOP = '''"""상점."""
from pkg.item import Item

LIMIT = 3
RATE = 2


def price(item):
    """값."""
    # 두 배를 받는다
    return item.cost * 2


def old(item):
    return price(item)


class Shop(Item):
    size = 1

    def buy(self, item):
        return old(item)

    def drop(self):
        return self.size
'''


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    PASS, FAIL = PASS + bool(ok), FAIL + (not ok)
    if not ok:
        print(f"FAIL {name} {detail}")


def job(target: str, type_: str = "수정", kind: str = "함수", code: str = "", files=("pkg/shop.py",)) -> dict:
    return {"id": "A1", "type": type_, "kind": kind, "files": list(files), "target": target, "todo": "한다", "code": code}


def run(new, *items, old: str = SHOP, zero: bool = False) -> C.Found:
    return C.compare({"pkg/shop.py": new}, list(items), lambda _p: old, zero=zero)


def one(new: str, item: dict, **kw) -> tuple:
    line = run(new, item, **kw).lines[0]
    return line.ok, line.why


def test_change():
    more = SHOP.replace("def price(item):", "def price(item, count):")
    check("수정됨", one(more, job("def price(item, count)")) == (True, ""))
    check("그대로", one(SHOP, job("price")) == (False, "price 이 그대로다"))
    check("선언이 다르다", "적힌 선언과 다르다" in one(more, job("price", code="def price(item):\n    ..."))[1])
    check("선언이 같다", one(more, job("price", code="def price(item, count)"))[0] is True)
    check("메서드", one(SHOP.replace("return old(item)", "return 1"), job("Shop.buy", code="def buy(self, item): ..."))[0])
    check("없던 것", "고치기 전에 없었다" in one(SHOP, job("nope"))[1])
    named = SHOP.replace("def old(", "def fee(").replace("return old(", "return fee(")
    check("이름 변경", one(named, job("old", code="def fee(item): ..."))[0] is True, str(one(named, job("old"))))
    check("없어졌다", one(named, job("old")) == (False, "old 이 없어졌다"))


def test_new_and_remove():
    plus = SHOP + "\n\ndef fee(item):\n    return 1\n"
    check("신규", one(plus, job("fee", "신규")) == (True, ""))
    check("신규 없음", one(SHOP, job("fee", "신규")) == (False, "fee 이 없다"))
    check("원래 있던 신규", "고치기 전에도" in one(SHOP, job("price", "신규"))[1])
    less = SHOP.replace("def old(item):\n    return price(item)\n\n\n", "")
    check("제거", one(less, job("old", "제거")) == (True, ""))
    check("제거 안 함", one(SHOP, job("old", "제거")) == (False, "old 이 남아 있다"))
    check("지운 이름", run(less, job("old", "제거")).gone == (("pkg/shop.py", "old"),))
    whole = SHOP[:SHOP.index("class Shop")]
    check("클래스째 지우면 이름 하나", run(whole, job("Shop", "제거", "클래스")).gone == (("pkg/shop.py", "Shop"),))
    check("새 파일", one(SHOP, job("Shop", "신규", "클래스"), old="") == (True, ""))


def test_span():
    check("상수 수정", one(SHOP.replace("LIMIT = 3", "LIMIT = 9"), job("LIMIT = 3", kind="구간"))[0] is True)
    check("그대로", one(SHOP, job("LIMIT = 3", kind="구간")) == (False, "파일이 그대로다"))
    inner = SHOP.replace("item.cost * 2", "item.cost * 5")
    check("품은 함수가 바뀜", one(inner, job("# 두 배를 받는다", kind="구간"))[0] is True)
    far = one(SHOP.replace("RATE = 2", "RATE = 5"), job("LIMIT = 3", kind="구간"))
    check("다른 곳만 바뀜", far[0] is None and "다른 곳" in far[1], str(far))
    less = SHOP.replace("RATE = 2\n", "")
    check("제거", one(less, job("RATE = 2", "제거", "구간"))[0] is True)
    check("제거 안 함", one(SHOP, job("RATE = 2", "제거", "구간"))[0] is False)
    check("신규", one(SHOP + "\nMAX = 1\n", job("MAX = 1", "신규", "구간"))[0] is True)
    check("신규 없음", one(SHOP, job("MAX = 1", "신규", "구간")) == (False, "그 글이 없다"))
    check("없던 글", "없었다" in one(SHOP, job("MAX = 1", kind="구간"))[1])
    check("여러 줄", one(SHOP.replace("RATE = 2", "RATE = 4"), job("LIMIT = 3\n  RATE  =  2", kind="구간"))[0] is True)


def test_extra():
    both = SHOP.replace("item.cost * 2", "item.cost").replace("return self.size", "return 0")
    check("티켓에 없는 함수", run(both, job("price")).extra == ("pkg/shop.py: Shop.drop 을 바꿨다",), str(run(both, job("price"))))
    check("클래스를 맡으면 그 안은 티켓의 일", run(both, job("price, Shop")).extra == ())
    got = run(SHOP.replace("LIMIT = 3", "LIMIT = 9").replace("size = 1", "size = 2"), job("price")).extra
    check("티켓에 없는 줄", len(got) == 2 and "LIMIT = 3" in got[0] and "size = 1" in got[1], str(got))
    check("구간이 맡은 줄", run(SHOP.replace("LIMIT = 3", "LIMIT = 9"), job("LIMIT = 3", kind="구간")).extra == ())
    base = run(SHOP.replace("class Shop(Item)", "class Shop"), job("Shop.buy")).extra
    check("부모를 바꿈", base == ("pkg/shop.py: Shop 의 선언을 바꿨다",), str(base))
    lost = run(SHOP.replace("def old(item):\n    return price(item)\n\n\n", ""), job("price")).extra
    check("티켓에 없이 지움", lost == ("pkg/shop.py: old 을 지웠다",), str(lost))
    check("새 함수와 import 는 적지 않는다", run("import os\n" + SHOP + "\n\ndef _help():\n    return 1\n", job("price")).extra == ())
    got = C.compare({"pkg/shop.py": SHOP, "pkg/z.py": "X = 1\n"}, [job("price")], lambda p: SHOP if "shop" in p else "")
    check("티켓에 없는 파일", got.extra == ("pkg/z.py: 티켓에 없는 파일이다",), str(got.extra))


def test_problems():
    check("구문 오류", "구문 오류" in run("def f(:", job("price")).problems[0])
    check("구문 오류면 항목은 사람이", one("def f(:", job("price"))[0] is None)
    check("빈 함수", "안쪽이 비어 있다" in run(SHOP.replace("return price(item)", "raise NotImplementedError"), job("old")).problems[0])
    check("지운 파일", run(None, job("price")).problems == ("pkg/shop.py: 파일을 지웠다",))
    check("0단계 규칙", any("안쪽을 바꿨다" in p for p in run(SHOP.replace("* 2", "* 3"), job("price"), zero=True).problems))
    check("깨끗하다", run(SHOP.replace("* 2", "* 3"), job("price")).problems == ())
    other = C.compare({"a.md": "x"}, [job("a", files=["a.md"])], lambda _p: "")
    check("파이썬 아님", other.lines[0].ok is None and other.unread == ("a.md",) and not other.problems)


def test_callers():
    files = {"pkg/shop.py": "def price():\n    return old()\n", "pkg/a.py": "from pkg.shop import old\nold()\n",
             "pkg/b.py": "from pkg import shop as s\ns.old()\n", "pkg/c.py": "import pkg.shop\npkg.shop.old()\n",
             "pkg/d.py": "from pkg.other import old\nold()\n", "pkg/e.py": "def old():\n    return 1\nold()\n"}
    got = [r.split(" — ")[0] for r in C.callers(files, [("pkg/shop.py", "old")])]
    check("부르는 자리", got == ["pkg/shop.py 2행", "pkg/a.py 1행", "pkg/b.py 2행", "pkg/c.py 2행"], str(got))
    calls = {"pkg/shop.py": "class Shop:\n    def go(self):\n        self.buy()\n",
             "pkg/a.py": "class Bag:\n    def buy(self):\n        return 1\n\n    def go(self):\n        self.buy()\n",
             "pkg/b.py": "def run(shop):\n    shop.buy()\n"}
    got = [r.split(" — ")[0] for r in C.callers(calls, [("pkg/shop.py", "Shop.buy")])]
    check("메서드", got == ["pkg/shop.py 3행", "pkg/b.py 2행"], str(got))
    check("다시 만들면 없다", C.callers({**files, "pkg/shop.py": "def old():\n    return 1\n"}, [("pkg/shop.py", "old")]) == [])


def test_unusable():
    def why(*args, text: str = SHOP, **kw) -> str:
        return " / ".join(C.unusable([job(*args, **kw)], lambda _p: text))

    check("쓸 수 있다", why("def price(item, count)", code="def price(item, count): ...") == "")
    check("없는 대상", "A1: 수정할 nope 이 시작 지점의 pkg/shop.py 에 없다" == why("nope"), why("nope"))
    check("클래스 이름", "Shop.buy 처럼" in why("buy", "제거"), why("buy", "제거"))
    check("이미 있는 새 이름", "이미 있다" in why("price", "신규"))
    check("새 이름", why("fee", "신규") == "" and why("Shop", "신규", "클래스", text="") == "")
    check("선언을 못 읽음", "읽지 못한다" in why("price", code="def price(("))
    check("이름을 못 읽음", "이름을 읽지 못한다" in why("()"))
    check("구간", why("LIMIT = 3", kind="구간") == "" and "에 없다" in why("LIMIT = 4", kind="구간"))
    check("새 구간", why("MAX = 1", "신규", "구간") == "" and "이미 있다" in why("LIMIT = 3", "신규", "구간"))
    check("깨진 파일", "읽지 못한다" in why("price", text="def f(:"))
    check("파이썬 아님", why("x", files=["a.md"]) == "")


def test_render():
    text = C.render(run(SHOP.replace("LIMIT = 3", "LIMIT = 9"), job("price")))
    check("보일 글", "A1 안 됨 — 수정 `price`: price 이 그대로다" in text and "티켓에 없는데 바뀐 것:" in text, text)


if __name__ == "__main__":
    for fn in [v for k, v in list(globals().items()) if k.startswith("test_")]:
        fn()
    print(f"{'OK' if not FAIL else 'FAIL'} test_work_ticket_check: {PASS}/{PASS + FAIL} 통과")
    sys.exit(1 if FAIL else 0)
