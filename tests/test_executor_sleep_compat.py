"""tasks.executor_sleep_compat 与统一 Pynput 交互记忆重置的离线测试。

覆盖 2026-12-28 统一 Pynput 后的关键不变量：
- Pynput 在窗口非前台/无窗口时 `should_capture()` 为 False，框架 `TaskExecutor.sleep`
  必须仍按 deadline 返回（否则 `next_frame()` 超时永不生效，冷启动/切前台失败会永久阻塞）；
- 显式暂停（blocked_by_pause / task.paused）仍保持无限等待；
- 旧 `devices.json` 里记住的 `PostMessage` 在导入时被重置回 `Pynput`。
"""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tasks import executor_sleep_compat


class FakeInteraction:
    def __init__(self, capturable):
        self.capturable = capturable
        self.calls = 0

    def should_capture(self):
        self.calls += 1
        return self.capturable


class FakeExitEvent:
    def __init__(self):
        self.flag = False

    def is_set(self):
        return self.flag


class FakeExecutor:
    def __init__(self, capturable=False, paused=False, debug_mode=False):
        self.debug_mode = debug_mode
        self.pause_end_time = 0.0
        self.current_task = None
        self.interaction = FakeInteraction(capturable)
        self.exit_event = FakeExitEvent()
        self._paused = paused
        self.reset_calls = 0
        self.check_calls = 0
        self.waits = []

    def reset_scene(self, check_enabled=True):
        self.reset_calls += 1

    def check_enabled(self, check_pause=True):
        self.check_calls += 1

    def blocked_by_pause(self):
        return self._paused

    def _wait_for_activity(self, seconds):
        self.waits.append(seconds)
        time.sleep(seconds)


class SleepTimeoutTest(unittest.TestCase):
    def test_non_capturable_sleep_returns_at_deadline(self):
        """Pynput 非前台（should_capture=False）时不再无限空转。"""
        executor = FakeExecutor(capturable=False)
        started = time.time()
        executor_sleep_compat.sleep(executor, 0.12)
        elapsed = time.time() - started
        self.assertGreaterEqual(elapsed, 0.1)
        self.assertLess(elapsed, 1.0)
        self.assertGreater(executor.interaction.calls, 0)
        self.assertGreater(len(executor.waits), 1)
        self.assertTrue(all(0 < wait <= 0.1 for wait in executor.waits))

    def test_capturable_sleep_sleeps_whole_timeout(self):
        executor = FakeExecutor(capturable=True)
        started = time.time()
        executor_sleep_compat.sleep(executor, 0.08)
        self.assertAlmostEqual(time.time() - started, 0.08, delta=0.05)
        self.assertEqual(len(executor.waits), 1)
        self.assertAlmostEqual(executor.waits[0], 0.08, delta=0.03)

    def test_missing_interaction_also_returns_at_deadline(self):
        executor = FakeExecutor(capturable=False)
        executor.interaction = None
        started = time.time()
        executor_sleep_compat.sleep(executor, 0.22)
        self.assertLess(time.time() - started, 1.0)
        self.assertGreater(len(executor.waits), 1)

    def test_explicit_pause_still_waits_until_unpaused(self):
        executor = FakeExecutor(capturable=False, paused=True)

        def wait(seconds):
            executor.waits.append(seconds)
            if len(executor.waits) >= 3:
                executor._paused = False

        executor._wait_for_activity = wait
        executor_sleep_compat.sleep(executor, 0.01)
        self.assertGreaterEqual(len(executor.waits), 4)
        self.assertEqual(executor.waits[:3], [0.1, 0.1, 0.1])

    def test_exit_event_raises_system_exit(self):
        executor = FakeExecutor(capturable=False)
        executor.exit_event.flag = True
        with self.assertRaises(SystemExit):
            executor_sleep_compat.sleep(executor, 1)

    def test_non_positive_timeout_returns_immediately(self):
        executor = FakeExecutor(capturable=True)
        executor_sleep_compat.sleep(executor, 0)
        self.assertEqual(executor.waits, [])

    def test_sleep_check_runs_while_capturable(self):
        executor = FakeExecutor(capturable=True)
        task = SimpleNamespace(
            sleep_check_interval=1.0, in_sleep_check=False,
            last_sleep_check_time=0.0, paused=False, sleep_check=mock.Mock())
        executor.current_task = task
        executor.next_frame = mock.Mock()
        executor_sleep_compat.sleep(executor, 0.05)
        executor.next_frame.assert_called_once()
        task.sleep_check.assert_called_once()
        self.assertFalse(task.in_sleep_check)

    def test_debug_mode_uses_plain_sleep(self):
        executor = FakeExecutor(capturable=False, debug_mode=True)
        started = time.time()
        executor_sleep_compat.sleep(executor, 0.05)
        self.assertGreaterEqual(time.time() - started, 0.04)
        self.assertEqual(executor.waits, [])


class InstallTest(unittest.TestCase):
    def test_install_on_real_executor_is_idempotent(self):
        from ok.task.TaskExecutor import TaskExecutor

        executor_sleep_compat.install()
        self.assertTrue(getattr(TaskExecutor.sleep, "_oksp_sleep_timeout", False))
        self.assertIs(TaskExecutor.sleep, executor_sleep_compat.sleep)
        self.assertFalse(executor_sleep_compat.install())


class DeviceInteractionResetTest(unittest.TestCase):
    def test_legacy_post_message_is_reset_to_pynput(self):
        from config import reset_saved_device_interaction

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "devices.json"
            path.write_text(json.dumps({"preferred": "pc_1", "interaction": "PostMessage"}),
                            encoding="utf-8")
            reset_saved_device_interaction(Path(folder))
            data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(data["interaction"], "Pynput")
        self.assertEqual(data["preferred"], "pc_1")

    def test_pynput_is_kept_and_missing_file_is_noop(self):
        from config import reset_saved_device_interaction

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "devices.json"
            path.write_text(json.dumps({"interaction": "Pynput"}), encoding="utf-8")
            before = path.read_text(encoding="utf-8")
            reset_saved_device_interaction(Path(folder))
            self.assertEqual(path.read_text(encoding="utf-8"), before)
            reset_saved_device_interaction(Path(folder) / "missing")


if __name__ == "__main__":
    unittest.main()
