"""稳健模板匹配兜底模块的离线单元测试。

只使用 numpy/cv2 合成画面，不依赖网络、真实游戏窗口或 ok-script 运行时。
覆盖：原始命中优先、暗化/亮化降质帧兜底、轻微缩放兜底、轮廓相似/不同形状负例、
空/过小/常量/NaN 边界以及结果去重与 limit 截断。
"""

import os
import sys
import unittest
from unittest import mock

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tasks.robust_vision import ROBUST_SCALES, RobustMatch, find_template_matches

TEMPLATE_W = 64
TEMPLATE_H = 48
PASTE_X = 120
PASTE_Y = 80


def make_template():
    """带边框、文字、圆形图标和轻微噪声的彩色按钮模板（固定种子）。"""
    tpl = np.zeros((TEMPLATE_H, TEMPLATE_W, 3), np.uint8)
    cv2.rectangle(tpl, (0, 0), (TEMPLATE_W - 1, TEMPLATE_H - 1), (230, 230, 240), -1)
    cv2.rectangle(tpl, (3, 3), (TEMPLATE_W - 4, TEMPLATE_H - 4), (30, 40, 60), -1)
    cv2.rectangle(tpl, (6, 6), (TEMPLATE_W - 7, TEMPLATE_H - 7), (70, 140, 220), -1)
    cv2.circle(tpl, (TEMPLATE_W // 2, TEMPLATE_H // 2), 12, (250, 230, 80), -1)
    cv2.putText(tpl, 'GO', (14, TEMPLATE_H - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
    rng = np.random.default_rng(20261218)
    noise = rng.integers(-18, 19, size=tpl.shape, dtype=np.int16)
    return np.clip(tpl.astype(np.int16) + noise, 0, 255).astype(np.uint8)


def make_background(width=320, height=240, seed=7):
    """带渐变与噪声的合成背景，避免纯色画面被常量检查拒绝。"""
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:height, 0:width]
    background = np.empty((height, width, 3), np.float32)
    background[:, :, 0] = 40 + 80 * xx / width + 30 * yy / height
    background[:, :, 1] = 70 + 50 * yy / height
    background[:, :, 2] = 100 + 60 * xx / width
    background += rng.normal(0, 12, size=background.shape)
    return np.clip(background, 0, 255).astype(np.uint8)


def make_scene(template, width=320, height=240, x=PASTE_X, y=PASTE_Y, seed=7):
    scene = make_background(width, height, seed=seed)
    h, w = template.shape[:2]
    scene[y:y + h, x:x + w] = template
    return scene


def raw_peak(image, template):
    response = cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED)
    _, score, _, location = cv2.minMaxLoc(response)
    return float(score), (int(location[0]), int(location[1]))


def high_pass(gray, sigma):
    base = cv2.GaussianBlur(gray, (0, 0), 1.0)
    return base - cv2.GaussianBlur(base, (0, 0), sigma)


def dog_correlation_at(image, template, x, y):
    """计算模板位置 (x, y) 处的灰度 DoG 轮廓相关值，用于验证负例确实「轮廓相似」。"""
    sigma = max(1.5, min(4.0, min(template.shape[:2]) / 8.0))
    gray_image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32)
    gray_template = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY).astype(np.float32)
    response = cv2.matchTemplate(
        high_pass(gray_image, sigma), high_pass(gray_template, sigma), cv2.TM_CCOEFF_NORMED,
    )
    return float(response[y, x])


class RobustVisionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = make_template()
        cls.scene = make_scene(cls.template)

    def test_public_constants_and_dataclass_defaults(self):
        self.assertEqual(ROBUST_SCALES, (0.9, 0.95, 1.0, 1.05, 1.1))
        match = RobustMatch(score=0.9, x=1, y=2, width=3, height=4)
        self.assertEqual(match.score, 0.9)
        self.assertEqual((match.x, match.y, match.width, match.height), (1, 2, 3, 4))
        self.assertEqual(match.scale, 1.0)
        self.assertEqual(match.mode, "raw")

    def test_raw_match_matches_cv2_and_skips_robust_pass(self):
        expected_score, expected_location = raw_peak(self.scene, self.template)
        self.assertGreater(expected_score, 0.99)
        matches = find_template_matches(self.scene, self.template)
        self.assertEqual(len(matches), 1)
        match = matches[0]
        self.assertEqual(match.mode, "raw")
        self.assertEqual(match.scale, 1.0)
        self.assertEqual((match.x, match.y), expected_location)
        self.assertEqual((match.x, match.y), (PASTE_X, PASTE_Y))
        self.assertEqual((match.width, match.height), (TEMPLATE_W, TEMPLATE_H))
        self.assertAlmostEqual(match.score, expected_score, places=6)
        # 原始命中时不得进入稳健通道（_high_pass 只在稳健通道使用）
        with mock.patch("tasks.robust_vision._high_pass", side_effect=AssertionError("不应跑稳健通道")):
            self.assertEqual(find_template_matches(self.scene, self.template), matches)

    def test_raw_multiple_hits_sorted_deduped_and_limited(self):
        wide = make_background(480, 240, seed=17)
        wide[60:60 + TEMPLATE_H, 60:60 + TEMPLATE_W] = self.template
        rng = np.random.default_rng(99)
        noisy = np.clip(
            self.template.astype(np.float32) + rng.normal(0, 25, self.template.shape), 0, 255,
        ).astype(np.uint8)
        wide[120:120 + TEMPLATE_H, 300:300 + TEMPLATE_W] = noisy
        response = cv2.matchTemplate(wide, self.template, cv2.TM_CCOEFF_NORMED)
        score_a = float(response[60, 60])
        score_b = float(response[120, 300])
        self.assertGreater(score_a, score_b)
        self.assertGreater(score_b, 0.8)
        matches = find_template_matches(wide, self.template)
        self.assertEqual([(m.x, m.y) for m in matches], [(60, 60), (300, 120)])
        self.assertEqual([m.mode for m in matches], ["raw", "raw"])
        self.assertAlmostEqual(matches[0].score, score_a, places=6)
        self.assertAlmostEqual(matches[1].score, score_b, places=6)
        self.assertGreaterEqual(matches[0].score, matches[1].score)
        limited = find_template_matches(wide, self.template, limit=1)
        self.assertEqual(len(limited), 1)
        self.assertEqual((limited[0].x, limited[0].y), (60, 60))
        self.assertAlmostEqual(limited[0].score, score_a, places=6)
        self.assertEqual(len(find_template_matches(wide, self.template, limit=2)), 2)

    def test_darkened_and_brightened_degraded_frames_use_robust_channel(self):
        # TM_CCOEFF_NORMED 对全局线性亮度变化本身不敏感（纯变暗/变亮仍会走 raw）；
        # 真实降质帧同时带有 1.05 的轻微缩放漂移，这里以不变阈值 0.8 验证：
        # 原始尺寸未命中，亮度退化后的稳健通道仍能命中。
        base = cv2.resize(self.scene, None, fx=1.05, fy=1.05, interpolation=cv2.INTER_LINEAR)
        dark = np.clip(base.astype(np.float32) * 0.35, 0, 255).astype(np.uint8)
        bright = np.clip(base.astype(np.float32) * 1.35 + 35, 0, 255).astype(np.uint8)
        for name, image in (("darkened", dark), ("brightened", bright)):
            with self.subTest(lighting=name):
                raw_score, _ = raw_peak(image, self.template)
                self.assertLess(raw_score, 0.8)
                matches = find_template_matches(image, self.template, threshold=0.8)
                self.assertTrue(matches)
                top = matches[0]
                self.assertEqual(top.mode, "robust")
                self.assertAlmostEqual(top.scale, 1.05, places=6)
                self.assertGreaterEqual(top.score, 0.8)
                self.assertLessEqual(abs(top.x - PASTE_X * 1.05), 2.0)
                self.assertLessEqual(abs(top.y - PASTE_Y * 1.05), 2.0)
                self.assertTrue(all(m.mode == "robust" for m in matches))

    def test_slight_upscale_and_downscale_fall_back_to_robust(self):
        for scale in (1.05, 0.95):
            with self.subTest(scale=scale):
                scaled = cv2.resize(
                    self.scene, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR,
                )
                raw_score, _ = raw_peak(scaled, self.template)
                self.assertLess(raw_score, 0.8)
                matches = find_template_matches(scaled, self.template)
                self.assertEqual(len(matches), 1)
                match = matches[0]
                self.assertEqual(match.mode, "robust")
                self.assertAlmostEqual(match.scale, scale, places=6)
                self.assertGreaterEqual(match.score, 0.9)
                self.assertLessEqual(abs(match.x - PASTE_X * scale), 2.0)
                self.assertLessEqual(abs(match.y - PASTE_Y * scale), 2.0)
                self.assertEqual(
                    (match.width, match.height),
                    (int(round(TEMPLATE_W * scale)), int(round(TEMPLATE_H * scale))),
                )

    def test_outline_only_similar_negative_is_rejected(self):
        # 保留亮度（Y 不变）、反转色度：DoG 轮廓相关很高，但彩色相关低；
        # 逐像素取 min 后必须不命中，证明不能只靠轮廓通过。
        ycrcb = cv2.cvtColor(self.template, cv2.COLOR_BGR2YCrCb)
        shifted = ycrcb.copy()
        shifted[:, :, 1] = 255 - shifted[:, :, 1]
        shifted[:, :, 2] = 255 - shifted[:, :, 2]
        outline_only = cv2.cvtColor(shifted, cv2.COLOR_YCrCb2BGR)
        scene = make_scene(outline_only, x=100, y=70)
        color_response = cv2.matchTemplate(scene, self.template, cv2.TM_CCOEFF_NORMED)
        self.assertLess(float(color_response[70, 100]), 0.6)
        self.assertGreaterEqual(dog_correlation_at(scene, self.template, 100, 70), 0.9)
        raw_score, _ = raw_peak(scene, self.template)
        self.assertLess(raw_score, 0.8)
        self.assertEqual(find_template_matches(scene, self.template), [])

    def test_different_shape_negative_is_rejected(self):
        # 同色系但形状/内部结构不同（菱形 + 小圆点，而非圆形图标 + GO 文案）
        patch = np.full((TEMPLATE_H, TEMPLATE_W, 3), (30, 40, 60), np.uint8)
        diamond = np.array([[32, 4], [60, 24], [32, 44], [4, 24]], np.int32)
        cv2.fillPoly(patch, [diamond], (250, 230, 80))
        cv2.circle(patch, (32, 24), 6, (230, 230, 240), -1)
        scene = make_scene(patch, x=100, y=70)
        raw_score, _ = raw_peak(scene, self.template)
        self.assertLess(raw_score, 0.6)
        self.assertEqual(find_template_matches(scene, self.template), [])

    def test_background_without_target_does_not_match(self):
        blank_scene = make_background(320, 240, seed=5)
        self.assertEqual(find_template_matches(blank_scene, self.template), [])
        raw_score, _ = raw_peak(blank_scene, self.template)
        self.assertLess(raw_score, 0.8)

    def test_empty_undersized_constant_and_nonfinite_inputs(self):
        empty_image = np.zeros((0, 0, 3), np.uint8)
        empty_template = np.zeros((0, 0, 3), np.uint8)
        self.assertEqual(find_template_matches(empty_image, self.template), [])
        self.assertEqual(find_template_matches(self.scene, empty_template), [])
        self.assertEqual(find_template_matches(np.zeros((0, 10, 3), np.uint8), self.template), [])
        self.assertEqual(find_template_matches(self.scene, np.zeros((10, 0, 3), np.uint8)), [])
        # 模板边长不足 2px
        self.assertEqual(
            find_template_matches(self.scene, np.arange(64, dtype=np.uint8).reshape(1, 64, 1)), [],
        )
        self.assertEqual(
            find_template_matches(self.scene, np.arange(48, dtype=np.uint8).reshape(48, 1)), [],
        )
        # 模板比图像大（任一维度）
        small_scene = make_scene(self.template)[:TEMPLATE_H - 1, :TEMPLATE_W - 1].copy()
        self.assertEqual(find_template_matches(small_scene, self.template), [])
        self.assertEqual(find_template_matches(self.scene[:10, :10].copy(), self.template), [])
        # 非 ndarray / 维度不支持
        self.assertEqual(find_template_matches(None, self.template), [])
        self.assertEqual(find_template_matches(self.scene, None), [])
        self.assertEqual(find_template_matches("not-an-image", self.template), [])
        self.assertEqual(find_template_matches(np.zeros((10,), np.uint8), self.template), [])
        self.assertEqual(
            find_template_matches(self.scene, np.zeros((1, 10, 10, 3), np.uint8)), [],
        )
        # 常量（零方差）模板/图像：OpenCV 会把常量模板算成 1.0，必须拒绝
        flat_template = np.full((TEMPLATE_H, TEMPLATE_W, 3), 128, np.uint8)
        self.assertEqual(find_template_matches(self.scene, flat_template), [])
        flat_scene = np.full((120, 160, 3), 50, np.uint8)
        self.assertEqual(find_template_matches(flat_scene, self.template), [])
        # 非有限阈值与 NaN/Inf 像素不得误判
        self.assertEqual(
            find_template_matches(self.scene, self.template, threshold=float("nan")), [],
        )
        self.assertEqual(
            find_template_matches(self.scene, self.template, threshold=float("inf")), [],
        )
        self.assertEqual(
            find_template_matches(np.full((120, 160, 3), np.nan, np.float32), self.template), [],
        )
        self.assertEqual(
            find_template_matches(np.full((120, 160, 3), np.inf, np.float32), self.template), [],
        )
        self.assertEqual(
            find_template_matches(self.scene, np.full((TEMPLATE_H, TEMPLATE_W, 3), np.nan, np.float32)),
            [],
        )

    def test_inputs_not_modified_and_channel_variants(self):
        scene_before = self.scene.copy()
        template_before = self.template.copy()
        scene_ro = self.scene.copy()
        template_ro = self.template.copy()
        scene_ro.flags.writeable = False
        template_ro.flags.writeable = False
        matches = find_template_matches(scene_ro, template_ro)
        self.assertTrue(matches)
        self.assertEqual(matches[0].mode, "raw")
        self.assertEqual((matches[0].x, matches[0].y), (PASTE_X, PASTE_Y))
        self.assertTrue(np.array_equal(self.scene, scene_before))
        self.assertTrue(np.array_equal(self.template, template_before))
        self.assertTrue(np.array_equal(scene_ro, scene_before))
        self.assertTrue(np.array_equal(template_ro, template_before))
        # 灰度、混合通道与 4 通道（BGRA）都应正常匹配，不因通道不一致抛 cv2 错误
        gray_scene = cv2.cvtColor(self.scene, cv2.COLOR_BGR2GRAY)
        gray_template = cv2.cvtColor(self.template, cv2.COLOR_BGR2GRAY)
        for image, templ in (
            (gray_scene, gray_template),
            (self.scene, gray_template),
            (gray_scene, self.template),
            (cv2.cvtColor(self.scene, cv2.COLOR_BGR2BGRA), self.template),
        ):
            found = find_template_matches(image, templ)
            self.assertTrue(found)
            self.assertEqual((found[0].x, found[0].y), (PASTE_X, PASTE_Y))
            self.assertEqual(found[0].mode, "raw")

    def test_robust_multiple_occurrences_deduped_and_limited(self):
        scaled_template = cv2.resize(
            self.template, None, fx=1.05, fy=1.05, interpolation=cv2.INTER_CUBIC,
        )
        scaled_h, scaled_w = scaled_template.shape[:2]
        wide = make_background(520, 260, seed=23)
        wide[50:50 + scaled_h, 40:40 + scaled_w] = scaled_template
        rng = np.random.default_rng(99)
        noisy = np.clip(
            scaled_template.astype(np.float32) + rng.normal(0, 15, scaled_template.shape), 0, 255,
        ).astype(np.uint8)
        wide[160:160 + scaled_h, 300:300 + scaled_w] = noisy
        raw_score, _ = raw_peak(wide, self.template)
        self.assertLess(raw_score, 0.8)
        matches = find_template_matches(wide, self.template)
        self.assertEqual(len(matches), 2)
        self.assertEqual(sorted((m.x, m.y) for m in matches), [(40, 50), (300, 160)])
        self.assertTrue(all(m.mode == "robust" for m in matches))
        self.assertTrue(all(abs(m.scale - 1.05) < 1e-9 for m in matches))
        self.assertGreaterEqual(matches[0].score, matches[1].score)
        limited = find_template_matches(wide, self.template, limit=1)
        self.assertEqual(len(limited), 1)
        self.assertEqual((limited[0].x, limited[0].y), (matches[0].x, matches[0].y))
        self.assertAlmostEqual(limited[0].score, matches[0].score, places=6)

    def test_custom_scales_are_respected(self):
        scaled = cv2.resize(
            self.scene, None, fx=1.05, fy=1.05, interpolation=cv2.INTER_LINEAR,
        )
        self.assertEqual(find_template_matches(scaled, self.template, scales=(1.0,)), [])
        self.assertEqual(find_template_matches(scaled, self.template, scales=()), [])
        only_match = find_template_matches(scaled, self.template, scales=(1.05,))
        self.assertEqual(len(only_match), 1)
        self.assertAlmostEqual(only_match[0].scale, 1.05, places=6)
        self.assertEqual(only_match[0].mode, "robust")


if __name__ == "__main__":
    unittest.main()
