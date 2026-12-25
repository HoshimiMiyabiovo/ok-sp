"""馨西亚二世战斗轴：5★ 纯化·战技辅助（朔那家族千金）。"""

from __future__ import annotations

import time

from tasks.combat.character import BaseChar


class CynthiaII(BaseChar):
    """馨西亚二世 — 5★ 纯化·战技辅助（甜度/蓬松双增益 + Q 聚怪）。

    输出轴依据 docs/silver_palace_combat_rotations.md 4.3 及公开攻略：
    - 蓄满「甜度 Sweetness 100」→ 强化跃击给全队增伤 +12%/50s；
    - 蓄满「蓬松 100」→ 长按普攻（蓄力甜蜜炸弹）挂「甜度过量」（敌人受伤 +15%/40s）；
    - Q 绝技投出回旋镖持续聚怪约 5s（P2 延长至 8s 并持续挂甜度过量，P3 追加全队攻击）；
    - 奇袭入场（has_intro）直接回满「甜度」，轴简化为：Q → 长按普攻 → 强化 E → 切人；
    - 常规/首轮（无奇袭）：长按普攻（Q 取消后摇）→ Q → 连续短按 E 弹跳接强化跃击 → 切人。

    甜度/蓬松数值、表盘高亮区与技能 CD 读屏尚未实机校准：
    E/Q 按 Assumed Actions（默认 skill,ultimate）盲发并带发键冷却；
    F 处决仅在识别到 F 键帽 + 红白圆环提示时按（2026-12-19 取消盲发）。
    """

    ULTIMATE_TIMEOUT = 0.6
    SKILL_TIMEOUT = 0.5
    HEAVY_ATTACK_DURATION = 0.6
    ATTACK_INTERVAL = 0.08
    LEAPING_SKILL_HITS = 3
    LEAP_INTERVAL = 0.45

    def do_perform(self):
        start = time.time()
        self.check_combat()
        buff_applied = False
        if self.has_intro:
            # 奇袭入场已回满甜度：Q 聚怪 → 长按普攻补甜度过量 → 强化 E 挂全队增伤
            if self.time_left(start) > 0:
                if self.click_ultimate(time_out=self.ULTIMATE_TIMEOUT):
                    buff_applied = True
                self.sleep(0.1)
            if self.time_left(start) > 0:
                self.heavy_attack(self.HEAVY_ATTACK_DURATION)
            if self.time_left(start) > 0 and self.skill_available():
                if self.click_skill(time_out=self.SKILL_TIMEOUT):
                    buff_applied = True
        else:
            # 首轮/常规轮次：长按普攻（蓄力甜蜜炸弹）→ Q 取消后摇并聚怪 → E 弹跳接强化跃击
            if self.time_left(start) > 0:
                self.heavy_attack(self.HEAVY_ATTACK_DURATION)
            if self.time_left(start) > 0:
                if self.click_ultimate(time_out=self.ULTIMATE_TIMEOUT):
                    buff_applied = True
                self.sleep(0.1)
            for idx in range(self.LEAPING_SKILL_HITS):
                if self.time_left(start) <= 0:
                    break
                if self.skill_available():
                    if self.click_skill(time_out=self.SKILL_TIMEOUT):
                        buff_applied = True
                if idx + 1 < self.LEAPING_SKILL_HITS and self.time_left(start) > 0:
                    self.sleep(self.LEAP_INTERVAL)
        if self.time_left(start) > 0:
            self.try_execute()
            self.continues_normal_attack(0.15, interval=self.ATTACK_INTERVAL)
        if buff_applied:
            self.mark_buff_applied()
        self.switch_next_char()
