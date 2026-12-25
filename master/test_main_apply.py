"""`#1439` 메인 브랜치 적용 — 막아야 할 때 아무것도 바꾸지 않고, 끊긴 뒤 다시 부르면 남은 것만 한다.

임시 큐와 임시 Git 원격, 메모리 Redmine 으로 돈다. 실행: .venv/bin/python master/test_main_apply.py
"""
from __future__ import annotations

import sys
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "master")]

import test_work_tickets as T                       # noqa: E402
from master import issue_lock, issue_wrapup         # noqa: E402
from master import cycle_block as CB                # noqa: E402
from master import spec_block as SB                 # noqa: E402
from master.context_synth import issue_track        # noqa: E402
from master.work import main_apply as M             # noqa: E402
from master.work import review                      # noqa: E402

RIG, PC, check = T.RIG, T.PC, T.check
SPEC = """## 완료 조건
- K1 [E2E] 함수를 부른다 · 경로: {file} · 입력: 없음 · 기대: rc=0 · 명령: {py} -B {file}
"""


def spec(file: str = "pkg/a.py") -> str:
    return SPEC.format(py=sys.executable, file=file)


def swept(ok: bool = True):
    return lambda tree, repo: {"id": "전수 검사", "level": "통합", "rc": 0 if ok else 1, "ok": ok,
                               "tail": [f"폴더 {Path(tree).name}"], "command": "", "expect": "rc=0"}


class Applier(T.Closer):
    """운영 저장소와 트윈 폴더를 갖춘 적용 명령."""

    def __init__(self, rig, rm, wid: str, *, cases: str = ""):
        super().__init__(rig, rm, wid)
        self.op, self.root = rig.tmp / "op", rig.tmp / "twin"
        self.root.mkdir()
        RIG.git(rig.tmp, "clone", "-q", "-b", "main", str(rig.bare), str(self.op))
        self.kw = {"api": rig.api, "rm": rm, "root": self.root}
        if cases:
            self.spec(cases)

    def spec(self, text: str) -> None:
        old = self.rm.issues[101]["description"]
        self.rm.issues[101]["description"] = SB.put(old, text)
        self.rm.said.append((101, "[ax:interview-spec]\n\n" + SB.digest_note(SB.parse(self.rm.issues[101]["description"]))))

    def show(self, ok: bool = True) -> dict:
        return M.show(self.op, self.wid, sweep_fn=swept(ok), **self.kw)

    def refused(self) -> str:
        try:
            return "거절하지 않았다 " + self.show()["text"]
        except PC.CloseError as e:
            return str(e)

    def apply(self, seen: str, opinion: str = "넣자", **kw) -> dict:
        said = T.typed(self.rig, opinion)
        return M.apply(self.op, self.wid, seen=seen, said=said, hooks={}, **{**self.kw, **kw})

    def state(self) -> tuple:
        """바뀌면 안 되는 것 모두."""
        return (self.rig.heads(), T.body(self.rm, 101), self.rm.issues[101].get("status"), len(self.rm.said),
                self.rig.work(self.wid)["merge_status"], RIG.git(self.op, "rev-parse", "HEAD"),
                issue_track.current(self.root, 101), len(RIG.git(self.op, "worktree", "list").splitlines()))


@contextmanager
def ready(*, merge: bool = True, cases: str = ""):
    """사이클 하나를 머지한 작업."""
    with T.running() as (rig, rm):
        register, parent = rig.register, rm.root("## 문제\n\n값을 돌려주지 않는다.")
        rig.register = lambda specs, **kw: register(specs, prefill=False, parent_issue=parent, **kw)
        a = Applier(rig, rm, T.worked(rig, rm), cases=cases or spec())
        if merge:
            a.merge()
        yield a


def main_commits(a) -> int:
    return len(RIG.git(a.rig.bare, "rev-list", "--first-parent", "main").splitlines())


def elsewhere(a, branch: str) -> str:
    """다른 사람이 그 브랜치에 커밋을 더한다."""
    tree = a.rig.tmp / "other"
    if not tree.exists():
        RIG.git(a.rig.tmp, "clone", "-q", str(a.rig.bare), str(tree))
    RIG.git(tree, "fetch", "-q", "origin")
    RIG.git(tree, "checkout", "-q", "--detach", f"origin/{branch}")
    (tree / f"{branch.replace('/', '_')}.txt").write_text("x", encoding="utf-8")
    RIG.git(tree, "add", "-A")
    RIG.git(tree, "commit", "-q", "-m", "다른 커밋")
    RIG.git(tree, "push", "-q", "origin", f"HEAD:{branch}")
    return RIG.git(tree, "rev-parse", "HEAD")


def stays(name: str, a, needle: str) -> None:
    before = a.state()
    said = a.refused()
    check(f"보이지 않는다 — {name}", needle in said and a.state() == before, said)


def test_show():
    with ready() as a:
        before, got = a.state(), a.show()
        text = got["text"]
        check("보이기만 한다", a.state() == before and got["ok"] and len(got["seen"]) == 12)
        check("들어갈 것과 검사를 보인다", all(s in text for s in (
            "들어갈 티켓", "사이클 1 #102", "M pkg/a.py", "전수 검사 [통합] 통과", "K1 [E2E] 통과", "ax-review-")), text)
        check("확인 값이 같다", a.show()["seen"] == got["seen"])
        bad = a.show(ok=False)
        check("검사가 실패하면 확인 값이 없다", not bad["ok"] and not bad["seen"] and "적용할 수 없다" in bad["text"]
              and got["seen"] not in bad["text"] and a.state() == before, bad["text"])
        a.spec(spec("pkg/none.py"))
        bad = a.show()
        check("실물 시험이 실패해도 없다", not bad["ok"] and not bad["seen"] and "K1 [E2E] 실패" in bad["text"], bad["text"])


def test_left_out():
    """버린 티켓과 되돌린 사이클은 따로 보인다."""
    with ready(merge=False) as a:
        lost = a.load().pieces[1]
        a.drop(lost.issue)
        a.merge()
        go, left = a.show()["text"].split("### 들어가지 않는 티켓")
        check("버린 티켓은 따로 보인다", "#102" in go and f"#{lost.issue}" not in go and f"#{lost.issue}" in left
              and "폐기" in left, go + left)
        T.cycle(a.rig, a.rm, a.wid, 2, "return 2")
        a.merge()
        a.undo(1)
        go, left = a.show()["text"].split("### 들어가지 않는 티켓")
        check("되돌린 사이클도 따로 보인다", "사이클 2" not in go and "사이클 2" in left and "되돌림" in left, go + left)


def test_refusals():
    with ready(merge=False) as a:
        stays("끝나지 않은 사이클", a, "모두 끝난 뒤에")
    with ready(merge=False) as a:
        a.drop(*[p.issue for p in a.load().pieces])
        stays("모두 버린 작업", a, "넣을 것이 없다")
    with ready() as a:
        with patch.object(M.case_run, "from_body", lambda body: ([], "스펙 영역이 없다")):
            stays("실물 시험 없음", a, "돌릴 수 있는 실물 시험이 없다")
        a.rm.issues[101]["description"] = a.rm.issues[101]["description"].replace("함수를 부른다", "함수를 두 번 부른다")
        stays("승인 뒤 바뀐 시험", a, "승인 뒤 바뀌었다")
    with ready() as a:
        with patch.object(issue_lock, "current", lambda root: {"issue_id": 77}):
            stays("진행 중인 일감", a, "#77 일감이 진행 중")
        (a.op / "junk.txt").write_text("x", encoding="utf-8")
        stays("깨끗하지 않은 운영 저장소", a, "깨끗하지 않다")
        (a.op / "junk.txt").unlink()
        RIG.git(a.op, "checkout", "-q", "-b", "side")
        stays("다른 브랜치의 운영 저장소", a, "main 에 있지 않다")
        RIG.git(a.op, "checkout", "-q", "main")
        elsewhere(a, "main")
        stays("뒤처진 운영 저장소", a, "메인 브랜치")
        elsewhere(a, f"task/{a.wid}/base")
        stays("사이클 뒤에 바뀐 분산작업 브랜치", a, "마지막 사이클 뒤에 바뀌었다")
    with ready() as a:
        (a.op / "pkg/a.py").write_text("def a():\n    return 99\n", encoding="utf-8")
        RIG.git(a.op, "commit", "-q", "-am", "겹치는 커밋")
        RIG.git(a.op, "push", "-q", "origin", "main")
        stays("충돌", a, "합치지 못했다")
    with T.running() as (rig, rm):
        a = Applier(rig, rm, rig.register([RIG.spec("a")]).work_id)
        check("티켓 없는 작업", "티켓으로 도는" in a.refused(), a.refused())


def test_apply():
    with ready() as a:
        seen, before = a.show()["seen"], a.state()
        for name, args, needle in (("본 것과 다름", ("x",), "본 것과 다르다"), ("사용자의 말 없음", (seen, " "), "입력 번호")):
            got = a.apply(*args)
            check(f"적용하지 않는다 — {name}", not got["ok"] and needle in got["why"] and a.state() == before, str(got))
        M.CP.clear(a.root, 101)
        got = a.apply(seen)
        check("적용하지 않는다 — 검사 기록 없음", not got["ok"] and "통과한 검사 기록이 없다" in got["why"] and a.state() == before,
              str(got))
        a.show()
        old, n = RIG.git(a.op, "rev-parse", "HEAD"), main_commits(a)
        got = a.apply(seen, "좋다. 넣자")
        now, track, heads = RIG.git(a.op, "rev-parse", "HEAD"), issue_track.current(a.root, 101), a.rig.heads()
        check("적용한다", got["ok"] and got["commit"] == now == heads["main"] and main_commits(a) == n + 1, str(got))
        check("큐와 Root 티켓", a.rig.work(a.wid)["merge_status"] == "merged" and a.rm.issues[101]["status"] == "완료")
        pieces = [w.branch for c in a.cycles() for w in c.works]
        check("워커 커밋이 추적에 오른다", (track["base"], track["end"]) == (old, now)
              and {before[0][b] for b in pieces} <= {h["sha"] for h in track["hashes"]}, str(track))
        note = a.rm.said[-1][1]
        check("Root 의 노트", "사용자: 좋다. 넣자" in note and "삭제 이어서 한다" in note, note)
        kept = RIG.git(a.op, "for-each-ref", "--format=%(refname)", f"refs/heads/task/{a.wid}", f"refs/remotes/origin/task/{a.wid}")
        check("이어서 원격과 운영 저장소의 브랜치를 지운다", set(heads) == {"main"} and not kept and "지웠다" in got["cleaned"]
              and CB.read(T.body(a.rm, 101)).cleaned and RIG.git(a.op, "branch", "--show-current").strip() == "main", got["cleaned"])
        done = a.state()
        got = a.apply(seen)
        check("두 번 넣지 않는다", got["ok"] and got["already"] and a.state() == done, str(got))
        check("이미 넣은 것을 보인다", "이미 메인 브랜치에 있다" in a.show()["text"])
        deps = issue_wrapup.Deps(track=lambda i, p: issue_track.current(a.root, i), lock=lambda p: None, freshness=lambda: [])
        got = issue_wrapup.run(101, repo=a.op, dry_run=True, deps=deps, out=lambda line: None)
        check("마감 명령이 이 기록을 받는다", any("main=origin/main" in line for line in got.lines), "\n".join(got.lines))


def test_spec_later():
    """서버가 만든 Root 에 시험이 없으면 멈추고, 적은 뒤에는 끝까지 간다."""
    with T.running() as (rig, rm):
        a = Applier(rig, rm, T.worked(rig, rm))
        a.merge()
        stays("처음부터 시험이 없는 Root", a, "스펙 영역이 없다")
        a.spec(spec())
        got = a.apply(a.show()["seen"])
        check("시험을 적은 뒤 적용한다", got["ok"] and rm.issues[101]["status"] == "완료", str(got))


def test_moved():
    """보여 준 뒤에 브랜치가 바뀌면 올리지 않는다."""
    with ready() as a:
        seen = a.show()["seen"]
        elsewhere(a, "main")
        RIG.git(a.op, "pull", "-q", "origin", "main")
        before, got = a.state(), a.apply(seen)
        check("메인 브랜치가 바뀜", not got["ok"] and "본 것과 다르다" in got["why"] and a.state() == before, str(got))
    with ready() as a:
        seen, real = a.show()["seen"], M._ready

        def late(repo, root):
            real(repo, root)
            elsewhere(a, "main")

        with patch.object(M, "_ready", late):
            got = a.apply(seen)
        check("확인한 직후에 바뀜", not got["ok"] and "올리지 않았다" in got["why"]
              and a.rig.work(a.wid)["merge_status"] != "merged" and a.rm.issues[101].get("status") != "완료"
              and a.cycles()[-1].end_rev not in RIG.git(a.rig.bare, "rev-list", "main"), str(got))


def test_resume():
    """어느 단계에서 끊겨도 같은 명령이 이어서 한다."""
    def api_down(a):
        def api(method, path, payload=None, **kw):
            if method == "PATCH":
                raise RuntimeError("큐가 끊겼다")
            return a.rig.api(method, path, payload, **kw)
        return a.apply(a.seen, api=api)

    def broken(target, name):
        def run(a):
            with patch.object(target, name, side_effect=PC.CloseError("끊겼다")):
                return a.apply(a.seen)
        return run

    def closing(a):
        a.rm.broken = True
        try:
            return a.apply(a.seen)
        finally:
            a.rm.broken = False

    def untracked(a):
        with patch.object(M.REC, "default_register", lambda *args, **kw: {"ok": False, "why": "끊겼다"}):
            return a.apply(a.seen)

    for name, cut in (("큐를 못 바꿈", api_down), ("운영 저장소를 못 맞춤", broken(M, "_sync")), ("추적에 못 올림", untracked),
                      ("티켓을 못 닫음", closing)):
        with ready() as a:
            a.seen, n = a.show()["seen"], main_commits(a)
            got = cut(a)
            check(f"{name} — 알린다", not got["ok"] and "다시 부르면" in got["why"] and a.rm.issues[101].get("status") != "완료",
                  str(got))
            elsewhere(a, "main")                        # 그사이 다른 커밋이 올라와도 이어진다
            got = a.apply(a.seen)
            track = issue_track.current(a.root, 101)
            check(f"{name} — 이어서 끝낸다", got["ok"] and not got["already"] and a.rm.issues[101]["status"] == "완료"
                  and a.rig.work(a.wid)["merge_status"] == "merged" and track["end"] == got["commit"] and track["round"] == 1
                  and main_commits(a) == n + 2 and RIG.git(a.op, "rev-parse", "HEAD") == a.rig.heads()["main"], str(got))


def main() -> int:
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    total = T.PASS + T.FAIL
    print(f"{'OK' if not T.FAIL else 'FAIL'} test_main_apply: {T.PASS}/{total} 통과")
    return 1 if T.FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
