"""`#1381` K3 — 작업 항목이 없는 등록과 파견이 기준선 커밋과 같은가.

    k3_compare.py                 기준선 cef8049 ↔ 이 저장소
    k3_compare.py --new <트리>     기준선 ↔ 지정한 트리(도구가 차이를 잡는지 볼 때)

임시 큐에서 같은 시나리오를 돌려 큐 요청 · 저장된 작업과 조각 · 큐가 만든 일감 · 파견 인자 · 응답을 대조한다.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
BASELINE = "cef8049392cd4bcfe641d0a2a9e7ca7953fe54ae"
MIN_SCENARIOS = 12
EXTRA = None                    # 뒤 일감이 시나리오를 더하는 자리 — `EXTRA(run)`
ENTRY = __file__                # 두 트리에서 다시 부를 스크립트


def load(tree: Path):
    """master 는 tree 의 것을, 검사 틀은 이 저장소의 것을 쓴다."""
    sys.path.insert(0, str(tree))
    from master.work import register
    if Path(register.__file__).resolve().parents[2] != tree.resolve():
        raise SystemExit(f"다른 트리의 코드다 — {register.__file__}")
    spec = importlib.util.spec_from_file_location("rig_1381", REPO / "tests/e2e/1381/rig.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def scenarios(tree: Path) -> dict:
    R = load(tree)
    out: dict = {}

    def run(name: str, body, **kw) -> None:
        with tempfile.TemporaryDirectory(prefix="ax-1381-") as td, R.Rig(Path(td), **kw).running() as rig:
            try:
                got = body(rig)
            except Exception as e:                       # noqa: BLE001 — 예외도 결과다
                got = f"{type(e).__name__}: {e}"
            seen = {"결과": got, "요청": rig.calls, "작업": rig.idx.works, "조각": rig.tasks(), "일감": rig.posted,
                    "파견": rig.ran}
            text = json.dumps(seen, ensure_ascii=False, default=str)
            for real, name_ in ((td, "<임시>"), (rig.main, "<main>")):
                text = text.replace(real, name_)
            text = re.sub(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[^\"]*", "<시각>", text)
            out[name] = json.loads(re.sub(r"base [0-9a-f]{8}", "base <골조>", text))

    two = [R.spec("a"), R.spec("b", depends_on=["a"], priority=3)]

    def registered(rig, specs=two, **kw):
        got = rig.register(specs, **kw)
        return got.work_id, [t.error for t in got.tasks], got.base_branch, got.round

    def dispatched(rig):
        wid = registered(rig)[0]
        before = rig.dispatch(wid)
        rig.push_base(wid)
        return before, rig.dispatch(wid)

    def finish(rig, wid):
        for t in rig.idx.tasks.values():
            t["status"] = "verified"
        rig.idx.works[wid]["merge_status"] = "ready_for_review"

    def improved(rig):
        wid = registered(rig)[0]
        rig.push_base(wid)
        finish(rig, wid)
        got = rig.route({"work_id": wid, "round": 2, "specs": [R.spec("c")]}, improve=True)
        return got, rig.dispatch(wid)

    def early(rig):
        wid = registered(rig)[0]
        return rig.route({"work_id": wid, "round": 2, "specs": [R.spec("c")]}, improve=True)

    run("등록", registered)
    run("등록 — 브랜치 지정", lambda r: registered(r, target_branch="task/x/base", worker_mode="codex", fixed_version="M"))
    run("등록 — 뒤 조각을 가리킴", lambda r: registered(r, [R.spec("a", depends_on=["b"]), R.spec("b")]))
    run("등록 — stem 중복", lambda r: registered(r, [R.spec("a"), R.spec("a")]))
    run("등록 — 같은 파일 두 조각", lambda r: registered(r, [R.spec("a"), R.spec("b", target_files=["pkg/a.py"])]))
    run("등록 — 조각 없음", lambda r: registered(r, []))
    run("등록 — 대상 없음", lambda r: registered(r, [{"stem": "a"}]))
    run("등록 — 골조 필수", lambda r: registered(r, require_base=True))
    run("등록 — 두 번", lambda r: (registered(r), registered(r)))
    run("요청자가 마스터 아님", registered, requester="")
    run("통로 — 등록", lambda r: r.route({"title": "통로 작업", "specs": two}))
    run("통로 — 모르는 칸", lambda r: r.route({"title": "t", "specs": [R.spec("a", summary="x")]})["error"])
    run("통로 — 형 오류", lambda r: r.route({"title": "t", "specs": [R.spec("a", contracts=["x"])]}))
    run("파견 — 골조 전과 뒤", dispatched)
    run("다음 라운드", improved)
    run("다음 라운드 — 아직 도는 중", early)
    if EXTRA:
        EXTRA(run)
    return out


def run(tree: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "AX_"))}
    env.update(PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run([sys.executable, ENTRY, "--dump", str(tree)], env=env, capture_output=True, text=True,
                       timeout=300)
    if p.returncode:
        raise SystemExit(f"시나리오 실행 실패 ({tree})\n{p.stderr[-3000:]}")
    return json.loads(p.stdout.splitlines()[-1])


def differences(a, b, at: str = "") -> list[str]:
    if isinstance(a, dict) and isinstance(b, dict):
        return [d for k in sorted(set(a) | set(b))
                for d in differences(a.get(k, "<없음>"), b.get(k, "<없음>"), f"{at}/{k}")]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in differences(x, y, f"{at}/{i}")]
    return [] if a == b else [f"{at}\n    옛: {str(a)[:400]}\n    새: {str(b)[:400]}"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--new", type=Path, default=REPO)
    ap.add_argument("--dump", type=Path)
    a = ap.parse_args()
    if a.dump:
        print(json.dumps(scenarios(a.dump), ensure_ascii=False, default=str))
        return 0
    with tempfile.TemporaryDirectory(prefix="ax-1381-base-") as td:
        tar = subprocess.run(["git", "-C", str(REPO), "archive", BASELINE, "master", "client"], check=True,
                             capture_output=True).stdout
        subprocess.run(["tar", "-x", "-C", td], input=tar, check=True)
        old = run(Path(td))
    new = run(a.new.resolve())
    if len(old) < MIN_SCENARIOS:
        print(f"시나리오가 {len(old)}개뿐이다 (최소 {MIN_SCENARIOS})")
        return 1
    found = differences(old, new)
    for line in found:
        print("차이", line)
    print(f"시나리오 {len(old)}개 · 차이 {len(found)}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
