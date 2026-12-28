"""僵尸游戏进程识别与清理辅助（Windows）。

借鉴 RoiPalahonpo/SilverPalace-CleanLaunch 的口径：已过启动期、没有可见主窗口
（或窗口无响应）、且 1 秒内 CPU 增量 < 5ms 的 Shipping 客户端，视为上次退出残留
的僵尸进程。默认只识别并提示；是否结束进程由全局设置页「游戏安装」（兼容旧「Game Install」）的
「自动清理残留进程」（兼容旧「Clean Zombie Processes」）显式打开（默认关闭），避免误杀正在启动/加载的游戏。
"""
import ctypes
import logging
import time
from dataclasses import dataclass

import psutil

logger = logging.getLogger(__name__)

ZOMBIE_CPU_DELTA_MS = 5.0
ZOMBIE_SAMPLE_SECONDS = 1.0
MIN_ZOMBIE_AGE_SECONDS = 30.0
TERMINATE_WAIT_SECONDS = 5.0
_WM_NULL = 0x0000
_SMTO_ABORTIFHUNG = 0x0002


@dataclass(frozen=True)
class ZombieProcess:
    pid: int
    name: str
    age_seconds: float
    cpu_delta_ms: float
    has_visible_window: bool
    responding: bool

    def describe(self):
        return (f"PID {self.pid}（{self.name}，已运行 {self.age_seconds:.0f}s，"
                f"CPU 增量 {self.cpu_delta_ms:.1f}ms，有可见窗口={self.has_visible_window}，"
                f"响应={self.responding}）")


def is_zombie(*, age_seconds, cpu_delta_ms, has_visible_window, responding,
              min_age=MIN_ZOMBIE_AGE_SECONDS, max_cpu_delta_ms=ZOMBIE_CPU_DELTA_MS):
    return (age_seconds >= min_age and cpu_delta_ms < max_cpu_delta_ms
            and (not has_visible_window or not responding))


def _win32():
    import win32gui
    import win32process
    return win32gui, win32process


def visible_window_handles(pid, require_title=False):
    """返回进程 pid 的可见顶层窗口句柄元组；查询失败抛异常由调用方保守处理。"""
    win32gui, win32process = _win32()
    handles = []

    def callback(hwnd, _):
        try:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            if require_title and win32gui.GetWindowTextLength(hwnd) <= 0:
                return True
            _, window_pid = win32process.GetWindowThreadProcessId(hwnd)
            if window_pid == pid:
                handles.append(hwnd)
        except Exception as exc:
            # 查询失败的窗口会被漏判「有可见窗口」，可能连带误判僵尸，至少留 debug 痕迹
            logger.debug("枚举窗口 hwnd=%s（pid=%s）失败（忽略）: %s", hwnd, pid, exc)
        return True

    win32gui.EnumWindows(callback, None)
    return tuple(handles)


def window_responding(hwnd, timeout_ms=1000):
    user32 = ctypes.windll.user32
    result = ctypes.c_size_t()
    ok = user32.SendMessageTimeoutW(
        hwnd, _WM_NULL, 0, 0, _SMTO_ABORTIFHUNG, timeout_ms, ctypes.byref(result))
    return bool(ok)


def _probe_window(pid):
    """返回 (有可见窗口, 是否响应)；探测失败返回 (True, True) 避免误判僵尸。"""
    try:
        handles = visible_window_handles(pid)
        if not handles:
            return False, False
        for hwnd in handles:
            try:
                if window_responding(hwnd):
                    return True, True
            except Exception:
                continue
        return True, False
    except Exception:
        return True, True


def _process_name(proc):
    try:
        info = getattr(proc, "info", None) or {}
        if info.get("name"):
            return info["name"]
    except Exception:
        pass
    try:
        return proc.name() or ""
    except Exception as exc:
        logger.debug("读取进程 %s 名称失败（忽略）: %s", getattr(proc, "pid", "?"), exc)
        return ""


def _create_time(proc):
    try:
        info = getattr(proc, "info", None) or {}
        if info.get("create_time") is not None:
            return float(info["create_time"])
    except Exception:
        pass
    try:
        return float(proc.create_time())
    except Exception as exc:
        logger.debug("读取进程 %s 创建时间失败（忽略）: %s", getattr(proc, "pid", "?"), exc)
        return None


def _cpu_ms(proc):
    try:
        times = proc.cpu_times()
        return float(times.user + times.system) * 1000.0
    except Exception as exc:
        logger.debug("读取进程 %s CPU 时间失败（忽略）: %s", getattr(proc, "pid", "?"), exc)
        return None


def detect_zombie_processes(exe_name, *, processes=None, process_iter=psutil.process_iter,
                            now=time.time, sleep=time.sleep, window_probe=_probe_window,
                            sample_seconds=ZOMBIE_SAMPLE_SECONDS,
                            min_age=MIN_ZOMBIE_AGE_SECONDS):
    """返回疑似僵尸进程列表。只读取状态，不结束任何进程。"""
    name_lower = str(exe_name).lower()
    if processes is None:
        try:
            processes = list(process_iter(["pid", "name", "create_time"]))
        except Exception as exc:
            # 静默返回空列表会让上层「没发现僵尸」，失败原因必须可查
            logger.debug("枚举系统进程失败，僵尸检测跳过: %s", exc)
            return []
    candidates = []
    current = now()
    for proc in processes or []:
        try:
            if _process_name(proc).lower() != name_lower:
                continue
            created = _create_time(proc)
            if created is None:
                continue
            age = current - created
            if age < min_age:
                continue
            has_window, responding = window_probe(proc.pid)
            if has_window and responding:
                continue
            cpu_before = _cpu_ms(proc)
            if cpu_before is None:
                continue
            candidates.append((proc, age, has_window, responding, cpu_before))
        except Exception:
            continue
    if not candidates:
        return []
    try:
        sleep(sample_seconds)
    except Exception:
        pass
    zombies = []
    for proc, age, has_window, responding, before in candidates:
        after = _cpu_ms(proc)
        if after is None:
            continue
        delta = max(0.0, after - before)
        if is_zombie(age_seconds=age, cpu_delta_ms=delta, has_visible_window=has_window,
                     responding=responding, min_age=min_age):
            zombies.append(ZombieProcess(
                pid=proc.pid, name=_process_name(proc), age_seconds=age,
                cpu_delta_ms=delta, has_visible_window=has_window, responding=responding))
    return zombies


def terminate_process(pid, wait_seconds=TERMINATE_WAIT_SECONDS):
    """强制结束指定 PID 并等待退出；确认已退出返回 True。"""
    try:
        process = psutil.Process(pid)
    except psutil.NoSuchProcess:
        return True
    except psutil.Error:
        return False
    try:
        process.kill()
    except psutil.NoSuchProcess:
        return True
    except psutil.Error:
        return False
    try:
        process.wait(timeout=wait_seconds)
        return True
    except psutil.TimeoutExpired:
        return False
    except psutil.Error:
        return False


def visible_windows_for_exe(exe_name, *, process_iter=psutil.process_iter, window_probe=None):
    """返回 exe_name 对应进程的可见顶层窗口 [(pid, hwnd), ...]。"""
    name_lower = str(exe_name).lower()
    windows = []
    try:
        processes = list(process_iter(["pid", "name"]))
    except Exception:
        return []
    probe = window_probe or visible_window_handles
    for proc in processes:
        try:
            if _process_name(proc).lower() != name_lower:
                continue
            for hwnd in probe(proc.pid) or ():
                windows.append((proc.pid, hwnd))
        except Exception:
            continue
    return windows
