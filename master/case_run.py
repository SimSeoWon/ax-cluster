"""마감 관문의 실측 케이스 실행 (`#1333`) — 세션이 쓴 근거 문장이 아니라 명령의 실제 결과로 마감한다.

스펙 영역의 완료 조건 케이스(`spec_cases`)를 읽어 명령을 직접 돌리고 기대 관측과 대조한다.

    기대 대조   기대 칸의 `rc=<n>` 은 종료코드로 본다(없으면 rc 0 을 요구한다).
                나머지 글은 출력(stdout+stderr)에 그대로 들어 있어야 한다(대소문자 무시).
    실패        케이스별 rc · 기대 · 출력 끝 줄을 그대로 돌려준다 — 고칠 자리를 사람이 바로 본다.
    옛 스펙     케이스 형식이 아니면 거절한다(`#1333` D4) — 완료 조건을 케이스로 다시 쓴 뒤 마감한다.
    실행 위치   마스터 AXCluster 일감 worktree. `.33` 이 주관하는 언리얼 프로젝트 마감에는 넣지 않는다(사용자 2026-12-19).
    #1511      스펙에 전체 검사(`master.sweep`)가 없으면 마감 관문이 하나 더해 돌린다(`with_sweep`).
    #1337      시간 초과는 기대 rc 와 무관하게 실패(rc 는 None) · 명령은 새 세션(프로세스 그룹)에서 돌고 시간 초과면
               그룹째 종료·회수 · 출력은 임시 파일로 받아 앞뒤 OUTPUT_CAP 바이트만 읽는다(메모리 상한).
"""
from __future__ import annotations

import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile

from master import spec_block as SB
from master import spec_cases as SC

TIMEOUT = 600
TAIL = 12
OUTPUT_CAP = 1 << 20                                 # 출력은 앞뒤 합쳐 이 바이트만 읽는다(#1337)
RC_RE = re.compile(r"\brc\s*=\s*(-?\d+)")
REWRITE_HINT = ("완료 조건을 케이스 형식으로 다시 쓴다 — 새 완료 조건 글 전체를 담은 승인 질문(approves "
                "spec-rewrite)에 사용자 Y 를 기록한 뒤 spec_cases_tool(issue_id, done, prompt_id) 로 "
                "완료 조건 절만 바꾼다 (#1333 D4)")


def expect_parts(expect: str) -> tuple[int, str]:
    """(기대 rc, 출력에 있어야 할 글). rc 표지가 없으면 0."""
    m = RC_RE.search(expect or "")
    rc = int(m.group(1)) if m else 0
    text = RC_RE.sub("", expect or "").strip(" ·,;")
    return rc, text


def matches(expect: str, rc, output: str) -> bool:
    """rc 가 None(시간 초과·실행 불가)이면 기대와 무관하게 실패다 (`#1337`)."""
    if rc is None:
        return False
    want_rc, text = expect_parts(expect)
    return rc == want_rc and (not text or text.lower() in (output or "").lower())


def _read_capped(fh) -> str:
    fh.seek(0, os.SEEK_END)
    size = fh.tell()
    fh.seek(0)
    if size <= OUTPUT_CAP:
        data = fh.read()
    else:
        half = OUTPUT_CAP // 2
        head = fh.read(half)
        fh.seek(size - half)
        data = head + f"\n…(출력 {size} 바이트 중 가운데 생략)…\n".encode() + fh.read()
    return data.decode("utf-8", "replace")


def _kill_group(proc) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    proc.wait()


def default_runner(command: str, cwd: str | None, timeout: int = TIMEOUT, env: dict | None = None) -> tuple:
    """(rc, 출력). 시간 초과는 (None, 사유) — 프로세스 그룹째 끝내고 회수한다 (`#1337`).

    `env` 는 덧붙일 환경 변수다(재기동 뒤 E2E 가 `AX_MCP_CALL_TARGET=ops` 를 싣는다).
    """
    full = {**os.environ, **env} if env else None
    with tempfile.TemporaryFile() as out:
        proc = subprocess.Popen(command, shell=True, cwd=cwd, stdout=out, stderr=subprocess.STDOUT,
                                stdin=subprocess.DEVNULL, start_new_session=True, env=full)
        try:
            rc = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_group(proc)
            return None, f"시간 초과({timeout}초) — 프로세스 그룹을 끝냈다\n" + _read_capped(out)
        except BaseException:
            _kill_group(proc)
            raise
        try:                                         # 셸이 끝나도 남은 자식(백그라운드) 정리
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        return rc, _read_capped(out)


# #1511 — 전체 검사로 치는 명령: 옵션 없는 master.sweep 하나(병렬 개수만 허용). 파이프나 뒤에 붙인 명령이 있으면 아니다
SWEEP_RE = re.compile(r"^(?:[A-Za-z_]\w*=\S*\s+)*\S*python[\d.]*(?:\s+-[A-Za-z]+)*?\s+-m\s+master\.sweep"
                      r"(?:\s+--jobs[ =]\d+)?$")
SWEEP_ID = "전체검사"


def with_sweep(cases) -> list:
    """스펙에 전체 검사가 없으면 끝에 하나 더한 케이스 목록 (`#1511`).

    커밋 전 전체 검사를 없앤 뒤(`#1466`) 스펙에 적지 않은 일감은 전체 검사 없이 마감됐다. 문서만 바꾼 일감도 예외가 없다.
    `--only`·`--changed` 는 전체 검사로 치지 않는다. 애매한 모양이면 더한다 — 빠지는 것보다 한 번 더 도는 편이 낫다.
    """
    cases = list(cases)
    if any(SWEEP_RE.match(c.command) and expect_parts(c.expect)[0] == 0 for c in cases):
        return cases
    fields = {"기대": "rc=0", "명령": f"{shlex.quote(sys.executable)} -m master.sweep"}
    return [*cases, SC.Case(SWEEP_ID, "통합", "마감이 더한 전체 검사 (#1511)", fields)]


def _keep(folder, case_id: str, text: str) -> str:
    """실패한 케이스의 전체 출력을 남긴다 → 파일 위치. 못 남기면 빈 글 (`#1509`)."""
    try:
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"{re.sub(r'[^0-9A-Za-z가-힣_-]', '_', case_id)}.log")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text or "")
        return path
    except OSError:
        return ""


def run(cases, *, cwd: str | None, runner=None, levels=None, keep=None) -> list[dict]:
    """케이스를 돌린 결과 목록. `levels` 를 주면 그 수준만. `keep` 폴더를 주면 실패한 케이스의 전체 출력을 남긴다."""
    runner = runner or default_runner
    out = []
    for c in cases:
        if levels and c.level not in levels:
            continue
        rc, text = runner(c.command, cwd)
        lines = (text or "").rstrip().splitlines()
        out.append({"id": c.id, "level": c.level, "command": c.command, "expect": c.expect, "rc": rc,
                    "ok": matches(c.expect, rc, text), "tail": lines[-TAIL:]})
        if keep and not out[-1]["ok"]:
            out[-1]["log"] = _keep(keep, c.id, text)
    return out


def from_body(body: str):
    """본문의 스펙 케이스. (케이스 목록, 거절 사유)."""
    spec = SB.parse(body or "")
    if not spec:
        return [], "스펙 영역이 없다 — 실측 케이스 없이 마감하지 않는다 (#1333)"
    try:
        return SC.check(spec), ""
    except SC.CaseError as e:
        return [], f"{e} — {REWRITE_HINT}"


SPEC_NOTE_MARKS = ("[ax:interview-spec", "[ax:spec-cases")


def _latest_spec_note(journals) -> str | None:
    for j in reversed(journals or []):
        notes = str((j or {}).get("notes") or "")
        if notes.lstrip().startswith(SPEC_NOTE_MARKS):
            return notes
    return None


def _ledger_digest(issue_id: int, ledger_root, auto: bool) -> str:
    """해시 노트가 없는 옛 스펙 — 질문 장부의 승인된 spec 질문 본문 해시(없으면 "").

    `ledger_root` 가 없고 `auto`(운영 호출)면 운영 장부를 쓴다. 못 찾으면 "" — 거절 쪽으로 간다.
    """
    import json
    from master import interview_ledger as L
    if ledger_root is None:
        if not auto:
            return ""
        try:
            ledger_root = L.default_root()
        except Exception:                                # noqa: BLE001 — 근거 없음으로 본다
            return ""
    try:
        data = json.loads(L._path(ledger_root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    for q in reversed(data.get("questions") or []):
        if (q.get("issue_id") == issue_id and q.get("stage") == "spec" and q.get("status") == "answered"
                and q.get("content")):
            return SB.digest(SB.parse(SB.put("", q["content"])) or "")
    return ""


def spec_approval(issue_id, body: str, journals, *, ledger_root=None, ledger_auto: bool = False) -> str:
    """`#1337` D2 — 지금 스펙 영역이 승인 당시 스펙과 같은가. 다르거나 근거가 없으면 거절 사유, 같으면 "".

    근거는 마지막 스펙 기록 노트(ax:interview-spec · ax:spec-cases)의 해시 줄이다. 해시 줄이 없는 옛 노트는
    질문 장부의 승인된 spec 질문 본문으로 대조한다.
    """
    cur = SB.digest(SB.parse(body or "") or "")
    note = _latest_spec_note(journals)
    m = SB.DIGEST_RE.search(note or "")
    want = m.group(1) if m else _ledger_digest(int(issue_id), ledger_root, ledger_auto)
    if not want:
        return ("승인 당시 스펙 해시를 찾지 못했다 — 스펙 기록 노트에 해시 줄이 없고 질문 장부에도 승인된 스펙 본문이 "
                "없다. 완료 조건을 승인 질문으로 다시 승인받아 spec_cases_tool 로 기록한다 (#1337)")
    if want != cur:
        return ("스펙 영역이 승인 뒤 바뀌었다 — 승인 당시 해시와 다르다. 바뀐 스펙의 명령은 돌리지 않는다. "
                "완료 조건을 다시 승인받아 spec_cases_tool 로 기록한다 (#1337)")
    return ""


def summary(results: list[dict]) -> str:
    bad = [r for r in results if not r["ok"]]
    head = f"실측 케이스 {len(results) - len(bad)}/{len(results)} 통과"
    if not bad:
        return head
    return head + " — 실패: " + " · ".join(
        f"{r['id']}[{r['level']}] {'시간 초과' if r['rc'] is None else 'rc=' + str(r['rc'])} 기대 「{r['expect']}」"
        for r in bad)
