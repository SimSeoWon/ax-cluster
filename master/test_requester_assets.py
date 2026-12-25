"""`#1498` — 요청자가 사이클 사이에 만든 커밋을 분산작업 브랜치에 올린다.

배달 목록 그대로 놓은 사본을 요청자의 토큰 범위로 돌린다. 임시 큐와 임시 Git 원격, 메모리 Redmine 이다.
실행: .venv/bin/python master/test_requester_assets.py
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SPOOL = tempfile.TemporaryDirectory(prefix="ax-1498-")
os.environ["AX_DISPATCH_SPOOL"] = SPOOL.name        # 다음 사이클을 여는 코드가 운영 파견 서비스를 깨우지 않게 한다

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "master")]

import test_requester_apply as RA                   # noqa: E402
from master import cycle_block as CB                # noqa: E402
from master.context_synth import issue_track        # noqa: E402

T, RIG, check = RA.T, RA.RIG, RA.check
ASSET = "Content/Shop/상점 표.uasset"


class Artist:
    """옆의 다른 폴더에서 에셋을 커밋하는 사용자. 커밋은 요청자의 체크아웃에 들어온다."""

    def __init__(self, me):
        self.me, self.base = me, f"task/{me.wid}/base"

    def commit(self, files: dict, at: str = "", name: str = "에셋") -> str:
        """`at`(비우면 지금의 분산작업 브랜치) 위에 커밋을 만든다. 요청자의 작업 폴더는 그대로다."""
        tree = self.me.rig.tmp / "artist"
        RIG.git(self.me.root, "fetch", "-q", "origin")
        RIG.git(self.me.root, "worktree", "add", "-q", "--detach", str(tree), at or f"origin/{self.base}")
        for path, data in files.items():
            (tree / path).parent.mkdir(parents=True, exist_ok=True)
            (tree / path).write_bytes(data)
        RIG.git(tree, "add", "-A")
        RIG.git(tree, "-c", "user.name=u", "-c", "user.email=u@example.com", "commit", "-q", "-m", name)
        head = RIG.git(tree, "rev-parse", "HEAD").strip()
        RIG.git(self.me.root, "worktree", "remove", "--force", str(tree))
        return head

    def push(self, commit: str, *more: str, opinion: str = "올려") -> tuple[int, str]:
        """보이고 승인받아 올린다."""
        return self.me.do("push", self.me.show("push", "--commit", commit), "--commit", commit, *more, opinion=opinion)

    def tip(self) -> str:
        return self.me.rig.heads()[self.base]

    def section(self):
        return CB.read(T.body(self.me.rm, 101))

    def has(self, path: str) -> bool:
        return bool(RIG.git(self.me.rig.bare, "ls-tree", "-r", "-z", "--name-only", self.base, path))


def test_whole_way():
    """올리고 · 그 위에서 다음 사이클을 돌리고 · 적용하고 · 마감한다."""
    with RA.ready() as me:
        a, rig, rm, wid = Artist(me), me.rig, me.rm, me.wid
        head, before = a.commit({ASSET: b"\0one", "Config/DefaultGame.ini": b"[a]\n"}, name="상점 | 표"), me.world()
        seen = me.show("push", "--commit", head)
        rc, said = me.said
        check("커밋과 파일을 먼저 보인다", rc == 0 and "상점 | 표" in said and ASSET in said and "올릴 커밋 1개" in said
              and "빌드" not in said and me.world() == before and me.folders() == ["Demo"], said)
        rc, said = me.do("push", "x", "--commit", head)
        check("본 것과 다르면 올리지 않는다", rc == 1 and "다르다" in said and me.world() == before, said)
        rc, said = me.do("push", seen, "--commit", head, "--tested", "상점이 | 열린다", opinion="올려")
        got = a.section()
        check("승인하면 그대로 올린다", rc == 0 and a.tip() == head and me.state() == me.mine and me.folders() == ["Demo"], said)
        check("Root 티켓에 커밋과 확인한 말을 적는다", len(got.pushes) == 1 and got.pushes[0].commit == head
              and "상점이 | 열린다" in got.pushes[0].said and "상점 | 표" in got.pushes[0].what, str(got.pushes))
        rc, said = me.run("push", "show", wid, "--commit", head)
        check("같은 커밋은 다시 올리지 않는다", rc == 1 and "올릴 커밋이 없다" in said, said)
        more = a.commit({ASSET: b"\0two"}, name="표 고침")
        rc, said = a.push(more)
        check("여러 번 올린다", rc == 0 and a.tip() == more and len(a.section().pushes) == 2, said)
        check("확인하지 않았으면 그렇게 적는다", "확인 안 함" in a.section().pushes[1].said, str(a.section().pushes))

        T.cycle(rig, rm, wid, 2, "return 2")
        check("다음 사이클은 올린 커밋에서 시작한다", a.section().cycles[-1].start_rev == more, str(a.section().cycles[-1]))
        late = a.commit({"Content/b.uasset": b"\0"})
        before = me.world()
        rc, said = me.run("push", "show", wid, "--commit", late)
        check("사이클이 도는 동안에는 올리지 않는다", rc == 1 and "끝난 뒤에" in said and me.world() == before, said)
        T.Closer(rig, rm, wid).merge()
        check("에셋은 다음 사이클 뒤에도 남는다", a.has(ASSET) and a.section().cycles[-1].state == CB.DONE)

        main = rig.heads()["main"]
        seen = me.show("main")
        check("적용 화면에 올린 커밋을 보인다", me.said[0] == 0 and "요청자가 올린 커밋" in me.said[1] and "상점이 | 열린다" in me.said[1]
              and ASSET in me.said[1], me.said[1])
        rc, said = me.do("main", seen)
        now, track = rig.heads()["main"], issue_track.current(me.twin, 101) or {}
        check("에셋까지 메인 브랜치에 적용한다", rc == 0 and ASSET in RIG.git(rig.bare, "ls-tree", "-r", "-z", "--name-only", "main"), said)
        check("마감 추적이 올린 커밋을 담는다", (track.get("base"), track.get("end")) == (main, now)
              and head in RIG.git(rig.bare, "rev-list", f"{main}..{now}"), str(track))
        rc, said = me.run("push", "show", wid, "--commit", late)
        check("적용한 뒤에는 올리지 않는다", rc == 1 and "이미 메인 브랜치에 적용" in said, said)


def test_only_assets_last():
    """마지막 사이클 뒤에 에셋만 올렸다 — 그것만 되돌리고, 다시 올리고, 그대로 적용한다."""
    with RA.ready() as me:
        a = Artist(me)
        end = a.tip()
        check("올린다", a.push(a.commit({ASSET: b"\0one"}))[0] == 0)
        seen = me.show("revert", "--to", "1")
        check("되돌릴 요청자 커밋을 보인다", me.said[0] == 0 and "함께 되돌릴 요청자 커밋" in me.said[1] and ASSET in me.said[1]
              and "되돌릴 사이클" not in me.said[1], me.said[1])
        me.cut = "/redmine/note"
        rc, said = me.do("revert", seen, "--to", "1", "--reason", "표가 틀렸다")
        check("되돌리다 끊기면 알린다", rc == 1 and "이어서" in said, said)
        me.cut = ""
        rc, said = me.do("revert", seen, "--to", "1", "--reason", "표가 틀렸다")
        got = a.section()
        check("에셋만 되돌린다", rc == 0 and "요청자 커밋 1번" in said and not a.has(ASSET) and got.cycles[0].state == CB.DONE
              and got.pushes[0].state == CB.REVERTED and RIG.git(me.rig.bare, "diff", "--stat", end, a.tip()) == "", said)
        check("더 되돌릴 것이 없다", me.run("revert", "show", me.wid, "--to", "1")[0] == 1)
        rc, said = a.push(a.commit({ASSET: b"\0two"}))
        check("되돌린 뒤 다시 올린다", rc == 0 and a.has(ASSET), said)
        rc, said = me.do("main", me.show("main"))
        check("에셋이 마지막이어도 적용한다", rc == 0 and me.rm.issues[101]["status"] == "완료", said)


def test_reverted_together():
    """사이클을 되돌리면 그 뒤에 올린 것도 함께 되돌아간다."""
    with RA.ready() as me:
        a = Artist(me)
        a.push(a.commit({ASSET: b"\0one"}))
        T.cycle(me.rig, me.rm, me.wid, 2, "return 2")
        T.Closer(me.rig, me.rm, me.wid).merge()
        a.push(a.commit({"Content/b.uasset": b"\0"}))
        seen = me.show("revert", "--to", "1")
        check("사이클과 올린 것을 함께 보인다", "사이클 2" in me.said[1] and "함께 되돌릴 요청자 커밋" in me.said[1], me.said[1])
        rc, said = me.do("revert", seen, "--to", "1", "--reason", "느리다")
        got = a.section()
        check("함께 되돌린다", rc == 0 and not a.has(ASSET) and not a.has("Content/b.uasset")
              and [p.state for p in got.pushes] == [CB.REVERTED] * 2 and got.cycles[1].state == CB.REVERTED, said)


def test_behind():
    """분산작업 브랜치가 앞서 나갔으면 먼저 합친다. 충돌하면 올리지 않는다."""
    with RA.ready() as me:
        a = Artist(me)
        start = a.tip()
        first, other, clash = (a.commit({p: d}, at=start) for p, d in (
            (ASSET, b"\0one"), ("Content/b.uasset", b"\0b"), (ASSET, b"\0two")))
        a.push(first)
        rc, said = a.push(other)
        parents = RIG.git(me.rig.bare, "log", "-1", "--format=%P", a.base).split()
        check("합쳐서 올린다", rc == 0 and parents == [first, other] and a.has(ASSET) and a.has("Content/b.uasset")
              and me.folders() == ["Demo"], said)
        before = me.world()
        rc, said = me.run("push", "show", me.wid, "--commit", clash)
        check("충돌하면 올리지 않는다", rc == 1 and "충돌" in said and ASSET in said and me.world() == before
              and me.folders() == ["Demo"], said)


def test_source():
    """사람이 고친 소스가 있으면 올리기 전에 빌드한다."""
    with RA.ready() as me:
        a, before = Artist(me), me.world()
        bad = a.commit({"pkg/a.py": b"def a():\n    return '\xea\xb9\xa8\xec\xa7\x90'\n", ASSET: b"\0"})
        seen = me.show("push", "--commit", bad)
        check("빌드가 실패하면 올릴 수 없다", me.said[0] == 1 and "실패" in me.said[1] and "소스" in me.said[1]
              and me.folders() == ["Demo", f"ax-push-{me.wid}"], me.said[1])
        rc, said = me.do("push", seen, "--commit", bad)
        check("실패한 것은 불러도 올리지 않는다", rc == 1 and me.world() == before, said)
        good = a.commit({"pkg/a.py": b"def a():\n    return 7\n"})
        rc, said = a.push(good)
        check("통과하면 올린다", rc == 0 and a.tip() == good and me.folders() == ["Demo"], f"{said} {me.folders()}")


def test_resume_and_refusals():
    with RA.ready() as me:
        a = Artist(me)
        head = a.commit({ASSET: b"\0"})
        seen = me.show("push", "--commit", head)
        me.cut = "/redmine/note"
        rc, said = me.do("push", seen, "--commit", head)
        check("올리고 적다가 끊기면 알린다", rc == 1 and "이어서" in said and a.tip() == head and not a.section().pushes, said)
        me.cut = ""
        rc, said = me.do("push", seen, "--commit", head)
        check("다시 부르면 적기만 한다", rc == 0 and a.tip() == head and len(a.section().pushes) == 1, said)
        hand = a.commit({"Content/b.uasset": b"\0"})
        RIG.git(me.root, "push", "-q", "origin", f"{hand}:refs/heads/{a.base}")
        rc, said = a.push(hand)
        check("손으로 먼저 올린 것도 보이고 적는다", rc == 0 and a.section().pushes[-1].commit == hand, said)
        before = me.world()
        for name, rev, needle in (("메인 브랜치의 커밋", "origin/main", "커밋"), ("없는 커밋", "none", "찾지 못했다")):
            rc, said = me.run("push", "show", me.wid, "--commit", rev)
            check(f"거절 — {name}", rc == 1 and needle in said and me.world() == before, said)
        me.configure(project="Other")
        rc, said = me.run("push", "show", me.wid, "--commit", hand)
        check("거절 — 다른 프로젝트", rc == 1 and "다른 프로젝트" in said and me.world() == before, said)


def tidy(me) -> None:
    """사용자가 고치던 것을 없앤다. 이때부터 작업 폴더를 바꿀 수 있다."""
    RIG.git(me.root, "checkout", "--", "pkg/a.py")


def at(me) -> tuple[str, str]:
    """작업 폴더의 브랜치와 커밋."""
    return RIG.git(me.root, "branch", "--show-current").strip(), RIG.git(me.root, "rev-parse", "HEAD").strip()


def test_folder():
    """작업 폴더가 등록 뒤 분산작업 브랜치로, 머지 뒤 최신으로, 적용 뒤 메인 브랜치로 바뀐다."""
    with RA.RC.ready() as (rig, rm, wid):
        close, base = RA.RC.Requester(rig), f"task/{wid}/base"

        def folder(*args: str) -> tuple[int, str]:
            got = subprocess.run([sys.executable, str(close.root / ".ax/lib/axmaster/clientside/ticket_folder.py"), *args],
                                 cwd=close.root, capture_output=True, text=True, encoding="utf-8")
            return got.returncode, got.stdout + got.stderr
        config = (close.root / ".git/config").read_text(encoding="utf-8")
        rc, said = folder("work", wid)
        check("고치던 것이 있으면 바꾸지 않는다", rc == 1 and "커밋하지 않은 변경" in said and "pkg/a.py" in said
              and close.state() == close.mine, said)
        rc, said = close.run("merge", wid, "--seen", close.seen(wid), "--opinion", "좋다")
        check("바꾸지 못해도 머지는 그대로다", rc == 0 and "작업 폴더는 바꾸지 않았다" in said and close.state() == close.mine, said)
        tidy(close)
        rc, said = folder("work", wid)
        check("같은 명령을 다시 부르면 바뀐다", rc == 0 and at(close) == (base, rig.heads()[base]), said)
        T.cycle(rig, rm, wid, 2, "return 2")
        rc, said = close.run("merge", wid, "--seen", close.seen(wid), "--opinion", "좋다")
        check("머지하면 최신이 된다", rc == 0 and at(close) == (base, rig.heads()[base]) and "return 2" in
              (close.root / "pkg/a.py").read_text(encoding="utf-8"), said)
        rc, said = folder("main")
        check("메인 브랜치로 돌아간다", rc == 0 and at(close) == ("main", rig.heads()["main"]), said)
        check("git 설정은 그대로다", (close.root / ".git/config").read_text(encoding="utf-8") == config)
        check("없는 작업은 거절한다", folder("work", "none")[0] == 1 and folder("work")[0] == 2
              and at(close)[0] == "main")


def test_folder_follows():
    """작업 폴더에서 커밋한 에셋을 올리고 적용하면 폴더가 따라온다."""
    with RA.ready() as me:
        a = Artist(me)
        tidy(me)
        RIG.git(me.root, "fetch", "-q", "origin")
        RIG.git(me.root, "switch", "-q", "--no-track", "-c", a.base, f"origin/{a.base}")
        other = a.commit({"Content/b.uasset": b"\0b"})
        (me.root / "Content").mkdir()
        (me.root / "Content/a.uasset").write_bytes(b"\0a")
        RIG.git(me.root, "add", "-A")
        RIG.git(me.root, "-c", "user.name=u", "-c", "user.email=u@example.com", "commit", "-q", "-m", "에셋")
        a.push(other)
        rc, said = me.run("push", "show", me.wid)
        check("비우면 지금 폴더의 커밋을 올린다", rc == 0 and "Content/a.uasset" in said and "먼저 합친다" in said, said)
        rc, said = me.do("push", me.show("push"))
        check("합쳐 올린 뒤 작업 폴더도 최신이다", rc == 0 and at(me) == (a.base, a.tip()) and (me.root / "Content/b.uasset").exists(), said)
        rc, said = me.do("revert", me.show("revert", "--to", "1"), "--to", "1", "--reason", "틀렸다")
        check("되돌리면 작업 폴더도 되돌아간다", rc == 0 and at(me) == (a.base, a.tip()) and not (me.root / "Content/a.uasset").exists(), said)
        RIG.git(me.root, "switch", "-q", "-c", "issue/7")
        rc, said = me.do("main", me.show("main"))
        check("다른 일을 하던 브랜치면 그대로 둔다", rc == 0 and at(me)[0] == "issue/7" and "그대로 뒀다" in said, said)
        RIG.git(me.root, "switch", "-q", "main")
        rc, said = me.do("main", me.show("main"), opinion="다시")
        check("다시 부르면 메인 브랜치의 최신으로 돌아온다", rc == 0 and at(me) == ("main", me.rig.heads()["main"]), said)


def test_clean():
    """적용하면 원격과 요청자 PC 의 브랜치까지 지운다. 남길 것은 남기고 까닭을 알린다."""
    def refs(me) -> str:
        return RIG.git(me.root, "for-each-ref", "--format=%(refname)", f"refs/heads/task/{me.wid}",
                       f"refs/remotes/origin/task/{me.wid}")
    with RA.ready(drop=True) as me:
        a = Artist(me)
        tidy(me)
        a.push(a.commit({ASSET: b"\0one"}))
        heads = me.rig.heads()
        lost = next(b for b in heads if b != "main" and heads[b] not in RIG.git(me.rig.bare, "rev-list", a.base).split())
        mine = RIG.git(me.root, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "내 것").strip()
        RIG.git(me.root, "branch", f"task/{me.wid}/mine", mine)
        rc, said = me.do("main", me.show("main"))
        check("원격의 작업 브랜치가 모두 없다", rc == 0 and set(me.rig.heads()) == {"main"}, said)
        check("요청자 PC 에는 올리지 않은 것만 남는다", refs(me).split() == [f"refs/heads/task/{me.wid}/mine"]
              and "올리지 않은 커밋이 1개" in said and at(me) == ("main", me.rig.heads()["main"]), f"{said} {refs(me)}")
        check("버린 커밋은 보관하고 Root 에 적는다", RIG.git(me.root, "rev-parse", f"refs/ax/pruned/{lost}").strip() == heads[lost]
              and heads[lost] in a.section().cleaned and "올려" not in a.section().cleaned and "좋다" in a.section().cleaned,
              a.section().cleaned)
    with RA.ready() as me:
        a = Artist(me)
        tidy(me)
        RIG.git(me.root, "fetch", "-q", "origin")
        RIG.git(me.root, "switch", "-q", "--no-track", "-c", a.base, f"origin/{a.base}")
        (me.root / "note.txt").write_text("쓰던 것", encoding="utf-8")
        seen, words = me.show("main"), T.typed(me.rig, "적용하자")
        go = ("main", "apply", me.wid, "--seen", seen, "--said", words)
        with me.undeletable():
            rc, said = me.run(*go)
        check("정리가 끊겨도 적용은 끝났다", rc == 0 and me.rm.issues[101]["status"] == "완료" and "다 정리하지 못했다" in said
              and a.base in me.rig.heads() and at(me)[0] == a.base and not a.section().cleaned, said)
        rc, said = me.run(*go)
        check("다시 부르면 원격을 마저 지운다", rc == 0 and set(me.rig.heads()) == {"main"} and "체크아웃 중이다" in said
              and refs(me).split() == [f"refs/heads/{a.base}"], said)
        (me.root / "note.txt").unlink()
        rc, said = me.run(*go)
        check("작업 폴더를 정리한 뒤 또 부르면 이 PC 도 끝난다", rc == 0 and not refs(me) and at(me)[0] == "main", f"{said} {refs(me)}")


def test_workers():
    """워커 PC 도 정리한다. 꺼진 워커는 남았다가 다음 차례에 정리된다."""
    from master.client import bundle
    from master.work import worker_clean as WC

    def shell(facts, cmd):
        r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    with RA.ready(cycles=2, drop=True) as me:
        a, tmp, asked = Artist(me), me.rig.tmp, []
        tidy(me)
        homes = {}
        for name in ("w2", "w3"):
            homes[name] = tmp / name
            RIG.git(tmp, "clone", "-q", str(me.rig.bare), str(homes[name]))
            for i, b in enumerate(sorted(x for x in me.rig.heads() if x != "main")):
                RIG.git(homes[name], "branch", "-q", "--no-track", b, f"origin/{b}")
        RIG.git(homes["w3"], "switch", "-q", a.base)
        mine = RIG.git(homes["w3"], "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "올리지 않은 것").strip()
        RIG.git(homes["w3"], "branch", f"task/{me.wid}/mine", mine)
        RIG.git(homes["w3"], "branch", "issue/7")
        paths = SimpleNamespace(root=me.twin, name=RIG.PROJECT)

        def facts(*off):
            return lambda: [bundle.HostFacts(host=n, user="u", path=str(p), driven="ssh", os="" if n in off else "linux")
                            for n, p in homes.items()]

        def left(name) -> list[str]:
            return RIG.git(homes[name], "for-each-ref", "--format=%(refname)", f"refs/heads/task/{me.wid}",
                           f"refs/remotes/origin/task/{me.wid}").split()

        def notes() -> list[str]:
            return [n for i, n in me.rm.said if i == 101 and "워커 PC" in n]

        def run(*off):
            return WC.run(paths, rm=me.rm, facts=facts(*off), runner=shell)
        check("적용 전에는 할 일이 없다", run() == {"finished": 0, "left": 0})
        seen, words = me.show("main"), T.typed(me.rig, "적용하자")
        go = ("main", "apply", me.wid, "--seen", seen, "--said", words)
        with me.undeletable():
            me.run(*go)
        check("원격을 정리하기 전에는 워커를 건드리지 않는다", run() == {"finished": 0, "left": 1} and a.base in "".join(left("w2")) and not notes())
        with patch.object(WC, "_live", lambda root, project: True), \
                patch("master.work.autodispatch.note_trigger", lambda *args, **kw: asked.append(args)):
            rc, said = me.run(*go)
        check("정리가 끝나면 마스터를 깨운다", rc == 0 and set(asked) == {(me.wid, RIG.PROJECT)} and "워커 PC" in said, f"{asked} {said}")
        check("꺼진 워커는 남는다", run("w3") == {"finished": 0, "left": 1} and not left("w2") and a.base in "".join(left("w3")), str(left("w2")))
        check("닿지 못한 것도 Root 에 적는다", len(notes()) == 1 and "w2: " in notes()[0] and "w3: 닿지 못했다" in notes()[0], str(notes()))
        run("w3")
        check("같은 말을 되풀이하지 않는다", len(notes()) == 1)
        check("다음 차례에 이어서 끝낸다", run() == {"finished": 1, "left": 0} and left("w3") == [f"refs/heads/task/{me.wid}/mine"], str(left("w3")))
        check("체크아웃 중이던 워커는 메인 브랜치로 돌아간다", RIG.git(homes["w3"], "branch", "--show-current").strip() == "main")
        check("남긴 것의 까닭을 적는다", len(notes()) == 2 and "mine" in notes()[1] and mine[:12] in notes()[1] and "w2" not in notes()[1], str(notes()))
        check("다른 브랜치는 그대로다", bool(RIG.git(homes["w3"], "branch", "--list", "issue/7")))
        check("끝난 작업은 다시 하지 않는다", run() == {"finished": 0, "left": 0} and len(notes()) == 2)
        check("시험은 운영 파견을 깨우지 않는다", not WC._live(me.twin, RIG.PROJECT) and not WC._live(tmp / RIG.PROJECT, RIG.PROJECT))


def test_workers_keep():
    """다른 폴더가 쓰는 브랜치와, 보관 기록에 이름과 커밋이 함께 적히지 않은 브랜치는 남긴다 (`#1510`)."""
    from master.client import bundle
    from master.work import worker_clean as WC

    def shell(facts, cmd):
        r = subprocess.run(["bash", "-c", cmd], capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    with RA.ready(drop=True) as me:
        a, home, side = Artist(me), me.rig.tmp / "w2", me.rig.tmp / "side"
        tidy(me)
        heads = me.rig.heads()
        RIG.git(me.rig.tmp, "clone", "-q", str(me.rig.bare), str(home))
        lost = next(b for b in heads if b != "main" and heads[b] not in RIG.git(me.rig.bare, "rev-list", a.base).split())
        used = next(b for b in heads if b not in ("main", a.base, lost))
        for b in (a.base, lost, used):
            RIG.git(home, "branch", "-q", "--no-track", b, f"origin/{b}")
        RIG.git(home, "worktree", "add", "-q", str(side), used)
        mine = RIG.git(home, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "올리지 않은 것").strip()
        RIG.git(home, "branch", f"task/{me.wid}/mine", mine)
        RIG.git(home, "branch", f"task/{me.wid}/other", heads[lost])
        rc, said = me.do("main", me.show("main"), opinion=f"{mine} 은 내가 볼게. 적용하자")
        check("승인한 말에 적힌 커밋도 Root 에 남는다", rc == 0 and mine in a.section().cleaned, said)
        facts = [bundle.HostFacts(host="w2", user="u", path=str(home), driven="ssh", os="linux")]
        got = WC.run(SimpleNamespace(root=me.twin, name=RIG.PROJECT), rm=me.rm, facts=lambda: facts, runner=shell)
        left = RIG.git(home, "for-each-ref", "--format=%(refname:short)", f"refs/heads/task/{me.wid}").split()
        note = next((n for i, n in me.rm.said if i == 101 and "워커 PC" in n), "")
        check("보관한 브랜치와 들어간 브랜치는 정리한다", got["finished"] == 1 and lost not in left and a.base not in left, f"{left} {note}")
        check("다른 폴더가 쓰는 브랜치는 남긴다", used in left and f"{used}(다른 작업 폴더" in note
              and not RIG.git(side, "status", "--porcelain") and RIG.git(side, "rev-parse", "HEAD").strip() == heads[used], note)
        check("승인한 말의 커밋은 보관 기록이 아니다", f"task/{me.wid}/mine" in left and mine[:12] in note, note)
        check("이름이 다르면 보관 기록이 아니다", f"task/{me.wid}/other" in left and "/other(" in note, note)


def folder_module():
    spec = importlib.util.spec_from_file_location("ticket_folder_repo", REPO / "client/runtime/ticket_folder.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_folder_keeps():
    """잃을 것이 있으면 폴더도 브랜치도 파일도 그대로다 (`#1510`)."""
    from master.work import coordinator
    mod = folder_module()

    def tip(me, name: str) -> str:
        return RIG.git(me.root, "for-each-ref", "--format=%(objectname)", f"refs/heads/{name}").strip()

    with RA.ready() as me:                                  # 무시 대상인 내 파일
        a, f, mine = Artist(me), mod.Folder(me.root, coordinator._git_rc), me.root / "local.ini"
        tidy(me)
        old = a.tip()
        RIG.git(me.root, "push", "-q", "origin", a.commit({"local.ini": "원격".encode()}) + f":refs/heads/{a.base}")
        with (me.root / ".git/info/exclude").open("a", encoding="utf-8") as out:
            out.write("local.ini\n")
        mine.write_text("내 것", encoding="utf-8")

        def refuse(name: str, branch: str) -> None:
            before, ref = at(me), tip(me, branch)
            try:
                said = "바꿨다: " + f.to(branch)
            except mod.FolderError as e:
                said = str(e)
            check(f"무시 파일이 덮이면 멈춘다 — {name}", "바꿨다" not in said and "local.ini" in said and at(me) == before
                  and tip(me, branch) == ref and mine.read_text(encoding="utf-8") == "내 것", f"{said} {at(me)}")
            RIG.git(me.root, "checkout", "-q", "-f", before[0])     # 바뀌었더라도 다음 경우는 처음부터 본다
            RIG.git(me.root, "reset", "-q", "--hard", before[1])
            mine.write_text("내 것", encoding="utf-8")
        RIG.git(me.root, "switch", "-q", "main")
        RIG.git(me.root, "branch", "-q", "-D", a.base) if tip(me, a.base) else None
        refuse("새 브랜치", a.base)
        RIG.git(me.root, "switch", "-q", "main")
        RIG.git(me.root, "branch", "-q", "-f", a.base, old)
        refuse("있던 브랜치", a.base)
        mine.unlink()
        RIG.git(me.root, "switch", "-q", "main")
        RIG.git(me.root, "branch", "-q", "-f", a.base, old)
        RIG.git(me.root, "switch", "-q", a.base)
        mine.write_text("내 것", encoding="utf-8")
        refuse("지금 브랜치", a.base)
        mine.unlink()
        check("파일을 치우면 바뀐다", bool(f.to(a.base)) and at(me) == (a.base, a.tip()), str(at(me)))

    with RA.ready() as me:                                  # 다른 폴더가 쓰는 브랜치 · 갈라진 브랜치
        a, f, side = Artist(me), mod.Folder(me.root, coordinator._git_rc), me.rig.tmp / "side"
        tidy(me)
        RIG.git(me.root, "fetch", "-q", "origin")
        RIG.git(me.root, "switch", "-q", "main")
        RIG.git(me.root, "branch", "-q", "--no-track", "-f", a.base, f"origin/{a.base}")
        RIG.git(me.root, "worktree", "add", "-q", str(side), a.base)
        RIG.git(me.root, "push", "-q", "origin", a.commit({"b.txt": b"1"}) + f":refs/heads/{a.base}")
        before, ref = at(me), tip(me, a.base)
        try:
            said = "바꿨다: " + f.to(a.base)
        except mod.FolderError as e:
            said = str(e)
        check("다른 폴더가 쓰는 브랜치면 그 폴더도 그대로다", "다른 작업 폴더" in said and at(me) == before and tip(me, a.base) == ref
              and not RIG.git(side, "status", "--porcelain"), f"{said} {RIG.git(side, 'status', '--porcelain')}")
        RIG.git(me.root, "worktree", "remove", "--force", str(side))
        f.to(a.base)
        mine = RIG.git(me.root, "commit-tree", "main^{tree}", "-p", "main", "-m", "내 것").strip()
        theirs = RIG.git(me.rig.bare, "-c", "user.name=u", "-c", "user.email=u@example.com", "commit-tree", "main^{tree}",
                         "-p", "main", "-m", "남의 것").strip()
        RIG.git(me.root, "branch", "-q", "-f", "main", mine)
        before = at(me)
        check("올리지 않은 커밋만 있으면 전처럼 바꾸고 알린다", "올리지 않은 커밋이 1개" in f.to("main") and at(me) == ("main", mine))
        f.to(a.base)
        RIG.git(me.rig.bare, "update-ref", "refs/heads/main", theirs)
        said = mod.follow(me.root, coordinator._git_rc, me.wid, home=True)
        check("갈라진 브랜치로는 바꾸지 않는다", "바꾸지 않았다" in said and "갈라졌다" in said and at(me) == before
              and tip(me, "main") == mine, f"{said} {at(me)}")


def test_folder_refusals():
    """에디터가 켜져 있거나 잃을 커밋이 있으면 그대로 둔다."""
    mod = folder_module()
    for name, line, want in (
            ("이 폴더", r'"C:\UE\UnrealEditor.exe" "C:\Work\NS\NS.uproject"', True), ("이름만 준 것", "UnrealEditor.exe NS -game", True),
            ("상대 경로", r"UnrealEditor.exe .\NS.uproject", True), ("위로 도는 경로", r'UnrealEditor.exe "..\NS\NS.uproject" -log', True),
            ("인자로 준 상대 경로", r'UnrealEditor.exe -project="..\NS\NS.uproject"', True),
            ("다른 프로젝트의 상대 경로", r"UnrealEditor.exe ..\NS2\NS2.uproject", False),
            ("읽을 수 없는 명령줄", "", True), ("옆의 임시 폴더", r'UnrealEditor.exe "C:\Work\ax-review-1\NS.uproject"', False),
            ("다른 프로젝트", r'UnrealEditor.exe "C:\Work\NS2\NS2.uproject"', False)):
        check(f"에디터 — {name}", mod.opens(line, r"C:\Work\NS", "NS") is want)
    from master.work import coordinator
    with RA.ready() as me:
        a, f = Artist(me), mod.Folder(me.root, coordinator._git_rc)
        tidy(me)
        with (me.root / ".git/info/exclude").open("a", encoding="utf-8") as out:
            out.write("*.uproject\n")
        (me.root / "Demo.uproject").write_text("{}", encoding="utf-8")
        before = at(me)

        def why() -> str:
            return mod.follow(me.root, coordinator._git_rc, me.wid)
        with patch.object(mod, "editors", lambda: [f'UnrealEditor.exe "{me.root}/Demo.uproject"']):
            check("에디터가 켜져 있으면 그대로 둔다", "에디터를 닫는다" in why() and at(me) == before, why())
        with patch.object(mod, "editors", side_effect=mod.FolderError("확인하지 못했다")):
            check("에디터를 확인하지 못하면 그대로 둔다", "확인하지 못했다" in why() and at(me) == before)
        with patch.object(mod, "editors", lambda: ['UnrealEditor.exe "/other/Demo.uproject"']):
            check("다른 폴더의 에디터는 막지 않는다", f.to(a.base) and at(me)[0] == a.base, str(at(me)))
        mine = RIG.git(me.root, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "내 것").strip()
        RIG.git(me.root, "reset", "-q", "--hard", mine)
        a.push(a.commit({ASSET: b"\0"}))
        said = why()
        check("올리지 않은 커밋은 그대로 둔다", at(me) == (a.base, mine) and "올리지 않은 커밋이 1개" in said and "합치지 않았다" in said, said)
        f.to("main")
        RIG.git(me.root, "checkout", "-q", "--detach")
        lost = RIG.git(me.root, "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "떠 있는 것").strip()
        RIG.git(me.root, "checkout", "-q", lost)
        check("브랜치에 없는 커밋 위면 그대로 둔다", "어느 브랜치에도 없는" in why() and at(me) == ("", lost), why())


if __name__ == "__main__":
    for fn in (test_whole_way, test_only_assets_last, test_reverted_together, test_behind, test_source, test_resume_and_refusals,
               test_folder, test_folder_follows, test_folder_refusals, test_folder_keeps, test_clean, test_workers, test_workers_keep):
        fn()
    print(f"{'OK' if not T.FAIL else 'FAIL'} test_requester_assets: {T.PASS}/{T.PASS + T.FAIL} 통과")
    sys.exit(1 if T.FAIL else 0)
