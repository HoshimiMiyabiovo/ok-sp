"""白银之城「侦探行令」收取：ESC → 侦探行令 →「纪事」一键收取 →「行录」一键收取 → 回主世界。

取证与流程（2026-12-19 使用者两张 1919x1079 实机截图；脱敏夹具
`ok_templates/pass_tabs_chron.png` / `pass_tabs_track.png` 只保留顶部页签条）：

- 入口：ESC 菜单里就有「侦探行令」文案（与「城中大事」「待办事项」同一菜单），按 OCR 文案点，
  不按比例猜图标；
- 页面：左上标题固定「侦探行令」，副标题随页签变（「纪事」/「行录」）；底部左侧黑色按钮
  「一键收取」、右侧金色按钮「解锁「真理的信标」」（付费解锁，**永不点击**）；
- 顶部图标行 `[Q] 奖章(行录) 书页星(纪事) 纸笔(未取证) [E]`，被选中的页签套一圈金环，
  判定见 `tasks/pass_rules.py`（阈值 0.08 + 领先 0.05，实测选中 0.22 对未选中 0.00~0.01）；
- 「纪事」页左侧是 当日记事 / 本周纪事 / 本期纪事 三个子页签，本次不切子页签；
- 顺序按使用者要求（2026-12-19）：「先到中间（纪事）→ 一键收取 → 再回来（行录）→ 一键收取」。
  当日记事的任务项要靠日常做完才可领（登录/消耗精力/盘币/施放技能），所以这一步放在
  「一条龙」最后；刚领到的任务经验会推行令等级，「行录」页的等级奖励正好接着收。

边界：
- 只点顶部两个页签和底部「一键收取」；不点「解锁「真理的信标」」、不点单条「领取」、
  不滚动列表、不切「本周/本期纪事」子页签；
- 2026-12-19 15:26 一条龙实机：纪事页点「一键收取」→ 奖励/升级动画（行录等级提升 8→9）
  → 可收项变成「已领取」、底部「一键收取」消失，但页面仍在侦探行令。因此页面判据是
  「标题『侦探行令』+（『一键收取』或常驻锚点『真理的信标』）」，收取回执除确认框/结果
  提示/「已获得」浮层外，也认「一键收取按钮消失且标题仍在」；「已领取」是任务状态标签
  （点前可能已存在），不作为收取提示；
- 每次「一键收取」都记 ActionJournal（module_id=detective_pass）；回执口径与邮箱一致：
  识别到确认框 / 结果提示 / 「已获得」浮层，或默认口径下确认仍停在侦探行令页；
  `Require Claim Confirmation` 打开时必须有回执，否则保留 pending 并失败；
- 页签以金环为准，切不到或「纪事」子页签文案与页签自相矛盾时保存截图 + 全量 OCR 后失败，
  不重复乱点。

本周经验上限（2026-12-20 新增，参考 Els00Qan/ok-sp daily.py 与 ok-spa docs/daily；
**未实机取证，offline/planned**）：
- 纪事页出现「已达本周经验上限」提示，或「本周经验上限：N/M」进度满（N==M>0）时，
  视为本周经验已封顶：不点击「一键收取」（已点则按回执确认一次并停止）、关闭侦探行令页、
  跳过「行录」等级奖励，绝不重复领取；
- 守卫开关 `Pass Weekly Cap Guard` 默认开启（只减少点击，不新增任何输入）；提示/进度文案
  可用 `Pass Weekly Cap Toast Text` / `Pass Weekly Cap Progress Text` 覆盖，命中判定按
  框内文案过滤，避免 OCR 桩任意返回框时误判。
"""

import re
import time

from ok import TaskDisabledException
from ok.util.process import is_admin

from tasks import pass_rules
from tasks.game_base import DEFAULT_MAIN_WORLD_FEATURES, GameTaskBase
from tasks.mail import CLAIM_WAIT_SEC, ESC_MENU_MARKER_TEXTS
from tasks.task_ui import apply_task_ui

# ESC 菜单入口文案（2026-12-19 截图，与「待办事项」同排）
PASS_ENTRY_TEXT = "侦探行令"
# 进入侦探行令页的判据：标题 +（「一键收取」或常驻锚点「真理的信标」），ESC 菜单只有标题没有底部按钮
PASS_PAGE_MARKERS = (PASS_ENTRY_TEXT, "一键收取")
# 底部全页收取按钮（截图 2026-12-19：「一键收取」，右侧另有「解锁「真理的信标」」）
PASS_CLAIM_TEXT = "一键收取"
# 页面常驻锚点（2026-12-19 15:26 实机：纪事页收取后「一键收取」按钮消失，页面仍停在
# 侦探行令；底部右侧「解锁「真理的信标」」是常驻付费按钮，只用于认页面、永不点击）
PASS_PAGE_ANCHOR_TEXT = "真理的信标"
# 「纪事」页的左侧子页签；三种任一命中也算在纪事页（只读，不点击）
CHRON_TAB_TEXTS = ("当日记事", "本周纪事", "本期纪事")
# 点「一键收取」后可能弹出的确认按钮
PASS_CONFIRM_TEXTS = ("确认", "确定")
# 点「一键收取」后的结果提示（包含匹配）；文案未实机取证，先覆盖常见写法。
# 注意：「已领取」是任务列表里的状态标签（实机 15:26 收取后两行都显示「已领取」，可能点前
# 就存在），不能当收取提示；收取成功的可观察变化用下方「一键收取按钮消失」判定。
PASS_NOTICE_TEXTS = ("收取成功", "领取成功", "已收取", "领取完毕",
                     "已全部收取", "没有可收取", "无可收取", "没有可领取")
# 与邮箱同一套「已获得」奖励浮层口径（2026-12-17 实机：顶部「已获得」+ 底部「点击空白区域关闭」）
PASS_REWARD_TEXT = "已获得"
PASS_REWARD_CLOSE_HINT = "点击空白区域关闭"
# 2026-12-20 新增（参考 Els00Qan/ok-sp daily.py 与 ok-spa docs/daily；本仓库尚未实机取证，
# 标记 offline/planned）：大月卡「侦探行令」本周经验达到上限时，纪事页会提示「已达本周经验
# 上限」或显示满额进度「本周经验上限：N/M」（N==M>0）。命中后不再点击「一键收取」、
# 不重复领取，直接关闭侦探行令页面并跳过「行录」等级奖励。
PASS_WEEKLY_CAP_TOAST_TEXT = "已达本周经验上限"
PASS_WEEKLY_CAP_PROGRESS_TEXT = "本周经验上限"
PASS_WEEKLY_CAP_PROGRESS_PATTERN = re.compile(r"本周经验上限[:：]?\s*(\d+)\s*[/／]\s*(\d+)")
REWARD_CLOSE_BLANK_X = 0.50
REWARD_CLOSE_BLANK_Y = 0.78
REWARD_CLOSE_BLANK_SIZE = 0.04
# 页签点击框：图标本身约 35x60（1919x1079），取略小的框避免点到相邻页签
PASS_TAB_BOX_SIZE = (0.014, 0.026)
UI_TIMEOUT = 15
ESC_SETTLE_SEC = 1.5
MAX_ESC_RETRIES = 3
MAX_EXIT_ESCAPES = 4
MAX_TAB_ATTEMPTS = 3

PASS_DEFAULT_CONFIG = {
    "Main World Features": DEFAULT_MAIN_WORLD_FEATURES,
    "Main World Threshold": 0.70,
    "UI Timeout": UI_TIMEOUT,
    "Claim Wait Seconds": CLAIM_WAIT_SEC,
    "Require Claim Confirmation": False,
    "Pass Entry Text": PASS_ENTRY_TEXT,
    "Pass Claim Text": PASS_CLAIM_TEXT,
    "Pass Chron Tab X": pass_rules.TAB_RATIO[pass_rules.CHRON][0],
    "Pass Chron Tab Y": pass_rules.TAB_RATIO[pass_rules.CHRON][1],
    "Pass Track Tab X": pass_rules.TAB_RATIO[pass_rules.TRACK][0],
    "Pass Track Tab Y": pass_rules.TAB_RATIO[pass_rules.TRACK][1],
    "Pass Tab Gold Threshold": pass_rules.GOLD_THRESHOLD,
    "Pass Weekly Cap Guard": True,
    "Pass Weekly Cap Toast Text": PASS_WEEKLY_CAP_TOAST_TEXT,
    "Pass Weekly Cap Progress Text": PASS_WEEKLY_CAP_PROGRESS_TEXT,
}

TAB_LABELS = {pass_rules.CHRON: "纪事", pass_rules.TRACK: "行录"}


class DetectivePassFlowMixin:
    """侦探行令子流程：ESC → 侦探行令 → 纪事一键收取 → 行录一键收取 → 回主世界。

    宿主类需要提供 GameTaskBase 的公共工具（ESC/取帧/点击/OCR/失败取证/账本/配置读取）；
    OneDragonTask 与 DetectivePassDailyTask 均满足。
    """

    def _claim_detective_pass(self):
        self._pass_weekly_cap_hit = False
        self._open_pass_page()
        chron = self._claim_pass_page(pass_rules.CHRON)
        if self._pass_weekly_cap_hit:
            self._close_capped_pass_page()
            return chron, False
        track = self._claim_pass_page(pass_rules.TRACK)
        self._leave_pass_page_to_main_world()
        return chron, track

    # ---------------- 本周经验上限（offline/planned 守卫） ----------------

    def _pass_weekly_cap_enabled(self):
        return self._cfg_bool("Pass Weekly Cap Guard", True)

    @staticmethod
    def _normalize_cap_text(box):
        return re.sub(r"\s+", "", str(getattr(box, "name", "") or ""))

    def _pass_weekly_cap_texts(self):
        toast = str(self.config.get("Pass Weekly Cap Toast Text") or "").strip()
        progress = str(self.config.get("Pass Weekly Cap Progress Text") or "").strip()
        return (toast or PASS_WEEKLY_CAP_TOAST_TEXT,
                progress or PASS_WEEKLY_CAP_PROGRESS_TEXT)

    def _safe_boxes_containing(self, text):
        """OCR 包含匹配；旧单测桩未实现 _find_boxes_containing 时按未命中处理。"""

        try:
            boxes = self._find_boxes_containing(text)
        except Exception as exc:
            self.log_info("本周经验上限 OCR 读取失败（按未命中处理）: %s" % exc)
            return []
        return list(boxes or [])

    def _pass_weekly_cap_visible(self):
        """当前帧是否出现本周经验上限证据：提示文案或进度满（N==M>0）。"""

        if not self._pass_weekly_cap_enabled():
            return False
        toast_text, progress_text = self._pass_weekly_cap_texts()
        toast_norm = re.sub(r"\s+", "", toast_text)
        for box in self._safe_boxes_containing(toast_text):
            text = self._normalize_cap_text(box)
            if toast_norm and toast_norm in text:
                self.log_info("识别到本周经验上限提示：%s" % text)
                return True
        progress_norm = re.sub(r"\s+", "", progress_text)
        pattern = re.compile(re.escape(progress_norm) + r"[:：]?\s*(\d+)\s*[/／]\s*(\d+)")
        for box in self._safe_boxes_containing(progress_text):
            text = self._normalize_cap_text(box)
            if not text:
                continue
            match = pattern.search(text)
            if match and int(match.group(1)) == int(match.group(2)) and int(match.group(2)) > 0:
                self.log_info("识别到本周经验进度已满：%s" % text)
                return True
        return False

    def _mark_pass_weekly_cap(self):
        self._pass_weekly_cap_hit = True

    def _close_capped_pass_page(self):
        self._mark_pass_weekly_cap()
        self.log_info(
            "大月卡「侦探行令」已达本周经验上限：关闭侦探行令页面并跳过「行录」等级奖励，不重复领取")
        self._leave_pass_page_to_main_world()

    # ---------------- ESC 菜单 → 侦探行令页 ----------------

    def _open_pass_esc_menu(self):
        self._ensure_foreground()
        self.log_info("按 ESC 打开菜单（侦探行令）")
        self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
        if self._wait_pass_esc_menu():
            return
        for attempt in range(1, MAX_ESC_RETRIES):
            self.log_info(
                f"还没识别到 ESC 菜单，再按一次 ESC（第 {attempt}/{MAX_ESC_RETRIES - 1} 次重试）")
            self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
            if self._wait_pass_esc_menu():
                return
        self._fail_with_evidence(
            f"按 ESC 后未能识别到 ESC 菜单（未同时命中「{'」「'.join(ESC_MENU_MARKER_TEXTS)}」）",
            "pass_esc_menu_failed")

    def _wait_pass_esc_menu(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            if self._is_pass_esc_menu():
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    def _is_pass_esc_menu(self):
        return all(self._find_boxes(text) for text in ESC_MENU_MARKER_TEXTS)

    def _open_pass_page(self):
        self._open_pass_esc_menu()
        entry = self._pass_entry_text()
        box = self._wait_text_box(entry)
        if box is None:
            self._fail_with_evidence(
                f"ESC 菜单里未识别到入口「{entry}」", "pass_entry_missing")
        self.log_info(f"点击 ESC 菜单入口「{box.name}」: {box}")
        self._ensure_foreground()
        self.click(box, after_sleep=ESC_SETTLE_SEC)
        if not self._wait_pass_page():
            self._fail_with_evidence(
                f"点击「{entry}」后未进入侦探行令页"
                f"（未同时识别到「{PASS_PAGE_MARKERS[0]}」「{self._pass_claim_text()}」）",
                "pass_page_failed")
        self.log_info("已进入侦探行令页")

    def _wait_pass_page(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            if self._is_pass_page():
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    def _is_pass_page(self):
        if not self._find_boxes(self._pass_entry_text()):
            return False
        if self._find_boxes(self._pass_claim_text()):
            return True
        # 2026-12-19 实机：可收项全部收完后「一键收取」按钮会消失（纪事页收取后页面
        # 仍在侦探行令，只是按钮没了）；用底部常驻的「解锁「真理的信标」」文案认页面
        # （包含匹配，只读判定，绝不点击该付费按钮）。
        return bool(self._find_boxes_containing(PASS_PAGE_ANCHOR_TEXT))

    # ---------------- 页签：纪事 / 行录 ----------------

    def _claim_pass_page(self, tab):
        label = TAB_LABELS[tab]
        self._select_pass_tab(tab)
        self.log_info(f"侦探行令：开始「{label}」页一键收取")
        return self._claim_pass_all(tab)

    def _select_pass_tab(self, tab):
        label = TAB_LABELS[tab]
        if self._wait_pass_tab(tab, timeout=1):
            self.log_info(f"侦探行令：已停在「{label}」页")
            return
        for attempt in range(1, MAX_TAB_ATTEMPTS + 1):
            box = self._pass_tab_box(tab)
            self.log_info(f"点顶部「{label}」页签（第 {attempt}/{MAX_TAB_ATTEMPTS} 次）: {box}")
            self._ensure_foreground()
            self.click(box, after_sleep=ESC_SETTLE_SEC)
            if self._wait_pass_tab(tab):
                self._verify_pass_tab_texts(tab)
                self.log_info(f"侦探行令：已切到「{label}」页（金环确认）")
                return
            self.log_info(f"点击后金环仍未落在「{label}」页签")
        self._fail_with_evidence(
            f"连续 {MAX_TAB_ATTEMPTS} 次点「{label}」页签后，金环仍不在该页签"
            f"（阈值 {self._tab_threshold():.2f}）；页签坐标/阈值可能需按实机重新校准",
            "pass_tab_failed")

    def _wait_pass_tab(self, tab, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            if self._active_pass_tab() == tab:
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    def _active_pass_tab(self):
        frame = self.frame
        if frame is None:
            return ""
        scores = pass_rules.tab_gold_scores(
            frame,
            blue_index=pass_rules.BGR_BLUE_INDEX,
            half_ratio=pass_rules.TAB_SAMPLE_HALF_RATIO,
            tab_ratio=self._pass_tab_ratio())
        return pass_rules.active_tab(scores, threshold=self._tab_threshold())

    def _verify_pass_tab_texts(self, tab):
        """金环之外再用文案交叉确认：纪事页必须有左侧子页签，行录页必须没有。"""

        found = [text for text in CHRON_TAB_TEXTS if self._find_boxes(text)]
        if tab == pass_rules.CHRON:
            if not found:
                self._fail_with_evidence(
                    f"金环指向「纪事」页，但未识别到左侧子页签"
                    f"（{'/'.join(CHRON_TAB_TEXTS)}）", "pass_chron_tab_text_missing")
            self.log_info(f"「纪事」页子页签: {'/'.join(found)}")
            return
        if found:
            self._fail_with_evidence(
                f"金环指向「行录」页，但仍识别到「纪事」子页签「{'/'.join(found)}」："
                "页签状态自相矛盾，不继续点击", "pass_tab_conflict")
        self.log_info("「行录」页：未识别到纪事子页签，页签状态自洽")

    def _pass_tab_ratio(self):
        return {
            pass_rules.CHRON: (self._cfg_float("Pass Chron Tab X", pass_rules.TAB_RATIO[pass_rules.CHRON][0]),
                               self._cfg_float("Pass Chron Tab Y", pass_rules.TAB_RATIO[pass_rules.CHRON][1])),
            pass_rules.TRACK: (self._cfg_float("Pass Track Tab X", pass_rules.TAB_RATIO[pass_rules.TRACK][0]),
                               self._cfg_float("Pass Track Tab Y", pass_rules.TAB_RATIO[pass_rules.TRACK][1])),
            pass_rules.BOOK: pass_rules.TAB_RATIO[pass_rules.BOOK],
        }

    def _pass_tab_box(self, tab):
        ratio = self._pass_tab_ratio()[tab]
        size_x, size_y = PASS_TAB_BOX_SIZE
        return self.box_of_screen(ratio[0] - size_x / 2, ratio[1] - size_y / 2,
                                  width=size_x, height=size_y, name=f"pass_tab_{tab}")

    def _tab_threshold(self):
        return self._cfg_float("Pass Tab Gold Threshold", pass_rules.GOLD_THRESHOLD)

    # ---------------- 一键收取 ----------------

    def _claim_pass_all(self, tab):
        label = TAB_LABELS[tab]
        self._foreground_frame()
        self._assert_claim_journal_clear()
        if not self._is_pass_page():
            self._fail_with_evidence(
                f"准备收取时不在侦探行令页（「{self._pass_entry_text()}」"
                f"「{self._pass_claim_text()}」未全部命中）", "pass_claim_not_page")
        text = self._pass_claim_text()
        if tab == pass_rules.CHRON and self._pass_weekly_cap_visible():
            self._mark_pass_weekly_cap()
            self.log_info(
                "大月卡「侦探行令」本周经验已达上限：不点击「%s」，关闭页面并跳过「行录」等级奖励" % text)
            return False
        boxes = self._find_boxes(text)
        if not boxes:
            self.log_info(
                f"「{text}」不在画面里：{label} 页当前没有可收取项（或按钮文案改了），跳过")
            return False
        button = max(boxes, key=lambda b: b.y)
        self.log_info(f"点击「{button.name}」({label} 页): {button}")
        self._ensure_foreground()
        token = self._begin_claim(
            module_id="detective_pass",
            action_id=f"claim_all_{tab}",
            expected_page=label,
            target_key=f"{button.name}@{round(button.x)},{round(button.y)}",
            expected_effect=(
                f"点击「{text}」后出现确认框/结果提示或「{PASS_REWARD_TEXT}」浮层"),
        )
        try:
            self.click(button, after_sleep=ESC_SETTLE_SEC)
        except Exception:
            self._mark_claim_uncertain(token, f"点击「{text}」过程中抛出异常，结果未知")
            raise
        result = self._wait_pass_claim_result()
        strict = self._cfg_bool("Require Claim Confirmation", False)
        if result == "weekly_cap":
            self.log_info(
                "「%s」已点，收取后识别到本周经验上限提示：本周经验已封顶，跳过后续重复领取" % text)
            self._confirm_claim(
                token,
                "点击后识别到「已达本周经验上限」/本周经验进度已满提示：本周经验已封顶，"
                "停止重复领取并跳过行录等级奖励")
            return True
        if result:
            self.log_info(f"「{text}」已点，收取结果标记：{result}")
            self._confirm_claim(token, f"点击后识别到收取结果标记：{result}")
        elif strict:
            self._mark_claim_uncertain(
                token,
                f"点击「{text}」后 {self._cfg_int('Claim Wait Seconds', CLAIM_WAIT_SEC)}s 内"
                "未识别到确认框/结果提示/奖励浮层")
            self._fail_with_evidence(
                f"点击「{text}」后 {self._cfg_int('Claim Wait Seconds', CLAIM_WAIT_SEC)}s 内"
                f"没识别到确认框（{'/'.join(PASS_CONFIRM_TEXTS)}）、结果提示"
                f"（{'/'.join(PASS_NOTICE_TEXTS)}）或「{PASS_REWARD_TEXT}」奖励浮层；"
                "按现场截图补对应文案，或关掉 Require Claim Confirmation",
                "pass_claim_unconfirmed")
        else:
            self.log_info(
                f"「{text}」已点，但没有识别到确认框/结果提示（「{PASS_REWARD_TEXT}」浮层也没有）："
                "按默认口径继续；要强校验请打开 Require Claim Confirmation")
        if result == "reward":
            self._close_pass_reward_overlay()
        if not self._wait_pass_page(timeout=5):
            if not result and not strict:
                self._mark_claim_uncertain(token, "默认口径未识别到结果提示，且未确认仍在侦探行令页")
            self._fail_with_evidence(
                f"点击「{text}」后不再停在侦探行令页", "pass_claim_left_page")
        if not result and not strict:
            # 当天已收完再点「一键收取」通常不弹任何结果（幂等）；默认口径以
            # 「点击后仍停在侦探行令页」作为可观察终态放行。
            self._confirm_claim(
                token,
                f"点击「{text}」后未出现结果提示，确认仍停在侦探行令页（默认口径：已收完，操作幂等）")
        return True

    def _wait_pass_claim_result(self, timeout=None):
        wait = self._cfg_float("Claim Wait Seconds", CLAIM_WAIT_SEC)
        deadline = time.time() + (wait if timeout is None else timeout)
        confirmed = False
        while True:
            self._foreground_frame()
            if self._pass_weekly_cap_visible():
                self._mark_pass_weekly_cap()
                self.log_info(
                    "「%s」后出现本周经验上限证据：停止等待并跳过「行录」等级奖励" % self._pass_claim_text())
                return "weekly_cap"
            buttons = [box for text in PASS_CONFIRM_TEXTS for box in self._find_boxes(text)]
            if buttons:
                if not confirmed:
                    button = max(buttons, key=lambda b: b.y)
                    self.log_info(f"「{self._pass_claim_text()}」后弹出确认框，点「{button.name}」")
                    self._ensure_foreground()
                    self.click(button, after_sleep=ESC_SETTLE_SEC)
                    confirmed = True
                    deadline = time.time() + wait
            else:
                notices = [box for text in PASS_NOTICE_TEXTS
                           for box in self._find_boxes_containing(text)]
                if notices:
                    self.log_info(f"识别到收取提示「{notices[0].name}」")
                    return "notice"
                rewards = self._find_boxes_containing(PASS_REWARD_TEXT)
                if rewards:
                    self.log_info(f"识别到「{PASS_REWARD_TEXT}」奖励浮层：{rewards[0].name}")
                    return "reward"
                if (not self._find_boxes(self._pass_claim_text())
                        and self._find_boxes(self._pass_entry_text())):
                    # 2026-12-19 15:26 实机：纪事页收取后出现「行录等级提升 8→9」动画，
                    # 可收项变「已领取」、底部「一键收取」消失，但页面仍是侦探行令。
                    self.log_info(
                        f"「{self._pass_claim_text()}」按钮已消失且仍在侦探行令页，"
                        "按收取成功回执")
                    return "button_gone"
                if confirmed:
                    return "confirm_dialog"
            if time.time() >= deadline:
                return None
            self._safe_sleep(0.8)

    def _close_pass_reward_overlay(self):
        self._ensure_foreground()
        hints = self._find_boxes_containing(PASS_REWARD_CLOSE_HINT)
        if hints:
            box = hints[0]
            self.log_info(f"关闭奖励浮层：点击「{box.name}」")
            self.click(box, after_sleep=ESC_SETTLE_SEC)
            return
        size = REWARD_CLOSE_BLANK_SIZE
        box = self.box_of_screen(
            REWARD_CLOSE_BLANK_X - size / 2, REWARD_CLOSE_BLANK_Y - size / 2,
            width=size, height=size, name="pass_reward_blank")
        self.log_info(f"关闭奖励浮层：没识别到底部提示，点空白 {box}")
        self.click(box, after_sleep=ESC_SETTLE_SEC)

    # ---------------- 退回主世界 ----------------

    def _leave_pass_page_to_main_world(self):
        if not self._main_world_features():
            self.log_info("未配置 Main World Features，跳过返回主世界确认")
            return
        if self._wait_main_world(1):
            self.log_info("已确认在主世界")
            return
        for attempt in range(1, MAX_EXIT_ESCAPES + 1):
            self._ensure_foreground()
            self.log_info(f"按 ESC 退出侦探行令页/菜单（第 {attempt}/{MAX_EXIT_ESCAPES} 次）")
            self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
            if self._wait_main_world(self._ui_timeout()):
                self.log_info("已确认回到主世界")
                return
        self._fail_with_evidence(
            "侦探行令收取结束后未能确认回到主世界（主世界 HUD 特征未全部命中）",
            "pass_return_main_world_failed")

    # ---------------- 配置读取 ----------------

    def _pass_entry_text(self):
        text = str(self.config.get("Pass Entry Text") or "").strip()
        return text or PASS_ENTRY_TEXT

    def _pass_claim_text(self):
        text = str(self.config.get("Pass Claim Text") or "").strip()
        return text or PASS_CLAIM_TEXT


class DetectivePassDailyTask(DetectivePassFlowMixin, GameTaskBase):
    """独立任务：主世界 → ESC → 侦探行令 → 纪事一键收取 → 行录一键收取 → 回主世界。

    类名与 `tasks/flow_modules_extra.py` 的 `DetectivePassTask`（未取证骨架）故意不同：
    框架按类名落 `configs/<类名>.json`，同名会共用同一份配置文件。
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="侦探行令收取",
            description="「纪事」「行录」各一键收取",
            icon="search",
            group="日常",
        )
        defaults = dict(PASS_DEFAULT_CONFIG)
        self.default_config.update(defaults)
        # 日常执行统一走「一条龙」的「侦探行令」开关（兼容旧 Run Detective Pass）；本类保留为子流程调试壳
        self.visible = False
        self.config_description.update({
            "Pass Entry Text": "ESC 菜单里的入口文案（默认「侦探行令」）",
            "Pass Claim Text": "侦探行令页底部全页收取按钮文案（默认「一键收取」）",
            "Pass Chron Tab X": "顶部「纪事」页签中心的 x 比例（实机 1919x1079 实测 0.4630）",
            "Pass Chron Tab Y": "顶部「纪事」页签中心的 y 比例（实测 0.0589）",
            "Pass Track Tab X": "顶部「行录」页签中心的 x 比例（实测 0.4161）",
            "Pass Track Tab Y": "顶部「行录」页签中心的 y 比例（实测 0.0589）",
            "Pass Tab Gold Threshold": (
                "判定选中页签的金环像素占比阈值（实测选中 0.22、未选中 ≤0.015，默认 0.08）"),
            "Require Claim Confirmation": (
                "「一键收取」后是否必须有回执（确认框/结果提示/「已获得」浮层）；"
                "默认关闭时以「仍停在侦探行令页」放行"),
            "Claim Wait Seconds": "「一键收取」后等待回执的秒数",
            "Pass Weekly Cap Guard": (
                "是否启用本周经验上限处理（默认开；只减少点击：识别「已达本周经验上限」/"
                "「本周经验上限：N/N」满额后关闭页面并跳过行录等级奖励，不重复领取）"),
            "Pass Weekly Cap Toast Text": "本周经验上限提示文案（默认「已达本周经验上限」，未实机取证）",
            "Pass Weekly Cap Progress Text": "本周经验进度行前缀（默认「本周经验上限」）",
        })

    def run(self):
        if not is_admin():
            raise TaskDisabledException(
                "白银之城的游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        self._assert_claim_journal_clear()
        self._attach_game()
        self._ensure_main_world("侦探行令收取", "pass_not_main_world")
        chron, track = self._claim_detective_pass()
        self.log_info(
            f"侦探行令收取完成（纪事 {'已点一键收取' if chron else '无可收取项'} / "
            f"行录 {'已点一键收取' if track else '无可收取项'}）；不点「解锁「真理的信标」」")
