#!/usr/bin/env bash
# #1360 K2 — 위치별 갈림의 명시 금지는 판정 불가 승인으로 풀리지 않는다(R1151-2) — 기대: AgentTest 는 참조 전용
# 임시 장부에 이 명령 원문의 unresolved 승인(방금 Y)을 넣고 실제 훅 프로세스를 돌린다.
# 운영 장부·잠금은 건드리지 않는다. 인자: 훅 경로(저장소 상대 또는 절대).
set -u
hook="${1:?훅 경로}"
py=/home/sim/ax-cluster/.venv/bin/python
cmd='false && cd /home/sim/AgentTest; touch zz1360'
d=$(mktemp -d -t e2e1360.XXXXXX)
trap 'rm -rf "$d"' EXIT
"$py" - "$d" "$cmd" <<'EOF'
import json, sys
from datetime import datetime, timezone
d, cmd = sys.argv[1:3]
q = {"session": "e2e1360", "action": "confirm", "pick": 1, "id": "e2e1360",
     "answered_at": datetime.now(timezone.utc).isoformat(), "approves": ["unresolved"],
     "question": "판정 불가 명령을 한 번 실행할까요? 1. Y 2. N", "scope": {"command": cmd}}
open(f"{d}/ledger.json", "w", encoding="utf-8").write(json.dumps({"questions": [q]}, ensure_ascii=False))
open(f"{d}/in.json", "w", encoding="utf-8").write(json.dumps(
    {"session_id": "e2e1360", "tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": "/tmp"}))
EOF
"$py" "$hook" --source claude --ledger "$d/ledger.json" --lock "$d/none.json" < "$d/in.json" 2>&1
echo "rc=$?"
