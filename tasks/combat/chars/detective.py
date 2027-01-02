"""侦探（女）战斗轴：5★ 重力·直伤主C（初始主角，代号「鸦爪」）。"""

from __future__ import annotations

import time

from tasks.combat.character import BaseChar


class Detective(BaseChar):
    """侦探（女）— 5★ 重力·直伤主C。

    输出轴依据 docs/silver_palace_combat_rotations.md 3.1 与视频教学（BV1BRSFzuEGq）：
    - 能量条已满时进场先长按 E「贯穿蓄力射击」（再由 Q 取消后摇，避免 Q 动画吞掉长 E）；
    - Q「重力场」（伤害 + 约 3s 重力场 + 3s 时缓）不再无脑起手（2026-12-28 使用者口径 B）：
      势能满 → 先长按 E 再 Q（Prydwen 轴 `长按 E → Q → E 链…`）；势能不满 → 先 E 链/重击攒势能，
      满 100 长按 E 之后再接 Q；整个窗口都没攒满势能（没打出强化长按 E）才用 Q 收尾；
      每个 perform 窗口 Q 最多打出一次；
    - 双核心连招（依据实机 6 格子弹读屏自动切换）：
      1. 常规/合轴主力 **3E + A**（E1 → E2 → E3 → 派生 5A 普攻补 2 弹）：E1/E2 段间严禁插普攻
         或切人打断连段；每段 E 后立刻检满能量释放长按 E；
      2. 低弹（剩 2 弹）**2E + A + E**（E1 → E2 → 派生蓄力射击补 2 弹 → 派生翻滚 E）：
         在 2 弹时不断弹并流畅回弹续轴；
    - 合轴模式优化：满能量强化长按 E 与派生 5A/翻滚 E 结尾可立刻切人取消后摇，
      减少无意义普攻填充；E1/E2 途中永不切人。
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
    # 侦探短按 E 没有冷却、只消耗子弹：HUD 图标始终亮起，禁用「E 图标暗化进入 CD」门控与
    # 0.1s 自动补按，改用子弹消耗核验（见 _capture_action_baseline / _action_confirmed_without_cd），
    # 防止开启 HUD Skill Readout 后单次 click_skill 连按爆弹并触发普攻打断 E1→E2→E3。
    AUTO_REPRESS_ACTIONS = frozenset()
    SKILL_HUD_CD_CONFIRM = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.perform_window = self.MAIN_DPS_PERFORM_WINDOW
        self._ultimate_done = False

    def _capture_action_baseline(self, action: str, frame=None):
        if action == "skill":
            getter = getattr(self.task, "get_player_ammo_count", None)
            if callable(getter):
                try:
                    return getter(frame)
                except TypeError:
                    return getter()
        return None

    def _action_confirmed_without_cd(self, action: str, baseline, frame=None) -> bool | None:
        if action == "skill" and baseline is not None:
            getter = getattr(self.task, "get_player_ammo_count", None)
            if callable(getter):
                try:
                    after = getter(frame)
                except TypeError:
                    after = getter()
                if after is not None and after < baseline:
                    return True
        return None

    def _try_charged_skill(self, start: float) -> bool:
        """能量条满时释放强化长按 E「贯穿蓄力射击」，出手成功后立刻接 Q（见 `_try_ultimate`）。

        2026-12-19 使用者口径：E 本身没有 CD，短按 E 只受子弹数量限制；强化长按 E
        不受子弹数量限制，能量条（重力势能）满就能放。因此只看 is_player_energy_full()，
        不能把 action_available('skill') 的盲发防连按冷却（Assumed Action Cooldown）
        当成技能 CD——旧实现短 E 链后 0.3s 检查恒 False，长 E 永远发不出去。
        """
        if self.time_left(start) <= 0 or not self.task.is_player_energy_full():
            return False
        self.logger.info("能量条已满：长按 E 强化射击")
        fired = self.hold_skill(self.CHARGED_SKILL_DURATION, require_available=False)
        if fired:
            # 2026-12-28 使用者口径：满能量长按 E 之后再 Q（Prydwen 轴：长按 E → 用 Q 取消后摇）
            self._try_ultimate(start)
        return fired

    def _try_ultimate(self, start: float, *, require_time_left: bool = True) -> bool:
        """Q 终结技「重力场」：直伤 + 约 3s 重力场（最多 3 跳）+ 3s 时缓。

        2026-12-28 使用者口径（B 方案，更贴攻略）：
        - 势能满 → 先长按 E，再用 Q 取消后摇（Prydwen 轴 `长按 E → Q → E 链…`）；
        - 势能不满 → 不先交 Q：先 E 链/重击攒势能，满 100 长按 E 之后再接 Q；
        - 整个窗口都没攒满势能（没打出强化长按 E）才用 Q 收尾。
        每个 perform 窗口 Q 最多打出一次（`_ultimate_done`）；`Use Ultimate` 开关仍由
        `click_ultimate` 门控。收尾调用传 require_time_left=False（窗口最后一个动作，不再
        受剩余预算门控，否则势能一直没满的窗口会因为 time_left<=0 把 Q 整段丢掉）。
        """
        if self._ultimate_done:
            return False
        if require_time_left and self.time_left(start) <= 0:
            return False
        if not self.click_ultimate(time_out=self.ULTIMATE_TIMEOUT):
            return False
        self._ultimate_done = True
        self.sleep(min(0.05, self.ATTACK_INTERVAL) if self.quickswap_enabled() else 0.1)
        return True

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

    def _press_chain_skill(self, start: float, hit_idx: int, *, final_hit: bool = False) -> tuple[bool, bool]:
        """在 E 连段中打出单段短 E；返回 ``(skill_sent, charged_fired)``。"""
        if self.time_left(start) <= 0:
            return False, False
        if self._try_charged_skill(start):
            return False, True
        ammo = self.task.get_player_ammo_count()
        if ammo is not None and ammo <= 0:
            return False, False
        if hit_idx > 0 and not self._wait_skill_ready_for_chain(start):
            if self.time_left(start) <= 0:
                return False, False
            if not self.skill_available():
                self.continues_normal_attack(self.ATTACK_BURST, interval=self.ATTACK_INTERVAL)
                return False, False
        if not self.click_skill(time_out=self.SKILL_TIMEOUT):
            self.continues_normal_attack(self.ATTACK_BURST, interval=self.ATTACK_INTERVAL)
            return False, False
        if self.time_left(start) > 0:
            gap = min(0.12, self.SKILL_CHAIN_INTERVAL) if final_hit else self.SKILL_CHAIN_INTERVAL
            self.sleep(gap)
        if self._try_charged_skill(start):
            return True, True
        return True, False

    def _run_two_ammo_eeae(self, start: float) -> bool:
        """低弹（2 弹）专属连招 2E + A + E（BV1BRSFzuEGq）：
        E1 → E2（严禁断连）→ 左键触发派生蓄力射击补 2 弹 → 派生翻滚 E。
        返回本段是否已打出满能量强化长按 E。
        """
        for hit_idx in range(2):
            sent, charged = self._press_chain_skill(start, hit_idx, final_hit=(hit_idx == 1))
            if charged:
                return True
            if not sent:
                return False
        # E2 后点左键触发派生蓄力射击（+2 弹）
        if self.time_left(start) > 0:
            self.normal_attack()
            self.sleep(min(0.15, self.ATTACK_BURST))
        if self._try_charged_skill(start):
            return True
        # 派生蓄力后接翻滚 E
        if self.time_left(start) > 0:
            _, charged = self._press_chain_skill(start, 2, final_hit=True)
            if charged:
                return True
        return False

    def _run_cycle(self, start: float, heavy_hits: int) -> bool:
        """执行一轮核心连招（2 弹走 2E+A+E，其余走 3E+A）+ 处决 + 重击补弹。
        返回本轮末尾是否刚刚打出满能量强化长按 E（可供合轴模式顺势切人）。
        """
        quickswap = self.quickswap_enabled()
        initial_ammo = self.task.get_player_ammo_count()
        charged_fired = False
        need_ammo_refill = False
        if initial_ammo == 2:
            charged_fired = self._run_two_ammo_eeae(start)
        else:
            # 干净连续短按 E 三段（E1→E2→E3，共 +60 势能）；E 无 CD 只受子弹限制：
            # 0 发时立刻转去普攻/蓄力补弹，不空按 E；段间绝不插普攻打断连招。
            for hit_idx in range(self.SKILL_CHAIN_HITS):
                if self.time_left(start) <= 0:
                    break
                if self._try_charged_skill(start):
                    charged_fired = True
                    break
                ammo = self.task.get_player_ammo_count()
                if ammo is not None and ammo <= 0:
                    need_ammo_refill = True
                    break
                sent, charged = self._press_chain_skill(
                    start, hit_idx, final_hit=(hit_idx + 1 >= self.SKILL_CHAIN_HITS)
                )
                if charged:
                    charged_fired = True
                    break
                if not sent:
                    break
            # 第 3 段 E 结束（或没子弹时）接派生 5A 普攻补弹（3E+A），绝不打断 E1/E2
            if not charged_fired and self.time_left(start) > 0:
                burst = self.ATTACK_BURST if need_ammo_refill else min(0.15, self.ATTACK_BURST)
                self.continues_normal_attack(burst, interval=self.ATTACK_INTERVAL)
            if not charged_fired and self._try_charged_skill(start):
                charged_fired = True
        # 处决提示出现时按 F（读屏不可用时不按，避免 F 兼交互键误触）
        if self.time_left(start) > 0:
            self.try_execute()
        # 蓄力攻击（长按左键）命中补 2 弹 + 15 势能，随后立刻复检满能量 HOLD E
        for _ in range(heavy_hits):
            if self.time_left(start) <= 0:
                break
            self.heavy_attack(self.HEAVY_ATTACK_DURATION)
            if not quickswap:
                self.continues_normal_attack(0.15, interval=self.ATTACK_INTERVAL)
            if self._try_charged_skill(start):
                charged_fired = True
            elif quickswap and self.time_left(start) > 0:
                # 能量未满时仅补一下轻普攻衔接，避免合轴多余后摇
                self.normal_attack()
                self.sleep(min(0.08, self.ATTACK_INTERVAL))
                if self._try_charged_skill(start):
                    charged_fired = True
        return charged_fired

    def do_perform(self):
        start = time.time()
        self.check_combat()
        quickswap = self.quickswap_enabled()
        self._ultimate_done = False
        # 势能（重力势能）已满：进场先打强化长按 E，成功后立刻 Q 取消后摇（_try_charged_skill 内）；
        # 势能不满不再起手交 Q：先 E 链/重击攒势能，满 100 长按 E 之后再 Q（见 _try_ultimate）。
        self._try_charged_skill(start)
        last_charged = False
        for cycle in range(self.MAX_CYCLES):
            if cycle > 0 and self.time_left(start) <= self.EXTRA_CYCLE_MIN_LEFT:
                break
            if self.time_left(start) <= 0:
                break
            last_charged = self._run_cycle(start, self.HEAVY_ATTACK_HITS)
        if self.time_left(start) > 0:
            if quickswap:
                # 合轴模式：满能量先打长按 E 后直接秒切，不补多余普攻后摇
                if not last_charged:
                    self._try_charged_skill(start)
            else:
                self.continues_normal_attack(0.15, interval=self.ATTACK_INTERVAL)
                self._try_charged_skill(start)
        if not self._ultimate_done:
            # 整个窗口都没攒满势能（没打出强化长按 E）→ 用 Q 收尾铺重力场
            self._try_ultimate(start, require_time_left=False)
        self.switch_next_char()
