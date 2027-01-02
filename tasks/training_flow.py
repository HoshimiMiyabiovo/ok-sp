"""历练增强流程（TrainingFlowMixin）：按计划选副本/难度、预算/倍率/预留/场次、队列、周本与续战。

职责：
- 读取 tasks/training_plan.py 的纯逻辑计划（plan_rounds/plan_queue），把场景精力与周本剩余
  奖励次数作为输入，按「预算、场次、预留、余额取最严」执行；
- 复用 StaminaFlowMixin（分类/副本/难度/周本入口）与 TrainingClaimFlowMixin（领奖/回执/退出），
  再补上：每轮领奖后核对场景精力与预算、队列逐项切换副本、周本无奖励试炼退出、
  「再来一次」直接续战（默认关闭，走旧回世界链路）；
- 未启用任何增强选项（非周本、不选难度、单倍、不清空体力、1 场、预算 0、预留 0、不续战、无队列）
  时走旧链路 `_run_legacy_training_session`，不额外读取未取证的页面数值，保持旧行为兼容。

未实机验证（PLANNED，全部可配置/离线测试）：
- 历练页/详情页右上角精力读数区域（默认与已取证领奖弹窗同区域 0.75/0.15，但历练页本身未取证）；
- 难度选择：详情页标题解析、最高已解锁阶数来源（配置或场景钩子）、难度选项坐标；
- 重案回顾：详情页「本周可收取奖励次数」、搭档页「开始战斗」、次数已满确认弹窗、
  无奖励试炼退出（ESC/「退出战斗」）、周本奖励点领奖（沿用现有「领取奖励」提示定位）；
- 结算页「再来一次」续战的消耗/语义（默认关闭）。
任何一项读不清/坐标未配置都走 `_fail_with_evidence`，不猜按钮、不放宽判定。

接线现状：已混入 `OneDragonTask`，运行时通过 `tasks/ui_config.py` 读取 `StaminaTask` 的中文 UI
配置（经 `stamina_config_to_runtime` 转成内部键）并驱动 `run_training_session()`。
"""

import time

from tasks import training_dungeons, training_goal, training_plan, training_rules
from tasks.stamina import (
    GOAL_SKIP_LIMIT_TEXT,
    LockedWaypointError,
    TRAINING_FLOW_CONFIG_DESCRIPTION,
    TRAINING_FLOW_DEFAULT_CONFIG,
    WEEKLY_COMPLETE_TEXT,
    WEEKLY_EXIT_TEXT,
)
from tasks.training_claim import (
    DEFAULT_STAMINA_REGEN_TOLERANCE,
    TRAINING_CLAIM_CONFIG_DESCRIPTION,
    TRAINING_CLAIM_DEFAULT_CONFIG,
)
from tasks.training_goal import (
    TRAINING_GOAL_CONFIG_DESCRIPTION,
    TRAINING_GOAL_DEFAULT_CONFIG,
)
from tasks.training_plan import (
    TRAINING_PLAN_CONFIG_DESCRIPTION,
    TRAINING_PLAN_DEFAULT_CONFIG,
)

TRAINING_SESSION_DEFAULT_CONFIG = {}
TRAINING_SESSION_DEFAULT_CONFIG.update(TRAINING_PLAN_DEFAULT_CONFIG)
TRAINING_SESSION_DEFAULT_CONFIG.update(TRAINING_GOAL_DEFAULT_CONFIG)
TRAINING_SESSION_DEFAULT_CONFIG.update(TRAINING_FLOW_DEFAULT_CONFIG)
TRAINING_SESSION_DEFAULT_CONFIG.update(TRAINING_CLAIM_DEFAULT_CONFIG)

TRAINING_SESSION_CONFIG_DESCRIPTION = {}
TRAINING_SESSION_CONFIG_DESCRIPTION.update(TRAINING_PLAN_CONFIG_DESCRIPTION)
TRAINING_SESSION_CONFIG_DESCRIPTION.update(TRAINING_GOAL_CONFIG_DESCRIPTION)
TRAINING_SESSION_CONFIG_DESCRIPTION.update(TRAINING_FLOW_CONFIG_DESCRIPTION)
TRAINING_SESSION_CONFIG_DESCRIPTION.update(TRAINING_CLAIM_CONFIG_DESCRIPTION)

DUNGEON_POLL_SEC = 0.5


class TrainingFlowMixin:
    """历练增强流程驱动：计划 → 逐场进入/战斗/领奖/核对 → 续战或退出。"""

    # ---------------- 小工具 ----------------

    @staticmethod
    def _training_box_text(box):
        return str(getattr(box, "name", box) or "").strip()

    def _training_flow_text(self, key, default):
        value = (getattr(self, "config", None) or {}).get(key)
        if value is None or not str(value).strip():
            return default
        return str(value).strip()

    def _training_progress_text(self):
        getter = getattr(self, "_dungeon_progress_text", None)
        if callable(getter):
            return getter()
        return "未读到副本进度"

    def _read_training_scene_stamina(self):
        """读当前帧右上角场景精力「当前/上限」；读不清返回 None（不猜）。

        区域比例可配（Training Stamina Region X/Y），默认与已取证的领奖弹窗右上角一致；
        历练页/详情页的精力读数尚未在本工程实机取证（PLANNED）。
        """
        self._foreground_frame()
        boxes = self.ocr(log=False) or []
        frame = getattr(self, "frame", None)
        width = height = None
        if frame is not None and getattr(frame, "ndim", 0) >= 2:
            height, width = frame.shape[:2]
        region_x = self._cfg_float("Training Stamina Region X", 0.75)
        region_y = self._cfg_float("Training Stamina Region Y", 0.15)
        texts = []
        for box in boxes:
            if width and height and width > 0 and height > 0:
                cx = box.x + box.width / 2.0
                cy = box.y + box.height / 2.0
                if cx < region_x * width or cy > region_y * height:
                    continue
            texts.append(self._training_box_text(box))
        return training_rules.parse_stamina(texts)

    def _is_legacy_training_config(self):
        """未启用增强参数（非培养目标、非周本、不选难度、单倍、不清体力、1 场、预算/预留为 0、不续战、无队列）时走旧链路。"""
        config = getattr(self, "config", None) or {}
        if training_goal.config_follow_goal(config):
            return False
        category = training_plan.config_category(config)
        if training_dungeons.is_weekly(category):
            return False
        if training_plan.config_select_difficulty(config):
            return False
        if self._training_multiplier_mode() != "single":
            return False
        if training_plan.config_drain_all(config):
            return False
        if self._cfg_int("Training Max Runs", 1) != 1:
            return False
        if self._cfg_int("Training Stamina Budget", 0) != 0:
            return False
        if self._cfg_int("Training Reserve Stamina", 0) != 0:
            return False
        if self._cfg_bool("Training Repeat In Place", False):
            return False
        queue, queue_error = training_plan.normalize_queue(config.get("Training Queue"))
        if queue_error or queue:
            return False
        return True

    # ---------------- 战斗结束等待 / 周本无奖励退出 ----------------

    def _wait_training_dungeon_finished(self, run_index, weekly=False, trial=False):
        """等待副本结束：返回 cleared/revived/complete（周本识别到「历练完成」）。"""
        timeout = max(1, self._cfg_int("Dungeon Timeout", 600))
        deadline = time.time() + timeout
        fight = self._cfg_bool("Fight In Dungeon", True)
        complete_text = self._training_flow_text("Weekly Complete Text", WEEKLY_COMPLETE_TEXT)
        while True:
            self._foreground_frame()
            detect = getattr(self, "_detect_failure_page", None)
            if callable(detect) and detect():
                handle = getattr(self, "_handle_defeat_page", None)
                if callable(handle) and handle(run_index):
                    return "revived"
            if self._is_main_world():
                # 回主世界后 _dungeon_progress 缓存可能停留在 run_combat_round 阻塞前的旧值
                # （如 32 秒前的 7/10、02:03），这里刷新一次当前帧；若主城 HUD 无副本进度条，
                # 日志明确标注「最后读到的副本进度」避免被误读成实时进度。
                update = getattr(self, "_update_dungeon_progress", None)
                if callable(update):
                    update()
                self.log_info(
                    "第 %d 轮副本结束，已回到主世界（最后读到的副本进度：%s）"
                    % (run_index, self._training_progress_text()))
                return "cleared"
            if weekly:
                texts = [self._training_box_text(box) for box in (self.ocr(log=False) or [])]
                if any(complete_text in text for text in texts):
                    self.log_info("第 %d 轮周本战斗完成（识别到「%s」）" % (run_index, complete_text))
                    return "complete"
            if time.time() >= deadline:
                self._fail_with_evidence(
                    "第 %d 轮副本超过 %ds 仍未回到主世界且未识别到失败/完成页（最后读到的副本进度：%s）"
                    % (run_index, timeout, self._training_progress_text()),
                    "training_dungeon_timeout")
            update = getattr(self, "_update_dungeon_progress", None)
            if callable(update):
                update()
            combat_fn = getattr(self, "run_combat_round", None)
            in_combat_fn = getattr(self, "in_combat", None)
            if (fight and callable(combat_fn) and callable(in_combat_fn) and in_combat_fn()):
                combat_fn(max_seconds=self._cfg_float("Max Combat Seconds", 600.0))
            else:
                self._safe_sleep(DUNGEON_POLL_SEC)

    def _leave_weekly_trial(self, run_index):
        """周本无奖励试炼：战斗完成后退出副本回主世界/详情页（PLANNED，文案可配置）。"""
        exit_text = self._training_flow_text("Weekly Exit Text", WEEKLY_EXIT_TEXT)
        timeout = max(1, self._ui_timeout() * 2)
        deadline = time.time() + timeout
        while True:
            self._foreground_frame()
            if self._is_main_world():
                self.log_info("第 %d 轮周本无奖励试炼已退出副本并回到主世界" % run_index)
                return
            dialog_check = getattr(self, "_is_dungeon_dialog", None)
            if callable(dialog_check) and dialog_check():
                self.log_info("第 %d 轮周本无奖励试炼已退出并回到详情页" % run_index)
                self._training_detail_open = True
                return
            boxes = self._find_boxes(exit_text)
            self._ensure_foreground()
            if boxes:
                button = max(boxes, key=lambda box: box.y)
                self.log_info(
                    "第 %d 轮周本无奖励试炼：点击「%s」退出副本（PLANNED）: %s"
                    % (run_index, exit_text, button))
                self.click(button, after_sleep=1.2)
            else:
                self.log_info("第 %d 轮周本无奖励试炼：按 ESC 打开退出菜单（PLANNED）" % run_index)
                self.send_key("esc", after_sleep=1.2)
            if time.time() >= deadline:
                self._fail_with_evidence(
                    "第 %d 轮周本无奖励试炼在 %.0fs 内未确认退出副本（未识别到「%s」或主世界/详情页）"
                    % (run_index, timeout, exit_text),
                    "training_weekly_trial_exit_failed")
            self._safe_sleep(DUNGEON_POLL_SEC)

    # ---------------- 计划 / 账本 ----------------

    def _probe_training_request_for(self, config):
        """对指定配置做结构性预检（不依赖场景值）：用 stamina=0、周本次数=0 探测非法配置/队列。"""
        max_unlocked = self._training_max_unlocked_tier()
        return training_plan.plan_from_config(
            dict(config or {}), stamina=0, max_unlocked=max_unlocked, weekly_reward_remaining=0)

    def _probe_training_request(self):
        """结构性预检（不依赖场景值）：用 stamina=0、周本次数=0 探测非法配置/非法队列。"""
        return self._probe_training_request_for(getattr(self, "config", None))

    def _init_ledger_from_plan(self, plan, weekly_quota):
        ledger = {
            "category": plan.items[0]["category"],
            "dungeon": plan.items[0]["dungeon"],
            "unit": plan.items[0]["unit"],
            "weekly": plan.items[0]["weekly"],
            "mode": plan.multiplier_mode,
            "reserve": plan.reserve,
            "budget_cap": plan.effective_budget,
            "tolerance": max(0, self._cfg_int(
                "Training Stamina Tolerance", DEFAULT_STAMINA_REGEN_TOLERANCE)),
            "max_rounds": len(plan.rounds),
            "spent": 0,
            "rounds_claimed": 0,
            "expected_stamina": plan.stamina,
            "weekly_quota": weekly_quota,
            "weekly_trial": False,
        }
        self._training_ledger = ledger
        return ledger

    def _sync_ledger_round(self, ledger, planned_round):
        ledger["category"] = planned_round.category
        ledger["dungeon"] = planned_round.dungeon
        ledger["unit"] = training_dungeons.training_cost(planned_round.category, planned_round.dungeon)
        ledger["weekly"] = planned_round.weekly
        ledger["weekly_trial"] = bool(planned_round.trial)

    # ---------------- 旧链路（默认配置） ----------------

    def _run_legacy_training_session(self):
        """默认配置走旧链路：与 OneDragonTask._run_dungeon_round 相同的进入/领奖顺序。"""
        self._reset_training_ledger()
        self._open_training_tab()
        self._select_training_category()
        fallback = getattr(self, "_open_dungeon_entry_with_fallback", None)
        if callable(fallback):
            fallback()
        else:
            self._open_dungeon_entry()
        self._approach_open_prompt()
        self._press_open_prompt()
        self._enter_dungeon()
        outcome = self._wait_training_dungeon_finished(1)
        if outcome == "revived":
            return {
                "ok": True, "skipped": False, "legacy": True, "plan": None, "reason": "",
                "claims": [], "revives": [1], "weekly_trial": False, "rounds": 1,
            }
        claim = self._claim_training_reward(1)
        return {
            "ok": True, "skipped": False, "legacy": True, "plan": None, "reason": "",
            "claims": [claim], "revives": [], "weekly_trial": False, "rounds": 1,
        }

    # ---------------- 跟随「培养目标」自动循环 ----------------

    def _goal_session_settings(self, config):
        """校验培养目标会话配置；返回 (goal_scope, mode, max_iterations, effective_budget, reserve)。"""
        goal_scope = training_goal.config_goal_scope(config)
        mode, mult_error = training_plan.normalize_multiplier(
            config.get("Training Multiplier", training_plan.DEFAULT_MULTIPLIER))
        if mult_error:
            self._fail_with_evidence(
                "培养目标模式配置非法，未发送任何输入：%s" % mult_error,
                "training_plan_invalid")
        raw_difficulty = config.get("Training Difficulty", training_plan.DEFAULT_DIFFICULTY)
        _, diff_error = training_plan.normalize_difficulty(raw_difficulty)
        if diff_error:
            self._fail_with_evidence(
                "培养目标模式配置非法，未发送任何输入：%s" % diff_error,
                "training_plan_invalid")
        if training_plan.config_drain_all(config):
            effective_budget = None
            max_iterations = training_plan.MAX_DRAIN_ROUNDS
        else:
            max_runs, runs_error = training_plan._as_int(
                config.get("Training Max Runs", training_plan.DEFAULT_MAX_RUNS),
                training_plan.CONFIG_MAX_RUNS, 1, training_plan.MAX_RUNS_PER_ITEM)
            if runs_error:
                self._fail_with_evidence(
                    "培养目标模式配置非法，未发送任何输入：%s" % runs_error,
                    "training_plan_invalid")
            budget, budget_error = training_plan._as_int(
                config.get("Training Stamina Budget", training_plan.DEFAULT_BUDGET),
                training_plan.CONFIG_BUDGET, 0, training_plan.MAX_BUDGET)
            if budget_error:
                self._fail_with_evidence(
                    "培养目标模式配置非法，未发送任何输入：%s" % budget_error,
                    "training_plan_invalid")
            if max_runs > 1 and budget == 0:
                self._fail_with_evidence(
                    "培养目标多场模式（最大场次 %d）必须填写本轮精力预算 Training Stamina Budget（预算包含首场）"
                    % max_runs, "training_plan_invalid")
            effective_budget = None if (budget == 0 and max_runs == 1) else budget
            max_iterations = max_runs
        reserve, reserve_error = training_plan._as_int(
            config.get("Training Reserve Stamina", training_plan.DEFAULT_RESERVE),
            training_plan.CONFIG_RESERVE, 0, training_plan.MAX_STAMINA)
        if reserve_error:
            self._fail_with_evidence(
                "培养目标模式配置非法，未发送任何输入：%s" % reserve_error,
                "training_plan_invalid")
        fb_probe_cfg, fb_error = training_goal.resolve_goal_fallback_config(
            config,
            remaining_runs=1 if training_plan.config_drain_all(config) else max_iterations,
            remaining_budget=None if effective_budget is None else effective_budget,
        )
        if fb_error:
            self._fail_with_evidence(
                "培养目标兜底配置非法，未发送任何输入：%s" % fb_error,
                "training_plan_invalid")
        if fb_probe_cfg is not None:
            fb_probe = self._probe_training_request_for(fb_probe_cfg)
            if not fb_probe.ok:
                self._fail_with_evidence(
                    "培养目标兜底配置/队列非法，未发送任何输入：%s" % fb_probe.reason,
                    "training_plan_invalid")
            fb_weekly_flags = [item["weekly"] for item in fb_probe.items]
            if any(fb_weekly_flags) and not fb_weekly_flags[0]:
                self._fail_with_evidence(
                    "培养目标兜底队列含重案回顾周本项时必须把周本放在第一项，未发送任何输入",
                    "training_plan_invalid")
        return goal_scope, mode, max_iterations, effective_budget, reserve

    def _new_goal_session_ledger(self, mode, max_iterations, effective_budget, reserve):
        """初始化培养目标会话账本。"""
        self._reset_training_ledger()
        ledger = {
            "category": "",
            "dungeon": "",
            "unit": 30,
            "weekly": False,
            "mode": mode,
            "reserve": reserve,
            "budget_cap": effective_budget,
            "tolerance": max(0, self._cfg_int(
                "Training Stamina Tolerance", DEFAULT_STAMINA_REGEN_TOLERANCE)),
            "max_rounds": max_iterations,
            "spent": 0,
            "rounds_claimed": 0,
            "expected_stamina": None,
            "weekly_quota": None,
            "weekly_trial": False,
        }
        self._training_ledger = ledger
        return ledger

    def _read_goal_scene_stamina(self, ledger):
        """读培养目标模式场景精力并与账本预期核对；读不到/核对失败直接取证停止。"""
        stamina_reading = self._read_training_scene_stamina()
        if stamina_reading is None:
            self._fail_with_evidence(
                "培养目标：未读到历练页右上角场景精力，无法核对预算/预留/余额，未进入副本",
                "training_stamina_unreadable")
        stamina_current, stamina_max = stamina_reading
        if ledger["expected_stamina"] is None:
            ledger["expected_stamina"] = stamina_current
        else:
            ok, reason = training_plan.verify_scene_stamina(
                ledger["expected_stamina"], stamina_current,
                tolerance=ledger["tolerance"])
            if not ok:
                self._fail_with_evidence(
                    "培养目标：领奖后精力核对失败：%s（场景读数 %d/%d，已消耗 %d，预算上限 %s）"
                    % (reason, stamina_current, stamina_max,
                       ledger["spent"], ledger["budget_cap"]),
                    "training_stamina_mismatch")
            if ledger["expected_stamina"] != stamina_current:
                self.log_info(
                    "培养目标：场景精力 %d 与预期 %d 不同但在容差 %d 内，按场景值继续"
                    % (stamina_current, ledger["expected_stamina"], ledger["tolerance"]))
                ledger["expected_stamina"] = stamina_current
        self.log_info("培养目标：场景精力 %d/%d" % stamina_reading)
        return stamina_current

    def _choose_goal_entry(self, overview, *, goal_scope, mode, weekly_exhausted,
                           skip_non_stamina, excluded_keys, stamina_current,
                           remaining_budget, reserve):
        """从总览选本轮目标；周本领奖预算不足且还有普通材料时先排除周本再选。"""
        while True:
            entry, select_reason = training_goal.select_goal_entry(
                overview,
                scope=goal_scope,
                multiplier_mode=mode,
                skip_weekly_exhausted=weekly_exhausted,
                skip_non_stamina=skip_non_stamina,
                excluded_keys=excluded_keys,
            )
            if entry is None:
                return None, select_reason
            mult_val, _, _, cost_reason = training_plan.choose_claim_multiplier(
                mode,
                unit=entry.unit_cost,
                stamina=stamina_current,
                remaining_budget=remaining_budget,
                reserve=reserve,
                weekly=entry.weekly,
            )
            if mult_val != 0:
                return entry, ""
            has_non_weekly = any(
                not item.weekly
                and item.key not in excluded_keys
                and (not item.dungeon or item.dungeon not in excluded_keys)
                for item in overview.actionable
            )
            if entry.weekly and has_non_weekly:
                self.log_info(
                    "培养目标：跳过周本「%s」（%s），继续刷取其他普通材料"
                    % (entry.label, cost_reason))
                excluded_keys.add(entry.key)
                if entry.dungeon:
                    excluded_keys.add(entry.dungeon)
                continue
            return None, cost_reason

    def _prepare_goal_weekly_round(self, entry, resolved_dungeon, *, unit_cost, mode,
                                   weekly_exhausted, stamina_current, remaining_budget,
                                   reserve, ledger, excluded_keys, skip_state):
        """周本进入详情页后的领奖前检查；跳过项统一排除并回主世界。

        返回 (proceed, stop_reason, weekly_exhausted)。proceed=False 且 stop_reason
        非空表示跳过次数达到上限需终止刷本；为空表示本轮已跳过、继续下一轮。
        """
        label = resolved_dungeon or entry.label
        if mode == "double":
            limit = self._skip_goal_entry(
                excluded_keys, skip_state, entry.key, resolved_dungeon,
                "培养目标：详情页确认为周本「%s」，双倍模式跳过并继续普通材料" % label)
            return False, GOAL_SKIP_LIMIT_TEXT if limit else "", weekly_exhausted
        self._training_weekly_quota = None
        quota_now = self._read_weekly_quota()[0]
        if quota_now == 0:
            limit = self._skip_goal_entry(
                excluded_keys, skip_state, entry.key, resolved_dungeon,
                "培养目标：周本「%s」本周奖励次数已满，跳过并继续刷取普通材料" % label)
            return False, GOAL_SKIP_LIMIT_TEXT if limit else "", True
        w_mult, _, _, w_reason = training_plan.choose_claim_multiplier(
            mode,
            unit=unit_cost,
            stamina=stamina_current,
            remaining_budget=remaining_budget,
            reserve=reserve,
            weekly=True,
        )
        if w_mult == 0:
            limit = self._skip_goal_entry(
                excluded_keys, skip_state, entry.key, resolved_dungeon,
                "培养目标：周本「%s」无法领奖（%s），跳过并继续普通材料"
                % (label, w_reason))
            return False, GOAL_SKIP_LIMIT_TEXT if limit else "", weekly_exhausted
        ledger["weekly_quota"] = quota_now
        return True, "", weekly_exhausted

    def _run_cultivation_goal_session(self):
        """读取历练「培养目标」总览页，自动循环刷取未达成材料对应的副本。"""
        config = dict(getattr(self, "config", None) or {})
        goal_scope, mode, max_iterations, effective_budget, reserve = (
            self._goal_session_settings(config))
        ledger = self._new_goal_session_ledger(
            mode, max_iterations, effective_budget, reserve)
        claims = []
        revives = []
        targets_farmed = []
        excluded_keys = set()
        skip_state = {"count": 0}
        weekly_exhausted = False
        stop_reason = ""
        run_index = 0
        round_state = {"stamina_current": None, "remaining_budget": None}
        skip_non_stamina = self._cfg_bool(
            training_goal.CONFIG_GOAL_SKIP_NON_STAMINA, True)
        drain_all = training_plan.config_drain_all(config)
        stop_overview_state = ""
        scroll_unchanged = False
        goal_stopped_unselected = False
        returned_to_main_world = False
        fallback_used = False
        fallback_plan = None
        fallback_stop_code = ""
        fallback_skipped = False
        weekly_trial = False
        warn = getattr(self, "log_warning", None) or self.log_info

        def after_open_tab():
            round_state["stamina_current"] = self._read_goal_scene_stamina(ledger)
            round_state["remaining_budget"] = (
                None if effective_budget is None
                else max(0, effective_budget - ledger["spent"]))

        def select_entry(overview):
            return self._choose_goal_entry(
                overview,
                goal_scope=goal_scope,
                mode=mode,
                weekly_exhausted=weekly_exhausted,
                skip_non_stamina=skip_non_stamina,
                excluded_keys=excluded_keys,
                stamina_current=round_state["stamina_current"],
                remaining_budget=round_state["remaining_budget"],
                reserve=reserve,
            )

        try:
            while run_index < max_iterations:
                chosen_entry, overview, reason = self._open_goal_entry_with_skips(
                    select_entry, excluded_keys, skip_state, after_open_tab=after_open_tab)
                if chosen_entry is None:
                    goal_stopped_unselected = True
                    stop_overview_state = getattr(overview, "state", "") if overview is not None else ""
                    scroll_unchanged = bool(getattr(self, "_goal_scroll_unchanged", False))
                    if overview is not None and overview.state == "unreadable":
                        self._fail_with_evidence(
                            "培养目标总览页无法识别：%s" % overview.reason,
                            "training_goal_unreadable")
                    if reason == GOAL_SKIP_LIMIT_TEXT:
                        stop_reason = reason
                    elif overview is not None and overview.state in ("empty", "completed"):
                        stop_reason = overview.reason
                        self.log_info("培养目标：%s" % stop_reason)
                    else:
                        stop_reason = reason
                        if scroll_unchanged:
                            warn("培养目标：停止筛选（%s）" % stop_reason)
                        else:
                            self.log_info("培养目标：停止筛选（%s）" % stop_reason)
                    break
                self._approach_open_prompt()
                self._press_open_prompt()
                resolved_cat, resolved_dungeon = self._resolve_dungeon_from_dialog()
                is_weekly = training_dungeons.is_weekly(
                    resolved_cat or chosen_entry.category)
                unit_cost = (
                    60 if is_weekly else (
                        training_dungeons.training_cost(resolved_cat, resolved_dungeon)
                        if (resolved_cat and resolved_dungeon) else chosen_entry.unit_cost
                    )
                )
                if is_weekly:
                    proceed, weekly_note, weekly_exhausted = self._prepare_goal_weekly_round(
                        chosen_entry, resolved_dungeon,
                        unit_cost=unit_cost, mode=mode,
                        weekly_exhausted=weekly_exhausted,
                        stamina_current=round_state["stamina_current"],
                        remaining_budget=round_state["remaining_budget"],
                        reserve=reserve, ledger=ledger,
                        excluded_keys=excluded_keys, skip_state=skip_state)
                    if not proceed:
                        if weekly_note:
                            goal_stopped_unselected = True
                            stop_reason = weekly_note
                            break
                        continue
                else:
                    ledger["weekly_quota"] = None
                ledger["category"] = resolved_cat or chosen_entry.category
                ledger["dungeon"] = resolved_dungeon or chosen_entry.dungeon or chosen_entry.label
                ledger["unit"] = unit_cost
                ledger["weekly"] = is_weekly
                ledger["weekly_trial"] = False
                run_index += 1
                self._enter_dungeon()
                self._training_detail_open = False
                outcome = self._wait_training_dungeon_finished(
                    run_index, weekly=is_weekly, trial=False)
                if outcome == "revived":
                    revives.append(run_index)
                    stop_reason = "第 %d 轮战斗失败复苏，本轮未领奖" % run_index
                    self.log_info("培养目标：%s，停止后续循环" % stop_reason)
                    break
                claim = self._claim_training_reward(run_index, repeat=False)
                claims.append(claim)
                targets_farmed.append(ledger["dungeon"])
        finally:
            self._clear_active_training_target()
            self._training_goal_dynamic_target = False

        rounds_done = len(claims) + len(revives)
        stamina_after_goal = int(round_state["stamina_current"] or 0)
        remaining_stamina = max(0, stamina_after_goal - int(reserve))
        remaining_budget = (
            None if effective_budget is None else max(0, effective_budget - ledger["spent"])
        )
        remaining_runs = max(0, max_iterations - rounds_done)
        can_try_fallback = (
            goal_stopped_unselected
            and not revives
            and remaining_runs > 0
            and round_state["stamina_current"] is not None
            and remaining_stamina >= 30
            and (remaining_budget is None or remaining_budget >= 30)
        )
        if can_try_fallback:
            fb_cfg, fb_err = training_goal.resolve_goal_fallback_config(
                config,
                remaining_runs=remaining_runs,
                remaining_budget=remaining_budget,
            )
            if fb_err:
                self._fail_with_evidence(
                    "培养目标兜底配置非法：%s" % fb_err,
                    "training_plan_invalid")
            if fb_cfg is not None:
                fb_desc = fb_cfg.get("Training Queue") or (
                    f"{fb_cfg.get('Training Category')}/{fb_cfg.get('Training Dungeon')}"
                )
                self.log_info(
                    "培养目标无可刷体力副本（%s），切换固定配置「%s」继续清体力（当前场景精力 %d，可用 %d）"
                    % (stop_reason or "无可用目标", fb_desc, stamina_after_goal, remaining_stamina)
                )
                # 跳过次数达上限时会先退回主世界，其余停在历练/培养目标页，直接复用当前页面或重开历练页。
                at_training_tab_now = stop_reason != GOAL_SKIP_LIMIT_TEXT
                if round_state["stamina_current"] > 0 and stop_reason == GOAL_SKIP_LIMIT_TEXT:
                    at_training_tab_now = False
                elif at_training_tab_now and callable(getattr(self, "_is_training_page", None)):
                    # 若当前 mock/画面不在历练页，兜底重进一次历练页
                    try:
                        if self._is_main_world():
                            at_training_tab_now = False
                    except Exception:
                        pass
                fb_res = self._run_planned_training_session(
                    fb_cfg,
                    stamina_current=stamina_after_goal,
                    at_training_tab=at_training_tab_now,
                )
                fallback_used = True
                returned_to_main_world = True
                fallback_plan = fb_res.get("plan")
                fallback_stop_code = str(fb_res.get("stop_code") or "")
                fallback_skipped = bool(fb_res.get("skipped"))
                claims.extend(fb_res.get("claims") or [])
                revives.extend(fb_res.get("revives") or [])
                targets_farmed.extend(fb_res.get("targets") or [])
                weekly_trial = bool(fb_res.get("weekly_trial"))
                fb_reason = str(fb_res.get("reason") or "").strip()
                if fb_res.get("rounds"):
                    stop_reason = fb_reason or (
                        f"培养目标无可用副本（{stop_reason}），已按固定配置补刷 {fb_res['rounds']} 轮"
                        if stop_reason else fb_reason
                    )
                elif fb_reason:
                    stop_reason = f"{stop_reason}；固定配置兜底跳过（{fb_reason}）" if stop_reason else fb_reason
                fb_ledger_stamina = (getattr(self, "_training_ledger", None) or {}).get("expected_stamina")
                if fb_res.get("rounds") and isinstance(fb_ledger_stamina, int):
                    remaining_stamina = max(0, fb_ledger_stamina - int(reserve))
                elif isinstance(fb_res.get("stamina_after"), int):
                    remaining_stamina = max(0, int(fb_res["stamina_after"]) - int(reserve))
                remaining_budget = (
                    None
                    if effective_budget is None
                    else max(
                        0,
                        effective_budget
                        - (ledger["spent"] + int((getattr(self, "_training_ledger", None) or {}).get("spent") or 0)),
                    )
                )

        rounds_done = len(claims) + len(revives) + (1 if weekly_trial else 0)
        # 清空体力模式下若非「无目标/全达成/战斗失败复苏/精力已不足/已执行兜底收官」而提前停本且仍剩至少
        # 1 场普通本精力（30），判定为未清完。未启用兜底且「前一轮已刷出副本、后续轮二次滚动仍无变化」时
        # 直接失败取证，绝不让外层报假 success=True。
        stopped_normally = (
            stop_overview_state in ("empty", "completed")
            or bool(revives)
            or remaining_stamina < 30
            or (remaining_budget is not None and remaining_budget < 30)
            or (fallback_used and (
                not fallback_skipped
                or fallback_stop_code in (
                    "insufficient_stamina",
                    "reserve_reached",
                    "budget_exhausted",
                    "double_insufficient_stamina",
                    "weekly_quota_exhausted",
                    "weekly_trial",
                    "max_runs_reached",
                )
            ))
        )
        stamina_incomplete = bool(drain_all and not stopped_normally)
        if stamina_incomplete:
            warn(
                "培养目标未清完警告：清空体力模式提前停止，仍剩可用精力 %d（场景读数 %d，预留 %d，"
                "已刷 %d 轮，滚动无变化=%s，原因=%s）"
                % (remaining_stamina, stamina_after_goal, reserve,
                   rounds_done, scroll_unchanged, stop_reason or "未知")
            )
            if not fallback_used and scroll_unchanged and rounds_done > 0:
                self._fail_with_evidence(
                    "培养目标未清完：二次滚动复核后清单仍无变化，但清空体力模式仍剩可用精力 %d"
                    "（场景读数 %d，预留 %d，已刷 %d 轮，原因=%s）"
                    % (remaining_stamina, stamina_after_goal, reserve,
                       rounds_done, stop_reason or "未知"),
                    "training_goal_stamina_incomplete",
                )

        if not returned_to_main_world:
            self._training_return_to_main_world()
        return {
            "ok": not stamina_incomplete,
            "skipped": rounds_done == 0,
            "legacy": False,
            "follow_goal": True,
            "goal_scope": goal_scope,
            "fallback_used": fallback_used,
            "targets": targets_farmed,
            "plan": fallback_plan,
            "reason": stop_reason,
            "claims": claims,
            "revives": revives,
            "weekly_trial": weekly_trial,
            "rounds": rounds_done,
            "stamina_incomplete": stamina_incomplete,
            "remaining_stamina": remaining_stamina,
            "scroll_unchanged": scroll_unchanged,
        }

    # ---------------- 主入口与计划执行 ----------------

    def run_training_session(self):
        """执行一次历练会话（默认配置走旧链路；培养目标模式自动循环+固定配置兜底；增强配置按 plan 执行）。"""
        if self._is_legacy_training_config():
            return self._run_legacy_training_session()
        config = dict(getattr(self, "config", None) or {})
        if training_goal.config_follow_goal(config):
            return self._run_cultivation_goal_session()
        return self._run_planned_training_session(config)

    def _run_planned_training_session(
        self,
        config,
        *,
        stamina_current=None,
        at_training_tab=False,
        positioned_at_detail=False,
        weekly_quota=None,
        skip_return_main_world=False,
    ):
        """按计划执行固定副本或队列历练（可复用已打开的历练页与已读取的场景精力）。"""
        original_config = getattr(self, "config", None)
        merged_cfg = dict(original_config) if isinstance(original_config, dict) else {}
        merged_cfg.update(dict(config or {}))
        self.config = merged_cfg
        try:
            probe = self._probe_training_request_for(merged_cfg)
            if not probe.ok:
                self._fail_with_evidence(
                    "历练配置/队列非法，未发送任何输入：%s" % probe.reason, "training_plan_invalid")
            items = list(probe.items)
            weekly_flags = [item["weekly"] for item in items]
            if any(weekly_flags) and not weekly_flags[0]:
                self._fail_with_evidence(
                    "队列含重案回顾周本项时必须把周本放在第一项（需先在周本详情页读取本周剩余奖励次数），"
                    "未发送任何输入", "training_plan_invalid")
            needs_weekly = bool(weekly_flags and weekly_flags[0])
            max_unlocked = self._training_max_unlocked_tier()
            self._reset_training_ledger()
            self._training_detail_open = bool(positioned_at_detail)
            if stamina_current is None:
                if not at_training_tab:
                    self._open_training_tab()
                    at_training_tab = True
                stamina_reading = self._read_training_scene_stamina()
                if stamina_reading is None:
                    self._fail_with_evidence(
                        "未读到历练页右上角场景精力（PLANNED：历练页精力读数未实机取证），"
                        "无法核对预算/预留/余额，未进入副本、未发送领奖输入",
                        "training_stamina_unreadable")
                stamina_current = stamina_reading[0]
                self.log_info("历练：场景精力 %d/%d" % stamina_reading)
            if needs_weekly and weekly_quota is None and not positioned_at_detail:
                if not at_training_tab:
                    self._open_training_tab()
                    at_training_tab = True
                # 第一项是周本：先到详情页读本周剩余奖励次数，再算计划（读不到不猜）。
                set_target = getattr(self, "_set_active_training_target", None)
                if callable(set_target):
                    set_target(items[0]["category"], items[0]["dungeon"])
                self._select_training_category()
                fallback = getattr(self, "_open_dungeon_entry_with_fallback", None)
                if callable(fallback):
                    fallback()
                else:
                    self._open_dungeon_entry()
                self._approach_open_prompt()
                self._press_open_prompt()
                at_training_tab = False
                dialog_check = getattr(self, "_is_dungeon_dialog", None)
                positioned_at_detail = bool(getattr(self, "_training_detail_open", False)) or (
                    callable(dialog_check) and dialog_check())
                self._training_weekly_quota = None
                weekly_quota = self._read_weekly_quota()[0]
            plan = training_plan.plan_from_config(
                merged_cfg, stamina=stamina_current, max_unlocked=max_unlocked,
                weekly_reward_remaining=weekly_quota)
            if not plan.ok:
                self._fail_with_evidence(
                    "历练计划非法，未发送进入/领奖输入：%s" % plan.reason, "training_plan_invalid")
            self.log_info(training_plan.plan_summary(plan))
            if not plan.rounds:
                self.log_info("历练计划 0 场，跳过且不发送进入/领奖输入：%s" % plan.reason)
                if (positioned_at_detail or at_training_tab) and not skip_return_main_world:
                    self._training_return_to_main_world()
                return {
                    "ok": True, "skipped": True, "legacy": False, "plan": plan.as_dict(),
                    "stop_code": plan.stop_code, "stamina_after": stamina_current,
                    "reason": plan.reason, "claims": [], "revives": [], "targets": [],
                    "weekly_trial": False, "rounds": 0,
                }
            ledger = self._init_ledger_from_plan(plan, weekly_quota)
            claims = []
            revives = []
            targets_farmed = []
            trial_done = False
            repeated_into_combat = False
            skipped_locked = set()
            for index, planned in enumerate(plan.rounds):
                run_index = index + 1
                if (planned.category, planned.dungeon) in skipped_locked:
                    self.log_info("跳过已确认传送点未解锁的副本：%s/%s" % (planned.category, planned.dungeon))
                    continue
                self._sync_ledger_round(ledger, planned)
                set_target = getattr(self, "_set_active_training_target", None)
                if callable(set_target):
                    set_target(planned.category, planned.dungeon)
                if not repeated_into_combat:
                    if not (index == 0 and positioned_at_detail):
                        if not at_training_tab:
                            self._open_training_tab()
                            at_training_tab = True
                            scene = self._read_training_scene_stamina()
                            if scene is None:
                                self._fail_with_evidence(
                                    "领奖后未读到历练页场景精力（PLANNED），无法核对实际精力与预算，停止后续场次",
                                    "training_stamina_unreadable")
                            ok, reason = training_plan.verify_scene_stamina(
                                ledger.get("expected_stamina"), scene[0],
                                tolerance=ledger.get("tolerance", 0))
                            if not ok:
                                self._fail_with_evidence(
                                    "领奖后精力核对失败：%s（场景读数 %d/%d，计划已消耗 %d，预算上限 %s）"
                                    % (reason, scene[0], scene[1], ledger.get("spent", 0),
                                       ledger.get("budget_cap")),
                                    "training_stamina_mismatch")
                            if ledger.get("expected_stamina") != scene[0]:
                                self.log_info(
                                    "领奖后场景精力 %d 与计划预期 %d 不同但在容差 %d 内，按场景值继续核对"
                                    % (scene[0], ledger.get("expected_stamina"), ledger.get("tolerance", 0)))
                                ledger["expected_stamina"] = scene[0]
                        self._select_training_category()
                        is_queue_mode = len(plan.items) > 1
                        try:
                            if is_queue_mode:
                                self._open_dungeon_entry()
                            else:
                                fallback = getattr(self, "_open_dungeon_entry_with_fallback", None)
                                if callable(fallback):
                                    switched = fallback()
                                    if switched:
                                        ledger["dungeon"] = switched
                                else:
                                    self._open_dungeon_entry()
                        except LockedWaypointError:
                            if is_queue_mode:
                                self.log_info(
                                    "队列模式：副本 %s/%s 传送点未解锁，跳过该项并继续下一项"
                                    % (planned.category, planned.dungeon))
                                skipped_locked.add((planned.category, planned.dungeon))
                                at_training_tab = True
                                continue
                            raise
                        self._approach_open_prompt()
                        self._press_open_prompt()
                        at_training_tab = False
                        if planned.weekly:
                            # 后续周本场次：在详情页重新读本周次数并按场景值核对计划（读不到不猜）。
                            self._training_weekly_quota = None
                            quota_now = self._read_weekly_quota()[0]
                            if (quota_now == 0) != bool(planned.trial):
                                self._fail_with_evidence(
                                    "重案回顾本周剩余奖励次数（%d）与计划（%s）不一致，停止进入"
                                    % (quota_now, "无奖励试炼" if planned.trial else "领奖场次"),
                                    "training_weekly_quota_changed")
                            ledger["weekly_quota"] = quota_now
                    self._enter_dungeon()
                    self._training_detail_open = False
                if planned.weekly and ledger.get("weekly_quota") is None:
                    ledger["weekly_quota"] = getattr(self, "_training_weekly_quota", None)
                outcome = self._wait_training_dungeon_finished(
                    run_index, weekly=planned.weekly, trial=planned.trial)
                if outcome == "revived":
                    revives.append(run_index)
                    self.log_info(
                        "第 %d 轮战斗失败复苏，本轮未领奖；停止后续计划场次（%s）"
                        % (run_index, training_plan.plan_summary(plan)))
                    repeated_into_combat = False
                    at_training_tab = False
                    break
                if planned.trial:
                    self._leave_weekly_trial(run_index)
                    targets_farmed.append(ledger["dungeon"])
                    trial_done = True
                    repeated_into_combat = False
                    at_training_tab = False
                    break
                next_round = plan.rounds[index + 1] if index + 1 < len(plan.rounds) else None
                repeat = bool(
                    self._training_repeat_in_place() and next_round is not None
                    and not next_round.trial and not planned.trial
                    and next_round.category == planned.category
                    and next_round.dungeon == planned.dungeon)
                claim = self._claim_training_reward(run_index, repeat=repeat)
                claims.append(claim)
                targets_farmed.append(ledger["dungeon"])
                if repeat:
                    repeated_into_combat = True
                    at_training_tab = False
                else:
                    repeated_into_combat = False
                    at_training_tab = False
                    self._training_detail_open = False
            # 收尾：确保回到主世界（最后一场已退出/试炼退出/详情页返回）
            if not skip_return_main_world:
                self._training_return_to_main_world()
            return {
                "ok": True, "skipped": False, "legacy": False, "plan": plan.as_dict(),
                "stop_code": plan.stop_code, "stamina_after": plan.stamina_after,
                "reason": plan.reason, "claims": claims, "revives": revives,
                "targets": targets_farmed, "weekly_trial": trial_done,
                "rounds": len(claims) + len(revives) + (1 if trial_done else 0),
            }
        finally:
            clear_target = getattr(self, "_clear_active_training_target", None)
            if callable(clear_target):
                clear_target()
            self.config = original_config

    def _run_training_session(self):
        return self.run_training_session()
