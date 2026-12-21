"""城市地产收益领取（tasks/estate.py）离线测试。

不连真实窗口：流程用 mock 注入读数/点击/账本；像素与 OCR 识别回归在
tests/test_launcher_page.py（单一 TaskTestCase 类）用 ok_templates/estate_*.png 夹具。
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import Box, TaskDisabledException
from tasks.estate import (
    ESTATE_AMOUNT_CELLS,
    ESTATE_BALANCE_COLUMNS,
    ESTATE_BALANCE_ROWS,
    ESTATE_ENTRY_TEXT,
    ESTATE_READY_TEXTS,
    ESTATE_STATUS_REGION,
    EstateDailyTask,
    EstateFlowMixin,
)
from tasks.estate_rules import EstateView


def estate_view(**overrides):
    values = dict(
        page="地产", balance=(14500, 41000), amount=(77, 0), rate=(9, 0),
        milestone=(100, 10000), milestone_ready=False,
        available=True, cooldown=None,
    )
    values.update(overrides)
    return EstateView(**values)


class FakeEstate(EstateFlowMixin):
    def __init__(self, config=None):
        self.config = dict(config or {})
        self.logs = []
        self.calls = []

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
        return getattr(self, "_frame", None)

    def log_info(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def has_log(self, fragment):
        return any(fragment in line for line in self.logs)

    def _fail_with_evidence(self, reason, screenshot_name="task_failed"):
        self.calls.append(("fail", reason, screenshot_name))
        raise TaskDisabledException(reason)

    def _begin_claim(self, *args, **kwargs):
        self.calls.append(("begin", args, kwargs))
        return "token"

    def _confirm_claim(self, token, evidence):
        self.calls.append(("confirm", token, evidence))

    def _mark_claim_uncertain(self, token, reason):
        self.calls.append(("uncertain", token, reason))


class ParseHelpersTest(unittest.TestCase):
    def test_box_number_handles_prefix_and_commas(self):
        self.assertEqual(EstateFlowMixin._estate_box_number("19,437"), 19437)
        self.assertEqual(EstateFlowMixin._estate_box_number("命100"), 100)
        self.assertEqual(EstateFlowMixin._estate_box_number("+9/分钟"), 9)
        self.assertEqual(EstateFlowMixin._estate_box_number("1/2"), None)
        self.assertIsNone(EstateFlowMixin._estate_box_number("C"))

    def test_income_status_ready_labels_and_cooldown(self):
        task = FakeEstate()
        frame = SimpleNamespace(shape=(1080, 1920, 3))
        ready = [Box(296, 99, 146, 28, 1.0, "已达上限")]
        self.assertEqual(task._read_estate_income_status(frame, ready), (True, None))
        ready2 = [Box(268, 99, 146, 28, 1.0, "当前可领取")]
        self.assertEqual(task._read_estate_income_status(frame, ready2), (True, None))
        cooldown = [Box(202, 101, 220, 26, 1.0, "04:59后可领取收益")]
        self.assertEqual(task._read_estate_income_status(frame, cooldown), (False, 299))
        conflict = [Box(296, 99, 146, 28, 1.0, "已达上限"),
                    Box(202, 101, 220, 26, 1.0, "04:59后可领取收益")]
        with mock.patch.object(task, "_estate_scan_region", return_value=[]):
            self.assertEqual(task._read_estate_income_status(frame, conflict), (None, None))

    def test_income_status_falls_back_to_zoomed_scan(self):
        task = FakeEstate()
        frame = SimpleNamespace(shape=(1080, 1920, 3))
        scanned = [Box(202, 101, 220, 26, 1.0, "04:04 后可领取收益")]
        with mock.patch.object(task, "_estate_scan_region", return_value=scanned) as scan:
            self.assertEqual(task._read_estate_income_status(frame, []), (False, 244))
        scan.assert_called_once()

    def test_amount_cells_use_full_ocr_then_zoomed_fallback(self):
        task = FakeEstate()
        frame = SimpleNamespace(shape=(1080, 1920, 3))
        left, right = ESTATE_AMOUNT_CELLS
        left_box = Box(left[0] + 30, left[1] + 10, 90, 39, 1.0, "19,437")
        right_box = Box(right[0] + 60, right[1] + 20, 14, 16, 1.0, "0")
        boxes = [left_box]
        # 每格调用灰度 3x 与彩色 2x 两次扫描：左格两路都读 19,437，右格两路都读 0
        scans = [
            [Box(left[0] + 30, left[1] + 10, 90, 39, 1.0, "19,437")],
            [Box(left[0] + 30, left[1] + 10, 90, 39, 1.0, "19,437")],
            [right_box],
            [right_box],
        ]
        with mock.patch.object(task, "_estate_scan_region", side_effect=scans):
            self.assertEqual(task._read_estate_amounts(frame, boxes), (19437, 0))

    def test_amount_votes_across_three_sources_for_ocr_conflict(self):
        task = FakeEstate()
        frame = SimpleNamespace(shape=(1080, 1920, 3))
        left, _ = ESTATE_AMOUNT_CELLS
        # 实机噪声复现：全屏 OCR 67、灰度 3x 误读 64、彩色 2x 67 → 多数票 67
        boxes = [Box(left[0] + 30, left[1] + 10, 40, 30, 1.0, "67")]
        scans = [
            [Box(left[0] + 30, left[1] + 10, 40, 30, 1.0, "64")],
            [Box(left[0] + 30, left[1] + 10, 40, 30, 1.0, "67")],
            [],
            [],
        ]
        with mock.patch.object(task, "_estate_scan_region", side_effect=scans):
            self.assertEqual(task._read_estate_amounts(frame, boxes), (67, None))

    def test_amount_single_nonzero_source_is_rejected_as_incomplete(self):
        task = FakeEstate()
        frame = SimpleNamespace(shape=(1080, 1920, 3))
        left, _ = ESTATE_AMOUNT_CELLS
        boxes = [Box(left[0] + 30, left[1] + 10, 40, 30, 1.0, "64")]
        scans = [[], [], [], []]
        with mock.patch.object(task, "_estate_scan_region", side_effect=scans):
            self.assertEqual(task._read_estate_amounts(frame, boxes), (None, None))

    def test_zero_like_token_used_when_ocr_reads_C(self):
        task = FakeEstate()
        frame = SimpleNamespace(shape=(1080, 1920, 3))
        right = ESTATE_AMOUNT_CELLS[1]
        boxes = [Box(right[0] + 80, right[1] + 25, 10, 12, 1.0, "C")]
        with mock.patch.object(task, "_estate_scan_region", return_value=[]):
            self.assertEqual(task._read_estate_amounts(frame, boxes), (None, 0))

    def test_single_zero_source_accepted(self):
        task = FakeEstate()
        frame = SimpleNamespace(shape=(1080, 1920, 3))
        left, right = ESTATE_AMOUNT_CELLS
        # 领取后左格只有灰度 3x 读出 0（全屏/彩色 2x 都漏检），右格三源都无数字、再走零形兜底
        scans = [
            [Box(left[0] + 30, left[1] + 10, 12, 18, 1.0, "0")],
            [],
            [],
            [Box(right[0] + 60, right[1] + 20, 10, 14, 1.0, "C")],
        ]
        with mock.patch.object(task, "_estate_scan_region", side_effect=scans):
            self.assertEqual(task._read_estate_amounts(frame, []), (0, 0))

    def test_balances_split_by_column_regions(self):
        task = FakeEstate()
        frame = SimpleNamespace(shape=(1080, 1920, 3))
        left, right = ESTATE_BALANCE_COLUMNS
        y1, _ = ESTATE_BALANCE_ROWS
        boxes = [
            Box(left[0] + 40, y1 + 15, 75, 22, 1.0, "14,500"),
            Box(right[0] + 20, y1 + 15, 84, 27, 1.0, "41,000"),
        ]
        with mock.patch.object(task, "_estate_scan_region", return_value=[]):
            self.assertEqual(task._read_estate_balances(frame, boxes), (14500, 41000))

    def test_entry_box_prefers_ocr_inside_menu_region_then_template(self):
        task = FakeEstate()
        frame = SimpleNamespace(shape=(1080, 1920, 3))
        inside = Box(1332, 584, 44, 29, 1.0, ESTATE_ENTRY_TEXT)
        outside = Box(300, 200, 44, 29, 1.0, ESTATE_ENTRY_TEXT)
        task.ocr = mock.Mock(return_value=[outside, inside])
        task.find_one = mock.Mock(return_value=None)
        self.assertIs(task._find_estate_entry_box(frame), inside)
        task.ocr = mock.Mock(return_value=[outside])
        template_box = Box(1315, 526, 66, 90, 1.0, "estate_menu_entry")
        task.find_one = mock.Mock(return_value=template_box)
        self.assertIs(task._find_estate_entry_box(frame), template_box)


class FlowDecisionTest(unittest.TestCase):
    def make_flow(self, view):
        task = FakeEstate({"Allow Single Column Extra": False})
        task._open_estate_page = mock.Mock()
        task._wait_estate_view = mock.Mock(return_value=view)
        task._leave_estate_to_main_world = mock.Mock()
        task._claim_estate_income = mock.Mock()
        task._find_estate_ready_box = mock.Mock(return_value=Box(296, 99, 146, 28, 1.0, "已达上限"))
        return task

    def test_ready_income_claims_and_returns_home(self):
        task = self.make_flow(estate_view())
        result = task._claim_city_estate()
        self.assertEqual(result, "普通收益已领取并核验")
        task._claim_estate_income.assert_called_once()
        task._leave_estate_to_main_world.assert_called_once()

    def test_cooldown_skips_without_input(self):
        task = self.make_flow(estate_view(available=False, cooldown=299, amount=(5, 0)))
        result = task._claim_city_estate()
        self.assertIn("冷却中", result)
        task._claim_estate_income.assert_not_called()
        task._leave_estate_to_main_world.assert_called_once()

    def test_milestone_ready_is_skipped_not_clicked(self):
        task = self.make_flow(estate_view(milestone_ready=True))
        result = task._claim_city_estate()
        self.assertIn("里程碑就绪", result)
        task._claim_estate_income.assert_not_called()
        task._leave_estate_to_main_world.assert_called_once()

    def test_incomplete_view_fails_with_evidence_without_input(self):
        task = self.make_flow(None)
        with self.assertRaises(TaskDisabledException) as ctx:
            task._claim_city_estate()
        self.assertIn("读数不完整", str(ctx.exception))
        task._claim_estate_income.assert_not_called()
        task._leave_estate_to_main_world.assert_not_called()
        self.assertTrue(any(call[0] == "fail" and call[2] == "estate_view_incomplete"
                            for call in task.calls))

    def test_ready_but_missing_label_box_fails_without_click(self):
        task = self.make_flow(estate_view())
        task._find_estate_ready_box = mock.Mock(return_value=None)
        with self.assertRaises(TaskDisabledException) as ctx:
            task._claim_city_estate()
        self.assertIn("找不到", str(ctx.exception))
        task._claim_estate_income.assert_not_called()


class ClaimReceiptTest(unittest.TestCase):
    def make_claim_task(self, after, *, click_error=None):
        task = FakeEstate()
        task.click = mock.Mock(side_effect=click_error) if click_error else mock.Mock()
        task._ensure_foreground = mock.Mock()
        task._assert_claim_journal_clear = mock.Mock()
        task._wait_estate_after_claim = mock.Mock(return_value=after)
        return task

    def test_verified_income_confirms_journal(self):
        before = estate_view(amount=(19440, 0))
        after = estate_view(balance=(33940, 41000), amount=(0, 0), available=False, cooldown=299)
        task = self.make_claim_task(after)
        task._claim_estate_income(before, Box(296, 99, 146, 28, 1.0, "已达上限"))
        task._ensure_foreground.assert_called_once()
        task.click.assert_called_once()
        names = [call[0] for call in task.calls]
        self.assertEqual(names, ["begin", "confirm"])
        self.assertIn("余额增量 (19440, 0)", task.calls[1][2])

    def test_mismatched_receipt_marks_uncertain_and_fails(self):
        before = estate_view()
        after = estate_view(balance=(33940, 41000), amount=(5, 0), available=False, cooldown=299)
        task = self.make_claim_task(after)
        with self.assertRaises(TaskDisabledException) as ctx:
            task._claim_estate_income(before, Box(296, 99, 146, 28, 1.0, "已达上限"))
        self.assertIn("回执与规则不符", str(ctx.exception))
        names = [call[0] for call in task.calls]
        self.assertEqual(names, ["begin", "uncertain", "fail"])
        self.assertEqual(task.calls[2][2], "estate_verify_failed")

    def test_missing_after_view_marks_uncertain(self):
        task = self.make_claim_task(None)
        with self.assertRaises(TaskDisabledException):
            task._claim_estate_income(estate_view(), Box(296, 99, 146, 28, 1.0, "已达上限"))
        names = [call[0] for call in task.calls]
        self.assertEqual(names, ["begin", "uncertain", "fail"])
        self.assertEqual(task.calls[2][2], "estate_claim_unverified")

    def test_click_exception_marks_uncertain_and_reraises(self):
        task = self.make_claim_task(estate_view(), click_error=RuntimeError("boom"))
        with self.assertRaises(RuntimeError):
            task._claim_estate_income(estate_view(), Box(296, 99, 146, 28, 1.0, "已达上限"))
        names = [call[0] for call in task.calls]
        self.assertEqual(names, ["begin", "uncertain"])

    def test_single_column_extra_flag_is_forwarded(self):
        before = estate_view(amount=(100, 50), rate=(9, 2), balance=(1000, 2000))
        after = estate_view(amount=(0, 0), rate=(9, 2), balance=(1101, 2050),
                            available=False, cooldown=299)
        task = self.make_claim_task(after)
        task.config["Allow Single Column Extra"] = True
        task._claim_estate_income(before, Box(296, 99, 146, 28, 1.0, "已达上限"))
        self.assertEqual([call[0] for call in task.calls], ["begin", "confirm"])

    def test_wait_after_claim_returns_verified_cooldown_view(self):
        task = FakeEstate({"Estate Claim Timeout": 8})
        task._frame = SimpleNamespace(shape=(1080, 1920, 3))
        task._foreground_frame = mock.Mock()
        before = estate_view(amount=(77, 0), balance=(14500, 41000))
        task._read_estate_view = mock.Mock(return_value=estate_view(
            balance=(14577, 41000), available=False, cooldown=299, amount=(0, 0)))
        task._safe_sleep = mock.Mock()
        result = task._wait_estate_after_claim(before)
        self.assertIsNotNone(result)
        self.assertEqual(result.cooldown, 299)
        task._safe_sleep.assert_not_called()

    def test_wait_after_claim_retries_past_transient_misread(self):
        task = FakeEstate({"Estate Claim Timeout": 8})
        task._frame = SimpleNamespace(shape=(1080, 1920, 3))
        task._foreground_frame = mock.Mock()
        before = estate_view(amount=(77, 0), balance=(14500, 41000))
        bad = estate_view(balance=(14577, 41000), available=False, cooldown=299, amount=(1, 0))
        good = estate_view(balance=(14577, 41000), available=False, cooldown=298, amount=(0, 0))
        task._read_estate_view = mock.Mock(side_effect=[bad, good])
        task._safe_sleep = mock.Mock()
        result = task._wait_estate_after_claim(before)
        self.assertIs(result, good)
        self.assertEqual(task._safe_sleep.call_count, 1)


class NavigationTest(unittest.TestCase):
    def test_is_estate_page_requires_all_three_anchors(self):
        task = FakeEstate()
        frame = SimpleNamespace(shape=(1080, 1920, 3))
        task.find_one = mock.Mock(
            side_effect=lambda name, **kw: None if name == "estate_plan" else Box(0, 0, 10, 10, 1.0, "x"))
        boxes = [Box(100, 40, 108, 47, 1.0, "城市地产"),
                 Box(72, 254, 70, 28, 1.0, "里程碑")]
        self.assertFalse(task._is_estate_page(frame, boxes))
        boxes.append(Box(920, 139, 76, 22, 1.0, "计划阶段"))
        self.assertTrue(task._is_estate_page(frame, boxes))

    def test_is_estate_page_ocr_fallback_without_templates(self):
        task = FakeEstate()
        frame = SimpleNamespace(shape=(1080, 1920, 3))
        task.find_one = mock.Mock(return_value=None)
        boxes = [Box(100, 40, 108, 47, 1.0, "城市地产"),
                 Box(72, 254, 70, 28, 1.0, "里程碑"),
                 Box(920, 139, 76, 22, 1.0, "计划阶段")]
        self.assertTrue(task._is_estate_page(frame, boxes))

    def test_leave_estate_presses_esc_until_main_world(self):
        task = FakeEstate()
        task._main_world_features = mock.Mock(return_value=["h"])
        task._wait_main_world = mock.Mock(side_effect=[False, False, True])
        task._ensure_foreground = mock.Mock()
        task.send_key = mock.Mock()
        task._ui_timeout = mock.Mock(return_value=15)
        task._leave_estate_to_main_world()
        self.assertEqual(task.send_key.call_count, 2)
        self.assertTrue(task.has_log("已确认回到主世界"))


if __name__ == "__main__":
    unittest.main()