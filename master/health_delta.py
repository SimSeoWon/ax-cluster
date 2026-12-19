"""작업 마감의 구조 증감 — LLM 0 Diff-Delta (`#1138`).

`base..end` 변경이 컨텍스트 오염을 **새로** 만들었는지와 사람이 확정한 H 구역을 건드렸는지를 사실로만 센다.

    신규       end 에서 기준을 넘었는데 base 에서는 넘지 않던 수치 · base 에서 중복이 아니던 블록
    기존       바뀐 파일에 base 부터 있던 위반 — 건수만
    확정 H     변경 구간이 확정(accepted) H 의 클래스(또는 파일 전체)에 걸린 것 — 플랜 대상 칸에 있었나

[중요] 판정하지 않는다 — 마감을 막지 않고, H 상태를 쓰지 않는다(확정은 사람만, `#1116`). 모델을 부르지 않는다.
재료는 `health_metrics`·`health_common` 의 지표·중복 창·검사 경계를 그대로 쓰고 그 파일에는 책임을 더하지 않는다(전략 C0).
git 은 넘겨받은 `repo`(일감 worktree)에서 읽는다 — `paths.repo`(색인 미러)에는 일감 커밋이 아직 없을 수 있다.
"""
from __future__ import annotations

import ast
import os
import re
import subprocess
from collections import Counter
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from . import diagnostic_store as store
from . import health_common as common, health_metrics as hmet

SHOW = 10                      # 노트에 펼쳐 적는 줄 수 — 나머지는 건수로
_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", re.M)
_NUM = re.compile(r"(?<![\w.])\d+(?:\.\d+)?")   # 수치만 — 식별자에 붙은 숫자(step1)는 이름이다


def _scoped(paths, repo, rev: str, git) -> list:
    names = git(repo, "ls-tree", "-r", "--name-only", rev).splitlines()
    return [n for n in names if n and common.in_scope(paths, n)]


def _changed(paths, repo, base: str, end: str, git) -> tuple[list, list]:
    """`(바뀐 파일, 지워진 파일)` — 검사 경계 안의 것만."""
    changed, deleted = [], []
    for line in git(repo, "diff", "--name-status", "--no-renames", base, end).splitlines():
        status, _, name = line.partition("\t")
        if name and common.in_scope(paths, name):
            (deleted if status.startswith("D") else changed).append(name)
    return sorted(changed), sorted(deleted)


def _touched_lines(repo, base: str, end: str, name: str, git) -> set:
    """end 쪽에서 바뀐 줄. 지우기만 한 자리는 그 바로 앞 줄로 센다."""
    out = set()
    for m in _HUNK.finditer(git(repo, "diff", "-U0", "--no-renames", base, end, "--", name)):
        start, count = int(m[1]), int(m[2]) if m[2] is not None else 1
        out.update(range(start, start + count) if count else (max(start, 1),))
    return out


def _key(f: dict) -> tuple:
    """같은 위반인가 — 지표와 대상 이름(수치·줄 번호를 지운 설명, 이름 속 숫자는 남긴다)."""
    return f["metric"], _NUM.sub("#", f["detail"])


def _metrics(name: str, text: str) -> list:
    return (hmet.metrics if name.endswith(".py") else hmet.cpp_metrics)(text)


def _dup_counts(texts: dict) -> dict:
    seen: dict = {}
    for path, text in texts.items():
        for line, h in hmet._windows(text):
            seen.setdefault(h, []).append((path, line))
    return seen


def _class_span(name: str, text: str, unit: str):
    """`unit` 클래스의 줄 범위 — 파이썬만 잰다. 못 찾으면 None."""
    if not name.endswith(".py"):
        return None
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return None
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == unit:
            start = min((d.lineno for d in node.decorator_list), default=node.lineno)
            return start, node.end_lineno or node.lineno
    return None


def _parse_failure(e: Exception) -> str:
    if isinstance(e, SyntaxError):
        return f"파싱 실패: {e.msg} (줄 {e.lineno})"
    return f"파싱 실패: {type(e).__name__}: {one_line(e)}"


def one_line(e: Exception) -> str:
    """예외 문자열을 한 줄로 — 줄바꿈·연속 공백을 공백 하나로 (`#1260`)."""
    return " ".join(str(e).split())


def structure_delta(paths, repo, base: str, end: str, *, planned=(), git=common._git) -> dict:
    """`base..end` 의 구조 증감. 실패는 호출자가 받는다(`HealthError`·git 오류) — 마감 쪽이 사유 한 줄로 바꾼다."""
    changed, deleted = _changed(paths, repo, base, end, git)
    out = {"base": base, "end": end, "files": len(changed) + len(deleted), "new": [], "existing": 0,
           "accepted": [], "skipped": {}}
    if not changed and not deleted:
        return out
    end_files, base_files = _scoped(paths, repo, end, git), set(_scoped(paths, repo, base, git))
    end_texts = common._texts(repo, end, end_files)
    base_texts = common._texts(repo, base, sorted(base_files))

    for name in changed:
        try:
            now = _metrics(name, end_texts[name])
        except (SyntaxError, ValueError) as e:
            out["skipped"][name] = _parse_failure(e)
            continue
        before = Counter()
        if name in base_texts:
            try:
                before = Counter(_key(f) for f in _metrics(name, base_texts[name]))
            except (SyntaxError, ValueError):
                pass                                    # base 가 깨져 있었다 — 고친 변경의 위반은 모두 새것이다
        for f in now:
            if before[_key(f)] > 0:                     # 같은 위반이 늘었으면 늘어난 만큼은 신규다
                before[_key(f)] -= 1
                out["existing"] += 1
            else:
                out["new"].append({"path": name, **f})

    dups_end, dups_base = _dup_counts(end_texts), _dup_counts(base_texts)
    for name in changed:
        last = {"existing": -10 ** 9, "new": -10 ** 9}  # 같은 종류의 이어진 창만 한 건으로 접는다
        for line, h in hmet._windows(end_texts[name]):
            if len(dups_end.get(h, ())) < 2:
                continue
            kind = "existing" if len(dups_base.get(h, ())) >= 2 else "new"
            if line - last[kind] >= common.DUP_WINDOW:
                if kind == "existing":
                    out["existing"] += 1
                else:
                    others = [f"{p}:{l}" for p, l in dups_end[h] if (p, l) != (name, line)]
                    out["new"].append({"path": name, "metric": "duplicate_block", "value": common.DUP_WINDOW,
                                       "line": line,
                                       "detail": f"{common.DUP_WINDOW}줄 이상 같은 블록 — 다른 위치 {', '.join(others[:3])}"})
            last[kind] = line
    out["new"].sort(key=lambda f: (f["path"], f["line"], f["metric"]))

    planned_targets = {common.target_of(p.removeprefix("./")) for p in planned}
    touched_targets = {common.target_of(n): [] for n in changed + deleted}
    for n in changed + deleted:
        touched_targets[common.target_of(n)].append(n)
    numbers = store.numbers(paths)
    for (target, unit), mark in sorted(store.marks(paths).items()):
        if mark["state"] != "accepted" or target not in touched_targets:
            continue
        where = _accepted_hit(repo, base, end, target, unit, touched_targets[target], deleted, end_texts, git)
        if where is None:
            continue
        number = numbers.get((target, unit))
        out["accepted"].append({"label": f"H{number}" if number else "H?", "path": target, "unit": unit or "파일 전체",
                                "planned": target in planned_targets, "where": where})
    return out


def _accepted_hit(repo, base, end, target, unit, files, deleted, end_texts, git):
    """확정 H 구역이 바뀐 자리(설명) — 안 걸렸으면 None."""
    if any(n in deleted for n in files):
        return "파일 삭제"
    if not unit:
        return "파일 변경"
    for name in files:
        span = _class_span(name, end_texts.get(name, ""), unit)
        if span is None:
            return f"{PurePosixPath(name).name} 변경(클래스 구역 미측정)"
        lines = sorted(l for l in _touched_lines(repo, base, end, name, git) if span[0] <= l <= span[1])
        if lines:
            return f"{PurePosixPath(name).name}:{lines[0]}" + (f" 외 {len(lines) - 1}줄" if len(lines) > 1 else "")
    return None


def report(project: str, repo, base: str, end: str, *, planned=(), resolve=None, git=common._git) -> dict:
    """Compute one range's structure delta for a closing path and never raise (`#1258`).

    Resolve the project's twin by name regardless of the mounted project: it
    reads that twin's diagnostics only. Return `{ok, summary, text, delta}`;
    on any failure return a one-line skip notice instead.
    """
    try:
        if not project:
            raise ValueError("프로젝트를 모른다")
        if resolve is None:
            from .context_search.paths import resolve
        delta = structure_delta(resolve(project), repo, base, end, planned=planned, git=git)
        return {"ok": True, "summary": summary(delta), "text": render(delta), "delta": delta}
    except Exception as e:                              # noqa: BLE001 — 보고는 흐름을 막지 않는다
        line = f"구조 증감 생략 — {type(e).__name__}: {one_line(e)}"[:300]
        return {"ok": False, "summary": line, "text": line}


def _plumb(repo: Path, *args: str, env=None, data: bytes | None = None) -> str:
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, input=data,
                       env={**os.environ, **(env or {})})
    if p.returncode != 0:
        raise common.HealthError(f"git {args[0]} 실패: {p.stderr.decode(errors='replace').strip()[:200]}")
    return p.stdout.decode()


def _clean_path(name: str) -> str:
    """저장소 상대 경로만 받는다 — `--index-info` 줄 입력을 깨는 값도 거절한다(`#1294` R874-1)."""
    text = str(name)
    p = PurePosixPath(text.replace("\\", "/"))
    if (not text or p.is_absolute() or not p.parts or ".." in p.parts or ".git" in p.parts
            or any(c in text for c in "\n\r\0") or text.startswith('"')):
        raise ValueError(f"저장소 상대 경로가 아니다: {name!r}")
    return p.as_posix().removeprefix("./")


def files_delta(paths, base: str, files: dict, *, planned=(), git=common._git) -> dict:
    """Return the structure delta of `base` → `base + files` for unpushed work (`#1259`).

    `files` maps repo-relative paths to new text, or `None` for a deleted
    file. The end commit lives in a scratch bare repository that borrows the
    twin mirror's objects through alternates, so the mirror gains no object
    and no ref. Errors propagate; callers turn them into a skip line.
    """
    mirror = Path(paths.repo)
    objects = Path(_plumb(mirror, "rev-parse", "--path-format=absolute", "--git-path", "objects").strip())
    with TemporaryDirectory(prefix="ax-delta-") as d:
        tmp = Path(d) / "r.git"
        _plumb(Path(d), "init", "-q", "--bare", str(tmp))
        (tmp / "objects" / "info" / "alternates").write_text(f"{objects}\n", encoding="utf-8")
        try:
            base = _plumb(tmp, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}").strip()
        except common.HealthError:
            raise common.HealthError(f"base {str(base)[:12]} 가 마스터 미러에 없다 — 미러가 뒤처졌을 수 있다") from None
        env = {"GIT_INDEX_FILE": str(tmp / "ax-index"), "GIT_AUTHOR_NAME": "ax", "GIT_AUTHOR_EMAIL": "ax@local",
               "GIT_COMMITTER_NAME": "ax", "GIT_COMMITTER_EMAIL": "ax@local"}
        _plumb(tmp, "read-tree", base, env=env)
        rows = []                                       # bare 저장소라 --index-info 로만 넣고 뺀다
        for name, text in sorted(files.items()):
            name = _clean_path(name)
            if text is None:
                rows.append(f"0 {'0' * 40}\t{name}")
                continue
            blob = _plumb(tmp, "hash-object", "-w", "--stdin", data=str(text).encode("utf-8")).strip()
            # R874-2 — glob 메타문자를 패턴으로 읽지 않게 literal pathspec
            mode = (_plumb(tmp, "ls-files", "-s", "--", f":(literal){name}", env=env).split() or ["100644"])[0]
            rows.append(f"{mode} {blob}\t{name}")
        _plumb(tmp, "update-index", "--index-info", env=env, data="".join(r + "\n" for r in rows).encode("utf-8"))
        tree = _plumb(tmp, "write-tree", env=env).strip()
        end = _plumb(tmp, "commit-tree", tree, "-p", base, "-m", "ax structure delta", env=env).strip()
        return structure_delta(paths, tmp, base, end, planned=planned, git=git)


def summary(delta: dict) -> str:
    """한 줄 요약 — 미리보기·노트 머리."""
    acc = delta["accepted"]
    off = sum(not a["planned"] for a in acc)
    return (f"구조 증감(LLM 0) {delta['base'][:12]}..{delta['end'][:12]} — 신규 {len(delta['new'])} · "
            f"기존 위반 {delta['existing']} · 확정 H 변경 {len(acc)}" + (f"(계획 밖 {off})" if off else "")
            + (f" · 측정 못 함 {len(delta['skipped'])}" if delta["skipped"] else ""))


def render(delta: dict) -> str:
    """마감 노트에 싣는 구획 — 사실만."""
    lines = [summary(delta)]
    for a in delta["accepted"]:
        lines.append(f"- 확정 {a['label']} {a['path']} · {a['unit']} — {a['where']} · "
                     + ("계획 포함" if a["planned"] else "계획 밖"))
    for f in delta["new"][:SHOW]:
        lines.append(f"- 신규 {f['path']}:{f['line']} {f['metric']} {f['value']} — {f['detail']}")
    if len(delta["new"]) > SHOW:
        lines.append(f"- 신규 {len(delta['new']) - SHOW}건 더")
    for name, why in sorted(delta["skipped"].items()):
        lines.append(f"- 측정 못 함 {name} — {why}")
    return "\n".join(lines)
