"""侦探（女）战斗轴：5★ 重力·直伤主C（初始主角，代号「鸦爪」）。"""

from __future__ import annotations

import time

from tasks.combat.character import BaseChar


class Detective(BaseChar):
    """侦探（女）— 5★ 重力·直伤主C。

    输出轴依据 docs/silver_palace_combat_rotations.md 3.1：
    Q 铺重力场 → 普攻攒弹药/短按 E（最多三段）攒势能 → 普攻接蓄力攻击 →
    势能满长按 E「贯穿蓄力射击」→ 处决提示按 F → 蓄力攻击收尾 → 交棒。
    满弹药（is_player_ammo_full）与满能量条（is_player_energy_full）已按实机模板定标：
    强化长按 E 只在能量条满且技能可用时发（HUD 会显示 HOLD）；普通技能/大招/处决仍受
    action_available 门控（默认 False，不发键），普攻与长按左键蓄力攻击直接出手。
    势能具体数值/技能 CD 尚未校准，能量未满时只短按 E/普攻攒条。
    """

    ULTIMATE_TIMEOUT = 0.6
    SKILL_TIMEOUT = 0.5
    HEAVY_ATTACK_DURATION = 0.6
    CHARGED_SKILL_DURATION = 0.9
    ATTACK_BURST = 0.3
    ATTACK_INTERVAL = 0.08
    SKILL_CHAIN_HITS = 3
    HEAVY_ATTACK_HITS = 2

    def do_perform(self):
        start = time.time()
        self.check_combat()
        # Q：先铺重力场（持续伤害 + 时缓）；Use Ultimate 由任务配置控制
        if self.time_left(start) > 0:
            self.click_ultimate(time_out=self.ULTIMATE_TIMEOUT)
            self.sleep(0.1)
        # 短按 E 三段攒势能；E 不可用/被吞时用普攻补弹后再试
        for _ in range(self.SKILL_CHAIN_HITS):
            if self.time_left(start) <= 0:
                break
            if not self.click_skill(time_out=self.SKILL_TIMEOUT):
                self.continues_normal_attack(self.ATTACK_BURST, interval=self.ATTACK_INTERVAL)
                self.click_skill(time_out=self.SKILL_TIMEOUT)
            # 第 3 段 E 后接普攻/蓄力可补弹与势能
            self.continues_normal_attack(self.ATTACK_BURST, interval=self.ATTACK_INTERVAL)
        # 能量条（重力势能）满：长按 E「贯穿蓄力射击」；能量未满或技能不可用时不发强化长按
        if (
            self.time_left(start) > 0
            and self.skill_available()
            and self.task.is_player_energy_full()
        ):
            self.hold_skill(self.CHARGED_SKILL_DURATION)
        # 处决提示出现时按 F（读屏不可用时不按，避免 F 兼交互键误触）
        if self.time_left(start) > 0:
            self.try_execute()
        # 蓄力攻击（长按左键）补弹/势能，命中后接短普攻
        for _ in range(self.HEAVY_ATTACK_HITS):
            if self.time_left(start) <= 0:
                break
            self.heavy_attack(self.HEAVY_ATTACK_DURATION)
            self.continues_normal_attack(0.15, interval=self.ATTACK_INTERVAL)
        self.continues_normal_attack(0.15, interval=self.ATTACK_INTERVAL)
        self.switch_next_char()
