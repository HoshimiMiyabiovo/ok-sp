"""通用异常恢复：普通运行时异常等待后重试，连续失败暂停并通知，有意中止立即停。

设计边界（与 AGENTS.md 的输入守卫 / ActionJournal 口径一致）：
- 只重试「普通运行时异常」（动作、抓帧、OCR 等意外异常）；以下有意中止类绝不重试：
  `TaskDisabledException`（停止/暂停/输入守卫拒绝）、`PendingOperationError`（待核验账本错误）、
  `FinishedException`、`WaitFailedException`、`HotkeyConfigException`，以及 `SystemExit` /
  `KeyboardInterrupt`。停止请求（`stop_requested()` 为真）同样立即抛 `TaskDisabledException`。
- 普通异常连续失败达到预算上限（默认连续 5 次）时，调用 pause 钩子暂停任务并调用 notifier
  通知；之后不再重试，必须人工处理，不会自动恢复执行。
- 每次失败日志写明原因、异常类型与最深调用栈位置（`文件名:行号 in 函数名`）；原因文本经
  `tasks.diagnostics.scrub_sensitive_text` 脱敏，不写入本机绝对路径与敏感字段。
- `sleep` / `clock` / `notifier` / `pause` / `stop_requested` 全部可注入，纯逻辑不依赖 ok-script
  的窗口或输入层，便于离线单元测试；本模块自身不发送任何游戏输入。
"""

from __future__ import annotations

import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path

from ok import TaskDisabledException
from ok.task.exceptions import FinishedException, HotkeyConfigException, WaitFailedException

from tasks.framework.journal import PendingOperationError
from tasks.notify import notify_paused
from tasks.diagnostics import scrub_sensitive_text as scrub_text

DEFAULT_RETRY_DELAY_SECONDS = 5.0
DEFAULT_MAX_CONSECUTIVE_FAILURES = 5

# 有意中止类异常：不重试、不消耗重试预算、不触发暂停通知。
NON_RETRYABLE_EXCEPTIONS = (
    TaskDisabledException,
    PendingOperationError,
    FinishedException,
    WaitFailedException,
    HotkeyConfigException,
)

# 任务配置键（由需要的任务合并进 default_config / config_description）。
RESILIENCE_DEFAULT_CONFIG = {
    "Retry Delay Seconds": 5,
    "Max Consecutive Failures": 5,
}
RESILIENCE_CONFIG_DESCRIPTION = {
    "Retry Delay Seconds": (
        "普通运行时异常后等待多少秒再重试动作（默认 5 秒）；TaskDisabledException / 停止请求 /"
        "待核验账本错误等有意中止不重试"),
    "Max Consecutive Failures": (
        "普通异常连续失败达到该次数时暂停任务并通知（默认 5 次）；成功后连续计数清零"),
}

# 兼容旧引用：恢复默认值别名。
RETRY_DEFAULT_CONFIG = RESILIENCE_DEFAULT_CONFIG
RETRY_CONFIG_DESCRIPTION = RESILIENCE_CONFIG_DESCRIPTION


def format_exception_location(tb=None):
    """把异常的调用栈最深位置格式化为 `文件名:行号 in 函数名`（只取 basename，不含本机路径）。"""
    frames = traceback.extract_tb(tb) if tb is not None else []
    if not frames:
        return "<unknown>:0 in <unknown>"
    frame = frames[-1]
    filename = Path(frame.filename).name if frame.filename else "<unknown>"
    return "%s:%d in %s" % (filename, int(frame.lineno or 0), frame.name or "<module>")


@dataclass
class RetryBudget:
    """连续失败预算：每失败一次计数 +1，成功一次连续计数清零；达到上限即耗尽。"""

    max_consecutive_failures: int = DEFAULT_MAX_CONSECUTIVE_FAILURES
    delay_seconds: float = DEFAULT_RETRY_DELAY_SECONDS
    consecutive_failures: int = 0
    total_failures: int = 0
    total_retries: int = 0

    def __post_init__(self):
        if int(self.max_consecutive_failures) < 1:
            raise ValueError("max_consecutive_failures must be >= 1")
        if float(self.delay_seconds) < 0:
            raise ValueError("delay_seconds must be >= 0")

    @property
    def exhausted(self):
        return self.consecutive_failures >= self.max_consecutive_failures

    @property
    def remaining(self):
        return max(0, self.max_consecutive_failures - self.consecutive_failures)

    def record_failure(self):
        self.consecutive_failures += 1
        self.total_failures += 1
        return self.consecutive_failures

    def record_success(self):
        self.consecutive_failures = 0

    def record_retry(self):
        self.total_retries += 1


@dataclass(frozen=True)
class RetryAttempt:
    """一次失败记录：序号、异常类型、脱敏原因、位置与实际等待秒数。"""

    number: int
    error_type: str
    message: str
    location: str
    waited_seconds: float = 0.0


@dataclass
class RetryOutcome:
    """`run_with_retry` 的结果；耗尽时 `exhausted=True`，成功时 `ok=True` 并带 value。"""

    ok: bool = False
    value: object = None
    attempts: int = 0
    failures: list = field(default_factory=list)
    exhausted: bool = False
    paused: bool = False
    paused_error: str = ""
    notified: bool = False
    elapsed_seconds: float = 0.0
    last_error: str = ""
    last_location: str = ""


def _emit_log(task, logger, template, *args):
    text = template % args if args else template
    if task is not None and callable(getattr(task, "log_info", None)):
        try:
            task.log_info(text)
            return
        except Exception:
            pass
    if logger is not None:
        for name in ("info", "warning"):
            method = getattr(logger, name, None)
            if callable(method):
                try:
                    method(text)
                    return
                except Exception:
                    break
    if task is None and logger is None:
        import logging
        logging.getLogger("tasks.resilience").info(text)


def _default_pause(task):
    """默认暂停钩子：优先 task.pause()，其次 executor.pause()；都没有时返回 None。"""
    pause = getattr(task, "pause", None)
    if callable(pause):
        pause()
        return "task.pause"
    executor = getattr(task, "executor", None)
    if executor is None:
        executor = getattr(task, "_executor", None)
    pause = getattr(executor, "pause", None)
    if callable(pause):
        pause()
        return "executor.pause"
    return None


def _pause_on_exhausted(task, pause, label, logger):
    """调用暂停钩子；失败只写日志并返回错误文本，不掩盖耗尽结果。"""
    try:
        if pause is not None:
            pause()
            return ""
        used = _default_pause(task)
        if used is None:
            _emit_log(task, logger, "[恢复] %s 连续失败但未找到暂停钩子（无 pause/executor.pause）", label)
        return ""
    except Exception as exc:
        text = "%s: %s" % (type(exc).__name__, scrub_text(str(exc)))
        _emit_log(task, logger, "[恢复] %s 暂停失败（忽略，仍通知人工处理）：%s", label, text)
        return text


def run_with_retry(task, action, label="", *, budget=None, sleep=None, clock=None,
                   notifier=None, logger=None, stop_requested=None, pause=None,
                   delay_seconds=None, max_consecutive_failures=None):
    """执行 `action()`；普通异常等待后重试，连续失败达到预算则暂停并通知。

    - `budget`：可传入共享 `RetryBudget`；为 None 时用 `delay_seconds`（默认 5）与
      `max_consecutive_failures`（默认 5）新建。
    - `sleep` / `clock`：默认 `time.sleep` / `time.monotonic`；测试注入假实现。
    - `notifier`：耗尽时调用 `notifier(title, message)`；自身异常只记日志。
    - `pause`：耗尽时调用的暂停钩子；默认走 `task.pause()` / `executor.pause()`。
    - `stop_requested`：可选停止谓词；在任何一次尝试前为真则抛 `TaskDisabledException`。
    - 有意中止类异常原样重新抛出，不重试、不记录为失败；耗尽时返回 `RetryOutcome(ok=False)`。
    """
    if not callable(action):
        raise TypeError("action must be callable")
    if budget is None:
        budget = RetryBudget(
            max_consecutive_failures=(DEFAULT_MAX_CONSECUTIVE_FAILURES if max_consecutive_failures is None
                                      else int(max_consecutive_failures)),
            delay_seconds=(DEFAULT_RETRY_DELAY_SECONDS if delay_seconds is None
                           else float(delay_seconds)),
        )
    sleep_fn = sleep or time.sleep
    clock_fn = clock or time.monotonic
    name = str(label or getattr(action, "__name__", None) or "动作")
    outcome = RetryOutcome()
    started = clock_fn()
    while True:
        if stop_requested is not None:
            try:
                stop = bool(stop_requested())
            except Exception as exc:
                stop = True
                reason = "%s: %s" % (type(exc).__name__, scrub_text(str(exc)))
                _emit_log(task, logger, "[恢复] %s 停止检查异常（按停止处理）：%s", name, reason)
            if stop:
                location = format_exception_location()
                _emit_log(task, logger, "[恢复] 检测到停止请求，立即中止 %s，不重试（%s）", name, location)
                raise TaskDisabledException("停止请求：中止 %s（%s）" % (name, location))
        outcome.attempts += 1
        try:
            value = action()
        except BaseException as exc:
            exc_tb = exc.__traceback__
            location = format_exception_location(exc_tb)
            reason = scrub_text(str(exc))
            if not isinstance(exc, Exception) or isinstance(exc, NON_RETRYABLE_EXCEPTIONS):
                _emit_log(task, logger, "[恢复] %s 有意中止，不重试：%s: %s（%s）",
                          name, type(exc).__name__, reason, location)
                raise
            count = budget.record_failure()
            outcome.failures.append(RetryAttempt(
                number=outcome.attempts, error_type=type(exc).__name__,
                message=reason, location=location))
            outcome.last_error = "%s: %s" % (type(exc).__name__, reason)
            outcome.last_location = location
            if budget.exhausted:
                outcome.exhausted = True
                _emit_log(
                    task, logger,
                    "[恢复] %s 连续 %d 次失败，不再重试（%s: %s，%s）：暂停并通知",
                    name, count, type(exc).__name__, reason, location)
                outcome.paused_error = _pause_on_exhausted(task, pause, name, logger)
                outcome.paused = not outcome.paused_error
                if notifier is not None:
                    message = "%s 连续 %d 次失败，已暂停：%s: %s（%s）" % (
                        name, count, type(exc).__name__, reason, location)
                    try:
                        notifier("任务已暂停", message)
                        outcome.notified = True
                    except Exception as notify_exc:
                        _emit_log(task, logger, "[恢复] 暂停通知发送失败（忽略）：%s: %s",
                                  type(notify_exc).__name__, scrub_text(str(notify_exc)))
                outcome.elapsed_seconds = max(0.0, float(clock_fn() - started))
                return outcome
            delay = float(budget.delay_seconds)
            _emit_log(
                task, logger,
                "[恢复] %s 第 %d/%d 次失败：%s: %s（%s）；等待 %.1f 秒后重试",
                name, count, budget.max_consecutive_failures, type(exc).__name__, reason, location, delay)
            outcome.failures[-1] = RetryAttempt(
                number=outcome.attempts, error_type=type(exc).__name__,
                message=reason, location=location, waited_seconds=delay)
            budget.record_retry()
            try:
                sleep_fn(delay)
            except Exception as sleep_exc:
                _emit_log(task, logger, "[恢复] 重试等待中断：%s: %s",
                          type(sleep_exc).__name__, scrub_text(str(sleep_exc)))
                raise
        else:
            budget.record_success()
            outcome.ok = True
            outcome.value = value
            outcome.elapsed_seconds = max(0.0, float(clock_fn() - started))
            if outcome.attempts > 1:
                _emit_log(task, logger, "[恢复] %s 重试成功（第 %d 次尝试）", name, outcome.attempts)
            return outcome


class ResilienceMixin:
    """给任务混入的便捷入口：按任务配置读取预算，耗尽时暂停 + 通知 + 抛 TaskDisabledException。"""

    def _resilience_task_name(self):
        return str(getattr(self, "name", None) or type(self).__name__)

    def _resilience_budget(self):
        delay = DEFAULT_RETRY_DELAY_SECONDS
        max_failures = DEFAULT_MAX_CONSECUTIVE_FAILURES
        if callable(getattr(self, "_cfg_float", None)):
            delay = max(0.0, float(self._cfg_float("Retry Delay Seconds", delay)))
        if callable(getattr(self, "_cfg_int", None)):
            max_failures = max(1, int(self._cfg_int("Max Consecutive Failures", max_failures)))
        return RetryBudget(max_consecutive_failures=max_failures, delay_seconds=delay)

    def run_resilient(self, action, label="", *, raise_on_exhausted=True, notifier=None,
                      budget=None, **kwargs):
        """执行动作并按预算恢复；默认耗尽后抛 `TaskDisabledException` 停止后续流程。

        返回 `RetryOutcome`（成功时 `outcome.ok` 为 True、`outcome.value` 是动作返回值）。
        `notifier` 缺省走 `tasks.notify.notify_paused(task_name, 原因)`。
        """
        name = str(label or self._resilience_task_name())
        if notifier is None:
            task_name = self._resilience_task_name()

            def notifier(_title, message, _task_name=task_name):
                notify_paused(_task_name, message)

        outcome = run_with_retry(
            self, action, name, budget=budget or self._resilience_budget(),
            notifier=notifier, **kwargs)
        if not outcome.ok and outcome.exhausted and raise_on_exhausted:
            raise TaskDisabledException(
                "%s 连续异常已暂停（%d 次尝试，最后 %s，%s）" % (
                    name, outcome.attempts, outcome.last_error, outcome.last_location))
        return outcome


__all__ = [
    "DEFAULT_MAX_CONSECUTIVE_FAILURES", "DEFAULT_RETRY_DELAY_SECONDS",
    "NON_RETRYABLE_EXCEPTIONS", "RESILIENCE_CONFIG_DESCRIPTION", "RESILIENCE_DEFAULT_CONFIG",
    "RETRY_CONFIG_DESCRIPTION", "RETRY_DEFAULT_CONFIG",
    "ResilienceMixin", "RetryAttempt", "RetryBudget", "RetryOutcome",
    "format_exception_location", "run_with_retry",
]
