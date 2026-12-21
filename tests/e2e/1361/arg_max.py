"""#1361 E2E — 경로 합이 ARG_MAX 를 넘는 실저장소에서 경로 커밋 키 판정(R1151-3·R1152-3).

사용: python tests/e2e/1361/arg_max.py <guard_git.py 경로> [--spec]
  기본    `git commit -m x -- .` 에 해당하는 인수로 commit_key_check
  --spec  전체 추적 목록을 NUL 구분 목록 파일로 넘긴다(`--pathspec-from-file=<파일> --pathspec-file-nul`)
출력: [목록 파일 ]키 없음 <결과> 키 있음 <결과> — 기대는 '' 와 'key'. 다르면 rc 1.
"""
import os
import subprocess
import sys
import tempfile
import time

guard = os.path.realpath(sys.argv[1])
spec_mode = "--spec" in sys.argv[2:]
sys.path.insert(0, os.path.dirname(guard))
import guard_git as GG          # noqa: E402
import guard_ledger as GL       # noqa: E402

N = 22000
KEY = "api_key = " + "0123456789abcdef" * 2 + "01234567\n"     # 검사용 가짜 값(40자 16진)
with tempfile.TemporaryDirectory(prefix="e2e1361_") as tmp:
    root = os.path.join(tmp, "repo")
    os.makedirs(root)

    def git(*a, **kw):
        return subprocess.run(["git", "-C", root, *a], check=True, capture_output=True, **kw)

    git("init", "-q")
    git("config", "user.email", "e2e@example.invalid")
    git("config", "user.name", "e2e")
    for i in range(N):
        d = os.path.join(root, f"d{i % 100:03d}")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, f"{i:06d}_" + "x" * 96 + ".txt"), "w") as f:
            f.write("a\n")
    git("add", "-A")
    git("commit", "-qm", "init")
    names = git("ls-files", "-z").stdout
    count, arg_max = names.count(bytes(1)), os.sysconf("SC_ARG_MAX")
    print(f"[e2e1361] 추적 {count}개 · 경로 합 {len(names)}바이트 · ARG_MAX {arg_max}", file=sys.stderr)
    if spec_mode:
        spec = os.path.join(tmp, "paths0")
        with open(spec, "wb") as f:
            f.write(names)
        args = [f"--pathspec-from-file={spec}", "--pathspec-file-nul", "-m", "x"]
    else:
        args = ["-m", "x", "--", "."]
    target = os.path.join(root, "d000", sorted(os.listdir(os.path.join(root, "d000")))[0])
    got = []
    for body in ("a\nb\n", "a\n" + KEY):
        with open(target, "w") as f:
            f.write(body)
        GL._DEADLINE = None
        t = time.time()
        got.append(GG.commit_key_check(root, args))
        print(f"[e2e1361] {'키 있음' if 'api_key' in body else '키 없음'} {got[-1]!r} {time.time() - t:.2f}초",
              file=sys.stderr)
line = f"{'목록 파일 ' if spec_mode else ''}키 없음 {got[0]!r} 키 있음 {got[1]!r}"
print(line)
sys.exit(0 if got == ["", "key"] else 1)
