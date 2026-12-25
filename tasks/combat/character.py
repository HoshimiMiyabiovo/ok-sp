"""自动战斗角色基类与角色定位、切换优先级定义。

仿照 ok-ww 的 BaseChar / CharType / SwitchPriority：
- 角色类只负责「在场这段时间做什么」（覆写 do_perform）；
- 所有输入、读屏、计时都通过 self.task（BaseCombatTask）完成，
  因此可以用纯 Python 的 fake task 离线干跑（见 tests/test_combat.py）；
- 角色类状态只放实例字段；自动战斗重开时由任务重建/重置，等价于「这一场战斗」。
"""

from __future__ import annotations

import time
from enum import IntEnum, StrEnum
from typing import TYPE_CHECKING, Any

from ok import Logger

if TYPE_CHECKING:
    from tasks.combat.base_task import BaseCombatTask

logger = Logger.get_logger(__name__)

SKILL_TIME_OUT = 15
GAUGE_FULL_EPSILON = 0.99
# 公测是 4 人队（左下轮盘 4 个固定槽位：顶/左/底/右对应 1/2/3/4，任意槽位均可成为当前位）。
TEAM_SIZE = 4


class CharType(StrEnum):
    """角色定位。"""

    MAIN_DPS = "MainDps"
    SUB_DPS = "SubDps"
    HEALER = "Healer"


class SwitchPriority(IntEnum):
    """切人优先级：数值越大越优先；NO 表示禁止切到该角色。"""

    NO = 0
    LOW = 100
    NORMAL = 200
    HIGH = 300
    MUST = 400


DEFAULT_BUFF_TIME_BY_TYPE = {
    CharType.MAIN_DPS: 14.0,
    CharType.SUB_DPS: 14.0,
    CharType.HEALER: 28.0,
}


def get_default_buff_time(char_type=CharType.MAIN_DPS) -> float:
    try:
        return float(DEFAULT_BUFF_TIME_BY_TYPE[CharType(char_type or CharType.MAIN_DPS)])
    except ValueError:
        return 0.0


class BaseChar:
    """角色基类：默认保守输出轴 + 动作/状态/切人 API。

    子类通常覆写 ``do_perform`` 写自己的输出轴；``perform`` 壳不要覆写。
    动作类辅助方法（click / continues_normal_attack / click_skill / hold_skill /
    click_ultimate / click_extra / heavy_attack / execute / dodge / switch_next_char）
    都走 ``self.task``，自定义角色代码不应直接向 task 发裸按键。
    """

    HEALER_FULL_GAUGE_SWITCH_LOCKOUT = 16.0
    DEFAULT_PERFORM_WINDOW = 6.0
    CONFIRM_PRESS_INTERVAL = 0.1

    def __init__(
        self,
        task: "BaseCombatTask",
        index: int,
        char_name: str | None = None,
        confidence: float = 1.0,
        char_type=CharType.MAIN_DPS,
        buff_time: float | None = None,
    ):
        self.task = task
        self.index = index
        self.char_name = char_name
        self.confidence = confidence
        self.last_switch_time = -1.0
        self.last_switch_in_time = -1.0
        self.last_full_gauge_switch_time = -1.0
        self.last_outro_time = -1.0
        self.last_buff_time = -1.0
        self.last_perform = 0.0
        self.has_intro = False
        self.has_sub_dps_intro = False
        self.is_current_char = False
        self.current_gauge = 0.0
        self.intro_motion_freeze_duration = 0.9
        self.perform_window = self.DEFAULT_PERFORM_WINDOW
        self._char_type = CharType.MAIN_DPS
        self._buff_time_configured = False
        self._buff_time = 0.0
        self.set_char_type(char_type)
        self.set_buff_time(buff_time)
        self.logger = Logger.get_logger(self.name)

    # ---------------- 身份与定位 ----------------

    @property
    def name(self) -> str:
        return self.__class__.__name__

    def __repr__(self) -> str:
        return self.__class__.__name__

    __str__ = __repr__

    def __eq__(self, other) -> bool:
        if isinstance(other, BaseChar):
            return self.name == other.name and self.index == other.index
        return NotImplemented

    def set_char_type(self, char_type=CharType.MAIN_DPS):
        self._char_type = CharType(char_type or CharType.MAIN_DPS)
        if not self._buff_time_configured:
            self._buff_time = get_default_buff_time(self._char_type)

    def get_char_type(self) -> CharType:
        return self._char_type

    @property
    def char_type(self) -> CharType:
        return self.get_char_type()

    def set_buff_time(self, buff_time=None):
        self._buff_time_configured = buff_time is not None
        if buff_time is None:
            self._buff_time = get_default_buff_time(self.char_type)
        else:
            self._buff_time = float(buff_time)

    def get_buff_time(self) -> float:
        return self._buff_time

    @property
    def buff_time(self) -> float:
        return self.get_buff_time()

    @property
    def is_healer(self) -> bool:
        return self.char_type == CharType.HEALER

    @property
    def is_main_dps(self) -> bool:
        return self.char_type == CharType.MAIN_DPS

    @property
    def is_sub_dps(self) -> bool:
        return self.char_type == CharType.SUB_DPS

    # ---------------- 状态与计时 ----------------

    def reset_state(self):
        """重读队伍后重置的瞬时状态；持久字段（冷却/定位）不在这里清。"""
        self.has_intro = False
        self.has_sub_dps_intro = False
        self.current_gauge = 0.0
        self.last_full_gauge_switch_time = -1.0

    def mark_buff_applied(self, timestamp: float | None = None):
        """记录角色已完成一轮增益/技能轴（在无切人槽读数时避免辅助/奶妈永远被判 unbuffed）。"""
        ts = time.time() if timestamp is None else float(timestamp)
        self.last_buff_time = ts
        history = getattr(self.task, "_char_buff_history", None)
        if isinstance(history, dict) and self.char_name:
            history[self.char_name] = ts

    def has_buff(self) -> bool:
        return (
            self.buff_time > 0
            and self.last_buff_time > 0
            and self.time_elapsed_accounting_for_freeze(self.last_buff_time) < self.buff_time
        )

    def has_all_buff(self) -> bool:
        """入场时其余队友（4 人队为 3 名）的限时 buff 是否都还在。"""
        if not self.has_intro:
            return False
        other_chars = [c for c in getattr(self.task, "chars", []) if c is not None and c is not self]
        return len(other_chars) == TEAM_SIZE - 1 and all(c.buff_time > 0 and c.has_buff() for c in other_chars)

    def add_freeze_duration(self, start, duration=-1.0, freeze_time=0.1):
        self.task.add_freeze_duration(start, duration, freeze_time)

    def time_elapsed_accounting_for_freeze(self, start, intro_motion_freeze=False) -> float:
        return self.task.time_elapsed_accounting_for_freeze(start, intro_motion_freeze)

    # ---------------- 输出轴入口 ----------------

    def perform(self):
        """BaseCombatTask.run_combat_round 在当前角色在场时调用（AutoCombatTask / OneDragonTask 共用）；子类覆写 do_perform。"""
        self.last_perform = time.time()
        self.do_perform()
        self.logger.debug(f"perform done index={self.index}")

    def do_perform(self):
        """默认保守输出轴：技能可用就放，否则普攻填充；结束交棒。

        真实角色的技能顺序/资源判定应覆写本方法，用读屏锚点控制循环，
        每个 while 必须有时间上限（参考 ok-ww 的角色轴写法）。
        """
        start = time.time()
        buff_applied = False
        while self.time_elapsed_accounting_for_freeze(start) < self.perform_window:
            if self.click_ultimate(time_out=0.5):
                buff_applied = True
                continue
            if self.click_skill(time_out=0.5):
                buff_applied = True
                continue
            if self.is_switch_gauge_full():
                break
            self.click()
            self.sleep(0.1)
        if buff_applied and not self.is_main_dps:
            self.mark_buff_applied()
        self.switch_next_char()

    def on_combat_end(self, chars):
        """战斗结束时角色可选的收尾清理；默认空。"""
        pass

    # ---------------- 普攻 / 重击 / 闪避 ----------------

    def click(self, *args: Any, **kwargs: Any):
        return self.task.click(*args, **kwargs)

    def click_with_interval(self, interval: float = 0.1):
        self.click()
        self.sleep(interval)

    def normal_attack(self):
        self.check_combat()
        self.click()

    def heavy_attack(self, duration: float = 0.6):
        self.check_combat()
        self.logger.debug("heavy attack start")
        self.task.mouse_down()
        try:
            self.sleep(duration)
        finally:
            self.task.mouse_up()
        self.logger.debug("heavy attack end")

    def dodge(self):
        """闪避（默认 Shift）。"""
        return self.send_action_key("dodge")

    def parry(self):
        """化解/弹反（默认鼠标右键），黄光时使用。"""
        return self.send_action_key("parry")

    def execute(self) -> bool:
        """处决（默认 F）：仅当 action_available('execute') 为真（处决提示可见且冷却结束）才按 F。

        2026-12-19 起取消 execute 盲发：识别不到 F 键帽 + 红白圆环提示时不发键；
        未配置处决键时 send_action_key 返回 False 并告警。"""
        if not self.action_available("execute"):
            return False
        return self.send_action_key("execute")

    def continues_normal_attack(
        self, duration: float, interval: float = 0.1, after_sleep: float = 0,
        until_full_gauge: bool = False,
    ):
        """持续普攻一段时间；到时间或 full gauge 立即返回。"""
        start = time.time()
        while time.time() - start < duration:
            if until_full_gauge and self.is_switch_gauge_full():
                break
            self.click()
            self.sleep(interval)
        if after_sleep > 0:
            self.sleep(after_sleep)

    def continues_click_until(self, condition, time_out: float, interval: float = 0.1) -> bool:
        """普攻直到 condition 为真或超时；time_out<=0 只判断一次不点击。"""
        if time_out <= 0:
            return bool(condition())
        start = time.time()
        while time.time() - start < time_out:
            if condition():
                return True
            self.click()
            self.sleep(interval)
        return bool(condition())

    # ---------------- 技能动作 ----------------

    def action_available(self, action: str) -> bool:
        return bool(self.task.action_available(action, self))

    def skill_available(self) -> bool:
        return self.action_available("skill")

    def ultimate_available(self) -> bool:
        return self.action_available("ultimate")

    def extra_available(self) -> bool:
        return self.action_available("extra")

    def send_action_key(self, action: str) -> bool:
        return bool(self.task.send_action_key(action, self))

    def hold_action_key(self, action: str, duration: float) -> bool:
        return bool(self.task.hold_action_key(action, duration, self))

    def _press_action(self, action: str, time_out: float) -> bool:
        """按下动作键并确认它进入不可用（终态兜底），不能被按键被吞时干等。

        time_out <= 0：只按一次，不确认，返回是否按下。
        """
        if not self.action_available(action):
            return False
        if time_out <= 0:
            self.send_action_key(action)
            return True
        start = time.time()
        last_press = 0.0
        pressed = False
        while time.time() - start < time_out:
            now = time.time()
            if now - last_press >= self.CONFIRM_PRESS_INTERVAL:
                self.send_action_key(action)
                last_press = now
                pressed = True
            if not self.action_available(action):
                return True
            frame = self.task.next_frame()
            poll_flash = getattr(self.task, "poll_flash", None)
            if callable(poll_flash):
                poll_flash(frame)
            self.sleep(0.02)
        if pressed:
            self.logger.warning(f"{self} {action} 按下后仍显示可用（{time_out:.1f}s 超时）")
        return False

    def click_skill(self, time_out: float = 1.5) -> bool:
        """释放技能并确认生效（默认对应 ok-ww 的 click_resonance）。"""
        return self._press_action("skill", time_out)

    def hold_skill(self, duration: float = 1.0, require_available: bool = True) -> bool:
        """长按 E 战技 duration 秒（部分角色长按 E 为蓄力/第二形态）。

        require_available=True 时与 click_skill 一样先要求 action_available('skill')；
        侦探强化长按 E 由满能量读屏单独门控、游戏内 E 本身没有 CD，调用方传
        require_available=False，避免被 Assumed Action Cooldown 的盲发防连按间隔挡住。
        """
        if require_available and not self.skill_available():
            return False
        return self.hold_action_key("skill", duration)

    def click_ultimate(self, time_out: float = 2.0) -> bool:
        """释放终结技/大招（默认对应 ok-ww 的 click_liberation）。"""
        if not self.task.use_ultimate():
            return False
        return self._press_action("ultimate", time_out)

    def click_extra(self, time_out: float = 1.0) -> bool:
        """释放额外动作（默认对应 ok-ww 的 click_echo；召唤型可传 time_out=0）。"""
        return self._press_action("extra", time_out)

    # ---------------- 切换槽（对应 ok-ww 协奏值） ----------------

    def get_switch_gauge(self) -> float:
        if self.is_current_char:
            self.current_gauge = self.task.get_switch_gauge()
        return self.current_gauge

    def is_switch_gauge_full(self) -> bool:
        if self.current_gauge >= GAUGE_FULL_EPSILON:
            return True
        self.current_gauge = self.task.get_switch_gauge()
        return self.current_gauge >= GAUGE_FULL_EPSILON

    def get_switch_priority(self, current_char=None, has_intro: bool = False,
                           target_low_con: bool = False) -> SwitchPriority:
        """切人投票；覆写可强制/禁止被切到。返回数值越大越优先。"""
        return SwitchPriority.NORMAL

    def healer_full_gauge_switch_locked(self) -> bool:
        return (
            self.is_healer
            and self.last_full_gauge_switch_time >= 0
            and self.time_elapsed_accounting_for_freeze(self.last_full_gauge_switch_time)
            < self.HEALER_FULL_GAUGE_SWITCH_LOCKOUT
        )

    def switch_next_char(self, post_action=None, free_intro: bool = False,
                         target_low_con: bool = False) -> bool:
        """交棒：由任务按定位/入场/buff/优先级投票选下一个角色（代理到 task）。"""
        self.has_intro = False
        self.has_sub_dps_intro = False
        return self.task.switch_next_char(
            self, post_action=post_action, free_intro=free_intro, target_low_con=target_low_con
        )

    def switch_to_index(self, index: int) -> bool:
        """强制切到指定位置角色（跳过投票；用于奶妈救场/轴内固定切人）。"""
        chars = getattr(self.task, "chars", [])
        if index < 0 or index >= len(chars):
            return False
        target = chars[index]
        if target is None or target is self:
            return False
        return self.task.switch_to_char(self, target)

    def switch_out(self, gauge_full: bool = False):
        """下场时更新冷却/buff/满槽切人锁。"""
        self.last_switch_time = time.time()
        switched_with_full = bool(gauge_full) or self.current_gauge >= GAUGE_FULL_EPSILON
        if self.is_healer and switched_with_full:
            self.last_full_gauge_switch_time = self.last_switch_time
        self.is_current_char = False
        self.has_intro = False
        self.has_sub_dps_intro = False
        if switched_with_full:
            if self.buff_time > 0:
                self.last_buff_time = self.last_switch_time
            self.current_gauge = 0.0

    # ---------------- 小工具 ----------------

    def sleep(self, sec: float):
        """角色轴等待：走 task.combat_sleep（期间按 ~30fps 取帧检测红黄闪光）。"""
        combat_sleep = getattr(self.task, "combat_sleep", None)
        if callable(combat_sleep):
            combat_sleep(sec)
        else:
            self.task.sleep(sec)

    def check_combat(self):
        self.task.check_combat()

    def time_left(self, start: float) -> float:
        """输出轴剩余时间（freeze 感知）：perform_window 减已用时间。"""
        return self.perform_window - self.time_elapsed_accounting_for_freeze(start)

    def try_execute(self) -> bool:
        """处决提示可见且冷却已过时按 F；2026-12-19 起不再盲发，未识别到提示不发键。

        保留给旧角色轴/自定义队伍包；execute() 本身已做同样的提示门控。"""
        return self.execute()
