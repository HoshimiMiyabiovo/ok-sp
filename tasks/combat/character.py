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

from ok import Logger, TaskDisabledException

if TYPE_CHECKING:
    from tasks.combat.base_task import BaseCombatTask

logger = Logger.get_logger(__name__)

SKILL_TIME_OUT = 15
GAUGE_FULL_EPSILON = 0.99
# 公测是 4 人队（左下轮盘 4 个固定槽位：顶/左/底/右对应 1/2/3/4，任意槽位均可成为当前位）。
TEAM_SIZE = 4


class ExecuteHandoffException(Exception):
    """非主 C 在场检测到处决提示，中断剩余填充动作并立即切主 C 执行处决。"""

    def __init__(self, target: "BaseChar"):
        super().__init__(f"handoff execute to {target}")
        self.target = target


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
    # 只有普通冷却技能（E）允许在 HUD 明确显示仍可用时补按；Q 常是开关型终结技
    # （灰姑娘一段 Q 进淬火 / 二段 Q 退淬火），读屏滞后时补按会提前退淬火或空开大。
    AUTO_REPRESS_ACTIONS = frozenset({"skill"})
    # E 技能默认通过 HUD 图标暗化进入冷却来确认释放；无 CD/多段消耗型技能（如侦探短 E）
    # 在子类覆写为 False，避免 E 图标常亮被误判成被吞而连按爆弹。
    SKILL_HUD_CD_CONFIRM = True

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

    SHORT_BUFF_RETRY_SECONDS = 7.0

    def mark_buff_applied(self, timestamp: float | None = None, *, effective_duration: float | None = None):
        """记录角色已完成一轮增益/技能轴（在无切人槽读数时避免辅助/奶妈永远被判 unbuffed）。

        当 ``effective_duration`` 指定为较短秒数（如 7s）时，将 ``last_buff_time`` 回拨至
        ``now - max(0, buff_time - effective_duration)``：当前帧仍视为已上过一次（避免立刻鬼畜回切），
        但在约 ``effective_duration`` 秒后过期，确保被打断/未确认生效的护盾或增伤很快被回场补上。
        """
        ts = time.time() if timestamp is None else float(timestamp)
        if effective_duration is not None:
            eff = float(effective_duration)
            if eff <= 0:
                return
            if self.buff_time > eff:
                ts -= (self.buff_time - eff)
        self.last_buff_time = ts
        history = getattr(self.task, "_char_buff_history", None)
        if isinstance(history, dict) and self.char_name:
            history[self.char_name] = ts

    def flash_interrupt_count(self, actions: tuple[str, ...] = ("dodge",)) -> int:
        getter = getattr(self.task, "flash_interrupt_count", None)
        if callable(getter):
            return int(getter(actions))
        return 0

    def was_interrupted_since(self, before_count: int, actions: tuple[str, ...] = ("dodge",)) -> bool:
        return self.flash_interrupt_count(actions) > int(before_count)

    def verify_skill_entered_cd(self) -> bool | None:
        """读屏复核 E 是否已进入冷却/暗化：True=确认进入 CD，False=仍亮起疑似被打断，None=无读屏。"""
        getter = getattr(self.task, "get_hud_skill_ready", None)
        if not callable(getter):
            return None
        ready = getter()
        if ready is None:
            return None
        return not bool(ready)

    def verify_ultimate_entered_cd(self) -> bool | None:
        """读屏复核 Q 是否已进入冷却：True=确认进入冷却，False=仍就绪疑似被打断，None=无读屏。"""
        getter = getattr(self.task, "get_hud_ultimate_state", None)
        if not callable(getter):
            return None
        state = getter()
        if state is None:
            return None
        return state == "cooldown"

    def mark_buff_with_verification(
        self,
        *,
        interrupted: bool = False,
        confirmed: bool | None = None,
        retry_seconds: float | None = None,
    ):
        """按闪光打断感知与 HUD 读屏复核结果记录 buff：
        - 确认生效（confirmed=True）或离线/盲发未被打断（confirmed=None 且 not interrupted）→ 记满 buff_time；
        - 释放期间触发闪光闪避/化解打断，或实机读屏明确显示技能未进 CD / 护盾未出现（confirmed=False）→
          缩短为短重访周期（默认 7s），防止长期无盾/无增伤。
        """
        if interrupted or confirmed is False:
            short_sec = self.SHORT_BUFF_RETRY_SECONDS if retry_seconds is None else float(retry_seconds)
            reason = "期间触发闪光打断" if interrupted else "读屏未确认生效"
            self.logger.info(f"{self} 关键增益技能{reason}，缩短 buff 重访周期至 {short_sec:.0f}s")
            self.mark_buff_applied(effective_duration=short_sec)
        else:
            self.mark_buff_applied()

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

    def _execute_handoff_target(self) -> "BaseChar | None":
        getter = getattr(self.task, "get_execute_handoff_target", None)
        if callable(getter):
            return getter(self)
        return None

    def _handle_execute_handoff(self, target: "BaseChar"):
        self.logger.info(f"{self} 检测到处决提示，放弃剩余动作，立即切主 C {target} 执行处决")
        switched = bool(self.task.switch_to_char(self, target))
        if not switched and self._execute_handoff_target() is None and self.action_available("execute"):
            self.logger.info(f"{self} 切主 C {target} 失败，改由当前角色兜底执行处决")
            self.send_action_key("execute")

    def perform(self):
        """BaseCombatTask.run_combat_round 在当前角色在场时调用（AutoCombatTask / OneDragonTask 共用）；子类覆写 do_perform。"""
        self.last_perform = time.time()
        has_state = hasattr(self.task, "_performing_char")
        prev_performing = getattr(self.task, "_performing_char", None)
        if has_state:
            self.task._performing_char = self
            self.task._last_execute_handoff_poll = 0.0
        try:
            if self.action_available("execute"):
                self.check_combat()
                self.try_execute()
            self.do_perform()
        except ExecuteHandoffException as exc:
            self._handle_execute_handoff(exc.target)
        finally:
            if has_state:
                self.task._performing_char = prev_performing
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

    def _wait_flash_recovery(self) -> float:
        wait_fn = getattr(self.task, "wait_for_flash_recovery", None)
        if callable(wait_fn):
            return float(wait_fn() or 0.0)
        return 0.0

    def _sleep_abortable(
        self,
        duration: float,
        interrupt_actions: tuple[str, ...] = ("dodge", "parry"),
    ) -> bool:
        """等待指定秒数，若期间触发闪避/化解则提前退出并返回 True。"""
        before = self.flash_interrupt_count(interrupt_actions)
        combat_sleep = getattr(self.task, "combat_sleep", None)
        stopped = False
        if callable(combat_sleep):
            try:
                stopped = bool(combat_sleep(duration, stop_on_interrupt=interrupt_actions))
            except TypeError:
                combat_sleep(duration)
                stopped = False
        else:
            self.task.sleep(duration)
        return bool(stopped or self.was_interrupted_since(before, interrupt_actions))

    def heavy_attack(self, duration: float = 0.6, *, retry_on_interrupt: bool = True):
        """长按左键重击/蓄力；途中触发闪避/化解时提前松开，默认在后摇后自动重蓄一次。"""
        self.check_combat()
        self._wait_flash_recovery()
        self.logger.debug("heavy attack start")
        attempts = 2 if retry_on_interrupt else 1
        for attempt in range(attempts):
            self.task.mouse_down()
            try:
                interrupted = self._sleep_abortable(duration)
            finally:
                self.task.mouse_up()
            if not interrupted or attempt + 1 >= attempts:
                break
            self.logger.info(f"{self} 重击蓄力期间触发闪光化解/闪避，提前松开并在后摇后重蓄一次")
            self._wait_flash_recovery()
            self.check_combat()
        self.logger.debug("heavy attack end")

    def heavy_attack_and_switch(
        self,
        hold_before_switch: float = 0.3,
        *,
        hold_after_switch: float = 0.04,
        fallback_hold: float = 0.35,
        target: "BaseChar | None" = None,
        free_intro: bool = False,
        post_action=None,
    ) -> bool:
        """按住左键蓄力期间切人合轴（如考狄莱蓄力飞锯、馨西亚二世蓄力炸弹）：

        1. 先等完闪避/化解后摇，按下左键并维持 ``hold_before_switch`` 秒触发蓄力动作（期间仍保持 30fps 闪光轮询；
           若中途触发化解/闪避打断，立刻松开并在后摇结束后重蓄一次）；
        2. 保持左键按下状态发切人键（``click_on_retry=False``，绝不在切人确认时发左键单击提前松开）；
        3. 切换完成后再延迟 ``hold_after_switch`` 秒，在 ``finally`` 中统一 ``mouse_up()`` 释放左键；
        4. 若切换失败/冷却退避，则补足 ``fallback_hold`` 秒在场打完蓄力后松开左键，不丢伤害且不卡键。
        """
        self.check_combat()
        self._wait_flash_recovery()
        self.logger.debug("heavy_attack_and_switch start")
        switched = False
        holding = False
        try:
            for attempt in range(2):
                self.task.mouse_down()
                holding = True
                if hold_before_switch <= 0:
                    break
                interrupted = self._sleep_abortable(hold_before_switch)
                if not interrupted or attempt >= 1:
                    break
                self.task.mouse_up()
                holding = False
                self.logger.info(
                    f"{self} 蓄力切人起手触发闪光化解/闪避，提前松开并在后摇后重蓄一次"
                )
                self._wait_flash_recovery()
                self.check_combat()
            if target is not None:
                switched = self.switch_to_char(
                    target,
                    free_intro=free_intro,
                    post_action=post_action,
                    click_on_retry=False,
                )
            else:
                switched = self.switch_next_char(
                    post_action=post_action,
                    free_intro=free_intro,
                    click_on_retry=False,
                )
            if switched:
                if hold_after_switch > 0:
                    # 已切到新角色后到松开左键前的极短保持窗口：清空 _performing_char，
                    # 防止旧角色在已下场状态下被 combat_sleep 内的 check_execute_handoff 误判让位。
                    has_state = hasattr(self.task, "_performing_char")
                    prev_performing = getattr(self.task, "_performing_char", None)
                    if has_state:
                        self.task._performing_char = None
                    try:
                        self.sleep(hold_after_switch)
                    finally:
                        if has_state and not self.is_current_char:
                            self.task._performing_char = None
                        elif has_state:
                            self.task._performing_char = prev_performing
            elif fallback_hold > 0:
                self._sleep_abortable(fallback_hold)
        finally:
            if holding:
                self.task.mouse_up()
        self.logger.debug(f"heavy_attack_and_switch end switched={switched}")
        return switched

    def dodge(self):
        """闪避（默认 Shift）。"""
        return self.send_action_key("dodge")

    def parry(self):
        """化解/弹反（默认鼠标右键），黄光时使用。"""
        return self.send_action_key("parry")

    def execute(self) -> bool:
        """处决（默认 F）：仅当 action_available('execute') 为真（处决提示可见且冷却结束）才触发。

        - 2026-12-19 起取消 execute 盲发：识别不到 F 键帽 + 红白圆环提示时不发键；
        - 2026-12-26 起优先主 C 处决：非主 C 且队内存在可切换的已知主 C 时不按 F，
          在 perform() 内立即抛 ExecuteHandoffException 切主 C 接手处决；队内无可用主 C 时兜底按 F；
        - 未配置处决键时 send_action_key 返回 False 并告警。"""
        if not self.action_available("execute"):
            return False
        handoff = self._execute_handoff_target()
        if handoff is not None:
            if getattr(self.task, "_performing_char", None) is self:
                raise ExecuteHandoffException(handoff)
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

    def _refresh_hud_frame(self):
        """先验后按：抓一张新帧刷新 HUD 读屏缓存并返回该帧（无帧/失败返回 None）。

        ok-script 的 task.frame 是上一次捕获的缓存帧；不刷新就读屏会拿发键前/上一动作的旧画面
        做决定（读屏滞后）。闪光轮询与角色轴等待同样通过 next_frame 刷新缓存。
        """
        grabber = getattr(self.task, "_grab_flash_frame", None)
        if callable(grabber):
            try:
                return grabber()
            except TaskDisabledException:
                raise
            except Exception as exc:  # noqa: BLE001 - 取帧失败不能打断动作，退回原缓存帧
                self.logger.debug(f"刷新 HUD 读屏帧失败（忽略）: {exc}")
                return None
        next_frame = getattr(self.task, "next_frame", None)
        if callable(next_frame):
            try:
                return next_frame()
            except TaskDisabledException:
                raise
            except Exception:  # noqa: BLE001
                return None
        return None

    def _capture_action_baseline(self, action: str, frame=None):
        """发键前可选基线采集（如无 CD 消耗型技能采集弹药数）；默认返回 None。"""
        return None

    def _action_confirmed_without_cd(self, action: str, baseline, frame=None) -> bool | None:
        """非 HUD CD 判定的自定义释放确认；返回 True 表示已确认生效，None 走默认判定。"""
        return None

    def _press_action(
        self,
        action: str,
        time_out: float,
        *,
        expected_states: tuple[str, ...] | None = None,
        allow_repress: bool | None = None,
        confirm_hud: bool | None = None,
    ) -> bool:
        """按下动作键并确认它进入不可用/状态跃迁（先验后按、发键后只认新帧）。

        - 先验后按：发键前先抓新帧刷新 HUD 读屏缓存，再用刷新后的状态判可用性与发键前状态
          （initial_ult_state），不拿上一帧旧画面做决定；
        - 后验只认新帧：发键后每轮先取新帧，再调 hud_action_confirmed_used，避免确认时读到
          发键前的缓存帧；出手前先等待闪避/化解后摇保护窗（不计入 time_out 预算）；
        - skill：默认在 HUD 明确显示仍就绪（疑似被吞）时按 CONFIRM_PRESS_INTERVAL（0.1s）
          自动补按；传入 allow_repress=False 或子类设 SKILL_HUD_CD_CONFIRM=False 时最多只按一次
          且不拿「E 图标未暗化」否定无 CD/消耗型技能（如侦探短 E、灰姑娘微切短 E）；
        - ultimate：Q 常是开关型（灰姑娘一段 Q 进淬火 / 二段 Q 退淬火），读屏滞后时补按会
          提前退淬火或空开大，因此每次调用最多发一次键，之后只凭新帧轮询状态跃迁；
          超时仍未确认返回 False（不盲补），由下一次先验后按的调用重新决策；
          expected_states 非 None 时，发键前刷新新帧读到的 Q 三态必须命中期望值才发键，
          否则直接返回 False（例如灰姑娘二段 Q 决策后、发键前淬火恰好到期，宁可不按也不空开大）；
        - 无 HUD 锚点/离线桩返回 None 时退回 not self.action_available(action)（盲发一次）；
        - time_out <= 0：只按一次，不确认，返回是否按下。
        """
        name = str(action or "").strip().lower()
        # 先验：刷新一帧再判可用性与发键前状态（读屏滞后时旧缓存会误判可用/状态）
        before_frame = self._refresh_hud_frame()
        if not self.action_available(action):
            return False
        initial_ult_state = None
        if name in ("skill", "ultimate"):
            if self._wait_flash_recovery() > 0:
                # 后摇保护窗等待可能持续零点几秒：结束前再刷一次新帧，确保发键前状态不是旧画面
                before_frame = self._refresh_hud_frame()
        if name == "ultimate":
            ult_getter = getattr(self.task, "get_hud_ultimate_state", None)
            if callable(ult_getter):
                initial_ult_state = ult_getter()
            if expected_states is not None and initial_ult_state not in expected_states:
                expected = "/".join(str(item) for item in expected_states)
                self.logger.info(
                    f"{self} 发键前 Q 读屏状态={initial_ult_state} 与期望({expected})不符，"
                    "跳过本次 Q 防读屏滞后空开大/误退淬火"
                )
                return False
        if time_out <= 0:
            self.send_action_key(action)
            return True
        baseline = self._capture_action_baseline(name, before_frame)
        confirm_fn = getattr(self.task, "hud_action_confirmed_used", None)
        allow_repress_eff = (
            (name in self.AUTO_REPRESS_ACTIONS) if allow_repress is None else bool(allow_repress)
        )
        confirm_hud_eff = (
            (name != "skill" or bool(self.SKILL_HUD_CD_CONFIRM))
            if confirm_hud is None
            else bool(confirm_hud)
        )
        start = time.time()
        last_press = 0.0
        pressed = False
        while time.time() - start < time_out:
            now = time.time()
            if not pressed or (allow_repress_eff and now - last_press >= self.CONFIRM_PRESS_INTERVAL):
                self.send_action_key(action)
                last_press = now
                pressed = True
            # 后验：先抓发键后的新帧再确认，绝不拿发键前的缓存帧当结果
            frame = self._refresh_hud_frame()
            poll_flash = getattr(self.task, "poll_flash", None)
            if callable(poll_flash):
                poll_flash(frame)
            if self._action_confirmed_without_cd(name, baseline, frame) is True:
                return True
            confirmed = None
            if confirm_hud_eff and name in ("skill", "ultimate") and callable(confirm_fn):
                confirmed = confirm_fn(name, initial_ult_state, frame)
            if confirmed is True:
                return True
            if confirmed is None and not self.action_available(action):
                return True
            self.sleep(0.02)
        if pressed:
            self.logger.warning(f"{self} {action} 按下后仍显示可用（{time_out:.1f}s 超时）")
        return False

    def click_skill(
        self,
        time_out: float = 1.5,
        *,
        allow_repress: bool | None = None,
        confirm_hud: bool | None = None,
    ) -> bool:
        """释放技能并确认生效（默认对应 ok-ww 的 click_resonance）。"""
        return self._press_action(
            "skill",
            time_out,
            allow_repress=allow_repress,
            confirm_hud=confirm_hud,
        )

    def hold_skill(self, duration: float = 1.0, require_available: bool = True) -> bool:
        """长按 E 战技 duration 秒（部分角色长按 E 为蓄力/第二形态）。

        require_available=True 时与 click_skill 一样先要求 action_available('skill')；
        侦探强化长按 E 由满能量读屏单独门控、游戏内 E 本身没有 CD，调用方传
        require_available=False，避免被 Assumed Action Cooldown 的盲发防连按间隔挡住。
        """
        if require_available and not self.skill_available():
            return False
        return self.hold_action_key("skill", duration)

    def hold_skill_checked(
        self,
        duration: float = 1.0,
        require_available: bool = True,
        interrupt_actions: tuple[str, ...] = ("dodge",),
    ) -> tuple[bool, bool]:
        """带闪光打断感知的长按 E：返回 ``(sent, interrupted)``。

        长按 E 期间若 ``combat_sleep`` 触发了红光 Shift 闪避（或指定的 ``interrupt_actions``），
        说明长按动作已被闪避打断，返回 ``interrupted=True`` 供调用方补按或缩短 buff 重访周期。
        """
        before = self.flash_interrupt_count(interrupt_actions)
        sent = self.hold_skill(duration, require_available=require_available)
        interrupted = bool(sent and self.was_interrupted_since(before, interrupt_actions))
        return sent, interrupted

    def click_ultimate(
        self,
        time_out: float = 2.0,
        *,
        expected_states: tuple[str, ...] | None = None,
    ) -> bool:
        """释放终结技/大招（默认对应 ok-ww 的 click_liberation）。

        expected_states：先验后按的期望发键前 Q 三态（如灰姑娘一段 Q 只允许 ready、二段 Q 只允许
        quenched）；_press_action 会在发键前刷新新帧读 Q 状态，与期望不符直接不发键并返回 False。
        传 None 不限制（盲发口径/普通角色）。
        """
        if not self.task.use_ultimate():
            return False
        return self._press_action("ultimate", time_out, expected_states=expected_states)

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

    def quickswap_enabled(self) -> bool:
        """当前战斗配置是否开启高上限合轴模式。"""
        getter = getattr(self.task, "quickswap_enabled", None)
        if callable(getter):
            return bool(getter())
        return True

    def find_char(self, target, *, require_switchable: bool = True) -> "BaseChar | None":
        """在当前队伍中按类/类名/模板名查找协同队友（排除自身）。"""
        finder = getattr(self.task, "find_char", None)
        if callable(finder):
            return finder(target, exclude=self, require_switchable=require_switchable)
        return None

    QUICKSWAP_RETURN_TIMEOUT = 1.5

    def quickswap_assist(self) -> bool:
        """被队友微切入场时执行的脱手速切动作（默认短按 E，子类可覆写）。

        微切窗口禁止 0.1s 间隔补按 E（防止短 E 起手动画未暗化时连续双按），也不阻塞等 HUD 暗化。
        """
        self.check_combat()
        self.try_execute()
        if self.skill_available():
            return self.click_skill(time_out=0.35, allow_repress=False, confirm_hud=False)
        return False

    def quickswap_cast_and_return(
        self,
        partner: "BaseChar | None",
        action=None,
        *,
        post_cast_sleep: float = 0.0,
        return_time_out: float | None = None,
    ) -> bool:
        """微切合轴：切到协同队友执行脱手技能后立刻切回自身（如考狄莱 A4 起跳 → 灰姑娘短 E → 回考狄莱）。

        - 先检查队友是否处于切人冷却（``_target_has_switch_cd``），避免切给刚下场还在冷却的队友；
        - 回切阶段受 ``return_time_out``（默认 ``min(task.switch_time_out, 1.5)``）限制以适配游戏内
          短暂切人冷却，且回切失败时传 ``backoff_on_fail=False``：不触发全局 2s 切人退避、不把自身
          屏蔽 8s，直接让留在场上的队友平滑接管后续输出；
        返回 True 表示完整执行并成功切回自身；
        返回 False 时，调用方需检查 ``self.is_current_char``：
        - 仍为 True：切向队友失败或队友仍在冷却，本角色仍在场可继续后续动作；
        - 已为 False：已停留在队友位（切回失败），调用方应立刻结束当前轴让队友接管。
        """
        if partner is None or partner is self:
            return False
        cd_checker = getattr(self.task, "_target_has_switch_cd", None)
        if callable(cd_checker) and cd_checker(partner):
            return False
        if not self.switch_to_char(partner):
            return False
        has_state = hasattr(self.task, "_performing_char")
        prev_performing = getattr(self.task, "_performing_char", None)
        if has_state:
            self.task._performing_char = partner
        returned = False
        try:
            if callable(action):
                action(partner)
            else:
                partner.quickswap_assist()
            if post_cast_sleep > 0:
                partner.sleep(post_cast_sleep)
            task_timeout = float(getattr(self.task, "switch_time_out", self.QUICKSWAP_RETURN_TIMEOUT))
            cap = self.QUICKSWAP_RETURN_TIMEOUT if return_time_out is None else float(return_time_out)
            eff_timeout = min(task_timeout, cap)
            returned = partner.switch_to_char(
                self,
                time_out=eff_timeout,
                backoff_on_fail=False,
            )
        finally:
            if has_state:
                if self.is_current_char:
                    self.task._performing_char = prev_performing
                elif partner.is_current_char:
                    self.task._performing_char = partner
                else:
                    self.task._performing_char = None
        return bool(returned)

    def switch_next_char(self, post_action=None, free_intro: bool = False,
                         target_low_con: bool = False, click_on_retry: bool = True) -> bool:
        """交棒：由任务按定位/入场/buff/优先级投票选下一个角色（代理到 task）。"""
        self.has_intro = False
        self.has_sub_dps_intro = False
        return self.task.switch_next_char(
            self,
            post_action=post_action,
            free_intro=free_intro,
            target_low_con=target_low_con,
            click_on_retry=click_on_retry,
        )

    def switch_to_char(self, target: "BaseChar | None", *, free_intro: bool = False,
                       post_action=None, click_on_retry: bool = True,
                       time_out: float | None = None, backoff_on_fail: bool = True) -> bool:
        """强制切到指定队友（跳过投票；用于微切合轴与蓄力切人）。"""
        if target is None or target is self:
            return False
        self.has_intro = False
        self.has_sub_dps_intro = False
        return bool(
            self.task.switch_to_char(
                self,
                target,
                free_intro=free_intro,
                post_action=post_action,
                click_on_retry=click_on_retry,
                time_out=time_out,
                backoff_on_fail=backoff_on_fail,
            )
        )

    def switch_to_index(self, index: int) -> bool:
        """强制切到指定位置角色（跳过投票；用于奶妈救场/轴内固定切人）。"""
        chars = getattr(self.task, "chars", [])
        if index < 0 or index >= len(chars):
            return False
        target = chars[index]
        if target is None or target is self:
            return False
        return self.switch_to_char(target)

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
