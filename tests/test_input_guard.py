"""输入守卫纯逻辑与 GameTaskBase 接线测试（不连真实游戏窗口）。"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import BaseTask, TaskDisabledException
from tasks.game_base import GameTaskBase
from tasks.input_guard import GuardDecision, InputGuard, held_user_controls


class FakeHwnd:
    def __init__(self, hwnd=0, foreground=True):
        self.hwnd = hwnd
        self._foreground = foreground
        self.bring_to_front_calls = 0

    def is_foreground(self):
        return self._foreground

    def bring_to_front(self):
        self.bring_to_front_calls += 1


class FakeTask(GameTaskBase):
    def __init__(self, hwnd=0, foreground=True, stopped=False):
        self.config = {}
        self.logs = []
        self._executor = SimpleNamespace(
            exit_event=SimpleNamespace(is_set=lambda: stopped),
            paused=False,
            device_manager=SimpleNamespace(hwnd_window=FakeHwnd(hwnd, foreground)),
        )

    def log_info(self, message):
        self.logs.append(str(message))


class InputGuardTest(unittest.TestCase):
    def test_allow_when_all_checks_pass(self):
        guard = InputGuard(stopped=lambda: False, foreground=lambda: True,
                           user_controls=lambda: (), window_identity=lambda: True)
        decision = guard.check()
        self.assertTrue(decision.ok)
        self.assertEqual(decision.code, "")

    def test_each_condition_denies(self):
        cases = [
            (dict(stopped=lambda: True, foreground=lambda: True), "stopped"),
            (dict(stopped=lambda: False, foreground=lambda: False), "not_foreground"),
            (dict(stopped=lambda: False, foreground=lambda: True, window_identity=lambda: False),
             "window_changed"),
            (dict(stopped=lambda: False, foreground=lambda: True, user_controls=lambda: ("Ctrl",)),
             "user_busy"),
        ]
        for kwargs, code in cases:
            with self.subTest(code=code):
                decision = InputGuard(**kwargs).check()
                self.assertFalse(decision.ok)
                self.assertEqual(decision.code, code)
                self.assertTrue(decision.detail)

    def test_probe_exception_fails_closed(self):
        def boom():
            raise RuntimeError("probe failed")

        decision = InputGuard(stopped=boom, foreground=lambda: True).check()
        self.assertFalse(decision.ok)
        self.assertEqual(decision.code, "guard_error")
        decision = InputGuard(stopped=lambda: False, foreground=lambda: True,
                              user_controls=boom).check()
        self.assertFalse(decision.ok)
        self.assertEqual(decision.code, "guard_error")

    def test_helpers(self):
        self.assertTrue(GuardDecision.allow().ok)
        self.assertFalse(GuardDecision.deny("x", "y").ok)

    def test_held_user_controls_reads_async_state(self):
        class User32:
            @staticmethod
            def GetAsyncKeyState(vk):
                return 0x8000 if vk == 0x11 else 0

        fake_windll = SimpleNamespace(user32=User32)
        with mock.patch("ctypes.windll", fake_windll, create=True):
            self.assertEqual(held_user_controls(), ("Ctrl",))


class GameTaskGuardTest(unittest.TestCase):
    def test_click_denied_when_not_foreground_does_not_send(self):
        task = FakeTask(foreground=False)
        with mock.patch.object(BaseTask, "click") as raw_click:
            with self.assertRaises(TaskDisabledException) as ctx:
                task.click(10, 20)
        self.assertIn("not_foreground", str(ctx.exception))
        raw_click.assert_not_called()

    def test_click_allowed_calls_base(self):
        task = FakeTask()
        with mock.patch.object(BaseTask, "click", return_value="sent") as raw_click:
            self.assertEqual(task.click(10, 20), "sent")
        raw_click.assert_called_once()
        self.assertEqual(raw_click.call_args.args, (10, 20))

    def test_stopped_task_denied(self):
        task = FakeTask(stopped=True)
        with mock.patch.object(BaseTask, "send_key") as raw_key:
            with self.assertRaises(TaskDisabledException) as ctx:
                task.send_key("esc")
        self.assertIn("stopped", str(ctx.exception))
        raw_key.assert_not_called()

    def test_user_holding_key_denied(self):
        task = FakeTask(hwnd=12345)
        task._user_controls_probe = lambda: ("Ctrl",)
        task._window_identity_ok = lambda: True
        with mock.patch.object(BaseTask, "click") as raw_click:
            with self.assertRaises(TaskDisabledException) as ctx:
                task.click(10, 20)
        self.assertIn("user_busy", str(ctx.exception))
        raw_click.assert_not_called()

    def test_send_key_down_is_guarded_but_key_up_is_not_blocked(self):
        task = FakeTask(foreground=False)
        with mock.patch.object(BaseTask, "send_key_down") as raw_down:
            with self.assertRaises(TaskDisabledException):
                task.send_key_down("w")
        raw_down.assert_not_called()
        with mock.patch.object(BaseTask, "send_key_up", return_value="up") as raw_up:
            self.assertEqual(task.send_key_up("w"), "up")
        raw_up.assert_called_once_with("w", after_sleep=0)

    def test_window_identity_mismatch_denies(self):
        task = FakeTask()
        task._window_identity = (555, 1234, 1920, 1080)
        fake_gui = SimpleNamespace(
            IsWindow=lambda hwnd: True,
            GetClientRect=lambda hwnd: (0, 0, 1920, 1080),
        )
        fake_process = SimpleNamespace(GetWindowThreadProcessId=lambda hwnd: (1, 1234))
        with mock.patch.dict(sys.modules, {"win32gui": fake_gui, "win32process": fake_process}):
            self.assertTrue(task._window_identity_ok())
            fake_process.GetWindowThreadProcessId = lambda hwnd: (1, 9999)
            self.assertFalse(task._window_identity_ok())
            fake_process.GetWindowThreadProcessId = lambda hwnd: (1, 1234)
            fake_gui.GetClientRect = lambda hwnd: (0, 0, 1280, 720)
            self.assertFalse(task._window_identity_ok())

    def test_capture_and_verify_window_identity(self):
        task = FakeTask(hwnd=555)
        fake_gui = SimpleNamespace(
            IsWindow=lambda hwnd: True,
            GetClientRect=lambda hwnd: (0, 0, 1920, 1080),
        )
        fake_process = SimpleNamespace(GetWindowThreadProcessId=lambda hwnd: (1, 1234))
        with mock.patch.dict(sys.modules, {"win32gui": fake_gui, "win32process": fake_process}):
            task._capture_window_identity()
            self.assertEqual(task._window_identity, (555, 1234, 1920, 1080))
            self.assertTrue(task._window_identity_ok())

    def test_single_game_window_check(self):
        task = FakeTask()
        task.config = {"Game Exe": "SilverPalaceClient-Win64-Shipping.exe"}
        with mock.patch("tasks.game_base.process_guard.visible_windows_for_exe",
                        return_value=[(1, 10), (2, 20)]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._ensure_single_game_window()
        self.assertIn("多个有效游戏窗口", str(ctx.exception))
        with mock.patch("tasks.game_base.process_guard.visible_windows_for_exe",
                        return_value=[(1, 10)]):
            task._ensure_single_game_window()


if __name__ == "__main__":
    unittest.main(verbosity=2)