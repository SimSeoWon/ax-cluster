"""`#1375` K1 — 한 벌의 코드(트리)에서 시나리오를 돌려 관측값을 JSON 으로 낸다.

`k1_compare.py` 가 옛 코드와 새 코드에 각각 이 파일을 먹인다. 실제 git(임시 bare 원격·실제 pre-push 훅)을 쓰고
네트워크·큐·Redmine 은 없다. 커밋 시각이 환경 변수로 고정돼 있어 결과가 같으면 커밋 해시까지 같다.

    PYTHONPATH=<트리> python scenarios.py <빈 작업 폴더> <결과 JSON>
"""
from __future__ import annotations

import dataclasses
import json
import os
import subprocess
import sys
from pathlib import Path

from master import wayfinder_branches as WB
from master.work import attempt as A
from master.work import cleanup as CL
from master.work import coordinator as C
from master.work import review as R
from master.work import subbranch as SB
from master.work.branch_names import candidate_branch, durable_branch

W = "20261223_0900_cmp_abcd1234"
RID = 1008
GW = "gitea-write"
OUT: dict = {}


def git(cwd, *args, ok=True) -> str:
    p = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(cwd), *args],
                       capture_output=True, text=True)
    if ok and p.returncode != 0:
        raise RuntimeError(f"git {args} rc={p.returncode} {p.stderr}")
    return p.stdout.strip()


def plain(value):
    if dataclasses.is_dataclass(value):
        value = dataclasses.asdict(value)
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    return value if isinstance(value, (str, int, float, bool, type(None))) else str(value)


class World:
    """bare 원격 + 클론. `origin` 과 `gitea-write` 가 같은 bare 를 가리킨다."""

    def __init__(self, base: Path, name: str, hook: bool = False):
        self.root = base / name
        self.root.mkdir(parents=True)
        self.bare, self.repo, self.name = self.root / "origin.git", self.root / "repo", "T"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.bare)], check=True)
        subprocess.run(["git", "clone", "-q", str(self.bare), str(self.repo)], check=True,
                       capture_output=True)
        git(self.repo, "remote", "add", GW, str(self.bare))
        self.main = self.commit("a.txt", "a\n", "init")
        git(self.repo, "push", "-q", "origin", "HEAD:refs/heads/main")
        git(self.repo, "fetch", "-q", "--all")
        if hook:
            A.install_hook(self)

    def commit(self, rel: str, text: str, msg: str) -> str:
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", msg)
        return git(self.repo, "rev-parse", "HEAD")

    def put(self, ref: str, start: str, rel: str, text: str) -> str:
        """start 위에 커밋 하나를 얹어 bare 에 직접 세운다(훅을 거치지 않는 준비 단계)."""
        git(self.repo, "checkout", "-q", "--detach", start)
        tip = self.commit(rel, text, f"on {ref}: {rel}")
        self.set(ref, tip)
        return tip

    def set(self, ref: str, tip: str) -> None:
        git(self.bare, "fetch", "-q", str(self.repo), tip)
        git(self.bare, "update-ref", f"refs/heads/{ref}", tip)

    def state(self) -> dict:
        refs = dict(line.split() for line in git(
            self.bare, "for-each-ref", "--format=%(refname:short) %(objectname)",
            "refs/heads").splitlines())
        commits = {ref: git(self.bare, "log", "-1", "--format=%H|%P|%an|%ae|%cn|%ce|%B", sha)
                   for ref, sha in refs.items()}
        paths = [line[len("worktree "):] for line in git(
            self.repo, "worktree", "list", "--porcelain").splitlines() if line.startswith("worktree ")]
        trees = {p: [git(p, "log", "-1", "--format=%H|%P|%an|%ae|%s"), git(p, "status", "--porcelain"),
                     git(p, "rev-parse", "-q", "--verify", "MERGE_HEAD", ok=False)] for p in paths[1:]}
        beside = sorted(p.name for p in self.root.iterdir())
        return {"refs": refs, "commits": commits, "worktrees": trees, "beside": beside}


def record(name: str, world: World, fn) -> object:
    logs: list = []
    value = None
    try:
        value = fn(lambda *a: logs.append([str(x) for x in a]))
        got = {"value": plain(value)}
    except Exception as e:                                           # noqa: BLE001
        got = {"raised": type(e).__name__, "text": str(e)}
    if name in OUT:
        raise SystemExit(f"시나리오 이름 중복: {name}")
    OUT[name] = {**got, "logs": logs, "state": world.state()}
    return value


def moving(module, attr: str, match: str, action):
    """`module.attr` 로 도는 git 중 match 가 든 첫 명령 직전에 action 을 한 번 부른다(그사이 움직임)."""
    real, fired = getattr(module, attr), []

    def wrapped(repo, *args, **kw):
        if not fired and any(match in str(a) for a in args):
            fired.append(1)
            action()
        return real(repo, *args, **kw)
    setattr(module, attr, wrapped)

    def restore():
        setattr(module, attr, real)
        if not fired:
            raise SystemExit(f"움직임 주입이 걸리지 않았다: {module.__name__}.{attr} {match}")
    return restore


# ── 웨이파인더 ──────────────────────────────────────────────────────────────

def wayfinder(base: Path) -> None:
    w = World(base, "wf")
    record("wf 만들기 Root", w, lambda log: WB.ensure_root(w.repo, RID))
    child = record("wf 만들기 자식", w, lambda log: WB.ensure_child(w.repo, RID, 1, 1)).branch
    tip = w.put(child, w.main, "one.txt", "1\n")
    record("wf 만들기 이미 있음", w, lambda log: WB._create(w.repo, child, w.main, "origin"))
    record("wf 만들기 없는 커밋", w, lambda log: WB._create(w.repo, "wayfinder/1008/r1/n9", "0" * 40, "origin"))
    record("wf 만들기 원격 불통", w, lambda log: WB.ensure_root(w.repo, RID, remote="nowhere"))
    record("wf 시험 머지", w, lambda log: WB.trial_merge(w.repo, RID, child, check=lambda t: {"ok": True, "n": 1}))
    record("wf 검사 실패", w, lambda log: WB.merge_into_root(
        w.repo, RID, child, check=lambda t: {"ok": False, "why": "x"}, confirm=True))
    record("wf 머지 반영", w, lambda log: WB.merge_into_root(w.repo, RID, child, confirm=True))
    record("wf 이미 들어 있음", w, lambda log: WB.merge_into_root(w.repo, RID, child, confirm=True))
    clash = w.put("wayfinder/1008/r1/n2", w.main, "one.txt", "다름\n")
    record("wf 충돌", w, lambda log: WB.merge_into_root(w.repo, RID, "wayfinder/1008/r1/n2", confirm=True))
    w.put("wayfinder/1008/r1/n3", w.main, "three.txt", "3\n")
    root_now = w.state()["refs"][WB.root_branch(RID)]

    def move_root(tree):
        w.put(WB.root_branch(RID), root_now, "late.txt", "late\n")
        return {"ok": True}
    record("wf 머지 중 Root 움직임", w, lambda log: WB.merge_into_root(
        w.repo, RID, "wayfinder/1008/r1/n3", check=move_root, confirm=True))
    record("wf 머지 원격 불통", w, lambda log: WB.trial_merge(w.repo, RID, child, remote="nowhere"))
    record("wf main 반영", w, lambda log: WB.promote_to_main(w.repo, RID, confirm=True))
    w.put("wayfinder/1008/etc", w.main, "etc.txt", "e\n")
    record("wf 정리 미리보기", w, lambda log: WB.prune_remote(w.repo, RID))
    restore = moving(WB, "_git", "force-with-lease",
                     lambda: w.put(child, tip, "after.txt", "after\n"))
    record("wf 정리 그사이 움직임", w, lambda log: WB.prune_remote(w.repo, RID, confirm=True))
    restore()
    record("wf 정리 다시", w, lambda log: WB.prune_remote(w.repo, RID, confirm=True))
    record("wf 정리 원격 불통", w, lambda log: WB.prune_remote(w.repo, RID, remote="nowhere", confirm=True))
    assert clash


# ── 골조 분산: 만들기 ───────────────────────────────────────────────────────

def pieces(base: Path) -> None:
    w = World(base, "sub", hook=True)
    skel = w.put(f"task/{W}/base", w.main, "S.h", "// skel\n")
    record("sub 만들기", w, lambda log: SB.create(w, W, "p1", base_commit=skel, logf=log, round_no=1))
    w.put(durable_branch(W, "p1", 1), skel, "p1.cpp", "// p1\n")
    record("sub 이미 있음", w, lambda log: SB.create(w, W, "p1", base_commit=skel, logf=log, round_no=1))
    record("sub 여럿", w, lambda log: SB.create_all(w, W, ["p2", "base", "p3"], base_commit=skel, logf=log))
    record("sub 기준 없음", w, lambda log: SB.create(w, W, "p4", base_commit=""))
    record("sub 없는 커밋", w, lambda log: SB.create(w, W, "p4", base_commit="0" * 40, logf=log))
    record("sub 원격 불통", w, lambda log: SB.create(w, W, "p4", base_commit=skel, remote="nowhere", logf=log))
    fresh = World(base, "sub2", hook=True)
    far = w.put(f"task/{W}/base", skel, "S2.h", "// 2\n")
    git(fresh.bare, "fetch", "-q", str(w.bare), far)
    git(fresh.bare, "update-ref", f"refs/heads/task/{W}/base", far)
    record("sub 기준을 원격에서 가져옴", fresh, lambda log: SB.create(fresh, W, "p1", base_commit=far, logf=log))
    bare = World(base, "sub3")
    sk = bare.put(f"task/{W}/base", bare.main, "S.h", "// skel\n")
    record("sub 가드 없음", bare, lambda log: SB.create(bare, W, "p1", base_commit=sk, logf=log))


# ── 골조 분산: 전진·마감 ────────────────────────────────────────────────────

def task(tid: str, status: str = "verified", marked: bool = False, **more) -> dict:
    fb = f"조각 작업 완료 — {tid}"
    if marked:
        fb += " · needs_revalidation=true " + json.dumps({"needs_revalidation": True, "model": "m",
                                                           "provenance": "local", "fingerprint": "f" * 64})
    return {"task_id": tid, "status": status, "distribution_mode": "push", "round": 1,
            "verdict_feedback": fb, **more}


def rounds(base: Path) -> None:
    def make(name: str, hook: bool = True) -> tuple:
        w = World(base, name, hook=hook)
        skel = w.put(f"task/{W}/base", w.main, "Source/S.h", "// skel\n")
        for tid in ("p1", "p2"):
            w.put(durable_branch(W, tid, 1), skel, f"Source/{tid}.cpp", f"// {tid}\n")
        return w, skel

    work = {"work_id": W, "round": 1, "distribution_mode": "push", "title": "비교"}
    build = lambda tree: {"passed": True, "summary": "ok"}           # noqa: E731
    both = [task("p1"), task("p2")]

    def advance(w, log, tasks=both, **kw):
        return R.advance_work(w.repo, work_id=W, work=work, tasks=tasks, remote=GW, build_fn=build,
                              logf=log, **kw)

    w, skel = make("adv")
    w.put(durable_branch(W, "p3", 1), skel, ".ax/tasks/p3/context.md", "m\n")
    tasks = both + [task("p3"), task("p4", "failed")]
    record("adv 미리보기", w, lambda log: advance(w, log, tasks))
    record("adv 전진과 정리", w, lambda log: advance(w, log, tasks, confirm=True))

    w, skel = make("adv_clash")
    w.put(durable_branch(W, "p2", 1), skel, "Source/p1.cpp", "// 다른 p1\n")
    record("adv 충돌", w, lambda log: advance(w, log, confirm=True))
    w, skel = make("adv_missing")
    record("adv 조각 없음", w, lambda log: advance(w, log, both + [task("nope")], confirm=True))
    w, skel = make("adv_down")
    record("adv 원격 불통", w, lambda log: R.advance_work(
        w.repo, work_id=W, work=work, tasks=both, remote="nowhere", build_fn=build, logf=log))

    w, skel = make("adv_race")
    p1 = w.state()["refs"][durable_branch(W, "p1", 1)]
    restore = moving(R, "_git_rc", "force-with-lease",
                     lambda: w.put(durable_branch(W, "p1", 1), p1, "Source/late.cpp", "// late\n"))
    record("adv 정리 그사이 움직임", w, lambda log: advance(w, log, confirm=True))
    restore()

    w, skel = make("adv_adopt")
    w.put(candidate_branch(W, "p1", 1), skel, "Source/p1.cpp", "// cloud\n")
    record("adv 후보 채택", w, lambda log: advance(w, log, [task("p1", marked=True), task("p2")],
                                              confirm=True, adopt=["p1"]))
    w, skel = make("adv_adopt_clash")
    w.put(candidate_branch(W, "p2", 1), skel, "Source/p1.cpp", "// cloud\n")
    record("adv 후보 충돌", w, lambda log: advance(w, log, [task("p1"), task("p2", marked=True)],
                                              confirm=True, adopt=["p2"]))

    def integrate(name, tasks, prepare=None, **kw):
        w, skel = make(name)
        if prepare:
            prepare(w, skel)
        tree = w.root / "tree"
        git(w.repo, "fetch", "-q", GW)
        git(w.repo, "worktree", "add", "-q", "--detach", str(tree), kw.pop("at", w.main))
        got = record(name, w, lambda log: R.integrate_durables(
            tree, work_id=W, target_branch=f"task/{W}/base", tasks=tasks, merge_label="[T]",
            remote=GW, logf=log, **kw))
        OUT[name]["tree"] = [git(tree, "log", "-6", "--format=%H|%P|%an|%ae|%s"),
                             git(tree, "status", "--porcelain")]
        return got

    integrate("통합 재작업", [task("p1"), task("p2", "failed")], rework=True)
    integrate("통합 재작업 충돌", [task("p1"), task("p2", "failed")], rework=True,
              prepare=lambda w, s: w.put(durable_branch(W, "p2", 1), s, "Source/p1.cpp", "// x\n"))
    integrate("통합 조각 충돌", both,
              prepare=lambda w, s: w.put(durable_branch(W, "p2", 1), s, "Source/p1.cpp", "// x\n"))
    integrate("통합 골조 충돌", both,
              prepare=lambda w, s: w.put(f"task/{W}/base", w.main, "Source/S.h", "// 골조\n") and
              w.put("main", w.main, "Source/S.h", "// main\n"), at="refs/remotes/gitea-write/main")

    calls: list = []

    def api(method, path, body=None):
        calls.append([method, path, plain(body)])
        return {"ok": True}
    w, skel = make("fin", hook=False)
    ready = {**work, "merge_status": "ready_for_review", "target_branch": f"task/{W}/base",
             "redmine_issue_id": 1}
    record("마감 검수", w, lambda log: R.review_work(w.repo, work_id=W, work=ready, tasks=both, logf=log))
    record("마감 미리보기", w, lambda log: R.finalize_work(w.repo, work_id=W, work=ready, tasks=both, api=api,
                                                    logf=log))
    record("마감 확정", w, lambda log: R.finalize_work(w.repo, work_id=W, work=ready, tasks=both, api=api,
                                                  confirm=True, reviewer="t", logf=log))
    OUT["마감 확정"]["api"] = calls


# ── 골조 분산: 종결 work 삭제 ───────────────────────────────────────────────

def terminal(base: Path) -> None:
    w = World(base, "term", hook=True)
    skel = w.put(f"task/{W}/base", w.main, "S.h", "// skel\n")
    ref = durable_branch(W, "p1", 1)
    tip = w.put(ref, skel, "p1.cpp", "// p1\n")
    record("종결 훅 거절", w, lambda log: CL._push_delete(w.repo, GW, ref, tip))
    record("종결 팁 다름", w, lambda log: CL._push_delete(w.repo, GW, ref, skel, allow_work=W))
    record("종결 다른 work 허용", w, lambda log: CL._push_delete(w.repo, GW, ref, tip, allow_work="other1"))
    record("종결 삭제", w, lambda log: CL._push_delete(w.repo, GW, ref, tip, allow_work=W))
    record("종결 이미 없음", w, lambda log: CL._push_delete(w.repo, GW, ref, tip, allow_work=W))
    record("종결 원격 불통", w, lambda log: CL._push_delete(w.repo, "nowhere", ref, tip, allow_work=W))


def main() -> int:
    base, dest = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
    seen: list = []
    WB._log = seen.append
    for fn in (wayfinder, pieces, rounds, terminal):
        fn(base)
    OUT["웨이파인더 로그"] = {"logs": seen}
    OUT["설정"] = {"timeout": C.GIT_TIMEOUT, "remote": SB.WRITE_REMOTE}
    text = json.dumps(OUT, ensure_ascii=False, indent=1, sort_keys=True)
    dest.write_text(text.replace(str(base), "<BASE>"), encoding="utf-8")
    print(f"code={Path(WB.__file__).resolve().parent} scenarios={len(OUT)}")
    return 0


if __name__ == "__main__":
    os.umask(0o022)
    sys.exit(main())
