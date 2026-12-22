"""`#1321` K1 — 같은 리비전·같은 범위에서 hc-static:1(시작 리비전 선별기)과 지금 선별기를 비교한다.

입력은 일감 저장소 HEAD 의 운영 Python 전체다. 정답 집합은 진단 DB 의 상세 검사 기록(의심·사람 확정)이다.
상위 10%·20%·62개(리포트 309 비교 구간)마다 포착 수, 의심(징후 있음) 수와 후보 축소율, 채점 시간, 실패(채점 못 한 파일),
미측정 표지를 낸다. 네트워크 호출은 막고 센다(LLM 호출 0 확인). 아무것도 저장하지 않는다.
"""
from __future__ import annotations

import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

from master import health_check, health_common, health_marks  # noqa: E402

CALLS = []


def _blocked(*a, **k):
    CALLS.append(a[0] if a else k)
    raise RuntimeError("#1321 K1 — 선별 중 네트워크 호출")


def _ranked(scored: dict) -> list:
    return sorted(((sum(f["score"] for f in found), path) for path, found in scored.items() if found),
                  key=lambda x: (-x[0], x[1]))


def _truth(paths) -> tuple[set, set]:
    got = health_marks.suspects(paths)
    suspect = {x["path"] for x in got["files"]}
    confirmed = {x["path"] for x in got["files"] if any(f.get("status") == "accepted" for f in x["findings"])}
    return suspect, confirmed


def _row(name, scored, operating, seconds, suspect, confirmed) -> list:
    ranked = _ranked(scored)
    order = [p for _, p in ranked]
    flagged = len(order)
    out = [f"{name}: 채점 {len(scored)}/{len(operating)} · 실패 {len(operating) - len(scored)} · "
           f"의심 {flagged} (후보 축소율 {1 - flagged / len(operating):.1%}) · {seconds:.1f}초"]
    for label, k in (("상위 10%", round(len(operating) * 0.1)), ("상위 20%", round(len(operating) * 0.2)), ("상위 62", 62)):
        top = set(order[:k])
        out.append(f"  {label}({k}): 의심 {len(top & suspect)}/{len(suspect)} · 확정 {len(top & confirmed)}/{len(confirmed)}")
    for p in sorted(suspect):
        rank = order.index(p) + 1 if p in order else "-"
        out.append(f"  순위 {rank:>4} {'확정' if p in confirmed else '의심'} {p}")
    unmeasured = sum(1 for found in scored.values() for f in found if "미측정" in f.get("detail", ""))
    out.append(f"  미측정 표지 {unmeasured}")
    return out


def main() -> int:
    urllib.request.urlopen = _blocked
    paths = common.paths()
    rev = common.head()
    blobs, operating = health_check._static_blobs(paths, rev)
    texts = health_common._texts(paths.repo, rev, list(blobs), blobs=blobs)
    suspect, confirmed = _truth(paths)
    suspect &= operating
    confirmed &= operating

    old = common.base_static()
    t = time.perf_counter()
    before = old.score(texts, operating, operating=operating)
    t_old = time.perf_counter() - t
    t = time.perf_counter()
    after = health_check.static_scores(paths, rev)
    t_new = time.perf_counter() - t

    print(f"리비전 {rev[:12]} · 운영 Python {len(operating)} · 정답 의심 {len(suspect)} · 확정 {len(confirmed)}")
    print("\n".join(_row(f"hc-static:1(시작 {common.BASE[:7]})", before, operating, t_old, suspect, confirmed)))
    print("\n".join(_row(f"{health_common.STATIC_RULE_VERSION}(지금)", after, operating, t_new, suspect, confirmed)))
    print(f"비교 완료 · LLM 호출 {len(CALLS)}")
    return 1 if CALLS else 0


if __name__ == "__main__":
    raise SystemExit(main())
