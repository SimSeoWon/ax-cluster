#!/usr/bin/env bash
# #1340 K4 [E2E] — 선택지 창(AskUserQuestion) PostToolUse 입력이 실제 8101 경로로 입력 장부에 들어가는가.
#
# 마감 관문은 서비스 재기동 전에 돈다 — 운영 8101 은 그때 옛 코드라 kind 를 422 로 거절한다(실측 2026-12-20).
# 그래서 이 저장소(일감 worktree · 마감 뒤에는 운영 저장소)의 코드로 임시 8101 을 127.0.0.1 빈 포트에 띄우고,
# 같은 저장소의 훅을 그 서버에 붙인다. 큐 상태는 임시 디렉토리, 입력 장부는 운영 트윈(마운트된 AXCluster)이다.
# 출력: 훅의 additionalContext(「AX interview prompt_id for this choice: …」)와 진행 로그.
set -u
PY=/home/sim/ax-cluster/.venv/bin/python
REPO=$(pwd)
SRC=/home/sim/.local/share/ax-client/.ax
TMP=$(mktemp -d)
trap 'kill "$SRV" 2>/dev/null; wait "$SRV" 2>/dev/null; rm -rf "$TMP"' EXIT
PORT=$($PY -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])')
mkdir -p "$TMP/state" "$TMP/root/.ax"
cp "$SRC/token" "$TMP/root/.ax/token"
$PY - "$SRC/config.json" "$TMP/root/.ax/config.json" "$PORT" <<'EOF'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
d["master"]["host"] = "127.0.0.1"
d["master"].setdefault("services", {})["task_queue"] = int(sys.argv[3])
json.dump(d, open(sys.argv[2], "w", encoding="utf-8"), ensure_ascii=False)
EOF
echo "[k4] repo=$REPO port=$PORT"
AX_TASK_QUEUE_ROOT="$TMP/state" AX_PROJECTS_ROOT=/home/sim/ax-cluster PYTHONUNBUFFERED=1 \
  $PY -m master.task_queue --serve "$TMP/state" "$PORT" 127.0.0.1 > "$TMP/server.log" 2>&1 &
SRV=$!
for _ in $(seq 1 60); do
  $PY -c 'import socket,sys;socket.create_connection(("127.0.0.1",int(sys.argv[1])),1)' "$PORT" 2>/dev/null && break
  sleep 0.5
done
echo "[k4] 임시 8101 기동 pid=$SRV"
$PY "$REPO/master/client/workshop/hooks/prompt_ledger.py" --root "$TMP/root" --source claude \
  < "$REPO/tests/e2e/1340/k4_choice.json"
RC=$?
echo "[k4] 훅 rc=$RC"
exit $RC
