"""馨西亚二世战斗轴：5★ 纯化·战技辅助（朔那家族千金）。"""

from __future__ import annotations

import time

from tasks.combat.character import BaseChar


class CynthiaII(BaseChar):
    """馨西亚二世 — 5★ 纯化·战技辅助（蓬松高亮区 QTE + 糖果炸弹易伤 + Q 聚怪）。

    输出轴依据 docs/silver_palace_combat_rotations.md 4.3 与 2026-12-26 视频取证（BV1J4mXzHEhn）：
    - 蓄满「甜度/糖分 100」→ 长按普攻（蓄力糖果炸弹，丢出即挂 40s 15% 易伤「甜度过量」，无需久按）；
    - Q 绝技投出回旋镖持续聚怪约 5s（并可取消重击后摇；P3 额外给全队攻击）；
    - 奇袭入场（has_intro）直接回满「蓬松度」，轴简化为：Q → 长按普攻 → 强化 E → 切人；
    - 常规/首轮（无奇袭）：长按普攻 → Q → 按 E 起跳进入空中猫耳轮盘，按 ~30fps 监测
      `find_cynthia_dial_state()`：指针进入亮黄色区域时立刻按 E（连中 2 次叠满 100 蓬松度），
      整圈亮起全环金光时立刻按 E 释放「强化跃击」（全队伤害加深 +12%/50s）→ 切人。

    注：
    - 轮盘 QTE 等待全程走 `self.sleep()`（即 `combat_sleep`），期间照常 30fps 响应红黄闪光化解/闪避
      以及主 C 处决抢切；若未检测到轮盘（如 E 在 CD 或起跳直接触发强化跃击），超时后有界退出。
    - 合轴模式（Quickswap Mode=True）：Q/强化 E 完成后直接记 buff 秒切，不补无意义普攻后摇。
    - 若 E/Q 期间触发红光闪避打断或 HUD 读屏明确未进 CD，使用 `mark_buff_with_verification`
      缩短重访周期至 ~7s，避免长期断增益。
    """

    ULTIMATE_TIMEOUT = 0.6
    SKILL_TIMEOUT = 0.5
    HEAVY_ATTACK_DURATION = 0.6
    ATTACK_INTERVAL = 0.08
    CYNTHIA_PERFORM_WINDOW = 7.5
    # 空中猫耳轮盘 QTE 参数（BV1J4mXzHEhn 实测：起跳约 0.5s 出盘，单跳 ~1.5s，全流程约 4.0s）
    DIAL_POLL_INTERVAL = 0.033
    DIAL_APPEAR_TIMEOUT = 1.2
    DIAL_GONE_TIMEOUT = 1.8
    DIAL_POST_PRESS_COOLDOWN = 0.65
    DIAL_MAX_WAIT = 5.5
    DIAL_MAX_PRESSES = 3

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.perform_window = self.CYNTHIA_PERFORM_WINDOW

    def _perform_leaping_skill_qte(self, start: float) -> tuple[bool, bool, bool | None]:
        """按 E 起跳并在空中猫耳轮盘指针进入黄色高亮区 / 满环金光时精准按 E。

        返回 ``(skill_sent, interrupted, e_cd)``。
        """
        if self.time_left(start) <= 0 or not self.skill_available():
            return False, False, None
        dodge_before = self.flash_interrupt_count(("dodge",))
        if not self.click_skill(time_out=self.SKILL_TIMEOUT):
            return False, False, None
        interrupted = self.was_interrupted_since(dodge_before, ("dodge",))
        e_cd = self.verify_skill_entered_cd()
        dial_reader = getattr(self.task, "find_cynthia_dial_state", None)
        if not callable(dial_reader):
            return True, interrupted, e_cd

        qte_start = time.time()
        last_seen_at = qte_start
        next_press_at = 0.0
        dial_seen = False
        presses = 0
        while presses < self.DIAL_MAX_PRESSES and self.time_left(start) > 0:
            now = time.time()
            if now - qte_start >= self.DIAL_MAX_WAIT:
                break
            state = dial_reader()
            if state is not None and getattr(state, "present", False):
                dial_seen = True
                last_seen_at = now
                if getattr(state, "trigger", False) and now >= next_press_at:
                    kind = "满蓬松金环" if getattr(state, "full_ring", False) else "高亮区"
                    ptr_deg = float(getattr(state, "pointer_deg", -1.0))
                    arc_cov = float(getattr(state, "arc_coverage", 0.0))
                    self.logger.info(
                        f"馨西亚二世轮盘命中（{kind}, ptr={ptr_deg:.0f}°, arc={arc_cov:.2f}）：立即按 E"
                    )
                    # 高亮区命中直接发 E，不受 Assumed Action Cooldown(0.5s) 盲发防连按间隔干扰；
                    # 由 DIAL_POST_PRESS_COOLDOWN 防止命中后的金色爆炸动画重复触发。
                    dodge_before_qte = self.flash_interrupt_count(("dodge",))
                    self.send_action_key("skill")
                    if self.was_interrupted_since(dodge_before_qte, ("dodge",)):
                        interrupted = True
                    presses += 1
                    next_press_at = time.time() + self.DIAL_POST_PRESS_COOLDOWN
                    if getattr(state, "full_ring", False):
                        if self.time_left(start) > 0:
                            self.sleep(min(0.25, max(0.0, self.time_left(start))))
                        break
            else:
                if not dial_seen and now - qte_start >= self.DIAL_APPEAR_TIMEOUT:
                    break
                if dial_seen and now - last_seen_at >= self.DIAL_GONE_TIMEOUT:
                    break
            step = min(self.DIAL_POLL_INTERVAL, max(0.0, self.time_left(start)))
            if step <= 0:
                break
            self.sleep(step)
            next_frame = getattr(self.task, "next_frame", None)
            if callable(next_frame):
                next_frame()
        if presses > 0:
            e_cd = self.verify_skill_entered_cd()
        return True, interrupted, e_cd

    def do_perform(self):
        start = time.time()
        self.check_combat()
        quickswap = self.quickswap_enabled()
        q_ok = False
        e_ok = False
        interrupted = False
        e_cd = None
        q_cd = None
        if self.has_intro:
            # 奇袭入场已回满蓬松度：Q 聚怪 → 长按普攻挂甜度过量 → 强化 E 挂全队增伤
            if self.time_left(start) > 0 and self.task.use_ultimate() and self.ultimate_available():
                dodge_before_q = self.flash_interrupt_count(("dodge",))
                if self.click_ultimate(time_out=self.ULTIMATE_TIMEOUT):
                    q_ok = True
                    if self.was_interrupted_since(dodge_before_q, ("dodge",)):
                        interrupted = True
                    q_cd = self.verify_ultimate_entered_cd()
                self.sleep(min(0.05, self.ATTACK_INTERVAL) if quickswap else 0.1)
            if self.time_left(start) > 0:
                self.heavy_attack(self.HEAVY_ATTACK_DURATION)
            if self.time_left(start) > 0 and self.skill_available():
                dodge_before_e = self.flash_interrupt_count(("dodge",))
                if self.click_skill(time_out=self.SKILL_TIMEOUT):
                    e_ok = True
                    if self.was_interrupted_since(dodge_before_e, ("dodge",)):
                        interrupted = True
                    e_cd = self.verify_skill_entered_cd()
        else:
            # 首轮/常规轮次：长按普攻（糖果炸弹 15% 易伤）→ Q 取消后摇并聚怪 → E 起跳轮盘高亮区 QTE
            if self.time_left(start) > 0:
                self.heavy_attack(self.HEAVY_ATTACK_DURATION)
            if self.time_left(start) > 0 and self.task.use_ultimate() and self.ultimate_available():
                dodge_before_q = self.flash_interrupt_count(("dodge",))
                if self.click_ultimate(time_out=self.ULTIMATE_TIMEOUT):
                    q_ok = True
                    if self.was_interrupted_since(dodge_before_q, ("dodge",)):
                        interrupted = True
                    q_cd = self.verify_ultimate_entered_cd()
                self.sleep(min(0.05, self.ATTACK_INTERVAL) if quickswap else 0.1)
            e_ok, e_interrupted, e_cd = self._perform_leaping_skill_qte(start)
            if e_interrupted:
                interrupted = True
        if self.time_left(start) > 0:
            self.try_execute()
            if not quickswap or not (e_ok or q_ok):
                self.continues_normal_attack(0.15, interval=self.ATTACK_INTERVAL)
        if e_ok or q_ok:
            if e_cd is True or q_cd is True:
                confirmed = True
            elif (e_ok and e_cd is False) or (q_ok and not e_ok and q_cd is False):
                confirmed = False
            else:
                confirmed = None
            self.mark_buff_with_verification(interrupted=interrupted, confirmed=confirmed)
        self.switch_next_char()
