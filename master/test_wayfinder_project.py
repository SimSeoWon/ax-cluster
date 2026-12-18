"""`#1095` — 웨이파인더 Root 일감 → 등록 프로젝트 해석(`wayfinder_project`)과 Redmine 식별자 조회.

지키는 계약: Root 의 Redmine 프로젝트(숫자 id → 식별자)를 `redmine.project` 로 가진 등록 프로젝트 하나로 해석한다 ·
거절(비마운트·requester≠master·작업 저장소 없음·검수 검사 없음·식별자 못 읽음·일치 0/2개) · 실제 Redmine 은 부르지 않는다.

`.venv/bin/python master/test_wayfinder_project.py`
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import redmine                                         # noqa: E402
from master import wayfinder_project as WP                         # noqa: E402
from master.projects.config import ProjectConfig                   # noqa: E402

PASS = FAIL = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  [완료] {name}")
    else:
        FAIL += 1
        print(f"  [실패] {name} — {detail}")


class Registry:
    def __init__(self, configs: dict, active: str):
        self.configs, self.active = configs, active
        self.names = list(configs)

    def config_of(self, name):
        value = self.configs[name]
        if isinstance(value, Exception):
            raise value
        return value


def _cfg(tmp: Path, name: str, body: str) -> ProjectConfig:
    p = tmp / f"{name}.yaml"
    p.write_text(f"version: 1\nname: {name}\n" + body, encoding="utf-8")
    return ProjectConfig.load(p)


def refused(fn) -> str:
    try:
        fn()
    except WP.RootProjectRefused as error:
        return str(error)
    return ""


def test_resolve(tmp: Path) -> None:
    repo = tmp / "work"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    good = (f"redmine:\n  project: other\nrequester: master\nmaster_workspace:\n  checkout: {repo}\n"
            "wayfinder:\n  checks:\n  - name: unit\n    args: ['{python}', '-m', 'unittest']\n")
    configs = {
        "AXCluster": _cfg(tmp, "AXCluster", "redmine:\n  project: ax-cluster\nrequester: master\n"),
        "Other": _cfg(tmp, "Other", good),
        "Game": _cfg(tmp, "Game", "redmine:\n  project: game\n"),
        "Broken": ValueError("깨진 설정"),
    }
    ids = {3: "ax-cluster", 77: "other", 88: "game", 99: "nobody"}
    reg = Registry(configs, "Other")
    got = WP.resolve({"id": 10, "project_id": 77}, registry=reg, identifier_of=ids.get)
    check("Root 프로젝트 77 → Other · 작업 저장소·검수 검사 해석",
          got.name == "Other" and got.redmine == "other" and got.checkout == repo
          and got.checks == ({"name": "unit", "args": ["{python}", "-m", "unittest"]},), str(got))
    check("깨진 설정 하나는 건너뛴다(해석은 계속)", got.name == "Other")

    why = refused(lambda: WP.resolve({"id": 10, "project_id": None}, registry=reg, identifier_of=ids.get))
    check("project_id 없음 → 거절", "모른다" in why, why)
    why = refused(lambda: WP.resolve({"id": 10, "project_id": 5}, registry=reg, identifier_of=ids.get))
    check("식별자 못 읽음 → 거절", "식별자" in why, why)
    why = refused(lambda: WP.resolve({"id": 10, "project_id": 99}, registry=reg, identifier_of=ids.get))
    check("일치하는 등록 프로젝트 없음 → 거절", "하나가 아니다" in why and "없음" in why, why)
    twin = dict(configs, Twin=_cfg(tmp, "Twin", good))
    why = refused(lambda: WP.resolve({"id": 10, "project_id": 77}, registry=Registry(twin, "Other"),
                                     identifier_of=ids.get))
    check("같은 식별자 둘 → 거절(추정 없음)", "Other, Twin" in why, why)
    why = refused(lambda: WP.resolve({"id": 10, "project_id": 77}, registry=Registry(configs, "AXCluster"),
                                     identifier_of=ids.get))
    check("비마운트 → 거절(단일 마운트)", "마운트되어 있지 않다" in why and "AXCluster" in why, why)
    got = WP.resolve({"id": 10, "project_id": 77}, registry=Registry(configs, "AXCluster"),
                     identifier_of=ids.get, require_mount=False)
    check("require_mount=False 면 마운트를 보지 않는다", got.name == "Other", str(got))
    why = refused(lambda: WP.resolve({"id": 10, "project_id": 88}, registry=Registry(configs, "Game"),
                                     identifier_of=ids.get))
    check("requester≠master(게임) → #1007 사유로 거절", "검수 주체가 마스터가 아니다" in why and "#1007" in why, why)
    why = refused(lambda: WP.resolve({"id": 10, "project_id": 3}, registry=Registry(configs, "AXCluster"),
                                     identifier_of=ids.get))
    check("master_workspace.checkout 없음 → 거절", "master_workspace.checkout" in why, why)
    plain = tmp / "plain"
    plain.mkdir()
    nogit = dict(configs, Other=_cfg(tmp, "Other2", good.replace(str(repo), str(plain))))
    why = refused(lambda: WP.resolve({"id": 10, "project_id": 77}, registry=Registry(nogit, "Other"),
                                     identifier_of=ids.get))
    check("작업 저장소가 git 저장소가 아님 → 거절", "git 저장소가 아니다" in why, why)
    nochk = dict(configs, Other=_cfg(tmp, "Other3", good.split("wayfinder:")[0]))
    why = refused(lambda: WP.resolve({"id": 10, "project_id": 77}, registry=Registry(nochk, "Other"),
                                     identifier_of=ids.get))
    check("wayfinder.checks 없음 → 거절", "wayfinder.checks" in why, why)

    class Rm:
        def get_issue(self, iid):
            return {"id": iid, "project_id": 77} if iid == 10 else {"error": "없음 (404)"}
    got = WP.for_root(10, rm=Rm(), registry=reg, identifier_of=ids.get)
    check("for_root — 일감을 읽어 해석", got.name == "Other", str(got))
    why = refused(lambda: WP.for_root(11, rm=Rm(), registry=reg, identifier_of=ids.get))
    check("for_root — 읽기 실패 → 거절", "읽지 못했다" in why, why)


def test_project_identifier() -> None:
    calls = []

    def sender(method, url, payload):
        calls.append((method, url))
        if url.endswith("/projects/3.json"):
            return {"project": {"id": 3, "identifier": "ax-cluster"}}
        if url.endswith("/projects/4.json"):
            return {"project": {"id": 5, "identifier": "wrong"}}
        raise OSError("404")
    check("숫자 id → 식별자", redmine.project_identifier(3, url="http://r", sender=sender) == "ax-cluster", str(calls))
    check("응답 id 불일치 → 빈 값", redmine.project_identifier(4, url="http://r", sender=sender) == "")
    check("조회 실패 → 빈 값", redmine.project_identifier(6, url="http://r", sender=sender) == "")
    before = len(calls)
    check("숫자가 아닌 값·bool·0 → 빈 값(조회 안 함)",
          all(redmine.project_identifier(v, url="http://r", sender=sender) == "" for v in ("3", True, 0, None))
          and len(calls) == before)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="ax-wf-project-") as d:
        test_resolve(Path(d))
    test_project_identifier()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_wayfinder_project: {PASS}/{total} 통과")
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
