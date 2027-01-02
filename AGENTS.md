# AGENTS.md

本文件是本仓库的长期约定，所有改动（含 AI 代理）必须遵守。

## 项目概况

- 白银之城（Silver Palace，乐元素，进程 `SilverPalaceClient-Win64-Shipping.exe`）自动化，基于 ok-script 3.0.13。
- Python 一律使用项目解释器 `.venv\Scripts\python.exe`（3.12）。
- 任务代码在 `tasks/`（在 `config.py` 的 `onetime_tasks` 注册），测试在 `tests/`；
  触发任务（`AutoCombatTask`、`QuestFlowTask`、`CluesFlowTask`）在 `trigger_tasks` 注册。
- 本工程目前有启动链路 + 日常（`TodoDailyTask` 待办/城中漫游、`MailDailyTask` 邮箱、
  `StaminaTask` 历练清体力、`DetectivePassDailyTask` 侦探行令收取、`EstateDailyTask` 城市地产）
  + 月度采购（2026-12-20，`tasks/mall.py`：ESC 商城 → 思绪兑换 → 思维砂砾 → 只买满审视弹/解谜弹；
  独立壳隐藏，由一条龙配置页最前 `商城月度采购` 开关（兼容旧 `Run Mall Monthly`，默认开）在启动时
  按 `configs/mall-monthly-state.json` 的 `purchased_month` 检测执行）+ 整合任务
  `OneDragonTask`「一条龙」（`tasks/one_dragon.py`：商城月度检测 → 待办 → 邮箱 → 城市地产收益 →
  历练清体力/自动战斗/回沙漏领奖 → 侦探行令，另含默认不勾选的实验性日常/活动多选步骤）
  + 自动战斗框架（`tasks/combat/`，仿 ok-ww，当前启用 E/Q 盲发、F 处决提示读屏门控与红黄闪光/提示音判定）。
  其余未取证日常/战斗流程不要猜按钮坐标或放宽判定。

## 运行环境（必须）

- 整条启动链是提权进程：安装根 `Launcher.exe` 是 asInvoker 引导壳，内部 `ShellExecuteExW + runas`
  拉起版本目录里 requireAdministrator 的 `SilverPalaceLauncherCN.exe`。
  非管理员进程对提权窗口的抓帧/点击会被 UIPI 静默拒绝（表现为「点了没反应」而不是报错）。
- GUI 与开发用 MCP 运行时都必须以管理员启动；`start_gui.py` 会自动请求 UAC。
- 开发 MCP：`.venv\Scripts\python.exe start_mcp.py`（同样需要提权），连接信息在 `logs/mcp/connections/`。
- 任务入口统一预启动：`tasks/launcher.py` 的 `AutoStartGameTask` 以 `enable_after_start` 注册，
  任何任务启动都会先检查游戏进程，不存在时调 `LauncherTask.run()` 走启动器链路，失败会禁用同批任务。
  `config.py` 的 `windows.start_exe` 保持 `False`（框架直启 exe 会绕过启动器的版本检查/更新/登录）。
- **委派调用必须带 `delegated_task_run`**：`AutoStartGameTask` 同步调 `LauncherTask.run()` 时，
  LauncherTask 不在本次 onetime 队列里（`_enabled=False` 是常态）。2026-12-19 提权冷启动实机：
  `GameTaskBase._is_task_stopped` 把它当「已停止」→ 输入守卫拒绝点击启动器「开始游戏」。
  现在 `with delegated_task_run(launcher): launcher.run()` 标委派深度，守卫改看
  `executor.current_task._enabled` + 委派上下文（无当前任务时 fail-closed）；新增后台任务同步调用
  别的任务实例也要包这层标记。

## 启动器是两层进程（取证结论，勿改回去）

- 要等的是 **`SilverPalaceLauncherCN.exe`**（版本目录里、requireAdministrator、窗口标题「白银之城」），
  不是安装根的 `Launcher.exe`（0.2s 自己退出的引导壳）。
- `SilverPalaceMonitorCN.exe` 是启动器子进程，`SilverPalaceClient.exe` 是 UE 引导壳，
  **都不是游戏本体**；游戏进程只认 `SilverPalaceClient-Win64-Shipping.exe`。
- 同一台机器可能装着别的启动器；进程判定按 exe 路径前缀限定在本站安装根，窗口匹配用标题正则。

## 窗口交互与抓帧

- **统一 Pynput（2026-12-28 用户决策）**：后台 `PostMessage` 抓得了帧却点不了游戏 UI / Qt 启动器，
  两套口径还让面板显示（待机 PostMessage）跟实际动作（运行 Pynput）看起来不一致。现在
  `config.py` 顶层 `windows.interaction` 只列 `["Pynput"]`，并在导入时把 `configs/devices.json`
  里记住的旧 `PostMessage` 重置回 `Pynput`（框架 `set_interaction` 在配置值已相同时会跳过切换）。
  启动/待机/运行全程真实输入，不再静默切后端。
- **统一 Pynput 的前提补丁** `tasks/executor_sleep_compat.py`（`config.py` 导入时安装）：上游
  `TaskExecutor.sleep` 在 `interaction is None` 或 `should_capture()` 为 False 时只 0.1s 空转
  不计时，`next_frame(time_out=...)` 的超时永不生效（无窗口冷启动/非前台会永久阻塞，2026-12-25
  实机卡 26 分钟）。补丁保留显式暂停的无限等待，但非前台/无交互时按 deadline 返回；不要删或绕过。
- 游戏内/启动器点击走 `Pynput` 真实输入，且窗口必须前台：后台时 `should_capture()` 为 False，
  既不抓帧也不点击。`ensure_capture` 的 `windows.interaction` 只能传字符串，传列表会把列表写进
  `win_interaction_class`，后续 `isinstance` 直接崩。
- **点「开始」前必须等交互实例真的就绪**（`_ensure_real_input`）：`set_interaction` 只换
  「待用类」，真正干活的实例由 RefreshAdb 线程异步替换；不等就绪就点击会没有可用真实输入
  （旧版会退回 PostMessage，Qt 启动器完全不响应）。实例未换好时它用「先置 PostMessage 再
  set_interaction(Pynput)」逼框架重建实例，最终 `devices.json` 仍落回 Pynput。
- **点完必须验证生效**：20s 内游戏进程出现、或启动器窗口自己隐藏才算点进去；没有就重点，
  最多 3 次；启动器正在更新（右下「更新中/下载中」）时不许重复点。
- **进程级等待不能用 `self.sleep`**：Pynput 下窗口不存在时框架 `TaskExecutor.sleep` 只在
  可抓帧时计时（`executor_sleep_compat` 补丁后虽会超时返回，但等待语义仍不可靠）。
  `launcher.py` 统一用 `_safe_sleep`（`executor.check_enabled()` + `time.sleep`），
  并覆盖了 `BaseTask.sleep`，让 `click(..., after_sleep=)` 也走同一实现。
- **启动器隐藏窗口占前排坑（2026-12-25 实机，卡死 26 分钟）**：启动器点「开始游戏」后把自身
  Qt 主窗口隐藏（`IsWindowVisible=False`），但 Windows 的 `GetForegroundWindow()` 仍停在那个
  隐藏窗口上；ok 自带的 `bring_to_front()`（`BringWindowToTop+SetForegroundWindow`）与 runner
  的 `AttachThreadInput` 兜底都被拒。而 Pynput 非前台时 `should_capture()=False`，
  `TaskExecutor.sleep()` 只 0.1s 空转不计时 → `next_frame()` 的 6s 超时永远走不到，主线程永久
  阻塞（无日志、无报错、进程还在）。**修复**：`tasks/foreground_guard.py` 的
  `force_foreground(hwnd)` 依次尝试 常规置顶 → 模拟 Alt 按键解锁（实机唯一生效：按下 Alt 让
  本进程成为「最后收到输入事件」的进程再 SetForegroundWindow）→ `AttachThreadInput` →
  最小化还原；`GameTaskBase._ensure_foreground()` 用它重试到 `FOREGROUND_SWITCH_TIMEOUT=10s`，
  超时走 `_abort_foreground`（有缓存帧才失败取证，无缓存帧直接抛错——否则取证会走
  `self.frame` 再次进入卡死的 `next_frame`）；`GameTaskBase.next_frame()` 统一先
  `_ensure_foreground()`，`_attach_game()` 也改用强切。统一 Pynput 后
  `tasks/executor_sleep_compat.py` 又在框架层兜住了非前台 sleep（`next_frame` 超时能正常返回），
  但任务侧仍必须先 `_ensure_foreground`/输入守卫，改取帧/前台逻辑时不要绕过
  `_ensure_foreground` 或退回只调 `bring_to_front()`。`_ensure_foreground` 只对已经
  `_capture_window_identity()` 绑定的窗口（`_window_identity[0] == 当前 hwnd`）做强制前台
  重试；未绑定任务/离线识别测试（`TaskTestCase` 共用全局 `ok.executor`）直接放行，避免
  去切无关的真实窗口或空等超时。离线回归：`tests/test_foreground_guard.py`。
- 失败出口必须 `_raise_enter_game_failed`：先截图 + 全量 OCR 再抛错，不允许只留一句「超时」。
- 客户端进程起来后停在标题页「CLICK TO START」（实机 OCR 识别成 `CLICKTOSTART`，宽字距），
  必须用 Pynput 点一下并确认标题页消失才进加载页；游戏已在运行时不超过标题页直接跳过。
  2026-12-15 使用者已确认 ACE 对合成输入/读图/OCR 的口径并自担风险，允许这一步游戏内点击。
- 1.0.0.28 标题页双态（2026-12-16 实机）：待唤醒态只有 LOGO + 右侧菜单（公告/设置/登出/修复/退出），
  没有 CLICK TO START。`_title_menus_visible()` 在右侧竖条区域至少命中 2 个菜单词才判标题页
  （启动器主页也有单个「公告」），命中后点中部空白 `TITLE_WAKE_REGION` 唤醒，最多
  `MAX_TITLE_WAKES=3` 次；出现文案后再走原点击逻辑。
- 首启热更完成弹窗「提示 / 更新已完成，请重新启动游戏 / 确认」（1.0.0.28 实机）：
  `_find_update_restart_dialog()` 必须同时识别到重启文案与「确认」；点确认用 `_slow_click_box()`
  （Pynput 20 步平滑移动 + 悬停 0.35s + 按住 0.15s；实机瞬移/短按点不中）。点完等旧客户端退出、
  新 PID 出现后再 `_attach_game()`（新窗口句柄），上限 `MAX_UPDATE_RESTARTS=3`，重启后标题页等待重新计时。
  **2026-12-19 实机 1.0.0.31**：弹窗文字先被 OCR 识别时按钮还在淡入，第一次点击被吞，旧实现只点一次
  然后干等 180s 超时失败。`_handle_update_restart_dialog` 现在先等 `UPDATE_DIALOG_SETTLE_SEC=1.5s`，
  点后每 `UPDATE_CLICK_VERIFY_SEC=20s` 未重启就重新定位「确认」再点（最多 `MAX_UPDATE_CLICKS=3` 次），
  总预算仍 `UPDATE_RESTART_TIMEOUT=180s`；测试锁重试与耗尽路径。
- 游戏已在运行 ≠ 已在主世界（2026-12-17 实机暴露）：GameAuto 的 prelaunch 流程刚拉起客户端时
  还在「正在编译着色器」等加载页，既没有标题页文案也没有主世界 HUD；旧实现 `optional=True` 一见
  没有标题页就返回 False，接着 60s 主世界确认直接超时失败。现在 `_handle_title_screen(optional=True)`
  先 `_main_world_confirmed()`（主世界 HUD 全命中才快速跳过），否则照常等标题页/待唤醒菜单/更新弹窗
直到 `Title Screen Timeout`；`_enter_game` 里点过标题页（`title_handled=True`）按新启动给 300s
主世界预算，只有快速跳过才用 60s。
- 版本更新后的首次启动会停在「正在编译着色器，请耐心等待 xx%」加载页（2026-12-20 实机 1.0.0.36：
  整轮编译 5 分钟以上，文字框 (842,910)-(1077,929)，onnxocr 0.99），期间既没有标题页文案也没有
  主世界 HUD；旧实现把 `Title Screen Timeout`（300s）整段耗尽后误报「等待标题页超时」，预钩子失败
  又把同批任务连带禁用。现在 `_handle_title_screen` 两个分支命中 `_shader_compiling()`（画面下部
  中央小区域只读 OCR，不点击）就把计时起点拉到当前、每 30s 一条心跳；编译总时长超过
  `SHADER_COMPILE_MAX_SEC=1800s` 才走 `_raise_enter_game_failed` 熔断（进度条卡死也不会无限等）。
  回归 `tests/test_launcher.py` 的 `ShaderCompileWaitTest`。**修复后没有再实机复现编译场景**
  （着色器只编译一次），只用当次失败取证截图做了 OCR 命中回放 + 标题页截图负例。

## 输入守卫、待核验账本与隐私（2026-12-18）

- 所有游戏内/启动器输入必须经过 `GameTaskBase` 的输入守卫（`_authorize_input` / `click` /
  `send_key` / `send_key_down`；启动器 `pynput_slow_click` 前也要先 `_authorize_input`）：任务未停止/未暂停、
  窗口在前台、窗口句柄+PID+客户区尺寸与 `_capture_window_identity()` 记录一致。任何一项无法确认都抛
  `TaskDisabledException` 拒绝输入；`send_key_up` 故意不拦截，保证能松开按键。
  **2026-12-20 使用者口径**：取消 `user_busy` 检查——不再因外部按住 Ctrl/Alt/Shift/Win 或鼠标键让位停止。
  实机 08:37:03 脚本只发右键化解，外部左键被按住触发 `user_busy` 把一条龙停了；现在只要任务未停止且
  前景仍是游戏窗口就继续打。失焦/停止/窗口身份不符仍 fail closed。
  不许绕过 `_authorize_input` 直接用裸 pynput/框架 interaction 发输入。转镜头用的相对鼠标位移也走
  `GameTaskBase.move_mouse_relative(dx, dy)`（先 `_authorize_input`，再 `tasks/game_base.py` 的
  `send_relative_mouse_move` 用 Win32 `SendInput(MOUSEEVENTF_MOVE)` 发相对位移；Pynput 的 `move` 是
  SetCursorPos 绝对定位，UE 镜头未必响应）。
- 领取/消耗动作必须接 `ActionJournal`（`tasks/framework/journal.py` → `configs/daily-pending.json`）：
  `TodoDailyTask` 每次「领取」、`MailDailyTask`「领取全部」、`StaminaTask`「进入历练」、
  `TrainingClaimFlowMixin` 点「领取奖励」（module_id=stamina, action_id=claim_training_reward）前 `_begin_claim`
  写 pending，画面确认回执后 `_confirm_claim`（领奖要核验「历练成功」结算页 +「消耗：N」= 所选档位 + 领奖前精力足够），
  失败/异常 `_mark_claim_uncertain` 保留。存在 pending（含损坏
  文件）时三个任务在 attach/输入前就拒绝；清除只靠人工核对到账后删文件，脚本不自动清除。邮箱默认口径见
  README（无回执但仍停在邮件页按幂等放行；`Require Claim Confirmation=true` 时无回执保留 pending 并失败）。
- 保存截图必须经 `GameTaskBase.screenshot` 的 `mask_private_frame`（左下 UID/延迟、左上头像/昵称；
  2026-12-21 已收窄移除原右上整条，不再遮挡主世界 HUD 的 H/Alt 键，详见下方「界面状态判定」；
  识别帧不变）；失败取证的 OCR 文本用 `scrub_text` 写日志；新增诊断输出也要先脱敏。
  `tools/check_hygiene.py` 是仓库隐私门禁（CI 跑 `--history`）：不要提交本机绝对路径、`C:\Users`、UID 标签
  或超限大图；`ok_templates/`、`assets/templates/` 是有意入库的脱敏模板白名单。
- 配置分层与中文 UI 规范（`tasks/game_env.py`、`tasks/ui_config.py`）：安装目录 / 官方启动器路径 /
  游戏进程名 / TapTap 兜底 / 自动清理残留进程属于「这台机器」，一律放全局设置页「游戏安装」
  （兼容旧「Game Install」，落 `configs/游戏安装.json`，已 gitignore），**不许再塞回 `LauncherTask` 的任务配置**；
  热键归全局设置页「战斗按键」（兼容旧「Combat Hotkey」，落 `configs/战斗按键.json`，已 gitignore）；任务配置统一
  精简中文化，底层特征/超时/文案键在配置缺省时回退代码默认常量（显式传入旧英文键或空串仍兼容）。
  读取统一走 `game_env.read_game_install()` / `game_env.game_exe()` 等；旧版 `LauncherTask.json` /
  `Game Install.json` / `Combat Hotkey.json` / 旧英文任务配置由 `migrate_legacy_task_config()` 与
  `migrate_ui_configs()` 启动时幂等迁移（目标已存在不覆盖）。
- 启动链：僵尸客户端进程默认只检测并明确报错（`自动清理残留进程` / 旧 `Clean Zombie Processes` 默认 `False`，打开才终止）；
  发现多个有效游戏窗口直接停止；`允许 TapTap 快捷方式兜底` 只在官方启动器路径无法解析时兜底，
  配了路径却打不开按配置错误硬失败；`Manual Action Texts` 默认留空（仅支持代码/配置注入），不许凭猜测填写登录/验证码/协议
  文案（先实机截图取证）。启动超时合成一段总预算 `启动超时（秒）`（旧 `Start Timeout`，默认 1200s），内部仍按「启动器界面最多
  占前 180s」分段，不要再拆回「等界面 / 等客户端」两栏。
- WGC Win10 探针 `tasks/wgc_compat.py` 由 `config.py` 导入时安装（ok-script 3.0.13 把 WGC 误绑到 20348），
  不要删或绕过。
- 模板匹配：`GameTaskBase.find_feature` 原始匹配命中必须原样返回（不改阈值/坐标）；只有未命中才允许
  `tasks/robust_vision.py` 的 0.9–1.1 缩放 + 灰度 DoG 兜底；新增模板补原路径/退化/负例测试。

## 反作弊（红线）

- 客户端带腾讯 ACE（`SilverPalace\Binaries\Win64\AntiCheatExpert\`，含内核驱动）。
- 2026-12-15 使用者已确认 ACE 对合成输入/读图/OCR 的检测口径并自担风险，允许启动链路在游戏
  标题页发 Pynput 点击，并允许 `TodoDailyTask` 在游戏内按 ESC、点 ESC 菜单「待办事项」、页签与
  「领取」按钮（点「开始」仍点在启动器 Qt 窗口上，不在 ACE 保护的游戏进程里）。
- 2026-12-17 使用者要求加「邮箱领取」（ESC 菜单邮件图标 → 邮件页「领取全部」），视为对
  ESC 图标行与邮件页按钮点击的授权；未涉及的页面仍按上一条口径单独确认。
- 2026-12-19 使用者要求加「城市地产」收益：明确「实机提权按照城市地产跑一下裁一下模板，然后接入一条龙」，
  据此授权在游戏内点击 ESC 菜单「地产」入口与城市地产页「当前可领取/已达上限」标签领取普通收益，
  并只读识别页面（标题/里程碑/计划阶段/余额/金额/速率/冷却）。**未授权**：点里程碑「可获得奖励」、
  顶部「计划阶段」红点、购买/升级/协助派遣等任何消耗资源按钮；里程碑就绪时只记录并跳过。
- 2026-12-19 使用者要求加「侦探行令」收取，并明确「需要日常满了才能领，所以应该在日常一条龙最后」。
  据此授权在侦探行令页内点击：ESC 菜单入口「侦探行令」、顶部「纪事」/「行录」两个页签、
  两页底部的「一键收取」。**未授权**：右下「解锁「真理的信标」」（付费解锁）、单条领取按钮、
  列表滚动、本周/本期纪事子页签；这些都按上一条口径另行确认。
- 2026-12-20 使用者给出 4 张实机截图（主世界沙漏 6m 徽记 →「F 领取奖励」→「领取奖励」弹窗
  x1 消耗 x30 / x2 消耗 x60 →「历练成功」结算页「消耗：30」/「退出历练」/「再来一次」）并说明
  「它会有个文字在这里。可能需要转一圈寻找」，据此授权清体力通关回主世界后：转镜头寻找沙漏
  （`GameTaskBase.move_mouse_relative` 相对鼠标位移）、W/S 小步靠近、按 F「领取奖励」、在弹窗里
  选 x1/x2 档位并点「领取奖励」、在「历练成功」页点「退出历练」。**未授权**：点「放弃奖励」、
  「再来一次」（从未进入/退出以外用途未取证）、弹窗其他区域、副本结算页其他按钮；不猜坐标/不跳过回执。
- 2026-12-20 使用者就「战斗失败」页做过**一次性**授权（问答里明确选「授权脚本点一次」，仅此一次）：
  由提权一次性脚本在「前台 = 游戏窗口、无按键/鼠标按住、区域 OCR 命中「复苏」」三项校验通过后，点其
  框中心 (959,989)@1080p 一次（Pynput 20 步平滑 + 悬停 0.35s + 按住 0.15s）。实机结果：点击后 ≤3s
  回到主世界，落点在副本入口沙漏传送点旁，没有确认弹窗、没有可见的消耗提示；**是否消耗道具未取证**
  （单次观察）。随后**使用者确认「复苏」不消耗任何道具并授权直接点击**：一条龙在失败结算页识别到
  「战斗失败」标题（`Failure Page Text`）与其下方「复苏」按钮（`Revive Button Text`）后直接点击，等
  `Revive Return Timeout` 内回主世界；不写 ActionJournal、本轮不领奖，继续后续配置轮次/步骤。
  只识别到标题但找不到按钮、或点击后超时未回主世界，仍截图 + 全量 OCR 如实失败；不盲点、不点其他区域。
- 2026-12-20 使用者要求加「商城月度采购」并给出 7 张实机截图（ESC 菜单「商城」、商城首页、
  思绪兑换的「思维碎片/思维砂砾」两页、审视弹/解谜弹道具详情、「已获得」浮层），明确
  「esc界面商城，思绪兑换，思维沙砾，一定要切换到思维沙砾，可以用两张页面上独有物品来判断，
  买审视弹和解谜弹，买满，别的不要买，每月1号刷新」。据此授权在游戏内点击：ESC 菜单「商城」入口、
  商城页左侧「思绪兑换」、思绪兑换页顶部「思维砂砾」页签（当前已在则不必点）、「审视弹」「解谜弹」
  两张商品卡片、道具详情弹窗的加号按钮、「确认」、「取消」（仅剩余可买为 0 时关闭且不购买）、
  「已获得」浮层底部「点击空白区域关闭」；每次「确认」前写 ActionJournal、只认「已获得」浮层且
  物品数量=购买数量为回执。**未授权**：买演绎弹/《万物研究》/书签/原液等其它商品、点「思维碎片/
  晶体兑取」页签、左侧其它入口、减号/双箭头按钮、道具详情其它区域、除「取消」外的放弃路径；
  不猜坐标、不跳过独有物品/数量/余额/回执核验。限购每月 1 号刷新；**2026-12-20 晚使用者先要求
  做成开关（「我有这功夫来这点一下不是自己就买了」），随后明确「放在启动一条龙的时候检测执行」**：
  采购并入一条龙启动检测（`OneDragonTask` 配置页最前 `Run Mall Monthly` 开关，默认开；不再占
  任务页独立入口、不再做 `TriggerTask`）：每条一条龙启动确认主世界后读
  `configs/mall-monthly-state.json` 的 `purchased_month`，本月未购才自动走同一套购买流程（点击集合与
  授权边界不变）并在成功后写月份，本月已购只跳过不打开商城；失败不写月份，下次一条龙重新检测
  （仍受 ActionJournal pending 门控）。`MallMonthlyTask` 退为 `visible=False` 调试壳。
- 接游戏内其他日常/战斗流程之前，仍须由使用者确认对应 ACE 风险与边界；不许默认照搬其他游戏的
  点击链，更不许尝试绕过/暂停反作弊服务。自动战斗框架同样受此约束：默认关闭与离线测试不等于
  已获准在 ACE 保护的游戏进程内发战斗输入，启用前必须由使用者单独确认。

## 自动战斗框架（仿 ok-ww，默认关闭）

- 代码在 `tasks/combat/`：`character.py`（`BaseChar`/`CharType`/`SwitchPriority`，`TEAM_SIZE=4`）、
  `char_registry.py` + `characters.py`（8 角色注册与头像模板识别）、`chars/`（8 个内置角色轴）、
  `custom_team.py`（4 人队自定义队伍包）、`base_task.py`（`BaseCombatTask` 切人投票/切换执行/freeze 计时/
  读屏扩展点/`poll_flash()` 红黄闪光与提示音反应）、`auto_combat.py`（`AutoCombatTask(TriggerTask)` 主循环）、
  `hotkeys.py`（全局设置页「战斗按键」，兼容旧 `Combat Hotkey`）、`execute_prompt.py`（处决提示圆环校验）、
  `ammo_state.py`（侦探 6 格子弹亮格计数）、`flash_detector.py`（红黄十字闪光检测器）、
  `flash_audio.py`（红黄提示音 WASAPI 进程回环采集 + 模板/频谱检测器 + 监控封装）；
  `party_state.py`（阵亡/力竭判定 = 头像灰度 + 外圈红弧，2026-12-31 按新口径重新接入 `BaseCombatTask`：
  当前位角标消歧、切人/处决让位/切治疗跳过阵亡槽位）。
- `AutoCombatTask` 默认 `_enabled=False`；显式将 `Combat Features` 设为空串时 `in_combat()` 恒 False，
  键缺省（如精简中文 UI 配置）时回退默认 5 个取证模板（`combat_hud_e_key,combat_player_hp_bar,combat_player_hp_diamonds,combat_skill_e,combat_ultimate_q`，
  `combat_hud_e_key` 源图 `ok_templates/combat_hud_full_ammo.png` bbox (1188,973,26,26)，其余源图 `ok_templates/combat_hud.png`，
  任一命中即入战；敌人血条不能单独当入战判据）；
  `get_switch_gauge()` 默认 0.0；`get_team_state()` 已按 1080p 队伍轮盘帧标定（头像模板命中才返回
  True，未注册/未命中仍 False）。
  **2026-12-28 实机「打着打着不打了」修复**：整天日志 21:22~21:28 共 28 次「连续 12 帧未命中战斗特征，判定退出战斗」
  → 触发任务反复停手（空窗 0.5~49s）。原因：4 个视频取证模板在实机状态变化后同时失效——
  `combat_player_hp_bar` 含 HP 数值与血条填充（掉血/换人后 ≤0.47）、`combat_player_hp_diamonds` 实为弹药前两格
  （切人/弹药变化 0.05）、`combat_skill_e`/`combat_ultimate_q` 与实机 E/Q 图标位置不符（0~0.17）；
  `combat_party_exhausted.png` 实机战斗帧 4 项全不命中。新增实机常驻 E 键帽特征 `combat_hud_e_key`
  （能量条右侧 E 提示框，放默认特征最前）：6 张实机战斗帧 0.953~1.000，脱战/主世界/ESC/待办/交互提示帧
  0.11~0.23 全不命中；`tests/test_launcher_page.py` 补实机战斗帧入战 + 非战斗页负例回归，`tests/test_combat.py`
  默认特征数改 5。**实机复核待做**：需重新加载任务/重启 GUI 才会用新模板（运行中的进程是旧代码）；
  21:28:07 的「切换前台未成功（当前前台 '搜索'）」是切走窗口后输入守卫按设计停手，不是本次根因。
- **2026-12-18 使用者要求实际接入 E/Q/F 与红黄闪光判定**（不要改回全部门控 False）：
  - `action_available()` 默认按配置 `Assumed Actions`（**2026-12-19 起默认 `skill,ultimate`**）盲发——视为
    可用，`send_action_key`/`hold_action_key` 发键后记 `Assumed Action Cooldown`（默认 0.5s）冷却，
    冷却期内返回 False，既让角色轴真的按出 E/Q，又避免 `_press_action` 确认循环/角色轴连按；
    `parry`/`extra` 不在盲发名单（仍 False），`parry` 只由闪光判定触发；读屏校准后可覆写本方法。
    **2026-12-19 使用者要求「识别到处决提示才按 F / 取消 execute 盲发」**：`_assumed_actions()` 丢弃
    `execute`（旧配置残留也忽略），`action_available('execute')` 必须 `is_execute_prompt_visible()` 命中
    且发键冷却结束才返回 True；`try_execute()` 只在看到处决提示时按 F；不要改回盲发 F。
  - `React to Flash` 默认 True：`AutoCombatTask` 主循环每轮、`BaseChar.sleep` → `combat_sleep`
    等待期间按 ~30fps 调 `poll_flash()`（`next_frame` 取新帧）→ 黄光右键化解、红光 Shift 闪避。
    `flash_detector` 改为 `cv2.inRange` + `cv2.reduce`（约 18-20ms/帧，原来 ~46ms）。
  - 2026-12-18 晚修复轮询盲区：`hold_action_key` 长按 E（0.9~1.2s）改 `send_key_down` →
    `combat_sleep`（30fps 轮询闪光）→ finally `send_key_up`；`_press_action` 确认循环与
    `_perform_switch` 等待期间也调 `poll_flash()`（之前长按/切人确认阶段完全看不到闪光）。
- 全局设置页「战斗按键」（兼容旧 `Combat Hotkey`）默认暴露 6 项中文热键：战技=`e` / 终结技=`q` /
  处决=`f`（F 也兼交互/钩锁）/ 闪避=`lshift` / 化解=`right`（走鼠标 `click(key="right")`）/
  切人=`1,2,3,4`；中键锁定（`Lock Key=middle`）与 `Extra Key=r` 仅保留在内部常量兜底、不在设置页展示。
  实机复核前不要凭键位猜测改默认。
- 红黄闪光（2026-12-16 公测 1080p 视频逐帧取证 + 2026-12-18 三段 1080p 实战视频复核）：黄光约
  3-4 帧 0.10s → 右键「化解」，红光约 4-8 帧 0.13s → Shift「闪避」；需约 30fps 逐帧抓帧、首帧/次帧按键。
  检测器排除顶部/底部/左下轮盘/右下技能 HUD 后按 HSV 颜色 + 13px 横/竖带覆盖率/占比门槛 + 相对
  上一帧颜色像素突增判定。2026-12-18 晚按新视频 `BV1njUazaEpL`（50级侦探无伤勋章骑士）、
  `BV1N8C1zaEAP`、`BV1fkCRz5ECF`（灰姑娘火焰）复核并优化（`tasks/combat/flash_detector.py`）：
  红光 `H>=165`（旧 `H<=8` 把橙红火焰当红光）、黄光 `H 14-45`；十字判据要求横竖两臂都有证据 +
  臂强度/十字强度守卫（旧 OR 规则让单竖柱火焰/头像高光/单横火线误报）；亮场景远距红光
  `total>=8k & row_frac>=0.40 & col_frac>=0.05` 例外。误报对比：BV1fk 火焰 1 组→0 组，
  BV1N8 火焰/近景多处误报清零，同时找回低亮度真黄闪并修正红黄同时满足时误判 yellow（`f10863`
  实为红光）。新增脱敏夹具 `ok_templates/combat_flash_yellow_combat_*.jpg`、`combat_flash_red_combat_*.jpg`、
  `combat_flash_fire_negative_*.jpg`（来源视频/帧号见 `tests/test_combat_detection.py` 注释），
  离线测试 11 项；检测器新增 `last_metrics`/`last_detection` 供 `BaseCombatTask` 诊断日志复用。
  视频取证夹具仍在 `ok_templates/combat_*.png|jpg`（入库前 UID/水印已涂黑）。
- **2026-12-18 晚声音识别与诊断（不要默认删掉）**：
  - 新增 `tasks/combat/flash_audio.py`：Windows `ActivateAudioInterfaceAsync` + `PROCESS_LOOPBACK`
    （`INCLUDE_TARGET_PROCESS_TREE`）捕获目标游戏进程树输出音频（单声道 float32 @48kHz，不写文件、
    不依赖默认输出设备），`AudioCueDetector` 支持黄/红 WAV 模板归一化互相关（阈值/冷却/同段去重）
    与可选频谱兜底；`FlashAudioMonitor` 后台线程持续采集并把命中 kind 放入线程安全队列，
    任何不可用/非 Windows/旧系统/PID 失败都写入 status/reason 优雅降级。
  - `BaseCombatTask` 在 `run_combat_round()` 启动 `FlashAudioMonitor`（finally 停止），`poll_flash()`
    同时消费 yellow/red 提示音事件；视觉与声音共用 `Flash Action Cooldown`（默认 0.35s）防止同一
    次闪光重复按键；`React to Flash Audio` 默认开，模板路径配置 `Flash Audio Yellow Template` /
    `Flash Audio Red Template`（默认 `assets/sounds/flash_yellow.wav` / `flash_red.wav`）、
    `Flash Audio Threshold`（默认 0.45）、`Flash Audio Cooldown`（默认 0.40s）；模板缺失/无窗口/采集
    不可用只告警一次并退回纯视觉，不打断战斗。按进程名解析 PID 时传 `exe_path_prefix=Install Root`
    做同名进程消歧（`hwnd`/`pid` 优先）。
  - **提示音模板现状（2026-12-19 更新）**：`docs/flash_audio_research_20261218.md` §7 已通过跨 4 段
    实战录像（17.7 分钟）的迭代去变调对齐平均提取并入库黄/红主模板（48kHz 单声道 float32，0.10s，
    19KB），推翻了 2026-12-18「按帧叠加相消 / 固定音高 NCC 只中 ~5%」的结论：提示音带
    Wwise/UE RandomPitch ±2%~3% 随机变调（黄 0.967~1.000、红 0.982~1.017）；`AudioCueDetector`
    新增 `bandpass=(1500, 6000)` 与 `pitch_ratios` 多音高变体库（17 档/色，共享单次窗口 FFT 与前缀和），
    `BaseCombatTask` 固定 16kHz / window=0.16s / hop=0.02s / threshold=0.45 /
    `spectral_fallback=False`。流式离线（20ms 分块）在 5 段录像 / 1064s 上验证：黄光 119/158（75.3%）、
    红光 32/33（97.0%）、跨色误报 0；相对视觉首帧中位延迟黄 +0.115s、红 +0.059s。**该验证是录像
    离线验证，实机音频命中/误触/延迟尚未验收**（本机日志没有采集启动成功记录）；真实录像负样本夹具与
    模板生成脚本尚未入库（`tools/record_process_audio.py` 仍是实机标定录音工具，
    `--install-root` 默认优先读 `configs/游戏安装.json` 的 `游戏安装目录`，兼容旧 `Game Install.json` 做同名进程消歧）。不要用
    频谱兜底 `cue` 事件直接冒充黄/红（`BaseCombatTask` 已传 `spectral_fallback=False`）；实机验收前
    可在配置里关掉 `闪光提示音辅助`（旧 `React to Flash Audio`）先走纯视觉。
  - 诊断：`Flash Diagnostic Seconds`（默认 5s，0 关闭）每周期输出 `[FLASH] 轮询诊断: ... 帧数/
    命中次数/音频命中/峰值 yellow_total/red_total`，供下一次实机确认轮询是否在跑以及阈值是否匹配
    实机画面（2026-12-18 白天实机 0 命中需据此区分「没遇到闪现」与「轮询/阈值问题」）。
- 实机满弹药（2026-12-17 实机帧 `ok_templates/combat_hud_full_ammo.png`，1919x1079）：主角（女侦探）
  HUD 六格弹药全亮，模板特征 `combat_player_ammo_full` 只标六格全亮矩形 (800,955,109,22) 与
  `BaseCombatTask.is_player_ammo_full()`（配置 `Ammo Full Feature`，阈值复用 `Combat Feature Threshold`）
  只作资源读屏，**不要**塞进 `Combat Features` 入战判定。剩余子弹数按「6 格子弹图标亮着几格就是几发」直接读
  （`tasks/combat/ammo_state.py::count_bullets` → `BaseCombatTask.get_player_ammo_count()`）：实机夹具 6/6
  `combat_hud_full_ammo.png` / `daily_training_combat.png`、2/6 `combat_hud.png` / `combat_hud_energy_full.png`、
  4/6 `combat_hud_energy_partial.png`、脱战/主世界 0；`Detective` 短按 E 只在子弹数 >0 时按（0 发先普攻补弹），
  强化长按 E 不受子弹数量限制、只由能量条满门控。
  该实机帧上视频取证的 `combat_skill_e` / `combat_ultimate_q` 不命中（E/Q 图标随实机状态变化），
  实机技能读屏仍需补帧定标，不能把视频特征当实机已校准。
- 实机主角能量条（2026-12-17 实机帧 `ok_templates/combat_hud_energy_full.png` 满 / `combat_hud_energy_partial.png` 半）：
  HP 条上方的能量条（重力势能），满时条全亮且 E 键上方出现 HOLD；模板特征 `combat_player_energy_full`
  只标能量条满矩形 (786,978,346,14)，读屏扩展点 `BaseCombatTask.is_player_energy_full()`（配置
  `Energy Full Feature`，阈值复用 `Combat Feature Threshold`），同样不参与入战判定。`Detective` 轴只在
  能量条满时发强化长按 E（2026-12-19 使用者口径：E 本身没有 CD，短按 E 只受子弹数量限制；强化长按 E
  不受子弹数量限制，能量满就能放）；半能量/空能量禁止发强化长按 E，也不凭亮度猜百分比。旧实现短 E 链后
  0.3s 检查 `skill_available()`（Assumed Action Cooldown 0.5s 的盲发防连按间隔被误当技能 CD）恒 False，
  导致长 E 永远发不出去；现在 `_try_charged_skill()` 只按 `is_player_energy_full()` 门控并走
  `hold_skill(..., require_available=False)`（开场满能量先打长 E）；回归见
  `tests/test_combat_chars.py::BuiltinRotationTest.test_detective_enhanced_hold_e_gated_only_by_full_energy`。
  独立正样本 `combat_hud.png`（视频满能量帧 0.758），半能量/空能量/脱战/主世界均不命中。
- **侦探 Q 顺序（2026-12-28 使用者口径，B 方案）**：Q「重力场」（伤害 + 约 3s 重力场 ≤3 跳 +
  3s 时缓）不再每次进场无条件先按：势能满 → 先长按 E 再 Q（用 Q 取消后摇，Prydwen 轴 `长按 E → Q`）；
  势能不满 → 不先交 Q，先 E 链/重击攒势能，满 100 长按 E 之后再接 Q；整个 perform 窗口都没攒满势能
  （没打出强化长按 E）才用 Q 收尾（收尾不看 `time_left`，是窗口最后一个动作）。每个窗口 Q 最多打出一次
  （`Detective._try_ultimate` / `_ultimate_done`）；回归见
  `tests/test_combat_chars.py::BuiltinRotationTest.test_detective_ultimate_waits_for_full_energy_charge` 与
  `test_detective_ultimate_finisher_when_energy_never_full`。
- 角色头像与队伍识别（2026-12-17 实机 1080p 轮盘取证）：`ok_templates/party_hud.png`（左下 UID/延迟已涂黑）
  标注 `char_detective`/`char_lorin`/`char_afu`/`char_cordelia` 与 `party_slot_badge`（非当前位数字键角标），
  经 `generate_templates` 导出；`characters.py` 注册四角色（侦探（女）主C；劳伦/阿芙/考狄莱副C）；
  `char_registry.CHAR_MATCH_THRESHOLD=0.70`（0.6 会在菜单/历练页误匹配：实测真命中≥0.79、误匹配≤0.66）；
  `BaseCombatTask.get_team_state()/char_box()` 按四槽位比例（顶部=1 当前位/左=2/底=3/右=4）识别，
  `party_hud.png`、`daily_training_open_prompt.png`、`combat_hud_full_ammo.png` 4 人全中，`main_world.png`
  3 人；当前位按「已命中、未力竭且自己的数字角标未命中」判定（「当前位在顶部无角标」是
  早期取证，2026-12-19 实机当前位在左侧 2 号槽位、无角标），
  菜单/历练页负样本全部不命中。
  **2026-12-20 法索/馨西亚二世头像模板**：使用者实机 1080p 轮盘截图 `ok_templates/party_hud_firtho.png`
  （1 号侦探/2 号劳伦/3 号馨西亚二世/4 号法索；左下 UID/延迟已涂黑）标注 `char_firtho` bbox (278,858,34,38)、
  `char_cynthia_ii` bbox (198,962,42,40)；同帧 detective 0.930 / lorin 0.893，两个新模板自匹配 1.000；
  旧夹具 4 号槽位框内对 `char_firtho` 最高 0.493、3 号槽位框内对 `char_cynthia_ii` 最高 0.626（阈值 0.70 不误报）。
  截至 2026-12-20 内置 6 个角色模板均已补齐（2026-12-26 起为 8 名，见下一条）。
  **2026-12-26 灰姑娘/库拉蒂头像模板与角色轴**：使用者实机 1080p 轮盘截图 `ok_templates/party_hud_cinderella.png`
  （1918×1079，1 号灰姑娘/2 号考狄莱/3 号馨西亚二世/4 号库拉蒂；左下 UID/延迟已涂黑）标注 `char_cinderella`
  bbox (174,774,48,52)、`char_gratia` bbox (278,858,36,38)，导出 `assets/templates/char_cinderella_1918x1079_174_774.png` /
  `char_gratia_1918x1079_278_858.png`；源图自匹配 1.000，同帧 2 号位 `char_cordelia`、3 号位 `char_cynthia_ii`
  仍命中，1 号位不误报侦探、4 号位不误报法索（阈值 0.70）；四槽位 `get_team_state()` 全中、当前位=1 号灰姑娘、
  `load_chars()` 得 Cinderella/Cordelia/CynthiaII/Gratia。该队即公开攻略的「灰姑娘 + 考狄莱 + 馨西亚二世 +
  库拉蒂」配置（主C + 破势压制 + 增伤聚怪 + 护盾生存）。独立视频战斗帧 `combat_flash_fire_negative_n8_10515.jpg`
  跨槽位命中（1 号库拉蒂 0.870 / 4 号灰姑娘 0.845），720p 缩放与 3x3 模糊退化帧仍命中；其余旧夹具槽位框内
  最高 0.494（`title_screen.png`）不误报。新增 `tasks/combat/chars/cinderella.py`（5★ 燃烧·直伤主C，Q 进淬火→E→
  4 段普攻攒 120 热能→强化重击→烈焰灰烟追击→收尾二段 Q，严禁连按两次 Q）与 `tasks/combat/chars/gratia.py`
  （5★ 凝结·生存护盾，E 套盾→Q 增伤→记 buff 交棒），内置角色增至 8 名。离线回归
  `tests/test_launcher_page.py`（cinderella/gratia 5 项：源图命中/跨槽位/退化帧/旧夹具不误报/四槽位识别/UID 脱敏）
  与 `tests/test_combat_chars.py`（27 项）。
  `char_registry.available_character_names(task)` 在头像匹配前按 `task.feature_exists` 过滤运行时未导出
  模板的已注册角色（当前内置角色已全部补齐，过滤保留给以后先注册后补裁的角色）：`FeatureSet` 对缺失
  特征会抛 `ValueError`，不过滤会让 `get_team_state()/load_chars()/seed_team_memory()` 整批匹配失败。
- 内置角色轴在 `tasks/combat/chars/`（detective/lorin/afu/cordelia/cynthia_ii/firtho/cinderella/gratia 共 8 名，按 docs 调研轴、有界循环；满弹药/6 格子弹计数/满能量条
  读屏已定标，Detective 强化长按 E 只受能量条满门控（E 无 CD、长 E 不受子弹数量限制）；势能数值、电锯速度、甜度/蓬松、血清数、
  灰姑娘淬火 12s/热能 120/烈焰灰烟 102、库拉蒂护盾/肌肉记忆、技能 CD、
  化解提示读屏仍未校准；处决提示读屏 `is_execute_prompt_visible()` 已接入 `action_available('execute')`
  门控——E/Q 按 Assumed Actions 盲发带冷却，F 仅识别到提示且冷却结束时按（不再盲发），化解只由闪光
  判定触发），离线测试
  `tests/test_combat_chars.py` 与 `tests/test_combat.py` 的 `BlindActionTest`/`FlashActionTest`
  （含按键被吞、切换超时、战斗检测失效、能量不满不发强化长按 E、E/Q 盲发冷却、F 处决提示门控与无提示
  不按 F、闪光等待轮询等用例）。
- **2026-12-18 下午实机问题修复（`docs/auto_combat_live_issues_20261218.md` §3.2~3.7）**：
  - `BaseCombatTask` 改继承 `GameTaskBase`：点击/按键/重击（`mouse_down`）全部经 `_authorize_input`
    输入守卫，`mouse_up`/`send_key_up` 同样不拦截保证松开；停机/失焦/窗口身份不符抛
    `TaskDisabledException` 拒绝输入（2026-12-20 起外部按住键鼠不再阻止输入，见「输入守卫」）。
    `AutoCombatTask` 被 trigger 调用时在回合开头
    `_refresh_stale_window_identity()`（旧窗口已销毁才重绑身份，旧窗口还活着但尺寸/PID 变了仍拒绝）。
  - 入战滞回：`Combat Exit Frames`（2026-12-21 上调为默认 **12**，旧默认 3）——已判定战斗中时连续 N 帧未命中战斗特征才退出；
    单帧/短暂掉帧先 `next_frame()` 复核，不再因掉血/大招动画/状态变化打断整轮；进入战斗
    仍是首帧命中即生效。`check_combat()` 复用同一 `in_combat()`。
  - 头像识别：`BaseCombatTask._slot_char_memory` 按槽位记住上次成功识别的模板名（`load_chars` 更新、
    `seed_team_memory()` 可在主世界预读），战斗中识别失败时 `get_char_by_pos(..., fallback_name=)`
    按记忆恢复角色类；旧对象是有效角色仍优先沿用。实机劳伦战斗中 0.48~0.59 不再落成 BaseChar。
  - 切人超时/队伍暂失识别：`SWITCH_TIME_OUT=3.0s`，超时只记警告并进入 `Switch Retry Cooldown`
    （默认 2s）保持当前角色继续输出（`switch_next_char` 冷却期内补普攻），不再抛
    `NotInCombatException` 结束整轮；成功切人清空冷却。
  - 战斗回合本体抽到 `BaseCombatTask.run_combat_round(max_seconds=None)`（`AutoCombatTask` 与
    `OneDragonTask` 共用），带 `combat_round_should_stop()` 外部中止钩子（一条龙用它检测「战斗失败」页；
    命中后不再切奶妈/发战斗输入，交由失败页复苏流程）。
  - 新增配置键 `Combat Exit Frames`、`Switch Retry Cooldown` 同步进 `DEFAULT_COMBAT_CONFIG` 与
    `config_description`。
- **2026-12-19 晚实机取证与 2026-12-21 调整：力竭（exhausted）与数字角标**：
   - 数字角标模板拆为 `party_slot_badge_1..4`（1 号来自 `combat_party_exhausted.png`，2/3/4 来自
     `party_hud.png`；写入 `ok_templates/coco_annotations.json` 并导出到 `assets/templates/`）；
     `get_team_state` 优先用槽位专属数字角标模板（阈值 0.68）+ 最低置信度消歧识别当前位。
   - **2026-12-21 更新**：`tasks/combat/party_state.py` 的力竭红弧检测已从 `BaseCombatTask` 主链路摘除
     （全仓无运行时调用，仅保留历史模块与 `combat_party_exhausted.png` 夹具）；切人超时后的目标退避屏蔽
     与「角色已经力竭」toast OCR 屏蔽仍保留在 `BaseCombatTask`。
   - **2026-12-31 新口径（使用者拍板）**：阵亡/力竭判据 = **头像区域饱和度低（呈灰度）+ 外圈有红色弧**
     同时成立（`party_state.slot_is_downed`；旧 `slot_is_exhausted` 仅红弧几何、保留作历史回归）。
     头像灰度取槽位框中心内盘（半径 0.26·min(W,H)）剔除红弧后的 RGB 色度均值 <= 10 且无彩色像元
     （色度 <= 10、亮度 >= 35）占比 >= 0.60。实测：`combat_party_exhausted.png` / `combat_execute_prompt.png`
     的 1 号侦探只有红弧/红圈、头像彩色（mean_chroma≈27~31 / 无彩色≈0.09~0.11）→ **不算阵亡**（旧红弧判定的误报源），
     两帧的 4 号考狄莱（≈2.9~3.2 / 0.74~0.77）与 2026-12-31 新夹具 `combat_party_downed_1231.png` 的 3 号槽位
     （≈6.7 / 0.82）灰度 + 红弧 → 阵亡；全部负例彩色槽位 mean_chroma >= 11.7、无彩色 <= 0.36。
     `BaseCombatTask` 增加 `get_downed_slots()/is_char_downed()`（配置 `Party Downed Readout` 默认开）：
     `get_team_state` 选当前位时排除阵亡槽位（阵亡槽位同样没有数字角标，不再被误判成当前位）；切人投票、
     `switch_to_char`、`find_char`、处决让位、开局起手与切治疗都跳过阵亡槽位；切人失败屏蔽仍按原超时。
     回归：`tests/test_combat.py::ExhaustedTargetTest`（灰度+红弧正负样本、合成帧、当前位消歧、跳过阵亡目标）
     与 `tests/test_launcher_page.py`（新夹具真 OCR 无 UID + 真模板 `get_team_state` 当前位）。
- **2026-12-19 晚实机：处决提示读屏校准**（使用者 20:41 截图 `屏幕截图 2026-12-19 204145.png`）：
  - 新增 `tasks/combat/execute_prompt.py` 的 `execute_prompt_ring_present(frame, box)`；夹具
    `ok_templates/combat_execute_prompt.png`（左下 UID/延迟已涂黑）标注 `combat_execute_prompt`
    bbox `(929,604,29,29)`（F 键帽 + 内圈红白环），经 `generate_templates` 导出到 `assets/templates/`。
  - `BaseCombatTask.find_execute_prompt()/is_execute_prompt_visible()`（配置 `Execute Prompt Feature`，
    阈值复用 `Combat Feature Threshold`）整帧搜索：只走原匹配（`GameTaskBase.find_feature(...,
    robust_fallback=False)`，避免无目标帧每帧约 1s 的满屏多尺度兜底），命中后必须通过圆环校验
    （红环占比 >=10% 且白弧占比 >=3%）以排除普通 E/F 键帽（「F 开启历练」原匹配 0.606、行令 E 键帽
    0.638、开启兜底时「F 开启历练」会被 0.79 命中）。
  - 正样本：新夹具 1.0 + 两帧公测视频独立正样本 `combat_flash_fire_negative_n8_10606/10515.jpg`
    0.79/0.77；全部现有夹具只有这 3 帧命中，力竭/交互 F/E 键帽/战斗/脱战/主世界/菜单/闪光帧全不命中；
    1280x720 与 3x3 模糊帧仍命中。离线测试 `tests/test_combat.py::ExecutePromptTest` +
     `tests/test_launcher_page.py` 6 项。
  - **动作门控（2026-12-19 使用者要求「识别到处决提示才按 F / 取消 execute 盲发」；2026-12-26 优先主 C 处决）**：
    `DEFAULT_ASSUMED_ACTIONS = "skill,ultimate"`；`_assumed_actions()` 丢弃 `execute`（旧配置残留
    execute 也不盲发）；`action_available('execute')` 需 `_action_cooldown_elapsed('execute')` 且
    `is_execute_prompt_visible()` 为 True；`BaseChar.try_execute()` / `execute()` 在非主 C 且队内存在
    可切换的已知主 C 时不按 F，改为在 `perform()` / `combat_sleep()`（按 `EXECUTE_HANDOFF_POLL_INTERVAL=0.20s`
    节流）抛 `ExecuteHandoffException` 中断剩余填充动作（`finally` 释放长按 E/鼠标左键）并立即 `switch_to_char`
    切到主 C，由主 C 在 `perform()` 入口优先按 F 处决；若队内无主 C 或切主 C 失败被退避屏蔽，则由当前角色
    兜底按 F 避免浪费窗口。`Assumed Action Cooldown`（0.5s）同样约束处决避免提示持续时连按；配置描述/角色轴文档同步更新。
    离线测试更新 `BlindActionTest`（默认 E/Q 盲发、execute 默认 False、旧配置 execute 忽略、提示可见才按 F
    且冷却不连按、四角色轴无提示不发 F/有提示发一次 F）。
- **2026-12-26 视频取证：馨西亚二世空中 E 猫耳轮盘高亮区 QTE**（B 站 1080p 攻略 `BV1J4mXzHEhn` + `BV1N8C1zaEAP` 交叉验证）：
  - 新增 `tasks/combat/cynthia_dial.py`（极坐标 180 档/2° 采样，单帧 <1ms）；脱敏夹具
    `ok_templates/cynthia_dial_outside.jpg` / `cynthia_dial_inside.jpg` / `cynthia_dial_full.jpg`
    （已涂黑右上水印与左下延迟/UID 区），标注导出 `cynthia_dial_e_key`（`1920x1080`, `[1186,625,28,29]`）。
  - `BaseCombatTask.find_cynthia_dial_state()` 仅在小区域 `CYNTHIA_DIAL_KEY_SEARCH_RECT` 跑原匹配（禁多尺度兜底），
    再校验外框环 + 轨道黄弧 + 白金指针（`POINTER_LEAD_BINS=3`，约 6°/36ms 顺时针提前量）；
    `CynthiaII._perform_leaping_skill_qte()` 在指针进黄弧或满蓬松全环金光时直接 `send_action_key("skill")`
    （绕开 0.5s 盲发冷却，改由 `DIAL_POST_PRESS_COOLDOWN=0.65s` 防爆炸动画连按），等待期间走 `combat_sleep`
    不阻塞 30fps 红黄闪光与主 C 处决抢切，并保留合轴模式与 `mark_buff_with_verification`。
- **2026-12-27 灰姑娘 Q「先验后按」防读屏滞后误按（review med 修复，勿改回先按后验/补按 Q）**：
  - `BaseCombatTask.inspect_combat_hud(...)` / `get_hud_skill_ready` / `get_hud_ultimate_state` /
    `is_cinderella_quenched` / `has_player_shield` 新增 `fresh=True`（先 `_grab_flash_frame()` 抓新帧再判读，
    不复用 `task.frame` 旧缓存帧）；`hud_action_confirmed_used(action, initial_ult_state, frame=None)` 可按新帧确认。
  - `BaseChar._press_action` 改为先验后按：发键前刷新新帧再判 `action_available` 与发键前状态；发键后每轮
    先取新帧再确认。`AUTO_REPRESS_ACTIONS` 只含 `skill`：`skill` 读数仍就绪时每 `CONFIRM_PRESS_INTERVAL`（0.1s）
    补按；`ultimate` 每次调用最多发一次键、绝不自动补按（Q 常是开关型：灰姑娘一段进淬火/二段退淬火，
    读屏滞后时补按 = 提前退淬火/空开大），超时未确认返回 False，由下一次先验后按的调用重新决策；
    `click_ultimate(time_out, expected_states=(...))` 发键前额外复核 fresh 读屏状态必须命中期望值（防决策到
    发键之间状态跳变），不符直接不发键。
  - `Cinderella.do_perform` 起手与收尾 Q 都先 `fresh=True` 读 Q 三态：起手仅 `ready` 按一段 Q；收尾仅
    fresh 读屏仍为 `quenched` 才按二段 Q；`HUD Skill Readout` 开启但本帧无锚点（None）/读屏冷却中一律跳过
    Q 不盲按；`HUD Skill Readout=False` 的盲发口径仍每段 Q 只按一次。
  - 离线回归 `tests/test_combat.py::FlashRecoveryAndRetryTest`（`test_press_action_ultimate_quenched_transition_stops_immediately`
    改为单次发键、`test_press_action_ultimate_never_represses_during_hud_lag`、
    `test_press_action_ultimate_timeout_under_lag_returns_false_without_repress`、
    `HudStateAndInterruptTest.test_synthetic_e_cd_shield_and_cinderella_quenched_detection` 的 fresh 读帧）
    与 `tests/test_combat_chars.py`（`test_cinderella_hud_q_first_and_second_verified_before_press_under_lag` 等
    6 项 + 盲发口径轮转）；Q 三态读屏的实机延迟/阈值仍待实机验收。
- 实机校准顺序：确认 ACE 口径 → 截图定标战斗状态模板、队伍头像栏/当前角色高亮、技能 CD、
  切换槽（坐标用比例，1080p/2K 同一帧读数一致）→ 覆写 `BaseCombatTask` 读屏扩展点并注册角色
  → 写角色轴/自定义队伍包 → 最后在 GUI 启用。新页面/新判定先落 `ok_templates/` 夹具 + 回归。
- 角色轴要求：每个 `while` 必须有时间上限；用 `BaseChar` 的 `click_skill(time_out=...)`/
  `hold_skill(duration)`（长按 E 战技）/`click_ultimate()`/`try_execute()`/`execute()`（F 处决，均按处决提示门控）/
  `continues_normal_attack()`/`switch_next_char()` 等封装，不直接裸发按键；
  保底分支必须有故意失败测试（按键被吞、切换超时、阵亡、战斗检测失效）。
- 自定义队伍包目录 `configs/custom_teams/<A__B__C__D>/`（被 `.gitignore` 忽略，个人轴需自行备份）；
  文件名=类名、类继承 `BaseChar`、四个类名按字母序；保存后下一次战斗加载热重载，失败自动回滚。

## 日常流程

- 所有流程必须从主世界开始（主世界 HUD 特征全部命中）；结束前退回并再次确认主世界，
  不带着菜单/子页面交接。
- 第一版 `TodoDailyTask`：ESC → 待办事项 → 城中漫游页面 → 只点当前可见的「领取」，
  不点「前往/进行中」、不滚动列表、不切「历练/作战范式」页签；每次领取必须确认 OCR 的
  「领取」数量减少，点击无效就失败取证，禁止放宽口径凑成功。
- 2026-12-17/19 实机已跑通待办领取（含领取 1 项与空列表 0 项）；新页面继续先落 `ok_templates/` 夹具 + 回归
  （入库前涂掉 UID/昵称），再接流程。
- **2026-12-27 回主世界 ESC 重试（15:31 实机）**：20ms 短按 ESC 被游戏吞掉，第二次按完画面仍停在
  ESC 主菜单（失败取证截图可证），旧实现 `_return_to_main_world` 只按 2 次就报「主世界 HUD 未命中」。
  现在 `RETURN_ESC_MAX_ATTEMPTS=4`、`RETURN_ESC_HOLD_SEC=0.07`（`send_key("esc", down_time=0.07)`），
  每次按前 `_ensure_foreground()`、按完等 1.5s 取新帧复核（`_wait_main_world(..., stop_on_esc_menu=True)`）；
  失败文案是「连续 4 次 ESC 后仍停留在 ESC 菜单（主世界 HUD 未命中）」。离线 `tests/test_daily.py`。
- `StaminaTask`（清体力/开启历练副本）：主世界 → ESC → 待办事项 → 历练页签 → 日常筹备 →
  实战锻炼「前往」→（地图页「快速移动」或直接传送）→ 走到沙漏边缘出现「开启历练」提示 →
  按 F → 「实战锻炼」详情页 → 「进入历练」→ 确认副本内 HUD（「击败所有敌人」）。
  只负责「开启副本」：进入副本后任务即结束；战斗/回沙漏领奖/回主世界由 `OneDragonTask` 接管。
  走位用小步长（`Approach Step Seconds` / `Max Approach Steps`），提示没出现就原路后退找回，
  仍找不到就截图 + 全量 OCR 失败取证；不许凭坐标盲点。
- 历练通关领奖（`tasks/training_claim.py` 的 `TrainingClaimFlowMixin` + 纯逻辑 `tasks/training_rules.py`，
  2026-12-20 使用者 4 张实机截图取证）：战斗结束回到主世界后，先看当前视角有没有「F 领取奖励」；
  没有就原地按 `Claim Scan Turn Pixels`（默认 260，实机灵敏度待校准）转镜头、最多 `Claim Scan Max Turns`（36）
  步，找沙漏上方 `training_claim_marker` 书页徽记（源图 `training_claim_world.png` bbox (934,290,39,27)）
  或画面中央「Nm」距离文字（6m/3m）→ 把徽记对到画面中间 → W 小步靠近（`Approach Step Seconds`/`Max Approach Steps`，
  走过头再 S 小步）直到出现「F 领取奖励」；只看到「F 开启历练」= 本轮未通关，失败取证；
  转满一圈/定位超时（`Claim Locate Timeout`，默认 120s；2026-12-29 由 60s 上调）仍无提示也失败取证 → 按 F → 弹窗 OCR 必须同时命中「可消耗精力」「请确认是否领取」
  「放弃奖励」、底部「领取奖励」、两档选项（x1 30 / x2 60）与右上精力（120/240）→ 按
  `Claim Reward Multiplier`（默认 1=30，2=60）用蓝底占比 `option_highlight_scores`（选中 0.925/未选中 0.003，
  阈值 0.30+领先 0.20）核对选中档位，选错先点目标档位后复核，判不出/复核失败直接失败、绝不点确认 →
  精力 < 消耗时失败不点 → 点「领取奖励」前写 ActionJournal（module_id=stamina, action_id=claim_training_reward）
  → 等「历练成功」+「退出历练」结算页并核对「消耗：N」= 所选档位消耗且领奖前精力足够才 confirm，
  否则 mark_uncertain + 失败取证，不重复点击 → 点「退出历练」并确认回主世界（`Claim Exit Timeout` 30s）；
  **不点「放弃奖励」/「再来一次」**（未授权/未取证）。副本内 `_update_dungeon_progress()` 只读 OCR
  「击败所有敌人：N/10」与倒计时（02:27.35→秒）写日志/进入失败取证。
  离线测试 `tests/test_training_claim.py`（规则/流程/账本/失败分支）+ `tests/test_launcher_page.py` 识别回归。
  **实机验收进展**：相对鼠标位移转镜头/步长、弹窗/选中态 OCR、x1 30 与 x2 60（双倍角标回执）领奖均已实机通过（见 2026-12-26 / 2026-12-29 节）。
- **2026-12-27 沙漏白光校验 + 转身找回（14:38/14:55 实机两次 `training_claim_prompt_not_found` 复盘）**：
  ① 书页徽记模板 0.912 会命中背景/任务同类书页图标（14:38 帧图标正下方**没有白光、没有距离**，
  角色被带去 NPC 堆）；现在模板命中必须同时在徽记正下方找到沙漏白色光晕（HSV 亮白低饱和 V≥235/S≤45、
  宽高比≥1.6、面积≥0.0008·屏、宽≥0.05·屏的横向亮斑）才采信，否则忽略并继续找；白光实测
  6m 5280px(217×110) / 8m 6993px(260×116) / 3m 25000px(551×199)，**越近越大**。
  ② 徽记升出视锥/模板没命中时，先用白光框（`source=glow`）对准与前推；贴近后不靠 overhead
  （y≤0.25 屏高在 9m 外也成立）判断「已到脚下」，改看白光面积增长（`CLAIM_GLOW_GROWTH_RATIO=0.03`，
  连续 3 步不涨算停滞）；overhead 阶段恢复不再跳跃（14:55 实机跳跃把角色甩到 8m 外）。
  ③ 走路中交互提示、有效徽记、白光全都没有 = 疑似走过/沙漏在背后 → 反向转半圈（`max_scan_turns//2=18`
  步，`_turn_around_look_back`，最多 `CLAIM_MAX_TURN_AROUNDS=2` 次）找回，不再盲推/盲跳；
  最终仍只认「F 领取奖励」OCR 才按 F。离线夹具用实机参考图 `training_claim_world/prompt.png` +
  擦掉白光的负例帧，`tests/test_training_claim.py` 覆盖（44 项）。**实机复测待做**。
- **2026-12-27 17:48 第 3 轮 `training_claim_prompt_not_found` 复盘 + 修复（19m 距离字与白光粘连）**：
  失败帧 `ok_templates/training_claim_far19m.png` 里 19m 书页徽记（模板 0.925 @ (624,424,39,27)）是**真沙漏**：
  下方「19m」（onnxocr 框 (616,455)-(665,480)）+ 沙漏白光 + 向上星芒细条连成 103×68 / 2529px / 宽高比 1.51 的
  单连通域，过不了 `CLAIM_GLOW_MIN_ASPECT=1.6`，被日志误报成「正下方没有沙漏白光（疑似背景/任务同类图标）」；
  随后兜底改追画面中下方 7497px 石台受光面（283×80 / 3.54），对准 err +160~+275px 收不进 ±75px，原地转向 53 步、
  行走 0 步，2 轮恢复额度耗尽。旁证：同日第 1 轮 17:43:24/25 同一沙漏也报「没有沙漏白光」，17:43:27 13m 时
  `glow=2454px` 又被采信并走过去领奖成功。修复（`tasks/training_claim.py`）：`_find_claim_glow` 第一遍照旧，
  找不到且徽记下方读得到距离文字时按文字底边切掉上方像素重找（该帧切后 103×43 / 2227px / 2.40）；
  `_claim_candidate_consistent` 读到距离文字时改为「白光上沿 ≥ 文字底边 − 0.4% 屏高」（旧固定 3% 屏高 + 0.5%
  两条在 19m 必红：实测徽记底 451 / 文字底 480 / 切后白光上沿 480），只有读不到距离文字时才保留 3% 屏高挡压在
  徽记底边上的白墙。回归：`tests/test_training_claim.py` 新增 2 项用真实失败帧（`_find_claim_glow` 切齐结果 +
  `_read_claim_world_info(acquire=True)` 采信 source=template/dist=19m），全套 51 项通过；`test_one_dragon*`、
  `test_stamina` 通过。**另见 19:36 实机第 4 轮**：远距模板未命中（只命中墙上同类图标）但白光可见 → 已加
  `_find_claim_far_glow`（area 1500–5000 / width 90–230 / aspect 1.6–3.0 / y 0.20–0.45 + 两帧一致）作为
  `source=glow_far`；本次 17:48 粘连修复未改该分支。**实机复测待做**（`tests/test_launcher_page.py` 超时未跑完）。
  **2026-12-27 晚补（中线容差位置自适应）**：19:36 帧放大复核——(1490,286) 徽记浮在墙面前、右上带白色小字
  （疑似距离数字），光旋上方无第二枚徽记，真伪存疑（far-glow 注释判「假书页图标」，未定论）；两种解读下放宽都
  安全：假图标没有正下方白光走不到中线规则，17:48 白桌类假斑仍被顶距/距离文字门拦住。`_claim_candidate_consistent`
  的中线一致性容差改位置自适应 `_claim_acquire_x_tolerance`：屏心 ±CLAIM_ACQUIRE_X_RATIO 线性放宽到屏缘
  ±CLAIM_ACQUIRE_X_RATIO_EDGE=0.11（t=|2·mcx/w−1|；19:36 帧徽记 0.786w、白光偏 +141px 被固定 ±6% 误杀
  template+glow 全齐的真候选，而 glow_far 形状窗 area≤5000 兜不住 6m+ 白光 5280px+ 的配对候选），拒绝日志带
  命中位置（如 >±8.9% 屏宽@0.79w）。`tests/test_training_claim.py` 新增 3 项（屏心基线不变 / 19:36 几何采信 /
  屏缘封顶）共 54 项通过，`test_one_dragon`/`test_stamina` 58 项通过；实机复测仍待做。
- **2026-12-28 两次 `training_claim_prompt_not_found`（13:22 第 3 轮 / 14:25 第 1 轮）复盘 + A 最小收口**：
  两次回主世界后第 2 步都被 `source=glow_far` 白斑（4863px / 2414px）骗成 `acquired=True`，随后追着主城任务
  「十万个为什么 / 观察桌案上的笔记」的白书页图标（与 `training_claim_marker` 是同一张模板，14:25 模板 0.975
  @ (687,419) 中心 (706,432)、18m；13:22 0.958 @ (1048,458)、17m）来回对准到 60s 超时；14:25 报的
  `glow=3009px` 是 (957,658) 的 351×33 地面受光白条，偏徽记中线 251px（容差约 140px），13:22 终帧 0 个合格
  白斑。修复（`tasks/training_claim.py`）：① `glow_far` 必须两帧一致 + 白斑正上方 0~30% 屏高 / ±18% 屏宽内
  有书页模板锚点（低阈值 0.45 "差一点命中"；19:36 实机偏 7.3%w、上方 27px 通过），纯白斑不再置 `acquired`；
  ② 追踪阶段复用 `_claim_candidate_consistent`，模板命中但白光/一致性不过时不再退独立白光或自由距离文字；
  ③ 追踪阶段 `acquire_invalid` 清 `acquired` 回整圈扫描；④ 失败文案记录本次实际获取来源（`last_acquire_source`）。
  实机失败帧夹具 `ok_templates/training_claim_false_1425.png` / `training_claim_false_1322.png`；
  `tests/test_training_claim.py` 59 项（新增 6 项）、全量 1701 项通过，`check_hygiene`/ruff 通过；**实机复测待做**。
  **二次复盘与修正（12-28 21:30，离线代码评审后修订，仍未实机复跑）**：真像素+真 OCR 回放发现上一版有两处偏差——
  ① 13:22 终帧 `(1048,458)`（模板 0.958，正下方真实 OCR「17m」@ (1042,492,47,20)、左侧任务追踪 308m）下方 10px
  其实有 `92x47 / 1565px / 宽高比 1.96` 横向亮斑，只是差 93px 面积 / 4px 宽没过旧硬下限（1658px / 96px）被漏掉；
  ② 上一版 `acquire_invalid` 在模板一致性不过时一票否决独立白光，且清 `acquired` 时把 `scan_turns`/`degrade_mode`/
  `degrade_turns` 全清零，主城假书页密集时可能循环重置扫描预算直到超时。修正（`tasks/training_claim.py`、
  `tasks/training_flow.py`、`tasks/one_dragon.py`）：
  - 新增 `_find_claim_glow_for_marker`：仅在模板分 ≥0.85 + 局部 OCR 读到 `Nm` 距离文字 + 白光上沿在文字底边下方
    0~1.5% 屏高内时，放宽白光面积/宽度下限到 `CLAIM_LABEL_GLOW_MIN_AREA_RATIO=0.00058`（~1204px）/
    `0.042`（~81px），长宽比与横向中线一致性校验不变；
  - 追踪阶段模板不过不再截断独立白光 `source=glow`（独立白光新增 `CLAIM_GLOW_MAX_ASPECT=3.0` 上限，挡地面长条），
    只有既无 template 又无独立白光时才置 `acquire_invalid=True`；
  - 清 `acquired` 需连续 `CLAIM_INVALID_CONFIRM_FRAMES=2` 帧且总次数上限 `CLAIM_MAX_ACQUIRE_RESETS=3`；重置时
    不清 `scan_turns`/`degrade_mode`/`degrade_turns`，并修正 `last_diag`；底部 `state=none` 分支在 `degrade_mode`
    下按 `degrade_turns` 继续有界推进；
  - `glow_far` 锚点横向容差从 ±18% 收窄到 `CLAIM_FAR_ANCHOR_X_RATIO=0.12`（±12% 屏宽），两帧确认增加锚点中心
    一致性（≤2% 屏宽/高）；注意 19:36 帧本身是失败帧，其右缘图标 `(1490,286)` 几何不再作为唯一正例基准；
  - 进度缓存误导修正：增强历练 `_wait_training_dungeon_finished` 与一条龙 `_wait_dungeon_finished` 判
    `_is_main_world()` 为 True 时补调一次 `_update_dungeon_progress()`，回城日志与失败文案统一写「最后读到的副本进度」
    （此前 13:22 报的 `7/10 02:03` 是 32 秒前、`14:25` 的 `8/10 01:24` 是 47 秒前的旧缓存，画面确已回主城）；
  - 测试改用真实 OCR 框坐标（`17m @ (1042,492,47,20)`、`18m @ (686,453,42,21)`），补完整 `_locate_claim_prompt`
    多帧闭环用例（单帧无效不重置 / 连续 2 帧重置一次 / 反复失效最多重置 3 次并有界退出）与锚点收窄/两帧一致性用例；
    实机组件级回放（真 `FeatureSet` + 真 `onnxocr`）确认 13:22 原图 `acquire=True` 采信 `template/dist=17m/area=1565px`、
    14:25 原图继续拒绝；`tests/test_training_claim.py` 68 项、`test_one_dragon` 29 项、全量 `unittest discover` 1708 项
    通过，`check_hygiene`（含 `--history`）与改动文件 `ruff check` 通过（全仓 `ruff check .` 另有非本任务临时文件
    `tests/_tmp_combat_probe.py` 报 E401/E702/W292，未动）。**未实机复跑**：需提权 GameAuto 跑白银之城一条龙确认
    13:22 类远距沙漏能否一路走到「F 领取奖励」。另外把误留在 `tasks/`、`tests/` 下的 `.bak` 副本移入
    `.temp/backup_20261228/`。
- **2026-12-30 11:05 / 11:25 两次 `training_claim_prompt_not_found`（待实机验证的假设）**：
  截图文件存在，但未取得可用画面内容与对应时段识别日志，不能确认具体画面；按使用者描述「角色虚化挡住白光」
  假设：书页徽记模板命中并已对准，但正下方白光被半透明角色压暗/过小，被判「没有沙漏白光」后当背景图标转走。
  `_read_claim_world_info(acquire=True)` 现在会收集这类「模板命中但白光未识别」候选并返回最靠近屏心的
  `blocked_marker`；`_locate_claim_prompt` 获取阶段在未进入降级时先对准它（`_compute_align_dx` /
  `_turn_camera_step`，最多 6 次），对准后前推 `CLAIM_BLOCKED_PROBE_STEPS=2` 步再重新识别，每轮定位最多
  `CLAIM_BLOCKED_PROBE_MAX=2` 次（共 ≤4 步 W，假书页图标不会无限带偏）；仍然只认「模板+白光」一致候选或
  「F 领取奖励」提示，不盲按 F/不点击。回归 `tests/test_training_claim.py` 新增 4 项（`blocked_marker`
  返回、对准后试走 2 步恢复获取、偏屏先对准再试走、假图标试探有界）。**实机复测待做**。
- **2026-12-30 11:50 / 12:01 两轮（GameAuto 提权自动批次）`training_claim_prompt_not_found` 帧复盘（未改代码）**：
  11:50:52 由 GameAuto 控制面启动（`SilverPalaceLauncher` → `LauncherTask` → 一条龙），第 1 轮 11:57:00
  x2 领奖成功（125→65 精力），第 2 轮 11:59:49 回主世界后定位失败（12:00:28）；批次统一重试 12:01–12:07
  第 1 轮（场景精力 66/240）同样失败。**12:00:27 失败帧**（截图随 20:55 清空事故丢失，据当场人工核对）：
  真沙漏「书页徽记 ≈(1140,365) + `13m` + 白光旋涡」清晰在屏中偏右，而脚本最后定位停在
  `src=glow pos=(797,292)`（`glow=10209px`，画面中部白斑，疑似雪山/云/光带）——11:59:57 起 template
  失配后落到追踪期独立白光 `_find_claim_glow(marker_box=None)`（全画面最大亮斑），在雪白场景选错目标、
  对准跑偏；**12:07:06 失败帧**则是露台栏杆前、视野内无沙漏标记。待验证方向：追踪期 `source=glow`
  回落需要更严的位置约束（以上一次徽记/距离文字为锚），本轮未改代码。
- `OneDragonTask`（一条龙，`tasks/one_dragon.py`，2026-12-18；2026-12-19 追加城市地产与侦探行令；
  2026-12-20 追加通关后回沙漏领奖与启动时商城月度检测）：复用 `MallFlowMixin` / `EstateFlowMixin` /
  `TodoDailyFlowMixin` / `StaminaFlowMixin` / `TrainingClaimFlowMixin` / `MailClaimMixin` /
  `DetectivePassFlowMixin` 与 `BaseCombatTask`（继承链决定 MRO，勿再复制按钮序列）。`run()` 顺序：
  确认主世界 → `seed_team_memory()` 记一次队伍头像 → **商城月度检测（`Run Mall Monthly`，默认开：
  `_run_mall_monthly_once()`，`configs/mall-monthly-state.json` 当月已购只跳过，否则买满审视弹/解谜弹并
  写月份；失败不写，下次一条龙重试）** → 待办领取 → 邮箱领取（`Claim Mail`）→
  城市地产收益（`Run Estate`）→ `Max Dungeon Runs` 轮「进本 → 驱动 `run_combat_round()`
  自动战斗 → 等回主世界 → `_claim_training_reward()` 回沙漏领奖并「退出历练」」→
  侦探行令收取（`Run Detective Pass`）→ 收尾确认主世界。收尾摘要写「历练副本 N 轮（领奖 N 次，
  共消耗精力 X）」，有复苏时追加「战斗失败复苏 M 次未领奖」；`Max Dungeon Runs` 配置说明已更正为
  「进本不扣精力，通关回沙漏领奖才扣 30/60」。
  ok-script 的 onetime 任务运行期间不调度
  trigger，战斗回合**必须**在任务内自己驱动（`BaseCombatTask.run_combat_round` 与 `AutoCombatTask` 共用）。
  2026-12-20 使用者确认「复苏」不消耗任何道具并授权直接点击：`_wait_dungeon_finished` 识别到失败页
  （`Failure Page Text` + 标题下方的 `Revive Button Text`）后点击「复苏」，等 `Revive Return Timeout`
  （默认 10s）回主世界，本轮跳过领奖、不写 ActionJournal；标题在但按钮找不到/点后超时仍截图 + 全量 OCR
  如实失败、不盲点。`combat_round_should_stop()` 命中失败页后 `run_combat_round` 不再切奶妈/发战斗输入。
  副本结束以「回到主世界」为准；通关后的「领取奖励」弹窗与「历练成功」结算页由
  `TrainingClaimFlowMixin` 处理（2026-12-20 截图取证）——回主世界后必须回沙漏领奖才扣精力，
  不点「再来一次」；`_wait_dungeon_finished` 每轮调用 `_update_dungeon_progress()` 只读进度/倒计时，
  失败/超时取证附带「击败所有敌人 N/10，倒计时 MM:SS」。
  离线单测 `tests/test_one_dragon.py`。**2026-12-19 提权实机复测**：冷启动轮（`AutoStartGameTask` →
  `LauncherTask` → 待办/邮箱/进本/自动战斗/回主世界/侦探行令纪事页一键收取升级 8→9）通过；
  主世界起第二轮 351s 全链完成，日志「一条龙完成：待办领取 0 项；邮箱领取完成；历练副本 1 轮；
  侦探行令 纪事无可收/行录已收」（行录「一键收取」→「已获得」浮层 → 点空白关闭 → ESC 回主世界）。
  冷启动轮暴露并修掉两处：`AutoStartGameTask` 委派 `LauncherTask.run()` 被输入守卫误判 stopped；
  更新弹窗提示首次点击被淡入动画吞掉（现已 settle+重试，见上文启动器免坑）。
- 城市地产收益（`tasks/estate.py` 的 `EstateFlowMixin` + `EstateDailyTask`，2026-12-19 提权实机）：
  主世界 ESC → ESC 菜单「地产」入口（OCR 文案「地产」，模板 `estate_menu_entry` 兜底）→ 城市地产页
  （锚点模板 `estate_title`/`estate_milestone`/`estate_plan` 或同文案 OCR 全部命中）→ 读 `EstateView`
  （右上两栏余额、收益面板两栏金额/速率、右上标签三态「已上限/当前可领取/MM:SS后可领取收益」、
  里程碑预览与红点/金带就绪判据）→ `estate_rules` 判定：可领取时点标签中心，点前写 ActionJournal，
  点后重新取帧按 `verified_income` 核对（金额清零、余额增量=预览、速率/里程碑不变、进入正冷却），
  通过才 confirm；冷却中跳过；里程碑就绪只记录并跳过、不点击（就绪态/回执未实机取证）；
  读数缺失/冲突保存截图 + 全量 OCR 后如实失败；ESC 逐级退回（最多 4 次）确认主世界。金额读屏用
  「全屏 OCR + 灰度 3x + 彩色 2x」三源投票（实机 2026-12-19：领取后零值只有灰度 3x 稳定，且灰度曾把
  「67」误读成「64」；非零必须多数票、零值单源可采信，冲突返回 None 重取帧），回执轮询未通过只继续
  取新帧、绝不重复点击；`Allow Single Column Extra` 实机流程默认开（跨过 1 个速率 tick 允许单栏
  恰好多 1，其余仍严格）；里程碑就绪只记录并跳过、不点击。2026-12-19 实机：EstateDailyTask
  领取 +311 与预览一致、冷却 297s；冷却中 14/0、186s 跳过；一条龙 19:10:39–19:15:42（303s）全链
  跑通「待办 0 → 邮箱 → 城市地产 +63（34458→34521，预览 63，冷却 299s）→ 副本 1 轮 →
  侦探行令纪事/行录均收 → 主世界」。夹具 `ok_templates/estate_ready.png`（已达上限）、
  `estate_collectible.png`（当前可领取）、`estate_cooldown.png`（04:04 冷却），模板
  `estate_title`/`estate_plan`/`estate_milestone`/`estate_menu_entry`。离线测试
  `tests/test_estate.py` + `tests/test_launcher_page.py`。
- 侦探行令收取（`tasks/detective_pass.py` 的 `DetectivePassFlowMixin` + `DetectivePassDailyTask`，
  2026-12-19 使用者截图取证；判定在 `tasks/pass_rules.py`）：ESC → 点 ESC 菜单「侦探行令」→
  确认页面（「侦探行令」标题 + 「一键收取」或常驻锚点「真理的信标」）→ 顶部中间页签「纪事」→「一键收取」→ 点回「行录」→
  「一键收取」→ ESC 回主世界。顶部页签没有文字，**只能靠选中项的金环**判定：三个页签中心在
  1919x1079 上是 `奖章(行录) 0.4161`、`书页星(纪事) 0.4630`、`纸笔 0.5120`，`y=0.0589`；
  金环占比实测选中 0.2194/0.2296、未选中 0.0000/0.0145，阈值 `Pass Tab Gold Threshold` 0.08 +
  领先第二名 0.05，判不出就重试/失败取证，**不许改小阈值凑成功**。「纪事」页再用
  当日记事/本周纪事/本期纪事交叉确认；金环说行录却识别到子页签=证据冲突，直接停。
  2026-12-19 15:26 实机：纪事页「一键收取」后奖励升级动画、可收项变「已领取」、底部
  「一键收取」按钮消失但页面仍在侦探行令——`_is_pass_page` 判据是标题「侦探行令」+
  （「一键收取」或常驻锚点「真理的信标」，包含匹配、只读、绝不点它）；收取成功回执
  除确认框/结果提示/「已获得」浮层外，也认「一键收取按钮消失且标题仍在」；「已领取」是
  任务状态标签（点前可能已存在），不进 `PASS_NOTICE_TEXTS`。每次「一键收取」走 `ActionJournal`
  （`module_id=detective_pass`）。排最后是因为「当日记事」的
  任务项（登录/消耗精力/盘币/施放技能）要前面的日常做完才可领；先领纪事拿经验升等级，再领行录的
  等级奖励。夹具 `ok_templates/pass_tabs_chron.png` / `pass_tabs_track.png`（只含顶部页签条），
  离线单测 `tests/test_pass.py`。
- 邮箱领取（`tasks/mail.py`，`TodoDailyTask` 默认带上）：ESC → 邮件图标 →「领取全部」→ ESC 回主世界；
  比例/重试/强校验口径见文件 docstring。2026-12-17 实机：点「领取全部」弹「已获得」奖励浮层
  （底部「点击空白区域关闭」，`ok_templates/daily_mail_reward.png`）盖住邮件页——识别到「已获得」
  记 `reward` 并由 `_close_reward_overlay()` 点底部提示处（或比例空白点）关掉再验邮件页；
  已领完再点不弹浮层，按默认口径继续（识别不到确认框/提示只记日志）。
- 商城月度采购（`tasks/mall.py` 的 `MallFlowMixin` + 隐藏调试壳 `MallMonthlyTask`，2026-12-20 使用者 7 张
  截图取证；限购每月 1 号刷新；2026-12-20 晚按使用者要求并入一条龙启动检测
  `Run Mall Monthly`，默认开）：主世界 ESC → ESC 菜单「商城」
  → 商城页左侧「思绪兑换」→ 确认在「思维砂砾」页。页签判定**只看两页独有物品**
  （`tasks/mall_rules.py` 的 `GRAVEL_UNIQUE_ITEMS` / `SHARDS_UNIQUE_ITEMS`：每页独有物品命中 ≥2
  且另一页 0 命中才采信；共享的审视弹/解谜弹/演绎弹不参与；冲突或未知不点击并失败取证）；当前在
  思维碎片页才点顶部「思维砂砾」页签（最多点 2 次，点后重新按独有物品复核），已在思维砂砾页不点。
  只买「审视弹」「解谜弹」：点商品卡片 → 道具详情必须读出 商品名/兑换数量/限购 X/Y/滑条最大值/
  消耗/右上余额/取消/确认；买满目标取「限购:X/Y」的剩余 X，且必须等于滑条右端最大值，读不清或
  不一致不猜数量；用模板 `mall_quantity_plus` 定位加号（源图 `mall_puzzle_dialog.png` bbox
  (1268,621,40,40)，圆钮圆心约 (1288,641)）点一次重新取帧核对数量 +1，上限 10 次；余额 < 消耗
  不购买；点「确认」前写 ActionJournal（`module_id=mall_monthly`，`action_id=buy_audit` /
  `buy_puzzle`）→ 等「已获得」浮层（必须同时命中「已获得」「点击空白区域关闭」，且中间数量=
  购买数量）→ confirm → 点底部提示关闭浮层；没浮层/数量不符/异常都 mark_uncertain 保留 pending
  并失败、不重复点击；剩余可买为 0 时点「取消」关闭、不写账本；两件完成后 ESC 最多 4 次退回并
  确认主世界。**别的商品不买**（不点演绎弹/《万物研究》/书签/原液，不切其它页签/左栏入口，
  不点减号/双箭头）。夹具 `ok_templates/mall_esc_menu.png` / `mall_home.png` /
  `mall_thought_shards.png` / `mall_thought_gravel.png` / `mall_audit_dialog.png` /
  `mall_puzzle_dialog.png` / `mall_reward_audit.png`（左下 UID/延迟已涂黑，ESC 菜单另涂头像/
  昵称），模板 `mall_quantity_plus`（自匹配 1.000、审视弹弹窗 0.980、所有负例 ≤0.327）；离线
  单测 `tests/test_mall.py`（37 项）+ `tests/test_launcher_page.py` 的 mall 6 项识别回归。
  **一条龙启动检测执行（2026-12-20 晚）**：`OneDragonTask` 继承 `MallFlowMixin`，配置页最前
  `Run Mall Monthly`（默认 True），`run()` 确认主世界/`_seed_team_memory` 后最先调用
  `MallFlowMixin._run_mall_monthly_once()`：`current_month_key()` 与状态文件
  `configs/mall-monthly-state.json`（gitignore；`purchased_month`）相同则只打日志跳过（不打开商城/
  不点击），否则 `_purchase_monthly_mall()` 成功后 `_record_mall_month(month)`（失败/异常不写，
  下次一条龙重试；整条一条龙入口仍有 `_assert_claim_journal_clear` pending 门控）。关闭
  `Run Mall Monthly` 则不做商城步骤。`MallMonthlyTask` 退为 `visible=False` 调试壳（单独手跑无条件
  走流程、不读写月度状态），不再在任务页/`trigger_tasks` 暴露。同月强制重跑需人工删状态文件；
  状态缺失/损坏按未采购处理。
  **实机尚未验收**：提权实机全流程、加号模板实机命中、动态数量/余额 OCR、剩余为 0/已售罄/重跑
  状态（0 分支只按 5/5 截图的「限购:X/Y」语义实现为取消不买）与不同分辨率/UI 缩放。
- 只读巡检（`tasks/inspection.py` 的 `ScreenReadTask` / `DailyInspectionTask`）不点击，但也必须先
  `_attach_game()` + 前台取帧再 OCR（2026-12-17 实机：新进程里设备没绑窗口时 `next_frame()` 返回
  None），非管理员 `TaskDisabledException` 诚实失败。
- 多个 `TaskTestCase` 类不能同进程连跑：ok.test 的 `init_ok` 只在模块全局 ok 为空时初始化、
  `destroy_ok` 只 quit 不复位它，所以新的实机帧识别回归直接加进 `tests/test_launcher_page.py`
  的 `LauncherHomePageTest`（单类），不要另建第二个 `TaskTestCase` 子类。

## 界面状态判定

- 「已进入游戏」判定：主世界 HUD 特征默认 `main_world_key_h,main_world_key_alt,main_world_key_tab`
  （来自 `ok_templates/main_world.png`）必须**同时命中**（阈值默认 0.70）；`Main World Features` 留空时
  任务只保证客户端进程启动并点过标题页，日志必须明确写「跳过主世界确认」。
  禁止用「进程起来就算成功」冒充「进入主世界」。
- 主世界 HUD 特征必须**同时命中**（阈值默认 0.70），模板紧裁到元素本体、
  不把场景背景裁进去（ok-hna 2026-12-11 #754：旧模板 0.61 < 0.70，已在主世界却判「未确认」）。
  **2026-12-20**：`main_world_key_tab` 收紧为 Tab 文字本体（`main_world.png` bbox (1835,1032,28,16)，
  导出 `main_world_key_tab_1919x1079_1835_1032.png`）；旧 47x27 连半透明键帽底色一起裁，在
  `training_claim_prompt.png`（主世界 +「F 领取奖励」提示、背景是角色深色腿部）只得 0.689 < 0.70。
  新模板三帧独立主世界截图都 >=0.99，其余处理期/菜单/弹窗页最高 0.61；不回退旧框、不改小阈值。
  **2026-12-21**：`main_world_key_h` / `main_world_key_alt` 同类收紧——旧模板把 12-15 截图当时的
  场景背景（H 周围黄绿树叶、Alt 左侧/底部蓝天）一起裁进去，当天实机主世界恰在白墙前，
  H 只有 0.637 < 0.70（alt 0.879 勉强过），三特征 all() 判据 300s 超时、一条龙被连坐停掉。
  重切为元素本体：`main_world_key_h` bbox (326,44,22,23)（去边 4px，实拍 0.999）、
  `main_world_key_alt` bbox (1814,94,50,23)（去边 3px，实拍 1.000）；`tab` 不动。
  同批收窄 `tasks/privacy.py` 的 `MASK_REGIONS_1080P`：原先左侧整块 (0,0,824,336) 与右上整条
  (1430,0,1920,117) 把主世界 HUD 的 H/Alt 键位也涂黑了，失败取证截图看不出 HUD 状态（识别/OCR
  用未遮罩原帧不受影响，但取证被自己遮住）。现只遮真实身份区：左下 UID 条 (0,995,530,1080)
  + 左上头像/昵称框 (385,52,655,340)（取 esc_menu_mail/mall_esc_menu 夹具涂黑框并集）。
- 禁止用 UID 水印、账号信息、构建号做状态判定；过场剧情/菜单/加载页不算进入主世界。
- 判定失败必须保存截图 + 全量 OCR 后报错，不允许放宽口径凑成功。
- 任务页（ok-script 3.0.13 TasksPage）展示元数据统一收在 `tasks/task_ui.py`：每个注册任务都必须有
  图标（`assets/icons/*.svg` 自绘或 ok-script 内置图标名）、`group_name`（日常/月度/只读巡检/骨架）与一行
  能放下的短 `description`（≤16 个汉字，详细说明留在 `config_description`/docstring/README），别让
  框架退回用任务名首字当占位图标。分类配色/页签图标在 `config.py` 的 `task_category_colors` /
  `task_category_icons`；`tests/test_task_ui.py` 锁定这些约束。
- 任务页可见项（`tasks/ui_config.py` 主从整理后）：
  - 手动区（4 项 `visible=True`）：`一条龙`（6 项中文布尔开关：`商城月度采购` / `待办事项` / `邮箱领取` /
    `城市地产收益` / `历练清体力` / `侦探行令` + 2 项默认空多选列表：`实验性日常项目` / `实验性活动项目`）、
    `历练清体力`（`StaminaTask`，独立承载分类/副本/倍率/场次/预算/队列与续战配置，一条龙运行时自动读取；
    单跑仅开本）、`启动游戏`（`LauncherTask`，4 项中文配置）、`皇家骑术竞技赛`（`RoyalRaceFlowTask`，
    无入口导航需手动到赛前页，默认开关关）。
  - 触发区（3 项 `visible=True`，默认 `_enabled=False`）：`自动战斗`（`AutoCombatTask`，5 项中文配置）、
    `自动推进剧情`（`QuestFlowTask`，3 项中文配置，未实机验证）、`自动收集线索`（`CluesFlowTask`，3 项中文配置，未实机验证）。
  - 隐藏任务（24 项 `visible=False`）：`AutoStartGameTask` 预钩子（仍由 `enable_after_start` 自动运行）、
    5 个已验证子流程调试壳（`TodoDailyTask`/`MailDailyTask`/`EstateDailyTask`/`DetectivePassDailyTask`/`MallMonthlyTask`）、
    2 个只读巡检工具（`ScreenReadTask`/`DailyInspectionTask`）、7 个骨架任务（`flow_modules*.py`）、
    9 个 2026-12-21 新增流程壳（`StagePlanDailyTask`/`DispatchDailyTask`/`ActiveBoostDailyTask`/`SignInTask`/
    `RoamGiftTask`/`EntryFlowTask`/`CoffeeWorkshopFlowTask`/`ScarletGambitFlowTask`/`HilbertHotelFlowTask`，
    其中活动壳的配置由一条龙主从读取）。
  - `tests/test_task_ui.py` 与 `tests/test_ui_config.py` 锁定可见项与中文配置契约，不要为了显眼把调试壳/工具/骨架改回可见。

## 素材与隐私

- 截图、OCR 文本、日志可能含 UID/昵称/充值等个人信息：`logs/`、`screenshots/`、`cache/`
  全部不提交（见 `.gitignore`）。
- **离线单测不得把截图落到真实 `screenshots/`**：ok-script 测试脚手架 `ok.test.init_ok()` 强制
  `config['debug']=True`，而上游 `ok/core/screenshot.py::_cleanup_folders` 在「debug 且配置了
  `screenshots_folder`」时会整目录清空该文件夹（2026-12-27 实机取证图就是这么被单测删光的；
  该 debug 清空分支已由下面的截图保留补丁取消，但单测仍必须重定向截图目录，避免把测试截图写进真实目录）。
  `TaskTestCase` 子类（现仅 `tests/test_launcher_page.py::LauncherHomePageTest`）必须在
  `setUpClass` 把 `config['screenshots_folder']` 指向 `.temp/oksp_test_screenshots_*` 临时目录、
  `tearDownClass` 清理，并保留守卫测试 `test_screenshots_folder_isolated_from_real_evidence`；
  新单测若要用 `TaskTestCase`/`init_ok` 必须照做。
- **离线单测不得改写真实 `configs/`**：ok-script `Config.verify_config` / `__setitem__` 会把任务配置
  落盘，真实 executor 构造 `AutoCombatTask` 再改内部键（`Combat Features` 等 3 键）就会污染本机
  `configs/AutoCombatTask.json`（2026-12-27 审计复现）。`LauncherHomePageTest.setUpClass` 已把
  `config['config_folder']` 指向 `.temp/oksp_test_configs_*`、`tearDownClass` 清理，守卫测试
  `test_config_folder_isolated_from_real_configs` 锁定；新 `TaskTestCase`/`init_ok` 单测同样照做。
  `.gitignore` 已忽略 `*.bak*`，勿把整文件备份副本留在 `tasks/`、`tests/`。
- 截图目录保留兜底：上游 `_cleanup_folders` 在目录超 300MB 时整目录清空（实机失败取证图也会连带删），
  且「debug 且配置了 `screenshots_folder`」时无条件整目录清空。已由 `tasks/screenshot_retention.py`
  换成同构实现：阈值放宽到 **800MB**（`SCREENSHOT_LIMIT_MB`）并**取消 debug 启动清空分支**
  （只在超 800MB 时清空，否则只做 7 天清理）；`config.py` 导入即调 `install_screenshot_retention()`
  挂到 `Screenshot._cleanup_folders`。**2026-12-30 20:55~20:58 事故**：
  `output/tools/dump_mail_ocr.py` / `dump_mail_gray_ocr.py`（`TaskTestCase`，`debug=True`，未重定向
  截图目录）连跑 4 次，4 次 `screenshot:clear` 把真实 `screenshots/` 清空，删掉当天 12:07 的
  `training_claim_prompt_not_found` 等取证图。改后 debug=True 不再清空，`tests/test_screenshot_retention.py`
  锁定 500/799MB 与 debug=True 都只做 7 天清理、801MB 才整目录清空。
- 模板源图放 `ok_templates/` 并写进 `ok_templates/coco_annotations.json`，
  用 `FeatureSet.generate_templates` 导出到 `assets/templates/`；**不要手裁运行时 PNG 代替模板管线**。
- 游戏截图入库前必须涂掉 UID/昵称/延迟等个人信息（见 `ok_templates/main_world.png` 左下角涂黑区），
  回归测试断言夹具里 OCR 不出 UID。2026-12-20 四张领奖夹具（`training_claim_world/prompt/dialog/success.png`）
  仅把左下 UID/延迟 (0,1040)-(340,1079) 涂黑（弹窗右上角 120/240 精力是识别读数，必须保留）。
  2026-12-20 商城 7 张夹具（`mall_esc_menu.png` 等）把左下 UID/延迟 (0,1038)-(360,1079) 涂黑，
  `mall_esc_menu.png` 另把头像/昵称/「新」角标 (400,145)-(645,320) 涂黑；右上角 72/1665/905/
  300/60 等货币/消耗数字是识别读数，必须保留。
- 不提交本机绝对路径（安装路径放全局「游戏安装」= `configs/游戏安装.json`，兼容旧 `configs/Game Install.json`，任务配置在
  `configs/*Task.json`，均已被 `.gitignore` 排除；入库的 `config.py` 只许留空默认值）。

## 测试

- 纯逻辑用 `unittest` + `unittest.mock`：进程匹配、exe 路径前缀消歧、启动器路径解析顺序、
  initial config 约定（不含机器路径）等。
- 自动战斗框架离线测试在 `tests/test_combat.py`：用 FakeTask 控制画面/输入状态，覆盖 4 人队、
  切人投票、切换成功/超时/无候选、按键被吞、右键化解/Shift 闪避热键、角色阵亡、任务停用、
  战斗检测失效熔断、自定义队伍包校验/热重载；红黄闪光检测在 `tests/test_combat_detection.py`
  （取证帧正负样本 + 突增过滤 + 1080p 实战新正负样本）；声音识别在 `tests/test_flash_audio.py`
  （40 项：WAV 读写/重采样、模板 NCC/带通与多音高变体、频谱兜底、PID/窗口解析（含 exe 路径前缀消歧）、
  mock COM 采集、监控线程/降级、大块分块逐 hop 评估与 NaN 清理，全程离线不开真实音频设备）；
  `tests/test_combat.py` 的 `FlashActionTest` 覆盖长按/切人/确认轮询、音频事件触发/视觉声音冷却去重、
  监控启停与降级、单色模板缺失告警；全量 `unittest discover` 通过
  （含 `test_flow_skeletons.py` 26 项骨架/适配器测试、`test_pass.py` 44 项、`test_estate.py` 25 项、
  `test_training_claim.py` 25 项领奖规则/流程/账本/失败分支、`test_mall.py` 37 项商城规则/流程/账本/失败分支；
  `test_launcher_page.py` 城市地产 7 项 + 历练领奖 8 项 + 商城 6 项识别回归；`test_launcher.py` 两处
  `tempfile.TemporaryDirectory` 改用 `os.makedirs`
  自建 `.temp/` 临时目录，避开 DSH 沙箱 mkdtemp 0700 不可写的坑）。
- 截图/识别测试用 `ok.test.TaskTestCase` + `ok_templates` 里的整图，并在有正负样本时都断言；
  入战 HUD / 满弹药 / 满能量条模板回归并入 `tests/test_launcher_page.py` 的单一 `LauncherHomePageTest` 类
  （该文件不能另建第二个 `TaskTestCase` 子类）；满弹药特征用 `combat_hud_full_ammo.png` 与副本内 HUD 帧
  `daily_training_combat.png` 做正样本、视频 2/6 弹药帧 `combat_hud.png` 与脱战/主世界做负样本；
  满能量条特征用 `combat_hud_energy_full.png`（0.95+）与视频满能量帧 `combat_hud.png`（0.758）做正样本、
  半能量帧 `combat_hud_energy_partial.png` 与空能量帧（`combat_hud_full_ammo.png`/`daily_training_combat.png`）
  及脱战/主世界做负样本；子弹数读数用上述 6/6、2/6、4/6 夹具和脱战/主世界负样本回归（`test_combat.py`
  `CombatLoopTest.test_player_ammo_count_reads_lit_bullet_icons` + `test_launcher_page.py` 同步验证）。
- 跑法：`.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v`。
  **若终端 PYTHONPATH 被注入了别的仓库 src（如 game_auto/src），先清空再跑**：否则 `onnxocr`
  会解析到那边版本的 `ONNXPaddleOcr`，OCR 测试报 `unexpected keyword argument 'logger'`。
  领奖离线测试：`tests/test_training_claim.py`（25 项：规则解析/蓝底选中态/回执核验、找沙漏转镜头/对准/靠近、
  选档/复核、ActionJournal、失败分支、副本进度/倒计时）；识别回归并入 `test_launcher_page.py`。
  新增安全测试：`test_input_guard.py` / `test_privacy.py` / `test_process_guard.py` / `test_claim_guard.py` /
  `test_launcher_safety.py` / `test_taptap.py` / `test_wgc_compat.py` / `test_robust_vision.py` / `test_hygiene.py`；
  全量测试需保持离线、不向真实游戏发输入。CI（`.github/workflows/test.yml`）在 windows-latest + Python 3.12
  跑 ruff lint 门禁（`ruff check .`，配置在 `ruff.toml`：E/F/W 基础规则，E402=仓库既定的
  sys.path 注入/导入时挂补丁模式、E501 行宽豁免；third_party/ 不参与；ruff 版本锁在
  `requirements-dev.txt`）+ 全量离线测试 + `tools/check_hygiene.py --history`。
  新页面实机验证按 `docs/validation.md` 的验证单记录。
- **测试临时目录统一走 `tests/_tmp_dirs.py`（2026-12-27 审计 P2-1）**：
  `make_test_tmp_dir(tc, prefix)` 建 `tests/<prefix><pid>_<hex>` 目录并在 TestCase 上登记
  「有界重试」清理（`rmtree_retry` 对付 Windows 瞬时文件锁）；首次调用会按目录名里的 PID
  清扫上次运行残留（`_combat_tmp_*` / `tmp_mall_*` / `tmp_onedragon_*`，活进程目录不动，
  闲置 1 小时以上视为残留——对付 Ctrl+C/崩溃后 addCleanup 整体不执行；2026-12-27 实测
  优雅跑完零残留，84+10 个历史残留全是硬中断留下的）。不要再在测试里手写
  `mkdir + addCleanup(shutil.rmtree, ..., ignore_errors=True)`（`tests/tmpcltto1gl` 这类
  无前缀 mkdtemp 残留不在清扫范围）。单测 `tests/test_tmp_dirs.py`。

## 借鉴机制层与页面骨架（2026-12-17，默认禁用；2026-12-19 管线完善）

- 参考另外三个第三方 ok-sp 项目的**设计口径**（不搬坐标/模板），补了 `tasks/framework/`
  （evidence / journal / frame_gate / orchestrator / reward_cycle / adapters，纯逻辑不碰游戏输入）、
  判定规则（`estate_rules` / `sign_rules` / `detective_rules`）和页面骨架
  （`flow_modules.py` / `flow_modules_extra.py`）。只读核验 `tasks/inspection.py` 可直接使用。
- **红线不变**：页面骨架默认 `启用Xxx=False`、`evidence=PLANNED`、`visible=False`，坐标配置项留空
  就拒绝点击、`read_view()` 默认 None 且 `page_unavailable_reason` 非空时在 attach/输入前跳过；
  编排器只自动执行实机验证过的模块，未取证模块标 NOT_IMPLEMENTED 且不发输入。不许为了「跑通」
  把默认证据等级调高、猜坐标或放宽回执判定。
- **2026-12-19 骨架完善**：页面骨架统一继承 `tasks/flow_base.py` 的 `PageSkeletonTask`
  （`estate`/`signin`/`roam`/`detective` 走规则纯函数映射；咖啡/红藤/旅馆仍为占位钩子）。管线：
  `read_view → decide → 配置坐标 → ActionJournal.begin → click → 新帧(FrameGate) → verify → confirm`；
  回执失败/旧帧/缺读数 `mark_uncertain` + 截图/OCR 失败并保留 pending；`run_module(context)` 可被
  `tasks/framework/adapters.py` 的 `SkeletonModuleAdapter` 包装给 `DailyOrchestrator`。
  接实机读数时覆写 `read_view()`（并清空 `page_unavailable_reason`），按原校准顺序手跑验证后才上调 evidence。
- `configs/daily-pending.json` 是 pending 账本（已在 `.gitignore` 中忽略）。只要该文件存在，任何模块都不得自动
  输入；清除是人工核对后删文件，脚本永不自动绕过。
- 判定规则与机制层的单测在 `tests/test_borrowed.py`（19 个），页面骨架/适配器在
  `tests/test_flow_skeletons.py`（26 个），用 `os.makedirs` 自建临时目录（避开沙箱 mkdtemp 的 0700 坑）。
- 要启用某模块按校准顺序：确认 ACE 口径 → 实机截图夹具 → 补坐标/文案配置 → 覆写读屏钩子 → 单模块手跑 →
  调高证据等级/开关。骨架只保证「结构正确、回执可核、失败不重试」，不等于拿来即跑。

## 2026-12-21 参考其他项目补齐的功能（默认关闭；2026-12-24 已完成 5 页入口/首阶段实机取证）

2026-12-21 按使用者要求对照其他《白银之城》脚本补齐；默认全部不勾选/关闭，证据等级保持 `PLANNED`
或 `OFFLINE_VERIFIED`。**2026-12-24 提权实机取证进展**（详见 `docs/validation.md`）：
- **活动签到**（`signin.py`）：实机确认入口 `ESC → 城中大事 → 十四日推演`（08–14），点 08 格一次领完 08–11 四格
  （夹具 `signin_before/after.png`，`sign_rules` 支持 `allow_multi_ready=True`，校准常量在 `SIGNIN_CALIBRATED_DEFAULTS`，已并入默认配置、12-27 实机验收 LIVE_VERIFIED）；
  2026-12-26 新增 `Sign Entry Open Key`（按键入口，默认空；校准值 `f1`）：主世界按 F1 打开活动后先等签到页直接出现，
  直达则不再点击入口；未直达先做左栏页签兜底（`Sign Panel Tab Texts` 校准值 `十四日推演,一四日推演`，
  `Sign Panel Tab Rect`=`0,0.08,0.20,0.95`，只认区域内唯一命中、避免点右上同名标题，一次打开最多点一次，
  点后等页面；左栏区域内的同名文字不再算签到页标题），仍不到再回退原 ESC → 城中大事 点击
  （`tests/test_signin.py` 离线 + 实机夹具 `signin_before/after` 左栏区域唯一命中回归；2026-12-27 已提权实机验收 LIVE_VERIFIED）；
- **漫游足迹礼盒**（`roam.py`）：实机领取 20 档（0→20），夹具 `roam_locked/ready/checked.png`，导出模板
  `roam_gift_ready`/`roam_gift_checked`（校准常量在 `ROAM_CALIBRATED_DEFAULTS`，已并入默认配置、12-27 实机验收 LIVE_VERIFIED）；
- **咖啡工坊**（`coffee_flow.py`）：导航 `城中动向 → 万能事务 → 咖啡工坊 → 快速移动 → [F] → 营业菜单` 实机跑通
  （夹具 `city_trends/universal_affairs/coffee_map/coffee_prompt/coffee_menu.png`，`spcoffee.detect_entry` 命中 103/75），局内制作与结算待验收；
- **红藤秘弈**（`vine_flow.py`）：导航与选关实机跑通，确认进度为 `已通关 0/8`（难度 I–VIII）、适配 `|红藤秘弈` 提示前缀、导出 `vine_role_next`（夹具 `vine_map/prompt/menu/stage_select.png`），牌桌与商店待验收；
- **希尔伯特旅馆**（`hotel.py`）：实机核查待办前往弹出「功能暂未解锁」（夹具 `hotel_locked_toast.png`），待账号解锁后取证。
其余新页面（阶段计划、一键派遣、补活跃、一键登录/小月卡、骑术、自动剧情、自动线索、历练周本/难度/续战）仍未实机校准，不得在完成实机验收前上调 evidence 或默认开启。

- **日常（OneDragon 可选步骤，默认关）**：`stage_plan.py`（Run Stage Plan：只领最左可领+红点/浮层回执）、
  `dispatch.py`（Run Estate Dispatch：地产收益→协助→一键协助或两名空闲角色 12h，跳过召回）、
  `signin.py`（Run Sign In：7 格唯一待领取，复用 `sign_rules`）、`roam.py`（Run Roam Gifts：
  20/40/60/80/100 最高亮档，复用 `sign_rules`，亮/已领取识别必须配置文案或模板，默认空拒绝点击）、
  `active_boost.py`（Run Active Boost：活跃<100 且今日精力消耗<150；峰值咖啡通过
  `set_coffee_runner(callback(task, plan))` 回调，OneDragon 注入 `_run_peak_coffee_for_boost`
  临时覆盖 Coffee Mode/Max Coffee Rounds/Claim Coffee Reward/Budget 后恢复；绿色消耗品走背包底色筛选）。
  邮件 `mail.py` 新增 `Verify Mail Button State`（默认关；亮/灰/未知多状态；**2026-12-30 晚起灰置前置判定
  在 `_claim_all_mails` 中始终生效**：两帧稳定灰置按已领完跳过、不点击不写账本；开启 `Verify Mail Button State`
  或 `Require Claim Confirmation` 时非灰置须两帧稳定亮起才点、未知/漂移不点击失败取证；两开关都关时沿用旧点击口径）；
  侦探行令 `detective_pass.py` 增加 `Pass Weekly Cap Guard`（默认开，只减少点击：识别本周经验上限→关闭
  页面跳过行录）；启动阶段 `entry_flow.py` 以 `EntryFlowMixin` 接入 `LauncherTask._handle_entry_flow`，
  `启用一键登录`/`自动领取小月卡` 都关时不进入流程（保持旧启动链），开启后标题页之后/主世界确认之前
  处理登录页唯一脱敏手机号+一键登录、小月卡「点击领取」+「点击空白区域关闭」；验证码/输账号/协议只等待
  手动不点击；`Entry Timeout Seconds` 超时时，只有无未核验领取、无登录/月卡/异常页面、上一帧 idle 的纯等主世界
  超时返回 `RESULT_TIMEOUT` 交回启动链的 300s 主世界确认，其余仍截图 + 全量 OCR 报错。
- **历练增强**：`training_dungeons.py` 补全 5 分类（行装整顿：狼王的狩猎/督察的管制/乱党的骚动/滚石的
  炮火）；`training_plan.py` 纯逻辑：`Training Category/Dungeon/Difficulty(auto|1-6)/Select Difficulty/
  Multiplier(single|double|auto)/Max Runs/Stamina Budget/Reserve Stamina/Queue`，预算含首场（单场可 0）、
  多场必须总预算；倍率 double 不降级、auto 够双倍才双倍；预留>0 每场后余额≥预留；队列最多 8 项×1-8 场
  可重复、共享预算/倍率/预留；`Training Repeat In Place`（默认关，不点未取证的「再来一次」）。
  `stamina.py` 分类/副本/难度/周本（重案回顾：前往→难度→搭档沿用编队/次数已满确认→无奖励试炼退出）
  按配置；`training_claim.py` 支持周本单档 x1 与场景精力/预算/预留判定；`training_flow.py`
  `run_training_session()` 驱动增强会话。**兼容口径**：`_is_legacy_training_config()` 为真（全部训练
  增强键默认）时 OneDragon 仍走已验证的 `Max Dungeon Runs` 旧循环，不走增强会话。
- **活动**：`coffee_flow.py`（Run Coffee Workshop；MIT `third_party/spcoffee/` 识别核心 + 导航/结算
  文案来自公开说明，离线测试）；`vine_flow.py` + `vine_rules.py` + MIT `tasks/vine/`（Run Vine Gambit；
  策略移植自 Gloaming02/silverpalace-auto，角色 01-06 差异化；**方法改名**：为与现有 mixin 共存，
  `_step_key/_box_text/_box_center/_frame_size/_open_esc_menu/_wait_text_box` 已改为 `_vine_*`；
  OneDragon 通过 `_run_vine_gambit_step()` 显式调用 `VineFlowMixin.run(self)` 再 `_return_to_main_world()`，
  不要把 VineFlowMixin 的 `run` 当 OneDragon 入口）；`hotel.py`（`启用希尔伯特旅馆`；导航/选卡/过门/
  战斗/住宿激励/退房，商店/随机事件/教学停下交还）；`race.py`（独立可见任务，仅白日大道教堂北区，
  无入口导航，需手动到赛前页；`Race Green Bar Region`/`_race_vision_provider` 未配置时不按 Shift/转向）。
- **常驻触发**：`quest_flow.py`（自动推进/跳过剧情、剧情梗概页；默认不跳过，风险文案不确认，确认观察≥4s）、
  `clues_flow.py`（线索逐个点击、无则移动镜头、核对「结束观察」）注册在 `trigger_tasks`，任务页可见但
  默认 `_enabled=False`；两者没有实机模板，走 OCR/颜色/形状启发式，误检风险见模块 docstring。
- **基础设施**：`resilience.py`（`ResilienceMixin.run_resilient` / `run_with_retry`：普通异常默认 5 秒
  重试、连续 5 次失败暂停+通知+抛 `TaskDisabledException`；`TaskDisabledException`/`PendingOperationError`/
  `FinishedException`/`WaitFailedException`/`HotkeyConfigException`/停止请求立即停；OneDragon 每步经
  `_step_resilient` 接入，不传 `stop_requested` 以兼容测试替身）；`notify.py`（`alert_error/alert_info`，
  失败退回 `og.show_notification`，任务栏闪烁可选，永不抛错，消息脱敏）；`diagnostics.py` +
  `tools/export_diagnostics.py`（ZIP：manifest/日志尾部≤2MiB/脱敏配置/环境信息，默认不含截图；过滤盘符路径、
  token/密码/CDK/手机号/UID 等；CLI 必须显式传 `--output`，不要落在仓库根）；`preview_privacy.py` 在
  `config.py` 末尾用 `install_preview_privacy(config)` 串联 `screenshot_processor`（只改预览/保存截图副本，
  识别帧不变；实时 overlay 画笔未实机验证）。
- **测试**：新增 `tests/test_resilience.py`、`test_diagnostics.py`、`test_preview_privacy.py`、
  `test_training_plan.py`、`test_training_flow_extra.py`、`test_stage_plan.py`、`test_dispatch.py`、
  `test_mail_states.py`、`test_pass_weekly_cap.py`、`test_active_boost.py`、`test_signin.py`、
  `test_roam.py`、`test_entry_flow.py`、`test_coffee_rules.py`、`test_coffee_flow.py`、
  `test_vine_strategy.py`、`test_vine_rules.py`、`test_vine_flow.py`、`test_hotel.py`、`test_race.py`、
  `test_quest_flow.py`、`test_clues_flow.py`、`test_one_dragon_extended_20261221.py`、
  `test_launcher_entry_20261221.py`。全量离线 `.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -q`。

## 2026-12-26 新增能力（均为 OFFLINE_VERIFIED，待实机验收）

- **历练细节增强**：
  - `tasks/training_dungeons.py` 补齐 5 分类共 **24 座副本**（新增行装整顿「异国的挑战」「骑士的决斗」、
    重案回顾「告别与焚毁」，并新增 `all_dungeons()` / `dungeon_count()` / `fallback_dungeons()`）；
  - `tasks/stamina.py` / `tasks/training_flow.py` / `tasks/ui_config.py` 新增未解锁传送点自动切换下一本
    （地图无「快速移动」且连续 2 帧命中「追踪/未解锁/暂未解锁」→ `LockedWaypointError`，
    `Auto Skip Locked Dungeon` / 中文 UI「未解锁自动换本」默认开，队列/培养目标同步跳过，全锁失败取证）；
    培养目标跳过统一走 `StaminaFlowMixin._open_goal_entry_with_skips` / `_skip_goal_entry`
    （排除材料键与副本地名 → `_training_return_to_main_world()` 有界 ESC 回主世界 → 才重新
    `_open_training_tab()` 开下一项，最多 `MAX_GOAL_SKIPS=16` 次；`training_flow._run_cultivation_goal_session`
    拆出配置/账本/精力核对/选目标/周本预检，不再各自复制跳过块）；
  - `tasks/training_claim.py` / `tasks/stamina.py` 新增战后遇栏杆/花坛像素位移停滞检测 +
    `W+Space` 跳跃翻越脱困（`Claim Unstuck Jump` 默认开，在后退与侧移后追加；`Approach Obstacle Unstuck` 默认关）。
- **地图快速传送 & 实时视觉导航与宝箱标记（含手机无线副屏）**：
  - `tasks/map_travel_rules.py` + `tasks/map_fast_travel.py`（`MapFastTravelTask`，注册于 `trigger_tasks`，
    默认 `_enabled=False`）：大地图自动确认「快速移动」，拦截禁词与未解锁「追踪」；
  - `tasks/nav/`（设计参考 MIT `666181/silver-palace-nav`，零新增 pip 依赖）+ `tasks/nav_task.py`
    （`VisualNavTask`，只读零输入，注册于 `trigger_tasks`，默认 `_enabled=False`）+ `tools/start_nav.py`：
    小地图环形掩膜边缘匹配 + 72-bin 视野朝向估计、1.6s 位置回溯宝箱自动标记（重叠/偏远保守 `confirm`）、
    原子写 + 10 份滚动备份进度存储（Gucia JSON 互通、25 条可撤销且保护手动新编辑）、
    标准库 `asyncio` HTTP + RFC 6455 WebSocket 服务端（默认仅 `127.0.0.1`，开启局域网后启用 Token + 6 位配对码与纯标准库 QR SVG）。
- **红藤秘弈新策略**：
  - `tasks/vine/informants.py` + `tasks/vine/cards.json` 补齐全部 **68 位情报商**声明式词条（修正 10 项 `knower` 标记、
    补入 `博爱`/`宽容`/`群像`/`两面派`/`交易`），`tasks/vine/advise.py` 补全 `宽容` 4 张同族/连环、`群像` 全员人物传闻、
    `众者之冠`/`三位之冠`/`奇巧之冠`/`公信之冠`/`高等教育`；
  - `tasks/vine/strategy.py` 新增 `unseen()`（库拉蒂 `MMFF` 52 张牌组）与 `flush_plan()` 精确超几何组合期望追同族/升级，
    接入 UI「库拉蒂主动弃牌追同族」与 CLI `tools/vine_advise.py --kurati-flush`；
  - `tasks/vine/es_solver.py` 移植 MIT `Gloaming02/silverpalace-auto` 配对 Rollout 求解器与满槽换卡净价值评估
    （`paid // 2` 退还 + 利息惩罚 + 核心成长卡保护），`ScarletGambitFlowTask` 在 `E_s 策略` `sub_configs` 下挂载「满槽自动卖知情者换卡」。
- **新增测试**：`tests/test_training_enhancements.py`、`tests/test_map_fast_travel.py`、
  `tests/test_visual_nav.py`、`tests/test_vine_new_strategies.py`。
- **日常扩展模块与培养目标补齐（同日补充，均为 PLANNED/OFFLINE_VERIFIED，默认关闭、任务页隐藏、接入一条龙实验性日常多选）**：
  - `tasks/game_base.py` 覆写受守卫的 `move`/`swipe`，新增 `build_l_drag_waypoints`、`interpolate_polyline_points` 与 `drag_path`（确保失焦/异常必释放鼠标键）；
  - `tasks/telegraph_rules.py` + `tasks/telegraph.py`（`TelegraphFlowMixin` / `DailyTelegraphTask`）：每日发报 L 形拖拽 4 栏讯息并交付领奖，风险词拦截、讯息不足跳过、`ActionJournal` 回执核验；
  - `tasks/partner_gift_rules.py` + `tasks/partner_gift.py`（`PartnerGiftFlowMixin` / `PartnerGiftTask`）：同谋赠礼，角色名归一 + 多时装头像匹配（`filter_available_portrait_specs` 防缺模板崩溃、冲突拒送）+ HSV 红心喜爱与金/紫/蓝/绿品质条检测，严禁点击购买/商行入口；**2026-12-26 随轮盘取证补齐灰姑娘/库拉蒂**：`PARTNER_ALIASES` 加「库拉蒂」「厄什栗→灰姑娘」，`PARTNER_PORTRAIT_SPECS` 的 default 头像覆盖全部 8 名内置角色（灰姑娘=`char_cinderella`、库拉蒂=`char_gratia`，均为 2026-12-26 实机轮盘导出切片），skin_1 时装槽位仍是占位、缺模板自动过滤；**赠礼页本身仍无实机取证**，这些头像在赠礼页能否命中、入口文案/网格比例是否照默认配置，都待实机校准；
  - `tasks/bounty_rules.py` + `tasks/bounty.py`（`BountyFlowMixin` / `AutoBountyTask`）：自动悬赏，星级/分类/门槛/风险拦截，默认仅巡街清剿，遇证物提交/逻辑链页面安全中止；战斗完成只认通关回执（OCR 命中 `BOUNTY_COMPLETE_TEXTS`，或注入的 `_bounty_combat_runner` 显式返回 `completed`），`run_combat_round()` 返回/超时/关闭自动战斗都不计完成，超时与无法核验走 `_fail_with_evidence`（`bounty_combat_unverified`）失败取证；
  - `tasks/training_goal.py` + `tasks/stamina.py` + `tasks/training_flow.py`：培养目标自动过滤不消耗体力途径（商店/合成/探索/委托等），并在 `_wait_goal_entry_arrival` 与 `StaminaTask.run()` 补齐未解锁传送点检测与自动换下一条目标；
  - 新增测试：`tests/test_telegraph.py`、`tests/test_partner_gift.py`、`tests/test_bounty.py`。

## 2026-12-27 提权实机验收：已做的改动与待办（接手前先读）

当日只把「默认禁用流程」里的**活动签到**与**漫游足迹礼盒**做成闭环，外加**阶段计划**的页面取证；
其余实验性日常/活动（一键派遣、补活跃、每日发报、同谋赠礼、自动悬赏、咖啡工坊局内、红藤秘弈牌桌、
希尔伯特旅馆）**当天没有碰**，仍按上面「2026-12-21」一节的口径（未实机校准、默认关闭）。
逐轮取证流水在 `docs/validation.md` 对应行。以下改动都在工作区，**尚未提交**。

**实机验收通过（evidence 已上调 `LIVE_VERIFIED`，校准常量已并入默认配置）**
- 活动签到 `tasks/signin.py`：F1 直达 / 左栏滚动找页签 / 入口回退前先回主世界 / 领取后中间页 / 回主世界；
- 漫游足迹礼盒 `tasks/roam.py`：档位格与积分区的放大 OCR 补读、档位格限定数字归属、领取后中间页。
两者在一条龙里仍是「实验性日常项目」的可选项（默认不勾选），勾上即可用。

**顺带改的公共件**
- `tasks/reward_pages.py`（新）：`RewardPageMixin`——领取后的「新道具展示页」「已获得」浮层各最多点一次；
- `tasks/game_base.py`：`scroll` 过输入守卫；`_wait_main_world(stop_on_esc_menu=True)` 在 ESC 菜单已打开时
  提前返回（旧实现每次等满 UI Timeout 才按下一次 ESC），`daily.py` / `roam.py` / `signin.py` 的退回循环已接；
- `tasks/one_dragon.py`：漫游/签到两条的校准常量改为后置，盖过子任务本地 json 的旧默认值；
- `tasks/ui_config.py`：`_CALIBRATION_RESETS`——校准常量并入默认配置后，启动时把本机 json 里仍等于
  旧默认值的键删掉重置（使用者改过的值不动）；
- 测试：`tests/test_signin.py`（+6）、`tests/test_roam.py`（+5）、`tests/test_ui_config.py`（+1）、
  `tests/test_game_base_helpers.py`（新）、`tests/test_launcher_page.py`（新夹具识别回归）；当日全量离线单测
  与 `tools/check_hygiene.py` 均通过。新夹具（均脱敏）：`signin_reveal_new_item` / `signin_reward_overlay` /
  `signin_all_claimed` / `activity_panel_other_tab` / `esc_menu_full` / `roam_checked_1227`。

**待办（按优先级）**
1. 阶段计划 `tasks/stage_plan.py` **一行没改**。现有判据（「领取」OCR + 红点偏移/像素 + 领取区比例）与实机页面
   不符：可领取卡片的标志是顶部 ✓，按钮文字是**上下镜像**的「领取」（OCR 读成 GPO/GOOG 之类），页面上没有红点，
   必须平滑慢点才生效，且领取不出「已获得」浮层。重做前先人工核对 12-27 用探针点过的两张卡
   （「将1名角色的阅历提升至40级」「让1名角色掌握3个手法」）奖励是否到账——当时只看到卡片变色，未核到账。
2. 实机复测：中间页抽成共用混入、加 ESC 菜单短路之后，签到与漫游都没有再跑过一轮实机（只有离线）；
   签到的「新道具展示页 → 已获得 → 回签到页」整段未在一条龙里连续走过。
3. 其余实验性流程照旧未实机。入口线索：ESC 菜单第二行有「委托」「阶段计划」「同谋」，第一行有「城中动向」「地图」
   （夹具 `esc_menu_full.png`）；希尔伯特旅馆在待办页是「通关1次希尔伯特旅馆 · 前往」（账号是否已解锁未复查）。

**防误判**
- 本机 `configs/AutoCombatTask.json` 的 `_enabled=true` 是使用者原有状态，不是本次改动；实机作业只是每次临时
  置 false、跑完按原字节还原。
- 本机 `configs/SignInTask.json` / `RoamGiftTask.json` 已被启动迁移重置成新默认值（入口 F1、页签/标题文案、
  档位格、积分区、模板特征）；`OneDragonTask.json` 未动；`configs/daily-pending.json` 不存在。
- 一条龙里**校准常量盖过子任务本地 json**：想临时改签到/漫游的入口或读数，改 `*_CALIBRATED_DEFAULTS`，
  改 json 不生效。
- 页面读数的两个通病：整窗 OCR 读不到偏暗小字与衬线大数字（要区域放大 OCR）；数字与档位同名会干扰
  「唯一命中」判据（要按格子限定）。
- 所有流程都要求从主世界开始：游戏停在菜单/活动面板时 `AutoStartGameTask` 只会「跳过自动拉起」，
  流程随后在 `_ensure_main_world` 失败，不会自己退回主世界。

## 2026-12-28 实机只读取证：每日发报 / 同谋赠礼（入口链路固化，拖拽与赠礼仍待实机）

提权冷启动（LauncherTask，`--tag launch1`）进主世界后只做页面导航与只读 OCR，没有拖拽、没有
交付、没有送礼物、没写 `daily-pending.json`；每日发报与同谋赠礼 evidence 仍保持 `PLANNED`、
默认关闭（避免未验收分支被一条龙自动执行）。逐轮记录在 `docs/validation.md` 两行。

**每日发报（`tasks/telegraph.py` + `telegraph_rules.py`）**
- 入口实机：主世界 ESC → 菜单**第一页没有「发报」**；右缘翻页箭头中心 (1660,530) 必须
  **按住 Alt 显示光标 + Pynput 慢点**（框架 PostMessage click / 不按 Alt 的 Pynput 都不翻页）→
  第二页点「发报」(316,588) → 发报页（收益预估 20000 / 待选讯息 / 4 个「＋」空栏 / 未完成版面选稿 /
  阅览往期）。`_telegraph_open_page` 已改为第一页找不到入口就 `cursor_click_box` 翻页再找；
  `DEFAULT_PAGE_MARKERS` 改为实机独有文案（待选讯息/收益预估/未完成版面选稿/阅览往期，
  「发报」在 ESC 第二页也会出现不能当判据）；`DEFAULT_DELIVER_TEXTS` 去掉「发报」（否则 deliver_box
  恒命中页面标题）；`DEFAULT_COLUMN_RECTS` / `DEFAULT_MESSAGE_REGION` 按实机 4 个「＋」框与右侧
  卡片列改为比例值；空栏占位「十/YOSHCA」等噪音按空栏识别；右侧同一张卡的标题+摘要按纵向间距
  合并成 1 条讯息（否则 2 张卡会被数成 6 条，`insufficient_messages` 失效）。
- 仍未实机：拖拽 4 栏（L 形路径/按住/落点）、填入后的栏位判定、4 栏满后的可点按钮与交付确认、
  「已获得」浮层/收益到账、今日已发报/冷却、≥4 条讯息的真实拖拽、非 1080p。

**同谋赠礼（`tasks/partner_gift.py` + `partner_gift_rules.py`）**
- 入口实机：ESC「同谋」→ 角色侧写页（默契等级 2、55/500；「赠礼」按钮 (782,226)）→ 点「赠礼」
  弹「提示：…暂未被邀请来访，是否前往事务所门口向…赠送礼物？」取消/确认 → 点「确认」→ 加载到
  事务所门口 → 右侧 `[F] 互动` 与 `[气泡] 对话` 两行提示（按 F 只开「互动动作」面板：同行/椅上
  小憩/牵手，没有对话/赠礼）→ **必须按住 Alt 显示光标 + Pynput 慢点「对话」**(OCR 框
  (1052,581,52,35)) → 会话面板「赠送礼物」(1444,584)/「离开」→ 点「赠送礼物」→ 赠送礼物页
  （右上 55/500；「今日可接受 3/3 (+0)」「今日可赠送：12」；左下 2 个礼物格：紫色边框猫玩偶带
  红心×1、金色边框水晶球无红心×1）。
- 代码固化：`GameTaskBase.cursor_click_box`（按住 Alt + Pynput，finally 松 Alt）；
  `_gift_open_tab` 改为走完整实机链路并在缺任一预期文案时 fail-closed 返回 False；`_run_partner_gift`
  未进入赠礼页时跳过不猜；`parse_daily_gift_quota` 跳过默契/好感/进度行与分母 >20（实机同屏
  `55/500` 与 `3/3` 会先误命默契进度，已回归）。
- 仍未实机：已邀请来访时无确认框的分支（当前 fail-closed 跳过）、其他角色/多时装头像（skin_1 占位）、
  满好感状态、非默认礼物筛选策略与多份连送、当日次数用尽/全部送完后的收尾、`目标角色` 多角色循环、
  非 1080p、真实任务内 ActionJournal 的写入/确认（本轮探针直接走页面，代码路径已按相同步骤固化）。
  **2026-12-30 已实机补齐单次赠送闭环**（见下方「2026-12-30 提权实机」节）：礼物格选中态、
  「赠送」无二次确认、回执（今日可接受 `3/3→2/3`、今日可赠送 `12→11`、默契 `111/500→311/500`、
  红心礼物格消失、无「已获得」浮层）；红心在礼物图标**左上角**、品质条在底部，两格礼物比例已固化
  为 `LIVE_GIFT_SLOT_RATIOS`；侧写页「赠礼」按钮 OCR 不稳，实机点 (828,243)，代码加了只认
  「侧写/默契等级」页面锚点的兜底点。evidence 上调 `LIVE_PARTIAL`、默认仍关闭。

**测试**：`tests/test_telegraph.py`（实机 OCR 原样回归 2 卡/4 空栏/insufficient_messages/ESC 第二页
on_page=False + 翻页路径）、`tests/test_partner_gift.py`（实机入口链路/无确认框不盲点/缺对话提示
失败取证/真实 OCR 次数解析）、`tests/test_game_base_helpers.py`（Alt 点击与异常松键）；
`test_telegraph`/`test_partner_gift`/`test_game_base_helpers`/`test_one_dragon*`/`test_ui_config`/
`test_launcher_entry_20261221`/`test_flow_skeletons` 离线通过。临时实机工具在 `.temp/live`
（不入库），备份在 `.temp/backup_20261228`。

## 2026-12-28 培养目标补齐：大世界 / 击败类获取途径按非体力跳过

- `tasks/training_goal.py` `NON_STAMINA_KEYWORDS` 新增「大世界」「击败」：实机截图「培养目标 厄什栗」的第三条
  「大世界击败「狼人」类敌人后获取」此前既不匹配任何副本/分类，也不在旧关键词里，会被 `select_goal_entry`
  当成可刷条目，点「前往」后等不到副本详情/传送点（`stamina_goal_arrive_failed`）。现在按「不消耗体力的获取途径」
  跳过（「于采集区获取」此前已由「采集」跳过）；`Training Goal Skip Non Stamina` 默认 True 时生效。
- 回归：`tests/test_training_goal.py` 新增 `test_world_boss_and_region_goal_cards_are_non_stamina`
  （截图同款 3 条卡片解析 / 只选「燃烧实验」/ 仅剩大世界条时返回跳过原因而非选中）。
- 本机 `configs/StaminaTask.json`「历练分类」=`培养目标`、「培养目标材料范围」=`全部材料`（2026-12-28 切回；
  2026-12-29 实机 5 轮期间曾临时切「日常筹备」，收尾已按备份恢复为「培养目标」，见 2026-12-29 节）。
- 尚未实机验证：真实「培养目标」总览页上未解锁/未知来源条目的跳过表现。

## 2026-12-29 提权实机（一条龙 5 轮）：x2 领奖回执 / 培养目标滚动 / 沙漏超时 / 传送点判定

11:19 战败复盘后按使用者要求提权实机（`LauncherTask` 冷启动 + `OneDragonTask` 5 轮，12:11–12:41），
逐轮证据在 `docs/validation.md` 历练行；本机临时配置已恢复（`configs/StaminaTask.json` 历练分类=培养目标），
之后不再实机复跑，以下改动均离线回归通过、待下次实机确认。

- **x2 领奖回执（已实机跑通，`tasks/training_rules.py` / `tasks/training_claim.py`）**：12:15 第 1 轮弹窗
  189/240 默认选中 x1 → 改点 x2「消耗x60获取2倍奖励」→ 蓝底选中态复核通过 → 结算页「历练成功」显示
  「消耗：30」但「获得」区出现 4 个「双倍」角标（11:19 那轮 3 个）；下一轮场景精力 129/240，实扣 60。
  `verify_claim_receipt` 在「所选档位 = 基础档×2 + 结算页读到基础档消耗 + 至少 1 个双倍角标」时按 x2
  采信并记 60 精力，其余不一致仍 mark_uncertain + 失败、不重复点击；`count_double_badges` 统计角标数。
  回归 `tests/test_training_claim.py`（新增 2 项 + 4 角标判定）。
- **培养目标清单滚动（已实机生效，`tasks/stamina.py`）**：资源清单顶部常驻不耗体力途径（于采集区获取 /
  大世界击败…），可刷副本条目会折叠到下方；当前视野「无符合条件的可刷条目」时在清单区域向下滚轮
  （`GOAL_SCROLL_MAX_STEPS=6`，内容签名不再变化即停），实机 12:13/12:15 两轮都选到「凶手的执意」
  （手法积累）并进入领奖。补了滚动/选中的日志。回归 `tests/test_training_goal.py`（新增 2 项）。
- **沙漏定位超时 60→120s（`tasks/training_claim.py`）**：12:38 第 1 轮 60s 到点时刚把 10m 沙漏候选
  对到 `err=-78px`（容差内）就被判超时；恢复 3 次失效重置 + 整圈重扫已吃掉约 50s。`Claim Locate Timeout`
  默认改 120（配置说明同步）。注意该轮最终仍 `training_claim_prompt_not_found`：主城任务书页图标
  （与徽记同模板）仍会干扰初始获取，120s 只给对齐/逼近留余量，不是消除误匹配。
- **快速移动到达判定竞态（`tasks/stamina.py`，第 5 轮 `stamina_arrive_failed` 修复）**：12:41 点「快速移动」后
  角色已到副本传送点（沙漏在 4m 前），但旧 `_at_entrance` 只在主世界画面找副本名/分类名，只能靠地图页
  未关闭时残留文字碰巧命中（同日第 4 轮 pass、第 5 轮 fail）。`_at_entrance` 新增 `quick_move_clicked`：
  快速移动已点 + 主世界 HUD 已出现 + 「快速移动」按钮消失即判到达，随后仍由走近沙漏识别「开启历练」把关；
  `_wait_at_entrance_status` / `_wait_goal_entry_arrival` / `_wait_weekly_entry` 同步传参。回归
  `tests/test_stamina.py`（+3 项）与 `tests/test_training_goal.py`（+1 项）。
- **待核验账本拦截原因落日志（`tasks/game_base.py`）**：11:31 第 2 次运行 `LauncherTask` 在入口被 11:19
  留下的 `configs/daily-pending.json` 拦住；ok-script 只打印 `TaskDisabledException, continue` 不带异常
  message，GameAuto 模块 runner 取上一行界面日志误报成「标题页已消失，游戏进入加载」。现在
  `_assert_claim_journal_clear` 抛错前先 `log_info("待核验记录阻止操作: …")`，runner 可取到真实原因。
  回归 `tests/test_game_base_helpers.py`（+1 项）。该账本经人工核对（场景精力 210，确认 x2 实扣 60）后
  已备份到 `.temp/backup_20261229/daily-pending.json.manual_verified` 并删除。
- **未实证、不猜**：第 2–4 轮回主世界后均找不到沙漏（12:17 幽灵化画面、12:32 屋顶 `翻找`、12:38 广场
  沙漏候选），日志里 `击败所有敌人` 停在 0/1 或 7/10、倒计时仍剩 2:04–2:38，疑似未通关/战败后直接被送回
  主世界且无可识别的「战斗失败」页（OCR 无「战斗失败 / 复苏」），但缺失败画面取证，不新增失败页文案；
  仍按 fail-safe 在沙漏定位阶段失败且不发领奖输入。右键「观察」模式与战斗右键化解的边界也未验收。

## 2026-12-30 凌晨提权实机（收尾）：冷启动补验 / 地图快速移动 / 同谋赠礼单次闭环

使用者要求继续验证「尚未实机」清单，验证到同谋赠礼后改为**停止实机、固化代码**。
开局发现 23:13 的游戏进程无可见窗口（网络在 23:27 已退出、CPU 仍空转，按残留处理）；结束 4 个
`SilverPalace*` 进程后，00:27–00:30 由 `AutoStartGameTask` → `LauncherTask` 冷启动 149s 回到主世界；
随后只做了地图快速移动与同谋赠礼两项实机，其余功能本轮未动、不再实机验证。临时实机工具/截图在
`.temp/live`（不入库），逐轮证据进 `docs/validation.md` 对应行。

- **冷启动补验**：启动器 → 客户端 → 标题页 → 主世界全程 149s（预钩子 00:27:42→00:29:58 进入主世界，
  排队的 `LauncherTask` 再接管确认）；entry flow「登录点击 0 次、月卡领取 0 次、奖励页关闭 0 次」
  正常完成（本次未触发 `RESULT_TIMEOUT` 降级分支），主世界三特征全命中。12-29 的 HUD 模板重切 +
  12-30 00:10 的入口超时降级均离线回归通过；`RESULT_TIMEOUT` 分支仍只有离线测试。
- **地图快速移动（`tasks/map_fast_travel.py`）**：M 开大地图（临河区 / 探索度 5.35%）、按住 ESC 0.08s
  关回主世界；可点的是地图图标、地标文字不可点：
  - 蓝色菱形「思维图钉」(1041,592) → 面板「思维图钉 / 爵区莫戈街临河区 / 快速移动」→ 点「快速移动」
    → 回主世界（任务距离 856m→34m）；地图体力 133/240→134/240（自然恢复），**不扣精力**；
  - 深色菱形活动图标 (1156,134) → 「英雄的道路 / 消耗精力：30 / 快速移动」→ 点「快速移动」→
    回主世界「英雄的道路 / 手法积累」入口；地图体力 134/240→135/240，**快速移动不扣 30 精力**
    （该数值是活动进入消耗，不是传送费）；
  - 点蓝色菱形 (388,254) 会把地图视图切到临河区，不是打开传送面板。
  `MapFastTravelTask` 仍只负责「面板已出现时自动点快速移动」，本轮由探针点击按钮（OCR 面板解析、
  决策与点击同一路径）；`fast_travel_to_waypoint` 按名称匹配地标文字实机无效，自动选图标未做；
  evidence→`LIVE_PARTIAL`，默认关闭。
- **同谋赠礼（`tasks/partner_gift.py` / `partner_gift_rules.py`）**：单次赠送闭环跑通——同谋 →
  侧写页（「赠礼」OCR 不稳，实机点 (828,243)）→ 确认框 → 事务所门口（加载约 7-8s）→
  Alt+慢点「对话」(1078,598) → 会话面板「赠送礼物」(1491,598) → 赠礼页 → 点第 1 格
  （自律机械猫咪玩偶 +200 / 1/1 / 清空选择 / 赠送）→ 点「赠送」**无二次确认** → 约 3s 回到赠礼页：
  猫玩偶消失、水晶球左移；今日可接受 3/3→2/3、今日可赠送 12→11、默契 111/500→311/500（+200），
  无「已获得」浮层；ESC 回事务所门口。固化：
  - `GIFT_HEART_ROI` 默认改左上 45%×45%（实机红心在左上，旧右上 ROI 恒 False）；
  - `LIVE_GIFT_SLOT_RATIOS` 两格礼物比例 (72,851,79,83)/(166,852,79,80) 经
    `partner_gift_config_to_runtime` 注入 `Gift Slot Boxes`（运行期支持归一化字符串 `x,y,w,h`）；
  - 侧写页「赠礼」按钮：精确/包含 OCR 轮询，漏读时只在识别到「侧写/默契等级」锚点后按校准点
    `LIVE_GIFT_TAB_POINT=(0.43125,0.225)` 兜底；确认框等待 3→5s；
  - 夹具 `ok_templates/partner_gift_page.png`（UID/延迟已涂黑），`tests/test_partner_gift.py`
    （真实页红心/品质/3/3 读数、字符串格子、回执 2/3、tab 兜底）与 `tests/test_launcher_page.py`
    （真实 OCR + 无 UID）回归；evidence→`LIVE_PARTIAL`，默认仍关闭。
  未实机：已邀请来访分支、其他角色/多时装头像、满好感、非默认策略/多份连送、非 1080p、真实任务内
  ActionJournal 闭环（代码按同一路径固化，离线覆盖）。
- **未实机不猜**：地图自动选图标、`fast_travel_to_waypoint(target_name)`、赠礼已邀请分支/多角色，
  以及清单里其余功能（阶段计划、发报、咖啡、红藤、派遣、补活跃、悬赏、旅馆、骑术、剧情、线索、
  视觉导航）本轮未做；按 `docs/validation.md` 原口径保持默认关闭/PLANNED/OFFLINE。

## 2026-12-30 早间提权实机：一条龙内邮箱/地产/侦探行录 + 严格回执与待核验阻止

使用者要求对邮件 MRO 修复后的「已获得」浮层、`Require Claim Confirmation` 严格回执模式、
侦探行令「行录」无可收跳过、城市地产里程碑等未验证项做实机；07:15–07:22 跑了三轮
（冷启动 `OneDragonTask` 仅勾邮箱/城市地产/侦探行令、`MailDailyTask` 严格模式、带 pending 再跑默认模式），
未改业务代码（本轮验证的行为均为此前已固化代码），结果同步 `docs/validation.md` 对应行。

- **一条龙（默认口径，07:15:45–07:19:51，245.8s）**：`LauncherTask` 冷启动接管，小月卡「点击领取」
  （剩余 23 天）点 1 次后确认主世界（登录点击 0、奖励页关闭 1）→ 邮箱「领取全部」(379,982) 后
  6s 内未识别到确认框/结果提示/「已获得」浮层，日志按默认口径放行（**浮层分支未出现**，MRO 修复后
  一条龙内的「已获得」浮层仍未实机复测）→ 城市地产读数 里程碑就绪=`False`，点「当前可领取」
  (355,113) 后余额 (160549,86000)→(170611,86000)（+10062，预览 10058，核验通过）、冷却 299s
  → 侦探行令：纪事金环确认→一键收取→按钮消失按成功回执；行录金环确认（未识别到纪事子页签，自洽）
  →「一键收取」不在画面里按无可收跳过、未发点击 → 07:19:50 收尾「一条龙完成：邮箱领取完成；
  城市地产普通收益已领取并核验；侦探行令 纪事已收/行录无可收」，无 pending 残留。
- **邮箱严格回执（07:21:04–07:21:30，`Require Claim Confirmation=true`）**：同路径点「领取全部」后
  未识别到任何回执 → 截图 `screenshots/2026-12-30_07-21-28-763_mail_claim_unconfirmed_original.png`
  + 脱敏全量 OCR 取证，写 `configs/daily-pending.json` 后 `TaskDisabledException` 中止（fail-safe，
  未再发后续输入）。**未实机**：严格模式下「有回执→确认并清除」的成功路径与确认框/浮层文案识别。
- **待核验账本阻止（07:21:58–07:22:02，默认模式 + 残留 pending）**：日志
  `待核验记录阻止操作: 存在未核验的日常操作记录…` 后不发任何输入直接 `TaskDisabledException`；
  人工核对后把 pending 文件移入回收站，本轮结束。
- **未实机**：城市地产里程碑就绪/「可获得奖励」回执（本次 `里程碑就绪=False`）、计划阶段红点、
  `Allow Single Column Extra` 真实 +1 tick、侦探行令严格回执与周经验上限守卫、邮箱一条龙内「已获得」浮层。

- **2026-12-30 晚 邮箱灰置前置判定（离线修复，实机复测待做）**：早间 `Require Claim Confirmation=true`
  失败取证截图显示「领取全部」灰置（附件已领绿色对勾），而当时 `Verify Mail Button State` 默认关，
  脚本仍点击灰置按钮 → 等不到「已获得」浮层 → 严格模式写 pending 并误报 `mail_claim_unconfirmed`。
  脱敏失败截图入库 `ok_templates/daily_mail_gray.png`（保留左下「UID 已隐藏」隐私标注，UID 回归测试白名单）；
  实测按钮底色采样区 V>=140 占比 0.000（采样区最大 V=119），亮起夹具 `daily_mail.png` 为 0.807，
  阈值 0.55/0.25 不变。`tasks/mail.py` 的 `_claim_all_mails` 现无条件先做灰置前置判定：连续两帧稳定灰置
  → 不点击、不写 ActionJournal 直接跳过（严格模式不再误报 `mail_claim_unconfirmed`）；开启
  `Verify Mail Button State` 或 `Require Claim Confirmation` 时非灰置须两帧稳定亮起才点击，未知/闪烁
  不点击、`mail_button_state_unknown` 截图+全量 OCR 失败；两开关都关（默认）时亮起/未知沿用旧默认点击
  口径。回归：`tests/test_mail_states.py`、`tests/test_mail.py`、`tests/test_claim_guard.py` 与
  `tests/test_launcher_page.py`（真 OCR+真像素+UID 脱敏）。**实机复测待做**。

## 变更记录
## 2026-12-29 提权实机（只读）：大地图快速传送 + 主世界 HUD 模板修复

当轮目标是自动收集线索 / 地图快速传送 / 7 个页面骨架任务；实机只跑到大地图部分（使用者收工），线索与骨架未动。
逐轮记录在 `docs/validation.md`。

- **主世界 HUD 模板（已改并经离线回归）**：冷启动 `LauncherTask` 在 `entry_flow_timeout` 失败，失败帧 OCR 已是主世界；
  原因是 `main_world_key_h` 旧 30×31 模板把背景一起裁进去，米色建筑背景下只有 0.67（<0.70），`_is_main_world`
  三项不能全命中（entry flow 用同一判定）。按 12-21 口径重切文字本体 `main_world_key_h` bbox (326,44,22,23)、
  `main_world_key_alt` bbox (1814,94,50,23) 并重新 `generate_templates`；实机帧 `ok_templates/main_world_beige_1229.png`
  三特征 1.000，旧主世界帧 1.000，标题/ESC/待办/大地图等负样本 <0.56。注意 `tests/test_launcher_page.py` 的
  `MAIN_WORLD_FEATURES` 已同步新 bbox；以后改模板必须同步该字典。**修复后未再跑冷启动实机**。
  （2026-12-30 已补验冷启动通过，见下方「2026-12-30 提权实机」节。）
- **入口流程纯等主世界超时降级（`tasks/entry_flow.py` / `tasks/launcher.py`）**：新增 `RESULT_TIMEOUT`；
  `run_entry_flow` 超时时，若没有未核验的领取（`owed_token is None`）、没有登录/月卡/异常页面要人工处理
  （`last_manual_reason == ""`）且上一帧 cue 为 idle，则不再 `_fail_with_evidence`，只记日志返回 `RESULT_TIMEOUT`；
  `LauncherTask._handle_entry_flow` 记告警后交回 `_enter_game` 的 300s 主世界确认（真没进去仍由
  `_raise_enter_game_failed` 截图 + 全量 OCR 报错）。月卡点了没回执、月卡页卡住、登录页点完不动、需人工处理页
  超时继续失败取证；`EntryFlowTask` 调试壳仍对 `RESULT_TIMEOUT` 抛错。这样加载慢/主世界 HUD 未命中只是慢，
  不再在 entry flow 把整次启动判死。根因（H 模板含背景 0.67）见上条。回归 `tests/test_entry_flow.py`（+4 项）与
  `tests/test_launcher_entry_20261221.py`（+1 项）。
- **M 大地图（`map_fast_travel.py` / `map_travel_rules.py`）**：
  - 主世界按 `m` 打开大地图，ESC 关闭回主世界；地图左上角是「<区域名> / 探索度 N%」，**没有「地图」标题**。
    已加 `MAP_EXPLORE_TEXTS = ("探索度",)`：左上角（`cy <= 0.18h`、`cx <= 0.30w`）且含 `%` 也算大地图界面
    （选中图标后左上角探索度不再 OCR）。
  - **地标文字不可点选**：点「联合矿物大厦」OCR 文字中心 (1086,482) 无变化；选点必须点地图图标。
    点活动图标 (1718,142) 打开右侧「电激实验」面板（标题/位置/描述/可获得奖励/消耗精力：30/快速移动 (1576,971,100,34)）。
    `fast_travel_to_waypoint(target_name)` 按名称点击 OCR 地标的路径实机无效/未通过，仅作离线/文字列表地图模式保留。
  - 实机夹具 `ok_templates/map_fast_travel_open_1229.png`（无面板，探索度 2.73%）/ `map_fast_travel_panel_1229.png`
    （电激实验面板）均已涂黑左下 UID/延迟，并在 `tests/test_launcher_page.py` 真 OCR 回归；
    `tests/test_map_fast_travel.py` 加实机 OCR 规则/任务测试（共 12 项）。
  - **2026-12-30 已补验「快速移动」**：思维图钉与「英雄的道路」两条快速移动均实机跑通
    （点击 → 传送回主世界；地图体力 133→134 / 134→135 仅自然恢复），**快速移动不扣精力**；
    「消耗精力：30」是活动进入消耗而非传送费；`MapFastTravelTask.evidence` 上调 `LIVE_PARTIAL`、
    默认仍关闭（详见下方「2026-12-30 提权实机」节）。
- **自动收集线索（`clues_flow.py`）**：本轮未实机覆盖，仍无实机模板/夹具；实机主世界 HUD 右下角可见鼠标左键「抓取」/
  右键「观察」，右键可能进入观察/线索收集界面（待下轮只读确认入口与「寻找线索/结束观察」真实文案/区域）。
- **7 个页面骨架任务**：未改动，仍 `PLANNED`/`visible=False`/默认关闭（`tests/test_flow_skeletons.py` 锁定）；
  其对应页面已由 estate/signin/roam/detective_pass/coffee_flow/vine_flow 等其他流程实机覆盖，骨架仍未接 `read_view()`。


改动行为/约定时在提交信息里写清「做了什么 / 为什么」。
