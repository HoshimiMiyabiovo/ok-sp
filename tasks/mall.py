"""白银之城「商城月度采购」：主世界 ESC 商城 → 思绪兑换 → 思维砂砾 → 买满审视弹/解谜弹。

2026-12-20 使用者 7 张实机截图取证（脱敏夹具 `ok_templates/mall_*.png`）：
- 主世界 ESC → 菜单第一排右侧「商城」入口（OCR 文案「商城」，1919x1079 中心约
  (1247,481)）→ 商城页（默认「当期特选」，左侧栏「当期特选 / 启幕珍赏 / 礼包中心 /
  思绪兑换 / 哲石炼取」）；
- 点左侧「思绪兑换」→ 思绪兑换页（标题「商城 / 思绪兑换」+ 顶部「思维碎片 /
  **思维砂砾** / 晶体兑取」三个页签）。游戏显示「思维砂砾」（使用者口述「思维沙砾」）；
- 两个页签首排都卖「审视弹 / 解谜弹 / 演绎弹」，但下方独有物品完全不同：
  思维碎片页有「镜中你我之谜 / 孪生银河 / 馨西亚的特质 / 雷司的特质 / 库拉蒂的特质 /
  摩戈的特质 / 汀思黎的特质」；思维砂砾页有「《万物研究》入门篇/进阶篇/拓展篇/精通篇 /
  预谋的纸质书签 / 叙诡的蓝钢书签 / 演绎的镀金书签 / 溯源的晶石书签 / 精馏高温原液 /
  精馏冷凝原液 / 精馏电导原液」。页签判定**只看这些独有物品**的命中数
  （`tasks/mall_rules.py`：每页独有物品命中 >=2 且另一页 0 命中才采信；冲突/未知
  不点击切换、直接失败取证），不靠共享商品名或高亮；
- 当前在思维碎片页时点「思维砂砾」页签切换并重新按独有物品确认；已在思维砂砾页则
  不点页签；
- 只买「审视弹」和「解谜弹」，逐件点商品卡片 → 道具详情弹窗（「道具详情 / 商品名 /
  兑换数量：N / 消耗 / 限购:5/5 / 取消 / 确认」）→ 用加号按钮把兑换数量点到「买满」
  （目标数量 = 「限购:5/5」的剩余数，且必须等于滑条右端最大值「5」；两者任一读不清或
  不一致都不猜）→ 对照右上余额 >= 消耗 → 写 ActionJournal pending → 点「确认」→
  等「已获得」奖励浮层（顶部「已获得」+ 中间物品数量 + 底部「点击空白区域关闭」，
  数量必须等于购买数量）→ confirm 清账 → 点提示处关闭浮层 → 同一流程买第二件；
- **别的商品不买**：不点演绎弹/《万物研究》/书签/原液等任何其它卡片，不点左栏其它入口，
  不切「思维碎片/晶体兑取」，不点道具详情的减号/双箭头按钮；
- 每次「确认」购买前写 ActionJournal（`module_id="mall_monthly"`，`action_id="buy_audit"`
  / `"buy_puzzle"`）；回执缺失/数量不符/异常都 mark_uncertain 保留 pending 并失败，
  不重复点击；浮层关闭后若回退到商城首页，下次购买前会重新走「思绪兑换 → 思维砂砾」；
- 结束后 ESC 逐级退回并确认主世界（最多 4 次）；
- 使用说明：限购**每月 1 号刷新**；默认作为一条龙启动时的月度状态检测步骤（本月未购才执行），
  不每天重复进入商城。

2026-12-20 晚起按使用者要求并入一条龙启动检测：
- 不再单独占任务页/不再做成触发任务；改为一条龙（`OneDragonTask`）配置页最前面的
  `商城月度采购` 开关（兼容旧 `Run Mall Monthly`，默认开）。一条龙启动时先检测
  `configs/mall-monthly-state.json` 的 `purchased_month`：本月尚未成功采购 → 自动走同一套
  购买流程（仍走 `_attach_game` / 输入守卫 / 账本 / 回执核验），成功后写入当前月份；
  本月已采购 → 直接跳过，不打开商城、不点击；关闭该开关则完全不做商城步骤；
- 失败（含取证失败）不写月份，下一次运行一条龙会重新检测执行（仍受 ActionJournal pending 门控）；
- 同月想强制重跑：人工删除 `configs/mall-monthly-state.json`；
- `MallMonthlyTask` 退居 `visible=False` 的调试壳（单独手跑时无条件走流程、不读写月度状态）；
  任务页不再有独立「商城月度采购」入口。限购每月 1 号刷新，仍不放进每日日常步骤顺序里的
  待办/邮箱/地产/清体力/侦探行令列，只作为一条龙启动时的附带月度检测。
"""

import json
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

from ok import Box, TaskDisabledException
from ok.util.process import is_admin

from tasks import mall_rules
from tasks.game_base import DEFAULT_MAIN_WORLD_FEATURES, GameTaskBase
from tasks.mail import ESC_MENU_MARKER_TEXTS
from tasks.task_ui import apply_task_ui

# ESC 菜单入口 / 商城页 / 思绪兑换页 OCR 文案（实机截图 2026-12-20）
MALL_ENTRY_TEXT = "商城"
MALL_TITLE_TEXT = "商城"
THOUGHT_EXCHANGE_TEXT = "思绪兑换"
# 顶部三个页签（游戏显示「思维砂砾」；「思维沙砾」是使用者口述写法，兼容 OCR/口述别名）
THOUGHT_TAB_TEXTS = ("思维碎片", "思维砂砾", "晶体兑取")
THOUGHT_GRAVEL_TEXT = "思维砂砾"
THOUGHT_GRAVEL_TAB_ALIASES = ("思维砂砾", "思维沙砾")
# 道具详情弹窗
ITEM_DETAIL_TITLE_TEXT = "道具详情"
QUANTITY_LABEL_TEXT = "兑换数量"
LIMIT_LABEL_TEXT = "限购"
CONFIRM_TEXT = "确认"
CANCEL_TEXT = "取消"
# 「已获得」奖励浮层（与邮箱领取同一套浮层；点底部提示关闭）
REWARD_OVERLAY_TEXT = "已获得"
REWARD_CLOSE_HINT = "点击空白区域关闭"
# 只买这两件，顺序按截图（审视弹 → 解谜弹）；其它商品一律不点
MALL_TARGETS = (("审视弹", "buy_audit"), ("解谜弹", "buy_puzzle"))
MALL_JOURNAL_MODULE = "mall_monthly"
# 加号按钮模板（源图 ok_templates/mall_puzzle_dialog.png，bbox (1268,621,40,40)，
# 圆钮圆心约 (1288,641)；导出 assets/templates/mall_quantity_plus_1918x1078_1268_621.png）
MALL_PLUS_FEATURE = "mall_quantity_plus"
MALL_PLUS_THRESHOLD = 0.80
# 月度检测状态（上次成功采购的月份）
MALL_STATE_FILENAME = "mall-monthly-state.json"

# 屏上区域（1920x1080 设计坐标；按帧实际尺寸等比缩放）
# ESC 菜单「商城」文字框实机 (1225,470)-(1269,492)
MALL_MENU_REGION = (1050, 430, 1650, 520)
# 商城页左侧栏「思绪兑换」文字框实机 (94,393)-(200,426)
MALL_SIDEBAR_REGION = (40, 350, 300, 470)
# 思绪兑换页顶部页签行实机 y=133..163、x=344..898
THOUGHT_TAB_REGION = (300, 110, 950, 190)
# 商品卡片名称（只取内容区，避免左侧栏/顶部区域误命中）
MALL_CARD_REGION = (270, 300, 1800, 850)
# 「已售罄」标记（2026-12-21 实机：限购耗尽的商品会挪到列表末尾、名称被「已售罄」覆盖，
# 卡片可能落到 y≈936，所以搜索区比 MALL_CARD_REGION 更高；x 仍从 270 起避开左侧栏）
SOLD_OUT_TEXT = "已售罄"
MALL_SOLD_OUT_REGION = (270, 180, 1900, 1080)
# 商品名缺失但看到「已售罄」时，再读几帧复核（防 OCR 瞬时漏读商品名）
MALL_SOLD_OUT_RECHECKS = 2
# 道具详情弹窗整体区域
DIALOG_REGION = (400, 230, 1520, 830)
# 弹窗内商品名（实机「审视弹」框 (838,333)-(930,369)）
DIALOG_NAME_REGION = (760, 300, 1100, 390)
# 弹窗内消耗数值（实机「300」/「60」框 x≈1335..1391、y≈577..605）
DIALOG_COST_REGION = (1290, 555, 1420, 615)
# 滑条右端最大值（实机「5」框约 (1231,630)-(1249,652)；当前数量在左侧，不在本区）
DIALOG_SLIDER_MAX_REGION = (1200, 615, 1270, 670)
# 右上角货币余额（实机「1665」框 (1803,48)-(1865,75)）
DIALOG_BALANCE_REGION = (1680, 20, 1900, 105)
# 「已获得」浮层中间物品数量（实机「5」框 (947,648)-(968,663)）
REWARD_COUNT_REGION = (760, 560, 1160, 740)

UI_TIMEOUT = 15
ESC_SETTLE_SEC = 1.5
MAX_ESC_RETRIES = 3
MAX_EXIT_ESCAPES = 4
TAB_SETTLE_SEC = 1.2
DIALOG_SETTLE_SEC = 1.0
QUANTITY_SETTLE_SEC = 0.8
CONFIRM_SETTLE_SEC = 1.2
OVERLAY_SETTLE_SEC = 1.2
DIALOG_POLL_SEC = 0.6
RESULT_POLL_SEC = 0.6
MALL_PURCHASE_TIMEOUT = 8
# 页签切换：最多 3 次读取（含切换后复核），即最多点 2 次页签
MAX_TAB_SWITCH_ATTEMPTS = 3
# 加号点击上限（本月限购 5，只需 4 次；留足余量防止死循环）
MAX_PLUS_CLICKS = 10

MALL_DEFAULT_CONFIG = {
    "Main World Features": DEFAULT_MAIN_WORLD_FEATURES,
    "Main World Threshold": 0.70,
    "UI Timeout": UI_TIMEOUT,
    "Mall Purchase Timeout": MALL_PURCHASE_TIMEOUT,
}

MALL_CONFIG_DESCRIPTION = {
    "Mall Purchase Timeout": (
        "点击道具详情「确认」后等待「已获得」奖励浮层回执的秒数（默认 8；没识别到浮层、"
        "数量不符或关闭浮层后未回到商城页都会保留 ActionJournal pending 并失败，不重复点击）"
    ),
}


def current_month_key(now=None):
    """当前本地月份键（YYYY-MM）；测试可注入 now。"""

    now = datetime.now() if now is None else now
    return f"{now.year:04d}-{now.month:02d}"


def load_purchased_month(path):
    """读取上次成功采购月份；文件缺失/损坏/格式不对都当作没有记录。"""

    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    month = data.get("purchased_month")
    return month if isinstance(month, str) else ""


def save_purchased_month(path, month):
    """原子写入上次成功采购月份（失败由调用方决定是否告警）。"""

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "purchased_month": str(month),
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


@dataclass
class MallDialogView:
    """道具详情弹窗读数（缺项为 None；完整且一致才允许继续）。"""

    item_name: Optional[str] = None
    quantity: Optional[int] = None
    limit_remaining: Optional[int] = None
    limit_total: Optional[int] = None
    slider_max: Optional[int] = None
    cost: Optional[int] = None
    balance: Optional[int] = None
    confirm_box: Optional[Box] = None
    cancel_box: Optional[Box] = None

    @property
    def complete(self):
        return (self.item_name is not None and self.quantity is not None
                and self.limit_remaining is not None and self.limit_total is not None
                and self.slider_max is not None and self.cost is not None
                and self.balance is not None and self.confirm_box is not None
                and self.cancel_box is not None)

    @property
    def max_quantity(self):
        return mall_rules.max_purchase_quantity(self.limit_remaining, self.slider_max)


class MallFlowMixin:
    """商城月度采购子流程：主世界 → ESC 商城 → 思绪兑换 → 思维砂砾 → 买满两件 → 回主世界。

    宿主类需要提供 GameTaskBase 的公共工具（前台/取帧/点击/发送按键/OCR/模板匹配/
    失败取证/配置读取/ActionJournal）。OneDragonTask 与 MallMonthlyTask 均满足。
    """

    def _purchase_monthly_mall(self):
        """执行一次月度商城采购，返回结果描述字符串。"""
        self.log_info("商城月度采购：只买思维砂砾页的审视弹和解谜弹（每月1号刷新限购）")
        self._open_mall_from_main_world()
        self._ensure_thought_gravel_page()
        results = []
        for item_name, action_id in MALL_TARGETS:
            results.append(self._purchase_mall_item(item_name, action_id))
        self._leave_mall_to_main_world()
        return "；".join(results)

    # ---------------- 月度检测（一条龙启动时调用 / 调试注入状态路径） ----------------

    def _mall_state_path(self):
        override = getattr(self, "mall_state_path", None)
        if override is not None:
            return Path(override)
        config = getattr(self, "config", None)
        config_file = getattr(config, "config_file", None)
        if config_file:
            return Path(config_file).parent / MALL_STATE_FILENAME
        return Path("configs") / MALL_STATE_FILENAME

    def _mall_month_purchased(self, month):
        if getattr(self, "_mall_done_month", "") == month:
            return True
        if load_purchased_month(self._mall_state_path()) == month:
            self._mall_done_month = month
            return True
        return False

    def _record_mall_month(self, month):
        self._mall_done_month = month
        try:
            save_purchased_month(self._mall_state_path(), month)
        except Exception as exc:
            self.log_info(
                f"写入商城月度采购状态失败（本次会话内仍视为 {month} 已完成，重启后可能重查）: {exc}")

    def _run_mall_monthly_once(self):
        """一条龙启动时检测并执行一次月度采购；返回摘要文本。

        当月（本地系统月份）已在状态文件记录为成功采购 → 只打日志并跳过；否则走完整购买
        流程，成功后才写月份（失败/异常不写，下次一条龙会重新检测）。
        """

        month = current_month_key()
        if self._mall_month_purchased(month):
            self.log_info(f"商城月度采购：{month} 本月已采购，跳过（不打开商城）")
            return f"商城月度采购 {month} 已采购（跳过）"
        self.log_info(
            f"商城月度采购：{month} 本月尚未采购，开始执行（ESC 商城 → 思绪兑换 → 思维砂砾 → "
            "买满审视弹/解谜弹）")
        result = self._purchase_monthly_mall()
        self._record_mall_month(month)
        self.log_info(f"商城月度采购（{month}）完成：{result}")
        return f"商城月度采购完成（{result}）"

    # ---------------- ESC 菜单 → 商城页 ----------------

    def _open_mall_from_main_world(self):
        self._open_mall_esc_menu()
        self._open_mall_page_from_menu()

    def _open_mall_esc_menu(self):
        self._ensure_foreground()
        self.log_info("按 ESC 打开菜单（商城月度采购）")
        self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
        if self._wait_mall_esc_menu():
            return
        for attempt in range(1, MAX_ESC_RETRIES):
            self.log_info(
                f"还没识别到 ESC 菜单，再按一次 ESC（第 {attempt}/{MAX_ESC_RETRIES - 1} 次重试）")
            self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
            if self._wait_mall_esc_menu():
                return
        self._fail_with_evidence(
            f"按 ESC 后未能识别到 ESC 菜单（未同时命中「{'」「'.join(ESC_MENU_MARKER_TEXTS)}」）",
            "mall_esc_menu_failed")

    def _wait_mall_esc_menu(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            boxes = self._mall_ocr(self.frame)
            if all(self._mall_has_exact(boxes, text) for text in ESC_MENU_MARKER_TEXTS):
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    def _open_mall_page_from_menu(self):
        self._foreground_frame()
        frame = self.frame
        boxes = self._mall_ocr(frame)
        entry = self._find_mall_menu_entry_box(boxes, frame)
        if entry is None:
            self._fail_with_evidence(
                f"ESC 菜单里未识别到入口「{MALL_ENTRY_TEXT}」，不猜测坐标",
                "mall_menu_entry_missing")
        self.log_info(f"点击 ESC 菜单入口「{entry.name}」: {entry}")
        self._ensure_foreground()
        self.click(entry, after_sleep=ESC_SETTLE_SEC)
        if not self._wait_mall_shell():
            self._fail_with_evidence(
                f"点击 ESC 菜单「{MALL_ENTRY_TEXT}」后未进入商城页（未同时识别到"
                f"「{MALL_TITLE_TEXT}」「{THOUGHT_EXCHANGE_TEXT}」）", "mall_home_failed")
        self.log_info("已进入商城页")

    def _wait_mall_shell(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            boxes = self._mall_ocr(self.frame)
            if self._is_mall_shell(boxes):
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    # ---------------- 思绪兑换页 / 思维砂砾页签 ----------------

    def _open_thought_exchange_page(self):
        self._foreground_frame()
        frame = self.frame
        boxes = self._mall_ocr(frame)
        if self._is_thought_exchange_page(boxes):
            self.log_info("已停在思绪兑换页")
            return
        entry = self._find_thought_exchange_entry_box(boxes, frame)
        if entry is None:
            self._fail_with_evidence(
                f"商城页左侧未识别到「{THOUGHT_EXCHANGE_TEXT}」入口，无法进入思绪兑换页",
                "mall_thought_entry_missing")
        self.log_info(f"点击左侧入口「{entry.name}」: {entry}")
        self._ensure_foreground()
        self.click(entry, after_sleep=ESC_SETTLE_SEC)
        if not self._wait_thought_exchange_page():
            self._fail_with_evidence(
                f"点击「{THOUGHT_EXCHANGE_TEXT}」后未进入思绪兑换页（未同时识别到"
                f"「{MALL_TITLE_TEXT}」「{THOUGHT_EXCHANGE_TEXT}」与顶部页签）",
                "mall_thought_page_failed")
        self.log_info("已进入思绪兑换页")

    def _wait_thought_exchange_page(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            boxes = self._mall_ocr(self.frame)
            if self._is_thought_exchange_page(boxes):
                return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(1)

    def _ensure_thought_gravel_page(self):
        self._open_thought_exchange_page()
        self._select_thought_gravel_tab()

    def _select_thought_gravel_tab(self):
        """确认/切换到思维砂砾页：只按两页独有物品判定，不靠页签文字/高亮/共享商品名。"""
        for attempt in range(1, MAX_TAB_SWITCH_ATTEMPTS + 1):
            tab, gravel_hits, shards_hits, boxes, frame = self._wait_thought_tab_state()
            if not self._is_thought_exchange_page(boxes):
                self._fail_with_evidence(
                    "准备切换页签时已不在思绪兑换页（商城/思绪兑换/顶部页签锚点缺失）",
                    "mall_thought_page_lost")
            self.log_info(
                f"思绪兑换页签判定（独有物品）：{tab or '未知/冲突'}"
                f"（思维砂砾独有 {gravel_hits} / 思维碎片独有 {shards_hits}）")
            if tab == "gravel":
                self.log_info("已确认在「思维砂砾」页（独有物品命中，且无思维碎片独有物品）")
                return
            if tab != "shards":
                self._fail_with_evidence(
                    "无法确认当前在「思维碎片」还是「思维砂砾」页（独有物品读数冲突或命中不足），"
                    "不点击任何页签", "mall_tab_unknown")
            tab_box = self._find_thought_gravel_tab_box(boxes, frame)
            if tab_box is None:
                self._fail_with_evidence(
                    f"当前在思维碎片页，但未识别到「{THOUGHT_GRAVEL_TEXT}」页签文字，不猜测坐标",
                    "mall_gravel_tab_missing")
            if attempt >= MAX_TAB_SWITCH_ATTEMPTS:
                break
            self.log_info(
                f"当前在思维碎片页，点击顶部页签「{tab_box.name}」"
                f"（第 {attempt}/{MAX_TAB_SWITCH_ATTEMPTS - 1} 次点击）: {tab_box}")
            self._ensure_foreground()
            self.click(tab_box, after_sleep=TAB_SETTLE_SEC)
        self._fail_with_evidence(
            f"点击「{THOUGHT_GRAVEL_TEXT}」页签 {MAX_TAB_SWITCH_ATTEMPTS - 1} 次后仍未识别到"
            "思维砂砾页独有物品（仍停留在思维碎片页或页面无响应），不继续购买",
            "mall_tab_switch_failed")

    def _wait_thought_tab_state(self, timeout=None):
        """轮询到页签可由独有物品判定（或页面/读数超时），返回最后一次读屏结果。"""
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        last = (None, 0, 0, [], self.frame)
        while True:
            self._foreground_frame()
            frame = self.frame
            boxes = self._mall_ocr(frame)
            if self._is_thought_exchange_page(boxes):
                tab, gravel_hits, shards_hits = self._thought_tab_state(boxes)
                last = (tab, gravel_hits, shards_hits, boxes, frame)
                if tab in ("gravel", "shards"):
                    return last
            else:
                last = (None, 0, 0, boxes, frame)
            if time.time() >= deadline:
                return last
            self._safe_sleep(0.8)

    # ---------------- 单件购买 ----------------

    def _purchase_mall_item(self, item_name, action_id):
        self._ensure_thought_gravel_page()
        item_box, sold_out = self._locate_target_card(item_name)
        if sold_out:
            self.log_info(
                f"思维砂砾页未识别到「{item_name}」商品名，但连续 {1 + MALL_SOLD_OUT_RECHECKS} 次"
                f"读到「{SOLD_OUT_TEXT}」标记（限购耗尽的商品名称会被覆盖），按本月已售罄跳过，不点击")
            return f"{item_name} 已售罄（跳过）"
        self._open_item_dialog(item_name, item_box)
        view = self._wait_dialog_view(item_name)
        if view is None or not view.complete:
            self._fail_with_evidence(
                f"打开「{item_name}」道具详情后 {self._ui_timeout()}s 内读数不完整"
                "（道具名称/兑换数量/限购/滑条最大值/消耗/余额/取消/确认任一缺失）",
                "mall_dialog_incomplete")
        self.log_info(f"「{item_name}」详情读数: {self._format_dialog_view(view)}")
        if self._mall_compact(view.item_name) != self._mall_compact(item_name):
            self._fail_with_evidence(
                f"打开的道具详情是「{view.item_name}」而不是「{item_name}」，未设置数量/未购买",
                "mall_dialog_wrong_item")
        target = view.max_quantity
        if target is None:
            self._fail_with_evidence(
                f"「{item_name}」限购剩余数（{view.limit_remaining}）与滑条最大值"
                f"（{view.slider_max}）不一致或不可读，不猜购买数量", "mall_quantity_conflict")
        if target <= 0:
            self.log_info(
                f"「{item_name}」当前可购买数量为 {target}（本月已无剩余限购），"
                "点击「取消」关闭详情，不购买")
            self._cancel_item_dialog(view)
            return f"{item_name} 可购买数量 0（跳过）"
        if view.quantity is None or view.quantity > target:
            self._fail_with_evidence(
                f"「{item_name}」当前兑换数量 {view.quantity} 超过可购买上限 {target}，未购买",
                "mall_quantity_unexpected")
        view = self._fill_quantity(item_name, view, target)
        if view.balance is None or view.cost is None or view.balance < view.cost:
            self._fail_with_evidence(
                f"「{item_name}」余额 {view.balance} 不足以支付消耗 {view.cost}，未购买",
                "mall_balance_insufficient")
        self._confirm_mall_purchase(item_name, view, target, action_id)
        return f"{item_name} x{target}（消耗 {view.cost}）"

    def _locate_target_card(self, item_name):
        """在当前（已确认是思维砂砾页的）网格里定位目标商品卡片。

        返回 ``(item_box, sold_out)``：命中商品名返回 ``(Box, False)``；商品名缺失但多帧都
        读到「已售罄」标记时按本月已售罄处理，返回 ``(None, True)``；既无商品名也无已售罄
        证据则失败取证 ``mall_item_missing``（不猜坐标、不点击）。
        """
        checks = 1 + MALL_SOLD_OUT_RECHECKS
        for attempt in range(1, checks + 1):
            if attempt > 1:
                self._safe_sleep(0.6)
            self._foreground_frame()
            frame = self.frame
            boxes = self._mall_ocr(frame)
            if not self._is_thought_exchange_page(boxes):
                self._fail_with_evidence(
                    "准备打开商品详情时不在思绪兑换页", "mall_thought_page_lost")
            tab, gravel_hits, shards_hits = self._thought_tab_state(boxes)
            if tab != "gravel":
                self._fail_with_evidence(
                    f"准备打开「{item_name}」时页签不是思维砂砾（独有物品判定={tab}，"
                    f"砂砾 {gravel_hits}/碎片 {shards_hits}），不点击商品",
                    "mall_wrong_tab_before_buy")
            item_box = self._find_item_box(boxes, item_name, frame)
            if item_box is not None:
                return item_box, False
            if not self._has_sold_out_marker(boxes, frame):
                self._fail_with_evidence(
                    f"思维砂砾页未识别到「{item_name}」商品卡片（只买指定两件，不猜坐标）",
                    "mall_item_missing")
        return None, True

    def _open_item_dialog(self, item_name, item_box):
        self.log_info(f"点击商品「{item_box.name}」: {item_box}")
        self._ensure_foreground()
        self.click(item_box, after_sleep=DIALOG_SETTLE_SEC)

    def _fill_quantity(self, item_name, view, target):
        """点击加号把兑换数量点到可购买上限，每次点击后重新取帧核对数量。"""
        current = view.quantity
        clicks = 0
        while current is not None and current < target:
            if clicks >= MAX_PLUS_CLICKS:
                self._fail_with_evidence(
                    f"「{item_name}」点击加号达到上限 {MAX_PLUS_CLICKS} 次仍未达到可购买数量 {target}",
                    "mall_plus_limit")
            plus_box = self._find_plus_button()
            if plus_box is None:
                self._fail_with_evidence(
                    f"「{item_name}」道具详情弹窗中未识别到加号按钮（模板 {MALL_PLUS_FEATURE}），"
                    "不猜测坐标设置数量", "mall_plus_missing")
            self.log_info(
                f"点击加号：{item_name} 兑换数量 {current} → 目标 {target}（第 {clicks + 1} 次）")
            self._ensure_foreground()
            self.click(plus_box, after_sleep=QUANTITY_SETTLE_SEC)
            clicks += 1
            after = self._wait_quantity_change(item_name, current)
            if after is None or not after.complete:
                self._fail_with_evidence(
                    f"点击加号后「{item_name}」道具详情读数不完整，未购买",
                    "mall_quantity_read_failed")
            if self._mall_compact(after.item_name) != self._mall_compact(item_name):
                self._fail_with_evidence(
                    f"点击加号后道具详情变成「{after.item_name}」而不是「{item_name}」，未购买",
                    "mall_dialog_wrong_item")
            new_quantity = after.quantity
            if new_quantity is None or new_quantity <= current:
                self._fail_with_evidence(
                    f"点击加号后「{item_name}」兑换数量没有增加（{current} → {new_quantity}），未购买",
                    "mall_plus_no_effect")
            if new_quantity > target:
                self._fail_with_evidence(
                    f"点击加号后「{item_name}」兑换数量 {new_quantity} 超过可购买上限 {target}，未购买",
                    "mall_plus_overshoot")
            view = after
            current = new_quantity
        if view.quantity != target:
            self._fail_with_evidence(
                f"「{item_name}」兑换数量 {view.quantity} 未达到可购买数量 {target}，未购买",
                "mall_quantity_not_max")
        return view

    def _confirm_mall_purchase(self, item_name, view, target, action_id):
        confirm = view.confirm_box
        if confirm is None:
            self._fail_with_evidence(
                f"「{item_name}」道具详情未识别到「{CONFIRM_TEXT}」按钮，未购买",
                "mall_confirm_missing")
        if view.max_quantity != target:
            self._fail_with_evidence(
                f"「{item_name}」确认前复核可购买数量变化（目标 {target}，当前 {view.max_quantity}），"
                "未购买", "mall_quantity_changed")
        if view.quantity != target:
            self._fail_with_evidence(
                f"「{item_name}」确认前兑换数量 {view.quantity} 未达到目标 {target}，未购买",
                "mall_quantity_not_max")
        if view.balance is None or view.cost is None or view.balance < view.cost:
            self._fail_with_evidence(
                f"「{item_name}」确认前余额 {view.balance} 不足以支付 {view.cost}，未购买",
                "mall_balance_insufficient")
        self._ensure_foreground()
        self._assert_claim_journal_clear()
        cx, cy = self._mall_center(confirm)
        token = self._begin_claim(
            module_id=MALL_JOURNAL_MODULE,
            action_id=action_id,
            expected_page=THOUGHT_EXCHANGE_TEXT,
            target_key=f"{item_name}@{round(cx)},{round(cy)}",
            expected_effect=(
                f"点击「{CONFIRM_TEXT}」购买「{item_name}」x{target}（消耗 {view.cost}）后"
                f"出现「{REWARD_OVERLAY_TEXT}」奖励浮层且数量为 {target}"),
        )
        self.log_info(
            f"点击「{CONFIRM_TEXT}」购买「{item_name}」x{target}（消耗 {view.cost}，"
            f"余额 {view.balance}）: {confirm}")
        try:
            self.click(confirm, after_sleep=CONFIRM_SETTLE_SEC)
        except Exception:
            self._mark_claim_uncertain(token, "点击道具详情「确认」过程中抛出异常，结果未知")
            raise
        seen, overlay_count = self._wait_purchase_result()
        timeout = self._cfg_float("Mall Purchase Timeout", MALL_PURCHASE_TIMEOUT)
        if not seen:
            self._mark_claim_uncertain(
                token,
                f"点击「确认」购买「{item_name}」x{target} 后 {timeout}s 内未识别到「{REWARD_OVERLAY_TEXT}」浮层")
            self._fail_with_evidence(
                f"点击「确认」后 {timeout}s 内未识别到「{REWARD_OVERLAY_TEXT}」奖励浮层"
                f"（{item_name} x{target}），不重复点击；已保留 ActionJournal pending",
                "mall_purchase_unconfirmed")
        if overlay_count != target:
            self._mark_claim_uncertain(
                token,
                f"「{item_name}」购买后「已获得」浮层数量（{overlay_count}）与目标 {target} 不符")
            self._fail_with_evidence(
                f"点击「确认」后识别到「{REWARD_OVERLAY_TEXT}」浮层，但物品数量"
                f"（{overlay_count}）与购买数量 {target} 不符；已保留 ActionJournal pending，不重复点击",
                "mall_purchase_count_mismatch")
        self._confirm_claim(
            token,
            f"点击「确认」购买「{item_name}」x{target} 后识别到「{REWARD_OVERLAY_TEXT}」浮层，"
            f"数量 {overlay_count}")
        self.log_info(f"「{item_name}」购买回执核验通过：已获得 x{overlay_count}")
        self._close_mall_reward_overlay()

    def _cancel_item_dialog(self, view):
        cancel = view.cancel_box
        if cancel is None:
            self._fail_with_evidence(
                "未识别到「取消」按钮，无法关闭道具详情", "mall_cancel_missing")
        self._ensure_foreground()
        self.log_info(f"点击「{CANCEL_TEXT}」关闭道具详情: {cancel}")
        self.click(cancel, after_sleep=DIALOG_SETTLE_SEC)
        deadline = time.time() + self._ui_timeout()
        while True:
            self._foreground_frame()
            boxes = self._mall_ocr(self.frame)
            if (not self._mall_has_containing(boxes, ITEM_DETAIL_TITLE_TEXT)
                    and (self._is_thought_exchange_page(boxes) or self._is_mall_shell(boxes))):
                return
            if time.time() >= deadline:
                self._fail_with_evidence(
                    f"点击「{CANCEL_TEXT}」后道具详情未关闭或未回到商城页", "mall_cancel_failed")
            self._safe_sleep(0.8)

    # ---------------- 读屏 / 点击辅助 ----------------

    def _wait_dialog_view(self, item_name, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        last = None
        while True:
            self._foreground_frame()
            frame = self.frame
            view = self._read_mall_dialog(frame, self._mall_ocr(frame))
            if view is not None:
                last = view
                if view.complete and self._mall_compact(view.item_name) == self._mall_compact(item_name):
                    return view
            if time.time() >= deadline:
                return last if (last is not None and last.complete) else None
            self._safe_sleep(DIALOG_POLL_SEC)

    def _wait_quantity_change(self, item_name, previous, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        last = None
        while True:
            self._foreground_frame()
            frame = self.frame
            view = self._read_mall_dialog(frame, self._mall_ocr(frame))
            if (view is not None and view.complete
                    and self._mall_compact(view.item_name) == self._mall_compact(item_name)):
                last = view
                if view.quantity != previous:
                    return view
            if time.time() >= deadline:
                return last
            self._safe_sleep(DIALOG_POLL_SEC)

    def _wait_purchase_result(self):
        """等待「已获得」浮层；返回 (是否看到浮层, 浮层物品数量或 None)。"""
        timeout = max(1.0, self._cfg_float("Mall Purchase Timeout", MALL_PURCHASE_TIMEOUT))
        deadline = time.time() + timeout
        overlay_seen = False
        while True:
            self._foreground_frame()
            frame = self.frame
            boxes = self._mall_ocr(frame)
            if self._is_reward_overlay(boxes):
                overlay_seen = True
                count = self._read_reward_count(boxes, frame)
                if count is not None:
                    return overlay_seen, count
            if time.time() >= deadline:
                return overlay_seen, None
            self._safe_sleep(RESULT_POLL_SEC)

    def _close_mall_reward_overlay(self):
        self._foreground_frame()
        boxes = self._mall_ocr(self.frame)
        hints = [box for box in boxes or [] if REWARD_CLOSE_HINT in self._mall_compact(box)]
        if not hints:
            self._fail_with_evidence(
                f"已识别到「{REWARD_OVERLAY_TEXT}」浮层，但未识别到底部提示"
                f"「{REWARD_CLOSE_HINT}」，不盲点关闭", "mall_reward_close_hint_missing")
        hint = max(hints, key=lambda box: box.y)
        self.log_info(f"点击「{hint.name}」关闭奖励浮层: {hint}")
        self._ensure_foreground()
        self.click(hint, after_sleep=OVERLAY_SETTLE_SEC)
        if not self._wait_mall_overlay_closed():
            self._fail_with_evidence(
                f"点击「{REWARD_CLOSE_HINT}」后「{REWARD_OVERLAY_TEXT}」浮层未关闭或未回到商城页",
                "mall_reward_close_failed")
        self.log_info("已关闭「已获得」奖励浮层")

    def _wait_mall_overlay_closed(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            boxes = self._mall_ocr(self.frame)
            if not self._is_reward_overlay(boxes):
                if self._is_thought_exchange_page(boxes) or self._is_mall_shell(boxes):
                    return True
            if time.time() >= deadline:
                return False
            self._safe_sleep(0.8)

    def _leave_mall_to_main_world(self):
        if not self._main_world_features():
            self.log_info("未配置 Main World Features，跳过返回主世界确认")
            return
        if self._wait_main_world(1):
            self.log_info("已确认在主世界")
            return
        for attempt in range(1, MAX_EXIT_ESCAPES + 1):
            self._ensure_foreground()
            self.log_info(f"按 ESC 退出商城/思绪兑换页（第 {attempt}/{MAX_EXIT_ESCAPES} 次）")
            self.send_key("esc", after_sleep=ESC_SETTLE_SEC)
            if self._wait_main_world(self._ui_timeout()):
                self.log_info("已确认回到主世界")
                return
        self._fail_with_evidence(
            "商城月度采购结束后未能确认回到主世界（主世界 HUD 特征未全部命中）",
            "mall_return_main_world_failed")

    # ---------------- OCR 扫读（真实 OCR / 夹具测试共用） ----------------

    def _mall_ocr(self, frame=None):
        frame = self.frame if frame is None else frame
        if frame is None:
            return []
        return self.ocr(frame=frame, log=False) or []

    @staticmethod
    def _mall_center(box):
        return box.x + box.width / 2, box.y + box.height / 2

    @staticmethod
    def _mall_scale(frame):
        height, width = frame.shape[:2]
        return width / 1920.0, height / 1080.0

    def _mall_region(self, region, frame):
        if frame is None:
            return region
        sx, sy = self._mall_scale(frame)
        x1, y1, x2, y2 = region
        return (x1 * sx, y1 * sy, x2 * sx, y2 * sy)

    @staticmethod
    def _mall_compact(box_or_text):
        text = getattr(box_or_text, "name", box_or_text)
        return re.sub(r"\s+", "", str(text or ""))

    def _mall_has_exact(self, boxes, text):
        target = self._mall_compact(text)
        return any(self._mall_compact(box) == target for box in boxes or [])

    def _mall_has_containing(self, boxes, text):
        target = self._mall_compact(text)
        return any(target in self._mall_compact(box) for box in boxes or [])

    def _is_mall_shell(self, boxes):
        return (self._mall_has_exact(boxes, MALL_TITLE_TEXT)
                and self._mall_has_exact(boxes, THOUGHT_EXCHANGE_TEXT))

    def _thought_tab_texts_present(self, boxes):
        present = 0
        if self._mall_has_exact(boxes, "思维碎片"):
            present += 1
        if any(self._mall_compact(box) in THOUGHT_GRAVEL_TAB_ALIASES for box in boxes or []):
            present += 1
        if self._mall_has_exact(boxes, "晶体兑取"):
            present += 1
        return present

    def _is_thought_exchange_page(self, boxes):
        return (self._mall_has_exact(boxes, MALL_TITLE_TEXT)
                and self._mall_has_exact(boxes, THOUGHT_EXCHANGE_TEXT)
                and self._thought_tab_texts_present(boxes) >= 2)

    def _thought_tab_state(self, boxes):
        texts = [str(box.name or "") for box in boxes or []]
        gravel_hits, shards_hits = mall_rules.unique_item_hits(texts)
        return mall_rules.thought_tab(texts), gravel_hits, shards_hits

    def _find_mall_menu_entry_box(self, boxes, frame=None):
        rect = self._mall_region(MALL_MENU_REGION, frame)
        for box in boxes or []:
            if self._mall_compact(box) != self._mall_compact(MALL_ENTRY_TEXT):
                continue
            cx, cy = self._mall_center(box)
            if rect[0] <= cx <= rect[2] and rect[1] <= cy <= rect[3]:
                return box
        return None

    def _find_thought_exchange_entry_box(self, boxes, frame=None):
        rect = self._mall_region(MALL_SIDEBAR_REGION, frame)
        for box in boxes or []:
            if self._mall_compact(box) != self._mall_compact(THOUGHT_EXCHANGE_TEXT):
                continue
            cx, cy = self._mall_center(box)
            if rect[0] <= cx <= rect[2] and rect[1] <= cy <= rect[3]:
                return box
        return None

    def _find_thought_gravel_tab_box(self, boxes, frame=None):
        rect = self._mall_region(THOUGHT_TAB_REGION, frame)
        for box in boxes or []:
            if self._mall_compact(box) not in THOUGHT_GRAVEL_TAB_ALIASES:
                continue
            cx, cy = self._mall_center(box)
            if rect[0] <= cx <= rect[2] and rect[1] <= cy <= rect[3]:
                return box
        return None

    def _find_item_box(self, boxes, item_name, frame=None):
        rect = self._mall_region(MALL_CARD_REGION, frame)
        target = self._mall_compact(item_name)
        for box in boxes or []:
            if self._mall_compact(box) != target:
                continue
            cx, cy = self._mall_center(box)
            if rect[0] <= cx <= rect[2] and rect[1] <= cy <= rect[3]:
                return box
        return None

    def _has_sold_out_marker(self, boxes, frame=None):
        rect = self._mall_region(MALL_SOLD_OUT_REGION, frame)
        target = self._mall_compact(SOLD_OUT_TEXT)
        for box in boxes or []:
            if self._mall_compact(box) != target:
                continue
            cx, cy = self._mall_center(box)
            if rect[0] <= cx <= rect[2] and rect[1] <= cy <= rect[3]:
                return True
        return False

    def _find_plus_button(self, frame=None):
        frame = self.frame if frame is None else frame
        if frame is None:
            return None
        try:
            return self.find_one(MALL_PLUS_FEATURE, threshold=MALL_PLUS_THRESHOLD, frame=frame)
        except Exception as exc:
            self.log_info(f"匹配加号按钮模板 {MALL_PLUS_FEATURE} 失败: {exc}")
            return None

    def _find_exact_box_in_region(self, boxes, text, region, frame=None):
        rect = self._mall_region(region, frame)
        target = self._mall_compact(text)
        candidates = []
        for box in boxes or []:
            if self._mall_compact(box) != target:
                continue
            cx, cy = self._mall_center(box)
            if rect[0] <= cx <= rect[2] and rect[1] <= cy <= rect[3]:
                candidates.append(box)
        if not candidates:
            return None
        return min(candidates, key=lambda box: (box.y, box.x))

    # ---------------- 弹窗 / 浮层读数 ----------------

    def _dialog_texts(self, boxes, frame):
        rect = self._mall_region(DIALOG_REGION, frame)
        texts = []
        for box in boxes or []:
            cx, cy = self._mall_center(box)
            if rect[0] <= cx <= rect[2] and rect[1] <= cy <= rect[3]:
                texts.append(str(box.name or ""))
        return texts

    def _read_dialog_item_name(self, boxes, frame):
        rect = self._mall_region(DIALOG_NAME_REGION, frame)
        names = []
        for box in boxes or []:
            cx, cy = self._mall_center(box)
            if rect[0] <= cx <= rect[2] and rect[1] <= cy <= rect[3]:
                text = str(box.name or "").strip()
                if text:
                    names.append(text)
        compact = {self._mall_compact(name) for name in names}
        compact.discard("")
        if len(compact) != 1:
            return None
        return names[0]

    def _single_number_in_region(self, boxes, region, frame=None):
        rect = self._mall_region(region, frame)
        values = []
        for box in boxes or []:
            cx, cy = self._mall_center(box)
            if rect[0] <= cx <= rect[2] and rect[1] <= cy <= rect[3]:
                value = mall_rules.single_number(box.name)
                if value is not None:
                    values.append(value)
        unique = set(values)
        if len(unique) != 1:
            return None
        return values[0]

    def _ocr_region_number(self, region, frame, scale=3.0):
        """裁剪 + 放大指定区域做兜底 OCR，只接受唯一数字（空/多个/异常返回 None）。

        2026-12-21 实机：兑换数量点到上限 5 后滑块停在右端，全屏 OCR 漏掉 18x24 的
        滑条最大数字「5」（滑条最大读成 None → 读数不完整误判失败）；把该区域裁出来
        放大 3 倍后 onnxocr 稳定读出 5（conf 1.00）。只在全屏读数缺失时兜底。
        """
        ocr_fn = getattr(self, "ocr", None)
        if frame is None or ocr_fn is None or not hasattr(frame, "shape"):
            return None
        try:
            x1, y1, x2, y2 = self._mall_region(region, frame)
            height, width = frame.shape[:2]
            x1 = max(0, min(width, int(round(x1))))
            x2 = max(0, min(width, int(round(x2))))
            y1 = max(0, min(height, int(round(y1))))
            y2 = max(0, min(height, int(round(y2))))
            if x2 <= x1 or y2 <= y1:
                return None
            crop = frame[y1:y2, x1:x2]
            import cv2
            enlarged = cv2.resize(
                crop, None, fx=float(scale), fy=float(scale), interpolation=cv2.INTER_CUBIC)
            boxes = ocr_fn(frame=enlarged, log=False) or []
            values = set()
            for box in boxes:
                value = mall_rules.single_number(getattr(box, "name", None))
                if value is not None:
                    values.add(value)
            if len(values) == 1:
                return values.pop()
        except Exception as exc:
            self.log_info(f"区域兜底 OCR 失败（按未读到处理）: {exc}")
        return None

    def _read_mall_dialog(self, frame, boxes=None):
        """把当前帧读成道具详情弹窗读数；不在弹窗/缺弹窗锚点返回 None。"""
        boxes = self._mall_ocr(frame) if boxes is None else (boxes or [])
        if not (self._mall_has_containing(boxes, ITEM_DETAIL_TITLE_TEXT)
                and self._mall_has_containing(boxes, QUANTITY_LABEL_TEXT)
                and self._mall_has_containing(boxes, LIMIT_LABEL_TEXT)):
            return None
        dialog_texts = self._dialog_texts(boxes, frame)
        quantity = mall_rules.parse_quantity(dialog_texts)
        limit = mall_rules.parse_limit(dialog_texts)
        slider_max = self._single_number_in_region(boxes, DIALOG_SLIDER_MAX_REGION, frame)
        if slider_max is None:
            slider_max = self._ocr_region_number(DIALOG_SLIDER_MAX_REGION, frame)
        return MallDialogView(
            item_name=self._read_dialog_item_name(boxes, frame),
            quantity=quantity,
            limit_remaining=limit[0] if limit else None,
            limit_total=limit[1] if limit else None,
            slider_max=slider_max,
            cost=self._single_number_in_region(boxes, DIALOG_COST_REGION, frame),
            balance=self._single_number_in_region(boxes, DIALOG_BALANCE_REGION, frame),
            confirm_box=self._find_exact_box_in_region(
                boxes, CONFIRM_TEXT, DIALOG_REGION, frame),
            cancel_box=self._find_exact_box_in_region(
                boxes, CANCEL_TEXT, DIALOG_REGION, frame),
        )

    def _is_reward_overlay(self, boxes):
        return (self._mall_has_containing(boxes, REWARD_OVERLAY_TEXT)
                and self._mall_has_containing(boxes, REWARD_CLOSE_HINT))

    def _read_reward_count(self, boxes, frame):
        count = self._single_number_in_region(boxes, REWARD_COUNT_REGION, frame)
        if count is None:
            count = self._ocr_region_number(REWARD_COUNT_REGION, frame, scale=2.0)
        return count

    def _format_dialog_view(self, view):
        return (f"道具={view.item_name} 兑换数量={view.quantity} "
                f"限购={view.limit_remaining}/{view.limit_total} "
                f"滑条最大={view.slider_max} 消耗={view.cost} 余额={view.balance}")


class MallMonthlyTask(MallFlowMixin, GameTaskBase):
    """商城月度采购的隐藏调试壳（visible=False）；日常入口是一条龙配置里的 `商城月度采购`（旧 `Run Mall Monthly`）。

    单独手跑时无条件走完整购买流程（不读/不写月度状态文件），用于隔离调试与行内测试；
    任务页不再有独立「商城月度采购」入口。
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        apply_task_ui(
            self,
            name="商城月度采购",
            description="思维砂砾买审视弹/解谜弹",
            icon="calendar",
            group="月度",
        )
        self.visible = False
        self.default_config.update(MALL_DEFAULT_CONFIG)
        self.config_description.update(MALL_CONFIG_DESCRIPTION)

    def run(self):
        if not is_admin():
            raise TaskDisabledException(
                "白银之城的游戏内操作需要管理员会话（右键程序 → 以管理员身份运行）")
        self._assert_claim_journal_clear()
        self._attach_game()
        self._ensure_main_world("商城月度采购", "mall_not_main_world")
        result = self._purchase_monthly_mall()
        self.log_info(f"商城月度采购完成（调试手跑）：{result}")
