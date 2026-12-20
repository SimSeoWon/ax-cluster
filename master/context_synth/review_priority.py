"""자동 리뷰의 평가 열과 공통 우선순위 결정표 (#1342)."""
from __future__ import annotations

from typing import Sequence


ASSESSMENT_HEADERS = ("발생 근거", "평가 심각도", "발생 가능성", "영향 범위", "수정 위험", "판단 근거")
ASSESSMENT_KEYS = ("basis", "severity", "likelihood", "impact", "change_risk", "reason")
BASIS = ("실측", "코드 확정", "조건부", "미확인", "관찰")
SEVERITY = ("치명적", "높음", "중간", "낮음")
LIKELIHOOD = ("일반", "특정", "극단", "미확인")
IMPACT = ("전체", "코어", "여러 모듈", "국소", "테스트")
CHANGE_RISK = ("광범위", "제한적", "국소", "미확인")
PRIORITIES = ("P0", "P1", "P2", "P3", "검증 대기", "정보", "미평가")
PROTECTION_PREFIXES = ("보안 우회:", "핵심 보호 우회:")
# `#1353` — 일감 스펙 위협 모델 밖 지적의 판단 근거 접두(#1346 계약 ②③)
OUT_OF_SCOPE_PREFIX = "기준 밖:"
THREAT_MODELS = ("실수 방지", "적대적")
_VALUES = (BASIS, SEVERITY, LIKELIHOOD, IMPACT, CHANGE_RISK)
# 기존 5열 심각도(높음·중간·낮음)와 평가 심각도의 대응 — 치명적은 기존 표의 높음이다
_LEGACY = {"치명적": "높음", "높음": "높음", "중간": "중간", "낮음": "낮음"}
_DECORATION = "*`_ "


def _clean(value: str) -> str:
    """모델이 칸에 붙이는 굵게·백틱·밑줄 장식과 공백을 벗긴다."""
    return (value or "").strip().strip(_DECORATION).strip()


def assess(cells: Sequence[str] | None, legacy_severity: str = "",
           threat: str = "") -> dict:
    """평가 열 6칸을 검증하고 모든 지적에 표시할 평가 및 우선순위를 반환한다.

    None은 기존 5열 리뷰, 빈 목록은 신규 평가 누락을 나타낸다. 잘못된
    신규 데이터는 버리지 않고 근거와 함께 검증 대기로 표시한다.
    `legacy_severity` 는 같은 행의 기존 심각도 칸이다. 평가 심각도와
    어긋나면 `mismatch` 에 적기만 하고 우선순위는 바꾸지 않는다.
    `threat` (`#1353`) 는 리뷰 MD 머리 표지가 전한 그 일감 스펙의 위협 모델이다.
    값이 있고 판단 근거가 「기준 밖:」 이면 P0/P1 에 올리지 않고 P3 를 넘지 않는다.
    비면 종전과 같다.
    """
    base = {**dict.fromkeys(ASSESSMENT_KEYS, ""), "error": "", "mismatch": ""}
    if cells is None:
        return {**base, "priority": "미평가"}
    values = [_clean(cell) for cell in cells]
    values[5:] = [cell.strip() for cell in cells[5:]]          # 판단 근거는 서술이라 장식만 남긴다
    result = {**base, **dict(zip(ASSESSMENT_KEYS, values[:6])), "priority": "검증 대기"}
    if len(values) != len(ASSESSMENT_KEYS):
        result["error"] = f"평가 열 {len(values)}개 (기대 6개)"
        return result
    for key, value, valid in zip(ASSESSMENT_KEYS, values, _VALUES):
        if value not in valid:
            result["error"] = f"{key}: 허용되지 않은 값 {value!r}"
            return result
    basis, severity, likelihood, impact, _, reason = values
    if not reason:
        result["error"] = "판단 근거 누락"
        return result
    legacy = _clean(legacy_severity)
    if legacy in ("높음", "중간", "낮음") and legacy != _LEGACY[severity]:
        result["mismatch"] = f"기존 심각도 {legacy} · 평가 심각도 {severity}"
    result["priority"] = _priority(basis, severity, likelihood, impact, reason)
    if threat and _out_of_scope_reason(reason) and result["priority"] in ("P0", "P1", "P2"):
        result["priority"] = "P3"
    return result


def _out_of_scope_reason(reason: str) -> bool:
    """판단 근거가 「기준 밖:」 접두로 시작하고 뒤에 이유가 있는지 본다(접두 안 공백 허용)."""
    compact = reason.replace(" ", "")
    prefix = OUT_OF_SCOPE_PREFIX.replace(" ", "")
    return compact.startswith(prefix) and bool(compact[len(prefix):].strip())


def _protection_reason(reason: str) -> bool:
    """판단 근거가 보호 우회 접두로 시작하고 뒤에 설명이 있는지 본다(접두 안 공백 허용)."""
    compact = reason.replace(" ", "")
    return any(compact.startswith(prefix.replace(" ", "")) and
               compact[len(prefix.replace(" ", "")):].strip()
               for prefix in PROTECTION_PREFIXES)


def _priority(basis: str, severity: str, likelihood: str, impact: str, reason: str) -> str:
    """근거·심각도·발생 가능성·영향에 따라 우선순위를 결정한다."""
    if basis == "관찰":
        # 관찰은 낮음일 때만 정보다. 더 무거우면 근거를 다시 보도록 검증 대기로 둔다.
        return "정보" if severity == "낮음" else "검증 대기"
    if basis == "미확인" or likelihood == "미확인":
        return "검증 대기"
    if impact == "테스트":
        # 운영 코드에 닿지 않는 결함은 P3 를 넘지 않는다.
        return "P3"
    confirmed = basis in ("실측", "코드 확정")
    if likelihood == "극단":
        # 극단적 입력의 보호 우회는 명시적 근거가 있는 경우에만 승격한다.
        # 자유 서술에서 위험 키워드를 검색해 결함을 추정하지 않는다.
        if not (confirmed and impact in ("전체", "코어") and
                severity in ("치명적", "높음") and _protection_reason(reason)):
            return "검증 대기"
        return "P1"
    if confirmed and severity == "치명적":
        return "P0"
    # 조건부라도 일반·특정 도달의 높음 이상은 현실적 심각 위험(P1)이다.
    if severity in ("치명적", "높음"):
        return "P1"
    if confirmed and impact in ("전체", "코어") and severity == "중간":
        return "P1"
    if severity == "낮음":
        return "P3"
    return "P2"


def sort_key(result: dict) -> tuple:
    """우선순위 → 평가 심각도 → 영향 범위 순 정렬 키. 검증 대기도 잠재 피해 큰 것이 앞선다."""
    def index(values: Sequence[str], value: str) -> int:
        return values.index(value) if value in values else len(values)
    return (index(PRIORITIES, result.get("priority", "")),
            index(SEVERITY, result.get("severity", "")),
            index(IMPACT, result.get("impact", "")))
