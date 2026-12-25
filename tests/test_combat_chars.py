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
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
for _path in (str(ROOT), str(HERE)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from test_combat import FakeBlindCombatTask, FakeCombatTask  # noqa: E402

from tasks.combat import char_registry, custom_team  # noqa: E402
from tasks.combat.base_task import (  # noqa: E402
    PLAYER_ENERGY_FULL_FEATURE,
    NotInCombatException,
)
from tasks.combat.character import CharType  # noqa: E402
from tasks.combat.chars.afu import Afu  # noqa: E402
from tasks.combat.chars.cordelia import Cordelia  # noqa: E402
from tasks.combat.chars.cynthia_ii import CynthiaII  # noqa: E402
from tasks.combat.chars.detective import Detective  # noqa: E402
from tasks.combat.chars.firtho import Firtho  # noqa: E402
from tasks.combat.chars.lorin import Lorin  # noqa: E402

BUILTIN_CLASSES = (Detective, Lorin, Afu, Cordelia, CynthiaII, Firtho)
BUILTIN_TEMPLATES = (
    "char_detective", "char_lorin", "char_afu", "char_cordelia", "char_cynthia_ii", "char_firtho",
)
BUILTIN_TYPES = (
    CharType.MAIN_DPS, CharType.SUB_DPS, CharType.SUB_DPS, CharType.SUB_DPS,
    CharType.SUB_DPS, CharType.HEALER,
)
ALL_ACTIONS = ("skill", "ultimate", "execute", "extra", "parry")
TIMING_ATTRS = (
    "ULTIMATE_TIMEOUT", "SKILL_TIMEOUT", "CHARGED_SKILL_DURATION",
    "HEAVY_ATTACK_DURATION", "SKILL_CHAIN_INTERVAL", "SKILL_COOLDOWN_WAIT_CAP",
    "ATTACK_BURST", "ATTACK_INTERVAL", "NORMAL_ATTACK_INTERVAL",
    "LEAP_INTERVAL",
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
        self.assertEqual(len(char_registry.registered_character_infos()), len(BUILTIN_CLASSES))

    def test_available_character_names_filters_missing_templates(self):
        char_registry.load_builtin_characters()
        task = SimpleNamespace(feature_exists=lambda name: name in ("char_detective", "char_firtho"))
        self.assertEqual(
            char_registry.available_character_names(task),
            ["char_detective", "char_firtho"],
            "未导出模板的注册角色应先被过滤，避免 FeatureSet 抛 ValueError",
        )
        self.assertEqual(
            char_registry.available_character_names(SimpleNamespace()),
            char_registry.character_names(),
            "没有 feature_exists 的离线桩保持原候选列表",
        )

    def test_load_chars_instantiates_builtin_classes_from_templates(self):
        char_registry.load_builtin_characters()
        task = FakeCombatTask(team_index=0)
        team_templates = BUILTIN_TEMPLATES[:4]
        task.templates = {f"box{i}": name for i, name in enumerate(team_templates)}
        self.assertTrue(task.load_chars())
        self.assertEqual([type(char) for char in task.chars], list(BUILTIN_CLASSES[:4]))
        self.assertEqual([char.char_name for char in task.chars], list(team_templates))
        self.assertEqual([char.char_type for char in task.chars], list(BUILTIN_TYPES[:4]))
        self.assertEqual([char.index for char in task.chars], [0, 1, 2, 3])
        self.assertTrue(task.chars[0].is_current_char)
        self.assertFalse(any(char.is_current_char for char in task.chars[1:]))


class BuiltinRotationTest(unittest.TestCase):
    def setUp(self):
        _reset_registry()

    def tearDown(self):
        _reset_registry()

    def _make_task(self, char_cls=Detective, current_index=0):
        classes = list(BUILTIN_CLASSES[:4])
        if char_cls is not None:
            if char_cls in classes:
                classes.remove(char_cls)
            else:
                classes.pop()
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
            "CynthiaII": {"skill", "ultimate", "execute"},
            "Firtho": {"ultimate", "execute"},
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
                if cls in (Cordelia, Firtho):
                    # 长按 E（hold_skill）走 send_key_down → combat_sleep 轮询闪光 → send_key_up
                    self.assertIn("e", task.key_downs)
                    self.assertIn("e", task.key_ups)

    def test_detective_enhanced_hold_e_requires_full_energy(self):
        # 故意失败：技能按下被吞、读屏一直显示技能可用；能量未满时仍不得发强化长按 E
        task = self._make_task(Detective, current_index=0)
        task.action_state = {action: True for action in ALL_ACTIONS}
        task.action_effects["skill"] = False
        char = task.chars[0]
        self._shorten_rotation(char)
        char.perform_window = 0.8
        char.perform()
        # 能量未满：不会走 hold_skill（send_key_down/up 只由长按路径产生）
        self.assertNotIn("e", task.key_downs)
        self.assertNotIn("e", task.key_ups)

        # 能量条满（实机 HOLD 帧模板命中）：能量满 + 技能可用时发强化长按 E
        task_full = self._make_task(Detective, current_index=0)
        task_full.features_present = {PLAYER_ENERGY_FULL_FEATURE}
        task_full.action_state = {action: True for action in ALL_ACTIONS}
        task_full.action_effects["skill"] = False  # 同上：技能保持可用，只考察能量条门控
        char_full = task_full.chars[0]
        self._shorten_rotation(char_full)
        char_full.perform_window = 0.8
        char_full.perform()
        self.assertIn("e", task_full.key_downs)
        self.assertIn("e", task_full.key_ups)
        self.assertTrue(task_full.key_hold_log)
        self.assertGreaterEqual(task_full.key_hold_log[-1][1], char_full.CHARGED_SKILL_DURATION * 0.8)

        # 2026-12-19 使用者口径：长 E 不受子弹数量限制、E 无 CD；能量条满即可发长按 E，
        # 不再要求 action_available('skill')（盲发冷却只是防连按间隔，不是技能 CD）
        task_energy_only = self._make_task(Detective, current_index=0)
        task_energy_only.features_present = {PLAYER_ENERGY_FULL_FEATURE}
        task_energy_only.action_state = {}
        char_energy_only = task_energy_only.chars[0]
        self._shorten_rotation(char_energy_only)
        char_energy_only.perform_window = 0.5
        char_energy_only.perform()
        self.assertIn("e", task_energy_only.key_downs)
        self.assertIn("e", task_energy_only.key_ups)
        self.assertEqual(task_energy_only.pressed_actions, [])

    def test_detective_enhanced_hold_e_gated_only_by_full_energy(self):
        # 2026-12-19 使用者口径：E 本身没有 CD（短按 E 只受子弹数量限制），强化长按 E
        # 不受子弹数量限制、能量条满就能放。回归：开场不满、短 E 链后满能量时，即使
        # Assumed Action Cooldown 的盲发防连按间隔（5s）远未结束也要立刻长按 E。
        task = FakeBlindCombatTask(
            config={
                "React to Flash": False,
                "React to Flash Audio": False,
                "Assumed Action Cooldown": 5.0,
            },
            team_index=0,
        )
        energy_checks = {"count": 0}

        def energy_full():
            energy_checks["count"] += 1
            return energy_checks["count"] == 2

        task.is_player_energy_full = energy_full
        task.chars = [
            cls(task, index, char_name=CLASS_TEMPLATES[cls], char_type=CLASS_TYPES[cls])
            for index, cls in enumerate(BUILTIN_CLASSES)
        ]
        for char in task.chars:
            char.is_current_char = char.index == 0
        char = task.chars[0]
        self._shorten_rotation(char)
        char.perform_window = 0.8
        char.perform()
        self.assertIn("e", task.key_downs)
        self.assertIn("e", task.key_ups)
        self.assertTrue(task.key_hold_log)
        self.assertGreaterEqual(energy_checks["count"], 2)
        self.assertEqual(task.key_downs.count("e"), 1)

    def test_detective_fires_hold_e_when_energy_fills_after_heavy_attack(self):
        # 2026-12-21 实机 t=71s 回归：能量在重击后才满 100%（HOLD E 亮起），
        # 旧实现只在短 E 链后检查一次就切人，直接把满能量浪费给下一位队友。
        task = self._make_task(Detective, current_index=0)
        task.action_state = {action: True for action in ALL_ACTIONS}
        char = task.chars[0]
        self.assertEqual(char.perform_window, 10.0)
        self.assertEqual(char.HEAVY_ATTACK_DURATION, 0.9)
        self._shorten_rotation(char)
        char.perform_window = 0.8
        energy_state = {"seen_heavy": False, "fired": False}
        orig_heavy = char.heavy_attack

        def track_heavy(*args, **kwargs):
            energy_state["seen_heavy"] = True
            return orig_heavy(*args, **kwargs)

        char.heavy_attack = track_heavy
        task.is_player_energy_full = lambda: energy_state["seen_heavy"] and not energy_state["fired"]
        orig_hold = char.hold_skill

        def track_hold(*args, **kwargs):
            energy_state["fired"] = True
            return orig_hold(*args, **kwargs)

        char.hold_skill = track_hold
        char.perform()
        self.assertTrue(energy_state["seen_heavy"], "侦探应执行重击")
        self.assertTrue(energy_state["fired"], "重击后能量满应立刻释放强化长按 E")
        self.assertIn("e", task.key_downs)
        self.assertIn("e", task.key_ups)

    def test_support_rotation_marks_buff_and_avoids_healer_bounce(self):
        # 2026-12-21 实机回归：无切人槽读数时，辅助/治疗完成技能轴后必须记 last_buff_time，
        # 避免 Firtho -> CynthiaII -> Firtho 鬼畜回切抢占侦探站场。
        task = self._make_task(Firtho, current_index=3)
        task.chars[0] = Detective(task, 0, char_name="char_detective", char_type=CharType.MAIN_DPS)
        task.chars[1] = Lorin(task, 1, char_name="char_lorin", char_type=CharType.SUB_DPS)
        task.chars[2] = CynthiaII(task, 2, char_name="char_cynthia_ii", char_type=CharType.SUB_DPS)
        for char in task.chars:
            char.is_current_char = char.index == 3
            self._shorten_rotation(char)
            char.perform_window = 0.8
        task.action_state = {"skill": True, "ultimate": True, "execute": False, "parry": False}
        firtho = task.chars[3]
        firtho.perform()
        self.assertGreater(firtho.last_buff_time, 0)
        self.assertTrue(firtho.has_buff())
        self.assertIn("char_firtho", task._char_buff_history)
        # 模拟 CynthiaII 也完成轮次并切回主 C：此时不能再因 unbuffed_healer 弹回法索
        cynthia = task.chars[2]
        task.action_state = {"skill": True, "ultimate": True, "execute": False, "parry": False}
        cynthia.is_current_char = True
        task.team_index = 2
        next_target = task._choose_switch_target(cynthia, has_intro=False)
        self.assertIsNot(next_target, firtho)

    def test_detective_short_e_gated_by_bullet_count_long_e_ignores_bullets(self):
        # 2026-12-19 使用者口径：短按 E 只受子弹数量限制（0 发时不空按），
        # 强化长按 E 不受子弹数量限制，能量条满即可发。
        task = self._make_task(Detective, current_index=0)
        task.action_state = {action: True for action in ALL_ACTIONS}
        task.action_effects["skill"] = False
        task.get_player_ammo_count = lambda: 0
        char = task.chars[0]
        self._shorten_rotation(char)
        char.perform_window = 0.8
        char.perform()
        self.assertNotIn("skill", task.pressed_actions)
        self.assertTrue(task.clicks, "没子弹时应该普攻补弹")

        task_full = self._make_task(Detective, current_index=0)
        task_full.features_present = {PLAYER_ENERGY_FULL_FEATURE}
        task_full.action_state = {}
        task_full.get_player_ammo_count = lambda: 0
        char_full = task_full.chars[0]
        self._shorten_rotation(char_full)
        char_full.perform_window = 0.5
        char_full.perform()
        self.assertIn("e", task_full.key_downs, "0 发子弹也不妨碍满能量长按 E")
        self.assertIn("e", task_full.key_ups)

    def test_swallowed_actions_fall_back_to_attacks_and_still_switch(self):
        for cls in BUILTIN_CLASSES:
            with self.subTest(char=cls.__name__):
                task = self._make_task(cls, current_index=0)
                task.action_state = {"skill": True, "ultimate": True, "execute": False, "parry": False}
                task.action_effects["skill"] = False  # 故意失败：E 被吞，技能仍显示可用
                if cls in (Cordelia, Firtho):
                    # 故意失败：Q 被吞。Firtho 的核心长按 E（hold_skill）不做完成确认，
                    # 由 Q 先走 _press_action 验证「被吞仍回退普攻并交棒」的告警契约。
                    task.action_effects["ultimate"] = False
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
                self.assertEqual(task.key_downs, [])
                self.assertTrue(
                    any(isinstance(event, tuple) and event[0] == "switch" for event in task.events),
                )
                self.assertTrue(
                    task.clicks or "mouse_down" in task.events,
                )

    def test_switch_timeout_after_rotation_backs_off_bounded(self):
        # 2026-12-18 修复：切人超时不再抛 NotInCombatException 结束整轮自动战斗，
        # 而是冷却退避、保持当前角色输出；输出轴仍要有界返回。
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
                char.perform()
                self.assertLess(time.time() - started, 2.0)
                self.assertTrue(task.has_log("warning", "切换角色超时"))
                self.assertTrue(char.is_current_char)
                self.assertGreater(task._next_switch_allowed_at, 0)
                self.assertTrue(task.clicks or "mouse_down" in task.events)

    def test_detective_fires_hold_e_before_ultimate_when_already_full(self):
        # 2026-12-23 回归：进场时能量条已满，应先打强化长按 E 再开 Q 取消后摇，
        # 避免先按 Q 进 ~1.8s 动画直接把紧随其后的长按 E 吞掉。
        task = self._make_task(Detective, current_index=0)
        task.action_state = {"skill": True, "ultimate": True, "execute": False, "parry": False}
        order: list[str] = []
        energy_ready = {"value": True}
        task.is_player_energy_full = lambda: energy_ready["value"]
        char = task.chars[0]
        self._shorten_rotation(char)
        char.perform_window = 0.5
        orig_hold = char.hold_skill
        orig_ult = char.click_ultimate

        def track_hold(*args, **kwargs):
            order.append("hold_e")
            energy_ready["value"] = False
            return orig_hold(*args, **kwargs)

        def track_ult(*args, **kwargs):
            order.append("q")
            return orig_ult(*args, **kwargs)

        char.hold_skill = track_hold
        char.click_ultimate = track_ult
        char.perform()
        self.assertGreaterEqual(len(order), 2)
        self.assertEqual(order[:2], ["hold_e", "q"])

    def test_detective_short_e_chain_waits_cooldown_without_normal_attack_interrupt(self):
        # 2026-12-23 实机录像回归：E1→E2→E3 段间只能等盲发冷却，不能插普攻打断三段连招；
        # 并在连招中途能量刚满时立刻释放强化长按 E，而不是拖到第二个大招。
        task = FakeBlindCombatTask(
            config={
                "React to Flash": False,
                "React to Flash Audio": False,
                "Assumed Action Cooldown": 0.06,
            },
            team_index=0,
        )
        task.chars = [
            cls(task, index, char_name=CLASS_TEMPLATES[cls], char_type=CLASS_TYPES[cls])
            for index, cls in enumerate(BUILTIN_CLASSES[:4])
        ]
        for char in task.chars:
            char.is_current_char = char.index == 0
        det = task.chars[0]
        det.SKILL_CHAIN_INTERVAL = 0.02
        det.SKILL_COOLDOWN_WAIT_CAP = 0.15
        det.ULTIMATE_TIMEOUT = 0.02
        det.SKILL_TIMEOUT = 0.02
        det.HEAVY_ATTACK_DURATION = 0.02
        det.CHARGED_SKILL_DURATION = 0.02
        det.ATTACK_BURST = 0.02
        det.ATTACK_INTERVAL = 0.01
        det.perform_window = 0.6
        # 记录从第 1 段 E 到第 3 段 E 期间的所有事件：中间不得穿插普攻 click
        seq: list[str] = []
        skill_hits = {"n": 0}
        energy_full = {"val": False}
        orig_send = task.send_action_key
        orig_click = task.click
        orig_hold = det.hold_skill

        def track_send(action, char=None):
            res = orig_send(action, char)
            if action == "skill" and res:
                skill_hits["n"] += 1
                seq.append(f"E{skill_hits['n']}")
                if skill_hits["n"] == 3:
                    energy_full["val"] = True
            return res

        def track_click(*args, **kwargs):
            seq.append("LMB")
            return orig_click(*args, **kwargs)

        def track_hold(*args, **kwargs):
            seq.append("HOLD_E")
            energy_full["val"] = False
            return orig_hold(*args, **kwargs)

        task.send_action_key = track_send
        task.click = track_click
        det.hold_skill = track_hold
        task.is_player_energy_full = lambda: energy_full["val"]
        det.perform()
        # 必须干净打出 E1 → E2 → E3 → HOLD_E，且 E1..E3 之间零普攻打断
        self.assertIn("E1", seq)
        self.assertIn("E2", seq)
        self.assertIn("E3", seq)
        self.assertIn("HOLD_E", seq)
        i1, i2, i3 = seq.index("E1"), seq.index("E2"), seq.index("E3")
        self.assertLess(i1, i2)
        self.assertLess(i2, i3)
        self.assertNotIn("LMB", seq[i1:i3], f"E1~E3 之间不应穿插普攻打断连招: {seq}")
        self.assertEqual(seq[i3 + 1], "HOLD_E", f"第 3 段 E 满能量后应立刻强化长按 E: {seq}")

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
