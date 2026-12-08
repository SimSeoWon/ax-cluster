# 296 — #1178 doc_sync 문서 최신화에 Gemini(agy) 생성 레인

일감: [#1178](http://192.168.0.57:8080/issues/1178) (마일스톤 9 — 개선·확장, 분류 기존 기능 수정) · 2026-12-09

## 무엇이 막혀 있었나

`master.doc_sync draft` 의 생성 레인은 `codex`·`claude` 뿐이었다(`master/doc_sync/__init__.py` `LANES`).
#838(리포트 126)은 읽기 전용 격리를 강제할 수 있는 codex 만 지원했고, `f0e8a82`(claude 추가)는
「agy still rejected」로 남겼다 — 공용 `layer2_verify.agy_cmd` 가 `--dangerously-skip-permissions` 로 돌아
파일 쓰기를 제한할 수 없다는 이유였다.

## 전제를 고쳤다 (사용자 지적 2026-12-09)

처음 인터뷰에서 나는 그 근거를 그대로 받아 「agy 의 쓰기를 사후에 검출해 막는다」로 명세를 썼다. 사용자 지적:
**「쓰면 안 되는 파일」이 정해져 있지 않았다.** 이 일감은 문서 최신화를 agy 에 맡기는 것이라 대상 문서를 고치는
것은 일 자체다. 문제는 대상 밖 파일·커밋·push 뿐이고, 그것은 git 해시·diff 대조로 확인된다.
그래서 계약을 「수정 허용 파일을 명시적으로 고정하고, 작업 뒤 그 파일만 바뀌었는지 확인한다」로 바꿨다.

## 바꾼 것

| 커밋 | 내용 |
|---|---|
| `5238395` T1 | `master/doc_sync/agy_lane.py` 신규 · `LANES` 에 `agy` · `draft.py` agy 분기, 근거 구획 `_evidence` 분리, claude·agy 공용 계측 `_metered` |
| `5fc295c` T2 | `master/test_doc_sync_agy.py`(신규, checks.json 등록) · draft 의 agy 거절 단언 → 미지원 레인 거절 · CLI `--lane agy` 전달 |
| `d1b9ccc` T3 | `ax-docsync` 스킬·`docs/document-sync.md` 안내 |

agy 레인의 순서:

1. 정본이 저장소 밖이면 거절. 허용 파일 = 그 문서의 등록 정본 1개.
2. 호출 전 기록 — 운영 저장소 HEAD · `for-each-ref` · `status` · `ls-remote origin`.
3. 운영 저장소 HEAD 의 임시 detached worktree(사본)를 만들고, 사본의 대상이 수집 본문과 같은지 본다.
4. agy 가 사본에서 허용 파일을 직접 고친다. 응답 JSON 은 `decision`·`reason`·`citations` 만.
5. 호출 뒤 대조 — 사본 `status` 의 바뀐 경로가 허용 파일뿐인가 · 사본 HEAD 불변 · 운영 저장소 4항목 불변.
   하나라도 어긋나면 그 문서는 실패(「agy 범위 밖 변경 …」). 쓴 사용량은 실패여도 남는다.
6. 허용 파일 본문을 수정안으로 회수 → 기존 인용 검증·diff·근거 대조(리뷰어 codex)·저장. 사본은 지운다.
7. decision 과 파일이 어긋나면(update 인데 무변경, unchanged 인데 변경, 응답에 본문) 실패.

명령은 공용 `agy_cmd` 모양을 그대로 쓰고 `-p` 지시만 바꿨다 — 공용 지시가 「파일을 만들거나 고치지 말라」라
이 레인과 반대다. 모델은 `agy_models.execute`(정본 Neon 정책·카탈로그 확인). `layer2_verify.py` 는 고치지 않았다
(플랜 대상 밖) — 대신 `agy_lane` 이 그 모듈의 `_run_raw`·`_unwrap_agy`·`_emit_usage` 를 빌려 쓴다.
`call_agy_why` 와 사용량 루프가 약 10줄 겹친다 — 공용에 지시 인자를 여는 것은 별건 후보다.

## 검사

- 단위: `test_doc_sync_agy` 11 · draft 17 · cli 16 · verify 9 — 실제 임시 git 저장소(bare 원격 + 클론)에서
  범위 밖 파일 / 사본 커밋 / push / 브랜치·운영 작업 트리 변경이 각각 잡히는 것을 확인했다.
- `test_skill_conventions` — 스킬이 101줄이 되어 「100줄 초과인데 앞 100줄에 사용 예 없음」으로 한 번 실패,
  안내를 2줄로 줄여 99줄 55/55.
- `master.sweep` 268파일 14009/14009 · unittest 796/796 · 실패 0. [주의] 첫 실행은 `AX_PROJECTS_ROOT` 를
  worktree 로 줘서 `test_sandbox` 만 실패했다(유닛 선언 루트와 대조하는 검사) — 운영 루트로 다시 돌려 38/38.
- 공식 통합 `test_axcluster.py` 242 tests OK.

## 실물 (2026-12-09 02:04~02:06)

`draft --root /home/sim/ax-cluster --project AXCluster --lane agy --id modules --timeout 600` rc 0.

    [doc-sync] 생성 시작: modules (agy)
    [doc-sync] agy 사본 /tmp/ax-doc-sync-agy-…/copy @ 28e6436807ca · 허용 파일 1개: master/README.md
    [doc-sync] 변경 대조: 허용 파일만 변경
    [doc-sync] agy 계측: 측정
    [doc-sync] 생성 완료: modules
    [doc-sync] 대조 통과: modules (codex · 9초) APPROVE

- 수정안: #1186 근거 대조·적용 관문·자동 커밋 계약 반영과 `wayfinder.py` 에 `write_verdict`(#1174) 보강, 인용 9개.
  `write_verdict` 는 실제 `master/wayfinder.py:492` 에 있다.
- usage_log: `source=doc-sync · lane=agy · rc 0 · gemini-4-neon-medium · 입력 186,155 · 출력 8,072 · 캐시 읽기 782,636 · 109초`
  + `doc-sync-verify · codex` 한 줄.
- 운영 저장소 HEAD·ref·status·원격 ref 해시가 호출 전후 같았고 사본 worktree 는 정리됐다.
- `apply` 미리보기 rc 0 `changed=[modules]` `written=[]`. 이 수정안은 **적용하지 않았다** — 적용은 사람 승인 몫이고
  일감 잠금 중에는 `apply --confirm` 관문이 거절한다.

[주의] agy 1회 입력이 18만 토큰(캐시 읽기 78만) — 근거 inventory 가 크다. 문서 여러 건이면 공용 쿼터를 그만큼 쓴다.

## 남는 것

- 공용 `agy_cmd`/`call_agy_why` 에 지시 인자를 열어 `agy_lane` 의 사용량 루프 중복을 없앨지 — 별건 후보.
- 이번 실물 수정안(`modules`)을 적용할지는 사용자 결정.

최종 결과는 Redmine 마감 노트.
