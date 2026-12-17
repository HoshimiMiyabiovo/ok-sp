"""自动战斗热键默认值与全局配置项。

默认值按 2026-12-16 公测实机画面与公测键位资料：
- E = 技能，Q = 大招，F = 处决，Shift = 闪避，鼠标右键 = 化解/弹反，鼠标中键 = 锁定；
- 公测是 4 人队，切换键为 1/2/3/4。
其中 Extra Key（r）在白银之城界面没有取证，只是占位值，按实际机制在 GUI 设置页或
configs/Combat Hotkey.json 里改；Execute Key（f）按公测攻略/官方战斗手册的 F 处决口径设置，
实机 UI 校准后可在设置页修改；其余按键仍以实机校准后的键位为准。
"""

from ok import ConfigOption

COMBAT_HOTKEY_NAME = "Combat Hotkey"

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

COMBAT_HOTKEY_DESCRIPTION = {
    "Skill Key": "战技/技能按键（实机界面确认 E）",
    "Ultimate Key": "终结技/大招按键（实机界面确认 Q）",
    "Execute Key": "处决按键（公测键位确认 F，敌人晕眩时按；F 也兼交互/钩锁，仅在处决提示出现时使用）",
    "Extra Key": "额外动作按键（未在白银之城取证，r 仅为占位，按实际机制配置）",
    "Dodge Key": "闪避按键（实机界面确认 Shift，默认 lshift 为左 Shift）",
    "Parry Key": "化解/弹反按键（实机界面确认鼠标右键，默认 right；按鼠标键发送）",
    "Lock Key": "锁定按键（实机界面确认鼠标中键；当前框架无锁定动作，仅配置预留）",
    "Switch Keys": "切换 1/2/3/4 号位角色的按键，逗号分隔（4 人队，默认 1,2,3,4）",
}


def make_combat_hotkey_option():
    return ConfigOption(
        COMBAT_HOTKEY_NAME,
        dict(DEFAULT_HOTKEYS),
        description="In-game hotkeys used by auto combat",
        config_description=dict(COMBAT_HOTKEY_DESCRIPTION),
    )
