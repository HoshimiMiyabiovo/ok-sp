"""考狄莱战斗轴：4★ 燃烧·直伤压制（OZ 冶金学院「坏学生」，电锯）。"""

from __future__ import annotations

import time

from tasks.combat.character import BaseChar


class Cordelia(BaseChar):
    """考狄莱 — 4★ 燃烧·直伤压制（电锯速度 120）。

    输出轴依据 docs/silver_palace_combat_rotations.md 4.2：
    Q → 长按 E（电锯 1~2s 叠电锯速度）→ 普攻 4 段 → 化解键特殊招架 →
    长按普攻蓄力（按住切人让动作在后台完成）→ 处决提示按 F → 交棒。
    电锯速度条、技能 CD、特殊招架读屏尚未实机校准：Q/长按 E 按 Assumed Actions
    （默认 skill,ultimate）盲发并带发键冷却；处决 F 仅在识别到 F 键帽 + 红白圆环提示时按
    （2026-12-19 取消盲发）；
    化解 parry 不在盲发名单，只能由红黄闪光检测触发；普攻与长按左键蓄力直接出手。
    注：Quick-Swap 的「按住蓄力期间切人」需等读屏确认后再实现，当前先松开再切。
    """

    ULTIMATE_TIMEOUT = 0.6
    CHARGED_SKILL_DURATION = 1.2
    HEAVY_ATTACK_DURATION = 0.7
    NORMAL_ATTACK_HITS = 4
    NORMAL_ATTACK_INTERVAL = 0.1
    HEAVY_ATTACK_HITS = 1

    def do_perform(self):
        start = time.time()
        self.check_combat()
        buff_applied = False
        # Q：绝技；电锯速度窗口前置
        if self.time_left(start) > 0:
            if self.click_ultimate(time_out=self.ULTIMATE_TIMEOUT):
                buff_applied = True
            self.sleep(0.1)
        # 长按 E：电锯切锯 1~2s 叠电锯速度
        if self.time_left(start) > 0 and self.skill_available():
            if self.hold_skill(self.CHARGED_SKILL_DURATION):
                buff_applied = True
        # 普攻 4 段
        for _ in range(self.NORMAL_ATTACK_HITS):
            if self.time_left(start) <= 0:
                break
            self.normal_attack()
            self.sleep(self.NORMAL_ATTACK_INTERVAL)
        # 特殊化解（parry 读屏可用时）
        if self.time_left(start) > 0 and self.action_available("parry"):
            self.parry()
        # 长按普攻蓄力 + 处决
        for _ in range(self.HEAVY_ATTACK_HITS):
            if self.time_left(start) <= 0:
                break
            self.try_execute()
            self.heavy_attack(self.HEAVY_ATTACK_DURATION)
        if self.time_left(start) > 0:
            self.continues_normal_attack(0.15, interval=self.NORMAL_ATTACK_INTERVAL)
        if buff_applied:
            self.mark_buff_applied()
        self.switch_next_char()
