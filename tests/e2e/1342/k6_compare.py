"""#1342 K6 — 새 평가 리뷰(K5 생성물)와 옛 리뷰 원문의 비교 근거를 산출·검증한다.

기준(사용자 승인 D2 ③, 2026-12-20):
    - 지적 유지율: 옛 지적마다 새 리뷰에 같은 파일(이름) ±5줄 지적이 있으면 「자동 일치」. 자동 일치가 없는 옛
      지적은 사람(지휘 세션)이 새 리뷰의 같은 문제 여부를 라벨로 단다(`k6_labels.json` `old`). 라벨이 있으면
      자동 일치보다 앞선다 — 같은 자리의 다른 결함을 일치로 세는 오판을 정정하는 자리다.
    - 우선순위·조건부/미확인 분포, 평가 오류 수, 리뷰 소요 시간(새 = K5 측정, 옛 = 기록된 값 또는 「기록 없음」).
    - 새 리뷰의 P0·P1 항목은 현재 코드와 대조한 실결함 여부 라벨(`k6_labels.json` `top`).
    - 유지율은 통과 기준이 아니라 기록이다(모델 비결정성). 통과 = 수치 산출 + 라벨 전수.
리뷰어별(`k5_review_priority.VARIANTS`)로 따로 산출한다 — 기준은 옛 리뷰와 같은 리뷰어(Codex 대체)인 `codex`,
`agy` 는 참고. 라벨은 `k6_labels.json` 의 리뷰어 키 아래 둔다. 라벨 키는 `<표본>#<행 번호>`(새 리뷰는 생성물 안의 행 순서, 옛 리뷰는 원래 R 번호의 행 번호)다.
결과는 `~/.cache/ax-e2e/1342/k6_result.json` 에 쓴다. 운영 트윈은 읽기만 한다.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from k5_review_priority import CACHE, PRIMARY, SAMPLES, TWIN, VARIANTS  # noqa: E402

LABELS = Path(__file__).resolve().parent / "k6_labels.json"
OLD_ELAPSED = Path(__file__).resolve().parent / "k6_old_elapsed.json"
NEAR = 5
_NUM = re.compile(r"\d+")


def items_of(root: Path, rel: str, serial: str) -> list:
    from master.context_synth import fix_index as FX
    return FX._review_items(root, {"file": rel}, serial, {})


def first_line(raw: str) -> int | None:
    m = _NUM.search(str(raw or ""))
    return int(m.group()) if m else None


def near(a: dict, b: dict) -> bool:
    if Path(a["file"]).name != Path(b["file"]).name:
        return False
    la, lb = first_line(a["line"]), first_line(b["line"])
    return la is not None and lb is not None and abs(la - lb) <= NEAR


def main() -> int:
    all_labels = json.loads(LABELS.read_text(encoding="utf-8")) if LABELS.is_file() else {}
    old_elapsed = json.loads(OLD_ELAPSED.read_text(encoding="utf-8")) if OLD_ELAPSED.is_file() else {}
    result: dict = {"near_lines": NEAR, "primary": PRIMARY, "variants": {}}
    missing: list = []
    for variant in VARIANTS:
        labels = all_labels.get(variant) or {"top": {}, "old": {}}
        result["variants"][variant] = compare(variant, labels, old_elapsed, missing)
    result["limits"] = all_labels.get("limits") or []
    (CACHE / "k6_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    if missing:
        print(f"[k6] [실패] 라벨 없음 {len(missing)}건: {', '.join(missing)}", flush=True)
        return 1
    if not result["limits"]:
        print("[k6] [실패] 한계 기록(limits)이 비었다", flush=True)
        return 1
    for line in result["limits"]:
        print(f"[k6] 한계: {line}", flush=True)
    print("REVIEW_PRIORITY_COMPARE_OK", flush=True)
    return 0


def compare(variant: str, labels: dict, old_elapsed: dict, missing: list) -> dict:
    out: dict = {}
    for name, spec in SAMPLES.items():
        meta = json.loads((CACHE / variant / name / "meta.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory(prefix="ax-e2e-1342-k6-") as td:
            root = Path(td)
            (root / meta["rel"]).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(CACHE / variant / name / "review.md", root / meta["rel"])
            new = items_of(root, meta["rel"], name)
        old = items_of(TWIN, spec["old"], name)
        auto, label_hit, unmatched = [], [], []
        for o in old:
            key = f"{name}#{o['no']}"
            hit = [n["no"] for n in new if near(o, n)]
            lab = (labels.get("old") or {}).get(key)
            if hit and lab is None:
                auto.append({"old": key, "new": hit})
                continue
            if lab is None:
                missing.append(f"{variant} old {key}")
                unmatched.append(key)
            elif lab.get("new"):
                label_hit.append({"old": key, "new": lab["new"], "why": lab.get("why", "")})
            else:
                unmatched.append(key)
        pri = [n["priority"] for n in new]
        dist = {p: pri.count(p) for p in dict.fromkeys(pri)}
        basis = [n["assessment"].get("basis", "") for n in new]
        top = [n for n in new if n["priority"] in ("P0", "P1")]
        verdicts = {}
        for n in top:
            key = f"{name}#{n['no']}"
            lab = (labels.get("top") or {}).get(key)
            if lab is None:
                missing.append(f"{variant} top {key}")
            else:
                verdicts[key] = lab
        real = sum(1 for v in verdicts.values() if v.get("verdict") == "실결함")
        old_sev = {k: sum(1 for o in old if o["severity"] == k) for k in ("high", "mid", "low")}
        new_sev = {k: sum(1 for n in new if n["severity"] == k) for k in ("high", "mid", "low")}
        kept = len(auto) + len(label_hit)
        out[name] = {
            "old_items": len(old), "new_items": len(new), "old_severity": old_sev, "new_severity": new_sev,
            "kept": kept, "kept_rate": round(kept / len(old), 3) if old else None,
            "kept_auto": auto, "kept_by_label": label_hit, "not_kept": unmatched,
            "priority": dist, "basis": {b: basis.count(b) for b in dict.fromkeys(basis)},
            "conditional_or_unknown": sum(1 for n in new if n["assessment"].get("basis") in ("조건부", "미확인")
                                          or n["assessment"].get("likelihood") == "미확인"),
            "assessment_errors": sum(1 for n in new if n["assessment"].get("error")),
            "top_count": len(top), "top_real": real, "top_verdicts": verdicts,
            "elapsed_new_s": meta["elapsed_s"], "elapsed_old_s": old_elapsed.get(name, "기록 없음"),
            "generated_at": meta["generated_at"], "code_rev": meta["code_rev"],
        }
        s = out[name]
        print(f"[k6] [{variant}{' 기준' if variant == PRIMARY else ' 참고'}] {name}: 옛 {len(old)}건 {old_sev} → 새 {len(new)}건 {new_sev} · 유지 {kept}/{len(old)}"
              f" (자동 {len(auto)} · 라벨 {len(label_hit)}) · 우선순위 {json.dumps(dist, ensure_ascii=False)}"
              f" · 조건부/미확인 {s['conditional_or_unknown']} · 평가 오류 {s['assessment_errors']}"
              f" · P0/P1 {len(top)}건 중 실결함 {real} · 소요 새 {meta['elapsed_s']}초 / 옛 {s['elapsed_old_s']}",
              flush=True)
    return out


if __name__ == "__main__":
    sys.exit(main())
