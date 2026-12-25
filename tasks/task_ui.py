"""任务页展示元数据：图标、分组与短副标题（ok-script 3.0.13 TasksPage）。

ok-script 3.0.13 的任务列表在没有 ``task.icon`` 时用任务名首字当占位图标
（「启动游戏」→「启」），且卡片副标题只有一行（约 17 个汉字就会被省略号截断）。
这里统一给每个任务配图标/分组/短副标题；详细操作说明仍留在 config_description、
模块 docstring 与 README，不在列表里复述。
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ICON_DIR = ROOT / "assets" / "icons"

# 分组名 → 分组页签/标题图标（ok-script 内置图标名，自动跟随明暗主题）
GROUP_ICONS = {
    "日常": "calendar",
    "活动": "grid",
    "月度": "calendar",
    "只读巡检": "scan",
    "骨架": "layers",
}


def icon_source(name: str) -> str:
    """自绘 SVG 返回绝对路径；其余按 ok-script 内置图标名原样返回（由框架着色）。"""

    custom = ICON_DIR / f"{name}.svg"
    if custom.is_file():
        return str(custom)
    return name


def apply_task_ui(task, *, name: str, description: str, icon: str, group: str = None) -> None:
    """设置任务在任务页上的名称、一行副标题（建议 ≤16 字）、图标与分组。"""

    task.name = name
    task.description = description
    task.icon = icon_source(icon)
    if group is not None:
        task.group_name = group
        task.group_icon = GROUP_ICONS[group]
