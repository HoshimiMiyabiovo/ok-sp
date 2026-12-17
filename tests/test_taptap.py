"""TapTap 桌面快捷方式校验与启动请求测试。"""

import os
import shutil
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tasks import taptap


class TapTapShortcutTest(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.join(tempfile.gettempdir(), f"oksp_taptap_{os.getpid()}_{time.time_ns()}")
        os.makedirs(self.tmp)
        self.path = os.path.join(self.tmp, "白银之城.url")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, content, encoding="utf-8"):
        with open(self.path, "w", encoding=encoding, newline="") as handle:
            handle.write(content)

    def valid(self, newline="\r\n"):
        return f"[InternetShortcut]{newline}URL={taptap.TAPTAP_URL}{newline}"

    def test_accepts_exact_known_url(self):
        self.write(self.valid())
        self.assertTrue(taptap.validate_shortcut(self.path))

    def test_accepts_utf16_with_bom(self):
        self.write(self.valid(), encoding="utf-16")
        self.assertTrue(taptap.validate_shortcut(self.path))

    def test_rejects_other_url_or_section(self):
        self.write("[InternetShortcut]\r\nURL=https://evil.example/\r\n")
        self.assertFalse(taptap.validate_shortcut(self.path))
        self.write("[Other]\r\nURL=" + taptap.TAPTAP_URL + "\r\n")
        self.assertFalse(taptap.validate_shortcut(self.path))
        self.write("[InternetShortcut]\r\nURL=" + taptap.TAPTAP_URL + "\r\nURL=http://x\r\n")
        self.assertFalse(taptap.validate_shortcut(self.path))

    def test_rejects_missing_or_oversized(self):
        self.assertFalse(taptap.validate_shortcut(self.path))
        self.write("[InternetShortcut]\r\nURL=" + taptap.TAPTAP_URL + "\r\n" + "x" * 5000)
        self.assertFalse(taptap.validate_shortcut(self.path))

    def test_request_launch_opens_verified_url(self):
        self.write(self.valid())
        opened = []
        url = taptap.request_launch(shortcut_path=self.path, open_url=lambda u: opened.append(u) or True)
        self.assertEqual(url, taptap.TAPTAP_URL)
        self.assertEqual(opened, [taptap.TAPTAP_URL])

    def test_request_launch_rejects_invalid_shortcut(self):
        with self.assertRaises(RuntimeError) as ctx:
            taptap.request_launch(shortcut_path=self.path, open_url=lambda u: True)
        self.assertIn("TapTap", str(ctx.exception))

    def test_request_launch_reports_open_failure(self):
        self.write(self.valid())
        with self.assertRaises(RuntimeError) as ctx:
            taptap.request_launch(shortcut_path=self.path, open_url=lambda u: False)
        self.assertIn("未接受", str(ctx.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)