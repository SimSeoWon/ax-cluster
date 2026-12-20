"""웨이파인더 「이전 골 기준」 옛 기획을 본문 절에서 첨부 파일로 옮기고 확인한다 (`#1352`).

`#1350` 재작업은 옛 spec·plan·verdict 를 노드 일감 본문 「## 이전 골 기준 (골 재지정 날짜)」 절로 옮겼다.
`#1352` 부터 재작업은 첨부 파일로 바로 올리므로, 이 명령은 이미 본문 절로 옮겨진 일감을 같은 모양으로 바꾸는
일회 적용과 그 결과 확인만 한다.

    python -m master.wayfinder_prev move <노드>    본문 절마다: 첨부 → 확인 → 본문에서 빼고 한 줄 (쓰기)
    python -m master.wayfinder_prev check <노드>   본문 표지 0 · 한 줄 · 첨부 내용 sha256 대조 (읽기)

🔴 첨부가 올라간 것을 확인하지 못하면 본문을 쓰지 않는다 — 옛 기획이 사라지지 않게. 종료 코드 0 = 통과.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys

from master import compare_block as CB

_LINE_RE = re.compile(r"이전 골 기준 \(골 재지정 (\d{4}-\d{2}-\d{2})\): 첨부 (\S+)")


def _port(rm):
    if rm is None:
        from master import redmine
        return redmine
    return rm


def _issue(rm, nid: int) -> dict:
    got = rm.get_issue(nid)
    if not isinstance(got, dict) or got.get("error"):
        raise RuntimeError(f"#{nid} 조회 실패 — {(got or {}).get('error') if isinstance(got, dict) else got}")
    return got


def move(node_id, *, rm=None, out=print) -> int:
    """본문의 「## 이전 골 기준」 절을 하나씩 첨부로 옮긴다. 옮긴 수만큼 줄을 찍고 rc 를 돌려준다."""
    rm = _port(rm)
    nid = int(node_id)
    moved = 0
    while True:
        body = _issue(rm, nid).get("description") or ""
        listed = rm.list_attachments(nid)
        if not listed.get("ok"):
            out(f"[실패] #{nid} 첨부 목록 — {listed.get('why')} · 쓰기 없음")
            return 1
        taken = [a.get("filename") for a in listed["attachments"]]
        try:
            new_body, name, content, date = CB.detach_prev(body, taken=taken)
        except CB.CompareError as e:
            out(f"[실패] #{nid} 이전 골 기준 절 — {e} · 쓰기 없음")
            return 1
        if not new_body:
            break
        up = rm.attach_file(nid, name, content,
                            notes=CB.attach_note(name, content, "#1352 일회 적용 — 본문 절을 첨부로 옮김"))
        if not up.get("ok"):
            out(f"[실패] #{nid} 첨부 {name} ({up.get('step')}) — {up.get('why')} · 본문은 그대로")
            return 1
        back = rm.read_attachment(up.get("content_url", ""))
        if not back.get("ok") or back["content"] != content.encode("utf-8"):
            out(f"[실패] #{nid} 첨부 {name} 되읽기 대조 실패 — {back.get('why', '내용 다름')} · 본문은 그대로")
            return 1
        res = rm.update_issue(nid, description=new_body,
                              notes=f"이전 골 기준 ({date}) 절을 첨부 「{name}」 로 옮겼다 — 본문에는 한 줄만 둔다 (#1352)")
        if str(res).startswith("[주의]"):
            out(f"[실패] #{nid} 본문 쓰기 — {res} · 첨부 {name} 는 올라갔다")
            return 1
        moved += 1
        out(f"#{nid} — 「이전 골 기준 ({date})」 → 첨부 {name} ({len(content.encode('utf-8'))}바이트)")
    out(f"#{nid} — 옮긴 절 {moved}개")
    return 0


def check(node_id, *, rm=None, out=print) -> int:
    """본문에 `ax:prev-` 표지·옛 절 제목이 없고, 한 줄마다 첨부가 있으며 내용이 노트의 sha256 과 같은지 본다."""
    rm = _port(rm)
    nid = int(node_id)
    iss = _issue(rm, nid)
    body = iss.get("description") or ""
    bad: list[str] = []
    if "<!-- ax:prev-" in body:
        bad.append("본문에 ax:prev- 표지가 있다")
    if re.search(r"(?m)^## 이전 골 기준 \(골 재지정", body):
        bad.append("본문에 옛 「## 이전 골 기준」 절 제목이 있다")
    lines = [_LINE_RE.fullmatch(x) for x in CB.prev_sections(body)]
    lines = [m for m in lines if m]
    if not lines:
        bad.append("본문에 첨부 한 줄이 없다")
    listed = rm.list_attachments(nid)
    if not listed.get("ok"):
        bad.append(f"첨부 목록을 못 읽었다 — {listed.get('why')}")
        listed = {"attachments": []}
    by_name = {a.get("filename"): a for a in listed["attachments"]}
    notes = [j.get("notes") or "" for j in iss.get("journals") or []]
    for m in lines:
        date, name = m.group(1), m.group(2)
        a = by_name.get(name)
        if a is None:
            bad.append(f"{name}: 첨부가 없다")
            continue
        back = rm.read_attachment(a.get("content_url", ""))
        if not back.get("ok"):
            bad.append(f"{name}: 첨부를 못 읽었다 — {back.get('why')}")
            continue
        want = CB.attach_digest(notes, name)
        got = hashlib.sha256(back["content"]).hexdigest()
        if not want:
            bad.append(f"{name}: 노트에 sha256 기록이 없다 — 원문 대조 불가")
        elif got != want:
            bad.append(f"{name}: 첨부 내용이 옮길 때 원문과 다르다 (sha256 {got[:12]} ≠ {want[:12]})")
        elif not re.search(r"<!-- ax:(spec|plan|verdict):begin", back["content"].decode("utf-8", "replace")):
            bad.append(f"{name}: 첨부에 옛 영역 표지가 없다")
        else:
            out(f"#{nid} — {date} 첨부 {name} sha256 {got[:12]} 일치 ({a.get('filesize')}바이트)")
    for b in bad:
        out(f"[불통과] #{nid} — {b}")
    out(f"#{nid} 판정 {'통과' if not bad else '불통과'} — 첨부 한 줄 {len(lines)}개 · 문제 {len(bad)}건")
    return 0 if not bad else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m master.wayfinder_prev", description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=("move", "check"))
    ap.add_argument("node", type=int)
    a = ap.parse_args(argv)
    try:
        return move(a.node) if a.action == "move" else check(a.node)
    except RuntimeError as e:
        print(f"[실패] {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
