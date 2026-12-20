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
_VALUES = (BASIS, SEVERITY, LIKELIHOOD, IMPACT, CHANGE_RISK)


def assess(cells: Sequence[str] | None) -> dict:
    """평가 열 6칸을 검증하고 모든 지적에 표시할 평가 및 우선순위를 반환한다.

    None은 기존 5열 리뷰, 빈 목록은 신규 평가 누락을 나타낸다. 잘못된
    신규 데이터는 버리지 않고 근거와 함께 검증 대기로 표시한다.
    """
    if cells is None:
        return {**dict.fromkeys(ASSESSMENT_KEYS, ""), "priority": "미평가", "error": ""}
    values = [cell.strip() for cell in cells]
    fields = dict(zip(ASSESSMENT_KEYS, values[:6]))
    result = {**dict.fromkeys(ASSESSMENT_KEYS, ""), **fields, "priority": "검증 대기", "error": ""}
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
    result["priority"] = _priority(basis, severity, likelihood, impact, reason)
    return result


def _priority(basis: str, severity: str, likelihood: str, impact: str, reason: str) -> str:
    """근거·심각도·발생 가능성·영향에 따라 우선순위를 결정한다."""
    if basis == "관찰":
        return "정보"
    if basis == "미확인" or likelihood == "미확인":
        return "검증 대기"
    confirmed = basis in ("실측", "코드 확정")
    if likelihood == "극단":
        # 극단적 입력의 보호 우회는 명시적 근거가 있는 경우에만 승격한다.
        # 자유 서술에서 위험 키워드를 검색해 결함을 추정하지 않는다.
        if not (confirmed and impact in ("전체", "코어") and
                severity in ("치명적", "높음") and
                any(reason.startswith(prefix) and reason[len(prefix):].strip()
                    for prefix in ("보안 우회:", "핵심 보호 우회:"))):
            return "검증 대기"
        return "P1"
    if confirmed and severity == "치명적":
        return "P0"
    if confirmed and (severity == "높음" or
                      (impact in ("전체", "코어") and severity == "중간")):
        return "P1"
    if severity == "낮음":
        return "P3"
    if basis == "조건부" and severity in ("높음", "치명적"):
        return "검증 대기"
    return "P2"
