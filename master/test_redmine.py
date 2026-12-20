"""Redmine 이슈 갱신 이식(`#135`) 계약 테스트 — [중요] **조용히 실패하지 않는가.**

원전은 실패 시 `False` 하나를 돌려준다(*"실패는 silent"*). 이슈 추적이 안 된 것과 게이트가
통과한 것은 다르고, 그 차이가 안 보이면 나중에 구분할 수 없다. 그래서 우리는 **사유 문자열**을
돌려주고, 이 파일이 그 계약을 잰다. [중요] 실 Redmine 을 두드리지 않는다 — `sender` 주입.

실행: python3 master/test_redmine.py   (순수 로직이라 venv 불필요)
"""
from __future__ import annotations

import sys
import re
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master import redmine as RM       # noqa: E402

PASS = FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


class Sender:
    """호출을 기록하는 가짜 전송. 한국어 상태 목록을 돌려준다 — 이 Redmine 이 그렇다."""

    def __init__(self, statuses=("신규", "진행", "해결", "피드백", "완료"), boom=None):
        self.calls: list = []
        self.statuses = statuses
        self.boom = boom
        self.issues: dict = {}

    def __call__(self, method, url, payload=None):
        self.calls.append((method, url, payload))
        if self.boom is not None:
            raise self.boom
        if url.endswith("/issue_statuses.json"):
            return {"issue_statuses": [{"id": i + 1, "name": n}
                                       for i, n in enumerate(self.statuses)]}
        match = re.search(r"/issues/(\d+)\.json(?:\?|$)", url)
        if match:
            iid = int(match[1])
            issue = self.issues.setdefault(iid, {"id": iid})
            if method == "PUT":
                nested = {"status_id": "status", "priority_id": "priority",
                          "fixed_version_id": "fixed_version", "parent_issue_id": "parent"}
                for field, value in payload["issue"].items():
                    if field == "notes":
                        continue
                    if field in nested:
                        issue[nested[field]] = {"id": value} if value != "" else None
                    else:
                        issue[field] = value
            if method == "GET":
                return {"issue": dict(issue)}
        return {}

    @property
    def puts(self):
        return [(u, p) for m, u, p in self.calls if m == "PUT"]


def test_updates_notes_only():
    s = Sender()
    out = RM.update_issue(42, notes="반려합니다", sender=s)
    check("갱신 결과를 문장으로 돌려준다", "레드마인 #42 갱신" in out, out)
    check("PUT 한 번", len(s.puts) == 1, str(s.calls))
    url, payload = s.puts[0]
    check("이슈 번호가 URL 에 들어간다", url.endswith("/issues/42.json"), url)
    check("코멘트가 실린다", payload["issue"]["notes"] == "반려합니다", str(payload))
    check("[중요] 상태를 안 줬으면 건드리지 않는다", "status_id" not in payload["issue"], str(payload))
    check("코멘트만 갱신하면 되읽지 않는다", not any(m == "GET" for m, _, _ in s.calls),
          str(s.calls))


def test_status_name_resolved_dynamically():
    """[중요] id 를 박지 않는다 — 이 Redmine 의 상태 이름은 **한국어**다."""
    s = Sender()
    out = RM.update_issue(7, notes="완료", status_name="해결", done_ratio=100, sender=s)
    _, payload = s.puts[0]
    check("이름을 id 로 바꿔 싣는다", payload["issue"].get("status_id") == 3, str(payload))
    check("완료율도 실린다", payload["issue"].get("done_ratio") == 100)
    check("무엇을 바꿨는지 말한다", "status_id" in out and "done_ratio" in out, out)
    check("반영된 상태는 성공이다", not out.startswith("[주의]"), out)
    check("PUT 뒤 실제 이슈·자식을 되읽는다",
          s.calls[-1][:2] == ("GET", RM.base_url() + "/issues/7.json?include=children"),
          str(s.calls))


def test_unknown_status_keeps_notes_and_says_so():
    """[주의] 원전처럼 상태만 건너뛴다 — [중요] 다만 **말은 한다**(원전은 조용하다)."""
    s = Sender()
    out = RM.update_issue(7, notes="코멘트", status_name="Resolved", sender=s)
    _, payload = s.puts[0]
    check("코멘트는 그대로 남는다", payload["issue"].get("notes") == "코멘트")
    check("[중요] 없는 상태는 안 싣는다", "status_id" not in payload["issue"], str(payload))
    check("[중요] 건너뛴 사실을 문장에 남긴다", "건너뜀" in out and "Resolved" in out, out)


def test_default_status_names_are_ours():
    """[중요] 실측 2026-08-16: 이 Redmine 은 신규·진행·해결·검토·완료 뿐이다."""
    real = {"신규", "진행", "해결", "검토", "완료"}
    check("🔴 **finalize 는 「완료」로 닫는다** (사용자 2026-09-04) — 마감이 분산 작업의 "
          "끝이고, 그 호출은 사람의 승인으로만 돈다",
          RM.STATUS_ON_FINALIZE == "완료", RM.STATUS_ON_FINALIZE)
    check("[중요] finalize 기본이 **실재하는** 상태다",
          RM.STATUS_ON_FINALIZE in real, RM.STATUS_ON_FINALIZE)
    check("[중요] 반려 기본은 상태를 안 바꾼다 (해당 상태가 없다)",
          RM.STATUS_ON_REJECT == "", repr(RM.STATUS_ON_REJECT))
    # 없는 상태를 기본값으로 두면 조용히 건너뛴다 — 그 회귀를 막는다
    check("[중요] 기본값 중 실재하지 않는 이름이 없다",
          all(n in real for n in (RM.STATUS_ON_FINALIZE, RM.STATUS_ON_REJECT) if n))


def test_nothing_to_change():
    s = Sender()
    out = RM.update_issue(7, sender=s)
    check("바꿀 게 없으면 부르지 않는다", not s.puts, str(s.calls))
    check("그 사실을 말한다", "바꿀 것이 없다" in out, out)


def test_bad_issue_id():
    s = Sender()
    out = RM.update_issue("삼십", notes="x", sender=s)
    check("이슈 번호가 아니면 시작도 안 한다", not s.calls, str(s.calls))
    check("사유를 말한다", "이슈 번호가 아니다" in out, out)


def test_http_failure_is_reported_not_raised():
    s = Sender(boom=RuntimeError("연결 끊김"))
    out = RM.update_issue(7, notes="x", sender=s)
    check("[중요] 예외를 던지지 않는다 (검수 흐름을 막지 않는다)", isinstance(out, str))
    check("[중요] 실패를 문장으로 남긴다", "실패" in out and "#7" in out, out)


def test_missing_key_is_loud():
    """[중요] 키가 없을 때 **조용히 성공처럼** 끝나지 않는다."""
    import os
    old = os.environ.pop("AX_REDMINE_API_KEY", None)
    try:
        out = RM.update_issue(7, notes="x", key="", url="http://127.0.0.1:9",
                              # sender 없음 = 기본 전송 → 키 검사가 걸린다
                              )
        check("키가 없으면 사유를 돌려준다", "API 키가 없다" in out or "실패" in out, out)
        check("[중요] 결과에 '갱신' 만 적히지 않는다", not out.startswith("레드마인 #7 갱신"), out)
    finally:
        if old is not None:
            os.environ["AX_REDMINE_API_KEY"] = old


def test_api_key_never_returned_from_logs():
    """[중요] 키 조회는 **주입 가능**해야 테스트가 실 컨테이너를 안 두드린다."""
    got = RM.api_key(reader=lambda: "  SECRET  ")
    check("주입한 리더에서 읽는다", got == "SECRET", repr(got))
    check("빈 값도 안전", RM.api_key(reader=lambda: None) == "")


# ── 우선순위·제목·본문 (`#752`) ──────────────────────────────────
# 비우면 안 바꾼다 — 기존 호출자의 페이로드가 그대로인 것까지 잰다.

class PriSender(Sender):
    """우선순위 카탈로그(enumerations)까지 답하는 전송."""

    def __call__(self, method, url, payload=None):
        if url.endswith("/enumerations/issue_priorities.json"):
            self.calls.append((method, url, payload))
            return {"issue_priorities": [{"id": 1, "name": "낮음"}, {"id": 2, "name": "보통"},
                                         {"id": 3, "name": "높음"}]}
        return super().__call__(method, url, payload)


def test_update_priority_resolved():
    s = PriSender()
    out = RM.update_issue(752, notes="올림", priority_name="높음", sender=s)
    _, payload = s.puts[0]
    check("우선순위 이름을 id 로 바꿔 싣는다", payload["issue"].get("priority_id") == 3,
          str(payload))
    check("무엇을 바꿨는지 말한다 (priority_id)", "priority_id" in out, out)


def test_update_unknown_priority_keeps_notes_and_says_so():
    s = PriSender()
    out = RM.update_issue(752, notes="코멘트", priority_name="긴급", sender=s)
    check("PUT 은 나간다", len(s.puts) == 1, str(s.calls))
    _, payload = s.puts[0]
    check("코멘트는 그대로 남는다", payload["issue"].get("notes") == "코멘트", str(payload))
    check("[중요] 없는 우선순위는 안 싣는다", "priority_id" not in payload["issue"], str(payload))
    check("[중요] 건너뛴 사실을 문장에 남긴다", "건너뜀" in out and "긴급" in out, out)


def test_update_unknown_priority_alone_is_nothing_to_change():
    s = PriSender()
    out = RM.update_issue(752, priority_name="긴급", sender=s)
    check("바꿀 것이 없으면 PUT 하지 않는다", not s.puts, str(s.calls))
    check("사유가 함께 보인다", "바꿀 것이 없다" in out and "긴급" in out, out)


def test_update_unknown_status_alone_is_nothing_to_change():
    s = Sender()
    out = RM.update_issue(752, status_name="없는상태", sender=s)
    check("바꿀 것이 없으면 PUT 하지 않는다", not s.puts, str(s.calls))
    check("[중요] 건너뛴 상태 사유가 함께 보인다 (R68-1)",
          "바꿀 것이 없다" in out and "없는상태" in out, out)


def test_update_subject_trimmed_and_limited():
    s = Sender()
    out = RM.update_issue(752, subject="  새 제목  ", sender=s)
    _, payload = s.puts[0]
    check("제목은 앞뒤 공백을 걷는다", payload["issue"].get("subject") == "새 제목", str(payload))
    check("notes 없이도 제목만으로 갱신된다", "notes" not in payload["issue"], str(payload))
    check("무엇을 바꿨는지 말한다 (subject)", "subject" in out, out)
    s = Sender()
    RM.update_issue(752, subject="가" * 300, sender=s)
    check("제목은 250자에서 자른다 (create_issue 와 같다)",
          len(s.puts[0][1]["issue"]["subject"]) == 250)
    s = Sender()
    out = RM.update_issue(752, subject="   ", sender=s)
    check("공백뿐인 제목은 안 바꾼다", not s.puts and "바꿀 것이 없다" in out, out)


def test_update_description_replaces_body():
    s = Sender()
    body = "## 목표\n본문 전체"
    out = RM.update_issue(752, notes="본문 교체", description=body, sender=s)
    _, payload = s.puts[0]
    check("본문이 그대로 실린다", payload["issue"].get("description") == body, str(payload))
    check("무엇을 바꿨는지 말한다 (description)", "description" in out, out)


def test_update_omitted_new_fields_payload_unchanged():
    """[중요] 기존 호출자 — 새 필드를 안 주면 페이로드가 종전과 같다."""
    s = PriSender()
    RM.update_issue(7, notes="완료", status_name="해결", done_ratio=100, sender=s)
    _, payload = s.puts[0]
    check("페이로드 키가 종전과 같다",
          set(payload["issue"]) == {"notes", "status_id", "done_ratio"}, str(payload))
    check("우선순위 조회를 하지 않는다",
          not any("issue_priorities" in u for _m, u, _p in s.calls), str(s.calls))


# ── 마일스톤·부모 스탬프 (`#303`) ────────────────────────────────
# [중요] 원전에 없던 추가라 계약을 여기서 못박는다: **못 붙으면 사유가 보인다.**

class VerSender(Sender):
    """버전 카탈로그까지 답하는 전송. `versions.json` 이 프로젝트별 경로인 것이 요점이다."""

    def __init__(self, versions=("마일스톤 6 — 개선·확장",), issue_count=0, **kw):
        super().__init__(**kw)
        self.versions = versions
        self.issue_count = issue_count      # `#652` — 삭제 판정이 쓰는 수

    def __call__(self, method, url, payload=None):
        if "/issues.json?" in url and method == "GET":
            self.calls.append((method, url, payload))
            n = getattr(self, "issue_count", 0)
            return {"total_count": n,
                    "issues": [{"id": 900 + j} for j in range(min(n, 10))]}
        if "/versions/" in url and method == "DELETE":
            self.calls.append((method, url, payload))
            return {}
        if "/versions/" in url and method == "PUT":
            self.calls.append((method, url, payload))
            return {}
        if "/versions.json" in url and method == "POST":
            # `#652` — 버전 생성. 실 Redmine 과 같은 모양으로 답한다
            self.calls.append((method, url, payload))
            return {"version": {"id": 88, "name": (payload or {}).get("version", {}).get("name")}}
        if "/versions.json" in url:
            self.calls.append((method, url, payload))
            return {"versions": [{"id": 70 + i, "name": n}
                                 for i, n in enumerate(self.versions)]}
        if url.endswith("/issues.json") and method == "POST":
            self.calls.append((method, url, payload))
            return {"issue": {"id": 999}}
        return super().__call__(method, url, payload)

    @property
    def posts(self):
        return [(u, p) for m, u, p in self.calls if m == "POST"]


def test_create_stamps_version_and_parent():
    s = VerSender()
    out = RM.create_issue("제목", "본문", fixed_version="마일스톤 6",
                          parent_issue_id=304, project="modularstage", sender=s)
    check("생성 id 를 돌려준다", out.get("id") == 999, str(out))
    check("[중요] 못 붙은 것이 없으면 skipped 를 달지 않는다", "skipped" not in out, str(out))
    iss = s.posts[0][1]["issue"]
    check("부분 일치로 버전 id 를 붙인다", iss.get("fixed_version_id") == 70, str(iss))
    check("부모를 붙인다", iss.get("parent_issue_id") == 304, str(iss))
    vurl = [u for m, u, _ in s.calls if "/versions.json" in u][0]
    check("[중요] 버전은 프로젝트 경로에서 찾는다",
          "/projects/modularstage/versions.json" in vurl, vurl)


def test_create_unknown_version_is_skipped_loudly():
    s = VerSender(versions=("마일스톤 2 — 디지털 트윈 복원",))
    out = RM.create_issue("제목", fixed_version="마일스톤 6", sender=s)
    check("생성 자체는 막지 않는다", out.get("id") == 999, str(out))
    check("[중요] 사유가 실린다", any("마일스톤" in x for x in out.get("skipped") or []), str(out))
    iss = s.posts[0][1]["issue"]
    check("없는 버전은 필드를 안 넣는다", "fixed_version_id" not in iss, str(iss))


def test_create_bad_parent_is_skipped_loudly():
    s = VerSender()
    out = RM.create_issue("제목", parent_issue_id="부모아님", sender=s)
    check("이슈 번호가 아니면 그 필드만 생략", "parent_issue_id" not in s.posts[0][1]["issue"])
    check("[중요] 조용히 넘어가지 않는다",
          any("부모" in x for x in out.get("skipped") or []), str(out))


def test_update_can_stamp_without_notes():
    s = VerSender()
    out = RM.update_issue(305, fixed_version="마일스톤 6", parent_issue_id=304,
                          project="modularstage", sender=s)
    check("코멘트 없이도 갱신이 성립한다", "갱신 건너뜀" not in out, out)
    iss = s.puts[0][1]["issue"]
    check("버전이 실린다", iss.get("fixed_version_id") == 70, str(iss))
    check("부모가 실린다", iss.get("parent_issue_id") == 304, str(iss))
    check("무엇을 바꿨는지 문장에 적는다", "fixed_version_id" in out, out)


def test_update_clear_parent():
    """`#754` — 부모 해제는 이름 붙은 플래그로만. 빈 값이 PUT 에 실려야 Redmine 이 뗀다."""
    s = Sender()
    out = RM.update_issue(259, notes="부모 해제", clear_parent=True, sender=s)
    check("PUT 한 번", len(s.puts) == 1, str(s.calls))
    iss = s.puts[0][1]["issue"]
    check("[중요] parent_issue_id 가 빈 값으로 실린다",
          "parent_issue_id" in iss and iss["parent_issue_id"] == "", str(iss))
    check("코멘트도 함께", iss.get("notes") == "부모 해제", str(iss))
    check("해제라고 말한다", "parent_issue_id 해제" in out, out)

    s = Sender()
    out = RM.update_issue(259, clear_parent=True, sender=s)
    check("코멘트 없이 해제만으로도 갱신한다", len(s.puts) == 1
          and s.puts[0][1]["issue"] == {"parent_issue_id": ""}, str(s.calls))


def test_update_clear_parent_with_parent_is_refused():
    s = Sender()
    out = RM.update_issue(259, notes="x", parent_issue_id=300, clear_parent=True, sender=s)
    check("[중요] 지정과 해제를 함께 주면 PUT 하지 않는다", not s.puts, str(s.calls))
    check("사유를 말한다", "함께" in out and "건너뜀" in out, out)


def test_update_zero_parent_is_not_clear():
    """[중요] 0·None 은 종전대로 「안 줌」 — 해제를 겸하지 않는다."""
    for v in (None, 0, ""):
        s = Sender()
        RM.update_issue(259, notes="x", parent_issue_id=v, sender=s)
        check(f"parent_issue_id={v!r} 는 페이로드에 없다",
              "parent_issue_id" not in s.puts[0][1]["issue"], str(s.calls))


def test_update_version_needs_right_project():
    """[주의] 기본 프로젝트로 남의 프로젝트 버전을 찾으면 못 찾는다 — 그 사실이 보여야 한다."""
    s = VerSender(versions=("마일스톤 1 — 입력·UI 토대 (게임패드)",))
    out = RM.update_issue(302, notes="유지 결정", fixed_version="마일스톤 6", sender=s)
    check("코멘트는 그대로 실린다", s.puts[0][1]["issue"].get("notes") == "유지 결정")
    check("[중요] 못 찾았다고 말한다", "찾지 못해 생략" in out, out)


class ReadbackSender(VerSender):
    """PUT 접수와 실제 GET 상태를 분리해 무시된 갱신·확인 실패를 재현한다."""

    def __init__(self, response=None, get_boom=None):
        super().__init__()
        self.response = response
        self.get_boom = get_boom

    def __call__(self, method, url, payload=None):
        if method == "GET" and re.search(r"/issues/\d+\.json\?", url):
            self.calls.append((method, url, payload))
            if self.get_boom:
                raise self.get_boom
            return self.response
        if url.endswith("/enumerations/issue_priorities.json"):
            self.calls.append((method, url, payload))
            return {"issue_priorities": [{"id": 3, "name": "높음"}]}
        return super().__call__(method, url, payload)


def test_update_ignored_parent_status_is_not_success():
    s = ReadbackSender({"issue": {"id": 227, "status": {"id": 2, "name": "진행"},
                                  "done_ratio": 50, "subject": "바뀐 제목",
                                  "children": [{"id": 259}]}})
    out = RM.update_issue(227, notes="닫기 요청", status_name="완료", done_ratio=100,
                          subject="바뀐 제목", sender=s)
    check("미반영 상태·완료율은 성공으로 보고하지 않는다", out.startswith("[주의]"), out)
    check("요청과 실제 상태를 모두 말한다", "status_id: 요청 5, 실제 2" in out, out)
    check("요청과 실제 완료율을 모두 말한다", "done_ratio: 요청 100, 실제 50" in out, out)
    check("반영된 제목은 미반영 목록에 넣지 않는다", "subject:" not in out, out)
    check("자식 번호를 진단 근거로 주고 원인을 단정하지 않는다",
          "#259" in out and "원인은 별도 확인" in out, out)
    check("부분 반영 가능성과 재시도하지 않은 사실을 말한다",
          "코멘트·일부 필드는 반영됐을 수" in out and "자동 재시도하지 않음" in out, out)
    check("이미 실행된 PUT과 notes를 재전송하지 않는다",
          len(s.puts) == 1 and s.puts[0][1]["issue"]["notes"] == "닫기 요청", str(s.calls))


def test_update_every_field_is_verified():
    cases = (
        ({"status_name": "완료"}, {"status": {"id": 2}}, "status_id"),
        ({"done_ratio": 100}, {"done_ratio": 50}, "done_ratio"),
        ({"priority_name": "높음"}, {"priority": {"id": 2}}, "priority_id"),
        ({"subject": "새 제목"}, {"subject": "원래 제목"}, "subject"),
        ({"description": "새 본문"}, {"description": "원래 본문"}, "description"),
        ({"fixed_version": "마일스톤 6"}, {"fixed_version": {"id": 71}}, "fixed_version_id"),
        ({"fixed_version": "마일스톤 6"}, {}, "fixed_version_id"),
        ({"parent_issue_id": 304}, {"parent": {"id": 300}}, "parent_issue_id"),
        ({"parent_issue_id": 304}, {}, "parent_issue_id"),
        ({"clear_parent": True}, {"parent": {"id": 300}}, "parent_issue_id"),
    )
    for args, fields, field in cases:
        s = ReadbackSender({"issue": {"id": 42, **fields}})
        out = RM.update_issue(42, sender=s, **args)
        check(f"{field} 미반영은 성공이 아니다 ({args})",
              out.startswith("[주의]") and f"{field}: 요청" in out and "실제" in out, out)
        check(f"{field} 검사에도 PUT은 한 번뿐이다", len(s.puts) == 1, str(s.calls))


def test_update_description_crlf_is_not_a_mismatch():
    """#826: Redmine 이 CRLF 로 저장한 같은 본문을 미반영으로 읽지 않는다."""
    sent = "## 제목\n\n본문 한 줄\n- 항목\n"
    s = ReadbackSender({"issue": {"id": 826, "description": sent.replace("\n", "\r\n")}})
    out = RM.update_issue(826, description=sent, sender=s)
    check("LF 로 보낸 본문이 CRLF 로 돌아와도 성공", not out.startswith("[주의]"), out)
    s = ReadbackSender({"issue": {"id": 826, "description": "## 제목\r\n\r\n다른 본문\r\n"}})
    out = RM.update_issue(826, description=sent, sender=s)
    check("줄바꿈 말고 내용이 다르면 여전히 미반영",
          out.startswith("[주의]") and "description: 요청" in out, out)


def test_update_clear_parent_readback_shapes():
    for fields in ({}, {"parent": None}):
        s = ReadbackSender({"issue": {"id": 259, **fields}})
        out = RM.update_issue(259, clear_parent=True, sender=s)
        check(f"부모 해제 응답 {fields}는 성공", not out.startswith("[주의]"), out)
    for parent in ({}, "", {"id": None}, {"id": True}):
        s = ReadbackSender({"issue": {"id": 259, "parent": parent}})
        out = RM.update_issue(259, clear_parent=True, sender=s)
        check(f"잘못된 부모 응답 {parent!r}를 해제로 간주하지 않는다",
              out.startswith("[주의]") and "확인 실패" in out, out)


def test_update_readback_errors_are_not_success():
    import urllib.error
    for boom in (OSError("네트워크"),
                 urllib.error.HTTPError("http://test", 403, "Forbidden", {}, None)):
        s = ReadbackSender(get_boom=boom)
        out = RM.update_issue(42, notes="이미 접수", done_ratio=100, sender=s)
        check(f"GET {type(boom).__name__}는 확인 실패",
              out.startswith("[주의]") and "확인 실패" in out and "PUT은 실행" in out, out)
        check("GET 실패 후 PUT을 재시도하지 않는다", len(s.puts) == 1, str(s.calls))
    malformed = (None, [], {}, {"issue": []}, {"issue": {}},
                 {"issue": {"id": "42", "done_ratio": 100}},
                 {"issue": {"id": True, "done_ratio": 100}},
                 {"issue": {"id": 43, "done_ratio": 100}},
                 {"issue": {"id": 42}},
                 {"issue": {"id": 42, "done_ratio": "100"}})
    for response in malformed:
        s = ReadbackSender(response)
        out = RM.update_issue(42, done_ratio=100, sender=s)
        check(f"불완전한 응답 {response!r}는 성공 근거가 아니다",
              out.startswith("[주의]") and "확인 실패" in out, out)
        check("응답 오류 후에도 PUT은 한 번뿐이다", len(s.puts) == 1, str(s.calls))


# ── 🔴 마일스톤 생성 (`#652`) — `.33` 에 이 경로가 없어 관리가 통째로 멈췄다 ──────────

def test_create_version_posts_to_that_project():
    """[중요] **버전은 프로젝트에 속한다** — POST 경로에 프로젝트가 들어가야 한다."""
    s = VerSender()
    out = RM.create_version("마일스톤 2 — 전투 재설계", project="ns",
                            due_date="2026-12-01", sender=s)
    check("id 를 돌려준다", out.get("id") == 88, str(out))
    check("새로 만들었다고 말한다", out.get("existing") is False, str(out))
    posts = [(u, p) for u, p in s.posts if "/versions.json" in u]
    check("[중요] 그 프로젝트 경로로 간다", posts and "/projects/ns/versions.json" in posts[0][0],
          str(posts)[:140])
    ver = posts[0][1]["version"] if posts else {}
    check("이름·마감일·상태가 실린다",
          ver.get("name") == "마일스톤 2 — 전투 재설계" and ver.get("due_date") == "2026-12-01"
          and ver.get("status") == "open", str(ver))


def test_create_version_does_not_duplicate():
    """🔴 **동명은 만들지 않는다** — 버전은 이름으로 참조되고, 둘이면 어디 붙었는지 모른다."""
    s = VerSender(versions=("마일스톤 6 — 개선·확장",))
    out = RM.create_version("마일스톤 6 — 개선·확장", project="modularstage", sender=s)
    check("있는 것의 id 를 돌려준다", out.get("id") == 70, str(out))
    check("[중요] 이미 있다고 말한다", out.get("existing") is True, str(out))
    check("🔴 POST 는 0회다", not [u for u, _ in s.posts if "/versions.json" in u],
          str(s.posts)[:140])


def test_create_version_partial_name_is_not_a_duplicate():
    """[주의] 충돌 판정은 **정확 일치**다 — 부분 일치를 쓰면 「마일스톤 1」이 「마일스톤 10」에
    막힌다. `resolve_version_id` 의 규칙을 여기 끌어오지 않는 이유가 이것이다."""
    s = VerSender(versions=("마일스톤 10 — 나중",))
    out = RM.create_version("마일스톤 1", project="ns", sender=s)
    check("막히지 않고 만들어진다", out.get("existing") is False, str(out))


def test_create_version_bad_input_is_loud():
    """[중요] 422 를 받기 전에 **여기서** 말한다 — 깊은 곳의 HTTP 코드는 고칠 근거가 없다."""
    s = VerSender()
    check("이름이 비면 거절", "비었다" in RM.create_version("", project="ns", sender=s).get("error", ""))
    check("프로젝트가 비면 거절",
          "project" in RM.create_version("M", project="", sender=s).get("error", ""))
    bad = RM.create_version("M", project="ns", due_date="2026/12/01", sender=s)
    check("마감일 형식을 먼저 잡는다", "YYYY-MM-DD" in bad.get("error", ""), str(bad))
    st = RM.create_version("M", project="ns", status="열림", sender=s)
    check("모르는 status 를 잡는다", "open" in st.get("error", ""), str(st))
    check("🔴 거절되면 POST 가 0회다", not [u for u, _ in s.posts if "/versions.json" in u],
          str(s.posts)[:140])


def test_create_version_description_limit_is_measured():
    """🔴 **255 는 실측값이다** (`#652`, 2026-09-20) — 256 을 보내면 레드마인이 422 로
    거절한다. 자르지 않고 **거절한다**: 마일스톤 설명은 규약을 적는 자리라 조용히 잘리면
    규약이 반쪽이 된다."""
    s = VerSender()
    ok = RM.create_version("M", project="ns", description="가" * RM.DESCRIPTION_MAX, sender=s)
    check("한계까지는 통과한다", ok.get("id") == 88, str(ok))
    over = RM.create_version("M2", project="ns", description="가" * (RM.DESCRIPTION_MAX + 1),
                             sender=s)
    check("[중요] 넘으면 거절하고 길이를 말한다",
          "256자" in over.get("error", "") and "255" in over.get("error", ""), str(over))
    posts = [u for u, _ in s.posts if "/versions.json" in u]
    check("🔴 거절된 쪽은 POST 가 안 나간다", len(posts) == 1, str(posts))


def test_http_error_carries_redmine_reason():
    """🔴 **422 본문을 버리지 않는다** (`#652`). 종전에는 `HTTP 422` 만 돌려줘서 무엇이
    틀렸는지 알 수 없었다 — 이 함수의 독스트링이 *"깊은 곳의 HTTP 422 는 무엇이 틀렸는지
    알려 주지 않는다"* 고 적어 놓고 정작 그러고 있었다."""
    import urllib.error
    import io

    class Boom(Sender):
        def __call__(self, method, url, payload=None):
            if "/versions.json" in url and method == "POST":
                raise urllib.error.HTTPError(
                    url, 422, "Unprocessable", {},
                    io.BytesIO('{"errors":["설명 은 너무 깁니다 (최대 255자 까지)"]}'
                               .encode("utf-8")))
            if "/versions.json" in url:
                return {"versions": []}
            return super().__call__(method, url, payload)

    out = RM.create_version("M", project="ns", sender=Boom())
    check("코드를 유지한다", "422" in out.get("error", ""), str(out))
    check("[중요] 레드마인이 준 사유가 실린다", "너무 깁니다" in out.get("error", ""), str(out))

    class Weird(Boom):
        def __call__(self, method, url, payload=None):
            if "/versions.json" in url and method == "POST":
                raise urllib.error.HTTPError(url, 500, "boom", {}, io.BytesIO(b"<html>nope"))
            return Sender.__call__(self, method, url, payload) if "/versions.json" not in url \
                else {"versions": []}

    w = RM.create_version("M", project="ns", sender=Weird())
    check("[주의] JSON 이 아니어도 원래 코드를 잃지 않는다", "500" in w.get("error", ""), str(w))


def test_meta_versions_follow_the_project():
    """🔴 **`#652` 의 뿌리** — `meta` 가 늘 AX 프로젝트의 버전을 돌려줬다. `ns` 작업장이
    마일스톤을 물으면 남의 것 6개가 오고 자기 것은 안 보였다(실측 2026-09-20)."""
    s = VerSender(versions=("마일스톤 1 — 입력·UI 토대 (게임패드)",))
    out = RM.meta(project="ns", key="test", sender=s)
    names = [v["name"] for v in out.get("versions") or []]
    check("그 프로젝트의 버전이 온다", names == ["마일스톤 1 — 입력·UI 토대 (게임패드)"], str(names))
    check("[중요] 무엇을 봤는지 말한다", out.get("versions_project") == "ns", str(out.get("versions_project")))
    gets = [u for m, u, _ in s.calls if m == "GET" and "/versions.json" in u]
    check("🔴 조회 경로가 그 프로젝트다", gets and "/projects/ns/versions.json" in gets[0], str(gets))


# ── 🔴 마일스톤 수정 (`#652` 후속) — 이름을 바꾸는 자리라 판정이 더 엄하다 ──────────

def _puts(sender):
    return [(u, p) for m, u, p in sender.calls if m == "PUT"]


def test_update_version_renames_by_exact_name():
    s = VerSender(versions=("마일스톤 1 — 기본 전투 구조",))
    out = RM.update_version("마일스톤 1 — 기본 전투 구조", project="ns",
                            new_name="마일스톤 1 — 전투 토대", sender=s)
    check("바뀐 것을 말한다", out.get("changed") and "name" in out["changed"][0], str(out))
    check("새 이름을 돌려준다", out.get("name") == "마일스톤 1 — 전투 토대", str(out))
    u, pay = _puts(s)[0]
    check("[중요] 그 버전 id 로 PUT 한다", u.endswith("/versions/70.json"), u)
    check("이름만 싣는다 (안 준 필드는 안 건드린다)",
          pay["version"] == {"name": "마일스톤 1 — 전투 토대"}, str(pay))


def test_update_version_refuses_partial_match():
    """🔴 **이름을 바꾸는 자리에서 부분 일치는 안 된다** — 「마일스톤 1」로 「마일스톤 10」을
    고치면 무엇이었는지 아무도 모른다. `resolve_version_id` 의 규칙을 여기 끌어오지 않는다."""
    s = VerSender(versions=("마일스톤 10 — 나중",))
    out = RM.update_version("마일스톤 1", project="ns", new_name="X", sender=s)
    check("[중요] 부분 일치로 안 잡힌다", "없다" in out.get("error", ""), str(out))
    check("  있는 이름을 알려 준다", out.get("available") == ["마일스톤 10 — 나중"], str(out))
    check("🔴 PUT 이 안 나간다", not _puts(s), str(_puts(s)))


def test_update_version_refuses_name_clash():
    s = VerSender(versions=("A", "B"))
    out = RM.update_version("A", project="ns", new_name="B", sender=s)
    check("[중요] 이미 있는 이름으로 못 바꾼다", "이미 있다" in out.get("error", ""), str(out))
    check("🔴 PUT 이 안 나간다", not _puts(s), str(_puts(s)))


def test_update_version_none_keeps_empty_clears():
    """[주의] **빈 문자열을 「안 바꿈」으로 접으면 지울 방법이 없어진다.**"""
    s = VerSender(versions=("A",))
    RM.update_version("A", project="ns", description="새 설명", sender=s)
    check("설명을 준 대로 싣는다", _puts(s)[0][1]["version"] == {"description": "새 설명"},
          str(_puts(s)[0][1]))
    s2 = VerSender(versions=("A",))
    RM.update_version("A", project="ns", due_date="", sender=s2)
    check("[중요] 빈 문자열은 **비운다**(null)",
          _puts(s2)[0][1]["version"] == {"due_date": None}, str(_puts(s2)[0][1]))
    s3 = VerSender(versions=("A",))
    out = RM.update_version("A", project="ns", sender=s3)
    check("아무것도 안 주면 거절한다", "바꿀 것이 없다" in out.get("error", ""), str(out))
    check("🔴 그때 PUT 이 안 나간다", not _puts(s3), str(_puts(s3)))


def test_update_version_gates_are_the_same_as_create():
    """[중요] 생성과 **같은 게이트**를 쓴다 — 두 벌로 쓰면 한쪽만 느슨해진다."""
    s = VerSender(versions=("A",))
    bad = RM.update_version("A", project="ns", due_date="2026/12/01", sender=s)
    check("마감일 형식", "YYYY-MM-DD" in bad.get("error", ""), str(bad))
    long = RM.update_version("A", project="ns", description="가" * (RM.DESCRIPTION_MAX + 1),
                             sender=s)
    check("설명 길이", "255" in long.get("error", ""), str(long))
    st = RM.update_version("A", project="ns", status="열림", sender=s)
    check("status 값", "open" in st.get("error", ""), str(st))
    check("🔴 거절되면 PUT 이 0회다", not _puts(s), str(_puts(s)))


# ── 🔴 마일스톤 삭제 (`#652` 후속) — 되돌릴 수 없는 유일한 조작 ────────────────────

def _dels(sender):
    return [u for m, u, _ in sender.calls if m == "DELETE"]


def test_delete_version_needs_confirm():
    """🔴 **`confirm=False` 가 기본이다** — `finalize_work`·`advance_work` 와 같은 관례.
    버전에는 변경 이력이 없어 지우고 나면 무엇이었는지 남는 곳이 로그뿐이다."""
    s = VerSender(versions=("버릴 것",), issue_count=0)
    out = RM.delete_version("버릴 것", project="ns", sender=s)
    check("[중요] 승인을 요구한다", out.get("confirm_required") is True, str(out))
    check("  무엇이 지워지는지 말한다", out.get("id") == 70 and out.get("issue_count") == 0,
          str(out))
    check("🔴 DELETE 가 안 나간다", not _dels(s), str(_dels(s)))

    s2 = VerSender(versions=("버릴 것",), issue_count=0)
    out2 = RM.delete_version("버릴 것", project="ns", confirm=True, sender=s2)
    check("승인하면 지운다", out2.get("deleted") is True, str(out2))
    check("  그 버전 id 로 DELETE 한다", _dels(s2) and _dels(s2)[0].endswith("/versions/70.json"),
          str(_dels(s2)))


def test_delete_version_refuses_when_issues_attached():
    """🔴 **붙은 이슈가 있으면 거절한다.** 레드마인도 422 로 막지만 그 응답은 **본문이
    비어 있다**(실측 2026-09-20) — 사유를 여기서 만든다. [주의] **대신 떼어 주지 않는다.**"""
    s = VerSender(versions=("쓰는 것",), issue_count=17)
    out = RM.delete_version("쓰는 것", project="ns", confirm=True, sender=s)
    check("[중요] 건수를 말한다", out.get("issue_count") == 17 and "17건" in out.get("error", ""),
          str(out))
    check("  어느 이슈인지 표본을 준다", len(out.get("sample_issue_ids") or []) == 10, str(out))
    check("🔴 승인했어도 DELETE 가 안 나간다", not _dels(s), str(_dels(s)))


def test_delete_version_unknown_count_is_not_zero():
    """🔴 **미확인은 통과가 아니다** — 못 센 것을 0 으로 접으면 「붙은 게 없다」로 읽혀 지운다."""
    class NoCount(VerSender):
        def __call__(self, method, url, payload=None):
            if "/issues.json?" in url:
                raise OSError("네트워크")
            return super().__call__(method, url, payload)

    s = NoCount(versions=("버릴 것",))
    out = RM.delete_version("버릴 것", project="ns", confirm=True, sender=s)
    check("[중요] 세지 못하면 거절한다", "세지 못했다" in out.get("error", ""), str(out))
    check("🔴 DELETE 가 안 나간다", not _dels(s), str(_dels(s)))


def test_delete_version_exact_match_only():
    """[주의] 지우는 자리에서 부분 일치를 허용하면 「마일스톤 1」을 지우려다 「마일스톤 10」을 지운다."""
    s = VerSender(versions=("마일스톤 10 — 나중",))
    out = RM.delete_version("마일스톤 1", project="ns", confirm=True, sender=s)
    check("부분 일치로 안 잡힌다", "없다" in out.get("error", ""), str(out))
    check("  있는 이름을 알려 준다", out.get("available") == ["마일스톤 10 — 나중"], str(out))
    check("🔴 DELETE 가 안 나간다", not _dels(s), str(_dels(s)))


def test_delete_version_empty_422_still_says_something():
    """[주의] 실측: 붙은 이슈가 있을 때의 422 는 **본문이 비어 있다.** 세는 사이에 누가
    붙이면(경합) 여기로 오는데, 그때도 빈 사유를 내보내지 않는다."""
    import urllib.error
    import io

    class Race(VerSender):
        def __call__(self, method, url, payload=None):
            if "/versions/" in url and method == "DELETE":
                raise urllib.error.HTTPError(url, 422, "", {}, io.BytesIO(b""))
            return super().__call__(method, url, payload)

    out = RM.delete_version("버릴 것", project="ns", confirm=True,
                            sender=Race(versions=("버릴 것",), issue_count=0))
    check("코드를 유지한다", "422" in out.get("error", ""), str(out))
    check("[중요] 빈 본문에도 사유를 만든다", "이슈가 붙었다" in out.get("error", ""), str(out))


# ── 이슈 관계(blocks) — `#982` Wayfinder 지도 ───────────────────────────────
# 🔴 방향을 못박는다: `create_relation(A, B)` = A 가 B 를 막는다.

class RelSender:
    """관계 엔드포인트만 답하는 가짜 전송. `boom` 을 주면 그 메서드에서 예외를 던진다."""

    def __init__(self, relations=None, boom=None, boom_method=None):
        self.calls: list = []
        self.relations = relations if relations is not None else []
        self.boom = boom
        self.boom_method = boom_method

    def __call__(self, method, url, payload=None):
        self.calls.append((method, url, payload))
        if self.boom is not None and (self.boom_method in (None, method)):
            raise self.boom
        m = re.search(r"/issues/(\d+)/relations\.json$", url)
        if m and method == "POST":
            rel = payload["relation"]
            return {"relation": {"id": 501, "issue_id": int(m[1]),
                                 "issue_to_id": rel["issue_to_id"],
                                 "relation_type": rel["relation_type"], "delay": None}}
        if m and method == "GET":
            return {"relations": self.relations}
        if re.search(r"/relations/\d+\.json$", url) and method == "DELETE":
            return {}
        return {}


def _http_error(url, code, body: bytes):
    import io
    import urllib.error
    return urllib.error.HTTPError(url, code, "err", {}, io.BytesIO(body))


def test_create_relation_payload_and_url():
    s = RelSender()
    out = RM.create_relation(10, 20, key="SECRETKEY", url="http://rm.test", sender=s)
    check("관계 생성 성공", out.get("ok") is True, str(out))
    check("POST 한 번", len(s.calls) == 1 and s.calls[0][0] == "POST", str(s.calls))
    _m, url, payload = s.calls[0]
    check("🔴 막는 쪽(첫 인자)의 relations.json 으로 간다",
          url == "http://rm.test/issues/10/relations.json", url)
    check("페이로드 모양", payload == {"relation": {"issue_to_id": 20, "relation_type": "blocks"}},
          str(payload))
    rel = out.get("relation") or {}
    check("네 필드만 돌려준다", set(rel) == {"id", "issue_id", "issue_to_id", "relation_type"},
          str(rel))
    check("🔴 방향: issue_id=10 이 issue_to_id=20 을 막는다",
          rel.get("issue_id") == 10 and rel.get("issue_to_id") == 20
          and rel.get("relation_type") == "blocks" and rel.get("id") == 501, str(rel))
    check("[중요] 키 값이 결과에 없다", "SECRETKEY" not in repr(out), repr(out))
    s2 = RelSender()
    out2 = RM.create_relation(10, 20, relation_type="precedes", url="http://rm.test", sender=s2)
    check("precedes 도 허용", out2.get("ok") is True
          and s2.calls[0][2]["relation"]["relation_type"] == "precedes", str(s2.calls))
    s3 = RelSender()
    out3 = RM.create_relation("10", "20", relation_type="relates", sender=s3)
    check("숫자 문자열 번호는 정수로 싣는다", out3.get("ok") is True
          and s3.calls[0][2]["relation"]["issue_to_id"] == 20, str(s3.calls))


def test_create_relation_rejects_bad_input_without_request():
    cases = (
        ((10, 20), {"relation_type": "duplicates"}, "relation_type"),
        ((10, 20), {"relation_type": "blocked"}, "relation_type"),
        ((10, 10), {}, "자기 자신"),
        ((0, 20), {}, "이슈 번호가 아니다"),
        ((-3, 20), {}, "이슈 번호가 아니다"),
        ((10, None), {}, "이슈 번호가 아니다"),
        (("열", 20), {}, "이슈 번호가 아니다"),
        ((10, 2.5), {}, "이슈 번호가 아니다"),
        ((True, 20), {}, "이슈 번호가 아니다"),
    )
    for args, kw, needle in cases:
        s = RelSender()
        out = RM.create_relation(*args, sender=s, **kw)
        check(f"거절 {args} {kw}", out.get("ok") is False and needle in out.get("error", ""),
              str(out))
        check(f"🔴 거절되면 요청 0회 {args} {kw}", not s.calls, str(s.calls))


def test_create_relation_422_carries_errors():
    body = '{"errors":["관련 일감 은(는) 이미 존재합니다","순환 관계"]}'.encode("utf-8")
    s = RelSender(boom=_http_error("http://rm.test/x", 422, body))
    out = RM.create_relation(10, 20, key="SECRETKEY", sender=s)
    err = out.get("error", "")
    check("422 는 ok False", out.get("ok") is False, str(out))
    check("HTTP 422 를 말한다", "HTTP 422" in err, err)
    check("[중요] 레드마인 errors 가 실린다", "이미 존재" in err and "순환" in err, err)
    check("[중요] 키 값이 오류에 없다", "SECRETKEY" not in repr(out), repr(out))
    s2 = RelSender(boom=_http_error("http://rm.test/x", 422, b""))
    out2 = RM.create_relation(10, 20, sender=s2)
    check("빈 422 본문에도 사유를 만든다", "HTTP 422" in out2.get("error", "")
          and "거절" in out2.get("error", ""), str(out2))
    s3 = RelSender(boom=OSError("연결 끊김"))
    out3 = RM.create_relation(10, 20, sender=s3)
    check("네트워크 예외도 던지지 않고 사유로", out3.get("ok") is False
          and "OSError" in out3.get("error", ""), str(out3))


def test_create_relation_missing_key_is_loud():
    import os
    old = os.environ.pop("AX_REDMINE_API_KEY", None)
    saved = RM.api_key
    RM.api_key = lambda **_k: ""
    try:
        out = RM.create_relation(10, 20, url="http://127.0.0.1:9")
        check("키가 없으면 ok False + 사유", out.get("ok") is False
              and "API 키" in out.get("error", ""), str(out))
        lst = RM.list_relations(10, url="http://127.0.0.1:9")
        check("조회도 키가 없으면 사유", "API 키" in lst.get("error", ""), str(lst))
        dl = RM.delete_relation(5, url="http://127.0.0.1:9")
        check("삭제도 키가 없으면 사유", dl.get("ok") is False and "API 키" in dl.get("error", ""),
              str(dl))
    finally:
        RM.api_key = saved
        if old is not None:
            os.environ["AX_REDMINE_API_KEY"] = old


MIXED_RELATIONS = [
    {"id": 1, "issue_id": 5, "issue_to_id": 10, "relation_type": "blocks", "delay": None},
    {"id": 2, "issue_id": 3, "issue_to_id": 10, "relation_type": "blocks", "delay": None},
    {"id": 3, "issue_id": 10, "issue_to_id": 30, "relation_type": "blocks", "delay": None},
    {"id": 4, "issue_id": 10, "issue_to_id": 7, "relation_type": "relates", "delay": None},
    {"id": 5, "issue_id": 8, "issue_to_id": 10, "relation_type": "precedes", "delay": 0},
    {"id": 6, "issue_id": 5, "issue_to_id": 10, "relation_type": "blocks", "delay": None},
    {"id": 7, "issue_id": 10, "issue_to_id": 12, "relation_type": "blocks", "delay": None},
]


def test_list_relations_parses():
    s = RelSender(relations=MIXED_RELATIONS)
    out = RM.list_relations(10, url="http://rm.test", sender=s)
    check("GET 한 번 · 그 이슈 경로", s.calls == [("GET", "http://rm.test/issues/10/relations.json",
                                                    None)], str(s.calls))
    rels = out.get("relations") or []
    check("전부 돌려준다", len(rels) == len(MIXED_RELATIONS), str(out))
    check("네 필드로 줄인다 (delay 를 흘리지 않는다)",
          all(set(r) == {"id", "issue_id", "issue_to_id", "relation_type"} for r in rels),
          str(rels[:1]))
    check("값을 보존한다", rels[0] == {"id": 1, "issue_id": 5, "issue_to_id": 10,
                                       "relation_type": "blocks"}, str(rels[0]))
    empty = RM.list_relations(10, sender=RelSender(relations=[]))
    check("관계가 없으면 빈 목록", empty == {"relations": []}, str(empty))
    bad = RM.list_relations("x", sender=RelSender())
    check("번호가 아니면 사유", "이슈 번호" in bad.get("error", ""), str(bad))


def test_list_relations_404_and_failures():
    s = RelSender(boom=_http_error("http://rm.test/x", 404, b""))
    out = RM.list_relations(77, sender=s)
    check("404 는 「#N 없음 (404)」", out == {"error": "#77 없음 (404)"}, str(out))
    s2 = RelSender(boom=_http_error("http://rm.test/x", 500, b"boom"))
    out2 = RM.list_relations(77, sender=s2)
    check("그 밖의 HTTP 실패는 코드를 말한다", "HTTP 500" in out2.get("error", ""), str(out2))

    class Odd(RelSender):
        def __call__(self, method, url, payload=None):
            self.calls.append((method, url, payload))
            return {"nope": 1}
    out3 = RM.list_relations(77, sender=Odd())
    check("[중요] 목록이 없는 응답을 빈 목록으로 접지 않는다", "error" in out3, str(out3))


def test_delete_relation():
    s = RelSender()
    out = RM.delete_relation(501, url="http://rm.test", sender=s)
    check("삭제 성공", out == {"ok": True}, str(out))
    check("관계 경로로 DELETE", s.calls == [("DELETE", "http://rm.test/relations/501.json", None)],
          str(s.calls))
    s2 = RelSender(boom=_http_error("http://rm.test/x", 404, b""))
    out2 = RM.delete_relation(501, sender=s2)
    check("없는 관계는 ok False + 404", out2.get("ok") is False
          and "HTTP 404" in out2.get("error", ""), str(out2))
    s3 = RelSender()
    out3 = RM.delete_relation(0, sender=s3)
    check("번호가 아니면 요청 없이 거절", out3.get("ok") is False and not s3.calls, str(out3))


def test_blocked_by_and_blocks_of():
    check("🔴 10 을 막는 것: 3·5 (blocks 만 · 중복 제거 · 정렬)",
          RM.blocked_by(MIXED_RELATIONS, 10) == [3, 5], str(RM.blocked_by(MIXED_RELATIONS, 10)))
    check("🔴 10 이 막는 것: 12·30",
          RM.blocks_of(MIXED_RELATIONS, 10) == [12, 30], str(RM.blocks_of(MIXED_RELATIONS, 10)))
    check("관계 생성 결과와 같은 방향으로 읽힌다 — create(10,20) 이면 20 은 10 에 막힌다",
          RM.blocked_by([RM.create_relation(10, 20, sender=RelSender())["relation"]], 20) == [10])
    check("반대편에서 보면 30 을 막는 것은 10",
          RM.blocked_by(MIXED_RELATIONS, 30) == [10], str(RM.blocked_by(MIXED_RELATIONS, 30)))
    check("relates·precedes 는 막음이 아니다", RM.blocked_by(MIXED_RELATIONS, 7) == []
          and RM.blocks_of(MIXED_RELATIONS, 8) == [])
    check("빈 입력·None 안전", RM.blocked_by([], 10) == [] and RM.blocks_of(None, 10) == [])
    check("문자열 번호도 같은 판정", RM.blocked_by(MIXED_RELATIONS, "10") == [3, 5])


_REAL_API_KEY = RM.api_key


def _test_api_key(*, reader=None) -> str:
    """`#965` — 기본 조회(컨테이너 DB `docker exec psql`, 회당 ~100ms × 약 70회)를 가짜 키로 막는다.

    `sender` 대역을 준 호출도 `key or api_key()` 가 먼저 돌아 실 컨테이너를 두드렸다. 리더를 주입한
    호출(`test_api_key_never_returned_from_logs`)은 실제 함수 그대로 간다 — 그 계약을 재는 자리다.
    """
    if reader is not None:
        return _REAL_API_KEY(reader=reader)
    return "test-key"


class AttachSender:
    """`#1352` — 첨부 업로드·목록·내용을 흉내 내는 가짜 전송."""

    def __init__(self, upload_fail=False, put_drops=False, token="tok1"):
        self.calls: list = []
        self.attachments: list = [{"id": 7, "filename": "old.md", "filesize": 3,
                                   "content_url": "http://rm/attachments/download/7/old.md"}]
        self.files = {"http://rm/attachments/download/7/old.md": b"old"}
        self.pending: dict = {}
        self.upload_fail, self.put_drops, self.token = upload_fail, put_drops, token

    def __call__(self, method, url, payload=None):
        self.calls.append((method, url, payload))
        if "/uploads.json" in url:
            if self.upload_fail:
                raise OSError("업로드 끊김")
            self.pending[self.token] = payload
            return ('{"upload": {"token": "%s"}}' % self.token).encode()
        if url.endswith("include=attachments"):
            return {"issue": {"id": 5, "attachments": list(self.attachments)}}
        if method == "PUT" and re.search(r"/issues/5\.json$", url):
            if not self.put_drops:
                for u in payload["issue"].get("uploads", []):
                    data = self.pending[u["token"]]
                    aid = 100 + len(self.attachments)
                    cu = f"http://rm/attachments/download/{aid}/{u['filename']}"
                    self.attachments.append({"id": aid, "filename": u["filename"],
                                             "filesize": len(data), "content_url": cu})
                    self.files[cu] = data
            return {}
        if url in self.files:
            return self.files[url]
        raise AssertionError(f"예상 밖 호출 {method} {url}")


def test_attach_file_uploads_then_puts_and_verifies():
    s = AttachSender()
    out = RM.attach_file(5, "이전골-2026-12-20.md", "본문\r\n한글", notes="옛 기획", url="http://rm", sender=s)
    check("첨부 ok", out.get("ok") is True, str(out))
    methods = [(m, u.split("/")[-1]) for m, u, _ in s.calls]
    up = [i for i, (m, u) in enumerate(methods) if u.startswith("uploads.json")]
    put = [i for i, (m, u) in enumerate(methods) if m == "PUT"]
    check("업로드가 PUT 보다 먼저", up and put and up[0] < put[0], str(methods))
    body = s.calls[up[0]][2]
    check("업로드 본문 = UTF-8 바이트 그대로(CRLF 유지)", body == "본문\r\n한글".encode("utf-8"))
    check("업로드 파일 이름이 주소에 인코딩", "filename=%EC%9D%B4" in s.calls[up[0]][1])
    issue = s.calls[put[0]][2]["issue"]
    check("PUT uploads 토큰·이름", issue["uploads"][0]["token"] == "tok1"
          and issue["uploads"][0]["filename"] == "이전골-2026-12-20.md")
    check("PUT 노트", issue.get("notes") == "옛 기획")
    check("크기 = 바이트 수", out.get("filesize") == len("본문\r\n한글".encode("utf-8")))
    got = RM.read_attachment(out["content_url"], sender=s)
    check("되읽기 = 원문", got.get("ok") and got["content"] == "본문\r\n한글".encode("utf-8"), str(got))


def test_attach_file_upload_failure_puts_nothing():
    s = AttachSender(upload_fail=True)
    out = RM.attach_file(5, "a.md", "x", url="http://rm", sender=s)
    check("업로드 실패는 ok False", out.get("ok") is False and out.get("step") == "업로드", str(out))
    check("업로드 실패면 PUT 0", not any(m == "PUT" for m, _, _ in s.calls))


def test_attach_file_put_not_reflected_is_failure():
    s = AttachSender(put_drops=True)
    out = RM.attach_file(5, "a.md", "x", url="http://rm", sender=s)
    check("PUT 뒤 첨부가 안 보이면 실패", out.get("ok") is False and out.get("step") == "첨부 확인", str(out))


def test_attach_file_bad_input_sends_nothing():
    s = AttachSender()
    for args in ((5, "", "x"), (5, "a/b.md", "x"), ("x", "a.md", "x")):
        out = RM.attach_file(*args, url="http://rm", sender=s)
        check(f"입력 거절 {args!r}", out.get("ok") is False and out.get("step") == "입력", str(out))
    check("입력 거절은 호출 0", s.calls == [], str(s.calls))


def test_list_and_read_attachments():
    s = AttachSender()
    lst = RM.list_attachments(5, url="http://rm", sender=s)
    check("목록", lst.get("ok") and lst["attachments"][0]["filename"] == "old.md", str(lst))
    check("주소 아닌 것은 읽지 않음", RM.read_attachment("/etc/passwd", sender=s).get("ok") is False)


def main() -> int:
    RM.api_key = _test_api_key
    for fn in (test_updates_notes_only, test_status_name_resolved_dynamically,
               test_unknown_status_keeps_notes_and_says_so, test_default_status_names_are_ours,
               test_nothing_to_change, test_bad_issue_id,
               test_http_failure_is_reported_not_raised, test_missing_key_is_loud,
               test_api_key_never_returned_from_logs,
               test_update_priority_resolved,
               test_update_unknown_priority_keeps_notes_and_says_so,
               test_update_unknown_priority_alone_is_nothing_to_change,
               test_update_unknown_status_alone_is_nothing_to_change,
               test_update_clear_parent,
               test_update_clear_parent_with_parent_is_refused,
               test_update_zero_parent_is_not_clear,
               test_update_subject_trimmed_and_limited,
               test_update_description_replaces_body,
               test_update_omitted_new_fields_payload_unchanged,
               test_create_stamps_version_and_parent,
               test_create_unknown_version_is_skipped_loudly,
               test_create_bad_parent_is_skipped_loudly,
               test_update_can_stamp_without_notes,
               test_update_version_needs_right_project,
               test_update_ignored_parent_status_is_not_success,
               test_update_every_field_is_verified,
               test_update_description_crlf_is_not_a_mismatch,
               test_update_clear_parent_readback_shapes,
               test_update_readback_errors_are_not_success,
               test_create_version_posts_to_that_project,
               test_create_version_does_not_duplicate,
               test_create_version_partial_name_is_not_a_duplicate,
               test_create_version_bad_input_is_loud,
               test_create_version_description_limit_is_measured,
               test_http_error_carries_redmine_reason,
               test_meta_versions_follow_the_project,
               test_update_version_renames_by_exact_name,
               test_update_version_refuses_partial_match,
               test_update_version_refuses_name_clash,
               test_update_version_none_keeps_empty_clears,
               test_update_version_gates_are_the_same_as_create,
               test_delete_version_needs_confirm,
               test_delete_version_refuses_when_issues_attached,
               test_delete_version_unknown_count_is_not_zero,
               test_delete_version_exact_match_only,
               test_delete_version_empty_422_still_says_something,
               test_create_relation_payload_and_url,
               test_create_relation_rejects_bad_input_without_request,
               test_create_relation_422_carries_errors,
               test_create_relation_missing_key_is_loud,
               test_list_relations_parses,
               test_list_relations_404_and_failures,
               test_delete_relation,
               test_blocked_by_and_blocks_of,
               test_attach_file_uploads_then_puts_and_verifies,
               test_attach_file_upload_failure_puts_nothing,
               test_attach_file_put_not_reflected_is_failure,
               test_attach_file_bad_input_sends_nothing,
               test_list_and_read_attachments):
        fn()
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_redmine: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
