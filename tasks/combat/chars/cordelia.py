"""考狄莱战斗轴：4★ 燃烧·直伤压制（OZ 冶金学院「坏学生」，电锯）。"""

from __future__ import annotations

import time

from tasks.combat.character import BaseChar


class Cordelia(BaseChar):
    """考狄莱 — 4★ 燃烧·直伤压制（电锯速度 120，高上限合轴核心）。

    输出轴依据 docs/silver_palace_combat_rotations.md 4.2 与视频教学（BV1s3URzPEhK / BV18ASbzqENY）：
    - 非合轴保守轴：Q → 长按 E（1.2s 叠电锯速度）→ 普攻 4 段 → 特殊招架 → 松开式长按蓄力 → 交棒；
    - 合轴模式（Quickswap Mode=True）：
      1. Q 后摇速切衔接长按 E 叠电锯速度；
      2. 普攻 4 段（A4 起跳为最佳微切窗口）：若队内有灰姑娘且其 E 可用，微切灰姑娘打一段脱手短 E
         （非大招短 E 枪幕可后台持续）后立刻切回考狄莱；
      3. 考狄莱收尾长按左键蓄力电锯飞锯期间**按住左键不松直接切人**（``heavy_attack_and_switch``），
         确认切人后再松开左键，让二段电锯与两枚飞锯在后台完整脱手打满伤害。

    注：电锯速度条（40/80 档位）、技能 CD 与特殊招架读屏尚未实机校准，时间参数源自视频攻略与离线测试，
    后续需结合实机帧标定微调。F 处决仍严格按处决提示读屏门控（非主 C 见提示立刻让位主 C）。
    """

    ULTIMATE_TIMEOUT = 0.6
    CHARGED_SKILL_DURATION = 1.2
    HEAVY_ATTACK_DURATION = 0.7
    QUICKSWAP_HEAVY_HOLD = 0.35
    QUICKSWAP_RELEASE_DELAY = 0.04
    MICRO_SWAP_MIN_LEFT = 0.25
    NORMAL_ATTACK_HITS = 4
    NORMAL_ATTACK_INTERVAL = 0.1
    HEAVY_ATTACK_HITS = 1

    def _try_cinderella_micro_swap(self, start: float) -> bool:
        """A4 起跳窗口微切灰姑娘打脱手短 E 再回考狄莱；返回 False 表示已留在灰姑娘位需提前收轴。"""
        if not self.quickswap_enabled() or self.time_left(start) <= self.MICRO_SWAP_MIN_LEFT:
            return True
        partner = self.find_char("char_cinderella")
        if partner is None or not partner.skill_available():
            return True
        returned = self.quickswap_cast_and_return(partner)
        if not returned and not self.is_current_char:
            return False
        return True

    def do_perform(self):
        start = time.time()
        self.check_combat()
        quickswap = self.quickswap_enabled()
        buff_applied = False
        hold_e_interrupted = False
        # Q：绝技；合轴模式缩短后摇等待，尽快进入电锯连段
        if self.time_left(start) > 0:
            if self.click_ultimate(time_out=self.ULTIMATE_TIMEOUT):
                buff_applied = True
            self.sleep(min(0.05, self.NORMAL_ATTACK_INTERVAL) if quickswap else 0.1)
        # 长按 E：电锯切锯 1~2s 叠电锯速度（感知长按期间是否被红光闪避打断）
        if self.time_left(start) > 0 and self.skill_available():
            sent_e, hold_e_interrupted = self.hold_skill_checked(
                self.CHARGED_SKILL_DURATION, interrupt_actions=("dodge",)
            )
            if sent_e:
                buff_applied = True
        # 普攻 4 段（A4 起跳）
        for _ in range(self.NORMAL_ATTACK_HITS):
            if self.time_left(start) <= 0:
                break
            self.normal_attack()
            self.sleep(self.NORMAL_ATTACK_INTERVAL)
        # 合轴核心 1：A4 起跳微切灰姑娘打脱手短 E 后切回考狄莱
        if not self._try_cinderella_micro_swap(start):
            if buff_applied:
                self.mark_buff_with_verification(interrupted=hold_e_interrupted)
            return
        # 特殊化解（parry 读屏可用时）
        if self.time_left(start) > 0 and self.action_available("parry"):
            self.parry()
        if buff_applied:
            self.mark_buff_with_verification(interrupted=hold_e_interrupted)
        # 合轴核心 2：按住左键蓄力电锯飞锯期间切人，切人后再松开左键让飞锯后台脱手打满
        if quickswap and self.time_left(start) > 0 and self.HEAVY_ATTACK_HITS > 0:
            self.try_execute()
            hold_before = min(self.QUICKSWAP_HEAVY_HOLD, self.HEAVY_ATTACK_DURATION)
            hold_after = min(self.QUICKSWAP_RELEASE_DELAY, self.HEAVY_ATTACK_DURATION)
            fallback_hold = max(0.0, self.HEAVY_ATTACK_DURATION - hold_before)
            self.heavy_attack_and_switch(
                hold_before_switch=hold_before,
                hold_after_switch=hold_after,
                fallback_hold=fallback_hold,
            )
            return
        # 非合轴保守收尾：先打完长按蓄力再切人
        for _ in range(self.HEAVY_ATTACK_HITS):
            if self.time_left(start) <= 0:
                break
            self.try_execute()
            self.heavy_attack(self.HEAVY_ATTACK_DURATION)
        if self.time_left(start) > 0:
            self.continues_normal_attack(0.15, interval=self.NORMAL_ATTACK_INTERVAL)
        self.switch_next_char()
