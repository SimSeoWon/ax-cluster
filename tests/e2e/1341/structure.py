"""#1341 구조 목표 — 가드 네 파일 각 600줄 이하 · split_ops 60줄·분기 20 이하.

사용: python tests/e2e/1341/structure.py <hooks 디렉토리>
분기 수는 If·For·While·Try·BoolOp·IfExp·comprehension 노드 수(ast 근사, #1341 조사와 같은 셈법).
"""
import ast
import sys
from pathlib import Path

FILES = ("pre_tool_guard.py", "guard_ledger.py", "guard_shell.py", "guard_git.py")
MAX_LINES, FN_LINES, FN_BRANCH = 600, 60, 20
BRANCH = (ast.If, ast.For, ast.While, ast.Try, ast.BoolOp, ast.IfExp, ast.comprehension)

hooks = Path(sys.argv[1])
bad = []
for name in FILES:
    p = hooks / name
    if not p.exists():
        bad.append(f"{name} 없음")
        continue
    text = p.read_text(encoding="utf-8")
    lines = len(text.splitlines())
    print(f"{name}: {lines}줄")
    if lines > MAX_LINES:
        bad.append(f"{name} {lines}줄 > {MAX_LINES}")
    for node in ast.parse(text).body:
        if isinstance(node, ast.FunctionDef) and node.name == "split_ops":
            size = node.end_lineno - node.lineno + 1
            branches = sum(isinstance(x, BRANCH) for x in ast.walk(node))
            print(f"split_ops: {size}줄 · 분기 {branches}")
            if size > FN_LINES or branches > FN_BRANCH:
                bad.append(f"split_ops {size}줄·분기 {branches} > {FN_LINES}/{FN_BRANCH}")
if bad:
    print("구조 목표 미충족: " + " · ".join(bad))
    sys.exit(1)
print("구조 목표 충족")
