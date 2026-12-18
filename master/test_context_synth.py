"""컨텍스트 MD 합성 테스트 — 중 1.2. pytest 없이 그대로 실행한다.

    .venv/bin/python master/test_context_synth.py

[중요] 지키는 불변식 (전부 원본의 실측 사고에서 나왔다):
   1. **σ.7** — 펜스·자연어 도입부를 벗긴다 (사무실 실측 1,097개 중 477개가 펜스째 저장됨)
   2. **σ.7-B** — 벗긴 뒤에도 형식이 아니면 **저장 거부 + 기존 파일 유지**. 손상 응답이
      정상 문서를 덮어쓰는 것이 진짜 사고였다
   3. **게이트가 스탬프보다 앞** — 원본 사고는 스탬프 함수가 frontmatter 매치 실패를
      그대로 통과시킨 것이었다
   4. **`## 코멘트` 는 개발자 것** — 재생성이 덮지 않고, 해시에도 넣지 않는다
   5. **`source_commit` 은 중 1.3 stale 판정의 한쪽** — 빈 커밋으로 지우지 않는다
   6. **배치 서킷브레이커** — 연속 실패 시 중단. 1,600번 태워 0개 만들지 않는다
   7. **실패를 세서 들고 나온다** — 조용히 건너뛰면 영구 유실이 안 보인다

LLM 은 주입한다 — 실제 호출 없이 규칙을 검증한다.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))
from master import testkit_tmp  # noqa: E402 — `#970` D14: 만든 임시 디렉터리를 끝날 때 지운다
testkit_tmp.track()

from master.context_search.paths import ProjectPaths            # noqa: E402
from master.context_synth import md, prompt, synth, verify      # noqa: E402
from master.graph import class_graph as cg, dependency as dep   # noqa: E402

PASS = FAIL = 0


def check(label: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  [완료] {label}")
    else:
        FAIL += 1
        print(f"  [실패] {label}" + (f" — {detail}" if detail else ""))


GOOD = """---
tags: [mission, runtime]
category: Gameplay/Mission/Runtime
related_classes:
  - AMonster: Source/Game/Monster.h
---

## 요약
AMonster는 미션 스포너와 연동해 스폰 트리거를 관리한다.

## 개선 필요 사항
없음
"""

HEADER = 'class AMonster : public AActor { void Tick(float d); };\n'


def make_project(root: Path) -> ProjectPaths:
    p = ProjectPaths(name="C", root=root / "C")
    (p.source / "Game").mkdir(parents=True, exist_ok=True)
    (p.source / "Game" / "Monster.h").write_text(HEADER, encoding="utf-8")
    (p.source / "Game" / "Monster.cpp").write_text(
        '#include "Monster.h"\nvoid AMonster::Tick(float d) {}\n', encoding="utf-8")
    p.context.mkdir(parents=True, exist_ok=True)
    return p


def _fixture_git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def _fixture_commit(repo: Path) -> str:
    _fixture_git(repo, "add", "-A")
    _fixture_git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "fixture")
    return _fixture_git(repo, "rev-parse", "HEAD")


def llm(*responses):
    """주입 LLM. 응답을 순서대로 돌려주고, 소진되면 마지막 것을 반복한다."""
    box = list(responses)

    def caller(url, payload):
        return box.pop(0) if len(box) > 1 else box[0]
    return caller


def honest_llm(url, payload):
    """프롬프트의 [실측] 클래스를 그대로 쓰는 정직한 모델.

    [중요] 이 픽스처가 필요한 이유: 앞선 판은 모든 파일에 같은 `AMonster` 문서를 돌려줬는데
    **사실 게이트가 그것을 "다른 파일을 서술한 문서" 로 정확히 거부했다.** 게이트가 맞다.
    """
    import re as _re
    m = _re.search(r"\[실측 — 이 파일이 정의하는 클래스[^\]]*\]\n((?:  - \w+\n?)+)",
                   payload["prompt"])
    names = _re.findall(r"- (\w+)", m.group(1)) if m else ["AMonster"]
    first = names[0]
    return (f"---\ntags: [x]\ncategory: a/b/c\nrelated_classes:\n"
            f"  - {first}: Source/Game/X.h\n---\n\n## 요약\n"
            f"{first} 은 게임 런타임에서 해당 기능을 담당한다. "
            f"{'다른 클래스로는 ' + ', '.join(names[1:4]) + ' 가 있다. ' if len(names) > 1 else ''}"
            f"검색 친화적으로 짧게 서술한다.\n\n## 개선 필요 사항\n없음\n")


def boom(url, payload):
    from master.work.generate import GenerateError
    raise GenerateError("브로커에 닿지 않는다: refused")


def injected_group(*args, caller, **kwargs):
    """형식·기록 검사는 한 cloud 레인을 주입해 정책 폴백과 분리한다."""
    return synth.synthesize_group(*args, caller=caller, model='agy',
        cli=lambda lane, text, timeout: caller('', {'prompt': text, 'model': lane}), **kwargs)


def injected_run(*args, caller, **kwargs):
    return synth.run(*args, caller=caller, model='agy',
        cli=lambda lane, text, timeout: caller('', {'prompt': text, 'model': lane}), **kwargs)


def quota_cli(*_args):
    return None, 'quota exhausted: usage limit reached'


def test_attempt_records(tmp):
    """가짜 LLM의 실제 원문·판정 연결, 원자적 파일·병렬 고유성을 확인한다."""
    import contextlib
    import io
    import json
    from concurrent.futures import ThreadPoolExecutor
    from unittest.mock import patch

    files = ["Source/Game/Monster.h", "Source/Game/Monster.cpp"]
    key = "Source/Game/Monster"
    p = make_project(tmp / "attempt-success")
    _fixture_git(p.repo, "init", "-q")
    commit = _fixture_commit(p.repo)
    seen = []
    raw = "```markdown\n" + GOOD + "```\n"
    def caller(_url, payload):
        seen.append(payload["prompt"])
        return raw
    real_finalize = md.finalize
    before_finalize = []
    def finalize(response, **kwargs):
        rows = [json.loads(f.read_text(encoding="utf-8"))
                for f in (p.root / "synth_attempts").glob("*.json")]
        before_finalize.append(rows[0]["raw"] == response and rows[0]["status"] == "received")
        return real_finalize(response, **kwargs)
    with patch.object(md, "finalize", side_effect=finalize):
        r = injected_group(p, key, files, caller=caller, commit=commit)
    rows = [json.loads(f.read_text(encoding="utf-8"))
            for f in (p.root / "synth_attempts").glob("*.json")]
    row = rows[0]
    check("응답 원문은 finalize 이전에 이미 기록", before_finalize == [True])
    check("성공 기록의 prompt/raw는 실제 호출과 글자 그대로 동일",
          r.written and row["prompt"] == seen[0] and row["raw"] == raw)
    check("사실 검증 대상 정규화 문서도 원문과 구별해 보존",
          row["normalized_doc"] == real_finalize(raw, commit=commit, sources=files)[0]
          and row["normalized_doc"] != raw)
    check("#272 저장된 문서 머리말에 sources 가 그룹 파일 그대로 남는다(정규화 뒤에도)",
          md.read_sources(synth.doc_path(p, key).read_text(encoding="utf-8")) == files)
    check("형식·사실·쓰기 결과가 동일 시도에 연결",
          len(rows) == 1 and row["format"]["ok"] and row["facts"]["ok"]
          and row["status"] == "written" and row["commit"] == commit
          and row["group"] == key and "AMonster" in row["declared"])
    check("합성 결과에서 실제 기록 파일을 찾을 수 있음", len(r.attempt_records) == 1
          and Path(r.attempt_records[0]).is_file())
    check("기록은 인증헤더·브로커봉투를 저장하지 않음",
          "headers" not in row and "Authorization" not in row and "broker" not in row)
    check("임시 파일이 남지 않고 원문 기록 권한은 0600",
          not list((p.root / "synth_attempts").glob("*.tmp"))
          and next((p.root / "synth_attempts").glob("*.json")).stat().st_mode & 0o777 == 0o600)

    p = make_project(tmp / "attempt-facts")
    r = injected_group(p, key, files, caller=llm(GOOD.replace("AMonster", "AOther")))
    row = json.loads(next((p.root / "synth_attempts").glob("*.json")).read_text(encoding="utf-8"))
    check("사실 거부에도 원문·거부근거 보존", not r.written
          and row["status"] == "facts_rejected" and row["format"]["ok"]
          and not row["facts"]["ok"] and row["facts"]["reason"])

    p = make_project(tmp / "attempt-chain")
    bad = "형식 없는 응답 그대로\n" * 10
    responses = iter((bad, GOOD))
    r = synth.synthesize_group(p, key, files, caller=llm(GOOD),
                               cli=lambda *_: next(responses))
    rows = [json.loads(f.read_text(encoding="utf-8"))
            for f in (p.root / "synth_attempts").glob("*.json")]
    by_model = {row["model"]: row for row in rows}
    check("형식 거부·대체 통과를 모델별 독립 원문으로 기록", r.written and len(rows) == 2
          and by_model['agy']["raw"] == bad
          and by_model['agy']["status"] == "format_rejected"
          and by_model['agy']["facts"] is None
          and by_model['codex']["status"] == "written")

    p = make_project(tmp / "attempt-error")
    r = injected_group(p, key, files, caller=boom)
    row = json.loads(next((p.root / "synth_attempts").glob("*.json")).read_text(encoding="utf-8"))
    check("생성 오류는 원문 없음과 transport_error를 명시", not r.written
          and row["status"] == "transport_error" and row["raw"] is None
          and not row["raw_received"] and "refused" in row["error"])
    check("실패 종료시각을 기록", row["finished_at"] >= row["started_at"])

    p = make_project(tmp / "attempt-dry")
    before = sorted(str(f.relative_to(p.root)) for f in p.root.rglob("*") if f.is_file())
    r = injected_group(p, key, files, caller=llm(GOOD), dry_run=True)
    after = sorted(str(f.relative_to(p.root)) for f in p.root.rglob("*") if f.is_file())
    check("dry-run은 기록 디렉토리·파일도 쓰지 않음",
          r.dry_ok and before == after and not (p.root / "synth_attempts").exists())

    p = make_project(tmp / "attempt-parallel")
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda n: injected_group(
            p, f"Source/Game/parallel{n}", files, caller=llm(GOOD)), range(4)))
    rows = [json.loads(f.read_text(encoding="utf-8"))
            for f in (p.root / "synth_attempts").glob("*.json")]
    check("병렬 시도도 고유파일로 서로 덮지 않음", all(r.written for r in results)
          and len(rows) == 4 and len({row["attempt_id"] for row in rows}) == 4)

    p = make_project(tmp / "attempt-write-error")
    (p.root / "synth_attempts").write_text("cannot create directory", encoding="utf-8")
    with contextlib.redirect_stderr(io.StringIO()) as logs:
        r = injected_group(p, key, files, caller=llm(GOOD))
    check("기록 실패는 로그에 남고 합성 판정은 유지",
          r.written and "[attempt] 기록 실패" in logs.getvalue())


def test_gemini_primary(tmp):
    """#840 quota와 본문 실패를 구분하고 cloud-only 재검증 경계를 잰다."""
    import json
    files = ["Source/Game/Monster.h", "Source/Game/Monster.cpp"]
    key = "Source/Game/Monster"
    scenarios = [
        ('agy-ok', {'agy': GOOD}, ['agy'], 'agy'),
        ('codex-ok', {'agy': 'broken', 'codex': GOOD}, ['agy', 'codex'], 'codex'),
        ('quota-claude', {'agy': quota_cli(), 'codex': quota_cli(), 'claude': GOOD},
         ['agy', 'codex', 'claude'], 'claude'),
        ('quota-local', {lane: quota_cli() for lane in ('agy', 'codex', 'claude')},
         ['agy', 'codex', 'claude', synth.LOCAL_MODEL], synth.LOCAL_MODEL),
        ('format-stop', {'agy': 'quota exhausted', 'codex': 'broken'}, ['agy', 'codex'], ''),
        ('facts-stop', {'agy': GOOD.replace('AMonster', 'AOther'),
                        'codex': GOOD.replace('AMonster', 'AOther')}, ['agy', 'codex'], ''),
        ('transport-stop', {'agy': (None, 'connection refused'),
                            'codex': (None, 'connection refused')}, ['agy', 'codex'], ''),
    ]
    for name, responses, expected, model in scenarios:
        p = make_project(tmp / name)
        calls = []
        def cli(lane, *_):
            calls.append(lane)
            return responses[lane]
        def local(_, payload):
            calls.append(payload['model'])
            return GOOD
        result = synth.synthesize_group(p, key, files, caller=local, cli=cli)
        check(name + ': 호출 순서와 최종 판정', calls == expected
              and result.model == model and result.written == bool(model), str(calls))
        rows = [json.loads(f.read_text()) for f in (p.root / 'synth_attempts').glob('*.json')]
        check(name + ': 실제 호출만 기록', len(rows) == len(expected))
        if model:
            body = synth.doc_path(p, key).read_text()
            check(name + ': 재검증 표시는 로컬 결과에만 남음',
                  result.needs_revalidation == (model == synth.LOCAL_MODEL)
                  and ('needs_revalidation: true' in body) == (model == synth.LOCAL_MODEL))
    p = make_project(tmp / 'cloud-only')
    calls = []
    result = synth.synthesize_group(p, key, files, cloud_only=True,
        cli=quota_cli, caller=lambda *_: calls.append('local'))
    check('cloud_only는 세 cloud quota에도 로컬을 부르지 않음',
          not result.passed and calls == []
          and [a['lane'] for a in result.policy_attempts] == ['agy', 'codex', 'claude'])
    result = synth.synthesize_group(p, key, files, caller=llm(GOOD), dry_run=True)
    check('caller-only 주입은 quota 증거가 없어 로컬 사용 금지', not result.passed)
    result = synth.synthesize_group(p, key, files, caller=llm(GOOD),
                                    model=synth.LOCAL_MODEL, dry_run=True)
    check('명시 local 모델도 quota 정책을 우회할 수 없음', not result.passed)
    for field in ('expected_source_fingerprint', 'expected_artifact_fingerprint'):
        out = synth.doc_path(p, key)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(GOOD)
        result = synth.synthesize_group(p, key, files, cli=lambda *_: GOOD,
            caller=llm(GOOD), **{field: 'stale-fingerprint'})
        check(field + ': 오래된 재검증은 원본 보존',
              not result.written and out.read_text() == GOOD)


def test_per_lane_prompt(tmp):
    """#782 프롬프트 차이는 세 cloud quota 뒤 로컬 경로에서도 유지된다."""
    import json
    from unittest.mock import patch
    files = ['Source/Game/Monster.h', 'Source/Game/Monster.cpp']
    key = 'Source/Game/Monster'
    marker = 'TAIL_MARKER_782'
    big_header = HEADER + ''.join(f'// 채움 줄 {i:04d} 상한을 넘기는 주석\n'
                                  for i in range(400)) + f'// {marker}\n'
    p = make_project(tmp / 'lane-quota')
    (p.source / 'Game' / 'Monster.h').write_text(big_header)
    sent, builds = {}, []
    def cli(lane, text, timeout):
        sent[lane] = text
        return quota_cli()
    def local(url, payload):
        sent[payload['model']] = payload['prompt']
        return honest_llm(url, payload)
    real_build = prompt.build
    def counting(**kwargs):
        builds.append(kwargs.get('limit'))
        return real_build(**kwargs)
    with patch.object(synth.prompt_mod, 'build', side_effect=counting):
        result = synth.synthesize_group(p, key, files, caller=local, cli=cli)
    check('세 cloud quota 뒤 로컬 통과', result.written
          and list(sent) == ['agy', 'codex', 'claude', synth.LOCAL_MODEL])
    check('cloud 원본 전문, local 상한 유지',
          big_header in sent['agy'] and marker not in sent[synth.LOCAL_MODEL])
    check('cloud 프롬프트 공유 및 종류당 1회 생성',
          sent['agy'] == sent['codex'] == sent['claude']
          and builds == [None, prompt.CONTENT_LIMIT], str(builds))
    check('prompt_chars는 최종 로컬 프롬프트 길이',
          result.prompt_chars == len(sent[synth.LOCAL_MODEL]))
    bodies = {f: synth.source_text.read(p.repo / f).text for f in files}
    grounding = synth.collect_grounding(p, files)
    grounding.related = []
    limited, _ = synth._prompt_bodies(p, bodies, prompt.CONTENT_LIMIT)
    expected = prompt.build(files=files, bodies=limited, grounding=grounding,
                            existing='', limit=prompt.CONTENT_LIMIT)
    check('로컬 프롬프트는 종전 구성과 동일', sent[synth.LOCAL_MODEL] == expected)
    rows = {row['model']: row for row in (json.loads(f.read_text())
            for f in (p.root / 'synth_attempts').glob('*.json'))}
    check('시도별 prompt_limit 및 원문 연결', all(rows[lane]['prompt_limit'] is None
          and rows[lane]['prompt'] == sent[lane] for lane in ('agy', 'codex', 'claude'))
          and rows[synth.LOCAL_MODEL]['prompt_limit'] == prompt.CONTENT_LIMIT)
    p = make_project(tmp / 'lane-custom-limit')
    (p.source / 'Game' / 'Monster.h').write_text(big_header)
    sent = {}
    result = synth.synthesize_group(p, key, files, caller=local, cli=cli,
                                    content_limit=6000, dry_run=True)
    check('명시 상한 6000도 quota 뒤 로컬에 적용', result.passed
          and len(sent[synth.LOCAL_MODEL]) > 6000 and marker not in sent[synth.LOCAL_MODEL])
    p = make_project(tmp / 'lane-py')
    pyfile = 'Source/Game/mod.py'
    src = 'def alpha(x):\n' + ''.join(f'    y{i} = x + {i}\n' for i in range(400))
    src += '    return x\n\n# ' + marker + '\n'
    (p.repo / pyfile).write_text(src)
    sent = {}
    with patch.object(synth, '_index_only', return_value=True):
        # 이 검사는 프롬프트 구조를 보며 사실 게이트 통과를 요구하지 않는다.
        synth.synthesize_group(p, 'Source/Game/mod', [pyfile], caller=local, cli=cli,
                                dry_run=True)
    check('비UE cloud는 원본, local은 구조 요약', src in sent['agy']
          and 'y399 = x + 399' not in sent[synth.LOCAL_MODEL])


def _doc_lookup_guard() -> list[str]:
    """`#272` — 문서↔소스를 이름·경로로 짐작하는 코드가 다시 들어오면 이름을 돌려준다.

    규칙은 `md.group_key`·`md.doc_rel`(소스→문서)과 머리말 `sources`(문서→소스) 하나다.
    `search_usefulness.py` 는 `.py` 전용 경로라 #272 비범위로 남겨 둔다.
    """
    import re as _re
    patterns = (
        _re.compile(r"""rglob\(\s*f["'][^"']*\{[^}]*stem[^}]*\}\.md["']"""),
        _re.compile(r"""with_suffix\(\s*["']\.md["']\s*\)"""),
        _re.compile(r"""f["']\{[^}]*parent\s*/\s*[^}]*stem\}\.md["']"""),
    )
    allowed = {"master/search_usefulness.py"}
    # 「부모 폴더 / 파일 이름」으로 그룹 키를 직접 만드는 코드(여러 줄 포함). 허용은 둘뿐이다:
    #   regroup.legacy_key — 옛 문서를 찾는 이관 전용 · context_audit.is_dir_named — 문서 옆 디렉토리 판정
    key_re = _re.compile(r"\.parent\s*\n?\s*/\s*[^\n]*?\.stem\b")
    key_allowed = {("master/context_synth/regroup.py", "return str(p.parent / p.stem)"),
                   ("master/context_search/context_audit.py",
                    "return (md_path.parent / md_path.stem).is_dir()")}
    hits = []
    for path in sorted((_ROOT / "master").rglob("*.py")):
        rel = path.relative_to(_ROOT).as_posix()
        if path.name.startswith("test_") or rel in allowed:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for no, line in enumerate(text.splitlines(), 1):
            if any(p.search(line) for p in patterns):
                hits.append(f"{rel}:{no}: {line.strip()}")
        for m in key_re.finditer(text):
            no = text.count("\n", 0, m.start()) + 1
            line = text.splitlines()[no - 1].strip()
            if (rel, line) not in key_allowed:
                hits.append(f"{rel}:{no}: {line}")
    return hits


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="ax-synth-test-"))
    FILES = ["Source/Game/Monster.h", "Source/Game/Monster.cpp"]

    print("\n[1] 그룹핑 — .h/.cpp 가 한 문서를 공유한다")
    g = synth.group(FILES + ["Source/Game/Boss.h"])
    check("stem 단위로 묶는다", set(g) == {"Source/Game/Monster", "Source/Game/Boss"}, str(g))
    check("[중요] 헤더가 먼저 (인터페이스 → 구현)",
          g["Source/Game/Monster"][0].endswith(".h"), str(g["Source/Game/Monster"]))
    check("다른 디렉토리의 같은 stem 은 다른 그룹",
          len(synth.group(["A/X.h", "B/X.h"])) == 2)

    print("\n[1-1] #272 — Public/Private 로 갈린 짝은 한 그룹, 모듈 간 동명은 따로")
    split = ["Source/Ed/Public/Beacon.h", "Source/Ed/Private/Beacon.cpp"]
    g = synth.group(split)
    check("Public/.h 와 Private/.cpp 가 한 그룹(키에서 그 단계만 빠진다)",
          g == {"Source/Ed/Beacon": split}, str(g))
    g = synth.group(["Source/Ed/Public/Sub/X.h", "Source/Ed/Private/Sub/X.cpp"])
    check("하위 폴더가 있어도 같은 자리끼리 묶인다", list(g) == ["Source/Ed/Sub/X"], str(g))
    g = synth.group(["Source/M1/Public/G.h", "Source/M2/Private/G.cpp",
                     "Source/M1/G.h", "Source/M2/G.h"])
    check("[중요] 다른 모듈의 같은 이름은 합치지 않는다",
          set(g) == {"Source/M1/G", "Source/M2/G"} and all(
              {Path(f).parts[1] for f in fs} == {k.split("/")[1]} for k, fs in g.items()), str(g))
    check("갈리지 않은 짝의 키는 그대로", md.group_key("Source/Game/Monster.cpp") == "Source/Game/Monster")
    check("루트 파일 키", md.group_key("X.h") == "X" and md.doc_rel("Public/X.h") == "X.md")
    repo = tmp / "pair-repo"
    for f in split + ["Source/Other/Private/Beacon.cpp"]:
        (repo / f).parent.mkdir(parents=True, exist_ok=True)
        (repo / f).write_text("// x\n")
    done = synth.complete_group(repo, "Source/Ed/Beacon", ["Source/Ed/Public/Beacon.h"])
    check("변경된 헤더 하나로도 Private/ 의 짝을 디스크에서 채운다", done == split, str(done))
    done = synth.complete_group(repo, "Source/Ed/Beacon", ["Source/Ed/Private/Beacon.cpp"])
    check("반대 방향(구현만 바뀜)도 채운다", done == split, str(done))

    hits = _doc_lookup_guard()
    check("[중요] #272 문서↔소스를 이름·경로로 짐작하는 코드가 없다(md.doc_rel·sources 만)",
          not hits, "\n".join(hits))

    print("\n[1-3] #272 — 소스→문서는 규칙 하나, 남의 문서·이름 같은 문서를 집지 않는다")
    from master.context_search import context_audit
    from master.context_synth import issue_classifier
    from master.ontology import stale
    p = make_project(tmp / "doc-map")
    for f in split + ["Source/Other/Private/Beacon.cpp"]:
        (p.repo / f).parent.mkdir(parents=True, exist_ok=True)
        (p.repo / f).write_text("// x\n")
    mine = md.stamp(GOOD + "\n## 코멘트\n- [리뷰] 내 지적 MyNote\n", commit="abc123", sources=split)
    (p.context / "Source/Ed").mkdir(parents=True, exist_ok=True)
    (p.context / "Source/Ed/Beacon.md").write_text(mine)
    other = md.stamp(GOOD + "\n## 코멘트\n- [리뷰] 남의 지적 OtherNote\n", commit="zzz999",
                     sources=["Source/Other/Private/Beacon.cpp"])
    (p.context / "Source/Other").mkdir(parents=True, exist_ok=True)
    (p.context / "Source/Other/Beacon.md").write_text(other)
    check("stale: 합친 문서의 워터마크를 두 소스 모두 읽는다",
          stale.latest_commit(p, split[0]) == "abc123" and stale.latest_commit(p, split[1]) == "abc123")
    (p.context / "Source/Ed/Beacon.md").write_text(md.stamp(mine, sources=[split[0]]))
    check("[중요] stale: sources 에 없는 소스는 그 문서의 워터마크를 빌리지 않는다(-1)",
          stale.latest_commit(p, split[1]) == stale.MISSING)
    (p.context / "Source/Ed/Beacon.md").write_text(mine)
    text = issue_classifier.doc_text_for_source(p.context, split[1])
    check("[중요] 코멘트는 그 소스의 문서에서만 — 다른 모듈의 같은 이름 문서를 집지 않는다",
          "MyNote" in text and "OtherNote" not in text)
    check("문서가 다른 소스를 반영하면 쓰지 않는다",
          issue_classifier.doc_text_for_source(p.context, "Source/Ed/Public/Nope.h") == "")
    check("audit: sources 가 실재하면 present",
          context_audit.source_state(p.context / "Source/Ed/Beacon.md", p.repo) == "present")
    (p.context / "Source/Ghost.md").write_text(md.stamp(GOOD, sources=["Source/Gone.h"]))
    (p.context / "Source/Legacy.md").write_text(GOOD)
    check("audit: 적힌 소스가 없으면 missing(좀비)",
          context_audit.source_state(p.context / "Source/Ghost.md", p.repo) == "missing")
    check("audit: sources 칸이 없으면 unknown — 경로로 짐작하지 않는다",
          context_audit.source_state(p.context / "Source/Legacy.md", p.repo) == "unknown")
    res = context_audit.audit(p.context, p.repo)
    check("audit: 좀비는 orphan_stem, 대응 불명은 unmapped 목록(내용 분류는 그대로)",
          "Source/Ghost.md" in res["categories"]["orphan_stem"]
          and "Source/Legacy.md" in res["unmapped"]
          and "Source/Legacy.md" not in res["categories"]["orphan_stem"], str(res)[:400])

    print("\n[1-4] #272 — regroup: 드라이런은 쓰지 않고, 적용·재합성은 계획대로")
    from master.context_synth import regroup
    from types import SimpleNamespace
    p = make_project(tmp / "regroup")
    srcs = ["Source/Ed/Public/A.h", "Source/Ed/Private/A.cpp",      # 합칠 짝
            "Source/Ed/Public/B.h",                                  # 이동만
            "Source/Game/C.h", "Source/Game/C.cpp"]                  # sources 기입만
    for rel, body in (("Source/Ed/Public/A.md", GOOD + "\n## 코멘트\n- [리뷰] 헤더쪽 메모\n"),
                      ("Source/Ed/Private/A.md", GOOD + "\n## 코멘트\n- [방향] 구현쪽 메모\n"),
                      ("Source/Ed/Public/B.md", GOOD), ("Source/Game/C.md", GOOD),
                      ("_domains/Ed.md", "# Ed\n- Source/Ed/Public/A.md\n- Source/Ed/Public/B.md\n- Source/Game/C.md\n")):
        (p.context / rel).parent.mkdir(parents=True, exist_ok=True)
        (p.context / rel).write_text(body, encoding="utf-8")
    before = {f: f.read_text() for f in p.context.rglob("*.md")}
    pl = regroup.plan(p, srcs)
    check("계획: 기입 1 · 이동 1 · 합칠 짝 1(반쪽 2) · 도메인 참조 2",
          (len(pl.stamp), len(pl.move), len(pl.merge), len(pl.merge[0][2]), len(pl.domain_refs))
          == (1, 1, 1, 2, 2), pl.summary())
    check("[중요] 드라이런(plan)은 아무것도 쓰지 않는다",
          {f: f.read_text() for f in p.context.rglob("*.md")} == before)
    regroup.apply(p, pl)
    check("apply: 이동 문서에 sources 가 붙고 옛 경로는 없다",
          md.read_sources((p.context / "Source/Ed/B.md").read_text()) == ["Source/Ed/Public/B.h"]
          and not (p.context / "Source/Ed/Public/B.md").exists())
    check("apply: 경로 그대로인 문서는 sources 만",
          md.read_sources((p.context / "Source/Game/C.md").read_text()) == srcs[3:])
    dom = (p.context / "_domains/Ed.md").read_text()
    check("apply: 도메인 참조는 이동분만 바뀐다(합칠 짝은 재합성 뒤)",
          "Source/Ed/B.md" in dom and "Source/Ed/Public/A.md" in dom, dom)
    seen = {}
    def fake(paths, key, files):
        seen["seed"] = (paths.context / f"{key}.md").read_text()
        doc = md.stamp(md.merge_comments(GOOD, seen["seed"]), sources=files)
        (paths.context / f"{key}.md").write_text(doc)
        return SimpleNamespace(written=True, reason="")
    res = regroup.regen(p, regroup.plan(p, srcs), synthesize=fake)
    check("regen: 씨앗에 두 반쪽의 코멘트가 모인다",
          "헤더쪽 메모" in seen["seed"] and "구현쪽 메모" in seen["seed"], seen.get("seed", "")[-200:])
    check("regen: 한 문서 + sources 두 줄, 옛 반쪽 삭제, 도메인 참조 치환",
          res["written"] == 1
          and md.read_sources((p.context / "Source/Ed/A.md").read_text()) == srcs[:2]
          and not (p.context / "Source/Ed/Public/A.md").exists()
          and not (p.context / "Source/Ed/Private/A.md").exists()
          and "- Source/Ed/A.md" in (p.context / "_domains/Ed.md").read_text())
    check("verify: 처분 뒤 어긋남 0", regroup.verify(p, srcs) == [], str(regroup.verify(p, srcs)))
    p3 = make_project(tmp / "regroup-subdir")
    sub = ["Source/Ed/Public/Vis/V.h", "Source/Ed/Private/Vis/V.cpp"]
    for rel in ("Source/Ed/Public/Vis/V.md", "Source/Ed/Private/Vis/V.md"):
        (p3.context / rel).parent.mkdir(parents=True, exist_ok=True)
        (p3.context / rel).write_text(GOOD)
    res = regroup.regen(p3, regroup.plan(p3, sub), synthesize=fake)
    check("[중요] regen: 하위 폴더 짝(Public/Vis·Private/Vis)도 새 폴더를 만들고 합친다 — C5 실측 회귀",
          res["written"] == 1 and md.read_sources((p3.context / "Source/Ed/Vis/V.md").read_text()) == sub
          and regroup.verify(p3, sub) == [], str(res))
    p2 = make_project(tmp / "regroup-fail")
    for rel in ("Source/Ed/Public/A.md", "Source/Ed/Private/A.md"):
        (p2.context / rel).parent.mkdir(parents=True, exist_ok=True)
        (p2.context / rel).write_text(GOOD)
    res = regroup.regen(p2, regroup.plan(p2, srcs[:2]),
                        synthesize=lambda *_a: SimpleNamespace(written=False, reason="게이트 거부"))
    check("[중요] regen 실패: 옛 반쪽 유지 · 씨앗 제거 · 실패로 센다",
          len(res["failed"]) == 1 and (p2.context / "Source/Ed/Public/A.md").exists()
          and not (p2.context / "Source/Ed/A.md").exists())
    check("verify 는 처분 전 상태를 어긋남으로 센다", len(regroup.verify(p2, srcs[:2])) >= 2)

    def halves(tag, domain="# Ed\n- Source/Ed/Public/A.md\n"):
        q = make_project(tmp / tag)
        for rel, body in (("Source/Ed/Public/A.md", GOOD), ("Source/Ed/Private/A.md", GOOD),
                          ("_domains/Ed.md", domain)):
            (q.context / rel).parent.mkdir(parents=True, exist_ok=True)
            (q.context / rel).write_text(body, encoding="utf-8")
        return q
    calls = []
    q = halves("regroup-limit0")
    res = regroup.regen(q, regroup.plan(q, srcs[:2]), limit=0,
                        synthesize=lambda *a: calls.append(a) or fake(*a))
    check("[중요] #1290 R765-5 — --limit 0 은 재합성 0건(상용 호출 0)", calls == [] and res["written"] == 0, str(res))
    try:
        regroup.regen(q, regroup.plan(q, srcs[:2]), limit=-1, synthesize=fake)
        neg = "통과"
    except ValueError:
        neg = "ValueError"
    check("#1290 R765-5 — 음수 limit 은 ValueError", neg == "ValueError", neg)
    q = halves("regroup-raise")

    def raising(*_a):
        raise RuntimeError("합성기 죽음")
    res = regroup.regen(q, regroup.plan(q, srcs[:2]), synthesize=raising)
    check("[중요] #1290 R765-4 — 합성 예외는 실패로 센다 · 씨앗 제거 · 옛 반쪽 유지",
          len(res["failed"]) == 1 and "RuntimeError" in res["failed"][0][1]
          and not (q.context / "Source/Ed/A.md").exists() and (q.context / "Source/Ed/Public/A.md").exists(), str(res))
    q = make_project(tmp / "regroup-skip")
    for rel, body in (("Source/Ed/Public/B.md", GOOD), ("Source/Ed/B.md", GOOD),
                      ("_domains/Ed.md", "# Ed\n- Source/Ed/Public/B.md\n")):
        (q.context / rel).parent.mkdir(parents=True, exist_ok=True)
        (q.context / rel).write_text(body, encoding="utf-8")
    pl = regroup.plan(q, ["Source/Ed/Public/B.h"])
    pl.move = [("Source/Ed/Public/B.md", "Source/Ed/B.md", ["Source/Ed/Public/B.h"])]
    pl.domain_refs = [("_domains/Ed.md", "Source/Ed/Public/B.md", "Source/Ed/B.md")]
    regroup.apply(q, pl)
    check("[중요] #1290 R765-6 — 건너뛴 이동은 도메인 참조를 바꾸지 않는다",
          "- Source/Ed/Public/B.md" in (q.context / "_domains/Ed.md").read_text())
    q = halves("regroup-dup", "# Ed\n- Source/Ed/Public/A.md\n- Source/Ed/Private/A.md\n- Source/Game/C.md\n")
    regroup.regen(q, regroup.plan(q, srcs[:2]), synthesize=fake)
    dom = (q.context / "_domains/Ed.md").read_text()
    check("#1290 R765-8 — 두 반쪽 참조는 새 경로 한 줄 · 다른 줄은 그대로",
          dom.count("- Source/Ed/A.md") == 1 and "- Source/Game/C.md" in dom, dom)

    print("\n[1-2] #272 — 머리말 sources: 코드가 적고, 없으면 대응 불명(None)")
    check("sources 칸이 없으면 None — 짐작하지 않는다", md.read_sources(GOOD) is None)
    doc, verdict = md.finalize(GOOD, sources=split)
    check("finalize 가 sources 를 적고 게이트(YAML)를 통과한다",
          verdict.ok and md.read_sources(doc) == split and md.check(doc).ok, doc[:300])
    again = md.stamp(doc, sources=["Source/Ed/Public/Beacon.h"])
    check("다시 찍으면 한 줄만 바뀐다", again.count("sources:") == 1
          and md.read_sources(again) == ["Source/Ed/Public/Beacon.h"])
    check("sources 는 content_hash 에 들어가지 않는다",
          md.content_hash(doc) == md.content_hash(md.stamp(GOOD)))
    check("깨진 sources 값은 None",
          md.read_sources(doc.replace(md.read_sources(doc)[0], 'x"')) is None)

    print("\n[2] [중요] σ.7 — 펜스와 도입부를 벗긴다 (실측 43% 손상)")
    check("```markdown 펜스 제거",
          md.strip_wrapper("```markdown\n" + GOOD.strip() + "\n```").startswith("---"))
    check("언어 없는 펜스도 제거",
          md.strip_wrapper("```\n" + GOOD.strip() + "\n```").startswith("---"))
    check("자연어 도입부 제거",
          md.strip_wrapper("아래에 MD 를 작성했습니다.\n\n" + GOOD).startswith("---"))
    check("정상 문서는 그대로", md.strip_wrapper(GOOD).startswith("---"))

    print("\n[3] [중요] σ.7-B — 저장 전 게이트. 거부는 실패가 아니라 보류다")
    check("너무 짧으면 거부", not md.check("---\ntags: []\n---\n").ok)
    # `#969` 13 (R349-4 · R350-4) — problem 속성이 없는 YAMLError(ReaderError 등)도 판정으로 끝난다
    import yaml as _yaml
    _real = _yaml.safe_load
    _yaml.safe_load = lambda *_a, **_k: (_ for _ in ()).throw(_yaml.YAMLError("읽기 오류"))
    try:
        try:
            _c = md.check("---\ntags: [a]\ncategory: x/y\n---\n" + "본문 " * 40)
            _got = (_c.ok, _c.reason)
        except Exception as _e:                              # noqa: BLE001
            _got = f"{type(_e).__name__}: {_e}"
    finally:
        _yaml.safe_load = _real
    check("#969 13 problem 없는 YAMLError → 실패 판정·사유", isinstance(_got, tuple) and _got[0] is False
          and "읽기 오류" in _got[1], str(_got))
    check("  사유가 남는다", "짧다" in md.check("---\n").reason)
    c = md.check("설명만 있고 frontmatter 가 없다. " * 5)
    check("frontmatter 없으면 거부", not c.ok and "frontmatter" in c.reason, c.reason)
    check("  preview 를 남긴다 (원인 추적용)", len(c.preview) > 10, c.preview)
    check("닫히지 않은 frontmatter 도 거부",
          not md.check("---\ntags: [a]\ncategory: x/y/z\n" + "본문 " * 20).ok)
    check("정상은 통과", md.check(GOOD).ok)

    print("\n[3-1] [중요] 닫는 `---` 누락은 결정적으로 복구한다 (14b 실측 실패)")
    UNCLOSED = GOOD.replace("---\n\n## 요약", "\n## 요약", 1)
    check("  재현: 닫는 줄이 없으면 게이트가 거부", not md.check(UNCLOSED).ok)
    fixed = md.repair_frontmatter(UNCLOSED)
    check("복구된다", md.check(fixed).ok, md.check(fixed).reason)
    check("  필드가 보존된다", "tags: [mission, runtime]" in fixed and "AMonster" in fixed)
    check("  본문이 보존된다", "## 요약" in fixed and "스폰 트리거" in fixed)
    check("이미 닫힌 문서는 건드리지 않는다", md.repair_frontmatter(GOOD) == GOOD.strip())
    check("[중요] `##` 제목이 없으면 손대지 않는다 (경계를 모른다)",
          md.repair_frontmatter("---\ntags: [a]\n본문뿐") == "---\ntags: [a]\n본문뿐")
    check("[중요] `---` 로 시작 안 하면 손대지 않는다",
          md.repair_frontmatter("본문\n## 요약\nx") == "본문\n## 요약\nx")
    check("strip_wrapper 가 복구까지 한다", md.check(md.strip_wrapper(UNCLOSED)).ok)
    doc_u, v_u = md.finalize(UNCLOSED, commit="zz99")
    check("finalize 도 통과시키고 스탬프한다",
          v_u.ok and "source_commit: zz99" in doc_u, v_u.reason)

    print("\n[3-2] #666 — 여는 구분선·양쪽 구분선 누락은 필드를 지키며 복구한다")
    existing_comments = GOOD + "\n## 코멘트\n- 사람이 남긴 설계 근거\n"
    reference, reference_v = md.finalize(GOOD, existing=existing_comments, commit="c666")
    for label, raw in (("여는 줄만 누락", GOOD.removeprefix("---\n")),
                       ("양쪽 줄 누락", UNCLOSED.removeprefix("---\n"))):
        check(f"{label}: 원문은 게이트 거부", not md.check(raw).ok)
        repaired = md.repair_frontmatter(raw)
        check(f"{label}: 메타데이터·본문 전체 보존",
              repaired == GOOD.strip(), repaired)
        document, verdict = md.finalize(raw, existing=existing_comments, commit="c666")
        check(f"{label}: 저장 가능한 정상 문서와 동일",
              reference_v.ok and verdict.ok and document == reference, verdict.reason)
        check(f"{label}: 해시·리비전·개발자 코멘트 보존",
              md.content_hash(document) == md.content_hash(reference)
              and md.read_source_commit(document) == "c666"
              and "사람이 남긴 설계 근거" in document)
        fenced, fenced_verdict = md.finalize("```markdown\n" + raw.strip() + "\n```",
                                             existing=existing_comments, commit="c666")
        check(f"{label}: 펜스 응답도 필드 유실 없이 복구",
              fenced_verdict.ok and fenced == reference)

    MISSING_OPEN = GOOD.removeprefix("---\n")
    for label, raw in (
            ("깨진 태그 배열", MISSING_OPEN.replace("[mission, runtime]", "[mission, runtime")),
            ("깨진 태그 따옴표", MISSING_OPEN.replace("[mission, runtime]", "['mission, runtime]")),
            ("메타데이터 사이 설명", MISSING_OPEN.replace("category:", "여기는 설명이다.\ncategory:")),
            ("중복 필드", MISSING_OPEN.replace("category:", "tags: [other]\ncategory:")),
            ("경계 제목 없음", MISSING_OPEN.split("## 요약")[0] + "설명 본문 " * 10),
            ("메타데이터처럼 보이는 설명", "tags: 설명\ncategory: 예시\n\n## 요약\n" + "설명 " * 30),
            ("중간 구분선", MISSING_OPEN.replace("category:", "---\ncategory:"))):
        refused_doc, refused_verdict = md.finalize(raw, existing=existing_comments, commit="c666")
        check(f"{label}: 손상을 정상으로 위장하지 않는다",
              refused_doc == "" and not refused_verdict.ok, refused_verdict.reason)

    check("정상 문서와 자연어 도입부는 기존 결과 유지",
          md.strip_wrapper(GOOD) == GOOD.strip()
          and md.strip_wrapper("아래에 MD 를 작성했습니다.\n\n" + GOOD) == GOOD.strip())

    print("\n[4] [중요] 게이트가 스탬프보다 앞 (원본 사고의 핵심)")
    doc, v = md.finalize("```markdown\n" + GOOD.strip() + "\n```", commit="abc123")
    check("펜스 벗기고 통과", v.ok and doc.startswith("---"))
    check("  content_hash 가 새겨진다", "content_hash: " in doc, doc[:200])
    check("  source_commit 이 새겨진다", "source_commit: abc123" in doc)
    bad_doc, bad_v = md.finalize("망가진 응답", commit="abc123")
    check("게이트 실패면 빈 문서 + 사유", bad_doc == "" and not bad_v.ok, bad_v.reason)

    print("\n[5] [중요] `## 코멘트` 는 개발자 것이다")
    existing = GOOD + "\n## 코멘트\n- 이건 의도된 설계다 (개발자)\n"
    doc2, _ = md.finalize(GOOD, existing=existing, commit="c1")
    check("재생성이 코멘트를 지우지 않는다", "의도된 설계다" in doc2, doc2[-120:])
    doc3, _ = md.finalize(GOOD.replace("없음", "없음") + "\n## 코멘트\n- LLM 이 지어낸 것\n",
                          existing=existing, commit="c1")
    check("[중요] LLM 이 만든 코멘트는 버리고 기존 것을 쓴다",
          "지어낸" not in doc3 and "의도된 설계다" in doc3, doc3[-160:])
    h1 = md.content_hash(doc2)
    h2 = md.content_hash(doc2.replace("의도된 설계다", "코멘트를 고쳤다"))
    check("[중요] 코멘트 변경이 해시를 바꾸지 않는다 (재색인 유발 금지)", h1 == h2)
    check("  본문 변경은 해시를 바꾼다",
          md.content_hash(doc2.replace("스폰 트리거", "다른 내용")) != h1)

    print("\n[6] [중요] source_commit — 중 1.3 stale 판정의 한쪽")
    check("없으면 -1 (첫 배포 전체 재합성 폭주 방지)", md.read_source_commit(GOOD) == "-1")
    stamped = md.stamp(GOOD, commit="deadbeef")
    check("읽어낸다", md.read_source_commit(stamped) == "deadbeef")
    check("[중요] 빈 커밋은 기존 값을 지우지 않는다",
          md.read_source_commit(md.stamp(stamped, commit="")) == "deadbeef")
    check("갱신은 교체한다", md.read_source_commit(md.stamp(stamped, commit="f00d")) == "f00d")

    print("\n[7] 근거 조립 — 없는 것은 없다고 적는다")
    gr = prompt.Grounding(declared_classes=["AMonster"],
                          ancestors={"AMonster": ["AActor", "UObject"]},
                          dependents=["Source/Game/Boss.h"])
    r = gr.render()
    check("실측 클래스를 적는다", "AMonster" in r)
    check("상속 사슬을 주고 추측을 금지한다", "AActor → UObject" in r and "추측하지 말고" in r)
    check("역방향 근사 경고를 붙인다", "근사" in r)
    check("[중요] 도메인 규범이 없다고 명시한다", "_없음 — 마일스톤 2 의 중 1.3" in r)
    p_txt = prompt.build(files=FILES, bodies={f: "code" for f in FILES}, grounding=gr)
    check("프롬프트가 복사할 가짜 이름·태그 없이 빈 형식을 준다",
          "tags: []" in p_txt and "related_classes: []" in p_txt
          and "UExampleComponent" not in p_txt and "예: 미션, 스폰" not in p_txt)
    check("[중요] 한글 태그 병기를 지시한다 (사용자 지시 2026-08-17)",
          "한글 개념 태그 2~4개를 병기" in p_txt)
    check("범용어 태그 금지를 지시한다", "범용어는 태그가 아니다" in p_txt)
    check("[중요] 펜스로 감싸지 말라고 지시한다", "펜스로" in p_txt)
    check("코멘트를 만들지 말라고 지시한다", "## 코멘트\" 섹션은 절대 생성하지 마" in p_txt)
    check("🔴 #637 「개선 필요 사항」 절을 요구하지 않는다", "개선 필요 사항" not in p_txt)
    for name, src, role in (
        ("mat", "struct mat { double v[9]; };", "회전 행렬을 담는다"),
        ("loaded", "struct loaded { void *ctx; };", "로드한 컨텍스트를 보관한다"),
        ("error", "struct error { float max_abs; double relative_l2; };", "오차 지표를 담는다"),
    ):
        path = f"vendor/{name}.cpp"
        p_decl = prompt.build(files=[path], bodies={path: src},
                              grounding=prompt.Grounding(declared_classes=[name]))
        check(f"{name}: 실측 소문자 선언과 요약의 이름·역할 지시를 함께 제공",
              f"  - {name}" in p_decl and "최소 하나의 실제 이름과 역할" in p_decl
              and "`## 요약`에 명시" in p_decl and "소문자 보조 구조체" in p_decl)
        doc = f"## 요약\n{name} 구조체는 {role}.\n"
        check(f"{name}: 지시를 따른 실제 선언 요약은 기존 게이트 통과",
              verify.verify(doc, sources={path: src}, declared=[name]).ok)
        check(f"{name}: 역할만 설명하고 선언을 빠뜨린 요약은 기존 게이트 거부",
              not verify.verify(f"## 요약\n구조체는 {role}.\n",
                                sources={path: src}, declared=[name]).ok)
    check("선언 없는 근거에는 선언 언급 지시를 붙이지 않음",
          "[요약 작성 지시]" not in prompt.Grounding().render())
    p_dev = prompt.build(files=FILES, bodies={f: "code" for f in FILES}, grounding=gr,
                         existing="## 요약\nx\n\n## 코멘트\n사람이 쓴 메모\n")
    check("#637 개발자 코멘트 안내에도 그 절이 없다",
          "사람이 쓴 메모" in p_dev and "개선 필요 사항" not in p_dev)
    check("본문 상한을 적용한다",
          len(prompt.build(files=FILES, bodies={FILES[0]: "x" * 20000}, grounding=gr,
                           limit=100)) < 12000)
    try:
        prompt.build(files=[], bodies={}, grounding=gr)
        check("파일 0개면 예외", False, "예외 없음")
    except ValueError:
        check("파일 0개면 예외", True)

    print("\n[8] 합성 — 한 그룹")
    p1 = make_project(tmp)
    _fixture_git(p1.repo, "init", "-q")
    commit = _fixture_commit(p1.repo)
    r1 = injected_group(p1, "Source/Game/Monster", FILES,
                                commit=commit, caller=llm(GOOD))
    check("문서를 쓴다", r1.written, r1.reason)
    out = synth.doc_path(p1, "Source/Game/Monster")
    check("경로가 stem 규칙과 맞는다", out.is_file(), str(out))
    body = out.read_text(encoding="utf-8")
    check("스탬프가 들어있다", "content_hash: " in body and md.read_source_commit(body) == commit)

    print("\n[9] [중요] 게이트 거부는 기존 문서를 지키고, 실패로 센다")
    before = out.read_text(encoding="utf-8")
    r2 = injected_group(p1, "Source/Game/Monster", FILES,
                                commit=commit, caller=llm("망가진 응답"))
    check("쓰지 않는다", not r2.written)
    check("[중요] 기존 문서가 그대로다", out.read_text(encoding="utf-8") == before)
    check("사유와 preview 를 들고 나온다", "게이트" in r2.reason and "preview" in r2.reason,
          r2.reason)
    check("[중요] 영구 유실로 표시된다", r2.lost)

    print("\n[10] LLM 실패도 결과로 (예외로 배치를 멈추지 않는다)")
    r3 = injected_group(p1, "Source/Game/Monster", FILES, caller=boom)
    check("결과로 돌아온다", not r3.written and r3.reason.startswith("LLM 실패"), r3.reason)
    check("[중요] 기존 문서 유지", out.read_text(encoding="utf-8") == before)

    print("\n[11] 배치 — 통계가 분모를 들고 있다")
    p2 = make_project(tmp / "batch")
    for i in range(4):
        (p2.source / "Game" / f"F{i}.h").write_text(f"class AF{i} {{}};\n", encoding="utf-8")
    allf = FILES + [f"Source/Game/F{i}.h" for i in range(4)]
    _fixture_git(p2.repo, "init", "-q")
    st = injected_run(p2, changed=allf, commit=_fixture_commit(p2.repo), caller=honest_llm)
    check("그룹 수", st.groups == 5, str(st.groups))
    check("전부 작성", st.written == 5, st.summary)
    check("유실 0", st.lost == 0, st.summary)
    check("요약에 분모가 있다", "그룹 5 → 통과 5" in st.summary, st.summary)
    check("통과율을 낼 수 있다", st.pass_rate == "5/5", st.pass_rate)

    print("\n[12] [중요] 서킷브레이커 — 연속 실패 시 중단한다")
    p3 = make_project(tmp / "circuit")
    for i in range(10):
        (p3.source / "Game" / f"G{i}.h").write_text(f"class AG{i} {{}};\n", encoding="utf-8")
    many = [f"Source/Game/G{i}.h" for i in range(10)]
    st2 = injected_run(p3, changed=many, caller=boom)
    check(f"임계값 {synth.CIRCUIT_THRESHOLD} 에서 끊는다",
          st2.failed == synth.CIRCUIT_THRESHOLD, str(st2.failed))
    check("[중요] 남은 그룹을 태우지 않는다", st2.failed < st2.groups, st2.summary)
    check("중단 사유를 남긴다", "연속 실패" in st2.aborted, st2.aborted)
    check("마지막 사유도 붙는다", "브로커" in st2.aborted, st2.aborted)

    print("\n[13] 게이트 거부는 서킷을 열지 않는다 (모델은 살아 있다)")
    st3 = injected_run(p3, changed=many, caller=llm("망가짐"))
    check("전부 시도한다", st3.refused == st3.groups, st3.summary)
    check("중단하지 않는다", not st3.aborted, st3.aborted)

    print("\n[14] skip_existing · limit — 감추지 않고 적는다")
    st4 = injected_run(p2, changed=allf, skip_existing=True, caller=honest_llm)
    check("이미 있으면 건너뛴다", st4.skipped == 5 and st4.written == 0, st4.summary)
    st5 = injected_run(p2, changed=allf, limit=2, caller=honest_llm)
    check("상한이 먹는다", st5.written == 2, st5.summary)
    check("[중요] 남긴 것을 적는다", "상한" in st5.aborted and "미처리" in st5.aborted, st5.aborted)

    print("\n[14-1] [중요] 주기적 모델 회수 — num_ctx 만으로는 부족하다 (실측)")
    st_u = injected_run(p2, changed=allf, caller=honest_llm, unload_every=2)
    check("주입 caller 일 때는 회수하지 않는다 (실제 노드가 아니다)",
          st_u.unloads == 0, str(st_u.unloads))
    check("  그래도 전부 처리된다", st_u.written == 5, st_u.summary)
    calls = []
    real_unload = synth.unload_model
    real_call = synth.call_broker
    synth.unload_model = lambda m, **kw: calls.append(m)
    synth.call_broker = lambda pr, **kw: honest_llm("", {"prompt": pr})
    try:
        st_u2 = synth.run(p2, changed=allf, unload_every=2, model=synth.LOCAL_MODEL,
                          chain=synth.SYNTH_CHAIN, cli=quota_cli, parallel=1)
        check("[중요] 노드 경로에서는 주기마다 회수한다", len(calls) == 2, str(len(calls)))
        check("  통계에 회수 횟수가 남는다", st_u2.unloads == 2, st_u2.summary)
        check("  요약에 나타난다", "모델 회수 2회" in st_u2.summary, st_u2.summary)
        calls.clear()
        st_u3 = synth.run(p2, changed=allf, unload_every=0, model=synth.LOCAL_MODEL,
                          chain=synth.SYNTH_CHAIN, cli=quota_cli, parallel=1)
        check("unload_every=0 이면 회수하지 않는다 (전용 VRAM 노드)",
              not calls and st_u3.unloads == 0)

        def _boom_unload(m, **kw):
            raise synth.GenerateError("회수 실패")

        synth.unload_model = _boom_unload
        st_u4 = synth.run(p2, changed=allf, unload_every=2, model=synth.LOCAL_MODEL,
                          chain=synth.SYNTH_CHAIN, cli=quota_cli, parallel=1)
        check("[중요] 회수 실패가 배치를 죽이지 않는다", st_u4.written == 5, st_u4.summary)
    finally:
        synth.unload_model = real_unload
        synth.call_broker = real_call

    print("\n[15] [중요] 소스 0건은 예외 (빈 배치를 성공으로 보고하지 않는다)")
    for label, kwargs in (("빈 변경 목록", {"changed": []}),
                          ("전부 삭제됨", {"changed": ["Source/없는파일.h"]})):
        try:
            synth.run(p2, caller=honest_llm, **kwargs)
            check(f"{label} → 예외", False, "예외 없음")
        except synth.SynthError:
            check(f"{label} → 예외", True)

    print("\n[16] CP949 소스 — 44% 가 그렇다")
    p4 = make_project(tmp / "cp949")
    kr = "// 몬스터 스폰을 관리한다\nclass AKr : public AActor {};\n"
    (p4.source / "Game" / "Kr.h").write_bytes(kr.encode("cp949"))
    seen = {}

    def capture(url, payload):
        seen["prompt"] = payload["prompt"]
        return honest_llm(url, payload)

    st6 = injected_run(p4, changed=["Source/Game/Kr.h"], caller=capture)
    check("합성이 된다", st6.written == 1, st6.summary)
    check("[중요] 한글 주석이 프롬프트에 살아서 들어간다",
          "몬스터 스폰을 관리한다" in seen["prompt"], seen["prompt"][:120])
    check("인코딩 분포를 보고한다", st6.encodings.cp949 == 1, st6.encodings.summary)

    print("\n[16-1] [중요] 사실 게이트 — 주석에만 있는 것을 특정한다 (결정적, LLM 0)")
    SRC = """
// class ULegacyLoader : public UObject {};    <- 주석 처리됨
/* struct FOldPayload { int32 Count; }; */
class UActiveThing : public UObject {
    void DoWork();
    const char* note = "// not a comment /* nor this */";
};
"""
    live, dead = verify.strip_comments(SRC)
    check("주석을 걷어낸다", "ULegacyLoader" not in live and "FOldPayload" not in live)
    check("살아 있는 코드는 남는다", "UActiveThing" in live and "DoWork" in live)
    check("[중요] 문자열 안의 `//` 를 주석으로 보지 않는다",
          "not a comment" in live, live[-90:])
    only = verify.comment_only(SRC)
    check("주석 전용 식별자를 특정한다", {"ULegacyLoader", "FOldPayload"} <= only, str(sorted(only)))
    check("[중요] 살아 있는 것은 포함하지 않는다", "UActiveThing" not in only and "DoWork" not in only)
    check("언어 키워드·UE 매크로는 노이즈로 제외", "class" not in only and "struct" not in only)

    GHOST = """---
tags: [x]
category: a/b/c
related_classes:
  - UActiveThing: Source/Game/T.h
---

## 요약
UActiveThing 은 ULegacyLoader 를 통해 FOldPayload 를 비동기로 관리한다.

## 개선 필요 사항
없음
"""
    rep = verify.verify(GHOST, sources={"T.h": SRC}, declared=["UActiveThing"])
    check("[중요] 유령 식별자를 잡는다", not rep.ok and "ULegacyLoader" in rep.ghosts, str(rep.ghosts))
    check("  사유에 이름이 들어간다", "ULegacyLoader" in rep.reason, rep.reason)
    HONEST = GHOST.replace(
        "UActiveThing 은 ULegacyLoader 를 통해 FOldPayload 를 비동기로 관리한다.",
        "UActiveThing 은 DoWork 로 작업을 수행한다. 파일 상단에는 주석 처리된 흔적이 있다.")
    check("정직한 문서는 통과", verify.verify(HONEST, sources={"T.h": SRC},
                                        declared=["UActiveThing"]).ok)
    check("[중요] 「개선 필요 사항」에서 주석을 언급하는 것은 위반이 아니다",
          verify.verify(HONEST.replace("없음", "ULegacyLoader 는 주석 처리되어 있다"),
                        sources={"T.h": SRC}, declared=["UActiveThing"]).ok)
    check("엔진 클래스는 오탐이 아니다 (소스에 없다)",
          verify.verify(HONEST.replace("DoWork 로", "UObject·AActor 기반으로 DoWork 로"),
                        sources={"T.h": SRC}, declared=["UActiveThing"]).ok)
    other = verify.verify(HONEST.replace("UActiveThing", "USomethingElse"),
                          sources={"T.h": SRC}, declared=["UActiveThing"])
    check("실측 클래스를 하나도 안 쓰면 거부", not other.ok and not other.mentioned_declared)
    check("declared 가 비면 그 검사는 건너뛴다",
          verify.verify(HONEST, sources={"T.h": SRC}, declared=[]).ok)

    # 🔴 `#693` — 비UE 소문자 선언(`struct mat`)은 모양 규칙에 안 걸려 언급으로 안 세졌다
    LOWER_SRC = "struct mat { double v[9]; };\nmat mul(const mat&a){return a;}\n"
    LOWER = "## 요약\n3x3 회전 행렬 mat 구조체로 시퀀스를 디코딩한다.\n"
    check("🔴 소문자 선언 이름을 요약에 쓰면 언급으로 센다 (Kimodo `mat`)",
          verify.verify(LOWER, sources={"s.cpp": LOWER_SRC}, declared=["mat"]).ok)
    check("  한국어 조사가 붙어도 센다",
          verify.verify(LOWER.replace("mat 구조체로", "mat로"),
                        sources={"s.cpp": LOWER_SRC}, declared=["mat"]).ok)
    check("  다른 낱말의 일부는 세지 않는다 (format ≠ mat)",
          not verify.verify(LOWER.replace("mat 구조체로", "format 으로"),
                            sources={"s.cpp": LOWER_SRC}, declared=["mat"]).ok)
    FUNC = "## 요약\n`condition_row` 함수가 골격 조건을 계산한다.\n"
    FUNC_SRC = LOWER_SRC + "float condition_row(const float*r){return r[0];}\n"
    check("🔴 index_only: 파일의 살아 있는 함수를 서술하면 통과 (Kimodo `sequence`)",
          verify.verify(FUNC, sources={"s.cpp": FUNC_SRC}, declared=["mat"],
                        live_counts=True).ok)
    check("  unreal(기본): 같은 문서는 종전대로 거부",
          not verify.verify(FUNC, sources={"s.cpp": FUNC_SRC}, declared=["mat"]).ok)
    check("  index_only 라도 파일에 없는 이름만 쓰면 거부",
          not verify.verify(FUNC.replace("condition_row", "other_func"),
                            sources={"s.cpp": FUNC_SRC}, declared=["mat"],
                            live_counts=True).ok)
    check("  요약 밖에만 있으면 세지 않는다",
          not verify.verify("## 요약\n행렬로 디코딩한다.\n\n## 개선 필요 사항\nmat 이름이 짧다\n",
                            sources={"s.cpp": LOWER_SRC}, declared=["mat"]).ok)

    print("\n[16-2] 사실 게이트가 합성에 물려 있다")
    p6 = make_project(tmp / "factual")
    (p6.source / "Game" / "T.h").write_text(SRC, encoding="utf-8")
    r6 = injected_group(p6, "Source/Game/T", ["Source/Game/T.h"], caller=llm(GHOST))
    check("[중요] 유령 문서를 저장하지 않는다", not r6.written, r6.reason)
    check("  사유가 사실 게이트라고 말한다", "사실 게이트" in r6.reason, r6.reason)
    check("  영구 유실로 센다", r6.lost)
    st7 = injected_run(p6, changed=["Source/Game/T.h"], caller=llm(GHOST))
    check("통계가 사실 거부를 따로 센다", st7.unfactual == 1 and st7.refused == 0, st7.summary)
    check("  요약에 나타난다", "사실 거부" in st7.summary, st7.summary)
    check("[중요] 사실 거부는 서킷을 열지 않는다 (모델은 살아 있다)", not st7.aborted)

    print("\n[17] 근거 수집 — 그래프가 있으면 실측값이 들어간다")
    p5 = make_project(tmp / "grounded")
    (p5.source / "Game" / "Boss.h").write_text(
        '#include "Monster.h"\nclass ABoss : public AMonster {};\n', encoding="utf-8")

    def fake_git(repo, *args):
        return 0, "\n".join(FILES + ["Source/Game/Boss.h"])

    cg.build_full(p5, git=fake_git)
    dep.build_full(p5, git=fake_git)
    gr2 = synth.collect_grounding(p5, ["Source/Game/Monster.h"])
    check("정의 클래스를 실측한다", "AMonster" in gr2.declared_classes,
          str(gr2.declared_classes))
    check("상속 사슬이 들어간다", gr2.ancestors.get("AMonster") == ["AActor"],
          str(gr2.ancestors))
    check("이 파일을 참조하는 쪽이 들어간다",
          "Source/Game/Boss.h" in gr2.dependents, str(gr2.dependents))
    check("근거가 비어 있지 않다", not gr2.empty)
    check("그래프가 없으면 빈 근거 (예외 아님)",
          synth.collect_grounding(make_project(tmp / "nograph"),
                                  ["Source/Game/Monster.h"]).dependents == [])

    print("\n[live] 🔴 실재 심볼은 프로젝트 전체의 살아 있는 코드에서도 온다 (실측 2026-09-13 NS)")
    pl = make_project(tmp / "live")
    (pl.source / "Game" / "PC.h").write_text(
        "// 세력 판정\n"
        "class APC : public APlayerController, public IGenericTeamAgentInterface {\n"
        "  int CurrentVulnerableState = 0;\n};\n", encoding="utf-8")
    (pl.source / "Game" / "Ctrl.h").write_text(
        "// IGenericTeamAgentInterface 는 AAIController 가 이미 구현한다\n"
        "// CurrentVulnerableState 는 캐릭터가 들고 있다\n"
        "// UNSGhostOnly 는 주석에만 있다\n"
        "class ACtrl : public AAIController { void Run(); };\n", encoding="utf-8")
    known = synth.project_symbols(pl)                   # 그래프 없음 — 살아 있는 코드만 근거
    check("다른 파일 코드의 엔진 인터페이스를 안다", "IGenericTeamAgentInterface" in known)
    check("다른 파일 코드의 멤버 변수를 안다", "CurrentVulnerableState" in known)
    check("[중요] 프로젝트 어디에도 코드로 없는 이름은 모른다 (게이트가 무뎌지지 않았다)",
          "UNSGhostOnly" not in known)
    ctrl_src = {"Source/Game/Ctrl.h": (pl.source / "Game" / "Ctrl.h").read_text(encoding="utf-8")}
    ok_doc = ("## 요약\n\nACtrl 은 IGenericTeamAgentInterface 로 세력을 답하고 "
              "CurrentVulnerableState 를 본다\n\n## 끝\n")
    r_ok = verify.verify(ok_doc, sources=ctrl_src, declared=["ACtrl"], known=known)
    check("🔴 실재하는 두 이름을 서술한 문서가 통과한다 (NS 에서 운에 따라 거부되던 것)",
          r_ok.ok, str(r_ok.ghosts))
    ghost_doc = "## 요약\n\nACtrl 은 UNSGhostOnly 를 쓴다\n\n## 끝\n"
    r_gh = verify.verify(ghost_doc, sources=ctrl_src, declared=["ACtrl"], known=known)
    check("[중요] 주석에만 있는 이름은 여전히 거부한다",
          not r_gh.ok and "UNSGhostOnly" in r_gh.ghosts, str(r_gh.ghosts))
    (pl.source / "Game" / "PC.h").write_text("// 비웠다\nclass APC {};\n", encoding="utf-8")
    check("  파일이 바뀌면 캐시를 쓰지 않는다",
          "CurrentVulnerableState" not in synth.project_symbols(pl))

    print("\n[#727-1] e4b 실측 모양 — 펜스 · 여는/닫는 줄 누락 · 공백 든 category 를 복구한다")
    REVIEW_GEN_RAW = (
        "```markdown\n"
        "tags: [코드리뷰생성, 코드분석, 컨벤션검증, 커밋리포트]\n"
        "category: Context Synthesis/Review Generation/Code Review\n\n"
        "## 요약\nAMonster 는 리뷰를 만든다.\n\n## 개선 필요 사항\n- 없음\n"
        "```")
    check("  재현: 종전 게이트는 이 원문을 거부했다(벗긴 뒤에도 `---` 없음)",
          not md.check(md._FENCE_RE.match(REVIEW_GEN_RAW).group(1)).ok)
    d727, v727 = md.finalize(REVIEW_GEN_RAW, commit="93dea06")
    check("복구된 문서가 **바뀌지 않은 게이트**를 통과한다", v727.ok and md.check(d727).ok,
          v727.reason)
    check("  category 의 공백이 보존된다",
          "category: Context Synthesis/Review Generation/Code Review" in d727, d727[:200])
    check("  스탬프가 들어간다", md.read_source_commit(d727) == "93dea06")
    REL_PATHS = ("tags: [a, b]\ncategory: X Y/Z\nrelated_classes:\n"
                 "  - context_synth/synth.py: master/context_synth/synth.py\n\n## 요약\n" + "본문 " * 20)
    check("related_classes 이름 자리의 경로 모양도 복구한다",
          md.finalize(REL_PATHS, commit="c1")[1].ok)
    for label, raw in (
            ("category 에 콜론", REVIEW_GEN_RAW.replace("Code Review", "Code: Review")),
            ("category 가 YAML 목록", REVIEW_GEN_RAW.replace(
                "Context Synthesis/Review Generation/Code Review", "[a, b]")),
            ("category 가 비었다", REVIEW_GEN_RAW.replace(
                "Context Synthesis/Review Generation/Code Review", "")),
            ("related 항목이 문장", REL_PATHS.replace(
                "context_synth/synth.py: master", "이건 설명: master"))):
        dd, vv = md.finalize(raw, commit="c1")
        check(f"{label}: 여전히 거부한다(게이트를 무디게 하지 않았다)", dd == "" and not vv.ok,
              dd[:120])

    print("\n[기본 사슬] quota 전용 cloud-first")
    check("agy → codex → claude → local 순서",
          synth.SYNTH_CHAIN == ('agy', 'codex', 'claude', synth.LOCAL_MODEL))
    check("명시 agy는 한 cloud 시도", synth._chain_for('agy', None) == ['agy'])
    BAD = "설명만 있고 frontmatter 가 없다. " * 6
    K = 'Source/Game/Monster'
    old_chain = synth.SYNTH_CHAIN

    print("\n[#727-3] 사용량 — 로컬·상용 시도가 트윈 usage_log 에 `synth` 로 남는다")
    import json as _json
    import urllib.request as _ur
    from master import layer2_verify as _l2
    import importlib as _il
    _gen = _il.import_module("master.work.generate")

    class _Resp:
        def __init__(self, body):
            self._b = body

        def read(self):
            return self._b

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=0):
        return _Resp(_json.dumps({"response": BAD, "prompt_eval_count": 11,
                                  "eval_count": 7}).encode("utf-8"))

    good_txt = honest_llm(None, {"prompt": ""})
    ev = _json.dumps({"type": "turn.completed",
                      "usage": {"input_tokens": 100, "output_tokens": 20}})

    def agy_env(text):
        # agy 1.2.16 봉투 (`usage.parse_agy_json`) — 진짜 agy 는 부르지 않는다
        return _json.dumps({"status": "SUCCESS", "response": text,
                            "usage": {"input_tokens": 50, "output_tokens": 9}})

    from master import agy_models as _am
    import os as _os

    def usage_run(name, agy_text):
        # #830: agy 는 `agy models` 사전검사 → `_run_raw` 4-튜플 경로로 돈다 — 둘 다 바꿔 끼우고
        # 모델 상태(카탈로그·쿨다운)는 사례마다 임시 파일로 격리한다
        saved = (_ur.urlopen, _gen.auth_headers, _l2._codex_run, _l2._run_raw, _l2.shutil.which,
                 _am._catalog_run)
        old_state = _os.environ.get("AX_AGY_STATE_PATH")
        pu = make_project(tmp / name)
        real_which = _l2.shutil.which
        try:
            _os.environ["AX_AGY_STATE_PATH"] = str(tmp / name / "agy-state.json")
            _ur.urlopen = fake_urlopen
            _gen.auth_headers = lambda t=None: {}
            _l2._codex_run = lambda prompt, *, timeout, reasoning, **_kw: (good_txt, ev, "", 0, True)
            def fake_run_raw(cmd, *, timeout, **kw):
                # #830: 실제 모델 미상이면 출력이 버려진다 — 진짜 agy 처럼 요청 모델의 label 을
                # `--log-file` 에 남긴다
                if "--log-file" in cmd:
                    Path(cmd[cmd.index("--log-file") + 1]).write_text(
                        'Propagating selected model override to backend: '
                        'label="Gemini 4 Neon (Medium)"\n', encoding="utf-8")
                return agy_env(agy_text), "", 0, agy_env(agy_text)

            _l2._run_raw = fake_run_raw
            _am._catalog_run = lambda exe, timeout: \
                f"{_am.DEFAULT_MODEL}\tGemini 4 Neon (Medium)\n"
            _l2.shutil.which = lambda n, *a, **k: "/usr/bin/agy" if n == "agy" \
                else real_which(n, *a, **k)
            # 사용량·사슬 검사에는 작업 디렉터리 공급자만 주입한다.
            # 실제 진입점 `call_*_why` → `_run_raw` 는 그대로 탄다.
            #    고정 트리 자체는 `test_cloud_lanes_run_in_pinned_tree` 가 진짜 git 으로 잰다.
            rr = synth.synthesize_group(pu, K, FILES, dry_run=True, chain=old_chain,
                                        tree=lambda: tmp / name)
        finally:
            (_ur.urlopen, _gen.auth_headers, _l2._codex_run, _l2._run_raw,
             _l2.shutil.which, _am._catalog_run) = saved
            if old_state is None:
                _os.environ.pop("AX_AGY_STATE_PATH", None)
            else:
                _os.environ["AX_AGY_STATE_PATH"] = old_state
        rws = [_json.loads(x) for x in pu.usage_log.read_text(encoding="utf-8").splitlines()] \
            if pu.usage_log.is_file() else []
        return rr, rws

    logged, real_log = [], synth._log
    synth._log = lambda m: (logged.append(m), real_log(m))
    try:
        r, rows = usage_run("usage", good_txt)
    finally:
        synth._log = real_log
    check("agy 가 통과시킨다 (주입 없이 실제 진입점)", r.passed and r.model == "agy", r.reason)
    check("🔴 #751 상용 레인 로그 줄에 실제 토큰이 찍힌다 (「미상」 아님)",
          any("— agy · 토큰 입력 50 · 출력 9" in m for m in logged),
          str([m for m in logged if "agy ·" in m]))
    check("사용량 1행 — agy", [x["lane"] for x in rows]
          == ["agy"], str([x.get("lane") for x in rows]))
    check("  전부 source=synth · task_id=그룹", rows and all(
        x["source"] == "synth" and x["task_id"] == K for x in rows), str(rows)[:300])
    check("  토큰이 실린다", rows and rows[0]["input_tokens"] == 50, str(rows)[:300])
    check("  GroupResult 는 로컬 토큰 합을 든다", r.tokens_in == 0 and r.tokens_out == 0,
          f"{r.tokens_in}/{r.tokens_out}")

    r, rows = usage_run("usage2", BAD)
    check("agy 형식 거부 → codex 통과", r.passed and r.model == "codex", r.reason)
    check("사용량 2행 — agy · codex", [x["lane"] for x in rows]
          == ["agy", "codex"], str([x.get("lane") for x in rows]))
    check("  전부 source=synth", rows and all(x["source"] == "synth" for x in rows),
          str(rows)[:300])

    print("\n[원문기록] 실제 프롬프트·모델 응답·게이트 결과")
    test_attempt_records(tmp)
    print("\n[#750] related 근거 검증과 예시 잔재 거부")
    test_related_grounding(tmp)
    print("\n[#971] 동명 클래스 — 짧은 이름 + 선언 파일 폴백")
    test_homonym_fallback(tmp)
    print("\n[#972] 관계 근거는 합성 대상 커밋의 선언 파일")
    test_commit_pinned_related(tmp)
    print("\n[#976] 합성 본문과 선언은 대상 커밋의 동일한 소스에서 읽는다")
    test_commit_pinned_sources(tmp)
    test_commit_pinned_submodule_sources(tmp)
    print("\n[#840] cloud 순서·quota 전용 로컬 대체·재검증 경계")
    test_gemini_primary(tmp)
    print("\n[#782] 레인별 프롬프트 — 상용 무제한 · 로컬 종전 상한")
    test_per_lane_prompt(tmp)
    shutil.rmtree(tmp, ignore_errors=True)
    print("\n[#848] 상용 CLI 는 고정 트리에서 · 작업 범위 규칙은 상용에만")
    test_cloud_lanes_run_in_pinned_tree()
    test_969_claude_lane_and_tree_errors()
    test_cloud_scope_rules_only_for_cloud()

    print(f"\n{'='*46}\n통과 {PASS} · 실패 {FAIL}\n{'='*46}")
    return 1 if FAIL else 0


def test_related_grounding(tmp):
    import json

    source = {"X.h": "// UCommentOnly 는 사용하지 않는다\nclass UActual : public UExternal {};"}
    base = "---\ntags: [runtime, 실제개념]\ncategory: A/B\nrelated_classes: []\n---\n\n## 요약\nUActual 은 런타임 작업을 담당한다.\n"
    def document(entries):
        entries = entries.replace(": ?", ': "?"')
        return base.replace("related_classes: []", "related_classes: " + entries)

    for label, entries in (
            ("매핑", "\n  - UReviewGen: X.h\n  - AReviewIssue: ?"),
            ("인라인 목록", "[UReviewGen, AReviewIssue]"),
            ("블록 목록", "\n  - UReviewGen\n  - AReviewIssue"),
            ("인라인 매핑", "[{UReviewGen: X.h}, {AReviewIssue: '?'}]")):
        report = verify.verify(document(entries), sources=source, declared=["UActual"], known={"UActual"})
        check(f"#750 {label}: 코드에도 없는 related 이름을 거부",
              not report.ok and report.unknown_related == ["AReviewIssue", "UReviewGen"], report.reason)
    for label, name, extra, known in (
            ("실제 엔진 참조", "UExternal", "", set()),
            ("프로젝트 다른 파일 심볼", "UOther", "", {"UOther"}),
            ("소문자 선언", "mat", "\nstruct mat {};", set()),
            ("Python qualified 참조", "pkg.module.Type", "\nusing_type = pkg.module.Type", set()),
            ("Python graph qualified 이름", "pkg.graph.Type", "", {"pkg.graph.Type"})):
        report = verify.verify(document(f"\n  - {name}: ?"),
                               sources={"X.h": source["X.h"] + extra}, declared=["UActual"], known=known)
        check(f"#750 {label}: 그래프 부재만으로 거부하지 않는다", report.ok, report.reason)
    for name in ("UCommentOnly", "Actual", "UExterna", "pkg.other.Type"):
        report = verify.verify(document(f"\n  - {name}: ?"), sources=source, declared=["UActual"])
        check(f"#750 주석·부분 이름·다른 qualified 이름은 근거가 아니다: {name}",
              not report.ok and name in report.unknown_related, report.reason)
    check("#750 본문 엔진 서술의 기존 계약 유지",
          verify.verify(base.replace("런타임", "AActor 와 런타임"), sources=source, declared=["UActual"]).ok)
    check("#750 깨진 YAML 관계 목록은 형식 거부",
          not md.finalize(document("[UReviewGen"))[1].ok)
    bare = base.replace("related_classes: []", "related_classes:\n  - UExternal: ?")
    quoted_doc, quoted_verdict = md.finalize(bare)
    check("#750 legacy bare 미상 경로는 YAML 검사 전에 정본 문자열로 인용",
          quoted_verdict.ok and '- UExternal: "?"' in quoted_doc)
    for tag in ("영문태그1", "한글개념태그2", "한글태그", "...", "영문태그: runtime"):
        raw = base.replace("[runtime, 실제개념]", f"['{tag}']")
        check(f"#750 명백한 태그 지시문 잔재 거부: {tag}", not md.finalize(raw)[1].ok)
    raw = base.replace("[runtime, 실제개념]", "\n  - 영문태그1\n  - 실제개념")
    check("#750 블록 태그도 예시 검사를 통과할 수 없다", not md.finalize(raw)[1].ok)
    check("#750 정당할 수 있는 한글 태그는 금지하지 않는다",
          md.finalize(base.replace("[runtime, 실제개념]", "[미션, 스폰, 대화창, 상태동기화]"))[1].ok)

    paths = make_project(tmp / "related-grounding")
    key = "Source/Game/Monster"
    files = ["Source/Game/Monster.h", "Source/Game/Monster.cpp"]
    old_file = paths.context / "Source/Game/Monster.md"
    old_file.parent.mkdir(parents=True, exist_ok=True)
    old_file.write_text(GOOD, encoding="utf-8")
    fake = GOOD.replace("AMonster: Source/Game/Monster.h", "UReviewGen: ?")
    result = injected_group(paths, key, files, caller=llm(fake))
    check("#750 실제 합성 진입점이 가짜 related 저장을 막는다",
          not result.written and result.verify.unknown_related == ["UReviewGen"], result.reason)
    check("#750 거부하면 기존 문서를 그대로 보존한다", old_file.read_text(encoding="utf-8") == GOOD)
    cg.build_full(paths, git=lambda repo, *args: (0, "\n".join(files)))
    raw_path = GOOD.replace("AMonster: Source/Game/Monster.h", "Source/Game/Monster.h")
    result = injected_group(paths, key, files, caller=llm(raw_path))
    saved = old_file.read_text(encoding="utf-8")
    rows = [json.loads(f.read_text(encoding="utf-8")) for f in (paths.root / "synth_attempts").glob("*.json")]
    passed = [row for row in rows if row.get("facts", {}).get("ok")]
    check("#750 graph 경로 정규화 후 실측 이름을 검사·저장한다",
          result.written and result.related_fixed == 1 and "AMonster: Source/Game/Monster.h" in saved, result.reason)
    check("#750 사실 검사가 본 문서를 원문 기록에도 남긴다",
          len(passed) == 1 and "AMonster: Source/Game/Monster.h" in passed[0]["normalized_doc"])

    answers = {"agy": fake, "codex": GOOD}
    calls = []
    def cli(lane, text, timeout):
        calls.append(lane)
        return answers[lane]
    result = synth.synthesize_group(paths, key, files, caller=llm(fake),
                                    chain=["agy", "codex"], cli=cli)
    check("#750 사실 거부 뒤 다음 모델의 정상 related 문서를 쓴다",
          result.written and result.model == "codex" and calls == ["agy", "codex"], result.reason)
    check("#750 결과 정규화 수치는 마지막 통과 후보에 대응한다",
          result.related_fixed == 0 and result.related_unresolved == [])


def test_cloud_lanes_run_in_pinned_tree():
    """`#848` — 상용 CLI 는 커밋의 고정 트리에서 돈다. 라이브 트리로 되돌아가지 않는다.

    실측 2026-10-30 19:08: 합성 agy 가 `ax-indexer` 작업 폴더(마스터 라이브 트리)에서
    `.venv/bin/python -c` · `unittest` 를 돌렸다(186초 · 도구 호출 29회).
    """
    import subprocess as _sp
    import tempfile as _tf
    from master import layer2_verify as _l2
    from master import agy_models as _am
    import os as _os
    tmp = Path(_tf.mkdtemp(prefix="ax-synth-tree-"))
    p = make_project(tmp)
    _sp.run(["git", "init", "-q", str(p.repo)], check=True)
    _sp.run(["git", "-C", str(p.repo), "-c", "user.email=t@e.st", "-c", "user.name=t",
             "add", "-A"], check=True)
    _sp.run(["git", "-C", str(p.repo), "-c", "user.email=t@e.st", "-c", "user.name=t",
             "commit", "-qm", "init"], check=True)
    head = _sp.run(["git", "-C", str(p.repo), "rev-parse", "HEAD"], capture_output=True,
                   text=True).stdout.strip()
    seen = []
    saved = (_l2._run_raw, _l2.shutil.which, _am._catalog_run)
    old_state = _os.environ.get("AX_AGY_STATE_PATH")
    real_which = _l2.shutil.which

    def fake_run_raw(cmd, *, timeout, **kw):
        wd = Path(kw.get("cwd") or ".")
        seen.append((wd, _sp.run(["git", "-C", str(wd), "rev-parse", "HEAD"],
                                 capture_output=True, text=True).stdout.strip()))
        if "--log-file" in cmd:
            Path(cmd[cmd.index("--log-file") + 1]).write_text(
                'Propagating selected model override to backend: '
                'label="Gemini 4 Neon (Medium)"\n', encoding="utf-8")
        return "", "", 1, ""
    try:
        _os.environ["AX_AGY_STATE_PATH"] = str(tmp / "agy-state.json")
        _l2._run_raw = fake_run_raw
        _am._catalog_run = lambda exe, timeout: f"{_am.DEFAULT_MODEL}\tGemini 4 Neon (Medium)\n"
        _l2.shutil.which = lambda n, *a, **k: "/usr/bin/agy" if n == "agy" else real_which(n, *a, **k)
        synth.synthesize_group(p, "Source/Game/Monster", ["Source/Game/Monster.h"],
                               commit=head, dry_run=True, chain=("agy",))
        check("#848 agy 가 불렸다", len(seen) == 1, str(seen))
        wd, at = seen[0] if seen else (Path("."), "")
        check("#848 작업 디렉터리는 저장소 밖 고정 트리다",
              "ax-pinned-" in str(wd) and not str(wd).startswith(str(p.repo)), str(wd))
        check("#848 그 트리는 합성 커밋이다", at == head, at)
        check("#848 끝나면 트리가 사라진다", not wd.exists(), str(wd))
        listed = _sp.run(["git", "-C", str(p.repo), "worktree", "list"], capture_output=True,
                         text=True).stdout
        check("#848 worktree 등록도 걷혔다", listed.count("\n") == 1, listed)

        # git 이 아닌 저장소 — 소스를 고정할 수 없으면 작업 트리 생성·상용 호출 전에 끝난다.
        seen.clear()
        q = make_project(tmp / "nogit")
        r = synth.synthesize_group(q, "Source/Game/Monster", ["Source/Game/Monster.h"],
                                   commit="c848", dry_run=True, chain=("agy",))
        check("#848 트리 실패면 agy 를 부르지 않는다", seen == [], str(seen))
        check("#976 대상 커밋을 읽지 못한 사유가 남는다", "고정 소스를 읽지 못했다 (c848)" == r.reason, r.reason)
    finally:
        _l2._run_raw, _l2.shutil.which, _am._catalog_run = saved
        if old_state is None:
            _os.environ.pop("AX_AGY_STATE_PATH", None)
        else:
            _os.environ["AX_AGY_STATE_PATH"] = old_state


def test_969_claude_lane_and_tree_errors():
    """`#969` 6 (R181-1·2) — claude 레인도 고정 트리에서 돈다 · 트리 생성의 OSError 도 GenerateError 다."""
    from master import layer2_verify as _l2
    seen = {}
    saved = _l2.call_claude_why
    try:
        _l2.call_claude_why = lambda prompt, **kw: (seen.update(kw) or "본문", "")
        synth._generate("p", "claude", broker="", caller=None, cli=None, usage={},
                        tree=lambda: Path("/tmp/ax-pinned-969"))
    finally:
        _l2.call_claude_why = saved
    check("#969 claude 레인에 workdir 를 넘긴다", seen.get("workdir") == "/tmp/ax-pinned-969", str(seen))

    import contextlib
    import master.context_synth.pinned_tree as _pt
    saved_pw = _pt.pinned_worktree

    @contextlib.contextmanager
    def boom(*a, **k):
        raise OSError("디스크 가득")
        yield
    try:
        _pt.pinned_worktree = boom
        with contextlib.ExitStack() as st:
            lazy = synth._LazyTree(Path("/tmp/r"), "HEAD", st)
            try:
                lazy()
                got = "예외 없음"
            except synth.GenerateError as e:
                got = f"GenerateError: {e}"
            except Exception as e:                           # noqa: BLE001
                got = f"{type(e).__name__}: {e}"
    finally:
        _pt.pinned_worktree = saved_pw
    check("#969 트리 OSError 는 GenerateError", got.startswith("GenerateError") and "디스크 가득" in got, got)


HOMONYM_FILES = {
    # 동명 Plan 이 두 파일에 — 그래프는 `pkg.a.Plan`·`pkg.b.Plan` 으로만 담는다
    "pkg/a.py": "class Plan:\n    def tasks(self):\n        return []\n\n\nclass Task:\n    pass\n\n\n"
                "class PlanError(ValueError):\n    pass\n",
    "pkg/b.py": "class Plan:\n    pass\n\n\nclass Task:\n    pass\n",
    # 합성 그룹 — 실재 사례(plan_metrics)처럼 Plan 이라는 낱말을 코드에 쓰지 않는다
    "pkg/metrics.py": "from pkg import a\n\n\ndef count(block):\n    return len(block.tasks())\n",
}

HOMONYM_DOC = """---
tags: [metrics, 계측]
category: pkg/metrics
related_classes:
{related}
---

## 요약
metrics 모듈의 count 는 플랜 블록의 태스크 수를 센다.

## 개선 필요 사항
없음
"""


def _homonym_project(tmp: Path) -> ProjectPaths:
    import subprocess
    from master.context_search.paths import SourceScope
    repo = tmp / "repo"
    for rel, body in HOMONYM_FILES.items():
        f = repo / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body, encoding="utf-8")
    for args in (["init", "-q", "-b", "main"], ["add", "-A"],
                 ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "r1"]):
        subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)
    p = ProjectPaths(name="PY", root=tmp, scope=SourceScope(roots=("pkg",), exts=(".py",)))
    cg.build_full(p, git=lambda _repo, *a: (0, "\n".join(HOMONYM_FILES)))
    return p


def test_homonym_fallback(tmp):
    """`#971` — 동명 클래스는 짧은 이름 + 실제 선언 파일일 때만 그래프 전체 이름에 잇는다."""
    def doc(*entries):
        return HOMONYM_DOC.format(related="\n".join(f"  - {e}" for e in entries))

    paths = _homonym_project(tmp / "homonym")
    files = synth.homonym_class_files(paths)
    check("#971 그래프 전체 이름에서 동명 선언 파일을 모은다",
          files.get("Plan") == {"pkg/a.py", "pkg/b.py"} and files.get("Task") == {"pkg/a.py", "pkg/b.py"}
          and "PlanError" not in files, str(files))
    known = synth.project_symbols(paths)
    src = {"pkg/metrics.py": HOMONYM_FILES["pkg/metrics.py"]}

    def run(d, class_files=files):
        return verify.verify(d, sources=src, declared=[], known=known, class_files=class_files)

    # 재현 — 저장된 실패 산출물(plan_metrics: Plan·Task / test_plan_block: Plan)과 같은 꼴
    for label, entries, names in (
            ("plan_metrics 꼴", ("Plan: pkg/a.py", "Task: pkg/a.py", "PlanError: pkg/a.py"), ["Plan", "Task"]),
            ("test_plan_block 꼴", ("Plan: pkg/a.py", "PlanError: pkg/a.py"), ["Plan"])):
        before = run(doc(*entries), class_files=None)
        check(f"#971 재현 {label}: 폴백 없으면 종전대로 거부",
              not before.ok and before.unknown_related == names, before.reason)
        after = run(doc(*entries))
        check(f"#971 {label}: 실제 선언 파일을 적은 동명 관계는 통과", after.ok, after.reason)
    check("#971 다른 동명 파일이어도 실제 선언이면 통과", run(doc("Plan: pkg/b.py")).ok)

    for label, entries, name in (
            ("없는 클래스", ("Ghost: pkg/a.py",), "Ghost"),
            ("틀린 선언 파일", ("Plan: pkg/metrics.py",), "Plan"),
            ("다른 전체 이름", ("pkg.other.Plan: pkg/a.py",), "pkg.other.Plan"),
            ("경로 미상 동명", ('Plan: "?"',), "Plan"),
            ("경로 없는 동명", ("Plan",), "Plan"),
            ("한 항목이라도 틀린 파일", ("Plan: pkg/a.py", "Plan: pkg/metrics.py"), "Plan")):
        r = run(doc(*entries))
        check(f"#971 반례 {label}: 근거 없이 통과하지 않는다", not r.ok and name in r.unknown_related, r.reason)
    check("#971 전체 이름 관계는 종전대로 통과", run(doc("pkg.a.Plan: pkg/a.py")).ok)

    # 실제 합성 진입점 — 폴백이 배선돼 저장된다
    out = paths.context / "pkg/metrics.md"
    result = injected_group(paths, "pkg/metrics", ["pkg/metrics.py"],
                            caller=llm(doc("Plan: pkg/a.py", "Task: pkg/a.py")))
    check("#971 실제 합성 진입점이 동명 관계 문서를 저장한다",
          result.written and out.is_file() and "Plan: pkg/a.py" in out.read_text(encoding="utf-8"),
          result.reason)
    result = injected_group(paths, "pkg/metrics", ["pkg/metrics.py"],
                            caller=llm(doc("Plan: pkg/metrics.py")))
    check("#971 실제 합성 진입점이 틀린 선언 파일은 거부한다",
          not result.written and result.verify.unknown_related == ["Plan"], result.reason)


def test_commit_pinned_related(tmp):
    """`#972` — 관계 근거는 합성 대상 커밋의 선언 파일이다. 그 뒤 개명돼 HEAD·그래프에서 사라져도 통과한다."""
    import subprocess
    from master.context_search.paths import SourceScope
    repo = tmp / "pinned" / "repo"
    (repo / "pkg").mkdir(parents=True)
    old = {"pkg/a.py": "class Plan:\n    pass\n\n\nclass Task:\n    pass\n",
           "pkg/metrics.py": "def count(block):\n    return len(block.tasks)\n"}
    for rel, body in old.items():
        (repo / rel).write_text(body, encoding="utf-8")

    def git(*a):
        return subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True,
                              text=True).stdout.strip()
    git("init", "-q", "-b", "main")
    git("add", "-A")
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "old")
    c_old = git("rev-parse", "HEAD")
    (repo / "pkg/a.py").write_text("class IssuePlan:\n    pass\n\n\nclass IssuePlanTask:\n    pass\n",
                                   encoding="utf-8")
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "rename")
    paths = ProjectPaths(name="PY", root=tmp / "pinned", scope=SourceScope(roots=("pkg",), exts=(".py",)))
    cg.build_full(paths, git=lambda _r, *a: (0, "pkg/a.py\npkg/metrics.py"))

    def doc(*entries):
        return HOMONYM_DOC.format(related="\n".join(f"  - {e}" for e in entries))

    known = synth.project_symbols(paths)
    src = {"pkg/metrics.py": old["pkg/metrics.py"]}

    def run(d, commit):
        cf = synth._merge_class_files(synth.homonym_class_files(paths), synth.commit_class_files(paths, commit, d))
        return verify.verify(d, sources=src, declared=[], known=known, class_files=cf)

    check("#972 재현: 개명 뒤 그래프에 옛 이름이 없다", "Plan" not in known and "IssuePlan" in known)
    r = run(doc("Plan: pkg/a.py", "Task: pkg/a.py"), "")
    check("#972 HEAD 기준이면 옛 이름 관계는 거부(종전과 같다)", not r.ok and r.unknown_related == ["Plan", "Task"],
          r.reason)
    r = run(doc("Plan: pkg/a.py", "Task: pkg/a.py"), c_old)
    check("#972 합성 대상 커밋 기준이면 그 커밋의 선언으로 통과", r.ok, r.reason)
    for label, entries, name in (
            ("없는 클래스", ("Ghost: pkg/a.py",), "Ghost"),
            ("틀린 선언 파일", ("Plan: pkg/metrics.py",), "Plan"),
            ("커밋에 없는 파일", ("Plan: pkg/none.py",), "Plan"),
            ("경로 미상", ('Plan: "?"',), "Plan"),
            ("저장소 밖 경로", ("Plan: ../a.py",), "Plan"),
            ("한 항목이라도 틀린 파일", ("Plan: pkg/a.py", "Plan: pkg/metrics.py"), "Plan")):
        r = run(doc(*entries), c_old)
        check(f"#972 반례 {label}: 근거 없이 통과하지 않는다", not r.ok and name in r.unknown_related, r.reason)
    check("#972 HEAD 의 새 이름은 커밋 없이도 통과", run(doc("IssuePlan: pkg/a.py"), "").ok)

    out = paths.context / "pkg/metrics.md"
    result = injected_group(paths, "pkg/metrics", ["pkg/metrics.py"], commit=c_old,
                            caller=llm(doc("Plan: pkg/a.py", "Task: pkg/a.py")))
    check("#972 실제 합성 진입점(커밋 고정)이 그 커밋 기준 관계 문서를 저장한다",
          result.written and out.is_file() and "Plan: pkg/a.py" in out.read_text(encoding="utf-8"), result.reason)


def _captured_source_prompt(paths, key, files, *, commit=""):
    captured = []

    def capture(_url, payload):
        captured.append(payload["prompt"])
        return "입력 포착"

    result = injected_group(paths, key, files, caller=capture, commit=commit, dry_run=True)
    if not captured:
        return result, "", set()
    preamble, _, source = captured[0].partition("\n파일 경로: ")
    evidence = preamble.partition("[실측 — 이 파일이 정의하는 클래스")[2]
    declarations = {line[4:] for line in evidence.partition("[요약 작성 지시]")[0].splitlines()
                    if line.startswith("  - ")}
    return result, source, declarations


def test_commit_pinned_sources(tmp):
    paths = make_project(tmp / "pinned-source")
    key = "Source/Game/Monster"
    header, impl = f"{key}.h", f"{key}.cpp"
    before = "// 커밋에 보존된 선언\nclass ARecorded {};\n"
    (paths.repo / header).write_bytes(before.encode("cp949"))
    (paths.repo / impl).unlink()
    _fixture_git(paths.repo, "init", "-q")
    target = _fixture_commit(paths.repo)
    (paths.repo / header).write_text("class ACurrent {};\n", encoding="utf-8")
    (paths.repo / impl).write_text("class AHeadOnly {};\n", encoding="utf-8")
    _fixture_commit(paths.repo)

    _, body, declarations = _captured_source_prompt(paths, key, [header, impl], commit=target)
    check("#976 대상 Git blob의 CP949 본문과 선언이 프롬프트에 들어간다",
          before in body and "ACurrent" not in body and declarations == {"ARecorded"})
    check("#976 대상에 없는 짝 파일은 미러의 본문과 선언을 섞지 않는다",
          "AHeadOnly" not in body and "AHeadOnly" not in declarations)
    missing, missing_body, _ = _captured_source_prompt(paths, key, [impl], commit=target)
    check("#976 대상에서 전부 읽지 못하면 합성 입력을 만들지 않는다",
          not missing_body and "고정 소스를 읽지 못했다" in missing.reason, missing.reason)

    (paths.repo / header).write_text("class ALiveEdit {};\n", encoding="utf-8")
    _, body, declarations = _captured_source_prompt(paths, key, [header, impl])
    check("#976 커밋 생략 시 미커밋 현재 파일을 읽는다",
          "class ALiveEdit {};" in body and declarations == {"ALiveEdit", "AHeadOnly"})


def test_commit_pinned_submodule_sources(tmp):
    from master.context_search.paths import SourceScope

    origin = tmp / "dep-origin"
    origin.mkdir()
    _fixture_git(origin, "init", "-q")
    leaf = "Thing.h"
    (origin / leaf).write_text("class AOldDependency {};\n", encoding="utf-8")
    old = _fixture_commit(origin)
    (origin / leaf).write_text("class ANewDependency {};\n", encoding="utf-8")
    new = _fixture_commit(origin)

    module = "vendor/dep"
    paths = ProjectPaths(name="SUB", root=tmp / "pinned-submodule",
                         scope=SourceScope(roots=(module,), submodules=(module,)))
    paths.repo.mkdir(parents=True)
    _fixture_git(paths.repo, "init", "-q")
    _fixture_git(paths.repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(origin), module)
    _fixture_git(paths.repo / module, "checkout", "-q", "--detach", old)
    target = _fixture_commit(paths.repo)
    _fixture_git(paths.repo / module, "checkout", "-q", "--detach", new)
    _fixture_commit(paths.repo)

    _, body, declarations = _captured_source_prompt(paths, f"{module}/Thing", [f"{module}/{leaf}"], commit=target)
    check("#976 상위 커밋의 gitlink에서 서브모듈의 본문과 선언을 읽는다",
          "class AOldDependency {};" in body and "ANewDependency" not in body
          and declarations == {"AOldDependency"})


def test_cloud_scope_rules_only_for_cloud():
    """`#848` — 작업 범위 규칙은 상용 프롬프트(`limit=None`)에만, 한 번."""
    from master.context_synth.prompt import Grounding as _G, build as _build, CLOUD_SCOPE_RULES
    files, bodies = ["Source/Game/Monster.h"], {"Source/Game/Monster.h": HEADER}
    cloud = _build(files=files, bodies=bodies, grounding=_G(), limit=None)
    local = _build(files=files, bodies=bodies, grounding=_G(), limit=4000)
    check("#848 상용 프롬프트에 한 번", cloud.count(CLOUD_SCOPE_RULES) == 1)
    check("#848 로컬 프롬프트에는 없다", CLOUD_SCOPE_RULES not in local)
    check("#848 규칙은 소스 본문보다 앞이다", cloud.index(CLOUD_SCOPE_RULES) < cloud.index("파일 경로:"))


if __name__ == "__main__":
    sys.exit(main())
