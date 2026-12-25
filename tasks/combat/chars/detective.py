"""侦探（女）战斗轴：5★ 重力·直伤主C（初始主角，代号「鸦爪」）。"""

from __future__ import annotations

import time

from tasks.combat.character import BaseChar


class Detective(BaseChar):
    """侦探（女）— 5★ 重力·直伤主C。

    输出轴依据 docs/silver_palace_combat_rotations.md 3.1：
    能量条已满时进场先长按 E「贯穿蓄力射击」（再由 Q 取消后摇，避免 Q 动画吞掉长 E）→
    Q 铺重力场 → 连续干净短按 E 三段（E1/E2/E3 分别 +10/+20/+30 势能，段间不插普攻打断）→
    每段 E 与重击后立刻检测满能量并释放长按 E → 蓄力攻击补弹/势能 → 处决提示按 F → 交棒。
    6 格子弹计数（get_player_ammo_count，0 弹时优先普攻补弹）与满能量条（is_player_energy_full）已按实机定标：
    E 本身没有 CD，短按 E 只受子弹数量限制；强化长按 E 不受子弹数量限制，只由能量条满门控
    （require_available=False，HUD 会显示 HOLD）；E/Q 按 Assumed Actions（默认 skill,ultimate）盲发带发键冷却；
    F 处决在识别到 F 键帽 + 红白圆环提示且冷却结束时才按（2026-12-19 取消盲发），
    普攻与长按左键蓄力攻击直接出手。
    势能具体数值、Q 充能等读屏尚未校准，能量未满时只短按 E/普攻攒条。
    """

    ULTIMATE_TIMEOUT = 0.6
    SKILL_TIMEOUT = 0.5
    HEAVY_ATTACK_DURATION = 0.9
    CHARGED_SKILL_DURATION = 0.9
    SKILL_CHAIN_INTERVAL = 0.35
    SKILL_COOLDOWN_WAIT_CAP = 0.6
    ATTACK_BURST = 0.3
    ATTACK_INTERVAL = 0.08
    SKILL_CHAIN_HITS = 3
    HEAVY_ATTACK_HITS = 1
    MAX_CYCLES = 3
    MAIN_DPS_PERFORM_WINDOW = 10.0
    EXTRA_CYCLE_MIN_LEFT = 1.5

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.perform_window = self.MAIN_DPS_PERFORM_WINDOW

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

    def _wait_skill_ready_for_chain(self, start: float) -> bool:
        """短按 E 连招段间只等盲发防连按冷却，不穿插普攻打断 E1→E2→E3。

        2026-12-23 实机录像取证：旧实现在每段 E 后都插 0.3s 普攻，且 0.3s < Assumed Action
        Cooldown(0.5s) 导致 E2/E3 必走失败分支再补 0.3s 普攻，E1 与 E2 之间狂点 ~8 下左键直接
        把三段链重置回 E1（每次只涨 +10% 势能，拖到第二个大招都攒不满 100%）。
        """
        if self.skill_available():
            return True
        sent_map = getattr(self.task, "_blind_action_sent_at", None)
        if not (isinstance(sent_map, dict) and sent_map.get("skill", 0.0) > 0):
            return False
        assumed_fn = getattr(self.task, "_assumed_actions", None)
        if callable(assumed_fn) and "skill" not in assumed_fn():
            return False
        wait_cap = min(self.SKILL_COOLDOWN_WAIT_CAP, max(0.0, self.time_left(start)))
        deadline = time.time() + wait_cap
        step = min(0.05, max(0.01, self.SKILL_CHAIN_INTERVAL))
        while time.time() < deadline and self.time_left(start) > 0:
            if self._try_charged_skill(start):
                return False
            if self.skill_available():
                return True
            self.sleep(step)
        return self.skill_available()

    def _run_cycle(self, start: float, heavy_hits: int):
        # 干净连续短按 E 三段（E1→E2→E3，共 +60 势能）；E 无 CD 只受子弹限制：
        # 0 发时立刻转去普攻/蓄力补弹，不空按 E；段间绝不插普攻打断连招。
        need_ammo_refill = False
        for hit_idx in range(self.SKILL_CHAIN_HITS):
            if self.time_left(start) <= 0:
                break
            if self._try_charged_skill(start):
                break
            ammo = self.task.get_player_ammo_count()
            if ammo is not None and ammo <= 0:
                need_ammo_refill = True
                break
            if hit_idx > 0 and not self._wait_skill_ready_for_chain(start):
                if self.time_left(start) <= 0:
                    break
                if not self.skill_available():
                    # 读屏/配置本身不可用或超冷却上限：回退普攻并结束本段 E 链
                    self.continues_normal_attack(self.ATTACK_BURST, interval=self.ATTACK_INTERVAL)
                    break
            if not self.click_skill(time_out=self.SKILL_TIMEOUT):
                self.continues_normal_attack(self.ATTACK_BURST, interval=self.ATTACK_INTERVAL)
                break
            if self.time_left(start) > 0:
                gap = (
                    self.SKILL_CHAIN_INTERVAL
                    if hit_idx + 1 < self.SKILL_CHAIN_HITS
                    else min(0.12, self.SKILL_CHAIN_INTERVAL)
                )
                self.sleep(gap)
            if self._try_charged_skill(start):
                break
        # 第 3 段 E 结束（或没子弹时）再接普攻补弹与蓄力攻击，不打断前两段 E
        if self.time_left(start) > 0:
            burst = self.ATTACK_BURST if need_ammo_refill else min(0.15, self.ATTACK_BURST)
            self.continues_normal_attack(burst, interval=self.ATTACK_INTERVAL)
        self._try_charged_skill(start)
        # 处决提示出现时按 F（读屏不可用时不按，避免 F 兼交互键误触）
        if self.time_left(start) > 0:
            self.try_execute()
        # 蓄力攻击（长按左键）命中补 2 弹 + 15 势能，随后立刻复检满能量 HOLD E
        for _ in range(heavy_hits):
            if self.time_left(start) <= 0:
                break
            self.heavy_attack(self.HEAVY_ATTACK_DURATION)
            self.continues_normal_attack(0.15, interval=self.ATTACK_INTERVAL)
            self._try_charged_skill(start)

    def do_perform(self):
        start = time.time()
        self.check_combat()
        # 能量条（重力势能）已满：进场先打强化长按 E，再用 Q 取消后摇；
        # 避免先按 Q 进入 ~1.8s 大招动画把紧随其后的长按 E 吞掉。
        self._try_charged_skill(start)
        # Q：铺重力场（持续伤害 + 时缓）；Use Ultimate 由任务配置控制
        if self.time_left(start) > 0:
            self.click_ultimate(time_out=self.ULTIMATE_TIMEOUT)
            self.sleep(0.1)
        self._try_charged_skill(start)
        for cycle in range(self.MAX_CYCLES):
            if cycle > 0 and self.time_left(start) <= self.EXTRA_CYCLE_MIN_LEFT:
                break
            if self.time_left(start) <= 0:
                break
            self._run_cycle(start, self.HEAVY_ATTACK_HITS)
        if self.time_left(start) > 0:
            self.continues_normal_attack(0.15, interval=self.ATTACK_INTERVAL)
            self._try_charged_skill(start)
        self.switch_next_char()
