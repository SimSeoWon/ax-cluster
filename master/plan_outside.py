"""플랜 대상에 적힌 저장소 밖 파일 — 검사 실패가 이번 일감 것인지 가를 때 본다 (`#1503`).

일감 변경은 git 이 아는 파일뿐이라, 저장소 밖에 새로 만든 확인 스크립트의 실패는 플랜에 적혀 있어도 늘 「일감 변경 밖」이었다.
플랜은 사용자가 동의한 목록이므로 그 대상 칸에 **전체 경로로** 적힌 파일과 폴더 안의 파일은 이번 일감 것으로 본다.
"""
from __future__ import annotations

import os
import re
from pathlib import Path, PurePosixPath

_PATH = re.compile(r"(?<![\w.~/:-])(~?/[^\s`|·,;()<>]+)`?(\s*\([^()]*읽기[^()]*\))?")


def clean(path) -> str:
    """앞에 붙은 ./ 만 뗀다. 전체 경로는 .. 를 풀어 적는다."""
    text = str(path).strip()
    while text.startswith("./"):
        text = text[2:]
    return os.path.normpath(os.path.expanduser(text)) if text.startswith(("/", "~/")) else text


def targets(cells) -> dict[str, bool]:
    """대상 칸들에 적힌 전체 경로 → 고쳐도 되는가. (읽기만)으로만 적힌 것은 False."""
    out: dict[str, bool] = {}
    for cell in cells:
        for path, read_only in _PATH.findall(str(cell or "")):
            key = clean(path.rstrip("."))
            out[key] = out.get(key, False) or not read_only
    return out


def _within(path: str, folder: str) -> bool:
    return PurePosixPath(path).is_relative_to(folder)


def own(path: str, listed: dict[str, bool], repo) -> bool:
    """이 바깥 경로가 플랜 대상인가. 가장 가까운 대상이 정하고, 운영 저장소 안과 너무 넓은 폴더는 아니다."""
    if not path.startswith("/") or _within(path, str(repo)):
        return False
    wide = (str(repo), str(Path.home()))
    near = [t for t in listed if _within(path, t) and len(PurePosixPath(t).parts) > 2
            and not any(_within(w, t) for w in wide)]
    return bool(near) and listed[max(near, key=len)]
