"""保护 ok-script 截图目录不被启动清空：阈值 300MB→800MB，并取消 debug 启动清空分支。

ok-script 3.0.13 的 `ok/core/screenshot.py::Screenshot._cleanup_folders` 在实例启动时清理
截图目录（`Screenshot.__init__` 把 `_CLEANUP_FOLDERS` 排进截图线程队列）：

- 上游：`debug` 且配置了 `screenshots_folder`，或目录超过阈值（写死 `300 * 1024 * 1024`）
  → `clear_folder()` 整目录清空（连同 `_original.png` 取证图一起删）；
- 否则 `remove_old_files(folder, 7)`，只删 7 天前的文件。

阈值是上游方法里的局部变量，3.0.13 没有配置项，因此本模块提供**同构实现**
`cleanup_folders`：**只保留容量兜底并把阈值放宽到 `SCREENSHOT_LIMIT_MB = 800`，去掉 debug
启动清空分支**（`clear_folder` 只在目录 > 800MB 时发生，否则只做 7 天清理）。
`config.py` 底部调用 `install_screenshot_retention()` 把它挂到 `Screenshot._cleanup_folders`，
后续执行任何任务/单测/临时工具都走这一套。

2026-12-30 20:55~20:58 实机事故：`output/tools/dump_mail_ocr.py` /
`output/tools/dump_mail_gray_ocr.py`（`TaskTestCase`，`init_ok` 强制 `debug=True`，但没有把
`screenshots_folder` 重定向到 `.temp/`）连续跑了 4 次，每次启动都 `screenshot:clear`
把真实 `screenshots/` 清空，删掉了当天 12:07 的
`training_claim_prompt_not_found` 等实机取证图。改后即使新工具/单测忘了重定向，debug=True
也不会再清空真实目录（离线单测仍应照 AGENTS 重定向到 `.temp/`）。
"""

import logging

SCREENSHOT_LIMIT_MB = 800
_MARKER_ATTR = "_oksp_screenshot_limit_mb"

logger = logging.getLogger(__name__)


def cleanup_folders(screenshot_obj, limit_mb=SCREENSHOT_LIMIT_MB):
    """`Screenshot._cleanup_folders` 的同构实现：阈值 800MB，且 debug 不再触发启动清空。"""
    from ok.core import screenshot as screenshot_module

    limit = int(limit_mb * 1024 * 1024)
    click_folder = screenshot_obj.click_screenshot_folder
    shot_folder = screenshot_obj.screenshot_folder

    if screenshot_module.get_folder_size(click_folder) > limit:
        screenshot_module.clear_folder(click_folder)
    else:
        screenshot_module.remove_old_files(click_folder, 7)

    if screenshot_module.get_folder_size(shot_folder) > limit:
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
    logger.info(
        f"截图目录自动清空阈值已设为 {limit_mb}MB（ok-script 默认 300MB），debug 启动清空已禁用")
    return True


def installed_limit_mb():
    """当前生效的阈值（MB）：本模块补丁生效时返回其标记值，否则返回 None。"""
    from ok.core import screenshot as screenshot_module

    screenshot_cls = getattr(screenshot_module, "Screenshot", None)
    if screenshot_cls is None:
        return None
    return getattr(screenshot_cls._cleanup_folders, _MARKER_ATTR, None)
