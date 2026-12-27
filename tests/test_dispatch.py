"""一键派遣（dispatch_rules / dispatch）的离线测试（offline/planned）。

不连真实窗口/不发输入：规则用假 OCR 条目（SimpleNamespace 坐标/文案），流程 mock 取帧/
OCR/点击/账本。所有页面与文案为参考默认值且未实机取证；测试锁定默认关闭、召回跳过、
风险文案不点、ActionJournal、12 小时/两人确认、协助中回执与失败取证。
"""

import os
import re
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import TaskDisabledException
from tasks import dispatch_rules
from tasks.dispatch import (
    DISPATCH_ASSIST_ENTRY_PATTERN, DISPATCH_CONFIG_DESCRIPTION, DISPATCH_DEFAULT_CONFIG,
    DISPATCH_GATE_KEY, DispatchDailyTask, DispatchFlowMixin,
)
from tasks.dispatch_rules import DispatchLabels, RosterPlan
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


class FakeDispatch(DispatchDailyTask):
    def __init__(self, config=None):
        self.config = dict(config or {})
        self._executor = FakeExecutor()
        self.logs = []
        self._frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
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


def labels():
    return DispatchLabels()


def roster_items(after_select=False):
    items = [
        box("协助总览", 100, 60),
        box("0/1", 900, 100),
        box("12小时", 900, 160),
    ]
    if not after_select:
        items.extend([
            box("空闲", 420, 300),
            box("空闲", 180, 302),
            box("空闲", 420, 360),
            box("已协助", 180, 420),
        ])
    items.append(box("开始协助", 1000, 900))
    return items


class DispatchRulesTest(unittest.TestCase):
    def test_classify_pages(self):
        cfg = labels()
        self.assertEqual(dispatch_rules.classify_page(
            [box("已获得"), box("点击空白区域关闭")], cfg), "reward")
        self.assertEqual(dispatch_rules.classify_page(
            [box("协助报告"), box("一键协助")], cfg), "assist_report")
        self.assertEqual(dispatch_rules.classify_page(
            [box("协助编队")], cfg), "assist_team")
        self.assertEqual(dispatch_rules.classify_page(
            [box("协助总览")], cfg), "assist_list")
        self.assertEqual(dispatch_rules.classify_page([box("0/1")], cfg), "assist_list")
        self.assertEqual(dispatch_rules.classify_page(
            [box("城市地产"), box("协助")], cfg), "estate_city")
        self.assertEqual(dispatch_rules.classify_page([box("其他界面")], cfg), "unknown")
        self.assertEqual(dispatch_rules.classify_page([], cfg), "unknown")

    def test_items_in_region_filters_by_center(self):
        items = [box("A", 0, 0, 100, 36), box("B", 1000, 600, 100, 36)]
        filtered = dispatch_rules.items_in_region(items, (0.0, 0.0, 0.5, 0.5), 1920, 1080)
        self.assertEqual([item.name for item in filtered], ["A"])
        self.assertEqual(dispatch_rules.items_in_region(items, (0, 0, 0, 0), 0, 0), [])
        self.assertEqual(dispatch_rules.items_in_region([SimpleNamespace(name="x")],
                                                       (0, 0, 1, 1), 100, 100), [])

    def test_find_matching_box_and_button(self):
        items = [box("当前可领取", 200, 90), box("当前可领取", 200, 300),
                 box("一键协助", 900, 800), box("一键协助", 900, 100)]
        first = dispatch_rules.find_matching_box(items, ("当前可领取",), contains=False)
        self.assertIs(first, items[0])
        partial = dispatch_rules.find_matching_box(
            [box("当前可领取收益")], ("当前可领取",), contains=True)
        self.assertEqual(partial.name, "当前可领取收益")
        self.assertIsNone(dispatch_rules.find_matching_box([], ("x",)))
        button = dispatch_rules.find_button(items, ("一键协助",))
        self.assertIs(button, items[2])
        self.assertIsNone(dispatch_rules.find_button(items, ("不存在",)))

    def test_assisting_and_risk_detection(self):
        cfg = labels()
        recall_items = [box("协助总览"), box("召回")]
        self.assertTrue(dispatch_rules.has_recall(recall_items, cfg))
        self.assertTrue(dispatch_rules.is_assisting(recall_items, cfg))
        self.assertFalse(dispatch_rules.has_risk_cost(recall_items, cfg))
        self.assertTrue(dispatch_rules.has_risk_cost([box("消耗 50")], cfg))
        self.assertTrue(dispatch_rules.has_risk_cost([box("加速")], cfg))
        busy = [box("协助中")]
        self.assertTrue(dispatch_rules.is_assisting(busy, cfg))
        self.assertFalse(dispatch_rules.is_assisting([box("协助总览")], cfg))

    def test_verified_assisting_requires_busy_and_no_actions(self):
        cfg = labels()
        self.assertTrue(dispatch_rules.verified_assisting(
            [box("协助总览"), box("召回")], cfg))
        self.assertTrue(dispatch_rules.verified_assisting([box("协助中")], cfg))
        self.assertFalse(dispatch_rules.verified_assisting([box("协助总览")], cfg))
        self.assertFalse(dispatch_rules.verified_assisting(
            [box("协助总览"), box("召回"), box("一键协助")], cfg))
        self.assertFalse(dispatch_rules.verified_assisting(
            [box("协助中"), box("开始协助")], cfg))

    def test_idle_count_pattern(self):
        for text, expected in (("0/1", True), ("0/2", True), ("协助0/1", True),
                               ("1/1", False), ("10/12", False), ("0/10", True),
                               ("0:1", False)):
            self.assertEqual(dispatch_rules.has_idle_count([box(text)]), expected, text)

    def test_assist_counter_entry_and_empty_overview(self):
        cfg = labels()
        items = [box("城市地产", 40, 40, 200, 40), box("0/0", 1820, 195, 38, 23),
                 box("+9/分钟", 100, 150)]
        self.assertEqual(dispatch_rules.classify_page(items, cfg), "estate_city")
        entry = dispatch_rules.find_box_by_pattern(
            items, re.compile(DISPATCH_ASSIST_ENTRY_PATTERN))
        self.assertEqual((entry.name, entry.x, entry.y), ("0/0", 1820, 195))
        self.assertIsNone(dispatch_rules.find_box_by_pattern(
            items, re.compile(r"^协助报告$")))
        overview = [box("城市地产", 40, 40), box("协助总览", 60, 90),
                    box("暂无地标建筑", 900, 630)]
        self.assertEqual(dispatch_rules.classify_page(overview, cfg), "assist_list")
        self.assertTrue(dispatch_rules.has_empty_state(overview, cfg))
        self.assertFalse(dispatch_rules.has_empty_state(items, cfg))

    def test_confirm_begin_box_guards(self):
        cfg = labels()
        ok_items = [box("12小时"), box("开始协助", 1000, 900)]
        begin, reason = dispatch_rules.confirm_begin_box(ok_items, cfg)
        self.assertTrue(begin is ok_items[1])
        self.assertEqual(reason, "")
        begin, reason = dispatch_rules.confirm_begin_box(
            ok_items + [box("消耗", 900, 300)], cfg)
        self.assertIsNone(begin)
        self.assertIn("风险", reason)
        begin, reason = dispatch_rules.confirm_begin_box([box("开始协助")], cfg)
        self.assertIsNone(begin)
        self.assertIn("12小时", reason)
        begin, reason = dispatch_rules.confirm_begin_box([box("12小时")], cfg)
        self.assertIsNone(begin)
        self.assertIn("按钮", reason)

    def test_plan_roster_selects_first_two_top_down_left_right(self):
        items = roster_items()
        plan = dispatch_rules.plan_roster(items, labels())
        self.assertTrue(plan.ok)
        self.assertEqual([pick.x for pick in plan.picks], [180.0, 420.0])
        self.assertEqual([pick.y for pick in plan.picks], [302.0, 300.0])
        self.assertTrue(plan.begin.name == "开始协助")
        self.assertIsInstance(plan, RosterPlan)

    def test_plan_roster_fails_when_insufficient_or_risky(self):
        cfg = labels()
        one = [box("12小时"), box("空闲", 100, 300), box("开始协助")]
        plan = dispatch_rules.plan_roster(one, cfg)
        self.assertFalse(plan.ok)
        self.assertIn("不足 2", plan.reason)
        risky = roster_items() + [box("付费")]
        self.assertFalse(dispatch_rules.plan_roster(risky, cfg).ok)
        # 自定义空闲文案与所需人数
        custom = DispatchLabels(available_texts=("可派遣",))
        items = [box("12小时"), box("可派遣", 200, 300), box("可派遣", 100, 300),
                 box("开始协助")]
        self.assertEqual(len(dispatch_rules.plan_roster(items, custom).picks), 2)


class DispatchFlowTest(unittest.TestCase):
    def _city_items(self):
        return [box("城市地产", 40, 40, 200, 40),
                box("当前可领取", 200, 90, 150, 36),
                box("协助", 1400, 150, 80, 36)]

    def test_gate_closed_skips_without_input(self):
        task = FakeDispatch()
        with mock.patch.object(task, "_open_estate_page") as open_page, \
                mock.patch.object(task, "click") as click:
            self.assertEqual(task._claim_estate_dispatch(), "未启用")
        open_page.assert_not_called()
        click.assert_not_called()
        self.assertTrue(task.has_log("跳过一键派遣"))

    def test_orchestration_order_with_gate_on(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        order = []
        with mock.patch.object(task, "_open_estate_page",
                               side_effect=lambda: order.append("open")), \
                mock.patch.object(task, "_dispatch_claim_estate_income",
                                  side_effect=lambda: order.append("income") or True), \
                mock.patch.object(task, "_dispatch_click_assist_entry",
                                  side_effect=lambda: order.append("assist")), \
                mock.patch.object(task, "_dispatch_handle_assist_pages",
                                  side_effect=lambda: order.append("handle") or "快捷协助已确认"), \
                mock.patch.object(task, "_leave_estate_to_main_world",
                                  side_effect=lambda: order.append("leave")):
            result = task._claim_estate_dispatch()
        self.assertEqual(order, ["open", "income", "assist", "handle", "leave"])
        self.assertEqual(result, "快捷协助已确认")

    def test_income_claim_reward_overlay_journal_and_close(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        reward_items = [box("已获得"), box("点击空白区域关闭")]
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_dispatch_snapshot",
                                  return_value=(task.frame, self._city_items())), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_wait_dispatch_income_receipt", return_value="reward"), \
                mock.patch.object(task, "_close_dispatch_reward_overlay") as close, \
                mock.patch.object(task, "click") as click:
            self.assertTrue(task._dispatch_claim_estate_income())
        click.assert_called_once()
        self.assertEqual(click.call_args[0][0].name, "当前可领取")
        close.assert_called_once()
        calls = task._claim_journal_override.calls
        self.assertEqual(calls[0], ("begin", "dispatch", "claim_estate_income"))
        self.assertEqual(calls[1][0], "confirm")
        self.assertIsNone(task._claim_journal_override.pending)
        # 如果没有浮层，第二帧 reward_items 仅用于确认 close mock 没被用到
        self.assertIsNotNone(reward_items)

    def test_income_label_gone_two_frames_confirms_without_overlay(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True, "Dispatch Receipt Timeout": 5.0})
        no_income = [box("城市地产", 40, 40, 200, 40), box("协助", 1400, 150, 80, 36)]
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_safe_sleep"), \
                mock.patch.object(task, "_dispatch_snapshot",
                                  side_effect=[(task.frame, self._city_items()),
                                                (task.frame, no_income),
                                                (task.frame, no_income)]), \
                mock.patch.object(task, "_close_dispatch_reward_overlay") as close, \
                mock.patch.object(task, "click") as click:
            self.assertTrue(task._dispatch_claim_estate_income())
        click.assert_called_once()
        close.assert_not_called()
        self.assertTrue(task.has_log("连续两帧消失"))

    def test_income_unverified_marks_uncertain_and_fails(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True, "Dispatch Receipt Timeout": 0.0})
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_safe_sleep"), \
                mock.patch.object(task, "_dispatch_snapshot",
                                  return_value=(task.frame, self._city_items())), \
                mock.patch.object(task, "click"), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task._dispatch_claim_estate_income()
        shot.assert_called_once_with("dispatch_income_unverified")
        self.assertEqual(task._claim_journal_override.calls[0][0], "begin")
        self.assertEqual(task._claim_journal_override.calls[1][0], "uncertain")
        self.assertIsNotNone(task._claim_journal_override.pending)

    def test_income_skips_when_no_label_present(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        items = [box("城市地产", 40, 40, 200, 40), box("协助", 1400, 150, 80, 36)]
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_dispatch_snapshot", return_value=(task.frame, items)), \
                mock.patch.object(task, "click") as click:
            self.assertFalse(task._dispatch_claim_estate_income())
        click.assert_not_called()
        self.assertTrue(task.has_log("没有可领取地产收益"))

    def test_income_wrong_page_fails_before_click(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_dispatch_snapshot",
                                  return_value=(task.frame, [box("主世界")])), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task._dispatch_claim_estate_income()
        click.assert_not_called()
        shot.assert_called_once_with("dispatch_city_page_unconfirmed")

    def test_assist_entry_clicked_from_right_region_and_missing_fails(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_dispatch_snapshot",
                                  return_value=(task.frame, self._city_items())), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click:
            task._dispatch_click_assist_entry()
        click.assert_called_once()
        self.assertEqual(click.call_args[0][0].name, "协助")
        task2 = FakeDispatch({DISPATCH_GATE_KEY: True})
        with mock.patch.object(task2, "_foreground_frame"), \
                mock.patch.object(task2, "_dispatch_snapshot",
                                  return_value=(task2.frame, [box("城市地产")])), \
                mock.patch.object(task2, "click") as click2, \
                mock.patch.object(task2, "screenshot") as shot2, \
                mock.patch.object(task2, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task2._dispatch_click_assist_entry()
        click2.assert_not_called()
        shot2.assert_called_once_with("dispatch_assist_entry_missing")

    def test_assist_entry_falls_back_to_top_right_counter(self):
        # 2026-12-27 实机：城市地产页右上角只有圆形图标+计数「0/0」（无「协助」文字），点计数进入协助总览
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        items = [box("城市地产", 40, 40, 200, 40), box("0/0", 1820, 195, 38, 23),
                 box("当前可领取", 200, 90, 150, 36)]
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_dispatch_snapshot", return_value=(task.frame, items)), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click:
            task._dispatch_click_assist_entry()
        click.assert_called_once()
        clicked = click.call_args[0][0]
        self.assertEqual((clicked.name, clicked.x, clicked.y), ("0/0", 1820, 195))
        # 计数不在入口区域 → 不误点页内其它分数，按入口缺失失败取证
        task2 = FakeDispatch({DISPATCH_GATE_KEY: True})
        items2 = [box("城市地产", 40, 40, 200, 40), box("0/0", 100, 800, 38, 23)]
        with mock.patch.object(task2, "_foreground_frame"), \
                mock.patch.object(task2, "_dispatch_snapshot", return_value=(task2.frame, items2)), \
                mock.patch.object(task2, "click") as click2, \
                mock.patch.object(task2, "screenshot") as shot2, \
                mock.patch.object(task2, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task2._dispatch_click_assist_entry()
        click2.assert_not_called()
        shot2.assert_called_once_with("dispatch_assist_entry_missing")

    def test_handle_empty_overview_skips_without_click(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        items = [box("城市地产", 40, 40), box("协助总览", 60, 90), box("协助", 80, 140),
                 box("流动沙龙", 350, 140), box("暂无地标建筑", 900, 630)]
        with mock.patch.object(task, "_dispatch_wait_assist_view",
                               return_value=("assist_list", task.frame, items)), \
                mock.patch.object(task, "click") as click:
            result = task._dispatch_handle_assist_pages()
        self.assertEqual(result, "暂无地标建筑，跳过")
        click.assert_not_called()
        self.assertTrue(task.has_log("暂无地标建筑"))

    def test_handle_report_click_quick_verifies_assisting(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        report_items = [box("协助报告"), box("一键协助", 900, 800)]
        frame = task.frame
        with mock.patch.object(task, "_dispatch_wait_assist_view",
                               return_value=("assist_report", frame, report_items)), \
                mock.patch.object(task, "_dispatch_click_quick",
                                  return_value="快捷协助已确认") as click_quick:
            result = task._dispatch_handle_assist_pages()
        self.assertEqual(result, "快捷协助已确认")
        click_quick.assert_called_once()
        self.assertEqual(click_quick.call_args[0][1].name, "一键协助")

    def test_handle_busy_skip_recall_never_clicked(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        items = [box("协助报告"), box("召回", 1000, 500)]
        with mock.patch.object(task, "_dispatch_wait_assist_view",
                               return_value=("assist_report", task.frame, items)), \
                mock.patch.object(task, "click") as click:
            result = task._dispatch_handle_assist_pages()
        self.assertEqual(result, "协助中，跳过")
        click.assert_not_called()
        self.assertEqual(task._claim_journal_override.calls, [])
        self.assertTrue(task.has_log("不点召回"))

    def test_handle_risk_text_fails_without_click(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        items = [box("协助报告"), box("一键协助", 900, 800), box("消耗", 400, 300)]
        with mock.patch.object(task, "_dispatch_wait_assist_view",
                               return_value=("assist_report", task.frame, items)), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task._dispatch_handle_assist_pages()
        click.assert_not_called()
        shot.assert_called_once_with("dispatch_risk_text")

    def test_handle_unknown_timeout_fails_with_evidence(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        with mock.patch.object(task, "_dispatch_wait_assist_view",
                               return_value=(None, None, [])), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task._dispatch_handle_assist_pages()
        shot.assert_called_once_with("dispatch_assist_page_unknown")

    def test_handle_reward_overlay_closed_before_skip(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        reward_items = [box("已获得"), box("点击空白区域关闭")]
        busy_items = [box("协助总览"), box("召回")]
        with mock.patch.object(task, "_dispatch_wait_assist_view",
                               side_effect=[("reward", task.frame, reward_items),
                                            ("assist_list", task.frame, busy_items)]), \
                mock.patch.object(task, "_close_dispatch_reward_overlay") as close:
            result = task._dispatch_handle_assist_pages()
        close.assert_called_once()
        self.assertEqual(result, "协助中，跳过")

    def test_handle_idle_count_selects_two_and_confirms_begin(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        items = roster_items()
        refreshed = roster_items(after_select=True)
        with mock.patch.object(task, "_dispatch_wait_assist_view",
                               return_value=("assist_list", task.frame, items)), \
                mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_dispatch_snapshot",
                                  return_value=(task.frame, refreshed)), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_dispatch_wait_assisting",
                                  return_value="识别到协助中状态（召回）"), \
                mock.patch.object(task, "click") as click:
            result = task._dispatch_handle_assist_pages()
        self.assertEqual(result, "已开始 12 小时协助")
        self.assertEqual(click.call_count, 3)  # 两名角色 + 开始协助
        names = [call.args[0].name for call in click.call_args_list]
        self.assertEqual(names, ["空闲", "空闲", "开始协助"])
        picks = [call.args[0] for call in click.call_args_list[:2]]
        self.assertEqual([pick.x for pick in picks], [180.0, 420.0])
        calls = task._claim_journal_override.calls
        self.assertEqual(calls[0], ("begin", "dispatch", "assist_begin"))
        self.assertEqual(calls[1][0], "confirm")
        self.assertIsNone(task._claim_journal_override.pending)
        self.assertTrue(task.has_log("已确认 12 小时协助"))

    def test_roster_insufficient_idle_fails_without_click(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        items = [box("协助总览"), box("0/1"), box("12小时"), box("空闲", 200, 300),
                 box("开始协助", 900, 800)]
        with mock.patch.object(task, "_dispatch_wait_assist_view",
                               return_value=("assist_list", task.frame, items)), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task._dispatch_handle_assist_pages()
        click.assert_not_called()
        shot.assert_called_once_with("dispatch_roster_unconfirmed")

    def test_quick_click_confirm_and_unverified(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        quick = box("一键协助", 900, 800)
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_dispatch_wait_assisting",
                                  return_value="识别到协助中状态（召回）"), \
                mock.patch.object(task, "click") as click:
            result = task._dispatch_click_quick(labels(), quick)
        self.assertEqual(result, "快捷协助已确认")
        click.assert_called_once()
        self.assertEqual(task._claim_journal_override.calls[0],
                         ("begin", "dispatch", "assist_quick"))
        self.assertIsNone(task._claim_journal_override.pending)
        task2 = FakeDispatch({DISPATCH_GATE_KEY: True})
        with mock.patch.object(task2, "_ensure_foreground"), \
                mock.patch.object(task2, "_dispatch_wait_assisting", return_value=""), \
                mock.patch.object(task2, "click") as click2, \
                mock.patch.object(task2, "screenshot") as shot2, \
                mock.patch.object(task2, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task2._dispatch_click_quick(labels(), quick)
        click2.assert_called_once()
        shot2.assert_called_once_with("dispatch_quick_unverified")
        self.assertIsNotNone(task2._claim_journal_override.pending)

    def test_begin_unverified_marks_uncertain(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        items = roster_items()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_dispatch_snapshot",
                                  return_value=(task.frame, roster_items(after_select=True))), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_dispatch_wait_assisting", return_value=""), \
                mock.patch.object(task, "click"), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task._dispatch_begin_roster(labels(), items)
        shot.assert_called_once_with("dispatch_begin_unverified")
        self.assertEqual(task._claim_journal_override.calls[0][0], "begin")
        self.assertEqual(task._claim_journal_override.calls[1][0], "uncertain")

    def test_wait_assisting_skips_reward_overlay_and_confirms_busy(self):
        task = FakeDispatch({"Dispatch Receipt Timeout": 5.0})
        reward_items = [box("已获得"), box("点击空白区域关闭")]
        busy_items = [box("协助总览"), box("召回")]
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_safe_sleep"), \
                mock.patch.object(task, "_dispatch_snapshot",
                                  side_effect=[(task.frame, reward_items),
                                                (task.frame, busy_items)]), \
                mock.patch.object(task, "_close_dispatch_reward_overlay") as close:
            detail = task._dispatch_wait_assisting(labels())
        self.assertIn("协助中", detail)
        close.assert_called_once()

    def test_close_reward_overlay_hint_and_blank_and_stuck(self):
        task = FakeDispatch()
        hint = box("点击空白区域关闭", 800, 980, 200, 30)
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_find_boxes_containing", return_value=[hint]), \
                mock.patch.object(task, "_wait_dispatch_overlay_closed", return_value=True), \
                mock.patch.object(task, "click") as click:
            task._close_dispatch_reward_overlay(labels())
        click.assert_called_once()
        self.assertIs(click.call_args[0][0], hint)
        blank = box("dispatch_reward_blank")
        with mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_find_boxes_containing", return_value=[]), \
                mock.patch.object(task, "box_of_screen", return_value=blank) as box_of_screen, \
                mock.patch.object(task, "_wait_dispatch_overlay_closed", return_value=True), \
                mock.patch.object(task, "click") as click:
            task._close_dispatch_reward_overlay(labels())
        click.assert_called_once()
        args, kwargs = box_of_screen.call_args
        self.assertAlmostEqual(args[0] + kwargs["width"] / 2, 0.50, places=4)
        self.assertAlmostEqual(args[1] + kwargs["height"] / 2, 0.78, places=4)
        task2 = FakeDispatch()
        with mock.patch.object(task2, "_ensure_foreground"), \
                mock.patch.object(task2, "_find_boxes_containing", return_value=[]), \
                mock.patch.object(task2, "box_of_screen", return_value=blank), \
                mock.patch.object(task2, "_wait_dispatch_overlay_closed", return_value=False), \
                mock.patch.object(task2, "click"), \
                mock.patch.object(task2, "screenshot") as shot2, \
                mock.patch.object(task2, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task2._close_dispatch_reward_overlay(labels())
        shot2.assert_called_once_with("dispatch_reward_overlay_stuck")

    def test_labels_parse_config_overrides(self):
        task = FakeDispatch({
            "Dispatch Quick Texts": "立即协助,再次协助",
            "Dispatch Available Texts": "可派遣",
            "Dispatch Recall Text": "撤回",
            "Dispatch Income Texts": "可领",
            "Dispatch Assist Entry Region": "0.1,0.2,0.3,0.4",
        })
        cfg = task._dispatch_labels()
        self.assertEqual(cfg.quick_texts, ("立即协助", "再次协助"))
        self.assertEqual(cfg.available_texts, ("可派遣",))
        self.assertEqual(cfg.recall_text, "撤回")
        self.assertEqual(cfg.income_texts, ("可领",))
        self.assertEqual(task._dispatch_region("Dispatch Assist Entry Region",
                                               "0.5,0.0,1.0,0.5"),
                         (0.1, 0.2, 0.3, 0.4))
        self.assertEqual(task._dispatch_region("Dispatch Income Region",
                                               "0.05,0.03,0.5,0.25"),
                         (0.05, 0.03, 0.5, 0.25))

    def test_run_requires_admin_and_gate(self):
        task = FakeDispatch()
        with mock.patch("tasks.dispatch.is_admin", return_value=False):
            with self.assertRaises(TaskDisabledException):
                task.run()
        with mock.patch("tasks.dispatch.is_admin", return_value=True), \
                mock.patch.object(task, "_attach_game") as attach:
            task.run()
        attach.assert_not_called()
        self.assertTrue(task.has_log("跳过一键派遣"))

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
            task = DispatchDailyTask()
        self.assertFalse(task.visible)
        self.assertEqual(task.evidence, EvidenceLevel.PLANNED)
        self.assertFalse(task.default_config[DISPATCH_GATE_KEY])
        for key in DISPATCH_CONFIG_DESCRIPTION:
            self.assertIn(key, task.config_description, key)
        for key in DISPATCH_DEFAULT_CONFIG:
            self.assertIn(key, task.default_config, key)
        doc = sys.modules[DispatchFlowMixin.__module__].__doc__ or ""
        self.assertIn("offline/planned", doc)
        self.assertIn("未实机验证", doc)


if __name__ == "__main__":
    unittest.main(verbosity=2)
