"""劳伦战斗轴：4★ 电激·谐振压制（环河警局警长）。"""

from __future__ import annotations

import time

from tasks.combat.character import BaseChar


class Lorin(BaseChar):
    """劳伦 — 4★ 电激·谐振压制（电击拳套/机械义肢）。

    输出轴依据 docs/silver_palace_combat_rotations.md 4.8：
    Q 补第 2 点战斗本能/增伤 → 普攻攒街头经验 → 短按 E 上勾拳（第 1 点）→
    再攒一次/Q 补第 2 点 → 长按 E 重击 → 处决提示按 F → 交棒。
    合轴模式优化：缩短 Q 后摇，收尾长按 E 重击打出后立刻切人取消收拳后摇。
    街头经验条、技能 CD 读屏尚未实机校准：E/Q 按 Assumed Actions（默认 skill,ultimate）盲发
    并带发键冷却；F 处决仅在识别到 F 键帽 + 红白圆环提示时按（2026-12-19 取消盲发）。
    """

    ULTIMATE_TIMEOUT = 0.6
    SKILL_TIMEOUT = 0.5
    CHARGED_SKILL_DURATION = 1.2
    ATTACK_BURST = 0.35
    ATTACK_INTERVAL = 0.08
    INSTINCT_BUILD_STEPS = 2

    def do_perform(self):
        start = time.time()
        self.check_combat()
        quickswap = self.quickswap_enabled()
        buff_applied = False
        # Q：补战斗本能/全队增益
        if self.time_left(start) > 0:
            if self.click_ultimate(time_out=self.ULTIMATE_TIMEOUT):
                buff_applied = True
            self.sleep(min(0.05, self.ATTACK_INTERVAL) if quickswap else 0.1)
        # 普攻攒街头经验
        self.continues_normal_attack(self.ATTACK_BURST, interval=self.ATTACK_INTERVAL)
        # 短按 E：上勾拳（第 1 点战斗本能）
        instinct = 0
        if self.time_left(start) > 0:
            skill_ok = self.click_skill(time_out=self.SKILL_TIMEOUT)
            instinct += int(skill_ok)
            buff_applied = buff_applied or skill_ok
        # 再攒一次或 Q 补第 2 点战斗本能
        for _ in range(self.INSTINCT_BUILD_STEPS):
            if instinct >= 2 or self.time_left(start) <= 0:
                break
            self.continues_normal_attack(self.ATTACK_BURST, interval=self.ATTACK_INTERVAL)
            if self.time_left(start) > 0 and self.skill_available():
                skill_ok = self.click_skill(time_out=self.SKILL_TIMEOUT)
                instinct += int(skill_ok)
                buff_applied = buff_applied or skill_ok
            if instinct < 2 and self.time_left(start) > 0:
                ult_ok = self.click_ultimate(time_out=0.25)
                instinct += int(ult_ok)
                buff_applied = buff_applied or ult_ok
        # 长按 E 重击（第 2 点战斗本能后）
        heavy_punch_ok = False
        if self.time_left(start) > 0 and self.skill_available():
            if self.hold_skill(self.CHARGED_SKILL_DURATION):
                buff_applied = True
                heavy_punch_ok = True
        if self.time_left(start) > 0:
            self.try_execute()
            if not quickswap or not heavy_punch_ok:
                self.continues_normal_attack(0.15, interval=self.ATTACK_INTERVAL)
        if buff_applied:
            self.mark_buff_applied()
        self.switch_next_char()
