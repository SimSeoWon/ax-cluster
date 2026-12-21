"""`pre_tool_guard` 검사 (`#1331`) — 금지 규칙별 차단·승인 창·통과.

실행: .venv/bin/python -B master/test_pre_tool_guard.py
"""
import os
import json
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "master" / "client" / "workshop" / "hooks"))
import pre_tool_guard as G      # noqa: E402
import guard_ledger as GL       # noqa: E402 — 시간 예산 상태(_DEADLINE)는 이 모듈에 있다(#1341)

PASS, FAIL = 0, []
ISSUE_TREE = str(G.ISSUES / "77")
_TMPS = []                                              # R1121-50·51·64·65 — 검사가 만든 임시 폴더는 끝에 지운다


def tmpdir(prefix="guard_"):
    d = tempfile.mkdtemp(prefix=prefix)
    _TMPS.append(d)
    return d


def _cleanup():
    import shutil
    for d in _TMPS:
        shutil.rmtree(d, ignore_errors=True)            # 링크는 따라가지 않고 링크만 지운다


import atexit                                           # noqa: E402
atexit.register(_cleanup)


def check(name, ok, detail=""):
    global PASS
    if ok:
        PASS += 1
    else:
        FAIL.append(name)
        print(f"FAIL {name} {detail}")


def fake_dests(url):
    """대역 push 목적지 — url 이 None 이면 확인 불가, 빈 값이면 원격 이름으로(github → GitHub, 나머지 → Gitea)."""
    def look(where, gargs, cfg=()):
        if url is None:
            return None
        if url:
            return [url]
        remote = G._push_split(gargs)[0] or "origin"
        return ["git@github.com:SimSeoWon/ax-cluster.git" if "github" in remote
                else "gitea@192.168.0.57:Sim/ax-cluster.git"]
    return look


def denied(cmd, cwd="/home/sim/ax-cluster", issue=None, key=False, ok=(), url="", why=""):
    """차단이고 사유에 `why` 가 들었나 — 다른 규칙이 막은 것을 성공으로 세지 않는다(R1090-15)."""
    res = G.judge_bash(cmd, cwd, issue, staged_key=lambda *a: key, approved=lambda kind, *a: kind in ok,
                       remote_url=fake_dests(url))
    if res[0] != "deny" or why not in res[1]:
        print(f"  사유 불일치: {cmd!r} → {res}")
        return False
    return True


def b(cmd, cwd="/home/sim/ax-cluster", issue=None, key=False, ok=(), url=""):
    return G.judge_bash(cmd, cwd, issue, staged_key=lambda *a: key, approved=lambda kind, *a: kind in ok,
                        remote_url=fake_dests(url))[0]


# 차단
check("AgentTest 커밋 차단", denied("cd /home/sim/AgentTest && git commit -m x", why="AgentTest"))
check("AgentTest 리다이렉트 차단", denied("echo x > ~/AgentTest/a.txt", why="AgentTest"))
check("AgentTest 읽기 통과", b("cat /home/sim/AgentTest/README.md") is None)
check("~/CLAUDE.md 덮기 차단", denied("cp x.md ~/CLAUDE.md", why="심볼릭 링크"))
check("~/CLAUDE.md 읽기 통과", b("cat ~/CLAUDE.md") is None)
check("백틱 python -c 차단", denied('python3 -c "print(\`x\`)"', why="백틱"))
check("백틱 없는 python -c 통과", b('python3 -c "print(1)"') is None)
check("github push 차단", denied("git push github main", why="GitHub"))
check("sudo -n 없는 재기동 차단", denied("systemctl restart ax-broker", why="sudo -n"))
check("sudo -n 재기동 통과", b("sudo -n /usr/bin/systemctl restart ax-broker") is None)
check("systemctl status 통과", b("systemctl status ax-broker") is None)
check("Redmine 직접 쓰기 차단", denied("curl -X PUT http://192.168.0.57:8080/issues/1.json -d x", why="Redmine"))
check("Redmine 읽기 통과", b("curl -s http://192.168.0.57:8080/issues/1.json") is None)
check("Redmine 키 조회 차단", denied("docker exec redmine-db psql -c 'select * from tokens'", why="Redmine"))
check("키 든 커밋 차단", denied("git commit -m x", cwd=ISSUE_TREE, issue=77, key=True, why="API 키"))
# 채팅 승인 필요 — 승인 없으면 차단
check("worktree 밖 커밋 ask", denied("git commit -m x", why="worktree 밖"))
check("worktree 밖 push ask", denied("git push origin main", why="worktree 밖"))
check("잠금 worktree 커밋 통과", b("git commit -m x", cwd=ISSUE_TREE, issue=77) is None)
check("-C 로 잠금 worktree 통과", b(f"git -C {ISSUE_TREE} commit -m x", issue=77) is None)
check("cd && 로 잠금 worktree 통과", b(f"cd {ISSUE_TREE} && git push origin issue/77", issue=77) is None)
check("다른 일감 worktree 는 ask", denied("git commit -m x", cwd=str(G.ISSUES / "78"), issue=77, why="worktree 밖"))
check("force push ask(잠금 안에서도)", denied("git push --force origin x", cwd=ISSUE_TREE, issue=77, why="파괴적 git"))
check("reset --hard ask", denied("git reset --hard HEAD~1", cwd=ISSUE_TREE, issue=77, why="파괴적 git"))
check("브랜치 삭제 ask", denied("git branch -D foo", why="파괴적 git"))
check("rebase ask", denied("git rebase main", why="파괴적 git"))
check("git status 통과", b("git status --short") is None)
check("git log 통과", b("git log --oneline -3") is None)
check("채팅 승인 뒤 커밋 통과", b("git commit -m x", ok=("commit",)) is None)
check("커밋 승인으로 push 는 안 풀림", denied("git push origin main", ok=("commit",), why="worktree 밖"))
check("push 승인 뒤 push 통과", b("git push origin main", ok=("push",)) is None)
check("커밋 승인으로 파괴적 git 은 안 풀림", denied("git reset --hard HEAD~1", ok=("commit",), why="파괴적 git"))
check("reset 승인 뒤 reset 통과", b("git reset --hard HEAD~1", ok=("reset",)) is None)
check("rebase 승인으로 브랜치 삭제 안 풀림", denied("git branch -D foo", ok=("rebase",), why="파괴적 git"))
check("force 승인 뒤 +refspec 통과", b("git push origin +x:x", cwd=ISSUE_TREE, issue=77, ok=("force",)) is None)
check("승인 뒤에도 키 든 커밋 차단", denied("git commit -m x", key=True, ok=("commit",), why="API 키"))



# 셸 해석 (#1336) — 같은 일을 하는 변형도 막고, 정상 명령은 통과
check("--no-pager 뒤 커밋도 승인 대상", denied("git --no-pager commit -m x", why="worktree 밖"))
check("--git-dir 뒤 reset --hard 파괴적", denied("git --git-dir=/x/.git reset --hard HEAD", cwd=ISSUE_TREE, issue=77, why="판정 불가"))
check("push -u github 차단(worktree 안)", denied("git push -u github main", cwd=ISSUE_TREE, issue=77, why="GitHub"))
check("--repo=github 차단", denied("git push --repo=github", cwd=ISSUE_TREE, issue=77, why="GitHub"))
check("위치 인수가 --repo 보다 앞선다", G._push_split(["--repo=github", "main"]) == ("main", []))
check("원격 URL 이 github.com 이면 차단", b("git push mirror main", cwd=ISSUE_TREE, issue=77,
                                       url="git@github.com:x/y.git") == "deny")
check("origin push 는 worktree 안 통과", b("git push origin issue/77", cwd=ISSUE_TREE, issue=77) is None)
check("+refspec push 파괴적", denied("git push origin +main:main", cwd=ISSUE_TREE, issue=77, why="파괴적 git"))
check(":ref 삭제 push 파괴적", denied("git push origin :old", cwd=ISSUE_TREE, issue=77, why="파괴적 git"))
check("--mirror push 파괴적", denied("git push --mirror origin", cwd=ISSUE_TREE, issue=77, why="파괴적 git"))
check("-uf 묶음 플래그 파괴적", denied("git push -uf origin x", cwd=ISSUE_TREE, issue=77, why="파괴적 git"))
check("cd 연쇄 — 마지막 위치로 판정", b(f"cd {ISSUE_TREE} && cd /home/sim/ax-cluster && git commit -m x",
                                    cwd="/tmp", issue=77) == "deny")
check("cd 연쇄 — worktree 로 들어가면 통과", b(f"cd /tmp && cd {ISSUE_TREE} && git commit -m x", cwd="/tmp", issue=77) is None)
check("상대 -C 는 cwd 기준", b("git -C 77 commit -m x", cwd=str(G.ISSUES), issue=77) is None)
check("AgentTest 안 상대 경로 rm 차단", denied("rm README.md", cwd="/home/sim/AgentTest", why="AgentTest"))
check("cd AgentTest 뒤 rm 차단", denied("cd ~/AgentTest && rm -f a.txt", cwd="/tmp", why="AgentTest"))
check("touch AgentTest 차단", denied("touch /home/sim/AgentTest/x.py", why="AgentTest"))
check("AgentTest 로 복사 차단", denied("cp a.py ~/AgentTest/", why="AgentTest"))
check("AgentTest 에서 복사해 오기 통과", b("cp /home/sim/AgentTest/a.py /tmp/") is None)
check("AgentTest 안 ls 2>&1 통과", b("ls 2>&1 | head", cwd="/home/sim/AgentTest") is None)
check("tee CLAUDE.md 차단", denied("echo x | tee /home/sim/CLAUDE.md", why="심볼릭 링크"))
check("홈에서 상대 cp CLAUDE.md 차단", denied("cp x.md CLAUDE.md", cwd="/home/sim", why="심볼릭 링크"))
check("sed -i CLAUDE.md 차단", denied("sed -i s/a/b/ ~/CLAUDE.md", why="심볼릭 링크"))
check("CLAUDE.md 를 읽어 다른 곳에 쓰기 통과", b("cat ~/CLAUDE.md > /tmp/c.md") is None)
check("systemctl --no-block 차단", denied("systemctl --no-block restart ax-broker", why="sudo -n"))
check("sudo -n 뒤의 맨 systemctl 도 차단", denied("sudo -n systemctl restart ax-a; systemctl restart ax-b", why="sudo -n"))
check("sudo -n systemctl(경로 없음) 통과", b("sudo -n systemctl restart ax-broker") is None)
check("curl --request DELETE 차단", denied("curl --request DELETE http://192.168.0.57:8080/issues/1.json", why="Redmine"))
check("curl -XPUT 붙여 쓰기 차단", denied("curl -XPUT http://192.168.0.57:8080/issues/1.json", why="Redmine"))
check("curl 키 헤더 실은 요청 차단", denied("curl -H 'X-Redmine-API-Key: k' http://192.168.0.57:8080/issues.json", why="Redmine"))
check("curl --json 차단", denied("curl --json '{}' http://192.168.0.57:8080/issues.json", why="Redmine"))
check("curl 읽기 | python 통과", b("curl -s http://192.168.0.57:8080/issues/1.json | python3 -m json.tool") is None)
check("K12 작은따옴표 안 백틱 python -c 도 차단(D1 철회)", denied("python3 -c 'print(\"`x`\")'", why="백틱"))
check("python3 -Bc 묶음 백틱 차단", denied("python3 -Bc 'print(\"`x`\")'", why="백틱"))
check("python 스크립트 인수의 백틱은 python -c 가 아니다", b("python3 tool.py -c '`x`'") is None)
check("백틱 사유 문구", "백틱" in G.judge_bash("python3 -c 'print(\"`x`\")'", "/tmp")[1])
check("큰따옴표 안 맨 백틱 python -c 차단(D1)", denied('python3 -c "print(`x`)"', why="백틱"))
check("heredoc 본문은 명령이 아니다", b("git commit -F - <<'EOF'\nrm ~/AgentTest/x\nsystemctl restart ax-x\nEOF",
                                     cwd=ISSUE_TREE, issue=77) is None)
check("$( ) 안 cd 는 바깥 위치를 안 바꾼다", b("x=$(cd /tmp && pwd); git status") is None)
check("짝 없는 따옴표는 옛 판정으로", denied("git push github main '", why="GitHub"))

# 판정 불가 (#1339 T1) — 확정 못 하는 실행 위치·쓰기 대상·저장소는 멈춘다. 사유까지 본다
def r(cmd, cwd="/home/sim/ax-cluster", issue=None, key=False, ok=(), url=""):
    return G.judge_bash(cmd, cwd, issue, staged_key=lambda *a: key, approved=lambda kind, *a: kind in ok,
                        remote_url=fake_dests(url))


def unsure(res):
    return res[0] == "deny" and res[1].startswith(G.UNSURE)


_k3 = r(f"false && cd {ISSUE_TREE}; git commit -m x", cwd="/tmp", issue=77)     # #1360 — 갈림의 금지 갈래 사유
check("K3 실행 안 되는 cd 뒤 ; 커밋은 명시 금지(worktree 밖)", _k3[0] == "deny" and "worktree 밖" in _k3[1], str(_k3))
_k = r(f"true || cd {ISSUE_TREE} && git commit -m x", cwd="/tmp", issue=77)       # #1360 — 갈림의 금지 갈래 사유
check("|| cd 뒤 && 커밋은 명시 금지(worktree 밖)", _k[0] == "deny" and "worktree 밖" in _k[1], str(_k))
_k = r(f"cd {ISSUE_TREE}/nope; git commit -m x", cwd="/tmp", issue=77)             # #1360 — 갈림의 금지 갈래 사유
check("없는 폴더 cd ; 커밋은 명시 금지(worktree 밖)", _k[0] == "deny" and "worktree 밖" in _k[1], str(_k))
check("있는 폴더 cd ; 은 확정", r("cd /tmp; git commit -m x", cwd=ISSUE_TREE, issue=77)[1].startswith("git commit"))
check("파이프 안 cd 는 뒤에 안 남는다", r(f"cd {ISSUE_TREE} | cat; git commit -m x", cwd="/tmp", issue=77)[1].startswith("git commit"))
check("백그라운드 cd 는 뒤에 안 남는다", r(f"cd {ISSUE_TREE} & git commit -m x", cwd="/tmp", issue=77)[1].startswith("git commit"))
check("서브셸 cd 는 괄호 밖에 안 남는다", r(f"(cd {ISSUE_TREE}); git commit -m x", cwd="/tmp", issue=77)[1].startswith("git commit"))
check("서브셸 안 커밋은 그 위치로", r(f"(cd {ISSUE_TREE} && git commit -m x)", cwd="/tmp", issue=77)[0] is None)
check("popd 뒤 커밋은 판정 불가", unsure(r("pushd /tmp; popd; git commit -m x", cwd=ISSUE_TREE, issue=77)))
check("cd - 뒤 커밋은 판정 불가", unsure(r("cd - && git commit -m x", cwd=ISSUE_TREE, issue=77)))
check("cd $X 뒤 상대 rm 은 판정 불가", unsure(r("cd $X && rm a.txt", cwd="/tmp")))
check("위치 몰라도 git status 는 통과", r("cd - && git status", cwd="/tmp")[0] is None)
check("K4 글롭이 AgentTest 쪽이면 판정 불가", unsure(r("rm /home/sim/AgentT*/README.md", cwd="/tmp")))
check("홈 글롭 쓰기도 판정 불가", unsure(r("rm -f /home/sim/*.md", cwd="/tmp")))
check("/tmp 글롭 쓰기는 통과", r("rm -f /tmp/*.log", cwd="/tmp")[0] is None)
check("변수 쓰기 대상은 판정 불가", unsure(r("echo x > $OUT", cwd="/tmp")))
check("$$ 임시 파일은 통과", r("echo x > /tmp/out_$$.txt", cwd="/tmp")[0] is None)
check("$HOME/AgentTest 는 확정 차단", r("touch $HOME/AgentTest/x")[1] == G.REASON["agenttest"])
check("중괄호 확장 AgentTest 쪽은 판정 불가", unsure(r("rm /home/sim/{AgentTest,x}/a", cwd="/tmp")))
check("K7 cd 의 리다이렉트도 검사", r("cd /tmp > /home/sim/CLAUDE.md")[1] == G.REASON["claude_md"])
check("K8 명령 치환 안 쓰기는 판정 불가", unsure(r("echo $(touch /home/sim/AgentTest/x.py)", cwd="/tmp")))
check("백틱 치환 안 쓰기도 판정 불가", unsure(r("echo `rm -f /tmp/x`", cwd="/tmp")))
check("큰따옴표 안 치환도 본다", unsure(r('echo "$(git push origin main)"', cwd="/tmp")))
check("작은따옴표 안은 치환이 아니다", r("echo '$(touch /home/sim/AgentTest/x)'", cwd="/tmp")[0] is None)
check("읽기 치환은 통과", r("echo $(git rev-parse HEAD) $(date)", cwd="/tmp")[0] is None)
check("커밋 메시지 heredoc 치환은 통과", r("git commit -m \"$(cat <<'EOF'\nfix: x\nEOF\n)\"", cwd=ISSUE_TREE, issue=77)[0] is None)
check("GIT_DIR= 커밋은 판정 불가", unsure(r("GIT_DIR=/home/sim/ax-cluster/.git git commit -m x", cwd=ISSUE_TREE, issue=77)))
check("env GIT_WORK_TREE= 커밋은 판정 불가", unsure(r("env GIT_WORK_TREE=/x git commit -m x", cwd=ISSUE_TREE, issue=77)))
check("export GIT_DIR 뒤 커밋은 판정 불가", unsure(r("export GIT_DIR=/x; git commit -m x", cwd=ISSUE_TREE, issue=77)))
check("--git-dir·--work-tree 커밋은 판정 불가",
      unsure(r(f"git --git-dir=/home/sim/ax-cluster/.git --work-tree={ISSUE_TREE} commit -m x", cwd=ISSUE_TREE, issue=77)))
check("-c core.worktree 커밋은 판정 불가", unsure(r("git -c core.worktree=/x commit -m x", cwd=ISSUE_TREE, issue=77)))
check("--git-dir 뒤 reset --hard 는 판정 불가 사유", unsure(r("git --git-dir=/x/.git reset --hard HEAD", cwd=ISSUE_TREE, issue=77)))
check("GIT_DIR 있어도 git log 는 통과", r("GIT_DIR=/x git log -1")[0] is None)
check("<< 의 들여쓴 종료 문자열은 본문", r("cat <<EOF\n  EOF\nrm ~/AgentTest/x\nEOF", cwd="/tmp")[0] is None)
check("<<- 는 탭을 떼고 끝난다", r("cat <<-EOF\n\tEOF\nrm ~/AgentTest/x", cwd="/tmp")[1] == G.REASON["agenttest"])
check("해석 실패 + 쓰기 명령은 판정 불가", unsure(r("echo 'x; rm a", cwd="/tmp")))
check("해석 실패 + 읽기는 통과", r("ls 'x", cwd="/tmp")[0] is None)
check("split_ops 연산자", [s["op"] for s in G.split_ops("a; b && c || d | e & f")] == [None, ";", "&&", "||", "|", "&"])

# push 허용 목록 (#1339 T2) — 실제 git 저장소에서 목적지를 푼다. Gitea(192.168.0.57)만 통과
import subprocess as _sp
import tempfile as _tf
_tmp = tmpdir(prefix="guard_push_")
_sp.run(["git", "init", "-q", "-b", "issue/77", _tmp], check=True)
for _k, _v in (("remote.origin.url", "gitea@192.168.0.57:Sim/ax-cluster.git"),
               ("remote.github.url", "https://github.com/SimSeoWon/ax-cluster.git"),
               ("remote.github.pushurl", "DISABLED-github-is-a-gitea-push-mirror"),
               ("remote.node.url", "sim@192.168.0.43:ax-cluster"),
               ("remote.both.url", "gitea@192.168.0.57:Sim/x.git")):
    _sp.run(["git", "-C", _tmp, "config", _k, _v], check=True)
_sp.run(["git", "-C", _tmp, "config", "--add", "remote.both.pushurl", "gitea@192.168.0.57:Sim/x.git"], check=True)
_sp.run(["git", "-C", _tmp, "config", "--add", "remote.both.pushurl", "git@github.com:x/y.git"], check=True)


def p(cmd, issue=77):
    return G.judge_bash(cmd, _tmp, issue, staged_key=lambda *a: False, approved=lambda kind, *a: False)


def tree77(where, issue):
    return True


_orig_in = G._in_issue_tree
G._in_issue_tree = tree77
try:
    check("push_dests origin = Gitea", G.push_dests(_tmp, ["origin", "x"]) == ["gitea@192.168.0.57:Sim/ax-cluster.git"])
    check("origin push 통과(실제 저장소)", p("git push origin issue/77")[0] is None)
    check("K1 -c pushurl GitHub 덮어쓰기 차단",
          "Gitea" in p("git -c remote.origin.pushurl=git@github.com:x/y.git push origin issue/77")[1])
    check("K2 node(.43) push 차단", "Gitea" in p("git push node issue/77")[1])
    check("pushurl 이 막힌 github 도 차단", "Gitea" in p("git push github issue/77")[1])
    check("pushurl 여럿 중 하나라도 밖이면 차단", "Gitea" in p("git push both issue/77")[1])
    check("URL 직접 push 차단", "Gitea" in p("git push https://github.com/x/y.git issue/77")[1])
    check("URL 직접 Gitea 통과", p("git push gitea@192.168.0.57:Sim/ax-cluster.git issue/77")[0] is None)
    check("기본 원격(origin) push 통과", p("git push")[0] is None)
    _sp.run(["git", "-C", _tmp, "config", "remote.pushDefault", "node"], check=True)
    check("remote.pushDefault=node 기본 push 차단", "Gitea" in p("git push")[1])
    _sp.run(["git", "-C", _tmp, "config", "branch.issue/77.pushRemote", "origin"], check=True)
    check("branch.pushRemote 가 pushDefault 보다 앞선다", p("git push")[0] is None)
    check("-c remote.pushDefault 도 반영", "Gitea" in p("git -c branch.issue/77.pushRemote=node push")[1])
    check("없는 원격은 판정 불가", unsure(p("git push nowhere issue/77")))
    check("--repo=node 차단", "Gitea" in p("git push --repo=node")[1])
    _sp.run(["git", "-C", _tmp, "config", "url.git@github.com:.pushInsteadOf", "gitea@192.168.0.57:"], check=True)
    check("pushInsteadOf 반영(원격 이름)", "Gitea" in p("git push origin issue/77")[1])
    check("pushInsteadOf 있으면 URL 인수는 판정 불가",
          unsure(p("git push gitea@192.168.0.57:Sim/ax-cluster.git issue/77")))
finally:
    G._in_issue_tree = _orig_in
check("worktree 사본도 운영 저장소를 가리킨다", G.REPO.name != "1339" and G.ISSUES.name == ".ax-issues"
      and G.REPO.parent.name != ".ax-issues")
check("url_host scp·ssh·https", [G.url_host(u) for u in ("gitea@192.168.0.57:a/b.git", "ssh://gitea@192.168.0.57:22/a",
                                                         "https://u:p@github.com/x", "/srv/repo.git")]
      == ["192.168.0.57", "192.168.0.57", "github.com", ""])
check("사유에 자격증명을 싣지 않는다", "p@" not in G._redact("https://u:p@github.com/x"))

# 정밀 대상·옵션 (#1339 T3)
AT_REASON = G.REASON["agenttest"]
CM_REASON = G.REASON["claude_md"]
check("K5 cp -t AgentTest 차단", r("cp -t /home/sim/AgentTest /tmp/x.py", cwd="/tmp")[1] == AT_REASON)
check("cp --target-directory= 차단", r("cp --target-directory=/home/sim/AgentTest /tmp/x.py", cwd="/tmp")[1] == AT_REASON)
check("install -tDIR 차단", r("install -t/home/sim/AgentTest /tmp/x.py", cwd="/tmp")[1] == AT_REASON)
check("mv -t AgentTest 차단", r("mv -t /home/sim/AgentTest /tmp/x.py", cwd="/tmp")[1] == AT_REASON)
check("ln -t AgentTest 차단", r("ln -s -t /home/sim/AgentTest /tmp/x.py", cwd="/tmp")[1] == AT_REASON)
check("cp -t /tmp AgentTest 원본 읽기는 통과", r("cp -t /tmp /home/sim/AgentTest/README.md", cwd="/tmp")[0] is None)
check("K6 sed -ni ~/CLAUDE.md 차단", r("sed -ni 's/a/b/p' /home/sim/CLAUDE.md", cwd="/tmp")[1] == CM_REASON)
check("sed -Ei.bak 차단", r("sed -Ei.bak 's/a/b/' /home/sim/CLAUDE.md", cwd="/tmp")[1] == CM_REASON)
check("sed -n 's/i/x/p' 읽기는 통과", r("sed -n 's/i/x/p' /home/sim/CLAUDE.md", cwd="/tmp")[0] is None)
check("sed -e 의 i 는 옵션이 아니다", r("sed -es/i/x/ /home/sim/CLAUDE.md", cwd="/tmp")[0] is None)
check("K9 //home 접두도 차단", r("rm //home/sim/AgentTest/x.py", cwd="/tmp")[1] == AT_REASON)
_link = tmpdir(prefix="guard_link_") + "/at"
os.symlink("/home/sim/AgentTest", _link)
check("링크 너머 AgentTest 차단", r(f"touch {_link}/x.py", cwd="/tmp")[1] == AT_REASON)
os.unlink(_link)
check("K10 systemctl --host 값 옵션 건너뜀", r("systemctl --host localhost restart ax-broker", cwd="/tmp")[1] == G.REASON["systemctl"])
check("systemctl -M x restart ax- 차단", r("systemctl -M x restart ax-projects", cwd="/tmp")[1] == G.REASON["systemctl"])
check("sudo -n systemctl --host 통과", r("sudo -n systemctl --host localhost restart ax-broker", cwd="/tmp")[0] is None)
check("K11 wget --method DELETE 차단", r("wget --method DELETE http://192.168.0.57:8080/issues/1.json", cwd="/tmp")[1] == G.REASON["redmine"])
check("wget -d 읽기는 통과", r("wget -d -qO- http://192.168.0.57:8080/issues/1.json", cwd="/tmp")[0] is None)
check("curl -Ffield 차단", r("curl -Ffile=@x http://192.168.0.57:8080/uploads.json", cwd="/tmp")[1] == G.REASON["redmine"])
check("curl -Tfile 차단", r("curl -Tx http://192.168.0.57:8080/uploads.json", cwd="/tmp")[1] == G.REASON["redmine"])
check("curl -sXPUT 묶음 차단", r("curl -sXPUT http://192.168.0.57:8080/issues/1.json", cwd="/tmp")[1] == G.REASON["redmine"])
check("curl -H 'X-Redmine-API-Key;' 차단",
      r("curl -H 'X-Redmine-API-Key;' http://192.168.0.57:8080/issues.json", cwd="/tmp")[1] == G.REASON["redmine"])
check("curl -sS 읽기는 통과", r("curl -sS http://192.168.0.57:8080/issues/1.json", cwd="/tmp")[0] is None)
check("}>파일 붙은 리다이렉트 차단", r("{ echo x; }>/home/sim/CLAUDE.md", cwd="/tmp")[1] == CM_REASON)
check(">& 파일은 쓰기", r("echo x >& /home/sim/CLAUDE.md", cwd="/tmp")[1] == CM_REASON)
check("2>&1 은 복제", r("ls 2>&1", cwd="/tmp")[0] is None)
check("&>> 리다이렉트 차단", r("echo x &>> /home/sim/AgentTest/a", cwd="/tmp")[1] == AT_REASON)

# API 키 검사 (#1336 T3) — 실제 임시 git 저장소로: -am · 경로 커밋 · 삭제 키 · 조회 실패
def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


FAKE = "api_key = " + "ab" * 20                    # 키 모양만 — 검사 파일 자체가 키 검사에 걸리지 않게 실행 중에 만든다
with tempfile.TemporaryDirectory() as d:
    repo = Path(d) / "r"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "t@t")
    git(repo, "config", "user.name", "t")
    (repo / "a.txt").write_text("x\n", encoding="utf-8")
    git(repo, "add", "a.txt")
    git(repo, "commit", "-qm", "init")
    check("키: 변경 없음 → 통과", G.commit_key_check(str(repo), ["-m", "x"]) == "")
    (repo / "a.txt").write_text("x\n" + FAKE + "\n", encoding="utf-8")
    check("키: 스테이징 밖 키 + 일반 커밋 → 통과(안 들어간다)", G.commit_key_check(str(repo), ["-m", "x"]) == "")
    check("키: 스테이징 밖 키 + commit -am → 차단", G.commit_key_check(str(repo), ["-am", "x"]) == "key")
    check("키: 스테이징 밖 키 + 경로 커밋 → 차단", G.commit_key_check(str(repo), ["-m", "x", "a.txt"]) == "key")
    git(repo, "add", "a.txt")
    check("키: 스테이징된 키 → 차단", G.commit_key_check(str(repo), ["-m", "x"]) == "key")
    git(repo, "commit", "-qm", "leak")
    (repo / "a.txt").write_text("x\n", encoding="utf-8")
    git(repo, "add", "a.txt")
    check("키: 키를 지우는 커밋 → 통과(삭제 줄은 안 본다)", G.commit_key_check(str(repo), ["-m", "x"]) == "")
    check("키: 저장소 아님 → 조회 실패", G.commit_key_check(d, ["-m", "x"]) == "fail")
    d2 = b("git commit -m x", cwd=ISSUE_TREE, issue=77, key="fail")
    check("키: 조회 실패면 커밋 차단", d2 == "deny")
    check("키: 실제 judge — 저장소 아닌 곳은 worktree 사유 먼저", G.judge_bash("git commit -m x", d, None)[1].startswith("git commit"))
check("제한 시간: git 조회 둘 합 < 훅 10초", 2 * G.GIT_TIMEOUT < 10)

# 장부 판정 (#1336) — 승인 대상 칸(approves) · 객관식 Y/N · 같은 세션 · 10분 · 최신 답
TMP = tempfile.TemporaryDirectory()                 # R1080-4 — 검사가 끝나면 지운다


def ledger(qs, raw=None):
    p = Path(TMP.name) / f"ledger{len(list(Path(TMP.name).iterdir()))}.json"
    p.write_text(raw if raw is not None else json.dumps({"questions": qs}, ensure_ascii=False), encoding="utf-8")
    return str(p)


NOW = datetime(2026, 12, 19, 14, 0, tzinfo=timezone.utc)
AT = (NOW - timedelta(minutes=3)).isoformat()
LATER = (NOW - timedelta(minutes=1)).isoformat()
OLD = (NOW - timedelta(minutes=30)).isoformat()
SC = {"repo": "/srv/guard-r", "branch": "main", "gitdir": "/srv/guard-r/.git"}
Q = {"session": "s1", "action": "confirm", "pick": 1, "answered_at": AT, "approves": ["commit"],
     "question": "커밋할까요? 1. Y 2. N", "scope": SC, "id": "q1"}
check("장부: 3분 전 커밋 Y → 통과", G.chat_approved("s1", "commit", ledger([Q]), NOW, SC))
check("장부: 다른 세션 → 거절", not G.chat_approved("s2", "commit", ledger([Q]), NOW, SC))
check("장부: 30분 전 → 거절", not G.chat_approved("s1", "commit", ledger([{**Q, "answered_at": OLD}]), NOW, SC))
check("장부: followup → 거절", not G.chat_approved("s1", "commit", ledger([{**Q, "action": "followup", "pick": 0}]), NOW, SC))
check("장부: N(stop) → 거절", not G.chat_approved("s1", "commit", ledger([{**Q, "action": "stop", "pick": 2}]), NOW, SC))
check("장부: 승인 대상 칸 없는 질문은 문장에 커밋이 있어도 거절",
      not G.chat_approved("s1", "commit", ledger([{k: v for k, v in Q.items() if k != "approves"}]), NOW, SC))
check("장부: 커밋 Y 로 push 는 안 풀림", not G.chat_approved("s1", "push", ledger([Q]), NOW, SC))
check("장부: commit·push 함께 실은 Y 는 push 도", G.chat_approved("s1", "push", ledger([{**Q, "approves": ["commit", "push"]}]), NOW, SC))
check("장부: rebase Y 로 reset 안 풀림", not G.chat_approved("s1", "reset", ledger([{**Q, "approves": ["rebase"]}]), NOW, SC))
check("장부: 나중 N 이면 앞선 Y 무효",
      not G.chat_approved("s1", "commit", ledger([Q, {**Q, "action": "stop", "pick": 2, "answered_at": LATER}]), NOW, SC))
check("장부: 다른 작업의 나중 답은 영향 없음",
      G.chat_approved("s1", "commit", ledger([Q, {**Q, "approves": ["push"], "action": "stop", "pick": 2,
                                                 "answered_at": LATER}]), NOW, SC))
check("장부: 모르는 종류 → 거절", not G.chat_approved("s1", "destructive", ledger([Q]), NOW, SC))
check("장부: 세션 없음 → 거절", not G.chat_approved("", "commit", ledger([Q]), NOW, SC))
# 승인 범위·형식 (#1339 T5)
check("범위: 다른 저장소 → 거절", not G.chat_approved("s1", "commit", ledger([Q]), NOW, {**SC, "repo": "/srv/other"}))
check("범위: 다른 브랜치 → 거절", not G.chat_approved("s1", "commit", ledger([Q]), NOW, {**SC, "branch": "x"}))
check("범위: 실행 대상 못 풂 → 거절", not G.chat_approved("s1", "commit", ledger([Q]), NOW, None))
check("범위: 칸 없는 옛 승인 → 거절",
      not G.chat_approved("s1", "commit", ledger([{k: v for k, v in Q.items() if k != "scope"}]), NOW, SC))
check("범위: 다른 저장소의 나중 N 은 영향 없음",
      G.chat_approved("s1", "commit", ledger([Q, {**Q, "scope": {**SC, "repo": "/srv/o"}, "action": "stop", "pick": 2,
                                                 "answered_at": LATER}]), NOW, SC))
check("R1091-2 나중 N 의 시각 형식 오류 → 거절",
      not G.chat_approved("s1", "commit", ledger([Q, {**Q, "action": "stop", "pick": 2, "answered_at": "어제"}]), NOW, SC))
check("R1091-3 pick=true → 거절", not G.chat_approved("s1", "commit", ledger([{**Q, "pick": True}]), NOW, SC))
check("R1091-3 approves 원소 형식 오류 → 거절",
      not G.chat_approved("s1", "commit", ledger([{**Q, "approves": ["commit", 123]}]), NOW, SC))
UQ = {**Q, "approves": ["unresolved"], "scope": {"command": "rm $X"}, "id": "u1"}
check("unresolved: 같은 원문 → 승인", G.chat_approved("s1", "unresolved", ledger([UQ]), NOW, {"command": "rm $X"}))
check("unresolved: 다른 원문 → 거절", not G.chat_approved("s1", "unresolved", ledger([UQ]), NOW, {"command": "rm $Y"}))
_ul = ledger([UQ])
check("unresolved: 소비 기록", G.consume(_ul, "u1")
      and [u["id"] for u in json.loads(Path(_ul).read_text())["guard_consumed"]] == ["u1"])
check("unresolved: 소비 뒤 → 거절", not G.chat_approved("s1", "unresolved", _ul, NOW, {"command": "rm $X"}))
check("unresolved 승인으로 commit 은 안 풀림", not G.chat_approved("s1", "commit", ledger([UQ]), NOW, SC))
# 승인 (#1343 T2) — R1121-24·25·26·27·28·44 · 검사 53·54·55
_open = {k: v for k, v in Q.items() if k not in ("answered_at", "action", "pick")}
check("R1121-24 답 흔적 있는 빈 시각의 나중 N → 거절",
      not G.chat_approved("s1", "commit", ledger([Q, {**Q, "answered_at": "", "action": "stop", "pick": 2,
                                                     "status": "answered"}]), NOW, SC))
check("answered_at None 인 나중 기록도 거절",
      not G.chat_approved("s1", "commit", ledger([Q, {**Q, "answered_at": None, "status": "stopped"}]), NOW, SC))
check("아직 답 없는 나중 질문은 앞 Y 를 막지 않는다",
      G.chat_approved("s1", "commit", ledger([Q, {**_open, "status": "open", "id": "q2"}]), NOW, SC))
check("R1121-28 unresolved+commit 조합 기록 → unresolved 거절",
      not G.chat_approved("s1", "unresolved", ledger([{**UQ, "approves": ["unresolved", "commit"]}]), NOW,
                          {"command": "rm $X"}))
check("R1121-27 등록 때 gitdir 와 다르면 거절",
      not G.chat_approved("s1", "commit", ledger([Q]), NOW, {**SC, "gitdir": "/srv/other/.git"}))
check("gitdir 없는 옛 기록은 거절",
      not G.chat_approved("s1", "commit", ledger([{**Q, "scope": {"repo": "/srv/guard-r", "branch": "main"}}]), NOW, SC))
BQ = {**Q, "approves": ["branch-delete"], "scope": {**SC, "refs": ["foo"]}}
check("R1121-25 승인한 참조 삭제 → 통과", G.chat_approved("s1", "branch-delete", ledger([BQ]), NOW, {**SC, "refs": ["foo"]}))
check("다른 참조 삭제 → 거절", not G.chat_approved("s1", "branch-delete", ledger([BQ]), NOW, {**SC, "refs": ["bar"]}))
check("승인한 것보다 많이 지우면 거절",
      not G.chat_approved("s1", "branch-delete", ledger([BQ]), NOW, {**SC, "refs": ["foo", "bar"]}))
check("refs/heads/ 접두는 같은 참조", G.chat_approved("s1", "branch-delete", ledger([BQ]), NOW, {**SC, "refs": ["refs/heads/foo"]}))
check("refs 없는 branch-delete 승인 → 거절",
      not G.chat_approved("s1", "branch-delete", ledger([{**BQ, "scope": SC}]), NOW, {**SC, "refs": ["foo"]}))
check("target_refs 표", [G.target_refs(v, a) for v, a in (
    ("branch", ["-D", "foo", "bar"]), ("tag", ["-d", "v1"]), ("push", ["origin", "+main:dst"]), ("push", ["origin", ":old"]),
    ("push", ["--force", "origin"]), ("push", ["--mirror", "origin"]), ("push", ["--force", "origin", "x"]))]
      == [["foo", "bar"], ["v1"], ["dst"], ["old"], None, None, ["x"]])
check("refspec 없는 강제 push 는 판정 불가", unsure(r("git push --force origin", cwd=ISSUE_TREE, issue=77, ok=("force",))))
check("refspec 있는 강제 push 는 승인으로 통과", r("git push --force origin x", cwd=ISSUE_TREE, issue=77, ok=("force",))[0] is None)
_seen = []
G.judge_bash("git branch -D foo", ISSUE_TREE, 77, approved=lambda kind, *a: _seen.append((kind, a)) or False)
check("branch-delete 판정은 대상 참조를 승인 조회에 싣는다", _seen and _seen[0][0] == "branch-delete" and _seen[0][1][-1] == ["foo"],
      str(_seen))
_g = tmpdir(prefix="guard_scope_")
_sp.run(["git", "init", "-q", "-b", "main", _g], check=True)
_gs = G.git_scope(_g)
check("git_scope 에 gitdir", _gs == {"repo": os.path.realpath(_g), "gitdir": os.path.realpath(_g + "/.git"), "branch": "main"},
      str(_gs))
_orig_run = G.subprocess.run


def _sym_fail(cmd, *a, **k):
    if "symbolic-ref" in cmd:
        return subprocess.CompletedProcess(cmd, 128, "", "fatal")
    return _orig_run(cmd, *a, **k)


G.subprocess.run = _sym_fail
try:
    check("R1121-26 브랜치 조회 실패 → 범위 없음(detached 와 다르다)", G.git_scope(_g) is None)
finally:
    G.subprocess.run = _orig_run
Path(_g, "f").write_text("x", encoding="utf-8")
for _c in (["add", "f"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x"], ["checkout", "-q", "--detach"]):
    _sp.run(["git", "-C", _g] + _c, check=True)
check("detached HEAD 는 branch HEAD", (G.git_scope(_g) or {}).get("branch") == "HEAD")
_now = datetime.now(timezone.utc)
_cl = ledger([], raw=json.dumps({"questions": [], "guard_consumed": [{"id": "first", "at": _now.isoformat()}]}))
for _i in range(301):
    G.consume(_cl, f"x{_i}", now=_now)
check("R1121-44 유효 시간 안의 소비 기록은 301건 뒤에도 남는다",
      "first" in G._consumed_ids(json.loads(Path(_cl).read_text())))
_old = (_now - timedelta(seconds=G.APPROVAL_SEC + 60)).isoformat()
_cl = ledger([], raw=json.dumps({"questions": [], "guard_consumed": [{"id": "old", "at": _old}, "legacy"]}))
G.consume(_cl, "new", now=_now)
check("만료된 소비 기록만 지운다", G._consumed_ids(json.loads(Path(_cl).read_text())) == {"legacy", "new"})
import threading as _th
_uq = {**UQ, "answered_at": _now.isoformat(), "id": "race"}
_rl = ledger([_uq])
_bar, _won = _th.Barrier(8), []


def _race():
    _bar.wait()
    if G.take_unresolved(_rl, "s1", "rm $X"):
        _won.append(1)


_ts = [_th.Thread(target=_race) for _ in range(8)]
for _t in _ts:
    _t.start()
for _t in _ts:
    _t.join()
check("R1121-53 같은 승인을 동시에 8번 써도 한 번만 통과", len(_won) == 1, str(len(_won)))
check("소비 뒤 take_unresolved 는 None", G.take_unresolved(_rl, "s1", "rm $X") is None)
# 장부 쓰기 (#1343 T3) — R1121-30·31
import fcntl as _fc
import time as _tm
_ll = ledger([])
with open(Path(_ll).parent / G.LEDGER_LOCK, "a+") as _held:
    _fc.flock(_held, _fc.LOCK_EX)
    G.start_budget(1)
    _t0 = _tm.monotonic()
    try:
        _ok = G.consume(_ll, "z")
    finally:
        GL._DEADLINE = None
    check("R1121-30 장부 잠금 경합 → 예산 안에 False", _ok is False and _tm.monotonic() - _t0 < 2.5,
          f"{_ok} {_tm.monotonic() - _t0:.2f}s")
_miss = Path(tmpdir(prefix="guard_miss_")) / "interview_ledger.json"
check("R1121-31 장부가 없어도 실패 기록을 남긴다", G.record_failure(_miss, "s", "Bash", RuntimeError("x"))
      and json.loads(_miss.read_text())["guard_failures"][0]["session"] == "s")
_bad = ledger(None, raw="{broken")
check("깨진 장부는 덮어쓰지 않는다", G.record_failure(_bad, "s", "Bash", RuntimeError("x")) is False
      and Path(_bad).read_text() == "{broken")
check("장부: 파일 없음 → 거절", not G.chat_approved("s1", "commit", "/nonexistent/x.json", NOW))
# 형식 오류 내성 (R1080-2 · R1081-18 · R1083-3) — 예외 없이 「없음」으로
check("장부: 최상위 리스트 → 거절(예외 없음)", not G.chat_approved("s1", "commit", ledger(None, raw="[1, 2]"), NOW))
check("장부: questions 에 비객체 섞임 → 나머지로 판정", G.chat_approved("s1", "commit", ledger(["x", 3, Q]), NOW, SC))
check("장부: questions 가 문자열 → 거절", not G.chat_approved("s1", "commit", ledger(None, raw='{"questions": "x"}'), NOW))
check("잠금: 최상위 리스트 → 활성 없음", G._active_issue(ledger(None, raw="[1]")) is None)
check("잠금: active 가 문자열 → 활성 없음", G._active_issue(ledger(None, raw='{"active": "x"}')) is None)
check("잠금: 정상 → 일감 번호", G._active_issue(ledger(None, raw='{"active": {"issue_id": 77, "state": "active"}}')) == 77)
# 실경로 — 주입 없이 저장소 루트의 장부·잠금·worktree 루트를 가리키는가 (#1331 C2 실측 실패)
ROOT = Path(__file__).resolve().parents[1]
if ROOT.parent.name == ".ax-issues":                    # 일감 worktree 에서 돌면 운영 저장소가 기준(#1339)
    ROOT = ROOT.parent.parent
check("실경로: REPO = 저장소 루트", G.REPO == ROOT, str(G.REPO))
check("실경로: 장부 = AXCluster/interview_ledger.json", G.LEDGER == ROOT / "AXCluster" / "interview_ledger.json", str(G.LEDGER))
check("실경로: 잠금 = AXCluster/issue_lock.json", G.LOCK == ROOT / "AXCluster" / "issue_lock.json", str(G.LOCK))
check("실경로: worktree 루트 = .ax-issues", G.ISSUES == ROOT / ".ax-issues", str(G.ISSUES))
# Write/Edit
check("Write AgentTest 차단", G.judge("Write", {"file_path": "/home/sim/AgentTest/x.py"}, "")[0] == "deny")
check("Edit ~/CLAUDE.md 차단", G.judge("Edit", {"file_path": "/home/sim/CLAUDE.md"}, "")[0] == "deny")
check("Edit 저장소 파일 통과", G.judge("Edit", {"file_path": "/home/sim/ax-cluster/x.py"}, "")[0] is None)
check("Read 통과", G.judge("Read", {"file_path": "/home/sim/AgentTest/x.py"}, "")[0] is None)
# D2 (#1336) — 같은 대상을 가리키는 다른 표기
check("Write ~/AgentTest 차단", G.judge("Write", {"file_path": "~/AgentTest/x.py"}, "")[0] == "deny")
check("Write /home/sim/./AgentTest 차단", G.judge("Write", {"file_path": "/home/sim/./AgentTest/x.py"}, "")[0] == "deny")
check("Edit ../CLAUDE.md 차단", G.judge("Edit", {"file_path": "/home/sim/ax-cluster/../CLAUDE.md"}, "")[0] == "deny")
check("Edit 상대 경로 CLAUDE.md(cwd 홈) 차단", G.judge("Edit", {"file_path": "CLAUDE.md"}, "/home/sim")[0] == "deny")
check("Edit 저장소 CLAUDE.md 는 통과", G.judge("Edit", {"file_path": "CLAUDE.md"}, "/home/sim/ax-cluster")[0] is None)
check("Write AgentTestX(다른 폴더) 통과", G.judge("Write", {"file_path": "/home/sim/AgentTestX/a"}, "")[0] is None)


# 실패 처리·시간 예산 (#1339 T6)
import io as _io
_deep = ledger(None, raw="[" * 200000 + "]" * 200000)
check("R1091-4 깊은 중첩 JSON → 데이터 없음(예외 없음)", G._load(_deep) is None)
check("깊은 중첩 장부여도 AgentTest 규칙은 산다",
      G.judge_bash("rm /home/sim/AgentTest/x", "/tmp", None, approved=lambda kind, *a: G.chat_approved("s", kind, _deep))[0]
      == "deny")
_bin = tmpdir(prefix="guard_bin_")
_sp.run(["git", "init", "-q", _bin], check=True)
Path(_bin, "b.dat").write_bytes(b"\xff\xfe api_key=" + b"a" * 40 + b"\n")
_sp.run(["git", "-C", _bin, "add", "b.dat"], check=True)
try:
    _got = G._staged_has_key(_bin, [])
    check("R1092-5 비 UTF-8 diff 도 예외 없이 판정 — 키를 잡는다(R1121-60)", _got == "key", repr(_got))
except Exception as _e:                                 # noqa: BLE001
    check("R1092-5 비 UTF-8 diff 도 예외 없이 판정", False, repr(_e))
G.start_budget(0)
try:
    check("R1097-31 시간 예산 소진 → push 판정 불가", unsure(p("git push origin issue/77")))
finally:
    GL._DEADLINE = None
G.start_budget(5)
check("예산 안에서는 조회 제한이 GIT_TIMEOUT 이하", 0 < G._timeout() <= G.GIT_TIMEOUT)
GL._DEADLINE = None
_orig_rf = G._rule_files
G._rule_files = lambda *a, **k: 1 / 0
try:
    _res = r("touch /tmp/x", cwd="/tmp")
    check("규칙 안 예외 → 그 명령 판정 불가", unsure(_res) and "ZeroDivisionError" in _res[1], str(_res))
finally:
    G._rule_files = _orig_rf
_fl = Path(tmpdir(prefix="guard_fail_")) / "interview_ledger.json"
_fl.write_text(json.dumps({"schema": 1, "questions": [], "prompts": []}), encoding="utf-8")
_orig_judge, _orig_in_ = G.judge, sys.stdin
G.judge = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
sys.stdin = _io.StringIO(json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}, "session_id": "sx"}))
_err = _io.StringIO()
_orig_err, sys.stderr = sys.stderr, _err
try:
    _rc = G.main(["--ledger", str(_fl), "--lock", str(_fl.parent / "none.json")])
finally:
    G.judge, sys.stdin, sys.stderr = _orig_judge, _orig_in_, _orig_err
    GL._DEADLINE = None                                  # R1121-66 — main 이 잡은 예산을 뒤 검사에 남기지 않는다
_gf = json.loads(_fl.read_text(encoding="utf-8")).get("guard_failures") or []
check("최상위 예외 → 통과(rc 0)·stderr", _rc == 0 and "판정 실패 — 통과" in _err.getvalue(), _err.getvalue())
check("최상위 예외 → 장부 guard_failures 기록(failures 아님)",
      len(_gf) == 1 and _gf[0]["session"] == "sx" and "RuntimeError" in _gf[0]["error"]
      and "failures" not in json.loads(_fl.read_text(encoding="utf-8")), str(_gf))


# API 키 검사 — 실제 커밋 결과 기준 (#1339 T7)
KEY = "api_key = " + "a" * 40 + "\n"


def krepo():
    d = tmpdir(prefix="guard_key_")
    for c in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
        _sp.run(["git", "-C", d] + c, check=True)
    for n in ("a.txt", "b.txt"):
        Path(d, n).write_text("x\n", encoding="utf-8")
    _sp.run(["git", "-C", d, "add", "."], check=True)
    _sp.run(["git", "-C", d, "commit", "-qm", "init"], check=True)
    return d


def kc(d, *args):
    return G.commit_key_check(d, list(args))


_k = krepo()
Path(_k, "b.txt").write_text(KEY, encoding="utf-8")
_sp.run(["git", "-C", _k, "add", "b.txt"], check=True)
Path(_k, "a.txt").write_text("y\n", encoding="utf-8")
check("R1092-1 --include 는 기존 스테이징의 키도 본다", kc(_k, "--include", "a.txt", "-m", "x") == "key")
check("-i 짧은 옵션도 같다", kc(_k, "-i", "-m", "x", "a.txt") == "key")
check("경로 커밋(--only)은 다른 파일 스테이징을 안 넣는다", kc(_k, "-m", "x", "a.txt") == "")
_k = krepo()
Path(_k, "b.txt").write_text(KEY, encoding="utf-8")
_sp.run(["git", "-C", _k, "add", "b.txt"], check=True)
Path(_k, "b.txt").write_text("x\n", encoding="utf-8")
check("R1092-2 스테이징 뒤 작업 트리에서 지운 키 — commit -am 은 통과", kc(_k, "-am", "x") == "")
check("같은 상태 그냥 commit 은 키", kc(_k, "-m", "x") == "key")
_k = krepo()
Path(_k, "a.txt").write_text(KEY, encoding="utf-8")
check("스테이징 안 한 키는 일반 커밋에 안 들어간다", kc(_k, "-m", "x") == "")
check("-a 면 들어간다", kc(_k, "-a", "-m", "x") == "key")
Path(_k, "paths.txt").write_text("a.txt\n", encoding="utf-8")
check("R1092-3 --pathspec-from-file 경로의 키", kc(_k, "--pathspec-from-file=paths.txt", "-m", "x") == "key")
Path(_k, "paths0").write_bytes(b"a.txt\0")
check("--pathspec-file-nul 도", kc(_k, "--pathspec-from-file", "paths0", "--pathspec-file-nul", "-m", "x") == "key")
check("--pathspec-from-file=- 는 판정 불가", kc(_k, "--pathspec-from-file=-", "-m", "x") == "unsure")
check("R1092-4 -p 는 판정 불가", kc(_k, "-p", "-m", "x") == "unsure")
check("--interactive 는 판정 불가", kc(_k, "--interactive") == "unsure")
check("-p 커밋은 판정 불가 사유로 막힌다",
      G._rule_git((_k, "commit", ["-p"]), None, G.commit_key_check, lambda kind, *a: True, None).startswith(G.UNSURE))
_k = krepo()
Path(_k, "a.txt").write_text("++" + KEY, encoding="utf-8")
_sp.run(["git", "-C", _k, "add", "a.txt"], check=True)
check("R1092-6 「+++」로 시작하는 추가 줄의 키(R1121-61 — 내용이 ++ 로 시작)", kc(_k, "-m", "x") == "key")
_k = krepo()
Path(_k, ".gitattributes").write_text("*.dat -diff\n", encoding="utf-8")
Path(_k, "k.dat").write_text(KEY, encoding="utf-8")
_sp.run(["git", "-C", _k, "add", "."], check=True)
check("R1097-30 -diff 속성 파일의 키도 본다", kc(_k, "-m", "x") == "key")
_k = krepo()
Path(_k, "u.bin").write_bytes(b"\xff\xfe\x00 binary\n")
_sp.run(["git", "-C", _k, "add", "."], check=True)
check("비 UTF-8 내용은 검사 실패가 아니다(바이트)", kc(_k, "-m", "x") == "")
_k = krepo()
Path(_k, "b.txt").write_text(KEY, encoding="utf-8")
_sp.run(["git", "-C", _k, "add", "b.txt"], check=True)
Path(_k, "a.txt").write_text("changed\n", encoding="utf-8")   # -a 가 임시 인덱스에 더할 추적 변경
_idx = Path(_k, ".git", "index")
_before = (_idx.read_bytes(), _sp.run(["git", "-C", _k, "ls-files", "-s", "-z"], capture_output=True, text=True).stdout)
kc(_k, "-am", "x")
check("검사는 진짜 인덱스를 바꾸지 않는다(R1121-67 — 인덱스 바이트·객체 ID)",
      (_idx.read_bytes(), _sp.run(["git", "-C", _k, "ls-files", "-s", "-z"], capture_output=True, text=True).stdout) == _before)
_e = tmpdir(prefix="guard_key0_")
_sp.run(["git", "init", "-q", _e], check=True)
Path(_e, "k.txt").write_text(KEY, encoding="utf-8")
_sp.run(["git", "-C", _e, "add", "."], check=True)
check("첫 커밋(HEAD 없음)도 키를 본다", kc(_e, "-m", "x") == "key")


# 검사 보강 (#1339 T8)
_lk = tmpdir(prefix="guard_lk_")
os.symlink("/home/sim/ax-cluster", _lk + "/l")
check("R1097-41 링크/.. 는 링크 대상의 부모 — AgentTest 차단", denied(f"rm {_lk}/l/../AgentTest/a", cwd="/tmp", why="AgentTest"))
check("// + .. 결합도 차단", denied("rm //home/sim/x/../AgentTest/a", cwd="/tmp", why="AgentTest"))
check("링크 따라 바깥이면 통과", r(f"rm {_lk}/l/../tmpfile", cwd="/tmp")[0] is None)
check("R1090-16 push 목적지 조회 실패(저장소 아님) → 판정 불가",
      unsure(G.judge_bash("git push origin x", "/tmp", None, approved=lambda kind, *a: True)))
check("R1090-16 push_dests 조회 실패는 None", G.push_dests(tmpdir(), ["origin", "x"]) is None)


# 가드 판정 (#1343 T1) — R1121-1·7·14·20·21·36 과 그 검사 요구 46·47·49·52
check("R1121-46 위치 몰라도(cd -) 절대 AgentTest rm 차단", r("cd -; rm /home/sim/AgentTest/x.py", cwd="/tmp")[1] == AT_REASON)
check("popd 뒤 절대 CLAUDE.md 쓰기 차단", r("popd; echo x > /home/sim/CLAUDE.md", cwd="/tmp")[1] == CM_REASON)
check("위치 몰라도 절대 /tmp 쓰기는 통과", r("cd -; rm /tmp/guard_x", cwd="/tmp")[0] is None)
check("위치 몰라도 상대 쓰기는 판정 불가", unsure(r("cd -; rm a.txt", cwd="/tmp")))
check("R1121-47 $RANDOM_PATH 는 안전 변수가 아니다", unsure(r("rm $RANDOM_PATH/a", cwd="/tmp")))
check("$PPID_DIR 도 판정 불가", unsure(r("echo x > $PPID_DIR/a", cwd="/tmp")))
check("$RANDOM·${RANDOM} 은 그대로 통과", r("echo x > /tmp/o_$RANDOM.txt; echo y > /tmp/o_${RANDOM}_b", cwd="/tmp")[0] is None)
check("R1121-52 -W ignore -c 백틱 차단", denied("python3 -W ignore -c 'print(\"`x`\")'", why="백틱"))
check("-X utf8 -c 백틱 차단", denied("python3 -X utf8 -c 'print(\"`x`\")'", why="백틱"))
check("-Wignore -c 붙인 값 백틱 차단", denied("python3 -Wignore -c 'print(\"`x`\")'", why="백틱"))
check("-uX dev -c 묶음 값 백틱 차단", denied("python3 -uX dev -c 'print(\"`x`\")'", why="백틱"))
check("-mcompileall 은 -c 가 아니다", b("python3 -mcompileall '`x`'") is None)
check("-m 모듈 뒤 -c 는 모듈 인수", b("python3 -m tool -c '`x`'") is None)
check("_py_inline 표", [G._py_inline(a) for a in (["-c", "x"], ["-Bc", "x"], ["-W", "ignore", "-c", "x"],
                                                  ["-mcompileall"], ["-Xdev", "x.py", "-c"], ["-m", "x", "-c"])]
      == [True, True, True, False, False, False])
_one = tmpdir(prefix="guard_one_")
_sp.run(["git", "init", "-q", "-b", "issue/77", _one], check=True)
_sp.run(["git", "-C", _one, "remote", "add", "gitea", "gitea@192.168.0.57:Sim/x.git"], check=True)
check("R1121-49 원격 하나(origin 아님) → 그 원격", G.push_dests(_one, []) == ["gitea@192.168.0.57:Sim/x.git"])
G._in_issue_tree = tree77
try:
    check("원격 하나 Gitea 기본 push 통과",
          G.judge_bash("git push", _one, 77, staged_key=lambda *a: False, approved=lambda kind, *a: False)[0] is None)
    _sp.run(["git", "-C", _one, "remote", "set-url", "gitea", "git@github.com:x/y.git"], check=True)
    check("원격 하나 GitHub 기본 push 차단",
          "Gitea" in G.judge_bash("git push", _one, 77, staged_key=lambda *a: False, approved=lambda kind, *a: False)[1])
    _sp.run(["git", "-C", _one, "remote", "add", "other", "gitea@192.168.0.57:Sim/y.git"], check=True)
    check("원격 둘·origin 없음 → 판정 불가",
          unsure(G.judge_bash("git push", _one, 77, staged_key=lambda *a: False, approved=lambda kind, *a: False)))
finally:
    G._in_issue_tree = _orig_in
_k = krepo()
Path(_k, "a.txt").write_text("y\n", encoding="utf-8")
Path(_k, "un.txt").write_text(KEY, encoding="utf-8")
check("R1121-36 경로 커밋(-- .)에 미추적 파일 키는 안 든다", kc(_k, "-m", "x", "--", ".") == "")
check("-i . 도 미추적 파일은 안 든다", kc(_k, "-i", "-m", "x", ".") == "")
Path(_k, "b.txt").write_text(KEY, encoding="utf-8")
check("추적 파일의 키는 경로 커밋(-- .)에서 잡힌다", kc(_k, "-m", "x", "--", ".") == "key")
_sp.run(["git", "-C", _k, "add", "-N", "un.txt"], check=True)
Path(_k, "b.txt").write_text("x\n", encoding="utf-8")
check("인덱스에 올린(-N) 새 파일의 키는 잡힌다", kc(_k, "-m", "x", "--", ".") == "key")

# #1361 R1151-3·R1152-3 — 경로 목록이 길어도 명령줄 인수 한도·제곱 비용에 걸리지 않는다:
# 평범한 경로는 ls-files 한 번 + 접두 일치, glob 이 섞이면 ARGS_CHUNK 바이트씩 나눠 git 에, 임시 인덱스는 update-index --stdin
import guard_git as GG          # noqa: E402
_k = krepo()
_names = [f"n{i:03d}_" + "y" * 60 + ".txt" for i in range(120)]
for _n in _names:
    Path(_k, _n).write_text("a\n", encoding="utf-8")
_sp.run(["git", "-C", _k, "add", "-A"], check=True)
_sp.run(["git", "-C", _k, "commit", "-qm", "many"], check=True)
Path(_k, "un2.txt").write_text(KEY, encoding="utf-8")
_calls, _orig_run, _old_chunk = [], GG.subprocess.run, getattr(GG, "ARGS_CHUNK", None)


def _rec(cmd, *a, **kw):
    if cmd[:1] == ["git"]:
        _calls.append((list(cmd), kw.get("input")))
    return _orig_run(cmd, *a, **kw)


def _ls(calls):
    return [c for c, _ in calls if "ls-files" in c]


GG.ARGS_CHUNK, GG.subprocess.run = 1024, _rec
try:
    _r_none = kc(_k, "-m", "x", "--", *_names, "un2.txt")
    _ls_plain = _ls(_calls)
    _upd = [(c, i) for c, i in _calls if "update-index" in c]
    _calls.clear()
    _r_glob = kc(_k, "-m", "x", "--", *_names, "un2.txt", "zz*")
    _ls_glob = _ls(_calls)
    Path(_k, _names[-1]).write_text(KEY, encoding="utf-8")
    _r_key = kc(_k, "-m", "x", "--", *_names, "un2.txt")
finally:
    GG.subprocess.run = _orig_run
    if _old_chunk is None:
        del GG.ARGS_CHUNK
    else:
        GG.ARGS_CHUNK = _old_chunk
_ls_bytes = [sum(len(p.encode()) + 1 for p in c[c.index("--") + 1:]) for c in _ls_glob]
check("#1361 평범한 경로 목록은 ls-files 를 경로 없이 한 번만 부른다",
      len(_ls_plain) == 1 and "--" not in _ls_plain[0], str(_ls_plain)[:200])
check("#1361 glob 이 섞이면 ls-files 를 나눠 부른다(한 번에 ARGS_CHUNK 바이트 이하)",
      len(_ls_glob) >= 2 and all(b <= 1024 for b in _ls_bytes), f"{len(_ls_glob)}회 {_ls_bytes}")
check("#1361 임시 인덱스는 update-index --stdin 으로 받는다(인수에 경로 없음)",
      _upd and all("--stdin" in c and "-z" in c and not set(_names) & set(c) and _names[0].encode() in (i or b"")
                   for c, i in _upd), str([c for c, _ in _upd])[:200])
check("#1361 긴 목록에서도 미추적 파일 키는 안 든다", _r_none == "" and _r_glob == "", f"{_r_none!r} {_r_glob!r}")
check("#1361 긴 목록에서도 추적 파일 키는 잡힌다", _r_key == "key", repr(_r_key))
# 평범한 경로 거르기가 git pathspec 과 같은 파일을 고르나 — 하위 디렉터리에서 여러 형태로 대조
_k = krepo()
for _p in ("a/b/c.txt", "a/b/d.txt", "a/bx/e.txt", "a/f.txt", "g.txt"):
    Path(_k, _p).parent.mkdir(parents=True, exist_ok=True)
    Path(_k, _p).write_text("a\n", encoding="utf-8")
_sp.run(["git", "-C", _k, "add", "-A"], check=True)
Path(_k, "a", "new.txt").write_text("u\n", encoding="utf-8")


def _gitc(where):
    return lambda *a, text=False, **kw: _sp.run(["git", "-C", where, *a], capture_output=True, text=text,
                                                 check=True).stdout


_same = []
for _where, _specs in ((_k, ["."]), (_k, ["a/b"]), (_k, ["a/b/"]), (_k, ["./a/b"]), (_k, ["a/b/c.txt", "g.txt"]),
                       (_k, ["a/bx", "nope"]), (str(Path(_k, "a")), ["."]), (str(Path(_k, "a")), ["b", "f.txt"])):
    _py = sorted(GG._known(_gitc(_where), _specs))
    _gt = sorted(p for p in _gitc(_where)("ls-files", "-z", "--", *_specs, text=True).split("\0") if p)
    _same.append((_specs, _py == _gt, _py, _gt))
check("#1361 평범한 경로 거르기 = git pathspec(8가지 형태)", all(s for _, s, _, _ in _same),
      str([x for x in _same if not x[1]])[:300])


# CLI — Claude 출력 형식 · Codex 는 exit 2 · 깨진 입력은 통과(fail-open)
def run(payload, source):
    return subprocess.run([sys.executable, str(Path(G.__file__)), "--source", source],
                          input=payload, capture_output=True, text=True)


r = run(json.dumps({"tool_name": "Bash", "tool_input": {"command": "git push github main"}, "cwd": "/tmp"}), "claude")
out = json.loads(r.stdout or "{}").get("hookSpecificOutput", {})
check("CLI claude deny 형식", r.returncode == 0 and out.get("permissionDecision") == "deny", r.stdout)
r = run(json.dumps({"tool_name": "Bash", "tool_input": {"command": "git branch -D x"}, "cwd": "/tmp"}), "codex")
check("CLI codex 파괴적 git 은 exit 2", r.returncode == 2 and "ax-guard" in r.stderr, r.stderr)
r = run(json.dumps({"tool_name": "Bash", "tool_input": {"command": "git push github main"}, "cwd": "/tmp"}), "codex")
check("CLI codex deny 는 exit 2", r.returncode == 2 and "ax-guard" in r.stderr, r.stderr)
r = run(json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}, "cwd": "/tmp"}), "claude")
check("CLI 통과는 출력 없음", r.returncode == 0 and not r.stdout.strip())
with tempfile.TemporaryDirectory() as d:
    lg = Path(d) / "ledger.json"
    rr = Path(d) / "r"                              # 키 검사가 실제로 도는 깨끗한 저장소
    rr.mkdir()
    subprocess.run(["git", "-C", str(rr), "init", "-q", "-b", "main"], check=True)
    lg.write_text(json.dumps({"questions": [{**Q, "session": "cli", "answered_at": datetime.now(timezone.utc).isoformat(),
                                             "scope": {"repo": os.path.realpath(rr), "branch": "main",
                                                       "gitdir": os.path.realpath(rr / ".git")}}]}),
                  encoding="utf-8")
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}, "cwd": str(rr),
                          "session_id": "cli"})
    r = subprocess.run([sys.executable, str(Path(G.__file__)), "--source", "claude", "--ledger", str(lg),
                        "--lock", str(Path(d) / "none.json")], input=payload, capture_output=True, text=True)
    check("CLI 장부 Y 승인 → 커밋 통과", r.returncode == 0 and not r.stdout.strip() and "판정 실패" not in r.stderr,
          r.stdout + r.stderr)
    _keep = lg.read_text(encoding="utf-8")
    lg.write_text(json.dumps({"questions": []}), encoding="utf-8")
    r = subprocess.run([sys.executable, str(Path(G.__file__)), "--source", "claude", "--ledger", str(lg),
                        "--lock", str(Path(d) / "none.json")], input=payload, capture_output=True, text=True)
    check("R1097-38 같은 입력에서 승인을 지우면 차단", "worktree 밖" in r.stdout, r.stdout + r.stderr)
    lg.write_text(_keep, encoding="utf-8")
    # R1091-6 — 기본 장부 경로(인자 없음)로 승인을 읽는다: 가드 사본을 임시 저장소 구조에 두고 돈다
    fake = Path(d) / "fake"
    hooks = fake / "master" / "client" / "workshop" / "hooks"
    hooks.mkdir(parents=True)
    for _src in Path(G.__file__).parent.glob("*guard*.py"):   # #1341 — 가드는 형제 모듈(guard_*.py)과 함께 돈다
        (hooks / _src.name).write_text(_src.read_text(encoding="utf-8"), encoding="utf-8")
    (fake / "AXCluster").mkdir()
    (fake / "AXCluster" / "interview_ledger.json").write_text(_keep, encoding="utf-8")
    r = subprocess.run([sys.executable, str(hooks / "pre_tool_guard.py"), "--source", "claude"], input=payload,
                       capture_output=True, text=True)
    check("R1091-6 기본 장부 경로의 승인 → 커밋 통과(R1121-63 rc 0)",
          r.returncode == 0 and not r.stdout.strip() and "판정 실패" not in r.stderr,
          r.stdout + r.stderr)
    (fake / "AXCluster" / "interview_ledger.json").write_text(json.dumps({"questions": []}), encoding="utf-8")
    r = subprocess.run([sys.executable, str(hooks / "pre_tool_guard.py"), "--source", "claude"], input=payload,
                       capture_output=True, text=True)
    check("기본 장부에 승인이 없으면 차단", "worktree 밖" in r.stdout, r.stdout + r.stderr)
    subprocess.run(["git", "-C", str(rr), "symbolic-ref", "HEAD", "refs/heads/other"], check=True)
    r = subprocess.run([sys.executable, str(Path(G.__file__)), "--source", "claude", "--ledger", str(lg),
                        "--lock", str(Path(d) / "none.json")], input=payload, capture_output=True, text=True)
    check("CLI main 승인으로 다른 브랜치 커밋은 차단", "deny" in r.stdout, r.stdout + r.stderr)
    subprocess.run(["git", "-C", str(rr), "symbolic-ref", "HEAD", "refs/heads/main"], check=True)
    uq = {**UQ, "session": "cli", "answered_at": datetime.now(timezone.utc).isoformat(), "scope": {"command": "rm $X/a"}}
    lg.write_text(json.dumps({"questions": [uq]}), encoding="utf-8")
    up = json.dumps({"tool_name": "Bash", "tool_input": {"command": "rm $X/a"}, "cwd": "/tmp", "session_id": "cli"})
    r1 = subprocess.run([sys.executable, str(Path(G.__file__)), "--source", "claude", "--ledger", str(lg),
                         "--lock", str(Path(d) / "none.json")], input=up, capture_output=True, text=True)
    r2 = subprocess.run([sys.executable, str(Path(G.__file__)), "--source", "claude", "--ledger", str(lg),
                         "--lock", str(Path(d) / "none.json")], input=up, capture_output=True, text=True)
    check("CLI unresolved 승인 → 그 원문 한 번 통과", not r1.stdout.strip() and "한 번 통과" in r1.stderr, r1.stdout + r1.stderr)
    check("CLI unresolved 두 번째는 판정 불가로 차단", "판정 불가" in r2.stdout, r2.stdout)
    # R1121-23·54 — 판정 불가 승인은 그 조각만 푼다. 뒤의 명시 금지는 그대로 막고 승인도 쓰지 않는다
    for _cmd, _deny in (("rm $X/a; rm /home/sim/AgentTest/x.py", True), ("rm $X/a; ls /tmp", False)):
        lg.write_text(json.dumps({"questions": [{**uq, "id": "c" + str(_deny), "scope": {"command": _cmd}}]}),
                      encoding="utf-8")
        _in = json.dumps({"tool_name": "Bash", "tool_input": {"command": _cmd}, "cwd": "/tmp", "session_id": "cli"})
        rc = subprocess.run([sys.executable, str(Path(G.__file__)), "--source", "claude", "--ledger", str(lg),
                             "--lock", str(Path(d) / "none.json")], input=_in, capture_output=True, text=True)
        _used = json.loads(lg.read_text(encoding="utf-8")).get("guard_consumed") or []
        if _deny:
            check("[중요] CLI 판정 불가 승인 + 뒤 AgentTest 삭제 → 차단·승인 안 씀",
                  "AgentTest" in rc.stdout and "deny" in rc.stdout and not _used, rc.stdout + rc.stderr)
        else:
            check("CLI 판정 불가 승인 + 뒤 읽기 → 한 번 통과",
                  not rc.stdout.strip() and "한 번 통과" in rc.stderr and len(_used) == 1, rc.stdout + rc.stderr)
    lg.write_text(_keep, encoding="utf-8")             # R1121-55 — 커밋 Y 만 있는 장부로 따로 구성한다
    payload = payload.replace("git commit -m x", "git push origin main")
    r = subprocess.run([sys.executable, str(Path(G.__file__)), "--source", "claude", "--ledger", str(lg),
                        "--lock", str(Path(d) / "none.json")], input=payload, capture_output=True, text=True)
    check("CLI 커밋 Y 로 push 는 차단", "deny" in r.stdout, r.stdout + r.stderr)
r = run('{"tool_name": "Bash", "tool_input": {"command": "rm ~/AgentTest/x"}, "cwd": "/tmp"}', "claude")
check("CLI 기본 장부·잠금 경로로도 AgentTest 차단", "deny" in r.stdout, r.stdout + r.stderr)
r = run("{broken", "claude")
check("CLI 깨진 입력 fail-open", r.returncode == 0 and not r.stdout.strip())

# #1360 R1151-1 — 예산 소진·규칙 내부 오류는 판정 불가 승인 재판정에서도 막는다(사유 그대로)
_AT = "/home/sim/" + "AgentTest"
_orig_piece = G._judge_piece
for _exc in (G.BudgetSpent("x"), RuntimeError("x")):
    def _boom(*a, _e=_exc, **k):
        raise _e
    G._judge_piece = _boom
    try:
        _n = G.judge_bash(f"rm {_AT}/x.py", "/tmp")
        _u = G.judge_bash(f"rm {_AT}/x.py", "/tmp", allow_unsure=True)
    finally:
        G._judge_piece = _orig_piece
    check(f"R1151-1 {type(_exc).__name__} 평소 → 차단", _n[0] == "deny", str(_n))
    check(f"R1151-1 {type(_exc).__name__} 승인 재판정 → 같은 사유로 차단", _u == _n, str(_u))
# #1360 R1151-2 — 위치별 갈림에 명시 금지 갈래가 있으면 평소·재판정 모두 그 명시 금지 사유(사용자 결정)
_split = f"false && cd {_AT}; touch zz1360"
_r = G.judge_bash(_split, "/tmp")
check("R1151-2 평소 갈림 → 명시 금지 사유", _r == ("deny", G.REASON["agenttest"]), str(_r))
_r = G.judge_bash(_split, "/tmp", allow_unsure=True)
check("R1151-2 승인 재판정 → 명시 금지 사유", _r == ("deny", G.REASON["agenttest"]), str(_r))
# #1360 회귀 — 진짜 판정 불가(위치 모름 · 해석 실패)는 승인 재판정에서 넘긴다
check("R1151 회귀: 위치 모름 평소 → 판정 불가", unsure(G.judge_bash("cd $X; rm a", "/tmp")))
check("R1151 회귀: 위치 모름 승인 재판정 → 통과", G.judge_bash("cd $X; rm a", "/tmp", allow_unsure=True) == (None, ""))

TMP.cleanup()
total = PASS + len(FAIL)
print(f"{'OK' if not FAIL else 'FAIL'} test_pre_tool_guard: {PASS}/{total} 통과")
sys.exit(1 if FAIL else 0)
