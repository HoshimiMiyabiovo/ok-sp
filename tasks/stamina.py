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

from tasks import training_dungeons, training_plan, training_rules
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
OPEN_PROMPT_TEXT = "开启历练"
ENTER_DUNGEON_TEXT = "进入历练"
DIALOG_MARKER_TEXTS = ("敌方情报", "进入历练")
COMBAT_MARKER_TEXT = "击败所有敌人"
UI_TIMEOUT = 15
ESC_SETTLE_SEC = 1.5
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
        return training_plan.config_category(getattr(self, "config", None))

    def _training_dungeon_name(self):
        return training_plan.config_dungeon(getattr(self, "config", None))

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
            self._fail_with_evidence(
                f"点「{GO_TEXT}」后未进入重案回顾详情页或传送点"
                f"（未确认「{ENTER_DUNGEON_TEXT}」详情与地图「{QUICK_MOVE_TEXT}」）",
                "stamina_arrive_failed")
        if not self._wait_at_entrance():
            self._fail_with_evidence(
                f"点「{GO_TEXT}」后未到达副本传送点"
                f"（地图页「{QUICK_MOVE_TEXT}」与主世界传送点均未确认）",
                "stamina_arrive_failed")
        self.log_info("已到达副本传送点")

    def _wait_weekly_entry(self, timeout=None):
        """重案回顾「前往」后等待直接打开详情页或到达传送点；失败返回 False。"""
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        quick_move_clicked = False
        while True:
            self._foreground_frame()
            if self._is_dungeon_dialog():
                self._training_detail_open = True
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
                    deadline = time.time() + self._ui_timeout()
            if self._at_entrance():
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

    def _wait_at_entrance(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        quick_move_clicked = False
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
                    deadline = time.time() + self._ui_timeout()
            if self._at_entrance():
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(0.8)

    def _at_entrance(self):
        if not self._is_main_world():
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
        self._fail_with_evidence(
            f"前进 {max_steps} 步 + 后退 {max_steps} 步仍未识别到「{OPEN_PROMPT_TEXT}」交互提示",
            "stamina_open_prompt_failed")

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
        self._ensure_foreground()
        self.log_info(f"按 F 交互「{OPEN_PROMPT_TEXT}」")
        self.send_key("f", after_sleep=ESC_SETTLE_SEC)
        if not self._wait_dungeon_dialog():
            markers = self._training_dialog_markers()
            self._fail_with_evidence(
                f"按 F 后未进入「{self._training_dungeon_name()}」详情页"
                f"（未同时识别到「{'」「'.join(markers)}」）",
                "stamina_dialog_failed")
        self.log_info("已打开历练副本详情页")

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
        return (all(self._find_boxes(text) for text in self._training_dialog_markers())
                and bool(self._find_boxes_containing(self._training_dungeon_name())))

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
    "结算直接再来一次": False,
}

STAMINA_UI_CONFIG_DESCRIPTION = {
    "历练分类": "选择要刷的历练大类，下方会自动显示对应分类的副本列表",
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
    "结算直接再来一次": "领奖结算页直接点「再来一次」继续挑战（未实机校准，默认关闭）",
}

STAMINA_UI_CONFIG_TYPE = {
    "历练分类": {
        "type": "drop_down",
        "options": list(training_dungeons.CATEGORY_ORDER),
        "sub_configs": dict(TRAINING_CATEGORY_DUNGEON_KEYS),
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
            True: ["多副本队列", "结算直接再来一次"],
        },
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
            self._open_training_tab()
            self._select_training_category()
            self._open_dungeon_entry()
            self._approach_open_prompt()
            self._press_open_prompt()
            self._enter_dungeon()
            self.log_info(
                "已进入历练副本「%s」（清体力只负责开启副本；战斗/回主世界请用一条龙）"
                % self._training_dungeon_name())
