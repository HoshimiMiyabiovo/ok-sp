"""白银之城「自动悬赏」子流程与任务壳（offline/planned，默认关闭，尚未实机验证）。

流程（参考 Xicheng-Z/ok-sp 的「自动悬赏」能力；
**本仓库尚无悬赏板实机截图与模板，严禁付费刷新/购买次数；默认仅允许战斗类「巡街清剿」，
遇到证物追回/推理提交界面立即安全中止交还手动，避免拖错证物扣信誉分**）：
1. 有界循环（最多 `最多完成轮数` 轮，且受会话超时限制）：
   - 主世界 → ESC → 打开悬赏板（`悬赏`/`悬赏令`/`猎魔团`/`委托板`）→ 解析 `BountyBoardView`；
   - `block_risk`：命中付费刷新/购买次数等风险词立即失败中止；
   - `claim_all` / `claim`：写 `ActionJournal(module_id=auto_bounty, action_id=claim_bounty)` →
     点击领取 → 核验「已获得」浮层（关闭）或按钮消失 → confirm；
   - `accept`：写 `ActionJournal(module_id=auto_bounty, action_id=accept_bounty)` →
     点击接取 → 核验状态变为「进行中/前往/追踪」或剩余次数 -1 → confirm；
   - `track`：点击前往/追踪 → 地图页点「快速移动」（未解锁加入排除列表退回悬赏板换下一张）→
     回主世界驱动自动战斗（`_bounty_combat_runner` 回调或宿主 `run_combat_round()`）；
     只有观察到通关回执（OCR 命中 `BOUNTY_COMPLETE_TEXTS`，或注入回调显式返回 `completed`）
     才计为完成——战斗回合结束、未启用自动战斗、超时都不计完成，超时/无法核验走
     `_fail_with_evidence`（截图 + 全量 OCR）失败退出；途中命中证物提交/逻辑链页面立刻安全中止交还手动；
     命中「战斗失败」页则记失败退出本轮；
   - `done` / `skip`：记日志结束；
2. ESC 退回确认主世界。

MRO 约定：混入 `OneDragonTask` 时所有辅助方法统一以 `_bounty_` 开头，不定义 `run()`。
"""

import time

from ok import TaskDisabledException
from ok.util.process import is_admin

from tasks import bounty_rules
from tasks.combat.base_task import BaseCombatTask
from tasks.framework.evidence import EvidenceLevel
from tasks.mail import ESC_MENU_MARKER_TEXTS
from tasks.task_ui import apply_task_ui
from tasks.ui_config import (
    BOUNTY_CATEGORY_MODE_LABELS,
    bounty_config_to_runtime,
    merged_task_config,
)

BOUNTY_GATE_KEY = "Run Auto Bounty"
ESC_SETTLE_SEC = 1.5
MAX_ESC_RETRIES = 3
MAX_EXIT_ESCAPES = 4
DEFAULT_RECEIPT_TIMEOUT = 8.0
DEFAULT_OVERLAY_TIMEOUT = 5.0
DEFAULT_COMBAT_TIMEOUT = 300.0
DEFAULT_SESSION_TIMEOUT = 900.0
QUICK_MOVE_TEXT = "快速移动"
LOCKED_WAYPOINT_TEXTS = ("追踪", "未解锁", "暂未解锁")
FAILURE_PAGE_TEXT = "战斗失败"
BOUNTY_COMBAT_OUTCOMES = ("completed", "failed", "locked", "manual_evidence", "tracked")

BOUNTY_UI_DEFAULT_CONFIG = {
    "启用自动悬赏": False,
    "允许悬赏类型": BOUNTY_CATEGORY_MODE_LABELS[0],
    "最高接取星级": 3,
    "最多完成轮数": 3,
    "自动领取已完成奖励": True,
    "自动战斗": True,
    "跳过门槛不足悬赏": True,
}

BOUNTY_UI_CONFIG_DESCRIPTION = {
    "启用自动悬赏": "是否自动接取并执行悬赏任务；严禁付费刷新，尚未实机校准，默认关闭",
    "允许悬赏类型": "限制自动接取的悬赏类型；证物追回默认不自动接取以防误判扣信誉",
    "最高接取星级": "允许自动接取的最高星级（1–5 星）",
    "最多完成轮数": "单次运行最多处理的悬赏轮数上限（1–10 轮）",
    "自动领取已完成奖励": "打开悬赏板时优先领取已完成的悬赏奖励",
    "自动战斗": "前往悬赏地点后是否调用自动战斗框架完成清剿",
    "跳过门槛不足悬赏": "识别到处决值/修为/战力不足警告时自动跳过该悬赏",
}

BOUNTY_UI_CONFIG_TYPE = {
    "允许悬赏类型": {
        "type": "drop_down",
        "options": list(BOUNTY_CATEGORY_MODE_LABELS),
    },
    "最高接取星级": {"min": 1, "max": 5, "step": 1},
    "最多完成轮数": {"min": 1, "max": 10, "step": 1},
}


class BountyFlowMixin:
    """自动悬赏子流程（悬赏板解析 → 领奖/接取/追踪 → 自动战斗 → 回主世界）。"""

    evidence = EvidenceLevel.PLANNED

    # ---------------- 配置读取 ----------------

    def _bounty_allowed_categories(self):
        mode = str((getattr(self, "config", None) or {}).get("Bounty Category Mode") or "patrol_only").strip()
        if mode == "patrol_and_boss":
            return (bounty_rules.BOUNTY_CAT_PATROL, bounty_rules.BOUNTY_CAT_BOSS)
        if mode == "all_combat":
            return (bounty_rules.BOUNTY_CAT_PATROL, bounty_rules.BOUNTY_CAT_BOSS)
        return (bounty_rules.BOUNTY_CAT_PATROL,)

    def _bounty_max_stars(self):
        return max(1, min(5, self._cfg_int("Bounty Max Stars", 3)))

    def _bounty_max_rounds(self):
        return max(1, min(10, self._cfg_int("Bounty Max Rounds", 3)))

    def _bounty_allow_claim(self):
        return self._cfg_bool("Bounty Auto Claim", True)

    def _bounty_auto_combat(self):
        return self._cfg_bool("Bounty Auto Combat", True)

    def _bounty_skip_warning(self):
        return self._cfg_bool("Bounty Skip Threshold Warning", True)

    def _bounty_receipt_timeout(self):
        return max(1.0, self._cfg_float("Bounty Receipt Timeout", DEFAULT_RECEIPT_TIMEOUT))

    def _bounty_session_timeout(self):
        return max(30.0, self._cfg_float("Bounty Session Timeout", DEFAULT_SESSION_TIMEOUT))

    # ---------------- 取帧与视图解析 ----------------

    def _bounty_frame_size(self):
        frame = getattr(self, "frame", None)
        if frame is None or getattr(frame, "ndim", 0) < 2:
            return None
        height, width = frame.shape[:2]
        if width <= 0 or height <= 0:
            return None
        return (width, height)

    def _bounty_read_view(self):
        self._foreground_frame()
        size = self._bounty_frame_size()
        if size is None:
            return bounty_rules.BountyBoardView(frame_valid=False)
        boxes = list(self.ocr(log=False) or [])
        return bounty_rules.parse_bounty_board(boxes, size)

    # ---------------- 入口与退出 ----------------

    def _bounty_open_esc_menu(self):
        self._ensure_foreground()
        self.log_info("自动悬赏：按 ESC 打开菜单")
        self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
        for attempt in range(MAX_ESC_RETRIES):
            deadline = time.time() + max(1, self._ui_timeout())
            while True:
                self._foreground_frame()
                if all(self._find_boxes(text) for text in ESC_MENU_MARKER_TEXTS):
                    return
                if time.time() >= deadline:
                    break
                self._safe_sleep(1)
            if attempt + 1 < MAX_ESC_RETRIES:
                self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
        self._fail_with_evidence("自动悬赏：按 ESC 后未识别到 ESC 菜单", "bounty_esc_menu_failed")

    def _bounty_open_board(self):
        self._foreground_frame()
        current = self._bounty_read_view()
        if current.on_page:
            return current
        self._bounty_open_esc_menu()
        entry_box = None
        for entry in bounty_rules.BOUNTY_ENTRY_TEXTS:
            hits = self._find_boxes_containing(entry)
            if hits:
                entry_box = hits[0]
                break
        if entry_box is None:
            self._fail_with_evidence(
                f"自动悬赏：ESC 菜单中未识别到入口（{'/'.join(bounty_rules.BOUNTY_ENTRY_TEXTS)}）",
                "bounty_entry_missing",
            )
        self.log_info(f"自动悬赏：点击入口「{getattr(entry_box, 'name', '')}」")
        self._ensure_foreground()
        self.click(entry_box, after_sleep=ESC_SETTLE_SEC)
        deadline = time.time() + max(1, self._ui_timeout())
        while True:
            view = self._bounty_read_view()
            if view.on_page:
                return view
            if time.time() >= deadline:
                self._fail_with_evidence("自动悬赏：点击入口后未确认进入悬赏板", "bounty_page_failed")
            self._safe_sleep(0.5)

    def _bounty_leave_to_main_world(self):
        if not self._main_world_features():
            return
        if self._wait_main_world(1):
            return
        for attempt in range(1, MAX_EXIT_ESCAPES + 1):
            self._ensure_foreground()
            self.log_info(f"自动悬赏：按 ESC 返回主世界（{attempt}/{MAX_EXIT_ESCAPES}）")
            self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
            if self._wait_main_world(max(1, self._ui_timeout())):
                return
        self._fail_with_evidence("自动悬赏：结束后未能确认回到主世界", "bounty_return_world_failed")

    # ---------------- 领奖、接取、追踪战斗 ----------------

    def _bounty_close_reward_overlay(self):
        self._ensure_foreground()
        hints = self._find_boxes_containing(bounty_rules.BOUNTY_DISMISS_TEXT)
        if hints:
            self.click(hints[0], after_sleep=ESC_SETTLE_SEC)
        else:
            blank = self.box_of_screen(0.48, 0.76, width=0.04, height=0.04, name="bounty_reward_blank")
            self.click(blank, after_sleep=ESC_SETTLE_SEC)
        deadline = time.time() + DEFAULT_OVERLAY_TIMEOUT
        while True:
            view = self._bounty_read_view()
            if not view.reward_overlay:
                return
            if time.time() >= deadline:
                self._fail_with_evidence("自动悬赏：奖励浮层未能关闭", "bounty_reward_overlay_stuck")
            self._safe_sleep(0.4)

    def _bounty_execute_claim(self, decision):
        self._assert_claim_journal_clear()
        self._ensure_foreground()
        target_label = decision.card.title if decision.card else "claim_all"
        token = self._begin_claim(
            module_id="auto_bounty",
            action_id="claim_bounty",
            expected_page="悬赏板",
            target_key=target_label,
            expected_effect="点击领取后出现「已获得」浮层或领取按钮消失",
        )
        try:
            self.click(decision.box, after_sleep=ESC_SETTLE_SEC)
        except Exception:
            self._mark_claim_uncertain(token, "点击悬赏领取按钮过程中抛出异常，结果未知")
            raise
        deadline = time.time() + self._bounty_receipt_timeout()
        while True:
            after = self._bounty_read_view()
            if after.reward_overlay:
                self._confirm_claim(token, "悬赏领奖回执：识别到「已获得」浮层")
                self._bounty_close_reward_overlay()
                return "reward"
            still_claim_all = decision.action == "claim_all" and after.claim_all_box is not None
            still_card = (
                decision.action == "claim"
                and decision.card is not None
                and any(
                    c.title == decision.card.title and c.status == "claimable"
                    for c in after.cards
                )
            )
            if after.frame_valid and after.on_page and not still_claim_all and not still_card:
                self._confirm_claim(token, "悬赏领奖回执：领取按钮消失")
                return "gone"
            if time.time() >= deadline:
                self._mark_claim_uncertain(token, "点击悬赏领取后未确认浮层或按钮消失")
                self._fail_with_evidence(
                    "自动悬赏：点击领取后回执超时，保留待核验记录且不重复点击",
                    "bounty_claim_unverified",
                )
            self._safe_sleep(0.4)

    def _bounty_execute_accept(self, decision, before_quota):
        self._assert_claim_journal_clear()
        self._ensure_foreground()
        card = decision.card
        token = self._begin_claim(
            module_id="auto_bounty",
            action_id="accept_bounty",
            expected_page="悬赏板",
            target_key=card.title if card else "accept",
            expected_effect="点击接取后卡片变为进行中/追踪或剩余次数减少",
        )
        try:
            self.click(decision.box, after_sleep=ESC_SETTLE_SEC)
        except Exception:
            self._mark_claim_uncertain(token, "点击接取悬赏过程中抛出异常，结果未知")
            raise
        deadline = time.time() + self._bounty_receipt_timeout()
        while True:
            after = self._bounty_read_view()
            quota_dropped = (
                before_quota is not None
                and after.remaining_quota is not None
                and after.remaining_quota < before_quota
            )
            became_active = card is not None and any(
                c.title == card.title and c.status == "in_progress"
                for c in after.cards
            )
            if quota_dropped or became_active:
                detail = "剩余次数减少" if quota_dropped else "状态变为进行中"
                self._confirm_claim(token, f"悬赏接取回执：{detail}")
                return True
            if time.time() >= deadline:
                self._mark_claim_uncertain(token, "点击接取悬赏后未确认进行中状态或次数减少")
                self._fail_with_evidence(
                    "自动悬赏：点击接取后回执超时，保留待核验记录且不重复点击",
                    "bounty_accept_unverified",
                )
            self._safe_sleep(0.4)

    def _bounty_execute_track_and_fight(self, decision):
        """追踪悬赏并执行战斗。

        返回 `'completed'` 只在观察到通关回执时：OCR 命中 `BOUNTY_COMPLETE_TEXTS`，
        或注入的 `_bounty_combat_runner` 显式返回 `'completed'`。另返回 `'failed'`
        （「战斗失败」页）/ `'locked'`（传送点未解锁）/ `'manual_evidence'`
        （证物提交界面）/ `'tracked'`（关闭自动战斗，只完成追踪，不计完成）。
        战斗回合结束、未触发战斗、战斗超时都不算完成；超时/无法核验走
        `_fail_with_evidence` 保存截图 + 全量 OCR 后失败，不放宽判定。
        """
        self._ensure_foreground()
        self.click(decision.box, after_sleep=ESC_SETTLE_SEC)

        quick_move_clicked = False
        locked_hits = 0
        deadline = time.time() + max(1, self._ui_timeout())
        while True:
            self._foreground_frame()
            boxes = list(self.ocr(log=False) or [])
            texts = [str(getattr(b, "name", "") or "").strip() for b in boxes]
            if bounty_rules.is_evidence_submission_screen(texts):
                self.log_info("自动悬赏：检测到证物提交/推理界面，安全中止交还手动")
                return "manual_evidence"
            if self._is_main_world():
                break
            quick_hits = [b for b in boxes if QUICK_MOVE_TEXT in str(getattr(b, "name", "") or "")]
            if not quick_move_clicked and quick_hits:
                self._ensure_foreground()
                self.click(max(quick_hits, key=lambda b: float(b.y)), after_sleep=ESC_SETTLE_SEC)
                quick_move_clicked = True
                locked_hits = 0
                deadline = time.time() + max(1, self._ui_timeout())
                continue
            if not quick_hits and any(kw in t for t in texts for kw in LOCKED_WAYPOINT_TEXTS):
                locked_hits += 1
                if locked_hits >= 2:
                    self.log_info("自动悬赏：悬赏目标传送点未解锁，跳过该悬赏")
                    return "locked"
            else:
                locked_hits = 0
            if time.time() >= deadline:
                self._fail_with_evidence("自动悬赏：追踪悬赏后未能到达主世界", "bounty_track_timeout")
            self._safe_sleep(0.5)

        if not self._bounty_auto_combat():
            self.log_info("自动悬赏：已关闭自动战斗，仅完成追踪（不计通关）")
            return "tracked"

        custom_runner = getattr(self, "_bounty_combat_runner", None)
        if callable(custom_runner):
            outcome = str(custom_runner(decision.card) or "").strip()
            if outcome not in BOUNTY_COMBAT_OUTCOMES:
                self._fail_with_evidence(
                    f"自动悬赏：战斗回调返回未识别结果「{outcome or '空'}」——必须显式返回"
                    f"{'/'.join(BOUNTY_COMBAT_OUTCOMES)} 之一，不放宽为完成",
                    "bounty_combat_unverified",
                )
            return outcome

        combat_timeout = max(10.0, self._cfg_float("Max Combat Seconds", DEFAULT_COMBAT_TIMEOUT))
        combat_deadline = time.time() + combat_timeout
        while True:
            self._foreground_frame()
            texts = [str(getattr(b, "name", "") or "").strip() for b in (self.ocr(log=False) or [])]
            if bounty_rules.is_evidence_submission_screen(texts):
                self.log_info("自动悬赏：战斗期间出现证物提交/推理界面，安全中止交还手动")
                return "manual_evidence"
            if any(FAILURE_PAGE_TEXT in t for t in texts):
                self.log_info("自动悬赏：检测到「战斗失败」页，停止本轮悬赏")
                return "failed"
            if any(kw in t for t in texts for kw in bounty_rules.BOUNTY_COMPLETE_TEXTS):
                return "completed"
            if time.time() >= combat_deadline:
                self._fail_with_evidence(
                    f"自动悬赏：追踪后 {combat_timeout:.0f}s 内未观察到通关回执"
                    f"（{'/'.join(bounty_rules.BOUNTY_COMPLETE_TEXTS)}），不判定为完成",
                    "bounty_combat_unverified",
                )
            in_combat_fn = getattr(self, "in_combat", None)
            run_combat_fn = getattr(self, "run_combat_round", None)
            if callable(in_combat_fn) and callable(run_combat_fn) and in_combat_fn():
                remaining = max(1.0, combat_deadline - time.time())
                self.log_info("自动悬赏：进入自动战斗，等待战斗结束后继续核验通关回执")
                ran = run_combat_fn(max_seconds=min(combat_timeout, remaining))
                if not ran:
                    self.log_info("自动悬赏：战斗回合未执行动作（未识别到队伍或不在战斗），继续等待通关回执")
                continue
            self._safe_sleep(0.5)

    # ---------------- 公开入口 ----------------

    def _run_auto_bounty(self):
        """执行自动悬赏；开关关闭时不发任何输入。"""
        if not self._cfg_bool(BOUNTY_GATE_KEY, False):
            self.log_info(f"{BOUNTY_GATE_KEY}=False：跳过自动悬赏")
            return "未启用"
        self._assert_claim_journal_clear()
        max_rounds = self._bounty_max_rounds()
        max_stars = self._bounty_max_stars()
        allowed = self._bounty_allowed_categories()
        allow_claim = self._bounty_allow_claim()
        skip_warn = self._bounty_skip_warning()
        session_deadline = time.time() + self._bounty_session_timeout()

        excluded_titles = set()
        claimed = 0
        accepted = 0
        completed = 0
        stop_note = ""

        for _ in range(max_rounds * 3):
            if time.time() >= session_deadline:
                stop_note = "达到会话超时上限"
                break
            view = self._bounty_open_board()
            decision = bounty_rules.decide_bounty_action(
                view,
                max_stars=max_stars,
                allowed_categories=allowed,
                allow_claim=allow_claim,
                skip_threshold_warning=skip_warn,
                excluded_titles=excluded_titles,
            )
            self.log_info(f"自动悬赏：决策={decision.action}（{decision.reason}）")
            if decision.action == "unreadable":
                self._fail_with_evidence(f"自动悬赏：悬赏板不可读——{decision.reason}", "bounty_unreadable")
            if decision.action == "block_risk":
                self._fail_with_evidence(f"自动悬赏：{decision.reason}，已拦截不发送输入", "bounty_risk_blocked")
            if decision.action in ("done", "skip"):
                stop_note = decision.reason
                break
            if decision.action in ("claim_all", "claim"):
                self._bounty_execute_claim(decision)
                claimed += 1
                continue
            if decision.action == "accept":
                self._bounty_execute_accept(decision, view.remaining_quota)
                accepted += 1
                continue
            if decision.action == "track":
                outcome = self._bounty_execute_track_and_fight(decision)
                if outcome == "manual_evidence":
                    stop_note = "遇到证物提交界面，已安全停止交还手动"
                    break
                if outcome == "failed":
                    stop_note = "悬赏战斗失败，已停止后续悬赏"
                    break
                if outcome == "locked":
                    if decision.card is not None:
                        excluded_titles.add(decision.card.title)
                    continue
                if outcome == "tracked":
                    stop_note = "已追踪悬赏但未启用自动战斗，未判定完成（交还手动）"
                    break
                if outcome != "completed":
                    self._fail_with_evidence(
                        f"自动悬赏：追踪流程返回未识别结果「{outcome}」，不判定完成",
                        "bounty_outcome_unverified",
                    )
                completed += 1
                if completed >= max_rounds:
                    stop_note = f"已完成 {completed} 轮上限"
                    break

        self._bounty_leave_to_main_world()
        parts = []
        if claimed:
            parts.append(f"领奖 {claimed} 次")
        if accepted:
            parts.append(f"接取 {accepted} 张")
        if completed:
            parts.append(f"执行 {completed} 轮")
        if stop_note:
            parts.append(stop_note)
        return "，".join(parts) if parts else "无可处理悬赏"


class AutoBountyTask(BountyFlowMixin, BaseCombatTask):
    """自动悬赏独立调试壳（任务页隐藏；默认关闭）。"""

    evidence = EvidenceLevel.PLANNED

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="自动悬赏",
            description="悬赏接取清剿与领奖闭环",
            icon="tasks",
            group="日常",
        )
        self.default_config.update(dict(BOUNTY_UI_DEFAULT_CONFIG))
        self.config_description.update(dict(BOUNTY_UI_CONFIG_DESCRIPTION))
        if not hasattr(self, "config_type") or self.config_type is None:
            self.config_type = {}
        self.config_type.update({k: dict(v) for k, v in BOUNTY_UI_CONFIG_TYPE.items()})
        self.visible = False

    def run(self):
        if not is_admin():
            raise TaskDisabledException(
                "白银之城的游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        with merged_task_config(self, bounty_config_to_runtime(self.config)):
            if not self._cfg_bool(BOUNTY_GATE_KEY, False):
                self.log_info(f"{BOUNTY_GATE_KEY}=False：跳过自动悬赏")
                return
            self._assert_claim_journal_clear()
            self._attach_game()
            self._ensure_main_world("自动悬赏", "bounty_not_main_world")
            result = self._run_auto_bounty()
            self.log_info(f"自动悬赏完成：{result}")
