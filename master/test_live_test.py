"""여러 PC 를 쓰는 긴 시험의 공용 틀(`#1509`) — 이름 대조, 확인 순서, 실패 횟수, 마감 검사의 가려내기.

실제 프로세스로 도는 흐름은 `tests/e2e/1509/k1_frame.py` 가 본다. 여기서는 다른 PC 에 접속하지 않는다.
실행: .venv/bin/python master/test_live_test.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import interview_ledger as IL        # noqa: E402
from master import live_test as T                # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name} — {detail}")


def refused(call, word: str) -> bool:
    try:
        call()
    except (T.LiveError, ValueError) as e:
        return word in str(e)
    return False


def t_names():
    def bad(text: str) -> list[str]:
        return T.missing_names(text, {"os": os, "patch": patch, "helper": check})
    check("있는 이름은 지나간다", bad("os.path.join('a')\nhelper('x', True)\nprint(len('a'))") == [])
    check("모듈에 없는 이름", bad("os.nope()") == ["os.nope 이 없다 (1행)"], str(bad("os.nope()")))
    check("모듈 안 모듈의 없는 이름", len(bad("os.path.nope")) == 1)
    check("바꿔 끼울 이름이 없음", len(bad("patch.object(os, 'nope', None)")) == 1)
    check("새로 만든다고 적은 것은 지나간다", bad("patch.object(os, 'nope', None, create=True)") == [])
    check("스크립트가 스스로 넣는 이름은 지나간다", bad("os.mine = 1\nprint(os.mine)") == [])
    check("같은 이름의 지역 변수는 모듈로 보지 않는다", bad("def f(os):\n    return os.nope") == [])
    check("정의 없는 이름", bad("def f():\n    return nope()") == ["nope 이 없다"], str(bad("def f():\n    return nope()")))


def t_check():
    seen = []

    def reach(pc, left):
        seen.append(pc.host)
        return "" if pc.host == "a" else f"{pc.host} 안 됨"

    pcs = [T.PC("a", "u"), T.PC("b", "u"), T.PC("c", "u")]
    with patch.object(T, "reach", reach):
        got = T.check("nope()", {}, pcs)
        check("[중요] 이름이 틀리면 연결을 보지 않는다", len(got) == 1 and "이름" in got[0] and not seen, str(got))
        got = T.check("print()", {}, pcs)
        check("안 되는 연결을 모두 보인다", got == ["연결 · b 안 됨", "연결 · c 안 됨"], str(got))
        seen.clear()
        got = T.check("print()", {}, pcs, limit=0)
        check("상한을 넘으면 더 연결하지 않는다", len(got) == 3 and not seen, str(got))


def t_count():
    with tempfile.TemporaryDirectory() as td:
        script, root, ledger = Path(td) / "tests/e2e/1509/a.py", Path(td) / "twin", Path(td) / "ledger"
        box = T.folder(script, root)
        check("작업 폴더가 달라도 기록 폴더는 같다", box == T.folder("/x/tests/e2e/1509/a.py", root), str(box))
        check("일감 폴더가 아니면 거절", refused(lambda: T.folder("/x/a.py", root), "일감 번호"))
        said = IL.record_prompt(ledger, "다시 돌려", session="s")["id"]
        T._begin(box, box / "1")
        check("막히지 않은 시험은 열 것이 없다", refused(lambda: T.again(script, said, root=root, ledger=ledger), "막힌 시험이 아니다"))
        T._begin(box, box / "2")
        check("[중요] 두 번 이어 실패하면 거절", refused(lambda: T._begin(box, box / "3"), "2번 이어 실패"))
        check("[중요] 실패보다 먼저 한 말로는 열지 않는다",
              refused(lambda: T.again(script, said, root=root, ledger=ledger), "먼저 한 말"))
        new = IL.record_prompt(ledger, "고쳤으니 다시 돌려", session="s")["id"]
        check("가장 최근 입력이 아니면 거절", refused(lambda: T.again(script, said, root=root, ledger=ledger), "현재 사용자 입력"))
        check("답의 원문을 돌려준다", T.again(script, new, root=root, ledger=ledger) == "고쳤으니 다시 돌려")
        T._begin(box, box / "3")
        check("[중요] 한 번만 열린다", refused(lambda: T._begin(box, box / "4"), "3번 이어 실패"))


def t_unframed():
    with tempfile.TemporaryDirectory() as td:
        e2e = Path(td) / "tests/e2e"
        (e2e / "1509").mkdir(parents=True)
        (e2e / "1400").mkdir()

        def put(name: str, text: str) -> str:
            (e2e / name).write_text(text, encoding="utf-8")
            return f"python tests/e2e/{name}"

        put("1400/old.py", "SSH = ['ssh', 'u@h']")
        near = put("1509/near.py", "print(1)")
        ssh = put("1509/ssh.py", "SSH = ['ssh', 'u@h']")
        loads = put("1509/loads.py", "PATH = '1400/old.py'")
        line = put("1509/line.py", "CMD = 'ssh u@h true'")
        good = put("1509/good.py", "SSH = ['ssh', 'u@h']\nlive_test.main(__file__)")
        got = T.unframed(1509, [near, ssh, loads, line, good, ssh], td)
        check("[중요] 틀 없이 다른 PC 를 쓰는 시험만, 한 번씩", got == [f"tests/e2e/1509/{n}.py" for n in ("ssh", "loads", "line")], str(got))
        check("앞선 일감의 시험은 묻지 않는다", T.unframed(1509, ["python tests/e2e/1400/old.py"], td) == [])
        check("#1509 앞의 일감에는 요구하지 않는다", T.unframed(1508, [ssh], td) == [])
        check("작업 폴더를 모르면 묻지 않는다", T.unframed(1509, [ssh], None) == [])


def main() -> int:
    for fn in (t_names, t_check, t_count, t_unframed):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if FAIL == 0 else 'FAIL'} test_live_test: {PASS}/{total} 통과")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
