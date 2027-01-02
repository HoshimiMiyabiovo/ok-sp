"""城市地产派遣（dispatch_rules / dispatch）离线测试。

不连真实窗口/不发输入：规则用假 OCR 条目与合成图像（模拟按钮亮金/灰置、协助小队圆槽、
卡片高亮框），流程 mock 取帧/OCR/点击/账本。真实 1080p 夹具识别回归在
`tests/test_launcher_page.py`（`ok_templates/estate_assist_*.png`）。
"""

import os
import re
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
from tasks import dispatch_rules
from tasks.dispatch import (
    DISPATCH_ASSIST_ENTRY_PATTERN,
    DISPATCH_CONFIG_DESCRIPTION,
    DISPATCH_DEFAULT_CONFIG,
    DISPATCH_GATE_KEY,
    DispatchDailyTask,
    DispatchFlowMixin,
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


def make_roster_frame(*, selected_slots=0, button_lit=False, selected_cards=()):
    """构造非全零测试帧，用于校验「协助小队」圆槽、卡片高亮和「开始协助」亮金/灰置状态。"""
    frame = np.full((1080, 1920, 3), 24, dtype=np.uint8)
    # 两个圆槽 (1570, 322), (1684, 322)
    for idx in range(2):
        cx = int(round(dispatch_rules.ROSTER_TEAM_SLOTS[idx][0] * 1920))
        cy = int(round(dispatch_rules.ROSTER_TEAM_SLOTS[idx][1] * 1080))
        color = (180, 200, 220) if idx < selected_slots else (45, 45, 45)
        cv2.circle(frame, (cx, cy), 38, color, -1)
    # 已选中卡片亮边框与右上角标
    for row, col in selected_cards:
        x1 = int(round(dispatch_rules.ROSTER_COL_RANGES[col][0] * 1920))
        x2 = int(round(dispatch_rules.ROSTER_COL_RANGES[col][1] * 1920))
        y1 = int(round(dispatch_rules.ROSTER_ROW_RANGES[row][0] * 1080))
        frame[y1:y1 + 6, x1 + 20:x2 - 40] = (200, 210, 220)
        frame[y1:y1 + 36, x2 - 40:x2] = (230, 235, 240)
    # 右下「开始协助」按钮区域 (0.734, 0.888, 0.958, 0.942)
    bx1, by1, bx2, by2 = (int(round(0.734 * 1920)), int(round(0.888 * 1080)),
                          int(round(0.958 * 1920)), int(round(0.942 * 1080)))
    frame[by1:by2, bx1:bx2] = (170, 205, 220) if button_lit else (36, 36, 38)
    return frame


def overview_idle_items():
    return [
        box("城市地产", 104, 34, 82, 27),
        box("协助总览", 106, 60, 104, 33),
        box("协助", 138, 135, 52, 30),         # 左上角「协助」页签，不能点它
        box("流动沙龙", 356, 133, 96, 34),
        box("协助上限: 0/1", 1697, 133, 146, 34),
        box("滨河公园", 298, 210, 146, 42),
        box("协助", 1669, 300, 58, 37),        # 右侧行操作按钮
    ]


def overview_running_items():
    return [
        box("城市地产", 104, 34, 82, 27),
        box("协助总览", 106, 60, 104, 33),
        box("协助", 138, 135, 52, 30),
        box("流动沙龙", 356, 133, 96, 34),
        box("已达到协助上限: 1/1", 1634, 135, 206, 26),
        box("滨河公园", 300, 210, 144, 42),
        box("11:56:08", 1630, 242, 130, 28),
        box("召回", 1672, 303, 50, 32),
    ]


def roster_grid_items():
    return [
        box("角色列表", 84, 42, 118, 33),
        box("请选择参与角色", 1383, 153, 186, 33),
        box("协助小队", 1389, 212, 88, 28),
        box("④12小时0分0秒", 1545, 391, 168, 28),
        box("协助奖励", 1383, 470, 82, 28),
        box("厄什栗", 236, 165, 86, 35),
        box("该角色没有额外收益", 234, 258, 208, 32),
        box("Lv.50", 134, 296, 60, 21),
        box("馨西亚二世", 658, 165, 136, 33),
        box("该角色没有额外收益", 658, 258, 204, 32),
        box("Lv.30", 556, 296, 60, 21),
        box("库拉蒂", 1081, 165, 86, 35),
        box("该角色没有额外收益", 1081, 258, 204, 32),
        box("Lv.20", 975, 292, 68, 27),
        box("开始协助", 1573, 972, 100, 34),
    ]


class DispatchRulesTest(unittest.TestCase):
    def test_classify_pages_distinguishes_city_from_overview_and_roster(self):
        cfg = labels()
        self.assertEqual(dispatch_rules.classify_page(
            [box("已获得"), box("点击空白区域关闭")], cfg), "reward")
        self.assertEqual(dispatch_rules.classify_page(
            [box("协助报告"), box("一键协助")], cfg), "assist_report")
        self.assertEqual(dispatch_rules.classify_page(
            [box("协助编队")], cfg), "assist_team")
        self.assertEqual(dispatch_rules.classify_page(roster_grid_items(), cfg), "assist_team")
        self.assertEqual(dispatch_rules.classify_page(overview_idle_items(), cfg), "assist_list")
        self.assertEqual(dispatch_rules.classify_page(overview_running_items(), cfg), "assist_list")
        # 城市地产页底部含有「购买率：90% 0/1」，必须仍分类为 estate_city 而非 assist_list
        city_items = [box("城市地产", 105, 45), box("购买率：90%", 1604, 981),
                      box("0/1", 1731, 983)]
        self.assertEqual(dispatch_rules.classify_page(city_items, cfg), "estate_city")
        self.assertEqual(dispatch_rules.classify_page([box("0/1")], cfg), "assist_list")
        self.assertEqual(dispatch_rules.classify_page([box("其他界面")], cfg), "unknown")
        self.assertEqual(dispatch_rules.classify_page([], cfg), "unknown")

    def test_parse_assist_limit_and_overview_excludes_left_tab(self):
        cfg = labels()
        idle = dispatch_rules.parse_overview_state(overview_idle_items(), cfg, 1920, 1080)
        self.assertEqual(idle.limit, (0, 1, False))
        self.assertEqual(len(idle.assist_buttons), 1)
        btn, landmark = idle.assist_buttons[0]
        # 命中右侧行按钮 (1669, 300)，绝不命中左上页签 (138, 135)
        self.assertEqual((btn.x, btn.y), (1669, 300))
        self.assertEqual(landmark, "滨河公园")
        self.assertFalse(idle.recall_boxes)

        running = dispatch_rules.parse_overview_state(overview_running_items(), cfg, 1920, 1080)
        self.assertEqual(running.limit, (1, 1, True))
        self.assertEqual(running.assist_buttons, ())
        self.assertEqual(len(running.recall_boxes), 1)
        self.assertEqual(len(running.timers), 1)

    def test_overview_receipt_verification(self):
        cfg = labels()
        before = dispatch_rules.parse_overview_state(overview_idle_items(), cfg, 1920, 1080)
        ok, detail = dispatch_rules.verify_overview_dispatch_receipt(
            before, overview_running_items(), cfg, target_landmark="滨河公园", width=1920, height=1080)
        self.assertTrue(ok, detail)
        self.assertIn("11:56:08", detail)
        # 仍停在未递增状态不通过
        ok_same, reason_same = dispatch_rules.verify_overview_dispatch_receipt(
            before, overview_idle_items(), cfg, target_landmark="滨河公园", width=1920, height=1080)
        self.assertFalse(ok_same)
        self.assertIn("未见", reason_same)
        # 仍停在角色列表页不通过
        ok_roster, _ = dispatch_rules.verify_overview_dispatch_receipt(
            before, roster_grid_items(), cfg, target_landmark="滨河公园", width=1920, height=1080)
        self.assertFalse(ok_roster)

    def test_roster_card_candidates_skips_unavailable_and_empty_cells(self):
        cfg = labels()
        items = roster_grid_items() + [
            box("劳伦", 234, 419, 62, 37),
            box("协助中", 234, 514, 100, 31),
        ]
        # 把第 1 张卡「厄什栗」改为不可派遣
        items = [it for it in items if it.name != "厄什栗"] + [box("协助中", 236, 165, 86, 35)]
        cands = dispatch_rules.roster_card_candidates(items, cfg, 1920, 1080)
        self.assertEqual([c.label for c in cands], ["馨西亚二世", "库拉蒂"])
        self.assertEqual([(c.row, c.col) for c in cands], [(0, 1), (0, 2)])

    def test_button_brightness_and_team_slot_detection(self):
        empty_frame = make_roster_frame(selected_slots=0, button_lit=False)
        self.assertEqual(dispatch_rules.classify_begin_button_frame(empty_frame), "gray")
        self.assertEqual(dispatch_rules.count_filled_team_slots(empty_frame), 0)

        one_frame = make_roster_frame(
            selected_slots=1, button_lit=False, selected_cards=((0, 1),))
        self.assertEqual(dispatch_rules.classify_begin_button_frame(one_frame), "gray")
        self.assertEqual(dispatch_rules.count_filled_team_slots(one_frame), 1)
        self.assertTrue(dispatch_rules.card_is_selected(
            one_frame,
            (dispatch_rules.ROSTER_COL_RANGES[1][0] * 1920,
             dispatch_rules.ROSTER_ROW_RANGES[0][0] * 1080,
             dispatch_rules.ROSTER_COL_RANGES[1][1] * 1920,
             dispatch_rules.ROSTER_ROW_RANGES[0][1] * 1080),
        ))

        two_frame = make_roster_frame(
            selected_slots=2, button_lit=True, selected_cards=((0, 1), (0, 2)))
        self.assertEqual(dispatch_rules.classify_begin_button_frame(two_frame), "lit")
        self.assertEqual(dispatch_rules.count_filled_team_slots(two_frame), 2)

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
        ok_items = [box("④12小时0分0秒"), box("开始协助", 1573, 972)]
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
        begin, reason = dispatch_rules.confirm_begin_box([box("12小时0分0秒")], cfg)
        self.assertIsNone(begin)
        self.assertIn("按钮", reason)

    def test_plan_roster_legacy_fallback(self):
        cfg = labels()
        items = [box("协助总览", 100, 60), box("0/1", 900, 100), box("12小时", 900, 160),
                 box("空闲", 420, 300), box("空闲", 180, 302), box("开始协助", 1000, 900)]
        plan = dispatch_rules.plan_roster(items, cfg)
        self.assertTrue(plan.ok)
        self.assertEqual([pick.x for pick in plan.picks], [180.0, 420.0])
        self.assertIsInstance(plan, RosterPlan)
        one = [box("12小时"), box("空闲", 100, 300), box("开始协助")]
        self.assertFalse(dispatch_rules.plan_roster(one, cfg).ok)


class DispatchFlowTest(unittest.TestCase):
    def _city_items(self):
        return [box("城市地产", 105, 45, 104, 36),
                box("当前可领取", 273, 99, 151, 28),
                box("协助", 1810, 160, 50, 36)]

    def test_gate_closed_skips_without_input(self):
        task = FakeDispatch()
        with mock.patch.object(task, "_open_estate_page") as open_page, \
                mock.patch.object(task, "click") as click:
            self.assertEqual(task._claim_estate_dispatch(), "未启用")
        open_page.assert_not_called()
        click.assert_not_called()
        self.assertTrue(task.has_log("跳过一键派遣"))

    def test_orchestration_order_with_gate_on_and_skip_income_flag(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        order = []
        with mock.patch.object(task, "_open_estate_page",
                               side_effect=lambda: order.append("open")), \
                mock.patch.object(task, "_dispatch_claim_estate_income",
                                  side_effect=lambda: order.append("income") or True), \
                mock.patch.object(task, "_dispatch_click_assist_entry",
                                  side_effect=lambda: order.append("assist") or None), \
                mock.patch.object(task, "_dispatch_handle_assist_pages",
                                  side_effect=lambda **kw: order.append("handle") or "已开始 12 小时协助"), \
                mock.patch.object(task, "_leave_dispatch_to_main_world",
                                  side_effect=lambda: order.append("leave")):
            result = task._claim_estate_dispatch()
        self.assertEqual(order, ["open", "income", "assist", "handle", "leave"])
        self.assertEqual(result, "已开始 12 小时协助")

        # 一条龙调用时 Dispatch Claim Income=False：跳过重复领收益
        task2 = FakeDispatch({DISPATCH_GATE_KEY: True, "Dispatch Claim Income": False})
        order2 = []
        with mock.patch.object(task2, "_open_estate_page",
                               side_effect=lambda: order2.append("open")), \
                mock.patch.object(task2, "_dispatch_claim_estate_income",
                                  side_effect=lambda: order2.append("income") or True), \
                mock.patch.object(task2, "_dispatch_click_assist_entry",
                                  side_effect=lambda: order2.append("assist") or None), \
                mock.patch.object(task2, "_dispatch_handle_assist_pages",
                                  side_effect=lambda **kw: order2.append("handle") or "协助中，跳过"), \
                mock.patch.object(task2, "_leave_dispatch_to_main_world",
                                  side_effect=lambda: order2.append("leave")):
            result2 = task2._claim_estate_dispatch()
        self.assertEqual(order2, ["open", "assist", "handle", "leave"])
        self.assertEqual(result2, "协助中，跳过")

    def test_assist_entry_prefers_template_then_zoom_ocr_and_journals_done_hint(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        tmpl_box = box("estate_assist_entry", 1812, 140, 52, 54)
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_dispatch_snapshot",
                                  return_value=(task.frame, [box("城市地产", 105, 45), box("0/1", 1731, 983)])), \
                mock.patch.object(task, "_dispatch_find_feature", return_value=tmpl_box), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click:
            token = task._dispatch_click_assist_entry()
        self.assertIsNone(token)
        click.assert_called_once()
        self.assertIs(click.call_args[0][0], tmpl_box)
        self.assertEqual(task._claim_journal_override.calls, [])

        # 右上角含「协助完成」提示 → 必须先写 ActionJournal 再点击
        task2 = FakeDispatch({DISPATCH_GATE_KEY: True})
        done_items = [box("城市地产", 105, 45), box("协助完成，可领取奖励", 1580, 150, 200, 28)]
        with mock.patch.object(task2, "_foreground_frame"), \
                mock.patch.object(task2, "_dispatch_snapshot",
                                  return_value=(task2.frame, done_items)), \
                mock.patch.object(task2, "_dispatch_find_feature", return_value=tmpl_box), \
                mock.patch.object(task2, "_ensure_foreground"), \
                mock.patch.object(task2, "click") as click2:
            token2 = task2._dispatch_click_assist_entry()
        self.assertEqual(token2, "token")
        click2.assert_called_once()
        self.assertEqual(task2._claim_journal_override.calls[0], ("begin", "dispatch", "claim_assist"))

        # 模板未命中且整帧漏读右上角时，放大 OCR 读出 1/1（绝不误点右下角 0/1）
        task3 = FakeDispatch({DISPATCH_GATE_KEY: True})
        task3._frame = make_roster_frame()  # 非空白帧
        zoom_counter = box("1/1", 1825, 195, 40, 24)
        with mock.patch.object(task3, "_foreground_frame"), \
                mock.patch.object(task3, "_dispatch_snapshot",
                                  return_value=(task3.frame, [box("城市地产", 105, 45), box("0/1", 1731, 983)])), \
                mock.patch.object(task3, "_dispatch_find_feature", return_value=None), \
                mock.patch.object(task3, "_dispatch_zoom_ocr_region", return_value=[zoom_counter]), \
                mock.patch.object(task3, "_ensure_foreground"), \
                mock.patch.object(task3, "click") as click3:
            task3._dispatch_click_assist_entry()
        self.assertIs(click3.call_args[0][0], zoom_counter)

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

    def test_handle_overview_running_skips_recall_never_clicked(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        with mock.patch.object(task, "_dispatch_wait_assist_view",
                               return_value=("assist_list", task.frame, overview_running_items())), \
                mock.patch.object(task, "click") as click:
            result = task._dispatch_handle_assist_pages()
        self.assertEqual(result, "协助中，跳过")
        click.assert_not_called()
        self.assertEqual(task._claim_journal_override.calls, [])
        self.assertTrue(task.has_log("不点召回"))

    def test_full_overview_to_roster_pick_two_and_verify_receipt(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        idle_frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        f0 = make_roster_frame(selected_slots=0, button_lit=False)
        f1 = make_roster_frame(selected_slots=1, button_lit=False, selected_cards=((0, 0),))
        f2 = make_roster_frame(selected_slots=2, button_lit=True, selected_cards=((0, 0), (0, 1)))
        r_items = roster_grid_items()
        ov_idle = overview_idle_items()
        ov_running = overview_running_items()

        with mock.patch.object(task, "_dispatch_wait_assist_view",
                               side_effect=[
                                   ("assist_list", idle_frame, ov_idle),
                                   ("assist_team", f0, r_items),
                                   ("assist_list", idle_frame, ov_running),
                               ]), \
                mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_dispatch_snapshot",
                                  side_effect=[
                                      (f1, r_items),
                                      (f2, r_items),
                                      (f2, r_items),
                                      (idle_frame, ov_running),
                                  ]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_safe_sleep"), \
                mock.patch.object(task, "click") as click:
            result = task._dispatch_handle_assist_pages()

        self.assertEqual(result, "已开始 12 小时协助")
        # 点击顺序：总览右侧「协助」(非左上页签) → 角色1(厄什栗) → 角色2(馨西亚二世) → 开始协助
        clicked = [c.args[0] for c in click.call_args_list]
        self.assertEqual([b.name for b in clicked], ["协助", "厄什栗", "馨西亚二世", "开始协助"])
        self.assertEqual((clicked[0].x, clicked[0].y), (1669, 300))
        calls = task._claim_journal_override.calls
        self.assertEqual(calls[0], ("begin", "dispatch", "assist_begin"))
        self.assertEqual(calls[1][0], "confirm")
        self.assertIsNone(task._claim_journal_override.pending)

    def test_roster_refuses_to_click_gray_disabled_begin_button(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        # 点击两个角色卡后，帧仍显示按钮未亮起/未站满 → 绝不点灰置「开始协助」
        f_gray = make_roster_frame(selected_slots=1, button_lit=False)
        r_items = roster_grid_items()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_dispatch_snapshot",
                                  return_value=(f_gray, r_items)), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "click") as click, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._dispatch_begin_roster(labels(), r_items, frame=f_gray)
        self.assertIn("绝不点灰置按钮", str(ctx.exception))
        # 只点过角色卡，绝未点「开始协助」
        self.assertFalse(any(c.args[0].name == "开始协助" for c in click.call_args_list))
        shot.assert_called_once_with("dispatch_roster_unconfirmed")
        self.assertEqual(task._claim_journal_override.calls, [])

    def test_roster_skips_unselectable_card_and_picks_next(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        # 第 1 张卡点击后未亮起（可能后端限制/忙碌），继续点第 2、3 张卡凑满 2 人
        f0 = make_roster_frame(selected_slots=0, button_lit=False)
        f1 = make_roster_frame(selected_slots=1, button_lit=False, selected_cards=((0, 1),))
        f2 = make_roster_frame(selected_slots=2, button_lit=True, selected_cards=((0, 1), (0, 2)))
        r_items = roster_grid_items()
        ov_running = overview_running_items()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_dispatch_snapshot",
                                  side_effect=[
                                      (f0, r_items),  # 厄什栗没选上
                                      (f1, r_items),  # 馨西亚二世选上
                                      (f2, r_items),  # 库拉蒂选上
                                      (f2, r_items),  # 二次确认
                                      (f2, ov_running),
                                  ]), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_safe_sleep"), \
                mock.patch.object(task, "click") as click:
            res = task._dispatch_begin_roster(labels(), r_items, frame=f0)
        self.assertEqual(res, "已开始 12 小时协助")
        self.assertEqual(
            [c.args[0].name for c in click.call_args_list],
            ["厄什栗", "馨西亚二世", "库拉蒂", "开始协助"],
        )

    def test_begin_unverified_marks_uncertain(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        f2 = make_roster_frame(selected_slots=2, button_lit=True, selected_cards=((0, 1), (0, 2)))
        r_items = roster_grid_items()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_dispatch_snapshot",
                                  return_value=(f2, r_items)), \
                mock.patch.object(task, "_ensure_foreground"), \
                mock.patch.object(task, "_dispatch_wait_assisting", return_value=""), \
                mock.patch.object(task, "click"), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException):
                task._dispatch_begin_roster(labels(), r_items, frame=f2)
        shot.assert_called_once_with("dispatch_begin_unverified")
        self.assertEqual(task._claim_journal_override.calls[0][0], "begin")
        self.assertEqual(task._claim_journal_override.calls[1][0], "uncertain")

    def test_handle_report_click_quick_verifies_assisting(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        report_items = [box("协助报告"), box("一键协助", 900, 800)]
        with mock.patch.object(task, "_dispatch_wait_assist_view",
                               return_value=("assist_report", task.frame, report_items)), \
                mock.patch.object(task, "_dispatch_click_quick",
                                  return_value="快捷协助已确认") as click_quick:
            result = task._dispatch_handle_assist_pages()
        self.assertEqual(result, "快捷协助已确认")
        click_quick.assert_called_once()

    def test_handle_risk_text_fails_without_click(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
        items = overview_idle_items() + [box("消耗", 400, 300)]
        with mock.patch.object(task, "_dispatch_wait_assist_view",
                               return_value=("assist_list", task.frame, items)), \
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
        with mock.patch.object(task, "_dispatch_wait_assist_view",
                               side_effect=[("reward", task.frame, reward_items),
                                            ("assist_list", task.frame, overview_running_items())]), \
                mock.patch.object(task, "_close_dispatch_reward_overlay") as close:
            result = task._dispatch_handle_assist_pages()
        close.assert_called_once()
        self.assertEqual(result, "协助中，跳过")

    def test_income_claim_reward_overlay_journal_and_close(self):
        task = FakeDispatch({DISPATCH_GATE_KEY: True})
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

    def test_default_config_and_evidence_level(self):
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
        self.assertEqual(task.evidence, EvidenceLevel.OFFLINE_VERIFIED)
        self.assertFalse(task.default_config[DISPATCH_GATE_KEY])
        for key in DISPATCH_CONFIG_DESCRIPTION:
            self.assertIn(key, task.config_description, key)
        for key in DISPATCH_DEFAULT_CONFIG:
            self.assertIn(key, task.default_config, key)
        self.assertEqual(task.default_config["Dispatch Assist Entry Feature"], "estate_assist_entry")
        doc = sys.modules[DispatchFlowMixin.__module__].__doc__ or ""
        self.assertIn("estate_assist_overview_idle.png", doc)


if __name__ == "__main__":
    unittest.main(verbosity=2)
