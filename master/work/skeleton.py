"""헤더의 **동결 선언**을 읽어 대조한다 — 결정적이고 LLM 을 쓰지 않는다.

로컬 모델이 쓴 본문을 클라우드로 다시 볼 때 층1(`layer1`)이 쓴다. 이름은 골조 방식 때의 것이다 — 골조를 만들고
등록 전에 빌드해 보던 코드는 `#1519` 에서 지웠다. 지금 할 일은 하위 티켓에 있다.

키는 본문 `{` 나 `;` **앞까지** + 공백 정규화다. 그래서 인라인 본문을 채우면서 `;` 가 `{…}` 로 바뀌어도
**같은 키**로 남는다(선언과 정의가 한 키). 반대로 시그니처를 고치면 키가 달라져 잡힌다. 추출기는 원전
`worker/validator._frozen_decls` 를 옮긴 것이다.

    [PSEUDO] · [PSEUDO:N] · [IMPL]              구현한 뒤 남아 있으면 안 되는 태그
    [DOC] · [STATE] · [BIND] · [REPLICATED]     보존하는 태그
"""
from __future__ import annotations

import re

VOLATILE_TAGS = ("[PSEUDO]", "[IMPL]")
PERMANENT_TAGS = ("[DOC]", "[STATE]", "[BIND]", "[REPLICATED]")

# ── 동결 선언 추출 (원전 worker/validator.py 이식 + 실측으로 메운 구멍) ───────────
#
# [중요] **원전 목록에 구멍이 있었다** (실측 2026-08-11, 이 프로젝트 헤더 857개):
#
#     GENERATED_USTRUCT_BODY          97회   ← 원전 목록에 없다
#     DECLARE_LOG_CATEGORY_EXTERN     25회   ← 없다
#     DECLARE_DYNAMIC_MULTICAST_…     19회   ← 없다
#     UE_DECLARE_GAMEPLAY_TAG_EXTERN         ← 없다 (그래서 태그 헤더의 동결이 0개였다)
#
# 그래서 `GENERATED_*BODY` 와 `DECLARE_`/`UE_DECLARE_` 계열을 접두어로 받는다.
#
# [주의] **대문자 매크로를 통째로 받지는 않는다.** 같은 실측에서 `UE_LOG` 가 헤더의 **인라인 본문에
# 23회** 나왔다 — 그것까지 동결하면 워커가 로그 문구만 고쳐도 위반이 뜬다. *정상 작업을 막는
# 게이트가 통과시키는 게이트보다 나쁘다*(사실 게이트에서 이미 내린 판단). 프로젝트 고유
# 매크로(`PODS_SAFE_CALL` 130회 등)도 선언인지 문장인지 모르므로 넣지 않는다.
_DECL_MACRO = re.compile(
    r"^(GENERATED_\w*BODY|(UE_)?DECLARE_\w+|UPROPERTY|UFUNCTION|UCLASS|USTRUCT"
    r"|UENUM|UINTERFACE|UDELEGATE)\b")
_CLASS_DECL = re.compile(r"^(class|struct)\s+\w")
# `<반환타입…> <이름>(` — 타입 토큰 + 공백 + 이름 + `(`. 베어 호출 `Foo();` 는 안 걸린다.
_FUNC_SIG = re.compile(r"^[A-Za-z_][\w:<>,\*&\s~]*\s[~\w:]+\s*\(")
# 본문 문장 키워드 — `return Foo();` 가 선언으로 오인되지 않게
_STMT_KW = re.compile(r"^(return|if|else|for|while|switch|do|case|throw|delete|new"
                      r"|co_return|co_await|using|typedef)\b")

_FENCE_ANY = re.compile(r"^\s*```", re.MULTILINE)

HEADER_SUFFIXES = (".h", ".hpp")


def strip_comments(text: str) -> str:
    """`//` 줄과 `/* */` 블록을 지운다 — 태그가 선언 키에 섞이지 않게."""
    text = re.sub(r"/\*.*?\*/", " ", text or "", flags=re.DOTALL)
    return re.sub(r"//[^\n]*", "", text)


def frozen_decls(header: str) -> set:
    """헤더의 **동결 대상 선언 키 집합.** [중요] 결정적 — LLM 0.

    포함: UE 매크로 · `class`/`struct` 선언 · 함수 시그니처(선언이든 인라인 정의든).
    [주의] 생성자·단독 멤버변수 rename 은 커버하지 않는다(원전과 같은 한계) — 백스톱은
    층2 재점검과 통합 빌드다.

    [주의] **키를 줄 단위로 뽑는다** — 그래서 `class A { void f(int); };` 처럼 **한 줄에 몰아 쓴**
    선언은 `class A` 하나로만 잡히고 그 안의 함수는 동결되지 않는다(실측 2026-08-12, 소 1.4.2
    를 배선하다 확인). 이 프로젝트의 헤더는 UE 관례대로 줄을 나눠 쓰므로 실사용에서는 문제가
    없었지만(857개 회귀에서 동결 12,719개), **생성 코드가 한 줄로 뭉치면 조용히 헐거워진다.**
    """
    out: set = set()
    for raw in strip_comments(header).splitlines():
        line = re.sub(r"\s+", " ", raw).strip()
        if not line:
            continue
        if _DECL_MACRO.match(line) or _CLASS_DECL.match(line):
            out.add(re.split(r"[{;]", line, 1)[0].strip())
        elif "(" in line and not _STMT_KW.match(line) and _FUNC_SIG.match(line):
            # [중요] `;`(선언)와 `{`(정의)가 같은 키가 된다 — 본문을 채워도 동결이 안 깨진다
            out.add(re.split(r"[{;]", line, 1)[0].strip())
    return out


def violation(original: str, new: str) -> str:
    """동결 위반 사유, 없으면 `""`. **추가는 허용** — `original ⊆ new` 만 본다 (소 2.1.1).

    [중요] 방향이 중요하다. 워커가 멤버를 *더하는* 것은 정상이고(구현하다 보면 헬퍼가 생긴다),
    **기존 선언을 바꾸거나 지우는 것**만 병렬을 깨뜨린다.
    """
    missing = frozen_decls(original) - frozen_decls(new)
    if not missing:
        return ""
    shown = sorted(missing)[:3]
    more = f" (외 {len(missing) - 3}개)" if len(missing) > 3 else ""
    return "동결 인터페이스 변경/삭제: " + " | ".join(shown) + more


def is_header(path: str) -> bool:
    return str(path or "").lower().endswith(HEADER_SUFFIXES)
