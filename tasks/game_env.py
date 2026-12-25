"""游戏安装环境（全局配置）：按机器 / 按安装，与具体任务无关的参数。

收敛到设置页的「游戏安装」标签（落 `configs/游戏安装.json`，已 gitignore），
任务侧只保留超时与登录选项。读取统一经 `read_game_install()`，兼容新中文键与
旧英文键（单测桩或旧配置）。
"""

import json
from pathlib import Path

from ok import ConfigOption

GAME_INSTALL_NAME = "游戏安装"
LEGACY_GAME_INSTALL_NAME = "Game Install"

# 游戏本体：UE Shipping 进程。引导壳 SilverPalaceClient.exe 拉起它后退出，不能当游戏进程。
GAME_EXE = "SilverPalaceClient-Win64-Shipping.exe"
# 安装根的引导壳（asInvoker，内部 ShellExecuteExW + runas 拉起版本目录里的真启动器）
LAUNCHER_STUB_EXE = "Launcher.exe"
# 兜底：官方启动器路径既没配也没从注册表发现时，可用这个环境变量指定
LAUNCHER_ENV = "GAMEAUTO_SILVER_PALACE_LAUNCHER"

# 内部规范键（供测试与内部工具复用）
DEFAULT_GAME_INSTALL = {
    "Install Root": "",
    "Launcher Path": "",
    "Game Exe": GAME_EXE,
    "Allow TapTap Shortcut": True,
    "Clean Zombie Processes": False,
}

# GUI 展示用的纯中文配置键
GAME_INSTALL_UI_DEFAULT = {
    "游戏安装目录": "",
    "官方启动器路径": "",
    "游戏进程名": GAME_EXE,
    "允许 TapTap 快捷方式兜底": True,
    "自动清理残留进程": False,
}

_UI_TO_INTERNAL = (
    ("游戏安装目录", "Install Root"),
    ("官方启动器路径", "Launcher Path"),
    ("游戏进程名", "Game Exe"),
    ("允许 TapTap 快捷方式兜底", "Allow TapTap Shortcut"),
    ("自动清理残留进程", "Clean Zombie Processes"),
)

GAME_INSTALL_DESCRIPTION = {
    "游戏安装目录": "白银之城安装根目录（含 Launcher.exe）；留空则自动识别",
    "官方启动器路径": "官方启动器 Launcher.exe 的完整路径；留空则从安装目录自动查找",
    "游戏进程名": "游戏本体进程名，正式服保持默认值即可",
    "允许 TapTap 快捷方式兜底": "找不到官方启动器时，尝试通过桌面「白银之城.url」启动",
    "自动清理残留进程": "检测到无窗口/无响应的残留游戏进程时自动结束（默认关闭，仅报错提示）",
}

GAME_INSTALL_TYPE = {
    "游戏安装目录": {
        "type": "file_selector",
        "selector_type": "folder",
        "dialog_title": "选择白银之城安装根目录",
    },
    "官方启动器路径": {
        "type": "file_selector",
        "selector_type": "file",
        "dialog_title": "选择官方启动器 Launcher.exe",
        "filter": "Launcher.exe (Launcher.exe);;All Files (*)",
    },
    "游戏进程名": {"type": "line_edit"},
}

LEGACY_TASK_CONFIG = "LauncherTask.json"
LEGACY_GLOBAL_CONFIG = f"{LEGACY_GAME_INSTALL_NAME}.json"
LEGACY_KEYS = tuple(internal for _, internal in _UI_TO_INTERNAL)


def make_game_install_option():
    """全局设置页的「游戏安装」标签：一台机器一份，所有任务共用。"""
    return ConfigOption(
        GAME_INSTALL_NAME,
        dict(GAME_INSTALL_UI_DEFAULT),
        description="设置本机白银之城安装位置与进程信息（所有任务共用）",
        config_description=dict(GAME_INSTALL_DESCRIPTION),
        config_type={k: dict(v) for k, v in GAME_INSTALL_TYPE.items()},
    )


def _lookup_raw_global(task):
    getter = getattr(task, "get_global_config", None)
    if not callable(getter):
        return None
    for name in (GAME_INSTALL_NAME, LEGACY_GAME_INSTALL_NAME):
        try:
            config = getter(name)
        except Exception:
            continue
        if config is not None:
            return config
    return None


def read_game_install(task):
    """默认值 + 全局「游戏安装」合并后的视图（同时兼容中文键与旧英文键）。"""
    values = dict(DEFAULT_GAME_INSTALL)
    config = _lookup_raw_global(task)
    if config is None:
        return values
    for ui_key, internal_key in _UI_TO_INTERNAL:
        value = None
        for key in (ui_key, internal_key):
            try:
                candidate = config.get(key)
            except Exception:
                continue
            if candidate is not None:
                value = candidate
                break
        if value is not None:
            values[internal_key] = value
    return values


def _path(value):
    return str(value or "").strip().strip('"').strip()


def _flag(task, key):
    value = read_game_install(task).get(key, DEFAULT_GAME_INSTALL[key])
    if isinstance(value, bool):
        return value
    if value is None or value == "":
        return DEFAULT_GAME_INSTALL[key]
    return str(value).strip().lower() in ("1", "true", "yes", "on", "y", "是")


def install_root(task):
    return _path(read_game_install(task).get("Install Root"))


def launcher_path(task):
    """全局配置里显式指定的启动器路径（空 = 没指定，交给派生 / 环境变量 / 注册表）。"""
    return _path(read_game_install(task).get("Launcher Path"))


def game_exe(task):
    return _path(read_game_install(task).get("Game Exe")) or GAME_EXE


def allow_taptap_shortcut(task):
    return _flag(task, "Allow TapTap Shortcut")


def clean_zombie_processes(task):
    return _flag(task, "Clean Zombie Processes")


def _extract_to_ui_values(source: dict) -> tuple[dict, bool]:
    values = dict(GAME_INSTALL_UI_DEFAULT)
    changed = False
    for ui_key, internal_key in _UI_TO_INTERNAL:
        raw = source.get(ui_key) if ui_key in source else source.get(internal_key)
        if raw is None:
            continue
        if isinstance(raw, str):
            raw = raw.strip()
            if not raw:
                continue
        if raw == GAME_INSTALL_UI_DEFAULT[ui_key]:
            continue
        values[ui_key] = raw
        changed = True
    return values, changed


def migrate_legacy_task_config(folder):
    """把旧版 `Game Install.json` 或 `LauncherTask.json` 里的安装项迁到 `游戏安装.json`。

    只在目标文件尚不存在时执行，绝不覆盖用户已经在新位置保存的值。
    """
    folder = Path(folder)
    target = folder / f"{GAME_INSTALL_NAME}.json"
    if target.exists():
        return False

    for candidate in (folder / LEGACY_GLOBAL_CONFIG, folder / LEGACY_TASK_CONFIG):
        if not candidate.exists():
            continue
        try:
            old = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(old, dict):
            continue
        values, changed = _extract_to_ui_values(old)
        # 旧版 Game Install.json 即使全是默认值，也一并迁出新中文文件，避免空壳残留
        if not changed and candidate.name != LEGACY_GLOBAL_CONFIG:
            continue
        try:
            target.write_text(json.dumps(values, ensure_ascii=False, indent=4), encoding="utf-8")
        except OSError:
            return False
        return True
    return False
