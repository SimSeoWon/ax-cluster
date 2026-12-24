"""`#1467` K2 — 마스터에서 부르는 여섯 명령은 고치기 전 코드와 지금 코드의 결과가 같다.

확인 · 버리기 · 머지 · 되돌리기 · 메인 브랜치 적용 · 정리를 두 코드로 똑같이 돌린다. 명령의 말과 원격 브랜치,
일감 본문과 노트, 큐의 기록을 단계마다 떠서 견준다. 임시 큐와 임시 Git 원격, 메모리 Redmine 으로 돈다.
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
START = "c632cfda35a901a2ee14d450639c6df1e9bd86cb"       # 일감을 시작한 리비전
LEAST = 40                  # 이보다 적게 떴으면 시험이 제대로 돌지 않은 것이다

PROBE = r'''
import contextlib, io, json, os, re, sys
from unittest.mock import patch
root, out = sys.argv[1:3]
when = "2026-12-24T00:00:00+0900"
os.environ.update(GIT_AUTHOR_DATE=when, GIT_COMMITTER_DATE=when)
sys.path[:0] = [root, root + "/master"]
import test_work_tickets as T
import test_main_apply as MA
from master.work import branch_clean as BC, cycle_revert as CR, main_apply as M
from master.work import prefill_close as PC, review
assert PC.__file__.startswith(root), PC.__file__

shots = []

def clean(text, rig):
    text = text.replace(str(rig.tmp), "<tmp>")
    text = re.sub(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d(:\d\d)?(\.\d+)?([+-]\d\d:?\d\d|Z)?", "<때>", text)
    return re.sub(r"\d+(\.\d+)?(초|s)\b", "<초>", text)

def shot(name, rig, rm, said):
    state = {"said": said, "heads": rig.heads(), "issues": rm.issues, "notes": rm.said, "queue": rig.notes,
             "tasks": rig.tasks(), "works": dict(rig.idx.works), "trees": T.RIG.git(rig.paths().repo, "worktree", "list")}
    shots.append([name, clean(json.dumps(state, ensure_ascii=False, sort_keys=True, default=str), rig)])

def plain(got):
    return {k: v for k, v in got.items()} if isinstance(got, dict) else str(got)

def command(rig, *args, module=PC, repo=None):
    said = io.StringIO()
    with patch.object(review, "_default_api", rig.api), contextlib.redirect_stdout(said):
        rc = module.main([*args, "--repo", str(repo or rig.paths().repo)])
    return [rc, said.getvalue()]

def refused(call):
    try:
        return "거절하지 않았다 " + str(call())
    except PC.CloseError as e:
        return str(e)

failing = lambda _tree: {"passed": False, "summary": "깨짐"}

with T.running() as (rig, rm), patch.object(PC, "_build_fn", lambda repo, r: T.passing):
    c = T.Closer(rig, rm, T.worked(rig, rm, a="def a(x):\n    return 1\n\n\ndef more():\n    return 2\n"))
    seen, lost = c.load().seen, c.load().pieces[1].issue
    shot("확인", rig, rm, command(rig, "show", c.wid))
    shot("확인 — 검사 실패", rig, rm, c.trial(failing))
    shot("버리기 — 본 것과 다름", rig, rm, command(rig, "drop", c.wid, "--ticket", str(lost), "--seen", "x", "--reason", "까닭", "--opinion", "버리자"))
    shot("버리기 — 없는 티켓", rig, rm, plain(c.drop(999)))
    shot("버리기 — 이유 없음", rig, rm, plain(c.drop(lost, reason=" ")))
    shot("버리기 — 의견 없음", rig, rm, plain(c.drop(lost, opinion=" ")))
    shot("버리기", rig, rm, command(rig, "drop", c.wid, "--ticket", str(lost), "--seen", seen, "--reason", "까닭 " * 90, "--opinion", "버리자"))
    shot("버린 뒤 확인", rig, rm, command(rig, "show", c.wid))
    shot("머지 — 검사 실패", rig, rm, plain(c.merge(build_fn=failing)))
    shot("머지 — 의견 없음", rig, rm, plain(c.merge(opinion="")))
    rm.broken = True
    shot("머지 — 일감에 못 씀", rig, rm, plain(c.merge(seen=c.load().seen)))
    rm.broken = False
    shot("머지", rig, rm, command(rig, "merge", c.wid, "--seen", c.load().seen, "--opinion", "좋다"))
    shot("다시 머지", rig, rm, plain(c.merge()))
    shot("적용 전 정리", rig, rm, T.not_yet(c))
    T.cycle(rig, rm, c.wid, 2, "return 2")
    shot("둘째 사이클 머지", rig, rm, plain(c.merge()))
    shot("되돌릴 것", rig, rm, c.look(1).text())
    shot("되돌릴 것 — 명령", rig, rm, command(rig, "show", c.wid, "--to", "1", module=CR))
    shot("되돌리기 — 이유 없음", rig, rm, command(rig, "apply", c.wid, "--to", "1", "--seen", c.look(1).seen, "--reason", " ", "--opinion", "가자", module=CR))
    shot("되돌리기 — 본 것과 다름", rig, rm, plain(c.undo(1, seen="x")))
    shot("되돌리기", rig, rm, command(rig, "apply", c.wid, "--to", "1", "--seen", c.look(1).seen, "--reason", "까닭", "--opinion", "가자", module=CR))
    shot("없는 사이클로 되돌리기", rig, rm, c.refusal(9))
    done = T.applied(c)
    shot("옛 적용", rig, rm, [done.ok, done.deleted_branches])
    shot("정리할 것", rig, rm, command(rig, "show", c.wid, module=BC))
    shot("정리 — 본 것과 다름", rig, rm, command(rig, "apply", c.wid, "--seen", "x", "--opinion", "지우자", module=BC))
    shot("정리 — 의견 없음", rig, rm, plain(T.cleaning(c, opinion=" ")))
    shot("정리", rig, rm, command(rig, "apply", c.wid, "--seen", T.sweepable(c).seen, "--opinion", "지우자", module=BC))
    shot("두 번 정리", rig, rm, T.not_yet(c))

with T.running() as (rig, rm):
    c = T.Closer(rig, rm, T.worked(rig, rm, c=None))
    shot("실패한 티켓 확인", rig, rm, c.load().text())
    shot("실패한 티켓 머지", rig, rm, plain(c.merge()))
    shot("모두 버리기", rig, rm, plain(c.drop(*[p.issue for p in c.load().pieces])))
    shot("버린 뒤", rig, rm, refused(c.load))

with T.running() as (rig, rm):
    wid = rig.register([T.RIG.spec("a")]).work_id
    shot("티켓 없는 작업", rig, rm, refused(T.Closer(rig, rm, wid).load))

with T.running() as (rig, rm):
    wid = T.built(rig, rm)
    shot("0단계 머지", rig, rm, refused(T.Closer(rig, rm, wid).load))

with MA.ready() as a:
    got = a.show()
    shot("메인 브랜치 적용 — 보기", a.rig, a.rm, got["text"])
    shot("메인 브랜치 적용 — 본 것과 다름", a.rig, a.rm, plain(a.apply("x")))
    shot("메인 브랜치 적용", a.rig, a.rm, plain(a.apply(got["seen"])))
    shot("두 번 적용", a.rig, a.rm, plain(a.apply(got["seen"])))
    shot("적용한 것 보기", a.rig, a.rm, a.show()["text"])
    shot("적용 뒤 정리", a.rig, a.rm, plain(T.cleaning(a)))

with MA.ready() as a:
    shot("메인 브랜치 적용 — 검사 실패", a.rig, a.rm, a.show(ok=False)["text"])
    with patch.object(M.case_run, "from_body", lambda body: ([], "스펙 영역이 없다")):
        shot("메인 브랜치 적용 — 실물 시험 없음", a.rig, a.rm, a.refused())
    with patch.object(M, "_twin", lambda project: a.root):
        shot("메인 브랜치 적용 — 명령의 거절", a.rig, a.rm, command(a.rig, "apply", a.wid, "--seen", "x", "--opinion", "넣자", module=M, repo=a.op))
    (a.op / "junk.txt").write_text("x", encoding="utf-8")
    shot("메인 브랜치 적용 — 깨끗하지 않음", a.rig, a.rm, a.refused())

json.dump(shots, open(out, "w", encoding="utf-8"), ensure_ascii=False)
'''


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="ax-1467-k2-") as td:
        tmp = Path(td)
        data = subprocess.run(["git", "-C", str(REPO), "archive", START], check=True, capture_output=True).stdout
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            tar.extractall(tmp / "old", filter="data")
        (tmp / "probe.py").write_text(PROBE, encoding="utf-8")
        logs = [(tmp / f"{name}.log").open("w+", encoding="utf-8") for name in ("old", "new")]
        jobs = [subprocess.Popen([sys.executable, "-B", str(tmp / "probe.py"), str(root), str(tmp / f"{name}.json")],
                                 cwd=td, stdout=log, stderr=subprocess.STDOUT)
                for (name, root), log in zip((("old", tmp / "old"), ("new", REPO)), logs)]
        for job, log in zip(jobs, logs):
            if job.wait():
                log.seek(0)
                print(log.read()[-3000:])
        if any(job.returncode for job in jobs):
            return 1
        old, new = (json.loads((tmp / f"{name}.json").read_text(encoding="utf-8")) for name in ("old", "new"))
    off = [a[0] for a, b in zip(old, new) if a != b]
    if "-v" in sys.argv:
        for a, b in zip(old, new):
            if a != b:
                at = next((i for i, (p, q) in enumerate(zip(a[1], b[1])) if p != q), min(len(a[1]), len(b[1])))
                print(f"[{a[0]}]\n전 {a[1][max(0, at - 200):at + 200]}\n뒤 {b[1][max(0, at - 200):at + 200]}\n")
    print(f"단계 {len(old)}개 · 차이 {len(off)}" + (f" — {', '.join(off)}" if off else ""))
    return 1 if off or len(old) != len(new) or len(old) < LEAST else 0


if __name__ == "__main__":
    sys.exit(main())
