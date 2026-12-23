"""관계 있는 조각을 한 태스크로 묶는다 (`#1387`) — 티켓 있는 분산 작업의 등록만 쓴다.

조각 명세의 `depends_on`(먼저 끝낼 조각)으로 이어졌거나 같은 파일을 맡은 조각은 한 태스크다. 건너 이어진 것도
묶는다. 태스크 안의 순서는 `depends_on` 을 따르고, 남은 자리는 등록한 순서다. 그래서 태스크끼리는 기다리지 않는다.

큐 · Git · Redmine 에 닿지 않는다. 명세는 `register.TaskSpec` 과 같은 칸을 가진 dataclass 면 된다.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

MEASURED_FILES = 4      # 비용을 재 본 묶음의 최대 파일 수 (`batching.DEFAULT_SIZE` 의 근거와 같다)


class GroupError(ValueError):
    """묶을 수 없다 — 사유 문장을 담는다."""


@dataclass(frozen=True)
class Group:
    """한 태스크가 될 조각들. `specs` 는 처리 순서다."""

    specs: tuple

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(s.stem for s in self.specs)

    @property
    def files(self) -> tuple[str, ...]:
        return _once(f for s in self.specs for f in files_of(s))


def rel(path: str) -> str:
    """저장소 기준 경로 표기를 하나로 맞춘다."""
    s = path.strip().replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return s


def _once(values) -> tuple:
    return tuple(dict.fromkeys(values))


def files_of(spec) -> tuple[str, ...]:
    """조각이 맡은 파일 전부."""
    return _once(rel(f) for f in [*spec.target_files, spec.target_file, spec.header_file] if f and f.strip())


def _named(spec, field: str, known) -> tuple[str, ...]:
    names = _once(str(n).strip() for n in getattr(spec, field) or [] if str(n).strip())
    unknown = [n for n in names if n not in known]
    if unknown:
        raise GroupError(f"{spec.stem}: {field} 의 이름이 이 등록에 없다 — {', '.join(unknown)}")
    if spec.stem in names:
        raise GroupError(f"{spec.stem}: {field} 가 자기 자신을 가리킨다")
    return names


def _ordered(specs: list, before: dict) -> tuple:
    """먼저 끝낼 것이 앞에 오게 놓는다. 고를 수 있는 것이 여럿이면 등록한 순서다."""
    left, out = list(specs), []
    while left:
        done = {s.stem for s in out}
        ready = next((s for s in left if done.issuperset(before[s.stem])), None)
        if ready is None:
            raise GroupError("서로를 먼저 끝낼 조각으로 적었다 — " + " · ".join(
                f"{s.stem} ← {', '.join(n for n in before[s.stem] if n not in done)}" for s in left))
        left.remove(ready)
        out.append(ready)
    return tuple(out)


def group(specs) -> list[Group]:
    """조각을 태스크로 묶는다. 태스크의 순서는 첫 조각을 등록한 순서다."""
    names = [s.stem for s in specs]
    twice = _once(n for n in names if names.count(n) > 1)
    if twice:
        raise GroupError(f"조각 이름이 겹친다 — {', '.join(twice)}")
    before = {s.stem: _named(s, "depends_on", names) for s in specs}
    for s in specs:
        both = set(_named(s, "separate", names)) & set(before[s.stem])
        if both:
            raise GroupError(f"{s.stem}: 먼저 끝낼 조각이면서 따로 해도 된다고 적었다 — {', '.join(sorted(both))}")
    lead = {n: n for n in names}

    def root(name: str) -> str:
        while lead[name] != name:
            name = lead[name]
        return name

    owner: dict[str, str] = {}
    for s in specs:
        for other in [*before[s.stem], *(owner.setdefault(f, s.stem) for f in files_of(s))]:
            lead[root(s.stem)] = root(other)
    found: dict[str, list] = {}
    for s in specs:
        found.setdefault(root(s.stem), []).append(s)
    return [Group(_ordered(members, before)) for members in found.values()]


def _sections(specs, field: str) -> str:
    return "\n\n".join(f"**{s.stem}**\n\n{text}" for s in specs if (text := (getattr(s, field) or "").strip()))


def _items(specs) -> list[tuple]:
    """(조각, 그 조각의 항목들). 묶음 안에서 번호가 겹치면 처리 순서대로 다시 매긴다."""
    ids = [d.get("id") for s in specs for d in s.items]
    if len(set(ids)) == len(ids):
        return [(s, list(s.items)) for s in specs]
    numbers = iter(range(1, len(ids) + 1))
    return [(s, [{**d, "id": f"A{next(numbers)}"} for d in s.items]) for s in specs]


def merge(g: Group):
    """묶음을 명세 하나로 합친다. 조각이 하나면 관계 칸만 비운다."""
    first = g.specs[0]
    if len(g.specs) == 1:
        return replace(first, depends_on=[], separate=[])
    parts = _items(g.specs)

    def union(field: str) -> list:
        return list(_once(v for s in g.specs for v in getattr(s, field) or []))

    order = "다음 순서로 처리한다. 뒤의 것은 앞의 결과를 쓴다.\n\n" + "\n".join(
        f"{i}. {s.stem} ({', '.join(d['id'] for d in items)})" for i, (s, items) in enumerate(parts, 1))
    keep = _sections(g.specs, "contracts")
    return replace(
        first, stem=f"{first.stem} 외 {len(g.specs) - 1}개", classes=union("classes"),
        contracts=order + (f"\n\n{keep}" if keep else ""), instruction=_sections(g.specs, "instruction"),
        skeleton="\n\n".join(s.skeleton for s in g.specs if s.skeleton),
        target_file=g.files[0] if g.files else "", target_files=list(g.files), header_file="",
        depends_on=[], separate=[], requires=union("requires"), priority=max(s.priority for s in g.specs),
        source_files=union("source_files"), depth_set=union("depth_set"),
        items=[d for _, items in parts for d in items])


def missed(groups: list[Group], linked) -> list[str]:
    """다른 태스크에 있는데 직접 이어진 파일들 → 사유 줄. `linked(파일)` 은 그 파일이 직접 쓰는 파일들이다."""
    owner = {f: (i, s) for i, g in enumerate(groups) for s in g.specs for f in files_of(s)}
    out = []
    for user, (i, a) in owner.items():
        for used in linked(user):
            j, b = owner.get(used, (i, a))
            if i != j and b.stem not in a.separate and a.stem not in b.separate:
                out.append(f"{a.stem} 의 {user} 가 {b.stem} 의 {used} 를 쓴다")
    return out
