"""추론 파견 — 워커는 읽고 추론하고 **텍스트로 답한다** (중 1.3 · §4.5 · §8.4).

## 🔴 [중요] 이것은 정본이 아니다 — 정본 ⑸ 는 **워커가 커밋한다**

    이 파일       워커는 추론만 → 응답을 스풀에 → 통합이 적용·커밋      ← 지금 도는 것
    정본 ⑸        워커가 **자기 서브 브랜치에 커밋**하고 다음 작업을 요청  ← `wcommit.py`

사용자 확정 2026-09-02. 종전 라벨 *"사용자 확정 2026-08-11"* 은 **틀렸다**(`settled-decisions.md`
가 mislabeled 로 닫아 뒀다 — `"그래 해"` 를 확정으로 적은 것이다). `runner.py`·`ax-work` 는
**정본 방향의 재료**이므로 지우지 않는다. 워커에는 스킬이 둘 배달돼 있고 **파견 지시가 이름으로
고른다.**

## [중요] 응답은 stdout 이 아니라 **파일로** 받는다

두 번 값을 치른 함정의 반대쪽이다. 마스터→워커는 이미 *"지시는 ASCII, 내용은 파일로"* 인데
(cp949 로 글자가 깨지고 18KB stdin 이 안 닫혀 멈췄다), **워커→마스터도 같은 이유로 같다:**

- `.2` 의 콘솔은 **CP949** 다 — 실측 2026-08-11 에 층3 이 UBT 의 한국어 출력에서 디코딩부터
  죽었다. 응답에 한국어 주석이 섞이면 stdout 은 같은 자리에서 깨진다
- `scp` 는 바이트를 그대로 옮기고 인코딩·줄바꿈을 건드리지 않는다. `_remote_read` 는
  **결과물의 존재**로 성공을 판정하므로 *"모르는 것을 없음으로 접는"* 실패가 없다

즉 stdout 은 **판정 마커와 사람이 읽을 산문**만 나르고, 코드 본문은 파일로 온다.

## [중요] 파견은 큐에 제출하지 않는다 — 태스크는 `claimed` 로 남는다

추론이 끝난 것은 **태스크가 끝난 것이 아니다.** `submit(branch, head_commit)` 은 커밋이
있어야 부를 수 있고, 그 커밋은 **통합자가 빌드를 통과시킨 뒤에** 생긴다(소 1.4.3).

[주의] **그래서 지금은 리스가 붙잡힌 채 끝난다.** 중 1.4 가 없는 동안 리스(1200초)는 만료되고
태스크는 재확보된다 — 숨기지 않고 `Handoff.summary` 가 그렇게 말한다. [중요] **다만 같은 추론을
두 번 사지는 않는다**: 스풀에 **같은 기준 커밋의** 응답이 이미 있으면 파견하지 않고 재사용한다
(소 1.3.3). 스풀이 곧 *"어디까지 진행됐나"* 의 답이다.

## [중요] 병렬을 기본값으로 두지 않는다 (실측 2026-08-09)

🔴 **병렬이 기본값이다** (사용자 확정 2026-09-03) — 정본 ⑸ 의 *"워커들은 각각 … 다음 작업을
요청"* 이 그것이고, **클래스 단위로 쪼개는 목적이 병렬**이다.

[주의] 실측 2026-08-09 은 여전히 유효한 **사실**이다 — 워커 2대는 12% 빠른데 90% 비쌌고
(캐시 생성이 워커별 고정비), 묶는 것은 확실히 이득이었다(4파일 묶음 파일당 3.2배 쌈).
**그러나 그 비용을 감수할지는 사용자가 정한다** — 내가 기본값으로 정할 자리가 아니었다.
"""
from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from ..client import bundle
from . import runner
from . import ticket_run
from . import worker_reservation as _WR
from .skeleton import SkeletonError, parse_files

RESPONSE_NAME = "response.txt"
SPOOL_SUFFIX = ".json"

# [중요] ASCII 만. 한글을 명령줄에 실으면 워커 콘솔에서 깨진다(`runner` 의 § 참조).
#    스킬 이름을 **명시**한다 — 워커에는 `ax-work`(구 토폴로지)도 배달돼 있다.
# 🔴 [중요] **지시서는 파일이 아니라 골조 주석이다** (사용자 확정 · 매니페스트 철거 2026-09-02).
#    체크아웃에 이미 있는 **헤더의 `[DOC]`·`[PSEUDO]` 블록**이 지시서다 — 골조가 전체 구조를
#    알 때 써 넣은 것이고, git 이 관리하는 파일이라 늙지 않는다. 별도 문서·그 배달 배선은 없다.
# [중요] 대상 파일은 **명령줄에 명시**한다 — 워커가 산문에서 우연히 읽지 않게(실측 2026-08-09).
#    판정(`judge(want=...)`)과 지시가 **같은 목록**에서 나와야 어긋나지 않으므로, 둘 다
#    `dispatch_task` 가 큐 레코드에서 만든 하나의 리스트를 쓴다.
INFER_INSTRUCTION = (
    "Follow the ax-infer skill (INFERENCE ONLY, not ax-work). "
    "Implement EXACTLY these files and nothing else: {files}. "
    "Your instructions are the [DOC] comment blocks already present in those files and in "
    "their headers in this checkout - read them first; they state what each function must do, "
    "why, and how this piece connects to the other pieces of this work. "
    "Fill in every [PSEUDO] marker and DELETE that marker line; keep [DOC]/[STATE]/[BIND]/"
    "[REPLICATED] comments verbatim. Do NOT add a completion marker of your own. "
    "Do NOT change any declaration in the headers - they are a frozen contract. "
    "Judge from the source files in this checkout, not from memory. "
    "Do NOT edit source files, do NOT commit, do NOT push, do NOT create branches. "
    "Write the complete new content of every target file to ./{work}/{task}/{resp} as UTF-8, "
    "one block per file, each starting with a line: === FILE: <path> === . "
    "That file must contain ONLY those blocks: do NOT write RESPONSE: or RESULT: into it. "
    "Then PRINT to stdout, as the last two non-empty lines you print and nothing after them: "
    "RESPONSE: <number of files> / RESULT: DONE "
    "(print RESULT: BLOCKED instead if you could not finish, and say why above it)."
)

_RESPONSE_MARK = re.compile(r"^RESPONSE:\s*(\d+)\s*$")
# [중요] 응답 **파일 끝**에 붙은 마커 — 실전 첫 구동에서 나왔다(2026-08-12). 아래 § 참조.
_TRAILING_MARK = re.compile(r"^(RESPONSE:\s*\d+|RESULT:\s*(DONE|BLOCKED).*)$")


class DispatchError(RuntimeError):
    """파견 자체가 불가능하다 — [중요] 태스크를 집은 채로 죽지 않게 호출자가 반납한다."""


@dataclass
class Response:
    """워커 한 번의 **추론 결과**. [중요] 모르는 값을 성공으로 접지 않는다."""

    task_id: str = ""
    worker: str = ""
    status: str = runner.BLOCKED
    files: dict = field(default_factory=dict)      # {경로: 완성 본문}
    want: list = field(default_factory=list)
    notes: list = field(default_factory=list)      # [중요] 로 시작하는 것은 치명적이다
    reason: str = ""
    tail: str = ""                                 # stdout 꼬리 — 사람이 읽는다
    usage: dict = field(default_factory=dict)
    base_commit: str = ""                          # [중요] 이 응답이 어느 소스를 근거로 하나
    reused: bool = False                           # 스풀에서 되살렸나 (소 1.3.3)
    # 🔴 정본 ⑷ — 이 조각의 **서브 브랜치**(작업 브랜치에서 갈라진 것). 마스터가 배정하고
    #    워커는 받은 이름을 쓴다(원전 `cluster_coordinator.py:11`). ⑸ 에서 워커가 여기에
    #    커밋한다. [주의] 못 만들었으면 사유가 `subbranch_error` 에 남는다 — 빈 문자열을
    #    「없어도 된다」로 읽지 않기 위해 둘을 나눈다.
    subbranch: str = ""
    subbranch_error: str = ""
    # [중요] claim 때 받은 리스 epoch. **통합자가 제출할 때 필요하다**(소 1.4.3) — 없으면 큐의
    #    fencing 이 꺼져 좀비 제출을 못 막는다. 파견과 제출이 다른 프로세스라 스풀에 실어 둔다.
    epoch: object = None
    released: bool = False                         # 큐가 대기로 돌렸다 — 다른 워커가 집는다 (`#1435`)

    @property
    def missing(self) -> list:
        return [w for w in self.want if w not in self.files]

    @property
    def fatal(self) -> list:
        """[중요] 로 표시된 메모. `parse_files` 가 이미 그 규약으로 쓴다."""
        return [n for n in self.notes if n.startswith("[중요]")]

    @property
    def ok(self) -> bool:
        """[중요] **fail-closed.** 마커·파일·본문 셋이 다 맞아야 통합자에게 넘긴다."""
        return (self.status == runner.DONE and bool(self.files)
                and not self.missing and not self.fatal)

    @property
    def cost_usd(self) -> float:
        return float(self.usage.get("total_cost_usd") or 0.0)

    @property
    def summary(self) -> str:
        if self.ok:
            n = len(self.files)
            b = sum(len(v) for v in self.files.values())
            s = f"[완료] 파일 {n} · {b:,}자"
            if self.reused:
                s += " ·  스풀 재사용(파견 안 함)"
            elif self.cost_usd:
                s += f" · ${self.cost_usd:.4f}"
            return s
        bits = [f"[중요] {self.status}"]
        if self.reason:
            bits.append(self.reason)
        if self.missing:
            bits.append(f"빠진 파일 {len(self.missing)}: {', '.join(self.missing[:3])}")
        bits += self.fatal[:3]
        return " — ".join(bits)


from . import mode as _MODE


def infer_command(facts, task_id: str, files=(), *, mode: str = "claude") -> str:
    """워커에서 실제로 도는 한 줄. [중요] 경로는 레지스트리에서 온 값(`facts.path`)이다.

    [중요] `files` 는 **판정에 쓰는 그 목록**이다 — 지시와 판정이 갈라지지 않게 하나만 돈다.
    비면 지시문에 `(none given)` 이 박혀 워커가 스스로 고르려 들므로 호출부가 막는다.
    """
    shown = ", ".join(str(f) for f in (files or [])) or "(none given)"
    instr = INFER_INSTRUCTION.format(work=bundle.WORK_REL, task=task_id, resp=RESPONSE_NAME,
                                     files=shown)
    # [중요] 명령 조립은 `runner.agent_command` 한 자리다 (`#385`) — 두 군데에 같은 문자열을
    #    두면 갈래를 넣을 때 한쪽만 바뀐다.
    return runner.agent_command(facts, facts.path, instr, mode=mode)


def response_path(facts, task_id: str) -> str:
    """워커 안의 응답 파일 절대경로."""
    rel = f"{bundle.WORK_REL}/{task_id}/{RESPONSE_NAME}"
    if facts.windows:
        return f"{facts.path}\\" + rel.replace("/", chr(92))
    return f"{facts.path}/{rel}"


def read_response(facts, task_id: str, *, reader=None) -> str:
    """응답 파일을 **scp 로** 가져온다. 없으면 빈 문자열, **못 읽으면 예외.**

    [중요] 셸 경유(`type`·`Get-Content`)를 쓰지 않는다 — `_remote_read` 의 주석에 그 사고가
    두 건 적혀 있고, 둘 다 *"조용히 빈 문자열"* 이었다.
    """
    r = reader or bundle._remote_read
    return r(facts, response_path(facts, task_id))


def strip_trailing_markers(raw: str) -> tuple:
    """응답 파일 **끝**에 붙은 판정 마커를 떼어낸다. `(본문, 뗀 줄 수)`.

    [중요] **실전 첫 구동에서 나온 결함이다** (2026-08-12). 지시문이 *"the last two non-empty lines
    of your output"* 이라 했더니 워커가 **응답 파일의** 마지막 두 줄로 읽고 `RESPONSE: 2` ·
    `RESULT: DONE` 을 파일 끝에 써 넣었다. 마커 검사가 통과했다면 `parse_files` 가 그 두 줄을
    **마지막 파일 본문에 그대로 넣었을** 것이다 — `.cpp` 끝에 `RESULT: DONE` 이 박힌다.

    지시문을 고쳤지만(`stdout` 이라고 못박고, 파일에 쓰지 말라고 했다) 여기서도 막는다 —
    **한 번 일어난 실수는 다시 일어난다.** 다만 [주의] 로 **말하고** 뗀다: 조용히 지우면 지시를
    안 지킨 사실이 사라지고, 통째로 버리면 옳게 만든 본문까지 버려 같은 추론을 다시 산다.

    [주의] **맨 끝의 연속된 마커 줄만** 본다. 파일 중간의 같은 글자는 건드리지 않는다.
    """
    lines = (raw or "").replace("\r", "").split("\n")
    n = 0
    while lines:
        last = lines[-1].strip()
        if not last:
            lines.pop()
            continue
        if _TRAILING_MARK.match(last):
            lines.pop()
            n += 1
            continue
        break
    return ("\n".join(lines) + ("\n" if lines else ""), n)


def parse_markers(stdout: str) -> tuple:
    """`(상태, 사유, 꼬리, 계측)`. [중요] **마지막 줄이 `RESULT:` 여야 한다 — 없으면 BLOCKED.**

    `runner.parse_result` 를 그대로 쓰지 않는 이유는 하나다: 그쪽은 `ATTEMPT`/`HEAD` 를
    **요구**하고, 없으면 *"제출할 근거가 없다"* 를 사유로 적는다. 추론 파견에는 브랜치도
    커밋도 **없는 것이 정상**이라 그 사유는 거짓말이 된다 — 사람이 읽는 실패 사유가 틀리면
    엉뚱한 곳을 조사한다. 대신 판정 규약(비대칭 관대함 포함)은 `runner` 의 것을 재사용한다.
    """
    body, meta = runner._unwrap(stdout)
    ne = [ln.strip() for ln in (body or "").replace("\r", "").split("\n") if ln.strip()]
    tail = "\n".join(ne[-12:])
    if not ne:
        return runner.BLOCKED, "출력이 비었다", tail, meta
    m = runner._RESULT_STRICT.match(ne[-1])
    if m:
        return m.group(1), "", tail, meta
    # [중요] 비대칭은 의도다 — 사유가 붙은 `BLOCKED — …` 는 받고 `DONE — …` 은 받지 않는다.
    loose = runner._RESULT_LOOSE.match(ne[-1])
    if loose:
        return (runner.BLOCKED,
                loose.group(1).strip(" —-·:") or "워커가 사유를 적지 않았다", tail, meta)
    return (runner.BLOCKED,
            f"마지막 줄이 RESULT: 가 아니다 — {ne[-1][:70]!r}", tail, meta)


def judge(stdout: str, raw_response: str, *, want: list) -> Response:
    """마커 + 응답 파일을 합쳐 판정한다. **fail-closed.**

    [중요] **두 근거를 다 본다.** 마커만 보면 워커가 `DONE` 이라 말하고 파일을 안 쓴 경우를
    통과시키고, 파일만 보면 반쯤 쓰이다 죽은 것을 통과시킨다.
    """
    status, reason, tail, meta = parse_markers(stdout)
    res = Response(status=status, reason=reason, tail=tail, usage=meta, want=list(want))
    if not want:
        res.status = runner.BLOCKED
        res.reason = ("대상 파일 목록이 비었다 — 큐 레코드의 대상 파일을 못 읽었다. "
                      "무엇을 받아야 하는지 모르면 무엇을 받아도 통과시킬 수 없다")
        return res
    if res.status != runner.DONE:
        return res

    if not (raw_response or "").strip():
        res.status = runner.BLOCKED
        res.reason = (res.reason + " · " if res.reason else "") + \
            f"RESULT: DONE 인데 {RESPONSE_NAME} 이 비었거나 없다 — 제출할 근거가 없다"
        return res
    clean, stripped = strip_trailing_markers(raw_response)
    try:
        files, notes = parse_files(clean, want=list(want))
    except SkeletonError as e:
        res.status = runner.BLOCKED
        res.reason = f"응답을 갈라 읽지 못했다 — {e}"
        return res
    # [중요] 파일 끝 개행을 하나로 맞춘다 (실측 2026-08-12). `parse_files` 는 블록마다 `strip()` 을
    #    하는데(펜스·마커 잔재를 떼려면 필요하다) 그러면 **끝 개행이 통째로 사라진다** — 실전
    #    첫 구동의 `.h` 가 그렇게 마지막 빈 줄을 잃었다. 적용되면 **손대는 파일마다 EOF 잡음
    #    diff** 가 생기고 리뷰와 blame 이 더러워진다.
    #    관례를 재서 골랐다: `Source/ModularStage` 의 `.h`/`.cpp` 160개 중
    #      개행 하나로 끝 **110** · 개행 없이 끝 36 · 끝에 빈 줄 14
    #    → 개행 하나가 지배적(69%)이고 git 관례이기도 하다. [주의] 나머지 50개는 EOF 가 한 줄
    #      바뀐다 — **완전 보존은 불가능**하고(strip 이 정보를 지운다), 이쪽이 잡음이 가장 적다.
    files = {k: (v.rstrip("\n") + "\n") for k, v in files.items()}
    res.files, res.notes = files, list(notes)
    if stripped:
        # [주의] 지시를 안 지킨 사실을 남긴다 — 통과시키되 말한다
        res.notes.append(f"[주의] 응답 파일 끝의 판정 마커 {stripped}줄을 뗐다 — "
                         f"마커는 stdout 에만 낸다(파일에 넣으면 본문에 섞인다)")

    # [중요] 마커가 신고한 개수와 실제가 다르면 **말해 준다** (조용히 넘기지 않는다).
    #    관대함은 안전한 판정 쪽으로만 연다 — 신고 수가 틀렸다고 BLOCKED 로 만들지는 않는다.
    for ln in reversed([x.strip() for x in (res.tail or "").split("\n") if x.strip()]):
        m = _RESPONSE_MARK.match(ln)
        if m:
            said = int(m.group(1))
            if said != len(files):
                res.notes.append(f"[주의] 워커는 {said}개라 했는데 읽힌 것은 {len(files)}개다")
            break
    # [중요] **층1 을 여기서 돌린다** (중 2.1 · 소 2.1.3). 가장 이른 자리다 — 잔재가 있는 응답이
    #    *"통과"* 로 스풀에 쌓이면 통합자가 적용 단계에서야 막고, 같은 결론에 왕복이 더 든다.
    #    [주의] 여기서는 **동결을 대조하지 않는다** — 기준 원본을 아는 것은 통합자 쪽 관심사이고
    #    (`integrate.local_baseline`), 이 함수는 파견 결과만 본다. 잔재 검사는 원본이 필요 없다.
    if res.files:
        from . import layer1 as layer1_mod
        L = layer1_mod.check(res.files)
        if not L.ok:
            res.notes += [f"[중요] {p}" for p in L.problems]

    if not res.ok:
        res.status = runner.BLOCKED
        if not res.reason:
            res.reason = "응답이 계약을 못 맞췄다"
    return res


def infer_task(facts, task_id: str, *, want, beat=None, runner_=None,
               reader=None, timeout: int = runner.DEFAULT_TIMEOUT) -> Response:
    """파견 한 건: 추론(하트비트 유지) → 응답 되읽기 → 판정.

    [중요] **배달 인자가 없다** (2026-09-02): 지시서는 base 커밋의 헤더 `[DOC]` 이고
    git 이 나른다. `want` 는 이제 **필수**다 — 큐 레코드에서 오고, 그것이 지시와 판정의
    같은 하나다(종전에는 매니페스트 본문에서 되읽었다).

    [중요] **큐를 만지지 않고, 응답을 적용하지도 않는다.** 이 함수는 *워커가 무엇을 답했는가* 만
    돌려준다 — 적용·빌드·커밋은 통합자(중 1.4)의 일이다.
    """
    files_wanted = list(want or [])
    # [중요] **fail-closed** — 대상 파일을 모르면 파견하지 않는다. 빈 목록으로 보내면 워커가
    #    스스로 할 일을 고르고, 그것이 가장 비싼 실패다.
    if not files_wanted:
        raise DispatchError(f"대상 파일이 비었다 (task={task_id}) — 지시와 판정의 근거가 "
                            f"없으므로 파견하지 않는다")
    # [중요] **아무것도 배달하지 않는다.** 지시서는 배정된 브랜치의 헤더 `[DOC]` 이고
    #    base 커밋에 이미 있다 — 나를 것이 없다 (매니페스트 배선 철거 2026-09-02).
    with runner._Beater(beat) as b:
        rc, out = (runner_ or (lambda f_, t_, to_: _default_runner(f_, t_, to_,
                                                                   files_wanted)))(
            facts, task_id, timeout)
    try:
        raw = read_response(facts, task_id, reader=reader)
    except bundle.BundleError as e:
        # [중요] "못 읽었다" 를 "없다" 로 접지 않는다 — 그게 `_remote_read` 가 배운 교훈이다
        raw = ""
        res = judge(out, "", want=files_wanted)
        res.reason = (res.reason + " · " if res.reason else "") + f"응답 파일 읽기 실패 — {e}"
        res.status = runner.BLOCKED
        res.task_id, res.worker = task_id, facts.host
        return res
    res = judge(out, raw, want=files_wanted)
    res.task_id, res.worker = task_id, facts.host
    if rc != 0 and res.status == runner.DONE:
        # [중요] 워커는 DONE 이라는데 껍데기가 실패했다 — 성공으로 접지 않는다
        res.status = runner.BLOCKED
        res.reason = f"RESULT: DONE 이지만 ssh rc={rc} 다"
    elif rc != 0:
        res.reason = (res.reason + " · " if res.reason else "") + f"ssh rc={rc}"
    if b.errors:
        res.reason = (res.reason + " · " if res.reason else "") + \
            f"하트비트 실패 {len(b.errors)}회"
    return res


def _default_runner(facts, task_id: str, timeout: int, files=(), *,
                    mode: str = "claude") -> tuple:
    # 🔴 `#832` ② — `ax-infer` 도 Windows 에 에이전트를 SSH 로 직접 보내지 않는다
    refused = runner.windows_direct_refusal(facts, task_id, mode=mode, where="infer 직접 SSH")
    if refused:
        return refused
    return bundle._ssh(facts.host, facts.user,
                       infer_command(facts, task_id, files, mode=mode), timeout=timeout)


# ── 스풀 — [중요] **돈을 낸 출력이고, 진행 상황의 유일한 사본이다** (소 1.3.2·1.3.3) ──────

def spool_dir(paths, work_id: str = ""):
    d = paths.responses / (work_id or "loose")
    return d


def spool_path(paths, task_id: str, work_id: str = ""):
    return spool_dir(paths, work_id) / f"{task_id}{SPOOL_SUFFIX}"


def spool(paths, res: Response, *, work_id: str = "", order: int = 0) -> str:
    """응답을 스풀에 **원자적으로** 쓴다. 통합자가 이걸 읽어 순서대로 적용한다.

    [중요] **실패도 쓴다.** 무엇을 시도했고 어디서 막혔는지가 사라지면 피드백을 줄 근거가 없다
    (§8.4 「실패도 커밋한다」와 같은 논지 — 다만 우리는 커밋이 아니라 스풀에 남긴다).
    """
    d = spool_dir(paths, work_id)
    d.mkdir(parents=True, exist_ok=True)
    p = spool_path(paths, res.task_id, work_id)
    rec = {
        "task_id": res.task_id, "work_id": work_id, "order": order,
        "worker": res.worker, "status": res.status, "reason": res.reason,
        "base_commit": res.base_commit, "epoch": res.epoch,
        # 🔴 정본 ⑷ — 조각의 서브 브랜치. [중요] **스풀에 실어야 통합·검수가 안다** (파견과
        #    통합은 다른 프로세스다 — `epoch` 를 여기 실은 것과 같은 이유).
        "subbranch": res.subbranch, "subbranch_error": res.subbranch_error,
        "want": res.want, "files": res.files,
        "notes": res.notes, "usage": res.usage, "tail": res.tail[-4000:],
        "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)                      # [중요] 통합자가 반쯤 쓰인 응답을 읽으면 안 된다
    return str(p)


def unspool(paths, task_id: str, work_id: str = "") -> Response | None:
    """스풀에서 되살린다. 없으면 `None`. **못 읽으면 `None` 이 아니라 예외다.**"""
    p = spool_path(paths, task_id, work_id)
    if not p.is_file():
        return None
    rec = json.loads(p.read_text(encoding="utf-8"))
    return Response(
        task_id=rec.get("task_id", ""), worker=rec.get("worker", ""),
        status=rec.get("status", runner.BLOCKED), files=dict(rec.get("files") or {}),
        want=list(rec.get("want") or []), notes=list(rec.get("notes") or []),
        reason=rec.get("reason", ""), tail=rec.get("tail", ""),
        usage=dict(rec.get("usage") or {}), base_commit=rec.get("base_commit", ""),
        epoch=rec.get("epoch"), reused=True,
        subbranch=rec.get("subbranch", ""), subbranch_error=rec.get("subbranch_error", ""))


def reusable(paths, task_id: str, *, base_commit: str, work_id: str = "") -> Response | None:
    """[중요] **같은 기준 커밋의 통과한 응답이 이미 있으면 다시 사지 않는다** (소 1.3.3).

    리스 만료·중단·재실행 뒤에 같은 태스크가 다시 집히는 것은 **정상 흐름**이다(제출은
    통합자가 하므로 그때까지 태스크는 `claimed` 로 남는다). 그때 추론을 다시 돌리면 돈만
    두 번 낸다 — 스풀이 그것을 막는 자리다.

    [주의] **기준 커밋이 다르면 재사용하지 않는다.** 트윈이 움직였으면 근거가 달라진 것이고,
    낡은 응답을 적용하면 통합자의 빌드가 남의 실패로 깨진다.
    """
    old = unspool(paths, task_id, work_id)
    if old is None or not old.ok:
        return None
    if (old.base_commit or "") != (base_commit or ""):
        return None
    return old


# ── 인계 — [중요] 순서가 계약이다 (소 1.3.2) ────────────────────────────────────────

@dataclass
class Handoff:
    """통합자에게 넘기는 것. [중요] **적용 순서대로**이고, 통과분만 들어간다.

    적용 순서는 분해(`decompose`)가 정한 의존 순서다 — A 가 B 를 `#include` 하면 B 가 먼저다.
    파견은 병렬일 수 있어도 **적용은 순차**다(§4.5).
    """

    work_id: str = ""
    items: list = field(default_factory=list)       # [(순서, Response)] — 파견 순서 그대로
    skipped: list = field(default_factory=list)     # [(task_id, 사유)] — 파견조차 안 한 것
    note: str = ""
    workers: int = 0                                # 이번에 맡길 수 있던 워커 수
    logged_out: list = field(default_factory=list)  # [(host, 사유)] — 로그인이 안 돼 뺀 워커 (`#1435`)

    def ordered(self) -> list:
        """[중요] **통과분만**, 적용 순서대로. 실패는 통합자에게 넘기지 않는다."""
        return [r for _, r in sorted(self.items, key=lambda kv: kv[0]) if r.ok]

    @property
    def failed(self) -> list:
        return [r for _, r in sorted(self.items, key=lambda kv: kv[0]) if not r.ok]

    @property
    def cost_usd(self) -> float:
        return sum(r.cost_usd for _, r in self.items)

    def summary(self) -> str:
        ok = self.ordered()
        out = [f"추론 파견 — 통과 {len(ok)} / 파견 {len(self.items)}"
               + (f" · 건너뜀 {len(self.skipped)}" if self.skipped else "")
               + (f" · ${self.cost_usd:.4f}" if self.cost_usd else "")]
        for i, r in sorted(self.items, key=lambda kv: kv[0]):
            out.append(f"  [{i}] {r.task_id} → {r.worker or '-'}: {r.summary}")
        for tid, why in self.skipped:
            out.append(f"  [–] {tid}: [중요] 파견하지 않았다 — {why}")
        if ok:
            out.append("")
            out.append("적용 순서 (통합자가 이 순서로 순차 적용한다):")
            for n, r in enumerate(ok, 1):
                out.append(f"  {n}. {r.task_id} — " + ", ".join(sorted(r.files)))
        # [주의] 없는 것을 있는 척하지 않는다 — 중 1.4 가 아직 없다는 사실이 결과에 실린다
        out.append("")
        out.append("[주의] **적용은 아직 아무도 하지 않는다** — 통합자(중 1.4)가 비어 있다. "
                   "응답은 스풀에 남았고, 태스크는 `claimed` 로 남아 리스(1200초) 만료 뒤 "
                   "재확보된다. [중요] 그때도 같은 추론을 다시 사지는 않는다(스풀 재사용).")
        if self.note:
            out.append(self.note)
        return "\n".join(out)


# ── 다건 파견 (소 1.3.1) ────────────────────────────────────────────────────────

def _free_workers(facts, *, clean=None) -> tuple:
    """파견 가능한 워커 **전부**. `(고른 것들, [(host, 사유)])`.

    `pick_worker` 는 하나만 고른다 — 다건 파견은 **여러 대를 동시에** 봐야 하므로 같은 판정을
    전부에 적용해 목록으로 받는다. [중요] 판정 규칙은 하나뿐이어야 하니 `pick_worker` 를 재사용한다.
    """
    chosen: list = []
    rejected: list = []
    pool = list(facts)
    while pool:
        pick = runner.pick_worker(pool, clean=clean)
        if pick.chosen is None:
            rejected += [(h, r) for h, r in pick.rejected if "다른 워커를 먼저" not in r]
            break
        chosen.append(pick.chosen)
        pool = [f for f in pool if f is not pick.chosen]
    return chosen, rejected



# 🔴 [중요] **층2 가 `RuntimeError` 로 죽으면 한 번만 다시 판정한다** (`#818`, 사용자 결정 2026-10-12).
#    실측 2026-10-11 20:48: 병렬 9조각(워커 3대) 중 하나의 층2 가 마스터에서 `RuntimeError:
#    dictionary changed size during iteration` 으로 죽었다 — 워커 산출물은 멀쩡했는데
#    `verification` 실패로 재시도 없이 종결됐다. 경합 자리는 아직 모른다.
#    [주의] 임시 조치였던 모듈 잠금(층2 직렬화)은 2026-10-12 에 걷었다 — 조각을 한 줄로 세워
#    9조각이 18분 걸렸고(잠금 대기 117~370초), 병렬 층2 900회(콜드 스타트 임포트 포함)로도
#    경합이 재현되지 않았다. 지금은 `verifier` 가 1차 예외의 추적을 줄마다 남기고 한 번 재시도한다.
#    결정적인 `DeclError` 와 다른 예외는 재시도하지 않는다. 재시도도 죽으면 `wcommit` 이 받는다.


def _log(msg: str) -> None:
    """[중요] **파견 로그는 `[dispatch]` 접두어 하나로 모인다** — 「걸었는지」와 「왜 안 걸었는지」를
    둘 다 찍어야 침묵이 배선 사망과 구별된다(그 침묵이 2026-08-29~31 이틀을 태웠다).
    `autodispatch._log` 와 같은 형식을 쓰는 것이 요점이다 — journalctl 에서 한 줄기로 읽힌다.
    """
    print(f"[dispatch] {msg}", flush=True)


def task_targets(task: dict) -> list[str]:
    """큐 레코드 → 이 조각이 맡는 파일 전부 (`#719`). 판정(`want=`)과 워커 지시가 이 하나에서 나온다.

    [DOC] 순서: 레코드의 `target_files` 를 먼저, 그 뒤에 `target_file`·`header_file` 을 붙인다.
       각 값은 문자열로 바꿔 앞뒤 공백을 걷고, 빈 값은 버리고, 처음 나온 순서를 지켜 중복을 없앤다.
    [DOC] `target_files` 가 없거나 비거나 리스트가 아닌 옛 레코드는 종전과 **같은 결과**여야 한다 —
       `[target_file, header_file]` 중 있는 것. 아무것도 없으면 빈 목록(호출자가 거절한다).
    [DOC] UE 의 짝 채우기(`decompose.complete_pairs`)는 호출자가 이 결과 위에 그대로 한다.
    """
    many = task.get("target_files")
    raw = list(many) if isinstance(many, list) else []
    raw += [task.get("target_file"), task.get("header_file")]
    out: list[str] = []
    for f in raw:
        if f is None:
            continue
        s = str(f).strip()
        if s and s not in out:
            out.append(s)
    return out


def prescreen_nowork(paths, work_id: str, *, api=runner._api) -> list:
    """🔴 **claim 하기 전에** 할 일이 없는 조각을 걷어낸다 (사용자 결정 ⓑ, 2026-09-04).

    골조에 `[PSEUDO]` 가 0개면 그것은 골조가 아니라 **완성된 파일**이고, **원전은 그 경우
    워커 태스크 등재를 skip 한다**(`skeleton.py` 머리말). 우리는 등재가 요청자(`.33`)에서
    골조 push **이전에** 일어나므로 그 자리를 쓸 수 없다 — 대신 골조가 이미 push 돼 있는
    **파견 초입**(실측: 21:27 등재 → 21:32 파견)에서 판정한다.

    [중요] **claim 앞이어야 한다** (실측 2026-09-04 21:32). 종전에는 claim 뒤 `dispatch_task`
    안에서 판정하고 `submit(worker_id="(none)")` 으로 종결하려 했는데, `#318` 신원 게이트가
    *"고지자 '(none)' 가 소유자 '192.168.0.2' 가 아니다"* 로 **409** 를 냈다. 조각 2건이
    `claimed` 에 갇혀 `terminal 2/4` → 완료 공지가 안 나가고 `.33` 은 끝을 몰랐다.

    [주의] **fail-open 이다.** 기준 커밋을 모르거나 골조를 못 읽으면(`-1`) **그대로 파견한다** —
    「마커가 없다」와 「못 셌다」는 다르고, 후자를 전자로 접으면 정상 조각이 안 나간다.

    돌려주는 것은 걷어낸 `[(task_id, 파일들, 사유)]` 다. 아무것도 안 걷었으면 빈 목록.
    """
    out: list = []
    work_id = (work_id or "").strip()
    if not work_id:
        return out
    try:
        got = api("GET", f"/api/v1/works/{work_id}") or {}
        pend = [t for t in (got.get("tasks") or [])
                if str(t.get("status") or "") == "pending"
                and not t.get("ticket_id")]                  # `#1386` — 할 일이 골조가 아니라 티켓에 있다
    except Exception as e:                                   # noqa: BLE001
        _log(f"[nowork] [주의] {work_id} 사전 훑기 생략 — 조회 실패 {type(e).__name__}: {e}")
        return out
    if not pend:
        return out
    try:
        from . import twin_base
        base = twin_base.resolve(paths, work_id).commit or ""
    except Exception as e:                                   # noqa: BLE001
        base = ""
        _log(f"[nowork] [주의] {work_id} 기준 커밋 확인 실패 — {type(e).__name__}: {e}")
    if not base:
        # [주의] 골조를 못 보는 상태다. 막지 않는다 — 그대로 파견하고 사유만 남긴다.
        _log(f"[nowork] [주의] {work_id} 사전 훑기 생략 — 기준 커밋(작업 브랜치)을 모른다")
        return out
    from . import decompose as _DC
    for t in pend:
        tid = str(t.get("task_id") or t.get("id") or "")
        # [DOC] `#719` — 대상은 `task_targets` 하나가 정한다(아래 파견 자리와 같은 함수).
        want = task_targets(t)
        if not tid or not want:
            continue
        try:
            want, _added, _ = _DC.complete_pairs(paths, base, want)
        except Exception:                                    # noqa: BLE001
            pass                                             # 짝을 못 채워도 계수는 한다
        try:
            n, why = _DC.pseudo_in_skeleton(paths, base, want)
        except Exception as e:                               # noqa: BLE001
            _log(f"[nowork] [주의] {tid} 마커 계수 예외 — {type(e).__name__}: {e} (파견한다)")
            continue
        if n != 0:
            if why:
                _log(f"[nowork] [주의] {tid} `[PSEUDO]` 를 못 셌다 — {why} (그대로 파견한다)")
            # 🔴 `#695` P2 ⓑ — `.py` 골조는 여기서 **코드가** 골조 게이트를 돌린다.
            #    [중요] 깨졌으면 claim 전에 종결한다(`no_work=False` — 「할 일 없음」이 아니다).
            #    라운드가 terminal 이 되면 완료 공지가 사유를 싣고 `.33` 으로 간다.
            try:
                _ap, _ok, _gw = _DC.python_skeleton_gate(paths, base, want)
            except Exception as e:                           # noqa: BLE001
                _ap, _ok, _gw = True, True, f"{type(e).__name__}: {e}"
            if _ap and _ok and _gw:
                _log(f"[skelgate] [주의] {tid} 골조 게이트를 못 돌렸다 — {_gw} (그대로 파견한다)")
            elif _ap and _ok:
                _log(f"[skelgate] {tid} 통과 · {', '.join(w for w in want if w.endswith('.py'))}")
            elif _ap:
                _reason = f"골조 게이트(Python) 차단 — {_gw} ({', '.join(want)})"
                _log(f"[skelgate] {tid} 파견하지 않는다 (claim 전) — {_reason}")
                try:
                    runner.cancel(tid, reason=_reason, no_work=False, api=api)
                    out.append((tid, list(want), _reason))
                except Exception as e:                       # noqa: BLE001
                    # [중요] 못 걷었으면 **뒤의 그물**(`dispatch_task`)이 한 번 더 잡는다
                    _log(f"[skelgate] [중요] {tid} 종결 기록 실패 — {type(e).__name__}: {e}")
            continue
        reason = ("골조에 `[PSEUDO]` 가 0개다 — 이미 완성된 파일이라 채울 본문이 없다 "
                  f"({', '.join(want)})")
        _log(f"[nowork] {tid} 파견하지 않는다 (claim 전) — {reason}")
        try:
            # [중요] 종결은 `cancel` 이다 — `submit`/`verify` 는 `#318` 소유권 게이트가 있고,
            #    이 조각에는 소유자가 없다(집지 않았다). 분모에는 그대로 남아 terminal 로 센다.
            runner.cancel(tid, reason=reason, no_work=True, api=api)
            out.append((tid, list(want), reason))
        except Exception as e:                               # noqa: BLE001
            # [중요] 못 걷었으면 **파견하게 둔다** — 뒤의 fallback 이 한 번 더 잡는다.
            _log(f"[nowork] [중요] {tid} 종결 기록 실패 — {type(e).__name__}: {e} (그대로 둔다)")
    if out:
        _log(f"[nowork] {work_id} 사전 훑기 — {len(out)}건 걷어냈다 "
             f"(분모는 그대로 · terminal 로 센다)")
    return out


def checkout_commit(paths, task_id: str, *, base: str, sub=None, task=None,
                    git=None, logf=None) -> str:
    """워커가 체크아웃할 커밋 — **골조 기준(`base`)과 따로 정한다** (`#809`).

    🔴 실측 2026-10-11: 재시도 조각이 골조 커밋에서 다시 체크아웃돼, `revise.embed` 가 서브
    브랜치에 실어 둔 `AUTO-VERIFY FEEDBACK` 이 워커에 닿지 않았다(`tip=fdf376a4` 에는 있었다).
    그래서 서브 브랜치가 **이미 있었고** 그 tip 이 골조 기준의 후손(또는 같음)이면 tip 을 쓴다.
    [중요] 그 밖은 전부 골조 기준으로 물러난다 — 판정을 못 돌린 것도 같다(fail-closed).
    [주의] 동결 원본·짝 채우기·재사용 키·`Response.base_commit` 은 여전히 `base` 다.
    """
    log = logf or _log
    tip = str(getattr(sub, "tip", "") or "").strip()
    chosen, why = base, ""
    if not base:
        why = "골조 기준이 비었다"
    elif sub is None or not getattr(sub, "existed", False):
        why = ""                                     # 신설 — tip 이 곧 골조 기준이다
    elif not tip:
        why = "서브 브랜치 tip 을 모른다"
    elif tip == base:
        why = ""
    else:
        try:
            from .attempt import WRITE_REMOTE, _git
            from .attempt import has_commit as _has
            g, repo = (git or _git), Path(paths.repo)
            if git is None and not _has(repo, tip):
                # revise.embed 와 같은 ref 로 가져온다 — 내용이 같은 서브 브랜치다
                g(repo, "fetch", WRITE_REMOTE,
                  f"+refs/heads/{sub.branch}:refs/ax/revise/{task_id}")
            # [중요] 종료코드가 아니라 **값으로** 판정한다(`attempt.plan_remote_cleanup` 과 같은 규약)
            full = g(repo, "rev-parse", f"{base}^{{commit}}").strip()
            mb = g(repo, "merge-base", full, tip).strip()
            if full and mb == full:
                chosen = tip
            else:
                why = f"tip {tip[:8]} 이 골조 {base[:8]} 의 후손이 아니다 (merge-base={mb[:8] or '?'})"
        except Exception as e:                               # noqa: BLE001
            why = f"후손 판정을 못 돌렸다 — {type(e).__name__}: {str(e)[:160]}"
    if why:
        log(f"[subbranch] {task_id} 체크아웃은 골조 기준 {base[:8]} — {why} (#809)")
    elif chosen != base:
        log(f"[subbranch] {task_id} 체크아웃은 서브 브랜치 tip {chosen[:8]} — 골조 "
            f"{base[:8]} 의 후손이다 (재시도 피드백을 싣는다 · #809)")
    queued = str((task or {}).get("base_commit") or "").strip()
    if queued and chosen and queued != chosen:
        # [주의] 정보만 남긴다 — 처분을 바꾸지 않는다
        log(f"[subbranch] [주의] {task_id} 큐의 base_commit {queued[:8]} ≠ 체크아웃 "
            f"{chosen[:8]} (#809 · 정보)")
    return chosen


def dispatch_task(paths, facts, task, *, api=runner._api, work_id: str = "", order: int = 0,
                 runner_=None, reader=None, ssh=None, mode: str = "",
                 timeout: int = runner.DEFAULT_TIMEOUT, watch=None) -> Response:
    """집어 둔 태스크 하나를 워커에서 추론시키고 **스풀에 남긴다.**

    [중요] **큐에 제출하지 않는다** (§ 모듈 머리말). 대신 하트비트로 리스를 살려 두고, 응답을
    스풀에 원자적으로 쓴다 — 통합자가 없어도 산출물이 사라지지 않게.
    """
    task_id = str(task.get("task_id") or task.get("id") or "")
    if not task_id:
        raise DispatchError(f"claim 응답에 task_id 가 없다 — {str(task)[:160]}")

    # [중요] `#319` — 계층형 브랜치 이름은 work_id 없이는 만들 수 없다. 인자로 받은 값이
    #    없으면 태스크가 실어 온 값을 쓰고, 그래도 없으면 **막는다**(옛 평평한 이름으로
    #    조용히 접으면 조각이 골조 없는 base 에서 난다).
    work_id = (work_id or "").strip() or str(task.get("work_id") or "")
    if not work_id:
        raise DispatchError(f"work_id 가 없다 — 작업 브랜치를 못 정한다 (task={task_id})")
    if ticket_run.ticket_id(task):                           # `#1386` — 티켓이 있는 태스크
        return ticket_run.dispatch(paths, facts, task, work_id=work_id, order=order, api=api, mode=mode,
                                   timeout=timeout, runner_=runner_, reader=reader, ssh=ssh, watch=watch)

    # [중요] **읽을 지시서 문서가 없다** (매니페스트 철거 2026-09-02). 종전에는 등재 시점
    #    문서를 되읽어 기준 절만 다시 풀었다. 그 문서는 등재 시점(골조 없음)에 조립돼
    #    **자기 안에서 모순됐고**(실측 2026-09-01: 상단 "브랜치가 원격에 있다" / 하단
    #    "원격에 없다"), 관례도 `main` 실측으로 계약과 반대로 실었다. 지시서는 골조 주석이다.
    # [중요] 대상 파일은 **큐 레코드**에서 만든다 — 등재가 만든 그 목록이고, 판정(`want=`)과
    #    워커 지시가 **같은 하나**에서 나온다(그 등가성이 실측 2026-08-09 의 요구였다).
    # [DOC] `#719` — 종전에는 단수 두 필드만 읽어 다중 파일 조각의 첫 파일만 워커에 갔다(실측
    #    2026-10-03: `revise_repeat` 3파일 중 `revise.py` 만 채워짐). 목록 전체를 쓴다.
    want = task_targets(task)
    if not want:
        raise DispatchError(f"큐 레코드에 target_files·target_file·header_file 이 없다 "
                            f"(task={task_id}) — "
                            f"무엇을 만들지 모르므로 파견하지 않는다")
    body = ""
    base = ""
    try:
        from . import twin_base
        base = twin_base.resolve(paths, work_id).commit or ""
    except Exception:                                    # noqa: BLE001
        # [주의] 기준 커밋을 모르면 **재사용 판정을 못 한다** — 그래도 파견은 막지 않는다.
        #    결손은 `Response.subbranch_error` 와 `[dispatch]` 로그에 남는다.
        base = ""

    # 🔴 **정본 ⑷ — 골조 파일 기준으로 조각의 짝을 채운다** (사용자 결정 ⓐ, 2026-09-03).
    #    등재가 `.h` 만 실어 보내면 워커는 골조의 `[PSEUDO]` 가 있는 `.cpp` 를 고치고,
    #    커밋은 `want` 만 스테이징하므로 **산출물이 통째로 버려진다**(실측: 라운드 4/4 실패).
    #    [주의] 조용히 채우지 않는다 — 무엇을 왜 붙였는지 로그에 남긴다.
    try:
        from . import decompose as _DC
        want, _added, _why = _DC.complete_pairs(paths, base, want)
        if _added:
            _log(f"[pairs] {task_id} 골조에서 짝을 채웠다 — {', '.join(_added)}")
        elif _why:
            _log(f"[pairs] [주의] {task_id} 짝을 못 채웠다 — {_why}")
    except Exception as e:                               # noqa: BLE001
        # [주의] 짝 채우기 실패가 파견을 막지 않는다 — 사유만 남긴다
        _log(f"[pairs] [주의] {task_id} 짝 채우기 예외 — {type(e).__name__}: {e}")

    # 🔴 **정본 ⑷ — 조각의 서브 브랜치를 작업 브랜치에서 갈라 둔다** (사용자 확정 2026-09-02).
    #    사용자 서술: *"작업 브랜치에서 갈라진 각각의 서브 브랜치를 만들고 워커들에게 브랜치와
    #    작업할 클래스를 전달해"*. 이름을 배정하는 것은 서버다(원전 `cluster_coordinator.py:11`
    #    *"서버가 브랜치명을 배정하므로 워커는 받은 이름을 쓸 뿐"*).
    # 🔴 [중요] **여기는 fail-closed 다** — ⑸ 가 이 브랜치에 커밋하므로 없으면 진행이 불가하다.
    #    (⑷ 를 만들 때는 비차단이었다. ⑸ 가 배선된 지금 그 유예가 끝났다.)
    sub_name = sub_err = ""
    _c = None
    if base:
        try:
            from . import subbranch as _sb
            _c = _sb.create(paths, work_id, task_id, base_commit=base, logf=_log,
                            round_no=int(task.get("round") or 0))
            sub_name, sub_err = (_c.branch if _c.ok else ""), _c.error
        except Exception as e:                               # noqa: BLE001
            sub_name, sub_err = "", f"{type(e).__name__}: {e}"
    else:
        sub_err = "기준 커밋을 몰라 서브 브랜치를 만들지 않았다 (작업 브랜치 미확인)"
    if sub_err:
        _log(f"[subbranch] {task_id} 실패 — {sub_err}")

    # 🔴 **ⓐ 할 일이 없는 조각은 파견하지 않는다** (사용자 결정 2026-09-03 · 원전 이식).
    #
    # `skeleton.py` 머리말: *"`[PSEUDO]` 가 하나도 없으면 그것은 **완성된 파일**이지 골조가
    # 아니다. **원전은 그 경우 워커 태스크 등재를 skip 한다**(글루 파일이 워커에게 배정되던
    # 버그를 그렇게 고쳤다)."* 즉 이 판정은 원전에 있고, 우리는 골조를 볼 수 있는 **이 자리**에
    # 둔다(등재 시점엔 골조가 아직 push 되지 않는다 — 실측 23:07 등재 → 23:12 push).
    #
    # [중요] 실측 2026-09-03: `NSInteractionPromptWidget` 이 두 라운드 연속 여기서 죽었다.
    # 골조가 *"이 클래스에는 C++ 로직을 추가하지 않는다"* 이고 `[PSEUDO]` 0개인데, 파견해서
    # 추론을 사고(조각당 $0.66~$1.08) 워커가 골조를 그대로 돌려주면 실패로 적었다.
    # [주의] ⓑ(커밋 단계의 `no_op`)가 뒤를 받치지만, **ⓐ 는 추론 자체를 안 산다.**
    #
    # [주의] **못 세면 파견한다** — `-1` 은 「마커가 없다」가 아니라 「못 셌다」다.
    try:
        from . import decompose as _DC2
        _n, _why2 = _DC2.pseudo_in_skeleton(paths, base, want)
        if _n == 0:
            _log(f"[nowork] {task_id} 파견하지 않는다 — 골조에 `[PSEUDO]` 가 0개다 "
                 f"(완성된 파일이다) · {', '.join(want)}")
            res = Response(task_id=task_id, worker="(파견 안 함)", want=list(want),
                           status=runner.DONE, base_commit=base, epoch=task.get("epoch"),
                           subbranch=sub_name, subbranch_error=sub_err)
            res.files = {w: "" for w in want}       # 되읽지 않았다 — 본문을 가진 척하지 않는다
            res.notes.append("[주의] 골조에 `[PSEUDO]` 가 0개다 — 채울 본문이 없어 파견하지 "
                             "않았다 (원전도 이 경우 태스크를 skip 한다). 추론 비용 0")
            # [중요] **여기는 이제 그물이다** — 정상 경로는 `prescreen_nowork` 가 claim
            #    **앞에서** 걷는다. 사전 훑기가 기준 커밋을 못 봤거나(fail-open) 사람이 손으로
            #    claim 한 경우에만 여기까지 온다.
            # 🔴 [중요] 종결은 `cancel` 이다. 종전 코드는 `submit(worker_id="(none)")` 이었고
            #    `#318` 신원 게이트에 **409** 로 막혔다(실측 2026-09-04 21:32) — 조각이
            #    `claimed` 에 갇혀 `terminal 2/4` 교착이 됐다. 파견도 안 한 조각을 워커
            #    이름으로 제출하는 것은 사실도 아니다.
            try:
                runner.cancel(task_id,
                              reason=("골조에 `[PSEUDO]` 가 0개다 — 이미 완성된 파일이라 "
                                      f"채울 본문이 없다 ({', '.join(want)})"),
                              no_work=True, api=api)
                _log(f"[nowork] {task_id} 조각 종결 — 큐에 「할 일 없음」 기록")
            except Exception as e:                           # noqa: BLE001
                res.notes.append(f"[중요] no-op 종결을 큐에 못 알렸다 — {type(e).__name__}: {e}")
                _log(f"[nowork] [중요] {task_id} 큐 기록 실패 — {e}")
            spool(paths, res, work_id=work_id, order=order)
            return res
        if _why2:
            _log(f"[nowork] [주의] {task_id} `[PSEUDO]` 를 못 셌다 — {_why2} (그대로 파견한다)")
        # 🔴 `#695` P2 ⓑ 의 **그물** — 정상 경로는 `prescreen_nowork` 가 claim 앞에서 잡는다.
        #    여기까지 왔다면 사전 훑기가 기준 커밋을 못 봤거나 사람이 손으로 claim 한 것이다.
        _ap, _ok, _gw = _DC2.python_skeleton_gate(paths, base, want)
        if _ap and not _ok:
            _reason = f"골조 게이트(Python) 차단 — {_gw} ({', '.join(want)})"
            _log(f"[skelgate] {task_id} 파견하지 않는다 (claim 뒤 그물) — {_reason}")
            res = Response(task_id=task_id, worker="(파견 안 함)", want=list(want),
                           status=runner.BLOCKED, base_commit=base, epoch=task.get("epoch"),
                           subbranch=sub_name, subbranch_error=sub_err)
            res.files = {w: "" for w in want}
            res.notes.append(f"[중요] {_reason} — 골조를 고쳐 개선요청으로 다시 돌린다. 추론 비용 0")
            try:
                runner.cancel(task_id, reason=_reason, no_work=False, api=api)
                _log(f"[skelgate] {task_id} 조각 종결 — 큐에 사유 기록")
            except Exception as e:                           # noqa: BLE001
                res.notes.append(f"[중요] 종결을 큐에 못 알렸다 — {type(e).__name__}: {e}")
                _log(f"[skelgate] [중요] {task_id} 큐 기록 실패 — {e}")
            spool(paths, res, work_id=work_id, order=order)
            return res
        if _ap and _gw:
            _log(f"[skelgate] [주의] {task_id} 골조 게이트를 못 돌렸다 — {_gw} (그대로 파견한다)")
    except Exception as e:                                   # noqa: BLE001
        _log(f"[nowork] [주의] {task_id} 마커 계수 예외 — {type(e).__name__}: {e} (파견한다)")

    if base:
        old = reusable(paths, task_id, base_commit=base, work_id=work_id)
        if old is not None:
            old.worker = old.worker or "(스풀)"
            # [중요] epoch 은 **이번 claim 의 것으로 갱신한다.** 재확보되면 epoch 가 올라가고,
            #    낡은 epoch 로 제출하면 큐가 stale 로 거부한다(fencing 은 그러라고 있다).
            old.epoch = task.get("epoch")
            old.subbranch, old.subbranch_error = sub_name, sub_err
            spool(paths, old, work_id=work_id, order=order)
            return old

    # 🔴 **정본 ⑸ — 워커가 자기 서브 브랜치에 커밋한다** (사용자 확정 2026-09-02).
    #    [중요] 서브 브랜치가 없으면 **여기서 멈춘다** — 커밋할 자리가 없다.
    if not sub_name:
        res = Response(task_id=task_id, worker=facts.host, want=want,
                       base_commit=base, epoch=task.get("epoch"),
                       subbranch="", subbranch_error=sub_err,
                       reason=f"서브 브랜치가 없어 파견하지 않는다 — {sub_err}")
        spool(paths, res, work_id=work_id, order=order)
        return res

    # 🔴 `#809` — 골조 기준(`base`)과 체크아웃 커밋을 가른다. 재시도면 서브 브랜치 tip 에
    #    피드백이 실려 있다. 그 밖의 쓰임(동결 원본·grounding·재사용 키)은 `base` 그대로다.
    checkout = checkout_commit(paths, task_id, base=base, sub=_c, task=task)
    res = commit_task(paths, facts, task, work_id=work_id, base=base, want=want,
                      branch=sub_name, api=api, runner_=runner_, reader=reader, ssh=ssh,
                      mode=mode, timeout=timeout, checkout=checkout, watch=watch)
    res.subbranch, res.subbranch_error = sub_name, sub_err
    spool(paths, res, work_id=work_id, order=order)
    return res



def _notify_blocked(task_id: str, task: dict, marker: str, summary: str,
                    *, kind: str = "env", api=runner._api) -> None:
    """환경 실패를 **그 자리에서** work 의 레드마인 이슈에 적는다 (`#391`·`#399`).

    [중요] **조각 실패는 종전에 이슈로 가지 않았다** — 라운드가 전부 끝나야 공지가 났다.
    그래서 조각이 막혀 work 이 `in_progress` 로 남는 동안 요청자는 아무것도 못 들었고,
    2026-09-12 에는 **사람이 손으로 취소해서야** 풀렸다(소프트 프리징).
    환경 실패는 **사람이 고쳐야 풀리는 것**이라 특히 즉시 알려야 한다.
    [주의] **조용히 실패하지 않는다** — 못 적으면 그 사실을 로그에 남긴다. 그리고 알림
    실패가 파견을 막지 않는다(큐가 정본이고 레드마인은 기록이다).
    """
    try:
        wid = task.get("work_id") or ""
        meta = (api("GET", f"/api/v1/works/{wid}") or {}) if wid else {}
        iid = (meta.get("work") or meta).get("redmine_issue_id")
        if not iid:
            _log(f"[{kind}] {task_id} 알림 못 보냄 — work 에 redmine_issue_id 가 없다")
            return
        from .. import redmine as _rm
        if kind == "quota":
            note = "\n".join([
                f"## 🔴 조각 `{task_id}` — **한도 소진** (재시도하지 않음 · 다른 워커가 집는다)",
                "",
                f"- 워커: `{task.get('assignee') or '?'}` — **5시간 차단**",
                f"- 신호: `{marker}`",
                "",
                "**코드 실패가 아니라 자원 문제다.** 한도는 **공용 자원**이라 다시 부르면 더",
                "태운다(실측 2026-09-04: `429` 하나로 4조각 중 3이 동시에 죽었다). 이 조각은",
                "`pending` 으로 돌아갔고 **다른 워커가 집으면 그대로 진행된다** — 사람이 할 일은",
                "없을 수 있다. 남은 워커가 전부 막히면 그때는 라운드가 멈춘다.",
            ])
        elif kind == "auth":
            note = "\n".join([
                f"## 🔴 조각 `{task_id}` — **Claude 로그인 확인 실패** (다른 워커가 이어받는다)",
                "",
                f"- 워커: `{task.get('assignee') or '?'}`",
                f"- 신호: `{marker}`",
                f"- 원인: {summary}",
                "",
                "이 조각은 대기로 돌아갔고, 이 워커에는 이 조각을 5시간 맡기지 않는다.",
                "로그아웃·만료이면 해당 워커에서 `claude auth login` 을 한다. 로그인하면 다음 조각부터 다시 쓴다.",
                "로그인돼 있으면 원인을 본다. 자동 로그인은 실행하지 않았다.",
            ])
        else:
            note = "\n".join([
                f"## 🔴 조각 `{task_id}` — **실행 환경 실패** (재시도하지 않음)",
                "",
                f"- 워커: `{task.get('assignee') or '?'}`",
                f"- 신호: `{marker}`",
                f"- 층1 판정: {summary}",
                "",
                "**코드 실패가 아니라 그 기계의 실행 환경 문제다.** 같은 기계에 다시 보내도 같은",
                "이유로 죽으므로 재시도하지 않았다 — 재시도는 토큰만 태운다. 남은 조각은 계속 돈다.",
                "",
                "[중요] Windows 워커는 SSH(**세션 0**)에서 codex 샌드박스 자식이 죽는다 —",
                "**세션 1 경유면 산다**(`#401` · 리포트 63).",
            ])
        _rm.update_issue(int(iid), notes=note)
        _log(f"[{kind}] {task_id} 요청자에게 알렸다 — 레드마인 #{iid}")
    except Exception as e:                                 # noqa: BLE001
        _log(f"[{kind}] {task_id} 알림 실패 — {type(e).__name__}: {e}")


def _notify_revalidation(work_id: str, task_id: str, metadata: dict,
                         *, api=runner._api) -> None:
    """로컬 채택의 표지와 출처를 기존 work 이슈에 기록한다."""
    try:
        meta = api("GET", f"/api/v1/works/{work_id}") or {}
        iid = (meta.get("work") or meta).get("redmine_issue_id")
        if not iid:
            _log(f"[revalidation] {task_id} 이슈 기록 생략 — redmine_issue_id 없음")
            return
        from .. import redmine
        redmine.update_issue(int(iid), notes=(
            f"조각 `{task_id}` 로컬 생성: 클라우드 재검증 필요.\n\n"
            + json.dumps(metadata, ensure_ascii=False, sort_keys=True)))
    except Exception as e:                                   # noqa: BLE001
        _log(f"[revalidation] {task_id} 이슈 기록 실패 — {type(e).__name__}: {e}")


def _health_note(paths, skel: dict, tid: str, log) -> str:
    """`#1133` — lane 프롬프트에 붙일 확정 H 사실 블록. 조회 실패는 파견을 막지 않는다(경고 생략 + 로그)."""
    try:
        from .. import health_warnings as _HW
        got = _HW.dispatch_warnings(paths, sorted(skel))
        if got.get("health_warnings_error"):
            log(f"[dispatch] {tid} 건강도 경고 생략 — {got['health_warnings_error']}")
        warn = got.get("health_warnings") or []
        if warn:
            log(f"[dispatch] {tid} 확정 H {len(warn)}건을 lane 프롬프트에 싣는다 — "
                + ", ".join(w["label"] for w in warn))
        return _HW.lane_note(warn)
    except Exception as e:                                   # noqa: BLE001
        log(f"[dispatch] {tid} 건강도 경고 생략 — {type(e).__name__}")
        return ""


def _skeleton_at(paths, commit: str, files) -> dict:
    """`{경로: 골조 본문}` — **base 커밋에서** 읽는다. 못 읽으면 빈 dict.

    [중요] 워킹트리를 읽지 않는다 — 미러 워킹트리는 `main` 이라 신규 파일이 아예 없다
    (실측 2026-09-01, 층2 grounding 이 그렇게 비었다).
    """
    if not (commit or "").strip():
        return {}
    try:
        from . import declarations as D
        D.ensure_commit(paths, commit)
        out = {}
        for rel in (files or []):
            r = str(rel).replace(chr(92), "/")
            try:
                out[r] = D._mirror_git(paths, "show", f"{commit}:{r}")
            except Exception:                                # noqa: BLE001
                return {}                                    # 하나라도 없으면 계약이 깨진다
        return out
    except Exception:                                        # noqa: BLE001
        return {}


def usage_line(task_id: str, rec: dict, mode: str, meta: dict | None = None) -> str:
    """`[usage]` 로그 한 줄. 종전 문구는 그대로 두고 **뒤에만** 붙인다 (`#726`).

    🔴 `#726` (사용자 결정 2026-10-09 (가)): 입력이 캐시인지 아닌지가 비용을 가른다 — 실측
    `.43` 조각은 입력 870,003 중 비캐시가 72,691 이었다. 그래서 둘 다 알 때만
    `비캐시 … · 캐시 …(…%)` 를, 세션 id 를 알 때만 `세션 <앞 8자>` 를 붙인다.
    [주의] 나눔은 `usage.input_split` 이 계열별로 한다(codex 는 입력이 캐시를 포함한다).
    모르는 값은 0 으로 적지 않고 붙이지 않는다.
    """
    from . import usage as _U                                # noqa: PLC0415
    line = (f"[usage] {task_id} lane={rec['lane'] or '?'} mode={mode} "
            f"입력 {rec['input_tokens']:,} · 출력 {rec['output_tokens']:,} · "
            + (f"${rec['cost_usd']:.4f}" if rec["cost_known"] else "비용 미상")
            + ("" if rec["measured"] else " · [주의] 토큰 미측정"))
    inner = (meta or {}).get("usage") if isinstance(meta, dict) else None
    inner = inner if isinstance(inner, dict) else {}
    split = _U.input_split(rec.get("lane") or mode, inner.get("input_tokens"),
                           inner.get("cache_read_input_tokens"),
                           inner.get("cache_creation_input_tokens"))
    if split is not None:
        uncached, cached = split
        whole = uncached + cached
        pct = f"{cached / whole * 100:.1f}" if whole else "0.0"
        line += f" · 비캐시 {uncached:,} · 캐시 {cached:,}({pct}%)"
    sid = rec.get("session_id")
    if isinstance(sid, str) and sid:
        line += f" · 세션 {sid[:8]}"
    return line


def _frozen_source(paths, base: str, task_id: str):
    """동결 대조 원본을 읽는 함수. 못 구하면 None 이다."""
    # 동결 대조 원본 — 마스터의 색인 클론이 같은 커밋이면 그것을 쓴다(왕복 0).
    # [주의] 없으면 `None` 이라 층1 이 **동결 미검사로 기록**한다 — 통과로 접지 않는다.
    # 🔴 `#695` P3 — 색인 클론이 기준 커밋과 다르면(골조 커밋이라 **늘** 다르다) 미러에서
    #    기준 커밋을 읽는다. 종전에는 여기서 `None` 이 되어 동결 대조가 실전에서 돌지 않았다.
    _src = "색인 클론"
    try:
        from .twin_base import commit_baseline, local_baseline
        baseline = local_baseline(paths, base)
        if baseline is None:
            baseline, _src = commit_baseline(paths, base), "기준 커밋(미러)"
    except Exception as e:                                   # noqa: BLE001
        _log(f"[wcommit] {task_id} 동결 원본을 못 잡았다 — {type(e).__name__}: {e}")
        baseline = None
    _log(f"[layer1] {task_id} 동결 원본 — "
         + (f"{_src} @ {str(base)[:10]}" if baseline is not None else "없음 (동결 미검사로 기록된다)"))
    return baseline


def commit_task(paths, facts, task, *, work_id: str, base: str, want, branch: str,
                api=runner._api, runner_=None, reader=None, ssh=None, mode: str = "",
                timeout: int = runner.DEFAULT_TIMEOUT, checkout: str = "", watch=None) -> Response:
    """정본 ⑸ 한 바퀴: 워커가 본문을 쓰고 **마스터가 검증해 그 브랜치에 커밋**한다.

    사이클 자체는 `wcommit.py` 에 있다(원전 `worker/worker.py` 이식). 이 함수가 하는 것은
    **큐와의 연결**이다 — 하트비트로 리스를 살리고, 커밋이 생기면 **제출한다.**

    [중요] **제출이 여기 있다** (원전과 같은 자리): 원전 사이클은
    `... commit·push → submit_result → 다시 claim` 이고, 커밋이 생긴 시점이 곧 그 태스크가
    끝난 시점이다. 종전 구조는 제출을 통합자에 뒀는데, 그 때문에 리스가 붙잡힌 채 만료되고
    **같은 추론을 다시 사는** 자리가 됐다(실측 2026-09-01 `f0c13582` reclaims=1).

    [주의] 실패도 **반납한다**(`submit_fail`) — 집은 채로 죽으면 리스 1200초를 태운다.
    `watch` (`#1372`) 는 워커 예약의 `on_start`·`on_exit` 다 — 원격 지휘자 실행에만 쓰인다.
    """
    from . import wcommit
    from . import revise as _RV

    task_id = str(task.get("task_id") or task.get("id") or "")
    epoch = task.get("epoch")
    ticket = ticket_run.ticket_id(task)
    author = {"lane": ""}
    from . import llm_policy as _LP
    # #840 ② — 앞 시도들에서 형식·사실 검사에 진 클라우드(누적 표지, `last_feedback`)
    generation = {"prior_failures": _LP.parse_lane_failures(task.get("last_feedback") or "")}

    def llm(f, tid, files):
        """본문을 쓴다. [중요] **git 은 안 만진다** — 커밋은 `wcommit` 이 결정적으로 한다.

        lane 모드는 #840의 quota 전용 클라우드→로컬 정책을 따른다.
        원격 codex/claude 지휘자 모드는 기존 실행 계약을 유지한다.

        [주의] `runner_` 주입이 **가장 먼저**다 — 테스트가 그 자리를 쓴다(실 CLI·실 노드를
        두드리지 않게). 주입이 없을 때만 레인 체인이 돈다.
        """
        with runner._Beater(lambda: runner.heartbeat(tid, f.host, api=api)):
            if runner_ is not None:
                rc, out = runner_(f, tid, timeout)
                _body, meta = runner._unwrap(out or "")
                author["lane"] = str(meta.get("source") or meta.get("lane") or
                                      _MODE.current(mode)[0])
                return rc, out
            # 🔴 [중요] **지휘자 모드** (`#385`, 사용자 결정 2026-09-08 — ② 병존).
            #    `lane` 이면 종전 그대로 마스터가 텍스트를 만들어 써 넣고, `claude`/`codex` 면
            #    **워커에서 지휘자가 돈다**. [주의] 출처를 함께 찍는다 — 경로가 둘 이상인데
            #    「왜 이 모드로 돌았나」를 안 밝히는 로그는 나중에 아무 도움이 안 된다.
            _m, _src = _MODE.current(mode)
            if _m != "lane":
                author["lane"] = _m
                _log(f"[mode] {tid} 지휘자={_m} (출처 {_src}) — 워커에서 실행한다")
                _ticket = {"ticket": ticket_run.grant(task, f.host, timeout)} if ticket else {}
                _rc, _out = runner.run_worker(f, tid, files=files, runner=None,
                                              mode=_m, timeout=timeout, **_ticket, **(watch or {}))
                # 🔴 [중요] **지휘자가 자기 입으로 한 말을 남긴다** (`#391`). 종전에는 이
                #    `_out` 을 아무도 안 받아서, 워커에서 무슨 일이 있었는지가 통째로 사라졌다.
                #    `.2` 의 codex 가 *"파일 쓰기 도구가 실패했다"* 고 말하고 있었는데 마스터에는
                #    층1 의 `[PSEUDO]` 한 줄만 남았고, 그 오독이 이틀을 태웠다.
                #    [주의] **rc==0 일 때도 찍는다** — 이번 사고가 정확히 `rc=0` 이었다.
                for _ln in runner.agent_report(_out, rc=_rc):
                    _log(f"[agent] {tid} @{f.host} {_ln}")
                # 🔴 **워커가 UE5 빌드를 돌렸는지 남긴다** (실측 2026-09-13) — 지시문이 막지만
                #    실제로 안 돌렸는지는 따로 잰다. `.2` 에서 샌드박스 빌드가 오류 창을 띄워 7분을 붙잡았다.
                for _bd in runner.build_attempts(_out):
                    _log(f"[agent] {tid} @{f.host} 🔴 워커가 UE5 빌드를 돌렸다 — {_bd} "
                         f"(지시문이 금지한다 · 빌드 판정은 요청자 몫)")
                # `#764` 3a — 위임 여부(codex 는 명령 이벤트 · claude 는 미상)
                for _dl in runner.delegation_notes(_out):
                    _log(f"[agent] {tid} @{f.host} {_dl}")
                generation["refused"] = ticket_run.reported(api, tid) if ticket else ""
                if generation["refused"]:                    # 손댄 것이 있어도 커밋하지 않는다
                    return 1, generation["refused"]
                return _rc, _out
            from . import lanes as _LN
            text = {"ticket": ticket_run.lane_text(task)} if ticket else {}
            if ticket:
                ticket_run.sync(api, tid, log=_log, started=True)
            skel = (ticket_run.sources if ticket else _skeleton_at)(paths, base, files)
            if not skel:
                _log(f"[lane] {tid} 골조를 못 읽었다 — 생성 중단")
                return 1, "RESULT: BLOCKED - skeleton unavailable"
            # 🔴 #840 ② — 앞 재시도에서 형식(층1)·사실(층2)에 진 클라우드는 다시 부르지 않는다.
            #    표지는 큐가 다음 시도에 실어 주는 `last_feedback` 에 누적돼 있다.
            excluded = [x["lane"] for x in generation["prior_failures"]]
            if excluded:
                _log(f"[lane] {tid} 앞 재시도에서 진 클라우드 {', '.join(excluded)} — "
                     f"다른 클라우드로만 다시 쓴다 (#840 ②)")
            got, tried = _LN.run_chain(f, skel, timeout=timeout, logf=_log, excluded=excluded,
                                       note=_health_note(paths, skel, tid, _log), **text)
            generation["attempts"] = [dict(lane=t.lane, kind=t.failure_kind or
                                           ("success" if t.ok else "error")) for t in tried]
            if got is None and not tried and excluded:
                # 남은 클라우드가 없다(진 것 + 정책상 닫힌 것) — 로컬로 가지 않고 실패로 기록한다.
                generation["attempts"] = [dict(lane=x, kind="excluded") for x in excluded]
                _log(f"[lane] {tid} 🔴 클라우드가 모두 형식·사실 검사에 졌다 "
                     f"({', '.join(excluded)}) — 로컬 없이 실패로 기록 (#840 ②)")
            # 🔴 **계측을 봉투에 실어 보낸다** (`#387`). 종전에는 합성 문자열만 돌려줘서
            #    `LaneRun.usage` 가 이 자리에서 **버려졌다** — 레인 비용을 영영 못 쟀다.
            #    봉투는 `claude --output-format json` 과 같은 모양이라 받는 쪽(`wcommit`)이
            #    지휘자 갈래와 **같은 `_unwrap` 한 번**으로 푼다. 갈래를 만들지 않는다.
            from . import usage as _U
            if got is None:
                why = " / ".join(t.summary for t in tried) or "레인이 없다"
                # [중요] 실패해도 계측을 싣는다 — 태운 토큰은 실패해도 태운 것이다.
                #    시도한 레인 중 **마지막으로 계측이 잡힌 것**을 남긴다.
                last = next((t.usage for t in reversed(tried) if t.usage is not None), None)
                return 1, _U.envelope(f"RESULT: BLOCKED - all lanes failed: {why}",
                                      _U.meta_from_usage(last))
            author["lane"] = got.lane
            generation.update(needs_revalidation=got.needs_revalidation,
                              model=got.lane, provenance=got.provenance,
                              skeleton=skel, prompt=_LN.build_prompt(skel, **text))
            return 0, _U.envelope(f"RESULT: DONE (lane={got.lane})",
                                  _U.meta_from_usage(got.usage))

    baseline = None if ticket else _frozen_source(paths, base, task_id)

    def _base_files(files):
        """🔴 층2 에 같은 파일의 기준(골조) 원본을 싣는다 (`#757`, 실측 2026-10-09).

        기준 원본을 못 본 층2 가 같은 파일에서 이미 빌드되던 `…_Lambda`·include 를 「없다」고
        오탐해 옳은 파일을 막았다. 층1 이 쓰는 `baseline` 을 그대로 쓴다 — `None` 은 신규 파일이거나
        못 읽은 것이라 **뺀다**. [주의] 예외도 빼고 남긴다 — 원본은 재료지 게이트가 아니다.
        """
        out = []
        if baseline is None:
            return out
        for rel in files:
            try:
                txt = baseline(rel)
            except Exception as e:                           # noqa: BLE001
                _log(f"[layer2] [주의] {task_id} 기준 원본을 못 읽었다 ({rel}) — "
                     f"{type(e).__name__}: {e} (원본 없이 판정한다)")
                continue
            if isinstance(txt, str) and txt:
                out.append((rel, txt))
        return out

    def verifier(files):
        # 별도 상용 검증 시간에도 claim 리스를 살린다. 작성 계측과 구간을 섞지 않는다.
        runner.heartbeat(task_id, facts.host, api=api)
        with runner._Beater(lambda: runner.heartbeat(task_id, facts.host, api=api)):
            # 🔴 `#818` — 재시도도 **하트비트 안에서** 한다. 밖에서 하면 재판정 동안 claim 리스가 만료된다.
            try:
                return _judge(files)
            except RuntimeError as e:
                from .declarations import DeclError
                if isinstance(e, DeclError):
                    raise                                    # 결정적 — 다시 돌려도 같다
                import traceback
                for ln in traceback.format_exc().rstrip().splitlines():
                    _log(f"[layer2] {task_id} 층2 예외 추적(1차): {ln}")
                _log(f"[layer2] {task_id} 층2 예외 — 1회 재시도 (#818): {type(e).__name__}: {e}")
            return _judge(files)

    def _judge(files):
        """층2 본체 — `verifier` 가 하트비트 안에서 부르고 `RuntimeError` 면 한 번 더 부른다 (`#818`)."""
        from .. import layer2_verify as L2
        from ..verdict import Verdict
        from ..projects import profile
        from . import declarations as D, usage as U

        # 🔴 **층2 를 건너뛴 자리도 한 줄 남긴다** (`#757`) — 일지에 판정이 늘 보이게 한다.
        def _skip(v):
            # `#780`: 사유만 찍으면 어느 파일이 잘렸는지 일지에 안 남았다 — 진단 줄을 함께 싣는다.
            detail = " · ".join(str(w) for w in (v.warnings or []))
            _log(f"[layer2] {task_id} 판정 생략 — {v.failure}"
                 + (f" · {detail}" if detail else ""))
            return v
        prof = profile.load(paths.name)
        kind = prof.get("kind")
        if kind not in ("unreal", "code"):
            return _skip(Verdict(False, "profile_unavailable", warnings=["검증 프로필 kind 미확정"]))
        if kind == "code" and (not prof.get("work_exts") or any(
                Path(rel).suffix.lower() not in prof["work_exts"] for rel in files)):
            return _skip(Verdict(False, "unsupported_target",
                                 warnings=["프로필 work_exts 밖 검증 대상"]))
        decl = D.from_commit(paths, base, kind=kind, work_exts=prof.get("work_exts"),
                             target_files=list(files), per_class=None, total=None)
        # 🔴 층2 판정자는 클라우드(agy·claude)라 **글자 예산을 두지 않는다** (`#780`, 사용자 결정
        #    2026-10-10). 종전 16000/64000 은 로컬 LLM 예산을 물려받은 숫자였고, `client_mcp.TOOLS`
        #    (17,905자) 하나가 잘려 #777 의 두 조각이 판정 생략 → 차단됐다.
        diag = [f"grounding @ {str(base)[:10]} — {decl.summary}"]
        for key in ("missing", "truncated", "dropped"):
            if getattr(decl, key):
                diag.append(f"grounding {key}: {', '.join(getattr(decl, key))}")
        if not decl.complete:
            return _skip(Verdict(False, "grounding_incomplete", warnings=diag))
        if not author["lane"] or author["lane"] == "lane":
            return _skip(Verdict(False, "author_unavailable", warnings=diag + ["작성 계열 미확정"]))
        base_files = _base_files(files)
        with U.sink(paths.usage_log, source="layer2", work_id=work_id, task_id=task_id):
            selected_mode = _MODE.current(mode)[0]
            v = L2.verify_files(list(files.items()), declarations=decl.render(for_verification=True),
                                author_lane=author["lane"], kind=kind, base_files=base_files,
                                orchestrator=selected_mode if selected_mode in ("codex", "claude") else "")
        # 🔴 **누가 판정했는지 남긴다** (`#757`, 사용자 2026-10-09) — 성공·차단 모두.
        backend = next((w.split("=", 1)[1] for w in v.warnings
                        if isinstance(w, str) and w.startswith("backend=")), "?")
        _log(f"[layer2] {task_id} 판정 {v.summary()} · backend={backend} · "
             f"작성={author['lane']} · 그라운딩 {decl.summary} · "
             f"원본 {len(base_files)}/{len(files)}파일")
        v.warnings.extend(diag + [f"author={author['lane']}"])
        return v

    # 🔴 `#809` — 워커 체크아웃만 `checkout` 이다. `wcommit` 이 `HEAD == base_commit` 을
    #    대조하므로 여기 넘기는 값이 곧 체크아웃 커밋이어야 한다. 비었으면 골조 기준이다.
    if ticket:
        c = ticket_run.commit(facts, task, work_id=work_id, base_commit=(checkout or base), want=want,
                              llm=llm, ssh=ssh, reader=reader, branch=branch, log=_log)
    else:
        c = wcommit.run(facts, task, work_id=work_id, base_commit=(checkout or base), want=want,
                        llm=llm, ssh=ssh, reader=reader, baseline=baseline, branch=branch,
                        verifier=verifier)

    res = Response(task_id=task_id, worker=facts.host, want=list(c.want),
                   # 되읽지 않은 본문은 빈 글이다 — 가진 척하지 않는다
                   files=dict(c.files) if c.read else dict.fromkeys(c.want, "") if c.ok else {},
                   base_commit=base, epoch=epoch)
    # 🔴 **계측을 스풀까지 옮기고 집계 로그에 한 줄 남긴다** (`#387`).
    #    [중요] **성공·실패 갈래보다 위에 둔다** — 실패한 실행도 토큰은 태웠고, 갈래 안에
    #    두면 한쪽이 빠진다(그것이 이 일감의 증상이었다: 계측이 조용히 사라졌다).
    res.usage = dict(c.usage)
    res.notes.extend(c.notes)
    try:
        from . import usage as _U                            # noqa: PLC0415
        _m, _src = _MODE.current(mode)
        _rec = _U.record(paths.usage_log, c.usage, task_id=task_id, work_id=work_id,
                         worker=facts.host, mode=_m, rc=0 if c.ok else 1, seconds=c.seconds)
        if _rec.get("error"):
            # [중요] 조용히 넘기지 않는다 — 계측이 안 남는 것 자체가 이 일감의 증상이었다.
            res.notes.append(f"[주의] 계측 기록 실패 — {_rec['error']}")
            _log(f"[usage] [주의] {task_id} 기록 실패 — {_rec['error']}")
        else:
            _log(usage_line(task_id, _rec, _m, c.usage))
    except Exception as e:                                   # noqa: BLE001
        # [주의] 계측이 파이프라인을 죽이지 않는다 (원전도 `except: pass`). 사유는 남긴다.
        _log(f"[usage] [주의] {task_id} 계측 예외 — {type(e).__name__}: {e}")
    if c.ok:
        res.status = runner.DONE
        _log(f"[wcommit] {task_id} {c.summary}")
        if c.no_op:
            # 🔴 할 일이 없던 조각 — 원전 `ok_no_op`. **실패로 적지 않는다.**
            res.notes.append("[주의] 골조에 `[PSEUDO]` 가 0개였다 — 채울 본문이 없는 조각이다 "
                             "(커밋 없음이 정상)")
        # [중요] **커밋이 생겼으므로 제출한다** (원전 `submit_result` 자리)
        self_check = {}
        revalidation_note = ""
        if generation.get("needs_revalidation"):
            import hashlib
            from . import revalidation

            round_no = int(task.get("round") or 0)
            identity = dict(base_commit=base, round=round_no, files=dict(c.files) or c.head,
                            want=sorted(c.want))
            fingerprint = hashlib.sha256(json.dumps(
                identity, sort_keys=True, ensure_ascii=False,
                separators=(",", ":")).encode("utf-8")).hexdigest()
            metadata = dict(generation, work_id=work_id, task_id=task_id,
                            round=round_no, base_commit=base,
                            checkout_commit=checkout or base, branch=c.branch,
                            head_commit=c.head, want=list(c.want), files=dict(c.files))
            revalidation.mark(paths.root, "task", task_id, fingerprint=fingerprint,
                              metadata=metadata)
            self_check = dict(needs_revalidation=True, model=generation["model"],
                              provenance=generation["provenance"], fingerprint=fingerprint)
            revalidation_note = " · needs_revalidation=true " + json.dumps(
                self_check, ensure_ascii=False, sort_keys=True)
            res.notes.append("[주의] 로컬 생성 — " + revalidation_note)
        out = runner.Outcome(status=runner.DONE, branch=c.branch, head=c.head,
                             tail=(c.reason or "")[-2000:], self_check=self_check)
        try:
            runner.submit(task_id, out, epoch=epoch, worker_id=facts.host, api=api)
            if self_check:
                _notify_revalidation(work_id, task_id, self_check, api=api)
            # [중요] **제출에서 끝내지 않는다 — 조각의 끝은 여기다.** 커밋이 생겼고 층1 을
            #    통과했으므로 이 조각은 끝났다. verify 까지 내야 큐에서 terminal 이 되고,
            #    조각이 전부 terminal 이 돼야 `.33` 에 완료 공지가 나간다(정본 ⑹).
            #    [주의] 종전에는 이 판정이 「통합자」 안에 있었고 통합은 사람 승인을 기다렸다 —
            #    승인하라는 공지가 통합 뒤에 나오는 **교착**이었다(실측 2026-09-03 22:30).
            try:
                runner.verify(task_id, passed=True,
                              feedback=f"조각 작업 완료 — {c.branch} ← {c.head[:8]}. "
                                       f"[주의] 검증 아님: 통합 검사는 `.33` 이 서브 브랜치를 "
                                       f"전부 머지한 뒤 한 번 한다{revalidation_note}", api=api)
                _log(f"[wcommit] {task_id} 조각 종결 — 큐에 완료 기록 (검증은 `.33`)")
            except Exception as e:                           # noqa: BLE001
                # [중요] 조용히 넘기지 않는다 — 이 한 줄이 안 나가면 공지가 통째로 멈춘다.
                res.notes.append(f"[중요] 커밋·제출은 됐는데 판정(verify)이 실패했다 — "
                                 f"{type(e).__name__}: {e}. **공지가 안 나간다**")
                _log(f"[wcommit] [중요] {task_id} verify 실패 — {e} (공지가 막힌다)")
        except Exception as e:                               # noqa: BLE001
            # [주의] 제출 실패는 **커밋을 되돌리지 않는다** — 코드는 브랜치에 안전하게 있다.
            #    사유만 남긴다(사람이 재제출한다). 조용히 성공으로 접지 않는다.
            res.notes.append(f"[중요] 커밋은 됐는데 큐 제출이 실패했다 — {type(e).__name__}: {e}")
            _log(f"[wcommit] {task_id} 제출 실패 — {e}")
    else:
        notice_args = None
        res.status = runner.BLOCKED
        res.reason = c.summary
        res.notes.extend(f"[중요] {v}" for v in c.layer1_violations[:5])
        # [중요] **`c.notes` 를 흘리지 않는다** (`#391`) — 지휘자의 말이 여기 담겨 오고,
        #    이것이 task 레코드에 남아야 `.33` 과 다음 세션이 「왜 못 채웠나」를 안다.
        _log(f"[wcommit] {task_id} {c.summary}")
        # 🔴 **상한 있는 재시도** (`#388`, 원전 `_classify_verify_issues` 이식).
        #
        # [중요] **종전에는 여기서 곧바로 terminal `failed` 이었다.** 원전 독스트링이 그
        #    상태를 그대로 서술한다: *"이전엔 … 만나자마자 reject(=terminal failed) 로 즉시
        #    종료 → 워커가 feedback 받아 고칠 기회조차 없었음."* 원전은 2026-05-10 에 고쳤고
        #    우리는 그 고침 **이전** 상태를 이식했다. 배관(`needs_revision`)은 이미 있었는데
        #    **그것을 만드는 코드가 0건**이었다.
        #
        # [중요] **피드백을 실어 보내지 못하면 revise 로 보내지 않는다.** 피드백 없는 재시도는
        #    같은 실수를 반복할 뿐이라 상한만 태운다 — 그때는 종전대로 terminal 이다.
        #    (원전이 `_embed_feedback_in_worker_branch` 를 만든 이유가 정확히 그것이다.)
        issues = list(c.layer1_violations) or list(c.layer2_findings) or [c.summary]
        attempt = int(task.get("attempt_count") or 1)
        # 🔴 **환경이 죽었으면 재시도하지 않는다** (`#391` 완결 · 실측 2026-09-12).
        #    피드백을 실어 보내도 그 기계에서는 스킬조차 못 읽는다 — 상한만 태운다.
        #    판정 근거는 **지휘자가 자기 입으로 한 말**(`c.notes`)이고, 그것을 남기게 만든
        #    것이 `#391` 이다. 여기서 새 신호를 지어내지 않는다.
        # 🔴 **한도 소진은 조각을 죽이지 않는다 — 다른 워커에게 넘긴다** (사용자 지적
        #    2026-09-12). 환경 실패와 같은 부류(코드 실패가 아니고 재시도가 더 태운다)지만
        #    **처분이 다르다**: 그 기계만 못 하는 것이므로 `pending` 으로 되돌린다.
        #    큐가 그 동작을 이미 갖고 있다(`logic_lifecycle.py:196` — `quota_exhausted` 면
        #    `pending` 복귀 + 그 워커 **5시간 차단**). 🔴 그런데 **그 사유를 아무도 보내지
        #    않고 있었다** — 배관은 있고 만드는 코드가 0건이었다(`#388` 과 같은 병).
        from . import workmodel as WM
        decision = WM.decide_failure(task, issues=issues, notes=c.notes, summary=c.summary,
                                     stage=c.stage, layer2_failure=c.layer2_failure,
                                     refused=generation.get("refused") or "")
        # A chain with a format/fact/call/write failure is not a quota release
        # merely because another attempt's diagnostic contains quota words.
        # 🔴 #840 ② — 비교는 `wcommit.STAGE_LLM` 으로 한다. 종전 `"llm"` 은 wcommit 이 쓰는
        #    「본문 작성」과 달라 이 가드가 운영에서 한 번도 발동하지 않았다(검사는 "llm" 주입).
        if generation.get("attempts") and c.stage == wcommit.STAGE_LLM:
            decision = WM.FailureDecision(_RV.REJECT, WM.UNKNOWN,
                                           reason="cloud generation chain failed")
        verdict, fp = decision.verdict, decision.fingerprint
        auth_hit = decision.marker if decision.kind == WM.AUTH else ""
        quota_hit = decision.marker if decision.kind == WM.QUOTA else ""
        env_hit = decision.marker if decision.kind == WM.ENVIRONMENT else ""
        if auth_hit:
            auth_detail = decision.auth_detail
            res.reason = f"Claude 인증 확인 실패 @{facts.host}: {auth_detail}"
            res.notes.append(f"[중요] {res.reason} — 코드 실패가 아니다. 대기로 돌려 다른 워커에 맡긴다 "
                             f"(이 워커는 이 조각을 5시간 못 집는다)")
            _log(f"[auth] {task_id} {res.reason} — 대기로 돌리고 다른 워커에 맡긴다")
            notice_args = (task, auth_hit, res.reason, "auth")
        elif quota_hit:
            res.notes.append(
                f"🔴 [중요] **한도 소진이다 — 코드 실패가 아니다** (`{quota_hit}`). "
                f"재시도하지 않는다 — 한도는 **공용 자원**이라 다시 부르면 더 태운다. "
                f"이 조각은 `pending` 으로 돌아가고 이 워커는 5시간 차단된다(다른 워커가 집는다).")
            _log(f"[quota] {task_id} 🔴 한도 소진 ({quota_hit}) — pending 복귀, "
                 f"워커={facts.host} 5h 차단")
            notice_args = (task, quota_hit, c.summary, "quota")
        elif env_hit:
            res.notes.append(
                f"🔴 [중요] **실행 환경 실패다 — 코드 실패가 아니다** (`{env_hit}`). "
                f"재시도하지 않는다(attempt {attempt}) — 같은 기계에서 같은 이유로 죽는다. "
                f"이 워커의 실행 경로를 고쳐야 한다(`#401`: Windows 는 SSH 세션 0 에서 codex "
                f"샌드박스 자식이 죽는다 · 세션 1 경유면 산다).")
            _log(f"[env] {task_id} 🔴 실행 환경 실패 ({env_hit}) — 재시도 없이 종결, "
                 f"워커={task.get('assignee') or '?'}")
            # 🔴 **즉시 요청자에게 알린다** — 라운드 끝까지 기다리면 그동안 요청자는
            #    아무것도 못 듣는다(`#399` · 2026-09-12 소프트 프리징의 그 자리).
            notice_args = (task, env_hit, c.summary, "env")
        elif decision.kind == WM.REFUSED:                    # `#1386` — 티켓대로는 할 수 없다
            res.reason = decision.reason
            _log(f"[ticket] {task_id} 재시도 없이 멈춘다 — {decision.reason}")
        elif decision.kind == WM.SKELETON:
            res.notes.append(f"[중요] 골조 결함 의심 — {decision.reason} · 골조 변경 결정 필요")
        # 검증 인프라·판정 계약 실패는 작성 코드를 다시 사도 고쳐지지 않는다.
        if c.layer2_failure:
            res.notes.append(f"[중요] 층2 검증 불가({c.layer2_failure}) — 코드 재작성 재시도 제외")
        # 🔴 `#821` (사용자 결정 2026-10-13) — **마스터 검증 인프라 오동작이면 표지만 남긴다.**
        #    상태는 `failed` 그대로, 다른 조각은 멈추지 않는다. 큐가 즉시 통보(`#780`)를 생략하고
        #    라운드를 반려로 만들지 않으며, 라운드 공지가 따로 적는다. 산출물은 스풀에 남는다.
        infra_undecided = decision.kind == WM.VERIFICATION
        if infra_undecided:
            infra_reason = f"인프라 서버 오동작 — 판단 불가 ({c.layer2_failure})"
            res.notes.append(f"[중요] {infra_reason} — 표지(infra_undecided)만 남긴다 (#821)")
            _log(f"[layer2] {task_id} 인프라 판단 불가 — 표지만 남기고 계속 (#821)")
        # [DOC] 🔴 `#615` (가) — **직전 시도와 출력이 같으면 재시도는 무의미하다.** 판정 순서는
        #    한도 → 환경 → **출력 반복** → `classify` 다(앞 두 갈래는 처분이 달라 먼저 본다).
        #    지문은 지휘자의 말(`c.notes`)로 만들고, 직전 지문은 `task["last_feedback"]` 에 있다
        #    (`revise.tag_detail` 이 앞서 실어 둔 것). 출력이 비면 지문이 없어 이 갈래를 타지 않는다.
        repeat_hit = decision.kind == WM.REPEAT
        if repeat_hit:
            res.notes.append(f"🔴 [중요] 직전 시도와 출력이 같다(fp={fp}) — 재시도 무의미, 종결")
            _log(f"[repeat] {task_id} 🔴 직전 시도와 출력이 같다(fp={fp}) — 재시도 없이 종결")
        # 🔴 #840 ② — 형식(층1)·사실(층2)에 진 클라우드를 누적 표지로 남긴다. 다음 재시도는
        #    `last_feedback` 에서 이것을 읽어 그 클라우드를 빼고 다른 클라우드로만 쓴다.
        #    [주의] 층2 **검증 불가**(`layer2_failure`)는 작성자 탓이 아니다 — 더하지 않는다.
        lane_failures = list(generation.get("prior_failures") or [])
        if generation.get("model") and not c.layer2_failure and c.stage in ("층1", "층2"):
            kind = "format" if c.stage == "층1" else "facts"
            lane_failures = _LP.add_lane_failure(lane_failures, generation["model"], kind)
            _log(f"[lane] {task_id} {generation['model']} 이 {c.stage} 에서 졌다 — 다음 재시도는 "
                 f"이 클라우드를 뺀다 (#840 ② · 누적 {_LP.format_lane_failures(lane_failures)})")
        lane_tag = _LP.format_lane_failures(lane_failures)
        if lane_tag:
            res.notes.append(f"[주의] 형식·사실 검사에 진 클라우드 {lane_tag} — 재시도는 다른 클라우드로만 (#840 ②)")
        r_result = r_base = ""
        if verdict == _RV.REVISE and ticket:
            r_result = _RV.REVISE
            _log(f"[ticket] {task_id} {attempt}/{_RV.MAX_ATTEMPTS} — 사유를 티켓에 적고 다시 맡긴다")
        elif verdict == _RV.REVISE:
            try:
                emb = _RV.embed(paths, work_id, task_id, issues=issues, attempt=attempt + 1,
                                targets=c.want, round_no=int(task.get("round") or 0), logf=_log)
            except Exception as e:                           # noqa: BLE001
                emb = _RV.Embedded(task_id=task_id, error=f"{type(e).__name__}: {e}")
            if emb.ok:
                r_result, r_base = _RV.REVISE, emb.head
                res.notes.append(f"[주의] 검증이 막았지만 **고칠 수 있는 실패**다 — "
                                 f"attempt {attempt}/{_RV.MAX_ATTEMPTS} · 피드백을 "
                                 f"{emb.branch} 에 실었다({emb.head[:8]})")
                _log(f"[revise] {task_id} {attempt}/{_RV.MAX_ATTEMPTS} — 재시도로 보낸다")
            else:
                # [주의] 조용히 접지 않는다 — 왜 revise 로 못 갔는지 남긴다.
                res.notes.append(f"[중요] 재시도로 보내려 했으나 피드백을 못 실었다 — "
                                 f"{emb.error} · terminal 로 종결한다")
                _log(f"[revise] [중요] {task_id} 피드백 실패 — {emb.error}")
        elif decision.kind == WM.CAP:
            res.notes.append(f"[중요] 재시도 상한 — attempt {attempt} ≥ {_RV.MAX_ATTEMPTS}, "
                             f"종결한다(원전 `reject`)")
            _log(f"[revise] {task_id} 상한 도달 attempt={attempt} → 종결")
        try:
            # [중요] 사유가 처분을 정한다 — `quota_exhausted`·`auth_failed` 는 큐가 **pending 복귀**로 받는다
            _reason = ("quota_exhausted" if quota_hit else
                       "auth_failed" if auth_hit else
                       infra_reason if infra_undecided else runner.BLOCKED)
            _detail = res.reason if auth_hit else c.summary
            if lane_tag:                                     # 앞 600자 안에 들도록 맨 앞에
                _detail = f"{lane_tag} {_detail}"
            _told = WM.failure_detail(_detail, decision.kind, fp)
            if decision.kind != WM.REFUSED:                  # 워커가 보고할 때 큐가 이미 닫았다
                _got = runner.submit_fail(task_id, _reason, ticket_run.feedback(_told, issues) if ticket else _told,
                                   epoch=epoch, worker_id=facts.host, api=api,
                                   result=r_result, new_base_commit=r_base,
                                   infra_undecided=infra_undecided)
                res.released = bool(auth_hit and (_got or {}).get("released"))
        except Exception as e:                               # noqa: BLE001
            res.notes.append(f"[주의] 반납도 실패했다 — {type(e).__name__}: {e}")
        if notice_args:
            n_task, n_marker, n_summary, n_kind = notice_args
            _notify_blocked(task_id, n_task, n_marker, n_summary, kind=n_kind, api=api)
    if ticket:
        ticket_run.sync(api, task_id, log=_log)
    return res


def run_many(paths, *, limit: int = 4, facts=None, project: str = "", api=runner._api,
             clean=runner.AUTO, parallel: bool = True, work_id: str = "",
             runner_=None, reader=None, ssh=None, mode: str = "",
             timeout: int = runner.DEFAULT_TIMEOUT) -> Handoff:
    """큐에서 최대 `limit` 건을 집어 추론시키고, **인계 묶음**을 돌려준다 (소 1.3.1).

    [중요] **워커가 빌 때만 집는다.** 집어놓고 못 돌리는 것이 가장 나쁘다 — `run_once` 가 이미
    같은 규칙이다(리스가 1200초 붙잡히고 사람은 *"왜 아무것도 안 도나"* 를 본다).

    🔴 [중요] **병렬이 기본값이다** (사용자 확정 2026-09-03). 정본 ⑸: *"작업을 전달받은
    **워커들은** … **각각** 지정된 서브 브랜치에 커밋하고 작업을 마치고 **다음 작업을
    요청**한다"* — 복수 워커가 동시에 돌고 각자 끝나면 다음을 집는 것이 그 문장이고,
    **클래스 단위로 쪼개는 이유가 그것**이다(`#343` 「클래스 단위 조각은 독립」).
    [주의] 종전 기본값은 `False` 였고 근거가 *"워커 2대 = 12% 빠르고 90% 비쌌다"*(실측
    2026-08-09)였다. **비용은 사용자가 판단할 것이고 내가 기본값으로 정할 것이 아니다** —
    직렬로 두면 조각을 쪼갠 값이 사라진다. 끄려면 호출자가 `parallel=False` 를 명시한다.

    [중요] **실패한 태스크의 후속(`depends_on`)은 파견하지 않는다.** 큐는 `failed` 를 의존 해소로
    **센다**(`logic_claim.py`: *"failed 도 dependents 차단 X — 영원 block 방지"*). 그 선택은
    큐 입장에서 맞지만, 뎁스 분할(`X.d1`→`X.d2`)에서는 앞 단계 없이 뒷 단계를 추론하면
    **헛일이 확실하다.** 이번 실행에서 실패한 것을 마스터가 기억해 막는다.
    """
    # 🔴 **claim 앞에서 할 일 없는 조각을 걷어낸다** (사용자 결정 ⓑ, 2026-09-04).
    #    [중요] 워커 유무보다 **먼저** 한다 — 이것은 큐 정리이지 파견이 아니고, 걷어낸 결과로
    #    남은 조각이 0이면 work 이 그 자리에서 terminal 이 돼 완료 공지가 나가야 한다.
    if work_id:
        try:
            prescreen_nowork(paths, work_id, api=api)
        except Exception as e:                               # noqa: BLE001
            # [주의] 사전 훑기 실패가 파견을 막지 않는다 — 사유만 남긴다.
            _log(f"[nowork] [주의] {work_id} 사전 훑기 예외 — {type(e).__name__}: {e}")
    if facts is None:
        facts = [bundle.probe(h, u, p, d, r, dp)
                 for h, u, p, d, r, dp in bundle.workshops(project or paths.name)]
    if clean == runner.AUTO:
        clean = runner.cleanliness(project or paths.name)

    hand = Handoff(work_id=work_id)
    # `#1372` — 다른 작업(웨이파인더 노드·다른 조각)이 쓰는 워커를 먼저 뺀다. 장부를 못 읽으면 집지 않는다.
    try:
        facts, reserved = _WR.available(facts)
    except (_WR.issue_lock.IssueLockError, OSError) as e:
        hand.note = f"[중요] 워커 예약 장부를 읽을 수 없어 파견을 멈췄다 — {e}"
        _log(hand.note)
        return hand
    workers, rejected = _free_workers(facts, clean=clean)
    # `#1435` — 로그인이 풀린 워커에는 맡기지 않는다. 주입 실행기는 `run_worker` 와 같이 확인하지 않는다.
    if runner_ is None:
        from . import conductor_auth                         # noqa: PLC0415
        workers, hand.logged_out = conductor_auth.split_by_login(workers, _MODE.current(mode)[0], logf=_log)
    hand.workers = len(workers)
    rejected = reserved + rejected + hand.logged_out
    # [중요] `#318` 완료 조건 5 — 회수돼 돌아온 태스크를 **집었다는 사실**을 보고에 남긴다.
    #    claim 이 그것을 집으면서 `worker_id` 를 갱신하고 `epoch` 를 올린다(= 재파견이다).
    #    말하지 않으면 「처음 파견」과 「재파견」이 구분되지 않는다.
    try:
        _w = runner.waiting_summary(project or paths.name, api=api)
        if _w["reclaimed"]:
            hand.note = (f"[주의] 회수된 태스크 {_w['reclaimed']}건이 대기 중이다 — "
                         f"이번 파견이 그것을 다시 민다")
    except Exception:                                        # noqa: BLE001
        pass
    if not workers:
        hand.note = ("[중요] 파견할 워커가 없어 claim 조차 하지 않았다 — "
                     + ("; ".join(f"{h}: {r}" for h, r in rejected) or "후보 자체가 없다"))
        return hand
    spare: list = []
    if not parallel:
        workers, spare = workers[:1], workers[1:]     # `#1372` — 먼저 잡힌 워커면 다음으로 간다
        hand.note = ("[주의] **직렬로 돌렸다 — 호출자가 `parallel=False` 를 명시했다.** "
                     "기본값은 병렬이다(정본 ⑸, 사용자 확정 2026-09-03).")
    elif len(workers) == 1:
        # [중요] **워커가 하나면 병렬이라도 실제로는 직렬이다** — 그 사실을 숨기지 않는다.
        #    「병렬로 켰다」와 「병렬로 돌았다」는 다르고, 뒤엣것만 실측이다.
        hand.note = (f"[주의] 병렬이지만 **파견 가능한 워커가 1대**라 실제로는 직렬로 돈다"
                     + (f" — 제외: {'; '.join(f'{h}: {r}' for h, r in rejected)}"
                        if rejected else ""))

    lock = threading.Lock()
    state = {"taken": 0, "failed": set(), "stop": False,
             # [중요] `#342` — 빈손인 워커를 센다. 전원이 빈손일 때만 「큐가 비었다」다.
             "idle": set(), "workers": len(workers), "contended": [],
             # `#1435` — 이번 바퀴에 로그인 문제로 돌아온 조각 · 그래서 이번 파견에서 뺀 워커
             "limit": limit, "released": [], "dropped": set(), "broken": False}

    def step(f, hold) -> bool:
        """예약한 워커로 하나 집어 처리한다. 더 집을 것이 없으면 False."""
        with lock:
            if state["stop"] or state["taken"] >= state["limit"]:
                return False
            state["taken"] += 1
            order = state["taken"]
        task = runner.claim(f.host, f.capabilities, work_id=work_id, api=api)
        if not task:
            # [중요] **빈 claim 은 「큐가 비었다」가 아니다** (`#342`, 실측 2026-08-30).
            #    능력 라우팅이 있으면 *"나에게 줄 게 없다"* 일 수 있다. 실측: `.43`(ue5 없음)
            #    이 `requires=[ue5]` 태스크 4건 앞에서 즉시 빈 값을 받았고, 그것을 「큐가
            #    비었다」로 읽어 **`.2` 까지 세웠다** — 첫 조각만 돌고 나머지 3건이 남았다.
            #    그래서 **자기 루프만** 끝내고, 모두가 빈손일 때만 전체를 세운다.
            with lock:
                state["taken"] -= 1
                state["idle"].add(f.host)
                if len(state["idle"]) >= state["workers"]:
                    state["stop"] = True    # 전원이 빈손 — 그때가 「큐가 비었다」
            return False
        task_id = str(task.get("task_id") or task.get("id") or "")
        deps = list(task.get("depends_on") or [])
        with lock:
            blocked = [d for d in deps if d in state["failed"]]
        if blocked:
            # [중요] 앞 단계가 이번에 실패했다. 추론해도 헛일이므로 **파견하지 않고 반납한다.**
            why = f"선행 {', '.join(blocked)} 이 이번 실행에서 실패했다"
            try:
                # [중요] `#318` — 반납도 신원·epoch 게이트를 통과해야 한다. 이 태스크는
                #    방금 `f.host` 로 claim 했으므로 그것이 소유자다.
                runner.submit_fail(task_id, "선행 실패", why, api=api,
                                   epoch=task.get("epoch"), worker_id=f.host)
            except runner.QueueError as e:
                why += f" · [중요] 반납 실패({e}) — 리스 만료까지 붙잡힌다"
            with lock:
                hand.skipped.append((task_id, why))
                state["failed"].add(task_id)
            return True
        try:
            hold.took(task)
            res = dispatch_task(paths, f, task, api=api, work_id=work_id, order=order,
                               runner_=runner_, reader=reader, ssh=ssh,
                               timeout=timeout, mode=mode, watch=hold.watch())
        except Exception as e:                       # noqa: BLE001
            # [중요] 집은 태스크를 붙잡은 채 죽지 않는다. 반납이 실패해도 사유를 남긴다.
            res = Response(task_id=task_id, worker=f.host,
                           reason=f"{type(e).__name__}: {e}")
            try:
                runner.submit_fail(task_id, "파견 실패", res.reason, api=api,
                                   epoch=task.get("epoch"), worker_id=f.host)
            except Exception as e2:                  # noqa: BLE001
                res.reason += f" · [중요] 반납 실패({e2}) — 리스 만료까지 붙잡힌다"
        with lock:
            if getattr(res, "released", False):          # `#1435` — 실패가 아니다. 다른 워커가 다시 집는다
                hand.skipped.append((task_id, f"{res.reason} — 대기로 돌려 다른 워커에 맡긴다"))
                state["limit"] += 1
                state["workers"] -= 1
                state["released"].append(task_id)
                state["dropped"].add(f.host)
                return False
            hand.items.append((order, res))
            if not res.ok:
                state["failed"].add(task_id)
        return True

    def loop(f) -> bool:
        """그 워커로 집을 수 있는 만큼 돈다. 다른 작업이 먼저 잡았으면 False (`#1372`)."""
        more = True
        while more and not state["stop"] and state["taken"] < state["limit"]:
            try:
                hold = _WR.reserve(f, project=paths.name, work_id=work_id)
            except (_WR.issue_lock.IssueLockError, OSError) as e:
                with lock:
                    state["stop"] = state["broken"] = True
                    hand.note = f"[중요] 워커 예약 장부 오류로 파견을 멈췄다 — {e}"
                _log(hand.note)
                return True
            if hold is None:
                with lock:
                    state["workers"] -= 1
                    state["contended"].append(f.host)
                return False
            try:
                more = step(f, hold)
            finally:
                hold.finish()
        return True

    one = len(workers) == 1

    def run_pass(pool) -> None:
        if one or len(pool) == 1:
            for f in pool:
                if loop(f):
                    break
            return
        threads = [threading.Thread(target=loop, args=(f,), daemon=True) for f in pool]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    pool = workers + spare
    run_pass(pool)
    # `#1435` — 남은 워커로 한 바퀴 더 도는 경우 둘이다.
    #   ① 조각이 대기로 돌아왔다. 다른 워커는 이미 빈손으로 끝났을 수 있다. 돌려준 워커는 빠진다.
    #   ② 자리가 남았는데 큐에 묻지 못한 워커가 있다. 앞 워커가 묻는 동안 자리가 찼다고 보고 물러났고,
    #      앞 워커는 빈손이었다(그 조각을 5시간 못 집는 워커면 늘 그렇다). 바퀴마다 빈손이 늘어 끝난다.
    while not state["broken"]:
        if state["released"]:
            pool = again = [f for f in pool if f.host not in state["dropped"]]
            state.update(released=[], idle=set(), workers=1 if one else len(pool))
        elif not one and state["taken"] < state["limit"]:
            asked = state["idle"] | state["dropped"] | set(state["contended"])
            again = [f for f in pool if f.host not in asked]
        else:
            again = []
        if not again:
            break
        state["stop"] = False
        run_pass(again)
    if state["contended"] and not hand.items:
        hand.note = (f"[주의] {', '.join(state['contended'])} 를 다른 작업이 먼저 예약해 물러났다 — "
                     f"조각은 대기로 남고 따라잡기 타이머가 다시 파견한다")
    return hand


# [중요] **pull 회수 절(`#204` 2단계)은 걷었다** (2026-09-02). 판정 기준이 매니페스트 blob
#    sha 였고 그 문서가 없어졌으며, `#320` 이 상주를 걷은 뒤로는 **쓰는 주체가 없어 언제나
#    「결과 미도착」**이었다. 정본 ⑸ 는 워커가 커밋하므로 회수 자리가 `wcommit` 이다.


# ── CLI ──────────────────────────────────────────────────────────────────────────
#
#   python -m master.work.infer probe   [프로젝트]         누가 파견 가능한가 (큐 무접촉)
#   python -m master.work.infer run     [프로젝트] [N]     최대 N건 추론 (직렬)
#   python -m master.work.infer run-p   [프로젝트] [N]     [중요] 병렬 — 사람이 켠다
#   python -m master.work.infer spool   [프로젝트] [work]  스풀에 무엇이 있나
#
# [중요] 데몬으로 만들지 않는다(§5.5.4). 상주가 필요하면 systemd timer 로 `run` 을 부른다.

def _cli_spool(paths, work_id: str) -> int:
    d = spool_dir(paths, work_id)
    if not d.is_dir():
        print(f"스풀이 없다: {d}")
        return 0
    recs = sorted(d.glob(f"*{SPOOL_SUFFIX}"))
    print(f"스풀 {d} — {len(recs)}건")
    for p in recs:
        rec = json.loads(p.read_text(encoding="utf-8"))
        n = len(rec.get("files") or {})
        mark = "[완료]" if rec.get("status") == runner.DONE and n else "[중요]"
        print(f"  {mark} [{rec.get('order', 0)}] {rec.get('task_id')} · 파일 {n} · "
              f"기준 {(rec.get('base_commit') or '?')[:8]} · {rec.get('at', '')}"
              + (f" · {rec.get('reason')}" if rec.get("reason") else ""))
    return 0


def main(argv) -> int:
    from ..context_search.paths import resolve
    cmd = (argv[0] if argv else "probe").strip()
    project = argv[1] if len(argv) > 1 else ""
    paths = resolve(project)

    if cmd == "spool":
        return _cli_spool(paths, argv[2] if len(argv) > 2 else "")

    facts = [bundle.probe(h, u, p, d, r, dp) for h, u, p, d, r, dp in bundle.workshops(paths.name)]
    if cmd == "probe":
        free, reserved = _WR.split(facts, logf=lambda _m: None)      # `#1372` — 장부만 읽는다
        workers, rejected = _free_workers(free, clean=runner.cleanliness(paths.name))
        rejected = reserved + rejected
        print(f"프로젝트 {paths.name}")
        for f in facts:
            print("  " + f.summary)
        print(f"추론 가능: {', '.join(f.host for f in workers) or '[중요] 없다'}")
        for h, r in rejected:
            print(f"  제외 {h}: {r}")
        # [중요] `#318` 완료 조건 5 — **집히기를 기다리는 것을 보여 준다.** `reclaim` 이 되돌린
        #    태스크는 push 모델에서 **집을 주체가 없어** 마스터가 다시 밀어야 하고, 상주가
        #    철거된 지금(`#320`) 그 루프는 사람이 시작한다. 안 보이면 조용히 멈춘다.
        w = runner.waiting_summary(paths.name)
        if w["pending"] or w["stuck"]:
            print(f"\n대기: pending {w['pending']} · stuck {w['stuck']}"
                  + (f" · [주의] 회수된 것 {w['reclaimed']}건 — `infer run` 이 다시 민다"
                     if w["reclaimed"] else ""))
            for ln in w["lines"][:10]:
                print("  " + ln)
            if w["stuck"]:
                print("  [중요] `stuck` 은 재파견 대상이 아니다 — 회수 3회 초과로 큐가 손들었다. "
                      "사람이 볼 것")
        else:
            for ln in w["lines"]:
                print("  " + ln)
        return 0
    if cmd in ("run", "run-p"):
        n = int(argv[2]) if len(argv) > 2 else 4
        hand = run_many(paths, limit=n, facts=facts, parallel=(cmd == "run-p"))
        print(hand.summary())
        return 0
    print(__doc__.split("## ")[0])
    print("  probe | run | run-p | spool")
    return 2


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
