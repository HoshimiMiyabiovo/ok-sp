"""侦探行令「本周经验上限」处理（offline/planned）的离线测试。

参考 ok-spa docs/daily 与 Els00Qan/ok-sp daily.py 的行为口径：纪事页出现「已达本周经验上限」
提示或「本周经验上限：N/M」满额（N==M>0）时关闭页面并跳过行录等级奖励，不重复领取。
本仓库尚未实机取证，全部用假 OCR/假帧/内存账本验证。
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tasks import pass_rules
from tasks.detective_pass import (
    PASS_CLAIM_TEXT, PASS_WEEKLY_CAP_PROGRESS_TEXT, PASS_WEEKLY_CAP_TOAST_TEXT,
    DetectivePassDailyTask, DetectivePassFlowMixin,
)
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


class FakePass(DetectivePassDailyTask):
    def __init__(self, config=None):
        self.config = dict(config or {})
        self._executor = FakeExecutor()
        self.logs = []
        self._claim_journal_override = FakeJournal()

    def log_info(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def has_log(self, fragment):
        return any(fragment in line for line in self.logs)


def make_box(name, x=0, y=0, width=100, height=30):
    return SimpleNamespace(name=name, x=x, y=y, width=width, height=height)


class WeeklyCapDetectTest(unittest.TestCase):
    def detect(self, toast_boxes=None, progress_boxes=None, config=None):
        task = FakePass(config)
        toast_text = str((config or {}).get("Pass Weekly Cap Toast Text") or PASS_WEEKLY_CAP_TOAST_TEXT)
        progress_text = str((config or {}).get("Pass Weekly Cap Progress Text")
                            or PASS_WEEKLY_CAP_PROGRESS_TEXT)
        toast_boxes = toast_boxes or []
        progress_boxes = progress_boxes or []

        def containing(text):
            if text == toast_text:
                return list(toast_boxes)
            if text == progress_text:
                return list(progress_boxes)
            return []

        with mock.patch.object(task, "_find_boxes_containing", side_effect=containing):
            return task._pass_weekly_cap_visible()

    def test_toast_text_tolerates_ocr_spaces(self):
        self.assertTrue(self.detect(toast_boxes=[make_box("已 达 本 周 经 验 上 限")]))
        self.assertTrue(self.detect(toast_boxes=[make_box("已达本周经验上限")]))

    def test_toast_requires_matching_box_name(self):
        # 旧单测桩把 _find_boxes_containing mock 成任意框：必须按文案过滤，不能见框就判上限
        self.assertFalse(self.detect(toast_boxes=[make_box("一键收取")]))
        self.assertFalse(self.detect())

    def test_progress_full_only_when_equal_nonzero(self):
        full = [make_box("本周经验上限：12000/12000")]
        self.assertTrue(self.detect(progress_boxes=full))
        self.assertTrue(self.detect(progress_boxes=[make_box("本周经验上限: 12000 / 12000")]))
        self.assertTrue(self.detect(progress_boxes=[make_box("本周经验上限：12000／12000")]))
        self.assertFalse(self.detect(progress_boxes=[make_box("本周经验上限：9800/12000")]))
        self.assertFalse(self.detect(progress_boxes=[make_box("本周经验上限：0/0")]))
        self.assertFalse(self.detect(progress_boxes=[make_box("本周经验上限")]))

    def test_guard_can_be_disabled_and_texts_configured(self):
        toast = [make_box("已达本周经验上限")]
        self.assertFalse(self.detect(toast_boxes=toast,
                                     config={"Pass Weekly Cap Guard": False}))
        self.assertTrue(self.detect(toast_boxes=[make_box("本周已封顶")], config={
            "Pass Weekly Cap Toast Text": "本周已封顶"}))

    def test_ocr_helper_failure_is_treated_as_not_detected(self):
        task = FakePass()
        with mock.patch.object(task, "_find_boxes_containing", side_effect=AttributeError("no frame")):
            self.assertFalse(task._pass_weekly_cap_visible())
        self.assertTrue(task.has_log("OCR 读取失败"))


class WeeklyCapFlowTest(unittest.TestCase):
    def setUp(self):
        self.button = make_box(PASS_CLAIM_TEXT, 1400, 990, 120, 40)

    def test_cap_before_click_skips_click_and_journal(self):
        task = FakePass()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_pass_page", return_value=True), \
                mock.patch.object(task, "_pass_weekly_cap_visible", return_value=True), \
                mock.patch.object(task, "_find_boxes", return_value=[self.button]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click:
            claimed = task._claim_pass_all(pass_rules.CHRON)
        self.assertFalse(claimed)
        click.assert_not_called()
        self.assertEqual(task._claim_journal_override.calls, [])
        self.assertTrue(getattr(task, "_pass_weekly_cap_hit", False))
        self.assertTrue(task.has_log("本周经验已达上限"))

    def test_cap_during_wait_returns_weekly_cap_and_confirms_once(self):
        task = FakePass({"Claim Wait Seconds": 0.01})
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_pass_weekly_cap_visible", return_value=True):
            result = task._wait_pass_claim_result()
        self.assertEqual(result, "weekly_cap")
        self.assertTrue(getattr(task, "_pass_weekly_cap_hit", False))

    def test_click_then_cap_confirms_journal_without_second_click(self):
        task = FakePass()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_pass_page", return_value=True), \
                mock.patch.object(task, "_pass_weekly_cap_visible", return_value=False), \
                mock.patch.object(task, "_find_boxes", return_value=[self.button]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "_wait_pass_claim_result", return_value="weekly_cap"):
            claimed = task._claim_pass_all(pass_rules.CHRON)
        self.assertTrue(claimed)
        click.assert_called_once()
        calls = task._claim_journal_override.calls
        self.assertEqual(calls[0], ("begin", "detective_pass", "claim_all_chron"))
        self.assertEqual(calls[1][0], "confirm")
        self.assertIsNone(task._claim_journal_override.pending)
        self.assertTrue(task.has_log("封顶"))

    def test_repeated_cap_never_clicks_again(self):
        task = FakePass()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_is_pass_page", return_value=True), \
                mock.patch.object(task, "_pass_weekly_cap_visible", return_value=True), \
                mock.patch.object(task, "_find_boxes", return_value=[self.button]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click:
            self.assertFalse(task._claim_pass_all(pass_rules.CHRON))
            self.assertFalse(task._claim_pass_all(pass_rules.CHRON))
        click.assert_not_called()
        self.assertEqual(task._claim_journal_override.calls, [])

    def test_detective_pass_skips_track_and_closes_page_on_cap(self):
        task = FakePass()
        order = []

        def claim_page(tab):
            order.append(tab)
            if tab == pass_rules.CHRON:
                task._mark_pass_weekly_cap()
                return False
            return True

        with mock.patch.object(task, "_open_pass_page", side_effect=lambda: order.append("open")), \
                mock.patch.object(task, "_claim_pass_page", side_effect=claim_page), \
                mock.patch.object(task, "_leave_pass_page_to_main_world",
                                  side_effect=lambda: order.append("leave")):
            chron, track = task._claim_detective_pass()
        self.assertEqual(order, ["open", pass_rules.CHRON, "leave"])
        self.assertFalse(chron)
        self.assertFalse(track)
        self.assertTrue(task.has_log("跳过「行录」等级奖励"))

    def test_detective_pass_cap_after_track_never_claimed(self):
        task = FakePass()
        order = []

        def claim_page(tab):
            order.append(tab)
            if tab == pass_rules.CHRON:
                task._mark_pass_weekly_cap()
                return True
            return True

        with mock.patch.object(task, "_open_pass_page", side_effect=lambda: order.append("open")), \
                mock.patch.object(task, "_claim_pass_page", side_effect=claim_page), \
                mock.patch.object(task, "_leave_pass_page_to_main_world",
                                  side_effect=lambda: order.append("leave")):
            chron, track = task._claim_detective_pass()
        self.assertEqual(order, ["open", pass_rules.CHRON, "leave"])
        self.assertTrue(chron)
        self.assertFalse(track)

    def test_detective_pass_normal_order_unchanged(self):
        task = FakePass()
        order = []
        with mock.patch.object(task, "_open_pass_page", side_effect=lambda: order.append("open")), \
                mock.patch.object(task, "_claim_pass_page",
                                  side_effect=lambda tab: order.append(tab) or True), \
                mock.patch.object(task, "_leave_pass_page_to_main_world",
                                  side_effect=lambda: order.append("leave")):
            chron, track = task._claim_detective_pass()
        self.assertEqual(order, ["open", pass_rules.CHRON, pass_rules.TRACK, "leave"])
        self.assertEqual((chron, track), (True, True))
        self.assertFalse(getattr(task, "_pass_weekly_cap_hit", False))

    def test_run_logs_skipped_track_when_capped(self):
        task = FakePass()
        order = []

        def claim_page(tab):
            order.append(tab)
            if tab == pass_rules.CHRON:
                task._mark_pass_weekly_cap()
                return False
            return True

        with mock.patch("tasks.detective_pass.is_admin", return_value=True), \
                mock.patch.object(task, "_assert_claim_journal_clear"), \
                mock.patch.object(task, "_attach_game"), \
                mock.patch.object(task, "_ensure_main_world"), \
                mock.patch.object(task, "_open_pass_page"), \
                mock.patch.object(task, "_claim_pass_page", side_effect=claim_page), \
                mock.patch.object(task, "_leave_pass_page_to_main_world"):
            task.run()
        self.assertEqual(order, [pass_rules.CHRON])
        self.assertTrue(task.has_log("行录 无可收取项"))

    def test_default_config_enables_guard_with_text_configurable(self):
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
            task = DetectivePassDailyTask()
        self.assertTrue(task.default_config["Pass Weekly Cap Guard"])
        self.assertEqual(task.default_config["Pass Weekly Cap Toast Text"],
                         PASS_WEEKLY_CAP_TOAST_TEXT)
        self.assertEqual(task.default_config["Pass Weekly Cap Progress Text"],
                         PASS_WEEKLY_CAP_PROGRESS_TEXT)
        for key in ("Pass Weekly Cap Guard", "Pass Weekly Cap Toast Text",
                    "Pass Weekly Cap Progress Text"):
            self.assertIn(key, task.config_description, key)

    def test_cap_guard_is_offline_planned_documented(self):
        doc = DetectivePassFlowMixin.__doc__ or ""
        module_doc = sys.modules[DetectivePassFlowMixin.__module__].__doc__ or ""
        self.assertIn("侦探行令", doc)
        self.assertIn("本周经验上限", module_doc)
        self.assertIn("未实机取证", module_doc)


if __name__ == "__main__":
    unittest.main(verbosity=2)
