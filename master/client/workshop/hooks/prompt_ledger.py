"""UserPromptSubmit 훅 — 사용자의 **실제 입력 원문**을 마스터 입력 장부에 적는다 (`#1040`).

## 왜 훅인가

인터뷰·플랜 기록 도구는 `user_answer` 를 받는데, 그 값은 지휘 모델이 채운다. #1037(11-27 22:15)에서
분류 질문에 답하지 않은 문장이 분류 승인으로 기록됐다. 모델이 쓰지 않는 기록 — 사람이 친 그 문장 — 이
있어야 서버가 「그 답이 질문 뒤 실제 입력인가」를 대조할 수 있다(`master.interview_ledger.assess_answer`).

## 계약

- `#1340` — 같은 스크립트를 PostToolUse(matcher AskUserQuestion)에도 건다. 선택지 창에서 고른 글을
  `kind: choice` 로 같은 장부에 적고 입력 ID 를 넘긴다(모델이 쓰지 않는 기록 — #1037 과 같은 등급).

- 입력: Claude Code·Codex 공통 `UserPromptSubmit` JSON — `prompt`·`session_id`·`cwd`(Codex 0.172.0 스키마
  `user-prompt-submit.command.input` 실측).
- 경로: 배달된 클라(`client_mcp.queue_api`) → 8101 `POST /api/v1/interview/prompt`(프로젝트 태그는 클라가 붙인다).
- [중요] **세션을 막지 않는다(fail-open)** — 마스터가 죽어도 사용자의 입력은 그대로 모델에 간다. 실패는
  stderr 한 줄. 관문이 켜진 프로젝트에서는 장부가 비어 기록이 거절되므로 실패가 조용히 묻히지 않는다.
- 성공하면 모델 컨텍스트에 현재 턴의 입력 장부 ID만 전달한다. 사용자 원문은 장부에 남긴다.
- 마스터 자신은 배달된 `.ax/lib` 이 없다 → `--root`(ax-client 설정 디렉토리)를 받고 저장소의 클라를 쓴다.
- `#1493` — `--root` 는 마스터 설치에만 붙는다. 그때 요청에 `master: true` 를 실어 서버가 마운트와 무관하게
  AXCluster 장부에 적게 하고, 적지 못한 까닭을 `additionalContext` 에 사실 한 줄로 보인다. 배달된 훅은 종전 그대로다.
- `#1072` 리뷰 큐 인증 대기 — 상태 파일(`review_queue.AUTH_HOLD_DEFAULT` 와 같은 자리)이 있으면 사실 한 줄을
  같은 `additionalContext` 에 덧붙인다. 그 파일은 리뷰 큐가 도는 마스터에만 생기므로 워커·`.33` 에서는 출력이 없다.
  [중요] 자동 경로 글이라 **사실만** 싣는다 — 명령형을 쓰면 세션이 주입으로 거부한다(리포트 60).
  읽기 실패·깨진 파일은 조용히 건너뛴다(fail-open).
"""
import json
import os
import sys
from pathlib import Path

# `master/context_synth/review_queue.py` 의 AUTH_HOLD_ENV·AUTH_HOLD_DEFAULT 와 같은 값이다 — 이 훅은 배달되는
# 단독 스크립트라 master 를 import 하지 않는다(test_prompt_ledger_hook 이 두 값이 같은지 대조한다).
AUTH_HOLD_ENV = "AX_REVIEW_AUTH_HOLD"
AUTH_HOLD_DEFAULT = Path.home() / ".cache" / "ax-review-queue" / "auth_hold.json"
_REVIEWER_LABEL = {"agy": "Antigravity(agy)", "codex": "Codex"}


def _hhmm(stamp) -> str:
    text = str(stamp or "")
    return text[11:16] if len(text) >= 16 else text


def auth_notice() -> str:
    """리뷰 큐 인증 대기 사실 한 줄. 없거나 못 읽으면 빈 문자열."""
    try:
        path = Path(os.environ.get(AUTH_HOLD_ENV) or AUTH_HOLD_DEFAULT)
        data = json.loads(path.read_text(encoding="utf-8"))
        rows = data.get("reviewers") if isinstance(data, dict) else None
        if not isinstance(rows, dict) or not rows:
            return ""
        parts = []
        for name, row in sorted(rows.items()):
            row = row if isinstance(row, dict) else {}
            parts.append(f"{_REVIEWER_LABEL.get(name, name)} 인증 만료 — 대기 {int(row.get('waiting') or 0)}건 · "
                         f"첫 관측 {_hhmm(row.get('first_at'))} · 마지막 {_hhmm(row.get('last_at'))}")
        return "AX 리뷰 큐 상태: " + " / ".join(parts)
    except (OSError, ValueError, TypeError, AttributeError):
        return ""

HTTP_TIMEOUT_SEC = 5
# 이 파일은 <저장소>/master/client/workshop/hooks/ 에 있다 → parents[4] 가 저장소 루트(`#1049` — parents[3] 은 master/ 였다)
REPO_CLIENT = Path(__file__).resolve().parents[4] / "client" / "runtime"


def _args(argv: list[str]) -> dict:
    out = {}
    it = iter(argv)
    for a in it:
        if a in ("--root", "--source"):
            out[a[2:]] = next(it, "")
    return out


def _load_client(root: Path):
    lib = root / ".ax" / "lib"
    if (lib / "axmaster" / "clientside" / "client_mcp.py").is_file():
        sys.path.insert(0, str(lib))
        from axmaster.clientside import client_mcp     # noqa: PLC0415
        return client_mcp
    if (REPO_CLIENT / "client_mcp.py").is_file():
        sys.path.insert(0, str(REPO_CLIENT))
        import client_mcp                              # noqa: PLC0415
        return client_mcp
    raise RuntimeError(f"클라가 없다 ({lib} · {REPO_CLIENT})")


def post(client, root: Path, path: str, payload: dict, *, master: bool):
    """8101 호출 — 마스터 세션이면 `master` 를 싣는다(#1493).

    이 훅은 저장소 파일이라 마감 직후 재기동 전에는 그 칸을 모르는 옛 서버(422)를 만난다 — 그때만 빼고 다시 보낸다.
    """
    api = client.queue_api(root)
    if not master:
        return api("POST", path, payload)
    try:
        return api("POST", path, {**payload, "master": True})
    except Exception as e:                              # noqa: BLE001
        if "→ 422" not in str(e):
            raise
        return api("POST", path, payload)


def choice_text(data: dict) -> str:
    """선택지 창(AskUserQuestion) PostToolUse 입력에서 사람이 고른 글을 꺼낸다(#1340).

    실측(2026-12-20): tool_response.answers = {질문 글: 고른 보기 글}, 복수 선택은 "A, B" 한 글이다.
    질문이 하나면 그 답 글, 둘 이상이면 "질문 → 답" 줄을 잇는다. 다른 도구·답 없음은 빈 문자열.
    """
    if data.get("tool_name") != "AskUserQuestion":
        return ""
    answers = None
    for part in ("tool_response", "tool_input"):
        got = data.get(part)
        if isinstance(got, dict) and isinstance(got.get("answers"), dict):
            answers = got["answers"]
            break
    if not answers:
        return ""
    rows = [(str(q), a) for q, a in answers.items() if isinstance(a, str) and a.strip()]
    if len(rows) == 1:
        return rows[0][1]
    return "\n".join(f"{q} → {a}" for q, a in rows)


def main(argv=None, stdin=None) -> int:
    opts = _args(sys.argv[1:] if argv is None else argv)
    try:
        data = json.load(stdin or sys.stdin)
    except ValueError:
        return 0
    event = data.get("hook_event_name") if isinstance(data, dict) else None
    choice = event == "PostToolUse"
    text = choice_text(data) if choice else data.get("prompt")
    if not isinstance(text, str) or not text.strip():
        return 0
    if opts.get("root"):
        root = Path(opts["root"]).expanduser()
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from hook_paths import checkout_root           # noqa: PLC0415
        root = checkout_root(data.get("cwd"))
    lines = []
    master = bool(opts.get("root"))

    def failed(head: str, why: str) -> None:
        print(f"[입력 장부] {head} — {why}", file=sys.stderr)
        if master:                                      # #1493 — stderr 는 세션에 보이지 않는다
            lines.append(f"AX 입력 장부: {head} — {why}")

    try:
        client = _load_client(root)
        client.HTTP_TIMEOUT = HTTP_TIMEOUT_SEC
        got = post(client, root, "/api/v1/interview/prompt", {
            "text": text, "session": str(data.get("session_id") or ""),
            "source": opts.get("source") or "claude", **({"kind": "choice"} if choice else {})}, master=master)
        if isinstance(got, dict) and got.get("ok"):
            prompt_id = got.get("id")
            if isinstance(prompt_id, str) and prompt_id and data.get("session_id"):
                lines.append(f"AX interview prompt_id for this {'choice' if choice else 'user turn'}: {prompt_id}")
            if got.get("mounted_why"):
                failed("마운트된 프로젝트 장부에는 기록 안 됨", str(got["mounted_why"])[:160])
        else:
            why = got.get("why") or got.get("status") if isinstance(got, dict) else got
            failed("기록 안 됨", str(why)[:160])
    except Exception as e:                              # noqa: BLE001 — fail-open
        failed("건너뜀" if not master else "기록 안 됨", str(e).splitlines()[0][:160] if str(e) else type(e).__name__)
    notice = "" if choice else auth_notice()
    if notice:
        lines.append(notice)
    if lines:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PostToolUse" if choice else "UserPromptSubmit",
            "additionalContext": "\n".join(lines),
        }}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
