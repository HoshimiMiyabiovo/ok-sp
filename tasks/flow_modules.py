"""页面骨架：地产收益 / 签到 / 漫游足迹的独立任务（默认禁用，坐标走配置）。

借鉴 Xicheng-Z/ok-sp 的 daily_flow/modules/ 结构，但按本工程红线做了收敛：
- 不内置任何猜测坐标或 OCR 文案：点击位置全部来自配置项；
- 每项配置留空 → 拒绝点击，只记「未取证，跳过」日志；
- evidence 默认 PLANNED → 不会被一键日常编排器放进自动执行集合；
- 判定逻辑复用 tasks/estate_rules.py / sign_rules.py 的纯函数，离线可测。

定位：这些类是注册到 config.py:onetime_tasks 的独立任务，由 GUI 手跑；
framework/orchestrator.py 是给未来「一键日常」用的纯逻辑编排器，两者目前
解耦——等页面读数实机取证后，再用适配器把骨架接入编排器。

要启用某个模块，必须先实机截图补 ok_templates 夹具、把坐标写进
configs/<Task>.json（被 gitignore 忽略，本机路径不入库），再把 evidence 调高。
"""

from ok import TaskDisabledException

from tasks.framework.evidence import EvidenceLevel, ModuleStatus, result_of
from tasks.framework.journal import ActionJournal
from tasks.game_base import GameTaskBase


class _FlowBase(GameTaskBase):
    """页面骨架共用：管理员检查、配置坐标读取、未取证拒绝点击。"""

    def _require_admin(self):
        from ok.util.process import is_admin
        if not is_admin():
            raise TaskDisabledException(
                "游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")

    def _configured_point(self, key):
        """从配置读一个点击点 (x, y)（屏幕比例 0..1）；未配置返回 None。"""

        raw = str(self.config.get(key) or "").strip()
        if not raw:
            return None
        parts = [p.strip() for p in raw.replace("，", ",").split(",")]
        if len(parts) != 2:
            return None
        try:
            x, y = float(parts[0]), float(parts[1])
        except ValueError:
            return None
        if not (0 <= x <= 1 and 0 <= y <= 1):
            return None
        return (x, y)

    def _click_point(self, point, name):
        """按比例点一个点；点完由调用方用新帧核验回执。"""

        box = self.box_of_screen(point[0], point[1], width=0.004, height=0.004, name=name)
        self._ensure_foreground()
        self.click(box, after_sleep=0.5)

    def _skip_unconfigured(self, module_name, key):
        self.log_info(f"[{module_name}] 未配置 {key}（未实机取证），拒绝点击并跳过。")
        return result_of(self, ModuleStatus.NOT_IMPLEMENTED, f"{key} 未配置，未发送输入。")


class EstateIncomeTask(_FlowBase):
    """城市地产：里程碑 + 普通收益领取，按余额增量/冷却核对回执。"""

    module_id = "estate"
    title = "城市地产收益"
    config_key = "启用城市地产"
    order = 10
    evidence = EvidenceLevel.PLANNED

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "城市地产收益（骨架）"
        self.description = (
            "读取地产页两栏余额/收益/冷却 → 领取里程碑或普通收益 → 用余额增量 + 冷却核对回执；"
            "结果不明写 pending 文件且不重试。未配置坐标/文案时拒绝点击。"
        )
        self.default_config.update({
            "启用城市地产": False,
            "Main World Features": "main_world_key_h,main_world_key_alt,main_world_key_tab",
            "Estate Milestone Point": "",   # 例：0.12,0.45（须实机取证）
            "Estate Income Point": "",      # 例：0.37,0.11（须实机取证）
            "Allow Single Column Extra": False,
            "UI Timeout": 15,
        })

    def run(self):
        self._require_admin()
        if not any(self._configured_point(k) for k in (
                "Estate Milestone Point", "Estate Income Point")):
            return self._skip_unconfigured("城市地产", "Estate Milestone Point / Estate Income Point")

        self._attach_game()
        self._ensure_main_world("城市地产", "estate_not_main_world")
        ActionJournal().assert_clear()
        # 页面读数由上层 OCR 注入；骨架阶段没有取证，不能凭猜测构造 EstateView。
        self.log_info(
            "[城市地产] 已就位：pending 门控与回执判定已就绪；"
            "页面读数采集尚未实机取证，本次不发送点击。")
        self._ensure_main_world("城市地产收尾", "estate_return_failed")
        return result_of(self, ModuleStatus.NOT_IMPLEMENTED,
                         "页面读数采集未实机取证，未发送点击；判定与记账逻辑已就绪。")


class SignInFlowTask(_FlowBase):
    """开幕签到（01–07）：有序状态机 + 唯一可领 + 回执核对。"""

    module_id = "signin"
    title = "活动签到"
    config_key = "启用活动签到"
    order = 20
    evidence = EvidenceLevel.PLANNED

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "活动签到（骨架）"
        self.description = (
            "识别 7 天签到格状态 → 只领唯一「待领取」格 → 核对该格变「已领取」；"
            "非连续/多处可领一律不领。未取证时拒绝点击。"
        )
        self.default_config.update({
            "启用活动签到": False,
            "Sign Claim Point": "",
            "Main World Features": "main_world_key_h,main_world_key_alt,main_world_key_tab",
        })

    def run(self):
        self._require_admin()
        if not self._configured_point("Sign Claim Point"):
            return self._skip_unconfigured("活动签到", "Sign Claim Point")
        ActionJournal().assert_clear()
        self.log_info("[活动签到] 坐标已配置，但状态采集尚未实机取证，本次不发送点击。")
        return result_of(self, ModuleStatus.NOT_IMPLEMENTED,
                         "签到格状态采集未实机取证，未发送点击。")


class RoamFootprintTask(_FlowBase):
    """城中漫游足迹礼盒：五档 20/40/60/80/100，只领最高亮档。"""

    module_id = "roam"
    title = "漫游足迹礼盒"
    config_key = "启用漫游足迹"
    order = 30
    evidence = EvidenceLevel.PLANNED

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "漫游足迹礼盒（骨架）"
        self.description = (
            "读取积分与五档足迹礼盒状态 → 只领最高亮档 → 核对该档从 ready 变 checked、积分不变；"
            "未取证时拒绝点击。"
        )
        self.default_config.update({
            "启用漫游足迹": False,
            "Roam Gift Point": "",
            "Main World Features": "main_world_key_h,main_world_key_alt,main_world_key_tab",
        })

    def run(self):
        self._require_admin()
        if not self._configured_point("Roam Gift Point"):
            return self._skip_unconfigured("漫游足迹", "Roam Gift Point")
        ActionJournal().assert_clear()
        self.log_info("[漫游足迹] 坐标已配置，但积分/档位采集尚未实机取证，本次不发送点击。")
        return result_of(self, ModuleStatus.NOT_IMPLEMENTED,
                         "积分与档位采集未实机取证，未发送点击。")
