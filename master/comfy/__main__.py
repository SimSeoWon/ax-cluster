"""두 PC 의 ComfyUI 로 컨셉 그림을 나눠 만든다 (`#1530`).

    python -m master.comfy make <요청> --text-file <설명 파일> [--count 4]    만들어 .33 화면에 모은다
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m master.comfy", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", type=Path, default=R.CONFIG)
    sub = ap.add_subparsers(dest="what", required=True)
    m = sub.add_parser("make")
    m.add_argument("name")
    m.add_argument("--text-file", type=Path, required=True)
    m.add_argument("--count", type=int, default=4)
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
            print(f"{cfg.show} 화면에 넣음" if made["shown"] else f"{cfg.show} 화면에 넣지 않음")
            for p in made["problems"]:
                print(f"[주의] {p}")
            return 1 if made["problems"] else 0
        if a.what == "close":
            off = R.close(cfg)
            print(f"껐다: {', '.join(off)}" if off else "우리가 켠 ComfyUI 가 없다")
        else:
            print(f"{cfg.show} 에서 {R.remove(cfg, a.name)}장을 지웠다. 마스터 보관본은 그대로다")
        return 0
    except R.Refused as e:
        print(f"시작하지 않았다 — {e}")
        return 2
    except (PCError, OSError) as e:
        print(f"실패 — {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
