"""借鉴 Xicheng-Z/ok-sp、yibo/ok-spa、Els00Qan/ok-sp 的日常机制层。

只放不依赖 ok-script 运行时、可离线测试的纯逻辑：
- evidence：证据等级 / 模块状态 / 动作计划与回执
- journal：待核验操作写盘（结果不明跨运行不重试）
- frame_gate：拒绝重复旧帧充当独立证据
- orchestrator：证据门控 + pending 阻断 + 结果不明停后续
- reward_cycle：Snapshot → decision → verified 三段式领取

这些模块本身不抓帧、不点击、不读配置；由上层任务注入。默认保守，
未取得实机证据的模块不得进入自动执行集合。
"""
