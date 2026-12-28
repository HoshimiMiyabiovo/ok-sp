"""白银之城「城市地产」收益领取（2026-12-19 提权实机取证）。

入口与页面（2026-12-19 实机 1920x1080，夹具 `ok_templates/estate_ready.png` /
`estate_collectible.png` / `estate_cooldown.png`，左下 UID/延迟已涂黑）：
- 主世界 ESC → ESC 菜单第二排「地产」入口（OCR 文案「地产」，1920x1080 约 (1332,584)；
  模板 `estate_menu_entry` 来自 `ok_templates/esc_menu.png` 的图标+文案块）直接进入
  「城市地产」页，不需要经「城中动向」；
- 左上标题「城市地产」+ 金色图标（模板 `estate_title`）；左侧「收益状况」面板两栏金额
  与下方 +N/分钟速率；面板右上标签三态（实机）：
  「已达上限」（收益到上限，可领）、「当前可领取」（可领）、
  「MM:SS后可领取收益」（冷却中，不可领）；
- 左侧「里程碑」面板（模板 `estate_milestone`）：任务列表 +「可获得奖励」预览，
  就绪时显示红点 + 金色高亮（判定阈值沿用参考实现的像素量，2026-12-19 账号两项里程碑
  均未完成，未实机取证就绪态与领取回执，因此本任务**不自动点里程碑**）；
- 顶部中间「计划阶段」等级环（模板 `estate_plan`，常驻红点，不参与领取）；
- 右上两项余额（实机 14,500 / 41,000，按画面左右对应收益面板两栏顺序）。

流程（`EstateFlowMixin`，一条龙 `城市地产收益` / 旧 `Run Estate` 开关复用）：
主世界 → ESC → 点「地产」→ 等页面锚点全部命中 → 读结构化 `EstateView`
→ `tasks.estate_rules` 判定：
- 普通收益可领（`当前可领取`/`已达上限`）→ 点击标签中心 → 点击前写 ActionJournal →
  等新帧（FrameGate 语义：点击后必须重新取帧）→ 按 `estate_rules.verified_income`
  核对「金额清零 + 余额增量等于预览 + 速率/里程碑不变 + 进入正冷却」→ 通过才 confirm；
- 普通收益冷却中 → 直接跳过（不点击）；
- 里程碑就绪 → 只记录并跳过（就绪态/回执未实机取证，不猜按钮）；
- 读数缺失/冲突 → 保存截图 + 全量 OCR 后如实失败，不发送领取输入；
→ ESC 逐级退回并确认主世界。

实机 2026-12-19 回执样本：「已达上限」页余额 (14,500, 41,000)、预览 19,437（到上限时
实际 19,440）、速率 (+9,+0)；点标签后余额 → (33,940, 41,000)、标签变
「04:59后可领取收益」、金额归零后随速率重新累积。冷却 5 分钟后回到「当前可领取」。
"""

import re
import time

import cv2
from ok import Box, TaskDisabledException
from ok.util.process import is_admin

from tasks import estate_rules
from tasks.estate_rules import EstateView
from tasks.game_base import DEFAULT_MAIN_WORLD_FEATURES, GameTaskBase
from tasks.mail import ESC_MENU_MARKER_TEXTS
from tasks.task_ui import apply_task_ui

# ESC 菜单入口
ESTATE_ENTRY_TEXT = "地产"
ESTATE_MENU_ENTRY_FEATURE = "estate_menu_entry"
# ESC 菜单里「地产」入口所在区域（1920x1080 比例/像素；菜单第二排右侧）
ESTATE_MENU_REGION = (1100, 480, 1550, 680)
# 城市地产页锚点（模板名 + OCR 文案兜底，必须三项同时命中）
ESTATE_TITLE_TEXT = "城市地产"
ESTATE_TITLE_FEATURE = "estate_title"
ESTATE_MILESTONE_TEXT = "里程碑"
ESTATE_MILESTONE_FEATURE = "estate_milestone"
ESTATE_PLAN_TEXT = "计划阶段"
ESTATE_PLAN_FEATURE = "estate_plan"
ESTATE_TEMPLATE_THRESHOLD = 0.80
# 收益状态标签（面板右上，实机 OCR 框 x≈200..442 / y≈99..127）
ESTATE_READY_TEXTS = ("当前可领取", "已达上限")
ESTATE_STATUS_REGION = (170, 88, 475, 140)
ESTATE_PREVIEW_TEXT = "可获得奖励"
ESTATE_SIDE_REGION = (20, 240, 490, 540)
# 冷却文案「04:59后可领取收益」（OCR 字间空格不敏感）
ESTATE_COOLDOWN_PATTERN = re.compile(r"(\d{1,2})[:：]([0-5]\d)后")
# 数字：允许千分位；OCR 可能把奖励前缀（如「命100」）粘在一起，按 token 提取
_NUMBER_PATTERN = re.compile(r"\d{1,3}(?:,\d{3})+|\d+")
_RATE_PATTERN = re.compile(r"^[+＋]?\s*(\d{1,6})\s*/\s*(?:分|公)?\s*钟|^[+＋]?\s*(\d{1,6})\s*/\s*分")
_ZERO_LIKE_TOKENS = {"O", "o", "C", "c", "Q", "q", "口", "○", "◯"}

# 读屏区域（1920x1080 像素，按帧尺寸等比映射在 _estate_scale 中处理）
ESTATE_BALANCE_COLUMNS = ((1440, 1595), (1600, 1745))
ESTATE_BALANCE_ROWS = (30, 100)
ESTATE_BALANCE_SCAN_REGION = (1400, 20, 1780, 110)
ESTATE_AMOUNT_CELLS = ((80, 125, 255, 178), (325, 125, 465, 178))
ESTATE_RATE_COLUMNS = ((20, 255), (255, 480))
ESTATE_RATE_ROWS = (170, 225)
ESTATE_RATE_SCAN_REGION = (20, 170, 480, 225)

UI_TIMEOUT = 15
ESC_SETTLE_SEC = 1.5
MAX_ESC_RETRIES = 3
MAX_EXIT_ESCAPES = 4
ESTATE_CLAIM_TIMEOUT = 8
ESTATE_PAGE_TIMEOUT = 30
PAGE_SETTLE_SEC = 1.0
VIEW_POLL_SEC = 0.6

ESTATE_DEFAULT_CONFIG = {
    "Main World Features": DEFAULT_MAIN_WORLD_FEATURES,
    "Main World Threshold": 0.70,
    "UI Timeout": UI_TIMEOUT,
    "Allow Single Column Extra": True,
    "Estate Page Timeout": ESTATE_PAGE_TIMEOUT,
    "Estate Claim Timeout": ESTATE_CLAIM_TIMEOUT,
}

ESTATE_CONFIG_DESCRIPTION = {
    "Allow Single Column Extra": (
        "普通收益回执是否放行「单栏余额比预览多出不超过该栏 1 分钟收益且该栏速率>0」的实机特例"
        "（2026-12-19 起默认开：读基线到点击之间跨过 1 个速率 tick 时余额增量会多 1；"
        "2026-12-21 实机预览 16,588 → 实际 +16,591（+3，+9/分钟），游戏端预览读数刷新滞后；"
        "增量不小于预览、金额清零/冷却/速率/里程碑仍严格，按 estate_rules.verified_income 如实记录实际增量）"),
    "Estate Page Timeout": (
        "点击 ESC 菜单「地产」后等待城市地产页加载/锚点命中的秒数（默认 30；2026-12-19 实机加载约 10s）"),
    "Estate Claim Timeout": "点击「当前可领取/已达上限」后等待冷却回执的秒数（默认 8）",
}


class EstateFlowMixin:
    """城市地产子流程：主世界 → ESC「地产」→ 读取/领取收益 → 回主世界。

    宿主类需要提供 GameTaskBase 的公共工具（ESC/取帧/点击/OCR/失败取证/账本/配置读取）；
    OneDragonTask 与 EstateDailyTask 都满足。
    """

    def _claim_city_estate(self):
        """执行一次城市地产收益处理，返回结果描述字符串。"""
        self._open_estate_page()
        self.log_info("已进入城市地产页")
        view = self._wait_estate_view()
        if view is None:
            self._fail_with_evidence(
                "城市地产页读数不完整（标题/里程碑/计划阶段锚点、余额、收益、速率、"
                "冷却标签或里程碑状态有任一项读不清），未发送领取输入",
                "estate_view_incomplete")
        self.log_info(f"城市地产读数: {self._format_estate_view(view)}")

        reason = estate_rules.should_skip(view)
        if reason:
            if "冷却" in reason:
                self.log_info(f"城市地产：{reason}")
                self._leave_estate_to_main_world()
                return f"冷却中（剩余 {view.cooldown}s），跳过"
            self._fail_with_evidence(
                f"城市地产：{reason}；未发送领取输入", "estate_view_unknown")
        action = estate_rules.choose_action(view)
        if action == "milestone":
            # 就绪态的按钮位置、点击后余额/预览变化尚未实机取证：只记录，不点击。
            self.log_info(
                "城市地产：里程碑已就绪，但就绪态/回执尚未实机取证，本任务不点里程碑，跳过")
            self._leave_estate_to_main_world()
            return "里程碑就绪（未取证，跳过）"
        if action != "income":
            self.log_info("城市地产：没有可领取项目")
            self._leave_estate_to_main_world()
            return "无可领取项目"

        target = self._find_estate_ready_box(view)
        if target is None:
            self._fail_with_evidence(
                "城市地产：读数判定可领取，但页面上找不到「当前可领取/已达上限」标签框，"
                "未发送点击", "estate_ready_box_missing")
        self._claim_estate_income(view, target)
        self._leave_estate_to_main_world()
        return "普通收益已领取并核验"

    # ---------------- 进入城市地产页 ----------------

    def _open_estate_esc_menu(self):
        self._ensure_foreground()
        self.log_info("按 ESC 打开菜单（城市地产）")
        self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
        if self._wait_estate_esc_menu():
            return
        for attempt in range(1, MAX_ESC_RETRIES):
            self.log_info(
                f"还没识别到 ESC 菜单，再按一次 ESC（第 {attempt}/{MAX_ESC_RETRIES - 1} 次重试）")
            self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
            if self._wait_estate_esc_menu():
                return
        self._fail_with_evidence(
            f"按 ESC 后未能识别到 ESC 菜单（未同时命中「{'」「'.join(ESC_MENU_MARKER_TEXTS)}」）",
            "estate_esc_menu_failed")

    def _wait_estate_esc_menu(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            if all(self._find_boxes(text) for text in ESC_MENU_MARKER_TEXTS):
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    def _find_estate_entry_box(self, frame=None):
        """ESC 菜单里的「地产」入口：优先 OCR 文案框，缺失时用模板框兜底。"""
        frame = self.frame if frame is None else frame
        boxes = self.ocr(frame=frame, log=False) if frame is not None else self._find_boxes(ESTATE_ENTRY_TEXT)
        x1, y1, x2, y2 = self._estate_region(ESTATE_MENU_REGION, frame)
        candidates = []
        for box in boxes or []:
            if str(box.name or "").strip() != ESTATE_ENTRY_TEXT:
                continue
            cx, cy = self._estate_center(box)
            if x1 <= cx <= x2 and y1 <= cy <= y2:
                candidates.append(box)
        if candidates:
            return candidates[0]
        feature = self._estate_find_feature(ESTATE_MENU_ENTRY_FEATURE, frame)
        if feature is not None:
            return feature
        return None

    def _open_estate_page(self):
        self._open_estate_esc_menu()
        self._foreground_frame()
        entry = self._find_estate_entry_box(self.frame)
        if entry is None:
            self._fail_with_evidence(
                f"ESC 菜单里未识别到入口「{ESTATE_ENTRY_TEXT}」（OCR 与模板 "
                f"{ESTATE_MENU_ENTRY_FEATURE} 都未命中）", "estate_entry_missing")
        self.log_info(f"点击 ESC 菜单入口「{entry.name}」: {entry}")
        self._ensure_foreground()
        self.click(entry, after_sleep=ESC_SETTLE_SEC)
        if not self._wait_estate_page():
            self._fail_with_evidence(
                "点击 ESC 菜单「地产」后未进入城市地产页（未同时命中标题「城市地产」、"
                "「里程碑」「计划阶段」锚点）", "estate_page_failed")
        self._safe_sleep(PAGE_SETTLE_SEC)

    def _wait_estate_page(self, timeout=None):
        if timeout is None:
            timeout = self._cfg_float("Estate Page Timeout", ESTATE_PAGE_TIMEOUT)
        deadline = time.time() + max(1.0, float(timeout))
        while True:
            self._foreground_frame()
            frame = self.frame
            if frame is not None:
                boxes = self.ocr(frame=frame, log=False) or []
                if self._is_estate_page(frame, boxes):
                    return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    def _is_estate_page(self, frame, boxes):
        """页面锚点：标题/里程碑/计划阶段三项，模板优先、OCR 文案兜底，必须全部命中。"""
        compact = [re.sub(r"\s+", "", str(box.name or "")) for box in boxes]
        title = (self._estate_find_feature(ESTATE_TITLE_FEATURE, frame) is not None
                 or any(ESTATE_TITLE_TEXT in text for text in compact))
        milestone = (self._estate_find_feature(ESTATE_MILESTONE_FEATURE, frame) is not None
                     or any(ESTATE_MILESTONE_TEXT in text for text in compact))
        plan = (self._estate_find_feature(ESTATE_PLAN_FEATURE, frame) is not None
                or any(ESTATE_PLAN_TEXT in text for text in compact))
        return bool(title and milestone and plan)

    def _estate_find_feature(self, name, frame):
        try:
            return self.find_one(name, threshold=ESTATE_TEMPLATE_THRESHOLD, frame=frame)
        except Exception:
            return None

    # ---------------- 读屏 → EstateView ----------------

    def _wait_estate_view(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            view = self._read_estate_view(self.frame)
            if view is not None:
                return view
            if time.time() >= deadline:
                return None
            self._safe_sleep(VIEW_POLL_SEC)

    def _read_estate_view(self, frame=None):
        """把当前帧读成 EstateView；页面锚点/任一关键读数不完整返回 None。"""
        frame = self.frame if frame is None else frame
        if frame is None or getattr(frame, "ndim", 0) < 3:
            return None
        boxes = self.ocr(frame=frame, log=False) or []
        if not self._is_estate_page(frame, boxes):
            return None
        available, cooldown = self._read_estate_income_status(frame, boxes)
        if available is None and cooldown is None:
            return None
        if available is True and cooldown is not None:
            return None
        milestone_ready, milestone = self._read_estate_milestone(frame, boxes)
        if milestone_ready is None:
            return None
        balance = self._read_estate_balances(frame, boxes)
        amount = self._read_estate_amounts(frame, boxes)
        rate = self._read_estate_rates(frame, boxes)
        if None in balance or None in amount or None in rate:
            return None
        return EstateView(
            page="地产",
            balance=balance,
            amount=amount,
            rate=rate,
            milestone=milestone,
            milestone_ready=milestone_ready,
            available=available,
            cooldown=cooldown,
        )

    def _estate_scale(self, frame):
        height, width = frame.shape[:2]
        return width / 1920.0, height / 1080.0

    def _estate_region(self, region, frame):
        if frame is None:
            return region
        sx, sy = self._estate_scale(frame)
        x1, y1, x2, y2 = region
        return (x1 * sx, y1 * sy, x2 * sx, y2 * sy)

    def _estate_scan_region(self, frame, region, zoom=2.0, pad=0, grayscale=False):
        """OCR 一块放大后的区域，返回映射回整帧坐标的 Box 列表。

        金额区用 grayscale=True + zoom=3：实机零值「0」在彩色放大 2x 时 OCR 经常漏检
        （或把右栏 0 读成 C），灰度 3x 在 2026-12-19 领取后 6 帧上稳定读出 0。
        """
        x1, y1, x2, y2 = self._estate_region(region, frame)
        height, width = frame.shape[:2]
        left, top = max(0, int(round(x1))), max(0, int(round(y1)))
        right, bottom = min(width, int(round(x2))), min(height, int(round(y2)))
        if right <= left or bottom <= top:
            return []
        part = frame[top:bottom, left:right]
        if grayscale:
            part = cv2.cvtColor(cv2.cvtColor(part, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)
        pad_x = pad_y = 0
        if pad > 0:
            pad_x, pad_y = int(pad + 4), int(pad)
            part = cv2.copyMakeBorder(part, pad_y, pad_y, pad_x, pad_x, cv2.BORDER_REPLICATE)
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

    @staticmethod
    def _estate_center(box):
        return box.x + box.width / 2, box.y + box.height / 2

    @staticmethod
    def _estate_box_number(text):
        numbers = _NUMBER_PATTERN.findall(str(text or ""))
        if len(numbers) != 1:
            return None
        return int(numbers[0].replace(",", ""))

    def _estate_number_in(self, boxes, region, frame=None):
        x1, y1, x2, y2 = self._estate_region(region, frame) if frame is not None else region
        values = []
        for box in boxes or []:
            cx, cy = self._estate_center(box)
            if not (x1 <= cx <= x2 and y1 <= cy <= y2):
                continue
            value = self._estate_box_number(box.name)
            if value is not None:
                values.append(value)
        unique = set(values)
        if len(unique) == 1:
            return values[0]
        return None

    def _estate_zero_like_in(self, boxes, region, frame=None):
        x1, y1, x2, y2 = self._estate_region(region, frame) if frame is not None else region
        tokens = []
        for box in boxes or []:
            cx, cy = self._estate_center(box)
            if not (x1 <= cx <= x2 and y1 <= cy <= y2):
                continue
            text = str(box.name or "").strip()
            if text:
                tokens.append(text)
        if len(tokens) == 1 and tokens[0] in _ZERO_LIKE_TOKENS:
            return 0
        return None

    def _read_estate_income_status(self, frame, boxes):
        """返回 (available, cooldown_seconds)；冲突/读不清返回 (None, None)。"""
        def collect(source):
            x1, y1, x2, y2 = self._estate_region(ESTATE_STATUS_REGION, frame)
            texts = []
            for box in source or []:
                cx, cy = self._estate_center(box)
                if x1 <= cx <= x2 and y1 <= cy <= y2:
                    texts.append(str(box.name or ""))
            return re.sub(r"\s+", "", "".join(texts))

        text = collect(boxes)
        match = ESTATE_COOLDOWN_PATTERN.search(text)
        ready = any(label in text for label in ESTATE_READY_TEXTS)
        if not match and not ready:
            text = collect(self._estate_scan_region(frame, (240, 88, 470, 140), zoom=2.0, pad=6))
            match = ESTATE_COOLDOWN_PATTERN.search(text)
            ready = any(label in text for label in ESTATE_READY_TEXTS)
        if match and ready:
            return None, None
        if match:
            seconds = int(match.group(1)) * 60 + int(match.group(2))
            return False, seconds
        if ready:
            return True, None
        return None, None

    def _read_estate_balances(self, frame, boxes):
        left_col, right_col = ESTATE_BALANCE_COLUMNS
        y1, y2 = ESTATE_BALANCE_ROWS
        values = [
            self._estate_number_in(boxes, (left_col[0], y1, left_col[1], y2), frame),
            self._estate_number_in(boxes, (right_col[0], y1, right_col[1], y2), frame),
        ]
        if None not in values:
            return tuple(values)
        scanned = self._estate_scan_region(frame, ESTATE_BALANCE_SCAN_REGION, zoom=2.0, pad=6)
        values = [
            self._estate_number_in(scanned, (left_col[0], y1, left_col[1], y2), frame),
            self._estate_number_in(scanned, (right_col[0], y1, right_col[1], y2), frame),
        ]
        return tuple(values)

    def _read_estate_amounts(self, frame, boxes):
        """两栏金额：全屏 OCR + 灰度 3x + 彩色 2x 三源投票。

        实机 2026-12-19 暴露两种 OCR 噪声：① 领取后的「0」全屏/彩色 2x 经常漏检或读成 C，
        只有灰度 3x 稳定读出；② 可领取「67」被灰度 3x 误读成「64」，而全屏/彩色 2x 是 67。
        三源一致或多数票才采信；只有一个来源且非 0 视为读数不完整（返回 None 让上层重试取帧），
        不拿可能读错的预览值去当回执基线。
        """
        values = []
        for cell in ESTATE_AMOUNT_CELLS:
            gray = self._estate_scan_region(frame, cell, zoom=3.0, pad=10, grayscale=True)
            normal = self._estate_scan_region(frame, cell, zoom=2.0, pad=8)
            candidates = []
            for source in (boxes, gray, normal):
                value = self._estate_number_in(source, cell, frame)
                if value is not None:
                    candidates.append(value)
            if candidates:
                counts = {}
                for value in candidates:
                    counts[value] = counts.get(value, 0) + 1
                top, top_count = max(counts.items(), key=lambda item: item[1])
                if len(counts) == 1:
                    # 单来源零值可采信（领取后常见），非零必须至少两源一致
                    value = top if len(candidates) >= 2 or top == 0 else None
                elif top_count >= 2 and top_count > len(candidates) - top_count:
                    value = top
                else:
                    value = None
            else:
                value = None
            if value is None:
                for source in (boxes, gray, normal):
                    value = self._estate_zero_like_in(source, cell, frame)
                    if value is not None:
                        break
            values.append(value)
        return tuple(values)

    def _read_estate_rates(self, frame, boxes):
        y1, y2 = ESTATE_RATE_ROWS

        def extract(source):
            values = []
            for left, right in ESTATE_RATE_COLUMNS:
                matched = set()
                region = self._estate_region((left, y1, right, y2), frame)
                for box in source or []:
                    cx, cy = self._estate_center(box)
                    if not (region[0] <= cx <= region[2] and region[1] <= cy <= region[3]):
                        continue
                    text = re.sub(r"\s+", "", str(box.name or ""))
                    match = _RATE_PATTERN.match(text)
                    if match:
                        matched.add(int(match.group(1) or match.group(2)))
                values.append(next(iter(matched)) if len(matched) == 1 else None)
            return values

        values = extract(boxes)
        if None in values:
            scanned = self._estate_scan_region(frame, ESTATE_RATE_SCAN_REGION, zoom=2.0, pad=6)
            values = extract(scanned)
        return tuple(values)

    def _read_estate_milestone(self, frame, boxes):
        """返回 (milestone_ready, milestone_rewards_pair)。读数不足 ready 返回 None。"""
        height, width = frame.shape[:2]
        side_x1, side_y1, side_x2, side_y2 = self._estate_region(ESTATE_SIDE_REGION, frame)
        preview = None
        for box in boxes or []:
            cx, cy = self._estate_center(box)
            if side_x1 <= cx <= side_x2 and side_y1 <= cy <= side_y2 and ESTATE_PREVIEW_TEXT in re.sub(
                    r"\s+", "", str(box.name or "")):
                preview = box
                break
        if preview is None:
            scanned = self._estate_scan_region(frame, ESTATE_SIDE_REGION, zoom=1.6, pad=4)
            for box in scanned:
                cx, cy = self._estate_center(box)
                if side_x1 <= cx <= side_x2 and side_y1 <= cy <= side_y2 and ESTATE_PREVIEW_TEXT in re.sub(
                        r"\s+", "", str(box.name or "")):
                    preview = box
                    boxes = scanned
                    break
        if preview is None:
            return None, (None, None)
        y = int(round(preview.y + preview.height / 2))
        preview_right = int(round(preview.x + preview.width))
        dots = 0
        patch = frame[max(0, y - 15):min(height, y + 15),
                      max(0, preview_right - 3):min(width, preview_right + 41)]
        if patch.size:
            dots = cv2.countNonZero(cv2.inRange(patch, (0, 0, 175), (100, 110, 255)))
        band = frame[max(0, y + 14):min(height, y + 31),
                     max(0, int(round(preview.x + 40))):min(width, int(round(preview.x + 297)))]
        gold = 0.0
        if band.size:
            band = band.astype("int16")
            gold = float(((band[:, :, 2] > 130) & (band[:, :, 2] - band[:, :, 0] > 23)).mean())
        rewards = self._read_estate_rewards(frame, boxes, y)
        if dots > 60 and gold > 0.06 and None not in rewards and any(rewards):
            ready = True
        elif dots < 6 and gold < 0.03:
            ready = False
        else:
            ready = None
        return ready, rewards

    def _read_estate_rewards(self, frame, boxes, y):
        def extract(source):
            x1, y1, x2, y2 = self._estate_region((20, y + 26, 480, y + 66), frame)
            items = []
            for box in source or []:
                cx, cy = self._estate_center(box)
                if not (x1 <= cx <= x2 and y1 <= cy <= y2):
                    continue
                value = self._estate_box_number(box.name)
                if value is not None:
                    items.append((cx, value))
            items.sort(key=lambda item: item[0])
            values = [value for _, value in items]
            return tuple(values) if len(values) == 2 else None

        pair = extract(boxes)
        if pair is None:
            scanned = self._estate_scan_region(frame, ESTATE_SIDE_REGION, zoom=1.6, pad=4)
            pair = extract(scanned)
        return pair if pair is not None else (None, None)

    def _format_estate_view(self, view):
        return (f"余额={view.balance} 可领取={view.amount} 速率={view.rate} "
                f"里程碑={view.milestone} 里程碑就绪={view.milestone_ready} "
                f"可领={view.available} 冷却={view.cooldown}s")

    # ---------------- 领取与回执核验 ----------------

    def _find_estate_ready_box(self, view):
        """找「当前可领取/已达上限」标签框；OCR 缺失时用状态区域放大 OCR 映射回整帧。"""
        self._foreground_frame()
        frame = self.frame
        boxes = self.ocr(frame=frame, log=False) or []
        x1, y1, x2, y2 = self._estate_region(ESTATE_STATUS_REGION, frame)
        candidates = []
        for box in boxes:
            cx, cy = self._estate_center(box)
            text = re.sub(r"\s+", "", str(box.name or ""))
            if x1 <= cx <= x2 and y1 <= cy <= y2 and any(label in text for label in ESTATE_READY_TEXTS):
                candidates.append(box)
        if candidates:
            return candidates[0]
        scanned = self._estate_scan_region(frame, ESTATE_STATUS_REGION, zoom=2.0, pad=6)
        for box in scanned:
            cx, cy = self._estate_center(box)
            text = re.sub(r"\s+", "", str(box.name or ""))
            if x1 <= cx <= x2 and y1 <= cy <= y2 and any(label in text for label in ESTATE_READY_TEXTS):
                return box
        return None

    def _claim_estate_income(self, before, target_box):
        self._ensure_foreground()
        self._assert_claim_journal_clear()
        cx, cy = self._estate_center(target_box)
        token = self._begin_claim(
            module_id="estate_daily",
            action_id="income",
            expected_page=ESTATE_TITLE_TEXT,
            target_key=f"{target_box.name}@{round(cx)},{round(cy)}",
            expected_effect=(
                "点击「当前可领取/已达上限」后金额清零、余额增量等于预览、"
                "速率与里程碑不变并出现正冷却"),
        )
        self.log_info(f"点击城市地产收益标签「{target_box.name}」: {target_box}")
        try:
            self.click(target_box, after_sleep=1.0)
        except Exception:
            self._mark_claim_uncertain(token, "点击城市地产收益标签过程中抛出异常，结果未知")
            raise

        after = self._wait_estate_after_claim(before)
        if after is None:
            self._mark_claim_uncertain(token, "点击后未取到可核验的城市地产新帧读数")
            self._fail_with_evidence(
                "城市地产：点击领取后未取得可核验回执（读数缺失/页面变化），不重试",
                "estate_claim_unverified")
        allow_extra = self._cfg_bool("Allow Single Column Extra", True)
        if not estate_rules.verified_income(before, after, allow_single_column_extra=allow_extra):
            self._mark_claim_uncertain(
                token,
                f"前后读数未通过普通收益回执规则: before={self._format_estate_view(before)} "
                f"after={self._format_estate_view(after)}")
            self._fail_with_evidence(
                "城市地产：点击领取后的画面回执与规则不符（金额未清零/余额增量不符/速率或"
                "里程碑变化/未进入正冷却），不重试", "estate_verify_failed")
        change = estate_rules.delta(before, after)
        self._confirm_claim(
            token,
            f"城市地产普通收益回执: 余额增量 {change}（预览 {before.amount}），"
            f"冷却 {after.cooldown}s")
        self.log_info(
            f"城市地产领取核验通过：余额 {before.balance} → {after.balance}，"
            f"预览 {before.amount}，冷却 {after.cooldown}s")

    def _wait_estate_after_claim(self, before):
        """点击后只取新帧等回执；满足 verified_income 即返回，否则返回最后一次读数供报错。"""
        timeout = max(1.0, self._cfg_float("Estate Claim Timeout", ESTATE_CLAIM_TIMEOUT))
        allow_extra = self._cfg_bool("Allow Single Column Extra", True)
        deadline = time.time() + timeout
        last_view = None
        while time.time() < deadline:
            self._foreground_frame()
            view = self._read_estate_view(self.frame)
            if view is not None:
                last_view = view
                if view.available is False and view.cooldown and view.cooldown > 0:
                    if estate_rules.verified_income(
                            before, view, allow_single_column_extra=allow_extra):
                        return view
                    self.log_info(
                        "城市地产：点击后读数暂未通过回执规则，继续取新帧复核: "
                        + self._format_estate_view(view))
            self._safe_sleep(0.4)
        return last_view

    # ---------------- 退回主世界 ----------------

    def _leave_estate_to_main_world(self):
        if not self._main_world_features():
            self.log_info("未配置 Main World Features，跳过返回主世界确认")
            return
        if self._wait_main_world(1):
            self.log_info("已确认在主世界")
            return
        for attempt in range(1, MAX_EXIT_ESCAPES + 1):
            self._ensure_foreground()
            self.log_info(f"按 ESC 退出城市地产页/菜单（第 {attempt}/{MAX_EXIT_ESCAPES} 次）")
            self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
            if self._wait_main_world(self._ui_timeout()):
                self.log_info("已确认回到主世界")
                return
        self._fail_with_evidence(
            "城市地产结束后未能确认回到主世界（主世界 HUD 特征未全部命中）",
            "estate_return_main_world_failed")

    # ---------------- 通用工具 ----------------

    def _ui_timeout(self):
        return self._cfg_int("UI Timeout", UI_TIMEOUT)


class EstateDailyTask(EstateFlowMixin, GameTaskBase):
    """城市地产独立调试壳（任务页隐藏；日常入口统一走一条龙的 `城市地产收益` / 旧 `Run Estate` 开关）。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="城市地产收益",
            description="地产收益领取与回执核验",
            icon="globe",
            group="日常",
        )
        self.default_config.update(ESTATE_DEFAULT_CONFIG)
        self.config_description.update(ESTATE_CONFIG_DESCRIPTION)
        self.visible = False

    def run(self):
        if not is_admin():
            raise TaskDisabledException(
                "白银之城的游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        self._assert_claim_journal_clear()
        self._attach_game()
        self._ensure_main_world("城市地产", "estate_not_main_world")
        result = self._claim_city_estate()
        self.log_info(f"城市地产完成：{result}")
