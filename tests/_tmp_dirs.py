"""测试临时目录公共工具（2026-12-27 审计 P2-1）。

test_combat 的 make_temp_dir 与 test_mall / test_one_dragon 的 tmp_mall_* /
tmp_onedragon_* 目录原本各自 ``addCleanup(shutil.rmtree, ..., ignore_errors=True)``；
优雅跑完全量单测实测零残留，残留（84+10 个目录横跨多天）只来自两条路径：

1. 运行被硬中断（Ctrl+C / 崩溃 / 断电）——后续用例的 addCleanup 整体不执行；
2. Windows 上刚写出的 .py/.pyc 偶尔被杀软/索引服务短暂锁住，rmtree 忽略错误后
   静默留下半个目录。

这里统一提供：

- ``make_test_tmp_dir(tc, prefix)``：在 tests/ 下建目录并登记「有界重试」的清理；
- ``rmtree_retry(path)``：rmtree 失败后短暂等待再试，对付瞬时文件锁；
- ``sweep_stale_tmp_dirs()``：按目录名里的 PID 判断属主进程是否还活着，清扫上次
  运行的残留；活进程（含并发跑的另一份测试）的目录不动，但闲置 1 小时以上的仍按
  残留处理。首次 ``make_test_tmp_dir`` 自动触发一次 sweep（每进程一次）。

只读清理、不碰任何 configs/ 下的运行配置；判断不了进程状态时一律跳过（宁可漏扫，
不可误删并发运行的目录）。
"""

import ctypes
import os
import shutil
import time
import unittest
import uuid
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
TMP_DIR_PREFIXES = ("_combat_tmp_", "tmp_mall_", "tmp_onedragon_")
STALE_LIVE_SECONDS = 3600  # 全量单测约 5 分钟；活进程目录闲置 1 小时以上仍视为残留
RMTREE_ATTEMPTS = 3
RMTREE_DELAY_SEC = 0.5

_swept = False


def pid_alive(pid: int) -> bool:
    """只读判断进程是否存活。Windows 上不能用 os.kill(pid, 0)——那会 TerminateProcess。"""
    if pid <= 0:
        return False
    if pid == os.getpid():
        return True
    try:
        if os.name == "nt":
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if handle:
                kernel32.CloseHandle(handle)
                return True
            return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED：进程在跑但无权查询
        os.kill(pid, 0)
        return True
    except OSError:
        return False
    except Exception:
        return True  # fail-closed：判断不了就不动它


def _owner_pid(path: Path):
    name = path.name
    for prefix in TMP_DIR_PREFIXES:
        if name.startswith(prefix):
            pid_text = name[len(prefix):].split("_", 1)[0]
            return int(pid_text) if pid_text.isdigit() else None
    return None


def rmtree_retry(path, attempts: int = RMTREE_ATTEMPTS, delay: float = RMTREE_DELAY_SEC) -> None:
    """rmtree 失败（文件被瞬时锁住）后等待重试；仍失败则留给下次 sweep。"""
    target = Path(path)
    for _ in range(attempts):
        shutil.rmtree(target, ignore_errors=True)
        if not target.exists():
            return
        time.sleep(delay)


def sweep_stale_tmp_dirs(pid_alive_fn=pid_alive) -> int:
    """清扫上次运行残留的临时目录，返回删除数；活进程正在用的目录不动。"""
    now = time.time()
    removed = 0
    for prefix in TMP_DIR_PREFIXES:
        for path in TESTS_DIR.glob(f"{prefix}*"):
            if not path.is_dir():
                continue
            pid = _owner_pid(path)
            if pid is not None and pid_alive_fn(pid):
                try:
                    if now - path.stat().st_mtime < STALE_LIVE_SECONDS:
                        continue  # 并发运行/近期还在写
                except OSError:
                    continue
            rmtree_retry(path)
            if not path.exists():
                removed += 1
    return removed


def make_test_tmp_dir(tc: unittest.TestCase, prefix: str) -> Path:
    """建测试临时目录并在 tc 上登记有界重试清理；本进程首次调用先清扫历史残留。"""
    global _swept
    if not _swept:
        sweep_stale_tmp_dirs()
        _swept = True
    if not isinstance(tc, unittest.TestCase):
        raise TypeError("make_test_tmp_dir 需要 TestCase 实例来登记 addCleanup")
    path = TESTS_DIR / f"{prefix}{os.getpid()}_{uuid.uuid4().hex[:8]}"
    path.mkdir(parents=True, exist_ok=True)
    tc.addCleanup(rmtree_retry, path)
    return path
