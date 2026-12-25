"""`#1363` E2E 공용 — 임시 저장소·잠금 장부에서 운영 `issue_flow.finish` 를 실제 명령 실행기로 돌린다.

Redmine·원격만 대역이다(`master/test_issue_flow.py` 의 임시 저장소·Issue). 케이스 명령은 `case_run.default_runner`
(실제 subprocess)로 돌고, 실행 횟수는 명령이 쓰는 파일로 센다.

`#1511` — 마감은 스펙에 전체 검사가 없으면 `master.sweep` 을 더해 돌린다. 임시 저장소에는 실행 횟수만 세는 짧은
`master/sweep.py` 를 두고 `sweeps()` 로 따로 센다. `sweep_fail` 파일이 있으면 실패한다.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from master import case_preview as CP            # noqa: E402
from master import case_run as CR                # noqa: E402
from master import issue_flow as IF              # noqa: E402
from master import spec_block as SB              # noqa: E402
from master import test_issue_flow as T          # noqa: E402

T.IL.default_root = T._no_real_twin                  # 실 트윈 잠금을 건드리지 않는다


def spec(count: Path, extra: str = "", fail: bool = False, word: str = "ok-1363") -> str:
    tail = "; exit 1" if fail else ""
    case = (f"- K1 [E2E] 실행 횟수 · 경로: /bin/sh · 입력: 횟수 파일 · 기대: {word} · "
            f"명령: /bin/sh -c 'echo run >> {count}; echo {word}{tail}'")
    return ("## 문제·맥락\n\n왜\n\n## 초반 분류\n\n수정\n\n## 관측 결과\n\n화면" + extra + "\n\n"
            f"## 범위·비범위\n\n안 함\n\n## 완료 조건\n\n{case}\n\n## 열린 결정\n\n없음")


class Run:
    """일감 #7 을 시작하고 커밋 하나를 둔 임시 상태."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.repo = T.make_repo(tmp)
        self.lk = tmp / "lk"
        self.count = tmp / "count"
        self.iss = T.Issue(T.SPEC + T.PLAN)
        IF.start(7, repo=self.repo, getter=self.iss.get, noter=self.iss.note, lock_root=self.lk)
        self.sweep_count, self.sweep_fail = tmp / "sweep_count", tmp / "sweep_fail"
        (self.repo / "master").mkdir()
        (self.repo / "master" / "sweep.py").write_text(
            "import sys\nfrom pathlib import Path\n"
            f"with open({str(self.sweep_count)!r}, 'a') as f:\n    f.write(' '.join(sys.argv[1:]) + '\\n')\n"
            f"bad = Path({str(self.sweep_fail)!r}).exists()\nprint('실패 파일', '1개' if bad else '0개')\nsys.exit(bad)\n")
        (self.repo / ".gitignore").write_text("__pycache__/\n")       # 운영 저장소처럼 캐시는 변경으로 세지 않는다
        (self.repo / "b.txt").write_text("b")
        T.sh(self.repo, "add", ".gitignore", "b.txt", "master/sweep.py")
        T.sh(self.repo, "commit", "-q", "-m", "add b")
        self.set_spec(spec(self.count))

    def set_spec(self, content: str) -> None:
        """스펙을 바꾸고 그 스펙을 승인 기록으로 남긴다(spec_cases_tool 재승인과 같은 상태)."""
        self.iss.body = SB.put(self.iss.body, content)
        self.journals = [{"notes": f"[ax:interview-spec v=1]\n기록\n\n{SB.digest_note(SB.parse(self.iss.body))}"}]

    def get(self, n):
        return {**self.iss.get(n), "journals": self.journals}

    def finish(self, confirm: bool) -> dict:
        return IF.finish(7, confirm=confirm, repo=self.repo, noter=self.iss.note, getter=self.get,
                         review_root=T.twin(self.tmp), lock_root=self.lk, case_runner=CR.default_runner)

    def runs(self) -> int:
        return len(self.count.read_text().splitlines()) if self.count.exists() else 0

    def sweeps(self) -> int:
        return len(self.sweep_count.read_text().splitlines()) if self.sweep_count.exists() else 0

    def stored(self) -> bool:
        return bool(CP._load(self.lk).get("7"))
