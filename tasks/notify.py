"""任务状态通知：暂停 / 失败 / 完成。

优先走 ok-script 的通知通道 `ok.core.notifications.alert_error` / `alert_info`（会经 Qt 信号
送到主窗口 toast / 托盘 / Headless 通知管理器）；发送失败时退回 `og.show_notification`；
Windows 任务栏闪烁为可选参数，任何一步失败都安全降级为日志记录，绝不向调用方抛异常。

消息发送前经 `tasks.diagnostics.scrub_sensitive_text` 脱敏（路径/凭据/UID/长数字等）。本模块只在崩溃/暂停/完成时调用，
不依赖真实窗口或输入，单测全部使用 mock。
"""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
import os

from tasks.diagnostics import scrub_sensitive_text

logger = logging.getLogger(__name__)

KIND_PAUSED = "paused"
KIND_FAILED = "failed"
KIND_COMPLETED = "completed"
VALID_KINDS = (KIND_PAUSED, KIND_FAILED, KIND_COMPLETED)

KIND_TITLES = {
    KIND_PAUSED: "任务已暂停",
    KIND_FAILED: "任务失败",
    KIND_COMPLETED: "任务完成",
}


@dataclass
class NotifyResult:
    """一次通知的结果；`delivered=False` 表示所有通知通道都不可用，errors 里记录原因。"""

    kind: str
    title: str
    message: str
    delivered: bool = False
    channel: str = "none"
    flashed: bool = False
    errors: list = field(default_factory=list)


def _clean(value):
    return scrub_sensitive_text("" if value is None else str(value)).strip()


def format_task_notification(kind, task_name="", reason=""):
    """生成 (title, message)；task_name / reason 会先脱敏，未知 kind 抛 ValueError。"""
    if kind not in VALID_KINDS:
        raise ValueError("unknown notification kind: %r" % (kind,))
    name = _clean(task_name) or "任务"
    detail = _clean(reason)
    title = KIND_TITLES[kind]
    if kind == KIND_PAUSED:
        message = "【%s】任务已暂停。" % name
        if detail:
            message += " 原因：%s" % detail
    elif kind == KIND_FAILED:
        message = "【%s】任务失败：%s" % (name, detail or "未提供原因")
    else:
        message = "【%s】任务完成" % name
        if detail:
            message += "：%s" % detail
    return title, message


def _resolve_ok_alert(kind):
    """延迟导入 ok.core.notifications；失败（无 GUI 依赖/导入异常）返回 None。"""
    try:
        from ok.core import notifications
    except Exception as exc:
        logger.debug("ok.core.notifications 不可用: %s", exc)
        return None
    name = "alert_error" if kind in (KIND_PAUSED, KIND_FAILED) else "alert_info"
    alert = getattr(notifications, name, None)
    return alert if callable(alert) else None


def _resolve_og_notification():
    """退回 og.show_notification / app.show_notification；找不到返回 None。"""
    try:
        from ok import og
    except Exception:
        return None
    candidates = [getattr(og, "show_notification", None)]
    for holder in (getattr(og, "app", None), getattr(og, "ok", None), getattr(og, "headless_app", None),
                   getattr(og, "main_window", None)):
        if holder is not None:
            candidates.append(getattr(holder, "show_notification", None))
    for candidate in candidates:
        if callable(candidate):
            return candidate
    return None


def _call_ok_alert(alert, message):
    """调用 ok 通知函数；优先带 tray=True（托盘/系统通知），签名不符时退回单参数。"""
    try:
        return alert(message, tray=True)
    except TypeError:
        return alert(message)


def _call_og_notification(func, title, message, error):
    try:
        return func(message, title=title, error=bool(error))
    except TypeError:
        return func(message)


def _coerce_hwnd(hwnd):
    if isinstance(hwnd, bool):
        return 0
    if isinstance(hwnd, int):
        return hwnd if hwnd > 0 else 0
    try:
        value = int(getattr(hwnd, "hwnd", 0) or 0)
    except (TypeError, ValueError):
        return 0
    return value if value > 0 else 0


def _resolve_hwnd():
    """尝试从 ok 运行时拿一个窗口句柄；拿不到返回 0（安全跳过闪烁）。"""
    try:
        from ok import og
    except Exception:
        return 0
    holders = [
        og,
        getattr(og, "device_manager", None),
        getattr(getattr(og, "device_manager", None), "hwnd_window", None),
        getattr(og, "app", None),
        getattr(og, "ok", None),
    ]
    for holder in holders:
        if holder is None:
            continue
        try:
            value = _coerce_hwnd(getattr(holder, "hwnd", 0))
        except Exception:
            continue
        if value:
            return value
    return 0


def flash_windows_taskbar(hwnd=None, *, user32=None, count=3):
    """可选任务栏闪烁：非 Windows / 无句柄 / 调用失败一律返回 False，不抛异常。"""
    try:
        handle = _coerce_hwnd(hwnd) or _resolve_hwnd()
        if not handle:
            return False
        if user32 is None:
            if os.name != "nt":
                return False
            import ctypes
            user32 = ctypes.windll.user32
        flash = getattr(user32, "FlashWindow", None)
        if not callable(flash):
            return False
        for _ in range(max(1, int(count))):
            flash(handle, True)
        return True
    except Exception as exc:
        logger.warning("任务栏闪烁失败（忽略）: %s", exc)
        return False


def notify_task(kind, task_name="", reason="", *, title=None, message=None,
                alert_error=None, alert_info=None, flash_taskbar=False,
                flash_hwnd=None, flash_fn=None, flash_count=3):
    """发送任务暂停/失败/完成通知；永不抛异常，结果见 `NotifyResult`。

    - `alert_error` / `alert_info` 可注入（单测 mock）；缺省用 ok.core.notifications。
    - ok 通知通道异常时退回 og.show_notification；再失败记 `errors` 并返回 delivered=False。
    - `flash_taskbar=True` 时可选调用任务栏闪烁（`flash_fn(hwnd)` 可注入；异常安全降级）。
    """
    if kind not in VALID_KINDS:
        raise ValueError("unknown notification kind: %r" % (kind,))
    if message is not None:
        title_text = _clean(title) if title else KIND_TITLES[kind]
        message_text = _clean(message)
    else:
        title_text, message_text = format_task_notification(kind, task_name, reason)
        if title:
            title_text = _clean(title)
    is_error = kind in (KIND_PAUSED, KIND_FAILED)
    result = NotifyResult(kind=kind, title=title_text, message=message_text)

    alert = None
    if kind == KIND_COMPLETED:
        alert = alert_info if callable(alert_info) else None
    else:
        alert = alert_error if callable(alert_error) else None
    if alert is None:
        alert = _resolve_ok_alert(kind)
    if alert is not None:
        try:
            _call_ok_alert(alert, message_text)
            result.delivered = True
            result.channel = "ok.core.notifications"
        except Exception as exc:
            text = "%s: %s" % (type(exc).__name__, _clean(exc))
            result.errors.append("ok.core.notifications 失败：%s" % text)
            logger.warning("ok 通知发送失败，尝试退回 og.show_notification: %s", text)
    else:
        result.errors.append("ok.core.notifications 不可用")

    if not result.delivered:
        fallback = _resolve_og_notification()
        if fallback is not None:
            try:
                _call_og_notification(fallback, title_text, message_text, is_error)
                result.delivered = True
                result.channel = "og.show_notification"
            except Exception as exc:
                text = "%s: %s" % (type(exc).__name__, _clean(exc))
                result.errors.append("og.show_notification 失败：%s" % text)
                logger.warning("og.show_notification 发送失败: %s", text)
        else:
            result.errors.append("og.show_notification 不可用")

    if flash_taskbar:
        fn = flash_fn or flash_windows_taskbar
        try:
            result.flashed = bool(fn(flash_hwnd))
        except Exception as exc:
            result.flashed = False
            text = "%s: %s" % (type(exc).__name__, _clean(exc))
            result.errors.append("任务栏闪烁失败：%s" % text)
            logger.warning("任务栏闪烁异常（忽略）: %s", text)
    return result


def notify_paused(task_name="", reason="", **kwargs):
    return notify_task(KIND_PAUSED, task_name, reason, **kwargs)


def notify_failed(task_name="", reason="", **kwargs):
    return notify_task(KIND_FAILED, task_name, reason, **kwargs)


def notify_completed(task_name="", reason="", **kwargs):
    return notify_task(KIND_COMPLETED, task_name, reason, **kwargs)


__all__ = [
    "KIND_COMPLETED", "KIND_FAILED", "KIND_PAUSED", "KIND_TITLES", "VALID_KINDS",
    "NotifyResult", "flash_windows_taskbar", "format_task_notification",
    "notify_completed", "notify_failed", "notify_paused", "notify_task",
]
