"""希尔伯特旅馆自动化流程（默认关闭；未实机验证，证据等级 offline/planned）。

行为参考（只读，未复制代码/素材）：
- Els00Qan/ok-sp 的 hotel.py / hotel_route.py / 使用说明.md（该仓库无明确开源许可）：
  主世界导航「城中动向 → 万能事务 → 希尔伯特旅馆 → 快速移动」；入口「登记入住 /
  续订客房」（与「终止并结算」同一行，只能整词精确匹配，一轮只点一次）；
  选卡页标题「纪念品选择 / 催化剂选择 / 礼宾卡选择」，默认点中间卡片约 0.5s 后按
  F，连续最多确认 7 次；门标优先普通战斗，被门挡住后退/侧移重试，过门不按 F；
  商店 / 随机事件 / 教学停下交还手动；住宿激励独立预算默认 60 点（可设 120），
  优先双倍且余额与预算均够 120 点时领双倍，可指定两种掉落（入住前核对两项与
  2/2）；通关后「退房离店」→ 结算页「退出」回主世界。
- 证据状态：2026-12-24 实机核查待办「前往」弹出「功能暂未解锁」（夹具 `ok_templates/hotel_locked_toast.png`），
  目前尚无旅馆局内与入口实机夹具；本模块只做 OCR 文案识别 + 配置坐标，未配置/读不清/冲突
  一律调用 _fail_with_evidence 停下，不猜坐标、不放宽判定。待账号解锁后实机取证再校准。
- 战斗复用宿主（BaseCombatTask）的 run_combat_round：红黄闪光轮询与化解/闪避
  沿用现有 flash detector（poll_flash 在 run_combat_round 内按约 30fps 执行）；
  也可注入 self._hotel_combat_runner 回调（离线测试用）。

接线现状：
- 独立壳 `HilbertHotelFlowTask` 已注册在 `config.py`（`visible=False`、默认关闭），UI 面板精简为
  8 个中文配置键（`启用希尔伯特旅馆=False`、`关卡`、`难度`、`选卡策略`、`自动领取住宿激励`、`激励预算`、
  `优先双倍激励`、`指定掉落`），经 `tasks/ui_config.py::hotel_config_to_runtime` 映射内部键；
- `HotelFlowMixin` 已混入 `OneDragonTask`，由「实验性活动项目」多选框勾选「希尔伯特旅馆」启用（默认不勾选）。
"""

import re
import time
from dataclasses import dataclass

from ok import TaskDisabledException
from ok.util.process import is_admin

from tasks import hotel_rules
from tasks.combat.base_task import DEFAULT_COMBAT_CONFIG, BaseCombatTask
from tasks.framework.evidence import EvidenceLevel
from tasks.game_base import DEFAULT_MAIN_WORLD_FEATURES
from tasks.task_ui import apply_task_ui
from tasks.ui_config import HOTEL_KEEP_LABEL, hotel_config_to_runtime, merged_task_config

HOTEL_ENABLE_KEY = "启用希尔伯特旅馆"
ESC_SETTLE_SEC = 1.5
NAV_CLICK_SETTLE_SEC = 1.5
PAGE_POLL_SEC = 0.5
VIEW_POLL_SEC = 0.4
DEFAULT_CARD_POINT_TEXT = "0.5, 0.3083"
DEFAULT_WAIT_TIMEOUT = 15
DEFAULT_EXIT_TIMEOUT = 45
DEFAULT_RUN_TIMEOUT = hotel_rules.DEFAULT_RUN_TIMEOUT
DEFAULT_DOOR_MAX_STEPS = 24
DEFAULT_DOOR_MAX_RETRIES = hotel_rules.DEFAULT_DOOR_MAX_RETRIES
DEFAULT_DOOR_TURN_PIXELS = 260
DEFAULT_DOOR_STEP_SECONDS = 0.18
DEFAULT_DOOR_REACQUIRE_TURNS = hotel_rules.DOOR_REACQUIRE_MAX_TURNS
DEFAULT_NO_DOOR_TIMEOUT = hotel_rules.DEFAULT_NO_DOOR_TIMEOUT
DEFAULT_MAX_POST_COMBAT_RENEWS = hotel_rules.DEFAULT_MAX_POST_COMBAT_RENEWS
DEFAULT_CHECKOUT_SCAN_MAX_TURNS = hotel_rules.DEFAULT_CHECKOUT_SCAN_MAX_TURNS
DEFAULT_CHECKOUT_MAX_WALK_STEPS = hotel_rules.DEFAULT_CHECKOUT_MAX_WALK_STEPS
DEFAULT_APPROACH_STEP_SECONDS = 0.18
DEFAULT_APPROACH_MAX_STEPS = 12
DEFAULT_COMBAT_MAX_SECONDS = 300
DEFAULT_INCENTIVE_BUDGET = 60

HOTEL_DEFAULT_CONFIG = {
    HOTEL_ENABLE_KEY: False,
    # 关卡/难度留空 = 沿用游戏当前选择；指定时入住前必须 OCR 核验到同一关卡/难度
    "Hotel Level": "",
    "Hotel Difficulty": "",
    "Hotel Team": "keep",
    "Hotel Team Option Text": "",
    "Hotel Recommended Team Text": "",
    "Hotel Recommended Team Roster": "",
    "Hotel Entry Preference": "",
    "Hotel Card Strategy": hotel_rules.DEFAULT_CARD_STRATEGY,
    "Hotel Card Point": DEFAULT_CARD_POINT_TEXT,
    "Hotel Card Slots": "",
    "Hotel Card Roster": "",
    "Hotel Card Preferred Keywords": "",
    "Hotel Card Blocked Keywords": "",
    "Hotel Card Fallback Middle": False,
    "Hotel Card Pick Delay": hotel_rules.CARD_PICK_DELAY_SEC,
    "Hotel Card Confirm Wait": hotel_rules.CARD_CONFIRM_WAIT_SEC,
    "Hotel Door Max Steps": DEFAULT_DOOR_MAX_STEPS,
    "Hotel Door Max Retries": DEFAULT_DOOR_MAX_RETRIES,
    "Hotel Door Turn Pixels": DEFAULT_DOOR_TURN_PIXELS,
    "Hotel Door Step Seconds": DEFAULT_DOOR_STEP_SECONDS,
    "Hotel Door Reacquire Turns": DEFAULT_DOOR_REACQUIRE_TURNS,
    "Hotel Allow Post Combat Renew": False,
    "Hotel Max Post Combat Renews": DEFAULT_MAX_POST_COMBAT_RENEWS,
    "Hotel No Door Timeout": DEFAULT_NO_DOOR_TIMEOUT,
    "Hotel Checkout Scan Max Turns": DEFAULT_CHECKOUT_SCAN_MAX_TURNS,
    "Hotel Checkout Max Walk Steps": DEFAULT_CHECKOUT_MAX_WALK_STEPS,
    "Hotel Final Reward Texts": "",
    "Hotel Approach Max Steps": DEFAULT_APPROACH_MAX_STEPS,
    "Hotel Approach Step Seconds": DEFAULT_APPROACH_STEP_SECONDS,
    "Hotel Combat Max Seconds": DEFAULT_COMBAT_MAX_SECONDS,
    "Hotel Claim Incentive": False,
    "Hotel Incentive Budget": DEFAULT_INCENTIVE_BUDGET,
    "Hotel Incentive Priority Double": True,
    "Hotel Incentive Drops": "",
    "Hotel Incentive Claim Text": "",
    "Hotel Incentive Receipt Text": "",
    "Hotel Manual Stop Texts": "",
    "Hotel Run Timeout": DEFAULT_RUN_TIMEOUT,
    "Hotel Exit Timeout": DEFAULT_EXIT_TIMEOUT,
    "Hotel Wait Timeout": DEFAULT_WAIT_TIMEOUT,
    "Main World Features": DEFAULT_MAIN_WORLD_FEATURES,
    "Main World Threshold": 0.70,
    "UI Timeout": 15,
}

HOTEL_CONFIG_DESCRIPTION = {
    "Hotel Level": "指定旅馆关卡：辉煌岁月/窃语与秘辛/摩登时代；留空=沿用当前（指定时入住前 OCR 必须核对到关卡名）",
    "Hotel Difficulty": "指定难度 I-V（可填 1-5 或 I-V）；留空=沿用当前（入住前核对独立罗马数字难度）",
    "Hotel Team": (
        "队伍策略：keep=沿用当前队伍（默认）；recommended=推荐编队（需配置 Hotel Recommended Team Text）；"
        "1/2/3=指定队伍（需同时配置 Hotel Team Option Text）"),
    "Hotel Team Option Text": "指定队伍时点击的选项 OCR 文案（未实机取证；留空则指定队伍时拒绝点击）",
    "Hotel Recommended Team Text": (
        "推荐编队按钮 OCR 文案（如「%s」；未实机取证，默认留空则在 recommended 模式下拒绝点击）"
        % hotel_rules.RECOMMENDED_TEAM_TEXT),
    "Hotel Recommended Team Roster": (
        "推荐编队点击后的可选成员名校验（逗号/顿号分隔；留空=只记录不拦，非空=OCR 须全部命中才入住）"),
    "Hotel Entry Preference": "入口偏好：留空自动（仅一个入口时点击，双入口并存则停止）；或「登记入住」/「续订客房」",
    "Hotel Card Strategy": (
        "选卡策略：middle=固定点击中间卡片（默认）；keyword=按偏好/屏蔽关键词打分选卡；"
        "roster=按阵容+增益关键词综合打分选卡（未实机校准）"),
    "Hotel Card Point": (
        "选卡页点击中间卡片的归一化坐标 x,y（默认 0.5,0.3083 参考 Els00Qan 1280x720 的 "
        "(640,222)，当前工程未实机校准；留空/非法时遇到选卡页直接失败不点击）"),
    "Hotel Card Slots": (
        "三张卡片槽位的归一化坐标（可选，格式 'x1,y1; x2,y2; x3,y3'；留空则 keyword/roster 策略直接点"
        "获胜列 OCR 框中心，不猜坐标）"),
    "Hotel Card Roster": (
        "roster 策略使用的阵容角色名（逗号/顿号分隔，如 侦探,劳伦；留空则自动读取宿主已记住的队伍槽位）"),
    "Hotel Card Preferred Keywords": "keyword/roster 策略加分关键词（逗号/顿号分隔；每命中 +10 分）",
    "Hotel Card Blocked Keywords": "keyword/roster 策略屏蔽关键词（逗号/顿号分隔；命中 -100 分避免选择）",
    "Hotel Card Fallback Middle": (
        "keyword/roster 策略无法唯一判定（无文字/全 0 分/并列）时是否退回中间卡（默认 False=失败取证不盲点）"),
    "Hotel Card Pick Delay": "点选卡片后等待约 0.5s 再按 F 的秒数（默认 0.5）",
    "Hotel Card Confirm Wait": "按 F 确认选卡后等待页面变化再取帧的秒数（默认 3.0）",
    "Hotel Door Max Steps": "过门尝试中最多走/转多少步（默认 24；用尽后执行后退+侧移重试）",
    "Hotel Door Max Retries": "被门挡住时后退+侧移重试次数（默认 2，左右交替；耗尽失败取证）",
    "Hotel Door Turn Pixels": "过门转向的最大相对鼠标位移像素（默认 260，比例对齐+震荡阻尼，未实机校准）",
    "Hotel Door Step Seconds": "过门/后退/侧移每步按住秒数（默认 0.18）",
    "Hotel Door Reacquire Turns": "过门漂移导致门标短暂出画时，朝上次方向重新搜门的最大步数（默认 3）",
    "Hotel Allow Post Combat Renew": (
        "战后找不到门且回到入口页时是否允许点「续订客房」继续（默认 False=不自动续订，只停下取证）"),
    "Hotel Max Post Combat Renews": "战后允许自动续订的最大次数（默认 1，仅精确匹配「续订客房」）",
    "Hotel No Door Timeout": "战后未见门标/选卡/退房提示时开始转镜头寻门或寻退房的等待秒数（默认 20）",
    "Hotel Checkout Scan Max Turns": "终局奖励/退房寻路时原地转镜头扫描的最大步数（默认 12）",
    "Hotel Checkout Max Walk Steps": "定位到终局奖励/退房标记后最多靠近 W 步数（默认 12）",
    "Hotel Final Reward Texts": (
        "终局奖励交互提示 OCR 文案（逗号/顿号分隔，默认留空=不自动领未取证终局奖励，仅寻退房）"),
    "Hotel Approach Max Steps": "主世界/房间内靠近沙漏的最多前进步数（默认 12）",
    "Hotel Approach Step Seconds": "靠近沙漏每步按住 W 的秒数（默认 0.18）",
    "Hotel Combat Max Seconds": "单轮 run_combat_round 的最长秒数（默认 300）",
    "Hotel Claim Incentive": "是否自动领取住宿激励（默认 False：关闭时只跳过/不点击；需实机取证后再启用）",
    "Hotel Incentive Budget": "住宿激励独立预算点数：只接受 60（默认）或 120；单倍 60 点/双倍 120 点",
    "Hotel Incentive Priority Double": "优先双倍：预算与余额均够 120 点才领双倍，否则够 60 点领单倍",
    "Hotel Incentive Drops": "指定两种掉落（逗号/顿号分隔，必须恰好两个不同名称）；入住前要求 OCR 命中两项与 2/2",
    "Hotel Incentive Claim Text": "住宿激励领取按钮 OCR 文案（未实机取证，留空则领取前失败不点击）",
    "Hotel Incentive Receipt Text": "住宿激励领取回执 OCR 文案（未实机取证，留空则领取前失败不点击）",
    "Hotel Manual Stop Texts": "额外让流程停下交还手动的 OCR 文案（逗号/顿号分隔；商店/随机事件/教学已内置）",
    "Hotel Run Timeout": "旅馆单局流程总超时秒数（默认 900）",
    "Hotel Exit Timeout": "退房离店/退出后等待确认回到主世界的秒数（默认 45）",
    "Hotel Wait Timeout": "等待页面文案/回执出现的通用秒数（默认 15）",
}


@dataclass(frozen=True)
class HotelSnapshot:
    """一帧旅馆页面的 OCR 归类快照（只做规则判定，不含坐标猜测）。"""

    kind: str
    texts: tuple
    boxes: tuple


class HotelFlowMixin:
    """希尔伯特旅馆子流程：导航 → 入住 → 战斗/选卡/过门 → 退房回主世界。

    宿主需提供 GameTaskBase 的公共工具（_foreground_frame / frame / click /
    send_key / send_key_down/up / move_mouse_relative / _begin_claim /
    _confirm_claim / _mark_claim_uncertain / _fail_with_evidence / 配置读取）。
    必须继承 BaseCombatTask 或注入 self._hotel_combat_runner 才能开战。
    """

    # ---------------- 公共入口 ----------------

    def _run_hilbert_hotel(self):
        """执行一次旅馆流程，返回结果描述；失败一律 _fail_with_evidence。"""

        if not self._cfg_bool(HOTEL_ENABLE_KEY, False):
            self.log_info("希尔伯特旅馆未启用（%s=False），跳过且未发送输入" % HOTEL_ENABLE_KEY)
            return "未启用，跳过"
        settings = self._hotel_validate_settings()
        self._hotel_reset_state(settings)
        initial = self._hotel_observe()
        if initial.kind == "unknown":
            if self._hotel_on_main_world():
                self.log_info("希尔伯特旅馆：从主世界开始导航")
                self._hotel_navigate_from_world(settings)
            else:
                initial = self._hotel_wait_known_page(settings)
        else:
            self.log_info("希尔伯特旅馆：已在旅馆页面（%s），从当前页面接手" % initial.kind)

        deadline = time.time() + float(settings["run_timeout"])
        self._hotel_deadline = deadline
        while time.time() < deadline:
            snap = self._hotel_observe()
            kind = snap.kind
            if kind not in ("cards", "notice") and self._hotel_card_rounds:
                self._hotel_card_rounds = 0
            if kind not in ("combat", "unknown"):
                self._hotel_combat_reset_prompt()
            if kind in ("cards", "doors", "incentive", "checkout", "result"):
                self._hotel_clear_post_combat_wait()
            if kind == "notice":
                self._hotel_dismiss_notice(snap)
                continue
            if kind == "entry":
                self._hotel_handle_entry(snap, settings)
                continue
            if kind == "cards":
                self._hotel_handle_cards(snap, settings)
                continue
            if kind == "doors":
                self._hotel_walk_door(settings)
                continue
            if kind in ("incentive",):
                self._hotel_handle_incentive(snap, settings)
                continue
            if kind in ("checkout", "result"):
                checkout_result = self._hotel_checkout(settings, snap)
                summary = self._hotel_summary(checkout_result)
                self.log_info("%s" % summary)
                return summary
            if kind == "manual":
                self._hotel_manual_handover(snap, "识别到商店/随机事件/教学/手动结算等页面")
            if kind == "combat":
                if self._hotel_handle_combat_prompt(snap):
                    continue
                self._hotel_approach_once(snap, settings)
                continue
            # unknown：可能仍在加载、战后寻门/寻退房/续订、主世界靠近沙漏、或房间过场
            if kind == "unknown":
                if getattr(self, "_hotel_awaiting_post_combat", False):
                    handled = self._hotel_handle_post_combat_no_door(snap, settings)
                    if handled == "checkout":
                        checkout_result = self._hotel_checkout(settings, snap)
                        summary = self._hotel_summary(checkout_result)
                        self.log_info("%s" % summary)
                        return summary
                    continue
                if self._hotel_on_main_world():
                    self._hotel_approach_once(snap, settings)
                else:
                    self._hotel_combat_reset_prompt()
                    self._safe_sleep(PAGE_POLL_SEC)
                continue
        self._fail_with_evidence(
            "希尔伯特旅馆流程超时（%s 秒），未完成通关/退房，交还手动" % int(settings["run_timeout"]),
            "hotel_run_timeout")

    # ---------------- 配置校验与状态 ----------------

    def _hotel_validate_settings(self):
        level = hotel_rules.normalize_level(self.config.get("Hotel Level", ""))
        if level is None:
            self._fail_with_evidence(
                "Hotel Level=%s 非法（可选：辉煌岁月/窃语与秘辛/摩登时代，或留空沿用）"
                % self.config.get("Hotel Level"), "hotel_config_invalid")
        difficulty = hotel_rules.normalize_difficulty(self.config.get("Hotel Difficulty", ""))
        if difficulty is None:
            self._fail_with_evidence(
                "Hotel Difficulty=%s 非法（可选 I-V 或 1-5，或留空沿用）"
                % self.config.get("Hotel Difficulty"), "hotel_config_invalid")
        team_raw = self.config.get("Hotel Team", "keep")
        team_mode = hotel_rules.parse_team_mode(team_raw)
        if team_mode is None:
            self._fail_with_evidence(
                "Hotel Team=%s 非法（keep / recommended / 1/2/3）" % team_raw, "hotel_config_invalid")
        team_option_text = str(self.config.get("Hotel Team Option Text") or "").strip()
        recommended_team_text = str(self.config.get("Hotel Recommended Team Text") or "").strip()
        if team_mode in ("1", "2", "3") and not hotel_rules.normalize_text(team_option_text):
            self._fail_with_evidence(
                "指定队伍 %s 需要配置 Hotel Team Option Text（选项文案未实机取证，未发送输入）"
                % team_mode, "hotel_config_invalid")
        if team_mode == "recommended" and not (
                hotel_rules.normalize_text(recommended_team_text)
                or hotel_rules.normalize_text(team_option_text)):
            self._fail_with_evidence(
                "推荐编队模式需要配置 Hotel Recommended Team Text（如「%s」，文案未实机取证，未发送输入）"
                % hotel_rules.RECOMMENDED_TEAM_TEXT, "hotel_config_invalid")
        recommended_roster = hotel_rules.parse_keyword_list(
            self.config.get("Hotel Recommended Team Roster", ""))
        entry_pref = hotel_rules.normalize_text(self.config.get("Hotel Entry Preference", ""))
        if entry_pref and entry_pref not in hotel_rules.ENTRY_TEXTS:
            self._fail_with_evidence(
                "Hotel Entry Preference=%s 非法（留空/登记入住/续订客房）"
                % self.config.get("Hotel Entry Preference"), "hotel_config_invalid")
        card_strategy = hotel_rules.normalize_card_strategy(
            self.config.get("Hotel Card Strategy", hotel_rules.DEFAULT_CARD_STRATEGY))
        if card_strategy is None:
            self._fail_with_evidence(
                "Hotel Card Strategy=%s 非法（middle / keyword / roster）"
                % self.config.get("Hotel Card Strategy"), "hotel_config_invalid")
        card_point = self._hotel_parse_point(self.config.get("Hotel Card Point", DEFAULT_CARD_POINT_TEXT))
        if card_point is None:
            self._fail_with_evidence(
                "Hotel Card Point=%s 非法或留空（需要归一化 x,y，未实机校准不能猜卡片坐标）"
                % self.config.get("Hotel Card Point"), "hotel_config_invalid")
        card_slots = hotel_rules.parse_card_slots(self.config.get("Hotel Card Slots", ""))
        if card_slots is None:
            self._fail_with_evidence(
                "Hotel Card Slots=%s 非法（留空或恰好 3 组归一化 x,y，以分号分隔）"
                % self.config.get("Hotel Card Slots"), "hotel_config_invalid")
        incentive_enabled = self._cfg_bool("Hotel Claim Incentive", False)
        budget = hotel_rules.validate_incentive_budget(
            self.config.get("Hotel Incentive Budget", DEFAULT_INCENTIVE_BUDGET))
        if incentive_enabled and budget is None:
            self._fail_with_evidence(
                "Hotel Incentive Budget=%s 非法（只接受 60 或 120 点）"
                % self.config.get("Hotel Incentive Budget"), "hotel_config_invalid")
        if not incentive_enabled:
            budget = DEFAULT_INCENTIVE_BUDGET if budget is None else budget
        drops = hotel_rules.parse_drop_list(self.config.get("Hotel Incentive Drops", ""))
        if drops is None:
            self._fail_with_evidence(
                "Hotel Incentive Drops=%s 非法（只能留空或恰好两个不同的掉落名）"
                % self.config.get("Hotel Incentive Drops"), "hotel_config_invalid")
        return {
            "level": level,
            "difficulty": difficulty,
            "team_mode": team_mode,
            "team_option_text": team_option_text,
            "recommended_team_text": recommended_team_text,
            "recommended_roster": recommended_roster,
            "entry_preference": entry_pref,
            "card_strategy": card_strategy,
            "card_point": card_point,
            "card_slots": card_slots,
            "card_roster": hotel_rules.parse_keyword_list(self.config.get("Hotel Card Roster", "")),
            "card_preferred": hotel_rules.parse_keyword_list(
                self.config.get("Hotel Card Preferred Keywords", "")),
            "card_blocked": hotel_rules.parse_keyword_list(
                self.config.get("Hotel Card Blocked Keywords", "")),
            "card_fallback_middle": self._cfg_bool("Hotel Card Fallback Middle", False),
            "card_pick_delay": max(0.0, self._cfg_float("Hotel Card Pick Delay", hotel_rules.CARD_PICK_DELAY_SEC)),
            "card_confirm_wait": max(0.0, self._cfg_float(
                "Hotel Card Confirm Wait", hotel_rules.CARD_CONFIRM_WAIT_SEC)),
            "door_max_steps": max(1, self._cfg_int("Hotel Door Max Steps", DEFAULT_DOOR_MAX_STEPS)),
            "door_max_retries": max(0, self._cfg_int("Hotel Door Max Retries", DEFAULT_DOOR_MAX_RETRIES)),
            "door_turn_pixels": max(1, self._cfg_int("Hotel Door Turn Pixels", DEFAULT_DOOR_TURN_PIXELS)),
            "door_step": max(0.01, self._cfg_float("Hotel Door Step Seconds", DEFAULT_DOOR_STEP_SECONDS)),
            "door_reacquire_turns": max(
                0, self._cfg_int("Hotel Door Reacquire Turns", DEFAULT_DOOR_REACQUIRE_TURNS)),
            "allow_post_combat_renew": self._cfg_bool("Hotel Allow Post Combat Renew", False),
            "max_post_combat_renews": max(
                0, self._cfg_int("Hotel Max Post Combat Renews", DEFAULT_MAX_POST_COMBAT_RENEWS)),
            "no_door_timeout": max(0.0, self._cfg_float("Hotel No Door Timeout", DEFAULT_NO_DOOR_TIMEOUT)),
            "checkout_scan_max_turns": max(
                0, self._cfg_int("Hotel Checkout Scan Max Turns", DEFAULT_CHECKOUT_SCAN_MAX_TURNS)),
            "checkout_max_walk_steps": max(
                0, self._cfg_int("Hotel Checkout Max Walk Steps", DEFAULT_CHECKOUT_MAX_WALK_STEPS)),
            "final_reward_texts": hotel_rules.parse_keyword_list(
                self.config.get("Hotel Final Reward Texts", "")),
            "approach_max_steps": max(1, self._cfg_int("Hotel Approach Max Steps", DEFAULT_APPROACH_MAX_STEPS)),
            "approach_step": max(0.01, self._cfg_float(
                "Hotel Approach Step Seconds", DEFAULT_APPROACH_STEP_SECONDS)),
            "combat_max_seconds": max(1.0, self._cfg_float(
                "Hotel Combat Max Seconds", DEFAULT_COMBAT_MAX_SECONDS)),
            "incentive_enabled": incentive_enabled,
            "incentive_budget": int(budget),
            "incentive_priority_double": self._cfg_bool("Hotel Incentive Priority Double", True),
            "incentive_drops": drops,
            "incentive_claim_text": str(self.config.get("Hotel Incentive Claim Text") or "").strip(),
            "incentive_receipt_text": str(self.config.get("Hotel Incentive Receipt Text") or "").strip(),
            "manual_stop_texts": self._hotel_manual_stop_texts(),
            "run_timeout": max(10.0, self._cfg_float("Hotel Run Timeout", DEFAULT_RUN_TIMEOUT)),
            "exit_timeout": max(1.0, self._cfg_float("Hotel Exit Timeout", DEFAULT_EXIT_TIMEOUT)),
            "wait_timeout": max(0.5, self._cfg_float("Hotel Wait Timeout", DEFAULT_WAIT_TIMEOUT)),
        }

    def _hotel_reset_state(self, settings):
        self._hotel_card_rounds = 0
        self._hotel_card_confirms = 0
        self._hotel_entry_clicked = False
        self._hotel_combat_f_pending = False
        self._hotel_combat_f_retries = 0
        self._hotel_combat_count = 0
        self._hotel_doors_passed = 0
        self._hotel_incentive_spent = 0
        self._hotel_incentive_claims = 0
        self._hotel_renew_count = 0
        self._hotel_awaiting_post_combat = False
        self._hotel_no_door_since = None
        self._hotel_post_combat_scans = 0
        self._hotel_final_reward_claims = 0
        self._hotel_deadline = None
        self._hotel_approach_left = int(settings["approach_max_steps"])

    def _hotel_check_deadline(self, phase=""):
        deadline = getattr(self, "_hotel_deadline", None)
        if deadline is not None and time.time() >= float(deadline):
            label = ("（%s）" % phase) if phase else ""
            self._fail_with_evidence(
                "希尔伯特旅馆超过总超时预算%s，未完成通关/退房，交还手动" % label,
                "hotel_run_timeout")

    def _hotel_clear_post_combat_wait(self):
        self._hotel_awaiting_post_combat = False
        self._hotel_no_door_since = None
        self._hotel_post_combat_scans = 0

    def _hotel_summary(self, checkout_result):
        renew_count = int(getattr(self, "_hotel_renew_count", 0))
        renew_note = ("、续订 %d 次" % renew_count) if renew_count > 0 else ""
        return (
            "希尔伯特旅馆完成（%s）：选卡 %d 次、战斗 %d 次、过门 %d 次%s、"
            "住宿激励 %d 次（预算消耗 %d/%d 点）；未实机验证（offline/planned）"
            % (checkout_result, getattr(self, "_hotel_card_confirms", 0), self._hotel_combat_count,
               self._hotel_doors_passed, renew_note, self._hotel_incentive_claims,
               self._hotel_incentive_spent, self._hotel_validate_budget_total()))

    def _hotel_validate_budget_total(self):
        try:
            return int(self.config.get("Hotel Incentive Budget", DEFAULT_INCENTIVE_BUDGET))
        except (TypeError, ValueError):
            return DEFAULT_INCENTIVE_BUDGET

    # ---------------- 基础读取/点击工具 ----------------

    @staticmethod
    def _hotel_box_text(box):
        return str(getattr(box, "name", box) or "")

    @staticmethod
    def _hotel_box_center(box):
        try:
            return (float(box.x) + float(box.width) / 2.0,
                    float(box.y) + float(box.height) / 2.0)
        except (AttributeError, TypeError, ValueError):
            return 0.0, 0.0

    def _hotel_capture_boxes(self):
        self._foreground_frame()
        return list(self.ocr(log=False) or [])

    def _hotel_frame_size(self):
        frame = getattr(self, "frame", None)
        shape = getattr(frame, "shape", None)
        if shape and len(shape) >= 2 and int(shape[0]) > 0 and int(shape[1]) > 0:
            return int(shape[1]), int(shape[0])
        return 1920, 1080

    def _hotel_observe(self, boxes=None):
        if boxes is None:
            boxes = self._hotel_capture_boxes()
        boxes = tuple(boxes or ())
        texts = tuple(self._hotel_box_text(box) for box in boxes)
        extra = self._hotel_manual_stop_texts()
        kind = hotel_rules.classify_page(texts, extra_manual=extra)
        return HotelSnapshot(kind=kind, texts=texts, boxes=boxes)

    def _hotel_manual_stop_texts(self):
        raw = str(self.config.get("Hotel Manual Stop Texts") or "")
        return tuple(part.strip() for part in re.split(r"[,，、|;；]+", raw) if part.strip())

    @staticmethod
    def _hotel_parse_point(raw):
        if isinstance(raw, (list, tuple)) and len(raw) == 2:
            parts = list(raw)
        else:
            parts = [part for part in re.split(r"[,，\s]+", str(raw or "").strip()) if part]
        if len(parts) != 2:
            return None
        try:
            x, y = float(parts[0]), float(parts[1])
        except (TypeError, ValueError):
            return None
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            return None
        return x, y

    def _hotel_find_box(self, boxes, text, exact=True):
        wanted = hotel_rules.normalize_text(text)
        if not wanted:
            return None
        for box in boxes or ():
            name = hotel_rules.normalize_text(self._hotel_box_text(box))
            matched = name == wanted if exact else wanted in name
            if matched:
                return box
        return None

    def _hotel_click_box(self, box, settle=NAV_CLICK_SETTLE_SEC, label=""):
        cx, cy = self._hotel_box_center(box)
        self.log_info("点击%s「%s」: (%.0f, %.0f)" % (
            label or "界面", self._hotel_box_text(box), cx, cy))
        self._ensure_foreground()
        self.click(box, after_sleep=settle)

    def _hotel_press_f(self, settle=NAV_CLICK_SETTLE_SEC):
        self._ensure_foreground()
        self.send_key("f", after_sleep=settle)

    def _hotel_step_key(self, key, seconds):
        self._ensure_foreground()
        self.send_key_down(key)
        try:
            self._safe_sleep(seconds)
        finally:
            self.send_key_up(key)
        self._safe_sleep(0.2)

    def _hotel_turn(self, direction, settings, pixels=None):
        amount = abs(int(pixels)) if pixels is not None else int(settings["door_turn_pixels"])
        dx = -amount if direction == "left" else amount
        self.log_info("旅馆转镜头: %s %d px" % (direction, amount))
        turn = getattr(self, "turn_camera_horizontal", None)
        if callable(turn):
            turn(dx)
        else:
            self.move_mouse_relative(dx, 0)
        self._safe_sleep(0.25)

    def _hotel_active_roster_names(self, settings):
        configured = tuple(settings.get("card_roster") or ())
        if configured:
            return configured
        memory = getattr(self, "_slot_char_memory", None)
        if isinstance(memory, dict):
            return tuple(str(v) for v in memory.values() if v)
        if isinstance(memory, (list, tuple)):
            return tuple(str(v) for v in memory if v)
        return ()

    def _hotel_on_main_world(self):
        try:
            if not self._main_world_features():
                return False
            return bool(self._is_main_world())
        except Exception:
            return False

    # ---------------- 导航：主世界 → 旅馆入口 ----------------

    def _hotel_wait_known_page(self, settings):
        deadline = time.time() + float(settings["wait_timeout"])
        while time.time() < deadline:
            snap = self._hotel_observe()
            if snap.kind != "unknown":
                return snap
            self._safe_sleep(PAGE_POLL_SEC)
        self._fail_with_evidence(
            "既未确认主世界，也未识别到希尔伯特旅馆页面（入口/选卡/门标/退房等文案），"
            "未发送任何输入", "hotel_start_unknown")

    def _hotel_wait_text_box(self, text, timeout):
        deadline = time.time() + max(0.2, float(timeout))
        while True:
            boxes = self._hotel_capture_boxes()
            box = self._hotel_find_box(boxes, text, exact=False)
            if box is not None:
                return box
            if time.time() >= deadline:
                return None
            self._safe_sleep(0.8)

    def _hotel_navigate_from_world(self, settings):
        """主世界 ESC → 城中动向 → 万能事务 → 希尔伯特旅馆 → 快速移动。"""

        self._ensure_foreground()
        menu_box = None
        for attempt in range(1, 3):
            self.log_info("按 ESC 打开菜单（希尔伯特旅馆导航，第 %d 次）" % attempt)
            self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
            menu_box = self._hotel_wait_text_box("城中动向", settings["wait_timeout"])
            if menu_box is not None:
                break
        if menu_box is None:
            self._fail_with_evidence(
                "按 ESC 后未识别到菜单入口「城中动向」，无法导航到希尔伯特旅馆",
                "hotel_nav_menu_missing")
        self._hotel_click_box(menu_box, label="ESC 菜单入口")

        business_box = self._hotel_wait_text_box("万能事务", settings["wait_timeout"])
        if business_box is None:
            self._fail_with_evidence(
                "点击「城中动向」后未识别到「万能事务」入口", "hotel_nav_business_missing")
        self._hotel_click_box(business_box, label="导航入口")

        hotel_box = self._hotel_wait_text_box("希尔伯特旅馆", settings["wait_timeout"])
        if hotel_box is None:
            self._fail_with_evidence(
                "点击「万能事务」后未识别到「希尔伯特旅馆」入口", "hotel_nav_hotel_missing")
        self._hotel_click_box(hotel_box, label="玩法入口")

        deadline = time.time() + float(settings["wait_timeout"])
        while time.time() < deadline:
            snap = self._hotel_observe()
            if snap.kind != "unknown":
                self.log_info("已进入希尔伯特旅馆页面（%s）" % snap.kind)
                return
            quick = self._hotel_find_box(snap.boxes, "快速移动", exact=False)
            if quick is not None:
                self._hotel_click_box(quick, label="地图按钮")
                self._safe_sleep(NAV_CLICK_SETTLE_SEC)
                self.log_info("已点「快速移动」，落到沙漏附近后继续靠近")
                return
            if self._hotel_find_box(snap.boxes, "前往", exact=False) is not None or \
                    self._hotel_find_box(snap.boxes, "追踪", exact=False) is not None:
                self._fail_with_evidence(
                    "希尔伯特旅馆地图未识别到「快速移动」，只看到「前往/追踪」；"
                    "传送点解锁/自动跑图未实机取证，未发送点击", "hotel_nav_quick_move_missing")
            self._safe_sleep(0.6)
        self._fail_with_evidence(
            "点击「希尔伯特旅馆」后未识别到「快速移动」或旅馆页面", "hotel_nav_failed")

    # ---------------- 靠近沙漏 / 交互提示 ----------------

    def _hotel_prompt_box(self, boxes, text):
        """找「F 键帽 + 文案」交互提示（整词，F 在左同一行）或合并框「F文案」。"""

        wanted = hotel_rules.normalize_text(text)
        if not wanted:
            return None
        width, height = self._hotel_frame_size()
        merged_candidates = []
        separate_candidates = []
        key_boxes = []
        for box in boxes or ():
            name = hotel_rules.normalize_text(self._hotel_box_text(box))
            lowered = name.lower()
            if lowered == "f":
                key_boxes.append(box)
                continue
            if name == wanted:
                cx, cy = self._hotel_box_center(box)
                if cy >= 0.30 * height and cx >= 0.30 * width:
                    separate_candidates.append(box)
                continue
            if lowered == "f" + wanted.lower():
                cx, cy = self._hotel_box_center(box)
                if cy >= 0.30 * height:
                    merged_candidates.append(box)
        if merged_candidates:
            return merged_candidates[0]
        for candidate in separate_candidates:
            cx, cy = self._hotel_box_center(candidate)
            for key in key_boxes:
                kx, ky = self._hotel_box_center(key)
                gap = candidate.x - (key.x + key.width)
                if abs(ky - cy) <= 0.05 * height and 0 <= gap <= 0.15 * width:
                    return candidate
        return None

    def _hotel_approach_once(self, snap, settings):
        """靠近沙漏：出现「F 开启战斗」提示就处理，否则按步长 W 前进。"""

        prompt = self._hotel_prompt_box(snap.boxes, hotel_rules.START_PROMPT_TEXT)
        if prompt is not None:
            self._hotel_handle_combat_prompt(snap)
            return
        self._hotel_combat_reset_prompt()
        if self._hotel_approach_left <= 0:
            self._fail_with_evidence(
                "前进 %d 步仍未识别到「F 开启战斗」交互提示，靠近沙漏失败，交还手动"
                % int(settings["approach_max_steps"]), "hotel_approach_failed")
        self._hotel_approach_left -= 1
        self._hotel_step_key("w", settings["approach_step"])

    def _hotel_combat_reset_prompt(self):
        self._hotel_combat_f_pending = False
        self._hotel_combat_f_retries = 0

    # ---------------- 页面处理：覆盖层 / 入口 / 选卡 ----------------

    def _hotel_dismiss_notice(self, snap):
        for hint in hotel_rules.CLOSE_HINT_TEXTS:
            box = self._hotel_find_box(snap.boxes, hint, exact=False)
            if box is not None:
                self.log_info("识别到「%s」覆盖层提示，点击提示关闭" % hint)
                self._hotel_click_box(box, label="关闭提示")
                return
        for title in hotel_rules.GIFT_TITLES:
            box = self._hotel_find_box(snap.boxes, title, exact=False)
            if box is not None:
                self._fail_with_evidence(
                    "识别到「%s」提示但没有可定位的关闭文案（未猜空白坐标），交还手动"
                    % self._hotel_box_text(box), "hotel_notice_no_close_hint")
        self._fail_with_evidence(
            "识别到覆盖层页面但未找到关闭提示文案，未点击", "hotel_notice_unrecognized")

    def _hotel_handle_entry(self, snap, settings):
        is_post_combat_renew = False
        if self._hotel_entry_clicked:
            can_renew = (
                bool(getattr(self, "_hotel_awaiting_post_combat", False))
                and bool(settings.get("allow_post_combat_renew", False))
                and int(getattr(self, "_hotel_renew_count", 0)) < int(settings.get("max_post_combat_renews", 0))
                and "续订客房" in hotel_rules.entry_choices(snap.texts)
            )
            if not can_renew:
                self._fail_with_evidence(
                    "本轮已点击过一次「登记入住/续订客房」，页面仍停在入口，不重复入住，交还手动",
                    "hotel_entry_stuck")
            is_post_combat_renew = True
            choice, reason = "续订客房", ""
            self.log_info(
                "战后回到入口页且允许续订（第 %d/%d 次），精确选择「续订客房」"
                % (int(getattr(self, "_hotel_renew_count", 0)) + 1,
                   int(settings.get("max_post_combat_renews", 0))))
        else:
            choice, reason = hotel_rules.decide_entry(
                snap.texts, settings["entry_preference"])
        if choice is None:
            self._fail_with_evidence(
                "希尔伯特旅馆入口无法确定：%s" % reason, "hotel_entry_ambiguous")
        if settings["level"] and not hotel_rules.level_choice_valid(snap.texts, settings["level"]):
            self._fail_with_evidence(
                "入口页未核对到所选关卡「%s」，未点击入住" % settings["level"],
                "hotel_level_mismatch")
        if settings["difficulty"] and not hotel_rules.difficulty_choice_valid(
                snap.texts, settings["difficulty"]):
            self._fail_with_evidence(
                "入口页未核对到所选难度「%s」，未点击入住" % settings["difficulty"],
                "hotel_difficulty_mismatch")
        if settings["incentive_enabled"] and settings["incentive_drops"]:
            if not hotel_rules.incentive_selection_ok(snap.texts, settings["incentive_drops"]):
                self._fail_with_evidence(
                    "指定掉落 %s 未在入口页同时核对到两项与 2/2，未点击入住"
                    % ("+".join(settings["incentive_drops"])), "hotel_drops_unverified")
        team_raw = self.config.get("Hotel Team", "keep")
        team_option = settings.get("team_option_text", self.config.get("Hotel Team Option Text", ""))
        recommended_text = settings.get(
            "recommended_team_text", self.config.get("Hotel Recommended Team Text", ""))
        team_action, team_reason = hotel_rules.team_decision(
            team_raw, snap.texts, option_text=team_option, recommended_text=recommended_text)
        if team_action is None:
            self._fail_with_evidence(
                "队伍配置核对失败：%s；未点击入住" % team_reason, "hotel_team_unverified")
        entry_box = self._hotel_find_box(snap.boxes, choice, exact=True)
        if entry_box is None:
            self._fail_with_evidence(
                "入口页判定可点「%s」但未找到对应整词 OCR 框，未点击" % choice,
                "hotel_entry_box_missing")
        if team_action == "recommended" and not is_post_combat_renew:
            rec_label = recommended_text or team_option
            rec_box = self._hotel_find_box(snap.boxes, rec_label, exact=False)
            if rec_box is None:
                self._fail_with_evidence(
                    "未定位到推荐编队按钮「%s」的 OCR 框，未点击" % rec_label,
                    "hotel_team_box_missing")
            self.log_info("点击推荐编队「%s」（选中态回执未实机取证）" % rec_label)
            self._ensure_foreground()
            self.click(rec_box, after_sleep=1.0)
            expected_members = tuple(settings.get("recommended_roster") or ())
            if expected_members:
                after_team = self._hotel_observe()
                if not hotel_rules.recommended_team_ready(after_team.texts, expected_members):
                    self._fail_with_evidence(
                        "点击推荐编队后未核对到预期成员（%s），拒绝入住"
                        % ",".join(expected_members), "hotel_team_unverified")
                snap = after_team
                entry_box = self._hotel_find_box(snap.boxes, choice, exact=True)
                if entry_box is None:
                    self._fail_with_evidence(
                        "推荐编队后未重新定位到入口「%s」整词 OCR 框，未点击" % choice,
                        "hotel_entry_box_missing")
        elif team_action == "select" and not is_post_combat_renew:
            option_text = str(team_option or "")
            option_box = self._hotel_find_box(snap.boxes, option_text, exact=False)
            if option_box is None:
                self._fail_with_evidence(
                    "未定位到队伍选项「%s」的 OCR 框，未点击" % option_text, "hotel_team_box_missing")
            self.log_info("点击指定队伍选项「%s」（选中态回执未实机取证）" % option_text)
            self._ensure_foreground()
            self.click(option_box, after_sleep=1.0)
        self._assert_claim_journal_clear()
        action_id = "renew_hotel" if is_post_combat_renew else "enter_hotel"
        cx, cy = self._hotel_box_center(entry_box)
        token = self._begin_claim(
            module_id="hotel",
            action_id=action_id,
            expected_page="希尔伯特旅馆入口",
            target_key="%s@%d,%d" % (choice, round(cx), round(cy)),
            expected_effect="点击「%s」后离开入口页并进入旅馆房间/出现开启战斗" % choice,
        )
        try:
            self._hotel_click_box(entry_box, label="旅馆入口", settle=NAV_CLICK_SETTLE_SEC)
        except Exception:
            self._mark_claim_uncertain(token, "点击「%s」过程中抛出异常，结果未知" % choice)
            raise
        self._hotel_entry_clicked = True
        if is_post_combat_renew:
            self._hotel_renew_count = int(getattr(self, "_hotel_renew_count", 0)) + 1
            self._hotel_card_rounds = 0
            self._hotel_clear_post_combat_wait()
        deadline = time.time() + float(settings["wait_timeout"])
        while time.time() < deadline:
            self._hotel_check_deadline("等待进入旅馆")
            next_snap = self._hotel_observe()
            if next_snap.kind != "entry" and next_snap.kind != "unknown":
                self._confirm_claim(
                    token, "点击「%s」后识别到页面「%s」" % (choice, next_snap.kind))
                self.log_info("已点击「%s」，进入页面「%s」" % (choice, next_snap.kind))
                return
            self._safe_sleep(PAGE_POLL_SEC)
        self._mark_claim_uncertain(
            token, "点击「%s」后 %ss 内页面未离开入口页" % (choice, settings["wait_timeout"]))
        self._fail_with_evidence(
            "点击「%s」后未确认进入旅馆房间（仍停在入口页/未知页），不重复点击"
            % choice, "hotel_entry_unconfirmed")

    def _hotel_pick_card_target(self, snap, settings, title):
        strategy = settings.get("card_strategy", hotel_rules.DEFAULT_CARD_STRATEGY)
        if strategy == "middle":
            px, py = settings["card_point"]
            box = self.box_of_screen(
                px - 0.005, py - 0.005, width=0.01, height=0.01, name="hotel_card_middle")
            return box, 1, "middle (%.4f, %.4f)" % (px, py)
        width, height = self._hotel_frame_size()
        columns = hotel_rules.partition_card_columns(
            snap.boxes, width, frame_height=height)
        roster_names = self._hotel_active_roster_names(settings) if strategy == "roster" else ()
        chosen, candidates, reason = hotel_rules.select_card_column(
            columns,
            strategy=strategy,
            preferred=settings.get("card_preferred", ()),
            blocked=settings.get("card_blocked", ()),
            roster_names=roster_names,
            category=title,
            combat_count=int(getattr(self, "_hotel_combat_count", 0)),
            fallback_middle=bool(settings.get("card_fallback_middle", False)),
        )
        score_summary = " / ".join(
            "槽%d:%d分" % (c.slot_index, c.score) for c in candidates)
        if chosen is None:
            self._fail_with_evidence(
                "选卡策略 %s 无法确定卡片（%s；%s），拒绝盲点"
                % (strategy, reason, score_summary), "hotel_card_choice_unverified")
        if reason:
            self.log_info("选卡策略 %s 提示：%s（%s）" % (strategy, reason, score_summary))
        slot_idx = int(chosen.slot_index)
        card_slots = settings.get("card_slots") or ()
        if len(card_slots) == 3:
            px, py = card_slots[slot_idx]
            target_box = self.box_of_screen(
                px - 0.005, py - 0.005, width=0.01, height=0.01,
                name="hotel_card_slot_%d" % slot_idx)
            desc = "slot=%d (%.4f, %.4f) %s" % (slot_idx, px, py, score_summary)
            return target_box, slot_idx, desc
        if chosen.boxes:
            target_box = chosen.boxes[0]
            cx, cy = self._hotel_box_center(target_box)
            desc = "slot=%d ocr_box@(%.0f,%.0f) %s" % (slot_idx, cx, cy, score_summary)
            return target_box, slot_idx, desc
        if slot_idx == 1:
            px, py = settings["card_point"]
            target_box = self.box_of_screen(
                px - 0.005, py - 0.005, width=0.01, height=0.01, name="hotel_card_middle")
            desc = "slot=1 fallback_point (%.4f, %.4f) %s" % (px, py, score_summary)
            return target_box, slot_idx, desc
        self._fail_with_evidence(
            "选卡命中槽位 %d 但未配置 Hotel Card Slots 且该列无 OCR 框，拒绝猜坐标" % slot_idx,
            "hotel_card_box_missing")

    def _hotel_handle_cards(self, snap, settings):
        rounds = self._hotel_card_rounds
        if not hotel_rules.card_rounds_open(rounds, hotel_rules.MAX_CARD_ROUNDS):
            self._fail_with_evidence(
                "选卡已确认 %d 次（上限 %d）后仍停在选卡页，停止且不再点击，交还手动"
                % (rounds, hotel_rules.MAX_CARD_ROUNDS), "hotel_cards_exhausted")
        title = hotel_rules.card_page_title(snap.texts)
        if not title:
            self._fail_with_evidence(
                "选卡页未识别到「纪念品选择/催化剂选择/礼宾卡选择」标题整词",
                "hotel_card_title_missing")
        card_box, slot_idx, desc = self._hotel_pick_card_target(snap, settings, title)
        self.log_info(
            "选卡第 %d/%d 次（%s，策略=%s）：点击槽位 %d（%s）"
            % (rounds + 1, hotel_rules.MAX_CARD_ROUNDS, title,
               settings.get("card_strategy", "middle"), slot_idx, desc))
        self._ensure_foreground()
        self.click(card_box, after_sleep=0)
        self._safe_sleep(float(settings["card_pick_delay"]))
        fresh = self._hotel_observe()
        if fresh.kind != "cards":
            self.log_info("选卡点击后页面变为「%s」，不再按 F" % fresh.kind)
            return
        self._hotel_press_f(settle=0)
        self._safe_sleep(float(settings["card_confirm_wait"]))
        self._hotel_card_rounds += 1
        self._hotel_card_confirms = int(getattr(self, "_hotel_card_confirms", 0)) + 1
        self.log_info(
            "选卡第 %d/%d 次已按 F 确认（点击→%.2fs→F；确认后等待 %.2fs）"
            % (self._hotel_card_rounds, hotel_rules.MAX_CARD_ROUNDS,
               float(settings["card_pick_delay"]), float(settings["card_confirm_wait"])))

    # ---------------- 页面处理：过门 / 战斗 ----------------

    def _hotel_walk_door(self, settings):
        max_steps = int(settings["door_max_steps"])
        max_retries = int(settings["door_max_retries"])
        reacquire_limit = int(settings.get("door_reacquire_turns", DEFAULT_DOOR_REACQUIRE_TURNS))
        for retry_index in range(0, max_retries + 1):
            steps = 0
            prev_error = None
            recent_turns = []
            last_side = None
            reacquire_used = 0
            while steps < max_steps:
                self._hotel_check_deadline("过门对齐")
                snap = self._hotel_observe()
                if snap.kind != "doors":
                    if snap.kind in ("cards", "combat", "entry", "checkout",
                                     "result", "incentive", "notice"):
                        if retry_index == 0 and steps == 0:
                            return
                        self._hotel_doors_passed += 1
                        self.log_info("过门后进入页面「%s」" % snap.kind)
                        return
                    if snap.kind == "manual":
                        return
                    # 门标因漂移短暂出画时，按上次方向有界重捕获
                    if last_side is not None and reacquire_used < reacquire_limit:
                        reacquire_used += 1
                        turn_px = max(
                            hotel_rules.DOOR_MIN_TURN_PIXELS,
                            int(round(int(settings["door_turn_pixels"]) * 0.5)),
                        )
                        self.log_info(
                            "门标短暂出画，朝「%s」重捕获（%d/%d，%dpx）"
                            % (last_side, reacquire_used, reacquire_limit, turn_px))
                        self._hotel_turn(last_side, settings, pixels=turn_px)
                        recent_turns.append(last_side)
                        steps += 1
                        continue
                    # unknown/过场且无法重捕获：交给主循环等待
                    return
                reacquire_used = 0
                caption_boxes = [
                    box for box in snap.boxes
                    if hotel_rules.door_caption_kind(self._hotel_box_text(box)) is not None
                ]
                choice, reason = hotel_rules.choose_door(
                    [self._hotel_box_text(box) for box in caption_boxes])
                if choice is None:
                    self._fail_with_evidence(
                        "选门页门标判定失败：%s；未过门" % reason, "hotel_door_choice_missing")
                target = None
                for box in caption_boxes:
                    if hotel_rules.door_caption_kind(self._hotel_box_text(box)) == choice:
                        target = box
                        break
                if target is None:
                    self._fail_with_evidence(
                        "未定位到优先门标「%s」的 OCR 框，未过门" % choice,
                        "hotel_door_box_missing")
                width, _ = self._hotel_frame_size()
                cx, _ = self._hotel_box_center(target)
                action, dx, err_ratio, damped = hotel_rules.door_alignment_plan(
                    cx, width, settings["door_turn_pixels"],
                    prev_error_ratio=prev_error,
                    recent_turns=recent_turns,
                )
                prev_error = err_ratio
                if action == "forward":
                    self._hotel_step_key("w", settings["door_step"])
                elif action in ("turn_left", "turn_right"):
                    direction = "left" if action == "turn_left" else "right"
                    last_side = direction
                    recent_turns.append(direction)
                    if damped:
                        self.log_info(
                            "检测到门漂移震荡/过冲，阻尼微调转向 %s %dpx" % (direction, abs(dx)))
                    self._hotel_turn(direction, settings, pixels=abs(dx))
                else:
                    self._fail_with_evidence(
                        "门标位置无法换算转向（目标 x=%s）" % cx, "hotel_door_approach_unknown")
                steps += 1
            if retry_index >= max_retries:
                self._fail_with_evidence(
                    "过门持续受阻：单次 %d 步 × 共重试 %d 次后仍未过门，交还手动"
                    % (max_steps, max_retries), "hotel_door_blocked")
            recovery = hotel_rules.recovery_steps(retry_index)
            self.log_info(
                "过门受阻，执行后退+侧移恢复（第 %d/%d 次重试）: %s"
                % (retry_index + 1, max_retries, "/".join(recovery)))
            for key in recovery:
                self._hotel_step_key(key, settings["door_step"])

    def _hotel_handle_post_combat_no_door(self, snap, settings):
        """战后未见到门标/选卡/退房时的处理：等待 → 转镜头寻门/寻退房/续订入口。"""

        now = time.time()
        if getattr(self, "_hotel_no_door_since", None) is None:
            self._hotel_no_door_since = now
        elapsed = now - float(self._hotel_no_door_since)
        end_kind, _ = hotel_rules.classify_end_marker(
            snap.texts, reward_texts=settings.get("final_reward_texts", ()))
        if end_kind in ("checkout", "result"):
            self._hotel_clear_post_combat_wait()
            return "checkout"
        if end_kind == "reward":
            self._hotel_clear_post_combat_wait()
            self._hotel_handle_final_reward(snap, settings)
            return "reward"
        has_renew = "续订客房" in hotel_rules.entry_choices(snap.texts)
        scan_limit = int(settings.get("checkout_scan_max_turns", DEFAULT_CHECKOUT_SCAN_MAX_TURNS))
        scans_used = int(getattr(self, "_hotel_post_combat_scans", 0))
        decision = hotel_rules.post_combat_decision(
            elapsed_no_door=elapsed,
            no_door_timeout=settings.get("no_door_timeout", DEFAULT_NO_DOOR_TIMEOUT),
            has_renew_entry=has_renew,
            allow_renew=bool(settings.get("allow_post_combat_renew", False)),
            renew_count=int(getattr(self, "_hotel_renew_count", 0)),
            max_renews=int(settings.get("max_post_combat_renews", DEFAULT_MAX_POST_COMBAT_RENEWS)),
            has_checkout=False,
            scan_exhausted=scans_used >= scan_limit,
        )
        if decision == "wait":
            self._safe_sleep(PAGE_POLL_SEC)
            return "wait"
        if decision == "renew":
            self._hotel_handle_entry(snap, settings)
            return "renew"
        if decision == "stop_no_renew":
            self._fail_with_evidence(
                "战后回到入口页识别到「续订客房」，但未启用自动续订或已达续订上限，交还手动",
                "hotel_post_combat_renew_stopped")
        if decision == "scan":
            self._hotel_post_combat_scans = scans_used + 1
            self.log_info(
                "战后 %.1fs 未见门标/退房，转镜头扫描（%d/%d）"
                % (elapsed, self._hotel_post_combat_scans, scan_limit))
            self._hotel_turn("right", settings)
            return "scan"
        self._fail_with_evidence(
            "战后超过 %.0fs 且扫描 %d 步仍未找到门标、退房离店或续订客房入口，交还手动"
            % (float(settings.get("no_door_timeout", DEFAULT_NO_DOOR_TIMEOUT)), scans_used),
            "hotel_no_door_after_combat")

    def _hotel_handle_combat_prompt(self, snap):
        prompt = self._hotel_prompt_box(snap.boxes, hotel_rules.START_PROMPT_TEXT)
        if prompt is None:
            self._hotel_combat_reset_prompt()
            return False
        if self._hotel_combat_f_pending:
            if self._hotel_combat_f_retries >= 1:
                self._fail_with_evidence(
                    "按 F 开启战斗后仍识别到同一「F 开启战斗」提示（已补按 1 次），"
                    "战斗未开始/未结束，交还手动", "hotel_combat_prompt_stuck")
            self._hotel_combat_f_retries += 1
            self.log_info(
                "仍识别到「F 开启战斗」提示，补按一次 F（重试 %d/1）"
                % self._hotel_combat_f_retries)
        else:
            self.log_info("识别到「F 开启战斗」交互提示，按 F 开启战斗")
        self._hotel_press_f(settle=1.0)
        self._hotel_combat_f_pending = True
        self._hotel_combat_count += 1
        self._hotel_fight()
        self._hotel_awaiting_post_combat = True
        self._hotel_no_door_since = time.time()
        self._hotel_post_combat_scans = 0
        return True

    def _hotel_fight(self):
        """启动/等待一场旅馆战斗：复用 BaseCombatTask.run_combat_round 或注入回调。"""

        runner = getattr(self, "_hotel_combat_runner", None)
        if callable(runner):
            result = runner()
            self.log_info("旅馆战斗回调返回: %r" % (result,))
            return result
        run_round = getattr(self, "run_combat_round", None)
        if callable(run_round):
            max_seconds = self._cfg_float("Hotel Combat Max Seconds", DEFAULT_COMBAT_MAX_SECONDS)
            self.log_info(
                "调用 BaseCombatTask.run_combat_round(max_seconds=%s)；"
                "化解/闪避由 run_combat_round 内 poll_flash 按红黄闪光处理" % max_seconds)
            return run_round(max_seconds=max_seconds)
        self._fail_with_evidence(
            "当前宿主未继承 BaseCombatTask 且未注入 _hotel_combat_runner，无法自动战斗",
            "hotel_combat_unavailable")

    # ---------------- 页面处理：住宿激励 ----------------

    def _hotel_read_incentive_balance(self):
        reader = getattr(self, "_hotel_balance_reader", None)
        if callable(reader):
            return reader()
        return None

    def _hotel_handle_incentive(self, snap, settings):
        if not settings["incentive_enabled"]:
            self._fail_with_evidence(
                "识别到住宿激励页面，但「Hotel Claim Incentive=False」未启用领取，"
                "未点击并交还手动", "hotel_incentive_disabled")
        budget_left = int(settings["incentive_budget"]) - int(self._hotel_incentive_spent)
        balance = self._hotel_read_incentive_balance()
        action, multiplier, reason = hotel_rules.incentive_decision(
            budget_left, balance, settings["incentive_priority_double"])
        if action != "claim":
            self._fail_with_evidence(
                "住宿激励判定为 %s（%s），未点击领取，交还手动" % (action, reason),
                "hotel_incentive_skipped")
        claim_text = settings["incentive_claim_text"]
        receipt_text = settings["incentive_receipt_text"]
        if not claim_text:
            self._fail_with_evidence(
                "未配置 Hotel Incentive Claim Text（住宿激励领取按钮文案未实机取证），未点击",
                "hotel_incentive_text_missing")
        if not receipt_text:
            self._fail_with_evidence(
                "未配置 Hotel Incentive Receipt Text（住宿激励回执文案未实机取证），未点击",
                "hotel_incentive_text_missing")
        claim_box = self._hotel_find_box(snap.boxes, claim_text, exact=True)
        if claim_box is None:
            claim_box = self._hotel_find_box(snap.boxes, claim_text, exact=False)
        if claim_box is None:
            self._fail_with_evidence(
                "住宿激励页未找到领取按钮「%s」的 OCR 框，未点击" % claim_text,
                "hotel_incentive_box_missing")
        cost = hotel_rules.incentive_cost(multiplier)
        budget_after = hotel_rules.incentive_budget_after(budget_left, multiplier)
        if cost is None or budget_after is None:
            self._fail_with_evidence(
                "住宿激励预算/倍率组合非法：预算剩 %d、倍率 x%s" % (budget_left, multiplier),
                "hotel_incentive_budget_invalid")
        self._assert_claim_journal_clear()
        cx, cy = self._hotel_box_center(claim_box)
        token = self._begin_claim(
            module_id="hotel",
            action_id="claim_incentive",
            expected_page="希尔伯特旅馆住宿激励",
            target_key="%s@%d,%d" % (claim_text, round(cx), round(cy)),
            expected_effect=(
                "点击住宿激励 x%d 领取后出现回执文案「%s」并扣 %d 点预算"
                % (multiplier, receipt_text, cost)),
        )
        try:
            self._ensure_foreground()
            self.click(claim_box, after_sleep=1.0)
        except Exception:
            self._mark_claim_uncertain(
                token, "点击住宿激励领取按钮过程中抛出异常，结果未知")
            raise
        # 参考口径：发出领取操作后立即计入本局预算，未确认结果不重试
        self._hotel_incentive_spent += int(cost)
        deadline = time.time() + float(settings["wait_timeout"])
        while True:
            after = self._hotel_observe()
            if hotel_rules.incentive_receipt_ok(after.texts, receipt_text):
                self._confirm_claim(
                    token, "识别到住宿激励回执文案「%s」" % receipt_text)
                self._hotel_incentive_claims += 1
                self.log_info(
                    "住宿激励 x%d 回执核验通过，消耗 %d 点，预算剩余 %d 点"
                    % (multiplier, cost, budget_after))
                return
            if time.time() >= deadline:
                break
            self._safe_sleep(PAGE_POLL_SEC)
        self._mark_claim_uncertain(
            token, "点击住宿激励领取后未识别到回执文案「%s」" % receipt_text)
        self._fail_with_evidence(
            "住宿激励点击后未识别到回执「%s」，保留待核验记录，不重复点击"
            % receipt_text, "hotel_incentive_unverified")

    # ---------------- 页面处理：手动交接 / 退房回主世界 ----------------

    def _hotel_manual_handover(self, snap, prefix):
        # 不把原始 OCR 文本拼进异常（隐私；_fail_with_evidence 会脱敏写 OCR 取证）
        self._fail_with_evidence(
            "%s，已停下交还手动（未发送点击/按键）" % prefix,
            "hotel_manual_handover")

    def _hotel_handle_final_reward(self, snap, settings):
        """终局奖励交互（仅在 Hotel Final Reward Texts 显式配置时触发，接 ActionJournal）。"""

        reward_texts = tuple(settings.get("final_reward_texts") or ())
        kind, matched = hotel_rules.classify_end_marker(snap.texts, reward_texts=reward_texts)
        if kind != "reward" or not matched:
            return False
        prompt_box = self._hotel_prompt_box(snap.boxes, matched)
        if prompt_box is None:
            prompt_box = self._hotel_find_box(snap.boxes, matched, exact=False)
        if prompt_box is None:
            self._fail_with_evidence(
                "识别到终局奖励文案「%s」但未定位到交互框，未按 F" % matched,
                "hotel_final_reward_box_missing")
        self._assert_claim_journal_clear()
        token = self._begin_claim(
            module_id="hotel",
            action_id="claim_final_reward",
            expected_page="希尔伯特旅馆终局奖励",
            target_key="%s@F" % matched,
            expected_effect="按 F 交互终局奖励「%s」后出现覆盖层/退房/结算页面" % matched,
        )
        try:
            self._hotel_press_f(settle=NAV_CLICK_SETTLE_SEC)
        except Exception:
            self._mark_claim_uncertain(token, "按 F 交互终局奖励「%s」时抛出异常" % matched)
            raise
        deadline = time.time() + float(settings["wait_timeout"])
        while time.time() < deadline:
            self._hotel_check_deadline("确认终局奖励")
            after = self._hotel_observe()
            end_kind, _ = hotel_rules.classify_end_marker(after.texts, reward_texts=())
            if after.kind == "notice" or end_kind in ("checkout", "result", "incentive"):
                self._confirm_claim(
                    token, "终局奖励「%s」交互后识别到页面「%s/%s」" % (matched, after.kind, end_kind))
                self._hotel_final_reward_claims = int(
                    getattr(self, "_hotel_final_reward_claims", 0)) + 1
                if after.kind == "notice":
                    self._hotel_dismiss_notice(after)
                return True
            self._safe_sleep(PAGE_POLL_SEC)
        self._mark_claim_uncertain(
            token, "终局奖励「%s」按 F 后未确认回执或进入退房/结算页" % matched)
        self._fail_with_evidence(
            "终局奖励「%s」按 F 后未确认变化，保留待核验记录，不重复按键" % matched,
            "hotel_final_reward_unverified")

    def _hotel_seek_checkout_or_reward(self, settings):
        """终局房间内寻找退房离店/已配置终局奖励标记，并比例对齐靠近。"""

        max_turns = int(settings.get("checkout_scan_max_turns", DEFAULT_CHECKOUT_SCAN_MAX_TURNS))
        max_walks = int(settings.get("checkout_max_walk_steps", DEFAULT_CHECKOUT_MAX_WALK_STEPS))
        reward_texts = tuple(settings.get("final_reward_texts") or ())
        turns_used = 0
        walks_used = 0
        prev_error = None
        recent_turns = []
        while True:
            self._hotel_check_deadline("终局奖励/退房寻路")
            if self._hotel_on_main_world():
                return None
            snap = self._hotel_observe()
            if snap.kind == "notice":
                self._hotel_dismiss_notice(snap)
                continue
            if snap.kind == "incentive":
                self._hotel_handle_incentive(snap, settings)
                continue
            end_kind, matched = hotel_rules.classify_end_marker(
                snap.texts, reward_texts=reward_texts)
            if end_kind == "result":
                return snap
            if end_kind == "checkout":
                prompt = self._hotel_prompt_box(snap.boxes, hotel_rules.CHECKOUT_TEXT)
                if prompt is not None:
                    return snap
                target = self._hotel_find_box(snap.boxes, hotel_rules.CHECKOUT_TEXT, exact=False)
                if target is None or walks_used >= max_walks:
                    return snap
                width, _ = self._hotel_frame_size()
                cx, _ = self._hotel_box_center(target)
                action, dx, err_ratio, _ = hotel_rules.door_alignment_plan(
                    cx, width, settings["door_turn_pixels"],
                    prev_error_ratio=prev_error, recent_turns=recent_turns)
                prev_error = err_ratio
                if action == "forward":
                    self._hotel_step_key("w", settings["approach_step"])
                    walks_used += 1
                elif action in ("turn_left", "turn_right"):
                    direction = "left" if action == "turn_left" else "right"
                    recent_turns.append(direction)
                    self._hotel_turn(direction, settings, pixels=abs(dx))
                continue
            if end_kind == "reward" and matched:
                prompt = self._hotel_prompt_box(snap.boxes, matched)
                if prompt is not None:
                    self._hotel_handle_final_reward(snap, settings)
                    continue
                target = self._hotel_find_box(snap.boxes, matched, exact=False)
                if target is not None and walks_used < max_walks:
                    width, _ = self._hotel_frame_size()
                    cx, _ = self._hotel_box_center(target)
                    action, dx, err_ratio, _ = hotel_rules.door_alignment_plan(
                        cx, width, settings["door_turn_pixels"],
                        prev_error_ratio=prev_error, recent_turns=recent_turns)
                    prev_error = err_ratio
                    if action == "forward":
                        self._hotel_step_key("w", settings["approach_step"])
                        walks_used += 1
                    elif action in ("turn_left", "turn_right"):
                        direction = "left" if action == "turn_left" else "right"
                        recent_turns.append(direction)
                        self._hotel_turn(direction, settings, pixels=abs(dx))
                    continue
            if turns_used >= max_turns:
                self._fail_with_evidence(
                    "终局寻路转镜头 %d 步、前进 %d 步后仍未找到退房离店或已配置奖励提示，交还手动"
                    % (turns_used, walks_used), "hotel_checkout_not_found")
            turns_used += 1
            self.log_info("终局未见退房/奖励标记，转镜头寻找（%d/%d）" % (turns_used, max_turns))
            self._hotel_turn("right", settings)

    def _hotel_checkout(self, settings, initial_snap=None):
        """通关后：识别「退房离店」按 F → 结算页「退出」→ 确认回到主世界。"""

        token = None
        f_pressed = False
        exit_clicked = False
        deadline = time.time() + float(settings["exit_timeout"])
        snap = initial_snap
        if snap is None and not self._hotel_on_main_world():
            snap = self._hotel_seek_checkout_or_reward(settings)
        while True:
            self._hotel_check_deadline("退房回主世界")
            if self._hotel_on_main_world():
                if token is not None:
                    self._confirm_claim(token, "退房离店/退出后确认回到主世界")
                self.log_info("希尔伯特旅馆：已退房并确认回到主世界")
                return "已退房并返回主世界"
            if snap is None:
                snap = self._hotel_observe()
            if snap.kind == "notice":
                self._hotel_dismiss_notice(snap)
                snap = None
                continue
            if hotel_rules.result_page_ready(snap.texts):
                if exit_clicked:
                    if token is not None:
                        self._mark_claim_uncertain(
                            token, "点击结算页「退出」后仍停在结算页")
                    self._fail_with_evidence(
                        "已点击结算页「退出」但页面仍未离开，不重复点击，交还手动",
                        "hotel_exit_stuck")
                exit_box = self._hotel_find_box(snap.boxes, hotel_rules.EXIT_TEXT, exact=True)
                if exit_box is None:
                    self._fail_with_evidence(
                        "结算页同时识别到「退出/重新挑战」但未定位到「退出」整词 OCR 框，未点击",
                        "hotel_exit_box_missing")
                if token is None:
                    self._assert_claim_journal_clear()
                    cx, cy = self._hotel_box_center(exit_box)
                    token = self._begin_claim(
                        module_id="hotel",
                        action_id="checkout_exit",
                        expected_page="希尔伯特旅馆结算页",
                        target_key="退出@%d,%d" % (round(cx), round(cy)),
                        expected_effect="点击结算页「退出」后回到主世界",
                    )
                try:
                    self._hotel_click_box(exit_box, label="结算页退出按钮", settle=NAV_CLICK_SETTLE_SEC)
                except Exception:
                    self._mark_claim_uncertain(
                        token, "点击结算页「退出」过程中抛出异常，结果未知")
                    raise
                exit_clicked = True
                snap = None
                continue
            if any(hotel_rules.CHECKOUT_TEXT in hotel_rules.normalize_text(
                    self._hotel_box_text(box)) for box in snap.boxes):
                if not f_pressed:
                    if token is None:
                        self._assert_claim_journal_clear()
                        token = self._begin_claim(
                            module_id="hotel",
                            action_id="checkout_exit",
                            expected_page="希尔伯特旅馆退房提示",
                            target_key="退房离店@F",
                            expected_effect="按 F「退房离店」后到结算页「退出」并回到主世界",
                        )
                    self.log_info("识别到「%s」提示，按 F 退房" % hotel_rules.CHECKOUT_TEXT)
                    try:
                        self._hotel_press_f(settle=NAV_CLICK_SETTLE_SEC)
                    except Exception:
                        self._mark_claim_uncertain(
                            token, "按 F「退房离店」过程中抛出异常，结果未知")
                        raise
                    f_pressed = True
                    snap = None
                    continue
            if time.time() >= deadline:
                break
            self._safe_sleep(PAGE_POLL_SEC)
            snap = None
        if token is not None:
            self._mark_claim_uncertain(
                token, "退房离店/退出后 %ss 内未确认回到主世界" % settings["exit_timeout"])
        self._fail_with_evidence(
            "退房离店/退出后未确认回到主世界（主世界 HUD 未全部命中），交还手动",
            "hotel_exit_timeout")


class HilbertHotelFlowTask(HotelFlowMixin, BaseCombatTask):
    """希尔伯特旅馆独立任务壳（默认关闭、任务页隐藏；未实机验证）。"""

    evidence = EvidenceLevel.PLANNED

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="希尔伯特旅馆",
            description="旅馆战斗/选卡/过门流程",
            icon="hotel",
            group="活动",
        )
        self.default_config.update({
            HOTEL_ENABLE_KEY: False,
            "关卡": HOTEL_KEEP_LABEL,
            "难度": HOTEL_KEEP_LABEL,
            "选卡策略": "固定选中间",
            "自动领取住宿激励": False,
            "激励预算": DEFAULT_INCENTIVE_BUDGET,
            "优先双倍激励": True,
            "指定掉落": "",
        })
        self.config_description.update({
            HOTEL_ENABLE_KEY: "独立运行开关（未实机校准，默认关闭）",
            "关卡": "指定旅馆关卡，或沿用游戏当前选择",
            "难度": "指定难度 I-V，或沿用游戏当前选择",
            "选卡策略": "战后选卡策略（默认固定选中间卡片）",
            "自动领取住宿激励": "是否在通关后自动领取住宿激励（默认关闭）",
            "激励预算": "住宿激励预算点数（60=单倍，120=双倍）",
            "优先双倍激励": "余额与预算均够 120 点时优先领取双倍激励",
            "指定掉落": "可选：指定两种掉落名称（逗号分隔），入住前核对 2/2",
        })
        if not hasattr(self, "config_type") or self.config_type is None:
            self.config_type = {}
        self.config_type.update({
            "关卡": {"type": "drop_down", "options": [HOTEL_KEEP_LABEL, "辉煌岁月", "窃语与秘辛", "摩登时代"]},
            "难度": {"type": "drop_down", "options": [HOTEL_KEEP_LABEL, "I", "II", "III", "IV", "V"]},
            "选卡策略": {"type": "drop_down", "options": ["固定选中间", "按关键词选卡", "按阵容选卡"]},
            "自动领取住宿激励": {
                "sub_configs": {
                    True: ["激励预算", "优先双倍激励", "指定掉落"],
                },
            },
            "激励预算": {"min": 60, "max": 120, "step": 60},
        })
        self.visible = False

    def run(self):
        if not self._cfg_bool(HOTEL_ENABLE_KEY, False):
            self.log_info("希尔伯特旅馆未启用（%s=False），跳过" % HOTEL_ENABLE_KEY)
            return
        if not is_admin():
            raise TaskDisabledException(
                "白银之城的游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        with merged_task_config(self, hotel_config_to_runtime(self.config)):
            self._assert_claim_journal_clear()
            self._attach_game()
            self._ensure_main_world("希尔伯特旅馆", "hotel_not_main_world")
            summary = self._run_hilbert_hotel()
            self.log_info("希尔伯特旅馆结束：%s" % summary)
