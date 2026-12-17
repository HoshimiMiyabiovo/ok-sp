"""白银之城「待办事项」日常任务（第一版最小闭环）。

流程（页面与坐标取证自 ok_templates/esc_menu.png、ok_templates/daily_todo.png）：
主世界（HUD 特征全部命中）→ ESC → ESC 菜单点「待办事项」→ 确认进入待办事项页
（同时识别到「待办事项」「城中漫游」）→ 点「城中漫游」页签 → 逐个领取可见的「领取」奖励
（每次点击都确认「领取」数量减少）→ 按 ESC 退回并确认回到主世界
→（可选）邮箱领取：ESC → 邮件图标 →「领取全部」→ 退回主世界（见 tasks/mail.py）。

边界：
- 只处理「城中漫游」页签当前可见列表里的「领取」；不点「前往/进行中」、不滚动列表、
  不切换「历练/作战范式」页签。
- 领取后的界面还没有实机截图：用 OCR 的「领取」数量减少验证生效；验证不过就保存截图 +
  全量 OCR 并报错，不放宽口径凑成功。
- 邮箱领取默认跟着日常一起做（`Claim Mail` 默认 True），关掉就只做待办事项。
"""

import re
import time

from ok import TaskDisabledException
from ok.util.process import is_admin

from tasks.game_base import DEFAULT_MAIN_WORLD_FEATURES, GameTaskBase
from tasks.mail import CLAIM_WAIT_SEC, MAIL_ICON_X, MAIL_ICON_Y, MailClaimMixin

# 实机 ESC 菜单（ok_templates/esc_menu.png）里入口文案；待办事项页左上标题也是同一文案
ESC_MENU_ENTRY_TEXT = "待办事项"
# 待办事项页必须同时识别到这两个文案才算进入页面
TODO_PAGE_TEXTS = ("待办事项", "城中漫游")
# 第一版只做「城中漫游」页签；该文案在页面出现两次（左上副标题与页签），位置靠下的是页签
CITY_TAB_TEXT = "城中漫游"
CLAIM_TEXT = "领取"
UI_TIMEOUT = 15
ESC_SETTLE_SEC = 1.5
MAX_CLAIMS = 20


class TodoDailyTask(MailClaimMixin, GameTaskBase):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "待办事项日常"
        self.description = (
            "主世界按 ESC → 待办事项 → 城中漫游页签 → 领取可见的「领取」奖励 → 退回主世界 → "
            "邮箱领取（ESC → 邮件图标 →「领取全部」→ 退回主世界）；"
            "「前往/进行中」与其他页签暂不处理"
        )
        self.default_config.update({
            "Main World Features": DEFAULT_MAIN_WORLD_FEATURES,
            "Main World Threshold": 0.70,
            "UI Timeout": UI_TIMEOUT,
            "Max Claims": MAX_CLAIMS,
            "Claim Mail": True,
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
        self._ensure_main_world()
        self._open_todo_page()
        self._select_city_tab()
        claimed = self._claim_visible_rewards()
        self.log_info(f"待办事项领取完成，本次领取 {claimed} 项")
        self._return_to_main_world()
        if self._cfg_bool("Claim Mail", True):
            self.log_info("继续邮箱领取：ESC → 右上邮件图标 →「领取全部」")
            self._claim_mail_rewards()
            self.log_info("邮箱领取完成")
        else:
            self.log_info("Claim Mail 已关闭，跳过邮箱领取")

    # ---------------- 主世界起点/收尾 ----------------

    def _is_main_world(self):
        features = self._main_world_features()
        if not features:
            return True
        threshold = self._cfg_float("Main World Threshold", 0.70)
        return all(self.find_one(name, threshold=threshold) for name in features)

    def _wait_main_world(self, timeout):
        deadline = time.time() + timeout
        while True:
            self._foreground_frame()
            if self._is_main_world():
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    def _ensure_main_world(self):
        features = self._main_world_features()
        if not features:
            self.log_info("未配置 Main World Features，跳过主世界检查")
            return
        if self._wait_main_world(self._ui_timeout()):
            self.log_info("已确认在主世界，开始待办事项日常")
            return
        self._fail_with_evidence(
            "待办事项日常必须从主世界开始，但未同时命中主世界 HUD 特征"
            f"（{', '.join(features)}）；请先回到主世界再运行", "daily_not_main_world")

    def _return_to_main_world(self):
        if not self._main_world_features():
            self.log_info("未配置 Main World Features，跳过返回主世界确认")
            return
        if self._wait_main_world(1):
            self.log_info("已确认在主世界")
            return
        for attempt in range(1, 3):
            self._ensure_foreground()
            self.log_info(f"按 ESC 返回主世界（第 {attempt}/2 次）")
            self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
            if self._wait_main_world(self._ui_timeout()):
                self.log_info("已确认回到主世界")
                return
        self._fail_with_evidence(
            "待办事项日常结束后未能确认回到主世界（主世界 HUD 特征未全部命中）",
            "daily_return_main_world_failed")

    # ---------------- 进入待办事项页 ----------------

    def _open_todo_page(self):
        self._ensure_foreground()
        self.log_info("按 ESC 打开菜单")
        self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
        box = self._wait_text_box(ESC_MENU_ENTRY_TEXT)
        if box is None:
            self._fail_with_evidence(
                f"按 ESC 后未识别到 ESC 菜单入口「{ESC_MENU_ENTRY_TEXT}」", "daily_esc_menu_failed")
        self.log_info(f"点击 ESC 菜单入口: {box.name} {box}")
        self._ensure_foreground()
        self.click(box, after_sleep=ESC_SETTLE_SEC)
        if not self._wait_todo_page():
            self._fail_with_evidence(
                f"点击「{ESC_MENU_ENTRY_TEXT}」后未进入待办事项页"
                f"（未同时识别到「{TODO_PAGE_TEXTS[0]}」「{TODO_PAGE_TEXTS[1]}」）",
                "daily_todo_page_failed")
        self.log_info("已进入待办事项页")

    def _wait_todo_page(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            if self._is_todo_page():
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    def _is_todo_page(self):
        return all(self._find_boxes(text) for text in TODO_PAGE_TEXTS)

    def _select_city_tab(self):
        boxes = self._find_boxes(CITY_TAB_TEXT)
        if not boxes:
            self._fail_with_evidence(
                f"待办事项页未识别到页签「{CITY_TAB_TEXT}」", "daily_tab_missing")
        # 同一文案出现两次（左上副标题与页签），位置靠下的是页签
        tab = max(boxes, key=lambda b: b.y)
        self.log_info(f"选择页签: {tab.name} {tab}")
        self._ensure_foreground()
        self.click(tab, after_sleep=ESC_SETTLE_SEC)
        if not self._wait_todo_page(timeout=3):
            self._fail_with_evidence(
                f"点击页签「{CITY_TAB_TEXT}」后未停在待办事项页", "daily_tab_failed")

    # ---------------- 领取奖励 ----------------

    def _claim_visible_rewards(self):
        claimed = 0
        max_claims = self._cfg_int("Max Claims", MAX_CLAIMS)
        while True:
            self._foreground_frame()
            boxes = self._find_boxes(CLAIM_TEXT)
            if not boxes:
                if claimed == 0:
                    self.log_info(f"当前列表没有可点击的「{CLAIM_TEXT}」奖励")
                return claimed
            if claimed >= max_claims:
                self._fail_with_evidence(
                    f"领取次数达到上限 {max_claims} 后仍识别到「{CLAIM_TEXT}」，疑似按钮未消失",
                    "daily_claim_limit")
            box = max(boxes, key=lambda b: b.y)
            self.log_info(f"点击领取: {box.name} {box}")
            self._ensure_foreground()
            token = self._begin_claim(
                module_id="todo_daily",
                action_id=f"claim_{claimed + 1}",
                expected_page=CITY_TAB_TEXT,
                target_key=f"{box.name}@{round(box.x)},{round(box.y)}",
                expected_effect=f"点击后「{CLAIM_TEXT}」按钮数量由 {len(boxes)} 减少",
            )
            try:
                self.click(box, after_sleep=ESC_SETTLE_SEC)
            except Exception:
                self._mark_claim_uncertain(token, "点击「领取」过程中抛出异常，结果未知")
                raise
            if not self._wait_claim_count_below(len(boxes)):
                self._mark_claim_uncertain(
                    token,
                    f"点击「{CLAIM_TEXT}」后 {self._ui_timeout()}s 内按钮数量未低于 {len(boxes)}")
                self._fail_with_evidence(
                    f"点击「{CLAIM_TEXT}」后按钮没有消失（点击前有 {len(boxes)} 个，"
                    f"等待 {self._ui_timeout()}s 数量未减少）",
                    "daily_claim_failed")
            self._confirm_claim(
                token, f"点击后「{CLAIM_TEXT}」按钮数量由 {len(boxes)} 减少")
            claimed += 1
            self.log_info(f"已领取第 {claimed} 项")

    def _wait_claim_count_below(self, before, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            if len(self._find_boxes(CLAIM_TEXT)) < before:
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    # ---------------- 通用工具 ----------------

    def _ui_timeout(self):
        return self._cfg_int("UI Timeout", UI_TIMEOUT)

    def _wait_text_box(self, text, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            boxes = self._find_boxes(text)
            if boxes:
                return boxes[0]
            if time.time() >= deadline:
                return None
            self._safe_sleep(1)

    def _find_boxes(self, text):
        return self.ocr(match=self._text_pattern(text), log=False)

    @staticmethod
    def _text_pattern(text):
        # 与启动链路一致：OCR 可能在字间带上空格，按字符拆开、字符间允许空白
        chars = [re.escape(char) for char in text if not char.isspace()]
        body = r"\s*".join(chars)
        return re.compile(r"^\s*" + body + r"\s*$")
