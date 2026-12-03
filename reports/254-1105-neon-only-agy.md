# #1105 agy 호출을 Neon으로 통일

사용자 「그냥 아르곤 이제 안써 네온으로 통일해도 될꺼같아.」 뒤 #1104에서 기본 모델을 바꿨다. #1105에서는 사용자가 「1번으로 가자」로 작은 구현 제안을 Neon에 유지하고, 「1번으로 진행하자」로 현행 운영 지침도 갱신하기로 했다. 작업 방식은 「1번 진행해」로 마스터 단독을 선택했고, 「응 진행해」로 제안한 플랜 T1~T5를 승인했다.

`issue_start_tool` 응답 `ok=true`, `repo=/home/sim/ax-cluster/.ax-issues/1105`, `branch=issue/1105`, `start_rev=22c05649fe06dc1775060488fb5305e648fa4b17`, `lock=acquired`, `author.family=codex`. RAG 요청 `36f9bc6e145d4c8c89dc6867cc40960c`에서 찾은 `gemini_report`·Windows 런처·기존 검사를 현재 소스와 대조했다.

## 구현

- `45866f0` T1. 공용 진입에서 Neon ID·카탈로그·실제 모델을 검증한다. 기본은 `gemini-4-neon-medium`이다. Argon 허용 인자를 제거하고 공용 Neon 쿨다운과 명시 폴백 계약, 과거 사용량 모델 파싱을 보존했다.
- `2c79a51` T2. `ax-gemini`의 `--allow-argon`과 전용 한도 재시도를 제거했다. `--model`은 생성 전에 카탈로그에서 확인한다. 리서치, 작은 구현의 패치 제안, 실제 모델 대조, 원본과 사용량 기록을 검증했다.
- `7ade0c0` T3. Windows 런처가 배달된 모델을 공용 Neon ID 검증으로 검사한다. 모의 런처에서 Argon·Carbon 설정의 실행 호출은 0회였으며 실제 모델 대조를 계속 수행했다.
- `beaa6f6` T4. 자동 로드 문서와 운영 지침, 배달 스킬 및 모듈 안내 11파일을 갱신했다. 과거 리포트와 별도 `ax-relay` 모델 정책은 기존 범위대로 유지했다.

## 검사

아래 명령은 일감 worktree에서 `AX_PROJECTS_ROOT=/home/sim/ax-cluster`와 `/home/sim/ax-cluster/.venv/bin/python -B`를 사용했다.

| 명령 | 결과 |
|---|---|
| `-m unittest -v master.test_agy_models master.test_layer2_grounding master.test_usage_accounting` | rc 0, 86/86 |
| `master/test_gemini_report.py` | rc 0, 122/122 |
| `master/test_runner.py` | rc 0, 478/478 |
| `master/test_client_bundle.py` | rc 0, 673/673 |
| `master/test_skill_conventions.py` | rc 0, 54/54 |
| `-m unittest discover -s tests/integration -p test_axcluster.py -f -v` | rc 0, 235/235, 병렬 실패 0, 31.151초. `test_source_scope` 32/32 포함 |

`git diff --check 22c0564..HEAD` rc 0. 정적 검사는 `master.work.pystatic.run_static(Path.cwd(), "22c05649fe06dc1775060488fb5305e648fa4b17", paths)`에 `git diff --name-only 22c05649fe06dc1775060488fb5305e648fa4b17 -- '*.py'` 결과를 전달했다. 첫 인라인 명령은 출력용 f-string의 따옴표 오류(`SyntaxError: f-string: unmatched '['`, rc 1)로 실행 전 중단됐다. 출력식을 고친 실행은 rc 0, pyflakes 차단 0/10파일, import 차단 0/5모듈, mypy `call-arg` 차단 0/10파일이었다. mypy 비차단 노트 93건.

이번 검증에서 상용 agy 실제 생성과 Windows 실물 패치 제안 실행은 하지 않았다. 지휘자 역할 검증의 소스 설명에는 이전 Argon 서브 역할 문구가 일부 남아 있다.

세션 파일 `~/.codex/sessions/2026/12/03/rollout-2026-12-03T22-15-49-01a23c0c-016f-7093-a0ab-62e7b1a01fbf.jsonl`.

최종 결과는 Redmine 마감 노트.
