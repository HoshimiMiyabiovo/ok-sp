"""四个内置角色（侦探（女）/劳伦/阿芙/考狄莱）的注册与输出轴离线测试。

FakeTask 只 mock 输入/读屏/时钟缓存，不连真实游戏窗口：
- characters.py 注册模板名/类/定位，load_chars 能按模板名实例化内置类；
- 四个输出轴：动作可用时有界执行、按角色顺序发键并切人；
- 故意失败：按键被吞（技能/大招仍显示可用）→ 重试后回退普攻并仍能切人；
- 读屏动作全不可用时不发任何技能/大招/处决/化解键（保守口径）；
- 切换超时抛 NotInCombatException 且有界；战斗检测失效在 do_perform 入口中止。
"""

from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
for _path in (str(ROOT), str(HERE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from test_combat import FakeCombatTask  # noqa: E402

from tasks.combat import char_registry, custom_team  # noqa: E402
from tasks.combat.base_task import (  # noqa: E402
    PLAYER_ENERGY_FULL_FEATURE,
    NotInCombatException,
)
from tasks.combat.character import CharType  # noqa: E402
from tasks.combat.chars.afu import Afu  # noqa: E402
from tasks.combat.chars.cordelia import Cordelia  # noqa: E402
from tasks.combat.chars.detective import Detective  # noqa: E402
from tasks.combat.chars.lorin import Lorin  # noqa: E402

BUILTIN_CLASSES = (Detective, Lorin, Afu, Cordelia)
BUILTIN_TEMPLATES = ("char_detective", "char_lorin", "char_afu", "char_cordelia")
BUILTIN_TYPES = (CharType.MAIN_DPS, CharType.SUB_DPS, CharType.SUB_DPS, CharType.SUB_DPS)
ALL_ACTIONS = ("skill", "ultimate", "execute", "extra", "parry")
TIMING_ATTRS = (
    "ULTIMATE_TIMEOUT", "SKILL_TIMEOUT", "CHARGED_SKILL_DURATION",
    "HEAVY_ATTACK_DURATION", "ATTACK_BURST", "ATTACK_INTERVAL", "NORMAL_ATTACK_INTERVAL",
)
CLASS_TEMPLATES = dict(zip(BUILTIN_CLASSES, BUILTIN_TEMPLATES))
CLASS_TYPES = dict(zip(BUILTIN_CLASSES, BUILTIN_TYPES))


def _reset_registry():
    char_registry.clear_characters()
    custom_team.clear_team_char_cache()
    # 让 load_builtin_characters 重新从 tasks.combat.characters 注册（测试隔离用）
    char_registry._builtin_loaded = False


class BuiltinCharacterRegistryTest(unittest.TestCase):
    def setUp(self):
        _reset_registry()

    def tearDown(self):
        _reset_registry()

    def test_builtin_characters_registered_with_templates(self):
        char_registry.load_builtin_characters()
        names = char_registry.character_names()
        for template, cls, char_type in zip(BUILTIN_TEMPLATES, BUILTIN_CLASSES, BUILTIN_TYPES):
            with self.subTest(template=template):
                self.assertIn(template, names)
                info = char_registry.get_character_info(template)
                self.assertIsNotNone(info)
                self.assertIs(info.cls, cls)
                self.assertEqual(info.canonical_name, template)
                self.assertEqual(info.template_names, (template,))
                self.assertEqual(info.char_type, char_type)
        self.assertEqual(len(char_registry.registered_character_infos()), 4)

    def test_load_chars_instantiates_builtin_classes_from_templates(self):
        char_registry.load_builtin_characters()
        task = FakeCombatTask(team_index=0)
        task.templates = {f"box{i}": name for i, name in enumerate(BUILTIN_TEMPLATES)}
        self.assertTrue(task.load_chars())
        self.assertEqual([type(char) for char in task.chars], list(BUILTIN_CLASSES))
        self.assertEqual([char.char_name for char in task.chars], list(BUILTIN_TEMPLATES))
        self.assertEqual([char.char_type for char in task.chars], list(BUILTIN_TYPES))
        self.assertEqual([char.index for char in task.chars], [0, 1, 2, 3])
        self.assertTrue(task.chars[0].is_current_char)
        self.assertFalse(any(char.is_current_char for char in task.chars[1:]))


class BuiltinRotationTest(unittest.TestCase):
    def setUp(self):
        _reset_registry()

    def tearDown(self):
        _reset_registry()

    def _make_task(self, char_cls=Detective, current_index=0):
        classes = list(BUILTIN_CLASSES)
        if char_cls is not None:
            classes.remove(char_cls)
            classes.insert(current_index, char_cls)
        task = FakeCombatTask(team_index=current_index)
        task.chars = [
            cls(task, index, char_name=CLASS_TEMPLATES[cls], char_type=CLASS_TYPES[cls])
            for index, cls in enumerate(classes)
        ]
        for char in task.chars:
            char.is_current_char = char.index == current_index
        return task

    @staticmethod
    def _shorten_rotation(char):
        for attr in TIMING_ATTRS:
            if hasattr(char, attr):
                setattr(char, attr, 0.02)

    def test_time_left_and_try_execute_are_gated(self):
        task = self._make_task(Detective)
        char = task.chars[0]
        char.perform_window = 1.0
        self.assertAlmostEqual(char.time_left(time.time()), 1.0, delta=0.1)
        task.action_state = {"execute": False}
        self.assertFalse(char.try_execute())
        self.assertEqual(task.pressed_actions, [])
        task.action_state = {"execute": True}
        self.assertTrue(char.try_execute())
        self.assertEqual(task.pressed_actions, ["execute"])

    def test_each_rotation_presses_actions_within_budget_and_switches(self):
        expected_actions = {
            "Detective": {"skill", "ultimate", "execute"},
            "Lorin": {"skill", "ultimate", "execute"},
            "Afu": {"skill", "ultimate", "execute"},
            "Cordelia": {"ultimate", "execute", "parry"},
        }
        for cls in BUILTIN_CLASSES:
            with self.subTest(char=cls.__name__):
                task = self._make_task(cls, current_index=0)
                task.action_state = {action: True for action in ALL_ACTIONS}
                char = task.chars[0]
                self._shorten_rotation(char)
                char.perform_window = 0.8
                started = time.time()
                char.perform()
                elapsed = time.time() - started
                self.assertLess(elapsed, 2.0, f"{cls.__name__} 输出轴应有界")
                self.assertTrue(
                    expected_actions[cls.__name__].issubset(set(task.pressed_actions)),
                    f"{cls.__name__} 实际动作={task.pressed_actions}",
                )
                self.assertTrue(
                    any(isinstance(event, tuple) and event[0] == "switch" for event in task.events),
                    f"{cls.__name__} 收尾应交棒",
                )
                self.assertFalse(char.is_current_char)
                new_current = task.get_current_char()
                self.assertIsNotNone(new_current)
                self.assertIsNot(new_current, char)
                self.assertTrue(new_current.is_current_char)
                self.assertEqual(task.team_index, new_current.index)
                if cls is Cordelia:
                    # 长按 E（hold_skill）走 send_key(down_time=...)，记录为按住时长
                    self.assertIn(("e", 0.02), task.key_holds)

    def test_detective_enhanced_hold_e_requires_full_energy(self):
        # 故意失败：技能按下被吞、读屏一直显示技能可用，确保能走到强化长按门控；
        # 这样「未满能量不发长按 E」只由能量条读屏决定，而不是被技能可用性挡住
        task = self._make_task(Detective, current_index=0)
        task.action_state = {action: True for action in ALL_ACTIONS}
        task.action_effects["skill"] = False
        char = task.chars[0]
        self._shorten_rotation(char)
        char.perform_window = 0.8
        char.perform()
        self.assertFalse(any(key == "e" and hold for key, hold in task.key_holds))

        # 能量条满（实机 HOLD 帧模板命中）：能量满 + 技能可用时发强化长按 E
        task_full = self._make_task(Detective, current_index=0)
        task_full.features_present = {PLAYER_ENERGY_FULL_FEATURE}
        task_full.action_state = {action: True for action in ALL_ACTIONS}
        task_full.action_effects["skill"] = False  # 同上：技能保持可用，只考察能量条门控
        char_full = task_full.chars[0]
        self._shorten_rotation(char_full)
        char_full.perform_window = 0.8
        char_full.perform()
        self.assertIn(("e", char_full.CHARGED_SKILL_DURATION), task_full.key_holds)

        # 能量条满但技能不可用/读屏未确认：仍不发长按 E
        task_blocked = self._make_task(Detective, current_index=0)
        task_blocked.features_present = {PLAYER_ENERGY_FULL_FEATURE}
        task_blocked.action_state = {}
        char_blocked = task_blocked.chars[0]
        self._shorten_rotation(char_blocked)
        char_blocked.perform_window = 0.5
        char_blocked.perform()
        self.assertEqual(task_blocked.key_holds, [])
        self.assertEqual(task_blocked.pressed_actions, [])

    def test_swallowed_actions_fall_back_to_attacks_and_still_switch(self):
        for cls in BUILTIN_CLASSES:
            with self.subTest(char=cls.__name__):
                task = self._make_task(cls, current_index=0)
                task.action_state = {"skill": True, "ultimate": True, "execute": False, "parry": False}
                task.action_effects["skill"] = False  # 故意失败：E 被吞，技能仍显示可用
                if cls is Cordelia:
                    task.action_effects["ultimate"] = False  # 故意失败：Q 被吞
                char = task.chars[0]
                self._shorten_rotation(char)
                char.SKILL_TIMEOUT = 0.05
                char.ULTIMATE_TIMEOUT = 0.05
                char.perform_window = 0.6
                started = time.time()
                with self.assertLogs(level="WARNING") as captured:
                    char.perform()
                elapsed = time.time() - started
                self.assertLess(elapsed, 2.0, f"{cls.__name__} 按键被吞后仍应有界")
                self.assertGreaterEqual(len(task.clicks), 1, f"{cls.__name__} 应回退普攻")
                self.assertTrue(
                    any("仍显示可用" in line for line in captured.output),
                    f"{cls.__name__} 应记录按键被吞告警",
                )
                self.assertTrue(
                    any(isinstance(event, tuple) and event[0] == "switch" for event in task.events),
                    f"{cls.__name__} 按键被吞后仍应能交棒",
                )

    def test_unavailable_actions_do_not_send_action_keys(self):
        for cls in BUILTIN_CLASSES:
            with self.subTest(char=cls.__name__):
                task = self._make_task(cls, current_index=0)
                task.action_state = {}  # 读屏默认：技能/大招/处决/化解都不可用
                char = task.chars[0]
                self._shorten_rotation(char)
                char.perform_window = 0.5
                started = time.time()
                char.perform()
                elapsed = time.time() - started
                self.assertLess(elapsed, 2.0)
                # 读屏默认全不可用：不发任何技能/大招/处决/化解键，只普攻+正常切人
                self.assertEqual(task.pressed_actions, [])
                self.assertEqual(task.keys, [])
                self.assertEqual(task.key_holds, [])
                self.assertTrue(
                    any(isinstance(event, tuple) and event[0] == "switch" for event in task.events),
                )
                self.assertTrue(
                    task.clicks or "mouse_down" in task.events,
                )

    def test_switch_timeout_after_rotation_raises_bounded(self):
        for cls in BUILTIN_CLASSES:
            with self.subTest(char=cls.__name__):
                task = self._make_task(cls, current_index=0)
                task.action_state = {}
                task.press_switch_effect = False
                task.switch_time_out = 0.12
                task.switch_char_time_out = 0.12
                char = task.chars[0]
                self._shorten_rotation(char)
                char.perform_window = 0.3
                started = time.time()
                with self.assertRaises(NotInCombatException):
                    char.perform()
                self.assertLess(time.time() - started, 2.0)
                self.assertTrue(task.has_log("warning", "切换角色超时"))

    def test_combat_detection_failure_stops_rotation(self):
        for cls in BUILTIN_CLASSES:
            with self.subTest(char=cls.__name__):
                task = self._make_task(cls, current_index=0)
                task.action_state = {action: True for action in ALL_ACTIONS}
                task.combat = False  # 战斗检测失效（离战/模板未命中）
                char = task.chars[0]
                self._shorten_rotation(char)
                char.perform_window = 1.0
                with self.assertRaises(NotInCombatException):
                    char.perform()
                self.assertEqual(task.pressed_actions, [])
                self.assertEqual(task.clicks, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
