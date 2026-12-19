"""리뷰 지적 수정 트레일러 → 원본 R 항목 applied (`#1169`, 상위 `#1170` 리뷰 대응 흐름 5단계).

리뷰 지적(R 항목)을 고친 커밋은 메시지에 트레일러 한 줄을 적는다:

    Fixes-Review: R660-1, R662-4

일감이 `issue_finish` 로 마감돼 그 커밋이 main 에 들어가면, 마감 범위 `base..end` 의 커밋 메시지에서
이 줄만 읽어 적힌 항목을 `fix_index.set_status(applied, commit=그 커밋)` 로 기록한다.

    parse_trailers(message) -> (items, bad)          순수 함수 — 줄 머리 `Fixes-Review:` 만 읽는다
    collect(repo, base, end) -> [{"commit", "items", "bad"}]   범위 커밋(오래된 것부터)
    plan_entries(scanned) -> [{"item", "commit"}]     같은 항목이 여러 커밋에 있으면 **마지막 커밋**
    apply(root, entries, ...) -> {"results", "counts", "pending"}
    summary_line(result) -> str                        마감 노트·진행 노트 한 줄
    parse_review_items(body) · missing_line(body, out) `#1176` 본문 Review-Items 줄 대비 트레일러 누락 경고(경고만)
    on_finish(root, N, repo=, base=, end=, ...)        마감 훅 — 읽기·적용·마감 추적 라운드 기록(`issue_track.set_fixes`)
                                                       `#1297` — 처리한 항목의 짝 후보(`review_pairs`)를 `pairs`·노트 한 줄로 보인다
    retry(root, round, ...)                            주기 동기화 — pending 다시 적용 · 못 읽은 범위 다시 읽기

[중요] **추론하지 않는다** — 트레일러 줄 밖의 R 번호(본문 언급·제목·일감 본문)는 읽지 않는다.
행 번호까지 적어야 한다(`R12` 만은 `bad`) — 리뷰 하나의 모든 지적을 한꺼번에 닫지 않는다.

상태 규칙 (사용자 확정 2026-12-06, 플랜 T1):

    open · accepted · stale · failed      → applied              결과 applied
    applied, 같은 커밋                     → 쓰지 않음             결과 already (재실행 무해)
    applied, 다른 커밋 · dismissed         → 쓰지 않음             결과 conflict (사람의 결정을 덮지 않는다)
    없는 번호·행                           → 쓰지 않음             결과 rejected (재시도하지 않는다)
    행 번호 없는 토큰(`R12`)               → 쓰지 않음             결과에 넣지 않고 `bad` 로 따로 싣는다(ok=False)
    색인 읽기·잠금·IO 예외                  → 쓰지 않음             결과 pending  (주기 동기화가 다시 시도)

[주의] 이 모듈은 git 읽기와 `fix_index` 쓰기만 한다 — Redmine·마감 추적 기록은 호출자 몫이다.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from . import fix_index as FX

TRAILER = "Fixes-Review"
_LINE = re.compile(r"^[ \t]*Fixes-Review[ \t]*:[ \t]*(.*?)[ \t]*$", re.I | re.M)
_ITEM = re.compile(r"^[Rr](\d+)-(\d+)$")
REVIEW_ITEMS = "Review-Items"
_ITEMS_LINE = re.compile(r"^[ \t]*Review-Items[ \t]*:[ \t]*(.*?)[ \t]*$", re.I | re.M)
_HEALTH_ITEM = re.compile(r"^[Hh](\d+)$")             # #1281 — Review-Items 에서만 받는다(트레일러는 R 만)
RESULTS = ("applied", "already", "conflict", "rejected", "pending")
RETRY = ("pending",)
FINAL = ("applied", "already", "conflict", "rejected")


class ReviewFixesError(RuntimeError):
    """범위 커밋을 읽지 못했다. [주의] 메시지에 절대 경로를 싣지 않는다."""


def parse_trailers(message: str, *, line=_LINE) -> tuple[list, list]:
    """`Fixes-Review:` 줄의 항목(`R12-3` 정규형, 등장 순·중복 제거)과 형식이 아닌 토큰."""
    items, bad = [], []
    for m in line.finditer(message or ""):
        for tok in re.split(r"[,\s]+", m.group(1)):
            if not tok:
                continue
            got = _ITEM.match(tok)
            if not got:
                bad.append(tok)
                continue
            key = f"R{int(got.group(1))}-{int(got.group(2))}"
            if key not in items:
                items.append(key)
    return items, bad


def collect(repo, base: str, end: str) -> list:
    """`base..end` 커밋의 트레일러 — 오래된 커밋부터. 트레일러 없는 커밋은 빼고 돌려준다."""
    try:
        out = subprocess.run(["git", "-C", str(repo), "log", "--reverse", "--format=%H%x00%B%x1e",
                              f"{base}..{end}"], capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=60)   # 로캘과 무관하게 읽는다(R685-4)
    except (OSError, subprocess.SubprocessError) as e:
        raise ReviewFixesError(f"git log 실행 실패 — {type(e).__name__}") from e
    if out.returncode != 0:
        raise ReviewFixesError(f"git log 실패(rc={out.returncode}) — {(out.stderr or '').strip()[-200:]}")
    scanned = []
    for rec in out.stdout.split("\x1e"):
        rec = rec.strip("\n")
        if not rec or "\x00" not in rec:
            continue
        sha, body = rec.split("\x00", 1)
        items, bad = parse_trailers(body)
        if items or bad:
            scanned.append({"commit": sha.strip(), "items": items, "bad": bad})
    return scanned


def plan_entries(scanned: list) -> list:
    """적용할 (항목, 커밋) — 같은 항목이 여러 커밋에 있으면 범위의 마지막 커밋이 그 수정이다."""
    last = {}
    for s in scanned:
        for item in s.get("items") or []:
            last.pop(item, None)                       # 순서를 마지막 등장 기준으로
            last[item] = s["commit"]
    return [{"item": k, "commit": v} for k, v in last.items()]


def _same_commit(a: str, b: str) -> bool:
    a, b = (a or "").lower(), (b or "").lower()
    return bool(a and b) and (a.startswith(b) or b.startswith(a))


def apply(root, entries: list, *, issue_id=None, branch: str = "", by: str = "review_fixes",
          set_status=None, load=None, logf=None) -> dict:
    """항목마다 상태 규칙대로 기록한다. 예외를 올리지 않는다 — 결과 사전에 담는다.

    `set_status`·`load` 는 대역 자리(기본 `fix_index`). 결과 항목: `item`·`commit`·`result`·`why`.
    """
    log = logf or (lambda m: None)
    set_status = set_status or FX.set_status
    load = load or FX.load
    results = []
    try:
        status = (load(root) or {}).get("status") or {}
    except Exception as e:                              # noqa: BLE001 — FixIndexError·OSError: 전부 재시도
        why = f"색인 읽기 실패 — {type(e).__name__}: {e}"[:300]
        log(f"[review_fixes] [주의] {why} · {len(entries)}건 재시도 대기")
        results = [{"item": x["item"], "commit": x["commit"], "result": "pending", "why": why} for x in entries]
        return _pack(results)
    note = f"#{issue_id} 마감 — 커밋 트레일러 {TRAILER}" if issue_id else f"커밋 트레일러 {TRAILER}"
    for x in entries:
        item, commit = x["item"], x["commit"]
        cur = status.get(item) or {"state": "open"}
        state = cur.get("state") or "open"
        if state == "applied":
            if _same_commit(cur.get("commit", ""), commit):
                results.append({"item": item, "commit": commit, "result": "already", "why": ""})
            else:
                why = f"이미 applied(커밋 {(cur.get('commit') or '없음')[:12]})"
                results.append({"item": item, "commit": commit, "result": "conflict", "why": why})
            continue
        if state == "dismissed":
            results.append({"item": item, "commit": commit, "result": "conflict",
                            "why": "dismissed(기각) — 사람의 결정을 덮지 않는다"})
            continue
        try:
            got = set_status(root, item, "applied", note=note, by=by, branch=branch, commit=commit, logf=log)
        except Exception as e:                          # noqa: BLE001 — 잠금·IO: 재시도
            results.append({"item": item, "commit": commit, "result": "pending",
                            "why": f"{type(e).__name__}: {e}"[:300]})
            continue
        if isinstance(got, dict) and got.get("ok"):
            results.append({"item": item, "commit": commit, "result": "applied", "why": ""})
        else:
            why = (got or {}).get("reason") if isinstance(got, dict) else f"반환 형식 오류 {got!r}"
            results.append({"item": item, "commit": commit, "result": "rejected", "why": str(why)[:300]})
    out = _pack(results)
    log(f"[review_fixes] {summary_line(out)}")
    return out


def _pack(results: list) -> dict:
    counts = {k: 0 for k in RESULTS}
    for r in results:
        counts[r["result"]] += 1
    return {"results": results, "counts": counts,
            "pending": [r for r in results if r["result"] in RETRY],
            "ok": counts["conflict"] == counts["rejected"] == counts["pending"] == 0}


def summary_line(result: dict) -> str:
    """`리뷰 지적 처리: applied 2 · already 0 · 충돌 1 · 거절 0 · 재시도 대기 0 — 충돌 R12-3(dismissed …)`.

    `scan_and_apply` 반환의 `bad`(형식 아닌 토큰)·`scan_error`(범위 읽기 실패)도 건수·사유로 싣는다(R685-7).
    """
    c = result.get("counts") or {}
    head = (f"리뷰 지적 처리({TRAILER}): applied {c.get('applied', 0)} · already {c.get('already', 0)} · "
            f"충돌 {c.get('conflict', 0)} · 거절 {c.get('rejected', 0)} · 재시도 대기 {c.get('pending', 0)}")
    if result.get("bad"):
        head += f" · 형식 아닌 토큰 {len(result['bad'])}"
    if result.get("scan_error"):
        head += f" · 범위 읽기 실패 — {str(result['scan_error'])[:200]}"
    bad = [f"{r['item']}({r['why']})" for r in result.get("results") or ()
           if r["result"] in ("conflict", "rejected", "pending")]
    return head + (" — " + " · ".join(bad) if bad else "")


def scan_and_apply(root, repo, base: str, end: str, *, issue_id=None, branch: str = "", by: str = "",
                   logf=None, **kw) -> dict:
    """마감 훅 본체 — 범위 커밋을 읽고 적용한다. 반환에 `entries`(항목·커밋)와 `bad`(형식 아닌 토큰)를 싣는다.

    범위를 못 읽으면 `scan_error` 를 싣고 적용하지 않는다(재시도는 호출자가 다시 읽어서 한다).
    """
    log = logf or (lambda m: None)
    try:
        scanned = collect(repo, base, end)
    except ReviewFixesError as e:
        log(f"[review_fixes] [주의] 범위 {base[:12]}..{end[:12]} 를 못 읽었다 — {e}")
        return {"scan_error": str(e), "entries": [], "bad": [], "results": [], "counts": {k: 0 for k in RESULTS},
                "pending": [], "ok": False}
    entries = plan_entries(scanned)
    bad = [{"commit": s["commit"], "token": t} for s in scanned for t in s.get("bad") or ()]
    if not entries:
        log(f"[review_fixes] 범위 {base[:12]}..{end[:12]} — {TRAILER} 트레일러 없음"
            + (f" · 형식 아닌 토큰 {len(bad)}" if bad else ""))
        out = _pack([])
    else:
        log(f"[review_fixes] 범위 {base[:12]}..{end[:12]} — 트레일러 항목 {len(entries)}"
            + (f" · 형식 아닌 토큰 {len(bad)}" if bad else ""))
        out = apply(root, entries, issue_id=issue_id, branch=branch, by=by or "review_fixes", logf=logf, **kw)
    out.update(entries=entries, bad=bad)
    if bad:
        out["ok"] = False
    return out


def parse_review_items(body: str) -> tuple[list, list]:
    """`#1176` — 일감 본문의 `Review-Items:` 줄(여러 줄이면 합침) 항목과 형식 아닌 토큰. 트레일러와 같은 문법.

    [중요] 그 줄만 읽는다 — 본문의 다른 R 번호는 추론하지 않는다(`#1169` 원칙).
    `#1281` — 확정 건강도 H 번호(`H4`)도 받아 R 뒤에 둔다. `Fixes-Review` 트레일러는 여전히 R 만이다.
    """
    items, bad = parse_trailers(body, line=_ITEMS_LINE)
    rest = []
    for tok in bad:
        got = _HEALTH_ITEM.match(tok)
        if got is None:
            rest.append(tok)
        elif f"H{int(got.group(1))}" not in items:
            items.append(f"H{int(got.group(1))}")
    return items, rest


def missing_line(body: str, out: dict) -> str:
    """`#1176` — 본문 `Review-Items` 중 범위 트레일러에 없는 항목을 알리는 마감 노트 한 줄. 없으면 "".

    경고만 한다 — 적용·결과·`ok` 를 바꾸지 않는다. 트레일러에만 있는 항목은 알리지 않는다. 범위를 못 읽었으면
    (`scan_error`) 대조하지 않는다(그 사실은 `note_line` 이 이미 알린다).
    """
    declared, bad = parse_review_items(body)
    if not (declared or bad) or out.get("scan_error"):
        return ""
    fixed = {e["item"] for e in out.get("entries") or ()}
    # #1281 — H 는 트레일러로 닫지 않는다(#1282 전까지 대조하지 않는다)
    missing = [x for x in declared if x not in fixed and not x.startswith("H")]
    parts = []
    if missing:
        parts.append(f"리뷰 항목 누락 — {REVIEW_ITEMS} 에 있고 트레일러에 없다: " + ", ".join(missing))
    if bad:
        parts.append(f"{REVIEW_ITEMS} 형식 아닌 토큰 " + ", ".join(bad[:5]))
    return " · ".join(parts)


def note_line(out: dict) -> str:
    """마감·진행 노트에 붙일 한 줄. 트레일러도 실패도 없으면 빈 문자열(노트 형식 그대로)."""
    if out.get("scan_error"):
        line = f"리뷰 지적 처리({TRAILER}): 범위를 못 읽었다 — {out['scan_error'][:200]}"
        # R685-8 — 기록이 실패하면 라운드에 scan_error 가 없어 주기 동기화가 다시 읽지 않는다
        if out.get("record_error"):
            return line + f" · [주의] 마감 추적 기록 실패 — {out['record_error'][:200]}"
        return line + " · 주기 동기화가 다시 읽는다"
    if not (out.get("entries") or out.get("bad") or out.get("results")):
        # R888-1·R893-1 — 빈 결과라도 기록이 실패했으면 그 경고는 남긴다
        if out.get("record_error"):
            return f"리뷰 지적 처리({TRAILER}): [주의] 마감 추적 기록 실패 — {out['record_error'][:200]}"
        return ""
    line = summary_line(out)
    if out.get("bad"):
        line += " · 토큰 " + ", ".join(f"{b['token']}({b['commit'][:12]})" for b in out["bad"][:5])
    if out.get("pending"):
        line += " · 재시도 대기 항목은 주기 동기화가 다시 시도한다"
    if out.get("record_error"):
        line += f" · [주의] 마감 추적 기록 실패 — {out['record_error'][:200]}"
    return line


def _record(root, issue_id, out: dict, *, round, logf, rescanned: bool = False) -> dict:      # noqa: A002
    """처리 결과를 마감 추적 라운드에 남긴다. `rescanned` 면 빈 결과도 써서 지난 scan_error 를 지운다(R685-9)."""
    from . import issue_track as IT
    if not (rescanned or out.get("scan_error") or out.get("entries") or out.get("bad")):
        return out
    try:
        rec = IT.set_fixes(root, issue_id, results=out.get("results") or [], bad=out.get("bad"),
                           scan_error=out.get("scan_error", ""), round=round, logf=logf)
    except Exception as e:                              # noqa: BLE001 — IssueTrackError 포함
        rec = {"ok": False, "why": f"{type(e).__name__}: {e}"}
    if not rec.get("ok"):
        out["record_error"] = str(rec.get("why") or rec.get("reason"))[:300]
        out["ok"] = False
    return out


def on_finish(root, issue_id, *, repo, base: str, end: str, branch: str = "", round=None,  # noqa: A002
              by: str = "issue_flow.finish", logf=None, **kw) -> dict:
    """마감 훅 — 범위 트레일러를 적용하고 결과를 마감 추적 라운드에 남긴다. 예외를 올리지 않는다.

    반환: `scan_and_apply` 결과 + `line`(노트 한 줄, 없으면 "") + 실패 시 `record_error`.
    """
    out = scan_and_apply(root, repo, base, end, issue_id=issue_id, branch=branch, by=by, logf=logf, **kw)
    out = _record(root, issue_id, out, round=round, logf=logf)
    out["line"] = note_line(out)
    _attach_pairs(root, out, logf=logf)
    return out


def _attach_pairs(root, out: dict, *, logf=None) -> None:
    """`#1297` — 트레일러로 처리한 항목의 짝 후보(같은 일감 다른 리뷰의 같은 지적·미결)를 `pairs` 와
    노트 한 줄에 싣는다. **보이기만 한다** — 후보를 applied 로 기록하지 않는다(트레일러 밖 번호는 읽지 않는다).
    짝이 없으면 응답·노트는 그대로다."""
    done = [r["item"] for r in out.get("results") or () if r.get("result") in ("applied", "already")]
    if not done:
        return
    from . import review_pairs as RP
    got = RP.pairs_for(root, done, exclude=[e["item"] for e in out.get("entries") or ()], logf=logf)
    extra = RP.summary_line(got)
    if not extra:
        return
    out["pairs"] = got.get("pairs") or []
    if got.get("error"):
        out["pairs_error"] = got["error"]
    out["line"] = (out.get("line") or "") + " · " + extra


def retry(root, rnd: dict, *, repo=None, by: str = "issue_progress.sync", logf=None, **kw) -> dict | None:
    """열린 라운드의 미처리 항목을 다시 시도한다. 할 일이 없으면 None.

    `pending` 항목은 같은 (항목, 커밋)으로 다시 적용하고, 마감 때 범위를 못 읽었으면(`scan_error`)
    `repo`(추적 미러)에서 다시 읽는다 — `repo` 가 없으면 그 라운드는 다음 회차로 미룬다.
    """
    from . import issue_track as IT
    n, rnum = rnd["issue_id"], rnd["round"]
    if IT.fixes_need_scan(rnd):
        if repo is None:
            return None
        out = scan_and_apply(root, repo, rnd["base"], rnd["end"], issue_id=n,
                             branch=f"issue/{n}", by=by, logf=logf, **kw)
        out = _record(root, n, out, round=rnum, logf=logf, rescanned=not out.get("scan_error"))
        out["line"] = note_line(out)
        return out
    else:
        todo = IT.pending_fixes(rnd)
        if not todo:
            return None
        out = apply(root, todo, issue_id=n, branch=f"issue/{n}", by=by, logf=logf, **kw)
        out["entries"] = todo    # R685-10 — bad 는 싣지 않는다: set_fixes(bad=None) 가 마감 때 기록을 보존한다
    out = _record(root, n, out, round=rnum, logf=logf)
    out["line"] = note_line(out)
    return out

