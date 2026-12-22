"""`#1364` K1 — 분할 전후 `ask`·`stop_check` 차분.

시작 리비전의 `interview_ledger` 와 지금 코드에 같은 무작위 연산 묶음(질문 등록·입력·답 판정·멈춤 판정·
post-e2e 기록·차단 초기화)을 같은 순서로 넣는다. 연산마다 반환값(예외는 종류·문장)과 장부 JSON 바이트를 비교한다.
정상·거절 경로(승인 칸·스펙·경량·멈춤·가려진 답·post-e2e·연속 차단 상한)가 모두 나오도록 보기를 고른다.
"""
from __future__ import annotations

import json
import random
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

from master import interview_ledger as NEW  # noqa: E402

OLD = common.old_module("master/interview_ledger.py", "old_interview_ledger_1364")
SEQS, OPS = 400, 30

CASE = ("- K1 [E2E] 실행 · 경로: /bin/sh · 입력: 없음 · 기대: ok · 명령: /bin/sh -c 'echo ok'")
SPEC_OK = ("## 문제·맥락\n\n왜\n\n## 초반 분류\n\n수정\n\n## 관측 결과\n\n화면\n\n"
           f"## 범위·비범위\n\n안 함\n\n## 완료 조건\n\n{CASE}\n\n## 열린 결정\n\n없음")
SPEC_BAD = "## 문제·맥락\n\n왜만 있다"
SPEC_NOCASE = SPEC_OK.replace(CASE, "- 그냥 된다")


def _repo(tmp: Path) -> str:
    r = tmp / "repo"
    r.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
    return str(r)


def _latest(root: Path, rnd: random.Random, session: str) -> str:
    p = root / NEW.STATE_NAME
    if not p.exists():
        return ""
    rows = [x for x in json.loads(p.read_text(encoding="utf-8"))["prompts"] if x.get("session") == session]
    pick = rnd.random()
    if not rows or pick < 0.1:
        return "bogus"
    return rows[-1]["id"] if pick < 0.85 else rows[0]["id"]


HOT = ("decision", "spec", "classify")                # 답 판정과 겹치도록 정상 질문은 이 단계에 몰아 둔다


def _valid_ask(rnd: random.Random, repo: str, pid: str) -> tuple:
    """등록이 통과하는 질문 — 일반·승인(git·명령 원문·스펙 다시 쓰기)·스펙 본문."""
    stage = rnd.choice(HOT)
    kw = dict(confidence=rnd.choice([80, 90, 60]), gaps="빈 것", prompt_id=pid)
    alts = rnd.choice([[], ["대안"], ["a", "b"]])
    rec = "추천"
    if stage == "spec":
        kw["content"] = SPEC_OK
        if rnd.random() < 0.4:                      # 경량 선택(#1198) — 보기·입력 ID 가 있어야 통과한다
            alts = alts or ["일반 절차"]
            kw["lightweight"] = {"content": SPEC_OK, "paths": rnd.choice([["master/x.py"], ["tests/e2e/x.py"], ["../x"]]),
                                 "checks": rnd.choice([[[".venv/bin/python", "-B", "master/test_x.py"]], [".venv/bin/python x"]])}
    elif stage == "decision" and rnd.random() < 0.6:
        rec, alts = "Y", ["N"]
        kw.update(rnd.choice([
            dict(approves=["commit"], scope={"repo": repo, "branch": "main"}),
            dict(approves=["commit", "push"], scope={"repo": repo, "branch": "main"}),
            dict(approves=["force"], scope={"repo": repo, "branch": "main", "refs": ["refs/heads/x", "y"]}),
            dict(approves=["unresolved"], scope={"command": "git x"}),
            dict(approves=["post-e2e"]),
            dict(approves=["spec-rewrite"], content="- K1 [E2E] 새 조건"),
        ]))
    return (rnd.choice([1, 2]), stage, "질문?", rec, alts), kw


def _answer(root: Path, rnd: random.Random, session: str) -> tuple:
    """현재 세션 최신 입력의 (ID, 원문) — 대개 맞는 짝을 주고 가끔 어긋나게 한다."""
    p = root / NEW.STATE_NAME
    rows = [x for x in json.loads(p.read_text(encoding="utf-8"))["prompts"]
            if x.get("session") == session] if p.exists() else []
    if not rows:
        return "bogus", "1"
    pid, text = rows[-1]["id"], rows[-1]["text"]
    return (pid, text) if rnd.random() < 0.85 else (pid, text + "!")


def _ask_args(rnd: random.Random, repo: str, pid: str) -> tuple:
    if rnd.random() < 0.5:
        return _valid_ask(rnd, repo, pid)
    stage = rnd.choice(list(NEW.STAGES) + ["bogus"])
    rec = rnd.choice(["추천", "", "Y"])
    alts = rnd.choice([[], ["N"], ["a", "b"], ["a", "b", "c", "d"], ["", "x"]])
    approves = rnd.choice([None, None, ["commit"], ["commit", "push"], ["force"], ["branch-delete"],
                           ["spec-rewrite"], ["unresolved"], ["post-e2e"], ["bogus"], []])
    if approves and rnd.random() < 0.6:
        stage, rec, alts = "decision", "Y", ["N"]
    scope = rnd.choice([None, {"repo": repo, "branch": "main"}, {"repo": repo, "branch": "main", "refs": ["refs/heads/x"]},
                        {"repo": repo, "branch": "main", "refs": []}, {"command": "git push --force"},
                        {"repo": "/nonexistent-1364", "branch": "m"}, "scope"])
    content = rnd.choice(["", SPEC_OK, SPEC_BAD, SPEC_NOCASE, "새 완료 조건"])
    light = rnd.choice([None, None, None, {}, {"content": SPEC_OK, "paths": ["master/x.py"], "checks": ["python -m x"]},
                        {"content": SPEC_BAD, "paths": ["x"], "checks": []}, {"content": "x", "paths": [], "checks": []}])
    if stage == "spec" and rnd.random() < 0.5:
        content = SPEC_OK
    kw = dict(confidence=rnd.choice([80, 50, 101, True, None, "80", 0, 70]), gaps=rnd.choice(["", "빈 것"]),
              prompt_id=pid, require_prompt=rnd.random() < 0.2, lightweight=light, content=content,
              approves=approves, scope=scope)
    return (rnd.choice([1, 2]), stage, rnd.choice(["질문?", "", "  "]), rec, alts), kw


def _ops(rnd: random.Random, root: Path, repo: str):
    """(이름, 함수 이름, 위치 인자, 키워드 인자) — 모듈 무관한 연산 서술."""
    for _ in range(OPS):
        session = rnd.choice(["s1", "s2", ""])
        kind = rnd.random()
        if kind < 0.08:                                 # 묻고 → 답하고 → 판정하는 한 턴(같은 일감·단계)
            session = session or "s2"
            args, kw = _valid_ask(rnd, repo, _answer(root, rnd, session)[0])
            yield "ask", args, kw
            text = rnd.choice(["1", "Y", "N", "2", "멈춰", "좋아"])
            yield "record_prompt", (text,), dict(session=session, kind=rnd.choice(["input", "input", "choice"]))
            pid, text = _answer(root, rnd, session)
            yield "assess_answer", (args[0], args[1], text), dict(
                prompt_id=pid, action=rnd.choice(["confirm", "confirm", "followup", "stop"]),
                divergence=rnd.choice(["none", "none", "add", "flip"]), divergence_reason="이유",
                option=rnd.choice([0, 1, 1, 2]), spec_content=rnd.choice(["", SPEC_OK]))
        elif kind < 0.25:
            text = rnd.choice(["1", "진행해", "멈춰", "그만해", "좋아 진행", "stop", "Y", "N", "보류하고 딴 거", "", "2",
                               "멈춰 줘"])
            yield "record_prompt", (text,), dict(session=session, kind=rnd.choice(["input", "input", "choice", "x"]))
        elif kind < 0.5:
            args, kw = _ask_args(rnd, repo, _latest(root, rnd, session) if rnd.random() < 0.8 else "")
            yield "ask", args, kw
        elif kind < 0.62:
            session = session or "s1"                    # 빈 세션 입력은 답의 근거가 되지 못한다
            pid, text = _answer(root, rnd, session)
            yield "assess_answer", (rnd.choice([1, 2]), rnd.choice(HOT), text), dict(
                prompt_id=pid, action=rnd.choice(["confirm", "confirm", "followup", "stop", "x"]),
                divergence=rnd.choice(["none", "none", "add", "flip", "x"]), divergence_reason=rnd.choice(["이유"] * 5 + [""]),
                option=rnd.choice([0, 1, 1, 2]))
        elif kind < 0.9:
            verdict = rnd.choice([None, {"verdict": "resume", "tasks": ["T1"]}, {"verdict": "next", "tasks": ["T2"]},
                                  {"verdict": "stop"}, {}, {"verdict": "interview_needed"}])
            yield "stop_check", (), dict(active_issue=rnd.choice([None, 1, 2]), verdict=verdict, session=session)
        elif kind < 0.95:
            failed = rnd.choice([[{"id": "K1", "level": "E2E", "rc": 1, "expect": "ok", "command": "x"}], []])
            yield "record_post_e2e", (rnd.choice([1, 2]), failed), dict(occupant=rnd.choice([None, 1, 2]))
        elif kind < 0.98:
            yield "close_post_e2e", (rnd.choice([1, 2]), "no"), {}
        else:
            yield "reset_stop_blocks", (), dict(session=session)


REASONS = (("연속 차단 상한", "상한"), ("마감 뒤 E2E", "post-e2e"), ("미처리 답변", "미처리 답"), ("일감 잠금 활성", "진행"),
           ("사용자 멈춤", "멈춤"), ("답 대기 질문", "답 대기"), ("활성 일감 없음", "일감 없음"), (" 판정 ", "판정"))


def _reason_kind(got: str) -> str:
    """멈춤 판정 갈래 — 사유 문장으로 센다(어느 갈래를 지났는지 보이게)."""
    return next((k for w, k in REASONS if w in got), "기타")


def _call(mod, root: Path, name: str, args: tuple, kw: dict) -> str:
    try:
        got = getattr(mod, name)(root, *args, **kw)
        return "ok " + json.dumps(got, ensure_ascii=False, sort_keys=True, default=str)
    except Exception as e:                              # noqa: BLE001 — 예외도 비교 대상이다
        return f"err {type(e).__name__}: {e}"


def _bytes(root: Path) -> bytes:
    p = root / NEW.STATE_NAME
    return p.read_bytes() if p.exists() else b""


def main() -> int:
    total = diff = 0
    seen = {}
    with tempfile.TemporaryDirectory(prefix="ax1364-k1-") as t:
        tmp = Path(t)
        repo = _repo(tmp)
        for seed in range(SEQS):
            a, b = tmp / f"old{seed}", tmp / f"new{seed}"
            common.make_deterministic(OLD)
            common.make_deterministic(NEW)
            rnd = random.Random(seed)
            for name, args, kw in _ops(rnd, b, repo):
                ra, rb = _call(OLD, a, name, args, kw), _call(NEW, b, name, args, kw)
                total += 1
                key = name + (" " + rb.split(":", 1)[0] if rb.startswith("err") else
                              (" block" if '"block": true' in rb else " ok"))
                if name == "ask" and '"lightweight"' in rb:
                    key += " 경량"
                if name == "stop_check":
                    key += " " + _reason_kind(rb)
                seen[key] = seen.get(key, 0) + 1
                if ra != rb or _bytes(a) != _bytes(b):
                    diff += 1
                    if diff <= 3:
                        print(f"[다름] seed {seed} {name} {args} {kw}\n 전: {ra[:400]}\n 후: {rb[:400]}")
    print("경로별 연산 수: " + " · ".join(f"{k} {v}" for k, v in sorted(seen.items())))
    print(f"K1 차분: 시퀀스 {SEQS} · 연산 {total} · 다름 {diff}")
    return 1 if diff else 0


if __name__ == "__main__":
    raise SystemExit(main())
