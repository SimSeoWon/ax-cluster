"""Read the structured Markdown used by the public flow guides."""
from dataclasses import dataclass
from pathlib import Path
import re


GUIDES = Path(__file__).resolve().parents[2] / "docs" / "webui" / "flows"
_KEY = re.compile(r"[a-z][a-z0-9-]*")
_PLACEHOLDER = re.compile(r"\{\{([^{}]+)\}\}")
_PRIVATE = re.compile(
    r"(?i)\b(?:\d{1,3}\.){3}\d{1,3}\b|"
    r"(?:[a-z]:[\\/]|/(?:home|root|etc|tmp|var|mnt|srv|Users)/)|"
    r"\b(?:bearer\s+\S+|(?:api[_ -]?key|token|password)\s*[:=]\s*\S+)|"
    r"\b[\w.-]+@(?:localhost|[\w.-]+\.[a-z]{2,})\b"
)
KINDS = {"human": "사람", "local": "로컬", "commercial": "상용", "system": "시스템"}


@dataclass(frozen=True)
class Lane:
    key: str
    title: str
    summary: str


@dataclass(frozen=True)
class Stage:
    key: str
    lane: str
    kind: str
    title: str
    summary: str
    consumes: str
    produces: str


@dataclass(frozen=True)
class Edge:
    source: str
    target: str
    label: str


@dataclass(frozen=True)
class Guide:
    title: str
    lanes: tuple[Lane, ...]
    stages: tuple[Stage, ...]
    edges: tuple[Edge, ...]


def _constants():
    from ..context_synth.review_runner import DRAFT_MODEL
    from ..context_synth.synth import LOCAL_MODEL, SYNTH_CHAIN, SYNTH_MODEL
    from .. import interview, interview_categories, plan_state
    from ..map_block import NODE_TYPES, STATES
    from ..plan_steps import STEPS
    from ..wayfinder_branches import PREFIX

    labels = {"agy": "Antigravity", "codex": "Codex"}
    return {
        "DRAFT_MODEL": DRAFT_MODEL,
        "LOCAL_MODEL": LOCAL_MODEL,
        "SYNTH_MODEL": SYNTH_MODEL,
        "SYNTH_CHAIN": " → ".join(labels.get(model, model) for model in SYNTH_CHAIN),
        # 웨이파인더 흐름도(#1081) — 노드 표 규약과 브랜치 이름 규칙은 코드에서 읽는다.
        "WAYFINDER_NODE_TYPES": " · ".join(NODE_TYPES),
        "WAYFINDER_NODE_STATES": " · ".join(STATES),
        "WAYFINDER_ROOT_BRANCH": f"{PREFIX}/<R>/root",
        "WAYFINDER_CHILD_BRANCH": f"{PREFIX}/<R>/r<k>/n<N>",
        # 일감 생명주기 흐름도(#1084) — 분류·인터뷰 단계·태스크 상태·7단계 표는 코드에서 읽는다.
        "ISSUE_CATEGORIES": " · ".join(
            c.label.split(" — ")[0] for c in interview_categories.load().values()),
        "INTERVIEW_STEPS": " → ".join(interview.LABELS[s] for s in interview.ORDER),
        "TASK_STATES": " · ".join((plan_state.WAITING, plan_state.WORKING, plan_state.DONE,
                                    plan_state.BLOCKED, plan_state.SKIPPED)),
        "PLAN_STEPS": " → ".join(name for _no, name in STEPS),
        **gate_constants(),
    }


def gate_constants() -> dict:
    """검증 게이트 흐름도(#1087) — 시도 상한·차단 규칙·층2 체인·골조 게이트 방식·kind 목록.

    [주의] 값만 읽는다 — `layer2_verify` 의 원격 호스트 같은 사설 값은 싣지 않는다.
    """
    from ..layer2_verify import BACKENDS
    from ..work.followup import KINDS
    from ..work.pystatic import BLOCKING_FLAKES, BLOCKING_MYPY
    from ..work.revise import MAX_ATTEMPTS
    from ..work.skeleton_gate import MODE_PY, MODE_UHT

    labels = {"agy": "Antigravity", "claude": "Claude", "codex": "Codex"}
    return {
        "GATE_MAX_ATTEMPTS": str(MAX_ATTEMPTS),
        "GATE_LAYER2_CHAIN": " → ".join(labels.get(name, name) for name, _fn in BACKENDS),
        "GATE_FLAKES": " · ".join(BLOCKING_FLAKES),
        "GATE_MYPY": " · ".join(BLOCKING_MYPY),
        "GATE_KINDS": " · ".join(KINDS),
        "GATE_SKELETON_UNREAL": MODE_UHT.upper(),
        "GATE_SKELETON_CODE": MODE_PY,
    }


def public_text(value: str) -> str:
    """Validate text before exposing it in a public guide."""
    if "{{" in value or "}}" in value or _PRIVATE.search(value):
        raise ValueError("Invalid public flow guide text")
    return value


def _public(value, constants):
    def replace(found):
        name = found[1]
        if name not in constants:
            raise ValueError(f"Unknown flow guide placeholder: {name}")
        return constants[name]

    return public_text(_PLACEHOLDER.sub(replace, value))


def markdown_table(sections, title, columns):
    lines = sections.get(title, [])
    if len(lines) < 3 or any(not row.startswith("|") or not row.endswith("|") for row in lines):
        raise ValueError(f"Missing or invalid flow guide table: {title}")
    header, separator, *rows = [
        [cell.strip() for cell in row[1:-1].split("|")] for row in lines
    ]
    if header != columns or len(separator) != len(columns) or any(
        not re.fullmatch(r"-{3,}", cell) for cell in separator
    ):
        raise ValueError(f"Invalid flow guide table header: {title}")
    if any(len(row) != len(columns) or not all(row) for row in rows):
        raise ValueError(f"Invalid flow guide table row: {title}")
    return rows


def _keys(rows):
    keys = {row.key for row in rows}
    if len(keys) != len(rows) or any(not _KEY.fullmatch(key) for key in keys):
        raise ValueError("Invalid or duplicate flow guide key")
    return keys


def parse(text: str) -> Guide:
    """Accept a title and three Markdown tables with plain text cells."""
    title, *lines = text.strip().splitlines()
    if not title.startswith("# ") or not title[2:].strip():
        raise ValueError("Missing flow guide title")
    sections: dict[str, list[str]] = {}
    current = None
    for line in lines:
        line = line.strip()
        if line.startswith("## "):
            current = line[3:]
            if current in sections:
                raise ValueError("Duplicate flow guide section")
            sections[current] = []
        elif line:
            if current is None:
                raise ValueError("Expected a flow guide table section")
            sections[current].append(line)
    if set(sections) != {"레인", "단계", "연결"}:
        raise ValueError("Invalid flow guide sections")
    constants = _constants()
    lanes = tuple(
        Lane(key, _public(name, constants), _public(summary, constants))
        for key, name, summary in markdown_table(sections, "레인", ["키", "제목", "설명"])
    )
    stages = tuple(
        Stage(key, lane, kind, *(_public(value, constants) for value in fields))
        for key, lane, kind, *fields in markdown_table(
            sections, "단계", ["키", "레인", "유형", "제목", "요약", "입력", "출력"]
        )
    )
    edges = tuple(
        Edge(source, target, _public(label, constants))
        for source, target, label in markdown_table(sections, "연결", ["출발", "도착", "설명"])
    )
    lane_keys, stage_keys = _keys(lanes), _keys(stages)
    if any(stage.lane not in lane_keys or stage.kind not in KINDS for stage in stages):
        raise ValueError("Unknown flow guide lane or stage kind")
    if any(edge.source not in stage_keys or edge.target not in stage_keys or
           edge.source == edge.target for edge in edges):
        raise ValueError("Invalid flow guide connection")
    return Guide(_public(title[2:], constants), lanes, stages, edges)


def load(name: str) -> Guide:
    if not _KEY.fullmatch(name):
        raise ValueError("Invalid flow guide name")
    return parse((GUIDES / f"{name}.md").read_text(encoding="utf-8"))
