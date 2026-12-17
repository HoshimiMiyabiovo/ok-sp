"""白银之城（Silver Palace）自动化工程的 ok-script 配置入口。

取值依据（全部来自 game_auto 仓库 `games/silver_palace.py` 的静态取证，
**没有实机启动过游戏**）：
- 真客户端进程：`SilverPalaceClient-Win64-Shipping.exe`（UE Shipping），位于
  `<安装根>\\Silver Palace\\SilverPalace\\Binaries\\Win64\\`；
  `SilverPalaceClient.exe` 只是 UE 引导壳，拉起 Shipping 后自己退出，不能当游戏进程。
- 启动器两层：安装根 `Launcher.exe` 是 asInvoker 引导壳（内部 ShellExecuteExW
  + runas），拉起版本目录里 requireAdministrator 的真启动器
  `<版本>\\SilverPalaceLauncherCN.exe`（Qt 6.9.3，窗口标题「白银之城」），自己退出；
  同目录 `SilverPalaceMonitorCN.exe` 是启动器子进程，**不是游戏本体**。
- 整条启动链提权：GUI / MCP 必须以管理员运行，否则抓帧与点击都会被 UIPI 静默拒绝。
- 客户端带腾讯 ACE 反作弊（内核驱动）。只做「启动 + 进程监控」是安全的；
  往里发合成输入是否触发检测**未取证**，接日常流程前先与使用者确认风险。
"""

import json
from pathlib import Path

from tasks.combat.hotkeys import make_combat_hotkey_option
from tasks.wgc_compat import install as install_wgc_compat

ROOT = Path(__file__).resolve().parent

version = "0.1.0"

# 游戏进程名按 UE Shipping 惯例取；引导壳 SilverPalaceClient.exe 不算游戏进程
GAME_PROCESS_NAME = "SilverPalaceClient-Win64-Shipping.exe"


def reset_saved_device_interaction(config_folder: Path):
    """把 devices.json 记住的交互重置为 PostMessage。

    与 ok-hna 同一个坑：框架的 `set_interaction` 在配置值已经等于目标名时直接跳过，
    连交互类都不换。启动/设备准备阶段必须用 PostMessage（无窗口冷启动也能过框架取首帧）；
    进入游戏阶段由 tasks/launcher.py 的 ensure_capture 显式切 Pynput。
    """
    path = config_folder / "devices.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(data, dict) or data.get("interaction") == "PostMessage":
        return
    data["interaction"] = "PostMessage"
    try:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=4), encoding="utf-8")
    except OSError:
        pass


reset_saved_device_interaction(ROOT / "configs")

# ok-script 3.0.13 把 WGC 可用性误绑到无边框功能版本（20348）：在 Windows 10
# 19041–20347 上补一个激活探针，避免 WGC 被静默禁用；区间外/非 Windows 是 no-op。
install_wgc_compat()

config = {
    "version": version,
    "gui_title": "ok-sp",
    "game_name": "白银之城",
    "gui": {"type": "qt"},
    "debug": False,
    "custom_tasks": True,
    "config_folder": str(ROOT / "configs"),
    "screenshots_folder": str(ROOT / "screenshots"),
    "ocr": {
        "lib": "onnxocr",
        "auto_simplify": True,
        "params": {
            "use_npu": False,
        },
    },
    "windows": {
        "exe": [GAME_PROCESS_NAME],
        # 启动器窗口标题「白银之城」用于消歧与截图目标；游戏主窗口标题未取证，
        # 这里只在等待启动器时用，不参与游戏内判定
        "title": "白银之城",
        # 启动/设备准备阶段必须用 PostMessage：后台也能抓帧，无窗口冷启动时不卡首帧。
        # 进入游戏后的点击由 tasks/launcher.py 的 ensure_capture 切到 Pynput。
        "interaction": ["PostMessage"],
        "capture_method": ["WGC", "BitBlt_RenderFull", "BitBlt"],
        "check_hdr": False,
        "force_no_hdr": False,
        "require_bg": False,
        # 直启 exe 会绕开官方启动器（版本检查/更新/登录），启动一律走 LauncherTask
        "start_exe": False,
    },
    "start_timeout": 120,
    "supported_resolution": {
        "ratio": "16:9",
        "min_size": (1280, 720),
    },
    "template_matching": {
        "template_folder": str(ROOT / "assets" / "templates"),
        "default_threshold": 0.8,
    },
    # 自动战斗热键（默认值按 2026-12-16 公测界面/键位资料：E/Q/F 处决/Shift/右键化解/中键锁定/1-4 切人；
    # Extra Key r 未取证占位。GUI 设置页可改）
    "global_configs": [
        make_combat_hotkey_option(),
    ],
    "onetime_tasks": [
        # 启动链路任务：启动器 → 开始按钮 → 等客户端进程（主世界判据需另配模板）
        ["tasks.launcher", "LauncherTask"],
        # 任何任务启动前先确保游戏已打开（enable_after_start）
        ["tasks.launcher", "AutoStartGameTask"],
        # 第一个日常：主世界 → ESC → 待办事项 → 城中漫游 → 领取可见奖励 → 退回主世界
        # →（默认开启）邮箱领取：ESC → 右上邮件图标 →「领取全部」→ 退回主世界
        ["tasks.daily", "TodoDailyTask"],
        # 邮箱领取单独一项：主世界 → ESC → 邮件图标 →「领取全部」→ 退回主世界
        ["tasks.mail", "MailDailyTask"],
        # 清体力：主世界 → ESC → 待办事项 → 历练 → 日常筹备 → 实战锻炼「前往」→ 快速移动
        # → 走到沙漏边按 F「开启历练」→ 详情页「进入历练」→ 进入副本（战斗/结算未接入）
        ["tasks.stamina", "StaminaTask"],

        # ---- 借鉴其他 ok-sp 项目补的骨架（2026-12-17）----
        # 只读核验：整窗 OCR / 按模块巡检，不点击、零风险，可直接手跑
        ["tasks.inspection", "ScreenReadTask"],
        ["tasks.inspection", "DailyInspectionTask"],
        # 页面骨架：默认禁用、坐标走配置、留空拒绝点击；判定逻辑离线可测。
        # 要启用须先实机截图夹具 + 把坐标写进 configs/<Task>.json + 确认 ACE 口径。
        ["tasks.flow_modules", "EstateIncomeTask"],
        ["tasks.flow_modules", "SignInFlowTask"],
        ["tasks.flow_modules", "RoamFootprintTask"],
        ["tasks.flow_modules_extra", "DetectivePassTask"],
        ["tasks.flow_modules_extra", "CoffeeWorkshopTask"],
        ["tasks.flow_modules_extra", "ScarletGambitTask"],
        ["tasks.flow_modules_extra", "HilbertHotelTask"],
    ],
    # 自动战斗框架（TriggerTask）：默认关闭，读屏扩展点实机校准后才可启用
    "trigger_tasks": [
        ["tasks.combat.auto_combat", "AutoCombatTask"],
    ],
    "mcp": {
        "enabled": False,
        "port": 8765,
        "artifact_directory": str(ROOT / "logs" / "mcp"),
    },
}
