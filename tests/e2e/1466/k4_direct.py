"""`#1466` K4 — #1498 변경 범위에서 작업 중 검사를 직접 쓰는 것만 고른다.

끝 커밋의 파일을 임시 폴더에 풀어 고른다 — 뒤에 검사가 늘어도 같은 답이 나온다.

실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1466/k4_direct.py
"""
import io
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from master import changed_tests as CT           # noqa: E402

BASE, END = "508f29d9", "ef2ba2a8"


def git(*args) -> bytes:
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True).stdout


changed = [n for n in git("diff", "--name-only", "-z", BASE, END).decode("utf-8").split("\0") if n]
with tempfile.TemporaryDirectory() as d:
    with tarfile.open(fileobj=io.BytesIO(git("archive", END, "master", "client"))) as tar:
        tar.extractall(d, filter="data")
    got = CT.select(Path(d), changed)
    total = len(list((Path(d) / "master").glob("test_*.py")))
print(f"바뀐 파일 {len(changed)}개 · 전체 검사 {total}개 · 직접 쓰는 검사가 없는 모듈 {len(got['bare'])}개")
print(f"고른 검사 {len(got['tests'])}개")
sys.exit(0 if got["tests"] else 1)
