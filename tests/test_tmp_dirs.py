"""tests/_tmp_dirs.py（测试临时目录公共工具，2026-12-27 审计 P2-1）的纯逻辑单测。

不建真实进程、不碰活目录：pid_alive 用替身注入，清扫只针对本测试自建的假残留。
"""

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests import _tmp_dirs


class PidAliveTest(unittest.TestCase):
    def test_current_pid_alive_and_non_positive_dead(self):
        self.assertTrue(_tmp_dirs.pid_alive(os.getpid()))
        self.assertFalse(_tmp_dirs.pid_alive(0))
        self.assertFalse(_tmp_dirs.pid_alive(-1))

    def test_unknown_pid_reported_dead_without_crash(self):
        # Windows 上绝不能用 os.kill(pid, 0)（那会 TerminateProcess）；未知 pid 必须判死。
        self.assertFalse(_tmp_dirs.pid_alive(99999999))


class OwnerPidTest(unittest.TestCase):
    def test_owner_pid_parsed_for_known_prefixes(self):
        for prefix in _tmp_dirs.TMP_DIR_PREFIXES:
            self.assertEqual(_tmp_dirs._owner_pid(Path(f"{prefix}1234_abcd")), 1234)
        self.assertIsNone(_tmp_dirs._owner_pid(Path("_combat_tmp_junk")))
        self.assertIsNone(_tmp_dirs._owner_pid(Path("unrelated")))


class RmtreeRetryTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(__file__).resolve().parent / "_tmp_dirs_selftest"
        self.base.mkdir(exist_ok=True)
        self.addCleanup(_tmp_dirs.rmtree_retry, self.base, 1, 0)

    def test_removes_nested_dir_with_pycache(self):
        pkg = self.base / "CharA__CharB"
        (pkg / "__pycache__").mkdir(parents=True)
        (pkg / "CharA.py").write_text("x = 1", encoding="utf-8")
        (pkg / "__pycache__" / "CharA.cpython-312.pyc").write_bytes(b"\x00")
        _tmp_dirs.rmtree_retry(self.base, attempts=1, delay=0)
        self.assertFalse(self.base.exists())

    def test_gives_up_without_raising_when_path_stuck(self):
        # 模拟 rmtree 每次都删不动（瞬时锁）：重试到上限、不抛错，目录留给下次 sweep
        with mock.patch.object(_tmp_dirs.shutil, "rmtree", new=mock.MagicMock()) as fake_rmtree:
            _tmp_dirs.rmtree_retry(self.base, attempts=2, delay=0)
            self.assertEqual(fake_rmtree.call_count, 2)
        self.assertTrue(self.base.exists())


class SweepStaleTmpDirsTest(unittest.TestCase):
    def setUp(self):
        self.fake = Path(__file__).resolve().parent / "_combat_tmp_99999990_deadbeef"
        self.fake.mkdir(exist_ok=True)
        self.addCleanup(_tmp_dirs.rmtree_retry, self.fake, 1, 0)

    def test_removes_when_owner_dead(self):
        self.assertEqual(_tmp_dirs.sweep_stale_tmp_dirs(pid_alive_fn=lambda pid: False), 1)
        self.assertFalse(self.fake.exists())

    def test_skips_live_recent_dirs(self):
        self.assertEqual(_tmp_dirs.sweep_stale_tmp_dirs(pid_alive_fn=lambda pid: True), 0)
        self.assertTrue(self.fake.exists())

    def test_removes_live_but_long_idle_dirs(self):
        # 1970 年代的时间戳 = 远超闲置阈值：即便属主 pid 活着（可能是 pid 复用），也按残留清掉
        stamp = _tmp_dirs.STALE_LIVE_SECONDS + 60
        os.utime(self.fake, (stamp, stamp))
        self.assertEqual(_tmp_dirs.sweep_stale_tmp_dirs(pid_alive_fn=lambda pid: True), 1)
        self.assertFalse(self.fake.exists())


class MakeTestTmpDirTest(unittest.TestCase):
    def test_registers_cleanup_and_removes_dir(self):
        tmp = _tmp_dirs.make_test_tmp_dir(self, "_combat_tmp_")
        self.assertTrue(tmp.name.startswith("_combat_tmp_"))
        self.assertTrue(tmp.is_dir())
        self.doCleanups()  # 立即执行已登记的清理
        self.assertFalse(tmp.exists())

    def test_requires_test_case(self):
        with self.assertRaises(TypeError):
            _tmp_dirs.make_test_tmp_dir(None, "_combat_tmp_")
