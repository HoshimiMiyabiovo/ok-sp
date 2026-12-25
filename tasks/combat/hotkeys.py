"""自动战斗热键默认值与全局配置项。

默认值按公测键位：E=战技，Q=终结技，F=处决，Shift=闪避，鼠标右键=化解，1/2/3/4=切人。
设置页只显示真正生效的 6 个中文按键项（未生效的 Extra/Lock 保留在 DEFAULT_HOTKEYS 常量兜底）。
"""

from ok import ConfigOption

COMBAT_HOTKEY_NAME = "战斗按键"
LEGACY_COMBAT_HOTKEY_NAME = "Combat Hotkey"

DEFAULT_HOTKEYS = {
    "Skill Key": "e",
    "Ultimate Key": "q",
    "Execute Key": "f",
    "Extra Key": "r",
    "Dodge Key": "lshift",
    "Parry Key": "right",
    "Lock Key": "middle",
    "Switch Keys": "1,2,3,4",
}

COMBAT_HOTKEY_UI_DEFAULT = {
    "战技按键": "e",
    "终结技按键": "q",
    "处决按键": "f",
    "闪避按键": "lshift",
    "化解按键": "right",
    "切人按键": "1,2,3,4",
}

HOTKEY_UI_TO_INTERNAL = (
    ("战技按键", "Skill Key"),
    ("终结技按键", "Ultimate Key"),
    ("处决按键", "Execute Key"),
    ("闪避按键", "Dodge Key"),
    ("化解按键", "Parry Key"),
    ("切人按键", "Switch Keys"),
)

COMBAT_HOTKEY_DESCRIPTION = {
    "战技按键": "释放角色战技的按键（默认 e）",
    "终结技按键": "释放角色终结技/大招的按键（默认 q）",
    "处决按键": "出现处决提示时按下的处决键（默认 f）",
    "闪避按键": "红光闪避按键（默认 lshift 为左 Shift）",
    "化解按键": "黄光化解/弹反按键（默认 right 为鼠标右键）",
    "切人按键": "切换 1-4 号位角色的按键，用逗号分隔（默认 1,2,3,4）",
}


def make_combat_hotkey_option():
    return ConfigOption(
        COMBAT_HOTKEY_NAME,
        dict(COMBAT_HOTKEY_UI_DEFAULT),
        description="自动战斗使用的游戏内按键设置",
        config_description=dict(COMBAT_HOTKEY_DESCRIPTION),
    )
