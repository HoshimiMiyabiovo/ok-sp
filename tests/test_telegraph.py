"""每日发报（tasks/telegraph_rules.py + tasks/telegraph.py）与受守卫拖拽原语离线测试。"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ok import BaseTask, Box, TaskDisabledException

from tasks import telegraph_rules as tr
from tasks.game_base import (
    GameTaskBase,
    build_l_drag_waypoints,
    interpolate_polyline_points,
)
from tasks.telegraph import DailyTelegraphTask, TelegraphFlowMixin


def B(name, x=0, y=0, w=100, h=30):
    return Box(x, y, w, h, 1.0, name)


class DragPrimitiveTest(unittest.TestCase):
    def test_build_l_drag_waypoints_modes(self):
        self.assertEqual(
            build_l_drag_waypoints((100, 200), (400, 500), mode="horizontal_first"),
            [(100, 200), (400, 200), (400, 500)],
        )
        self.assertEqual(
            build_l_drag_waypoints((100, 200), (400, 500), mode="vertical_first"),
            [(100, 200), (100, 500), (400, 500)],
        )
        self.assertEqual(
            build_l_drag_waypoints((100, 200), (500, 300), mode="auto"),
            [(100, 200), (500, 200), (500, 300)],
        )
        self.assertEqual(
            build_l_drag_waypoints((100, 200), (150, 600), mode="auto"),
            [(100, 200), (100, 600), (150, 600)],
        )

    def test_interpolate_polyline_points_dedups_and_includes_endpoints(self):
        pts = interpolate_polyline_points([(0, 0), (10, 0), (10, 10)], steps_per_segment=4)
        self.assertEqual(pts[0], (0, 0))
        self.assertEqual(pts[-1], (10, 10))
        self.assertIn((10, 0), pts)
        for i in range(len(pts) - 1):
            self.assertNotEqual(pts[i], pts[i + 1])

    def test_guarded_drag_path_and_mouse_up_on_error(self):
        events = []

        class StubTask(GameTaskBase):
            def __init__(self, allow=True):
                self._allow = allow
                self._window_identity = None
                self._enabled = True
                self._executor = SimpleNamespace(
                    interaction=object(),
                    frame=np.zeros((1080, 1920, 3), dtype=np.uint8),
                    check_enabled=lambda: None,
                    exit_event=SimpleNamespace(is_set=lambda: False),
                    paused=False,
                    current_task=None,
                )

            def _ensure_foreground(self):
                pass

            def _safe_sleep(self, seconds):
                pass

            def _authorize_input(self):
                if not self._allow:
                    raise TaskDisabledException("blocked")

        # 失焦/守卫拒绝时不得发任何鼠标动作
        blocked = StubTask(allow=False)
        with mock.patch.object(BaseTask, "move", side_effect=lambda x, y: events.append(("move", x, y))), \
                mock.patch.object(BaseTask, "mouse_down", side_effect=lambda *a, **k: events.append("down")), \
                mock.patch.object(BaseTask, "mouse_up", side_effect=lambda *a, **k: events.append("up")):
            with self.assertRaises(TaskDisabledException):
                blocked.drag_path([(10, 20), (100, 20), (100, 80)], steps_per_segment=2, step_sleep=0)
            with self.assertRaises(TaskDisabledException):
                blocked.move(1, 2)
            with self.assertRaises(TaskDisabledException):
                blocked.swipe(1, 2, 3, 4)
        self.assertEqual(events, [])

        # 中途移动异常时 finally 必须调用 mouse_up
        ok_task = StubTask(allow=True)
        call_count = {"n": 0}

        def flaky_move(x, y):
            call_count["n"] += 1
            events.append(("move", x, y))
            if call_count["n"] == 3:
                raise RuntimeError("move failed")

        with mock.patch.object(BaseTask, "move", side_effect=flaky_move), \
                mock.patch.object(BaseTask, "mouse_down", side_effect=lambda *a, **k: events.append("down")), \
                mock.patch.object(BaseTask, "mouse_up", side_effect=lambda *a, **k: events.append("up")):
            with self.assertRaises(RuntimeError):
                ok_task.drag_path(
                    [(10, 20), (100, 20), (100, 80)],
                    hold_start=0, settle_end=0, after_sleep=0,
                    steps_per_segment=3, step_sleep=0,
                )
        self.assertIn("down", events)
        self.assertEqual(events[-1], "up")


class TelegraphRulesTest(unittest.TestCase):
    def _sample_boxes(self, filled=0, msg_count=4, extra=()):
        # 1920x1080 下默认 4 栏中心 y 约 308, 470, 632, 794, x 约 556
        boxes = [B("每日发报", 180, 80, 160, 40)]
        col_ys = [280, 445, 605, 765]
        for idx, y in enumerate(col_ys):
            if idx < filled:
                boxes.append(B(f"已填入讯息{idx + 1}", 300, y, 220, 36))
            else:
                boxes.append(B("空栏位", 300, y, 120, 36))
        for i in range(msg_count):
            boxes.append(B(f"港口见闻{i + 1}", 1300, 240 + i * 110, 220, 40))
        boxes.append(B("交付", 620, 940, 140, 48))
        boxes.extend(extra)
        return boxes

    def test_parse_and_select_drag_pair_all_states(self):
        # 正常拖拽
        view = tr.parse_telegraph_view(self._sample_boxes(filled=0, msg_count=4), (1920, 1080))
        self.assertTrue(view.on_page)
        self.assertEqual(len(view.columns), 4)
        status, plan, _ = tr.select_next_drag_pair(view, drag_mode="horizontal_first")
        self.assertEqual(status, "drag")
        self.assertEqual(plan.slot_index, 0)
        self.assertEqual(len(plan.waypoints), 3)
        self.assertEqual(plan.waypoints[1][0], plan.waypoints[2][0])
        self.assertEqual(plan.waypoints[1][1], plan.waypoints[0][1])

        # 4 栏全满 -> ready_to_deliver
        full_view = tr.parse_telegraph_view(self._sample_boxes(filled=4, msg_count=0), (1920, 1080))
        status_full, plan_full, _ = tr.select_next_drag_pair(full_view)
        self.assertEqual(status_full, "ready_to_deliver")
        self.assertIsNone(plan_full)

        # 讯息不足 -> insufficient_messages
        short_view = tr.parse_telegraph_view(self._sample_boxes(filled=1, msg_count=2), (1920, 1080))
        status_short, _, _ = tr.select_next_drag_pair(short_view)
        self.assertEqual(status_short, "insufficient_messages")

        # 已完成 -> completed
        done_view = tr.parse_telegraph_view(
            self._sample_boxes(filled=0, msg_count=0, extra=[B("今日已发报", 800, 500, 180, 40)]),
            (1920, 1080),
        )
        self.assertEqual(tr.select_next_drag_pair(done_view)[0], "completed")

        # 风险词拦截 -> risk
        risk_view = tr.parse_telegraph_view(
            self._sample_boxes(filled=0, msg_count=4, extra=[B("付费刷新", 1500, 100, 120, 36)]),
            (1920, 1080),
        )
        self.assertEqual(tr.select_next_drag_pair(risk_view)[0], "risk")

    def test_verify_slot_filled_and_delivery_receipt(self):
        v0 = tr.parse_telegraph_view(self._sample_boxes(filled=0, msg_count=4), (1920, 1080))
        v1 = tr.parse_telegraph_view(self._sample_boxes(filled=1, msg_count=3), (1920, 1080))
        self.assertTrue(tr.verify_slot_filled(v0, v1, 0)[0])
        self.assertFalse(tr.verify_slot_filled(v0, v0, 0)[0])

        rv = tr.TelegraphView(on_page=True, reward_overlay=True, frame_valid=True)
        self.assertEqual(tr.verify_delivery_receipt([rv])[0], "reward")
        dv = tr.TelegraphView(on_page=True, completed=True, deliver_box=None, frame_valid=True)
        self.assertEqual(tr.verify_delivery_receipt([dv])[0], "delivered")
        self.assertEqual(tr.verify_delivery_receipt([v1])[0], "")


class RecordingJournal:
    def __init__(self):
        self.events = []
        self.pending = False

    def assert_clear(self):
        if self.pending:
            raise RuntimeError("pending exists")

    def begin(self, plan):
        self.pending = True
        self.events.append(("begin", plan.module_id, plan.action_id))
        return "tok"

    def confirm(self, token, evidence):
        self.pending = False
        self.events.append(("confirm", evidence))

    def mark_uncertain(self, token, reason):
        self.pending = True
        self.events.append(("uncertain", reason))


class FakeTelegraphTask(TelegraphFlowMixin, GameTaskBase):
    def __init__(self, config=None):
        self.config = dict(config or {})
        self._executor = SimpleNamespace(
            frame=np.zeros((1080, 1920, 3), dtype=np.uint8),
            method=SimpleNamespace(width=1920, height=1080),
            check_enabled=lambda: None,
            exit_event=SimpleNamespace(is_set=lambda: False),
            paused=False,
            current_task=None,
        )
        self._claim_journal_override = RecordingJournal()
        self.logs = []
        self.shots = []
        self.drags = []
        self.clicks = []

    def log_info(self, msg, *args, **kwargs):
        self.logs.append(str(msg))

    def _foreground_frame(self):
        pass

    def _ensure_foreground(self):
        pass

    def _safe_sleep(self, seconds):
        pass

    def _main_world_features(self):
        return []

    def box_of_screen(self, x, y, width=0.04, height=0.04, name=""):
        return Box(int(x * 1920), int(y * 1080), int(width * 1920), int(height * 1080), 1.0, name)

    def screenshot(self, name=None, **kwargs):
        self.shots.append(name)

    def ocr(self, **kwargs):
        return []

    def drag_path(self, waypoints, **kwargs):
        self.drags.append(waypoints)
        return True

    def click(self, x=-1, y=-1, **kwargs):
        self.clicks.append(getattr(x, "name", str(x)))


class TelegraphFlowTest(unittest.TestCase):
    def _make_view(self, filled, msgs, deliver=True, claim=False, reward=False, completed=False, risk=()):
        cols = tuple(
            tr.TelegraphColumnSlot(
                i, tr.RectBox(200, 260 + i * 140, 300, 80, f"col_{i}"),
                "filled" if i < filled else "empty",
            )
            for i in range(4)
        )
        messages = tuple(
            tr.TelegraphMessageItem(
                i, tr.RectBox(1300, 240 + i * 110, 200, 40, f"m{i}"),
                f"讯息{i}", f"msg_{i}",
            )
            for i in range(msgs)
        )
        return tr.TelegraphView(
            on_page=True,
            columns=cols,
            messages=messages,
            deliver_box=B("交付", 620, 940, 120, 44) if deliver else None,
            claim_box=B("领取奖励", 820, 940, 120, 44) if claim else None,
            reward_overlay=reward,
            completed=completed,
            risk_hits=tuple(risk),
            frame_valid=True,
        )

    def test_gate_off_does_nothing(self):
        task = FakeTelegraphTask({"Run Daily Telegraph": False})
        result = task._run_daily_telegraph()
        self.assertEqual(result, "未启用")
        self.assertEqual(task.drags, [])
        self.assertEqual(task.clicks, [])

    def test_full_4_slot_drag_deliver_and_claim_flow(self):
        task = FakeTelegraphTask({"Run Daily Telegraph": True, "Telegraph Auto Claim": True})
        views = [
            self._make_view(0, 4),
            self._make_view(1, 3),
            self._make_view(2, 2),
            self._make_view(3, 1),
            self._make_view(4, 0, deliver=True),
            self._make_view(4, 0, deliver=False, reward=True),  # 交付回执
            self._make_view(4, 0, deliver=False, reward=False),  # 浮层关闭
            self._make_view(4, 0, deliver=False, claim=True),  # 发现独立领奖按钮
            self._make_view(4, 0, deliver=False, claim=False),  # 领奖按钮消失
        ]
        # _make_view 生成的 message.key 从 0 重新编号；真实 OCR 读数应让未拖走的讯息保持唯一 key
        views[1] = tr.TelegraphView(**{**views[1].__dict__, "messages": tuple(
            tr.TelegraphMessageItem(i, m.box, m.text, f"msg_{i + 1}") for i, m in enumerate(views[1].messages))})
        views[2] = tr.TelegraphView(**{**views[2].__dict__, "messages": tuple(
            tr.TelegraphMessageItem(i, m.box, m.text, f"msg_{i + 2}") for i, m in enumerate(views[2].messages))})
        views[3] = tr.TelegraphView(**{**views[3].__dict__, "messages": tuple(
            tr.TelegraphMessageItem(i, m.box, m.text, f"msg_{i + 3}") for i, m in enumerate(views[3].messages))})
        with mock.patch.object(task, "_telegraph_open_page", return_value=views[0]), \
                mock.patch.object(task, "_telegraph_read_view", side_effect=views[1:]):
            result = task._run_daily_telegraph()

        self.assertEqual(result, "已交付并领奖")
        self.assertEqual(len(task.drags), 4)
        self.assertEqual(
            [(e[0], e[1], e[2]) for e in task._claim_journal_override.events if e[0] == "begin"],
            [("begin", "daily_telegraph", "deliver_telegraph"),
             ("begin", "daily_telegraph", "claim_telegraph_reward")],
        )
        self.assertFalse(task._claim_journal_override.pending)

    def test_retry_exhausted_and_unverified_delivery_keep_pending(self):
        task_retry = FakeTelegraphTask({"Run Daily Telegraph": True, "Telegraph Drag Retries": 2})
        stuck = self._make_view(0, 4)
        with mock.patch.object(task_retry, "_telegraph_open_page", return_value=stuck), \
                mock.patch.object(task_retry, "_telegraph_read_view", return_value=stuck):
            with self.assertRaises(TaskDisabledException):
                task_retry._run_daily_telegraph()
        self.assertEqual(len(task_retry.drags), 2)
        self.assertIn("telegraph_slot_drag_failed", task_retry.shots)

        task_unv = FakeTelegraphTask({"Run Daily Telegraph": True, "Telegraph Receipt Timeout": 1.0})
        full = self._make_view(4, 0, deliver=True)
        with mock.patch.object(task_unv, "_telegraph_open_page", return_value=full), \
                mock.patch.object(task_unv, "_telegraph_read_view", return_value=full), \
                mock.patch("tasks.telegraph.time.time", side_effect=[0.0, 0.5, 2.0]):
            with self.assertRaises(TaskDisabledException):
                task_unv._run_daily_telegraph()
        self.assertTrue(task_unv._claim_journal_override.pending)
        self.assertIn("telegraph_deliver_unverified", task_unv.shots)

    def test_insufficient_messages_and_task_defaults(self):
        task = FakeTelegraphTask({"Run Daily Telegraph": True, "Telegraph Skip Insufficient": True})
        short_view = self._make_view(1, 2)
        with mock.patch.object(task, "_telegraph_open_page", return_value=short_view):
            result = task._run_daily_telegraph()
        self.assertIn("跳过", result)
        self.assertEqual(task.drags, [])

        def fake_init(self, *args, **kwargs):
            self.default_config = {}
            self.config = {}
            self.config_description = {}
            self.config_type = {}
            self.info = {}
            self._enabled = False
            self.logger = mock.Mock()

        with mock.patch.object(BaseTask, "__init__", fake_init):
            shell = DailyTelegraphTask()
        self.assertFalse(shell.visible)
        self.assertFalse(shell.default_config["启用每日发报"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
