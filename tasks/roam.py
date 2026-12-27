"""漫游足迹礼盒（20/40/60/80/100 五档）自动领取：主世界 → 城中漫游页 → 最高亮档礼盒 → 回主世界。

与 TodoDailyTask（tasks/daily.py「城中漫游任务领取」）的区分：
- TodoDailyTask 处理的是待办事项 → 城中漫游页面右侧任务卡片的「领取」按钮（登录/精力等任务）；
- 本模块只处理同一页面左侧的足迹总积分与 20/40/60/80/100 五档礼盒，只点当前最高亮档，
  不点任何任务卡片的「领取/前往/进行中」，不滚动任务列表、不切页签；
- 两者共用「ESC → 待办事项 → 城中漫游页签」的实机取证路径（tasks/daily.py 2026-12-17 截图），
  但判定/回执完全独立（tasks/sign_rules.py 的 roam_decision / roam_verified）。

证据与安全口径（如实标注）：
- 2026-12-24 已提权实机取证（夹具 ok_templates/roam_locked/ready/checked.png，已导出模板
  roam_gift_ready / roam_gift_checked）；**2026-12-27 提权实机验收**（evidence=LIVE_VERIFIED）：
  一条龙内进页 → 档位格/积分区放大 OCR 补读 → 点 20 档礼盒 →「已获得」浮层点掉 →
  连续两帧 points=20 / ready=∅ / checked={20}；复跑走「无可领 skip」并 ESC 回主世界。
  校准常量已并入 ROAM_EXTRA_DEFAULTS（单一真相仍是 ROAM_CALIBRATED_DEFAULTS）；
- 未配置状态文案/模板时仍返回 NOT_IMPLEMENTED，不猜坐标；默认关闭（启用漫游足迹=False），
  40–100 跨档与更高积分读数待实机复核；
- 只领取最高亮档：roam_decision 取 max(ready_gifts)，点击点取该档命中框中心（模板/OCR 命中）
  或配置 Roam Gift Point 覆盖；领取后要求连续两帧满足 roam_verified：该档 ready→checked、
  其余档不变、积分不变，才 confirm ActionJournal；失败 mark_uncertain 并保留 pending；
- 页面/入口/回主世界失败走 _fail_with_evidence（截图 + 全量 OCR）。

流程（导航取自 2026-12-17 实机取证 tasks/daily.py；20 档礼盒领取已于 2026-12-24/27 实机验证，
40–100 跨档待复核）：
  主世界 → ESC → ESC 菜单「待办事项」→ 待办事项页（「待办事项」+「城中漫游」）→
  点位置靠下的「城中漫游」页签 → 确认页签与五档编号 → OCR 读积分 + 标记/模板读五档状态 →
  roam_decision → 恰好最高亮档可点才点（ActionJournal begin）→ 连续两帧 roam_verified 回执
  → confirm → ESC 逐级退回并确认主世界。
"""

import math
import re
import time

import cv2

from ok import TaskDisabledException
from ok.util.process import is_admin

from tasks import sign_rules
from tasks.flow_base import POINT_BOX_SIZE
from tasks.flow_modules import RoamFootprintTask
from tasks.framework.evidence import EvidenceLevel, ModuleResult, ModuleStatus
from tasks.framework.frame_gate import FrameGate, StaleFrameError
from tasks.framework.journal import PendingOperationError
from tasks.reward_pages import REWARD_PAGE_EXTRA_SEC, RewardPageMixin
from tasks.task_ui import apply_task_ui

ROAM_MODULE_ID = "roam"
ROAM_CONFIG_KEY = "启用漫游足迹"
ROAM_PAGE_NAME = "城中漫游"
ROAM_TASK_LABEL = "漫游足迹礼盒"
ROAM_VERIFY_FRAMES = 2
# 导航文案与 tasks/daily.py 的实机取证一致（2026-12-17 ESC 菜单/待办事项页截图）
ROAM_PAGE_TITLE_TEXT = "城中漫游"
ROAM_ESC_MENU_MARKERS = ("城中大事", "待办事项")
ROAM_TODO_ENTRY_TEXT = "待办事项"
ROAM_TODO_PAGE_TEXTS = ("待办事项", "城中漫游")
ROAM_CITY_TAB_TEXT = "城中漫游"
ROAM_POINTS_LABEL = "足迹"
ROAM_DEFAULT_POINTS_PATTERN = r"([0-9]{1,3})(?:[/／][0-9]{1,3})?"
DEFAULT_ROAM_MARKER_MAX_DISTANCE = 0.12
DEFAULT_ROAM_FEATURE_THRESHOLD = 0.80
DEFAULT_ROAM_VERIFY_TIMEOUT = 8.0
DEFAULT_ROAM_VERIFY_POLL_SECONDS = 0.6
DEFAULT_ROAM_ESC_SETTLE_SECONDS = 1.2
DEFAULT_ROAM_MAX_EXIT_ESCAPES = 4
DEFAULT_ROAM_CLAIM_SETTLE_SECONDS = 0.8

# 2026-12-24 实机 1920x1080 WGC 校准常量（夹具 ok_templates/roam_locked.png / roam_ready.png / roam_checked.png）：
# - 礼盒亮起（白亮圆环+红点）与已领取（深蓝圆+白勾）无 OCR 文案，必须用模板 roam_gift_ready / roam_gift_checked；
# - 底部总积分衬线数字（0 在全帧 OCR 中易漏检，灰度 2x 放大区域 OCR 识别 0=0.985 / 20=1.000）。
ROAM_CALIBRATED_DEFAULTS = {
    "Roam Ready Feature": "roam_gift_ready",
    "Roam Checked Feature": "roam_gift_checked",
    "Roam Feature Threshold": 0.80,
    "Roam Points Region": "0.1563,0.6944,0.2318,0.8009",
    "Roam Tier Cells": (
        "0.1500,0.5972,0.2350,0.6759;"
        "0.1500,0.5185,0.2350,0.5972;"
        "0.1500,0.4398,0.2350,0.5185;"
        "0.1500,0.3611,0.2350,0.4398;"
        "0.1500,0.2824,0.2350,0.3611"
    ),
}

ROAM_EXTRA_DEFAULTS = {
    "Roam Page Title Texts": ROAM_PAGE_TITLE_TEXT,
    "Roam Esc Menu Texts": ",".join(ROAM_ESC_MENU_MARKERS),
    "Roam Todo Entry Text": ROAM_TODO_ENTRY_TEXT,
    "Roam Todo Page Texts": ",".join(ROAM_TODO_PAGE_TEXTS),
    "Roam City Tab Text": ROAM_CITY_TAB_TEXT,
    "Roam Tier Cells": "",
    "Roam Points Region": "",
    "Roam Points Pattern": ROAM_DEFAULT_POINTS_PATTERN,
    "Roam Points Label": ROAM_POINTS_LABEL,
    "Roam Ready Marker Texts": "",
    "Roam Checked Marker Texts": "",
    "Roam Ready Feature": "",
    "Roam Checked Feature": "",
    "Roam Marker Max Distance": DEFAULT_ROAM_MARKER_MAX_DISTANCE,
    "Roam Feature Threshold": DEFAULT_ROAM_FEATURE_THRESHOLD,
    "Roam Verify Timeout": DEFAULT_ROAM_VERIFY_TIMEOUT,
    "Roam Verify Poll Seconds": DEFAULT_ROAM_VERIFY_POLL_SECONDS,
    "Roam Esc Settle Seconds": DEFAULT_ROAM_ESC_SETTLE_SECONDS,
    "Roam Max Exit Escapes": DEFAULT_ROAM_MAX_EXIT_ESCAPES,
}
# 2026-12-27：校准常量并入默认配置（单一真相仍是上面的 ROAM_CALIBRATED_DEFAULTS）。
# 与签到同一个坑：一条龙里子任务本地 json 的旧默认值（空串）会盖住校准常量。并入后新装机默认
# 即可用；本机旧 json 里仍等于旧默认值的键由 tasks/ui_config.py 的 _CALIBRATION_RESETS 删键重置。
ROAM_EXTRA_DEFAULTS.update(ROAM_CALIBRATED_DEFAULTS)

ROAM_EXTRA_DESCRIPTIONS = {
    "Roam Page Title Texts": "城中漫游页标题 OCR 文案（逗号分隔，默认 城中漫游）",
    "Roam Esc Menu Texts": "ESC 菜单需同时命中的 OCR 文案（逗号分隔，默认复用 daily.py 实机取证的 城中大事/待办事项）",
    "Roam Todo Entry Text": "ESC 菜单进入待办事项的入口 OCR 文案（默认 待办事项）",
    "Roam Todo Page Texts": "待办事项页需同时命中的 OCR 文案（逗号分隔，默认 待办事项/城中漫游）",
    "Roam City Tab Text": "待办事项页「城中漫游」页签 OCR 文案（出现两次时取位置靠下的，默认 城中漫游）",
    "Roam Tier Cells": "五档礼盒编号区域（屏幕比例 x1,y1,x2,y2，按 20/40/60/80/100 顺序用 ; 分隔；默认 2026-12-24 实机校准值）：配置后档位数字只在自己的格子里认（积分「20」不会干扰 20 档），整窗 OCR 漏读的档位（实机「100」）改用该格放大 OCR 补读，模板/标记命中也按所在格子归属；留空则按整窗唯一数字 + 距离归属",
    "Roam Points Region": "读取当前足迹总积分的屏幕比例区域 x1,y1,x2,y2（默认 2026-12-24 实机校准值，只框住底部总数读数）；整窗 OCR 读不到时对该区做放大 OCR（实机衬线大数字「0」整窗必漏）；空则只认同一 OCR 框内的「足迹+数字」",
    "Roam Points Pattern": "配置 Roam Points Region 时解析积分文本的正则（取第一捕获组；默认取首个数字/当前值，需保证区域内唯一）",
    "Roam Points Label": "未配置 Roam Points Region 时，同一 OCR 框内的积分标签文案（默认 足迹）",
    "Roam Ready Marker Texts": "亮起（可领取）礼盒的 OCR 状态文案（逗号分隔；与 Roam Ready Feature 至少配一个，默认空）",
    "Roam Checked Marker Texts": "已领取礼盒的 OCR 状态文案（逗号分隔；与 Roam Checked Feature 至少配一个，默认空）",
    "Roam Ready Feature": "亮起礼盒的模板特征名（GameTaskBase.find_feature，原始匹配、不走稳健兜底；默认 roam_gift_ready，2026-12-24 实机导出）",
    "Roam Checked Feature": "已领取礼盒的模板特征名（默认 roam_gift_checked，2026-12-24 实机导出）",
    "Roam Marker Max Distance": "未配置 Roam Tier Cells 时，标记/模板命中框到档位编号框的最大距离（帧高比例，默认 0.12）",
    "Roam Feature Threshold": "模板特征匹配阈值（默认 0.80）",
    "Roam Gift Point": "可选：礼盒点击坐标覆盖（屏幕比例 x,y）；空则使用最高亮档命中框中心",
    "Roam Verify Timeout": "点击后等待连续两帧回执的超时秒数（默认 8.0；点掉「已获得」浮层等中间页时自动顺延）",
    "Roam Verify Poll Seconds": "点击后回执轮询间隔秒数（默认 0.6）",
    "Roam Esc Settle Seconds": "按 ESC / 点击页签后的等待秒数（默认 1.2）",
    "Roam Max Exit Escapes": "领取结束后最多按 ESC 退回主世界的次数（默认 4）",
    "Claim Settle Seconds": "点击礼盒/中间页提示后等待画面回执的秒数（默认 0.8）",
}


class RoamGiftFlowMixin(RewardPageMixin):
    """漫游足迹礼盒流程混入：只依赖 GameTaskBase 的取帧/OCR/click/输入守卫/账本/失败取证。"""

    module_id = ROAM_MODULE_ID
    title = ROAM_TASK_LABEL
    config_key = ROAM_CONFIG_KEY
    order = 30
    # 2026-12-27 提权实机验收：进页 / 读积分与五档 / 20 档礼盒领取回执 / 中间页 / 回主世界通过
    evidence = EvidenceLevel.LIVE_VERIFIED
    reward_page_label = ROAM_TASK_LABEL
    page_name = ROAM_PAGE_NAME
    page_unavailable_reason = ""  # 2026-12-27 实机验收通过，入口/积分/五档读数/回执已取证

    # ---------------- 配置读取 / 解析 ----------------

    @staticmethod
    def _roam_norm(text):
        return "".join(str(text or "").split())

    def _roam_cfg_text(self, key, default):
        raw = self.config.get(key)
        if raw is None or str(raw).strip() == "":
            return self._roam_norm(default)
        return self._roam_norm(raw)

    def _roam_cfg_texts(self, key, default=()):
        raw = self.config.get(key)
        if raw is None or str(raw).strip() == "":
            values = list(default or ())
        else:
            values = str(raw).replace("，", ",").split(",")
        texts = []
        for value in values:
            text = self._roam_norm(value)
            if text and text not in texts:
                texts.append(text)
        return tuple(texts)

    @staticmethod
    def _roam_parse_point(raw):
        if raw is None:
            return None
        text = str(raw).strip().replace("，", ",")
        if not text:
            return None
        parts = [part.strip() for part in text.split(",")]
        if len(parts) != 2:
            return None
        try:
            x = float(parts[0])
            y = float(parts[1])
        except ValueError:
            return None
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            return None
        return x, y

    @staticmethod
    def _roam_validate_point(value):
        if not isinstance(value, (tuple, list)) or len(value) != 2:
            return None
        try:
            x, y = float(value[0]), float(value[1])
        except (TypeError, ValueError):
            return None
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            return None
        return x, y

    @staticmethod
    def _roam_parse_rects(raw, expected_count):
        text = str(raw or "").strip().replace("；", ";").replace("|", ";").replace("\n", ";")
        if not text:
            return None
        parts = [part.strip() for part in text.split(";") if part.strip()]
        if len(parts) != expected_count:
            return None
        rects = []
        for part in parts:
            fields = [field.strip() for field in part.replace("，", ",").split(",")]
            if len(fields) != 4:
                return None
            try:
                x1, y1, x2, y2 = (float(field) for field in fields)
            except ValueError:
                return None
            if not (0.0 <= x1 < x2 <= 1.0 and 0.0 <= y1 < y2 <= 1.0):
                return None
            rects.append((x1, y1, x2, y2))
        return tuple(rects)

    def _roam_parse_region(self, raw):
        rects = self._roam_parse_rects(raw, 1)
        return rects[0] if rects else None

    def _roam_state_reader_problem(self):
        ready_texts = self._roam_cfg_texts("Roam Ready Marker Texts")
        checked_texts = self._roam_cfg_texts("Roam Checked Marker Texts")
        ready_feature = str(self.config.get("Roam Ready Feature") or "").strip()
        checked_feature = str(self.config.get("Roam Checked Feature") or "").strip()
        if not ready_texts and not ready_feature:
            return "未配置亮档识别（Roam Ready Marker Texts / Roam Ready Feature）"
        if not checked_texts and not checked_feature:
            return "未配置已领取识别（Roam Checked Marker Texts / Roam Checked Feature）"
        return ""

    def _roam_config_problem(self):
        problem = self._roam_state_reader_problem()
        if problem:
            return problem
        cells_raw = str(self.config.get("Roam Tier Cells") or "").strip()
        if cells_raw and self._roam_parse_rects(cells_raw, len(sign_rules.TIERS)) is None:
            return "Roam Tier Cells 格式非法（需 5 个 x1,y1,x2,y2 矩形，按 20/40/60/80/100 顺序，以 ; 分隔）"
        region_raw = str(self.config.get("Roam Points Region") or "").strip()
        if region_raw and self._roam_parse_region(region_raw) is None:
            return "Roam Points Region 格式非法（需 1 个 x1,y1,x2,y2 矩形）"
        pattern_raw = str(self.config.get("Roam Points Pattern") or ROAM_DEFAULT_POINTS_PATTERN)
        try:
            re.compile(pattern_raw)
        except re.error as exc:
            return "Roam Points Pattern 正则无法编译（%s）" % exc
        if not region_raw and not self._roam_cfg_text("Roam Points Label", ROAM_POINTS_LABEL):
            return "未配置 Roam Points Region 且 Roam Points Label 为空，无法读取积分"
        point_raw = str(self.config.get("Roam Gift Point") or "").strip()
        if point_raw and self._roam_parse_point(point_raw) is None:
            return "Roam Gift Point 格式非法（需屏幕比例 x,y）"
        if not self._roam_cfg_texts("Roam Page Title Texts", (ROAM_PAGE_TITLE_TEXT,)):
            return "Roam Page Title Texts 为空"
        if not self._roam_cfg_texts("Roam Esc Menu Texts", ROAM_ESC_MENU_MARKERS):
            return "Roam Esc Menu Texts 为空"
        if not self._roam_cfg_text("Roam Todo Entry Text", ROAM_TODO_ENTRY_TEXT):
            return "Roam Todo Entry Text 为空"
        if not self._roam_cfg_texts("Roam Todo Page Texts", ROAM_TODO_PAGE_TEXTS):
            return "Roam Todo Page Texts 为空"
        if not self._roam_cfg_text("Roam City Tab Text", ROAM_CITY_TAB_TEXT):
            return "Roam City Tab Text 为空"
        return ""

    # ---------------- OCR / 坐标工具 ----------------

    def _roam_ocr_boxes(self):
        try:
            boxes = self.ocr(log=False)
        except TaskDisabledException:
            raise
        except Exception as exc:
            self.log_info("[漫游足迹礼盒] OCR 失败: %s" % exc)
            return []
        return list(boxes or [])

    def _roam_frame_size(self):
        executor = getattr(self, "executor", None)
        frame = getattr(executor, "frame", None)
        shape = getattr(frame, "shape", None)
        if shape is not None and len(shape) >= 2:
            try:
                width, height = int(shape[1]), int(shape[0])
            except (TypeError, ValueError):
                width, height = 0, 0
            if width > 0 and height > 0:
                return width, height
        method = getattr(executor, "method", None)
        try:
            width = int(getattr(method, "width", 0) or 0)
            height = int(getattr(method, "height", 0) or 0)
            if width <= 0 or height <= 0:
                width = int(getattr(self, "width", 0) or 0)
                height = int(getattr(self, "height", 0) or 0)
        except Exception:
            return None
        if width > 0 and height > 0:
            return width, height
        return None

    @staticmethod
    def _roam_box_center(box):
        return float(box.x) + float(box.width) / 2.0, float(box.y) + float(box.height) / 2.0

    def _roam_frame_stamp(self):
        executor = getattr(self, "executor", None)
        stamp = getattr(executor, "_last_frame_time", None)
        if isinstance(stamp, (int, float)) and stamp > 0:
            return float(stamp)
        return time.monotonic()

    def _roam_ratio_box(self, point, name):
        size = POINT_BOX_SIZE
        return self.box_of_screen(
            point[0] - size / 2.0, point[1] - size / 2.0,
            width=size, height=size, name=name)

    def _roam_claim_settle(self):
        return max(0.0, self._cfg_float("Claim Settle Seconds", DEFAULT_ROAM_CLAIM_SETTLE_SECONDS))

    def _roam_esc_settle(self):
        return max(0.0, self._cfg_float("Roam Esc Settle Seconds", DEFAULT_ROAM_ESC_SETTLE_SECONDS))

    def _roam_exact_boxes(self, text, boxes=None):
        target = self._roam_norm(text)
        if not target:
            return []
        if boxes is None:
            boxes = self._roam_ocr_boxes()
        return [box for box in boxes if self._roam_norm(getattr(box, "name", "")) == target]

    def _roam_wait_markers(self, texts, timeout):
        deadline = time.time() + max(0.0, float(timeout))
        while True:
            self._foreground_frame()
            boxes = self._roam_ocr_boxes()
            if all(self._roam_exact_boxes(text, boxes) for text in texts):
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    def _roam_wait_exact(self, text, timeout):
        deadline = time.time() + max(0.0, float(timeout))
        while True:
            self._foreground_frame()
            boxes = self._roam_ocr_boxes()
            hits = self._roam_exact_boxes(text, boxes)
            if hits:
                return hits
            if time.time() >= deadline:
                return []
            self._safe_sleep(1)

    # ---------------- 页面识别 / 读数 ----------------

    @staticmethod
    def _roam_rows(boxes):
        """整窗 OCR 框 → [(去空白文案, box, cx, cy)]。"""
        rows = []
        for box in boxes:
            text = RoamGiftFlowMixin._roam_norm(getattr(box, "name", ""))
            if not text:
                continue
            try:
                cx, cy = RoamGiftFlowMixin._roam_box_center(box)
            except (AttributeError, TypeError, ValueError):
                continue
            rows.append((text, box, cx, cy))
        return rows

    def _roam_tier_cells(self):
        raw = str(self.config.get("Roam Tier Cells") or "").strip()
        return self._roam_parse_rects(raw, len(sign_rules.TIERS)) if raw else None

    def _roam_scan_region(self, region, zoom=3.0, grayscale=True, pad=6):
        """OCR 一块放大后的区域，返回 [(去空白文案, 整帧 cx, 整帧 cy)]；读不到返回 []。

        2026-12-27 提权实机：整窗 OCR 漏掉最上方偏暗的档位数字「100」和底部衬线大数字积分「0」，
        而页面判定要求五档齐全 → 对档位格 / 积分区单独做灰度 3x 放大 OCR 才稳定（12-24 校准
        时也是用放大区域 OCR 读出 0=0.985 / 20=1.000）。region 是屏幕比例 x1,y1,x2,y2。
        """
        size = self._roam_frame_size()
        frame = getattr(getattr(self, "executor", None), "frame", None)
        if size is None or getattr(frame, "ndim", 0) < 2 or getattr(frame, "shape", None) is None:
            return []
        x1, y1, x2, y2 = region
        height, width = frame.shape[:2]
        left = max(0, int(round(x1 * width)) - pad)
        top = max(0, int(round(y1 * height)) - pad)
        right = min(width, int(round(x2 * width)) + pad)
        bottom = min(height, int(round(y2 * height)) + pad)
        if right <= left or bottom <= top:
            return []
        part = frame[top:bottom, left:right]
        if grayscale:
            part = cv2.cvtColor(cv2.cvtColor(part, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
        part = cv2.resize(part, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_CUBIC)
        out = []
        for box in self.ocr(frame=part, log=False) or []:
            name = self._roam_norm(getattr(box, "name", ""))
            if name:
                out.append((name,
                            left + (float(box.x) + float(box.width) / 2.0) / zoom,
                            top + (float(box.y) + float(box.height) / 2.0) / zoom))
        return out

    def _roam_tier_centers(self, rows):
        """五档数字的整帧中心 {tier: (box 或 None, cx, cy)}；不全返回 None。

        先用整窗 OCR 的精确数字；缺档且配置了 Roam Tier Cells 时，对该档位格做放大 OCR 补读
        （实机「100」整窗必漏）。配置了档位格时只认落在该格内的数字：2026-12-27 实机积分涨到
        20 后，底部积分「20」和 20 档数字在整窗 OCR 里同名，不按格子限定就会判成命中两个。
        """
        cells = self._roam_tier_cells()
        tiers = {}
        for index, tier in enumerate(sign_rules.TIERS):
            matches = [(box, cx, cy) for text, box, cx, cy in rows if text == str(tier)]
            if cells is not None:
                x1, y1, x2, y2 = cells[index]
                size = self._roam_frame_size()
                if size is None:
                    return None
                fw, fh = size
                matches = [(box, cx, cy) for box, cx, cy in matches
                           if x1 <= cx / float(fw) <= x2 and y1 <= cy / float(fh) <= y2]
            if len(matches) > 1:
                return None
            if matches:
                tiers[tier] = matches[0]
        if len(tiers) < len(sign_rules.TIERS):
            if cells is None:
                return None
            for tier, rect in zip(sign_rules.TIERS, cells):
                if tier in tiers:
                    continue
                hits = [(cx, cy) for text, cx, cy in self._roam_scan_region(rect) if text == str(tier)]
                if len(hits) != 1:
                    return None
                tiers[tier] = (None, hits[0][0], hits[0][1])
        return tiers

    def _roam_is_page_boxes(self, boxes):
        title_texts = set(self._roam_cfg_texts("Roam Page Title Texts", (ROAM_PAGE_TITLE_TEXT,)))
        if not title_texts:
            return False
        names = {self._roam_norm(getattr(box, "name", "")) for box in boxes}
        if not any(text in names for text in title_texts):
            return False
        return self._roam_tier_centers(self._roam_rows(boxes)) is not None

    @staticmethod
    def _roam_points_values(joined, pattern):
        values = set()
        for match in pattern.finditer(joined):
            raw_value = match.group(1) if pattern.groups >= 1 else match.group(0)
            try:
                values.add(int(raw_value))
            except (TypeError, ValueError):
                continue
        return values

    def _roam_read_points(self, rows, fw, fh):
        raw_region = str(self.config.get("Roam Points Region") or "").strip()
        if raw_region:
            region = self._roam_parse_region(raw_region)
            if region is None:
                return None
            x1, y1, x2, y2 = region
            texts = []
            for text, _box, cx, cy in rows:
                rx, ry = cx / float(fw), cy / float(fh)
                if x1 <= rx <= x2 and y1 <= ry <= y2:
                    texts.append(text)
            joined = " ".join(texts)
            pattern_raw = str(self.config.get("Roam Points Pattern") or ROAM_DEFAULT_POINTS_PATTERN)
            try:
                pattern = re.compile(pattern_raw)
            except re.error as exc:
                self.log_info("[漫游足迹礼盒] Roam Points Pattern 无法编译: %s" % exc)
                return None
            values = self._roam_points_values(joined, pattern)
            if len(values) == 1:
                return values.pop()
            # 整窗 OCR 漏读积分（2026-12-27 实机：衬线大数字「0」整窗读不出）→ 放大 OCR 积分区再读
            zoomed = " ".join(text for text, _cx, _cy in self._roam_scan_region(region))
            values = self._roam_points_values(zoomed, pattern)
            return values.pop() if len(values) == 1 else None
        label = self._roam_cfg_text("Roam Points Label", ROAM_POINTS_LABEL)
        if not label:
            return None
        escaped = re.escape(label)
        pattern = re.compile(
            r"^(?:" + escaped + r"[:：]?([0-9]{1,3})(?:[/／][0-9]{1,3})?|"
            r"([0-9]{1,3})(?:[/／][0-9]{1,3})?" + escaped + r")$")
        values = set()
        for text, _box, _cx, _cy in rows:
            match = pattern.fullmatch(text)
            if not match:
                continue
            value = match.group(1) or match.group(2)
            values.add(int(value))
        return values.pop() if len(values) == 1 else None

    def _roam_find_feature(self, name, threshold):
        try:
            boxes = self.find_feature(name, threshold=threshold, robust_fallback=False)
        except Exception as exc:
            self.log_info("[漫游足迹礼盒] 模板「%s」识别失败: %s" % (name, exc))
            return None
        return list(boxes or [])

    def _roam_assign_hits(self, hits, target_map, tier_boxes, cells, fw, fh, max_distance):
        max_distance_px = max_distance * fh
        for cx, cy in hits:
            tier = None
            if cells is not None:
                rx, ry = cx / float(fw), cy / float(fh)
                owners = [candidate for candidate, (x1, y1, x2, y2)
                          in zip(sign_rules.TIERS, cells) if x1 <= rx <= x2 and y1 <= ry <= y2]
                if len(owners) > 1:
                    return False
                if len(owners) == 1:
                    tier = owners[0]
            else:
                distances = []
                for candidate in sign_rules.TIERS:
                    _box, tx, ty = tier_boxes[candidate]
                    distances.append((math.hypot(cx - tx, cy - ty), candidate))
                distances.sort(key=lambda item: item[0])
                if distances and distances[0][0] <= max_distance_px:
                    if len(distances) > 1 and abs(distances[1][0] - distances[0][0]) <= 1e-6:
                        return False
                    tier = distances[0][1]
            if tier is not None:
                target_map[tier].append((cx, cy))
        return True

    def _roam_read_view(self):
        """读取城中漫游页：标题 + 五个档位 + 积分 + 亮档/已领取状态；读数不全返回 None/unknown。"""

        boxes = self._roam_ocr_boxes()
        # 紧随其后（同帧）的中间页处理复用这批框，省掉一次整窗 OCR
        self._roam_last_ocr_boxes = list(boxes)
        if not boxes:
            return None
        size = self._roam_frame_size()
        if size is None:
            return None
        fw, fh = size
        title_texts = set(self._roam_cfg_texts("Roam Page Title Texts", (ROAM_PAGE_TITLE_TEXT,)))
        rows = self._roam_rows(boxes)
        title_ok = any(any(title in text for title in title_texts) for text, _, _, _ in rows)
        # 五档数字：整窗 OCR 优先，缺档用档位格放大 OCR 补读（2026-12-27 实机「100」整窗必漏）
        tier_boxes = self._roam_tier_centers(rows)
        if tier_boxes is None:
            return None
        points = self._roam_read_points(rows, fw, fh)
        cells = self._roam_tier_cells()
        if cells is not None:
            for tier, (x1, y1, x2, y2) in zip(sign_rules.TIERS, cells):
                _box, cx, cy = tier_boxes[tier]
                rx, ry = cx / float(fw), cy / float(fh)
                if not (x1 <= rx <= x2 and y1 <= ry <= y2):
                    return None
        ready_texts = set(self._roam_cfg_texts("Roam Ready Marker Texts"))
        checked_texts = set(self._roam_cfg_texts("Roam Checked Marker Texts"))
        ready_hits = []
        checked_hits = []
        for text, _box, cx, cy in rows:
            if text in ready_texts:
                ready_hits.append((cx, cy))
            if text in checked_texts:
                checked_hits.append((cx, cy))
        threshold = self._cfg_float("Roam Feature Threshold", DEFAULT_ROAM_FEATURE_THRESHOLD)
        for key, target_hits in (("Roam Ready Feature", ready_hits),
                                 ("Roam Checked Feature", checked_hits)):
            feature_name = str(self.config.get(key) or "").strip()
            if not feature_name:
                continue
            found = self._roam_find_feature(feature_name, threshold)
            if found is None:
                return None
            for feature_box in found:
                try:
                    cx, cy = self._roam_box_center(feature_box)
                except (AttributeError, TypeError, ValueError):
                    continue
                target_hits.append((cx, cy))
        ready_by_tier = {tier: [] for tier in sign_rules.TIERS}
        checked_by_tier = {tier: [] for tier in sign_rules.TIERS}
        max_distance = max(
            0.0, self._cfg_float("Roam Marker Max Distance", DEFAULT_ROAM_MARKER_MAX_DISTANCE))
        if not self._roam_assign_hits(
                ready_hits, ready_by_tier, tier_boxes, cells, fw, fh, max_distance):
            return None
        if not self._roam_assign_hits(
                checked_hits, checked_by_tier, tier_boxes, cells, fw, fh, max_distance):
            return None
        ready_gifts = set()
        checked_gifts = set()
        for tier in sign_rules.TIERS:
            if len(ready_by_tier[tier]) > 1 or len(checked_by_tier[tier]) > 1:
                return None
            if ready_by_tier[tier]:
                ready_gifts.add(tier)
            if checked_by_tier[tier]:
                checked_gifts.add(tier)
        gift_point = None
        if ready_gifts:
            top = max(ready_gifts)
            hit = ready_by_tier[top][0]
            gift_point = (hit[0] / float(fw), hit[1] / float(fh))
        return sign_rules.RoamView(
            page=ROAM_PAGE_NAME if title_ok else "",
            points=points,
            ready_gifts=frozenset(ready_gifts),
            checked_gifts=frozenset(checked_gifts),
            gift_point=gift_point)

    # ---------------- 规则映射（复用 sign_rules 纯函数） ----------------

    def _roam_decide(self, view):
        if view is None:
            return "unknown"
        return sign_rules.roam_decision(view)

    def _roam_verify(self, before, after, action):
        if before is None or after is None:
            return False
        return sign_rules.roam_verified(before, after, action)

    def _roam_point_key_for(self, action):
        return "Roam Gift Point" if str(action).startswith("gift:") else None

    def _roam_action_effect(self, action):
        tier = str(action).split(":", 1)[-1]
        return "该档礼盒（%s）从 ready 变 checked，积分与其他档不变" % tier

    def _roam_gift_point(self, view):
        static_point = self._roam_parse_point(self.config.get("Roam Gift Point"))
        if static_point is not None:
            return static_point
        return self._roam_validate_point(getattr(view, "gift_point", None))

    # ---------------- 导航 / 退回 ----------------

    def _roam_open_page(self):
        esc_settle = self._roam_esc_settle()
        marker_texts = self._roam_cfg_texts("Roam Esc Menu Texts", ROAM_ESC_MENU_MARKERS)
        entry_text = self._roam_cfg_text("Roam Todo Entry Text", ROAM_TODO_ENTRY_TEXT)
        todo_texts = self._roam_cfg_texts("Roam Todo Page Texts", ROAM_TODO_PAGE_TEXTS)
        tab_text = self._roam_cfg_text("Roam City Tab Text", ROAM_CITY_TAB_TEXT)
        self._ensure_foreground()
        self.log_info("[漫游足迹礼盒] 按 ESC 打开菜单")
        self.send_key("esc", after_sleep=esc_settle)
        if not self._roam_wait_markers(marker_texts, self._ui_timeout()):
            self._fail_with_evidence(
                "按 ESC 后未识别到 ESC 菜单（未同时命中「%s」）" % "」「".join(marker_texts),
                "roam_esc_menu_failed")
        entries = self._roam_wait_exact(entry_text, self._ui_timeout())
        if not entries:
            self._fail_with_evidence(
                "ESC 菜单未识别到「%s」入口" % entry_text, "roam_todo_entry_missing")
        entry_box = entries[0]
        self.log_info("[漫游足迹礼盒] 点击 ESC 菜单入口: %s" % getattr(entry_box, "name", entry_text))
        self._ensure_foreground()
        self.click(entry_box, after_sleep=esc_settle)
        if not self._roam_wait_markers(todo_texts, self._ui_timeout()):
            self._fail_with_evidence(
                "点击「%s」后未进入待办事项页（未同时识别到「%s」）" % (entry_text, "」「".join(todo_texts)),
                "roam_todo_page_failed")
        # 与 tasks/daily.py 一致：「城中漫游」在待办事项页出现两次，位置靠下的是页签
        tab_boxes = self._roam_exact_boxes(tab_text)
        if not tab_boxes:
            self._fail_with_evidence(
                "待办事项页未识别到页签「%s」" % tab_text, "roam_tab_missing")
        tab = max(tab_boxes, key=lambda box: box.y)
        self.log_info("[漫游足迹礼盒] 点击「%s」页签" % tab_text)
        self._ensure_foreground()
        self.click(tab, after_sleep=esc_settle)
        deadline = time.time() + max(0.0, float(self._ui_timeout()))
        while True:
            self._foreground_frame()
            boxes = self._roam_ocr_boxes()
            if self._roam_is_page_boxes(boxes):
                self.log_info("[漫游足迹礼盒] 已进入城中漫游页")
                return
            if time.time() >= deadline:
                self._fail_with_evidence(
                    "点击「%s」页签后未进入城中漫游页面（未识别到页签与 20/40/60/80/100 档位）" % tab_text,
                    "roam_page_failed")
            self._safe_sleep(1)

    def _roam_leave_to_main_world(self, screenshot_name="roam_return_main_world_failed"):
        if not self._main_world_features():
            self.log_info("[漫游足迹礼盒] 未配置 Main World Features，跳过返回主世界确认")
            return True
        if self._wait_main_world(1):
            self.log_info("[漫游足迹礼盒] 已确认在主世界")
            return True
        settle = self._roam_esc_settle()
        max_escapes = max(1, self._cfg_int("Roam Max Exit Escapes", DEFAULT_ROAM_MAX_EXIT_ESCAPES))
        for attempt in range(1, max_escapes + 1):
            self._ensure_foreground()
            self.log_info("[漫游足迹礼盒] 按 ESC 返回主世界（第 %d/%d 次）" % (attempt, max_escapes))
            self.send_key("esc", after_sleep=settle)
            # 第一下 ESC 常停在 ESC 菜单：菜单已开就立刻按下一下，不干等 UI Timeout（2026-12-27 实机）
            if self._wait_main_world(self._ui_timeout(), stop_on_esc_menu=True):
                self.log_info("[漫游足迹礼盒] 已确认回到主世界")
                return True
        self._fail_with_evidence(
            "漫游足迹礼盒结束后未能确认回到主世界（主世界 HUD 特征未全部命中）", screenshot_name)

    # ---------------- 结果 / 回执 / 主流程 ----------------

    def _roam_result(self, status, note, **fields):
        """构造 ModuleResult；不依赖宿主是否有 module_id/evidence 属性（便于混入一条龙）。"""

        return ModuleResult(
            module_id=ROAM_MODULE_ID,
            status=status,
            title=ROAM_TASK_LABEL,
            evidence=getattr(self, "evidence", EvidenceLevel.OFFLINE_VERIFIED),
            note=note,
            **fields)

    def _roam_note_result(self, status, note, **fields):
        self.log_info("[漫游足迹礼盒] %s" % note)
        return self._roam_result(status, note, **fields)

    def _roam_verify_two_frames(self, before, action, gate):
        """点击后轮询新帧：连续 ROAM_VERIFY_FRAMES 帧通过 roam_verified 才算回执。"""

        timeout = max(0.0, self._cfg_float("Roam Verify Timeout", DEFAULT_ROAM_VERIFY_TIMEOUT))
        poll = max(0.0, self._cfg_float("Roam Verify Poll Seconds", DEFAULT_ROAM_VERIFY_POLL_SECONDS))
        deadline = time.time() + timeout
        hits = 0
        fresh_seen = False
        saw_view = False
        dismissed = set()
        while True:
            self._foreground_frame()
            try:
                gate.accept(self._roam_frame_stamp())
                fresh_seen = True
            except StaleFrameError:
                view = None
            else:
                view = self._roam_read_view()
                if view is not None:
                    saw_view = True
                if view is not None and self._roam_verify(before, view, action):
                    hits += 1
                    if hits >= ROAM_VERIFY_FRAMES:
                        return view, ""
                else:
                    hits = 0
                    # 回执未通过：领取礼盒后先弹「已获得」奖励浮层（2026-12-27 实机），点掉再等；
                    # 同一次领取每种中间页只点一次，仍不出现合规回执就按超时如实失败
                    if self._roam_dismiss_post_claim_pages(dismissed):
                        deadline += REWARD_PAGE_EXTRA_SEC
            if time.time() >= deadline:
                if not fresh_seen:
                    return None, "stale_frame"
                if not saw_view:
                    return None, "after_view_missing"
                return None, "verify_failed"
            if poll > 0:
                self._safe_sleep(poll)

    def _roam_dismiss_post_claim_pages(self, dismissed):
        """点掉领取后的中间页（「已获得」浮层等，口径见 tasks/reward_pages.py）；返回是否点了。"""
        boxes = getattr(self, "_roam_last_ocr_boxes", None)
        if not boxes:
            return False
        return self._reward_dismiss_post_claim_pages(boxes, dismissed)

    def run_roam_flow(self, context=None, *, keep_menu=False, respect_enable_flag=True):
        """漫游足迹礼盒主流程：返回 ModuleResult；未启用/未配置不发送任何输入。"""

        del keep_menu
        if not is_admin():
            raise TaskDisabledException(
                "游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        if respect_enable_flag and not self._cfg_bool(ROAM_CONFIG_KEY, False):
            return self._roam_note_result(
                ModuleStatus.SKIPPED, "未启用（%s=False），跳过" % ROAM_CONFIG_KEY)
        journal = getattr(context, "journal", None)
        try:
            if journal is not None:
                journal.assert_clear()
            else:
                self._assert_claim_journal_clear()
        except PendingOperationError as exc:
            raise TaskDisabledException(
                "%s 请人工核对到账后清理待核验记录再运行。" % exc) from exc
        problem = self._roam_config_problem()
        if problem:
            return self._roam_note_result(
                ModuleStatus.NOT_IMPLEMENTED, "%s，未发送输入" % problem)

        self._attach_game()
        self._ensure_main_world(ROAM_TASK_LABEL, "roam_not_main_world")
        self._roam_open_page()
        gate = FrameGate()
        self._foreground_frame()
        try:
            gate.accept(self._roam_frame_stamp())
        except StaleFrameError:
            self._roam_leave_to_main_world()
            return self._roam_note_result(
                ModuleStatus.UNCONFIRMED, "取不到有效页面帧时间戳，未发送输入",
                returned_home=True)
        before = self._roam_read_view()
        if before is None:
            self._roam_leave_to_main_world()
            return self._roam_note_result(
                ModuleStatus.UNCONFIRMED, "城中漫游足迹读数缺失/不完整，未发送输入",
                returned_home=True)
        action = self._roam_decide(before)
        if action in (None, "", "skip"):
            self._roam_leave_to_main_world()
            return self._roam_note_result(
                ModuleStatus.SKIPPED, "没有可领取的最高亮档礼盒（skip），未发送输入",
                returned_home=True)
        if not str(action).startswith("gift:"):
            self._roam_leave_to_main_world()
            return self._roam_note_result(
                ModuleStatus.UNCONFIRMED, "足迹礼盒状态证据不足/冲突（unknown），未发送输入",
                returned_home=True)
        point = self._roam_gift_point(before)
        if point is None:
            self._roam_leave_to_main_world()
            return self._roam_note_result(
                ModuleStatus.NOT_IMPLEMENTED,
                "页面读数未给出最高亮档礼盒坐标且未配置 Roam Gift Point，拒绝点击",
                returned_home=True)

        target_key = "roam_gift_%s@%.4f,%.4f" % (str(action).split(":", 1)[-1], point[0], point[1])
        token = self._begin_claim(
            ROAM_MODULE_ID, action, ROAM_PAGE_NAME, target_key, self._roam_action_effect(action))
        settle = self._roam_claim_settle()
        try:
            self._ensure_foreground()
            box = self._roam_ratio_box(point, "roam_claim")
            self.log_info("[漫游足迹礼盒] 点击最高亮档 %s: %.4f,%.4f" % (action, point[0], point[1]))
            self.click(box, after_sleep=settle)
        except TaskDisabledException:
            self._mark_claim_uncertain(token, "点击最高亮档礼盒时任务停止或输入被拒绝")
            raise
        except Exception as exc:
            self._mark_claim_uncertain(token, "点击最高亮档礼盒过程中异常: %s" % exc)
            raise
        after, reason = self._roam_verify_two_frames(before, action, gate)
        if after is None:
            self._mark_claim_uncertain(
                token, "点击最高亮档礼盒后未取得连续两帧合规回执: %s" % reason)
            code = "roam_stale_frame" if reason == "stale_frame" else "roam_verify_failed"
            self._fail_with_evidence(
                "漫游足迹礼盒：点击 %s 后未能连续 %d 帧核对到该档变已领取、其余档与积分不变（%s）"
                % (action, ROAM_VERIFY_FRAMES, reason), code)
        self._confirm_claim(
            token,
            "点击 %s 后连续 %d 帧核对：该档 ready→checked、其余档与积分不变"
            % (action, ROAM_VERIFY_FRAMES))
        self.log_info(
            "[漫游足迹礼盒] %s 回执核验通过（连续 %d 帧），已清除待核验记录"
            % (action, ROAM_VERIFY_FRAMES))
        self._roam_leave_to_main_world()
        return self._roam_result(
            ModuleStatus.COMPLETED, "%s 已执行且连续两帧回执核验通过" % action,
            actions=1, verified_actions=1, returned_home=True)


class RoamGiftTask(RoamGiftFlowMixin, RoamFootprintTask):
    """漫游足迹礼盒任务（默认关闭、任务页隐藏、evidence=LIVE_VERIFIED）。

    继承 RoamFootprintTask 的骨架默认配置与规则映射接口；配置键「启用漫游足迹」与骨架共用，
    但类名不同（configs/RoamGiftTask.json 独立）；2026-12-27 已提权实机验收（见
    ROAM_CALIBRATED_DEFAULTS，校准常量已并入 ROAM_EXTRA_DEFAULTS），40–100 跨档待复核。

    骨架钩子（read_view/decide/verify/point_key_for/action_effect）与 run_module 只暴露在
    叶子类，不下沉到 RoamGiftFlowMixin，避免与 SignInFlowMixin 在一条龙 MRO 中同名遮蔽。
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="漫游足迹礼盒",
            description="足迹礼盒最高亮档领取",
            icon="gift",
            group="日常",
        )
        self.default_config.update(dict(ROAM_EXTRA_DEFAULTS))
        self.config_description.update(dict(ROAM_EXTRA_DESCRIPTIONS))
        self.visible = False

    def read_view(self):
        return self._roam_read_view()

    def decide(self, view):
        return self._roam_decide(view)

    def verify(self, before, after, action):
        return self._roam_verify(before, after, action)

    def point_key_for(self, action):
        return self._roam_point_key_for(action)

    def action_effect(self, action):
        return self._roam_action_effect(action)

    def run_module(self, context=None, *, keep_menu=False):
        return self.run_roam_flow(context=context, keep_menu=keep_menu)

    def run(self):
        result = self.run_module()
        self.log_info("[漫游足迹礼盒] 执行结果: %s %s" % (result.status.value, result.note))
        return result
