"""白银之城（Silver Palace）自动化工程的 ok-script 配置入口。

运行环境与进程约定（经静态取证与多轮提权实机验证）：
- 真客户端进程：`SilverPalaceClient-Win64-Shipping.exe`（UE Shipping），位于
  `<安装根>\\Silver Palace\\SilverPalace\\Binaries\\Win64\\`；
  `SilverPalaceClient.exe` 只是 UE 引导壳，拉起 Shipping 后自己退出，不能当游戏进程。
- 启动器两层：安装根 `Launcher.exe` 是 asInvoker 引导壳（内部 ShellExecuteExW
  + runas），拉起版本目录里 requireAdministrator 的真启动器
  `<版本>\\SilverPalaceLauncherCN.exe`（Qt 6.9.3，窗口标题「白银之城」），自己退出；
  同目录 `SilverPalaceMonitorCN.exe` 是启动器子进程，**不是游戏本体**。
- 整条启动链提权：GUI / MCP 必须以管理员运行，否则抓帧与点击都会被 UIPI 静默拒绝。
- 客户端带腾讯 ACE 反作弊（内核驱动）。已授权与实机验证的交互范围见 AGENTS.md「反作弊（红线）」，
  新增未授权页面点击或自动战斗前仍须先经使用者确认风险。
"""

import json
from pathlib import Path

from tasks.combat.hotkeys import make_combat_hotkey_option
from tasks.executor_sleep_compat import install as install_executor_sleep_compat
from tasks.game_env import GAME_EXE as GAME_PROCESS_NAME, make_game_install_option
from tasks.game_env import migrate_legacy_task_config
from tasks.preview_privacy import install as install_preview_privacy
from tasks.screenshot_retention import install as install_screenshot_retention
from tasks.ui_config import migrate_ui_configs
from tasks.wgc_compat import install as install_wgc_compat

ROOT = Path(__file__).resolve().parent

version = "0.1.0"

# 游戏进程名按 UE Shipping 惯例取；引导壳 SilverPalaceClient.exe 不算游戏进程。
# 唯一真相在 tasks/game_env.py（全局设置页「游戏安装」的默认值），这里只沿用旧名字。


def reset_saved_device_interaction(config_folder: Path):
    """把 devices.json 记住的交互重置为 Pynput（统一真实输入，不再使用 PostMessage）。

    2026-12-28 用户决策：后台 PostMessage 抓得了帧却点不了游戏/启动器，两套口径还让
    面板显示（待机 PostMessage）和实际动作（运行 Pynput）看起来不一致；统一为 Pynput。
    旧版在 configs/devices.json 里记的 PostMessage 不会被框架自动换掉
    （`set_interaction` 在配置值已等于目标名时直接跳过），导入时先清回 Pynput。
    """
    path = config_folder / "devices.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(data, dict) or data.get("interaction") == "Pynput":
        return
    data["interaction"] = "Pynput"
    try:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=4), encoding="utf-8")
    except OSError:
        pass


reset_saved_device_interaction(ROOT / "configs")

# ok-script 3.0.13 的 TaskExecutor.sleep 在 should_capture() 为 False（Pynput 窗口不在前台/
# 还没出现）时不计时，next_frame(time_out=...) 会永远走不到超时；统一 Pynput 后无窗口冷启动
# 必然撞上，导入时安装同构补丁让等待预算照常消耗。
install_executor_sleep_compat()

# 旧版把「启动器路径 / 游戏进程名」放在任务配置（configs/LauncherTask.json）里；现在归全局
# 「游戏安装」（兼容旧 Game Install.json）。迁移只在全局配置还没写过值时执行，避免丢失用户配置。
migrate_legacy_task_config(ROOT / "configs")
migrate_ui_configs(ROOT / "configs")

# ok-script 3.0.13 把 WGC 可用性误绑到无边框功能版本（20348）：在 Windows 10
# 19041–20347 上补一个激活探针，避免 WGC 被静默禁用；区间外/非 Windows 是 no-op。
install_wgc_compat()

# ok-script 3.0.13 截图目录自动清空阈值写死 300MB（超了整目录清空，连同失败取证图一起删）；
# 放宽到 800MB（见 tasks/screenshot_retention.py，幂等；debug 分支仍按上游行为，单测靠重定向截图目录隔离）。
install_screenshot_retention()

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
        # 截图目标窗口的标题：必须是游戏主窗口的真实标题，不是启动器的「白银之城」。
        # ok-script 的 find_hwnd 用这个标题做精确匹配（title != text 直接排除），
        # 写「白银之城」会把标题为「SilverPalace  」的游戏主窗口过滤掉 → hwnd=0 → 截图全空。
        # 2026-12-18 实机取证：主窗口标题为 'SilverPalace  '（尾部两个空格，精确匹配必须带上）。
        # 启动器任务的窗口识别用自己的 LAUNCHER_UI_TITLE 正则，不依赖这里，改这里不影响启动链。
        "title": "SilverPalace  ",
        # 统一 Pynput：抓帧（WGC）与真实输入后端全程一致，启动器/游戏/战斗都走真实输入，
        # 不再有「待机 PostMessage、运行切 Pynput」两套口径。框架在非前台/无窗口时的
        # sleep 死等由 tasks/executor_sleep_compat.py 兜底超时。
        "interaction": ["Pynput"],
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
    # 全局配置（设置页标签）：安装/进程与按键这类「按机器一份」的参数放这里，不放任务配置。
    # - 战斗按键（兼容旧 Combat Hotkey）：GUI 暴露 6 项中文热键（战技 E / 终结技 Q / 处决 F /
    #   闪避 lshift / 化解 right / 切人 1,2,3,4；未取证的 Extra/Lock 仅保留内部常量兜底）
    # - 游戏安装（兼容旧 Game Install）：安装目录 / 官方启动器路径 / 游戏进程名 / TapTap 兜底 /
    #   自动清理残留进程（任务侧只留「怎么点、等多久、怎么算成功」）
    "global_configs": [
        make_combat_hotkey_option(),
        make_game_install_option(),
    ],
    # ok-script 3.0.13 任务页的配色/页签图标：每个任务自己的 icon/分组在
    # tasks/task_ui.py 设置（缺 icon 时框架会把任务名首字当占位图标）；
    # 这里按分组/类型统一着色，明暗主题各一套。
    "task_category_icons": {
        "all": "tasks",
        "onetime": "bolt",
        "trigger": "timer",
    },
    "task_category_colors": {
        "all": {"light": "#52525B", "dark": "#A6A6B3"},
        "onetime": {"light": "#52525B", "dark": "#A6A6B3"},
        "trigger": {"light": "#6D28D9", "dark": "#C4B5FD"},
        "group:日常": {"light": "#4F46E5", "dark": "#A5B4FC"},
        "group:活动": {"light": "#0F766E", "dark": "#5EEAD4"},
        "group:月度": {"light": "#B45309", "dark": "#FCD34D"},
        "group:只读巡检": {"light": "#0E7490", "dark": "#67E8F9"},
        "group:骨架": {"light": "#78716C", "dark": "#A8A29E"},
    },
    "onetime_tasks": [
        # 日常主入口（按 ok-ef / ok-ap 主从结构）：
        # - 一条龙：只勾选要执行的步骤（6 项中文布尔开关 + 2 项实验性多选列表）；
        # - 历练清体力：独立配置副本、倍率、场次与预算（一条龙运行时自动读取）；
        # - 启动游戏：独立启动与超时配置。
        ["tasks.one_dragon", "OneDragonTask"],
        ["tasks.stamina", "StaminaTask"],
        ["tasks.launcher", "LauncherTask"],
        # ---- 以下均为任务页隐藏（visible=False），保留注册供自动执行 / 调试 / 离线单测 ----
        # 自动拉起游戏：enable_after_start 预钩子，任何任务启动前自动检查，不需要手点
        ["tasks.launcher", "AutoStartGameTask"],
        # 无独立参数的日常子流程调试壳：任务页不显示；日常执行统一走一条龙勾选
        ["tasks.daily", "TodoDailyTask"],
        ["tasks.mail", "MailDailyTask"],
        ["tasks.detective_pass", "DetectivePassDailyTask"],
        ["tasks.estate", "EstateDailyTask"],
        # 商城月度采购壳：任务页不显示；一条龙启动时按「商城月度采购」开关检测执行
        ["tasks.mall", "MallMonthlyTask"],

        # 开发者只读工具：整窗 OCR / 按模块巡检（不点击、零风险），任务页不显示
        ["tasks.inspection", "ScreenReadTask"],
        ["tasks.inspection", "DailyInspectionTask"],
        # 页面骨架：默认禁用、坐标走配置、留空拒绝点击；判定逻辑离线可测。
        # 默认 visible=False（不在任务页占位）；实机取证完成后把对应任务 visible 置回 True。
        ["tasks.flow_modules", "EstateIncomeTask"],
        ["tasks.flow_modules", "SignInFlowTask"],
        ["tasks.flow_modules", "RoamFootprintTask"],
        ["tasks.flow_modules_extra", "DetectivePassTask"],
        ["tasks.flow_modules_extra", "CoffeeWorkshopTask"],
        ["tasks.flow_modules_extra", "ScarletGambitTask"],
        ["tasks.flow_modules_extra", "HilbertHotelTask"],
        # 2026-12-21 新功能任务壳（默认隐藏；日常入口统一走一条龙的「实验性日常项目」/
        # 「实验性活动项目」多选框，单跑/实机验证时可在对应任务配置里打开「启用...」或 Run 开关）：
        ["tasks.stage_plan", "StagePlanDailyTask"],
        ["tasks.dispatch", "DispatchDailyTask"],
        ["tasks.active_boost", "ActiveBoostDailyTask"],
        ["tasks.signin", "SignInTask"],
        ["tasks.roam", "RoamGiftTask"],
        ["tasks.entry_flow", "EntryFlowTask"],
        ["tasks.coffee_flow", "CoffeeWorkshopFlowTask"],
        ["tasks.vine_flow", "ScarletGambitFlowTask"],
        ["tasks.hotel", "HilbertHotelFlowTask"],
        # 2026-12-26 新增日常扩展任务壳（默认隐藏；一条龙实验性日常项目默认不勾选）
        ["tasks.telegraph", "DailyTelegraphTask"],
        ["tasks.partner_gift", "PartnerGiftTask"],
        ["tasks.bounty", "AutoBountyTask"],
        # 骑术没有入口导航：保留为任务页手动任务（需手动到赛前页，默认开关关闭）
        ["tasks.race", "RoyalRaceFlowTask"],
    ],
    # 自动触发任务（TriggerTask）：任务页「触发任务」区的开关，默认关闭
    "trigger_tasks": [
        ["tasks.combat.auto_combat", "AutoCombatTask"],
        # 2026-12-21：常驻触发辅助（默认 _enabled=False；未实机验证，任务页触发区显示）
        ["tasks.quest_flow", "QuestFlowTask"],
        ["tasks.clues_flow", "CluesFlowTask"],
        # 2026-12-26：地图快速传送与只读实时视觉导航（默认 _enabled=False，离线验证）
        ["tasks.map_fast_travel", "MapFastTravelTask"],
        ["tasks.nav_task", "VisualNavTask"],
    ],
    "mcp": {
        "enabled": False,
        "port": 8765,
        "artifact_directory": str(ROOT / "logs" / "mcp"),
    },
}

# 预览/保存截图副本的隐私遮挡：ok-script 的 Screenshot.to_pil_image 会对帧副本调用
# screenshot_processor；识别帧（next_frame/OCR）不过这个钩子。install 会串联已有处理器并
# 在左下 UID 区做马赛克 + 标注「UID 已隐藏」；overlay 在配置导入阶段通常尚未创建，
# 拿不到时只安装 screenshot_processor（幂等）。
install_preview_privacy(config)
