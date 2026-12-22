"""건강도 검사 바닥 — 상수·기준·로그·오류·git 읽기·대상 범위 (`#1280`, H8 분리). 호출부는 이 모듈을 직접 쓴다(`#1285` — `health_check` 재노출 철거)."""
from __future__ import annotations

from collections import defaultdict
import hashlib
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from . import source_text
from .context_search.paths import ProjectPaths
from .graph import parse as cpp


EXTS = (".py", *sorted(cpp.PARSE_EXTS))
SOURCE_PATH = re.compile(r"[\w./-]+\.(?:" + "|".join(e[1:] for e in EXTS) + r")\b", re.ASCII)

# 이 값을 넘으면 판단 근거로 모델에 알린다.
LIMITS = {
    "file_lines": 800,
    "class_lines": 400,
    "class_methods": 30,
    "function_lines": 120,
    "function_complexity": 40,
    "function_logs": 10,
    "comment_ratio": 0.5,
}
SEARCH_LIMIT = 30       # 주제 하나로 찾는 문서 수
DUP_WINDOW = 8          # 중복으로 볼 연속 정규화 줄 수
DUP_MIN_CHARS = 120     # 창 전체 글자 수가 이보다 적으면 중복으로 세지 않는다(import 묶음·괄호 줄)

LOG_CALLS = {"print", "log", "logf", "_log", "debug", "info", "warning", "error", "exception",
             "UE_LOG", "UE_LOGFMT", "AddOnScreenDebugMessage"}

SUSPECTED = "의심"
SUSPECT_AT = 0.6
CRITERIA = """\
Score how strongly this code would mislead or burden ANOTHER coding agent that later reads it, imitates it as the
project's convention, or edits it. Judge context pollution, not correctness: bugs, security and missing error handling
are handled by a separate review and must not raise the score.

Raises the score:
- a class, function or file so large or mixed that its responsibilities cannot be told apart
- one function doing several unrelated jobs
- copied blocks, or several competing implementations of the same thing, so it is unclear which one to follow
- temporary, workaround or bypass code that looks like the normal way to do it
- dead code and leftovers of an abandoned approach
- log or print calls, or comments, that bury the logic; comments that contradict the code

Does not raise the score by itself: length with one clear job, generated code or data tables, necessary domain
complexity, short comments that explain why.

Scale: 0.0-0.2 safe to imitate | 0.3-0.4 some friction | 0.5-0.6 likely to mislead | 0.7-0.8 clearly degraded |
0.9-1.0 collapsed, must not be used as an example."""
SIBLINGS = """\
SIBLING CLASSES (other classes with the same parent, and the functions they declare). Having many siblings, or
overriding the same lifecycle functions, is the normal pattern and must not raise the score. Raise it only when a
sibling manages the same data or responsibility, so it is unclear which one to use; name that sibling in the reason."""
RULE_VERSION = "hc2:" + hashlib.sha256(f"{SUSPECT_AT}\n{CRITERIA}\n{SIBLINGS}".encode()).hexdigest()[:16]
STATIC_PROJECT = "AXCluster"
STATIC_RULE_VERSION = "hc-static:2"     # `#1321` — 징후 × 중요도 배수 · S6~S8. :1 기록은 지우지 않는다
CHURN_DAYS = 90          # `#1321` S8 상대 churn 기간 (D1 사용자 결정 2026-12-23 — 8개 조합 비교에서 차이 없음)


def setting(name: str):
    """`health_check` 의 기준 값(`RULE_VERSION`·`STATIC_PROJECT`)을 호출할 때 읽는다 (`#1280`).

    옮긴 모듈도 `health_check` 에서 바꿔 끼운 값을 따르게 한다 — 분할 전과 같은 자리가 기준이다.
    """
    from . import health_check
    return getattr(health_check, name)


def log(msg: str) -> None:
    print(f"[health] {msg}", file=sys.stderr, flush=True)


class HealthError(Exception):
    """사용자에게 보일 거절·설정 오류."""


# ── 범위 ─────────────────────────────────────────────────────────────────────────


def _git(repo: Path, *args: str) -> str:
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if p.returncode != 0:
        raise HealthError(f"git {' '.join(args)} 실패: {p.stderr.strip()}")
    return p.stdout


DAY = 86400


def history(paths, revision: str, days: int, git=None) -> dict:
    """Return `{path: [(time, added, removed)]}` of first-parent Python commits in `days` before `revision`.

    Read Git only; the checkout is not changed (`#1247`, shared with `#1321`).
    """
    git = git or _git
    end = int(git(paths.repo, "show", "-s", "--format=%ct", revision))
    raw = git(
        paths.repo, "log", "--first-parent", "--no-renames", "--numstat", "-z",
        "--format=%x00%ct", f"--since=@{end - days * DAY}", revision, "--", "*.py",
    )
    found = defaultdict(list)
    stamp = end
    for field in raw.split("\0"):
        if "\t" not in field:
            if field.isdecimal():
                stamp = int(field)
            continue
        added, removed, path = field.split("\t", 2)
        added = added.lstrip("\n")
        if added.isdecimal() and removed.isdecimal():
            found[path].append((stamp, int(added), int(removed)))
    return found


def _texts(repo: Path, rev: str, names: list, *, blobs: dict | None = None) -> dict:
    """리비전의 파일들 → 본문. 게임 소스에는 CP949 파일이 섞여 있어 바이트로 읽고 푼다."""
    requests = (blobs[name] if blobs is not None else f"{rev}:{name}" for name in names)
    p = subprocess.run(["git", "-C", str(repo), "cat-file", "--batch"], capture_output=True,
                       input="".join(f"{request}\n" for request in requests).encode())
    if p.returncode != 0:
        raise HealthError(f"git cat-file 실패: {p.stderr.decode(errors='replace').strip()}")
    out, pos = {}, 0
    for name in names:
        end = p.stdout.index(b"\n", pos)
        head = p.stdout[pos:end].split()
        if head[-1] == b"missing":
            raise HealthError(f"{rev[:12]} 에 없는 파일이다: {name}")
        start = end + 1
        pos = start + int(head[-1]) + 1
        out[name] = source_text.decode(p.stdout[start:pos - 1]).text
    return out


@dataclass
class Scope:
    revision: str
    base: str
    targets: list
    excluded: dict          # 범위에 걸렸지만 검사 경계 밖인 파일 → 사유
    deleted: list           # base..rev 사이에 지워진 파일 (기록 대상 아님 — 보고만)
    label: str


def in_scope(paths: ProjectPaths, name: str) -> bool:
    """검사할 파일인가 — `source:` 경계 안의 파이썬·C++ 이고 테스트가 아니다."""
    *dirs, base = name.split("/")
    return (name.endswith(EXTS) and not base.startswith("test_") and "tests" not in dirs
            and paths.scope.contains(name, exts=EXTS))


def target_of(name: str) -> str:
    """파일 → 검사 대상. C++ 는 헤더와 구현을 묶는다(`Public/`·`Private/` 로 갈라 둔 것도)."""
    if name.endswith(".py"):
        return name
    path = PurePosixPath(name).with_suffix("")
    return str(PurePosixPath(*(d for d in path.parts[:-1] if d not in ("Public", "Private")), path.name))


def _tree(paths: ProjectPaths, rev: str, git=_git) -> dict:
    """리비전의 검사 대상 → `{파일: blob}`. 헤더가 먼저 온다."""
    out: dict = {}
    for row in git(paths.repo, "ls-tree", "-rz", rev).split("\0"):    # R802-1 — 비ASCII 경로 원문
        if not row:
            continue
        meta, _, name = row.partition("\t")
        if in_scope(paths, name):
            out.setdefault(target_of(name), {})[name] = meta.split()[2]
    return {t: dict(sorted(files.items(), key=lambda f: (not f[0].endswith((".h", ".hpp")), f[0])))
            for t, files in out.items()}


# ── 저장된 예측 조회 (`#1106`·`#1107`) — LLM 0 · 검사 기록 0 ──────────────────────────


def _same_content(paths: ProjectPaths, now: dict, git=_git):
    """`same(대상, 리비전)` — 그 리비전의 파일 내용이 지금(`now`)과 같은가. 리비전마다 한 번만 읽는다."""
    seen: dict = {}

    def same(target: str, rev: str) -> bool:
        if rev not in seen:
            try:
                seen[rev] = _tree(paths, rev, git)
            except HealthError as e:            # 저장소에 없는 리비전의 기록은 오래된 것으로 남는다
                log(f"저장된 예측 조회: {rev[:12]} 를 읽지 못했다 — {e}")
                seen[rev] = {}
        return seen[rev].get(target) == now[target]
    return same


STATE_LABEL = {"accepted": "확정", "dismissed": "오판", "applied": "수정 완료", "open": "의심"}
REVIEW_VERDICTS = {"supported": "의심 근거 있음", "unsupported": "의심 근거 없음", "uncertain": "판단 보류"}
REVIEW_SEVERITIES = {"high": "높음", "mid": "중간", "low": "낮음"}
