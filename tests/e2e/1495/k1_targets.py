"""`#1495` K1 — 플랜 대상을 「이름.*」 로 적어도 클래스로 세어, 제안 · 등록 · 시작이 모두 분산을 묻는다.

요청자가 부르는 8101 경로에 플랜을 제안하고 등록한 뒤, 분산을 답하지 않은 채 시작해 본다. 큐는 임시이고 일감은 메모리에 있다.
실행: /home/sim/ax-cluster/.venv/bin/python tests/e2e/1495/k1_targets.py
"""
import sys
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(REPO), str(REPO / "master")]
import test_ticket_flow as TF  # noqa: E402
from master import issue_remote, plan_block as PB, plan_proposal as PP, plan_tools as PT  # noqa: E402

T = TF.T
# (이름, 플랜 대상들, 세어야 할 클래스 수)
CASES = (
    ("이름.* 둘", ("GAS/NSGA_MeleeAttack.* · NSCharacter.*",), 2),
    ("NS #681", ("Combat/NSAttackEventTypes.h · Data/NSDataTypes.h · Data/NSDataSubsystem.* · Config/DefaultGame.ini",
                 "GAS/NSGA_MeleeAttack.* · Combat/Animation/NSAnimNotify_AttackEvent.* · NSCharacter.*",
                 "Combat/NSAttackEventTypes.* · Data/NSDataSubsystem.*", "Debug/NSVerifyTypes.h · Debug/NSVerifySubsystem.*"), 8),
    ("NS #668", ("Combat/NSStatusEffectTypes.* · Combat/NSStatusEffectComponent.* · Data · GAS · NSCharacterBase.* · NSCharacter.* · "
                 "Combat/NSFootworkComponent.cpp · AI/NSPrototypeCombatEnemy.* · Debug",), 6),
    ("확장자를 적은 둘", ("NSInventory.h · NSInventory.cpp", "NSShop.h/.cpp"), 2),
    ("같은 이름을 두 방식으로", ("NSShop.*", "NSShop.h · Tests/NSShopTest.*"), 1),
    ("문서와 이름 자리의 *", ("reports/452-*.md · master/test_*.py", "pkg/a.* · pkg/test_a.*"), 1),
)


def flow(targets) -> tuple:
    """제안 · 등록이 센 수와, 답 없이 시작할 때 막혔는지, 답한 뒤 시작됐는지."""
    issue, started = {"description": PB.append("본문", TF.plan()[0][:1]), "journals": []}, []

    def note(_i, notes="", **_k):
        issue["journals"].append({"id": len(issue["journals"]) + 1, "notes": notes})
        return "ok"

    def update(_i, *, description, **_k):
        issue["description"] = description
        return "ok"

    def begin(_project, number, *, check_only, **_k):
        if not check_only:
            started.append(number)
        return {"ok": True, "lock_state": "free"}
    with T.running() as (rig, _rm), patch.object(PP, "_default_getter", lambda _i: issue), \
            patch.object(PP, "_default_noter", note), patch.object(PP, "_default_diagnose", lambda *_a: None), \
            patch.object(PP, "_default_linked", lambda *_a: []), patch.object(PT, "_default_getter", lambda _i: issue), \
            patch.object(PT, "_default_updater", update), patch.object(issue_remote, "infra_start", begin), \
            patch.object(issue_remote, "default_getter", lambda _i: issue), patch.object(issue_remote, "default_noter", note):
        def call(path, **given):
            return rig._call("POST", f"/api/v1/{path}", {"project": T.RIG.PROJECT, "issue_id": 7, **given})

        def count(got) -> int:
            assert got.get("ok"), got
            return len(got.get("distribute_ask", {}).get("classes", ()))
        listed = [{"id": "T1", "goal": "인벤토리"}, *({**t, "id": f"N{i}"} for i, t in enumerate(TF.tasks(*targets), 1))]
        asked = count(call("plan/propose", tasks=listed, checklist=[], why="시험", prompt_id=T.typed(rig, "플랜 보여 줘")))
        agreed = T.typed(rig, "이 플랜으로 등록하자")
        put = count(call("plan/set", tasks=listed, why="시험", user_answer="이 플랜으로 등록하자",
                         answer_context={"prompt_id": agreed, "action": "confirm", "option": 1}))
        stopped = call("issue/start", prompt_id=agreed).get("step") == "distribute" and not started
        after = not stopped or call("issue/start", prompt_id=T.typed(rig, "여기서 하자")).get("ok") and started == [7]
        return asked, put, stopped, bool(after)


good = 0
for name, targets, want in CASES:
    shown = want if want > 1 else 0                     # 하나면 묻지 않으므로 싣지 않는다
    got = flow(targets)
    fine = got == (shown, shown, want > 1, True)
    good += fine
    print(f"{'맞음' if fine else '틀림'} {name}: 제안 {got[0]} · 등록 {got[1]} · 답 없이 시작 {'막힘' if got[2] else '됨'} (맞는 값 {shown})")
print(f"분산 질문 {good}/{len(CASES)}")
sys.exit(0 if good == len(CASES) else 1)
