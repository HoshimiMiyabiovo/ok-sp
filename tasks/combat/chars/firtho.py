"""法索战斗轴：4★ 辐射·生存治疗（斜角诊所医生）。"""

from __future__ import annotations

import time

from tasks.combat.character import BaseChar


class Firtho(BaseChar):
    """法索 — 4★ 辐射·生存治疗（极短站场：Q → 完整长按 E → 秒切）。

    输出轴依据 docs/silver_palace_combat_rotations.md 4.5 与热修实测（BV1d1Sxz3EKx）：
    - 特殊血清随时间自动恢复，无需站场普攻攒针剂；
    - **12 月 24 日热修口径**：法索长按 E 期间多人合轴刷反应釜充能已失效；同时长按 E（约 1.6s）
      必须在技能完整结束时才施加全队持续回血（12s）与最多 8 层血清增攻，因此**绝不能提前切人打断长按 E**；
    - 合轴模式优化：Q 缩短后摇直接衔接完整长按 E，长按 E 结束后省略多余普攻后摇立刻秒切
      （仅当 Q 被吞或技能全不可用时补短普攻兜底）。

    特殊血清数量、技能 CD 读屏尚未实机校准：
    E/Q 按 Assumed Actions（默认 skill,ultimate）盲发并带发键冷却；
    F 处决仅在识别到 F 键帽 + 红白圆环提示时按（2026-12-19 取消盲发）。
    """

    ULTIMATE_TIMEOUT = 0.6
    CHARGED_SKILL_DURATION = 1.6
    ATTACK_INTERVAL = 0.08

    def do_perform(self):
        start = time.time()
        self.check_combat()
        quickswap = self.quickswap_enabled()
        q_ok = False
        hold_e_ok = False
        hold_e_interrupted = False
        action_swallowed = False
        # Q：绝技前置（合轴缩短后摇直连长按 E）
        if self.time_left(start) > 0 and self.task.use_ultimate() and self.ultimate_available():
            if self.click_ultimate(time_out=self.ULTIMATE_TIMEOUT):
                q_ok = True
            else:
                action_swallowed = True
            self.sleep(min(0.05, self.ATTACK_INTERVAL) if quickswap else 0.1)
        # 核心：完整长按 E，绝不提前切人打断，确保全队持续回血与 8 层血清增攻生效；
        # 若长按期间触发红光 Shift 闪避打断，在时间允许时补按一次，否则缩短 buff 重访周期。
        if self.time_left(start) > 0 and self.skill_available():
            hold_e_ok, hold_e_interrupted = self.hold_skill_checked(
                self.CHARGED_SKILL_DURATION, interrupt_actions=("dodge",)
            )
            if (
                hold_e_interrupted
                and self.time_left(start) > 0.3
                and self.task.get_hud_skill_ready() is not False
            ):
                self.logger.info("法索长按 E 期间触发红光闪避打断，补按一次长按 E")
                retry_ok, retry_interrupted = self.hold_skill_checked(
                    self.CHARGED_SKILL_DURATION,
                    require_available=False,
                    interrupt_actions=("dodge",),
                )
                if retry_ok:
                    hold_e_ok = True
                    hold_e_interrupted = retry_interrupted
        # 处决提示出现时按 F；合轴模式完整长按 E 后立刻秒切取消尾后摇
        if self.time_left(start) > 0:
            self.try_execute()
            if not quickswap or action_swallowed or not (hold_e_ok or q_ok):
                self.continues_normal_attack(0.15, interval=self.ATTACK_INTERVAL)
        if hold_e_ok:
            e_cd = self.verify_skill_entered_cd()
            self.mark_buff_with_verification(interrupted=hold_e_interrupted, confirmed=e_cd)
        elif q_ok:
            # 仅放 Q 未打出核心长按 E：按短重访周期记录，避免 18s 没回血/增攻
            self.mark_buff_with_verification(confirmed=False)
        self.switch_next_char()
