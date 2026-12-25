"""`#1461` — 요청자 기계(`.33`)에서 티켓 결과를 확인하고 버리고 머지한다.

배달 목록 그대로 임시 폴더에 놓은 사본을 요청자의 토큰 범위로 돌린다. 임시 큐와 임시 Git 원격, 메모리 Redmine
이고 합친 검사는 임시 저장소의 테스트다. 실행: .venv/bin/python master/test_requester_close.py
"""
from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "master")]

import test_work_tickets as T                       # noqa: E402
from master import auth                             # noqa: E402
from master import cycle_block as CB                # noqa: E402
from master.client import bundle                    # noqa: E402

RIG, check = T.RIG, T.check
SUITE = """import unittest
from a import a
from c import c


class T(unittest.TestCase):
    def test_values(self):
        self.assertNotIn("깨짐", (a(), c()))
"""
BROKEN = "def c():\n    return '깨짐'\n"


def allowed(method: str, path: str) -> bool:
    """요청자 토큰으로 열리는 경로인가 — 운영과 같은 문지기에게 묻는다."""
    passed = []

    async def inner(scope, receive, send):
        passed.append(scope["path"])

    async def ignore(*_args):
        return {"type": "http.request", "body": b""}

    gate = auth.BearerAuthMiddleware(inner, "m" * 64, scoped=(("r" * 64, auth.REQUESTER_SCOPE),))
    asyncio.run(gate({"type": "http", "method": method, "path": path.partition("?")[0], "query_string": b"",
                      "headers": [(b"authorization", b"Bearer " + b"r" * 64)]}, ignore, ignore))
    return bool(passed)


class Requester:
    """배달본과 설정을 갖춘 요청자의 체크아웃. 사용자가 고치던 파일이 하나 있다."""

    command, uses = "ticket_close", "work.prefill_close"

    def __init__(self, rig, **config):
        self.rig, self.sent, self.cut = rig, [], ""
        self.root = rig.tmp / "requester/Demo"
        self.root.parent.mkdir(exist_ok=True)
        RIG.git(rig.tmp, "clone", "-q", str(rig.bare), str(self.root))
        (self.root / ".git/info/exclude").write_text(".ax/\n", encoding="utf-8")
        lib = self.root / ".ax/lib/axmaster"
        for d in bundle.payload_dirs("requester"):
            (lib / d).mkdir(parents=True, exist_ok=True)
            (lib / d / "__init__.py").write_text(bundle.PAYLOAD_INIT, encoding="utf-8")
        for dest, src in bundle.payload_pairs("requester"):
            (lib / dest).write_text(bundle.payload_text(src), encoding="utf-8")
        self.configure(**config)
        (self.root / ".ax/token").write_text("t" * 40, encoding="utf-8")
        (self.root / "pkg/a.py").write_text("# 고치던 중\n", encoding="utf-8")
        self.mine = self.state()

    def configure(self, **config) -> None:
        (self.root / ".ax/config.json").write_text(json.dumps({
            "project": RIG.PROJECT, "kind": "code", "tests": {"start_dir": "pkg", "pattern": "check_*.py"},
            "backends": {"python": sys.executable}, "master": {"host": "queue", "services": {"task_queue": 1}},
            **config}), encoding="utf-8")

    def state(self) -> tuple:
        """사용자의 작업 폴더에서 바뀌면 안 되는 것."""
        return (RIG.git(self.root, "status", "--porcelain"), RIG.git(self.root, "rev-parse", "HEAD"),
                RIG.git(self.root, "branch", "--show-current"), (self.root / "pkg/a.py").read_text(encoding="utf-8"))

    def folders(self) -> list[str]:
        return sorted(p.name for p in self.root.parent.iterdir())

    def _call(self, method, url, token, payload=None, **_kw):
        path = url.removeprefix("http://queue:1")
        self.sent.append((method, path.partition("?")[0]))
        if not allowed(method, path):
            raise RuntimeError(f"403 {method} {path}")
        if self.cut and self.cut in path and method != "GET":
            raise RuntimeError("[미연결] 마스터에 연결할 수 없다")
        return self.rig._call(method, path, payload)

    def answered(self, args: tuple) -> list[str]:
        """사용자가 창에 친 말(`--opinion`·`--tested`)을 명령이 받는 입력 번호로 바꾼다."""
        out = list(args)
        for old, new in (("--tested", "--tested"), ("--opinion", "--said")):
            if old in out:
                at = out.index(old)
                out[at:at + 2] = [new, T.typed(self.rig, out[at + 1])]
        return out

    def run(self, *args: str) -> tuple[int, str]:
        """배달된 명령을 부른다 → (종료 코드, 화면에 나온 말)."""
        args = self.answered(args)
        for name in [n for n in sys.modules if n.split(".")[0] == "axmaster"]:
            del sys.modules[name]
        path = self.root / f".ax/lib/axmaster/clientside/{self.command}.py"
        spec = importlib.util.spec_from_file_location(self.command, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        close = getattr(mod, "CLOSE", mod)                   # 연결 부품은 `ticket_close` 의 것이다
        client = close._client()
        said = io.StringIO()
        with patch.object(client, "_call", self._call), patch.object(close, "_client", lambda: client), \
                patch.object(sys, "path", list(sys.path)), contextlib.redirect_stdout(said):
            rc = mod.main([*args, "--root", str(self.root)])
            assert sys.modules[f"axmaster.{self.uses}"].__file__.startswith(str(self.root))
        return rc, said.getvalue()

    def seen(self, wid: str) -> str:
        return self.run("show", wid)[1].partition("확인 값 `")[2].partition("`")[0]


@contextlib.contextmanager
def ready(**bodies):
    """티켓 둘이 커밋된 작업과 요청자의 체크아웃."""
    rm = T.Redmine()
    with tempfile.TemporaryDirectory(prefix="ax-1461-") as td:
        rig = RIG.Rig(Path(td))
        (rig.repo / "pkg/check_all.py").write_text(SUITE, encoding="utf-8")
        rig.main = rig.commit("검사")
        RIG.git(rig.repo, "push", "-q", "origin", "HEAD:refs/heads/main")
        with rig.running(), patch.object(T.redmine, "get_issue", lambda iid, **_kw: rm.get_issue(iid)), \
                patch.object(T.redmine, "update_issue", lambda iid, **kw: rm.update_issue(iid, **kw)), \
                patch.object(T.redmine, "create_issue", side_effect=AssertionError("실제 Redmine 에 일감을 만들려 했다")):
            yield rig, rm, T.worked(rig, rm, **bodies)


def test_whole_way():
    """보고 · 하나 버리고 · 머지한다."""
    extra = "def a():\n    return 1\n\n\ndef more():\n    return 2\n"
    with ready(a=extra, c=BROKEN) as (rig, rm, wid):
        me, base = Requester(rig), f"task/{wid}/base"
        heads, wrote = rig.heads(), T.body(rm, 101)
        rc, said = me.run("show", wid)
        check("① 티켓마다 된 것과 티켓에 없는 변경", "A1 됨" in said and "#102" in said and "#103" in said and "more" in said, said)
        check("② 합친 검사가 실패하면 그대로 알린다", rc == 1 and "합친 검사가 통과하지 못했다" in said, said)
        check("② 실패한 까닭도 보인다", "검사가 실패한 까닭" in said and "test_values" in said, said)
        check("② 보기만으로는 아무것도 바뀌지 않는다", rig.heads() == heads and T.body(rm, 101) == wrote and me.state() == me.mine)
        check("② 합친 곳은 옆 폴더다", me.folders() == ["Demo", f"ax-cycle-{wid}"], str(me.folders()))
        seen = me.seen(wid)
        rc, said = me.run("merge", wid, "--seen", seen, "--opinion", "좋다")
        check("④ 검사가 실패하면 올리지 않는다", rc == 1 and rig.heads() == heads, said)
        rc, said = me.run("drop", wid, "--ticket", "103", "--seen", "x", "--reason", "깨진다", "--opinion", "버리자")
        check("③ 본 것과 다르면 버리지 않는다", rc == 1 and "다르다" in said and rm.issues[103].get("status") != "완료", said)
        rc, said = me.run("drop", wid, "--ticket", "103", "--seen", seen, "--reason", "깨진다", "--opinion", "버리자")
        notes = "\n".join(n for i, n in rm.said if i == 103)
        check("③ 고른 티켓만 버린다", rc == 0 and rm.issues[103]["status"] == "완료" and rm.issues[102].get("status") != "완료", said)
        check("③ 이유가 티켓에 남는다", "깨진다" in notes and "버리자" in notes, notes)
        check("③ 태스크 브랜치는 그대로다", rig.heads() == heads)
        rc, said = me.run("show", wid)
        check("② 나머지는 검사를 통과한다", rc == 0 and "합친 검사 통과" in said and me.folders() == ["Demo"], f"{said} {me.folders()}")
        rc, said = me.run("merge", wid, "--seen", me.seen(wid), "--opinion", "좋다")
        now, cycle = rig.heads(), CB.read(T.body(rm, 101)).cycles[-1]
        check("④ 분산작업 브랜치만 나아간다", rc == 0 and now[base] != heads[base]
              and {k: v for k, v in now.items() if k != base} == {k: v for k, v in heads.items() if k != base}, said)
        got = RIG.git(rig.bare, "show", f"{base}:pkg/c.py")
        check("④ 버린 것은 들어가지 않는다", "깨짐" not in got, got)
        check("⑤ 기록과 상태", cycle.state == CB.DONE and cycle.end_rev == now[base] and cycle.opinion == "좋다"
              and rm.issues[102]["status"] == "완료" and rm.issues[101].get("status") != "완료", str(cycle))
        check("② 사용자의 작업 폴더는 그대로다", me.state() == me.mine and me.folders() == ["Demo"], str(me.state()))
        check("일반 취소와 검수 경로는 부르지 않는다", not [p for _m, p in me.sent if p.endswith(("/cancel", "/verify"))], str(me.sent))


def test_resume():
    """끊기면 같은 명령으로 이어서 한다."""
    with ready() as (rig, rm, wid):
        me, base = Requester(rig), f"task/{wid}/base"
        seen = me.seen(wid)
        me.cut = "/redmine/note"
        rc, said = me.run("drop", wid, "--ticket", "103", "--seen", seen, "--reason", "안 쓴다", "--opinion", "버리자")
        check("⑤ 버리다 끊기면 알린다", rc == 1 and "이어서" in said and rm.issues[103].get("status") != "완료", said)
        me.cut = ""
        rc, said = me.run("drop", wid, "--ticket", "103", "--seen", seen, "--reason", "안 쓴다", "--opinion", "버리자")
        check("⑤ 다시 부르면 이어서 버린다", rc == 0 and rm.issues[103]["status"] == "완료", said)
        seen, start = me.seen(wid), rig.heads()[base]
        me.cut = "/redmine/note"
        rc, said = me.run("merge", wid, "--seen", seen, "--opinion", "좋다")
        end = rig.heads()[base]
        check("⑤ 머지하고 적다가 끊기면 알린다", rc == 1 and "머지는 됐지만" in said and end != start, said)
        me.cut = ""
        rc, said = me.run("merge", wid, "--seen", seen, "--opinion", "좋다")
        check("⑤ 다시 부르면 적기만 한다", rc == 0 and rig.heads()[base] == end and rm.issues[102]["status"] == "완료"
              and CB.read(T.body(rm, 101)).cycles[-1].state == CB.DONE, said)
        check("작업 폴더는 그대로다", me.state() == me.mine and me.folders() == ["Demo"], str(me.folders()))


def test_refusals():
    with ready() as (rig, rm, wid):
        me = Requester(rig)
        seen, before = me.seen(wid), (rig.heads(), T.body(rm, 101), len(rm.said))

        def same() -> bool:
            return (rig.heads(), T.body(rm, 101), len(rm.said)) == before and me.folders() == ["Demo"]

        def drop() -> tuple[int, str]:
            return me.run("drop", wid, "--ticket", "103", "--seen", seen, "--reason", "r", "--opinion", "o")

        me.configure(project="Other")
        for name, got in (("보기", me.run("show", wid)), ("버리기", drop()),
                          ("머지", me.run("merge", wid, "--seen", seen, "--opinion", "o"))):
            check(f"다른 프로젝트의 작업 — {name}", got[0] == 1 and same(), str(got))
        me.configure(kind="")
        rc, said = me.run("show", wid)
        check("검사를 모르면 멈춘다", rc == 1 and "무엇으로 검사할지 모른다" in said and same(), said)
        me.configure(kind="unreal")
        rc, said = me.run("show", wid)
        check("엔진이 없으면 멈춘다", rc == 1 and "Build.bat" in said and same(), said)
        check("--repo 는 받지 않는다", me.run("show", wid, "--repo", "/tmp")[0] == 2)
        task = next(t["task_id"] for t in rig.tasks() if t.get("ticket_id") == 103)
        path = f"/api/v1/tasks/{task}/ticket/drop"

        def direct(where: str, **payload) -> int:
            return rig.client.post(where, json={"reason": "r", **payload}).status_code
        check("서버 — 다른 프로젝트", direct(path, project="Other") == 409)
        check("서버 — 프로젝트를 안 적음", direct(path) == 409)
        check("서버 — 이유 없음", direct(path, project=RIG.PROJECT, reason=" ") == 422)
        check("서버 — 없는 태스크", direct("/api/v1/tasks/none/ticket/drop", project=RIG.PROJECT) == 404)
        rig.idx.works[wid]["merge_status"] = "merged"
        check("서버 — 이미 적용한 작업", direct(path, project=RIG.PROJECT) == 409)
        rig.idx.works[wid]["merge_status"] = "ready_for_review"
        check("거절한 뒤에도 그대로다", same() and next(t for t in rig.tasks() if t["task_id"] == task)["status"] != "cancelled")
        old = rig.register([RIG.spec("a")]).work_id
        rc, said = me.run("drop", old, "--ticket", "103", "--seen", "x", "--reason", "r", "--opinion", "o")
        check("골조 작업은 거절한다", rc != 0 and "티켓으로 도는" in said, said)
        bone = next(t["task_id"] for t in rig.tasks() if t["work_id"] == old)
        check("서버 — 골조 작업", direct(f"/api/v1/tasks/{bone}/ticket/drop", project=RIG.PROJECT) == 409)


def test_unreal_errors():
    """언리얼 빌드가 실패하면 오류 줄을 보인다. 판정은 원래 코드가 한다."""
    path = REPO / "client/runtime/ticket_close.py"
    spec = importlib.util.spec_from_file_location("ticket_close_repo", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with tempfile.TemporaryDirectory(prefix="ax-1461-") as td:
        engine, tree = Path(td) / "UE/Engine", Path(td) / "tree"
        (engine / "Build/BatchFiles").mkdir(parents=True)
        (engine / "Build/BatchFiles/Build.bat").write_text("", encoding="utf-8")
        tree.mkdir()
        (tree / "Demo.uproject").write_text("{}", encoding="utf-8")
        cfg = {"kind": "unreal", "project": "Demo", "backends": {"ue5_cmd": str(engine / "Binaries/Win64/UnrealEditor-Cmd.exe")}}
        fails = "\n".join(["A.cpp(3): error C3861: 'Nope'", *["[1/9] Compile"] * 30, "Result: Failed (OtherCompilationError)"])
        layer = mod._module("layer3_verify")
        for name, out, passed, shown in (("실패", fails, False, True), ("통과", "error 0\nResult: Succeeded", True, False)):
            said = io.StringIO()
            with patch.object(layer, "_run", lambda cmd, timeout, out=out: SimpleNamespace(stdout=out, stderr="")), \
                    contextlib.redirect_stdout(said):
                got = mod.build_fn_of(cfg)(tree)
            check(f"언리얼 빌드 {name}", got["passed"] is passed and ("C3861" in said.getvalue()) is shown, f"{got} {said.getvalue()}")


def test_timeout():
    """git 이 제한 시간을 넘기면 파이썬 오류 대신 할 일을 알린다."""
    with ready() as (rig, _rm, wid):
        me = Requester(rig)
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(["git", "push"], 120)):
            rc, said = me.run("show", wid)
        check("제한 시간을 넘기면 다시 부르라고 한다", rc == 1 and "120초" in said and "이어서" in said, said)


def test_scope():
    for method, path, want in (("POST", "/api/v1/tasks/t1/ticket/drop", True), ("POST", "/api/v1/tasks/t1/cancel", False),
                               ("POST", "/api/v1/tasks/t1/ticket", False), ("GET", "/api/v1/tasks/t1/ticket/drop", True)):
        check(f"요청자 토큰 — {method} {path}", allowed(method, path) is want)


def test_guide():
    """안내의 명령과 배달된 자리가 같다."""
    text = (REPO / "master/client/skills/ax-advance/reference/ticket-close.md").read_text(encoding="utf-8")
    path = ".ax/lib/axmaster/clientside/ticket_close.py"
    check("안내한 명령 셋", all(f"{path} {step} <work_id>" in text for step in ("show", "drop", "merge")))
    check("안내한 자리에 배달된다", path.removeprefix(".ax/lib/axmaster/") in bundle.payloads_for("requester"))


if __name__ == "__main__":
    for fn in (test_whole_way, test_resume, test_refusals, test_unreal_errors, test_timeout, test_scope, test_guide):
        fn()
    print(f"{'OK' if not T.FAIL else 'FAIL'} test_requester_close: {T.PASS}/{T.PASS + T.FAIL} 통과")
    sys.exit(1 if T.FAIL else 0)
