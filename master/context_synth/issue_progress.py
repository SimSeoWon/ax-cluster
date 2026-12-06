"""일감 마감 추적 ↔ 리뷰 큐 동기화 · 해시별 진행 노트 (`#884` T3).

사용자 결정(2026-11-04): 작업 세션이 마감 해시를 등록하고 떠나면(T1), 색인기가 그 커밋 리뷰를
우선순위 10 으로 넣는다(T2). 이 모듈은 **리뷰 큐 소비자 쪽**에서 추적 기록을 큐에 맞추고, 해시의
커밋 리뷰가 끝날 때마다(done · abandoned — *"abandoned 도 끝난 것으로 보고 노트에 쓴다"* · skipped 도
적는다) 그 일감에 **짧은 진행 노트**를 남긴다. 회차의 해시가 모두 종결되면 **종합 리뷰(T4)를
등재**하고 그 진행을 회차의 summary 에 옮긴다 — 리뷰 자체는 리뷰 큐 소비자(`review_runner.run_range`)가 한다.

    sync_issue_tracks(paths, *, noter=None, watermark=None, logf=None, clock=None) -> dict

`review_runner.main` 이 소비자 잠금 안에서 **drain 앞**(`retry_range_notes` 바로 뒤)과 **drain 뒤**에
한 번씩 부른다 — 이번 회차에 끝난 리뷰의 노트가 같은 회차에 나간다. LLM 0.

## 한 라운드에서 하는 일 (`issue_track.open_rounds` 전부)

    ① 큐 → 해시   waiting·queued 해시의 `commit:<sha>` 항목이
                     done        → done (R 번호 · 지적 수 — fix_index)
                     abandoned   → abandoned (why = last_why)
                     pending·running·failed 이고 해시가 waiting → `issue_link.apply`(우선순위 10 · queued)
    ② 걷기 커서   waiting 이고 큐 항목이 없는 해시를 색인기의 **커밋 걷기**가 이미 지나갔으면
                   (`index.analyzed_commit` 의 조상이거나 커서 밖 완료 목록 `analyzed_beyond.json` 에 있으면)
                   → skipped("색인 커서 통과 · 리뷰 미등재"). 🔴 #950 — 종전 기준은 워터마크
                   (`index.last_indexed_commit`)였는데, 그것은 「전 그룹 합성 완료」 표시라 이벤트 끝으로
                   한 번에 찍히고 걷기(리뷰 등재가 일어나는 곳)가 멈춰 있어도 앞설 수 있다 — 실측 2026-11-14
                   #368: 걷기가 `5805b748` 에서 멈춘 사이 워터마크가 `fc700c28` 로 앞서 `902f4e99` 를 조기 종결했다.
                   커서가 비면 색인기와 같은 규칙으로 워터마크를 출발점으로 쓴다(`consumer` 이행 폴백).
                   미러(`paths.repo`)에 그 커밋이 아직 없으면 그대로 waiting(미러 지연, `#880`)
                   #932: 등록 후30분에도 없으면 별도 사유·알림 표시에 기록, 일감 노트1회. 상태는 대기 유지.
                   워터마크 없음도 부재를 검사하며 Git조회 오류는 부재와 구분한다. 도착하면 기존 흐름으로 복구.
    ③ 노트        종결됐는데 noted=False 인 해시를 **라운드당 노트 하나**로 묶어 남긴다.
                   성공하면 각 해시 noted=True · 실패(`[주의]` 로 시작하는 결과 또는 예외)면 그대로 둬서
                   다음 회차가 다시 한다

    ④ 종합 등재   (T4) 해시가 전부 done·abandoned·skipped 이고 summary 가 waiting(또는 failed)이면
                   `kind=range` key `<base>..<end>` · 우선순위 10 · meta `{issue_id, base, end, issue_round,
                   track: True}` 로 등재하고 summary → queued(item_id). 멱등 — 이미 우리 항목이면 그대로 잇는다
    ⑤ 종합 추적   (T4) 큐 항목 running → summary running · pending(실패 뒤 재시도 포함) → queued ·
                   done → **노트가 남은 뒤** done(R 번호 · noted) · abandoned → 포기 노트가 남은 뒤
                   abandoned(noted). 노트 실패면 summary 를 닫지 않고 다음 회차가 다시 한다 —
                   닫힌 회차는 `open_rounds` 에 안 나와서 그 뒤로는 고칠 자리가 없다
                   항목이 큐에서 사라졌으면 summary → waiting(다음 회차가 다시 등재)

## [중요] 같은 범위의 옛 범위 항목 (`#879` 경로 · 큐 id 는 `range:<base>..<end>` 하나뿐이다)

`review_queue.enqueue` 는 pending·running·done 항목을 그대로 돌려준다. 우리 것(meta `track` ·
같은 일감 · 같은 회차)이 아니면:

    pending    채택 — 우선순위 10 · meta 에 `issue_round`·`track` 을 합친다(아직 아무도 리뷰하지 않았다)
    running    기다린다(summary waiting 유지) — 이미 꺼낸 소비자는 옛 meta 로 돈다
    done       🔴 **재사용하지 않는다** — 해시 지적 판정이 없는 리뷰를 종합 리뷰로 받으면 사용자 결정 「B」가
               조용히 빠진다. summary → failed + `[중요]` 로그. 큐는 done 항목을 재등재하지 않으므로
               (`enqueue` 계약) 다시 돌리는 것은 사람 몫이다 — 그 항목이 pending 으로 돌아오면 다음 회차가 채택한다
    다른 일감  done 과 같다(failed)

문서 쪽 재사용(`find_range_review`)도 같은 원칙이다 — 종합 리뷰 항목은 그 일감·회차의 머리말 줄이 있는
문서만 재사용한다.

[중요] 노트는 자동 경로로 세션이 읽는 글이다 — **사실만 적고 명령형을 쓰지 않는다**
(`~/CLAUDE.md` 「자동 경로로 LLM 에게 보내는 글에 명령형을 쓰지 않는다」).
🔴 [중요] 기본 noter(실 Redmine)는 **레지스트리에 등록된 트윈 루트에서만** 쓴다 — `review_runner.
notify_range` 와 같은 가드(2026-11-03 임시 디렉토리 테스트가 실제 #879 에 노트를 남겼다).
[중요] 소비자를 깨지 않는다 — 추적 파일이 깨졌거나(`IssueTrackError`) 라운드 하나가 예외를 내도
크게 찍고 다음 라운드로 간다. 추적 파일이 없으면 잠금 파일도 만들지 않고 돌아간다.
[주의] 추적에 없는 큐 항목은 건드리지 않는다.
"""
from __future__ import annotations

import math
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path

from . import issue_link as il
from . import issue_track as it
from . import review_queue as rq

WATERMARK_SKIP_WHY = "색인 커서 통과 · 리뷰 미등재"      # 이름은 호환용(#950 — 기준은 걷기 커서)
# `master.events.consumer.BEYOND_FILE` 과 같은 이름 — 무거운 import 를 피하려 여기 적고 검사가 대조한다
BEYOND_FILE = "analyzed_beyond.json"
MISSING_COMMIT_GRACE_SECONDS = 30 * 60
MISSING_COMMIT_WHY = "등록 후 30분 이상 미러에 커밋이 없음 · 리뷰 대기 유지"
SUMMARY_PRIORITY = il.PRIORITY          # 종합 리뷰도 일감 마감 해시와 같은 10 (사용자 결정 2026-11-04)
STALE_RANGE_WHY = ("같은 범위의 옛 범위 리뷰 항목이 이미 {state} — 해시 지적 판정이 없는 리뷰라 종합 리뷰로 "
                   "받지 않는다 · 큐는 done 항목을 재등재하지 않는다")
_SEV = (("high", "높음"), ("mid", "중간"), ("low", "낮음"))
_WHY_MAX = 100


def _default_noter(issue_id, *, notes: str) -> str:
    from .. import redmine                                         # noqa: PLC0415
    return redmine.update_issue(int(issue_id), notes=notes)


def _git(repo, *args) -> int:
    try:
        return subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                              text=True, timeout=30).returncode
    except (OSError, subprocess.SubprocessError):
        return -1


class CommitLookupError(RuntimeError):
    """미러 조회 자체가 실패했다. 커밋 부재로 판정하지 않는다."""


def _has_commit(repo, sha: str) -> bool:
    """정상 Git 응답의 명시적 missing만 False. 저장소·권한·프로세스 오류는 예외다.

    cat-file -e는 부재와 저장소 실패가 모두 rc128이어서 알림 근거로 쓰지 않는다.
    batch-check는 정상 저장소의 부재를 rc0의 '<입력> missing'으로 구분한다.
    """
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", sha):
        raise CommitLookupError("미러 커밋 조회 실패 — 40자리 해시가 아니다")
    expr = f"{sha}^{{commit}}"
    try:
        out = subprocess.run(["git", "-C", str(repo), "cat-file", "--batch-check=%(objecttype)"],
                             input=expr + "\n", capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        raise CommitLookupError(f"미러 커밋 조회 실패 — {type(e).__name__}: {e}") from e
    if out.returncode != 0 or out.stderr.strip():
        why = out.stderr.strip() or "출력 없음"
        raise CommitLookupError(f"미러 커밋 조회 실패 (rc={out.returncode}) — {why[:200]}")
    answer = out.stdout.strip()
    if answer == "commit":
        return True
    if answer == f"{expr} missing":
        return False
    raise CommitLookupError(f"미러 커밋 조회 실패 — 예상하지 않은 응답 {answer[:160]!r}")


def _missing_expired(rnd: dict, now: float, log) -> bool:
    """등록 시각에서 30분. 없거나 잘못된·미래 시각은 부재 기한의 증거가 아니다."""
    try:
        registered = datetime.fromisoformat(str(rnd.get("registered_at") or ""))
        if registered.tzinfo is None or not math.isfinite(now):
            raise ValueError("시간대 또는 현재 시각이 없다")
        age = now - registered.timestamp()
        if age < 0:
            raise ValueError("등록 시각이 현재보다 미래다")
    except (TypeError, ValueError, OverflowError) as e:
        log(f"[issue-progress] [주의] #{rnd['issue_id']} 회차 {rnd['round']} "
            f"부재 기한 판정 불가 — registered_at 오류({e}) · 대기 유지")
        return False
    log(f"[issue-progress] #{rnd['issue_id']} 회차 {rnd['round']} 부재 기한 판정 "
        f"등록 후 {age:.0f}초 / {MISSING_COMMIT_GRACE_SECONDS}초")
    return age >= MISSING_COMMIT_GRACE_SECONDS


def _cursor_of(paths, logf) -> tuple:
    """#950 — `(걷기 커서, 커서 밖 완료 집합)`. 못 읽으면 `("", set())`(건너뜀 판정 안 함).

    커서는 트윈 `config.yaml` 의 `index.analyzed_commit`. 비어 있으면 색인기와 같은 이행 폴백으로
    `index.last_indexed_commit` 을 쓴다(그 값을 출발점 삼아 색인기가 걷는다). 커서 밖 목록은 **적힌 커서가
    지금 커서와 같을 때만** 쓴다(`consumer._read_beyond` 와 같은 규칙 — 다르면 버린다)."""
    try:
        from ..projects.config import ProjectConfig                # noqa: PLC0415
        cfg = getattr(paths, "config", None) or Path(paths.root) / "config.yaml"
        if not Path(cfg).is_file():
            return "", set()
        c = ProjectConfig.load(Path(cfg))
        cursor = (c.analyzed_commit or "").strip().lower()
        if not cursor and (c.last_indexed_commit or "").strip():
            cursor = c.last_indexed_commit.strip().lower()
            logf(f"[issue-progress] 걷기 커서가 비어 워터마크 {cursor[:12]} 를 기준으로 쓴다(색인기와 같은 폴백)")
    except Exception as e:                                          # noqa: BLE001
        logf(f"[issue-progress] [주의] 색인 걷기 커서를 읽지 못했다 — 건너뜀 판정 생략: "
             f"{type(e).__name__}: {e}")
        return "", set()
    walked: set = set()
    p = Path(paths.root) / BEYOND_FILE
    if cursor and p.is_file():
        try:
            import json                                             # noqa: PLC0415
            data = json.loads(p.read_text(encoding="utf-8"))
            if str(data.get("cursor") or "").strip().lower() == cursor:
                walked = {str(x).strip().lower() for x in data.get("walked") or []}
        except Exception as e:                                      # noqa: BLE001
            logf(f"[issue-progress] [주의] {BEYOND_FILE} 를 읽지 못했다 — 커서 조상만 본다: "
                 f"{type(e).__name__}: {e}")
    return cursor, walked


def _short(text, limit: int = _WHY_MAX) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= limit else s[:limit - 1] + "…"


def _done_note(item: dict) -> str:
    for h in reversed(item.get("history") or []):
        if h.get("result") == "done":
            return str(h.get("note") or "")
    return ""


def _review_facts(root, sha: str) -> tuple:
    """(R 번호, 지적 수|None, 심각도 사전). 번호가 없으면 한 번 훑고(`sweep`, 멱등) 다시 찾는다."""
    from . import fix_index as fx                                   # noqa: PLC0415
    serial = fx.serial_for_commit(root, sha)
    if not serial:
        fx.sweep(root)
        serial = fx.serial_for_commit(root, sha)
    if not serial:
        return "", None, {}
    doc = fx.get_doc(root, serial)
    if not doc.get("ok"):
        return serial, None, {}
    return serial, len(doc.get("items_detail") or []), dict(doc.get("severity") or {})


def _sync_round(paths, rnd: dict, by_key: dict, wm: str, counts: dict, log, now: float,
                walked: frozenset = frozenset()) -> set:
    """①② — 한 라운드의 해시를 큐·걷기 커서에 맞춘다. 예외는 호출부가 잡는다.

    `wm` 은 색인 걷기 커서(#950 — 이름은 종전 그대로), `walked` 는 커서 밖 완료 집합."""
    root = paths.root
    n, rnum = rnd["issue_id"], rnd["round"]
    tag = f"#{n} 회차 {rnum}"
    repo = paths.repo
    # [DOC] #917(R240-8): 워터마크가 미러에 있는지는 해시마다 같은 답이다 — 처음 필요할 때 한 번만
    #       묻고(git 호출 1회) 없으면 [주의] 를 회차당 한 줄만 남긴다. 필요 없으면(대기 해시 0) 묻지 않는다.
    wm_present = None
    missing = set()
    for h in rnd["hashes"]:
        sha, cur = h["sha"], h["state"]
        if cur in it.HASH_TERMINAL:
            continue
        item = by_key.get(sha)
        if item is not None:
            if h.get("mirror_missing") and not h["mirror_missing"].get("recovered_at"):
                try:
                    if _has_commit(repo, sha):
                        got = it.clear_hash_missing(root, n, sha, round=rnum, logf=log)
                        counts["missing_recovered" if got.get("ok") else "errors"] += 1
                except CommitLookupError as e:
                    counts["errors"] += 1
                    log(f"[issue-progress] [주의] {tag} {sha[:12]} {e} · 부재 알림 판정 생략")
            st = item.get("state")
            if st == "done":
                serial, findings, _ = _review_facts(root, sha)
                why = "" if serial else _short(_done_note(item)) or "리뷰 번호 없음"
                res = it.set_hash(root, n, sha, state="done", serial=serial, findings=findings,
                                  why=why, round=rnum, logf=log)
                counts["done" if res.get("ok") else "errors"] += 1
                log(f"[issue-progress] {tag} {sha[:12]} 큐 done → done"
                    + (f" · {serial} · 지적 {findings}" if serial else f" · {why}")
                    + ("" if res.get("ok") else f" — 거절 {res.get('reason')}: {res.get('why')}"))
            elif st == "abandoned":
                why = _short(item.get("last_why")) or "사유 미기록"
                res = it.set_hash(root, n, sha, state="abandoned", why=why, round=rnum, logf=log)
                counts["abandoned" if res.get("ok") else "errors"] += 1
                log(f"[issue-progress] {tag} {sha[:12]} 큐 abandoned → abandoned · {why}"
                    + ("" if res.get("ok") else f" — 거절 {res.get('reason')}: {res.get('why')}"))
            elif cur == "waiting":
                # T2 와 같은 연결(우선순위 10 · meta · queued) — 코드를 복제하지 않고 그 함수를 부른다
                res = il.apply(root, n, rnum, sha, item, log)
                counts["queued" if res.get("ok") else "errors"] += 1
                log(f"[issue-progress] {tag} {sha[:12]} 큐 {st} → 연결"
                    + (f" (우선순위 {res.get('priority')})" if res.get("ok")
                       else f" 실패 {res.get('reason')}: {res.get('why')}"))
            else:
                counts["unchanged"] += 1      # queued + 큐 진행 중 — 할 일 없다
            continue
        # ② 큐 항목 없음
        try:
            present = _has_commit(repo, sha)
        except CommitLookupError as e:
            counts["errors"] += 1
            log(f"[issue-progress] [주의] {tag} {sha[:12]} {e} · 부재 알림 판정 생략")
            continue
        if not present:
            counts["unchanged"] += 1
            log(f"[issue-progress] {tag} {sha[:12]} 미러에 아직 없다 — {cur} 유지(미러 지연)")
            if _missing_expired(rnd, now, log):
                got = it.set_hash_missing(root, n, sha, MISSING_COMMIT_WHY, round=rnum, logf=log)
                if got.get("ok"):
                    missing.add(sha)
                    counts["missing"] += 1
                else:
                    counts["errors"] += 1
            continue
        if h.get("mirror_missing") and not h["mirror_missing"].get("recovered_at"):
            got = it.clear_hash_missing(root, n, sha, round=rnum, logf=log)
            counts["missing_recovered" if got.get("ok") else "errors"] += 1
        if cur == "queued":
            counts["unchanged"] += 1
            log(f"[issue-progress] [주의] {tag} {sha[:12]} queued 인데 큐에 항목이 없다 — 그대로 둔다")
            continue
        if sha in walked:
            res = it.set_hash(root, n, sha, state="skipped", why=WATERMARK_SKIP_WHY,
                              round=rnum, logf=log)
            counts["skipped" if res.get("ok") else "errors"] += 1
            log(f"[issue-progress] {tag} {sha[:12]} 커서 밖 완료 목록에 있다 · 큐 항목 없음 → skipped"
                + ("" if res.get("ok") else f" — 거절 {res.get('reason')}: {res.get('why')}"))
            continue
        if not wm:
            counts["unchanged"] += 1
            continue
        if wm_present is None:
            wm_present = _has_commit(repo, wm)
            if not wm_present:
                log(f"[issue-progress] [주의] {tag} 색인 커서 {wm[:12]} 가 미러에 없다 — 이 회차 판정 생략")
        if not wm_present:
            counts["unchanged"] += 1
            continue
        if _git(repo, "merge-base", "--is-ancestor", sha, wm) == 0:
            res = it.set_hash(root, n, sha, state="skipped", why=WATERMARK_SKIP_WHY,
                              round=rnum, logf=log)
            counts["skipped" if res.get("ok") else "errors"] += 1
            log(f"[issue-progress] {tag} {sha[:12]} 색인 커서 {wm[:12]} 통과 · 큐 항목 없음 → skipped"
                + ("" if res.get("ok") else f" — 거절 {res.get('reason')}: {res.get('why')}"))
        else:
            counts["unchanged"] += 1
            log(f"[issue-progress] {tag} {sha[:12]} 색인 걷기가 아직 안 지났다(커서 {wm[:12]}) — {cur} 유지")
    return missing


def _note_missing_round(paths, rnd: dict, verified: set, noter, counts: dict, log) -> None:
    """#932 이번 조회에서도 없는 해시 중 미알림 항목만 한 노트로. 종결 노트와 표시는 별개다."""
    fresh = [h for h in rnd["hashes"] if h["sha"] in verified
             and h["state"] not in it.HASH_TERMINAL and h.get("mirror_missing")
             and not h["mirror_missing"].get("noted") and not h["mirror_missing"].get("recovered_at")]
    if not fresh:
        return
    n, rnum = rnd["issue_id"], rnd["round"]
    if noter is None:
        counts["note_skipped"] += 1
        log(f"[issue-progress] [주의] #{n} 회차 {rnum} 미러 부재 노트 생략 — 등록된 트윈 루트가 아니다")
        return
    text = (f"해시 리뷰 대기 알림 (회차 {rnum}) — 등록 후 30분 이상 미러에 커밋이 없음\n"
            + "\n".join(f"- `{h['sha']}` — {h['mirror_missing']['why']}" for h in fresh)
            + "\n해시 상태는 대기 중이며 종합 리뷰는 아직 진행되지 않았다. 미러 도착 뒤 기존 추적이 이어진다.")
    try:
        out = str(noter(n, notes=text))
    except Exception as e:                                          # noqa: BLE001
        out = f"[주의] {type(e).__name__}: {e}"
    if out.startswith("[주의]"):
        counts["note_failed"] += 1
        log(f"[issue-progress] [중요] #{n} 회차 {rnum} 미러 부재 노트 실패 — 다음 회차 재시도: {out[:160]}")
        return
    counts["missing_notes"] += 1
    for h in fresh:
        got = it.set_hash_missing(paths.root, n, h["sha"], h["mirror_missing"]["why"],
                                  noted=True, round=rnum, logf=log)
        if not got.get("ok"):
            counts["errors"] += 1
            log(f"[issue-progress] [중요] #{n} 회차 {rnum} 부재 노트 게시 뒤 표시 실패 — 중복 가능: {got}")
    log(f"[issue-progress] #{n} 회차 {rnum} 미러 부재 노트 게시 · 해시 {len(fresh)}건 · {out[:60]}")


def note_text(root, rnd: dict, fresh: list) -> str:
    """라운드의 진행 노트 — 머리줄(끝난 수·남은 수) + 새로 종결된 해시 한 줄씩. 사실만 적는다."""
    total = len(rnd["hashes"])
    left = len(it.pending_hashes(rnd))
    lines = [f"해시 리뷰 진행 (회차 {rnd['round']}) — {total - left}/{total} 끝남 · 남은 {left}"]
    for h in fresh:
        head = f"- `{h['sha'][:12]}`"
        st = h["state"]
        if st == "done":
            serial, findings = h.get("serial") or "", h.get("findings")
            sev = {}
            if serial:
                try:
                    _s, f2, sev = _review_facts(root, h["sha"])
                    findings = f2 if f2 is not None else findings
                except Exception:                                   # noqa: BLE001 — 건수는 보조 정보다
                    sev = {}
            if serial:
                body = f" {serial}"
                if findings is not None:
                    body += f" · 지적 {findings}"
                    if sev:
                        body += " (" + "·".join(f"{lab} {sev.get(k, 0)}" for k, lab in _SEV) + ")"
                lines.append(head + body)
            else:
                lines.append(head + f" 완료 — {_short(h.get('why')) or '리뷰 번호 없음'}")
        elif st == "abandoned":
            lines.append(head + f" 포기 — {_short(h.get('why')) or '사유 미기록'}")
        else:
            lines.append(head + f" 생략 — {_short(h.get('why')) or '사유 미기록'}")
    return "\n".join(lines)


def _fixes_round(paths, rnd: dict, noter, counts: dict, log) -> None:
    """`#1169` — 마감 때 못 끝낸 리뷰 지적 처리(재시도 대기·범위 못 읽음)를 다시 시도한다.

    라운드가 열려 있는 동안(종합 리뷰 done/abandoned 전)만 `open_rounds` 에 나오므로 그때까지만 돈다.
    진척(재시도 대기가 아닌 결과)이 있을 때만 노트 한 줄 — 그대로면 로그만 남겨 10분마다 노트를 쌓지 않는다.
    노트 실패는 기록을 되돌리지 않는다(라운드 fixes 가 정본).
    """
    if not (it.pending_fixes(rnd) or it.fixes_need_scan(rnd)):
        return
    from . import review_fixes as rf                                # noqa: PLC0415
    n, rnum = rnd["issue_id"], rnd["round"]
    tag = f"#{n} 회차 {rnum}"
    out = rf.retry(paths.root, rnd, repo=getattr(paths, "repo", None), logf=log)
    if out is None:
        log(f"[issue-progress] [주의] {tag} 리뷰 지적 범위 재읽기 보류 — 추적 미러 경로가 없다")
        return
    counts["fixes_retried"] += 1
    c = out.get("counts") or {}
    counts["fixes_applied"] += c.get("applied", 0)
    progressed = any(r["result"] != "pending" for r in out.get("results") or ()) or bool(out.get("bad"))
    log(f"[issue-progress] {tag} 리뷰 지적 재시도 — {out.get('line') or '변화 없음'}")
    if not progressed or not out.get("line"):
        return
    if noter is None:
        log(f"[issue-progress] [주의] {tag} 리뷰 지적 재시도 노트 생략 — 등록된 트윈 루트가 아니다")
        return
    try:
        res = str(noter(n, notes=f"리뷰 지적 처리 재시도(마감 라운드 {rnum}) — {out['line']}"))
    except Exception as e:                                          # noqa: BLE001
        res = f"[주의] {type(e).__name__}: {e}"
    if res.startswith("[주의]"):
        log(f"[issue-progress] [주의] {tag} 리뷰 지적 재시도 노트 실패 — 기록은 라운드 fixes 에 있다: {res[:160]}")
        return
    counts["fixes_noted"] += 1


def _note_round(paths, rnd: dict, noter, counts: dict, log) -> None:
    """③ — 종결·미기록 해시를 노트 하나로. 실패면 noted 를 건드리지 않는다."""
    fresh = [h for h in rnd["hashes"] if h["state"] in it.HASH_TERMINAL and not h.get("noted")]
    if not fresh:
        return
    n, rnum = rnd["issue_id"], rnd["round"]
    tag = f"#{n} 회차 {rnum}"
    if noter is None:
        counts["note_skipped"] += 1
        log(f"[issue-progress] [주의] {tag} 진행 노트 생략 — 등록된 트윈 루트가 아니다(대역 미주입) · "
            f"미기록 {len(fresh)}건 유지")
        return
    try:
        text = note_text(paths.root, rnd, fresh)
        out = str(noter(n, notes=text))
    except Exception as e:                                          # noqa: BLE001
        out = f"[주의] {type(e).__name__}: {e}"
    if out.startswith("[주의]"):
        counts["note_failed"] += 1
        log(f"[issue-progress] [중요] {tag} 진행 노트 실패 — 다음 회차 재시도({len(fresh)}건): {out[:160]}")
        return
    counts["noted_notes"] += 1
    for h in fresh:
        res = it.mark_hash_noted(paths.root, n, h["sha"], True, round=rnum, logf=log)
        if res.get("ok"):
            counts["noted_hashes"] += 1
        else:
            counts["errors"] += 1
            log(f"[issue-progress] [중요] {tag} {h['sha'][:12]} 노트는 남았는데 noted 표시 실패 — "
                f"다음 회차에 중복될 수 있다: {res.get('reason')}: {res.get('why')}")
    log(f"[issue-progress] {tag} 진행 노트 — 해시 {len(fresh)}건 ({out[:60]})")


def _ours(item: dict, n: int, rnum: int) -> bool:
    meta = (item or {}).get("meta") or {}
    try:
        return bool(meta.get("track")) and int(meta.get("issue_id")) == n \
            and int(meta.get("issue_round") or 0) == rnum
    except (TypeError, ValueError):
        return False


def _range_item(root, iid: str):
    return next((x for x in rq.items(root) if x.get("id") == iid), None)


def _set_summary(root, n, rnum, state, counts, log, **kw) -> dict:
    res = it.set_summary(root, n, state=state, round=rnum, logf=log, **kw)
    if not res.get("ok"):
        counts["errors"] += 1
        log(f"[issue-progress] [주의] #{n} 회차 {rnum} 종합 상태 {state} 거절 — "
            f"{res.get('reason')}: {res.get('why')}")
    return res


def _stale(root, n, rnum, item, cur_state, counts, log) -> None:
    why = STALE_RANGE_WHY.format(state=item.get("state"))
    meta = item.get("meta") or {}
    if str(meta.get("issue_id") or "") != str(n):
        why += f" (다른 일감 #{meta.get('issue_id')})"
    counts["range_stale"] += 1
    if cur_state == "failed":
        log(f"[issue-progress] #{n} 회차 {rnum} 종합 리뷰 보류 지속 — {item.get('id')} {item.get('state')}")
        return
    _set_summary(root, n, rnum, "failed", counts, log, item_id=item.get("id", ""))
    log(f"[issue-progress] [중요] #{n} 회차 {rnum} 종합 리뷰 등재 불가 — {why} · {item.get('id')}")


def _trigger_summary(paths, rnd: dict, counts: dict, log) -> None:
    """④ — 해시가 모두 종결된 회차의 종합 리뷰를 등재한다(멱등)."""
    root = paths.root
    n, rnum, sm = rnd["issue_id"], rnd["round"], rnd["summary"]["state"]
    base, end = rnd["base"], rnd["end"]
    key = f"{base}..{end}"
    meta = {"issue_id": n, "base": base, "end": end, "issue_round": rnum, "track": True}
    try:
        item = rq.enqueue(root, kind="range", key=key, files=[], requester=f"issue_progress#{n}",
                          priority=SUMMARY_PRIORITY, meta=meta, logf=log)
    except rq.ReviewQueueError as e:
        counts["errors"] += 1
        log(f"[issue-progress] [중요] #{n} 회차 {rnum} 종합 리뷰 등재 실패 — {e}")
        return
    st = item.get("state")
    tag = f"#{n} 회차 {rnum}"
    if _ours(item, n, rnum):
        _set_summary(root, n, rnum, "queued", counts, log, item_id=item["id"])
        counts["range_queued"] += 1
        log(f"[issue-progress] {tag} 해시 {len(rnd['hashes'])}건 전부 종결 → 종합 리뷰 등재 "
            f"{rq._short(key)} ({st} · 우선순위 {item.get('priority')})")
        return
    other = str((item.get("meta") or {}).get("issue_id") or "")
    if st == "pending" and other == str(n):
        rq.set_priority(root, item["id"], SUMMARY_PRIORITY,
                        meta={"issue_round": rnum, "track": True}, logf=log)
        _set_summary(root, n, rnum, "queued", counts, log, item_id=item["id"])
        counts["range_queued"] += 1
        log(f"[issue-progress] {tag} 종합 리뷰 — 같은 범위의 대기 중 옛 항목을 채택 {item['id']}")
        return
    if st == "running" and other == str(n):
        counts["unchanged"] += 1
        log(f"[issue-progress] {tag} 종합 리뷰 대기 — 같은 범위의 옛 항목이 도는 중({item['id']}), "
            f"끝난 뒤 다시 판정")
        return
    _stale(root, n, rnum, item, sm, counts, log)


def _follow_summary(paths, rnd: dict, noter, counts: dict, log) -> None:
    """⑤ — 등재된 종합 리뷰 항목의 상태를 회차 summary 에 옮기고, 끝났으면 노트까지 확인한다."""
    from . import review_runner as rr                               # noqa: PLC0415
    root = paths.root
    n, rnum = rnd["issue_id"], rnd["round"]
    sm = rnd["summary"]
    cur = sm["state"]
    tag = f"#{n} 회차 {rnum}"
    iid = sm.get("item_id") or f"range:{rnd['base']}..{rnd['end']}"
    item = _range_item(root, iid)
    if item is None:
        _set_summary(root, n, rnum, "waiting", counts, log)
        log(f"[issue-progress] [주의] {tag} 종합 리뷰 항목 {iid} 가 큐에 없다 — waiting 으로 되돌려 다시 등재")
        return
    if not _ours(item, n, rnum):
        _stale(root, n, rnum, item, cur, counts, log)
        return
    st = item.get("state")
    meta = item.get("meta") or {}
    if st in ("pending", "running"):
        want = "running" if st == "running" else "queued"
        if want != cur:
            _set_summary(root, n, rnum, want, counts, log)
            log(f"[issue-progress] {tag} 종합 리뷰 {cur} → {want}"
                + (f" (재시도 대기 · 시도 {item.get('attempts')} · {_short(item.get('last_why'))})"
                   if st == "pending" and item.get("last_why") else ""))
        counts["range_running" if st == "running" else "unchanged"] += 1
        if st == "pending" and item.get("attempts", 0) > 0:
            if meta.get("retry_noted_attempt") != item.get("attempts"):
                if noter is None:
                    counts["note_skipped"] += 1
                    log(f"[issue-progress] [주의] {tag} 종합 리뷰 재시도 노트 생략 — 등록된 트윈 루트가 아니다(대역 미주입)")
                    return
                try:
                    out = str(noter(n, notes=rr.range_retry_note_text(paths, item)))
                except Exception as e:                              # noqa: BLE001
                    out = f"[주의] {type(e).__name__}: {e}"
                if out.startswith("[주의]"):
                    rq.set_meta(root, iid, note_error=out[:300])
                    counts["range_note_failed"] += 1
                    log(f"[issue-progress] [중요] {tag} 종합 리뷰 재시도 노트 실패 — 다음 회차 재시도: {out[:120]}")
                    return
                rq.set_meta(root, iid, retry_noted_attempt=item["attempts"], note_error="")
                counts["range_noted"] += 1
                log(f"[issue-progress] {tag} 종합 리뷰 재시도 대기 노트 (시도 {item.get('attempts')} · {out[:60]})")
        return
    if st == "done":
        if not meta.get("noted"):
            if noter is None:
                counts["note_skipped"] += 1
                log(f"[issue-progress] [주의] {tag} 종합 리뷰 노트 생략 — 등록된 트윈 루트가 아니다(대역 미주입)")
                return
            if not rr.notify_range(paths, item["id"], noter=noter, logf=log):
                counts["range_note_failed"] += 1
                log(f"[issue-progress] [중요] {tag} 종합 리뷰 노트 실패 — summary 를 닫지 않고 다음 회차 재시도")
                return
            item = _range_item(root, iid) or item
            meta = item.get("meta") or {}
        from . import fix_index as fx                               # noqa: PLC0415
        serial = meta.get("serial") or fx.serial_for_range(root, rnd["base"], rnd["end"])
        res = _set_summary(root, n, rnum, "done", counts, log, serial=serial, noted=True)
        if res.get("ok"):
            counts["range_done"] += 1
            counts["range_noted"] += 1
            log(f"[issue-progress] {tag} 종합 리뷰 done · {serial or '번호 없음'} · 노트 남음 — 회차 닫힘")
        return
    if st == "abandoned":
        if not meta.get("noted"):
            if noter is None:
                counts["note_skipped"] += 1
                log(f"[issue-progress] [주의] {tag} 종합 리뷰 포기 노트 생략 — 등록된 트윈 루트가 아니다(대역 미주입)")
                return
            try:
                out = str(noter(n, notes=rr.range_abandoned_note_text(paths, item)))
            except Exception as e:                                  # noqa: BLE001
                out = f"[주의] {type(e).__name__}: {e}"
            if out.startswith("[주의]"):
                rq.set_meta(root, iid, noted=False, note_error=out[:300])
                counts["range_note_failed"] += 1
                log(f"[issue-progress] [중요] {tag} 종합 리뷰 포기 노트 실패 — 다음 회차 재시도: {out[:120]}")
                return
            rq.set_meta(root, iid, noted=True, note_error="", noted_at=rq._now())
        res = _set_summary(root, n, rnum, "abandoned", counts, log, noted=True)
        if res.get("ok"):
            counts["range_abandoned"] += 1
            counts["range_noted"] += 1
            log(f"[issue-progress] {tag} 종합 리뷰 포기(abandoned — 끝난 것으로 친다) · "
                f"{_short(item.get('last_why'))} · 노트 남음 — 회차 닫힘")
        return
    counts["errors"] += 1
    log(f"[issue-progress] [주의] {tag} 종합 리뷰 항목 상태를 모른다 {st!r} — 그대로 둔다")


def _summary_round(paths, rnd: dict, noter, counts: dict, log) -> None:
    """④⑤ — 한 회차의 종합 리뷰 등재·추적."""
    st = rnd["summary"]["state"]
    if st in ("waiting", "failed"):
        if not it.all_hashes_terminal(rnd):
            return
        _trigger_summary(paths, rnd, counts, log)
        rnd = next((r for r in it.rounds(paths.root, rnd["issue_id"]) if r["round"] == rnd["round"]), None)
        if rnd is None or rnd["summary"]["state"] not in ("queued", "running"):
            return
    elif st not in ("queued", "running"):
        return
    _follow_summary(paths, rnd, noter, counts, log)


def sync_issue_tracks(paths, *, noter=None, watermark=None, logf=None, clock=None,
                      walked=None) -> dict:
    """열린 마감 라운드를 리뷰 큐·색인 걷기 커서에 맞추고 진행 노트를 남긴다. 예외를 올리지 않는다.

    `noter(issue_id, notes=...) -> str` — 생략하면 실 Redmine(등록된 트윈 루트에서만).
    `watermark` — 색인 **걷기 커서**(#950 — 인자 이름은 호환용). 생략하면 트윈 `config.yaml` 의
    `index.analyzed_commit`(비면 `last_indexed_commit` 폴백)과 커서 밖 완료 목록을 읽는다.
    `walked` — 커서 밖 완료 집합 주입(검사용). `watermark` 를 주고 이것을 생략하면 빈 집합.
    `clock` — 생략하면 time.time. 단위 회귀에서 등록30분 경계를 주입한다.
    반환: 건수 사전(`rounds`·`done`·`abandoned`·`skipped`·`queued`·`unchanged`·`noted_notes`·
    `noted_hashes`·`note_failed`·`note_skipped`·`errors`) + `ok`.
    """
    log = logf or print
    counts = {k: 0 for k in ("rounds", "done", "abandoned", "skipped", "queued", "unchanged",
                             "noted_notes", "noted_hashes", "note_failed", "note_skipped", "errors",
                             "range_queued", "range_running", "range_done", "range_abandoned",
                             "range_noted", "range_note_failed", "range_stale", "missing", "missing_notes",
                             "missing_recovered", "fixes_retried", "fixes_applied", "fixes_noted")}
    root = paths.root
    try:
        if not it.state_path(root).exists():
            return {"ok": True, **counts}
        rounds = it.open_rounds(root)
        if not rounds:
            return {"ok": True, **counts}
        by_key = {}
        for x in rq.items(root):
            if x.get("kind") == "commit":
                by_key[str(x.get("key") or "").lower()] = x
        if watermark is not None:
            wm, beyond = str(watermark).strip().lower(), {str(x).lower() for x in (walked or ())}
        else:
            wm, beyond = _cursor_of(paths, log)
        now = float((clock or time.time)())
        if noter is None:
            from . import review_runner as rr                       # noqa: PLC0415
            noter = _default_noter if rr.is_registered_root(paths) else None
    except it.IssueTrackError as e:
        log(f"[issue-progress] [중요] 일감 마감 추적 기록을 믿을 수 없다 — 동기화 건너뜀(소비자는 계속): {e}")
        return {"ok": False, "reason": "track_corrupt", "why": str(e), **counts}
    except Exception as e:                                          # noqa: BLE001
        log(f"[issue-progress] [중요] 동기화 준비 실패 — 건너뜀(소비자는 계속): {type(e).__name__}: {e}")
        return {"ok": False, "reason": "error", "why": f"{type(e).__name__}: {e}", **counts}

    for rnd in rounds:
        counts["rounds"] += 1
        n, rnum = rnd.get("issue_id"), rnd.get("round")
        try:
            missing = _sync_round(paths, rnd, by_key, wm, counts, log, now, frozenset(beyond))
            fresh = it.rounds(root, n)
            cur = next((r for r in fresh if r["round"] == rnum), None)
            if cur is not None:
                _note_missing_round(paths, cur, missing, noter, counts, log)
                _note_round(paths, cur, noter, counts, log)
                _fixes_round(paths, cur, noter, counts, log)     # `#1169` — 종합 리뷰가 닫기 전에
                # `#884` T4 — 해시가 다 끝났으면 종합 리뷰 등재·추적
                cur = next((r for r in it.rounds(root, n) if r["round"] == rnum), None)
                if cur is not None:
                    _summary_round(paths, cur, noter, counts, log)
        except Exception as e:                                      # noqa: BLE001 — 다른 라운드는 계속
            counts["errors"] += 1
            sev = "[중요]" if isinstance(e, it.IssueTrackError) else "[주의]"
            log(f"[issue-progress] {sev} #{n} 회차 {rnum} 동기화 실패 — 다음 라운드로: "
                f"{type(e).__name__}: {e}")
    log(f"[issue-progress] {Path(str(root)).name} 라운드 {counts['rounds']} — done {counts['done']} · "
        f"포기 {counts['abandoned']} · 생략 {counts['skipped']} · 연결 {counts['queued']} · "
        f"노트 {counts['noted_notes']}(해시 {counts['noted_hashes']}) · 노트 실패 {counts['note_failed']} · "
        f"종합 등재 {counts['range_queued']} · 종합 done {counts['range_done']} · "
        f"종합 포기 {counts['range_abandoned']} · 종합 노트 실패 {counts['range_note_failed']} · "
        f"종합 보류 {counts['range_stale']} · 미러 부재 {counts['missing']} · 부재 노트 {counts['missing_notes']} · "
        f"부재 복구 {counts['missing_recovered']} · 리뷰 지적 재시도 {counts['fixes_retried']}"
        f"(applied {counts['fixes_applied']}) · 오류 {counts['errors']}")
    return {"ok": counts["errors"] == 0 and counts["note_failed"] == 0
            and counts["range_note_failed"] == 0, **counts}
