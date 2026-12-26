"""库拉蒂战斗轴：5★ 凝结·生存治疗/护盾（潮汐骑士团·女王的恩宠）。"""

from __future__ import annotations

import time

from tasks.combat.character import BaseChar


class Gratia(BaseChar):
    """库拉蒂 — 5★ 凝结·生存护盾（极短站场合轴：E 套盾 → Q 增伤 → 秒切）。

    输出轴依据 docs/silver_palace_combat_rotations.md 4.4 与视频教学（BV18ASbzqENY）：
    - E 提供全队护盾（约 50s，每 ~20s 自然回满肌肉记忆），动作可切人取消；
    - Q 提供全队增伤（+8%/50s），动作同样可切人取消；
    - 合轴模式（Quickswap Mode=True）：E 与 Q 均可切人取消后摇，放完立刻记入 buff 历史并秒切，
      不补无意义普攻后摇（仅当技能/大招被吞或全不可用时补短普攻兜底）。

    肌肉记忆条与技能 CD 读屏尚未实机校准：
    E/Q 按 Assumed Actions（默认 skill,ultimate）盲发并带发键冷却；
    F 处决仅在识别到 F 键帽 + 红白圆环提示且冷却结束时按（2026-12-19 取消盲发）。
    """

    ULTIMATE_TIMEOUT = 0.6
    SKILL_TIMEOUT = 0.5
    ATTACK_INTERVAL = 0.08

    def do_perform(self):
        start = time.time()
        self.check_combat()
        quickswap = self.quickswap_enabled()
        e_ok = False
        q_ok = False
        interrupted = False
        action_swallowed = False
        shield_ok = None
        e_cd = None
        q_cd = None
        # E：全队护盾与团队增益（可切人取消后摇）；结合闪光打断与血条护盾/E 冷却读屏复核
        if self.time_left(start) > 0 and self.skill_available():
            dodge_before = self.flash_interrupt_count(("dodge",))
            if self.click_skill(time_out=self.SKILL_TIMEOUT):
                e_ok = True
            else:
                action_swallowed = True
            self.sleep(min(0.05, self.ATTACK_INTERVAL) if quickswap else 0.1)
            if e_ok:
                interrupted = self.was_interrupted_since(dodge_before, ("dodge",))
                shield_ok = self.task.has_player_shield()
                e_cd = self.verify_skill_entered_cd()
                if (
                    (interrupted or (shield_ok is False and e_cd is False))
                    and self.time_left(start) > 0.25
                    and self.task.get_hud_skill_ready() is not False
                ):
                    self.logger.info("库拉蒂 E 护盾疑似被打断/未生效，补按一次 E")
                    dodge_before = self.flash_interrupt_count(("dodge",))
                    if self.send_action_key("skill"):
                        self.sleep(min(0.05, self.ATTACK_INTERVAL) if quickswap else 0.1)
                        interrupted = self.was_interrupted_since(dodge_before, ("dodge",))
                        shield_ok = self.task.has_player_shield()
                        e_cd = self.verify_skill_entered_cd()
        # Q：全队增伤（可切人取消后摇）
        if self.time_left(start) > 0 and self.task.use_ultimate() and self.ultimate_available():
            dodge_before_q = self.flash_interrupt_count(("dodge",))
            if self.click_ultimate(time_out=self.ULTIMATE_TIMEOUT):
                q_ok = True
            else:
                action_swallowed = True
            if not quickswap:
                self.sleep(0.1)
            if q_ok:
                if self.was_interrupted_since(dodge_before_q, ("dodge",)):
                    interrupted = True
                q_cd = self.verify_ultimate_entered_cd()
        # 处决提示出现时按 F（非主 C 见提示立刻让位主 C）；合轴模式 E/Q 正常释放后直接秒切
        if self.time_left(start) > 0:
            self.try_execute()
            if not quickswap or action_swallowed or not (e_ok or q_ok):
                self.continues_normal_attack(0.15, interval=self.ATTACK_INTERVAL)
        if e_ok or q_ok:
            if shield_ok is True or e_cd is True or q_cd is True:
                confirmed = True
            elif (e_ok and shield_ok is False and e_cd is False) or (q_ok and not e_ok and q_cd is False):
                confirmed = False
            else:
                confirmed = None
            self.mark_buff_with_verification(interrupted=interrupted, confirmed=confirmed)
        self.switch_next_char()
