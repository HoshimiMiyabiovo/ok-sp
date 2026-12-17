"""侦探行令（国服 PC pass）的判定规则（纯逻辑，离线可测）。

借鉴 Xicheng-Z/ok-sp 的 detective.py / pass_xp.py：
- 两个页签（pass_track / pass_tasks），只识别一个激活页签，双页签同时命中=证据冲突；
- 领取按钮必须是画面中唯一的、亮起的可点按钮；
- 回执要求：领取按钮消失 + 红点熄灭 + 经验/等级增量自洽（gain == 周经验增量）。
- 冻结条件：滑动中/布局参照物缺位时不给出动作。

只判定，不 OCR 不点击。坐标/文案由上层按实机取证注入。
"""

from dataclasses import dataclass
from typing import Optional

TRACK, TASKS = "pass_track", "pass_tasks"


@dataclass(frozen=True)
class PassView:
    page: str = ""
    active: str = ""                 # TRACK / TASKS / ""
    layout_ok: bool = False          # 布局参照物（锁扣/徽章/等级卡）是否齐全
    dot: Optional[bool] = None        # 当前页签红点
    checked: bool = False            # 当日行令是否都已领
    claim_point: Optional[tuple] = None
    level: Optional[int] = None
    xp: Optional[int] = None
    weekly: Optional[int] = None

    def unknown(self):
        return (
            self.page != "侦探行令"
            or self.active not in (TRACK, TASKS)
            or not self.layout_ok
            or self.dot is None
        )


def pass_decision(before):
    """只读判定：单页签 + 红点亮 + 行令已领 + 唯一按钮 → claim。"""

    if before.unknown():
        return "unknown"
    if not before.dot or not before.checked:
        return "skip"
    if before.claim_point is None:
        return "unknown"
    return "claim"


def pass_verified(before, after):
    """回执：按钮消失 + 红点熄灭 + 经验自洽；轨迹页只查红点。"""

    if before.unknown() or after.unknown():
        return False
    if before.active != after.active:
        return False
    if before.claim_point is None or after.claim_point is not None:
        return False
    if not before.dot or after.dot:
        return False
    if before.active == TRACK:
        return True  # 轨迹页只核红点，经验读数不参与
    if None in (before.level, before.xp, before.weekly,
                after.level, after.xp, after.weekly):
        return False
    gain = (after.level - before.level) * 1000 + after.xp - before.xp
    return gain > 0 and gain == after.weekly - before.weekly
