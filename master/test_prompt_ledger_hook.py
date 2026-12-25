"""입력 장부 훅(`#1040` T2)·멈춤 판정 훅(T5) — [중요] **원문을 8101 로 보내는가, 서버가 막으라 할 때만 막는가,
실패해도 세션을 막지 않는가.**

가짜 클라(`.ax/lib/axmaster/clientside/client_mcp.py`)를 임시 체크아웃에 심어 돌린다 — 실 마스터를 부르지 않는다.
실행: .venv/bin/python master/test_prompt_ledger_hook.py
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HOOKS = Path(__file__).resolve().parent / "client" / "workshop" / "hooks"
HOOK = HOOKS / "prompt_ledger.py"
STOP = HOOKS / "stop_gate.py"
PASS = FAIL = 0

FAKE = '''
import json, os
from pathlib import Path
HTTP_TIMEOUT = 30
def queue_api(root):
    def api(method, path, payload=None):
        if isinstance(payload, dict) and "seen" in payload:     # 표시 확인 호출은 따로 남긴다(#1343)
            Path(os.environ["CALLS"] + ".seen").write_text(json.dumps(payload, ensure_ascii=False))
            if os.environ.get("FAKE_MODE") == "seen_fail":
                raise RuntimeError("down")
            return {"ok": True, "block": False, "seen": len(payload["seen"])}
        Path(os.environ["CALLS"]).write_text(json.dumps({"method": method, "path": path, "payload": payload,
                                                         "timeout": HTTP_TIMEOUT}, ensure_ascii=False))
        mode = os.environ.get("FAKE_MODE", "ok")
        if mode == "raise":
            raise RuntimeError("[미연결] 마스터에 닿지 않는다")
        if mode == "old" and "master" in payload:
            raise RuntimeError("[서버] POST x → 422: extra_forbidden")
        if mode == "partial":
            return {"ok": True, "id": "test-prompt", "mounted_why": "NS not_mounted"}
        if mode == "refuse":
            return {"ok": False, "status": "not_mounted"}
        if mode == "block":
            return {"ok": True, "block": True, "issue_id": 1039, "reason": "[AX 멈춤 판정] #1039 판정 resume"}
        if mode == "block_notice":
            return {"ok": True, "block": True, "issue_id": 1039, "reason": "#1039 판정 resume",
                    "guard_notice": "[AX 가드] 판정 실패 1건", "guard_notice_ids": ["g1"]}
        if mode in ("notice", "seen_fail"):
            return {"ok": True, "block": False, "guard_notice": "[AX 가드] 판정 실패 1건", "guard_notice_ids": ["g1"]}
        if mode == "session_bound":
            return {"ok": True, "block": True, "issue_id": 1050, "session_bound": True,
                    "reason": "#1050 같은 세션의 미처리 답변"}
        return {"ok": True, "id": "test-prompt"} if path.endswith("/prompt") else {"ok": True}
    return api
'''


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print(f"  [실패] {name}" + (f" — {detail}" if detail else ""))


def run(root: Path, payload, mode: str = "ok", extra=(), hook: Path = HOOK,
        hold: Path | None = None, master: bool = True) -> tuple[subprocess.CompletedProcess, dict]:
    calls = root / "calls.json"
    calls.unlink(missing_ok=True)
    Path(str(calls) + ".seen").unlink(missing_ok=True)
    env = {"CALLS": str(calls), "FAKE_MODE": mode, "PATH": "/usr/bin:/bin", "PYTHONIOENCODING": "utf-8",
           # `#1072` 검사는 실제 홈의 인증 대기 파일을 읽지 않는다
           "AX_REVIEW_AUTH_HOLD": str(hold or (root / "no-auth-hold.json"))}
    where = ("--root", str(root)) if master else ()
    p = subprocess.run([sys.executable, "-I", str(hook), *where, *extra],
                       input=payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False),
                       capture_output=True, text=True, env=env, timeout=30)
    return p, (json.loads(calls.read_text(encoding="utf-8")) if calls.is_file() else {})


REPO_ROOT = Path(__file__).resolve().parent.parent


def t_repo_client_path(tmp: Path) -> None:
    """[중요] `#1049` — 배달 클라가 없는 루트(마스터)에서 **저장소 클라를 실제로 불러** 8101 까지 가는가.

    종전 검사는 rc 0(fail-open)만 봐서 저장소 경로 오류(parents[3])를 통과시켰다. 여기서는 진짜 저장소
    `client/runtime/client_mcp.py` 를 쓰고, 그 클라가 읽는 `.ax/config.json` 만 가짜 8101(로컬 HTTP)로 돌려
    **호출 기록**으로 판정한다.
    """
    import http.server
    import threading
    hits: list = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):                              # noqa: N802
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            hits.append((self.path, json.loads(body or b"{}"), self.headers.get("Authorization", "")))
            out = json.dumps({"ok": True, "block": False, "reason": "test"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        r = tmp / "master-root"
        (r / ".ax").mkdir(parents=True)
        port = srv.server_port                          # 실제 클라 설정과 같은 모양(master.host · services)
        (r / ".ax" / "config.json").write_text(json.dumps({"project": "AXCluster", "master": {
            "host": "127.0.0.1", "services": {"task_queue": port, "projects": port}}}), encoding="utf-8")
        (r / ".ax" / "token").write_text("t" * 40, encoding="utf-8")
        env = {"PATH": "/usr/bin:/bin", "PYTHONIOENCODING": "utf-8"}
        for hook, payload, path in (
                (HOOK, {"prompt": "저장소 클라 실호출", "session_id": "s-repo"}, "/api/v1/interview/prompt"),
                (STOP, {"session_id": "s-repo", "stop_hook_active": False}, "/api/v1/interview/stop")):
            before = len(hits)
            p = subprocess.run([sys.executable, "-I", str(hook), "--root", str(r), "--source", "claude"],
                               input=json.dumps(payload, ensure_ascii=False), capture_output=True, text=True,
                               env=env, timeout=30)
            got = hits[before:]
            check(f"[중요] #1049 {hook.name} — 저장소 클라로 가짜 8101 에 {path} 호출 기록",
                  p.returncode == 0 and len(got) == 1 and got[0][0].startswith(path)
                  and got[0][1].get("project") == "AXCluster" and got[0][2] == "Bearer " + "t" * 40,
                  f"rc={p.returncode} stderr={p.stderr[:200]} hits={got}")
    finally:
        srv.shutdown()


def t_auth_notice_1072(root: Path) -> None:
    """`#1072` — 리뷰 큐 인증 대기 파일이 있을 때만 사실 한 줄을 덧붙인다."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from master.context_synth import review_queue as Q             # noqa: PLC0415
    spec = __import__("importlib.util").util.spec_from_file_location("prompt_ledger_t", HOOK)
    mod = __import__("importlib.util").util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    check("#1072 훅의 상태 파일 자리 = 리뷰 큐의 자리", mod.AUTH_HOLD_ENV == Q.AUTH_HOLD_ENV
          and mod.AUTH_HOLD_DEFAULT == Q.AUTH_HOLD_DEFAULT, f"{mod.AUTH_HOLD_DEFAULT} {Q.AUTH_HOLD_DEFAULT}")
    hold = root / "auth_hold.json"
    hold.write_text(json.dumps({"reviewers": {"agy": {"first_at": "2026-11-29T16:49:02+09:00",
                                                      "last_at": "2026-11-29T17:00:00+09:00", "waiting": 2}}}),
                    encoding="utf-8")
    p, _ = run(root, {"prompt": "다음", "session_id": "s-2"}, hold=hold)
    ctx = json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"] if p.stdout.strip() else ""
    check("#1072 상태 파일 있음 → prompt_id 줄 유지 + 사실 한 줄",
          ctx.startswith("AX interview prompt_id for this user turn: test-prompt")
          and "Antigravity(agy) 인증 만료 — 대기 2건 · 첫 관측 16:49 · 마지막 17:00" in ctx, ctx)
    check("#1072 고지에 명령형 없음", not any(w in ctx for w in ("하세요", "하라", "해라", "please", "Please")), ctx)
    p, _ = run(root, {"prompt": "x"}, mode="raise", hold=hold)
    ctx = json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"] if p.stdout.strip() else ""
    check("#1072 장부 실패여도 고지는 싣는다(fail-open)", p.returncode == 0 and "AX 리뷰 큐 상태:" in ctx
          and "인증 만료" in ctx, p.stdout)
    hold.write_text("{깨짐", encoding="utf-8")
    p, _ = run(root, {"prompt": "다음", "session_id": "s-3"}, hold=hold)
    check("#1072 깨진 파일 → 종전 출력 그대로", json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"]
          == "AX interview prompt_id for this user turn: test-prompt", p.stdout)
    hold.write_text(json.dumps({"reviewers": {}}), encoding="utf-8")
    p, _ = run(root, {"prompt": "x"}, mode="raise", hold=hold)
    ctx = json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"] if p.stdout.strip() else ""
    check("#1072·#1493 대기 없음 + 장부 실패 → 까닭 한 줄만", ctx.startswith("AX 입력 장부: 기록 안 됨 — ")
          and "\n" not in ctx, p.stdout)


def t_master_1493(root: Path) -> None:
    """`#1493` — --root(마스터)만 master 칸을 싣고 까닭을 보인다. 배달된 훅은 종전 그대로다."""
    ask = {"prompt": "말", "session_id": "s-m", "cwd": str(root)}
    _, call = run(root, ask)
    check("[중요] #1493 마스터 훅은 master 를 싣는다", call.get("payload", {}).get("master") is True, str(call))
    p, _ = run(root, ask, mode="refuse")
    check("[중요] #1493 거절 까닭이 세션에 보인다",
          "AX 입력 장부: 기록 안 됨 — not_mounted" in json.loads(p.stdout or "{}").get(
              "hookSpecificOutput", {}).get("additionalContext", ""), p.stdout + p.stderr)
    p, _ = run(root, ask, mode="partial")
    ctx = json.loads(p.stdout or "{}").get("hookSpecificOutput", {}).get("additionalContext", "")
    check("#1493 게임 장부에만 못 적으면 번호와 까닭을 함께 보인다", "test-prompt" in ctx and "NS not_mounted" in ctx, ctx)
    _, call = run(root, ask, mode="old")
    check("#1493 옛 서버(422)면 master 를 빼고 다시 보낸다",
          call.get("payload", {}).get("text") == "말" and "master" not in call["payload"], str(call))
    for hook, payload in ((HOOK, ask), (STOP, {"session_id": "s-m", "cwd": str(root)})):
        _, call = run(root, payload, hook=hook, master=False)
        check(f"[중요] #1493 배달된 {hook.name} 은 master 를 싣지 않는다",
              call and "master" not in call["payload"], str(call))
    p, _ = run(root, ask, mode="refuse", master=False)
    check("#1493 배달된 훅의 거절은 stderr 에만", p.stdout == "" and "not_mounted" in p.stderr, p.stdout + p.stderr)


def t_choice_1340(root: Path) -> None:
    """#1340 — PostToolUse AskUserQuestion 선택을 kind=choice 로 같은 장부에 · 다른 도구·빈 답은 조용히."""
    sample = json.loads((REPO_ROOT / "tests" / "e2e" / "1340" / "k4_choice.json").read_text(encoding="utf-8"))
    sample["cwd"] = str(root)
    p, call = run(root, sample)
    pay = call.get("payload", {})
    check("[중요] #1340 선택 → 고른 보기 글 · kind=choice", pay.get("text") == "보기 A" and pay.get("kind") == "choice"
          and pay.get("session") == "e2e1340", str(call))
    check("#1340 선택 → PostToolUse 컨텍스트에 입력 ID만", p.returncode == 0 and json.loads(p.stdout) == {
        "hookSpecificOutput": {"hookEventName": "PostToolUse",
                               "additionalContext": "AX interview prompt_id for this choice: test-prompt"}},
          p.stdout + p.stderr)
    multi = {**sample, "tool_response": {"answers": {"Q1": "A", "Q2": "X, Y"}}}
    p, call = run(root, multi)
    check("#1340 질문 둘 → 「질문 → 답」 줄", call.get("payload", {}).get("text") == "Q1 → A\nQ2 → X, Y", str(call))
    only_input = {**sample, "tool_response": "text only", "tool_input": {"answers": {"Q": "B"}}}
    p, call = run(root, only_input)
    check("#1340 응답에 answers 없으면 tool_input 의 answers", call.get("payload", {}).get("text") == "B", str(call))
    p, call = run(root, {**sample, "tool_name": "Bash"})
    check("#1340 다른 도구 → 보내지 않음 · stdout 0", p.returncode == 0 and not call and p.stdout == "", str(call))
    p, call = run(root, {**sample, "tool_response": {"answers": {}}})
    check("#1340 빈 답 → 보내지 않음", p.returncode == 0 and not call, str(call))
    p, call = run(root, {**sample, "tool_response": {"answers": {"Q": "  "}}})
    check("#1340 공백 답 → 보내지 않음", p.returncode == 0 and not call, str(call))
    p, call = run(root, sample, mode="raise")
    check("[중요] #1340 선택 기록 실패 → rc 0(fail-open)", p.returncode == 0 and "[입력 장부]" in p.stderr, p.stderr)
    p, call = run(root, {"prompt": "평소 입력", "session_id": "s-2"})
    check("[중요] #1340 채팅 입력은 kind 를 싣지 않는다(옛 8101 과 호환 — 재기동 전 422 방지)",
          "kind" not in call.get("payload", {}) and call.get("payload", {}).get("text") == "평소 입력", str(call))


def t_stop_touched_1434(root: Path, stop: dict, transcript, claude_call, codex_call) -> None:
    """[중요] `#1434` — 그 일감을 issue_id 로 넣어 **바꾸는 도구**를 부른 세션만 막는다(Claude·Codex 기록)."""
    def verdict(name, *recs, raw=()):
        f = transcript(name, *recs, raw=raw)
        p, _ = run(root, {**stop, "transcript_path": str(f)}, mode="block", hook=STOP)
        return p, p.returncode == 0 and json.loads(p.stdout or "{}").get("decision") == "block"

    def passes(p):
        return p.returncode == 0 and p.stdout == "" and "다룬 기록" in p.stderr

    p, blocked = verdict("c-move.jsonl", claude_call("mcp__ax-projects__plan_transition_tool", {"issue_id": 1039}))
    check("[중요] #1434 태스크를 옮긴 Claude 세션은 막는다", blocked, p.stdout + p.stderr)
    p, blocked = verdict("x-move.jsonl", codex_call("ax-projects", "plan_transition_tool", {"issue_id": 1039}))
    check("[중요] #1434 태스크를 옮긴 Codex 세션은 막는다", blocked, p.stdout + p.stderr)
    p, blocked = verdict("x-move-str.jsonl", codex_call("ax-projects", "issue_start_tool", '{"issue_id": 1039}'))
    check("#1434 Codex 인자가 JSON 문자열이어도 막는다", blocked, p.stdout + p.stderr)
    p, blocked = verdict("c-bare.jsonl", claude_call("mcp__ax-client__plan_transition", {"issue_id": 1039}))
    check("[중요] #1434 _tool 이 없는 이름(ax-client · Claude)도 막는다", blocked, p.stdout + p.stderr)
    p, blocked = verdict("x-bare.jsonl", codex_call("ax-client", "interview_answer", {"issue_id": 1039}))
    check("[중요] #1434 _tool 이 없는 이름(ax-client · Codex)도 막는다", blocked, p.stdout + p.stderr)

    p, _ = verdict("c-read.jsonl", claude_call("mcp__ax-projects__plan_status_tool", {"issue_id": 1039}),
                   claude_call("mcp__ax-client__redmine_get_issue", {"issue_id": 1039}))
    check("[중요] #1434 조회 도구만 부른 Claude 세션은 막지 않는다", passes(p), p.stdout + p.stderr)
    p, _ = verdict("x-read.jsonl", codex_call("ax-client", "redmine_get_issue", {"issue_id": 1039}))
    check("[중요] #1434 조회 도구만 부른 Codex 세션은 막지 않는다", passes(p), p.stdout + p.stderr)
    p, _ = verdict("out.jsonl",
                   {"type": "user", "message": {"role": "user", "content": [
                       {"type": "tool_result", "tool_use_id": "toolu_1",
                        "content": json.dumps({"issue_id": 1039, "status": "resume"})}]}},
                   {"type": "user", "message": {"role": "user", "content": "#1039 \"issue_id\": 1039 이어서 해"}},
                   {"type": "assistant", "message": {"role": "assistant", "content": [
                       {"type": "text", "text": '{"issue_id": 1039} plan_transition 을 부르겠다'}]}},
                   {"type": "response_item", "payload": {"type": "message", "content": [
                       {"type": "output_text", "text": '"issue_id": 1039'}]}})
    check("[중요] #1434 도구 출력이나 글에만 번호가 있는 세션은 막지 않는다", passes(p), p.stdout + p.stderr)
    p, _ = verdict("c-other.jsonl", claude_call("mcp__ax-projects__plan_transition_tool", {"issue_id": 1040}),
                   codex_call("ax-client", "issue_finish", {"issue_id": 1038}))
    check("[중요] #1434 다른 일감을 바꾼 세션은 막지 않는다", passes(p), p.stdout + p.stderr)

    p, blocked = verdict("broken.jsonl",
                         raw=('{"type": "assistant", "message": {깨짐',
                              json.dumps(claude_call("mcp__ax-projects__plan_set_tool", {"issue_id": 1039})),
                              "not json at all"))
    check("[중요] #1434 깨진 줄이 섞여도 나머지 줄로 판단한다(막음)", blocked, p.stdout + p.stderr)
    p, _ = verdict("broken-only.jsonl", raw=('{"type": "assistant"', "[1, 2", ""))
    check("#1434 깨진 줄뿐이면 막지 않는다(오류 없이)", passes(p) and "Traceback" not in p.stderr,
          p.stdout + p.stderr)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="ax-hook-") as d:
        root = Path(d)
        pkg = root / ".ax" / "lib" / "axmaster" / "clientside"
        pkg.mkdir(parents=True)
        (root / ".ax" / "lib" / "axmaster" / "__init__.py").write_text("", encoding="utf-8")
        (pkg / "__init__.py").write_text("", encoding="utf-8")
        (pkg / "client_mcp.py").write_text(FAKE, encoding="utf-8")

        text = "1번으로 가자. 근데 로그도 남겨"
        p, call = run(root, {"prompt": text, "session_id": "s-1", "cwd": str(root),
                             "hook_event_name": "UserPromptSubmit"}, extra=("--source", "codex"))
        check("rc 0 · 모델 컨텍스트에는 입력 ID만 전달", p.returncode == 0 and json.loads(p.stdout) == {
            "hookSpecificOutput": {"hookEventName": "UserPromptSubmit",
                                   "additionalContext": "AX interview prompt_id for this user turn: test-prompt"}},
              p.stdout + p.stderr)
        check("[중요] 8101 입력 장부로 원문 그대로", call.get("path") == "/api/v1/interview/prompt"
              and call.get("payload", {}).get("text") == text, str(call))
        check("세션·출처", call.get("payload", {}).get("session") == "s-1"
              and call.get("payload", {}).get("source") == "codex", str(call))
        check("훅이 먼저 끊는다(타임아웃 5초)", call.get("timeout") == 5, str(call))

        p, call = run(root, {"prompt": "x"}, mode="raise")
        check("[중요] 마스터 실패 → rc 0(fail-open) + stderr 한 줄", p.returncode == 0 and "[입력 장부]" in p.stderr
              and p.stderr.count("\n") <= 1, p.stderr)
        p, call = run(root, {"prompt": "x"}, mode="refuse")
        check("거절 응답 → rc 0 + 사유 한 줄", p.returncode == 0 and "not_mounted" in p.stderr, p.stderr)
        p, call = run(root, {"prompt": "   "})
        check("빈 입력은 보내지 않는다", p.returncode == 0 and not call, str(call))
        p, call = run(root, "not json")
        check("JSON 아님 → 조용히 rc 0", p.returncode == 0 and not call and p.stderr == "", p.stderr)

        def claude_call(name, args):                    # Claude 기록의 실제 모양 — message.content[].tool_use
            return {"type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": "toolu_1", "name": name, "input": args}]}}

        def codex_call(server, tool, args):             # Codex 기록의 실제 모양 — event_msg · McpToolCall
            return {"type": "event_msg", "payload": {"type": "item_completed", "item": {
                "type": "McpToolCall", "server": server, "tool": tool, "arguments": args}}}

        def transcript(name, *recs, raw=()):
            f = root / name
            f.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs)
                         + "".join(x + "\n" for x in raw), encoding="utf-8")
            return f

        tr = transcript("transcript.jsonl",
                        claude_call("mcp__ax-projects__plan_transition_tool", {"issue_id": 1039, "task_id": "T3"}))
        stop = {"session_id": "s-9", "stop_hook_active": True, "hook_event_name": "Stop", "cwd": str(root),
                "transcript_path": str(tr)}
        p, call = run(root, stop, mode="block", hook=STOP)
        out = json.loads(p.stdout or "{}")
        check("[중요] Stop — 서버가 block 이면 decision block + 사실 사유", p.returncode == 0
              and out.get("decision") == "block" and "resume" in out.get("reason", ""), p.stdout + p.stderr)
        check("Stop — 판정 라우트·세션·stop_hook_active 전달", call.get("path") == "/api/v1/interview/stop"
              and call["payload"] == {"session": "s-9", "stop_hook_active": True, "master": True}, str(call))
        check("Stop — stdout 은 ASCII(윈도우 콘솔 안전)", p.stdout.isascii(), p.stdout)
        other = transcript("other.jsonl", claude_call("mcp__ax-projects__plan_transition_tool", {"issue_id": 10390}))
        p, _ = run(root, {**stop, "transcript_path": str(other)}, mode="block", hook=STOP)
        check("[중요] Stop — 그 일감을 다루지 않은 옆 세션은 막지 않는다(10390 ≠ 1039)", p.returncode == 0
              and p.stdout == "" and "다룬 기록" in p.stderr, p.stdout + p.stderr)
        p, _ = run(root, {**stop, "transcript_path": str(other)}, mode="block_notice", hook=STOP)
        check("[중요] R1121-45 옆 세션이라 막지 않아도 가드 실패 고지는 출력", p.returncode == 0
              and json.loads(p.stdout or "{}").get("systemMessage") == "[AX 가드] 판정 실패 1건"
              and "decision" not in p.stdout, p.stdout + p.stderr)
        seen = root / "calls.json.seen"
        check("R1121-56 출력한 고지 ID 를 서버에 돌려준다", seen.is_file()
              and json.loads(seen.read_text(encoding="utf-8")) == {"session": "s-9", "seen": ["g1"], "master": True},
              seen.read_text(encoding="utf-8") if seen.is_file() else "호출 없음")
        p, _ = run(root, stop, mode="notice", hook=STOP)
        check("고지만 있을 때도 출력 뒤 표시 확인", json.loads(p.stdout or "{}").get("systemMessage")
              and seen.is_file(), p.stdout + p.stderr)
        p, _ = run(root, stop, mode="seen_fail", hook=STOP)
        check("표시 확인 실패 → rc 0 · 고지는 출력 · stderr 한 줄", p.returncode == 0
              and json.loads(p.stdout or "{}").get("systemMessage") and "표시 확인 실패" in p.stderr,
              p.stdout + p.stderr)
        p, _ = run(root, stop, mode="block", hook=STOP)
        check("고지 없으면 표시 확인 호출 없음", not seen.is_file())
        p, _ = run(root, {**stop, "transcript_path": str(root / "missing.jsonl")}, mode="block", hook=STOP)
        check("Stop — 대화 기록을 못 읽으면 막지 않는다", p.stdout == "", p.stdout)
        p, _ = run(root, {**stop, "transcript_path": ""}, mode="session_bound", hook=STOP)
        check("Stop — 장부에 세션이 연결된 착수 전 답변은 실제 차단 출력", p.returncode == 0
              and json.loads(p.stdout or "{}").get("decision") == "block", p.stdout + p.stderr)
        esc = root / "esc.jsonl"
        esc.write_text('{"content": "{\\"issue_id\\": 1039}"}\n', encoding="utf-8")
        p, _ = run(root, {**stop, "transcript_path": str(esc)}, mode="block", hook=STOP)
        check("#1434 Stop — 문자열 안에 이스케이프된 issue_id 만 있으면 막지 않는다", p.returncode == 0
              and p.stdout == "" and "다룬 기록" in p.stderr, p.stdout + p.stderr)
        t_stop_touched_1434(root, stop, transcript, claude_call, codex_call)
        p, _ = run(root, stop, mode="ok", hook=STOP)
        check("Stop — block 아님 → stdout 비움", p.returncode == 0 and p.stdout == "", p.stdout)
        p, _ = run(root, stop, mode="raise", hook=STOP)
        check("[중요] Stop — 마스터 실패 → 막지 않음(fail-open) + stderr 한 줄", p.returncode == 0
              and p.stdout == "" and "[멈춤 판정]" in p.stderr, p.stdout + p.stderr)

        bare = root / "bare"
        bare.mkdir()
        p, _ = run(bare, {"prompt": "y"})
        check("배달 클라가 없으면 저장소 클라로(마스터) — 실패해도 rc 0", p.returncode == 0, p.stderr)
        check("[중요] #1049 — 저장소 클라 경로가 실제로 있다", (REPO_ROOT / "client" / "runtime" / "client_mcp.py").is_file()
              and "클라가 없다" not in p.stderr, p.stderr)
        t_repo_client_path(root)
        t_auth_notice_1072(root)
        t_choice_1340(root)
        t_master_1493(root)
    total = PASS + FAIL
    print(f"{'OK' if not FAIL else 'FAIL'} test_prompt_ledger_hook: {PASS}/{total} 통과")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
