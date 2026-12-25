"""언리얼 빌드에 쓸 이름과 경로를 유도한다 — 빌드 타깃 · `Build.bat` · 윈도우 경로.

`plan_build`(마스터)와 `build_local`(요청자)이 같은 규칙을 쓴다. 이름은 골조 방식 때의 것이다 — 골조를 등록
전에 빌드하던 게이트는 `#1519` 에서 지웠다.
"""
from __future__ import annotations

# 티켓 결과를 볼 때 짓는 것은 **에디터 타깃**이다
DEFAULT_TARGET_SUFFIX = "Editor"


def target_name(project: str, *, suffix: str = DEFAULT_TARGET_SUFFIX) -> str:
    """`ModularStage` → `ModularStageEditor`. 이미 붙어 있으면 그대로 둔다."""
    p = (project or "").strip()
    if not p:
        raise ValueError("project 가 비었다 — 빌드 타깃을 만들 수 없다")
    return p if p.endswith(suffix) else p + suffix


def _win_join(base: str, rel: str) -> str:
    """윈도우 경로로 잇는다. [중요] 원격이 `cmd` 라 슬래시를 섞으면 조용히 어긋난다."""
    rel = str(rel or "").replace("/", "\\").lstrip("\\")
    return base.rstrip("\\") + "\\" + rel


def build_bat_from_editor(ue5_cmd: str) -> str:
    """`UnrealEditor-Cmd.exe` 경로 **문자열**에서 `Build.bat` 을 유도한다. 못 찾으면 빈 문자열.

    [중요] 실측 2026-08-11: 이 기계의 엔진은 `C:\\Program Files\\UE_5.8` 이다 —
    `Epic Games` 하위가 **아니다.** 그래서 경로를 짐작하지 않고 `probe` 가 찾아 둔 값에서
    되짚는다.

    [주의] **공개 함수로 뗀 이유** (중 2.1 `#135`): 요청자 `.33` 은 `facts` 객체가 아니라 배달된
    `.ax/config.json` 의 `backends.ue5_cmd` **문자열**을 갖는다. 유도 규칙을 거기에 다시 쓰면
    같은 규칙이 두 벌이 되고, 엔진 경로 관례가 바뀌는 날 한쪽만 고쳐진다.
    """
    ue5 = (ue5_cmd or "").strip()
    if not ue5:
        return ""
    low = ue5.replace("/", "\\").lower()
    key = "\\engine\\binaries\\win64\\"
    if key not in low:
        return ""
    root = ue5[:low.index(key)]
    return root + r"\Engine\Build\BatchFiles\Build.bat"


def _build_bat_from(facts) -> str:
    """`facts.ue5` 판. 규칙은 위 하나다."""
    return build_bat_from_editor(getattr(facts, "ue5", "") or "")
