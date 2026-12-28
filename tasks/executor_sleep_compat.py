"""统一 Pynput 后修掉 ok-script 3.0.13 `TaskExecutor.sleep` 的非前台死等。

上游实现（`ok/task/TaskExecutor.py::TaskExecutor.sleep`）在
`interaction is None` 或 `interaction.should_capture()` 为 False（Pynput 下窗口不在前台
或还没出现）时只 `_wait_for_activity(0.1)` 空转、不消耗等待预算，`pause_end_time` 永远
走不到 → `next_frame(time_out=...)` 的超时永不生效，主线程永久阻塞（2026-12-25 实机卡死
26 分钟；2026-12-28 交互统一 Pynput 后，无窗口冷启动也会撞上）。

本模块提供上游 `sleep` 的同构实现，唯一差异：显式暂停
（`blocked_by_pause()` / `task.paused`）仍保持上游的无限等待语义；仅因交互不可抓帧时，
等待预算照常按 deadline 消耗（每步 ≤0.1s，仍响应停止/暂停/退出），到点返回。
`config.py` 导入时调用 `install()` 挂到 `TaskExecutor.sleep`，后续所有任务与
`next_frame()` 都走这个实现。
"""

import importlib
import logging
import sys
import time

_MARKER_ATTR = "_oksp_sleep_timeout"

logger = logging.getLogger(__name__)


def sleep(executor, timeout: float):
    """同构替换 `TaskExecutor.sleep`：非前台/无交互时也按 deadline 超时返回。"""
    executor.reset_scene(check_enabled=False)
    if timeout <= 0:
        return
    if executor.debug_mode:
        time.sleep(timeout)
        return
    executor.pause_end_time = time.time() + timeout
    task = None
    while True:
        executor.check_enabled(check_pause=False)
        next_sleep_check = None
        if executor.current_task is not None:
            task = executor.current_task
            if task.sleep_check_interval >= 0:
                elapsed = time.time() - task.last_sleep_check_time
                if not task.in_sleep_check and elapsed >= task.sleep_check_interval:
                    task.in_sleep_check = True
                    try:
                        executor.next_frame()
                        task.sleep_check()
                        executor.reset_scene()
                    except Exception:
                        logger.info(f"sleep_check error {task}")
                        raise
                    finally:
                        task.last_sleep_check_time = time.time()
                        task.in_sleep_check = False
                    next_sleep_check = task.sleep_check_interval
                elif not task.in_sleep_check:
                    next_sleep_check = max(0, task.sleep_check_interval - elapsed)
        if executor.exit_event.is_set():
            logger.info("sleep Exit event set. Exiting early.")
            sys.exit(0)
        paused = executor.blocked_by_pause() or (
            executor.current_task is not None and executor.current_task.paused)
        if paused:
            # 与上游一致：显式暂停期间不消耗预算，等恢复或停止
            executor._wait_for_activity(0.1)
            continue
        to_sleep = executor.pause_end_time - time.time()
        if to_sleep <= 0:
            return
        if executor.interaction is None or not executor.interaction.should_capture():
            # 上游这里也是 0.1s 空转，但从不返回；改为消耗等待预算、到点退出
            executor._wait_for_activity(min(0.1, to_sleep))
            continue
        if next_sleep_check is not None:
            to_sleep = min(to_sleep, next_sleep_check)
        executor._wait_for_activity(to_sleep)


def install(task_executor_module=None):
    """把 `TaskExecutor.sleep` 换成带超时兜底的实现（幂等，返回是否本次替换）。"""
    if task_executor_module is None:
        task_executor_module = importlib.import_module("ok.task.TaskExecutor")
    executor_cls = getattr(task_executor_module, "TaskExecutor", None)
    if executor_cls is None:
        logger.warning("ok.task.TaskExecutor.TaskExecutor 不可用，跳过 sleep 超时补丁")
        return False
    current = executor_cls.sleep
    if getattr(current, _MARKER_ATTR, False) is True:
        return False
    setattr(sleep, _MARKER_ATTR, True)
    executor_cls.sleep = sleep
    logger.info("TaskExecutor.sleep 非前台等待超时补丁已安装（统一 Pynput）")
    return True
