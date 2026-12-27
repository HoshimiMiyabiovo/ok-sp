"""白银之城「一键派遣」子流程（offline/planned，默认关闭，尚未实机验证）。

流程（参考 Els00Qan/ok-sp daily.py 的 estate() 一键派遣段、daily_vision.py estate_action/
estate_roster/estate_choice 与 ok-spa 文档；**本仓库没有协助报告/协助总览/协助编队实机截图或
模板，全部文案/区域为参考默认值、配置可覆盖；`Run Estate Dispatch` 默认 False，关闭时不发输入**）：
1. ESC →「地产」进入城市地产页（复用 EstateFlowMixin 的入口与页面确认）；
2. 左上识别「当前可领取」（或「已达上限」）→ 写 ActionJournal 后点击 → 等「已获得」浮层
   （点底部提示/空白关闭）或领取标签连续两帧消失 → 确认；
3. 点右侧「协助」入口 → 等协助报告/协助总览/协助编队页面；
4. 已在协助中（识别到「召回」/「协助中」）→ 记录并跳过（**永不点击「召回」**）；
   出现费用/解锁等风险文案 → 失败取证不点击；
5. 「协助报告」有「一键协助」等快捷按钮 → 写 ActionJournal 点击 → 核对协助中状态 → 确认；
   无快捷按钮且显示空闲 0/1 → 在角色列表按上到下/左到右选两名明确空闲角色，重新取帧确认
   「12小时」时长与「开始协助/确认」按钮 → 写 ActionJournal 点击 → 核对协助中状态 → 确认；
6. ESC 逐级退回并确认回到主世界（Main World Features 全命中）。

边界：不点「召回」、不点「解锁/购买/加速」等风险按钮、不猜额外入口；文案只认 OCR 精确/
包含匹配；回执未确认 mark_uncertain + 截图/全量 OCR 失败，不重复点击。
"""

import re
import time

from ok import TaskDisabledException
from ok.util.process import is_admin

from tasks import dispatch_rules
from tasks.dispatch_rules import DispatchLabels
from tasks.estate import EstateFlowMixin
from tasks.framework.evidence import EvidenceLevel
from tasks.game_base import DEFAULT_MAIN_WORLD_FEATURES, GameTaskBase
from tasks.task_ui import apply_task_ui

DISPATCH_EVIDENCE = EvidenceLevel.PLANNED
DISPATCH_GATE_KEY = "Run Estate Dispatch"
DISPATCH_ASSIST_ENTRY_TEXT = "协助"
# 2026-12-27 提权实机：城市地产页右上角的协助入口只有圆形图标 + 下方计数「0/0」（OCR 无「协助」文字），
# 点计数文本（1820,195,38,23 → 中心 1839,207@1920x1080）才能进入「协助总览」；计数会随协助次数变化。
DISPATCH_ASSIST_ENTRY_PATTERN = r"^\d+\s*[/／]\s*\d+$"
# 2026-12-27 提权实机：本账号协助总览页「协助」页签正文是「暂无地标建筑」（没有一键协助/空闲角色/开始按钮）。
DISPATCH_EMPTY_TEXTS = "暂无地标建筑"
# 右侧「协助」入口位置参考 daily.py estate()：点击 (1225,110)@1280x720 ≈ (0.957,0.153)
DISPATCH_ASSIST_ENTRY_REGION = "0.5,0.0,1.0,0.5"
DISPATCH_INCOME_TEXTS = "当前可领取,已达上限"
# 左上「当前可领取」参考 daily_vision.py：点击 (237,76)@1280x720 ≈ (0.185,0.105)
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
DISPATCH_PICK_SETTLE_SEC = 0.3
DISPATCH_ROSTER_ROW_TOLERANCE = 40.0
DISPATCH_IDLE_CHARACTERS_NEEDED = 2
DISPATCH_MATCH_TOLERANCE = 24.0
DISPATCH_MAX_STEPS = 10
DISPATCH_OVERLAY_CLOSE_TIMEOUT = 5.0
UI_TIMEOUT = 15
ESC_SETTLE_SEC = 1.5

DISPATCH_DEFAULT_CONFIG = {
    DISPATCH_GATE_KEY: False,
    "Main World Features": DEFAULT_MAIN_WORLD_FEATURES,
    "Main World Threshold": 0.70,
    "UI Timeout": UI_TIMEOUT,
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
        "是否执行一键派遣（默认 False；协助报告/编队页面与按钮均未实机验证 offline/planned，"
        "先覆盖配置并单独手跑核对后再开启）"),
    "Dispatch Assist Entry Text": "城市地产页右侧协助入口文案（默认「协助」）",
    "Dispatch Assist Entry Pattern": ("城市地产页右上角协助入口的 OCR 计数正则（默认匹配「0/0」这类计数；"
                                      "2026-12-27 实机该入口只有图标+计数、没有「协助」文字）"),
    "Dispatch Assist Entry Region": "协助入口搜索区域比例 x1,y1,x2,y2（参考 (1225,110)@1280x720）",
    "Dispatch Income Texts": "左上地产收益可领标签文案列表（逗号分隔，默认「当前可领取,已达上限」）",
    "Dispatch Income Region": "左上收益标签搜索区域比例 x1,y1,x2,y2（参考 (237,76)@1280x720）",
    "Dispatch Empty Texts": "协助页明确无内容时的文案（默认「暂无地标建筑」，命中则跳过不点任何按钮）",
    "Dispatch Report Text": "协助报告页标题文案（默认「协助报告」）",
    "Dispatch Team Text": "协助编队页标题文案（默认「协助编队」，未实机取证）",
    "Dispatch Overview Text": "协助总览页文案（默认「协助总览」）",
    "Dispatch Quick Texts": "快捷协助/再次派遣按钮文案列表（逗号分隔）",
    "Dispatch Recall Text": "协助中/召回标记文案（默认「召回」，识别到即跳过不点击）",
    "Dispatch Busy Texts": "协助中状态文案列表（逗号分隔，用于核对开始/一键协助回执）",
    "Dispatch Available Texts": "角色列表空闲状态文案列表（逗号分隔，默认「空闲」，未实机取证）",
    "Dispatch Begin Texts": "开始协助/确认按钮文案列表（逗号分隔，未实机取证）",
    "Dispatch Duration Text": "确认协助时长的 OCR 文案（默认「12小时」，未实机取证）",
    "Dispatch Reward Text": "「已获得」奖励浮层文案（默认「已获得」）",
    "Dispatch Dismiss Text": "奖励浮层关闭提示文案（默认「点击空白区域关闭」）",
    "Dispatch Cost Keywords": "费用/解锁等风险文案列表（逗号分隔，命中则失败不点击）",
    "Dispatch Close Blank X": "没识别到关闭提示时点击的空白点 x 比例（默认 0.50）",
    "Dispatch Close Blank Y": "没识别到关闭提示时点击的空白点 y 比例（默认 0.78）",
    "Dispatch Close Blank Size": "空白点点击框边长占屏宽比例（默认 0.04）",
    "Dispatch Receipt Timeout": "点击后等待回执/协助中状态的超时秒数（默认 8）",
    "Dispatch Page Timeout": "点击协助入口后等待协助页面的超时秒数（默认 10）",
    "Dispatch Poll Seconds": "轮询取帧间隔秒数（默认 0.5）",
    "Dispatch Pick Settle Seconds": "点选角色后的等待秒数（默认 0.3）",
    "Dispatch Roster Row Tolerance": "角色列表分行容差像素（默认 40px，用于上到下/左到右排序）",
    "Dispatch Idle Characters Needed": "需选择的空闲角色数（默认 2；不足则失败不确认）",
    "Dispatch Match Tolerance": "标签/按钮位置比对容差像素（默认 24px）",
    "Dispatch Max Steps": "协助页面状态机最多处理步数（默认 10，超过则失败取证）",
}


class DispatchFlowMixin(EstateFlowMixin):
    """一键派遣子流程：城市地产页领收益 → 协助 → 一键协助/选两人 → 核对协助中 → 回主世界。

    继承 EstateFlowMixin 复用 ESC→地产入口与页面确认/退回主世界；宿主需提供 GameTaskBase
    公共工具。未实机验证；默认关闭 `Run Estate Dispatch`，关闭时不发任何输入。
    """

    evidence = EvidenceLevel.PLANNED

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

    # ---------------- 公开入口 ----------------

    def _claim_estate_dispatch(self):
        """执行一次一键派遣；`Run Estate Dispatch` 关闭时不发任何输入。"""

        if not self._cfg_bool(DISPATCH_GATE_KEY, False):
            self.log_info(
                "%s=False：跳过一键派遣（未实机验证 offline/planned，默认关闭）" % DISPATCH_GATE_KEY)
            return "未启用"
        self._assert_claim_journal_clear()
        self._open_estate_page()
        self.log_info("已进入城市地产页，开始一键派遣流程")
        self._dispatch_claim_estate_income()
        self._dispatch_click_assist_entry()
        outcome = self._dispatch_handle_assist_pages()
        self._leave_estate_to_main_world()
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

    def _dispatch_click_assist_entry(self):
        labels = self._dispatch_labels()
        self._foreground_frame()
        frame, items = self._dispatch_snapshot()
        if frame is None:
            self._fail_with_evidence("一键派遣：取帧失败，无法定位「%s」入口" % labels.assist_entry,
                                    "dispatch_frame_missing")
        region = self._dispatch_region("Dispatch Assist Entry Region", DISPATCH_ASSIST_ENTRY_REGION)
        height, width = frame.shape[:2]
        in_region = dispatch_rules.items_in_region(items, region, width, height)
        entry = dispatch_rules.find_matching_box(in_region, (labels.assist_entry,), contains=False)
        if entry is None:
            entry = dispatch_rules.find_matching_box(items, (labels.assist_entry,), contains=False)
        if entry is None:
            # 2026-12-27 实机兜底：右上角入口是计数文本（如「0/0」），只在入口区域里找，避免误点页内其它分数。
            pattern_text = self._dispatch_text("Dispatch Assist Entry Pattern",
                                               DISPATCH_ASSIST_ENTRY_PATTERN)
            try:
                pattern = re.compile(pattern_text)
            except re.error:
                pattern = re.compile(DISPATCH_ASSIST_ENTRY_PATTERN)
            entry = dispatch_rules.find_box_by_pattern(in_region, pattern)
        if entry is None:
            self._fail_with_evidence(
                "一键派遣：城市地产页未识别到右侧「%s」入口" % labels.assist_entry,
                "dispatch_assist_entry_missing")
        self._ensure_foreground()
        self.log_info("一键派遣：点击右侧「%s」入口（或计数入口）: %s" % (labels.assist_entry, entry))
        self.click(entry, after_sleep=ESC_SETTLE_SEC)

    def _dispatch_wait_assist_view(self, labels, timeout=None):
        timeout = self._dispatch_float("Dispatch Page Timeout", DISPATCH_PAGE_TIMEOUT) \
            if timeout is None else timeout
        poll = max(0.0, self._dispatch_float("Dispatch Poll Seconds", DISPATCH_POLL_SEC))
        deadline = time.time() + timeout
        wanted = ("assist_report", "assist_list", "assist_team", "reward")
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

    def _dispatch_handle_assist_pages(self):
        labels = self._dispatch_labels()
        page, _frame, items = self._dispatch_wait_assist_view(labels)
        if page is None:
            self._fail_with_evidence(
                "一键派遣：点击「%s」后未识别到协助报告/协助总览/协助编队页面"
                % labels.assist_entry,
                "dispatch_assist_page_unknown")
        max_steps = max(1, self._dispatch_int("Dispatch Max Steps", DISPATCH_MAX_STEPS))
        for _ in range(max_steps):
            if page == "reward":
                self.log_info("一键派遣：识别到「%s」浮层，先关闭再继续" % labels.reward_text)
                self._close_dispatch_reward_overlay(labels)
                page, _frame, items = self._dispatch_wait_assist_view(labels)
                if page is None:
                    self._fail_with_evidence("一键派遣：关闭奖励浮层后未回到协助页面",
                                            "dispatch_assist_page_unknown")
                continue
            if page in ("assist_report", "assist_list"):
                if dispatch_rules.is_assisting(items, labels):
                    self.log_info(
                        "一键派遣：识别到「%s/协助中」，队伍正在协助，跳过（不点召回）"
                        % labels.recall_text)
                    return "协助中，跳过"
                if dispatch_rules.has_risk_cost(items, labels):
                    self._fail_with_evidence(
                        "一键派遣：协助页面出现费用/解锁等风险文案，未点击",
                        "dispatch_risk_text")
                if dispatch_rules.has_empty_state(items, labels):
                    self.log_info(
                        "一键派遣：协助页面显示「%s」，当前没有可协助的地标建筑/角色，跳过（不点任何按钮）"
                        % "/".join(labels.empty_texts))
                    return "暂无地标建筑，跳过"
                quick = dispatch_rules.find_button(items, labels.quick_texts)
                if quick is not None:
                    return self._dispatch_click_quick(labels, quick)
                if dispatch_rules.has_idle_count(items):
                    return self._dispatch_begin_roster(labels, items)
                self._fail_with_evidence(
                    "一键派遣：协助页面既无快捷协助按钮也未识别到空闲计数 0/1",
                    "dispatch_assist_page_unknown")
            if page == "assist_team":
                return self._dispatch_begin_roster(labels, items)
            self._fail_with_evidence(
                "一键派遣：未识别的协助页面状态 %s" % page, "dispatch_assist_page_unknown")
        self._fail_with_evidence(
            "一键派遣：协助页面处理步数超过上限 %d 仍未结束" % max_steps,
            "dispatch_assist_page_steps")

    # ---------------- 快捷协助 / 选两名空闲角色 ----------------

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
            self.click(quick, after_sleep=ESC_SETTLE_SEC)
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

    def _dispatch_begin_roster(self, labels, items):
        needed = max(1, self._dispatch_int("Dispatch Idle Characters Needed",
                                           DISPATCH_IDLE_CHARACTERS_NEEDED))
        row_tolerance = self._dispatch_float("Dispatch Roster Row Tolerance",
                                             DISPATCH_ROSTER_ROW_TOLERANCE)
        roster = dispatch_rules.plan_roster(
            items, labels, needed=needed, row_tolerance=row_tolerance)
        if not roster.ok:
            self._fail_with_evidence(
                "一键派遣：无法确认两名空闲角色/12 小时协助（%s），未点击" % roster.reason,
                "dispatch_roster_unconfirmed")
        pick_settle = max(0.0, self._dispatch_float("Dispatch Pick Settle Seconds",
                                                     DISPATCH_PICK_SETTLE_SEC))
        for index, pick in enumerate(roster.picks, 1):
            self._ensure_foreground()
            self.log_info("一键派遣：选择第 %d/%d 名空闲角色「%s」: %s"
                          % (index, len(roster.picks), getattr(pick, "name", ""), pick))
            self.click(pick, after_sleep=pick_settle)
        self._foreground_frame()
        frame, refreshed = self._dispatch_snapshot()
        if frame is None:
            self._fail_with_evidence("一键派遣：选人后未取到有效画面，未确认开始协助",
                                    "dispatch_frame_missing")
        begin, reason = dispatch_rules.confirm_begin_box(refreshed, labels)
        if begin is None:
            self._fail_with_evidence(
                "一键派遣：选人后未确认 12 小时协助/开始按钮（%s），未点击" % reason,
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
            expected_page=labels.assist_team or labels.assist_overview,
            target_key="%s@%d,%d" % (getattr(begin, "name", ""), round(cx), round(cy)),
            expected_effect="点击开始协助/确认后进入协助中状态（识别到「召回/协助中」）",
        )
        self.log_info("一键派遣：点击开始协助/确认按钮: %s" % begin)
        try:
            self.click(begin, after_sleep=ESC_SETTLE_SEC)
        except Exception:
            self._mark_claim_uncertain(token, "点击开始协助/确认按钮过程中抛出异常，结果未知")
            raise
        detail = self._dispatch_wait_assisting(labels)
        if not detail:
            self._mark_claim_uncertain(token, "点击开始协助后未识别到协助中状态")
            self._fail_with_evidence(
                "一键派遣：点击开始协助/确认后未确认协助中状态（未识别到「召回/协助中」），不重复点击",
                "dispatch_begin_unverified")
        self._confirm_claim(token, "点击开始协助/确认后%s" % detail)
        self.log_info("一键派遣：%s，已确认 12 小时协助" % detail)
        return "已开始 12 小时协助"

    def _dispatch_wait_assisting(self, labels):
        timeout = self._dispatch_float("Dispatch Receipt Timeout", DISPATCH_RECEIPT_TIMEOUT)
        poll = max(0.0, self._dispatch_float("Dispatch Poll Seconds", DISPATCH_POLL_SEC))
        deadline = time.time() + timeout
        while True:
            self._foreground_frame()
            frame, items = self._dispatch_snapshot()
            if frame is not None:
                if dispatch_rules.has_reward_overlay(items, labels):
                    self._close_dispatch_reward_overlay(labels)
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


class DispatchDailyTask(DispatchFlowMixin, GameTaskBase):
    """一键派遣独立调试壳（任务页隐藏；默认关闭 Run Estate Dispatch；offline/planned）。"""

    evidence = EvidenceLevel.PLANNED

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="一键派遣",
            description="地产收益→协助/一键协助（未取证）",
            icon="users",
            group="日常",
        )
        self.default_config.update(DISPATCH_DEFAULT_CONFIG)
        self.config_description.update(DISPATCH_CONFIG_DESCRIPTION)
        # 未实机取证：任务页隐藏，默认关闭；一条龙接入前需先单独手跑核对
        self.visible = False

    def run(self):
        if not is_admin():
            raise TaskDisabledException(
                "白银之城的游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        if not self._cfg_bool(DISPATCH_GATE_KEY, False):
            self.log_info(
                "%s=False：跳过一键派遣（未实机验证 offline/planned，默认关闭）"
                % DISPATCH_GATE_KEY)
            return
        self._assert_claim_journal_clear()
        self._attach_game()
        self._ensure_main_world("一键派遣", "dispatch_not_main_world")
        result = self._claim_estate_dispatch()
        self.log_info("一键派遣完成：%s" % result)
