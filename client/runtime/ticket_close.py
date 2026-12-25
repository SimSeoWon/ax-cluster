"""티켓 작업의 결과 확인 · 버리기 · 머지 — 요청자 기계(`.33`)에서 부른다 (`#1461`).

    py .ax/lib/axmaster/clientside/ticket_close.py show <work_id>
    py .ax/lib/axmaster/clientside/ticket_close.py drop <work_id> --ticket 102 --seen <확인 값> --reason "…" --said <입력 번호>
    py .ax/lib/axmaster/clientside/ticket_close.py merge <work_id> --seen <확인 값> --said <입력 번호>

판정과 순서는 마스터와 같은 코드(`work/prefill_close.py`)가 정한다. 이 파일은 그 코드에 이 기계의 것을 넣어 준다.

    큐        옆 파일 `client_mcp.py` 의 호출자. 프로젝트는 이 체크아웃의 것으로 고정한다
    Redmine   마스터에 부탁한다. 키는 이 기계에 없다
    빌드      배달 설정의 `kind` 대로 이 기계에서 돌린다. 정하지 못하면 멈춘다

합치기와 빌드는 체크아웃 옆의 임시 폴더(`ax-cycle-<work_id>`)에서 한다. 머지한 뒤에는 사용자의 작업 폴더를 분산작업
브랜치의 최신으로 바꾼다. 바꿀 수 없으면 그대로 두고 알린다(옆 파일 `ticket_folder.py`, `#1498`).
"""
from __future__ import annotations

import argparse
import importlib
import importlib.util
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
PACKAGE = "axmaster" if HERE.parents[1].name == "axmaster" else "master"      # 배달본 · 저장소
ERRORS = 20                          # 빌드가 실패했을 때 보일 오류 줄의 수
FIELDS = ("notes", "status_name", "done_ratio", "description")


def _module(name: str):
    """마스터와 함께 쓰는 모듈."""
    if str(HERE.parents[2]) not in sys.path:
        sys.path.insert(0, str(HERE.parents[2]))
    return importlib.import_module(f"{PACKAGE}.{name}")


def _beside(name: str):
    """옆 파일."""
    spec = importlib.util.spec_from_file_location(f"ax_{name}", HERE.with_name(f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _client():
    """옆 파일 `client_mcp.py`."""
    return _beside("client_mcp")


def follow(root: Path, work_id: str, *, home: bool = False) -> None:
    """끝난 명령에 맞춰 작업 폴더를 바꾸고 알린다. 바꾸지 못해도 명령의 결과는 그대로다."""
    print("\n" + _beside("ticket_folder").follow(root, _module("work.coordinator")._git_rc, work_id, home=home))


class MasterRedmine:
    """마스터에 부탁해 읽고 쓰는 Redmine. 실패를 `master/redmine.py` 와 같은 모양으로 돌려준다."""

    def __init__(self, api):
        self._api = api

    def get_issue(self, issue_id: int) -> dict:
        try:
            got = self._api("GET", f"/api/v1/redmine/issue/{int(issue_id)}")
        except (RuntimeError, OSError, ValueError) as e:
            return {"error": str(e)}
        return got if isinstance(got, dict) else {"error": "응답 형식이 아니다"}

    def update_issue(self, issue_id: int, **kw) -> str:
        unknown = set(kw) - set(FIELDS)
        if unknown:
            raise TypeError(f"이 통로로 쓰지 않는 칸이다 — {', '.join(sorted(unknown))}")
        try:
            got = self._api("POST", "/api/v1/redmine/note", {"issue_id": int(issue_id), **kw})
        except (RuntimeError, OSError, ValueError) as e:
            return f"[주의] {e}"
        got = got if isinstance(got, dict) else {}
        said = str(got.get("result") or got.get("reason") or "응답 형식이 아니다")
        return said if got.get("ok") or said.startswith("[주의]") else f"[주의] {said}"


def own_api(api, project: str):
    """`project` 로만 부르는 큐 호출자. 다른 프로젝트의 작업을 읽으면 거기서 멈춘다."""
    def call(method: str, path: str, payload=None):
        got = api(method, path, {**payload, "project": project} if isinstance(payload, dict) else payload)
        work = got.get("work") if isinstance(got, dict) else None
        if isinstance(work, dict) and work.get("project") != project:
            raise RuntimeError(f"다른 프로젝트의 작업이다 — 이 체크아웃 {project} · 작업 {work.get('project') or '없음'}")
        return got
    return call


def told(build_fn, lines):
    """검사가 실패하면 까닭을 화면에 보인 뒤 결과를 그대로 준다. `lines(결과)` 는 보일 줄들."""
    def call(tree):
        got = build_fn(tree)
        if got.get("passed") is not True:
            print("\n".join(["", "### 검사가 실패한 까닭", "", *(f"    {ln}" for ln in lines(got) or ["(남은 출력이 없다)"])]))
        return got
    return call


def _unreal(build, project: str, ue5_cmd: str):
    """언리얼 빌드. 실패하면 전체 출력에서 오류 줄만 골라 보인다."""
    layer, seen = _module("layer3_verify"), []

    def run(cmd, timeout):
        got = layer._run(cmd, timeout)
        seen[:] = f"{got.stdout or ''}\n{got.stderr or ''}".splitlines()
        return got

    def builder(*args, **kw):
        seen.clear()
        return build.run_build_local(*args, runner=run, **kw)

    def lines(got: dict) -> list[str]:
        errors = dict.fromkeys(ln.strip() for ln in seen if re.search(r"\berror\b", ln, re.I))
        return list(errors)[:ERRORS] or tail(got)
    return told(build.local_build_fn(project=project, ue5_cmd=ue5_cmd, builder=builder), lines)


def tail(got: dict) -> list[str]:
    """검사가 남긴 끝부분."""
    return str(got.get("raw_tail") or got.get("failure") or "").splitlines()


def build_fn_of(cfg: dict):
    """배달 설정의 `kind` 에 맞는 합친 검사."""
    build, kind, backends = _module("work.build_local"), str(cfg.get("kind") or ""), cfg.get("backends") or {}
    if kind == "unreal":
        return _unreal(build, str(cfg.get("project") or ""), str(backends.get("ue5_cmd") or ""))
    if kind == "code":
        tests = cfg.get("tests") or {}
        return told(build.local_test_fn(start_dir=str(tests.get("start_dir") or ""), pattern=str(tests.get("pattern") or ""),
                                        python=str(backends.get("python") or "")), tail)
    raise build.BuildSetupError(f"무엇으로 검사할지 모른다 — 배달 설정의 kind 가 「{kind or '없음'}」 이다. 마스터에 다시 배달을 요청한다")


def connect(root: Path, api=None) -> tuple[dict, object]:
    """이 체크아웃의 배달 설정과, 자기 프로젝트로만 부르는 큐 호출자."""
    client = _client()
    cfg = client.load_config(root)
    project = str(cfg.get("project") or "").strip()
    if not project:
        raise client.ClientError("[미구성] 배달 설정에 project 가 없다")
    return cfg, own_api(api or client.queue_api(root), project)


def safely(run) -> int:
    """명령을 돌린다. 멈춘 까닭은 파이썬 오류 대신 한 줄로 보인다."""
    try:
        return run()
    except subprocess.TimeoutExpired as e:
        said = e.cmd if isinstance(e.cmd, str) else " ".join(map(str, e.cmd))
        print(f"멈췄다 — 명령이 {e.timeout:.0f}초 안에 끝나지 않았다: {said[-200:]} · 같은 명령을 다시 부르면 이어서 한다")
        return 1
    except (RuntimeError, OSError) as e:
        print(f"멈췄다 — {e}")
        return 1


def main(argv=None, *, api=None) -> int:
    ap = argparse.ArgumentParser(prog="ticket_close.py", description="티켓 작업의 결과 확인 · 버리기 · 머지", add_help=False)
    ap.add_argument("--root", default=".", help="이 프로젝트의 체크아웃. 비우면 지금 폴더")
    ns, rest = ap.parse_known_args(argv)
    root = Path(ns.root).resolve()
    _module("utf8").enforce()
    close = _module("work.prefill_close")
    if any(a == "--repo" or a.startswith("--repo=") for a in rest):
        print("멈췄다 — 체크아웃은 --root 로 준다")
        return 2

    def run() -> int:
        cfg, call = connect(root, api)
        build_fn = build_fn_of(cfg) if rest[:1] in (["show"], ["merge"]) else None
        rc = close.main([*rest, "--repo", str(root)], api=call, rm=MasterRedmine(call), build_fn=build_fn)
        if rc == 0 and rest[:1] == ["merge"]:
            follow(root, rest[1])
        return rc
    return safely(run)


if __name__ == "__main__":
    raise SystemExit(main())
