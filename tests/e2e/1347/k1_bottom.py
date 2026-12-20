"""#1347 바닥 판정 재측정 — verdict.json 의 7행을 지금 코드·미러에서 다시 재서 대조한다.

--self-check : 판정표 형식(K2) — V1~V7 · 판정 값 · 근거.
<review_gen.py> : 재측정(K1) — 소스 AST·문자열과 미러 .uproject 를 읽어 같은 판정이 나오는지 본다.
읽기만 한다(쓰기·네트워크·LLM 0).
"""
import ast
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KEYS = [f"V{i}" for i in range(1, 8)]
VERDICTS = ("맞음", "틀림", "모름")
OPS = Path(os.environ.get("AX_PROJECTS_ROOT") or "/home/sim/ax-cluster")


def load():
    return json.loads((HERE / "verdict.json").read_text(encoding="utf-8"))


def self_check() -> int:
    rows = load().get("rows", {})
    ok = 0
    for k in KEYS:
        r = rows.get(k)
        good = (isinstance(r, list) and len(r) == 3 and r[1] in VERDICTS
                and str(r[0]).strip() and str(r[2]).strip())
        ok += bool(good)
        if not good:
            print(f"[형식] {k} — {r!r}")
    extra = sorted(set(rows) - set(KEYS))
    if extra:
        print(f"[형식] 모르는 행 {extra}")
    print(f"{ok}/{len(KEYS)} 판정·근거")
    return 0 if ok == len(KEYS) and not extra else 1


def strings(tree) -> set:
    return {n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def func(tree, name):
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == name:
            return n
    return None


def measure(review_gen: Path) -> dict:
    repo = review_gen.resolve().parents[2]
    rg_src = review_gen.read_text(encoding="utf-8")
    rg = ast.parse(rg_src)
    prof = ast.parse((repo / "master/projects/profile.py").read_text(encoding="utf-8"))
    rp_src = (repo / "master/context_synth/review_priority.py").read_text(encoding="utf-8")
    rp = ast.parse(rp_src)
    yamls = sorted((repo / "master/client/payload/profile").glob("*.yaml"))
    ytext = [p.read_text(encoding="utf-8") for p in yamls]
    out = {}

    bp = func(rg, "build_prompt")
    args = {a.arg for a in bp.args.args + bp.args.kwonlyargs} if bp else set()
    wants = {"profile", "project", "purpose", "overview", "character", "project_line"}
    out["V1"] = "맞음" if (args & wants or "project_line" in rg_src) else "틀림"

    save = func(prof, "save")
    lits = strings(save) if save else set()

    def has_key(key):
        return key in lits and any(f"\n{key}:" in "\n" + t for t in ytext)
    out["V2"] = "맞음" if has_key("character") else "틀림"
    out["V3"] = "맞음" if has_key("areas") else "틀림"

    out["V4"] = "맞음" if "위협 모델 밖" in rg_src else "틀림"

    pr = func(rp, "_priority")
    pargs = {a.arg for a in pr.args.args + pr.args.kwonlyargs} if pr else set()
    out["V5"] = "맞음" if any("threat" in a for a in pargs) or "위협" in rp_src else "틀림"

    def types(project):
        ups = sorted((OPS / project / "repo").glob("*.uproject"))
        if not ups:
            return None
        mods = json.loads(ups[0].read_text(encoding="utf-8")).get("Modules") or []
        return [m.get("Type") for m in mods]
    ms, ns = types("ModularStage"), types("NS")
    out["V6"] = "맞음" if ms and ns and all(ms) and all(ns) else "틀림"
    print(f"[관측] V6 ModularStage {ms} · NS {ns}")

    reg = (OPS / "projects.yaml").read_text(encoding="utf-8") if (OPS / "projects.yaml").is_file() else ""
    mf = types("MotionForge")
    if "MotionForge" not in reg or mf is None:
        out["V7"] = "모름"
    else:
        out["V7"] = "맞음" if all(mf) else "틀림"
    print(f"[관측] V1 build_prompt 인자 {sorted(args & wants) or '프로필 없음'} · "
          f"V5 _priority 인자 {sorted(pargs)} · 프로필 YAML {len(yamls)}개")
    return out


def main(argv) -> int:
    if argv[1:] == ["--self-check"]:
        return self_check()
    if len(argv) != 2:
        print("사용: k1_bottom.py --self-check | <master/context_synth/review_gen.py>")
        return 2
    if self_check() != 0:
        return 1
    rows = load()["rows"]
    got = measure(Path(argv[1]))
    bad = 0
    for k in KEYS:
        want = rows[k][1]
        mark = "일치" if got[k] == want else "어긋남"
        bad += got[k] != want
        print(f"[{mark}] {k} 표={want} · 재측정={got[k]} — {rows[k][0]}")
    print(f"{len(KEYS)}행 · " + ("재측정 일치" if not bad else f"재측정 어긋남 {bad}"))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
