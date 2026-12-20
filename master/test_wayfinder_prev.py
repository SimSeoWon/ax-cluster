"""`#1352` — 「이전 골 기준」 본문 절을 첨부로 옮기는 일회 적용 명령(`master/wayfinder_prev.py`) 계약.

실 Redmine 을 두드리지 않는다 — 메모리 대역을 `rm` 으로 주입한다.

실행: .venv/bin/python master/test_wayfinder_prev.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import compare_block as CB      # noqa: E402
from master import wayfinder_prev as WP     # noqa: E402

PASS = FAIL = 0
DATE = "2026-12-20"


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


class Fake:
    def __init__(self, body: str):
        self.body, self.journals, self.att = body, [], []
        self.calls: list = []
        self.fail_attach = self.fail_update = self.corrupt = False

    def get_issue(self, iid, **_):
        return {"id": iid, "description": self.body, "journals": [{"notes": n} for n in self.journals]}

    def list_attachments(self, iid, **_):
        return {"ok": True, "attachments": [dict(a) for a in self.att]}

    def attach_file(self, iid, name, content, *, notes="", **_):
        self.calls.append(("attach_file", name))
        if self.fail_attach:
            return {"ok": False, "step": "업로드", "why": "대역 실패"}
        data = content.encode("utf-8")
        url = f"http://rm/a/{len(self.att)}/{name}"
        self.att.append({"id": len(self.att), "filename": name, "filesize": len(data), "content_url": url,
                         "data": data + (b"x" if self.corrupt else b"")})
        self.journals.append(notes)
        return {"ok": True, "filename": name, "filesize": len(data), "content_url": url}

    def read_attachment(self, url, **_):
        for a in self.att:
            if a["content_url"] == url:
                return {"ok": True, "content": a["data"]}
        return {"ok": False, "why": "없음"}

    def update_issue(self, iid, *, description="", notes="", **_):
        self.calls.append(("update_issue", description))
        if self.fail_update:
            return "[주의] 대역 실패"
        self.body = description or self.body
        self.journals.append(notes)
        return "갱신"


def _old_body(nl="\r\n") -> tuple[str, str]:
    spec = nl.join(["## 확정 스펙 (착수 전 인터뷰)", "", "<!-- ax:spec:begin v=1 -->", "## 문제·맥락",
                    "- 옛 골", "<!-- ax:spec:end -->"])
    plan = nl.join(["## 플랜", "", "<!-- ax:plan:begin v=3 autonomy=0.5 -->", "| ID | 상태 |", "|---|---|",
                    "| T1 | 완료 |", "<!-- ax:plan:end -->"])
    body = nl.join(["노드 설명", "", "<!-- ax:node v=1 root=7 type=프리필 -->", "", spec, "", plan, ""])
    return CB.archive(body, date=DATE), spec + nl + nl + plan + nl


def _quiet():
    lines: list[str] = []
    return lines, lines.append


def test_move_then_check():
    for nl in ("\r\n", "\n"):
        tag = "CRLF" if nl == "\r\n" else "LF"
        body, original = _old_body(nl)
        rm = Fake(body)
        lines, out = _quiet()
        lines0, out0 = _quiet()
        check(f"{tag} 옮기기 전 check 불통과", WP.check(9, rm=rm, out=out0) == 1, "\n".join(lines0))
        rc = WP.move(9, rm=rm, out=out)
        check(f"{tag} move rc0", rc == 0, "\n".join(lines))
        check(f"{tag} 첨부 1 · 내용 = 옮기기 전 원문 조각", len(rm.att) == 1
              and rm.att[0]["data"] == original.encode("utf-8"), repr(rm.att[0]["data"][:120]) if rm.att else "")
        check(f"{tag} 본문 표지 0 · 한 줄", "ax:prev-" not in rm.body
              and CB.prev_sections(rm.body) == [f"이전 골 기준 (골 재지정 {DATE}): 첨부 이전골-{DATE}.md"])
        check(f"{tag} 첨부가 본문 쓰기보다 먼저", [c[0] for c in rm.calls] == ["attach_file", "update_issue"])
        lines, out = _quiet()
        check(f"{tag} check 통과", WP.check(9, rm=rm, out=out) == 0 and "판정 통과" in lines[-1], "\n".join(lines))
        again_lines, out2 = _quiet()
        check(f"{tag} 다시 move 는 옮길 것 0", WP.move(9, rm=rm, out=out2) == 0 and len(rm.att) == 1
              and "옮긴 절 0개" in again_lines[-1])


def test_attach_failure_keeps_body():
    body, _ = _old_body()
    rm = Fake(body)
    rm.fail_attach = True
    lines, out = _quiet()
    check("첨부 실패 rc1", WP.move(9, rm=rm, out=out) == 1 and "본문은 그대로" in lines[-1], "\n".join(lines))
    check("첨부 실패면 본문 쓰기 0", rm.body == body and not any(c[0] == "update_issue" for c in rm.calls))


def test_readback_mismatch_keeps_body():
    body, _ = _old_body()
    rm = Fake(body)
    rm.corrupt = True
    lines, out = _quiet()
    check("되읽기 다르면 rc1 · 본문 그대로", WP.move(9, rm=rm, out=out) == 1 and rm.body == body
          and "되읽기" in lines[-1], "\n".join(lines))


def test_check_detects_tamper_and_missing_digest():
    body, _ = _old_body()
    rm = Fake(body)
    WP.move(9, rm=rm, out=lambda _m: None)
    rm.att[0]["data"] += b"!"
    lines, out = _quiet()
    check("첨부 내용이 바뀌면 불통과", WP.check(9, rm=rm, out=out) == 1 and any("원문과 다르다" in x for x in lines),
          "\n".join(lines))
    rm.att[0]["data"] = rm.att[0]["data"][:-1]
    rm.journals = []
    lines, out = _quiet()
    check("sha256 기록 없으면 불통과", WP.check(9, rm=rm, out=out) == 1 and any("sha256 기록" in x for x in lines),
          "\n".join(lines))


def main() -> int:
    for fn in (test_move_then_check, test_attach_failure_keeps_body, test_readback_mismatch_keeps_body,
               test_check_detects_tamper_and_missing_digest):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_wayfinder_prev: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
