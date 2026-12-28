"""白银之城「补活跃」（offline/planned，默认关闭，尚未实机验证）。

流程（参考 Els00Qan/ok-sp daily.py 的 gifts()、daily_roam.py 与 使用说明.md；**本仓库没有相关**
**实机截图，全部区域/文案为参考默认值、可通过配置覆盖；`Run Active Boost` 默认 False，**
**关闭时不发送任何输入**）：
1. 主世界 → 待办事项 → 城中漫游（复用 TodoDailyFlowMixin 入口）→ 读取活跃分与任务进度
   （累计消耗150点精力 / 累计消耗10点空闲行程 / 使用任意1个消耗品），读数缺失/冲突跳过；
2. 阈值：只有活跃<100 且今日精力消耗<150 才补活跃；
3. 峰值咖啡：仅当「累计消耗10点空闲行程」进度 0..9 时，至多一局峰值营业 5 份共 10 点；
   需要调用宿主注入的咖啡流程回调（`set_coffee_runner(callback)`，签名 callback(task, plan)；
   未注入回调则跳过，不尝试自己走咖啡流程）；
4. 绿色消耗品：仅当「使用任意1个消耗品」进度 0/1 时点同行「前往」去背包；按格子底色筛
   绿色品质、选库存最多者（并列取上到下/左到右）→ 核对右侧分类「消耗品」与数量 xN →
   写 ActionJournal 后点「使用」→ 弹窗无风险文案时只确认一次（仍在则取消）→ 核对库存减 1
   （或格位消失且绿色候选少 1）→ confirm；未确认 mark_uncertain + 截图/全量 OCR 失败，不重复确认；
5. 返回主世界并记录摘要。

边界：不点已有咖啡账单/不替用户确认付费内容、不买体力；库存数量读不清时跳过（未知可能最大）；
不使用非绿色品质物品、不重复确认、不猜坐标。全部测试离线（假帧/假 OCR/mock）。
"""

import re
import time

import cv2
from ok import Box, TaskDisabledException
from ok.util.process import is_admin

from tasks import boost_rules
from tasks.daily import TodoDailyFlowMixin
from tasks.framework.evidence import EvidenceLevel
from tasks.game_base import DEFAULT_MAIN_WORLD_FEATURES, GameTaskBase
from tasks.task_ui import apply_task_ui

ACTIVE_BOOST_EVIDENCE = EvidenceLevel.PLANNED
ACTIVE_BOOST_GATE_KEY = "Run Active Boost"
ROAM_ENERGY_TITLE = boost_rules.ENERGY_TASK_TITLE
ROAM_LEISURE_TITLE = boost_rules.LEISURE_TASK_TITLE
ROAM_ITEM_TITLE = boost_rules.ITEM_TASK_TITLE
ROAM_BUTTON_TEXT = boost_rules.ROAM_BUTTON_TEXT
BAG_MARKER_TEXT = "消耗品"
BAG_USE_TEXT = "使用"
BAG_CATEGORY_TEXT = boost_rules.ITEM_CATEGORY_TEXT
BAG_CONFIRM_TEXT = boost_rules.DIALOG_CONFIRM_TEXT
BAG_CANCEL_TEXT = boost_rules.DIALOG_CANCEL_TEXT
BAG_BACK_TEXT = ""
BAG_BACK_POINT = "%.4f,%.4f" % boost_rules.BAG_BACK_POINT
BAG_BACK_POINT_SIZE = 0.03
ROAM_BUTTON_POINT_SIZE = 0.035
BAG_SLOT_CLICK_WIDTH = 0.04
BAG_SLOT_CLICK_HEIGHT = 0.05
BAG_GREEN_HSV_LOW = ",".join(str(value) for value in boost_rules.GREEN_HSV_LOW)
BAG_GREEN_HSV_HIGH = ",".join(str(value) for value in boost_rules.GREEN_HSV_HIGH)
BAG_GREEN_MIN_PIXELS = boost_rules.GREEN_MIN_PIXELS
BAG_GREEN_STRIP_MAX_MEDIAN = boost_rules.GREEN_STRIP_MAX_MEDIAN
BAG_SELECT_SETTLE_SEC = 0.5
BAG_USE_RECEIPT_TIMEOUT = 8.0
BAG_PAGE_TIMEOUT = 15.0
BAG_POLL_SEC = 0.5
UI_TIMEOUT = 15
ESC_SETTLE_SEC = 1.5

ACTIVE_BOOST_DEFAULT_CONFIG = {
    ACTIVE_BOOST_GATE_KEY: False,
    "Main World Features": DEFAULT_MAIN_WORLD_FEATURES,
    "Main World Threshold": 0.70,
    "UI Timeout": UI_TIMEOUT,
    "Boost With Coffee": True,
    "Boost With Green Item": True,
    "Roam Activity Region": "%.4f,%.4f,%.4f,%.4f" % boost_rules.ROAM_ACTIVITY_REGION,
    "Roam Rows Region": "%.4f,%.4f,%.4f,%.4f" % boost_rules.ROAM_ROWS_REGION,
    "Roam Buttons Region": "%.4f,%.4f,%.4f,%.4f" % boost_rules.ROAM_BUTTONS_REGION,
    "Roam Energy Task Title": ROAM_ENERGY_TITLE,
    "Roam Leisure Task Title": ROAM_LEISURE_TITLE,
    "Roam Item Task Title": ROAM_ITEM_TITLE,
    "Roam Button Text": ROAM_BUTTON_TEXT,
    "Roam Button Point Size": ROAM_BUTTON_POINT_SIZE,
    "Bag Marker Text": BAG_MARKER_TEXT,
    "Bag Use Text": BAG_USE_TEXT,
    "Bag Category Text": BAG_CATEGORY_TEXT,
    "Bag Confirm Text": BAG_CONFIRM_TEXT,
    "Bag Cancel Text": BAG_CANCEL_TEXT,
    "Bag Back Text": BAG_BACK_TEXT,
    "Bag Back Point": BAG_BACK_POINT,
    "Bag Back Point Size": BAG_BACK_POINT_SIZE,
    "Bag Slot Click Width": BAG_SLOT_CLICK_WIDTH,
    "Bag Slot Click Height": BAG_SLOT_CLICK_HEIGHT,
    "Bag Detail Title Region": "%.4f,%.4f,%.4f,%.4f" % boost_rules.BAG_DETAIL_TITLE_REGION,
    "Bag Detail Amount Region": "%.4f,%.4f,%.4f,%.4f" % boost_rules.BAG_DETAIL_AMOUNT_REGION,
    "Bag Green Hsv Low": BAG_GREEN_HSV_LOW,
    "Bag Green Hsv High": BAG_GREEN_HSV_HIGH,
    "Bag Green Min Pixels": BAG_GREEN_MIN_PIXELS,
    "Bag Green Strip Max Median": BAG_GREEN_STRIP_MAX_MEDIAN,
    "Bag Select Settle Seconds": BAG_SELECT_SETTLE_SEC,
    "Bag Use Receipt Timeout": BAG_USE_RECEIPT_TIMEOUT,
    "Bag Page Timeout": BAG_PAGE_TIMEOUT,
    "Bag Poll Seconds": BAG_POLL_SEC,
}

ACTIVE_BOOST_CONFIG_DESCRIPTION = {
    ACTIVE_BOOST_GATE_KEY: (
        "是否执行补活跃（默认 False；页面/背包/回调均未实机验证 offline/planned，"
        "先核对配置并单独手跑验证后再开启）"),
    "Boost With Coffee": "是否允许峰值咖啡补充（仅活跃<100、精力消耗<150、空闲行程未满 10 且已注入回调时）",
    "Boost With Green Item": "是否允许使用 1 个绿色品质消耗品补充（仅消耗品任务进度 0/1 时）",
    "Roam Activity Region": "城中漫游活跃分读数区域比例 x1,y1,x2,y2（参考 (204,511)-(307,572)@1280x720）",
    "Roam Rows Region": "城中漫游任务/进度读数区域比例 x1,y1,x2,y2（参考 (350,191)-(628,577)@1280x720）",
    "Roam Buttons Region": "城中漫游按钮读数区域比例 x1,y1,x2,y2（参考 (964,193)-(1090,577)@1280x720）",
    "Roam Energy Task Title": "精力消耗任务标题文案（默认「累计消耗150点精力」）",
    "Roam Leisure Task Title": "空闲行程任务标题文案（默认「累计消耗10点空闲行程」）",
    "Roam Item Task Title": "消耗品任务标题文案（默认「使用任意1个消耗品」）",
    "Roam Button Text": "任务行前往按钮文案（默认「前往」）",
    "Roam Button Point Size": "点击「前往」比例点时的方框边长占屏宽比例（默认 0.035）",
    "Bag Marker Text": "背包页标记文案（默认「消耗品」）",
    "Bag Use Text": "背包页使用按钮文案（默认「使用」）",
    "Bag Category Text": "物品详情分类文案（默认「消耗品」）",
    "Bag Confirm Text": "使用弹窗确认按钮文案（默认「确认」，最多只确认一次）",
    "Bag Cancel Text": "使用弹窗取消按钮文案（默认「取消」）",
    "Bag Back Text": "背包返回按钮 OCR 文案（默认空：改用 Bag Back Point 比例点）",
    "Bag Back Point": "背包返回按钮比例点 x,y（参考 (1182,41)@1280x720）",
    "Bag Back Point Size": "点击返回比例点的方框边长占屏宽比例（默认 0.03）",
    "Bag Slot Click Width": "点击绿色消耗品格位时方框宽度占屏宽比例（默认 0.04）",
    "Bag Slot Click Height": "点击绿色消耗品格位时方框高度占屏高比例（默认 0.05）",
    "Bag Detail Title Region": "右侧物品详情标题/分类区域比例 x1,y1,x2,y2（参考 (929,91)-(1145,151)@1280x720）",
    "Bag Detail Amount Region": "右侧物品详情数量区域比例 x1,y1,x2,y2（参考 (929,180)-(1026,226)@1280x720）",
    "Bag Green Hsv Low": "绿色品质底色 HSV 下限 H,S,V（OpenCV H 0..179，默认 57,55,46）",
    "Bag Green Hsv High": "绿色品质底色 HSV 上限（默认 86,180,172）",
    "Bag Green Min Pixels": "色带命中绿色像素数下限（默认 285，按帧面积缩放）",
    "Bag Green Strip Max Median": "库存暗条 V 通道中位数上限（默认 76，用于排除空位/背景）",
    "Bag Select Settle Seconds": "选中物品/点击后等待秒数（默认 0.5）",
    "Bag Use Receipt Timeout": "等待使用弹窗/库存减少回执的超时秒数（默认 8）",
    "Bag Page Timeout": "点击「前往」后等待背包页出现的超时秒数（默认 15）",
    "Bag Poll Seconds": "轮询取帧间隔秒数（默认 0.5）",
}


class ActiveBoostFlowMixin(TodoDailyFlowMixin):
    """补活跃子流程：城中漫游读数 → 阈值判定 → 峰值咖啡回调/绿色消耗品 → 回主世界。

    继承 TodoDailyFlowMixin 复用 ESC→待办事项→城中漫游入口与返回主世界；宿主需提供
    GameTaskBase 公共工具与可注入的咖啡流程回调（`set_coffee_runner`）。未实机验证；
    默认关闭 `Run Active Boost`，关闭时不发任何输入。
    """

    evidence = EvidenceLevel.PLANNED
    coffee_runner = None

    # ---------------- 配置读取 ----------------

    def _boost_text(self, key, default):
        value = str(self.config.get(key) or "").strip()
        return value or default

    def _boost_float(self, key, default):
        value = self.config.get(key)
        if value is None or value == "":
            return float(default)
        try:
            return float(value)
        except (TypeError, ValueError):
            return float(default)

    def _boost_int(self, key, default):
        value = self.config.get(key)
        if value is None or value == "":
            return int(default)
        try:
            return int(value)
        except (TypeError, ValueError):
            return int(default)

    def _boost_bool(self, key, default):
        value = self.config.get(key)
        if value is None or value == "":
            return bool(default)
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ("1", "true", "yes", "on", "y", "是")

    @staticmethod
    def _parse_tuple(raw, default, length):
        if isinstance(raw, (list, tuple)) and len(raw) == length:
            parts = list(raw)
        else:
            parts = [part.strip() for part in re.split(r"[,，]", str(raw or ""))]
        if len(parts) != length:
            return tuple(default)
        try:
            return tuple(float(part) for part in parts)
        except (TypeError, ValueError):
            return tuple(default)

    def _boost_region(self, key, default):
        raw = self.config.get(key)
        if raw is None or raw == "":
            raw = default
        values = self._parse_tuple(raw, default, 4)
        if (values[2] <= values[0] or values[3] <= values[1]
                or min(values) < 0 or max(values) > 1):
            return tuple(float(value) for value in default)
        return values

    def _boost_int_tuple(self, key, default):
        raw = self.config.get(key)
        if raw is None or raw == "":
            raw = default
        values = self._parse_tuple(raw, default, len(default))
        return tuple(int(round(value)) for value in values)

    def _boost_point(self, key, default):
        raw = self.config.get(key)
        if raw is None or raw == "":
            raw = default
        default_values = default if isinstance(default, str) else (
            "%.4f,%.4f" % tuple(default))
        values = self._parse_tuple(raw, self._parse_tuple(default_values, (0.5, 0.5), 2), 2)
        if not (0.0 <= values[0] <= 1.0 and 0.0 <= values[1] <= 1.0):
            return tuple(float(value) for value in
                         self._parse_tuple(default_values, (0.5, 0.5), 2))
        return values

    # ---------------- 咖啡流程回调 ----------------

    def set_coffee_runner(self, runner):
        """注入峰值咖啡流程回调 callable(task, plan) -> result；传 None 恢复缺省跳过。"""

        if runner is not None and not callable(runner):
            raise TypeError("峰值咖啡流程回调必须是可调用对象或 None")
        self.coffee_runner = runner

    def _active_coffee_runner(self):
        runner = getattr(self, "coffee_runner", None)
        return runner if callable(runner) else None

    # ---------------- 取帧 / OCR ----------------

    def _active_frame(self):
        try:
            return self.frame
        except AttributeError:
            return None

    def _active_ocr_items(self, frame=None):
        frame = self._active_frame() if frame is None else frame
        if frame is None or getattr(frame, "ndim", 0) < 3:
            return []
        return list(self.ocr(frame=frame, log=False) or [])

    def _ocr_crop_texts(self, part, zoom=2.0):
        if part is None or getattr(part, "size", 0) <= 0:
            return []
        if zoom and float(zoom) != 1.0:
            part = cv2.resize(part, None, fx=float(zoom), fy=float(zoom),
                              interpolation=cv2.INTER_CUBIC)
        boxes = self.ocr(frame=part, log=False) or []
        return [str(getattr(box, "name", box)) for box in boxes]

    def _ocr_region_texts(self, region, zoom=2.0):
        frame = self._active_frame()
        if frame is None or getattr(frame, "ndim", 0) < 3:
            return []
        height, width = frame.shape[:2]
        x1, y1, x2, y2 = region
        left = max(0, int(round(x1 * width)))
        right = min(width, int(round(x2 * width)))
        top = max(0, int(round(y1 * height)))
        bottom = min(height, int(round(y2 * height)))
        if right <= left or bottom <= top:
            return []
        return self._ocr_crop_texts(frame[top:bottom, left:right], zoom=zoom)

    @staticmethod
    def _active_item_text(item):
        raw = getattr(item, "name", None)
        if raw is None:
            raw = getattr(item, "text", "")
        return boost_rules.normalize_ocr(raw)

    # ---------------- 城中漫游读数 ----------------

    def _open_roam_page(self):
        self._open_todo_page()
        self._select_city_tab()

    def _roam_targets(self):
        return boost_rules.default_roam_targets(
            energy_title=self._boost_text("Roam Energy Task Title", ROAM_ENERGY_TITLE),
            leisure_title=self._boost_text("Roam Leisure Task Title", ROAM_LEISURE_TITLE),
            item_title=self._boost_text("Roam Item Task Title", ROAM_ITEM_TITLE),
        )

    def _read_roam_view(self):
        self._foreground_frame()
        frame = self._active_frame()
        if frame is None or getattr(frame, "ndim", 0) < 3:
            return None
        items = self._active_ocr_items(frame)
        height, width = frame.shape[:2]
        view = boost_rules.parse_roam_view(
            items, width, height,
            activity_region=self._boost_region(
                "Roam Activity Region", boost_rules.ROAM_ACTIVITY_REGION),
            rows_region=self._boost_region("Roam Rows Region", boost_rules.ROAM_ROWS_REGION),
            buttons_region=self._boost_region(
                "Roam Buttons Region", boost_rules.ROAM_BUTTONS_REGION),
            targets=self._roam_targets(),
            button_text=self._boost_text("Roam Button Text", ROAM_BUTTON_TEXT),
        )
        if view.valid:
            self.log_info(
                "补活跃：城中漫游读数 活跃=%s 精力=%s 空闲=%s 消耗品=%s 前往=%s" % (
                    view.activity, view.energy, view.leisure, view.item, view.item_go))
        return view

    # ---------------- 峰值咖啡 ----------------

    def _run_peak_coffee(self, plan, runner=None):
        runner = runner if runner is not None else self._active_coffee_runner()
        if not callable(runner):
            self.log_info("补活跃：未注入峰值咖啡流程回调，跳过（缺省跳过）")
            return "未注入回调，跳过"
        self.log_info(
            "补活跃：调用峰值咖啡流程回调（mode=%s rounds=%s portions=%s 空闲行程=%s 点）"
            % (plan.get("mode"), plan.get("rounds"), plan.get("portions"),
               plan.get("leisure_points")))
        try:
            result = runner(self, dict(plan))
        except TaskDisabledException:
            raise
        except Exception as exc:
            self._fail_with_evidence(
                "补活跃：峰值咖啡流程回调异常（%s: %s），未继续后续消耗"
                % (type(exc).__name__, exc),
                "active_boost_coffee_failed")
        self.log_info("补活跃：峰值咖啡流程回调返回：%s" % (result,))
        return result if result else "回调已执行"

    # ---------------- 公开入口 ----------------

    def _run_active_boost(self):
        """执行一次补活跃；`Run Active Boost` 关闭时不发任何输入。"""

        if not self._cfg_bool(ACTIVE_BOOST_GATE_KEY, False):
            self.log_info(
                "%s=False：跳过补活跃（未实机验证 offline/planned，默认关闭）"
                % ACTIVE_BOOST_GATE_KEY)
            return "未启用"
        self._assert_claim_journal_clear()
        self._open_roam_page()
        view = self._read_roam_view()
        if view is None or not view.valid:
            self.log_info("补活跃：城中漫游读数不完整，跳过（不发消耗输入）")
            self._return_to_main_world()
            return "读数未知，跳过"
        allow_coffee = self._boost_bool("Boost With Coffee", True)
        allow_item = self._boost_bool("Boost With Green Item", True)
        actions = boost_rules.plan_boost(
            view.activity, view.energy, view.leisure, view.item,
            allow_coffee=allow_coffee, allow_item=allow_item)
        if not actions:
            self.log_info(
                "补活跃：不满足阈值或无需补充（活跃=%s 精力=%s 空闲=%s 消耗品=%s）"
                % (view.activity, view.energy, view.leisure, view.item))
            self._return_to_main_world()
            return "无需补充"
        outcomes = []
        on_roam = True
        if "coffee" in actions:
            plan = boost_rules.coffee_plan(view.activity, view.energy, view.leisure)
            runner = self._active_coffee_runner()
            if plan is None or runner is None:
                self.log_info("补活跃：未注入峰值咖啡流程回调，跳过峰值咖啡（缺省跳过）")
                outcomes.append("峰值咖啡：未注入回调，跳过")
            else:
                self._return_to_main_world()
                on_roam = False
                outcomes.append("峰值咖啡：%s" % self._run_peak_coffee(plan, runner))
                if "item" in actions:
                    self._open_roam_page()
                    on_roam = True
        if "item" in actions:
            if on_roam:
                view = self._read_roam_view()
            if view is None or not view.valid:
                outcomes.append("绿色消耗品：读数不完整，跳过")
            elif not boost_rules.item_needed(view.activity, view.energy, view.item):
                outcomes.append("绿色消耗品：最新读数已无需补充，跳过")
            elif view.item_go is None:
                outcomes.append("绿色消耗品：未识别到「前往」按钮，跳过")
            else:
                outcomes.append("绿色消耗品：%s" % self._use_green_item(view.item_go))
        self._return_to_main_world()
        summary = "；".join(outcomes) if outcomes else "已跳过"
        self.log_info("补活跃完成：%s" % summary)
        return summary

    # ---------------- 背包：前往 / 绿色消耗品 ----------------

    def _click_roam_point(self, point, name):
        self._ensure_foreground()
        size = max(0.01, self._boost_float("Roam Button Point Size", ROAM_BUTTON_POINT_SIZE))
        box = self.box_of_screen(point[0] - size / 2, point[1] - size / 2,
                                 width=size, height=size, name=name)
        self.click(box, after_sleep=ESC_SETTLE_SEC)
        return box

    def _use_green_item(self, go_point):
        self._ensure_foreground()
        self.log_info(
            "补活跃：点城中漫游「%s」去背包使用绿色消耗品"
            % self._boost_text("Roam Button Text", ROAM_BUTTON_TEXT))
        self._click_roam_point(go_point, "bag_item_go")
        if not self._wait_bag_page():
            self._fail_with_evidence(
                "补活跃：点击「前往」后未进入消耗品背包页（未识别到「%s」「%s」）" % (
                    self._boost_text("Bag Marker Text", BAG_MARKER_TEXT),
                    self._boost_text("Bag Use Text", BAG_USE_TEXT)),
                "active_boost_bag_page_failed")
        return self._use_green_item_in_bag()

    def _is_bag_page(self, items):
        texts = [self._active_item_text(item) for item in items or ()]
        marker = boost_rules.normalize_ocr(self._boost_text("Bag Marker Text", BAG_MARKER_TEXT))
        use_text = boost_rules.normalize_ocr(self._boost_text("Bag Use Text", BAG_USE_TEXT))
        has_marker = any(marker and marker in text for text in texts)
        has_use = any(use_text and use_text == text for text in texts)
        return bool(has_marker and has_use)

    def _wait_bag_page(self, timeout=None):
        timeout = self._boost_float("Bag Page Timeout", BAG_PAGE_TIMEOUT) \
            if timeout is None else timeout
        poll = max(0.0, self._boost_float("Bag Poll Seconds", BAG_POLL_SEC))
        deadline = time.time() + timeout
        while True:
            self._foreground_frame()
            frame = self._active_frame()
            if frame is not None and self._is_bag_page(self._active_ocr_items(frame)):
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(poll)

    def _find_bag_use_button(self, items):
        use_text = boost_rules.normalize_ocr(self._boost_text("Bag Use Text", BAG_USE_TEXT))
        matches = [item for item in items or ()
                   if use_text and self._active_item_text(item) == use_text]
        if not matches:
            return None
        return max(matches, key=lambda item: float(getattr(item, "y", 0.0)))

    def _bag_slot_box(self, chosen):
        frame = self._active_frame()
        if frame is not None and getattr(frame, "ndim", 0) >= 2:
            height, width = frame.shape[:2]
        else:
            height, width = 1080, 1920
        box_w = max(4.0, self._boost_float("Bag Slot Click Width", BAG_SLOT_CLICK_WIDTH) * width)
        box_h = max(4.0, self._boost_float("Bag Slot Click Height", BAG_SLOT_CLICK_HEIGHT) * height)
        return Box(float(chosen.x) - box_w / 2.0, float(chosen.y) - box_h / 2.0,
                   box_w, box_h, 1.0, "bag_green_item")

    def _read_bag_stack_count(self, x, y, frame):
        if frame is None or getattr(frame, "ndim", 0) < 3:
            return None
        height, width = frame.shape[:2]
        sx, sy = width / 1280.0, height / 720.0
        base_x, base_y = x / sx, y / sy
        left = max(0, int(round((base_x - 33.0) * sx)))
        right = min(width, int(round((base_x + 33.0) * sx)))
        top = max(0, int(round((base_y + 35.0) * sy)))
        bottom = min(height, int(round((base_y + 52.0) * sy)))
        if right <= left or bottom <= top:
            return None
        return boost_rules.parse_stack_count(
            self._ocr_crop_texts(frame[top:bottom, left:right], zoom=3.0))

    def _read_bag_green_items(self, frame):
        hsv_low = self._boost_int_tuple("Bag Green Hsv Low", boost_rules.GREEN_HSV_LOW)
        hsv_high = self._boost_int_tuple("Bag Green Hsv High", boost_rules.GREEN_HSV_HIGH)
        slots = boost_rules.green_slots(
            frame, hsv_low=hsv_low, hsv_high=hsv_high,
            min_pixels=self._boost_int("Bag Green Min Pixels", BAG_GREEN_MIN_PIXELS),
            strip_max_median=self._boost_float(
                "Bag Green Strip Max Median", BAG_GREEN_STRIP_MAX_MEDIAN),
        )
        return [boost_rules.GreenItem(x=x, y=y, count=self._read_bag_stack_count(x, y, frame))
                for x, y in slots]

    def _read_bag_item_detail(self):
        title_region = self._boost_region(
            "Bag Detail Title Region", boost_rules.BAG_DETAIL_TITLE_REGION)
        amount_region = self._boost_region(
            "Bag Detail Amount Region", boost_rules.BAG_DETAIL_AMOUNT_REGION)
        return (self._ocr_region_texts(title_region, zoom=2.0),
                self._ocr_region_texts(amount_region, zoom=2.0))

    def _read_bag_dialog(self, items):
        cancel = boost_rules.normalize_ocr(
            self._boost_text("Bag Cancel Text", BAG_CANCEL_TEXT))
        confirm = boost_rules.normalize_ocr(
            self._boost_text("Bag Confirm Text", BAG_CONFIRM_TEXT))
        wanted = {cancel, confirm} - {""}
        buttons = [item for item in items or () if self._active_item_text(item) in wanted]
        if not buttons:
            return None
        button_ids = {id(item) for item in buttons}
        effect_texts = [self._active_item_text(item) for item in items or ()
                        if id(item) not in button_ids]
        return boost_rules.dialog_confirm_points(
            buttons, effect_texts=effect_texts,
            cancel_text=cancel, confirm_text=confirm)

    def _wait_bag_use_result(self, chosen, before_items):
        timeout = self._boost_float("Bag Use Receipt Timeout", BAG_USE_RECEIPT_TIMEOUT)
        poll = max(0.0, self._boost_float("Bag Poll Seconds", BAG_POLL_SEC))
        settle = max(0.0, self._boost_float("Bag Select Settle Seconds", BAG_SELECT_SETTLE_SEC))
        deadline = time.time() + timeout
        confirmed_once = False
        while True:
            self._foreground_frame()
            frame = self._active_frame()
            if frame is not None:
                items = self._active_ocr_items(frame)
                dialog = self._read_bag_dialog(items)
                if dialog is not None:
                    cancel_box, confirm_box = dialog
                    self._ensure_foreground()
                    if not confirmed_once:
                        self.log_info(
                            "补活跃：使用弹窗无风险文案，沿用当前选择点一次「%s」"
                            % self._boost_text("Bag Confirm Text", BAG_CONFIRM_TEXT))
                        self.click(confirm_box, after_sleep=settle)
                        confirmed_once = True
                    else:
                        self.log_info(
                            "补活跃：确认后弹窗仍在，点「%s」取消，不重复确认"
                            % self._boost_text("Bag Cancel Text", BAG_CANCEL_TEXT))
                        self.click(cancel_box, after_sleep=settle)
                        return None
                else:
                    after_items = self._read_bag_green_items(frame)
                    if boost_rules.verified_after_use(before_items, after_items, chosen):
                        return "used"
            if time.time() >= deadline:
                return None
            self._safe_sleep(poll)

    def _use_green_item_in_bag(self):
        frame = self._active_frame()
        if frame is None:
            self._fail_with_evidence(
                "补活跃：背包页未取到有效画面，未使用消耗品", "active_boost_bag_frame_missing")
        items = self._active_ocr_items(frame)
        if not self._is_bag_page(items):
            self._fail_with_evidence(
                "补活跃：未确认在消耗品背包页（需识别到「%s」「%s」）" % (
                    self._boost_text("Bag Marker Text", BAG_MARKER_TEXT),
                    self._boost_text("Bag Use Text", BAG_USE_TEXT)),
                "active_boost_bag_page_failed")
        before_items = self._read_bag_green_items(frame)
        if not before_items:
            self.log_info("补活跃：背包当前可见格位未筛到绿色品质消耗品，跳过（不发输入）")
            self._leave_bag_to_main_world()
            return "未发现绿色消耗品，跳过"
        chosen = boost_rules.choose_green_item(before_items)
        if chosen is None:
            self.log_info("补活跃：绿色消耗品库存数量无法核对（可能为最大库存），跳过（不发输入）")
            self._leave_bag_to_main_world()
            return "库存无法核对，跳过"
        self.log_info(
            "补活跃：选中库存最多的绿色消耗品格位 (%d,%d)，库存 %d"
            % (chosen.x, chosen.y, chosen.count))
        self._ensure_foreground()
        self.click(self._bag_slot_box(chosen),
                   after_sleep=self._boost_float("Bag Select Settle Seconds",
                                                 BAG_SELECT_SETTLE_SEC))
        self._foreground_frame()
        title_texts, amount_texts = self._read_bag_item_detail()
        category = self._boost_text("Bag Category Text", BAG_CATEGORY_TEXT)
        if not boost_rules.item_detail_valid(title_texts, amount_texts, chosen.count,
                                             category_text=category):
            self._fail_with_evidence(
                "补活跃：未确认右侧为「%s」分类且数量 x%d（title=%s amount=%s），未使用" % (
                    category, chosen.count, "/".join(title_texts),
                    "/".join(amount_texts)),
                "active_boost_item_detail_invalid")
        frame = self._active_frame()
        items = self._active_ocr_items(frame) if frame is not None else []
        use_box = self._find_bag_use_button(items)
        if use_box is None:
            self._fail_with_evidence(
                "补活跃：背包页未识别到「%s」按钮，未使用"
                % self._boost_text("Bag Use Text", BAG_USE_TEXT),
                "active_boost_use_button_missing")
        self._ensure_foreground()
        self._assert_claim_journal_clear()
        token = self._begin_claim(
            module_id="active_boost",
            action_id="use_green_item",
            expected_page=category,
            target_key="%s@%d,%d" % (
                self._boost_text("Bag Use Text", BAG_USE_TEXT), round(chosen.x),
                round(chosen.y)),
            expected_effect="使用 1 个绿色品质消耗品后库存数量减少 1（或格位消失）",
        )
        self.log_info("补活跃：点击「%s」使用 1 个绿色消耗品（库存 %d）: %s"
                      % (self._boost_text("Bag Use Text", BAG_USE_TEXT), chosen.count, use_box))
        try:
            self.click(use_box,
                       after_sleep=self._boost_float("Bag Select Settle Seconds",
                                                     BAG_SELECT_SETTLE_SEC))
        except Exception:
            self._mark_claim_uncertain(token, "点击「使用」过程中抛出异常，结果未知")
            raise
        result = self._wait_bag_use_result(chosen, before_items)
        if result != "used":
            self._mark_claim_uncertain(
                token, "点击「使用」后未核对到绿色消耗品库存减少 1（弹窗取消/风险文案/超时）")
            self._fail_with_evidence(
                "补活跃：点击「使用」后未核对到库存减少 1（绿色消耗品 %d → %d），不重复确认"
                % (chosen.count, max(0, int(chosen.count) - 1)),
                "active_boost_item_use_unverified")
        self._confirm_claim(token, "使用 1 个绿色消耗品后库存核对减少 1（或格位消失）")
        self._leave_bag_to_main_world()
        self.log_info("补活跃：已使用 1 个绿色消耗品并核对库存")
        return "已使用 1 个并核对库存"

    def _leave_bag_to_main_world(self):
        self._ensure_foreground()
        back_text = self._boost_text("Bag Back Text", BAG_BACK_TEXT) \
            if str(self.config.get("Bag Back Text") or "").strip() else ""
        clicked = False
        if back_text:
            boxes = self._find_boxes_containing(back_text)
            if boxes:
                self.click(boxes[0], after_sleep=ESC_SETTLE_SEC)
                clicked = True
        if not clicked:
            point = self._boost_point("Bag Back Point", BAG_BACK_POINT)
            size = max(0.01, self._boost_float("Bag Back Point Size", BAG_BACK_POINT_SIZE))
            box = self.box_of_screen(point[0] - size / 2, point[1] - size / 2,
                                     width=size, height=size, name="bag_back")
            self.click(box, after_sleep=ESC_SETTLE_SEC)
        self._return_to_main_world()


class ActiveBoostDailyTask(ActiveBoostFlowMixin, GameTaskBase):
    """补活跃独立调试壳（任务页隐藏；默认关闭 Run Active Boost；offline/planned）。"""

    evidence = EvidenceLevel.PLANNED

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="补活跃",
            description="峰值咖啡/绿色消耗品补活跃",
            icon="pulse",
            group="日常",
        )
        self.default_config.update(ACTIVE_BOOST_DEFAULT_CONFIG)
        self.config_description.update(ACTIVE_BOOST_CONFIG_DESCRIPTION)
        self.visible = False

    def run(self):
        if not is_admin():
            raise TaskDisabledException(
                "白银之城的游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        if not self._cfg_bool(ACTIVE_BOOST_GATE_KEY, False):
            self.log_info(
                "%s=False：跳过补活跃（未实机验证 offline/planned，默认关闭）"
                % ACTIVE_BOOST_GATE_KEY)
            return
        self._assert_claim_journal_clear()
        self._attach_game()
        self._ensure_main_world("补活跃", "active_boost_not_main_world")
        result = self._run_active_boost()
        self.log_info("补活跃完成：%s" % result)
