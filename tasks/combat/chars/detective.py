"""侦探（女）战斗轴：5★ 重力·直伤主C（初始主角，代号「鸦爪」）。"""

from __future__ import annotations

import time

from tasks.combat.character import BaseChar


class Detective(BaseChar):
    """侦探（女）— 5★ 重力·直伤主C。

    输出轴依据 docs/silver_palace_combat_rotations.md 3.1：
    Q 铺重力场 → 能量条满时先长按 E「贯穿蓄力射击」→ 普攻攒弹药/短按 E（最多三段）
    攒势能 → 能量满再长按 E → 处决提示按 F → 蓄力攻击收尾 → 交棒。
    满弹药（is_player_ammo_full）与满能量条（is_player_energy_full）已按实机模板定标：
    E 本身没有 CD，短按 E 只受子弹数量限制；强化长按 E 不受子弹数量限制，只由能量条满门控
    （HUD 会显示 HOLD）；E/Q 按 Assumed Actions（默认 skill,ultimate）盲发带发键冷却；
    F 处决在识别到 F 键帽 + 红白圆环提示且冷却结束时才按（2026-12-19 取消盲发），
    普攻与长按左键蓄力攻击直接出手。
    势能具体数值、Q 充能等读屏尚未校准，能量未满时只短按 E/普攻攒条。
    """

    ULTIMATE_TIMEOUT = 0.6
    SKILL_TIMEOUT = 0.5
    HEAVY_ATTACK_DURATION = 0.6
    CHARGED_SKILL_DURATION = 0.9
    ATTACK_BURST = 0.3
    ATTACK_INTERVAL = 0.08
    SKILL_CHAIN_HITS = 3
    HEAVY_ATTACK_HITS = 2

    def _try_charged_skill(self, start: float) -> bool:
        """能量条满时释放强化长按 E「贯穿蓄力射击」。

        2026-12-19 使用者口径：E 本身没有 CD，短按 E 只受子弹数量限制；强化长按 E
        不受子弹数量限制，能量条（重力势能）满就能放。因此只看 is_player_energy_full()，
        不能把 action_available('skill') 的盲发防连按冷却（Assumed Action Cooldown）
        当成技能 CD——旧实现短 E 链后 0.3s 检查恒 False，长 E 永远发不出去。
        """
        if self.time_left(start) <= 0 or not self.task.is_player_energy_full():
            return False
        self.logger.info("能量条已满：长按 E 强化射击")
        return self.hold_skill(self.CHARGED_SKILL_DURATION, require_available=False)

    def do_perform(self):
        start = time.time()
        self.check_combat()
        # Q：先铺重力场（持续伤害 + 时缓）；Use Ultimate 由任务配置控制
        if self.time_left(start) > 0:
            self.click_ultimate(time_out=self.ULTIMATE_TIMEOUT)
            self.sleep(0.1)
        # 能量条（重力势能）已满：先打强化长按 E「贯穿蓄力射击」，再打短 E 链攒势能
        self._try_charged_skill(start)
        # 短按 E 三段攒势能；E 本身没有 CD，只受子弹数量限制：读 HUD 亮着的子弹图标数，
        # 0 发时先普攻补弹、不空按 E；读数失败（None）保留原盲发兜底
        for _ in range(self.SKILL_CHAIN_HITS):
            if self.time_left(start) <= 0:
                break
            ammo = self.task.get_player_ammo_count()
            if ammo is not None and ammo <= 0:
                self.continues_normal_attack(self.ATTACK_BURST, interval=self.ATTACK_INTERVAL)
                continue
            if not self.click_skill(time_out=self.SKILL_TIMEOUT):
                self.continues_normal_attack(self.ATTACK_BURST, interval=self.ATTACK_INTERVAL)
                self.click_skill(time_out=self.SKILL_TIMEOUT)
            # 第 3 段 E 后接普攻/蓄力可补弹与势能
            self.continues_normal_attack(self.ATTACK_BURST, interval=self.ATTACK_INTERVAL)
        # 能量条（重力势能）满：长按 E「贯穿蓄力射击」；能量未满时不发强化长按
        self._try_charged_skill(start)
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
