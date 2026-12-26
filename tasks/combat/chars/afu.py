"""阿芙战斗轴：4★ 燃烧·副C（女仆协会第 49 号女仆，霰弹枪 ⇄ 喷火枪）。"""

from __future__ import annotations

import time

from tasks.combat.character import BaseChar


class Afu(BaseChar):
    """阿芙 — 4★ 燃烧·副C（备用弹药 → 零号外壳 → 专属弹药）。

    输出轴依据 docs/silver_palace_combat_rotations.md 3.5：
    普攻攒备用弹药 → 短按 E 进「零号外壳」连射 → 长按普攻连射攒专属弹药 →
    满专属后长按普攻 Artless Strike；Q 可在连射间插入，处决提示按 F。
    **合轴防打断规则**：攻略明确指出阿芙的零号外壳连射、Artless Strike 与 Q 切人会被直接取消，
    因此即便开启合轴模式也不在爆发中途做合轴切人，仅在整套连射与收尾 Q 结束后取消尾段多余普攻立刻交棒。
    备用/专属弹药条、技能 CD 读屏尚未实机校准：E/Q 按 Assumed Actions（默认 skill,ultimate）
    盲发并带发键冷却；F 处决仅在识别到 F 键帽 + 红白圆环提示时按（2026-12-19 取消盲发）；
    普攻与长按左键直接出手。
    """

    ULTIMATE_TIMEOUT = 0.6
    SKILL_TIMEOUT = 0.5
    HEAVY_ATTACK_DURATION = 0.5
    ATTACK_BURST = 0.35
    ATTACK_INTERVAL = 0.08
    SHELL_VOLLEYS = 2
    ARTLESS_STRIKES = 1

    def do_perform(self):
        start = time.time()
        self.check_combat()
        quickswap = self.quickswap_enabled()
        buff_applied = False
        # 普攻攒备用弹药
        self.continues_normal_attack(self.ATTACK_BURST, interval=self.ATTACK_INTERVAL)
        # 短按 E 进「零号外壳」
        in_shell = False
        if self.time_left(start) > 0:
            in_shell = self.click_skill(time_out=self.SKILL_TIMEOUT)
            buff_applied = buff_applied or in_shell
        if in_shell:
            # 零号外壳：长按普攻连射，穿插 Q 与处决（不中途合轴以免取消连射）
            for _ in range(self.SHELL_VOLLEYS):
                if self.time_left(start) <= 0:
                    break
                self.heavy_attack(self.HEAVY_ATTACK_DURATION)
                self.try_execute()
                if self.click_ultimate(time_out=self.ULTIMATE_TIMEOUT):
                    buff_applied = True
                self.continues_normal_attack(0.15, interval=self.ATTACK_INTERVAL)
            # 专属弹药满后的长按普攻 Artless Strike（完整在场打完）
            for _ in range(self.ARTLESS_STRIKES):
                if self.time_left(start) <= 0:
                    break
                self.heavy_attack(self.HEAVY_ATTACK_DURATION)
        else:
            # E 未就绪/被吞：再攒一轮弹药后重试，Q 可用则放
            self.continues_normal_attack(self.ATTACK_BURST, interval=self.ATTACK_INTERVAL)
            if self.time_left(start) > 0:
                if self.click_skill(time_out=self.SKILL_TIMEOUT):
                    buff_applied = True
            if self.time_left(start) > 0:
                if self.click_ultimate(time_out=self.ULTIMATE_TIMEOUT):
                    buff_applied = True
        # 绝技收尾（Use Ultimate 门控）；合轴模式省略尾段多余普攻直接交棒
        if self.time_left(start) > 0:
            if self.click_ultimate(time_out=self.ULTIMATE_TIMEOUT):
                buff_applied = True
            if not quickswap or not buff_applied:
                self.continues_normal_attack(0.15, interval=self.ATTACK_INTERVAL)
        if buff_applied:
            self.mark_buff_applied()
        self.switch_next_char()
