"""白银之城自动战斗框架（仿 ok-ww 的 AutoCombatTask / BaseCombatTask / BaseChar）。

模块划分（按需直接 import 子模块，包初始化保持零副作用，config.py 可安全导入 hotkeys）：
- character.py     BaseChar、CharType、SwitchPriority（角色动作与输出轴基类）
- char_registry.py 内置角色注册与头像模板识别
- custom_team.py   自定义队伍包（configs/custom_teams/<A__B__C__D>/）加载/校验/热重载
- base_task.py     BaseCombatTask（切人投票、freeze 计时、热键、读屏扩展点、红黄闪光反应）
- auto_combat.py   AutoCombatTask（TriggerTask，自动战斗主循环）
- hotkeys.py       Combat Hotkey 全局配置默认值（E/Q/F 处决/Shift/右键/中键/1,2,3,4）
- flash_detector.py 红/黄光全屏十字闪光检测器（HSV 颜色 + 13px 带覆盖率 + 突增过滤）

4 人队（TEAM_SIZE=4）；框架默认关闭且读屏扩展点保守返回 False，未实机校准前不会对游戏发送任何输入。
"""
