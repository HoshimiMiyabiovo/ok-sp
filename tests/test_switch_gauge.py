"""反应釜「奇袭就绪」读屏（tasks/combat/switch_gauge.py）与灰姑娘队开局起手顺序测试。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
for _path in (str(ROOT), str(HERE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from test_combat import FakeCombatTask  # noqa: E402

from tasks.combat import char_registry  # noqa: E402
from tasks.combat.base_task import BaseCombatTask  # noqa: E402
from tasks.combat.character import CharType  # noqa: E402
from tasks.combat.chars.cinderella import Cinderella  # noqa: E402
from tasks.combat.chars.cordelia import Cordelia  # noqa: E402
from tasks.combat.chars.cynthia_ii import CynthiaII  # noqa: E402
from tasks.combat.chars.gratia import Gratia  # noqa: E402
from tasks.combat.switch_gauge import (  # noqa: E402
    inspect_switch_gauge,
    is_cauldron_ready,
    read_switch_gauge,
)

FIXTURE_DIR = ROOT / "ok_templates"

READY_FIXTURES = (
    "combat_hud_full_ammo.png",
    "combat_hud_energy_full.png",
    "combat_hud_energy_partial.png",
    "daily_training_combat.png",
    "combat_flash_red_combat_nj10455.jpg",
    "cynthia_dial_full.jpg",
    "cynthia_dial_inside.jpg",
    "cynthia_dial_outside.jpg",
    "combat_flash_fire_negative_bv1fk_1055.jpg",
)

NOT_READY_FIXTURES = (
    "combat_hud.png",
    "combat_execute_prompt.png",
    "combat_party_exhausted.png",
    "combat_flash_yellow_combat_n8_2534.jpg",
    "party_hud.png",
    "party_hud_cinderella.png",
    "party_hud_firtho.png",
    "main_world.png",
    "combat_out_of_combat.jpg",
    "combat_flash_fire_negative_n8_9087.jpg",
    "combat_red_vfx_negative.jpg",
    "title_screen.png",
    "launcher_home.png",
)


class SwitchGaugeDetectorTest(unittest.TestCase):
    def test_ready_fixtures_detected_as_full(self):
        for name in READY_FIXTURES:
            path = FIXTURE_DIR / name
            if not path.is_file():
                continue
            with self.subTest(fixture=name):
                frame = cv2.imread(str(path))
                self.assertIsNotNone(frame)
                state = inspect_switch_gauge(frame)
                self.assertIsNotNone(state)
                self.assertTrue(state.ready, f"{name} 应判为奇袭就绪: {state}")
                self.assertEqual(read_switch_gauge(frame), 1.0)
                self.assertTrue(is_cauldron_ready(frame))

    def test_not_ready_and_out_of_combat_fixtures_rejected(self):
        for name in NOT_READY_FIXTURES:
            path = FIXTURE_DIR / name
            if not path.is_file():
                continue
            with self.subTest(fixture=name):
                frame = cv2.imread(str(path))
                self.assertIsNotNone(frame)
                state = inspect_switch_gauge(frame)
                self.assertIsNotNone(state)
                self.assertFalse(state.ready, f"{name} 不应误判奇袭就绪: {state}")
                self.assertEqual(read_switch_gauge(frame), 0.0)
                self.assertFalse(is_cauldron_ready(frame))

    def test_720p_scaled_frame_preserves_classification(self):
        ready = cv2.resize(
            cv2.imread(str(FIXTURE_DIR / "combat_hud_full_ammo.png")),
            (1280, 720),
            interpolation=cv2.INTER_AREA,
        )
        not_ready = cv2.resize(
            cv2.imread(str(FIXTURE_DIR / "combat_hud.png")),
            (1280, 720),
            interpolation=cv2.INTER_AREA,
        )
        self.assertEqual(read_switch_gauge(ready), 1.0)
        self.assertEqual(read_switch_gauge(not_ready), 0.0)

    def test_invalid_cutscene_and_washed_flash_rejected(self):
        self.assertIsNone(inspect_switch_gauge(None))
        self.assertIsNone(inspect_switch_gauge(np.zeros((0, 0, 3), dtype=np.uint8)))
        self.assertEqual(read_switch_gauge(None), 0.0)

        # 全屏金火大招特写（无厚黑墨环、亮度过高、平滑无纹理）必须拒绝
        cutscene = np.full((1080, 1920, 3), (40, 190, 245), dtype=np.uint8)
        self.assertFalse(is_cauldron_ready(cutscene))

        # 奇袭触发瞬间的低饱和白黄闪（有墨环但饱和度被冲淡）必须拒绝
        flash = np.full((1080, 1920, 3), (120, 120, 120), dtype=np.uint8)
        cv2.circle(flash, (209, 895), 70, (10, 10, 10), 16)
        cv2.circle(flash, (209, 895), 38, (110, 185, 200), -1)
        self.assertFalse(is_cauldron_ready(flash))

    def test_base_combat_task_get_switch_gauge_integration(self):
        ready_frame = cv2.imread(str(FIXTURE_DIR / "combat_hud_full_ammo.png"))
        dark_frame = cv2.imread(str(FIXTURE_DIR / "combat_hud.png"))

        task = BaseCombatTask.__new__(BaseCombatTask)
        task._init_combat_state()
        task.config = {"Switch Gauge Readout": True}
        task.frame_override = None
        task._current_frame = lambda: task.frame_override

        self.assertEqual(task.get_switch_gauge(), 0.0, "无帧时应保守返回 0.0")
        task.frame_override = dark_frame
        self.assertEqual(task.get_switch_gauge(), 0.0)
        task.frame_override = ready_frame
        self.assertEqual(task.get_switch_gauge(), 1.0)
        task.config["Switch Gauge Readout"] = False
        self.assertEqual(task.get_switch_gauge(), 0.0, "关闭读屏开关应返回 0.0")


class OpeningRotationOrderTest(unittest.TestCase):
    def setUp(self):
        char_registry.clear_characters()
        char_registry._builtin_loaded = False
        char_registry.load_builtin_characters()

    def tearDown(self):
        char_registry.clear_characters()
        char_registry._builtin_loaded = False

    @staticmethod
    def _shorten_char(char):
        for attr in (
            "ULTIMATE_TIMEOUT", "SKILL_TIMEOUT", "CHARGED_SKILL_DURATION",
            "HEAVY_ATTACK_DURATION", "ATTACK_BURST", "ATTACK_INTERVAL",
            "NORMAL_ATTACK_INTERVAL", "QUICKSWAP_HEAVY_HOLD", "QUICKSWAP_RELEASE_DELAY",
            "DIAL_POLL_INTERVAL", "DIAL_APPEAR_TIMEOUT", "DIAL_GONE_TIMEOUT",
        ):
            if hasattr(char, attr):
                setattr(char, attr, 0.01)
        char.perform_window = 0.25

    def test_cinderella_team_opener_follows_gratia_cordelia_cynthia_cinderella_regardless_of_slots(self):
        # 故意把槽位倒置：灰姑娘(0)、馨西亚(1)、考狄莱(2)、库拉蒂(3)，并从灰姑娘起手
        task = FakeCombatTask(
            config={
                "Quickswap Mode": True,
                "React to Flash": False,
                "React to Flash Audio": False,
                "HUD Skill Readout": False,
            },
            team_index=0,
        )
        task.templates = {
            "box0": "char_cinderella",
            "box1": "char_cynthia_ii",
            "box2": "char_cordelia",
            "box3": "char_gratia",
        }
        task.action_state = {"skill": True, "ultimate": True, "execute": False, "parry": False}
        # 模拟反应釜奇袭就绪（1.0）：馨西亚二世切入时自动拿到 has_intro=True 走短轴
        task.gauge = 1.0
        visit_order: list[str] = []
        cynthia_saw_intro = {"val": None}
        orig_load = task.load_chars

        def load_and_wrap():
            ok = orig_load()
            for char in task.chars:
                if char is None:
                    continue
                self._shorten_char(char)
                orig_do = char.do_perform

                def make_wrapped(c, fn):
                    def wrapped():
                        visit_order.append(c.name)
                        if isinstance(c, CynthiaII):
                            cynthia_saw_intro["val"] = bool(c.has_intro)
                        result = fn()
                        if isinstance(c, Cinderella):
                            task.combat = False
                        return result
                    return wrapped

                char.do_perform = make_wrapped(char, orig_do)
            return ok

        task.load_chars = load_and_wrap
        self.assertTrue(task.run_combat_round(max_seconds=3.0))
        self.assertEqual(
            visit_order,
            ["Gratia", "Cordelia", "CynthiaII", "Cinderella"],
            f"开局应忽略槽位顺序严格按 库→考→馨→灰 铺拐: {visit_order}",
        )
        self.assertTrue(cynthia_saw_intro["val"], "反应釜满格时馨西亚二世应拿到 has_intro=True 走免轮盘短轴")

    def test_quickswap_off_does_not_force_opening_order(self):
        task = FakeCombatTask(
            config={
                "Quickswap Mode": False,
                "React to Flash": False,
                "React to Flash Audio": False,
            },
            team_index=0,
        )
        task.chars = [
            Cinderella(task, 0, char_name="char_cinderella", char_type=CharType.MAIN_DPS),
            CynthiaII(task, 1, char_name="char_cynthia_ii", char_type=CharType.SUB_DPS),
            Cordelia(task, 2, char_name="char_cordelia", char_type=CharType.SUB_DPS),
            Gratia(task, 3, char_name="char_gratia", char_type=CharType.HEALER),
        ]
        for char in task.chars:
            char.is_current_char = char.index == 0
        self.assertIsNone(task._opening_rotation_sequence())
        self.assertFalse(task._maybe_start_opening_rotation())


if __name__ == "__main__":
    unittest.main(verbosity=2)
