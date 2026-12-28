"""把 ok-script 截图目录的自动清空阈值从 300MB 放宽到 800MB。

ok-script 3.0.13 的 `ok/core/screenshot.py::Screenshot._cleanup_folders` 在实例启动时清理
截图目录（`Screenshot.__init__` 把 `_CLEANUP_FOLDERS` 排进截图线程队列）：

- `debug` 且配置了 `screenshots_folder`，或目录超过阈值（上游写死 `300 * 1024 * 1024`）
  → `clear_folder()` 整目录清空（连同 `_original.png` 取证图一起删）；
- 否则 `remove_old_files(folder, 7)`，只删 7 天前的文件。

阈值是上游方法里的局部变量，3.0.13 没有配置项，因此本模块提供**同构实现**
`cleanup_folders`（其余行为逐行保持上游语义），只把阈值换成 `SCREENSHOT_LIMIT_MB = 800`；
`config.py` 底部调用 `install_screenshot_retention()` 把它挂到 `Screenshot._cleanup_folders`，
后续执行任何任务（GUI 实机 / 单测脚手架）都走 800MB 阈值。

注意：`debug` 分支仍保持上游行为（debug 模式照样整目录清空）——离线单测不靠这个阈值保护，
而是把 `screenshots_folder` 重定向到 `.temp/` 临时目录（见 `tests/test_launcher_page.py` 的
`LauncherHomePageTest.setUpClass` 与守卫用例）。
"""

import logging

SCREENSHOT_LIMIT_MB = 800
_MARKER_ATTR = "_oksp_screenshot_limit_mb"

logger = logging.getLogger(__name__)


def cleanup_folders(screenshot_obj, limit_mb=SCREENSHOT_LIMIT_MB):
    """`Screenshot._cleanup_folders` 的同构实现，唯一差异是容量阈值（默认 800MB，上游 300MB）。"""
    from ok.core import screenshot as screenshot_module

    limit = int(limit_mb * 1024 * 1024)
    click_folder = screenshot_obj.click_screenshot_folder
    shot_folder = screenshot_obj.screenshot_folder

    if screenshot_module.get_folder_size(click_folder) > limit:
        screenshot_module.clear_folder(click_folder)
    else:
        screenshot_module.remove_old_files(click_folder, 7)

    if ((screenshot_obj.debug and screenshot_obj.screenshot_folder_configured)
            or screenshot_module.get_folder_size(shot_folder) > limit):
        screenshot_module.logger.info(f'clear {shot_folder}')
        screenshot_module.clear_folder(shot_folder)
    else:
        screenshot_module.logger.info(f'remove_old_files {shot_folder}')
        screenshot_module.remove_old_files(shot_folder, 7)


def install(limit_mb=SCREENSHOT_LIMIT_MB):
    """把 `Screenshot._cleanup_folders` 换成 800MB 阈值的同构实现（幂等，返回是否本次替换）。"""
    from ok.core import screenshot as screenshot_module

    limit_mb = int(limit_mb)
    if limit_mb <= 0:
        raise ValueError(f"截图目录容量阈值必须为正数（MB）: {limit_mb}")
    screenshot_cls = getattr(screenshot_module, "Screenshot", None)
    if screenshot_cls is None:
        logger.warning("ok.core.screenshot.Screenshot 不可用，跳过截图目录阈值补丁")
        return False
    current = screenshot_cls._cleanup_folders
    if getattr(current, _MARKER_ATTR, None) == limit_mb:
        return False

    if limit_mb == SCREENSHOT_LIMIT_MB:
        patched = cleanup_folders
    else:
        def patched(self, _limit_mb=limit_mb):
            cleanup_folders(self, _limit_mb)

    setattr(patched, _MARKER_ATTR, limit_mb)
    screenshot_cls._cleanup_folders = patched
    logger.info(f"截图目录自动清空阈值已设为 {limit_mb}MB（ok-script 默认 300MB）")
    return True


def installed_limit_mb():
    """当前生效的阈值（MB）：本模块补丁生效时返回其标记值，否则返回 None。"""
    from ok.core import screenshot as screenshot_module

    screenshot_cls = getattr(screenshot_module, "Screenshot", None)
    if screenshot_cls is None:
        return None
    return getattr(screenshot_cls._cleanup_folders, _MARKER_ATTR, None)
