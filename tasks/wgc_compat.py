"""为 ok-script 3.0.13 补上 Windows 10 19041–20347 的 WGC 可用性探测。

ok-script 3.0.13 的 ``ok.util.window.windows_graphics_available()`` 只在
``WINDOWS_BUILD_NUMBER >= 20348``（``WGC_NO_BORDER_MIN_BUILD``）时才真正探测
``Windows.Graphics.Capture.GraphicsCaptureItem``，因此 Windows 10 2004 (19041)
起的系统会直接返回 None，捕获链路静默回落到 BitBlt。本模块仅在该区间安装探针包装；
区间外保持原函数行为不变，并同步替换已加载模块中指向原函数的别名，重复调用幂等。
"""

import logging
import sys

WGC_MIN_BUILD = 19041
WGC_NO_BORDER_MIN_BUILD = 20348
_MARKER_ATTR = "_oksp_win10_wgc"


class _StdlibLoggerAdapter:
    """把 ok Logger 的 ``exception=`` 调用适配到标准库 logging。"""

    def __init__(self, logger):
        self._logger = logger

    def info(self, message):
        self._logger.info(message)

    def error(self, message, exception=None):
        self._logger.error(message, exc_info=exception)


_FALLBACK_LOGGER = _StdlibLoggerAdapter(logging.getLogger(__name__))


def _default_probe():
    """按 3.0.13 原函数的导入路径探测 WGC 激活工厂是否可用。"""
    from ok.rotypes import idldsl  # noqa: F401  与原函数保持一致的 WinRT IDL 初始化顺序
    from ok.rotypes.roapi import GetActivationFactory
    from ok.rotypes.Windows.Graphics.Capture import IGraphicsCaptureItemInterop

    GetActivationFactory("Windows.Graphics.Capture.GraphicsCaptureItem").astype(
        IGraphicsCaptureItemInterop
    )
    return True


def _logger_for(window_module):
    return getattr(window_module, "logger", None) or _FALLBACK_LOGGER


def _make_probe_wrapper(window_module, build, probe):
    logger = _logger_for(window_module)

    def windows_graphics_available():
        try:
            supported = bool(probe())
        except Exception as error:
            logger.error(
                f"WGC Win10 compatibility probe failed (build={build}): {error}",
                exception=error,
            )
            return False
        logger.info(
            f"WGC Win10 compatibility probe: build={build}, available={supported}"
        )
        return supported

    setattr(windows_graphics_available, _MARKER_ATTR, True)
    return windows_graphics_available


def _replace_aliases(original, replacement, window_module):
    for module in list(sys.modules.values()):
        if module is None:
            continue
        try:
            namespace = vars(module)
        except TypeError:
            continue
        if namespace.get("windows_graphics_available") is not original:
            continue
        try:
            setattr(module, "windows_graphics_available", replacement)
        except Exception:
            continue
    # window_module 可能未注册在 sys.modules 中（例如测试桩）；定义方始终要替换。
    if vars(window_module).get("windows_graphics_available") is original:
        setattr(window_module, "windows_graphics_available", replacement)


def install(window_module=None, build=None, probe=None) -> bool:
    """在 19041 <= build < 20348 时为 ``windows_graphics_available`` 安装 WGC 探针。

    返回是否实际安装/替换了函数；构建号不在区间内、或已安装过时返回 False。
    """
    if window_module is None:
        import ok.util.window as window_module
    if build is None:
        build = window_module.WINDOWS_BUILD_NUMBER
    if not WGC_MIN_BUILD <= build < WGC_NO_BORDER_MIN_BUILD:
        return False

    original = window_module.windows_graphics_available
    if getattr(original, _MARKER_ATTR, False) is True:
        return False
    if probe is None:
        probe = _default_probe

    replacement = _make_probe_wrapper(window_module, build, probe)
    _replace_aliases(original, replacement, window_module)
    window_module.windows_graphics_available = replacement
    return True
