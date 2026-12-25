"""`#1510` K3 — 실제 윈도우 PC 에서 남길 것을 남기는지 본다.

`.33` 의 임시 저장소에서 배달될 코드로 폴더 전환 명령과 보호 훅을 부르고, `.2` 의 임시 저장소를 마스터의 정리 코드로 SSH 를
걸어 정리한다. 훅의 마스터 주소는 닿지 않는 곳이다. 두 PC 의 원래 NS 폴더는 읽기만 하고 Redmine 은 쓰지 않는다. 폴더
전환 명령은 켜져 있는 에디터를 실제로 조회한다.

    python tests/e2e/1510/k3_windows.py          전부
    python tests/e2e/1510/k3_windows.py ready    연결과 임시 폴더 만들기 · 지우기만
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from master.client import bundle                    # noqa: E402
from master.source_text import decode               # noqa: E402
from master.work import worker_clean                # noqa: E402

SSH = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8"]
WORK = "e2e-1510"
# (주소, 계정, 임시 폴더, 원래 NS 폴더)
ASKER = ("192.168.0.33", "user", r"C:\Users\USER\ax-e2e-1510", r"C:\Users\USER\Documents\NS")
WORKER = ("192.168.0.2", "janus", r"C:\Users\janus\ax-e2e-1510", r"C:\trunk\NS")


def need(ok: bool, what: str) -> None:
    if not ok:
        raise SystemExit(f"실패 — {what}")


def on(pc, cmd: str, *, timeout: int = 300) -> str:
    """그 PC 에서 명령을 부른다."""
    r = subprocess.run([*SSH, f"{pc[1]}@{pc[0]}", cmd], capture_output=True, timeout=timeout)
    said = decode(r.stdout).text.strip()
    need(r.returncode == 0, f"{pc[0]} — {(said + decode(r.stderr).text)[-600:]}")
    return said


def drop(pc) -> None:
    on(pc, f'if exist "{pc[2]}" rmdir /s /q "{pc[2]}"')
    need(on(pc, f'if exist "{pc[2]}" (echo YES) else (echo NO)') == "NO", f"{pc[0]} 의 {pc[2]} 를 지우지 못했다")


def original(pc) -> str:
    """바뀌면 안 되는 원래 폴더의 상태."""
    return on(pc, " && ".join(f'git -C "{pc[3]}" {c}' for c in ("status --porcelain", "rev-parse HEAD", "branch -a", "worktree list")))


def delivered(top: Path, python: str) -> None:
    """요청자가 받을 코드와 훅을 놓는다. 마스터 주소는 닿지 않는 곳이다."""
    lib = top / ".ax/lib/axmaster"
    for d in bundle.payload_dirs("requester"):
        (lib / d).mkdir(parents=True, exist_ok=True)
        (lib / d / "__init__.py").write_text(bundle.PAYLOAD_INIT, encoding="utf-8")
    for dest, src in bundle.payload_pairs("requester"):
        (lib / dest).write_text(bundle.payload_text(src), encoding="utf-8")
    (top / ".ax/config.json").write_text(json.dumps({
        "project": "NS", "kind": "unreal", "backends": {"python": python},
        "master": {"host": "127.0.0.1", "services": {"task_queue": 9}}}), encoding="utf-8")
    (top / ".ax/token").write_text("t" * 40, encoding="utf-8")
    for rel, src in bundle.workshop_files("requester"):
        if rel.startswith(".claude/hooks/"):
            (top / rel).parent.mkdir(parents=True, exist_ok=True)
            (top / rel).write_bytes(Path(src).read_bytes())


@contextmanager
def box(pc):
    """그 PC 의 임시 폴더 → 시험 코드를 부르는 함수. 끝나면 지운다."""
    python = json.loads(on(pc, f'type "{pc[3]}\\.ax\\config.json"'))["backends"]["python"]
    drop(pc)
    try:
        with tempfile.TemporaryDirectory(prefix="ax-1510-") as td:
            top = Path(td) / "ax-e2e-1510"
            top.mkdir()
            (top / "probe.py").write_bytes((HERE / "probe.py").read_bytes())
            if pc is ASKER:
                delivered(top, python)
            home = pc[2].rpartition("\\")[0].replace("\\", "/")
            r = subprocess.run(["scp", "-q", "-r", *SSH[1:], str(top), f"{pc[1]}@{pc[0]}:{home}/"], capture_output=True, timeout=300)
            need(r.returncode == 0, f"{pc[0]} 로 복사 — {decode(r.stderr).text[-300:]}")
        yield lambda what: json.loads(on(pc, f'"{python}" -B "{pc[2]}\\probe.py" {what}').splitlines()[-1])
    finally:
        drop(pc)


def sweep(tips: dict, facts, *, runner=None) -> tuple[dict, worker_clean.Result]:
    """마스터의 정리 코드로 정리한다 → (판정할 것, 결과)."""
    lost, mine = f"task/{WORK}/r1/lost", f"task/{WORK}/mine"
    record = "\n".join(["원격 브랜치 3개를 지웠다", f"사용자(적용과 함께 승인): {tips[mine]} 은 내가 볼게. 적용하자",
                        f"메인 브랜치에 없는 커밋 1개는 마스터에 보관했다: {lost} {tips[lost]}"])
    got = worker_clean.clean(facts, WORK, worker_clean.kept_in(record), runner=runner)
    print(got.line(), got.error)
    kept = " ".join(got.kept)
    return {
        "정리를 끝냄": not got.error and got.deleted == 2,
        "다른 폴더가 쓰는 브랜치를 남김": f"task/{WORK}/r1/used(다른 작업 폴더" in kept,
        "승인한 말의 커밋을 남김": f"{mine}(메인 브랜치에도" in kept,
        "이름이 다른 커밋을 남김": f"task/{WORK}/other(메인 브랜치에도" in kept,
    }, got


def main(argv) -> int:
    before = [original(pc) for pc in (ASKER, WORKER)]
    if argv == ["ready"]:
        for pc in (ASKER, WORKER):
            with box(pc):
                print(pc[0], on(pc, f'git --version && dir /b /a "{pc[2]}"').split())
        need([original(pc) for pc in (ASKER, WORKER)] == before, "원래 NS 폴더가 바뀌었다")
        print("준비됐다")
        return 0
    with box(ASKER) as run:
        good = run("folder")
        for row in good.pop("said"):
            print(row)
    with box(WORKER) as run:
        tips = run("worker")["tips"]
        tree = WORKER[2] + r"\NS"
        facts = bundle.HostFacts(host=WORKER[0], user=WORKER[1], path=tree, driven="ssh", os="windows")
        more, _got = sweep(tips, facts)
        good.update(more)
        left = set(on(WORKER, f'git -C "{tree}" for-each-ref "--format=%(refname:short)" refs/heads/task').split())
        good["워커에 남길 브랜치만 남음"] = left == {f"task/{WORK}/{n}" for n in ("r1/used", "mine", "other")}
        good["워커의 다른 폴더는 그대로임"] = not on(WORKER, f'git -C "{WORKER[2]}\\side" status --porcelain')
    good["원래 NS 폴더는 그대로임"] = [original(pc) for pc in (ASKER, WORKER)] == before
    for name, ok in good.items():
        print(f"{'통과' if ok else '실패'} — {name}")
    need(all(good.values()), "남길 것을 남기지 못했다")
    print("남길 것을 모두 남겼다")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
