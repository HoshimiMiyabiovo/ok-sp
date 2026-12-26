"""咖啡工坊（Coffee Workshop）自动化流程：导航 → 营业菜单 → 局内制作 → 结算 → 回大世界。

来源与证据：
- 局内识别核心（入口标题/开始制作按钮/step1~step4/目标-候选 SIFT 匹配/选中标记/step3 火候条/
  step4 牛奶打发箭头与色块/结算结束特征）移植自 MIT 许可的 Qian0318/sp-auto-coffee，
  放在 `third_party/spcoffee/`（LICENSE/README/NOTICE 保留；config.json 与 assets/signatures 原样复用）。
  所有坐标/阈值/模板都来自该 config.json（基准 2730x1536），不猜新坐标。
- 导航与结算页文案（ESC 菜单「城中动向」→「万能事务」→「咖啡工坊」→「快速移动」→
  「F 咖啡工坊」→ 营业菜单「日常营业/峰值营业/理论与实践/开始制作」→ 结算页
  「营业完成/经营评分/完成订单数量/点击空白处继续/领取奖励/跳过并退出/重新挑战/退出/已获得/
  营业失败」）参考公开说明与行为流程；**2026-12-24 已提权实机取证导航/F 提示/营业菜单页**
  （夹具 ok_templates/city_trends.png、universal_affairs.png、coffee_map.png、coffee_prompt.png、
  coffee_menu.png；spcoffee detect_entry 实测命中 103/75），**局内制作/评分/结算/领奖仍待实机验收**。
  只用 OCR 文案定位按钮（不写死猜测坐标），识别不清/多义/出现消费字样一律失败取证、不盲点。
- 输入全部经 GameTaskBase 的输入守卫：点击走 self.click / box_of_screen，按键走 self.send_key /
  send_key_down / send_key_up（Step3 按住 Space 时 try/finally 保证松开），不发裸 pynput。

主流程（`_run_coffee_workshop`，支持从导航/制作/评分/结算中途接手）：
1. 识别起始页面：大世界/ESC 菜单/城中动向/万能事务/工坊地图/F 提示/营业菜单/局内步骤/结算页；
2. 导航：主世界按 ESC → 点 OCR「城中动向」→「万能事务」→「咖啡工坊」→（地图）点 OCR「快速移动」
   → 等「F 咖啡工坊」交互提示（没出现时按 Coffee Approach Steps 小步按 W 靠近；0=不靠近）
   → 按 F 打开营业菜单；若已在店内/局内/结算页则直接接手；
3. 营业菜单：用 SIFT 入口识别核对标题与「开始制作」按钮，按 config.json 两张按钮模板区分日常/峰值，
   与 Coffee Mode 不一致时点 OCR 页签切换并复核；日常模式要求识别到「理论与实践」；点 OCR
   「开始制作」（OCR 缺失时回退上游 config.json 已校准的点击坐标）并等进入制作画面；
4. 局内制作（`_coffee_play_session`，移植上游状态机）：step1/step2 SIFT 匹配目标→点未选中的候选
   （坐标换算屏幕比例，候选点击框按上游 config.json 的 click 中心）→ 轮询右上选中标记点亮后按 Space；
   step1 记录整行订单图标（含行移除过渡的下一行提前匹配）；step3 按住 Space 看火候条填充到精确
   火候线附近松开；step4 箭头进入色块时按 Space 直到步骤特征消失；步骤切换/启动超时失败取证；
5. 结算处理（接手的进行中/结算页按 1 局计入最多局数；接手的待领奖页/已领奖页/失败页不重开新局）：
   评分页点 OCR「点击空白处继续」（缺失时按 Coffee Score Blank Point 比例点空白）→ 待领奖页：
   - `Claim Coffee Reward=False`（默认）：还有局数点「重新挑战」；最后一局按
     `Coffee Leave At Settlement`（默认 False = 点「跳过并退出」→ OCR 核对确认弹窗 → 回营业菜单/
     大世界；True = 停在结算页、直接结束）；
   - `Claim Coffee Reward=True`（offline/planned）：先过预算/余额门控（`Coffee Claim Budget`、
     `Coffee Claim Cost`、OCR 余额「N/300」），点「领取奖励」前写 ActionJournal，点后必须识别到
     已领奖结算页（营业完成/已获得/退出/重新挑战）才 confirm，否则 mark_uncertain 失败取证、不重试；
     已领奖页点「退出」回营业菜单再按预算/局数决定下一局；
   - 营业失败页（算一局、不领奖）：点「退出」回营业菜单；已领奖/失败页从结算接手时同样点「退出」；
6. 收尾：按 ESC 逐级退回并确认主世界 HUD 特征（停在结算页的 leave_at_settlement 分支除外）。

配置与接线现状：
- `CoffeeWorkshopFlowTask` 已注册在 `config.py:onetime_tasks`（`visible=False`），UI 面板精简为 6 个中文键
  （`启用咖啡工坊`、`营业模式`、`最多营业局数`、`结算处理`、`领奖行程预算`、`牛奶打发模式`），
  经 `tasks/ui_config.py::coffee_config_to_runtime` 映射到 `tasks/coffee_rules.py` 的完整内部英文键
  （含 `Coffee Mode` / `Coffee Claim Mode` / `Coffee Score Target` / `Coffee Milk Mode` /
  `Coffee Order Preread` / `Coffee Redo On Wrong` 等）；
- 已混入 `OneDragonTask`，由「实验性活动项目」多选框勾选「咖啡工坊」启用（默认不勾选），
  也供 `ActiveBoostFlowMixin` 补活跃回调调用。

待实机验收项：
- 日常/峰值页签切换与「理论与实践」末关校验（账号 2026-12-24 仅解锁第 1 关「入门指南」）；
- 局内制作（SIFT 步骤/候选/火候/牛奶打发在 1080p 缩放识别）、评分页空白点 (0.5,0.77)、
  跳过并退出确认弹窗、重新挑战、退出与领奖回执（预算/余额 OCR + ActionJournal）。
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import replace
from types import SimpleNamespace

import cv2
from ok import TaskDisabledException
from ok.util.process import is_admin

from tasks import coffee_rules as rules
from tasks.game_base import DEFAULT_MAIN_WORLD_FEATURES, GameTaskBase
from tasks.privacy import scrub_text
from tasks.task_ui import apply_task_ui
from tasks.ui_config import coffee_config_to_runtime, merged_task_config
from third_party.spcoffee.coffee_core import (
    BotError,
    CoffeeAnalyzer,
    ConfigError,
    default_config,
)

# 局内候选点击框大小（屏幕比例半宽/半高合计）；上游 config.json 的候选点击点是卡片中心。
POINT_BOX_SIZE = 0.008
# 上游 step1 行移除过渡的提前匹配窗口（CoffeeBot._run_session 常量）。
EARLY_STEP1_WINDOW_SECONDS = 2.0
# 返回大世界时 ESC 最多按几次（与邮箱/其他任务一致）
MAX_EXIT_ESCAPES = 4
# 靠近柜台时每次小步按 W 后的额外稳定等待（行为参考）
APPROACH_SETTLE_SECONDS = 0.2
# 黄区 HSV 检测默认区间（offline/planned，待实机校准）
YELLOW_BLOCK_H_MIN = 14
YELLOW_BLOCK_H_MAX = 48
YELLOW_BLOCK_S_MIN = 80
YELLOW_BLOCK_V_MIN = 150
YELLOW_BLOCK_MIN_HEIGHT = 10
# step4 箭头历史窗口长度（用于速度估计与延迟补偿）
ARROW_HISTORY_MAXLEN = 12


class CoffeeFlowMixin:
    """咖啡工坊子流程 mixin；宿主需提供 GameTaskBase 的公共工具与配置读取方法。"""

    # ---------------- 配置 / 识别器 ----------------

    def _coffee_settings(self):
        mode = rules.normalize_mode(self.config.get("Coffee Mode", rules.DEFAULT_COFFEE_MODE))
        max_rounds = rules.clamp_rounds(
            self.config.get("Max Coffee Rounds", rules.DEFAULT_MAX_ROUNDS))
        claim_requested = self._cfg_bool("Claim Coffee Reward", False)
        leave_legacy = self._cfg_bool("Coffee Leave At Settlement", False)
        claim_mode = rules.resolve_claim_mode(
            self.config.get("Coffee Claim Mode", None),
            claim_reward_bool=claim_requested,
            leave_at_settlement_bool=leave_legacy,
        )
        budget = rules.normalize_budget(
            self.config.get("Coffee Claim Budget", rules.DEFAULT_CLAIM_BUDGET))
        cost = rules.claim_cost(
            mode, self.config.get("Coffee Claim Cost", rules.DEFAULT_CLAIM_COST))
        overflow_threshold = rules.normalize_overflow_threshold(
            self.config.get("Coffee Overflow Threshold", rules.DEFAULT_OVERFLOW_THRESHOLD))
        claim_enabled = False
        if claim_mode == rules.CLAIM_MODE_CLAIM:
            if budget <= 0:
                self.log_info(
                    "咖啡工坊：领奖模式为领取奖励（claim），但 Coffee Claim Budget=%d（<=0），"
                    "本次按不领奖处理" % budget)
                claim_mode = rules.CLAIM_MODE_STAY if leave_legacy else rules.CLAIM_MODE_SKIP
            else:
                claim_enabled = True
        leave_at_settlement = bool(claim_mode == rules.CLAIM_MODE_STAY)
        score_target = rules.normalize_score_target(
            self.config.get("Coffee Score Target", rules.DEFAULT_SCORE_TARGET))
        milk_mode = rules.normalize_milk_mode(
            self.config.get("Coffee Milk Mode", rules.DEFAULT_MILK_MODE))
        milk_mash_interval = rules.clamp_milk_mash_interval(
            self.config.get("Coffee Milk Mash Interval", rules.DEFAULT_MILK_MASH_INTERVAL))
        milk_latency_seconds = rules.clamp_milk_latency_seconds(
            self.config.get("Coffee Milk Latency Ms", rules.DEFAULT_MILK_LATENCY_MS))
        order_preread = self._cfg_bool("Coffee Order Preread", rules.DEFAULT_ORDER_PREREAD)
        preread_window = rules.clamp_preread_window(
            self.config.get("Coffee Preread Window Seconds", rules.DEFAULT_PREREAD_WINDOW_SECONDS))
        redo_on_wrong = self._cfg_bool("Coffee Redo On Wrong", rules.DEFAULT_REDO_ON_WRONG)
        max_redo = rules.clamp_max_redo(
            self.config.get("Coffee Max Redo", rules.DEFAULT_MAX_REDO))
        return {
            "mode": mode,
            "max_rounds": max_rounds,
            "claim_mode": claim_mode,
            "claim_enabled": claim_enabled,
            "budget": budget,
            "cost": cost,
            "overflow_threshold": overflow_threshold,
            "leave_at_settlement": leave_at_settlement,
            "score_target": score_target,
            "milk_mode": milk_mode,
            "milk_mash_interval": milk_mash_interval,
            "milk_latency_seconds": milk_latency_seconds,
            "order_preread": order_preread,
            "preread_window": preread_window,
            "redo_on_wrong": redo_on_wrong,
            "max_redo": max_redo,
        }

    def _coffee_analyzer(self):
        analyzer = getattr(self, "_coffee_analyzer_obj", None)
        if analyzer is None:
            try:
                analyzer = CoffeeAnalyzer(default_config())
            except (ConfigError, BotError) as exc:
                self._fail_with_evidence(
                    "咖啡工坊：加载 third_party/spcoffee 识别配置/模板失败（%s）" % exc,
                    "coffee_core_load_failed")
            except Exception as exc:
                self._fail_with_evidence(
                    "咖啡工坊：初始化识别核心异常（%s）" % exc, "coffee_core_load_failed")
            self._coffee_analyzer_obj = analyzer
        return analyzer

    # ---------------- 时间 / 帧 / OCR ----------------

    def _coffee_now(self):
        return time.monotonic()

    def _coffee_sleep(self, seconds):
        self._safe_sleep(max(0.0, float(seconds)))

    def _coffee_poll(self):
        return max(0.01, self._cfg_float("Coffee Poll Seconds", rules.DEFAULT_POLL_SECONDS))

    def _coffee_nav_timeout(self):
        return max(1.0, self._cfg_float("Coffee Nav Timeout", rules.DEFAULT_NAV_TIMEOUT))

    def _coffee_start_timeout(self):
        return max(1.0, self._cfg_float("Coffee Start Timeout", rules.DEFAULT_START_TIMEOUT))

    def _coffee_exit_timeout(self):
        return max(1.0, self._cfg_float("Coffee Exit Timeout", rules.DEFAULT_EXIT_TIMEOUT))

    def _coffee_frame_size(self):
        frame = self.frame
        if frame is None or getattr(frame, "ndim", 0) < 2:
            return None
        height, width = frame.shape[:2]
        if width <= 0 or height <= 0:
            return None
        return width, height

    def _coffee_normalized_frame(self):
        self._foreground_frame()
        frame = self.frame
        analyzer = self._coffee_analyzer()
        try:
            return analyzer.config.normalize(frame)
        except BotError as exc:
            self._fail_with_evidence(
                "咖啡工坊：画面归一化失败（%s）；需要 16:9 全屏游戏画面" % exc,
                "coffee_frame_invalid")

    def _coffee_point_box(self, rel_x, rel_y, name, size=POINT_BOX_SIZE):
        half = size / 2.0
        return self.box_of_screen(
            rel_x - half, rel_y - half, width=size, height=size, name=name)

    def _coffee_texts_brief(self, state, limit=240):
        texts = []
        for text in getattr(state, "texts", ()) or ():
            clean = str(text).strip()
            if clean and clean not in texts:
                texts.append(clean)
        return scrub_text(" | ".join(texts))[:limit] or "未识别到文字"

    # ---------------- 页面识别 ----------------

    def _coffee_sift_observation(self, frame):
        """对当前帧做 SIFT 分析：返回 (Observation | None, EntryObservation | None)。"""

        analyzer = self._coffee_analyzer()
        try:
            norm = analyzer.config.normalize(frame)
        except Exception as exc:
            self.log_info("咖啡工坊：识别帧归一化失败（忽略）: %s" % exc)
            return None, None
        try:
            observation = analyzer.analyze(norm)
            entry = None
            if observation.step is None and not observation.is_end:
                entry = analyzer.detect_entry(norm)
        except Exception as exc:
            self.log_info("咖啡工坊：SIFT 识别异常（忽略）: %s" % exc)
            return None, None
        return observation, entry

    def _coffee_entry_state(self):
        self._foreground_frame()
        analyzer = self._coffee_analyzer()
        try:
            norm = analyzer.config.normalize(self.frame)
            return analyzer.detect_entry(norm)
        except Exception as exc:
            self._fail_with_evidence(
                "咖啡工坊：营业菜单入口识别失败（%s）" % exc, "coffee_entry_analysis_failed")

    def _coffee_page_state(self):
        """取一帧 + OCR + SIFT，分类当前页面（只读，不发输入）。"""

        self._foreground_frame()
        boxes = list(self.ocr(log=False) or [])
        texts = [rules.box_text(box) for box in boxes]
        frame = self.frame
        state = SimpleNamespace(
            page="unknown", boxes=boxes, texts=texts,
            size=self._coffee_frame_size(), settlement="unknown",
            prompt_box=None, markers={}, entry=None, observation=None)
        kind = rules.classify_settlement(texts)
        if kind != "unknown":
            state.page = kind
            state.settlement = kind
            return state
        prompt_box = rules.find_interaction_prompt(
            boxes, rules.INTERACT_COFFEE_PROMPT, state.size)
        if prompt_box is not None:
            state.page = "prompt"
            state.prompt_box = prompt_box
            return state
        markers = rules.navigation_markers(texts)
        state.markers = markers
        if markers["map_travel"]:
            state.page = "map"
            return state
        if markers["start"] or (markers["daily_tab"] and markers["peak_tab"]):
            state.page = "menu"
            return state
        if markers["affairs_coffee"]:
            state.page = "affairs"
            return state
        if markers["city_affairs"]:
            state.page = "city"
            return state
        if markers["esc_city"]:
            state.page = "esc_menu"
            return state
        observation, entry = self._coffee_sift_observation(frame)
        if observation is not None:
            state.observation = observation
            state.entry = entry
            if observation.step is not None:
                state.page = "session"
                return state
            if observation.is_end:
                state.page = "end_unknown"
                return state
            if entry is not None and entry.is_menu:
                state.page = "menu"
                return state
        if self._is_main_world():
            state.page = "main_world"
            return state
        return state

    def _coffee_wait_page(self, pages, timeout, reason, screenshot_name):
        deadline = self._coffee_now() + max(0.0, float(timeout))
        state = None
        while True:
            state = self._coffee_page_state()
            if state.page in pages:
                return state
            if self._coffee_now() >= deadline:
                break
            self._coffee_sleep(self._coffee_poll())
        self._fail_with_evidence(
            "%s（当前识别页面=%s，OCR 文案=%s）"
            % (reason, state.page if state else "未知",
               self._coffee_texts_brief(state) if state else "无"),
            screenshot_name)

    def _coffee_wait_settlement(self):
        return self._coffee_wait_page(
            {"score", "claim", "receipt", "failed"}, self._coffee_exit_timeout(),
            "咖啡工坊：未能识别结算/评分页（缺少「营业完成」「经营评分」「领取奖励」"
            "「已获得」「营业失败」等完整文案）", "coffee_settlement_unknown")

    # ---------------- 通用动作（全部经输入守卫） ----------------

    def _coffee_press_key(self, key, after_sleep=0.0):
        self._ensure_foreground()
        self.send_key(key, down_time=0.05, after_sleep=after_sleep)

    def _coffee_step_key(self, key, seconds):
        self._ensure_foreground()
        self.send_key_down(key)
        try:
            self._coffee_sleep(seconds)
        finally:
            self.send_key_up(key)

    def _coffee_click_box(self, box, label, after_sleep=0.6):
        self._ensure_foreground()
        self.log_info("咖啡工坊：点击「%s」: %s" % (label, box))
        self.click(box, down_time=0.05, after_sleep=after_sleep)

    def _coffee_click_ocr_text(self, state, text, label, required_count=1):
        """点击 OCR 文案按钮；先整段匹配，找不到再包含匹配；数量不符直接失败取证（不猜）。"""

        matches = rules.find_boxes(state.boxes, text, exact=True)
        if not matches:
            matches = rules.find_boxes(state.boxes, text, exact=False)
        if len(matches) != required_count:
            self._fail_with_evidence(
                "咖啡工坊：「%s」按钮 OCR 识别到 %d 个（期望 %d 个；OCR 文案=%s），"
                "无法确定点击目标，未点击"
                % (label, len(matches), required_count, self._coffee_texts_brief(state)),
                "coffee_button_not_unique")
        self._coffee_click_box(matches[0], label)

    # ---------------- 导航 ----------------

    def _coffee_navigate_to_menu(self, state, *, overflow_threshold=0):
        """从大世界/ESC 菜单/城中动向/万能事务/地图/F 提示推进到营业菜单；中途接手直接返回。"""

        overflow_threshold = rules.normalize_overflow_threshold(overflow_threshold)
        for _ in range(10):
            page = state.page
            if page in ("menu", "session", "score", "claim", "receipt", "failed"):
                return state
            if page == "main_world":
                self.log_info("咖啡工坊：在大世界，按 ESC 打开菜单")
                self._coffee_press_key("esc", after_sleep=1.2)
                state = self._coffee_wait_page(
                    {"esc_menu"}, self._coffee_nav_timeout(),
                    "按 ESC 后未识别到 ESC 菜单「%s」" % rules.NAV_ESC_CITY,
                    "coffee_nav_esc_menu_failed")
                continue
            if page == "esc_menu":
                self._coffee_click_ocr_text(state, rules.NAV_ESC_CITY, "ESC 菜单「城中动向」")
                state = self._coffee_wait_page(
                    {"city"}, self._coffee_nav_timeout(),
                    "点击「%s」后未识别到「%s」页面" % (rules.NAV_ESC_CITY, rules.NAV_CITY_AFFAIRS),
                    "coffee_nav_city_failed")
                continue
            if page == "city":
                if overflow_threshold > 0:
                    balance = rules.parse_balance_points(state.texts)
                    if balance is not None and rules.should_skip_by_overflow(
                            balance, overflow_threshold)[0]:
                        self.log_info(
                            "咖啡工坊：城中动向页读到空闲行程余额 %d/%d 未超过防溢出上限 %d，跳过导航与营业"
                            % (balance, rules.BALANCE_DENOMINATOR, overflow_threshold))
                        state.overflow_skipped = True
                        state.balance = balance
                        return state
                self._coffee_click_ocr_text(state, rules.NAV_CITY_AFFAIRS, "「万能事务」")
                state = self._coffee_wait_page(
                    {"affairs", "map", "menu", "prompt"}, self._coffee_nav_timeout(),
                    "点击「%s」后未识别到「%s」入口"
                    % (rules.NAV_CITY_AFFAIRS, rules.NAV_AFFAIRS_COFFEE),
                    "coffee_nav_affairs_failed")
                continue
            if page == "affairs":
                self._coffee_click_ocr_text(state, rules.NAV_AFFAIRS_COFFEE, "「咖啡工坊」")
                state = self._coffee_wait_page(
                    {"map", "menu", "prompt", "session"}, self._coffee_nav_timeout(),
                    "点击「%s」后未识别到工坊地图「%s」/营业菜单/「F 咖啡工坊」提示"
                    % (rules.NAV_AFFAIRS_COFFEE, rules.NAV_MAP_QUICK_TRAVEL),
                    "coffee_nav_map_failed")
                continue
            if page == "map":
                self._coffee_click_ocr_text(state, rules.NAV_MAP_QUICK_TRAVEL, "「快速移动」")
                state = self._coffee_wait_arrival()
                continue
            if page == "prompt":
                self.log_info("咖啡工坊：识别到「F %s」交互提示: %s"
                              % (rules.INTERACT_COFFEE_PROMPT, state.prompt_box))
                self._coffee_press_key("f", after_sleep=1.2)
                state = self._coffee_wait_page(
                    {"menu"}, self._coffee_nav_timeout(),
                    "按 F 后未打开咖啡工坊营业菜单（未识别到「%s」）" % rules.START_BUTTON_TEXT,
                    "coffee_nav_menu_failed")
                continue
            self._fail_with_evidence(
                "咖啡工坊导航：无法识别当前页面（page=%s，OCR 文案=%s），未发送输入"
                % (page, self._coffee_texts_brief(state)), "coffee_nav_unknown_page")
        self._fail_with_evidence(
            "咖啡工坊导航：连续多步仍未到达营业菜单", "coffee_nav_too_many_steps")

    def _coffee_wait_arrival(self):
        """点「快速移动」后等到营业菜单/局内/结算或「F 咖啡工坊」提示；无提示时小步靠近。"""

        arrival_timeout = max(
            1.0, self._cfg_float("Coffee Arrival Timeout", rules.DEFAULT_ARRIVAL_TIMEOUT))
        deadline = self._coffee_now() + arrival_timeout
        max_steps = max(0, self._cfg_int("Coffee Approach Steps", rules.DEFAULT_APPROACH_STEPS))
        step_seconds = max(0.05, self._cfg_float(
            "Coffee Approach Step Seconds", rules.DEFAULT_APPROACH_STEP_SECONDS))
        settle = max(0.0, self._cfg_float(
            "Coffee Arrival Settle Seconds", rules.DEFAULT_ARRIVAL_SETTLE))
        started = self._coffee_now()
        steps = 0
        state = None
        while True:
            state = self._coffee_page_state()
            if state.page in ("menu", "session", "score", "claim", "receipt", "failed",
                              "end_unknown"):
                return state
            if state.page == "prompt":
                self.log_info("咖啡工坊：识别到「F %s」交互提示: %s"
                              % (rules.INTERACT_COFFEE_PROMPT, state.prompt_box))
                self._coffee_press_key("f", after_sleep=1.2)
                return self._coffee_wait_page(
                    {"menu"}, self._coffee_nav_timeout(),
                    "按 F 后未打开咖啡工坊营业菜单（未识别到「%s」）" % rules.START_BUTTON_TEXT,
                    "coffee_nav_menu_failed")
            if self._coffee_now() >= deadline:
                break
            if steps < max_steps and self._coffee_now() - started < settle:
                # 快速移动后的传送/加载阶段先不按 W，避免在加载画面里盲走
                self._coffee_sleep(min(self._coffee_poll(), 0.25))
                continue
            if steps < max_steps:
                self.log_info(
                    "咖啡工坊：快速移动后未出现 F 提示，向前小步靠近（第 %d/%d 步，行为参考/未实机验证）"
                    % (steps + 1, max_steps))
                self._coffee_step_key("w", step_seconds)
                steps += 1
                self._coffee_sleep(APPROACH_SETTLE_SECONDS)
                continue
            self._coffee_sleep(self._coffee_poll())
        self._fail_with_evidence(
            "咖啡工坊：点「快速移动」后 %ds 内未出现「F %s」提示/营业菜单/制作画面"
            "（已小步靠近 %d 次；OCR 文案=%s）"
            % (int(arrival_timeout), rules.INTERACT_COFFEE_PROMPT, steps,
               self._coffee_texts_brief(state)),
            "coffee_nav_arrival_failed")

    # ---------------- 营业菜单 / 开局 ----------------

    def _coffee_switch_mode(self, target_mode):
        label = rules.mode_label(target_mode)
        state = self._coffee_page_state()
        matches = rules.find_boxes(state.boxes, label, exact=True)
        if len(matches) != 1:
            self._fail_with_evidence(
                "咖啡工坊：切换营业模式时「%s」页签 OCR 识别到 %d 个（期望 1 个；OCR 文案=%s），"
                "无法确定点击目标，未点击"
                % (label, len(matches), self._coffee_texts_brief(state)),
                "coffee_mode_tab_not_unique")
        self._coffee_click_box(matches[0], "模式页签 %s" % label, after_sleep=0.8)

    def _coffee_click_start_button(self, state):
        matches = rules.find_boxes(state.boxes, rules.START_BUTTON_TEXT, exact=True)
        if len(matches) > 1:
            self._fail_with_evidence(
                "咖啡工坊：营业菜单识别到 %d 个「%s」文案，无法确定点击目标，未点击"
                % (len(matches), rules.START_BUTTON_TEXT), "coffee_start_button_ambiguous")
        if len(matches) == 1:
            self._coffee_click_box(matches[0], rules.START_BUTTON_TEXT, after_sleep=1.0)
            return
        analyzer = self._coffee_analyzer()
        entry = analyzer.config.entry
        rel_x, rel_y = analyzer.config.relative_point(entry.click)
        box = self._coffee_point_box(rel_x, rel_y, "coffee_start_button_fallback")
        self.log_info(
            "咖啡工坊：OCR 未读到「%s」，按上游 config.json 校准坐标 (%d,%d)@%dx%d 换算屏幕比例点击"
            % (rules.START_BUTTON_TEXT, entry.click[0], entry.click[1],
               analyzer.config.baseline[0], analyzer.config.baseline[1]))
        self._coffee_click_box(box, "%s（上游坐标）" % rules.START_BUTTON_TEXT, after_sleep=1.0)

    def _coffee_start_round(self, settings):
        """营业菜单 → 核对/切换模式 → 点「开始制作」→ 等进入制作画面；返回 session 状态。"""

        state = self._coffee_page_state()
        if state.page != "menu":
            self._fail_with_evidence(
                "咖啡工坊：准备开局时不在营业菜单（当前识别页面=%s，OCR 文案=%s）"
                % (state.page, self._coffee_texts_brief(state)),
                "coffee_start_not_menu")
        target_mode = settings["mode"]
        entry = self._coffee_entry_state()
        if not entry.title_ok:
            self._fail_with_evidence(
                "咖啡工坊：营业菜单未识别到左上角标题（标题匹配 %d < %d），未点击"
                % (entry.title_matches, self._coffee_analyzer().config.entry.title_signature.min_good_matches),
                "coffee_menu_title_missing")
        if not entry.button_ok:
            self._fail_with_evidence(
                "咖啡工坊：营业菜单识别到标题但未识别到「%s」按钮（按钮匹配 %d），不盲点"
                % (rules.START_BUTTON_TEXT, entry.button_matches),
                "coffee_menu_start_button_missing")
        if not rules.entry_matches_mode(entry, target_mode):
            current = rules.MODE_PEAK if entry.button_index >= 1 else rules.MODE_DAILY
            self.log_info(
                "咖啡工坊：当前营业模式识别为 %s，切换到目标模式 %s（%s）"
                % (rules.mode_label(current), rules.mode_label(target_mode), target_mode))
            self._coffee_switch_mode(target_mode)
            entry = self._coffee_entry_state()
            if not rules.entry_matches_mode(entry, target_mode):
                self._fail_with_evidence(
                    "咖啡工坊：点击「%s」后开始制作按钮仍未匹配目标模式（button_index=%s，"
                    "button_matches=%s）" % (rules.mode_label(target_mode),
                                             entry.button_index, entry.button_matches),
                    "coffee_mode_switch_failed")
            state = self._coffee_page_state()
        if target_mode == rules.MODE_DAILY:
            boxes = state.boxes or []
            texts = [rules.box_text(box) for box in boxes]
            if not rules.texts_contain(texts, rules.DAILY_LESSON_TEXT):
                self._fail_with_evidence(
                    "咖啡工坊：日常营业需要末关「%s」，但当前营业菜单未识别到该文案；"
                    "未猜测点击关卡列表（离线/未取证），请实机确认后补自动化"
                    % rules.DAILY_LESSON_TEXT, "coffee_daily_lesson_missing")
        self._coffee_click_start_button(state)
        timeout = self._coffee_start_timeout()
        self.log_info("咖啡工坊：已点「%s」，等待进入制作画面（最多 %ds）"
                      % (rules.START_BUTTON_TEXT, int(timeout)))
        state = self._coffee_wait_page(
            {"session"}, timeout,
            "点击「%s」后未识别到制作步骤（step1~step4）" % rules.START_BUTTON_TEXT,
            "coffee_start_timeout")
        return state

    # ---------------- 局内制作 ----------------

    @staticmethod
    def _coffee_matches_text(matches):
        return "，".join(
            "槽位%d→%s(%s, %d分)" % (match.slot_index + 1, match.candidate.name,
                                    match.candidate.category, match.good_matches)
            for match in matches)

    def _coffee_prefetch_next_row(self, frame, step1_def):
        """换单动画预读：在安全时机尝试匹配下一行排队订单，失败静默忽略。"""

        if step1_def is None or step1_def.next_row_target_slots is None:
            return ()
        analyzer = self._coffee_analyzer()
        try:
            matches = analyzer.match_next_row_targets(frame, step1_def)
        except Exception as exc:
            self.log_info("咖啡工坊：换单预读异常（忽略）: %s" % exc)
            return ()
        if not matches:
            return ()
        matched_cats = {match.candidate.category for match in matches}
        if any(cat not in matched_cats for cat in step1_def.required_categories):
            return ()
        return tuple(matches)

    def _coffee_detect_step4_block(self, bar_crop, control, milk_mode):
        """step4 目标区检测：黄区模式优先 HSV 黄带检测，未命中回退上游亮度块检测。"""

        analyzer = self._coffee_analyzer()
        if milk_mode in (rules.MILK_MODE_YELLOW_MASH, rules.MILK_MODE_YELLOW_TAP_COMP):
            if bar_crop is not None and getattr(bar_crop, "ndim", 0) == 3 and bar_crop.size > 0:
                hsv = cv2.cvtColor(bar_crop, cv2.COLOR_BGR2HSV)
                mask = (
                    (hsv[:, :, 0] >= YELLOW_BLOCK_H_MIN)
                    & (hsv[:, :, 0] <= YELLOW_BLOCK_H_MAX)
                    & (hsv[:, :, 1] >= YELLOW_BLOCK_S_MIN)
                    & (hsv[:, :, 2] >= YELLOW_BLOCK_V_MIN)
                )
                row_frac = mask.mean(axis=1)
                active = row_frac >= 0.25
                groups = []
                start = None
                for index, is_on in enumerate(active):
                    if is_on and start is None:
                        start = index
                    elif not is_on and start is not None:
                        if index - start >= YELLOW_BLOCK_MIN_HEIGHT:
                            groups.append((start, index - 1))
                        start = None
                if start is not None and len(active) - start >= YELLOW_BLOCK_MIN_HEIGHT:
                    groups.append((start, len(active) - 1))
                if groups:
                    best_start, best_end = max(groups, key=lambda g: g[1] - g[0])
                    return control.bar.y + best_start, control.bar.y + best_end
        return analyzer.detect_step4_color_block(bar_crop, control)

    def _coffee_play_session(self, settings=None):
        """局内制作状态机（移植上游 CoffeeBot._run_session；输入经守卫，读帧走 executor）。"""

        if settings is None:
            settings = self._coffee_settings()
        analyzer = self._coffee_analyzer()
        config = analyzer.config
        start_timeout = self._coffee_start_timeout()
        order_preread = bool(settings.get("order_preread", True))
        preread_window = float(settings.get("preread_window", EARLY_STEP1_WINDOW_SECONDS))
        redo_on_wrong = bool(settings.get("redo_on_wrong", True))
        max_redo = int(settings.get("max_redo", rules.DEFAULT_MAX_REDO))
        advanced_step = None
        last_seen_step = None
        clicked_step = None
        clicked_indices = set()
        deadline = self._coffee_now() + start_timeout
        round_number = 0
        step1_def = config.steps[0]
        step1_name = step1_def.name
        early_step1_until = 0.0
        recorded_round = -1
        prefetched_next_row = ()
        preread_hits = 0
        redos = 0
        cup_redo_count = 0
        cups_failed = 0
        cup_failed_marked = False
        self._coffee_last_hold_failed = False

        def _save_stats():
            self._coffee_last_session_stats = {
                "cups_attempted": round_number,
                "cups_failed": cups_failed,
                "redos": redos,
                "preread_hits": preread_hits,
            }

        while True:
            frame = self._coffee_normalized_frame()
            try:
                observation = analyzer.analyze(frame, skip_actions_for_step=advanced_step)
            except BotError as exc:
                self._fail_with_evidence(
                    "咖啡工坊：局内识别失败（%s）" % exc, "coffee_session_analysis_failed")
            now = self._coffee_now()
            if observation.is_end:
                _save_stats()
                self.log_info(
                    "咖啡工坊：识别到结束特征（匹配 %d），本局制作结束"
                    "（杯数=%d，失败杯=%d，重做=%d，预读命中=%d）"
                    % (observation.end_score, round_number, cups_failed, redos, preread_hits))
                return "end"
            detected = observation.step
            if detected is None:
                if now >= deadline:
                    _save_stats()
                    if advanced_step is None:
                        self._fail_with_evidence(
                            "咖啡工坊：启动超时（%ds）内未识别到任何步骤（step1~step4）；"
                            "请确认已进入制作画面且游戏窗口在前台" % int(start_timeout),
                            "coffee_session_start_timeout")
                    self._fail_with_evidence(
                        "咖啡工坊：步骤切换超时，仍识别不到下一轮/结束特征（上一已推进步骤：%s）"
                        % advanced_step, "coffee_session_transition_timeout")
                self._coffee_sleep(self._coffee_poll())
                continue
            if detected.name != last_seen_step:
                last_seen_step = detected.name
                if detected.name == step1_name:
                    round_number += 1
                    cup_redo_count = 0
                    cup_failed_marked = False
                    analyzer.clear_recorded_order_row()
                    recorded_round = -1
                    self.log_info("咖啡工坊：局内开始第 %d 轮订单" % round_number)
                    if (
                        order_preread
                        and round_number > 1
                        and detected.next_row_target_slots is not None
                    ):
                        early_step1_until = now + preread_window
                    else:
                        early_step1_until = 0.0
                else:
                    early_step1_until = 0.0
                self.log_info(
                    "咖啡工坊：识别到 %s（%s）；步骤匹配分数：%s"
                    % (detected.name, detected.title, observation.step_scores))
            if detected.name == advanced_step:
                if now >= deadline:
                    _save_stats()
                    self._fail_with_evidence(
                        "咖啡工坊：步骤切换超时，当前仍停留在 %s（可能未进入下一步、"
                        "Space 未生效或出现未配置的新步骤）" % detected.name,
                        "coffee_session_transition_timeout")
                self._coffee_sleep(self._coffee_poll())
                continue
            if detected.name != clicked_step:
                clicked_step = detected.name
                clicked_indices.clear()
            if detected.action == "hold_to_target":
                if self._coffee_run_hold_step(detected, frame):
                    if getattr(self, "_coffee_last_hold_failed", False) and not cup_failed_marked:
                        cups_failed += 1
                        cup_failed_marked = True
                    if order_preread and not prefetched_next_row:
                        prefetched = self._coffee_prefetch_next_row(frame, step1_def)
                        if prefetched:
                            prefetched_next_row = prefetched
                            self.log_info(
                                "咖啡工坊：换单动画预读（%s 阶段）缓存下一行目标：%s"
                                % (detected.name, self._coffee_matches_text(prefetched)))
                    clicked_indices.clear()
                    advanced_step = detected.name
                    deadline = self._coffee_now() + detected.transition_timeout_seconds
                else:
                    self._coffee_sleep(self._coffee_poll())
                continue
            if detected.action == "timed_press":
                if self._coffee_run_timing_step(detected, settings=settings):
                    if order_preread and not prefetched_next_row:
                        prefetched = self._coffee_prefetch_next_row(frame, step1_def)
                        if prefetched:
                            prefetched_next_row = prefetched
                            self.log_info(
                                "咖啡工坊：换单动画预读（%s 阶段）缓存下一行目标：%s"
                                % (detected.name, self._coffee_matches_text(prefetched)))
                    clicked_indices.clear()
                    advanced_step = detected.name
                    deadline = self._coffee_now() + detected.transition_timeout_seconds
                continue
            if detected.action == "advance_only":
                self.log_info("咖啡工坊：%s 直接按 %s 推进" % (detected.name, detected.advance_key))
                self._coffee_advance(detected)
                clicked_indices.clear()
                advanced_step = detected.name
                deadline = self._coffee_now() + detected.transition_timeout_seconds
                continue
            if detected.action != "match_and_advance":
                _save_stats()
                self._fail_with_evidence(
                    "咖啡工坊：未知的步骤动作 %s" % detected.action,
                    "coffee_session_unknown_action")
            if detected.name == step1_name:
                next_row_used = False
                normal_missing = observation.missing_required_categories()
                if order_preread and normal_missing and now <= early_step1_until:
                    next_row_matches = analyzer.match_next_row_targets(frame, detected)
                    if next_row_matches:
                        observation = replace(observation, target_matches=next_row_matches)
                        next_row_used = True
                        prefetched_next_row = ()
                        preread_hits += 1
                        self.log_info(
                            "咖啡工坊：step1 行移除过渡，提前匹配下一行目标：%s"
                            % self._coffee_matches_text(next_row_matches))
                    elif prefetched_next_row:
                        observation = replace(observation, target_matches=prefetched_next_row)
                        prefetched_next_row = ()
                        next_row_used = True
                        preread_hits += 1
                        self.log_info(
                            "咖啡工坊：换单动画预读命中，沿用上一杯缓存目标：%s"
                            % self._coffee_matches_text(observation.target_matches))
                elif not normal_missing:
                    early_step1_until = 0.0
                    prefetched_next_row = ()
                if (recorded_round != round_number
                        and not observation.missing_required_categories()):
                    record_slots = (
                        detected.next_row_target_slots if next_row_used else (
                            detected.target_slots if detected.target_slots is not None
                            else config.target_slots))
                    if record_slots:
                        recorded_count = analyzer.record_order_row(
                            frame, detected.name, record_slots)
                        recorded_round = round_number
                        self.log_info(
                            "咖啡工坊：step1 识别队列记录当前订单整行图标 %d/%d 个（%s）"
                            % (recorded_count, len(record_slots),
                               "第二行" if next_row_used else "第一行"))
            missing = observation.missing_required_categories()
            if missing:
                self._coffee_sleep(self._coffee_poll())
                continue
            if observation.target_matches:
                # 送错/误选检测：非目标候选标记点亮时先取消重选，避免按 Space 提交错单
                if redo_on_wrong:
                    unexpected = rules.unexpected_lit_candidates(observation)
                    if unexpected:
                        names = "、".join(cand.name for _, cand in unexpected)
                        if cup_redo_count < max_redo:
                            cup_redo_count += 1
                            redos += 1
                            self.log_info(
                                "咖啡工坊：%s 检测到误选/送错候选（%s），取消重做（%d/%d）"
                                % (detected.name, names, cup_redo_count, max_redo))
                            for index, candidate in unexpected:
                                clicked_indices.discard(index)
                                rel_x, rel_y = config.relative_point(candidate.click)
                                box = self._coffee_point_box(
                                    rel_x, rel_y, "coffee_redo_deselect_%d_%s"
                                    % (index, candidate.category))
                                self._coffee_click_box(
                                    box, "取消误选 %s" % candidate.name, after_sleep=0.08)
                            self._coffee_sleep(self._coffee_poll())
                            continue
                        if not cup_failed_marked:
                            cups_failed += 1
                            cup_failed_marked = True
                        self.log_info(
                            "咖啡工坊：%s 误选/送错（%s）已达重做上限（%d/%d），计入失败杯数并推进"
                            % (detected.name, names, cup_redo_count, max_redo))
                        self._coffee_advance(detected)
                        clicked_indices.clear()
                        advanced_step = detected.name
                        deadline = self._coffee_now() + detected.transition_timeout_seconds
                        continue
                unselected = tuple(
                    match for match in observation.target_matches
                    if not observation.marker_states[match.candidate_index])
                if unselected:
                    clickable = tuple(
                        match for match in unselected
                        if match.candidate_index not in clicked_indices)
                    if clickable:
                        self._coffee_click_targets(clickable)
                        clicked_indices.update(
                            match.candidate_index for match in clickable)
                        if self._coffee_wait_for_target_markers(
                                observation.target_matches,
                                config.marker_settings.click_confirm_timeout_seconds):
                            self.log_info(
                                "咖啡工坊：%s 目标选中标记已点亮，按 %s 推进"
                                % (detected.name, detected.advance_key))
                            self._coffee_advance(detected)
                            clicked_indices.clear()
                            advanced_step = detected.name
                            deadline = (self._coffee_now()
                                        + detected.transition_timeout_seconds)
                        else:
                            self.log_info(
                                "咖啡工坊：%s 选中标记在 %.1fs 内未确认点亮，回到完整识别"
                                "（本步骤内不重复点击同一候选）"
                                % (detected.name,
                                   config.marker_settings.click_confirm_timeout_seconds))
                    self._coffee_sleep(self._coffee_poll())
                    continue
                self.log_info("咖啡工坊：%s 目标选中标记均已点亮，按 %s 推进"
                              % (detected.name, detected.advance_key))
                self._coffee_advance(detected)
                clicked_indices.clear()
                advanced_step = detected.name
                deadline = self._coffee_now() + detected.transition_timeout_seconds
                continue
            self.log_info("咖啡工坊：%s 没有匹配到目标，按 %s 跳过"
                          % (detected.name, detected.advance_key))
            self._coffee_advance(detected)
            clicked_indices.clear()
            advanced_step = detected.name
            deadline = self._coffee_now() + detected.transition_timeout_seconds

    def _coffee_click_targets(self, matches):
        analyzer = self._coffee_analyzer()
        config = analyzer.config
        self.log_info("咖啡工坊：目标匹配：%s" % self._coffee_matches_text(matches))
        for match in matches:
            rel_x, rel_y = config.relative_point(match.candidate.click)
            box = self._coffee_point_box(
                rel_x, rel_y, "coffee_candidate_%d_%s"
                % (match.candidate_index, match.candidate.category))
            self.log_info(
                "咖啡工坊：点击未选中的 %s（%s）：基准坐标 %s"
                % (match.candidate.name, match.candidate.category, match.candidate.click))
            self._coffee_click_box(box, "候选 %s" % match.candidate.name, after_sleep=0.08)
        self.log_info("咖啡工坊：已发送候选点击，等待选中标记点亮")

    def _coffee_wait_for_target_markers(self, matches, timeout_seconds):
        if not matches:
            return False
        analyzer = self._coffee_analyzer()
        rects = tuple(analyzer.marker_rect(match.candidate) for match in matches)
        deadline = self._coffee_now() + max(0.0, float(timeout_seconds))
        while True:
            frame = self._coffee_normalized_frame()
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            all_lit = True
            for rect in rects:
                try:
                    crop = rect.crop(gray)
                except BotError:
                    all_lit = False
                    break
                if not analyzer.marker_lit(crop):
                    all_lit = False
                    break
            if all_lit:
                return True
            if self._coffee_now() >= deadline:
                return False
            self._coffee_sleep(min(self._coffee_poll(), 0.05))

    def _coffee_run_hold_step(self, step, frame):
        """step3 布粉/火候：按住 Space 看火候条填充到精确火候线附近再松开（上游同逻辑）。"""

        analyzer = self._coffee_analyzer()
        control = step.fire_control
        if control is None:
            self._fail_with_evidence(
                "%s 缺少 hold_control 配置" % step.name, "coffee_hold_config_missing")
        try:
            target_y = analyzer.detect_fire_target_y(frame, control)
        except Exception as exc:
            self._fail_with_evidence(
                "咖啡工坊：%s 火候线识别失败（%s）" % (step.name, exc),
                "coffee_hold_detect_failed")
        if target_y is None:
            return False
        self.log_info("咖啡工坊：%s 火候条精确火候线 y=%d，开始按住 %s"
                      % (step.name, target_y, step.advance_key))
        self._ensure_foreground()
        self.send_key_down(step.advance_key)
        fill_top = None
        try:
            deadline = self._coffee_now() + control.max_hold_seconds
            while True:
                bar_frame = self._coffee_normalized_frame()
                try:
                    bar_crop = control.bar.crop(bar_frame)
                    fill_top = analyzer.detect_fire_fill_top(bar_crop, control)
                except Exception as exc:
                    self._fail_with_evidence(
                        "咖啡工坊：%s 火候条填充识别失败（%s）" % (step.name, exc),
                        "coffee_hold_detect_failed")
                if (fill_top is not None
                        and fill_top <= target_y + control.release_lead_pixels):
                    break
                if self._coffee_now() >= deadline:
                    self._coffee_last_hold_failed = True
                    self.log_info(
                        "咖啡工坊：%s 火候条在 %.1fs 内未到达精确火候线，按超时松开"
                        % (step.name, control.max_hold_seconds))
                    break
                self._coffee_sleep(0.01)
        finally:
            self.send_key_up(step.advance_key)
        if fill_top is not None and fill_top <= target_y + control.release_lead_pixels:
            self._coffee_last_hold_failed = False
        self.log_info(
            "咖啡工坊：%s 松开 %s：填充顶部 y=%s，目标线 y=%d"
            % (step.name, step.advance_key,
               fill_top if fill_top is not None else "未识别", target_y))
        return True

    def _coffee_run_timing_step(self, step, settings=None):
        """step4 牛奶打发：支持精准 / 黄区连打 / 黄区连点+延迟补偿三种策略。"""

        if settings is None:
            settings = self._coffee_settings()
        milk_mode = rules.normalize_milk_mode(settings.get("milk_mode", rules.DEFAULT_MILK_MODE))
        mash_interval = float(settings.get("milk_mash_interval", rules.DEFAULT_MILK_MASH_INTERVAL))
        latency_seconds = float(settings.get("milk_latency_seconds", 0.0))
        analyzer = self._coffee_analyzer()
        control = step.timing_control
        if control is None:
            self._fail_with_evidence(
                "%s 缺少 timing_control 配置" % step.name, "coffee_timing_config_missing")
        armed = True
        signature_misses = 0
        last_press_time = float("-inf")
        pressed_target_center = None
        arrow_history = deque(maxlen=ARROW_HISTORY_MAXLEN)
        press_count = 0
        started = self._coffee_now()
        while True:
            frame = self._coffee_normalized_frame()
            try:
                signature_score = analyzer.step_signature_score(
                    step, step.signature.roi.crop(frame))
            except Exception as exc:
                self._fail_with_evidence(
                    "咖啡工坊：%s 步骤特征识别失败（%s）" % (step.name, exc),
                    "coffee_timing_signature_failed")
            if signature_score < step.signature.min_good_matches:
                signature_misses += 1
                if signature_misses >= control.signature_miss_frames:
                    self.log_info(
                        "咖啡工坊：%s 牛奶打发结束（策略=%s，按键 %d 次），继续识别后续步骤"
                        % (step.name, rules.milk_mode_label(milk_mode), press_count))
                    return True
                self._coffee_sleep(0.01)
                continue
            signature_misses = 0
            try:
                target = self._coffee_detect_step4_block(
                    control.bar.crop(frame), control, milk_mode)
                arrow_y = analyzer.detect_step4_arrow_y(
                    control.arrow_roi.crop(frame), control)
            except Exception as exc:
                self._fail_with_evidence(
                    "咖啡工坊：%s 箭头/色块识别失败（%s）" % (step.name, exc),
                    "coffee_timing_detect_failed")
            now = self._coffee_now()
            if target is None or arrow_y is None:
                if now - started >= control.max_step_seconds:
                    self._fail_with_evidence(
                        "咖啡工坊：%s 超时，长时间没有同时识别到箭头和色块"
                        "（检查 timing_control 的 arrow_roi/bar 与模板）" % step.name,
                        "coffee_timing_timeout")
                self._coffee_sleep(0.01)
                continue
            arrow_history.append((now, arrow_y))
            velocity = rules.estimate_arrow_velocity(arrow_history)
            target_start, target_end = target
            target_center = (target_start + target_end) // 2
            should_press, armed, predicted_y, reason = rules.decide_milk_press(
                mode=milk_mode,
                arrow_y=arrow_y,
                target_range=(target_start, target_end),
                margin=control.arrow_hit_margin_pixels,
                armed=armed,
                pressed_target_center=pressed_target_center,
                target_change_pixels=control.target_change_pixels,
                now=now,
                last_press_time=last_press_time,
                min_interval=control.min_press_interval_seconds,
                mash_interval=mash_interval,
                velocity=velocity,
                latency_seconds=latency_seconds,
            )
            if should_press:
                self._coffee_press_key(step.advance_key)
                last_press_time = self._coffee_now()
                pressed_target_center = target_center
                press_count += 1
                self.log_info(
                    "咖啡工坊：%s 命中色块（%s）：箭头 y=%d，预测 y=%.1f，速度=%.0fpx/s，色块 y=%d～%d"
                    % (step.name, reason, arrow_y, predicted_y, velocity, target_start, target_end))
            if self._coffee_now() - started >= control.max_step_seconds:
                self._fail_with_evidence(
                    "咖啡工坊：%s 超时，圆形进度尚未结束（检查箭头/色块阈值或窗口焦点）"
                    % step.name, "coffee_timing_timeout")
            self._coffee_sleep(0.01)

    def _coffee_advance(self, step):
        self.log_info("咖啡工坊：按 %s 推进（%s）" % (step.advance_key, step.name))
        self._coffee_press_key(step.advance_key)

    # ---------------- 结算页处理 ----------------

    def _coffee_click_settlement_button(self, state, text, label):
        matches = rules.find_boxes(state.boxes, text, exact=True)
        if len(matches) != 1:
            self._fail_with_evidence(
                "咖啡工坊：结算页「%s」按钮 OCR 识别到 %d 个（期望 1 个；OCR 文案=%s），"
                "无法确定点击目标，未点击"
                % (text, len(matches), self._coffee_texts_brief(state)),
                "coffee_settlement_button_not_unique")
        self._coffee_click_box(matches[0], label, after_sleep=0.8)

    def _coffee_continue_score(self, state):
        self.log_info("咖啡工坊：评分页（营业完成/经营评分），点击空白处继续")
        hints = rules.find_boxes(state.boxes, rules.SETTLEMENT_CLICK_CONTINUE, exact=True)
        if not hints:
            hints = rules.find_boxes(state.boxes, rules.SETTLEMENT_CLICK_CONTINUE, exact=False)
        if len(hints) == 1:
            self._coffee_click_box(
                hints[0], rules.SETTLEMENT_CLICK_CONTINUE, after_sleep=0.8)
            return
        x, y = rules.parse_point(
            self.config.get("Coffee Score Blank Point", rules.DEFAULT_SCORE_BLANK_POINT))
        box = self._coffee_point_box(x, y, "coffee_score_blank")
        self.log_info(
            "咖啡工坊：未读到唯一的「%s」提示，按配置屏幕比例点空白处 (%.3f, %.3f)"
            "（行为参考，未实机验证）" % (rules.SETTLEMENT_CLICK_CONTINUE, x, y))
        self._coffee_click_box(box, "评分页空白处", after_sleep=0.8)

    def _coffee_claim_reward(self, state, settings, spent):
        """领奖（offline/planned，默认关闭）：预算/余额门控 → 写账本 → 点领取奖励 → 核验回执。"""

        state = self._coffee_page_state()
        if state.page != "claim":
            self._fail_with_evidence(
                "咖啡工坊：领奖前页面不是待领奖结算页（当前识别=%s，OCR 文案=%s）"
                % (state.page, self._coffee_texts_brief(state)),
                "coffee_claim_not_claim_page")
        cost = settings["cost"]
        budget = settings["budget"]
        balance = rules.parse_balance_points(state.texts)
        ok, reason = rules.claim_allowed(budget, spent, cost, balance)
        if not ok:
            self._fail_with_evidence(
                "咖啡工坊：领奖被预算/余额门控拒绝（%s；预算=%d，已消耗=%d，单局=%d，"
                "OCR 余额=%s），未点击「%s」"
                % (reason, budget, spent, cost, balance, rules.SETTLEMENT_CLAIM),
                "coffee_claim_gate_rejected")
        claim_boxes = rules.find_boxes(state.boxes, rules.SETTLEMENT_CLAIM, exact=True)
        if len(claim_boxes) != 1:
            self._fail_with_evidence(
                "咖啡工坊：待领奖结算页识别到 %d 个「%s」按钮（期望 1 个），无法确定目标，未点击"
                % (len(claim_boxes), rules.SETTLEMENT_CLAIM), "coffee_claim_button_not_unique")
        button = claim_boxes[0]
        token = self._begin_claim(
            module_id="coffee_workshop",
            action_id="claim_reward",
            expected_page="营业完成/领取奖励结算页",
            target_key="%s@%d,%d" % (rules.box_text(button), round(button.x), round(button.y)),
            expected_effect=(
                "点击「%s」后出现已领奖结算页（营业完成/已获得/退出/重新挑战），"
                "消耗 %d 空闲行程" % (rules.SETTLEMENT_CLAIM, cost)),
        )
        try:
            self._coffee_click_box(
                button,
                "%s（预算剩余 %d，单局 %d，OCR 余额 %s）"
                % (rules.SETTLEMENT_CLAIM, budget - spent, cost, balance),
                after_sleep=1.0)
        except Exception as exc:
            self._mark_claim_uncertain(
                token, "点击「%s」过程中抛出异常: %s" % (rules.SETTLEMENT_CLAIM, exc))
            raise
        deadline = self._coffee_now() + self._coffee_exit_timeout()
        latest = None
        while True:
            latest = self._coffee_page_state()
            if latest.page == "receipt":
                evidence = (
                    "点击「%s」后识别到已领奖结算页（营业完成/已获得/退出/重新挑战），"
                    "消耗 %d 空闲行程" % (rules.SETTLEMENT_CLAIM, cost))
                self._confirm_claim(token, evidence)
                self.log_info("咖啡工坊：领奖回执已核对：%s" % evidence)
                return latest
            if self._coffee_now() >= deadline:
                break
            self._coffee_sleep(self._coffee_poll())
        self._mark_claim_uncertain(
            token,
            "点击「%s」后未识别到已领奖结算页（最新页面=%s）"
            % (rules.SETTLEMENT_CLAIM, latest.page if latest else "未知"))
        self._fail_with_evidence(
            "咖啡工坊：点击「%s」后未出现已领奖结算页（营业完成/已获得/退出/重新挑战），"
            "已保留待核验记录，不重复点击" % rules.SETTLEMENT_CLAIM,
            "coffee_claim_unverified")

    def _coffee_has_skip_dialog_text(self, texts):
        for text in texts or ():
            name = rules.normalize_text(text)
            if (rules.SKIP_DIALOG_REWARD_TOKEN in name
                    and any(token in name for token in rules.SKIP_DIALOG_POSITIVE_TOKENS)):
                return True
        return False

    def _coffee_skip_and_exit(self, state):
        """待领奖结算页点「跳过并退出」→ OCR 核对确认弹窗 → 等回营业菜单/大世界。"""

        self._coffee_click_settlement_button(
            state, rules.SETTLEMENT_SKIP_EXIT,
            "跳过并退出（放弃未领奖励，离线/未实机验证）")
        deadline = self._coffee_now() + self._coffee_nav_timeout()
        confirm_clicked = False
        last_state = state
        while True:
            current = self._coffee_page_state()
            last_state = current
            if current.page in ("menu", "prompt", "main_world", "session", "esc_menu"):
                self.log_info("咖啡工坊：已跳过并退出，当前页面为 %s" % current.page)
                return current
            decision = rules.skip_prompt_decision(current.boxes, current.size)
            if decision is not None:
                if not confirm_clicked:
                    self.log_info("咖啡工坊：识别到跳过奖励确认弹窗，点击确认按钮")
                    self._coffee_click_box(decision, "跳过并退出确认", after_sleep=0.8)
                    confirm_clicked = True
                    deadline = self._coffee_now() + self._coffee_nav_timeout()
                if self._coffee_now() >= deadline:
                    break
                self._coffee_sleep(self._coffee_poll())
                continue
            if self._coffee_has_skip_dialog_text(current.texts):
                self._fail_with_evidence(
                    "咖啡工坊：「跳过并退出」确认弹窗含消费/多按钮/无法确认的语义，未点击确认"
                    "（OCR 文案=%s）" % self._coffee_texts_brief(current),
                    "coffee_skip_prompt_rejected")
            if self._coffee_now() >= deadline:
                break
            self._coffee_sleep(self._coffee_poll())
        self._fail_with_evidence(
            "咖啡工坊：点击「%s」后未确认回到营业菜单/大世界（最后页面=%s，OCR 文案=%s）"
            % (rules.SETTLEMENT_SKIP_EXIT, last_state.page if last_state else "未知",
               self._coffee_texts_brief(last_state) if last_state else "无"),
            "coffee_skip_exit_failed")

    def _coffee_leave_to_main_world(self):
        """按 ESC 逐级退回并确认主世界 HUD 特征；超时失败取证。"""

        if not self._main_world_features():
            self.log_info("咖啡工坊：未配置 Main World Features，跳过返回主世界确认")
            return True
        if self._wait_main_world(1):
            self.log_info("咖啡工坊：已确认在主世界")
            return True
        for attempt in range(1, MAX_EXIT_ESCAPES + 1):
            self._ensure_foreground()
            self.log_info("咖啡工坊：按 ESC 退出页面/菜单（第 %d/%d 次）"
                          % (attempt, MAX_EXIT_ESCAPES))
            self.send_key("esc", down_time=0.05, after_sleep=1.2)
            if self._wait_main_world(self._ui_timeout()):
                self.log_info("咖啡工坊：已确认回到主世界")
                return True
        self._fail_with_evidence(
            "咖啡工坊结束后未能确认回到主世界（主世界 HUD 特征未全部命中）",
            "coffee_return_main_world_failed")

    def _coffee_summary(
        self,
        label,
        settings,
        rounds_done,
        failures,
        claimed,
        spent,
        returned_home,
        *,
        last_score=None,
        best_score=None,
        scores=(),
        target_reached=False,
        orders_completed=None,
        cups_attempted=0,
        cups_failed=0,
        redos=0,
        preread_hits=0,
        skipped=False,
        skip_reason="",
        overflow_threshold=0,
        balance=None,
    ):
        cup_stats = rules.summarize_cup_stats(
            cups_attempted=cups_attempted,
            cups_failed=cups_failed,
            cups_redone=redos,
            orders_completed_ocr=orders_completed,
        )
        overflow_threshold = rules.normalize_overflow_threshold(overflow_threshold)
        parts = [
            "模式=%s" % rules.mode_label(settings["mode"]),
            "完成 %d/%d 局" % (rounds_done, settings["max_rounds"]),
            "失败 %d 局" % failures,
            "失败杯数 %d" % cup_stats["cups_failed"],
            "领奖 %d 次" % claimed,
            "消耗 %d 空闲行程" % spent,
            "领奖模式=%s" % rules.claim_mode_label(settings.get("claim_mode", rules.CLAIM_MODE_SKIP)),
            "打发=%s" % rules.milk_mode_label(settings.get("milk_mode", rules.DEFAULT_MILK_MODE)),
        ]
        if overflow_threshold > 0:
            parts.append("防溢出上限 %d" % overflow_threshold)
            if balance is not None:
                parts.append("余额 %d/%d" % (balance, rules.BALANCE_DENOMINATOR))
        if best_score is not None:
            parts.append("最高分 %d（目标 %s%s）" % (
                best_score,
                rules.score_target_label(settings.get("score_target", rules.DEFAULT_SCORE_TARGET)),
                "，已达标" if target_reached else ""))
        if redos > 0:
            parts.append("重做 %d 次" % redos)
        if preread_hits > 0:
            parts.append("预读命中 %d 次" % preread_hits)
        summary = "咖啡工坊：%s（%s）" % (label, "，".join(parts))
        return {
            "mode": settings["mode"],
            "claim_mode": settings.get("claim_mode", rules.CLAIM_MODE_SKIP),
            "score_target": settings.get("score_target", rules.DEFAULT_SCORE_TARGET),
            "last_score": last_score,
            "best_score": best_score,
            "scores": list(scores),
            "target_reached": bool(target_reached),
            "orders_completed": orders_completed,
            "milk_mode": settings.get("milk_mode", rules.DEFAULT_MILK_MODE),
            "rounds": rounds_done,
            "failures": failures,
            "cups_attempted": cup_stats["cups_attempted"],
            "cups_failed": cup_stats["cups_failed"],
            "cups_succeeded": cup_stats["cups_succeeded"],
            "redos": redos,
            "preread_hits": preread_hits,
            "claimed": claimed,
            "spent": spent,
            "skipped": bool(skipped),
            "skip_reason": str(skip_reason or ""),
            "overflow_threshold": overflow_threshold,
            "balance": balance,
            "returned_home": bool(returned_home),
            "summary": summary,
        }

    # ---------------- 主入口 ----------------

    def _run_coffee_workshop(self):
        """执行一次咖啡工坊流程（导航/接手 → 逐局制作 → 结算 → 回大世界），返回摘要 dict。

        宿主（CoffeeWorkshopFlowTask / OneDragonTask）负责管理员校验、attach 与开关门控；
        本方法在任何领取/消耗前检查 ActionJournal pending（有 pending 直接拒绝输入）。
        """

        self._assert_claim_journal_clear()
        settings = self._coffee_settings()
        self._coffee_analyzer()  # 提前加载 config.json / 模板：缺失时带证据失败
        self.log_info(
            "咖啡工坊：开始（模式=%s，最多 %d 局，分数目标=%s，领奖模式=%s，预算=%d，单局消耗=%d，"
            "防溢出上限=%d，牛奶打发=%s，换单预读=%s，送错重做=%s/%d）"
            % (rules.mode_label(settings["mode"]), settings["max_rounds"],
               rules.score_target_label(settings["score_target"]),
               rules.claim_mode_label(settings["claim_mode"]),
               settings["budget"], settings["cost"],
               settings["overflow_threshold"],
               rules.milk_mode_label(settings["milk_mode"]),
               "开" if settings["order_preread"] else "关",
               "开" if settings["redo_on_wrong"] else "关",
               settings["max_redo"]))
        overflow_skipped = False
        last_balance = None
        state = self._coffee_page_state()
        self.log_info("咖啡工坊：起始页面识别为 %s" % state.page)
        if state.page in ("main_world", "esc_menu", "city", "affairs", "map", "prompt"):
            state = self._coffee_navigate_to_menu(
                state, overflow_threshold=settings["overflow_threshold"])
            if getattr(state, "overflow_skipped", False):
                last_balance = getattr(state, "balance", None)
                returned_home = self._coffee_leave_to_main_world()
                result = self._coffee_summary(
                    "空闲行程未超上限，已跳过" if returned_home else "空闲行程未超上限，已跳过（未确认主世界）",
                    settings, 0, 0, 0, 0, returned_home,
                    skipped=True, skip_reason="overflow_threshold",
                    overflow_threshold=settings["overflow_threshold"],
                    balance=last_balance)
                self.log_info(result["summary"])
                return result
            self.log_info("咖啡工坊：导航完成，当前页面为 %s" % state.page)

        rounds_done = 0
        failures = 0
        claimed = 0
        spent = 0
        scores = []
        last_score = None
        best_score = None
        target_reached = False
        orders_completed_total = None
        cups_attempted = 0
        cups_failed = 0
        session_cups_failed = 0
        redos = 0
        preread_hits = 0
        page_redo_count = 0
        settlement_pending = state.page in ("score", "claim", "receipt", "failed")
        while True:
            page = state.page
            if page == "session":
                self.log_info(
                    "咖啡工坊：开始局内制作（第 %d/%d 局）"
                    % (min(rounds_done + 1, settings["max_rounds"]),
                       settings["max_rounds"]))
                self._coffee_last_session_stats = None
                self._coffee_play_session(settings=settings)
                stats = getattr(self, "_coffee_last_session_stats", None) or {}
                cups_attempted += int(stats.get("cups_attempted", 0) or 0)
                session_cups_failed = int(stats.get("cups_failed", 0) or 0)
                cups_failed += session_cups_failed
                redos += int(stats.get("redos", 0) or 0)
                preread_hits += int(stats.get("preread_hits", 0) or 0)
                state = self._coffee_wait_settlement()
                settlement_pending = True
                continue
            if page == "end_unknown":
                state = self._coffee_wait_settlement()
                settlement_pending = True
                continue
            if page == "score":
                round_score = rules.parse_business_score(state.texts, state.boxes)
                round_orders = rules.parse_completed_orders(state.texts, state.boxes)
                if round_score is not None:
                    last_score = round_score
                    scores.append(round_score)
                    best_score = round_score if best_score is None else max(best_score, round_score)
                    if rules.score_reached_target(best_score, settings["score_target"]):
                        target_reached = True
                    self.log_info(
                        "咖啡工坊：读取经营评分=%d（最高=%d，目标=%s，是否达标=%s）"
                        % (round_score, best_score,
                           rules.score_target_label(settings["score_target"]),
                           "是" if target_reached else "否"))
                if round_orders is not None:
                    orders_completed_total = (
                        round_orders if orders_completed_total is None
                        else orders_completed_total + round_orders)
                    self.log_info("咖啡工坊：本局完成订单数量=%d" % round_orders)
                self._coffee_continue_score(state)
                state = self._coffee_wait_settlement()
                settlement_pending = True
                continue
            if page == "claim":
                if settlement_pending:
                    rounds_done += 1
                    settlement_pending = False
                    session_cups_failed = 0
                action = rules.plan_settlement_action(
                    "claim", rounds_done=rounds_done,
                    max_rounds=settings["max_rounds"],
                    claim_enabled=settings["claim_enabled"],
                    leave_at_settlement=settings["leave_at_settlement"],
                    claim_mode=settings["claim_mode"],
                    target_reached=target_reached)
                if action == "claim":
                    state = self._coffee_claim_reward(state, settings, spent)
                    claimed += 1
                    spent += settings["cost"]
                    continue
                if action == "replay":
                    self.log_info(
                        "咖啡工坊：第 %d/%d 局完成（不领奖），点「%s」继续下一局"
                        % (rounds_done, settings["max_rounds"], rules.SETTLEMENT_RETRY))
                    self._coffee_click_settlement_button(
                        state, rules.SETTLEMENT_RETRY, "重新挑战")
                    state = self._coffee_wait_page(
                        {"session", "menu", "prompt"}, self._coffee_nav_timeout(),
                        "点击「%s」后未识别到下一局制作画面/营业菜单" % rules.SETTLEMENT_RETRY,
                        "coffee_replay_failed")
                    continue
                if action == "skip_exit":
                    reason_text = "已达分数目标" if target_reached else "完成计划局数"
                    self.log_info(
                        "咖啡工坊：第 %d/%d 局%s（不领奖），点「%s」确认后退出"
                        % (rounds_done, settings["max_rounds"], reason_text,
                           rules.SETTLEMENT_SKIP_EXIT))
                    state = self._coffee_skip_and_exit(state)
                    continue
                if action == "stay":
                    self.log_info(
                        "咖啡工坊：按领奖模式 stay（停在结算页）保留未领奖励")
                    return self._coffee_summary(
                        "停在结算页（未领奖）", settings, rounds_done, failures,
                        claimed, spent, returned_home=False,
                        last_score=last_score, best_score=best_score, scores=scores,
                        target_reached=target_reached,
                        orders_completed=orders_completed_total,
                        cups_attempted=cups_attempted, cups_failed=cups_failed,
                        redos=redos, preread_hits=preread_hits)
                self._fail_with_evidence(
                    "咖啡工坊：结算页计划动作未知（page=claim）", "coffee_settlement_action_unknown")
            if page == "receipt":
                if settlement_pending:
                    rounds_done += 1
                    settlement_pending = False
                    session_cups_failed = 0
                self._coffee_click_settlement_button(
                    state, rules.SETTLEMENT_EXIT, "退出（已领奖结算页）")
                state = self._coffee_wait_page(
                    {"menu", "prompt", "main_world", "esc_menu"}, self._coffee_nav_timeout(),
                    "点击「退出」后未识别到营业菜单/大世界", "coffee_exit_receipt_failed")
                continue
            if page == "failed":
                if settlement_pending:
                    rounds_done += 1
                    failures += 1
                    if session_cups_failed == 0:
                        cups_failed += 1
                    session_cups_failed = 0
                    settlement_pending = False
                self.log_info("咖啡工坊：第 %d 局营业失败（不领奖、不扣预算，累计失败杯数 %d），点「退出」"
                              % (rounds_done, cups_failed))
                self._coffee_click_settlement_button(
                    state, rules.SETTLEMENT_EXIT, "退出（营业失败结算页）")
                state = self._coffee_wait_page(
                    {"menu", "prompt", "main_world", "esc_menu"}, self._coffee_nav_timeout(),
                    "点击「退出」后未识别到营业菜单/大世界", "coffee_exit_failed_page_failed")
                continue
            if page == "menu":
                if rounds_done >= settings["max_rounds"] or target_reached:
                    break
                overflow_threshold = settings["overflow_threshold"]
                if overflow_threshold > 0:
                    menu_balance = rules.parse_balance_points(state.texts)
                    if menu_balance is None:
                        self._fail_with_evidence(
                            "咖啡工坊：已开启空闲行程防溢出跳过（保留上限=%d），"
                            "但营业菜单未读到空闲行程余额（N/300），无法判定是否跳过，未开局"
                            % overflow_threshold,
                            "coffee_overflow_balance_unreadable")
                    last_balance = menu_balance
                    skip_overflow, _ = rules.should_skip_by_overflow(
                        menu_balance, overflow_threshold)
                    if skip_overflow:
                        overflow_skipped = True
                        self.log_info(
                            "咖啡工坊：空闲行程余额 %d/%d 未超过防溢出上限 %d，停止开局并回大世界"
                            % (menu_balance, rules.BALANCE_DENOMINATOR, overflow_threshold))
                        break
                if settings["claim_enabled"]:
                    ok, reason = rules.claim_allowed(
                        settings["budget"], spent, settings["cost"])
                    if not ok:
                        self.log_info(
                            "咖啡工坊：预算门控停止（%s；预算=%d，已消耗=%d，单局=%d），回大世界"
                            % (reason, settings["budget"], spent, settings["cost"]))
                        break
                    balance = rules.parse_balance_points(state.texts)
                    if balance is not None and balance < settings["cost"]:
                        self.log_info(
                            "咖啡工坊：营业菜单读到空闲行程余额 %d < 单局消耗 %d，停止开局"
                            % (balance, settings["cost"]))
                        break
                self.log_info("咖啡工坊：第 %d/%d 局，点击「%s」"
                              % (rounds_done + 1, settings["max_rounds"],
                                 rules.START_BUTTON_TEXT))
                state = self._coffee_start_round(settings)
                continue
            if page in ("main_world", "esc_menu", "city", "affairs", "map", "prompt"):
                if rounds_done >= settings["max_rounds"] or target_reached:
                    break
                state = self._coffee_navigate_to_menu(
                    state, overflow_threshold=settings["overflow_threshold"])
                if getattr(state, "overflow_skipped", False):
                    overflow_skipped = True
                    last_balance = getattr(state, "balance", last_balance)
                    break
                continue
            if (
                settings["redo_on_wrong"]
                and page_redo_count < settings["max_redo"]
                and rules.has_wrong_order_signal(state.texts)
            ):
                redo_box = rules.find_redo_button(state.boxes)
                if redo_box is not None:
                    page_redo_count += 1
                    redos += 1
                    cups_failed += 1
                    self.log_info(
                        "咖啡工坊：检测到送错/制作错误提示，点击「%s」重做（%d/%d）"
                        % (rules.box_text(redo_box), page_redo_count, settings["max_redo"]))
                    self._coffee_click_box(redo_box, "送错重做", after_sleep=0.8)
                    state = self._coffee_wait_page(
                        {"session", "menu", "score", "claim", "failed"}, self._coffee_nav_timeout(),
                        "点击重做按钮后未识别到制作画面/菜单/结算页",
                        "coffee_redo_page_failed")
                    continue
            self._fail_with_evidence(
                "咖啡工坊：无法识别当前页面（page=%s，OCR 文案=%s），未发送输入"
                % (page, self._coffee_texts_brief(state)), "coffee_page_unknown")

        returned_home = self._coffee_leave_to_main_world()
        skipped = bool(overflow_skipped and rounds_done == 0)
        skip_reason = "overflow_threshold" if overflow_skipped else ""
        if skipped:
            label = "空闲行程未超上限，已跳过" if returned_home else "空闲行程未超上限，已跳过（未确认主世界）"
        elif overflow_skipped:
            label = "已降至防溢出上限内并回到大世界" if returned_home else "已降至防溢出上限内（未确认主世界）"
        else:
            label = "完成并回到大世界" if returned_home else "完成（未确认主世界）"
        result = self._coffee_summary(
            label,
            settings, rounds_done, failures, claimed, spent, returned_home,
            last_score=last_score, best_score=best_score, scores=scores,
            target_reached=target_reached,
            orders_completed=orders_completed_total,
            cups_attempted=cups_attempted, cups_failed=cups_failed,
            redos=redos, preread_hits=preread_hits,
            skipped=skipped, skip_reason=skip_reason,
            overflow_threshold=settings["overflow_threshold"],
            balance=last_balance)
        self.log_info(result["summary"])
        return result


class CoffeeWorkshopFlowTask(CoffeeFlowMixin, GameTaskBase):
    """咖啡工坊独立任务壳：默认关闭（启用咖啡工坊=False）、任务页隐藏的调试/配置宿主。

    与骨架 `tasks.flow_modules_extra.CoffeeWorkshopTask` 类名不同，各自落独立 configs/<类名>.json；
    本类走 MIT spcoffee 识别核心的完整流程（导航/菜单页已于 2026-12-24 实机取证，局内与结算待验收），
    UI 面板精简为 6 个中文配置键，一条龙运行时自动读取本任务配置。

    run() 不强制要求主世界 HUD：允许从导航页/营业菜单/局内/评分/结算页中途接手，
    由 _run_coffee_workshop 识别页面后继续；开关关闭时只记日志、不 attach、不发输入。
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="咖啡工坊（流程）",
            description="咖啡工坊自动营业（待局内验收）",
            icon="coffee",
            group="活动",
        )
        self.default_config.update({
            "启用咖啡工坊": False,
            "营业模式": "日常营业",
            "最多营业局数": 1,
            "结算处理": "跳过不领奖",
            "领奖行程预算": 0,
            "空闲行程防溢出上限": 0,
            "牛奶打发模式": "精准节拍",
        })
        self.config_description.update({
            "启用咖啡工坊": "独立运行开关（未实机校准，默认关闭）",
            "营业模式": "选择日常营业或峰值营业",
            "最多营业局数": "单次最多连续营业几局",
            "结算处理": "单局结束后跳过退出、领取奖励，或停留在结算页",
            "领奖行程预算": "选择「领取奖励」时最多消耗多少行程点数",
            "空闲行程防溢出上限": "空闲行程余额未超过该保留上限时直接跳过营业；0 表示不跳过",
            "牛奶打发模式": "牛奶打发阶段使用精准节拍或快速连按",
        })
        if not hasattr(self, "config_type") or self.config_type is None:
            self.config_type = {}
        self.config_type.update({
            "营业模式": {"type": "drop_down", "options": ["日常营业", "峰值营业"]},
            "最多营业局数": {"min": 1, "max": 20, "step": 1},
            "结算处理": {
                "type": "drop_down",
                "options": ["跳过不领奖", "领取奖励", "停在结算页"],
                "sub_configs": {"领取奖励": ["领奖行程预算"]},
            },
            "领奖行程预算": {"min": 0, "max": 300, "step": 10},
            "空闲行程防溢出上限": {"min": 0, "max": 300, "step": 10},
            "牛奶打发模式": {"type": "drop_down", "options": ["精准节拍", "快速连按"]},
        })
        self.visible = False

    def run(self):
        if not is_admin():
            raise TaskDisabledException(
                "白银之城的游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        if not (self._cfg_bool("启用咖啡工坊", False) or self._cfg_bool("Run Coffee Workshop", False)):
            self.log_info(
                "咖啡工坊流程未启用（Run Coffee Workshop=False），跳过：未截图、未发送任何输入")
            return None
        with merged_task_config(self, coffee_config_to_runtime(self.config)):
            self._assert_claim_journal_clear()
            self._attach_game()
            result = self._run_coffee_workshop()
            self.log_info("咖啡工坊流程结束：%s" % result.get("summary"))
            return result
