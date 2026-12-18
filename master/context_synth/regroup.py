"""`#272` — 그룹 키 변경에 맞춰 기존 컨텍스트 문서를 옮긴다.

`md.group_key` 가 `Public`/`Private` 단계를 빼면서 문서 경로가 바뀐 그룹이 생긴다. 이 모듈은
트윈의 문서를 새 규칙에 맞춘다. 기본은 **드라이런**(쓰기 0 · LLM 0)이다.

    python -m master.context_synth.regroup <프로젝트>             # 드라이런 — 세기만 한다
    python -m master.context_synth.regroup <프로젝트> --apply     # LLM 0 단계: sources 기입·이동·도메인 참조
    python -m master.context_synth.regroup <프로젝트> --regen     # 갈린 짝을 한 문서로 다시 합성(상용 호출)

처분은 넷이다.

    stamp   문서 경로가 그대로인 그룹 — 머리말 `sources` 만 적는다
    move    옛 경로 문서 하나가 새 경로로 간다 — 내용 그대로 + `sources`
    merge   옛 문서 둘 이상(갈린 짝)이 한 문서가 된다 — 다시 합성하고, 성공하면 옛 반쪽을 지운다
    conflict 새 경로에 이미 다른 문서가 있고 옛 문서도 있다 — 건드리지 않고 보고한다

[중요] 드라이런·검증·적용 모두 마운트된 프로젝트만 다룬다(`resolve_mounted_only` — 예외 없음).
"""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

from ..context_search.paths import ProjectPaths, resolve_mounted_only
from ..graph import class_graph as cg
from . import md as md_mod, synth

DOMAIN_DIR = "_domains"
_DOMAIN_REF_RE = re.compile(r"^(\s*-\s+)(\S+\.md)(\s*)$", re.MULTILINE)


def legacy_key(source: str) -> str:
    """#272 이전 그룹 키(`부모/stem`) — 옛 문서를 찾는 데만 쓴다."""
    p = PurePosixPath(source)
    return str(p.parent / p.stem)


@dataclass
class Plan:
    """처분 계획. 경로는 전부 컨텍스트 디렉토리 기준 상대 경로다."""

    stamp: list = field(default_factory=list)       # (rel, files)
    move: list = field(default_factory=list)        # (old_rel, new_rel, files)
    merge: list = field(default_factory=list)       # (key, files, old_rels)
    conflict: list = field(default_factory=list)    # (new_rel, old_rels)
    no_doc: int = 0
    current: int = 0
    domain_refs: list = field(default_factory=list)  # (domain_rel, old_ref, new_ref)

    def summary(self) -> str:
        halves = sum(len(olds) for _k, _f, olds in self.merge)
        docs = {d for d, _o, _n in self.domain_refs}
        return (f"sources 기입 {len(self.stamp)} · 이동 {len(self.move)} · "
                f"합칠 짝 {len(self.merge)}(옛 반쪽 {halves}) · 충돌 {len(self.conflict)} · "
                f"도메인 문서 {len(docs)}개 참조 {len(self.domain_refs)} · "
                f"이미 맞음 {self.current} · 문서 없음 {self.no_doc}")


def plan(paths: ProjectPaths, files: list[str] | None = None) -> Plan:
    """트윈을 읽어 처분 계획을 만든다. 쓰지 않는다."""
    files = cg.list_source_files(paths) if files is None else files
    out = Plan()
    renamed: dict[str, str] = {}
    for key, group in sorted(synth.group(files).items()):
        new_rel = f"{key}.md"
        olds = sorted({f"{legacy_key(f)}.md" for f in group} - {new_rel})
        olds = [o for o in olds if (paths.context / o).is_file()]
        target = paths.context / new_rel
        if target.is_file():
            if olds:
                out.conflict.append((new_rel, olds))
                continue
            text = target.read_text(encoding="utf-8", errors="replace")
            if md_mod.read_sources(text) == group:
                out.current += 1
            else:
                out.stamp.append((new_rel, group))
        elif len(olds) == 1:
            out.move.append((olds[0], new_rel, group))
            renamed[olds[0]] = new_rel
        elif len(olds) > 1:
            out.merge.append((key, group, olds))
            renamed.update({o: new_rel for o in olds})
        else:
            out.no_doc += 1
    out.domain_refs = _domain_refs(paths, renamed)
    return out


def _domain_refs(paths: ProjectPaths, renamed: dict[str, str]) -> list:
    rows = []
    for doc in sorted((paths.context / DOMAIN_DIR).rglob("*.md")):
        text = doc.read_text(encoding="utf-8", errors="replace")
        for m in _DOMAIN_REF_RE.finditer(text):
            if m.group(2) in renamed:
                rows.append((doc.relative_to(paths.context).as_posix(), m.group(2),
                             renamed[m.group(2)]))
    return rows


def _log(msg: str) -> None:
    print(f"[regroup] {msg}", flush=True)


def _rewrite_domain_refs(paths: ProjectPaths, rows: list) -> int:
    by_doc: dict[str, dict] = {}
    for doc, old, new in rows:
        by_doc.setdefault(doc, {})[old] = new
    for doc, mapping in sorted(by_doc.items()):
        p = paths.context / doc
        text = p.read_text(encoding="utf-8")
        text = _DOMAIN_REF_RE.sub(
            lambda m: m.group(1) + mapping.get(m.group(2), m.group(2)) + m.group(3), text)
        # `#1290` R765-8 — 갈린 두 반쪽이 같은 새 경로로 바뀌면 그 참조 줄은 첫 줄만 남긴다
        targets, seen, kept, dropped = set(mapping.values()), set(), [], 0
        for line in text.splitlines(keepends=True):
            m = _DOMAIN_REF_RE.match(line.rstrip("\n"))
            if m and m.group(2) in targets:
                if m.group(2) in seen:
                    dropped += 1
                    continue
                seen.add(m.group(2))
            kept.append(line)
        p.write_text("".join(kept), encoding="utf-8")
        _log(f"도메인 참조 {doc} — {len(mapping)}건 치환" + (f" · 중복 줄 {dropped}개 제거" if dropped else ""))
    return len(by_doc)


def apply(paths: ProjectPaths, pl: Plan) -> dict:
    """LLM 0 단계 — sources 기입·이동·이동분 도메인 참조. 합치기(merge)는 `regen` 몫이다."""
    done = {"stamp": 0, "move": 0, "domain_docs": 0}
    moved: set[str] = set()
    for rel, group in pl.stamp:
        p = paths.context / rel
        p.write_text(md_mod.set_sources(p.read_text(encoding="utf-8"), group), encoding="utf-8")
        done["stamp"] += 1
    _log(f"sources 기입 {done['stamp']}건")
    for old, new, group in pl.move:
        src, dst = paths.context / old, paths.context / new
        if dst.exists():
            _log(f"[건너뜀] {old} → {new} — 대상이 이미 있다")
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(md_mod.set_sources(src.read_text(encoding="utf-8"), group), encoding="utf-8")
        src.unlink()
        moved.add(old)                                  # `#1290` R765-6 — 실제로 옮긴 것만 참조를 바꾼다
        done["move"] += 1
        _log(f"이동 {old} → {new}")
    done["domain_docs"] = _rewrite_domain_refs(
        paths, [r for r in pl.domain_refs if r[1] in moved])
    return done


def merged_seed(paths: ProjectPaths, olds: list[str]) -> str:
    """합칠 짝의 씨앗 문서 — 첫 반쪽(헤더 쪽) 본문 + 모든 반쪽의 `## 코멘트` 줄.

    합성기는 대상 경로의 기존 문서에서 코멘트를 이월한다. 반쪽마다 사람이 남긴 코멘트를
    잃지 않도록 한 섹션으로 모아 둔다.
    """
    texts = [(paths.context / o).read_text(encoding="utf-8") for o in olds]
    lines: list[str] = []
    for t in texts:
        for line in md_mod.extract_comments(t).splitlines()[1:]:
            if line.strip() and line not in lines:
                lines.append(line)
    seed = md_mod.strip_comments(texts[0])
    if lines:
        seed += "\n\n" + md_mod.COMMENTS_HEADING + "\n" + "\n".join(lines) + "\n"
    return seed


def regen(paths: ProjectPaths, pl: Plan, *, limit: int | None = None, synthesize=None) -> dict:
    """갈린 짝을 한 문서로 다시 합성한다. 성공한 짝만 옛 반쪽을 지우고 도메인 참조를 바꾼다."""
    synthesize = synthesize or synth.synthesize_group
    if limit is not None and limit < 0:                 # `#1290` R765-5 — 0 은 0건, 음수는 거절
        raise ValueError(f"limit 은 0 이상이다 (받은 값 {limit})")
    done = {"written": 0, "failed": []}
    rows = pl.merge if limit is None else pl.merge[:limit]
    for key, group, olds in rows:
        target = paths.context / f"{key}.md"
        if target.exists():
            _log(f"[건너뜀] {key} — 대상 문서가 이미 있다")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)   # Public/X·Private/X 짝 — 새 키 폴더가 아직 없다
        target.write_text(merged_seed(paths, olds), encoding="utf-8")
        _log(f"합성 시작 {key} — 옛 반쪽 {', '.join(olds)}")
        try:
            r = synthesize(paths, key, group)
        except Exception as e:                          # noqa: BLE001 — `#1290` R765-4 예외도 실패다
            r = SimpleNamespace(written=False, reason=f"{type(e).__name__}: {e}")
        if not getattr(r, "written", False):
            target.unlink(missing_ok=True)
            done["failed"].append((key, getattr(r, "reason", "")))
            _log(f"[실패] {key} — {getattr(r, 'reason', '')} · 옛 반쪽 유지, 씨앗 제거")
            continue
        for o in olds:
            (paths.context / o).unlink()
        _rewrite_domain_refs(paths, [r_ for r_ in pl.domain_refs if r_[1] in set(olds)])
        done["written"] += 1
        _log(f"[완료] {key} — 한 문서, 옛 반쪽 {len(olds)}개 삭제")
    return done


def verify(paths: ProjectPaths, files: list[str] | None = None) -> list[str]:
    """처분 뒤 어긋남 — 빈 목록이면 통과다(완료 조건 5)."""
    files = cg.list_source_files(paths) if files is None else files
    problems = []
    groups = synth.group(files)
    for key, group in groups.items():
        p = paths.context / f"{key}.md"
        if p.is_file():
            got = md_mod.read_sources(p.read_text(encoding="utf-8", errors="replace"))
            if got != group:
                problems.append(f"sources 불일치 {key}.md — {got} ≠ {group}")
        for f in sorted(set(group)):
            old = f"{legacy_key(f)}.md"
            if old != f"{key}.md" and (paths.context / old).is_file():
                problems.append(f"옛 경로 문서 잔존 {old}")
    valid = {f"{k}.md" for k in groups}
    for doc in sorted((paths.context / DOMAIN_DIR).rglob("*.md")):
        for m in _DOMAIN_REF_RE.finditer(doc.read_text(encoding="utf-8", errors="replace")):
            ref = m.group(2)
            if ref not in valid and (paths.context / ref).is_file() is False and any(
                    s in ref for s in ("/Public/", "/Private/")):
                problems.append(f"도메인 참조 어긋남 {doc.name}: {ref}")
    return problems


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m master.context_synth.regroup")
    ap.add_argument("project")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="LLM 0 단계를 쓴다")
    mode.add_argument("--regen", action="store_true", help="갈린 짝을 다시 합성한다(상용 호출)")
    mode.add_argument("--verify", action="store_true", help="처분 뒤 어긋남을 센다")
    ap.add_argument("--limit", type=int, default=None)
    a = ap.parse_args(argv)
    if a.limit is not None and a.limit < 0:             # `#1290` R765-5
        _log(f"[거절] --limit 은 0 이상이다 (받은 값 {a.limit})")
        return 2
    # 드라이런·검증도 마운트된 프로젝트만 읽는다 — 마운트 규칙에 예외를 두지 않는다(사용자 2026-12-11).
    try:
        paths = resolve_mounted_only(a.project)
    except Exception as e:                                          # noqa: BLE001
        _log(f"[거절] {e}")
        return 2
    pl = plan(paths)
    _log(f"{paths.name} — {pl.summary()}")
    for new_rel, olds in pl.conflict:
        _log(f"[충돌] {new_rel} ← {', '.join(olds)}")
    if a.verify:
        problems = verify(paths)
        for p in problems:
            _log(f"[어긋남] {p}")
        _log(f"어긋남 {len(problems)}건")
        return 1 if problems else 0
    if a.apply:
        _log(f"적용 — {apply(paths, pl)}")
    elif a.regen:
        res = regen(paths, pl, limit=a.limit)
        _log(f"재합성 — 완료 {res['written']} · 실패 {len(res['failed'])}")
        return 1 if res["failed"] else 0
    else:
        _log("드라이런 — 쓰지 않았다(쓰기 0 · LLM 0)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
