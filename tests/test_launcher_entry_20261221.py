"""LauncherTask 接入一键登录/小月卡的离线测试（2026-12-21）。"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ok import TaskDisabledException

from tasks.launcher import LauncherTask


class FakeLauncher(LauncherTask):
    def __init__(self, config=None):
        self.config = {}
        self.config.update(config or {})
        self.logs = []

    def log_info(self, message, *args, **kwargs):
        self.logs.append(str(message))


class LauncherEntryFlowTest(unittest.TestCase):
    def test_disabled_by_default_does_not_call_entry_flow(self):
        task = FakeLauncher()
        with mock.patch.object(LauncherTask, "run_entry_flow", create=True) as run_entry:
            task._handle_entry_flow()
        run_entry.assert_not_called()

    def test_enabled_login_calls_entry_flow_and_logs_completion(self):
        task = FakeLauncher({"启用一键登录": True})
        result = SimpleNamespace(status="completed", reason="", login_clicks=1,
                                 monthly_claim_clicks=1, monthly_close_clicks=1)
        with mock.patch.object(LauncherTask, "run_entry_flow", create=True, return_value=result) as run_entry:
            task._handle_entry_flow()
        run_entry.assert_called_once_with(attach=False)
        self.assertTrue(any("登录点击 1 次" in line for line in task.logs))

    def test_stopped_result_raises_task_disabled(self):
        task = FakeLauncher({"自动领取小月卡": True})
        result = SimpleNamespace(status="stopped", reason="自动领取小月卡关闭，留在月卡页",
                                 login_clicks=0, monthly_claim_clicks=0, monthly_close_clicks=0)
        with mock.patch.object(LauncherTask, "run_entry_flow", create=True, return_value=result):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._handle_entry_flow()
        self.assertIn("小月卡", str(ctx.exception))

    def test_timeout_result_does_not_raise_and_logs_warning(self):
        task = FakeLauncher({"自动领取小月卡": True})
        result = SimpleNamespace(status="timeout", reason="没有登录/月卡/异常页面，也没有未核验的领取",
                                 login_clicks=0, monthly_claim_clicks=0, monthly_close_clicks=0)
        with mock.patch.object(LauncherTask, "run_entry_flow", create=True, return_value=result):
            task._handle_entry_flow()
        self.assertTrue(any("不改判失败：继续等主世界确认" in line for line in task.logs))

    def test_preview_privacy_processor_installed_in_config(self):
        import config as config_module
        processor = config_module.config.get("screenshot_processor")
        self.assertTrue(callable(processor))
        self.assertTrue(getattr(processor, "_preview_privacy_installed", False))


if __name__ == "__main__":
    unittest.main()
