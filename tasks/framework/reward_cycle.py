"""领取类模块的三段式判定骨架：Snapshot → decision → verified（纯逻辑）。

借鉴 Xicheng-Z/ok-sp 的 reward_cycle.py / daily_plan.py：
- Snapshot 只描述「同一帧观察到什么」，不描述「打算怎么改状态」；
- decision 只读 Snapshot 决定 claim / skip / unknown，证据不全一律 unknown；
- verified 比较前后两帧，要求回执是**显式变化**（状态跃迁/数值增量/目标消失），
  绝不允许「计划值」代替实际观察值推进状态。

上层任务负责取帧、OCR、点击；本模块只做判定，便于用假数据离线测试。
"""

from dataclasses import dataclass, replace
from typing import Any


@dataclass(frozen=True)
class Target:
    key: str
    point: tuple


@dataclass(frozen=True)
class Snapshot:
    """一帧的结构化观察。unknown=True 表示该帧证据不足，不能据此发输入。"""

    page: str = ""
    payload: tuple = ()
    targets: tuple[Target, ...] = ()
    unknown: bool = False

    def target(self, key):
        for item in self.targets:
            if item.key == key:
                return item.point
        return None


def require(condition, snapshot=None):
    """证据不满足时返回统一的 unknown 快照，不抛异常打断整条链。"""

    return snapshot if not condition else None


class RewardModule:
    """子类实现 decision(before) 与 verified(before, after)。"""

    module_id = "reward"
    title = "奖励领取"
    order = 100
    evidence = None  # 由上层按实机取证情况注入，默认无证据 -> 禁止自动输入
    config_key = None
    claim_key = "claim"

    def decision(self, before):
        raise NotImplementedError

    def verified(self, before, after):
        raise NotImplementedError

    @staticmethod
    def single_ready(states, ready="待领取"):
        """判断是否恰好只有一处「可领」（多处或零处均返回 False，不随便挑一个）。"""

        return states.count(ready) == 1

    @staticmethod
    def state_advanced(before_states, after_states, ready="待领取", done="已领取"):
        """领取后的合法回执：恰好一个 ready 变成 done，其余不变。"""

        if len(before_states) != len(after_states):
            return False
        if before_states.count(ready) != 1:
            return False
        index = before_states.index(ready)
        expected = list(before_states)
        expected[index] = done
        return tuple(expected) == tuple(after_states)

    @staticmethod
    def balance_gain(before, after, expected):
        """余额回执：后一帧减前一帧等于声明的收益；读不清就不许通过。"""

        if any(v is None for v in before + after + expected):
            return False
        return tuple(b - a for a, b in zip(before, after)) == tuple(expected)

    @staticmethod
    def with_target(snapshot, key, point):
        if point is None:
            return snapshot
        return replace(snapshot, targets=snapshot.targets + (Target(key, point),))
