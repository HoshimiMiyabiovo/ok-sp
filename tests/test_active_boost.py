"""补活跃（boost_rules / active_boost）的离线测试（offline/planned）。

不连真实窗口/不发输入：阈值、进度解析、绿色品质像素筛选、库存核对用合成数据/合成帧；
流程 mock 取帧/OCR/点击/账本/咖啡回调。测试锁定阈值门控、缺省跳过回调、默认关闭、
ActionJournal、库存减少 1 回执与非绿色物品排除。
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import TaskDisabledException
from tasks import boost_rules
from tasks.active_boost import (
    ACTIVE_BOOST_CONFIG_DESCRIPTION, ACTIVE_BOOST_DEFAULT_CONFIG, ACTIVE_BOOST_GATE_KEY,
    ActiveBoostDailyTask, ActiveBoostFlowMixin, BAG_BACK_POINT,
)
from tasks.boost_rules import (
    OcrItem, GreenItem, RoamView, bag_slot_centers, choose_green_item,
    coffee_plan, dialog_confirm_points, green_slots, item_detail_valid, item_needed,
    parse_activity, parse_progress, parse_roam_view, parse_stack_count, plan_boost,
    requires_boost, stock_decremented, verified_after_use,
)
from tasks.framework.evidence import EvidenceLevel
from tasks.framework.journal import PendingOperationError


class FakeExecutor:
    def __init__(self):
        self.check_enabled_calls = 0

    def check_enabled(self):
        self.check_enabled_calls += 1


class FakeJournal:
    path = "memory"

    def __init__(self):
        self.pending = None
        self.calls = []

    def has_pending(self):
        return self.pending is not None

    def pending_message(self):
        return "存在未核验记录" if self.pending is not None else ""

    def assert_clear(self):
        if self.pending is not None:
            raise PendingOperationError("存在未核验记录")

    def begin(self, plan):
        self.assert_clear()
        self.pending = plan
        self.calls.append(("begin", plan.module_id, plan.action_id))
        return "token"

    def confirm(self, token, evidence=""):
        if token != "token" or not str(evidence).strip():
            raise PendingOperationError("回执不匹配或缺少证据")
        self.pending = None
        self.calls.append(("confirm", evidence))

    def mark_uncertain(self, token, reason):
        self.calls.append(("uncertain", reason))


class FakeBoost(ActiveBoostDailyTask):
    def __init__(self, config=None, frame=None):
        self.config = dict(config or {})
        self._executor = FakeExecutor()
        self.logs = []
        self._frame = frame if frame is not None else np.zeros((720, 1280, 3), dtype=np.uint8)
        self._claim_journal_override = FakeJournal()

    @property
    def frame(self):
        return self._frame

    def log_info(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def has_log(self, fragment):
        return any(fragment in line for line in self.logs)


def box(name, x=0.0, y=0.0, width=100.0, height=36.0):
    return SimpleNamespace(name=name, x=x, y=y, width=width, height=height)


def roi_items(energy=90, leisure=0, item=0, activity="60", item_go=True):
    """按 1280x720 基准构造城中漫游 OCR 条目（区域取自参考实现）。"""
    items = [OcrItem(activity, 255, 540),
             OcrItem("累计消耗150点精力", 430, 225),
             OcrItem("进度%d/150" % energy, 430, 273),
             OcrItem("累计消耗10点空闲行程", 430, 337),
             OcrItem("进度%d/10" % leisure, 430, 385),
             OcrItem("使用任意1个消耗品", 430, 450),
             OcrItem("进度%d/1" % item, 430, 498)]
    if item_go:
        items.append(OcrItem("前往", 1028, 470))
    return items


def hsv_pixel(h, s, v):
    bgr = cv2.cvtColor(np.uint8([[[h, s, v]]]), cv2.COLOR_HSV2BGR)
    return tuple(int(channel) for channel in bgr[0, 0])


def paint_green_slot(frame, base_x, base_y, color, strip_value=0, band_pixels=None):
    frame[base_y + 24:base_y + 33, base_x - 35:base_x + 27] = color
    frame[base_y + 37:base_y + 46, base_x - 34:base_x - 15] = (strip_value, strip_value,
                                                                 strip_value)
    if band_pixels is not None:
        frame[base_y + 24:base_y + 24 + band_pixels, base_x - 34:base_x + 26] = 0


class ThresholdRulesTest(unittest.TestCase):
    def test_requires_boost_boundaries(self):
        for activity, energy, expected in ((0, 0, True), (99, 149, True), (100, 0, False),
                                           (0, 150, False), (120, 20, False), (20, 200, False),
                                           (None, 0, False), (0, None, False), (-1, 0, False),
                                           (0, -5, False), ("80", "100", True)):
            self.assertEqual(requires_boost(activity, energy), expected,
                             (activity, energy))
        self.assertFalse(requires_boost(50, 50, activity_target=40))
        self.assertFalse(requires_boost(50, 50, energy_target=50))

    def test_coffee_plan_only_when_leisure_incomplete(self):
        for leisure, expected in ((0, True), (9, True), (10, False), (None, False),
                                  (-1, False), (11, False)):
            plan = coffee_plan(50, 80, leisure)
            self.assertEqual(plan is not None, expected, leisure)
        plan = coffee_plan(50, 80, 0)
        self.assertEqual(plan, {"mode": "peak", "rounds": 1, "portions": 5,
                                "leisure_points": 10})
        self.assertIsNone(coffee_plan(100, 80, 0))
        self.assertIsNone(coffee_plan(50, 150, 0))
        self.assertTrue(boost_rules.coffee_needed(50, 80, 0))
        self.assertFalse(boost_rules.coffee_needed(50, 80, 10))

    def test_item_needed_only_progress_zero(self):
        for progress, expected in ((0, True), (1, False), (2, False), (None, False), ("0", True)):
            self.assertEqual(item_needed(50, 80, progress), expected, progress)
        self.assertFalse(item_needed(100, 80, 0))
        self.assertFalse(item_needed(50, 150, 0))

    def test_plan_boost_order_and_flags(self):
        self.assertEqual(plan_boost(50, 80, 0, 0), ["coffee", "item"])
        self.assertEqual(plan_boost(50, 80, 10, 0), ["item"])
        self.assertEqual(plan_boost(50, 80, 0, 1), ["coffee"])
        self.assertEqual(plan_boost(50, 80, 0, 0, allow_coffee=False), ["item"])
        self.assertEqual(plan_boost(50, 80, 0, 0, allow_item=False), ["coffee"])
        self.assertEqual(plan_boost(100, 80, 0, 0), [])
        self.assertEqual(plan_boost(50, 150, 0, 0), [])
        self.assertEqual(plan_boost(50, 80, None, None), [])
        self.assertEqual(plan_boost(None, None, 0, 0), [])


class RoamParseTest(unittest.TestCase):
    def test_activity_and_progress_parsing(self):
        self.assertEqual(parse_activity(["80"]), 80)
        self.assertEqual(parse_activity(["120"]), 100)
        self.assertEqual(parse_activity(["80", "8 0"]), 80)
        self.assertIsNone(parse_activity(["80", "90"]))
        self.assertIsNone(parse_activity(["非数字"]))
        self.assertIsNone(parse_activity([]))
        self.assertEqual(parse_progress("进度0/1"), (0, 1))
        self.assertEqual(parse_progress("进 度 3 / 3"), (3, 3))
        self.assertIsNone(parse_progress("进度2/1"))
        self.assertIsNone(parse_progress("进度0/0"))
        self.assertIsNone(parse_progress("领取"))

    def test_parse_roam_view_pairs_rows_by_y_and_returns_go_point(self):
        view = parse_roam_view(roi_items(), 1280, 720)
        self.assertTrue(view.valid)
        self.assertEqual(view.activity, 60)
        self.assertEqual(view.energy, 90)
        self.assertEqual(view.leisure, 0)
        self.assertEqual(view.item, 0)
        self.assertIsNotNone(view.item_go)
        self.assertAlmostEqual(view.item_go[0], 1028.0 / 1280.0, places=4)
        self.assertAlmostEqual(view.item_go[1], 470.0 / 720.0, places=4)

    def test_item_go_requires_progress_zero_and_unique_near_button(self):
        self.assertIsNone(parse_roam_view(roi_items(item=1), 1280, 720).item_go)
        items = roi_items() + [OcrItem("前往", 1028, 472)]
        self.assertIsNone(parse_roam_view(items, 1280, 720).item_go)
        self.assertIsNone(parse_roam_view(roi_items(item_go=False), 1280, 720).item_go)
        # 按钮离对应任务行太远不算
        far = [item for item in roi_items(item_go=False)]
        far.append(OcrItem("前往", 1028, 600))
        self.assertIsNone(parse_roam_view(far, 1280, 720).item_go)

    def test_missing_or_conflicting_progress_returns_none_not_guess(self):
        items = [item for item in roi_items(energy=90) if item.text != "进度90/150"]
        self.assertIsNone(parse_roam_view(items, 1280, 720).energy)
        # 进度行 y 偏移超出 39..55 范围
        bad_offset = [OcrItem(item.text, item.x, item.y + 80 if item.text == "进度90/150" else item.y)
                      for item in roi_items(energy=90)]
        self.assertIsNone(parse_roam_view(bad_offset, 1280, 720).energy)
        conflict = roi_items(energy=90) + [OcrItem("累计消耗150点精力", 430, 500),
                                          OcrItem("进度120/150", 430, 548)]
        self.assertIsNone(parse_roam_view(conflict, 1280, 720).energy)
        self.assertFalse(parse_roam_view(roi_items(), 0, 0).valid)
        self.assertFalse(parse_roam_view([], 1280, 720).valid is False)
        empty = parse_roam_view([], 1280, 720)
        self.assertIsNone(empty.activity)
        self.assertIsNone(empty.energy)

    def test_custom_titles_and_button_text(self):
        items = [OcrItem("5", 255, 540),
                 OcrItem("耗精力", 430, 225), OcrItem("进度30/150", 430, 273),
                 OcrItem("耗行程", 430, 337), OcrItem("进度10/10", 430, 385),
                 OcrItem("用道具", 430, 450), OcrItem("进度0/1", 430, 498),
                 OcrItem("去", 1028, 470)]
        targets = boost_rules.default_roam_targets(
            energy_title="耗精力", leisure_title="耗行程", item_title="用道具")
        view = parse_roam_view(items, 1280, 720, targets=targets, button_text="去")
        self.assertEqual(view.activity, 5)
        self.assertEqual(view.energy, 30)
        self.assertEqual(view.leisure, 10)
        self.assertEqual(view.item, 0)
        self.assertIsNotNone(view.item_go)


class GreenItemRulesTest(unittest.TestCase):
    def test_bag_slot_centers_grid(self):
        centers = bag_slot_centers(1280, 720)
        self.assertEqual(len(centers), 45)
        self.assertEqual(centers[0], (76.0, 135.0))
        self.assertEqual(centers[1], (172.0, 135.0))
        self.assertEqual(centers[-1], (844.0, 575.0))
        self.assertEqual(bag_slot_centers(0, 720), [])

    def test_green_slots_uses_rarity_band_and_dark_count_strip(self):
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        green = hsv_pixel(70, 100, 100)
        blue = hsv_pixel(110, 120, 140)
        paint_green_slot(frame, 268, 135, green)
        paint_green_slot(frame, 364, 135, blue)
        paint_green_slot(frame, 460, 135, green, strip_value=200)
        paint_green_slot(frame, 556, 135, green, band_pixels=300)
        detected = green_slots(frame)
        self.assertIn((268.0, 135.0), detected)
        self.assertNotIn((364.0, 135.0), detected)
        self.assertNotIn((460.0, 135.0), detected)
        self.assertNotIn((556.0, 135.0), detected)
        self.assertLess(len(detected), 45)
        self.assertEqual(green_slots(None), [])

    def test_green_slots_scales_to_frame_size(self):
        frame = np.zeros((1440, 2560, 3), dtype=np.uint8)
        green = hsv_pixel(70, 100, 100)
        sx, sy = 2.0, 2.0
        base_x, base_y = 268, 135
        frame[int((base_y + 24) * sy):int((base_y + 33) * sy),
              int((base_x - 35) * sx):int((base_x + 27) * sx)] = green
        detected = green_slots(frame)
        self.assertIn((base_x * sx, base_y * sy), detected)

    def test_stack_count_and_choose_green_item(self):
        self.assertEqual(parse_stack_count(["9"]), 9)
        self.assertEqual(parse_stack_count(["9", "9"]), 9)
        self.assertIsNone(parse_stack_count(["9", "8"]))
        self.assertIsNone(parse_stack_count(["0"]))
        self.assertIsNone(parse_stack_count(["x9"]))
        self.assertIsNone(parse_stack_count([]))
        self.assertEqual(choose_green_item([GreenItem(1, 1, 3), GreenItem(2, 2, 9),
                                            GreenItem(3, 3, 3)]).count, 9)
        # 数量并列取先出现（上到下/左到右）
        self.assertEqual(choose_green_item([GreenItem(1, 1, 5), GreenItem(2, 2, 5)]).x, 1)
        self.assertIsNone(choose_green_item([GreenItem(1, 1, 3), GreenItem(2, 2, None)]))
        self.assertIsNone(choose_green_item([]))
        self.assertIsNone(choose_green_item([GreenItem(1, 1, 0)]))

    def test_verified_after_use_and_stock(self):
        chosen = GreenItem(268, 135, 3)
        self.assertTrue(verified_after_use([chosen], [GreenItem(268, 135, 2)], chosen))
        self.assertFalse(verified_after_use([chosen], [GreenItem(268, 135, 3)], chosen))
        self.assertFalse(verified_after_use([chosen], [], chosen))
        self.assertFalse(verified_after_use([chosen], [GreenItem(500, 135, 2)], chosen))
        single = GreenItem(268, 135, 1)
        other = GreenItem(364, 135, 5)
        self.assertTrue(verified_after_use([single, other], [other], single))
        self.assertFalse(verified_after_use([single, other], [single, other], single))
        self.assertFalse(verified_after_use([single], [GreenItem(268, 135, 1)], single))
        self.assertTrue(stock_decremented(3, 2))
        self.assertFalse(stock_decremented(3, 3))
        self.assertFalse(stock_decremented(None, 2))
        self.assertFalse(stock_decremented(0, -1))

    def test_item_detail_valid(self):
        self.assertTrue(item_detail_valid(["粗糙燕麦棒", "消耗品"], ["x9"], 9))
        self.assertTrue(item_detail_valid(["消耗品"], ["X 9"], 9))
        self.assertFalse(item_detail_valid(["粗糙燕麦棒"], ["x9"], 9))
        self.assertFalse(item_detail_valid(["消耗品"], ["x8"], 9))
        self.assertFalse(item_detail_valid(["消耗品"], ["x9", "x8"], 9))
        self.assertFalse(item_detail_valid(["消耗品"], [], 9))
        self.assertFalse(item_detail_valid(["消耗品"], ["x9"], None))
        self.assertTrue(item_detail_valid(["材料"], ["x2"], 2, category_text="材料"))

    def test_dialog_confirm_points(self):
        cancel = box("取消", 500, 500)
        confirm = box("确认", 760, 502)
        result = dialog_confirm_points([cancel, confirm], effect_texts=["恢复 10 点精力"])
        self.assertIsNotNone(result)
        self.assertIs(result[0], cancel)
        self.assertIs(result[1], confirm)
        self.assertIsNone(dialog_confirm_points([cancel, confirm],
                                                effect_texts=["使用数量 1"]))
        # 风险词命中的多种写法都不确认
        for word in ("数量", "购买", "支付", "兑换", "出售", "丢弃", "分解",
                     "消耗金币", "全部使用"):
            self.assertIsNone(dialog_confirm_points([cancel, confirm],
                                                    effect_texts=["x " + word]), word)
        # 位置反了或不同行或按钮数不对都不确认
        self.assertIsNone(dialog_confirm_points([box("取消", 800, 500),
                                                 box("确认", 700, 500)]))
        self.assertIsNone(dialog_confirm_points([cancel, box("确认", 760, 560)]))
        self.assertIsNone(dialog_confirm_points([cancel]))
        self.assertIsNone(dialog_confirm_points([cancel, confirm, box("取消", 10, 10)]))
        custom = dialog_confirm_points([box("否", 500, 500), box("是", 760, 500)],
                                       cancel_text="否", confirm_text="是")
        self.assertIsNotNone(custom)


class ActiveBoostFlowTest(unittest.TestCase):
    def test_gate_closed_skips_without_input(self):
        task = FakeBoost()
        with mock.patch.object(task, "_open_roam_page") as open_page, \
                mock.patch.object(task, "_use_green_item") as use_item:
            self.assertEqual(task._run_active_boost(), "未启用")
        open_page.assert_not_called()
        use_item.assert_not_called()
        self.assertTrue(task.has_log("跳过补活跃"))

    def test_unknown_read_skips_and_returns_main_world(self):
        task = FakeBoost({ACTIVE_BOOST_GATE_KEY: True})
        with mock.patch.object(task, "_open_roam_page"), \
                mock.patch.object(task, "_read_roam_view", return_value=None), \
                mock.patch.object(task, "_return_to_main_world") as back, \
                mock.patch.object(task, "_use_green_item") as use_item:
            self.assertEqual(task._run_active_boost(), "读数未知，跳过")
        back.assert_called_once()
        use_item.assert_not_called()

    def test_threshold_not_met_skips_actions(self):
        task = FakeBoost({ACTIVE_BOOST_GATE_KEY: True})
        view = RoamView(activity=100, energy=150, leisure=0, item=0, item_go=(0.5, 0.5))
        with mock.patch.object(task, "_open_roam_page"), \
                mock.patch.object(task, "_read_roam_view", return_value=view), \
                mock.patch.object(task, "_return_to_main_world") as back, \
                mock.patch.object(task, "_use_green_item") as use_item:
            self.assertEqual(task._run_active_boost(), "无需补充")
        back.assert_called_once()
        use_item.assert_not_called()

    def test_coffee_only_calls_injected_callback_with_peak_plan(self):
        task = FakeBoost({ACTIVE_BOOST_GATE_KEY: True})
        seen = {}

        def runner(host, plan):
            seen["host"] = host
            seen["plan"] = plan
            return "peak-ok"

        task.set_coffee_runner(runner)
        view = RoamView(activity=50, energy=80, leisure=0, item=1, item_go=None)
        with mock.patch.object(task, "_open_roam_page"), \
                mock.patch.object(task, "_read_roam_view", return_value=view), \
                mock.patch.object(task, "_return_to_main_world") as back, \
                mock.patch.object(task, "_use_green_item") as use_item:
            summary = task._run_active_boost()
        self.assertIs(seen["host"], task)
        self.assertEqual(seen["plan"], {"mode": "peak", "rounds": 1, "portions": 5,
                                        "leisure_points": 10})
        self.assertIn("峰值咖啡", summary)
        self.assertIn("peak-ok", summary)
        self.assertGreaterEqual(back.call_count, 1)
        use_item.assert_not_called()
        self.assertIsNone(task._claim_journal_override.pending)

    def test_coffee_missing_runner_skips(self):
        task = FakeBoost({ACTIVE_BOOST_GATE_KEY: True})
        view = RoamView(activity=50, energy=80, leisure=0, item=1, item_go=None)
        with mock.patch.object(task, "_open_roam_page"), \
                mock.patch.object(task, "_read_roam_view", return_value=view), \
                mock.patch.object(task, "_return_to_main_world") as back, \
                mock.patch.object(task, "_use_green_item") as use_item:
            summary = task._run_active_boost()
        self.assertIn("未注入回调", summary)
        self.assertIn("跳过", summary)
        back.assert_called_once()
        use_item.assert_not_called()

    def test_coffee_callback_exception_fails_with_evidence(self):
        task = FakeBoost({ACTIVE_BOOST_GATE_KEY: True})
        task.set_coffee_runner(lambda host, plan: 1 / 0)
        view = RoamView(activity=50, energy=80, leisure=0, item=1, item_go=None)
        with mock.patch.object(task, "_open_roam_page"), \
                mock.patch.object(task, "_read_roam_view", return_value=view), \
                mock.patch.object(task, "_return_to_main_world"), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._run_active_boost()
        shot.assert_called_once_with("active_boost_coffee_failed")
        self.assertIn("ZeroDivisionError", str(ctx.exception))

    def test_set_coffee_runner_rejects_non_callable(self):
        task = FakeBoost()
        with self.assertRaises(TypeError):
            task.set_coffee_runner("not-callable")
        task.set_coffee_runner(lambda host, plan: True)
        self.assertTrue(task._active_coffee_runner() is not None)
        task.set_coffee_runner(None)
        self.assertIsNone(task._active_coffee_runner())

    def test_item_only_clicks_go_and_verifies_without_coffee(self):
        task = FakeBoost({ACTIVE_BOOST_GATE_KEY: True})
        first = RoamView(activity=50, energy=80, leisure=10, item=0, item_go=(0.3, 0.4))
        fresh = RoamView(activity=55, energy=90, leisure=10, item=0, item_go=(0.31, 0.41))
        with mock.patch.object(task, "_open_roam_page"), \
                mock.patch.object(task, "_read_roam_view", side_effect=[first, fresh]), \
                mock.patch.object(task, "_use_green_item",
                                  return_value="已使用 1 个并核对库存") as use_item, \
                mock.patch.object(task, "_return_to_main_world") as back, \
                mock.patch.object(task, "_run_peak_coffee") as coffee:
            summary = task._run_active_boost()
        coffee.assert_not_called()
        use_item.assert_called_once_with((0.31, 0.41))
        self.assertIn("绿色消耗品", summary)
        back.assert_called_once()

    def test_item_go_missing_skips(self):
        task = FakeBoost({ACTIVE_BOOST_GATE_KEY: True})
        view = RoamView(activity=50, energy=80, leisure=10, item=0, item_go=None)
        with mock.patch.object(task, "_open_roam_page"), \
                mock.patch.object(task, "_read_roam_view", side_effect=[view, view]), \
                mock.patch.object(task, "_use_green_item") as use_item, \
                mock.patch.object(task, "_return_to_main_world"):
            summary = task._run_active_boost()
        use_item.assert_not_called()
        self.assertIn("未识别到「前往」按钮", summary)

    def test_coffee_then_item_reopens_roam_and_rechecks(self):
        task = FakeBoost({ACTIVE_BOOST_GATE_KEY: True})
        task.set_coffee_runner(lambda host, plan: "ok")
        first = RoamView(activity=50, energy=80, leisure=0, item=0, item_go=(0.3, 0.4))
        refreshed = RoamView(activity=70, energy=90, leisure=10, item=0, item_go=(0.4, 0.5))
        with mock.patch.object(task, "_open_roam_page") as open_page, \
                mock.patch.object(task, "_read_roam_view",
                                  side_effect=[first, refreshed]), \
                mock.patch.object(task, "_use_green_item",
                                  return_value="已使用 1 个并核对库存") as use_item, \
                mock.patch.object(task, "_return_to_main_world") as back:
            summary = task._run_active_boost()
        self.assertEqual(open_page.call_count, 2)
        use_item.assert_called_once_with((0.4, 0.5))
        self.assertIn("峰值咖啡", summary)
        self.assertIn("绿色消耗品", summary)
        self.assertGreaterEqual(back.call_count, 2)

    def test_coffee_then_item_no_longer_needed(self):
        task = FakeBoost({ACTIVE_BOOST_GATE_KEY: True})
        task.set_coffee_runner(lambda host, plan: "ok")
        first = RoamView(activity=50, energy=80, leisure=0, item=0, item_go=(0.3, 0.4))
        refreshed = RoamView(activity=70, energy=90, leisure=10, item=1, item_go=None)
        with mock.patch.object(task, "_open_roam_page"), \
                mock.patch.object(task, "_read_roam_view",
                                  side_effect=[first, refreshed]), \
                mock.patch.object(task, "_use_green_item") as use_item, \
                mock.patch.object(task, "_return_to_main_world"):
            summary = task._run_active_boost()
        use_item.assert_not_called()
        self.assertIn("已无需补充", summary)

    def test_click_roam_point_uses_proportional_box(self):
        task = FakeBoost()
        go_box = box("bag_item_go")
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "box_of_screen", return_value=go_box) as box_of_screen, \
                mock.patch.object(task, "click") as click:
            result = task._click_roam_point((0.3, 0.4), "bag_item_go")
        self.assertIs(result, go_box)
        click.assert_called_once()
        self.assertIs(click.call_args[0][0], go_box)
        args, kwargs = box_of_screen.call_args
        self.assertAlmostEqual(args[0] + kwargs["width"] / 2, 0.3, places=6)
        self.assertAlmostEqual(args[1] + kwargs["height"] / 2, 0.4, places=6)

    def test_is_bag_page_requires_marker_and_use(self):
        task = FakeBoost()
        self.assertTrue(task._is_bag_page([box("消耗品"), box("使用")]))
        self.assertFalse(task._is_bag_page([box("消耗品")]))
        self.assertFalse(task._is_bag_page([box("使用")]))
        self.assertFalse(task._is_bag_page([]))

    def test_wait_bag_page_timeout(self):
        task = FakeBoost({"Bag Page Timeout": 0.0})
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_active_ocr_items", return_value=[]), \
                mock.patch.object(task, "_safe_sleep"):
            self.assertFalse(task._wait_bag_page())
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_active_ocr_items",
                                  return_value=[box("消耗品"), box("使用")]), \
                mock.patch.object(task, "_safe_sleep"):
            self.assertTrue(task._wait_bag_page())

    def test_use_green_item_opens_bag_and_fails_with_evidence(self):
        task = FakeBoost({ACTIVE_BOOST_GATE_KEY: True})
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_click_roam_point") as click_point, \
                mock.patch.object(task, "_wait_bag_page", return_value=False), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task._use_green_item((0.3, 0.4))
        click_point.assert_called_once_with((0.3, 0.4), "bag_item_go")
        shot.assert_called_once_with("active_boost_bag_page_failed")

    def test_use_green_item_in_bag_success_journal_and_confirm(self):
        task = FakeBoost({ACTIVE_BOOST_GATE_KEY: True})
        before = [GreenItem(268, 135, 9)]
        slot_box = box("bag_green_item")
        use_box = box("使用", 1100, 650)
        items = [box("消耗品"), use_box]
        with mock.patch.object(task, "_active_ocr_items", return_value=items), \
                mock.patch.object(task, "_read_bag_green_items", return_value=before), \
                mock.patch.object(task, "_read_bag_item_detail",
                                  return_value=(["粗糙燕麦棒", "消耗品"], ["x9"])), \
                mock.patch.object(task, "_bag_slot_box", return_value=slot_box), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_wait_bag_use_result", return_value="used"), \
                mock.patch.object(task, "_leave_bag_to_main_world") as leave, \
                mock.patch.object(task, "click") as click:
            result = task._use_green_item_in_bag()
        self.assertEqual(result, "已使用 1 个并核对库存")
        self.assertEqual(click.call_count, 2)  # 选格位 + 使用
        self.assertIs(click.call_args_list[0][0][0], slot_box)
        self.assertIs(click.call_args_list[1][0][0], use_box)
        leave.assert_called_once()
        calls = task._claim_journal_override.calls
        self.assertEqual(calls[0], ("begin", "active_boost", "use_green_item"))
        self.assertEqual(calls[1][0], "confirm")
        self.assertIsNone(task._claim_journal_override.pending)

    def test_bag_unknown_stock_skips_without_input(self):
        task = FakeBoost({ACTIVE_BOOST_GATE_KEY: True})
        with mock.patch.object(task, "_active_ocr_items",
                                  return_value=[box("消耗品"), box("使用")]), \
                mock.patch.object(task, "_read_bag_green_items",
                                  return_value=[GreenItem(268, 135, 5),
                                                GreenItem(364, 135, None)]), \
                mock.patch.object(task, "_leave_bag_to_main_world") as leave, \
                mock.patch.object(task, "click") as click:
            result = task._use_green_item_in_bag()
        self.assertEqual(result, "库存无法核对，跳过")
        click.assert_not_called()
        leave.assert_called_once()
        self.assertEqual(task._claim_journal_override.calls, [])
        self.assertTrue(task.has_log("库存数量无法核对"))

    def test_bag_no_green_items_skips(self):
        task = FakeBoost({ACTIVE_BOOST_GATE_KEY: True})
        with mock.patch.object(task, "_active_ocr_items",
                                  return_value=[box("消耗品"), box("使用")]), \
                mock.patch.object(task, "_read_bag_green_items", return_value=[]), \
                mock.patch.object(task, "_leave_bag_to_main_world") as leave, \
                mock.patch.object(task, "click") as click:
            result = task._use_green_item_in_bag()
        self.assertEqual(result, "未发现绿色消耗品，跳过")
        click.assert_not_called()
        leave.assert_called_once()

    def test_bag_detail_invalid_fails_before_use(self):
        task = FakeBoost({ACTIVE_BOOST_GATE_KEY: True})
        with mock.patch.object(task, "_active_ocr_items",
                                  return_value=[box("消耗品"), box("使用")]), \
                mock.patch.object(task, "_read_bag_green_items",
                                  return_value=[GreenItem(268, 135, 9)]), \
                mock.patch.object(task, "_bag_slot_box", return_value="slot"), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_read_bag_item_detail",
                                  return_value=(["杂物"], ["x9"])), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task._use_green_item_in_bag()
        self.assertEqual(click.call_count, 1)  # 只点了格位，没有点使用
        shot.assert_called_once_with("active_boost_item_detail_invalid")
        self.assertEqual(task._claim_journal_override.calls, [])

    def test_bag_use_button_missing_fails_before_journal(self):
        task = FakeBoost({ACTIVE_BOOST_GATE_KEY: True})
        with mock.patch.object(task, "_active_ocr_items",
                                  return_value=[box("消耗品")]), \
                mock.patch.object(task, "_read_bag_green_items",
                                  return_value=[GreenItem(268, 135, 9)]), \
                mock.patch.object(task, "_bag_slot_box", return_value="slot"), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_read_bag_item_detail",
                                  return_value=(["消耗品"], ["x9"])), \
                mock.patch.object(task, "_is_bag_page", return_value=True), \
                mock.patch.object(task, "_find_bag_use_button", return_value=None), \
                mock.patch.object(task, "click"), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task._use_green_item_in_bag()
        shot.assert_called_once_with("active_boost_use_button_missing")
        self.assertEqual(task._claim_journal_override.calls, [])

    def test_bag_use_unverified_marks_uncertain(self):
        task = FakeBoost({ACTIVE_BOOST_GATE_KEY: True})
        with mock.patch.object(task, "_active_ocr_items",
                                  return_value=[box("消耗品"), box("使用")]), \
                mock.patch.object(task, "_read_bag_green_items",
                                  return_value=[GreenItem(268, 135, 9)]), \
                mock.patch.object(task, "_bag_slot_box", return_value="slot"), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_read_bag_item_detail",
                                  return_value=(["消耗品"], ["x9"])), \
                mock.patch.object(task, "_wait_bag_use_result", return_value=None), \
                mock.patch.object(task, "click"), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task._use_green_item_in_bag()
        shot.assert_called_once_with("active_boost_item_use_unverified")
        calls = task._claim_journal_override.calls
        self.assertEqual(calls[0], ("begin", "active_boost", "use_green_item"))
        self.assertEqual(calls[1][0], "uncertain")
        self.assertIsNotNone(task._claim_journal_override.pending)

    def test_wait_bag_use_result_success_and_dialog_confirm_once(self):
        task = FakeBoost({"Bag Use Receipt Timeout": 5.0})
        chosen = GreenItem(268, 135, 3)
        before = [chosen]
        after = [GreenItem(268, 135, 2)]
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_active_ocr_items", return_value=[]), \
                mock.patch.object(task, "_read_bag_dialog", return_value=None), \
                mock.patch.object(task, "_read_bag_green_items", return_value=after), \
                mock.patch.object(task, "_safe_sleep"):
            self.assertEqual(task._wait_bag_use_result(chosen, before), "used")
        cancel = box("取消", 500, 500)
        confirm = box("确认", 760, 500)
        task2 = FakeBoost({"Bag Use Receipt Timeout": 5.0})
        with mock.patch.object(task2, "_foreground_frame"), \
                mock.patch.object(task2, "_active_ocr_items", return_value=[]), \
                mock.patch.object(task2, "_read_bag_dialog",
                                  side_effect=[(cancel, confirm), None]), \
                mock.patch.object(task2, "_read_bag_green_items", return_value=after), \
                mock.patch.object(task2, "_ensure_foreground"), \
                mock.patch.object(task2, "_safe_sleep"), \
                mock.patch.object(task2, "click") as click:
            self.assertEqual(task2._wait_bag_use_result(chosen, before), "used")
        click.assert_called_once()
        self.assertIs(click.call_args[0][0], confirm)

    def test_wait_bag_use_result_dialog_persisting_clicks_cancel_once(self):
        task = FakeBoost({"Bag Use Receipt Timeout": 5.0})
        chosen = GreenItem(268, 135, 3)
        cancel = box("取消", 500, 500)
        confirm = box("确认", 760, 500)
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_active_ocr_items", return_value=[]), \
                mock.patch.object(task, "_read_bag_dialog",
                                  return_value=(cancel, confirm)), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_safe_sleep"), \
                mock.patch.object(task, "click") as click:
            self.assertIsNone(task._wait_bag_use_result(chosen, [chosen]))
        self.assertEqual([call.args[0] for call in click.call_args_list], [confirm, cancel])

    def test_wait_bag_use_result_timeout_when_stock_unchanged(self):
        task = FakeBoost({"Bag Use Receipt Timeout": 0.0})
        chosen = GreenItem(268, 135, 3)
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_active_ocr_items", return_value=[]), \
                mock.patch.object(task, "_read_bag_dialog", return_value=None), \
                mock.patch.object(task, "_read_bag_green_items", return_value=[chosen]), \
                mock.patch.object(task, "_safe_sleep"):
            self.assertIsNone(task._wait_bag_use_result(chosen, [chosen]))

    def test_read_bag_dialog_filters_buttons_and_risk_text(self):
        task = FakeBoost()
        items = [box("取消", 500, 500), box("确认", 760, 500), box("恢复精力")]
        result = task._read_bag_dialog(items)
        self.assertIsNotNone(result)
        risky = items + [box("购买")]
        self.assertIsNone(task._read_bag_dialog(risky))
        self.assertIsNone(task._read_bag_dialog([box("使用")]))

    def test_read_bag_green_items_reads_counts_for_each_slot(self):
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        green = hsv_pixel(70, 100, 100)
        paint_green_slot(frame, 268, 135, green)
        paint_green_slot(frame, 364, 135, green)
        task = FakeBoost()
        task._frame = frame
        with mock.patch.object(task, "_read_bag_stack_count", side_effect=[9, 3]):
            items = task._read_bag_green_items(frame)
        self.assertEqual([(int(item.x), int(item.y), item.count) for item in items],
                         [(268, 135, 9), (364, 135, 3)])

    def test_read_bag_stack_count_uses_scaled_crop_and_ocr(self):
        task = FakeBoost()
        frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        with mock.patch.object(task, "_ocr_crop_texts", return_value=["7"]) as ocr_crop:
            count = task._read_bag_stack_count(268, 135, frame)
        self.assertEqual(count, 7)
        ocr_crop.assert_called_once()
        args, kwargs = ocr_crop.call_args
        self.assertEqual(args[0].shape[:2], (17, 66))  # y+35..52, x-33..33 @1280x720
        self.assertEqual(kwargs.get("zoom"), 3.0)

    def test_read_roam_view_uses_regions_and_logs(self):
        task = FakeBoost()
        task._frame = np.zeros((720, 1280, 3), dtype=np.uint8)
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_active_ocr_items", return_value=roi_items()):
            view = task._read_roam_view()
        self.assertEqual(view.activity, 60)
        self.assertEqual(view.item, 0)
        self.assertIsNotNone(view.item_go)
        self.assertTrue(task.has_log("城中漫游读数"))
        with mock.patch.object(task, "_foreground_frame"):
            task._frame = None
            self.assertIsNone(task._read_roam_view())

    def test_leave_bag_clicks_blank_back_point_then_main_world(self):
        task = FakeBoost()
        back_box = box("bag_back")
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "box_of_screen", return_value=back_box) as box_of_screen, \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_return_to_main_world") as back:
            task._leave_bag_to_main_world()
        click.assert_called_once()
        self.assertIs(click.call_args[0][0], back_box)
        back.assert_called_once()
        args, kwargs = box_of_screen.call_args
        point_x, point_y = (float(part) for part in BAG_BACK_POINT.split(","))
        self.assertAlmostEqual(args[0] + kwargs["width"] / 2, point_x, places=4)
        self.assertAlmostEqual(args[1] + kwargs["height"] / 2, point_y, places=4)

    def test_leave_bag_prefers_configured_back_text(self):
        task = FakeBoost({"Bag Back Text": "返回"})
        back_box = box("返回", 1200, 40)
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_find_boxes_containing", return_value=[back_box]), \
                mock.patch.object(task, "box_of_screen") as box_of_screen, \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_return_to_main_world"):
            task._leave_bag_to_main_world()
        click.assert_called_once()
        self.assertIs(click.call_args[0][0], back_box)
        box_of_screen.assert_not_called()

    def test_run_requires_admin_and_gate(self):
        task = FakeBoost()
        with mock.patch("tasks.active_boost.is_admin", return_value=False):
            with self.assertRaises(TaskDisabledException):
                task.run()
        with mock.patch("tasks.active_boost.is_admin", return_value=True), \
                mock.patch.object(task, "_attach_game") as attach:
            task.run()
        attach.assert_not_called()
        self.assertTrue(task.has_log("跳过补活跃"))

    def test_default_config_gate_off_and_planned(self):
        from ok import BaseTask

        def fake_base_init(self, *args, **kwargs):
            self.default_config = {}
            self.config = {}
            self.config_description = {}
            self.info = {}
            self._enabled = False
            self.name = ""
            self.description = ""
            self.logger = mock.Mock()

        with mock.patch.object(BaseTask, "__init__", fake_base_init):
            task = ActiveBoostDailyTask()
        self.assertFalse(task.visible)
        self.assertEqual(task.evidence, EvidenceLevel.PLANNED)
        self.assertFalse(task.default_config[ACTIVE_BOOST_GATE_KEY])
        self.assertTrue(task.default_config["Boost With Coffee"])
        self.assertTrue(task.default_config["Boost With Green Item"])
        for key in ACTIVE_BOOST_CONFIG_DESCRIPTION:
            self.assertIn(key, task.config_description, key)
        for key in ACTIVE_BOOST_DEFAULT_CONFIG:
            self.assertIn(key, task.default_config, key)
        doc = sys.modules[ActiveBoostFlowMixin.__module__].__doc__ or ""
        self.assertIn("offline/planned", doc)
        self.assertIn("未实机验证", doc)


if __name__ == "__main__":
    unittest.main(verbosity=2)
