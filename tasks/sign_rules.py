"""活动签到（开幕签到 01–07）与漫游足迹礼盒的判定规则（纯逻辑，离线可测）。

借鉴 Xicheng-Z/ok-sp 的 signin.py / roam.py / daily_plan.py：
- 签到：7 格状态必须是「已领取→待领取→待签到」的有序单调序列；默认严格模式只允许唯一
  一个「待领取」，2026-12-24 实机「十四日推演」多格同领场景可传 `allow_multi_ready=True`；
  非连续日期不领。
- 漫游足迹：五档 20/40/60/80/100，只暴露最高一档可领礼盒；领取后该档从
  ready 变 checked、其余档与积分不变才算回执。

只判定，不 OCR 不点击。坐标/文案由上层按实机取证注入。
"""

from dataclasses import dataclass
from typing import Optional

READY, DONE, WAIT = "待领取", "已领取", "待签到"
TIERS = (20, 40, 60, 80, 100)
_PHASE = {DONE: 0, READY: 1, WAIT: 2}


@dataclass(frozen=True)
class SignView:
    page: str = ""
    states: tuple = ()           # 7 格状态，按 01..07 排列
    claim_point: Optional[tuple] = None  # 待领取格的可点坐标（上层给）

    def unknown(self):
        return self.page != "签到" or len(self.states) != 7


def sign_decision(before, *, allow_multi_ready=False):
    """只读判定签到页下一步：claim / skip / unknown。

    2026-12-24 实机「十四日推演」：多日未领时会同时出现多个「待领取」（如 08–11），
    点击其中任意一格会一次性全部领为「已领取」。`allow_multi_ready=False` 保持旧的
    「仅唯一待领取」严格口径；实机多格场景传 `allow_multi_ready=True`。
    """

    if before.unknown():
        return "unknown"
    states = before.states
    # 有序单调：不允许「已领取」出现在「待签到」之后。
    phase = 0
    for state in states:
        if state not in _PHASE:
            return "unknown"
        next_phase = _PHASE[state]
        if next_phase < phase:
            return "unknown"
        phase = next_phase
    ready_count = states.count(READY)
    if ready_count == 0:
        return "skip" if DONE in states else "unknown"
    if before.claim_point is None:
        return "unknown"
    if ready_count == 1 or allow_multi_ready:
        return "claim"
    return "unknown"


def sign_verified(before, after, *, allow_multi_ready=False):
    """签到回执：待领取格变为「已领取」，其余「已领取/待签到」不动。"""

    if after.unknown():
        return False
    ready_count = before.states.count(READY)
    if ready_count == 0:
        return False
    if not allow_multi_ready and ready_count != 1:
        return False
    expected = tuple(DONE if state == READY else state for state in before.states)
    return expected == after.states


@dataclass(frozen=True)
class RoamView:
    page: str = ""
    points: Optional[int] = None
    ready_gifts: frozenset = frozenset()    # 亮起的足迹礼盒档位
    checked_gifts: frozenset = frozenset()  # 已领取的档位
    gift_point: Optional[tuple] = None      # 最高可领档的可点坐标

    def unknown(self):
        return (
            self.page != "城中漫游"
            or self.points is None
            or (self.ready_gifts | self.checked_gifts) - set(TIERS)
            or self.ready_gifts & self.checked_gifts
        )


def roam_decision(before):
    """只规划当前可领的最高一档礼盒；快照不一致一律 unknown。"""

    if before.unknown():
        return "unknown"
    if before.ready_gifts:
        tier = max(before.ready_gifts)
        if before.gift_point is not None:
            return f"gift:{tier}"
    return "skip"


def roam_verified(before, after, attempted):
    """足迹礼盒回执：该档从 ready 移到 checked，积分与其他档不变。"""

    if before.unknown() or after.unknown():
        return False
    if not attempted.startswith("gift:"):
        return False
    tier = int(attempted.split(":", 1)[1])
    if tier not in before.ready_gifts:
        return False
    return (
        after.ready_gifts == before.ready_gifts - {tier}
        and after.checked_gifts == before.checked_gifts | {tier}
        and after.points == before.points
    )
