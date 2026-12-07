"""운영 문서 최신화: plan(읽기), draft(LLM 수정안), apply(명시 승인)."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

from . import LANES, DocSyncError, read_text
from .registry import collect


def _doc_summary(doc):
    """문서별 요약. inventory 문서만 미언급 모듈을 덧붙인다 — 나머지는 종전 형태 그대로."""
    item = {key: doc[key] for key in ("id", "path", "target", "role", "protected")}
    if doc.get("inventory"):
        undocumented = doc.get("undocumented", [])
        item.update(inventory=True, undocumented_count=len(undocumented),
                    undocumented=undocumented)
    return item


def _summary(plan):
    summary = {"schema_version": plan["schema_version"], "root": plan["root"],
            "registry": plan["registry"], "head": plan["head"],
            "documents": [_doc_summary(doc) for doc in plan["documents"]]}
    if "selection" in plan:
        summary["selection"] = plan["selection"]
    return summary


def _save(path, artifact, plan):
    destination = Path(path).expanduser().absolute()
    root = Path(plan["root"])
    reserved = {Path(plan["registry"])}
    for doc in plan["documents"]:
        reserved.add(root / doc["target"])
        reserved.update(root / item["path"] for item in doc["evidence"])
    if destination.resolve() in reserved or destination.is_symlink():
        raise DocSyncError("수정안 출력은 등록목록·문서·근거 파일을 덮을 수 없다")
    try:
        with destination.open("x", encoding="utf-8") as stream:
            json.dump(artifact, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
    except OSError as exc:
        raise DocSyncError(f"수정안을 저장할 수 없다(기존 파일 덮기 금지): {destination}: {exc}") from exc


def _raw_path(out, doc_id):
    """문서별 응답 원문 파일 — `<out>.<id>.raw.txt` (`#1042`). id 는 파일 이름에 안전한 글자만 남긴다."""
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", str(doc_id)) or "unknown"
    return Path(f"{out}.{safe}.raw.txt")


def _save_raw(path, raw):
    """해석에 실패한 LLM 응답 원문을 새 파일로 남긴다. 기존 파일은 덮지 않는다."""
    try:
        with path.expanduser().absolute().open("x", encoding="utf-8") as stream:
            stream.write(raw)
        print(f"[doc-sync] 응답 원문 저장: {path} ({len(raw)}자)", file=sys.stderr)
    except OSError as exc:
        print(f"[doc-sync] 응답 원문 저장 실패: {path}: {exc}", file=sys.stderr)


def _commit_message(artifact, written):
    """적용 커밋 메시지 — 문서 ID·경로와 대조 리뷰어를 남긴다."""
    by_target = {doc.get("target"): doc for doc in artifact.get("documents", [])}
    lines = [f'docs(doc-sync): 등록 문서 최신화 — {", ".join(written)}', ""]
    for path in written:
        doc = by_target.get(path, {})
        check = doc.get("verification") or {}
        lines.append(f'- {doc.get("id", "?")}: {path} · 근거 대조 {check.get("reviewer", "?")} '
                     f'{check.get("verdict", "?")} · 작성 {artifact.get("lane", "?")}')
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "draft", "apply"):
        command = sub.add_parser(name)
        command.add_argument("--root", type=Path, default=Path.cwd())
        command.add_argument("--registry", type=Path, default=Path("docs/document-registry.json"))
        if name != "apply":
            command.add_argument("--id", action="append", dest="ids")
            command.add_argument("--since", help="영향 문서 탐지의 시작 커밋")
            command.add_argument("--until", help="종료 커밋 (since 지정 시 기본 HEAD)")
        if name == "draft":
            command.add_argument("--project", required=True, help="사용량을 기록할 마운트된 프로젝트")
            command.add_argument("--out", type=Path, required=True)
            command.add_argument("--lane", choices=LANES, default="codex")
            command.add_argument("--timeout", type=int, default=180)
            command.add_argument("--verify-timeout", type=int, default=300,
                                 help="근거 대조 패스 호출 하나의 제한 시간(초)")
        if name == "apply":
            command.add_argument("--artifact", type=Path, required=True)
            command.add_argument("--confirm", action="store_true")
            command.add_argument("--approve", action="append", dest="approved_ids")
            command.add_argument("--allow-protected", action="store_true")
    args = parser.parse_args(argv)
    try:
        root = args.root.expanduser().resolve(strict=True)
        registry = args.registry.expanduser()
        if not registry.is_absolute():
            registry = root / registry
        if args.command == "apply":
            from .apply import apply_draft
            from . import publish
            artifact = json.loads(read_text(args.artifact))
            # 🔴 `#1186` — 쓰기 전 관문(잠금·main·origin/main·대상 미커밋)을 통과해야 쓴다
            hook = (lambda paths: publish.preflight(root, paths)) if args.confirm else None
            result = apply_draft(root, registry, artifact, confirm=args.confirm,
                                 approved_ids=args.approved_ids,
                                 allow_protected=args.allow_protected, before_write=hook)
            if args.confirm and result["written"]:
                # 🔴 `#1186` — 쓴 문서만 커밋하고 push 한다. 실패면 rc 1(완료 아님)
                result["publish"] = publish.publish(root, result["written"],
                                                    _commit_message(artifact, result["written"]))
                if not result["publish"]["ok"]:
                    print(json.dumps(result, ensure_ascii=False, indent=2))
                    return 1
        else:
            plan = collect(root, registry, ids=args.ids, since=args.since, until=args.until)
            if args.command == "plan":
                result = _summary(plan)
            else:
                from ..context_search.paths import resolve_mounted_only
                from .draft import generate
                paths = resolve_mounted_only(args.project)
                # 출력을 덮지 않을 수 있는지 비용이 드는 호출 전에 확인한다.
                if args.out.exists() or args.out.is_symlink() or not args.out.parent.is_dir():
                    raise DocSyncError("수정안 출력은 존재하지 않는 파일·존재하는 부모 디렉토리여야 한다")
                artifact = generate(plan, lane=args.lane, timeout=args.timeout,
                                    usage_log=paths.usage_log)
                # 🔴 `#1186` — 근거와 어긋난 수정안은 저장 전에 다른 계열 대조로 걸러 failures 로 옮긴다
                from .verify import check as verify_check
                artifact = verify_check(artifact, lane=args.lane, timeout=args.verify_timeout,
                                        usage_log=paths.usage_log)
                # 🔴 `#1042` — 문서 단위 실패가 있어도 성공분은 저장한다. 실패는 사유와 함께 따로 보이고
                #    응답 원문은 문서마다 `<out>.<id>.raw.txt` 로 남긴다. 실패가 하나라도 있으면 rc 1.
                failures = artifact.get("failures") or []
                _save(args.out, artifact, plan)
                for failure in failures:
                    if failure.get("raw_response"):
                        _save_raw(_raw_path(args.out, failure.get("id", "")), failure["raw_response"])
                result = {"ok": not failures, "artifact": str(args.out.absolute()),
                          "documents": [{"id": doc["id"], "decision": doc["decision"],
                                         "reason": doc["reason"], "diff": doc["diff"]}
                                        for doc in artifact["documents"]],
                          "failures": [{"id": f.get("id"), "reason": f.get("reason")} for f in failures]}
                if "selection" in artifact:
                    result["selection"] = artifact["selection"]
                if failures:
                    print(json.dumps(result, ensure_ascii=False, indent=2))
                    print(f"[doc-sync] 실패 문서 {len(failures)}건 · 성공 {len(artifact['documents'])}건 — "
                          f"성공분은 {args.out} 에 저장했다", file=sys.stderr)
                    return 1
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (DocSyncError, OSError, ValueError, TypeError) as exc:
        print(f"[doc-sync] 실패: {exc}", file=sys.stderr)
        raw = getattr(exc, "raw_response", None)
        if args.command == "draft" and raw:
            _save_raw(Path(f"{args.out}.raw.txt"), raw)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
