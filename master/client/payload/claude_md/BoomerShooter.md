# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

{PROJECT_LINE}

## Where you are, and what you can do here

[중요] **This body is machine-neutral on purpose.** What *this* machine can do — the checkout path,
whether UE5 is installed, which backends exist — is in the **AX managed block at the end of this
file**, generated per machine by the master. Read that before assuming you can build.

- [중요] **게임 소스는 고치기 전에 계획을 말하고 동의를 받는다.** 대상은 `Source/**` · `*.uproject` ·
  `Config/*.ini` · `Content/**` 이고 **빌드·에디터 실행도 그 뒤**다. 읽기·검색·계획 제시는 자유다.
  🔴 [중요] **파견된 조각 작업(`ax-work`)은 이 동의가 이미 났다.** 티켓을 확정해 등록한 것이 승인이다.
  하위 티켓이 이름으로 지정한 파일에서 항목을 처리하는 것은 묻지 말고 진행한다 — 비대화형이라 물으면
  `RESULT: BLOCKED` 로 끝난다. 목록 밖 파일은 그대로 동의가 필요하다.
- 이 파일의 정본은 `ax-cluster` 의 `master/client/payload/claude_md/BoomerShooter.md` 다. 규약을 바꾸려면
  정본을 고친다 — 이 체크아웃의 사본을 고쳐도 다른 기계에는 가지 않는다.
- Push to the source repo is disabled on non-authoring checkouts. Never push `main`.

## Build · modules · targets

여기 적지 않는다 — 아래 AX 관리 블록에 있다. 그 값은 소스 트리 실측이고 매 배달마다 마스터가 갱신한다.

## Code conventions

사용자 확정 2026-12-26.

- **주석은 한국어로 쓴다.** 설계 의도는 `[DOC]` 블록에 남긴다.
- 헤더의 `UPROPERTY` 객체 참조는 `TObjectPtr<T>` 를 쓴다.
- UObject 는 `IsValid(X)` 로 검사하고, `Cast<T>` 결과는 바로 확인한다.
- IWYU: `.h` 에는 전방 선언을, `.cpp` 에는 include 를 둔다.
- `FTimerHandle` 은 항상 멤버로 둔다.
- 조정할 값은 `UPROPERTY` 로 노출한다. 내부 상수는 `.cpp` 의 이름 있는 `constexpr` 로 둔다.
- 정적 데이터는 `UDataAsset` 계열이나 `UDataTable` 에 둔다.
- 접두사: `A` 액터 · `U` UObject/컴포넌트 · `F` 구조체 · `E` 열거형 · `I` 인터페이스 · `S` Slate 위젯.
