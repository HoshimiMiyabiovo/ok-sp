"""红黄闪光检测器离线测试（纯 numpy/cv2，不依赖真实游戏窗口与 ok 运行时）。

- 黄光（右键化解）/红光（Shift 闪避）证据帧命中，指标满足十字带覆盖率/带内占比门槛；
- 脱战/战斗无闪光/蓝光圈/红色 VFX 不命中；
- 相对上一帧的颜色像素突增过滤会抑制同一段持续闪光，避免重复按键；
- 入战模板特征的 FeatureSet 回归在 tests/test_launcher_page.py 的单一 TaskTestCase 类里。
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cv2
import numpy as np

from tasks.combat.flash_detector import (
    KIND_RED,
    KIND_YELLOW,
    CombatFlashDetector,
    FlashThresholds,
    analyze_flash,
)

FIXTURE_DIR = ROOT / "ok_templates"
COMBAT_HUD = FIXTURE_DIR / "combat_hud.png"
OUT_OF_COMBAT = FIXTURE_DIR / "combat_out_of_combat.jpg"
MAIN_WORLD = FIXTURE_DIR / "main_world.png"
YELLOW_FLASH_FIXTURES = (
    FIXTURE_DIR / "combat_flash_yellow_guide.jpg",
    FIXTURE_DIR / "combat_flash_yellow_41s.jpg",
)
RED_FLASH_FIXTURES = (
    FIXTURE_DIR / "combat_flash_red_guide.jpg",
    FIXTURE_DIR / "combat_flash_red_41s.jpg",
)
NO_FLASH_FIXTURES = (
    COMBAT_HUD,
    OUT_OF_COMBAT,
    MAIN_WORLD,
    FIXTURE_DIR / "combat_blue_ring_guide.jpg",
    FIXTURE_DIR / "combat_red_vfx_negative.jpg",
)


def load_image(path):
    image = cv2.imread(str(path))
    if image is None:
        raise AssertionError(f"缺少取证夹具 {path}")
    return image


class FlashDetectorTest(unittest.TestCase):
    def test_yellow_flash_evidence_detected(self):
        for path in YELLOW_FLASH_FIXTURES:
            with self.subTest(fixture=path.name):
                detector = CombatFlashDetector()
                detection = detector.detect(load_image(path))
                self.assertIsNotNone(detection, f"黄光证据帧应命中: {path.name}")
                self.assertEqual(detection.kind, KIND_YELLOW)
                yellow = detection.yellow
                self.assertTrue(yellow.detected)
                self.assertGreaterEqual(yellow.total, 40000)
                self.assertTrue(yellow.row_cov >= 0.40 or yellow.col_cov >= 0.45)
                self.assertTrue(yellow.row_frac >= 0.12 or yellow.col_frac >= 0.10)
                self.assertFalse(detection.red.detected)

    def test_red_flash_evidence_detected(self):
        for path in RED_FLASH_FIXTURES:
            with self.subTest(fixture=path.name):
                detector = CombatFlashDetector()
                detection = detector.detect(load_image(path))
                self.assertIsNotNone(detection, f"红光证据帧应命中: {path.name}")
                self.assertEqual(detection.kind, KIND_RED)
                red = detection.red
                self.assertTrue(red.detected)
                self.assertGreaterEqual(red.total, 50000)
                self.assertGreaterEqual(red.row_cov, 0.50)
                self.assertGreaterEqual(red.col_cov, 0.35)
                self.assertGreaterEqual(red.row_frac, 0.08)
                self.assertGreaterEqual(red.col_frac, 0.03)
                self.assertFalse(detection.yellow.detected)

    def test_non_flash_frames_not_detected(self):
        for path in NO_FLASH_FIXTURES:
            with self.subTest(fixture=path.name):
                detector = CombatFlashDetector()
                self.assertIsNone(detector.detect(load_image(path)))
                metrics = detector.analyze(load_image(path))
                self.assertFalse(metrics.red.detected)
                self.assertFalse(metrics.yellow.detected)

    def test_spike_filter_suppresses_persistent_flash_like_scene(self):
        # 合成持续黄光十字：绝对阈值能过，但同一段持续画面只允许首帧触发
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        yellow_bgr = (0, 200, 255)
        frame[500:530, 100:1820] = yellow_bgr
        frame[200:900, 900:930] = yellow_bgr
        detector = CombatFlashDetector()
        self.assertIsNotNone(detector.detect(frame))
        for _ in range(3):
            self.assertIsNone(detector.detect(frame))
        detector.reset()
        self.assertIsNotNone(detector.detect(frame))

    def test_spike_filter_allows_new_flash_after_dark_frames(self):
        flash = load_image(YELLOW_FLASH_FIXTURES[1])
        dark = load_image(OUT_OF_COMBAT)
        detector = CombatFlashDetector()
        self.assertIsNone(detector.detect(dark))
        self.assertEqual(detector.detect(flash).kind, KIND_YELLOW)
        self.assertIsNone(detector.detect(dark))
        self.assertEqual(detector.detect(flash).kind, KIND_YELLOW)

    def test_analyze_empty_frame_and_invalid_input(self):
        empty = analyze_flash(np.zeros((1080, 1920, 3), dtype=np.uint8), KIND_RED)
        self.assertEqual(empty.total, 0)
        self.assertFalse(empty.detected)
        with self.assertRaises(ValueError):
            analyze_flash(np.zeros((1080, 1920), dtype=np.uint8), KIND_RED)
        with self.assertRaises(ValueError):
            analyze_flash(np.zeros((1080, 1920, 3), dtype=np.uint8), "blue")

    def test_thresholds_are_configurable(self):
        frame = load_image(YELLOW_FLASH_FIXTURES[1])
        strict = FlashThresholds(yellow_total_min=10_000_000)
        result = analyze_flash(frame, KIND_YELLOW, strict)
        self.assertFalse(result.detected)
        self.assertGreater(result.total, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
