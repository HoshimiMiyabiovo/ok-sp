"""启动链路新增安全逻辑测试：僵尸进程、TapTap 兜底、人工处理等待。"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import TaskDisabledException
from tasks import game_env
from tasks.launcher import LAUNCHER_UI_EXE, LAUNCHER_UI_TIMEOUT, AutoStartGameTask, LauncherTask
from tasks.process_guard import ZombieProcess


class FakeExecutor:
    def __init__(self):
        self.check_enabled_calls = 0
        self.device_manager = SimpleNamespace(
            hwnd_window=SimpleNamespace(is_foreground=lambda: True, bring_to_front=lambda: None))

    def check_enabled(self):
        self.check_enabled_calls += 1


class FakeLauncher(LauncherTask):
    """config = 任务配置；global_config = 设置页「Game Install」（安装项都在这里）。"""

    def __init__(self, config=None, global_config=None):
        self.config = dict(config or {})
        self.global_config = dict(global_config or {})
        self._executor = FakeExecutor()
        self.logs = []

    def get_global_config(self, option):
        if option != game_env.GAME_INSTALL_NAME:
            raise RuntimeError(f"Can not find global config {option}")
        return self.global_config

    def log_info(self, message):
        self.logs.append(str(message))


def zombie(pid=42):
    return ZombieProcess(pid=pid, name="SilverPalaceClient-Win64-Shipping.exe",
                         age_seconds=120.0, cpu_delta_ms=0.5,
                         has_visible_window=False, responding=False)


class ZombieProcessTest(unittest.TestCase):
    def test_no_process_returns_none(self):
        task = FakeLauncher()
        with mock.patch.object(task, "_find_processes", return_value=[]):
            self.assertIsNone(task._check_existing_game_process())

    def test_zombie_blocks_by_default_with_clear_message(self):
        task = FakeLauncher()
        proc = SimpleNamespace(pid=42)
        with mock.patch.object(task, "_find_processes", return_value=[proc]), \
                mock.patch("tasks.launcher.process_guard.detect_zombie_processes",
                           return_value=[zombie(42)]) as detect:
            with self.assertRaises(TaskDisabledException) as ctx:
                task._check_existing_game_process()
        message = str(ctx.exception)
        self.assertIn("僵尸游戏进程", message)
        self.assertIn("Clean Zombie Processes", message)
        self.assertIn("Game Install", message)
        self.assertIn("PID 42", message)
        detect.assert_called_once()

    def test_zombie_cleaned_when_enabled_then_none_left(self):
        task = FakeLauncher(global_config={"Clean Zombie Processes": True})
        proc = SimpleNamespace(pid=42)
        with mock.patch.object(task, "_find_processes", return_value=[proc]), \
                mock.patch("tasks.launcher.process_guard.detect_zombie_processes",
                           return_value=[zombie(42)]), \
                mock.patch("tasks.launcher.process_guard.terminate_process",
                           return_value=True) as terminate:
            self.assertIsNone(task._check_existing_game_process())
        terminate.assert_called_once_with(42)
        self.assertTrue(any("已结束僵尸进程 PID 42" in line for line in task.logs))

    def test_zombie_cleaned_but_live_process_returned(self):
        task = FakeLauncher(global_config={"Clean Zombie Processes": True})
        dead = SimpleNamespace(pid=42)
        live = SimpleNamespace(pid=43)
        with mock.patch.object(task, "_find_processes", return_value=[dead, live]), \
                mock.patch("tasks.launcher.process_guard.detect_zombie_processes",
                           return_value=[zombie(42)]), \
                mock.patch("tasks.launcher.process_guard.terminate_process",
                           return_value=True):
            self.assertIs(task._check_existing_game_process(), live)

    def test_zombie_terminate_failure_raises(self):
        task = FakeLauncher(global_config={"Clean Zombie Processes": True})
        proc = SimpleNamespace(pid=42)
        with mock.patch.object(task, "_find_processes", return_value=[proc]), \
                mock.patch("tasks.launcher.process_guard.detect_zombie_processes",
                           return_value=[zombie(42)]), \
                mock.patch("tasks.launcher.process_guard.terminate_process",
                           return_value=False):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._check_existing_game_process()
        self.assertIn("无法结束", str(ctx.exception))

    def test_autostart_propagates_zombie_error_and_aborts_batch(self):
        launcher = FakeLauncher()
        launcher._check_existing_game_process = mock.Mock(
            side_effect=TaskDisabledException("检测到疑似僵尸游戏进程"))

        class FakeAuto(AutoStartGameTask):
            def __init__(self, target):
                self.target = target
                self.logs = []
                self.aborted = False

            def get_task_by_class(self, cls):
                return self.target

            def log_info(self, message):
                self.logs.append(str(message))

            def _abort_pending_tasks(self):
                self.aborted = True

        task = FakeAuto(launcher)
        with mock.patch("tasks.launcher.is_admin", return_value=True):
            with self.assertRaises(TaskDisabledException):
                task.run()
        self.assertTrue(task.aborted)


class AutoStartDelegationTest(unittest.TestCase):
    def test_autostart_marks_launcher_run_as_delegated(self):
        """AutoStartGameTask 调 LauncherTask.run() 期间必须带委派标记，否则输入守卫拒绝点击。"""

        seen = {}

        class ProbeLauncher:
            _enabled = False

            def _check_existing_game_process(self):
                return None

            def run(self):
                seen["depth"] = getattr(self, "_delegated_call_depth", 0)

        launcher = ProbeLauncher()

        class FakeAuto(AutoStartGameTask):
            def __init__(self, target):
                self.target = target
                self.logs = []
                self.aborted = False

            def get_task_by_class(self, cls):
                return self.target

            def log_info(self, message):
                self.logs.append(str(message))

            def _abort_pending_tasks(self):
                self.aborted = True

        task = FakeAuto(launcher)
        with mock.patch("tasks.launcher.is_admin", return_value=True):
            task.run()
        self.assertEqual(seen.get("depth"), 1)
        self.assertEqual(getattr(launcher, "_delegated_call_depth", 0), 0)
        self.assertFalse(task.aborted)

    def test_autostart_delegation_cleared_after_failure(self):
        class FailingLauncher:
            def _check_existing_game_process(self):
                return None

            def run(self):
                raise TaskDisabledException("boom")

        launcher = FailingLauncher()

        class FakeAuto(AutoStartGameTask):
            def __init__(self, target):
                self.target = target
                self.aborted = False

            def get_task_by_class(self, cls):
                return self.target

            def log_info(self, message):
                pass

            def _abort_pending_tasks(self):
                self.aborted = True

        task = FakeAuto(launcher)
        with mock.patch("tasks.launcher.is_admin", return_value=True):
            with self.assertRaises(TaskDisabledException):
                task.run()
        self.assertTrue(task.aborted)
        self.assertEqual(getattr(launcher, "_delegated_call_depth", 0), 0)


class TapTapFallbackTest(unittest.TestCase):
    def test_unresolved_launcher_falls_back_to_taptap(self):
        task = FakeLauncher()
        with mock.patch.object(task, "_check_existing_game_process", return_value=None), \
                mock.patch.object(task, "_start_launcher",
                                  side_effect=TaskDisabledException("找不到白银之城启动器")), \
                mock.patch.object(task, "_start_via_tap_tap") as tap, \
                mock.patch.object(task, "_wait_process", return_value=True) as wait:
            task._launch_from_launcher()
        tap.assert_called_once()
        wait.assert_called_once()
        self.assertEqual(wait.call_args.args[0], task._game_exe())
        self.assertTrue(any("TapTap" in line for line in task.logs))

    def test_configured_launcher_path_does_not_fall_back(self):
        task = FakeLauncher(global_config={"Launcher Path": r"D:\\NoSuchDir\\Launcher.exe"})
        with mock.patch.object(task, "_check_existing_game_process", return_value=None), \
                mock.patch.object(task, "_start_launcher",
                                  side_effect=TaskDisabledException("配置的启动器路径不存在")), \
                mock.patch.object(task, "_start_via_tap_tap") as tap:
            with self.assertRaises(TaskDisabledException):
                task._launch_from_launcher()
        tap.assert_not_called()

    def test_taptap_can_be_disabled(self):
        task = FakeLauncher(global_config={"Allow TapTap Shortcut": False})
        with mock.patch.object(task, "_check_existing_game_process", return_value=None), \
                mock.patch.object(task, "_start_launcher",
                                  side_effect=TaskDisabledException("找不到启动器")), \
                mock.patch.object(task, "_start_via_tap_tap") as tap:
            with self.assertRaises(TaskDisabledException):
                task._launch_from_launcher()
        tap.assert_not_called()

    def test_launcher_ui_wait_uses_capped_slice_of_total_budget(self):
        # Start Timeout 是一段总预算：启动器界面只占前 180s，剩下的留给热更下载/客户端启动
        task = FakeLauncher({"Start Timeout": "600"})
        with mock.patch.object(task, "_check_existing_game_process", return_value=None), \
                mock.patch.object(task, "_start_launcher"), \
                mock.patch.object(task, "_ensure_capture"), \
                mock.patch.object(task, "_ensure_real_input"), \
                mock.patch.object(task, "_capture_window_identity"), \
                mock.patch.object(task, "_click_start_until_game_starts"), \
                mock.patch.object(task, "_wait_process", return_value=True) as wait:
            task._launch_from_launcher()
        ui_call, game_call = wait.call_args_list
        self.assertEqual(ui_call.args[0], LAUNCHER_UI_EXE)
        self.assertLessEqual(ui_call.args[1], LAUNCHER_UI_TIMEOUT)
        self.assertEqual(game_call.args[0], task._game_exe())
        self.assertGreater(game_call.args[1], LAUNCHER_UI_TIMEOUT)

    def test_start_via_taptap_requests_known_url(self):
        task = FakeLauncher()
        with mock.patch("tasks.launcher.taptap.desktop_shortcut_path", return_value="x.url"), \
                mock.patch("tasks.launcher.taptap.request_launch",
                           return_value="taptap://x") as request:
            task._start_via_tap_tap(TaskDisabledException("no launcher"))
        request.assert_called_once_with("x.url")
        self.assertTrue(any("taptap://x" in line for line in task.logs))

    def test_start_via_taptap_wraps_failure(self):
        task = FakeLauncher()
        with mock.patch("tasks.launcher.taptap.desktop_shortcut_path", return_value="x.url"), \
                mock.patch("tasks.launcher.taptap.request_launch",
                           side_effect=RuntimeError("未找到匹配的 TapTap 桌面快捷方式")):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._start_via_tap_tap(TaskDisabledException("no launcher"))
        self.assertIn("TapTap 兜底也失败", str(ctx.exception))


class ManualActionWaitTest(unittest.TestCase):
    def test_manual_action_text_extends_wait_beyond_normal_timeout(self):
        task = FakeLauncher({"Manual Action Texts": "一键登录", "Manual Action Timeout": "3"})
        task.next_frame = lambda: None
        task.box_of_screen = lambda *args, **kwargs: "update-region"
        task._find_start_box = lambda: None
        manual_box = SimpleNamespace(name="一键登录")

        def fake_ocr(match=None, log=False, **kwargs):
            if log is False and match and match is task._manual_action_patterns():
                return [manual_box]
            return []

        clock = {"now": 0.0}

        def advance(seconds):
            clock["now"] += seconds

        def raise_failed(reason, *args, **kwargs):
            raise TaskDisabledException(reason)

        with mock.patch.object(task, "ocr", side_effect=fake_ocr), \
                mock.patch.object(task, "_manual_action_detected", return_value=manual_box), \
                mock.patch.object(task, "_safe_sleep", side_effect=advance), \
                mock.patch.object(task, "_raise_enter_game_failed", side_effect=raise_failed) as fail, \
                mock.patch("tasks.launcher.time.time", side_effect=lambda: clock["now"]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._click_start(timeout=1, update_timeout=100)
        self.assertIn("人工处理", str(ctx.exception))
        self.assertGreaterEqual(clock["now"], 3)
        fail.assert_called_once()
        self.assertTrue(any("需要人工处理的提示" in line for line in task.logs))

    def test_manual_action_patterns_parse_separators(self):
        task = FakeLauncher({"Manual Action Texts": "一键登录/验证码、用户协议"})
        patterns = task._manual_action_patterns()
        self.assertEqual(len(patterns), 3)
        self.assertTrue(any(p.search("一 键 登 录") for p in patterns))
        self.assertEqual(FakeLauncher()._manual_action_patterns(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)