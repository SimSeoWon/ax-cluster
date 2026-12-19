"""완료 조건 케이스 다시 쓰기(`#1333` D4) — 승인 장부와 글이 맞아야 쓰고, 완료 조건 절만 바뀌는가.

실행: .venv/bin/python master/test_spec_rewrite.py
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import spec_block as SB              # noqa: E402
from master import spec_rewrite as SR            # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name} — {detail}")


OLD = ("## 문제·맥락\n\n왜\n\n## 초반 분류\n\n수정\n\n## 관측 결과\n\n화면\n\n"
       "## 범위·비범위\n\n안 함\n\n## 완료 조건\n\n- C1 검사 통과\n- C2 실측\n\n## 열린 결정\n\n없음")
DONE = "- K1 [E2E] 카드 · 경로: 8103 /cluster · 입력: 열기 · 기대: 지휘 상태 · 명령: curl -s localhost:8103/cluster"


class Iss:
    def __init__(self):
        self.body = "머리말\n\n" + SB.put("", OLD) + "\n꼬리말\n"
        self.writes = []

    def get(self, n):
        return {"description": self.body}

    def update(self, n, *, description, notes):
        self.body = description
        self.writes.append(notes)
        return "ok"


def ledger(tmp: Path, content: str, prompt="P1", action="confirm", issue=7, approves=("spec-rewrite",)) -> Path:
    """#1337 — 승인 질문은 approves spec-rewrite + content(완료 조건 원문) + Y(1번 confirm)."""
    from master import interview_ledger as L
    root = tmp / "lg"
    root.mkdir(exist_ok=True)
    L._path(root).write_text(json.dumps({"schema": 1, "questions": [
        {"id": "q1", "issue_id": issue, "stage": "decision", "question": f"완료 조건을 바꿀까요?\n\n{content}",
         "content": content.strip(), "approves": list(approves), "status": "answered",
         "action": action, "prompt_id": prompt, "pick": 1 if action == "confirm" else 2}],
        "prompts": []}, ensure_ascii=False), encoding="utf-8")
    return root


def err(fn) -> str:
    try:
        fn()
    except SR.RewriteError as e:
        return str(e)
    return ""


def main() -> int:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        iss = Iss()
        call = lambda root, done=DONE, pid="P1": SR.rewrite(7, done, prompt_id=pid, getter=iss.get,  # noqa: E731
                                                          updater=iss.update, ledger_root=root)
        ok_root = ledger(tmp, DONE)
        check("입력 ID 없음 거절", "prompt_id" in err(lambda: call(ok_root, pid="")))
        check("[중요] 다른 입력 ID 거절", "승인 기록이 없다" in err(lambda: call(ok_root, pid="P2")))
        other = ledger(tmp / "o", "다른 글") if (tmp / "o").mkdir() is None else None
        check("[중요] 보인 글과 쓰는 글이 다르면 거절", "승인 기록이 없다" in err(lambda: call(other)))
        follow = ledger(tmp / "f", DONE, action="stop") if (tmp / "f").mkdir() is None else None
        check("N(stop) 답 거절", "승인 기록이 없다" in err(lambda: call(follow)))
        noapp = ledger(tmp / "n", DONE, approves=("commit",)) if (tmp / "n").mkdir() is None else None
        check("#1337 approves spec-rewrite 아닌 질문 거절", "승인 기록이 없다" in err(lambda: call(noapp)))
        part = DONE + "\n- K2 [통합] 추가 · 경로: master/x.py · 입력: - · 기대: rc=0 · 명령: python -m master.x"
        check("#1337 승인 원문의 일부만/다른 글 → 거절", "승인 기록이 없다" in err(lambda: call(ok_root, done=part)))
        spaced = DONE.replace(" · 명령: ", " ·  명령: ")
        check("#1337 공백만 다른 글도 거절(정확 대조)", spaced != DONE and "승인 기록이 없다" in err(lambda: call(ok_root, done=spaced)))
        head = DONE + "\n\n## 열린 결정\n\n덮어쓰기"
        check("#1337 같은 수준 제목 든 글 거절", "같은 수준 이상의 제목" in err(lambda: call(ok_root, done=head)))
        bad_case = "- K1 [E2E] 화면 · 경로: 셸 · 입력: - · 기대: 성공 · 명령: echo 성공"
        check("#1337 케이스 판정이 승인 조회보다 먼저(승인 없어도 판정 사유)",
              "운영 경로" in err(lambda: call(ok_root, done=bad_case, pid="P9")))
        bad = "- K1 [E2E] 카드 · 경로: x · 입력: y · 기대: z · 명령: python -m unittest t"
        bad_root = ledger(tmp / "b", bad) if (tmp / "b").mkdir() is None else None
        check("[중요] 대역 E2E 거절", "대역" in err(lambda: call(bad_root, done=bad)) or "unittest" in err(lambda: call(bad_root, done=bad)))
        check("거절은 안 쓴다", iss.writes == [])
        out = call(ok_root)
        spec = SB.parse(iss.body)
        check("[중요] 다시 쓰기 → ok · 케이스", out["ok"] and out["cases"] == ["K1"], str(out))
        check("[중요] 완료 조건 절만 바뀐다", DONE in spec and "C1 검사 통과" not in spec
              and "## 열린 결정\n\n없음" in spec and "## 관측 결과\n\n화면" in spec, spec)
        check("영역 밖 본문 그대로", iss.body.startswith("머리말") and iss.body.rstrip().endswith("꼬리말"), iss.body[-60:])
        check("노트 표지 · 승인 질문", iss.writes[-1].startswith("[ax:spec-cases v=1]") and "q1" in iss.writes[-1])
        n_writes = len(iss.writes)
        check("#1337 쓴 승인 질문 재사용 거절", "승인 기록이 없다" in err(lambda: call(ok_root)) and len(iss.writes) == n_writes)
        m = SB.DIGEST_RE.search(iss.writes[-1])
        check("#1337 노트 해시 줄 = 새 스펙 해시", m and m.group(1) == SB.digest(spec), iss.writes[-1][-120:])
    check("완료 조건 절 없음 거절", "완료 조건 절" in err(lambda: SR.replace_done("## 목적\n\n x", DONE)))
    total = PASS + FAIL
    print(f"{'OK' if FAIL == 0 else 'FAIL'} test_spec_rewrite: {PASS}/{total} 통과")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
