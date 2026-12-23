"""`#1376` K3 — 웨이파인더 선점의 정상·실패 결과가 기준선 커밋과 같은가.

    k3_compare.py                 기준선 02a3f8f ↔ 이 저장소
    k3_compare.py --new <트리>     기준선 ↔ 지정한 트리(도구가 차이를 잡는지 볼 때)

메모리 Redmine 에서 같은 시나리오를 돌려 응답·로그·쓰기·일감·관계를 대조한다. 읽기 호출은 비교하지 않는다.
끊긴 선점을 **다시 부르는** 경우는 일부러 달라지므로 여기 넣지 않는다(k4_retry.py).
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
BASELINE = "02a3f8f96783a4d339919d14d122478d742a98b8"
MIN_SCENARIOS = 20


def load(tree: Path):
    """웨이파인더는 tree 의 것을, 메모리 Redmine 은 이 저장소의 것을 쓴다."""
    sys.path.insert(0, str(tree))
    from master import wayfinder
    if Path(wayfinder.__file__).resolve().parents[1] != tree.resolve():
        raise SystemExit(f"다른 트리의 코드다 — {wayfinder.__file__}")
    spec = importlib.util.spec_from_file_location("fake_wayfinder", REPO / "master/test_wayfinder.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.WF is wayfinder
    return wayfinder, mod


def scenarios(tree: Path) -> dict:
    WF, T = load(tree)
    out: dict = {}

    def mapped(specs=T.SPECS, **kw):
        rm = T._fresh()
        T._build(rm, "HUD 를 붙인다", specs, fog=["저장 형식"], **kw)
        return rm

    def act(rm, fn):
        lines: list = []
        try:
            got = fn(lines.append)
        except Exception as e:                       # noqa: BLE001 — 예외도 결과다
            got = f"{type(e).__name__}: {e}"
        return {"결과": got, "로그": lines, "쓰기": rm.writes(), "일감": rm.issues, "관계": rm.relations}

    def claim(name, rm, node="P1", owner="codex", **kw):
        out[name] = act(rm, lambda logf: WF.claim(T.ROOT, node, owner, rm=rm, logf=logf, **kw))
        return out[name]["결과"]

    def finish(rm, nid):
        rm.issues[nid]["status"] = "완료"
        WF.on_node_closed(nid, rm=rm, logf=lambda _: None)
        T._judge_none(rm)

    rm = mapped()
    pre = claim("첫 노드", rm)["id"]
    claim("이미 작업중", rm, pre)
    claim("Frontier 아님", rm, "P2")
    finish(rm, pre)
    hud = claim("선행 하나", rm, "P2")["id"]
    inv = claim("형제 노드", rm, "P3")["id"]
    finish(rm, hud)
    finish(rm, inv)
    claim("선행 둘", rm, "P4")
    out["대조"] = act(rm, lambda logf: WF.check(T.ROOT, rm=rm, logf=logf))

    rm = mapped()
    nid = claim("분산 준비", rm, owner="", prepare_only=True)["id"]
    claim("준비한 노드 다시 준비", rm, nid, "", prepare_only=True)
    claim("준비한 노드 선점", rm, nid)

    based = [{"key": "w", "title": "바로 착수", "type": "작업", "parent": "Root", "deps": [], "summary": s,
              "basis": T.BASIS} for s in ("요약", "")]
    claim("근거 있음", mapped(based[:1]))
    claim("근거만 있음", mapped(based[1:]))
    claim("프로젝트 지정", mapped(), project="modularstage")
    claim("담당 없음", mapped(), owner="")
    claim("없는 노드", mapped(), "P9")

    for name, fail in (("생성 실패", "create_issue"), ("Root 쓰기 실패", "update_issue")):
        rm = mapped()
        rm.fail[fail] = rm.counts.get(fail, 0) + 1
        claim(name, rm)
    rm = mapped()
    finish(rm, WF.claim(T.ROOT, "P1", "codex", rm=rm, logf=lambda _: None)["id"])
    rm.fail["create_relation"] = 1
    claim("관계 실패", rm, "P2")

    for name, change in (("응답이 dict 가 아님", lambda got: None), ("응답에 id 없음", lambda got: {}),
                         ("id 가 숫자 아님", lambda got: {"id": "x"}), ("id 가 숫자 글", lambda got: {"id": str(got["id"])}),
                         ("부모 생략", lambda got: {**got, "skipped": ["부모 이슈 번호가 아니다", "버전 없음"]}),
                         ("버전 생략", lambda got: {**got, "skipped": ["버전 없음"]})):
        rm = mapped()
        real = rm.create_issue
        rm.create_issue = lambda *a, _r=real, _c=change, **kw: _c(_r(*a, **kw))
        claim(name, rm)
    return out


def run(tree: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "AX_"))}
    env.update(PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run([sys.executable, __file__, "--dump", str(tree)], env=env, capture_output=True, text=True,
                       timeout=300)
    if p.returncode:
        raise SystemExit(f"시나리오 실행 실패 ({tree})\n{p.stderr[-3000:]}")
    return json.loads(p.stdout)


def differences(a, b, at: str = "") -> list[str]:
    if isinstance(a, dict) and isinstance(b, dict):
        return [d for k in sorted(set(a) | set(b))
                for d in differences(a.get(k, "<없음>"), b.get(k, "<없음>"), f"{at}/{k}")]
    return [] if a == b else [f"{at}\n    옛: {str(a)[:400]}\n    새: {str(b)[:400]}"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--new", type=Path, default=REPO)
    ap.add_argument("--dump", type=Path)
    a = ap.parse_args()
    if a.dump:
        print(json.dumps(scenarios(a.dump), ensure_ascii=False, default=str))
        return 0
    with tempfile.TemporaryDirectory(prefix="ax-1376-") as td:
        tar = subprocess.run(["git", "-C", str(REPO), "archive", BASELINE, "master"], check=True,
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
