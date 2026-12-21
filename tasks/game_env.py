"""游戏安装环境（全局配置）：按机器 / 按安装，与「哪个任务」无关的那部分参数。

2026-12-19 使用者提出并确认的分层：启动器路径、游戏进程名这些是「这台机器装在哪」，
不是「这个任务要干什么」。原来的问题有三层压成一层：

- 同一份真相按任务复制：同一台机器跑 N 个任务就有 N 份路径，换机器要改 N 处；
- 结构允许自相矛盾：面板副标题写着「经官方启动器拉起」，而任务里的 Launcher Path 是空的
  —— 因为两者是两份互不校验的真相；
- 「不同任务走不同路径」的真实需求（正式服/测试服、新旧版本回归、CI 每次构建目录不同）
  变的是**环境**，不是任务：任务引用环境，环境里只写一份路径。

因此本模块把安装项收敛成全局设置页的一个标签「Game Install」（落 `configs/Game Install.json`），
任务侧只保留「怎么点、等多久、怎么算成功」。读取一律经过 `read_game_install()`：
任务没绑定 executor（单测桩）或全局配置尚未注册时回退默认值，不会因为缺配置崩。
"""

import json
from pathlib import Path

from ok import ConfigOption

GAME_INSTALL_NAME = "Game Install"

# 游戏本体：UE Shipping 进程。引导壳 SilverPalaceClient.exe 拉起它后退出，不能当游戏进程。
GAME_EXE = "SilverPalaceClient-Win64-Shipping.exe"
# 安装根的引导壳（asInvoker，内部 ShellExecuteExW + runas 拉起版本目录里的真启动器）
LAUNCHER_STUB_EXE = "Launcher.exe"
# 兜底：官方启动器路径既没配也没从注册表发现时，可用这个环境变量指定
LAUNCHER_ENV = "GAMEAUTO_SILVER_PALACE_LAUNCHER"

DEFAULT_GAME_INSTALL = {
    "Install Root": "",
    "Launcher Path": "",
    "Game Exe": GAME_EXE,
    "Allow TapTap Shortcut": True,
    "Clean Zombie Processes": False,
}

GAME_INSTALL_DESCRIPTION = {
    "Install Root": "游戏安装根目录（含 Launcher.exe 的那一层）；留空则按 Launcher Path / 环境变量 / 注册表自动定位",
    "Launcher Path": "官方启动器 Launcher.exe 的完整路径；留空 = <Install Root>\\Launcher.exe",
    "Game Exe": "游戏本体进程名（不是路径）。正式发行版就是默认值，换了 build 才需要改",
    "Allow TapTap Shortcut": "官方启动器解析不到时，改用桌面「白银之城.url」走 TapTap 启动（登录/验证码/更新仍需手动完成）",
    "Clean Zombie Processes": "检测到无可见窗口 / 无响应的残留客户端时直接结束；默认关闭，只报错提示手动处理",
}

# 路径字段用文件/目录选择器：填错一个字就会被当成「启动器不存在」而不是「卡在奇怪的地方」
GAME_INSTALL_TYPE = {
    "Install Root": {"type": "file_selector", "selector_type": "folder",
                     "dialog_title": "选择白银之城安装根目录"},
    "Launcher Path": {"type": "file_selector", "selector_type": "file",
                      "dialog_title": "选择官方启动器 Launcher.exe",
                      "filter": "Launcher.exe (Launcher.exe);;All Files (*)"},
}

# 旧版落在任务配置里的安装项（迁移用，见 migrate_legacy_task_config）
LEGACY_TASK_CONFIG = "LauncherTask.json"
LEGACY_KEYS = ("Install Root", "Launcher Path", "Game Exe",
               "Allow TapTap Shortcut", "Clean Zombie Processes")


def make_game_install_option():
    """全局设置页的「Game Install」标签：一台机器一份，所有任务共用。"""
    return ConfigOption(
        GAME_INSTALL_NAME,
        dict(DEFAULT_GAME_INSTALL),
        description="这台机器上白银之城装在哪、游戏进程叫什么（与具体任务无关）",
        config_description=dict(GAME_INSTALL_DESCRIPTION),
        config_type=dict(GAME_INSTALL_TYPE),
    )


def read_game_install(task):
    """默认值 + 全局「Game Install」合并后的视图。

    任务未绑定 executor、全局配置未注册、或单测桩拿不到全局配置时，一律回退默认值：
    路径缺失应当由启动链路自己报「找不到启动器」，而不是在这里抛异常。
    """
    values = dict(DEFAULT_GAME_INSTALL)
    getter = getattr(task, "get_global_config", None)
    if not callable(getter):
        return values
    try:
        config = getter(GAME_INSTALL_NAME)
    except Exception:
        return values
    if config is None:
        return values
    for key in values:
        try:
            value = config.get(key)
        except Exception:
            continue
        if value is not None:
            values[key] = value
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


def migrate_legacy_task_config(folder):
    """把旧版落在 `configs/LauncherTask.json` 里的安装项搬到全局配置。

    只在全局配置文件还不存在时执行：用户已经在新位置改过值就绝不再覆盖。
    填过的机器路径不会因为任务配置删掉这几个键而丢失（框架加载任务配置时会把
    「不在默认值里的键」直接丢掉）。
    """
    folder = Path(folder)
    target = folder / f"{GAME_INSTALL_NAME}.json"
    legacy = folder / LEGACY_TASK_CONFIG
    if target.exists() or not legacy.exists():
        return False
    try:
        old = json.loads(legacy.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(old, dict):
        return False
    values = dict(DEFAULT_GAME_INSTALL)
    changed = False
    for key in LEGACY_KEYS:
        if key not in old:
            continue
        value = old[key]
        if isinstance(value, str):
            value = value.strip()
        if not value or value == DEFAULT_GAME_INSTALL[key]:
            continue
        values[key] = value
        changed = True
    if not changed:
        return False
    try:
        target.write_text(json.dumps(values, ensure_ascii=False, indent=4), encoding="utf-8")
    except OSError:
        return False
    return True
