"""`pre_tool_guard` 검사 (`#1331`) — 금지 규칙별 차단·승인 창·통과.

실행: .venv/bin/python -B master/test_pre_tool_guard.py
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "master" / "client" / "workshop" / "hooks"))
import pre_tool_guard as G      # noqa: E402

PASS, FAIL = 0, []
ISSUE_TREE = str(G.ISSUES / "77")


def check(name, ok, detail=""):
    global PASS
    if ok:
        PASS += 1
    else:
        FAIL.append(name)
        print(f"FAIL {name} {detail}")


def b(cmd, cwd="/home/sim/ax-cluster", issue=None, key=False):
    return G.judge_bash(cmd, cwd, issue, staged_key=lambda p: key)[0]


# 차단
check("AgentTest 커밋 차단", b("cd /home/sim/AgentTest && git commit -m x") == "deny")
check("AgentTest 리다이렉트 차단", b("echo x > ~/AgentTest/a.txt") == "deny")
check("AgentTest 읽기 통과", b("cat /home/sim/AgentTest/README.md") is None)
check("~/CLAUDE.md 덮기 차단", b("cp x.md ~/CLAUDE.md") == "deny")
check("~/CLAUDE.md 읽기 통과", b("cat ~/CLAUDE.md") is None)
check("백틱 python -c 차단", b('python3 -c "print(\`x\`)"') == "deny")
check("백틱 없는 python -c 통과", b('python3 -c "print(1)"') is None)
check("github push 차단", b("git push github main") == "deny")
check("sudo -n 없는 재기동 차단", b("systemctl restart ax-broker") == "deny")
check("sudo -n 재기동 통과", b("sudo -n /usr/bin/systemctl restart ax-broker") is None)
check("systemctl status 통과", b("systemctl status ax-broker") is None)
check("Redmine 직접 쓰기 차단", b("curl -X PUT http://192.168.0.57:8080/issues/1.json -d x") == "deny")
check("Redmine 읽기 통과", b("curl -s http://192.168.0.57:8080/issues/1.json") is None)
check("Redmine 키 조회 차단", b("docker exec redmine-db psql -c 'select * from tokens'") == "deny")
check("키 든 커밋 차단", b("git commit -m x", cwd=ISSUE_TREE, issue=77, key=True) == "deny")
# 승인 창
check("worktree 밖 커밋 ask", b("git commit -m x") == "ask")
check("worktree 밖 push ask", b("git push origin main") == "ask")
check("잠금 worktree 커밋 통과", b("git commit -m x", cwd=ISSUE_TREE, issue=77) is None)
check("-C 로 잠금 worktree 통과", b(f"git -C {ISSUE_TREE} commit -m x", issue=77) is None)
check("cd && 로 잠금 worktree 통과", b(f"cd {ISSUE_TREE} && git push origin issue/77", issue=77) is None)
check("다른 일감 worktree 는 ask", b("git commit -m x", cwd=str(G.ISSUES / "78"), issue=77) == "ask")
check("force push ask(잠금 안에서도)", b("git push --force origin x", cwd=ISSUE_TREE, issue=77) == "ask")
check("reset --hard ask", b("git reset --hard HEAD~1", cwd=ISSUE_TREE, issue=77) == "ask")
check("브랜치 삭제 ask", b("git branch -D foo") == "ask")
check("rebase ask", b("git rebase main") == "ask")
check("git status 통과", b("git status --short") is None)
check("git log 통과", b("git log --oneline -3") is None)
# Write/Edit
check("Write AgentTest 차단", G.judge("Write", {"file_path": "/home/sim/AgentTest/x.py"}, "")[0] == "deny")
check("Edit ~/CLAUDE.md 차단", G.judge("Edit", {"file_path": "/home/sim/CLAUDE.md"}, "")[0] == "deny")
check("Edit 저장소 파일 통과", G.judge("Edit", {"file_path": "/home/sim/ax-cluster/x.py"}, "")[0] is None)
check("Read 통과", G.judge("Read", {"file_path": "/home/sim/AgentTest/x.py"}, "")[0] is None)


# CLI — Claude 출력 형식 · Codex 는 exit 2 · 깨진 입력은 통과(fail-open)
def run(payload, source):
    return subprocess.run([sys.executable, str(Path(G.__file__)), "--source", source],
                          input=payload, capture_output=True, text=True)


r = run(json.dumps({"tool_name": "Bash", "tool_input": {"command": "git push github main"}, "cwd": "/tmp"}), "claude")
out = json.loads(r.stdout or "{}").get("hookSpecificOutput", {})
check("CLI claude deny 형식", r.returncode == 0 and out.get("permissionDecision") == "deny", r.stdout)
r = run(json.dumps({"tool_name": "Bash", "tool_input": {"command": "git branch -D x"}, "cwd": "/tmp"}), "codex")
check("CLI codex ask 는 통과(승인 창 없음)", r.returncode == 0 and not r.stdout.strip(), r.stderr)
r = run(json.dumps({"tool_name": "Bash", "tool_input": {"command": "git push github main"}, "cwd": "/tmp"}), "codex")
check("CLI codex deny 는 exit 2", r.returncode == 2 and "ax-guard" in r.stderr, r.stderr)
r = run(json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}, "cwd": "/tmp"}), "claude")
check("CLI 통과는 출력 없음", r.returncode == 0 and not r.stdout.strip())
r = run("{broken", "claude")
check("CLI 깨진 입력 fail-open", r.returncode == 0 and not r.stdout.strip())

total = PASS + len(FAIL)
print(f"{'OK' if not FAIL else 'FAIL'} test_pre_tool_guard: {PASS}/{total} 통과")
sys.exit(1 if FAIL else 0)
