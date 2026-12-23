"""`#1376` K2 — 리포트 421 4절의 티켓 5개(부모 1 · 하위 4)를 쓰고 읽어 내용이 같은가.

리포트 글에서 값을 읽어 티켓을 만들고 `render → parse` 한다. Redmine 처럼 CRLF 로 바꾼 사본도 읽는다.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))

from master import ticket_block as TB                            # noqa: E402

REPORT = REPO / "reports/421-1374-redmine-ticket-distribution-design.md"
CODE = 'def check(name: str, ok: bool) -> None:\n    """머지 | 결과"""\n\n    ...'


def field(text: str, name: str) -> str:
    return re.search(rf"^- {re.escape(name)}: (.*)$", text, re.M).group(1)


def plain(cell: str) -> str:
    return re.sub(r"^(`+) ?(.*?) ?\1$", r"\2", cell.strip())


def table(text: str) -> list[list[str]]:
    return [[plain(c) for c in ln.strip("|").split("|")] for ln in text.splitlines() if ln.startswith("|")][2:]


def child(title: str, text: str) -> TB.Child:
    todo = dict(re.findall(r"^- \*\*([A-Z]\d+) 할 일:\*\* (.*)$", text, re.M))
    note = dict(re.findall(r"^- \*\*(지킬 것|배경):\*\* (.*)$", text, re.M))
    items = tuple(TB.Item(i, kind_of, kind, tuple(f.strip() for f in files.split(",")), target, todo[i],
                          CODE if i == "A1" else "")
                  for i, kind_of, kind, files, target in table(text))
    return TB.Child(f"734:{title}", int(title[0]), plain(field(text, "기준 원격 브랜치")),
                    plain(field(text, "기준 리비전")), plain(field(text, "작업 브랜치")), items,
                    note["지킬 것"], note["배경"])


def tickets() -> list:
    text = REPORT.read_text(encoding="utf-8")
    text = text[text.index("### 부모 일감"):text.index("예시는 당시에 나눈 그대로 옮겼다")]
    chunks = re.split(r"^#### 하위 티켓 (\S+) — .*$", text, flags=re.M)
    head = chunks[0]
    cycles = tuple(TB.Cycle(int(r[0]), *r[1:]) for r in table(head))
    parent = TB.Parent("734", field(head, "요청"), "AXCluster", ".57", plain(field(head, "시작 리비전")),
                       plain(field(head, "분산작업 메인 브랜치").split(" (")[0]),
                       "1. 선언을 지운다\n2. 뒷정리를 나눠 맡긴다", cycles)
    return [parent] + [child(t, body) for t, body in zip(chunks[1::2], chunks[2::2])]


def main() -> int:
    good, made = 0, tickets()
    for t in made:
        body = TB.render(t)
        ok = TB.parse(body) == t and TB.parse(body.replace("\n", "\r\n")) == t
        good += ok
        print(f"{'같음' if ok else '다름'} {t.key} — 항목 {len(getattr(t, 'items', ()))}")
    items = sum(len(getattr(t, "items", ())) for t in made)
    print(f"왕복 {good}/{len(made)} · 항목 {items}개")
    return 0 if good == len(made) == 5 and items == 13 else 1


if __name__ == "__main__":
    sys.exit(main())
