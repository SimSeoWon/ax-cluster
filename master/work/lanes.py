"""본문 작성 **레인** — 🔴 정본 ⑸ *"제미나이·로컬 LLM 까지 써서"* (사용자 확정 2026-09-02).

## [중요] 왜 필요했나 — 한도 하나로 라운드가 죽었다

`infer_command` 가 `claude -p` **하드코딩**이었다(`#346`). 실측 2026-09-04 00:16: 워커 계정이
`429 You've hit your session limit` 을 맞자 **4조각 중 3이 동시에 죽고** 라운드가 02:30 까지
보류됐다. 배달되는 작업장 문서는 *"대량 생성은 로컬 LLM/`agy` 에 위임하고 너는 검증한다"*
(`client/bundle.py:721`)고 지시하는데 **코드는 그 위임을 못 했다** — `#297` 부류다.

## [중요] 레인 규약은 새로 만들지 않았다 — `ontology/synth.generate` 가 이미 그것이다

    `claude[:모델]` · `agy`  →  마스터의 상용 CLI (`layer2_verify.call_*`)
    그 밖(모델 이름)          →  브로커(8102) → 그 모델을 상주한 노드

## #840 순서: agy → codex → claude → 로컬

Claude는 앞 두 클라우드가 모두 한도 소진일 때만, 로컬은 세 클라우드가 모두
한도 소진일 때만 호출한다. 형식·사실·일반 호출 실패는 한도 소진으로 취급하지 않는다.
로컬 채택은 재검증 표지와 실제 시도 이력을 남긴다. 쓰기 실패는 즉시 중단한다.
원격 워커의 codex/claude 지휘자 모드는 이 텍스트 작성 체인과 별개다.

실측(같은 골조 · 같은 프롬프트 · 같은 판정 = 층1):

    agy (제미나이)            58.5초   파일 2/2   `[PSEUDO]` 0   층1 통과
    로컬 qwen2.5-coder:14b   117.6초   파일 2/2   `[PSEUDO]` 0   층1 통과  (`.43`)
    claude (워커)          90~154초   파일 2/2        —          오늘 429 로 3조각 사망

[중요] 위 측정은 과거 비교 기록이며 현재 폴백의 근거는 #840의 한도 정책이다.

## [중요] 구조가 하나 바뀐다 — 마스터가 쓰고, 워커로 써 넣는다

    종전   워커의 `claude -p` 가 **자기 체크아웃 파일을 직접 읽고 고친다**
    레인   `agy`·브로커는 **마스터에서** 돌고 텍스트를 돌려준다
           → 결과를 워커 파일로 **써 넣는 단계**가 필요하다 (`bundle._remote_write`,
             scp + sha256 대조 — 조용한 배달 사고를 두 번 잡은 그 함수)

그 뒤는 `wcommit` 의 기존 경로가 그대로 돈다: **되읽기 → 층1 → 커밋 → 조각 종결.**
[중요] 즉 게이트는 하나도 안 줄었다 — 되읽기가 디스크 상태로 판정하므로, 누가 썼든 같은
검사를 받는다.

## [주의] 실측으로 드러난 프롬프트 함정

로컬 모델은 지시에 *"Output BOTH files"* 가 **없으면 `.h` 를 빼먹는다**(`.2` 실측: 파일 1/2).
그 줄이 있는 판(`.43`)은 2/2 였다. 그래서 지시문에 고정한다. 마크다운 펜스도 로컬 14b 의
알려진 결함이라(`skeleton.py` 머리말) `strip_fence` 로 걷는다.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..client import bundle

# #840: ordering is fixed; llm_policy.eligible enforces quota prerequisites.
DEFAULT_LANES = ("agy", "codex", "claude", "qwen2.5-coder:14b")

# A single explicitly selected cloud lane is also supported.
LANE_CLAUDE = "claude"

INSTRUCTION = (
    "You are implementing UE5 C++ from a skeleton. The skeleton comments are your spec.\n"
    "\n"
    "RULES:\n"
    "- Fill in every [PSEUDO] marker and DELETE that marker line.\n"
    "- Keep [DOC]/[STATE]/[BIND]/[REPLICATED] comments verbatim.\n"
    "- Do NOT change any declaration in the header - it is a frozen contract.\n"
    "- Do NOT leave empty function bodies. Non-void functions must return something.\n"
    "- Output EVERY file listed below, each block starting with a line: === FILE: <path> ===\n"
    "- Output nothing else. No prose, no markdown fences.\n"
)


# 🔴 `#695` P4 — `kind: code` 의 `.py` 조각. [중요] 규칙은 **층1 Python 판이 실제로 재는 것**과
#    맞춘다(`pyskel`): 마커 줄 삭제 · 스텁(`raise NotImplementedError`) 교체 · 이름/인자/반환 동결.
#    [중요] 금지를 명시한다 — 「할 수 있다」 정보는 「해라」로 읽힌다(2026-09-13 워커가 스스로
#    UE5 빌드를 돌렸다). Kimodo 는 서버(WebUI)를 띄우는 프로젝트라 그 금지가 특히 필요하다.
INSTRUCTION_PY = (
    "You are implementing Python from a skeleton. The skeleton comments are your spec.\n"
    "\n"
    "RULES:\n"
    "- Fill in every '# [PSEUDO]' marker and DELETE that marker line.\n"
    "- Replace the 'raise NotImplementedError' placeholder of every function you fill.\n"
    "- Keep '# [DOC]' comments verbatim.\n"
    "- Do NOT rename or re-sign any function, method or class: names, parameters, defaults and\n"
    "  return annotations are a frozen contract. You MAY add new private helper functions.\n"
    "- Do NOT add new third-party imports. Use the standard library or modules the file\n"
    "  already imports.\n"
    "- Style: write the code you add in PEP 8 style and any docstring you add in PEP 257\n"
    "  style. Apply this only to lines you write - do not reformat existing code, and keep\n"
    "  the file's existing line length.\n"
    "- Do NOT start servers, run the program, or run tests.\n"
    "- Output EVERY file listed below, each block starting with a line: === FILE: <path> ===\n"
    "- Output nothing else. No prose, no markdown fences.\n"
)


def instruction_for(files) -> str:
    """조각 파일로 지시문을 고른다. **전부 `.py` 면 Python 판**, 하나도 없으면 UE 판.

    [중요] 섞이면 거절한다 — 한 지시문이 두 언어의 규칙을 동시에 말하면 모델이 둘 다 어긴다.
    `kind: code` 는 등재에서 `.py` 밖을 막으므로(`profile.target_violations`) 정상 경로에선
    섞이지 않는다. 여기는 그물이다.
    """
    names = [str(f).lower() for f in (files or [])]
    py = [n for n in names if n.endswith(".py")]
    if py and len(py) != len(names):
        raise LaneError("`.py` 와 다른 언어가 한 조각에 섞였다 — 지시문을 고를 수 없다: "
                        + ", ".join(sorted(files)))
    return INSTRUCTION_PY if py else INSTRUCTION


class LaneError(RuntimeError):
    """레인 자체가 불가능하다 — 정책이 허용하는 다음 클라우드로 넘긴다."""


@dataclass
class LaneRun:
    """한 레인 시도의 결과. [중요] **모르는 것을 성공으로 접지 않는다.**"""
    lane: str = ""
    ok: bool = False
    seconds: float = 0.0
    chars: int = 0
    files: dict = field(default_factory=dict)     # {경로: 본문}
    missing: list = field(default_factory=list)
    reason: str = ""
    failure_kind: str = ""
    needs_revalidation: bool = False
    provenance: list = field(default_factory=list)
    # 🔴 **토큰 계측** (사용자 결정 2026-09-05) — 「위임하면 클로드 토큰이 주는가」는
    #    추정으로 답할 수 없다. 레인마다 실제로 쓴 것을 남긴다.
    #    [중요] 못 읽으면 **None** 이다 — 0 으로 적으면 「안 썼다」로 읽힌다.
    usage: object = None

    @property
    def summary(self) -> str:
        if self.ok:
            base = (f"[완료] {self.lane} · {self.seconds:.0f}초 · 파일 {len(self.files)}"
                    f" · {self.chars:,}자")
        else:
            base = f"[중요] {self.lane}"
            if self.reason:
                base += f" — {self.reason}"
            if self.missing:
                base += f" · 빠진 파일 {len(self.missing)}: {', '.join(self.missing[:3])}"
        # 🔴 **토큰을 요약에 싣는다** — 이 줄이 곧 계측 기록이다(파견 로그가 정본).
        #    [중요] 미상은 **미상이라고 적는다** — 안 적으면 0 처럼 읽힌다.
        if self.usage is not None:
            if getattr(self.usage, "known", False):
                base += " · " + self.usage.summary()
            elif getattr(self.usage, "note", ""):
                base += f" · [주의] 토큰 미상({self.usage.note})"
        return base


INSTRUCTION_TICKET = (
    "You are carrying out the work ticket below. The ticket is your spec.\n"
    "\n"
    "RULES:\n"
    "- Do every item under '## 작업 항목', in the order given under '## 지킬 것' when it gives one.\n"
    "- Create a file that is listed but does not exist yet.\n"
    "- Apart from what the items ask for, keep existing code unchanged: do NOT rename or re-sign anything.\n"
    "- Do NOT add new third-party imports.\n"
    "- Python: write the code you add in PEP 8 style and any docstring you add in PEP 257 style.\n"
    "- Output the COMPLETE content of EVERY file listed below, each block starting with a line: === FILE: <path> ===\n"
    "- Output nothing else. No prose, no markdown fences.\n"
)


def build_prompt(skeleton: dict, note: str = "", ticket: str = "") -> str:
    """`{경로: 골조 본문}` → 프롬프트. [중요] 골조 주석이 지시서다(매니페스트 없음).

    `note` (`#1133`) — 대상 파일의 확정 H 사실 블록(`health_warnings.lane_note`). 비면 글자가 종전 그대로다.
    `ticket` (`#1386`) — 하위 티켓 본문. 있으면 골조 주석이 아니라 이것이 지시서이고, 빈 파일은 새로 만들 파일이다.
    """
    if not skeleton:
        raise LaneError("골조가 비었다 — 무엇을 채울지 모른다")
    parts = ([INSTRUCTION_TICKET, "=== TICKET ===", ticket, "=== END OF TICKET ===", ""] if ticket
             else [instruction_for(skeleton)])
    parts += ["Files to implement: " + ", ".join(sorted(skeleton)), ""]
    for rel in sorted(skeleton):
        new = "(this file does not exist yet)" if ticket and not skeleton[rel] else skeleton[rel]
        parts += [f"=== FILE: {rel} ===", new, ""]
    if note:
        parts += [note, ""]
    return "\n".join(parts)


def parse_blocks(out: str, want) -> tuple:
    """`=== FILE: … ===` 블록을 가른다. `(파일, 빠진 것)`. **펜스는 걷는다.**"""
    from .generate import strip_fence

    want = list(want or [])
    files, cur, buf = {}, None, []
    for ln in (out or "").splitlines():
        s = ln.strip()
        if s.startswith("=== FILE:") and s.endswith("==="):
            if cur:
                files[cur] = "\n".join(buf)
            cur, buf = s[len("=== FILE:"):-3].strip(), []
        elif cur is not None:
            buf.append(ln)
    if cur:
        files[cur] = "\n".join(buf)
    got = {}
    for k, v in files.items():
        if k in want:
            code, _ = strip_fence(v.strip())
            code = code.strip()
            if code:
                got[k] = code + "\n"
    return got, [w for w in want if w not in got]


def run_one(skeleton: dict, lane: str, *, broker: str = "", num_ctx: int = 16384,
            timeout: int = 900, generator=None, note: str = "", ticket: str = "") -> LaneRun:
    """레인 하나로 본문을 받는다. **파일을 쓰지 않는다** — 텍스트만 돌려준다.

    `generator` 는 테스트 주입 자리다(`(prompt, lane) -> str`). 기본은 `synth.generate` —
    **레인 규약을 두 벌 두지 않는다**(그렇게 갈린 자리가 이 저장소에 이미 있었다).
    """
    import time

    r = LaneRun(lane=lane)
    try:
        prompt = build_prompt(skeleton, note, ticket)
    except LaneError as e:
        r.reason = str(e)
        r.failure_kind = "format"
        return r
    t0 = time.time()
    try:
        if generator is not None:
            out = generator(prompt, lane)
        else:
            # 🔴 **CLI 레인은 계측 경로로 부른다** — 같은 호출에서 본문과 토큰이 함께 온다
            #    (`claude`/`agy` 는 `--output-format json`, `codex` 는 출력의 `tokens used`).
            #    [주의] 로컬 모델은 브로커가 답하므로 종전 경로 그대로다 — 그쪽 토큰은 미상이다.
            from . import usage as U
            if U.is_cli_lane(lane):
                call = U.call(lane, prompt, timeout=timeout)
                if call.error:
                    raise LaneError(call.error)
                out, r.usage = call.text, call.usage
            else:
                from ..ontology import synth
                from .generate import DEFAULT_BROKER
                out = synth.generate(prompt, lane, broker=broker or DEFAULT_BROKER,
                                     num_ctx=num_ctx, timeout=timeout)
    except Exception as e:                                   # noqa: BLE001
        from .llm_policy import classify_failure
        r.seconds = time.time() - t0
        r.reason = f"{type(e).__name__}: {e}"
        # Only invocation errors carry quota evidence. Model text is never inspected.
        r.failure_kind = classify_failure(str(e))
        return r
    r.seconds = time.time() - t0
    r.chars = len(out or "")
    r.files, r.missing = parse_blocks(out, skeleton.keys())
    if not r.files:
        r.reason = "`=== FILE:` 블록을 못 읽었다 (형식 미준수)"
        r.failure_kind = "format"
        return r
    if r.missing:
        r.reason = "일부 파일이 안 왔다"
        r.failure_kind = "format"
        return r
    r.ok = True
    return r


def write_back(facts, files: dict, *, writer=None) -> list:
    """받은 본문을 **워커 체크아웃에** 쓴다. `[사유]` — 비면 전부 성공.

    [중요] `bundle._remote_write` 를 쓴다 — **되읽어 sha256 대조**한다. 그 검증이 조용한
    배달 사고를 두 번 잡았다(BOM/CRLF · stdin 미종료).
    [주의] 여기서 쓴 뒤 `wcommit` 이 **다시 되읽어** 층1 을 돌린다 — 우리가 쓴 것을 그대로
    믿지 않는다. 게이트는 하나도 줄지 않는다.
    """
    w = writer or bundle._remote_write
    bad: list = []
    for rel, body in files.items():
        try:
            w(facts, rel, body, base="checkout")
        except Exception as e:                               # noqa: BLE001
            bad.append(f"{rel}: {type(e).__name__}: {e}")
    return bad


def run_chain(facts, skeleton: dict, *, lanes=DEFAULT_LANES, broker: str = "",
              num_ctx: int = 16384, timeout: int = 900, generator=None, writer=None,
              logf=None, excluded=(), note: str = "", ticket: str = "") -> tuple:
    """레인을 **순서대로** 시도해 첫 성공분을 워커에 써 넣는다. `(성공한 LaneRun|None, 시도들)`.

    일반·형식 실패 뒤에는 정책이 허용하는 다른 클라우드만 시도한다.
    Claude/local은 quota 조건을 지키며 쓰기 실패 뒤에는 호출을 중단한다.
    `excluded` (#840 ②) — 앞 재시도에서 형식·사실 검사에 진 클라우드. 부르지 않는다.
    """
    from .llm_policy import eligible, family

    log = logf or (lambda m: None)
    tried: list = []
    attempts: list = []
    lanes = tuple(lanes)
    excluded = tuple(excluded or ())
    if excluded:
        log(f"[lane] 앞 재시도에서 진 클라우드 제외 — {', '.join(excluded)} (#840 ②)")
    for lane in lanes:
        # A single explicit cloud override remains supported. A local override
        # cannot bypass the three-cloud quota requirement.
        explicit_cloud = len(lanes) == 1 and family(lane) in ("agy", "codex", "claude")
        if family(lane) in {family(x) for x in excluded}:
            continue
        if not explicit_cloud and not eligible(lane, attempts, excluded=excluded):
            continue
        r = run_one(skeleton, lane, broker=broker, num_ctx=num_ctx, timeout=timeout,
                    generator=generator, note=note, ticket=ticket)
        tried.append(r)
        if not r.ok:
            attempts.append({"lane": lane, "kind": r.failure_kind or "error",
                             "reason": r.reason})
            r.provenance = list(attempts)
            log(f"[lane] {r.summary} → 다음 레인")
            continue
        bad = write_back(facts, r.files, writer=writer)
        if bad:
            r.ok = False
            r.failure_kind = "write"
            r.reason = "워커에 써 넣지 못했다 — " + "; ".join(bad[:2])
            attempts.append({"lane": lane, "kind": "write", "reason": r.reason})
            r.provenance = list(attempts)
            log(f"[lane] {r.summary} → 쓰기 실패로 중단")
            break
        attempts.append({"lane": lane, "kind": "success"})
        r.provenance = list(attempts)
        r.needs_revalidation = family(lane) not in ("agy", "codex", "claude")
        log(f"[lane] {r.summary} · 워커에 기록")
        return r, tried
    return None, tried
