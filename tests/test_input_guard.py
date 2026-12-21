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
from tasks.combat.base_task import BaseCombatTask
from tasks.game_base import GameTaskBase
from tasks.input_guard import GuardDecision, InputGuard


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
                           window_identity=lambda: True)
        decision = guard.check()
        self.assertTrue(decision.ok)
        self.assertEqual(decision.code, "")

    def test_each_condition_denies(self):
        cases = [
            (dict(stopped=lambda: True, foreground=lambda: True), "stopped"),
            (dict(stopped=lambda: False, foreground=lambda: False), "not_foreground"),
            (dict(stopped=lambda: False, foreground=lambda: True, window_identity=lambda: False),
             "window_changed"),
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
        decision = InputGuard(stopped=lambda: False, foreground=boom).check()
        self.assertFalse(decision.ok)
        self.assertEqual(decision.code, "guard_error")

    def test_helpers(self):
        self.assertTrue(GuardDecision.allow().ok)
        self.assertFalse(GuardDecision.deny("x", "y").ok)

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

    def test_external_held_mouse_and_keys_do_not_stop_foreground_game(self):
        # 2026-12-20 实机 08:37:03：脚本只发右键化解，外部左键被按住触发 user_busy 把一条龙停了。
        # 使用者口径：只要前台仍是游戏窗口就继续打，不再因外部按键/鼠标停止。
        task = FakeTask(hwnd=12345)
        task._window_identity_ok = lambda: True

        class User32:
            @staticmethod
            def GetAsyncKeyState(vk):
                return 0x8000

        fake_windll = SimpleNamespace(user32=User32)
        with mock.patch.object(BaseTask, "click") as raw_click:
            raw_click.return_value = "sent"
            with mock.patch("ctypes.windll", fake_windll, create=True):
                self.assertEqual(task.click(10, 20), "sent")
        raw_click.assert_called_once()

    def test_send_key_down_is_guarded_but_key_up_is_not_blocked(self):
        task = FakeTask(foreground=False)
        with mock.patch.object(BaseTask, "send_key_down") as raw_down:
            with self.assertRaises(TaskDisabledException):
                task.send_key_down("w")
        raw_down.assert_not_called()
        with mock.patch.object(BaseTask, "send_key_up", return_value="up") as raw_up:
            self.assertEqual(task.send_key_up("w"), "up")
        raw_up.assert_called_once_with("w", after_sleep=0)

    def test_move_mouse_relative_is_guarded(self):
        task = FakeTask(foreground=False)
        with mock.patch("tasks.game_base.send_relative_mouse_move") as raw_move:
            with self.assertRaises(TaskDisabledException) as ctx:
                task.move_mouse_relative(120)
        self.assertIn("not_foreground", str(ctx.exception))
        raw_move.assert_not_called()
        task2 = FakeTask()
        with mock.patch("tasks.game_base.send_relative_mouse_move", return_value=True) as raw_move:
            self.assertTrue(task2.move_mouse_relative(120, 0))
        raw_move.assert_called_once_with(120, 0)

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


class DelegatedRunGuardTest(unittest.TestCase):
    """AutoStartGameTask 同步调起未入队的 LauncherTask 时，输入守卫不能误判 stopped。"""

    def test_delegated_task_runs_under_enabled_host_task(self):
        from tasks.game_base import delegated_task_run

        task = FakeTask()
        task._enabled = False
        host = SimpleNamespace(_enabled=True, name="AutoStartGameTask")
        task._executor.current_task = host
        self.assertTrue(task._is_task_stopped())  # 未委派时：未启用实例按停止处理
        with delegated_task_run(task):
            self.assertFalse(task._is_task_stopped())
            with mock.patch.object(BaseTask, "click", return_value="sent") as raw_click:
                self.assertEqual(task.click(10, 20), "sent")
            raw_click.assert_called_once()
        self.assertTrue(task._is_task_stopped())
        # 嵌套/异常退出都会还原标记
        with mock.patch.object(task, "_is_task_stopped", wraps=task._is_task_stopped):
            try:
                with delegated_task_run(task):
                    raise RuntimeError("boom")
            except RuntimeError:
                pass
        self.assertEqual(task._delegated_call_depth, 0)

    def test_delegated_task_stops_when_host_disabled_or_missing(self):
        from tasks.game_base import delegated_task_run

        task = FakeTask()
        task._enabled = False
        task._executor.current_task = SimpleNamespace(_enabled=False)
        with delegated_task_run(task):
            self.assertTrue(task._is_task_stopped())

        task2 = FakeTask()
        task2._enabled = False
        with delegated_task_run(task2):
            self.assertTrue(task2._is_task_stopped())  # 无当前任务上下文：fail-closed
        task2._executor.current_task = SimpleNamespace(_enabled=True)
        task2._executor.paused = True
        with delegated_task_run(task2):
            self.assertTrue(task2._is_task_stopped())

    def test_current_task_disabled_stops_even_no_delegation(self):
        task = FakeTask()
        task._enabled = True
        task._executor.current_task = SimpleNamespace(_enabled=False)
        self.assertTrue(task._is_task_stopped())


class FakeCombatGuardTask(BaseCombatTask):
    """只验证 BaseCombatTask（自动战斗/一条龙）的输入也走 GameTaskBase 守卫。"""

    def __init__(self, foreground=True):
        self.config = {}
        self.logs = []
        self._enabled = True
        self._executor = SimpleNamespace(
            exit_event=SimpleNamespace(is_set=lambda: False),
            paused=False,
            device_manager=SimpleNamespace(hwnd_window=FakeHwnd(0, foreground)),
        )
        self._init_combat_state()

    def log_info(self, message):
        self.logs.append(str(message))


class CombatInputGuardTest(unittest.TestCase):
    def test_combat_click_send_key_and_mouse_down_are_guarded(self):
        task = FakeCombatGuardTask(foreground=False)
        with mock.patch.object(BaseTask, "click") as raw_click, \
                mock.patch.object(BaseTask, "send_key") as raw_key, \
                mock.patch.object(BaseTask, "mouse_down") as raw_down, \
                mock.patch.object(BaseTask, "mouse_up", return_value="up") as raw_up:
            for call in (lambda: task.click(10, 20), lambda: task.send_key("e"),
                         lambda: task.mouse_down()):
                with self.assertRaises(TaskDisabledException) as ctx:
                    call()
                self.assertIn("not_foreground", str(ctx.exception))
            raw_click.assert_not_called()
            raw_key.assert_not_called()
            raw_down.assert_not_called()
            # 松开鼠标与松开按键同口径：不拦截，保证按下后能放开
            self.assertEqual(task.mouse_up(), "up")
            raw_up.assert_called_once_with(name=None, key="left")

    def test_combat_input_allowed_when_foreground(self):
        task = FakeCombatGuardTask(foreground=True)
        with mock.patch.object(BaseTask, "click", return_value="sent") as raw_click:
            self.assertEqual(task.click(10, 20), "sent")
        raw_click.assert_called_once()

    def test_combat_continues_when_external_mouse_buttons_are_held(self):
        task = FakeCombatGuardTask(foreground=True)

        class User32:
            @staticmethod
            def GetAsyncKeyState(vk):
                return 0x8000

        fake_windll = SimpleNamespace(user32=User32)
        with mock.patch("ctypes.windll", fake_windll, create=True), \
                mock.patch.object(BaseTask, "click", return_value="sent") as raw_click, \
                mock.patch.object(BaseTask, "send_key", return_value="sent") as raw_key:
            self.assertEqual(task.click(10, 20, key="right"), "sent")
            self.assertEqual(task.send_key("e"), "sent")
        raw_click.assert_called_once()
        raw_key.assert_called_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)
