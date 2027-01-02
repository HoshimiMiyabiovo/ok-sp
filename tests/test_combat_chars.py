"""内置角色（侦探/劳伦/阿芙/考狄莱/馨西亚二世/法索/灰姑娘/库拉蒂）的注册与输出轴离线测试。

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

import cv2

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
from tasks.combat.chars.cinderella import Cinderella  # noqa: E402
from tasks.combat.chars.cordelia import Cordelia  # noqa: E402
from tasks.combat.chars.cynthia_ii import CynthiaII  # noqa: E402
from tasks.combat.chars.detective import Detective  # noqa: E402
from tasks.combat.chars.firtho import Firtho  # noqa: E402
from tasks.combat.chars.gratia import Gratia  # noqa: E402
from tasks.combat.chars.lorin import Lorin  # noqa: E402

BUILTIN_CLASSES = (Detective, Lorin, Afu, Cordelia, CynthiaII, Firtho, Cinderella, Gratia)
BUILTIN_TEMPLATES = (
    "char_detective", "char_lorin", "char_afu", "char_cordelia",
    "char_cynthia_ii", "char_firtho", "char_cinderella", "char_gratia",
)
BUILTIN_TYPES = (
    CharType.MAIN_DPS, CharType.SUB_DPS, CharType.SUB_DPS, CharType.SUB_DPS,
    CharType.SUB_DPS, CharType.HEALER, CharType.MAIN_DPS, CharType.HEALER,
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


class _ScriptedQHud:
    """灰姑娘 Q 三态读屏桩：可模拟发键后读屏滞后 N 次才反映真实状态。"""

    def __init__(self, entry_state="ready", lag_reads=3):
        self.entry_state = entry_state
        self.lag_reads = lag_reads
        self.presses = 0
        self.quench_expired = False
        self._reads_after_press = 0
        self.reads: list[tuple[bool, str | None]] = []

    def on_press(self):
        self.presses += 1
        self._reads_after_press = 0

    def state(self, frame=None, fresh=False):
        if self.presses == 0:
            value = self.entry_state
        else:
            self._reads_after_press += 1
            lagging = self._reads_after_press <= self.lag_reads
            if self.presses == 1 and self.entry_state != "quenched":
                if self.quench_expired:
                    value = "ready"
                else:
                    value = "ready" if lagging else "quenched"
            else:
                value = "quenched" if lagging else "cooldown"
        self.reads.append((bool(fresh), value))
        return value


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
            "Lorin": {"skill", "ultimate"},
            "Afu": {"skill", "ultimate"},
            "Cordelia": {"ultimate", "parry"},
            "CynthiaII": {"skill", "ultimate"},
            "Firtho": {"ultimate"},
            "Cinderella": {"skill", "ultimate", "execute"},
            "Gratia": {"skill", "ultimate"},
        }
        for cls in BUILTIN_CLASSES:
            with self.subTest(char=cls.__name__):
                task = self._make_task(cls, current_index=0)
                if cls is Cinderella:
                    # 离线假任务没有真实战斗帧：走 HUD 读屏关闭的盲发口径验证动作集合，
                    # HUD 三态门控与防连按另由 Cinderella 专项用例覆盖。
                    task.config["HUD Skill Readout"] = False
                # 队内含主 C 时，非主 C 遇到处决提示会立刻抢切主 C；常规完整轴测试只对主 C 开 execute
                is_main = CLASS_TYPES[cls] == CharType.MAIN_DPS
                task.action_state = {
                    action: (is_main if action == "execute" else True)
                    for action in ALL_ACTIONS
                }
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
            for index, cls in enumerate(BUILTIN_CLASSES[:4])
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

    @staticmethod
    def _make_blind_detective_task(cooldown: float = 0.05):
        """FakeBlindCombatTask + 侦探队（走真实 Assumed Actions 盲发门控）测试夹具。"""
        task = FakeBlindCombatTask(
            config={
                "React to Flash": False,
                "React to Flash Audio": False,
                "Assumed Action Cooldown": cooldown,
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
        det.SKILL_COOLDOWN_WAIT_CAP = 0.2
        det.ULTIMATE_TIMEOUT = 0.02
        det.SKILL_TIMEOUT = 0.02
        det.HEAVY_ATTACK_DURATION = 0.02
        det.CHARGED_SKILL_DURATION = 0.02
        det.ATTACK_BURST = 0.02
        det.ATTACK_INTERVAL = 0.01
        det.perform_window = 0.8
        return task, det

    def test_detective_ultimate_waits_for_full_energy_charge(self):
        # 2026-12-28 使用者口径（B 方案）：势能不满时不能起手先交 Q；先 E 链攒势能，
        # 满 100 长按 E 之后再接 Q（Prydwen 轴：长按 E → Q 取消后摇）；每个窗口 Q 最多一次。
        task, det = self._make_blind_detective_task()
        seq: list[str] = []
        skill_hits = {"n": 0}
        energy_full = {"val": False}
        orig_send = task.send_action_key
        orig_hold = det.hold_skill
        orig_ult = det.click_ultimate

        def track_send(action, char=None):
            res = orig_send(action, char)
            if action == "skill" and res:
                skill_hits["n"] += 1
                seq.append(f"E{skill_hits['n']}")
                if skill_hits["n"] == 3:
                    energy_full["val"] = True
            return res

        def track_hold(*args, **kwargs):
            seq.append("HOLD_E")
            energy_full["val"] = False
            return orig_hold(*args, **kwargs)

        def track_ult(*args, **kwargs):
            res = orig_ult(*args, **kwargs)
            seq.append("Q" if res else "Q_MISS")
            return res

        task.send_action_key = track_send
        task.is_player_energy_full = lambda: energy_full["val"]
        det.hold_skill = track_hold
        det.click_ultimate = track_ult
        det.perform()
        self.assertIn("HOLD_E", seq, f"满能量应打出强化长按 E: {seq}")
        self.assertIn("Q", seq, f"满能量长按 E 之后应接 Q: {seq}")
        self.assertNotEqual(seq[0], "Q", f"势能不满时不能起手先交 Q: {seq}")
        self.assertLess(seq.index("HOLD_E"), seq.index("Q"), f"Q 应在长按 E 之后: {seq}")
        self.assertEqual(seq.count("Q"), 1, f"每个窗口 Q 最多打出一次: {seq}")

    def test_detective_ultimate_finisher_when_energy_never_full(self):
        # 2026-12-28 使用者口径（B 方案）：整个窗口都没攒满势能（没打出强化长按 E）
        # 才用 Q 收尾铺重力场，且只按一次。
        task, det = self._make_blind_detective_task()
        seq: list[str] = []
        orig_send = task.send_action_key

        def track_send(action, char=None):
            res = orig_send(action, char)
            if res and action in ("skill", "ultimate"):
                seq.append(action)
            return res

        task.send_action_key = track_send
        det.perform()
        self.assertEqual(seq.count("ultimate"), 1, f"整窗没满能量应 Q 收尾一次: {seq}")
        self.assertEqual(seq[-1], "ultimate", f"Q 收尾应在窗口最后: {seq}")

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

    def test_cinderella_quenched_rotation_avoids_back_to_back_ultimate(self):
        # 灰姑娘 Q 进入淬火（12s），严禁连按两次 Q 提前退淬火；
        # 盲发模式下应先开 Q，打完普攻/强化重击/E 循环后才在收尾按二段 Q。
        task = FakeBlindCombatTask(
            config={
                "React to Flash": False,
                "React to Flash Audio": False,
                "Assumed Action Cooldown": 0.01,
                "HUD Skill Readout": False,
            },
            team_index=0,
        )
        team = (Cinderella, Cordelia, CynthiaII, Gratia)
        task.chars = [
            cls(task, index, char_name=CLASS_TEMPLATES[cls], char_type=CLASS_TYPES[cls])
            for index, cls in enumerate(team)
        ]
        for char in task.chars:
            char.is_current_char = char.index == 0
        cind = task.chars[0]
        self.assertEqual(cind.perform_window, Cinderella.MAIN_DPS_PERFORM_WINDOW)
        self._shorten_rotation(cind)
        cind.perform_window = 0.8
        seq: list[str] = []
        orig_send = task.send_action_key
        orig_click = task.click
        orig_heavy = cind.heavy_attack

        def track_send(action, char=None):
            res = orig_send(action, char)
            if res:
                seq.append(action)
            return res

        def track_click(*args, **kwargs):
            seq.append("click")
            return orig_click(*args, **kwargs)

        def track_heavy(*args, **kwargs):
            seq.append("heavy")
            return orig_heavy(*args, **kwargs)

        task.send_action_key = track_send
        task.click = track_click
        cind.heavy_attack = track_heavy
        cind.perform()
        ult_indices = [idx for idx, item in enumerate(seq) if item == "ultimate"]
        self.assertGreaterEqual(len(ult_indices), 1)
        self.assertEqual(seq[0], "ultimate", f"灰姑娘起手应先开 Q 进淬火: {seq}")
        if len(ult_indices) >= 2:
            between = seq[ult_indices[0] + 1 : ult_indices[1]]
            self.assertIn("click", between, f"两次 Q 之间必须完成淬火普攻: {seq}")
            self.assertIn("heavy", between, f"两次 Q 之间必须完成强化重击: {seq}")
        self.assertIn("skill", seq)
        self.assertEqual(cind.last_buff_time, -1.0, "主 C 不应记入辅助 buff 历史")

    def test_gratia_shields_before_ultimate_and_avoids_healer_bounce(self):
        # 库拉蒂（5★ 凝结·生存护盾）：E 套盾 → Q 增伤 → 记入 buff 历史 → 交棒，
        # 避免灰姑娘爆发队里辅助轮转完又弹回库拉蒂抢占灰姑娘站场。
        task = self._make_task(Gratia, current_index=3)
        task.chars = [
            Cinderella(task, 0, char_name="char_cinderella", char_type=CharType.MAIN_DPS),
            Cordelia(task, 1, char_name="char_cordelia", char_type=CharType.SUB_DPS),
            CynthiaII(task, 2, char_name="char_cynthia_ii", char_type=CharType.SUB_DPS),
            Gratia(task, 3, char_name="char_gratia", char_type=CharType.HEALER),
        ]
        for char in task.chars:
            char.is_current_char = char.index == 3
            self._shorten_rotation(char)
            char.perform_window = 0.8
        task.action_state = {"skill": True, "ultimate": True, "execute": False, "parry": False}
        gratia = task.chars[3]
        gratia.perform()
        self.assertEqual(task.pressed_actions[:2], ["skill", "ultimate"])
        self.assertGreater(gratia.last_buff_time, 0)
        self.assertTrue(gratia.has_buff())
        self.assertIn("char_gratia", task._char_buff_history)
        # 馨西亚二世交棒时，库拉蒂已套盾记 buff，不应再因 unbuffed_healer 弹回库拉蒂
        cynthia = task.chars[2]
        cynthia.is_current_char = True
        task.team_index = 2
        next_target = task._choose_switch_target(cynthia, has_intro=False)
        self.assertIsNot(next_target, gratia)

    def test_non_main_dps_hands_off_immediately_on_execute_prompt(self):
        # 2026-12-26：非主 C 在场看到处决提示时不得自己按 F，必须立刻切给队内已知主 C 处决。
        non_main_classes = [cls for cls in BUILTIN_CLASSES if CLASS_TYPES[cls] != CharType.MAIN_DPS]
        for cls in non_main_classes:
            with self.subTest(char=cls.__name__):
                task = self._make_task(cls, current_index=0)
                task.action_state = {action: True for action in ALL_ACTIONS}
                char = task.chars[0]
                main_dps = next(c for c in task.chars if c.is_main_dps)
                self._shorten_rotation(char)
                char.perform_window = 0.8
                char.perform()
                self.assertNotIn("execute", task.pressed_actions, f"{cls.__name__} 不应替主 C 按处决")
                self.assertEqual(task.pressed_actions, [], f"{cls.__name__} 进场见处决提示应立刻切主 C")
                self.assertFalse(char.is_current_char)
                self.assertTrue(main_dps.is_current_char)
                self.assertEqual(task.team_index, main_dps.index)

    def test_non_main_dps_interrupts_hold_skill_and_heavy_attack_cleanly_for_execute(self):
        # 处决提示在长按 E / 蓄力重击期间出现：必须先松开按键/鼠标，再切主 C，且自己不按 F
        # 1) Cordelia 长按 E 中途出现处决提示
        task_hold = self._make_task(Cordelia, current_index=1)
        task_hold.chars[0] = Cinderella(task_hold, 0, char_name="char_cinderella", char_type=CharType.MAIN_DPS)
        task_hold.chars[1].is_current_char = True
        task_hold.chars[0].is_current_char = False
        task_hold.team_index = 1
        task_hold.action_state = {"skill": True, "ultimate": False, "execute": False, "parry": False}
        cordelia = task_hold.chars[1]
        self._shorten_rotation(cordelia)
        cordelia.CHARGED_SKILL_DURATION = 0.05
        cordelia.perform_window = 0.8
        orig_key_down = task_hold.send_key_down

        def trigger_execute_on_hold(key, *args, **kwargs):
            orig_key_down(key, *args, **kwargs)
            task_hold.action_state["execute"] = True
            task_hold._last_execute_handoff_poll = 0.0

        task_hold.send_key_down = trigger_execute_on_hold
        cordelia.perform()
        self.assertEqual(task_hold.key_downs, ["e"])
        self.assertEqual(task_hold.key_ups, ["e"], "中断长按 E 必须经过 finally 松开 E 键")
        self.assertNotIn("execute", task_hold.pressed_actions)
        self.assertTrue(task_hold.chars[0].is_current_char, "应立刻切到主 C 灰姑娘")

        # 2) CynthiaII 长按左键重击中途出现处决提示
        task_heavy = self._make_task(CynthiaII, current_index=2)
        task_heavy.chars[0] = Cinderella(task_heavy, 0, char_name="char_cinderella", char_type=CharType.MAIN_DPS)
        for c in task_heavy.chars:
            c.is_current_char = c.index == 2
        task_heavy.team_index = 2
        task_heavy.action_state = {"skill": False, "ultimate": False, "execute": False, "parry": False}
        cynthia = task_heavy.chars[2]
        self._shorten_rotation(cynthia)
        cynthia.HEAVY_ATTACK_DURATION = 0.05
        cynthia.perform_window = 0.8
        orig_mouse_down = task_heavy.mouse_down

        def trigger_execute_on_heavy(*args, **kwargs):
            orig_mouse_down(*args, **kwargs)
            task_heavy.action_state["execute"] = True
            task_heavy._last_execute_handoff_poll = 0.0

        task_heavy.mouse_down = trigger_execute_on_heavy
        cynthia.perform()
        self.assertIn("mouse_down", task_heavy.events)
        self.assertIn("mouse_up", task_heavy.events, "中断蓄力重击必须经过 finally 松开左键")
        self.assertNotIn("execute", task_heavy.pressed_actions)
        self.assertTrue(task_heavy.chars[0].is_current_char, "应立刻切到主 C 灰姑娘")

    def test_run_combat_round_handoff_lets_main_dps_execute_before_ultimate(self):
        # 端到端：库拉蒂在场放完 E 后出现处决提示 → 放弃剩余动作切灰姑娘 → 灰姑娘进场先按 F 再开 Q
        task = FakeCombatTask(
            config={
                "React to Flash": False,
                "React to Flash Audio": False,
                "HUD Skill Readout": False,
            },
            team_index=3,
        )
        task.templates = {
            "box0": "char_cinderella",
            "box1": "char_cordelia",
            "box2": "char_cynthia_ii",
            "box3": "char_gratia",
        }
        char_registry.load_builtin_characters()
        task.action_state = {"skill": True, "ultimate": True, "execute": False, "parry": False}
        actor_actions: list[tuple[str, str]] = []
        orig_send = task.send_action_key

        def track_send(action, char=None):
            actor = char.name if char is not None else "?"
            actor_actions.append((actor, action))
            res = orig_send(action, char)
            if actor == "Gratia" and action == "skill":
                # 模拟库拉蒂刚开完盾，敌人眩晕出现处决提示
                task.action_state["execute"] = True
                task._last_execute_handoff_poll = 0.0
            elif actor == "Cinderella" and action == "ultimate":
                # 灰姑娘处决并开大后结束本轮测试
                task.combat = False
            return res

        task.send_action_key = track_send
        orig_load = task.load_chars

        def load_and_shorten():
            ok = orig_load()
            for char in task.chars:
                if char is not None:
                    self._shorten_rotation(char)
                    char.perform_window = 0.4
            return ok

        task.load_chars = load_and_shorten
        self.assertTrue(task.run_combat_round(max_seconds=3.0))
        self.assertNotIn(("Gratia", "execute"), actor_actions, "库拉蒂不应自己按处决")
        self.assertIn(("Cinderella", "execute"), actor_actions, "切入灰姑娘后应由灰姑娘按处决")
        exec_idx = actor_actions.index(("Cinderella", "execute"))
        ult_idx = actor_actions.index(("Cinderella", "ultimate"))
        self.assertLess(exec_idx, ult_idx, f"灰姑娘进场应先按处决 F 再开 Q: {actor_actions}")

    def test_non_main_dps_falls_back_to_execute_when_main_dps_absent_or_unreachable(self):
        # 1) 全队无主 C：允许当前角色直接按 F 处决
        task_no_main = FakeCombatTask(team_index=0)
        task_no_main.chars = [
            Gratia(task_no_main, 0, char_name="char_gratia", char_type=CharType.HEALER),
            Cordelia(task_no_main, 1, char_name="char_cordelia", char_type=CharType.SUB_DPS),
            CynthiaII(task_no_main, 2, char_name="char_cynthia_ii", char_type=CharType.SUB_DPS),
            Firtho(task_no_main, 3, char_name="char_firtho", char_type=CharType.HEALER),
        ]
        task_no_main.chars[0].is_current_char = True
        task_no_main.action_state = {"skill": True, "ultimate": True, "execute": True, "parry": False}
        self._shorten_rotation(task_no_main.chars[0])
        task_no_main.chars[0].perform_window = 0.6
        task_no_main.chars[0].perform()
        self.assertIn("execute", task_no_main.pressed_actions)

        # 2) 有主 C 但切人失败（主 C 阵亡/被拒切超时屏蔽）：退避后由当前角色兜底按 F，不死循环
        task_blocked = self._make_task(Gratia, current_index=3)
        task_blocked.chars[0] = Cinderella(task_blocked, 0, char_name="char_cinderella", char_type=CharType.MAIN_DPS)
        for c in task_blocked.chars:
            c.is_current_char = c.index == 3
        task_blocked.team_index = 3
        task_blocked.action_state = {"skill": True, "ultimate": True, "execute": True, "parry": False}
        task_blocked.press_switch_effect = False
        task_blocked.switch_time_out = 0.08
        task_blocked.switch_char_time_out = 0.08
        gratia = task_blocked.chars[3]
        self._shorten_rotation(gratia)
        gratia.perform_window = 0.4
        started = time.time()
        gratia.perform()
        self.assertLess(time.time() - started, 2.0)
        self.assertTrue(task_blocked.has_log("warning", "切换角色超时"))
        self.assertIn("execute", task_blocked.pressed_actions, "切主 C 失败后应由当前角色兜底处决")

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

    def test_builtin_support_buff_times_match_silver_palace_durations(self):
        char_registry.load_builtin_characters()
        self.assertEqual(char_registry.get_character_info("char_gratia").buff_time, 45.0)
        self.assertEqual(char_registry.get_character_info("char_cynthia_ii").buff_time, 35.0)
        self.assertEqual(char_registry.get_character_info("char_firtho").buff_time, 18.0)

    def test_cordelia_cinderella_quickswap_micro_swap_and_hold_lmb_switch(self):
        # 高上限合轴：考狄莱 Q → 长按 E → A1~A4 起跳微切灰姑娘打脱手短 E → 回考狄莱 →
        # 按住左键蓄力电锯飞锯期间直接切人（切人前不松左键、不发重试单击），切完再松左键。
        task = FakeCombatTask(
            config={"Quickswap Mode": True, "React to Flash": False, "React to Flash Audio": False},
            team_index=1,
        )
        team = (Cinderella, Cordelia, CynthiaII, Gratia)
        task.chars = [
            cls(task, index, char_name=CLASS_TEMPLATES[cls], char_type=CLASS_TYPES[cls])
            for index, cls in enumerate(team)
        ]
        for char in task.chars:
            char.is_current_char = char.index == 1
            self._shorten_rotation(char)
            char.perform_window = 1.0
        task.action_state = {"skill": True, "ultimate": True, "execute": False, "parry": False}
        timeline: list = []
        orig_send = task.send_action_key
        orig_press = task.press_switch
        orig_down = task.mouse_down
        orig_up = task.mouse_up
        orig_click = task.click

        def track_send(action, char=None):
            actor = char.name if char is not None else "?"
            res = orig_send(action, char)
            if res:
                timeline.append((actor, action))
            return res

        def track_switch(index):
            timeline.append(("switch", index))
            return orig_press(index)

        def track_down(*args, **kwargs):
            timeline.append("mouse_down")
            return orig_down(*args, **kwargs)

        def track_up(*args, **kwargs):
            timeline.append("mouse_up")
            return orig_up(*args, **kwargs)

        def track_click(*args, **kwargs):
            timeline.append("click")
            return orig_click(*args, **kwargs)

        task.send_action_key = track_send
        task.press_switch = track_switch
        task.mouse_down = track_down
        task.mouse_up = track_up
        task.click = track_click

        cordelia = task.chars[1]
        cordelia.perform()

        # 1) A4 起跳微切灰姑娘打短 E（不抢开灰姑娘大招）→ 切回考狄莱
        self.assertIn(("switch", 0), timeline, f"应微切灰姑娘(0号位): {timeline}")
        self.assertIn(("Cinderella", "skill"), timeline, f"灰姑娘微切入场应打脱手短 E: {timeline}")
        self.assertNotIn(("Cinderella", "ultimate"), timeline, "微切只打短 E，不应提前抢开灰姑娘大招")
        cind_skill_idx = timeline.index(("Cinderella", "skill"))
        self.assertIn(("switch", 1), timeline[cind_skill_idx:], f"灰姑娘短 E 后应切回考狄莱: {timeline}")

        # 2) 收尾按住左键切人：mouse_down -> switch -> mouse_up，期间零 click 打断
        down_idx = timeline.index("mouse_down")
        up_idx = timeline.index("mouse_up")
        between_hold = timeline[down_idx + 1 : up_idx]
        self.assertTrue(
            any(isinstance(item, tuple) and item[0] == "switch" for item in between_hold),
            f"应在按住左键期间完成切人: {timeline[down_idx:up_idx + 1]}",
        )
        self.assertNotIn("click", between_hold, f"按住左键切人期间不得发左键单击: {between_hold}")
        self.assertFalse(cordelia.is_current_char)

        # 3) 关闭合轴模式：考狄莱不微切灰姑娘，且先松开左键再切人
        task_off = FakeCombatTask(
            config={"Quickswap Mode": False, "React to Flash": False, "React to Flash Audio": False},
            team_index=1,
        )
        task_off.chars = [
            cls(task_off, index, char_name=CLASS_TEMPLATES[cls], char_type=CLASS_TYPES[cls])
            for index, cls in enumerate(team)
        ]
        for char in task_off.chars:
            char.is_current_char = char.index == 1
            self._shorten_rotation(char)
            char.perform_window = 1.0
        task_off.action_state = {"skill": True, "ultimate": True, "execute": False, "parry": False}
        task_off.chars[1].perform()
        self.assertNotIn(("switch", 0), task_off.events, "关闭合轴时考狄莱不应微切灰姑娘")
        down_off = task_off.events.index("mouse_down")
        up_off = task_off.events.index("mouse_up")
        switches_off = [idx for idx, ev in enumerate(task_off.events) if isinstance(ev, tuple) and ev[0] == "switch"]
        self.assertTrue(switches_off)
        self.assertLess(down_off, up_off)
        self.assertLess(up_off, switches_off[-1], "关闭合轴时应先松开左键再切人")

    def test_cordelia_micro_swap_exits_cleanly_if_return_switch_fails(self):
        task = FakeCombatTask(
            config={"Quickswap Mode": True, "React to Flash": False, "React to Flash Audio": False},
            team_index=1,
        )
        team = (Cinderella, Cordelia, CynthiaII, Gratia)
        task.chars = [
            cls(task, index, char_name=CLASS_TEMPLATES[cls], char_type=CLASS_TYPES[cls])
            for index, cls in enumerate(team)
        ]
        for char in task.chars:
            char.is_current_char = char.index == 1
            self._shorten_rotation(char)
            char.perform_window = 1.0
        task.action_state = {"skill": True, "ultimate": True, "execute": False, "parry": False}
        task.switch_time_out = 0.05
        task.switch_char_time_out = 0.05
        orig_press = task.press_switch

        def block_return(index):
            if index == 1:
                return False
            return orig_press(index)

        task.press_switch = block_return
        task.chars[1].perform()
        # 切回失败后停在灰姑娘位，考狄莱必须立刻退出，不得在灰姑娘身上继续按住电锯蓄力
        self.assertTrue(task.chars[0].is_current_char)
        self.assertFalse(task.chars[1].is_current_char)
        self.assertNotIn("mouse_down", task.events)

    def test_detective_low_ammo_eeae_combo_and_quickswap_exit(self):
        # 2 弹专属连招 2E + A + E（BV1BRSFzuEGq）：E1 → E2（段间零普攻）→ 左键派生蓄力补弹 → 翻滚 E
        task = FakeBlindCombatTask(
            config={
                "Quickswap Mode": True,
                "React to Flash": False,
                "React to Flash Audio": False,
                "Assumed Action Cooldown": 0.01,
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
        self._shorten_rotation(det)
        det.MAX_CYCLES = 1
        det.HEAVY_ATTACK_HITS = 0
        det.SKILL_COOLDOWN_WAIT_CAP = 0.1
        det.perform_window = 0.8
        ammo = {"val": 2}
        task.get_player_ammo_count = lambda: ammo["val"]
        seq: list[str] = []
        orig_send = task.send_action_key
        orig_click = task.click

        def track_send(action, char=None):
            res = orig_send(action, char)
            if res and action == "skill":
                seq.append("E")
                ammo["val"] = max(0, ammo["val"] - 1)
            return res

        def track_click(*args, **kwargs):
            seq.append("LMB")
            ammo["val"] = min(6, ammo["val"] + 2)
            return orig_click(*args, **kwargs)

        task.send_action_key = track_send
        task.click = track_click
        det.perform()
        # 去掉切人确认时的重试 click，只看轴内前 4 个核心操作：E -> E -> LMB -> E
        self.assertGreaterEqual(len(seq), 4, f"2 弹连招序列过短: {seq}")
        self.assertEqual(seq[:4], ["E", "E", "LMB", "E"], f"2 弹应打出 E1→E2→LMB→E 派生链: {seq}")

    def test_supports_quickswap_cancel_firtho_full_hold_and_afu_no_mid_cancel(self):
        # 1) 库拉蒂合轴：E → Q 后零普攻填充直接秒切；关合轴保留保守普攻填充
        task_q = self._make_task(Gratia, current_index=3)
        task_q.config["Quickswap Mode"] = True
        task_q.action_state = {"skill": True, "ultimate": True, "execute": False, "parry": False}
        gratia_q = task_q.chars[3]
        self._shorten_rotation(gratia_q)
        gratia_q.perform_window = 0.6
        clicks_before_switch = []
        orig_click_q = task_q.click
        orig_press_q = task_q.press_switch
        switched_flag = {"done": False}

        def track_click_q(*args, **kwargs):
            if not switched_flag["done"]:
                clicks_before_switch.append(1)
            return orig_click_q(*args, **kwargs)

        def track_switch_q(index):
            switched_flag["done"] = True
            return orig_press_q(index)

        task_q.click = track_click_q
        task_q.press_switch = track_switch_q
        gratia_q.perform()
        self.assertEqual(task_q.pressed_actions, ["skill", "ultimate"])
        self.assertEqual(clicks_before_switch, [], "库拉蒂合轴模式 E/Q 后不应补普攻后摇")

        task_no_q = self._make_task(Gratia, current_index=3)
        task_no_q.config["Quickswap Mode"] = False
        task_no_q.action_state = {"skill": True, "ultimate": True, "execute": False, "parry": False}
        gratia_no_q = task_no_q.chars[3]
        self._shorten_rotation(gratia_no_q)
        gratia_no_q.perform_window = 0.6
        clicks_off = []
        switched_off = {"done": False}
        orig_click_off = task_no_q.click
        orig_press_off = task_no_q.press_switch
        task_no_q.click = lambda *a, **kw: (clicks_off.append(1) if not switched_off["done"] else None) or orig_click_off(*a, **kw)
        task_no_q.press_switch = lambda idx: (switched_off.__setitem__("done", True) or orig_press_off(idx))
        gratia_no_q.perform()
        self.assertGreaterEqual(len(clicks_off), 1, "关闭合轴时库拉蒂保留保守收尾普攻")

        # 2) 馨西亚二世奇袭入场（has_intro=True）：Q → 蓄力 → 必须打出强化 E 再秒切
        task_cyn = self._make_task(CynthiaII, current_index=2)
        task_cyn.config["Quickswap Mode"] = True
        task_cyn.action_state = {"skill": True, "ultimate": True, "execute": False, "parry": False}
        cyn = task_cyn.chars[2]
        cyn.has_intro = True
        self._shorten_rotation(cyn)
        cyn.perform_window = 0.6
        cyn.perform()
        self.assertEqual(task_cyn.pressed_actions, ["ultimate", "skill"])
        self.assertIn("mouse_down", task_cyn.events)
        self.assertTrue(cyn.has_buff())

        # 3) 法索（12/24 热修后）：仍必须完整打完长按 E，再秒切取消尾后摇
        task_fir = self._make_task(Firtho, current_index=3)
        task_fir.config["Quickswap Mode"] = True
        task_fir.action_state = {"skill": True, "ultimate": True, "execute": False, "parry": False}
        firtho = task_fir.chars[3]
        self._shorten_rotation(firtho)
        firtho.CHARGED_SKILL_DURATION = 0.06
        firtho.perform_window = 0.6
        firtho.perform()
        self.assertEqual(task_fir.key_downs, ["e"])
        self.assertEqual(task_fir.key_ups, ["e"])
        self.assertGreaterEqual(task_fir.key_hold_log[-1][1], 0.04)

        # 4) 阿芙：开启合轴也不在中途切人打断零号外壳与 Artless Strike
        task_afu = self._make_task(Afu, current_index=2)
        task_afu.config["Quickswap Mode"] = True
        task_afu.action_state = {"skill": True, "ultimate": True, "execute": False, "parry": False}
        afu = task_afu.chars[2]
        self._shorten_rotation(afu)
        afu.perform_window = 0.8
        afu.perform()
        expected_heavies = afu.SHELL_VOLLEYS + afu.ARTLESS_STRIKES
        self.assertEqual(task_afu.events.count("mouse_down"), expected_heavies)
        self.assertEqual(task_afu.events.count("mouse_up"), expected_heavies)

    def test_firtho_hold_e_interrupted_by_flash_dodge_retries_and_shortens_buff(self):
        # 法索长按 E 期间触发红光 Shift 闪避：先补按一次，若仍被打断则缩短 buff 重访周期至 ~7s（不记满 18s）
        task = self._make_task(Firtho, current_index=3)
        task.config["Quickswap Mode"] = True
        task.chars[3].set_buff_time(18.0)
        task.action_state = {"skill": True, "ultimate": True, "execute": False, "parry": False}
        firtho = task.chars[3]
        self._shorten_rotation(firtho)
        firtho.CHARGED_SKILL_DURATION = 0.04
        firtho.perform_window = 0.8

        orig_key_down = task.send_key_down

        def interrupt_every_hold(key, *args, **kwargs):
            orig_key_down(key, *args, **kwargs)
            if key == "e":
                task._flash_reaction_counts["dodge"] += 1

        task.send_key_down = interrupt_every_hold
        firtho.perform()
        self.assertEqual(task.key_downs.count("e"), 2, "法索长按 E 被闪避打断后应补按一次")
        self.assertTrue(firtho.has_buff())
        remaining = task._buff_remaining(firtho)
        self.assertLessEqual(remaining, 7.5, f"仍被打断时不应记满 18s buff: {remaining:.2f}s")

    def test_gratia_unconfirmed_shield_retries_and_shortens_buff_vs_confirmed(self):
        # 1) 实机读屏明确显示无金色护盾且 E 未进冷却（被怪打断吞键）：先补按一次，仍未生效则缩短为 ~7s
        task_fail = self._make_task(Gratia, current_index=3)
        task_fail.config["Quickswap Mode"] = True
        task_fail.chars[3].set_buff_time(45.0)
        task_fail.action_state = {"skill": True, "ultimate": False, "execute": False, "parry": False}
        task_fail.action_effects["skill"] = True
        gratia_fail = task_fail.chars[3]
        self._shorten_rotation(gratia_fail)
        gratia_fail.perform_window = 0.8
        gratia_fail.SKILL_TIMEOUT = 0.15
        gratia_fail.CONFIRM_PRESS_INTERVAL = 0.0
        task_fail.has_player_shield = lambda frame=None: False
        task_fail.get_hud_skill_ready = lambda frame=None: True
        gratia_fail.perform()
        self.assertGreaterEqual(task_fail.pressed_actions.count("skill"), 2, "库拉蒂护盾未生效时应补按一次 E")
        self.assertLessEqual(task_fail._buff_remaining(gratia_fail), 7.5, "未确认上盾不应记满 45s")

        # 2) 读屏确认血条出现金色护盾：记满 45s
        task_ok = self._make_task(Gratia, current_index=3)
        task_ok.config["Quickswap Mode"] = True
        task_ok.chars[3].set_buff_time(45.0)
        task_ok.action_state = {"skill": True, "ultimate": True, "execute": False, "parry": False}
        gratia_ok = task_ok.chars[3]
        self._shorten_rotation(gratia_ok)
        gratia_ok.perform_window = 0.8
        task_ok.has_player_shield = lambda frame=None: True
        task_ok.get_hud_skill_ready = lambda frame=None: False
        gratia_ok.perform()
        self.assertGreater(task_ok._buff_remaining(gratia_ok), 40.0, "确认上盾应记满 45s")

    def _make_cinderella_hud_task(self, hud, *, hud_enabled=True):
        """构造走真实 BaseCombatTask 门控的灰姑娘 HUD 测试任务（点击/发键全部记账）。"""
        task = FakeBlindCombatTask(
            config={
                "Quickswap Mode": False,
                "React to Flash": False,
                "React to Flash Audio": False,
                "Assumed Action Cooldown": 0.05,
                "HUD Skill Readout": hud_enabled,
            },
            team_index=0,
        )
        task.chars = [
            Cinderella(task, 0, char_name="char_cinderella", char_type=CharType.MAIN_DPS),
            Cordelia(task, 1, char_name="char_cordelia", char_type=CharType.SUB_DPS),
            CynthiaII(task, 2, char_name="char_cynthia_ii", char_type=CharType.SUB_DPS),
            Gratia(task, 3, char_name="char_gratia", char_type=CharType.HEALER),
        ]
        for char in task.chars:
            char.is_current_char = char.index == 0
        cind = task.chars[0]
        cind.MAX_CYCLES = 1
        cind.perform_window = 0.6
        cind.CONFIRM_PRESS_INTERVAL = 0.0
        cind.ULTIMATE_TIMEOUT = 0.12
        cind.SKILL_TIMEOUT = 0.02
        cind.ATTACK_BURST = 0.02
        cind.ATTACK_INTERVAL = 0.01
        cind.HEAVY_ATTACK_DURATION = 0.02
        task.get_hud_ultimate_state = hud.state
        events: list[str] = []
        orig_send = task.send_action_key

        def track_send(action, char=None):
            result = orig_send(action, char)
            if result:
                events.append("q" if action == "ultimate" else str(action))
                if action == "ultimate":
                    hud.on_press()
            return result

        task.send_action_key = track_send
        orig_heavy = cind.heavy_attack

        def track_heavy(*args, **kwargs):
            events.append("heavy")
            return orig_heavy(*args, **kwargs)

        cind.heavy_attack = track_heavy
        return task, cind, events

    def test_cinderella_hud_q_first_and_second_verified_before_press_under_lag(self):
        # 起手 ready → 按一次 Q；发键后读屏滞后 3 次仍显示 ready 才变 quenched：
        # 只按一次不补按；收尾 fresh 读屏为 quenched → 再按一次二段 Q，发键后读屏滞后也只等新帧确认。
        hud = _ScriptedQHud("ready", lag_reads=3)
        task, cind, events = self._make_cinderella_hud_task(hud)
        cind.perform()
        self.assertEqual(hud.presses, 2, f"起手一段 Q + 收尾二段 Q 各只按一次: {events}")
        self.assertEqual(task.keys.count("q"), 2, f"keys={task.keys}")
        self.assertEqual(events[0], "q", f"起手应先按一次 Q: {events}")
        last_q = max(i for i, item in enumerate(events) if item == "q")
        self.assertLess(events.index("heavy"), last_q, "二段 Q 必须在强化重击之后才释放")
        self.assertTrue(hud.reads[0][0], "进场决策必须 fresh=True 抓新帧")
        fresh_decisions = sum(1 for fresh, _ in hud.reads if fresh)
        self.assertGreaterEqual(fresh_decisions, 2, f"起手/收尾决策都要 fresh=True 抓新帧: {hud.reads}")

    def test_cinderella_hud_skips_finish_q_when_quench_expired(self):
        # 起手 Q 开了淬火，循环里淬火自然到期（fresh 读屏变 ready）：收尾绝不按 Q 空开新淬火
        hud = _ScriptedQHud("ready", lag_reads=2)
        task, cind, events = self._make_cinderella_hud_task(hud)
        orig_tracked_heavy = cind.heavy_attack

        def heavy_then_expire(*args, **kwargs):
            result = orig_tracked_heavy(*args, **kwargs)
            hud.quench_expired = True
            return result

        cind.heavy_attack = heavy_then_expire
        cind.perform()
        self.assertEqual(hud.presses, 1, f"只在起手按一次 Q，收尾必须跳过: {events}")
        self.assertEqual(task.keys.count("q"), 1)
        self.assertNotIn("q", events[events.index("heavy") + 1 :], "重击后不应再按 Q")

    def test_cinderella_hud_entry_quenched_skips_first_q_and_finishes_once(self):
        # 进场 fresh 读屏已 quenched：跳过起手一段 Q（防误退淬火），收尾只按一次二段 Q；
        # 二段 Q 发键后读屏滞后仍显示 quenched，也只等新帧确认、不补按。
        hud = _ScriptedQHud("quenched", lag_reads=3)
        task, cind, events = self._make_cinderella_hud_task(hud)
        cind.perform()
        self.assertEqual(hud.presses, 1, f"进场已淬火只在收尾按一次二段 Q: {events}")
        self.assertEqual(events.count("q"), 1)
        self.assertGreater(events.index("q"), events.index("heavy"), "二段 Q 在重击之后")
        self.assertTrue(hud.reads[0][0], "进场状态读取必须 fresh=True")

    def test_cinderella_hud_finish_q_skipped_when_quench_expires_before_press(self):
        # 收尾 fresh 决策时仍读到 quenched，但真正发键前刷新帧已到期显示 ready：
        # 先验后按要求发键前状态必须仍匹配 quenched，否则跳过（不空开新淬火）。
        class _ExpireBeforePressHud(_ScriptedQHud):
            def __init__(self):
                super().__init__("ready", lag_reads=0)
                self.finish_decided = False

            def state(self, frame=None, fresh=False):
                if self.presses == 0:
                    return "ready"
                if fresh:
                    # 收尾 fresh 决策：此刻仍显示 quenched，随后立刻到期
                    self.finish_decided = True
                    return "quenched"
                # 发键前的刷新/确认读屏：收尾决策后淬火已到期
                return "ready" if self.finish_decided else "quenched"

        hud = _ExpireBeforePressHud()
        task, cind, events = self._make_cinderella_hud_task(hud)
        cind.perform()
        self.assertEqual(hud.presses, 1, f"发键前状态不匹配时收尾不得按 Q: {events}")
        self.assertEqual(task.keys.count("q"), 1)
        self.assertNotIn("q", events[events.index("heavy") + 1 :])

    def test_cinderella_hud_unknown_state_skips_q_when_readout_enabled(self):
        # HUD 读屏开启但本帧无 [Q] 锚点（None）：宁可不放 Q，也不拿未知状态盲按
        task, cind, events = self._make_cinderella_hud_task(_ScriptedQHud("ready"))
        task.get_hud_ultimate_state = lambda frame=None, fresh=False: None
        cind.perform()
        self.assertNotIn("q", task.keys, f"读屏未命中不得盲按 Q: keys={task.keys}")
        self.assertNotIn("ultimate", events)

    def test_cinderella_blind_mode_presses_each_q_once_without_repress(self):
        # HUD 读屏关闭：保持 Assumed Actions 盲发口径，一段 Q 与收尾二段 Q 各只按一次，不补按
        hud = _ScriptedQHud("ready", lag_reads=99)
        task, cind, events = self._make_cinderella_hud_task(hud, hud_enabled=False)
        cind.perform()
        self.assertEqual(task.keys.count("q"), 2, f"盲发口径下起手/收尾各一次: {events}")
        self.assertEqual(events.count("q"), 2)
        self.assertEqual(events[0], "q")
        last_q = max(i for i, item in enumerate(events) if item == "q")
        self.assertLess(events.index("heavy"), last_q)

    def test_cinderella_swallowed_first_q_never_repressed_and_finish_skipped(self):
        # 起手 Q 被吞/读屏一直显示 ready：只在起手尝试一次，超时后绝不补按；
        # 收尾 fresh 读屏非淬火态 → 跳过二段 Q，避免切人前空开大。
        class _StuckReadyHud(_ScriptedQHud):
            def state(self, frame=None, fresh=False):
                self.reads.append((bool(fresh), "ready"))
                return "ready"

        hud = _StuckReadyHud("ready")
        task, cind, events = self._make_cinderella_hud_task(hud)
        cind.perform()
        self.assertEqual(hud.presses, 1, f"Q 被吞时也只发一次键不自动补按: {events}")
        self.assertEqual(task.keys.count("q"), 1)

    def test_cynthia_dial_qte_hits_arc_and_full_ring_and_bypasses_blind_cooldown(self):
        # 2026-12-26 视频取证（BV1J4mXzHEhn）：起跳后监测猫耳转盘，高亮区/满蓬松金环命中立刻按 E，
        # 绕过 Assumed Action Cooldown（0.5s），由 DIAL_POST_PRESS_COOLDOWN 防爆炸动画连按。
        from tasks.combat.cynthia_dial import CynthiaDialState

        task = FakeBlindCombatTask(
            config={
                "Quickswap Mode": True,
                "React to Flash": False,
                "React to Flash Audio": False,
                "Assumed Action Cooldown": 5.0,
            },
            team_index=2,
        )
        team = (Cinderella, Cordelia, CynthiaII, Gratia)
        task.chars = [
            cls(task, index, char_name=CLASS_TEMPLATES[cls], char_type=CLASS_TYPES[cls])
            for index, cls in enumerate(team)
        ]
        for char in task.chars:
            char.is_current_char = char.index == 2
        cyn = task.chars[2]
        self._shorten_rotation(cyn)
        cyn.DIAL_POLL_INTERVAL = 0.005
        cyn.DIAL_APPEAR_TIMEOUT = 0.2
        cyn.DIAL_GONE_TIMEOUT = 0.2
        cyn.DIAL_POST_PRESS_COOLDOWN = 0.01
        cyn.DIAL_MAX_WAIT = 0.8
        cyn.perform_window = 2.0

        states = iter([
            CynthiaDialState(present=False),
            CynthiaDialState(present=True, trigger=False, pointer_deg=60.0, arc_coverage=0.31),
            CynthiaDialState(present=True, trigger=True, in_arc=True, pointer_deg=216.0, arc_coverage=0.30),
            CynthiaDialState(present=True, trigger=True, full_ring=True, pointer_deg=0.0, arc_coverage=0.98),
        ])
        last_state = CynthiaDialState(present=True, trigger=False, pointer_deg=0.0, arc_coverage=0.30)

        def fake_dial(frame=None):
            nonlocal last_state
            try:
                last_state = next(states)
            except StopIteration:
                pass
            return last_state

        task.find_cynthia_dial_state = fake_dial
        cyn.perform()
        # 1 次起跳 E + 1 次高亮区命中 E + 1 次满蓬松金环 E = 3 次 E
        self.assertEqual(task.keys.count("e"), 3, f"应精准打出起跳+亮区+满环 3 次 E: {task.keys}")
        self.assertIn("q", task.keys)
        self.assertTrue(cyn.has_buff())

    def test_cynthia_dial_qte_exits_bounded_when_absent_and_respects_execute_handoff(self):
        from tasks.combat.cynthia_dial import CynthiaDialState

        # 1) 未检测到轮盘时应在 DIAL_APPEAR_TIMEOUT 内有界退出
        task_none = self._make_task(CynthiaII, current_index=2)
        task_none.action_state = {"skill": True, "ultimate": False, "execute": False, "parry": False}
        task_none.find_cynthia_dial_state = lambda frame=None: CynthiaDialState(present=False)
        cyn_none = task_none.chars[2]
        self._shorten_rotation(cyn_none)
        cyn_none.DIAL_POLL_INTERVAL = 0.005
        cyn_none.DIAL_APPEAR_TIMEOUT = 0.04
        cyn_none.perform_window = 1.0
        started = time.time()
        cyn_none.perform()
        self.assertLess(time.time() - started, 0.8)
        self.assertEqual(task_none.pressed_actions.count("skill"), 1)

        # 2) 等待轮盘期间突然出现处决提示 → 立刻中止轮盘等待并切主 C（不自己按 F）
        task_exec = self._make_task(CynthiaII, current_index=2)
        task_exec.chars[0] = Cinderella(task_exec, 0, char_name="char_cinderella", char_type=CharType.MAIN_DPS)
        for char in task_exec.chars:
            char.is_current_char = char.index == 2
        task_exec.team_index = 2
        task_exec.action_state = {"skill": True, "ultimate": False, "execute": False, "parry": False}
        cyn_exec = task_exec.chars[2]
        self._shorten_rotation(cyn_exec)
        cyn_exec.DIAL_POLL_INTERVAL = 0.005
        cyn_exec.DIAL_MAX_WAIT = 1.0
        cyn_exec.perform_window = 2.0
        polls = {"n": 0}

        def dial_then_execute(frame=None):
            polls["n"] += 1
            if polls["n"] == 2:
                task_exec.action_state["execute"] = True
                task_exec._last_execute_handoff_poll = 0.0
            return CynthiaDialState(present=True, trigger=False, pointer_deg=60.0, arc_coverage=0.31)

        task_exec.find_cynthia_dial_state = dial_then_execute
        cyn_exec.perform()
        self.assertNotIn("execute", task_exec.pressed_actions)
        self.assertTrue(task_exec.chars[0].is_current_char, "轮盘等待中见处决提示应立即切主 C")

    def test_detective_no_cd_skill_with_hud_readout_does_not_repress_or_break_chain(self):
        # 2027-01-02 修复回归：侦探短按 E 无冷却只耗弹，实机战斗帧（combat_hud_full_ammo.png）
        # HUD 上的 E 图标始终亮起（skill_ready=True）。开启 HUD Skill Readout 后，
        # 单次 click_skill 不得把 E 常亮误判成被吞而 0.1s 连按爆弹或落入普攻补救打断 E1→E2→E3。
        frame = cv2.imread(str(ROOT / "ok_templates" / "combat_hud_full_ammo.png"))
        self.assertIsNotNone(frame)

        task = FakeBlindCombatTask(
            config={
                "Quickswap Mode": True,
                "React to Flash": False,
                "React to Flash Audio": False,
                "HUD Skill Readout": True,
                "Assumed Action Cooldown": 0.05,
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
        self._shorten_rotation(det)
        det.MAX_CYCLES = 1
        det.HEAVY_ATTACK_HITS = 0
        det.SKILL_TIMEOUT = 0.25
        det.SKILL_CHAIN_INTERVAL = 0.01
        det.SKILL_COOLDOWN_WAIT_CAP = 0.15
        det.CONFIRM_PRESS_INTERVAL = 0.01
        det.perform_window = 0.8

        ammo = {"val": 6}
        task._current_frame = lambda: frame
        task.next_frame = lambda: frame
        task.get_player_ammo_count = lambda f=None: ammo["val"]
        seq: list[str] = []
        orig_send = task.send_action_key
        orig_click = task.click

        def track_send(action, char=None):
            res = orig_send(action, char)
            if res and action == "skill":
                seq.append("E")
                ammo["val"] = max(0, ammo["val"] - 1)
            return res

        def track_click(*args, **kwargs):
            seq.append("LMB")
            return orig_click(*args, **kwargs)

        task.send_action_key = track_send
        task.click = track_click

        # 先核验真实夹具确实命中 [Q] 锚点且 skill_ready=True
        self.assertTrue(task.get_hud_skill_ready())
        det.perform()
        self.assertEqual(seq[:3], ["E", "E", "E"], f"E1→E2→E3 段间不得被误判失败插普攻: {seq}")
        self.assertEqual(ammo["val"], 3, f"3 段短 E 只应消耗 3 发子弹，不得在单次 click_skill 内连按爆弹: {seq}")
        self.assertFalse(task.has_log("warning", "仍显示可用"))

        # 即使弹药读数静止（未及时更新），click_skill 也不得 0.1s 间隔连按多次 E
        task2 = FakeBlindCombatTask(
            config={
                "React to Flash": False,
                "React to Flash Audio": False,
                "HUD Skill Readout": True,
                "Assumed Action Cooldown": 0.2,
            },
            team_index=0,
        )
        task2.chars = [
            Detective(task2, 0, char_name="char_detective", char_type=CharType.MAIN_DPS),
        ]
        det2 = task2.chars[0]
        det2.is_current_char = True
        det2.CONFIRM_PRESS_INTERVAL = 0.01
        task2._current_frame = lambda: frame
        task2.next_frame = lambda: frame
        task2.get_player_ammo_count = lambda f=None: 6
        self.assertTrue(det2.click_skill(time_out=0.25))
        self.assertEqual(task2.keys.count("e"), 1)

    def test_cinderella_quickswap_assist_never_represses_when_hud_skill_stays_ready(self):
        # 灰姑娘微切入场只点一次脱手短 E：即使 HUD 仍显示 skill_ready=True，也不得 0.1s 间隔连按。
        frame = cv2.imread(str(ROOT / "ok_templates" / "combat_hud_full_ammo.png"))
        self.assertIsNotNone(frame)
        task = FakeBlindCombatTask(
            config={
                "React to Flash": False,
                "React to Flash Audio": False,
                "HUD Skill Readout": True,
                "Assumed Action Cooldown": 0.2,
            },
            team_index=0,
        )
        cind = Cinderella(task, 0, char_name="char_cinderella", char_type=CharType.MAIN_DPS)
        cind.is_current_char = True
        cind.CONFIRM_PRESS_INTERVAL = 0.01
        task.chars = [cind]
        task._current_frame = lambda: frame
        task.next_frame = lambda: frame
        self.assertTrue(task.get_hud_skill_ready())
        self.assertTrue(cind.quickswap_assist())
        self.assertEqual(task.keys.count("e"), 1)

    def test_cordelia_micro_swap_handles_partner_cd_and_return_cd_without_backoff_poison(self):
        team = (Cinderella, Cordelia, CynthiaII, Gratia)

        # 1) 队友（灰姑娘）刚下场还在切人冷却期内 → 考狄莱直接跳过微切，照常进蓄力飞锯切人
        task_cd = FakeCombatTask(
            config={"Quickswap Mode": True, "React to Flash": False, "React to Flash Audio": False},
            team_index=1,
        )
        task_cd.chars = [
            cls(task_cd, index, char_name=CLASS_TEMPLATES[cls], char_type=CLASS_TYPES[cls])
            for index, cls in enumerate(team)
        ]
        for char in task_cd.chars:
            char.is_current_char = char.index == 1
            self._shorten_rotation(char)
            char.perform_window = 1.0
        task_cd.action_state = {"skill": True, "ultimate": True, "execute": False, "parry": False}
        task_cd.chars[0].last_switch_time = time.time()  # 灰姑娘仍在 1s 切人冷却内
        task_cd.chars[1].perform()
        self.assertNotIn(("switch", 0), task_cd.events, "队友还在切人冷却期时不应触发微切")
        self.assertIn("mouse_down", task_cd.events, "跳过微切后考狄莱仍应完成蓄力切人")

        # 2) 回切阶段遇到短暂切人 CD（前 2 次拒绝、第 3 次允许）→ 在窗口内等过 CD 成功回切考狄莱
        task_retry = FakeCombatTask(
            config={"Quickswap Mode": True, "React to Flash": False, "React to Flash Audio": False},
            team_index=1,
        )
        task_retry.chars = [
            cls(task_retry, index, char_name=CLASS_TEMPLATES[cls], char_type=CLASS_TYPES[cls])
            for index, cls in enumerate(team)
        ]
        for char in task_retry.chars:
            char.is_current_char = char.index == 1
            self._shorten_rotation(char)
            char.perform_window = 1.5
        task_retry.SWITCH_MIN_INTERVAL = 0.01
        task_retry.action_state = {"skill": True, "ultimate": True, "execute": False, "parry": False}
        return_attempts = {"n": 0}
        orig_press_retry = task_retry.press_switch

        def delayed_return(index):
            if index == 1:
                return_attempts["n"] += 1
                if return_attempts["n"] < 3:
                    return False
            return orig_press_retry(index)

        task_retry.press_switch = delayed_return
        task_retry.chars[1].perform()
        self.assertGreaterEqual(return_attempts["n"], 3)
        self.assertIn("mouse_down", task_retry.events, "等过短暂切人 CD 回切考狄莱后应完成收尾蓄力切人")
        self.assertEqual(task_retry._next_switch_allowed_at, 0.0)

        # 3) 回切一直处于游戏冷却超时 → 受 return_time_out（<3s）快速收口，不污染退避冷却也不屏蔽考狄莱
        task_fail = FakeCombatTask(
            config={"Quickswap Mode": True, "React to Flash": False, "React to Flash Audio": False},
            team_index=1,
        )
        task_fail.chars = [
            cls(task_fail, index, char_name=CLASS_TEMPLATES[cls], char_type=CLASS_TYPES[cls])
            for index, cls in enumerate(team)
        ]
        for char in task_fail.chars:
            char.is_current_char = char.index == 1
            self._shorten_rotation(char)
            char.perform_window = 1.0
        task_fail.switch_time_out = 3.0
        task_fail.chars[1].QUICKSWAP_RETURN_TIMEOUT = 0.08
        task_fail.action_state = {"skill": True, "ultimate": True, "execute": False, "parry": False}
        orig_press_fail = task_fail.press_switch
        task_fail.press_switch = lambda idx: False if idx == 1 else orig_press_fail(idx)

        started = time.time()
        task_fail.chars[1].perform()
        elapsed = time.time() - started
        self.assertLess(elapsed, 0.5, "微切回切超时应受 QUICKSWAP_RETURN_TIMEOUT 快速放弃，不卡满 3s")
        self.assertTrue(task_fail.chars[0].is_current_char)
        self.assertFalse(task_fail.chars[1].is_current_char)
        self.assertEqual(task_fail._next_switch_allowed_at, 0.0)
        self.assertNotIn(1, task_fail._switch_target_block_until)


if __name__ == "__main__":
    unittest.main(verbosity=2)
