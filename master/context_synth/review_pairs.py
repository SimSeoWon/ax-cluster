"""`#1297` — 같은 일감의 해시별 리뷰와 종합(범위) 리뷰에서 같은 지적을 「짝 후보」로 찾는다.

한 번호만 처리하면 다른 리뷰의 같은 지적이 open 으로 남는다(실측 #1281: R951-1·R952-1 ↔ R956).
처리 경로(마감 트레일러 `review_fixes` · 직접 닫기 `review_close` · 리뷰 대응 일감 `review_tickets`)가
이 결과를 응답·노트에 **보이기만** 한다 — 상태·일감·선택 목록은 바꾸지 않는다(`#1169` 「추론하지 않는다」).

    pairs_for(root, item_ids, *, exclude=()) -> {"ok", "pairs": [{"item", "candidates": [...]}], "error"}
    line_ranges(text) -> [(a, b)]                  「423-454」·「91-99, 242-243」·「12」
    near(r1, r2, gap=NEAR) -> bool                 줄 범위가 겹치거나 gap 줄 이내

짝 판정 (사용자 결정 2026-12-19, D1):
    같은 일감          커밋 리뷰는 그 해시를 담은 마감 추적 라운드, 범위 리뷰는 문서 머리 `일감: #N`
    해시별 ↔ 종합     같은 종류끼리는 보지 않는다
    같은 파일 + 줄     줄 범위가 겹치거나 ±5줄 이내 — 종합 리뷰의 `### 해시별 지적 판정` 표가 원 지적에
                       적은 「파일:라인」도 그 원 지적의 자리로 본다(최종 코드 기준이라 줄이 밀린다)
    미결만             open·accepted — 결론 난 항목(applied·dismissed·stale)은 후보가 아니다

읽기 전용 · LLM 0. 읽기 실패는 예외가 아니라 `ok: False` + `error` 이고 호출자는 처리를 그대로 이어 간다.
[주의] 응답에 본문·절대 경로를 싣지 않는다 — 후보는 번호·파일·줄·상태만.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import fix_index as FX
from . import issue_track as IT

NEAR = 5
OPEN_STATES = ("open", "accepted")
_NUM = re.compile(r"(\d+)(?:\s*[-–~]\s*(\d+))?")


def line_ranges(text) -> list:
    """리뷰 표의 라인 칸 → [(시작, 끝)]. 숫자가 없으면 빈 목록."""
    out = []
    for m in _NUM.finditer(str(text or "")):
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else a
        out.append((min(a, b), max(a, b)))
    return out


def near(r1, r2, gap: int = NEAR) -> bool:
    """두 줄 범위가 겹치거나 `gap` 줄 이내인가."""
    return r1[0] <= r2[1] + gap and r2[0] <= r1[1] + gap


def _norm_file(f) -> str:
    return str(f or "").strip().strip("`").strip().lstrip("./")


def _locs_near(a: list, b: list) -> bool:
    """[(파일, [범위])] 두 목록에 같은 파일·가까운 줄이 하나라도 있나."""
    for fa, ra in a:
        for fb, rb in b:
            if fa and fa == fb and any(near(x, y) for x in ra for y in rb):
                return True
    return False


def _evidence_loc(text) -> tuple:
    """판정 표 근거 칸 「파일:라인」 → (파일, [범위]). 형식이 아니면 ("", [])."""
    s = str(text or "").strip().strip("`")
    f, sep, lines = s.partition(":")
    return (_norm_file(f), line_ranges(lines)) if sep else ("", [])


class _Reader:
    """색인·문서 읽기 캐시 — 한 호출 안에서만 쓴다."""

    def __init__(self, root):
        self.root = Path(root)
        self.data = FX.load(self.root)
        self.cache: dict = {}
        self.items: dict = {}
        self.issue: dict = {}
        self.verdicts: dict = {}

    def doc(self, serial):
        return self.data["docs"].get(serial)

    def state(self, item_id) -> str:
        return (self.data.get("status", {}).get(item_id) or {}).get("state", "open")

    def rows(self, serial) -> list:
        if serial not in self.items:
            d = self.doc(serial)
            self.items[serial] = FX._review_items(self.root, d, serial, self.cache) \
                if d and d.get("kind") == "review" else []
        return self.items[serial]

    def issue_of(self, serial) -> int:
        if serial not in self.issue:
            d = self.doc(serial) or {}
            n = 0
            if d.get("range"):
                n = int(d.get("issue_id") or 0)
                if not n:
                    for rs in IT._load(self.root)["records"].values():
                        for r in rs:
                            if (r.get("summary") or {}).get("serial") == serial:
                                n = r["issue_id"]
            elif d.get("commit"):
                rnd = IT.round_of_hash_any(self.root, d["commit"])
                n = rnd["issue_id"] if rnd else 0
            self.issue[serial] = n
        return self.issue[serial]

    def siblings(self, issue: int) -> tuple:
        """그 일감의 (해시별 리뷰 번호, 종합 리뷰 번호)."""
        hashes, summaries = set(), set()
        for rnd in IT.rounds(self.root, issue):
            for h in rnd.get("hashes") or []:
                if h.get("serial"):
                    hashes.add(h["serial"])
            s = (rnd.get("summary") or {}).get("serial")
            if s:
                summaries.add(s)
        for serial, d in self.data["docs"].items():
            if d.get("kind") == "review" and d.get("range") and int(d.get("issue_id") or 0) == issue:
                summaries.add(serial)
        return hashes - summaries, summaries

    def verdict_locs(self, summary_serial) -> dict:
        """종합 리뷰 판정 표의 {원 지적: (파일, [범위])}."""
        if summary_serial not in self.verdicts:
            from .review_gen import parse_verdicts
            d = self.doc(summary_serial) or {}
            f = self.root / d.get("file", "")
            body = f.read_text(encoding="utf-8", errors="replace") if f.is_file() else ""
            self.verdicts[summary_serial] = {k: _evidence_loc(v[1]) for k, v in parse_verdicts(body).items()}
        return self.verdicts[summary_serial]


def _loc(row) -> list:
    return [(_norm_file(row.get("file")), line_ranges(row.get("line")))]


def _candidates(rd: _Reader, item_id: str, exclude: set) -> list:
    pid = FX.parse_id(item_id)
    if not pid or pid[0] != "R" or pid[2] is None:
        return []
    serial = f"R{pid[1]}"
    d = rd.doc(serial)
    if not d or d.get("kind") != "review":
        return []
    row = next((r for r in rd.rows(serial) if r["id"] == item_id), None)
    issue = rd.issue_of(serial)
    if not row or not issue:
        return []
    hashes, summaries = rd.siblings(issue)
    mine = _loc(row)
    out = []
    if serial in summaries:                               # 종합 → 해시별
        verdicts = rd.verdict_locs(serial)
        for s in sorted(hashes, key=lambda x: FX.parse_id(x)[1]):
            for r in rd.rows(s):
                locs = _loc(r) + ([verdicts[r["id"]]] if r["id"] in verdicts else [])
                if _locs_near(mine, locs):
                    out.append((r, s, "hash"))
    elif serial in hashes:                                # 해시별 → 종합
        for s in sorted(summaries, key=lambda x: FX.parse_id(x)[1]):
            v = rd.verdict_locs(s).get(item_id)
            locs = mine + ([v] if v else [])
            for r in rd.rows(s):
                if _locs_near(locs, _loc(r)):
                    out.append((r, s, "summary"))
    got = []
    for r, s, kind in out:
        st = rd.state(r["id"])
        if r["id"] in exclude or r["id"] == item_id or st not in OPEN_STATES:
            continue
        got.append({"id": r["id"], "serial": s, "kind": kind, "file": r.get("file", ""),
                    "line": r.get("line", ""), "severity": r.get("severity", ""), "state": st})
    return got


def pairs_for(root, item_ids, *, exclude=(), logf=None) -> dict:
    """`item_ids` 각각의 짝 후보. 후보가 없는 항목은 결과에서 뺀다. `exclude` 는 후보에서 뺀다
    (이번에 함께 처리하는 번호)."""
    log = logf or (lambda m: None)
    ids = [str(i).strip().upper() for i in (item_ids or []) if str(i or "").strip()]
    skip = {str(i).strip().upper() for i in (exclude or ())} | set(ids)
    try:
        rd = _Reader(root)
        pairs = []
        for i in ids:
            c = _candidates(rd, i, skip)
            if c:
                pairs.append({"item": i, "candidates": c})
    except Exception as e:                                # noqa: BLE001 — 표시용 부가 정보, 처리를 막지 않는다
        log(f"[review_pairs] 짝 후보 읽기 실패 — {type(e).__name__}")
        return {"ok": False, "pairs": [], "error": f"짝 후보를 읽지 못했다 ({type(e).__name__})"}
    if pairs:
        log(f"[review_pairs] 짝 후보 — " + " · ".join(
            f"{p['item']} ↔ {', '.join(c['id'] for c in p['candidates'])}" for p in pairs))
    return {"ok": True, "pairs": pairs, "error": ""}


def summary_line(out: dict) -> str:
    """마감 노트·응답 한 줄 — 후보가 없으면 빈 문자열."""
    pairs = (out or {}).get("pairs") or []
    if not pairs:
        if (out or {}).get("error"):
            return f"짝 후보 확인 못 함 — {out['error']}"
        return ""
    n = len({c["id"] for p in pairs for c in p["candidates"]})
    body = " · ".join(f"{', '.join(c['id'] for c in p['candidates'])} ← {p['item']}" for p in pairs)
    return f"짝 후보 미결 {n}건(같은 일감 다른 리뷰의 같은 지적 — 자동으로 닫지 않는다): {body}"
