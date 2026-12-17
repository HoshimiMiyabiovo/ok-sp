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
"""

import re
import time

from ok import TaskDisabledException
from ok.util.process import is_admin

from tasks.game_base import DEFAULT_MAIN_WORLD_FEATURES, GameTaskBase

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


class MailClaimMixin:
    """邮箱领取子流程：主世界 → ESC 菜单 → 邮件图标 → 领取全部 → 回主世界。

    宿主类需要提供 GameTaskBase 的公共工具（前台/取帧/点击/OCR/失败取证/配置读取），
    TodoDailyTask 与 MailDailyTask 都满足。
    """

    def _claim_mail_rewards(self):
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

    def _claim_all_mails(self):
        self._foreground_frame()
        self._assert_claim_journal_clear()
        if not self._is_mail_page():
            self._fail_with_evidence(
                f"准备领取时不在邮件页（「{'」「'.join(MAIL_PAGE_MARKER_TEXTS)}」「{MAIL_TITLE_TEXT}」"
                "未全部命中）", "mail_claim_not_mail_page")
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
        self.name = "邮箱领取日常"
        self.description = (
            "主世界按 ESC → 点右上邮件图标 → 邮件页「领取全部」→ 退回主世界；"
            "不删邮件、不单封领取、不滚动列表"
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

    def run(self):
        if not is_admin():
            raise TaskDisabledException(
                "白银之城的游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        self._assert_claim_journal_clear()
        self._attach_game()
        self._ensure_main_world("邮箱领取", "mail_not_main_world")
        self._claim_mail_rewards()
        self.log_info("邮箱领取完成（「领取全部」已点，退回主世界）")
