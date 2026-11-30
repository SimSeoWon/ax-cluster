# 243 — #976 합성 프롬프트의 대상 커밋 고정

작업일 2026-12-01 KST. 사용자는 「#976번 진행하자」로 착수하고 「작성해」로 플랜 작성을 요청했다. 마지막 답 「1번 단독으로 진행해」는 T1·T2 플랜 등록과 마스터에서의 로컬 서브에이전트 구현을 승인한 것이다.

## 착수와 변경

- `issue_start_tool(976)` 응답은 `ok: true`, `repo: "/home/sim/ax-cluster/.ax-issues/976"`, `branch: "issue/976"`, `start_rev: "bca9a4777689b1430864605839a1d2433d1fb715"`, `already: false`, `lock: "acquired"`였다. 운영 체크아웃은 `/home/sim/ax-cluster`의 `main`이었다. 이 응답에 `done`·`why` 필드는 없었다.
- T1 `fb96c953b368025d40687bde2b4cbba3213feecc`는 커밋 지정 시 `git cat-file blob`으로 파일을 한 번 읽고, 기존 디코더 결과를 본문과 지원 확장자의 선언 파싱에 함께 쓴다. 등록된 1단계 서브모듈은 상위 커밋에서 읽은 gitlink를 사용하고 포인터 확인을 그룹 안에서 재사용한다. 대상에 없는 입력을 현재 미러 내용으로 채우지 않는다. 커밋 생략 호출은 현재 작업 트리를 읽는다.
- #848의 상용 작업 디렉터리 고정, #972 관계 검증, 처리 대상 선정, 커서 전진, 재검증 시 지문 보호는 해당 경로를 수정하지 않았다. 등록된 운영 트윈 4개의 설정에서 실제 서브모듈은 확인되지 않았다. gitlink는 테스트의 실제 Git 서브모듈로 검증했다.

## 실증

운영 미러를 읽기 전용으로 사용했다. `AX_PROJECTS_ROOT=/home/sim/ax-cluster /home/sim/ax-cluster/.venv/bin/python -B -c '<포착 코드>' baseline|fixed`를 각각 운영 체크아웃과 일감 worktree에서 실행했다. `synthesize_group(commit=…, dry_run=True, cli=…, related=[])`의 상용 프롬프트를 받아 `git show <커밋>:<경로>` 원문과 비교했다. 모델 호출이나 문서 저장은 없었다. 인라인 명령 전문은 아래 세션 기록에 있다.

| 소스 | 합성 대상 | 대조 미러 HEAD | 수정 전 본문 | 수정 후 본문 |
|---|---|---|---|---|
| AXCluster `master/plan_block.py` | `6569345b5b59` | `bca9a4777689` | HEAD 일치 | 대상 일치 |
| NS `Source/NS/Combat/NSComboTypes.h` | `0e041e4f360e` | `053351864b04` | HEAD 일치 | 대상 일치 |

- NS의 후대 선언 `FNSComboGraphRow`는 대상 원문에는 없었다. 수정 전 프롬프트에는 있었고 수정 후에는 빠졌다. 두 프로젝트 모두 커밋 생략 시 본문이 현재 소스와 일치했다. 대조 명령은 수정 전후 각각 rc 0이다.
- 파일당 30회 중앙값 기준선은 `file_read_median_ms=0.053/0.084`, `git_show_median_ms=2.933/2.933`이었다(AXCluster/NS 순). 두 상용 레인으로 프롬프트를 포착한 그룹당 30회 중앙값은 AXCluster `6.155 → 9.064ms`, NS `15.217 → 9.199ms`다. 리비전별 본문과 선언도 달라 그룹 시간 차이 전체를 읽기 비용으로 해석할 수 없다.
- 고정 호출의 파일별 라이브 읽기는 AXCluster 1→0회, NS 2→0회였고 Git blob 읽기는 둘 다 0→1회였다. `agy → codex`의 두 프롬프트는 매번 동일했고 상용 프롬프트 생성은 전후 각각 1회였다. 첫 계측 호출은 `codex → agy`로 작성해 레인 순서 검증에서 `AssertionError`(rc 1)가 났다. 기존 정책 순서로 계측 호출을 수정해 rc 0으로 대조했다.

## 검사와 확인 범위

- 일감 worktree에서 `AX_PROJECTS_ROOT=/home/sim/ax-cluster /home/sim/ax-cluster/.venv/bin/python -B master/test_context_synth.py` rc 0, `통과 285 · 실패 0`. 대상 CP949 본문·선언, 대상에 없는 짝 파일, 읽을 파일이 전혀 없는 경우, 커밋 생략 시 미커밋 파일, 1단계 서브모듈 gitlink가 새 회귀 항목이다.
- 기존 `master.work.pystatic.run_static('.', 'bca9a4777689', [...], python=sys.executable)`으로 두 변경 파일을 검사했다. pyflakes·import·mypy(call-arg) 차단 각각 0, rc 0. pyflakes와 mypy의 비차단 노트는 각각 1건과 17건이다. `git diff --check` rc 0.
- `sh /tmp/ax-976-checks.sh`를 샌드박스 해제 승인으로 실행했다. 이 스크립트는 worktree와 운영 `AX_PROJECTS_ROOT`를 지정하고, 운영 venv에서 `python -B -m master.sweep`와 `python -B -m unittest discover -s tests/integration -p test_axcluster.py -f -v`를 실행했다.
- 전수 `SWEEP 258파일 · 13486/13486 통과(형식 A·B) · unittest 685/685 · 실패 파일 0개 · 31.5초`. `master/test_nowork.py`·`master/test_rounds.py` 두 파일의 개별 검사 수는 러너가 읽지 못했다. 스크립트 rc 0. 공식 통합 출력은 `Ran 232 tests in 28.501s`, `OK`, `실패 0건`이다.
- 보조 조회에서 옛 `Kimodo/repo` 경로는 존재하지 않았다(rc 2). 운영 루트에서 현재 트윈 설정을 다시 열거했다. `/tmp` 전체 파일 조회는 시스템 전용 디렉터리 권한에 걸렸다(rc 2). 최상위 이름만 조회하여 이전 검사 스크립트가 없음을 확인했다.
- 세션 기록 `~/.codex/sessions/2026/11/30/rollout-2026-11-30T23-45-08-01a22cea-b318-75e2-996f-f693bd10fb10.jsonl`.
- 마감 후 배달 검사와 다음 정상 색인 회차는 Redmine에 기록한다.

최종 결과는 Redmine 마감 노트.
