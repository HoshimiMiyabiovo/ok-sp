"""自动战斗框架离线测试（不连真实游戏窗口，mock 识别与输入）。

覆盖：配置默认值/注册、角色定位与 buff、freeze 计时、切人投票（入场/buff/优先级/
奶妈锁/辅助链限制）、切换成功/超时/无候选、动作确认（按键被吞）、默认输出轴有界、
AutoCombatTask 主循环（离战/阵亡/停用重置/超时熔断）、热键、角色注册/识别、
自定义队伍包加载校验热重载。
"""

import os
import sys
import time
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if ROOT not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests import _tmp_dirs  # noqa: E402
from ok import BaseTask, TaskDisabledException  # noqa: E402

from tasks.combat import char_registry, custom_team  # noqa: E402
from tasks.combat.auto_combat import AutoCombatTask  # noqa: E402
from tasks.combat.base_task import (  # noqa: E402
    DEFAULT_COMBAT_CONFIG,
    DEFAULT_COMBAT_FEATURE_NAMES,
    PARTY_SLOT_BOXES,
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
from tasks.combat.party_state import (  # noqa: E402
    downed_slot_indices,
    inspect_slot,
    slot_is_downed,
    slot_is_exhausted,
    slot_portrait_is_gray,
)
from tasks.combat.execute_prompt import (  # noqa: E402
    EXECUTE_PROMPT_FEATURE,
    execute_prompt_ring_present,
)
from tasks.combat.ammo_state import count_bullets  # noqa: E402
from tasks.combat.hud_state import (  # noqa: E402
    ULTIMATE_STATE_COOLDOWN,
    ULTIMATE_STATE_QUENCHED,
    ULTIMATE_STATE_READY,
    inspect_combat_hud,
)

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
        self.key_downs = []
        self.key_ups = []
        self.key_hold_log = []
        self._key_down_at = {}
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

    def send_key_down(self, key, *args, **kwargs):
        self.keys.append(key)
        self.key_downs.append(key)
        self._key_down_at[key] = time.time()

    def send_key_up(self, key, *args, **kwargs):
        self.key_ups.append(key)
        started = self._key_down_at.pop(key, None)
        if started is not None:
            self.key_hold_log.append((key, time.time() - started))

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


class FakeBlindCombatTask(FakeCombatTask):
    """走 BaseCombatTask 真实 action_available/发键（E/Q Assumed Actions 盲发 + 冷却；
    F 处决提示读屏门控），不用 FakeTask 的 action_state 桩，用来验证真实门控与发键。"""

    def action_available(self, action, char=None):
        return BaseCombatTask.action_available(self, action, char)

    def send_action_key(self, action, char=None):
        return BaseCombatTask.send_action_key(self, action, char)

    def hold_action_key(self, action, duration, char=None):
        return BaseCombatTask.hold_action_key(self, action, duration, char)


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


def make_temp_dir(tc=None):
    """建临时目录；传入 TestCase 时自动登记有界重试清理（P2-1，见 tests/_tmp_dirs.py）。"""
    if tc is not None:
        return _tmp_dirs.make_test_tmp_dir(tc, "_combat_tmp_")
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
        for key in ("释放终结技（大招）", "合轴模式", "红黄闪光化解/闪避", "闪光提示音辅助",
                    "战前战后切治疗", "单轮最长战斗（秒）"):
            self.assertIn(key, task.default_config)
            self.assertIn(key, task.config_description)
        for key in task.default_config:
            if not key.startswith("_"):
                self.assertIn(key, task.config_description, f"{key} 缺少 config_description")
        self.assertTrue(task.default_config["释放终结技（大招）"])
        self.assertTrue(task.default_config["合轴模式"])
        self.assertTrue(task.default_config["红黄闪光化解/闪避"])
        self.assertTrue(task.default_config["闪光提示音辅助"])
        self.assertFalse(task.default_config["战前战后切治疗"])
        self.assertEqual(task.default_config["单轮最长战斗（秒）"], 600)
        self.assertTrue(DEFAULT_COMBAT_CONFIG["Quickswap Mode"])
        # 底层特征名/阈值保留在 DEFAULT_COMBAT_CONFIG 常量中，不暴露在 GUI 面板
        self.assertEqual(DEFAULT_COMBAT_CONFIG["Combat Exit Frames"], 12)
        self.assertEqual(DEFAULT_COMBAT_CONFIG["Assumed Actions"], "skill,ultimate")
        self.assertEqual(DEFAULT_COMBAT_CONFIG["Assumed Action Cooldown"], 0.5)
        self.assertEqual(
            DEFAULT_COMBAT_CONFIG["Combat Features"], ",".join(DEFAULT_COMBAT_FEATURE_NAMES)
        )
        self.assertEqual(DEFAULT_COMBAT_CONFIG["Ammo Full Feature"], PLAYER_AMMO_FULL_FEATURE)
        self.assertEqual(DEFAULT_COMBAT_CONFIG["Energy Full Feature"], PLAYER_ENERGY_FULL_FEATURE)
        self.assertEqual(DEFAULT_COMBAT_CONFIG["Execute Prompt Feature"], EXECUTE_PROMPT_FEATURE)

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
        self.assertEqual(len(DEFAULT_COMBAT_FEATURE_NAMES), 5)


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

    def test_four_person_team_cycles_all_subs_before_main(self):
        # 4 人队 = 1 主 C + 3 副 C：三次辅助要都轮到，再回主 C，不能固定跳过 3 号位考狄莱
        task = FakeCombatTask()
        chars = [
            CharA(task, 0, char_name="char_a", char_type=CharType.MAIN_DPS),
            CharB(task, 1, char_name="char_b", char_type=CharType.SUB_DPS),
            CharB(task, 2, char_name="char_c", char_type=CharType.SUB_DPS),
            CharB(task, 3, char_name="char_d", char_type=CharType.SUB_DPS),
        ]
        task.chars = chars
        chars[0].is_current_char = True
        targets = []
        current = chars[0]
        now = time.time()
        for _ in range(5):
            target = task._choose_switch_target(current, has_intro=False)
            targets.append(target.char_name)
            task._record_switch_chain(current, target, has_intro=False)
            now += 1.0
            target.last_switch_in_time = now
            task._char_switch_in_history[target.char_name] = now
            current = target
        self.assertEqual(targets, ["char_b", "char_c", "char_d", "char_a", "char_b"])

    def test_rotation_history_and_chain_survive_state_reset(self):
        task = FakeCombatTask()
        chars = [
            CharA(task, 0, char_name="char_a", char_type=CharType.MAIN_DPS),
            CharB(task, 1, char_name="char_b", char_type=CharType.SUB_DPS),
            CharB(task, 2, char_name="char_c", char_type=CharType.SUB_DPS),
            CharB(task, 3, char_name="char_d", char_type=CharType.SUB_DPS),
        ]
        task.chars = chars
        task._char_switch_in_history["char_b"] = time.time()
        buff_ts = time.time()
        task._char_buff_history["char_c"] = buff_ts
        task.support_chain_without_intro = 2
        task.reset_combat_state("test reset")
        self.assertEqual(task.support_chain_without_intro, 2)
        self.assertIn("char_b", task._char_switch_in_history)
        self.assertEqual(task._char_buff_history["char_c"], buff_ts)
        # 重加载队伍后 buff 历史应恢复到新角色实例上（假脱战不丢 buff 计时）
        char_registry.clear_characters()
        char_registry.register_character(CharA, "char_a", CharType.MAIN_DPS)
        char_registry.register_character(CharB, "char_b", CharType.SUB_DPS)
        char_registry.register_character(CharC, "char_c", CharType.HEALER)
        char_registry.register_character(CharD, "char_d", CharType.MAIN_DPS)
        try:
            task.templates = {f"box{i}": f"char_{chr(ord('a') + i)}" for i in range(4)}
            self.assertTrue(task.load_chars())
            self.assertEqual(task.chars[2].last_buff_time, buff_ts)
            self.assertTrue(task.chars[2].has_buff())
        finally:
            char_registry.clear_characters()


class SwitchExecutionTest(unittest.TestCase):
    def test_switch_timeout_backs_off_keeps_current_char(self):
        # 2026-12-18 修复：切换超时不再抛 NotInCombatException 结束整轮战斗，而是进入冷却、
        # 保持当前角色继续输出（旧实机 10s 超时 + 结束本轮导致反复重来/零输出）
        task = FakeCombatTask()
        main, sub, healer = build_team(task, current_index=0)
        task.press_switch_effect = False
        task.switch_time_out = 0.12
        task.switch_char_time_out = 0.12
        started = time.time()
        self.assertFalse(task.switch_to_char(main, healer))
        self.assertLess(time.time() - started, 1.0)
        self.assertTrue(task.has_log("warning", "切换角色超时"))
        self.assertIs(task.get_current_char(), main)
        self.assertEqual(task.team_index, main.index)
        # 冷却期内再次请求切人直接回退当前角色输出，不再发切换键空转
        switches_before = [e for e in task.events if isinstance(e, tuple)]
        self.assertFalse(task.switch_next_char(main))
        switches_after = [e for e in task.events if isinstance(e, tuple)]
        self.assertEqual(switches_after, switches_before)
        self.assertTrue(task.has_log("debug", "切人失败冷却中"))
        self.assertGreaterEqual(len(task.clicks), 1)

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

    def test_not_in_combat_during_switch_raises_before_pressing(self):
        task = FakeCombatTask()
        main, sub, healer = build_team(task, current_index=0)
        task.combat = False
        with self.assertRaises(NotInCombatException):
            task.switch_to_char(main, healer)
        self.assertEqual([e for e in task.events if isinstance(e, tuple)], [])

    def test_switch_healer(self):
        task = FakeCombatTask(config={"Switch to Healer before and after Combat": True})
        main, sub, healer = build_team(task, current_index=0)
        self.assertTrue(task.switch_healer())
        self.assertIs(task.get_current_char(), healer)
        task2 = FakeCombatTask()
        main2, sub2, healer2 = build_team(task2, current_index=0)
        self.assertFalse(task2.switch_healer())  # 默认关闭，避免假脱战频繁强切治疗
        self.assertIs(task2.get_current_char(), main2)
        task3 = FakeCombatTask(config={"Switch to Healer before and after Combat": True})
        _, _, healer3 = build_team(task3, current_index=2)
        self.assertFalse(task3.switch_healer())

    def test_perform_switch_refreshes_frame_with_flash_disabled_and_syncs_gauge(self):
        # 关闭闪光反应时，发送切人键后仍必须抓新帧再调 in_team()，避免拿切人前的旧缓存帧误判；
        # 同时 switch_next_char 在读取反应釜奇袭槽前也先拉取最新帧。
        task = FakeCombatTask(config={"React to Flash": False, "React to Flash Audio": False})
        main, sub, healer = build_team(task, current_index=0)
        cached = {"team_index": 0, "gauge": 0.0}
        pending = {"team_index": 0, "gauge": 0.0}
        press_count = {"n": 0}
        seen_after_press: list[int] = []
        orig_in_team = task.in_team

        def tracked_in_team():
            res = orig_in_team()
            if press_count["n"] > 0:
                seen_after_press.append(res[1])
            return res

        task.in_team = tracked_in_team
        task.get_team_state = lambda: (True, cached["team_index"], 3)
        task.get_switch_gauge = lambda: cached["gauge"]

        def fake_next_frame():
            task.next_frames += 1
            cached["team_index"] = pending["team_index"]
            cached["gauge"] = pending["gauge"]
            return np.zeros((10, 10, 3), dtype=np.uint8)

        def fake_press_switch(index):
            press_count["n"] += 1
            task.events.append(("switch", index))
            pending["team_index"] = index
            return True

        task.next_frame = fake_next_frame
        task.press_switch = fake_press_switch

        # 1) switch_to_char（click_on_retry=False）：旧缓存是 0，发切换键后立即刷新新帧，
        #    首次 post-press in_team() 就必须直接读到 1 并一次确认退出，不走第二次重试。
        self.assertTrue(task.switch_to_char(main, sub, click_on_retry=False))
        self.assertEqual(press_count["n"], 1, "刷新新帧后应一次切人成功，不应重复按切换键")
        self.assertEqual(seen_after_press, [1], "发键后首次 in_team() 必须读到新帧上的目标下标 1")
        self.assertEqual(task.clicks, [])
        self.assertTrue(sub.is_current_char)

        # 2) switch_next_char（click_on_retry=True）：缓存 gauge=0.0 但新帧已满格 1.0 →
        #    关闭闪光反应时也必须判为 has_intro=True，且切人一次确认退出（仅首轮常规点击 1 次）
        cached["gauge"] = 0.0
        pending["gauge"] = 1.0
        press_count["n"] = 0
        seen_after_press.clear()
        self.assertTrue(task.switch_next_char(sub))
        self.assertEqual(press_count["n"], 1)
        self.assertEqual(seen_after_press, [2])
        self.assertEqual(len(task.clicks), 1)
        self.assertTrue(healer.is_current_char)
        self.assertTrue(healer.has_intro, "switch_next_char 前应刷新新帧读到最新满格奇袭槽")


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
        self.assertEqual(task.key_downs, [])

        # 技能可用：按下 E → combat_sleep(0.25) 轮询闪光 → 松开；记录实际按住时长
        task.action_state["skill"] = True
        self.assertTrue(char.hold_skill(0.25))
        self.assertEqual(task.key_downs[-1], "e")
        self.assertEqual(task.key_ups[-1], "e")
        self.assertEqual(task.key_hold_log[-1][0], "e")
        self.assertAlmostEqual(task.key_hold_log[-1][1], 0.25, delta=0.08)
        # 处决 F 不再是裸发原语：execute() 内部同样必须 action_available('execute')
        task.action_state["execute"] = False
        self.assertFalse(char.execute())
        self.assertNotIn("f", task.keys)
        task.action_state["execute"] = True
        self.assertTrue(char.execute())
        self.assertEqual(task.keys[-1], "f")

        # 缺 skill / execute 配置：不发键、返回 False 并告警
        task2 = FakeCombatHotkeyTask()
        task2.key_config = {"Ultimate Key": "q"}
        task2.action_state["skill"] = True
        task2.action_state["execute"] = True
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
        self.assertEqual(task3.key_downs[-1], "g")
        self.assertEqual(task3.key_ups[-1], "g")
        self.assertAlmostEqual(task3.key_hold_log[-1][1], 0.3, delta=0.08)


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
        self.tmp = make_temp_dir(self)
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

    def test_switch_history_restored_after_reset_reload(self):
        task = FakeCombatTask(team_index=0)
        task.custom_team_root = self.tmp
        task.templates = {"box0": "char_a", "box1": "char_b", "box2": "char_c", "box3": "char_d"}
        self.assertTrue(task.load_chars())
        self.assertTrue(task.switch_to_char(task.chars[0], task.chars[1]))
        recorded = task.chars[1].last_switch_in_time
        self.assertGreater(recorded, 0)
        task.reset_combat_state("test reset")
        task.team_index = 0
        self.assertTrue(task.load_chars())
        self.assertAlmostEqual(task.chars[1].last_switch_in_time, recorded, delta=0.001)
        # 重置后主 C 再次交棒应轮到尚未切入的 char_c，而不是又选刚切过的 char_b
        self.assertIs(task._choose_switch_target(task.chars[0], has_intro=False), task.chars[2])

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
        self.tmp = make_temp_dir(self)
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

    def test_external_stop_skips_post_combat_healer_switch(self):
        task = self._make_task(config={"Switch to Healer before and after Combat": True})

        def on_perform(char):
            task.combat = False

        task.on_perform = on_perform
        with mock.patch.object(task, "combat_round_should_stop", side_effect=[False, True]), \
                mock.patch.object(task, "switch_healer") as switch_healer:
            self.assertTrue(task.run_combat_round())
        # 循环开头切奶妈 1 次；外部停止条件（失败结算页）命中后收尾不再切奶妈/发战斗输入
        switch_healer.assert_called_once()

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

        # 键缺省（精简中文 UI 配置）时回退默认取证模板，不告警
        task.config.pop("Combat Features", None)
        self.assertEqual(task._combat_features(), list(DEFAULT_COMBAT_FEATURE_NAMES))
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


    def test_player_ammo_count_reads_lit_bullet_icons(self):
        # 2026-12-19 使用者口径：弹药数量就是 HUD 上亮着的子弹图标数；
        # 用四张实机/视频帧 6/6、2/6、4/6 和脱战/主世界负样本回归（含 1280x720 缩放）。
        cases = (
            ("combat_hud_full_ammo.png", 6),
            ("daily_training_combat.png", 6),
            ("combat_hud.png", 2),
            ("combat_hud_energy_full.png", 2),
            ("combat_hud_energy_partial.png", 4),
            ("combat_out_of_combat.jpg", 0),
            ("main_world.png", 0),
        )
        for name, expected in cases:
            frame = cv2.imread(str(FIXTURE_DIR / name))
            self.assertIsNotNone(frame, name)
            with self.subTest(fixture=name, size="native"):
                self.assertEqual(count_bullets(frame), expected)
            with self.subTest(fixture=name, size="1280x720"):
                self.assertEqual(count_bullets(cv2.resize(frame, (1280, 720))), expected)
        self.assertIsNone(count_bullets(None))
        self.assertIsNone(count_bullets(np.zeros((0, 0, 3), dtype=np.uint8)))

    def test_get_player_ammo_count_uses_current_frame_or_none(self):
        task = FakeCombatTask()
        self.assertIsNone(task.get_player_ammo_count())
        for name, expected in (
            ("combat_hud.png", 2),
            ("combat_hud_energy_partial.png", 4),
        ):
            frame = cv2.imread(str(FIXTURE_DIR / name))
            with mock.patch.object(
                FakeCombatTask, "frame", new_callable=mock.PropertyMock, return_value=frame
            ):
                self.assertEqual(task.get_player_ammo_count(), expected)


class CombatRobustnessTest(unittest.TestCase):
    """2026-12-18 实机问题回归：入战滞回、头像槽位记忆、切人失败回退。"""

    def setUp(self):
        char_registry.clear_characters()
        custom_team.clear_team_char_cache()
        char_registry.register_character(CharA, "char_a", CharType.MAIN_DPS)
        char_registry.register_character(CharB, "char_b", CharType.SUB_DPS)
        char_registry.register_character(CharC, "char_c", CharType.HEALER)
        char_registry.register_character(CharD, "char_d", CharType.MAIN_DPS)

    def tearDown(self):
        char_registry.clear_characters()
        custom_team.clear_team_char_cache()

    def test_in_combat_hysteresis_requires_consecutive_misses(self):
        task = FakeCombatTask(config={"Combat Features": "enemy_hp", "Combat Exit Frames": 3})
        task.features_present = {"enemy_hp"}
        self.assertTrue(BaseCombatTask.in_combat(task))
        task.features_present = set()
        self.assertTrue(BaseCombatTask.in_combat(task))   # 第 1 帧掉帧：不退出
        self.assertTrue(BaseCombatTask.in_combat(task))   # 第 2 帧掉帧：仍不退出
        self.assertFalse(BaseCombatTask.in_combat(task))  # 连续第 3 帧才判定退出
        task.features_present = {"enemy_hp"}
        self.assertTrue(BaseCombatTask.in_combat(task))   # 重新命中立即入战

    def test_in_combat_hysteresis_frame_confirm(self):
        task = FakeCombatTask(config={"Combat Features": "enemy_hp", "Combat Exit Frames": 3})
        task._current_frame = lambda: object()
        frame_pulls = []
        task.next_frame = lambda: frame_pulls.append(1) or object()

        state = {"hit": True}
        task.find_one = lambda name, **kwargs: object() if state["hit"] else None
        self.assertTrue(BaseCombatTask.in_combat(task))

        # 单帧未命中：取新帧复核时命中 → 保持战斗中，不打断整轮
        state["hit"] = False
        calls = {"n": 0}

        def flicker_find_one(name, **kwargs):
            calls["n"] += 1
            return object() if calls["n"] >= 2 else None

        task.find_one = flicker_find_one
        self.assertTrue(BaseCombatTask.in_combat(task))
        self.assertEqual(len(frame_pulls), 1)

        # 连续 3 帧全未命中才退出（当前帧 1 + 复核 2 帧）
        task.find_one = lambda name, **kwargs: None
        frame_pulls.clear()
        self.assertFalse(BaseCombatTask.in_combat(task))
        self.assertEqual(len(frame_pulls), 2)

    def test_in_combat_exit_frames_can_be_disabled(self):
        task = FakeCombatTask(config={"Combat Features": "enemy_hp", "Combat Exit Frames": 1})
        task.features_present = {"enemy_hp"}
        self.assertTrue(BaseCombatTask.in_combat(task))
        task.features_present = set()
        self.assertFalse(BaseCombatTask.in_combat(task))

    def test_remembered_slot_char_used_when_avatar_match_fails(self):
        task = FakeCombatTask()
        task.templates = {
            "box0": "char_a", "box1": "char_b", "box2": "char_c", "box3": "char_d",
        }
        self.assertTrue(task.load_chars())
        self.assertEqual(task._slot_char_memory[:4], ["char_a", "char_b", "char_c", "char_d"])
        # 战斗中劳伦变暗识别失败：旧对象清空后仍按槽位记忆恢复角色类，不回落 BaseChar
        task.chars = [None, None, None, None]
        task.templates.pop("box1")
        self.assertTrue(task.load_chars())
        self.assertIsInstance(task.chars[1], CharB)
        self.assertEqual(task.chars[1].char_name, "char_b")
        self.assertTrue(task.has_log("info", "沿用记忆角色 char_b"))

    def test_team_state_counts_remembered_slot_for_current_detection(self):
        task = FakeCombatTask()
        # box1（劳伦）战斗中变暗模板不命中，但槽位记忆仍在：不因漏识别就把当前位误判成 1 号位
        task.templates = {"box0": "char_a", "box2": "char_c", "box3": "char_d"}
        task._slot_char_memory = ["char_a", "char_b", "char_c", "char_d"]
        task._slot_badge_visible = lambda box: box != "box1"
        in_team, current_index, count = BaseCombatTask.get_team_state(task)
        self.assertTrue(in_team)
        self.assertEqual(current_index, 1)
        self.assertEqual(count, 4)

    def test_known_roster_skips_avatar_matching_entirely(self):
        task = FakeCombatTask(team_index=0)
        # 4 个槽位都记住角色后：队伍状态只读角标，load_chars 直接从记忆建角色，不再匹配头像
        task._slot_char_memory = ["char_a", "char_b", "char_c", "char_d"]
        task.templates = {}
        task.find_best_match_in_box = mock.Mock(
            side_effect=AssertionError("已知槽位不应再做头像模板匹配")
        )
        in_team, current_index, count = BaseCombatTask.get_team_state(task)
        self.assertTrue(in_team)
        self.assertEqual(count, 4)
        self.assertEqual(current_index, 0)
        self.assertTrue(task.load_chars())
        self.assertEqual(
            [getattr(char, "char_name", None) for char in task.chars],
            ["char_a", "char_b", "char_c", "char_d"],
        )
        self.assertFalse(task.find_best_match_in_box.called)

    def test_char_registry_fallback_name_builds_remembered_char(self):
        task = FakeCombatTask()
        task.templates = {}
        char = char_registry.get_char_by_pos(task, "box1", 1, None, fallback_name="char_b")
        self.assertIsInstance(char, CharB)
        self.assertEqual(char.char_name, "char_b")
        self.assertEqual(char.index, 1)

    def test_unrecognized_basechar_demoted_when_known_main_dps_exists(self):
        # 2026-12-23 实机回归：劳伦（槽位 1）战斗中头像未识别回落 BaseChar 时，
        # 队伍已有已知主 C（CharA），绝不能把未知 BaseChar 当成第二主 C 抢占站场。
        task = FakeCombatTask(team_index=0)
        task.templates = {"box0": "char_a", "box2": "char_c", "box3": "char_d"}
        self.assertTrue(task.load_chars())
        self.assertIsInstance(task.chars[0], CharA)
        self.assertIs(type(task.chars[1]), BaseChar)
        self.assertEqual(task.chars[1].char_type, CharType.SUB_DPS)
        self.assertLessEqual(task.chars[1].perform_window, 2.5)
        # 模拟常见 1 主 C + 3 非主 C 阵容：辅助 buff 均齐时，切回主 C 必须选已知主 C（CharA）
        task.chars[3].set_char_type(CharType.SUB_DPS)
        for idx in (1, 2, 3):
            task.chars[idx].mark_buff_applied()
        task.chars[0].last_switch_in_time = time.time() - 5.0
        target = task._choose_switch_target(task.chars[2], has_intro=False)
        self.assertIs(target, task.chars[0])

    def test_team_state_checks_unmatched_middle_slot_and_breaks_ties_by_badge_score(self):
        # 2026-12-23 实机回归：
        # 1) 槽位 1 头像未命中且未记住，但 0/2/3 已命中（count=4）：槽位 1 仍须纳入角标判定，
        #    切到槽位 1 后能准确返回 current_index=1，不再切人 3s 超时。
        task = FakeCombatTask()
        task.templates = {"box0": "char_a", "box2": "char_c", "box3": "char_d"}
        task._slot_badge_visible = lambda box: box != "box1"
        in_team, current_index, count = BaseCombatTask.get_team_state(task)
        self.assertTrue(in_team)
        self.assertEqual(current_index, 1)
        self.assertEqual(count, 4)

        # 2) 多槽位角标均低于阈值时（如录像中槽位 2=0.60、真正在场的槽位 3=0.48），
        #    按角标最低置信度选当前位，消除原 candidates[0] 永远偏置下标小的槽位。
        task2 = FakeCombatTask()
        task2._slot_char_memory = ["char_a", "char_b", "char_c", "char_d"]
        task2._slot_badge_visible = lambda box: box in ("box0", "box1")
        scores = {"box2": 0.60, "box3": 0.48}
        task2._slot_badge_score_for = lambda idx, box: scores.get(box)
        in_team2, current_index2, count2 = BaseCombatTask.get_team_state(task2)
        self.assertTrue(in_team2)
        self.assertEqual(current_index2, 3)
        self.assertEqual(count2, 4)

    def test_auto_combat_seeds_team_memory_out_of_combat_throttled(self):
        # 2026-12-23 回归：AutoCombatTask 脱战主世界期间应顺手预热头像记忆（带节流），
        # 避免进战后劳伦等头像变暗漏认。
        task = FakeCombatTask()
        task.combat = False
        task._current_frame = lambda: np.zeros((10, 10, 3), dtype=np.uint8)
        task.templates = {
            "box0": "char_a", "box1": "char_b", "box2": "char_c", "box3": "char_d",
        }
        task.TEAM_MEMORY_SEED_INTERVAL = 1.5
        task._last_team_seed_at = 0.0
        task._maybe_seed_team_memory_out_of_combat = (
            AutoCombatTask._maybe_seed_team_memory_out_of_combat.__get__(task, type(task))
        )
        self.assertFalse(AutoCombatTask.run_auto_combat(task))
        self.assertEqual(task._slot_char_memory[:4], ["char_a", "char_b", "char_c", "char_d"])
        # 4 个槽位全部记住后，不再重复调 seed_team_memory
        task.seed_team_memory = mock.Mock(side_effect=AssertionError("全部记住后不应再预热"))
        self.assertFalse(AutoCombatTask.run_auto_combat(task))


class BlindActionTest(unittest.TestCase):
    """2026-12-19：E/Q 按 Assumed Actions 盲发 + 发键冷却；F 处决必须识别到提示才按
    （取消 execute 盲发，旧配置里残留 execute 也忽略）；parry/extra 不在名单内不发。"""

    def test_default_assumed_actions_enable_eq_with_cooldown(self):
        task = FakeBlindCombatTask()
        for action in ("skill", "ultimate"):
            self.assertTrue(task.action_available(action), action)
        # execute 已取消盲发：没有处决提示帧时不可用；parry/extra/dodge 也不在盲发名单
        for action in ("execute", "parry", "extra", "dodge"):
            self.assertFalse(task.action_available(action), action)

        self.assertTrue(BaseCombatTask.send_action_key(task, "skill"))
        self.assertEqual(task.keys[-1], "e")
        self.assertFalse(task.action_available("skill"))  # 刚发键，冷却中
        self.assertTrue(task.action_available("ultimate"))  # 各动作冷却独立
        task._blind_action_sent_at["skill"] -= 1.0
        self.assertTrue(task.action_available("skill"))

        self.assertTrue(BaseCombatTask.send_action_key(task, "ultimate"))
        self.assertEqual(task.keys[-1], "q")

        self.assertTrue(BaseCombatTask.hold_action_key(task, "skill", 0.2))
        self.assertEqual(task.key_downs[-1], "e")
        self.assertEqual(task.key_ups[-1], "e")
        self.assertAlmostEqual(task.key_hold_log[-1][1], 0.2, delta=0.08)
        self.assertFalse(task.action_available("skill"))

    def test_execute_requires_prompt_and_shares_action_cooldown(self):
        task = FakeBlindCombatTask()
        char = CharA(task, 0, char_name="char_a", char_type=CharType.MAIN_DPS)
        # 默认没有处决提示帧 -> try_execute 不发 F
        self.assertFalse(char.try_execute())
        self.assertEqual(task.keys, [])
        # 识别到处决提示 -> 按 F；随后进入 Assumed Action Cooldown，提示仍在也不连按
        task.is_execute_prompt_visible = lambda frame=None: True
        self.assertTrue(task.action_available("execute"))
        self.assertTrue(char.try_execute())
        self.assertEqual(task.keys[-1], "f")
        self.assertFalse(task.action_available("execute"))
        self.assertFalse(char.try_execute())
        self.assertEqual(task.keys.count("f"), 1)
        task._blind_action_sent_at["execute"] -= 1.0
        # 提示消失后冷却结束也不再按 F
        task.is_execute_prompt_visible = lambda frame=None: False
        self.assertFalse(char.try_execute())
        self.assertEqual(task.keys.count("f"), 1)

    def test_assumed_actions_configurable_and_legacy_execute_ignored(self):
        task = FakeBlindCombatTask(config={"Assumed Actions": ""})
        for action in ("skill", "ultimate", "execute"):
            self.assertFalse(task.action_available(action))
        self.assertEqual(task.pressed_actions, [])
        self.assertEqual(task.keys, [])

        # 旧配置里残留的 execute 也必须忽略：不能退回盲发，仍要识别到提示才可用
        task2 = FakeBlindCombatTask(config={"Assumed Actions": "Skill, execute", "Assumed Action Cooldown": "0"})
        self.assertTrue(task2.action_available("skill"))
        self.assertFalse(task2.action_available("execute"))
        self.assertFalse(task2._assumed_actions() & {"execute"})
        self.assertFalse(task2.action_available("ultimate"))
        task2.is_execute_prompt_visible = lambda frame=None: True
        self.assertTrue(task2.action_available("execute"))
        BaseCombatTask.send_action_key(task2, "skill")
        self.assertFalse(task2.action_available("skill"))  # 冷却下限 0.05s，防止 0 连按

    def test_character_rotation_presses_eq_blind_and_f_only_with_prompt(self):
        from tasks.combat.chars.afu import Afu
        from tasks.combat.chars.cordelia import Cordelia
        from tasks.combat.chars.detective import Detective
        from tasks.combat.chars.lorin import Lorin

        def run_rotation(cls, prompt_visible):
            task = FakeBlindCombatTask(team_index=0)
            if prompt_visible:
                task.is_execute_prompt_visible = lambda frame=None: True
            task.chars = [
                cls(task, index, char_name=f"char_{index}")
                for index in range(4)
            ]
            for char in task.chars:
                char.is_current_char = char.index == 0
            char = task.chars[0]
            for attr in (
                "ULTIMATE_TIMEOUT", "SKILL_TIMEOUT", "CHARGED_SKILL_DURATION",
                "HEAVY_ATTACK_DURATION", "SKILL_CHAIN_INTERVAL", "SKILL_COOLDOWN_WAIT_CAP",
                "ATTACK_BURST", "ATTACK_INTERVAL", "NORMAL_ATTACK_INTERVAL",
            ):
                if hasattr(char, attr):
                    setattr(char, attr, 0.02)
            char.perform_window = 1.4
            started = time.time()
            char.perform()
            self.assertLess(time.time() - started, 3.0)
            return task, char

        for cls in (Detective, Lorin, Afu, Cordelia):
            with self.subTest(char=cls.__name__, prompt="visible"):
                task, char = run_rotation(cls, prompt_visible=True)
                sent_keys = set(task.keys) | {key for key, _ in task.key_holds}
                self.assertIn("q", sent_keys, f"{cls.__name__} 应盲发大招 Q")
                self.assertIn("e", sent_keys, f"{cls.__name__} 应盲发技能 E")
                self.assertIn("f", sent_keys, f"{cls.__name__} 识别到提示应处决 F")
                self.assertEqual(task.keys.count("f"), 1, "提示持续可见也不能连按 F")
                # parry/dodge 只由闪光判定触发，轮转不应发右键
                self.assertNotIn(("click", "right"), task.clicks)
                self.assertFalse(char.is_current_char)
            with self.subTest(char=cls.__name__, prompt="hidden"):
                task, char = run_rotation(cls, prompt_visible=False)
                sent_keys = set(task.keys) | {key for key, _ in task.key_holds}
                self.assertIn("q", sent_keys, f"{cls.__name__} 仍应盲发大招 Q")
                self.assertIn("e", sent_keys, f"{cls.__name__} 仍应盲发技能 E")
                self.assertNotIn("f", sent_keys, f"{cls.__name__} 未识别到提示不应按 F")
                self.assertFalse(char.is_current_char)



class FakeFlashAudioMonitor:
    """模拟 FlashAudioMonitor：测试注入事件队列，不碰真实音频设备。"""

    def __init__(self, events=None):
        self.events = list(events or [])
        self.started = False
        self.stopped = False
        self.available = True
        self.reason = ""
        self.error = None

    def start(self):
        self.started = True
        return True

    def stop(self):
        self.stopped = True

    def poll_nowait(self):
        events, self.events = self.events, []
        return events


class FlashActionTest(unittest.TestCase):
    def setUp(self):
        char_registry.clear_characters()
        custom_team.clear_team_char_cache()
        char_registry.register_character(CharA, "char_a", CharType.MAIN_DPS)
        char_registry.register_character(CharB, "char_b", CharType.SUB_DPS)
        char_registry.register_character(CharC, "char_c", CharType.HEALER)
        char_registry.register_character(CharD, "char_d", CharType.MAIN_DPS)

    def tearDown(self):
        char_registry.clear_characters()
        custom_team.clear_team_char_cache()

    def _frame(self, name):
        image = cv2.imread(str(FIXTURE_DIR / name))
        self.assertIsNotNone(image, f"缺少取证夹具 {name}")
        return image

    def test_detect_combat_flash_accepts_frame_property(self):
        task = FakeCombatHotkeyTask()
        frame = self._frame("combat_flash_yellow_41s.jpg")
        with mock.patch.object(BaseTask, "frame", new=property(lambda self: frame)):
            detection = task.detect_combat_flash()
        self.assertIsNotNone(detection)
        self.assertEqual(detection.kind, "yellow")

    def test_poll_flash_fetches_latest_frame_and_respects_toggle(self):
        task = FakeCombatHotkeyTask()
        frame = self._frame("combat_flash_yellow_41s.jpg")
        calls = []

        def next_frame():
            calls.append(1)
            return frame

        task.next_frame = next_frame
        self.assertEqual(task.poll_flash(), "yellow")
        self.assertEqual(len(calls), 1)
        self.assertEqual(task.clicks[-1], ("click", "right"))

        red_task = FakeCombatHotkeyTask()
        red_task.next_frame = lambda: self._frame("combat_flash_red_41s.jpg")
        self.assertEqual(red_task.poll_flash(), "red")
        self.assertEqual(red_task.keys[-1], "lshift")

        off_task = FakeCombatHotkeyTask(config={"React to Flash": False})
        off_task.next_frame = next_frame
        self.assertIsNone(off_task.poll_flash())
        self.assertEqual(off_task.clicks, [])

    def test_combat_sleep_polls_flash_during_character_wait(self):
        task = FakeCombatHotkeyTask()
        frame = self._frame("combat_flash_yellow_41s.jpg")
        state = {"calls": 0}

        def next_frame():
            state["calls"] += 1
            return frame if state["calls"] == 1 else None

        task.next_frame = next_frame
        char = BaseChar(task, 0, char_name="char_x")
        started = time.time()
        char.sleep(0.15)
        self.assertGreaterEqual(time.time() - started, 0.13)
        self.assertGreaterEqual(state["calls"], 2)  # 等待期间反复取帧轮询
        self.assertEqual(task.clicks[-1], ("click", "right"))

    def test_auto_combat_loop_polls_flash_and_reaches_action(self):
        for fixture, expected_action in (
            ("combat_flash_yellow_41s.jpg", "parry"),
            ("combat_flash_red_41s.jpg", "dodge"),
        ):
            with self.subTest(fixture=fixture):
                task = FakeAutoCombatTask(config={"Switch to Healer before and after Combat": False})
                task.templates = {"box0": "char_a", "box1": "char_b", "box2": "char_c", "box3": "char_d"}
                frame = self._frame(fixture)
                task.next_frame = lambda frame=frame: frame

                def on_perform(char):
                    task.combat = False

                task.on_perform = on_perform
                self.assertTrue(task.run_auto_combat())
                self.assertEqual(task.pressed_actions.count(expected_action), 1)  # 突增过滤不重复按

    def test_react_to_flash_parry_right_click_and_dodge_shift(self):
        task = FakeCombatHotkeyTask()
        self.assertEqual(task.react_to_flash(self._frame("combat_flash_yellow_41s.jpg")), "yellow")
        self.assertEqual(task.clicks[-1], ("click", "right"))
        self.assertEqual(task.keys, [])  # 右键必须走鼠标 click，不能发键盘 right

        task2 = FakeCombatHotkeyTask()
        self.assertEqual(task2.react_to_flash(self._frame("combat_flash_red_41s.jpg")), "red")
        self.assertEqual(task2.keys[-1], "lshift")
        self.assertEqual(task2.clicks, [])

    def test_hold_action_key_polls_flash_during_hold_and_releases(self):
        # 2026-12-18 修复：长按 E 0.9~1.2s 以前整段阻塞在 send_key(down_time=)，期间看不到闪光；
        # 现在按下 → combat_sleep 轮询 → 松开，等待期间命中黄光即右键化解。
        task = FakeCombatHotkeyTask()
        frame = self._frame("combat_flash_yellow_41s.jpg")

        def next_frame():
            task.next_frames += 1
            return frame

        task.next_frame = next_frame
        self.assertTrue(task.hold_action_key("skill", 0.12))
        self.assertIn("e", task.key_downs)
        self.assertEqual(task.key_ups[-1], "e")
        self.assertGreaterEqual(task.next_frames, 1)
        self.assertIn(("click", "right"), task.clicks)

    def test_hold_action_key_releases_key_when_polling_interrupted(self):
        task = FakeCombatHotkeyTask()
        frame = self._frame("combat_flash_yellow_41s.jpg")
        task.next_frame = lambda: frame
        task.click = mock.Mock(side_effect=TaskDisabledException("焦点丢失"))
        with self.assertRaises(TaskDisabledException):
            task.hold_action_key("skill", 0.2)
        self.assertEqual(task.key_downs, ["e"])
        self.assertEqual(task.key_ups, ["e"])

    def test_press_action_confirmation_loop_polls_flash(self):
        task = FakeCombatHotkeyTask()
        frame = self._frame("combat_flash_yellow_41s.jpg")

        def next_frame():
            task.next_frames += 1
            return frame

        task.next_frame = next_frame
        task.action_state = {"skill": True}
        task.action_effects = {"skill": False}  # 故意失败：按键被吞，确认循环持续到超时
        char = PlainChar(task, 0, char_name="p")
        self.assertFalse(char.click_skill(time_out=0.12))
        self.assertGreaterEqual(task.next_frames, 1)
        self.assertIn(("click", "right"), task.clicks)

    def test_audio_events_trigger_parry_and_dodge(self):
        task = FakeCombatHotkeyTask()
        monitor = FakeFlashAudioMonitor(["yellow"])
        task._flash_audio_monitor = monitor
        self.assertEqual(task.poll_flash(), "yellow")
        self.assertEqual(task.clicks[-1], ("click", "right"))
        monitor.events.append("red")
        self.assertEqual(task.poll_flash(), "red")
        self.assertEqual(task.keys[-1], "lshift")
        monitor.events.extend(["cue", "unknown"])
        self.assertIsNone(task.poll_flash("skip-visual"))

    def test_visual_and_audio_hits_share_reaction_cooldown(self):
        task = FakeCombatHotkeyTask()
        frame = self._frame("combat_flash_yellow_41s.jpg")
        monitor = FakeFlashAudioMonitor(["yellow"])
        task._flash_audio_monitor = monitor
        task.next_frame = lambda: frame
        self.assertEqual(task.poll_flash(), "yellow")
        self.assertEqual(task.clicks, [("click", "right")])
        # 同一段闪光声音也命中：冷却内不重复按键
        task.next_frame = lambda: None
        self.assertIsNone(task.poll_flash())
        self.assertEqual(task.clicks, [("click", "right")])
        # 冷却结束后新的一次黄光提示音可再次触发
        task._flash_last_action_at["yellow"] -= 1.0
        monitor.events.append("yellow")
        self.assertEqual(task.poll_flash(), "yellow")
        self.assertEqual(task.clicks, [("click", "right"), ("click", "right")])

    def test_audio_only_reaction_when_visual_flash_disabled(self):
        task = FakeCombatHotkeyTask(config={"React to Flash": False})
        monitor = FakeFlashAudioMonitor(["red"])
        task._flash_audio_monitor = monitor
        self.assertEqual(task.poll_flash(), "red")
        self.assertEqual(task.keys[-1], "lshift")
        self.assertEqual(task.next_frames, 0)  # 不取视觉帧
        self.assertEqual(task._flash_audio_hits, 1)

    def test_start_flash_audio_degrades_without_hwnd_or_templates(self):
        task = FakeCombatHotkeyTask()
        task._start_flash_audio()  # FakeTask 没有真实窗口句柄：跳过采集启动
        self.assertIsNone(task._flash_audio_monitor)
        task._window_handle = lambda: 1234
        task._flash_audio_templates = lambda: {}
        task._start_flash_audio()
        self.assertIsNone(task._flash_audio_monitor)
        self.assertTrue(task.has_log("warning", "未找到闪光提示音"))

    def test_flash_audio_templates_warns_when_only_one_color_is_missing(self):
        existing = os.path.abspath(__file__)
        missing = os.path.join(
            os.path.dirname(existing), "definitely-missing-flash-template.wav"
        )
        task = FakeCombatHotkeyTask(
            config={
                "Flash Audio Yellow Template": existing,
                "Flash Audio Red Template": missing,
            }
        )
        templates = task._flash_audio_templates()
        self.assertEqual(set(templates), {"yellow"})
        self.assertTrue(task.has_log("warning", "部分闪光提示音参考样本缺失"))
        self.assertTrue(task.has_log("warning", "red="))

    def test_start_and_stop_flash_audio_monitor(self):
        task = FakeCombatHotkeyTask()
        monitor = FakeFlashAudioMonitor(["yellow"])
        task._window_handle = lambda: 1234
        task._flash_audio_templates = lambda: {"yellow": "y.wav", "red": "r.wav"}
        with mock.patch("tasks.combat.flash_audio.FlashAudioMonitor", return_value=monitor) as cls:
            task._start_flash_audio()
            kwargs = cls.call_args.kwargs
            self.assertEqual(kwargs["templates"], {"yellow": "y.wav", "red": "r.wav"})
            self.assertEqual(kwargs["hwnd"], 1234)
            self.assertFalse(kwargs["spectral_fallback"])
            self.assertIs(task._flash_audio_monitor, monitor)
            self.assertTrue(monitor.started)
            task._stop_flash_audio()
            self.assertTrue(monitor.stopped)
            self.assertIsNone(task._flash_audio_monitor)

    def test_start_flash_audio_unavailable_degrades_to_visual(self):
        task = FakeCombatHotkeyTask()
        monitor = FakeFlashAudioMonitor()
        monitor.available = False
        monitor.reason = "WASAPI process loopback unsupported"
        task._window_handle = lambda: 1234
        task._flash_audio_templates = lambda: {"yellow": "y.wav", "red": "r.wav"}
        with mock.patch("tasks.combat.flash_audio.FlashAudioMonitor", return_value=monitor):
            task._start_flash_audio()
        self.assertIsNone(task._flash_audio_monitor)
        self.assertTrue(task.has_log("warning", "不可用"))
        self.assertTrue(monitor.stopped)
        self.assertFalse(monitor.started)

    def test_audio_monitor_stops_on_reset_state(self):
        task = FakeCombatHotkeyTask()
        monitor = FakeFlashAudioMonitor()
        task._flash_audio_monitor = monitor
        task.reset_combat_state("test")
        self.assertTrue(monitor.stopped)
        self.assertIsNone(task._flash_audio_monitor)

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


class ExhaustedTargetTest(unittest.TestCase):
    """2026-12-19 实机：识别力竭红弧、跳过力竭目标、切人失败不再反复选同一目标。"""

    def setUp(self):
        char_registry.clear_characters()
        custom_team.clear_team_char_cache()
        char_registry._builtin_loaded = False
        char_registry.register_character(CharA, "char_a", CharType.MAIN_DPS)
        char_registry.register_character(CharB, "char_b", CharType.SUB_DPS)
        char_registry.register_character(CharC, "char_c", CharType.HEALER)
        char_registry.register_character(CharD, "char_d", CharType.MAIN_DPS)

    def tearDown(self):
        char_registry.clear_characters()
        custom_team.clear_team_char_cache()
        char_registry._builtin_loaded = False

    @staticmethod
    def _slot_boxes():
        return [SimpleNamespace(x=x, y=y, width=w, height=h) for x, y, w, h in PARTY_SLOT_BOXES]

    def test_exhausted_arc_detector_on_fixtures(self):
        boxes = self._slot_boxes()
        frame = cv2.imread(str(FIXTURE_DIR / "combat_party_exhausted.png"))
        self.assertIsNotNone(frame)
        self.assertEqual(
            [slot_is_exhausted(frame, box) for box in boxes],
            [True, False, False, True],
            "2026-12-19 实机截图：1 号侦探 / 4 号考狄莱力竭，2 号劳伦当前位、3 号阿芙正常",
        )
        for name in (
            "party_hud.png", "combat_hud_full_ammo.png", "combat_hud_energy_full.png",
            "daily_training_combat.png", "main_world.png", "combat_hud.png",
            "combat_out_of_combat.jpg", "combat_flash_fire_negative_bv1fk_1055.jpg",
            "combat_flash_fire_negative_n8_10515.jpg",
        ):
            image = cv2.imread(str(FIXTURE_DIR / name))
            self.assertIsNotNone(image, name)
            with self.subTest(fixture=name):
                self.assertEqual(
                    [slot_is_exhausted(image, box) for box in boxes],
                    [False, False, False, False],
                )
        self.assertFalse(slot_is_exhausted(None, boxes[0]))
        self.assertFalse(slot_is_exhausted(frame, None))

    def test_downed_detector_requires_gray_portrait_plus_red_arc(self):
        # 2026-12-31 使用者口径：头像区域呈灰度 + 外圈饱和红弧 同时成立才是阵亡/力竭
        boxes = self._slot_boxes()
        # 2026-12-19 夹具：4 号考狄莱灰度 + 红弧；1 号侦探只有红圈、头像彩色（旧口径误报源）
        frame = cv2.imread(str(FIXTURE_DIR / "combat_party_exhausted.png"))
        self.assertIsNotNone(frame)
        self.assertEqual(
            [slot_is_exhausted(frame, box) for box in boxes],
            [True, False, False, True],
        )
        self.assertEqual(
            [slot_is_downed(frame, box) for box in boxes],
            [False, False, False, True],
            "1 号侦探只有红色描边、头像仍是彩色，不算阵亡",
        )
        self.assertEqual(downed_slot_indices(frame, boxes), [3])
        gray_state = inspect_slot(frame, boxes[3])
        self.assertTrue(gray_state.red_arc and gray_state.portrait_gray and gray_state.downed)
        self.assertLessEqual(gray_state.mean_chroma, 10.0)
        self.assertGreaterEqual(gray_state.achromatic_frac, 0.60)
        self.assertEqual(gray_state.arc_box, (64, 23, 24, 59))
        colored_state = inspect_slot(frame, boxes[0])
        self.assertTrue(colored_state.red_arc)
        self.assertFalse(colored_state.portrait_gray)
        self.assertFalse(colored_state.downed)
        self.assertGreater(colored_state.mean_chroma, 10.0)
        self.assertLess(colored_state.achromatic_frac, 0.60)

        # 2026-12-19 同刻处决提示帧：同样 1 号侦探彩色+红弧、4 号考狄莱灰度+红弧
        prompt_frame = cv2.imread(str(FIXTURE_DIR / "combat_execute_prompt.png"))
        self.assertIsNotNone(prompt_frame)
        self.assertEqual(
            [slot_is_exhausted(prompt_frame, box) for box in boxes],
            [True, False, False, True],
        )
        self.assertEqual(
            [slot_is_downed(prompt_frame, box) for box in boxes],
            [False, False, False, True],
        )

        # 2026-12-31 使用者实机截图：3 号槽位头像灰度 + 右侧红弧（1 号当前位、2/4 号正常）
        downed_frame = cv2.imread(str(FIXTURE_DIR / "combat_party_downed_1231.png"))
        self.assertIsNotNone(downed_frame)
        self.assertEqual(
            [slot_is_exhausted(downed_frame, box) for box in boxes],
            [False, False, True, False],
        )
        self.assertEqual(
            [slot_is_downed(downed_frame, box) for box in boxes],
            [False, False, True, False],
        )
        self.assertEqual(downed_slot_indices(downed_frame, boxes), [2])
        state_3 = inspect_slot(downed_frame, boxes[2])
        self.assertTrue(state_3.red_arc and state_3.portrait_gray)
        self.assertLessEqual(state_3.mean_chroma, 10.0)
        self.assertGreaterEqual(state_3.achromatic_frac, 0.60)
        for index in (0, 1, 3):
            self.assertFalse(slot_portrait_is_gray(downed_frame, boxes[index]), index)

    def test_downed_detector_negative_fixtures(self):
        boxes = self._slot_boxes()
        for name in (
            "party_hud.png", "party_hud_cinderella.png", "party_hud_firtho.png",
            "main_world.png", "main_world_beige_1229.png", "combat_hud.png",
            "combat_hud_full_ammo.png", "combat_hud_energy_full.png",
            "combat_hud_energy_partial.png", "daily_training_combat.png",
            "daily_training_open_prompt.png", "combat_out_of_combat.jpg",
            "combat_flash_fire_negative_bv1fk_1055.jpg",
            "combat_flash_fire_negative_n8_10515.jpg", "title_screen.png", "esc_menu.png",
        ):
            image = cv2.imread(str(FIXTURE_DIR / name))
            self.assertIsNotNone(image, name)
            with self.subTest(fixture=name):
                self.assertEqual(downed_slot_indices(image, boxes), [])
                self.assertFalse(any(slot_portrait_is_gray(image, box) for box in boxes))

    def test_downed_detector_synthetic_and_invalid_inputs(self):
        frame = np.full((1079, 1919, 3), (120, 90, 60), dtype=np.uint8)
        boxes = [SimpleNamespace(x=x, y=y, width=w, height=h)
                 for x, y, w, h in PARTY_SLOT_BOXES]
        for box in boxes:
            cv2.circle(frame, (box.x + box.width // 2, box.y + box.height // 2), 28,
                       (40, 80, 160), -1)
        arc_box = boxes[2]
        cx = arc_box.x + arc_box.width // 2
        cy = arc_box.y + arc_box.height // 2
        cv2.ellipse(frame, (cx, cy), (34, 34), 0, -50, 50, (20, 20, 230), 4)
        # 彩色头像 + 红弧：只红弧命中，不判阵亡
        state = inspect_slot(frame, arc_box)
        self.assertTrue(state.red_arc)
        self.assertFalse(state.portrait_gray)
        self.assertFalse(state.downed)
        self.assertEqual(downed_slot_indices(frame, boxes), [])

        # 同一槽位头像改画成灰度：红弧 + 灰度同时成立才判阵亡
        cv2.circle(frame, (cx, cy), 28, (128, 128, 128), -1)
        self.assertTrue(slot_portrait_is_gray(frame, arc_box))
        self.assertTrue(slot_is_downed(frame, arc_box))
        self.assertEqual(downed_slot_indices(frame, boxes), [2])

        # 纯黑（如隐私涂黑/无头像）不算灰度头像
        black = np.zeros((1079, 1919, 3), dtype=np.uint8)
        cv2.ellipse(black, (cx, cy), (34, 34), 0, -50, 50, (20, 20, 230), 4)
        black_state = inspect_slot(black, arc_box)
        self.assertTrue(black_state.red_arc)
        self.assertFalse(black_state.portrait_gray)
        self.assertFalse(slot_is_downed(black, arc_box))

        self.assertFalse(slot_is_downed(None, boxes[0]))
        self.assertFalse(slot_is_downed(frame, None))
        self.assertFalse(slot_portrait_is_gray(None, boxes[0]))
        self.assertIsNone(inspect_slot(None, boxes[0]))
        self.assertEqual(downed_slot_indices(None, boxes), [])
        self.assertEqual(downed_slot_indices(frame, None), [])
        self.assertEqual(downed_slot_indices(frame, [None, "bad", boxes[2]]), [2])

    def test_get_downed_slots_reads_frame_and_respects_config(self):
        task = FakeCombatTask()
        frame = np.full((1079, 1919, 3), (120, 90, 60), dtype=np.uint8)
        boxes = [SimpleNamespace(x=x, y=y, width=w, height=h)
                 for x, y, w, h in PARTY_SLOT_BOXES]
        for box in boxes:
            cv2.circle(frame, (box.x + box.width // 2, box.y + box.height // 2), 28,
                       (40, 80, 160), -1)
        target = boxes[1]
        cx = target.x + target.width // 2
        cy = target.y + target.height // 2
        cv2.circle(frame, (cx, cy), 28, (128, 128, 128), -1)
        cv2.ellipse(frame, (cx, cy), (34, 34), 0, -50, 50, (20, 20, 230), 4)
        task.char_box = lambda index: boxes[index] if 0 <= index < 4 else None
        task._current_frame = lambda: frame
        self.assertEqual(task.get_downed_slots(), [1])
        self.assertTrue(task.is_char_downed(1))
        self.assertFalse(task.is_char_downed(0))
        self.assertFalse(task.is_char_downed(9))
        self.assertFalse(task.is_char_downed(-1))
        # 真实帧直接传入时不再依赖缓存帧
        task._current_frame = lambda: None
        self.assertEqual(task.get_downed_slots(frame), [1])
        self.assertEqual(task.get_downed_slots(), [])
        # 关闭读屏 / 无帧一律保守返回空集
        task._current_frame = lambda: frame
        task.config["Party Downed Readout"] = False
        self.assertEqual(task.get_downed_slots(), [])
        task.config["Party Downed Readout"] = True
        task._current_frame = lambda: None
        self.assertEqual(task.get_downed_slots(), [])

    def test_team_state_uses_downed_slots_for_current_index(self):
        task = FakeCombatTask()
        frame = np.full((1079, 1919, 3), (120, 90, 60), dtype=np.uint8)
        boxes = [SimpleNamespace(x=x, y=y, width=w, height=h)
                 for x, y, w, h in PARTY_SLOT_BOXES]
        for box in boxes:
            cv2.circle(frame, (box.x + box.width // 2, box.y + box.height // 2), 28,
                       (40, 80, 160), -1)
        target = boxes[2]
        cx = target.x + target.width // 2
        cy = target.y + target.height // 2
        cv2.circle(frame, (cx, cy), 28, (128, 128, 128), -1)
        cv2.ellipse(frame, (cx, cy), (34, 34), 0, -50, 50, (20, 20, 230), 4)
        task.char_box = lambda index: boxes[index] if 0 <= index < 4 else None
        task._current_frame = lambda: frame
        task._slot_char_memory = ["char_a", "char_b", "char_c", "char_d"]
        # 2 号/4 号角标可见；1 号当前位无角标；3 号阵亡无角标（被红弧遮挡/隐藏）
        badge_boxes = (boxes[1], boxes[3])
        task._slot_badge_visible = lambda box: box in badge_boxes
        in_team, current_index, count = BaseCombatTask.get_team_state(task)
        self.assertTrue(in_team)
        self.assertEqual(current_index, 0)
        self.assertEqual(count, 4)
        self.assertEqual(task.get_downed_slots(), [2])

        # 1 号阵亡（无角标）+ 4 号当前位（无角标）：不排除阵亡槽位会落到 1 号（错误）
        task.get_downed_slots = lambda frame=None: [1]
        task._slot_badge_visible = lambda box: box in (boxes[0], boxes[2])
        in_team2, current_index2, count2 = BaseCombatTask.get_team_state(task)
        self.assertTrue(in_team2)
        self.assertEqual(current_index2, 3)
        self.assertEqual(count2, 4)

    def test_switch_selection_skips_downed_targets(self):
        task = FakeCombatTask()
        main, sub, healer, extra = build_team(
            task, classes=(CharA, CharB, CharC, CharD), current_index=0
        )
        task.get_downed_slots = lambda frame=None: [1]
        self.assertIs(task._choose_switch_target(main, has_intro=False), healer)
        self.assertFalse(task.switch_to_char(main, sub))
        self.assertTrue(task.has_log("warning", "阵亡/力竭"))
        self.assertIsNone(task.find_char(CharB, exclude=main))
        # 主 C + 副主 C 都在队时，阵亡的主 C 不能被当作处决让位目标
        task.get_downed_slots = lambda frame=None: [0]
        self.assertIs(task.get_execute_handoff_target(sub), extra)

    def test_switch_selection_skips_blocked_targets(self):
        task = FakeCombatTask()
        main, sub, healer, extra = build_team(
            task, classes=(CharA, CharB, CharC, CharD), current_index=0
        )
        task._switch_target_block_until = {1: time.time() + 60}
        self.assertIs(task._choose_switch_target(main, has_intro=False), healer)

    def test_switch_timeout_blocks_target_and_next_attempt_picks_other(self):
        task = FakeCombatTask()
        main, sub, healer, extra = build_team(
            task, classes=(CharA, CharB, CharC, CharD), current_index=0
        )
        task.press_switch_effect = False
        task.switch_time_out = 0.05
        task.switch_char_time_out = 0.05
        self.assertFalse(task.switch_next_char(main))
        self.assertTrue(task.has_log("warning", "切换角色超时"))
        self.assertIn(1, task._switch_target_block_until)
        self.assertGreater(task._switch_target_block_until[1], time.time())
        # 全局冷却结束后再切人：不能还选刚失败的 1 号位，应换 2 号位
        task._next_switch_allowed_at = 0.0
        task.press_switch_effect = True
        self.assertTrue(task.switch_next_char(main))
        switches = [e for e in task.events if isinstance(e, tuple) and e[0] == "switch"]
        self.assertEqual(switches[-1], ("switch", 2))

    def test_reset_and_combat_end_clear_switch_blocks(self):
        task = FakeCombatTask()
        main, sub, healer, extra = build_team(
            task, classes=(CharA, CharB, CharC, CharD), current_index=0
        )
        task._switch_target_block_until = {1: time.time() + 60}
        task.combat_end()
        self.assertEqual(task._switch_target_block_until, {})
        task._switch_target_block_until = {1: time.time() + 60}
        task.reset_combat_state("test")
        self.assertEqual(task._switch_target_block_until, {})


class ExecutePromptTest(unittest.TestCase):
    """2026-12-19 实机：处决提示读屏（F 键帽模板 + 红白圆环校验，只读）。"""

    @classmethod
    def setUpClass(cls):
        cls.frame = cv2.imread(str(FIXTURE_DIR / "combat_execute_prompt.png"))
        assert cls.frame is not None, "缺少 combat_execute_prompt.png 夹具"

    def test_ring_present_only_around_execute_prompt(self):
        # 实机帧：F 键帽 (929, 604, 29, 29) 外围有红环 + 白弧
        self.assertTrue(execute_prompt_ring_present(self.frame, (929, 604, 29, 29)))
        # 负例：侦探行令页 E 键帽（无红白环）、纯黑画面、非法输入
        tabs = cv2.imread(str(FIXTURE_DIR / "pass_tabs_chron.png"))
        self.assertIsNotNone(tabs)
        self.assertFalse(execute_prompt_ring_present(tabs, (400, 30, 29, 29)))
        black = np.zeros_like(self.frame)
        self.assertFalse(execute_prompt_ring_present(black, (929, 604, 29, 29)))
        self.assertFalse(execute_prompt_ring_present(None, (929, 604, 29, 29)))
        self.assertFalse(execute_prompt_ring_present(self.frame, None))
        self.assertFalse(execute_prompt_ring_present(self.frame, (929, 604, 0, 29)))
        # 两帧公测视频正样本同样通过圆环校验（原本是闪光负样本）
        for name, box in (
            ("combat_flash_fire_negative_n8_10606.jpg", (771, 693, 29, 29)),
            ("combat_flash_fire_negative_n8_10515.jpg", (868, 603, 29, 29)),
        ):
            image = cv2.imread(str(FIXTURE_DIR / name))
            self.assertIsNotNone(image, name)
            with self.subTest(fixture=name):
                self.assertTrue(execute_prompt_ring_present(image, box))

    def test_readscreen_hook_config_ring_filter_and_failure(self):
        task = FakeCombatTask()
        frame = self.frame
        box = SimpleNamespace(x=929, y=604, width=29, height=29, confidence=0.99, name=EXECUTE_PROMPT_FEATURE)
        task.config["Execute Prompt Feature"] = "custom_execute"
        task.config["Combat Feature Threshold"] = "0.75"
        with mock.patch.object(task, "find_feature", return_value=[box]) as find_feature:
            self.assertIs(task.find_execute_prompt(frame=frame), box)
            find_feature.assert_called_once_with(
                "custom_execute", x=0, y=0, to_x=1, to_y=1, threshold=0.75,
                frame=frame, limit=8, robust_fallback=False,
            )
        # 模板命中但周围没有红白圆环：不认处决提示
        black = np.zeros_like(frame)
        with mock.patch.object(task, "find_feature", return_value=[box]):
            self.assertIsNone(task.find_execute_prompt(frame=black))
            self.assertFalse(task.is_execute_prompt_visible(frame=black))
        # 模板缺失/读取异常：保守 False，只告警一次，不打断战斗
        task.config["Execute Prompt Feature"] = "missing_execute"
        with mock.patch.object(task, "find_feature", side_effect=ValueError("missing")):
            self.assertFalse(task.is_execute_prompt_visible(frame=frame))
            self.assertFalse(task.is_execute_prompt_visible(frame=frame))
        self.assertTrue(task.has_log("warning", "读取处决提示失败"))
        self.assertEqual(
            sum(1 for _lvl, text in task.logs if "读取处决提示失败" in text), 1
        )
        # 配置留空：不识别也不搜索
        task.config["Execute Prompt Feature"] = ""
        with mock.patch.object(task, "find_feature") as find_feature:
            self.assertFalse(task.is_execute_prompt_visible(frame=frame))
            find_feature.assert_not_called()


class QuickswapPrimitiveTest(unittest.TestCase):
    """合轴框架原语：按住左键切人（不发重试单击、finally 必松键）、队友查找与微切往返。"""

    def test_heavy_attack_and_switch_holds_mouse_across_switch_without_retry_click(self):
        task = FakeCombatTask(config={"React to Flash": False, "React to Flash Audio": False})
        main, sub, healer, extra = build_team(
            task, classes=(CharA, CharB, CharC, CharD), current_index=0
        )
        ok = main.heavy_attack_and_switch(
            hold_before_switch=0.01,
            hold_after_switch=0.01,
            fallback_hold=0.01,
            target=sub,
        )
        self.assertTrue(ok)
        self.assertTrue(sub.is_current_char)
        self.assertFalse(main.is_current_char)
        self.assertEqual(task.clicks, [], "按住左键切人期间不得调用 click() 提前打断左键按住状态")
        self.assertEqual(
            task.events,
            ["mouse_down", ("switch", sub.index), "mouse_up"],
            "必须保持 mouse_down 直到切人完成后再 mouse_up",
        )

    def test_heavy_attack_and_switch_always_releases_mouse_on_timeout_and_exception(self):
        # 1) 切人超时退避：仍不发 retry click，且 finally 必释放左键
        task = FakeCombatTask(config={"React to Flash": False, "React to Flash Audio": False})
        main, sub, healer = build_team(task, current_index=0)
        task.press_switch_effect = False
        task.switch_time_out = 0.06
        task.switch_char_time_out = 0.06
        ok = main.heavy_attack_and_switch(
            hold_before_switch=0.01,
            hold_after_switch=0.01,
            fallback_hold=0.01,
            target=sub,
        )
        self.assertFalse(ok)
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.events[0], "mouse_down")
        self.assertEqual(task.events[-1], "mouse_up")
        self.assertEqual(task.events.count("mouse_down"), task.events.count("mouse_up"))

        # 2) 切人途中离战抛 NotInCombatException：finally 必释放左键不卡键
        task2 = FakeCombatTask(config={"React to Flash": False, "React to Flash Audio": False})
        main2, sub2, _ = build_team(task2, current_index=0)
        orig_down = task2.mouse_down

        def leave_combat_after_down(*args, **kwargs):
            orig_down(*args, **kwargs)
            task2.combat = False

        task2.mouse_down = leave_combat_after_down
        with self.assertRaises(NotInCombatException):
            main2.heavy_attack_and_switch(
                hold_before_switch=0.01,
                hold_after_switch=0.01,
                fallback_hold=0.01,
                target=sub2,
            )
        self.assertEqual(task2.events, ["mouse_down", "mouse_up"])

    def test_find_char_and_quickswap_cast_and_return(self):
        task = FakeCombatTask(config={"React to Flash": False, "React to Flash Audio": False})
        main, sub, healer, extra = build_team(
            task, classes=(CharA, CharB, CharC, CharD), current_index=1
        )
        self.assertIs(sub.find_char(CharA), main)
        self.assertIs(sub.find_char("char_0"), main)
        self.assertIs(sub.find_char("CharC"), healer)
        self.assertIsNone(sub.find_char(CharB), "find_char 应排除自身")
        task._switch_target_block_until[main.index] = time.time() + 30
        self.assertIsNone(sub.find_char(CharA), "被超时屏蔽的队友不应返回")
        self.assertIs(sub.find_char(CharA, require_switchable=False), main)
        task._switch_target_block_until.clear()

        # 正常微切往返：sub -> main 执行脱手技 -> 切回 sub
        task.action_state = {"skill": True}
        acted = []
        returned = sub.quickswap_cast_and_return(
            main, action=lambda partner: acted.append((partner.name, task._performing_char is partner))
        )
        self.assertTrue(returned)
        self.assertEqual(acted, [("CharA", True)])
        self.assertTrue(sub.is_current_char)
        self.assertFalse(main.is_current_char)
        self.assertEqual(
            [e for e in task.events if isinstance(e, tuple)],
            [("switch", main.index), ("switch", sub.index)],
        )

        # 切回失败：停留在队友位，返回 False，调用方可通过 is_current_char 感知并让出控制权
        task2 = FakeCombatTask(config={"React to Flash": False, "React to Flash Audio": False})
        main2, sub2, _ = build_team(task2, current_index=1)
        task2.switch_time_out = 0.05
        task2.switch_char_time_out = 0.05
        orig_press = task2.press_switch

        def fail_return_switch(index):
            if index == sub2.index:
                return False
            return orig_press(index)

        task2.press_switch = fail_return_switch
        returned2 = sub2.quickswap_cast_and_return(main2, action=lambda p: None)
        self.assertFalse(returned2)
        self.assertFalse(sub2.is_current_char)
        self.assertTrue(main2.is_current_char)
        self.assertEqual(task2._next_switch_allowed_at, 0.0, "微切回切失败不应触发全局切人退避")
        self.assertNotIn(sub2.index, task2._switch_target_block_until, "微切回切失败不应把原角色屏蔽 8s")

    def test_heavy_attack_and_switch_post_switch_hold_skips_stale_execute_handoff(self):
        # 切人已成功切换到 healer 后，在 hold_after_switch（0.04s）等待松开左键期间，
        # 即使场上出现处决提示也不得拿着已下场的 sub 再次触发 ExecuteHandoffException 让位切人。
        task = FakeCombatTask(config={"React to Flash": False, "React to Flash Audio": False})
        main, sub, healer = build_team(task, current_index=1)
        task.action_state = {"execute": False}

        class _HoldSwitchSub(CharB):
            def do_perform(self):
                self.heavy_attack_and_switch(
                    hold_before_switch=0.01,
                    hold_after_switch=0.04,
                    target=healer,
                )

        sub_hold = _HoldSwitchSub(task, 1, char_name="char_1", char_type=CharType.SUB_DPS)
        sub_hold.is_current_char = True
        task.chars[1] = sub_hold

        orig_press_switch = task.press_switch

        def press_and_show_execute(index):
            ok = orig_press_switch(index)
            if ok and index == healer.index:
                task.action_state["execute"] = True
                task._last_execute_handoff_poll = 0.0
            return ok

        task.press_switch = press_and_show_execute
        sub_hold.perform()
        self.assertTrue(healer.is_current_char, "应停留在目标 healer 位，不得被已下场旧角色误让位抢切")
        self.assertFalse(main.is_current_char)
        self.assertEqual([e for e in task.events if isinstance(e, tuple)], [("switch", healer.index)])
        self.assertEqual(task.events, ["mouse_down", ("switch", healer.index), "mouse_up"])
        self.assertIsNone(task._performing_char)


class HudStateAndInterruptTest(unittest.TestCase):
    """战斗 HUD 读屏（E/Q 冷却、血条金色护盾、灰姑娘淬火态）与闪光打断缩短 buff 重访测试。"""

    def test_real_fixtures_skill_ultimate_and_shield_readout(self):
        expected = [
            ("combat_hud.png", True, ULTIMATE_STATE_COOLDOWN, False, False),
            ("combat_hud_energy_full.png", True, ULTIMATE_STATE_READY, False, False),
            ("combat_hud_energy_partial.png", True, ULTIMATE_STATE_READY, False, False),
            ("combat_hud_full_ammo.png", True, ULTIMATE_STATE_READY, False, False),
            ("daily_training_combat.png", True, ULTIMATE_STATE_READY, False, False),
            ("combat_execute_prompt.png", True, ULTIMATE_STATE_COOLDOWN, False, False),
            ("combat_party_exhausted.png", True, ULTIMATE_STATE_COOLDOWN, False, False),
        ]
        for filename, exp_e, exp_q, exp_quenched, exp_shield in expected:
            with self.subTest(fixture=filename):
                frame = cv2.imread(str(FIXTURE_DIR / filename))
                self.assertIsNotNone(frame, filename)
                state = inspect_combat_hud(frame)
                self.assertIsNotNone(state, f"{filename} 应命中 [Q] 锚点")
                self.assertEqual(state.skill_ready, exp_e)
                self.assertEqual(state.ultimate_state, exp_q)
                self.assertEqual(state.cinderella_quenched, exp_quenched)
                self.assertEqual(state.has_shield, exp_shield)

        # 非战斗主世界画面返回 None（不误报）
        world = cv2.imread(str(FIXTURE_DIR / "main_world.png"))
        self.assertIsNotNone(world)
        self.assertIsNone(inspect_combat_hud(world))

        # 接入 BaseCombatTask.action_available：Q 冷却/充能暗态返回 False，就绪返回 True
        task = FakeBlindCombatTask(config={"React to Flash": False, "React to Flash Audio": False})
        exh_frame = cv2.imread(str(FIXTURE_DIR / "combat_party_exhausted.png"))
        task._current_frame = lambda: exh_frame
        self.assertTrue(task.action_available("skill"))
        self.assertFalse(task.action_available("ultimate"), "Q 读秒 1.1 时应判不可用")
        ready_frame = cv2.imread(str(FIXTURE_DIR / "combat_hud_energy_full.png"))
        task._current_frame = lambda: ready_frame
        self.assertTrue(task.action_available("ultimate"), "Q 亮圈就绪时应判可用")

    def test_synthetic_e_cd_shield_and_cinderella_quenched_detection(self):
        # 用真实 [Q] 键帽贴到 1080p 暗色画布上构造可控测试帧，验证 E 冷却、护盾与灰姑娘淬火态
        q_tpl = cv2.imread(str(ROOT / "assets" / "templates" / "combat_ultimate_q_1920x1080_1651_982.png"))
        self.assertIsNotNone(q_tpl)
        base = np.full((1080, 1920, 3), 60, dtype=np.uint8)
        th, tw = q_tpl.shape[:2]
        base[982 : 982 + th, 1651 : 1651 + tw] = q_tpl

        # 1) E 暗化（冷却）、无护盾、Q 暗圆
        st_cd = inspect_combat_hud(base)
        self.assertIsNotNone(st_cd)
        self.assertFalse(st_cd.skill_ready)
        self.assertEqual(st_cd.ultimate_state, ULTIMATE_STATE_COOLDOWN)
        self.assertFalse(st_cd.has_shield)
        self.assertFalse(st_cd.cinderella_quenched)

        task = FakeBlindCombatTask(config={"React to Flash": False, "React to Flash Audio": False})
        task._current_frame = lambda: base
        self.assertFalse(task.action_available("skill"), "E 图标暗化冷却时应判不可用")

        # 2) 加血条左侧金色护盾 + 灰姑娘金色长枪条 + Q 内圆白色马车图标（无强外环）
        quenched_frame = base.copy()
        # 血条左 1/3 金色护盾（BGR=(110, 210, 240) -> HSV 约 H=23, S=138, V=240）
        quenched_frame[997:1011, 785:900] = (110, 210, 240)
        # 灰姑娘金色长枪条（BGR=(50, 165, 245) -> HSV 约 H=18, S=203, V=245）
        quenched_frame[925:985, 780:1140] = (50, 165, 245)
        # Q 内圆中心 (1702, 982) 画白色马车图标轮廓（约占内圆 15%）
        cv2.circle(quenched_frame, (1702, 982), 11, (245, 245, 245), -1)
        st_q = inspect_combat_hud(quenched_frame)
        self.assertIsNotNone(st_q)
        self.assertTrue(st_q.has_shield)
        self.assertEqual(st_q.ultimate_state, ULTIMATE_STATE_QUENCHED)
        self.assertTrue(st_q.cinderella_quenched)
        self.assertTrue(st_q.ultimate_ready)

        # 3) 灰姑娘非淬火读秒（Q 内圆仅极小数字亮像素）
        nonq_frame = base.copy()
        nonq_frame[925:985, 780:1140] = (50, 165, 245)
        cv2.circle(nonq_frame, (1702, 982), 4, (240, 240, 240), -1)
        st_nonq = inspect_combat_hud(nonq_frame)
        self.assertIsNotNone(st_nonq)
        self.assertEqual(st_nonq.ultimate_state, ULTIMATE_STATE_COOLDOWN)
        self.assertFalse(st_nonq.cinderella_quenched)

        # 4) fresh=True 先经 next_frame 抓新帧：缓存帧仍是 ready、新帧已 quenched 时必须读到新状态
        #    （灰姑娘 Q 决策先验新帧，避免拿上一帧旧画面把二段 Q 误判成一段 Q）
        ready_frame = cv2.imread(str(FIXTURE_DIR / "combat_hud_energy_full.png"))
        self.assertIsNotNone(ready_frame)
        task_fresh = FakeBlindCombatTask(
            config={"React to Flash": False, "React to Flash Audio": False}
        )
        task_fresh._current_frame = lambda: ready_frame
        task_fresh.next_frame = lambda: quenched_frame
        self.assertEqual(task_fresh.get_hud_ultimate_state(), ULTIMATE_STATE_READY)
        self.assertEqual(task_fresh.get_hud_ultimate_state(fresh=True), ULTIMATE_STATE_QUENCHED)
        self.assertTrue(task_fresh.is_cinderella_quenched(fresh=True))
        self.assertFalse(task_fresh.is_cinderella_quenched())

    def test_missing_q_template_is_retried_instead_of_cached_as_failure(self):
        from tasks.combat import hud_state
        tpl = np.full((8, 10), 200, dtype=np.uint8)
        with mock.patch.object(hud_state, "_Q_TEMPLATE_CACHE", None), \
                mock.patch.object(hud_state.cv2, "imread", side_effect=[None, tpl]) as imread:
            self.assertIsNone(hud_state._load_q_keycap_template())
            self.assertIs(hud_state._load_q_keycap_template(), tpl)
        self.assertEqual(imread.call_count, 2)

    def test_flash_interrupt_count_and_short_buff_retry(self):
        task = FakeCombatTask(config={"React to Flash": True, "React to Flash Audio": False})
        healer = CharC(task, 2, char_name="char_c", char_type=CharType.HEALER, buff_time=45.0)
        task.chars = [None, None, healer, None]
        self.assertEqual(task.flash_interrupt_count(("dodge",)), 0)
        before = healer.flash_interrupt_count(("dodge",))
        self.assertEqual(task._trigger_flash_action("red", "visual"), "red")
        self.assertEqual(task.flash_interrupt_count(("dodge",)), 1)
        self.assertTrue(healer.was_interrupted_since(before, ("dodge",)))
        healer.mark_buff_with_verification(interrupted=True, retry_seconds=7.0)
        self.assertTrue(healer.has_buff(), "短重访期仍应避免立刻鬼畜回切")
        remaining = task._buff_remaining(healer)
        self.assertGreater(remaining, 5.0)
        self.assertLessEqual(remaining, 7.5, f"被打断后不应记满 45s，应缩短至 ~7s: {remaining:.2f}s")


class FlashRecoveryAndRetryTest(unittest.TestCase):
    """闪避/化解后摇保护窗、蓄力打断提前松开与重蓄、HUD 读屏确认防吞键补按测试。"""

    def test_flash_recovery_guard_waits_and_records_freeze(self):
        slept: list[float] = []
        sent: list[str] = []
        task = FakeBlindCombatTask(
            config={
                "React to Flash": True,
                "React to Flash Audio": False,
                "Dodge Recovery Seconds": 0.35,
                "Parry Recovery Seconds": 0.45,
            }
        )
        task.send_hotkey = lambda key: sent.append(key)

        def fake_combat_sleep(sec, *, stop_on_interrupt=None):
            slept.append(float(sec))
            time.sleep(0.01)  # 让 wall-clock 真实前进以验证 add_freeze_duration 写入
            # 模拟等待完成，清掉时间戳以防真实时钟未推进导致重复循环
            task._last_flash_reaction_at.clear()
            return False

        task.combat_sleep = fake_combat_sleep

        # 刚触发黄光化解（0.45s 保护窗）
        char = CharA(task, 0, char_name="char_a", char_type=CharType.MAIN_DPS)
        timer_start = time.time() - 0.1
        self.assertEqual(task._trigger_flash_action("yellow", "visual"), "yellow")
        self.assertEqual(sent, ["right"], "化解本身不应等待保护窗")
        rem = task.flash_recovery_remaining()
        self.assertGreater(rem, 0.35)
        self.assertLessEqual(rem, 0.46)

        # 发 E 战技前先等待保护窗并计入 freeze_durations
        self.assertTrue(task.send_action_key("skill", char))
        self.assertEqual(len(slept), 1)
        self.assertGreater(slept[0], 0.35)
        self.assertEqual(sent, ["right", "e"])
        self.assertTrue(task.freeze_durations, "后摇等待应计入 freeze_durations 不扣站场时间")
        # 配置为 0 时关闭等待
        task.config["Dodge Recovery Seconds"] = 0.0
        task._last_flash_reaction_at["dodge"] = time.time()
        slept.clear()
        self.assertEqual(task.wait_for_flash_recovery(("dodge",)), 0.0)
        self.assertEqual(slept, [])
        # timer_start 仅确认 freeze 减免公式有效
        self.assertGreaterEqual(task.time_elapsed_accounting_for_freeze(timer_start), 0.0)

    def test_hold_action_key_releases_early_on_flash_interrupt(self):
        events: list[str] = []
        polls = {"n": 0}
        task = FakeBlindCombatTask(
            config={
                "React to Flash": True,
                "React to Flash Audio": False,
                "Dodge Recovery Seconds": 0.0,
                "Parry Recovery Seconds": 0.0,
            }
        )
        task.send_key_down = lambda k: events.append(f"down:{k}")
        task.send_key_up = lambda k: events.append(f"up:{k}")
        task.send_hotkey = lambda k: events.append(f"tap:{k}")
        task.sleep = lambda sec: None

        def fake_poll_flash(frame=None):
            polls["n"] += 1
            if polls["n"] == 2:
                return task._trigger_flash_action("red", "visual")
            return None

        task.poll_flash = fake_poll_flash
        ok = task.hold_action_key("skill", 1.2)
        self.assertTrue(ok)
        self.assertTrue(task._last_hold_interrupted, "长按期间触发闪避应标记为被打断")
        self.assertEqual(polls["n"], 2, "触发闪避后应立刻提前结束等待，而不是空按完 1.2s")
        self.assertEqual(events, ["down:e", "tap:lshift", "up:e"])

    def test_heavy_attack_early_release_and_single_retry_on_interrupt(self):
        events: list[str] = []
        polls = {"n": 0}
        task = FakeBlindCombatTask(
            config={
                "React to Flash": True,
                "React to Flash Audio": False,
                "Dodge Recovery Seconds": 0.0,
                "Parry Recovery Seconds": 0.0,
            }
        )
        task.mouse_down = lambda: events.append("mouse_down")
        task.mouse_up = lambda: events.append("mouse_up")
        task.send_hotkey = lambda k: events.append(f"tap:{k}")
        task.sleep = lambda sec: None

        # 第 1 次蓄力途中触发红光闪避 → 提前松开并重蓄 1 次（第 2 次无打断）
        def fake_poll_once(frame=None):
            polls["n"] += 1
            if polls["n"] == 2:
                return task._trigger_flash_action("red", "visual")
            return None

        task.poll_flash = fake_poll_once
        char = CharA(task, 0, char_name="char_a", char_type=CharType.MAIN_DPS)
        char.heavy_attack(0.6)
        self.assertEqual(events.count("mouse_down"), 2)
        self.assertEqual(events.count("mouse_up"), 2)
        self.assertEqual(events[:4], ["mouse_down", "tap:lshift", "mouse_up", "mouse_down"])

        # 持续被闪避打断也最多重蓄 1 次（共 2 次），不死循环
        events.clear()
        task.poll_flash = lambda frame=None: task._trigger_flash_action("red", "visual")
        char.heavy_attack(0.6)
        self.assertEqual(events.count("mouse_down"), 2)
        self.assertEqual(events.count("mouse_up"), 2)

        # 关闭重蓄时仅提前松开 1 次
        events.clear()
        char.heavy_attack(0.6, retry_on_interrupt=False)
        self.assertEqual(events.count("mouse_down"), 1)
        self.assertEqual(events.count("mouse_up"), 1)

    def test_press_action_retries_when_hud_skill_still_ready(self):
        presses: list[str] = []
        # 每次发键后：前 2 次 HUD 仍亮起（被吞），第 3 次发键后才暗化进入 CD
        skill_ready = {"val": True}
        task = FakeBlindCombatTask(
            config={
                "React to Flash": False,
                "React to Flash Audio": False,
                "Dodge Recovery Seconds": 0.0,
                "Parry Recovery Seconds": 0.0,
            }
        )
        task.get_hud_skill_ready = lambda frame=None: skill_ready["val"]

        def fake_send(key):
            presses.append(key)
            if len(presses) >= 3:
                skill_ready["val"] = False

        task.send_hotkey = fake_send
        task.sleep = lambda sec: None
        task.next_frame = lambda: np.zeros((10, 10, 3), dtype=np.uint8)
        char = CharA(task, 0, char_name="char_a", char_type=CharType.MAIN_DPS)
        char.CONFIRM_PRESS_INTERVAL = 0.0  # 加速离线测试，避免真实 sleep

        self.assertTrue(char.click_skill(time_out=0.5))
        self.assertEqual(presses, ["e", "e", "e"], "HUD 显示未进 CD 时应忽略盲发冷却自动补按")

    def test_press_action_ultimate_quenched_transition_stops_immediately(self):
        presses: list[str] = []
        # 发键前为 ready，发键后跃迁为 quenched（灰姑娘一段 Q 进淬火）→ 立即返回 True 不连按第二次 Q
        ult_state = {"val": ULTIMATE_STATE_READY}
        task = FakeBlindCombatTask(
            config={
                "React to Flash": False,
                "React to Flash Audio": False,
                "Dodge Recovery Seconds": 0.0,
                "Parry Recovery Seconds": 0.0,
            }
        )
        task.get_hud_ultimate_state = lambda frame=None: ult_state["val"]

        def fake_send(key):
            presses.append(key)
            ult_state["val"] = ULTIMATE_STATE_QUENCHED

        task.send_hotkey = fake_send
        task.sleep = lambda sec: None
        char = CharA(task, 0, char_name="char_a", char_type=CharType.MAIN_DPS)
        self.assertTrue(char.click_ultimate(time_out=0.5))
        self.assertEqual(presses, ["q"], "ready->quenched 跃迁代表大招成功，绝不能连按退出淬火")

        # 若 Q 被吞仍停留在 ready：同一次调用内绝不补按（读屏滞后时连按 Q 会提前退淬火/空开大），
        # 超时返回 False；由下一次先验后按的调用重新决策（清掉上一次盲发时间戳模拟新轮次）
        presses.clear()
        task._blind_action_sent_at.clear()
        ult_state["val"] = ULTIMATE_STATE_READY
        task.send_hotkey = lambda key: presses.append(key)
        task.next_frame = lambda: np.zeros((10, 10, 3), dtype=np.uint8)
        char.CONFIRM_PRESS_INTERVAL = 0.0
        self.assertFalse(char.click_ultimate(time_out=0.08))
        self.assertEqual(presses, ["q"], "Q 状态未变时绝不自动补按，只发一次键")

        # 下一次独立调用（重新先验后按）可以再试一次；这次按键生效进入 cooldown 即确认成功
        presses.clear()
        task._blind_action_sent_at.clear()
        ult_state["val"] = ULTIMATE_STATE_READY

        def fake_send_effective(key):
            presses.append(key)
            ult_state["val"] = ULTIMATE_STATE_COOLDOWN

        task.send_hotkey = fake_send_effective
        self.assertTrue(char.click_ultimate(time_out=0.5))
        self.assertEqual(presses, ["q"], "下一轮重新决策只按一次，进入 cooldown 即成功")

    def test_press_action_ultimate_never_represses_during_hud_lag(self):
        # 读屏滞后（大招动画/状态未刷新）：Q 发键后连续多帧仍读成 ready，之后才变 quenched。
        # 旧实现每 0.1s 补按一次 Q，灰姑娘会直接按出二段 Q 提前退淬火；现在最多按一次只等新帧。
        presses: list[str] = []
        state = {"after_press_reads": 0, "pressed": False}
        task = FakeBlindCombatTask(
            config={
                "React to Flash": False,
                "React to Flash Audio": False,
                "Dodge Recovery Seconds": 0.0,
                "Parry Recovery Seconds": 0.0,
            }
        )

        def read_state(frame=None, fresh=False):
            if not state["pressed"]:
                return ULTIMATE_STATE_READY
            state["after_press_reads"] += 1
            if state["after_press_reads"] <= 4:
                return ULTIMATE_STATE_READY  # 发键后前 4 次读屏仍是旧状态（滞后）
            return ULTIMATE_STATE_QUENCHED

        task.get_hud_ultimate_state = read_state

        def fake_send(key):
            presses.append(key)
            state["pressed"] = True

        task.send_hotkey = fake_send
        task.sleep = lambda sec: None
        task.next_frame = lambda: np.zeros((10, 10, 3), dtype=np.uint8)
        char = CharA(task, 0, char_name="char_a", char_type=CharType.MAIN_DPS)
        char.CONFIRM_PRESS_INTERVAL = 0.0

        self.assertTrue(char.click_ultimate(time_out=0.5))
        self.assertEqual(presses, ["q"], "读屏滞后时 Q 只能按一次，绝不能补按")
        self.assertGreaterEqual(state["after_press_reads"], 5, "确认必须轮询到新帧上的状态跃迁")

    def test_press_action_ultimate_timeout_under_lag_returns_false_without_repress(self):
        presses: list[str] = []
        task = FakeBlindCombatTask(
            config={
                "React to Flash": False,
                "React to Flash Audio": False,
                "Dodge Recovery Seconds": 0.0,
                "Parry Recovery Seconds": 0.0,
            }
        )
        task.get_hud_ultimate_state = lambda frame=None, fresh=False: ULTIMATE_STATE_READY
        task.send_hotkey = lambda key: presses.append(key)
        task.sleep = lambda sec: None
        task.next_frame = lambda: np.zeros((10, 10, 3), dtype=np.uint8)
        char = CharA(task, 0, char_name="char_a", char_type=CharType.MAIN_DPS)
        char.CONFIRM_PRESS_INTERVAL = 0.0

        self.assertFalse(char.click_ultimate(time_out=0.06))
        self.assertEqual(presses, ["q"], "读屏始终未确认时只按一次并返回 False，不自动补按")

    def test_press_action_ultimate_expected_state_guard_blocks_mismatch(self):
        # 先验后按：发键前刷新帧读到的 Q 三态与期望不符时一次都不按（不空开大/不误退淬火）
        presses: list[str] = []
        task = FakeBlindCombatTask(
            config={
                "React to Flash": False,
                "React to Flash Audio": False,
                "Dodge Recovery Seconds": 0.0,
                "Parry Recovery Seconds": 0.0,
            }
        )
        read_state = {"n": 0}

        def get_state(frame=None, fresh=False):
            if read_state["n"] == 0:
                return ULTIMATE_STATE_QUENCHED
            return ULTIMATE_STATE_COOLDOWN

        def fake_send(key):
            presses.append(key)
            read_state["n"] += 1

        task.get_hud_ultimate_state = get_state
        task.send_hotkey = fake_send
        task.next_frame = lambda: np.zeros((10, 10, 3), dtype=np.uint8)
        char = CharA(task, 0, char_name="char_a", char_type=CharType.MAIN_DPS)
        char.CONFIRM_PRESS_INTERVAL = 0.0

        # 期望 ready（一段 Q）但当前读屏是 quenched（已在淬火态）→ 不得按 Q 退淬火
        self.assertFalse(char.click_ultimate(time_out=0.2, expected_states=(ULTIMATE_STATE_READY,)))
        self.assertEqual(presses, [], "状态不匹配时不得发 Q")
        # 期望 quenched（二段 Q）→ 允许按一次，按后跃迁为 cooldown 即确认成功
        self.assertTrue(char.click_ultimate(time_out=0.2, expected_states=(ULTIMATE_STATE_QUENCHED,)))
        self.assertEqual(presses, ["q"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
