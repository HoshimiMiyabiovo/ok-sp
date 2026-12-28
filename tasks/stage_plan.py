"""白银之城「阶段计划」奖励领取（offline/planned，默认关闭，尚未实机验证）。

流程（参考 Els00Qan/ok-sp daily.py 的 stages() / daily_vision.stage_reward 与 ok-spa
docs/daily 的阶段计划规则；**本仓库无阶段计划页实机截图/模板，全部坐标/文案为参考默认值、
可通过配置覆盖，未实机验证前 `Run Stage Plan` 默认 False，不发送任何输入**）：
- 主世界 → ESC 打开 ESC 菜单（「城中大事」「待办事项」同时命中）→ 点「阶段计划」入口 →
  等待页面标题「阶段计划」且不是 ESC 菜单 → `Stage Plan Settle Seconds` 等卡片条滑动结束；
- 循环：连续取帧，只检查最左侧第一个带红点的可领奖励（OCR 文案例表 + 红点像素判定，
  红点偏移/大小来自参考实现的比例配置）；必须连续两帧同一位置才写 ActionJournal 并点击；
- 点击后只认「已获得」奖励浮层（点底部提示/空白关闭），或该位置领取按钮在页面上连续两帧
  消失；回执超时 → mark_uncertain + 截图/全量 OCR 失败，不重复点击；
- 逐张处理直到连续两帧无红点；处理数量超上限仍可领 → 失败取证；
- 结束按 ESC 退回并确认回主世界（Main World Features 全命中）。

边界：只点 OCR 识别出的领取按钮（配置文案，默认「领取」未实机取证）与「已获得」浮层关闭；
不滚动卡片条、不猜坐标、不点「解锁/购买/前往」等其它按钮；红点/按钮证据冲突直接失败取证。
"""

import re
import time

from ok import Box, TaskDisabledException
from ok.util.process import is_admin

from tasks import stage_rules
from tasks.framework.evidence import EvidenceLevel
from tasks.game_base import DEFAULT_MAIN_WORLD_FEATURES, GameTaskBase
from tasks.mail import ESC_MENU_MARKER_TEXTS
from tasks.task_ui import apply_task_ui

STAGE_PLAN_EVIDENCE = EvidenceLevel.PLANNED
STAGE_PLAN_GATE_KEY = "Run Stage Plan"
STAGE_PLAN_ENTRY_TEXT = "阶段计划"
STAGE_PLAN_CLAIM_TEXTS = "领取"
# 参考 daily_vision.stage_reward 的搜索区 (22,510)-(1245,615)@1280x720，换算成 0..1 比例
STAGE_PLAN_CLAIM_REGION = "0.0172,0.7083,0.9727,0.8542"
# 参考 daily_vision.stage_reward：红点在按钮中心 (+101, -269)@1280x720、±12px；均为未实机验证值
STAGE_PLAN_DOT_OFFSET_X = 0.0789
STAGE_PLAN_DOT_OFFSET_Y = -0.3736
STAGE_PLAN_DOT_SIZE_X = 0.0094
STAGE_PLAN_DOT_SIZE_Y = 0.0167
STAGE_PLAN_DOT_MIN_RED_PIXELS = 8
STAGE_PLAN_REWARD_TEXT = "已获得"
STAGE_PLAN_REWARD_CLOSE_HINT = "点击空白区域关闭"
STAGE_PLAN_CLOSE_BLANK_X = 0.50
STAGE_PLAN_CLOSE_BLANK_Y = 0.78
STAGE_PLAN_CLOSE_BLANK_SIZE = 0.04
STAGE_PLAN_SETTLE_SEC = 1.0
STAGE_PLAN_POLL_SEC = 0.4
STAGE_PLAN_WAIT_TIMEOUT = 8.0
STAGE_PLAN_RECEIPT_TIMEOUT = 8.0
STAGE_PLAN_CLAIM_HOLD = 0.10
STAGE_PLAN_MATCH_TOLERANCE = 24.0
MAX_STAGE_CLAIMS = 6
UI_TIMEOUT = 15
ESC_SETTLE_SEC = 1.5
MAX_ESC_RETRIES = 3
MAX_EXIT_ESCAPES = 4
OVERLAY_CLOSE_TIMEOUT = 5.0

STAGE_PLAN_DEFAULT_CONFIG = {
    STAGE_PLAN_GATE_KEY: False,
    "Main World Features": DEFAULT_MAIN_WORLD_FEATURES,
    "Main World Threshold": 0.70,
    "UI Timeout": UI_TIMEOUT,
    "Stage Plan Entry Text": STAGE_PLAN_ENTRY_TEXT,
    "Stage Plan Claim Texts": STAGE_PLAN_CLAIM_TEXTS,
    "Stage Plan Claim Region": STAGE_PLAN_CLAIM_REGION,
    "Stage Plan Dot Offset X": STAGE_PLAN_DOT_OFFSET_X,
    "Stage Plan Dot Offset Y": STAGE_PLAN_DOT_OFFSET_Y,
    "Stage Plan Dot Size X": STAGE_PLAN_DOT_SIZE_X,
    "Stage Plan Dot Size Y": STAGE_PLAN_DOT_SIZE_Y,
    "Stage Plan Dot Min Red Pixels": STAGE_PLAN_DOT_MIN_RED_PIXELS,
    "Stage Plan Reward Text": STAGE_PLAN_REWARD_TEXT,
    "Stage Plan Reward Close Hint": STAGE_PLAN_REWARD_CLOSE_HINT,
    "Stage Plan Close Blank X": STAGE_PLAN_CLOSE_BLANK_X,
    "Stage Plan Close Blank Y": STAGE_PLAN_CLOSE_BLANK_Y,
    "Stage Plan Close Blank Size": STAGE_PLAN_CLOSE_BLANK_SIZE,
    "Stage Plan Settle Seconds": STAGE_PLAN_SETTLE_SEC,
    "Stage Plan Poll Seconds": STAGE_PLAN_POLL_SEC,
    "Stage Plan Wait Timeout": STAGE_PLAN_WAIT_TIMEOUT,
    "Stage Plan Receipt Timeout": STAGE_PLAN_RECEIPT_TIMEOUT,
    "Stage Plan Claim Hold": STAGE_PLAN_CLAIM_HOLD,
    "Stage Plan Match Tolerance": STAGE_PLAN_MATCH_TOLERANCE,
    "Max Stage Claims": MAX_STAGE_CLAIMS,
}

STAGE_PLAN_CONFIG_DESCRIPTION = {
    STAGE_PLAN_GATE_KEY: (
        "是否执行阶段计划奖励领取（默认 False；页面/按钮/红点均未实机验证 offline/planned，"
        "先在配置里核对并覆盖坐标与文案、单独手跑验证后再开启）"),
    "Stage Plan Entry Text": "ESC 菜单入口文案与阶段计划页标题文案（默认「阶段计划」）",
    "Stage Plan Claim Texts": "领取按钮 OCR 文案列表（逗号分隔，默认「领取」，未实机取证可覆盖）",
    "Stage Plan Claim Region": (
        "领取按钮所在区域比例 x1,y1,x2,y2（参考实现 (22,510)-(1245,615)@1280x720 换算，未实机验证）"),
    "Stage Plan Dot Offset X": "红点相对领取按钮中心的 x 偏移占屏宽比例（参考 101/1280，未实机验证）",
    "Stage Plan Dot Offset Y": "红点相对领取按钮中心的 y 偏移占屏高比例（参考 -269/720，未实机验证）",
    "Stage Plan Dot Size X": "红点取样半宽占屏宽比例（参考 12/1280，未实机验证）",
    "Stage Plan Dot Size Y": "红点取样半高占屏高比例（参考 12/720，未实机验证）",
    "Stage Plan Dot Min Red Pixels": "红点取样框内判定命中所需的最少红色像素数（参考 8）",
    "Stage Plan Reward Text": "点击领取后的奖励浮层文案（默认「已获得」，包含匹配）",
    "Stage Plan Reward Close Hint": "奖励浮层底部关闭提示文案（默认「点击空白区域关闭」，包含匹配）",
    "Stage Plan Close Blank X": "没识别到关闭提示时点击的空白点 x 比例（默认 0.50）",
    "Stage Plan Close Blank Y": "没识别到关闭提示时点击的空白点 y 比例（默认 0.78）",
    "Stage Plan Close Blank Size": "空白点点击框边长占屏宽比例（默认 0.04）",
    "Stage Plan Settle Seconds": "进入页/点击后等待画面稳定的秒数（默认 1.0）",
    "Stage Plan Poll Seconds": "轮询取帧间隔秒数（默认 0.4）",
    "Stage Plan Wait Timeout": "等待「最左可领奖励」连续两帧稳定的超时秒数（默认 8）",
    "Stage Plan Receipt Timeout": "点击后等待「已获得」浮层或按钮连续两帧消失的超时秒数（默认 8）",
    "Stage Plan Claim Hold": "点击领取按钮的按住秒数（默认 0.10，参考实现约 0.1s）",
    "Stage Plan Match Tolerance": "两帧/按钮位置比对容差像素（默认 24px）",
    "Max Stage Claims": "单次最多处理的奖励张数上限（默认 6，超过仍可领则失败取证）",
}


class StagePlanFlowMixin:
    """阶段计划子流程：主世界 → ESC →「阶段计划」→ 最左可领逐张领取 → 回主世界。

    宿主类需要提供 GameTaskBase 的公共工具（取帧/点击/OCR/失败取证/账本/配置读取）。
    未实机验证；默认关闭 `Run Stage Plan`，关闭时一个输入都不发。
    """

    evidence = EvidenceLevel.PLANNED

    # ---------------- 配置读取 ----------------

    @staticmethod
    def _split_config_list(raw, default):
        if isinstance(raw, (list, tuple)):
            values = [str(item).strip() for item in raw]
        elif raw is None:
            values = []
        else:
            values = [part.strip() for part in re.split(r"[,，]", str(raw))]
        values = [value for value in values if value]
        return values or list(default)

    @staticmethod
    def _parse_region(raw, default_text):
        default = tuple(float(part) for part in default_text.split(","))
        if isinstance(raw, (list, tuple)) and len(raw) == 4:
            try:
                values = tuple(float(item) for item in raw)
            except (TypeError, ValueError):
                values = default
        else:
            parts = [part.strip() for part in re.split(r"[,，]", str(raw or "")) if part.strip()]
            try:
                values = tuple(float(part) for part in parts) if len(parts) == 4 else default
            except ValueError:
                values = default
        if (values[2] <= values[0] or values[3] <= values[1]
                or min(values) < 0 or max(values) > 1):
            return default
        return values

    def _stage_float(self, key, default):
        value = self.config.get(key)
        if value is None or value == "":
            return float(default)
        try:
            return float(value)
        except (TypeError, ValueError):
            return float(default)

    def _stage_int(self, key, default):
        value = self.config.get(key)
        if value is None or value == "":
            return int(default)
        try:
            return int(value)
        except (TypeError, ValueError):
            return int(default)

    def _stage_entry_text(self):
        return str(self.config.get("Stage Plan Entry Text") or STAGE_PLAN_ENTRY_TEXT).strip() \
            or STAGE_PLAN_ENTRY_TEXT

    def _stage_claim_texts(self):
        return self._split_config_list(
            self.config.get("Stage Plan Claim Texts"), STAGE_PLAN_CLAIM_TEXTS.split(","))

    def _stage_claim_region(self):
        raw = self.config.get("Stage Plan Claim Region")
        if raw is None or raw == "":
            raw = STAGE_PLAN_CLAIM_REGION
        return self._parse_region(raw, STAGE_PLAN_CLAIM_REGION)

    def _stage_reward_text(self):
        return str(self.config.get("Stage Plan Reward Text") or STAGE_PLAN_REWARD_TEXT).strip() \
            or STAGE_PLAN_REWARD_TEXT

    def _stage_reward_close_hint(self):
        return str(self.config.get("Stage Plan Reward Close Hint")
                   or STAGE_PLAN_REWARD_CLOSE_HINT).strip() or STAGE_PLAN_REWARD_CLOSE_HINT

    @staticmethod
    def _stage_normalize_text(box):
        return re.sub(r"\s+", "", str(getattr(box, "name", "") or ""))

    # ---------------- 取帧 / OCR ----------------

    def _stage_frame(self):
        try:
            return self.frame
        except AttributeError:
            return None

    def _stage_ocr_boxes(self, frame=None):
        frame = self._stage_frame() if frame is None else frame
        if frame is None:
            return []
        return list(self.ocr(frame=frame, log=False) or [])

    def _is_stage_plan_page(self, boxes):
        texts = [self._stage_normalize_text(box) for box in boxes or []]
        entry = re.sub(r"\s+", "", self._stage_entry_text())
        has_title = any(entry and entry in text for text in texts)
        in_esc_menu = all(
            any(re.sub(r"\s+", "", marker) in text for text in texts)
            for marker in ESC_MENU_MARKER_TEXTS)
        return bool(has_title and not in_esc_menu)

    def _stage_observation(self, frame=None, boxes=None):
        """把当前帧读成 StageObservation：页面标题、领取候选、红点与「已获得」浮层。"""

        frame = self._stage_frame() if frame is None else frame
        if frame is None or getattr(frame, "ndim", 0) < 3:
            return stage_rules.StageObservation(frame_valid=False)
        height, width = frame.shape[:2]
        if boxes is None:
            boxes = self._stage_ocr_boxes(frame)
        boxes = list(boxes or [])
        texts = [self._stage_normalize_text(box) for box in boxes]
        entry = re.sub(r"\s+", "", self._stage_entry_text())
        in_esc_menu = all(
            any(re.sub(r"\s+", "", marker) in text for text in texts)
            for marker in ESC_MENU_MARKER_TEXTS)
        on_page = any(entry and entry in text for text in texts) and not in_esc_menu
        overlay_text = re.sub(r"\s+", "", self._stage_reward_text())
        reward_overlay = any(overlay_text and overlay_text in text for text in texts)
        rx1, ry1, rx2, ry2 = self._stage_claim_region()
        claim_texts = {re.sub(r"\s+", "", text) for text in self._stage_claim_texts()}
        dot_dx = self._stage_float("Stage Plan Dot Offset X", STAGE_PLAN_DOT_OFFSET_X)
        dot_dy = self._stage_float("Stage Plan Dot Offset Y", STAGE_PLAN_DOT_OFFSET_Y)
        dot_sx = self._stage_float("Stage Plan Dot Size X", STAGE_PLAN_DOT_SIZE_X)
        dot_sy = self._stage_float("Stage Plan Dot Size Y", STAGE_PLAN_DOT_SIZE_Y)
        min_red = self._stage_int("Stage Plan Dot Min Red Pixels", STAGE_PLAN_DOT_MIN_RED_PIXELS)
        candidates = []
        for box in boxes:
            text = self._stage_normalize_text(box)
            if text not in claim_texts:
                continue
            try:
                bx, by = float(box.x), float(box.y)
                bw, bh = float(box.width), float(box.height)
            except (AttributeError, TypeError, ValueError):
                continue
            cx, cy = bx + bw / 2.0, by + bh / 2.0
            if not (rx1 * width <= cx <= rx2 * width and ry1 * height <= cy <= ry2 * height):
                continue
            dot_center = (cx + dot_dx * width, cy + dot_dy * height)
            has_dot = stage_rules.has_red_dot(
                frame, dot_center, dot_sx * width, dot_sy * height,
                min_red_pixels=min_red)
            candidates.append(stage_rules.StageCandidate(
                x=bx, y=by, width=bw, height=bh, has_dot=has_dot, text=text))
        return stage_rules.StageObservation(
            on_page=on_page, candidates=tuple(candidates),
            reward_overlay=reward_overlay, frame_valid=True)

    # ---------------- ESC 菜单 / 进入页面 / 退回 ----------------

    def _open_stage_plan_esc_menu(self):
        self._ensure_foreground()
        self.log_info("按 ESC 打开菜单（阶段计划）")
        self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
        if self._wait_stage_plan_esc_menu():
            return
        for attempt in range(1, MAX_ESC_RETRIES):
            self.log_info(
                "还没识别到 ESC 菜单，再按一次 ESC（第 %d/%d 次重试）" % (
                    attempt, MAX_ESC_RETRIES - 1))
            self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
            if self._wait_stage_plan_esc_menu():
                return
        self._fail_with_evidence(
            "按 ESC 后未能识别到 ESC 菜单（未同时命中「%s」）" % "」「".join(
                ESC_MENU_MARKER_TEXTS),
            "stage_plan_esc_menu_failed")

    def _wait_stage_plan_esc_menu(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            if all(self._find_boxes(text) for text in ESC_MENU_MARKER_TEXTS):
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    def _wait_stage_plan_page(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            if self._is_stage_plan_page(self._stage_ocr_boxes()):
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(0.5)

    def _open_stage_plan_page(self):
        self._open_stage_plan_esc_menu()
        entry = self._stage_entry_text()
        box = self._wait_text_box(entry)
        if box is None:
            self._fail_with_evidence(
                "ESC 菜单里未识别到入口「%s」" % entry, "stage_plan_entry_missing")
        self.log_info("点击 ESC 菜单入口「%s」: %s" % (box.name, box))
        self._ensure_foreground()
        self.click(box, after_sleep=ESC_SETTLE_SEC)
        if not self._wait_stage_plan_page():
            self._fail_with_evidence(
                "点击「%s」后未进入阶段计划页（未识别到页面标题「%s」且不在 ESC 菜单）" % (
                    entry, entry),
                "stage_plan_page_failed")
        settle = max(0.0, self._stage_float("Stage Plan Settle Seconds", STAGE_PLAN_SETTLE_SEC))
        if settle > 0:
            self._safe_sleep(settle)
        self.log_info("已进入阶段计划页，等待卡片条稳定")

    def _leave_stage_plan_to_main_world(self):
        if not self._main_world_features():
            self.log_info("未配置 Main World Features，跳过返回主世界确认")
            return
        if self._wait_main_world(1):
            self.log_info("已确认在主世界")
            return
        for attempt in range(1, MAX_EXIT_ESCAPES + 1):
            self._ensure_foreground()
            self.log_info(
                "按 ESC 退出阶段计划页/菜单（第 %d/%d 次）" % (attempt, MAX_EXIT_ESCAPES))
            self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
            if self._wait_main_world(self._ui_timeout()):
                self.log_info("已确认回到主世界")
                return
        self._fail_with_evidence(
            "阶段计划结束后未能确认回到主世界（主世界 HUD 特征未全部命中）",
            "stage_plan_return_main_world_failed")

    # ---------------- 判定 / 领取 / 回执 ----------------

    def _wait_stage_situation(self, timeout=None):
        """轮询取帧直到两帧确认可领（返回 ("claim", candidate)）或无可领（"done"）。"""

        wait = self._stage_float("Stage Plan Wait Timeout", STAGE_PLAN_WAIT_TIMEOUT)
        wait = wait if timeout is None else timeout
        poll = max(0.0, self._stage_float("Stage Plan Poll Seconds", STAGE_PLAN_POLL_SEC))
        tolerance = self._stage_float("Stage Plan Match Tolerance", STAGE_PLAN_MATCH_TOLERANCE)
        deadline = time.time() + wait
        previous = None
        detail = "未取到有效画面"
        while True:
            self._foreground_frame()
            observation = self._stage_observation()
            if not observation.frame_valid:
                previous = None
                detail = "未取到有效画面"
            elif observation.reward_overlay:
                previous = None
                detail = "画面仍是「%s」奖励浮层" % self._stage_reward_text()
            else:
                candidate = stage_rules.stable_leftmost(previous, observation, tolerance)
                if candidate is not None:
                    return "claim", candidate
                if stage_rules.no_claimable_stable(previous, observation, tolerance):
                    return "done", None
                first, reason = stage_rules.select_leftmost(observation.candidates, tolerance)
                if reason:
                    detail = reason
                elif first is None:
                    detail = "等待连续两帧确认无可领奖励"
                else:
                    detail = "等待同一最左可领位置的两帧确认"
                previous = observation
            if time.time() >= deadline:
                return "unknown", detail
            self._safe_sleep(poll)

    def _claim_stage_rewards(self):
        max_claims = max(1, self._stage_int("Max Stage Claims", MAX_STAGE_CLAIMS))
        claimed = 0
        while True:
            status, candidate = self._wait_stage_situation()
            if status == "done":
                if claimed == 0:
                    self.log_info("阶段计划：未识别到带红点的可领奖励")
                else:
                    self.log_info("阶段计划：已处理 %d 张奖励，当前无红点可领奖励" % claimed)
                return claimed
            if status != "claim":
                self._fail_with_evidence(
                    "阶段计划：未能连续两帧确认最左可领奖励（%s），未点击" % candidate,
                    "stage_plan_state_unknown")
            if claimed >= max_claims:
                self._fail_with_evidence(
                    "阶段计划：处理达到上限 %d 张后仍有带红点可领奖励，疑似按钮未消失/列表未刷新"
                    % max_claims,
                    "stage_plan_claim_limit")
            claimed += 1
            self._claim_stage_reward(claimed, candidate)

    def _claim_stage_reward(self, index, candidate):
        self._ensure_foreground()
        self._assert_claim_journal_clear()
        if self._stage_frame() is None:
            self._fail_with_evidence("阶段计划：点击前未取到有效画面", "stage_plan_frame_missing")
        target_box = Box(candidate.x, candidate.y, max(1.0, float(candidate.width)),
                         max(1.0, float(candidate.height)), 1.0, "stage_plan_claim")
        cx, cy = stage_rules.candidate_center(candidate)
        token = self._begin_claim(
            module_id="stage_plan",
            action_id="claim_%d" % index,
            expected_page=self._stage_entry_text(),
            target_key="%s@%d,%d" % (candidate.text or "claim", round(cx), round(cy)),
            expected_effect=("点击后出现「%s」浮层或该位置领取按钮连续两帧消失"
                             % self._stage_reward_text()),
        )
        hold = max(0.0, self._stage_float("Stage Plan Claim Hold", STAGE_PLAN_CLAIM_HOLD))
        settle = max(0.0, self._stage_float("Stage Plan Settle Seconds", STAGE_PLAN_SETTLE_SEC))
        self.log_info("阶段计划：点击第 %d 张奖励领取「%s」(%.0f,%.0f)" % (
            index, candidate.text or "claim", cx, cy))
        try:
            self.click(target_box, down_time=hold, after_sleep=settle)
        except Exception:
            self._mark_claim_uncertain(token, "点击阶段奖励领取过程中抛出异常，结果未知")
            raise
        result = self._wait_stage_claim_receipt(candidate)
        if result is None:
            timeout = self._stage_float("Stage Plan Receipt Timeout", STAGE_PLAN_RECEIPT_TIMEOUT)
            self._mark_claim_uncertain(
                token,
                "点击阶段奖励领取后 %.1fs 内未确认「%s」浮层或按钮连续两帧消失" % (
                    timeout, self._stage_reward_text()))
            self._fail_with_evidence(
                "阶段计划：点击第 %d 张奖励后未识别到「%s」浮层或领取按钮连续两帧消失；不重复点击"
                % (index, self._stage_reward_text()),
                "stage_plan_receipt_unverified")
        status, detail = result
        self.log_info("阶段计划：第 %d 张奖励回执 %s（%s）" % (index, status, detail))
        self._confirm_claim(
            token, "阶段计划第 %d 张奖励回执：%s（%s）" % (index, status, detail))
        if status == "reward":
            self._close_stage_reward_overlay()

    def _wait_stage_claim_receipt(self, candidate):
        timeout = self._stage_float("Stage Plan Receipt Timeout", STAGE_PLAN_RECEIPT_TIMEOUT)
        poll = max(0.0, self._stage_float("Stage Plan Poll Seconds", STAGE_PLAN_POLL_SEC))
        tolerance = self._stage_float("Stage Plan Match Tolerance", STAGE_PLAN_MATCH_TOLERANCE)
        deadline = time.time() + timeout
        frames = []
        while True:
            self._foreground_frame()
            frames.append(self._stage_observation())
            status, detail = stage_rules.claim_receipt(candidate, frames, tolerance)
            if status:
                return status, detail
            if time.time() >= deadline:
                return None
            self._safe_sleep(poll)

    def _close_stage_reward_overlay(self):
        self._ensure_foreground()
        hint_text = self._stage_reward_close_hint()
        hints = self._find_boxes_containing(hint_text) if hint_text else []
        if hints:
            box = hints[0]
            self.log_info("关闭阶段奖励浮层：点击「%s」" % getattr(box, "name", hint_text))
            self.click(box, after_sleep=ESC_SETTLE_SEC)
        else:
            size = max(0.01, self._stage_float(
                "Stage Plan Close Blank Size", STAGE_PLAN_CLOSE_BLANK_SIZE))
            bx = self._stage_float("Stage Plan Close Blank X", STAGE_PLAN_CLOSE_BLANK_X)
            by = self._stage_float("Stage Plan Close Blank Y", STAGE_PLAN_CLOSE_BLANK_Y)
            box = self.box_of_screen(bx - size / 2, by - size / 2, width=size, height=size,
                                     name="stage_plan_reward_blank")
            self.log_info("关闭阶段奖励浮层：没识别到底部提示，点空白 %s" % box)
            self.click(box, after_sleep=ESC_SETTLE_SEC)
        if not self._wait_stage_reward_overlay_closed():
            self._fail_with_evidence(
                "阶段计划：点击后「%s」奖励浮层仍未关闭" % self._stage_reward_text(),
                "stage_plan_reward_overlay_stuck")

    def _wait_stage_reward_overlay_closed(self, timeout=None):
        wait = self._stage_float("Stage Plan Receipt Timeout", STAGE_PLAN_RECEIPT_TIMEOUT)
        deadline = time.time() + (min(wait, OVERLAY_CLOSE_TIMEOUT) if timeout is None else timeout)
        while True:
            self._foreground_frame()
            if not self._stage_observation().reward_overlay:
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(0.4)

    # ---------------- 公开入口 ----------------

    def _claim_stage_plan(self):
        """执行一次阶段计划领取；`Run Stage Plan` 关闭时不发任何输入。"""

        if not self._cfg_bool(STAGE_PLAN_GATE_KEY, False):
            self.log_info(
                "%s=False：跳过阶段计划（未实机验证 offline/planned，默认关闭）"
                % STAGE_PLAN_GATE_KEY)
            return "未启用"
        self._open_stage_plan_page()
        claimed = self._claim_stage_rewards()
        self._leave_stage_plan_to_main_world()
        if claimed:
            return "已处理 %d 张奖励" % claimed
        return "无可领取奖励"


class StagePlanDailyTask(StagePlanFlowMixin, GameTaskBase):
    """阶段计划独立调试壳（任务页隐藏；默认关闭 Run Stage Plan；offline/planned）。"""

    evidence = EvidenceLevel.PLANNED

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="阶段计划奖励",
            description="阶段计划最左奖励领取（未取证）",
            icon="gift",
            group="日常",
        )
        self.default_config.update(STAGE_PLAN_DEFAULT_CONFIG)
        self.config_description.update(STAGE_PLAN_CONFIG_DESCRIPTION)
        # 未实机取证：任务页隐藏，默认关闭；一条龙接入前需先单独手跑核对
        self.visible = False

    def run(self):
        if not is_admin():
            raise TaskDisabledException(
                "白银之城的游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        if not self._cfg_bool(STAGE_PLAN_GATE_KEY, False):
            self.log_info(
                "%s=False：跳过阶段计划（未实机验证 offline/planned，默认关闭）"
                % STAGE_PLAN_GATE_KEY)
            return
        self._assert_claim_journal_clear()
        self._attach_game()
        self._ensure_main_world("阶段计划", "stage_plan_not_main_world")
        result = self._claim_stage_plan()
        self.log_info("阶段计划完成：%s" % result)
