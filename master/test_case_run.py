"""마감 관문 실측 케이스 실행(`#1333`) — 명령을 실제로 돌려 기대 관측과 맞아야 통과하는가.

실행: .venv/bin/python master/test_case_run.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import case_run as CR                # noqa: E402
from master import issue_infra as INF            # noqa: E402
from master import spec_block as SB              # noqa: E402
from master import spec_cases as SC              # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name} — {detail}")


def spec(done: str) -> str:
    return ("## 문제·맥락\n\n왜\n\n## 초반 분류\n\n수정\n\n## 관측 결과\n\n화면\n\n"
            f"## 범위·비범위\n\n안 함\n\n## 완료 조건\n\n{done}\n\n## 열린 결정\n\n없음")


def body(done: str) -> str:
    return SB.put("본문\n", spec(done))


# #1337 — E2E 명령은 경로 칸의 운영 경로를 부른다(여기서는 /bin/echo 를 운영 경로로 적은 시험 데이터)
OK_CASE = "- K1 [E2E] 인사 · 경로: /bin/echo · 입력: echo · 기대: hello-1333 · 명령: /bin/echo hello-1333"
BAD_CASE = "- K2 [E2E] 틀린 기대 · 경로: /bin/echo · 입력: echo · 기대: 다른글 · 명령: /bin/echo hello-1333"
RC_CASE = "- K3 [통합] 실패 종료코드 기대 · 기대: rc=3 · 명령: sh -c 'echo nope; exit 3'"


def t_matching():
    check("rc 없음 → 0 요구 · 글", CR.expect_parts("deny 문구") == (0, "deny 문구"))
    check("rc 표지 분리", CR.expect_parts("rc=2 · 거절") == (2, "거절"))
    check("글 포함 · rc0 → 통과", CR.matches("Hello", 0, "say hello world"))
    check("rc 다르면 실패", not CR.matches("hello", 1, "hello"))
    check("글 없으면 실패", not CR.matches("bye", 0, "hello"))
    check("rc 만 기대 → 글 무관", CR.matches("rc=3", 3, "anything"))


def t_from_body():
    cases, why = CR.from_body("스펙 없음")
    check("스펙 영역 없음 → 거절", not cases and "스펙 영역이 없다" in why, why)
    cases, why = CR.from_body(body("검사 통과"))
    check("[중요] 옛 완료 조건(케이스 아님) → 거절 · 다시 쓰기 안내", not cases and "spec_cases_tool" in why, why)
    cases, why = CR.from_body(body(OK_CASE))
    check("케이스 읽기", [c.id for c in cases] == ["K1"] and not why, why)


def t_run_real():
    with tempfile.TemporaryDirectory() as d:
        cases, _ = CR.from_body(body("\n".join([OK_CASE, BAD_CASE, RC_CASE])))
        res = CR.run(cases, cwd=d)
        check("[중요] 실제 셸 실행 — 맞는 기대 통과", res[0]["ok"] and res[0]["rc"] == 0, str(res[0]))
        check("[중요] 실제 셸 실행 — 틀린 기대 실패", not res[1]["ok"] and res[1]["tail"] == ["hello-1333"], str(res[1]))
        check("rc=3 기대 통과", res[2]["ok"] and res[2]["rc"] == 3, str(res[2]))
        line = CR.summary(res)
        check("요약 줄", line.startswith("실측 케이스 2/3 통과 — 실패: K2[E2E] rc=0"), line)
        only = CR.run(cases, cwd=d, levels=("통합",))
        check("수준 골라 돌리기", [r["id"] for r in only] == ["K3"])
        rc, out = CR.default_runner("sleep 5", d, timeout=1)
        check("#1337 시간 초과 → rc None · 사유", rc is None and "시간 초과" in out, f"{rc} {out[:80]}")
        check("#1337 시간 초과는 기대 rc=124 여도 실패", not CR.matches("rc=124", rc, out))


def _alive(pid: int) -> bool:
    """좀비(Z)는 끝난 것으로 본다 — 부모가 죽은 자식은 상위 회수자가 늦게 거둘 수 있다."""
    import time
    for _ in range(20):
        try:
            state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
        except (OSError, IndexError):
            return False
        if state == "Z":
            return False
        time.sleep(0.05)
    return True


def t_isolation_1337():
    with tempfile.TemporaryDirectory() as d:
        pidf = Path(d) / "pid"
        rc, _ = CR.default_runner(f"sh -c 'sleep 30 & echo $! > {pidf}; sleep 30'", d, timeout=1)
        pid = int(pidf.read_text().strip())
        alive = _alive(pid)
        check("#1337 시간 초과면 자식 프로세스까지 끝낸다", rc is None and not alive, f"rc={rc} alive={alive}")
        rc, _ = CR.default_runner(f"sleep 30 & echo $! > {pidf}; echo done", d, timeout=10)
        pid = int(pidf.read_text().strip())
        alive = _alive(pid)
        check("#1337 정상 종료 뒤 남은 백그라운드 자식도 끝낸다", rc == 0 and not alive, f"rc={rc} alive={alive}")
        big = CR.OUTPUT_CAP * 3
        rc, out = CR.default_runner(f"head -c {big} /dev/zero | tr '\\0' x; echo END-1337", d, timeout=30)
        check("#1337 출력 상한 — 앞뒤만 읽고 끝 줄은 남는다",
              rc == 0 and len(out) < CR.OUTPUT_CAP + 200 and out.rstrip().endswith("END-1337") and "생략" in out,
              f"rc={rc} len={len(out)}")
    check("#1337 옛 스펙 안내는 prompt_id 인자", "prompt_id" in CR.REWRITE_HINT and "user_answer" not in CR.REWRITE_HINT)
    check("#1337 요약 줄 — 시간 초과 표기",
          "K9[E2E] 시간 초과" in CR.summary([{"id": "K9", "level": "E2E", "rc": None, "expect": "x", "ok": False}]))


def approved(desc: str) -> dict:
    """스펙 기록 노트(승인 당시 해시)가 달린 일감 — #1337 D2."""
    note = f"[ax:interview-spec v=1]\n스펙 기록\n\n{SB.digest_note(SB.parse(desc))}"
    return {"description": desc, "journals": [{"notes": note}]}


def put_sweep(d, rc: int = 0) -> None:
    """#1511 — 관문이 더하는 전체 검사 자리. 실제 전체 검사 대신 곧바로 끝나는 명령을 둔다.

    `rc` 마다 파일 크기를 다르게 한다. 1초 안에 같은 크기로 다시 쓰면 파이썬이 앞 내용의 캐시를 쓴다(`#1509`).
    """
    (Path(d) / "master").mkdir(exist_ok=True)
    (Path(d) / "master" / "sweep.py").write_text(f"import sys\nprint('sweep-1511')\nsys.exit({rc})\n" + "#" * rc)


def own(seen) -> list:
    """더해진 전체 검사를 뺀, 스펙에 적힌 명령만."""
    return [c for c in seen if "master.sweep" not in (c if isinstance(c, str) else c[0])]


def t_with_sweep_1511():
    def ids(cmd, expect="실패 파일 0개"):
        case = SC.Case("K9", "통합", "", {"기대": expect, "명령": cmd})
        return [c.id for c in CR.with_sweep([case])]
    for cmd in ("python -m master.sweep", "/a/.venv/bin/python -B -m master.sweep", "python3 -m master.sweep --jobs 4",
                "AX_PROJECTS_ROOT=/x python -m master.sweep"):
        check(f"[중요] #1511 이미 있으면 더하지 않는다 — {cmd}", ids(cmd) == ["K9"], str(ids(cmd)))
    for cmd in ("python -m master.sweep --only a", "python -m master.sweep --changed", "python -m master.sweep | tail -1",
                "python -m master.sweep; true", "echo python -m master.sweep", "python a.py master.sweep"):
        check(f"[중요] #1511 전체 검사로 치지 않는다 — {cmd}", ids(cmd) == ["K9", CR.SWEEP_ID], str(ids(cmd)))
    check("#1511 실패를 기대하는 줄은 전체 검사가 아니다", ids("python -m master.sweep", "rc=1") == ["K9", CR.SWEEP_ID])


def t_gate_1511():
    log = INF.Log("finish", 1511, tag="test")
    good = approved(body(OK_CASE))
    with tempfile.TemporaryDirectory() as d:
        put_sweep(d)
        found = {}
        r = INF.cases_gate(1511, getter=lambda n: good, injected=False, log=log, cwd=d, found=found)
        check("[중요] #1511 스펙에 없는 전체 검사를 실제로 돌린다", r is None and any("끝줄 sweep-1511" in x for x in log.lines)
              and any("더해 돌린다" in x for x in log.lines), str(log.lines))
        check("#1511 저장 위치가 없으면 저장했다고 하지 않는다", not found.get("stored"), str(found))
        put_sweep(d, 1)
        r = INF.cases_gate(1511, getter=lambda n: good, injected=False, log=log, cwd=d)
        check("[중요] #1511 전체 검사가 실패하면 거절", r and r["step"] == "cases" and CR.SWEEP_ID in r["why"], str(r)[:300])


def t_gate_1509():
    log = INF.Log("finish", 1509, tag="test")
    with tempfile.TemporaryDirectory() as top:
        d, root, seen = Path(top) / "repo", Path(top) / "twin", []
        (d / "tests/e2e/1509").mkdir(parents=True)
        (d / "tests/e2e/1509/far.py").write_text("SSH = ['ssh', 'u@h']", encoding="utf-8")
        far = approved(body("- K1 [E2E] 연결 · 경로: tests/e2e/1509/far.py · 입력: 없음 · 기대: 됨 · 명령: python tests/e2e/1509/far.py"))
        r = INF.cases_gate(1509, getter=lambda n: far, injected=True, log=log, cwd=str(d), store_root=root,
                           runner=lambda c, cwd: (seen.append(c) or (0, "됨")))
        check("[중요] #1509 틀 없는 시험은 돌리기 전에 거절", r and "far.py" in r["why"] and not seen, str(r)[:300])
        good = approved(body(OK_CASE))
        r = INF.cases_gate(1509, getter=lambda n: good, injected=True, log=log, cwd=str(d), store_root=root,
                           runner=lambda c, cwd: (1, "첫 줄\n" + "줄\n" * 40))
        path = Path((r or {}).get("cases", [{}])[0].get("log") or "/없음")
        check("[중요] #1509 실패한 케이스의 전체 로그와 위치", path.is_file() and path.read_text(encoding="utf-8").startswith("첫 줄")
              and str(root) in str(path) and any(str(path) in x for x in log.lines), str(path))


def t_gate():
    log = INF.Log("finish", 1333, tag="test")
    good = approved(body(OK_CASE))
    bad = approved(body(BAD_CASE))
    with tempfile.TemporaryDirectory() as d:
        put_sweep(d)
        r = INF.cases_gate(1333, getter=lambda n: good, injected=False, log=log, cwd=d)
        check("[중요] 관문 — 실제 실행 통과 → None", r is None, str(r))
        r = INF.cases_gate(1333, getter=lambda n: bad, injected=False, log=log, cwd=d)
        check("[중요] 관문 — 기대 불일치 → 거절 · 케이스 결과", r and r["step"] == "cases" and not r["ok"]
              and r["cases"][0]["id"] == "K2" and "1/1" not in r["why"], str(r)[:300])
        r = INF.cases_gate(1333, getter=lambda n: approved(body("검사")), injected=False, log=log, cwd=d)
        check("관문 — 옛 스펙 거절", r and "케이스" in r["why"], str(r)[:300])
        r = INF.cases_gate(1333, getter=lambda n: 1 / 0, injected=False, log=log, cwd=d)
        check("관문 — 읽기 실패 거절(fail-closed)", r and "읽지 못해" in r["why"], str(r)[:300])
        r = INF.cases_gate(1333, getter=lambda n: bad, injected=True, log=log, cwd=d)
        check("관문 — 대역 실행 · runner 없음 → 생략 로그", r is None and any("관문 생략" in x for x in log.lines))
        seen = []
        r = INF.cases_gate(1333, getter=lambda n: good, injected=True, log=log, cwd=d,
                           runner=lambda c, cwd: (seen.append((c, cwd)) or (0, "hello-1333")))
        check("관문 — 주입 runner 는 명령·cwd 를 받는다", r is None and own(seen) == [("/bin/echo hello-1333", d)], str(seen))


def t_gate_1337():
    import json
    log = INF.Log("finish", 1337, tag="test")
    with tempfile.TemporaryDirectory() as d:
        led = Path(d) / "led"
        led.mkdir()
        put_sweep(d)
        good = approved(body(OK_CASE))
        r = INF.cases_gate(1337, getter=lambda n: good, injected=False, log=log, cwd=d, ledger_root=led)
        check("#1337 통과 케이스도 rc·끝줄 로그", r is None and any("K1[E2E] rc=0 · 통과 · 끝줄 hello-1333" in x
                                                              for x in log.lines), str(log.lines[-3:]))
        changed = {**good, "description": body(OK_CASE.replace("hello-1333", "hello-x"))}
        r = INF.cases_gate(1337, getter=lambda n: changed, injected=False, log=log, cwd=d, ledger_root=led,
                           runner=lambda c, cwd: (_ for _ in ()).throw(AssertionError("돌면 안 된다")))
        check("#1337 승인 뒤 바뀐 스펙 → 명령 안 돌리고 거절", r and r["step"] == "cases" and "승인 뒤 바뀌었다" in r["why"],
              str(r)[:300])
        bare = {"description": body(OK_CASE)}
        r = INF.cases_gate(1337, getter=lambda n: bare, injected=False, log=log, cwd=d, ledger_root=led)
        check("#1337 해시 노트·장부 근거 없음 → 거절", r and "해시를 찾지 못했다" in r["why"], str(r)[:300])
        from master import interview_ledger as L
        L._path(led).write_text(json.dumps({"questions": [
            {"issue_id": 1337, "stage": "spec", "status": "answered", "content": spec(OK_CASE)}]}), encoding="utf-8")
        old = {"description": body(OK_CASE), "journals": [{"notes": "[ax:interview-spec v=1]\n옛 노트(해시 없음)"}]}
        r = INF.cases_gate(1337, getter=lambda n: old, injected=False, log=log, cwd=d, ledger_root=led)
        check("#1337 해시 없는 옛 노트 → 장부의 승인된 스펙 본문으로 대조 통과", r is None, str(r)[:300])
        r = INF.cases_gate(1337, getter=lambda n: good, injected=False, log=log, cwd=str(Path(d) / "없는-폴더"),
                           ledger_root=led)
        check("#1337 실행 예외(없는 작업 폴더) → step=cases 거절", r and r["step"] == "cases"
              and "돌리지 못했다" in r["why"], str(r)[:300])


def t_gate_1363():
    """`#1363` — 미리보기가 전부 통과하면 저장, 확정 때 키가 같으면 명령을 다시 돌리지 않는다."""
    import subprocess
    from master import case_preview as CP

    def git(d, *a):
        subprocess.run(["git", *a], cwd=d, capture_output=True, text=True, check=True)

    def boom(c, cwd):
        raise AssertionError("재사용이면 돌면 안 된다")

    log = INF.Log("finish", 1363, tag="test")
    good = approved(body(OK_CASE))
    with tempfile.TemporaryDirectory() as top:
        root = Path(top) / "twin"                       # 트윈은 저장소 밖이다(운영과 같다)
        d = str(Path(top) / "repo")
        Path(d).mkdir()
        git(d, "init", "-q")
        git(d, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "a")
        seen = []
        run = lambda c, cwd: (seen.append(c) or (0, "hello-1333"))   # noqa: E731
        r = INF.cases_gate(1363, getter=lambda n: good, injected=True, log=log, cwd=d, runner=run, store_root=root)
        check("[중요] #1363 미리보기 통과 → 저장", r is None and len(own(seen)) == 1 and (root / CP.STATE_NAME).exists()
              and any("미리보기 결과 저장" in x for x in log.lines), str(log.lines[-2:]))
        r = INF.cases_gate(1363, getter=lambda n: good, injected=True, log=log, cwd=d, runner=boom, store_root=root,
                           confirm=True)
        check("[중요] #1363 확정 · 같은 키 → 재사용(명령 0회)", r is None
              and any("미리보기 결과 재사용" in x for x in log.lines)
              and any("2/2 통과 (재사용)" in x for x in log.lines), str(log.lines[-3:]))
        git(d, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "b")
        r = INF.cases_gate(1363, getter=lambda n: good, injected=True, log=log, cwd=d, runner=run, store_root=root,
                           confirm=True)
        check("[중요] #1363 끝 커밋이 바뀌면 다시 실행", r is None and len(own(seen)) == 2, str(seen))
        bad = approved(body(OK_CASE))
        fail = lambda c, cwd: (seen.append(c) or (1, "nope"))   # noqa: E731
        CP.clear(root, 1363)
        r = INF.cases_gate(1363, getter=lambda n: bad, injected=True, log=log, cwd=d, runner=fail, store_root=root)
        check("#1363 미리보기 실패 → 거절 · 저장 안 함", r and r["step"] == "cases" and CP.match(
            root, CP.key(1363, d, "", [])) is None and not (CP._load(root).get("1363")), str(CP._load(root)))
        r = INF.cases_gate(1363, getter=lambda n: good, injected=True, log=log, cwd=d, runner=run, store_root=root,
                           confirm=True)
        check("#1363 실패 뒤 확정 → 다시 실행", r is None and len(own(seen)) == 4, str(seen))
        n0 = len(own(seen))
        INF.cases_gate(1363, getter=lambda n: good, injected=True, log=log, cwd=d, runner=run)
        INF.cases_gate(1363, getter=lambda n: good, injected=True, log=log, cwd=d, runner=run, confirm=True)
        check("#1363 저장 위치 없음 → 재사용 없음(2회 실행)", len(own(seen)) == n0 + 2, str(seen))
        INF.preview_clear(root, 1363, log)
        INF.preview_clear(INF.NO_LOCK, 1363, log)
        check("#1363 기록 삭제 · NO_LOCK 은 건너뜀", CP._load(root).get("1363") is None)


def main() -> int:
    for fn in (t_matching, t_from_body, t_run_real, t_isolation_1337, t_with_sweep_1511, t_gate_1511, t_gate_1509, t_gate, t_gate_1337, t_gate_1363):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if FAIL == 0 else 'FAIL'} test_case_run: {PASS}/{total} 통과")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
