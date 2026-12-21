"""白银之城「一条龙」：启动时检测商城月度采购，再按顺序完成 待办领取 → 邮箱领取 → 城市地产 →
清体力进本/战斗/领奖 → 侦探行令。

背景（2026-12-18）：ok-sp 此前只有分散的 `TodoDailyTask` / `MailDailyTask` / `StaminaTask`
与 trigger 型的 `AutoCombatTask`，没有整合的一条龙任务；而 ok-script 的 onetime 任务在
`run()` 阻塞期间不会调度 trigger 任务，所以在临时驱动里串起任务后自动战斗无法在副本内展开。
本任务把已实机跑通的日常流程与战斗回合整合到同一个 `run()` 里：

0. 商城月度采购检测（复用 `MallFlowMixin`，受 `Run Mall Monthly` 开关控制，默认开，
   2026-12-20 晚使用者要求「放在启动一条龙的时候检测执行」）：主世界确认后先读
   `configs/mall-monthly-state.json` 的 `purchased_month`；等于当前系统月份就只打日志跳过
   （不打开商城、不点击）；否则走 ESC 商城 → 思绪兑换 → 思维砂砾 → 只买满审视弹/解谜弹 →
   回主世界，成功后写入当前月份；失败不写月份，下次一条龙重试；
1. 待办事项领取（复用 `TodoDailyFlowMixin`）：主世界 → ESC → 待办事项 → 城中漫游 → 领取；
2. 邮箱领取（复用 `MailClaimMixin`，受 `Claim Mail` 开关控制）：ESC → 邮件图标 →「领取全部」；
3. 城市地产收益（复用 `EstateFlowMixin`，受 `Run Estate` 开关控制，2026-12-19 实机接入）：
   ESC → 菜单「地产」→ 读余额/可领取/速率/冷却/里程碑 → 可领取时点「当前可领取/已达上限」
   → 核对余额增量与冷却回执 → ESC 回主世界；冷却中/里程碑就绪时只跳过不点；
4. 清体力（复用 `StaminaFlowMixin` + `TrainingClaimFlowMixin` + `BaseCombatTask.run_combat_round`）：
   主世界 → 待办 → 历练 → 日常筹备 → 实战锻炼「前往」→ 快速移动 → F 开启历练 →
   进入历练 → 副本内自动战斗（与 `AutoCombatTask` 同一套队伍识别/切人/闪光/E/Q/F 逻辑）→
   等副本结束回到主世界 → 回沙漏「F 领取奖励」→ 弹窗选档（默认 x1 消耗 30 精力）→
   核验「历练成功」结算页与「消耗：N」→ 点「退出历练」回主世界；可配置
   `Max Dungeon Runs` 连续多轮（每轮都走原传送链路，不点未取证的「再来一次」）；
5. 侦探行令收取（复用 `DetectivePassFlowMixin`，2026-12-19 按使用者要求排在最后）：
   ESC → 侦探行令 → 顶部中间页签「纪事」→「一键收取」→ 点回「行录」→「一键收取」；
   当日记事的任务项要靠日常做完才可领（登录/消耗精力/盘币/施放技能），所以必须在
   待办/邮箱/城市地产/清体力之后；刚领到的任务经验会推行令等级，「行录」的等级奖励正好接着收；
6. 收尾再次确认主世界。

任务页口径（2026-12-19，2026-12-20 晚起）：本任务是任务页唯一的日常入口；上面步骤分别是配置页里的
`Run Mall Monthly`（最前，默认开；一条龙启动时检测本月是否已购）/ `Run Todo Daily` / `Claim Mail` /
`Run Estate` / `Run Stamina` / `Run Detective Pass` 开关（默认全开），
五个独立任务壳（TodoDailyTask / MailDailyTask / EstateDailyTask / StaminaTask / DetectivePassDailyTask）
只在离线测试/隔离调试时保留，任务页默认隐藏（visible=False）。

边界（与既有取证口径一致，不猜按钮）：
- 进入副本的「进入历练」写 `ActionJournal`（沿用 StaminaFlowMixin），待办/邮箱/城市地产/侦探行令
  的收取同样走账本；
- 通关后回主世界必须去沙漏处按 F「领取奖励」并选 30/60 精力才扣体力（2026-12-20 使用者截图
   取证：主世界沙漏标记 6m/3m →「F 领取奖励」→「领取奖励」弹窗 x1 消耗 x30 / x2 消耗 x60
   →「历练成功」结算页「消耗：30」、「退出历练」/「再来一次」）；流程见 `tasks/training_claim.py`，
   领奖点击前写账本、核对「消耗：N」= 所选档位消耗；**不点「再来一次」**（消耗/语义未取证）；
- 副本内只读 OCR「击败所有敌人：N/10」与倒计时写日志；回世界后只看到「开启历练」= 未通关，
   如实失败、不发送领奖输入；
- 2026-12-20 使用者确认「复苏」不消耗任何道具并授权直接点击（同日一次性取证：点后 ≤3s 回主世界、
  无弹窗/无可见消耗提示）。副本内出现「战斗失败」结算页（顶部标题 + 下方「复苏」按钮，ESC 无效）
  时识别两者后直接点击「复苏」并等待回主世界；不写 ActionJournal（无消耗）、本轮不领奖，继续
  后续配置轮次/步骤。失败标题在但按钮识别不到、或点击后超时未回主世界，仍截图 + 全量 OCR 如实失败；
  文案默认「战斗失败」/「复苏」，可用 `Failure Page Text` / `Revive Button Text` 改；
- 自动战斗沿用 `BaseCombatTask` 的当前口径（E/Q 按 `Assumed Actions` 盲发、F 处决识别到提示才按、红黄闪光轮询、
  入战滞回/头像槽位记忆/切人失败冷却回退），读屏校准后再升级。

2026-12-21 参考其他 ok-sp 项目补齐的功能（全部默认关闭、离线/合成帧验证，未实机取证）：
- 日常：漫游足迹礼盒（Run Roam Gifts）/活动签到（Run Sign In）/一键派遣（Run Estate Dispatch）/
  阶段计划（Run Stage Plan）/补活跃（Run Active Boost；峰值咖啡回调走现有咖啡流程）/邮件「领取全部」
  亮灰多状态（Verify Mail Button State，默认关）/侦探行令周经验上限守卫（Pass Weekly Cap Guard，默认开）；
  启动阶段一键登录/小月卡在 LauncherTask（EntryFlowMixin，`启用一键登录`/`自动领取小月卡` 默认关）。
- 历练增强（TrainingFlowMixin + training_plan）：自选分类/副本/难度、预算/倍率/预留、多场续战、
  队列、周本重案回顾；旧配置（分类/副本/难度等全默认且无队列）仍走已验证的 `Max Dungeon Runs` 链路。
- 活动：咖啡工坊（Run Coffee Workshop，MIT sp-auto-coffee 识别核心）、红藤秘弈（Run Vine Gambit，
  MIT silverpalace-auto 策略移植）、希尔伯特旅馆（`启用希尔伯特旅馆`）、皇家骑术竞技赛
  （独立任务 RoyalRaceFlowTask，无入口导航，需手动到赛前页；默认开关关）。
- 常驻触发：自动推进剧情（QuestFlowTask）/自动收集线索（CluesFlowTask）注册在 trigger_tasks，
  任务页触发区可见但默认 _enabled=False。
- 基础设施：每步 `_step_resilient`（普通异常 5 秒重试、连续 5 次暂停 + 通知）；诊断包 CLI
  `tools/export_diagnostics.py`；预览/保存截图左下 UID 马赛克（config.screenshot_processor）。
- 所有页面坐标/文案来自参考实现/文档，未经本工程实机校准：未实机验证前保持默认关闭，按
  docs/validation.md 的校准顺序补夹具后再启用。
"""

import time

from ok import TaskDisabledException
from ok.util.process import is_admin

from tasks.active_boost import (
    ACTIVE_BOOST_CONFIG_DESCRIPTION,
    ACTIVE_BOOST_DEFAULT_CONFIG,
    ActiveBoostFlowMixin,
)
from tasks.coffee_flow import CoffeeFlowMixin
from tasks.coffee_rules import COFFEE_CONFIG_DESCRIPTION, COFFEE_DEFAULT_CONFIG
from tasks.combat.base_task import DEFAULT_COMBAT_CONFIG, BaseCombatTask
from tasks.daily import TODO_DAILY_DEFAULT_CONFIG, TodoDailyFlowMixin
from tasks.dispatch import DISPATCH_CONFIG_DESCRIPTION, DISPATCH_DEFAULT_CONFIG, DispatchFlowMixin
from tasks.hotel import HOTEL_CONFIG_DESCRIPTION, HOTEL_DEFAULT_CONFIG, HotelFlowMixin
from tasks.mail import (
    MAIL_STATE_CONFIG_DESCRIPTION,
    MAIL_STATE_DEFAULTS,
    MailClaimMixin,
)
from tasks.roam import ROAM_EXTRA_DEFAULTS, ROAM_EXTRA_DESCRIPTIONS, RoamGiftFlowMixin
from tasks.signin import SIGNIN_EXTRA_DEFAULTS, SIGNIN_EXTRA_DESCRIPTIONS, SignInFlowMixin
from tasks.stage_plan import STAGE_PLAN_CONFIG_DESCRIPTION, STAGE_PLAN_DEFAULT_CONFIG, StagePlanFlowMixin
from tasks.detective_pass import PASS_DEFAULT_CONFIG, DetectivePassFlowMixin
from tasks.estate import ESTATE_DEFAULT_CONFIG, EstateFlowMixin
from tasks.mall import MALL_CONFIG_DESCRIPTION, MALL_DEFAULT_CONFIG, MallFlowMixin
from tasks.resilience import (
    RESILIENCE_CONFIG_DESCRIPTION,
    RESILIENCE_DEFAULT_CONFIG,
    ResilienceMixin,
)
from tasks.stamina import STAMINA_DEFAULT_CONFIG, StaminaFlowMixin
from tasks.training_flow import TRAINING_SESSION_CONFIG_DESCRIPTION, TrainingFlowMixin
from tasks.vine_flow import VINE_CONFIG_DESCRIPTION, VINE_DEFAULT_CONFIG, VineFlowMixin
from tasks.task_ui import apply_task_ui
from tasks.training_claim import (
    TRAINING_CLAIM_CONFIG_DESCRIPTION,
    TRAINING_CLAIM_DEFAULT_CONFIG,
    TrainingClaimFlowMixin,
)

# 实机 2026-12-18：副本全员力竭后弹出的失败结算页标题（底部按钮「复苏」，ESC 无效）；
# 2026-12-20 使用者确认「复苏」不消耗道具并授权直接点击，一次性取证点后 ≤3s 回主世界。
FAILURE_PAGE_TEXT = "战斗失败"
REVIVE_BUTTON_TEXT = "复苏"
# 失败标题已识别但按钮 OCR 偶发漏帧时的重试窗口；仍找不到则如实失败、不盲点。
REVIVE_BUTTON_WAIT_SEC = 3.0
DEFAULT_REVIVE_RETURN_TIMEOUT = 10
# 副本结束轮询间隔（不在战斗时检查主世界/失败页/超时的频率）
DUNGEON_POLL_SEC = 0.5

ONEDRAGON_DEFAULT_CONFIG = {
    "Run Mall Monthly": True,
    "Run Todo Daily": True,
    "Claim Mail": True,
    "Run Estate": True,
    "Run Stamina": True,
    "Run Detective Pass": True,
    "Run Roam Gifts": False,
    "Run Sign In": False,
    "Run Estate Dispatch": False,
    "Run Stage Plan": False,
    "Run Active Boost": False,
    "Run Coffee Workshop": False,
    "Run Vine Gambit": False,
    "启用希尔伯特旅馆": False,
    "Max Dungeon Runs": 1,
    "Fight In Dungeon": True,
    "Dungeon Timeout": 600,
    "Failure Page Text": FAILURE_PAGE_TEXT,
    "Revive Button Text": REVIVE_BUTTON_TEXT,
    "Revive Return Timeout": DEFAULT_REVIVE_RETURN_TIMEOUT,
}


class OneDragonTask(ResilienceMixin, MallFlowMixin, DispatchFlowMixin, EstateFlowMixin,
                    ActiveBoostFlowMixin, TodoDailyFlowMixin, RoamGiftFlowMixin, SignInFlowMixin,
                    StagePlanFlowMixin, StaminaFlowMixin, MailClaimMixin, TrainingClaimFlowMixin,
                    TrainingFlowMixin, DetectivePassFlowMixin, CoffeeFlowMixin, VineFlowMixin,
                    HotelFlowMixin, BaseCombatTask):
    """一条龙：商城月度检测 → 待办领取 → 邮箱 → 城市地产 → 清体力进本 + 自动战斗 + 等回主世界 → 侦探行令 → 收尾确认。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="一条龙",
            description="月购→日常→历练→活动（可选）",
            icon="bolt",
            group="日常",
        )
        defaults = {}
        # 步骤开关排在配置页最前面；子流程默认值随后合并（已有键保持位置）。
        defaults.update(ONEDRAGON_DEFAULT_CONFIG)
        defaults.update(MALL_DEFAULT_CONFIG)
        defaults.update(TODO_DAILY_DEFAULT_CONFIG)
        defaults.update(MAIL_STATE_DEFAULTS)
        defaults.update(SIGNIN_EXTRA_DEFAULTS)
        defaults.update(ROAM_EXTRA_DEFAULTS)
        defaults.update(STAGE_PLAN_DEFAULT_CONFIG)
        defaults.update(DISPATCH_DEFAULT_CONFIG)
        defaults.update(ACTIVE_BOOST_DEFAULT_CONFIG)
        defaults.update(ESTATE_DEFAULT_CONFIG)
        defaults.update(STAMINA_DEFAULT_CONFIG)
        defaults.update(TRAINING_CLAIM_DEFAULT_CONFIG)
        defaults.update(DEFAULT_COMBAT_CONFIG)
        defaults.update(PASS_DEFAULT_CONFIG)
        defaults.update(COFFEE_DEFAULT_CONFIG)
        defaults.update(VINE_DEFAULT_CONFIG)
        defaults.update(HOTEL_DEFAULT_CONFIG)
        defaults.update(RESILIENCE_DEFAULT_CONFIG)
        self.default_config.update(defaults)
        self.config_description.update({
            "Run Mall Monthly": (
                "一条龙启动时先检测商城月度采购：本月尚未成功采购（configs/mall-monthly-state.json）"
                "则自动走 ESC 商城 → 思绪兑换 → 思维砂砾 → 只买满审视弹/解谜弹并记录月份；"
                "本月已采购则直接跳过（不打开商城）；关闭则不执行商城步骤"),
            "Run Todo Daily": "是否执行待办事项「城中漫游」领取",
            "Claim Mail": "是否执行邮箱「领取全部」（独立于待办步骤；关闭则跳过邮箱）",
            "Run Estate": (
                "是否执行城市地产收益领取（ESC → 地产 → 可领取时点「当前可领取/已达上限」→ "
                "余额增量/冷却回执核验；冷却中或里程碑就绪时跳过，不点里程碑/计划阶段）"),
            "Run Stamina": (
                "是否执行清体力/历练：默认（日常筹备/实战锻炼/单倍/1 场/预算 0/无队列/不续战）走已验证"
                "旧链路（进本→自动战斗→回沙漏「领取奖励」→核验「历练成功」→退出历练）；配置下方 "
                "Training 分类/副本/难度/预算/预留/队列等任一项后走增强会话（TrainingFlowMixin."
                "run_training_session），支持多场、周本与续战（未实机验证处会停下取证）"),
            "Run Detective Pass": (
                "是否执行侦探行令收取（ESC → 侦探行令 →「纪事」一键收取 → 「行录」一键收取）；"
                "当日记事要日常做完才可领，所以排在清体力/补活跃之后"),
            "Run Coffee Workshop": (
                "是否执行咖啡工坊自动营业（默认关闭，未实机取证）：ESC 菜单/城中动向/万能事务→咖啡工坊→"
                "快速移动→F→选模式→开始制作→局内制作→结算；领奖默认关闭，最多局数/模式等见下方 Coffee 配置"),
            "Run Vine Gambit": (
                "是否执行红藤秘弈自动闯关（默认关闭，未实机验证）：自动导航到牌桌、逐关挑战/切角色、"
                "按策略出牌/弃牌/商店购买、末回合只点「结算」、永不点「红藤尽头」；领奖默认关闭"),
            "启用希尔伯特旅馆": (
                "是否执行希尔伯特旅馆（默认关闭，未实机验证）：导航/登记入住或续订、自动选卡/过门、"
                "自动战斗、可选住宿激励领取与退房离店；商店/随机事件/教学停下交还手动"),
            "Run Roam Gifts": (
                "是否领取城中漫游左侧 20/40/60/80/100 足迹礼盒（默认关闭，未实机验证；需先在 "
                "Roam Ready/Checked 文案或模板键里配置亮/已领取识别）"),
            "Run Sign In": (
                "是否执行活动签到 7 格领奖（默认关闭，未实机验证；需配置 Sign Entry Texts/Point 入口与 "
                "Sign Done/Ready/Wait 文案）"),
            "Run Estate Dispatch": (
                "是否执行一键派遣（默认关闭，未实机验证：城市地产页领收益 → 协助总览 → 一键协助或选两名"
                "空闲角色 12 小时；遇「召回」跳过）"),
            "Run Stage Plan": (
                "是否执行阶段计划奖励领取（默认关闭，未实机验证：ESC→阶段计划，只领最左可领并核对回执）"),
            "Run Active Boost": (
                "是否执行补活跃（默认关闭，未实机验证：活跃<100 且今日精力消耗<150 时至多一局峰值咖啡或"
                "使用 1 个绿色消耗品；峰值咖啡需咖啡回调可用）"),
            "Max Dungeon Runs": (
                "旧配置兼容：单次一条龙连续进同一副本的轮数上限（默认 1；仅在 Training 分类/副本/难度/预算/"
                "倍率/预留/队列/续战全为默认时生效）。进副本本身不扣精力，每轮通关后回沙漏「领取奖励」时按 "
                "Claim Reward Multiplier 扣 30 或 60 精力；增强配置改用 Training Max Runs/Stamina Budget"),
            "Fight In Dungeon": (
                "副本内是否驱动自动战斗；关闭时只等待副本倒计时结束回主世界（用于只验证流程）"
            ),
            "Dungeon Timeout": "单轮副本从进入后到回到主世界的超时秒数（默认 600）",
            "Failure Page Text": (
                "副本失败结算页标题 OCR 文案（默认「战斗失败」；需与下方「复苏」按钮同时命中才点击）"
            ),
            "Revive Button Text": (
                "副本失败结算页「复苏」按钮 OCR 文案（默认「复苏」；只点位于失败标题下方的该按钮；"
                "使用者已确认复苏不消耗道具，直接点击、不写 ActionJournal）"
            ),
            "Revive Return Timeout": (
                "点击「复苏」后等待确认回到主世界的秒数（默认 10；实机一次性取证 ≤3s 回到主世界）"
            ),
            **TRAINING_CLAIM_CONFIG_DESCRIPTION,
            **TRAINING_SESSION_CONFIG_DESCRIPTION,
            **MALL_CONFIG_DESCRIPTION,
            **MAIL_STATE_CONFIG_DESCRIPTION,
            **SIGNIN_EXTRA_DESCRIPTIONS,
            **ROAM_EXTRA_DESCRIPTIONS,
            **STAGE_PLAN_CONFIG_DESCRIPTION,
            **DISPATCH_CONFIG_DESCRIPTION,
            **ACTIVE_BOOST_CONFIG_DESCRIPTION,
            **COFFEE_CONFIG_DESCRIPTION,
            **VINE_CONFIG_DESCRIPTION,
            **HOTEL_CONFIG_DESCRIPTION,
            **RESILIENCE_CONFIG_DESCRIPTION,
        })
        # 补活跃的峰值咖啡回调：ActiveBoostFlowMixin 满足阈值时以 (task, plan) 调用。
        self.set_coffee_runner(self._run_peak_coffee_for_boost)
        self._todo_claimed = 0
        self._training_claims = []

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
        """按 Retry Delay Seconds / Max Consecutive Failures 执行步骤：

        普通运行时异常等待后重试；连续失败达到上限时暂停 + 托盘通知，并抛
        TaskDisabledException 终止本次一条龙（有意中止/停止/待核验账本错误不重试）。
        """
        outcome = self.run_resilient(action, label, sleep=self._safe_sleep)
        return outcome.value

    def run(self):
        if not is_admin():
            raise TaskDisabledException(
                "白银之城的游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        self._assert_claim_journal_clear()
        self._attach_game()
        self._ensure_main_world("一条龙", "onedragon_not_main_world")
        self.log_info("一条龙：已确认在主世界，开始执行")
        self._seed_team_memory()
        self._training_claims = []
        self._training_revives = []

        summary = []
        if self._cfg_bool("Run Mall Monthly", True):
            self.log_info("一条龙：先检测商城月度采购（本月未购才执行，已购则跳过）")
            summary.append(self._step_resilient("商城月度采购", self._run_mall_monthly_once))
        if self._cfg_bool("Run Todo Daily", True):
            self._step_resilient("待办事项领取", self._run_todo_step)
            summary.append(f"待办领取 {self._todo_claimed} 项")
        if self._cfg_bool("Run Roam Gifts", False):
            self.log_info("一条龙：开始城中漫游足迹礼盒（最高亮档，20/40/60/80/100）")
            roam_result = self._step_resilient(
                "漫游足迹礼盒", lambda: self.run_roam_flow(respect_enable_flag=False))
            summary.append(f"漫游足迹礼盒 {getattr(roam_result, 'note', roam_result)}")
        if self._cfg_bool("Claim Mail", True):
            self.log_info("一条龙：开始邮箱领取（ESC → 邮件图标 →「领取全部」）")
            self._step_resilient("邮箱领取", self._claim_mail_rewards)
            summary.append("邮箱领取完成")
        if self._cfg_bool("Run Sign In", False):
            self.log_info("一条龙：开始活动签到（7 格唯一待领取）")
            sign_result = self._step_resilient(
                "活动签到", lambda: self.run_signin_flow(respect_enable_flag=False))
            summary.append(f"活动签到 {getattr(sign_result, 'note', sign_result)}")
        if self._cfg_bool("Run Estate", True):
            self.log_info("一条龙：开始城市地产收益（ESC → 地产 → 可领则点标签）")
            estate_result = self._step_resilient("城市地产收益", self._claim_city_estate)
            summary.append(f"城市地产{estate_result}")
        if self._cfg_bool("Run Estate Dispatch", False):
            self.log_info("一条龙：开始一键派遣（城市地产 → 协助 → 一键协助/两名空闲角色）")
            dispatch_result = self._step_resilient("一键派遣", self._claim_estate_dispatch)
            summary.append(f"一键派遣 {dispatch_result}")
        if self._cfg_bool("Run Stage Plan", False):
            self.log_info("一条龙：开始阶段计划奖励（只领最左可领）")
            stage_result = self._step_resilient("阶段计划", self._claim_stage_plan)
            summary.append(f"阶段计划 {stage_result}")
        if self._cfg_bool("Run Stamina", True):
            if self._is_legacy_training_config():
                # 旧配置兼容：分类/副本/难度/预算/倍率/预留/队列/续战都未启用时，
                # 沿用已验证的「Max Dungeon Runs」多轮链路。
                runs = max(1, self._cfg_int("Max Dungeon Runs", 1))
                for index in range(1, runs + 1):
                    self.log_info(f"一条龙：开始第 {index}/{runs} 轮历练副本")
                    result = self._step_resilient(
                        f"历练副本第 {index} 轮", lambda i=index: self._run_dungeon_round(i))
                    if isinstance(result, dict):
                        if result.get("revived"):
                            self._training_revives.append(index)
                        else:
                            self._training_claims.append(result)
                summary.append(self._training_summary(runs))
            else:
                self.log_info("一条龙：开始增强历练会话（自选副本/难度/预算/队列/周本）")
                session = self._step_resilient("历练会话", self.run_training_session)
                if isinstance(session, dict):
                    self._training_claims.extend(session.get("claims") or [])
                    self._training_revives.extend(session.get("revives") or [])
                    rounds = int(session.get("rounds") or 0)
                    if session.get("skipped"):
                        summary.append(f"历练跳过（{session.get('reason') or '无场次'}）")
                    elif session.get("weekly_trial"):
                        summary.append("历练周本无奖励试炼完成（未领奖）")
                    else:
                        summary.append(self._training_summary(max(1, rounds)))
                else:
                    summary.append("历练会话已执行")
        if self._cfg_bool("Run Active Boost", False):
            self.log_info("一条龙：开始补活跃（活跃<100 且精力消耗<150 时，峰值咖啡/绿色消耗品）")
            boost_result = self._step_resilient("补活跃", self._run_active_boost)
            summary.append(f"补活跃 {boost_result}")
        if self._cfg_bool("Run Detective Pass", True):
            # 放在最后：当日记事的任务项（登录/消耗精力/盘币/施放技能）要靠前面的日常做完
            self.log_info(
                "一条龙：最后一步，侦探行令收取（ESC → 侦探行令 →「纪事」一键收取 → "
                "「行录」一键收取）")
            chron, track = self._step_resilient("侦探行令", self._claim_detective_pass)
            summary.append(
                f"侦探行令 纪事{'已收' if chron else '无可收'}/行录{'已收' if track else '无可收'}")
        if self._cfg_bool("Run Coffee Workshop", False):
            self.log_info("一条龙：开始咖啡工坊自动营业（默认不领奖）")
            coffee_result = self._step_resilient("咖啡工坊", self._run_coffee_workshop)
            if isinstance(coffee_result, dict):
                summary.append(f"咖啡工坊 {coffee_result.get('summary') or '已执行'}")
            else:
                summary.append("咖啡工坊已执行")
        if self._cfg_bool("Run Vine Gambit", False):
            self.log_info("一条龙：开始红藤秘弈自动闯关（默认不领奖）")
            self._step_resilient("红藤秘弈", self._run_vine_gambit_step)
            summary.append("红藤秘弈已执行")
        if self._cfg_bool("启用希尔伯特旅馆", False):
            self.log_info("一条龙：开始希尔伯特旅馆（默认不领住宿激励）")
            hotel_result = self._step_resilient("希尔伯特旅馆", self._run_hilbert_hotel)
            summary.append(f"希尔伯特旅馆 {hotel_result}")

        self._ensure_main_world("一条龙收尾", "onedragon_return_main_world_failed")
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
                self.log_info(
                    f"一条龙：第 {run_index} 轮副本结束，已回到主世界"
                    f"（{self._dungeon_progress_text()}）")
                return "cleared"
            if time.time() >= deadline:
                self._fail_with_evidence(
                    f"第 {run_index} 轮副本超过 {timeout}s 仍未回到主世界且未识别到"
                    f"「{self._failure_text()}」页（{self._dungeon_progress_text()}）",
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
