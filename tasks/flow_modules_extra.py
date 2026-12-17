"""玩法骨架：侦探行令 / 咖啡工坊 / 红藤秘弈 / 希尔伯特旅馆（默认禁用）。

借鉴 Els00Qan/ok-sp 的 coffee.py / vine.py / hotel.py 与 Xicheng-Z 的
detective 模块的职责划分。这类玩法比「领取」复杂得多（导航、出牌、战斗），
本工程红线是「未取证不猜坐标」，因此这里只搭任务壳 + 判定接口占位：

- 每个模块有独立配置开关（默认 False）和坐标/参数项（默认空）；
- 配置不全 → 拒绝任何点击，只记日志；
- evidence = PLANNED，不会被一键日常编排器自动执行；
- 侦探行令的判定规则在 tasks/detective_rules.py，离线可测。

真要启用某个玩法，按 AGENTS.md 的校准顺序：确认 ACE 口径 → 实机截图夹具 →
覆盖判定/读屏 → 单模块手跑验证 → 最后才打开开关。
"""

from ok import TaskDisabledException

from tasks.framework.evidence import EvidenceLevel, ModuleStatus, result_of
from tasks.framework.journal import ActionJournal
from tasks.game_base import GameTaskBase


class _ExtraFlowBase(GameTaskBase):
    def _require_admin(self):
        from ok.util.process import is_admin
        if not is_admin():
            raise TaskDisabledException(
                "游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")

    def _ready_or_skip(self, label, keys):
        """所有必需配置都非空才返回 True；否则记日志并返回 NOT_IMPLEMENTED 结果。"""

        missing = [key for key in keys if not str(self.config.get(key) or "").strip()]
        if not missing:
            return None
        self.log_info(f"[{label}] 未配置 {'/'.join(missing)}（未实机取证），拒绝点击并跳过。")
        return result_of(self, ModuleStatus.NOT_IMPLEMENTED,
                         f"{'/'.join(missing)} 未配置，未发送输入。")


class DetectivePassTask(_ExtraFlowBase):
    """侦探行令：双页签互斥 + 唯一按钮 + 经验自洽。"""

    module_id = "detective"
    title = "侦探行令"
    config_key = "启用侦探行令"
    order = 40
    evidence = EvidenceLevel.PLANNED

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "侦探行令（骨架）"
        self.description = "识别当前页签/红点/经验 → 只领唯一可领项 → 核对该项红点熄灭与经验增量；未取证不点。"
        self.default_config.update({
            "启用侦探行令": False,
            "Detective Claim Point": "",
            "Main World Features": "main_world_key_h,main_world_key_alt,main_world_key_tab",
        })

    def run(self):
        self._require_admin()
        blocked = self._ready_or_skip("侦探行令", ["Detective Claim Point"])
        if blocked is not None:
            return blocked
        ActionJournal().assert_clear()
        self.log_info("[侦探行令] 坐标已配置，但页签/红点/经验采集尚未实机取证，本次不发送点击。")
        return result_of(self, ModuleStatus.NOT_IMPLEMENTED, "状态采集未实机取证，未发送点击。")


class CoffeeWorkshopTask(_ExtraFlowBase):
    """咖啡工坊：日常/峰值营业，领奖按预算且默认关闭。"""

    module_id = "coffee"
    title = "咖啡工坊"
    config_key = "启用咖啡工坊"
    order = 50
    evidence = EvidenceLevel.PLANNED

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "咖啡工坊（骨架）"
        self.description = (
            "从主世界前往柜台 → 接手制作/结算 → 连续制作；领取奖励默认关闭，按预算领取；未取证不点。"
        )
        self.default_config.update({
            "启用咖啡工坊": False,
            "Coffee Counter Point": "",
            "Coffee Claim Budget": 0,
            "Main World Features": "main_world_key_h,main_world_key_alt,main_world_key_tab",
        })

    def run(self):
        self._require_admin()
        blocked = self._ready_or_skip("咖啡工坊", ["Coffee Counter Point"])
        if blocked is not None:
            return blocked
        ActionJournal().assert_clear()
        self.log_info(
            "[咖啡工坊] 柜台坐标已配置，但营业流程/结算读屏尚未实机取证，本次不发送点击。")
        return result_of(self, ModuleStatus.NOT_IMPLEMENTED, "营业/结算流程未实机取证，未发送点击。")


class ScarletGambitTask(_ExtraFlowBase):
    """红藤秘弈：进桌 → 出牌建议 → 逐关挑战；切换窗口后必须操作复核。"""

    module_id = "vine"
    title = "红藤秘弈"
    config_key = "启用红藤秘弈"
    order = 60
    evidence = EvidenceLevel.PLANNED

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "红藤秘弈（骨架）"
        self.description = (
            "自动进桌/出牌建议/逐关挑战；切换窗口后重新核对目标再操作；未取证不点。"
        )
        self.default_config.update({
            "启用红藤秘弈": False,
            "Vine Table Point": "",
            "Vine Claim Budget": 0,
            "Main World Features": "main_world_key_h,main_world_key_alt,main_world_key_tab",
        })

    def run(self):
        self._require_admin()
        blocked = self._ready_or_skip("红藤秘弈", ["Vine Table Point"])
        if blocked is not None:
            return blocked
        ActionJournal().assert_clear()
        self.log_info("[红藤秘弈] 桌面坐标已配置，但牌面识别/出牌策略尚未实机取证，本次不发送点击。")
        return result_of(self, ModuleStatus.NOT_IMPLEMENTED, "牌面识别未实机取证，未发送点击。")


class HilbertHotelTask(_ExtraFlowBase):
    """希尔伯特旅馆：靠近沙漏 + 房间战斗；商店/事件/结算仍手动。"""

    module_id = "hotel"
    title = "希尔伯特旅馆"
    config_key = "启用希尔伯特旅馆"
    order = 70
    evidence = EvidenceLevel.PLANNED

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "希尔伯特旅馆（骨架）"
        self.description = (
            "靠近沙漏 → 房间战斗 → 自动过门（测试）；商店/事件/结算手动；未取证不点。"
        )
        self.default_config.update({
            "启用希尔伯特旅馆": False,
            "Hotel Hourglass Point": "",
            "Main World Features": "main_world_key_h,main_world_key_alt,main_world_key_tab",
        })

    def run(self):
        self._require_admin()
        blocked = self._ready_or_skip("希尔伯特旅馆", ["Hotel Hourglass Point"])
        if blocked is not None:
            return blocked
        ActionJournal().assert_clear()
        self.log_info("[希尔伯特旅馆] 沙漏坐标已配置，但路线/战斗读屏尚未实机取证，本次不发送点击。")
        return result_of(self, ModuleStatus.NOT_IMPLEMENTED, "路线/战斗读屏未实机取证，未发送点击。")
