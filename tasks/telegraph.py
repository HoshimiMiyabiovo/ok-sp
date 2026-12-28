"""白银之城「每日发报」子流程与任务壳（offline/planned，默认关闭，页面已实机取证）。

流程（参考 MaaSilverPalace 的「每日发报：L 形拖拽 4 栏讯息并交付领奖」；
**2026-12-28 实机取证（1920x1080）**：入口不在 ESC 菜单第一页，而是主世界 ESC →
菜单右缘翻页箭头（按住 Alt 显示光标 + Pynput 慢点，约 (1660,530)）切到第二页 → 点
「发报」(约 (316,588)) → 发报页（收益预估 20000 / 待选讯息 / 4 个「＋」空栏 /
未完成版面选稿 / 阅览往期）；`启用每日发报` / `Run Daily Telegraph` 默认 False，
关闭时不发送任何输入；拖拽/交付/领奖仍未实机验证**）：
1. 主世界 → ESC → 翻到第二页点「发报」入口 → 等待发报页面；
2. 检测付费/购买等风险文案（命中直接中止），检测今日已发报/无讯息（跳过）；
3. 有界循环逐栏将待拖讯息按 L 形路径（`GameTaskBase.drag_path`）拖入 4 个空栏位，
   每拖一栏重取帧核验 `verify_slot_filled`，失败按 `单栏拖拽重试次数` 重试；
4. 4 栏填满后写 `ActionJournal`（`module_id=daily_telegraph, action_id=deliver_telegraph`），
   点击交付按钮 → 核验「已获得」浮层或已发报标记 → confirm 并关闭浮层；
5. 若开启 `交付后自动领奖` 且页面出现独立「领取奖励」按钮，再经 `ActionJournal` 领取；
6. ESC 退回并确认回到主世界。

MRO 约定：混入 `OneDragonTask` 时所有辅助方法统一以 `_telegraph_` 开头，不定义 `run()`。
"""

import re
import time

from ok import TaskDisabledException
from ok.util.process import is_admin

from tasks import telegraph_rules
from tasks.framework.evidence import EvidenceLevel
from tasks.game_base import GameTaskBase, build_l_drag_waypoints
from tasks.mail import ESC_MENU_MARKER_TEXTS
from tasks.task_ui import apply_task_ui
from tasks.ui_config import (
    TELEGRAPH_DRAG_MODE_LABELS,
    merged_task_config,
    telegraph_config_to_runtime,
)

TELEGRAPH_GATE_KEY = "Run Daily Telegraph"
ESC_SETTLE_SEC = 1.5
MAX_ESC_RETRIES = 3
MAX_EXIT_ESCAPES = 4
DEFAULT_UI_TIMEOUT = 15
DEFAULT_RECEIPT_TIMEOUT = 8.0
DEFAULT_OVERLAY_TIMEOUT = 5.0
DEFAULT_DRAG_RETRIES = 2
DEFAULT_MAX_TOTAL_DRAGS = 12
# 2026-12-28 实机 1920x1080：ESC 菜单右缘翻页箭头中心 (1660,530)；入口「发报」在第二页。
ESC_MENU_NEXT_PAGE_RATIO = (0.8646, 0.4907)
ESC_MENU_NEXT_PAGE_WIDTH = 0.030
ESC_MENU_NEXT_PAGE_HEIGHT = 0.050

TELEGRAPH_UI_DEFAULT_CONFIG = {
    "启用每日发报": False,
    "L形拖拽方向": TELEGRAPH_DRAG_MODE_LABELS[0],
    "交付后自动领奖": True,
    "讯息不足时跳过": True,
    "单栏拖拽重试次数": DEFAULT_DRAG_RETRIES,
}

TELEGRAPH_UI_CONFIG_DESCRIPTION = {
    "启用每日发报": "是否自动执行每日发报；尚未实机校准，默认关闭",
    "L形拖拽方向": "将讯息拖入栏位时采用的折线方向（横向优先、纵向优先或自动）",
    "交付后自动领奖": "交付完成后若出现独立领奖按钮则自动领取奖励",
    "讯息不足时跳过": "可用讯息少于 4 栏时安全跳过，不强行拖拽",
    "单栏拖拽重试次数": "单个栏位拖拽后未确认填入时最多重试次数（1–4 次）",
}

TELEGRAPH_UI_CONFIG_TYPE = {
    "L形拖拽方向": {
        "type": "drop_down",
        "options": list(TELEGRAPH_DRAG_MODE_LABELS),
    },
    "单栏拖拽重试次数": {"min": 1, "max": 4, "step": 1},
}


class TelegraphFlowMixin:
    """每日发报子流程（L 形拖拽 4 栏讯息 → 交付 → 领奖 → 回主世界）。"""

    evidence = EvidenceLevel.PLANNED

    # ---------------- 配置读取 ----------------

    @staticmethod
    def _telegraph_split_list(raw, default):
        if isinstance(raw, (list, tuple)):
            items = [str(v).strip() for v in raw if str(v).strip()]
            return tuple(items) if items else tuple(default)
        if raw is None or not str(raw).strip():
            return tuple(default)
        items = [p.strip() for p in re.split(r"[,，]", str(raw)) if p.strip()]
        return tuple(items) if items else tuple(default)

    def _telegraph_labels(self):
        cfg = getattr(self, "config", None) or {}
        return telegraph_rules.TelegraphLabels(
            entry_texts=self._telegraph_split_list(
                cfg.get("Telegraph Entry Texts"), telegraph_rules.DEFAULT_ENTRY_TEXTS),
            page_markers=self._telegraph_split_list(
                cfg.get("Telegraph Page Markers"), telegraph_rules.DEFAULT_PAGE_MARKERS),
            deliver_texts=self._telegraph_split_list(
                cfg.get("Telegraph Deliver Texts"), telegraph_rules.DEFAULT_DELIVER_TEXTS),
            claim_texts=self._telegraph_split_list(
                cfg.get("Telegraph Claim Texts"), telegraph_rules.DEFAULT_CLAIM_TEXTS),
            reward_text=str(cfg.get("Telegraph Reward Text") or telegraph_rules.DEFAULT_REWARD_TEXT).strip()
            or telegraph_rules.DEFAULT_REWARD_TEXT,
            dismiss_text=str(cfg.get("Telegraph Dismiss Text") or telegraph_rules.DEFAULT_DISMISS_TEXT).strip()
            or telegraph_rules.DEFAULT_DISMISS_TEXT,
            completed_texts=self._telegraph_split_list(
                cfg.get("Telegraph Completed Texts"), telegraph_rules.COMPLETED_TEXTS),
            risk_keywords=self._telegraph_split_list(
                cfg.get("Telegraph Risk Keywords"), telegraph_rules.RISK_KEYWORDS),
        )

    def _telegraph_drag_mode(self):
        raw = str((getattr(self, "config", None) or {}).get("Telegraph Drag Mode") or "horizontal_first").strip().lower()
        return raw if raw in ("horizontal_first", "vertical_first", "auto") else "horizontal_first"

    def _telegraph_auto_claim(self):
        return self._cfg_bool("Telegraph Auto Claim", True)

    def _telegraph_skip_insufficient(self):
        return self._cfg_bool("Telegraph Skip Insufficient", True)

    def _telegraph_max_retries(self):
        return max(1, min(4, self._cfg_int("Telegraph Drag Retries", DEFAULT_DRAG_RETRIES)))

    def _telegraph_receipt_timeout(self):
        return max(1.0, self._cfg_float("Telegraph Receipt Timeout", DEFAULT_RECEIPT_TIMEOUT))

    def _telegraph_column_rects(self):
        raw = (getattr(self, "config", None) or {}).get("Telegraph Column Rects")
        return raw if raw else None

    def _telegraph_message_region(self):
        raw = (getattr(self, "config", None) or {}).get("Telegraph Message Region")
        return raw if raw else None

    # ---------------- 取帧与视图解析 ----------------

    def _telegraph_frame_size(self):
        frame = getattr(self, "frame", None)
        if frame is None or getattr(frame, "ndim", 0) < 2:
            return None
        height, width = frame.shape[:2]
        if width <= 0 or height <= 0:
            return None
        return (width, height)

    def _telegraph_read_view(self, used_keys=()):
        self._foreground_frame()
        size = self._telegraph_frame_size()
        if size is None:
            return telegraph_rules.TelegraphView(frame_valid=False)
        boxes = list(self.ocr(log=False) or [])
        return telegraph_rules.parse_telegraph_view(
            boxes,
            size,
            self._telegraph_labels(),
            column_rects=self._telegraph_column_rects(),
            message_region=self._telegraph_message_region(),
            used_keys=used_keys,
        )

    # ---------------- 入口与退出 ----------------

    def _telegraph_open_esc_menu(self):
        self._ensure_foreground()
        self.log_info("每日发报：按 ESC 打开菜单")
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
        self._fail_with_evidence(
            "每日发报：按 ESC 后未识别到 ESC 菜单",
            "telegraph_esc_menu_failed",
        )

    def _telegraph_menu_next_page_box(self):
        cx, cy = ESC_MENU_NEXT_PAGE_RATIO
        w, h = ESC_MENU_NEXT_PAGE_WIDTH, ESC_MENU_NEXT_PAGE_HEIGHT
        return self.box_of_screen(
            cx - w / 2.0, cy - h / 2.0, width=w, height=h, name="esc_menu_next_page")

    def _telegraph_find_entry_box(self, entry_texts):
        for entry_text in entry_texts:
            hits = self._find_boxes_containing(entry_text)
            if hits:
                return hits[0]
        return None

    def _telegraph_open_page(self):
        labels = self._telegraph_labels()
        self._telegraph_open_esc_menu()
        entry_box = self._telegraph_find_entry_box(labels.entry_texts)
        if entry_box is None:
            # 2026-12-28 实机：ESC 第一页没有「发报」，要按住 Alt 点右缘箭头翻到第二页
            self.log_info("每日发报：ESC 菜单第一页无入口，按住 Alt 点右缘翻页箭头切到第二页")
            self._foreground_frame()
            self.cursor_click_box(self._telegraph_menu_next_page_box())
            self._safe_sleep(0.8)
            self._foreground_frame()
            entry_box = self._telegraph_find_entry_box(labels.entry_texts)
        if entry_box is None:
            self._fail_with_evidence(
                f"每日发报：ESC 菜单两页均未识别到入口（{'/'.join(labels.entry_texts)}）",
                "telegraph_entry_missing",
            )
        self.log_info(f"每日发报：点击入口「{getattr(entry_box, 'name', '')}」: {entry_box}")
        self._ensure_foreground()
        self.click(entry_box, after_sleep=ESC_SETTLE_SEC)
        deadline = time.time() + max(1, self._ui_timeout())
        while True:
            view = self._telegraph_read_view()
            if view.on_page:
                self.log_info("每日发报：已进入发报页")
                return view
            if time.time() >= deadline:
                self._fail_with_evidence(
                    "每日发报：点击入口后未确认进入发报页",
                    "telegraph_page_failed",
                )
            self._safe_sleep(0.5)

    def _telegraph_leave_to_main_world(self):
        if not self._main_world_features():
            return
        if self._wait_main_world(1):
            return
        for attempt in range(1, MAX_EXIT_ESCAPES + 1):
            self._ensure_foreground()
            self.log_info(f"每日发报：按 ESC 返回主世界（{attempt}/{MAX_EXIT_ESCAPES}）")
            self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
            if self._wait_main_world(max(1, self._ui_timeout())):
                return
        self._fail_with_evidence(
            "每日发报：结束后未能确认回到主世界",
            "telegraph_return_world_failed",
        )

    # ---------------- 拖拽、交付与领奖 ----------------

    def _telegraph_close_reward_overlay(self, labels):
        self._ensure_foreground()
        hints = self._find_boxes_containing(labels.dismiss_text) if labels.dismiss_text else []
        if hints:
            self.click(hints[0], after_sleep=ESC_SETTLE_SEC)
        else:
            blank = self.box_of_screen(0.48, 0.76, width=0.04, height=0.04, name="telegraph_reward_blank")
            self.click(blank, after_sleep=ESC_SETTLE_SEC)
        deadline = time.time() + DEFAULT_OVERLAY_TIMEOUT
        while True:
            view = self._telegraph_read_view()
            if not view.reward_overlay:
                return
            if time.time() >= deadline:
                self._fail_with_evidence(
                    f"每日发报：点击关闭后「{labels.reward_text}」浮层仍未关闭",
                    "telegraph_reward_overlay_stuck",
                )
            self._safe_sleep(0.4)

    def _telegraph_wait_receipt(self, labels, *, allow_claim_消失=None):
        timeout = self._telegraph_receipt_timeout()
        deadline = time.time() + timeout
        frames = []
        while True:
            view = self._telegraph_read_view()
            frames.append(view)
            status, detail = telegraph_rules.verify_delivery_receipt(frames, labels)
            if status:
                return status, detail
            if allow_claim_消失 is not None and view.frame_valid and view.claim_box is None:
                return "claimed", "独立领奖按钮已消失"
            if time.time() >= deadline:
                return "", ""
            self._safe_sleep(0.4)

    def _telegraph_drag_all_columns(self, initial_view):
        mode = self._telegraph_drag_mode()
        max_retries = self._telegraph_max_retries()
        used_keys = set()
        slot_attempts = {}
        total_drags = 0
        view = initial_view

        while True:
            status, plan, reason = telegraph_rules.select_next_drag_pair(
                view, used_keys=used_keys, drag_mode=mode,
            )
            if status == "risk":
                self._fail_with_evidence(
                    f"每日发报：{reason}，已拦截不发送输入",
                    "telegraph_risk_blocked",
                )
            if status == "completed":
                self.log_info(f"每日发报：{reason}，跳过")
                return "skipped_completed", view
            if status == "insufficient_messages":
                if self._telegraph_skip_insufficient():
                    self.log_info(f"每日发报：{reason}，按配置跳过")
                    return "skipped_insufficient", view
                self._fail_with_evidence(f"每日发报：{reason}", "telegraph_insufficient_messages")
            if status == "unreadable":
                self._fail_with_evidence(f"每日发报：{reason}", "telegraph_view_unreadable")
            if status == "ready_to_deliver":
                self.log_info("每日发报：4 栏讯息已就绪，准备交付")
                return "ready_to_deliver", view

            assert plan is not None
            total_drags += 1
            if total_drags > DEFAULT_MAX_TOTAL_DRAGS:
                self._fail_with_evidence(
                    f"每日发报：拖拽总次数超过上限 {DEFAULT_MAX_TOTAL_DRAGS}，停止避免死循环",
                    "telegraph_drag_limit",
                )
            slot_attempts[plan.slot_index] = slot_attempts.get(plan.slot_index, 0) + 1
            if slot_attempts[plan.slot_index] > max_retries:
                self._fail_with_evidence(
                    f"每日发报：第 {plan.slot_index + 1} 栏连续重试 {max_retries} 次仍未填入",
                    "telegraph_slot_drag_failed",
                )
            waypoints = build_l_drag_waypoints(
                plan.waypoints[0], plan.waypoints[-1], mode=mode,
            )
            self.log_info(f"每日发报：{reason}（路径={waypoints}，第 {slot_attempts[plan.slot_index]}/{max_retries} 次）")
            self.drag_path(waypoints)
            after_view = self._telegraph_read_view(used_keys=used_keys)
            filled, fill_detail = telegraph_rules.verify_slot_filled(view, after_view, plan.slot_index)
            if filled:
                self.log_info(f"每日发报：校验通过——{fill_detail}")
                used_keys.add(plan.message.key)
            else:
                self.log_info(f"每日发报：拖拽未确认——{fill_detail}，准备重试")
            view = after_view

    def _telegraph_deliver_and_claim(self, view):
        labels = self._telegraph_labels()
        if view.deliver_box is None:
            self._fail_with_evidence(
                "每日发报：4 栏已满但未识别到「交付」按钮",
                "telegraph_deliver_button_missing",
            )
        self._assert_claim_journal_clear()
        self._ensure_foreground()
        cx = int(view.deliver_box.x + view.deliver_box.width / 2)
        cy = int(view.deliver_box.y + view.deliver_box.height / 2)
        token = self._begin_claim(
            module_id="daily_telegraph",
            action_id="deliver_telegraph",
            expected_page=labels.page_markers[0] if labels.page_markers else "每日发报",
            target_key=f"deliver@{cx},{cy}",
            expected_effect=f"点击交付后出现「{labels.reward_text}」浮层或显示已发报",
        )
        try:
            self.click(view.deliver_box, after_sleep=ESC_SETTLE_SEC)
        except Exception:
            self._mark_claim_uncertain(token, "点击发报交付按钮时抛出异常，结果未知")
            raise
        status, detail = self._telegraph_wait_receipt(labels)
        if not status:
            self._mark_claim_uncertain(token, "点击交付后未确认奖励浮层或已发报状态")
            self._fail_with_evidence(
                "每日发报：点击交付后回执超时，保留待核验记录且不重复点击",
                "telegraph_deliver_unverified",
            )
        self._confirm_claim(token, f"每日发报交付回执：{status}（{detail}）")
        if status == "reward":
            self._telegraph_close_reward_overlay(labels)

        if self._telegraph_auto_claim():
            after = self._telegraph_read_view()
            if after.claim_box is not None and after.deliver_box is None:
                self._assert_claim_journal_clear()
                self._ensure_foreground()
                ccx = int(after.claim_box.x + after.claim_box.width / 2)
                ccy = int(after.claim_box.y + after.claim_box.height / 2)
                c_token = self._begin_claim(
                    module_id="daily_telegraph",
                    action_id="claim_telegraph_reward",
                    expected_page=labels.page_markers[0] if labels.page_markers else "每日发报",
                    target_key=f"claim@{ccx},{ccy}",
                    expected_effect=f"点击领奖后出现「{labels.reward_text}」浮层或领奖按钮消失",
                )
                try:
                    self.click(after.claim_box, after_sleep=ESC_SETTLE_SEC)
                except Exception:
                    self._mark_claim_uncertain(c_token, "点击发报领奖按钮时抛出异常，结果未知")
                    raise
                c_status, c_detail = self._telegraph_wait_receipt(labels, allow_claim_消失=True)
                if not c_status:
                    self._mark_claim_uncertain(c_token, "点击发报领奖后未确认回执")
                    self._fail_with_evidence(
                        "每日发报：点击领奖后回执超时，保留待核验记录且不重复点击",
                        "telegraph_claim_unverified",
                    )
                self._confirm_claim(c_token, f"每日发报领奖回执：{c_status}（{c_detail}）")
                if c_status == "reward":
                    self._telegraph_close_reward_overlay(labels)
                return "已交付并领奖"
        return "已交付"

    # ---------------- 公开入口 ----------------

    def _run_daily_telegraph(self):
        """执行每日发报；开关关闭时不发任何输入。"""
        if not self._cfg_bool(TELEGRAPH_GATE_KEY, False):
            self.log_info(f"{TELEGRAPH_GATE_KEY}=False：跳过每日发报")
            return "未启用"
        self._assert_claim_journal_clear()
        view = self._telegraph_open_page()
        outcome, latest_view = self._telegraph_drag_all_columns(view)
        if outcome == "skipped_completed":
            result = "今日已发报/无讯息，跳过"
        elif outcome == "skipped_insufficient":
            result = "讯息不足 4 栏，跳过"
        else:
            result = self._telegraph_deliver_and_claim(latest_view)
        self._telegraph_leave_to_main_world()
        return result


class DailyTelegraphTask(TelegraphFlowMixin, GameTaskBase):
    """每日发报独立调试壳（任务页隐藏；默认关闭）。"""

    evidence = EvidenceLevel.PLANNED

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="每日发报",
            description="L形拖拽4栏讯息并交付领奖",
            icon="mail",
            group="日常",
        )
        self.default_config.update(dict(TELEGRAPH_UI_DEFAULT_CONFIG))
        self.config_description.update(dict(TELEGRAPH_UI_CONFIG_DESCRIPTION))
        if not hasattr(self, "config_type") or self.config_type is None:
            self.config_type = {}
        self.config_type.update({k: dict(v) for k, v in TELEGRAPH_UI_CONFIG_TYPE.items()})
        self.visible = False

    def run(self):
        if not is_admin():
            raise TaskDisabledException(
                "白银之城的游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        with merged_task_config(self, telegraph_config_to_runtime(self.config)):
            if not self._cfg_bool(TELEGRAPH_GATE_KEY, False):
                self.log_info(f"{TELEGRAPH_GATE_KEY}=False：跳过每日发报")
                return
            self._assert_claim_journal_clear()
            self._attach_game()
            self._ensure_main_world("每日发报", "telegraph_not_main_world")
            result = self._run_daily_telegraph()
            self.log_info(f"每日发报完成：{result}")
