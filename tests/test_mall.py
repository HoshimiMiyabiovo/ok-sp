"""商城月度采购（tasks/mall.py）离线测试。

不连真实窗口：规则用纯函数测试；流程用 FakeMall 模拟 OCR 文本与点击后的界面状态，
像素/OCR 识别回归在 tests/test_launcher_page.py（单一 TaskTestCase 类）用
ok_templates/mall_*.png 夹具。
"""

import os
import shutil
import sys
import unittest
from types import SimpleNamespace
from unittest import mock
import uuid
from datetime import datetime
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import numpy as np
from ok import Box, TaskDisabledException

from tasks import mall_rules
from tasks.mall import (
    CANCEL_TEXT,
    CONFIRM_TEXT,
    ITEM_DETAIL_TITLE_TEXT,
    MALL_PLUS_FEATURE,
    MALL_TARGETS,
    MALL_TITLE_TEXT,
    QUANTITY_LABEL_TEXT,
    REWARD_CLOSE_HINT,
    REWARD_OVERLAY_TEXT,
    SOLD_OUT_TEXT,
    THOUGHT_EXCHANGE_TEXT,
    THOUGHT_GRAVEL_TEXT,
    MallDialogView,
    MallFlowMixin,
    current_month_key,
    load_purchased_month,
    save_purchased_month,
)

# 与 2026-12-20 实机截图 OCR 框一致的合成文本坐标（1920x1080 设计比例）
TAB_TEXTS = (
    Box(346, 135, 92, 28, 1.0, "思维碎片"),
    Box(569, 135, 103, 29, 1.0, "思维砂砾"),
    Box(802, 133, 96, 34, 1.0, "晶体兑取"),
)
PAGE_TITLE_BOXES = (
    Box(106, 34, 46, 29, 1.0, MALL_TITLE_TEXT),
    Box(106, 60, 104, 33, 1.0, THOUGHT_EXCHANGE_TEXT),
)
SHARED_ITEM_BOXES = (
    Box(344, 452, 62, 28, 1.0, "审视弹"),
    Box(544, 452, 62, 28, 1.0, "解谜弹"),
    Box(742, 452, 62, 28, 1.0, "演绎弹"),
)
SHARD_UNIQUE_BOXES = (
    Box(913, 455, 119, 23, 1.0, "镜中你我之谜"),
    Box(1117, 452, 112, 28, 1.0, "馨西亚的特质"),
    Box(1531, 452, 78, 28, 1.0, "孪生银河"),
)
GRAVEL_UNIQUE_BOXES = (
    Box(904, 456, 147, 20, 1.0, "《万物研究》入门篇"),
    Box(310, 758, 132, 25, 1.0, "预谋的纸质书签"),
    Box(1113, 760, 117, 23, 1.0, "精馏高温原液"),
)
ESC_MENU_BOXES = (
    Box(410, 470, 78, 22, 1.0, "城中大事"),
    Box(518, 470, 78, 22, 1.0, "待办事项"),
    Box(1225, 470, 44, 22, 1.0, "商城"),
)
MALL_HOME_BOXES = (
    Box(110, 38, 38, 22, 1.0, MALL_TITLE_TEXT),
    Box(108, 60, 102, 33, 1.0, "当期特选"),
    Box(92, 218, 108, 34, 1.0, "启幕珍赏"),
    Box(92, 303, 108, 34, 1.0, "礼包中心"),
    Box(94, 393, 106, 33, 1.0, THOUGHT_EXCHANGE_TEXT),
    Box(94, 480, 106, 34, 1.0, "哲石炼取"),
)
PLUS_BOX = Box(1286, 621, 40, 40, 0.99, MALL_PLUS_FEATURE)
REWARD_CLOSE_BOX = Box(864, 974, 189, 29, 1.0, REWARD_CLOSE_HINT)


def dialog_boxes(item_name="审视弹", quantity=5, limit="限购:5/5", slider_max="5",
                 price=60, balance=1665, include_confirm=True, include_cancel=True):
    boxes = [
        Box(480, 270, 130, 41, 1.0, ITEM_DETAIL_TITLE_TEXT),
        Box(838, 333, 92, 36, 1.0, item_name),
        Box(852, 577, 117, 28, 1.0, f"{QUANTITY_LABEL_TEXT}：{quantity}"),
        Box(1335, 577, 70, 28, 1.0, str(price * quantity)),
        Box(1233, 635, 12, 16, 1.0, slider_max),
        Box(848, 676, 225, 32, 1.0, f"11天10小时|{limit}"),
        Box(1803, 48, 62, 27, 1.0, str(balance)),
    ]
    if include_cancel:
        boxes.append(Box(758, 746, 58, 35, 1.0, CANCEL_TEXT))
    if include_confirm:
        boxes.append(Box(1101, 746, 58, 35, 1.0, CONFIRM_TEXT))
    return boxes


def reward_boxes(count=5, include_hint=True):
    boxes = [
        Box(905, 212, 107, 44, 1.0, REWARD_OVERLAY_TEXT),
        Box(947, 648, 21, 15, 1.0, str(count)),
    ]
    if include_hint:
        boxes.append(Box(864, 974, 189, 29, 1.0, REWARD_CLOSE_HINT))
    return boxes


class FakeTime:
    def __init__(self):
        self.now = 1000.0

    def time(self):
        self.now += 1.0
        return self.now


class FakeMall(MallFlowMixin):
    """可脚本化的商城界面：点击后按实机流程切换状态，OCR 返回对应状态的文本。"""

    def __init__(self, config=None, state="main_world"):
        self.config = dict(config or {})
        self.state = state
        self.quantity = 1
        self.price = 60
        self.balance = 1665
        self.tab_click_works = True
        self.reward_count = 5
        self.confirm_shows_reward = True
        self.shards_only = False
        self.conflict_tab = False
        # 网格里已售罄的商品名：名称标签被「已售罄」覆盖并挪到末尾（2026-12-21 实机）
        self.grid_sold_out = ()
        self.sold_out_marker_boxes = None
        # 区域兜底 OCR（_ocr_region_number）的返回数字；None = 兜底也读不到
        self.roi_digit = None
        self.roi_ocr_calls = []
        self.current_item = "审视弹"
        self.logs = []
        self.calls = []
        self.clicks = []
        self.keys = []
        self.find_one_calls = []
        self._tokens = 0
        self._frame = SimpleNamespace(shape=(1080, 1920, 3))

    # ---- GameTaskBase / mixin 需要的工具 ----

    def _cfg_bool(self, key, default):
        value = self.config.get(key)
        if isinstance(value, bool):
            return value
        if value is None or value == "":
            return default
        return str(value).strip().lower() in ("1", "true", "yes", "on", "y", "是")

    def _cfg_int(self, key, default):
        try:
            return int(self.config.get(key) or default)
        except (TypeError, ValueError):
            return default

    def _cfg_float(self, key, default):
        try:
            return float(self.config.get(key) or default)
        except (TypeError, ValueError):
            return default

    @property
    def frame(self):
        return self._frame

    def log_info(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def has_log(self, fragment):
        return any(fragment in line for line in self.logs)

    def _fail_with_evidence(self, reason, screenshot_name="task_failed"):
        self.calls.append(("fail", reason, screenshot_name))
        raise TaskDisabledException(reason)

    def _ensure_foreground(self):
        return None

    def _foreground_frame(self):
        return None

    def _safe_sleep(self, seconds):
        return None

    def _ui_timeout(self):
        return self._cfg_int("UI Timeout", 15)

    def _assert_claim_journal_clear(self):
        return None

    def _begin_claim(self, module_id, action_id, expected_page, target_key, expected_effect):
        self._tokens += 1
        token = f"token{self._tokens}"
        self.calls.append(("begin", module_id, action_id, expected_page, target_key, expected_effect))
        return token

    def _confirm_claim(self, token, evidence):
        self.calls.append(("confirm", token, evidence))

    def _mark_claim_uncertain(self, token, reason):
        self.calls.append(("uncertain", token, reason))

    def _main_world_features(self):
        return ["hud"]

    def _wait_main_world(self, timeout):
        return self.state == "main_world"

    def _mall_ocr(self, frame=None):
        return list(self._state_boxes())

    def ocr(self, frame=None, log=False, **kwargs):
        shape = tuple(getattr(frame, "shape", ()))
        self.roi_ocr_calls.append(shape)
        if self.roi_digit is None:
            return []
        return [Box(5, 5, 20, 20, 1.0, str(self.roi_digit))]

    def send_key(self, key, after_sleep=0):
        self.keys.append(key)
        if key != "esc":
            return
        if self.state == "main_world":
            self.state = "esc_menu"
        elif self.state == "esc_menu":
            self.state = "main_world"
        else:
            self.state = "esc_menu"

    def find_one(self, name=None, threshold=0, frame=None, **kwargs):
        self.find_one_calls.append((name, threshold))
        if name == MALL_PLUS_FEATURE and self.state.startswith("dialog_"):
            return PLUS_BOX
        return None

    def click(self, x=-1, y=-1, after_sleep=0, **kwargs):
        name = getattr(x, "name", None) or str(x)
        self.clicks.append(name)
        state = self.state
        if state == "esc_menu" and name == "商城":
            self.state = "mall_home"
        elif state == "mall_home" and name == THOUGHT_EXCHANGE_TEXT:
            self.state = "thought_shards"
        elif state == "thought_shards" and name in ("思维砂砾", "思维沙砾"):
            if self.tab_click_works:
                self.state = "thought_gravel"
        elif state == "thought_gravel" and name in ("审视弹", "解谜弹"):
            self.current_item = name
            self.quantity = 1
            self.state = "dialog_audit" if name == "审视弹" else "dialog_puzzle"
        elif state.startswith("dialog_") and name == MALL_PLUS_FEATURE:
            self.quantity += 1
        elif state.startswith("dialog_") and name == CONFIRM_TEXT:
            if self.confirm_shows_reward:
                self.state = "reward_audit" if state == "dialog_audit" else "reward_puzzle"
            else:
                self.state = "thought_gravel"
        elif state.startswith("reward_") and name == REWARD_CLOSE_HINT:
            self.state = "thought_gravel"
        elif state.startswith("dialog_") and name == CANCEL_TEXT:
            self.state = "thought_gravel"

    # ---- 各状态 OCR 文本 ----

    def _state_boxes(self):
        state = self.state
        if state == "esc_menu":
            return list(ESC_MENU_BOXES)
        if state == "mall_home":
            return list(MALL_HOME_BOXES)
        shared = [box for box in SHARED_ITEM_BOXES if box.name not in self.grid_sold_out]
        thought = list(PAGE_TITLE_BOXES) + list(TAB_TEXTS) + shared
        if state == "thought_shards":
            return thought + list(SHARD_UNIQUE_BOXES) + ([] if not self.conflict_tab else list(GRAVEL_UNIQUE_BOXES))
        if state == "thought_gravel":
            extra = list(SHARD_UNIQUE_BOXES) if self.shards_only else list(GRAVEL_UNIQUE_BOXES)
            if self.sold_out_marker_boxes is not None:
                markers = list(self.sold_out_marker_boxes)
            else:
                markers = [Box(1335, 936, 74, 30, 1.0, SOLD_OUT_TEXT)
                           for _ in self.grid_sold_out]
            return thought + extra + markers
        if state in ("dialog_audit", "dialog_puzzle"):
            item = "审视弹" if state == "dialog_audit" else "解谜弹"
            limit = "限购:0/5" if getattr(self, "sold_out", False) else "限购:5/5"
            slider = "0" if getattr(self, "sold_out", False) else "5"
            return dialog_boxes(
                item_name=item, quantity=self.quantity, limit=limit, slider_max=slider,
                price=self.price, balance=self.balance)
        if state in ("reward_audit", "reward_puzzle"):
            return reward_boxes(count=self.reward_count)
        return []


class MallRulesTest(unittest.TestCase):
    def test_gravel_unique_items_classify_gravel(self):
        texts = ["商城", "审视弹", "解谜弹", "演绎弹",
                 "《万物研究》入门篇", "预谋的纸质书签", "精馏高温原液"]
        self.assertEqual(mall_rules.unique_item_hits(texts), (3, 0))
        self.assertEqual(mall_rules.thought_tab(texts), "gravel")

    def test_shards_unique_items_classify_shards(self):
        texts = ["审视弹", "解谜弹", "演绎弹", "镜中你我之谜", "孪生银河", "馨西亚的特质"]
        self.assertEqual(mall_rules.unique_item_hits(texts), (0, 3))
        self.assertEqual(mall_rules.thought_tab(texts), "shards")

    def test_shared_items_alone_never_classify_tab(self):
        self.assertEqual(mall_rules.unique_item_hits(list(mall_rules.SHARED_ITEM_NAMES)), (0, 0))
        self.assertIsNone(mall_rules.thought_tab(list(mall_rules.SHARED_ITEM_NAMES)))

    def test_single_unique_item_below_threshold_is_not_enough(self):
        self.assertIsNone(mall_rules.thought_tab(["《万物研究》入门篇"]))
        self.assertIsNone(mall_rules.thought_tab(["镜中你我之谜"]))

    def test_both_pages_unique_items_is_conflict(self):
        texts = ["《万物研究》入门篇", "预谋的纸质书签", "镜中你我之谜", "孪生银河"]
        self.assertEqual(mall_rules.unique_item_hits(texts), (2, 2))
        self.assertIsNone(mall_rules.thought_tab(texts))

    def test_ocr_spacing_and_punctuation_tolerant(self):
        texts = ["《 万物研究 》 入门篇", "预 谋 的 纸 质 书 签", "精 馏 高 温 原 液"]
        self.assertEqual(mall_rules.thought_tab(texts), "gravel")

    def test_parse_quantity_and_limit(self):
        self.assertEqual(mall_rules.parse_quantity("兑换数量：5"), 5)
        self.assertEqual(mall_rules.parse_quantity(["无关", "兑换数量: 12"]), 12)
        self.assertEqual(mall_rules.parse_quantity(["兑换数量", "5"]), 5)
        self.assertIsNone(mall_rules.parse_quantity("兑换数量："))
        self.assertEqual(mall_rules.parse_limit("11天10小时|限购:5/5"), (5, 5))
        self.assertEqual(mall_rules.parse_limit(["限购 20/20"]), (20, 20))
        self.assertEqual(mall_rules.parse_limit(["限购:0/5"]), (0, 5))
        self.assertEqual(mall_rules.parse_limit(["11天10小时", "限购:5/5"]), (5, 5))
        self.assertIsNone(mall_rules.parse_limit("限购"))

    def test_single_number_handles_commas_and_rejects_multiple_values(self):
        self.assertEqual(mall_rules.single_number("300"), 300)
        self.assertEqual(mall_rules.single_number("1,665"), 1665)
        self.assertEqual(mall_rules.single_number("5"), 5)
        self.assertIsNone(mall_rules.single_number("11天10小时|限购:5/5"))
        self.assertIsNone(mall_rules.single_number("5/5"))
        self.assertIsNone(mall_rules.single_number(""))

    def test_max_purchase_quantity_requires_consistent_readings(self):
        self.assertEqual(mall_rules.max_purchase_quantity(5, 5), 5)
        self.assertEqual(mall_rules.max_purchase_quantity(0, 0), 0)
        self.assertIsNone(mall_rules.max_purchase_quantity(None, 5))
        self.assertIsNone(mall_rules.max_purchase_quantity(5, None))
        self.assertIsNone(mall_rules.max_purchase_quantity(5, 4))


class MallRecognitionHelpersTest(unittest.TestCase):
    def setUp(self):
        self.task = FakeMall(state="thought_gravel")

    def test_dialog_view_parses_audit_and_puzzle_fixture_values(self):
        audit = self.task._read_mall_dialog(
            self.task.frame, dialog_boxes(item_name="审视弹", quantity=5, price=60, balance=1665))
        self.assertIsNotNone(audit)
        self.assertTrue(audit.complete)
        self.assertEqual(audit.item_name, "审视弹")
        self.assertEqual(audit.quantity, 5)
        self.assertEqual((audit.limit_remaining, audit.limit_total), (5, 5))
        self.assertEqual(audit.slider_max, 5)
        self.assertEqual(audit.cost, 300)
        self.assertEqual(audit.balance, 1665)
        self.assertEqual(audit.max_quantity, 5)
        puzzle = self.task._read_mall_dialog(
            self.task.frame, dialog_boxes(item_name="解谜弹", quantity=1, price=60, balance=1665))
        self.assertTrue(puzzle.complete)
        self.assertEqual(puzzle.item_name, "解谜弹")
        self.assertEqual(puzzle.quantity, 1)
        self.assertEqual(puzzle.cost, 60)
        self.assertEqual(puzzle.max_quantity, 5)

    def test_missing_confirm_or_markers_is_incomplete(self):
        view = self.task._read_mall_dialog(
            self.task.frame, dialog_boxes(include_confirm=False))
        self.assertIsNotNone(view)
        self.assertFalse(view.complete)
        self.assertIsNone(view.confirm_box)
        self.assertIsNone(self.task._read_mall_dialog(self.task.frame, list(SHARED_ITEM_BOXES)))

    def test_conflicting_limit_and_slider_has_no_max_quantity(self):
        view = self.task._read_mall_dialog(
            self.task.frame, dialog_boxes(limit="限购:5/5", slider_max="4"))
        self.assertIsNotNone(view)
        self.assertIsNone(view.max_quantity)

    def test_reward_overlay_requires_both_texts_and_count(self):
        boxes = reward_boxes(count=5)
        self.assertTrue(self.task._is_reward_overlay(boxes))
        self.assertEqual(self.task._read_reward_count(boxes, self.task.frame), 5)
        self.assertFalse(self.task._is_reward_overlay(reward_boxes(include_hint=False)))
        no_count = [Box(905, 212, 107, 44, 1.0, REWARD_OVERLAY_TEXT),
                    Box(864, 974, 189, 29, 1.0, REWARD_CLOSE_HINT)]
        self.assertIsNone(self.task._read_reward_count(
            no_count, SimpleNamespace(shape=(1080, 1920, 3))))

    def test_regional_finders_ignore_outside_or_shared_boxes(self):
        boxes = list(ESC_MENU_BOXES) + [Box(60, 60, 40, 20, 1.0, "商城")]
        entry = self.task._find_mall_menu_entry_box(boxes, self.task.frame)
        self.assertIsNotNone(entry)
        self.assertEqual((round(entry.x), round(entry.y)), (1225, 470))
        self.assertIsNone(self.task._find_thought_exchange_entry_box(boxes, self.task.frame))
        sidebar = self.task._find_thought_exchange_entry_box(MALL_HOME_BOXES, self.task.frame)
        self.assertIsNotNone(sidebar)
        self.assertEqual((round(sidebar.x), round(sidebar.y)), (94, 393))
        tab_boxes = list(PAGE_TITLE_BOXES) + list(TAB_TEXTS) + list(GRAVEL_UNIQUE_BOXES)
        tab = self.task._find_thought_gravel_tab_box(tab_boxes, self.task.frame)
        self.assertIsNotNone(tab)
        self.assertEqual(tab.name, THOUGHT_GRAVEL_TEXT)
        item = self.task._find_item_box(tab_boxes + list(SHARED_ITEM_BOXES), "解谜弹",
                                        self.task.frame)
        self.assertIsNotNone(item)
        self.assertEqual(item.name, "解谜弹")
        self.assertIsNone(self.task._find_item_box(tab_boxes, "演绎弹", self.task.frame))

    def test_thought_page_markers_and_tab_state(self):
        gravel_boxes = (list(PAGE_TITLE_BOXES) + list(TAB_TEXTS) + list(SHARED_ITEM_BOXES)
                        + list(GRAVEL_UNIQUE_BOXES))
        shards_boxes = (list(PAGE_TITLE_BOXES) + list(TAB_TEXTS) + list(SHARED_ITEM_BOXES)
                        + list(SHARD_UNIQUE_BOXES))
        self.assertTrue(self.task._is_thought_exchange_page(gravel_boxes))
        self.assertFalse(self.task._is_thought_exchange_page(list(MALL_HOME_BOXES)))
        self.assertTrue(self.task._is_mall_shell(list(MALL_HOME_BOXES)))
        self.assertFalse(self.task._is_mall_shell(list(ESC_MENU_BOXES)))
        self.assertEqual(self.task._thought_tab_state(gravel_boxes)[0], "gravel")
        self.assertEqual(self.task._thought_tab_state(shards_boxes)[0], "shards")


class MallFlowTest(unittest.TestCase):
    def setUp(self):
        self.time_patch = mock.patch("tasks.mall.time", FakeTime())
        self.time_patch.start()
        self.addCleanup(self.time_patch.stop)

    def test_full_monthly_purchase_buys_only_two_targets_max_with_journal(self):
        task = FakeMall({"UI Timeout": 5, "Mall Purchase Timeout": 3}, state="main_world")
        summary = task._purchase_monthly_mall()
        self.assertIn("审视弹 x5", summary)
        self.assertIn("解谜弹 x5", summary)
        self.assertEqual(task.state, "main_world")
        # 只点这两件商品，每次 +4 次到 5，各点一次确认/关闭提示
        item_clicks = [name for name in task.clicks if name in ("审视弹", "解谜弹", "演绎弹")]
        self.assertEqual(item_clicks, ["审视弹", "解谜弹"])
        self.assertNotIn("演绎弹", task.clicks)
        self.assertNotIn("《万物研究》入门篇", task.clicks)
        self.assertEqual(task.clicks.count(MALL_PLUS_FEATURE), 8)
        self.assertEqual(task.clicks.count(CONFIRM_TEXT), 2)
        self.assertEqual(task.clicks.count(REWARD_CLOSE_HINT), 2)
        self.assertEqual(task.clicks.count("思维砂砾"), 1)
        begins = [call for call in task.calls if call[0] == "begin"]
        confirms = [call for call in task.calls if call[0] == "confirm"]
        uncertain = [call for call in task.calls if call[0] == "uncertain"]
        self.assertEqual([call[2] for call in begins], ["buy_audit", "buy_puzzle"])
        self.assertEqual([call[0] for call in begins], ["begin", "begin"])
        self.assertEqual(len(confirms), 2)
        self.assertEqual(uncertain, [])
        for call in begins:
            self.assertEqual(call[1], "mall_monthly")
            self.assertIn("已获得", call[5])
        self.assertTrue(any("已确认在「思维砂砾」页" in line for line in task.logs))
        self.assertTrue(any("购买回执核验通过：已获得 x5" in line for line in task.logs))
        self.assertTrue(any("已确认回到主世界" in line for line in task.logs))

    def test_already_on_gravel_page_does_not_click_tab(self):
        task = FakeMall(state="thought_gravel")
        task._select_thought_gravel_tab()
        self.assertEqual(task.clicks, [])
        self.assertTrue(task.has_log("已确认在「思维砂砾」页"))

    def test_shards_page_clicks_gravel_tab_once_then_verifies_unique_items(self):
        task = FakeMall(state="thought_shards")
        task.tab_click_works = True
        task._select_thought_gravel_tab()
        self.assertEqual(task.clicks, [THOUGHT_GRAVEL_TEXT])
        self.assertEqual(task.state, "thought_gravel")

    def test_item_grid_loading_waits_before_tab_classification(self):
        task = FakeMall({"UI Timeout": 5}, state="thought_gravel")
        reads = {"count": 0}
        base = list(PAGE_TITLE_BOXES) + list(TAB_TEXTS) + list(SHARED_ITEM_BOXES)
        full = base + list(GRAVEL_UNIQUE_BOXES)

        def boxes():
            reads["count"] += 1
            return list(base) if reads["count"] < 3 else list(full)

        task._state_boxes = boxes
        task._select_thought_gravel_tab()
        self.assertEqual(task.clicks, [])
        self.assertGreaterEqual(reads["count"], 3)
        self.assertTrue(task.has_log("已确认在「思维砂砾」页"))

    def test_tab_click_that_does_not_switch_fails_after_bounded_retries(self):
        task = FakeMall(state="thought_shards")
        task.tab_click_works = False
        with self.assertRaises(TaskDisabledException) as ctx:
            task._select_thought_gravel_tab()
        self.assertIn("思维砂砾", str(ctx.exception))
        self.assertEqual(task.clicks, [THOUGHT_GRAVEL_TEXT, THOUGHT_GRAVEL_TEXT])
        self.assertTrue(any(call[0] == "fail" and call[2] == "mall_tab_switch_failed"
                            for call in task.calls))

    def test_unknown_or_conflicting_unique_items_never_clicks_tab(self):
        task = FakeMall(state="thought_shards")
        task.conflict_tab = True
        with self.assertRaises(TaskDisabledException) as ctx:
            task._select_thought_gravel_tab()
        self.assertIn("独有物品", str(ctx.exception))
        self.assertEqual(task.clicks, [])
        self.assertTrue(any(call[0] == "fail" and call[2] == "mall_tab_unknown"
                            for call in task.calls))
        # 只有共享商品名（无任何独有物品）也必须判定为未知、不点击
        task2 = FakeMall(state="thought_shards")
        task2._state_boxes = lambda: (list(PAGE_TITLE_BOXES) + list(TAB_TEXTS)
                                      + list(SHARED_ITEM_BOXES))
        with self.assertRaises(TaskDisabledException) as ctx2:
            task2._select_thought_gravel_tab()
        self.assertIn("独有物品", str(ctx2.exception))
        self.assertEqual(task2.clicks, [])

    def test_wrong_item_dialog_aborts_before_quantity_or_confirm(self):
        task = FakeMall({"UI Timeout": 2}, state="thought_gravel")
        task._state_boxes = lambda: (list(PAGE_TITLE_BOXES) + list(TAB_TEXTS)
                                     + list(GRAVEL_UNIQUE_BOXES) + list(SHARED_ITEM_BOXES))
        original_click = task.click

        def click_wrong_dialog(x=-1, y=-1, after_sleep=0, **kwargs):
            name = getattr(x, "name", None) or str(x)
            task.clicks.append(name)
            if name == "审视弹":
                task.state = "dialog_audit"
                task._state_boxes = lambda: dialog_boxes(item_name="解谜弹", quantity=1)

        task.click = click_wrong_dialog
        with self.assertRaises(TaskDisabledException) as ctx:
            task._purchase_mall_item("审视弹", "buy_audit")
        self.assertIn("而不是", str(ctx.exception))
        self.assertEqual(task.clicks, ["审视弹"])
        self.assertFalse(any(call[0] == "begin" for call in task.calls))
        self.assertTrue(any(call[0] == "fail" and call[2] == "mall_dialog_wrong_item"
                            for call in task.calls))

    def test_conflicting_limit_and_slider_fails_before_plus_or_confirm(self):
        task = FakeMall({"UI Timeout": 2}, state="thought_gravel")
        base_boxes = (list(PAGE_TITLE_BOXES) + list(TAB_TEXTS) + list(GRAVEL_UNIQUE_BOXES)
                      + list(SHARED_ITEM_BOXES))
        task._state_boxes = lambda: base_boxes

        def click_open_dialog(x=-1, y=-1, after_sleep=0, **kwargs):
            name = getattr(x, "name", None) or str(x)
            task.clicks.append(name)
            if name == "审视弹":
                task.state = "dialog_audit"
                task._state_boxes = lambda: dialog_boxes(quantity=1, limit="限购:5/5",
                                                         slider_max="4")

        task.click = click_open_dialog
        with self.assertRaises(TaskDisabledException) as ctx:
            task._purchase_mall_item("审视弹", "buy_audit")
        self.assertIn("不一致", str(ctx.exception))
        self.assertEqual(task.clicks, ["审视弹"])
        self.assertEqual(task.find_one_calls, [])
        self.assertFalse(any(call[0] == "begin" for call in task.calls))
        self.assertTrue(any(call[0] == "fail" and call[2] == "mall_quantity_conflict"
                            for call in task.calls))

    def test_plus_click_without_quantity_increase_fails(self):
        task = FakeMall({"UI Timeout": 1}, state="dialog_audit")
        view = MallDialogView(
            item_name="审视弹", quantity=1, limit_remaining=5, limit_total=5, slider_max=5,
            cost=60, balance=1665,
            confirm_box=Box(1101, 746, 58, 35, 1.0, CONFIRM_TEXT),
            cancel_box=Box(758, 746, 58, 35, 1.0, CANCEL_TEXT),
        )
        task._state_boxes = lambda: dialog_boxes(quantity=1, price=60)
        task.click = lambda *args, **kwargs: task.clicks.append(getattr(args[0], "name", ""))
        with self.assertRaises(TaskDisabledException) as ctx:
            task._fill_quantity("审视弹", view, 5)
        self.assertIn("没有增加", str(ctx.exception))
        self.assertEqual(task.clicks, [MALL_PLUS_FEATURE])
        self.assertTrue(any(call[0] == "fail" and call[2] == "mall_plus_no_effect"
                            for call in task.calls))

    def test_insufficient_balance_fails_before_confirm(self):
        task = FakeMall({"UI Timeout": 2}, state="thought_gravel")
        base_boxes = (list(PAGE_TITLE_BOXES) + list(TAB_TEXTS) + list(GRAVEL_UNIQUE_BOXES)
                      + list(SHARED_ITEM_BOXES))
        task._state_boxes = lambda: base_boxes

        def click_step(x=-1, y=-1, after_sleep=0, **kwargs):
            name = getattr(x, "name", None) or str(x)
            task.clicks.append(name)
            if name == "审视弹":
                task.state = "dialog_audit"
                task._state_boxes = lambda: dialog_boxes(quantity=task.quantity, price=60,
                                                         balance=100)
            elif name == MALL_PLUS_FEATURE:
                task.quantity += 1

        task.click = click_step
        with self.assertRaises(TaskDisabledException) as ctx:
            task._purchase_mall_item("审视弹", "buy_audit")
        self.assertIn("余额", str(ctx.exception))
        self.assertEqual(task.clicks.count(CONFIRM_TEXT), 0)
        self.assertFalse(any(call[0] == "begin" for call in task.calls))
        self.assertTrue(any(call[0] == "fail" and call[2] == "mall_balance_insufficient"
                            for call in task.calls))

    def test_reward_count_mismatch_keeps_pending_and_does_not_confirm(self):
        task = FakeMall({"UI Timeout": 2, "Mall Purchase Timeout": 2}, state="thought_gravel")
        task.reward_count = 4
        with self.assertRaises(TaskDisabledException) as ctx:
            task._purchase_mall_item("审视弹", "buy_audit")
        self.assertIn("不符", str(ctx.exception))
        self.assertEqual(task.clicks.count(CONFIRM_TEXT), 1)
        confirms = [call for call in task.calls if call[0] == "confirm"]
        uncertain = [call for call in task.calls if call[0] == "uncertain"]
        self.assertEqual(confirms, [])
        self.assertEqual(len(uncertain), 1)
        self.assertTrue(any(call[0] == "fail" and call[2] == "mall_purchase_count_mismatch"
                            for call in task.calls))

    def test_missing_reward_overlay_keeps_pending(self):
        task = FakeMall({"UI Timeout": 2, "Mall Purchase Timeout": 2}, state="thought_gravel")
        task.confirm_shows_reward = False
        with self.assertRaises(TaskDisabledException) as ctx:
            task._purchase_mall_item("审视弹", "buy_audit")
        self.assertIn("未识别到", str(ctx.exception))
        self.assertEqual(task.clicks.count(CONFIRM_TEXT), 1)
        self.assertEqual([call for call in task.calls if call[0] == "confirm"], [])
        self.assertEqual(len([call for call in task.calls if call[0] == "uncertain"]), 1)
        self.assertTrue(any(call[0] == "fail" and call[2] == "mall_purchase_unconfirmed"
                            for call in task.calls))

    def test_zero_remaining_clicks_cancel_skip_without_journal(self):
        task = FakeMall({"UI Timeout": 2}, state="thought_gravel")
        task.sold_out = True
        result = task._purchase_mall_item("审视弹", "buy_audit")
        self.assertIn("可购买数量 0", result)
        self.assertIn(CANCEL_TEXT, task.clicks)
        self.assertNotIn(CONFIRM_TEXT, task.clicks)
        self.assertNotIn(MALL_PLUS_FEATURE, task.clicks)
        self.assertFalse(any(call[0] == "begin" for call in task.calls))

    def test_sold_out_target_card_skipped_and_next_target_still_bought(self):
        # 2026-12-21 实机：审视弹限购耗尽后名称标签被「已售罄」覆盖、挪到列表末尾；
        # 不能因此失败中止整条一条龙，应跳过该件继续买解谜弹。
        task = FakeMall({"UI Timeout": 5, "Mall Purchase Timeout": 3}, state="thought_gravel")
        task.grid_sold_out = ("审视弹",)
        summary = task._purchase_monthly_mall()
        self.assertIn("审视弹 已售罄（跳过）", summary)
        self.assertIn("解谜弹 x5", summary)
        self.assertNotIn("审视弹", task.clicks)
        self.assertEqual([call[2] for call in task.calls if call[0] == "begin"], ["buy_puzzle"])
        self.assertTrue(any("已售罄" in line and "审视弹" in line for line in task.logs))
        self.assertTrue(any("已确认回到主世界" in line for line in task.logs))
        self.assertEqual(task.state, "main_world")

    def test_missing_target_without_sold_out_marker_still_fails(self):
        task = FakeMall({"UI Timeout": 2}, state="thought_gravel")
        task.grid_sold_out = ("审视弹",)
        base = task._state_boxes
        task._state_boxes = lambda: [b for b in base() if b.name != SOLD_OUT_TEXT]
        with self.assertRaises(TaskDisabledException) as ctx:
            task._purchase_mall_item("审视弹", "buy_audit")
        self.assertIn("未识别到", str(ctx.exception))
        self.assertEqual(task.clicks, [])
        self.assertTrue(any(call[0] == "fail" and call[2] == "mall_item_missing"
                            for call in task.calls))

    def test_sold_out_marker_with_transient_missing_label_recheck_finds_card(self):
        # 另一件商品已售罄 + 目标商品名第一帧瞬时漏读：复核帧读到名称后仍正常返回卡片
        task = FakeMall({"UI Timeout": 3, "Mall Purchase Timeout": 3}, state="thought_gravel")
        task.grid_sold_out = ("演绎弹",)
        normal = task._state_boxes
        reads = {"count": 0}

        def boxes():
            reads["count"] += 1
            data = list(normal())
            if reads["count"] == 1:
                data = [b for b in data if b.name != "审视弹"]
            return data

        task._state_boxes = boxes
        item_box, sold_out = task._locate_target_card("审视弹")
        self.assertIsNotNone(item_box)
        self.assertEqual(item_box.name, "审视弹")
        self.assertFalse(sold_out)
        self.assertGreaterEqual(reads["count"], 2)

    def test_slider_max_digit_fallback_roi_ocr_when_full_frame_misses_at_max(self):
        # 2026-12-21 实机：兑换数量点到上限 5 后滑块停在右端，全屏 OCR 漏读滑条右端小字「5」；
        # 区域裁剪放大兜底 OCR 读出 5 后应能继续点「确认」并核验已获得 x5。
        task = FakeMall({"UI Timeout": 3, "Mall Purchase Timeout": 3}, state="thought_gravel")
        task._frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        task.roi_digit = 5
        base_boxes = task._state_boxes

        def boxes():
            data = list(base_boxes())
            if task.state == "dialog_puzzle" and task.quantity >= 5:
                data = [b for b in data if not (b.name == "5" and round(b.x) == 1233)]
            return data

        task._state_boxes = boxes
        result = task._purchase_mall_item("解谜弹", "buy_puzzle")
        self.assertIn("解谜弹 x5", result)
        self.assertTrue(task.roi_ocr_calls, "滑条数字缺失时应触发区域兜底 OCR")
        self.assertIn(CONFIRM_TEXT, task.clicks)
        self.assertEqual([call[0] for call in task.calls if call[0] in ("begin", "confirm")],
                         ["begin", "confirm"])
        self.assertTrue(any(call[0] == "confirm" and "已获得" in call[2] for call in task.calls))

    def test_unreadable_slider_max_even_with_roi_fallback_still_fails_honestly(self):
        task = FakeMall({"UI Timeout": 2, "Mall Purchase Timeout": 2}, state="thought_gravel")
        task._frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        task.roi_digit = None
        base_boxes = task._state_boxes

        def boxes():
            data = list(base_boxes())
            if task.state == "dialog_audit" and task.quantity >= 5:
                data = [b for b in data if not (b.name == "5" and round(b.x) == 1233)]
            return data

        task._state_boxes = boxes
        with self.assertRaises(TaskDisabledException) as ctx:
            task._purchase_mall_item("审视弹", "buy_audit")
        self.assertIn("读数不完整", str(ctx.exception))
        self.assertNotIn(CONFIRM_TEXT, task.clicks)
        self.assertFalse(any(call[0] == "begin" for call in task.calls))
        self.assertTrue(any(call[0] == "fail" and call[2] == "mall_quantity_read_failed"
                            for call in task.calls))

    def test_reward_count_fallback_roi_ocr_when_full_frame_misses(self):
        task = FakeMall({"UI Timeout": 2, "Mall Purchase Timeout": 2}, state="thought_gravel")
        task._frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        task.roi_digit = 5
        base_boxes = task._state_boxes

        def boxes():
            data = list(base_boxes())
            if str(task.state).startswith("reward_"):
                data = [b for b in data if b.name != "5"]
            return data

        task._state_boxes = boxes
        result = task._purchase_mall_item("审视弹", "buy_audit")
        self.assertIn("审视弹 x5", result)
        self.assertTrue(any(call[0] == "confirm" and "已获得" in call[2] for call in task.calls))

    def test_sold_out_marker_region_excludes_sidebar(self):
        task = FakeMall(state="thought_gravel")
        self.assertFalse(task._has_sold_out_marker(
            [Box(100, 500, 60, 24, 1.0, SOLD_OUT_TEXT)], task.frame))
        self.assertTrue(task._has_sold_out_marker(
            [Box(1335, 936, 74, 30, 1.0, SOLD_OUT_TEXT)], task.frame))

    def test_leave_mall_fails_after_bounded_escape_attempts(self):
        task = FakeMall(state="thought_gravel")
        task._wait_main_world = lambda timeout: False
        with self.assertRaises(TaskDisabledException) as ctx:
            task._leave_mall_to_main_world()
        self.assertIn("主世界", str(ctx.exception))
        self.assertEqual(task.keys, ["esc", "esc", "esc", "esc"])
        self.assertTrue(any(call[0] == "fail" and call[2] == "mall_return_main_world_failed"
                            for call in task.calls))

    def test_return_to_mall_home_after_reward_reenters_thought_gravel(self):
        task = FakeMall({"UI Timeout": 2, "Mall Purchase Timeout": 2}, state="thought_gravel")

        def click_return_home(x=-1, y=-1, after_sleep=0, **kwargs):
            name = getattr(x, "name", None) or str(x)
            task.clicks.append(name)
            state = task.state
            if state == "thought_gravel" and name == "审视弹":
                task.quantity = 1
                task.state = "dialog_audit"
            elif state == "dialog_audit" and name == MALL_PLUS_FEATURE:
                task.quantity += 1
            elif state == "dialog_audit" and name == CONFIRM_TEXT:
                task.state = "reward_audit"
            elif state == "reward_audit" and name == REWARD_CLOSE_HINT:
                task.state = "mall_home"  # 浮层关闭后回到商城首页而不是思绪兑换页
            elif state == "mall_home" and name == THOUGHT_EXCHANGE_TEXT:
                task.state = "thought_shards"
            elif state == "thought_shards" and name == THOUGHT_GRAVEL_TEXT:
                task.state = "thought_gravel"

        task.click = click_return_home
        result = task._purchase_mall_item("审视弹", "buy_audit")
        self.assertIn("审视弹 x5", result)
        self.assertEqual(task.state, "mall_home")
        # 下一次购买前（或紧接着一件）会重新走「思绪兑换 → 思维砂砾」
        task._ensure_thought_gravel_page()
        self.assertEqual(task.state, "thought_gravel")
        self.assertIn(THOUGHT_EXCHANGE_TEXT, task.clicks)
        self.assertIn(THOUGHT_GRAVEL_TEXT, task.clicks)
        self.assertEqual([call[0] for call in task.calls if call[0] in ("begin", "confirm")],
                         ["begin", "confirm"])


class MallAutoStateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(__file__).resolve().parent / f"tmp_mall_{os.getpid()}_{uuid.uuid4().hex[:8]}"
        self.tmp.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.state_path = self.tmp / "mall-state.json"

    def test_current_month_key_is_local_year_month(self):
        self.assertEqual(current_month_key(datetime(2026, 12, 20, 23, 59)), "2026-12")
        self.assertEqual(current_month_key(datetime(2027, 1, 1, 0, 0)), "2027-01")

    def test_state_roundtrip_and_corrupt_or_missing_file(self):
        self.assertEqual(load_purchased_month(self.state_path), "")
        save_purchased_month(self.state_path, "2026-12")
        self.assertEqual(load_purchased_month(self.state_path), "2026-12")
        self.state_path.write_text("{not json", encoding="utf-8")
        self.assertEqual(load_purchased_month(self.state_path), "")
        self.state_path.write_text("[]", encoding="utf-8")
        self.assertEqual(load_purchased_month(self.state_path), "")
        self.state_path.write_text('{"purchased_month": 202612}', encoding="utf-8")
        self.assertEqual(load_purchased_month(self.state_path), "")

    def test_state_write_is_atomic_and_leaves_no_tmp_file(self):
        save_purchased_month(self.state_path, "2027-01")
        save_purchased_month(self.state_path, "2027-02")
        self.assertEqual(load_purchased_month(self.state_path), "2027-02")
        self.assertFalse(self.state_path.with_suffix(".json.tmp").exists())


class MallMonthlyOnceTest(unittest.TestCase):
    """一条龙启动时的月度检测（MallFlowMixin._run_mall_monthly_once）。"""

    def setUp(self):
        self.tmp = Path(__file__).resolve().parent / f"tmp_mall_{os.getpid()}_{uuid.uuid4().hex[:8]}"
        self.tmp.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.state_path = self.tmp / "mall-state.json"
        self.month = "2026-12"
        month_patch = mock.patch("tasks.mall.current_month_key", side_effect=lambda: self.month)
        month_patch.start()
        self.addCleanup(month_patch.stop)
        time_patch = mock.patch("tasks.mall.time", FakeTime())
        time_patch.start()
        self.addCleanup(time_patch.stop)

    def _task(self, state="main_world"):
        task = FakeMall({"UI Timeout": 5, "Mall Purchase Timeout": 3}, state=state)
        task.mall_state_path = str(self.state_path)
        return task

    def test_buys_once_per_month_and_skips_rest_of_month(self):
        task = self._task()
        result = task._run_mall_monthly_once()
        self.assertIn("商城月度采购完成", result)
        self.assertIn("审视弹 x5", result)
        self.assertIn("解谜弹 x5", result)
        self.assertEqual(load_purchased_month(self.state_path), "2026-12")
        begins = [call[2] for call in task.calls if call[0] == "begin"]
        self.assertEqual(begins, ["buy_audit", "buy_puzzle"])
        self.assertTrue(any("本月尚未采购，开始执行" in line for line in task.logs))
        self.assertTrue(any("商城月度采购（2026-12）完成" in line for line in task.logs))

        clicks_before = list(task.clicks)
        calls_before = list(task.calls)
        result2 = task._run_mall_monthly_once()
        self.assertIn("已采购（跳过）", result2)
        self.assertEqual(task.clicks, clicks_before, "当月已采购不应再打开商城/点击")
        self.assertEqual(task.calls, calls_before, "当月已采购不应再写账本")
        self.assertTrue(any("本月已采购，跳过（不打开商城）" in line for line in task.logs))

        self.month = "2027-01"
        result3 = task._run_mall_monthly_once()
        self.assertIn("商城月度采购完成", result3)
        self.assertEqual(load_purchased_month(self.state_path), "2027-01")
        self.assertGreater(len(task.clicks), len(clicks_before), "跨月 1 号后应重新采购")
        self.assertIn("审视弹 x5", result3)

    def test_recorded_current_month_skips_without_any_action(self):
        save_purchased_month(self.state_path, "2026-12")
        task = self._task(state="thought_gravel")
        result = task._run_mall_monthly_once()
        self.assertIn("商城月度采购 2026-12 已采购（跳过）", result)
        self.assertEqual(task.clicks, [])
        self.assertEqual(task.calls, [])

    def test_failed_purchase_does_not_record_month_so_next_run_retries(self):
        task = self._task()
        task._purchase_monthly_mall = mock.Mock(side_effect=[
            TaskDisabledException("购买失败"), "审视弹 x5（消耗 300）"])
        with self.assertRaises(TaskDisabledException):
            task._run_mall_monthly_once()
        self.assertFalse(self.state_path.exists(), "失败不得写月份，下一次一条龙要重新检测")
        result = task._run_mall_monthly_once()
        self.assertIn("商城月度采购完成", result)
        self.assertEqual(task._purchase_monthly_mall.call_count, 2)
        self.assertEqual(load_purchased_month(self.state_path), "2026-12")

    def test_mall_state_path_uses_config_folder_by_default(self):
        task = FakeMall({"UI Timeout": 2})
        task.config = SimpleNamespace(config_file=str(self.tmp / "OneDragonTask.json"))
        self.assertEqual(task._mall_state_path(), self.tmp / "mall-monthly-state.json")


if __name__ == "__main__":
    unittest.main()
