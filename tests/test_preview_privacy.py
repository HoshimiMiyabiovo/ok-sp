"""预览 UID 遮挡单测：只改预览副本、真实对接口径与安装钩子（离线，不涉及真实窗口）。"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok.core.screenshot import Screenshot
from tasks import preview_privacy as pp
from tasks.preview_privacy import (
    OVERLAY_PAINTER_KEY,
    PREVIEW_REGIONS_1080P,
    SCREENSHOT_PROCESSOR_KEY,
    UID_HIDDEN_LABEL,
    UID_REGION_1080P,
    install,
    install_overlay_hook,
    label_font_path,
    make_chained_processor,
    overlay_uid_painter,
    redact_preview_frame,
    redact_preview_frame_with_info,
    remove_overlay_hook,
)


def make_frame(height=1080, width=1920, channels=3):
    """生成有纹理的测试帧（坐标网格 + 通道偏移），便于判断区域是否被改动。"""
    y, x = np.mgrid[0:height, 0:width]
    if channels == 1:
        base = ((x * 3 + y * 5) % 251).astype(np.uint8)
        return base.reshape(height, width, 1)
    frame = np.empty((height, width, channels), dtype=np.uint8)
    frame[:, :, 0] = (x * 3 + y * 5) % 256
    frame[:, :, 1] = (x * 7 + y * 2) % 256
    frame[:, :, 2] = (x + y * 11) % 256
    if channels == 4:
        frame[:, :, 3] = 255
    return frame


def _expected_rect(width, height, region):
    left, top, right, bottom = region
    x1 = max(0, min(width, left * width // 1920))
    y1 = max(0, min(height, top * height // 1080))
    x2 = max(x1, min(width, (right * width + 1919) // 1920))
    y2 = max(y1, min(height, (bottom * height + 1079) // 1080))
    return x1, y1, x2, y2


class FakeOverlay:
    def __init__(self):
        self.draw_calls = []
        self.clear_calls = []

    def draw(self, key, callback, duration=None):
        self.draw_calls.append((key, callback, duration))

    def clear_draw(self, key=None):
        self.clear_calls.append(key)


class PreviewRedactionTest(unittest.TestCase):
    def test_copy_only_and_regions_mosaic_with_label(self):
        frame = make_frame()
        snapshot = frame.copy()
        renderer = mock.Mock(return_value=True)
        info = redact_preview_frame_with_info(frame, label_renderer=renderer)
        # 原识别帧完全不变；返回的是副本
        self.assertTrue(np.array_equal(frame, snapshot))
        self.assertIsNot(info.frame, frame)
        self.assertEqual(info.frame.shape, frame.shape)
        self.assertEqual(info.label, UID_HIDDEN_LABEL)
        self.assertEqual(UID_HIDDEN_LABEL, "UID 已隐藏")
        self.assertTrue(info.label_drawn)
        self.assertEqual(len(info.masked_rects), len(PREVIEW_REGIONS_1080P))
        for index, region in enumerate(PREVIEW_REGIONS_1080P):
            rect = _expected_rect(1920, 1080, region)
            self.assertEqual(info.masked_rects[index], rect)
            x1, y1, x2, y2 = rect
            self.assertFalse(np.array_equal(info.frame[y1:y2, x1:x2], frame[y1:y2, x1:x2]))
        # 中央 / 非隐私区域像素保持原样
        self.assertTrue(np.array_equal(info.frame[400:900, 900:1400], frame[400:900, 900:1400]))
        # 标签画在左下 UID 区内，并收到正确文案
        renderer.assert_called_once()
        _image, label, rect = renderer.call_args.args
        self.assertEqual(label, "UID 已隐藏")
        self.assertEqual(rect, info.label_rect)
        ux1, uy1, ux2, uy2 = info.masked_rects[0]
        lx1, ly1, lx2, ly2 = rect
        self.assertTrue(ux1 <= lx1 < lx2 <= ux2)
        self.assertTrue(uy1 <= ly1 < ly2 <= uy2)
        # 马赛克块内像素一致（避开标签条取左下角底部一行）
        row = uy2 - 3
        self.assertEqual(tuple(info.frame[row, 4]), tuple(info.frame[row, 12]))

    def test_default_renderer_paints_label_banner_and_text(self):
        frame = make_frame()
        snapshot = frame.copy()
        info = redact_preview_frame_with_info(frame)
        self.assertTrue(np.array_equal(frame, snapshot))
        self.assertEqual(info.label, "UID 已隐藏")
        self.assertTrue(info.label_rect)
        lx1, ly1, lx2, ly2 = info.label_rect
        self.assertFalse(np.array_equal(info.frame[ly1:ly2, lx1:lx2], frame[ly1:ly2, lx1:lx2]))
        if label_font_path() is not None:
            self.assertTrue(info.label_drawn, "Windows 字体存在时应成功写入中文标签")
        else:
            self.assertFalse(info.label_drawn)

    def test_scales_to_720p(self):
        frame = make_frame(720, 1280)
        snapshot = frame.copy()
        info = redact_preview_frame_with_info(frame)
        self.assertTrue(np.array_equal(frame, snapshot))
        self.assertEqual(info.masked_rects[0], _expected_rect(1280, 720, UID_REGION_1080P))
        x1, y1, x2, y2 = info.masked_rects[0]
        self.assertFalse(np.array_equal(info.frame[y1:y2, x1:x2], frame[y1:y2, x1:x2]))
        self.assertTrue(np.array_equal(info.frame[250:450, 500:900], frame[250:450, 500:900]))

    def test_grayscale_and_bgra_inputs(self):
        gray = make_frame(1080, 1920, channels=1)[:, :, 0]
        gray_snapshot = gray.copy()
        info = redact_preview_frame_with_info(gray)
        self.assertEqual(info.frame.shape, gray.shape)
        self.assertTrue(np.array_equal(gray, gray_snapshot))
        x1, y1, x2, y2 = info.masked_rects[0]
        self.assertFalse(np.array_equal(info.frame[y1:y2, x1:x2], gray[y1:y2, x1:x2]))
        bgra = make_frame(1080, 1920, channels=4)
        bgra_snapshot = bgra.copy()
        info = redact_preview_frame_with_info(bgra)
        self.assertEqual(info.frame.shape, bgra.shape)
        self.assertTrue(np.array_equal(bgra, bgra_snapshot))
        self.assertTrue(np.all(info.frame[:, :, 3] == 255))
        self.assertTrue(np.array_equal(info.frame[400:900, 900:1400, :3], bgra[400:900, 900:1400, :3]))

    def test_none_empty_and_non_array_inputs(self):
        self.assertIsNone(redact_preview_frame(None))
        self.assertIsNone(redact_preview_frame_with_info(None).frame)
        empty = np.zeros((0, 0, 3), dtype=np.uint8)
        self.assertEqual(redact_preview_frame(empty).shape, (0, 0, 3))
        sentinel = object()
        self.assertIs(redact_preview_frame(sentinel), sentinel)

    def test_mosaic_false_uses_opaque_cover(self):
        frame = make_frame()
        info = redact_preview_frame_with_info(frame, mosaic=False, label_renderer=lambda *_a: True)
        x1, y1, x2, y2 = info.masked_rects[0]
        # 标签区外的左下区域被纯黑覆盖
        self.assertTrue(np.all(info.frame[y2 - 5:y2, x1:x2] == 0))
        self.assertTrue(np.array_equal(frame, make_frame()))


class PreviewInstallTest(unittest.TestCase):
    def test_install_chains_existing_processor_and_is_idempotent(self):
        calls = []
        def existing(src):
            calls.append("existing")
            return src
        cfg = {SCREENSHOT_PROCESSOR_KEY: existing}
        overlay = FakeOverlay()
        result = install(config=cfg, overlay=overlay)
        self.assertTrue(result.installed)
        self.assertTrue(result.chained)
        self.assertIs(result.previous, existing)
        self.assertTrue(result.overlay_installed)
        wrapper = cfg[SCREENSHOT_PROCESSOR_KEY]
        self.assertTrue(callable(wrapper))
        self.assertTrue(getattr(wrapper, "_preview_privacy_installed"))
        frame = make_frame()
        snapshot = frame.copy()
        preview = wrapper(frame)
        self.assertEqual(calls, ["existing"])
        self.assertTrue(np.array_equal(frame, snapshot))
        self.assertIsNot(preview, frame)
        x1, y1, x2, y2 = _expected_rect(1920, 1080, UID_REGION_1080P)
        self.assertFalse(np.array_equal(preview[y1:y2, x1:x2], frame[y1:y2, x1:x2]))
        self.assertTrue(np.array_equal(preview[400:900, 900:1400], frame[400:900, 900:1400]))
        again = install(config=cfg, overlay=overlay)
        self.assertTrue(again.installed)
        self.assertIn("幂等", again.message)
        self.assertIs(cfg[SCREENSHOT_PROCESSOR_KEY], wrapper)
        self.assertTrue(overlay.draw_calls)
        key, callback, duration = overlay.draw_calls[-1]
        self.assertEqual(key, OVERLAY_PAINTER_KEY)
        self.assertIs(callback, overlay_uid_painter)
        self.assertIsNone(duration)
        self.assertTrue(remove_overlay_hook(overlay))
        self.assertEqual(overlay.clear_calls, [OVERLAY_PAINTER_KEY])

    def test_install_without_config_reports_not_installed(self):
        with mock.patch.object(pp, "resolve_config", return_value=None), \
                mock.patch.object(pp, "resolve_overlay", return_value=None):
            result = install()
        self.assertFalse(result.installed)
        self.assertFalse(result.overlay_installed)
        self.assertIn("配置", result.message)
        self.assertFalse(install_overlay_hook(None))
        self.assertFalse(install_overlay_hook(object()))
        self.assertFalse(remove_overlay_hook(object()))

    def test_make_chained_processor_handles_previous_output(self):
        def previous(src):
            return src
        processor = make_chained_processor(previous)
        frame = make_frame(720, 1280)
        snapshot = frame.copy()
        out = processor(frame)
        self.assertTrue(np.array_equal(frame, snapshot))
        self.assertIsNot(out, frame)
        x1, y1, x2, y2 = _expected_rect(1280, 720, UID_REGION_1080P)
        self.assertFalse(np.array_equal(out[y1:y2, x1:x2], frame[y1:y2, x1:x2]))
        self.assertIsNone(processor(None))

    def test_real_screenshot_to_pil_image_hook_only_changes_preview_copy(self):
        cfg = {}
        result = install(config=cfg)
        self.assertTrue(result.installed)
        processor = cfg[SCREENSHOT_PROCESSOR_KEY]
        frame = make_frame()
        snapshot = frame.copy()
        shot = Screenshot.__new__(Screenshot)
        fake_og = SimpleNamespace(
            config={"blur_area": None, SCREENSHOT_PROCESSOR_KEY: processor},
            global_config=None,
        )
        with mock.patch("ok.core.screenshot.og", fake_og):
            pil_image = shot.to_pil_image(frame)
        self.assertIsNotNone(pil_image)
        # 识别帧（Python 侧 numpy 数组）保持原样
        self.assertTrue(np.array_equal(frame, snapshot))
        rgb = np.asarray(pil_image)
        self.assertEqual(rgb.shape, (1080, 1920, 3))
        # 中央区域 RGB 与原始帧一致（BGR→RGB）
        self.assertTrue(np.array_equal(rgb[400:900, 900:1400], frame[400:900, 900:1400][:, :, ::-1]))
        # 左下 UID 区域在预览图上被遮挡/马赛克
        x1, y1, x2, y2 = _expected_rect(1920, 1080, UID_REGION_1080P)
        self.assertFalse(np.array_equal(rgb[y1:y2, x1:x2], frame[y1:y2, x1:x2][:, :, ::-1]))

    def test_overlay_painter_degrades_without_hdc(self):
        self.assertFalse(overlay_uid_painter(SimpleNamespace(), None))
        self.assertFalse(overlay_uid_painter(SimpleNamespace(hdc=None, ratio=1.0), fake_overlay()))


def fake_overlay():
    return SimpleNamespace(_width=1920, _height=1080)


if __name__ == "__main__":
    unittest.main(verbosity=2)
