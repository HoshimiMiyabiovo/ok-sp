"""异常恢复 / 通知基础设施离线单测（不连真实窗口、不发真实输入）。"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import TaskDisabledException

from tasks import notify as notify_module
from tasks.framework.journal import PendingOperationError
from tasks.notify import (
    NotifyResult,
    flash_windows_taskbar,
    format_task_notification,
    notify_completed,
    notify_failed,
    notify_paused,
    notify_task,
)
from tasks.resilience import (
    DEFAULT_MAX_CONSECUTIVE_FAILURES,
    DEFAULT_RETRY_DELAY_SECONDS,
    RESILIENCE_DEFAULT_CONFIG,
    ResilienceMixin,
    RetryBudget,
    format_exception_location,
    run_with_retry,
)


def _raise_runtime_error(message="boom reason"):
    raise RuntimeError(message)


class FakeTask:
    def __init__(self, name="测试任务"):
        self.name = name
        self.config = {}
        self.logs = []
        self.pause_calls = 0

    def log_info(self, message):
        self.logs.append(str(message))

    def pause(self):
        self.pause_calls += 1


class FakeResilientTask(ResilienceMixin, FakeTask):
    def _cfg_int(self, key, default):
        try:
            return int(self.config.get(key, default))
        except (TypeError, ValueError):
            return default

    def _cfg_float(self, key, default):
        try:
            return float(self.config.get(key, default))
        except (TypeError, ValueError):
            return default


class FakeClock:
    def __init__(self, start=100.0, step=5.0):
        self.value = start
        self.step = step
        self.calls = 0

    def __call__(self):
        self.calls += 1
        current = self.value
        self.value += self.step
        return current


class RetryBudgetTest(unittest.TestCase):
    def test_defaults_match_requirements(self):
        budget = RetryBudget()
        self.assertEqual(budget.max_consecutive_failures, DEFAULT_MAX_CONSECUTIVE_FAILURES)
        self.assertEqual(budget.max_consecutive_failures, 5)
        self.assertEqual(budget.delay_seconds, DEFAULT_RETRY_DELAY_SECONDS)
        self.assertEqual(budget.delay_seconds, 5.0)
        self.assertEqual(RESILIENCE_DEFAULT_CONFIG["Retry Delay Seconds"], 5)
        self.assertEqual(RESILIENCE_DEFAULT_CONFIG["Max Consecutive Failures"], 5)

    def test_failure_counts_and_exhaustion(self):
        budget = RetryBudget(max_consecutive_failures=3, delay_seconds=2.0)
        self.assertFalse(budget.exhausted)
        self.assertEqual(budget.remaining, 3)
        self.assertEqual(budget.record_failure(), 1)
        self.assertEqual(budget.record_failure(), 2)
        self.assertFalse(budget.exhausted)
        budget.record_retry()
        self.assertEqual(budget.total_retries, 1)
        self.assertEqual(budget.record_failure(), 3)
        self.assertTrue(budget.exhausted)
        self.assertEqual(budget.remaining, 0)
        self.assertEqual(budget.total_failures, 3)

    def test_success_resets_only_consecutive_counter(self):
        budget = RetryBudget(max_consecutive_failures=3)
        budget.record_failure()
        budget.record_failure()
        budget.record_success()
        self.assertEqual(budget.consecutive_failures, 0)
        self.assertEqual(budget.total_failures, 2)
        self.assertFalse(budget.exhausted)

    def test_invalid_arguments_rejected(self):
        with self.assertRaises(ValueError):
            RetryBudget(max_consecutive_failures=0)
        with self.assertRaises(ValueError):
            RetryBudget(delay_seconds=-1)


class RunWithRetryTest(unittest.TestCase):
    def test_success_first_attempt(self):
        task = FakeTask()
        sleeps = []
        notifier = mock.Mock()
        pause = mock.Mock()
        outcome = run_with_retry(task, lambda: "done", "动作A", sleep=sleeps.append,
                                 clock=FakeClock(), notifier=notifier, pause=pause)
        self.assertTrue(outcome.ok)
        self.assertEqual(outcome.value, "done")
        self.assertEqual(outcome.attempts, 1)
        self.assertFalse(outcome.exhausted)
        self.assertEqual(sleeps, [])
        notifier.assert_not_called()
        pause.assert_not_called()

    def test_transient_failure_waits_five_seconds_logs_reason_and_location(self):
        task = FakeTask()
        calls = []
        def action():
            calls.append(1)
            if len(calls) == 1:
                _raise_runtime_error("boom reason")
            return "recovered"
        sleeps = []
        notifier = mock.Mock()
        pause = mock.Mock()
        clock = FakeClock(start=10.0, step=5.0)
        outcome = run_with_retry(task, action, "动作A", sleep=sleeps.append, clock=clock,
                                 notifier=notifier, pause=pause)
        self.assertTrue(outcome.ok)
        self.assertEqual(outcome.value, "recovered")
        self.assertEqual(outcome.attempts, 2)
        self.assertEqual(len(outcome.failures), 1)
        self.assertEqual(outcome.failures[0].error_type, "RuntimeError")
        self.assertEqual(outcome.failures[0].message, "boom reason")
        self.assertEqual(outcome.failures[0].waited_seconds, 5.0)
        self.assertEqual(sleeps, [5.0])
        notifier.assert_not_called()
        pause.assert_not_called()
        location = outcome.failures[0].location
        self.assertIn("test_resilience.py:", location)
        self.assertIn(" in _raise_runtime_error", location)
        self.assertNotIn(ROOT, location)
        joined = "\n".join(task.logs)
        self.assertIn("boom reason", joined)
        self.assertIn("5.0 秒后重试", joined)
        self.assertIn("_raise_runtime_error", joined)
        self.assertIn("重试成功", joined)
        self.assertEqual(clock.calls, 2)
        self.assertEqual(outcome.elapsed_seconds, 5.0)

    def test_five_consecutive_failures_pause_and_notify(self):
        task = FakeTask()
        sleeps = []
        notifier = mock.Mock()
        pause = mock.Mock()
        outcome = run_with_retry(
            task, lambda: _raise_runtime_error("连续失败"), "一条龙",
            sleep=sleeps.append, clock=FakeClock(), notifier=notifier, pause=pause)
        self.assertFalse(outcome.ok)
        self.assertTrue(outcome.exhausted)
        self.assertTrue(outcome.paused)
        self.assertTrue(outcome.notified)
        self.assertEqual(outcome.attempts, 5)
        self.assertEqual(len(outcome.failures), 5)
        self.assertEqual(sleeps, [5.0, 5.0, 5.0, 5.0])
        pause.assert_called_once_with()
        notifier.assert_called_once()
        title, message = notifier.call_args.args
        self.assertEqual(title, "任务已暂停")
        self.assertIn("一条龙", message)
        self.assertIn("连续 5 次失败", message)
        self.assertIn("连续失败", message)
        self.assertIn("test_resilience.py:", message)
        joined = "\n".join(task.logs)
        self.assertIn("连续 5 次失败", joined)
        self.assertIn("暂停并通知", joined)

    def test_success_resets_consecutive_budget(self):
        task = FakeTask()
        budget = RetryBudget(max_consecutive_failures=3, delay_seconds=0.25)
        calls = []
        def action():
            calls.append(1)
            if len(calls) <= 2:
                _raise_runtime_error("transient")
            return "ok"
        sleeps = []
        outcome = run_with_retry(task, action, "动作", budget=budget,
                                 sleep=sleeps.append, clock=FakeClock())
        self.assertTrue(outcome.ok)
        self.assertEqual(budget.consecutive_failures, 0)
        self.assertEqual(budget.total_failures, 2)
        self.assertEqual(budget.total_retries, 2)
        self.assertEqual(sleeps, [0.25, 0.25])

    def test_task_disabled_exception_not_retried(self):
        task = FakeTask()
        sleeps = []
        notifier = mock.Mock()
        pause = mock.Mock()
        calls = []
        def action():
            calls.append(1)
            raise TaskDisabledException("用户停止")
        budget = RetryBudget()
        with self.assertRaises(TaskDisabledException):
            run_with_retry(task, action, "动作", budget=budget, sleep=sleeps.append,
                           notifier=notifier, pause=pause, clock=FakeClock())
        self.assertEqual(len(calls), 1)
        self.assertEqual(sleeps, [])
        self.assertEqual(budget.total_failures, 0)
        notifier.assert_not_called()
        pause.assert_not_called()
        joined = "\n".join(task.logs)
        self.assertIn("有意中止，不重试", joined)
        self.assertIn("用户停止", joined)
        self.assertIn("test_resilience.py:", joined)

    def test_pending_operation_error_not_retried(self):
        task = FakeTask()
        sleeps = []
        notifier = mock.Mock()
        with self.assertRaises(PendingOperationError):
            run_with_retry(task, lambda: (_ for _ in ()).throw(PendingOperationError("待核验记录存在")),
                           "动作", sleep=sleeps.append, notifier=notifier, clock=FakeClock())
        self.assertEqual(sleeps, [])
        notifier.assert_not_called()
        self.assertIn("待核验记录存在", "\n".join(task.logs))
        self.assertIn("有意中止，不重试", "\n".join(task.logs))

    def test_stop_requested_aborts_before_action(self):
        task = FakeTask()
        action = mock.Mock(return_value="never")
        notifier = mock.Mock()
        pause = mock.Mock()
        with self.assertRaises(TaskDisabledException) as ctx:
            run_with_retry(task, action, "动作", stop_requested=lambda: True,
                           sleep=mock.Mock(), notifier=notifier, pause=pause, clock=FakeClock())
        self.assertIn("停止请求", str(ctx.exception))
        action.assert_not_called()
        notifier.assert_not_called()
        pause.assert_not_called()
        self.assertIn("停止请求", "\n".join(task.logs))

    def test_stop_requested_during_sleep_aborts_without_extra_retry(self):
        task = FakeTask()
        flag = {"stop": False}
        sleeps = []
        def fake_sleep(seconds):
            sleeps.append(seconds)
            flag["stop"] = True
        notifier = mock.Mock()
        pause = mock.Mock()
        calls = []
        def action():
            calls.append(1)
            _raise_runtime_error("transient")
        with self.assertRaises(TaskDisabledException):
            run_with_retry(task, action, "动作", sleep=fake_sleep, stop_requested=lambda: flag["stop"],
                           notifier=notifier, pause=pause, clock=FakeClock())
        self.assertEqual(len(calls), 1)
        self.assertEqual(sleeps, [5.0])
        notifier.assert_not_called()
        pause.assert_not_called()

    def test_notifier_failure_is_logged_and_does_not_hide_exhaustion(self):
        task = FakeTask()
        notifier = mock.Mock(side_effect=RuntimeError("notify down"))
        outcome = run_with_retry(task, lambda: _raise_runtime_error("boom"), "动作",
                                 budget=RetryBudget(max_consecutive_failures=1, delay_seconds=0),
                                 sleep=lambda _s: None, notifier=notifier, pause=lambda: None,
                                 clock=FakeClock())
        self.assertTrue(outcome.exhausted)
        self.assertTrue(outcome.paused)
        self.assertFalse(outcome.notified)
        self.assertIn("暂停通知发送失败", "\n".join(task.logs))
        self.assertIn("notify down", "\n".join(task.logs))

    def test_pause_failure_recorded_separately(self):
        task = FakeTask()
        def broken_pause():
            raise RuntimeError("pause failed")
        notifier = mock.Mock()
        outcome = run_with_retry(task, lambda: _raise_runtime_error("boom"), "动作",
                                 budget=RetryBudget(max_consecutive_failures=1, delay_seconds=0),
                                 sleep=lambda _s: None, notifier=notifier, pause=broken_pause,
                                 clock=FakeClock())
        self.assertTrue(outcome.exhausted)
        self.assertFalse(outcome.paused)
        self.assertIn("pause failed", outcome.paused_error)
        self.assertTrue(outcome.notified)
        notifier.assert_called_once()
        self.assertIn("暂停失败", "\n".join(task.logs))

    def test_default_pause_uses_task_or_executor(self):
        task = FakeTask()
        outcome = run_with_retry(task, lambda: _raise_runtime_error("boom"), "动作",
                                 budget=RetryBudget(max_consecutive_failures=1, delay_seconds=0),
                                 sleep=lambda _s: None, clock=FakeClock())
        self.assertTrue(outcome.paused)
        self.assertEqual(task.pause_calls, 1)
        executor = SimpleNamespace(pause=mock.Mock())
        task2 = SimpleNamespace(name="x", config={}, logs=[], log_info=lambda _m: None, _executor=executor)
        outcome2 = run_with_retry(task2, lambda: _raise_runtime_error("boom"), "动作",
                                  budget=RetryBudget(max_consecutive_failures=1, delay_seconds=0),
                                  sleep=lambda _s: None, clock=FakeClock())
        self.assertTrue(outcome2.paused)
        executor.pause.assert_called_once_with()

    def test_format_exception_location_has_no_absolute_path(self):
        try:
            _raise_runtime_error("x")
        except RuntimeError as exc:
            location = format_exception_location(exc.__traceback__)
        self.assertIn("test_resilience.py:", location)
        self.assertIn(" in _raise_runtime_error", location)
        self.assertNotIn(ROOT, location)
        self.assertEqual(format_exception_location(None), "<unknown>:0 in <unknown>")


class ResilienceMixinTest(unittest.TestCase):
    def _task(self):
        task = FakeResilientTask()
        task.config = {"Retry Delay Seconds": 0.01, "Max Consecutive Failures": 2}
        return task

    def test_budget_reads_config(self):
        task = self._task()
        budget = task._resilience_budget()
        self.assertEqual(budget.max_consecutive_failures, 2)
        self.assertEqual(budget.delay_seconds, 0.01)

    def test_run_resilient_pauses_notifies_and_raises(self):
        task = self._task()
        sleeps = []
        with mock.patch("tasks.resilience.notify_paused") as paused:
            with self.assertRaises(TaskDisabledException) as ctx:
                task.run_resilient(lambda: _raise_runtime_error("boom mixin"), "M",
                                   sleep=sleeps.append, clock=FakeClock())
        self.assertIn("连续异常已暂停", str(ctx.exception))
        self.assertEqual(task.pause_calls, 1)
        paused.assert_called_once()
        name, message = paused.call_args.args
        self.assertEqual(name, "测试任务")
        self.assertIn("连续 2 次失败", message)
        self.assertIn("boom mixin", message)

    def test_run_resilient_can_return_exhausted_outcome(self):
        task = self._task()
        with mock.patch("tasks.resilience.notify_paused") as paused:
            outcome = task.run_resilient(lambda: _raise_runtime_error("boom"), "M",
                                         raise_on_exhausted=False, sleep=lambda _s: None,
                                         clock=FakeClock())
        self.assertFalse(outcome.ok)
        self.assertTrue(outcome.exhausted)
        self.assertEqual(outcome.attempts, 2)
        paused.assert_called_once()
        self.assertEqual(task.pause_calls, 1)

    def test_run_resilient_success_returns_value(self):
        task = self._task()
        outcome = task.run_resilient(lambda: 42, "M", clock=FakeClock())
        self.assertTrue(outcome.ok)
        self.assertEqual(outcome.value, 42)
        self.assertEqual(task.pause_calls, 0)


class NotifyTest(unittest.TestCase):
    def test_format_kinds_and_scrub(self):
        title, message = format_task_notification("paused", "一条龙", "连续异常")
        self.assertEqual(title, "任务已暂停")
        self.assertIn("一条龙", message)
        self.assertIn("连续异常", message)
        title, message = format_task_notification("failed", "邮箱", "")
        self.assertEqual(title, "任务失败")
        self.assertIn("未提供原因", message)
        title, message = format_task_notification("completed", "一条龙", "待办 3 项")
        self.assertEqual(title, "任务完成")
        self.assertIn("待办 3 项", message)
        with self.assertRaises(ValueError):
            format_task_notification("unknown", "x")

    def test_message_scrubs_paths_tokens_and_uid(self):
        local_path = "E:" + os.sep + "secret_dir" + os.sep + "game" + os.sep + "data.json"
        token = "gh" + "p_" + "A" * 24
        uid = "UI" + "D: " + "1234567890"
        title, message = format_task_notification("failed", "任务", "路径 %s 令牌 %s %s" % (local_path, token, uid))
        self.assertEqual(title, "任务失败")
        self.assertNotIn(local_path, message)
        self.assertNotIn(token, message)
        self.assertNotIn("1234567890", message)
        self.assertIn("<local-path>", message)
        self.assertIn("<token>", message)

    def test_notify_routes_error_and_info_to_ok_notifications(self):
        err = mock.Mock()
        info = mock.Mock()
        result = notify_task("paused", "一条龙", "连续 5 次失败", alert_error=err, alert_info=info)
        self.assertIsInstance(result, NotifyResult)
        self.assertTrue(result.delivered)
        self.assertEqual(result.channel, "ok.core.notifications")
        err.assert_called_once_with(result.message, tray=True)
        info.assert_not_called()
        result = notify_task("failed", "邮箱", "boom", alert_error=err, alert_info=info)
        self.assertTrue(result.delivered)
        result = notify_task("completed", "一条龙", "3 项完成", alert_error=err, alert_info=info)
        self.assertTrue(result.delivered)
        info.assert_called_once_with(result.message, tray=True)
        self.assertEqual(err.call_count, 2)

    def test_default_alert_resolution_uses_ok_notifications(self):
        resolved = mock.Mock()
        with mock.patch.object(notify_module, "_resolve_ok_alert", return_value=resolved) as resolver:
            result = notify_task("completed", "一条龙", "done")
        resolver.assert_called_once_with("completed")
        resolved.assert_called_once_with(result.message, tray=True)
        self.assertTrue(result.delivered)

    def test_fallback_to_og_show_notification(self):
        def broken(*_args, **_kwargs):
            raise RuntimeError("ok alert broken")
        og_func = mock.Mock()
        with mock.patch.object(notify_module, "_resolve_og_notification", return_value=og_func):
            result = notify_task("failed", "一条龙", "boom", alert_error=broken)
        self.assertTrue(result.delivered)
        self.assertEqual(result.channel, "og.show_notification")
        self.assertTrue(result.errors)
        og_func.assert_called_once()
        args, kwargs = og_func.call_args
        self.assertEqual(args[0], result.message)
        self.assertEqual(kwargs.get("title"), "任务失败")
        self.assertTrue(kwargs.get("error"))

    def test_all_channels_unavailable_does_not_raise(self):
        def broken(*_args, **_kwargs):
            raise RuntimeError("broken")
        with mock.patch.object(notify_module, "_resolve_og_notification", return_value=None):
            result = notify_task("paused", "一条龙", "x", alert_error=broken)
        self.assertFalse(result.delivered)
        self.assertEqual(result.channel, "none")
        self.assertGreaterEqual(len(result.errors), 2)

    def test_taskbar_flash_optional_and_safe(self):
        err = mock.Mock()
        flash = mock.Mock(return_value=True)
        result = notify_task("failed", "一条龙", "boom", alert_error=err,
                             flash_taskbar=False, flash_hwnd=4242, flash_fn=flash)
        flash.assert_not_called()
        self.assertFalse(result.flashed)
        result = notify_task("failed", "一条龙", "boom", alert_error=err,
                             flash_taskbar=True, flash_hwnd=4242, flash_fn=flash)
        flash.assert_called_once_with(4242)
        self.assertTrue(result.flashed)
        self.assertTrue(result.delivered)
        boom_flash = mock.Mock(side_effect=RuntimeError("flash broken"))
        result = notify_task("failed", "一条龙", "boom", alert_error=err,
                             flash_taskbar=True, flash_hwnd=4242, flash_fn=boom_flash)
        self.assertTrue(result.delivered)
        self.assertFalse(result.flashed)
        self.assertTrue(any("任务栏闪烁失败" in item for item in result.errors))

    def test_flash_windows_taskbar_uses_user32_and_degrades(self):
        class FakeUser32:
            def __init__(self):
                self.calls = []
            def FlashWindow(self, hwnd, invert):
                self.calls.append((hwnd, invert))
                return True
        fake = FakeUser32()
        self.assertTrue(flash_windows_taskbar(4242, user32=fake, count=2))
        self.assertEqual(fake.calls, [(4242, True), (4242, True)])
        with mock.patch.object(notify_module, "_resolve_hwnd", return_value=0):
            self.assertFalse(flash_windows_taskbar(0, user32=fake))
            self.assertFalse(flash_windows_taskbar(None, user32=fake))
        self.assertFalse(flash_windows_taskbar(4242, user32=SimpleNamespace()))
        class BrokenUser32:
            def FlashWindow(self, hwnd, invert):
                raise RuntimeError("no window")
        self.assertFalse(flash_windows_taskbar(4242, user32=BrokenUser32()))

    def test_convenience_helpers_delegate(self):
        err = mock.Mock()
        info = mock.Mock()
        r1 = notify_paused("A", "x", alert_error=err)
        r2 = notify_failed("A", "x", alert_error=err)
        r3 = notify_completed("A", "x", alert_info=info)
        self.assertEqual((r1.kind, r2.kind, r3.kind), ("paused", "failed", "completed"))
        self.assertEqual(err.call_count, 2)
        info.assert_called_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)
