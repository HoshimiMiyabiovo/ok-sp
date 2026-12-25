"""玩法骨架：侦探行令 / 咖啡工坊 / 红藤秘弈 / 希尔伯特旅馆（默认禁用）。

借鉴 Els00Qan/ok-sp 的 coffee.py / vine.py / hotel.py 与 Xicheng-Z 的 detective 模块
的职责划分。这类玩法比「领取」复杂得多（导航、出牌、战斗），本工程红线是
「未取证不猜坐标」，因此这里只搭任务壳 + 判定接口占位：

- 每个模块有独立配置开关（默认 False）和坐标/参数项（默认空）；
- 配置不全 / 页面读数未接入 → 拒绝任何点击，只记日志；
- `evidence = PLANNED`，不会被一键日常编排器自动执行；
- 2026-12-19 起统一继承 `PageSkeletonTask`（`tasks/flow_base.py`）：读屏 → 规则判定 →
  坐标点击 → 回执核验 → ActionJournal/FrameGate 的骨架管线已就位；侦探行令的规则
  在 `tasks/detective_rules.py`，其余三个玩法只保留占位钩子（`decide` 恒 unknown）。

真要启用某个玩法，按 AGENTS.md 的校准顺序：确认 ACE 口径 → 实机截图夹具 →
覆写 `read_view()` / `decide` / `verify` → 单模块手跑验证 → 最后才打开开关。
"""

from tasks import detective_rules
from tasks.flow_base import PageSkeletonTask
from tasks.framework.evidence import EvidenceLevel
from tasks.task_ui import apply_task_ui


class DetectivePassTask(PageSkeletonTask):
    """侦探行令：双页签互斥 + 唯一按钮 + 经验自洽。

    注意：真正会点击的实现在 `tasks/detective_pass.py`（`DetectivePassDailyTask` + `DetectivePassFlowMixin`，
    2026-12-19 使用者实机取证：纪事「一键收取」→ 行录「一键收取」）。本骨架是「一键日常」编排器
    的模块，开关仍是 `启用侦探行令`（默认 False）；两者类名故意不同，避免共用
    `configs/<类名>.json` 把未取证骨架和实机流程的配置搅在一起。
    """

    module_id = "detective"
    title = "侦探行令"
    config_key = "启用侦探行令"
    order = 40
    evidence = EvidenceLevel.PLANNED
    page_name = "侦探行令"
    page_unavailable_reason = "双页签/红点/经验读数尚未接入本骨架（实机流程见 DetectivePassDailyTask）"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="侦探行令（骨架）",
            description="侦探行令骨架（未取证，默认禁用）",
            icon="file",
            group="骨架",
        )
        self.skeleton_defaults({
            "启用侦探行令": False,
            "Detective Claim Point": "",
        })

    def decide(self, view):
        return detective_rules.pass_decision(view)

    def point_key_for(self, action):
        return "Detective Claim Point" if action == "claim" else None

    def verify(self, before, after, action):
        return action == "claim" and detective_rules.pass_verified(before, after)

    def action_effect(self, action):
        return "领取按钮消失、红点熄灭、经验增量与周经验自洽"


class CoffeeWorkshopTask(PageSkeletonTask):
    """咖啡工坊：日常/峰值营业，领奖按预算且默认关闭。"""

    module_id = "coffee"
    title = "咖啡工坊"
    config_key = "启用咖啡工坊"
    order = 50
    evidence = EvidenceLevel.PLANNED
    page_name = "咖啡工坊"
    page_unavailable_reason = "2026-12-24 已实机取证导航/F提示/菜单页（spcoffee detect_entry 命中 103/75；夹具 coffee_map/prompt/menu.png）；局内制作与结算待实机取证"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="咖啡工坊（骨架）",
            description="咖啡工坊骨架（待局内取证）",
            icon="coffee",
            group="骨架",
        )
        self.skeleton_defaults({
            "启用咖啡工坊": False,
            "Coffee Counter Point": "",
            "Coffee Claim Budget": 0,
        })

    # decide / verify / point_key_for 保持基类默认（unknown / False / None）：未取证不发输入。


class ScarletGambitTask(PageSkeletonTask):
    """红藤秘弈：进桌 → 出牌建议 → 逐关挑战；切换窗口后必须操作复核。"""

    module_id = "vine"
    title = "红藤秘弈"
    config_key = "启用红藤秘弈"
    order = 60
    evidence = EvidenceLevel.PLANNED
    page_name = "红藤秘弈"
    page_unavailable_reason = "2026-12-24 已实机取证导航/F提示/选角/选关（实为已通关 0/8 与难度 I–VIII，已导出 vine_role_next；夹具 vine_map/prompt/menu/stage_select.png）；牌桌对局待实机取证"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="红藤秘弈（骨架）",
            description="红藤秘弈骨架（待牌桌取证）",
            icon="layers",
            group="骨架",
        )
        self.skeleton_defaults({
            "启用红藤秘弈": False,
            "Vine Table Point": "",
            "Vine Claim Budget": 0,
        })


class HilbertHotelTask(PageSkeletonTask):
    """希尔伯特旅馆：靠近沙漏 + 房间战斗；商店/事件/结算仍手动。"""

    module_id = "hotel"
    title = "希尔伯特旅馆"
    config_key = "启用希尔伯特旅馆"
    order = 70
    evidence = EvidenceLevel.PLANNED
    page_name = "希尔伯特旅馆"
    page_unavailable_reason = "2026-12-24 实机待办「通关1次希尔伯特旅馆→前往」提示「功能暂未解锁」（夹具 hotel_locked_toast.png）；账号解锁后再采集"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="希尔伯特旅馆（骨架）",
            description="希尔伯特旅馆（未取证，默认禁用）",
            icon="hotel",
            group="骨架",
        )
        self.skeleton_defaults({
            "启用希尔伯特旅馆": False,
            "Hotel Hourglass Point": "",
        })
