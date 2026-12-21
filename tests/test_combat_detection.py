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

# 2026-12-18 三段 1080p 实战视频补的脱敏回归夹具（左下 UID/延迟、右上 B 站水印已涂黑；
# 左上在源帧里只有 Esc/小地图/击败敌人计数，无头像/昵称等个人信息）：
# - combat_flash_yellow_combat_nj1636.jpg: BV1njUazaEpL.mp4 frame 1636 (t=54.533s) 旧/新阈值均命中；
# - combat_flash_yellow_combat_nj499.jpg:  BV1njUazaEpL.mp4 frame 499  (t=16.633s) 旧阈值 1080p 漏检
#   （row_frac≈0.10 低于旧阈值 0.12，实为完整金色十字闪光）；
# - combat_flash_yellow_combat_n8_2534.jpg: BV1N8C1zaEAP.mp4 frame 2534 (t=84.467s) 旧阈值漏检
#   （row_frac≈0.12 临界、旧掩码把画面算暗）；
# - combat_flash_red_combat_nj10863.jpg: BV1njUazaEpL.mp4 frame 10863 (t=362.100s) 红光；
#   旧阈值把它误判成 yellow（黄光 metrics 达标、红光 total 不够），新阈值正确返回 red；
# - combat_flash_red_combat_nj10455.jpg: BV1njUazaEpL.mp4 frame 10455 (t=348.500s) 红光回归。
YELLOW_COMBAT_FIXTURES = (
    FIXTURE_DIR / "combat_flash_yellow_combat_nj1636.jpg",
    FIXTURE_DIR / "combat_flash_yellow_combat_nj499.jpg",
    FIXTURE_DIR / "combat_flash_yellow_combat_n8_2534.jpg",
)
RED_COMBAT_FIXTURES = (
    FIXTURE_DIR / "combat_flash_red_combat_nj10863.jpg",
    FIXTURE_DIR / "combat_flash_red_combat_nj10455.jpg",
)
# 火焰/技能 VFX 与近景负样本（旧阈值在 1080p 全分辨率下的误报帧）：
# - combat_flash_fire_negative_bv1fk_1055.jpg: BV1fkCRz5ECF.mp4 frame 1055 (t=35.167s) 火焰 VFX，
#   旧阈值误报 yellow（只有竖向亮柱 col_cov=0.68、row_cov=0.13）；
# - combat_flash_fire_negative_n8_10515.jpg: BV1N8C1zaEAP.mp4 frame 10515 (t=350.500s)
#   灰姑娘火焰场景，旧阈值误报 yellow（橙色火焰 H/S 与金光不同、竖臂不足）；
# - combat_flash_fire_negative_n8_10606.jpg: BV1N8C1zaEAP.mp4 frame 10606 (t=353.533s)
#   火焰场景，旧阈值误报 red（火焰橙红 H≈2-5 被旧 red H<=8 分支当成红光）；
# - combat_flash_fire_negative_n8_9087.jpg: BV1N8C1zaEAP.mp4 frame 9087 (t=302.900s)
#   人脸近景高光（竖向高光 col_cov=0.50、row_cov=0.10），旧阈值误报 yellow。
FIRE_NEGATIVE_FIXTURES = (
    FIXTURE_DIR / "combat_flash_fire_negative_bv1fk_1055.jpg",
    FIXTURE_DIR / "combat_flash_fire_negative_n8_10515.jpg",
    FIXTURE_DIR / "combat_flash_fire_negative_n8_10606.jpg",
    FIXTURE_DIR / "combat_flash_fire_negative_n8_9087.jpg",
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

    def test_new_1080p_combat_fixtures_detected(self):
        for path in YELLOW_COMBAT_FIXTURES:
            with self.subTest(fixture=path.name):
                detector = CombatFlashDetector()
                detection = detector.detect(load_image(path))
                self.assertIsNotNone(detection, f"1080p 黄光实战帧应命中: {path.name}")
                self.assertEqual(detection.kind, KIND_YELLOW)
                self.assertTrue(detection.yellow.detected)
                self.assertIs(detector.last_detection, detection)
                self.assertIsNotNone(detector.last_metrics)
        for path in RED_COMBAT_FIXTURES:
            with self.subTest(fixture=path.name):
                detector = CombatFlashDetector()
                detection = detector.detect(load_image(path))
                self.assertIsNotNone(detection, f"1080p 红光实战帧应命中: {path.name}")
                self.assertEqual(detection.kind, KIND_RED)
                self.assertTrue(detection.red.detected)

    def test_fire_and_closeup_vfx_negatives_not_detected(self):
        for path in FIRE_NEGATIVE_FIXTURES:
            with self.subTest(fixture=path.name):
                image = load_image(path)
                detector = CombatFlashDetector()
                self.assertIsNone(detector.detect(image), f"火焰/近景 VFX 不应命中: {path.name}")
                self.assertIsNone(detector.last_detection)
                metrics = detector.analyze(image)
                self.assertFalse(metrics.red.detected)
                self.assertFalse(metrics.yellow.detected)
                # 指标要能反映真实误报原因：黄光必须横竖两臂都有证据，不能靠单臂覆盖率过线
                self.assertGreater(metrics.yellow.total, 0)

    def test_fire_vfx_frame_has_narrow_column_but_no_horizontal_cross_arm(self):
        # BV1fkCRz5ECF frame 1055（旧误报）：黄光像素只是右侧竖向亮柱，横向覆盖极低
        metrics = analyze_flash(load_image(FIRE_NEGATIVE_FIXTURES[0]), KIND_YELLOW)
        self.assertGreater(metrics.col_cov, 0.50)
        self.assertLess(metrics.row_cov, 0.34)
        self.assertFalse(metrics.detected)

    def test_last_metrics_and_last_detection_track_frames(self):
        detector = CombatFlashDetector()
        self.assertIsNone(detector.last_metrics)
        self.assertIsNone(detector.last_detection)
        dark = load_image(OUT_OF_COMBAT)
        metrics = detector.analyze(dark)
        self.assertIs(detector.last_metrics, metrics)
        self.assertIsNone(detector.last_detection)
        yellow = load_image(YELLOW_COMBAT_FIXTURES[0])
        detection = detector.detect(yellow)
        self.assertIsNotNone(detection)
        self.assertIs(detector.last_detection, detection)
        self.assertIs(detector.last_metrics, detection)
        self.assertIsNone(detector.detect(yellow))
        self.assertIsNone(detector.last_detection)
        detector.reset()
        self.assertIsNone(detector.last_metrics)
        self.assertIsNone(detector.last_detection)


if __name__ == "__main__":
    unittest.main(verbosity=2)
