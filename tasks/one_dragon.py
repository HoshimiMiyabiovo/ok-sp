"""白银之城「一条龙」：启动时检测商城月度采购，再按顺序完成日常、历练、侦探行令与可选活动。

背景（2026-12-18）：ok-sp 此前只有分散的 `TodoDailyTask` / `MailDailyTask` / `StaminaTask`
与 trigger 型的 `AutoCombatTask`；而 ok-script 的 onetime 任务在 `run()` 阻塞期间不会调度
trigger 任务，所以本任务把日常流程与副本内 `BaseCombatTask.run_combat_round()` 整合到同一个 `run()` 里：

默认开启的主链路（均已中文化为中文开关，兼容旧英文键）：
0. 商城月度采购（`商城月度采购` / 旧 `Run Mall Monthly`，默认开）：主世界确认后先读
   `configs/mall-monthly-state.json` 的 `purchased_month`；当月已购跳过不打开商城，
   未购则走 ESC 商城 → 思绪兑换 → 思维砂砾 → 只买满审视弹/解谜弹并写入月份；
1. 待办事项（`待办事项` / 旧 `Run Todo Daily`，默认开）：ESC → 待办事项 → 城中漫游 → 领取；
2. 邮箱领取（`邮箱领取` / 旧 `Claim Mail`，默认开）：ESC → 邮件图标 →「领取全部」；
3. 城市地产收益（`城市地产收益` / 旧 `Run Estate`，默认开）：ESC →「地产」→ 领取并核验余额与冷却；
4. 历练清体力（`历练清体力` / 旧 `Run Stamina`，默认开）：读取 `StaminaTask`（历练配置）与
   `AutoCombatTask`（自动战斗配置），默认旧配置（非周本、单倍、1 场、无预算/预留/队列/清空/续战）
   走旧循环，启用增强参数时走 `TrainingFlowMixin.run_training_session()`；每轮通关回主世界后由
   `TrainingClaimFlowMixin` 回沙漏按 F「领取奖励」并核验「历练成功」+「消耗：N」；
5. 侦探行令（`侦探行令` / 旧 `Run Detective Pass`，默认开，排在所有日常之后）：ESC → 侦探行令 →
   「纪事」一键收取（含周经验上限守卫）→「行录」一键收取；
6. 收尾再次确认主世界。

任务页与主从配置口径（`tasks/ui_config.py`）：
- `OneDragonTask` 配置页仅暴露 6 项默认开启的中文布尔开关 + 2 项默认空的多选列表
  （`实验性日常项目`：`漫游足迹礼盒`/`活动签到`/`一键派遣`/`阶段计划`/`每日发报`/`同谋赠礼`/
  `自动悬赏`/`补活跃`；`实验性活动项目`：`咖啡工坊`/`红藤秘弈`/`希尔伯特旅馆`），
  历练/自动战斗/活动细项由各自任务配置承载。
- 任务页手动区当前可见 4 项：`一条龙`、`历练清体力`（`StaminaTask`，供配置副本与倍率）、
  `启动游戏`、`皇家骑术竞技赛`；其余子流程壳（`TodoDailyTask`/`MailDailyTask`/
  `EstateDailyTask`/`DetectivePassDailyTask`/`MallMonthlyTask` 及 2026-12-21 新增子流程壳）默认隐藏。

边界（与既有取证口径一致，不猜按钮）：
- 进入副本、通关领奖、待办/邮箱/城市地产/侦探行令/商城采购的领取或消耗动作均走 `ActionJournal`；
- 通关领奖默认点「退出历练」回主世界（仅当 `StaminaTask` 显式打开「结算直接再来一次」时才走续战分支）；
- 副本内只读 OCR「击败所有敌人：N/10」与倒计时写日志；回主世界后只看到「开启历练」= 未通关，如实失败；
- 2026-12-20 使用者确认「复苏」不消耗道具并授权直接点击：识别「战斗失败」标题 + 下方「复苏」按钮后
  点击并等回主世界，不写 ActionJournal、本轮不领奖，继续后续轮次/步骤（文案默认「战斗失败」/「复苏」，
  旧英文键 `Failure Page Text` / `Revive Button Text` 仍兼容单测注入）；
- 副本内自动战斗沿用 `BaseCombatTask` 口径（E/Q 按 `Assumed Actions` 盲发、F 处决提示读屏门控、红黄闪光与提示音）；
- 每步经 `_step_resilient` 执行（普通异常默认 5 秒重试、连续 5 次失败暂停+通知；重试参数支持旧英文键注入）。
- 2026-12-21 扩展步骤均默认不勾选（2026-12-24 已对活动签到/漫游足迹/咖啡工坊/红藤秘弈/希尔伯特旅馆
  做了入口/首阶段实机取证；2026-12-27 活动签到/漫游足迹礼盒已实机验收 LIVE_VERIFIED，
  其余扩展项完整局内与闭环仍待验收，详见 `docs/validation.md`）。
"""

import time

from ok import TaskDisabledException
from ok.util.process import is_admin

from tasks.diagnostics import scrub_sensitive_text
from tasks.framework.evidence import ModuleStatus
from tasks.active_boost import ActiveBoostDailyTask, ActiveBoostFlowMixin
from tasks.bounty import AutoBountyTask, BountyFlowMixin
from tasks.coffee_flow import CoffeeFlowMixin, CoffeeWorkshopFlowTask
from tasks.combat.auto_combat import AutoCombatTask
from tasks.combat.base_task import BaseCombatTask
from tasks.daily import TodoDailyFlowMixin
from tasks.detective_pass import DetectivePassFlowMixin
from tasks.dispatch import DispatchDailyTask, DispatchFlowMixin
from tasks.estate import EstateFlowMixin
from tasks.hotel import HilbertHotelFlowTask, HotelFlowMixin
from tasks.mail import MailClaimMixin
from tasks.mall import MallFlowMixin
from tasks.partner_gift import PartnerGiftFlowMixin, PartnerGiftTask
from tasks.resilience import ResilienceMixin
from tasks.roam import ROAM_CALIBRATED_DEFAULTS, RoamGiftFlowMixin, RoamGiftTask
from tasks.signin import SIGNIN_CALIBRATED_DEFAULTS, SignInFlowMixin, SignInTask
from tasks.stage_plan import StagePlanFlowMixin
from tasks.stamina import StaminaFlowMixin, StaminaTask
from tasks.task_ui import apply_task_ui
from tasks.telegraph import DailyTelegraphTask, TelegraphFlowMixin
from tasks.training_claim import TrainingClaimFlowMixin
from tasks.training_flow import TrainingFlowMixin
from tasks.ui_config import (
    bounty_config_to_runtime,
    cfg_bool,
    coffee_config_to_runtime,
    combat_config_to_runtime,
    hotel_config_to_runtime,
    lookup_registered_task,
    merged_task_config,
    partner_gift_config_to_runtime,
    stamina_config_to_runtime,
    telegraph_config_to_runtime,
    vine_config_to_runtime,
)
from tasks.vine_flow import ScarletGambitFlowTask, VineFlowMixin

# 实机 2026-12-18：副本全员力竭后弹出的失败结算页标题（底部按钮「复苏」，ESC 无效）；
# 2026-12-20 使用者确认「复苏」不消耗道具并授权直接点击，一次性取证点后 ≤3s 回主世界。
FAILURE_PAGE_TEXT = "战斗失败"
REVIVE_BUTTON_TEXT = "复苏"
# 失败标题已识别但按钮 OCR 偶发漏帧时的重试窗口；仍找不到则如实失败、不盲点。
REVIVE_BUTTON_WAIT_SEC = 3.0
DEFAULT_REVIVE_RETURN_TIMEOUT = 10
# 副本结束轮询间隔（不在战斗时检查主世界/失败页/超时的频率）
DUNGEON_POLL_SEC = 0.5

EXPERIMENTAL_DAILY_OPTIONS = [
    "漫游足迹礼盒",
    "活动签到",
    "阶段计划",
    "每日发报",
    "同谋赠礼",
    "自动悬赏",
    "补活跃",
]
EXPERIMENTAL_ACTIVITY_OPTIONS = [
    "咖啡工坊",
    "红藤秘弈",
    "希尔伯特旅馆",
]

ONEDRAGON_DEFAULT_CONFIG = {
    "商城月度采购": True,
    "待办事项": True,
    "邮箱领取": True,
    "城市地产收益": True,
    "城市地产派遣": True,
    "历练清体力": True,
    "侦探行令": True,
    "实验性日常项目": [],
    "实验性活动项目": [],
}

ONEDRAGON_CONFIG_DESCRIPTION = {
    "商城月度采购": "每月 1 号刷新后，自动买满思维砂砾里的审视弹和解谜弹；本月已买会自动跳过",
    "待办事项": "领取待办事项「城中漫游」的日常奖励",
    "邮箱领取": "进入邮箱一键领取全部邮件奖励",
    "城市地产收益": "收取城市地产累计收益（冷却中或里程碑就绪时跳过）",
    "城市地产派遣": "进入城市地产协助总览，自动挑选两名角色开始 12 小时协助（达上限或协助中时跳过）",
    "历练清体力": "按「历练清体力」任务里的副本、倍率与场次打本领奖，战斗参数读取「自动战斗」",
    "侦探行令": "一键收取侦探行令「纪事」与「行录」奖励（排在日常之后）",
    "实验性日常项目": "扩展日常步骤，默认不勾选；活动签到/漫游足迹礼盒已实机验收，其余待实机校准",
    "实验性活动项目": "尚未实机校准的活动步骤，默认不勾选；勾选后按对应任务配置执行",
}

ONEDRAGON_CONFIG_TYPE = {
    "实验性日常项目": {
        "type": "multi_selection",
        "options": list(EXPERIMENTAL_DAILY_OPTIONS),
    },
    "实验性活动项目": {
        "type": "multi_selection",
        "options": list(EXPERIMENTAL_ACTIVITY_OPTIONS),
    },
}


class OneDragonTask(ResilienceMixin, MallFlowMixin, DispatchFlowMixin, EstateFlowMixin,
                    ActiveBoostFlowMixin, TodoDailyFlowMixin, RoamGiftFlowMixin, SignInFlowMixin,
                    StagePlanFlowMixin, TelegraphFlowMixin, PartnerGiftFlowMixin, BountyFlowMixin,
                    StaminaFlowMixin, MailClaimMixin, TrainingClaimFlowMixin,
                    TrainingFlowMixin, DetectivePassFlowMixin, CoffeeFlowMixin, VineFlowMixin,
                    HotelFlowMixin, BaseCombatTask):
    """一条龙：商城月度检测 → 日常（待办/邮箱/城市地产等）→ 历练清体力（进本+自动战斗+领奖）→ 侦探行令 → 可选实验性活动 → 收尾确认。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="一条龙",
            description="月购→日常→历练→行令",
            icon="bolt",
            group="日常",
        )
        # 一条龙只保留步骤勾选；历练、战斗及活动细项在各自任务卡片中配置，运行时自动读取。
        self.default_config.update({
            key: list(value) if isinstance(value, list) else value
            for key, value in ONEDRAGON_DEFAULT_CONFIG.items()
        })
        self.config_description.update(ONEDRAGON_CONFIG_DESCRIPTION)
        if not hasattr(self, "config_type") or self.config_type is None:
            self.config_type = {}
        self.config_type.update({
            key: dict(spec) for key, spec in ONEDRAGON_CONFIG_TYPE.items()
        })
        # 补活跃的峰值咖啡回调：ActiveBoostFlowMixin 满足阈值时以 (task, plan) 调用。
        self.set_coffee_runner(self._run_peak_coffee_for_boost)
        self._todo_claimed = 0
        self._training_claims = []
        self._training_revives = []

    # ---------------- 主从配置读取与步骤开关 ----------------

    def _step_enabled(self, chinese_key: str, legacy_key: str, default: bool = True) -> bool:
        return cfg_bool(self.config, chinese_key, legacy_key, default)

    def _estate_dispatch_enabled(self) -> bool:
        if "城市地产派遣" in (self.config or {}):
            return cfg_bool(self.config, "城市地产派遣", None, True)
        if "Run Estate Dispatch" in (self.config or {}):
            return cfg_bool(self.config, "Run Estate Dispatch", None, True)
        selected = (self.config or {}).get("实验性日常项目")
        if isinstance(selected, (list, tuple, set)) and "一键派遣" in selected:
            return True
        return True

    def _experimental_enabled(self, group_key: str, label: str, legacy_key: str) -> bool:
        selected = (self.config or {}).get(group_key)
        if isinstance(selected, (list, tuple, set)):
            if label in selected:
                return True
        return cfg_bool(self.config, legacy_key, None, False)

    def _subtask_runtime_overlay(self, task_class, converter) -> dict:
        sub = lookup_registered_task(self, task_class)
        if sub is None:
            return {}
        return converter(getattr(sub, "config", None) or {})

    def _subtask_raw_overlay(self, task_class) -> dict:
        sub = lookup_registered_task(self, task_class)
        if sub is None:
            return {}
        cfg = getattr(sub, "config", None) or {}
        if not isinstance(cfg, dict):
            return {}
        return {
            key: value for key, value in cfg.items()
            if value is not None and (not isinstance(value, str) or value.strip() != "")
        }

    def _stamina_combat_overlays(self):
        return (
            self._subtask_runtime_overlay(StaminaTask, stamina_config_to_runtime),
            self._subtask_runtime_overlay(AutoCombatTask, combat_config_to_runtime),
        )

    def _coffee_overlay(self):
        return self._subtask_runtime_overlay(CoffeeWorkshopFlowTask, coffee_config_to_runtime)

    def _vine_overlay(self):
        return self._subtask_runtime_overlay(ScarletGambitFlowTask, vine_config_to_runtime)

    def _hotel_overlays(self):
        return (
            self._subtask_runtime_overlay(HilbertHotelFlowTask, hotel_config_to_runtime),
            self._subtask_runtime_overlay(AutoCombatTask, combat_config_to_runtime),
        )

    def _telegraph_overlay(self):
        return self._subtask_runtime_overlay(DailyTelegraphTask, telegraph_config_to_runtime)

    def _partner_gift_overlay(self):
        return self._subtask_runtime_overlay(PartnerGiftTask, partner_gift_config_to_runtime)

    def _bounty_overlays(self):
        return (
            self._subtask_runtime_overlay(AutoBountyTask, bounty_config_to_runtime),
            self._subtask_runtime_overlay(AutoCombatTask, combat_config_to_runtime),
        )

    # ---------------- 主流程 ----------------

    def _run_peak_coffee_for_boost(self, task=None, plan=None):
        """补活跃回调：用现有咖啡流程打一局峰值营业（5 份 = 10 点空闲行程）并领奖。

        仅由 ActiveBoostFlowMixin 在「活跃<100、今日精力消耗<150、空闲行程 10 点任务未完成」
        时触发；模式/局数/领奖预算临时覆盖，结束后恢复原配置。流程失败会向上抛出让
        补活跃按失败取证处理。
        """
        plan = plan or {}
        leisure_points = int(plan.get("leisure_points") or 10)
        overrides = {
            "Coffee Mode": "peak",
            "Max Coffee Rounds": 1,
            "Claim Coffee Reward": True,
            "Coffee Claim Cost": 0,  # 0 = 按峰值营业默认 10 点
            "Coffee Claim Budget": max(0, leisure_points),
            "Coffee Overflow Threshold": 0,
            "Coffee Leave At Settlement": False,
        }
        saved = {key: self.config.get(key, None) for key in overrides}
        saved_present = {key: key in self.config for key in overrides}
        try:
            self.config.update(overrides)
            self.log_info("补活跃：临时切到峰值营业 1 局、领奖预算 %d 点并调用咖啡流程" % leisure_points)
            return self._run_coffee_workshop()
        finally:
            for key, value in saved.items():
                if saved_present.get(key):
                    self.config[key] = value
                else:
                    self.config.pop(key, None)

    def _run_vine_gambit_step(self):
        """组合调用红藤秘弈子流程（不通过继承直接暴露 run/_step_key 等重名方法）。"""
        VineFlowMixin.run(self)
        self._return_to_main_world()

    def _step_resilient(self, label, action):
        """按弹性重试策略执行步骤（默认 5s 重试、连续 5 次失败暂停，兼容 Retry Delay Seconds / Max Consecutive Failures 注入）：

        普通运行时异常等待后重试；连续失败达到上限时暂停 + 托盘通知，并抛
        TaskDisabledException 终止本次一条龙（有意中止/停止/待核验账本错误不重试）。
        """
        outcome = self.run_resilient(action, label, sleep=self._safe_sleep)
        return outcome.value

    def _record_daily_item(self, key, status, message="", current=None, total=None):
        """往 task.info['DailyItems'] 写一条步骤明细（upsert-by-key，异常不外溢）。"""
        try:
            info = getattr(self, "info", None)
            if not isinstance(info, dict):
                info = {}
                self.info = info
            items = info.get("DailyItems")
            if not isinstance(items, list):
                items = []
                info["DailyItems"] = items
            item = {
                "key": str(key),
                "name": str(key),
                "status": str(status),
                "message": str(message or ""),
                "current": current,
                "total": total,
            }
            for index, existing in enumerate(items):
                if isinstance(existing, dict) and str(existing.get("key")) == item["key"]:
                    items[index] = item
                    return
            items.append(item)
        except Exception:
            pass

    def _step_recorded(self, daily_key, label, action):
        """执行弹性步骤；失败抛错前落一条 failed 明细，保留此前已完成步骤的证据。"""
        try:
            return self._step_resilient(label, action)
        except BaseException as exc:
            err = scrub_sensitive_text(str(exc) or type(exc).__name__)[:240]
            self._record_daily_item(daily_key, "failed", err)
            raise

    @staticmethod
    def _module_result_daily_status(result, default_note=""):
        """把 ModuleResult / str 结果归约成 (status, message)。"""
        status_val = getattr(result, "status", None)
        note = str(getattr(result, "note", "") or result or default_note).strip()
        if status_val == ModuleStatus.FAILED:
            return "failed", note or "执行失败"
        if status_val == ModuleStatus.COMPLETED:
            return "success", note or "已完成"
        if status_val == ModuleStatus.SKIPPED:
            if any(k in note for k in ("无可领", "已领", "无需", "已满")):
                return "already", note
            return "skipped", note or "已跳过"
        if status_val == ModuleStatus.COOLDOWN:
            return "already", note or "冷却中，跳过"
        if status_val in (ModuleStatus.NOT_IMPLEMENTED, ModuleStatus.NOT_AUTHORIZED,
                          ModuleStatus.UNCONFIRMED, ModuleStatus.UNCERTAIN):
            return "skipped", note or str(status_val.value)
        if any(k in note for k in ("未启用", "未识别", "未进入", "读数未知")):
            return "skipped", note
        if any(k in note for k in ("无可领", "无需", "暂无", "冷却中", "已满", "已采购", "跳过")):
            return "already", note
        return "success", note or "已完成"

    def run(self):
        if not is_admin():
            raise TaskDisabledException(
                "白银之城的游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        self.info = dict(getattr(self, "info", None) or {})
        self.info["DailyItems"] = []
        self._assert_claim_journal_clear()
        self._attach_game()
        try:
            self._ensure_main_world("一条龙", "onedragon_not_main_world")
        except BaseException as exc:
            self._record_daily_item("进入主世界", "failed", scrub_sensitive_text(str(exc))[:240])
            raise
        self.log_info("一条龙：已确认在主世界，开始执行")
        self._seed_team_memory()
        self._training_claims = []
        self._training_revives = []

        summary = []
        if self._step_enabled("商城月度采购", "Run Mall Monthly", True):
            self.log_info("一条龙：先检测商城月度采购（本月未购才执行，已购则跳过）")
            mall_res = str(self._step_recorded("商城月度采购", "商城月度采购", self._run_mall_monthly_once) or "")
            summary.append(mall_res)
            mall_status = "already" if ("已采购" in mall_res or "跳过" in mall_res) else "success"
            mall_msg = mall_res.removeprefix("商城月度采购").lstrip(" ：:") or mall_res
            self._record_daily_item("商城月度采购", mall_status, mall_msg)
        if self._step_enabled("待办事项", "Run Todo Daily", True):
            self._step_recorded("待办事项", "待办事项领取", self._run_todo_step)
            summary.append(f"待办领取 {self._todo_claimed} 项")
            if self._todo_claimed > 0:
                self._record_daily_item("待办事项", "success", f"领取 {self._todo_claimed} 项")
            else:
                self._record_daily_item("待办事项", "already", "领取 0 项（当前无可领取）")
        if self._experimental_enabled("实验性日常项目", "漫游足迹礼盒", "Run Roam Gifts"):
            self.log_info("一条龙：开始城中漫游足迹礼盒（最高亮档，20/40/60/80/100）")
            # 校准常量放在子任务 json 之后（理由同下方活动签到）。
            with merged_task_config(
                self, self._subtask_raw_overlay(RoamGiftTask), ROAM_CALIBRATED_DEFAULTS
            ):
                roam_result = self._step_recorded(
                    "漫游足迹礼盒", "漫游足迹礼盒",
                    lambda: self.run_roam_flow(respect_enable_flag=False))
            roam_note = getattr(roam_result, "note", roam_result)
            summary.append(f"漫游足迹礼盒 {roam_note}")
            st, msg = self._module_result_daily_status(roam_result, "已执行")
            self._record_daily_item("漫游足迹礼盒", st, msg)
        if self._step_enabled("邮箱领取", "Claim Mail", True):
            self.log_info("一条龙：开始邮箱领取（ESC → 邮件图标 →「领取全部」）")
            self._mail_claim_outcome = ""
            self._step_recorded("邮箱领取", "邮箱领取", self._claim_mail_rewards)
            summary.append("邮箱领取完成")
            if getattr(self, "_mail_claim_outcome", "") == "gray":
                self._record_daily_item("邮箱领取", "already", "按钮灰置（已领完）")
            else:
                self._record_daily_item("邮箱领取", "success", "邮箱领取完成")
        if self._experimental_enabled("实验性日常项目", "活动签到", "Run Sign In"):
            self.log_info("一条龙：开始活动签到（7 格待领取）")
            # 校准常量放在子任务 json 之后：这些壳在任务页是隐藏的，使用者改不了它的 json，
            # 而本机旧 json 按未校准的旧默认值生成，盖在校准值前面会让流程判不出页面
            # （2026-12-27 签到实机坑：标题文案缺「十四日推演」）。
            with merged_task_config(
                self, self._subtask_raw_overlay(SignInTask), SIGNIN_CALIBRATED_DEFAULTS
            ):
                sign_result = self._step_recorded(
                    "活动签到", "活动签到",
                    lambda: self.run_signin_flow(respect_enable_flag=False))
            sign_note = getattr(sign_result, "note", sign_result)
            summary.append(f"活动签到 {sign_note}")
            st, msg = self._module_result_daily_status(sign_result, "已执行")
            self._record_daily_item("活动签到", st, msg)
        if self._step_enabled("城市地产收益", "Run Estate", True):
            self.log_info("一条龙：开始城市地产收益（ESC → 地产 → 可领则点标签）")
            estate_result = str(self._step_recorded("城市地产收益", "城市地产收益", self._claim_city_estate) or "")
            summary.append(f"城市地产{estate_result}")
            if estate_result.startswith(("冷却中", "无可领取")):
                estate_status = "already"
            elif estate_result.startswith("里程碑就绪"):
                estate_status = "skipped"
            else:
                estate_status = "success"
            self._record_daily_item("城市地产收益", estate_status, estate_result or "普通收益已领取并核验")
        if self._estate_dispatch_enabled():
            self.log_info("一条龙：开始城市地产派遣（城市地产 → 协助总览 → 选两人 12 小时协助）")
            with merged_task_config(
                self,
                self._subtask_raw_overlay(DispatchDailyTask),
                {"Run Estate Dispatch": True, "Dispatch Claim Income": False},
            ):
                dispatch_result = self._step_recorded("城市地产派遣", "城市地产派遣", self._claim_estate_dispatch)
            summary.append(f"城市地产派遣 {dispatch_result}")
            st, msg = self._module_result_daily_status(dispatch_result, "已执行")
            self._record_daily_item("城市地产派遣", st, msg)
        if self._experimental_enabled("实验性日常项目", "阶段计划", "Run Stage Plan"):
            self.log_info("一条龙：开始阶段计划奖励（只领最左可领）")
            stage_result = self._step_recorded("阶段计划", "阶段计划", self._claim_stage_plan)
            summary.append(f"阶段计划 {stage_result}")
            st, msg = self._module_result_daily_status(stage_result, "已执行")
            self._record_daily_item("阶段计划", st, msg)
        if self._experimental_enabled("实验性日常项目", "每日发报", "Run Daily Telegraph"):
            self.log_info("一条龙：开始每日发报（L形拖拽 4 栏讯息并交付领奖）")
            with merged_task_config(self, self._telegraph_overlay(), {"Run Daily Telegraph": True}):
                telegraph_result = self._step_recorded("每日发报", "每日发报", self._run_daily_telegraph)
            summary.append(f"每日发报 {telegraph_result}")
            st, msg = self._module_result_daily_status(telegraph_result, "已执行")
            self._record_daily_item("每日发报", st, msg)
        if self._experimental_enabled("实验性日常项目", "同谋赠礼", "Run Partner Gift"):
            self.log_info("一条龙：开始同谋赠礼（识别红心喜爱与品质条，严禁付费购买）")
            with merged_task_config(self, self._partner_gift_overlay(), {"Run Partner Gift": True}):
                gift_result = str(self._step_recorded("同谋赠礼", "同谋赠礼", self._run_partner_gift) or "")
            summary.append(f"同谋赠礼 {gift_result}")
            if any(k in gift_result for k in ("未识别到角色", "未进入赠礼页")):
                gift_status = "skipped"
            elif gift_result.startswith("共送出 0 份") or "跳过" in gift_result or "已满" in gift_result:
                gift_status = "already"
            else:
                gift_status = "success"
            self._record_daily_item("同谋赠礼", gift_status, gift_result or "已执行")
        if self._step_enabled("历练清体力", "Run Stamina", True):
            with merged_task_config(self, *self._stamina_combat_overlays()):
                if self._is_legacy_training_config():
                    # 旧配置兼容：分类/副本/难度/预算/倍率/预留/队列/续战都未启用时，
                    # 沿用已验证的「Max Dungeon Runs」多轮链路。
                    runs = max(1, self._cfg_int("Max Dungeon Runs", 1))
                    for index in range(1, runs + 1):
                        self.log_info(f"一条龙：开始第 {index}/{runs} 轮历练副本")
                        result = self._step_recorded(
                            "历练清体力", f"历练副本第 {index} 轮",
                            lambda i=index: self._run_dungeon_round(i))
                        if isinstance(result, dict):
                            if result.get("revived"):
                                self._training_revives.append(index)
                            else:
                                self._training_claims.append(result)
                    t_msg = self._training_summary(runs)
                    summary.append(t_msg)
                    if self._training_revives and not self._training_claims:
                        self._record_daily_item("历练清体力", "failed", t_msg)
                    elif self._training_revives:
                        self._record_daily_item("历练清体力", "pending", t_msg)
                    else:
                        self._record_daily_item("历练清体力", "success", t_msg)
                else:
                    self.log_info("一条龙：开始增强历练会话（自选副本/难度/清空体力/预算/队列/周本）")
                    session = self._step_recorded("历练清体力", "历练会话", self.run_training_session)
                    if isinstance(session, dict):
                        self._training_claims.extend(session.get("claims") or [])
                        self._training_revives.extend(session.get("revives") or [])
                        rounds = int(session.get("rounds") or 0)
                        if session.get("skipped"):
                            t_msg = f"历练跳过（{session.get('reason') or '无场次'}）"
                            summary.append(t_msg)
                        elif session.get("weekly_trial"):
                            t_msg = "历练周本无奖励试炼完成（未领奖）"
                            summary.append(t_msg)
                        else:
                            t_msg = self._training_summary(max(1, rounds))
                            summary.append(t_msg)
                        if session.get("stamina_incomplete"):
                            rem = session.get("remaining_stamina")
                            warn = getattr(self, "log_warning", None) or self.log_info
                            note = (
                                f"历练未清完，仍剩精力 {rem}"
                                f"（{session.get('reason') or '提前停止'}）"
                            )
                            warn(f"一条龙：{note}")
                            summary.append(f"⚠️ {note}")
                            self._record_daily_item(
                                "历练清体力", "pending",
                                f"未清完，仍剩精力 {rem}（{session.get('reason') or '提前停止'}）",
                                current=rem if isinstance(rem, int) else None,
                            )
                        elif session.get("revives") and not session.get("claims"):
                            self._record_daily_item("历练清体力", "failed", t_msg)
                        elif session.get("skipped"):
                            self._record_daily_item(
                                "历练清体力", "already",
                                f"已跳过（{session.get('reason') or '无场次'}）",
                            )
                        else:
                            targets = session.get("targets") or []
                            if targets:
                                t_msg = f"{t_msg}（{'、'.join(dict.fromkeys(str(x) for x in targets))}）"
                            self._record_daily_item("历练清体力", "success", t_msg)
                    else:
                        summary.append("历练会话已执行")
                        self._record_daily_item("历练清体力", "success", "历练会话已执行")
        if self._experimental_enabled("实验性日常项目", "自动悬赏", "Run Auto Bounty"):
            self.log_info("一条龙：开始自动悬赏（默认仅巡街清剿，证物界面安全中止）")
            with merged_task_config(self, *self._bounty_overlays(), {"Run Auto Bounty": True}):
                bounty_result = self._step_recorded("自动悬赏", "自动悬赏", self._run_auto_bounty)
            summary.append(f"自动悬赏 {bounty_result}")
            st, msg = self._module_result_daily_status(bounty_result, "已执行")
            self._record_daily_item("自动悬赏", st, msg)
        if self._experimental_enabled("实验性日常项目", "补活跃", "Run Active Boost"):
            self.log_info("一条龙：开始补活跃（活跃<100 且精力消耗<150 时，峰值咖啡/绿色消耗品）")
            # 同理：补活跃子任务默认 Run Active Boost=False，旧实现只合咖啡配置，勾选后必假死。
            with merged_task_config(self, self._subtask_raw_overlay(ActiveBoostDailyTask),
                                    {"Run Active Boost": True}, self._coffee_overlay()):
                boost_result = self._step_recorded("补活跃", "补活跃", self._run_active_boost)
            summary.append(f"补活跃 {boost_result}")
            st, msg = self._module_result_daily_status(boost_result, "已执行")
            self._record_daily_item("补活跃", st, msg)
        if self._step_enabled("侦探行令", "Run Detective Pass", True):
            # 放在最后：当日记事的任务项（登录/消耗精力/盘币/施放技能）要靠前面的日常做完
            self.log_info(
                "一条龙：最后一步，侦探行令收取（ESC → 侦探行令 →「纪事」一键收取 → "
                "「行录」一键收取）")
            chron, track = self._step_recorded("侦探行令", "侦探行令", self._claim_detective_pass)
            pass_msg = f"纪事{'已收' if chron else '无可收'}/行录{'已收' if track else '无可收'}"
            summary.append(f"侦探行令 {pass_msg}")
            if chron or track:
                self._record_daily_item("侦探行令", "success", pass_msg)
            elif getattr(self, "_pass_weekly_cap_hit", False):
                self._record_daily_item("侦探行令", "already", "已达本周经验上限，跳过")
            else:
                self._record_daily_item("侦探行令", "already", pass_msg)
        if self._experimental_enabled("实验性活动项目", "咖啡工坊", "Run Coffee Workshop"):
            self.log_info("一条龙：开始咖啡工坊自动营业（默认不领奖）")
            with merged_task_config(self, self._coffee_overlay()):
                coffee_result = self._step_recorded("咖啡工坊", "咖啡工坊", self._run_coffee_workshop)
            if isinstance(coffee_result, dict):
                c_msg = str(coffee_result.get("summary") or "已执行")
                summary.append(f"咖啡工坊 {c_msg}")
                self._record_daily_item("咖啡工坊", "success", c_msg)
            else:
                summary.append("咖啡工坊已执行")
                self._record_daily_item("咖啡工坊", "success", "已执行")
        if self._experimental_enabled("实验性活动项目", "红藤秘弈", "Run Vine Gambit"):
            self.log_info("一条龙：开始红藤秘弈自动闯关（默认不领奖）")
            with merged_task_config(self, self._vine_overlay(), {"Run Vine Gambit": True}):
                self._step_recorded("红藤秘弈", "红藤秘弈", self._run_vine_gambit_step)
            summary.append("红藤秘弈已执行")
            self._record_daily_item("红藤秘弈", "success", "已执行")
        if self._experimental_enabled("实验性活动项目", "希尔伯特旅馆", "启用希尔伯特旅馆"):
            self.log_info("一条龙：开始希尔伯特旅馆（默认不领住宿激励）")
            with merged_task_config(self, *self._hotel_overlays()):
                hotel_result = self._step_recorded("希尔伯特旅馆", "希尔伯特旅馆", self._run_hilbert_hotel)
            summary.append(f"希尔伯特旅馆 {hotel_result}")
            st, msg = self._module_result_daily_status(hotel_result, "已执行")
            self._record_daily_item("希尔伯特旅馆", st, msg)

        try:
            self._ensure_main_world("一条龙收尾", "onedragon_return_main_world_failed")
        except BaseException as exc:
            self._record_daily_item("收尾回主世界", "failed", scrub_sensitive_text(str(exc))[:240])
            raise
        detail = "；".join(summary) if summary else "未启用任何步骤"
        self.log_info(f"一条龙完成：{detail}")

    def _seed_team_memory(self):
        """进本前从主世界画面记一次队伍头像，供战斗中头像变暗/状态变化时兜底识别。"""
        try:
            remembered = self.seed_team_memory()
        except Exception as exc:  # 记忆失败不影响主流程，战斗中仍可正常首次识别
            self.log_info(f"一条龙：预读队伍头像失败（忽略）: {exc}")
            return
        if remembered:
            self.log_info(f"一条龙：已从主世界记住 {remembered} 个队伍头像")

    def _run_todo_step(self):
        self.log_info("一条龙：开始待办事项领取（ESC → 待办事项 → 城中漫游）")
        self._open_todo_page()
        self._select_city_tab()
        self._todo_claimed = self._claim_visible_rewards()
        self.log_info(f"一条龙：待办事项领取完成，本次领取 {self._todo_claimed} 项")
        self._return_to_main_world()

    # ---------------- 副本：进入 → 自动战斗 → 等回主世界 ----------------

    def _run_dungeon_round(self, run_index):
        self._reset_dungeon_progress()
        self._open_training_tab()
        self._select_training_category()
        self._open_dungeon_entry()
        self._approach_open_prompt()
        self._press_open_prompt()
        self._enter_dungeon()
        self.log_info(f"一条龙：第 {run_index} 轮已进入副本，开始驱动副本流程")
        outcome = self._wait_dungeon_finished(run_index)
        if outcome == "revived":
            self.log_info(
                f"一条龙：第 {run_index} 轮战斗失败，已点击「复苏」回到主世界；本轮跳过领奖")
            return {"run": run_index, "revived": True}
        self.log_info(f"一条龙：第 {run_index} 轮回到主世界，开始回沙漏处领取奖励")
        claim = self._claim_training_reward(run_index)
        self.log_info(
            f"一条龙：第 {run_index} 轮领奖完成：x{claim.get('multiplier')} 消耗 "
            f"{claim.get('cost')} 精力（领奖前精力 {claim.get('stamina_before')}/"
            f"{claim.get('stamina_max')}）")
        return claim

    def _training_summary(self, runs):
        claims = [item for item in (getattr(self, "_training_claims", None) or [])
                  if isinstance(item, dict)]
        revives = list(getattr(self, "_training_revives", None) or [])
        if not claims and not revives:
            return f"历练副本 {runs} 轮"
        parts = []
        if claims:
            total = sum(int(item.get("cost") or 0) for item in claims)
            parts.append(f"领奖 {len(claims)} 次，共消耗精力 {total}")
        else:
            parts.append("领奖 0 次")
        if revives:
            parts.append(f"战斗失败复苏 {len(revives)} 次未领奖")
        return f"历练副本 {runs} 轮（{'，'.join(parts)}）"

    def _wait_dungeon_finished(self, run_index):
        timeout = max(1, self._cfg_int("Dungeon Timeout", 600))
        deadline = time.time() + timeout
        fight = self._cfg_bool("Fight In Dungeon", True)
        while True:
            self._foreground_frame()
            if self._detect_failure_page():
                if self._handle_defeat_page(run_index):
                    return "revived"
            if self._is_main_world():
                update = getattr(self, "_update_dungeon_progress", None)
                if callable(update):
                    update()
                self.log_info(
                    f"一条龙：第 {run_index} 轮副本结束，已回到主世界"
                    f"（最后读到的副本进度：{self._dungeon_progress_text()}）")
                return "cleared"
            if time.time() >= deadline:
                self._fail_with_evidence(
                    f"第 {run_index} 轮副本超过 {timeout}s 仍未回到主世界且未识别到"
                    f"「{self._failure_text()}」页（最后读到的副本进度：{self._dungeon_progress_text()}）",
                    "onedragon_dungeon_timeout")
            self._update_dungeon_progress()
            if fight and self.in_combat():
                self.run_combat_round(
                    max_seconds=self._cfg_float("Max Combat Seconds", 600.0))
            else:
                self._safe_sleep(DUNGEON_POLL_SEC)

    def combat_round_should_stop(self):
        # 副本内战斗循环每轮检查失败页：命中就停下，不在失败结算页继续发战斗输入
        return self._detect_failure_page()

    def _failure_text(self):
        text = str(self.config.get("Failure Page Text") or FAILURE_PAGE_TEXT).strip()
        return text or FAILURE_PAGE_TEXT

    def _revive_text(self):
        text = str(self.config.get("Revive Button Text") or REVIVE_BUTTON_TEXT).strip()
        return text or REVIVE_BUTTON_TEXT

    def _find_revive_button(self, title_box):
        """OCR 找失败页标题下方的「复苏」按钮；只按精确文案匹配，取最靠下的一个。"""
        boxes = self._find_boxes(self._revive_text())
        if not boxes:
            return None
        title_bottom = title_box.y + title_box.height
        below = [box for box in boxes if box.y >= title_bottom]
        if not below:
            return None
        return max(below, key=lambda box: box.y + box.height)

    def _click_revive_button(self, run_index, revive_box):
        """点击失败页「复苏」并确认回主世界；复苏不消耗道具，不写 ActionJournal。"""
        self.log_info(
            f"一条龙：第 {run_index} 轮副本出现「{self._failure_text()}」页，直接点击"
            f"「{self._revive_text()}」（不消耗道具）: {revive_box}")
        # 与 2026-12-20 一次性取证点击同一口径：Pynput 20 步平滑 + 悬停 0.35s + 按住 0.15s
        self.slow_click_box(revive_box, hold=0.15)
        timeout = max(1, self._cfg_int(
            "Revive Return Timeout", DEFAULT_REVIVE_RETURN_TIMEOUT))
        if not self._wait_main_world(timeout):
            self._fail_with_evidence(
                f"第 {run_index} 轮点击「{self._revive_text()}」后 {timeout}s 内未确认回到主世界",
                "onedragon_dungeon_revive_failed")
        self.log_info(
            f"一条龙：第 {run_index} 轮已点击「{self._revive_text()}」并确认回到主世界"
            "（本轮未通关、不领奖）")
        return True

    def _handle_defeat_page(self, run_index):
        """检测到「战斗失败」页时直接点「复苏」；返回 True=已复苏回主世界，False=当前不在失败页。"""
        deadline = time.time() + REVIVE_BUTTON_WAIT_SEC
        while True:
            self._foreground_frame()
            title_boxes = self._find_boxes_containing(self._failure_text())
            if not title_boxes:
                return False
            title_box = min(title_boxes, key=lambda box: box.y)
            revive_box = self._find_revive_button(title_box)
            if revive_box is not None:
                return self._click_revive_button(run_index, revive_box)
            if time.time() >= deadline:
                self._fail_with_evidence(
                    f"第 {run_index} 轮副本出现「{self._failure_text()}」页，但未识别到位于标题下方的"
                    f"「{self._revive_text()}」按钮；不盲点，请人工处理后重试",
                    "onedragon_dungeon_defeat_revive_missing")
            self._safe_sleep(DUNGEON_POLL_SEC)

    def _detect_failure_page(self):
        try:
            return bool(self._find_boxes_containing(self._failure_text()))
        except TaskDisabledException:
            raise
        except Exception:
            return False
