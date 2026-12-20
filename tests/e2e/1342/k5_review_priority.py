"""#1342 K5 [E2E] — 실리뷰어 생성 → 저장 → 색인 → 8101·MCP·웹 조회, 재기동 뒤 운영 조회.

표본(사용자 승인 D2 ②, 2026-12-20):
    R1102  커밋 83cc751 (#1337 회차 1, 운영 큐 항목과 같은 files·meta)
    R1106  #1337 종합 범위 63760a1..f71b98d (운영 큐 항목 meta 그대로 — track·collected 포함)

생성은 이 저장소 코드의 운영 진입점(`review_runner.run_once` — 로컬 초고 + 상용 퇴고, 대체 리뷰어 정책
그대로)을 **임시 프로젝트 루트**에서 돌린다. 운영 큐·운영 트윈·기존 R번호에는 쓰지 않는다:
    - 트윈 입력(config·issue_track·class_graph·context·ontology·analysis)은 복사, `repo` 는 미러 심볼릭 링크(읽기)
    - 범위 노트는 대역 noter(실 Redmine 노트 없음) · 인증 보류 파일은 임시 경로(`AX_REVIEW_AUTH_HOLD`)
    - 일감 문맥은 운영과 같은 `issue_context.collect`(Redmine 읽기만)
생성물은 `~/.cache/ax-e2e/1342/<리뷰어>/<표본>/` 에 둔다 — 마감·마무리 관문이 다시 돌아도 상용 호출을
되풀이하지 않는다. 다시 만들려면 `K5_REGEN=1`(전부) 또는 `K5_REGEN=<리뷰어>`.

리뷰어(사용자 결정 2026-12-20 — 옛 리뷰와 같은 리뷰어끼리 비교): 기준은 `codex` 다. 옛 R1102·R1106 이 Antigravity
쿼터 소진 뒤 Codex 대체로 쓰였으므로, 운영 대체 정책 그대로 Antigravity 를 이번 회차 막힌 것(`blocked={"agy"}`)으로
넘겨 Codex 로 가게 한다. `agy` 는 참고 측정(첫 실측)이다.

검사는 매번 새 임시 루트에 생성물과 옛 형식 리뷰 원문을 넣고 이 저장소 코드로 확인한다. 운영 조회(실
8101 MCP · 실 8103 웹)는 운영 체크아웃에 T5 커밋이 들어간 뒤(= 마감 ff 뒤)에만 필수다 — 그 전은 운영
서비스가 옛 코드라 건너뛰고 그 사실을 한 줄로 남긴다.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))

LIVE_ROOT = Path("/home/sim/ax-cluster")
TWIN = LIVE_ROOT / "AXCluster"
CACHE = Path.home() / ".cache" / "ax-e2e" / "1342"
CLIENT_ROOT = Path.home() / ".local" / "share" / "ax-client"
T5_COMMIT = "623aa98"
COPY = ("config.yaml", "issue_track.json", "class_graph.db", "context", "ontology", "analysis")
SAMPLES = {
    "R1102": {"id": "commit:83cc751463c966ea820e4bac659d581138e046ef",
              "old": "reviews/SimSeoWon/2026-12-20_0301_83cc7514.md"},
    "R1106": {"id": "range:63760a1c30b2e9aa5565e10a5e55231de909ad83..f71b98d43101a219ce555853a3207a6a631efd40",
              "old": "reviews/_range/2026-12-20_1014_issue1337_63760a1c-f71b98d4.md"},
}
# 옛 형식(5열) 호환 확인용 — 색인은 커밋·범위당 번호 하나라 표본과 다른 커밋·범위의 옛 리뷰를 쓴다
OLD_FORMAT = ("reviews/SimSeoWon/2026-12-20_0246_f20ad9e0.md",
              "reviews/_range/2026-12-20_1208_issue1339_a3ef4c2a-622d784c.md")
VARIANTS = {"codex": {"agy"}, "agy": set()}    # 리뷰어 → 이번 회차 막힌 것으로 넘길 리뷰어(운영 대체 정책)
PRIMARY = "codex"
FAILS: list = []


def log(msg: str) -> None:
    print(f"[k5] {msg}", flush=True)


def check(name: str, ok: bool, detail: str = "") -> None:
    log(("통과 " if ok else "[실패] ") + name + ("" if ok else f" — {detail[:400]}"))
    if not ok:
        FAILS.append(name)


def make_root(tmp: Path) -> Path:
    """임시 프로젝트 루트(projects.yaml + AXCluster 트윈 입력 사본). 반환은 트윈 루트."""
    proots = tmp / "projects"
    twin = proots / "AXCluster"
    twin.mkdir(parents=True)
    for name in COPY:
        src = TWIN / name
        if src.is_dir():
            shutil.copytree(src, twin / name)
        elif src.is_file():
            shutil.copy2(src, twin / name)
    (twin / "repo").symlink_to(TWIN / "repo")
    (proots / "projects.yaml").write_text("version: 1\nactive: AXCluster\nprojects:\n- AXCluster\n",
                                          encoding="utf-8")
    os.environ["AX_PROJECTS_ROOT"] = str(proots)
    os.environ["AX_REVIEW_AUTH_HOLD"] = str(tmp / "auth_hold.json")
    return twin


def live_item(item_id: str) -> dict:
    q = json.loads((TWIN / "review_queue" / "queue.json").read_text(encoding="utf-8"))
    items = q.get("items", q) if isinstance(q, dict) else q
    for it in (items.values() if isinstance(items, dict) else items):
        if it.get("id") == item_id:
            return it
    raise SystemExit(f"[k5] 운영 큐에 표본 항목이 없다: {item_id}")


def generate(name: str, spec: dict, variant: str) -> None:
    from master.context_search.paths import resolve
    from master.context_synth import issue_context
    from master.context_synth import review_queue as rq
    from master.context_synth import review_runner as RR
    src = live_item(spec["id"])
    with tempfile.TemporaryDirectory(prefix="ax-e2e-1342-gen-") as td:
        twin = make_root(Path(td))
        rq.enqueue(twin, kind=src["kind"], key=src["key"], files=src.get("files") or [],
                   requester="e2e-1342", meta=dict(src.get("meta") or {}), logf=log)
        paths = resolve("AXCluster")
        notes: list = []
        t0 = time.monotonic()
        res = RR.run_once(paths, logf=log, context_collect=issue_context.collect,
                          range_noter=lambda issue, notes_=None, **kw: notes.append(issue) or "대역",
                          blocked=set(VARIANTS[variant]))
        elapsed = round(time.monotonic() - t0, 1)
        state = getattr(res, "state", "") if res else "none"
        log(f"{name} 생성 state={state} {elapsed}초 written={getattr(res, 'written', '')}")
        if not res or state != "done" or not res.written:
            raise SystemExit(f"[k5] {name} 생성 실패: {getattr(res, 'why', '') if res else '항목 없음'}")
        out = CACHE / variant / name
        if out.exists():
            shutil.rmtree(out)
        out.mkdir(parents=True)
        written = Path(res.written)
        rel = written.relative_to(twin)
        shutil.copy2(written, out / "review.md")
        (out / "meta.json").write_text(json.dumps(
            {"sample": name, "variant": variant, "item": spec["id"], "rel": str(rel), "elapsed_s": elapsed,
             "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
             "code_rev": subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"],
                                        capture_output=True, text=True).stdout.strip(),
             "range_notes_stubbed": notes}, ensure_ascii=False, indent=1), encoding="utf-8")


def verify(variant: str) -> None:
    from master.context_search.paths import resolve
    from master.context_synth import fix_index as FX
    from master.context_synth.review_priority import PRIORITIES
    from master.webui import fixes_page
    from client.runtime import client_mcp as M
    from master.test_tagging import _live_queue
    with tempfile.TemporaryDirectory(prefix="ax-e2e-1342-chk-") as td:
        tmp = Path(td)
        twin = make_root(tmp)
        new_serials: dict = {}
        for name, spec in SAMPLES.items():
            meta = json.loads((CACHE / variant / name / "meta.json").read_text(encoding="utf-8"))
            dst = twin / meta["rel"]
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(CACHE / variant / name / "review.md", dst)
        for rel in OLD_FORMAT:                         # 옛 형식 원문은 운영과 같은 자리(작성자·_range)
            (twin / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(TWIN / rel, twin / rel)
        got = FX.list_docs(twin)
        docs = {d["serial"]: d for d in got["docs"]}
        files = {s: str(v.get("file", "")) for s, v in (FX.load(twin).get("docs") or {}).items()}
        root = resolve("AXCluster").root
        for name, spec in SAMPLES.items():
            meta = json.loads((CACHE / variant / name / "meta.json").read_text(encoding="utf-8"))
            serial = next((s for s in docs if files.get(s) == meta["rel"]), "")
            check(f"[{variant}] {name} 새 리뷰가 색인에 번호를 받았다", bool(serial), str(list(docs)))
            if not serial:
                continue
            new_serials[name] = serial
            det = FX.get_doc(root, serial)
            items = det.get("items_detail") or []
            pr = [it.get("priority") for it in items]
            check(f"{name}({serial}) 지적 {len(items)}건 — 하나 이상", len(items) > 0)
            check(f"{name} 모든 지적이 평가됨(미평가 0)", items and "미평가" not in pr, str(pr))
            errs = [it["id"] for it in items if (it.get("assessment") or {}).get("error")]
            check(f"{name} 평가 오류 행은 지워지지 않고 검증 대기", all(
                it.get("priority") == "검증 대기" for it in items if it["id"] in errs), str(errs))
            log(f"{name} 우선순위 분포 " + json.dumps({p: pr.count(p) for p in PRIORITIES if pr.count(p)},
                                                   ensure_ascii=False) + f" · 평가 오류 {len(errs)}건")
        old_rel = set(OLD_FORMAT)
        olds = [d for s, d in docs.items() if files.get(s) in old_rel]
        check("옛 형식 리뷰 두 건이 미평가로 함께 읽힌다", len(olds) == 2 and all(
            set((d.get("priority") or {})) == {"미평가"} for d in olds), str([d.get("priority") for d in olds]))

        c, _m, req_t, _w = _live_queue(tmp)
        H = {"Authorization": f"Bearer {req_t}"}

        def bridge(method, path, body=None):
            r = c.request(method, path, json=body, headers=H)
            return r.json()

        for name, serial in new_serials.items():
            det = FX.get_doc(root, serial)
            top = next((it["priority"] for it in det["items_detail"]), "")
            j = c.get("/fixes", params={"project": "AXCluster", "priority": top}, headers=H).json()
            check(f"8101 /fixes priority={top} 에 {serial}", j.get("ok") and serial in
                  [d["serial"] for d in j.get("docs", [])], str(j)[:300])
            j = c.get(f"/fixes/{serial}", params={"project": "AXCluster"}, headers=H).json()
            ok = j.get("ok") and all(it.get("priority") and "assessment" in it for it in j.get("items_detail", []))
            check(f"8101 /fixes/{serial} 항목마다 우선순위·평가", bool(ok), str(j)[:300])
            out = M.dispatch_tool("list_fixes", {"priority": top}, api=bridge)
            check(f"MCP list_fixes priority={top} 에 {serial}", serial in json.dumps(out, ensure_ascii=False),
                  str(out)[:300])
            st, page = fixes_page.render("AXCluster", priority=top, view="all")
            check(f"웹 /reviews priority={top} 에 {serial}", st == 200 and f"/reviews/{serial}?" in page)
            st, dpage = fixes_page.render_detail(serial, "AXCluster")
            check(f"웹 상세 {serial} 우선순위·평가 근거·수정 위험 칸", st == 200 and "<th>평가 근거</th>" in dpage
                  and "<th>수정 위험</th>" in dpage and "미평가 — 평가 열 없는 옛 리뷰" not in dpage)
        j = c.get("/fixes", params={"project": "AXCluster", "priority": "미평가"}, headers=H).json()
        check("8101 priority=미평가 → 옛 리뷰만", j.get("ok") and sorted(d["serial"] for d in j["docs"]) ==
              sorted(d["serial"] for d in olds), str(j)[:300])


def live_checks() -> None:
    from client.runtime import client_mcp as M
    head_has = subprocess.run(["git", "-C", str(LIVE_ROOT), "merge-base", "--is-ancestor", T5_COMMIT, "HEAD"],
                              capture_output=True).returncode == 0
    if not head_has:
        log(f"운영 조회 건너뜀 — 운영 체크아웃에 {T5_COMMIT}(T5) 없음: 마감·재기동 전, 운영 서비스는 옛 코드")
        return
    out = M.dispatch_tool("list_fixes", {"priority": "미평가", "open_only": True}, root=CLIENT_ROOT)
    text = json.dumps(out, ensure_ascii=False)
    check("운영 MCP list_fixes priority=미평가 · 우선순위 집계 키", "priority_by_state" in text and '"ok": true' in
          text.replace(" ", "").replace('"ok":true', '"ok": true'), text[:300])
    url = "http://192.168.0.57:8103/reviews?" + urllib.parse.urlencode({"project": "AXCluster",
                                                                        "priority": "미평가"})
    with urllib.request.urlopen(url, timeout=20) as r:
        body = r.read().decode("utf-8")
        check("운영 8103 /reviews priority=미평가 — 우선순위 칸·필터 줄", r.status == 200
              and "미결 우선순위</th>" in body and "<b>미평가</b>" in body, body[-500:])


def main() -> int:
    regen = os.environ.get("K5_REGEN", "")
    for variant in VARIANTS:
        for name, spec in SAMPLES.items():
            if regen in ("1", variant) or not (CACHE / variant / name / "meta.json").is_file():
                log(f"[{variant}] {name} 생성 — 실리뷰어 호출")
                generate(name, spec, variant)
            else:
                meta = json.loads((CACHE / variant / name / "meta.json").read_text(encoding="utf-8"))
                log(f"[{variant}] {name} 기존 생성물 사용 — {meta['generated_at']} · 코드 {meta['code_rev'][:8]}")
        verify(variant)
    live_checks()
    if FAILS:
        log(f"실패 {len(FAILS)}건")
        return 1
    print("REVIEW_PRIORITY_E2E_OK", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
