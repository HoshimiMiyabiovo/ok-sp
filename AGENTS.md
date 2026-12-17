# AGENTS.md

本文件是本仓库的长期约定，所有改动（含 AI 代理）必须遵守。

## 项目概况

- 白银之城（Silver Palace，乐元素，进程 `SilverPalaceClient-Win64-Shipping.exe`）自动化，基于 ok-script 3.0.13。
- Python 一律使用项目解释器 `.venv\Scripts\python.exe`（3.12）。
- 任务代码在 `tasks/`（在 `config.py` 的 `onetime_tasks` 注册），测试在 `tests/`；
  触发任务（`tasks/combat/auto_combat.py` 的 `AutoCombatTask`）在 `trigger_tasks` 注册。
- 本工程目前只有启动链路 + 第一个最小日常 `TodoDailyTask`（待办事项/城中漫游领取）
  + 自动战斗**框架**（`tasks/combat/`，仿 ok-ww，默认关闭、读屏扩展点未实机校准）。
  其余日常/战斗流程不要猜按钮坐标或放宽判定。

## 运行环境（必须）

- 整条启动链是提权进程：安装根 `Launcher.exe` 是 asInvoker 引导壳，内部 `ShellExecuteExW + runas`
  拉起版本目录里 requireAdministrator 的 `SilverPalaceLauncherCN.exe`。
  非管理员进程对提权窗口的抓帧/点击会被 UIPI 静默拒绝（表现为「点了没反应」而不是报错）。
- GUI 与开发用 MCP 运行时都必须以管理员启动；`start_gui.py` 会自动请求 UAC。
- 开发 MCP：`.venv\Scripts\python.exe start_mcp.py`（同样需要提权），连接信息在 `logs/mcp/connections/`。
- 任务入口统一预启动：`tasks/launcher.py` 的 `AutoStartGameTask` 以 `enable_after_start` 注册，
  任何任务启动都会先检查游戏进程，不存在时调 `LauncherTask.run()` 走启动器链路，失败会禁用同批任务。
  `config.py` 的 `windows.start_exe` 保持 `False`（框架直启 exe 会绕过启动器的版本检查/更新/登录）。

## 启动器是两层进程（取证结论，勿改回去）

- 要等的是 **`SilverPalaceLauncherCN.exe`**（版本目录里、requireAdministrator、窗口标题「白银之城」），
  不是安装根的 `Launcher.exe`（0.2s 自己退出的引导壳）。
- `SilverPalaceMonitorCN.exe` 是启动器子进程，`SilverPalaceClient.exe` 是 UE 引导壳，
  **都不是游戏本体**；游戏进程只认 `SilverPalaceClient-Win64-Shipping.exe`。
- 同一台机器可能装着别的启动器；进程判定按 exe 路径前缀限定在本站安装根，窗口匹配用标题正则。

## 窗口交互与抓帧

- 启动/设备准备阶段必须保持 `PostMessage`：后台也能抓帧，无窗口冷启动时框架取首帧不会死等前台。
  `config.py` 顶层 `windows.interaction` 只列 `["PostMessage"]`，并在导入时把
  `configs/devices.json` 里记住的 `Pynput` 重置回 `PostMessage`（框架 `set_interaction`
  在配置值已相同时会跳过切换）。
- 游戏内/启动器点击必须用 `Pynput` 真实输入，且窗口必须前台：后台时 `should_capture()` 为 False，
  既不抓帧也不点击。`ensure_capture` 的 `windows.interaction` 只能传字符串，传列表会把列表写进
  `win_interaction_class`，后续 `isinstance` 直接崩。
- **点「开始」前必须等交互实例真的换成 Pynput**（`_ensure_real_input`）：`set_interaction` 只换
  「待用类」，真正干活的实例由 RefreshAdb 线程异步替换；抢在切换前点击会走 PostMessage，
  Qt 启动器完全不响应。
- **点完必须验证生效**：20s 内游戏进程出现、或启动器窗口自己隐藏才算点进去；没有就重点，
  最多 3 次；启动器正在更新（右下「更新中/下载中」）时不许重复点。
- **进程级等待不能用 `self.sleep`**：Pynput 下窗口不存在时 `TaskExecutor.sleep` 只在前台计时，
  会永久阻塞。`launcher.py` 统一用 `_safe_sleep`（`executor.check_enabled()` + `time.sleep`），
  并覆盖了 `BaseTask.sleep`，让 `click(..., after_sleep=)` 也走同一实现。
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
- 游戏已在运行 ≠ 已在主世界（2026-12-17 实机暴露）：GameAuto 的 prelaunch 流程刚拉起客户端时
  还在「正在编译着色器」等加载页，既没有标题页文案也没有主世界 HUD；旧实现 `optional=True` 一见
  没有标题页就返回 False，接着 60s 主世界确认直接超时失败。现在 `_handle_title_screen(optional=True)`
  先 `_main_world_confirmed()`（主世界 HUD 全命中才快速跳过），否则照常等标题页/待唤醒菜单/更新弹窗
直到 `Title Screen Timeout`；`_enter_game` 里点过标题页（`title_handled=True`）按新启动给 300s
主世界预算，只有快速跳过才用 60s。

## 输入守卫、待核验账本与隐私（2026-12-18）

- 所有游戏内/启动器输入必须经过 `GameTaskBase` 的输入守卫（`_authorize_input` / `click` /
  `send_key` / `send_key_down`；启动器 `pynput_slow_click` 前也要先 `_authorize_input`）：任务未停止/未暂停、
  窗口在前台、窗口句柄+PID+客户区尺寸与 `_capture_window_identity()` 记录一致、用户未按 Ctrl/Alt/Shift/Win
  或鼠标键。任何一项无法确认都抛 `TaskDisabledException` 拒绝输入；`send_key_up` 故意不拦截，保证能松开按键。
  不许绕过 `_authorize_input` 直接用裸 pynput/框架 interaction 发输入。
- 领取/消耗动作必须接 `ActionJournal`（`tasks/framework/journal.py` → `configs/daily-pending.json`）：
  `TodoDailyTask` 每次「领取」、`MailDailyTask`「领取全部」、`StaminaTask`「进入历练」点击前 `_begin_claim`
  写 pending，画面确认回执后 `_confirm_claim`，失败/异常 `_mark_claim_uncertain` 保留。存在 pending（含损坏
  文件）时三个任务在 attach/输入前就拒绝；清除只靠人工核对到账后删文件，脚本不自动清除。邮箱默认口径见
  README（无回执但仍停在邮件页按幂等放行；`Require Claim Confirmation=true` 时无回执保留 pending 并失败）。
- 保存截图必须经 `GameTaskBase.screenshot` 的 `mask_private_frame`（左下 UID/延迟、左上头像/昵称、右上账号区；
  识别帧不变）；失败取证的 OCR 文本用 `scrub_text` 写日志；新增诊断输出也要先脱敏。
  `tools/check_hygiene.py` 是仓库隐私门禁（CI 跑 `--history`）：不要提交本机绝对路径、`C:\Users`、UID 标签
  或超限大图；`ok_templates/`、`assets/templates/` 是有意入库的脱敏模板白名单。
- 启动链：僵尸客户端进程默认只检测并明确报错（`Clean Zombie Processes` 默认 `False`，打开才终止）；
  发现多个有效游戏窗口直接停止；`Allow TapTap Shortcut` 只在官方启动器路径无法解析且未配置 `Launcher Path`
  时兜底；`Manual Action Texts` 默认留空，不许凭猜测填写登录/验证码/协议文案（先实机截图取证）。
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
- 接游戏内其他日常/战斗流程之前，仍须由使用者确认对应 ACE 风险与边界；不许默认照搬其他游戏的
  点击链，更不许尝试绕过/暂停反作弊服务。自动战斗框架同样受此约束：默认关闭与离线测试不等于
  已获准在 ACE 保护的游戏进程内发战斗输入，启用前必须由使用者单独确认。

## 自动战斗框架（仿 ok-ww，默认关闭）

- 代码在 `tasks/combat/`：`character.py`（`BaseChar`/`CharType`/`SwitchPriority`，`TEAM_SIZE=4`）、
  `char_registry.py` + `characters.py`（角色注册与头像模板识别）、`custom_team.py`
  （4 人队自定义队伍包）、`base_task.py`（`BaseCombatTask` 切人投票/切换执行/freeze 计时/读屏扩展点/
  `react_to_flash()` 红黄闪光反应）、`auto_combat.py`（`AutoCombatTask(TriggerTask)` 主循环）、
  `hotkeys.py`（`Combat Hotkey` 全局配置）、`flash_detector.py`（红黄十字闪光检测器）。
- `AutoCombatTask` 默认 `_enabled=False`；`Combat Features` 清空时 `in_combat()` 恒 False（默认是
  视频取证的 `combat_player_hp_bar,combat_player_hp_diamonds,combat_skill_e,combat_ultimate_q`，
  源图 `ok_templates/combat_hud.png`，任一命中即入战；敌人血条不能单独当入战判据）；
  `action_available()`/`get_switch_gauge()` 默认返回保守值（False/0）；`get_team_state()` 已按
  1080p 队伍轮盘帧标定（头像模板命中才返回 True，未注册/未命中仍 False）。
  **未实机校准前不会对游戏发送战斗输入**。不要为了「跑通」把默认值改成乐观 True 或猜坐标/键位。
- `Combat Hotkey` 默认：E=战技 / Q=绝技 / F=处决（`Execute Key=f`，F 也兼交互/钩锁）/
  Shift=闪避 / 右键化解（`Parry Key=right`，走鼠标 `click(key="right")`）/中键锁定（配置预留）/
  `Switch Keys=1,2,3,4`；`Extra Key=r` 仍未取证仅占位。实机复核前不要凭键位猜测改默认。
- 红黄闪光（2026-12-16 公测 1080p 视频逐帧取证，B 站二压阈值需实机微调）：黄光约 3 帧 0.10s →
  右键「化解」，红光约 4 帧 0.13s → Shift「闪避」；需约 30fps 逐帧抓帧、首帧按键。检测器排除
  顶部/底部/左下轮盘/右下技能 HUD 后按 HSV 颜色 + 13px 横/竖带覆盖率/占比门槛 + 相对上一帧颜色
  像素突增判定。视频取证夹具在 `ok_templates/combat_*.png|jpg`（入库前 UID/水印已涂黑）。
- 实机满弹药（2026-12-17 实机帧 `ok_templates/combat_hud_full_ammo.png`，1919x1079）：主角（女侦探）
  HUD 六格弹药全亮，模板特征 `combat_player_ammo_full` 只标六格全亮矩形 (800,955,109,22) 与
  `BaseCombatTask.is_player_ammo_full()`（配置 `Ammo Full Feature`，阈值复用 `Combat Feature Threshold`）
  只作资源读屏，**不要**塞进 `Combat Features` 入战判定；半满/空弹中间态尚未取证，禁止凭亮度猜剩余格数。
  该实机帧上视频取证的 `combat_skill_e` / `combat_ultimate_q` 不命中（E/Q 图标随实机状态变化），
  实机技能读屏仍需补帧定标，不能把视频特征当实机已校准。
- 实机主角能量条（2026-12-17 实机帧 `ok_templates/combat_hud_energy_full.png` 满 / `combat_hud_energy_partial.png` 半）：
  HP 条上方的能量条（重力势能），满时条全亮且 E 键上方出现 HOLD；模板特征 `combat_player_energy_full`
  只标能量条满矩形 (786,978,346,14)，读屏扩展点 `BaseCombatTask.is_player_energy_full()`（配置
  `Energy Full Feature`，阈值复用 `Combat Feature Threshold`），同样不参与入战判定。`Detective` 轴只在
  能量条满且 `skill_available()` 时发强化长按 E；半能量/空能量禁止发强化长按 E，也不凭亮度猜百分比。
  独立正样本 `combat_hud.png`（视频满能量帧 0.758），半能量/空能量/脱战/主世界均不命中。
- 角色头像与队伍识别（2026-12-17 实机 1080p 轮盘取证）：`ok_templates/party_hud.png`（左下 UID/延迟已涂黑）
  标注 `char_detective`/`char_lorin`/`char_afu`/`char_cordelia` 与 `party_slot_badge`（非当前位数字键角标），
  经 `generate_templates` 导出；`characters.py` 注册四角色（侦探（女）主C；劳伦/阿芙/考狄莱副C）；
  `char_registry.CHAR_MATCH_THRESHOLD=0.70`（0.6 会在菜单/历练页误匹配：实测真命中≥0.79、误匹配≤0.66）；
  `BaseCombatTask.get_team_state()/char_box()` 按四槽位比例（顶部=1 当前位/左=2/底=3/右=4）识别，
  `party_hud.png`、`daily_training_open_prompt.png`、`combat_hud_full_ammo.png` 4 人全中，`main_world.png`
  3 人；当前位按「已命中且无角标」判定（现有帧当前位都在顶部，切换后的高亮/角标位置仍需实机复核），
  菜单/历练页负样本全部不命中。
- 内置角色轴在 `tasks/combat/chars/`（detective/lorin/afu/cordelia，按 docs 调研轴、有界循环；满弹药/满能量条
  读屏已定标，Detective 强化长按 E 受能量条满 + `skill_available()` 双重门控；势能数值、电锯速度、技能 CD、
  处决/化解提示未校准前按 `action_available` 门控，仅普攻与长按左键直接出手），离线测试
  `tests/test_combat_chars.py`（含按键被吞、切换超时、战斗检测失效、能量不满不发强化长按 E 等故意失败用例）。
- 实机校准顺序：确认 ACE 口径 → 截图定标战斗状态模板、队伍头像栏/当前角色高亮、技能 CD、
  切换槽（坐标用比例，1080p/2K 同一帧读数一致）→ 覆写 `BaseCombatTask` 读屏扩展点并注册角色
  → 写角色轴/自定义队伍包 → 最后在 GUI 启用。新页面/新判定先落 `ok_templates/` 夹具 + 回归。
- 角色轴要求：每个 `while` 必须有时间上限；用 `BaseChar` 的 `click_skill(time_out=...)`/
  `hold_skill(duration)`（长按 E 战技）/`click_ultimate()`/`execute()`（F 处决）/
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
- 领取后的界面尚未实机取证：实机跑完按现场截图校正；新页面先落 `ok_templates/` 夹具 + 回归
  （入库前涂掉 UID/昵称），再接流程。
- `StaminaTask`（清体力/开启历练副本）：主世界 → ESC → 待办事项 → 历练页签 → 日常筹备 →
  实战锻炼「前往」→（地图页「快速移动」或直接传送）→ 走到沙漏边缘出现「开启历练」提示 →
  按 F → 「实战锻炼」详情页 → 「进入历练」→ 确认副本内 HUD（「击败所有敌人」）。
  只负责「开启副本」：进入副本后任务即结束，战斗/结算/「再来一次」与主动离开副本尚未自动化。
  走位用小步长（`Approach Step Seconds` / `Max Approach Steps`），提示没出现就原路后退找回，
  仍找不到就截图 + 全量 OCR 失败取证；不许凭坐标盲点。
- 邮箱领取（`tasks/mail.py`，`TodoDailyTask` 默认带上）：ESC → 邮件图标 →「领取全部」→ ESC 回主世界；
  比例/重试/强校验口径见文件 docstring。2026-12-17 实机：点「领取全部」弹「已获得」奖励浮层
  （底部「点击空白区域关闭」，`ok_templates/daily_mail_reward.png`）盖住邮件页——识别到「已获得」
  记 `reward` 并由 `_close_reward_overlay()` 点底部提示处（或比例空白点）关掉再验邮件页；
  已领完再点不弹浮层，按默认口径继续（识别不到确认框/提示只记日志）。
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
- 禁止用 UID 水印、账号信息、构建号做状态判定；过场剧情/菜单/加载页不算进入主世界。
- 判定失败必须保存截图 + 全量 OCR 后报错，不允许放宽口径凑成功。

## 素材与隐私

- 截图、OCR 文本、日志可能含 UID/昵称/充值等个人信息：`logs/`、`screenshots/`、`cache/`
  全部不提交（见 `.gitignore`）。
- 模板源图放 `ok_templates/` 并写进 `ok_templates/coco_annotations.json`，
  用 `FeatureSet.generate_templates` 导出到 `assets/templates/`；**不要手裁运行时 PNG 代替模板管线**。
- 游戏截图入库前必须涂掉 UID/昵称/延迟等个人信息（见 `ok_templates/main_world.png` 左下角涂黑区），
  回归测试断言夹具里 OCR 不出 UID。
- 不提交本机绝对路径（`Launcher Path` 之类留空或放 `configs/*Task.json`，后者已被忽略）。

## 测试

- 纯逻辑用 `unittest` + `unittest.mock`：进程匹配、exe 路径前缀消歧、启动器路径解析顺序、
  initial config 约定（不含机器路径）等。
- 自动战斗框架离线测试在 `tests/test_combat.py`：用 FakeTask 控制画面/输入状态，覆盖 4 人队、
  切人投票、切换成功/超时/无候选、按键被吞、右键化解/Shift 闪避热键、角色阵亡、任务停用、
  战斗检测失效熔断、自定义队伍包校验/热重载；红黄闪光检测在 `tests/test_combat_detection.py`
  （取证帧正负样本 + 突增过滤）。
- 截图/识别测试用 `ok.test.TaskTestCase` + `ok_templates` 里的整图，并在有正负样本时都断言；
  入战 HUD / 满弹药 / 满能量条模板回归并入 `tests/test_launcher_page.py` 的单一 `LauncherHomePageTest` 类
  （该文件不能另建第二个 `TaskTestCase` 子类）；满弹药特征用 `combat_hud_full_ammo.png` 与副本内 HUD 帧
  `daily_training_combat.png` 做正样本、视频 2/6 弹药帧 `combat_hud.png` 与脱战/主世界做负样本；
  满能量条特征用 `combat_hud_energy_full.png`（0.95+）与视频满能量帧 `combat_hud.png`（0.758）做正样本、
  半能量帧 `combat_hud_energy_partial.png` 与空能量帧（`combat_hud_full_ammo.png`/`daily_training_combat.png`）
  及脱战/主世界做负样本。
- 跑法：`.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v`。
  新增安全测试：`test_input_guard.py` / `test_privacy.py` / `test_process_guard.py` / `test_claim_guard.py` /
  `test_launcher_safety.py` / `test_taptap.py` / `test_wgc_compat.py` / `test_robust_vision.py` / `test_hygiene.py`；
  全量测试需保持离线、不向真实游戏发输入。CI（`.github/workflows/test.yml`）在 windows-latest + Python 3.12
  跑全量离线测试 + `tools/check_hygiene.py --history`。新页面实机验证按 `docs/validation.md` 的验证单记录。

## 借鉴机制层与页面骨架（2026-12-17，默认禁用）

- 参考另外三个第三方 ok-sp 项目的**设计口径**（不搬坐标/模板），补了 `tasks/framework/`
  （evidence / journal / frame_gate / orchestrator / reward_cycle，纯逻辑不碰游戏输入）、
  判定规则（`estate_rules` / `sign_rules` / `detective_rules`）和页面骨架
  （`flow_modules.py` / `flow_modules_extra.py`）。只读核验 `tasks/inspection.py` 可直接使用。
- **红线不变**：页面骨架默认 `启用Xxx=False`、`evidence=PLANNED`，坐标配置项留空就拒绝点击；
  编排器只自动执行实机验证过的模块，未取证模块标 NOT_IMPLEMENTED 且不发输入。不许为了「跑通」
  把默认证据等级调高、猜坐标或放宽回执判定。
- `configs/daily-pending.json` 是 pending 账本（已在 `.gitignore` 中忽略）。只要该文件存在，任何模块都不得自动
  输入；清除是人工核对后删文件，脚本永不自动绕过。
- 判定规则与机制层的单测在 `tests/test_borrowed.py`（19 个），用 `os.makedirs` 自建临时目录
  （避开沙箱 mkdtemp 的 0700 坑）；全量 `unittest discover` 当前 373 个测试通过。
- 要启用某模块按校准顺序：确认 ACE 口径 → 实机截图夹具 → 补坐标/文案配置 → 单模块手跑 →
  调高证据等级/开关。骨架只保证「结构正确、回执可核、失败不重试」，不等于拿来即跑。

## 变更记录

改动行为/约定时在提交信息里写清「做了什么 / 为什么」。
