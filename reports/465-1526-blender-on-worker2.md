# 465. .2 에 Blender 5.2.1 을 설치하고 몬스터를 찍는다 (#1526)

날짜: 2026-12-26 · 지휘: Claude · 분류: 신규 기능 · 지도: #1522

## 왜 했나

사용자가 #1522 에 「3D 몬스터를 Blender 로 여러 방향에서 찍는 작업도 두 PC 에 나눈다」를 더했다. .2 의 Blender 4.3.2 는
렌더러 이름으로 `BLENDER_EEVEE_NEXT` 만 받아, `BLENDER_EEVEE` 를 쓰는 BoomerShooter 촬영 스크립트를 돌릴 수 없었다.

## 결정 (사용자)

- .33 과 같은 5.2.1 을 4.3.2 옆에 따로 둔다.
- 예약 작업 없이 SSH 로 바로 켠다. ComfyUI 는 노드 폴더 정션이 SSH 세션에서 막혀 예약 작업이 필요했지만(#1525),
  Blender 촬영에는 정션이 없다. 4.3.2 로 빈 장면을 그려 SSH 세션에서도 RTX 3060 을 쓰는 것을 먼저 확인했다.
- 늑대 전체와 마법사 미리보기까지 찍는다. 시트 묶기와 .33 그림과의 비교는 하지 않는다.

## .2 에 생긴 것

`C:\Blender\blender-5.2.1-windows-x64` 하나. 공식 zip 을 SHA-256 으로 확인하고 풀었으며 zip 은 지웠다. 되돌리려면
`C:\Blender` 를 지운다.

## 켜는 법

`tests/e2e/1526/k2_shoot.py` 의 `shoot()` 가 본이다.

- `--python-exit-code 1` 이 없으면 촬영 스크립트가 실패해도 Blender 는 0 으로 끝난다.
- `sys.dont_write_bytecode` 를 먼저 켜야 클론의 `Tools` 에 `__pycache__` 가 생기지 않는다.
- 끌 때는 명령줄의 임시 폴더 이름으로 이번에 켠 것만 고른다. 사용자가 켠 Blender 는 건드리지 않는다.

## 확인

`tests/e2e/1526/` 의 `k1_install.py`(두 PC 의 버전·빌드), `k2_shoot.py`(늑대 768장·마법사 72장). 받은 그림과 잰 시간·메모리는
AXCluster 트윈의 `live/1526/` 와 Redmine #1526 의 T3 근거에 남는다.

최종 결과는 Redmine #1526 마감 노트에 있다.
