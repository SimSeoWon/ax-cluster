"""`#1387` 조각 묶기 — 관계와 같은 파일로 묶고, 처리 순서를 정하고, 명세 하나로 합친다.

실행: .venv/bin/python master/test_work_groups.py
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from master.work import work_groups as G            # noqa: E402
from master.work.register import TaskSpec           # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def piece(name: str, after=(), files=None, **kw) -> TaskSpec:
    files = files or [f"pkg/{name}.py"]
    return TaskSpec(stem=name, depends_on=list(after), target_files=files, target_file=files[0],
                    items=[{"id": "A1", "files": files}], **kw)


def names(*specs) -> list[tuple]:
    return [g.names for g in G.group(list(specs))]


def test_group():
    check("관계없으면 따로", names(piece("a"), piece("b")) == [("a",), ("b",)])
    check("관계가 있으면 한 태스크", names(piece("a"), piece("b", ["a"]), piece("c")) == [("a", "b"), ("c",)])
    check("건너 이어진 것도", names(piece("a"), piece("b", ["a"]), piece("x"), piece("c", ["b"]))
          == [("a", "b", "c"), ("x",)])
    check("한 조각을 둘이 써도 하나", names(piece("a"), piece("b", ["a"]), piece("c", ["a"])) == [("a", "b", "c")])
    check("둘을 쓰는 조각이 두 묶음을 잇는다", names(piece("a"), piece("b"), piece("c", ["b", "a"])) == [("a", "b", "c")])
    check("뒤에 적힌 조각을 가리켜도 된다", names(piece("b", ["a"]), piece("a")) == [("a", "b")])
    check("같은 파일이면 묶는다", names(piece("a"), piece("b", files=["./pkg\\a.py"])) == [("a", "b")])
    check("같은 파일 안에서도 관계가 순서를 정한다",
          names(piece("a", ["b"]), piece("b", files=["pkg/a.py"])) == [("b", "a")])
    check("헤더 칸도 같은 파일로 본다",
          names(piece("a", header_file="pkg/h.py"), piece("b", files=["pkg/h.py"])) == [("a", "b")])


def test_refusals():
    def refuse(name: str, needle: str, *specs):
        try:
            said = str(G.group(list(specs)))
        except G.GroupError as e:
            check(name, needle in str(e), str(e))
        else:
            check(name, False, said)

    refuse("서로 먼저", "a ← c · b ← a · c ← b", piece("a", ["c"]), piece("b", ["a"]), piece("c", ["b"]))
    refuse("모르는 이름", "depends_on 의 이름이 이 등록에 없다 — z", piece("a", ["z"]))
    refuse("모르는 이름(따로)", "separate 의 이름이 이 등록에 없다 — z", piece("a", separate=["z"]))
    refuse("자기 자신", "자기 자신", piece("a", ["a"]))
    refuse("이름이 겹침", "조각 이름이 겹친다 — a", piece("a"), piece("a"))
    refuse("먼저이면서 따로", "따로 해도 된다고 적었다 — a", piece("a"), piece("b", ["a"], separate=["a"]))


def test_merge():
    a = piece("a", contracts="a 의 이름", instruction="a 를 만든다", classes=["A"], requires=["ue5"], priority=1)
    b = piece("b", ["a"], files=["pkg/b.py", "pkg/a.py"], contracts="b 의 이름", classes=["B", "A"], priority=5)
    [g] = G.group([b, a])
    m = G.merge(g)
    check("이름과 파일", (m.stem, m.target_file, m.target_files) == ("a 외 1개", "pkg/a.py", ["pkg/a.py", "pkg/b.py"]), str(m))
    check("합친 칸", (m.classes, m.requires, m.priority) == (["A", "B"], ["ue5"], 5), str(m))
    check("태스크끼리 기다리지 않는다", m.depends_on == [] and m.separate == [])
    check("겹친 번호는 처리 순서대로", [(d["id"], d["files"][0]) for d in m.items] == [("A1", "pkg/a.py"), ("A2", "pkg/b.py")],
          str(m.items))
    check("처리 순서", "1. a (A1)\n2. b (A2)" in m.contracts, m.contracts)
    check("계약과 지시", m.contracts.endswith("**a**\n\na 의 이름\n\n**b**\n\nb 의 이름")
          and m.instruction == "**a**\n\na 를 만든다", m.contracts)
    check("원래 명세는 그대로", a.items[0]["id"] == b.items[0]["id"] == "A1" and b.depends_on == ["a"])

    b.items[0]["id"] = "B7"
    check("겹치지 않는 번호는 그대로", [d["id"] for d in G.merge(G.group([a, b])[0]).items] == ["A1", "B7"])
    one = piece("c", contracts="c 의 이름", header_file="pkg/h.py", separate=["d"])
    check("조각 하나는 그대로", G.merge(G.group([one, piece("d")])[0])
          == piece("c", contracts="c 의 이름", header_file="pkg/h.py"))


def test_missed():
    uses = {"pkg/b.py": ["pkg/a.py", "pkg/other.py"], "pkg/c.py": ["pkg/a.py"]}

    def said(*specs):
        return G.missed(G.group(list(specs)), lambda f: uses.get(f, []))

    want = "b 의 pkg/b.py 가 a 의 pkg/a.py 를 쓴다"
    check("빠뜨린 관계", said(piece("a"), piece("b")) == [want], str(said(piece("a"), piece("b"))))
    check("관계를 적으면 없다", said(piece("a"), piece("b", ["a"])) == [])
    check("쓰는 쪽이 따로라고 적음", said(piece("a"), piece("b", separate=["a"])) == [])
    check("쓰이는 쪽이 따로라고 적음", said(piece("a", separate=["b"]), piece("b")) == [])
    check("남은 하나는 알린다", said(piece("a"), piece("b"), piece("c", separate=["a"])) == [want])


if __name__ == "__main__":
    for fn in [v for k, v in list(globals().items()) if k.startswith("test_")]:
        fn()
    print(f"{'OK' if not FAIL else 'FAIL'} test_work_groups: {PASS}/{PASS + FAIL} 통과")
    sys.exit(1 if FAIL else 0)
