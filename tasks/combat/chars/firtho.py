"""法索战斗轴：4★ 辐射·生存治疗（斜角诊所医生）。"""

from __future__ import annotations

import time

from tasks.combat.character import BaseChar


class Firtho(BaseChar):
    """法索 — 4★ 辐射·生存治疗（极短站场：Q → 长按 E → 切人）。

    输出轴依据 docs/silver_palace_combat_rotations.md 4.5 及公开攻略：
    - 特殊血清随时间自动恢复，无需站场普攻攒针剂；
    - 核心为长按 E（约 1.6s）：技能完整结束时给全队施加持续回血（12s）与最多 8 层血清增攻；
      长按期间受击会自动叠满层数并免伤，因此不要提前打断长按 E；
    - Q 绝技可前置释放并衔接长按 E，放完直接交棒给队友。

    特殊血清数量、技能 CD 读屏尚未实机校准：
    E/Q 按 Assumed Actions（默认 skill,ultimate）盲发并带发键冷却；
    F 处决仅在识别到 F 键帽 + 红白圆环提示时按（2026-12-19 取消盲发）。
    """

    ULTIMATE_TIMEOUT = 0.6
    CHARGED_SKILL_DURATION = 1.6
    ATTACK_INTERVAL = 0.08

    def do_perform(self):
        start = time.time()
        self.check_combat()
        buff_applied = False
        # Q：绝技前置
        if self.time_left(start) > 0:
            if self.click_ultimate(time_out=self.ULTIMATE_TIMEOUT):
                buff_applied = True
            self.sleep(0.1)
        # 核心：完整长按 E，技能结束后挂全队持续回血与血清增攻
        if self.time_left(start) > 0 and self.skill_available():
            if self.hold_skill(self.CHARGED_SKILL_DURATION):
                buff_applied = True
        # 处决提示出现时按 F，短普攻收尾后立刻交棒
        if self.time_left(start) > 0:
            self.try_execute()
            self.continues_normal_attack(0.15, interval=self.ATTACK_INTERVAL)
        if buff_applied:
            self.mark_buff_applied()
        self.switch_next_char()
