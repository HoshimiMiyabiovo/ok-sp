"""截图目录保留补丁（tasks/screenshot_retention.py）的离线测试。

背景：ok-script 3.0.13 的 `Screenshot._cleanup_folders` 在截图目录超过 300MB 时整目录清空
（连同失败取证图一起删），且 debug + 配置了 screenshots_folder 时会无条件清空。本仓库将其
放宽到 800MB 并取消 debug 清空分支（2026-12-30 的 output/tools 临时工具 4 次清空了真实
screenshots/），这里用 mock 目录大小/清理动作锁定：
- 799MB / 500MB（旧 300MB 阈值之上）只做 7 天清理，不再清空；
- 801MB 才整目录清空；click_screenshots_folder 同样按 800MB 阈值；
- debug=True（含配置了 screenshots_folder）也不再启动清空，只做 7 天清理；
- config.py 导入即把补丁挂上，install 幂等、可自定义阈值。
"""

import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok.core import screenshot as screenshot_module

from config import config as _APP_CONFIG  # noqa: F401  导入 config.py 即接线 install_screenshot_retention()
from tasks import screenshot_retention as retention

MB = 1024 * 1024
SHOT_FOLDER = "shots"
CLICK_FOLDER = "clicks"


class DummyScreenshot:
    def __init__(self, debug=False, configured=True, shot_folder=SHOT_FOLDER, click_folder=None):
        self.debug = debug
        self.screenshot_folder_configured = configured
        self.screenshot_folder = shot_folder
        self.click_screenshot_folder = click_folder


class CleanupThresholdTest(unittest.TestCase):
    def run_cleanup(self, obj, sizes, limit_mb=retention.SCREENSHOT_LIMIT_MB):
        calls = []

        def fake_clear(folder):
            if folder is not None:  # 未配置 click_screenshots_folder 时上游传 None，视为 no-op
                calls.append(("clear", folder))

        def fake_prune(folder, days):
            if folder is not None:
                calls.append(("prune", folder, days))

        with mock.patch.object(screenshot_module, "get_folder_size",
                               side_effect=lambda folder: sizes.get(folder, 0)), \
             mock.patch.object(screenshot_module, "clear_folder", side_effect=fake_clear), \
             mock.patch.object(screenshot_module, "remove_old_files", side_effect=fake_prune):
            retention.cleanup_folders(obj, limit_mb)
        return calls

    def test_default_limit_is_800mb(self):
        self.assertEqual(retention.SCREENSHOT_LIMIT_MB, 800)

    def test_500mb_is_no_longer_cleared(self):
        """旧 300MB 阈值会在 500MB 时清空目录；新阈值下应只做 7 天清理（保住取证图）。"""
        calls = self.run_cleanup(DummyScreenshot(), {SHOT_FOLDER: 500 * MB})
        self.assertEqual(calls, [("prune", SHOT_FOLDER, 7)])

    def test_799mb_still_kept(self):
        calls = self.run_cleanup(DummyScreenshot(), {SHOT_FOLDER: 799 * MB})
        self.assertEqual(calls, [("prune", SHOT_FOLDER, 7)])

    def test_801mb_clears(self):
        calls = self.run_cleanup(DummyScreenshot(), {SHOT_FOLDER: 801 * MB})
        self.assertEqual(calls, [("clear", SHOT_FOLDER)])

    def test_click_folder_uses_same_800mb_limit(self):
        calls = self.run_cleanup(DummyScreenshot(click_folder=CLICK_FOLDER),
                                 {CLICK_FOLDER: 500 * MB})
        self.assertEqual(calls, [("prune", CLICK_FOLDER, 7), ("prune", SHOT_FOLDER, 7)])
        calls = self.run_cleanup(DummyScreenshot(click_folder=CLICK_FOLDER),
                                 {CLICK_FOLDER: 801 * MB})
        self.assertEqual(calls, [("clear", CLICK_FOLDER), ("prune", SHOT_FOLDER, 7)])

    def test_debug_configured_no_longer_clears(self):
        """2026-12-30：debug + 配置了 screenshots_folder 不再启动清空（补丁已去掉该分支）。"""
        calls = self.run_cleanup(DummyScreenshot(debug=True), {SHOT_FOLDER: 1 * MB})
        self.assertEqual(calls, [("prune", SHOT_FOLDER, 7)])
        calls = self.run_cleanup(DummyScreenshot(debug=True, configured=False), {SHOT_FOLDER: 1 * MB})
        self.assertEqual(calls, [("prune", SHOT_FOLDER, 7)])
        calls = self.run_cleanup(DummyScreenshot(debug=True), {SHOT_FOLDER: 801 * MB})
        self.assertEqual(calls, [("clear", SHOT_FOLDER)])

    def test_config_import_wires_800mb_patch(self):
        self.assertEqual(retention.installed_limit_mb(), 800)

    def test_install_is_idempotent_and_supports_custom_limit(self):
        original = screenshot_module.Screenshot._cleanup_folders
        self.addCleanup(setattr, screenshot_module.Screenshot, "_cleanup_folders", original)

        self.assertFalse(retention.install(800), "800MB 已由 config.py 接线，重复 install 应幂等")
        self.assertTrue(retention.install(1234))
        self.assertEqual(retention.installed_limit_mb(), 1234)
        self.assertFalse(retention.install(1234))

        # 自定义阈值要真传到清理逻辑：801MB 在 1234MB 阈值下只清理 7 天，不整目录清空。
        calls = []
        with mock.patch.object(screenshot_module, "get_folder_size",
                               side_effect=lambda folder: {SHOT_FOLDER: 801 * MB}.get(folder, 0)), \
             mock.patch.object(screenshot_module, "clear_folder",
                               side_effect=lambda folder: calls.append(("clear", folder)) if folder else None), \
             mock.patch.object(screenshot_module, "remove_old_files",
                               side_effect=lambda folder, days: calls.append(("prune", folder, days)) if folder else None):
            screenshot_module.Screenshot._cleanup_folders(DummyScreenshot())
        self.assertEqual(calls, [("prune", SHOT_FOLDER, 7)])

    def test_install_rejects_non_positive_limit(self):
        with self.assertRaises(ValueError):
            retention.install(0)


if __name__ == "__main__":
    unittest.main()
