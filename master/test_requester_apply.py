"""`#1467` — 요청자 기계(`.33`)에서 되돌리고, 메인 브랜치에 적용하고, 원격 브랜치를 정리한다.

배달 목록 그대로 놓은 사본을 요청자의 토큰 범위로 돌린다. 마감 기록은 마스터의 실제 경로를 지나 임시 트윈 폴더에
남는다. 실행: .venv/bin/python master/test_requester_apply.py
"""
from __future__ import annotations

import contextlib
import sys
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO), str(REPO / "master")]

import test_requester_close as RC                   # noqa: E402
from master import cycle_block as CB                # noqa: E402
from master import issue_infra, issue_remote        # noqa: E402
from master import issue_span                       # noqa: E402
from master import spec_block as SB                 # noqa: E402
from master.client import bundle                    # noqa: E402
from master.context_synth import issue_track        # noqa: E402
from master.work import ticket_finish               # noqa: E402

T, RIG, check = RC.T, RC.RIG, RC.check
PRUNED = "refs/ax/pruned"


class Applier(RC.Requester):
    """되돌리기 · 적용 · 정리를 부르는 요청자."""

    command, uses = "ticket_apply", "utf8"

    def __init__(self, rig, rm, wid: str, **config):
        super().__init__(rig, **config)
        self.rm, self.wid, self.twin = rm, wid, rig.tmp / "twin"
        self.twin.mkdir(exist_ok=True)
        self.tree = f"ax-review-{wid}"

    def show(self, what: str, *more: str) -> str:
        """보이고 확인 값을 받는다."""
        self.said = self.run(what, "show", self.wid, *more)
        return self.said[1].partition("확인 값 `")[2].partition("`")[0]

    def do(self, what: str, seen: str, *more: str, opinion: str = "좋다") -> tuple[int, str]:
        return self.run(what, "apply", self.wid, "--seen", seen, "--opinion", opinion, *more)

    def world(self) -> tuple:
        """거절했을 때 바뀌면 안 되는 것."""
        return (self.rig.heads(), T.body(self.rm, 101), self.rm.issues[101].get("status"), len(self.rm.said),
                self.rig.work(self.wid)["merge_status"], issue_track.current(self.twin, 101), self.state())

    def tests(self, text: str) -> None:
        self.rm.issues[101]["description"] = SB.put(self.rm.issues[101]["description"], text)


    @contextlib.contextmanager
    def undeletable(self):
        """원격이 브랜치 삭제를 거절하는 동안."""
        RIG.git(self.rig.bare, "config", "receive.denyDeletes", "true")
        try:
            yield
        finally:
            RIG.git(self.rig.bare, "config", "--unset", "receive.denyDeletes")


@contextlib.contextmanager
def ready(cycles: int = 1, drop: bool = False, **config):
    """사이클을 머지한 작업과 요청자, 그리고 마감을 받을 마스터."""
    with RC.ready() as (rig, rm, wid):
        c = T.Closer(rig, rm, wid)
        if drop:
            c.drop(c.load().pieces[1].issue)
        c.merge()
        for no in range(2, cycles + 1):
            T.cycle(rig, rm, wid, no, f"return {no}")
            c.merge()
        me = Applier(rig, rm, wid, **config)

        def source(project):
            return (lambda *a: issue_span._run_git(rig.bare, *a)), str(rig.bare), "main"
        with patch.object(ticket_finish, "span_source", source), \
                patch.object(issue_infra, "project_root", lambda project: me.twin), \
                patch.object(issue_remote, "requester_is_master", lambda project: False), \
                patch.object(ticket_finish.REC, "default_health_hook", None), \
                patch.object(issue_remote, "infra_fixes_hook", lambda repo: None), \
                patch.object(T.redmine, "update_issue", lambda iid, **kw: rm.update_issue(iid, **kw)):
            yield me


def test_whole_way():
    """되돌리고 · 빌드해 보이고 · 적용하고 · 정리한다."""
    with ready(cycles=2, drop=True) as me:
        rig, rm, wid, base = me.rig, me.rm, me.wid, f"task/{me.wid}/base"
        before = me.world()
        seen = me.show("revert", "--to", "1")
        check("① 되돌릴 사이클과 파일을 먼저 보인다", me.said[0] == 0 and "사이클 2" in me.said[1] and "pkg/a.py" in me.said[1]
              and me.world() == before, me.said[1])
        rc, said = me.do("revert", "x", "--to", "1", "--reason", "느리다")
        check("① 본 것과 다르면 되돌리지 않는다", rc == 1 and "다르다" in said and me.world() == before, said)
        rc, said = me.do("revert", seen, "--to", "1", "--reason", "느리다")
        now, first = rig.heads(), CB.read(T.body(rm, 101)).cycles[0]
        check("① 분산작업 브랜치에 되돌리는 커밋이 올라간다", rc == 0 and now[base] != before[0][base]
              and {k for k in now if now[k] != before[0][k]} == {base}
              and RIG.git(rig.bare, "diff", "--stat", first.end_rev, now[base]) == "", said)
        check("① Root 티켓에 적는다", CB.read(T.body(rm, 101)).cycles[1].state == CB.REVERTED)

        before, main = me.world(), now["main"]
        seen = me.show("main")
        rc, said = me.said
        check("② 티켓과 파일과 빌드 결과를 보인다", rc == 0 and len(seen) == 12 and "들어갈 티켓" in said and "사이클 2" in said
              and "pkg/a.py" in said and "합친 빌드 [통합] 통과" in said, said)
        check("② 지울 브랜치도 함께 보인다", "적용하면 지울 브랜치 5개" in said and base in said and "이 저장소에 보관" in said, said)
        check("② 보기만으로는 아무것도 바뀌지 않는다", me.world() == before)
        check("③ 임시 폴더를 남기고 경로를 알린다", me.folders() == ["Demo", me.tree] and me.tree in said and "실물 시험" not in said, said)
        rc, said = me.do("main", "x")
        check("④ 본 것과 다르면 올리지 않는다", rc == 1 and "다르다" in said and me.world() == before, said)
        rc, said = me.do("main", seen, opinion=" ")
        check("④ 사용자의 말이 없으면 올리지 않는다", rc == 1 and me.world() == before, said)
        with me.undeletable():
            rc, said = me.do("main", seen, opinion="열어 봤다")
        now, track = rig.heads(), issue_track.current(me.twin, 101) or {}
        check("④ 메인 브랜치에 올린다", rc == 0 and now["main"] != main and now[base] in RIG.git(rig.bare, "rev-list", "main"), said)
        check("④ 작업 폴더는 그대로고 임시 폴더는 없다", me.state() == me.mine and me.folders() == ["Demo"], str(me.folders()))
        check("⑤ 마감 추적과 Root 티켓", (track.get("base"), track.get("end")) == (main, now["main"])
              and rm.issues[101]["status"] == "완료" and rig.work(wid)["merge_status"] == "merged", str(track))
        check("⑤ 사용자의 말이 노트에 남는다", any(i == 101 and "열어 봤다" in n for i, n in rm.said))
        check("⑤ 정리하지 못해도 적용한 것은 그대로다", set(now) == set(before[0]) and "다 정리하지 못했다" in said, said)

        seen = me.show("clean")
        rc, said = me.said
        check("⑤ 지울 브랜치를 보인다", rc == 0 and base in said and "이 저장소에 보관" in said and rig.heads() == now, said)
        rc, said = me.do("clean", seen, opinion="지우자")
        alone = [k for k, v in now.items() if k != "main" and v not in RIG.git(rig.bare, "rev-list", "main").split()]
        check("⑤ 한꺼번에 지운다", rc == 0 and set(rig.heads()) == {"main"}, said)
        check("⑤ 없는 커밋은 이 저장소에 남긴다", alone and all(RIG.git(me.root, "rev-parse", f"{PRUNED}/{k}") == now[k] for k in alone)
              and all(now[k] in T.body(rm, 101) for k in alone), str(alone))
        check("⑤ 작업 폴더는 그대로다", me.state() == me.mine and me.folders() == ["Demo"])
        done, seen = me.world(), me.show("main")
        rc, said = me.do("main", seen, opinion="다시")
        check("⑤ 두 번 적지 않는다", rc == 0 and "이미 적용했다" in said and "이미 정리했다" in said and me.world() == done, said)


def test_user_tests():
    """Root 티켓에 실물 시험이 있으면 결과를 묻는다. 빌드가 실패하면 적용할 수 없다."""
    with ready() as me:
        me.tests("## 완료 조건\n- K1 [E2E] 상점을 연다 · 경로: 에디터 · 입력: 없음 · 기대: 열린다 · 명령: 직접")
        seen, before = me.show("main"), me.world()
        check("③ 실물 시험을 보인다", "상점을 연다" in me.said[1] and "결과도 묻는다" in me.said[1], me.said[1])
        rc, said = me.do("main", seen)
        check("③ 결과를 안 적으면 멈춘다", rc == 1 and "--tested" in said and me.world() == before, said)
        rc, said = me.do("main", seen, "--tested", "잘 열린다")
        check("③ 결과를 적으면 적용한다", rc == 0 and any("잘 열린다" in n for _i, n in me.rm.said), said)
    with ready(tests={"start_dir": "pkg", "pattern": "none_*.py"}) as me:
        before, seen = me.world(), me.show("main")
        rc, said = me.said
        check("② 빌드가 실패하면 확인 값이 없다", rc == 1 and not seen and "적용할 수 없다" in said and me.tree in said
              and me.world() == before, said)


def test_moved():
    """보여 준 뒤에 달라지면 올리지 않는다."""
    with ready() as me:
        seen = me.show("main")
        bare = me.rig.bare
        RIG.git(bare, "update-ref", "refs/heads/main", RIG.git(bare, "commit-tree", "main^{tree}", "-p", "main", "-m", "다른 커밋"))
        before = me.world()
        rc, said = me.do("main", seen)
        check("④ 메인 브랜치가 바뀜", rc == 1 and "다르다" in said and me.world() == before, said)
        seen = me.show("main")
        (me.root / ".git" / f"ax-apply-{me.wid}").unlink()
        rc, said = me.do("main", seen)
        check("④ 빌드 기록이 없음", rc == 1 and "빌드 기록이 없다" in said and me.world() == before, said)
        seen = me.show("main")
        with patch.object(Path, "rename", side_effect=PermissionError("쓰는 중")):
            rc, said = me.do("main", seen)
        check("④ 에디터가 열려 있음", rc == 1 and "에디터를 닫고" in said and me.world() == before
              and me.folders() == ["Demo", me.tree], said)
        check("④ 닫고 다시 부르면 적용한다", me.do("main", seen)[0] == 0)


def test_resume():
    """어디서 끊겨도 같은 명령으로 이어서 한다."""
    for name, cut in (("큐", "/works/"), ("마감", "/ticket/finish")):
        with ready() as me:
            seen, start = me.show("main"), me.rig.heads()["main"]
            me.cut = cut
            rc, said = me.do("main", seen)
            end = me.rig.heads()["main"]
            check(f"⑤ {name} 에서 끊기면 알린다", rc == 1 and "이어서" in said and end != start
                  and me.rm.issues[101].get("status") != "완료", said)
            me.cut = ""
            rc, said = me.do("main", seen)
            check(f"⑤ {name} — 이어서 끝낸다", rc == 0 and me.rig.heads()["main"] == end and me.rm.issues[101]["status"] == "완료"
                  and me.folders() == ["Demo"] and me.state() == me.mine, f"{said} {me.folders()}")
    with ready() as me:
        seen = me.show("revert", "--to", "0")
        me.cut = "/redmine/note"
        rc, said = me.do("revert", seen, "--to", "0", "--reason", "r")
        end = me.rig.heads()
        check("⑤ 되돌리다 끊기면 알린다", rc == 1 and "이어서" in said, said)
        me.cut = ""
        rc, said = me.do("revert", seen, "--to", "0", "--reason", "r")
        check("⑤ 되돌리기를 이어서 끝낸다", rc == 0 and me.rig.heads() == end, said)


def test_refusals():
    """다른 프로젝트 · 골조 작업 · 메인 브랜치에 없는 커밋."""
    with ready() as me:
        rig, wid = me.rig, me.wid
        before = me.world()
        me.configure(project="Other")
        for what, more in (("revert", ("--to", "0")), ("main", ()), ("clean", ())):
            rc, said = me.run(what, "show", wid, *more)
            check(f"다른 프로젝트의 작업 — {what}", rc == 1 and "다른 프로젝트" in said and me.world() == before, said)
        me.configure()
        check("--repo 와 --project 는 받지 않는다", all(me.run("main", "show", wid, a, "x")[0] == 2 for a in ("--repo", "--project")))
        old = rig.register([RIG.spec("a")]).work_id
        for what, more in (("revert", ("--to", "0")), ("main", ()), ("clean", ())):
            rc, said = me.run(what, "show", old, *more)
            check(f"골조 작업 — {what}", rc == 1 and "티켓으로 도는" in said, said)

        def ask(work=wid, **payload):
            body = {"project": RIG.PROJECT, "commit": rig.heads()["main"], "opinion": "좋다", **payload}
            got = rig.client.post(f"/api/v1/works/{work}/ticket/finish", json=body)
            return got.status_code, got.text

        check("서버 — 없는 작업", ask("none")[0] == 404)
        check("서버 — 적용 전", ask()[0] == 409 and me.world() == before)
        rig.idx.works[wid]["merge_status"] = "merged"
        before = me.world()
        for name, kw, needle in (("다른 프로젝트", {"project": "Other"}, "다른 프로젝트"), ("프로젝트를 안 적음", {"project": ""}, "다른 프로젝트"),
                                 ("메인 브랜치에 없는 커밋", {"commit": rig.heads()[f"task/{wid}/base"]}, "확인하지 못했다"),
                                 ("올리지 않고 올렸다고 함", {}, "확인하지 못했다"), ("사용자의 말 없음", {"opinion": " "}, "비었다")):
            code, said = ask(**kw)
            check(f"서버 — {name}", code == 409 and needle in said and me.world() == before, said)
        rig.idx.works[old]["merge_status"] = "merged"
        code, said = ask(old)
        check("서버 — 골조 작업", code == 409 and "티켓으로 도는" in said, said)
        with patch.object(issue_remote, "requester_is_master", lambda project: True):
            code, said = ask()
        check("서버 — 마스터가 적용하는 프로젝트", code == 409 and "마스터에서" in said and me.world() == before, said)


def test_guide():
    """안내의 명령과 배달된 자리가 같다."""
    skills = REPO / "master/client/skills"
    path = ".ax/lib/axmaster/clientside/ticket_apply.py"
    text = (skills / "ax-review/reference/ticket-apply.md").read_text(encoding="utf-8")
    check("⑥ 안내한 명령 여섯", all(f"{path} {what} {step} <work_id>" in text for what in ("revert", "main", "clean")
                              for step in ("show", "apply")))
    check("⑥ 안내한 자리에 배달된다", path.removeprefix(".ax/lib/axmaster/") in bundle.payloads_for("requester"))
    check("⑥ ax-review 가 티켓 작업을 그 문서로 보낸다", "reference/ticket-apply.md" in (skills / "ax-review/SKILL.md").read_text(encoding="utf-8"))
    check("⑥ 머지 안내가 이어진다", "아직 없다" not in (skills / "ax-advance/reference/ticket-close.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    for fn in (test_whole_way, test_user_tests, test_moved, test_resume, test_refusals, test_guide):
        fn()
    print(f"{'OK' if not T.FAIL else 'FAIL'} test_requester_apply: {T.PASS}/{T.PASS + T.FAIL} 통과")
    sys.exit(1 if T.FAIL else 0)
