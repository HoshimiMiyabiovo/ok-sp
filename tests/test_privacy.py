"""隐私脱敏：截图遮罩、OCR 文本清洗与失败取证接线（离线纯逻辑）。"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import BaseTask, TaskDisabledException
from tasks.game_base import GameTaskBase
from tasks.privacy import MASK_REGIONS_1080P, mask_private_frame, scrub_text


class FakeTask(GameTaskBase):
    def __init__(self, frame=None):
        self.config = {}
        self.logs = []
        self._frame = frame

    @property
    def frame(self):
        return self._frame

    def log_info(self, message):
        self.logs.append(str(message))


class MaskTest(unittest.TestCase):
    def test_1080p_regions_are_blacked_and_center_preserved(self):
        frame = np.full((1080, 1920, 3), 200, dtype=np.uint8)
        masked = mask_private_frame(frame)
        self.assertIsNot(masked, frame)
        self.assertTrue(np.all(frame == 200), "原帧不能被修改")
        for left, top, right, bottom in MASK_REGIONS_1080P:
            self.assertTrue(np.all(masked[top:bottom, left:right] == 0))
        self.assertTrue(np.all(masked[400:900, 900:1400] == 200))

    def test_regions_scale_with_resolution(self):
        frame = np.full((720, 1280, 3), 180, dtype=np.uint8)
        masked = mask_private_frame(frame)
        # 1080p 左下 UID 区 (0,995,530,1080) 映射到 720p 底部
        self.assertTrue(np.all(masked[663:720, 0:353] == 0))
        self.assertTrue(np.all(masked[300:500, 600:900] == 180))

    def test_alpha_channel_preserved(self):
        frame = np.full((1080, 1920, 4), 120, dtype=np.uint8)
        masked = mask_private_frame(frame)
        self.assertTrue(np.all(masked[995:1080, 0:530, 3] == 255))

    def test_none_and_empty_inputs(self):
        self.assertIsNone(mask_private_frame(None))
        empty = np.zeros((0, 0, 3), dtype=np.uint8)
        self.assertEqual(mask_private_frame(empty).shape, (0, 0, 3))


class ScrubTextTest(unittest.TestCase):
    def test_uid_label_and_long_digits_are_scrubbed(self):
        uid_label = "UID: "
        long_id = "1234567890"
        self.assertEqual(scrub_text(uid_label + long_id), "UID:****")
        self.assertEqual(scrub_text("u丨d：" + "98765432"), "UID:****")
        self.assertEqual(scrub_text("引D " + "12345678" + " abc"), "UID:**** abc")
        self.assertEqual(scrub_text("编号 " + long_id), "编号 <id>")
        self.assertEqual(scrub_text(uid_label + long_id + " | 待办事项"), "UID:**** | 待办事项")

    def test_normal_text_and_short_numbers_unchanged(self):
        self.assertEqual(scrub_text("待办事项 领取 1234 56"), "待办事项 领取 1234 56")
        self.assertEqual(scrub_text("邮件数：11/1000"), "邮件数：11/1000")
        self.assertEqual(scrub_text(None), "")


class FailureEvidenceTest(unittest.TestCase):
    def test_screenshot_override_masks_saved_copy(self):
        frame = np.full((1080, 1920, 3), 200, dtype=np.uint8)
        task = FakeTask(frame)
        captured = {}

        def fake_base_screenshot(self, name=None, frame=None, show_box=False, frame_box=None):
            captured["frame"] = frame
            return "saved"

        with mock.patch.object(BaseTask, "screenshot", fake_base_screenshot):
            self.assertEqual(task.screenshot("failed"), "saved")
        self.assertEqual(captured["frame"].shape, frame.shape)
        self.assertTrue(np.all(captured["frame"][995:1080, 0:530] == 0))
        self.assertTrue(np.all(frame[995:1080, 0:530] == 200))

    def test_fail_with_evidence_scrubs_ocr_in_log(self):
        task = FakeTask()
        boxes = [SimpleNamespace(name="UID: " + "1234567890"), SimpleNamespace(name="待办事项")]
        with mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=boxes) as ocr:
            with self.assertRaises(TaskDisabledException):
                task._fail_with_evidence("failed", "shot_name")
        shot.assert_called_once_with("shot_name")
        ocr.assert_called_once_with(log=False)
        joined = "\n".join(task.logs)
        self.assertIn("UID:****", joined)
        self.assertIn("待办事项", joined)
        self.assertNotIn("1234567890", joined)


if __name__ == "__main__":
    unittest.main(verbosity=2)
