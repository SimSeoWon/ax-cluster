"""`#1453` K4 — 언리얼 클래스 셋을 티켓으로 만든다. 실제 워커(`.43`)와 실제 Redmine 시험 일감, `.2` 의 언리얼 빌드로 돈다.

아이템 · 인벤토리 · 상점의 .h 와 .cpp 를 0단계 티켓 하나로 만들어 빌드하고 머지한 뒤, 클래스마다 티켓 하나씩 셋으로 나눠
안쪽을 채우고 다시 빌드해 머지한다. 큐와 Git 원격은 임시 폴더에 있고, 빌드는 `.2` 에 NS 를 복제한 폴더에서 한다.
원래 NS 폴더는 읽기만 하고, 복제한 폴더는 끝나면 지운다. 시험 Root 하나와 하위 넷은 다시 돌릴 때 재사용한다.
"""
from __future__ import annotations

import importlib.util
import secrets
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("ax_e2e_1405", HERE.parent / "1405/k4_live.py")
Q = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(Q)

from master import cycle_block as CB                # noqa: E402
from master import layer3_verify                    # noqa: E402
from master import ticket_block as TB               # noqa: E402
from master import tickets as TK                    # noqa: E402
from master.projects import profile                 # noqa: E402
from master.source_text import decode               # noqa: E402
from master.work import cpp_ticket, prefill, prefill_close, register  # noqa: E402

P, L, RIG, redmine, need = Q.P, Q.L, Q.RIG, Q.redmine, Q.need
L.SCRATCH = "ax-e2e-1453"
WORK = P.WORK = Q.WORK = "e2e-1453"
P.FIND = "ax-e2e-1453-root"
TITLE = P.TITLE = "#1453 시험 — 실제 작업이 아니다"
ROOT = P.ROOT = f"`#1453` 언리얼 티켓 시험에 쓰는 일감이다({P.FIND}). 실제 작업이 아니다.\n\n## 문제\n\n클래스 셋을 만든다."
HOST, USER = "192.168.0.2", "janus"
SRC, TREE = r"C:\trunk\NS", r"C:\trunk\ax-e2e-1453"
BAT = r"C:\Program Files\UE_5.8\Engine\Build\BatchFiles\Build.bat"
SUB = "Source/NS/AxProbe"
JOBS = {
    "Item": ("UAxProbeItem", "UObject", "물건 하나. 이름(FName)과 값(int32)을 가진다. Setup(FName, int32) 으로 정하고 돌려주는 값은 없다. "
             "GetPrice() 는 값을 int32 로, GetId() 는 이름을 FName 으로 돌려준다. 둘 다 const 다.", []),
    "Inventory": ("UAxProbeInventory", "UActorComponent", "가진 물건을 센다. 물건 종류의 최대 수 Slots(int32, 처음 값 10)를 가진다. "
                  "AddItem(UAxProbeItem*, int32) 은 자리가 없으면 false, 넣었으면 true 를 돌려준다. CountOf(const UAxProbeItem*) const 는 "
                  "가진 수를 int32 로 돌려준다.", ["Item"]),
    "Shop": ("AAxProbeShop", "AActor", "물건을 판다. Buy(UAxProbeInventory*, UAxProbeItem*) 는 Inventory 의 AddItem 에 하나를 넣어 달라고 "
             "요청하고 그 결과를 bool 로 돌려준다.", ["Inventory"]),
}
FILLS = {
    "Item": "이름과 값을 저장하고 돌려준다.",
    "Inventory": "AddItem 은 이미 가진 이름이면 수를 더한다. 새 이름인데 종류 수가 Slots 에 닿았거나, 물건이 null 이거나, 수가 1 보다 작으면 "
                 "넣지 않고 false 를 돌려준다. CountOf 는 가진 수를 돌려주고 없으면 0 이다. 물건은 GetId() 의 이름으로 구분한다. "
                 "수를 담을 멤버가 없으면 헤더에 더한다.",
    "Shop": "Buy 는 둘 중 하나라도 null 이면 false 를 돌려준다. 아니면 AddItem 에 물건과 1 을 넘긴 결과를 돌려준다.",
}


def files(name: str) -> list[str]:
    return [f"{SUB}/AxProbe{name}.{ext}" for ext in ("h", "cpp")]


def zeros() -> list[dict]:
    return [RIG.spec(name, target_files=files(name), classes=[cls], depends_on=deps,
                     contracts="실패는 돌려주는 값으로 알린다. 저장과 네트워크는 하지 않는다. 모듈 이름은 NS 다(NS_API).",
                     items=[{"id": "A1", "type": TB.NEW, "kind": "클래스", "files": files(name),
                             "target": f"class {cls} : public {base}", "todo": todo}])
            for name, (cls, base, todo, deps) in JOBS.items()]


def fills(*names) -> list[dict]:
    return [RIG.spec(name, target_files=files(name), classes=[JOBS[name][0]], separate=[n for n in names if n != name],
                     contracts="실패는 돌려주는 값으로 알린다. 저장과 네트워크는 하지 않는다.",
                     items=[{"id": "A1", "type": TB.CHANGE, "kind": "클래스", "files": files(name),
                             "target": f"class {JOBS[name][0]}", "todo": FILLS[name]}]) for name in names]


def seeded(tmp: Path):
    """C++ 을 쓰는 임시 프로젝트."""
    rig = RIG.Rig(tmp, work_id=WORK)
    (rig.repo / SUB).mkdir(parents=True)
    (rig.repo / f"{SUB}/AxProbe.h").write_text("#pragma once\n\n// 시험에 쓰는 폴더다\n", encoding="utf-8")
    rig.main = rig.commit("시작 코드")
    RIG.git(rig.repo, "push", "-q", "origin", "HEAD:refs/heads/main")
    config = tmp / RIG.PROJECT / "config.yaml"
    text = config.read_text(encoding="utf-8").replace("roots: [pkg]\n  exts: [.py]", "roots: [Source]\n  exts: [.h, .cpp]")
    config.write_text(text, encoding="utf-8")
    return rig


def ssh(cmd: str) -> tuple[int, str]:
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", f"{USER}@{HOST}", cmd], capture_output=True, timeout=600)
    return r.returncode, decode(r.stdout + r.stderr).text


def there() -> bool:
    return "EXISTS" in ssh(f'if exist "{TREE}" (echo EXISTS) else (echo NONE)')[1]


def source_state() -> str:
    return ssh(f"git -C {SRC} status --porcelain & git -C {SRC} rev-parse HEAD")[1]


@contextmanager
def unreal():
    """`.2` 에 NS 를 복제하고, 합친 폴더를 거기서 빌드하는 함수를 준다. 끝나면 지운다."""
    need(not there(), f"{TREE} 가 이미 있다")
    was = source_state()

    def build(tree) -> dict:
        ssh(f'if exist "{TREE}\\Source\\NS\\AxProbe" rmdir /s /q "{TREE}\\Source\\NS\\AxProbe"')
        ssh(f'mkdir "{TREE}\\Source\\NS\\AxProbe"')
        subprocess.run(["scp", "-q", "-o", "BatchMode=yes", *map(str, sorted((Path(tree) / SUB).iterdir())),
                        f"{USER}@{HOST}:{TREE.replace(chr(92), '/')}/{SUB}/"], check=True)
        start = time.time()
        r = layer3_verify.run_build_on_workshop(HOST, USER, BAT, "NSEditor", TREE + r"\NS.uproject", timeout=3000)
        errors = [x.strip() for x in r.raw_tail.splitlines() if "error" in x.lower()]
        said = f"언리얼 빌드 {'통과' if r.passed else '실패'} · {time.time() - start:.0f}초"
        print(said, *([] if r.passed else errors[:12]), sep="\n", flush=True)
        return {"passed": r.passed, "summary": said if r.passed else " / ".join(errors)[:300] or r.summary()}

    try:
        rc, said = ssh(f'set "GIT_LFS_SKIP_SMUDGE=1" && git clone -q --shared {SRC} {TREE}')
        need(rc == 0, f"복제 — {said[-300:]}")
        yield build
    finally:
        ssh(f'rmdir /s /q "{TREE}"')
        need(not there(), f"{TREE} 를 지우지 못했다")
        need(source_state() == was, "원래 NS 폴더가 바뀌었다")


def main() -> int:
    RIG.TOKEN = secrets.token_hex(32)
    parent = P.root()
    args = {"title": TITLE, "original_request": "#1453 언리얼 티켓 시험이다. 실제 작업이 아니다.", "redmine": redmine,
            "prefill": True, "parent_issue": parent}
    kept = profile.load

    def load(project):
        return {"kind": "unreal"} if project == RIG.PROJECT else kept(project)

    with tempfile.TemporaryDirectory(prefix="ax-1453-") as td, unreal() as build, seeded(Path(td)).running() as rig, \
            patch("master.auth.load_token", lambda: RIG.TOKEN), L.served(rig) as ports, L.worker(*ports) as facts:
        real = patch.object
        with patch.object(L.patch, "object", lambda target, name, *a, **kw: real(target, name, load)
                          if target is profile and name == "load" else real(target, name, *a, **kw)):
            draft = rig.register(zeros(), **args).draft
            need([t["names"] for t in draft.tickets] == [list(JOBS)], f"초안 — {draft}")
            need(rig.register(zeros(), draft=draft.id, **args).ok, "0단계 등록")
            Q.refresh(rig, 1, rig.main)
            Q.run(rig, facts, 1)
            repo = rig.paths().repo
            ready = prefill_close.load(repo, WORK, api=rig.api, rm=redmine)
            passed, said = prefill_close.trial(repo, ready, build_fn=build, api=rig.api)
            need(passed, f"0단계 합친 빌드 — {said}\n{ready.text()}")
            zero = Q.close(rig, lambda _tree: {"passed": True, "summary": "바로 앞에서 빌드했다"}, "시험 — 선언이 맞다")

            def improve(given, draft=""):
                return register.improve_work(
                    WORK, [register.TaskSpec(**s) for s in given], round=2, paths=rig.paths(), queue_url=RIG.QUEUE,
                    poster=rig.post, patch=rig.patch_, getter=lambda url: rig._call("GET", url.removeprefix(RIG.QUEUE)),
                    redmine=redmine, draft=draft)

            less, draft = improve(fills("Item", "Inventory")).draft, improve(fills(*JOBS)).draft
            need(any("AAxProbeShop::Buy" in d for d in less.left) and not any("::Buy" in d for d in draft.left),
                 f"빠진 함수 — {less.left} · {draft.left}")
            need([t["names"] for t in draft.tickets] == [[n] for n in JOBS], f"초안 — {draft.tickets}")
            need(improve(fills(*JOBS), draft.id).ok, "사이클 2 등록")
            Q.refresh(rig, 2, zero["end_rev"])
            tasks = Q.run(rig, facts, 2)
            got = Q.close(rig, build, "시험 — 결과가 맞다")
        body = {f: RIG.git(rig.bare, "show", f"{got['end_rev']}:{f}") + "\n" for n in JOBS for f in files(n)}
        attempts, untouched = [t["attempt_count"] for t in tasks], rig.heads()["main"] == rig.main
    cycles = CB.read(redmine.get_issue(parent)["description"]).cycles
    kids = {w.issue: redmine.get_issue(w.issue) for c in cycles for w in c.works}
    said = redmine.update_issue(parent, status_name="완료", done_ratio=100)
    need(not said.startswith("[주의]"), said)
    names = {u.name for t in body.values() for u in cpp_ticket.read(t).units if u.body is not None}
    good = {
        "0단계 머지": (cycles[0].phase, cycles[0].state, cycles[0].end_rev) == (TB.PREFILL, CB.DONE, zero["end_rev"]),
        "사이클 2 머지": (len(cycles), cycles[-1].state, cycles[-1].end_rev) == (2, CB.DONE, got["end_rev"]),
        "하위 셋": len(cycles[-1].works) == 3,
        "빈 함수 없음": not [d for d in prefill.empty(body) if "return {}" in body[d.file]]
        and {"UAxProbeItem::GetPrice", "UAxProbeInventory::AddItem", "AAxProbeShop::Buy"} <= names,
        "main 그대로": untouched,
        "모두 닫힘": all(k["status"] == TK.CLOSED for k in [*kids.values(), redmine.get_issue(parent)]),
    }
    print(f"Root #{parent} · 하위 {', '.join(f'#{i}' for i in kids)} · 사이클 2 시도 {attempts}")
    print(" · ".join(f"{name} {'예' if ok else '아니오'}" for name, ok in good.items()))
    print("두 사이클 머지하고 빌드 통과" if all(good.values()) else "끝내지 못했다")
    return 0 if all(good.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
