"""빌드 타깃 이름과 `Build.bat` 경로 유도.

`.venv/bin/python master/test_skeleton_gate.py`
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master.work import skeleton_gate as G        # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


@dataclass
class Facts:
    host: str = "192.168.0.2"
    user: str = "janus"
    windows: bool = True
    path: str = r"E:\trunk\ModularStage"
    home: str = r"C:\Users\janus"
    ue5: str = r"C:\Program Files\UE_5.8\Engine\Binaries\Win64\UnrealEditor-Cmd.exe"


def test_build_bat_is_derived_not_guessed() -> None:
    """[중요] 실측: 이 기계의 엔진은 `C:\\Program Files\\UE_5.8` — `Epic Games` 하위가 아니다.

    경로를 짐작했다가 실제로 틀렸다(1차 측정이 `NO_BUILD_BAT` 으로 끝났다). `probe` 가
    찾아 둔 값에서 되짚는다.
    """
    bb = G._build_bat_from(Facts())
    check("Build.bat 을 유도한다",
          bb == r"C:\Program Files\UE_5.8\Engine\Build\BatchFiles\Build.bat", bb)
    check("엔진을 모르면 빈 문자열", G._build_bat_from(Facts(ue5="")) == "")
    check("모양이 다르면 빈 문자열", G._build_bat_from(Facts(ue5=r"C:\weird\thing.exe")) == "")


def test_target_name() -> None:
    check("에디터 타깃을 만든다", G.target_name("ModularStage") == "ModularStageEditor")
    check("이미 붙어 있으면 그대로", G.target_name("ModularStageEditor") == "ModularStageEditor")
    try:
        G.target_name("")
        check("[중요] 빈 프로젝트는 거부", False)
    except ValueError:
        check("[중요] 빈 프로젝트는 거부", True)


def main() -> int:
    for fn in (test_build_bat_is_derived_not_guessed, test_target_name):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_skeleton_gate: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
