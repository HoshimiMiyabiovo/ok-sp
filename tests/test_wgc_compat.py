"""tasks.wgc_compat 的纯逻辑测试：不依赖当前机器 Windows 构建号，也不真正调用 WinRT 激活。"""

import os
import sys
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tasks import wgc_compat


class FakeLogger:
    def __init__(self):
        self.infos = []
        self.errors = []

    def info(self, message):
        self.infos.append(str(message))

    def error(self, message, exception=None):
        self.errors.append((str(message), exception))


def make_original(result=False):
    calls = []

    def original():
        calls.append(1)
        return result

    return original, calls


def make_window(build, original, logger=None):
    module = types.ModuleType(f"fake_window_{build}")
    module.WINDOWS_BUILD_NUMBER = build
    module.WGC_MIN_BUILD = 19041
    module.WGC_NO_BORDER_MIN_BUILD = 20348
    module.logger = logger or FakeLogger()
    module.windows_graphics_available = original
    return module


class InstallRangeTest(unittest.TestCase):
    def test_build_below_19041_is_not_replaced(self):
        original, calls = make_original(False)
        window = make_window(19040, original)
        probe = mock.Mock(return_value=True)

        self.assertFalse(wgc_compat.install(window_module=window, probe=probe))

        self.assertIs(window.windows_graphics_available, original)
        probe.assert_not_called()
        self.assertFalse(window.windows_graphics_available())
        self.assertEqual(calls, [1])

    def test_build_20348_and_newer_are_not_replaced(self):
        for build in (20348, 30000):
            with self.subTest(build=build):
                original, calls = make_original(True)
                window = make_window(build, original)
                probe = mock.Mock(return_value=True)

                self.assertFalse(wgc_compat.install(window_module=window, probe=probe))

                self.assertIs(window.windows_graphics_available, original)
                probe.assert_not_called()
                self.assertTrue(window.windows_graphics_available())
                self.assertEqual(calls, [1])

    def test_build_19041_and_20347_are_replaced(self):
        for build in (19041, 20347):
            with self.subTest(build=build):
                original, _ = make_original(False)
                logger = FakeLogger()
                window = make_window(build, original, logger)
                probe = mock.Mock(return_value=True)
                kwargs = {} if build == 19041 else {"build": build}

                self.assertTrue(
                    wgc_compat.install(window_module=window, probe=probe, **kwargs)
                )

                wrapper = window.windows_graphics_available
                self.assertIsNot(wrapper, original)
                self.assertIs(getattr(wrapper, "_oksp_win10_wgc", False), True)
                self.assertIs(wrapper(), True)
                probe.assert_called_once_with()
                self.assertTrue(any(str(build) in message for message in logger.infos))

    def test_probe_exception_returns_false(self):
        original, _ = make_original(False)
        logger = FakeLogger()
        window = make_window(19041, original, logger)

        def broken_probe():
            raise RuntimeError("WGC activation failed")

        self.assertTrue(wgc_compat.install(window_module=window, probe=broken_probe))

        self.assertIs(window.windows_graphics_available(), False)
        self.assertTrue(logger.errors)
        self.assertIsInstance(logger.errors[0][1], RuntimeError)

    def test_probe_returning_false_returns_false(self):
        original, _ = make_original(True)
        window = make_window(20347, original)
        self.assertTrue(wgc_compat.install(window_module=window, probe=lambda: False))

        self.assertIs(window.windows_graphics_available(), False)


class AliasAndIdempotencyTest(unittest.TestCase):
    def test_loaded_aliases_are_replaced_only_when_same_object(self):
        original, _ = make_original(False)
        window = make_window(19041, original)
        alias_names = [
            "ok",
            "ok.util.window",
            "ok.util.win32_window",
            "ok.device.DeviceManager",
            "ok.device.capture_methods.update",
            "ok.device.capture_methods.browser",
            "oksp_fake_other_loaded_module",
        ]
        aliases = {}
        for name in alias_names:
            module = types.ModuleType(name)
            module.windows_graphics_available = original
            aliases[name] = module
        unrelated_fn = lambda: "unrelated"  # noqa: E731
        unrelated = types.ModuleType("oksp_fake_unrelated_module")
        unrelated.windows_graphics_available = unrelated_fn
        aliases["oksp_fake_unrelated_module"] = unrelated
        missing = types.ModuleType("oksp_fake_missing_attribute")
        aliases["oksp_fake_missing_attribute"] = missing

        with mock.patch.dict(sys.modules, aliases):
            self.assertTrue(
                wgc_compat.install(
                    window_module=window, probe=mock.Mock(return_value=True)
                )
            )
            replacement = window.windows_graphics_available
            for name in alias_names:
                with self.subTest(alias=name):
                    self.assertIs(aliases[name].windows_graphics_available, replacement)
            self.assertIs(unrelated.windows_graphics_available, unrelated_fn)
            self.assertFalse(hasattr(missing, "windows_graphics_available"))

    def test_repeated_install_does_not_wrap_twice(self):
        original, _ = make_original(106)
        window = make_window(19041, original)
        first_probe = mock.Mock(return_value=True)

        self.assertTrue(wgc_compat.install(window_module=window, probe=first_probe))
        wrapper = window.windows_graphics_available

        second_probe = mock.Mock(return_value=False)
        self.assertFalse(wgc_compat.install(window_module=window, probe=second_probe))
        self.assertIs(window.windows_graphics_available, wrapper)
        self.assertTrue(wrapper())
        self.assertEqual(first_probe.call_count, 1)
        second_probe.assert_not_called()

        self.assertFalse(wgc_compat.install(window_module=window, probe=first_probe))
        self.assertIs(window.windows_graphics_available, wrapper)
        self.assertTrue(wrapper())
        self.assertEqual(first_probe.call_count, 2)


class DefaultProbeTest(unittest.TestCase):
    def test_default_probe_uses_rotypes_activation_factory(self):
        from ok.rotypes import roapi
        from ok.rotypes.Windows.Graphics import Capture

        original, _ = make_original(False)
        logger = FakeLogger()
        window = make_window(19041, original, logger)
        factory = mock.Mock()
        factory.astype.return_value = mock.sentinel.interop
        interop = object()

        with mock.patch.object(roapi, "GetActivationFactory", return_value=factory) as get_factory, \
             mock.patch.object(Capture, "IGraphicsCaptureItemInterop", interop):
            self.assertTrue(wgc_compat.install(window_module=window))
            self.assertIs(window.windows_graphics_available(), True)

        get_factory.assert_called_once_with("Windows.Graphics.Capture.GraphicsCaptureItem")
        factory.astype.assert_called_once_with(interop)
        self.assertTrue(any("19041" in message for message in logger.infos))

    def test_default_probe_exception_returns_false(self):
        from ok.rotypes import roapi

        original, _ = make_original(True)
        logger = FakeLogger()
        window = make_window(20347, original, logger)

        with mock.patch.object(roapi, "GetActivationFactory", side_effect=OSError("no factory")):
            self.assertTrue(wgc_compat.install(window_module=window))
            self.assertIs(window.windows_graphics_available(), False)

        self.assertTrue(any("20347" in message for message, _ in logger.errors))


if __name__ == "__main__":
    unittest.main()
