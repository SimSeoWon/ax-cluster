"""#1346 K1·K2 — 위협 모델 계약(M1~M4)의 R1121 종이 적용을 사람 판정과 대조한다.

K2  --self-check        split.json 이 R1121 67행을 전부 덮고 행마다 규칙 번호·근거가 있는가
K1  <doc.json 경로>     운영 fix_flow 로 받은 R1121 의 실제 항목 상태(사람 판정)와 분류표를 대조한다

사람 판정 집합(항목 상태·결정 노트에서 읽는다):
    accepted                              → 안이어야 한다 (수용 · #1343 이관)
    dismissed, 노트 「위협 모델 밖」·「영향 없음」 → 밖이어야 한다
    dismissed, 노트 「기각한 …」          → 테스트 요구 — 기록만
    dismissed, 노트 「의도된 동작」        → 의도 — 기록만
통과: 밖 집합 전부 밖 · 안 집합 중 밖 0 · 모름 0. 통과면 rc 0, 아니면 rc 1.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERIAL = "R1121"
TOTAL = 67
CLASSES = ("안", "밖", "모름")
OUT_RULES = ("M1", "M2", "M3", "M4")
OUT_NOTES = ("위협 모델 밖", "영향 없음")
TEST_NOTES = ("기각한",)
INTENT_NOTES = ("의도된 동작",)


def load_split() -> dict:
    """분류표를 읽는다."""
    return json.loads((HERE / "split.json").read_text(encoding="utf-8"))["rows"]


def self_check(rows: dict) -> list[str]:
    """K2 — 67행 전부·분류값·규칙 번호·근거를 검사하고 문제 목록을 돌려준다."""
    problems = []
    want = [f"{SERIAL}-{n}" for n in range(1, TOTAL + 1)]
    for key in want:
        row = rows.get(key)
        if not row or len(row) != 3:
            problems.append(f"{key}: 행 없음 또는 3칸 아님")
            continue
        cls, rule, reason = row
        if cls not in CLASSES:
            problems.append(f"{key}: 분류값 {cls!r}")
        elif cls == "밖" and rule not in OUT_RULES:
            problems.append(f"{key}: 밖인데 규칙 {rule!r}")
        elif cls == "안" and rule != "안":
            problems.append(f"{key}: 안인데 규칙 {rule!r}")
        if not str(reason).strip():
            problems.append(f"{key}: 근거 없음")
    extra = sorted(set(rows) - set(want))
    if extra:
        problems.append(f"표에 없는 번호: {', '.join(extra)}")
    return problems


def human_group(status: dict) -> str:
    """항목 상태·결정 노트에서 사람 판정 집합을 고른다."""
    state = status.get("state", "")
    note = str(status.get("note", "")).strip()
    if state == "accepted":
        return "in"
    if state == "dismissed":
        if note.startswith(OUT_NOTES):
            return "out"
        if note.startswith(TEST_NOTES):
            return "test"
        if note.startswith(INTENT_NOTES):
            return "intent"
    return "unjudged"


def judge(rows: dict, doc: dict) -> tuple[bool, list[str]]:
    """K1 — 사람 판정과 분류표를 대조해 통과 여부와 출력 줄을 돌려준다."""
    if doc.get("serial") != SERIAL:
        return False, [f"[k1] 문서 번호가 {SERIAL} 가 아니다: {doc.get('serial')!r}"]
    groups: dict[str, list[str]] = {}
    lines = []
    for item in doc.get("items_detail", []):
        key = item["id"]
        group = human_group(item.get("status") or {})
        groups.setdefault(group, []).append(key)
        cls, rule, reason = rows.get(key, ("모름", "", "표에 없음"))
        if cls == "모름":
            lines.append(f"[모름] {key} ({group}) — {reason}")
        elif group == "out" and cls != "밖":
            lines.append(f"[어긋남] {key} 사람=밖 · 계약={cls} — {reason}")
        elif group == "in" and cls == "밖":
            lines.append(f"[어긋남] {key} 사람=안 · 계약=밖({rule}) — {reason}")
    out, inside = groups.get("out", []), groups.get("in", [])
    out_ok = sum(rows.get(k, ("",))[0] == "밖" for k in out)
    in_bad = sum(rows.get(k, ("",))[0] == "밖" for k in inside)
    unknown = sum(rows.get(k, ("모름",))[0] == "모름" for k in out + inside)
    unjudged = groups.get("unjudged", [])
    for name in ("test", "intent"):
        for key in groups.get(name, []):
            lines.append(f"[기록] {key} ({name}) 계약={rows.get(key, ('모름',))[0]}")
    if unjudged:
        lines.append(f"[미판정 상태] {', '.join(unjudged)}")
    ok = (out_ok == len(out) and in_bad == 0 and unknown == 0 and not unjudged
          and len(out) + len(inside) > 0)
    lines.append(f"밖 {out_ok}/{len(out)} · 안 {in_bad}/{len(inside)} · 모름 {unknown}"
                 f" · 판정 {'통과' if ok else '불통과'}")
    return ok, lines


def main(argv: list[str]) -> int:
    """명령줄 진입점."""
    rows = load_split()
    if argv[:1] == ["--self-check"]:
        problems = self_check(rows)
        for line in problems:
            print(f"[k2] {line}")
        covered = TOTAL - len({p.split(':')[0] for p in problems if p.startswith(SERIAL)})
        print(f"{covered}/{TOTAL} 규칙 표기")
        return 0 if not problems else 1
    if len(argv) != 1:
        print("사용: k1_split.py --self-check | k1_split.py <doc.json>", file=sys.stderr)
        return 2
    doc = json.loads(Path(argv[0]).read_text(encoding="utf-8"))
    ok, lines = judge(rows, doc)
    for line in lines:
        print(line)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
