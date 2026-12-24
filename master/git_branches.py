"""원격 브랜치 공용 git 동작 (`#1375`) — 만들기 · 한 개 머지 · 확인한 팁만 지우기.

웨이파인더(`wayfinder_branches`)와 골조 분산(`work/subbranch`·`work/review`·`work/cleanup`)이 같이 쓴다.

[중요] **git 실행 함수는 부르는 쪽이 넘긴다.** 커밋 신원 · 시간 제한 · 환경 변수 · 실패를 예외로 낼지
값으로 낼지가 경로마다 다르고, 그 차이는 각 경로의 계약이다. 이름 규칙 · 쓰기 가드(`#329`) · 머지 폴더 ·
조각 모으기도 부르는 쪽에 남는다.

[중요] **프로젝트의 다른 모듈을 import 하지 않는다** — 웨이파인더는 분산작업을 import 하지 않고(사용자 결정
2026-11-29), 이 파일은 `review.py` 와 함께 요청자(`.33`)에도 배달된다.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

TERMINAL_WORK_ENV = "AX_PRUNE_TERMINAL_WORK"      # pre-push 훅이 이 작업의 브랜치 삭제만 통과시킨다
PRUNED_NS = "refs/ax/pruned"                      # 지우기 전에 커밋을 남기는 곳


@dataclass(frozen=True)
class NewBranch:
    """`create_branch` 결과. `refused` 가 있으면 만들지 않았다(부르는 쪽의 거절 사유)."""

    tip: str = ""
    created: bool = False
    refused: str = ""


def create_branch(git: Callable, remote: str, branch: str, sha: str, *, tip: Callable[[], str],
                  before_push: Callable[[], str | None], quiet: bool = False) -> NewBranch:
    """원격에 `branch` 를 `sha` 위에 만든다. 이미 있으면 손대지 않고 그 팁을 돌려준다.

    `git(*args)` 는 실패하면 예외를 내야 한다. `before_push` 는 없는 것이 확인된 뒤 push 직전에 한 번 불리고
    (가드 확인 · 기준 커밋 가져오기), 빈 값이 아닌 글을 돌려주면 push 하지 않는다. 강제 push 는 없다.
    """
    found = tip()
    if found:
        return NewBranch(tip=found)
    refused = before_push()
    if refused:
        return NewBranch(refused=refused)
    git("push", *(["--quiet"] if quiet else []), remote, f"{sha}:refs/heads/{branch}")
    return NewBranch(tip=sha, created=True)


def merge_one(git_rc: Callable, ref: str, *messages: str) -> tuple[int, str]:
    """체크아웃된 트리에 `ref` 하나를 `--no-ff` 로 머지한다. 실패하면 되돌리고 `(rc, 출력)` 을 준다.

    `git_rc(*args)` 는 그 트리에서 돌고 `(rc, 출력)` 을 돌려준다. `messages` 는 커밋 글의 문단들이다.
    """
    said = [part for text in messages for part in ("-m", text)]
    rc, out = git_rc("merge", "--no-ff", ref, *said)
    if rc != 0:
        git_rc("merge", "--abort")
    return rc, out


def delete_branch(git_rc: Callable, remote: str, branch: str, tip: str, *,
                  quiet: bool = False) -> tuple[int, str]:
    """원격 `branch` 를 **팁이 아직 `tip` 일 때만** 지운다. 그사이 움직였으면 git 이 거절한다.

    지워도 되는지(병합 여부 · 이름)는 부르는 쪽이 먼저 판정한다. `(rc, 출력)` 을 돌려준다.
    """
    return git_rc("push", *(["--quiet"] if quiet else []),
                  f"--force-with-lease=refs/heads/{branch}:{tip}", remote,
                  "--delete", f"refs/heads/{branch}")
