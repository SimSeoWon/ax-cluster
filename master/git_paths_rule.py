"""git 경로 출력의 `-z` 누락 검사 (`#1313`) — 같은 결함이 일감 넷에서 따로 났다.

`git diff --name-only` · `--name-status` · `ls-tree` · `ls-files` 의 기본 출력은 `core.quotepath=true` 에서
한글 등 비 ASCII 경로를 따옴표·8진수 이스케이프로 감싼다. 줄·공백으로 나누면 그 경로가 대상에서 빠지거나
쪼개진다. 리뷰가 매번 다시 찾았다: `#1103`(R614-4) · `#1205`(R782-1) · `#1215`(R802-1) · `#1259`(R877-2).

판정은 AST 다 — 호출 인자의 문자열 상수만 읽으므로 `_git(repo, "diff", "--name-only")` 같은 래퍼 호출도 잡는다.

    대상    인자에 "diff" + ("--name-only" | "--name-status") · "ls-tree" · "ls-files" 가 따로 있는 호출,
            또는 "git diff --name-only …" 처럼 한 문자열에 쓴 명령
    통과    같은 인자에 "-z"(또는 "-rz" 처럼 z 를 품은 짧은 옵션 · "--null") 나 core.quotepath=false 가 있다
    예외    호출이 걸친 줄에 `# ax-git-paths: ok — <사유>` (사유 필수)
    제외    `status --porcelain` — 변경 유무·개수 확인 용도가 대부분이다(#1313 T2 표본 대조)

[중요] 기존 위반은 `BASELINE`(파일별 개수)으로 고정하고 **새 위반만** 막는다 — pystatic 과 같은 결(`#804`).
개수가 줄면 그 파일의 값을 낮춘다. 올리지 않는다.

실행: .venv/bin/python -m master.git_paths_rule [--all]   (--all = 기준선 무시하고 전부 나열)
"""
from __future__ import annotations

import ast
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MARK = "# ax-git-paths: ok"
EVIDENCE = "#1103·#1205·#1215·#1259"
FIX = ('인자에 "-z" 를 넣고 출력을 split("\\0") 로 나눈다 '
       '(또는 "-c", "core.quotepath=false" — 공백·개행이 든 경로는 -z 만 안전하다)')
PATH_DIFF = ("--name-only", "--name-status")

# 기존 위반 — 파일별 개수 (#1313 기준 ce7e674). 줄면 낮춘다, 올리지 않는다.
BASELINE: dict[str, int] = {
    "client/runtime/fix_flow.py": 1,
    "master/client/bundle.py": 1,
    "master/context_synth/review_gen.py": 1,
    "master/events/consumer.py": 1,
    "master/health_delta.py": 3,
    "master/issue_flow.py": 3,
    "master/issue_wrapup.py": 1,
    "master/plan_tools.py": 2,
    "master/test_branch_prune.py": 1,
    "master/test_indexer.py": 1,
    "master/test_review.py": 1,
    "master/test_source_scope.py": 1,
    "master/work/declarations.py": 3,
    "master/work/decompose.py": 1,
    "master/work/followup.py": 2,
    "master/work/pystatic.py": 1,
    "master/work/revalidation.py": 1,
    "master/work/review.py": 3,
}


def _tokens(call: ast.Call) -> list:
    """호출의 위치 인자에 직접 쓴 문자열 (리스트·튜플 인자 안 포함). 한 문자열 명령은 공백으로 나눈다."""
    out = []
    for a in call.args:
        items = a.elts if isinstance(a, (ast.List, ast.Tuple)) else [a]
        for n in items:
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                v = n.value
                out.extend(v.split() if v.startswith("git ") else [v])
    return out


def _subcommand(tok: list) -> str:
    """경로 목록을 내는 하위 명령이면 그 이름, 아니면 빈 문자열."""
    if "diff" in tok and any(t in tok for t in PATH_DIFF):
        return "diff"
    for sub in ("ls-tree", "ls-files"):
        if sub in tok:
            return sub
    return ""


def _safe(tok: list) -> bool:
    for t in tok:
        low = t.lower()
        if t in ("-z", "--null") or "core.quotepath=false" in low:
            return True
        if t.startswith("-") and not t.startswith("--") and "z" in t[1:]:
            return True
    return False


def scan_source(text: str, name: str = "<src>") -> list:
    """한 파일의 위반 `[(줄, 하위 명령)]`. 문법 오류는 ValueError — 확인 불가를 통과로 접지 않는다."""
    try:
        tree = ast.parse(text, filename=name)
    except SyntaxError as e:
        raise ValueError(f"{name}: 파싱 실패 — {e}") from e
    lines = text.splitlines()
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        tok = _tokens(node)
        sub = _subcommand(tok)
        if not sub or _safe(tok):
            continue
        span = lines[node.lineno - 1:(node.end_lineno or node.lineno)]
        if any(_marked(s) for s in span):
            continue
        found.append((node.lineno, sub))
    return sorted(found)


def _marked(line: str) -> bool:
    i = line.find(MARK)
    if i < 0:
        return False
    reason = line[i + len(MARK):].strip(" —-:\t")
    return bool(reason)


def tracked_py(root: Path = ROOT) -> list:
    """추적 중·미추적(무시 제외) .py 경로. git 이 실패하면 RuntimeError — 대상을 모르면 검사한 것이 아니다."""
    # 아직 커밋 전인 새 파일도 본다 — 커밋 전 sweep 이 그 파일을 놓치면 막는 자리가 없다
    r = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--cached", "--others",
                        "--exclude-standard", "--", "*.py"],
                       capture_output=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(f"git ls-files rc={r.returncode} — "
                           f"{r.stderr.decode('utf-8', 'replace').strip()[:200]}")
    return sorted(p for p in r.stdout.decode("utf-8", "replace").split("\0") if p)


def scan_repo(root: Path = ROOT, files=None) -> dict:
    """`{경로: [(줄, 하위 명령)]}` — 위반이 있는 파일만."""
    out = {}
    for rel in (tracked_py(root) if files is None else files):
        p = root / rel
        if not p.is_file():
            continue
        hits = scan_source(p.read_text(encoding="utf-8", errors="replace"), rel)
        if hits:
            out[rel] = hits
    return out


def judge(found: dict, baseline: dict | None = None) -> dict:
    """기준선 대비 판정. `new` 는 기준선을 넘은 파일(전부 나열), `lower` 는 기준선보다 준 파일."""
    base = BASELINE if baseline is None else baseline
    new, lower = {}, {}
    for rel, hits in found.items():
        if len(hits) > base.get(rel, 0):
            new[rel] = hits
    for rel, n in base.items():
        got = len(found.get(rel, ()))
        if got < n:
            lower[rel] = (n, got)
    return {"ok": not new, "new": new, "lower": lower,
            "total": sum(len(h) for h in found.values())}


def render(verdict: dict, baseline: dict | None = None) -> list:
    base = BASELINE if baseline is None else baseline
    out = []
    for rel, hits in sorted(verdict["new"].items()):
        out.append(f"[차단] {rel}: -z 없는 git 경로 출력 {len(hits)}건 (기준선 {base.get(rel, 0)})")
        for line, sub in hits:
            out.append(f"  {rel}:{line} git {sub} — 고칠 방향: {FIX}")
        out.append(f"  근거: {EVIDENCE} · 정당한 예외는 그 줄에 `{MARK} — <사유>`")
    for rel, (was, got) in sorted(verdict["lower"].items()):
        out.append(f"[주의] {rel}: {was} → {got} — BASELINE 값을 {got} 로 낮춘다")
    return out


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else argv
    found = scan_repo()
    if "--all" in args:
        for rel, hits in sorted(found.items()):
            for line, sub in hits:
                print(f"{rel}:{line} git {sub}")
        print(f"합계 {sum(len(h) for h in found.values())}건 · 파일 {len(found)}")
        return 0
    v = judge(found)
    for line in render(v):
        print(line)
    print(f"{'OK' if v['ok'] else 'FAIL'} git_paths_rule: 위반 {v['total']}건 · 새 위반 파일 {len(v['new'])}")
    return 0 if v["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
