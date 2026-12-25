"""티켓 작업의 커밋 올리기 · 되돌리기 · 메인 브랜치 적용 · 브랜치 정리 — 요청자 기계(`.33`)에서 부른다 (`#1467`·`#1498`).

    py .ax/lib/axmaster/clientside/ticket_apply.py push show <work_id> [--commit <커밋>]
    py .ax/lib/axmaster/clientside/ticket_apply.py push apply <work_id> --seen <확인 값> --said <입력 번호> [--tested <입력 번호>]
    py .ax/lib/axmaster/clientside/ticket_apply.py revert show <work_id> --to <사이클>
    py .ax/lib/axmaster/clientside/ticket_apply.py revert apply <work_id> --to <사이클> --seen <확인 값> --reason "…" --said <입력 번호>
    py .ax/lib/axmaster/clientside/ticket_apply.py main show <work_id>
    py .ax/lib/axmaster/clientside/ticket_apply.py main apply <work_id> --seen <확인 값> --said <입력 번호> [--tested <입력 번호>]
    py .ax/lib/axmaster/clientside/ticket_apply.py clean show <work_id>
    py .ax/lib/axmaster/clientside/ticket_apply.py clean apply <work_id> --seen <확인 값> --said <입력 번호>

판정과 순서는 마스터와 같은 코드(`work/requester_commit.py` · `work/cycle_revert.py` · `work/main_apply.py` · `work/branch_clean.py`)가 정한다.
큐 · Redmine · 빌드를 잇는 부품은 옆 파일 `ticket_close.py` 의 것이다. 메인 브랜치 적용에서 마스터와 다른 것은 셋이다.

    검사      전수 검사 대신 합친 상태를 한 번 빌드한다. 통과하면 임시 폴더를 남겨 사용자가 열어 본다
    시험      Root 티켓에 실물 시험이 적혀 있으면 사용자가 결과를 말한 입력 번호(`--tested`)가 있어야 적용한다
    마감      push 까지 여기서 하고, 기록은 마스터에 부탁한다. 마스터는 원격 저장소를 보고 확인한다

메인 브랜치에 적용하면 그 작업의 원격 브랜치와 이 PC 의 브랜치 · 추적 참조까지 지운다. 남은 것이 있으면 까닭을 알리고, 같은
명령을 다시 부르면 이어서 지운다. `clean` 은 그 정리만 따로 부르는 명령이다.

올리거나 되돌린 뒤에는 사용자의 작업 폴더를 분산작업 브랜치의 최신으로, 적용한 뒤에는 메인 브랜치의 최신으로 바꾼다. 바꿀 수
없으면 그대로 두고 알린다(옆 파일 `ticket_folder.py`).
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import re
from pathlib import Path

HERE = Path(__file__).resolve()
PLACE = "이 저장소"                   # 정리할 때 커밋을 남기는 곳
STEPS = {"push": "requester_commit", "revert": "cycle_revert", "main": "main_apply", "clean": "branch_clean"}
CASE = re.compile(r"^\s*[-*]\s*(K\d+\s*\[[^\]]+\].*\S)\s*$", re.M)     # 티켓에 적힌 완료 조건 한 줄


def _beside(name: str):
    """옆 파일."""
    spec = importlib.util.spec_from_file_location(f"ax_{name}", HERE.with_name(f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


CLOSE = _beside("ticket_close")


class Here:
    """요청자 기계에서 메인 브랜치에 적용할 때의 검사와 마감. 마스터의 `main_apply.Master` 자리에 넣는다."""

    keeps, name = True, PLACE

    def __init__(self, root: Path, call, project: str, build_fn, tested: str = ""):
        self.root, self.call, self.project, self.build_fn = root, call, project, build_fn
        self.tested = tested
        self.close, self.review = CLOSE._module("work.prefill_close"), CLOSE._module("work.review")

    def _tree(self, work_id: str) -> Path:
        return self.review.review_tree_path(self.root, work_id)

    def _mark(self, work_id: str) -> Path:
        """빌드를 통과한 확인 값을 적는 파일. 임시 폴더가 없어져도 남게 git 폴더에 둔다."""
        return self.root / self.close._git(self.root, "rev-parse", "--git-common-dir").strip() / f"ax-apply-{work_id}"

    def cases(self, issue: int, got: dict, merged: bool) -> tuple:
        """Root 티켓에 적힌 실물 시험과 그 해시. 없어도 된다."""
        found = tuple(CASE.findall(got.get("description") or ""))
        return found, hashlib.sha256("\n".join(found).encode()).hexdigest()

    def ready(self, p) -> None:
        """임시 폴더를 다시 만들 수 있나. 열려 있으면 이름을 바꿀 수 없다."""
        tree = self._tree(p.work_id)
        if not tree.exists():
            return
        moved = tree.with_name(tree.name + "-check")
        try:
            tree.rename(moved)
            moved.rename(tree)
        except OSError as e:
            raise self.close.CloseError(f"임시 폴더를 다른 프로그램이 쓰고 있다 — {tree} · 에디터를 닫고 같은 명령을 다시 부른다") from e

    def check(self, p, tree) -> list[dict]:
        """합친 상태의 빌드 한 번."""
        self._mark(p.work_id).unlink(missing_ok=True)
        passed, note = self.review.build_verdict(self.build_fn(Path(tree)))
        return [{"id": "합친 빌드", "level": "통합", "ok": passed is True, "tail": [note]}]

    def passed(self, p, results: list[dict]) -> None:
        self._mark(p.work_id).write_text(p.seen, encoding="utf-8")

    def more(self, p, tree, ok: bool) -> list[str]:
        """임시 폴더의 자리와 사용자가 직접 할 시험."""
        if not ok:
            return ["", f"빌드한 폴더를 남겼다: `{tree}`"]
        out = ["", "### 직접 확인", "", f"빌드한 폴더를 남겼다. 에디터로 열어 본다: `{tree}`", "적용하기 전에 에디터를 닫는다."]
        return out + (["", "Root 티켓의 실물 시험. 결과도 묻는다:", "", *(f"- {c}" for c in p.cases)] if p.cases else [])

    def result(self, p) -> str:
        """사용자가 말한 시험 결과의 원문. 승인보다 먼저 한 말이어도 된다."""
        if not self.tested:
            return ""
        said = self.close.heard(self.call, self.project, p.parent, self.tested, p.shown, "test", earlier=True)
        return " ".join(said.split())

    def allow(self, p) -> None:
        mark = self._mark(p.work_id)
        if not mark.exists() or mark.read_text(encoding="utf-8").strip() != p.seen:
            raise self.close.CloseError("이 확인 값으로 통과한 빌드 기록이 없다 — show 부터 다시 한다")
        if p.cases and not self.tested:
            raise self.close.CloseError("Root 티켓에 실물 시험이 적혀 있다 — 사용자에게 결과를 묻고 그 답의 입력 번호를 --tested 에 적는다")
        self.result(p)
        self.ready(p)

    def settle(self, p, opinion: str) -> bool:
        """마스터에 마감을 부탁하고 임시 폴더를 지운다. 이미 적혀 있었으면 참."""
        tested = self.result(p)
        said = opinion + (f" · 실물 시험: {tested}" if tested else "")
        try:
            got = self._finish(p, said)
        except (RuntimeError, OSError, ValueError) as e:
            raise self.close.CloseError(f"메인 브랜치에는 올라갔지만 마감을 적지 못했다 — {e}") from e
        if not got.get("ok"):
            raise self.close.CloseError(f"메인 브랜치에는 올라갔지만 마감을 적지 못했다 — {got.get('why') or got}")
        self._mark(p.work_id).unlink(missing_ok=True)
        self.close._clean(self.root, str(self._tree(p.work_id)))
        self.left = self._tree(p.work_id) if self._tree(p.work_id).exists() else None
        return bool(got.get("already"))

    def tidy(self, p) -> str:
        """원격 정리가 끝났으니 워커 정리를 부탁한다. 이 PC 의 브랜치는 작업 폴더를 바꾼 뒤에 지운다(`main`)."""
        try:
            self._finish(p, "정리")
        except (RuntimeError, OSError, ValueError):
            pass                                        # 마감할 때 이미 적었다. 10분 타이머가 이어서 한다
        return "워커 PC 는 마스터가 이어서 정리하고 Root 티켓에 적는다"

    def _finish(self, p, said: str) -> dict:
        return self.call("POST", f"/api/v1/works/{p.work_id}/ticket/finish",
                         {"project": self.project, "commit": p.merge, "opinion": said}) or {}

    def after(self, parent: int) -> str:
        """적용한 뒤 알릴 것."""
        return f"임시 폴더를 지우지 못했다. 닫고 지운다: {self.left}" if getattr(self, "left", None) else ""


def main(argv=None, *, api=None) -> int:
    ap = argparse.ArgumentParser(prog="ticket_apply.py", description="티켓 작업의 되돌리기 · 메인 브랜치 적용 · 브랜치 정리",
                                 add_help=False, allow_abbrev=False)
    ap.add_argument("what", choices=tuple(STEPS))
    ap.add_argument("--root", default=".", help="이 프로젝트의 체크아웃. 비우면 지금 폴더")
    ap.add_argument("--tested", default="", help="실물 시험이나 확인한 결과를 말한 입력 번호. --said 와 같아도 된다")
    ns, rest = ap.parse_known_args(argv)
    root = Path(ns.root).resolve()
    CLOSE._module("utf8").enforce()
    if any(a.partition("=")[0] in ("--repo", "--project") for a in rest):
        print("멈췄다 — 체크아웃은 --root 로 준다. 프로젝트는 그 체크아웃의 것이다")
        return 2

    def run() -> int:
        cfg, call = CLOSE.connect(root, api)
        kw = {"api": call, "rm": CLOSE.MasterRedmine(call)}
        if ns.what == "main":
            build_fn = CLOSE.build_fn_of(cfg) if rest[:1] == ["show"] else None
            kw["place"] = Here(root, call, str(cfg["project"]).strip(), build_fn, ns.tested)
        elif ns.what == "push":
            kw["build_fn"] = lambda tree: CLOSE.build_fn_of(cfg)(tree)          # 소스가 있을 때만 부른다
            rest.extend(["--tested", ns.tested] if ns.tested else [])
        elif ns.what == "clean":
            kw["place"] = PLACE
        rc = CLOSE._module(f"work.{STEPS[ns.what]}").main([*rest, "--repo", str(root)], **kw)
        if rc == 0 and rest[:1] == ["apply"]:
            if ns.what != "clean":
                CLOSE.follow(root, rest[1], home=ns.what == "main")
            if ns.what in ("main", "clean"):
                print(CLOSE._module("work.branch_clean").local(root, rest[1]))
        return rc
    return CLOSE.safely(run)


if __name__ == "__main__":
    raise SystemExit(main())
