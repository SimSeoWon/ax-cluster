"""검증 게이트 화면 (`/gate-flow`, `#1087`).

검증하는 것:

    ① 자립형이다 — 외부 자원 0 · 인라인 SVG · 단계 팝업 스크립트 하나
    ② 흐름이 코드대로다 — 레인 4 · 단계 10 · 고리 2(실패 갈래→본문 작성 · 전진 판단→골조 게이트) ·
       kind 갈림(라운드 끝 → unreal · code) · 단계마다 상세 하나
    ③ 🔴 사실을 지어내지 않는다 — 시도 상한·층2 체인·정적 차단 규칙·kind·골조 게이트 방식이 코드 상수에서 온다
    ④ 사람 게이트 둘(⑦ 전진·마감) · 실패 갈래 셋 · 「조각별 빌드·RunTests 미배선」 한 줄 · 이웃 흐름 링크
    ⑤ 🔴 토큰·절대경로·IP 가 없다 (이 포트는 무인증 공개다 — `layer2_verify` 의 원격 호스트 포함)
    ⑥ 좌측 목록·허브 플로우차트 표·앱 라우트가 이 화면을 가리킨다
    ⑦ 크기 규칙(#1083)과 라벨 겹침 0(#1086)이 이 흐름도에도 선다

`.venv/bin/python master/test_gate_flow_page.py`
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from master import layer2_verify as L2                            # noqa: E402
from master import test_flow_labels as FL                         # noqa: E402
from master.webui import app as APP                               # noqa: E402
from master.webui import flow_guide as FG                         # noqa: E402
from master.webui import flow_svg as FS                           # noqa: E402
from master.webui import gate_flow_page as GP                     # noqa: E402
from master.webui import nav as NAV                               # noqa: E402
from master.webui import onboarding_hub as HUB                    # noqa: E402
from master.work import followup as FU                            # noqa: E402
from master.work import pystatic as PY                            # noqa: E402
from master.work import revise as RV                              # noqa: E402
from master.work import skeleton_gate as SG                       # noqa: E402

PASS = FAIL = 0
ROUTE = "/gate-flow"


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def test_자립형():
    h = GP.render()
    check("① 한 화면이 한 파일이다", h.startswith("<!doctype html") and h.endswith("</html>"))
    check("① 인라인 스크립트 하나, 외부 src 없음", h.count("<script>") == 1 and not
          re.search(r"<script\b[^>]*\bsrc\s*=", h, re.IGNORECASE))
    check("① 외부 스타일·이미지·iframe 없음", not re.search(r'rel="stylesheet"|<img|<iframe', h))
    check("① 외부 URL 없음", "://" not in h)
    check("① SVG 가 인라인 하나다", h.count("<svg") == 1)


def test_흐름이_코드대로다():
    g = FG.load("gate-flow")
    check("② 레인 4", [l.key for l in g.lanes] == ["requester", "worker", "master", "person"],
          str([l.key for l in g.lanes]))
    order = [s.key for s in g.stages]
    check("② 단계 10", order == ["skeleton", "write", "layer1", "layer2", "commit", "triage",
                                 "unreal", "code", "advance", "finalize"], str(order))
    back = sorted((e.source, e.target) for e in g.edges if order.index(e.target) < order.index(e.source))
    check("② 고리 둘 — 재시도 · 개선요청", back == [("advance", "skeleton"), ("triage", "write")], str(back))
    split = sorted(e.target for e in g.edges if e.source == "commit")
    check("② 라운드 끝에 kind 갈림", split == ["code", "unreal"], str(split))
    to_triage = sorted(e.source for e in g.edges if e.target == "triage")
    check("② 층1·층2 가 막으면 실패 갈래로", to_triage == ["layer1", "layer2"], str(to_triage))
    h = GP.render()
    targets = re.findall(r'href="#(gate-flow-stage-[a-z0-9-]+)"', h)
    details = re.findall(r'class="flow-detail" id="([^"]+)"', h)
    check("② 단계마다 상세 하나", len(set(targets)) == 10 and sorted(set(targets)) == sorted(details),
          f"{len(set(targets))} / {len(details)}")
    check("② 팝업 대화상자 하나", h.count('<dialog class="flow-dialog"') == 1)


def test_사실은_코드에서_온다():
    h = GP.render()
    check("③ 시도 상한", f"최대 {RV.MAX_ATTEMPTS}회" in h, str(RV.MAX_ATTEMPTS))
    labels = {"agy": "Antigravity", "claude": "Claude", "codex": "Codex"}
    chain = " → ".join(labels.get(n, n) for n, _f in L2.BACKENDS)
    check("③ 층2 체인", chain.replace(">", "&gt;") in h, chain)
    check("③ pyflakes 차단 규칙", " · ".join(PY.BLOCKING_FLAKES) in h, str(PY.BLOCKING_FLAKES))
    check("③ mypy 차단 규칙", " · ".join(PY.BLOCKING_MYPY) in h, str(PY.BLOCKING_MYPY))
    check("③ kind 목록", " · ".join(FU.KINDS) in h, str(FU.KINDS))
    check("③ 골조 게이트 방식", SG.MODE_UHT.upper() in h and SG.MODE_PY in h)
    with patch.object(RV, "MAX_ATTEMPTS", 7), patch.object(L2, "BACKENDS", [("zz1272", None)]), \
            patch.object(PY, "BLOCKING_MYPY", ("arg-type",)):
        stages = {s.key: s for s in FG.load("gate-flow").stages}
        text = " ".join(s.summary + " " + s.consumes for s in stages.values())
        page = GP.render()
        # 자리표시자에 들어간 값만 본다 — 앞뒤 문구는 doc-sync 가 다듬을 수 있다 (#1266)
        # #1272 R894·R895 — triage 단계가 없으면 중단 대신 실패로 · 체인은 이름 하나뿐인 대역 값으로 앞말 없이 본다
        triage = stages.get("triage")
        check("③ 흐름에 triage 단계가 있다", triage is not None, str(sorted(stages)))
        check("③ 흐름 Markdown 자리표시자가 상수를 따른다",
              triage is not None and "7회" in triage.summary and "zz1272" in text and "arg-type" in text, text[:200])
        check("③ 화면 문장도 같은 상수를 따른다", "최대 7회" in page and "arg-type" in page)
    with patch.object(RV, "MAX_ATTEMPTS", 11):
        triage = next((s.summary for s in FG.load("gate-flow").stages if s.key == "triage"), "")
        check("③ 반례 — 시도 상한을 바꾸면 흐름 문장의 값도 바뀐다 (#1266)",
              "11회" in triage and "7회" not in triage, triage[:120])


def test_게이트와_갈래():
    h = GP.render()
    for gate in ("⑦ 전진", "마감"):
        check(f"④ 사람 게이트 「{gate}」", f"<b>{gate}</b>" in h)
    for branch in ("재시도", "즉시 멈춤", "다른 워커로"):
        check(f"④ 실패 갈래 「{branch}」", f"<b>{branch}</b>" in h)
    check("④ 조각별 빌드·RunTests 미배선 한 줄", "조각별 UE5 빌드와 RunTests 는 지금 배선되지 않았다" in h)
    for path in ("/distributed-work", "/issue-flow", "/wayfinder-flow"):
        check(f"④ 이웃 흐름 링크 {path}", f'<a href="{path}">' in h)


def test_민감정보_없음():
    h = GP.render()
    check("⑤ IP 없음", not re.search(r"(?:\d{1,3}\.){3}\d{1,3}", h))
    check("⑤ 원격 호스트 값 없음", L2.CODEX_HOST not in h and L2.CODEX_HOST.split("@")[0] + "@" not in h)
    check("⑤ 절대경로 없음", not re.search(r"/(?:home|root|etc|tmp|var|mnt|srv|Users)/|[A-Za-z]:[\\/]", h))
    check("⑤ 토큰·키 없음", not re.search(r"(?i)bearer\s+\S+|api[_ -]?key\s*[:=]|token\s*[:=]", h))


def test_연결():
    on = re.findall(r'<a class="item on" href="([^"]+)"', GP.render())
    check("⑥ 좌측 목록에서 이 화면만 on", on == [ROUTE], str(on))
    check("⑥ 좌측 목록 가이드 묶음에 있다", any(p == ROUTE for p, _n, _d in NAV._GUIDE_ITEMS))
    check("⑥ 앱이 공개 경로로 서빙한다", ROUTE in APP.PREFIXES)
    check("⑥ 허브 플로우차트 경로 목록에 있다", ROUTE in HUB._FLOW_PATHS)
    status, body = HUB.page()
    links = re.findall(r'class="hub-card hub-flow" href="([^"]+)"', body.decode("utf-8"))
    check("⑥ 허브 플로우차트 표가 가리킨다", status == 200 and ROUTE in links, f"{status} {links}")


def test_크기와_라벨():
    tag = re.search(r"<svg [^>]*>", GP.render()).group(0)
    width = int(re.search(r'width="(\d+)"', tag).group(1))
    check("⑦ 크기 규칙(max/min-width)", f"max-width:{width}px;min-width:{round(width * FS.MIN_SCALE)}px" in tag,
          tag[:140])
    w, h, boxes, labels = FL.layout("gate-flow")
    check("⑦ 라벨 수 = 연결 수", len(labels) == len(FG.load("gate-flow").edges), str(len(labels)))
    hit_box = [t for t, r in labels if any(FL.overlaps(r, b) for b in boxes)]
    hit_label = [f"{labels[i][0]} | {labels[j][0]}" for i in range(len(labels))
                 for j in range(i + 1, len(labels)) if FL.overlaps(labels[i][1], labels[j][1])]
    check("⑦ 라벨 × 단계 상자 겹침 0", not hit_box, " / ".join(hit_box))
    check("⑦ 라벨 × 라벨 겹침 0", not hit_label, " / ".join(hit_label))


if __name__ == "__main__":
    for fn in (test_자립형, test_흐름이_코드대로다, test_사실은_코드에서_온다, test_게이트와_갈래,
               test_민감정보_없음, test_연결, test_크기와_라벨):
        fn()
    print(f"{PASS}/{PASS + FAIL} 통과")
    sys.exit(1 if FAIL else 0)
