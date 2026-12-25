"""`#1509` K1 — 틀린 시험이 긴 단계 전에 멈추고, 실패해도 다시 돌리지 않고 원인을 볼 수 있는가.

작은 시험 스크립트를 임시 폴더에 만들어 실제 프로세스로 돌린다. 긴 단계는 표시 파일에 글자 하나를 더하는 것으로 대신한다.
연결은 이 PC 의 닫힌 포트로만 시험한다. 다른 PC, Redmine, 운영 장부는 쓰지 않는다.
이름 대조를 보려고 #1498 의 시험을 불러오므로 이 스크립트도 틀로 돈다.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
os.environ.setdefault("AX_PROJECTS_ROOT", "/home/sim/ax-cluster")

from master import case_run as CR                   # noqa: E402
from master import interview_ledger as IL           # noqa: E402
from master import live_test                        # noqa: E402

T = live_test

SCRIPT = '''import os, sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, {repo!r})
from master import live_test
from master.work import ticket_finish

def collect():
    with open(Path(__file__).with_suffix(".long"), "a") as f:
        f.write("x")
    {body}
    for n in range(30):
        print(f"정리 기록 {{n}}")
    return {{"left": {{"refs/ax/pruned/1"}}, "home": ("main", 1)}}

def judge(facts):
    return {{"정리": {rule}, "폴더": facts["home"] == ["main", 1]}}

sys.exit(live_test.main(__file__, {pcs}, collect, judge, done="모두 정리함", root=os.environ["LIVE_ROOT"]))
'''
BAD, GOOD = 'not facts["left"]', 'not [r for r in facts["left"] if "/pruned/" not in r]'
OLD = '''import subprocess
print("모두 정리함")
if False: subprocess.run(["ssh", "u@h", "true"])
'''


class Box:
    """임시 작업 폴더와 기록 폴더."""

    def __init__(self, td: str):
        self.top, self.root = Path(td) / "wt", Path(td) / "twin"
        self.dir = self.top / "tests/e2e/1509"
        self.dir.mkdir(parents=True)
        self.root.mkdir()

    def put(self, name: str, *, body="pass", rule=GOOD, pcs="[]") -> Path:
        path = self.dir / f"{name}.py"
        path.write_text(SCRIPT.format(repo=str(REPO), body=body, rule=rule, pcs=pcs), encoding="utf-8")
        return path

    def run(self, path: Path, *args: str) -> tuple[int, str]:
        env = {k: v for k, v in os.environ.items() if k != T.CHILD}     # 안쪽 시험은 처음부터 돈다
        r = subprocess.run([sys.executable, "-B", str(path), *args], capture_output=True, text=True,
                           env={**env, "LIVE_ROOT": str(self.root)}, timeout=120)
        return r.returncode, r.stdout + r.stderr

    @staticmethod
    def long(path: Path) -> int:
        mark = path.with_suffix(".long")
        return len(mark.read_text()) if mark.exists() else 0


def names_1498() -> tuple[list, list]:
    """실제 #1498 시험의 이름 대조 → (지금 것, 그때의 없는 이름을 넣은 것)."""
    path = REPO / "tests/e2e/1498/k4_on33.py"
    spec = importlib.util.spec_from_file_location("ax_names_1498", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    text = path.read_text(encoding="utf-8")
    wrong = text.replace('patch.object(ticket_finish, "span_source", source)', 'patch.object(ticket_finish, "project_root", source)')
    return T.missing_names(text, vars(module)), T.missing_names(wrong, vars(module))


def collect() -> dict[str, bool]:
    """경우마다 명세와 같은가."""
    rows = {}

    def see(name: str, ok, why="") -> None:
        rows[name] = bool(ok)
        if not ok:
            print(f"{name} · {str(why)[-400:]}")

    with tempfile.TemporaryDirectory() as td:
        box = Box(td)
        # 확인
        p = box.put("name", body='with patch.object(ticket_finish, "project_root", None): pass')
        rc, out = box.run(p)
        see("바꿔 끼울 이름이 없으면 긴 단계 전에 멈춤", rc == 1 and box.long(p) == 0 and "ticket_finish.project_root" in out, out)
        p = box.put("attr", body="ticket_finish.no_such_thing()")
        rc, out = box.run(p)
        see("부르는 이름이 없으면 긴 단계 전에 멈춤", rc == 1 and box.long(p) == 0 and "no_such_thing" in out, out)
        p = box.put("undefined", body="undefined_helper()")
        rc, out = box.run(p)
        see("정의 없는 이름이면 긴 단계 전에 멈춤", rc == 1 and box.long(p) == 0 and "undefined_helper" in out, out)
        p = box.put("link", pcs='[live_test.PC("127.0.0.1", "nobody", ports=(41509,), ssh_port=1)]')
        for _ in range(3):
            rc, out = box.run(p)
        see("닿지 않는 연결이면 긴 단계 전에 멈추고 세지 않음", rc == 1 and box.long(p) == 0 and "연결 · 127.0.0.1" in out, out)
        p = box.put("only")
        rc, out = box.run(p, "--check")
        see("확인만 하기", rc == 0 and box.long(p) == 0 and "확인 통과" in out, out)
        now, wrong = names_1498()
        see("실제 #1498 시험에서 틀리지 않은 이름을 잡지 않음", now == [], now)
        see("실제 #1498 시험에 그때의 없는 이름을 넣으면 잡음", len(wrong) == 1 and "project_root" in wrong[0], wrong)
        # 기록과 판정
        p = box.put("judge", rule=BAD)
        rc, out = box.run(p)
        log = Path(out.partition("전체 로그 ")[2].split()[0])
        text = log.read_text(encoding="utf-8")
        see("틀린 판정이면 모든 판정과 로그 위치를 남김", rc == 1 and "아니오 · 정리" in out and "예 · 폴더" in out and "정리 기록 0" in text
            and "아니오 · 정리" in text, out)
        see("끝줄에 틀린 판정의 이름", "아니오: 정리" in "\n".join(out.splitlines()[-CR.TAIL:]), out)
        box.put("judge")
        rc, out = box.run(p, "--judge")
        see("판정을 고치면 긴 단계 없이 다시 판정함", rc == 0 and box.long(p) == 1 and "모두 정리함" in out and "마감의 근거는 아니다" in out, out)
        # 두 번 이어 실패
        box.put("judge", rule=BAD)
        rc, out = box.run(p)
        see("두 번째 실패가 다음은 답이 필요하다고 알림", rc == 1 and "사용자의 답이 있어야" in out, out)
        rc, out = box.run(p)
        see("세 번째는 돌리지 않음", rc == 1 and box.long(p) == 2 and "2번 이어 실패" in out, out)
        led = Path(td) / "ledger"
        T._change(T.folder(p, box.root), lambda d: d["fails"][-1].update(at="2999-01-01T00:00:00+09:00"))
        early = IL.record_prompt(led, "그냥 다시 돌려", session="s")["id"]
        see("실패보다 먼저 한 말로는 열지 않음", refused(lambda: T.again(p, early, root=box.root, ledger=led), "먼저 한 말"))
        T._change(T.folder(p, box.root), lambda d: d["fails"][-1].update(at="2000-01-01T00:00:00+09:00"))
        said = T.again(p, early, root=box.root, ledger=led)
        rc, out = box.run(p)
        see("답을 기록하면 한 번 열림", said == "그냥 다시 돌려" and rc == 1 and box.long(p) == 3, out)
        rc, out = box.run(p)
        see("한 번만 열림", rc == 1 and box.long(p) == 3, out)
        T._change(T.folder(p, box.root), lambda d: d["fails"][-1].update(at="2000-01-01T00:00:00+09:00"))
        see("쓴 답으로는 다시 열지 않음", refused(lambda: T.again(p, early, root=box.root, ledger=led), "이미 쓴"))
        fresh = IL.record_prompt(led, "고쳤으니 다시 돌려", session="s")["id"]
        T.again(p, fresh, root=box.root, ledger=led)
        box.put("judge")
        rc, out = box.run(p)
        see("통과하면 횟수가 0 이 됨", rc == 0 and T._state(T.folder(p, box.root))["fails"] == [], out)
        p = box.put("dead", body="os._exit(9)")
        box.run(p)
        rc, out = box.run(p)
        see("긴 단계가 중간에 죽어도 셈", rc == 1 and "2번 이어 실패" in out, out)
        # 마감 검사
        (box.dir / "old.py").write_text(OLD, encoding="utf-8")
        (box.dir / "loads.py").write_text('import old\nprint("모두 정리함")\n', encoding="utf-8")
        (box.dir / "local.py").write_text('print("모두 정리함")\n', encoding="utf-8")
        far = box.put("framed", body='["ssh", "u@h"]')
        cmds = [f"python tests/e2e/1509/{n}.py" for n in ("old", "loads", "local", "framed")]
        got = T.unframed(1509, cmds, box.top)
        see("틀 없이 다른 PC 를 쓰는 시험만 가려냄", got == ["tests/e2e/1509/old.py", "tests/e2e/1509/loads.py"] and far.exists(), got)
        see("앞선 일감에는 요구하지 않음", T.unframed(1498, ["python tests/e2e/1498/k4_on33.py"], REPO) == [])
        case = SimpleNamespace(id="K9", level="E2E", command="seq 1 40; exit 1", expect="끝")
        r = CR.run([case], cwd=td, keep=box.root / "cases")[0]
        see("실패한 케이스의 전체 로그를 남김", len(r["tail"]) == CR.TAIL and Path(r["log"]).read_text().startswith("1\n2\n"), r)
    print(f"{sum(rows.values())}/{len(rows)}")
    return rows


def refused(call, word: str) -> bool:
    try:
        call()
    except (T.LiveError, ValueError) as e:
        return word in str(e)
    return False


if __name__ == "__main__":
    sys.exit(live_test.main(__file__, [], collect, dict, done="모든 경우가 명세와 같다"))
