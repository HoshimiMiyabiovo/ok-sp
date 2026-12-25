"""城市地产收益领取的判定规则（纯逻辑，不抓帧不点击，离线可测）。

借鉴 Xicheng-Z/ok-sp 的 estate_run.py / estate.py 与 yibo/ok-spa 的 estate.py：
- 里程碑：点击后余额增量必须等于预览值，且其他读数不变；
- 普通收益：收益清零 + 余额增量一致 + 冷却开始，三者同时成立才算回执；
- 冷却中直接跳过，不发输入；
- 证据不完整（余额/收益/冷却读不清）一律不提交。

本文件只做「给两帧观察，判定是否成立」，不含 OCR/坐标/按键。页面定位由上层任务提供
（正式流程 `tasks/estate.py` 经实机 OCR/模板识别；骨架 `EstateIncomeTask` 需手工注入坐标）。
"""

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class EstateView:
    """一帧地产页的结构化读数。数值对为两栏余额（左/右），读不清用 None。"""

    page: str = ""
    balance: tuple = (None, None)
    amount: tuple = (None, None)      # 「当前可领取」预览
    rate: tuple = (None, None)        # 每分钟收益，用于单栏跨 1 分钟 tick 的容差上限（1..rate）
    milestone: tuple = (None, None)   # 里程碑奖励预览
    milestone_ready: Optional[bool] = None
    available: Optional[bool] = None  # 普通收益是否可领
    cooldown: Optional[int] = None    # None=无冷却；>0=剩余秒数


def delta(before, after):
    """两栏余额增量；任一栏读不清返回 (None, None)。"""

    if (None in before.balance or None in after.balance
            or len(before.balance) != len(after.balance)):
        return (None, None)
    return tuple(b - a for a, b in zip(before.balance, after.balance))


def complete_view(view):
    """读数是否完整到足以提交点击。"""

    return (
        view.page == "地产"
        and None not in view.balance
        and None not in view.amount
        and None not in view.rate
        and view.milestone_ready is not None
        and view.available is not None
    )


def should_skip(view):
    """返回跳过原因；空串表示可以继续判定是否领取。"""

    if not complete_view(view):
        return "读数不完整，未提交点击"
    if view.cooldown is not None and view.cooldown > 0 and view.milestone_ready is False:
        return f"普通收益冷却中（剩余 {view.cooldown}s），跳过"
    if view.milestone_ready is None:
        return "里程碑状态不明，跳过"
    return ""


def choose_action(view):
    """本帧该点什么：milestone / income / None（不点）。"""

    if should_skip(view):
        return None
    return "milestone" if view.milestone_ready else "income"


def verified_milestone(before, after):
    """里程碑回执：余额增量恰等于预览，且收益/速率不变、里程碑状态复位。"""

    if after.milestone_ready is not False:
        return False
    if before.amount != after.amount or before.rate != after.rate:
        return False
    if before.milestone in ((None, None), ()) or before.milestone == after.milestone:
        return False
    return delta(before, after) == tuple(before.milestone)


def verified_income(before, after, *, allow_single_column_extra=False):
    """普通收益回执：收益清零 + 余额增量一致 + 冷却开始。

    allow_single_column_extra 只对「单栏余额比预览多出不超过该栏 1 分钟收益、
    且该栏速率>0」的实机特例放行（2026-12-19：跨 tick 多 +1；2026-12-21：
    预览 16,588 → 实际 +16,591（+3，+9/分钟），游戏端预览读数刷新滞后），
    并如实返回实际增量（不伪装成精确相等）。默认关闭。
    """

    if after.amount != (0, 0) or after.available is not False:
        return False
    if before.milestone != after.milestone or before.milestone_ready != after.milestone_ready:
        return False
    if before.rate != after.rate:
        return False
    # 领取前无冷却，领取后必须开始冷却。
    if before.cooldown not in (None, 0):
        return False
    if after.cooldown is None or after.cooldown <= 0:
        return False

    change = delta(before, after)
    if None in change:
        return False
    if change == tuple(before.amount):
        return True
    return bool(allow_single_column_extra and _single_column_extra(change, before))


def _single_column_extra(change, before):
    """实机特例：只有一栏有变化且比预览多出 1 ~ 该栏 1 分钟收益（该栏速率>0）。

    2026-12-21 实机：城市地产「当前可领取」显示 16,588，点击后余额实际
    41,744 → 58,335（+16,591，多 3）；该栏速率 +9/分钟，多出的 3 恰是预览
    读数刷新滞后约 20s 的收益。只在「增量 ≥ 预览、单栏、且多出量不超过该栏
    1 分钟速率（至少 1）」时放行；少于预览/多栏变化/无速率栏仍判 False。
    """

    amount = tuple(before.amount)
    rate = tuple(before.rate)
    if any(a is None for a in amount) or any(r is None for r in rate):
        return False
    extra = sum(change) - sum(amount)
    if extra < 1:
        return False
    changed = [i for i in range(2) if change[i] != amount[i]]
    if len(changed) != 1:
        return False
    index = changed[0]
    if rate[index] <= 0:
        return False
    overshoot = change[index] - amount[index]
    return 0 < overshoot <= max(1, int(rate[index]))
