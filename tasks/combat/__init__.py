"""白银之城自动战斗框架（仿 ok-ww 的 AutoCombatTask / BaseCombatTask / BaseChar）。

模块划分（按需直接 import 子模块，包初始化保持零副作用，config.py 可安全导入 hotkeys）：
- character.py      BaseChar、CharType、SwitchPriority（角色动作与输出轴基类）
- char_registry.py  内置角色注册与头像模板识别（阈值 0.70）
- characters.py     内置 8 名角色注册入口（侦探/劳伦/阿芙/考狄莱/馨西亚二世/法索/灰姑娘/库拉蒂）
- chars/            各内置角色输出轴实现
- custom_team.py    自定义队伍包（configs/custom_teams/<A__B__C__D>/）加载/校验/热重载
- base_task.py      BaseCombatTask（切人投票、freeze 计时、热键、读屏扩展点、红黄闪光与提示音反应）
- auto_combat.py    AutoCombatTask（TriggerTask，自动战斗主循环入口）
- hotkeys.py        全局设置页「战斗按键」（兼容旧 Combat Hotkey）默认值
- execute_prompt.py 处决提示 F 键帽 + 红白圆环只读校验
- ammo_state.py     侦探 6 格子弹亮格计数（只读）
- flash_detector.py 红/黄光全屏十字闪光检测器（HSV 颜色 + 13px 带覆盖率 + 突增过滤）
- flash_audio.py    红黄提示音 WASAPI 进程回环采集 + 多音高 NCC 检测 + 后台监控
- party_state.py    力竭红弧检测（2026-12-21 已从战斗主链路摘除，仅保留模块代码）

4 人队（TEAM_SIZE=4）；AutoCombatTask 默认 `_enabled=False` 关闭。
"""
