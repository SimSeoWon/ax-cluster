"""승인으로 쓰는 사용자의 말을 입력 장부에서 직접 읽는다 (`#1479`).

명령은 사용자의 말을 글로 받지 않고 입력 번호(`prompt_id`)로 받는다. 보인 것과 말을 잇는 규칙은 셋이다.

- 보인 뒤에 같은 창에서 친 가장 최근의 말이어야 한다.
- 한 번 쓴 말은 다른 승인에 쓰지 못한다. 한 화면을 보고 한 말만 버린 다음 머지할 때, 시험 결과를 말하며 적용할 때 함께 쓴다.
- 끊긴 명령을 같은 말로 다시 부르는 것은 받는다.

말이 동의인지는 여기서 판정하지 않는다. 장부가 있는 마스터에서만 돈다. 티켓 명령은 8101 로 부른다
(`work/prefill_close.py` 의 `tell`·`heard`).
"""
from __future__ import annotations

from . import interview_ledger as IL


TOGETHER = {("drop", "merge"), ("test", "apply")}       # 앞에 쓴 일과 같은 말로 이어서 할 수 있는 일


class SaidError(RuntimeError):
    """이 말로는 승인할 수 없다."""


def shown(root, key: str, *, session: str = "", prompt_id: str = "", after: str = "",
          renew: bool = False) -> dict:
    """`key` 를 이 창에 보였다고 적는다. 이미 적었으면 처음 보인 때를 그대로 둔다.

    `renew` 면 지금 다시 물은 것으로 적는다. 그 전에 한 말은 답이 되지 못한다.
    창은 `session` 이나 현재 입력 `prompt_id` 로 안다. `after` 를 주면 그 화면에서 이어진 것으로 적는다.
    """
    if not key:
        raise SaidError("무엇을 보였는지가 비었다")
    with IL._locked(root):
        data = IL._load(root)
        rows = data.setdefault("shown", [])
        if after:
            new = [{**r, "key": key} for r in rows if r["key"] == after]
            if not new:
                raise SaidError(f"앞에 보인 기록이 없다 — {after}")
        else:
            session = _current(data, prompt_id)["session"] if prompt_id else session
            if not session:
                raise SaidError("어느 창에 보였는지 알 수 없다 — 이 창에서는 승인을 받을 수 없다")
            new = [{"key": key, "session": session, "at": IL._now(), "group": key}]
        if renew:
            rows[:] = [r for r in rows if (r["key"], r["session"]) not in {(n["key"], n["session"]) for n in new}]
        have = {(r["key"], r["session"]) for r in rows}
        rows += [r for r in new if (r["key"], r["session"]) not in have]
        IL._save(root, data)
    return {"ok": True, "key": key}


def _current(data: dict, prompt_id: str) -> dict:
    """그 창의 가장 최근 입력."""
    try:
        return IL._current_prompt(data, prompt_id)
    except IL.LedgerError as e:
        raise SaidError(str(e)) from e


def _kind(what: str) -> str:
    """`drop [2]` 처럼 대상이 붙은 일의 종류."""
    return what.partition(" ")[0]


def said(root, prompt_id: str, key: str, what: str, *, earlier: bool = False, look: bool = False) -> dict:
    """`key` 를 보고 한 말의 원문을 돌려주고 `what` 에 썼다고 적는다. 쓸 수 없으면 `SaidError`.

    `look` 이면 쓸 수 있는지만 보고 적지 않는다.
    `earlier` 면 가장 최근의 말이 아니어도 된다. 승인보다 먼저 말한 시험 결과를 읽을 때만 쓴다.
    """
    if not prompt_id:
        raise SaidError("사용자가 한 말의 입력 번호가 필요하다")
    with IL._locked(root):
        data = IL._load(root)
        used = [u for u in data.setdefault("used", []) if u["id"] == prompt_id]
        for u in used:
            if (u["key"], u["what"]) == (key, what):          # 끊긴 명령을 다시 부른 것
                return {"ok": True, "text": u["text"], "again": True}
        prompt = next((p for p in data["prompts"] if p["id"] == prompt_id), None) if earlier else None
        prompt = prompt or _current(data, prompt_id)
        if prompt.get("kind", "input") != "input":
            raise SaidError("선택지 창에서 고른 답이다 — 채팅으로 받은 말이 필요하다")
        rows = [r for r in data.setdefault("shown", []) if r["key"] == key]
        if not rows:
            raise SaidError("사용자에게 보인 기록이 없다 — 먼저 보이고 답을 받는다")
        mine = next((r for r in rows if r["session"] == prompt["session"]), None)
        if mine is None:
            raise SaidError("다른 창에 보인 것이다 — 이 창에서 다시 보이고 답을 받는다")
        if prompt["at"] <= mine["at"]:
            raise SaidError("보이기 전에 한 말이다 — 보인 뒤에 받은 답이 필요하다")
        if any(u["group"] != mine["group"] or (_kind(u["what"]), _kind(what)) not in TOGETHER for u in used):
            raise SaidError("이미 다른 승인에 쓴 말이다 — 이번 것을 묻고 답을 새로 받는다")
        if look:
            return {"ok": True, "text": prompt["text"], "again": False}
        data["used"].append({"id": prompt_id, "key": key, "what": what, "group": mine["group"],
                             "text": prompt["text"], "at": IL._now()})
        IL._save(root, data)
    return {"ok": True, "text": prompt["text"], "again": False}
