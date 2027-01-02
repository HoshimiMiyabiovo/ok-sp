"""白银之城「邮箱领取」：ESC 菜单 → 邮件图标 → 「领取全部」→ 退回主世界。

页面取证（2026-12-17 使用者实机截图，入库前已涂掉 UID/延迟、头像/昵称）：
- `esc_menu.png` / `esc_menu_mail.png`：ESC 菜单右上图标行（相机 / 邮件 / 箱子 / 齿轮 / 电源）。
  两份独立实机截图（1919x1079）里信封图标外框完全一致：x=1395..1446、y=302..341，
  中心 (1420.5, 321.5) → 屏幕比例 (0.7402, 0.2980)，框内金色像素占比 0.312 / 0.319。
  图标行是固定 HUD，但图标底色是会变的 3D 场景，模板匹配不稳；OCR 也读不出图标文字
  （实机识别成 `K`），所以这里按**比例点**定位，再用「邮件页 OCR 文案」验证点中了。
- `daily_mail.png`：邮件页。左上「邮件」标题（OCR 框 (98,48) 64x35）、右上「邮件数：11/1000」、
  左侧邮件列表、左下「删除已读」(102,966) 与「领取全部」(330,966)、右下「领取」(1659,968)
  单封领取，右侧「邮件附件」。

流程（每一步 OCR 确认）：主世界 → ESC → 确认 ESC 菜单（「城中大事」「待办事项」都命中）→
点右上邮件图标 → 确认邮件页（「领取全部」「删除已读」都命中）→ 点「领取全部」→（若弹出
「确认/确定」框就点掉）→ 实机 2026-12-17：弹出「已获得」奖励浮层（顶部「已获得」、中间
奖励图标与数量、底部「点击空白区域关闭」），点底部提示处关掉浮层回到邮件页 → 按 ESC 退回主世界。

边界：只做「领取全部」；不删邮件、不单封「领取」、不滚动列表、不点邮件正文。
「领取全部」后的「已获得」浮层来自 2026-12-17 实机（ok_templates/daily_mail_reward.png）：
识别到「已获得」记 `reward` 并点提示处关掉浮层。仍识别不到结果时按原口径：默认只记日志继续；
把 `Require Claim Confirmation` 打开就改成必须识别到确认框/结果提示，否则失败取证。

多状态增强（2026-12-20 初版，参考 ok-spa docs/daily 的「邮件一键领取」口径；2026-12-30 实机灰置态
取证，脱敏失败截图入库 `ok_templates/daily_mail_gray.png`）：
- 亮起（可领取）/ 灰置（已领完）/ 未知三态由按钮底色采样区明度占比判定
  （亮起来自 2026-12-17 夹具 daily_mail.png 实测 V>=140 占比 0.807；灰置来自 2026-12-30 夹具
  daily_mail_gray.png 实测占比 0.000、采样区最大 V=119；阈值 0.55/0.25 为实测落点，不改来凑结果）；
- **灰置前置判定始终生效**（不依赖 `Verify Mail Button State`）：点击前连续两帧稳定灰置就按
  「已领完」跳过——不点击、不写 ActionJournal，严格回执模式也不会误报 `mail_claim_unconfirmed`；
- 开启 `Verify Mail Button State` 或 `Require Claim Confirmation` 时：只有连续两帧同为亮起且位置稳定
  才写入 ActionJournal 并点击；未知/闪烁/位置漂移/矛盾一律不点击，截图 + 全量 OCR 后如实失败；
- 两个开关都关闭（默认）时：亮起或未知/闪烁沿用原来的默认点击口径（幂等放行/严格回执口径不变）；
- 原有「已获得」浮层关闭与「点击后仍停在邮件页」的幂等口径保持不变。
"""

import re
import time

import cv2

from ok import TaskDisabledException
from ok.util.process import is_admin

from tasks.game_base import DEFAULT_MAIN_WORLD_FEATURES, GameTaskBase
from tasks.task_ui import apply_task_ui

# ESC 菜单必须同时命中（ok_templates/esc_menu.png / esc_menu_mail.png 实测 OCR 框）
ESC_MENU_MARKER_TEXTS = ("城中大事", "待办事项")
# 邮件页必须同时命中
MAIL_PAGE_MARKER_TEXTS = ("领取全部", "删除已读")
# 邮件页左上标题（exact 匹配，不会命中「邮件附件」「邮件数」）
MAIL_TITLE_TEXT = "邮件"
CLAIM_ALL_TEXT = "领取全部"
# 点完「领取全部」可能弹出的确认按钮
CLAIM_CONFIRM_TEXTS = ("确认", "确定")
# 点完「领取全部」可能出现的提示（包含匹配）：实机未取证，先覆盖常见文案
CLAIM_NOTICE_TEXTS = ("领取成功", "已领取", "领取完毕", "附件已领取", "已全部领取", "没有可领取",
                      "无可领取")
# 2026-12-17 实机：点「领取全部」后弹出「已获得」奖励浮层（顶部标题「已获得」、中间奖励图标
# 与数量、底部「点击空白区域关闭」）；点空白关掉后回到邮件页。包含匹配（OCR 可能带空格）。
CLAIM_REWARD_TEXT = "已获得"
CLAIM_REWARD_CLOSE_HINT = "点击空白区域关闭"
# 关浮层的兜底空白点：奖励图标在 y≈0.49~0.61、底部提示在 y≈0.92，取中间空白 (0.5, 0.78)
REWARD_CLOSE_BLANK_X = 0.50
REWARD_CLOSE_BLANK_Y = 0.78
REWARD_CLOSE_BLANK_SIZE = 0.04
# ---- 「领取全部」多状态识别（亮起 2026-12-17 夹具、灰置 2026-12-30 夹具均已实机取证）----
MAIL_BUTTON_STATE_LIT = "lit"
MAIL_BUTTON_STATE_GRAY = "gray"
MAIL_BUTTON_STATE_UNKNOWN = "unknown"
# OCR 只框住文字（daily_mail.png 实测约 98x34），按钮底色框比文字框左右各宽约 0.75w、
# 上下各高约 0.42h（按钮本身约 x=257..500, y=955..1010）。
MAIL_BUTTON_SAMPLE_EXPAND_X = 0.75
MAIL_BUTTON_SAMPLE_EXPAND_Y = 0.42
MAIL_BUTTON_BRIGHT_VALUE = 140
MAIL_BUTTON_LIT_MIN_RATIO = 0.55
MAIL_BUTTON_GRAY_MAX_RATIO = 0.25
MAIL_BUTTON_STABLE_TOLERANCE = 12.0
MAIL_STATE_VERIFY_TIMEOUT = 2.0
MAIL_STATE_POLL_SEC = 0.25
# 邮件图标比例中心：两份 1919x1079 实机截图上信封图标中心 (1420.5, 321.5)
MAIL_ICON_X = 0.7402
MAIL_ICON_Y = 0.2980
# 图标外框 51x39 → 取略小的点击框，避免点到旁边的箱子/相机
MAIL_ICON_SIZE = (0.020, 0.030)
UI_TIMEOUT = 15
ESC_SETTLE_SEC = 1.5
CLAIM_WAIT_SEC = 6
MAX_MAIL_ATTEMPTS = 2
MAX_ESC_RETRIES = 3
MAX_EXIT_ESCAPES = 4


def mail_button_sample_box(frame, box, expand_x=MAIL_BUTTON_SAMPLE_EXPAND_X,
                           expand_y=MAIL_BUTTON_SAMPLE_EXPAND_Y):
    """由 OCR 文字框外扩出按钮底色采样区 (x1, y1, x2, y2)，帧/框无效返回 None。"""

    if frame is None or getattr(frame, "ndim", 0) < 3 or box is None:
        return None
    height, width = frame.shape[:2]
    if height <= 0 or width <= 0:
        return None
    try:
        bx, by = float(box.x), float(box.y)
        bw, bh = float(box.width), float(box.height)
    except (AttributeError, TypeError, ValueError):
        return None
    if not (bw > 0 and bh > 0):
        return None
    cx, cy = bx + bw / 2.0, by + bh / 2.0
    half_w = bw * (0.5 + max(0.0, float(expand_x)))
    half_h = bh * (0.5 + max(0.0, float(expand_y)))
    x1 = max(0, int(round(cx - half_w)))
    y1 = max(0, int(round(cy - half_h)))
    x2 = min(width, int(round(cx + half_w)))
    y2 = min(height, int(round(cy + half_h)))
    if x2 <= x1 or y2 <= y1:
        return None
    return x1, y1, x2, y2


def mail_button_bright_ratio(frame, box, bright_value=MAIL_BUTTON_BRIGHT_VALUE,
                             expand_x=MAIL_BUTTON_SAMPLE_EXPAND_X,
                             expand_y=MAIL_BUTTON_SAMPLE_EXPAND_Y):
    """按钮底色采样区里 HSV 明度 V >= bright_value 的像素占比；帧/框无效返回 None。"""

    region = mail_button_sample_box(frame, box, expand_x=expand_x, expand_y=expand_y)
    if region is None:
        return None
    x1, y1, x2, y2 = region
    patch = frame[y1:y2, x1:x2]
    if patch.size == 0 or getattr(patch, "ndim", 0) < 3:
        return None
    try:
        hsv = cv2.cvtColor(patch[:, :, :3], cv2.COLOR_BGR2HSV)
    except cv2.error:
        return None
    value = hsv[:, :, 2]
    if value.size == 0:
        return None
    return float((value >= float(bright_value)).mean())


def classify_mail_button_frame(frame, box, bright_value=MAIL_BUTTON_BRIGHT_VALUE,
                               lit_min_ratio=MAIL_BUTTON_LIT_MIN_RATIO,
                               gray_max_ratio=MAIL_BUTTON_GRAY_MAX_RATIO):
    """单帧分类「领取全部」按钮：lit（亮起）/ gray（灰置已领完）/ unknown。"""

    ratio = mail_button_bright_ratio(frame, box, bright_value=bright_value)
    if ratio is None:
        return MAIL_BUTTON_STATE_UNKNOWN
    if ratio >= float(lit_min_ratio):
        return MAIL_BUTTON_STATE_LIT
    if ratio <= float(gray_max_ratio):
        return MAIL_BUTTON_STATE_GRAY
    return MAIL_BUTTON_STATE_UNKNOWN


def stable_mail_button_state(first, second, tolerance=MAIL_BUTTON_STABLE_TOLERANCE):
    """两帧稳定判定：first/second 为 (state, cx, cy)，返回 (state, detail)。

    必须两帧都是 lit 或都是 gray、位置差不超过 tolerance 像素才采信；
    缺帧、状态不同、位置漂移或任一帧 unknown 一律 unknown（不猜）。
    """

    if first is None or second is None:
        return MAIL_BUTTON_STATE_UNKNOWN, "缺少两帧按钮观测"
    state1, x1, y1 = first
    state2, x2, y2 = second
    if state1 not in (MAIL_BUTTON_STATE_LIT, MAIL_BUTTON_STATE_GRAY):
        return MAIL_BUTTON_STATE_UNKNOWN, "第一帧按钮状态未知"
    if state1 != state2:
        return MAIL_BUTTON_STATE_UNKNOWN, "两帧按钮状态不一致"
    if None in (x1, y1, x2, y2):
        return MAIL_BUTTON_STATE_UNKNOWN, "按钮位置缺失"
    if (abs(float(x1) - float(x2)) > float(tolerance)
            or abs(float(y1) - float(y2)) > float(tolerance)):
        return MAIL_BUTTON_STATE_UNKNOWN, "两帧按钮位置漂移"
    return state1, ""


MAIL_STATE_DEFAULTS = {
    "Verify Mail Button State": False,
    "Mail Button Bright Value": MAIL_BUTTON_BRIGHT_VALUE,
    "Mail Button Lit Min Ratio": MAIL_BUTTON_LIT_MIN_RATIO,
    "Mail Button Gray Max Ratio": MAIL_BUTTON_GRAY_MAX_RATIO,
    "Mail Button Stable Tolerance": MAIL_BUTTON_STABLE_TOLERANCE,
    "Mail State Verify Timeout": MAIL_STATE_VERIFY_TIMEOUT,
    "Mail State Poll Seconds": MAIL_STATE_POLL_SEC,
}

MAIL_STATE_CONFIG_DESCRIPTION = {
    "Verify Mail Button State": (
        "是否启用「领取全部」亮起/未知门控（默认关闭；灰置前置判定始终生效：两帧稳定灰置按已领完跳过。"
        "开启后或严格回执模式下只有两帧稳定亮起才点击，未知/闪烁不点击并失败取证）"),
    "Mail Button Bright Value": (
        "按钮底色亮起判定的 HSV V 阈值（默认 140；亮起夹具占比 0.807、2026-12-30 灰置夹具最大 V=119）"),
    "Mail Button Lit Min Ratio": (
        "按钮底色采样区 V>=阈值 占比 >= 此值判亮起（默认 0.55，亮起夹具实测 0.807）"),
    "Mail Button Gray Max Ratio": (
        "采样区亮像素占比 <= 此值判灰置已领完（默认 0.25，2026-12-30 灰置夹具实测 0.000）"),
    "Mail Button Stable Tolerance": "两帧按钮中心允许的最大像素偏移（默认 12px）",
    "Mail State Verify Timeout": "等待两帧稳定按钮状态的秒数（默认 2s）",
    "Mail State Poll Seconds": "两帧按钮状态轮询间隔秒数（默认 0.25s）",
}


class MailClaimMixin:
    """邮箱领取子流程：主世界 → ESC 菜单 → 邮件图标 → 领取全部 → 回主世界。

    宿主类需要提供 GameTaskBase 的公共工具（前台/取帧/点击/OCR/失败取证/配置读取），
    OneDragonTask、TodoDailyTask 与 MailDailyTask 均满足。
    """

    def _claim_mail_rewards(self):
        self._mail_claim_outcome = ""
        self._open_esc_menu()
        self._open_mail_page()
        self._claim_all_mails()
        self._leave_mail_page_to_main_world()

    # ---------------- ESC 菜单 ----------------

    def _open_esc_menu(self):
        self._ensure_foreground()
        self.log_info("按 ESC 打开菜单（邮箱领取）")
        self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
        if self._wait_esc_menu():
            return
        for attempt in range(1, MAX_ESC_RETRIES):
            self.log_info(f"还没识别到 ESC 菜单，再按一次 ESC（第 {attempt}/{MAX_ESC_RETRIES - 1} 次重试）")
            self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
            if self._wait_esc_menu():
                return
        self._fail_with_evidence(
            f"按 ESC 后未能识别到 ESC 菜单（未同时命中「{'」「'.join(ESC_MENU_MARKER_TEXTS)}」）",
            "mail_esc_menu_failed")

    def _wait_esc_menu(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            if self._is_esc_menu():
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    def _is_esc_menu(self):
        return all(self._mail_boxes(text) for text in ESC_MENU_MARKER_TEXTS)

    # ---------------- 邮件图标 → 邮件页 ----------------

    def _open_mail_page(self):
        for attempt in range(1, MAX_MAIL_ATTEMPTS + 1):
            self._click_mail_icon(attempt)
            if self._wait_mail_page():
                self.log_info("已进入邮件页")
                return
            self.log_info(f"点邮件图标后未进入邮件页（第 {attempt}/{MAX_MAIL_ATTEMPTS} 次）")
            if attempt < MAX_MAIL_ATTEMPTS:
                self._reopen_esc_menu()
        self._fail_with_evidence(
            f"连续 {MAX_MAIL_ATTEMPTS} 次点邮件图标都没有进入邮件页"
            f"（未同时命中「{'」「'.join(MAIL_PAGE_MARKER_TEXTS)}」）",
            "mail_page_failed")

    def _click_mail_icon(self, attempt=1):
        box = self._mail_icon_box()
        self.log_info(f"点击 ESC 菜单右上邮件图标（第 {attempt} 次）: {box}")
        self._ensure_foreground()
        self.click(box, after_sleep=ESC_SETTLE_SEC)

    def _mail_icon_box(self):
        x = self._cfg_float("Mail Icon X", MAIL_ICON_X)
        y = self._cfg_float("Mail Icon Y", MAIL_ICON_Y)
        size_x, size_y = MAIL_ICON_SIZE
        return self.box_of_screen(x - size_x / 2, y - size_y / 2, width=size_x, height=size_y,
                                  name="esc_menu_mail_icon")

    def _reopen_esc_menu(self):
        # 点偏了可能进了别的页面：先连按 ESC 回到 ESC 菜单，再重试点图标
        self._ensure_foreground()
        for _ in range(MAX_ESC_RETRIES):
            self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
            if self._wait_esc_menu(timeout=5):
                return
        self._fail_with_evidence(
            "点邮件图标后既没进邮件页，也没能回到 ESC 菜单", "mail_esc_menu_retry_failed")

    def _wait_mail_page(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            if self._is_mail_page():
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    def _is_mail_page(self):
        return (all(self._mail_boxes(text) for text in MAIL_PAGE_MARKER_TEXTS)
                and bool(self._mail_boxes(MAIL_TITLE_TEXT)))

    # ---------------- 领取全部 ----------------

    def _mail_safe_frame(self):
        """取当前帧；测试桩没有 executor.frame 时返回 None（仅严格状态路径使用）。"""

        try:
            return self.frame
        except AttributeError:
            return None

    def _observe_mail_button_state(self):
        """连续取帧识别「领取全部」亮起/灰置/未知，要求两帧同状态且位置稳定。

        返回 (state, box, detail)；超时未稳定返回 unknown + 最后一次观测到的 box。
        本方法只读，不写 ActionJournal、不点击。
        """

        timeout = max(0.0, self._cfg_float("Mail State Verify Timeout", MAIL_STATE_VERIFY_TIMEOUT))
        poll = max(0.0, self._cfg_float("Mail State Poll Seconds", MAIL_STATE_POLL_SEC))
        tolerance = self._cfg_float("Mail Button Stable Tolerance", MAIL_BUTTON_STABLE_TOLERANCE)
        bright_value = self._cfg_float("Mail Button Bright Value", MAIL_BUTTON_BRIGHT_VALUE)
        lit_min = self._cfg_float("Mail Button Lit Min Ratio", MAIL_BUTTON_LIT_MIN_RATIO)
        gray_max = self._cfg_float("Mail Button Gray Max Ratio", MAIL_BUTTON_GRAY_MAX_RATIO)
        deadline = time.time() + timeout
        observations = []
        last_box = None
        detail = "仅一帧观测"
        while True:
            self._foreground_frame()
            frame = self._mail_safe_frame()
            boxes = self._mail_boxes(CLAIM_ALL_TEXT)
            box = max(boxes, key=lambda b: b.y) if boxes else None
            if box is None:
                observations.append((MAIL_BUTTON_STATE_UNKNOWN, None, None))
            else:
                last_box = box
                state = classify_mail_button_frame(
                    frame, box, bright_value=bright_value,
                    lit_min_ratio=lit_min, gray_max_ratio=gray_max)
                cx = float(box.x) + float(box.width) / 2.0
                cy = float(box.y) + float(box.height) / 2.0
                observations.append((state, cx, cy))
            if len(observations) >= 2:
                state, detail = stable_mail_button_state(
                    observations[-2], observations[-1], tolerance=tolerance)
                if state in (MAIL_BUTTON_STATE_LIT, MAIL_BUTTON_STATE_GRAY):
                    return state, last_box, detail
            if time.time() >= deadline:
                if len(observations) >= 2:
                    state, detail = stable_mail_button_state(
                        observations[-2], observations[-1], tolerance=tolerance)
                    if state in (MAIL_BUTTON_STATE_LIT, MAIL_BUTTON_STATE_GRAY):
                        return state, last_box, detail
                self.log_info(
                    "「%s」按钮状态未能在 %.1fs 内两帧稳定（%s）" % (
                        CLAIM_ALL_TEXT, timeout, detail))
                return MAIL_BUTTON_STATE_UNKNOWN, last_box, detail
            self._safe_sleep(poll)

    def _claim_all_mails(self):
        self._foreground_frame()
        self._assert_claim_journal_clear()
        if not self._is_mail_page():
            self._fail_with_evidence(
                f"准备领取时不在邮件页（「{'」「'.join(MAIL_PAGE_MARKER_TEXTS)}」「{MAIL_TITLE_TEXT}」"
                "未全部命中）", "mail_claim_not_mail_page")
        verify_state = self._cfg_bool("Verify Mail Button State", False)
        strict_confirm = self._cfg_bool("Require Claim Confirmation", False)
        # 2026-12-30 实机：灰置态取证后，灰置前置判定不再只挂在 Verify Mail Button State 后面。
        # 连续两帧稳定灰置 = 已领完：不点击、不写 ActionJournal（严格回执模式也不再误报 mail_claim_unconfirmed）。
        state, box, detail = self._observe_mail_button_state()
        if state == MAIL_BUTTON_STATE_GRAY:
            self._mail_claim_outcome = "gray"
            self.log_info(
                "邮件「%s」按钮灰置（已领完，两帧稳定）：不点击、不写账本，按幂等口径跳过" % CLAIM_ALL_TEXT)
            return
        if verify_state or strict_confirm:
            if state != MAIL_BUTTON_STATE_LIT or box is None:
                self._fail_with_evidence(
                    "邮件页「%s」按钮状态无法确认（需亮起且两帧稳定；%s），未点击" % (
                        CLAIM_ALL_TEXT, detail or "unknown"),
                    "mail_button_state_unknown")
            boxes = [box]
        else:
            # 默认口径（Verify/Require 都关）：非灰置沿用旧点击路径，仍然由点击后的幂等/回执口径兜底
            boxes = self._mail_boxes(CLAIM_ALL_TEXT)
        button = max(boxes, key=lambda b: b.y)
        self.log_info(f"点击「{CLAIM_ALL_TEXT}」: {button.name} {button}")
        self._ensure_foreground()
        token = self._begin_claim(
            module_id="mail_daily",
            action_id="claim_all",
            expected_page=MAIL_TITLE_TEXT,
            target_key=f"{button.name}@{round(button.x)},{round(button.y)}",
            expected_effect=(
                f"点击「{CLAIM_ALL_TEXT}」后出现确认框/结果提示或「{CLAIM_REWARD_TEXT}」浮层"),
        )
        try:
            self.click(button, after_sleep=ESC_SETTLE_SEC)
        except Exception:
            self._mark_claim_uncertain(token, f"点击「{CLAIM_ALL_TEXT}」过程中抛出异常，结果未知")
            raise
        result = self._wait_claim_result()
        if result:
            self._mail_claim_outcome = "claimed"
            self.log_info(f"「{CLAIM_ALL_TEXT}」已点，领取结果标记：{result}")
            self._confirm_claim(token, f"点击后识别到领取结果标记：{result}")
        elif self._cfg_bool("Require Claim Confirmation", False):
            self._mark_claim_uncertain(
                token,
                f"点击「{CLAIM_ALL_TEXT}」后 {self._cfg_int('Claim Wait Seconds', CLAIM_WAIT_SEC)}s 内"
                "未识别到确认框/结果提示/奖励浮层")
            self._fail_with_evidence(
                f"点击「{CLAIM_ALL_TEXT}」后 {self._cfg_int('Claim Wait Seconds', CLAIM_WAIT_SEC)}s 内"
                f"没识别到确认框（{'/'.join(CLAIM_CONFIRM_TEXTS)}）、结果提示"
                f"（{'/'.join(CLAIM_NOTICE_TEXTS)}）或「{CLAIM_REWARD_TEXT}」奖励浮层；"
                "按现场截图补对应文案，或关掉 Require Claim Confirmation", "mail_claim_unconfirmed")
        else:
            self._mail_claim_outcome = "claimed"
            self.log_info(
                f"「{CLAIM_ALL_TEXT}」已点，但没有识别到确认框/结果提示（「{CLAIM_REWARD_TEXT}」"
                "浮层也没有）：按默认口径继续；要强校验请打开 Require Claim Confirmation")
        if result == "reward":
            self._close_reward_overlay()
        if not self._wait_mail_page(timeout=5):
            if not result and not self._cfg_bool("Require Claim Confirmation", False):
                self._mark_claim_uncertain(token, "默认口径未识别到结果提示，且未确认仍在邮件页")
            self._fail_with_evidence(
                f"点击「{CLAIM_ALL_TEXT}」后不再停在邮件页", "mail_claim_left_page")
        if not result and not self._cfg_bool("Require Claim Confirmation", False):
            # 2026-12-17 实机：当天已领完再点「领取全部」不会弹任何结果（领取全部幂等）。
            # 为了不把每天正常无邮件的情况锁死，默认口径以「点击后确认仍停在邮件页」作为
            # 可观察终态放行；需要严格「必须有回执才清除」时打开 Require Claim Confirmation。
            self._confirm_claim(
                token,
                f"点击「{CLAIM_ALL_TEXT}」后未出现结果提示，确认仍停在邮件页（默认口径：已领完/空邮件，操作幂等）")

    def _close_reward_overlay(self):
        """关掉「领取全部」后的「已获得」奖励浮层：点底部「点击空白区域关闭」提示处。"""
        self._ensure_foreground()
        hints = self._mail_boxes_containing(CLAIM_REWARD_CLOSE_HINT)
        if hints:
            box = hints[0]
            self.log_info(f"关闭奖励浮层：点击「{box.name}」")
            self.click(box, after_sleep=ESC_SETTLE_SEC)
            return
        # 没识别到底部提示（OCR 漏字等）：按实机比例点浮层中部空白
        size = REWARD_CLOSE_BLANK_SIZE
        box = self.box_of_screen(
            REWARD_CLOSE_BLANK_X - size / 2, REWARD_CLOSE_BLANK_Y - size / 2,
            width=size, height=size, name="mail_reward_blank")
        self.log_info(f"关闭奖励浮层：没识别到底部提示，点空白 {box}")
        self.click(box, after_sleep=ESC_SETTLE_SEC)

    def _wait_claim_result(self, timeout=None):
        wait = self._cfg_float("Claim Wait Seconds", CLAIM_WAIT_SEC)
        deadline = time.time() + (wait if timeout is None else timeout)
        confirmed = False
        while True:
            self._foreground_frame()
            buttons = [box for text in CLAIM_CONFIRM_TEXTS for box in self._mail_boxes(text)]
            if buttons:
                if not confirmed:
                    button = max(buttons, key=lambda b: b.y)
                    self.log_info(f"「{CLAIM_ALL_TEXT}」后弹出确认框，点「{button.name}」")
                    self._ensure_foreground()
                    self.click(button, after_sleep=ESC_SETTLE_SEC)
                    confirmed = True
                    deadline = time.time() + wait
            else:
                notices = [box for text in CLAIM_NOTICE_TEXTS
                           for box in self._mail_boxes_containing(text)]
                if notices:
                    self.log_info(f"识别到领取提示「{notices[0].name}」")
                    return "notice"
                rewards = self._mail_boxes_containing(CLAIM_REWARD_TEXT)
                if rewards:
                    self.log_info(f"识别到「{CLAIM_REWARD_TEXT}」奖励浮层：{rewards[0].name}")
                    return "reward"
                if confirmed:
                    return "confirm_dialog"
            if time.time() >= deadline:
                return None
            self._safe_sleep(0.8)

    # ---------------- 退回主世界 ----------------

    def _leave_mail_page_to_main_world(self):
        if not self._main_world_features():
            self.log_info("未配置 Main World Features，跳过返回主世界确认")
            return
        if self._wait_main_world(1):
            self.log_info("已确认在主世界")
            return
        for attempt in range(1, MAX_EXIT_ESCAPES + 1):
            self._ensure_foreground()
            self.log_info(f"按 ESC 退出邮件页/菜单（第 {attempt}/{MAX_EXIT_ESCAPES} 次）")
            self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
            if self._wait_main_world(self._ui_timeout()):
                self.log_info("已确认回到主世界")
                return
        self._fail_with_evidence(
            "邮箱领取结束后未能确认回到主世界（主世界 HUD 特征未全部命中）",
            "mail_return_main_world_failed")

    # ---------------- 通用工具 ----------------

    def _ui_timeout(self):
        return self._cfg_int("UI Timeout", UI_TIMEOUT)

    def _mail_boxes(self, text):
        return self.ocr(match=self._mail_text_pattern(text), log=False)

    def _mail_boxes_containing(self, text):
        return self.ocr(match=re.compile(re.escape(text)), log=False)

    @staticmethod
    def _mail_text_pattern(text):
        # 与待办事项日常一致：OCR 可能在字间带上空格，按字符拆开、字符间允许空白
        chars = [re.escape(char) for char in text if not char.isspace()]
        body = r"\s*".join(chars)
        return re.compile(r"^\s*" + body + r"\s*$")


class MailDailyTask(MailClaimMixin, GameTaskBase):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="邮箱领取日常",
            description="邮箱「领取全部」后退回主世界",
            icon="mail",
            group="日常",
        )
        self.default_config.update({
            "Main World Features": DEFAULT_MAIN_WORLD_FEATURES,
            "Main World Threshold": 0.70,
            "UI Timeout": UI_TIMEOUT,
            "Claim Wait Seconds": CLAIM_WAIT_SEC,
            "Require Claim Confirmation": False,
            "Mail Icon X": MAIL_ICON_X,
            "Mail Icon Y": MAIL_ICON_Y,
        })
        # 亮起/未知门控默认关闭（保持旧默认接口兼容）；灰置前置判定在 _claim_all_mails 中始终生效
        self.default_config.update(MAIL_STATE_DEFAULTS)
        self.config_description.update(MAIL_STATE_CONFIG_DESCRIPTION)
        # 日常执行统一走「一条龙」的「邮箱领取」开关（兼容旧 Claim Mail）；本类保留为子流程调试壳
        self.visible = False

    def run(self):
        if not is_admin():
            raise TaskDisabledException(
                "白银之城的游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        self._assert_claim_journal_clear()
        self._attach_game()
        self._ensure_main_world("邮箱领取", "mail_not_main_world")
        self._claim_mail_rewards()
        self.log_info("邮箱领取完成（「领取全部」已点，退回主世界）")
