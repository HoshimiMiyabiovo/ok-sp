"""前景窗口守卫测试（离线，不碰真实窗口）。

复现 2026-12-25 实机：启动器隐藏窗口占着前台（GetForegroundWindow 返回不可见的 Qt 窗口），
ok 的 bring_to_front(SetForegroundWindow) 与 AttachThreadInput 兜底都被拒；Pynput 非前台时
TaskExecutor.sleep 只空转不计时导致 next_frame() 永久阻塞。验证：
- 隐藏前台窗口识别；
- force_foreground 的常规 → Alt 解锁 → AttachThreadInput → 最小化还原 兜底顺序；
- GameTaskBase._ensure_foreground 强切重试、超时走失败出口、绝不进入 next_frame；
- GameTaskBase.next_frame 取帧前自动确保前台。
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import TaskDisabledException
from tasks import foreground_guard
from tasks.game_base import (
    GameTaskBase, FOREGROUND_SWITCH_TIMEOUT, WINDOW_VISIBLE_TIMEOUT,
)


class HiddenForegroundTest(unittest.TestCase):
    def test_hidden_foreground_detected(self):
        with mock.patch.object(foreground_guard, "get_foreground_hwnd", return_value=134852), \
                mock.patch.object(foreground_guard, "window_visible", return_value=False):
            self.assertEqual(foreground_guard.hidden_foreground_hwnd(), 134852)
            self.assertFalse(foreground_guard.is_front(1247946))

    def test_visible_foreground_is_not_hidden(self):
        with mock.patch.object(foreground_guard, "get_foreground_hwnd", return_value=1247946), \
                mock.patch.object(foreground_guard, "window_visible", return_value=True):
            self.assertEqual(foreground_guard.hidden_foreground_hwnd(), 0)
            self.assertTrue(foreground_guard.is_front(1247946))

    def test_no_foreground_window(self):
        with mock.patch.object(foreground_guard, "get_foreground_hwnd", return_value=0):
            self.assertEqual(foreground_guard.hidden_foreground_hwnd(), 0)
            self.assertFalse(foreground_guard.is_front(1247946))


class ForceForegroundTest(unittest.TestCase):
    GAME = 0xABCD
    LAUNCHER_HIDDEN = 0x20E44

    def test_already_front_short_circuits(self):
        with mock.patch.object(foreground_guard, "get_foreground_hwnd", return_value=self.GAME), \
                mock.patch.object(foreground_guard, "window_visible", return_value=True), \
                mock.patch.object(foreground_guard, "_try_basic") as basic, \
                mock.patch.object(foreground_guard, "_try_alt") as alt:
            self.assertTrue(foreground_guard.force_foreground(self.GAME))
        basic.assert_not_called()
        alt.assert_not_called()

    def test_no_hwnd_returns_false(self):
        self.assertFalse(foreground_guard.force_foreground(0))

    def test_hidden_foreground_falls_back_to_alt_unlock(self):
        """实机复现：常规置顶被隐藏前台窗口挡住，Alt 解锁后成功。"""
        state = {"fg": self.LAUNCHER_HIDDEN}
        calls = []

        def basic(hwnd):
            calls.append("basic")
            return False

        def alt(hwnd):
            calls.append("alt")
            state["fg"] = hwnd
            return True

        with mock.patch.object(foreground_guard, "get_foreground_hwnd",
                               side_effect=lambda: state["fg"]), \
                mock.patch.object(foreground_guard, "window_visible",
                                  side_effect=lambda hwnd: hwnd == self.GAME), \
                mock.patch.object(foreground_guard, "_try_basic", side_effect=basic), \
                mock.patch.object(foreground_guard, "_try_alt", side_effect=alt), \
                mock.patch.object(foreground_guard, "_try_attach") as attach, \
                mock.patch.object(foreground_guard, "_try_restore") as restore:
            self.assertTrue(foreground_guard.force_foreground(self.GAME))
        self.assertEqual(calls, ["basic", "alt"])
        attach.assert_not_called()
        restore.assert_not_called()

    def test_attach_and_restore_are_tried_in_order(self):
        state = {"fg": self.LAUNCHER_HIDDEN}
        calls = []

        def attach(hwnd):
            calls.append("attach")
            return False

        def restore(hwnd):
            calls.append("restore")
            state["fg"] = hwnd
            return True

        with mock.patch.object(foreground_guard, "get_foreground_hwnd",
                               side_effect=lambda: state["fg"]), \
                mock.patch.object(foreground_guard, "window_visible",
                                  side_effect=lambda hwnd: hwnd == self.GAME), \
                mock.patch.object(foreground_guard, "_try_basic", return_value=False), \
                mock.patch.object(foreground_guard, "_try_alt", return_value=False), \
                mock.patch.object(foreground_guard, "_try_attach", side_effect=attach), \
                mock.patch.object(foreground_guard, "_try_restore", side_effect=restore):
            self.assertTrue(foreground_guard.force_foreground(self.GAME))
        self.assertEqual(calls, ["attach", "restore"])

    def test_all_attempts_fail_retries_and_returns_false(self):
        with mock.patch.object(foreground_guard, "get_foreground_hwnd",
                               return_value=self.LAUNCHER_HIDDEN), \
                mock.patch.object(foreground_guard, "window_visible",
                                  side_effect=lambda hwnd: hwnd == self.GAME), \
                mock.patch.object(foreground_guard, "_try_basic", return_value=False) as basic, \
                mock.patch.object(foreground_guard, "_try_alt", return_value=False) as alt, \
                mock.patch.object(foreground_guard, "_try_attach", return_value=False), \
                mock.patch.object(foreground_guard, "_try_restore", return_value=False):
            self.assertFalse(foreground_guard.force_foreground(self.GAME, attempts=2, settle=0))
        self.assertEqual(basic.call_count, 2)
        self.assertEqual(alt.call_count, 2)

    def test_action_exception_is_swallowed(self):
        state = {"fg": self.LAUNCHER_HIDDEN}

        def alt(hwnd):
            state["fg"] = hwnd
            return True

        with mock.patch.object(foreground_guard, "get_foreground_hwnd",
                               side_effect=lambda: state["fg"]), \
                mock.patch.object(foreground_guard, "window_visible",
                                  side_effect=lambda hwnd: hwnd == self.GAME), \
                mock.patch.object(foreground_guard, "_try_basic",
                                  side_effect=RuntimeError("boom")), \
                mock.patch.object(foreground_guard, "_try_alt", side_effect=alt):
            self.assertTrue(foreground_guard.force_foreground(self.GAME))


class Win32AttemptTest(unittest.TestCase):
    """Alt 按键必须成对按下/抬起（异常也要抬起）；AttachThreadInput 必须配对 detach。"""

    class FakeApi:
        def __init__(self):
            self.key_events = []
            self.attach_calls = []
            self.current_thread = 11

        def keybd_event(self, vk, scan, flags, extra):
            self.key_events.append((vk, flags))

        def GetCurrentThreadId(self):
            return self.current_thread

        def GetWindowThreadProcessId(self, hwnd, pid_ptr):
            return 77

        def AttachThreadInput(self, attach_to, attach, enable):
            self.attach_calls.append((attach_to, attach, bool(enable)))
            return 1

    def test_alt_key_is_released_even_when_bring_fails(self):
        api = self.FakeApi()
        with mock.patch.object(foreground_guard, "_api", return_value=api), \
                mock.patch.object(foreground_guard, "_bring_and_set",
                                  side_effect=RuntimeError("denied")):
            with self.assertRaises(RuntimeError):
                foreground_guard._try_alt(0x123)
        self.assertEqual(api.key_events[0], (foreground_guard.VK_MENU, 0))
        self.assertEqual(api.key_events[-1],
                         (foreground_guard.VK_MENU, foreground_guard.KEYEVENTF_KEYUP))

    def test_attach_detaches_after_attempt(self):
        api = self.FakeApi()
        with mock.patch.object(foreground_guard, "_api", return_value=api), \
                mock.patch.object(foreground_guard, "get_foreground_hwnd", return_value=0x99), \
                mock.patch.object(foreground_guard, "_bring_and_set", return_value=False):
            foreground_guard._try_attach(0x123)
        self.assertEqual(api.attach_calls, [(77, 11, True), (77, 11, False)])

    def test_describe_foreground_marks_hidden_window(self):
        with mock.patch.object(foreground_guard, "get_foreground_hwnd", return_value=134852), \
                mock.patch.object(foreground_guard, "window_title", return_value="白银之城"), \
                mock.patch.object(foreground_guard, "window_pid", return_value=6072), \
                mock.patch.object(foreground_guard, "window_visible",
                                  side_effect=lambda hwnd: hwnd == 1247946):
            text = foreground_guard.describe_foreground(1247946)
        self.assertIn("hwnd=134852", text)
        self.assertIn("可见=False", text)
        self.assertIn("目标游戏 hwnd=1247946", text)

    def test_try_restore_skips_invisible_window(self):
        with mock.patch.object(foreground_guard, "window_visible", return_value=False), \
                mock.patch.object(foreground_guard, "_api") as api_mock:
            self.assertFalse(foreground_guard._try_restore(0x123))
        api_mock.assert_not_called()


class FakeHwndWindow:
    def __init__(self, front=False, hwnd=0x100):
        self.hwnd = hwnd
        self.front = front
        self.bring_calls = 0

    def is_foreground(self):
        return self.front

    def bring_to_front(self):
        self.bring_calls += 1
        return False


class FakeForegroundTask(GameTaskBase):
    """只实现 _ensure_foreground / next_frame 需要的字段，不启动 ok 运行时。"""

    def __init__(self, window, frame=None):
        self.config = {}
        self._executor = SimpleNamespace(_frame=frame)
        self._window = window
        # 已绑定真实窗口（_capture_window_identity 的产物）：_ensure_foreground 才会做前台约束
        self._window_identity = (window.hwnd, 1234, 1920, 1080)
        self.logs = []
        self.sleeps = []
        self.evidence = None

    @property
    def hwnd(self):
        return self._window

    def log_info(self, message):
        self.logs.append(str(message))

    def _safe_sleep(self, seconds):
        self.sleeps.append(seconds)

    def _fail_with_evidence(self, reason, screenshot_name="task_failed"):
        self.evidence = (reason, screenshot_name)
        raise TaskDisabledException(reason)

    def next_frame(self):
        raise AssertionError("_ensure_foreground 失败时不能进入 next_frame")


class EnsureForegroundTest(unittest.TestCase):
    def _patch_guard(self, force_result=False, hidden=0, visible=True):
        return mock.patch.multiple(
            "tasks.game_base.foreground_guard",
            force_foreground=mock.Mock(return_value=force_result),
            hidden_foreground_hwnd=mock.Mock(return_value=hidden),
            describe_foreground=mock.Mock(return_value="当前前台 hwnd=134852 可见=False"),
            window_visible=mock.Mock(return_value=visible),
        )

    def test_unbound_window_skips_foreground_guard(self):
        """离线识别测试(TaskTestCase)/未绑定窗口：不做前台约束，避免误切真实窗口或空等。"""
        window = FakeHwndWindow(front=False)
        task = FakeForegroundTask(window)
        task._window_identity = None
        forced = mock.Mock(return_value=True)
        with mock.patch.object(foreground_guard, "force_foreground", forced):
            self.assertTrue(task._ensure_foreground())
        forced.assert_not_called()
        self.assertEqual(task.logs, [])

    def test_already_foreground_does_nothing(self):
        window = FakeHwndWindow(front=True)
        task = FakeForegroundTask(window)
        forced = mock.Mock(return_value=True)
        with mock.patch.object(foreground_guard, "force_foreground", forced), \
                mock.patch.object(foreground_guard, "hidden_foreground_hwnd", return_value=0):
            self.assertTrue(task._ensure_foreground())
        forced.assert_not_called()
        self.assertEqual(task.logs, [])
        self.assertEqual(window.bring_calls, 0)

    def test_hidden_foreground_logged_and_force_foreground_called(self):
        window = FakeHwndWindow(front=False)

        def forced(hwnd):
            window.front = True
            return True

        task = FakeForegroundTask(window)
        forced_mock = mock.Mock(side_effect=forced)
        with mock.patch.object(foreground_guard, "force_foreground", forced_mock), \
                mock.patch.object(foreground_guard, "hidden_foreground_hwnd", return_value=134852), \
                mock.patch.object(foreground_guard, "describe_foreground", return_value="desc"), \
                mock.patch.object(foreground_guard, "window_visible", return_value=True):
            self.assertTrue(task._ensure_foreground())
        forced_mock.assert_called_once_with(0x100)
        self.assertTrue(any("将游戏窗口切换到前台" in m for m in task.logs))
        self.assertTrue(any("检测到隐藏窗口占着前台" in m and "134852" in m for m in task.logs))
        self.assertTrue(any("游戏窗口已在前台" in m for m in task.logs))

    def test_timeout_raises_without_next_frame(self):
        window = FakeHwndWindow(front=False)
        task = FakeForegroundTask(window, frame=None)
        clock = {"now": 0.0}

        def sleep(seconds):
            task.sleeps.append(seconds)
            clock["now"] += FOREGROUND_SWITCH_TIMEOUT + 1

        task._safe_sleep = sleep
        with self._patch_guard(force_result=False, hidden=0), \
                mock.patch("tasks.game_base.time.time", side_effect=lambda: clock["now"]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._ensure_foreground()
        self.assertIn("无法把游戏窗口切到前台", str(ctx.exception))
        # 没有缓存帧：不调失败取证（避免 self.frame 再次进入卡死的 next_frame）
        self.assertIsNone(task.evidence)
        self.assertTrue(any("切换前台未成功" in m for m in task.logs))

    def test_timeout_with_cached_frame_uses_evidence(self):
        window = FakeHwndWindow(front=False)
        task = FakeForegroundTask(window, frame=object())
        clock = {"now": 0.0}

        def sleep(seconds):
            task.sleeps.append(seconds)
            clock["now"] += FOREGROUND_SWITCH_TIMEOUT + 1

        task._safe_sleep = sleep
        with self._patch_guard(force_result=False, hidden=0), \
                mock.patch("tasks.game_base.time.time", side_effect=lambda: clock["now"]):
            with self.assertRaises(TaskDisabledException):
                task._ensure_foreground()
        self.assertIsNotNone(task.evidence)
        self.assertEqual(task.evidence[1], "foreground_failed")

    def test_force_foreground_exception_is_retried_not_fatal(self):
        window = FakeHwndWindow(front=False)

        def forced(hwnd):
            window.front = True
            return True

        task = FakeForegroundTask(window)
        with mock.patch.multiple(
                "tasks.game_base.foreground_guard",
                force_foreground=mock.Mock(side_effect=[RuntimeError("nope"), True]),
                hidden_foreground_hwnd=mock.Mock(return_value=0),
                describe_foreground=mock.Mock(return_value="desc"),
                window_visible=mock.Mock(return_value=True)):
            self.assertTrue(task._ensure_foreground())
        self.assertTrue(any("强制切换游戏窗口到前台异常" in m for m in task.logs))

    def test_invisible_window_waits_then_forces_foreground(self):
        """12:16 实机回归：刚拉起时窗口 IsWindowVisible=False，应先等其显示再切前台。"""
        window = FakeHwndWindow(front=False, hwnd=0x100)
        task = FakeForegroundTask(window)
        clock = {"now": 0.0}
        state = {"visible_checks": 0}

        def is_visible(hwnd):
            state["visible_checks"] += 1
            if state["visible_checks"] >= 3:
                if hwnd == 0x200:
                    return True
            return False

        def sleep(seconds):
            task.sleeps.append(seconds)
            clock["now"] += 20.0
            window.hwnd = 0x200

        def forced(hwnd):
            window.front = True
            return True

        task._safe_sleep = sleep
        forced_mock = mock.Mock(side_effect=forced)
        with mock.patch.multiple(
                "tasks.game_base.foreground_guard",
                force_foreground=forced_mock,
                hidden_foreground_hwnd=mock.Mock(return_value=0),
                describe_foreground=mock.Mock(return_value="desc"),
                window_visible=mock.Mock(side_effect=is_visible)), \
                mock.patch("tasks.game_base.time.time", side_effect=lambda: clock["now"]):
            self.assertTrue(task._ensure_foreground())
        forced_mock.assert_called_once_with(0x200)
        self.assertTrue(any("等待游戏窗口显示" in m for m in task.logs))
        self.assertTrue(any("游戏窗口已显示" in m for m in task.logs))

    def test_invisible_window_timeout_reports_not_visible(self):
        window = FakeHwndWindow(front=False)
        task = FakeForegroundTask(window, frame=None)
        clock = {"now": 0.0}

        def sleep(seconds):
            task.sleeps.append(seconds)
            clock["now"] += WINDOW_VISIBLE_TIMEOUT + 1

        task._safe_sleep = sleep
        forced_mock = mock.Mock(return_value=False)
        with mock.patch.multiple(
                "tasks.game_base.foreground_guard",
                force_foreground=forced_mock,
                hidden_foreground_hwnd=mock.Mock(return_value=0),
                describe_foreground=mock.Mock(return_value="当前前台 hwnd=134852 可见=False"),
                window_visible=mock.Mock(return_value=False)), \
                mock.patch("tasks.game_base.time.time", side_effect=lambda: clock["now"]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._ensure_foreground()
        self.assertIn("游戏窗口长时间未显示", str(ctx.exception))
        self.assertIn("IsWindowVisible=False", str(ctx.exception))
        forced_mock.assert_not_called()


class RealApiLoadTest(unittest.TestCase):
    """2026-12-27 实机回归：_api() 必须能加载（GetCurrentThreadId 在 kernel32）。"""

    def test_api_loads_on_windows(self):
        if os.name != "nt":
            self.skipTest("Windows only")
        api = foreground_guard._api()
        self.assertTrue(callable(getattr(api, "GetCurrentThreadId", None)))
        self.assertIsInstance(int(api.GetCurrentThreadId()), int)
        self.assertIsInstance(foreground_guard.get_foreground_hwnd(), int)
        self.assertFalse(foreground_guard.window_visible(0))
        self.assertFalse(foreground_guard.window_visible(0x7FFFFFF0))
        # 不抛异常且能给出可读诊断（旧实现在这里因 AttributeError 退化成「没有前台窗口」）
        self.assertIsInstance(foreground_guard.describe_foreground(0x7FFFFFF0), str)


class NextFrameGuardTest(unittest.TestCase):
    """2026-12-25：next_frame() 在所有取帧入口前自动确保前台（实现在 GameTaskBase）。"""

    def test_next_frame_ensures_foreground_first(self):
        events = []

        class Task(GameTaskBase):
            def __init__(self):
                self._executor = SimpleNamespace(next_frame=lambda: events.append("frame") or "F")

            def _ensure_foreground(self):
                events.append("foreground")
                return True

        self.assertEqual(Task().next_frame(), "F")
        self.assertEqual(events, ["foreground", "frame"])

    def test_next_frame_stops_when_foreground_cannot_be_ensured(self):
        class Task(GameTaskBase):
            def __init__(self):
                self._executor = SimpleNamespace(
                    next_frame=mock.Mock(side_effect=AssertionError("must not fetch frame")))

            def _ensure_foreground(self):
                raise TaskDisabledException("no foreground")

        with self.assertRaises(TaskDisabledException):
            Task().next_frame()
        self.assertFalse(Task()._executor.next_frame.called)


if __name__ == "__main__":
    unittest.main()
