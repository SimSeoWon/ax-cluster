# 310 — 정적 선별 범위 지정: 전체·특정 클래스 (#1210)

## 범위와 승인

- 웨이파인더 Root #1192 의 P2 노드(일감 #1210). 사용자 「P2 범위 지정 확장 단독으로 진행해」로 단독 처리, 인터뷰 분류·조사·명세·파급·스펙과 플랜(T1~T4·C1~C4)은 모두 추천 1번으로 승인됐다. 플랜 제안의 health_check.py 진단 재검사는 사용자 선택으로 생략했다.
- 시작 리비전 b83e78f3e00d · worktree .ax-issues/1210 · 브랜치 issue/1210.

## 동작

- `health_check screen AXCluster --all` — 리비전의 운영 Python 전체를 채점한다. 출력은 의심 파일을 점수 합계 순으로 상위 20개와 「외 N개」.
- `health_check screen AXCluster --class 이름 [이름 …]` — 운영 Python 의 ClassDef(중첩 포함) 중 이름이 정확히 같은 것의 정의 파일을 모두 채점한다. 테스트 파일·source 경계 밖은 `in_scope` 그대로 제외된다. 못 찾은 이름이 하나라도 있으면 그 이름들과 함께 rc 2 로 거절하고 기록하지 않는다.
- 두 옵션은 argparse 상호 배타 그룹이다(함께 주면 rc 2). 옵션이 없으면 종전대로 주간 목록(`screening_input`)을 채점한다. 범위 옵션 실행은 주간 장부를 읽지도 소비하지도 않는다.
- 저장은 종전 `run_static`(규칙 버전 hc-static:1)이다. diagnostics.db 에는 범위 라벨 칸이 없어서, 범위는 run id 머리(`static-all-`·`static-class-`, 주간은 종전 `static-`)와 출력의 「범위 …」로 남긴다. 스키마는 바꾸지 않았다.
- 채점 함수(`static_scores`)는 무변경 — 리비전 전체 색인 위에서 범위 안 파일만 채점한다. 파일 목록 읽기를 `_static_blobs` 로 빼서 전체·클래스 해석과 공유한다.
- ax-health 스킬 3절에 두 옵션과 거절 시 대응을 적었다.

## 실측 (실제 AXCluster 트윈, HEAD b83e78f3e00d, worktree 코드)

| 명령 | 결과 |
|---|---|
| `screen AXCluster --all` | rc 0 · 검사 311 · 의심 92 · 실패 0 · LLM 호출 0. 311 = 리포트 309 의 310 + #1209 가 더한 master/health_static.py(4b9c28f..b83e78f 사이 추가·삭제 .py 는 그 하나) |
| `screen AXCluster --class Scope` | rc 0 · 검사 3 · 의심 2 (master/health_check.py 37.39 · master/context_synth/scope_plan.py 19.67) |
| `screen AXCluster --class NoSuchClassXyz` | rc 2 · 「운영 Python 에서 클래스를 찾지 못했다: NoSuchClassXyz」 |
| `screen AXCluster --all --class Scope` | rc 2 · argparse 「not allowed with argument --all」 |
| health_week.json sha256 | 실행 전후 같음(93123d54…) — 주간 장부 무변경 |
| 8103 /health-check?project=AXCluster | 「정적 선별 · 검사 파일 311개 · 의심 92개」 표시 |

[주의] --all 상위권은 master/context_search/paths.py(116.67)·master/task_queue/server.py(109.21) 등이다. 이는 정적 1차 선별 점수이며 확정이 아니다 — 확정·오판은 사람 몫(②단계).

## 검사

| 명령 | 결과 |
|---|---|
| `python -B -m unittest -q master.test_health_check` | 최초 StaticCommandTests 2 실패 — 새 검사의 기대값 오류(SMALL 의 `ok` 가 참조 없어 레거시 신호를 받는다). check_result 기록 → plan_start resume → 기대값 수정 → 53/53 OK |
| `python -B master/test_skill_conventions.py` | 55/55 |
| `python -B -m master.sweep` | rc 0 · 272파일 · 형식 A·B 14421/14421 · unittest 823/823 · 실패 파일 0 |
| `unittest discover -s tests/integration -p test_axcluster.py -f` | rc 0 · 271/271 |

## 남은 것

- C++ 정적 선별, 웹 화면의 범위 선택, MCP 도구는 비범위였다.
- 주말 자동 실행(batch.weekly_health)은 여전히 꺼져 있다 — 사용자 결정 사항.

최종 결과는 Redmine 마감 노트.
