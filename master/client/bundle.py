"""워커 번들 — 머신별 config + 스킬을 **마스터가 생성해 배달한다** (레드마인 #21).

## [중요] 왜 마스터가 생성하는가 — 사본은 갈라진다

2026-08-09 실측: `.2` 의 워크숍에 있던 `.mcp.json` 이 `C:\\Users\\USER\\Documents\\ModularStage`
를 가리키고 있었다. 그건 **`.33` 의 경로**다(레지스트리와 글자까지 같다). 즉 한 워커의 설정이
다른 워커로 통째로 복사됐고, 계정도 경로도 다른 그쪽에서는 **전부 존재하지 않는 경로**였다.
에러 없이 죽어 있었다.

그래서 **경로를 스킬이나 문서에 박지 않는다.** 마스터가 레지스트리(각 호스트의 실제 경로를
아는 유일한 곳)를 근거로 **머신마다 다른 config 를 만들어** 배달한다.

## [중요] 능력은 선언하지 않고 잰다

`ue5` 같은 능력을 표에 손으로 적으면 그 표가 낡는다. 배달 전에 **각 머신을 프로브해서**
측정값을 config 에 넣는다 — `provision.py` 가 Ollama 에 대해 하는 것과 같은 방식이다.

## 산출물 — [중요] **체크아웃 안에 고정 경로로 둔다** (사용자 확정 2026-08-09)

    <체크아웃>/.ax/config.json            머신·프로젝트 설정. [중요] **비밀 없음**
    <체크아웃>/.ax/work/<task_id>/        작업 부산물 (로그·매니페스트 사본·중간물)
    <홈>/.claude/skills/ax-work/SKILL.md  작업 절차 (사용자 지시 1~4 의 계약)

사용자: *"프로젝트 클론한 곳 하위에 있어도 괜찮지, 근데 그거 찾는게 일이지 않니?"* — 맞다.
**cwd 안 고정 경로**라야 세 가지가 동시에 풀린다:

1. **찾을 일이 없다** — 에이전트는 항상 `./.ax/` 만 본다. 머신마다 경로가 달라도 상대경로는 같다
2. **`--add-dir` 가 필요 없다** — Claude Code 의 도구 범위가 cwd 기준이다(실측: help 원문
   *"the current directory"*). 홈에 두면 밖이라 매번 명시해야 한다
3. **워킹트리를 더럽히지 않는다** — [중요] 단, `.gitignore` 가 아니라 **`.git/info/exclude`** 에
   넣는다. 그쪽은 **커밋되지 않는 로컬 무시 목록**이라 소스 저장소에 push 할 필요가 없다
   (마스터는 push 할 수 없다 — §2.1). 부산물이 추적 파일을 더럽히면 **더티 체크가 다음 파견을
   막는다** — 지금 `.2` 가 이미 그 상태다.

스킬만 홈(`~/.claude/skills/`)에 둔다 — 절차는 프로젝트가 아니라 **머신의 능력**이고,
한 머신이 여러 프로젝트를 가질 수 있기 때문이다.

토큰은 이 번들에 넣지 않는다 — MCP 등록은 `claude mcp add --header` 가 자기 저장소에 넣는다.

## [중요] 배달했다고 믿지 않는다

`deliver()` 는 쓴 뒤 **되읽어 sha256 을 대조한다.** 저장소 하드룰(*위임한 백엔드의 "done" 을
믿지 말고 산출물을 검증하라*)이 SSH 원격 쓰기에도 그대로 적용된다 — 오늘 `move` 명령이
출력 없이 실패한 전례가 있다.
"""
from __future__ import annotations

import hashlib
import json
import shlex
import subprocess
import sys
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path

from ..projects.config import Registry
from . import spec

MASTER_HOST = "192.168.0.57"
SERVICES = {"task_queue": 8101, "broker": 8102, "projects": 8103}
# [중요] **표는 `spec.py` 가 소유한다** (#266). 여기 있던 정의를 옮겼다 — 같은 값이 두
#    곳에 있으면 다음에 갈린다(리포트 29 §7-5: *관례는 세기 전에 찾는다*).
SKILLS_BY_ROLE = spec.SKILLS_BY_ROLE
SKILL_NAME = "ax-work"          # (호환) 단수 참조가 남아 있는 곳

# [중요] **역할별 파이썬 페이로드** (중 2.1 `#135`, 사용자 결정 2026-08-16).
#   요청자 `.33` 의 `/review-work` 는 worktree 시뮬레이션·통합·정리 판정·검수 빌드를
#   **git 과 UE5 가 있는 곳**에서 해야 한다. 절차를 스킬 문서에만 쓰면 **로직이 두 벌**이 되고
#   다음에 갈라진다 — 마일스톤 4 가 생긴 바로 그 형태다. 그래서 모듈 자체를 배달한다.
#
#   [중요] **경로는 저장소 배치를 그대로 미러링한다** (`master/` → `axmaster/`). 평면으로 펴면
#   `build_local` 의 `from ..layer3_verify import …` 가 죽는다 — 그때 남는 선택지는 소스에
#   try/except 이중 임포트를 심는 것뿐이고, 그건 배달 때문에 **저장소 코드를 더럽히는** 짓이다.
#
#   [주의] **의존 폐포 전부**를 보낸다. 하나라도 빠지면 임포트에서 죽고, 그건 배달이 성공한 것처럼
#   보이는 실패다. 실측으로 확인한 폐포:
#       review → coordinator → branch_names
#       build_local → layer3_verify · skeleton_gate → layer3_verify
#   [중요] **토큰은 여전히 안 보낸다** — 큐·Redmine 호출은 MCP 가 한다(`review.api=` 주입).
PAYLOAD_PKG = "axmaster"

# [중요] **항목은 `(배달 상대경로, 저장소 경로)` 다** (#262, 2026-08-22). 그전까지 한 값이 두 뜻을
#    겸했고, 그래서 **저장소에서 파일을 옮기면 배달 위치가 따라 움직였다.** 배달 위치는 함부로
#    못 바꾼다 — `.33` 의 `.mcp.json` args 가 그 값이다(`mcp_entry_for`). 둘을 갈라 두면 저장소
#    재배치(#263·#264)가 배달을 흔들지 않는다.
# [주의] **종전에는 이유가 하나 더 있었다** — `.2` schtasks·`.43` cron 이 `axmaster.work.claimer`
#    로 상주를 불렀다. 상주는 `#320`(2026-08-27)으로 철거됐다. 되살린다면 이 제약도 같이 돌아온다.
# [주의] **지금 두 값은 전부 같다.** 이 단계는 자리를 만드는 것이고 **동작은 바꾸지 않는다** —
#    배달 위치가 한 글자라도 달라지면 그것은 이 변경의 실패다(`test_payload_split`).


def is_code(project: str) -> bool:
    """프로필 `kind` 가 `code` 인가 (`#695`). **읽기 실패는 False** — 종전 동작을 지킨다."""
    try:
        from ..projects import profile as _pf                        # noqa: PLC0415
        return _pf.kind_of(project) == "code"
    except Exception:                                                # noqa: BLE001
        return False


def index_only(project: str) -> bool:
    """프로필 `kind` 가 색인 전용인가 (`#693`). **읽기 실패는 False** — 종전 동작(unreal)을 지킨다.

    [주의] 등재 거절은 여기가 아니라 `profile.blockers` 가 맡는다(없는 kind 도 거절). 배달은
    kind 가 비었다고 기존 두 프로젝트의 배달물을 줄이면 안 되므로 **명시된 index_only 만** 줄인다.
    """
    try:
        from ..projects import profile as _pf                        # noqa: PLC0415
        return _pf.is_non_unreal(project)          # `#695` — `code` 도 UE 가 아닌 배달
    except Exception:                                                # noqa: BLE001
        return False


def _pair(dest: str, src: str = "") -> tuple:
    """`(배달 상대경로, 저장소 경로 — **저장소 루트 기준**)`.

    `src` 를 비우면 `master/<dest>` — 즉 **배달 트리가 `master/` 를 미러링**한다.
    [중요] 미러링이 기본인 이유는 상대 임포트다 — 평면으로 펴면 `build_local` 의
    `from ..layer3_verify import …` 가 죽는다(그 자세한 근거는 위 주석).
    [중요] 순서는 `workshop_files()` 와 **같다** — 그 함수가 이미
    `(체크아웃 기준 상대경로, 저장소 경로)` 를 돌려준다. 한 파일에 관례가 둘이면 다음에 갈린다.
    [주의] **경로가 실재하는지는 여기서 검사하지 않는다** — `payload_text()` 의
    *"배달할 모듈이 없다"* 와 테스트의 *"배달할 원문이 실재한다"* 가 이미 잡는다. 목록을
    한 벌 더 두면 그 두 벌이 갈리는 것이 새 결함이 된다.
    """
    return (dest, src or f"master/{dest}")


PAYLOAD_BY_ROLE = {
    # [중요] **배달 위치는 `clientside/` 그대로, 저장소 위치만 `client/runtime/` 이다** (#263).
    #    `.33` 의 `.mcp.json` args 가 배달 위치를 가리키므로 그것은 못 바꾼다 — 여기가 두 값을
    #    가른 것(#262)이 실제로 쓰이는 첫 자리다.
    #    [주의] 빌드 사슬(`build_local`·`skeleton_gate`)은 **`master/` 에 남는다** —
    #    `layer3_verify`(마스터도 `integrate.py` 에서 쓴다)를 상대경로로 올려다보기 때문이다.
    #    사용자 결정 ⓒ, 2026-08-22.
    "requester": (_pair("clientside/client_mcp.py", "client/runtime/client_mcp.py"),
                  _pair("clientside/ontology_cache.py", "client/runtime/ontology_cache.py"),
                  # `#630` — `ax-fix` 의 결정론 부분. 옆 파일 `client_mcp.py` 를 경로로 로드한다
                  _pair("clientside/fix_flow.py", "client/runtime/fix_flow.py"),
                  # 🔴 `#832` — Windows 세션 0(SSH) 거절 판정. `gemini_report` 가 옆 트리에서 경로로 로드한다
                  _pair("clientside/winsession.py", "client/runtime/winsession.py"),
                  _pair("layer3_verify.py"), _pair("source_text.py"), _pair("utf8.py"),
                  _pair("work/branch_names.py"), _pair("work/coordinator.py"),
                  _pair("work/review.py"),
                  _pair("work/skeleton_gate.py"), _pair("work/build_local.py"),
                  # 🔴 `#763` — `ax-gemini` 실행부. 사용량을 큐로 보내 마스터 트윈에 남긴다(`--remote`).
                  #    `usage` 는 agy 봉투·로그 파서의 **한 곳**이라 같이 간다(두 번째 파서를 만들지 않는다).
                  #    [주의] `usage` 의 레인 호출(`call_agy`·`call_codex`)은 `layer2_verify` 를 지연
                  #    임포트하고 그것은 배달하지 않는다 — 가드가 마스터 전용이라고 말하고 멈춘다.
                  _pair("work/usage.py"), _pair("work/gemini_report.py"),
                  # `#1375` — `work/review.py` 가 import 하는 원격 브랜치 공용 동작(표준 라이브러리뿐)
                  _pair("git_branches.py"),
                  # `#1461` — 티켓 작업의 확인·버리기·머지. 마스터와 같은 판정 코드를 그대로 보낸다
                  _pair("clientside/ticket_close.py", "client/runtime/ticket_close.py"),
                  _pair("work/prefill_close.py"), _pair("work/ticket_check.py"), _pair("work/cpp_ticket.py"),
                  _pair("work/prefill.py"), _pair("work/pyskel.py"), _pair("work/work_groups.py"),
                  _pair("graph/parse.py"), _pair("ticket_block.py"), _pair("cycle_block.py"), _pair("tickets.py"),
                  _pair("plan_block.py"),
                  # `#1467` — 되돌리기·메인 브랜치 적용·브랜치 정리
                  _pair("clientside/ticket_apply.py", "client/runtime/ticket_apply.py"),
                  _pair("work/cycle_revert.py"), _pair("work/main_apply.py"), _pair("work/branch_clean.py"),
                  # `#1498` — 사이클 사이에 요청자 커밋을 올린다
                  _pair("work/requester_commit.py"), _pair("clientside/ticket_folder.py", "client/runtime/ticket_folder.py")),
    # [중요] **worker 에는 폴링 상주가 없다** (`#320`, 2026-08-27 — `#317` 미결 ⑤ 상주 전폐).
    # `work/claimer.py`·`work/ax_safety.py` 가 여기 있었고 걷어냈다. 빌드·추론 둘 다 마스터가
    # SSH 로 민다(`layer3_verify.run_build_on_workshop` — 워커에 파이썬 payload 를 요구하지 않고
    # `Build.bat` 을 직접 부른다). [주의] 되살릴 조건은 `#320` 노트에 있다.
    # [중요] **워커도 클라 MCP 를 받는다** (사용자 결정 2026-08-23 — `#267`·`#261`).
    #    코드를 추론하는 자리에서 레시피·안티패턴을 읽어야 한다. 폐포는 둘이다:
    #    `client_mcp.py` 와 **옆 파일로 로드되는** `ontology_cache.py`(`_load_cache` 가
    #    `Path(__file__).with_name` 으로 찾는다 — 빠지면 조회 도구가 조용히 죽는다).
    #    [주의] 권한은 이 표가 아니라 **토큰 스코프**가 정한다(`auth.WORKER_SCOPE` — 쓰기는 403).
    # 🔴 **상주 폐포는 철회됐다** (2026-10-31, 사용자 결정 `#860`·`#861`). `#404` 가 되살린
    #    `work/worker_daemon.py`·`work/ax_safety.py` 를 저장소째 지웠다 — 서버(.57)가 SSH 로
    #    총괄한다. 되살리지 않는다: `master/test_no_worker_daemon.py` 가 막는다. 이미 배달된
    #    사본은 `spec.DEPRECATED_PAYLOAD` 로 `deliver` 가 지우고 `check` 가 잔존을 실패로 잡는다.
    "worker": (_pair("clientside/client_mcp.py", "client/runtime/client_mcp.py"),
               _pair("clientside/ontology_cache.py", "client/runtime/ontology_cache.py"),
               # 🔴 세션 1 지휘자 런처 (`#401`) — Windows 는 SSH(세션 0)에서 codex 샌드박스
               #    자식이 죽는다. 이 런처가 `/IT` 작업으로 **세션 1** 에서 돈다.
               #    [중요] 마스터는 `job.json` 의 task_id·files 만 준다 — **플래그는 런처 소유**.
               _pair("clientside/session1_conductor.py",
                     "client/runtime/session1_conductor.py"),
               # 🔴 `#832` — 세션 0 거절 판정. 런처·러너가 옆 파일로 경로 로드한다(표준 라이브러리뿐)
               _pair("clientside/winsession.py", "client/runtime/winsession.py"),
               _pair("work/build_local.py"), _pair("work/skeleton_gate.py"),
               _pair("layer3_verify.py"),
               _pair("source_text.py"), _pair("utf8.py"),
               # 🔴 `#830` (사용자 결정 ⓐ) — 세션 1 런처의 agy 중계가 `--log-file` 로그로 **실제 모델**을
               #    대조한다. 파서는 `usage` 한 곳이다(두 번째 파서를 만들지 않는다) — 런처가 옆 트리
               #    `work/usage.py` 를 경로로 로드한다. 최상위 임포트는 표준 라이브러리뿐이다.
               _pair("work/usage.py")),
}

AX_DIR = ".ax"                      # [중요] 체크아웃 안. 상대경로가 모든 머신에서 같다
CONFIG_REL = f"{AX_DIR}/config.json"
WORK_REL = f"{AX_DIR}/work"

# [중요] 관리 블록 마커 — 원본과 같은 방식(`project_claude_md.py` 의 `AgentWatch:Start/End`).
# **이 블록 안만 덮는다.** 밖은 사람(과 `/init`)의 것이라 절대 건드리지 않는다.
# 선언은 `spec.MD_BLOCKS` 다 (#266) — 마커 글자는 이미 배달된 파일 안에 있어 **바꿀 수 없다**.
_MD_AX = spec.md_block("ax")
MD_BEGIN = _MD_AX.begin
MD_END = _MD_AX.end
SSH_TIMEOUT = 60


def _mux_opts() -> list:
    """SSH 연결 재사용 옵션 (`#655`, 사용자 2026-10-07 「655 해보자 시간도 체크해보고」).

    배달은 파일 하나에 연결을 세 번 연다(디렉토리 · scp · 되읽기 해시) — 실측 2026-10-07 마운트
    1개 `update` 가 ssh·scp **약 400회 · 160초**였다. ControlMaster 로 첫 연결을 열어 두고 뒤의
    호출이 그 위에 채널만 열게 하면 호출당 지연이 줄어든다(실측: `.2` 420→82ms · `.33` 233→27ms
    · `.43` 328→49ms, Windows OpenSSH 서버도 그대로 받는다).
    [주의] 동작은 바뀌지 않는다 — 같은 명령이 같은 순서로 돈다. 소켓이 죽어 있으면 ssh 가 스스로
    일반 연결로 간다. 끄려면 `AX_SSH_MUX=0`.
    """
    import os
    if os.environ.get("AX_SSH_MUX", "1") == "0":
        return []
    d = Path.home() / ".ssh"
    return ["-o", "ControlMaster=auto", "-o", f"ControlPath={d}/axmux-%C",
            "-o", "ControlPersist=120"]


class BundleError(RuntimeError):
    """배달할 수 없다. [중요] 조용히 건너뛰지 않는다."""


@dataclass
class HostFacts:
    """실측값. **선언이 아니다.**"""
    host: str
    user: str
    path: str
    driven: str
    role: str = "worker"
    # [중요] `#321` — **가용성 축.** `role` 은 *자격*, `dispatch` 는 *지금 보낼까*.
    #    빈 값은 미지정이고 `role` 에서 유도된다(기존 레지스트리 무변경 동작).
    dispatch: str = ""
    os: str = ""
    home: str = ""
    claude: str = ""
    codex: str = ""
    # Windows Codex 샌드박스에서는 사용자별 Python Launcher(`py`)가 설치된 인터프리터를
    # 못 보는 경우가 있다. 배달 프로브가 찾은 콘솔 Python 절대경로를 프로젝트 로컬 계약에
    # 싣는다. 버전 디렉토리를 코드에 박지 않고 기계마다 다시 잰 값이다.
    python: str = ""
    agy: bool = False
    ollama_models: int = 0
    ue5: str = ""                       # UnrealEditor-Cmd 경로. 없으면 빈 문자열
    checkout_ok: bool = False
    commit: str = ""
    errors: list = field(default_factory=list)

    @property
    def dispatchable(self) -> bool:
        """지금 파견해도 되나 (`#321`). [중요] **좁히기 전용** — 요청자는 켜지지 않는다.

        `projects.config.Workshop.drivable` 과 **같은 규칙 하나**여야 한다. 두 벌이 되면
        레지스트리는 「뺐다」고 하는데 파견 루프는 그대로 미는 상태가 생긴다.
        """
        if self.role != "worker":
            return False
        return (self.role == "worker") if not self.dispatch else (self.dispatch == "always")

    @property
    def windows(self) -> bool:
        return self.os == "windows"

    @property
    def capabilities(self) -> list:
        """task_queue 의 능력 화이트리스트(`ue5`·`windows`)에 맞춘 **측정 결과**."""
        caps = []
        if self.ue5:
            caps.append("ue5")
        if self.windows:
            caps.append("windows")
        return caps

    @property
    def summary(self) -> str:
        s = (f"{self.host} ({self.user}) {self.os or '?'} · claude {self.claude or '[실패]'}"
             f" · codex {self.codex or '[실패]'}"
             f" · agy {'OK' if self.agy else 'FAIL'} · ollama {self.ollama_models}종"
             f" · ue5 {'OK' if self.ue5 else 'FAIL'}")
        if self.checkout_ok:
            s += f" · 체크아웃 {self.commit or '?'}"
        else:
            s += " · [중요] 체크아웃 없음"
        if self.errors:
            s += " · [주의] " + "; ".join(self.errors[:2])
        return s


def _ssh(host: str, user: str, cmd: str, *, timeout: int = SSH_TIMEOUT) -> tuple:
    """SSH 한 번. `(rc, stdout)`. **예외를 던지지 않는다** — 실패도 사실이다."""
    try:
        p = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", *_mux_opts(),
             f"{user}@{host}", cmd],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout)
        return p.returncode, (p.stdout or "").strip()
    except (subprocess.SubprocessError, OSError) as e:
        return 255, f"{type(e).__name__}: {e}"


# [중요] UE5 는 **한 곳에 있지 않다** — 실측 2026-08-09.
#
#     .2   C:\Program Files\UE_5.8\...              (소스 빌드/직접 설치)
#     .33  C:\Program Files\Epic Games\UE_5.8\...   (런처 설치)
#
# 한 경로만 보던 탓에 `.33` 이 **ue5 없음**으로 잘못 측정됐고, 능력은 층3 라우팅을 정하므로
# 그대로 뒀으면 *"UE5 를 가진 기계가 검증 못 하는 기계로 분류되는"* 상태가 된다. 표에 손으로
# 적지 않으려고 프로브를 만들었는데 **프로브 안에 경로를 박아 두면 같은 병이다.**
UE5_ROOTS = (r"C:\Program Files\Epic Games", r"C:\Program Files", r"D:\Epic Games", r"D:")
UE5_VERSIONS = ("5.8", "5.7", "5.6", "5.5", "5.4")      # 새 것 우선
UE5_REL = r"Engine\Binaries\Win64\UnrealEditor-Cmd.exe"


def ue5_globs(roots=UE5_ROOTS) -> list:
    """엔진이 설치될 만한 **디렉토리 글롭**. 버전을 나열하지 않는다 — 새 버전이 나오면
    목록이 낡는다. `UE_*` 로 훑고 **고르는 것은 파이썬에서** 한다."""
    return [f"{r}\\UE_*" for r in roots]


def _pick_ue5(paths: list, versions=UE5_VERSIONS) -> str:
    """찾은 것 중 하나. **선호 버전 우선**, 없으면 문자열 역순(대개 최신)."""
    for v in versions:
        for p in paths:
            if f"UE_{v}\\" in p or p.endswith(f"UE_{v}"):
                return p
    return sorted(paths, reverse=True)[0] if paths else ""


def _find_ue5(host: str, user: str, *, runner=None) -> str:
    """UnrealEditor-Cmd 경로. 없으면 빈 문자열. **읽기 전용, SSH 한 번.**

    [중요] **`if exist A (…) & if exist B (…)` 로 잇지 않는다.** cmd 는 괄호를 써도 `&` 뒤를
    **첫 조건의 참 분기 안**으로 넣는다 — 실측 2026-08-09: 첫 후보가 있는 `.33` 은 통과하고
    첫 후보가 없는 `.2` 는 **UE5 를 가졌는데 0줄**이었다(rc 는 양쪽 다 0이라 종료 코드로도
    구분되지 않는다). `for /d` 는 한 번에 정확히 돈다.
    """
    globs = " ".join(f'"{g}"' for g in ue5_globs())
    cmd = (f'for /d %i in ({globs}) do @if exist "%i\\{UE5_REL}" '
           f'echo %i\\{UE5_REL}')
    run = runner or (lambda c: _ssh(host, user, c))
    _rc, out = run(cmd)          # [중요] rc 로 판정하지 않는다 — 출력이 근거다
    found = [ln.strip() for ln in (out or "").splitlines()
             if ln.strip().lower().endswith("unrealeditor-cmd.exe")]
    return _pick_ue5(found)


def probe(host: str, user: str, path: str, driven: str, role: str = "worker",
          dispatch: str = "") -> HostFacts:
    """머신 하나를 잰다. **읽기 전용** — 아무것도 바꾸지 않는다."""
    f = HostFacts(host=host, user=user, path=path, driven=driven, role=role,
                  dispatch=dispatch)
    rc, out = _ssh(host, user, "uname -s 2>/dev/null || ver")
    if rc != 0 and not out:
        f.errors.append("SSH 실패")
        return f
    f.os = "windows" if ("Windows" in out or "Microsoft" in out) else "linux"

    if f.windows:
        rc, home = _ssh(host, user, "echo %USERPROFILE%")
        f.home = home.strip()
        rc, v = _ssh(host, user, r'"%USERPROFILE%\.local\bin\claude.exe" --version')
        f.claude = v.splitlines()[0].strip() if rc == 0 and v else ""
        rc, v = _ssh(host, user, "codex --version")
        f.codex = v.splitlines()[0].strip() if rc == 0 and v else ""
        rc, a = _ssh(host, user, r'if exist "%LOCALAPPDATA%\agy\bin\agy.exe" (echo YES) else (echo NO)')
        f.agy = "YES" in a
        from client.init import residency as _R
        f.python = _R.console_python(_probe_python(f))
        f.ue5 = _find_ue5(host, user)
        rc, g = _ssh(host, user, f'cd /d {path} && git rev-parse --short HEAD')
    else:
        rc, home = _ssh(host, user, "echo $HOME")
        f.home = home.strip()
        rc, v = _ssh(host, user, "claude --version 2>/dev/null || true")
        f.claude = v.splitlines()[0].strip() if v else ""
        rc, v = _ssh(host, user, "codex --version 2>/dev/null || true")
        f.codex = v.splitlines()[0].strip() if rc == 0 and v else ""
        f.python = "/usr/bin/python3"
        rc, a = _ssh(host, user, "command -v agy >/dev/null && echo YES || echo NO")
        f.agy = "YES" in a
        f.ue5 = ""                      # 리눅스 노드에 UE5 툴체인은 없다
        rc, g = _ssh(host, user, f"cd {shlex.quote(path)} && git rev-parse --short HEAD")

    f.checkout_ok = rc == 0 and bool(g) and " " not in g.strip()
    f.commit = g.strip() if f.checkout_ok else ""
    if not f.checkout_ok:
        f.errors.append(f"체크아웃을 못 읽었다: {g[:60]}")

    rc, n = _ssh(host, user, f"curl -s http://{host}:11434/api/tags")
    try:
        f.ollama_models = len(json.loads(n).get("models", [])) if rc == 0 and n else 0
    except (ValueError, AttributeError):
        f.ollama_models = 0
    return f


def _delivery_stamp() -> dict:
    """배달 시점의 마스터 정체. [중요] **배달을 막지 않는다** — 못 읽으면 사유만 싣는다."""
    try:
        from ..version import CONTRACT, identity

        idy = identity()
        return {"commit": idy.get("commit", ""), "commit_short": idy.get("commit_short", ""),
                "dirty": idy.get("dirty"), "contract": CONTRACT,
                **({"error": idy["error"]} if idy.get("error") else {})}
    except Exception as e:                                   # noqa: BLE001
        return {"commit": "", "error": f"{type(e).__name__}: {e}"}


def code_drift() -> dict:
    """이 프로세스가 **불러온 코드**의 커밋과 지금 디스크의 마스터 HEAD 가 다른가 (`#831`)."""
    # [DOC] #831: 장기 서비스(ax-projects)가 커밋 **이전**에 기동했으면, 마운트 전환의 align 이 메모리의 옛
    #       bundle 로 배달하면서 도장(`_delivery_stamp`)은 디스크의 새 HEAD 를 찍는다. 그 뒤 `check` 의 「출처」
    #       대조는 도장만 보므로 통과로 보인다. 실측 2026-10-18: `set_active(align=True)` 가 「HEAD 와 같다」로
    #       찍었는데 `backends.agy_model`·워커 `work/usage.py` 가 배달되지 않아 CLI check 가 3/3 FAIL 이었다.
    disk = _delivery_stamp()
    loaded, now = _LOADED_COMMIT, disk.get("commit") or ""
    out = {"drift": False, "loaded": loaded[:7], "disk": now[:7], "reason": ""}
    if not loaded or not now or disk.get("error"):
        why = [] if loaded else ["기동 시점 커밋을 못 읽었다"]
        if not now or disk.get("error"):
            why.append(f"디스크 HEAD 를 못 읽었다: {disk.get('error') or '빈 커밋'}")
        out["reason"] = "미측정 — " + " · ".join(why)
        return out
    out["drift"] = loaded != now
    out["reason"] = (f"실행 중 코드 {loaded[:7]} ≠ 디스크 HEAD {now[:7]}" if out["drift"]
                     else f"실행 중 코드와 디스크 HEAD 가 같다 ({now[:7]})")
    if out["drift"]:
        # [DOC] #868: 그 사이 바뀐 것이 **전부 배달과 무관한 문서**(`docs/`·`reports/`)면 메모리의 코드가
        #       디스크 코드와 같다 — 막을 이유가 없다. 인계서·리포트 커밋마다 마운트 전환 align 이 실패했다
        #       (실측 2026-11-01 a8c300a..a8d058c = 인계서 1파일). 그 밖의 파일이 하나라도 있거나 diff 를
        #       못 읽으면 종전대로 막는다(fail-closed) — 스킬 `.md` 처럼 배달되는 비코드 파일도 막는 쪽이다.
        names = _diff_names(loaded, now)
        if names is not None and all(n.startswith(DOC_ONLY_PREFIXES) for n in names):
            out["drift"] = False
            out["docs_only"] = len(names)
            out["reason"] = (f"실행 중 코드 {loaded[:7]} ≠ 디스크 HEAD {now[:7]} 이지만 그 사이 변경이 "
                             f"문서만이다({len(names)}파일 · {'·'.join(DOC_ONLY_PREFIXES)}) — 코드는 같다 (#868)")
        elif names is None:
            out["reason"] += " · 변경 파일 목록을 못 읽었다(막는다)"
        else:
            other = [n for n in names if not n.startswith(DOC_ONLY_PREFIXES)]
            out["reason"] += f" · 문서 밖 변경 {len(other)}파일(예: {other[0]})"
    return out


DOC_ONLY_PREFIXES = ("docs/", "reports/")      # #868 — 배달·코드와 무관한 경로(spec·bundle 참조 0)


def _diff_names(a: str, b: str):
    """`a..b` 사이 바뀐 파일 경로 목록. 못 읽으면 `None` — 빈 목록(변경 없음)과 구별한다 (#868)."""
    r = subprocess.run(["git", "-C", str(Path(__file__).resolve().parents[2]), "diff", "--name-only",
                        a, b], capture_output=True, text=True, check=False)
    if r.returncode != 0:
        return None
    return [x.strip() for x in (r.stdout or "").splitlines() if x.strip()]


# [중요] #831: import 시점에 한 번 잡는다 — 이 프로세스가 **불러온 코드**의 커밋이다(실패해도 빈 값일 뿐)
_LOADED_COMMIT: str = _delivery_stamp().get("commit") or ""


def agy_model() -> str:
    """워커가 `agy --model` 로 넘길 **정본 모델 id** (`#830`).

    [중요] **정본은 `master/agy_models.DEFAULT_MODEL` 하나다** — 여기서 값을 다시 적지 않는다.
    설정의 별칭이 조용히 「Gemini 4 Argon」으로 풀려 그 한도를 태웠기 때문에, 워커도 별칭이
    아니라 정본 id 를 명시해 부른다. [주의] 지연 import — `agy_models` 는 `fcntl`(리눅스 전용)을
    쓰므로 **배달물이 아니다.** 이 함수는 마스터에서만 돈다.
    """
    from ..agy_models import DEFAULT_MODEL
    return DEFAULT_MODEL


def config_for(project: str, facts: HostFacts) -> dict:
    """머신 하나의 `.ax/config.json`. [중요] **비밀은 넣지 않는다.**"""
    return {
        "_note": "마스터가 생성해 배달한다. 손으로 고치지 말 것 — 다음 배달에 덮인다. "
                 "경로가 틀리면 마스터 레지스트리(ax-projects)를 고칠 것.",
        "_layout": {"config": f"./{CONFIG_REL}", "work": f"./{WORK_REL}/<task_id>",
                    "ignored_by": ".git/info/exclude (커밋되지 않는다)"},
        "generated_by": "master/client/bundle.py",
        # [중요] **누가 언제 배달했는지** (소 3.1.8 · `#191`). 이것이 없어서 작업장 번들이 어느
        #    마스터에서 왔는지 확인할 방법이 **전혀 없었다** — 원전이 `get_server_version` 을
        #    만든 계기와 같은 상태였다.
        # [중요] **이 필드가 기계↔마스터 대조의 기준이다** (사용자 2026-08-22:
        #    *"config 파일 문서에 명기하면 이것만 비교하면 되는거잖아"*). `check` 가
        #    `compare_version` 으로 `delivered_by.commit` 을 마스터 HEAD 와 댄다 — 값이 있어도
        #    읽지 않으면 없는 것과 같았고, 실측(2026-08-22) 세 기계 전부 **21 커밋 뒤 · dirty**
        #    였는데 아무도 몰랐다.
        "delivered_by": _delivery_stamp(),
        # 그 대조를 파일 안에도 적어 둔다 — 이 파일만 보고도 무엇을 비교하면 되는지 알게 한다.
        "_compare": ("기계와 마스터가 같은 코드인지 보려면 `delivered_by.commit` 을 마스터 "
                     "저장소 HEAD 와 대조한다 (`python -m master.client check <프로젝트>`). "
                     "`delivered_by.dirty=true` 면 그 커밋이 배달 내용을 다 말하지 못한다."),
        "master": {"host": MASTER_HOST, "services": SERVICES,
                   "mcp": f"http://{MASTER_HOST}:{SERVICES['projects']}/mcp"},
        "this_host": {"host": facts.host, "user": facts.user, "os": facts.os},
        "project": project,
        # [DOC] `#260` — 브랜치는 레지스트리(`config.yaml` 의 `branch`)가 아는 값이다. 상수로 두면
        #    `main` 이 아닌 프로젝트에 **틀린 값**이 배달된다. 해석은 `_branch_for` 하나가 한다.
        "checkout": {"path": facts.path, "branch": _branch_for(project)},
        "capabilities": facts.capabilities,
        "backends": {
            "claude": facts.claude or None,
            "codex": facts.codex or None,
            # 프로젝트 안의 스킬도 이 값을 쓴다. 전역 PATH·런처 탐지에 다시 의존하지 않는다.
            "python": facts.python or None,
            "agy": facts.agy,
            # 🔴 `#830` — 워커 쪽 agy 호출이 `--model` 로 넘길 정본 id. 폴백·쿨다운은 없다.
            #    `check` 가 `check_agy_model` 로 이 값을 마스터 정본과 댄다.
            "agy_model": agy_model(),
            "ollama": f"http://{facts.host}:11434" if facts.ollama_models else None,
            "ollama_models": facts.ollama_models,
            "ue5_cmd": facts.ue5 or None,
        },
        # 🔴 `#695` P6 — `kind: code` 의 ⑦ 통합 검사(`build_local.local_test_fn`)가 읽는 값.
        #    프로필(사람 결정)에서 온다. [주의] 없으면 키를 **넣지 않는다** — `ax-advance` 가
        #    「무엇을 돌릴지 모른다」로 거절한다(빈 값을 넣으면 그 거절이 흐려진다).
        **({"tests": _tests} if (_tests := _tests_for(project)) else {}),
        # `#1461` — 요청자가 무엇으로 합친 검사를 돌릴지. 모르면 넣지 않고, 읽는 쪽이 멈춘다
        **({"kind": _kind} if (_kind := _kind_for(project)) else {}),
    }


def _branch_for(project: str, *, registry=None) -> str:
    """배달할 `checkout.branch` — 레지스트리가 아는 그 프로젝트의 기본 브랜치 (`#260`).

    [DOC] 등록된 프로젝트면 `registry.config_of(project).branch` 를 돌려준다(`config.yaml` 의
       `branch` · `register_project(..., branch=)` 가 저장한 값). `registry` 를 안 주면
       `Registry.load()` 를 쓴다 — 주입 자리는 테스트용이다(관례: `_tests_for` 와 같은 모듈).
    [DOC] 미등록 프로젝트이거나 레지스트리를 못 읽으면 `"main"` — 종전 동작이다. 이 변경이
       종전보다 나빠지는 경우를 만들지 않는다(사용자 결정 2026-10-03). 값이 비면 역시 `"main"`.
    """
    try:
        reg = registry if registry is not None else Registry.load()
        branch = str(reg.config_of(project).branch or "").strip()
        return branch or "main"
    except Exception:                                                # noqa: BLE001
        return "main"


def _kind_for(project: str) -> str:
    """프로필의 `kind`. 못 읽으면 빈 문자열."""
    try:
        from ..projects import profile as _pf                        # noqa: PLC0415
        return str(_pf.kind_of(project) or "")
    except Exception:                                                # noqa: BLE001
        return ""


def _tests_for(project: str) -> dict:
    """`code` 프로젝트의 테스트 위치 `{start_dir, pattern}`. 아니거나 비었으면 빈 dict."""
    try:
        from ..projects import profile as _pf                        # noqa: PLC0415
        if _pf.kind_of(project) != "code":
            return {}
        g = _pf.load(project)
        sd, pt = str(g.get("test_start_dir") or "").strip(), str(g.get("test_pattern") or "").strip()
        return {"start_dir": sd, "pattern": pt} if sd and pt else {}
    except Exception:                                                # noqa: BLE001
        return {}


def scp_source(facts: HostFacts, abs_path: str) -> str:
    """scp 의 원본 지정자. [중요] **윈도우 경로는 슬래시로 바꾼다.**

    실측 2026-08-09: 역슬래시를 그대로 주면 scp 가 자기 경로 검사에서
    `protocol error: filename does not match request` 로 거부한다 — **그런데 종료 코드는
    0 이다.** 즉 rc 로는 실패를 알 수 없다.
    """
    p = abs_path.replace("\\", "/") if facts.windows else abs_path
    return f"{facts.user}@{facts.host}:{p}"


def _remote_read(facts: HostFacts, abs_path: str) -> str:
    """원격 파일을 **scp 로 가져와** 읽는다. **없으면 빈 문자열, 못 읽으면 예외.**

    [중요] **셸 경유 읽기를 쓰지 않는다.** PowerShell `Get-Content` 를 SSH 로 돌렸더니 조용히
    빈 문자열이 돌아왔고, `merge_claude_md` 가 "마커 없음" 으로 오판해 **관리 블록을 두 번
    붙였다**(실측: `.2` 에 `AX:Begin` 2개).

    [중요] **그리고 그 뒤에도 같은 병이 남아 있었다** (실측 2026-08-09): 윈도우 경로를 역슬래시로
    주면 scp 가 거부하는데 **rc 가 0**이라, 이 함수가 조용히 `""` 를 돌려줬다. 그 결과
    `deliver` 는 *"기존 CLAUDE.md 가 없다"* 로 오판하고 **블록만 써서 덮었다** — 윈도우 두
    대에서 매번. 리눅스만 정상이라 **한쪽만 조용히 깨지는** 그 모양이었다.

    그래서 판정을 **rc 가 아니라 결과물**로 한다: 임시 파일을 **먼저 지우고** scp 한 뒤,
    ⑴ 생겼으면 그 내용이 진실이고(빈 파일도 정상) ⑵ 안 생겼는데 *No such file* 이면 없는
    것이며 ⑶ 그 밖은 **모르는 것이므로 예외**다. 모르는 것을 "없음" 으로 접으면 파일이 날아간다.
    """
    import os
    import tempfile
    fd, tmp = tempfile.mkstemp(suffix=".axread")
    os.close(fd)
    os.unlink(tmp)                          # [중요] 존재 자체가 성공의 증거가 되게 한다
    try:
        r = subprocess.run(
            ["scp", "-q", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", *_mux_opts(),
             scp_source(facts, abs_path), tmp],
            capture_output=True, text=True, timeout=SSH_TIMEOUT)
        if Path(tmp).exists():
            return Path(tmp).read_text(encoding="utf-8", errors="replace")
        err = ((r.stderr or "") + (r.stdout or "")).strip()
        if "No such file" in err or "not found" in err.lower():
            return ""                       # 진짜 없는 파일 — 생성 경로로 간다
        raise BundleError(
            f"{facts.host}: {abs_path} 를 읽지 못했다 (rc={r.returncode}) — {err[:160]}. "
            f"[중요] '없음' 으로 접지 않는다 — 그러면 병합이 기존 내용을 덮는다")
    except (subprocess.SubprocessError, OSError) as e:
        raise BundleError(f"{facts.host}: {abs_path} 읽기 실패 — {type(e).__name__}: {e}") from e
    finally:
        try:
            Path(tmp).unlink()
        except OSError:
            pass


def _uproject_facts(project: str) -> dict:
    """소스 트리에서 **실측**한다 — `.uproject` · `*.Target.cs` · `*.Build.cs`.

    [중요] 추측하지 않는다. 못 읽으면 그 항목을 **비우고 비었다고 적는다** — 지어낸 빌드
    명령은 사람을 엉뚱한 곳으로 보낸다.
    """
    out = {"uproject": "", "targets": [], "modules": [], "why": ""}
    try:
        from ..context_search.paths import resolve
        repo = resolve(project).repo
    except Exception as e:                                   # noqa: BLE001
        # [중요] **설정 오류를 「이 프로젝트엔 .uproject 가 없다」로 보고하면 안 된다** (`#309`).
        #    실측 2026-08-24: `AX_PROJECTS_ROOT` 없는 셸에서 트윈에 `NS.uproject` 가 멀쩡히
        #    있는데도 *"찾지 못했다"* 로 렌더됐다 — 그 문장이 배달되는 CLAUDE.md 에 들어간다.
        #    사유를 실어 보내 **못 본 것과 없는 것을 가른다**(`#285`·`#296` 축).
        out["why"] = f"트윈 경로를 풀지 못했다 — {type(e).__name__}: {e}"
        return out
    if not repo.is_dir():
        out["why"] = f"소스 클론 디렉토리가 없다: {repo}"
        return out
    ups = sorted(repo.glob("*.uproject"))
    if ups:
        out["uproject"] = ups[0].name
    src = repo / "Source"
    if src.is_dir():
        out["targets"] = sorted(f.name[: -len(".Target.cs")]
                                for f in src.glob("*.Target.cs"))
        out["modules"] = sorted(f.name[: -len(".Build.cs")]
                                for f in src.glob("*/*.Build.cs"))
    return out


def _convention_facts(project: str) -> list:
    """소스에서 **실측한** 코드 관례 (`#294`). 문장이 아니라 **개수**를 적는다.

    [중요] MS 의 컨벤션 절은 프로젝트 고유 지식이다(`Project_Alpha` 포팅 이력, 특정 헤더의
    forward-declare 의도 등) — **실측할 수 없고 지어내서도 안 된다.** 그래서 여기서는 셀 수
    있는 것만 세고, 나머지는 **비어 있다고 적는다.** 근거(개수)를 함께 남기는 이유는 다음
    사람이 *"이 줄이 어디서 왔나"* 를 되짚을 수 있어야 하기 때문이다.
    [주의] 개수는 **관례를 제안**하지만 확정하지 않는다 — 판단은 사람이 한다.
    """
    import re

    try:
        from ..context_search.paths import resolve
        repo = resolve(project).repo
    except Exception:                                        # noqa: BLE001
        return []
    src = repo / "Source"
    if not src.is_dir():
        return []
    files = sorted([*src.rglob("*.h"), *src.rglob("*.cpp")])[:400]
    if not files:
        return []
    text = "\n".join(f.read_text(encoding="utf-8", errors="replace") for f in files)

    def cnt(pat: str) -> int:
        return len(re.findall(pat, text))

    tobj, uprop = cnt(r"TObjectPtr<"), cnt(r"UPROPERTY\(")
    valid, nullp = cnt(r"\bIsValid\s*\("), cnt(r"!=\s*nullptr")
    ko = cnt(r"//[^\n]*[가-힣]")
    rows = [f"- 파일 {len(files)}개 실측 (`Source/**` 의 `.h`·`.cpp`)."]
    if uprop:
        rows.append(f"- `TObjectPtr<>` {tobj}회 / `UPROPERTY(` {uprop}회 — "
                    + ("헤더 객체 참조는 `TObjectPtr` 관례로 보인다."
                       if tobj * 4 >= uprop else
                       "[주의] 비율이 낮다 — 생 포인터가 섞여 있다. 관례를 사람이 확정할 것."))
    if valid or nullp:
        rows.append(f"- `IsValid(` {valid}회 / `!= nullptr` {nullp}회 — "
                    + ("`IsValid` 우세." if valid >= nullp else
                       "[주의] `!= nullptr` 가 더 많다."))
    rows.append(f"- 한글 주석 줄 {ko}개 — "
                + ("주석은 한국어로 쓴다." if ko else
                   "주석은 영문이다(한글 주석 0)."))
    return rows


# [중요] **본문의 출처를 한 곳에서 판정한다.** 종전에는 이 우선순위가 `claude_md_body` 안에만
#    있어서, 온보딩 판정기(`projects/onboard._probe_conventions`)는 *"절이 비었나"* 만 물었다.
#    실측으로 생성된 절도 비어 있지 않으므로 **오염된 규약이 온보딩을 통과했다**(NS, 2026-09-01:
#    `"한글 주석 0개 → 주석은 영문이다"` 가 SSOT 가 되어 골조 계약과 충돌). 둘이 같은 것을
#    물어야 갈라지지 않는다.
CLAUDE_MD_TWIN = "twin"          # <트윈>/claude_md.md — 사람 또는 `/init` 이 쓴 것
CLAUDE_MD_PAYLOAD = "payload"    # payload/claude_md/<프로젝트>.md — 저장소 정본 (git 관리)
CLAUDE_MD_GENERATED = "generated"  # [주의] **결정이 아니다** — 골격 + 실측


CODE_DOC_LEAD = ("This file provides guidance to Claude Code (claude.ai/code) when working with code in"
                 " this repository.")


def claude_md_source(project: str):
    """본문이 어디서 오는가. `(종류, 경로|None)` — 경로가 `None` 이면 생성될 것이다.

    [중요] 규약은 **결정**이라 `generated` 는 통과가 아니다. 판정기가 그것을 구분한다.
    """
    try:
        from ..context_search.paths import resolve
        twin = resolve(project).root / "claude_md.md"
        if twin.is_file():
            return CLAUDE_MD_TWIN, twin
    except Exception:                                        # noqa: BLE001
        pass
    per = Path(__file__).with_name("payload") / "claude_md" / f"{project}.md"
    if per.is_file():
        return CLAUDE_MD_PAYLOAD, per
    return CLAUDE_MD_GENERATED, None


def claude_md_body(project: str) -> str:
    """체크아웃에 파일이 없을 때 넣을 **본문**. (`#290`)

    ## [중요] 프로젝트 축이 여기 있었어야 했다

    종전에는 `payload/CLAUDE.md` **한 벌**을 넣었고 그 내용이 ModularStage 문서였다 —
    주석은 *"`/init` 산출 정본"* 이라 적었지만 실제로는 **MS 의** `/init` 산출물이다.
    프로젝트가 하나일 때는 그 둘이 같아 구별되지 않았고, NS 를 붙이자 드러났다:
    NS 체크아웃이 *"ModularStage … mission system … hexagonal prefab modules"* 를 받았고
    거기엔 그런 것이 없다(실측 2026-08-23, 사용자 지적).

    우선순위:
        ① `<트윈>/claude_md.md`            — 사람 또는 `/init` 이 그 프로젝트용으로 쓴 것
        ② `payload/claude_md/<프로젝트>.md` — 저장소에 보관된 프로젝트별 정본
        ③ 골격 + **실측**                   — 그 밖에는 지어내지 않고 「비어 있다」고 적는다
    """
    d = Path(__file__).with_name("payload") / "claude_md"
    kind, src = claude_md_source(project)
    if src is not None:
        # 🔴 [중요] **정본에도 `{PROJECT_LINE}` 이음매가 있다** (`payload/claude_md/_skeleton.md`).
        #    2026-09-20 까지 **코드 참조가 0건**이라 자리만 있고 아무도 채우지 않았다 — 그래서
        #    NS 정본의 첫 문단이 *"프로젝트 서술은 비어 있다"* 인 채로 한 달을 갔다(`#650`).
        #    이 치환으로 그 자리가 **프로필(사람의 답)에서** 채워진다. 자리가 없는 정본
        #    (ModularStage 처럼 사람이 직접 쓴 것)은 **그대로 둔다** — 치환할 곳이 없으면
        #    아무 일도 일어나지 않는다.
        from ..projects import profile as _profile
        return src.read_text(encoding="utf-8").replace(
            "{PROJECT_LINE}", _profile.project_line(project))

    if is_code(project):
        # `#1535` — 골격은 UE 전제라 쓰지 않는다. 규약이 비었다는 사실만 적고 온보딩이 「남음」으로 알린다.
        from ..projects import profile as _profile
        return (f"# CLAUDE.md\n\n{CODE_DOC_LEAD}\n\n{_profile.project_line(project)}\n\n"
                f"## {spec.DEFAULT_CONVENTION_SECTIONS[0]}\n\n아직 정하지 않았다. 추측으로 채우지 않는다. "
                f"사용자가 정하면 `ax-cluster` 의 `master/client/payload/claude_md/{project}.md` 에 적는다.\n")
    f = _uproject_facts(project)
    # 🔴 [중요] **첫 문단은 사람의 답에서 온다** (`#650`). 종전에는 *"Unreal Engine 프로젝트"*
    #    한 줄이 전부였고, 「무슨 게임인가·왜 존재하는가」는 **어디에도 없었다**. 그 공백을
    #    지휘자가 다른 문서로 메우다 남의 프로젝트 설명을 NS 의 사실로 읽었다(`#649`).
    #    [주의] 프로필이 비면 여기서 **지어내지 않는다** — `project_line` 이 「비어 있다」고
    #    말하고 채우는 길을 가리킨다(③ *"지어내지 않고 「비어 있다」고 적는다"* 와 같은 규약).
    from ..projects import profile as _profile
    line = _profile.project_line(project)
    if not f["uproject"]:
        line += ("\n\n[주의] 소스 트리에서 `.uproject` 를 찾지 못했다 — "
                 "클론이 비었거나 아직 UE 프로젝트가 아니다.")
    # [중요] 빌드·타깃 표는 **본문이 아니라 관리 블록**에 있다 (`_project_facts_rows`) —
    #    본문은 병합이 건드리지 않으므로 거기 적은 사실은 늙는다. 여기서는 한 줄만 만든다.
    # [중요] **절 이름이 계약이다** (`#294`) — `work/conventions.WANTED_SECTIONS` 가 이 이름으로
    #    절을 찾아 워커 매니페스트에 싣는다. 생성물이 그 이름을 만들지 않으면 컨벤션이 **영구히
    #    빈다**(실측 2026-08-24: NS 미러에 CLAUDE.md 가 없어 매니페스트의 컨벤션이 비었다).
    from .spec import DEFAULT_CONVENTION_SECTIONS
    facts = _convention_facts(project)
    # [중요] **실측을 이 절에 넣지 않는다** (사용자 지시 2026-09-01).
    #    종전에는 `facts` 를 여기 실으면서 *"제안하지만 확정하지 않는다"* 라는 유보를 달았다.
    #    그런데 이 절은 `work/conventions.WANTED_SECTIONS` 가 **SSOT 로 읽어** 워커에게
    #    나르는 자리다 — 유보를 단 추측이 그대로 **프로젝트의 규약이 됐다.**
    # [중요] 실측 2026-09-01: NS 의 이 절에 *"한글 주석 줄 0개 — 주석은 영문이다"* 가 적립돼
    #    있었고(main 이 에픽 템플릿이라 당연히 영문), 그것이 매니페스트로 워커에게 갔다.
    #    같은 작업의 골조 계약은 **한국어 주석**이었다 — 규약과 계약이 정면으로 충돌했다.
    # [주의] 규약은 **결정**이지 측정이 아니다. 그래서 이 절은 비워 두고 사람이 채운다.
    #    실측은 아래 별도 절로 내린다 — 이름이 `WANTED_SECTIONS` 밖이므로 워커에게 가지 않는다.
    conv = [f"## {DEFAULT_CONVENTION_SECTIONS[0]}", ""]
    conv += ["[주의] **비어 있다 — 그리고 비어 있다는 것이 사실이다.** 규약은 결정이라 "
             "실측으로 채우지 않는다. 사람이 이 절에 적거나 `/init` 이 채운다.", "",
             "[중요] 이 절은 워커 프롬프트로 그대로 나간다 — 여기 적은 것이 곧 계약이다. "
             "주석 언어·포인터 관례·include 규약처럼 **지켜야 하는 것**을 적는다.", ""]
    conv += ["", "[주의] **프로젝트 고유 관례는 실측 대상이 아니다** — 왜 그 설계인지, 어느 "
             "헤더의 forward-declare 가 의도된 것인지 같은 것. **지어내지 않는다.**", ""]
    if facts:
        # [주의] 참고용이다. 절 이름이 `Code conventions` 가 아니므로 규약으로 실리지 않는다.
        conv += ["## 소스 실측 (참고 — 규약이 아니다)", "",
                 "[중요] 아래는 **현재 코드가 어떻게 생겼나**일 뿐이다. 규약이 아니므로 "
                 "워커에게 나가지 않는다. 규약으로 삼을 것이 있으면 사람이 위 절에 옮겨 적는다.",
                 ""] + facts + [""]
    else:
        conv += ["## 소스 실측 (참고 — 규약이 아니다)", "",
                 "[주의] 소스를 읽지 못했다(클론이 없거나 `Source/` 가 비었다).", ""]
    body = (d / "_skeleton.md").read_text(encoding="utf-8")
    return (body.replace("{PROJECT_LINE}", line)
                .replace("{CONVENTIONS}", "\n".join(conv)))


def _project_facts_rows(project: str) -> list:
    """프로젝트 축 실측 — 관리 블록에 실린다 (`#290`).

    [중요] **본문이 아니라 블록이다.** 본문은 파일이 있으면 병합이 건드리지 않으므로(사람 것을
    지키는 규약) 거기 적은 사실은 첫 배달 시점에 굳어 늙는다. 블록은 배달마다 갈린다 —
    *"인프라 서버 기준으로 덮어쓴다"* 가 그 뜻이다.
    [주의] 못 읽은 항목은 **비웠다고 적는다.** 지어낸 빌드 명령은 사람을 엉뚱한 곳으로 보낸다.
    """
    f = _uproject_facts(project)
    up = f["uproject"]
    editor = next((t for t in f["targets"] if t.lower().endswith("editor")), "")
    rows = [
        f"### 프로젝트 `{project}` — 소스 트리 실측 (매 배달 갱신)",
        "",
        "| | |",
        "|---|---|",
        f"| `.uproject` | {f'`{up}`' if up else ('[주의] **찾지 못했다** — ' + (f['why'] or '클론이 비었거나 아직 UE 프로젝트가 아니다'))} |",
        f"| Targets | {', '.join(f'`{t}`' for t in f['targets']) or '(없음)'} |",
        f"| Modules | {', '.join(f'`{m}`' for m in f['modules']) or '(없음)'} |",
    ]
    if up and editor:
        rows += ["| 빌드 (UE5 있는 곳에서만) | "
                 f"`Build.bat {editor} Win64 Development \"<checkout>\\{up}\" "
                 "-WaitMutex -FromMsBuild` |"]
    else:
        rows += ["| 빌드 | [중요] **적지 않았다** — `.uproject` 또는 Editor 타깃을 "
                 "확정하지 못했다. 추측한 명령은 사람을 엉뚱한 곳으로 보낸다 |"]
    # [중요] **프로젝트 고유 자산을 실측으로 적는다** (`#292`). 공통 자산은 어느 프로젝트에나
    #    같으므로 셈만 하고, **그 프로젝트에만 간 것은 이름으로** 적는다 — 「내가 무엇을
    #    받았나」를 문서가 답할 수 있어야 한다(공통 표에 적으면 남의 프로젝트에서 거짓이 된다).
    own = sorted(r for r, _s in workshop_files("requester", project)
                 if (workshop_by_project_dir(project) / r[len(".claude/"):]).is_file())
    rows.append("| 이 프로젝트만의 작업장 자산 | "
                + (", ".join(f"`{r}`" for r in own) if own else "(없음 — 공통만)") + " |")
    return rows + [""]


def _code_managed_block(project: str, facts: HostFacts) -> str:
    """`kind: code` 의 AX 블록 — UE 빌드·에셋 이야기 없이 이 프로젝트의 검사와 규칙만 적는다 (`#1535`)."""
    from ..projects import profile as _profile                       # noqa: PLC0415
    got = _profile.load(project)
    start, pattern = got.get("test_start_dir"), got.get("test_pattern")
    tests = (f"`python -m unittest discover -s {start} -p '{pattern}'`" if start and pattern
             else "프로필에 적혀 있지 않다")
    skills = " · ".join(f"`{n}`" for n in skills_for(facts.role, spec.ProjectInit(index_only=True, code=True)))
    lines = [
        MD_BEGIN, "",
        "## AX 클러스터 — 이 머신의 역할 (마스터 생성)", "",
        "이 절은 배달할 때마다 마스터가 다시 만든다. 여기를 고쳐도 다음 배달에 덮인다.", "",
        "| | |", "|---|---|",
        f"| 이 체크아웃 | `{facts.path}` |",
        f"| 호스트 | `{facts.host}` · 계정 `{facts.user}` · {facts.os} |",
        f"| 역할 | {'요청자 — 일감을 정하고 결과를 확인해 머지한다' if facts.role == 'requester' else '워커 — 배정받은 조각을 구현해 커밋한다'} |",
        f"| 설정 | `./{CONFIG_REL}` — 경로·능력·백엔드의 출처 |",
        f"| 검사 | {tests} |",
        f"| 분산 작업이 받는 파일 | {', '.join(_profile.work_exts(project)) or '없음'} |",
        f"| 마스터 | `{MASTER_HOST}` — 8101 큐 · 8102 브로커 · 8103 MCP(`ax-projects`) |", "",
        f"- 절차는 스킬에 있다: {skills}",
        "- 판단 기준은 소스 파일이다. 검색 결과와 컨텍스트 문서는 어느 파일을 볼지 찾는 데까지 쓴다.",
    ]
    if facts.role == "requester":
        lines += [
            "- 작업할 클래스가 둘 이상이면 플랜을 마친 다음 분산 작업으로 할지 사용자에게 묻는다. 하나면 여기서 처리한다.",
            "- 사람이 편집 중인 폴더다. `git clean`·`reset --hard`·`main` 강제 push 를 하지 않는다.",
            "- 코드 작업을 마치고 사용자가 승인하면 `log_writer_signal`, 중요한 결정 뒤에는 `log_history` 를 남긴다."]
    else:
        lines += [
            "- 파견된 조각(`ax-work`)은 티켓을 등록할 때 이미 승인됐다. 티켓이 이름으로 지정한 파일은 묻지 않고 고친다."
            " 그 밖의 파일은 고치지 않는다.",
            "- 배정받은 태스크 브랜치에만 커밋한다. `main` 에 push 하지 않는다."]
    return "\n".join(lines + ["", MD_END])


def managed_block(project: str, facts: HostFacts) -> str:
    """머신별 AX 블록. **실측값만 들어간다.**"""
    if is_code(project):
        return _code_managed_block(project, facts)
    caps = ", ".join(facts.capabilities) or "(없음)"
    build = (f"[완료] `{facts.ue5}`" if facts.ue5
             else "[실패] 없음")
    # [중요] 능력의 **결과**를 적는다. "ue5 [실패]" 만으로는 그게 무슨 뜻인지 알 수 없다.
    # [중요] **축을 UE5 로 잡지 않는다** (사용자 정정 2026-08-09).
    #
    # 이 기능의 주안점은 *"판단의 원천인 소스코드를 기반으로 Claude 가 판단한다"* 이고,
    # **그건 클론을 가진 모든 워커의 공통 능력**이다. UE5 유무는 그 다음 축(검증 가능 여부)이지
    # 워커의 급을 가르는 축이 아니다. 앞서 이 표가 UE5 를 앞세워 `.2` 만 온전한 것처럼 읽혔다.
    common = ("[중요] **소스를 근거로 판단한다** — 체크아웃 전체를 직접 읽고 선언부로 사실을 "
              "확인한다(**이것이 워커의 본령이고 모든 워커가 동등하다**) · 코드 작성·수정 · "
              "분석 · 온톨로지/문서 합성 · 로컬 LLM/`agy` 위임과 검증")
    if facts.ue5:
        can = common + " · 추가로 **UE5 C++ 빌드 · 에디터 자동화(`RunTests`) · `.uasset` 작업** · " \
                       "**층3 결정적 검증** — 여기서 쓴 코드는 여기서 판정까지 된다"
        cannot = "(없음)"
    else:
        # [중요] **못 하는 것은 컴파일이지 코드 작성이 아니다** (사용자 정정 2026-08-09).
        #    소스 클론이 여기 있으므로 읽고 쓰는 것은 전부 된다 — 판정만 못 한다.
        can = common
        cannot = ("**컴파일·에디터·자동화 테스트만** 안 된다 (리눅스, UE5 툴체인 없음). "
                  "[중요] **소스 판단·코드 작성은 다른 워커와 똑같이 된다** — 못 하는 것은 "
                  "*옳음의 최종 판정*뿐이다 → 산출물은 반드시 "
                  "`ue5` 능력을 가진 워커의 **층3 검증**을 거친다. 제출물에 "
                  "*\"이 머신에서 컴파일되지 않았다\"* 를 명시할 것. "
                  "[중요] `.uasset`·`.umap` 은 열 수도 없다 — 손대지 말 것")
    lines = [
        MD_BEGIN,
        "",
        "## AX 클러스터 — 이 머신의 역할 (마스터 생성)",
        "",
        # [중요] **축을 문서가 스스로 말한다** (`#309`, 사용자 지시 2026-08-24: *"워커쪽에
        #    기입되는 내용은 하나의 프로젝트에 디펜던시가 되지 않고, 신규 프로젝트를 등록한다고
        #    할 때 셋업시 처리할 수 있도록 관리되어야 해"*). 종전에는 규약과 프로젝트 사실이
        #    한 블록에 섞여 있어, 읽는 쪽이 **무엇이 프로젝트에 묶인 서술인지** 알 수 없었다.
        ("[중요] **이 절의 규약은 역할 축이다 — 프로젝트가 바뀌어도 같다.** 프로젝트에 묶인 것은 "
         "아래 「소스 트리 실측」 절뿐이고, 그 절은 **매 배달마다 마스터가 다시 만든다.** "
         "그래서 새 프로젝트를 등록할 때 사람이 옮겨 적을 것이 없다."),
        "",
        "| | |",
        "|---|---|",
        f"| 이 체크아웃 | `{facts.path}` |",
        f"| 호스트 | `{facts.host}` · 계정 `{facts.user}` · {facts.os} |",
        f"| 설정 | `./{CONFIG_REL}` — 경로·능력·백엔드의 **유일한 출처** |",
        f"| 부산물 | `./{WORK_REL}/<task_id>/` — `.git/info/exclude` 로 무시된다 |",
        f"| 능력(실측) | {caps} |",
        f"| UE5 툴체인 | {build} |",
        f"| **할 수 있는 것** | {can} |",
        f"| **할 수 없는 것** | {cannot} |",
        f"| 백엔드(실측) | claude `{facts.claude or '없음'}` · agy {'OK' if facts.agy else 'FAIL'}"
        f" · ollama {facts.ollama_models}종 |",
        f"| 마스터 | `{MASTER_HOST}` — 8101 큐 · 8102 브로커 · 8103 MCP(`ax-projects`) |",
        "",
        # [중요] **프로젝트 실측을 블록 안에 둔다** (사용자 지시 2026-08-24: *"마스터가 관리하는
        #    블록을 나누고 거기만 계속 변경점이 있을때마다 찾아서 최신화하도록해. 그냥 인프라
        #    서버 기준으로 덮어쓰면 되는거잖아"*). 본문에 두면 **첫 배달 때 한 번 쓰고 늙는다** —
        #    파일이 있으면 병합이 본문을 건드리지 않기 때문이다(사람 것을 지키는 규약).
        #    블록은 매 배달마다 통째로 갈리므로, **갱신이 공짜로 따라온다.**
        *_project_facts_rows(project),
        (f"[중요] **절차는 스킬 `{'` · `'.join(skills_for(facts.role))}` 에 있다.** "
         + ("마스터 일감을 받으면 그것부터 읽는다." if facts.role == "worker"
            else "[중요] **이 머신은 요청하는 쪽이다** — 큐에서 집지 않고, `attempt/` 브랜치를 "
                 "만들지 않는다. 등재는 **마스터 큐 한 곳으로만** 간다(단일 writer 는 서버). "
                 "[중요] **다만 「직접 처리」 차선은 여기에 있다** — 아래 분기를 보라.")),
        "",
        "[중요] **판단 기준은 소스 파일이다.** 매니페스트의 컨텍스트 문서·도메인 규범은 *어디를 볼지*",
        "알려주는 지도이지 사실의 원천이 아니다 — 시그니처·멤버명·enum 은 **선언부를 열어 확인**한다.",
        "규범과 소스가 어긋나면 **소스가 이긴다.**",
        "",
        *(["[중요] **기록은 네가 쓰지 않는다.** 분산 작업의 작업 기록(history)은 work 이 "
           "종결될 때 **큐가 자동으로** 남긴다(단일 writer 는 서버다). 네가 또 쓰면 중복이고, "
           "실제로 토큰이 막는다 — 쓰기 대행은 403 이 사유와 함께 온다(실측). "
           "[중요] **대신 읽는 것은 네 일이다**: 작업 시작 직전에 `find_recipes`(관습) · "
           "`get_anti_patterns`(거절된 접근) · `find_history`(과거 결정)를 부른다. "
           "[주의] `supersedes` 가 달린 기록은 **뒤집힌 결정**이다 — 옛것을 근거로 삼으면 "
           "되돌린 것을 되돌린다.",
           "",
           "[중요] **이게 네가 로컬 모델보다 나은 지점이다.** Ollama 모델은 파일을 못 읽어 규범만 주면",
           "`CurrentStep`(실제는 `Step`) 같은 **한 글자 차이**를 지어낸다(실측). 너는 헤더를 열 수",
           "있으니 **정확한 선언을 뽑아 모델에게 넣어 주고**, 돌아온 것을 소스와 대조한다.",
           "",
           "[중요] **너 혼자 다 하지 않는다.** 대량 생성은 로컬 LLM/`agy` 에 위임하고 **너는 검증한다** —",
           "위임 결과의 \"완료\" 를 믿지 말고 산출물을 본다. 결정적 게이트가 최종 판정이다."]
          if facts.role == "worker" else
          ["[중요] **등록 전에 매니페스트의 결손을 읽는다.** *\"검색 결과가 없다\"* · *\"규범 grounding",
           "없이 진행된다\"* 가 적혀 있으면 그대로 보내지 말고 먼저 고친다 — 워커는 그 반쪽 근거로 짠다.",
           "",
           "[중요] **작업이 끝나면 되먹임을 남긴다** (원전 α′ 규약) — 코드 작업은 종료 직전(사용자",
           "최종 승인 후) `log_writer_signal`, 비자명한 의사결정·아키텍처 변경 직후엔 `log_history`.",
           "trivial(오탈자·단순 리네이밍)은 안 쓴다. 누락되면 그 작업의 패턴은 학습되지 않는다."]),
        "",
        ("[중요] **`git clean`·`reset --hard`·`main` 직접 push 금지.** 사람이 편집 중인 미커밋 파일이 "
         "있을 수 있고 `.uasset` 은 되살릴 수 없다. 작업은 `attempt/<task_id>/<workshop>/<ts>` 에서."
         if facts.role == "worker" else
         "\n".join([
             "[중요] **분기 — 직접 처리 vs 분해·분배** (기준은 클래스 수 · 사용자 2026-12-25, `#1474`).",
             "**결정은 사용자다.** Redmine 일감이면 `ax-issue` 로 플랜까지 마친 다음에 묻는다.",
             "",
             "| 요청 | 어디서 |",
             "|---|---|",
             "| 「X 기능 구현해줘」·「이 코드 리팩터링」 — **작업할 클래스가 하나** "
             "| **여기서 직접 처리한다** — 요청한 기계가 하는 것이 빠르다 |",
             "| 「X 시스템 추가」·「Y 기능 만들어줘」 — **작업할 클래스가 둘 이상**"
             "(새로 만들든 고치든) | 분산 작업을 제안하고, 하겠다고 하면 마스터에 등재(`ax-request`)한다 |",
             "",
             "애매하면 **a/b/c 를 모두 제시하고 사용자가 고른다** — a) 마스터 등재로 분산 · "
             "b) 여기서 직접 작성(브랜치 격리 없이 즉시, `main` 또는 사용자 지정 브랜치) · "
             "c) 작은 단위로 쪼개 직접 처리.",
             "",
             "[중요] **옵션을 환경 상태로 자동 거르지 말 것** (원전 BLOCKING) — 마스터 큐가 죽어 "
             "있어도 a 를 빼지 않는다. MCP 미연결은 환경 마찰이지 영구 제약이 아니다. 복구는 "
             "마스터에서 한다.",
             "",
             "이유(원전): 다중 클래스를 한 번에 직접 쓰면 **의사코드 단계 없이 본문까지 써버려 "
             "분산이 무의미해지고**, 반대로 모든 다중 클래스 작업을 큐에 박으면 **빠른 일회성 "
             "작업까지 오버헤드**다.",
             "",
             "[주의] **등재는 마스터 큐 한 곳으로만** — 원전의 이유 그대로: 워커 PC 가 work 를 "
             "등재하면 동일 큐가 여러 곳에 생겨 진실의 원천이 깨진다(그래서 로컬 `task_queue` "
             "등록을 2026-08-20 제거했다).",
             "",
             "[주의] 직접 처리해도 **사람이 편집 중인 트리다** — `git clean`·`reset --hard`·`main` "
             "강제 push 금지. 미커밋 `.uasset` 은 되살릴 수 없다.",
         ])),
        "",
        # 🔴 [중요] **파견된 조각에는 동의가 이미 나 있다** (실측 2026-09-12).
        #    이 조항이 **관리 블록 안에** 있는 이유: 본문은 사람 글이라 재배달이 덮지 않는다.
        #    이미 배달된 기계에 닿으려면 여기여야 한다.
        #    [주의] **워커에게만 준다** — 요청자 트리는 사람이 편집 중이고, 거기서 에이전트가
        #    묻지 않고 고치는 것이 더티 체크가 막던 사고다(기존 가드가 이 실수를 잡았다).
        *(([
        "🔴 [중요] **파견된 조각 작업(`ax-work`)은 「고치기 전 동의」가 이미 났다.** 사람이 "
        "요청자에서 골조를 만들고 **등재한 것 자체가 승인**이고, 지시문이 고칠 파일을 "
        "**이름으로 지정**해서 온다. 지정된 파일의 `[DOC]`/`[PSEUDO]` 본문을 채우는 것은 "
        "**묻지 말고 진행한다.**",
        "",
        "[주의] **실측 2026-09-12** — `.2` 의 codex 가 구현 계획까지 정확히 세워 놓고 "
        "*\"AGENTS.md 규약상 … 승인해 주세요\"* 로 멈춰 **같은 조각이 4번 실패**했다. "
        "비대화형이라 승인해 줄 사람이 없어 `RESULT: BLOCKED` 로 끝난다. 모델이 규칙을 어긴 "
        "것이 아니라 **정직하게 따른 것**이고, 규칙에 예외가 없던 것이 결함이었다.",
        "",
        "[주의] 예외는 **지시문이 지정한 파일**까지다 — 목록 밖 파일·`.uproject`·`Config` 는 "
        "그대로 동의가 필요하다(`#298` 의 교훈이 그 자리다).",
        "",
        ] if facts.role != "requester" else [])),
        MD_END,
    ]
    return "\n".join(lines)


def merge_claude_md(existing: str, project: str, facts: HostFacts) -> str:
    """[중요] **관리 블록만 갈아끼운다.** 없으면 정본 본문 + 블록을 만든다.

    사용자 지시(2026-08-09): *"워커들이 클로드.md 파일이 없다면 생성하거나 있으면 마이그레이션
    하면서 추가할 내용을 고민해야겠지"*.

    - 파일이 없다 → `/init` 산출 정본 본문 + 관리 블록
    - 파일이 있고 마커가 있다 → **마커 사이만** 교체. 사람이 쓴 나머지는 그대로 둔다
    - 파일이 있고 마커가 없다 → **맨 뒤에 블록만 덧붙인다.** 기존 내용을 덮지 않는다
    """
    block = managed_block(project, facts)
    if not (existing or "").strip():
        return claude_md_body(project).rstrip() + "\n\n" + block + "\n"
    if MD_BEGIN in existing and MD_END in existing:
        # [중요] **블록이 여러 개면 전부 걷어내고 하나만 남긴다.** 읽기 실패로 두 번 붙은 파일이
        # 실제로 나왔다(`.2`, 2026-08-09). 병합이 스스로 고칠 수 있어야 한다.
        head = existing.split(MD_BEGIN)[0]
        rest = existing.split(MD_END)[-1]
        while MD_BEGIN in rest:
            rest = rest.split(MD_END)[-1] if MD_END in rest else rest.split(MD_BEGIN)[0]
        return head.rstrip() + "\n\n" + block + rest
    return existing.rstrip() + "\n\n" + block + "\n"


def apply_codex_identity(text: str) -> tuple:
    """진입 문서를 **codex 의 것으로** 고친다. `(고친 글, 못 찾은 원문들)` (`#402`).

    [중요] **멱등** — 바꾼 글이 이미 있으면 「못 찾았다」가 아니다. 정본이 나중에 도구 중립으로
    바뀌어도 이 함수가 시끄러워지지 않는다.
    [주의] 못 찾은 것은 **조용히 넘기지 않는다** — 호출자가 배달 출력에 싣는다. 정본 머리글이
    바뀌면 그 사실이 사람 눈에 닿아야 한다(안 보이는 산출물은 없는 것으로 읽힌다).
    """
    out = text
    missed = []
    for src, dst in spec.CODEX_ENTRY_SUBS:
        if src in out:
            out = out.replace(src, dst)
        elif dst not in out:
            missed.append(src)
    return out, tuple(missed)


def codex_entry_text(agents_prev: str, claude_merged: str, project: str,
                     facts: HostFacts) -> str:
    """`AGENTS.md` 에 넣을 글. **비어 있으면 `CLAUDE.md` 병합 결과를 시드로 쓴다** (`#402`).

    [중요] **규칙을 `deliver` 안에 묻지 않는다** — 묻으면 유닛이 못 잡고, 이 저장소는 그렇게
    비어 있던 구현을 이미 한 번 겪었다(`#232`: 주석은 *"deliver 가 지운다"* 인데 코드가 없었다).

    셋으로 갈린다 — `merge_claude_md` 와 같은 규약이다:
      - 없다      → `CLAUDE.md` 병합 결과 **그대로** (codex 는 계층 로드를 안 하므로 자족해야 한다)
      - 마커 있다 → 마커 사이만 교체. 사람이 쓴 나머지는 그대로
      - 마커 없다 → 맨 뒤에 블록만 덧붙인다
    """
    if not (agents_prev or "").strip():
        return apply_codex_identity(claude_merged)[0]
    return merge_claude_md(agents_prev, project, facts)


def _remote_rm_dir(facts: HostFacts, rel: str) -> str:
    """홈 기준 디렉토리를 **재귀 삭제**하고 사라졌는지 되확인한다. `"<rel> [완료]"` 또는 사유.

    ## [중요] 왜 생겼나 — 「지운다」가 주석에만 있었다 (`#232`, 실측 2026-09-02)

    `spec.DEPRECATED_SKILLS` 주석은 *"`plan` 이 제거 항목으로 들고, `deliver` 가 지운다"* 였는데
    **`deliver` 에 지우는 코드가 없었다.** `plan` 은 매번 *"지우는 것은 아직 이 명령이 하지
    않는다 (#232)"* 를 찍고 있었고, `check` 는 남은 것을 이름으로 답하고 있었다 — 즉 두 표면은
    정직했고 **구현만 비어 있었다.** `ax-work` 배달을 멈춘 날 `check` 가 *"폐지 스킬이 남아
    있다: ax-work"* 로 잡아 드러났다.

    [중요] **fail-open** — 삭제 실패가 배달을 막지 않는다. 배달의 본업은 「놓는 것」이고, 못
    지운 것은 `check` 가 다음에 이름으로 잡는다. 반대로 fail-closed 면 지우기 실패 하나가
    배달 전체를 세운다.
    [주의] **디렉토리째 지운다** — `SKILL.md` 만 지우면 빈 디렉토리가 남아 스킬 목록에 이름이
    계속 보인다.
    """
    root = facts.home
    if facts.windows:
        target = f"{root}\\{rel.replace('/', chr(92))}"
        cmd = f'if exist "{target}" rmdir /s /q "{target}"'
        probe = f'if exist "{target}" (echo LEFT) else (echo GONE)'
    else:
        target = f"{root}/{rel}"
        cmd = f"rm -rf {shlex.quote(target)}"
        probe = f"test -e {shlex.quote(target)} && echo LEFT || echo GONE"
    rc, out = _ssh(facts.host, facts.user, cmd)
    if rc != 0:
        return f"{rel} [주의] 삭제 실패 (rc={rc}) — {(out or '')[:80]}"
    _rc2, got = _ssh(facts.host, facts.user, probe)
    if "GONE" not in (got or ""):
        # [중요] 「지웠다」를 되확인 없이 말하지 않는다 — 그 습관이 이 결함을 낳았다
        return f"{rel} [주의] 지웠는데 아직 있다 — {(got or '').strip()[:60]}"
    return f"{rel} [완료]"


# ── 폐기 페이로드 (`#861`) ────────────────────────────────────────────────────
#    선언은 `spec.DEPRECATED_PAYLOAD` 하나다. 지우기(`deliver`)·잔존 판정(`check`)·목록(`plan`)이
#    모두 `retired_payload_for` 를 부른다 — 셋이 갈라지지 않게 한다(`removals_for` 와 같은 결).

RETIRED_LEFT = "AX_RETIRED_LEFT="
RETIRED_DONE = "AX_RETIRED_DONE"


def retired_payload_for(role: str) -> tuple:
    """이 역할의 기계에서 지울 폐기 페이로드(배달 상대경로). 지금 배달 대상인 것은 뺀다."""
    return spec.retired_payload_for(payloads_for(role))


def _retired_rel(dest: str) -> str:
    """배달 상대경로 → 체크아웃 기준 상대경로."""
    return f"{AX_DIR}/lib/{PAYLOAD_PKG}/{dest}"


def _remote_rm_checkout_file(facts: HostFacts, rel: str) -> str:
    """체크아웃 기준 **파일**을 지우고 사라졌는지 되확인한다. `"<rel> [완료]"` 또는 사유.

    `_remote_rm_dir` 과 같은 계약이다 — **fail-open**(삭제 실패가 배달을 막지 않는다, 남은 것은
    `check` 가 이름으로 잡는다)이고 「지웠다」는 LEFT/GONE 되읽기 뒤에만 말한다.
    [주의] 홈이 아니라 **체크아웃** 기준이다 — 페이로드는 `<checkout>/.ax/lib/` 에 놓인다.
    """
    target = _write_target(facts, rel, "checkout")
    if facts.windows:
        cmd = f'if exist "{target}" del /f /q "{target}"'
        probe = f'if exist "{target}" (echo LEFT) else (echo GONE)'
    else:
        cmd = f"rm -f {shlex.quote(target)}"
        probe = f"test -e {shlex.quote(target)} && echo LEFT || echo GONE"
    rc, out = _ssh(facts.host, facts.user, cmd)
    if rc != 0:
        return f"{rel} [주의] 삭제 실패 (rc={rc}) — {(out or '')[:80]}"
    _rc2, got = _ssh(facts.host, facts.user, probe)
    if "GONE" not in (got or ""):
        return f"{rel} [주의] 지웠는데 아직 있다 — {(got or '').strip()[:60]}"
    return f"{rel} [완료]"


def retired_payload_query_command(facts: HostFacts, names: tuple) -> str:
    """폐기 페이로드 잔존 조회 — 남은 것마다 `AX_RETIRED_LEFT=<배달경로>`, 끝에 `AX_RETIRED_DONE`.

    [중요] 끝 표식이 없으면 「조회 실패」다. 출력이 비었다고 「없다」로 읽지 않는다.
    """
    if facts.windows:
        tests = "; ".join(
            "if(Test-Path -LiteralPath '"
            + _write_target(facts, _retired_rel(n), "checkout").replace("'", "''")
            + f"'){{'{RETIRED_LEFT}{n}'}}" for n in names)
        return ('powershell -NoProfile -Command "$ErrorActionPreference=\'Stop\'; '
                f"try {{ {tests}; '{RETIRED_DONE}' }} "
                "catch { Write-Output ('AX_RETIRED_ERROR='+$_.Exception.Message); exit 1 }\"")
    tests = " ; ".join(
        f"{{ test -e {shlex.quote(_write_target(facts, _retired_rel(n), 'checkout'))} "
        f"&& echo {RETIRED_LEFT}{n} ; }}" for n in names)
    return f"{tests} ; echo {RETIRED_DONE}"


def retired_payload_status(rc: int, out: str, names: tuple) -> dict:
    """조회 결과 → `{"known", "left", "error"}`. 조회 실패를 부재로 접지 않는다 (`#861`)."""
    lines = [x.strip() for x in (out or "").splitlines() if x.strip()]
    if rc != 0 or RETIRED_DONE not in lines:
        return {"known": False, "left": [],
                "error": f"폐기 페이로드 조회 실패 rc={rc}: {(out or '').strip()[:160] or '(응답 없음)'}"}
    left = [x[len(RETIRED_LEFT):] for x in lines
            if x.startswith(RETIRED_LEFT) and x[len(RETIRED_LEFT):] in names]
    return {"known": True, "left": left, "error": ""}


def check_retired_payload(facts: HostFacts) -> tuple:
    """`check` 용 판정 — `(ok, note)`. 남아 있거나 **조회가 실패하면** 실패다 (`#861`)."""
    names = retired_payload_for(facts.role)
    if not names:
        return True, ""
    rc, out = _ssh(facts.host, facts.user, retired_payload_query_command(facts, names))
    st = retired_payload_status(rc, out, names)
    if not st["known"]:
        return False, f" · [실패] {st['error']}"
    if st["left"]:
        return False, (f" · [실패] 폐기 페이로드가 남아 있다: {', '.join(st['left'])} "
                       f"(#861 — deliver 가 지운다)")
    return True, f" · 폐기 페이로드 {len(names)}종 없음(정리됨)"


def check_daemon_processes(facts: HostFacts) -> tuple:
    """`check` 용 — 실행 중인 `worker_daemon`·`claimer` 프로세스. `(ok, note)` (`#861` T5).

    조회 실패도, 프로세스가 하나라도 있어도 실패다. [중요] **종료하지 않는다** — 보고만 한다.
    """
    from client.init import residency as R
    rc, out = _ssh(facts.host, facts.user, R.daemon_process_query_command(facts))
    st = R.daemon_process_status(rc, out)
    if not st["known"]:
        return False, f" · [실패] {st['error']}"
    if st["pids"]:
        return False, (f" · [실패] 데몬 프로세스가 돌고 있다 pid={','.join(st['pids'])} "
                       "(#861 — 자동 종료하지 않는다, 사람이 확인)")
    return True, " · 데몬 프로세스 없음"


def _remote_write(facts: HostFacts, rel: str, content: str, *, base: str = "home") -> str:
    """원격 파일 쓰기 + **되읽어 sha256 대조.** 불일치면 예외.

    `base` — `"home"`(스킬) · `"checkout"`(config·부산물) · **`"abs"`**(`rel` 이 이미 절대경로).
    체크아웃 경로는 머신마다 다르므로 **레지스트리에서 온 값**(`facts.path`)을 쓴다. 코드에
    박지 않는다. `"abs"` 는 골조 게이트가 **격리된 worktree** 에 쓸 때 쓴다(소 1.1.5) —
    home 도 checkout 도 아닌 자리라서다.
    """
    want = hashlib.sha256(content.encode("utf-8")).hexdigest()
    target = _write_target(facts, rel, base)
    # 🔴 `#655` — 배달 시작 때 한 번에 받아 둔 원격 해시가 이미 같으면 쓰지 않는다. 그 해시가
    #    곧 「되읽어 대조」의 증거다(같은 sha256 을 같은 자리에서 읽었다). 받아 둔 값이 없으면
    #    종전 경로 그대로다.
    key = (facts.host, facts.user, target)
    cache = _DELIVERY_CACHE.get()
    if cache is not None and cache.hashes.get(key) == want:
        cache.unchanged += 1
        return target
    if facts.windows:
        parent = target.rsplit("\\", 1)[0]
        mk = f'if not exist "{parent}" mkdir "{parent}"'
    else:
        parent = target.rsplit("/", 1)[0]
        mk = f"mkdir -p {shlex.quote(parent)}"
    rc, out = _ssh(facts.host, facts.user, mk)
    if rc != 0:
        raise BundleError(f"{facts.host}: 디렉토리 생성 실패 — {out[:120]}")

    # [중요] **scp 로 보낸다.** 처음엔 stdin 파이프를 썼는데 윈도우에서 두 번 물렸다:
    #   ⑴ `Set-Content -Encoding utf8` 이 **BOM 을 붙이고 CRLF 로 바꿔** 해시가 어긋났다
    #      (실측: 기대 62fc57b5 / 실측 3f797be7)
    #   ⑵ base64 + `[Console]::In.ReadToEnd()` 로 바꿨더니 **18KB 에서 stdin 이 안 닫혀 타임아웃**
    # scp 는 바이트를 그대로 옮기고 인코딩·줄바꿈을 건드리지 않는다. [중요] **검증이 두 번 다
    # 잡았다** — 없었으면 조용히 다른 파일이 배달됐을 것이다.
    import tempfile
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="", suffix=".ax",
                                     delete=False) as tf:
        tf.write(content)
        tmp = tf.name
    try:
        p = subprocess.run(
            ["scp", "-q", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", *_mux_opts(),
             tmp, f"{facts.user}@{facts.host}:{target}"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=SSH_TIMEOUT)
    except (subprocess.SubprocessError, OSError) as e:
        raise BundleError(f"{facts.host}: 전송 실패 — {e}") from e
    finally:
        try:
            Path(tmp).unlink()
        except OSError:
            pass
    if p.returncode != 0:
        raise BundleError(f"{facts.host}: 전송 실패 — {(p.stderr or '')[:160]}")

    # [중요] 되읽어 대조한다. "썼다" 는 보고를 믿지 않는다.
    back = (f'powershell -Command "(Get-FileHash -LiteralPath \'{target}\' '
            f'-Algorithm SHA256).Hash"' if facts.windows
            else f"sha256sum {shlex.quote(target)} | cut -d' ' -f1")
    rc, got = _ssh(facts.host, facts.user, back)
    got = (got or "").strip().lower()
    if rc != 0 or got != want:
        raise BundleError(f"{facts.host}: 해시 불일치 — 기대 {want[:12]} 실측 {got[:12] or '없음'}")
    if cache is not None and key in cache.hashes:
        cache.hashes[key] = want              # 받아 둔 값이 낡지 않게 — 방금 쓴 것이 정본이다
    return target


def _write_target(facts: HostFacts, rel: str, base: str = "home") -> str:
    """`_remote_write` 가 쓰는 원격 절대경로. 미리 해시를 받을 목록도 이것으로 만든다(두 벌 금지)."""
    if base == "abs":
        # [중요] 절대경로는 그대로 쓴다. 해시 대조 전송은 그대로 재사용한다 — 그 검증이 실제로
        #    두 번(BOM/CRLF · stdin 미종료) 조용한 배달 사고를 잡았다.
        return rel.replace("/", chr(92)) if facts.windows else rel
    root = facts.home if base == "home" else facts.path
    return (f"{root}\\{rel.replace('/', chr(92))}" if facts.windows
            else f"{root}/{rel}")


# 🔴 `#655` — 배달 한 번 동안만 사는 원격 해시 표. `(host, user, 원격경로) → sha256`.
#    호출별로 격리하며 중첩 호출은 끝날 때(예외여도) 바깥 호출의 표를 복원한다.
@dataclass
class _DeliveryCache:
    hashes: dict = field(default_factory=dict)
    unchanged: int = 0


_DELIVERY_CACHE: ContextVar = ContextVar("ax_delivery_cache", default=None)
_PREFETCH_CHUNK = 6000                      # cmd.exe 명령 한도(8191자) 아래로 자른다


def remote_hashes(facts: HostFacts, targets: list) -> dict:
    """원격 파일들의 sha256 을 **연결 한 번에** 받는다 (`#655`). 없는 파일은 결과에 없다.

    [주의] 실패는 빈 결과다 — 그러면 모든 파일이 종전처럼 쓰이고 되읽힌다(느려질 뿐 틀리지 않는다).
    """
    out: dict = {}
    if not targets:
        return out
    chunks, cur, size = [], [], 0
    for t in targets:
        if cur and size + len(t) + 8 > _PREFETCH_CHUNK:
            chunks.append(cur)
            cur, size = [], 0
        cur.append(t)
        size += len(t) + 8
    if cur:
        chunks.append(cur)
    for chunk in chunks:
        if facts.windows:
            lst = ",".join("'" + t.replace("'", "''") + "'" for t in chunk)
            cmd = ('powershell -NoProfile -Command "$ErrorActionPreference=\'SilentlyContinue\'; '
                   f"foreach($p in @({lst})){{if(Test-Path -LiteralPath $p -PathType Leaf)"
                   "{(Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash+'|'+$p}}\"")
        else:
            cmd = "sha256sum -- " + " ".join(shlex.quote(t) for t in chunk) + " 2>/dev/null; true"
        rc, text = _ssh(facts.host, facts.user, cmd)
        if rc != 0:
            continue
        for line in (text or "").splitlines():
            line = line.strip()
            if facts.windows:
                h, _, path = line.partition("|")
            else:
                h, _, path = line.partition("  ")
            if len(h) == 64 and path:
                out[path.strip()] = h.lower()
    return out


def write_file(facts: HostFacts, path: str, content: str, *, base: str = "abs") -> str:
    """공개 이름 — 원격에 파일 하나를 쓰고 **해시로 대조**한다. 골조 게이트가 쓴다."""
    return _remote_write(facts, path, content, base=base)


# 이름의 선언은 `spec.MCP_BY_ROLE` 다 (#266) — 여기서는 그 한 항목의 이름만 꺼낸다.
MCP_SERVER_NAME = spec.MCP_BY_ROLE["requester"][0]


def mcp_entry_for(facts: HostFacts) -> dict:
    """`.mcp.json` 의 ax-client 항목. [중요] 경로는 상대·슬래시 — cwd 가 체크아웃 루트다.

    Windows는 프로브한 Python 절대경로를 쓴다. Codex 샌드박스에서 사용자별 `py` 런처가
    ``No installed Python found!`` 로 실패한 실측(2026-09-20) 때문이다. 경로를 코드에
    박는 것이 아니라 초기화 때 기계에서 재며, 옛 호출자만 호환 폴백 `py`를 쓴다.
    """
    return {"command": (facts.python or "py") if facts.windows else (facts.python or "python3"),
            "args": [f"{AX_DIR}/lib/{PAYLOAD_PKG}/clientside/client_mcp.py"]}


def merge_mcp_json(prev_text: str, facts: HostFacts) -> str:
    """기존 `.mcp.json` 에 ax-client 항목만 넣는다 — **사람이 쓴 다른 항목은 보존**한다
    (CLAUDE.md 관리 블록과 같은 규약, 원전 install_config.ps1 도 같은 방식이었다).

    [중요] 기존 파일이 깨진 JSON 이면 **덮지 않고 멈춘다** — 덮으면 사람 내용이 사라지고,
    그게 배달이 저지를 수 있는 최악이다.
    """
    txt = (prev_text or "").strip()
    if txt:
        try:
            data = json.loads(txt)
        except ValueError as e:
            raise BundleError(
                f"{facts.host}: 기존 .mcp.json 이 깨진 JSON 이다 — 덮지 않는다. "
                f"사람이 확인할 것 ({e})") from e
        if not isinstance(data, dict):
            raise BundleError(f"{facts.host}: 기존 .mcp.json 최상위가 객체가 아니다 — 덮지 않는다")
    else:
        data = {}
    servers = data.setdefault("mcpServers", {})
    servers[MCP_SERVER_NAME] = mcp_entry_for(facts)
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


# 분산 작업 티켓 도구 (`#1386`). 티켓이 없는 파견의 승인 목록에는 넣지 않는다 — `.2` 의 codex 는 `codex.cmd` 라
# 인자 전체가 cmd 한도 안이어야 하고(실측 7996자 통과 · 8146자 실패), 도구마다 승인 한 줄이 75자쯤 는다
WORK_TICKET_TOOLS = ("work_get_ticket", "work_start_ticket", "work_report_blocked")


def approved_tools(work_ticket: bool = False) -> tuple:
    """워커의 codex 에 승인할 도구. 티켓이 있는 파견은 티켓 도구만 쓴다."""
    return WORK_TICKET_TOOLS if work_ticket else tuple(t for t in client_tool_names() if t not in WORK_TICKET_TOOLS)


def client_tool_names() -> tuple:
    """배달되는 클라 MCP 가 **실제로 노출하는** 도구 이름. 선언은 `TOOLS` 하나다 (`#402`).

    ## [중요] 왜 여기서 읽나 — 목록이 두 벌이 되면 안 된다

    비대화형 `codex exec` 는 `approval: never` 라 MCP 도구 호출을 거절한다(실측 2026-09-12:
    *"MCP tool call requires approval, but approval policy is never"*). 도구마다
    `approval_mode = "approve"` 가 있어야 통과하고 — 🔴 **서버 단위 키는 안 먹는다**(실측) —
    마스터가 그 목록을 알아야 한다. 여기에 이름을 베껴 두면 도구가 늘 때 조용히 낡는다.

    [중요] **import 가 안전하다** — 이 파일에는 `if __name__ == "__main__"` 가드가 있어
    모듈로 읽어도 stdio 루프가 돌지 않는다(확인하고 고른 경로다). 단일 파일이고 패키지
    내부 import 가 없다는 그쪽 제약이 여기서는 이점이 된다.
    [주의] **실패하면 빈 튜플이 아니라 예외다** — 승인 플래그가 조용히 비면 워커가 도구를
    못 부르는데 아무 표면에도 안 나타난다(`#385` 와 같은 침묵).
    """
    import importlib.util
    src = Path(__file__).resolve().parents[2] / "client" / "runtime" / "client_mcp.py"
    if not src.is_file():
        raise BundleError(f"클라 MCP 원본이 없다: {src}")
    spec_ = importlib.util.spec_from_file_location("_ax_client_mcp_probe", src)
    mod = importlib.util.module_from_spec(spec_)
    spec_.loader.exec_module(mod)
    names = tuple(t["name"] for t in getattr(mod, "TOOLS", []) if isinstance(t, dict) and t.get("name"))
    if not names:
        raise BundleError(f"{src} 에서 TOOLS 이름을 읽지 못했다 — 승인 플래그를 만들 수 없다")
    return names


def codex_approval_flags(server: str = "", *, work_ticket: bool = False) -> str:
    """`codex exec` 에 실을 **도구별 승인** `-c` 플래그들. 없으면 빈 문자열.

    [중요] **파일이 아니라 명령줄이다** — `runner.py` 가 `windows.sandbox`·`network_access` 를
    같은 방식으로 못 박는 것과 같은 근거다(*"앱이 관리하는 파일을 고치지 않는다"*).
    `codex mcp add` 로는 이 키를 쓸 수 없기도 하다(실측).
    [주의] `--approve-for-me` 를 쓰지 않는다 — 승인 경로에 **LLM 자동 검토**가 들어간다.
    결정론 게이트가 LLM 판단보다 앞선다는 이 저장소의 원칙과 어긋난다.
    """
    srv = server or MCP_SERVER_NAME
    return " ".join(f'-c mcp_servers.{srv}.tools.{t}.approval_mode="approve"'
                    for t in approved_tools(work_ticket))


def codex_mcp_cmd(facts: HostFacts, name: str) -> str:
    """원격에서 부를 `codex mcp add` 한 줄. [중요] **조립하는 자리는 여기 하나다.**

    `.mcp.json` 항목과 **같은 `mcp_entry_for` 에서** 나온다 — 두 도구에 다른 명령이 등록되면
    한쪽만 도는 상태가 조용히 생긴다(`hook_entry` 가 같은 이유로 한 자리로 모였다).
    """
    e = mcp_entry_for(facts)
    return f"codex mcp add {name} -- {e['command']} " + " ".join(e["args"])


CODEX_PROJECT_CONFIG_REL = ".codex/config.toml"
CODEX_MCP_BEGIN = "# BEGIN AX MANAGED MCP"
CODEX_MCP_END = "# END AX MANAGED MCP"


def _codex_project_env_vars(project: str, facts: HostFacts, name: str) -> list[str]:
    if project == "AXCluster" and facts.role == "worker" and name == MCP_SERVER_NAME:
        return ["AX_NODE_TICKET_GRANT"]
    return []


def codex_project_mcp_text(existing: str, facts: HostFacts, name: str, *, project: str = "") -> str:
    """프로젝트 `.codex/config.toml` 의 AX 관리 MCP 블록 (`#699`)."""
    text = existing or ""
    if CODEX_MCP_BEGIN in text and CODEX_MCP_END in text:
        before = text.split(CODEX_MCP_BEGIN, 1)[0].rstrip()
        after = text.split(CODEX_MCP_END, 1)[1].lstrip()
        text = (before + "\n\n" + after).strip()
    table = f"[mcp_servers.{name}]"
    if table in text:
        raise BundleError(f"{CODEX_PROJECT_CONFIG_REL} 에 사람이 관리하는 `{table}` 가 "
                          "있어 AX 블록을 넣지 않는다")
    entry = mcp_entry_for(facts)
    env_vars = _codex_project_env_vars(project, facts, name)
    env_line = f"env_vars = {json.dumps(env_vars)}\n" if env_vars else ""
    block = (f"{CODEX_MCP_BEGIN}\n{table}\n"
             f"command = {json.dumps(entry['command'], ensure_ascii=False)}\n"
             f"args = {json.dumps(list(entry['args']), ensure_ascii=False)}\n"
             f"{env_line}{CODEX_MCP_END}\n")
    return ((text + "\n\n") if text else "") + block


def codex_mcp_get(facts: HostFacts, name: str, *, project: bool = False) -> dict:
    """codex 가 **실제로 보는** MCP 항목. 없으면 빈 dict.

    🔴 [중요] **rc 로 판정하지 않는다** — 실측 2026-09-12: 없는 이름에도 `codex mcp get` 은
    **rc=0** 을 내고 본문에 `Error: No MCP server named …` 를 찍는다. 그래서 **JSON 파싱
    성공 여부**가 판정이다. (마스터는 py3.10 이라 `tomllib` 이 없어 config.toml 직접 파싱은
    선택지가 아니었다 — 이 경로가 그것도 같이 푼다.)
    """
    prefix = ((f'cd /d "{facts.path}" && ') if facts.windows else
              (f"cd {shlex.quote(facts.path)} && ")) if project else ""
    rc, out = _ssh(facts.host, facts.user, f"{prefix}codex mcp get {name} --json")
    if rc != 0:
        return {}
    try:
        got = json.loads(out or "")
    except ValueError:
        return {}                      # `Error: No MCP server named …` 가 여기로 온다
    return got if isinstance(got, dict) else {}


def codex_mcp_matches(got: dict, facts: HostFacts) -> bool:
    """codex 가 보는 항목이 우리가 등록하려던 것과 같은가. **비교 자리도 하나다.**"""
    tr = (got or {}).get("transport") or {}
    want = mcp_entry_for(facts)
    return (tr.get("type") == "stdio" and tr.get("command") == want["command"]
            and list(tr.get("args") or []) == list(want["args"]))


def codex_mcp_add(facts: HostFacts, name: str) -> str:
    """codex 에 MCP 하나를 등록하고 **되읽어 대조**한다. 사람이 읽을 한 줄을 돌려준다.

    [중요] **fail-open** — 실패가 배달을 막지 않는다(`_remote_rm_dir` 과 같은 판단). 배달의
    본업은 놓는 것이고, 못 붙은 것은 `check` 가 다음에 이름으로 잡는다.
    [중요] **멱등** — 실측 2026-09-12: 같은 이름으로 다시 부르면 **덮어쓴다**(중복 항목이
    생기지 않는다). 그리고 기존 `config.toml` 의 주석·`[windows]`·`[projects]`·`[plugins]` 는
    보존된다 — 그래서 우리가 TOML 을 편집하지 않는다(`.2` 의 `sandbox = "unelevated"` 를
    날릴 위험이 없다, `#401`).
    [주의] **침묵하지 않는다** — 걸었는지와 왜 안 걸었는지를 둘 다 찍는다. 그 침묵이
    2026-08-29~31 이틀을 태웠다(리포트 44).
    """
    if not facts.codex:
        return f"{name} [주의] 건너뜀 — 이 기계에 codex 가 없다 (probe 의 `codex --version` 실패)"
    rc, out = _ssh(facts.host, facts.user, codex_mcp_cmd(facts, name))
    if rc != 0:
        return f"{name} [주의] 등록 실패 (rc={rc}) — {(out or '').strip()[:120]}"
    got = codex_mcp_get(facts, name)
    if not got:
        return f"{name} [주의] 등록했다는데 `codex mcp get` 이 못 찾는다 — 사람이 확인할 것"
    if not codex_mcp_matches(got, facts):
        tr = got.get("transport") or {}
        return (f"{name} [주의] 등록됐지만 내용이 다르다 — "
                f"codex 가 보는 것: {tr.get('command')} {' '.join(tr.get('args') or [])}")
    return f"{name} [완료] codex mcp get 대조 통과"


def codex_project_mcp_add(facts: HostFacts, name: str, *, project: str = "") -> str:
    """프로젝트 로컬 Codex MCP를 쓰고 그 체크아웃에서 되읽는다 (`#699`)."""
    if not facts.codex:
        return f"{name} [주의] 건너뜀 — 이 기계에 codex 가 없다"
    sep = chr(92) if facts.windows else "/"
    path = f"{facts.path}{sep}{CODEX_PROJECT_CONFIG_REL.replace('/', sep)}"
    prev = _remote_read(facts, path)
    _remote_write(facts, CODEX_PROJECT_CONFIG_REL,
                  codex_project_mcp_text(prev, facts, name, project=project), base="checkout")
    got = codex_mcp_get(facts, name, project=True)
    if not got:
        return f"{name} [주의] 프로젝트 설정을 썼는데 codex 가 못 찾는다"
    if not codex_mcp_matches(got, facts):
        tr = got.get("transport") or {}
        return (f"{name} [주의] 프로젝트 설정과 다르다 — "
                f"{tr.get('command')} {' '.join(tr.get('args') or [])}")
    required_env_vars = _codex_project_env_vars(project, facts, name)
    actual_env_vars = got["transport"].get("env_vars") or []
    if any(variable not in actual_env_vars for variable in required_env_vars):
        return f"{name} [주의] 프로젝트 MCP 환경변수 전달 설정이 빠졌다"
    return f"{name} [완료] 프로젝트 `.codex/config.toml` 대조 통과"


def claude_local_key(facts: HostFacts) -> str:
    """`~/.claude.json` 의 `projects` 키 — 실측 2026-09-28 `.33`: 슬래시로 쓴 체크아웃 경로."""
    return facts.path.replace("\\", "/") if facts.windows else facts.path


def claude_mcp_local_cmd(facts: HostFacts, name: str) -> str:
    """체크아웃에서 부를 `claude mcp add --scope local` 한 줄. **조립 자리는 여기 하나다.**

    `.mcp.json` 항목·codex 등록과 **같은 `mcp_entry_for`** 에서 나온다. `remove` 를 먼저 부르는
    이유: `add` 는 같은 이름이 있으면 거절한다 — 재배달이 멱등이어야 한다(없으면 remove 가
    실패하지만 `&`/`;` 로 이어 add 는 그대로 돈다).
    """
    e = mcp_entry_for(facts)
    add = f"claude mcp add --scope local {name} -- {e['command']} " + " ".join(e["args"])
    rm = f"claude mcp remove --scope local {name}"
    if facts.windows:
        return f'cd /d "{facts.path}" && ({rm} >nul 2>&1 & {add})'
    return f"cd '{facts.path}' && {{ {rm} >/dev/null 2>&1; {add}; }}"


def claude_mcp_local_get(facts: HostFacts, name: str) -> dict:
    """로컬 스코프에 **실제로 적힌** 항목. 없으면 빈 dict.

    🔴 [중요] **속성 이름은 따옴표로 감싼다** — `mcpServers.ax-client` 는 PowerShell 이 `-client`
    를 빼기로 읽어 **파싱 오류로 통째로 죽고** 빈 출력 → 「없다」로 판정됐다(실측 2026-09-29 `.33`,
    등록은 돼 있었다). 가짜 SSH 유닛은 이 파싱을 못 본다 — 명령 문자열 자체를 테스트가 고정한다.
    [중요] `claude mcp get` 을 쓰지 않는다 — 그 명령은 서버에 **접속을 시도**해 느리고, 접속
    실패도 출력에 섞인다(실측). 판정할 것은 「등록됐나」이지 「지금 붙나」가 아니다 — 그래서
    Claude 가 읽는 파일의 그 항목만 뽑는다(파일 전체를 가져오지 않는다 — 사람의 기록이 있다).
    """
    key = claude_local_key(facts)
    if facts.windows:
        # 🔴 [중요] `-Encoding UTF8` — Windows PowerShell 5.1 은 지정이 없으면 UTF-8 파일을 시스템
        #    코드페이지(CP949)로 읽는다. 한글 대화 기록이 깨지며 따옴표까지 먹어 `ConvertFrom-Json` 이
        #    죽고, 빈 출력이 「등록 안 됨」으로 판정됐다(실측 2026-10-04 `.2`: 60,855자 근처 파싱 실패 ·
        #    `claude mcp get` 은 Connected · 파이썬으로 읽으면 항목이 있다).
        ps = ("$j=Get-Content -Raw -Encoding UTF8 $env:USERPROFILE\\.claude.json | ConvertFrom-Json; "
              "$p=$j.projects.PSObject.Properties | Where-Object { $_.Name -eq '" + key + "' }; "
              "if ($p) { $p.Value.mcpServers.'" + name + "' | ConvertTo-Json -Compress }")
        cmd = 'powershell -NoProfile -Command "' + ps + '"'
    else:
        cmd = ("python3 -c \"import json,os;d=json.load(open(os.path.expanduser('~/.claude.json')));"
               f"print(json.dumps(((d.get('projects') or {{}}).get('{key}') or {{}})"
               f".get('mcpServers',{{}}).get('{name}') or {{}}))\"")
    _rc, out = _ssh(facts.host, facts.user, cmd)
    try:
        got = json.loads((out or "").strip() or "{}")
    except ValueError:
        return {}
    return got if isinstance(got, dict) else {}


def claude_mcp_local_matches(got: dict, facts: HostFacts) -> bool:
    want = mcp_entry_for(facts)
    return (got.get("command") == want["command"]
            and list(got.get("args") or []) == list(want["args"]))


def claude_mcp_local_add(facts: HostFacts, name: str) -> str:
    """로컬 스코프 등록 + **되읽어 대조** (`#693`). fail-open — `codex_mcp_add` 와 같은 판단."""
    if not facts.claude:
        return f"{name} [주의] 건너뜀 — 이 기계에 claude 가 없다"
    # 🔴 `#655` — 이미 같은 항목이면 지우고 다시 넣지 않는다(실측 2026-10-07: `.2` 에서 매번 1.7초).
    #    등록 내용은 `mcp_entry_for` 의 command·args 뿐이고 `claude_mcp_local_matches` 가 정확히 그
    #    둘을 대조하므로, 「같다」는 판정은 재등록 뒤 되읽기와 같은 증거다.
    pre = claude_mcp_local_get(facts, name)
    if pre and claude_mcp_local_matches(pre, facts):
        return f"{name} [완료] 이미 같다 — 재등록 생략 · ~/.claude.json 대조 통과 (.mcp.json 은 안 건드림)"
    rc, out = _ssh(facts.host, facts.user, claude_mcp_local_cmd(facts, name))
    if rc != 0:
        return f"{name} [주의] 로컬 등록 실패 (rc={rc}) — {(out or '').strip()[:120]}"
    got = claude_mcp_local_get(facts, name)
    if not got:
        return f"{name} [주의] 등록했다는데 ~/.claude.json 에 없다 — 사람이 확인할 것"
    if not claude_mcp_local_matches(got, facts):
        return f"{name} [주의] 등록됐지만 내용이 다르다 — {got.get('command')} {got.get('args')}"
    return f"{name} [완료] 로컬 스코프 등록 · ~/.claude.json 대조 통과 (.mcp.json 은 안 건드림)"


def hook_entry(matcher: str, rel: str, timeout: int, facts: HostFacts) -> dict:
    """`settings.json` 에 들어갈 훅 항목 한 벌. 🔴 [중요] **만드는 자리는 여기 하나다.**

    쓰는 쪽(`merge_settings_json`)과 검사하는 쪽(`client/__main__.py check`)이 **각자**
    같은 dict 를 조립하고 있었다. `spec.HOOK_OPTIONS`(=`asyncRewake`)가 붙었을 때 쓰는 쪽만
    갱신됐고, 검사기는 정확 일치 비교라 **정상 배달을 「훅 미등록」으로 답했다**(실측
    2026-09-10 `.33`). 선언이 하나면 조립도 하나여야 한다 — 그래야 다음에 필드가 늘어도
    한쪽만 낡지 않는다.
    """
    return {"matcher": matcher,
            "hooks": [{"type": "command",
                       "command": hook_command_for(rel, facts),
                       "timeout": timeout,
                       **spec.HOOK_OPTIONS.get(rel, {})}]}


def hook_command_for(rel: str, facts: HostFacts) -> str:
    """훅 스크립트를 부르는 명령. [중요] **인터프리터도 경로도 원격 기준**이다.

    원전은 `sys.executable` 을 박았지만(`setup.py:325`) 그건 훅을 **설치하는 기계와 도는 기계가
    같았기** 때문이다. 우리는 마스터(리눅스)가 `.33`(윈도우)에 배달하므로 마스터의
    `sys.executable` 을 박으면 **없는 경로**가 등록된다. `mcp_entry_for` 와 같은 판단을 쓴다 —
    윈도우는 `py`(맨 `python` 은 스토어 스텁이라 버전도 안 찍는다, 실측된 함정).

    🔴 [중요] **경로는 절대경로다** (2026-09-20 에 뒤집혔다). 종전에는 상대경로였고 근거는
    주석에 *"훅의 cwd 는 체크아웃 루트다"* 라고 적혀 있었다 — **그 전제가 틀렸다.** 훅의
    cwd 는 **그 세션의 현재 작업 디렉터리**이고, 그것은 세션 도중에도 움직인다.

    [중요] 실제로 움직인 것은 사람이 아니라 **모델**이었다 (`.33` 트랜스크립트):
    세션이 Bash 로 `cd …\\NS\\Source\\NS` 를 돌린 11:22:55 에 `workingDirectory` 가 바뀌고,
    **32초 뒤 11:23:24 에 첫 차단**이 났다 — 그 전에는 실패가 0이다. 그 뒤
    `py .claude/hooks/pending_works.py` 가 파일을 못 찾아 **파이썬 인터프리터가 exit 2** 를
    냈고, `UserPromptSubmit` 에서 exit 2 는 「프롬프트 차단」이라 **사람의 질문 5회가 막히고
    사라졌다**(11:23~11:25).

    [주의] **입구는 `cd` 하나다** (실측 2026-09-20, 종전 서술 정정). 하위 폴더에서 세션을
    **여는** 것은 같은 자리를 밟지 않는다 — 그 세션은 부모의 `.claude/settings.json` 을
    아예 안 읽어 **우리 훅이 하나도 안 실린다**(루트에서 연 세션은 실린다: 훅이 찍은
    `[에디터 MCP]` 줄이 모델에 그대로 들어갔다). 재현 때 그 입구에서도 막힌 것은
    `--settings` 로 훅을 명시해 넣었기 때문이고, 그것은 입구가 아니라 동작 확인이었다.

    [중요] **스크립트는 죄가 없다** — `pending_works.py` 에 `sys.exit` 는 0건이고 실패해도
    한 줄 찍고 정상 종료한다. 즉 「훅을 fail-open 으로 고친다」는 이 고장을 못 고친다.
    고장난 자리는 **부르는 명령**이다.

    [주의] `$CLAUDE_PROJECT_DIR` 은 대안이 **아니다.** 같은 조건에서 재 봤다
    (2026-09-20, `claude -p` + 프로브 훅):

        PROJDIR='C:/Users/USER/Documents/NS/Source/NS'  ← 체크아웃 루트가 아니다
        CWD='…\\Source\\NS'  PAYLOAD_CWD='…\\Source\\NS'

    셋이 전부 같은 하위 폴더였다. 그래서 cwd 에 기대지 않는 값은 **레지스트리가 아는
    체크아웃 경로**(`facts.path`) 하나뿐이다.

    [주의] 종전 주석이 걱정한 *"체크아웃이 옮겨지면 조용히 죽는다"* 는 남는다 — 다만
    **조용하지 않다.** 경로의 정본은 레지스트리이고, 옮기면 등록을 고쳐 재배달해야 하며
    그 전에 `check` 가 훅 불일치로 먼저 운다(`hook_entry` 를 양쪽이 같이 쓴다).
    [중요] 짝이 있다 — 훅 **안쪽**의 cwd 의존은 `hooks/hook_paths.checkout_root` 가 끊는다.
    """
    root = str(facts.path or "").replace("\\", "/").rstrip("/")
    if not root:
        # [주의] 경로를 모르면 **조용히 상대경로로 물러나지 않는다** — 그게 이 고장이었다.
        raise BundleError(f"{facts.host}: 체크아웃 경로가 비어 훅 명령을 못 만든다 "
                          f"(레지스트리의 workshop path 를 확인할 것)")
    return f"{'py' if facts.windows else 'python3'} {_hook_path_arg(f'{root}/{rel}')}"


def _hook_path_arg(path: str) -> str:
    """공백이 있으면 따옴표로 감싼다 — 없으면 그대로 둔다.

    [주의] 늘 감싸지 않는 이유는 **기존 등록과 모양을 바꾸지 않기** 위해서다. `check` 는
    문자열 정확 일치로 보므로 모양이 바뀌면 멀쩡한 배달이 「미등록」으로 잡힌다.
    """
    return f'"{path}"' if " " in path else path


def merge_settings_json(prev_text: str, facts: HostFacts, init=None) -> str:
    """기존 `.claude/settings.json` 에 **관리 훅만** 넣는다 — 사람 것은 보존한다 (`#337`).

    원전 `watcher/setup.py:315 _merge_managed_hooks` 이식. 그쪽과 같은 규약이다:
    스크립트 경로를 marker 로 삼아 **우리 항목만 걷어내고 새로 얹는다.** 사용자가 등록한 다른
    훅은 순서까지 그대로 앞에 남는다.

    [중요] 기존 파일이 깨진 JSON 이면 **덮지 않고 멈춘다** — `merge_mcp_json` 과 같은 판단이고,
    덮으면 사람 내용이 사라진다(배달이 저지를 수 있는 최악).
    [주의] **`settings.local.json` 은 이 함수가 절대 만지지 않는다** — 원전 분담이 그렇고
    (`history/2026-03-28_1550`), `.33` 의 그 파일에는 사람의 MCP 토글이 들어 있다.
    """
    txt = (prev_text or "").strip()
    if txt:
        try:
            data = json.loads(txt)
        except ValueError as e:
            raise BundleError(
                f"{facts.host}: 기존 {spec.SETTINGS_REL} 이 깨진 JSON 이다 — 덮지 않는다. "
                f"사람이 확인할 것 ({e})") from e
        if not isinstance(data, dict):
            raise BundleError(
                f"{facts.host}: 기존 {spec.SETTINGS_REL} 최상위가 객체가 아니다 — 덮지 않는다")
    else:
        data = {}

    wanted = spec.managed_hooks_for(facts.role, init)
    hooks = data.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise BundleError(f"{facts.host}: {spec.SETTINGS_REL} 의 `hooks` 가 객체가 아니다 — 덮지 않는다")

    for event, matcher, rel, timeout in wanted:
        entries = hooks.get(event) or []
        if not isinstance(entries, list):
            raise BundleError(
                f"{facts.host}: {spec.SETTINGS_REL} 의 `hooks.{event}` 가 배열이 아니다 — 덮지 않는다")
        # marker 는 스크립트 경로 — 우리가 앞서 넣은 것만 걷어낸다 (사람 것은 남는다)
        kept = [e for e in entries
                if not any(rel in str(h.get("command", ""))
                           for h in (e.get("hooks") or []) if isinstance(h, dict))]
        kept.append(hook_entry(matcher, rel, timeout, facts))
        hooks[event] = kept
    if not hooks:
        data.pop("hooks", None)          # 빈 키를 남기지 않는다 (역할에 훅이 없을 때)
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


# 스킬 원본 자리 — 테스트가 임시 폴더로 바꿀 수 있게 한 곳에 둔다(`#890` T4)
SKILLS_SRC = Path(__file__).with_name("skills")


def skill_text(name: str = SKILL_NAME, file: str = spec.SKILL_FILE) -> str:
    p = SKILLS_SRC / name / file
    if not p.is_file():
        raise BundleError(f"스킬 원본이 없다: {p}")
    return p.read_text(encoding="utf-8")


def skill_files(name: str = SKILL_NAME) -> tuple:
    """이 스킬이 배달하는 파일 — `SKILL.md` + `reference/`·`scripts/` 바로 아래 파일 (`#890` T4).

    배달(`_deliver`)·미리 받을 해시(`delivery_targets`)·검사(`check`)·계획(`plan`)이 **이 목록 하나**를
    돈다 — 갈라지면 배달은 됐는데 검사가 안 보는 파일이 생긴다. 숨김 파일·`__pycache__` 는 뺀다.
    [주의] 번들 밖 파일(하위 폴더 더 깊이·다른 폴더)은 여기서 조용히 빼지 않고 `validate_spec` 이 말한다.
    """
    root = SKILLS_SRC / name
    out = [spec.SKILL_FILE]
    for d in spec.SKILL_BUNDLE_DIRS:
        p = root / d
        if p.is_dir():
            out += sorted(f"{d}/{x.name}" for x in p.iterdir()
                          if x.is_file() and not x.name.startswith("."))
    return tuple(out)


def _skill_layout_problems(name: str) -> list:
    """번들 규약 위반(`#890` T4) — 허용 폴더 밖 · 두 단계 이상 · 텍스트로 못 읽는 파일."""
    root = SKILLS_SRC / name
    bad = []
    if not root.is_dir():
        return bad
    for x in root.iterdir():
        if x.name.startswith(".") or x.name == "__pycache__":
            continue
        if x.is_file() and x.name != spec.SKILL_FILE:
            bad.append(f"스킬 {name}: 번들 밖 파일 {x.name} — reference/ 나 scripts/ 에 둔다")
        elif x.is_dir() and x.name not in spec.SKILL_BUNDLE_DIRS:
            bad.append(f"스킬 {name}: 허용되지 않은 폴더 {x.name}/ — reference/·scripts/ 만 배달된다")
        elif x.is_dir():
            for y in x.iterdir():
                if y.name.startswith(".") or y.name == "__pycache__":
                    continue
                if y.is_dir():
                    bad.append(f"스킬 {name}: {x.name}/{y.name}/ — 번들은 한 단계 깊이만 배달된다")
                else:
                    try:
                        y.read_text(encoding="utf-8")
                    except (UnicodeDecodeError, OSError) as e:
                        bad.append(f"스킬 {name}: {x.name}/{y.name} 를 UTF-8 텍스트로 못 읽는다 — {type(e).__name__}")
    return bad


def validate_spec(init=None) -> tuple:
    """선언과 저장소가 어긋난 곳을 **이름으로** 돌려준다. 빈 튜플이면 온전하다 (#266).

    [중요] **실측이 만든 함수다** (2026-08-22). `config.yaml` 에 없는 스킬을 선언해 `plan` 을
    돌렸더니 `skill_text` 의 `BundleError` 가 그대로 올라와 **생 트레이스백으로 죽었고**, 그
    바람에 뒤 호스트(`.43`)는 계획조차 나오지 않았다. 사유를 말해야 하는 자리에서 스택을
    보여주는 것은 *"거부도 200 + ok:false 로 말한다"* 관례에 어긋난다.

    [주의] 남의 기계를 하나도 건드리기 **전에** 부른다 — 절반 배달이 가장 고치기 어렵다.
    """
    problems = []
    root = SKILLS_SRC
    for role in spec.SKILLS_BY_ROLE:
        for n in spec.skills_for(role, init):
            if not (root / n / "SKILL.md").is_file():
                problems.append(f"[{role}] 선언한 스킬의 원본이 없다: {n} "
                                f"({root / n / 'SKILL.md'})")
            problems += [f"[{role}] {p}" for p in _skill_layout_problems(n)]
    return tuple(dict.fromkeys(problems))


def payload_text(rel: str) -> str:
    """배달할 모듈 원문. `rel` 은 **저장소 루트 기준** 상대경로 (#263 부터).

    [중요] **저장소가 SSOT 다.**
    [주의] 기준이 `master/` 에서 저장소 루트로 바뀐 이유는 배달물이 `master/` 밖에도 살기
    때문이다(`client/runtime/`). 인자를 `payload_pairs()` 의 **둘째**로 받으면 자동으로 맞는다.
    """
    p = Path(__file__).resolve().parents[2] / rel
    if not p.is_file():
        raise BundleError(f"배달할 모듈이 없다: {p}")
    return p.read_text(encoding="utf-8")


def payload_dirs(role: str) -> tuple:
    """페이로드가 필요로 하는 **패키지 디렉토리**들 (`__init__.py` 를 놓을 자리).

    [중요] `__init__.py` 가 없으면 나머지는 임포트되지 않는 파일 더미가 된다 — 배달은 성공한
    것처럼 보이고 쓸 때 죽는다.
    [주의] **배달 위치 기준**이다 (#262) — 저장소 배치가 아니라 클라에 놓이는 자리를 센다.
    """
    dirs = {""}
    for dest in payloads_for(role):
        parent = str(Path(dest).parent)
        if parent not in (".", ""):
            dirs.add(parent)
    return tuple(sorted(dirs))


def payload_pairs(role: str) -> tuple:
    """이 역할이 받을 `(배달 상대경로, 저장소 경로)` 쌍들 (#262).

    [중요] **쓸 자리는 첫째, 읽을 원문은 둘째**다 — `workshop_files()` 와 순서가 같다.
    하나로 쓰면 저장소 재배치가 배달 위치를 끌고 간다 — 그것이 이 함수가 생긴 이유다.
    """
    if role not in PAYLOAD_BY_ROLE:
        raise BundleError(f"모르는 role: {role!r} (가능: {', '.join(PAYLOAD_BY_ROLE)})")
    return PAYLOAD_BY_ROLE[role]


def payloads_for(role: str) -> tuple:
    """이 역할이 받을 파이썬 모듈의 **배달 상대경로** (#262 이후 뜻이 하나다).

    [중요] 모르는 역할은 예외 (`skills_for` 와 같은 이유).
    [주의] 원문을 읽으려면 이 값이 아니라 `payload_pairs()` 의 첫째를 써야 한다 — 지금은 두
    값이 같아서 구별이 안 보이지만, 저장소가 재배치되면(#263·#264) 갈린다.
    """
    return tuple(dest for dest, _src in payload_pairs(role))


PAYLOAD_INIT = (
    '"""마스터가 배달한다. [중요] **손으로 고치지 말 것** — 다음 배달에 덮인다.\n\n'
    "저장소(`master/work/`)가 SSOT 이고 여기는 사본이다. 쓰는 법:\n\n"
    "    py -c \"import sys; sys.path.insert(0, '.ax/lib'); "
    'from axmaster.work import review\"\n"""\n'
)


# ─────────────────────────────────────────────────────────────
# 작업장 자산 (#226 4번) — 원전 `watch.exe` 가 첫 실행에 만들던 `.claude/` 구조
#
# [중요] **원전은 이것을 zip 에 넣지 않았다** — `build.bat` 이 zip 직전에 agents·skills·hooks 를
#    일부러 rmdir 하고, `watch.exe` 가 설치 시 **생성**했다(정본은 `watcher/agent_defs.py` 등
#    생성기). 우리는 생성기 대신 **저장소의 파일**을 정본으로 둔다 — 같은 배포 모델이고,
#    파일이면 diff·리뷰·3자 동기가 그대로 붙는다.
# [중요] **역할은 requester 뿐이다** (실측 2026-08-20: `.2`·`.43` 에 `.claude/agents`·`skills`
#    **0건**). 이 자산은 사람이 대화로 쓰는 절차이고, 워커는 마스터의 SSH push 로 돈다(`#320`).
#    워커에게도 필요해지면 그때 칸을 늘린다 — 안 쓰는 곳에 미리 뿌리지 않는다.
# [주의] `agents`·`skills`·`rules`·`hooks` 는 **파일째 관리**한다(원전도 매 실행 재생성했다).
#    반면 `.claude/CLAUDE.md` 는 **마커 블록만** 바꾼다 — 사람이 쓴 나머지를 날리지 않는다.
WORKSHOP_ROLES = ("requester",)
_MD_WS = spec.md_block("workshop")            # 선언은 spec.MD_BLOCKS (#266)
WORKSHOP_MD_REL = _MD_WS.rel
WS_BEGIN = _MD_WS.begin
WS_END = _MD_WS.end


def workshop_dir() -> Path:
    return Path(__file__).with_name("workshop")


def workshop_by_project_dir(project: str) -> Path:
    """프로젝트 고유 작업장 자산 자리 (`#292`).

    [중요] **공통 자산과 프로젝트 고유 자산은 다른 것이다.** 전수 실측 2026-08-24: 자산 29개 중
    `rules/mission-editor-mcp.md` 하나가 **NS 에 없는 클래스와 구조를 사실로 서술**했다
    (`AMissionPrefab` · `SeptetTiles[0..6]` 7개 헥스 타일 · `FMissionTaskInfo[]`).
    나머지 5개의 언급은 **발화 예시**라 거짓 서술이 아니다 — 부류를 갈라서 하나만 옮겼다.
    """
    return Path(__file__).with_name("workshop_by_project") / project


def workshop_files(role: str, project: str = "", init=None) -> tuple:
    """이 역할이 받을 작업장 자산 — `(체크아웃 기준 상대경로, 저장소 절대경로)` 목록.

    [중요] `CLAUDE.md` 는 여기서 **제외**한다 — 병합 대상이라 쓰는 방식이 다르다.
    [중요] **공통 + 프로젝트 고유**를 합친다 (`#292`). 같은 상대경로면 프로젝트 것이 이긴다 —
    프로젝트가 공통을 덮을 수 있어야 한다(그 반대는 뜻이 없다).
    [주의] `project` 를 안 주면 공통만 간다 — 폴백으로 **남의 프로젝트 자산을 보내지 않는다.**
    """
    if role not in WORKSHOP_ROLES:
        return ()
    out: dict = {}
    for root in (workshop_dir(), workshop_by_project_dir(project) if project else None):
        if root is None or not root.is_dir():
            continue
        for sub in ("agents", "skills", "rules", "hooks"):
            d = root / sub
            if not d.is_dir():
                continue
            for f in sorted(d.rglob("*")):
                if f.is_file() and not is_build_residue(f):
                    out[f".claude/{f.relative_to(root).as_posix()}"] = f
    if init is not None and getattr(init, "code", False):
        # `kind: code`(`#695` P6)는 훅 스크립트 전부와 UE 전제가 없는 스킬(`#1535`) — 선언은 `spec` 에 있다
        out = {k: v for k, v in out.items() if spec.in_code_workshop(k)}
    elif init is not None and getattr(init, "index_only", False):
        # 색인 전용(`#693`)은 검색 힌트 훅만 — 선언은 `spec.INDEX_ONLY_WORKSHOP` 하나다
        out = {k: v for k, v in out.items() if k in spec.INDEX_ONLY_WORKSHOP}
    return tuple(sorted(out.items()))


# [중요] **파이썬이 만드는 부산물은 배달하지 않는다** (`#374`, 2026-09-06).
# `hooks/` 는 이제 **import 되는 모듈**을 담는다(`pending_works.py` → `editor_mcp.py`).
# 그 순간 이 디렉토리 옆에 `__pycache__/*.pyc` 가 생기고, 위 `rglob("*")` 는 그것까지
# 쓸어 담아 **사람의 `.claude/hooks/` 로 배달한다.** 실측 2026-09-06: 테스트가 훅을 import
# 하자 `.pyc` 가 목록에 들어왔고, `workshop_text` 가 그 바이트를 utf-8 로 읽다
# `UnicodeDecodeError` 로 죽었다 — 즉 **배달 자체가 그 자리에서 실패한다.**
# [주의] 만드는 쪽도 막아 뒀지만(`sys.dont_write_bytecode`), 그것은 **우리 코드에서만** 듣는다.
#    사람이 손으로 `python hooks/editor_mcp.py` 를 한 번 돌리면 다시 생긴다. 여기가 마지막 문이다.
# [중요] **거르는 것은 부산물뿐이다** — 확장자 허용 목록으로 좁히지 않는다. 새 자산 종류가
#    조용히 빠지는 편이 부산물이 섞이는 것보다 나쁘고, 텍스트가 아닌 것이 남으면
#    `workshop_text` 가 **시끄럽게** 실패한다(그게 맞는 실패다).
_RESIDUE_DIRS = ("__pycache__",)
_RESIDUE_SUFFIXES = (".pyc", ".pyo")


def is_build_residue(path: Path) -> bool:
    """배달 목록에서 뺄 부산물인가 — 파이썬 바이트코드와 그 캐시 디렉토리."""
    return (any(part in _RESIDUE_DIRS for part in path.parts)
            or path.suffix.lower() in _RESIDUE_SUFFIXES)


def workshop_text(src: Path) -> str:
    """자산 원문. [중요] **바이트로 읽어 개행을 보존한다** — `read_text()` 는 개행을 번역해
    읽어서 CRLF 를 LF 로 바꿔 보낸다(실측 2026-08-20에 그렇게 한 번 틀렸다). `_remote_write` 는
    `newline=""` 로 쓰므로 문자열에 든 `\r\n` 이 그대로 나간다."""
    if not src.is_file():
        raise BundleError(f"배달할 작업장 자산이 없다: {src}")
    return src.read_bytes().decode("utf-8")


def with_newlines(text: str, *, windows: bool) -> str:
    """개행을 **한 종류로** 통일한다 (윈도우 → CRLF, 그 밖 → LF).

    [중요] **병합은 개행을 섞는다.** `_remote_read` 는 `read_text()` 로 읽어 CRLF 를 **LF 로
    번역**하고(그 함수의 계약이다), 정본 파일은 CRLF 다 — 그대로 이어 붙이면 한 파일에 두
    종류가 섞인다(실측 2026-08-20: 배달 후 CRLF 362 + LF 172, 크기 172바이트 감소).
    [주의] **해시 대조는 이걸 못 잡는다** — 보낸 것과 도착한 것이 같은지만 재기 때문에,
    *"보낸 것 자체가 섞여 있었다"* 는 통과한다. 그래서 쓰기 직전에 통일한다.
    """
    flat = text.replace("\r\n", "\n").replace("\r", "\n")
    return flat.replace("\n", "\r\n") if windows else flat


def domain_map_section(project: str) -> str:
    """AgentWatch 블록 끝에 끼우는 **동적 절** — 이 프로젝트의 도메인 맵 (원전 이식).

    🔴 [중요] **이건 원전에 있던 조각인데 이식 때 빠졌다.** 원전은
    `watcher/setup.py:480~521` 이 프로젝트의 도메인 문서를 훑어 표를 **만들고**,
    `:534` 가 `PROJECT_CLAUDE_MD_SECTION.replace(END, dynamic_section + END)` 로 끼운다.
    우리는 생성기를 안 가져오고 **ModularStage 로 렌더된 표를 정적 템플릿에 박았다.**

    그래서 모든 프로젝트의 요청자가 **남의 도메인 맵을 자기 것으로** 읽었다 —
    실측 2026-09-20 `.33`: NS 세션이 `AlphaCoreGameFramework`·`ProjectAlpha_UiViewManagement`
    를 자기 도메인으로 읽는 동안 `list_domains()` 는 **빈 목록**을 돌려줬다. 두 사실이
    한 세션 안에서 정면으로 어긋났고, 사람이 그것을 「서버 초기화 문제」로 의심했다.

    [중요] **도메인이 없으면 빈 문자열이다** — 원전도 `if not entries: return ""` 다.
    빈 표를 내보내는 게 아니라 **절 자체를 안 만든다.** NS 가 지금 그 경우다.

    [주의] **컬럼은 원전을 베끼지 않았다.** 원전은 컨텍스트 도메인 `.md` frontmatter 의
    `tags` 를 실었지만 우리 정본은 `ontology/domains/<D>/domain.yaml` 이고 **거기엔 tags 가
    없다.** 없는 것을 지어내느니 우리가 가진 것(tier·층 분포·객체 수)을 싣는다.
    """
    # [주의] 지연 임포트 — 배달 경로는 여태 yaml 도 레지스트리 경로도 필요로 하지 않았다.
    import yaml                                             # noqa: PLC0415
    from ..projects.config import projects_root             # noqa: PLC0415

    droot = projects_root() / project / "ontology" / "domains"
    if not droot.is_dir():
        return ""
    rows = []
    for d in sorted(x for x in droot.iterdir() if x.is_dir()):
        meta = d / "domain.yaml"
        if not meta.is_file():
            continue
        try:
            got = yaml.safe_load(meta.read_text(encoding="utf-8")) or {}
        except Exception:                                   # noqa: BLE001
            continue                                        # 깨진 한 건이 표 전체를 막지 않는다
        if not isinstance(got, dict):
            continue
        counts = got.get("layer_counts") or {}
        layers = " · ".join(f"{k} {v}" for k, v in sorted(counts.items()) if v) or "—"
        summary = " ".join(str(got.get("summary") or "").split())[:80]
        rows.append(f"| {got.get('domain') or d.name} | {got.get('tier', '—')} | "
                    f"{layers} | {len(got.get('objects') or [])}개 | {summary} |")
    if not rows:
        return ""                                           # 원전과 같다 — 절을 안 만든다
    return (
        "\n### 도메인 맵 (자동 생성 — 이 프로젝트의 온톨로지)\n\n"
        "| 도메인 | tier | 층 | 객체 | 개요 |\n"
        "|--------|------|----|------|------|\n"
        + "\n".join(rows)
        + "\n\n"
        "[주의] **이 표는 배달 시점의 스냅샷이다** — 확정은 `mcp__ax-client__list_domains()` 다.\n\n"
        "**기능 추가/변경 요청 시 워크플로우:**\n"
        "1. `mcp__ax-client__find_recipes` + `mcp__ax-client__get_anti_patterns` — "
        "작업 단위 가이드·회피 카탈로그 먼저\n"
        "2. `mcp__ax-client__search_context` — 관련 도메인 문서 검색 "
        "(도메인은 **시스템 수준 큰 그림**만 담당)\n"
        "3. `source_documents` 목록의 실제 코드를 읽고 작업 시작\n"
    )


def merge_workshop_md(existing: str, role: str, project: str = "", init=None) -> str:
    """`.claude/CLAUDE.md` — **마커 블록만** 정본으로 갈아끼운다.

    원전 `project_claude_md.py` 가 쓰던 `AgentWatch:Start/End` 마커를 그대로 쓴다.
    · 원격에 마커가 있으면 그 사이만 교체 (사람이 쓴 나머지는 그대로)
    · 마커가 없으면 **원격을 건드리지 않는다** — 어디가 관리 블록인지 모른 채 덮으면
      사람의 문서를 날린다. 대신 사유를 돌려준다(호출자가 사람에게 보여 준다)
    · 원격이 비었으면 정본을 그대로 놓는다
    """
    # 색인 전용(`#693`)은 짧은 정본을 쓴다 — 기본 정본은 분산 작업·UE 에이전트 안내라
    #    받은 세션이 없는 경로를 따라가게 된다. 마커는 같다(병합 규칙 한 벌).
    idx = init is not None and getattr(init, "index_only", False)
    # 🔴 `kind: code`(`#695`)는 **분산 작업이 있다** — 색인 전용 정본(「등재가 거절된다」)을 받으면
    #    요청자 세션이 그것을 사실로 읽고 등재를 멈춘다(실측 2026-09-30 `.33`: *"kind: index_only 로
    #    등록돼 있어 등재가 거절됩니다"*). 스킬·훅 표를 가를 때 이 정본 선택을 놓쳤다.
    code = init is not None and getattr(init, "code", False)
    src = workshop_dir() / ("CLAUDE.code.md" if code else "CLAUDE.index_only.md" if idx else "CLAUDE.md")
    if role not in WORKSHOP_ROLES or not src.is_file():
        return ""
    canon = workshop_text(src)
    if WS_BEGIN not in canon or WS_END not in canon:
        raise BundleError(f"정본 {WORKSHOP_MD_REL} 에 관리 마커가 없다 — 배달 대상이 아니다")
    # [중요] **동적 절을 End 마커 직전에 끼운다** — 원전 `setup.py:534` 와 같은 방식이다.
    #    `project` 를 안 주면(순수 유닛) 정적 정본 그대로다.
    if project and not idx:
        dyn = domain_map_section(project)
        if dyn:
            canon = canon.replace(WS_END, dyn + WS_END, 1)
    block = canon[canon.index(WS_BEGIN):canon.index(WS_END) + len(WS_END)]
    if not (existing or "").strip():
        return canon
    if WS_BEGIN in existing and WS_END in existing:
        head = existing[:existing.index(WS_BEGIN)]
        tail = existing[existing.index(WS_END) + len(WS_END):]
        return head + block + tail
    return ""          # [주의] 마커 없음 = 안 쓴다 (호출자가 사유를 싣는다)


def skills_for(role: str, init=None) -> tuple:
    """이 역할이 받을 스킬 이름들. [중요] 모르는 역할은 **빈 튜플이 아니라 예외**다 —
    조용히 아무것도 안 보내면 배달이 성공한 것처럼 보인다.

    `init` — `spec.ProjectInit`(프로젝트 절 오버레이). 안 주면 기본 표만 (#266).
    """
    if role not in SKILLS_BY_ROLE:
        raise BundleError(f"모르는 role: {role!r} (가능: {', '.join(SKILLS_BY_ROLE)})")
    return spec.skills_for(role, init)


INIT_TIMEOUT = 900


def run_init(facts: HostFacts, *, runner=None) -> dict:
    """체크아웃에서 `/init` 을 돌려 **프로젝트 유래 CLAUDE.md** 를 만든다 (레드마인 #64).

    [중요] **기본은 꺼져 있다** (`deliver(init=False)`). 실측 2026-08-09로 값을 재봤더니 값을 못 했다:

        /init 산출물   15,829자 · 클래스 언급 65 · 그래프 실재 39 · [중요] 22턴 $1.68
        payload 기본   13,325자 · 클래스 언급 55 · 그래프 실재 31 · 비용 0

    미상 목록이 **두 문서에서 글자까지 같았다** — `payload/CLAUDE.md` 자체가 예전 `/init`
    계열 산출물이기 때문이다. 새로 돌려 얻는 것은 클래스 언급 8개뿐이고 대가가 $1.68 이다.

    그러므로 값이 있는 경우는 하나다 — **payload 가 저장소 대비 낡았을 때**. 그때만
    `--init` 로 명시해 부른다. 그리고 **CLAUDE.md 가 없을 때만** 돈다(있으면 흔들지 않는다).

    왜 필요한가 — 사용자 지시였고(*"클론을 생성한 위치에서 클로드 `/init` 이 되어야 하고,
    거기 클로드 파일에 새로 추가되는 스킬이나 MCP 를 추가해줘야"*), **대가가 실측됐다**:
    프로젝트 컨텍스트가 없는 트리에서 에이전트가 방향을 잡느라 턴을 더 쓴다
    (8→5 · 12→10, 시간 26~35% 감소 · 리포트 11 §19).

    [주의] **일회성 비용이라 따로 보고한다.** 작업 비용에 섞으면 파견이 비싸 보인다.
    실패해도 배달을 막지 않는다 — AX 블록만으로도 동작은 한다(그 사실을 반환값에 적는다).
    """
    cd = f'cd /d "{facts.path}"' if facts.windows else f'cd "{facts.path}"'
    cmd = (f'{cd} && claude -p --output-format json --dangerously-skip-permissions '
           f'"/init"')
    run = runner or (lambda c: _ssh(facts.host, facts.user, c, timeout=INIT_TIMEOUT))
    rc, out = run(cmd)
    info = {"ran": True, "rc": rc, "cost_usd": 0.0, "turns": 0}
    t = (out or "").strip()
    if t.startswith("{"):
        try:
            d = json.loads(t)
            info["cost_usd"] = float(d.get("total_cost_usd") or 0.0)
            info["turns"] = int(d.get("num_turns") or 0)
        except (ValueError, TypeError):
            pass
    return info


def delivery_targets(project: str, facts: HostFacts, pinit) -> list:
    """이번 배달이 쓸 **고정 경로** 목록 — 미리 해시를 받을 대상 (`#655`).

    [주의] `deliver` 의 쓰기와 갈리면 **덜 건너뛸 뿐 틀리지 않는다** — 목록에 없는 파일은 종전대로
    쓰고 되읽는다. 그래서 여기는 「빠르게」의 목록이지 「무엇을 배달하나」의 정본이 아니다.
    """
    rels = [(CONFIG_REL, "checkout"), ("CLAUDE.md", "checkout"),
            (spec.CODEX_ENTRY_REL, "checkout"), (WORKSHOP_MD_REL, "checkout"),
            (".mcp.json", "checkout"), (spec.SETTINGS_REL, "checkout"),
            (f"{AX_DIR}/token", "checkout")]
    for n in skills_for(facts.role, pinit):
        for sf in skill_files(n):
            rels += [(r, "home") for r in spec.skill_rels(n, sf)]
            rels.append((spec.project_skill_rel(n, sf), "checkout"))
    if payload_pairs(facts.role):
        rels += [(f"{AX_DIR}/lib/{PAYLOAD_PKG}/{d + '/' if d else ''}__init__.py", "checkout")
                 for d in payload_dirs(facts.role)]
        rels += [(f"{AX_DIR}/lib/{PAYLOAD_PKG}/{dest}", "checkout")
                 for dest, _src in payload_pairs(facts.role)]
    rels += [(rel, "checkout") for rel, _src in workshop_files(facts.role, project, pinit)]
    seen, out = set(), []
    for rel, base in rels:
        t = _write_target(facts, rel, base)
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


def deliver(project: str, facts: HostFacts, *, dry_run: bool = False,
            init: bool = False, project_init=None) -> dict:
    """`_deliver` 에 **바뀐 것만 쓰기**를 얹는다 (`#655`, 사용자 2026-10-07).

    시작할 때 원격 해시를 연결 한 번에 받아 두고, 같은 파일은 디렉토리·scp·되읽기를 건너뛴다.
    결과에 `unchanged`(건너뛴 수)를 싣는다. 끄려면 `AX_DELIVER_ALL=1`.
    """
    import os
    # [중요] #831: 커밋 전에 기동한 프로세스는 메모리의 옛 코드로 배달하면서 도장만 새 HEAD 를 찍는다.
    #    미측정(drift=False)은 막지 않는다 — 재지 못한 것을 위반으로 만들지 않는다.
    if not dry_run:
        d = code_drift()
        if d["drift"]:
            msg = (f"실행 중 코드 {d['loaded']} ≠ 디스크 HEAD {d['disk']} — 이 프로세스는 커밋 전에 "
                   "기동했다. 서비스를 재기동하거나 CLI `python -m master.client update` 로 배달하라 (#831)")
            print(f"[배달 거절] {facts.host}: {msg}", file=sys.stderr)
            raise BundleError(msg)
    cache = _DeliveryCache()
    token = _DELIVERY_CACHE.set(cache)
    try:
        if dry_run or os.environ.get("AX_DELIVER_ALL") == "1":
            return _deliver(project, facts, dry_run=dry_run, init=init, project_init=project_init)
        pinit = spec.load_init(project) if project_init is None else project_init
        for t, h in remote_hashes(facts, delivery_targets(project, facts, pinit)).items():
            cache.hashes[(facts.host, facts.user, t)] = h
        r = _deliver(project, facts, dry_run=False, init=init, project_init=pinit)
        r["unchanged"] = cache.unchanged
        return r
    finally:
        _DELIVERY_CACHE.reset(token)


def _deliver(project: str, facts: HostFacts, *, dry_run: bool = False,
             init: bool = False, project_init=None) -> dict:
    """한 머신에 config + 스킬을 배달한다. [중요] **되읽어 대조까지가 배달이다.**

    [주의] **이름이 둘이라 헷갈리는 자리다.** `init` 은 원격에서 클로드 `/init` 을 돌릴지의
    **플래그**(`--init`)이고, `project_init` 은 `#266` 의 **사양 오버레이**(`spec.ProjectInit`)다.
    처음에 후자를 `init` 이라는 지역변수에 담아 **플래그를 가렸고**, 그러면 `--init` 없이도
    `/init` 이 도는 상태가 된다(실측 $1.68 짜리 호출이다). 이름을 갈라 둔 이유가 그것이다.

    `project_init` 을 주지 않으면 레지스트리에서 읽는다 — 그래서 **레지스트리 없이 부르려면
    명시**해야 한다(순수 유닛 테스트의 자리).
    """
    cfg = json.dumps(config_for(project, facts), ensure_ascii=False, indent=2) + "\n"
    # [중요] 프로젝트 절 오버레이 (#266) — 선언한 추가 스킬이 실제로 실리는 자리다. 선언이
    #    없으면 `EMPTY_INIT` 이라 종전과 **글자까지 같다**.
    pinit = spec.load_init(project) if project_init is None else project_init
    bad = validate_spec(pinit)
    if bad:
        raise BundleError("초기화 사양이 저장소와 어긋난다 (#266) — 배달하지 않는다:\n  "
                          + "\n  ".join(bad))
    if dry_run:
        return {"host": facts.host, "dry_run": True, "config_bytes": len(cfg),
                "skills": list(skills_for(facts.role, pinit)),
                "removed": list(spec.removals_for(facts.role, pinit)["skills"]),
                "retired_payload": list(retired_payload_for(facts.role)),
                "payload": list(payloads_for(facts.role)),
                "workshop": [rel for rel, _src in workshop_files(facts.role, project, pinit)],
                "entry_docs": spec.entry_docs_for(pinit),
                "mcp_scope": spec.mcp_scope_for(pinit)}
    # [중요] CLAUDE.md 는 **읽어서 병합**한다 — 덮어쓰면 사람이 쓴 것을 날린다
    md_path = (f"{facts.path}\\CLAUDE.md" if facts.windows else f"{facts.path}/CLAUDE.md")
    prev = _remote_read(facts, md_path)

    # [중요] 비어 있으면 **먼저 `/init`**, 그 위에 우리 블록을 얹는다 (#64).
    #    순서가 반대면 `/init` 이 우리 블록을 지우거나 감쌀 수 있다.
    init_info = {"ran": False}
    if init and not (prev or "").strip() and facts.claude:
        try:
            init_info = run_init(facts)
            prev = _remote_read(facts, md_path)          # /init 이 쓴 것을 다시 읽는다
        except Exception as e:                            # noqa: BLE001 — 배달을 막지 않는다
            init_info = {"ran": True, "error": f"{type(e).__name__}: {e}"}
    if init and not (prev or "").strip() and not facts.claude:
        init_info = {"ran": False, "error": "claude 가 없어 /init 을 돌릴 수 없다"}

    merged = merge_claude_md(prev, project, facts)
    written = {
        # [중요] config·부산물·CLAUDE.md 는 **체크아웃 안**, 스킬만 홈 (모듈 독스트링 참조)
        "config": _remote_write(facts, CONFIG_REL, cfg, base="checkout"),
        # 🔴 색인 전용(`#693`)은 **커밋된 진입 파일을 쓰지 않는다** — 사람의 작업 트리가 더러워진다
        "claude_md": (_remote_write(facts, "CLAUDE.md", merged, base="checkout")
                      if spec.entry_docs_for(pinit)
                      else f"건너뜀 — {spec.entry_docs_skip_why(pinit)}"),
        # 🔴 [중요] **도구마다 자동 로드 경로가 다르다** — 선언은 `spec.SKILL_HOMES` 하나다
        #    (`#385`, 실측 2026-09-08: codex 는 `~/.claude/skills/` 를 안 본다. 읽기는 되지만
        #    스킬로 안 잡혀서 지시문의 *"Follow the ax-work skill"* 이 빈 참조가 됐고,
        #    계약 없이 진행해 `[PSEUDO]` 가 남아 층1 이 막았다). **내용은 한 벌이다.**
        # `#890` T4 — 번들 파일(reference/·scripts/)도 같은 자리에 같은 한 벌로 간다
        "skills": [_remote_write(facts, rel, skill_text(n, sf))
                   for n in skills_for(facts.role, pinit) for sf in skill_files(n)
                   for rel in spec.skill_rels(n, sf)],
        "project_skills": [
            _remote_write(facts, spec.project_skill_rel(n, sf), skill_text(n, sf), base="checkout")
            for n in skills_for(facts.role, pinit) for sf in skill_files(n)],
        # [중요] **폐지분을 지운다** (`#232` 완결, 2026-09-02). 목록의 유일한 출처는
        #    `spec.removals_for` 다 — `plan`·`check` 가 부르는 그 함수여서 셋이 갈라지지 않는다.
        #    `keep_skills` 를 이미 존중하므로 프로젝트가 오버레이로 되살린 이름은 지우지 않는다.
        # [주의] 사용자가 손으로 만든 스킬은 목록에 없으므로 **영향받지 않는다**
        #    (원전 `DEPRECATED_SKILL_NAMES` 와 같은 계약). 도구별 자리를 **둘 다** 지운다.
        "removed": [_remote_rm_dir(facts, d)
                    for n in spec.removals_for(facts.role, pinit)["skills"]
                    for d in spec.skill_dirs(n)],
        "removed_codex": [_remote_rm_dir(facts, f".codex/skills/{n}")
                          for n in spec.removals_for(facts.role, pinit)["skills"]],
        # [중요] 파이썬 페이로드 — 패키지로 둬야 모듈의 **상대 임포트가 그대로** 산다.
        #    `__init__.py` 를 먼저 쓰지 않으면 나머지는 임포트되지 않는 파일 더미가 된다.
        # [중요] 파이썬 페이로드 — 저장소 배치를 미러링한다(상대 임포트가 그대로 산다).
        #    `__init__.py` 를 **먼저** 놓는다 — 없으면 나머지는 임포트 안 되는 더미다.
        "payload": ([_remote_write(facts,
                                   f"{AX_DIR}/lib/{PAYLOAD_PKG}/{d + '/' if d else ''}__init__.py",
                                   PAYLOAD_INIT, base="checkout")
                     for d in payload_dirs(facts.role)]
                    + [_remote_write(facts, f"{AX_DIR}/lib/{PAYLOAD_PKG}/{dest}",
                                     payload_text(src), base="checkout")
                       for dest, src in payload_pairs(facts.role)]
                    ) if payload_pairs(facts.role) else [],
        # 🔴 `#861` — 폐기된 상주 데몬 사본을 체크아웃에서 지운다(fail-open · 되읽어 확인).
        #    선언은 `spec.DEPRECATED_PAYLOAD`, 지금 배달 대상인 것은 빠진다.
        "retired_payload": [_remote_rm_checkout_file(facts, _retired_rel(n))
                            for n in retired_payload_for(facts.role)],
        "excluded": _ensure_ignored(facts),
        # `#787` ③ — 원격에서 지워진 브랜치의 원격추적 ref 를 워커 클론에 남기지 않는다
        "fetch_prune": ensure_fetch_prune(facts),
    }
    # 상주 데몬은 등록/갱신하지 않는다. 옛 등록 정리와 로그인 런처만 조정한다 (#861).
    written["residency"] = _register_residency(project, facts)

    # ── 진입 문서의 codex 판 (`#402`) ────────────────────────────────
    # 🔴 [중요] **codex 는 계층 로드를 하지 않는다** (실측 2026-09-08) — 그래서 두 진입 파일은
    #    각각 자족적이어야 한다. `AGENTS.md` 가 **비어 있으면 `CLAUDE.md` 병합 결과를 시드**로
    #    쓴다(사용자 결정 2026-09-12): codex 에 `/init` 서브커맨드가 없기도 하지만, 있더라도
    #    Claude 의 `/init` 산출물을 이미 갖고 있어 **두 번 태울 이유가 없다**(`#64` 의 비용).
    # [중요] **`facts.codex` 로 막지 않는다** — 스킬 배달과 같은 판단이다. probe 시점의 값으로
    #    막으면 나중에 codex 를 깐 기계에서 배달과 `check` 가 조용히 갈린다. 파일은 codex 가
    #    없으면 그냥 안 읽힐 뿐이고, `spec.GIT_EXCLUDES` 가 워킹트리 오염을 막는다.
    agents_prev = _remote_read(facts, (f"{facts.path}\\{spec.CODEX_ENTRY_REL}" if facts.windows
                                       else f"{facts.path}/{spec.CODEX_ENTRY_REL}"))
    if not spec.entry_docs_for(pinit, spec.CODEX_ENTRY_REL):
        written["agents_md"] = f"건너뜀 — {spec.entry_docs_skip_why(pinit)}"
    else:
        written["agents_md"] = _remote_write(
            facts, spec.CODEX_ENTRY_REL,
            codex_entry_text(agents_prev, merged, project, facts), base="checkout")
    if spec.entry_docs_for(pinit, spec.CODEX_ENTRY_REL) and not (agents_prev or "").strip():
        _missed = apply_codex_identity(merged)[1]
        if _missed:
            # [중요] 조용한 생략 금지 — 정본 머리글이 바뀌면 사람이 알아야 한다
            written["agents_md_subs"] = ("[주의] 정체성 교정 " + str(len(_missed))
                                         + "건을 못 찾았다: " + " · ".join(m[:40] for m in _missed))
    # ── 작업장 자산 (#226 4번) — 원전 watch.exe 가 생성하던 `.claude/` 구조 ─────────
    # [중요] **손으로 맞추던 것을 배달 경로에 넣는다.** 3번 재배선까지 저장소와 `.33` 을 scp 로
    #    맞췄고, 그 상태로는 조용히 갈린다(리포트 27 §13). 배달은 되읽어 해시 대조까지 한다.
    ws = workshop_files(facts.role, project, pinit)
    if ws:
        written["workshop"] = [_remote_write(facts, rel, workshop_text(src), base="checkout")
                               for rel, src in ws]
        # [주의] `.claude/CLAUDE.md` 는 **마커 블록만** — 사람이 쓴 나머지를 날리지 않는다.
        prev_ws = _remote_read(facts, (f"{facts.path}\.claude\CLAUDE.md" if facts.windows
                                       else f"{facts.path}/.claude/CLAUDE.md"))
        merged_ws = merge_workshop_md(prev_ws, facts.role, project, pinit)
        if merged_ws:
            # [중요] 개행 통일 — 병합이 섞기 때문이다 (`with_newlines` 독스트링 참조)
            written["workshop_md"] = _remote_write(
                facts, WORKSHOP_MD_REL, with_newlines(merged_ws, windows=facts.windows),
                base="checkout")
        else:
            # [중요] 조용히 건너뛰지 않는다 — 왜 안 썼는지 말한다.
            written["workshop_md"] = ("건너뜀 — 원격 `.claude/CLAUDE.md` 에 "
                                      f"`{WS_BEGIN}` 마커가 없다 (어디가 관리 블록인지 모른 채 "
                                      "덮으면 사람의 문서를 날린다)")
    # ── MCP 등록: **선언이 정한다** (`spec.MCP_BY_ROLE`) ─────────────
    #    [주의] 종전엔 `facts.role == "requester"` **하드코딩**이었다. 그래서 사양의
    #    `MCP_BY_ROLE["worker"]` 를 열어도 배달이 따라오지 않았다(실측 2026-08-23: 선언을
    #    바꾸고 배달했는데 워커에 `.mcp.json` 이 안 갔다). 선언과 배선이 **두 벌**이면 이런 일이
    #    조용히 난다 — 이제 한 곳(`mcp_for`)이 정한다.
    if spec.mcp_for(facts.role, pinit) and spec.mcp_scope_for(pinit) == "local":
        # 🔴 색인 전용(`#693`): `.mcp.json` 은 커밋된 사람 파일 → **로컬 스코프**로 등록한다
        written["mcp_json"] = "건너뜀 — 로컬 스코프로 등록 (.mcp.json 은 사람 것)"
        written["claude_mcp_local"] = [claude_mcp_local_add(facts, n)
                                       for n in spec.mcp_for(facts.role, pinit)]
    elif spec.mcp_for(facts.role, pinit):
        prev_mcp = _remote_read(facts, (f"{facts.path}\\.mcp.json" if facts.windows
                                        else f"{facts.path}/.mcp.json"))
        written["mcp_json"] = _remote_write(facts, ".mcp.json",
                                            merge_mcp_json(prev_mcp, facts), base="checkout")
    # ── codex MCP 등록 (`#699`) — 프로젝트 로컬 설정 ──────────────────
    #    홈 전역 `codex mcp add ax-client`는 다음 프로젝트 배달이 같은 이름을
    #    덮어써서 직전 프로젝트를 깨뜨렸다. 체크아웃의 `.codex/config.toml`을 쓴다.
    if spec.codex_mcp_for(facts.role, pinit):
        written["codex_mcp"] = [codex_project_mcp_add(facts, n, project=project)
                                for n in spec.codex_mcp_for(facts.role, pinit)]
    # ── 훅 등록: **파일을 놓는 것으로 끝나지 않는다** (`#337`) ──────────
    #    작업장 자산이 `.claude/hooks/` 를 보내지만 훅은 `settings.json` 의 `hooks` 키에
    #    등록돼야 돈다. 그 등록이 없어 `domain_hint.py` 가 배달된 채 죽어 있었다(실측
    #    2026-08-30). 선언은 `spec.MANAGED_HOOKS` 하나다.
    #    [주의] `settings.local.json` 은 건드리지 않는다 — 사람 것이다 (원전 분담).
    if spec.managed_hooks_for(facts.role, pinit):
        _set_rel = (spec.SETTINGS_REL.replace("/", chr(92)) if facts.windows
                    else spec.SETTINGS_REL)
        _sep = chr(92) if facts.windows else "/"
        prev_set = _remote_read(facts, f"{facts.path}{_sep}{_set_rel}")
        written["settings_json"] = _remote_write(facts, spec.SETTINGS_REL,
                                                 merge_settings_json(prev_set, facts, pinit),
                                                 base="checkout")
    # ── 역할 토큰 (#204 에서 requester 전용 → 역할 인식으로) ─────────────
    #    requester·worker 둘 다 **클라 MCP** 가 `.ax/token` 을 읽는다 (worker 의 claimer 는
#    `#320` 으로 철거됐고, 워커도 클라 MCP 를 받는다 — `#267`·`#261`).
    #    [중요] 스코프는 큐 쪽에서 역할별로 강제된다 (auth.REQUESTER_SCOPE·WORKER_SCOPE).
    if facts.role in ("requester", "worker"):
        from .. import auth as _auth
        _rt = _auth.load_role_token(facts.role)
        if _rt:
            # [중요] 값은 출력에 싣지 않는다 — 경로만. _remote_write 가 해시로 대조한다.
            written["role_token"] = _remote_write(facts, f"{AX_DIR}/token", _rt + "\n",
                                                  base="checkout")
        else:
            written["role_token"] = (f"없음 — 마스터에서 `python -m master.auth init-role "
                                     f"{facts.role}` 후 재배달할 것")
    # [중요] **상주 갱신 절이 여기 있었다** (`#277` → `#320` 으로 철거, 2026-08-27).
    #    *"배달은 파일을 놓는 것으로 끝나지 않는다 — 도는 상주는 옛 코드를 메모리에 쥔다"* 는
    #    실측(2026-08-22: 해시 3자 일치인데 `.43` 상주가 폭주)은 **상주가 있을 때만** 성립한다.
    #    [주의] 마스터 서비스에는 같은 병이 그대로 있다 — `service_freshness.py` 가 그 자리다.
    return {"host": facts.host, **written,
            "claude_md_mode": ("생성" if not (prev or "").strip()
                               else "블록 교체" if MD_BEGIN in (prev or "") else "블록 추가"),
            "agents_md_mode": ("CLAUDE.md 시드" if not (agents_prev or "").strip()
                               else "블록 교체" if MD_BEGIN in (agents_prev or "")
                               else "블록 추가"),
            # [주의] 일회성 프로비저닝 비용 — **작업 비용과 섞지 않는다** (#64)
            "init": init_info,
            "verified": True}


# 폐기된 데몬 API는 호출 호환만 유지한다. 관측·깃발·기동 명령도 실행하지 않는다 (#861).
def refresh_residency(facts: HostFacts, *, runner=None, sleeper=None) -> dict:
    """상주 데몬은 갱신하지 않는다. 원격 호출도 수행하지 않는다."""
    from client.init import residency as R
    return {"skipped": R.DECOMMISSIONED_REASON, "retired": True}


def ensure_worker_daemon(project: str, facts: HostFacts, *, runner=None) -> dict:
    """옛 ensure 호출로 폐기된 데몬을 되살리지 않는다."""
    from client.init import residency as R
    return {"skipped": R.DECOMMISSIONED_REASON, "retired": True}


def _register_residency(project: str, facts: HostFacts) -> dict:
    """옛 데몬 등록을 해제하고 Windows worker의 로그인 런처만 유지한다 (#861).

    관측 실패를 부재로 읽고 다른 등록을 진행하지 않는다. 프로세스 강제 종료는 하지 않는다.
    """
    from client.init import residency as R
    qcmd = R.registration_query_command(project, facts)
    qrc, qout = _ssh(facts.host, facts.user, qcmd)
    state = R.registration_status(qrc, qout, facts)
    if not state["known"]:
        return {"error": state["error"]}
    results = []
    if state["present"]:
        # 🔴 프로젝트 이름과 무관하게 찾은 잔재를 **전부** 지운다 (#861 T5). 보호 접두
        #    (`AxConductor*`·`AX_Ollama*`)는 `unregister_commands` 가 명령을 내지 않는다.
        cmds = R.unregister_commands(project, facts, names=state.get("names") or ())
        if not cmds:
            return {"error": f"남은 등록을 지울 명령을 만들지 못했다: {state.get('names')}",
                    "results": results}
        for label, cmd in cmds:
            rc, got = _ssh(facts.host, facts.user, cmd)
            results.append(f"{label} {'[완료]' if rc == 0 else f'[주의] rc={rc} {(got or chr(32))[:80]}'}")
            if rc != 0:
                return {"error": f"금지된 데몬 등록 해제 실패 rc={rc}", "results": results}
        qrc, qout = _ssh(facts.host, facts.user, qcmd)
        state = R.registration_status(qrc, qout, facts)
        if not state["known"] or state["present"]:
            left = ", ".join(state.get("names") or [])
            return {"error": state.get("error") or f"상주를 해제했지만 등록이 남았다: {left}",
                    "results": results}

    # code뿐 아니라 Unreal Windows worker도 로그인 세션 런처가 필요하다.
    # requester/index_only에는 워커 지휘자를 등록하지 않는다.
    if (facts.windows and facts.role == "worker" and not index_only(project)):
        py = _probe_python(facts)
        for label, cmd in (list(R.conductor_register_commands(project, facts, python_path=py))
                           + list(R.crash_dialog_commands(facts))):
            rc, got = _ssh(facts.host, facts.user, cmd)
            results.append(f"{label} {'[완료]' if rc == 0 else f'[주의] rc={rc} {(got or chr(32))[:80]}'}")
            if rc != 0:
                return {"error": f"로그인 런처 설정 실패 rc={rc}", "results": results}
        return {"skipped": R.DECOMMISSIONED_REASON,
                "conductor": R.conductor_task_name(project), "results": results}
    return {"skipped": R.DECOMMISSIONED_REASON,
            **({"results": results} if results else {})}


def _probe_python(facts: HostFacts) -> str:
    """윈도우 `pythonw` 절대경로를 **잰다**. 리눅스는 빈 문자열(선언값을 쓴다).

    [중요] **박지 않고 재는 이유**는 `residency.PYTHONW_PROBE` 주석에 있다 — 경로에 버전
    디렉토리(`Python310`)가 들어가므로 박으면 다음 업그레이드에 조용히 깨진다. 그리고
    `pythonw` 는 **PATH 에 없다**(실측 2026-08-22 `.2`).
    """
    if not facts.windows:
        return ""
    from client.init import residency as R
    _rc, out = _ssh(facts.host, facts.user, R.PYTHONW_PROBE)
    return R.parse_python_probe(out or "")


def _ensure_ignored(facts: HostFacts) -> bool:
    """마스터가 체크아웃 안에 쓰는 것을 **`.git/info/exclude`** 에 넣는다 — `.gitignore` 가 아니다.

    `.gitignore` 는 커밋해야 효력이 있고 **마스터는 소스 저장소에 push 할 수 없다**(§2.1).
    `info/exclude` 는 클론 로컬이라 커밋 없이 즉시 듣는다. 이게 없으면 부산물이 워킹트리를
    더럽혀 **더티 체크가 다음 파견을 막는다.**

    목록의 선언은 `spec.GIT_EXCLUDES` 다 (#266). 이미 들어 있으면 다시 넣지 않는다(멱등).
    """
    lines = spec.git_excludes_for(facts.role)
    if not lines:
        return True
    # 🔴 `#655` — 줄마다 연결(Windows 는 PowerShell 기동)을 열던 것을 **한 번**으로 묶는다
    #    (실측 2026-10-07: `.2` 한 대에 6회 · 약 4.6초). 판정은 그대로다 — 줄마다 넣은 뒤 다시
    #    찾아 `OK <줄>` 을 찍고, 찍히지 않은 줄이 하나라도 있으면 실패다.
    if facts.windows:
        lst = ",".join("'" + ln.replace("'", "''") + "'" for ln in lines)
        cmd = (f'powershell -Command "$p=\'{facts.path}\\.git\\info\\exclude\'; '
               f'foreach($l in @({lst})){{ '
               'if (-not (Test-Path $p) -or -not (Select-String -Path $p -SimpleMatch $l -Quiet)) '
               '{ Add-Content -LiteralPath $p -Value $l }; '
               "if (Select-String -Path $p -SimpleMatch $l -Quiet) { echo ('OK ' + $l) } }\"")
    else:
        q = shlex.quote(f"{facts.path}/.git/info/exclude")
        cmd = "; ".join(
            f"{{ grep -qxF {shlex.quote(ln)} {q} 2>/dev/null || echo {shlex.quote(ln)} >> {q}; }}; "
            f"grep -qxF {shlex.quote(ln)} {q} && echo {shlex.quote('OK ' + ln)}"
            for ln in lines)
    rc, out = _ssh(facts.host, facts.user, cmd)
    done = {x.strip()[3:] for x in (out or "").splitlines() if x.strip().startswith("OK ")}
    missing = [ln for ln in lines if ln not in done]
    if missing:
        raise BundleError(f"{facts.host}: .git/info/exclude 에 {', '.join(missing)} 를 넣지 못했다 "
                          f"(rc={rc}) — {(out or '')[:120]}")
    return True


# `#787` ③ — 워커 클론의 `fetch.prune`. **역할이 worker 인 체크아웃에만** 건다.
#    🔴 사람의 게임 체크아웃(requester)은 건드리지 않는다 — 그 클론의 git 동작을 바꾸는 것은
#    사람 몫이다. 워커 클론은 파이프라인 소유의 임시 저장소라(CLAUDE.md) 성립한다.
FETCH_PRUNE_KEY = "fetch.prune"


def fetch_prune_applies(facts: HostFacts) -> bool:
    return facts.role == "worker"


def _git_config_prefix(facts: HostFacts) -> str:
    """원격 셸에서 그 체크아웃의 **로컬** git config 를 부르는 머리 — 두 OS 모양."""
    if facts.windows:
        return f'git -C "{facts.path}" config --local'
    return f"git -C {shlex.quote(facts.path)} config --local"


def fetch_prune_set_command(facts: HostFacts) -> str:
    g = _git_config_prefix(facts)
    # 쓴 뒤 **되읽어** 찍는다 — rc 만 믿지 않는다(되읽어 대조까지가 배달이다)
    return f"{g} {FETCH_PRUNE_KEY} true && {g} --get {FETCH_PRUNE_KEY}"


def fetch_prune_get_command(facts: HostFacts) -> str:
    return f"{_git_config_prefix(facts)} --get {FETCH_PRUNE_KEY}"


def ensure_fetch_prune(facts: HostFacts) -> str:
    """워커 체크아웃의 로컬 git config 에 `fetch.prune=true` 를 건다 (`#787` ③). 멱등.

    실측 2026-10-10 `.33`(AXCluster 워커): `git branch -r` 17 · `ls-remote --heads` 10 — 원격에서
    지운 브랜치(`#740` 4 · `#772` 2)의 원격추적 ref 가 남아 있었다. fetch 가 prune 하지 않아서다.
    설정해 두면 그 클론의 **모든** fetch(사람·에이전트·파이프라인)가 prune 한다.
    [중요] 실패를 삼키지 않는다 — 되읽은 값이 `true` 가 아니면 `BundleError`.
    """
    if not fetch_prune_applies(facts):
        return f"건너뜀 — 역할 {facts.role} (워커 클론에만 건다)"
    rc, out = _ssh(facts.host, facts.user, fetch_prune_set_command(facts))
    got = (out or "").strip().splitlines()
    if rc != 0 or not got or got[-1].strip().lower() != "true":
        raise BundleError(f"{facts.host}: {FETCH_PRUNE_KEY}=true 를 걸지 못했다 "
                          f"(rc={rc}) — {(out or '')[:160]}")
    return f"[완료] {FETCH_PRUNE_KEY}=true"


def check_fetch_prune(facts: HostFacts) -> tuple:
    """`check` 용 판정 — `(ok, note)`. 워커가 아니면 검사하지 않고 통과다."""
    if not fetch_prune_applies(facts):
        return True, ""
    rc, out = _ssh(facts.host, facts.user, fetch_prune_get_command(facts))
    val = ((out or "").strip().splitlines() or [""])[-1].strip().lower()
    if rc == 0 and val == "true":
        return True, f" · {FETCH_PRUNE_KEY}=true"
    return False, (f" · [실패] {FETCH_PRUNE_KEY} 가 true 가 아니다 "
                   f"(rc={rc}, 값={val or '없음'}) — 재배달 필요")


def stored_backends(facts: HostFacts) -> dict:
    """그 기계의 `.ax/config.json` 에 적힌 `backends` (`#830`).

    못 읽으면 `{"error": ...}` — 빈 dict 로 접지 않는다(「없음」과 「못 읽음」은 다르다).
    """
    rel = CONFIG_REL.replace("/", chr(92)) if facts.windows else CONFIG_REL
    path = f"{facts.path}{chr(92) if facts.windows else '/'}{rel}"
    raw = _remote_read(facts, path)
    if not (raw or "").strip():
        return {"error": f"config 를 읽지 못했다(빈 응답): {path}"}
    try:
        got = json.loads(raw).get("backends")
    except ValueError as e:
        return {"error": f"config JSON 파싱 실패: {e}"}
    return got if isinstance(got, dict) else {"error": "backends 가 없다"}


def check_agy_model(facts: HostFacts, expected: str = "") -> tuple:
    """`check` 용 판정 — `(ok, note)`. 배달된 `backends.agy_model` 이 마스터 정본과 같은가 (`#830`).

    [중요] **fail-closed** — 못 읽음·키 없음·값 다름은 모두 실패다. 키가 없으면 그 워커는
    `--model` 없이 별칭으로 agy 를 불러 Argon 으로 새는 바로 그 상태다.
    """
    want = expected or agy_model()
    got = stored_backends(facts)
    if got.get("error"):
        return False, f" · [실패] agy_model 을 재지 못했다 — {got['error']}"
    if "agy_model" not in got:
        return False, f" · [실패] backends.agy_model 이 없다 (정본 {want}) — 재배달 필요"
    have = got.get("agy_model")
    if have != want:
        return False, f" · [실패] backends.agy_model 이 다르다 — 저장 {have!r} ≠ 정본 {want!r} (재배달 필요)"
    return True, f" · agy_model={have}"


def delivered_stamp(facts: HostFacts) -> dict:
    """그 기계의 `.ax/config.json` 에 적힌 **배달 시점 마스터 정체** (#266).

    [중요] **값은 이미 있었고 아무도 안 읽었다.** `_delivery_stamp()` 가 배달마다
    `delivered_by.commit` 을 심는데 `check` 가 그것을 보지 않았다 — 이번 세션에 같은 부류를
    셋 봤다(`local_clone`·`branch`·이것). 저장하고 안 읽는 값은 없는 값과 같다.

    못 읽으면 `{"error": ...}` — 빈 dict 로 접지 않는다(「없음」과 「못 읽음」은 다르다).
    """
    rel = CONFIG_REL.replace("/", chr(92)) if facts.windows else CONFIG_REL
    path = f"{facts.path}{chr(92) if facts.windows else '/'}{rel}"
    raw = _remote_read(facts, path)
    if not (raw or "").strip():
        return {"error": f"config 를 읽지 못했다(빈 응답): {path}"}
    try:
        return (json.loads(raw).get("delivered_by") or {}) or {"error": "delivered_by 가 없다"}
    except ValueError as e:
        return {"error": f"config JSON 파싱 실패: {e}"}


def stored_project(facts: HostFacts) -> dict:
    """그 기계의 `.ax/config.json` 에 **저장된 프로젝트 태그** (#266).

    [중요] 「저장」만 있고 「관리」가 없으면 태그가 조용히 어긋난다 — `check` 가 이것을 기대값과
    댄다. 못 읽으면 사유를 돌려준다(빈 문자열로 접지 않는다).
    """
    rel = CONFIG_REL.replace("/", chr(92)) if facts.windows else CONFIG_REL
    path = f"{facts.path}{chr(92) if facts.windows else '/'}{rel}"
    raw = _remote_read(facts, path)
    if not (raw or "").strip():
        return {"error": f"config 를 읽지 못했다(빈 응답): {path}"}
    try:
        return {"project": str(json.loads(raw).get(spec.TAG_FIELD) or "")}
    except ValueError as e:
        return {"error": f"config JSON 파싱 실패: {e}"}


def shadow_skills(facts: HostFacts, names, *, ssh=None) -> list:
    """🔴 **배달하지 않는 codex 스킬 루트**에 우리 이름의 스킬이 남아 있나 (`spec.SKILL_SHADOW_HOMES`).

    [중요] 실측 2026-09-13 `.2`: 그림자 사본이 있으면 codex 는 스킬 목록에 `ax-work` 를 **두 번**
    올린 뒤 **옛 사본을 골라 읽는다.** 배달본 해시는 일치했으므로 기존 `check` 로는 안 보였다.
    🔴 [중요] **이것은 한 번 남은 잔재가 아니라 재발한다** — 지워도 돌아온다
    (`#661` · 2026-09-21 삭제 → 09-22 12:23 재생성). 원인은 미확정이고, 근거와 좁혀 둔 것은
    `spec.SKILL_SHADOW_HOMES` 주석에 있다. 그래서 이 검사는 청소 한 번이 아니라 **상시 게이트**다.
    반환은 남아 있는 자리 목록(`~/.agents/skills/ax-work` 모양)이다. 비면 깨끗하다.
    [주의] **fail-closed** — 재지 못하면 그 사실을 목록에 넣는다(모르면 통과시키지 않는다).
    """
    run = ssh or _ssh
    left: list = []
    for home in spec.SKILL_SHADOW_HOMES:
        for n in names or ():
            if facts.windows:
                target = f"{facts.home}\\{home}\\skills\\{n}\\SKILL.md"
                cmd = f'if exist "{target}" (echo PRESENT) else (echo ABSENT)'
            else:
                target = f"{facts.home}/{home}/skills/{n}/SKILL.md"
                cmd = f"test -e '{target}' && echo PRESENT || echo ABSENT"
            show = f"~/{home}/skills/{n}"
            try:
                rc, out = run(facts.host, facts.user, cmd)
            except Exception as e:                           # noqa: BLE001
                left.append(f"{show} (측정 실패: {type(e).__name__})")
                continue
            text = out or ""
            if "PRESENT" in text:
                left.append(show)
            elif "ABSENT" not in text:
                left.append(f"{show} (측정 실패: rc={rc})")
    return left


def compare_tag(facts: HostFacts, expected: str) -> dict:
    """저장된 태그가 기대값과 같은가. **fail-closed** — 모르면 통과시키지 않는다."""
    got = stored_project(facts)
    if got.get("error"):
        return {"ok": False, "stored": "", "reason": got["error"]}
    stored = got["project"]
    if not stored:
        return {"ok": False, "stored": "",
                "reason": f"태그가 비어 있다 — 이 기계는 어느 프로젝트인지 말하지 못한다 "
                          f"(`{spec.TAG_FIELD}` 가 빈 값)"}
    if stored != expected:
        return {"ok": False, "stored": stored,
                "reason": f"[중요] 태그가 다르다 — 저장 {stored!r} ≠ 기대 {expected!r}. "
                          f"이 태그로 요청·응답이 결정된다 (다른 프로젝트로 일한다)"}
    return {"ok": True, "stored": stored, "reason": f"태그 {stored}"}


def compare_version(facts: HostFacts, *, head: str = "", runner=None) -> dict:
    """배달본의 출처 커밋을 **마스터와 대조한다** (#266). 판정은 `version.compare` 가 한다.

    [중요] **판정을 여기서 새로 만들지 않는다.** 이 저장소에 이미 `version.compare()` 가 있고
    (`same`/`drifted`/`unknown`), 그 독스트링이 못박아 뒀다 — *"`same` 으로 접으면 **있는
    드리프트를 놓친다**"*. 그런데 호출자가 0건이었다.

    [중요] **처음에 「뒤처짐은 실패가 아니다」로 짰던 것을 되돌렸다** (사용자 정정 2026-08-22:
    *"작업 저장소를 가리키는 것과 관리 마스터는 하나의 버전 관리만 쓰잖아 … 마스터쪽 통신
    규칙이 바뀌었는데 … 서로 안맞춘다고?"*). 클러스터는 **버전이 하나**다. 배달물 해시가 같은
    것은 *그 커밋들이 배달물을 안 바꿨다*는 뜻일 뿐이고, `config.json` 자체가 마스터 코드의
    산출물이며 도구 표면(`CONTRACT`)도 마스터에 있다. **다르면 맞춘다** — 초록불로 넘기지 않는다.

    돌려주는 것: `{ok, verdict, behind, stamp_dirty, contract_theirs, reason}`.
    `ok` 는 `verdict == "same"` 일 때만 참이다(`unknown` 도 거짓 — fail-closed).
    """
    from ..version import CONTRACT, compare as _compare
    stamp = delivered_stamp(facts)
    if stamp.get("error"):
        return {"ok": False, "verdict": "unknown", "behind": None, "stamp_dirty": None,
                "contract_theirs": None, "reason": stamp["error"]}
    head = head or _run_local("rev-parse", "HEAD")
    got = _compare(stamp, {"commit": head})
    verdict = got["verdict"]
    dirty = stamp.get("dirty")
    ct = stamp.get("contract")
    tail = ""
    if dirty:
        # [중요] dirty 배달은 **추적 불가**다 — 그 커밋이 무엇이 갔는지 다 말하지 못한다.
        tail += " · [중요] 배달 시점 트리가 dirty 였다 (그 커밋이 배달 내용을 다 말하지 못한다)"
    if ct is not None and ct != CONTRACT:
        tail += f" · [중요] 계약 버전이 다르다 ({ct} ≠ {CONTRACT}) — 도구 표면이 바뀌었다"

    if verdict == "same":
        return {"ok": not dirty, "verdict": verdict, "behind": 0, "stamp_dirty": dirty,
                "contract_theirs": ct,
                "reason": ("마스터 HEAD 와 같다" if not dirty
                           else "커밋은 같지만 추적 불가") + tail}
    if verdict == "unknown":
        return {"ok": False, "verdict": verdict, "behind": None, "stamp_dirty": dirty,
                "contract_theirs": ct, "reason": got["reason"] + tail}

    # drifted — 얼마나 뒤인지까지 말한다(같다/다르다만으로는 무엇을 할지 모른다)
    anc_of = runner or _ancestor
    commit = str(stamp.get("commit") or "").strip()
    anc = anc_of(commit, head)
    if anc is None:
        why = f"{commit[:7]} 이 이 저장소의 커밋이 아니다 — 다른 계보에서 배달됐다"
        behind = None
    elif anc:
        behind = int(_run_local("rev-list", "--count", f"{commit}..{head}") or 0)
        why = f"{commit[:7]} — HEAD 보다 {behind} 커밋 뒤 (재배달 필요)"
    else:
        behind = None
        why = f"{commit[:7]} 이 HEAD 의 조상이 아니다 (앞서 있거나 갈라졌다)"
    return {"ok": False, "verdict": verdict, "behind": behind, "stamp_dirty": dirty,
            "contract_theirs": ct, "reason": why + tail}


def _run_local(*args) -> str:
    """마스터 저장소에서 git 한 번. 실패는 빈 문자열 (호출자가 사유를 만든다)."""
    r = subprocess.run(["git", "-C", str(Path(__file__).resolve().parents[2]), *args],
                       capture_output=True, text=True, check=False)
    return (r.stdout or "").strip() if r.returncode == 0 else ""


def _ancestor(commit: str, head: str):
    """`commit` 이 `head` 의 조상인가. 판정 불가면 `None` — 거짓으로 접지 않는다."""
    root = str(Path(__file__).resolve().parents[2])
    r = subprocess.run(["git", "-C", root, "cat-file", "-e", f"{commit}^{{commit}}"],
                       capture_output=True, text=True, check=False)
    if r.returncode != 0:
        return None
    r2 = subprocess.run(["git", "-C", root, "merge-base", "--is-ancestor", commit, head],
                        capture_output=True, text=True, check=False)
    return r2.returncode == 0


def bootstrap_checkout(project: str, facts: HostFacts, cfg=None) -> dict:
    """체크아웃이 없는 기계에 **레포를 놓는다** (`#254`). 선언은 `client/init/bootstrap.py` 다.

    [중요] **`probe` 를 건드리지 않는다** — 재는 것(읽기 전용)과 놓는 것을 갈라 둔다.
    [주의] 실패를 삼키지 않는다. 클론이 안 됐는데 배달을 이어가면 `.ax/` 만 있는 디렉토리가
    남고, 다음 `probe` 가 그것을 「체크아웃 없음」으로 다시 보고한다 — 조용한 반쪽 상태다.
    """
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from client.init import bootstrap as B

    if not B.needs_bootstrap(facts):
        return {"skipped": "체크아웃이 이미 있다"}
    if cfg is None:
        cfg = Registry.load().config_of(project)
    done = []
    for label, cmd in B.commands(facts, cfg):
        timeout = (B.CLONE_TIMEOUT if label == "clone"
                   else B.OWNER_TIMEOUT if label in ("owner", "codex_acl") else SSH_TIMEOUT)
        rc, out = _ssh(facts.host, facts.user, cmd, timeout=timeout)
        # [주의] `symbolic-ref` 는 이미 그 브랜치면 rc=0 이고, `mkdir` 은 있으면 rc≠0 일 수 있다.
        #    그래서 **클론 성공을 최종 판정으로** 삼는다 — 중간 rc 를 사유로만 남긴다.
        done.append(f"{label}:rc={rc}" + (f" ({out.strip()[:80]})" if rc != 0 and out else ""))
        if label == "clone" and rc != 0:
            raise BundleError(f"{facts.host}: 클론 실패 — {out.strip()[:300]}")
        # 🔴 `#695` — **소유권 교정 실패도 실패다.** 종전에는 rc 를 사유로만 남겨 `aligned: true`
        #    로 넘어갔고, `.git` 이 `Administrators` 소유로 남아 사람 세션(권한 낮춤)의 git 이
        #    거부될 상태였다(실측 2026-09-30 `.2` rc=52). 클론은 남는다 — 사람이 교정한다.
        if label == "owner" and rc != 0:
            raise BundleError(f"{facts.host}: 소유권 교정 실패(rc={rc}) — 클론은 됐지만 `.git` 이 "
                              f"관리자 소유로 남았다. 사람 세션에서 git 이 거부된다: "
                              f"{(out or '').strip()[:200]}")
        if label == "codex_acl" and rc != 0:
            raise BundleError(f"{facts.host}: Codex 샌드박스 쓰기 권한 설정 실패(rc={rc}) — "
                              f"클론은 됐지만 codex가 파일을 수정할 수 없다: "
                              f"{(out or '').strip()[:200]}")
    # 놓은 뒤 **다시 재서** 확인한다 — 「했다」를 믿지 않는다(저장소 하드룰)
    after = probe(facts.host, facts.user, facts.path, facts.driven, facts.role)
    if not after.checkout_ok:
        raise BundleError(f"{facts.host}: 클론했다는데 체크아웃을 못 읽는다 — "
                          f"{'; '.join(after.errors)[:200]}")
    return {"steps": done, "commit": after.commit,
            "lfs": "실물" if B.wants_lfs(facts) else "포인터"}


def merge_gitignore(existing: str) -> str:
    """`.gitignore` 에 **관리 블록만** 갈아끼운다 — 사람이 쓴 나머지는 그대로 둔다 (#266).

    `merge_claude_md` 와 같은 규약이다. 없으면 맨 뒤에 붙이고, 있으면 그 사이만 교체하고,
    여러 개면 걷어내고 하나만 남긴다.

    [주의] **원전의 `# AgentWatch:` 블록은 건드리지 않는다** — 그 안의 `/watch.exe` 등은 원전
    자산이고 우리가 그 상태를 단정할 수 없다. 항목이 겹치는 것은 해가 없다(`.gitignore` 는
    중복에 관대하다).
    """
    block = spec.gitignore_block()
    b, e = spec.GITIGNORE_BEGIN, spec.GITIGNORE_END
    if not (existing or "").strip():
        return block + "\n"
    if b in existing and e in existing:
        head = existing.split(b)[0]
        rest = existing.split(e)[-1]
        while b in rest:
            rest = rest.split(e)[-1] if e in rest else rest.split(b)[0]
        return head.rstrip() + "\n\n" + block + rest
    return existing.rstrip() + "\n\n" + block + "\n"


def tracked_managed(facts: HostFacts) -> tuple:
    """마스터가 쓰는 파일 중 **저장소가 추적 중인 것**의 이름 (#266).

    [중요] **`info/exclude` 는 추적 중인 파일에 아무 효력이 없다.** 프로젝트가 `CLAUDE.md` 를
    커밋해 두고 있으면 우리 관리 블록이 그것을 **modified** 로 만들고, 더티 체크가 다음 파견을
    막는다. 원전은 그때 index 에서 빼고 디스크를 보존했다(`_untrack_ambient_managed_files`).

    [주의] **여기서 고치지 않는다** — 사람의 저장소 인덱스를 바꾸는 일이라 이름으로 보고만
    한다. 처분은 `#259` onboard 의 확인 단계다.
    """
    names = " ".join(shlex.quote(n) if not facts.windows else n
                     for n in spec.AMBIENT_MANAGED)
    if facts.windows:
        cmd = f'cmd /c "cd /d {facts.path} && git ls-files -- {names}"'
    else:
        cmd = f"cd {shlex.quote(facts.path)} && git ls-files -- {names}"
    rc, out = _ssh(facts.host, facts.user, cmd)
    if rc != 0:
        return ()
    got = {x.strip().replace(chr(92), "/") for x in (out or "").splitlines() if x.strip()}
    return tuple(n for n in spec.AMBIENT_MANAGED if n in got)


def workshops(project: str) -> list:
    """레지스트리에서 이 프로젝트의 워크숍 목록. **경로의 유일한 출처다.**"""
    try:
        cfg = Registry.load().config_of(project)
    except Exception as e:                              # noqa: BLE001
        raise BundleError(f"프로젝트를 모른다: {project} ({e})") from e
    ws = cfg.workshops
    items = ws.values() if isinstance(ws, dict) else ws
    # [중요] `#321` — `dispatch` 를 같이 싣는다. 안 실으면 파견 루프가 그 축을 못 보고,
    #    레지스트리에서 「뺐다」고 해도 계속 밀린다(필드가 거짓말이 된다).
    return [(w.host, w.user or "", w.path or "", w.driven, w.role, w.dispatch)
            for w in items]
