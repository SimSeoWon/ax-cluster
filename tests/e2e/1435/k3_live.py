"""`#1435` K3 — 로그인이 풀린 실제 워커 대신 다른 실제 워커가 티켓을 끝내고, 로그인이 돌아오면 다시 고른다.

`.2` 에서 시험용 빈 설정 폴더로 `claude auth status` 를 불러 진짜 「로그인 안 됨」 답을 받는다. 실제 로그인은 건드리지 않는다.
티켓은 `.43` 의 Claude 가 끝낸다. 큐와 Git 원격은 임시 폴더에 있고, 로그인 기록도 시험용 홈에 적는다. 시험 티켓 2개는 다시
돌릴 때 재사용한다. `.2` 는 고르는 데까지만 본다 — 일을 맡기지는 않는다.
"""
from __future__ import annotations

import importlib.util
import secrets
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("ax_e2e_1386", HERE.parent / "1386/k4_live.py")
L = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(L)

from master.client import bundle                    # noqa: E402
from master.projects import profile                 # noqa: E402
from master.work import autodispatch, conductor_auth, infer, runner, worker_reservation  # noqa: E402

RIG, redmine, need = L.RIG, L.redmine, L.need
L.SCRATCH = "ax-e2e-1435"
WORK = "e2e-1435"
OTHER, OTHER_USER = "192.168.0.2", "janus"
HOME = rf"C:\Users\{OTHER_USER}\ax-e2e-1435"          # `.2` 의 시험용 홈 — 로그인 기록과 빈 설정 폴더


def main() -> int:
    RIG.TOKEN = secrets.token_hex(32)
    real, state = bundle._ssh, {"out": True, "asked": 0}

    def ssh(host, user, cmd, *args, **kw):
        if host == OTHER and "claude auth status" in cmd:
            state["asked"] += 1
            if state["out"]:
                cmd = f'set "CLAUDE_CONFIG_DIR={HOME}\\empty" && {cmd}'
        return real(host, user, cmd, *args, **kw)

    for i in sorted(L.ours(WORK)):                  # 다시 돌릴 때는 부모부터 연다
        said = redmine.update_issue(i, status_name="신규")
        need(not said.startswith("[주의]"), said)
    shop = next((s for s in bundle.workshops("AXCluster") if s[0] == OTHER), None)
    need(shop is not None, f"{OTHER} 가 등록돼 있지 않다")
    other = bundle.probe(*shop)
    need(other.checkout_ok and bool(other.claude), f"{OTHER} 준비 — {other.summary}")
    other.home, other.role, other.dispatch = HOME, "worker", ""
    hands = []
    try:
        with tempfile.TemporaryDirectory(prefix="ax-1435-") as td, RIG.Rig(Path(td), work_id=WORK).running() as rig, \
                patch("master.auth.load_token", lambda: RIG.TOKEN), L.served(rig) as ports, L.worker(*ports) as facts, \
                patch.object(bundle, "_ssh", ssh):
            got = rig.register([L.spec(False)], title="#1435 시험 — 실제 작업이 아니다",
                               original_request="#1435 로그인이 풀린 워커를 빼는 시험이다. 실제 작업이 아니다.",
                               redmine=redmine)
            need(got.ok, f"등록 — {got}")
            rig.idx.works[WORK]["worker_mode"] = "claude"

            def api(method, path, payload=None, *, timeout=0):
                return rig._call(method, path, runner._tag(method, path, payload))

            def many(paths, **kw):
                hands.append(infer.run_many(paths, facts=[other, facts], clean=None, api=api, **kw))
                return hands[-1]

            with patch.dict("os.environ", {"AX_DELEGATIONS_ROOT": str(rig.tmp / "delegations")}), \
                    patch.object(runner, "_api", api), \
                    patch.object(profile, "load", lambda project: {"kind": "code", "work_exts": [".py"]}), \
                    patch.object(worker_reservation, "default_root", lambda: rig.tmp / "ledger"):
                out = autodispatch.dispatch(rig.paths(), WORK, api=api, runner_many=many, redmine=redmine)
                task = rig.tasks()[0]
                state["out"] = False                # 다시 로그인한 것과 같다 — 재확인 명령은 부르지 않는다
                many(rig.paths(), limit=1, project=RIG.PROJECT, work_id=WORK, parallel=True, mode="claude")
            parent, child = rig.work(WORK)["redmine_issue_id"], task["ticket_id"]
    finally:
        real(OTHER, OTHER_USER, f'if exist "{HOME}" rmdir /s /q "{HOME}"')
        conductor_auth._revoked.discard(conductor_auth._key(other))
    for i in (child, parent):                       # 하위부터 닫는다
        said = redmine.update_issue(i, status_name="완료", done_ratio=100)
        need(not said.startswith("[주의]"), said)
    first, again = hands
    skipped = [h for h, _w in first.logged_out] == [OTHER]
    finished = out["ok"] == 1 and task["status"] == "verified" and task["assignee"] == L.HOST \
        and task["attempt_count"] == 1
    back = again.workers == 2 and not again.logged_out and state["asked"] == 2
    print(f"티켓 #{parent} · #{child} · 첫 파견에서 뺀 워커 {first.logged_out}")
    print(f"태스크 {task['status']} @{task['assignee']} · 시도 {task['attempt_count']} · 다시 고른 워커 {again.workers}대 · "
          f"로그인 확인 {state['asked']}회")
    print(f"{'다른 워커가 끝내고' if skipped and finished else '다른 워커가 끝내지 못하고'} "
          f"{'다시 로그인한 워커가 돌아옴' if back else '다시 로그인한 워커가 돌아오지 않음'}")
    return 0 if skipped and finished and back else 1


if __name__ == "__main__":
    raise SystemExit(main())
