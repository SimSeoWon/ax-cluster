"""`#1453` C++ 티켓 — 등록할 때의 확인, 0단계, 채우기, 티켓에 없는 변경, 못 읽는 줄, CP949 파일.

임시 Git 저장소만 쓴다. 실행: .venv/bin/python master/test_cpp_ticket.py
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from master.work import cpp_ticket as C                                 # noqa: E402
from master.work import prefill, prefill_close, ticket_check as T       # noqa: E402

PASS = FAIL = 0
H, CPP = "Source/NS/Shop.h", "Source/NS/Shop.cpp"
HEAD = '''#pragma once

#include "CoreMinimal.h"
#include "Shop.generated.h"

class UItem;

/** 아이템을 판다. */
UCLASS()
class NS_API AShop : public AActor
{
	GENERATED_BODY()

public:
	/** 아이템을 산다. */
	UFUNCTION(BlueprintCallable, Category = "Shop")
	bool Buy(UItem* Item, int32 Count = 1);

	int32 GetPrice(const UItem* Item) const;

private:
	UPROPERTY(EditAnywhere)
	int32 Money = 0;
};
'''
BODY = '''#include "Shop.h"

bool AShop::Buy(UItem* Item, int32 Count)
{
	// 돈이 모자라면 사지 못한다
	return Money >= GetPrice(Item) * Count;
}

int32 AShop::GetPrice(const UItem* Item) const
{
	return Item ? Item->Cost : 0;
}
'''
BASE = {H: HEAD, CPP: BODY}
STUBS = BODY.replace("	// 돈이 모자라면 사지 못한다\n	return Money >= GetPrice(Item) * Count;", "	return {};")


def check(name: str, ok: bool, detail="") -> None:
    global PASS, FAIL
    PASS, FAIL = PASS + bool(ok), FAIL + (not ok)
    if not ok:
        print(f"FAIL {name} {detail}")


def job(target: str, type_: str = "수정", kind: str = "함수", code: str = "", files=(H, CPP)) -> dict:
    return {"id": "A1", "type": type_, "kind": kind, "files": list(files), "target": target, "todo": "한다", "code": code}


def run(new: dict, *items, old: dict = BASE, zero: bool = False) -> T.Found:
    files = {**{f: old.get(f) for it in items for f in it["files"]}, **old, **new}
    return T.compare(files, list(items), lambda p: old.get(p, ""), zero=zero)


def with_decl(text: str) -> str:
    return HEAD.replace("private:", f"{text}\n\nprivate:")


def test_unusable() -> None:
    def why(*a, **kw) -> str:
        return " ".join(T.unusable([job(*a, **kw)], lambda p: BASE.get(p, "")))

    check("있는 함수", why("AShop::Buy") == "" and why("bool AShop::Buy(UItem* Item, int32 Count)") == "", why("AShop::Buy"))
    check("클래스", why("class NS_API AShop : public AActor", kind="클래스") == "")
    check("멤버", why("AShop::Money") == "")
    check("없는 함수", "수정할 AShop::Sell 이 시작 지점의" in why("AShop::Sell"))
    check("클래스 이름을 빠뜨림", "AShop::Buy 처럼 클래스 이름까지" in why("Buy"))
    check("이미 있는 새 이름", "이미 있다" in why("AShop::Buy", "신규"))
    check("앞에 이름만 적은 클래스는 새로 만들 수 있다", why("class UItem", "신규", "클래스") == "")
    check("선언을 못 읽음", "C++ 로 읽지 못한다" in why("AShop::Buy", code="bool Buy(((")) 
    check("선언을 읽음", why("AShop::Buy", code="UFUNCTION(BlueprintCallable)\nvirtual bool Buy(UItem* Item)") == "")
    check("구간", why("Money >= GetPrice(Item)", kind="구간") == "" and "없다" in why("NoSuchText", kind="구간"))


def test_judge() -> None:
    def line(new: dict, item: dict, **kw) -> tuple:
        got = run(new, item, **kw).lines[0]
        return got.ok, got.why

    fixed = {CPP: BODY.replace("* Count", "* Count + 1")}
    check("고침", line(fixed, job("AShop::Buy")) == (True, ""), line(fixed, job("AShop::Buy")))
    check("그대로", line({}, job("AShop::Buy"))[0] is False)
    check("주석만 바꾸면 그대로다", line({CPP: BODY.replace("모자라면", "없으면")}, job("AShop::Buy"))[0] is False)
    check("설명은 item.files 가 아니라 이름으로 찾는다", line(fixed, job("AShop::GetPrice"))[0] is False)
    new_h, new_cpp = with_decl("	void Close();"), BODY + "\nvoid AShop::Close()\n{\n	Money = 0;\n}\n"
    check("새 함수", line({H: new_h, CPP: new_cpp}, job("AShop::Close", "신규", code="void Close();"))[0] is True)
    check("적힌 선언과 다름", "적힌 선언과 다르다" in line({H: new_h, CPP: new_cpp}, job("AShop::Close", "신규", code="bool Close();"))[1])
    got = line({H: new_h}, job("AShop::Close", "신규"))
    check("헤더에만 선언", got == (False, "AShop::Close 은 선언만 있고 .cpp 에 없다"), got)
    more = run({H: new_h, **fixed}, job("AShop::Buy")).extra
    check("맡지 않은 것도 .cpp 에 없으면 알린다", any(".cpp 에 없다" in r for r in more), more)
    gone = {H: HEAD.replace("	int32 GetPrice(const UItem* Item) const;\n", ""), CPP: BODY.split("int32 AShop::GetPrice")[0]}
    check("지움", line(gone, job("AShop::GetPrice", "제거"))[0] is True)
    check("선언이 남음", line({CPP: gone[CPP]}, job("AShop::GetPrice", "제거"))[0] is False)
    span = job("Money >= GetPrice(Item)", kind="구간")
    check("구간을 고침", line({CPP: BODY.replace("Money >= GetPrice", "Money > GetPrice")}, span)[0] is True)
    check("구간을 품은 함수가 바뀜", line({CPP: BODY.replace("* Count;", "* Count && Count > 0;")}, span)[0] is True)
    check("구간과 다른 곳이 바뀜", line({CPP: BODY.replace("Item->Cost : 0", "Item->Cost : 1")}, span)[0] is None)


def test_macros() -> None:
    """매크로 줄은 함수가 아니라 그것을 품은 클래스나 네임스페이스의 줄이다 (#1499)."""
    attr = with_decl("	FData Speed;\n	SHOP_ACCESSORS(AShop, Speed)\n\n	FData Power;\n	SHOP_ACCESSORS(AShop, Power)")
    got = C.read(attr)
    check("세미콜론 없는 매크로를 읽는다", got.bad == () and not [u for u in got.units if u.kind == C.FUNC and "ACCESSORS" in u.name], got.bad)
    check("매크로를 품은 클래스", [u.owner for u in got.units if "ACCESSORS" in u.head] == ["AShop", "AShop"], got.units)
    check(".cpp 에 없다고 하지 않는다", C.bodiless(BASE, {**BASE, H: attr}) == [], C.bodiless(BASE, {**BASE, H: attr}))
    check("세미콜론을 붙여도 같다", C.bodiless(BASE, {**BASE, H: with_decl("	SHOP_ACCESSORS(AShop, Speed);")}) == [])
    log = BODY.replace("	// 돈이", "	SHOP_LOG(Item)\n	// 돈이")
    check("함수 안의 매크로는 그 함수의 것이다", C.diff(log, log.replace("SHOP_LOG(Item)", "SHOP_LOG(Count)"))[1] == ["AShop::Buy(UItem*,int32)"])
    check("대문자 이름의 생성자", C.bodiless({}, {H: "struct SHOP\n{\n	SHOP(int32 A);\n};\n"}) == ["SHOP::SHOP"])
    tags = "namespace ShopTags\n{\n	UE_DECLARE_GAMEPLAY_TAG_EXTERN(Open);\n%s}\n"
    old, item = {H: tags % ""}, job("ShopTags", kind="클래스", code="UE_DECLARE_GAMEPLAY_TAG_EXTERN(Closed);", files=[H])
    for name, more, want in (("더함", "Closed", True), ("다른 것을 더함", "Other", False)):
        line = run({H: tags % f"	UE_DECLARE_GAMEPLAY_TAG_EXTERN({more});\n"}, item, old=old).lines[0]
        check(f"태그 {name}", line.ok is want and ("Closed" in line.why) is not want, line)
    check("태그가 그대로다", run({}, item, old=old).lines[0].ok is False)


def test_marks() -> None:
    """표시는 티켓에 적은 만큼만 견주고, 더한 지정자는 알린다 (#1499)."""
    def line(mark: str, code: str, target="AShop::Open", type_="신규") -> tuple:
        text = {H: with_decl(f"	{mark}\n	int32 Count = 0;\n\n	void Open();"), CPP: BODY + "\nvoid AShop::Open()\n{\n	Money = 1;\n}\n"}
        got = run(text, job(target, type_, code=code)).lines[0]
        return got.ok, got.why

    say = "UPROPERTY(EditAnywhere, meta = (ClampMin = \"0, 1\", Units))"
    for name, mark, code, want, word in (
            ("같다", say, f"{say} int32 Count = 0;", True, ""),
            ("띄어쓰기와 순서", "UPROPERTY(meta=(Units,ClampMin=\"0, 1\"),EditAnywhere)", f"{say} int32 Count = 0;", True, ""),
            ("적지 않음", say, "int32 Count = 0;", True, ""),
            ("더함", say, "UPROPERTY(EditAnywhere) int32 Count = 0;", True, "meta=Units"),
            ("뺌", "UPROPERTY()", "UPROPERTY(EditAnywhere) int32 Count = 0;", False, "다르다"),
            ("값이 다름", say, "UPROPERTY(meta=(ClampMin=\"0\")) int32 Count = 0;", False, "다르다"),
            ("표시가 없음", "", "UPROPERTY() int32 Count = 0;", False, "다르다"),
            ("처음 값이 다름", say, "int32 Count = 1;", False, "다르다")):
        got = line(mark, code)
        check(f"표시 — {name}", got[0] is want and (word in got[1] if word else not got[1]), got)
    check("클래스를 가리킨 항목의 멤버", line(say, "int32 Count = 0;", "class AShop", "수정")[0] is True)
    check("없는 멤버", "코드 `없음`" in line(say, "int32 Other = 0;")[1])
    func = {H: HEAD.replace('Category = "Shop"', 'Category = "Shop", Exec'), CPP: BODY.replace("* Count", "* Count + 1")}
    got = run(func, job("AShop::Buy", code='UFUNCTION(BlueprintCallable, Category = "Shop")\nbool Buy(UItem* Item, int32 Count);')).lines[0]
    check("함수에 더한 지정자", got.ok is True and "Exec" in got.why, got)


def test_engine_made() -> None:
    """원래 본문이 없는 선언은 빠졌다고 적지 않는다."""
    for text, want in (
            ("	UFUNCTION(BlueprintImplementableEvent)\n	void OnOpen();", []),
            ("	virtual void Tick() = 0;", []),
            ("	AShop(const AShop&) = delete;", []),
            ("	virtual void Say() PURE_VIRTUAL(AShop::Say, );", []),
            ("	void Now() { Money = 1; }", []),
            ("	DECLARE_EVENT(AShop, FOnOpen)", []),
            ("	UFUNCTION(Server, Reliable)\n	void ServerBuy();", ["AShop::ServerBuy_Implementation"]),
            ("	UFUNCTION(BlueprintNativeEvent)\n	void Ring();", ["AShop::Ring_Implementation"]),
            ("	void Close();", ["AShop::Close"])):
        got = C.bodiless(BASE, {**BASE, H: with_decl(text)})
        check(f"본문 — {text.split()[0]}", got == want, f"{text} → {got}")
    made = BODY + "\nvoid AShop::ServerBuy_Implementation()\n{\n}\n"
    server = with_decl("	UFUNCTION(Server, Reliable)\n	void ServerBuy();")
    check("_Implementation 이 있으면 된다", C.bodiless(BASE, {H: server, CPP: made}) == [])
    check("함수와 _Implementation 은 한 항목이다", run({H: server, CPP: made}, job("AShop::ServerBuy", "신규")).lines[0].ok is True)


def test_zero() -> None:
    """0단계 — 새 함수는 임시 안쪽만 두고, 원래 있던 것은 그대로다."""
    def bad(new: dict) -> list:
        return [p for p in run({**BASE, **new}, job("AShop::Open", "신규"), zero=True).problems]

    for body, good in (("	return {};", True), ("	return{} ;", True), ("", True), ("	// 연다\n", True),
                       ("	Super::Open();", True), ("	Super::Open();\n	return {};", True),
                       ("	static const FName Temp;\n	return Temp;", True), ("	return false;", False), ("	return nullptr;", False),
                       ("	static FName Temp;\n	return Temp;", False), ("	static const FName Temp = Make();\n	return Temp;", False),
                       ("	static const FName Temp;\n	return Other;", False), ("	Money = 1;\n	return {};", False)):
        got = bad({CPP: f"{BODY}\nbool AShop::Open()\n{{\n{body}\n}}\n"})
        check(f"임시 안쪽 {body!r}", (not got) == good, got)
    check("안쪽을 바꿈", "원래 있던 함수의 안쪽을 바꿨다" in " ".join(bad({CPP: STUBS})))
    check("함수를 지움", "원래 있던 함수를 지웠다" in " ".join(bad({CPP: BODY.split("int32 AShop::GetPrice")[0], H: HEAD})))
    check("줄을 바꿈", "원래 있던 줄을 바꾸거나" in " ".join(bad({H: HEAD.replace("Money = 0", "Money = 5")})))
    check("값과 형을 더함", bad({H: with_decl("	UPROPERTY()\n	TArray<UItem*> Items;\n\n	bool Open();")}) == [])
    check("계산을 숨긴 값", "선언이 아닌 줄" in " ".join(bad({CPP: BODY + "\nstatic auto Hidden = [](int32 A) { return A + 1; };\n"})))
    check("헤더 안의 본문도 본다", "안쪽을 비우지 않았다" in " ".join(bad({H: with_decl("	bool Open() { return Money > 0; }")})))
    check("다른 종류의 파일", "파이썬과 C++ 파일만" in " ".join(prefill.check({"a.md": "x"}, lambda _p: "")))
    old = "void AShop::Buy(int32 A)\n{\n	Money = A;\n}\n"
    check("같은 이름의 새 함수", C.zero(old, old + "\nvoid AShop::Buy(FName A)\n{\n}\n") == []
          and C.zero(old, old + "\nvoid AShop::Buy(FName A)\n{\n	Money = 1;\n}\n") != [])
    rules = prefill.zero_rules([H]) + prefill.work_rules([CPP])
    check("규칙", "return {};" in rules and "NotImplementedError" not in rules and prefill.zero_rules(["a.py"]) == prefill.RULES
          and prefill.work_rules(["a.py"]) == prefill.WORK_RULES)


def test_fill() -> None:
    old = {H: HEAD, CPP: STUBS}
    item = job("AShop::Buy")
    left = run({CPP: STUBS.replace("Item->Cost : 0", "Item->Cost : 2")}, item, old=old)
    check("맡고 비워 둠", any("AShop::Buy: 안쪽이 비어 있다" in p for p in left.problems), left)
    check("채움", run({CPP: BODY}, item, old=old).problems == ())
    check("진짜 빈 값", run({CPP: STUBS.replace("return {};", "return false;")}, item, old=old).problems == ())
    whole = job("class AShop", kind="클래스")
    check("클래스째 맡음", run({}, whole, old=old).problems != ())
    check("헤더만 적은 항목", run({}, job("class AShop", kind="클래스", files=[H]), old=old).problems != ())
    other = run({CPP: STUBS.replace("Item->Cost : 0", "Item->Cost : 2")}, job("AShop::GetPrice"), old=old)
    check("남의 빈 함수는 막지 않는다", other.problems == (), other.problems)
    fresh = run({CPP: BODY + "\nint32 AShop::Help()\n{\n	return {};\n}\n"}, job("AShop::GetPrice"))
    check("새로 만들고 비움", any("AShop::Help" in p for p in fresh.problems))
    void = BODY + "\nvoid AShop::Close()\n{\n}\n"
    got = run({CPP: void}, job("AShop::Close", "신규"))
    check("값이 없는 함수를 맡고 비움", got.problems != ())
    got = run({CPP: void}, whole)
    check("클래스만 맡았으면 막지 않고 보인다", got.problems == () and any("AShop::Close" in r for r in got.look), got)
    check("비어 있는 생성자", C.empty("AShop::AShop()\n{\n}\nAShop::~AShop()\n{\n}\n") == [])
    missed = prefill.missed(old, [job("AShop::GetPrice")])
    check("어느 티켓에도 없는 빈 함수", [d.name for d in missed] == ["AShop::Buy"], missed)
    check("맡았으면 빠진 것이 아니다", prefill.missed(old, [item]) == [])
    check("채운 함수", [d.name for d in prefill.filled(BASE, lambda p: old[p])] == ["AShop::Buy"])


def test_untold() -> None:
    both = {CPP: BODY.replace("* Count", "* Count + 1").replace("Item->Cost : 0", "Item->Cost : 9")}
    got = run(both, job("AShop::Buy"))
    check("티켓에 없는 변경", got.problems == () and len(got.extra) == 1, got.extra)
    row = got.extra[0]
    check("바뀐 줄을 그대로 보인다", "AShop::GetPrice" in row and "-	return Item ? Item->Cost : 0;" in row
          and "+	return Item ? Item->Cost : 9;" in row and "Count" not in row, row)
    check("보일 글", "```diff\n@@ " in T.render(got) and "티켓에 없는데 바뀐 것" in T.render(got))
    for name, text in (("멤버", HEAD.replace("int32 Money = 0", "int32 Money = 7")), ("부모", HEAD.replace("AActor", "APawn")),
                       ("표시", HEAD.replace("BlueprintCallable", "BlueprintPure")), ("include 를 지움", HEAD.replace('#include "CoreMinimal.h"\n', "")),
                       ("접근 지정을 지움", HEAD.replace("private:\n", "")), ("기본값", HEAD.replace("Count = 1", "Count = 2"))):
        check(f"{name} 변경", len(run({H: text}, job("AShop::GetPrice")).extra) >= 1, name)
    quiet = {H: HEAD.replace('#include "CoreMinimal.h"', '#include "CoreMinimal.h"\n#include "Item.h"').replace("판다", "사고판다"),
             CPP: BODY.replace("* Count", "* Count + 1")}
    check("include 를 더하거나 설명을 고친 것은 적지 않는다", run(quiet, job("AShop::Buy")).extra == ())
    check("순서만 바꿈", run({CPP: BODY.split("bool AShop")[0] + "int32 AShop::GetPrice" + BODY.split("int32 AShop::GetPrice")[1]
                          + "\nbool AShop::Buy" + BODY.split("bool AShop::Buy")[1].split("int32 AShop")[0]}, job("AShop::GetPrice")).problems == ())
    stray = run({"Source/NS/Other.cpp": "int32 A = 1;\n"}, job("AShop::Buy"))
    check("티켓에 없는 파일", any("티켓에 없는 파일이다" in r for r in stray.extra))
    check("파일을 지움", any("파일을 지웠다" in p for p in run({CPP: None}, job("AShop::Buy")).problems))


def test_unreadable() -> None:
    odd = BODY.replace("	return Item ? Item->Cost : 0;", "	return Item ? Item->Cost : 0 0;")
    got = run({CPP: odd}, job("AShop::GetPrice"))
    check("못 읽는 줄은 막지 않고 보인다", got.problems == () and any("0 0" in r for r in got.look), got)
    check("보일 글", "직접 확인할 줄" in T.render(got))
    lost = run({CPP: BODY.replace("int32 AShop::GetPrice(", "int32 AShop::GetPrice((")}, job("AShop::GetPrice"))
    check("읽지 못한 파일은 안 됐다고 단정하지 않는다", lost.lines[0].ok is not False, lost.lines)
    check("BOM 과 줄바꿈", C.diff(BODY, "\ufeff" + BODY.replace("\n", "\r\n")) == ([], [], []))


def test_declared() -> None:
    got = prefill.declared({H: HEAD, CPP: STUBS}, lambda _p: "")
    names = [(d.file, d.name) for d in got]
    check("헤더의 선언만 적는다", names == [(H, "AShop"), (H, "AShop::Buy"), (H, "AShop::GetPrice"), (H, "AShop::Money")], names)
    said = prefill.render(got)
    check("설명", "bool Buy(UItem* Item, int32 Count = 1)` — 아이템을 산다." in said and "class AShop : public AActor` — 아이템을 판다." in said, said)
    check("바뀐 선언", [d.new for d in prefill.declared({H: HEAD.replace("Count = 1", "Count = 2")}, lambda _p: HEAD)] == [False])


def test_cp949() -> None:
    """CP949 로 저장한 파일에서 한글 문구만 바뀌어도 알아본다."""
    text = BODY.replace("	return Money >=", '	UE_LOG(LogTemp, Log, TEXT("%s"));\n	return Money >=')
    with tempfile.TemporaryDirectory(prefix="ax-1453-") as td:
        repo = Path(td)

        def git(*args: str) -> str:
            return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", td, *args], check=True,
                                  capture_output=True, text=True).stdout.strip()

        git("init", "-q")
        revs = []
        for word in ("가게를 연다", "가게를 닫는다"):
            (repo / "Shop.cpp").write_bytes((text % word).encode("cp949"))
            git("add", "-A")
            git("commit", "-q", "-m", "x")
            revs.append(git("rev-parse", "HEAD"))
        old, new = (prefill_close._show(repo, r, "Shop.cpp") for r in revs)
        check("글자가 깨지지 않는다", "가게를 연다" in old and "\ufffd" not in old + new)
        check("문구 변경을 본다", C.diff(old, new)[1] == ["AShop::Buy(UItem*,int32)"], C.diff(old, new))
        check("없는 파일", prefill_close._show(repo, revs[0], "None.cpp") is None)


def main() -> int:
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print(f"OK test_cpp_ticket: {PASS}/{PASS + FAIL} 통과" if not FAIL else f"FAIL test_cpp_ticket: {PASS}/{PASS + FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
