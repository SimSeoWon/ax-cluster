"""`rule_index` 검사 (`#1328` · Root `#953`) — 규칙 ↔ 강제 검사 색인이 문서·코드와 어긋나지 않는다.

[중요] 임시 루트에 문서·색인·검사 파일을 만들어 K1~K4 위반을 하나씩 넣고 차단과 고칠 방향을 잰다.
저장소 자체는 실제 색인(`docs/rule-index.yaml`)으로 위반 0 · 기준선 낮출 것 없음 · CLI rc 0 을 잰다.

실행: .venv/bin/python -B master/test_rule_index.py
"""
from __future__ import annotations

import copy
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from master import rule_index as RI      # noqa: E402

PASS = FAIL = 0

DOCS = {
    "rules.md": "# 규칙\n\n| **커밋은 승인 뒤에.** 매번 묻는다 | 사용자 |\n| **통합자는 없다.** | 근거 |\n"
                "\n```\n- **펜스 안은 규칙 줄이 아니다**\n```\n일반 문단 **굵게** 는 세지 않는다\n",
    "CLAUDE.md": "- [중요] **Never commit without asking** — 승인\n",
    "AGENTS.md": "- **커밋은 자율 실행 금지** — 승인\n",
    "chk/test_no_x.py": "def guard_x():\n    pass\n",
}
INDEX = {
    "version": 1,
    "docs": {"rules.md": {"baseline": 0}, "CLAUDE.md": {"baseline": 0}, "AGENTS.md": {"baseline": 0}},
    "rules": [
        {"id": "R-commit", "layer": "judgment", "reason": "승인은 대화에 있다", "entry": "both",
         "docs": {"rules.md": "커밋은 승인 뒤에", "CLAUDE.md": "Never commit without asking",
                  "AGENTS.md": "커밋은 자율 실행 금지"}},
        {"id": "R-integ", "layer": "static", "check": ["chk/test_no_x.py:guard_x"],
         "docs": {"rules.md": "통합자는 없다."}},
    ],
}


def check(name: str, cond, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def _run(docs=None, index=None):
    """임시 루트에 문서·색인을 쓰고 판정한다."""
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        for rel, text in (DOCS if docs is None else docs).items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        return RI.check_index(INDEX if index is None else index, root)


def _kinds(res) -> list[str]:
    return [p[0] for p in res["problems"]]


def _has(res, kind: str, where: str, fix_word: str) -> bool:
    return any(k == kind and w == where and fix_word in fix for k, w, _m, fix in res["problems"])


def test_clean():
    res = _run()
    check("깨끗한 표본은 위반 0", not res["problems"], str(res["problems"]))
    lines = RI.rule_lines(DOCS["rules.md"])
    check("규칙 줄은 굵게 시작하는 표 행 둘 — 펜스 안·문단은 세지 않는다", len(lines) == 2, str(lines))


def test_k1_new_rule_without_index():
    docs = dict(DOCS)
    docs["rules.md"] += "| **새 규칙 — 색인 없음** | 근거 |\n"
    res = _run(docs)
    check("K1 색인 없는 새 규칙 줄은 차단", _has(res, "K1", "rules.md", "색인에 행을 더한다"), str(res["problems"]))
    check("K1 안 맞는 줄 목록에 그 줄이 있다",
          any("새 규칙" in s for _n, s in res["unmatched"]["rules.md"]), str(res["unmatched"]))
    idx = copy.deepcopy(INDEX)
    idx["docs"]["rules.md"]["baseline"] = 1
    check("K1 기준선 안이면 통과", "K1" not in _kinds(_run(docs, idx)))
    idx["docs"]["rules.md"]["baseline"] = 3
    res3 = _run(docs, idx)
    check("기준선보다 줄면 낮추라고 알린다(차단 아님)",
          res3["lower"] == {"rules.md": 1} and not res3["problems"], str(res3))


def test_k2_vanished_check():
    docs = {k: v for k, v in DOCS.items() if k != "chk/test_no_x.py"}
    res = _run(docs)
    check("K2 검사 파일이 사라지면 차단", _has(res, "K2", "R-integ", "검사를 되살리거나"), str(res["problems"]))
    docs2 = dict(DOCS)
    docs2["chk/test_no_x.py"] = "def other():\n    pass\n"
    res2 = _run(docs2)
    check("K2 검사 이름이 사라지면 차단", _has(res2, "K2", "R-integ", "강제가 사라진 것"), str(res2["problems"]))


def test_k3_anchor_mismatch():
    docs = dict(DOCS)
    docs["rules.md"] = docs["rules.md"].replace("통합자는 없다.", "통합은 요청자가 한다.")
    res = _run(docs)
    check("K3 색인 문구가 문서에서 사라지면 차단", _has(res, "K3", "R-integ", "새 원문으로"), str(res["problems"]))
    idx = copy.deepcopy(INDEX)
    del idx["rules"][0]["docs"]["AGENTS.md"]
    docs2 = dict(DOCS)
    docs2["AGENTS.md"] = "# 비었다\n"
    res2 = _run(docs2, idx)
    check("K3 entry: both 인데 한 진입 파일에 문구가 없으면 차단",
          _has(res2, "K3", "R-commit", "각각 자족"), str(res2["problems"]))


def test_k4_missing_fields():
    for layer, field, word in (("static", "check", "검사 파일이나 정본 위치"),
                               ("waived", "decision", "사용자 결정 출처"),
                               ("judgment", "reason", "코드로 가를 수 없는지")):
        idx = copy.deepcopy(INDEX)
        r = idx["rules"][1]
        r.pop("check", None)
        r["layer"] = layer
        res = _run(index=idx)
        check(f"K4 layer {layer} 에 {field} 가 없으면 차단", _has(res, "K4", "R-integ", word), str(res["problems"]))
    idx = copy.deepcopy(INDEX)
    idx["rules"][1]["layer"] = "maybe"
    check("K4 모르는 layer 는 차단", "K4" in _kinds(_run(index=idx)))
    idx = copy.deepcopy(INDEX)
    idx["rules"][1]["id"] = "R-commit"
    check("K4 id 중복은 차단", any(p[0] == "K4" and "중복" in p[2] for p in _run(index=idx)["problems"]))
    idx = copy.deepcopy(INDEX)
    idx["rules"][1]["docs"] = {}
    check("K4 docs 없음은 차단", any(p[0] == "K4" and "docs" in p[2] for p in _run(index=idx)["problems"]))


def test_render():
    docs = dict(DOCS)
    docs["rules.md"] += "| **새 규칙 — 색인 없음** | 근거 |\n"
    out = RI.render(_run(docs))
    check("진단에 차단 종류·고칠 방향·문서:줄이 있다",
          "[차단] K1 rules.md" in out and "고칠 방향:" in out and "rules.md:" in out, out)


def test_repo():
    data = RI.load()
    res = RI.check_index(data)
    check("저장소 색인은 리포트 397 의 74행", len(data["rules"]) == 74, str(len(data["rules"])))
    check("저장소 색인 위반 0", not res["problems"], RI.render(res))
    check("저장소 기준선은 낮출 것 없음", not res["lower"], str(res["lower"]))
    check("세 대상 문서가 색인 머리에 있다",
          set(data["docs"]) == {"docs/orchestrator-rules.md", "CLAUDE.md", "AGENTS.md"}, str(data["docs"]))
    r = subprocess.run([sys.executable, "-m", "master.rule_index"], cwd=ROOT,
                       capture_output=True, text=True, timeout=60)
    check("CLI 는 rc 0 과 OK 줄", r.returncode == 0 and "OK rule_index" in r.stdout, r.stdout + r.stderr)


def main() -> int:
    for fn in (test_clean, test_k1_new_rule_without_index, test_k2_vanished_check,
               test_k3_anchor_mismatch, test_k4_missing_fields, test_render, test_repo):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_rule_index: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
