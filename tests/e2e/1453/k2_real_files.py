"""`#1453` K2 — 실제 게임 파일을 메모리에서 고쳐 보고, 고친 것이 모두 나오는지 센다.

바꿀 자리는 읽기 도구가 아니라 글자로 찾는다. 도구가 못 본 함수도 세기 위해서다. 게임 파일에는 쓰지 않는다.
옵션 -v 는 틀린 자리를 보인다.
"""
from __future__ import annotations

import collections
import os
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from master import source_text                          # noqa: E402
from master.work import cpp_ticket as C                 # noqa: E402

TWINS = Path("/home/sim/ax-cluster")
ROOTS = {"NS": TWINS / "NS/repo/Source", "ModularStage": TWINS / "ModularStage/repo/Source"}
EACH = 5                    # 한 파일에서 고쳐 볼 함수의 수
DEF = re.compile(r"^(?![ \t#/}])[^\n;{}=]*?\b(\w+)::(~?\w+)[ \t]*\(", re.M)
DECL = re.compile(r"^(?:\t| {2,4})(?:virtual |static |FORCEINLINE )*(?:void|bool|int32|float|[AUFTE]\w+[*&]?)[ \t]+[*&]?(\w+)"
                  r"\([^;{}()]*\)[ \t]*(?:const)?[ \t]*(?:override)?;[ \t]*$", re.M)
SKIP = re.compile(r'"(?:\\.|[^"\\\n])*"|//[^\n]*|/\*.*?\*/', re.S)


def live(text: str) -> str:
    """주석을 빈칸으로 — 막아 둔 코드에서는 바꿀 자리를 고르지 않는다."""
    return SKIP.sub(lambda m: m[0] if m[0][0] == '"' else re.sub(r"[^\n]", " ", m[0]), text)


def closing(s: str, i: int) -> int:
    """함수 본문의 닫는 중괄호 자리. 본문이 없으면 -1."""
    depth = 0
    while i < len(s):
        if s[i] in "\"'":
            q, i = s[i], i + 1
            while i < len(s) and s[i] != q:
                i += 2 if s[i] == "\\" else 1
        elif s[i] == "{":
            depth += 1
        elif s[i] == "}":
            depth -= 1
            if not depth:
                return i
        elif s[i] == ";" and not depth:
            return -1
        i += 1
    return -1


def some(found: list) -> list:
    """고르게 EACH 개."""
    step = max(1, len(found) / EACH)
    return [found[int(i * step)] for i in range(min(EACH, len(found)))]


def one(path: Path):
    """파일 하나 → (못 읽은 줄이 있나, [(한 일, 아무것도 안 나왔나, 다르게 나왔나, 설명)])."""
    text = source_text.read(path).text.lstrip("\ufeff").replace("\r\n", "\n")
    bad, plain, rows = C.read(text).bad, live(text), []

    def check(what: str, new: str, want: tuple, name: str, known: bool = True) -> None:
        got = C.diff(text, new)
        names = [k for part in got for k in part]
        wrong = tuple(map(len, got)) != want or any(name not in k for k in names)
        missed = bool(sum(want)) and not names
        if known and not missed:                        # 티켓에 없는 변경으로도 나오나
            missed = not any(C.untold(text, new, set()))
        rows.append((what, missed, wrong, f"{path.name} {name} {[p[:3] for p in got]}"))

    check("주석과 빈 줄만", "// 주석\n" + re.sub(r"\n\n", "\n\n\n", text) + "\n// 끝\n", (0, 0, 0), "", known=False)
    for no in bad[:EACH]:
        line = plain.split("\n")[no - 1]
        m = re.search(r"\b[A-Za-z_]\w{3,}\b(?=\W*$)", line) or re.search(r"\b[A-Za-z_]\w{3,}\b", line)
        if m:
            full = text.split("\n")
            full[no - 1] = full[no - 1][:m.end()] + "Ax" + full[no - 1][m.end():]
            check("못 읽은 줄을 고침", "\n".join(full), (0, 1, 0), "")
    if path.suffix == ".cpp":
        # 바로 위에 template 줄이 있으면 그 줄만 남아 뒤 함수에 붙는다
        for m in some([m for m in DEF.finditer(plain) if not re.search(r"template[^\n]*\n$", plain[:m.start()])]):
            end = closing(plain, m.end())
            if end < 0:
                continue
            name = f"{m[1]}::{m[2]}("
            check("함수 고침", text[:end] + "\n\tint32 AxProbe = 1;\n" + text[end:], (0, 1, 0), name)
            check("함수 지움", text[:m.start()] + text[end + 1:], (0, 0, 1), name)
            check("함수 더함", f"{text[:m.start()]}int32 {m[1]}::AxAdded(int32 A) const\n{{\n\treturn 0;\n}}\n\n{text[m.start():]}",
                  (1, 0, 0), "AxAdded(", known=False)
    else:
        alone = [m for m in DECL.finditer(plain) if len(re.findall(rf"\b{m[1]}\b", plain)) == 1]
        for m in some(alone):
            more = "(int32 AxArg" + ("" if re.search(r"\(\s*\)", m[0]) else ", ")
            check("선언 더함", text[:m.end()] + "\n\tint32 AxAdded(int32 A) const;" + text[m.end():], (1, 0, 0), "AxAdded(", known=False)
            check("선언의 인자 고침", text[:m.start()] + m[0].replace("(", more, 1) + text[m.end():], (1, 0, 1), m[1] + "(")
    return bool(bad), rows


def main() -> int:
    missed = wrong = tried = 0
    for name, root in ROOTS.items():
        files = sorted(p for p in root.rglob("*") if p.suffix in (".h", ".cpp"))
        if len(files) < 100:
            print(f"{name}: 파일을 찾지 못했다 — {root}")
            return 1
        count, unread, shown = collections.Counter(), 0, []
        with ProcessPoolExecutor(min(8, os.cpu_count() or 1)) as pool:
            for bad, rows in pool.map(one, files, chunksize=8):
                unread += bad
                for what, miss, off, said in rows:
                    key = ("못 읽은 줄이 있는 파일" if bad else "모두 읽은 파일", what)
                    count[key, "번"] += 1
                    count[key, "지나침"] += miss
                    count[key, "다름"] += off
                    shown += [(key[0], what, "지나침" if miss else "다름", said)] * bool(miss or off)
                    tried += 1
                    missed += miss
                    wrong += off and not bad
        print(f"{name}: 파일 {len(files)} · 못 읽은 줄이 있는 파일 {unread}")
        for key in sorted({k for k, _ in count}):
            print(f"  {key[0]} · {key[1]}: {count[key, '번']}번 · 모르고 지나침 {count[key, '지나침']} · 다르게 나옴 {count[key, '다름']}")
        for row in shown[:60] if "-v" in sys.argv else ():
            print("   ", *row)
    print(f"모두 {tried}번 · 모르고 지나침 {missed} · 모두 읽은 파일에서 다르게 나옴 {wrong}")
    return 1 if missed or wrong else 0


if __name__ == "__main__":
    sys.exit(main())
