"""두 PC 의 ComfyUI 로 컨셉 그림을 만들고 고치고 골라 3D 모델로 잇는다 (`#1530`·`#1531`).

    python -m master.comfy make <요청> --text-file <설명 파일> [--count 4]    만들어 .33 화면에 모은다
    python -m master.comfy edit <요청> <번호> --text-file <고칠 내용 파일>      고친 그림을 다음 번호로 더한다
    python -m master.comfy pick <요청> <번호> --why-file <이유 파일>           사용자가 고른 것을 적는다
    python -m master.comfy model <요청>                                    마지막에 고른 그림으로 3D 모델을 만든다
    python -m master.comfy close                                          사용자가 다 봤다 — .33 을 끈다
    python -m master.comfy remove <요청>                                   .33 의 그 요청 폴더만 지운다

PC 와 경로는 `pcs.yaml` 에 있다. 그림과 기록은 마스터의 `~/ax-state/comfy/<요청>/` 에, 진행 로그는 같은 곳의
`comfy.log` 에 남는다. 종료 코드: 0 다 됐다 · 1 못 한 것이 있다(까닭을 말한다) · 2 시작하지 않았다.
"""
from __future__ import annotations

import argparse
import logging
import signal
import sys
from pathlib import Path

from . import request as R
from .pc import PCError


def told(cfg: R.Config, made: dict) -> int:
    """화면에 넣었는지와 못 한 것을 말한다 → 종료 코드."""
    print(f"{cfg.show} 화면에 넣음" if made["shown"] else f"{cfg.show} 화면에 넣지 않음")
    for p in made["problems"]:
        print(f"[주의] {p}")
    return 1 if made["problems"] else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m master.comfy", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, default=R.CONFIG)
    sub = ap.add_subparsers(dest="what", required=True)
    m = sub.add_parser("make")
    m.add_argument("name")
    m.add_argument("--text-file", type=Path, required=True)
    m.add_argument("--count", type=int, default=4)
    e = sub.add_parser("edit")
    e.add_argument("name")
    e.add_argument("number", type=int)
    e.add_argument("--text-file", type=Path, required=True)
    p = sub.add_parser("pick")
    p.add_argument("name")
    p.add_argument("number", type=int)
    p.add_argument("--why-file", type=Path, required=True)
    sub.add_parser("model").add_argument("name")
    sub.add_parser("close")
    sub.add_parser("remove").add_argument("name")
    a = ap.parse_args(argv)
    cfg = R.load(a.config)
    cfg.keep.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", force=True,
                        handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(cfg.keep / "comfy.log")])
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))       # 정리하고 끝나게 한다
    try:
        if a.what == "make":
            made = R.make(cfg, a.name, a.text_file.read_text(encoding="utf-8"), a.count)
            for n, i in made["images"].items():
                print(f"{n}번 · {i['pc']} · {i['sec']}초 · 시드 {i['seed']}")
            print(f"그림 {len(made['images'])}/{made['count']}장 · 보관 {cfg.keep / a.name}")
            return told(cfg, made)
        if a.what == "edit":
            n, made = R.edit(cfg, a.name, a.number, a.text_file.read_text(encoding="utf-8"))
            if i := made["images"].get(str(n)):
                print(f"{a.number}번을 고쳐 {n}번 · {i['pc']} · {i['sec']}초 · {cfg.keep / a.name / f'{a.name}_{n}.png'}")
            return told(cfg, made)
        if a.what == "pick":
            last = R.pick(cfg, a.name, a.number, a.why_file.read_text(encoding="utf-8"))["picks"][-1]
            print(f"{a.name} {last['image']}번을 골랐다고 적었다 — {last['why']}")
            return 0
        if a.what == "model":
            k, made = R.model(cfg, a.name)
            if i := made["models"].get(str(k)):
                print(f"{i['image']}번으로 모델 {k} · {i['pc']} · {i['sec']}초 · 시드 {i['seed']}")
                print(f"여덟 방향 {cfg.keep / a.name / f'{a.name}_model{k}.png'}")
            return told(cfg, made)
        if a.what == "close":
            off = R.close(cfg)
            print(f"껐다: {', '.join(off)}" if off else "우리가 켠 ComfyUI 가 없다")
        else:
            print(f"{cfg.show} 에서 {R.remove(cfg, a.name)}개를 지웠다. 마스터 보관본은 그대로다")
        return 0
    except R.Refused as e:
        print(f"시작하지 않았다 — {e}")
        return 2
    except (PCError, OSError) as e:
        print(f"실패 — {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
