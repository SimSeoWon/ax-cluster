# 312 — ② 상세 검사 실사용 검증 (#1212)

## 범위와 승인

- 웨이파인더 Root #1192 의 노드 P1 → 일감 #1212(검증). #1211 마감 뒤 「다음 노드 제안」(1) → 등록(1) → 「P1 단독으로 진행해」.
- 인터뷰: 분류 검증 · 대상 master/task_queue/server.py 하나 · 판정 기준 ①②③ 을 재기 전에 고정 · 파급(쓰기는 AXCluster/diagnostics.db 만, 상용 1회) · 스펙 기록. 플랜 T1~T4·C1~C3 「이 플랜으로 등록하고 진행해」.
- 노드 등록으로 재검증된 #1208~#1211 은 main 086ab06 단위 검사(test_health_check 54/54 · test_plan_proposal 86/86)로 완료 복귀, #1208 은 판정표를 착수 전 기록으로 유지.
- 코드 무변경. 이 리포트만 커밋한다.

## 기준선 (T1)

- sqlite .backup 사본 sha256 f81a2374f0d0c4f2… (세션 scratchpad).
- server.py hc2 기록 cb559caa19cc · 지적 1(파일 단위 0.8, H5) · stale.
- 확정·오판 기록(marks) 0 · LLM 의심 6파일 H1~H7 전부 검사 뒤 바뀜.

## 측정

| 조건 | 결과 | 판정 |
|---|---|---|
| ① 상세 검사 | `health_check run AXCluster --paths master/task_queue/server.py` rc 0 · 25.7초 · 실행 hc-20261212-215134-fb8ab2 @086ab06 · agy 실패(model cooldown 59707s) → codex 성공 12.2초 · 0.8 · H5 가 새 리비전으로 이어짐(stale false) | 통과 |
| ② 사람 판정 | 지적 세 가지를 소스와 대조(`_run_http_server` 197~1791행 한 함수에 `@app` 라우트 90개 · `_mount_gate` 18곳·`_mounted_paths` 13곳 · `_cli_reset`/`_cli_reverify` HTTP→직접 처리 흐름 복제) → 사용자 「H5 확정으로 기록해」 → health_set_state accepted · marks 0→1 | 통과 |
| ③ 작업 때 반영 | preflight(server.py): files 에 H5 「확정」 · note 「확정 오염 코드 — 패턴을 따라 쓰지 말 것」 · say 「… 망가졌다 [0.8]」 · static 구획(109.21 — S1 _run_http_server 1589줄 · S4 팬아웃 43)도 함께 | 통과 |

## 판정

② 상세 검사 → H 번호 → 사람 확정 → ③ 작업 때 경고까지 실물로 한 바퀴 돌았다. F4 졸업.

관측:
- 정적 1차(①)와 LLM 상세(②)가 같은 자리를 가리켰다 — 정적 S1 의 「_run_http_server 1589줄」과 codex 의 「한 함수에 라우트·처리 로직」.
- 이제 server.py 를 대상으로 한 플랜 제안은 `files` 에 확정 지적이 있어 전략 질문(국소 개선·선행 구조 개선·기존 구조 유지)이 걸린다(#1107) — 확정의 의도된 효과다.
- agy 쿨다운 59707초(약 16.6시간)가 이번 호출 전부터 걸려 있었다. 같은 agy 를 쓰는 자동 리뷰·층2 경로도 그동안 다음 계열로 넘어간다.

## 남은 것

- F1(확정·오판이 오탐 보정에 쓸 만큼 쌓였나) — 기록 1건이라 판단 불가, 안개로 남김.
- H5 를 고치는 일(라우트 분리 등)은 이 검증의 범위 밖 — 하려면 별도 일감.
- F2·F3(주말 자동 실행)은 그대로.

최종 결과는 Redmine 마감 노트.
