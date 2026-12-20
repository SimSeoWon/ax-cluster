"""#1348 K1 — MCP 프로필 도구로 성격·영역을 저장하고 경로 조회로 세 출처를 받는다.

경로: 인자로 받은 `registry.py` 의 `set_project_profile_tool` → `profile.save` → 프로필 YAML →
`profile.load` → `area_of`. 프로필 적립처만 임시 디렉토리로 돌린다 — 저장소의 실제 프로필
YAML 은 건드리지 않는다(#649: 사람이 답하지 않은 값을 정본에 쓰지 않는다).

    .venv/bin/python tests/e2e/1348/k1_profile.py master/projects/mcp_tools/registry.py
"""
from __future__ import annotations

import importlib
import json
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
os.environ.setdefault("AX_PROJECTS_ROOT", str(REPO))


def _module(rel: str):
    p = Path(rel)
    if p.suffix != ".py" or not (REPO / p).is_file():
        raise SystemExit(f"K1 실패 · 운영 경로가 아니다: {rel}")
    return importlib.import_module(".".join(p.with_suffix("").parts))


def main() -> int:
    reg = _module(sys.argv[1] if len(sys.argv) > 1 else "master/projects/mcp_tools/registry.py")
    from master.projects import profile as PF

    tool = reg.set_project_profile_tool
    tool = getattr(tool, "fn", tool)
    fails = []
    with tempfile.TemporaryDirectory() as d:
        real = PF.profile_dir
        PF.profile_dir = lambda: Path(d)
        try:
            got = json.loads(tool(
                name="K1A",
                character={"audience": "internal_team", "threat_model": "accidental_misuse"},
                areas=[{"paths": ["master/hooks/*"], "role": "guard", "threat_model": "adversarial"},
                       {"paths": ["master/*"], "role": "core"}]))
            if not got.get("ok"):
                fails.append(f"저장 실패 {got}")
            saved = PF.load("K1A")
            print(f"[K1] 저장 YAML 키: {sorted(saved)}")
            json.loads(tool(name="K1B", areas=[{"paths": ["master/*"], "role": "core"}]))
            cases = (("K1A", "master/hooks/pre_tool_guard.py", "area", "adversarial", "guard"),
                     ("K1A", "master/queue.py", "project", "accidental_misuse", "core"),
                     ("K1A", "docs/x.md", "project", "accidental_misuse", None),
                     ("K1B", "master/queue.py", "undeclared", None, "core"))
            sources = []
            for proj, path, src, threat, role in cases:
                r = PF.area_of(proj, path)
                print(f"[K1] {proj} {path} → role={r['role']} threat={r['threat_model']} "
                      f"source={r['source']}")
                if (r["source"], r["threat_model"], r["role"]) != (src, threat, role):
                    fails.append(f"{proj} {path}: {r}")
                sources.append(r["source"])
            bad_inputs = ({"character": {"audience": "public"}},
                          {"character": {"threat_model": "none"}},
                          {"areas": [{"paths": ["a/*"], "role": "misc"}]},
                          {"character": {"owner": "x"}})
            refused = 0
            for kw in bad_inputs:
                r = json.loads(tool(name="K1A", **kw))
                print(f"[K1] 계약 밖 {kw} → ok={r.get('ok')}")
                refused += 0 if r.get("ok") else 1
            if refused != len(bad_inputs):
                fails.append(f"거절 {refused}/{len(bad_inputs)}")
            if PF.load("K1A") != saved:
                fails.append("거절된 입력이 YAML 을 바꿨다")
        finally:
            PF.profile_dir = real
    if fails:
        print("K1 실패 · " + " | ".join(fails))
        return 1
    print(f"K1 통과 · 출처 {'·'.join(dict.fromkeys(sources))} · 거절 {refused}/{len(bad_inputs)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
