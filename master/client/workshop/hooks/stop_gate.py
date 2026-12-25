"""Stop 훅 — 일감 진행 중에 정당한 사유 없이 턴을 끝내면 막는다 (`#1040` ②).

## 왜

#1039 (11-28 00:27): `plan_start` 가 `resume` 을 줬는데 지휘자가 「재개했습니다」라고 답하고 아무것도 하지 않고
턴을 끝냈다. 판정을 따를지는 모델이 골랐고, 멈추는 쪽을 막는 장치가 없었다.

## 계약

- 입력: Claude Code·Codex 공통 `Stop` JSON — `session_id`·`stop_hook_active`·`cwd`(Codex 0.172.0
  `stop.command.input` 실측).
- 판정은 **서버 한 곳**이다: 8101 `POST /api/v1/interview/stop`(`master/interview_ledger.stop_check`). 막는 조건은
  일감 잠금 활성 + 판정 resume/next + 정당 사유(답 대기 질문 · 판정 stop · 사용자 멈춤 지시) 없음.
- 막을 때: stdout `{"decision": "block", "reason": …}` (두 CLI 공통 출력 형식). reason 은 **사실만** —
  자동 경로 글의 명령형은 주입으로 거부된다(CLAUDE.md). 무엇을 할지는 `ax-plan` 스킬이 말한다.
- [중요] **fail-open** — 마스터가 죽었거나 판정이 실패하면 막지 않는다(stderr 한 줄). 같은 세션 연속 차단은
  서버가 3회로 끊는다(무한 반복 방지).
- 워커에는 배달하지 않는다 — 사람이 없는 경로에서 Stop 을 막으면 안 된다.
- [중요] **그 일감을 바꾼 세션만 막는다** — 마스터의 훅은 사용자 설정이라 모든 세션에 걸린다. 서버가 block 을
  줘도 이 세션의 대화 기록(`transcript_path`)에 그 일감 번호를 `issue_id` 로 넣어 **바꾸는 도구**
  (`MUTATING_TOOLS`)를 부른 기록이 없으면 막지 않는다(`#1434`). 조회 도구의 호출, 도구 출력, 사람·모델의 글에
  번호가 있는 것만으로는 막지 않는다. Claude(`message.content[].tool_use`)와 Codex(`event_msg` ·
  `item_completed` · `McpToolCall`) 기록을 모두 읽는다. 기록을 못 읽거나 줄이 깨졌으면 그 부분은 없는 것으로
  본다(fail-open).
"""
import json
import sys
from pathlib import Path

HTTP_TIMEOUT_SEC = 15
sys.path.insert(0, str(Path(__file__).resolve().parent))

from prompt_ledger import _args, _load_client, post       # noqa: E402 — 같은 배선(클라 찾기·--root)을 쓴다


# 일감을 바꾸는 도구 — 이름 끝의 `_tool` 은 있어도 없어도 같다(마스터 ax-projects · 요청자 ax-client)
MUTATING_TOOLS = frozenset({
    "issue_start", "issue_finish", "plan_propose", "plan_set", "plan_autonomy", "plan_transition",
    "check_result", "interview_ask", "interview_answer", "interview_step", "interview_spec"})


def _base_tool_name(name) -> str:
    """`mcp__ax-projects__plan_transition_tool` · `plan_transition` → `plan_transition`."""
    base = str(name or "").rsplit("__", 1)[-1]
    return base[:-len("_tool")] if base.endswith("_tool") else base


def _same_issue(args, issue_id: int) -> bool:
    """도구 인자의 `issue_id` 가 그 일감인가. 인자가 JSON 문자열이면 풀어서 본다."""
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            return False
    if not isinstance(args, dict):
        return False
    v = args.get("issue_id")
    if isinstance(v, bool):
        return False
    if isinstance(v, int):
        return v == issue_id
    if isinstance(v, str) and v.strip().isdigit():
        return int(v.strip()) == issue_id
    return False


def _mutating_calls(rec):
    """대화 기록 한 줄에서 바꾸는 도구 호출의 인자를 낸다 — Claude tool_use · Codex McpToolCall."""
    if not isinstance(rec, dict):
        return
    msg = rec.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    if isinstance(content, list):                       # Claude
        for item in content:
            if (isinstance(item, dict) and item.get("type") == "tool_use"
                    and _base_tool_name(item.get("name")) in MUTATING_TOOLS):
                yield item.get("input")
    payload = rec.get("payload")
    if rec.get("type") == "event_msg" and isinstance(payload, dict) \
            and payload.get("type") == "item_completed":    # Codex
        item = payload.get("item")
        if (isinstance(item, dict) and item.get("type") == "McpToolCall"
                and _base_tool_name(item.get("tool")) in MUTATING_TOOLS):
            yield item.get("arguments")


def _session_touched(data: dict, issue_id) -> bool:
    """이 세션이 그 일감 번호를 issue_id 로 넣어 바꾸는 도구를 불렀나. 판정 못 하면 False(막지 않음)."""
    path = str(data.get("transcript_path") or "")
    if not path or issue_id is None:
        return False
    try:
        want = int(issue_id)
    except (TypeError, ValueError):
        return False
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except ValueError:                              # 깨진 줄은 없는 것으로 본다
            continue
        try:
            if any(_same_issue(args, want) for args in _mutating_calls(rec)):
                return True
        except Exception:                               # noqa: BLE001 — 그 줄만 건너뛴다(fail-open)
            continue
    return False


def _ack(client, root, data: dict, got, master: bool = False) -> None:
    """출력한 가드 실패 고지를 서버에 「보였다」로 돌려준다 — 실패하면 다음 Stop 에 다시 실린다 (R1121-56)."""
    ids = got.get("guard_notice_ids") if isinstance(got, dict) else None
    if not isinstance(ids, list) or not ids:
        return
    try:
        post(client, root, "/api/v1/interview/stop", {
            "session": str(data.get("session_id") or ""), "seen": [str(i) for i in ids]}, master=master)
    except Exception as e:                              # noqa: BLE001 — fail-open
        print(f"[멈춤 판정] 고지 표시 확인 실패 — 다음 Stop 에 다시 보인다: {type(e).__name__}", file=sys.stderr)


def main(argv=None, stdin=None) -> int:
    opts = _args(sys.argv[1:] if argv is None else argv)
    try:
        data = json.load(stdin or sys.stdin)
    except ValueError:
        return 0
    if opts.get("root"):
        root = Path(opts["root"]).expanduser()
    else:
        from hook_paths import checkout_root           # noqa: PLC0415
        root = checkout_root(data.get("cwd"))
    master = bool(opts.get("root"))                     # #1493 — --root 는 마스터 설치에만 붙는다
    try:
        client = _load_client(root)
        client.HTTP_TIMEOUT = HTTP_TIMEOUT_SEC
        got = post(client, root, "/api/v1/interview/stop", {
            "session": str(data.get("session_id") or ""), "stop_hook_active": bool(data.get("stop_hook_active"))},
            master=master)
    except Exception as e:                              # noqa: BLE001 — fail-open
        print(f"[멈춤 판정] 건너뜀 — {str(e).splitlines()[0][:160] if str(e) else type(e).__name__}",
              file=sys.stderr)
        return 0
    notice = str(got.get("guard_notice") or "") if isinstance(got, dict) else ""
    if (isinstance(got, dict) and got.get("block") and got.get("session_bound") is not True
            and not _session_touched(data, got.get("issue_id"))):
        print(f"[멈춤 판정] #{got.get('issue_id')} 을 다룬 기록이 이 세션에 없다 — 막지 않음", file=sys.stderr)
        if notice:                                      # R1121-45 — 막지 않아도 가드 실패 고지는 보인다
            print(json.dumps({"systemMessage": notice}), flush=True)
            _ack(client, root, data, got, master)
        return 0
    if isinstance(got, dict) and got.get("block"):
        # ensure_ascii — 윈도우 콘솔(CP949)에서 한글 print 가 죽지 않게 \u 로 내보낸다(JSON 으로는 같다)
        reason = str(got.get("reason") or "") + (f" · {notice}" if notice else "")
        print(json.dumps({"decision": "block", "reason": reason}), flush=True)
    elif notice:                                        # #1339 ④ — 가드가 판정 실패로 통과시킨 사실을 사람에게 보인다
        print(json.dumps({"systemMessage": notice}), flush=True)
    if notice:
        _ack(client, root, data, got, master)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
