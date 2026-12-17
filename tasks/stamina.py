"""白银之城「清体力」任务：打开「实战锻炼」历练副本。

页面取证（2026-12-16 实机试跑截图，UID/延迟已按既有口径涂黑，见 ok_templates/）：
- daily_training_goal.png：ESC 待办事项 → 点「历练」页签后的落点（默认选中「培养目标」，左侧是四个分类）
- daily_training.png：点左侧「日常筹备」后的关卡卡片页（实战锻炼/动机分析/资金筹集，各带「前往」）
- daily_training_map.png：点关卡「前往」后的地图详情页（「消耗精力」「快速移动」）
- daily_training_open_prompt.png：快速移动后回到主世界传送点，走到沙漏边缘出现「F 开启历练」提示
- daily_training_dialog.png：按 F 弹出的「实战锻炼」详情页（一阶~六阶、「消耗」「进入历练」）
- daily_training_combat.png：点「进入历练」后的副本内 HUD（顶部倒计时 +「击败所有敌人：0/10」）

流程（每一步 OCR 确认）：
主世界 → ESC → 待办事项 → 「历练」页签 → 左侧「日常筹备」→ 实战锻炼的「前往」
→（地图详情页 →「快速移动」）→ 主世界传送点 → 小步往前走直到识别到「开启历练」→ 按 F
→ 确认「实战锻炼」详情页 → 点「进入历练」→ 确认副本内 HUD（「击败所有敌人」）。

边界：只负责「开启副本」。进入副本后任务到此结束——战斗/结算/「再来一次」循环与主动离开副本
都还没有自动化（未取证不猜）；接自动战斗后再续。
"""

import re
import time

from ok import TaskDisabledException
from ok.util.process import is_admin

from tasks.game_base import DEFAULT_MAIN_WORLD_FEATURES, GameTaskBase

ESC_MENU_ENTRY_TEXT = "待办事项"
TODO_PAGE_TEXTS = ("待办事项", "城中漫游")
TRAINING_TAB_TEXT = "历练"
TRAINING_CATEGORY_TEXT = "日常筹备"
TRAINING_PAGE_MARKERS = ("培养目标", "日常筹备", "潜质探索")
TRAINING_CARD_TEXTS = ("实战锻炼", "动机分析", "资金筹集")
TRAINING_DUNGEON_TEXT = "实战锻炼"
GO_TEXT = "前往"
QUICK_MOVE_TEXT = "快速移动"
OPEN_PROMPT_TEXT = "开启历练"
ENTER_DUNGEON_TEXT = "进入历练"
DIALOG_MARKER_TEXTS = ("敌方情报", "进入历练")
COMBAT_MARKER_TEXT = "击败所有敌人"
UI_TIMEOUT = 15
ESC_SETTLE_SEC = 1.5
APPROACH_STEP_SEC = 0.18
APPROACH_STEPS = 12
APPROACH_SETTLE_SEC = 0.35


class StaminaTask(GameTaskBase):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "清体力"
        self.description = (
            "主世界 → ESC → 待办事项 → 历练 → 日常筹备 → 实战锻炼「前往」→ 快速移动 → "
            "走到沙漏边按 F「开启历练」→ 实战锻炼详情页点「进入历练」→ 确认进入副本"
        )
        self.default_config.update({
            "Main World Features": DEFAULT_MAIN_WORLD_FEATURES,
            "Main World Threshold": 0.70,
            "UI Timeout": UI_TIMEOUT,
            "Approach Step Seconds": APPROACH_STEP_SEC,
            "Max Approach Steps": APPROACH_STEPS,
        })

    def run(self):
        if not is_admin():
            raise TaskDisabledException(
                "白银之城的游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        self._assert_claim_journal_clear()
        self._attach_game()
        self._ensure_main_world("清体力", "stamina_not_main_world")
        self._open_training_tab()
        self._select_training_category()
        self._open_dungeon_entry()
        self._approach_open_prompt()
        self._press_open_prompt()
        self._enter_dungeon()
        self.log_info("已进入历练副本「实战锻炼·一阶」（清体力只负责开启副本，战斗/结算未接入）")

    # ---------------- 待办事项 → 历练页签 ----------------

    def _open_training_tab(self):
        self._ensure_foreground()
        self.log_info("按 ESC 打开菜单")
        self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
        box = self._wait_text_box(ESC_MENU_ENTRY_TEXT)
        if box is None:
            self._fail_with_evidence(
                f"按 ESC 后未识别到 ESC 菜单入口「{ESC_MENU_ENTRY_TEXT}」", "stamina_esc_menu_failed")
        self.log_info(f"点击 ESC 菜单入口: {box.name} {box}")
        self._ensure_foreground()
        self.click(box, after_sleep=ESC_SETTLE_SEC)
        if not self._wait_todo_page():
            self._fail_with_evidence(
                f"点击「{ESC_MENU_ENTRY_TEXT}」后未进入待办事项页"
                f"（未同时识别到「{TODO_PAGE_TEXTS[0]}」「{TODO_PAGE_TEXTS[1]}」）",
                "stamina_todo_page_failed")
        self._foreground_frame()
        # 页签文案 OCR 可能带前后缀（实机是「i历练」），用包含匹配；左上副标题也是「历练」，取最靠下的是页签
        tabs = self._find_boxes_containing(TRAINING_TAB_TEXT)
        if not tabs:
            self._fail_with_evidence(
                f"待办事项页未识别到「{TRAINING_TAB_TEXT}」页签", "stamina_tab_missing")
        tab = max(tabs, key=lambda b: b.y)
        self.log_info(f"点击页签「{TRAINING_TAB_TEXT}」: {tab.name} {tab}")
        self._ensure_foreground()
        self.click(tab, after_sleep=ESC_SETTLE_SEC)
        if not self._wait_training_page():
            self._fail_with_evidence(
                f"点击「{TRAINING_TAB_TEXT}」页签后未进入历练页"
                f"（未同时识别到「{'」「'.join(TRAINING_PAGE_MARKERS)}」）",
                "stamina_training_page_failed")
        self.log_info("已进入历练页签")

    def _wait_todo_page(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            if all(self._find_boxes(text) for text in TODO_PAGE_TEXTS):
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    def _wait_training_page(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            if self._is_training_page():
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    def _is_training_page(self):
        return all(self._find_boxes(text) for text in TRAINING_PAGE_MARKERS)

    def _select_training_category(self):
        self._foreground_frame()
        boxes = self._find_boxes(TRAINING_CATEGORY_TEXT)
        if not boxes:
            self._fail_with_evidence(
                f"历练页未识别到分类「{TRAINING_CATEGORY_TEXT}」", "stamina_category_missing")
        item = min(boxes, key=lambda b: b.y)
        self.log_info(f"选择分类「{TRAINING_CATEGORY_TEXT}」: {item.name} {item}")
        self._ensure_foreground()
        self.click(item, after_sleep=ESC_SETTLE_SEC)
        if not self._wait_dungeon_cards():
            self._fail_with_evidence(
                f"点击分类「{TRAINING_CATEGORY_TEXT}」后未识别到关卡卡片"
                f"（{'、'.join(TRAINING_CARD_TEXTS)}）",
                "stamina_category_failed")
        self.log_info("已打开日常筹备关卡列表")

    def _wait_dungeon_cards(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            if all(self._find_boxes(name) for name in TRAINING_CARD_TEXTS):
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    # ---------------- 关卡「前往」→ 传送点 ----------------

    def _open_dungeon_entry(self):
        self._foreground_frame()
        cards = self._find_boxes(TRAINING_DUNGEON_TEXT)
        if not cards:
            self._fail_with_evidence(
                f"关卡列表未识别到「{TRAINING_DUNGEON_TEXT}」", "stamina_dungeon_missing")
        card = min(cards, key=lambda b: b.y)
        go = self._find_card_go_button(card)
        if go is None:
            self._fail_with_evidence(
                f"未在「{TRAINING_DUNGEON_TEXT}」卡片附近找到「{GO_TEXT}」按钮", "stamina_go_missing")
        self.log_info(f"点击「{TRAINING_DUNGEON_TEXT}」的「{GO_TEXT}」: {go}")
        self._ensure_foreground()
        self.click(go, after_sleep=ESC_SETTLE_SEC)
        if not self._wait_at_entrance():
            self._fail_with_evidence(
                f"点「{GO_TEXT}」后未到达副本传送点"
                f"（地图页「{QUICK_MOVE_TEXT}」与主世界传送点均未确认）",
                "stamina_arrive_failed")
        self.log_info("已到达副本传送点")

    def _find_card_go_button(self, card_box):
        card_cx = card_box.x + card_box.width / 2
        below = [b for b in self._find_boxes(GO_TEXT) if b.y > card_box.y]
        if not below:
            return None
        return min(below, key=lambda b: abs((b.x + b.width / 2) - card_cx))

    def _wait_at_entrance(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        quick_move_clicked = False
        while True:
            self._foreground_frame()
            if not quick_move_clicked:
                buttons = self._find_boxes(QUICK_MOVE_TEXT)
                if buttons:
                    button = max(buttons, key=lambda b: b.y)
                    self.log_info(f"进入副本详情地图页，点击「{QUICK_MOVE_TEXT}」: {button}")
                    self._ensure_foreground()
                    self.click(button, after_sleep=ESC_SETTLE_SEC)
                    quick_move_clicked = True
                    deadline = time.time() + self._ui_timeout()
            if self._at_entrance():
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(0.8)

    def _at_entrance(self):
        if not self._is_main_world():
            return False
        return bool(self._find_boxes(TRAINING_DUNGEON_TEXT)
                    or self._find_boxes(TRAINING_CATEGORY_TEXT))

    # ---------------- 走到沙漏边 →「开启历练」→ 副本详情页 ----------------

    def _approach_open_prompt(self):
        step = self._cfg_float("Approach Step Seconds", APPROACH_STEP_SEC)
        max_steps = max(1, self._cfg_int("Max Approach Steps", APPROACH_STEPS))
        for direction in ("w", "s"):
            for step_index in range(1, max_steps + 1):
                if self._prompt_visible():
                    self.log_info(
                        f"走到沙漏边缘识别到「{OPEN_PROMPT_TEXT}」交互提示"
                        f"（{direction.upper()} 方向走了 {step_index - 1} 步）")
                    return
                self._step_key(direction, step)
        if self._prompt_visible():
            self.log_info(f"走到沙漏边缘识别到「{OPEN_PROMPT_TEXT}」交互提示")
            return
        self._fail_with_evidence(
            f"前进 {max_steps} 步 + 后退 {max_steps} 步仍未识别到「{OPEN_PROMPT_TEXT}」交互提示",
            "stamina_open_prompt_failed")

    def _step_key(self, key, seconds):
        self._ensure_foreground()
        self.send_key_down(key)
        try:
            self._safe_sleep(seconds)
        finally:
            self.send_key_up(key)
        self._safe_sleep(APPROACH_SETTLE_SEC)

    def _prompt_visible(self):
        self._foreground_frame()
        return bool(self._find_boxes(OPEN_PROMPT_TEXT))

    def _press_open_prompt(self):
        self._ensure_foreground()
        self.log_info(f"按 F 交互「{OPEN_PROMPT_TEXT}」")
        self.send_key("f", after_sleep=ESC_SETTLE_SEC)
        if not self._wait_dungeon_dialog():
            self._fail_with_evidence(
                f"按 F 后未进入「{TRAINING_DUNGEON_TEXT}」详情页"
                f"（未同时识别到「{'」「'.join(DIALOG_MARKER_TEXTS)}」）",
                "stamina_dialog_failed")
        self.log_info("已打开历练副本详情页")

    def _wait_dungeon_dialog(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            if self._is_dungeon_dialog():
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    def _is_dungeon_dialog(self):
        return (all(self._find_boxes(text) for text in DIALOG_MARKER_TEXTS)
                and bool(self._find_boxes_containing(TRAINING_DUNGEON_TEXT)))

    # ---------------- 「进入历练」→ 确认进入副本 ----------------

    def _enter_dungeon(self):
        boxes = self._find_boxes(ENTER_DUNGEON_TEXT)
        if not boxes:
            self._fail_with_evidence(
                f"副本详情页未识别到「{ENTER_DUNGEON_TEXT}」按钮", "stamina_enter_button_missing")
        button = max(boxes, key=lambda b: b.y)
        self.log_info(f"点击「{ENTER_DUNGEON_TEXT}」: {button}")
        self._ensure_foreground()
        token = self._begin_claim(
            module_id="stamina",
            action_id="enter_dungeon",
            expected_page=TRAINING_DUNGEON_TEXT,
            target_key=f"{button.name}@{round(button.x)},{round(button.y)}",
            expected_effect=f"点击「{ENTER_DUNGEON_TEXT}」后识别到副本内 HUD「{COMBAT_MARKER_TEXT}」",
        )
        try:
            self.click(button, after_sleep=ESC_SETTLE_SEC)
        except Exception:
            self._mark_claim_uncertain(token, f"点击「{ENTER_DUNGEON_TEXT}」过程中抛出异常，结果未知")
            raise
        if not self._wait_combat_started():
            self._mark_claim_uncertain(
                token, f"点击「{ENTER_DUNGEON_TEXT}」后未识别到「{COMBAT_MARKER_TEXT}」")
            self._fail_with_evidence(
                f"点击「{ENTER_DUNGEON_TEXT}」后未进入副本（未识别到「{COMBAT_MARKER_TEXT}」）",
                "stamina_enter_failed")
        self._confirm_claim(token, f"点击后识别到副本内 HUD「{COMBAT_MARKER_TEXT}」")

    def _wait_combat_started(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            if self._find_boxes_containing(COMBAT_MARKER_TEXT):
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

    def _find_boxes_containing(self, text):
        return self.ocr(match=re.compile(re.escape(text)), log=False)

    @staticmethod
    def _text_pattern(text):
        # 与待办事项日常一致：OCR 可能在字间带上空格，按字符拆开、字符间允许空白
        chars = [re.escape(char) for char in text if not char.isspace()]
        body = r"\s*".join(chars)
        return re.compile(r"^\s*" + body + r"\s*$")
