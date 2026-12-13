"""일감 마감 범위를 Gitea 저장소에서 확인하는 읽기 전용 계층 (`#933`, `#1237`).

`issue_infra` 에서 옮겼다(H7 판정 01). 본문은 옮기기 전과 같다.
이 모듈은 `issue_infra`·원격 진입점을 import 하지 않는다 — 마감 기록·잠금·Redmine 을 바꾸지 않는다.
"""
from __future__ import annotations

import re

_SHA = re.compile(r"^[0-9a-f]{40}$")


def _sha(v) -> str:
    return str(v or "").strip().lower()


GIT_TIMEOUT = 60
SPAN_MAX = 2000             # 한 마감 범위의 커밋 수 상한 — 그보다 크면 base 가 틀린 것으로 본다


class SpanError(Exception):
    """마감 범위가 git 과 맞지 않거나(`kind="mismatch"`) 조회 자체가 실패했다(`kind="lookup"`)."""

    def __init__(self, kind: str, why: str):
        super().__init__(why)
        self.kind, self.why = kind, why


def _run_git(git_dir, *args) -> tuple[int, str]:
    import subprocess
    try:
        cp = subprocess.run(["git", f"--git-dir={git_dir}", *args], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        return 255, f"{type(e).__name__}: {e}"
    return cp.returncode, (cp.stdout if cp.returncode == 0 else (cp.stderr or cp.stdout)).strip()


def span_source(project: str) -> tuple[object, str, str]:
    """`(git 실행기, 저장소 경로, 브랜치)` — 프로젝트의 Gitea 저장소(`track.bare_path`). 못 풀면 `SpanError(lookup)`."""
    try:
        from master.context_search.paths import resolve
        from master.projects.config import ProjectConfig
        cfg = ProjectConfig.load(resolve(project).config)
        bare, branch = str(cfg.bare_path or "").strip(), str(getattr(cfg, "branch", "") or "main").strip()
    except Exception as e:                              # noqa: BLE001 — 설정·경로 해석
        raise SpanError("lookup", f"프로젝트 {project!r} 의 저장소 설정을 못 읽었다 — {type(e).__name__}: {e}")
    if not bare:
        raise SpanError("lookup", f"프로젝트 {project!r} 에 `track.bare_path` 가 없다")
    return (lambda *a: _run_git(bare, *a)), bare, branch


def verify_span(git, *, base: str, end: str, hashes=None, branch: str = "main") -> dict:
    """`base..end` 를 git 에서 확인하고 해시·제목을 구한다. 맞지 않으면 `SpanError`.

    `git(*args) -> (rc, 출력)` 은 대상 저장소에 묶인 읽기 실행기다. 돌려주는 값:
    `{"hashes": [...], "subjects": [...]}`(오래된 것부터). `hashes` 를 주면 구한 목록과 대조한다.
    """
    base, end = _sha(base), _sha(end)
    bname = (branch or "main").strip().removeprefix("refs/heads/") or "main"
    rc, out = git("rev-parse", "--git-dir")
    if rc != 0:
        raise SpanError("lookup", f"저장소를 못 읽었다(rc={rc}) — {out[:200]}")
    for name, v in (("end", end), ("base", base)):
        rc, out = git("cat-file", "-t", v)
        if rc != 0 or out.strip() != "commit":
            raise SpanError("mismatch", f"{name} {v} 는 저장소에 없는 커밋이다 — push 됐는지, 해시를 git 에서 "
                                        f"구했는지 확인한다")
    rc, out = git("merge-base", "--is-ancestor", base, end)
    if rc == 1:
        raise SpanError("mismatch", f"base {base[:12]} 가 end {end[:12]} 의 조상이 아니다 — 범위가 성립하지 않는다")
    if rc != 0:
        raise SpanError("lookup", f"조상 판정 실패(rc={rc}) — {out[:200]}")
    rc, out = git("merge-base", "--is-ancestor", end, f"refs/heads/{bname}")
    if rc == 1:
        raise SpanError("mismatch", f"end {end[:12]} 가 `{bname}` 에서 도달 가능하지 않다 — "
                                    f"`{bname}` 에 push 한 뒤에 마감한다")
    if rc != 0:
        raise SpanError("lookup", f"`{bname}` 도달 판정 실패(rc={rc}) — {out[:200]}")
    rc, out = git("log", "--reverse", f"--max-count={SPAN_MAX + 1}", "--format=%H%x09%s", f"{base}..{end}")
    if rc != 0:
        raise SpanError("lookup", f"범위 조회 실패(rc={rc}) — {out[:200]}")
    rows = [ln.split("\t", 1) for ln in out.splitlines() if ln.strip()]
    got = [r[0].strip().lower() for r in rows]
    subs = [(r[1] if len(r) > 1 else "").strip() for r in rows]
    if not got:
        raise SpanError("mismatch", f"범위 {base[:12]}..{end[:12]} 에 커밋이 없다 — 마칠 것이 없다")
    if len(got) > SPAN_MAX:
        raise SpanError("mismatch", f"범위 {base[:12]}..{end[:12]} 의 커밋이 {SPAN_MAX}개를 넘는다 — base 를 확인한다")
    if any(not _SHA.match(h) for h in got):
        raise SpanError("lookup", f"범위 조회 출력이 해시가 아니다 — {out[:120]!r}")
    want = [_sha(h) for h in (hashes or [])]
    if want and want != got:
        i = next((k for k, (a, c) in enumerate(zip(want, got)) if a != c), min(len(want), len(got)))
        a = want[i][:12] if i < len(want) else "(없음)"
        c = got[i][:12] if i < len(got) else "(없음)"
        raise SpanError("mismatch", f"보고된 해시 목록이 git 과 다르다 — 보고 {len(want)}개 · git {len(got)}개 · "
                                    f"{i + 1}번째 보고 {a} / git {c}")
    return {"hashes": got, "subjects": subs}
