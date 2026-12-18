"""웨이파인더 Root 일감 → 등록 프로젝트 해석 (`#1095`).

분산 사이클(발주·검수·Root 머지·마감·정리)이 쓰는 프로젝트를 Root 일감의 Redmine 프로젝트에서 찾는다.
종전에는 `runner.SELF_PROJECT`(AXCluster)와 Redmine 프로젝트 id 3 으로 고정돼 있었다.

거절(쓰기 0, `RootProjectRefused`):
  - Root 의 Redmine 프로젝트를 모르거나 그 식별자를 `redmine.project` 로 가진 등록 프로젝트가 하나가 아니다
  - 그 프로젝트가 마운트돼 있지 않다 — 단일 마운트(§5.5.2), 예외 없음
  - `requester: master` 가 아니다 — 검수는 요청자 몫이고 게임(.33) Root 의 실주행은 `#1007`
  - `master_workspace.checkout`(마스터 작업 저장소)이 없거나 git 저장소가 아니다
  - `wayfinder.checks`(요청자 검수 검사)가 없다
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


class RootProjectRefused(Exception):
    """Root 의 프로젝트로 분산 사이클을 돌릴 수 없다 — 메시지가 사유다."""


@dataclass(frozen=True)
class RootProject:
    name: str                       # 등록 프로젝트 이름(트윈 디렉토리)
    redmine: str                    # Redmine 프로젝트 식별자
    config: object = field(repr=False, compare=False)
    checkout: Path = Path()         # 마스터 작업 저장소
    checks: tuple = ()              # ({name, args}, …)


def _default_identifier(numeric_id) -> str:
    from . import redmine
    return redmine.project_identifier(numeric_id)


def resolve(root_issue: dict, *, registry=None, identifier_of=None, require_mount: bool = True) -> RootProject:
    """Root 일감 응답(`redmine.get_issue` 모양)에서 프로젝트를 해석한다. 못 하면 `RootProjectRefused`."""
    if registry is None:
        from .projects.config import Registry
        registry = Registry.load()
    identifier_of = identifier_of or _default_identifier
    root_id = root_issue.get("id")
    numeric = root_issue.get("project_id")
    if numeric is None:
        raise RootProjectRefused(f"Root #{root_id} 의 Redmine 프로젝트를 모른다")
    ident = identifier_of(numeric)
    if not ident:
        raise RootProjectRefused(f"Root #{root_id} 의 Redmine 프로젝트(id {numeric}) 식별자를 읽지 못했다")
    matches = []
    for name in registry.names:
        try:
            cfg = registry.config_of(name)
        except Exception:                                   # noqa: BLE001 — 깨진 설정 하나가 해석을 막지 않는다
            continue
        if (cfg.redmine_project or "").strip() == ident:
            matches.append((name, cfg))
    if len(matches) != 1:
        found = ", ".join(n for n, _ in matches) or "없음"
        raise RootProjectRefused(
            f"Root #{root_id} 의 Redmine 프로젝트 {ident} 를 redmine.project 로 가진 등록 프로젝트가 하나가 아니다({found})")
    name, cfg = matches[0]
    if require_mount and registry.active != name:
        raise RootProjectRefused(f"Root 프로젝트 {name} 가 마운트되어 있지 않다(지금 {registry.active or '없음'})")
    if not cfg.requester_is_master:
        raise RootProjectRefused(
            f"Root 프로젝트 {name} 의 검수 주체가 마스터가 아니다(requester: {cfg.requester or '작업장'}) — "
            "요청자 표면에서 돌린다(#1007)")
    checkout = (cfg.master_checkout or "").strip()
    if not checkout:
        raise RootProjectRefused(f"Root 프로젝트 {name} 에 master_workspace.checkout(마스터 작업 저장소)이 없다")
    path = Path(checkout)
    if not (path / ".git").exists():
        raise RootProjectRefused(f"Root 프로젝트 {name} 의 마스터 작업 저장소가 git 저장소가 아니다: {path}")
    if not cfg.wayfinder_checks:
        raise RootProjectRefused(f"Root 프로젝트 {name} 에 wayfinder.checks(요청자 검수 검사)가 없다")
    return RootProject(name=name, redmine=ident, config=cfg, checkout=path,
                       checks=tuple(dict(c) for c in cfg.wayfinder_checks))


def for_root(root_id: int, *, rm, registry=None, identifier_of=None, require_mount: bool = True) -> RootProject:
    """Root 번호로 일감을 읽어 `resolve`. 읽기 실패도 `RootProjectRefused`."""
    got = rm.get_issue(root_id)
    if not isinstance(got, dict) or got.get("error"):
        reason = got.get("error") if isinstance(got, dict) else "응답 형식이 아니다"
        raise RootProjectRefused(f"Root #{root_id} 를 읽지 못했다 — {reason}")
    return resolve(got, registry=registry, identifier_of=identifier_of, require_mount=require_mount)
