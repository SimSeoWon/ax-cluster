"""리더 검수 흐름 이식 — `/review-work` (중 2.1 · `#135`).

원전 = `mcp/master_orchestrator/executor_review_finalize.py` 623줄
(`review_work_impl` · `reject_work_impl` · `finalize_work_impl` +
`_integrate_push_durables`(C.7) + `_cleanup_all_work_branches`).

## [중요] 리더가 없다 — 요청자 `.33` 이 그 자리다 (사용자 2026-08-16)

> *"이제 리더[TD, 팀장등]이 없으니 작업 요청자 [.33] 가 진행하면 될 거 같아."*

[주의] 이것은 **새 판단이 아니라 이미 우리 코드에 적혀 있던 것의 확인**이다 —
`pre_push_hook.sh` 의 거부 메시지가 *"main 을 옮기는 것은 사람의 자리다 — 요청자(.33)에서
한다"* 라고 못박아 뒀다. `.33` 은 UE5 를 갖고 있어 검증 빌드가 가장 빠르고(스킬 `ax-request`
§7), 사람이 거기 앉아 있다. 원전의 「리더(TD·팀장)」 자리가 그대로 옮겨온다.

## [중요] 원전의 `stash` + `checkout main` 을 **옮기지 않는다** — 사람의 트리이기 때문이다

원전 `review_work_impl` 은 서버 저장소에서 이렇게 한다:

    git stash push -u -m server-pre-review-<id>  →  checkout main  →  …  →  stash pop
    (pop 이 실패하면 **로그만 남긴다** — `executor_review_finalize.py:191`)

원전에서는 그 트리가 **서버의 것**이라 잃을 것이 없었다. [중요] 우리에게 그 자리는 **사람이
편집 중인 트리**다. 반사실 실측(2026-08-16): 그 순간 `.33` 에는

    M Content/Blueprints/BP_MissionPrefab_C_0/BP_MissionPrefab_C_0.uasset

가 **커밋되지 않은 채** 있었다. 그대로 옮겼으면 사람의 미커밋 **바이너리** 에셋이 stash 로
들어갔고, pop 이 실패해도 **로그 한 줄**로 끝났을 것이다. `.uasset` 은 되살릴 수 없다.

→ 그래서 **worktree 를 쓴다.** 이것은 「안 옮기는 판단」이 아니라 **옮기되 우리 규약을
끼워 넣는 판단**이다(리포트 17 §4 의 `protected` 와 같은 결). 기제(시뮬레이션 머지 →
빌드 → 요약 → 상태 flip)는 원전 그대로다. 우리 `CLAUDE.md`·`ax-request` §7 이 이미
*"메인 워킹트리에서 브랜치를 갈아타지 않는다"* 로 같은 것을 요구하고 있었다.

## 자동화 경계 (사용자 2026-08-16)

    시뮬레이션 머지 · 빌드 · 요약 · 큐 상태 flip     자동
    main 머지 · push                                 [중요] 승인 후 실행 (커밋·푸시 규칙)
    브랜치 삭제                                      [중요] **하지 않는다 — 명령만 적어 준다**

마지막 줄이 원전과 다른 자리다. 원전 `_cleanup_all_work_branches` 는 finalize/reject 때
work 관련 **모든** 원격 브랜치를 지운다. 우리는 둘 때문에 그러지 않는다:

    ① 하드룰   대화형 세션은 브랜치 삭제를 **승인이 있어도** 하지 않는다 (명령만 적어 준다)
    ② `#125`   삭제 기준은 **도달 가능성**이다 (사용자 결정 2026-08-14). 실측이 그것을
               골라 줬다 — 원격 attempt 4건이 전부 `main` 미도달이었고, 원전대로 일괄
               삭제했으면 **실패 시도 3건의 유일한 사본**이 사라졌다 (리포트 16 §9)

그래서 `plan_branch_cleanup()` 은 **계획만** 낸다 — 무엇이 도달 가능하고(지워도 안전),
무엇이 증거인지 갈라서 보여 준다.

## [주의] 빌드는 주입한다 — 이 모듈은 UE5 를 모른다

`review_work(build_fn=…)` 의 `build_fn(worktree_path) -> dict` 자리에 `.33` 로컬 빌드가
꽂힌다(사용자 결정 2026-08-16: *".33 로컬 (원전 그대로)"* — 마스터에 UE5 가 없어 `.2` 로
위임하던 것은 **리눅스가 강제한 것**이고 `.33` 에는 해당이 없다). 판정 계약은 이미
`layer3_verify` 가 갖고 있다 — [중요] **SSH 종료 코드는 양방향으로 틀리므로 로그를 파싱한다.**
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .. import git_branches
from . import coordinator as C
from .coordinator import GitError, _git, _git_rc
from .branch_names import (
    BranchNameError, base_branch as _base_branch, durable_branch, candidate_branch,
    parse_candidate, attempt_glob, DURABLE_PREFIX, ATTEMPT_PREFIX, FEEDBACK_COMMIT_PREFIX,
)


def work_base_branch(work_id: str, work: dict | None = None) -> str:
    """이 work 의 작업 브랜치 이름 (`#319`).

    [중요] **저장된 `target_branch` 가 이긴다** — 옛 work(그 값이 `main` 이나 `feature/…`)도
    그대로 돌아야 한다. 없으면 **work_id 에서 유도**한다: 이름의 SSOT 는 큐가 발급한 id 이므로
    유도는 지어내는 것이 아니다(`#197` 이 값을 치른 구분).
    [주의] 못 만들면 **빈 문자열** — 호출자가 사유를 붙여 거절한다(예외로 새지 않는다).
    """
    stored = ((work or {}).get("target_branch") or "").strip()
    if stored:
        return stored
    try:
        return _base_branch(work_id)
    except BranchNameError:
        return ""

REVIEW_TREE_PREFIX = "ax-review"
DEFAULT_REMOTE = "origin"
BASE_BRANCH = "main"


class ReviewError(RuntimeError):
    """검수를 진행할 수 없다. [중요] **모르는 채로 머지하지 않는다.**"""


# ─────────────────────────────────────────────────────────────
# C.7 리더 통합 머지 — [중요] 머지만 한다. push 없음
# ─────────────────────────────────────────────────────────────

@dataclass
class Integration:
    """`{ok, merged, skipped, conflict_branch, missing_durable, error}` 의 형태 있는 판."""
    ok: bool = False
    merged: list = field(default_factory=list)
    skipped: list = field(default_factory=list)
    # [중요] `#319` ⓐ — **매니페스트만 든 조각 durable 은 머지하지 않는다.** 여기 이름이 남는다:
    #    "안 머지했다" 와 "빠뜨렸다" 는 다르고, 그 차이가 안 보이면 나중에 구분할 수 없다.
    ax_only: list = field(default_factory=list)
    conflict: bool = False
    conflict_branch: str = ""
    missing_durable: str = ""
    # 🔴 `#787` — 서브 브랜치가 ⑺ 전진 때 작업 브랜치에 머지된 뒤 **정리돼 원격에 없는** 조각.
    #    그 증거는 작업 브랜치의 `[ADVANCE] <work>: <durable>` 머지 커밋이다. 이름을 남긴다.
    advanced: list = field(default_factory=list)
    rework_evidence: list = field(default_factory=list)
    missing_results: list = field(default_factory=list)
    # `#840` — 원래 조각 대신 머지한 클라우드 후보 `[{task_id, durable, candidate, head}]`
    adopted: list = field(default_factory=list)
    error: str = ""


ADVANCE_LABEL = "[ADVANCE]"


def advanced_merge(repo: Path, remote: str, target_branch: str, work_id: str, dur: str) -> str:
    """`dur` 이 ⑺ 전진 때 `target_branch` 에 머지됐다는 **git 안의 증거** — 그 머지 커밋 해시, 없으면 "".

    🔴 `#787` (사용자 결정 2026-10-10): 전진 직후 머지한 서브 브랜치를 지우므로, finalize 시점에는
    원격에 없다. 판정은 상태 추론이 아니라 **작업 브랜치에 남은 머지 커밋**이다 — `advance_work` 가
    `merge --no-ff -m "[ADVANCE] <work>: <durable>"` 로 남긴다(`integrate_durables` 의 `merge_label`).
    [주의] 제목이 **정확히** 같아야 한다 — 다른 work·다른 조각 이름이 부분 일치로 통과하지 않게.
    """
    want = f"{ADVANCE_LABEL} {work_id}: {dur}"
    rc, out = _git_rc(repo, "log", "--merges", "--format=%H%x09%s", f"{remote}/{target_branch}")
    if rc != 0:
        return ""
    for line in out.splitlines():
        sha, _, subj = line.partition("\t")
        if subj.strip() == want:
            return sha.strip()
    return ""


# ─────────────────────────────────────────────────────────────
# `#840` — 로컬 생성 조각과 클라우드 재검증 후보 (⑦ 에서 사람이 조각별로 채택)
# ─────────────────────────────────────────────────────────────
#
# [중요] 표지의 정본은 큐의 조각 본문 `## self_check` 다(`infer` → `runner.submit`). 큐의
#    `GET /works/{id}` 는 본문을 싣지 않으므로, 실제로 닿는 것은 같은 사실을 담은
#    `verdict_feedback`(조각 종결 판정문 — 표지가 있으면 `needs_revalidation=true` 가 붙는다)다.
# [주의] 이 파일은 요청자에 배달된다 — `task_queue`·`revalidation` 을 임포트하지 않고 여기서
#    직접 읽는다(배달 폐포 `test_client_bundle`). 정규식은 `logic_lifecycle._SELF_CHECK_RE` 와 같다.

REVALIDATION_MARK = "needs_revalidation=true"
_SELF_CHECK_BLOCK_RE = re.compile(r"\n## self_check\n```json\n(.*?)\n```\n", re.S)
# 조각 종결 판정문의 유일한 작성처(`infer` wcommit) 머리 — 표지는 **같은 문자열에** 붙는다.
#    그래서 이 머리가 있고 표지가 없으면 「로컬 생성 아님」이다. 다른 판정문은 「모름」이다.
_PIECE_DONE_FEEDBACK = "조각 작업 완료 —"
ADOPT_MARK = "← 채택"


def revalidation_marker(task: dict) -> tuple:
    """조각의 로컬 생성 표지 → `("yes"|"no"|"unknown", 정보 dict)`.

    [중요] **없음을 「아니다」로 접지 않는다** — 근거가 없으면 `unknown` 이다. `no` 는 적힌
    `self_check` 가 표지 없이 있거나, 판정문이 표지 없이 wcommit 판정문일 때뿐이다.
    """
    t = task or {}
    checks: list = []
    sc = t.get("self_check")
    if isinstance(sc, dict):
        checks.append(sc)
    body = t.get("body")
    if isinstance(body, str) and "## self_check" in body:
        found = _SELF_CHECK_BLOCK_RE.findall("\n" + body)
        if found:
            try:
                got = json.loads(found[-1])
                if isinstance(got, dict):
                    checks.append(got)
            except json.JSONDecodeError:
                pass
    for c in checks:
        if c.get("needs_revalidation") is True:
            return "yes", {k: c.get(k) for k in ("model", "provenance", "fingerprint") if c.get(k)}
    fb = str(t.get("verdict_feedback") or "")
    if REVALIDATION_MARK in fb:
        info: dict = {}
        tail = fb.split(REVALIDATION_MARK, 1)[1].strip()
        if tail.startswith("{"):
            try:
                got = json.JSONDecoder().raw_decode(tail)[0]
                if isinstance(got, dict):
                    info = {k: got.get(k) for k in ("model", "provenance", "fingerprint")
                            if got.get(k)}
            except ValueError:
                pass                                     # 600자 절단 — 표지 자체는 이미 읽었다
        return "yes", info
    if checks or fb.startswith(_PIECE_DONE_FEEDBACK):
        return "no", {}
    return "unknown", {}


def candidate_heads(repo: Path, remote: str, refs) -> tuple:
    """원격 후보 브랜치들의 팁 → `({ref: sha}, 오류)`. 한 번의 `ls-remote` 로 잰다.

    [중요] 조회가 실패하면 `({}, 사유)` — 호출자는 **「없다」가 아니라 「모른다」**로 읽는다.
    """
    refs = [r for r in refs or [] if r]
    if not refs:
        return {}, ""
    rc, out = _git_rc(repo, "ls-remote", "--heads", remote, *[f"refs/heads/{r}" for r in refs])
    if rc != 0:
        return {}, (out or "").strip()[:200] or f"rc={rc}"
    want = set(refs)
    heads: dict = {}
    for ln in (out or "").splitlines():
        parts = ln.split()
        if len(parts) == 2 and parts[1].startswith("refs/heads/"):
            name = parts[1][len("refs/heads/"):]
            if name in want:
                heads[name] = parts[0]
    return heads, ""


def revalidation_report(repo: Path, *, work_id: str, tasks, remote: str = DEFAULT_REMOTE,
                        logf=C._noop_log) -> list:
    """이번 라운드 조각마다 `{task_id, status, needs_revalidation, candidate, …}` (`#840`).

    `needs_revalidation`: `yes`/`no`/`unknown` · `candidate`: `present`/`absent`/`unknown`
    (조회 실패는 `unknown` — **`absent` 로 접지 않는다**).
    """
    rows, refs = [], []
    for t in tasks or []:
        tid = str(t.get("task_id") or "")
        if not tid:
            continue
        mark, info = revalidation_marker(t)
        try:
            cand = candidate_branch(work_id, tid, int(t.get("round") or 0))
        except BranchNameError:
            cand = ""
        rows.append({"task_id": tid, "status": t.get("status"), "needs_revalidation": mark,
                     "model": info.get("model") or "", "candidate_branch": cand,
                     "candidate": "unknown", "candidate_head": "", "adopted": False})
        refs.append(cand)
    heads, err = candidate_heads(repo, remote, refs)
    for r in rows:
        if not r["candidate_branch"]:
            r["candidate_reason"] = "후보 브랜치 이름을 만들 수 없다"
        elif err:
            r["candidate_reason"] = f"ls-remote 실패 — {err}"
        elif r["candidate_branch"] in heads:
            r["candidate"], r["candidate_head"] = "present", heads[r["candidate_branch"]]
        else:
            r["candidate"] = "absent"
    marked = [r["task_id"] for r in rows if r["needs_revalidation"] == "yes"]
    present = [r["task_id"] for r in rows if r["candidate"] == "present"]
    logf("advance", f"재검증 표지 — 로컬 생성 {len(marked)}건{marked if marked else ''} · "
                    f"표지 모름 {sum(1 for r in rows if r['needs_revalidation'] == 'unknown')}건 · "
                    f"클라우드 후보 {len(present)}건{present if present else ''}"
                    + (f" · [주의] 후보 조회 실패(모름) — {err}" if err else "") + " (#840)")
    return rows


def adopted_merge(repo: Path, remote: str, target_branch: str, work_id: str, dur: str) -> str:
    """`dur` 조각 대신 **클라우드 후보를 채택해** 머지한 ⑦ 커밋 해시, 없으면 "" (`#840`).

    채택 머지 제목은 `[ADVANCE] <work>: <durable> ← 채택 <후보> @ <팁>` 이다. 원래 조각 브랜치는
    작업 브랜치에서 도달 불가라 원격에 남는다 — finalize 가 그것을 다시 머지하지 않게 이 증거로 가린다.
    """
    want = f"{ADVANCE_LABEL} {work_id}: {dur} {ADOPT_MARK} "
    rc, out = _git_rc(repo, "log", "--merges", "--format=%H%x09%s", f"{remote}/{target_branch}")
    if rc != 0:
        return ""
    for line in out.splitlines():
        sha, _, subj = line.partition("\t")
        if subj.startswith(want):
            return sha.strip()
    return ""


# `#840` T4 — 채택 머지 제목 `[ADVANCE] <W>: <원래 조각> ← 채택 <후보> @ <팁12>` 의 판독기.
#    쓰는 쪽은 `integrate_durables`(lab = `[ADVANCE] <W>`) 하나다 — 정리·마감이 「채택으로 대체된
#    원래 조각」을 이름만으로는 못 가르므로 이 제목을 증거로 읽는다.
_ADOPT_SUBJECT_RE = re.compile(
    rf"^{re.escape(ADVANCE_LABEL)} (\S+): (\S+) {re.escape(ADOPT_MARK)} (\S+) @ ([0-9a-f]+)\s*$")


def parse_adopt_subject(subject: str) -> dict | None:
    """채택 머지 제목 → `{work_id, durable, candidate, head12}`. 아니면 `None`."""
    m = _ADOPT_SUBJECT_RE.match((subject or "").strip())
    if not m:
        return None
    return {"work_id": m.group(1), "durable": m.group(2), "candidate": m.group(3),
            "head12": m.group(4)}


def adopted_pairs(repo: Path, revs, *, work_id: str = "") -> tuple:
    """`revs` 의 이력에서 채택 머지를 모은다 → `({원래 조각: 채택 후보}, 오류)` (`#840` T4).

    [중요] 실패하면 `({}, 사유)` — 호출자는 「채택이 없었다」가 아니라 **「모른다」**로 읽는다.
    `work_id` 를 주면 그 work 의 제목만 센다. 읽기만 한다(`git log`).
    """
    revs = [r for r in (revs or []) if r]
    if not revs:
        return {}, ""
    rc, out = _git_rc(repo, "log", "--merges", "--format=%s", "--fixed-strings",
                      f"--grep={ADOPT_MARK}", *revs, "--")
    if rc != 0:
        return {}, (out or "").strip()[:200] or f"rc={rc}"
    pairs: dict = {}
    for line in (out or "").splitlines():
        got = parse_adopt_subject(line)
        if got and (not work_id or got["work_id"] == work_id):
            pairs.setdefault(got["durable"], got["candidate"])
    return pairs, ""


def leftover_candidate_report(repo: Path, *, work_id: str, kept, rev: str,
                              logf=C._noop_log) -> tuple:
    """마감 뒤 원격에 **남은** 것 중 `#840` 부류를 가른다 → `(미채택 후보, 대체된 원래 조각, 오류)`.

    `kept` = `[(ref, 사유)]`(정리가 도달 불가로 보존한 것). 미채택 후보 = 이 work 의 후보 이름 ·
    대체된 원래 조각 = `rev` 이력의 채택 머지가 가리키는 원래 조각. [중요] **지우지 않는다** —
    사실만 돌려준다(사용자 결정: 남은 후보·원래 조각은 보고만).
    """
    cands = [ref for ref, _ in kept or []
             if (parse_candidate(ref) or {}).get("work_id") == work_id]
    pairs, err = adopted_pairs(repo, [rev], work_id=work_id)
    replaced = [(ref, pairs[ref]) for ref, _ in kept or [] if ref in pairs]
    logf("finalize", f"남은 클라우드 후보(미채택) {len(cands)}건{cands if cands else ''} · "
                     f"채택으로 대체된 원래 조각 {len(replaced)}건"
                     f"{[r for r, _ in replaced] if replaced else ''}"
                     + (f" · [주의] 채택 이력 조회 실패(대체 여부 모름) — {err}" if err else "")
                     + " · 지우지 않는다 (#840)")
    return cands, replaced, err


def order_verified(tasks) -> list:
    """통합 순서 — [중요] **claim 과 같은 순서**여야 의존이 지켜진다 (원전 그대로).

    `hierarchy_level` 오름 → `priority` **내림** → `created` 오름.
    """
    return sorted(tasks, key=lambda t: (int(t.get("hierarchy_level", 0) or 0),
                                        -int(t.get("priority", 0) or 0),
                                        str(t.get("created", "") or "")))


def split_push_tasks(tasks) -> tuple:
    """push 모드 task 를 `(verified, skipped)` 로 가른다.

    [주의] **verified 만 통합한다** — 원전 C.7 의 핵심이다. 실패·미완료를 섞으면 「검증된 것만
    durable 에 올린다」는 2-tier 의 전제가 무너진다.

    🔴 `#821` — 건너뛴 항목은 `infra_undecided`(bool)를 싣고, 참이면 `fail_reason` 도 싣는다.
    마스터 층2 검증 인프라가 판정을 못 낸 조각이다 — 코드 판정이 아니지만 **verified 가 아니므로
    머지하지 않는다**(위 규칙 그대로). ⑦ 표시가 일반 실패와 갈라 보여 준다.
    """
    push = [t for t in tasks or [] if t.get("distribution_mode") == "push"]
    verified = order_verified([t for t in push if t.get("status") == "verified"])
    skipped = []
    for t in push:
        if t.get("status") == "verified":
            continue
        ent = {"task_id": t.get("task_id"), "status": t.get("status"),
               "infra_undecided": bool(t.get("infra_undecided"))}
        if ent["infra_undecided"]:
            ent["fail_reason"] = str(t.get("fail_reason") or "")
        skipped.append(ent)
    return verified, skipped


def infra_spool_rel(work_id: str, task_id: str) -> str:
    """`#821` — 인프라 판단 불가 조각의 산출물 자리. **트윈 루트 기준 상대 경로**만 낸다
    (`infer.spool_path` 와 같은 모양 · 절대 경로는 사람·요청자 표면에 싣지 않는다)."""
    return f"responses/{work_id}/{task_id}.json"


def infra_undecided_lines(work_id: str, skipped, limit: int = 30) -> list:
    """`#821` — 건너뛴 조각 중 인프라 판단 불가분을 사람용 줄로. 없으면 `[]`.

    [중요] **사실만 싣는다** — 이 글은 자동 경로로 요청자 LLM 세션에 닿고, 명령형은 주입으로
    거부된다(리포트 60). 무엇을 할지는 스킬이 말한다.
    """
    iu = [s for s in skipped or [] if s.get("infra_undecided")]
    if not iu:
        return []
    out = [f"## 인프라 판단 불가 — 마스터 검증 인프라 오동작 ({len(iu)}건, 머지하지 않음)", "",
           "이 조각들은 코드 판정이 아니다. 마스터의 층2 검증이 판정을 내지 못해 verified 가 아니고,",
           "작업 브랜치에 머지되지 않았다(#821). 작성된 내용은 마스터 스풀(트윈 루트 기준 경로)에 남아 있다.",
           ""]
    for s in iu[:limit]:
        tid = str(s.get("task_id") or "?")
        out.append(f"- {tid} — 사유: {s.get('fail_reason') or '기록 없음'} — "
                   f"스풀 `{infra_spool_rel(work_id, tid)}`")
    if len(iu) > limit:
        out.append(f"- … 외 {len(iu) - limit}건")
    return out


def _merge_ref(repo: Path, ref: str, *messages: str) -> tuple:
    """`ref` 를 머지한다 → `(rc, 출력, 충돌한 파일들)`. 실패하면 되돌린다 (`#1447`).

    충돌이 아닌 실패(폴더가 사라짐 · 잠금 등)도 rc 가 같아서, 되돌리기 전에 남은 충돌 파일로 가른다.
    """
    clash: list = []

    def git_rc(*args):
        rc, out = _git_rc(repo, *args)
        if rc != 0 and args[0] == "merge" and "--abort" not in args:
            rc_u, names = _git_rc(repo, "diff", "--name-only", "-z", "--diff-filter=U")
            clash.extend(n for n in names.split("\0") if n and rc_u == 0)
        return rc, out

    rc, out = git_branches.merge_one(git_rc, ref, *messages)
    return rc, out, clash


def _merge_failed(what: str, out: str, clash: list) -> str:
    """머지하지 못한 사유 한 줄. 「머지 충돌」은 충돌한 파일이 있을 때만 쓴다."""
    if clash:
        more = f" 외 {len(clash) - 5}개" if len(clash) > 5 else ""
        return f"{what} 머지 충돌 — 통째 중단: {', '.join(clash[:5])}{more} · {out[:200]}"
    return f"{what} 머지 명령이 실패했다 (충돌 아님) — 통째 중단: {out[:200]}"


def integrate_durables(repo: Path, *, work_id: str, target_branch: str, tasks,
                       merge_label: str, remote: str = DEFAULT_REMOTE,
                       logf=C._noop_log, rework: bool = False,
                       adopt: dict | None = None) -> Integration:
    """Plan v5 C.7 — 작업 브랜치(골조·코드) + **소스를 든** 조각 durable 을 현재 브랜치에 머지한다.

    [중요] **`#319` ⓐ — 매니페스트 전용 조각 durable 은 머지하지 않는다** (사용자 결정
    2026-08-27). 통합자가 코드를 작업 브랜치에 올리므로 조각 durable 에는 `.ax/tasks/<T>/
    context.md` 만 남고, 그것을 머지하면 **인프라 파일이 게임 `main` 에 박힌다.** 판정은
    이름이 아니라 **내용**이다 — `.ax/` 밖을 건드리는 조각은 머지한다(attempt 경로가 그렇다).

    [중요] `#319` 이후 계층은 3단이다:

        attempt/<W>/<T>/<작업장>/<ts>   시도
          └ task/<W>/<T>                조각 durable — 검증 통과분이 여기 merge 된다
             └ task/<W>/base            작업 브랜치 — 골조가 실물로 있고 조각들이 여기서 갈라졌다
                └ main                  사람이 옮긴다 (요청자 `.33`)

    그래서 **작업 브랜치를 먼저 머지한다** — 조각들의 공통 조상이라 대개 fast-forward 로
    흡수되지만, 골조만 있고 조각이 하나도 없는 work 에서도 골조가 살아남아야 한다.

    [중요] **호출 전제**: 호출자가 통합 대상 브랜치를 **이미 체크아웃**해 뒀다 (원전과 같다).
    [중요] **push 하지 않는다** — 머지 정합성만 본다. 어디에 올릴지는 호출자(review=시뮬레이션
    브랜치 폐기 / finalize=main)가 정한다.

    충돌·이상 시 **진행 중 머지를 abort 하고 통째 중단**한다(사용자 2026-06-16, 원전).
    부분 머지 잔재를 정리할 책임은 호출자에게 있다 — review 는 트리를 버리면 되고 finalize
    는 되돌려야 한다.

    `#840` — `adopt={task_id: {"branch": 후보, "head": 팁}}` 이면 그 조각은 원래 서브 브랜치
    **대신** 클라우드 후보를 머지한다(검증은 호출자 `advance_work` 가 끝냈다). 후보를 못 읽거나
    팁이 바뀌었으면 **통째 중단** — 원래 조각으로 조용히 접지 않는다. 채택 사실은 머지 제목
    (`… ← 채택 <후보> @ <팁>`)과 본문에 남고, 그 제목이 이후 finalize 에서 남은 원래 조각을
    다시 머지하지 않게 하는 증거다(`adopted_merge`).
    """
    lab = merge_label or "[integrate]"
    adopt = dict(adopt or {})

    if adopt and rework:
        return Integration(error="재작업 통합에는 후보 채택을 섞지 않는다 (#840)")
    # 1) feature 먼저 — durable 이 없는 완전구현 클래스는 feature 에만 있다 (원전 주석).
    rc, out = _git_rc(repo, "fetch", remote, target_branch)
    if rc != 0:
        return Integration(error=f"feature fetch 실패: {target_branch} — {out[:200]}")
    rc, out, clash = _merge_ref(repo, f"{remote}/{target_branch}", f"{lab}: feature {target_branch} (골조/글루)")
    if rc != 0:
        return Integration(conflict=bool(clash), conflict_branch=target_branch,
                           error=_merge_failed(f"feature({target_branch})", out, clash))
    logf("integrate", f"feature {target_branch} 머지")

    verified, skipped = split_push_tasks(tasks)
    missing_results, rework_evidence = [], []
    if rework:
        failed = [t for t in tasks or [] if t.get("distribution_mode") == "push"
                  and t.get("status") == "failed"]
        verified = order_verified(verified + failed)
        skipped = [t for t in skipped if t.get("status") != "failed"]
    merged: list = []
    ax_only: list = []
    advanced: list = []
    adopted: list = []
    unseen = set(adopt) - {t.get("task_id") for t in verified}
    if unseen:
        return Integration(skipped=skipped,
                           error=f"채택 대상 {sorted(unseen)} 이 이번 통합의 verified 조각이 아니다 — 통째 중단 (#840)")
    for t in verified:
        tid = t.get("task_id")
        dur = durable_branch(work_id, tid, int(t.get("round") or 0))
        if tid in adopt:
            cand, want = str(adopt[tid].get("branch") or ""), str(adopt[tid].get("head") or "")
            rc, out = _git_rc(repo, "fetch", remote, cand)
            if rc != 0 or not cand or not want:
                return Integration(merged=merged, skipped=skipped, missing_durable=cand,
                                   error=f"채택 후보 `{cand}` fetch 실패 — 원래 조각으로 접지 않는다, "
                                         f"통째 중단: {out[:200]}")
            rc, got = _git_rc(repo, "rev-parse", f"{remote}/{cand}")
            if rc != 0 or got.strip() != want:
                return Integration(merged=merged, skipped=skipped, missing_durable=cand,
                                   error=f"채택 후보 `{cand}` 의 팁이 확인한 값({want[:12]})과 다르다"
                                         f"({got.strip()[:12]}) — 통째 중단")
            if not _touches_outside_ax(repo, f"{remote}/{target_branch}", f"{remote}/{cand}"):
                return Integration(merged=merged, skipped=skipped,
                                   error=f"채택 후보 `{cand}` 가 `.ax/` 밖을 바꾸지 않는다 — 머지할 것이 "
                                         f"없다, 통째 중단")
            rc, out, clash = _merge_ref(repo, f"{remote}/{cand}",
                                        f"{lab}: {dur} {ADOPT_MARK} {cand} @ {want[:12]}",
                                        f"클라우드 재검증 후보 채택 (#840) — task {tid} · "
                                        f"candidate {cand} · head {want} · "
                                        f"원래 조각 브랜치 {dur} 는 머지하지 않았다 (사람의 조각별 선택)")
            if rc != 0:
                return Integration(merged=merged, skipped=skipped, conflict=bool(clash), conflict_branch=cand,
                                   error=_merge_failed(f"채택 후보 `{cand}`", out, clash))
            merged.append(cand)
            adopted.append({"task_id": tid, "durable": dur, "candidate": cand, "head": want})
            logf("integrate", f"[중요] {tid} — 원래 {dur} 대신 후보 {cand} @ {want[:12]} 머지 (채택 · #840)")
            continue
        # [중요] verified 인데 durable 이 없다 = 이상(검증 워커의 merge 누락) → 통째 중단.
        #    [주의] 여기서 넘어가면 **검증됐다고 기록된 것이 빠진 채** 통합이 성공으로 보인다.
        rc, ls = _git_rc(repo, "ls-remote", "--heads", remote, dur)
        failed_task = rework and t.get("status") == "failed"
        sources = []
        if failed_task:
            if rc != 0:
                return Integration(error=f"실패 조각 {tid}의 durable 조회 실패: {ls[:200]}")
            if ls.strip():
                sources.append((dur, "durable"))
            # 기록된 마지막 시도만 다룬다. 과거 attempt glob 전체를 합치지 않는다.
            recorded = str(t.get("submitted_branch") or t.get("branch") or "")
            if recorded.startswith(attempt_glob(work_id, tid)[:-1]):
                rc_a, ls_a = _git_rc(repo, "ls-remote", "--heads", remote, recorded)
                if rc_a != 0:
                    return Integration(error=f"실패 조각 {tid}의 시도 조회 실패: {ls_a[:200]}")
                if ls_a.strip():
                    sources.append((recorded, "attempt"))
            if not sources:
                missing_results.append({"task_id": tid, "status": "failed",
                                        "reason": "원격 durable 또는 기록된 시도 커밋이 없다 — 미커밋 본문은 골조 참고 대상"})
                continue
            found = 0
            for source, source_kind in sources:
                rc_s, fetched = _git_rc(repo, "fetch", remote, source)
                if rc_s != 0:
                    return Integration(error=f"재작업 결과 fetch 실패: {source} — {fetched[:200]}")
                # 🔴 `#805` — 서브 브랜치의 `[revise]` 커밋은 워커에게 보낸 피드백이지 결과가
                #    아니다. verify-then-commit 은 층1/층2 가 막으면 구현을 커밋하지 않으므로
                #    실패 조각 브랜치에는 피드백 커밋만 있을 수 있다(실측: alpha.py 머리에
                #    `/* AUTO-VERIFY FEEDBACK */` 가 들어가 SyntaxError). 피드백이 아닌 가장
                #    최근 커밋까지만 취하고, 없으면 결과 없음으로 둔다.
                result, why = _rework_result_commit(repo, f"{remote}/{target_branch}",
                                                    f"{remote}/{source}")
                if why:
                    return Integration(error=f"재작업 결과 커밋 확인 실패: {source} — {why}")
                if not result:
                    continue
                found += 1
                # 검증 여부는 큐의 조각 상태가 정한다 — 이 갈래는 실패 조각뿐이다.
                rework_evidence.append({"task_id": tid, "status": "failed", "branch": source,
                                        "head": result, "source": source_kind,
                                        "verified": False})
                if not _touches_outside_ax(repo, f"{remote}/{target_branch}", result):
                    ax_only.append(source)
                    continue
                rc_s, merged_out, clash = _merge_ref(repo, result, f"{lab}: {source} @ {result[:12]}")
                if rc_s != 0:
                    return Integration(merged=merged, conflict=bool(clash), conflict_branch=source,
                                       error=_merge_failed(f"재작업 결과 `{source}`", merged_out, clash))
                merged.append(source)
            if not found:
                missing_results.append({"task_id": tid, "status": "failed",
                                        "reason": "결과 커밋이 없다 — 서브 브랜치에는 [revise] 피드백 "
                                                  "커밋만 있다(층1/층2 차단은 커밋하지 않는다). "
                                                  "실패 사유는 다음 골조의 근거로 남는다"})
            continue
        # `#840` — ⑦ 에서 이 조각 대신 후보를 채택했으면 원래 조각 브랜치는 원격에 남아 있어도
        #    머지하지 않는다(작업 브랜치 머지로 채택분이 이미 이 트리에 있다).
        if not failed_task and rc == 0:
            sha = adopted_merge(repo, remote, target_branch, work_id, dur)
            if sha:
                advanced.append(dur)
                logf("integrate", f"durable {dur} — ⑦ 에서 클라우드 후보로 대체 채택됐다 "
                                  f"({sha[:10]}) · 원래 조각은 머지하지 않는다 (#840)")
                continue
        if rc == 0 and not ls.strip():
            # 🔴 `#787` — ⑺ 전진 때 작업 브랜치에 들어가고 정리된 서브 브랜치. 위 feature 머지로
            #    이미 이 트리에 있다. 증거(머지 커밋)가 없으면 아래 「통째 중단」 그대로다.
            sha = advanced_merge(repo, remote, target_branch, work_id, dur)
            if sha:
                advanced.append(dur)
                logf("integrate", f"durable {dur} — ⑺ 전진 때 작업 브랜치에 머지됐다 "
                                  f"({sha[:10]}) · 브랜치는 정리됨 (#787)")
                continue
        if rc != 0 or not ls.strip():
            return Integration(merged=merged, skipped=skipped, missing_durable=dur,
                               error=f"verified task {tid} 의 durable `{dur}` 가 {remote} 에 없다 — 통째 중단")
        rc, out = _git_rc(repo, "fetch", remote, dur)
        if rc != 0:
            return Integration(merged=merged, skipped=skipped, missing_durable=dur,
                               error=f"durable fetch 실패: {dur} — {out[:200]}")
        # [중요] **`#319` ⓐ (사용자 결정 2026-08-27) — 매니페스트 전용 조각은 머지하지 않는다.**
        #    실측 2026-08-27: 통합자가 코드를 **작업 브랜치**에 올리므로 조각 durable 에는
        #    `.ax/tasks/<T>/context.md` **하나만** 남고, 그것은 작업 브랜치에서 도달 불가한
        #    형제 분기다. 그대로 머지하면 **인프라 파일이 게임 `main` 에 들어간다.**
        #    [주의] 그렇다고 무조건 건너뛰지는 않는다 — attempt 경로(`attempt.merge_verified`)는
        #    조각 durable 에 **소스**를 올린다. 그것을 건너뛰면 검증된 코드가 조용히 사라진다.
        #    그래서 판정은 「이 조각이 `.ax/` 밖을 건드리나」다.
        outside = _touches_outside_ax(repo, f"{remote}/{target_branch}", f"{remote}/{dur}")
        if not outside:
            ax_only.append(dur)
            logf("integrate", f"durable {dur} — 매니페스트 전용이라 머지하지 않는다 (#319 ⓐ)")
            continue
        rc, out, clash = _merge_ref(repo, f"{remote}/{dur}", f"{lab}: {dur}")
        if rc != 0:
            return Integration(merged=merged, skipped=skipped, conflict=bool(clash), conflict_branch=dur,
                               error=_merge_failed(f"durable `{dur}`", out, clash))
        merged.append(dur)
        logf("integrate", f"durable {dur} 머지 (`.ax/` 밖 변경 {len(outside)}건)")

    # [중요] **마지막 가드 — 어느 경로로 새든 여기서 잡는다** (`#319` ⓐ).
    #    위 판정을 우회해 `.ax/` 가 트리에 들어왔다면 그것은 계약 위반이다. 조용히 넘기면
    #    `main` 에 인프라 파일이 박히고, 그건 사람이 손으로 걷어내야 한다.
    stray = _ax_paths_in_tree(repo)
    if stray:
        return Integration(merged=merged, skipped=skipped, ax_only=ax_only,
                           error=("[중요] 통합 트리에 `.ax/` 파일이 들어왔다 — 게임 `main` 에 "
                                  "인프라 파일을 넣지 않는다(`#319` ⓐ). 통째 중단: "
                                  + ", ".join(stray[:5])))
    return Integration(ok=True, merged=merged, skipped=skipped, ax_only=ax_only, advanced=advanced,
                       rework_evidence=rework_evidence, missing_results=missing_results,
                       adopted=adopted)


def _rework_result_commit(repo: Path, base_ref: str, ref: str) -> tuple:
    """`(결과 커밋, 오류)` — `base_ref..ref` 에서 `[revise]` 피드백이 아닌 가장 최근 커밋 (#805).

    없으면 `("", "")`. 피드백 커밋이 결과 커밋보다 앞에 있으면 함께 들어오지만, 그 뒤의
    워커 커밋이 피드백 블록을 걷어낸 상태다(워커 계약). 뒤에 붙은 피드백은 들어오지 않는다.

    [중요] 접두어의 단일 정본은 `branch_names.FEEDBACK_COMMIT_PREFIX` — `revise`(writer)와
    여기(reader)가 공유한다. `revise` 에서 읽지 않는다: 이 파일은 요청자에 배달되고 `revise` 는
    아니다(배달 폐포 — `test_client_bundle`).
    """
    rc, out = _git_rc(repo, "log", "--format=%H%x09%s", f"{base_ref}..{ref}")
    if rc != 0:
        return "", out[:200]
    for line in out.splitlines():
        sha, _, subject = line.partition("\t")
        if sha.strip() and not subject.startswith(FEEDBACK_COMMIT_PREFIX):
            return sha.strip(), ""
    return "", ""


def _touches_outside_ax(repo: Path, base_ref: str, dur_ref: str) -> list:
    """`base_ref` 대비 `dur_ref` 가 **`.ax/` 밖**에서 바꾼 파일. 못 재면 **[]가 아니라 전부**.

    [중요] fail-closed 의 방향이 여기서는 **머지 쪽**이다 — 못 쟀는데 건너뛰면 검증된 코드가
    조용히 사라진다. 그 반대(불필요한 머지)는 아래 `_ax_paths_in_tree` 가드가 잡는다.
    """
    rc, out = _git_rc(repo, "diff", "--name-only", f"{base_ref}...{dur_ref}")
    if rc != 0:
        return ["(diff 실패 — 머지 쪽으로 접는다)"]
    return [ln.strip() for ln in out.splitlines()
            if ln.strip() and not ln.strip().startswith(".ax/")]


def _ax_paths_in_tree(repo: Path) -> list:
    """통합 트리(HEAD)에 남아 있는 `.ax/` 추적 파일. 없으면 `[]`."""
    rc, out = _git_rc(repo, "ls-tree", "-r", "--name-only", "HEAD", ".ax")
    if rc != 0:
        return []
    return [ln.strip() for ln in out.splitlines() if ln.strip()]


# ─────────────────────────────────────────────────────────────
# 정리 — [중요] **계획만 낸다.** 지우는 것은 사람의 자리다
# ─────────────────────────────────────────────────────────────

@dataclass
class CleanupPlan:
    """`delete` 는 *"지워도 잃는 것이 없다"* 로 판정된 것뿐이다."""
    delete: list = field(default_factory=list)      # (ref, tip) — base 에서 도달 가능
    keep: list = field(default_factory=list)        # (ref, 이유) — [중요] 증거
    errors: list = field(default_factory=list)

    def commands(self, remote: str = DEFAULT_REMOTE) -> list:
        """사람이 그대로 붙여 넣을 명령. [중요] **우리가 실행하지 않는다.**"""
        return [f"git push {remote} --delete {ref}" for ref, _ in self.delete]

    def summary(self) -> str:
        return (f"정리 계획 — 지워도 되는 것 {len(self.delete)}건 · "
                f"[중요] 보존(증거) {len(self.keep)}건" +
                (f" · 오류 {len(self.errors)}건" if self.errors else ""))


def apply_branch_cleanup(repo: Path, plan: "CleanupPlan", *, remote: str = DEFAULT_REMOTE,
                         logf=C._noop_log) -> tuple:
    """[중요] **`plan.delete` 만** 지운다 — 그건 *"base 에서 도달 가능"* 으로 판정된 것뿐이다.

    사용자 결정 2026-08-21: 원전 `finalize_work` 6단계 동등으로 올린다(③ 원격 브랜치 정리).
    2026-08-16 의 *"브랜치 삭제는 사람"* 을 뒤집는 것이고, 뒤집어도 안전한 근거는 **가드가
    둘**이라는 점이다 — 이 함수는 `plan.delete`(도달 가능분)만 받고, 그 위에서 pre-push 훅
    (`#125`)이 **같은 판정을 한 번 더** 한다. 훅이 거부하면 그건 우리 판정이 틀렸다는 뜻이므로
    **밀어붙이지 않는다**(`--no-verify` 금지).

    [주의] **실패는 머지를 되돌리지 않는다** — 머지는 이미 끝났고 브랜치가 남는 것은 잡음일
    뿐이다. 사유를 돌려주고 사람이 본다. 반환: `(deleted, failed)`.
    """
    deleted, failed = [], []
    for ref, tip in (plan.delete if plan else []):
        rc, out = _git_rc(repo, "push", remote, "--delete", ref)
        if rc == 0:
            deleted.append(ref)
            logf("cleanup", f"삭제 {ref} ({tip[:8]})")
        else:
            failed.append((ref, out.strip()[:160]))
            logf("cleanup", f"[주의] 삭제 실패 {ref} — {out.strip()[:120]}")
    return deleted, failed


def prune_local_base(repo: Path, *, work: dict, target: str, remote: str = DEFAULT_REMOTE,
                     base_branch: str = BASE_BRANCH, logf=C._noop_log) -> tuple:
    """🔴 마감 뒤 **요청자 로컬의 작업 브랜치 하나**를 지운다 (`#373`). 반환 `(deleted, kept)`.

    `apply_branch_cleanup` 은 원격만 지운다(`push --delete`). 요청자가 정본 ⑵ 에서 만든
    `task/<work>/base` 는 **사람의 체크아웃**에 남고 아무도 안 지웠다(실측 2026-09-10 · 10-18 · 10-31 재현).

    지우는 조건 — 하나라도 판정 못 하면 **보존**(fail-closed, `cleanup.py` 와 같은 방향):
        ① 큐 `work.target_branch` 와 이름이 **정확히** 같다 — 기록이 없으면 이름을 유도하지 않는다
        ② 로컬 tip 이 `<remote>/<base>` 에서 **도달 가능**(`#125` 기준 · 호출자가 막 fetch 했다)
        ③ 어느 worktree 에도 체크아웃돼 있지 않다
    [주의] `git branch -d` 를 쓰지 않는다 — 그것은 `origin/main` 이 아니라 **지금 HEAD·upstream**
       기준이라, 마감이 사람의 로컬 `main` 을 안 움직이는 한 거의 항상 거절된다(실측 2026-10-31).
       대신 ②를 직접 판정하고 `update-ref -d <ref> <확인한 커밋>` 으로 지운다 — 그 사이 ref 가
       바뀌면 git 이 거절한다. 도달 판정은 **커밋만** 본다(미추적 파일은 브랜치에 없다).
    """
    stored = ((work or {}).get("target_branch") or "").strip()
    ref = f"refs/heads/{target}"

    def keep(why: str) -> tuple:
        logf("cleanup", f"로컬 작업 브랜치 보존 {target or '(없음)'} — {why}")
        return [], [(target, why)]

    if not stored or stored != target:
        return keep("큐에 기록된 target_branch 와 일치하지 않는다 — 이름을 유도해 지우지 않는다")
    rc, tip = _git_rc(repo, "rev-parse", "--verify", "--quiet", ref)
    tip = (tip or "").strip()
    if rc != 0 or not tip:
        logf("cleanup", f"로컬 작업 브랜치 없음 {target} — 지울 것 없음")
        return [], []
    tracking = f"refs/remotes/{remote}/{base_branch}"
    rc, _ = _git_rc(repo, "merge-base", "--is-ancestor", tip, tracking)
    if rc != 0:
        return keep(f"{remote}/{base_branch} 에서 도달하지 않는다(또는 판정 불가) — 미병합은 증거다")
    rc, wt = _git_rc(repo, "worktree", "list", "--porcelain")
    if rc != 0:
        return keep("worktree 목록을 못 읽었다 — 체크아웃 여부를 모른다")
    if f"branch {ref}" in (wt or "").splitlines():
        return keep("worktree 에 체크아웃돼 있다")
    rc, out = _git_rc(repo, "update-ref", "-d", ref, tip)
    if rc != 0:
        return keep(f"update-ref 거절: {(out or '').strip()[:120]}")
    logf("cleanup", f"로컬 작업 브랜치 삭제 {target} ({tip[:8]}) — {remote}/{base_branch} 에서 도달")
    return [target], []


def plan_branch_cleanup(repo: Path, *, tasks, work_id: str = "", target_branch: str = "",
                        remote: str = DEFAULT_REMOTE, base_branch: str = BASE_BRANCH,
                        logf=C._noop_log) -> CleanupPlan:
    """원전 `_cleanup_all_work_branches` 이식 — [중요] **지우지 않고 가른다.**

    원전은 리더가 적용·폐기할 때 work 관련 **모든** 원격 브랜치를 지운다(브랜치 증식 차단).
    우리는 기준이 다르다 — **`<remote>/<base>` 에서 도달 가능한 것만** 지울 수 있다
    (`#125` 사용자 결정 2026-08-14). 도달 불가면 그 커밋이 **거기에만 있을 수 있다.**

    [주의] 판정을 못 하면(tracking ref 없음·git 실패) **보존 쪽으로 기운다** — `pre_push_hook.sh`
    와 같은 방향의 fail-closed 다. 실행 자체를 안 하므로 여기서는 더 안전하다.
    """
    plan = CleanupPlan()
    tracking = f"refs/remotes/{remote}/{base_branch}"
    rc, _ = _git_rc(repo, "rev-parse", "--verify", "--quiet", tracking)
    if rc != 0:
        plan.errors.append(f"{tracking} 가 없어 도달 여부를 못 잰다 — 먼저 `git fetch {remote}`")

    # 🔴 [중요] **접두어로 훑는다 — 조각마다 이름을 조립하지 않는다** (`#362`, 2026-09-05).
    #
    # 종전에는 `durable_branch(work_id, tid)` 로 이름을 만들어 하나씩 `ls-remote` 했다. 그런데
    # 2026-09-04 에 이름에 라운드 한 겹이 늘었고(`task/<work>/r<N>/<조각>`), **머지 쪽만** 라운드를
    # 넘기도록 고쳐졌다. 정리 쪽은 옛 이름을 찾으니 `ls-remote` 가 **0건** → refs 에 안 들어오고 →
    # 삭제도 보존도 아닌 **「존재를 모름」** 이 됐다. 마감 노트가 *"durable 7건 머지 · 정리 삭제
    # 1건"* 이라는 자기모순을 쓰고도 조용했던 이유다.
    #
    # [중요] **이름 규약이 또 바뀌어도 안 깨진다** — 그 work 의 것이면 접두어에 걸린다.
    #    도달 가능 판정(미병합은 증거라 남긴다)은 그대로다. 지우는 기준을 넓힌 것이 아니라
    #    **찾는 방법**을 바꾼 것이다.
    # [주의] `work_id` 가 없으면 접두어를 만들 수 없다 — 그때만 옛 방식(조각별 조회)으로 떨어지고
    #    **그 사실을 로그에 남긴다**(조용히 절반만 훑지 않는다).
    refs: list = []
    seen: set = set()

    def _add(out: str) -> None:
        for line in (out or "").splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1].startswith("refs/heads/"):
                ref = parts[1][len("refs/heads/"):]
                if ref not in seen:
                    seen.add(ref)
                    refs.append((ref, parts[0]))

    if work_id:
        # `task/<work>/**` 와 `attempt/<work>/**` 를 통째로. base 도 여기 걸린다.
        for pat in (f"refs/heads/{DURABLE_PREFIX}/{work_id}/*",
                    f"refs/heads/{DURABLE_PREFIX}/{work_id}/*/*",
                    f"refs/heads/{ATTEMPT_PREFIX}/{work_id}/*",
                    f"refs/heads/{ATTEMPT_PREFIX}/{work_id}/*/*",
                    f"refs/heads/{ATTEMPT_PREFIX}/{work_id}/*/*/*"):
            rc, out = _git_rc(repo, "ls-remote", "--heads", remote, pat)
            if rc == 0:
                _add(out)
        # 🔴 **0건일 때 — 「이미 정리됨」과 「못 찾음」을 가른다** (드라이런이 잡은 오탐, 2026-09-05)
        #
        # 처음엔 *"조각이 있는데 0건이면 오류"* 로 적었는데, **이미 정리된 work 을 다시 훑으면
        # 정상 상태가 오류로 뜬다**(실측: 마감·삭제까지 끝낸 work 에서 경고가 났다).
        #
        # [중요] **접두어 훑기에서는 0건이 곧 「없다」다** — 이름을 조립하지 않으므로 규약이 바뀌어도
        #    걸린다. 그래서 0건 자체는 이상 신호가 아니다. **진짜 이상은 이것 하나**:
        #    **작업 브랜치(base)는 살아 있는데 조각이 하나도 없다** — 정리가 반쯤 된 상태다.
        if not refs and (tasks or []):
            logf("cleanup", f"[주의] `{DURABLE_PREFIX}/{work_id}/…` 로 원격 브랜치가 0건이다 "
                            f"— 이미 정리됐거나(정상) work_id·원격이 다르다")
    else:
        logf("cleanup", "[주의] work_id 가 없다 — 조각별 조회로 떨어진다(접두어 훑기 불가)")
        for t in tasks or []:
            tid = t.get("task_id")
            if not tid:
                continue
            for pat in (f"refs/heads/{ATTEMPT_PREFIX}/*/{tid}/*",
                        f"refs/heads/{DURABLE_PREFIX}/*/{tid}",
                        f"refs/heads/{DURABLE_PREFIX}/*/*/{tid}"):
                rc, out = _git_rc(repo, "ls-remote", "--heads", remote, pat)
                if rc == 0:
                    _add(out)

    n_pieces = len(refs)
    if target_branch:
        rc, out = _git_rc(repo, "ls-remote", "--heads", remote, target_branch)
        if rc == 0:
            _add(out)
    # 🔴 **반쯤 정리된 상태만 오류다** — base 는 살아 있는데 조각이 0건이면 누군가 조각만 지웠거나
    #    이름이 갈렸다는 뜻이다. 둘 다 사람이 봐야 한다.
    if work_id and (tasks or []) and n_pieces == 0 and len(refs) > 0:
        plan.errors.append(
            f"[중요] 작업 브랜치 `{target_branch}` 는 남아 있는데 조각 브랜치가 **0건**이다 "
            f"(조각 {len(tasks)}건 등재됨) — 정리가 반쯤 됐거나 이름 규약이 갈렸다. "
            f"정리를 건너뛴다(fail-closed)")

    for ref, tip in refs:
        if plan.errors:                       # 판정 자체가 불가 — 전부 보존
            plan.keep.append((ref, "도달 여부를 못 쟀다 (fail-closed: 보존)"))
            continue
        rc, _ = _git_rc(repo, "merge-base", "--is-ancestor", tip, tracking)
        if rc == 0:
            plan.delete.append((ref, tip))
        else:
            plan.keep.append((ref, f"[중요] {remote}/{base_branch} 에 병합되지 않았다 — 증거일 수 있다"))
    logf("cleanup", plan.summary())
    return plan


# ─────────────────────────────────────────────────────────────
# 검수 — [중요] 사람의 트리를 건드리지 않는다
# ─────────────────────────────────────────────────────────────

def review_tree_path(repo: Path, work_id: str) -> Path:
    """정본 **옆**. 안에 두면 `add -A` 와 색인 대상이 그것을 삼킨다(`attempt.py` 와 같은 규약)."""
    return Path(repo).parent / f"{REVIEW_TREE_PREFIX}-{work_id}"


@dataclass
class ReviewResult:
    ok: bool = False
    work_id: str = ""
    title: str = ""
    target_branch: str = ""
    redmine_issue_id: str = ""
    tree: str = ""
    merged_durables: list = field(default_factory=list)
    # [중요] `#319` ⓐ — 머지 **안 한** 매니페스트 전용 조각. "안 했다"와 "빠뜨렸다"는 다르다
    ax_only: list = field(default_factory=list)
    skipped: list = field(default_factory=list)
    conflicts: bool = False
    build_passed: bool = True
    build_skipped: bool = True
    build_detail: dict = field(default_factory=dict)
    gate_passed: bool = False
    diff_summary: str = ""
    recent_commits: str = ""
    files_changed: list = field(default_factory=list)
    status_flipped: bool = False
    redmine_note: str = ""      # [중요] 마스터 경유로 보낼 본문. 여기서 직접 쓰지 않는다
    error: str = ""


def review_work(repo: Path, *, work_id: str, work: dict, tasks,
                build_fn=None, remote: str = DEFAULT_REMOTE,
                base_branch: str = BASE_BRANCH, keep_tree: bool = False,
                logf=C._noop_log) -> ReviewResult:
    """시뮬레이션 통합 + (주입된) 빌드 + 요약. [중요] **어디에도 push 하지 않는다.**

    `work` / `tasks` 는 호출자가 큐(`GET /api/v1/works/<id>`)에서 읽어 넘긴다 — 이 모듈이
    HTTP 를 알면 테스트가 큐를 띄워야 한다.

    [중요] **사람의 트리 미접촉**: 통합은 `<정본 옆>/ax-review-<work_id>` worktree 에서 돈다.
    원전처럼 `stash` + `checkout main` 을 하지 않는다 (모듈 머리말의 반사실 실측).
    """
    r = ReviewResult(work_id=work_id)
    # [중요] `#319` — 저장된 값이 이기고, 없으면 **work_id 에서 유도**한다.
    #    이름의 SSOT 는 큐가 발급한 work_id 이므로 유도는 지어내는 것이 아니다.
    target = work_base_branch(work_id, work)
    if not target:
        r.error = ("작업 브랜치를 정할 수 없다 — work_id 도 target_branch 도 쓸 수 없다 "
                   "(`#319`: 이름은 `task/<work_id>/base`)")
        return r
    r.target_branch = target
    r.title = (work or {}).get("title") or work_id
    r.redmine_issue_id = str((work or {}).get("redmine_issue_id") or "")
    is_push = (work or {}).get("distribution_mode") == "push"

    tree = review_tree_path(repo, work_id)
    r.tree = str(tree)
    try:
        rc, out = _git_rc(repo, "fetch", remote, base_branch)
        if rc != 0:
            r.error = f"{remote}/{base_branch} fetch 실패: {out[:200]}"
            return r
        # [중요] 기준은 **원격 main** 이다. 로컬 main 은 사람이 어디에 두었는지 모른다.
        if tree.exists():
            _git_rc(repo, "worktree", "remove", "--force", str(tree))
        rc, out = _git_rc(repo, "worktree", "add", "--detach", "--force",
                          str(tree), f"{remote}/{base_branch}")
        if rc != 0:
            r.error = f"검수 worktree 생성 실패: {out[:200]}"
            return r
        logf("review", f"worktree {tree.name} = {remote}/{base_branch} (사람 트리 미접촉)")

        label = f"[REVIEW SIM] {work_id}: {r.title}"
        if is_push:
            integ = integrate_durables(tree, work_id=work_id, target_branch=target, tasks=tasks,
                                       merge_label=label, remote=remote, logf=logf)
        else:
            rc, out = _git_rc(tree, "fetch", remote, target)
            if rc != 0:
                integ = Integration(error=f"feature fetch 실패: {out[:200]}")
            else:
                rc, out, clash = _merge_ref(tree, f"{remote}/{target}", label)
                if rc != 0:
                    integ = Integration(conflict=bool(clash), conflict_branch=target,
                                        error=_merge_failed(f"{target} → {base_branch}", out, clash))
                else:
                    integ = Integration(ok=True, merged=[target])
        r.merged_durables = integ.merged
        r.ax_only = integ.ax_only
        r.skipped = integ.skipped
        r.conflicts = integ.conflict
        if not integ.ok:
            r.error = integ.error
            return r

        # 요약 — [중요] 비교 대상은 **원격** base 다
        r.diff_summary = _git(tree, "diff", f"{remote}/{base_branch}", "HEAD", "--stat",
                              check=False)[-3000:]
        r.recent_commits = _git(tree, "log", f"{remote}/{base_branch}..HEAD", "--oneline", "-20",
                                check=False)[-2000:]
        names = _git(tree, "diff", f"{remote}/{base_branch}", "HEAD", "--name-only", check=False)
        r.files_changed = [ln.strip() for ln in names.splitlines() if ln.strip()]

        if build_fn is not None:
            r.build_skipped = False
            logf("review", "빌드 호출 — 검수 트리 위")
            bres = build_fn(tree) or {}
            r.build_detail = dict(bres)
            r.build_passed = bool(bres.get("ok"))
            logf("review", f"빌드 결과 build_passed={r.build_passed}")
        r.gate_passed = r.build_passed
        r.ok = True

        if not r.build_skipped and not r.gate_passed:
            # 원전 7) — 빌드 실패면 Redmine 코멘트. [중요] **키가 여기 없다**(우리 키는 디스크에
            # 없고 컨테이너 DB 에 있다) → 본문만 만들어 돌려주고 **마스터 경유**로 보낸다
            # (사용자 결정 2026-08-16).
            r.redmine_note = (
                f"[리뷰 단계 빌드 실패] 요청자가 시뮬레이션 통합 + 빌드 시도\n"
                f"- 검수 트리: {tree.name} (시뮬레이션 — {base_branch} 미변경)\n"
                f"- 통합된 durable {len(r.merged_durables)}건"
                + (f" · [주의] 매니페스트 전용이라 **머지하지 않은 것** "
                   f"{len(r.ax_only)}건 (`#319` ⓐ — 게임 `main` 에 `.ax/` 를 넣지 않는다)"
                   if r.ax_only else "") + "\n"
                f"- 상세: {str(r.build_detail)[:1500]}")
        return r
    except GitError as e:
        r.error = f"git 오류: {e}"
        return r
    finally:
        if not keep_tree and tree.exists():
            _git_rc(repo, "worktree", "remove", "--force", str(tree))
            _git_rc(repo, "worktree", "prune")
            logf("review", f"검수 트리 제거 {tree.name}")


# ─────────────────────────────────────────────────────────────
# 반려 · 승인 — [중요] 큐 호출은 **주입 가능한 한 자리**로 모은다
# ─────────────────────────────────────────────────────────────

def _default_api(method: str, path: str, payload=None):
    """큐 호출. [중요] `runner._api` 를 **재사용한다** — 토큰·타임아웃·오류 형태를 따로 만들면
    조용히 갈라진다(`coordinator._git_cmd` 를 공유하는 것과 같은 이유).

    [주의] **요청자(`.33`)에는 이 경로가 없다** — 배달되는 것은 이 모듈의 의존 폐포뿐이고
    큐 토큰은 그 기계에 두지 않는다(`client/bundle.py`: *"토큰은 이 번들에 넣지 않는다"*).
    거기서는 호출자가 `api=` 를 주입한다(MCP 도구가 토큰을 갖고 있다). [중요] 그래서 여기서
    맨 `ImportError` 를 내지 않고 **무엇을 해야 하는지** 말한다.
    """
    try:
        from . import runner
    except ImportError as e:
        raise ReviewError(
            "이 머신에는 큐 클라이언트가 없다 — `api=` 를 주입하라 "
            "(요청자에는 토큰을 두지 않는다: client/bundle.py)") from e
    return runner._api(method, path, payload)


def fetch_work(work_id: str, *, api=None) -> tuple:
    """큐에서 `(work, tasks)`. [중요] 이 모듈에서 HTTP 를 아는 유일한 자리다."""
    resp = (api or _default_api)("GET", f"/api/v1/works/{work_id}") or {}
    return (resp.get("work") or {}), (resp.get("tasks") or [])


def _decision(result: str, reviewer: str, notes: str = "") -> dict:
    from datetime import datetime, timezone
    return {"decided_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "decided_by": reviewer or None, "result": result, "notes": notes or None}


@dataclass
class Decision:
    ok: bool = False
    work_id: str = ""
    merge_status: str = ""
    noop: bool = False
    pushed: bool = False
    merged_durables: list = field(default_factory=list)
    # [중요] `#319` ⓐ — 머지 **안 한** 매니페스트 전용 조각. "안 했다"와 "빠뜨렸다"는 다르다
    ax_only: list = field(default_factory=list)
    # `#787` — ⑺ 전진 때 작업 브랜치로 들어가고 정리된 서브 브랜치(작업 브랜치 머지로 반영)
    advanced_durables: list = field(default_factory=list)
    tree: str = ""
    cleanup: object = None          # CleanupPlan — [중요] 계획일 뿐이다
    commands: list = field(default_factory=list)
    redmine_note: str = ""
    redmine_issue_id: str = ""
    queue_patched: bool = False
    # 원전 6단계 동등 (사용자 결정 2026-08-21) — ② Redmine 기재 · ③ 브랜치 정리 실행
    merge_commit: str = ""          # main 에 올라간 머지 커밋 (원전이 이슈에 적는 그 값)
    redmine_posted: bool = False    # 노트 전송 성공 (마스터 대행 경유)
    redmine_error: str = ""         # `#875` — 재시도까지 실패한 마지막 사유(대행 `result` 그대로)
    deleted_branches: list = field(default_factory=list)
    cleanup_failed: list = field(default_factory=list)   # (ref, 사유) — 실패해도 머지는 끝났다
    # `#373` — 요청자 로컬의 작업 브랜치 정리 (원격 정리와 별개)
    local_deleted: list = field(default_factory=list)
    local_kept: list = field(default_factory=list)       # (브랜치, 사유)
    # `#840` T4 — 마감 뒤 원격에 남은 것 중 클라우드 재검증 부류. [중요] **보고만** 한다(지우지 않는다)
    leftover_candidates: list = field(default_factory=list)   # [ref] — 미채택 후보
    replaced_originals: list = field(default_factory=list)    # [(원래 조각 ref, 채택 후보)]
    error: str = ""

    @property
    def cleanup_ok(self) -> bool:
        """🔴 **지워도 되는 것을 다 지웠나** (`#371`, 2026-09-05).

        [중요] **보존은 실패가 아니다** — 미병합 브랜치는 증거라서 남기는 것이 규칙이다(`#125`).
        판정 대상은 **도달 가능하다고 판정됐는데 삭제에 실패한 것**뿐이다.

        [중요] **마감의 성공/실패와 분리한다.** `main` 머지는 이미 끝난 뒤라 정리 실패를
        `ok=False` 로 만들면 「마감 실패인데 main 에는 올라가 있다」가 된다(사용자 결정
        2026-09-05). 강제는 `#372`(차단 게이트) 한 곳에서 한다 — 여기서는 **사실만** 낸다.
        """
        return not self.cleanup_failed


def reject_work(repo: Path, *, work_id: str, work: dict, tasks, reviewer: str = "",
                reason: str = "", api=None, remote: str = DEFAULT_REMOTE,
                base_branch: str = BASE_BRANCH, logf=C._noop_log) -> Decision:
    """원전 `reject_work_impl` 이식 — 상태·통지 마무리. [중요] **브랜치를 지우지 않는다.**

    원전은 push work 반려 시 관련 원격 브랜치를 **전부** 지운다(증식 차단). 이 함수는 요청자
    쪽에서도 돌므로 계획만 낸다. 🔴 `#821` (사용자 결정 2026-10-13: *"브랜치는 분리되어 있어,
    문법 문제든 검증 실패든 main 은 온존하니 그냥 놔두고 사용자에게 고지해"*) — 반려 work 의
    `task/<W>/*` 는 마스터 정리(`cleanup.sweep_terminal`, `#787` ①)도 **지우지 않는다**. 그 자동
    삭제는 취소(cancelled) work 에만 남았다. `main` 은 건드리지 않으며, 영구 종결은 사람이 판단한다.
    """
    d = Decision(work_id=work_id)
    cur = (work or {}).get("merge_status")
    d.redmine_issue_id = str((work or {}).get("redmine_issue_id") or "")
    if cur == "rejected":
        d.ok, d.noop, d.merge_status = True, True, "rejected"
        return d
    if cur == "merged":
        d.error = "이미 merged 된 work — 반려할 수 없다"
        return d

    try:
        (api or _default_api)("PATCH", f"/api/v1/works/{work_id}",
                              {"merge_status": "rejected",
                               "review_decision": _decision("rejected", reviewer, reason)})
        d.queue_patched = True
    except Exception as e:                                  # noqa: BLE001
        # [중요] 조용히 넘기지 않는다 — 큐 상태가 안 바뀌면 이 work 는 계속 열려 있다
        d.error = f"큐 상태 갱신 실패 (수동 갱신 필요): {type(e).__name__}: {e}"
        logf("reject", d.error)

    d.merge_status = "rejected"
    d.cleanup = plan_branch_cleanup(repo, tasks=tasks, work_id=work_id,
                                    target_branch=work_base_branch(work_id, work),
                                    remote=remote, base_branch=base_branch, logf=logf)
    d.commands = d.cleanup.commands(remote)
    d.redmine_note = (
        f"[반려] 검토자={reviewer or '(미지정)'}\n\n"
        f"사유: {reason or '(미입력)'}\n\n"
        f"- [중요] 원격 `task/<work>/*` 는 지우지 않고 그대로 남겨 둔다 "
        f"(#821 — 반려 work 브랜치 보존 · 사용자 결정 2026-10-13). 서브 브랜치는 분리돼 있어 "
        f"`main` 은 변경되지 않았다\n"
        f"- 영구 종결은 사람이 판단한다")
    # `#875` — 종전에는 본문만 만들고 게시는 호출자 몫이었는데, 요청자 스킬에 게시 절차가 없어 반려
    #    노트가 실제로 남지 않았다. 큐를 바꾼 뒤에만, 대행 경로로 **노트만** 단다(상태는 그대로 —
    #    반려의 영구 종결은 사람이 판단한다).
    if d.queue_patched:
        _post_redmine(d, api, work_id=work_id, logf=logf, tag="reject")
    d.ok = not d.error
    return d


_TASK_TERMINAL = ("verified", "failed", "cancelled")


REDMINE_POST_TRIES = 3          # `#875` — 1회 + 재시도 2회
REDMINE_RETRY_SEC = 3.0


def _post_redmine(d: "Decision", api, *, work_id: str, logf, tag: str,
                  status_name: str = "", done_ratio=None, sleep=None) -> None:
    """마스터 대행(`/api/v1/redmine/note`)으로 노트를 단다 — finalize·reject·cancel 공용. 실패는 기록만.

    [DOC] #875 실측: ⑴ 대행은 Redmine 실패도 **HTTP 200 + `ok: false`** 로 돌려준다 — 예외만 보던 종전
          코드는 실패를 「게시됨」으로 찍었다(cancel 노트가 422 로 거절됐는데 redmine_posted=True).
          ⑵ 조각 취소 직후 큐가 같은 이슈에 「라운드 종결」 노트를 비동기로 달아 같은 초에 겹쳤다 —
          그래서 실패하면 잠시 뒤 다시 보낸다(41초 뒤 같은 본문은 성공했다).
    """
    import time as _time
    if not d.redmine_issue_id:
        logf(tag, "[주의] 이 work 에 Redmine 이슈가 없다 — 노트를 남기지 않는다")
        return
    body = {"issue_id": int(d.redmine_issue_id), "notes": d.redmine_note, "work_id": work_id}
    if status_name:
        body["status_name"] = status_name
    if done_ratio is not None:
        body["done_ratio"] = done_ratio
    wait = sleep or _time.sleep
    last = ""
    for attempt in range(1, REDMINE_POST_TRIES + 1):
        try:
            r = (api or _default_api)("POST", "/api/v1/redmine/note", body)
        except Exception as e:                               # noqa: BLE001
            last = f"{type(e).__name__}: {e}"
        else:
            if not isinstance(r, dict) or r.get("ok") is not False:
                d.redmine_posted = True
                if attempt > 1:
                    logf(tag, f"Redmine 기재 — {attempt}번째 시도에 성공")
                return
            last = str(r.get("result") or r.get("error") or "ok: false")
        logf(tag, f"[주의] Redmine 기재 실패 ({attempt}/{REDMINE_POST_TRIES}) — {last[:160]}")
        if attempt < REDMINE_POST_TRIES:
            wait(REDMINE_RETRY_SEC)
    d.redmine_error = last


def cancel_work(repo: Path, *, work_id: str, work: dict, tasks, reviewer: str = "",
                reason: str = "", confirm: bool = False, api=None,
                logf=C._noop_log) -> "Decision":
    """⑦ 대기·진행 중 work 을 **취소**로 종결한다 (`#875`). [중요] `confirm=False` 가 기본이다.

    [DOC] #875: 취소 입구가 없어 큐 PATCH 를 직접 쓰면 Redmine 이슈가 열린 채 남았다(실측 #873).
          확인되면 ① 아직 terminal 이 아닌 조각을 취소 ② 큐 `merge_status=cancelled` ③ 그 work 의
          Redmine 이슈에 노트 + 「완료」·100 (finalize 와 같은 대행 경로 — 닫힌 상태는 「완료」 하나다).
          원격 `task/<W>/*` 는 여기서 지우지 않는다 — 마스터 정리 주기(`#787`, refs/ax/pruned 보존)의 몫.
          🔴 반려(rejected) work 은 취소로 바꾸지 않는다 — `#821` 브랜치 보존 결정을 우회하는 길이 된다.
    """
    d = Decision(work_id=work_id)
    cur = (work or {}).get("merge_status")
    d.redmine_issue_id = str((work or {}).get("redmine_issue_id") or "")
    if cur == "cancelled":
        d.ok, d.noop, d.merge_status = True, True, "cancelled"
        return d
    if cur in ("merged", "rejected"):
        d.error = (f"이미 {cur} 된 work — 취소할 수 없다"
                   + (" (#821 반려 보존을 우회하지 않는다)" if cur == "rejected" else ""))
        return d
    live = [t for t in (tasks or []) if str(t.get("status") or "") not in _TASK_TERMINAL]
    d.redmine_note = (
        f"[취소] 검토자={reviewer or '(미지정)'}\n\n"
        f"사유: {reason or '(미입력)'}\n\n"
        f"- 큐 merge_status: {cur or '(없음)'} → cancelled · 진행 중 조각 {len(live)}개 취소\n"
        f"- 원격 `task/<work>/*` 는 마스터 정리 주기(#787)가 지우고 tip 을 `refs/ax/pruned/` 에 보존한다\n"
        f"- `main` 은 변경되지 않았다")
    if not confirm:
        d.merge_status = cur or ""
        d.commands = [f"review.cancel_work(repo, work_id={work_id!r}, ..., confirm=True)"]
        d.ok = True
        logf("cancel", f"[계획] {work_id} — 조각 {len(live)}개 취소 · 큐 cancelled · Redmine 「완료」 (confirm=False)")
        return d
    call = api or _default_api
    for t in live:
        tid = t.get("task_id")
        try:
            call("POST", f"/api/v1/tasks/{tid}/cancel", {"reason": f"work 취소(#875) — {reason}"[:300]})
        except Exception as e:                               # noqa: BLE001
            d.error = f"조각 {tid} 취소 실패 — work 은 바꾸지 않는다: {type(e).__name__}: {e}"
            logf("cancel", d.error)
            return d
    try:
        call("PATCH", f"/api/v1/works/{work_id}",
             {"merge_status": "cancelled",
              "review_decision": _decision("cancelled", reviewer, reason)})
        d.queue_patched = True
    except Exception as e:                                   # noqa: BLE001
        d.error = f"큐 상태 갱신 실패 (수동 갱신 필요): {type(e).__name__}: {e}"
        logf("cancel", d.error)
        return d
    d.merge_status = "cancelled"
    _post_redmine(d, api, work_id=work_id, logf=logf, tag="cancel", status_name="완료", done_ratio=100)
    d.ok = True
    return d


def finalize_work(repo: Path, *, work_id: str, work: dict, tasks, reviewer: str = "",
                  confirm: bool = False, api=None, remote: str = DEFAULT_REMOTE,
                  base_branch: str = BASE_BRANCH, logf=C._noop_log, expect: tuple = ()) -> Decision:
    """원전 `finalize_work_impl` 이식 — 승인 → 통합 → `main` 반영.

    티켓으로 도는 작업(`#1439`)은 큐를 바꾸는 데까지만 한다. Root 티켓은 `main_apply` 가 마감 추적에 올린 뒤 닫는다.
    `expect=(메인 브랜치, 분산작업 브랜치)` 를 주면 합친 두 커밋이 그것과 같을 때만 push 한다.

    [중요] **`confirm=False` 가 기본이다** (fail-closed). 그때는 검수 트리에서 통합만 하고
    **push 하지 않으며**, 사람이 그대로 실행할 명령을 돌려준다. 사용자 결정(2026-08-16):
    *"머지·push 는 승인 후 자동, 브랜치 삭제는 사람"*. 승인은 대화에서 일어나므로 코드의
    기본값은 **안 하는 쪽**이어야 한다.

    [중요] **사람의 트리에서 `checkout main` 을 하지 않는다** — 원전은 그렇게 하지만 그 자리는
    우리에겐 사람의 워킹트리다(모듈 머리말). 대신 `<정본 옆>` worktree 를 `<remote>/<base>`
    에 세워 통합하고 **`HEAD:<base>` 로 push** 한다. [주의] 그래서 사람의 로컬 `main` 은 그대로다 —
    끝난 뒤 `git pull` 하면 된다. 그 편이 안전하다.
    """
    d = Decision(work_id=work_id)
    status = (work or {}).get("merge_status")
    target = work_base_branch(work_id, work)
    d.redmine_issue_id = str((work or {}).get("redmine_issue_id") or "")
    if status == "merged":
        d.ok, d.noop, d.merge_status = True, True, "merged"
        return d
    if status not in ("ready_for_review", "in_progress"):
        d.error = (f"merge_status={status!r} — ready_for_review / in_progress 만 승인할 수 있다 "
                   f"(원전과 같은 게이트)")
        return d
    if not target:
        d.error = ("작업 브랜치를 정할 수 없다 — work_id 도 target_branch 도 쓸 수 없다 "
                   "(`#319`: 이름은 `task/<work_id>/base`)")
        return d

    is_push = (work or {}).get("distribution_mode") == "push"
    tree = review_tree_path(repo, work_id)
    d.tree = str(tree)
    try:
        rc, out = _git_rc(repo, "fetch", remote, base_branch)
        if rc != 0:
            d.error = f"{remote}/{base_branch} fetch 실패: {out[:200]}"
            return d
        if tree.exists():
            _git_rc(repo, "worktree", "remove", "--force", str(tree))
        rc, out = _git_rc(repo, "worktree", "add", "--detach", "--force",
                          str(tree), f"{remote}/{base_branch}")
        if rc != 0:
            d.error = f"통합 worktree 생성 실패: {out[:200]}"
            return d

        label = f"Merge work {work_id}: {(work or {}).get('title', target)}"
        if reviewer:
            label += f" (Reviewed-by: {reviewer})"
        if is_push:
            integ = integrate_durables(tree, work_id=work_id, target_branch=target, tasks=tasks,
                                       merge_label=label, remote=remote, logf=logf)
        else:
            rc, out = _git_rc(tree, "fetch", remote, target)
            if rc != 0:
                integ = Integration(error=f"feature fetch 실패: {out[:200]}")
            else:
                rc, out, clash = _merge_ref(tree, f"{remote}/{target}", label)
                if rc != 0:
                    integ = Integration(conflict=bool(clash), conflict_branch=target,
                                        error=_merge_failed(f"{target} → {base_branch}", out, clash))
                else:
                    integ = Integration(ok=True, merged=[target])
        d.merged_durables = integ.merged
        d.ax_only = integ.ax_only
        d.advanced_durables = list(integ.advanced)
        if not integ.ok:
            d.error = integ.error
            _git_rc(repo, "worktree", "remove", "--force", str(tree))   # 부분 머지 폐기
            _git_rc(repo, "worktree", "prune")
            return d

        push_cmd = f"git -C {tree} push {remote} HEAD:{base_branch}"
        if expect and _git(tree, "log", "-1", "--format=%P", "HEAD").split() != list(expect):
            d.error = "사용자가 본 뒤에 메인 브랜치나 분산작업 브랜치가 바뀌었다 — 올리지 않았다"
            _git_rc(repo, "worktree", "remove", "--force", str(tree))
            return d
        if confirm:
            rc, out = _git_rc(tree, "push", remote, f"HEAD:{base_branch}")
            if rc != 0:
                # [중요] 되돌리지 않는다 — 커밋은 이 트리에 그대로 있고 잃은 것이 없다.
                #    `--force` 로 밀지 않는다(하드룰). 사람이 판단한다.
                d.error = (f"{base_branch} push 거부됨 — 통합은 `{tree}` 에 그대로 있다. "
                           f"밀어내지 않는다: {out[:200]}")
                d.commands = [push_cmd]
                return d
            d.pushed = True
            rc2, head = _git_rc(tree, "rev-parse", "HEAD")
            d.merge_commit = (head or "").strip() if rc2 == 0 else ""
            logf("finalize", f"{remote}/{base_branch} 갱신 (durable {len(d.merged_durables)}건)"
                             + (f" · {d.merge_commit[:8]}" if d.merge_commit else ""))
        else:
            d.commands = [push_cmd]
            logf("finalize", "confirm=False — 통합만 하고 멈춘다 (트리 보존)")

        if d.pushed:
            try:
                (api or _default_api)("PATCH", f"/api/v1/works/{work_id}",
                                      {"merge_status": "merged",
                                       "review_decision": _decision("approved", reviewer)})
                d.queue_patched = True
            except Exception as e:                          # noqa: BLE001
                d.error = f"머지는 됐고 큐 상태 갱신만 실패했다 (수동 갱신 필요): {e}"
                logf("finalize", d.error)
            d.merge_status = "merged"
            _git_rc(repo, "fetch", remote, base_branch)      # 정리 판정의 입력을 새로 읽는다
            tickets = bool((work or {}).get("tickets"))      # `#1422` — 브랜치를 남기고 나중에 한 번에 정리한다
            if tickets:
                d.advanced_durables, d.ax_only = [*d.advanced_durables, *d.ax_only], []
            d.cleanup = CleanupPlan() if tickets else plan_branch_cleanup(
                repo, tasks=tasks, work_id=work_id, target_branch=target,
                remote=remote, base_branch=base_branch, logf=logf)
            # ── ③ 정리 실행 (원전 6단계 ③ · 사용자 결정 2026-08-21) ──────────
            # [중요] 머지가 끝난 **뒤**라 도달 가능 판정이 이제 참이다. 순서를 바꾸면
            #    (정리를 머지 전에 하면) 같은 ref 가 「미병합」으로 보여 아무것도 안 지워진다.
            d.deleted_branches, d.cleanup_failed = apply_branch_cleanup(
                repo, d.cleanup, remote=remote, logf=logf)
            # 못 지운 것만 사람 몫으로 남긴다 — 지운 것을 명령으로 또 주면 혼선이다
            d.commands += [f"git push {remote} --delete {ref}" for ref, _ in d.cleanup_failed]
            # `#373` — 원격 정리 뒤 요청자 로컬의 작업 브랜치. 조건·근거는 `prune_local_base`
            if not tickets:
                d.local_deleted, d.local_kept = prune_local_base(
                    repo, work=work, target=target, remote=remote, base_branch=base_branch, logf=logf)
            # `#840` T4 — 남은 미채택 후보·채택으로 대체된 원래 조각을 **사실로만** 싣는다.
            #    판정 근거는 방금 push·fetch 한 `<remote>/<base>` 이력의 채택 머지 제목이다.
            d.leftover_candidates, d.replaced_originals, adopt_err = leftover_candidate_report(
                repo, work_id=work_id, kept=d.cleanup.keep, rev=f"{remote}/{base_branch}", logf=logf)
            kept = len(d.cleanup.keep)
            d.redmine_note = (
                f"분산 작업 완료 — {base_branch} 머지 완료\n\n"
                f"- work_id: {work_id}\n"
                f"- 통합: 작업 브랜치 `{target}` + 소스를 든 durable "
                f"{len(d.merged_durables)}건 (no-ff)"
                + (f" · 매니페스트 전용 {len(d.ax_only)}건은 **머지하지 않았다** "
                   f"(`#319` ⓐ)" if d.ax_only else "")
                + (f" · ⑺ 전진 때 작업 브랜치로 들어간 조각 {len(d.advanced_durables)}건"
                   f"(서브 브랜치 정리됨 · `#787`)" if d.advanced_durables else "") + "\n"
                f"- 검토자: {reviewer or '(미지정)'}\n"
                + (f"- 커밋 연결: `{d.merge_commit}`\n" if d.merge_commit else "")
                + f"- 브랜치 정리: 삭제 {len(d.deleted_branches)}건"
                + (f" · [주의] 실패 {len(d.cleanup_failed)}건(사람 확인)" if d.cleanup_failed else "")
                + (f" · [중요] 보존 {kept}건 — 미병합은 증거다" if kept else "")
                # 🔴 **이름을 적는다** (`#371`) — 개수만 적으면 사람이 무엇을 확인해야 하는지
                #    모른다. 실측 2026-09-05: *"durable 7건 머지 · 정리 삭제 1건"* 이라는
                #    자기모순이 **개수만 적혀 있어서** 그냥 지나갔다.
                + ("\n  - [주의] **못 지운 것**: "
                   + ", ".join(f"`{ref}`" for ref, _ in d.cleanup_failed[:8])
                   + (f" 외 {len(d.cleanup_failed) - 8}건" if len(d.cleanup_failed) > 8 else "")
                   if d.cleanup_failed else "")
                + ("\n  - 보존(증거): "
                   + ", ".join(f"`{ref}`" for ref, _ in d.cleanup.keep[:8])
                   + (f" 외 {kept - 8}건" if kept > 8 else "")
                   if kept else "")
                + ("\n  - 삭제: "
                   + ", ".join(f"`{ref}`" for ref in d.deleted_branches[:8])
                   + (f" 외 {len(d.deleted_branches) - 8}건"
                      if len(d.deleted_branches) > 8 else "")
                   if d.deleted_branches else "")
                + ("".join(f"\n  - 로컬 작업 브랜치 삭제: `{b}`" for b in d.local_deleted)
                   + "".join(f"\n  - 로컬 작업 브랜치 보존: `{b}` — {why}"
                             for b, why in d.local_kept))
                # `#840` T4 — 보존분 중 클라우드 재검증 부류를 이름으로 따로 적는다(지우지 않았다)
                + (("\n- 클라우드 재검증 (#840) — 아래는 지우지 않고 원격에 남겼다"
                    + "".join(f"\n  - 클라우드 후보(미채택): `{ref}`"
                              for ref in d.leftover_candidates)
                    + "".join(f"\n  - 채택으로 대체된 원래 조각: `{ref}` (채택 `{cand}`)"
                              for ref, cand in d.replaced_originals)
                    + (f"\n  - [주의] 채택 이력을 못 읽었다 — 대체된 원래 조각을 가리지 못했다: "
                       f"{adopt_err[:160]}" if adopt_err else ""))
                   if (d.leftover_candidates or d.replaced_originals or adopt_err) else ""))
            # ── ② Redmine 기재 (원전 6단계 ② — 상태·머지 커밋) ──────────────
            # [중요] **키는 이 코드가 도는 기계에 없다** — 이 모듈은 `.33` 에도 배달된다.
            #    그래서 마스터 대행(`/api/v1/redmine/note`)을 지나간다. 값이 아니라 본문만 만든다.
            # 🔴 [중요] **여기서 닫는다 — 상태는 「완료」다** (사용자 2026-09-04:
            #    *"레드마인 닫고 메인에 머지해야지"*). 마감은 분산 작업의 끝이고, `main` 머지가
            #    이미 일어난 자리다.
            #    [주의] 종전 규약은 *"「해결」까지만 — 닫는 것은 사람"* 이었다. 그 규약이
            #    지키려던 것은 **사람이 판단한다**인데, `finalize_work(confirm=True)` 자체가
            #    사람의 승인 발화로만 도는 자리다. 자동으로 닫히는 것이 아니다.
            # [중요] **진행률도 채운다** (`#366`) — 상태만 바꾸면 닫힌 이슈가 0% 로 남는다.
            # `#875` — 공용 게시(응답 `ok` 확인 · 실패 시 재시도). 머지·정리는 끝났으니 실패는 사유만 싣는다.
            if tickets:
                d.redmine_note = ""                         # `#1439` — 닫기와 노트는 `main_apply` 의 몫이다
            elif d.redmine_issue_id:
                _post_redmine(d, api, work_id=work_id, logf=logf, tag="finalize",
                              status_name="완료", done_ratio=100)
        d.ok = not d.error
        return d
    except GitError as e:
        d.error = f"git 오류: {e}"
        return d
    finally:
        # [중요] push 했으면 트리를 지운다. **안 했으면 남긴다** — 그 안에 통합 결과가 있고,
        #    사람이 `commands` 를 그대로 실행할 대상이 그 트리다.
        if d.pushed and tree.exists():
            _git_rc(repo, "worktree", "remove", "--force", str(tree))
            _git_rc(repo, "worktree", "prune")


# ── 🔴 정본 ⑺ — **라운드 종결: 작업 브랜치를 한 칸 전진시킨다** (사용자 확정 2026-09-04) ──
#
# ## [중요] `main` 반영과 다른 단계다 — 오늘 그 둘을 섞어 오지시를 냈다
#
#     ② main 반영 판단   `review_work` + `finalize_work`   ← 작업 **전체**가 끝났을 때
#     ③ 라운드 종결      **여기**                          ← 매 라운드
#
# 사용자 서술: *"서브 브랜치들을 처음 등록된 분산 작업용 메인 브랜치에 머지하고 테스트하고
# 리뷰한뒤 버그가 있는가, 아니면 구조를 수정해야 하는가? 등을 확인하고 물어본뒤 분산 작업용
# 메인 브랜치에 커밋해 한단계 전진시키는거야."* · *"분산 작업 브랜치를 전진시킨게 재사용하기
# 위함이고. 전진한 메인 작업 브랜치를 기준으로 서브 작업이 있다면 해당 기점을 기준으로
# 서브 태스크용 브랜치를 추가할 생각이었어."*
#
# ## [중요] 원전에 없다 — **사용자 설계**다 (확인 2026-09-04)
#
# 원전 스킬 전수(13종)에 `review-work` 는 있고 라운드 루프는 없다. 원전 모델은
# 「조각 검증 → 서버가 feature 에 머지 → 리더가 feature→main」로 **한 번** 끝난다.
# 그러니 이것은 이식 누락이 아니라 원전보다 한 겹 더 있는 구조다. 만들기 전 셋을 답했다:
#
#     ① 원전에 있나       없다 (스킬 전수 확인)
#     ② 이미 잡는 게 있나  `integrate_durables`(머지만·push 0)와 `finalize_work`(confirm 게이트)
#                        가 재료다 — **조립이 없었을 뿐** 새로 만들지 않는다
#     ③ 오탐이면 뭐가 죽나 전진을 잘못 push 하면 다음 라운드 조각이 그 위에서 갈라진다.
#                        되돌리려면 사람이 브랜치를 되감아야 한다 → **`confirm` 게이트 필수**
#
# ## [중요] 기준이 `main` 이 아니라 **작업 브랜치**다
#
# `review_work` 는 `origin/main` 에 트리를 세운다(시뮬레이션이라 그게 맞다). 여기는
# **`origin/<작업 브랜치>`** 에 세운다 — 전진분 위에 얹는 것이므로.

ADVANCE_TREE_PREFIX = "ax-advance"


def build_verdict(res) -> tuple:
    """빌드 결과 → `(통과, 요약)`. **dict 와 객체 둘 다** 읽는다 (`#695` P5 · 실측 2026-09-30).

    🔴 [중요] 종전 `bool(getattr(res, "passed", res))` 는 **dict 를 늘 통과로 읽었다** — dict 에는
    `passed` **속성**이 없어 dict 자체가 돌아오고, 비어 있지 않은 dict 는 참이다. `.33` 의 실제
    `build_local.local_build_fn` 은 dict 를 돌려주므로 **실패한 빌드가 전진을 통과했다**(UE 포함).
    테스트는 `.passed` 속성이 있는 대역을 주입해서 이 경로를 한 번도 안 밟았다.
    [중요] 판정 키가 없으면 **통과가 아니다** — `passed` 도 `ok` 도 없는 dict 는 False 다.
    """
    if isinstance(res, dict):
        if "passed" in res:
            passed = res.get("passed") is True
        else:
            passed = res.get("ok") is True
        note = str(res.get("summary") or res.get("failure") or "") or str(res)[:300]
        return passed, note
    passed = getattr(res, "passed", None) is True
    s = getattr(res, "summary", None)
    note = s() if callable(s) else (str(s) if s else str(res))
    return passed, note


def advance_tree_path(repo: Path, work_id: str) -> Path:
    """정본 **옆**. `review_work` 트리와도 이름이 갈린다 — 둘이 동시에 있어도 안 부딪힌다."""
    return Path(repo).parent / f"{ADVANCE_TREE_PREFIX}-{work_id}"


@dataclass
class Advance:
    """라운드 종결 결과. [중요] **모르는 것을 통과로 접지 않는다.**"""
    ok: bool = False
    work_id: str = ""
    target_branch: str = ""          # 전진시킬 작업 브랜치
    before: str = ""                 # 전진 전 tip
    head: str = ""                   # 머지 뒤 트리의 HEAD
    pushed: bool = False
    merged: list = field(default_factory=list)
    ax_only: list = field(default_factory=list)
    skipped: list = field(default_factory=list)
    conflicts: bool = False
    build_passed: bool | None = None   # [중요] `None` = **안 쟀다**. False 와 다르다
    build_note: str = ""
    tree: str = ""
    commands: list = field(default_factory=list)
    notes: list = field(default_factory=list)   # 레드마인 기재 등 부수 기록
    # `#787` ② — 전진 뒤 지운 이번 라운드 서브 브랜치 `[(ref, 팁)]` · 못 지운 것 `[(ref, 사유)]`
    deleted_subbranches: list = field(default_factory=list)
    subbranch_kept: list = field(default_factory=list)
    error: str = ""
    rework: bool = False
    rework_evidence: list = field(default_factory=list)
    missing_results: list = field(default_factory=list)
    # `#840` — 이번 라운드 조각별 로컬 생성 표지·클라우드 후보 (`revalidation_report` 행)
    revalidation: list = field(default_factory=list)
    # `#840` — 사람이 채택한 후보 `[{task_id, durable, candidate, head}]`
    adopted: list = field(default_factory=list)

    @property
    def summary(self) -> str:
        # [중요] 기재 실패 같은 **비치명 결손을 요약에 싣는다** — 성공 문장만 보면 사람이
        #    「다 됐다」로 읽는다(실측 2026-09-05: 전진은 됐고 레드마인만 비었다).
        tail = "".join(f" · {n}" for n in self.notes if n.startswith("[중요]"))
        if self.error:
            return f"[중요] {self.error}"
        b = ("[완료] 빌드 통과" if self.build_passed
             else "[중요] 빌드 실패" if self.build_passed is False
             else "[주의] 빌드 미확인")
        s = (f"조각 {len(self.merged)}개 머지 · {b} · "
             f"{self.target_branch} {self.before[:8]}→{self.head[:8]}")
        return (s + (" · **push 됨(전진)**" if self.pushed else " · push 안 함(승인 대기)")
                + self.infra_undecided_tail + self.revalidation_tail + tail)

    @property
    def adoptable(self) -> list:
        """`#840` — 채택할 수 있는 조각: 로컬 생성 표지 `yes` · 후보 `present` · 아직 채택 안 함."""
        done = {d.get("task_id") for d in self.adopted or []}
        return [r["task_id"] for r in self.revalidation or []
                if r.get("needs_revalidation") == "yes" and r.get("candidate") == "present"
                and r.get("task_id") not in done]

    @property
    def revalidation_tail(self) -> str:
        """요약 꼬리 — 사실만(자동 경로로 요청자 세션에 닿는다). 해당이 없으면 ""."""
        rows = self.revalidation or []
        marked = [r for r in rows if r.get("needs_revalidation") == "yes"]
        present = [r for r in rows if r.get("candidate") == "present"]
        unk_cand = [r for r in rows if r.get("candidate") == "unknown"]
        if not (marked or present or unk_cand or self.adopted):
            return ""
        s = f" · [주의] 로컬 생성 {len(marked)}건 · 클라우드 후보 {len(present)}건"
        if unk_cand:
            s += f" · 후보 조회 불가(모름) {len(unk_cand)}건"
        unk_mark = sum(1 for r in rows if r.get("needs_revalidation") == "unknown")
        if unk_mark:
            s += f" · 표지 모름 {unk_mark}건"
        if self.adopted:
            s += " · 채택: " + ", ".join(f"{d['task_id']}←{d['candidate']}" for d in self.adopted)
        if self.adoptable:
            s += f" — adopt={self.adoptable!r} 로 채택 가능(기본은 원래 조각 브랜치)"
        return s + " (#840)"

    @property
    def infra_undecided(self) -> list:
        """`#821` — 건너뛴 조각 중 마스터 검증 인프라가 판정을 못 낸 것(머지하지 않았다)."""
        return [s for s in self.skipped or [] if s.get("infra_undecided")]

    @property
    def infra_undecided_tail(self) -> str:
        """요약 한 줄에 붙는 `#821` 꼬리 — 사실만. 상세 절은 `infra_undecided_lines`."""
        iu = self.infra_undecided
        if not iu:
            return ""
        items = "; ".join(
            f"{s.get('task_id') or '?'} (사유: {s.get('fail_reason') or '기록 없음'} · "
            f"스풀 `{infra_spool_rel(self.work_id, str(s.get('task_id') or '?'))}`)"
            for s in iu[:8])
        more = f"; … 외 {len(iu) - 8}건" if len(iu) > 8 else ""
        return (f" · [주의] 인프라 판단 불가 {len(iu)}건 머지하지 않음"
                f"(마스터 검증 인프라 오동작 · #821): {items}{more}")

    @property
    def question(self) -> str:
        """[중요] 사람에게 물을 문장. 정본이 요구하는 그 물음이다."""
        if self.build_passed is False:
            return ("빌드가 깨졌다 — **버그인가, 구조를 고쳐야 하는가?** "
                    "버그면 이 트리에서 고쳐 커밋하고, 구조 문제면 전진을 보류하고 "
                    "`.h`/`.cpp` 에 지시 주석을 남겨 다음 라운드를 등재한다."
                    + self._adopt_question)
        if self.build_passed is None:
            return ("빌드를 **재지 못했다** — 확인 못 한 것은 통과가 아니다. "
                    "빌드를 돌린 뒤에 전진을 판단한다." + self._adopt_question)
        return ("빌드는 통과했다 — **코드에 버그가 없는가, 구조를 고쳐야 하지 않는가?** "
                "이상 없으면 승인해 전진시키고, 고칠 것이 있으면 위와 같이 다음 라운드로 넘긴다."
                + self._adopt_question)

    @property
    def _adopt_question(self) -> str:
        """`#840` — 채택할 수 있는 후보가 있으면 그 사실과 기본값을 물음에 붙인다."""
        if not self.adoptable:
            return ""
        return (f" 로컬 LLM 생성 조각 {self.adoptable} 에 클라우드 재검증 후보가 있다 — "
                "조각마다 원래 브랜치(기본)와 후보(`adopt=[...]`) 중 무엇을 머지할지도 사람이 정한다.")


def prune_merged_subbranches(repo: Path, *, work_id: str, round_no: int, target: str,
                             merged, remote: str = DEFAULT_REMOTE,
                             logf=C._noop_log) -> tuple:
    """`#787` ② — ⑺ 전진이 머지한 **이번 라운드** 서브 브랜치를 지운다. `(deleted, kept)`.

    [중요] 지우는 조건은 셋 다다: ① 이번 전진이 실제로 머지한 것(`merged`) ② 이름이
    `task/<W>/r<라운드>/<조각>` ③ 그 팁이 **방금 전진한** `<remote>/task/<W>/base` 에서 도달 가능.
    셋째가 pre-push 훅 예외 ⓐ 와 같은 판정이다 — 훅이 한 번 더 잰다. 작업 브랜치가
    `task/<W>/base` 가 아니면(옛 `target_branch`) 훅 예외 밖이므로 건드리지 않는다.
    [중요] 삭제는 `--force-with-lease=<ref>:<팁>` — 기록한 그 팁만 지운다.
    [주의] 실패해도 전진을 되돌리지 않는다 — 사유를 돌려주고 사람이 본다.
    """
    deleted, kept = [], []
    try:
        expect_base = _base_branch(work_id)
    except BranchNameError:
        expect_base = ""
    if not expect_base or target != expect_base:
        why = f"작업 브랜치가 `{expect_base or 'task/<W>/base'}` 가 아니다(`{target}`) — 훅 예외 밖, 보존"
        return [], [(m, why) for m in (merged or [])]
    prefix = f"{DURABLE_PREFIX}/{work_id}/r{int(round_no)}/"
    tracking = f"refs/remotes/{remote}/{target}"
    # 방금 push 한 팁으로 추적 ref 를 맞춘다 — 훅도 이 ref 로 판정한다
    rc, out = _git_rc(repo, "fetch", "--no-tags", remote, f"+refs/heads/{target}:{tracking}")
    if rc != 0:
        why = f"{tracking} 갱신 실패 — 도달 여부를 못 잰다, 보존: {out[:160]}"
        return [], [(m, why) for m in (merged or [])]
    for ref in merged or []:
        leaf = ref[len(prefix):] if ref.startswith(prefix) else ""
        if not leaf or "/" in leaf:
            kept.append((ref, f"이번 라운드(r{int(round_no)}) 서브 브랜치 이름이 아니다 — 보존"))
            continue
        rc, ls = _git_rc(repo, "ls-remote", "--heads", remote, f"refs/heads/{ref}")
        parts = ls.split() if rc == 0 else []
        if len(parts) != 2:
            kept.append((ref, "원격에 없다(이미 정리됨) 또는 조회 실패"))
            continue
        tip = parts[0]
        rc, _ = _git_rc(repo, "merge-base", "--is-ancestor", tip, tracking)
        if rc != 0:
            kept.append((ref, f"{tracking} 에서 도달 불가 — 보존 (팁 {tip})"))
            continue
        rc, out = git_branches.delete_branch(lambda *args: _git_rc(repo, *args), remote, ref, tip)
        if rc == 0:
            deleted.append((ref, tip))
            logf("advance", f"서브 브랜치 삭제 {ref} @ {tip} (전진분에 포함 · #787)")
        else:
            kept.append((ref, f"삭제 거부 — {out.strip()[:160]}"))
            logf("advance", f"[주의] 서브 브랜치 삭제 실패 {ref} — {out.strip()[:120]}")
    return deleted, kept


def advance_work(repo: Path, *, work_id: str, work: dict, tasks, build_fn=None,
                 confirm: bool = False, remote: str = DEFAULT_REMOTE,
                 keep_tree: bool = False, api=None, decision_note: str = "",
                 logf=C._noop_log, rework: bool = False, adopt=None, tree=None) -> Advance:
    """서브 브랜치를 **작업 브랜치에** 모아 세우고, 승인되면 그 브랜치를 전진시킨다.

    [중요] **`confirm=False` 가 기본이다** (fail-closed · `finalize_work` 와 같은 규약).
    그때는 머지·빌드만 하고 **push 하지 않으며**, 트리를 남기고 실행할 명령을 돌려준다 —
    사람이 `question` 에 답한 뒤에야 전진한다.

    [중요] **사람의 워킹트리를 건드리지 않는다** — `<정본 옆>/ax-advance-<work_id>` 에서 돈다.
    `tree` 를 주면 그 폴더를 쓴다 — 1분 타이머와 겹치는 티켓 확인·머지가 쓴다 (`#1447`).
    `main` 은 **만지지 않는다**: 그것은 작업 전체가 끝난 뒤 `finalize_work` 의 몫이다.

    `#840` — 이번 라운드 조각마다 로컬 생성 표지와 클라우드 재검증 후보를 `a.revalidation` 에
    싣는다(confirm 과 무관). `adopt=[task_id, …]` 는 **사람이 조각별로 고른** 채택이다 — 그
    조각은 원래 서브 브랜치 대신 후보 브랜치를 머지한다. 기본(`None`)은 원래 조각이다.
    [중요] 채택 대상이 이번 라운드 verified 조각이 아니거나, 표지가 `yes` 가 아니거나, 후보가
    `present` 가 아니면(조회 실패 포함) **거절**한다 — 머지·push 없이, 원래 조각으로 접지 않는다.
    """
    a = Advance(work_id=work_id, rework=rework)
    if isinstance(adopt, str):
        adopt = [adopt]
    adopt_ids = [str(x) for x in (adopt or []) if str(x or "").strip()]
    if adopt_ids and rework:
        a.error = "재작업 통합에는 클라우드 후보 채택을 섞지 않는다 (#840)"
        return a
    if rework:
        # [중요] `workmodel` 은 요청자(`.33`)에 배달되지 않는다 — 재작업 통합은 마스터 followup
        #    에서 돈다. 배달 폐포(`test_client_bundle`)가 이 임포트를 가드로 요구한다. 없으면
        #    git 을 만지기 전에 사유를 싣고 멈춘다(조용히 일반 전진으로 접지 않는다).
        try:
            from .workmodel import Work
        except ImportError:
            a.error = ("재작업 통합은 이 기계에서 지원하지 않는다 — workmodel 미배달"
                       "(마스터 followup 에서 돈다)")
            return a
        if ((work or {}).get("merge_status") != "rejected"
                or not Work.from_record(work, tasks).execution_summary()["rework_required"]):
            a.error = "재작업 통합 대상이 아니다 — 골조 실패와 라운드 종결을 확인한다"
            return a
    # 🔴 [중요] **이번 라운드 조각만 머지한다** (사용자 2026-09-04: *"이미 전진했는데 그냥 다
    #    머지하는게 말이 안되는거니까"*). 지난 라운드 조각은 그때 전진에서 이미 작업 브랜치로
    #    들어갔다 — 목록에 끼면 `.33` 이 「이번에 만든 것」을 못 가려낸다.
    #    [주의] 라운드 스탬프가 없는 옛 레코드는 **거르지 않는다** — 스탬프 없음을 0으로 읽어
    #    통째로 빼면 머지할 것이 사라진다.
    cur_round = int((work or {}).get("round", 1) or 1)
    stamped = [t for t in (tasks or []) if int(t.get("round") or 0) > 0]
    if stamped:
        tasks = [t for t in (tasks or []) if int(t.get("round") or 0) in (0, cur_round)]
        logf("advance", f"라운드 {cur_round} 조각 {len(tasks)}건만 머지한다 "
                        f"(지난 라운드분은 이미 작업 브랜치에 있다)")
    target = work_base_branch(work_id, work)
    if not target:
        a.error = ("작업 브랜치를 정할 수 없다 — work_id 도 target_branch 도 쓸 수 없다 "
                   "(`#319`: 이름은 `task/<work_id>/base`)")
        return a
    a.target_branch = target
    if rework and target == BASE_BRANCH:
        a.error = "재작업 결과는 분산 작업 브랜치에만 통합한다 — main 대상은 거절한다"
        return a

    tree = Path(tree) if tree else advance_tree_path(repo, work_id)
    a.tree = str(tree)
    try:
        # ── ① 기준은 **작업 브랜치**다 (`review_work` 는 여기가 main 이다 — 다른 단계다) ──
        rc, out = _git_rc(repo, "fetch", remote, target)
        if rc != 0:
            a.error = f"{remote}/{target} fetch 실패: {out[:200]}"
            return a
        rc, before = _git_rc(repo, "rev-parse", f"{remote}/{target}")
        if rc != 0:
            a.error = f"{remote}/{target} tip 을 못 읽었다: {before[:200]}"
            return a
        a.before = before.strip()

        # ── ①-b `#840` 로컬 생성 표지·클라우드 후보 — 채택 검증은 **머지 전에** 끝낸다 ─────
        a.revalidation = revalidation_report(repo, work_id=work_id, tasks=tasks, remote=remote,
                                             logf=logf)
        adopt_plan: dict = {}
        if adopt_ids:
            rows = {r["task_id"]: r for r in a.revalidation}
            verified_ids = {t.get("task_id") for t in split_push_tasks(tasks)[0]}
            bad = []
            for tid in adopt_ids:
                r = rows.get(tid)
                if r is None:
                    bad.append(f"{tid}: 이번 라운드(r{cur_round}) 조각이 아니다")
                elif tid not in verified_ids:
                    bad.append(f"{tid}: verified 조각이 아니다(상태 {r.get('status')}) — 머지 대상 밖")
                elif r["needs_revalidation"] != "yes":
                    bad.append(f"{tid}: 로컬 생성 표지가 `{r['needs_revalidation']}` 이다 — "
                               "표지(needs_revalidation)가 확인된 조각만 채택한다")
                elif r["candidate"] != "present":
                    bad.append(f"{tid}: 후보 `{r['candidate_branch']}` 가 `{r['candidate']}` 이다"
                               + (f" ({r['candidate_reason']})" if r.get("candidate_reason") else ""))
                else:
                    adopt_plan[tid] = {"branch": r["candidate_branch"], "head": r["candidate_head"]}
            if bad:
                a.error = ("후보 채택 거절 — 머지·push 하지 않았다, 원래 조각으로 접지 않는다 (#840): "
                           + "; ".join(bad))
                logf("advance", f"[중요] {a.error}")
                return a
            logf("advance", "채택 요청 확인 — " + ", ".join(
                f"{t}←{p['branch']}@{p['head'][:12]}" for t, p in adopt_plan.items()))

        reuse_tree = rework and tree.exists()
        if reuse_tree:
            rc, ancestor = _git_rc(tree, "merge-base", a.before, "HEAD")
            if rc != 0 or ancestor.strip() != a.before:
                a.error = "남겨 둔 재작업 통합 트리의 기준이 원격 작업 브랜치와 다르다 — 보존하고 중단한다"
                return a
            rc, dirty = _git_rc(tree, "status", "--porcelain")
            if rc != 0 or dirty.strip():
                a.error = "재작업 통합 트리에 미커밋 변경이 있다 — 수정 골조를 검토·커밋한 뒤 전진한다"
                return a
        elif tree.exists():
            _git_rc(repo, "worktree", "remove", "--force", str(tree))
        if not reuse_tree:
            rc, out = _git_rc(repo, "worktree", "add", "--detach", "--force",
                              str(tree), f"{remote}/{target}")
            if rc != 0:
                a.error = f"전진 worktree 생성 실패: {out[:200]}"
                return a
        logf("advance", f"worktree {tree.name} = {remote}/{target} @ {a.before[:8]} "
                        f"(사람 트리 미접촉 · main 미접촉)")

        # ── ② 서브 브랜치 전부 머지 — [중요] 충돌이면 **통째 중단** ──────────────────
        integ = integrate_durables(tree, work_id=work_id, target_branch=target, tasks=tasks,
                                   merge_label=f"[ADVANCE] {work_id}", remote=remote, logf=logf,
                                   rework=rework, adopt=adopt_plan)
        a.merged, a.ax_only, a.skipped = integ.merged, integ.ax_only, integ.skipped
        a.adopted = integ.adopted
        for d in a.adopted:
            for r in a.revalidation:
                if r["task_id"] == d["task_id"]:
                    r["adopted"] = True
        a.rework_evidence, a.missing_results = integ.rework_evidence, integ.missing_results
        a.conflicts = integ.conflict
        if not integ.ok:
            a.error = integ.error
            return a
        rc, head = _git_rc(tree, "rev-parse", "HEAD")
        a.head = head.strip() if rc == 0 else ""
        if a.head and a.head == a.before and not rework:
            # [주의] 머지했는데 tip 이 안 움직였다 = 전진할 것이 없다. 성공으로 접지 않는다
            a.error = "머지 뒤에도 tip 이 그대로다 — 전진할 것이 없다 (조각이 이미 반영됐나)"
            return a

        # ── ③ 통합 빌드 — [중요] **한 번**. 조각별로 나눠 보지 않는다 ────────────────
        if build_fn is None:
            a.build_note = ("[주의] 빌드를 돌리지 않았다 (`build_fn` 미주입) — "
                            "**확인 못 한 것은 통과가 아니다**")
            logf("advance", a.build_note)
        else:
            try:
                res = build_fn(tree)
                a.build_passed, a.build_note = build_verdict(res)
            except Exception as e:                           # noqa: BLE001
                a.build_note = f"빌드 호출이 실패했다 — {type(e).__name__}: {e}"
                logf("advance", f"[중요] {a.build_note}")
            logf("advance", f"빌드 {a.build_passed} — {a.build_note[:160]}")

        # ── ④ 전진 — [중요] **승인 없이는 push 하지 않는다** ─────────────────────────
        a.commands = [f"git -C {tree} log --oneline {a.before[:8]}..HEAD",
                      f"git -C {tree} push {remote} HEAD:refs/heads/{target}"]
        if not confirm:
            a.ok = True                  # 머지·빌드까지는 됐다. 전진만 안 한 것이다
            logf("advance", "confirm=False — 전진하지 않았다 (사람의 답이 트리거다)")
            return a
        if a.build_passed is not True:
            a.error = ("빌드가 통과하지 않았다 — 전진하지 않는다. "
                       "[중요] 확인 못 한 것도 통과가 아니다")
            return a
        rc, out = _git_rc(tree, "push", remote, f"HEAD:refs/heads/{target}")
        if rc != 0:
            a.error = (f"push 거부됨 — {out.strip()[:200]}. 커밋은 트리에 남아 있다 "
                       f"(잃지 않았다). **force 하지 않는다** — 사람이 판단한다")
            return a
        a.pushed, a.ok = True, True
        if rework:
            try:
                marked = (api or _default_api)("PATCH", f"/api/v1/works/{work_id}",
                    {"review_decision": {"result": "rework_advanced", "round": cur_round,
                                         "head": a.head, "before": a.before,
                                         "target_branch": target, "notes": decision_note}})
                if not isinstance(marked, dict) or marked.get("ok") is not True:
                    raise ReviewError(f"큐가 전진 증거 저장 성공을 확인하지 않았다: {marked}")
            except Exception as e:
                a.ok = False
                a.error = f"재작업 기준은 push됐으나 전진 증거 기록이 실패했다 — {e}"
                return a
        logf("advance", f"[완료] {target} 전진 — {a.before[:8]} → {a.head[:8]}")

        # `#787` ② — 전진분에 들어간 이번 라운드 서브 브랜치를 지운다(실패는 전진을 안 되돌린다)
        # `#1422` — 티켓 작업은 지우지 않는다. 메인 브랜치에 적용한 뒤 한 번에 정리한다(`branch_clean`)
        if not (work or {}).get("tickets"):
            a.deleted_subbranches, a.subbranch_kept = prune_merged_subbranches(
                repo, work_id=work_id, round_no=cur_round, target=target, merged=a.merged,
                remote=remote, logf=logf)
        # `#840` — 채택된 조각의 원래 서브 브랜치는 전진분에서 도달 불가다. 지우지 않고 사유를 남긴다.
        for d in a.adopted:
            why = (f"클라우드 후보 {d['candidate']} 를 채택해 머지하지 않은 원래 조각 브랜치 — "
                   f"작업 브랜치에서 도달 불가라 보존 (#840)")
            a.subbranch_kept.append((d["durable"], why))
            logf("advance", f"원래 조각 브랜치 보존 {d['durable']} — {why}")
        if a.deleted_subbranches:
            a.notes.append(f"서브 브랜치 {len(a.deleted_subbranches)}건 삭제: "
                           + ", ".join(f"{r}@{t[:12]}" for r, t in a.deleted_subbranches))
        if a.subbranch_kept:
            a.notes.append(f"[주의] 서브 브랜치 {len(a.subbranch_kept)}건 보존: "
                           + "; ".join(f"{r} — {w}" for r, w in a.subbranch_kept[:4]))

        # 🔴 **전진과 그 자리의 결정을 레드마인에 남긴다** (사용자 2026-09-04:
        #    *"추가 개선 요청했을때 레드마인에 내용이 기입되어야 할 꺼같은데 … 타이밍이
        #    안맞고"*). 이슈는 **등재 때** 이미 만들어져 있고, 여기서 노트를 붙인다.
        #
        # [중요] `decision_note` 는 **사람의 답**이다 — 「버그냐 구조냐」·「추가 개선인가
        #    마감인가」를 묻고 받은 내용을 호출자(`ax-advance`)가 그대로 실어 준다.
        #    비어 있으면 전진 사실만 적는다. **추측해서 채우지 않는다.**
        # [주의] 기재 실패가 전진을 되돌리지 않는다 — push 는 이미 끝났다. 사유만 남긴다.
        issue_id = (work or {}).get("redmine_issue_id")
        if issue_id:
            note = "\n".join([
                f"라운드 {cur_round} 전진 — `{target}` {a.before[:8]} → {a.head[:8]}",
                "",
                f"- 머지한 서브 브랜치: {len(a.merged)}건"
                + (f" ({', '.join(a.merged[:8])})" if a.merged else ""),
                f"- 통합 빌드: {a.build_note or '(미기록)'}",
            ] + ((["", "## 지운 서브 브랜치 (#787 — 팁 해시로 복원)"]
                  + [f"- {r} @ {t}" for r, t in a.deleted_subbranches])
                 if a.deleted_subbranches else []
            ) + ((["", "## 지우지 않은 서브 브랜치"]
                  + [f"- {r}: {w}" for r, w in a.subbranch_kept])
                 if a.subbranch_kept else []
            ) + (([""] + infra_undecided_lines(work_id, a.skipped))
                 if a.infra_undecided else []
            ) + ((["", "## 클라우드 재검증 후보 채택 (#840 — 사람의 조각별 선택)"]
                  + [f"- {d['task_id']}: 원래 `{d['durable']}` 대신 `{d['candidate']}` @ {d['head']}"
                     for d in a.adopted])
                 if a.adopted else []
            ) + (["", f"- 로컬 생성 조각 중 채택하지 않은 후보: {', '.join(a.adoptable)} "
                  "(원래 조각 브랜치를 머지했다 · 후보 브랜치는 그대로 둔다)"]
                 if a.adoptable else []
            ) + (["", "## 이 자리에서 사람이 정한 것", "", decision_note]
                 if decision_note else
                 ["", "[주의] 사람의 판단이 기록되지 않았다 — "
                  "「버그냐 구조냐 · 추가 개선인가 마감인가」를 묻고 그 답을 실어야 한다"]))
            try:
                (api or _default_api)("POST", "/api/v1/redmine/note",
                                      {"issue_id": int(issue_id), "notes": note,
                                       "work_id": work_id})
                a.notes.append(f"레드마인 #{issue_id} 에 전진 기록")
            except Exception as e:                           # noqa: BLE001
                # [중요] **결과에도 싣는다** — 로그로만 남기면 아무도 안 본다. 실측
                #    2026-09-05: 호출자가 `api=` 를 안 넘겨 기재가 조용히 실패했고, 전진은
                #    성공으로 보여서 라운드 기록이 통째로 비었다(사람은 다음 라운드에서야 안다).
                why = (f"[중요] 레드마인 #{issue_id} 기재 실패 — {type(e).__name__}: {e}"
                       + ("  · `api=queue_api()` 를 넘겼는지 확인하라"
                          if api is None else ""))
                a.notes.append(why)
                logf("advance", why)
        else:
            why = "[중요] 이 work 에 레드마인 이슈 id 가 없다 — 전진을 기록하지 못했다"
            a.notes.append(why)
            logf("advance", why)
    finally:
        # [중요] push 했으면 트리를 지운다. **안 했으면 남긴다** — 사람이 그 안에서 보고 고친다
        if a.pushed and not keep_tree and tree.exists():
            _git_rc(repo, "worktree", "remove", "--force", str(tree))
            _git_rc(repo, "worktree", "prune")
    return a
