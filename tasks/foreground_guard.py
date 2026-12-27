"""前台窗口守卫（Windows）：强切游戏窗口到前台，专治「启动器隐藏窗口霸占前台」。

2026-12-25 实机（卡死 26 分钟）：启动器 `SilverPalaceLauncherCN.exe` 点「开始游戏」后
把自身窗口隐藏（`IsWindowVisible=False`），但 Windows 的 `GetForegroundWindow()` 仍返回
那个隐藏的 Qt 窗口。此时后台进程的 `SetForegroundWindow` 一律被拒——ok 自带的
`HwndWindow.bring_to_front()` 只报 `(0, 'SetForegroundWindow', 'No error message is available')`，
外层 runner 的 `AttachThreadInput` 兜底也失败。Pynput 输入层在非前台时
`should_capture()` 返回 False，而 `TaskExecutor.sleep()` 在这种状态下只空转不计时，
`next_frame()` 的 6s 超时永远走不到 → 主线程永久阻塞。

本模块不依赖 ok 框架，提供多种强切前台手段，任一让
`GetForegroundWindow() == hwnd` 且窗口可见即算成功：

1. 常规 `BringWindowToTop + SetForegroundWindow`；
2. 模拟一次 Alt 按键：本进程因此成为「收到最后输入事件」的进程，重新获得切前台资格
   （2026-12-25 实机：启动器隐藏窗口占着前台时，只有这一步把游戏窗口切了过去）；
3. `AttachThreadInput` 挂到当前前台线程后再 `SetForegroundWindow`；
4. 最小化后还原再 `SetForegroundWindow`（最后手段）。

所有函数都是纯只读/窗口管理调用，不发游戏内输入；非 Windows 或调用失败一律返回
False/空值，不抛异常（调用方 `GameTaskBase._ensure_foreground` 负责重试与失败出口）。
"""

import ctypes
import ctypes.wintypes as wt
import os
import time

VK_MENU = 0x12
KEYEVENTF_KEYUP = 0x0002
SW_MINIMIZE = 6
SW_RESTORE = 9

_user32_cache = None


def _api():
    """懒加载 user32（就地声明 argtypes，避免 64 位下句柄被截断）。"""
    global _user32_cache
    if _user32_cache is not None:
        return _user32_cache
    if os.name != "nt":
        raise RuntimeError("foreground_guard 只支持 Windows")
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.GetForegroundWindow.argtypes = ()
    u.GetForegroundWindow.restype = ctypes.c_void_p
    u.IsWindowVisible.argtypes = [ctypes.c_void_p]
    u.IsWindowVisible.restype = ctypes.c_int
    u.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
    u.GetWindowTextW.restype = ctypes.c_int
    u.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(wt.DWORD)]
    u.GetWindowThreadProcessId.restype = wt.DWORD
    u.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    u.SetForegroundWindow.restype = ctypes.c_int
    u.BringWindowToTop.argtypes = [ctypes.c_void_p]
    u.BringWindowToTop.restype = ctypes.c_int
    u.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    u.ShowWindow.restype = ctypes.c_int
    u.IsIconic.argtypes = [ctypes.c_void_p]
    u.IsIconic.restype = ctypes.c_int
    u.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, ctypes.c_int]
    u.AttachThreadInput.restype = ctypes.c_int
    u.keybd_event.argtypes = [wt.BYTE, wt.BYTE, wt.DWORD, ctypes.c_size_t]
    u.keybd_event.restype = None
    # GetCurrentThreadId 在 kernel32 而不是 user32！以前写成 u.GetCurrentThreadId 会让 _api()
    # 每次都在这一行抛 AttributeError，被各函数 except 吞成 False/0：前台守卫整条失灵
    # （2026-12-27 实机：LauncherTask 冷启动把可见窗口报成 IsWindowVisible=False 卡满 120s）。
    # 挂到 u 上保留 `_api().GetCurrentThreadId()` 旧调用点与离线 FakeApi 测试兼容。
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.GetCurrentThreadId.argtypes = ()
    k.GetCurrentThreadId.restype = wt.DWORD
    u.GetCurrentThreadId = k.GetCurrentThreadId
    _user32_cache = u
    return u


def get_foreground_hwnd():
    """当前系统前台窗口句柄；取不到（含 0）返回 0。"""
    if os.name != "nt":
        return 0
    try:
        return int(_api().GetForegroundWindow() or 0)
    except Exception:
        return 0


def window_visible(hwnd):
    try:
        return bool(hwnd) and bool(_api().IsWindowVisible(int(hwnd)))
    except Exception:
        return False


def window_title(hwnd):
    try:
        buf = ctypes.create_unicode_buffer(256)
        _api().GetWindowTextW(int(hwnd), buf, 256)
        return buf.value
    except Exception:
        return ""


def window_pid(hwnd):
    try:
        pid = wt.DWORD(0)
        _api().GetWindowThreadProcessId(int(hwnd), ctypes.byref(pid))
        return int(pid.value)
    except Exception:
        return 0


def hidden_foreground_hwnd():
    """当前前台窗口是不可见窗口时返回该 hwnd，否则 0（正常可见前台/没有前台都返回 0）。"""
    fg = get_foreground_hwnd()
    if fg and not window_visible(fg):
        return fg
    return 0


def is_front(hwnd):
    """hwnd 是否就是前台窗口且可见（与 ok 的 is_foreground_window 口径一致）。"""
    hwnd = int(hwnd or 0)
    return bool(hwnd) and get_foreground_hwnd() == hwnd and window_visible(hwnd)


def describe_foreground(game_hwnd=0):
    """当前前台状态的一行诊断文本（日志/失败消息用）。"""
    fg = get_foreground_hwnd()
    if not fg:
        text = "当前没有前台窗口（GetForegroundWindow=0）"
    else:
        text = (f"当前前台 hwnd={fg} 标题={window_title(fg)!r} pid={window_pid(fg)} "
                f"可见={window_visible(fg)}")
    if game_hwnd:
        g = int(game_hwnd)
        text += f"；目标游戏 hwnd={g} 标题={window_title(g)!r} 可见={window_visible(g)}"
    return text


def _bring_and_set(hwnd):
    u = _api()
    if u.IsIconic(hwnd):
        u.ShowWindow(hwnd, SW_RESTORE)
    u.BringWindowToTop(hwnd)
    return bool(u.SetForegroundWindow(hwnd))


def _try_basic(hwnd):
    return _bring_and_set(hwnd)


def _try_alt(hwnd):
    """模拟 Alt 按下让本进程成为「最后收到输入事件」的进程，取得切前台资格。"""
    u = _api()
    u.keybd_event(VK_MENU, 0, 0, 0)
    try:
        time.sleep(0.03)
        return _bring_and_set(hwnd)
    finally:
        u.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)


def _try_attach(hwnd):
    u = _api()
    cur = int(u.GetCurrentThreadId())
    fg = get_foreground_hwnd()
    fg_thread = int(u.GetWindowThreadProcessId(fg, None) or 0) if fg else 0
    attached = False
    if fg_thread and fg_thread != cur:
        attached = bool(u.AttachThreadInput(fg_thread, cur, True))
    try:
        return _bring_and_set(hwnd)
    finally:
        if attached:
            u.AttachThreadInput(fg_thread, cur, False)


def _try_restore(hwnd):
    # 最小化窗口的 IsWindowVisible 为 True（IsIconic 为 True）；不可见窗口可能是
    # 尚未显示的新建 UE 窗或隐藏辅助窗，对它发 SW_MINIMIZE/SW_RESTORE 只会添乱。
    if not window_visible(hwnd):
        return False
    u = _api()
    u.ShowWindow(hwnd, SW_MINIMIZE)
    time.sleep(0.08)
    u.ShowWindow(hwnd, SW_RESTORE)
    return _bring_and_set(hwnd)


# 顺序即尝试顺序：常规 → Alt 解锁 → AttachThreadInput → 最小化还原。
# 这里存函数名而不是函数对象：测试 patch 模块属性后 force_foreground 能立刻生效。
_ATTEMPT_NAMES = ("_try_basic", "_try_alt", "_try_attach", "_try_restore")


def force_foreground(hwnd, attempts=2, settle=0.05):
    """尽最大努力把 hwnd 切到前台；成功（GetForegroundWindow()==hwnd 且可见）返回 True。

    attempts 轮，每轮按 _ATTEMPT_NAMES 顺序尝试；任一步成功后立即返回。
    """
    hwnd = int(hwnd or 0)
    if not hwnd:
        return False
    if is_front(hwnd):
        return True
    rounds = max(1, int(attempts))
    for index in range(rounds):
        for name in _ATTEMPT_NAMES:
            action = globals().get(name)
            if action is None:
                continue
            try:
                action(hwnd)
            except Exception:
                pass
            if is_front(hwnd):
                return True
        if index + 1 < rounds:
            time.sleep(settle)
    return is_front(hwnd)
