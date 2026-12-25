"""页面骨架：地产收益 / 签到 / 漫游足迹的独立任务（默认禁用，坐标走配置）。

借鉴 Xicheng-Z/ok-sp 的 daily_flow/modules/ 结构，按本工程红线收敛：
- 不内置任何猜测坐标或 OCR 文案：点击坐标全部来自配置项，留空就拒绝点击；
- `evidence` 默认 `PLANNED` → 不会被一键日常编排器放进自动执行集合；
- 判定/回执全部复用 `tasks/estate_rules.py` / `tasks/sign_rules.py` 的纯函数；
- 2026-12-19 起统一继承 `PageSkeletonTask`（`tasks/flow_base.py`）：读屏钩子
  `read_view()` 默认返回 None + `page_unavailable_reason` 非空 → 在 attach/输入前
  就返回 `NOT_IMPLEMENTED`；接读数、点坐标、回执核验、ActionJournal 与 FrameGate
  的骨架管线已就位，实机取证后只需覆写 `read_view()` 并上调 evidence。

定位：仍注册在 `config.py:onetime_tasks`，但任务页默认隐藏（`visible=False`），
避免未取证骨架和可用日常并列占位；实机取证完成后把 `visible` 置回 True 再放出。
`tasks.framework.adapters.SkeletonModuleAdapter` 可把实例接进 `DailyOrchestrator`。

要启用某个模块，必须先实机截图补 `ok_templates` 夹具、把坐标写进
`configs/<Task>.json`（被 gitignore 忽略，本机路径不入库），单独手跑验证后再上调 evidence。
"""

from tasks import estate_rules, sign_rules
from tasks.flow_base import PageSkeletonTask
from tasks.framework.evidence import EvidenceLevel
from tasks.task_ui import apply_task_ui


class EstateIncomeTask(PageSkeletonTask):
    """城市地产：里程碑 + 普通收益领取，按余额增量/冷却核对回执。"""

    module_id = "estate"
    title = "城市地产收益"
    config_key = "启用城市地产"
    order = 10
    evidence = EvidenceLevel.PLANNED
    page_name = "城市地产"
    page_unavailable_reason = "实机流程见 EstateDailyTask（2026-12-19/21 已验证收益领取 +311/+63/+16591）；里程碑就绪态未取证，本骨架仍默认禁用"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="城市地产收益（骨架）",
            description="地产收益核对（未取证，默认禁用）",
            icon="globe",
            group="骨架",
        )
        self.skeleton_defaults({
            "启用城市地产": False,
            "Estate Milestone Point": "",   # 例：0.12,0.45（须实机取证）
            "Estate Income Point": "",      # 例：0.37,0.11（须实机取证）
            "Allow Single Column Extra": False,
        })

    # ---- 规则映射（判定/回执在 estate_rules，不在这里重写逻辑） ----

    def decide(self, view):
        reason = estate_rules.should_skip(view)
        if reason:
            # 冷却中/已领完属于正常跳过；读数不完整/状态不明属于证据不足
            return "skip" if "冷却" in reason else "unknown"
        return estate_rules.choose_action(view) or "skip"

    def point_key_for(self, action):
        return {
            "milestone": "Estate Milestone Point",
            "income": "Estate Income Point",
        }.get(action)

    def verify(self, before, after, action):
        if action == "milestone":
            return estate_rules.verified_milestone(before, after)
        if action == "income":
            return estate_rules.verified_income(
                before, after,
                allow_single_column_extra=self._cfg_bool("Allow Single Column Extra", False))
        return False

    def action_effect(self, action):
        return {
            "milestone": "余额增量等于里程碑预览且收益/速率不变、里程碑复位",
            "income": "收益清零、余额增量等于预览并进入冷却",
        }.get(action, f"城市地产 {action} 回执")


class SignInFlowTask(PageSkeletonTask):
    """活动签到（开幕签到/十四日推演 7 格）骨架：有序状态机 + 回执核对（默认禁用）。"""

    module_id = "signin"
    title = "活动签到"
    config_key = "启用活动签到"
    order = 20
    evidence = EvidenceLevel.PLANNED
    page_name = "活动签到"
    page_unavailable_reason = "2026-12-24 已实机取证（ESC→城中大事→十四日推演，点击 08 一次领完 08–11 四格；夹具 signin_before/after.png）；待接入本骨架读数后上调 evidence"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="活动签到（骨架）",
            description="活动签到骨架（待接实机读数）",
            icon="calendar",
            group="骨架",
        )
        self.skeleton_defaults({
            "启用活动签到": False,
            "Sign Claim Point": "",
        })

    def decide(self, view):
        return sign_rules.sign_decision(view)

    def point_key_for(self, action):
        return "Sign Claim Point" if action == "claim" else None

    def verify(self, before, after, action):
        return action == "claim" and sign_rules.sign_verified(before, after)

    def action_effect(self, action):
        return "恰好唯一「待领取」格变为「已领取」，其余 6 格不变"


class RoamFootprintTask(PageSkeletonTask):
    """城中漫游足迹礼盒：五档 20/40/60/80/100，只领最高亮档。"""

    module_id = "roam"
    title = "漫游足迹礼盒"
    config_key = "启用漫游足迹"
    order = 30
    evidence = EvidenceLevel.PLANNED
    page_name = "城中漫游"
    page_unavailable_reason = "2026-12-24 已实机取证并导出 roam_gift_ready/roam_gift_checked（夹具 roam_locked/ready/checked.png，领取 20 档 0→20）；待接入本骨架读数后上调 evidence"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="漫游足迹礼盒（骨架）",
            description="漫游足迹骨架（待接实机读数）",
            icon="gift",
            group="骨架",
        )
        self.skeleton_defaults({
            "启用漫游足迹": False,
            "Roam Gift Point": "",
        })

    def decide(self, view):
        return sign_rules.roam_decision(view)

    def point_key_for(self, action):
        return "Roam Gift Point" if str(action).startswith("gift:") else None

    def verify(self, before, after, action):
        return sign_rules.roam_verified(before, after, action)

    def action_effect(self, action):
        tier = str(action).split(":", 1)[-1]
        return f"该档礼盒（{tier}）从 ready 变 checked，积分与其他档不变"
