"""自动战斗框架离线测试（不连真实游戏窗口，mock 识别与输入）。

覆盖：配置默认值/注册、角色定位与 buff、freeze 计时、切人投票（入场/buff/优先级/
奶妈锁/辅助链限制）、切换成功/超时/无候选、动作确认（按键被吞）、默认输出轴有界、
AutoCombatTask 主循环（离战/阵亡/停用重置/超时熔断）、热键、角色注册/识别、
自定义队伍包加载校验热重载。
"""

import os
import shutil
import sys
import time
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import cv2

ROOT = Path(__file__).resolve().parents[1]
if ROOT not in sys.path:
    sys.path.insert(0, str(ROOT))

from ok import BaseTask, TaskDisabledException  # noqa: E402

from tasks.combat import char_registry, custom_team  # noqa: E402
from tasks.combat.auto_combat import AutoCombatTask  # noqa: E402
from tasks.combat.base_task import (  # noqa: E402
    DEFAULT_COMBAT_CONFIG,
    DEFAULT_COMBAT_FEATURE_NAMES,
    PLAYER_AMMO_FULL_FEATURE,
    PLAYER_ENERGY_FULL_FEATURE,
    BaseCombatTask,
    CharDeadException,
    NotInCombatException,
)
from tasks.combat.character import (  # noqa: E402
    TEAM_SIZE as CHARACTER_TEAM_SIZE,
    BaseChar,
    CharType,
    SwitchPriority,
)
from tasks.combat.hotkeys import DEFAULT_HOTKEYS  # noqa: E402

FIXTURE_DIR = ROOT / "ok_templates"


class CharA(BaseChar):
    def do_perform(self):
        self.task.perform_events.append(self.name)
        hook = getattr(self.task, "on_perform", None)
        if hook:
            hook(self)


class CharB(BaseChar):
    pass


class CharC(BaseChar):
    pass


class CharD(BaseChar):
    pass


class PlainChar(BaseChar):
    pass


class FakeExecutor:
    def __init__(self):
        self.removed = []

    def remove_onetime_task(self, task):
        self.removed.append(task)

    def _wake_executor(self):
        pass


class FakeTaskMixin:
    """只实现战斗框架会调用的 task 接口，替代真实 ok-script 运行时。"""

    def _setup_fake(self, config=None, team_index=0, team_count=4):
        self.config = dict(DEFAULT_COMBAT_CONFIG)
        if config:
            self.config.update(config)
        self.logs = []
        self.keys = []
        self.key_holds = []
        self.clicks = []
        self.events = []
        self.next_frames = 0
        self.team_index = team_index
        self.team_count = team_count
        self.team_visible = True
        self.combat = True
        self.combat_checks = 0
        self.gauge = 0.0
        self.action_state = {}
        self.action_effects = {"skill": True, "ultimate": True, "extra": True}
        self.pressed_actions = []
        self.press_switch_effect = True
        self.templates = {}
        self.features_present = set()
        self.global_hotkeys = None
        self.perform_events = []
        self.on_perform = None

    # ---------------- 日志 ----------------
    def log_info(self, message, *args, **kwargs):
        self.logs.append(("info", str(message)))

    def log_debug(self, message, *args, **kwargs):
        self.logs.append(("debug", str(message)))

    def log_warning(self, message, *args, **kwargs):
        self.logs.append(("warning", str(message)))

    def log_error(self, message, *args, **kwargs):
        self.logs.append(("error", str(message)))

    def has_log(self, level, fragment):
        return any(lvl == level and fragment in text for lvl, text in self.logs)

    # ---------------- 输入/时间 ----------------
    def sleep(self, timeout):
        time.sleep(min(max(float(timeout), 0.0), 0.002))

    def next_frame(self):
        self.next_frames += 1

    def click(self, *args, **kwargs):
        self.clicks.append(("click", kwargs.get("key", "left")))

    def send_key(self, key, *args, **kwargs):
        self.keys.append(key)
        down_time = kwargs.get("down_time", args[0] if args else None)
        self.key_holds.append((key, down_time))

    def mouse_down(self, *args, **kwargs):
        self.events.append("mouse_down")

    def mouse_up(self, *args, **kwargs):
        self.events.append("mouse_up")

    # ---------------- 读屏 ----------------
    def in_combat(self):
        self.combat_checks += 1
        return self.combat

    def get_team_state(self):
        if not self.team_visible:
            return False, -1, 0
        return True, self.team_index, self.team_count

    def char_box(self, index):
        return f"box{index}"

    def get_switch_gauge(self):
        return self.gauge

    def action_available(self, action, char=None):
        return bool(self.action_state.get(action, False))

    def send_action_key(self, action, char=None):
        self.pressed_actions.append(action)
        if self.action_effects.get(action, True):
            self.action_state[action] = False
        return True

    def press_switch(self, index):
        self.events.append(("switch", index))
        if self.press_switch_effect:
            self.team_index = index
            return True
        return False

    def find_one(self, name, box=None, threshold=0.7, **kwargs):
        if box is not None and self.templates.get(box) == name:
            return SimpleNamespace(name=name, confidence=0.99)
        if name in self.features_present:
            return SimpleNamespace(name=name, confidence=0.99)
        return None

    def find_best_match_in_box(self, box, to_find, threshold=0.6):
        name = self.templates.get(box)
        if name in to_find:
            return SimpleNamespace(name=name, confidence=0.99)
        return None

    def get_global_config(self, name):
        if name == "Combat Hotkey" and self.global_hotkeys is not None:
            return dict(self.global_hotkeys)
        return None


class FakeCombatTask(FakeTaskMixin, BaseCombatTask):
    def __init__(self, config=None, team_index=0, team_count=4):
        self._setup_fake(config=config, team_index=team_index, team_count=team_count)
        self._init_combat_state()
        self.name = "FakeCombatTask"


class FakeCombatHotkeyTask(FakeCombatTask):
    """走 BaseCombatTask 真实热键分发（右键→click key=right，Shift→send_key）。"""

    def send_action_key(self, action, char=None):
        return BaseCombatTask.send_action_key(self, action, char)


class FakeAutoCombatTask(FakeTaskMixin, AutoCombatTask):
    def __init__(self, config=None, team_index=0, team_count=4):
        self._setup_fake(config=config, team_index=team_index, team_count=team_count)
        self._init_combat_state()
        self._reset_combat_on_run = False
        self.default_config = dict(DEFAULT_COMBAT_CONFIG)
        self.trigger_interval = AutoCombatTask.TRIGGER_INTERVAL
        self.name = "自动战斗"
        self._enabled = True
        self._executor = FakeExecutor()


def make_temp_dir():
    path = Path(__file__).resolve().parent / f"_combat_tmp_{os.getpid()}_{uuid.uuid4().hex[:8]}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def build_team(task, classes=(CharA, CharB, CharC), current_index=0):
    chars = []
    for index, cls in enumerate(classes):
        char_type = CharType.HEALER if cls is CharC else (CharType.SUB_DPS if cls is CharB else CharType.MAIN_DPS)
        chars.append(cls(task, index, char_name=f"char_{index}", char_type=char_type))
    chars[current_index].is_current_char = True
    task.chars = chars
    task.team_index = current_index
    return chars


class DefaultsTest(unittest.TestCase):
    def test_auto_combat_init_defaults(self):
        def fake_base_init(self, *args, **kwargs):
            self.default_config = {}
            self.config = {}
            self.config_description = {}
            self.info = {}
            self._enabled = False
            self.name = ""
            self.description = ""
            self.logger = mock.Mock()

        with mock.patch.object(BaseTask, "__init__", fake_base_init):
            task = AutoCombatTask()
        self.assertEqual(AutoCombatTask.TRIGGER_INTERVAL, 0.1)
        self.assertEqual(task.trigger_interval, 0.1)
        self.assertFalse(task.default_config["_enabled"])
        # 配置直接带 _enabled=true 启动（不走 disable()）时 run() 也必须能读到该标志
        self.assertFalse(task._reset_combat_on_run)
        for key in ("Combat Features", "Combat Feature Threshold", "Ammo Full Feature",
                    "Energy Full Feature", "Max Combat Seconds", "Use Ultimate",
                    "Switch to Healer before and after Combat"):
            self.assertIn(key, task.default_config)
            self.assertIn(key, task.config_description)
        self.assertEqual(
            task.default_config["Combat Features"], ",".join(DEFAULT_COMBAT_FEATURE_NAMES)
        )
        self.assertEqual(task.default_config["Ammo Full Feature"], PLAYER_AMMO_FULL_FEATURE)
        self.assertEqual(task.default_config["Energy Full Feature"], PLAYER_ENERGY_FULL_FEATURE)
        self.assertTrue(task.default_config["Combat Features"])
        self.assertEqual(task.default_config["Max Combat Seconds"], 600)

    def test_config_registers_trigger_and_hotkeys(self):
        source = (ROOT / "config.py").read_text(encoding="utf-8")
        self.assertIn('"tasks.combat.auto_combat", "AutoCombatTask"', source)
        self.assertIn("make_combat_hotkey_option()", source)

    def test_team_size_four_and_confirmed_hotkey_defaults(self):
        self.assertEqual(CHARACTER_TEAM_SIZE, 4)
        self.assertEqual(char_registry.TEAM_SIZE, 4)
        self.assertEqual(custom_team.TEAM_SIZE, 4)
        self.assertEqual(DEFAULT_HOTKEYS["Skill Key"], "e")
        self.assertEqual(DEFAULT_HOTKEYS["Ultimate Key"], "q")
        self.assertEqual(DEFAULT_HOTKEYS["Execute Key"], "f")
        self.assertEqual(DEFAULT_HOTKEYS["Dodge Key"], "lshift")
        self.assertEqual(DEFAULT_HOTKEYS["Parry Key"], "right")
        self.assertEqual(DEFAULT_HOTKEYS["Lock Key"], "middle")
        self.assertEqual(DEFAULT_HOTKEYS["Switch Keys"], "1,2,3,4")
        task = FakeCombatTask()
        self.assertEqual(len(task.chars), 4)
        self.assertEqual(len(DEFAULT_COMBAT_FEATURE_NAMES), 4)


class CharacterTest(unittest.TestCase):
    def test_roles_buff_and_reset(self):
        task = FakeCombatTask()
        main = CharA(task, 0, char_name="char_a", char_type=CharType.MAIN_DPS)
        sub = CharB(task, 1, char_name="char_b", char_type=CharType.SUB_DPS)
        healer = CharC(task, 2, char_name="char_c", char_type=CharType.HEALER, buff_time=30)
        extra = CharD(task, 3, char_name="char_d", char_type=CharType.MAIN_DPS)
        task.chars = [main, sub, healer, extra]

        self.assertEqual(main.buff_time, 14.0)
        self.assertEqual(sub.buff_time, 14.0)
        self.assertEqual(healer.buff_time, 30.0)
        self.assertTrue(main.is_main_dps and sub.is_sub_dps and healer.is_healer)
        self.assertFalse(main.has_buff())

        main.last_buff_time = time.time()
        self.assertTrue(main.has_buff())
        main.last_buff_time = time.time() - 30
        self.assertFalse(main.has_buff())

        main.has_intro = True
        sub.last_buff_time = time.time()
        healer.last_buff_time = time.time()
        self.assertFalse(main.has_all_buff())  # 4 人队还差一名队友的 buff
        extra.last_buff_time = time.time()
        self.assertTrue(main.has_all_buff())
        sub.last_buff_time = time.time() - 30
        self.assertFalse(main.has_all_buff())

        main.has_intro = True
        main.current_gauge = 0.5
        main.last_full_gauge_switch_time = 123.0
        main.reset_state()
        self.assertFalse(main.has_intro)
        self.assertEqual(main.current_gauge, 0.0)
        self.assertEqual(main.last_full_gauge_switch_time, -1.0)

        main.set_char_type(CharType.SUB_DPS)
        self.assertEqual(main.buff_time, 14.0)
        healer.set_buff_time(None)
        self.assertEqual(healer.buff_time, 28.0)

    def test_freeze_aware_clock(self):
        task = FakeCombatTask()
        start = time.time() - 0.5
        task.add_freeze_duration(time.time() - 0.35, 0.25, freeze_time=0.1)
        raw = time.time() - start
        elapsed = task.time_elapsed_accounting_for_freeze(start)
        self.assertAlmostEqual(raw - elapsed, 0.15, delta=0.06)

        task2 = FakeCombatTask()
        start2 = time.time() - 0.5
        task2.add_freeze_duration(time.time() - 0.35, 0.25, -100)
        raw2 = time.time() - start2
        self.assertAlmostEqual(raw2 - task2.time_elapsed_accounting_for_freeze(start2), 0.0, delta=0.06)
        intro = task2.time_elapsed_accounting_for_freeze(start2, intro_motion_freeze=True)
        self.assertAlmostEqual(raw2 - intro, 0.25, delta=0.06)
        self.assertEqual(task.time_elapsed_accounting_for_freeze(-1), 10000.0)

        task3 = FakeCombatTask()
        task3.add_freeze_duration(time.time(), 0.05, 0.1)
        self.assertEqual(task3.freeze_durations, [])


class SwitchVotingTest(unittest.TestCase):
    def setUp(self):
        self.task = FakeCombatTask()
        self.main, self.sub, self.healer = build_team(self.task, current_index=0)

    def _buffed(self, char):
        char.last_buff_time = time.time()

    def test_intro_prefers_unbuffed_support_healer_first(self):
        self.main.is_current_char = True
        target = self.task._choose_switch_target(self.main, has_intro=True)
        self.assertIs(target, self.healer)
        self._buffed(self.healer)
        target = self.task._choose_switch_target(self.main, has_intro=True)
        self.assertIs(target, self.sub)
        self._buffed(self.sub)
        target = self.task._choose_switch_target(self.main, has_intro=True)
        self.assertIs(target, self.sub)  # 只剩辅助可选，主 C 当前不选自己

    def test_non_intro_lowest_buff_remaining_then_return_main(self):
        self.healer.last_buff_time = time.time() - 20  # 28-20=8s
        self.sub.last_buff_time = time.time() - 10  # 14-10=4s
        target = self.task._choose_switch_target(self.main, has_intro=False)
        self.assertIs(target, self.sub)
        target = self.task._choose_switch_target(self.sub, has_intro=False)
        self.assertIs(target, self.main)
        target = self.task._choose_switch_target(self.healer, has_intro=False)
        self.assertIs(target, self.main)

    def test_priority_must_and_no(self):
        self.sub.get_switch_priority = lambda **kwargs: SwitchPriority.MUST
        self.assertEqual(self.task._choose_switch_target(self.main, has_intro=True), self.sub)
        self.healer.get_switch_priority = lambda **kwargs: SwitchPriority.NO
        self.assertIs(self.task._choose_switch_target(self.main, has_intro=True), self.sub)

        self.sub.get_switch_priority = lambda **kwargs: SwitchPriority.NO
        self.assertIs(self.task._choose_switch_target(self.main, has_intro=True), self.main)

    def test_healer_lockout_blocks_then_falls_back(self):
        self.healer.last_full_gauge_switch_time = time.time()
        self.sub.get_switch_priority = lambda **kwargs: SwitchPriority.NO
        self.assertTrue(self.healer.healer_full_gauge_switch_locked())
        # 只剩被锁的奶妈时兜底仍会选她
        self.assertIs(self.task._choose_switch_target(self.main, has_intro=False), self.healer)
        # 当前是奶妈且没入场时不选被锁的自己人（无候选 -> 保持当前）
        self.task.support_chain_without_intro = 0
        self.main.get_switch_priority = lambda **kwargs: SwitchPriority.NO
        self.sub.get_switch_priority = lambda **kwargs: SwitchPriority.NO
        self.assertIs(self.task._choose_switch_target(self.healer, has_intro=False), self.healer)

    def test_support_chain_limit_returns_to_main(self):
        self.sub.is_current_char = True
        self.main.is_current_char = False
        self.task._record_switch_chain(self.healer, self.sub, has_intro=False)
        self.assertEqual(self.task.support_chain_without_intro, 1)
        self.assertTrue(self.task._support_chain_limit_reached(self.sub))
        target = self.task._choose_switch_target(self.sub, has_intro=False)
        self.assertIs(target, self.main)
        self.task._record_switch_chain(self.sub, self.main, has_intro=False)
        self.assertEqual(self.task.support_chain_without_intro, 0)


class SwitchExecutionTest(unittest.TestCase):
    def test_switch_next_char_with_full_gauge_intro(self):
        task = FakeCombatTask()
        main, sub, healer, extra = build_team(
            task, classes=(CharA, CharB, CharC, CharD), current_index=0
        )
        task.gauge = 1.0
        calls = []
        ok = task.switch_next_char(main, post_action=lambda target, intro: calls.append((target, intro)))
        self.assertTrue(ok)
        self.assertIs(task.get_current_char(), healer)
        self.assertFalse(main.is_current_char)
        self.assertTrue(healer.is_current_char)
        self.assertTrue(healer.has_intro)
        self.assertFalse(main.has_intro)
        self.assertGreater(healer.last_switch_in_time, 0)
        self.assertGreater(main.last_buff_time, 0)
        self.assertEqual(task.team_index, healer.index)
        self.assertIn(("switch", healer.index), task.events)
        self.assertEqual(calls, [(healer, True)])
        self.assertTrue(any(item[2] == -100 for item in task.freeze_durations))
        self.assertEqual(len(task.chars), 4)
        self.assertFalse(extra.is_current_char)

    def test_switch_to_char_without_full_gauge_no_buff(self):
        task = FakeCombatTask()
        main, sub, healer = build_team(task, current_index=0)
        calls = []
        ok = task.switch_to_char(main, healer, post_action=lambda t, i: calls.append((t, i)))
        self.assertTrue(ok)
        self.assertIs(task.get_current_char(), healer)
        self.assertFalse(healer.has_intro)
        self.assertEqual(main.last_buff_time, -1.0)
        self.assertEqual(calls, [(healer, False)])

    def test_no_candidate_does_normal_attack_and_returns_false(self):
        task = FakeCombatTask()
        main = CharA(task, 0, char_name="char_a")
        main.is_current_char = True
        task.chars = [main, None, None]
        self.assertFalse(task.switch_next_char(main))
        self.assertTrue(task.clicks)
        self.assertTrue(task.has_log("warning", "找不到可切换角色"))

    def test_switch_timeout_raises_not_in_combat(self):
        task = FakeCombatTask()
        main, sub, healer = build_team(task, current_index=0)
        task.press_switch_effect = False
        task.switch_time_out = 0.12
        task.switch_char_time_out = 0.12
        started = time.time()
        with self.assertRaises(NotInCombatException):
            task.switch_to_char(main, healer)
        self.assertLess(time.time() - started, 1.0)
        self.assertTrue(task.has_log("warning", "切换角色超时"))

    def test_not_in_combat_during_switch_raises_before_pressing(self):
        task = FakeCombatTask()
        main, sub, healer = build_team(task, current_index=0)
        task.combat = False
        with self.assertRaises(NotInCombatException):
            task.switch_to_char(main, healer)
        self.assertEqual([e for e in task.events if isinstance(e, tuple)], [])

    def test_switch_healer(self):
        task = FakeCombatTask()
        main, sub, healer = build_team(task, current_index=0)
        self.assertTrue(task.switch_healer())
        self.assertIs(task.get_current_char(), healer)
        task2 = FakeCombatTask(config={"Switch to Healer before and after Combat": False})
        main2, sub2, healer2 = build_team(task2, current_index=0)
        self.assertFalse(task2.switch_healer())
        self.assertIs(task2.get_current_char(), main2)
        task3 = FakeCombatTask()
        _, _, healer3 = build_team(task3, current_index=2)
        self.assertFalse(task3.switch_healer())


class BaseCharacterActionTest(unittest.TestCase):
    def test_action_confirm_and_swallowed_press(self):
        task = FakeCombatTask()
        char = PlainChar(task, 0, char_name="p")
        char.is_current_char = True
        task.chars = [char, None, None]

        task.action_state = {"skill": True, "ultimate": True}
        self.assertTrue(char.click_ultimate())
        self.assertEqual(task.pressed_actions[-1], "ultimate")
        self.assertFalse(char.click_ultimate())

        task.config["Use Ultimate"] = False
        task.action_state["ultimate"] = True
        self.assertFalse(char.click_ultimate())
        pressed_before = list(task.pressed_actions)
        self.assertEqual(task.pressed_actions, pressed_before)

        task.config["Use Ultimate"] = True
        task.action_state = {"skill": True}
        task.action_effects["skill"] = False  # 故意失败开关：按键被吞，技能仍显示可用
        started = time.time()
        self.assertFalse(char.click_skill(time_out=0.15))
        self.assertLess(time.time() - started, 0.8)
        self.assertGreaterEqual(task.pressed_actions.count("skill"), 2)

        task.action_effects["skill"] = True
        task.action_state["skill"] = True
        self.assertTrue(char.click_skill(time_out=0.5))

        task.action_state["extra"] = True
        self.assertTrue(char.click_extra(time_out=0))
        self.assertTrue(task.pressed_actions[-1] == "extra")

    def test_default_rotation_bounded_and_switches(self):
        task = FakeCombatTask()
        main, sub, healer = build_team(task, current_index=0)
        plain = PlainChar(task, 0, char_name="plain", char_type=CharType.MAIN_DPS)
        plain.is_current_char = True
        plain.perform_window = 0.22
        sub.is_current_char = False
        main.is_current_char = False
        task.chars = [plain, sub, healer]
        task.team_index = 0
        task.action_state = {"skill": True, "ultimate": False}
        started = time.time()
        plain.perform()
        self.assertLess(time.time() - started, 1.5)
        self.assertEqual(task.pressed_actions[0], "skill")
        self.assertTrue(task.clicks)
        self.assertTrue(any(isinstance(e, tuple) and e[0] == "switch" for e in task.events))
        self.assertIs(task.get_current_char(), sub)

    def test_normal_attack_heavy_dodge_utilities(self):
        task = FakeCombatTask()
        char = PlainChar(task, 0, char_name="p")
        task.chars = [char, None, None]
        char.continues_normal_attack(0.05, interval=0.01)
        self.assertGreaterEqual(len(task.clicks), 2)
        task.clicks.clear()
        self.assertTrue(char.continues_click_until(lambda: len(task.clicks) >= 2, time_out=0.5, interval=0.005))
        self.assertGreaterEqual(len(task.clicks), 2)
        self.assertFalse(char.continues_click_until(lambda: False, time_out=0))
        char.heavy_attack(0.01)
        self.assertIn("mouse_down", task.events)
        self.assertIn("mouse_up", task.events)
        task.action_effects["dodge"] = True
        self.assertTrue(char.dodge())
        self.assertEqual(task.pressed_actions[-1], "dodge")
        task.action_effects["parry"] = True
        self.assertTrue(char.parry())
        self.assertEqual(task.pressed_actions[-1], "parry")
        gauge_calls = []
        task.get_switch_gauge = lambda: gauge_calls.append(1) or 0.5
        self.assertFalse(char.is_switch_gauge_full())
        task.get_switch_gauge = lambda: 0.995
        self.assertTrue(char.is_switch_gauge_full())

    def test_hold_skill_and_execute(self):
        task = FakeCombatHotkeyTask()
        char = PlainChar(task, 0, char_name="p")
        char.is_current_char = True
        task.chars = [char, None, None, None]

        # 技能不可用：与 click_skill 一致，不发键
        task.action_state["skill"] = False
        self.assertFalse(char.hold_skill(0.2))
        self.assertEqual(task.keys, [])
        self.assertEqual(task.key_holds, [])

        # 技能可用：发送 E 并记录按住时长；execute 走真实热键映射发送 F
        task.action_state["skill"] = True
        self.assertTrue(char.hold_skill(0.25))
        self.assertEqual(task.key_holds[-1], ("e", 0.25))
        self.assertTrue(char.execute())
        self.assertEqual(task.keys[-1], "f")

        # 缺 skill / execute 配置：不发键、返回 False 并告警
        task2 = FakeCombatHotkeyTask()
        task2.key_config = {"Ultimate Key": "q"}
        task2.action_state["skill"] = True
        char2 = PlainChar(task2, 0, char_name="p2")
        task2.chars = [char2, None, None, None]
        self.assertFalse(char2.execute())
        self.assertTrue(task2.has_log("warning", "execute"))
        self.assertFalse(char2.hold_skill(0.1))
        self.assertTrue(task2.has_log("warning", "skill"))
        self.assertEqual(task2.keys, [])

        # 自定义 Skill Key：长按走自定义键
        task3 = FakeCombatHotkeyTask()
        task3.global_hotkeys = {"Skill Key": "g"}
        task3.key_config = None
        task3.action_state["skill"] = True
        char3 = PlainChar(task3, 0, char_name="p3")
        task3.chars = [char3, None, None, None]
        self.assertTrue(char3.hold_skill(0.3))
        self.assertEqual(task3.key_holds[-1], ("g", 0.3))


class HotkeyTest(unittest.TestCase):
    def test_default_and_custom_hotkeys(self):
        task = FakeCombatTask()
        self.assertEqual(task.load_hotkey(), DEFAULT_HOTKEYS)
        self.assertEqual(task.get_action_key("skill"), "e")
        self.assertEqual(task.get_action_key("ultimate"), "q")
        self.assertEqual(task.get_action_key("execute"), "f")
        self.assertEqual(task.get_action_key("dodge"), "lshift")
        self.assertEqual(task.get_action_key("parry"), "right")
        self.assertEqual(task.get_switch_key(0), "1")
        self.assertEqual(task.get_switch_key(1), "2")
        self.assertEqual(task.get_switch_key(3), "4")
        self.assertIsNone(task.get_switch_key(4))
        self.assertIsNone(task.get_action_key("unknown"))
        self.assertTrue(BaseCombatTask.send_action_key(task, "skill"))
        self.assertEqual(task.keys[-1], "e")
        self.assertTrue(BaseCombatTask.press_switch(task, 2))
        self.assertEqual(task.keys[-1], "3")
        self.assertTrue(BaseCombatTask.press_switch(task, 3))
        self.assertEqual(task.keys[-1], "4")
        keys_before = len(task.keys)
        self.assertTrue(BaseCombatTask.send_action_key(task, "parry"))
        self.assertEqual(task.clicks[-1], ("click", "right"))
        self.assertEqual(len(task.keys), keys_before)  # 右键走鼠标 click，不发键盘 right
        self.assertTrue(BaseCombatTask.send_action_key(task, "dodge"))
        self.assertEqual(task.keys[-1], "lshift")
        self.assertTrue(BaseCombatTask.send_action_key(task, "execute"))
        self.assertEqual(task.keys[-1], "f")

        task.global_hotkeys = {"Skill Key": "k", "Switch Keys": "z,x,c,v", "Extra Key": ""}
        task.key_config = None
        self.assertEqual(task.get_action_key("skill"), "k")
        self.assertEqual(task.get_switch_key(2), "c")
        # 显式空值视为未配置，合并时保留默认值
        self.assertEqual(task.get_action_key("extra"), "r")
        self.assertEqual(task.get_action_key("execute"), "f")
        self.assertIsNone(task.get_switch_key(5))
        self.assertFalse(BaseCombatTask.press_switch(task, 5))

        task.global_hotkeys = {"Execute Key": "g"}
        task.key_config = None
        self.assertEqual(task.get_action_key("execute"), "g")
        self.assertTrue(BaseCombatTask.send_action_key(task, "execute"))
        self.assertEqual(task.keys[-1], "g")

        task.key_config = {"Skill Key": "k"}
        self.assertIsNone(task.get_action_key("extra"))
        self.assertFalse(BaseCombatTask.send_action_key(task, "extra"))
        self.assertIsNone(task.get_action_key("execute"))
        keys_before = len(task.keys)
        self.assertFalse(BaseCombatTask.send_action_key(task, "execute"))
        self.assertEqual(len(task.keys), keys_before)


class RegistryAndLoadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_temp_dir()
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        char_registry.clear_characters()
        custom_team.clear_team_char_cache()
        char_registry.register_character(CharA, "char_a", CharType.MAIN_DPS)
        char_registry.register_character(CharB, "char_b", CharType.SUB_DPS, buff_time=20)
        char_registry.register_character(CharC, ("char_c", "char_c_alt"), CharType.HEALER)
        char_registry.register_character(CharD, "char_d", CharType.MAIN_DPS)

    def tearDown(self):
        char_registry.clear_characters()
        custom_team.clear_team_char_cache()

    def test_register_and_load_chars(self):
        task = FakeCombatTask(team_index=1)
        task.custom_team_root = self.tmp
        task.templates = {"box0": "char_a", "box1": "char_b", "box2": "char_c_alt", "box3": "char_d"}
        self.assertTrue(task.load_chars())
        self.assertIsInstance(task.chars[0], CharA)
        self.assertIsInstance(task.chars[1], CharB)
        self.assertIsInstance(task.chars[2], CharC)
        self.assertIsInstance(task.chars[3], CharD)
        self.assertEqual(task.chars[2].char_name, "char_c")  # canonical name
        self.assertEqual(task.chars[1].buff_time, 20.0)
        self.assertTrue(task.chars[1].is_current_char)
        self.assertFalse(task.chars[0].is_current_char)
        self.assertTrue(task.has_log("info", "加载队伍角色"))
        first_char = task.chars[0]
        self.assertTrue(task.load_chars())
        self.assertIs(task.chars[0], first_char)
        self.assertIs(task.get_current_char(), task.chars[1])

    def test_unknown_char_fallback(self):
        task = FakeCombatTask()
        task.templates = {"box0": "char_unknown"}
        char = char_registry.get_char_by_pos(task, "box0", 0, None)
        self.assertIs(type(char), BaseChar)
        self.assertIsNone(char.char_name)
        self.assertTrue(task.has_log("info", "could not find char 0"))
        old = CharA(task, 0, char_name="char_a")
        self.assertIs(char_registry.get_char_by_pos(task, "box0", 0, old), old)

    def test_register_validation_and_unregister(self):
        with self.assertRaises(ValueError):
            char_registry.register_character(PlainChar, [])
        with self.assertRaises(ValueError):
            char_registry.register_character("not-a-class", "x")
        self.assertIn("char_c_alt", char_registry.character_names())
        char_registry.unregister_character(CharC)
        self.assertNotIn("char_c", char_registry.character_names())
        self.assertNotIn("char_c_alt", char_registry.character_names())

    def test_load_chars_requires_team_state(self):
        task = FakeCombatTask()
        task.team_visible = False
        self.assertFalse(task.load_chars())
        self.assertEqual(task.chars, [None, None, None, None])

    def test_custom_team_loader_validation_and_hot_reload(self):
        team = custom_team.normalize_team([CharD, CharC, CharA, CharB])
        self.assertEqual(team, ("CharA", "CharB", "CharC", "CharD"))
        self.assertEqual(custom_team.get_team_key(team), "CharA__CharB__CharC__CharD")
        with self.assertRaises(ValueError):
            custom_team.normalize_team(["CharA", "CharB", "CharC"])
        with self.assertRaises(ValueError):
            custom_team.normalize_team(["CharA", "CharA", "CharB", "CharC"])

        folder = custom_team.create_custom_team(team, root=self.tmp)
        self.assertTrue((folder / "team.json").is_file())
        for name in team:
            self.assertTrue((folder / f"{name}.py").is_file())
        self.assertEqual(custom_team.list_custom_teams(root=self.tmp), [team])
        with self.assertRaises(ValueError):
            custom_team.create_custom_team(team, root=self.tmp)

        # 与内置源码一致的副本不启用自定义类
        self.assertIs(custom_team.load_team_char_class(CharA, team, root=self.tmp), CharA)

        custom_v1 = (
            "from tasks.combat.character import BaseChar\n"
            "class CharA(BaseChar):\n"
            "    MARKER = 'custom-v1'\n"
        )
        custom_team.save_team_char_code(team, CharA, custom_v1, root=self.tmp)
        cls_v1 = custom_team.load_team_char_class(CharA, team, root=self.tmp)
        self.assertIsNot(cls_v1, CharA)
        self.assertTrue(issubclass(cls_v1, BaseChar))
        self.assertEqual(getattr(cls_v1, "MARKER", None), "custom-v1")
        self.assertIs(custom_team.load_team_char_class(CharA, team, root=self.tmp), cls_v1)

        custom_v2 = (
            "from tasks.combat.character import BaseChar\n"
            "class CharA(BaseChar):\n"
            "    MARKER = 'custom-v2-reloaded'\n"
        )
        (folder / "CharA.py").write_text(custom_v2, encoding="utf-8")
        cls_v2 = custom_team.load_team_char_class(CharA, team, root=self.tmp)
        self.assertIsNot(cls_v2, cls_v1)
        self.assertEqual(getattr(cls_v2, "MARKER", None), "custom-v2-reloaded")

        # 保存非法代码：语法错误/类名不对/不继承 BaseChar 都拒绝且旧文件不变
        before = (folder / "CharA.py").read_text(encoding="utf-8")
        for bad in (
            "class CharA(BaseChar):\n    pass\n",  # 缺 import -> 运行时 NameError
            "def broken(:\n",
            "class Other(BaseChar):\n    pass\n",
            "class CharA(object):\n    pass\n",
        ):
            with self.assertRaises((ValueError, RuntimeError)):
                custom_team.save_team_char_code(team, CharA, bad, root=self.tmp)
            self.assertEqual((folder / "CharA.py").read_text(encoding="utf-8"), before)
        self.assertEqual(
            getattr(custom_team.load_team_char_class(CharA, team, root=self.tmp), "MARKER", None),
            "custom-v2-reloaded",
        )

        task = FakeCombatTask(team_index=0)
        task.custom_team_root = self.tmp
        task.templates = {"box0": "char_a", "box1": "char_b", "box2": "char_c", "box3": "char_d"}
        self.assertTrue(task.load_chars())
        self.assertEqual(getattr(type(task.chars[0]), "MARKER", None), "custom-v2-reloaded")
        self.assertTrue(task.chars[0].is_current_char)
        self.assertIsInstance(task.chars[1], CharB)
        self.assertIsInstance(task.chars[2], CharC)
        self.assertIsInstance(task.chars[3], CharD)

        # 不完整队伍不应用自定义类
        partial = [
            CharA(task, 0, char_name="char_a"),
            CharB(task, 1, char_name="char_b"),
            CharC(task, 2, char_name="char_c"),
            None,
        ]
        self.assertIs(char_registry.apply_team_char_classes(task, partial, root=self.tmp), partial)
        self.assertIs(type(partial[0]), CharA)


class CombatLoopTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_temp_dir()
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        char_registry.clear_characters()
        custom_team.clear_team_char_cache()
        char_registry.register_character(CharA, "char_a", CharType.MAIN_DPS)
        char_registry.register_character(CharB, "char_b", CharType.SUB_DPS)
        char_registry.register_character(CharC, "char_c", CharType.HEALER)
        char_registry.register_character(CharD, "char_d", CharType.MAIN_DPS)

    def tearDown(self):
        char_registry.clear_characters()
        custom_team.clear_team_char_cache()

    def _make_task(self, config=None):
        task = FakeAutoCombatTask(config=config)
        task.custom_team_root = self.tmp
        task.templates = {"box0": "char_a", "box1": "char_b", "box2": "char_c", "box3": "char_d"}
        return task

    def test_run_auto_combat_ends_and_resets(self):
        task = self._make_task(config={"Switch to Healer before and after Combat": False})
        calls = []

        def on_perform(char):
            calls.append(char.name)
            task.combat = False

        task.on_perform = on_perform
        self.assertTrue(task.run_auto_combat())
        self.assertEqual(calls, ["CharA"])
        self.assertFalse(task.in_combat())
        # 战斗结束后保留已加载角色直到下一轮触发器（避免离战首帧反复重认角色）
        self.assertTrue(all(char is not None for char in task.chars))
        # 下一轮触发器检测到不在战斗 -> 清空本轮角色
        self.assertFalse(task.run_auto_combat())
        self.assertEqual(task.chars, [None, None, None, None])

    def test_run_auto_combat_not_in_combat_returns_false(self):
        task = self._make_task()
        task.combat = False
        self.assertFalse(task.run_auto_combat())
        self.assertEqual(task.perform_events, [])
        self.assertEqual(task.chars, [None, None, None, None])

    def test_run_auto_combat_requires_team(self):
        task = self._make_task()
        task.team_visible = False
        self.assertFalse(task.run_auto_combat())
        self.assertTrue(task.has_log("warning", "未能识别队伍"))
        self.assertEqual(task.perform_events, [])

    def test_run_auto_combat_char_dead(self):
        task = self._make_task(config={"Switch to Healer before and after Combat": False})

        def on_perform(char):
            raise CharDeadException("dead")

        task.on_perform = on_perform
        self.assertTrue(task.run_auto_combat())
        self.assertTrue(task.has_log("error", "角色阵亡"))
        task.combat = False
        self.assertFalse(task.run_auto_combat())
        self.assertEqual(task.chars, [None, None, None, None])

    def test_run_auto_combat_max_seconds(self):
        task = self._make_task(config={
            "Max Combat Seconds": 0.05,
            "Switch to Healer before and after Combat": False,
        })
        count = []

        def on_perform(char):
            count.append(1)
            time.sleep(0.01)

        task.on_perform = on_perform
        self.assertTrue(task.run_auto_combat())
        self.assertGreaterEqual(len(count), 1)
        self.assertLessEqual(len(count), 20)
        self.assertTrue(task.has_log("warning", "上限"))

    def test_run_handles_task_disabled_and_disable_reset(self):
        task = self._make_task(config={"Switch to Healer before and after Combat": False})

        def on_perform(char):
            raise TaskDisabledException("stop")

        task.on_perform = on_perform
        with self.assertRaises(TaskDisabledException):
            task.run()
        self.assertEqual(task.chars, [None, None, None, None])
        self.assertFalse(task._reset_combat_on_run)

        task.on_perform = None
        task.combat = False
        task.disable()
        self.assertTrue(task._reset_combat_on_run)
        self.assertFalse(task.config["_enabled"])
        self.assertFalse(task.run())
        self.assertFalse(task._reset_combat_on_run)
        self.assertEqual(task.chars, [None, None, None, None])

    def test_in_combat_unconfigured_and_feature_threshold(self):
        task = FakeCombatTask()
        # 默认 Combat Features 为取证模板名；FakeTask 没有命中任何模板 -> False 且不告警
        self.assertFalse(BaseCombatTask.in_combat(task))
        self.assertFalse(task.has_log("warning", "Combat Features"))

        task.config["Combat Features"] = ""
        self.assertFalse(BaseCombatTask.in_combat(task))
        self.assertTrue(task.has_log("warning", "Combat Features"))
        BaseCombatTask.in_combat(task)
        self.assertEqual(sum(1 for lvl, text in task.logs if "Combat Features" in text), 1)

        task.config["Combat Features"] = "enemy_hp, enemy_lock"
        task.config["Combat Feature Threshold"] = "0.75"
        self.assertFalse(BaseCombatTask.in_combat(task))
        task.features_present = {"enemy_lock"}
        self.assertTrue(BaseCombatTask.in_combat(task))
        self.assertTrue(task._in_combat)

    def test_is_player_ammo_full_feature_and_config(self):
        task = FakeCombatTask()
        # 默认用实机满弹药模板名；FakeTask 没命中模板 -> False（不会把未知画面当满弹）
        self.assertFalse(task.is_player_ammo_full())
        task.features_present = {PLAYER_AMMO_FULL_FEATURE}
        self.assertTrue(task.is_player_ammo_full())

        # 配置留空 = 不识别满弹（保守 False）
        task.config["Ammo Full Feature"] = ""
        self.assertFalse(task.is_player_ammo_full())

        # 特征名可配置；阈值复用 Combat Feature Threshold
        task.config["Ammo Full Feature"] = "custom_ammo_full"
        task.config["Combat Feature Threshold"] = "0.75"
        task.features_present = {PLAYER_AMMO_FULL_FEATURE}
        self.assertFalse(task.is_player_ammo_full())
        task.features_present = {"custom_ammo_full"}
        with mock.patch.object(
            task, "find_one", return_value=SimpleNamespace(name="custom_ammo_full")
        ) as find_one:
            self.assertTrue(task.is_player_ammo_full())
            find_one.assert_called_once_with("custom_ammo_full", threshold=0.75)

    def test_is_player_energy_full_feature_and_config(self):
        task = FakeCombatTask()
        # 默认用实机满能量条模板名；FakeTask 没命中模板 -> False（不会把未知画面当满能量）
        self.assertFalse(task.is_player_energy_full())
        task.features_present = {PLAYER_ENERGY_FULL_FEATURE}
        self.assertTrue(task.is_player_energy_full())

        # 配置留空 = 不识别满能量（保守 False）
        task.config["Energy Full Feature"] = ""
        self.assertFalse(task.is_player_energy_full())

        # 特征名可配置；阈值复用 Combat Feature Threshold
        task.config["Energy Full Feature"] = "custom_energy_full"
        task.config["Combat Feature Threshold"] = "0.75"
        task.features_present = {PLAYER_ENERGY_FULL_FEATURE}
        self.assertFalse(task.is_player_energy_full())
        task.features_present = {"custom_energy_full"}
        with mock.patch.object(
            task, "find_one", return_value=SimpleNamespace(name="custom_energy_full")
        ) as find_one:
            self.assertTrue(task.is_player_energy_full())
            find_one.assert_called_once_with("custom_energy_full", threshold=0.75)


class FlashActionTest(unittest.TestCase):
    def _frame(self, name):
        image = cv2.imread(str(FIXTURE_DIR / name))
        self.assertIsNotNone(image, f"缺少取证夹具 {name}")
        return image

    def test_react_to_flash_parry_right_click_and_dodge_shift(self):
        task = FakeCombatHotkeyTask()
        self.assertEqual(task.react_to_flash(self._frame("combat_flash_yellow_41s.jpg")), "yellow")
        self.assertEqual(task.clicks[-1], ("click", "right"))
        self.assertEqual(task.keys, [])  # 右键必须走鼠标 click，不能发键盘 right

        task2 = FakeCombatHotkeyTask()
        self.assertEqual(task2.react_to_flash(self._frame("combat_flash_red_41s.jpg")), "red")
        self.assertEqual(task2.keys[-1], "lshift")
        self.assertEqual(task2.clicks, [])

    def test_react_to_flash_ignores_normal_and_handles_spike_history(self):
        task = FakeCombatHotkeyTask()
        self.assertIsNone(task.react_to_flash(self._frame("combat_hud.png")))
        self.assertEqual(task.clicks, [])

        frame = self._frame("combat_flash_yellow_guide.jpg")
        self.assertEqual(task.react_to_flash(frame), "yellow")
        # 同一段闪光（约 3 帧）后续帧被突增过滤抑制，避免重复按键
        self.assertIsNone(task.react_to_flash(frame))
        self.assertEqual(task.clicks, [("click", "right")])
        # 脱战重置后历史清空，可再次识别
        task.reset_combat_state("test reset")
        self.assertEqual(task.react_to_flash(frame), "yellow")
        self.assertEqual(task.clicks, [("click", "right"), ("click", "right")])


if __name__ == "__main__":
    unittest.main(verbosity=2)
