"""白银之城「历练清体力」任务：按配置进入历练副本（默认日常筹备·实战锻炼，支持全部 5 分类与周本）。

页面取证（2026-12-16 实机试跑截图，UID/延迟已按既有口径涂黑，见 ok_templates/）：
- daily_training_goal.png：ESC 待办事项 → 点「历练」页签后的落点（默认选中「培养目标」，左侧为分类栏，共 5 个分类）
- daily_training.png：点左侧「日常筹备」后的关卡卡片页（实战锻炼/动机分析/资金筹集，各带「前往」）
- daily_training_map.png：点关卡「前往」后的地图详情页（「消耗精力」「快速移动」）
- daily_training_open_prompt.png：快速移动后回到主世界传送点，走到沙漏边缘出现「F 开启历练」提示
- daily_training_dialog.png：按 F 弹出的「实战锻炼」详情页（一阶~六阶、「消耗」「进入历练」）
- daily_training_combat.png：点「进入历练」后的副本内 HUD（顶部倒计时 +「击败所有敌人：0/10」）

流程（每一步 OCR 确认）：
主世界 → ESC → 待办事项 → 「历练」页签 → 左侧目标分类（默认「日常筹备」）→ 目标副本的「前往」
→（普通本：地图详情页「快速移动」→ 主世界传送点 → 小步靠近「开启历练」→ 按 F → 详情页可选选难度 →「进入历练」；
  重案回顾周本：详情页可选选难度 → 搭档页「开始战斗」/ 次数已满确认）→ 确认副本内 HUD。

边界：`StaminaTask` 单跑只负责「开启副本」，同时在任务页（`visible=True`）作为「一条龙」的主从配置卡片，
负责配置分类、副本、倍率、场次、预算、预留、队列与续战选项；副本内战斗与回沙漏领奖由「一条龙」
（`tasks/one_dragon.py` + `TrainingFlowMixin` + `TrainingClaimFlowMixin`）接管。
流程方法收在 `StaminaFlowMixin`，一条龙直接复用，不再维护第二套进入副本的按钮序列。
"""

import time

from ok import TaskDisabledException
from ok.util.process import is_admin

from tasks import training_dungeons, training_goal, training_plan, training_rules
from tasks.daily import TODO_PAGE_TEXTS
from tasks.game_base import DEFAULT_MAIN_WORLD_FEATURES, GameTaskBase
from tasks.task_ui import apply_task_ui
from tasks.ui_config import (
    TRAINING_CATEGORY_DUNGEON_KEYS,
    TRAINING_MULTIPLIER_LABELS,
    merged_task_config,
    stamina_config_to_runtime,
)

ESC_MENU_ENTRY_TEXT = "待办事项"
TRAINING_TAB_TEXT = "历练"
TRAINING_CATEGORY_TEXT = "日常筹备"
TRAINING_PAGE_MARKERS = ("培养目标", "日常筹备", "潜质探索")
TRAINING_CARD_TEXTS = ("实战锻炼", "动机分析", "资金筹集")
TRAINING_DUNGEON_TEXT = "实战锻炼"
GO_TEXT = "前往"
QUICK_MOVE_TEXT = "快速移动"
LOCKED_WAYPOINT_TEXTS = ("追踪", "未解锁", "暂未解锁")
OPEN_PROMPT_TEXT = "开启历练"
MAX_GOAL_SKIPS = 16
GOAL_SKIP_LIMIT_TEXT = "跳过不可用培养目标次数达到上限"
# 2026-12-29 实机：培养目标「培养还需获取资源」是可滚动清单。顶部常驻不耗体力途径
# （于采集区获取 / 大世界击败【狼人】类敌人后获取），可刷副本条在最上方条目消失后会
# 折叠到下方（实机：凶手的执意 30 / 告别与焚毁 60）；当前视野选不到时向下滚轮继续找。
GOAL_SCROLL_X_RATIO = 0.62
GOAL_SCROLL_Y_RATIO = 0.55
GOAL_SCROLL_WHEEL = -6
GOAL_SCROLL_MAX_STEPS = 6
GOAL_SCROLL_SETTLE_SEC = 0.8
# 2026-12-31 实机：第 1 轮可滚出「凶手的执意」，第 2 轮重进培养目标（仍剩 180/240 精力）
# 仅滚 1 次即因内容未变化停本。首次无变化时偏移滚动点、加大滚轮幅度并延长等待复核一次，
# 避免偶发滚轮未生效/动画未稳被误判为「清单已到底」。
GOAL_SCROLL_RETRY_WHEEL = -10
GOAL_SCROLL_RETRY_Y_OFFSET = 0.04
GOAL_SCROLL_RETRY_SETTLE_SEC = 1.2
GOAL_SCROLL_UNCHANGED_TEXT = "清单滚动后内容不再变化"


class LockedWaypointError(Exception):
    """目标副本传送点未解锁（地图页无「快速移动」，只见「追踪/未解锁」）。"""

    def __init__(self, category, dungeon, reason=""):
        self.category = str(category or "")
        self.dungeon = str(dungeon or "")
        self.reason = str(reason or f"副本「{self.dungeon}」传送点未解锁")
        super().__init__(self.reason)
ENTER_DUNGEON_TEXT = "进入历练"
DIALOG_MARKER_TEXTS = ("敌方情报", "进入历练")
COMBAT_MARKER_TEXT = "击败所有敌人"
UI_TIMEOUT = 15
ESC_SETTLE_SEC = 1.5
# 2026-12-27 实机：走到沙漏边缘识别到「开启历练」后按 F 被吞（18s 后仍停在提示前、无详情页）；
# 提示仍在时允许有界重按（不盲按：提示消失就不再按），每次等待 6s，总预算与旧 UI Timeout 接近。
# 与 ESC 同口径：20ms 默认短按偶尔被吞，交互 F 按住 70ms 再松开。
OPEN_PROMPT_MAX_ATTEMPTS = 3
OPEN_PROMPT_ATTEMPT_WAIT = 6.0
OPEN_PROMPT_HOLD_SEC = 0.07
APPROACH_STEP_SEC = 0.18
APPROACH_STEPS = 12
APPROACH_SETTLE_SEC = 0.35

# ---- 历练增强（周本/难度）页面文案与配置键 ----
# 以下周本文案来自参考实现 Els00Qan/ok-sp（daily.py weekly_party/leave_weekly_trial 与
# daily_vision.py weekly_*）；本工程尚未实机取证（PLANNED），全部可配置，找不到就失败取证不盲点。
WEEKLY_PARTY_TITLE_TEXT = "搭档"
WEEKLY_START_TEXT = "开始战斗"
WEEKLY_QUICK_TEAM_TEXT = "快速编队"
WEEKLY_NO_REWARD_HINT = "次数已满"
WEEKLY_CONFIRM_TEXT = "确认"
WEEKLY_CANCEL_TEXT = "取消"
WEEKLY_EXIT_TEXT = "退出战斗"
WEEKLY_COMPLETE_TEXT = "历练完成"
DEFAULT_TRAINING_DIALOG_MARKERS = ",".join(DIALOG_MARKER_TEXTS)
DEFAULT_TRAINING_COMBAT_MARKER = COMBAT_MARKER_TEXT

# 难度选项坐标（1080p 像素；留空=未实机取证，拒绝点击）。参考实现用 1280x720 的
# x=106、y=(95 或 116)+54*(tier-1)，换算 1080p 为 x=159、y=142.5/174+81*(tier-1)，
# 但本工程未实机验证，所以默认留空、由配置注入。
TRAINING_FLOW_DEFAULT_CONFIG = {
    "Training Max Unlocked Tier": "",
    "Training Difficulty Option X": "",
    "Training Difficulty Option Y First": "",
    "Training Difficulty Option Y Step": "",
    "Training Dialog Marker Texts": DEFAULT_TRAINING_DIALOG_MARKERS,
    "Training Combat Marker": DEFAULT_TRAINING_COMBAT_MARKER,
    "Training Stamina Region X": 0.75,
    "Training Stamina Region Y": 0.15,
    "Weekly Party Title Text": WEEKLY_PARTY_TITLE_TEXT,
    "Weekly Start Text": WEEKLY_START_TEXT,
    "Weekly Quick Team Text": WEEKLY_QUICK_TEAM_TEXT,
    "Weekly No Reward Hint": WEEKLY_NO_REWARD_HINT,
    "Weekly Confirm Text": WEEKLY_CONFIRM_TEXT,
    "Weekly Cancel Text": WEEKLY_CANCEL_TEXT,
    "Weekly Exit Text": WEEKLY_EXIT_TEXT,
    "Weekly Complete Text": WEEKLY_COMPLETE_TEXT,
    "Auto Skip Locked Dungeon": True,
    "Approach Obstacle Unstuck": False,
}

TRAINING_FLOW_CONFIG_DESCRIPTION = {
    "Training Max Unlocked Tier": (
        "最高已解锁难度阶数 1-6（Training Difficulty=auto 时使用；留空则尝试场景识别，"
        "当前场景识别未实机验证（PLANNED），读不到会失败取证而不猜）"),
    "Training Difficulty Option X": "难度选项点击 x 坐标（1080p 像素；留空=未取证拒绝点击，PLANNED）",
    "Training Difficulty Option Y First": "一阶选项点击 y 坐标（1080p 像素；留空=未取证拒绝点击，PLANNED）",
    "Training Difficulty Option Y Step": "每升一阶 y 坐标增量（1080p 像素；留空=未取证拒绝点击，PLANNED）",
    "Training Dialog Marker Texts": "历练详情页独有标记文案（逗号分隔，默认「敌方情报,进入历练」）",
    "Training Combat Marker": "进入副本后 HUD 标记文案（默认「击败所有敌人」；周本 HUD 未实机验证）",
    "Training Stamina Region X": "场景精力读数所在右上区域的横向起点比例（默认 0.75，与领奖弹窗已取证区域一致）",
    "Training Stamina Region Y": "场景精力读数所在右上区域的纵向终点比例（默认 0.15）",
    "Weekly Party Title Text": "重案回顾搭档页标题文案（默认「搭档」，参考实现文案，PLANNED）",
    "Weekly Start Text": "重案回顾搭档页开始按钮文案（默认「开始战斗」，只点它、沿用当前编队，PLANNED）",
    "Weekly Quick Team Text": "重案回顾搭档页「快速编队」文案（只读确认存在，绝不点击，PLANNED）",
    "Weekly No Reward Hint": "周本次数已满确认弹窗提示片段（默认「次数已满」，PLANNED）",
    "Weekly Confirm Text": "周本次数已满确认弹窗「确认」按钮文案（默认「确认」，PLANNED）",
    "Weekly Cancel Text": "周本次数已满确认弹窗「取消」按钮文案（默认「取消」，只读确认，PLANNED）",
    "Weekly Exit Text": "周本无奖励试炼结束后退出副本的按钮/菜单文案（默认「退出战斗」，PLANNED）",
    "Weekly Complete Text": "周本战斗完成 HUD 文案（默认「历练完成」，参考实现文案，PLANNED）",
    "Auto Skip Locked Dungeon": "传送点未解锁（地图仅显示「追踪/未解锁」）时是否自动切换同分类下一座副本（默认 True）",
    "Approach Obstacle Unstuck": "靠近沙漏前进/后退仍无「开启历练」提示时是否执行侧移+跳跃脱困（默认 False）",
}

STAMINA_DEFAULT_CONFIG = {
    "Main World Features": DEFAULT_MAIN_WORLD_FEATURES,
    "Main World Threshold": 0.70,
    "UI Timeout": UI_TIMEOUT,
    "Approach Step Seconds": APPROACH_STEP_SEC,
    "Max Approach Steps": APPROACH_STEPS,
}
STAMINA_DEFAULT_CONFIG.update(training_plan.TRAINING_PLAN_DEFAULT_CONFIG)
STAMINA_DEFAULT_CONFIG.update(TRAINING_FLOW_DEFAULT_CONFIG)


class StaminaFlowMixin:
    """清体力开启副本子流程：主世界 → 待办事项 → 历练 → 目标分类/副本（含周本/可选难度）→ 进入副本并确认 HUD。"""

    # ---------------- 待办事项 → 历练页签 ----------------

    def _open_training_tab(self):
        self._ensure_foreground()
        self.log_info("按 ESC 打开菜单")
        self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
        box = self._wait_text_box(ESC_MENU_ENTRY_TEXT)
        if box is None:
            self._fail_with_evidence(
                f"按 ESC 后未识别到 ESC 菜单入口「{ESC_MENU_ENTRY_TEXT}」", "stamina_esc_menu_failed")
        self.log_info(f"点击 ESC 菜单入口: {box.name} {box}")
        self._ensure_foreground()
        self.click(box, after_sleep=ESC_SETTLE_SEC)
        if not self._wait_todo_page():
            self._fail_with_evidence(
                f"点击「{ESC_MENU_ENTRY_TEXT}」后未进入待办事项页"
                f"（未同时识别到「{TODO_PAGE_TEXTS[0]}」「{TODO_PAGE_TEXTS[1]}」）",
                "stamina_todo_page_failed")
        self._foreground_frame()
        # 页签文案 OCR 可能带前后缀（实机是「i历练」），用包含匹配；左上副标题也是「历练」，取最靠下的是页签
        tabs = self._find_boxes_containing(TRAINING_TAB_TEXT)
        if not tabs:
            self._fail_with_evidence(
                f"待办事项页未识别到「{TRAINING_TAB_TEXT}」页签", "stamina_tab_missing")
        tab = max(tabs, key=lambda b: b.y)
        self.log_info(f"点击页签「{TRAINING_TAB_TEXT}」: {tab.name} {tab}")
        self._ensure_foreground()
        self.click(tab, after_sleep=ESC_SETTLE_SEC)
        if not self._wait_training_page():
            self._fail_with_evidence(
                f"点击「{TRAINING_TAB_TEXT}」页签后未进入历练页"
                f"（未同时识别到「{'」「'.join(TRAINING_PAGE_MARKERS)}」）",
                "stamina_training_page_failed")
        self.log_info("已进入历练页签")

    def _wait_todo_page(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            if all(self._find_boxes(text) for text in TODO_PAGE_TEXTS):
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    def _wait_training_page(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            if self._is_training_page():
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    def _is_training_page(self):
        return all(self._find_boxes(text) for text in TRAINING_PAGE_MARKERS)

    # ---------------- 配置读取 / 通用小工具 ----------------

    @staticmethod
    def _training_box_text(box):
        return str(getattr(box, "name", box) or "").strip()

    def _training_config_text(self, key, default):
        value = self.config.get(key)
        if value is None or not str(value).strip():
            return default
        return str(value).strip()

    def _training_category_name(self):
        active = str(getattr(self, "_active_training_category", "") or "").strip()
        if active:
            return active
        return training_plan.config_category(getattr(self, "config", None))

    def _training_dungeon_name(self):
        active = str(getattr(self, "_active_training_dungeon", "") or "").strip()
        if active:
            return active
        return training_plan.config_dungeon(getattr(self, "config", None))

    def _set_active_training_target(self, category=None, dungeon=None):
        self._active_training_category = str(category or "").strip() or None
        self._active_training_dungeon = str(dungeon or "").strip() or None

    def _clear_active_training_target(self):
        self._active_training_category = None
        self._active_training_dungeon = None

    def _training_return_to_main_world(self):
        """收尾/跳过目标后回主世界：优先复用宿主 _return_to_main_world，否则有界 ESC + 确认。"""
        helper = getattr(self, "_return_to_main_world", None)
        if callable(helper):
            helper()
            return
        self._foreground_frame()
        if self._is_main_world():
            return
        for attempt in range(1, 4):
            self._ensure_foreground()
            self.log_info("历练：按 ESC 返回主世界（%d/3）" % attempt)
            self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
            if self._wait_main_world(max(1, self._ui_timeout())):
                self.log_info("已确认回到主世界")
                return
        self._fail_with_evidence(
            "历练结束/跳过不可用目标后未能确认回到主世界",
            "training_return_world_failed")

    def _skip_goal_entry(self, excluded_keys, skip_state, key=None, dungeon=None, log_message=""):
        """排除一个不可用培养目标项并回主世界；返回 True 表示达到跳过上限。

        跳过未解锁传送点/不可用目标后，下一轮会重新 `_open_training_tab()`（从主世界
        ESC → 待办事项 → 历练）；停在分类页/地图页直接再按 ESC 会进错页面，所以这里统一
        先确认回到主世界，调用方不需要再各自处理。
        """
        if log_message:
            self.log_info(log_message)
        if key:
            excluded_keys.add(key)
        if dungeon:
            excluded_keys.add(dungeon)
        skip_state["count"] = int(skip_state.get("count") or 0) + 1
        self._training_return_to_main_world()
        return skip_state["count"] >= MAX_GOAL_SKIPS

    def _training_follow_goal(self):
        return training_goal.config_follow_goal(getattr(self, "config", None))

    def _training_goal_scope(self):
        return training_goal.config_goal_scope(getattr(self, "config", None))

    def _training_is_weekly(self):
        return training_dungeons.is_weekly(self._training_category_name())

    def _training_select_difficulty_enabled(self):
        return training_plan.config_select_difficulty(getattr(self, "config", None))

    def _training_dialog_markers(self):
        raw = self._training_config_text(
            "Training Dialog Marker Texts", DEFAULT_TRAINING_DIALOG_MARKERS)
        return tuple(part.strip() for part in raw.replace("，", ",").split(",") if part.strip())

    def _training_combat_marker(self):
        return self._training_config_text("Training Combat Marker", DEFAULT_TRAINING_COMBAT_MARKER)

    def _training_pixel_point(self, x, y):
        """把 1080p 像素坐标按当前帧尺寸缩放（帧不可用时原样返回）。"""
        frame = getattr(self, "frame", None)
        width = height = None
        if frame is not None and getattr(frame, "ndim", 0) >= 2:
            height, width = frame.shape[:2]
        if width and height and width > 0 and height > 0:
            x = x * width / 1920.0
            y = y * height / 1080.0
        return int(round(x)), int(round(y))

    def _training_max_unlocked_tier(self, boxes=None):
        """最高已解锁阶数：优先配置 Training Max Unlocked Tier，其次场景识别钩子（PLANNED）。"""
        configured = training_plan.config_max_unlocked(getattr(self, "config", None))
        if configured is not None:
            return configured
        return self._read_max_unlocked_tier_from_scene(boxes)

    def _read_max_unlocked_tier_from_scene(self, boxes=None):
        """场景读取最高已解锁阶数（PLANNED：未实机验证阶数锁定态样式，默认读不到）。"""
        return None

    # ---------------- 待办事项 → 历练页签 / 分类 / 副本 ----------------

    def _select_training_category(self):
        category = self._training_category_name()
        dungeon = self._training_dungeon_name()
        selection_error = training_dungeons.validate_selection(category, dungeon)
        if selection_error:
            self._fail_with_evidence(selection_error, "stamina_selection_invalid")
        self._foreground_frame()
        boxes = self._find_boxes(category)
        if not boxes:
            self._fail_with_evidence(
                f"历练页未识别到分类「{category}」", "stamina_category_missing")
        item = min(boxes, key=lambda b: b.y)
        self.log_info(f"选择分类「{category}」: {item.name} {item}")
        self._ensure_foreground()
        self.click(item, after_sleep=ESC_SETTLE_SEC)
        if not self._wait_dungeon_cards(category=category):
            expected = training_dungeons.dungeon_names(category)
            self._fail_with_evidence(
                f"点击分类「{category}」后未识别到关卡卡片（{'、'.join(expected)}）",
                "stamina_category_failed")
        self.log_info("已打开「%s」关卡列表" % category)

    def _wait_dungeon_cards(self, timeout=None, category=None):
        category = category or self._training_category_name()
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            if self._training_cards_visible(category):
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    def _training_cards_visible(self, category):
        # 日常筹备保持旧行为：三张卡片（实战锻炼/动机分析/资金筹集）都要识别到。
        if category == TRAINING_CATEGORY_TEXT:
            return all(self._find_boxes(name) for name in TRAINING_CARD_TEXTS)
        names = training_dungeons.dungeon_names(category)
        if not names:
            return False
        dungeon = self._training_dungeon_name()
        # 其他分类：目标副本 + 该分类任一已知副本可见即可（列表可能滚动/裁切）。
        return bool(self._find_boxes(dungeon)) and any(
            self._find_boxes(name) for name in names)

    def _goal_frame_size(self):
        frame = getattr(self, "frame", None)
        if frame is None or getattr(frame, "ndim", 0) < 2:
            return None
        height, width = frame.shape[:2]
        if width <= 0 or height <= 0:
            return None
        return width, height

    def _read_goal_overview(self):
        self._foreground_frame()
        boxes = list(self.ocr(log=False) or [])
        size = self._goal_frame_size()
        empty_texts = training_goal.parse_text_list(
            self._training_config_text(
                training_goal.CONFIG_GOAL_EMPTY_TEXTS,
                ",".join(training_goal.GOAL_EMPTY_TEXTS)),
            training_goal.GOAL_EMPTY_TEXTS,
        )
        completed_texts = training_goal.parse_text_list(
            self._training_config_text(
                training_goal.CONFIG_GOAL_COMPLETED_TEXTS,
                ",".join(training_goal.GOAL_COMPLETED_TEXTS)),
            training_goal.GOAL_COMPLETED_TEXTS,
        )
        left_ratio = self._cfg_float(
            training_goal.CONFIG_GOAL_LEFT_RATIO,
            training_goal.DEFAULT_GOAL_LEFT_RATIO)
        top_ratio = self._cfg_float(
            training_goal.CONFIG_GOAL_TOP_RATIO,
            training_goal.DEFAULT_GOAL_TOP_RATIO)
        return training_goal.parse_goal_overview(
            boxes,
            size,
            go_text=GO_TEXT,
            empty_texts=empty_texts,
            completed_texts=completed_texts,
            left_ratio=left_ratio,
            top_ratio=top_ratio,
        )

    def _select_goal_tab(self, timeout=None):
        self._foreground_frame()
        boxes = self._find_boxes(training_goal.GOAL_TAB_TEXT)
        if not boxes:
            self._fail_with_evidence(
                f"历练页未识别到「{training_goal.GOAL_TAB_TEXT}」页签",
                "stamina_goal_tab_missing")
        item = min(boxes, key=lambda b: b.y)
        self.log_info(f"选择「{training_goal.GOAL_TAB_TEXT}」页签: {item.name} {item}")
        self._ensure_foreground()
        self.click(item, after_sleep=ESC_SETTLE_SEC)
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        overview = None
        while True:
            overview = self._read_goal_overview()
            if overview.state != "unreadable":
                return overview
            if time.time() >= deadline:
                self._fail_with_evidence(
                    f"「{training_goal.GOAL_TAB_TEXT}」总览页无法识别：{overview.reason}",
                    "stamina_goal_overview_unreadable")
            self._safe_sleep(0.8)

    @staticmethod
    def _same_box_position(box_a, box_b, tol=20.0):
        if box_a is None or box_b is None:
            return False
        ax = float(box_a.x) + float(box_a.width) / 2.0
        ay = float(box_a.y) + float(box_a.height) / 2.0
        bx = float(box_b.x) + float(box_b.width) / 2.0
        by = float(box_b.y) + float(box_b.height) / 2.0
        return abs(ax - bx) <= tol and abs(ay - by) <= tol

    def _resolve_dungeon_from_dialog(self):
        self._foreground_frame()
        boxes = list(self.ocr(log=False) or [])
        texts = [self._training_box_text(b) for b in boxes]
        parsed = training_rules.parse_difficulty_title(texts)
        category = str(getattr(self, "_active_training_category", "") or "").strip()
        dungeon = str(getattr(self, "_active_training_dungeon", "") or "").strip()
        if parsed is not None:
            name, _ = parsed
            inferred_cat = training_dungeons.category_of(name)
            if inferred_cat:
                category, dungeon = inferred_cat, name
            elif not dungeon:
                dungeon = name
        if not category or not dungeon:
            inf_cat, inf_dungeon, _ = training_goal.infer_dungeon_from_texts(texts)
            if not category and inf_cat:
                category = inf_cat
            if not dungeon and inf_dungeon:
                dungeon = inf_dungeon
        if category or dungeon:
            self._set_active_training_target(category or None, dungeon or None)
        return category, dungeon

    def _open_goal_entry(self, entry):
        progress = f"{entry.owned}/{entry.needed}" if entry.owned is not None and entry.needed is not None else "进度未知"
        self.log_info(
            f"培养目标：选择「{entry.label}」（进度 {progress}，推断={entry.category or '未知'}/{entry.dungeon or '未知'}）")
        if entry.category or entry.dungeon:
            self._set_active_training_target(entry.category or None, entry.dungeon or None)
            self._training_goal_dynamic_target = not bool(entry.dungeon)
        else:
            self._clear_active_training_target()
            self._training_goal_dynamic_target = True
        self._ensure_foreground()
        self.click(entry.go_box, after_sleep=ESC_SETTLE_SEC)
        self._training_detail_open = False
        result = self._wait_goal_entry_arrival(entry)
        self.log_info(f"培养目标：跳转落地={result}（当前目标={self._training_category_name()}/{self._training_dungeon_name()}）")
        return result

    def _wait_goal_entry_arrival(self, entry, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        quick_move_clicked = False
        secondary_go_clicked = False
        locked_hits = 0
        while True:
            self._foreground_frame()
            if self._is_dungeon_dialog():
                self._resolve_dungeon_from_dialog()
                self._training_detail_open = True
                return "detail"
            quick_buttons = self._find_boxes(QUICK_MOVE_TEXT)
            if not quick_move_clicked and quick_buttons:
                button = max(quick_buttons, key=lambda b: b.y)
                self.log_info(f"培养目标：进入副本详情地图页，点击「{QUICK_MOVE_TEXT}」: {button}")
                self._ensure_foreground()
                self.click(button, after_sleep=ESC_SETTLE_SEC)
                quick_move_clicked = True
                locked_hits = 0
                deadline = time.time() + self._ui_timeout()
                continue
            if self._at_entrance(quick_move_clicked=quick_move_clicked):
                return "entrance"
            if not quick_move_clicked and not quick_buttons and self._is_waypoint_locked():
                locked_hits += 1
                if locked_hits >= 2:
                    self._handle_locked_waypoint(entry.category, entry.dungeon or entry.label)
            else:
                locked_hits = 0
            if not secondary_go_clicked and not quick_buttons and entry.dungeon:
                cards = self._find_boxes(entry.dungeon)
                if cards:
                    card = min(cards, key=lambda b: b.y)
                    card_go = self._find_card_go_button(card)
                    if card_go is not None and not self._same_box_position(card_go, entry.go_box):
                        self.log_info(f"培养目标：跳转后识别到「{entry.dungeon}」卡片，点击「{GO_TEXT}」: {card_go}")
                        self._ensure_foreground()
                        self.click(card_go, after_sleep=ESC_SETTLE_SEC)
                        secondary_go_clicked = True
                        locked_hits = 0
                        deadline = time.time() + self._ui_timeout()
                        continue
            if time.time() >= deadline:
                self._fail_with_evidence(
                    f"培养目标：点击「{entry.label}」的「{GO_TEXT}」后未到达详情页、地图页或传送点",
                    "stamina_goal_arrive_failed")
            self._safe_sleep(0.8)

    def _goal_scroll_point(self, y_offset=0.0):
        size = self._goal_frame_size()
        width, height = size if size else (1920, 1080)
        y_ratio = max(0.2, min(0.85, GOAL_SCROLL_Y_RATIO + float(y_offset or 0.0)))
        return int(width * GOAL_SCROLL_X_RATIO), int(height * y_ratio)

    def _scroll_goal_list(self, wheel=GOAL_SCROLL_WHEEL, y_offset=0.0,
                          settle_sec=GOAL_SCROLL_SETTLE_SEC):
        """在培养目标资源清单区域滚轮（负数向下），让折叠在下方的可刷条目进入视野。"""
        x, y = self._goal_scroll_point(y_offset=y_offset)
        self._ensure_foreground()
        self.scroll(x, y, int(wheel))
        self._safe_sleep(settle_sec)

    @staticmethod
    def _goal_overview_signature(overview):
        if overview is None:
            return ()
        entries = getattr(overview, "entries", ()) or ()
        return tuple(
            (round(float(entry.go_box.x)), round(float(entry.go_box.y)),
             entry.label, entry.category, entry.dungeon, entry.owned, entry.needed)
            for entry in entries
        )

    def _goal_scroll_step_and_read(self, *, wheel=GOAL_SCROLL_WHEEL, y_offset=0.0,
                                   settle_sec=GOAL_SCROLL_SETTLE_SEC):
        if wheel == GOAL_SCROLL_WHEEL and not y_offset and settle_sec == GOAL_SCROLL_SETTLE_SEC:
            self._scroll_goal_list()
        else:
            self._scroll_goal_list(wheel=wheel, y_offset=y_offset, settle_sec=settle_sec)
        self._foreground_frame()
        return self._read_goal_overview()

    def _find_goal_entry_by_scrolling(self, select_entry, overview, reason):
        """当前视野选不到可刷条目时向下滚动培养目标清单继续选（有界，二次复核仍无变化即停）。

        返回 ``(entry, overview, reason)``；找到时 entry 为当前滚到视野内、可直接点
        「前往」的条目。找不到时 entry=None，reason 为各滚动位置「无符合条件的可刷条目」
        去重合并；若因连续两次滚动后清单内容仍未变化退出，会置 ``self._goal_scroll_unchanged=True``。
        """
        self._goal_scroll_unchanged = False
        warn = getattr(self, "log_warning", None) or self.log_info
        reasons = [reason] if reason else []
        last_overview = overview
        last_ready_overview = overview if getattr(overview, "state", "") == "ready" else None
        last_signature = self._goal_overview_signature(overview)
        self.log_info(
            f"培养目标：当前视野无可刷条目（{reason}），向下滚动清单查找（最多 {GOAL_SCROLL_MAX_STEPS} 步）")
        for _ in range(GOAL_SCROLL_MAX_STEPS):
            current = self._goal_scroll_step_and_read()
            if current.state == "unreadable":
                continue
            signature = self._goal_overview_signature(current)
            if signature == last_signature:
                warn(
                    "培养目标：首次滚动后内容未变化，执行二次滚动复核"
                    f"（wheel={GOAL_SCROLL_RETRY_WHEEL}, y_offset=+{GOAL_SCROLL_RETRY_Y_OFFSET:.2f}, "
                    f"wait={GOAL_SCROLL_RETRY_SETTLE_SEC:.1f}s）"
                )
                current = self._goal_scroll_step_and_read(
                    wheel=GOAL_SCROLL_RETRY_WHEEL,
                    y_offset=GOAL_SCROLL_RETRY_Y_OFFSET,
                    settle_sec=GOAL_SCROLL_RETRY_SETTLE_SEC,
                )
                if current.state == "unreadable":
                    continue
                signature = self._goal_overview_signature(current)
                if signature == last_signature:
                    self._goal_scroll_unchanged = True
                    warn(f"培养目标：{GOAL_SCROLL_UNCHANGED_TEXT}（已二次滚动复核），停止查找")
                    break
                self.log_info("培养目标：二次滚动复核后清单内容已变化，继续筛选")
            last_signature = signature
            last_overview = current
            if current.state != "ready":
                continue
            last_ready_overview = current
            entry, step_reason = select_entry(current)
            if entry is not None:
                self.log_info(
                    f"培养目标：滚动到可刷条目「{entry.label}」"
                    f"（推断={entry.category or '未知'}/{entry.dungeon or '未知'}）")
                return entry, current, ""
            if step_reason and step_reason not in reasons:
                reasons.append(step_reason)
        final_overview = last_ready_overview or last_overview
        final_reason = "；".join(r for r in reasons if r)
        if self._goal_scroll_unchanged:
            final_reason = (
                f"{final_reason}（{GOAL_SCROLL_UNCHANGED_TEXT}）"
                if final_reason else GOAL_SCROLL_UNCHANGED_TEXT
            )
        return None, final_overview, final_reason

    def _open_goal_entry_with_skips(self, select_entry, excluded_keys, skip_state, after_open_tab=None):
        """从培养目标总览选并打开一个可用条目；未解锁传送点自动排除并回主世界重选。

        `select_entry(overview) -> (entry, reason)` 负责挑选本轮要打开的条目（调用方可在
        总览页内自行排除周本/预算不足项）；`after_open_tab()` 在每次进入历练页签后调用
        （历练增强路线用来读取/核对场景精力）。返回 `(entry, overview, reason)`；
        `entry` 非 None 表示入口已打开，否则 `reason` 为停止原因，跳过次数达到
        `MAX_GOAL_SKIPS` 时为 `GOAL_SKIP_LIMIT_TEXT`。
        """
        self._goal_scroll_unchanged = False
        while True:
            self._training_detail_open = False
            self._open_training_tab()
            if callable(after_open_tab):
                after_open_tab()
            overview = self._select_goal_tab()
            if overview.state in ("empty", "completed", "unreadable"):
                return None, overview, overview.reason
            entry, reason = select_entry(overview)
            if (entry is None and overview.state == "ready"
                    and str(reason).startswith("培养目标无符合条件的可刷条目")):
                # 只有「当前视野没有可刷条目」才滚动找折叠在下方的条目；预算/精力不足等
                # 选到了但领不起的停止不滚（避免在停止判定上多打滚轮输入）。
                entry, overview, reason = self._find_goal_entry_by_scrolling(
                    select_entry, overview, reason)
            if entry is None:
                return None, overview, reason
            try:
                self._open_goal_entry(entry)
                return entry, overview, ""
            except LockedWaypointError as exc:
                log_message = f"培养目标：跳过未解锁传送点「{entry.label}」（{exc.reason}）"
                if self._skip_goal_entry(excluded_keys, skip_state, entry.key, entry.dungeon, log_message):
                    return None, overview, GOAL_SKIP_LIMIT_TEXT

    # ---------------- 关卡「前往」→ 传送点 ----------------

    def _open_dungeon_entry(self):
        dungeon = self._training_dungeon_name()
        self._foreground_frame()
        cards = self._find_boxes(dungeon)
        if not cards:
            self._fail_with_evidence(
                f"关卡列表未识别到「{dungeon}」", "stamina_dungeon_missing")
        card = min(cards, key=lambda b: b.y)
        go = self._find_card_go_button(card)
        if go is None:
            self._fail_with_evidence(
                f"未在「{dungeon}」卡片附近找到「{GO_TEXT}」按钮", "stamina_go_missing")
        self.log_info(f"点击「{dungeon}」的「{GO_TEXT}」: {go}")
        self._ensure_foreground()
        self.click(go, after_sleep=ESC_SETTLE_SEC)
        self._training_detail_open = False
        if self._training_is_weekly():
            # 参考实现：重案回顾「前往」可直接打开难度/详情页，不经地图与沙漏；
            # 若仍走地图/传送点则沿用旧链路。两条路都要求 OCR 确认（PLANNED）。
            if self._wait_weekly_entry():
                self.log_info("已到达重案回顾入口/详情页")
                return
            if getattr(self, "_last_entrance_status", None) == "locked":
                self._handle_locked_waypoint(self._training_category_name(), dungeon)
            self._fail_with_evidence(
                f"点「{GO_TEXT}」后未进入重案回顾详情页或传送点"
                f"（未确认「{ENTER_DUNGEON_TEXT}」详情与地图「{QUICK_MOVE_TEXT}」）",
                "stamina_arrive_failed")
        if not self._wait_at_entrance():
            if getattr(self, "_last_entrance_status", None) == "locked":
                self._handle_locked_waypoint(self._training_category_name(), dungeon)
            self._fail_with_evidence(
                f"点「{GO_TEXT}」后未到达副本传送点"
                f"（地图页「{QUICK_MOVE_TEXT}」与主世界传送点均未确认）",
                "stamina_arrive_failed")
        self.log_info("已到达副本传送点")

    def _auto_skip_locked_enabled(self):
        return self._cfg_bool("Auto Skip Locked Dungeon", True)

    def _is_waypoint_locked(self, boxes=None):
        """地图页存在「追踪/未解锁」且无「快速移动」、不在主世界/详情页时判定未解锁。"""
        if self._at_entrance() or self._is_dungeon_dialog():
            return False
        if self._find_boxes(QUICK_MOVE_TEXT):
            return False
        if boxes is None:
            try:
                for marker in LOCKED_WAYPOINT_TEXTS:
                    if self._find_boxes_containing(marker):
                        return True
            except AttributeError:
                return False
            return False
        texts = [self._training_box_text(b) for b in boxes]
        if any(QUICK_MOVE_TEXT in t for t in texts):
            return False
        return any(marker in t for t in texts for marker in LOCKED_WAYPOINT_TEXTS)

    def _dismiss_locked_map_to_training(self):
        """从传送点未解锁的地图页按 ESC 退回历练分类页。"""
        category = self._training_category_name()
        for _ in range(3):
            self._foreground_frame()
            if self._training_cards_visible(category) or self._is_training_page():
                return True
            self._ensure_foreground()
            self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
        return self._is_training_page() or self._training_cards_visible(category)

    def _handle_locked_waypoint(self, category, dungeon):
        reason = f"副本「{dungeon}」传送点未解锁（地图页未出现「{QUICK_MOVE_TEXT}」）"
        if not self._auto_skip_locked_enabled():
            self._fail_with_evidence(reason, "stamina_waypoint_locked")
        self.log_info(f"{reason}，退回历练列表准备切换下一本")
        self._dismiss_locked_map_to_training()
        raise LockedWaypointError(category, dungeon, reason)

    def _open_dungeon_entry_with_fallback(self, candidates=None):
        """打开目标副本入口；传送点未解锁且开启自动换本时切换同分类下一本。"""
        category = self._training_category_name()
        current = self._training_dungeon_name()
        if candidates is None:
            if self._auto_skip_locked_enabled():
                ordered = [current, *training_dungeons.fallback_dungeons(category, current)]
            else:
                ordered = [current]
        else:
            ordered = list(candidates)
        last_error = None
        for idx, dungeon in enumerate(ordered):
            if idx > 0:
                self.log_info(f"未解锁自动换本：{category} → 尝试下一本「{dungeon}」")
                self._set_active_training_target(category, dungeon)
                if not self._training_cards_visible(category):
                    self._select_training_category()
            try:
                self._open_dungeon_entry()
                return dungeon
            except LockedWaypointError as exc:
                last_error = exc
                if not self._auto_skip_locked_enabled():
                    self._fail_with_evidence(exc.reason, "stamina_waypoint_locked")
        self._fail_with_evidence(
            f"分类「{category}」下所有候选副本传送点均未解锁（已尝试：{'、'.join(ordered)}）"
            + (f"；最后原因：{last_error.reason}" if last_error else ""),
            "stamina_all_waypoints_locked")

    def _wait_weekly_entry(self, timeout=None):
        """重案回顾「前往」后等待直接打开详情页或到达传送点；失败返回 False。"""
        self._last_entrance_status = "timeout"
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        quick_move_clicked = False
        locked_hits = 0
        while True:
            self._foreground_frame()
            if self._is_dungeon_dialog():
                self._training_detail_open = True
                self._last_entrance_status = "arrived"
                self.log_info("重案回顾「前往」直接打开详情/难度页")
                return True
            if not quick_move_clicked:
                buttons = self._find_boxes(QUICK_MOVE_TEXT)
                if buttons:
                    button = max(buttons, key=lambda b: b.y)
                    self.log_info(f"进入副本详情地图页，点击「{QUICK_MOVE_TEXT}」: {button}")
                    self._ensure_foreground()
                    self.click(button, after_sleep=ESC_SETTLE_SEC)
                    quick_move_clicked = True
                    locked_hits = 0
                    deadline = time.time() + self._ui_timeout()
                elif self._is_waypoint_locked():
                    locked_hits += 1
                    if locked_hits >= 2:
                        self._last_entrance_status = "locked"
                        return False
                else:
                    locked_hits = 0
            if self._at_entrance(quick_move_clicked=quick_move_clicked):
                self._last_entrance_status = "arrived"
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(0.8)

    def _find_card_go_button(self, card_box):
        card_cx = card_box.x + card_box.width / 2
        below = [b for b in self._find_boxes(GO_TEXT) if b.y > card_box.y]
        if not below:
            return None
        return min(below, key=lambda b: abs((b.x + b.width / 2) - card_cx))

    def _wait_at_entrance_status(self, timeout=None):
        """等待到达传送点：返回 'arrived' / 'locked' / 'timeout'。"""
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        quick_move_clicked = False
        locked_hits = 0
        while True:
            self._foreground_frame()
            if not quick_move_clicked:
                buttons = self._find_boxes(QUICK_MOVE_TEXT)
                if buttons:
                    button = max(buttons, key=lambda b: b.y)
                    self.log_info(f"进入副本详情地图页，点击「{QUICK_MOVE_TEXT}」: {button}")
                    self._ensure_foreground()
                    self.click(button, after_sleep=ESC_SETTLE_SEC)
                    quick_move_clicked = True
                    locked_hits = 0
                    deadline = time.time() + self._ui_timeout()
                elif self._is_waypoint_locked():
                    locked_hits += 1
                    if locked_hits >= 2:
                        self._last_entrance_status = "locked"
                        return "locked"
                else:
                    locked_hits = 0
            if self._at_entrance(quick_move_clicked=quick_move_clicked):
                self._last_entrance_status = "arrived"
                return "arrived"
            if time.time() >= deadline:
                self._last_entrance_status = "timeout"
                return "timeout"
            self._safe_sleep(0.8)

    def _wait_at_entrance(self, timeout=None):
        return self._wait_at_entrance_status(timeout=timeout) == "arrived"

    def _at_entrance(self, quick_move_clicked=False):
        if not self._is_main_world():
            return False
        if quick_move_clicked and not self._find_boxes(QUICK_MOVE_TEXT):
            # 2026-12-29 实机：点「快速移动」后地图页关闭，主世界传送点画面（沙漏旁）不显示
            # 副本名/分类名，旧判定只能靠地图页残留文字碰巧命中（同日第 4 轮 pass、第 5 轮
            # fail：传送后沙漏就在 4m 前却报未到达）。快速移动已点、主世界 HUD 已出现且
            # 「快速移动」按钮消失即视为已到传送点，随后由「开启历练」提示继续把关。
            return True
        if (getattr(self, "_training_goal_dynamic_target", False)
                and not getattr(self, "_active_training_dungeon", None)):
            if self._find_boxes(OPEN_PROMPT_TEXT):
                return True
            for cat in training_dungeons.CATEGORY_ORDER:
                if self._find_boxes(cat):
                    return True
                for name in training_dungeons.dungeon_names(cat):
                    if self._find_boxes(name):
                        return True
            return False
        return bool(self._find_boxes(self._training_dungeon_name())
                    or self._find_boxes(self._training_category_name()))

    # ---------------- 走到沙漏边 →「开启历练」→ 副本详情页 ----------------

    def _approach_open_prompt(self):
        if getattr(self, "_training_detail_open", False):
            self.log_info("已在副本详情页，跳过靠近沙漏/开启历练提示")
            return
        step = self._cfg_float("Approach Step Seconds", APPROACH_STEP_SEC)
        max_steps = max(1, self._cfg_int("Max Approach Steps", APPROACH_STEPS))
        for direction in ("w", "s"):
            for step_index in range(1, max_steps + 1):
                if self._prompt_visible():
                    self.log_info(
                        f"走到沙漏边缘识别到「{OPEN_PROMPT_TEXT}」交互提示"
                        f"（{direction.upper()} 方向走了 {step_index - 1} 步）")
                    return
                self._step_key(direction, step)
        if self._prompt_visible():
            self.log_info(f"走到沙漏边缘识别到「{OPEN_PROMPT_TEXT}」交互提示")
            return
        if self._cfg_bool("Approach Obstacle Unstuck", False):
            for strafe in ("d", "a"):
                self._step_key(strafe, step)
                self._jump_forward_obstacle(0.45)
                if self._prompt_visible():
                    self.log_info(f"侧移 {strafe.upper()} + 跳跃脱困后识别到「{OPEN_PROMPT_TEXT}」交互提示")
                    return
        self._fail_with_evidence(
            f"前进 {max_steps} 步 + 后退 {max_steps} 步仍未识别到「{OPEN_PROMPT_TEXT}」交互提示",
            "stamina_open_prompt_failed")

    def _jump_forward_obstacle(self, walk_sec=0.45):
        """遇低矮栏杆/花坛时前推 + 跳跃翻越（经过输入守卫，finally 确保松开 W）。"""
        self._ensure_foreground()
        self.send_key_down("w")
        try:
            self.send_key("space", after_sleep=0.12)
            self._safe_sleep(max(0.05, float(walk_sec)))
        finally:
            self.send_key_up("w")
        self._safe_sleep(APPROACH_SETTLE_SEC)

    def _step_key(self, key, seconds):
        self._ensure_foreground()
        self.send_key_down(key)
        try:
            self._safe_sleep(seconds)
        finally:
            self.send_key_up(key)
        self._safe_sleep(APPROACH_SETTLE_SEC)

    def _prompt_visible(self):
        self._foreground_frame()
        return bool(self._find_boxes(OPEN_PROMPT_TEXT))

    def _press_open_prompt(self):
        if getattr(self, "_training_detail_open", False):
            self.log_info("已在副本详情页，跳过按 F 开启历练")
            return
        for attempt in range(1, OPEN_PROMPT_MAX_ATTEMPTS + 1):
            self._ensure_foreground()
            if attempt == 1:
                self.log_info(f"按 F 交互「{OPEN_PROMPT_TEXT}」")
            else:
                self.log_info(
                    f"按 F 后未进入详情页但「{OPEN_PROMPT_TEXT}」提示仍在：重按 F"
                    f"（第 {attempt}/{OPEN_PROMPT_MAX_ATTEMPTS} 次）")
            self.send_key(
                "f", down_time=OPEN_PROMPT_HOLD_SEC, after_sleep=ESC_SETTLE_SEC)
            if self._wait_dungeon_dialog(timeout=OPEN_PROMPT_ATTEMPT_WAIT):
                self.log_info("已打开历练副本详情页")
                return
            if attempt >= OPEN_PROMPT_MAX_ATTEMPTS:
                break
            if not self._open_prompt_still_visible():
                break
        markers = self._training_dialog_markers()
        self._fail_with_evidence(
            f"按 F 后未进入「{self._training_dungeon_name()}」详情页"
            f"（未同时识别到「{'」「'.join(markers)}」）",
            "stamina_dialog_failed")

    def _open_prompt_still_visible(self):
        """重按 F 前复核「开启历练」提示仍在（提示消失/取帧失败都不盲按）。"""
        try:
            return bool(self._prompt_visible())
        except Exception as exc:
            self.log_info(f"复核「{OPEN_PROMPT_TEXT}」提示失败（不再重按）: {exc}")
            return False

    def _wait_dungeon_dialog(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            if self._is_dungeon_dialog():
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    def _is_dungeon_dialog(self):
        if not all(self._find_boxes(text) for text in self._training_dialog_markers()):
            return False
        if (getattr(self, "_training_goal_dynamic_target", False)
                and not getattr(self, "_active_training_dungeon", None)):
            texts = [self._training_box_text(box) for box in (self.ocr(log=False) or [])]
            if training_rules.parse_difficulty_title(texts) is not None:
                return True
            _, inf_dungeon, _ = training_goal.infer_dungeon_from_texts(texts)
            return bool(inf_dungeon)
        return bool(self._find_boxes_containing(self._training_dungeon_name()))

    # ---------------- 难度选择（PLANNED：需实机取证标题/选项坐标） ----------------

    def _select_training_difficulty(self):
        """按 Training Difficulty 切换副本难度；auto 需要最高已解锁阶数，读不到不猜。"""
        requested = self.config.get("Training Difficulty", training_plan.DEFAULT_DIFFICULTY)
        normalized, error = training_plan.normalize_difficulty(requested)
        if error:
            self._fail_with_evidence(error, "stamina_difficulty_invalid")
        self._foreground_frame()
        boxes = self.ocr(log=False) or []
        texts = [self._training_box_text(box) for box in boxes]
        parsed = training_rules.parse_difficulty_title(texts)
        if parsed is None:
            self._fail_with_evidence(
                "无法从历练详情页标题识别副本名与当前难度（PLANNED，需实机取证；拒绝猜难度）",
                "stamina_difficulty_title_unreadable")
        current_name, current_tier = parsed
        dungeon = self._training_dungeon_name()
        if current_name != dungeon:
            self._fail_with_evidence(
                "历练详情页副本「%s」与配置「%s」不一致，未切换难度" % (current_name, dungeon),
                "stamina_difficulty_dungeon_mismatch")
        max_unlocked = self._training_max_unlocked_tier(boxes)
        resolved, resolve_error = training_plan.resolve_difficulty(
            requested, select_difficulty=True, max_unlocked=max_unlocked)
        if resolve_error:
            self._fail_with_evidence(resolve_error, "stamina_difficulty_unresolved")
        if resolved == current_tier:
            self.log_info("当前已是目标难度 %s，无需切换" % training_plan.difficulty_label(resolved))
            return current_tier
        x_text = self._training_config_text("Training Difficulty Option X", "")
        y_first_text = self._training_config_text("Training Difficulty Option Y First", "")
        y_step_text = self._training_config_text("Training Difficulty Option Y Step", "")
        try:
            x = float(x_text)
            y_first = float(y_first_text)
            y_step = float(y_step_text)
        except ValueError:
            self._fail_with_evidence(
                "未配置难度选项坐标（Training Difficulty Option X / Y First / Y Step，"
                "PLANNED 需实机取证），拒绝点击",
                "stamina_difficulty_coords_missing")
        y = y_first + y_step * (resolved - 1)
        px, py = self._training_pixel_point(x, y)
        self.log_info(
            "切换历练难度：%s → %s，点击 (%d, %d)" % (
                training_plan.difficulty_label(current_tier),
                training_plan.difficulty_label(resolved), px, py))
        self._ensure_foreground()
        self.click(px, py, after_sleep=ESC_SETTLE_SEC)
        if not self._wait_difficulty_title(resolved):
            self._fail_with_evidence(
                "点击难度 %s 后标题未确认切换到目标阶数（PLANNED，需实机取证）"
                % training_plan.difficulty_label(resolved),
                "stamina_difficulty_switch_failed")
        self.log_info("已切换到难度 %s 并复核标题" % training_plan.difficulty_label(resolved))
        return resolved

    def _wait_difficulty_title(self, expected_tier, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            texts = [self._training_box_text(box) for box in (self.ocr(log=False) or [])]
            parsed = training_rules.parse_difficulty_title(texts)
            if parsed and parsed[1] == expected_tier:
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(0.8)

    # ---------------- 周本（重案回顾）：次数读取 / 搭档页 ----------------

    def _read_weekly_quota(self):
        """读取重案回顾详情页「本周可收取奖励次数:N/M」；读不到不猜。"""
        self._foreground_frame()
        boxes = self.ocr(log=False) or []
        texts = [self._training_box_text(box) for box in boxes]
        parsed = training_rules.parse_weekly_quota(texts)
        if parsed is None:
            self._fail_with_evidence(
                "重案回顾详情页未读到「本周可收取奖励次数:N/M」（PLANNED，需实机取证），"
                "不猜是否领奖/是否无奖励试炼",
                "stamina_weekly_quota_unreadable")
        self._training_weekly_quota = parsed[0]
        self.log_info("重案回顾本周剩余奖励次数 %d/%d" % parsed)
        return parsed

    def _weekly_party_start(self):
        """周本搭档页：沿用当前编队点「开始战斗」；次数已满先确认进入（只打一场、不领奖）。"""
        hint_text = self._training_config_text("Weekly No Reward Hint", WEEKLY_NO_REWARD_HINT)
        confirm_text = self._training_config_text("Weekly Confirm Text", WEEKLY_CONFIRM_TEXT)
        cancel_text = self._training_config_text("Weekly Cancel Text", WEEKLY_CANCEL_TEXT)
        title_text = self._training_config_text("Weekly Party Title Text", WEEKLY_PARTY_TITLE_TEXT)
        start_text = self._training_config_text("Weekly Start Text", WEEKLY_START_TEXT)
        quick_text = self._training_config_text("Weekly Quick Team Text", WEEKLY_QUICK_TEAM_TEXT)
        deadline = time.time() + max(1, self._ui_timeout())
        confirm_clicks = 0
        while True:
            self._foreground_frame()
            boxes = self.ocr(log=False) or []
            texts = [self._training_box_text(box) for box in boxes]
            if training_rules.weekly_no_reward_prompt(texts, hint_text):
                confirm_pattern = self._text_pattern(confirm_text)
                cancel_pattern = self._text_pattern(cancel_text)
                confirms = [b for b in boxes if confirm_pattern.match(self._training_box_text(b))]
                cancels = [b for b in boxes if cancel_pattern.match(self._training_box_text(b))]
                hints = [b for b in boxes if hint_text in self._training_box_text(b)]
                if not confirms or not cancels or not hints:
                    self._fail_with_evidence(
                        "周本「%s」弹窗未同时识别到提示、「%s」与「%s」按钮，未点击"
                        % (hint_text, cancel_text, confirm_text),
                        "stamina_weekly_confirm_missing")
                if confirm_clicks >= 1:
                    self._fail_with_evidence(
                        "周本无奖励确认弹窗点击后仍未关闭，停止重复确认",
                        "stamina_weekly_confirm_stuck")
                hint_box = max(hints, key=lambda b: b.y + b.height)
                below = [b for b in confirms if b.y >= hint_box.y] or confirms
                confirm_box = max(below, key=lambda b: b.y)
                self.log_info("重案回顾：本周奖励次数已满，确认进入（只打一场、不领奖）")
                self._training_weekly_trial = True
                self._ensure_foreground()
                self.click(confirm_box, after_sleep=0.85)
                confirm_clicks += 1
                continue
            start_pattern = self._text_pattern(start_text)
            starts = [b for b in boxes if start_pattern.match(self._training_box_text(b))]
            title_ok = any(title_text in text for text in texts)
            if starts and title_ok:
                if any(quick_text in text for text in texts):
                    self.log_info("重案回顾搭档页：沿用当前编队（不点「%s」）" % quick_text)
                button = max(starts, key=lambda b: b.y)
                self.log_info("重案回顾：点击「%s」开始战斗: %s" % (start_text, button))
                self._ensure_foreground()
                self.click(button, after_sleep=ESC_SETTLE_SEC)
                return
            if time.time() >= deadline:
                self._fail_with_evidence(
                    "未识别到周本搭档页「%s」与「%s」（PLANNED，需实机取证）"
                    % (title_text, start_text),
                    "stamina_weekly_party_failed")
            self._safe_sleep(0.8)

    # ---------------- 「进入历练」→ 确认进入副本 ----------------

    def _enter_dungeon(self):
        self._training_weekly_trial = False
        weekly = self._training_is_weekly()
        if weekly and getattr(self, "_training_weekly_quota", None) is None:
            # 周本：先读本周剩余奖励次数（场景值），读不到不发输入；次数为 0 时进入后只打一场、不领奖。
            self._read_weekly_quota()
        if self._training_select_difficulty_enabled():
            self._select_training_difficulty()
        boxes = self._find_boxes(ENTER_DUNGEON_TEXT)
        if not boxes:
            self._fail_with_evidence(
                f"副本详情页未识别到「{ENTER_DUNGEON_TEXT}」按钮", "stamina_enter_button_missing")
        button = max(boxes, key=lambda b: b.y)
        dungeon = self._training_dungeon_name()
        combat_marker = self._training_combat_marker()
        self.log_info(f"点击「{ENTER_DUNGEON_TEXT}」: {button}")
        self._ensure_foreground()
        token = self._begin_claim(
            module_id="stamina",
            action_id="enter_dungeon",
            expected_page=dungeon,
            target_key=f"{button.name}@{round(button.x)},{round(button.y)}",
            expected_effect=f"点击「{ENTER_DUNGEON_TEXT}」后识别到副本内 HUD「{combat_marker}」",
        )
        try:
            self.click(button, after_sleep=ESC_SETTLE_SEC)
        except Exception:
            self._mark_claim_uncertain(token, f"点击「{ENTER_DUNGEON_TEXT}」过程中抛出异常，结果未知")
            raise
        if weekly:
            if getattr(self, "_training_weekly_quota", None) == 0:
                self._training_weekly_trial = True
            try:
                self._weekly_party_start()
            except Exception:
                self._mark_claim_uncertain(
                    token, f"周本搭档页开始战斗过程中异常/未确认: {ENTER_DUNGEON_TEXT}")
                raise
        if not self._wait_combat_started():
            self._mark_claim_uncertain(
                token, f"点击「{ENTER_DUNGEON_TEXT}」后未识别到「{combat_marker}」")
            self._fail_with_evidence(
                f"点击「{ENTER_DUNGEON_TEXT}」后未进入副本（未识别到「{combat_marker}」）",
                "stamina_enter_failed")
        self._confirm_claim(token, f"点击后识别到副本内 HUD「{combat_marker}」")

    def _wait_combat_started(self, timeout=None):
        marker = self._training_combat_marker()
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            if self._find_boxes_containing(marker):
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)


STAMINA_UI_DEFAULT_CONFIG = {
    "历练分类": "日常筹备",
    "培养目标材料范围": "全部材料",
    "日常筹备副本": "实战锻炼",
    "潜质探索副本": "燃烧实验",
    "行装整顿副本": "狼王的狩猎",
    "手法积累副本": "英雄的道路",
    "重案回顾副本": "永恒与瞬息",
    "领奖倍率": TRAINING_MULTIPLIER_LABELS[0],
    "清空体力": False,
    "最大场次": 1,
    "精力预算": 0,
    "预留精力": 0,
    "副本内自动战斗": True,
    "高级选项": False,
    "多副本队列": "",
    "无目标兜底副本": training_goal.GOAL_FALLBACK_AUTO_LABEL,
    "结算直接再来一次": False,
    "未解锁自动换本": True,
}

STAMINA_UI_CONFIG_DESCRIPTION = {
    "历练分类": "选择要刷的历练大类，或选择「培养目标」自动跟随当前目标刷材料",
    "培养目标材料范围": "选择「培养目标」时限定刷取的材料分类，或按全部材料自动循环",
    "日常筹备副本": "日常筹备分类下要刷的副本（单场 30 精力）",
    "潜质探索副本": "潜质探索分类下要刷的副本（单场 30 精力）",
    "行装整顿副本": "行装整顿分类下要刷的副本（单场 30 精力）",
    "手法积累副本": "手法积累分类下要刷的副本（单场 30 精力）",
    "重案回顾副本": "每周首领副本（单场 60 精力，仅单倍档）",
    "领奖倍率": "通关回沙漏领奖时选择的精力倍率；重案回顾固定单倍",
    "清空体力": "打到不能打为止（忽略最大场次和精力预算，仍遵守领奖倍率、预留精力与周本奖励次数上限）",
    "最大场次": "单次最多刷取几场副本（1-8 场）",
    "精力预算": "本轮最多消耗的精力上限（0 表示不限，仅单场有效；多场请填预算）",
    "预留精力": "每次领奖后至少保留的精力余额，不足时自动停止",
    "副本内自动战斗": "进本后自动战斗；关闭时仅等待副本结束（用于排查流程）",
    "高级选项": "展开多副本队列与原地续战等进阶设置",
    "多副本队列": "按顺序刷多个副本，如「实战锻炼x2;动机分析x1」，留空则只刷上方单个副本",
    "无目标兜底副本": "选择「培养目标」且当前没有可消耗精力刷取的副本时，自动改刷此固定副本（多副本队列非空时优先按队列执行）",
    "结算直接再来一次": "领奖结算页直接点「再来一次」继续挑战（未实机校准，默认关闭）",
    "未解锁自动换本": "目标副本传送点未解锁时自动切换同分类下一座已解锁副本",
}

STAMINA_UI_CONFIG_TYPE = {
    "历练分类": {
        "type": "drop_down",
        "options": [training_goal.GOAL_TAB_TEXT, *training_dungeons.CATEGORY_ORDER],
        "sub_configs": {
            training_goal.GOAL_TAB_TEXT: ["培养目标材料范围"],
            **TRAINING_CATEGORY_DUNGEON_KEYS,
        },
    },
    "培养目标材料范围": {
        "type": "drop_down",
        "options": list(training_goal.GOAL_SCOPE_LABELS),
    },
    **{
        key: {
            "type": "drop_down",
            "options": list(training_dungeons.dungeon_names(category)),
        }
        for category, key in TRAINING_CATEGORY_DUNGEON_KEYS.items()
    },
    "领奖倍率": {
        "type": "drop_down",
        "options": list(TRAINING_MULTIPLIER_LABELS),
    },
    "清空体力": {
        "sub_configs": {
            False: ["最大场次", "精力预算"],
        },
    },
    "最大场次": {"min": 1, "max": 8, "step": 1},
    "精力预算": {"min": 0, "max": 240, "step": 30},
    "预留精力": {"min": 0, "max": 240, "step": 10},
    "高级选项": {
        "sub_configs": {
            True: ["多副本队列", "无目标兜底副本", "结算直接再来一次", "未解锁自动换本"],
        },
    },
    "无目标兜底副本": {
        "type": "drop_down",
        "options": list(training_goal.GOAL_FALLBACK_LABELS),
    },
}


class StaminaTask(StaminaFlowMixin, GameTaskBase):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="历练清体力",
            description="配置副本倍率场次，单跑仅进本",
            icon="pulse",
            group="日常",
        )
        self.default_config.update(dict(STAMINA_UI_DEFAULT_CONFIG))
        self.config_description.update(dict(STAMINA_UI_CONFIG_DESCRIPTION))
        if not hasattr(self, "config_type") or self.config_type is None:
            self.config_type = {}
        self.config_type.update({k: dict(v) for k, v in STAMINA_UI_CONFIG_TYPE.items()})
        # 独立可见的日常子任务卡片：一条龙运行「历练清体力」时自动读取此处的配置。
        self.visible = True

    def run(self):
        if not is_admin():
            raise TaskDisabledException(
                "白银之城的游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        with merged_task_config(self, stamina_config_to_runtime(self.config)):
            self._assert_claim_journal_clear()
            self._attach_game()
            self._ensure_main_world("清体力", "stamina_not_main_world")
            if self._training_follow_goal():
                self._enter_goal_dungeon_from_goal_tab()
                return
            self._open_training_tab()
            self._select_training_category()
            self._open_dungeon_entry_with_fallback()
            self._approach_open_prompt()
            self._press_open_prompt()
            self._enter_dungeon()
            self.log_info(
                "已进入历练副本「%s」（清体力只负责开启副本；战斗/回主世界请用一条龙）"
                % self._training_dungeon_name())

    def _enter_goal_dungeon_from_goal_tab(self):
        """清体力单跑：按培养目标总览选可用条目并进入副本（无可用条目则按固定配置兜底）。"""
        excluded_keys = set()
        skip_state = {"count": 0}
        mult_mode = training_plan.normalize_multiplier(
            self.config.get("Training Multiplier", "single"))[0] or "single"
        skip_non_stamina = self._cfg_bool(
            training_goal.CONFIG_GOAL_SKIP_NON_STAMINA, True)
        scope = self._training_goal_scope()

        def select_entry(overview):
            return training_goal.select_goal_entry(
                overview,
                scope=scope,
                multiplier_mode=mult_mode,
                skip_non_stamina=skip_non_stamina,
                excluded_keys=excluded_keys,
            )

        try:
            entry, overview, reason = self._open_goal_entry_with_skips(
                select_entry, excluded_keys, skip_state)
            if entry is None:
                if overview is not None and overview.state == "unreadable":
                    self._fail_with_evidence(
                        f"培养目标总览页无法识别：{overview.reason}",
                        "stamina_goal_overview_unreadable")
                fb_cfg, fb_err = training_goal.resolve_goal_fallback_config(self.config)
                if fb_err:
                    self._fail_with_evidence(
                        f"培养目标兜底配置非法：{fb_err}",
                        "stamina_selection_invalid")
                if fb_cfg is not None:
                    queue_items, q_err = training_plan.normalize_queue(
                        fb_cfg.get("Training Queue"))
                    if q_err:
                        self._fail_with_evidence(
                            f"培养目标兜底队列非法：{q_err}",
                            "stamina_selection_invalid")
                    if queue_items:
                        fb_cat, fb_dungeon = queue_items[0].category, queue_items[0].dungeon
                    else:
                        fb_cat = fb_cfg["Training Category"]
                        fb_dungeon = fb_cfg["Training Dungeon"]
                    self.log_info(
                        f"培养目标无可刷体力副本（{reason}），"
                        f"改用固定配置「{fb_cat}/{fb_dungeon}」开启副本")
                    if reason == GOAL_SKIP_LIMIT_TEXT:
                        self._open_training_tab()
                    self._set_active_training_target(fb_cat, fb_dungeon)
                    self._training_goal_dynamic_target = False
                    self._select_training_category()
                    self._open_dungeon_entry_with_fallback()
                    self._approach_open_prompt()
                    self._press_open_prompt()
                    self._enter_dungeon()
                    self.log_info(
                        "已进入历练副本「%s」（培养目标无可用副本，按固定配置开启；战斗/回主世界请用一条龙）"
                        % self._training_dungeon_name())
                    return
                if overview is not None and overview.state in ("empty", "completed"):
                    self.log_info(f"培养目标：{overview.reason}，跳过开启副本")
                    return
                if reason == GOAL_SKIP_LIMIT_TEXT:
                    self._fail_with_evidence(
                        "培养目标：跳过未解锁传送点次数达到上限",
                        "stamina_all_goal_waypoints_locked")
                if skip_state["count"] > 0:
                    self._fail_with_evidence(
                        f"培养目标：所有候选副本传送点均未解锁或不可用（{reason}）",
                        "stamina_all_goal_waypoints_locked")
                self.log_info(f"培养目标：{reason}，跳过开启副本")
                return
            self._approach_open_prompt()
            self._press_open_prompt()
            self._resolve_dungeon_from_dialog()
            self._enter_dungeon()
            self.log_info(
                "已进入培养目标历练副本「%s」（清体力只负责开启副本；战斗/回主世界请用一条龙）"
                % self._training_dungeon_name())
        finally:
            self._clear_active_training_target()
            self._training_goal_dynamic_target = False
