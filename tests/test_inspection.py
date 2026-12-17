"""只读巡检任务（ScreenReadTask / DailyInspectionTask）的接线测试：不连真实窗口。

2026-12-17 实机暴露：新进程里设备还没绑到游戏窗口时 next_frame() 拿不到画面
（「没有收到画面」），两个只读任务都改成先 _attach_game() 再前台取帧。
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import TaskDisabledException
from tasks.inspection import DailyInspectionTask, INSPECTION_MODULES, ScreenReadTask, text_pattern


class FakeScreenRead(ScreenReadTask):
    """绕过 BaseTask.__init__（它会拉起运行时），只保留被测方法要用的字段。"""

    def __init__(self, config=None, frame=None):
        self.config = dict(config or {})
        self.logs = []
        self.infos = {}
        self._fake_frame = frame if frame is not None else SimpleNamespace(size=(1920, 1080))

    @property
    def frame(self):
        return self._fake_frame

    def log_info(self, message):
        self.logs.append(str(message))

    def log_error(self, message):
        self.logs.append("ERROR " + str(message))

    def info_set(self, key, value):
        self.infos[key] = value


class FakeDailyInspection(DailyInspectionTask):
    def __init__(self, config=None, frame=None):
        self.config = dict(config or {})
        self.logs = []
        self.infos = {}
        self._fake_frame = frame if frame is not None else SimpleNamespace(size=(1920, 1080))

    @property
    def frame(self):
        return self._fake_frame

    def log_info(self, message):
        self.logs.append(str(message))

    def log_error(self, message):
        self.logs.append("ERROR " + str(message))

    def info_set(self, key, value):
        self.infos[key] = value


class ScreenReadTest(unittest.TestCase):
    def test_requires_admin(self):
        task = FakeScreenRead()
        with mock.patch("tasks.inspection.is_admin", return_value=False):
            with self.assertRaises(TaskDisabledException) as ctx:
                task.run()
        self.assertIn("管理员", str(ctx.exception))

    def test_attaches_game_and_reads_foreground_frame(self):
        task = FakeScreenRead()
        order = []
        boxes = [SimpleNamespace(name="待办事项"), SimpleNamespace(name="城中漫游")]
        with mock.patch("tasks.inspection.is_admin", return_value=True), \
                mock.patch.object(task, "_attach_game", side_effect=lambda: order.append("attach")), \
                mock.patch.object(task, "_foreground_frame", side_effect=lambda: order.append("frame")), \
                mock.patch.object(task, "ocr", return_value=boxes) as ocr, \
                mock.patch.object(task, "screenshot") as shot:
            task.run()
        self.assertEqual(order, ["attach", "frame"])
        self.assertEqual(ocr.call_args.kwargs["frame"], task._fake_frame)
        self.assertEqual(task.infos["识别文字块数"], 2)
        self.assertIn("待办事项", task.infos["识别文字（仅供核对，观察到≠已完成）"])
        shot.assert_called_once_with("inspection_screen")
        self.assertTrue(any("未发送任何输入" in line for line in task.logs))

    def test_missing_frame_is_reported_not_raised(self):
        task = FakeScreenRead(frame=SimpleNamespace(size=()))
        with mock.patch("tasks.inspection.is_admin", return_value=True), \
                mock.patch.object(task, "_attach_game"), \
                mock.patch.object(task, "_foreground_frame"):
            task.run()
        self.assertTrue(any("没有收到画面" in line for line in task.logs))


class DailyInspectionTest(unittest.TestCase):
    def test_reports_observed_and_unconfirmed_per_module(self):
        task = FakeDailyInspection()
        boxes = [SimpleNamespace(name="待办事项"), SimpleNamespace(name="城中漫游")]
        with mock.patch("tasks.inspection.is_admin", return_value=True), \
                mock.patch.object(task, "_attach_game"), \
                mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "ocr", return_value=boxes):
            task.run()
        self.assertIn("观察到", task.infos["待办事项"])
        self.assertIn("未确认", task.infos["邮箱"])
        self.assertTrue(any("未发送任何输入" in line for line in task.logs))

    def test_unknown_module_skips(self):
        task = FakeDailyInspection({"巡检模块": "不存在的模块"})
        with mock.patch("tasks.inspection.is_admin", return_value=True), \
                mock.patch.object(task, "_attach_game"), \
                mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "ocr", return_value=[]):
            task.run()
        self.assertIn("未配置该模块的判定文案", task.infos["不存在的模块"])

    def test_requires_admin(self):
        task = FakeDailyInspection()
        with mock.patch("tasks.inspection.is_admin", return_value=False):
            with self.assertRaises(TaskDisabledException):
                task.run()


class TextPatternTest(unittest.TestCase):
    def test_tolerates_ocr_spacing(self):
        pattern = text_pattern(INSPECTION_MODULES["待办事项"][0])
        self.assertTrue(pattern.search("待办事项"))
        self.assertTrue(pattern.search("待 办 事 项"))
        self.assertFalse(pattern.search("待办事项列表"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
