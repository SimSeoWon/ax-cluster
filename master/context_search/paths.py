"""마운트된 프로젝트 → 데이터 디렉토리 해석 (PLAN §5.5.2, §5.2-E).

[중요] **이것이 이식의 핵심 변경점이다.**

AgentTest 는 루트를 **기동 시 인자로 고정**했다 — `run_http_server(project_root, port)` 가
`register_*_routes(app, project_root, ...)` 로 전 라우트를 클로저에 캡처하므로
**요청 단위로 프로젝트를 고를 방법이 없었다**(§5.5.1 실측).

여기서는 뒤집는다:

> **기능은 공용이고, 어느 프로젝트를 바라보는가에 따라 어느 디렉토리를 읽을지 분기한다**
> (사용자 지시 2026-08-08).

경로 해석이 **상수가 아니라 함수**다. 그래서:

- 마운트 전환에 **서비스 재기동이 필요 없다** — 다음 호출이 새 경로를 본다
- 두 번째 프로젝트가 생겨도 **정책만 풀면 된다.** 아키텍처를 고칠 필요가 없다
  (§5.5.2 가 "요청 단위 라우팅은 비용이 동일하다" 고 판단한 그 지점)

**레이아웃** — AgentTest 와 다르다. 거기는 `<UE5프로젝트>/.claude/` 안에 데이터가 있었고
(그래서 "위치가 곧 격리" 였다, §5.5.1), 여기는 마스터의 디지털 트윈 디렉토리다:

    ~/ax-cluster/<Name>/
        config.yaml     추적 대상 + 색인 워터마크
        context/        원본 · 컨텍스트 MD
        ontology/       원본 · 도메인 yaml
        repo/           소스 클론 — [중요] **색인 대상은 여기의 Source/** 뿐이다** (§5.2-E)
        vector_db/      파생 · 벡터 색인
        bm25.db         파생
        class_graph.db  파생

[중요] **파생물은 프로젝트 디렉토리 안에 있다.** 컬렉션 이름(`context_a`/`context_b`)이 고정이어도
**디렉토리가 갈리므로 프로젝트끼리 섞이지 않는다** — §5.5.1 이 지적한 "컬렉션명에 프로젝트
식별자가 없다" 는 문제가 경로 분기로 해소된다.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..projects.config import ConfigError, ProjectConfig, Registry

# 파생 자산 이름 — `<Name>/.gitignore` 와 짝을 맞춘다. 바꾸면 양쪽을 같이 바꿀 것.
VECTOR_DB = "vector_db"
BM25_DB = "bm25.db"
BM25_DOMAINS_DB = "bm25_domains.db"      # [중요] 도메인 색인은 **별도 DB** — 소 2.1.1
CLASS_GRAPH_DB = "class_graph.db"
DEPENDENCY_GRAPH_DB = "dependency_graph.db"

# 소스 클론 안에서 색인할 하위 경로. §5.2-E — 소스 한정.
SOURCE_SUBDIR = "Source"


@dataclass(frozen=True)
class SourceScope:
    """🔴 **색인·합성 경계** (`#693`). 기본값이 곧 종전 동작이다 — `Source/` · C++ 확장자.

    비UE 프로젝트는 `config.yaml` 의 `source:` 절로 선언한다:

        source:
          roots: [webui, scripts, vendor/kimodo.cpp]
          exclude: [vendor/kimodo.cpp/ggml]
          exts: [.py, .h, .hpp, .cpp, .cc]
          submodules: [vendor/kimodo.cpp]

    [중요] **판정은 `contains` 하나다** — 목록·diff·합성 입구가 각자 접두 검사를 하면 언젠가
    갈라진다(`consumer._source_only` 가 이미 그 이유로 `class_graph` 를 따라 한 벌로 맞췄다).
    [주의] `exts` 가 비면 호출자의 기본(그래프 파서 확장자)을 쓴다 — 여기서 목록을 복제하지 않는다.
    [주의] `submodules` 는 **한 단계만** 받는다 — 서브모듈 안의 서브모듈(예: `ggml`)은 받지 않는다.
    """
    roots: tuple = (SOURCE_SUBDIR,)
    exclude: tuple = ()
    exts: tuple = ()
    submodules: tuple = ()

    @property
    def is_default(self) -> bool:
        return self == SourceScope()

    def contains(self, rel: str, exts=None) -> bool:
        f = str(rel).strip().replace("\\", "/")
        if not any(f == r or f.startswith(r.rstrip("/") + "/") for r in self.roots):
            return False
        if any(f == x or f.startswith(x.rstrip("/") + "/") for x in self.exclude):
            return False
        allowed = tuple(e.lower() for e in (self.exts or exts or ()))
        return (not allowed) or Path(f).suffix.lower() in allowed

    def label(self) -> str:
        """사람이 읽을 경계 — 오류 문구에 쓴다(`Source/` 하드코딩 문구를 대신한다)."""
        s = ", ".join(f"{r}/" for r in self.roots)
        return s + (f" (제외 {', '.join(self.exclude)})" if self.exclude else "")


DEFAULT_SCOPE = SourceScope()

# 트윈 안의 소스 클론 디렉토리 **기본값**. 실제 값은 `config.yaml` 의 `track.local_clone` 이다
# (#266 완료 조건 5): 저장하면서 안 읽는 값을 남기지 않는다 — `#260`(branch 하드코딩)과 같은 부류였다.
DEFAULT_CLONE_DIR = "repo"


@dataclass(frozen=True)
class ProjectPaths:
    """한 프로젝트의 데이터 위치. **불변** — 해석 결과를 들고 다니되 고쳐 쓰지 않는다."""

    name: str
    root: Path
    # [중요] `config.yaml` 의 `track.local_clone`. `resolve()` 가 채운다 — 직접 만들 때는
    #    기본값이 곧 종전 동작이다(하드코딩이던 `"repo"`).
    clone_dir: str = DEFAULT_CLONE_DIR
    # 🔴 색인·합성 경계 (`#693`). `resolve()` 가 `config.yaml` 의 `source:` 에서 채운다.
    scope: SourceScope = DEFAULT_SCOPE

    @property
    def config(self) -> Path: return self.root / "config.yaml"
    @property
    def context(self) -> Path: return self.root / "context"
    @property
    def ontology(self) -> Path: return self.root / "ontology"
    @property
    def repo(self) -> Path: return self.root / (self.clone_dir or DEFAULT_CLONE_DIR)
    @property
    def source(self) -> Path:
        """[중요] 색인 대상. `Content/`(uasset, 워킹트리의 93%)는 여기 들어오지 않는다 (§5.2-E)."""
        return self.repo / self.scope.roots[0]

    @property
    def source_dirs(self) -> list:
        """경계의 루트 디렉토리 전부 (`#693`). 기본은 `[repo/Source]` 하나다."""
        return [self.repo / r for r in self.scope.roots]

    @property
    def manifests(self) -> Path:
        """태스크별 컨텍스트 매니페스트. 파생물이다 — 재수집으로 복구된다 (§4.2)."""
        return self.root / "manifests"

    @property
    def responses(self) -> Path:
        """워커 추론 응답의 스풀 (소 1.3.2). [중요] **파생물이 아니다.**

        매니페스트는 지우면 재수집되지만 이것은 **돈을 낸 LLM 출력**이다 — 지우면 같은 추론을
        다시 산다. 그리고 통합자가 적용할 때까지 **유일한 사본**이라, 이것이 곧 *"어디까지
        진행됐나"* 의 답이다(소 1.3.3). 청소 대상에 넣지 말 것.
        """
        return self.root / "responses"

    @property
    def search_log(self) -> Path:
        """검색 로그 (소 3.4.5). [중요] **파생물이 아니다** — canary 와 같은 결의 **관측 기록**이라
        지우면 복구되지 않는다. 원전은 `<프로젝트>/.claude/search_log.jsonl` 이지만 §5.5 가
        *"데이터를 프로젝트 밖으로"* 로 확정했다. 청소 대상에 넣지 말 것.
        """
        return self.root / "search_log.jsonl"

    @property
    def usage_log(self) -> Path:
        """파견 계측 로그 (`#387`). [중요] **`search_log` 와 같은 결의 관측 기록**이라 지우면
        복구되지 않는다 — 청소 대상에 넣지 말 것.

        원전은 `.claude/logs/token_usage.jsonl` 한 벌에 모았다(`watcher/common.py:607`
        `_record_token_usage`). 우리는 **트윈마다** 둔다 — 이 저장소는 다중 프로젝트 축이라
        「어느 프로젝트가 태웠나」가 합계만큼 중요하고, 파견 유닛에는 `AX_PROJECTS_ROOT` 만
        있어 큐 루트를 못 찾는다(`ax-dispatch.service` 에 `AX_TASK_QUEUE_ROOT` 가 없다).
        [주의] 합계는 `usage.summarize()` 가 트윈을 훑어 낸다 — 저장을 나눈 대신 읽기에서 모은다.
        """
        return self.root / "usage_log.jsonl"

    @property
    def canary(self) -> Path:
        """[중요] **영구 유실 카나리 누적** (소 3.5.6). 원전 `permanent_loss_canary.jsonl` 이식.

        저널만으로는 *"카나리가 **반복**되면 근본 원인을 먼저 해결하라"* 를 할 수 없다 —
        저널은 돌고, 반복은 **누적된 것을 봐야** 보인다. 파생물이 아니라 **관측 기록**이라
        지우면 복구되지 않는다.
        """
        return self.root / "canary" / "permanent_loss.jsonl"

    @property
    def vector_db(self) -> Path: return self.root / VECTOR_DB
    @property
    def bm25_db(self) -> Path: return self.root / BM25_DB
    @property
    def bm25_domains_db(self) -> Path:
        """도메인(온톨로지) BM25. [중요] 컨텍스트 MD 색인과 **파일이 다르다** — 도메인은 광범위
        신호라 같은 표에 넣으면 일반 검색 결과를 밀어낸다(원본이 같은 이유로 분리했다)."""
        return self.root / BM25_DOMAINS_DB

    @property
    def class_graph_db(self) -> Path: return self.root / CLASS_GRAPH_DB
    @property
    def dependency_graph_db(self) -> Path: return self.root / DEPENDENCY_GRAPH_DB

    @property
    def diagnostic_db(self) -> Path:
        """진단 실행 이력의 정본. 파생 색인과 별도로 보존한다."""
        return self.root / "diagnostics.db"

    def ensure_derived(self) -> None:
        """파생물 디렉토리를 만든다. 원본(`context/`·`ontology/`)은 **만들지 않는다** —
        없다면 이관이 안 된 것이고, 조용히 빈 디렉토리를 만들면 그걸 감춘다."""
        self.vector_db.mkdir(parents=True, exist_ok=True)

    def missing_sources(self) -> list[str]:
        """색인에 필요한데 없는 것. 있는 그대로 보고한다 — 추측해서 채우지 않는다."""
        out = []
        if not self.root.is_dir():
            out.append(f"프로젝트 디렉토리 없음: {self.root}")
            return out
        if not self.context.is_dir():
            out.append(f"컨텍스트 원본 없음: {self.context}")
        if not self.repo.is_dir():
            out.append(f"소스 클론 없음: {self.repo}")
        elif not any(d.is_dir() for d in self.source_dirs):
            out.append(f"`{self.scope.label()}` 없음: {self.source} — 색인할 소스가 없다")
        return out

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "root": str(self.root),
            "source": str(self.source),
            "vector_db": str(self.vector_db),
        }


def resolve(name: str = "", *, registry: Registry | None = None) -> ProjectPaths:
    """프로젝트명 → 경로. **`name` 을 비우면 지금 마운트된 프로젝트**를 쓴다.

    [중요] 매 호출마다 레지스트리를 읽는다. 캐시하지 않는 이유는 그게 이 설계의 요점이기
    때문이다 — 마운트가 바뀌면 **다음 호출이 바로 새 경로를 본다.**
    """
    reg = registry or Registry.load()
    target = (name or reg.active or "").strip()
    if not target:
        raise ConfigError("마운트된 프로젝트가 없다(active 가 비었다). 먼저 전환할 것.")
    if target not in reg.names:
        raise ConfigError(
            f"등록되지 않은 프로젝트다: {target}. 등록된 것: {', '.join(reg.names) or '(없음)'}"
        )
    root = reg.dir_of(target)
    return ProjectPaths(name=target, root=root, clone_dir=clone_dir_of(root),
                        scope=scope_of(root))


def scope_of(root: Path) -> SourceScope:
    """`config.yaml` 의 `source:` 절 → `SourceScope`. **절이 없으면 기본값**(종전 동작).

    [주의] 깨진 절은 **예외**다 — 조용히 기본값으로 접히면 비UE 프로젝트가 `Source/` 를 찾다
    「소스 없음」으로 멈추고, 그 사유가 선언 오류를 가린다(`clone_dir_of` 와 같은 판단).
    """
    cfg = root / "config.yaml"
    if not cfg.is_file():
        return DEFAULT_SCOPE
    raw = (ProjectConfig.load(cfg).raw or {}).get("source")
    if not raw:
        return DEFAULT_SCOPE
    if not isinstance(raw, dict):
        raise ConfigError(f"config.yaml 의 `source:` 는 매핑이어야 한다: {type(raw).__name__}")
    bad = sorted(set(raw) - {"roots", "exclude", "exts", "submodules"})
    if bad:
        raise ConfigError(f"config.yaml `source:` 에 모르는 키: {', '.join(bad)}")

    def _t(k):
        v = raw.get(k) or ()
        if isinstance(v, str) or not all(isinstance(x, str) and x.strip() for x in v):
            raise ConfigError(f"config.yaml `source.{k}` 는 문자열 목록이어야 한다: {v!r}")
        return tuple(x.strip().strip("/") if k != "exts" else x.strip() for x in v)

    roots = _t("roots")
    if not roots:
        raise ConfigError("config.yaml `source.roots` 가 비었다 — 경계 없이 색인하지 않는다")
    return SourceScope(roots=roots, exclude=_t("exclude"), exts=_t("exts"),
                       submodules=_t("submodules"))


def clone_dir_of(root: Path) -> str:
    """`config.yaml` 의 `track.local_clone`. **설정이 없으면** 기본값이다.

    [주의] 파싱 오류는 삼키지 않는다 — 깨진 `config.yaml` 이 조용히 기본값으로 접히면
    그 프로젝트는 남의 디렉토리를 색인하게 된다. 없는 것과 깨진 것은 다르다.
    """
    cfg = root / "config.yaml"
    if not cfg.is_file():
        return DEFAULT_CLONE_DIR
    return (ProjectConfig.load(cfg).local_clone or DEFAULT_CLONE_DIR).strip() or DEFAULT_CLONE_DIR


def resolve_mounted_only(name: str = "", *, registry: Registry | None = None) -> ProjectPaths:
    """§5.5.2 의 **단일 마운트 정책**을 강제한다 — 마운트되지 않은 프로젝트는 거부.

    `resolve()` 와 나눠 둔 이유: 경로 해석(아키텍처)과 마운트 정책(운영 규칙)은 다른 층이다.
    두 번째 프로젝트를 동시에 열기로 하면 **이 함수만 안 쓰면 된다** — `resolve()` 는 그대로다.
    """
    reg = registry or Registry.load()
    active = (reg.active or "").strip()
    target = (name or active).strip()
    # [중요] **`active` 가 비어도 막는다** (fail-closed, `#243`). 종전 조건은
    #    `if name and reg.active and …` 라 **활성이 비면 어떤 태그든 통과**했다 —
    #    2026-08-21 에 만든 색인기 게이트가 같은 구멍을 가졌고(`#242` 에서 고쳤다) 이 함수도
    #    같은 모양이었다. 「모르면 통과」는 게이트가 아니다.
    if not active:
        raise ConfigError(
            "마운트된 프로젝트가 없다 — 태그가 있어도 거부한다 (§5.5.2). 먼저 전환할 것."
        )
    if name and name != active:
        raise ConfigError(
            f"마운트되지 않은 프로젝트다: {name} (마운트: {active}). "
            "동시에 하나만 연다 (§5.5.2) — 전환 후 다시 요청할 것."
        )
    return resolve(target, registry=reg)


def project_config(paths: ProjectPaths) -> ProjectConfig:
    return ProjectConfig.load(paths.config)
