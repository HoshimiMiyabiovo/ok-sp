"""历练增强流程（TrainingFlowMixin）：按计划选副本/难度、预算/倍率/预留/场次、队列、周本与续战。

职责：
- 读取 tasks/training_plan.py 的纯逻辑计划（plan_rounds/plan_queue），把场景精力与周本剩余
  奖励次数作为输入，按「预算、场次、预留、余额取最严」执行；
- 复用 StaminaFlowMixin（分类/副本/难度/周本入口）与 TrainingClaimFlowMixin（领奖/回执/退出），
  再补上：每轮领奖后核对场景精力与预算、队列逐项切换副本、周本无奖励试炼退出、
  「再来一次」直接续战（默认关闭，走旧回世界链路）；
- 默认配置（日常筹备/实战锻炼/单倍/1 场/预算 0/预留 0/无队列）走旧链路 `_run_legacy_training_session`，
  不额外读取未取证的页面数值，保持旧行为兼容。

未实机验证（PLANNED，全部可配置/离线测试）：
- 历练页/详情页右上角精力读数区域（默认与已取证领奖弹窗同区域 0.75/0.15，但历练页本身未取证）；
- 难度选择：详情页标题解析、最高已解锁阶数来源（配置或场景钩子）、难度选项坐标；
- 重案回顾：详情页「本周可收取奖励次数」、搭档页「开始战斗」、次数已满确认弹窗、
  无奖励试炼退出（ESC/「退出战斗」）、周本奖励点领奖（沿用现有「领取奖励」提示定位）；
- 结算页「再来一次」续战的消耗/语义（默认关闭）。
任何一项读不清/坐标未配置都走 `_fail_with_evidence`，不猜按钮、不放宽判定。

接线（lead 负责改 tasks/one_dragon.py / config.py / task_ui.py）：
1. `from tasks.training_flow import TRAINING_SESSION_DEFAULT_CONFIG, TRAINING_SESSION_CONFIG_DESCRIPTION, TrainingFlowMixin`
2. OneDragonTask 基类加入 TrainingFlowMixin（放在 StaminaFlowMixin/TrainingClaimFlowMixin 之后、BaseCombatTask 之前均可）；
3. `__init__` 里 `self.default_config.update(TRAINING_SESSION_DEFAULT_CONFIG)` 并合并
   `self.config_description.update(TRAINING_SESSION_CONFIG_DESCRIPTION)`；
4. `run()` 的 Run Stamina 分支可替换为 `result = self.run_training_session()`，用 result["claims"]
   更新 `_training_claims`、result["revives"] 更新 `_training_revives`、result["skipped"] 记摘要；
   不接线时旧 `_run_dungeon_round` 循环仍按旧行为工作（分类/副本/难度/周本入口已按配置生效）。
"""

import time

from tasks import training_dungeons, training_plan, training_rules
from tasks.stamina import (
    TRAINING_FLOW_CONFIG_DESCRIPTION,
    TRAINING_FLOW_DEFAULT_CONFIG,
    WEEKLY_COMPLETE_TEXT,
    WEEKLY_EXIT_TEXT,
)
from tasks.training_claim import (
    TRAINING_CLAIM_CONFIG_DESCRIPTION,
    TRAINING_CLAIM_DEFAULT_CONFIG,
)
from tasks.training_plan import (
    TRAINING_PLAN_CONFIG_DESCRIPTION,
    TRAINING_PLAN_DEFAULT_CONFIG,
)

TRAINING_SESSION_DEFAULT_CONFIG = {}
TRAINING_SESSION_DEFAULT_CONFIG.update(TRAINING_PLAN_DEFAULT_CONFIG)
TRAINING_SESSION_DEFAULT_CONFIG.update(TRAINING_FLOW_DEFAULT_CONFIG)
TRAINING_SESSION_DEFAULT_CONFIG.update(TRAINING_CLAIM_DEFAULT_CONFIG)

TRAINING_SESSION_CONFIG_DESCRIPTION = {}
TRAINING_SESSION_CONFIG_DESCRIPTION.update(TRAINING_PLAN_CONFIG_DESCRIPTION)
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
        """默认配置（旧行为）：日常筹备/实战锻炼、单倍、1 场、预算 0、预留 0、无队列、无难度选择、不续战。"""
        config = getattr(self, "config", None) or {}
        category = training_plan.config_category(config)
        if training_dungeons.is_weekly(category):
            return False
        if training_plan.config_select_difficulty(config):
            return False
        if self._training_multiplier_mode() != "single":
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

    def _training_return_to_main_world(self):
        """收尾回主世界：优先复用 TodoDailyFlowMixin._return_to_main_world，否则 ESC + 确认。"""
        helper = getattr(self, "_return_to_main_world", None)
        if callable(helper):
            helper()
            return
        self._foreground_frame()
        if self._is_main_world():
            return
        self._ensure_foreground()
        self.send_key("esc", after_sleep=1.5)
        if not self._wait_main_world(max(1, self._ui_timeout())):
            self._fail_with_evidence("历练结束收尾未能确认回到主世界", "training_return_world_failed")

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
                self.log_info(
                    "第 %d 轮副本结束，已回到主世界（%s）"
                    % (run_index, self._training_progress_text()))
                return "cleared"
            if weekly:
                texts = [self._training_box_text(box) for box in (self.ocr(log=False) or [])]
                if any(complete_text in text for text in texts):
                    self.log_info("第 %d 轮周本战斗完成（识别到「%s」）" % (run_index, complete_text))
                    return "complete"
            if time.time() >= deadline:
                self._fail_with_evidence(
                    "第 %d 轮副本超过 %ds 仍未回到主世界且未识别到失败/完成页（%s）"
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

    def _probe_training_request(self):
        """结构性预检（不依赖场景值）：用 stamina=0、周本次数=0 探测非法配置/非法队列。"""
        config = dict(getattr(self, "config", None) or {})
        max_unlocked = self._training_max_unlocked_tier()
        probe = training_plan.plan_from_config(
            config, stamina=0, max_unlocked=max_unlocked, weekly_reward_remaining=0)
        return probe

    def _init_ledger_from_plan(self, plan, weekly_quota):
        ledger = {
            "category": plan.items[0]["category"],
            "dungeon": plan.items[0]["dungeon"],
            "unit": plan.items[0]["unit"],
            "weekly": plan.items[0]["weekly"],
            "mode": plan.multiplier_mode,
            "reserve": plan.reserve,
            "budget_cap": plan.effective_budget,
            "tolerance": max(0, self._cfg_int("Training Stamina Tolerance", 0)),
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

    # ---------------- 主入口 ----------------

    def run_training_session(self):
        """执行一次历练会话（默认配置走旧链路；增强配置按 plan 执行并返回结果 dict）。"""
        if self._is_legacy_training_config():
            return self._run_legacy_training_session()
        config = dict(getattr(self, "config", None) or {})
        probe = self._probe_training_request()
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
        self._training_detail_open = False
        self._open_training_tab()
        stamina_reading = self._read_training_scene_stamina()
        if stamina_reading is None:
            self._fail_with_evidence(
                "未读到历练页右上角场景精力（PLANNED：历练页精力读数未实机取证），"
                "无法核对预算/预留/余额，未进入副本、未发送领奖输入",
                "training_stamina_unreadable")
        stamina_current = stamina_reading[0]
        self.log_info("历练：场景精力 %d/%d" % stamina_reading)
        weekly_quota = None
        positioned_at_detail = False
        at_training_tab = True
        if needs_weekly:
            # 第一项是周本：先到详情页读本周剩余奖励次数，再算计划（读不到不猜）。
            self._select_training_category()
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
            config, stamina=stamina_current, max_unlocked=max_unlocked,
            weekly_reward_remaining=weekly_quota)
        if not plan.ok:
            self._fail_with_evidence(
                "历练计划非法，未发送进入/领奖输入：%s" % plan.reason, "training_plan_invalid")
        self.log_info(training_plan.plan_summary(plan))
        if not plan.rounds:
            self.log_info("历练计划 0 场，跳过且不发送进入/领奖输入：%s" % plan.reason)
            if positioned_at_detail:
                self._training_return_to_main_world()
            return {
                "ok": True, "skipped": True, "legacy": False, "plan": plan.as_dict(),
                "reason": plan.reason, "claims": [], "revives": [], "weekly_trial": False,
                "rounds": 0,
            }
        ledger = self._init_ledger_from_plan(plan, weekly_quota)
        claims = []
        revives = []
        trial_done = False
        repeated_into_combat = False
        for index, planned in enumerate(plan.rounds):
            run_index = index + 1
            self._sync_ledger_round(ledger, planned)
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
                    self._open_dungeon_entry()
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
            if repeat:
                repeated_into_combat = True
                at_training_tab = False
            else:
                repeated_into_combat = False
                at_training_tab = False
                self._training_detail_open = False
        # 收尾：确保回到主世界（最后一场已退出/试炼退出/详情页返回）
        self._training_return_to_main_world()
        return {
            "ok": True, "skipped": False, "legacy": False, "plan": plan.as_dict(),
            "reason": plan.reason, "claims": claims, "revives": revives,
            "weekly_trial": trial_done, "rounds": len(claims) + len(revives) + (1 if trial_done else 0),
        }

    def _run_training_session(self):
        return self.run_training_session()
