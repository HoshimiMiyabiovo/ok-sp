"""僵尸进程识别纯逻辑测试（不结束真实进程）。"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tasks import process_guard
from tasks.process_guard import (
    MIN_ZOMBIE_AGE_SECONDS, ZOMBIE_CPU_DELTA_MS, ZombieProcess, detect_zombie_processes,
    is_zombie, terminate_process, visible_windows_for_exe,
)


class FakeTimes:
    def __init__(self, user, system=0.0):
        self.user = user
        self.system = system


class FakeProc:
    def __init__(self, pid, name, age, cpu_ms_values, create_time=1000.0):
        self.pid = pid
        self.info = {"name": name, "create_time": create_time}
        self._age = age
        self._cpu_values = list(cpu_ms_values)
        self.killed = False

    def cpu_times(self):
        value = self._cpu_values.pop(0) if len(self._cpu_values) > 1 else self._cpu_values[0]
        return FakeTimes(value / 1000.0)


class IsZombieTest(unittest.TestCase):
    def test_requires_old_inactive_and_no_usable_window(self):
        self.assertTrue(is_zombie(age_seconds=60, cpu_delta_ms=0.0,
                                  has_visible_window=False, responding=False))
        self.assertTrue(is_zombie(age_seconds=60, cpu_delta_ms=1.0,
                                  has_visible_window=True, responding=False))
        self.assertFalse(is_zombie(age_seconds=5, cpu_delta_ms=0.0,
                                   has_visible_window=False, responding=False))
        self.assertFalse(is_zombie(age_seconds=60, cpu_delta_ms=20.0,
                                   has_visible_window=False, responding=False))
        self.assertFalse(is_zombie(age_seconds=60, cpu_delta_ms=0.0,
                                   has_visible_window=True, responding=True))
        self.assertFalse(is_zombie(age_seconds=60, cpu_delta_ms=ZOMBIE_CPU_DELTA_MS,
                                   has_visible_window=False, responding=False))


class DetectZombieTest(unittest.TestCase):
    NOW = 1060.0

    def _proc(self, pid=42, name="SilverPalaceClient-Win64-Shipping.exe", created=1000.0,
              cpu=(100.0, 101.0)):
        return FakeProc(pid, name, self.NOW - created, cpu, create_time=created)

    def test_detects_old_windowless_low_cpu_process(self):
        proc = self._proc()
        sleeps = []
        zombies = detect_zombie_processes(
            "SilverPalaceClient-Win64-Shipping.exe", processes=[proc],
            now=lambda: self.NOW, sleep=sleeps.append, window_probe=lambda pid: (False, False))
        self.assertEqual(len(zombies), 1)
        self.assertEqual(zombies[0].pid, 42)
        self.assertLess(zombies[0].cpu_delta_ms, 5.0)
        self.assertEqual(sleeps, [process_guard.ZOMBIE_SAMPLE_SECONDS])

    def test_ignores_young_process(self):
        proc = self._proc(created=self.NOW - 5)
        sleeps = []
        zombies = detect_zombie_processes(
            proc.info["name"], processes=[proc], now=lambda: self.NOW,
            sleep=sleeps.append, window_probe=lambda pid: (False, False),
            min_age=MIN_ZOMBIE_AGE_SECONDS)
        self.assertEqual(zombies, [])
        self.assertEqual(sleeps, [])

    def test_ignores_live_windowed_process_without_sampling(self):
        proc = self._proc(cpu=(100.0, 100.0))
        sleeps = []
        zombies = detect_zombie_processes(
            proc.info["name"], processes=[proc], now=lambda: self.NOW,
            sleep=sleeps.append, window_probe=lambda pid: (True, True))
        self.assertEqual(zombies, [])
        self.assertEqual(sleeps, [])

    def test_unresponsive_window_low_cpu_is_zombie(self):
        proc = self._proc(cpu=(100.0, 100.5))
        zombies = detect_zombie_processes(
            proc.info["name"], processes=[proc], now=lambda: self.NOW,
            sleep=lambda s: None, window_probe=lambda pid: (True, False))
        self.assertEqual([z.pid for z in zombies], [42])

    def test_cpu_active_process_is_not_zombie(self):
        proc = self._proc(cpu=(100.0, 130.0))
        zombies = detect_zombie_processes(
            proc.info["name"], processes=[proc], now=lambda: self.NOW,
            sleep=lambda s: None, window_probe=lambda pid: (False, False))
        self.assertEqual(zombies, [])

    def test_other_exe_or_missing_create_time_skipped(self):
        other = self._proc(name="Other.exe")
        missing = self._proc(pid=43, created=1000.0)
        missing.info["create_time"] = None
        missing.create_time = mock.Mock(side_effect=RuntimeError("denied"))
        zombies = detect_zombie_processes(
            "SilverPalaceClient-Win64-Shipping.exe", processes=[other, missing],
            now=lambda: self.NOW, sleep=lambda s: None, window_probe=lambda pid: (False, False))
        self.assertEqual(zombies, [])


class TerminateProcessTest(unittest.TestCase):
    def test_no_such_process_returns_true(self):
        with mock.patch("tasks.process_guard.psutil.Process", side_effect=process_guard.psutil.NoSuchProcess(1)):
            self.assertTrue(terminate_process(123))

    def test_kill_and_wait(self):
        fake = mock.Mock()
        with mock.patch("tasks.process_guard.psutil.Process", return_value=fake):
            self.assertTrue(terminate_process(123, wait_seconds=1))
        fake.kill.assert_called_once()
        fake.wait.assert_called_once_with(timeout=1)

    def test_timeout_returns_false(self):
        fake = mock.Mock()
        fake.wait.side_effect = process_guard.psutil.TimeoutExpired(123, 1)
        with mock.patch("tasks.process_guard.psutil.Process", return_value=fake):
            self.assertFalse(terminate_process(123, wait_seconds=1))


class VisibleWindowsTest(unittest.TestCase):
    def test_matches_exe_name(self):
        procs = [SimpleNamespace(pid=1, info={"name": "Game.exe"}),
                 SimpleNamespace(pid=2, info={"name": "Other.exe"})]
        found = visible_windows_for_exe(
            "Game.exe", process_iter=lambda attrs: procs,
            window_probe=lambda pid: (100 + pid, 200 + pid) if pid == 1 else ())
        self.assertEqual(found, [(1, 101), (1, 201)])

    def test_describe_contains_pid_and_flags(self):
        item = ZombieProcess(42, "Game.exe", 120.0, 1.5, False, False)
        text = item.describe()
        self.assertIn("PID 42", text)
        self.assertIn("CPU 增量 1.5ms", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
