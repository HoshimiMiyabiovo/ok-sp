"""白银之城「城市地产派遣 / 一键派遣」流程（基于 2026-12-27 / 2027-01-01 实机 1920x1080 截图校准，实机闭环待跑）。

流程（夹具 `ok_templates/estate_assist_city.png` / `estate_assist_overview_running.png` /
`estate_assist_overview_idle.png` / `estate_assist_roster_empty.png` /
`estate_assist_roster_selected.png`；模板 `estate_assist_entry` 来自 `estate_ready.png`）：
1. ESC →「地产」进入城市地产页（复用 EstateFlowMixin 的入口与页面确认）；
2. （可选，默认独立壳开启、一条龙里由「城市地产收益」单独负责）左上「当前可领取/已达上限」领收益；
3. 点右上角圆形协助图标（模板 `estate_assist_entry`，缺失时放大 OCR 计数 `1/1` / `0/1` / `0/0` 兜底；
   若按钮旁提示「协助完成」，点前写 ActionJournal）；
4. 若弹出「协助报告」且有「一键协助」→ 写 ActionJournal 点击 → 核对回到「协助总览」运行态；
5. 进入「协助总览」页签「协助」：
   - 识别到「暂无地标建筑」→ 跳过；
   - 识别到「已达到协助上限」或无可点「协助」行按钮（仅「召回」+ 倒计时）→ 跳过（**永不点「召回」**）；
   - 存在费用/解锁等风险文案 → 失败取证不点击；
   - 识别到右侧行按钮「协助」（排除左上角同名「协助」页签）→ 点击进入「角色列表」；
6. 「角色列表 / 请选择参与角色」：
   - 确认「12小时（0分0秒）」与「开始协助」且无风险文案；
   - 在左侧 3×3 角色网格按上到下、左到右依次点击 2 名可用角色（选谁都行，没有额外加成；
     跳过忙碌文案卡与已选中卡；非空白帧实时核对右侧「协助小队」两个圆槽填满且
     「开始协助」按钮亮金可用后才继续，绝不点灰置按钮）；
   - 写 ActionJournal 后点「开始协助」→ 等回到「协助总览」核对倒计时 /「召回」/上限计数递增
     且该地标不再显示「协助」按钮 → 确认账本；有多处空闲地标时继续下一处；
7. ESC 逐级退回并确认回到主世界（Main World Features 全命中）。

边界：永不点「召回」、不点「流动沙龙」、不点「解锁/购买/加速」等风险按钮、不猜额外入口；
回执未确认 mark_uncertain + 截图/全量 OCR 失败，不重复点击。
"""

import re
import time

import cv2
from ok import Box, TaskDisabledException
from ok.util.process import is_admin

from tasks import dispatch_rules
from tasks.dispatch_rules import DispatchLabels
from tasks.estate import EstateFlowMixin
from tasks.framework.evidence import EvidenceLevel
from tasks.game_base import DEFAULT_MAIN_WORLD_FEATURES, GameTaskBase
from tasks.task_ui import apply_task_ui

DISPATCH_EVIDENCE = EvidenceLevel.OFFLINE_VERIFIED
DISPATCH_GATE_KEY = "Run Estate Dispatch"
DISPATCH_ASSIST_ENTRY_TEXT = "协助"
DISPATCH_ASSIST_ENTRY_FEATURE = "estate_assist_entry"
DISPATCH_ASSIST_ENTRY_PATTERN = r"^\d+\s*[/／]\s*\d+$"
DISPATCH_ASSIST_DONE_HINT = "协助完成"
DISPATCH_EMPTY_TEXTS = "暂无地标建筑"
# 右上角圆形协助入口与计数区域（排除右下角「购买率：90% 0/1」）
DISPATCH_ASSIST_ENTRY_REGION = "0.75,0.08,1.0,0.38"
DISPATCH_ASSIST_ZOOM_REGION = (0.88, 0.08, 1.0, 0.28)
DISPATCH_ASSIST_DONE_REGION = (0.65, 0.05, 1.0, 0.35)
DISPATCH_INCOME_TEXTS = "当前可领取,已达上限"
DISPATCH_INCOME_REGION = "0.05,0.03,0.5,0.25"
DISPATCH_REPORT_TEXT = "协助报告"
DISPATCH_TEAM_TEXT = "协助编队"
DISPATCH_OVERVIEW_TEXT = "协助总览"
DISPATCH_QUICK_TEXTS = ",".join(dispatch_rules.REPEAT_TEXTS)
DISPATCH_RECALL_TEXT = "召回"
DISPATCH_BUSY_TEXTS = "协助中,派遣中,协助进行中"
DISPATCH_AVAILABLE_TEXTS = "空闲"
DISPATCH_BEGIN_TEXTS = "开始协助,确认协助,开始派遣,确认"
DISPATCH_DURATION_TEXT = "12小时"
DISPATCH_REWARD_TEXT = "已获得"
DISPATCH_DISMISS_TEXT = "点击空白区域关闭"
DISPATCH_COST_KEYWORDS = ",".join(dispatch_rules.COST_KEYWORDS)
DISPATCH_CLOSE_BLANK_X = 0.50
DISPATCH_CLOSE_BLANK_Y = 0.78
DISPATCH_CLOSE_BLANK_SIZE = 0.04
DISPATCH_RECEIPT_TIMEOUT = 8.0
DISPATCH_PAGE_TIMEOUT = 10.0
DISPATCH_POLL_SEC = 0.5
DISPATCH_PICK_SETTLE_SEC = 0.35
DISPATCH_ROSTER_ROW_TOLERANCE = 40.0
DISPATCH_IDLE_CHARACTERS_NEEDED = 2
DISPATCH_MATCH_TOLERANCE = 24.0
DISPATCH_MAX_STEPS = 10
DISPATCH_OVERLAY_CLOSE_TIMEOUT = 5.0
DISPATCH_FEATURE_THRESHOLD = 0.80
DISPATCH_EXIT_HOLD_SEC = 0.07
DISPATCH_MAX_EXIT_ESCAPES = 5
UI_TIMEOUT = 15
ESC_SETTLE_SEC = 1.5

DISPATCH_DEFAULT_CONFIG = {
    DISPATCH_GATE_KEY: False,
    "Dispatch Claim Income": True,
    "Main World Features": DEFAULT_MAIN_WORLD_FEATURES,
    "Main World Threshold": 0.70,
    "UI Timeout": UI_TIMEOUT,
    "Dispatch Assist Entry Feature": DISPATCH_ASSIST_ENTRY_FEATURE,
    "Dispatch Assist Entry Text": DISPATCH_ASSIST_ENTRY_TEXT,
    "Dispatch Assist Entry Pattern": DISPATCH_ASSIST_ENTRY_PATTERN,
    "Dispatch Assist Entry Region": DISPATCH_ASSIST_ENTRY_REGION,
    "Dispatch Income Texts": DISPATCH_INCOME_TEXTS,
    "Dispatch Income Region": DISPATCH_INCOME_REGION,
    "Dispatch Empty Texts": DISPATCH_EMPTY_TEXTS,
    "Dispatch Report Text": DISPATCH_REPORT_TEXT,
    "Dispatch Team Text": DISPATCH_TEAM_TEXT,
    "Dispatch Overview Text": DISPATCH_OVERVIEW_TEXT,
    "Dispatch Quick Texts": DISPATCH_QUICK_TEXTS,
    "Dispatch Recall Text": DISPATCH_RECALL_TEXT,
    "Dispatch Busy Texts": DISPATCH_BUSY_TEXTS,
    "Dispatch Available Texts": DISPATCH_AVAILABLE_TEXTS,
    "Dispatch Begin Texts": DISPATCH_BEGIN_TEXTS,
    "Dispatch Duration Text": DISPATCH_DURATION_TEXT,
    "Dispatch Reward Text": DISPATCH_REWARD_TEXT,
    "Dispatch Dismiss Text": DISPATCH_DISMISS_TEXT,
    "Dispatch Cost Keywords": DISPATCH_COST_KEYWORDS,
    "Dispatch Close Blank X": DISPATCH_CLOSE_BLANK_X,
    "Dispatch Close Blank Y": DISPATCH_CLOSE_BLANK_Y,
    "Dispatch Close Blank Size": DISPATCH_CLOSE_BLANK_SIZE,
    "Dispatch Receipt Timeout": DISPATCH_RECEIPT_TIMEOUT,
    "Dispatch Page Timeout": DISPATCH_PAGE_TIMEOUT,
    "Dispatch Poll Seconds": DISPATCH_POLL_SEC,
    "Dispatch Pick Settle Seconds": DISPATCH_PICK_SETTLE_SEC,
    "Dispatch Roster Row Tolerance": DISPATCH_ROSTER_ROW_TOLERANCE,
    "Dispatch Idle Characters Needed": DISPATCH_IDLE_CHARACTERS_NEEDED,
    "Dispatch Match Tolerance": DISPATCH_MATCH_TOLERANCE,
    "Dispatch Max Steps": DISPATCH_MAX_STEPS,
}

DISPATCH_CONFIG_DESCRIPTION = {
    DISPATCH_GATE_KEY: (
        "是否执行城市地产派遣（独立壳默认 False，一条龙默认开启；已对照实机 1080p 截图校准）"),
    "Dispatch Claim Income": "进入城市地产后是否顺便点左上角普通收益（独立运行默认 True；一条龙已有独立开关则跳过）",
    "Dispatch Assist Entry Feature": "城市地产页右上角圆形协助按钮模板名（默认 estate_assist_entry）",
    "Dispatch Assist Entry Text": "城市地产页右侧协助入口文案（默认「协助」）",
    "Dispatch Assist Entry Pattern": "城市地产页右上角协助计数 OCR 正则（默认匹配「0/0」「0/1」「1/1」）",
    "Dispatch Assist Entry Region": "协助入口搜索区域比例 x1,y1,x2,y2（默认右上角 0.75,0.08,1.0,0.38）",
    "Dispatch Income Texts": "左上地产收益可领标签文案列表（逗号分隔，默认「当前可领取,已达上限」）",
    "Dispatch Income Region": "左上收益标签搜索区域比例 x1,y1,x2,y2",
    "Dispatch Empty Texts": "协助页明确无内容时的文案（默认「暂无地标建筑」，命中则跳过不点任何按钮）",
    "Dispatch Report Text": "协助报告页标题文案（默认「协助报告」）",
    "Dispatch Team Text": "协助编队页兼容标题文案（实机页面为「角色列表 + 请选择参与角色」）",
    "Dispatch Overview Text": "协助总览页标题文案（默认「协助总览」）",
    "Dispatch Quick Texts": "快捷协助/再次派遣按钮文案列表（逗号分隔）",
    "Dispatch Recall Text": "协助中/召回标记文案（默认「召回」，识别到即跳过不点击）",
    "Dispatch Busy Texts": "协助中状态文案列表（逗号分隔，用于核对开始/一键协助回执）",
    "Dispatch Available Texts": "旧版空闲角色文案兜底（实机角色列表无此字样，按 3×3 网格选人）",
    "Dispatch Begin Texts": "开始协助/确认按钮文案列表（逗号分隔，默认「开始协助,…」）",
    "Dispatch Duration Text": "确认协助时长的 OCR 文案（默认「12小时」，兼容「12小时0分0秒」）",
    "Dispatch Reward Text": "「已获得」奖励浮层文案（默认「已获得」）",
    "Dispatch Dismiss Text": "奖励浮层关闭提示文案（默认「点击空白区域关闭」）",
    "Dispatch Cost Keywords": "费用/解锁等风险文案列表（逗号分隔，命中则失败不点击）",
    "Dispatch Close Blank X": "没识别到关闭提示时点击的空白点 x 比例（默认 0.50）",
    "Dispatch Close Blank Y": "没识别到关闭提示时点击的空白点 y 比例（默认 0.78）",
    "Dispatch Close Blank Size": "空白点点击框边长占屏宽比例（默认 0.04）",
    "Dispatch Receipt Timeout": "点击后等待回执/协助中状态的超时秒数（默认 8）",
    "Dispatch Page Timeout": "点击协助入口后等待协助页面的超时秒数（默认 10）",
    "Dispatch Poll Seconds": "轮询取帧间隔秒数（默认 0.5）",
    "Dispatch Pick Settle Seconds": "点选角色后的等待秒数（默认 0.35）",
    "Dispatch Roster Row Tolerance": "角色列表分行容差像素（默认 40px）",
    "Dispatch Idle Characters Needed": "需选择的角色数（默认 2；不足则失败不确认）",
    "Dispatch Match Tolerance": "标签/按钮位置比对容差像素（默认 24px）",
    "Dispatch Max Steps": "协助页面状态机最多处理步数（默认 10，超过则失败取证）",
}


class DispatchFlowMixin(EstateFlowMixin):
    """城市地产派遣子流程：城市地产页 → 协助总览 → 角色列表选 2 人 → 核对协助中 → 回主世界。

    继承 EstateFlowMixin 复用 ESC→地产入口与页面确认/退回主世界；宿主需提供 GameTaskBase 公共工具。
    """

    evidence = DISPATCH_EVIDENCE

    # ---------------- 配置读取 ----------------

    def _dispatch_text(self, key, default):
        value = str(self.config.get(key) or "").strip()
        return value or default

    def _dispatch_list(self, key, default):
        raw = self.config.get(key)
        if raw is None:
            return list(default)
        if isinstance(raw, (list, tuple)):
            values = [str(item).strip() for item in raw]
        else:
            values = [part.strip() for part in re.split(r"[,，]", str(raw))]
        values = [value for value in values if value]
        return values or list(default)

    def _dispatch_float(self, key, default):
        value = self.config.get(key)
        if value is None or value == "":
            return float(default)
        try:
            return float(value)
        except (TypeError, ValueError):
            return float(default)

    def _dispatch_int(self, key, default):
        value = self.config.get(key)
        if value is None or value == "":
            return int(default)
        try:
            return int(value)
        except (TypeError, ValueError):
            return int(default)

    def _dispatch_region(self, key, default_text):
        raw = self.config.get(key)
        if raw is None or raw == "":
            raw = default_text
        if isinstance(raw, (list, tuple)) and len(raw) == 4:
            try:
                values = tuple(float(item) for item in raw)
            except (TypeError, ValueError):
                values = tuple(float(part) for part in default_text.split(","))
        else:
            parts = [part.strip() for part in re.split(r"[,，]", str(raw)) if part.strip()]
            try:
                values = (tuple(float(part) for part in parts) if len(parts) == 4
                          else tuple(float(part) for part in default_text.split(",")))
            except ValueError:
                values = tuple(float(part) for part in default_text.split(","))
        if (values[2] <= values[0] or values[3] <= values[1]
                or min(values) < 0 or max(values) > 1):
            return tuple(float(part) for part in default_text.split(","))
        return values

    def _dispatch_labels(self):
        return DispatchLabels(
            assist_entry=self._dispatch_text("Dispatch Assist Entry Text",
                                             DISPATCH_ASSIST_ENTRY_TEXT),
            assist_report=self._dispatch_text("Dispatch Report Text", DISPATCH_REPORT_TEXT),
            assist_team=self._dispatch_text("Dispatch Team Text", DISPATCH_TEAM_TEXT),
            assist_overview=self._dispatch_text("Dispatch Overview Text",
                                                DISPATCH_OVERVIEW_TEXT),
            assist_done_hint=DISPATCH_ASSIST_DONE_HINT,
            quick_texts=tuple(self._dispatch_list("Dispatch Quick Texts",
                                                   dispatch_rules.REPEAT_TEXTS)),
            recall_text=self._dispatch_text("Dispatch Recall Text", DISPATCH_RECALL_TEXT),
            busy_texts=tuple(self._dispatch_list("Dispatch Busy Texts",
                                                  DISPATCH_BUSY_TEXTS.split(","))),
            available_texts=tuple(self._dispatch_list("Dispatch Available Texts",
                                                       DISPATCH_AVAILABLE_TEXTS.split(","))),
            begin_texts=tuple(self._dispatch_list("Dispatch Begin Texts",
                                                   DISPATCH_BEGIN_TEXTS.split(","))),
            duration_text=self._dispatch_text("Dispatch Duration Text", DISPATCH_DURATION_TEXT),
            reward_text=self._dispatch_text("Dispatch Reward Text", DISPATCH_REWARD_TEXT),
            dismiss_text=self._dispatch_text("Dispatch Dismiss Text", DISPATCH_DISMISS_TEXT),
            income_texts=tuple(self._dispatch_list("Dispatch Income Texts",
                                                    DISPATCH_INCOME_TEXTS.split(","))),
            cost_keywords=tuple(self._dispatch_list("Dispatch Cost Keywords",
                                                     dispatch_rules.COST_KEYWORDS)),
            empty_texts=tuple(self._dispatch_list("Dispatch Empty Texts",
                                                   DISPATCH_EMPTY_TEXTS.split(","))),
        )

    # ---------------- 取帧 ----------------

    def _dispatch_frame(self):
        try:
            return self.frame
        except AttributeError:
            return None

    def _dispatch_snapshot(self, frame=None):
        frame = self._dispatch_frame() if frame is None else frame
        if frame is None or getattr(frame, "ndim", 0) < 3:
            return None, []
        return frame, list(self.ocr(frame=frame, log=False) or [])

    @staticmethod
    def _dispatch_center(box):
        return (float(box.x) + float(box.width) / 2.0,
                float(box.y) + float(box.height) / 2.0)

    def _dispatch_same_box(self, first, second, tolerance):
        try:
            x1, y1 = self._dispatch_center(first)
            x2, y2 = self._dispatch_center(second)
        except (AttributeError, TypeError, ValueError):
            return False
        return abs(x1 - x2) <= tolerance and abs(y1 - y2) <= tolerance

    def _dispatch_find_feature(self, name, frame):
        if not name or frame is None:
            return None
        try:
            return self.find_one(
                name,
                horizontal_variance=0.05,
                vertical_variance=0.05,
                threshold=DISPATCH_FEATURE_THRESHOLD,
                frame=frame,
            )
        except Exception:
            return None

    def _dispatch_zoom_ocr_region(self, frame, region, zoom=2.0, pad=0):
        """对右上角协助计数等小字区域做放大 OCR 并映射回整帧坐标。"""
        if frame is None or getattr(frame, "ndim", 0) < 3:
            return []
        height, width = frame.shape[:2]
        x1, y1, x2, y2 = region
        left = max(0, int(round(x1 * width)))
        top = max(0, int(round(y1 * height)))
        right = min(width, int(round(x2 * width)))
        bottom = min(height, int(round(y2 * height)))
        if right <= left or bottom <= top:
            return []
        part = frame[top:bottom, left:right]
        pad_x = pad_y = 0
        if pad > 0:
            pad_x = pad_y = int(pad)
            part = cv2.copyMakeBorder(
                part, pad_y, pad_y, pad_x, pad_x, cv2.BORDER_CONSTANT, value=(0, 0, 0))
        part = cv2.resize(part, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_CUBIC)
        boxes = self.ocr(frame=part, log=False) or []
        mapped = []
        for box in boxes:
            mapped.append(Box(
                left - pad_x / zoom + box.x / zoom,
                top - pad_y / zoom + box.y / zoom,
                max(1.0, box.width / zoom),
                max(1.0, box.height / zoom),
                box.confidence,
                box.name,
            ))
        return mapped

    # ---------------- 公开入口 ----------------

    def _claim_estate_dispatch(self):
        """执行一次城市地产派遣；`Run Estate Dispatch` 关闭时不发任何输入。"""

        if not self._cfg_bool(DISPATCH_GATE_KEY, False):
            self.log_info(
                "%s=False：跳过一键派遣（默认关闭，可在一条龙勾选「城市地产派遣」）" % DISPATCH_GATE_KEY)
            return "未启用"
        self._assert_claim_journal_clear()
        self._open_estate_page()
        self.log_info("已进入城市地产页，开始城市地产派遣流程")
        if self._cfg_bool("Dispatch Claim Income", True):
            self._dispatch_claim_estate_income()
        assist_claim_token = self._dispatch_click_assist_entry()
        outcome = self._dispatch_handle_assist_pages(assist_claim_token=assist_claim_token)
        self._leave_dispatch_to_main_world()
        return outcome

    # ---------------- 左上「当前可领取」 ----------------

    def _dispatch_claim_estate_income(self):
        labels = self._dispatch_labels()
        self._foreground_frame()
        frame, items = self._dispatch_snapshot()
        if frame is None:
            self._fail_with_evidence("一键派遣：进入城市地产页后未取到有效画面", "dispatch_frame_missing")
        page = dispatch_rules.classify_page(items, labels)
        if page != "estate_city":
            self._fail_with_evidence(
                "一键派遣：未确认在城市地产页（OCR 分类=%s）" % page, "dispatch_city_page_unconfirmed")
        region = self._dispatch_region("Dispatch Income Region", DISPATCH_INCOME_REGION)
        height, width = frame.shape[:2]
        in_region = dispatch_rules.items_in_region(items, region, width, height)
        target = dispatch_rules.find_matching_box(in_region, labels.income_texts, contains=True)
        if target is None:
            self.log_info(
                "一键派遣：左上未识别到「%s」，当前没有可领取地产收益，继续协助"
                % "/".join(labels.income_texts))
            return False
        self._ensure_foreground()
        self._assert_claim_journal_clear()
        cx, cy = self._dispatch_center(target)
        token = self._begin_claim(
            module_id="dispatch",
            action_id="claim_estate_income",
            expected_page=labels.estate_title,
            target_key="%s@%d,%d" % (getattr(target, "name", ""), round(cx), round(cy)),
            expected_effect=("点击左上「当前可领取」后出现「%s」浮层或领取标签连续两帧消失"
                             % labels.reward_text),
        )
        self.log_info("一键派遣：点击左上「%s」: %s" % (getattr(target, "name", ""), target))
        try:
            self.click(target, after_sleep=1.0)
        except Exception:
            self._mark_claim_uncertain(token, "点击城市地产「当前可领取」过程中抛出异常，结果未知")
            raise
        result = self._wait_dispatch_income_receipt(target, labels)
        if result is None:
            self._mark_claim_uncertain(token, "点击「当前可领取」后未确认浮层或标签消失")
            self._fail_with_evidence(
                "一键派遣：点击左上「当前可领取」后未识别到「%s」浮层或标签连续两帧消失；"
                "不重复点击" % labels.reward_text,
                "dispatch_income_unverified")
        if result == "reward":
            self._confirm_claim(token, "点击「当前可领取」后识别到「%s」浮层" % labels.reward_text)
            self._close_dispatch_reward_overlay(labels)
        else:
            self.log_info("一键派遣：点击「当前可领取」后领取标签连续两帧消失，确认已领取")
            self._confirm_claim(token, "点击「当前可领取」后领取标签连续两帧消失")
        return True

    def _wait_dispatch_income_receipt(self, before_box, labels):
        timeout = self._dispatch_float("Dispatch Receipt Timeout", DISPATCH_RECEIPT_TIMEOUT)
        poll = max(0.0, self._dispatch_float("Dispatch Poll Seconds", DISPATCH_POLL_SEC))
        tolerance = self._dispatch_float("Dispatch Match Tolerance", DISPATCH_MATCH_TOLERANCE)
        region = self._dispatch_region("Dispatch Income Region", DISPATCH_INCOME_REGION)
        deadline = time.time() + timeout
        gone_streak = 0
        while True:
            self._foreground_frame()
            frame, items = self._dispatch_snapshot()
            if frame is not None:
                if dispatch_rules.has_reward_overlay(items, labels):
                    return "reward"
                if dispatch_rules.classify_page(items, labels) == "estate_city":
                    height, width = frame.shape[:2]
                    in_region = dispatch_rules.items_in_region(items, region, width, height)
                    still = dispatch_rules.find_matching_box(
                        in_region, labels.income_texts, contains=True)
                    if still is not None and self._dispatch_same_box(still, before_box, tolerance):
                        gone_streak = 0
                    else:
                        gone_streak += 1
                        if gone_streak >= 2:
                            return "gone"
                else:
                    gone_streak = 0
            if time.time() >= deadline:
                return None
            self._safe_sleep(poll)

    # ---------------- 右侧「协助」入口 / 协助页面 ----------------

    def _dispatch_find_assist_entry_box(self, frame, items, labels):
        """定位右上角协助入口：模板 `estate_assist_entry` 优先，缺失时走 OCR 文字与放大计数兜底。"""
        feature_name = self._dispatch_text("Dispatch Assist Entry Feature",
                                           DISPATCH_ASSIST_ENTRY_FEATURE)
        entry = self._dispatch_find_feature(feature_name, frame)
        if entry is not None:
            return entry
        region = self._dispatch_region("Dispatch Assist Entry Region", DISPATCH_ASSIST_ENTRY_REGION)
        height, width = frame.shape[:2]
        in_region = dispatch_rules.items_in_region(items, region, width, height)
        entry = dispatch_rules.find_matching_box(in_region, (labels.assist_entry,), contains=False)
        if entry is not None:
            return entry
        entry = dispatch_rules.find_matching_box(items, (labels.assist_entry,), contains=False)
        if entry is not None:
            return entry
        pattern_text = self._dispatch_text("Dispatch Assist Entry Pattern",
                                           DISPATCH_ASSIST_ENTRY_PATTERN)
        try:
            pattern = re.compile(pattern_text)
        except re.error:
            pattern = re.compile(DISPATCH_ASSIST_ENTRY_PATTERN)
        entry = dispatch_rules.find_box_by_pattern(in_region, pattern)
        if entry is not None:
            return entry
        if not dispatch_rules.is_synthetic_blank_frame(frame):
            zoomed = self._dispatch_zoom_ocr_region(frame, DISPATCH_ASSIST_ZOOM_REGION)
            entry = dispatch_rules.find_box_by_pattern(zoomed, pattern)
            if entry is not None:
                return entry
        return None

    def _dispatch_click_assist_entry(self):
        labels = self._dispatch_labels()
        self._foreground_frame()
        frame, items = self._dispatch_snapshot()
        if frame is None:
            self._fail_with_evidence("一键派遣：取帧失败，无法定位「%s」入口" % labels.assist_entry,
                                    "dispatch_frame_missing")
        entry = self._dispatch_find_assist_entry_box(frame, items, labels)
        if entry is None:
            self._fail_with_evidence(
                "一键派遣：城市地产页未识别到右侧「%s」入口" % labels.assist_entry,
                "dispatch_assist_entry_missing")
        height, width = frame.shape[:2]
        done_area = dispatch_rules.items_in_region(items, DISPATCH_ASSIST_DONE_REGION, width, height)
        done_hint = dispatch_rules.find_matching_box(
            done_area, (labels.assist_done_hint,), contains=True)
        token = None
        if done_hint is not None:
            self._ensure_foreground()
            self._assert_claim_journal_clear()
            cx, cy = self._dispatch_center(entry)
            token = self._begin_claim(
                module_id="dispatch",
                action_id="claim_assist",
                expected_page=labels.estate_title,
                target_key="%s@%d,%d" % (getattr(entry, "name", "assist_entry"), round(cx), round(cy)),
                expected_effect="点击「协助完成」入口后领取协助奖励并弹出协助报告或协助总览",
            )
            self.log_info("一键派遣：识别到「%s」，点击协助入口领取并打开协助页面: %s"
                          % (getattr(done_hint, "name", labels.assist_done_hint), entry))
        else:
            self._ensure_foreground()
            self.log_info("一键派遣：点击右上协助入口: %s" % entry)
        try:
            self.click(entry, down_time=0.08, after_sleep=ESC_SETTLE_SEC)
        except Exception:
            if token is not None:
                self._mark_claim_uncertain(token, "点击「协助完成」入口过程中抛出异常，结果未知")
            raise
        return token

    def _dispatch_wait_assist_view(self, labels, timeout=None,
                                   wanted=("assist_report", "assist_list", "assist_team", "reward")):
        timeout = self._dispatch_float("Dispatch Page Timeout", DISPATCH_PAGE_TIMEOUT) \
            if timeout is None else timeout
        poll = max(0.0, self._dispatch_float("Dispatch Poll Seconds", DISPATCH_POLL_SEC))
        deadline = time.time() + timeout
        while True:
            self._foreground_frame()
            frame, items = self._dispatch_snapshot()
            if frame is not None:
                page = dispatch_rules.classify_page(items, labels)
                if page in wanted:
                    return page, frame, items
            if time.time() >= deadline:
                return None, None, []
            self._safe_sleep(poll)

    def _dispatch_handle_assist_pages(self, assist_claim_token=None):
        labels = self._dispatch_labels()
        page, frame, items = self._dispatch_wait_assist_view(labels)
        if page is None:
            if assist_claim_token is not None:
                self._mark_claim_uncertain(
                    assist_claim_token, "点击「协助完成」后未进入协助报告/协助总览页面")
            self._fail_with_evidence(
                "一键派遣：点击「%s」后未识别到协助报告/协助总览/角色列表页面"
                % labels.assist_entry,
                "dispatch_assist_page_unknown")
        if assist_claim_token is not None:
            self._confirm_claim(
                assist_claim_token, "点击「协助完成」入口后已进入页面 %s" % page)
            assist_claim_token = None

        max_steps = max(1, self._dispatch_int("Dispatch Max Steps", DISPATCH_MAX_STEPS))
        dispatched = 0
        for _ in range(max_steps):
            if page == "reward":
                self.log_info("一键派遣：识别到「%s」浮层，先关闭再继续" % labels.reward_text)
                self._close_dispatch_reward_overlay(labels)
                page, frame, items = self._dispatch_wait_assist_view(labels)
                if page is None:
                    self._fail_with_evidence("一键派遣：关闭奖励浮层后未回到协助页面",
                                            "dispatch_assist_page_unknown")
                continue

            if page == "assist_report":
                if dispatch_rules.has_risk_cost(items, labels):
                    self._fail_with_evidence(
                        "一键派遣：协助报告出现费用/解锁等风险文案，未点击",
                        "dispatch_risk_text")
                quick = dispatch_rules.find_button(items, labels.quick_texts)
                if quick is not None:
                    return self._dispatch_click_quick(labels, quick)
                if dispatch_rules.is_assisting(items, labels):
                    self.log_info(
                        "一键派遣：识别到「%s/协助中」，队伍正在协助，跳过（不点召回）"
                        % labels.recall_text)
                    return "协助中，跳过"
                self._fail_with_evidence(
                    "一键派遣：协助报告页未识别到快捷协助按钮或协助中状态",
                    "dispatch_assist_page_unknown")

            if page == "assist_list":
                height, width = frame.shape[:2]
                overview = dispatch_rules.parse_overview_state(
                    items, labels, width=width, height=height)
                if overview.risk:
                    self._fail_with_evidence(
                        "一键派遣：协助总览出现费用/解锁等风险文案，未点击",
                        "dispatch_risk_text")
                if overview.empty:
                    self.log_info(
                        "一键派遣：协助总览显示「%s」，当前没有可协助的地标建筑，跳过（不点任何按钮）"
                        % "/".join(labels.empty_texts))
                    return "暂无地标建筑，跳过"
                if overview.quick_box is not None:
                    return self._dispatch_click_quick(labels, overview.quick_box)

                limit_reached = bool(overview.limit and overview.limit[2])
                if limit_reached or (
                    not overview.assist_buttons
                    and (overview.recall_boxes or overview.timers
                         or dispatch_rules.is_assisting(items, labels))
                ):
                    if dispatched > 0:
                        return ("已开始 12 小时协助" if dispatched == 1
                                else "已开始 %d 处 12 小时协助" % dispatched)
                    self.log_info(
                        "一键派遣：识别到「%s/协助上限已满」，队伍正在协助，跳过（不点召回）"
                        % labels.recall_text)
                    return "协助中，跳过"

                if overview.assist_buttons:
                    assist_btn, landmark_name = overview.assist_buttons[0]
                    self._ensure_foreground()
                    self.log_info(
                        "一键派遣：协助总览选中「%s」点击「%s」进入角色列表: %s"
                        % (landmark_name or "地标", getattr(assist_btn, "name", "协助"), assist_btn))
                    self.click(assist_btn, down_time=0.08, after_sleep=ESC_SETTLE_SEC)
                    next_page, frame, items = self._dispatch_wait_assist_view(
                        labels, wanted=("assist_team", "reward"))
                    if next_page == "reward":
                        self._close_dispatch_reward_overlay(labels)
                        next_page, frame, items = self._dispatch_wait_assist_view(
                            labels, wanted=("assist_team",))
                    if next_page != "assist_team":
                        self._fail_with_evidence(
                            "一键派遣：点击总览「协助」后未进入「角色列表」页面",
                            "dispatch_assist_page_unknown")
                    self._dispatch_begin_roster(
                        labels, items, frame=frame,
                        before_overview=overview, target_landmark=landmark_name)
                    dispatched += 1
                    page, frame, items = self._dispatch_wait_assist_view(
                        labels, wanted=("assist_list", "assist_report", "reward"))
                    if page is None:
                        return "已开始 12 小时协助"
                    continue

                if (dispatch_rules.has_idle_count(items)
                        and dispatch_rules.find_button(items, labels.begin_texts) is not None):
                    return self._dispatch_begin_roster(labels, items, frame=frame)

                self._fail_with_evidence(
                    "一键派遣：协助总览未识别到可点的「协助」行按钮、快捷协助或协助中状态",
                    "dispatch_assist_page_unknown")

            if page == "assist_team":
                self._dispatch_begin_roster(labels, items, frame=frame)
                dispatched += 1
                page, frame, items = self._dispatch_wait_assist_view(
                    labels, wanted=("assist_list", "assist_report", "reward"))
                if page is None:
                    return "已开始 12 小时协助"
                continue

            self._fail_with_evidence(
                "一键派遣：未识别的协助页面状态 %s" % page, "dispatch_assist_page_unknown")

        if dispatched > 0:
            return ("已开始 12 小时协助" if dispatched == 1
                    else "已开始 %d 处 12 小时协助" % dispatched)
        self._fail_with_evidence(
            "一键派遣：协助页面处理步数超过上限 %d 仍未结束" % max_steps,
            "dispatch_assist_page_steps")

    # ---------------- 快捷协助 / 角色列表选两名角色 ----------------

    def _dispatch_click_quick(self, labels, quick):
        self._ensure_foreground()
        self._assert_claim_journal_clear()
        try:
            cx, cy = self._dispatch_center(quick)
        except (AttributeError, TypeError, ValueError):
            cx, cy = 0.0, 0.0
        token = self._begin_claim(
            module_id="dispatch",
            action_id="assist_quick",
            expected_page=labels.assist_report,
            target_key="%s@%d,%d" % (getattr(quick, "name", ""), round(cx), round(cy)),
            expected_effect="点击快捷协助后进入协助中状态（识别到「召回/协助中」）",
        )
        self.log_info("一键派遣：点击快捷协助按钮「%s」: %s"
                      % (getattr(quick, "name", ""), quick))
        try:
            self.click(quick, down_time=0.08, after_sleep=ESC_SETTLE_SEC)
        except Exception:
            self._mark_claim_uncertain(token, "点击快捷协助按钮过程中抛出异常，结果未知")
            raise
        detail = self._dispatch_wait_assisting(labels)
        if not detail:
            self._mark_claim_uncertain(token, "点击快捷协助后未识别到协助中状态")
            self._fail_with_evidence(
                "一键派遣：点击快捷协助后未确认协助中状态（未识别到「召回/协助中」），不重复点击",
                "dispatch_quick_unverified")
        self._confirm_claim(token, "点击快捷协助后%s" % detail)
        self.log_info("一键派遣：快捷协助已确认（%s）" % detail)
        return "快捷协助已确认"

    def _dispatch_pick_card_box(self, cand):
        return Box(
            max(0.0, float(cand.click_x) - 18.0),
            max(0.0, float(cand.click_y) - 18.0),
            36.0,
            36.0,
            1.0,
            cand.label,
        )

    def _dispatch_begin_roster(self, labels, items, frame=None, before_overview=None,
                               target_landmark=""):
        if frame is None:
            frame = self._dispatch_frame()
        if frame is None:
            self._fail_with_evidence("一键派遣：进入角色列表后未取到有效画面", "dispatch_frame_missing")
        needed = max(1, self._dispatch_int("Dispatch Idle Characters Needed",
                                           DISPATCH_IDLE_CHARACTERS_NEEDED))
        pick_settle = max(0.0, self._dispatch_float("Dispatch Pick Settle Seconds",
                                                     DISPATCH_PICK_SETTLE_SEC))
        begin, reason = dispatch_rules.confirm_begin_box(items, labels)
        if begin is None:
            self._fail_with_evidence(
                "一键派遣：角色列表页未确认 12 小时协助/开始按钮（%s），未点击" % reason,
                "dispatch_roster_unconfirmed")

        height, width = frame.shape[:2]
        blank_frame = dispatch_rules.is_synthetic_blank_frame(frame)
        grid_candidates = dispatch_rules.roster_card_candidates(
            items, labels, width=width, height=height)

        if grid_candidates:
            filled = 0 if blank_frame else (dispatch_rules.count_filled_team_slots(frame) or 0)
            selected_count = filled
            for cand in grid_candidates:
                if not blank_frame:
                    btn_state = dispatch_rules.classify_begin_button_frame(frame, begin)
                    if filled >= needed and btn_state == "lit":
                        break
                    if dispatch_rules.card_is_selected(frame, cand.rect):
                        self.log_info("一键派遣：角色「%s」已在选中态，跳过不重复点" % cand.label)
                        selected_count = max(selected_count, filled)
                        continue
                elif selected_count >= needed:
                    break

                self._ensure_foreground()
                pick_box = self._dispatch_pick_card_box(cand)
                self.log_info(
                    "一键派遣：选择角色「%s」（网格 (%d,%d)，无需额外加成）: %s"
                    % (cand.label, cand.row + 1, cand.col + 1, pick_box))
                self.click(pick_box, down_time=0.06, after_sleep=pick_settle)

                self._foreground_frame()
                next_frame, next_items = self._dispatch_snapshot()
                if next_frame is None:
                    self._fail_with_evidence(
                        "一键派遣：选人后未取到有效画面，未确认开始协助", "dispatch_frame_missing")
                frame, items = next_frame, next_items
                if not blank_frame:
                    new_filled = dispatch_rules.count_filled_team_slots(frame) or 0
                    card_sel = dispatch_rules.card_is_selected(frame, cand.rect)
                    if new_filled > filled or card_sel:
                        filled = max(filled, new_filled)
                        selected_count += 1
                    else:
                        self.log_info(
                            "一键派遣：角色「%s」点击后未入选（可能正在协助或不可选），尝试下一名"
                            % cand.label)
                else:
                    selected_count += 1
        else:
            row_tolerance = self._dispatch_float("Dispatch Roster Row Tolerance",
                                                 DISPATCH_ROSTER_ROW_TOLERANCE)
            roster = dispatch_rules.plan_roster(
                items, labels, needed=needed, row_tolerance=row_tolerance)
            if not roster.ok:
                self._fail_with_evidence(
                    "一键派遣：无法确认两名可用角色/12 小时协助（%s），未点击" % roster.reason,
                    "dispatch_roster_unconfirmed")
            for index, pick in enumerate(roster.picks, 1):
                self._ensure_foreground()
                self.log_info("一键派遣：选择第 %d/%d 名空闲角色「%s」: %s"
                              % (index, len(roster.picks), getattr(pick, "name", ""), pick))
                self.click(pick, down_time=0.06, after_sleep=pick_settle)
            self._foreground_frame()
            frame, items = self._dispatch_snapshot()
            if frame is None:
                self._fail_with_evidence(
                    "一键派遣：选人后未取到有效画面，未确认开始协助", "dispatch_frame_missing")

        begin, reason = dispatch_rules.confirm_begin_box(items, labels)
        if begin is None:
            self._fail_with_evidence(
                "一键派遣：选人后未确认 12 小时协助/开始按钮（%s），未点击" % reason,
                "dispatch_roster_unconfirmed")

        if not dispatch_rules.is_synthetic_blank_frame(frame):
            filled_final = dispatch_rules.count_filled_team_slots(frame)
            btn_state = dispatch_rules.classify_begin_button_frame(frame, begin)
            if btn_state != "lit" or (filled_final is not None and filled_final < needed):
                self._fail_with_evidence(
                    "一键派遣：选人后未确认两人已站满或「开始协助」未亮起"
                    "（按钮状态=%s，已站位=%s），绝不点灰置按钮" % (btn_state, filled_final),
                    "dispatch_roster_unconfirmed")

        self._ensure_foreground()
        self._assert_claim_journal_clear()
        try:
            cx, cy = self._dispatch_center(begin)
        except (AttributeError, TypeError, ValueError):
            cx, cy = 0.0, 0.0
        token = self._begin_claim(
            module_id="dispatch",
            action_id="assist_begin",
            expected_page="角色列表",
            target_key="%s@%d,%d" % (getattr(begin, "name", ""), round(cx), round(cy)),
            expected_effect="点击「开始协助」后回到协助总览并确认 12 小时倒计时/召回",
        )
        self.log_info("一键派遣：点击「%s」按钮: %s" % (getattr(begin, "name", "开始协助"), begin))
        try:
            self.click(begin, down_time=0.08, after_sleep=ESC_SETTLE_SEC)
        except Exception:
            self._mark_claim_uncertain(token, "点击开始协助/确认按钮过程中抛出异常，结果未知")
            raise
        detail = self._dispatch_wait_assisting(
            labels, before_overview=before_overview, target_landmark=target_landmark)
        if not detail:
            self._mark_claim_uncertain(token, "点击开始协助后未在协助总览确认倒计时/召回状态")
            self._fail_with_evidence(
                "一键派遣：点击开始协助后未在协助总览确认协助中状态（未识别到「召回」或倒计时），"
                "不重复点击",
                "dispatch_begin_unverified")
        self._confirm_claim(token, "点击开始协助后%s" % detail)
        self.log_info("一键派遣：%s，已确认 12 小时协助" % detail)
        return "已开始 12 小时协助"

    def _dispatch_wait_assisting(self, labels, before_overview=None, target_landmark=""):
        timeout = self._dispatch_float("Dispatch Receipt Timeout", DISPATCH_RECEIPT_TIMEOUT)
        poll = max(0.0, self._dispatch_float("Dispatch Poll Seconds", DISPATCH_POLL_SEC))
        deadline = time.time() + timeout
        while True:
            self._foreground_frame()
            frame, items = self._dispatch_snapshot()
            if frame is not None:
                if dispatch_rules.has_reward_overlay(items, labels):
                    self._close_dispatch_reward_overlay(labels)
                elif before_overview is not None:
                    height, width = frame.shape[:2]
                    ok, detail = dispatch_rules.verify_overview_dispatch_receipt(
                        before_overview, items, labels,
                        target_landmark=target_landmark, width=width, height=height)
                    if ok:
                        return detail
                elif dispatch_rules.verified_assisting(items, labels):
                    return "识别到协助中状态（%s）" % labels.recall_text
            if time.time() >= deadline:
                return ""
            self._safe_sleep(poll)

    # ---------------- 奖励浮层关闭 ----------------

    def _close_dispatch_reward_overlay(self, labels):
        self._ensure_foreground()
        hint_text = dispatch_rules.normalize_ocr(labels.dismiss_text)
        hints = self._find_boxes_containing(labels.dismiss_text) if hint_text else []
        if hints:
            box = hints[0]
            self.log_info("一键派遣：关闭「%s」浮层，点击「%s」"
                          % (labels.reward_text, getattr(box, "name", labels.dismiss_text)))
            self.click(box, after_sleep=ESC_SETTLE_SEC)
        else:
            size = max(0.01, self._dispatch_float("Dispatch Close Blank Size",
                                                  DISPATCH_CLOSE_BLANK_SIZE))
            bx = self._dispatch_float("Dispatch Close Blank X", DISPATCH_CLOSE_BLANK_X)
            by = self._dispatch_float("Dispatch Close Blank Y", DISPATCH_CLOSE_BLANK_Y)
            box = self.box_of_screen(bx - size / 2, by - size / 2, width=size, height=size,
                                     name="dispatch_reward_blank")
            self.log_info("一键派遣：没识别到关闭提示，点空白 %s" % box)
            self.click(box, after_sleep=ESC_SETTLE_SEC)
        if not self._wait_dispatch_overlay_closed(labels):
            self._fail_with_evidence(
                "一键派遣：点击后「%s」奖励浮层仍未关闭" % labels.reward_text,
                "dispatch_reward_overlay_stuck")

    def _wait_dispatch_overlay_closed(self, labels):
        timeout = self._dispatch_float("Dispatch Receipt Timeout", DISPATCH_RECEIPT_TIMEOUT)
        poll = max(0.0, self._dispatch_float("Dispatch Poll Seconds", DISPATCH_POLL_SEC))
        deadline = time.time() + min(timeout, DISPATCH_OVERLAY_CLOSE_TIMEOUT)
        while True:
            self._foreground_frame()
            frame, items = self._dispatch_snapshot()
            if frame is None or not dispatch_rules.has_reward_overlay(items, labels):
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(poll)

    # ---------------- 退回主世界 ----------------

    def _leave_dispatch_to_main_world(self):
        if not self._main_world_features():
            self.log_info("未配置 Main World Features，跳过返回主世界确认")
            return
        if self._wait_main_world(1):
            self.log_info("已确认在主世界")
            return
        labels = self._dispatch_labels()
        for attempt in range(1, DISPATCH_MAX_EXIT_ESCAPES + 1):
            self._ensure_foreground()
            self.log_info("按 ESC 退出地产协助界面（第 %d/%d 次）"
                          % (attempt, DISPATCH_MAX_EXIT_ESCAPES))
            self.send_key("esc", down_time=DISPATCH_EXIT_HOLD_SEC, after_sleep=ESC_SETTLE_SEC)
            # 先短等：若停在协助总览/角色列表/城市地产/ESC 菜单，立刻按下一级 ESC，不干等 15s
            if self._wait_main_world(2.0, stop_on_esc_menu=True):
                self.log_info("已确认回到主世界")
                return
            frame, items = self._dispatch_snapshot()
            if frame is not None:
                page = dispatch_rules.classify_page(items, labels)
                if page in ("assist_list", "assist_team", "assist_report", "estate_city"):
                    continue
            if self._wait_main_world(self._ui_timeout(), stop_on_esc_menu=True):
                self.log_info("已确认回到主世界")
                return
        self._fail_with_evidence(
            "城市地产派遣结束后未能确认回到主世界（主世界 HUD 特征未全部命中）",
            "dispatch_return_main_world_failed")


class DispatchDailyTask(DispatchFlowMixin, GameTaskBase):
    """城市地产派遣独立调试壳（任务页隐藏；一条龙通过「城市地产派遣」开关统一调度）。"""

    evidence = DISPATCH_EVIDENCE

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="一键派遣",
            description="地产协助自动选两人派遣（12小时）",
            icon="users",
            group="日常",
        )
        self.default_config.update(DISPATCH_DEFAULT_CONFIG)
        self.config_description.update(DISPATCH_CONFIG_DESCRIPTION)
        # 日常主入口统一在一条龙「城市地产派遣」；本调试壳保持隐藏
        self.visible = False

    def run(self):
        if not is_admin():
            raise TaskDisabledException(
                "白银之城的游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        if not self._cfg_bool(DISPATCH_GATE_KEY, False):
            self.log_info(
                "%s=False：跳过一键派遣（默认关闭，可在一条龙勾选「城市地产派遣」）"
                % DISPATCH_GATE_KEY)
            return
        self._assert_claim_journal_clear()
        self._attach_game()
        self._ensure_main_world("一键派遣", "dispatch_not_main_world")
        result = self._claim_estate_dispatch()
        self.log_info("一键派遣完成：%s" % result)
