"""灰姑娘战斗轴：5★ 燃烧·直伤主C（厄什栗 / Ashley）。"""

from __future__ import annotations

import time

from tasks.combat.character import BaseChar
from tasks.combat.hud_state import (
    ULTIMATE_STATE_COOLDOWN,
    ULTIMATE_STATE_QUENCHED,
    ULTIMATE_STATE_READY,
)


class Cinderella(BaseChar):
    """灰姑娘 — 5★ 燃烧·直伤主C（淬火 12s / 热能 120 / 烈焰灰烟 102）。

    输出轴依据 docs/silver_palace_combat_rotations.md 3.2 与视频教学（BV1s3URzPEhK / BV18ASbzqENY）：
    - Q 进入「淬火 Quenched」12s（严禁连按两次 Q，否则会提前退出淬火）；
    - 淬火态短按 E 打一段起手 → 淬火普攻 4 段攒满 120 热能 → 长按普攻释放强化重击 →
      烈焰灰烟满时短按 E 追击（穿插处决提示 F），循环 2 轮；
    - 遵循视频结论：淬火大招期间的强化重击不做盲目切人（易丢伤害），保留完整爆发；
    - 合轴模式优化：
      1. 提供 ``quickswap_assist()`` 给队友微切调用（如考狄莱 A4 起跳微切）：非大招短按 E 枪幕
         可后台脱手持续，点完 E 立刻交回不浪费站场时间；
      2. 收尾二段 Q（All to Ashes）后复仇之焰自动补满 → 短按 E 枪幕脱手后立刻切人取消后摇
         （仅当 E 未就绪/被吞时才补短普攻兜底）。

    热能/烈焰灰烟/复仇之焰与技能 CD 读屏尚未实机校准：
    Q 读屏门控「先验后按」（tasks/combat/hud_state.py 的 Q 三态）：
    - 每次 Q 决策前先抓新帧读 ready/quenched/cooldown，不用上一帧缓存状态做决定；
    - 起手只在 ready（或关闭 HUD 读屏的盲发口径）时按一段 Q；已淬火 / 冷却 / 读屏未命中一律不按；
    - 收尾只在 fresh 读屏仍为 quenched（或关闭 HUD 读屏的盲发口径）时按二段 Q，否则跳过；
    - click_ultimate 对 ultimate 每次调用最多发一次键，读屏滞后时只轮询新帧确认、绝不自动补按
      （见 BaseChar._press_action），避免二段 Q 变连按提前退淬火或切人前空开大；
    其余 E 按 Assumed Actions（默认 skill,ultimate）盲发并带发键冷却；
    F 处决仅在识别到 F 键帽 + 红白圆环提示且冷却结束时按（2026-12-19 取消盲发）；
    普攻与长按左键强化重击直接出手。
    """

    ULTIMATE_TIMEOUT = 0.6
    SKILL_TIMEOUT = 0.5
    HEAVY_ATTACK_DURATION = 0.8
    ATTACK_BURST = 1.6
    ATTACK_INTERVAL = 0.12
    MAX_CYCLES = 2
    MAIN_DPS_PERFORM_WINDOW = 10.0
    EXTRA_CYCLE_MIN_LEFT = 1.5

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.perform_window = self.MAIN_DPS_PERFORM_WINDOW

    def quickswap_assist(self) -> bool:
        """被考狄莱等队友微切入场：处决提示优先按 F，否则点一次非大招脱手短 E 后立刻返回。

        禁止 0.1s 间隔自动补按与阻塞等 HUD 暗化，避免短 E 起手动画未暗化时连按或拖慢回切窗口。
        """
        self.check_combat()
        self.try_execute()
        if self.skill_available():
            return self.click_skill(
                time_out=min(self.SKILL_TIMEOUT, 0.35),
                allow_repress=False,
                confirm_hud=False,
            )
        return False

    def _run_quenched_cycle(self, start: float):
        # 淬火普攻 4 段（20/20/20/60 热能）攒满 120 热能
        if self.time_left(start) <= 0:
            return
        self.continues_normal_attack(self.ATTACK_BURST, interval=self.ATTACK_INTERVAL)
        # 处决提示出现时按 F
        if self.time_left(start) > 0:
            self.try_execute()
        # 热能满 120 后长按普攻释放强化重击（大招内保持在场打满，不盲切丢伤害）
        if self.time_left(start) > 0:
            self.heavy_attack(self.HEAVY_ATTACK_DURATION)
        # 烈焰灰烟满后短按 E 后跳射击追击（被吞/不可用时短普攻兜底）
        if self.time_left(start) > 0:
            if not self.click_skill(time_out=self.SKILL_TIMEOUT):
                self.continues_normal_attack(0.15, interval=self.ATTACK_INTERVAL)

    def _read_q_state_fresh(self) -> tuple[str | None, bool]:
        """先验：抓新帧读 Q 三态（ready / quenched / cooldown），返回 (state, hud_enabled)。

        - HUD 读屏关闭（HUD Skill Readout=False）：返回 (None, False)，走 Assumed Actions 盲发口径
          （每段 Q 只发一次键）；
        - 读屏开启但本帧无 [Q] 锚点/识别失败：返回 (None, True)，调用方必须保守跳过 Q 发键，
          绝不拿滞后或未知状态盲按（防止空开大 / 提前退淬火）。
        """
        enabled_fn = getattr(self.task, "hud_skill_readout_enabled", None)
        if not callable(enabled_fn) or not enabled_fn():
            return None, False
        getter = getattr(self.task, "get_hud_ultimate_state", None)
        if not callable(getter):
            return None, False
        try:
            state = getter(fresh=True)
        except TypeError:
            # 兼容只接受 frame 参数的旧测试桩/自定义队伍包读屏 getter
            state = getter()
        if state is None:
            return None, True
        return str(state).strip().lower(), True

    def do_perform(self):
        start = time.time()
        self.check_combat()
        quickswap = self.quickswap_enabled()
        # Q 进淬火（12s）：先验后按。先抓新帧读三态，再决定是否按一段 Q；
        # 已在淬火态 / 冷却中 / HUD 开启但读屏未命中，一律不按，防读屏滞后把一段 Q 按成二段退淬火。
        q_state, hud_on = self._read_q_state_fresh()
        if q_state == ULTIMATE_STATE_QUENCHED:
            self.logger.debug("灰姑娘已在淬火态，跳过起手一段 Q 防误退")
        elif q_state == ULTIMATE_STATE_READY or (q_state is None and not hud_on):
            if self.time_left(start) > 0:
                # HUD 开启时要求发键前 fresh 状态仍为 ready（防决策与发键之间状态跳变/滞后误判）
                expected = (ULTIMATE_STATE_READY,) if hud_on else None
                if not self.click_ultimate(
                    time_out=self.ULTIMATE_TIMEOUT, expected_states=expected
                ) and hud_on:
                    self.logger.info(
                        "灰姑娘起手 Q 未发出或未在确认窗内看到进入淬火（读屏滞后/被吞），不补按防误退淬火"
                    )
                self.sleep(min(0.08, self.ATTACK_INTERVAL) if quickswap else 0.15)
        elif q_state == ULTIMATE_STATE_COOLDOWN:
            self.logger.debug("灰姑娘 Q 读屏显示冷却中，跳过起手一段 Q")
        else:
            self.logger.info("灰姑娘起手 Q 读屏未命中（读屏滞后/无锚点），跳过起手一段 Q 防误退淬火")
        # 淬火态 E 起手
        if self.time_left(start) > 0:
            if self.click_skill(time_out=self.SKILL_TIMEOUT):
                self.sleep(min(0.08, self.ATTACK_INTERVAL) if quickswap else 0.15)
        # 淬火爆发循环：4 段普攻攒热能 → 强化重击 → E 追击
        for cycle in range(self.MAX_CYCLES):
            if cycle > 0 and self.time_left(start) <= self.EXTRA_CYCLE_MIN_LEFT:
                break
            if self.time_left(start) <= 0:
                break
            self._run_quenched_cycle(start)
        # 收尾二段 Q（All to Ashes）：先抓新帧确认仍在淬火态才按，且只按一次；
        # 读屏显示已不淬火、或 HUD 开启但未命中锚点（滞后/遮挡）时宁可跳过，绝不在切人前
        # 盲按 Q 空开新淬火或误把一段 Q 当二段按掉。
        if self.time_left(start) > 0:
            end_state, end_hud_on = self._read_q_state_fresh()
            if end_state == ULTIMATE_STATE_QUENCHED or (end_state is None and not end_hud_on):
                # HUD 开启时要求发键前 fresh 状态仍为 quenched（决策后淬火恰好到期就不空开新淬火）
                expected = (ULTIMATE_STATE_QUENCHED,) if end_hud_on else None
                if not self.click_ultimate(
                    time_out=self.ULTIMATE_TIMEOUT, expected_states=expected
                ) and end_hud_on:
                    self.logger.info(
                        "灰姑娘收尾 Q 未发出或未在确认窗内看到退出淬火（读屏滞后/被吞），不补按防空开大"
                    )
                self.sleep(min(0.05, self.ATTACK_INTERVAL) if quickswap else 0.1)
            elif end_state in (ULTIMATE_STATE_READY, ULTIMATE_STATE_COOLDOWN):
                self.logger.info("灰姑娘读屏未处于淬火态，跳过收尾二段 Q 避免切人前空开大招")
            else:
                self.logger.info("灰姑娘收尾 Q 读屏未命中（读屏滞后/无锚点），跳过二段 Q 避免空开大/误退")
        if self.time_left(start) > 0:
            finisher_skill_ok = self.click_skill(time_out=self.SKILL_TIMEOUT)
            if not quickswap or not finisher_skill_ok:
                self.continues_normal_attack(0.15, interval=self.ATTACK_INTERVAL)
        self.switch_next_char()
