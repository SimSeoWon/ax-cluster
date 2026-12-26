"""master.comfy — 나누기·이어받기·정리·거절(`#1530`)과 고치기·고르기·모델링(`#1531`)의 규칙. PC 와 ComfyUI 는 가짜다.

    .venv/bin/python master/test_comfy.py
"""
from __future__ import annotations

import io
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from master.comfy import request as R  # noqa: E402
from master.comfy.pc import PC, PCError  # noqa: E402

_out = io.BytesIO()
Image.new("RGB", (8, 8), "red").save(_out, "PNG")
PNG = _out.getvalue()
FLOW = {"1": {"class_type": "RandomNoise", "inputs": {"noise_seed": 21}},
        "2": {"class_type": "EmptyFlux2LatentImage", "inputs": {"batch_size": 4}},
        "3": {"class_type": "SaveImage", "inputs": {"filename_prefix": "monsters/concept"}},
        "4": {"class_type": "PrimitiveStringMultiline", "inputs": {"value": "a"}, "_meta": {"title": "몬스터 설명 (여기를 바꾼다)"}},
        "5": {"class_type": "PrimitiveStringMultiline", "inputs": {"value": "style"}, "_meta": {"title": "공통 화풍"}}}


EDIT = {**{k: FLOW[k] for k in "123"},
        "4": {"class_type": "PrimitiveStringMultiline", "inputs": {"value": "a"}, "_meta": {"title": "고칠 내용 (여기를 바꾼다)"}},
        "6": {"class_type": "LoadImage", "inputs": {"image": "example.png"}}}
MODEL = {"6": {"class_type": "LoadImage", "inputs": {"image": "example.png"}},
         "7": {"class_type": "PrimitiveInt", "inputs": {"value": 42}, "_meta": {"title": "시드 (모양이 어색하면 바꾼다)"}},
         "8": {"class_type": "SaveImage", "inputs": {"filename_prefix": "m/c"}, "_meta": {"title": "여덟 방향 색"}},
         "9": {"class_type": "SaveImage", "inputs": {"filename_prefix": "m/m"}, "_meta": {"title": "여덟 방향 금속"}},
         "10": {"class_type": "SaveGLB", "inputs": {"filename_prefix": "m/g"}}}


class Fake(PC):
    """일을 적어 두는 가짜 PC. `fails` 는 만들다 실패할 횟수, `why` 는 바쁜 까닭."""

    def __init__(self, name: str, quit: str, *, running: bool = False, **kw):
        super().__init__(name, "u@h", ["concept", "model"], "C:\\c", "T", 8188, quit, ["UnrealEditor"])
        self.why, self.fails, self.did, self.prompts, self.up = "", 0, [], [], running
        self.shelf: dict[str, list[str]] = {}
        self.bad: set[str] = set()
        self.__dict__.update(kw)

    connected = property(lambda self: self.up)

    def _note(self, what: str) -> None:
        self.did.append(what)
        if what in self.bad:
            raise PCError(f"{what} 가 안 된다")

    def busy(self) -> str:
        return self.why(self) if callable(self.why) else self.why

    def open(self) -> None:
        self._note("open")
        if not self.up:
            self.up = self.started = True

    def make(self, prompt: dict) -> dict[str, list[bytes]]:
        self.prompts.append(prompt)
        time.sleep(0.03)
        if self.fails:
            self.fails -= 1
            raise PCError("메모리 부족")
        if "10" in prompt:
            return {"8": [PNG] * 8, "9": [PNG] * 8, "10": [b"glTF model"]}
        return {"3": [PNG]}

    def put(self, folder: str, name: str, data: bytes) -> None:
        self._note("put")
        self.sent = getattr(self, "sent", []) + [f"{folder}/{name}"]
        self.shelf.setdefault(folder, []).insert(0, name)

    def listed(self, folder: str) -> list[str]:
        return self.shelf.get(folder, [])

    def drop(self, folder: str) -> int:
        self._note("drop")
        self.did.append(folder)
        return len(self.shelf.pop(folder, []))

    def stop(self) -> bool:
        self._note("stop")
        return True

    def rest(self) -> None:
        self._note("rest")

    def disconnect(self) -> None:
        self.up = False


class ComfyTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.flows = {"concept": self.root / "concept.json", "edit": self.root / "edit.json", "model": self.root / "model.json"}
        for path, flow in zip(self.flows.values(), (FLOW, EDIT, MODEL)):
            path.write_text(json.dumps(flow), encoding="utf-8")
        self.a, self.b = Fake("win33", "asked"), Fake("win2", "done")
        self.cfg = R.Config(self.root / "keep", "win33", "ax", 2, self.flows, [self.a, self.b])

    def make(self, count: int = 4, name: str = "wolf") -> dict:
        return R.make(self.cfg, name, "붉은 늑대", count)

    def kept(self) -> list[str]:
        return sorted(p.name for p in (self.cfg.keep / "wolf").glob("*.png"))

    def test_two_pcs_share_and_collect(self):
        made = self.make()
        self.assertEqual((made["problems"], made["shown"], list(made["images"])), ([], True, ["1", "2", "3", "4"]))
        self.assertEqual({i["pc"] for i in made["images"].values()}, {"win33", "win2"})
        prompts = self.a.prompts + self.b.prompts
        self.assertEqual(len({p["1"]["inputs"]["noise_seed"] for p in prompts}), 4)
        self.assertEqual({(p["2"]["inputs"]["batch_size"], p["4"]["inputs"]["value"], p["5"]["inputs"]["value"])
                          for p in prompts}, {(1, "붉은 늑대", "style")})
        self.assertEqual(self.a.shelf, {"ax/wolf": [f"wolf_{n}.png" for n in range(1, 5)]})
        self.assertEqual(json.loads((self.cfg.keep / "wolf/request.json").read_text(encoding="utf-8")), made)
        self.assertEqual(self.b.did[-3:], ["drop", "ax/_work/wolf", "stop"])
        self.assertIn("rest", self.a.did)
        self.assertNotIn("stop", self.a.did)

    def test_one_failure_moves_to_the_other_pc(self):
        self.b.fails = 1
        made = self.make()
        self.assertEqual((made["problems"], self.kept()), ([], [f"wolf_{n}.png" for n in range(1, 5)]))

    def test_second_failure_stops_and_keeps_what_was_made(self):
        seen, lock = {}, threading.Lock()

        def broken(pc):
            def make(prompt):
                time.sleep(0.02)
                seed = prompt["1"]["inputs"]["noise_seed"]
                with lock:
                    if len(seen) >= 2 and seed not in list(seen)[:2]:
                        raise PCError("메모리 부족")
                    seen[seed] = pc.name
                return {"3": [PNG]}
            return make

        self.a.make, self.b.make = broken(self.a), broken(self.b)
        made = self.make()
        self.assertIn("두 PC 가 모두", made["problems"][0])
        self.assertEqual((len(self.kept()), made["shown"], self.a.shelf), (2, False, {}))
        self.assertIn("stop", self.a.did)           # 보여 줄 것이 없으면 이번에 켠 것을 끈다

    def test_no_other_pc_to_retry(self):
        self.a.why, self.b.fails = "UnrealEditor 사용 중", 1
        made = self.make()
        self.assertIn("다시 맡길 PC 가 없다", made["problems"][0])
        self.assertFalse((self.cfg.keep / "wolf").exists())

    def test_busy_screen_pc_only_receives(self):
        self.a.why = "UnrealEditor 사용 중"
        made = self.make(2)
        self.assertEqual(({i["pc"] for i in made["images"].values()}, made["shown"]), ({"win2"}, True))
        self.assertEqual((self.a.prompts, self.a.shelf), ([], {"ax/wolf": ["wolf_1.png", "wolf_2.png"]}))
        self.assertNotIn("drop", self.a.did)

    def test_pc_that_gets_busy_leaves(self):
        self.a.why = lambda pc: "blender 사용 중" if pc.prompts else ""
        made = self.make()
        self.assertEqual((made["problems"], len(self.a.prompts), len(self.b.prompts)), ([], 1, 3))

    def test_pc_that_does_not_open_leaves(self):
        self.b.bad = {"open"}
        made = self.make()
        self.assertEqual((made["problems"], len(self.a.prompts)), ([], 4))

    def test_not_shown_keeps_images(self):
        self.a.why, self.a.bad = "UnrealEditor 사용 중", {"open"}
        made = self.make(2)
        self.assertIn("넣지 못했다", made["problems"][0])
        self.assertEqual((made["shown"], self.kept()), (False, ["wolf_1.png", "wolf_2.png"]))

    def test_users_own_comfyui_is_shared_not_stopped(self):
        self.a.up = True
        self.assertEqual(self.make()["problems"], [])
        self.assertTrue(self.a.prompts)
        self.assertNotIn("stop", self.a.did)

    def test_stop_runs_even_if_cleaning_fails(self):
        self.b.bad = {"drop"}
        made = self.make()
        self.assertIn("정리하지 못했다", made["problems"][0])
        self.assertIn("stop", self.b.did)

    def test_refusals_touch_nothing(self):
        self.make(1)
        self.a.did.clear()
        for name, text, count in (("wolf", "x", 1), ("../x", "x", 1), ("_work", "x", 1), ("ok_name", " ", 1), ("ok_name", "x", 0)):
            with self.assertRaises(R.Refused):
                R.make(self.cfg, name, text, count)
        with R.alone(self.cfg.keep), self.assertRaises(R.Refused):
            self.make(1, "bear")
        with R.alone(self.cfg.keep), self.assertRaises(R.Refused):
            R.close(self.cfg)
        self.assertEqual(self.a.did, [])

    def test_changed_workflow_or_no_pc_is_refused(self):
        self.a.why = self.b.why = "blender 사용 중"
        with self.assertRaises(R.Refused):
            self.make(1)
        self.assertFalse((self.cfg.keep / "wolf").exists())
        self.flows["concept"].write_text(json.dumps({k: v for k, v in FLOW.items() if k != "1"}), encoding="utf-8")
        with self.assertRaisesRegex(R.Refused, "RandomNoise"):
            self.make(1)

    def test_close_and_remove(self):
        self.make(2)
        self.assertEqual(R.close(self.cfg), ["win33"])
        self.a.started = self.a.up = False
        self.assertEqual(R.remove(self.cfg, "wolf"), 2)
        self.assertEqual((self.a.shelf, self.a.did[-3:], len(self.kept())), ({}, ["drop", "ax/wolf", "stop"], 2))


    # ── #1531 ──

    def test_few_images_stay_on_one_pc(self):
        self.cfg.share_from = 11
        self.make(10)
        self.assertEqual((len(self.a.prompts), self.b.prompts), (10, []))
        self.make(11, "bear")
        self.assertTrue(self.b.prompts)
        self.assertEqual(len(self.a.prompts) + len(self.b.prompts), 21)

    def test_other_pc_takes_over_the_rest_once(self):
        self.cfg.share_from = 11
        self.a.make = lambda prompt: (_ for _ in ()).throw(PCError("메모리 부족"))
        made = self.make(3)
        self.assertEqual((made["problems"], {i["pc"] for i in made["images"].values()}), ([], {"win2"}))
        self.b.fails = 9
        made = self.make(3, "bear")
        self.assertEqual((len(made["problems"]), len(self.b.prompts)), (1, 4))

    def test_edit_adds_the_next_number(self):
        self.make(2)
        n, made = R.edit(self.cfg, "wolf", 1, " 갑옷을 금색으로 ")
        self.assertEqual((n, made["problems"], made["shown"]), (3, [], True))
        self.assertEqual({k: made["images"]["3"][k] for k in ("from", "edit")}, {"from": 1, "edit": "갑옷을 금색으로"})
        self.assertEqual(self.kept(), ["wolf_1.png", "wolf_2.png", "wolf_3.png"])
        self.assertEqual(self.a.shelf["ax/wolf"], ["wolf_3.png", "wolf_1.png", "wolf_2.png"])
        prompt = self.a.prompts[-1]
        self.assertEqual((prompt["4"]["inputs"]["value"], prompt["2"]["inputs"]["batch_size"]), ("갑옷을 금색으로", 1))
        laid = prompt["6"]["inputs"]["image"]
        self.assertEqual(laid, "ax/_work/wolf/wolf_from_wolf_1.png [output]")
        self.assertIn(laid.removesuffix(" [output]"), self.a.sent)

    def test_last_pick_becomes_the_model(self):
        self.make(2)
        self.a.did.clear()
        R.pick(self.cfg, "wolf", 1, "자세가 좋다")
        made = R.pick(self.cfg, "wolf", 2, "갑옷이 낫다")
        self.assertEqual([(p["image"], p["why"]) for p in made["picks"]], [(1, "자세가 좋다"), (2, "갑옷이 낫다")])
        self.assertEqual(self.a.did, [])            # 적기만 하고 PC 는 켜지 않는다
        k, first = R.model(self.cfg, "wolf")
        again, made = R.model(self.cfg, "wolf")
        self.assertEqual((k, again, made["problems"], made["models"]["2"]["image"]), (1, 2, [], 2))
        self.assertNotEqual(made["models"]["1"]["seed"], made["models"]["2"]["seed"])
        self.assertEqual(made["models"]["1"], first["models"]["1"])
        self.assertEqual(self.a.shelf["ax/wolf"][:4],
                         ["wolf_model2.png", "wolf_model2.glb", "wolf_model1.png", "wolf_model1.glb"])
        box = self.cfg.keep / "wolf"
        with Image.open(box / "wolf_model1.png") as sheet:
            self.assertEqual(sheet.size, (32, 16))
        self.assertEqual(len(list((box / "model1").glob("*.png"))), 16)

    def test_refused_without_touching_pcs(self):
        self.make(1)
        self.a.did.clear()
        self.b.did.clear()
        for do in (lambda: R.model(self.cfg, "wolf"), lambda: R.pick(self.cfg, "wolf", 9, "x"),
                   lambda: R.pick(self.cfg, "wolf", 1, " "), lambda: R.edit(self.cfg, "wolf", 9, "x"),
                   lambda: R.edit(self.cfg, "wolf", 1, " "), lambda: R.model(self.cfg, "bear"),
                   lambda: R.edit(self.cfg, "../wolf", 1, "x")):
            with self.assertRaises(R.Refused):
                do()
        self.assertEqual((self.a.did, self.b.did), ([], []))

    def test_failed_step_keeps_what_was_there(self):
        self.make(2)
        R.pick(self.cfg, "wolf", 1, "좋다")
        self.a.fails = self.b.fails = 1
        _, made = R.model(self.cfg, "wolf")
        self.assertEqual((len(made["problems"]), made["models"], len(made["images"]), len(made["picks"])), (1, {}, 2, 1))
        self.a.fails = self.b.fails = 1
        _, made = R.edit(self.cfg, "wolf", 1, "x")
        self.assertEqual((len(made["images"]), self.kept()), (2, ["wolf_1.png", "wolf_2.png"]))
        self.assertEqual(self.a.shelf["ax/wolf"], ["wolf_1.png", "wolf_2.png"])
        self.a.bad = {"open"}
        k, made = R.model(self.cfg, "wolf")
        self.assertIn("넣지 못했다", made["problems"][0])
        self.assertTrue((self.cfg.keep / "wolf" / f"wolf_model{k}.glb").is_file())


class RealPCTest(unittest.TestCase):
    """실제 PC 코드가 상태를 보고 켜고 끄는 규칙. 원격 명령과 HTTP 만 가짜다."""

    def pc(self, **state) -> tuple[PC, list[str]]:
        pc, ran = PC("w", "u@h", [], "C:\\c", "AxComfyUI", 8188, "asked", ["UnrealEditor"]), []
        now = {"busy": [], "ours": 0, "port": 0, "user": 1, **state}
        pc.state = lambda: dict(now)

        def run(command: str) -> str:
            ran.append(command)
            if "/end" in command:
                now["ours"] = now["port"] = 0
            return ""

        pc.run, pc.connect = run, lambda: None
        pc.call = lambda path, *a, **k: b'{"queue_running": [], "queue_pending": [1]}' if path == "/queue" else b"{}"
        return pc, ran

    def test_stop_only_ours(self):
        pc, ran = self.pc(port=1)
        self.assertEqual((pc.stop(), ran), (False, []))
        pc, ran = self.pc(port=1, ours=1)
        self.assertEqual((pc.stop(), ran), (True, ["schtasks /end /tn AxComfyUI"]))

    def test_open_uses_running_one(self):
        pc, ran = self.pc(port=1)
        pc.open()
        self.assertEqual((ran, pc.started), ([], False))
        pc, ran = self.pc()
        pc.open()
        self.assertEqual((ran, pc.started), (["schtasks /run /tn AxComfyUI"], True))
        with self.assertRaises(PCError):
            self.pc(user=0)[0].open()

    def test_busy_reasons(self):
        self.assertEqual(self.pc()[0].busy(), "")
        self.assertIn("UnrealEditor", self.pc(busy=["UnrealEditor.exe"])[0].busy())
        self.assertIn("다른 작업", self.pc(port=1)[0].busy())
        self.assertIn("로그인", self.pc(user=0)[0].busy())

    def test_drop_only_that_folder(self):
        pc, ran = self.pc()
        gone = []

        def call(path, *a, method=None, **k):
            if method == "DELETE":
                gone.append(path)
                return b""
            return json.dumps({"assets": [{"id": "1", "display_name": "ax/wolf/wolf_1.png", "name": "wolf_1.png"},
                                          {"id": "2", "display_name": "monsters/wolf.png", "name": "wolf.png"},
                                          {"id": "3", "display_name": "ax/wolf2/wolf2_1.png", "name": "wolf2_1.png"}]}).encode()

        pc.call = call
        self.assertEqual((pc.drop("ax/wolf"), gone), (1, ["/api/assets/1"]))
        self.assertEqual(ran, [r"rmdir /s /q C:\c\output\ax\wolf", r"rmdir C:\c\output\ax", r"if exist C:\c\output\ax\wolf echo yes"])

    def test_shipped_config(self):
        cfg = R.load()
        self.assertEqual({p.name: p.quit for p in cfg.pcs}, {"win33": "asked", "win2": "done"})
        self.assertEqual((cfg.screen.name, cfg.share_from), ("win33", 11))
        for flow in cfg.flows.values():
            self.assertTrue(flow.is_file(), flow)


if __name__ == "__main__":
    unittest.main()
