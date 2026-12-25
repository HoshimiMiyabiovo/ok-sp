"""横向转镜头（光标回中/安全锚点 + 半窗宽拆段 + mouse_event 相对位移）离线测试。"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import TaskDisabledException
from tasks.game_base import (
    CAMERA_ANCHOR_SETTLE_SEC,
    CAMERA_CHUNK_PAUSE_SEC,
    CAMERA_CURSOR_MARGIN,
    GameTaskBase,
    compute_camera_anchor_x,
    send_relative_mouse_move,
    split_camera_turn_chunks,
)


class FakeHwnd:
    def __init__(self, hwnd=0, foreground=True):
        self.hwnd = hwnd
        self._foreground = foreground

    def is_foreground(self):
        return self._foreground


class FakeCameraTask(GameTaskBase):
    def __init__(self, hwnd=0, foreground=True, pid=1234, size=(1920, 1080)):
        self.config = {}
        self.logs = []
        self.sleeps = []
        self._enabled = True
        self.hwnd_obj = FakeHwnd(hwnd, foreground)
        self._executor = SimpleNamespace(
            exit_event=SimpleNamespace(is_set=lambda: False),
            paused=False,
            check_enabled=lambda: None,
            current_task=None,
            device_manager=SimpleNamespace(hwnd_window=self.hwnd_obj),
        )
        self._window_identity = (hwnd, pid, size[0], size[1]) if hwnd else None

    def log_info(self, message):
        self.logs.append(str(message))

    def _safe_sleep(self, seconds):
        self.sleeps.append(seconds)


def make_win32_mocks(events, hwnd=555, pid=1234, origin=(100, 50), size=(1920, 1080),
                     window_from_point=None, set_cursor_side_effect=None):
    ox, oy = origin
    w, h = size
    fake_con = SimpleNamespace(MOUSEEVENTF_MOVE=0x0001, GA_ROOT=2)

    def set_cursor_pos(pt):
        if set_cursor_side_effect is not None:
            set_cursor_side_effect(pt)
        events.append(("set_cursor", tuple(pt)))

    def mouse_event(flags, dx, dy, data, extra):
        events.append(("mouse_event", flags, dx, dy))

    fake_api = SimpleNamespace(
        SetCursorPos=set_cursor_pos,
        mouse_event=mouse_event,
    )
    fake_gui = SimpleNamespace(
        IsWindow=lambda handle: handle == hwnd,
        GetClientRect=lambda handle: (0, 0, w, h),
        ClientToScreen=lambda handle, pt: (ox + pt[0], oy + pt[1]),
        WindowFromPoint=lambda pt: (window_from_point(pt) if callable(window_from_point) else hwnd),
        GetAncestor=lambda handle, flag: handle,
    )
    fake_proc = SimpleNamespace(
        GetWindowThreadProcessId=lambda handle: (1, pid),
    )
    return {
        "win32api": fake_api,
        "win32con": fake_con,
        "win32gui": fake_gui,
        "win32process": fake_proc,
    }


class CameraTurnHelpersTest(unittest.TestCase):
    def test_compute_camera_anchor_x_prefers_center_and_clamps_within_margin(self):
        # 1920 宽、边距 8：中心 960，向左右均可容纳 951px
        self.assertEqual(compute_camera_anchor_x(1920, 600), 960)
        self.assertEqual(compute_camera_anchor_x(1920, -600), 960)
        self.assertEqual(compute_camera_anchor_x(1920, 951), 960)
        self.assertEqual(compute_camera_anchor_x(1920, -951), 960)
        # 超过半窗宽但小于整窗宽减双边距：自动偏移锚点，确保起点和落点都在 [8, 1911]
        anchor_right = compute_camera_anchor_x(1920, 1800)
        self.assertEqual(anchor_right, 111)
        self.assertGreaterEqual(anchor_right, CAMERA_CURSOR_MARGIN)
        self.assertLessEqual(anchor_right + 1800, 1920 - 1 - CAMERA_CURSOR_MARGIN)
        anchor_left = compute_camera_anchor_x(1920, -1800)
        self.assertEqual(anchor_left, 1808)
        self.assertGreaterEqual(anchor_left - 1800, CAMERA_CURSOR_MARGIN)
        self.assertLessEqual(anchor_left, 1920 - 1 - CAMERA_CURSOR_MARGIN)
        # 超出整个客户区可用宽度：返回 None
        self.assertIsNone(compute_camera_anchor_x(1920, 1910))
        self.assertIsNone(compute_camera_anchor_x(1920, -1910))

    def test_split_camera_turn_chunks_preserves_sign_and_sum(self):
        self.assertEqual(split_camera_turn_chunks(0, 951), [])
        self.assertEqual(split_camera_turn_chunks(200, 951), [200])
        self.assertEqual(split_camera_turn_chunks(1800, 951), [951, 849])
        self.assertEqual(split_camera_turn_chunks(-1800, 951), [-951, -849])
        chunks_720 = split_camera_turn_chunks(-1800, 631)
        self.assertEqual(chunks_720, [-631, -631, -538])
        self.assertEqual(sum(chunks_720), -1800)

    def test_send_relative_mouse_move_uses_win32_mouse_event(self):
        calls = []
        fake_api = SimpleNamespace(
            mouse_event=lambda flags, dx, dy, data, extra: calls.append((flags, dx, dy, data, extra))
        )
        fake_con = SimpleNamespace(MOUSEEVENTF_MOVE=0x0001)
        with mock.patch.dict(sys.modules, {"win32api": fake_api, "win32con": fake_con}):
            self.assertTrue(send_relative_mouse_move(0, 0))
            self.assertEqual(calls, [])
            self.assertTrue(send_relative_mouse_move(951, 0))
            self.assertTrue(send_relative_mouse_move(-600, 12))
        self.assertEqual(calls, [
            (0x0001, 951, 0, 0, 0),
            (0x0001, -600, 12, 0, 0),
        ])

    def test_send_relative_mouse_move_error_and_non_windows(self):
        fake_api = SimpleNamespace(mouse_event=mock.Mock(side_effect=OSError("denied")))
        fake_con = SimpleNamespace(MOUSEEVENTF_MOVE=0x0001)
        with mock.patch.dict(sys.modules, {"win32api": fake_api, "win32con": fake_con}):
            self.assertFalse(send_relative_mouse_move(100, 0))
        with mock.patch("tasks.game_base.os.name", "posix"):
            with self.assertRaises(TaskDisabledException):
                send_relative_mouse_move(100, 0)


class TurnCameraHorizontalTest(unittest.TestCase):
    def test_chunks_large_turn_anchors_center_and_recenters_1080p(self):
        events = []
        task = FakeCameraTask(hwnd=555, size=(1920, 1080))
        modules = make_win32_mocks(events, hwnd=555, origin=(100, 50), size=(1920, 1080))
        with mock.patch.dict(sys.modules, modules):
            self.assertTrue(task.turn_camera_horizontal(1800))
        # 1920 宽 max_chunk=951 -> [951, 849]，中心客户端 (960, 540) -> 屏幕 (1060, 590)
        self.assertEqual(events, [
            ("set_cursor", (1060, 590)),
            ("mouse_event", 0x0001, 951, 0),
            ("set_cursor", (1060, 590)),
            ("set_cursor", (1060, 590)),
            ("mouse_event", 0x0001, 849, 0),
            ("set_cursor", (1060, 590)),
        ])
        self.assertEqual(task.sleeps, [
            CAMERA_ANCHOR_SETTLE_SEC,
            CAMERA_CHUNK_PAUSE_SEC,
            CAMERA_ANCHOR_SETTLE_SEC,
        ])

    def test_negative_large_turn_adapts_chunks_to_720p_window(self):
        events = []
        task = FakeCameraTask(hwnd=555, size=(1280, 720))
        modules = make_win32_mocks(events, hwnd=555, origin=(0, 0), size=(1280, 720))
        with mock.patch.dict(sys.modules, modules):
            self.assertTrue(task.turn_camera_horizontal(-1800))
        mouse_deltas = [ev[2] for ev in events if ev[0] == "mouse_event"]
        self.assertEqual(mouse_deltas, [-631, -631, -538])
        # 所有 SetCursorPos 都在窗口正中 (640, 360)
        cursor_pts = [ev[1] for ev in events if ev[0] == "set_cursor"]
        self.assertTrue(all(pt == (640, 360) for pt in cursor_pts))
        # 每段落点均在 [8, 1271] 客户区安全边距内
        for delta in mouse_deltas:
            self.assertGreaterEqual(640 + delta, CAMERA_CURSOR_MARGIN)
            self.assertLessEqual(640 + delta, 1280 - 1 - CAMERA_CURSOR_MARGIN)

    def test_guarded_before_first_chunk_and_aborts_mid_turn_on_unfocus(self):
        events = []
        task_bg = FakeCameraTask(hwnd=555, foreground=False)
        modules = make_win32_mocks(events, hwnd=555)
        with mock.patch.dict(sys.modules, modules):
            with self.assertRaises(TaskDisabledException):
                task_bg.turn_camera_horizontal(1800)
        self.assertEqual(events, [])

        # 第一段发出后切走前台，第二段必须在发输入前被输入守卫拒绝
        task = FakeCameraTask(hwnd=555, foreground=True)
        events2 = []
        modules2 = make_win32_mocks(events2, hwnd=555)

        def drop_focus_on_pause(seconds):
            task.sleeps.append(seconds)
            if len(task.sleeps) == 2:
                task.hwnd_obj._foreground = False

        task._safe_sleep = drop_focus_on_pause
        with mock.patch.dict(sys.modules, modules2):
            with self.assertRaises(TaskDisabledException):
                task.turn_camera_horizontal(1800)
        mouse_deltas = [ev[2] for ev in events2 if ev[0] == "mouse_event"]
        self.assertEqual(mouse_deltas, [951])

    def test_fails_closed_on_set_cursor_error_or_tiny_client_rect(self):
        events = []
        task = FakeCameraTask(hwnd=555, size=(1920, 1080))
        modules = make_win32_mocks(
            events, hwnd=555,
            set_cursor_side_effect=lambda pt: (_ for _ in ()).throw(OSError("uipi")),
        )
        with mock.patch.dict(sys.modules, modules):
            self.assertFalse(task.turn_camera_horizontal(600))
        self.assertEqual(events, [])
        self.assertTrue(any("归中鼠标到游戏窗口失败" in line for line in task.logs))

        task_min = FakeCameraTask(hwnd=555, size=(0, 0))
        modules_min = make_win32_mocks(events, hwnd=555, size=(0, 0))
        with mock.patch.dict(sys.modules, modules_min):
            self.assertFalse(task_min.turn_camera_horizontal(600))
        self.assertEqual(events, [])

    def test_logs_warning_when_anchor_or_dest_covered_by_other_window(self):
        events = []
        task = FakeCameraTask(hwnd=555, size=(1920, 1080))
        modules = make_win32_mocks(events, hwnd=555, window_from_point=lambda pt: 999)
        with mock.patch.dict(sys.modules, modules):
            self.assertTrue(task.turn_camera_horizontal(600))
        self.assertTrue(any("存在其他窗口(hwnd=999)" in line for line in task.logs))

    def test_stub_without_hwnd_delegates_to_move_mouse_relative(self):
        task = FakeCameraTask(hwnd=0)
        with mock.patch.object(task, "move_mouse_relative", return_value=True) as mock_move:
            self.assertTrue(task.turn_camera_horizontal(1800))
            self.assertTrue(task.turn_camera_horizontal(0))
        mock_move.assert_called_once_with(1800, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
