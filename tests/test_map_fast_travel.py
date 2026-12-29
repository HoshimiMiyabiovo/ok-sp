"""地图快速传送规则与任务离线测试（不连真实窗口/OCR）。"""

import os
import sys
import unittest
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import numpy as np

from tasks import map_travel_rules as rules
from tasks.map_fast_travel import MapFastTravelTask


def B(name, x=100, y=100, w=80, h=30):
    return SimpleNamespace(name=name, x=x, y=y, width=w, height=h)


class MapTravelRulesTest(unittest.TestCase):
    def test_parse_and_decide_fast_travel(self):
        boxes = [B("地图", 120, 40), B("白日大道传送点", 1500, 300), B("快速移动", 1580, 960)]
        view = rules.parse_map_panel(boxes, (1920, 1080))
        self.assertTrue(view.on_map)
        self.assertFalse(view.locked)
        self.assertIsNotNone(view.fast_travel_box)
        decision = rules.decide_fast_travel(view, require_map_screen=True, auto_confirm=True)
        self.assertEqual(decision.action, "click_fast_travel")
        self.assertIs(decision.target_box, view.fast_travel_box)

    def test_locked_waypoint_never_clicks_track(self):
        boxes = [B("地图", 120, 40), B("追踪", 1580, 960)]
        view = rules.parse_map_panel(boxes, (1920, 1080))
        self.assertTrue(view.on_map)
        self.assertTrue(view.locked)
        decision = rules.decide_fast_travel(view)
        self.assertEqual(decision.action, "locked")
        self.assertIsNone(decision.target_box)

    def test_forbidden_text_blocks_click(self):
        boxes = [B("地图", 120, 40), B("快速移动", 1580, 960), B("消耗道具", 900, 500)]
        view = rules.parse_map_panel(boxes, (1920, 1080))
        decision = rules.decide_fast_travel(view)
        self.assertEqual(decision.action, "forbidden")
        self.assertIsNone(decision.target_box)

    def test_match_waypoint_box_exact_and_ambiguous(self):
        b1 = B("白日大道教堂北区", 600, 400)
        b2 = B("白日大道教堂南区", 700, 500)
        self.assertIs(rules.match_waypoint_box([b1, b2], "白日大道教堂北区"), b1)
        self.assertIsNone(rules.match_waypoint_box([b1, b2], "白日大道"))

    def test_live_map_screen_uses_exploration_marker_instead_of_title(self):
        # 2026-12-29 实机（ok_templates/map_fast_travel_open_1229.png 的 OCR 坐标）：
        # 左上角是「公司分部 / 探索度 2.73%」，没有「地图」标题。
        boxes = [
            B("公司分部", 112, 30, 132, 41),
            B("探索度 2.73%", 112, 71, 186, 34),
            B("220/240", 1564, 42, 132, 33),
            B("联合矿物大厦", 990, 463, 192, 39),
            B("雀鸟邮政处", 1592, 695, 158, 42),
            B("次曲商业百货", 558, 818, 190, 37),
        ]
        view = rules.parse_map_panel(boxes, (1920, 1080))
        self.assertTrue(view.on_map)
        self.assertIsNone(view.fast_travel_box)
        self.assertIn("探索度", view.title)
        decision = rules.decide_fast_travel(view)
        self.assertEqual(decision.action, "idle")
        self.assertIsNone(decision.target_box)

    def test_exploration_text_must_be_top_left_with_percent(self):
        outside = [B("探索度 2.73%", 1500, 900, 186, 34)]
        self.assertFalse(rules.parse_map_panel(outside, (1920, 1080)).on_map)
        no_percent = [B("探索度", 112, 71, 186, 34)]
        self.assertFalse(rules.parse_map_panel(no_percent, (1920, 1080)).on_map)

    def test_live_activity_panel_with_stamina_label_shows_fast_travel(self):
        # 2026-12-29 实机点开活动图标（电激实验）后的面板 OCR（ok_templates/
        # map_fast_travel_panel_1229.png）：有「消耗精力：30」说明行和「快速移动」按钮。
        boxes = [
            B("电激实验", 1414, 42, 132, 39),
            B("爵区四冠街中心环塔", 1410, 121, 200, 26),
            B("联合矿物大厦", 990, 463, 192, 39),
            B("可获得奖励：", 1384, 758, 126, 28),
            B("消耗精力：30", 1540, 907, 168, 26),
            B("快速移动", 1576, 971, 100, 34),
        ]
        view = rules.parse_map_panel(boxes, (1920, 1080))
        self.assertTrue(view.on_map)
        self.assertIsNotNone(view.fast_travel_box)
        self.assertEqual(view.fast_travel_box.name, "快速移动")
        self.assertEqual(view.forbidden_hit, "")
        decision = rules.decide_fast_travel(view)
        self.assertEqual(decision.action, "click_fast_travel")
        self.assertIs(decision.target_box, view.fast_travel_box)
        # 本轮实机只读、未点「快速移动」；是否扣精力没有实机结论，规则按现有口径放行，
        # 这里是回归锁定，不代表实机已确认。


class FakeMapTask(MapFastTravelTask):
    def __init__(self, config=None):
        self.config = dict(config or {
            "自动确认快速移动": True,
            "仅限大地图界面": True,
            "点击冷却（秒）": 1.5,
            "检测间隔（秒）": 0.5,
        })
        self._executor = SimpleNamespace(frame=np.zeros((1080, 1920, 3), dtype=np.uint8))
        self._boxes = []
        self._last_click_at = 0.0
        self.clicks = []
        self.keys = []
        self.logs = []

    def log_info(self, msg, *args):
        self.logs.append(str(msg % args if args else msg))

    def _ensure_foreground(self):
        pass

    def _foreground_frame(self):
        pass

    def _safe_sleep(self, _sec):
        pass

    def ocr(self, **_kwargs):
        return list(self._boxes)

    def click(self, box, **_kwargs):
        self.clicks.append(box.name)

    def send_key(self, key, **_kwargs):
        self.keys.append(key)

    def _wait_main_world(self, _timeout):
        return True


class MapFastTravelTaskTest(unittest.TestCase):
    def test_trigger_step_clicks_once_and_respects_cooldown(self):
        task = FakeMapTask()
        task._boxes = [B("地图", 120, 40), B("快速移动", 1580, 960)]
        d1 = task.map_travel_step(now=100.0)
        self.assertEqual(d1.action, "click_fast_travel")
        self.assertEqual(task.clicks, ["快速移动"])

        d2 = task.map_travel_step(now=100.5)
        self.assertEqual(d2.action, "idle")
        self.assertEqual(task.clicks, ["快速移动"])

        d3 = task.map_travel_step(now=102.0)
        self.assertEqual(d3.action, "click_fast_travel")
        self.assertEqual(task.clicks, ["快速移动", "快速移动"])

    def test_non_map_screen_does_not_click(self):
        task = FakeMapTask()
        task._boxes = [B("待办事项", 120, 40)]
        d = task.map_travel_step(now=100.0)
        self.assertEqual(d.action, "idle")
        self.assertEqual(task.clicks, [])

    def test_trigger_step_ignores_live_map_screen_without_panel(self):
        task = FakeMapTask()
        task._boxes = [
            B("探索度 2.73%", 112, 71, 186, 34),
            B("联合矿物大厦", 990, 463, 192, 39),
            B("雀鸟邮政处", 1592, 695, 158, 42),
        ]
        d = task.map_travel_step(now=100.0)
        self.assertEqual(d.action, "idle")
        self.assertEqual(task.clicks, [])

    def test_trigger_step_clicks_live_activity_panel_fast_travel(self):
        task = FakeMapTask()
        task._boxes = [
            B("电激实验", 1414, 42, 132, 39),
            B("消耗精力：30", 1540, 907, 168, 26),
            B("快速移动", 1576, 971, 100, 34),
        ]
        d = task.map_travel_step(now=100.0)
        self.assertEqual(d.action, "click_fast_travel")
        self.assertEqual(task.clicks, ["快速移动"])

    def test_fast_travel_to_waypoint_full_flow_and_locked(self):
        task = FakeMapTask()
        seq = [
            [B("地图", 120, 40), B("教堂北区", 600, 400)],
            [B("地图", 120, 40), B("快速移动", 1580, 960)],
        ]
        idx = {"i": 0}

        def fake_ocr(**_kwargs):
            cur = seq[min(idx["i"], len(seq) - 1)]
            idx["i"] += 1
            return cur

        task.ocr = fake_ocr
        self.assertEqual(task.fast_travel_to_waypoint("教堂北区"), "teleported")
        self.assertEqual(task.keys, ["m"])
        self.assertEqual(task.clicks, ["教堂北区", "快速移动"])

        task2 = FakeMapTask()
        seq2 = [
            [B("地图", 120, 40), B("未知锚点", 600, 400)],
            [B("地图", 120, 40), B("追踪", 1580, 960)],
        ]
        idx2 = {"i": 0}

        def fake_ocr2(**_kwargs):
            cur = seq2[min(idx2["i"], len(seq2) - 1)]
            idx2["i"] += 1
            return cur

        task2.ocr = fake_ocr2
        self.assertEqual(task2.fast_travel_to_waypoint("未知锚点"), "locked")
        self.assertEqual(task2.clicks, ["未知锚点"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
