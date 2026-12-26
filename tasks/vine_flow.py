"""红藤秘弈（竞秘）自动流程：导航 → 选角/逐关 → 出牌/弃牌 → 商店 → 结算/领奖。

**证据状态**：2026-12-24 已提权实机取证导航/F 提示/主菜单/选角/选关（夹具 `ok_templates/vine_map/prompt/menu/stage_select.png`，
确认进度为「已通关 0/8」8 个包厢难度 I–VIII，已导出模板 `vine_role_next` 并适配 `|红藤秘弈` 提示前缀）；
**牌桌对局、手牌几何、商店与结算领奖尚未实机开局验证**（来自 MIT 参考实现与离线合成帧回归）：
- 所有输入只走 `self.click` / `self.send_key` / `send_key_down/up`（GameTaskBase 输入守卫）；
- 按钮一律用 `self.ocr` 找到的**精确文案框**点击，不写死屏幕坐标；
- 手牌读取用 ok-script `self.find_one(..., template=点数模板)` + `self.ocr` 文本；
- 页面/读数/选中状态任一无法确认 → `self._fail_with_evidence` 截图 + 全量 OCR 失败，不猜、不重试点击；
- 默认关闭（UI 键 `启用红藤秘弈=False`、`领取奖励=False`、`最多领取份数=0`，兼容旧英文键）；
  `ScarletGambitFlowTask` 已注册在 `config.py`（`visible=False`）并接入 `OneDragonTask`「实验性活动项目」。

流程（`VineFlowMixin`，宿主需提供 GameTaskBase 的公共工具）：
1. 导航：主世界 ESC →「城中动向」→「万能事务」→「红藤秘弈」→「快速移动」→ W 小步靠近牌桌 →
   出现「F 红藤秘弈」提示后按 F（`Auto Navigate=True` 时执行）；
2. 角色/关卡：读「已通关 x/8」（2026-12-24 实机确认为 8 个包厢 难度 I–VIII）与「挑战」→「开始竞秘」；逐关挑战在 x/8 满后点角色右箭头
   （模板 `vine_role_next` 已从 `ok_templates/vine_menu.png` 导出，或配置 `Role Next Arrow Point`，都没有就拒绝点击）；
   跳过已满角色，遇到「未解锁/解锁条件」停止；重复当前关卡模式不切角色；
3. 局内：回合开始横幅/失败统计页/教学弹窗（内幕交换）/回合胜利页只点 OCR 确认的继续按钮
   （找不到文字按钮才用 `Continue Point`，未配置就失败）；牌桌按读数（回合/我方/对方/剩余出牌/剩余弃牌/
   手牌计数/排序方式）与手牌识别结果调用 `tasks.vine_rules.decide_hand`；
   选牌后重新检测抬起状态完全一致才点「出牌/弃牌」；
4. 商店：`tasks.vine_rules.parse_shop_view` + `decide_shop` 用本局秘密线索买白名单里的拉格/知情者/
   火漆印章（每买一次核对余额恰好减少价格）；**永不点「更换」**（刷新）；
   只点「下一回合」；
5. 末回合：必须同时识别「红藤尽头」与独立「结算」且回合为最后一回合、结算在左，
   只点左侧「结算」，**永不点「红藤尽头」**；点后画面不变不重复点；
6. 结算/领奖：默认不领奖（只点「跳过并退出/跳过/退出」）；开启 `Claim Rewards` 且
   `Max Claim Count>0`、结算页行程足够时点击「领取奖励」，点前写 ActionJournal，
   点后仅认「已获得」/行程减少 5/进入下一步等回执，否则保留 pending 并失败；
7. 失败：`Auto Retry On Fail` 为真且重试次数未到 `Max Retries` 时点「重新挑战」，否则点「退出」；
8. 行程不足/补充弹窗：只点「取消」并停止，不买账号资源；9. 每步保存续局 JSON（`State File`）。
"""

import copy
import re
import time
from dataclasses import dataclass
from pathlib import Path

import cv2
from ok import Box, TaskDisabledException
from ok.util.process import is_admin

from tasks import vine_rules
from tasks.framework.evidence import EvidenceLevel
from tasks.game_base import DEFAULT_MAIN_WORLD_FEATURES, GameTaskBase
from tasks.stamina import APPROACH_SETTLE_SEC, APPROACH_STEP_SEC, APPROACH_STEPS
from tasks.task_ui import apply_task_ui
from tasks.ui_config import merged_task_config, vine_config_to_runtime
from tasks.vine import market

VINE_STATE_DEFAULT_PATH = "configs/vine-match-state.json"
VINE_PROMPT_TEXT = "红藤秘弈"
NAV_MENU_ENTRY = "城中动向"
NAV_AFFAIRS_ENTRY = "万能事务"
NAV_CARD_ENTRY = "红藤秘弈"
NAV_TRAVEL_BUTTON = "快速移动"
CHALLENGE_TEXT = "挑战"
START_TEXT = "开始竞秘"
SETTLE_TEXT = "结算"
VINE_END_TEXT = "红藤尽头"
NEXT_ROUND_TEXT = "下一回合"
REFRESH_TEXT = "更换"
CONTINUE_TEXTS = ("点击空白处继续", "点击任意处继续", "点击空白继续", "继续")
TUTORIAL_MARK = "内幕交换"
CONFIRM_TEXTS = ("确定", "确认")
CANCEL_TEXT = "取消"
ROLE_LOCK_TEXTS = ("未解锁", "解锁条件")
IN_MATCH_PAGES = ("table", "shop", "round_start", "round_win", "final_round",
                  "reward", "fail_stats", "tutorial")
VINE_MAX_ROLE_HOPS = 8
VINE_HAND_READ_RETRIES = 8
VINE_STATUS_RETRIES = 6
VINE_ACTION_RETRIES = 6
VINE_UNKNOWN_POLL_LIMIT = 8
VINE_SHOP_MAX_STEPS = 8
VINE_SHOP_BALANCE_RETRIES = 9
VINE_RETURN_ATTEMPTS = 8

VINE_DEFAULT_CONFIG = {
    "Run Vine Gambit": False,
    "Main World Features": DEFAULT_MAIN_WORLD_FEATURES,
    "Main World Threshold": 0.70,
    "UI Timeout": 15,
    "Only Advise": False,
    "Strategy": "classic",
    "Kurati Flush": False,
    "Allow Sell Knower": False,
    "Sell Knower Min Gain": vine_rules.E_S_MIN_SELL_GAIN,
    "Max Sells Per Run": vine_rules.E_S_MAX_SELLS_PER_RUN,
    "Progress Mode": "advance",
    "Target Role": "",
    "Auto Navigate": True,
    "Auto Retry On Fail": True,
    "Max Retries": 5,
    "Claim Rewards": False,
    "Max Claim Count": 0,
    "Claim Reward Multiplier": "1",
    "Adjust Multiplier By Balance": True,
    "Claim Reserve Stamina": 0,
    "Max Games": 1,
    "State File": VINE_STATE_DEFAULT_PATH,
    "Approach Step Seconds": APPROACH_STEP_SEC,
    "Max Approach Steps": APPROACH_STEPS,
    "Vine Action Timeout": 15,
    "Vine Claim Timeout": 12,
    "Role Next Arrow Point": "",
    "Continue Point": "",
}

VINE_CONFIG_DESCRIPTION = {
    "Run Vine Gambit": (
        "红藤秘弈总开关（默认关闭）。打开后本任务才会执行导航/选角/打牌；未实机验证前请先在牌桌页"
        "用 Only Advise 观察建议"),
    "Main World Features": "主世界 HUD 特征模板名（逗号分隔，必须同时命中；默认沿用 main_world_key_*）",
    "Main World Threshold": "主世界 HUD 特征匹配阈值（默认 0.70）",
    "UI Timeout": "等待页面/按钮/OCR 出现的超时秒数（默认 15）",
    "Only Advise": (
        "只看建议模式（默认关闭）：不导航、不选牌、不点击任何按钮，只读取当前牌桌/商店并"
        "日志输出策略建议；即使开启也会立刻结束"),
    "Strategy": (
        "打牌策略：classic=原版估分（MIT 原逻辑）、enhanced=增强推演、flush=同色优先、"
        "e_s=E_s 新策略（启用配对 Rollout 与两手收尾保护；14 回合满槽且另开 Allow Sell Knower 时才评估换卡）；"
        "角色 05/06 默认使用 flush；流程只买白名单商品、不刷新商店"),
    "Kurati Flush": (
        "库拉蒂（角色 06）启用主动弃牌追同族策略（--kurati-flush，精确超几何组合期望）"),
    "Allow Sell Knower": (
        "是否允许 E_s 策略在 14 回合关卡满槽时出售低权知情者换卡（默认关闭，不可撤销）；"
        "需同时选择 Strategy=e_s 且弹窗核对非宿命/可出售才点击，否则绝不出售"),
    "Sell Knower Min Gain": "E_s 换卡时新卡权重相对被卖知情者的最低净增量（默认 4）",
    "Max Sells Per Run": "单局最多允许出售知情者的次数上限（默认 2）",
    "Progress Mode": (
        "关卡模式：advance=逐关挑战（读已通关 x/8，满了点右箭头切下一角色）；"
        "repeat=重复当前关卡（不切角色）；遇到未解锁或全部遍历角色一律停止"),
    "Target Role": "角色编号 01-06（留空=自动识别角色页编号；识别不到时用通用策略）",
    "Auto Navigate": (
        "是否自动导航到牌桌（ESC→城中动向→万能事务→红藤秘弈→快速移动→靠近牌桌 F）；"
        "关闭时假设已停在选角/牌桌页（中途接手）"),
    "Auto Retry On Fail": "失败结算页是否自动点「重新挑战」（默认开；关闭则点「退出」）",
    "Max Retries": "单局连续失败重试上限（默认 5，达上限后点「退出」不重试）",
    "Claim Rewards": "是否领取红藤奖励（默认关闭，只点「跳过并退出/跳过/退出」，不花行程）",
    "Max Claim Count": (
        "本次运行最多领取几份奖励（默认 0=不领；每份消耗 5 行程；领奖前核对结算页行程余额，"
        "不足或读不到就不领；点「领取奖励」前写 ActionJournal 并核验回执）"),
    "Claim Reward Multiplier": (
        "领奖倍数：1=单倍（默认，向后兼容）、2=双倍、3=三倍、auto=按行程余额与剩余上限自动选最高可用档；"
        "页面未识别到对应倍数按钮时不盲点高倍"),
    "Adjust Multiplier By Balance": (
        "余额/上限不足或页面缺少目标高倍按钮时是否自动降档（默认开）；关闭则严格跳过不降档"),
    "Claim Reserve Stamina": "领奖时强制保留的最低行程余额（默认 0；扣除预留后不足则降档或跳过）",
    "Max Games": "本次运行最多结束几局（默认 1；含通关/失败退出；重试不重复计数）",
    "State File": "续局状态 JSON 路径（默认 configs/vine-match-state.json，记录知情者/等级/印章/已见牌）",
    "Approach Step Seconds": "靠近牌桌时每次 W 小步的按住秒数（默认 0.18）",
    "Max Approach Steps": "靠近牌桌最多前进多少小步（默认 12）",
    "Vine Action Timeout": "出牌/点结算/点击继续后等待画面变化的超时秒数（默认 15）",
    "Vine Claim Timeout": "点击「领取奖励」后等待回执（已获得/行程减少/跳转）的超时秒数（默认 12）",
    "Role Next Arrow Point": (
        "角色页右箭头的屏幕比例坐标 x,y（0..1）；优先用模板 vine_role_next，都没有时拒绝点击"),
    "Continue Point": (
        "可选的「点击空白处继续」屏幕比例坐标 x,y（0..1）；只在页面没有「继续/点击空白处继续」文案框时使用，"
        "留空则拒绝点击"),
}


class VineStop(Exception):
    """红藤流程正常结束（达到最大局数/角色未解锁/只看建议/补充弹窗取消），不是失败。"""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = str(reason)


@dataclass(frozen=True)
class HandCard:
    """一张识别出的手牌（位置为屏幕从左到右 1-based 顺序）。"""

    index: int
    card: str
    rank: str
    suit: str
    rank_conf: float
    suit_conf: float
    selected: bool
    left: int
    top: int


class VineFlowMixin:
    """红藤秘弈子流程（宿主需提供 GameTaskBase 的 OCR/点击/等待/账本/失败取证工具）。"""

    # ---------------- 基础小工具 ----------------

    @staticmethod
    def _compact(text):
        return vine_rules.compact_text(text)

    @staticmethod
    def _vine_box_text(box):
        return str(getattr(box, "name", box) or "").strip()

    @staticmethod
    def _vine_box_center(box):
        return box.x + box.width / 2.0, box.y + box.height / 2.0

    def _vine_frame_size(self):
        frame = getattr(self, "frame", None)
        if frame is None or getattr(frame, "ndim", 0) < 2:
            return None
        height, width = frame.shape[:2]
        if width <= 0 or height <= 0:
            return None
        return width, height

    def _configured_point(self, key):
        """读 "x,y" 屏幕比例坐标（0..1）；空/非法返回 None（不猜坐标）。"""
        raw = str(self.config.get(key) or "").strip()
        if not raw:
            return None
        parts = [part.strip() for part in raw.replace("，", ",").split(",")]
        if len(parts) != 2:
            return None
        try:
            x, y = float(parts[0]), float(parts[1])
        except ValueError:
            return None
        if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
            return None
        return x, y

    @staticmethod
    def _find_exact_boxes(boxes, text):
        target = vine_rules.compact_text(text)
        return [box for box in boxes or []
                if vine_rules.compact_text(getattr(box, "name", box)) == target]

    def _find_exact_box(self, boxes, text):
        """只返回唯一精确匹配的 OCR 框；多个或没有返回 None（不猜）。"""
        matches = self._find_exact_boxes(boxes, text)
        return matches[0] if len(matches) == 1 else None

    def _find_text_box(self, boxes, text):
        """精确匹配优先；没有精确匹配时允许唯一包含匹配（OCR 偶带前后缀）。"""
        exact = self._find_exact_boxes(boxes, text)
        if len(exact) == 1:
            return exact[0]
        if exact:
            return None
        target = vine_rules.compact_text(text)
        loose = [box for box in boxes or []
                 if target and target in vine_rules.compact_text(getattr(box, "name", box))]
        return loose[0] if len(loose) == 1 else None

    def _read_screen(self):
        self._foreground_frame()
        frame = getattr(self, "frame", None)
        boxes = self.ocr(frame=frame, log=False) or []
        texts = [vine_rules.compact_text(getattr(box, "name", box)) for box in boxes]
        return frame, boxes, texts

    def _strategy_name(self):
        raw = str(self.config.get("Strategy") or "classic").strip().lower()
        if raw not in vine_rules.STRATEGIES:
            self.log_info("Strategy=%s 非法，按 classic 处理", raw)
            return "classic"
        return raw

    def _progress_mode(self):
        raw = str(self.config.get("Progress Mode") or "advance").strip().lower()
        if raw in ("repeat", "重复当前关卡", "重复当前关"):
            return "repeat"
        if raw in ("advance", "逐关", "逐关挑战"):
            return "advance"
        self.log_info("Progress Mode=%s 非法，按 advance 处理", raw)
        return "advance"

    def _target_role(self):
        raw = str(self.config.get("Target Role") or "").strip()
        if not raw:
            return ""
        rid = vine_rules.role_profile(raw).role_id
        if not rid:
            self.log_info("Target Role=%s 非法（支持 01-06），按自动识别处理", raw)
        return rid

    # ---------------- 页面等待与点击 ----------------

    def _wait_for(self, predicate, timeout, fail_reason, fail_name, poll=0.6):
        """轮询取帧直到 predicate(page, boxes, texts) 命中；超时失败取证（截图+全量 OCR）。"""
        deadline = time.time() + max(1.0, float(timeout))
        last_page = "?"
        last_texts = []
        while True:
            _frame, boxes, texts = self._read_screen()
            page = vine_rules.classify_page(texts)
            last_page, last_texts = page, texts
            if predicate(page, boxes, texts):
                return boxes, texts, page
            if time.time() >= deadline:
                self._fail_with_evidence(
                    f"{fail_reason}（最后页面={last_page}；文本: {' | '.join(last_texts)[:180]}）",
                    fail_name)
            self._safe_sleep(poll)

    def _wait_page(self, page, timeout=None, fail_reason="", fail_name="vine_page_missing"):
        if timeout is None:
            timeout = self._ui_timeout()
        return self._wait_for(lambda current, boxes, texts: current == page,
                              timeout, fail_reason or f"未识别到页面 {page}", fail_name)

    def _vine_wait_text_box(self, text, timeout=None, fail=True, fail_reason="", fail_name="vine_text_missing"):
        if timeout is None:
            timeout = self._ui_timeout()
        deadline = time.time() + max(1.0, float(timeout))
        last_texts = []
        while True:
            _frame, boxes, texts = self._read_screen()
            last_texts = texts
            box = self._find_text_box(boxes, text)
            if box is not None:
                return box
            if time.time() >= deadline:
                if not fail:
                    return None
                self._fail_with_evidence(
                    f"{fail_reason or f'未识别到「{text}」'}（文本: {' | '.join(last_texts)[:180]}）",
                    fail_name)
            self._safe_sleep(0.5)

    def _click_box(self, box, label, after_sleep=0.8):
        self.log_info("点击%s: %s", label, self._vine_box_text(box))
        self._ensure_foreground()
        self.click(box, after_sleep=after_sleep)

    def _wait_leave_page(self, leaving, fail_reason, fail_name, timeout=None):
        """点击继续/下一回合/结算后等待离开当前页面（离开到任何已知页面即可）。"""
        if timeout is None:
            timeout = self._cfg_float("Vine Action Timeout", 15)
        deadline = time.time() + max(1.0, float(timeout))
        last_page = leaving
        while True:
            self._safe_sleep(0.6)
            _frame, boxes, texts = self._read_screen()
            page = vine_rules.classify_page(texts)
            last_page = page
            if page != leaving and page != "unknown":
                return boxes, texts, page
            if time.time() >= deadline:
                self._fail_with_evidence(
                    f"{fail_reason}（仍为 {last_page}；文本: {' | '.join(texts)[:160]}）",
                    fail_name)

    # ---------------- 状态文件 ----------------

    def _state_path(self):
        raw = str(self.config.get("State File") or VINE_STATE_DEFAULT_PATH).strip()
        return Path(raw or VINE_STATE_DEFAULT_PATH)

    def _save_state(self):
        state = getattr(self, "_state", None)
        if not isinstance(state, dict):
            return
        try:
            vine_rules.save_state_file(self._state_path(), state)
        except OSError as exc:
            self.log_info("保存红藤续局状态失败（忽略）: %s", exc)

    def _load_or_init_state(self, role_hint=""):
        path = self._state_path()
        data = vine_rules.load_state_file(path)
        if data is not None:
            self._state = vine_rules.normalize_state(data, role_hint, self._strategy_name())
            self._role_id = self._state.get("role_id") or role_hint or ""
            self.log_info("已读取红藤续局状态 %s（角色 %s，知情者 %s，等级 %s）",
                          path.name, self._role_id or "?",
                          len(self._state.get("knowers") or []), self._state.get("levels"))
        else:
            if path.exists():
                self.log_info("红藤续局状态文件损坏/非对象，按新局处理: %s", path.name)
            self._state = vine_rules.default_state(role_hint, self._strategy_name())
            self._role_id = role_hint or ""
            self._state["in_progress"] = False
        self._retries = 0
        self._total_retries = 0
        self._roles_switched = 0
        self._claims_done = 0
        self._stamina_spent = 0
        self._games_finished = 0
        self._sells_done = int(self._state.get("sells_done") or 0)
        self._sell_aborted = False
        self._last_action_sig = None
        self._won_wait = 0
        self._settled_sig = None

    def _begin_new_match_state(self):
        self._state = vine_rules.new_run_state(
            self._state, role_id=self._role_id or None, strategy=self._strategy_name())
        self._state["in_progress"] = True
        self._retries = 0
        self._sells_done = 0
        self._sell_aborted = False
        self._last_action_sig = None
        self._won_wait = 0
        self._settled_sig = None
        self._save_state()

    def _mark_match_finished(self):
        if isinstance(getattr(self, "_state", None), dict):
            self._state["in_progress"] = False
        self._last_action_sig = None
        self._settled_sig = None
        self._save_state()
    # ---------------- 导航：大世界 → 城中动向 → 万能事务 → 红藤秘弈 → 快速移动 → 牌桌 ----------------

    def _vine_open_esc_menu(self):
        for attempt in range(1, 3):
            self._ensure_foreground()
            self.log_info("按 ESC 打开游戏菜单（第 %s 次）", attempt)
            self.send_key("esc", after_sleep=1.2)
            box = self._vine_wait_text_box(NAV_MENU_ENTRY, timeout=self._ui_timeout(), fail=False)
            if box is not None:
                return box
            self._safe_sleep(0.6)
        self._fail_with_evidence(
            f"按 ESC 后未识别到「{NAV_MENU_ENTRY}」入口（ESC 菜单未打开或页面文案不符），未继续导航",
            "vine_esc_menu_missing")

    def _vine_step_key(self, key, seconds):
        """按住方向键小步移动（与清体力/历练靠近同一口径）。"""
        self._ensure_foreground()
        self.send_key_down(key)
        try:
            self._safe_sleep(seconds)
        finally:
            self.send_key_up(key)
        self._safe_sleep(APPROACH_SETTLE_SEC)

    def _find_vine_prompt(self, boxes):
        """找「F 红藤秘弈」交互提示（F 键帽在左、文案在右同排；或合并成 F红藤秘弈）。"""
        size = self._vine_frame_size()
        if not size or not boxes:
            return None
        width, height = size
        candidates = []
        for box in boxes:
            # 2026-12-24 实机 42_vine_pos1：牌图标边缘可能被 OCR 粘连成「|红藤秘弈」，剥离常见竖线/标点前缀
            name = self._compact(self._vine_box_text(box)).lstrip("|丨｜!！•·")
            cx, cy = self._vine_box_center(box)
            if name == f"F{VINE_PROMPT_TEXT}" and cy >= 0.35 * height:
                return box
            if name == VINE_PROMPT_TEXT and cy >= 0.35 * height and cx >= 0.35 * width:
                candidates.append(box)
        if not candidates:
            return None
        keycaps = [box for box in boxes if self._compact(self._vine_box_text(box)) == "F"]
        for box in candidates:
            _, cy = self._vine_box_center(box)
            for key in keycaps:
                _, key_cy = self._vine_box_center(key)
                gap = box.x - (key.x + key.width)
                if abs(key_cy - cy) <= 0.05 * height and 0 < gap <= 0.15 * width:
                    return box
        return None

    def _wait_travel_arrive(self):
        deadline = time.time() + self._ui_timeout()
        while True:
            _frame, boxes, _texts = self._read_screen()
            if self._find_vine_prompt(boxes) is not None or self._is_main_world():
                return
            if time.time() >= deadline:
                self._fail_with_evidence(
                    "点击「快速移动」后未确认到达主世界/牌桌附近（未识别到「F 红藤秘弈」提示或主世界 HUD）",
                    "vine_travel_failed")
            self._safe_sleep(0.7)

    def _approach_vine_table(self):
        step = self._cfg_float("Approach Step Seconds", APPROACH_STEP_SEC)
        max_steps = max(1, self._cfg_int("Max Approach Steps", APPROACH_STEPS))
        steps = 0
        while True:
            _frame, boxes, _texts = self._read_screen()
            prompt = self._find_vine_prompt(boxes)
            if prompt is not None:
                self.log_info("识别到「F %s」交互提示（前进 %s 步）", VINE_PROMPT_TEXT, steps)
                return prompt
            if steps >= max_steps:
                self._fail_with_evidence(
                    f"靠近牌桌前进 {max_steps} 步仍未识别到「F {VINE_PROMPT_TEXT}」交互提示",
                    "vine_table_prompt_missing")
            self._vine_step_key("w", step)
            steps += 1

    def _press_vine_prompt(self, prompt_box):
        self.log_info("按 F 交互「%s」: %s", VINE_PROMPT_TEXT, self._vine_box_text(prompt_box))
        self._ensure_foreground()
        self.send_key("f", after_sleep=1.2)
        self._wait_for(
            lambda page, boxes, texts: page == "character" or page in IN_MATCH_PAGES,
            self._ui_timeout(), "按 F 后未进入红藤秘弈角色页/牌桌页", "vine_enter_failed")

    def _navigate_to_vine_table(self):
        """大世界 → 城中动向 → 万能事务 → 红藤秘弈 → 快速移动 → 靠近牌桌并按 F。"""
        menu_box = self._vine_open_esc_menu()
        self._click_box(menu_box, "城中动向", 1.0)
        box = self._vine_wait_text_box(
            NAV_AFFAIRS_ENTRY, fail_reason="城中动向页未识别到「万能事务」入口",
            fail_name="vine_affairs_missing")
        self._click_box(box, "万能事务", 1.0)
        box = self._vine_wait_text_box(
            NAV_CARD_ENTRY, fail_reason="万能事务页未识别到「红藤秘弈」入口",
            fail_name="vine_card_entry_missing")
        self._click_box(box, "红藤秘弈", 1.0)
        box = self._vine_wait_text_box(
            NAV_TRAVEL_BUTTON, fail_reason="红藤秘弈地图页未识别到「快速移动」按钮",
            fail_name="vine_travel_missing")
        self._click_box(box, "快速移动", 1.2)
        self._wait_travel_arrive()
        prompt = self._approach_vine_table()
        self._press_vine_prompt(prompt)

    # ---------------- 角色 / 关卡选择 ----------------

    def _resolve_role_id(self, boxes, texts, *, allow_target=True, allow_saved=True):
        if allow_target:
            target = self._target_role()
            if target:
                return target
        for number in range(1, 7):
            feature = f"vine_role_{number:02d}"
            try:
                exists = bool(self.feature_exists(feature))
            except Exception:
                exists = False
            if not exists:
                continue
            try:
                box = self.find_one(feature, threshold=0.75)
            except Exception:
                box = None
            if box is not None and float(getattr(box, "confidence", 0) or 0) >= 0.75:
                return f"{number:02d}"
        parsed = vine_rules.parse_role_number(texts)
        if parsed:
            return parsed
        if allow_saved:
            saved = getattr(self, "_state", {}).get("role_id") if isinstance(getattr(self, "_state", None), dict) else ""
            return vine_rules.role_profile(saved).role_id
        return ""

    def _locate_role_arrow(self):
        """角色页右箭头：优先模板 vine_role_next/vine_role_arrow，其次配置比例点，都没有拒绝点击。"""
        for feature in ("vine_role_next", "vine_role_arrow"):
            try:
                exists = bool(self.feature_exists(feature))
            except Exception:
                exists = False
            if not exists:
                continue
            try:
                box = self.find_one(feature, threshold=0.75)
            except Exception:
                box = None
            if box is not None:
                return box
        point = self._configured_point("Role Next Arrow Point")
        if point is None:
            self._fail_with_evidence(
                "未提供角色切换箭头模板（vine_role_next）且未配置 Role Next Arrow Point，不猜测点击",
                "vine_role_arrow_missing")
        return self.box_of_screen(point[0], point[1], width=0.004, height=0.004,
                                  name="vine_role_arrow_point")

    def _wait_character_changed(self, before):
        cleared, total, role_id, before_joined = before
        deadline = time.time() + self._ui_timeout()
        while True:
            _frame, boxes, texts = self._read_screen()
            joined = "".join(texts)
            if any(word in joined for word in ROLE_LOCK_TEXTS):
                return True
            progress = vine_rules.parse_progress(texts)
            new_role = self._resolve_role_id(boxes, texts, allow_target=False, allow_saved=False)
            if progress is not None and (progress != (cleared, total)
                                         or (new_role and new_role != role_id)):
                return True
            if joined != before_joined and ("已通关" in joined or "挑战" in joined):
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(0.6)

    def _start_game(self, boxes, texts):
        """在选角页点「挑战」→「开始竞秘」，等待进入局内页面。"""
        challenge = self._find_text_box(boxes, CHALLENGE_TEXT)
        start_box = self._find_text_box(boxes, START_TEXT)
        if challenge is not None and start_box is None:
            self._click_box(challenge, "挑战", 1.0)
            start_box = self._vine_wait_text_box(
                START_TEXT, fail_reason="点击「挑战」后未识别到「开始竞秘」按钮",
                fail_name="vine_start_missing")
        elif start_box is None:
            start_box = self._vine_wait_text_box(
                START_TEXT, fail_reason="角色页未识别到「挑战」或「开始竞秘」按钮",
                fail_name="vine_start_missing")
        if self._cfg_bool("Only Advise", False):
            self.log_info("只看建议：不点击「开始竞秘」")
            raise VineStop("只看建议：未进入牌局")
        self._begin_new_match_state()
        self.log_info("角色 %s：点击「开始竞秘」", self._role_id or "未识别")
        self._click_box(start_box, "开始竞秘", 1.2)
        self._wait_for(lambda page, boxes, texts: page in IN_MATCH_PAGES,
                       self._ui_timeout(), "点击「开始竞秘」后未进入牌桌/回合页面",
                       "vine_match_not_started")

    def _select_character_page(self):
        """在角色页读「已通关 x/8」：满则切下一角色（跳过已满，锁定/遍历完则停），未满则开局。"""
        boxes, texts, _page = self._wait_page(
            "character", self._ui_timeout(),
            "未确认红藤秘弈角色选择页（未识别到「已通关 x/8」与「挑战/开始竞秘」）",
            "vine_character_page_missing")
        hops = 0
        visited_full = set()
        while True:
            joined = "".join(texts)
            if any(word in joined for word in ROLE_LOCK_TEXTS):
                raise VineStop("下一角色未解锁或角色已全部通关，停止")
            progress = vine_rules.parse_progress(texts)
            if progress is None:
                self._fail_with_evidence("角色页未识别到「已通关 x/8」进度，未点击",
                                         "vine_progress_unreadable")
            cleared, total = progress
            role_id = self._resolve_role_id(
                boxes, texts, allow_target=(hops == 0), allow_saved=(hops == 0))
            if cleared >= total and role_id:
                visited_full.add(role_id)
            next_role = vine_rules.next_role_id(role_id)
            decision = vine_rules.decide_progress(
                cleared, total, mode=self._progress_mode(), role_id=role_id,
                next_role=next_role, visited_full=visited_full)
            if decision.action == "stop":
                if decision.locked:
                    raise VineStop(decision.reason)
                self._fail_with_evidence(f"角色/关卡选择无法继续：{decision.reason}",
                                         "vine_progress_invalid")
            if decision.action == "switch_role":
                hops += 1
                if hops > VINE_MAX_ROLE_HOPS:
                    self._fail_with_evidence(
                        f"连续切换角色超过 {VINE_MAX_ROLE_HOPS} 次仍未找到可挑战角色",
                        "vine_role_switch_loop")
                self.log_info("%s", decision.reason)
                arrow = self._locate_role_arrow()
                before = (cleared, total, role_id, joined)
                self._click_box(arrow, "角色右箭头", 1.0)
                if not self._wait_character_changed(before):
                    self.log_info("角色切换点击后画面未变化，重试一次")
                    self._click_box(arrow, "角色右箭头", 1.0)
                    if not self._wait_character_changed(before):
                        self._fail_with_evidence(
                            "点击角色右箭头后画面未变化（进度/角色编号/锁定文案均未变）",
                            "vine_role_switch_failed")
                self._roles_switched = int(getattr(self, "_roles_switched", 0)) + 1
                _frame, boxes, texts = self._read_screen()
                continue
            self._role_id = role_id
            self.log_info("%s；角色编号=%s", decision.reason, role_id or "未识别")
            self._start_game(boxes, texts)
            return
    # ---------------- 手牌识别（1920x1080；点数模板走 self.find_one，花色 HSV 同 MIT 几何） ----------------

    def _rank_templates_bgr(self):
        cached = getattr(self, "_vine_templates_bgr", None)
        if cached is None:
            try:
                raw = vine_rules.load_rank_templates()
            except ValueError as exc:
                self._fail_with_evidence(f"点数模板不可用，无法识别手牌：{exc}", "vine_templates_missing")
            cached = {rank: [cv2.cvtColor(tpl, cv2.COLOR_GRAY2BGR) for tpl in tpls]
                      for rank, tpls in raw.items()}
            self._vine_templates_bgr = cached
        return cached

    def _rank_scores(self, patch):
        if patch is None or int(patch.max()) == 0:
            return {}
        frame3 = cv2.cvtColor(patch, cv2.COLOR_GRAY2BGR)
        scores = {}
        for rank, templates in self._rank_templates_bgr().items():
            best = 0.0
            for template in templates:
                try:
                    box = self.find_one(f"vine_rank_{rank}", template=template,
                                        frame=frame3, threshold=0.01)
                except Exception:
                    box = None
                if box is not None:
                    best = max(best, float(getattr(box, "confidence", 0) or 0))
            scores[rank] = best
        return scores

    def _read_cards_from_layout(self, frame, layout):
        cards = []
        for item in layout:
            left, top = item["left"], item["top"]
            patch = vine_rules.glyph_patch(frame, left, top)
            if patch is None:
                cards.append(HandCard(item["index"] + 1, "?", "?", "?", 0.0, 0.0,
                                      item["raised"], left, top))
                continue
            rank, rank_conf = vine_rules.rank_from_scores(self._rank_scores(patch))
            suit, suit_conf = vine_rules.suit_votes(frame, left, top)
            card = rank + suit if rank != "?" and suit != "?" else "?"
            cards.append(HandCard(item["index"] + 1, card, rank, suit, rank_conf,
                                  suit_conf, item["raised"], left, top))
        return cards

    def _recognize_hand(self, frame, expected_count=None):
        """识别手牌：候选张数（预期/自动；9 张歧义时比较 9 与 10）取总置信度最高。"""
        if frame is None or getattr(frame, "ndim", 0) < 3:
            return None
        height, width = frame.shape[:2]
        if (width, height) != vine_rules.FRAME_SIZE:
            return None
        base = vine_rules.detect_hand_layout(frame)
        if base is None:
            return None
        counts = []
        if expected_count and 5 <= int(expected_count) <= 12:
            counts.append(int(expected_count))
        if len(base) not in counts:
            counts.append(len(base))
        if expected_count is None and len(base) == 9 and 10 not in counts:
            counts.append(10)
        best_cards = None
        best_quality = -1.0
        for count in counts:
            layout = base if count == len(base) else vine_rules.detect_hand_layout(frame, count=count)
            if layout is None:
                continue
            cards = self._read_cards_from_layout(frame, layout)
            valid = [c for c in cards if c.card != "?"]
            if len(valid) < 5:
                continue
            quality = sum(min(c.rank_conf, 1.0) + min(c.suit_conf, 1.0) for c in cards) / len(cards)
            quality += 0.01 * len(valid)
            if quality > best_quality:
                best_quality = quality
                best_cards = cards
        return best_cards

    def _read_hand_checked(self, expected_count=None):
        """取帧读手牌；不确定（张数/点数/花色置信度不足）重试，仍不确定则失败取证不选牌。"""
        last_detail = "未识别到手牌布局"
        for attempt in range(1, VINE_HAND_READ_RETRIES + 1):
            self._foreground_frame()
            cards = self._recognize_hand(self.frame, expected_count)
            if cards is not None and 5 <= len(cards) <= 12:
                bad = [c for c in cards if c.card == "?" or not vine_rules.is_confident_card(
                    c.rank_conf, c.suit_conf)]
                if not bad:
                    return cards
                last_detail = "低置信牌位: " + ", ".join(
                    f"#{c.index} {c.card} r={c.rank_conf:.2f} s={c.suit_conf:.2f}" for c in bad)
            elif cards is not None:
                last_detail = f"识别张数 {len(cards)} 不在 5-12 范围"
            if attempt < VINE_HAND_READ_RETRIES:
                self._safe_sleep(0.8)
        self._fail_with_evidence(
            f"手牌识别不确定，未选牌/未出牌（{last_detail}）", "vine_hand_unreadable")

    @staticmethod
    def _layout_selected(layout, count):
        if layout is None or len(layout) != count:
            return None
        return {item["index"] + 1 for item in layout if item["raised"]}

    def _click_card(self, card, after_sleep=0.13):
        x = int(card.left + vine_rules.CARD_WIDTH // 2)
        y = int(card.top + 90)
        self._ensure_foreground()
        self.click(Box(x - 2, y - 2, 4, 4, 1.0, f"vine_card_{card.index}"),
                   after_sleep=after_sleep)

    def _clear_selection(self, cards):
        """接手时取消已有选牌（逐张点抬起的牌并复核全部放下）。"""
        selected = [c for c in cards if c.selected]
        self.log_info("接手时已有 %s 张牌被选中，逐张取消", len(selected))
        for card in selected:
            self._click_card(card, 0.15)
        self._safe_sleep(0.36)
        self._foreground_frame()
        layout = vine_rules.detect_hand_layout(self.frame, count=len(cards))
        selected_after = self._layout_selected(layout, len(cards))
        if selected_after != set():
            self._fail_with_evidence("取消已选牌后仍识别到抬起/选中状态，未继续出牌",
                                     "vine_clear_selection_failed")
        return self._read_hand_checked(len(cards))

    def _select_cards(self, cards, indices):
        """逐张点选并重新检测抬起状态，必须与策略要求的牌位完全一致。"""
        for index in sorted(indices):
            self._click_card(cards[index - 1], 0.13)
        self._safe_sleep(0.36)
        self._foreground_frame()
        layout = vine_rules.detect_hand_layout(self.frame, count=len(cards))
        selected = self._layout_selected(layout, len(cards))
        if selected is None:
            self._fail_with_evidence("选牌后未能重新识别手牌布局，未点击出牌/弃牌",
                                     "vine_selection_unverified")
        if selected != set(indices):
            self._fail_with_evidence(
                f"选牌后抬起状态不符：想要 {sorted(indices)}，实际 {sorted(selected)}，未点击出牌/弃牌",
                "vine_selection_mismatch")

    # ---------------- 牌桌读数与出牌 ----------------

    def _read_ready_status(self):
        """重试读牌桌读数直到 回合/我方/对方/出牌/弃牌 全部齐全；读不清失败取证。"""
        last = None
        texts = []
        for _ in range(VINE_STATUS_RETRIES):
            self._foreground_frame()
            frame = self.frame
            boxes = self.ocr(frame=frame, log=False) or []
            texts = [self._compact(self._vine_box_text(box)) for box in boxes]
            last = vine_rules.parse_board_status(boxes, self._vine_frame_size())
            if last is not None and last.is_ready():
                return last, boxes, texts
            self._safe_sleep(0.6)
        detail = ("未识别到读数" if last is None else
                  f"回合={last.round_index}/{last.round_total} 我方={last.me} 对方={last.opp} "
                  f"出牌={last.plays} 弃牌={last.discards}")
        self._fail_with_evidence(f"牌桌读数不完整（{detail}；文本: {' | '.join(texts)[:160]}），未选牌",
                                 "vine_board_status_unreadable")

    def _table_signature(self, status):
        return (status.round_text, int(status.me), int(status.opp),
                int(status.plays), int(status.discards))

    def _wait_action_changed(self, previous_sig):
        """上一步出牌/弃牌后等待画面读数变化；超时判定点击未生效且不重复点击。"""
        timeout = self._cfg_float("Vine Action Timeout", 15)
        deadline = time.time() + max(1.0, float(timeout))
        while True:
            self._safe_sleep(0.8)
            self._foreground_frame()
            frame = self.frame
            boxes = self.ocr(frame=frame, log=False) or []
            status = vine_rules.parse_board_status(boxes, self._vine_frame_size())
            if status is None or not status.is_ready():
                return  # 已离开牌桌读数（进入商店/胜利/结算等）
            if self._table_signature(status) != previous_sig:
                return
            if time.time() >= deadline:
                self._fail_with_evidence(
                    f"上一手操作后牌桌读数 {previous_sig} 未变化，判定点击未生效；不重复点击",
                    "vine_action_no_effect")

    def _apply_action_state(self, decision, cards, status):
        state = self._state
        if decision.action == "play":
            state["plays"] = max(0, int(status.plays) - 1)
            state.setdefault("played", {})
            state["played"][decision.hand_type] = int(
                state["played"].get(decision.hand_type, 0) or 0) + 1
            state["pred"] = int(status.me) + int(decision.score)
            for knower in state.get("knowers") or []:
                if knower.get("name") == "双射之冠" and decision.hand_type in (
                        "成对", "双发", "三方", "三二互证", "四家族"):
                    knower["red"] = float(knower.get("red", 0) or 0) + 8
                if knower.get("name") == "饱和集" and int(decision.scored or 0) == 5:
                    knower["red"] = float(knower.get("red", 0) or 0) + 4
        else:
            state["disc"] = max(0, int(status.discards) - 1)
        seen = state.setdefault("seen", [])
        if not isinstance(seen, list):
            seen = []
            state["seen"] = seen
        for index in decision.cards:
            card = cards[index - 1].card
            if card not in seen:
                seen.append(card)
        state["last_discards"] = state.get("disc", 0)
        state["cur_round"] = status.round_text or state.get("cur_round", "")
        state["round_index"] = status.round_index
        state["round_total"] = status.round_total

    def _handle_table_page(self, boxes, texts, only_advise):
        status, boxes, texts = self._read_ready_status()
        state = self._state
        previous = getattr(self, "_last_action_sig", None)
        if previous is not None:
            if self._table_signature(status) == previous:
                self._wait_action_changed(previous)
                # 画面已变化或已离开牌桌：重新取一帧后继续
                _frame, boxes, texts = self._read_screen()
                if vine_rules.classify_page(texts) != "table":
                    return
                status, boxes, texts = self._read_ready_status()
            self._last_action_sig = None
        if status.round_text and state.get("cur_round") != status.round_text:
            self.log_info("进入回合 %s（界面出牌 %s 弃牌 %s 排序=%s 手牌计数=%s）",
                          status.round_text, status.plays, status.discards,
                          status.sort_mode or "未识别", status.hand_counter)
        state["cur_round"] = status.round_text
        state["round_index"] = status.round_index
        state["round_total"] = status.round_total
        state["plays"] = int(status.plays)
        state["disc"] = int(status.discards)
        state["me"] = int(status.me)
        state["opp"] = int(status.opp)
        if status.sort_mode:
            state["sort_mode"] = status.sort_mode
        if status.hand_counter:
            state["hand_counter"] = list(status.hand_counter)
        if int(status.me) >= int(status.opp):
            if only_advise:
                self.log_info("只看建议：我方 %s ≥ 对方 %s，等待结算画面，不操作",
                              status.me, status.opp)
                raise VineStop(f"只看建议：我方 {status.me} 已不低于对方 {status.opp}")
            self._won_wait += 1
            if self._won_wait > 10:
                self._fail_with_evidence(
                    f"我方 {status.me} ≥ 对方 {status.opp} 但连续 10 次取帧仍未出现胜利/结算画面",
                    "vine_win_stuck")
            self.log_info("我方 %s ≥ 对方 %s，等待回合结算画面（%s/10）",
                          status.me, status.opp, self._won_wait)
            self._safe_sleep(1.0)
            return
        self._won_wait = 0
        expected = status.hand_counter[0] if status.hand_counter else None
        hand = self._read_hand_checked(expected)
        if status.hand_counter and len(hand) != status.hand_counter[0]:
            self._fail_with_evidence(
                f"手牌识别张数 {len(hand)} 与界面计数 {status.hand_counter[0]}/{status.hand_counter[1]} 不一致，未选牌",
                "vine_hand_count_mismatch")
        selected = [c for c in hand if c.selected]
        if selected:
            if only_advise:
                self.log_info("只看建议：接手时已有 %s 张牌被选中，保持不动", len(selected))
                raise VineStop("只看建议：保留当前选牌")
            hand = self._clear_selection(hand)
        need = int(status.opp) - int(status.me)
        decision_state = {
            "role_id": self._role_id,
            "strategy": self._strategy_name(),
            "cards": [card.card for card in hand],
            "plays": int(status.plays),
            "disc": int(status.discards),
            "knowers": state.get("knowers") or [],
            "levels": state.get("levels") or {},
            "seals": state.get("seals") or [],
            "seen": state.get("seen") or [],
            "played": state.get("played") or {},
            "cur_round": status.round_text,
            "opp": int(status.opp),
            "me": int(status.me),
            "max_plays": state.get("max_plays"),
            "max_disc": state.get("max_disc"),
            "slots": state.get("slots"),
            "targets": state.get("targets"),
            "kurati_flush": self._cfg_bool("Kurati Flush", False),
        }
        decision = vine_rules.decide_hand(
            decision_state,
            role_id=self._role_id or None,
            need=need,
            strategy=self._strategy_name(),
            kurati_flush=self._cfg_bool("Kurati Flush", False),
        )
        self.log_info(
            "回合 %s 我方 %s/对方 %s 出牌 %s 弃牌 %s 手牌 [%s] → 建议 %s %s 分数=%s 牌型=%s（%s）",
            status.round_text, status.me, status.opp, status.plays, status.discards,
            " ".join(card.card for card in hand), decision.action, list(decision.cards),
            decision.score, decision.hand_type or "-", decision.reason)
        if only_advise:
            self.log_info("只看建议：未选牌、未点击按钮（建议 %s %s）",
                          decision.action, list(decision.cards))
            raise VineStop(
                f"只看建议：{decision.action} {list(decision.cards)} "
                f"{decision.hand_type} 预估 {decision.score}")
        if decision.action not in ("play", "discard"):
            self._fail_with_evidence(f"策略未给出可执行动作（{decision.reason}），未选牌",
                                     "vine_no_action")
        if not vine_rules.validate_selection(decision.action, decision.cards, len(hand),
                                             int(status.discards)):
            self._fail_with_evidence(
                f"策略动作非法（{decision.action} {decision.cards}），未选牌", "vine_action_invalid")
        self._select_cards(hand, decision.cards)
        button_text = "出牌" if decision.action == "play" else "弃牌"
        button = self._find_exact_box(boxes, button_text)
        if button is None:
            self._fail_with_evidence(
                f"选中手牌后未唯一识别到「{button_text}」按钮，未点击", "vine_action_button_missing")
        before_sig = self._table_signature(status)
        self._click_box(button, f"「{button_text}」手牌 {list(decision.cards)}", 0.9)
        self._apply_action_state(decision, hand, status)
        self._save_state()
        self._last_action_sig = before_sig
    # ---------------- 教学 / 补充弹窗 / 继续按钮 ----------------

    def _handle_tutorial(self, boxes, texts, only_advise):
        joined = "".join(texts)
        if TUTORIAL_MARK not in joined:
            self._fail_with_evidence("识别到教学弹窗但缺少「内幕交换」标题标记，未点击",
                                     "vine_tutorial_unverified")
        if only_advise:
            self.log_info("只看建议：发现「红藤秘弈-内幕交换」教学弹窗，未点击")
            raise VineStop("只看建议：保留当前教学弹窗")
        button = None
        for word in CONFIRM_TEXTS:
            button = self._find_text_box(boxes, word)
            if button is not None:
                break
        if button is None:
            self._fail_with_evidence("教学弹窗未识别到「确定/确认」按钮，不盲点",
                                     "vine_tutorial_button_missing")
        self._click_box(button, "教学弹窗「确定」", 0.9)
        self._wait_leave_page("tutorial", "点击教学弹窗「确定」后弹窗仍在", "vine_tutorial_stuck")

    def _handle_refill(self, boxes, texts, only_advise):
        if only_advise:
            self.log_info("只看建议：出现补充/行程提示，未点击")
            raise VineStop("只看建议：出现补充/行程提示")
        cancel = self._find_text_box(boxes, CANCEL_TEXT)
        if cancel is None:
            self._fail_with_evidence(
                "出现补充/行程提示，但未识别到「取消」按钮；不购买账号/行程资源，停止",
                "vine_refill_cancel_missing")
        self._click_box(cancel, "补充提示「取消」", 0.8)
        self.log_info("出现补充/行程提示，已点「取消」，不花费账号资源，停止本次红藤流程")
        raise VineStop("补充/行程提示已取消，不花费账号资源")

    def _handle_continue(self, boxes, texts, only_advise, label):
        if only_advise:
            self.log_info("只看建议：%s，未点击", label)
            raise VineStop(f"只看建议：{label}")
        box = None
        for word in CONTINUE_TEXTS:
            box = self._find_text_box(boxes, word)
            if box is not None:
                break
        if box is None:
            point = self._configured_point("Continue Point")
            if point is not None:
                box = self.box_of_screen(point[0], point[1], width=0.004, height=0.004,
                                         name="vine_continue_point")
        if box is None:
            self._fail_with_evidence(
                f"{label}：未识别到「继续/点击空白处继续」文案框，且未配置 Continue Point，不盲点",
                "vine_continue_missing")
        self._click_box(box, f"{label}继续", 0.9)

    @staticmethod
    def _extract_score(texts, label):
        pattern = re.compile(label + r"\D{0,3}(\d{1,7})")
        for text in texts or []:
            match = pattern.search(text)
            if match:
                return int(match.group(1))
        joined = "".join(texts or [])
        match = pattern.search(joined)
        return int(match.group(1)) if match else None

    def _handle_round_start(self, boxes, texts, only_advise):
        if only_advise:
            self.log_info("只看建议：回合开始横幅未点击")
            raise VineStop("只看建议：回合开始横幅")
        target = self._extract_score(texts, "对手得分")
        if target is not None:
            self._state["pending_target"] = target
            self.log_info("回合开始横幅：对手得分 %s", target)
        self._handle_continue(boxes, texts, only_advise, "回合开始横幅")
        self._wait_leave_page("round_start", "点击继续后仍停在回合开始横幅",
                              "vine_round_start_stuck")

    def _handle_round_win(self, boxes, texts, only_advise):
        if only_advise:
            self.log_info("只看建议：回合胜利奖励页未点击")
            raise VineStop("只看建议：回合胜利奖励页")
        disc = int(self._state.get("disc") or 0)
        plays = int(self._state.get("plays") or 0)
        max_plays = int(self._state.get("max_plays") or 3)
        one_play_win = (plays >= max_plays - 1) and max_plays >= 1
        for knower in self._state.get("knowers") or []:
            if knower.get("name") == "苦修" and disc >= 3:
                knower["mult"] = round(float(knower.get("mult", 1) or 1) + 0.3, 2)
            elif knower.get("name") == "两面派" and one_play_win:
                knower["mult"] = round(float(knower.get("mult", 1) or 1) + 0.1, 2)
        self._save_state()
        self._handle_continue(boxes, texts, only_advise, "回合胜利奖励页")
        self._wait_leave_page("round_win", "点击继续后仍停在回合胜利奖励页",
                              "vine_round_win_stuck")

    # ---------------- 末回合：只点「结算」，永不点「红藤尽头」 ----------------

    def _handle_final_round(self, boxes, texts, only_advise):
        status = vine_rules.parse_board_status(boxes, self._vine_frame_size())
        round_index = status.round_index if status is not None else None
        round_total = status.round_total if status is not None else None
        decision = vine_rules.decide_final_round(
            texts, round_index=round_index, round_total=round_total)
        if decision.action != "settle":
            self._fail_with_evidence(
                f"末回合结算页校验未通过：{decision.reason}；未发送「结算」点击",
                "vine_final_round_unverified")
        settle_box = self._find_exact_box(boxes, SETTLE_TEXT)
        end_box = self._find_exact_box(boxes, VINE_END_TEXT)
        if settle_box is None or end_box is None:
            self._fail_with_evidence(
                "末回合页未同时唯一识别到「结算」与「红藤尽头」按钮框，不盲点",
                "vine_final_round_buttons_missing")
        settle_cx, _ = self._vine_box_center(settle_box)
        end_cx, _ = self._vine_box_center(end_box)
        if not settle_cx < end_cx:
            self._fail_with_evidence("「结算」不在「红藤尽头」左侧，按钮布局异常，不点击",
                                     "vine_final_round_buttons_order")
        if only_advise:
            self.log_info("只看建议：末回合 %s/%s 建议点「结算」（不点「红藤尽头」），未点击",
                          round_index, round_total)
            raise VineStop("只看建议：保留当前末回合结算页")
        signature = (round_index, round_total)
        if getattr(self, "_settled_sig", None) == signature:
            self._fail_with_evidence("本局末回合「结算」已点击过但画面仍停留，不重复点击",
                                     "vine_settle_no_effect")
        self._settled_sig = signature
        self.log_info("末回合 %s/%s 已核对，点击左侧「结算」（绝不点「红藤尽头」）",
                      round_index, round_total)
        self._click_box(settle_box, "结算", 1.2)
        timeout = self._cfg_float("Vine Action Timeout", 15)
        deadline = time.time() + max(1.0, float(timeout))
        while True:
            self._safe_sleep(0.7)
            _frame, _new_boxes, new_texts = self._read_screen()
            if vine_rules.classify_page(new_texts) != "final_round":
                self._settled_sig = None
                return
            if time.time() >= deadline:
                self._fail_with_evidence("点击「结算」后画面仍停在末回合结算页，不重复点击",
                                         "vine_settle_no_change")

    # ---------------- 桌边服务（商店）：只买白名单，永不刷新 ----------------

    def _sync_known_list(self, state, key, count, maximum, placeholder):
        if count is None:
            return
        try:
            count = max(0, int(count))
        except (TypeError, ValueError):
            return
        items = state.get(key)
        if not isinstance(items, list):
            items = []
            state[key] = items
        if len(items) > count:
            self.log_info("%s 记录 %s 项多于屏幕计数 %s，按屏幕截断", key, len(items), count)
            del items[count:]
        elif len(items) < count:
            for _ in range(count - len(items)):
                items.append(copy.deepcopy(placeholder))
            self.log_info("%s 屏幕计数 %s 多于已记录 %s，用占位补齐", key, count, len(items))
        if maximum is not None:
            try:
                state["slots" if key == "knowers" else "seal_limit"] = max(0, int(maximum))
            except (TypeError, ValueError):
                return

    def _record_purchase(self, state, decision, offer_desc=None):
        if decision.kind == "knower":
            record = dict(decision.effects or {})
            record.setdefault("id", "named")
            record["name"] = decision.offer
            if isinstance(decision.cost, int) and 1 <= decision.cost <= 18:
                record["paid"] = int(decision.cost)
            if offer_desc is not None:
                is_fated = "宿命" in str(offer_desc)
                record["fated"] = is_fated
                record["sellable"] = not is_fated
            state.setdefault("knowers", []).append(record)
        elif decision.kind == "lager":
            hand, blue, red = market.LAGER[decision.offer]
            levels = state.setdefault("levels", {})
            base = levels.get(hand)
            if not isinstance(base, (list, tuple)) or len(base) != 2:
                base = list(vine_rules.base_score(hand))
            levels[hand] = [int(base[0]) + int(blue), int(base[1]) + int(red)]
        elif decision.kind == "seal":
            state.setdefault("seals", []).append(decision.offer)
        state.setdefault("owned", []).append(decision.offer)

    def _shop_button_box(self, offer, size):
        width, height = size or vine_rules.FRAME_SIZE
        sx, sy = width / 1920.0, height / 1080.0
        x = int(round(float(offer.x) * sx))
        y = int(round(float(offer.y) * sy))
        return Box(x - 4, y - 4, 8, 8, 1.0, f"vine_buy_{offer.name}")

    def _find_knower_card_box(self, boxes, knower_name, size):
        """定位商店界面已持有知情者卡（排除 4 个商品购买区，必须唯一精确匹配）。"""
        target = self._compact(knower_name)
        if not target:
            return None
        width, height = size or vine_rules.FRAME_SIZE
        sx, sy = width / 1920.0, height / 1080.0
        matches = []
        for box in boxes or []:
            if self._compact(self._vine_box_text(box)) != target:
                continue
            cx, cy = self._vine_box_center(box)
            nx, ny = cx / sx, cy / sy
            in_offer_slot = any(
                gx - 300 <= nx <= gx + 90 and gy - 190 <= ny <= gy + 25
                for gx, gy in vine_rules.SHOP_GRID
            )
            if not in_offer_slot:
                matches.append(box)
        return matches[0] if len(matches) == 1 else None

    def _mark_knower_unsellable(self, name):
        for card in self._state.get("knowers") or []:
            if isinstance(card, dict) and card.get("name") == name:
                card["fated"] = True
                card["sellable"] = False
                break
        self._save_state()

    def _wait_knower_sold(self, before_count, before_money, expected_price):
        """点出售后轮询核对：知情者数量必须减 1，若已知售价则余额需对应增加。"""
        size = self._vine_frame_size()
        last = None
        for attempt in range(VINE_SHOP_BALANCE_RETRIES):
            self._safe_sleep(0.9 if attempt == 0 else 0.7)
            _frame, boxes, _texts = self._read_screen()
            view = vine_rules.parse_shop_view(boxes, size)
            if view is None:
                continue
            last = view
            count_ok = view.knower_count == before_count - 1
            money_ok = True
            if expected_price is not None and view.money is not None and before_money is not None:
                money_ok = view.money >= before_money + int(expected_price)
            elif expected_price is not None and view.money is None:
                money_ok = False
            if count_ok and money_ok:
                return view
        return last

    def _try_sell_knower(self, boxes, view, decision):
        """E_s 出售知情者核对流程：唯一卡框 → 弹窗核对非宿命/可卖 → 出售 → 核对槽位-1与余额。"""
        size = self._vine_frame_size()
        victim_name = decision.offer
        if not view.count_known or view.knower_count is None or view.knower_count <= 0:
            self.log_info("桌边服务：知情者计数不可见/为 0，放弃出售「%s」", victim_name)
            self._sell_aborted = True
            return False
        card_box = self._find_knower_card_box(boxes, victim_name, size)
        if card_box is None:
            self.log_info("桌边服务：未唯一识别到已持有知情者「%s」卡框，不点击出售", victim_name)
            self._sell_aborted = True
            return False
        before_count = int(view.knower_count)
        before_money = int(view.money) if view.money is not None else None
        self._click_box(card_box, f"知情者「{victim_name}」详情", 0.9)
        _frame, detail_boxes, _detail_texts = self._read_screen()
        info = vine_rules.parse_sell_dialog(detail_boxes, victim_name)
        if info.sellable is not True:
            self.log_info("桌边服务：出售核对未通过（%s），绝不点击出售", info.reason)
            if info.sellable is False and info.name_matched:
                self._mark_knower_unsellable(victim_name)
            if info.cancel_button_text:
                cancel_box = self._find_exact_box(detail_boxes, info.cancel_button_text)
                if cancel_box is not None:
                    self._click_box(cancel_box, "取消出售弹窗", 0.6)
            self._sell_aborted = True
            return False
        sell_box = self._find_exact_box(detail_boxes, info.sell_button_text)
        if sell_box is None:
            self.log_info("桌边服务：出售弹窗未唯一定位到「%s」按钮，放弃出售", info.sell_button_text)
            if info.cancel_button_text:
                cancel_box = self._find_exact_box(detail_boxes, info.cancel_button_text)
                if cancel_box is not None:
                    self._click_box(cancel_box, "取消出售弹窗", 0.6)
            self._sell_aborted = True
            return False
        self.log_info(
            "桌边服务：核对通过，出售知情者「%s」（售价=%s）以换取「%s」",
            victim_name, info.price if info.price is not None else "未知",
            (decision.effects or {}).get("replace_with", "?"),
        )
        self._click_box(sell_box, f"出售「{victim_name}」", 1.0)
        # 若弹出二次确认框（含卡名 + 确认/确定，且无宿命/禁卖），核对后再确认一次
        _frame, confirm_boxes, confirm_texts = self._read_screen()
        confirm_joined = "".join(confirm_texts)
        if any(word in confirm_joined for word in CONFIRM_TEXTS):
            if (self._compact(victim_name) not in confirm_joined
                    or any(bad in confirm_joined for bad in ("宿命", "无法卖出", "不可出售", "禁止卖出"))):
                self.log_info("桌边服务：二次确认框核对不通过，取消出售「%s」", victim_name)
                cancel_box = self._find_exact_box(confirm_boxes, CANCEL_TEXT)
                if cancel_box is not None:
                    self._click_box(cancel_box, "取消出售确认", 0.6)
                self._sell_aborted = True
                return False
            confirm_box = None
            for word in CONFIRM_TEXTS:
                confirm_box = self._find_exact_box(confirm_boxes, word)
                if confirm_box is not None:
                    break
            if confirm_box is None:
                self.log_info("桌边服务：二次确认框未唯一定位到确认按钮，放弃出售")
                self._sell_aborted = True
                return False
            self._click_box(confirm_box, f"确认出售「{victim_name}」", 1.0)
        after = self._wait_knower_sold(before_count, before_money, info.price)
        after_count = getattr(after, "knower_count", None) if after is not None else None
        after_money = getattr(after, "money", None) if after is not None else None
        count_ok = after_count == before_count - 1
        money_ok = True
        if info.price is not None and before_money is not None:
            money_ok = after_money is not None and after_money >= before_money + int(info.price)
        if not (count_ok and money_ok):
            self.log_info(
                "桌边服务：出售「%s」后未核实回执（知情者 %s→%s，线索 %s→%s，售价 %s）；"
                "不重复点击出售、本局不再卖卡",
                victim_name, before_count, after_count, before_money, after_money, info.price)
            self._sell_aborted = True
            return False
        state = self._state
        knowers = state.get("knowers") or []
        removed = False
        new_knowers = []
        for card in knowers:
            if not removed and isinstance(card, dict) and card.get("name") == victim_name:
                removed = True
                continue
            new_knowers.append(card)
        state["knowers"] = new_knowers
        state.setdefault("sold", []).append(victim_name)
        self._sells_done = int(getattr(self, "_sells_done", 0)) + 1
        state["sells_done"] = self._sells_done
        self._save_state()
        self.log_info("桌边服务：已核实出售「%s」，知情者 %s→%s，线索 %s→%s",
                      victim_name, before_count, after_count, before_money, after_money)
        return True

    def _wait_shop_balance(self, expected):
        """点购买后轮询余额是否恰好变成 expected（拉格动画会短暂遮住商店；不重复点击）。"""
        size = self._vine_frame_size()
        last = None
        for attempt in range(VINE_SHOP_BALANCE_RETRIES):
            self._safe_sleep(0.9 if attempt == 0 else 0.7)
            _frame, boxes, _texts = self._read_screen()
            view = vine_rules.parse_shop_view(boxes, size)
            if view is None:
                continue
            last = view
            if view.money == expected:
                return view
        return last

    def _handle_shop(self, boxes, texts, only_advise):
        size = self._vine_frame_size()
        view = vine_rules.parse_shop_view(boxes, size)
        if view is None:
            for _ in range(4):
                self._safe_sleep(0.6)
                _frame, boxes, _new_texts = self._read_screen()
                view = vine_rules.parse_shop_view(boxes, size)
                if view is not None:
                    break
        if view is None:
            self._fail_with_evidence(
                "桌边服务页读数缺失（未解析到「桌边服务」/商品/计数），未购买",
                "vine_shop_view_missing")
        state = self._state
        self._sync_known_list(state, "knowers", view.knower_count, view.knower_max,
                              {"id": "named", "name": vine_rules.UNKNOWN_KNOWER_PLACEHOLDER})
        self._sync_known_list(state, "seals", view.seal_count, view.seal_max, "未知印章")
        allow_sell = (self._cfg_bool("Allow Sell Knower", False)
                      and not bool(getattr(self, "_sell_aborted", False)))
        sell_min_gain = max(1, self._cfg_int("Sell Knower Min Gain", vine_rules.E_S_MIN_SELL_GAIN))
        max_sells = max(0, self._cfg_int("Max Sells Per Run", vine_rules.E_S_MAX_SELLS_PER_RUN))
        if only_advise:
            decision = vine_rules.decide_shop(
                state, role_id=self._role_id or None, offers=view.offers, money=view.money,
                strategy=self._strategy_name(), allow_reroll=False, count_known=view.count_known,
                allow_sell=allow_sell, sell_min_gain=sell_min_gain,
                sells_done=int(getattr(self, "_sells_done", 0)), max_sells=max_sells)
            self.log_info(
                "只看建议：桌边服务 线索=%s 知情者=%s/%s 印章=%s/%s 商品=%s → 建议 %s %s",
                view.money, view.knower_count, view.knower_max, view.seal_count,
                view.seal_max, [(o.name, o.cost) for o in view.offers],
                decision.action, decision.offer or decision.reason)
            raise VineStop("只看建议：商店未购买、未出售、未刷新")
        for _step in range(VINE_SHOP_MAX_STEPS):
            _frame, boxes, _texts = self._read_screen()
            view = vine_rules.parse_shop_view(boxes, size)
            if view is None:
                self._fail_with_evidence(
                    "购买过程中桌边服务页读数消失（可能已离开商店），停止购买",
                    "vine_shop_view_lost")
            self._sync_known_list(state, "knowers", view.knower_count, view.knower_max,
                                  {"id": "named", "name": vine_rules.UNKNOWN_KNOWER_PLACEHOLDER})
            self._sync_known_list(state, "seals", view.seal_count, view.seal_max, "未知印章")
            if view.money is None:
                self.log_info("桌边服务：秘密线索余额未识别，本轮不购买（不猜余额）")
                break
            allow_sell_now = (allow_sell and not bool(getattr(self, "_sell_aborted", False)))
            decision = vine_rules.decide_shop(
                state, role_id=self._role_id or None, offers=view.offers, money=view.money,
                strategy=self._strategy_name(), allow_reroll=False, count_known=view.count_known,
                allow_sell=allow_sell_now, sell_min_gain=sell_min_gain,
                sells_done=int(getattr(self, "_sells_done", 0)), max_sells=max_sells)
            if decision.action == "sell":
                sold = self._try_sell_knower(boxes, view, decision)
                if not sold:
                    break
                continue
            if decision.action == "refresh":
                self.log_info("桌边服务：策略建议刷新商品，但流程固定不刷新商店，跳过")
                break
            if decision.action != "buy":
                self.log_info("桌边服务：%s", decision.reason)
                break
            offer = next((item for item in view.offers
                          if item.name == decision.offer and item.cost == decision.cost), None)
            if offer is None:
                self.log_info("桌边服务：商品 %s 价格已变化/消失，不点击，结束本轮购买",
                              decision.offer)
                break
            money_before = int(view.money)
            expected = money_before - decision.cost
            self.log_info("桌边服务：购买 %s（%s，权重 %s）花费 %s；线索 %s → %s",
                          offer.name, decision.kind, decision.weight, decision.cost,
                          money_before, expected)
            buy_box = self._shop_button_box(offer, size)
            self._ensure_foreground()
            self.click(buy_box, after_sleep=1.1)
            after = self._wait_shop_balance(expected)
            actual = getattr(after, "money", None) if after is not None else None
            if actual != expected:
                self.log_info(
                    "桌边服务：购买 %s 后线索余额未确认（期望 %s，实际 %s）；不重复点击、结束本轮购买",
                    offer.name, expected, actual)
                break
            self._record_purchase(state, decision, offer_desc=getattr(offer, "desc", None))
            self._save_state()
            self.log_info("桌边服务：已核实购买 %s，剩余秘密线索 %s", offer.name, actual)
        _frame, boxes, _texts = self._read_screen()
        next_box = self._find_exact_box(boxes, NEXT_ROUND_TEXT)
        if next_box is None:
            self._fail_with_evidence("桌边服务页未唯一识别到「下一回合」按钮，未点击",
                                     "vine_shop_next_missing")
        self._click_box(next_box, "下一回合", 1.0)
        self._wait_leave_page("shop", "点击「下一回合」后仍停留在桌边服务页",
                              "vine_shop_next_failed")

    # ---------------- 结算 / 领奖 / 失败重试 ----------------

    def _wait_claim_receipt(self, stamina_before, cost):
        timeout = max(2.0, self._cfg_float("Vine Claim Timeout", 12))
        deadline = time.time() + timeout
        while True:
            self._safe_sleep(0.6)
            _frame, _boxes, texts = self._read_screen()
            joined = "".join(texts)
            if "已获得" in joined:
                return f"已获得浮层（点击前行程 {stamina_before}）"
            pair = vine_rules.parse_stamina(texts)
            if pair is not None and pair[0] <= int(stamina_before) - int(cost):
                return f"行程 {stamina_before}→{pair[0]}（消耗 {int(stamina_before) - pair[0]}）"
            page = vine_rules.classify_page(texts)
            if page == "character":
                return "领奖后回到角色选择页"
            if page == "reward" and "领取奖励" not in joined and any(
                    word in joined for word in ("退出", "重新挑战", "跳过")):
                return "领奖后进入结算选项页（领取奖励已消失）"
            if time.time() >= deadline:
                return None

    def _claim_reward(self, boxes, decision, stamina_pair, mult_boxes=None):
        claim_box = self._find_exact_box(boxes, decision.target_text)
        if claim_box is None:
            self._fail_with_evidence("结算页未唯一识别到「领取奖励」按钮，未点击",
                                     "vine_claim_button_missing")
        self._assert_claim_journal_clear()
        stamina_before = stamina_pair[0] if stamina_pair else None
        claim_count = max(1, int(decision.claim_count or 1))
        cost = int(decision.stamina_cost or (claim_count * vine_rules.STAMINA_PER_REWARD))
        reserve = max(0, self._cfg_int("Claim Reserve Stamina", 0))
        if stamina_before is None or int(stamina_before) < cost + reserve:
            self._fail_with_evidence(
                f"领奖前行程不足/未识别（行程={stamina_before}，需要 {cost}，预留 {reserve}），未点击",
                "vine_claim_stamina_unverified")
        if claim_count > 1:
            mult_box = (mult_boxes or {}).get(claim_count)
            if mult_box is None:
                self._fail_with_evidence(
                    f"目标领奖倍数 x{claim_count} 未在结算页识别到唯一按钮，拒绝盲点",
                    "vine_claim_multiplier_missing")
            self._click_box(mult_box, f"领奖倍数 x{claim_count}", 0.7)
            _frame, boxes, after_texts = self._read_screen()
            claim_box = self._find_exact_box(boxes, decision.target_text)
            if claim_box is None:
                self._fail_with_evidence(
                    f"切换倍数 x{claim_count} 后未唯一识别到「领取奖励」按钮，未点击",
                    "vine_claim_button_missing")
            shown_cost = vine_rules.parse_reward_cost(after_texts)
            if shown_cost is not None and shown_cost != cost:
                self._fail_with_evidence(
                    f"切换倍数 x{claim_count} 后页面显示消耗 {shown_cost} ≠ 预期 {cost}，拒绝点击",
                    "vine_claim_cost_mismatch")
        else:
            all_texts = [self._compact(self._vine_box_text(b)) for b in boxes]
            shown_cost = vine_rules.parse_reward_cost(all_texts)
            if shown_cost is not None and shown_cost != cost:
                self._fail_with_evidence(
                    f"领奖页显示消耗 {shown_cost} ≠ 预期 {cost}，拒绝点击",
                    "vine_claim_cost_mismatch")
        token = self._begin_claim(
            module_id="vine",
            action_id="claim_vine_reward",
            expected_page="红藤秘弈结算奖励页",
            target_key="领取奖励",
            expected_effect=(
                f"领取 {claim_count} 份奖励消耗 {cost} 行程"
                f"（x{claim_count}，回执：已获得浮层/行程减少 {cost}/进入下一步）"),
        )
        try:
            self._ensure_foreground()
            self.click(claim_box, after_sleep=1.0)
        except Exception:
            self._mark_claim_uncertain(token, "点击「领取奖励」过程中抛出异常，结果未知")
            raise
        receipt = self._wait_claim_receipt(stamina_before, cost)
        if receipt is None:
            self._mark_claim_uncertain(
                token,
                f"点击「领取奖励」后未核实回执（点击前行程 {stamina_before}，期望减少 {cost}）")
            self._fail_with_evidence(
                "红藤秘弈领奖后未核实回执（未见「已获得」/行程减少/页面跳转），待核验记录保留，不重复点击",
                "vine_claim_unverified")
        self._confirm_claim(token, receipt)
        self._claims_done += claim_count
        self._stamina_spent = int(getattr(self, "_stamina_spent", 0)) + cost
        self.log_info("红藤秘弈领奖核验通过：%s（x%s，消耗 %s，本次运行已领 %s 份）",
                      receipt, claim_count, cost, self._claims_done)

    def _handle_result_page(self, boxes, texts, only_advise):
        joined = "".join(texts)
        won_flag = None
        if "失败" in joined:
            won_flag = False
        elif any(word in joined for word in ("跳过", "领取奖励")):
            won_flag = True
        if only_advise:
            self.log_info("只看建议：结算页未点击（文本: %s）", " | ".join(texts)[:140])
            raise VineStop("只看建议：保留当前结算页")
        stamina_pair = vine_rules.parse_stamina(texts)
        stamina = stamina_pair[0] if stamina_pair else None
        mult_boxes = vine_rules.parse_reward_multipliers(boxes, self._vine_frame_size())
        available_mults = sorted({1, *mult_boxes.keys()})
        mult_mode = vine_rules.normalize_multiplier_mode(
            self.config.get("Claim Reward Multiplier", "1"))
        auto_downgrade = self._cfg_bool("Adjust Multiplier By Balance", True)
        reserve = max(0, self._cfg_int("Claim Reserve Stamina", 0))
        decision = vine_rules.decide_result(
            texts, won=won_flag,
            auto_retry=self._cfg_bool("Auto Retry On Fail", True),
            retries=self._retries,
            max_retries=max(0, self._cfg_int("Max Retries", 5)),
            auto_claim=self._cfg_bool("Claim Rewards", False),
            max_claim=max(0, self._cfg_int("Max Claim Count", 0)),
            claims_done=self._claims_done,
            stamina=stamina,
            multiplier=mult_mode,
            auto_downgrade=auto_downgrade,
            reserve_stamina=reserve,
            available_multipliers=available_mults,
        )
        self.log_info("结算页：%s → %s「%s」（%s）", " | ".join(texts)[:140],
                      decision.action, decision.target_text, decision.reason)
        if decision.action == "stats_continue":
            self._handle_continue(boxes, texts, only_advise, "失败统计页")
            self._wait_leave_page("fail_stats", "失败统计页点空白后仍停留",
                                  "vine_fail_stats_stuck")
            return "continue"
        if decision.action == "retry":
            box = self._find_exact_box(boxes, decision.target_text)
            if box is None:
                self._fail_with_evidence(
                    f"失败页未唯一识别到「{decision.target_text}」按钮，未重试",
                    "vine_retry_button_missing")
            self._retries += 1
            self._total_retries = int(getattr(self, "_total_retries", 0)) + 1
            self._state = vine_rules.new_run_state(
                self._state, role_id=self._role_id or None, strategy=self._strategy_name())
            self._state["in_progress"] = True
            self._save_state()
            self._won_wait = 0
            self._sells_done = 0
            self._sell_aborted = False
            self._last_action_sig = None
            self._settled_sig = None
            self._click_box(box, "重新挑战", 1.2)
            self._wait_for(
                lambda page, b, t: page in ("table", "round_start", "final_round", "shop",
                                            "tutorial", "refill"),
                self._ui_timeout(), "点击「重新挑战」后未进入牌桌", "vine_retry_not_started")
            return "retry"
        if decision.action == "claim":
            self._claim_reward(boxes, decision, stamina_pair, mult_boxes=mult_boxes)
            self._games_finished += 1
            self._retries = 0
            self._mark_match_finished()
            return "done"
        if decision.action in ("skip", "exit"):
            box = self._find_exact_box(boxes, decision.target_text)
            if box is None:
                self._fail_with_evidence(
                    f"结算页未唯一识别到「{decision.target_text}」按钮，未点击",
                    "vine_result_button_missing")
            self._games_finished += 1
            self._retries = 0
            self._click_box(box, decision.target_text, 1.0)
            self._mark_match_finished()
            return "done"
        self._fail_with_evidence(f"结算页无法确认安全动作：{decision.reason}",
                                 "vine_result_unconfirmed")

    def _return_to_character_page(self):
        """结算后回角色选择页：只点「退出/跳过」类按钮，绝不点「领取奖励」。"""
        deadline = time.time() + max(self._ui_timeout(), 10)
        for _ in range(VINE_RETURN_ATTEMPTS):
            _frame, boxes, texts = self._read_screen()
            page = vine_rules.classify_page(texts)
            if page == "character":
                return
            if page == "tutorial":
                self._handle_tutorial(boxes, texts, False)
                continue
            if page == "refill":
                self._handle_refill(boxes, texts, False)
                return
            if page == "reward":
                decision = vine_rules.decide_result(texts, auto_retry=False, auto_claim=False)
                target = decision.target_text if decision.action in ("skip", "exit") else ""
                box = self._find_exact_box(boxes, target) if target else None
                if box is None:
                    box = self._find_exact_box(boxes, "退出")
                if box is None:
                    self._fail_with_evidence(
                        "结算后未识别到「退出/跳过」按钮，无法回到角色选择页",
                        "vine_return_character_failed")
                self._click_box(box, f"结算后返回「{self._vine_box_text(box)}」", 1.0)
                continue
            box = self._find_exact_box(boxes, "退出")
            if box is not None:
                self._click_box(box, "退出", 1.0)
                continue
            if time.time() >= deadline:
                self._fail_with_evidence(
                    f"未能回到红藤秘弈角色选择页（当前页面={page}）",
                    "vine_return_character_failed")
            self._safe_sleep(0.7)
        self._fail_with_evidence("多次尝试仍未能回到角色选择页", "vine_return_character_failed")

    # ---------------- 局内主循环 / 会话 ----------------

    def _play_one_match(self, only_advise=False):
        unknown_polls = 0
        while True:
            _frame, boxes, texts = self._read_screen()
            page = vine_rules.classify_page(texts)
            if page in ("shop", "round_start", "round_win", "final_round", "reward",
                        "fail_stats", "tutorial", "character"):
                self._last_action_sig = None
            if page == "tutorial":
                self._handle_tutorial(boxes, texts, only_advise)
            elif page == "refill":
                self._handle_refill(boxes, texts, only_advise)
            elif page == "fail_stats":
                self._handle_continue(boxes, texts, only_advise, "失败统计页")
                self._wait_leave_page("fail_stats", "失败统计页点空白后仍停留",
                                      "vine_fail_stats_stuck")
            elif page == "reward":
                outcome = self._handle_result_page(boxes, texts, only_advise)
                if outcome == "done":
                    return
            elif page == "final_round":
                self._handle_final_round(boxes, texts, only_advise)
            elif page == "shop":
                self._handle_shop(boxes, texts, only_advise)
            elif page == "round_start":
                self._handle_round_start(boxes, texts, only_advise)
            elif page == "round_win":
                self._handle_round_win(boxes, texts, only_advise)
            elif page == "table":
                self._handle_table_page(boxes, texts, only_advise)
            elif page == "character":
                self._games_finished += 1
                self._mark_match_finished()
                self.log_info("回到角色选择页，本局结束（已完成 %s 局）", self._games_finished)
                return
            else:
                unknown_polls += 1
                if unknown_polls > VINE_UNKNOWN_POLL_LIMIT:
                    self._fail_with_evidence(
                        f"红藤秘弈画面无法识别（页面=unknown；文本: {' | '.join(texts)[:180]}），停止并取证",
                        "vine_page_unknown")
                if unknown_polls == 1:
                    self.log_info("暂未识别到红藤秘弈页面，继续取帧观察: %s",
                                  " | ".join(texts)[:120])
                self._safe_sleep(0.7)
                continue
            unknown_polls = 0

    def _play_session(self):
        max_games = max(1, self._cfg_int("Max Games", 1))
        while self._games_finished < max_games:
            texts = self._read_screen()[2]
            page = vine_rules.classify_page(texts)
            if page == "character":
                self._select_character_page()
            elif (self._games_finished == 0 and self._state.get("in_progress")
                  and page in IN_MATCH_PAGES):
                self.log_info("从当前局中画面接手（页面=%s，沿用续局状态）", page)
            else:
                self._return_to_character_page()
                self._select_character_page()
            self._play_one_match(only_advise=False)
        self.log_info(
            "红藤秘弈完成：结束 %s 局（上限 %s），切角色 %s 次，失败重试 %s 次，"
            "本次领奖 %s 份（消耗行程 %s）",
            self._games_finished, max_games,
            int(getattr(self, "_roles_switched", 0)),
            int(getattr(self, "_total_retries", 0)),
            self._claims_done,
            int(getattr(self, "_stamina_spent", 0)),
        )

    def run(self):
        if not is_admin():
            raise TaskDisabledException(
                "白银之城的游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        if not self._cfg_bool("Run Vine Gambit", False):
            self.log_info("未启用红藤秘弈（Run Vine Gambit=False），跳过")
            return
        self._assert_claim_journal_clear()
        self._attach_game()
        only_advise = self._cfg_bool("Only Advise", False)
        self._load_or_init_state(self._target_role())
        if only_advise:
            self.log_info("只看建议模式：不导航、不选牌、不点击任何按钮，仅读取当前牌桌输出建议")
            try:
                self._play_one_match(only_advise=True)
            except VineStop as stop:
                self.log_info("红藤秘弈结束：%s", stop.reason)
            return
        try:
            if self._cfg_bool("Auto Navigate", True):
                self._ensure_main_world("红藤秘弈", "vine_not_main_world")
                self._navigate_to_vine_table()
            self._play_session()
        except VineStop as stop:
            self.log_info("红藤秘弈结束：%s", stop.reason)
        except TaskDisabledException:
            raise


class ScarletGambitFlowTask(VineFlowMixin, GameTaskBase):
    """红藤秘弈自动任务入口（默认关闭、任务页隐藏，已注册于 config.py 并接入一条龙）。

    - UI 面板精简为 10 个中文配置键（`启用红藤秘弈=False`、`领取奖励=False`、`最多领取份数=0` 等），
      经 `tasks/ui_config.py::vine_config_to_runtime` 映射内部英文键；
    - 导航/选角/选关已于 2026-12-24 实机取证，牌桌对局/商店/领奖仍仅离线验证（`live_verified=False`）。
    """

    evidence = EvidenceLevel.OFFLINE_VERIFIED
    live_verified = False

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="红藤秘弈",
            description="红藤秘弈自动闯关（未实机）",
            icon="layers",
            group="活动",
        )
        self.default_config.update({
            "启用红藤秘弈": False,
            "打牌策略": "经典策略",
            "满槽自动卖知情者换卡": False,
            "库拉蒂主动弃牌追同族": False,
            "关卡模式": "逐关推进",
            "最多局数": 1,
            "仅输出建议（不操作）": False,
            "失败自动重开": True,
            "领取奖励": False,
            "最多领取份数": 0,
            "领奖倍率": "单倍",
            "预留行程": 0,
        })
        self.config_description.update({
            "启用红藤秘弈": "独立运行开关（未实机校准，默认关闭）",
            "打牌策略": "局内出牌与商店策略",
            "满槽自动卖知情者换卡": "14 回合关卡槽满时评估出售非宿命低权知情者换更高权新卡（默认关闭）",
            "库拉蒂主动弃牌追同族": "角色库拉蒂开局主动弃牌追同族（精确组合期望，默认关闭）",
            "关卡模式": "逐关推进打满切下一角色，或重复当前关卡",
            "最多局数": "单次最多结束几局游戏",
            "仅输出建议（不操作）": "只读取当前牌桌并在日志输出策略建议，不点击任何按钮",
            "失败自动重开": "失败结算页自动点「重新挑战」重试",
            "领取奖励": "通关结算时是否消耗行程领取奖励（默认关闭，只点跳过退出）",
            "最多领取份数": "本次运行最多领取几份奖励（每份 5 行程）",
            "领奖倍率": "领奖时选择的倍率档位",
            "预留行程": "领奖时至少保留的行程余额",
        })
        if not hasattr(self, "config_type") or self.config_type is None:
            self.config_type = {}
        self.config_type.update({
            "打牌策略": {
                "type": "drop_down",
                "options": ["经典策略", "增强推演", "同色优先", "E_s 策略"],
                "sub_configs": {
                    "E_s 策略": ["满槽自动卖知情者换卡"],
                },
            },
            "关卡模式": {"type": "drop_down", "options": ["逐关推进", "重复当前关"]},
            "最多局数": {"min": 1, "max": 20, "step": 1},
            "领取奖励": {
                "sub_configs": {
                    True: ["最多领取份数", "领奖倍率", "预留行程"],
                },
            },
            "最多领取份数": {"min": 0, "max": 50, "step": 1},
            "领奖倍率": {"type": "drop_down", "options": ["单倍", "双倍", "三倍", "自动选最高"]},
            "预留行程": {"min": 0, "max": 300, "step": 5},
        })
        self.visible = False

    def run(self):
        enabled = self._cfg_bool("启用红藤秘弈", False) or self._cfg_bool("Run Vine Gambit", False)
        with merged_task_config(self, vine_config_to_runtime(self.config), {"Run Vine Gambit": enabled}):
            return super().run()



