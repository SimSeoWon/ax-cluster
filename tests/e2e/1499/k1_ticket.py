"""`#1499` K1 — 실제 언리얼 티켓 #1486 의 항목과 커밋을 대조한다. 있는 선언은 됨, 빠졌거나 다른 선언은 안 됨이다.

항목은 Redmine #1486 의 것을 옮긴 items.json 이고, 파일은 NS 저장소의 커밋에서 읽는다. 틀린 선언은 메모리에서만 넣는다.
실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1499/k1_ticket.py
"""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from master.work import cpp_ticket as C, ticket_check as T  # noqa: E402

NS = Path("/home/sim/ax-cluster/NS/repo")
START, DONE = "afb53b9b", "9a1cbf3d"
ITEMS = json.loads((HERE / "items.json").read_text(encoding="utf-8"))
MARK = {True: "됨", False: "안 됨", None: "확인 필요"}
TAGS, ATTR = "Source/NS/GAS/NSGameplayTags.h", "Source/NS/GAS/NSCombatAttributeSet.h"
CHAR, ROW = "Source/NS/NSCharacterBase.h", "Source/NS/Combat/NSStatusEffectTypes.h"
FIELD = 'UPROPERTY(EditDefaultsOnly, Category="StatusEffect")'
MEMBER = "TObjectPtr<UNSStatusEffectComponent> StatusEffectComponent;"
ACCESS = "NS_ATTRIBUTE_ACCESSORS(UNSCombatAttributeSet, MoveSpeedMultiplier)"
# (이름, 항목, 고칠 파일과 글, 나와야 할 판정, 이유에 있어야 할 글)
CASES = (
    ("태그를 더함", "B1", (), True, ""),
    ("클래스 이름 없이 적은 멤버와 매크로", "B2", (), True, ""),
    ("클래스 이름 없이 적은 멤버 · 더한 지정자", "C1", (), True, "Category"),
    ("지정자를 더한 필드", "A1", (), True, "Category"),
    ("다른 태그를 넣음", "B1", (TAGS, "Combat_State_Stunned", "Combat_State_Other"), False, "Combat_State_Stunned"),
    ("태그를 뺌", "B1", (TAGS, "UE_DECLARE_GAMEPLAY_TAG_EXTERN(Combat_State_Stunned);", ""), False, "Combat_State_Stunned"),
    ("멤버를 뺌", "C1", (CHAR, MEMBER, ""), False, "StatusEffectComponent"),
    ("멤버의 형이 다름", "B2", (ATTR, "FGameplayAttributeData MoveSpeedMultiplier;", "float MoveSpeedMultiplier;"), False,
     "float MoveSpeedMultiplier"),
    ("접근 매크로를 뺌", "B2", (ATTR, ACCESS, ""), False, "NS_ATTRIBUTE_ACCESSORS"),
    ("적힌 지정자를 뺌", "A1", (ROW, FIELD, 'UPROPERTY(Category="StatusEffect")'), False, "DotDamage"),
    ("적힌 지정자를 바꿈", "A1", (ROW, FIELD, 'UPROPERTY(EditAnywhere, Category="StatusEffect")'), False, "DotDamage"),
)


def main() -> int:
    changed = subprocess.run(["git", "-C", str(NS), "diff", "--name-only", "-z", START, DONE], check=True, capture_output=True, text=True)
    names = sorted({*filter(None, changed.stdout.split("\0")), *(f for it in ITEMS for f in it["files"])})
    old, new = ({f: C.show(NS, rev, f) for f in names} for rev in (START, DONE))

    def run(edit=()) -> dict:
        files = dict(new)
        if edit:
            path, was, now = edit
            if was not in files[path]:
                raise SystemExit(f"{path} 에 바꿀 글이 없다 — {was}")
            files[path] = files[path].replace(was, now, 1)
        return {x.id: x for x in T.compare(files, ITEMS, lambda f: old[f] or "", zero=True).lines}

    good = 0
    for name, at, edit, want, word in CASES:
        got = run(edit)[at]
        ok = got.ok is want and word in got.why
        good += ok
        print(f"{'맞음' if ok else '틀림'} {name} ({at}) — 기대 {MARK[want]} · 결과 {MARK[got.ok]}{': ' + got.why[:160] if got.why else ''}")
    lines = run().values()
    done = sum(x.ok is True for x in lines)
    print(f"됨 {done}/{len(lines)} · 경우 {good}/{len(CASES)}")
    return 0 if done == len(lines) and good == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
