# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

{PROJECT_LINE}

쓰는 방법과 노드 설명은 `README.md` 에 있다. 먼저 읽는다.

## 이 폴더에서 조심할 것

- .33 에서는 ComfyUI 가 이 폴더의 `nodes/` 와 `workflows/` 를 정션으로 바로 읽는다. 폴더를 옮기지 않는다.
  브랜치를 바꾸면 ComfyUI 가 읽는 파일도 바뀌므로, 쓰는 중인지 먼저 확인하고 끝나면 `main` 으로 돌린다.
- 노드 코드를 고치면 ComfyUI 를 다시 켜야 반영된다. 만드는 중인 그림이 없을 때 켠다.
- ComfyUI 의 `output/` 과 `input/` 에 있는 사용자 결과물을 덮어쓰거나 지우지 않는다.
- `/CLAUDE.md` and `/.claude/` are **gitignored** — `.git/info/exclude` 에 있어 이 체크아웃에만 있고 커밋되지 않는다.
  규약을 바꾸려면 정본인 `ax-cluster` 의 `master/client/payload/claude_md/ax-comfy.md` 를 고친다.

## Code conventions

사용자 확정 2026-12-26.

- 주석, 노드 설명, 오류 문구는 한국어로 쓴다.
- 계산은 `nodes/*_core.py` 에 두고 ComfyUI 없이 검사할 수 있게 numpy·PIL·scipy 만 쓴다. ComfyUI 와 닿는 코드는 `nodes/*_nodes.py` 에 둔다.
- 노드 클래스 이름은 `AX` 로 시작하고, 분류는 `ax-comfy/<묶음>` 으로 한다.
- 이미 있는 노드의 이름·입력·출력은 함부로 바꾸지 않는다. 저장해 둔 워크플로가 깨진다.
- 워크플로는 `workflows/`(화면용)와 `api/`(실행용)에 함께 둔다.
- 모델 파일과 생성한 그림은 저장소에 넣지 않는다. 새 모델은 출처와 SHA-256 을 `manifest.json` 에 적는다.
- 특정 PC 의 경로를 코드에 적지 않는다.
- 계산을 고치면 `tests/test_*_core.py` 를, 노드나 워크플로를 고치면 켜져 있는 ComfyUI 에서 `tests/smoke_test.py` 까지 돌린다.
