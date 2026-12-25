"""헤더의 동결 선언 읽기와 대조.

`.venv/bin/python master/test_skeleton.py`
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master.work import skeleton as S      # noqa: E402

PASS = FAIL = 0

HEADER = """// [DOC] 미션 태스크 실행기 — 상태 기계는 Step 으로만 전진한다
#pragma once
#include "CoreMinimal.h"
#include "MissionTaskExecutor.generated.h"

UCLASS(BlueprintType)
class MISSIONRUNTIME_API UMissionTaskExecutor : public UActorComponent
{
    GENERATED_BODY()
public:
    UFUNCTION(BlueprintCallable)
    void StartTask(int32 InStep);

    virtual void TickComponent(float DeltaTime) override;

    // [STATE] 현재 진행 단계. 0 은 미시작이다
    UPROPERTY(VisibleAnywhere)
    int32 Step = 0;

    int32 GetStep() const { return Step; }
};
"""


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def test_frozen_decls_picks_the_contract() -> None:
    """동결 대상은 매크로·class 선언·함수 시그니처다."""
    d = S.frozen_decls(HEADER)
    joined = " || ".join(sorted(d))
    check("UCLASS 를 잡는다", any(x.startswith("UCLASS") for x in d), joined)
    # [중요] 키는 `GENERATED_BODY()` — 그 줄엔 `;` 도 `{` 도 없으니 괄호가 남는 것이 정상이다
    check("GENERATED_BODY 를 잡는다", any(x.startswith("GENERATED_BODY") for x in d), joined)
    check("class 선언을 잡는다", any(x.startswith("class MISSIONRUNTIME_API") for x in d), joined)
    check("함수 시그니처를 잡는다", any("StartTask" in x for x in d), joined)
    check("override 시그니처도 잡는다", any("TickComponent" in x for x in d), joined)
    # [중요] 태그는 계약이 아니다 — 주석을 지우고 뽑으므로 섞이면 안 된다
    check("[중요] 주석·태그가 키에 안 섞인다",
          not any("[DOC]" in x or "[STATE]" in x for x in d), joined)


def test_filling_a_body_is_not_a_violation() -> None:
    """[중요] 인라인 `[PSEUDO]` 본문을 채우는 것은 정상이다 — `;` → `{…}` 가 키를 안 깬다."""
    skel = "void UFoo::Bar(int32 X);"
    impl = "void UFoo::Bar(int32 X)\n{\n    Step = X;\n}"
    check("본문 채움은 위반 아님", S.violation(skel, impl) == "", S.violation(skel, impl))


def test_adding_is_allowed_changing_is_not() -> None:
    """[중요] 방향이 핵심이다 — 추가는 허용, 변경·삭제는 위반(`original ⊆ new`)."""
    added = HEADER.replace("    int32 GetStep() const { return Step; }",
                           "    int32 GetStep() const { return Step; }\n"
                           "    void Helper(float Dt);")
    check("멤버 추가는 허용", S.violation(HEADER, added) == "", S.violation(HEADER, added))

    changed = HEADER.replace("void StartTask(int32 InStep);", "void StartTask(float InStep);")
    v = S.violation(HEADER, changed)
    check("[중요] 시그니처 변경은 위반", "StartTask" in v, v)

    removed = HEADER.replace("    virtual void TickComponent(float DeltaTime) override;\n", "")
    v2 = S.violation(HEADER, removed)
    check("[중요] 선언 삭제는 위반", "TickComponent" in v2, v2)


def test_ue_declaration_macro_families() -> None:
    """[중요] 원전 목록의 구멍 — 실측(헤더 857개)으로 메운 것들."""
    # [중요] 매크로는 **줄 머리**에 있어야 잡힌다 — 실제 코드의 모양 그대로 쓴다
    #    (`WidgetEventTags.h` 는 namespace 를 열고 다음 줄에 탭 들여쓴 매크로를 둔다).
    #    한 줄에 `namespace T { MACRO(...); }` 로 몰아 쓰면 안 잡히는데, 그건 실재하지 않는 모양이고
    #    줄 단위 스캔의 알려진 한계다.
    text = ("GENERATED_USTRUCT_BODY()\n"
            "DECLARE_LOG_CATEGORY_EXTERN(LogMS, Log, All);\n"
            "DECLARE_DYNAMIC_MULTICAST_DELEGATE_OneParam(FOnX, int32, V);\n"
            "namespace T\n{\n\tUE_DECLARE_GAMEPLAY_TAG_EXTERN(TAG_A);\n}\n")
    d = S.frozen_decls(text)
    for want in ("GENERATED_USTRUCT_BODY", "DECLARE_LOG_CATEGORY_EXTERN",
                 "DECLARE_DYNAMIC_MULTICAST_DELEGATE", "UE_DECLARE_GAMEPLAY_TAG_EXTERN"):
        check(f"{want} 를 잡는다", any(x.startswith(want) for x in d), str(sorted(d)))


def test_inline_log_is_not_frozen() -> None:
    """[중요] 대문자 매크로를 통째로 받으면 안 된다 — `UE_LOG` 가 헤더 인라인 본문에 23회 있었다.

    동결하면 워커가 로그 문구만 고쳐도 위반이 뜬다. *정상 작업을 막는 게이트가 통과시키는
    게이트보다 나쁘다.*
    """
    before = 'void Log() const { UE_LOG(LogMS, Log, TEXT("before")); }'
    after = 'void Log() const { UE_LOG(LogMS, Log, TEXT("after")); }'
    d = S.frozen_decls(before)
    check("UE_LOG 은 동결 대상이 아니다", not any("UE_LOG" in x for x in d), str(sorted(d)))
    check("[중요] 로그 문구만 바꾸면 위반이 아니다", S.violation(before, after) == "",
          S.violation(before, after))


def test_statement_is_not_a_signature() -> None:
    """`return Foo();` 가 선언으로 오인되면 본문을 쓸 때마다 위반이 뜬다."""
    body = "int32 UFoo::Bar()\n{\n    return Baz();\n    if (Check()) { Other(); }\n}"
    d = S.frozen_decls(body)
    check("본문 문장은 동결 대상이 아니다",
          not any("return" in x or x.startswith("if") for x in d), str(sorted(d)))


def test_uht_command_shape() -> None:
    """[주의] 중첩 인용 — `-Target="…"` 안에 `-Project="…"` 가 들어간다 (실측으로 고른 형태)."""
    from master import layer3_verify as L
    cmd = L.build_uht_command(r"C:\UE\Build.bat", "NSEditor", r"E:\t\NS.uproject")
    check("UHT 모드를 쓴다", "-Mode=UnrealHeaderTool" in cmd, cmd)
    check("타깃·플랫폼·구성이 -Target 안에 있다",
          '-Target="NSEditor Win64 Development' in cmd, cmd)
    check("[주의] uproject 가 안쪽 따옴표로 감싸인다 (공백 있는 경로 대비)",
          '-Project="E:\\t\\NS.uproject"' in cmd, cmd)
    check("[중요] 풀 빌드 명령과 다르다", cmd != L.build_build_command(
        r"C:\UE\Build.bat", "NSEditor", r"E:\t\NS.uproject"))


def main() -> int:
    for fn in (test_uht_command_shape, test_frozen_decls_picks_the_contract, test_ue_declaration_macro_families,
               test_inline_log_is_not_frozen, test_filling_a_body_is_not_a_violation,
               test_adding_is_allowed_changing_is_not, test_statement_is_not_a_signature):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_skeleton: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
