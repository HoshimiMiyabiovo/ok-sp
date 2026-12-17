# ok-sp

《白银之城》（Silver Palace）的自动化脚本工程，基于 [ok-script](https://github.com/ok-oldking/ok-script) 构建（ok-script 3.0.13 / Python 3.12）。

> **状态：启动链路 + 第一个最小日常（2026-12-17 已提权实机跑通整链，见下方 2026-12-17 条目）。**
> 2026-12-14 全球公测当天建立。当前能力：经官方启动器拉起游戏并确认进入主世界；
> 2026-12-15 接入第一个日常 `TodoDailyTask`「待办事项日常」——主世界按 ESC → 待办事项 →
> 城中漫游页签 → 领取可见的「领取」奖励 → ESC 退回主世界（只点「领取」，不点「前往/进行中」、
> 不滚动、不切页签）。战斗/体力等其余界面均未取证，宁缺毋滥。
> 实机校准：启动器主页 `ok_templates/launcher_home.png` 右下角金色「开始游戏」能被 onnxocr
> 精确识别、点击点落在按钮内，右下角更新区不误报；标题页 `ok_templates/title_screen.png` 的
> CLICK TO START（OCR 识别成 `CLICKTOSTART`）定位到文案框内；主世界 `ok_templates/main_world.png`
> （UID/延迟已涂黑脱敏）上三个 HUD 键位提示 `main_world_key_h`（左上 H）、`main_world_key_alt`
> （右上 Alt）、`main_world_key_tab`（右下 Tab）同时命中（阈值 0.70）；ESC 菜单
> `ok_templates/esc_menu.png`（头像/昵称、UID 已涂黑）与待办事项 `ok_templates/daily_todo.png`
> （UID 已涂黑）上主世界特征都不命中，两页各自的入口/页签/「领取」按钮 OCR 已回归
> `tests/test_launcher_page.py`；待办事项「历练」的四个分类页都有整图夹具（`daily_training.png`
> 日常筹备、`daily_training_potential.png` 潜质探索、`daily_training_technique.png` 手法积累、
> `daily_training_core.png` 重案回顾，UID 均已涂黑），关卡名/材料名/体力/「前往」OCR 与分类互斥
> 矩阵已回归，副本清单（17 个副本：分类/名称/材料/体力/网格布局）见 `tasks/training_dungeons.py`；
> 点关卡「前往」后游戏自动切到地图并设好传送点，右侧显示所选关卡详情（消耗精力、可获得奖励、
> 「快速移动」），该页面夹具 `daily_training_map.png`（UID 已涂黑）与标记 OCR 已回归；
> 可配置关卡/刷本流程尚未实现。标题页与待办事项日常在 ACE 保护的游戏进程内，使用者已确认 ACE
> 口径并自担风险；（2026-12-17 已由提权脚本实机跑通整链，见下方条目）。
> 2026-12-16 新增自动战斗框架 `tasks/combat/`（仿 ok-ww：BaseChar / BaseCombatTask / AutoCombatTask /
> 自定义队伍包）。**默认关闭且读屏扩展点未校准**；未配置 `Combat Features`、未覆盖读屏扩展点前
> 不会对游戏发送任何输入。战斗内启用前仍需使用者确认 ACE 口径并完成实机校准。
> 首跑前请读「首次实机校准」。
>
> 2026-12-16 实机 1.0.0.28 两个启动期界面已由 `LauncherTask` 处理：① 首启热更完成后游戏内弹
> 「提示 / 更新已完成，请重新启动游戏 / 确认」（`ok_templates/update_restart_dialog.png`），
> 确认按钮必须 Pynput 平滑移动 + 悬停 + 按住 0.15s 才点得中，点完等旧客户端退出、新 PID 出现后
> 重新 `_attach_game()`；② 标题页改为双态：初次只有 LOGO + 右侧菜单（公告/设置/登出/修复/退出，
> `ok_templates/title_screen_idle.png`），点一下画面中部 (960,660@1080p) 才出现 CLICK TO START。
> 两页夹具 OCR 与重试门控已回归 `tests/test_launcher_page.py`、`tests/test_launcher.py`。
>
> 2026-12-16 新增「清体力」`StaminaTask`（手动试跑取证，**整链未由脚本实机跑过**）：
> 主世界 ESC → 待办事项 → 「历练」页签 → 「日常筹备」→ 实战锻炼卡片「前往」→（地图详情页
> 「快速移动」）→ 主世界传送点 → 小步往前走到沙漏边缘出现「F 开启历练」→ 按 F 弹出「实战锻炼」
> 详情页 → 点「进入历练」→ 确认副本内 HUD（顶部倒计时 +「击败所有敌人：0/10」）。
> 新增夹具 `daily_training_goal.png`（历练落点）、`daily_training_open_prompt.png`（开启历练提示）、
> `daily_training_dialog.png`（实战锻炼详情页）、`daily_training_combat.png`（副本内 HUD），
> 识别回归见 `tests/test_launcher_page.py`，逻辑回归 `tests/test_stamina.py`。
> 只负责「开启副本」：战斗/结算/「再来一次」循环与主动离开副本尚未自动化。
>
> 2026-12-17 新增实机战斗 HUD 满弹药夹具 `ok_templates/combat_hud_full_ammo.png`（1919x1079，
> 左下 UID/延迟已涂黑）：主角（女侦探）血条上方六格弹药全亮，新增模板特征
> `combat_player_ammo_full`（bbox (800,955,109,22)）与读屏扩展点 `BaseCombatTask.is_player_ammo_full()`
> （配置 `Ammo Full Feature`，阈值复用 `Combat Feature Threshold`；留空/未命中 = False）。
> 该特征只读资源，不参与 `Combat Features` 入战判定（半满/空弹不代表离战）。同一实机帧上
> `combat_player_hp_bar`（0.814）/`combat_player_hp_diamonds`（0.954）命中，但视频取证的
> `combat_skill_e` / `combat_ultimate_q` 不命中（实机 E/Q 图标与视频帧不同），技能/大招读屏
> 仍需实机补帧校准；视频的 2/6 弹药帧 `combat_hud.png` 作半满负样本，副本内 HUD 帧
> `daily_training_combat.png` 作独立满弹药正样本。
>
> 2026-12-17 新增实机主角能量条（重力势能）满/半状态夹具：`ok_templates/combat_hud_energy_full.png`
> （1917x1079，能量条全亮且 E 上方出现 HOLD、2/6 弹药）与 `combat_hud_energy_partial.png`
> （1915x1079，能量条约 40%、4/6 弹药），左下 UID/延迟均已涂黑。新增模板特征
> `combat_player_energy_full`（bbox (786,978,346,14)）与读屏扩展点 `BaseCombatTask.is_player_energy_full()`
> （配置 `Energy Full Feature`，阈值复用 `Combat Feature Threshold`；留空/未命中 = False）。
> `Detective` 轴只在能量条满且技能可用时发强化长按 E（半能量/空能量不发）。验证：实机满能量帧 1.000，
> 视频满能量帧 `combat_hud.png` 0.758（独立正样本）；实机半能量帧、空能量帧
> （`combat_hud_full_ammo.png` / `daily_training_combat.png`）、脱战/主世界均不命中；能量条不做百分比判断。
>
> 2026-12-17 实机 1080p 队伍轮盘（`ok_templates/party_hud.png`，左下 UID/延迟已涂黑；与 `main_world.png`、
> `daily_training_open_prompt.png`、`combat_hud_full_ammo.png` 交叉验证）标定 4 个槽位（顶部=1/当前位、
> 左侧=2、底部=3、右侧=4）并标注头像模板 `char_detective` / `char_lorin` / `char_afu` / `char_cordelia`
> （另加非当前位数字键角标 `party_slot_badge` 判定当前位）。`characters.py` 注册四角色：侦探（女，5★
> 重力·直伤主C，main）、劳伦（4★ 电激·谐振压制）、阿芙（4★ 燃烧·副C）、考狄莱（4★ 燃烧·直伤压制）；
> `BaseCombatTask.get_team_state()` / `char_box()` 用 1080p 比例框做头像识别（`CHAR_MATCH_THRESHOLD=0.70`；
> 0.6 会在菜单/历练页误匹配，实测真命中≥0.79、误匹配≤0.66）。每人战斗轴已写入 `tasks/combat/chars/`
> （依据 `docs/silver_palace_combat_rotations.md`，有界循环；资源条/技能 CD/处决提示读屏未校准前
> 技能/大招/处决/化解都受 `action_available` 门控，只普攻与长按左键直接出手），离线测试
> `tests/test_combat_chars.py`。`AutoCombatTask` 仍默认关闭；切换后当前位高亮/角标位置、技能 CD、切换槽
> 与 ACE 口径仍需实机确认后才能启用。
>
> 2026-12-17 **提权实机跑通（1.0.0.28 热更首启 → 1.0.0.31）**：① GameAuto 的 `SilverPalaceLauncher`
> 前置流程实机通过（拉安装根 stub → 模板点启动器「开始游戏」→ 客户端进程出现，18.1s）；② ok-sp
> `LauncherTask` **冷启动整链**实机通过（注册表定位启动器 → 等 `SilverPalaceLauncherCN.exe` 窗口 →
> OCR「开始游戏」点击 → 等客户端 → 标题页待唤醒点击唤醒 → CLICK TO START → 主世界 HUD 全命中，104.6s）；
> ③ `TodoDailyTask` 实机完成「待办事项 → 城中漫游领取 1 项 → ESC 回主世界 → ESC → 邮件图标 → 邮件页
> 「领取全部」→「已获得」奖励浮层点空白关闭 → ESC×2 回主世界」并在修复后复跑通过（已领完再点
> 「领取全部」不弹浮层，按默认口径继续）；④ 只读 `ScreenReadTask`（17 个文字块）/ `DailyInspectionTask`
> （主世界四模块全「未确认」）与禁用骨架 `EstateIncomeTask`（未配置坐标 → 拒绝点击跳过）实机跑通。
> 实机暴露并修掉四处问题：游戏已在运行但还在编译着色器/加载时 `_handle_title_screen(optional=True)`
> 一见没有标题页就跳过 → 60s 主世界确认超时（改为先确认主世界、否则照常等标题页；点过标题页后
> 主世界预算 300s）；「领取全部」后的「已获得」奖励浮层（新夹具 `ok_templates/daily_mail_reward.png`，
> 识别后点底部「点击空白区域关闭」回邮件页）；`AutoCombatTask` 配置直接带 `_enabled=true` 启动时
> `_reset_combat_on_run` 未初始化 AttributeError；只读巡检任务没先 `_attach_game()` 时新进程拿不到画面。
> **自动战斗输入仍默认关闭、本次未启用**（等使用者单独确认 ACE 口径）。

## 环境要求

- Windows 10 2004+ / Windows 11（WGC 采集）
- Python 3.12（ok-script 3.0.13 要求 ≥3.11）
- 游戏：白银之城 PC 版（乐元素官方启动器）。**必须以管理员运行本工程**：
  安装根的 `Launcher.exe` 是 asInvoker 引导壳，内部用 `ShellExecuteExW + runas`
  拉起版本目录里 requireAdministrator 的 `SilverPalaceLauncherCN.exe`，整条链是提权进程。
- 分辨率：16:9，推荐 1920×1080（最低 1280×720）

> ⚠️ **反作弊**：客户端目录带腾讯 ACE（`AntiCheatExpert`，含内核驱动 `ACE-BASE.sys`）。
> 点启动器「开始游戏」发生在启动器窗口（Qt 应用）上；进程起来后的标题页「CLICK TO START」
> 以及待办事项日常的 ESC/菜单点击/读图 OCR 都在 ACE 保护的游戏进程内，2026-12-15 使用者已确认
> ACE 对合成输入/读图/OCR 的检测口径并自担风险，允许脚本执行这些操作。其他日常/战斗流程未接入，
> 接入前仍需单独确认；自动战斗框架默认关闭、只完成离线框架与测试，**未对游戏发出过任何战斗输入**，
> 启用前需使用者单独确认 ACE 口径；不许尝试绕过或暂停反作弊服务。

## 快速开始

```powershell
cd ok-sp
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -U pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

两种启动方式（都要以管理员身份运行，或从已提权的终端启动）：

| 方式 | 命令 | 用途 |
| --- | --- | --- |
| GUI | `.venv\Scripts\python.exe start_gui.py` | 选窗口、改任务配置、手跑任务；非管理员会自动弹 UAC |
| MCP（无界面） | `.venv\Scripts\python.exe start_mcp.py --port 8765` | 供 AI/外部程序调用；连接信息在 `logs/mcp/connections/` |

首次运行在 GUI 里选一次游戏窗口，`configs/devices.json` 会记住窗口句柄（已被忽略，不提交）。

> 提示：pip 解析/下载慢时可以用 uv 装同一个环境（本机实测 45s）：
> `uv pip install --python .venv\Scripts\python.exe -r requirements.txt`。两种装法结果一致，
> `requirements.txt` 仍是唯一依赖清单。

## 启动链路（取证结论，来自 game_auto 的静态取证）

```text
<安装根>\Launcher.exe                          asInvoker 引导壳：ShellExecuteExW + runas，拉起真启动器后自己退出
  └─ <安装根>\<版本>\SilverPalaceLauncherCN.exe  requireAdministrator，Qt 启动器，窗口标题「白银之城」
       └─ SilverPalaceMonitorCN.exe               启动器子进程，不是游戏本体
<安装根>\Silver Palace\SilverPalaceClient.exe        UE 引导壳，拉起 Shipping 后退出
  └─ Silver Palace\SilverPalace\Binaries\Win64\SilverPalaceClient-Win64-Shipping.exe  真客户端（本工程的 GAME_EXE）
```

因此 `tasks/launcher.py` 里：

- 等的是 **`SilverPalaceLauncherCN.exe`**（界面进程）与 **Shipping 客户端**，
  不是 0.2s 就退的引导壳 `Launcher.exe`，也不是 `SilverPalaceClient.exe` / `SilverPalaceMonitorCN.exe`。
- 点「开始」之前在启动器窗口上走 `ensure_capture` + `_ensure_real_input`：
  Qt 启动器对 PostMessage 注入不响应，必须等交互实例真的换成 Pynput。
- 点完 20s 内验证生效（游戏进程出现或启动器窗口隐藏），最多 3 次；
  启动器右下角出现「更新中/下载中」时不重复点。
- 进程起来后客户端停在标题页「CLICK TO START」（OCR 识别成 `CLICKTOSTART`），
  LauncherTask 会找到它用 Pynput 点一下，并确认标题页消失（最多 3 次，每次 20s 验证）；
  游戏已在运行时（可能早就在加载/主世界）不强制要求标题页。

## 目录结构

```text
ok-sp/
├── config.py                 # ok-script 配置入口（游戏名、exe、采集/交互方式、OCR、任务注册）
├── start_gui.py              # GUI 入口（自动请求 UAC）
├── start_mcp.py              # MCP 无界面入口
├── requirements.txt
├── configs/                   # GUI 与任务配置（运行时生成，多数不提交）
├── configs/custom_teams/      # 自定义队伍战斗代码包（个人轴，不提交）
├── tasks/launcher.py          # LauncherTask（启动链路）+ AutoStartGameTask（任务前自动拉起）
├── tasks/game_base.py         # 公共抓帧/输入基类：InputGuard、窗口指纹、ActionJournal 接线、隐私脱敏、模板兜底
├── tasks/input_guard.py       # 每次输入前的只读守卫（停止/前台/窗口身份/用户按键）
├── tasks/privacy.py           # 保存截图身份区遮罩 + OCR UID/长数字清洗
├── tasks/process_guard.py     # 僵尸客户端进程识别/清理（默认只报告，配置打开才结束）
├── tasks/taptap.py            # TapTap 桌面快捷方式校验与兜底启动
├── tasks/wgc_compat.py        # Windows 10 19041–20347 的 WGC 激活探针补丁
├── tasks/robust_vision.py     # 原始匹配优先的亮度/缩放稳健兜底
├── tasks/stamina.py           # StaminaTask（清体力：待办事项→历练→实战锻炼→快速移动→开启历练→进入历练）
├── tasks/mail.py              # MailClaimMixin + MailDailyTask（邮箱：ESC→邮件图标→领取全部→退回主世界）
├── tasks/combat/              # 自动战斗框架（characters / character / char_registry / custom_team / base_task / auto_combat / hotkeys / flash_detector）
├── tasks/framework/           # 借鉴机制层（evidence / journal / frame_gate / orchestrator / reward_cycle，纯逻辑）
├── tasks/inspection.py        # 只读核验任务（整窗 OCR / 按模块巡检，不点击）
├── tasks/estate_rules.py      # 城市地产回执判定（余额增量/冷却/里程碑，纯逻辑）
├── tasks/sign_rules.py        # 签到 7 格状态机 + 漫游足迹五档判定（纯逻辑）
├── tasks/detective_rules.py   # 侦探行令页签/经验自洽判定（纯逻辑）
├── tasks/flow_modules.py      # 地产/签到/漫游足迹页面骨架（默认禁用，坐标走配置）
├── tasks/flow_modules_extra.py# 侦探行令/咖啡/红藤/旅馆页面骨架（默认禁用）
├── tests/                     # 纯逻辑单测（进程匹配 / 路径解析 / 配置约定 / 战斗框架 / 借鉴机制离线干跑）
├── ok_templates/              # 整图 + coco_annotations.json（模板源，generate_templates 的输入）
├── assets/templates/          # generate_templates 生成的特征切片（运行时用）
├── ok_tasks/                  # 自定义脚本任务
├── tools/check_hygiene.py     # 仓库隐私/大图/本地路径体检（可 --history）
├── docs/validation.md         # 实机验证单模板与当前状态
├── .github/workflows/test.yml # CI：离线单测 + 隐私体检
├── logs/ screenshots/ cache/  # 运行时产物（不提交）
└── AGENTS.md                  # 长期约定（提权、交互、ACE、取证与测试）
```

## 任务与配置

| 任务 | 说明 |
| --- | --- |
| `LauncherTask`「启动游戏」 | 定位启动器 → 拉起 → 等界面 → 点开始 → 等客户端进程 → 点标题页 →（可选）主世界 HUD 确认 |
| `AutoStartGameTask`「自动拉起游戏」 | `enable_after_start`：任何任务前检查，游戏没开就调 `LauncherTask` |
| `TodoDailyTask`「待办事项日常」 | 主世界 ESC → 待办事项 → 城中漫游页签 → 领取可见的「领取」奖励 → ESC 退回主世界 →（默认）邮箱领取；不点「前往/进行中」、不滚动、不切页签 |
| `MailDailyTask`「邮箱领取日常」 | 主世界 ESC → 右上邮件图标 → 邮件页「领取全部」→ ESC 退回主世界；不删邮件、不单封领取、不滚动列表 |
| `StaminaTask`「清体力」 | 主世界 ESC → 待办事项 → 历练 → 日常筹备 → 实战锻炼「前往」→「快速移动」→ 走到沙漏边按 F「开启历练」→ 详情页「进入历练」→ 确认进入副本；只负责开启副本，战斗/结算未接入 |
| `AutoCombatTask`「自动战斗」（trigger） | **默认关闭**。触发任务按 0.1s 轮询：战斗检测 → 认队伍角色 → 当前角色 `perform()` 循环 → 退战/阵亡/超时/停止收尾；读屏扩展点未实机校准前不会触发 |
| `ScreenReadTask`「当前画面 OCR（只读）」 | 整窗 OCR，日志输出识别文字；**只读不点击**，零风险，可直接手跑取证 |
| `DailyInspectionTask`「日常只读巡检」 | 按模块识别当前页面文案，报告「观察到/未确认」；**明确观察到≠日常完成**，不点击 |
| `EstateIncomeTask` / `SignInFlowTask` / `RoamFootprintTask` | **页面骨架，默认禁用**。地产收益 / 活动签到 / 漫游足迹礼盒；坐标走配置、留空拒绝点击、判定逻辑离线可测 |
| `DetectivePassTask` / `CoffeeWorkshopTask` / `ScarletGambitTask` / `HilbertHotelTask` | **页面骨架，默认禁用**。侦探行令 / 咖啡工坊 / 红藤秘弈 / 希尔伯特旅馆；同上的取证口径 |

`LauncherTask` 的任务配置（GUI「任务配置」页可改，落 `configs/LauncherTask.json`）：

- **Launcher Path**：`<安装根>\Launcher.exe`。默认留空 → 环境变量 `GAMEAUTO_SILVER_PALACE_LAUNCHER`
  → 注册表卸载项 `...\Uninstall\SilverPalaceLauncherCN` 的 `InstallLocation` / `DisplayIcon` 自动定位。
- **Start Button Texts**：`开始游戏/进入游戏/点击开始/启动游戏`，OCR 候选文案（字符间空格不敏感）。
- **Title Screen Texts**：`CLICK TO START`，标题页文案（空格不敏感，实机 OCR 会识别成 `CLICKTOSTART`）。
- **Main World Features**：主世界 HUD 特征名，逗号分隔，默认
  `main_world_key_h,main_world_key_alt,main_world_key_tab`（来自 `ok_templates/main_world.png`，
  H/Alt/Tab 三个键位提示必须同时命中）。**留空 = 跳过主世界确认**，只保证进程已启动、标题页已点击。
- **Main World Threshold**：多特征同时命中的阈值（默认 0.70）。
- **Launcher UI Timeout / Game Start Timeout / Title Screen Timeout**：等界面 180s、等客户端 900s
  （可能先下热更）、等标题页 300s。
- **Clean Zombie Processes**：默认 `False`。检测到无可见窗口/无响应且 1 秒 CPU 增量 < 5ms 的旧
  客户端时，默认直接报错提示手动结束；打开后才强制结束该进程。
- **Allow TapTap Shortcut**：默认开。官方启动器路径找不到时，校验桌面 `白银之城.url` 并发送
  TapTap 启动请求（登录/验证码/更新仍手动完成）。
- **Manual Action Texts / Manual Action Timeout**：默认留空 / 600s。填入实机登录/验证码/协议页的
  OCR 文案后，识别到这些页面会等待人工处理，而不是按普通 180s 超时失败；默认留空，不猜文案。

`TodoDailyTask` 沿用 `Main World Features` / `Main World Threshold`，另有 `UI Timeout`（每步等待，
默认 15s）与 `Max Claims`（单次最多领取数，默认 20，防止按钮不消失时死循环），配置落
`configs/TodoDailyTask.json`。

**邮箱领取**（`tasks/mail.py`，`MailClaimMixin` 子流程 + 独立任务 `MailDailyTask`）：
主世界 ESC → 确认 ESC 菜单 → 点右上邮件图标 → 确认邮件页（「邮件」「领取全部」「删除已读」）
→ 点「领取全部」→（若弹「确认/确定」就点掉）→ ESC 退回主世界。

- ESC 菜单右上图标行没有 OCR 文案（实机把信封识别成 `K`），底色又是会变的 3D 场景，
  所以邮件图标按比例点定位：`Mail Icon X` / `Mail Icon Y` 默认 `0.7402` / `0.2980`，
  取自 `esc_menu.png` 与 `esc_menu_mail.png` 两份独立实机截图里完全一致的信封外框
  (1395,302)-(1446,341)。换分辨率按比例自适应，改比例要同步改
  `tests/test_launcher_page.py` 的 `MAIL_ENVELOPE_RECT`。
- 点完必须真的进邮件页，否则按 ESC 回菜单重试一次（`MAX_MAIL_ATTEMPTS=2`），仍失败就截图 + 全量
  OCR 报错。
- 2026-12-17 实机：点「领取全部」后弹出**「已获得」奖励浮层**（顶部「已获得」、中间奖励图标+数量、
  底部「点击空白区域关闭」，夹具 `ok_templates/daily_mail_reward.png`）——浮层盖住邮件页，
  页面标记全部不命中。`_wait_claim_result` 识别到「已获得」记 `reward` → `_close_reward_overlay`
  点底部提示处（OCR 漏字时退回比例空白点 (0.50, 0.78)）关掉浮层回到邮件页。当天已领完再点
  「领取全部」不会弹浮层：`Claim Wait Seconds`（默认 6s）内识别到「确认/确定」框或
  `CLAIM_NOTICE_TEXTS` 提示记为已确认；都没有时默认只记日志继续（不判成功），把
  `Require Claim Confirmation` 打开则改为失败取证。
- `TodoDailyTask` 的 `Claim Mail`（默认开）决定这一项日常要不要顺带做邮箱领取。
- `TodoDailyTask` / `MailDailyTask` / `StaminaTask` 已接入 `ActionJournal`（`configs/daily-pending.json`）：
  点击前写 pending，画面确认回执后才清除；回执不明或异常会保留 pending，下一次运行在 attach/输入前
  就被拦住。结果不明时人工核对后删除该文件才能继续。邮箱在默认口径下「点击后未弹结果但仍停在
  邮件页」按已领完/空邮件放行（领取全部幂等）；开启 `Require Claim Confirmation` 后无回执即失败并保留 pending。

## 自动战斗框架（2026-12-16，仿 ok-ww，默认关闭）

`tasks/combat/` 按 ok-ww 的 `AutoCombatTask / BaseCombatTask / BaseChar / CharFactory / CustomCharLoader`
拆分，机制保留、游戏特定读屏收敛成扩展点：

| 模块 | 对应 ok-ww | 作用 |
| --- | --- | --- |
| `character.py` | `src/char/BaseChar.py` | `BaseChar`、`CharType`（主C/副C/奶）、`SwitchPriority`、默认有界输出轴、普攻/重击/技能/长按技能/大招/处决/额外动作/切人 API、切换槽与 buff/freeze 计时 |
| `char_registry.py` + `characters.py` | `src/char/CharFactory.py` | 角色注册与头像模板识别（阈值 0.70，四个内置角色头像来自 `party_hud.png`），`get_char_by_pos`，4 人齐后套自定义队伍类 |
| `chars/`（detective/lorin/afu/cordelia） | — | 四个内置角色输出轴：按 `docs/silver_palace_combat_rotations.md` 整理，有界循环，技能/大招/处决/化解按 `action_available` 门控 |
| `custom_team.py` | `src/char/CustomCharLoader.py`（精简版） | `configs/custom_teams/<A__B__C__D>/team.json + A/B/C/D.py`：校验、类名/继承校验、mtime+size 缓存、保存即热重载 |
| `base_task.py` | `src/task/BaseCombatTask.py` | 角色加载、切人投票（入场/未挂 buff 辅助优先、主C buff 剩余最低、奶满槽锁 16s、辅助无入场连切上限 1）、`_perform_switch` 轮询确认、frozen-time 计时、热键（F 处决/右键走鼠标 click、长按动作键）、`react_to_flash()` 红黄闪光反应 |
| `auto_combat.py` | `src/task/AutoCombatTask.py` | `AutoCombatTask(BaseCombatTask, TriggerTask)` 主循环：战斗检测 → 加载角色 → `perform()` 循环 → 退战/阵亡/熔断/停用重置 |
| `flash_detector.py` | —（白银之城专属取证） | 红/黄光全屏十字闪光检测：HSV 颜色阈值 + 排除 HUD 后 13px 横/竖带覆盖率/占比门槛 + 相对上一帧突增过滤；黄光→右键化解，红光→Shift 闪避 |

**读屏扩展点**（实机校准后覆写 `BaseCombatTask` 方法，或在子类里覆写）：

- `in_combat()`：默认读任务配置 `Combat Features`（模板名逗号分隔，任一命中即战斗中；清空 = 永不触发）。
  默认特征来自视频取证：`combat_player_hp_bar` / `combat_player_hp_diamonds` / `combat_skill_e` /
  `combat_ultimate_q`（源图 `ok_templates/combat_hud.png`，阈值 0.70）。玩家血条/E/Q 消失即离战
  （144.0s 敌人血条已空但玩家血条/E/Q 仍在 = 仍算战斗，敌人血条不能单独当入战判据）；脱战帧
  `combat_out_of_combat.jpg` 与白天主世界 `main_world.png` 全部模板都不命中；
- `get_team_state()`：按 1080p 队伍轮盘比例（`PARTY_SLOT_BOXES`：顶部/左/底/右）匹配已注册角色头像，
  返回 `(in_team, current_index, count)`；当前位取「已命中头像且未检测到数字键角标 `party_slot_badge`」的
  槽位（现有 1080p 帧当前位都在顶部；切换后的高亮/角标位置仍待实机复核）。`party_hud.png` 4 人全中、
  `main_world.png` 3 人（缺 4 号位）；菜单/历练页全部不命中（阈值 0.70）；头像模板未注册时返回 False；
- `char_box(index)`：第 index 个槽位的头像搜索框（按当前画面尺寸比例缩放；1080p 与 2K 同比例定标）；
- `is_player_ammo_full()`：主角弹药（子弹）是否满（HUD 六格全亮）；默认按配置 `Ammo Full Feature`
  （默认 `combat_player_ammo_full`，源图 `ok_templates/combat_hud_full_ammo.png`，阈值复用
  `Combat Feature Threshold`）做模板匹配，留空/未命中返回 `False`。2026-12-17 实机满弹药帧自匹配 +
  副本内 HUD 帧 `daily_training_combat.png` 独立正样本（0.99+）；2/6 弹药帧 `combat_hud.png`、脱战帧、
  白天主世界均不命中。半满/空弹等中间态尚未逐一取证，暂只做「满/未满」判定，不要凭亮度猜剩余格数；
- `is_player_energy_full()`：主角能量条（重力势能）是否满（HUD 能量条全亮，满时 E 键上方出现 HOLD）；
  默认按配置 `Energy Full Feature`（默认 `combat_player_energy_full`，源图
  `ok_templates/combat_hud_energy_full.png`，阈值复用 `Combat Feature Threshold`）模板匹配，留空/未命中
  返回 `False`。2026-12-17 实机满能量帧自匹配 + 视频满能量帧 `combat_hud.png` 独立正样本（0.758）；
  实机半能量帧 `combat_hud_energy_partial.png`、空能量帧、脱战/主世界均不命中；`Detective` 轴只在
  能量条满且 `skill_available()` 时发强化长按 E，不凭亮度猜百分比；
- `action_available(action, char)`：技能/大招/额外动作是否可用；默认 `False`；
- `get_switch_gauge()`：当前角色切换槽 0~1（对应 ok-ww 协奏值）；默认 `0.0`；
- `press_switch(index)` / `send_action_key(action)` / `hold_action_key(action, duration)`：默认按全局配置
  `Combat Hotkey` 发键（`execute` 对应 F 处决；`right`/`middle` 等鼠标键走 `click(key=...)`，
  不会误发键盘方向键；`hold_action_key` 对键盘键走 `send_key(down_time=...)`，鼠标键退回点按）；
- `react_to_flash(frame=None)`：调用 `CombatFlashDetector` 逐帧检测红黄光，黄光按 `parry`（右键化解）、
  红光按 `dodge`（Shift 闪避）。视频实测黄光约 0.10s（3 帧）、红光约 0.13s（4 帧），需约 30fps 逐帧
  抓帧、首帧立即按键；检测器带相对上一帧的像素突增过滤，同一段闪光只触发首帧。

**默认安全边界**：`AutoCombatTask` 默认 `_enabled=False`；`Combat Features` 清空不触发；
队伍状态/技能可用性/切换槽未校准时分别返回 False/0，不会往游戏里发任何输入。`Combat Hotkey`
默认值：`Skill=e`、`Ultimate=q`、`Execute=f`（F 处决，兼交互/钩锁；仅处决提示出现时使用）、
`Dodge=lshift`（左 Shift）、`Parry=right`（鼠标右键化解）、`Lock=middle`（鼠标中键锁定，配置预留）、
`Switch Keys=1,2,3,4`；`Extra Key=r` 仍未取证仅占位。

**任务配置**（GUI「任务配置」页，落 `configs/AutoCombatTask.json`）：

- **Combat Features / Threshold**：战斗状态模板名（逗号分隔）与阈值，默认上述 4 个取证模板 / 0.70；
- **Ammo Full Feature**：主角满子弹（六格全亮）模板特征名，默认 `combat_player_ammo_full`；留空 = 不识别
  （`is_player_ammo_full()` 恒 False）；阈值复用 `Combat Feature Threshold`；
- **Energy Full Feature**：主角能量条（重力势能）满的模板特征名，默认 `combat_player_energy_full`；
  留空 = 不识别（`is_player_energy_full()` 恒 False）；阈值复用 `Combat Feature Threshold`；
- **Max Combat Seconds**：单轮自动战斗熔断上限，默认 600s（防止战斗检测失效时死循环）；
- **Use Ultimate**：是否释放终结技；**Switch to Healer before and after Combat**：战前/战后切奶妈。

**写一条自定义轴**（与 ok-ww 工坊队伍包同形，公测 4 人队）：

1. 在 `tasks/combat/characters.py` 注册内置角色类与头像模板名（先完成模板管线与实机截图）；
2. 调 `tasks.combat.custom_team.create_custom_team([角色类A, 角色类B, 角色类C, 角色类D])` 在
   `configs/custom_teams/<A__B__C__D>/` 生成副本，改 `A/B/C/D.py` 的 `do_perform()`；
3. 角色类覆写 `do_perform()`（每个 `while` 必须有超时；用 `click_skill(time_out=...)` /
   `hold_skill(duration)`（长按 E）/ `click_ultimate()` / `execute()`（F 处决）/
   `continues_normal_attack()` / `switch_next_char()`，不要裸发按键），
   需要强制/禁止切人时覆写 `get_switch_priority()`；
4. 保存后下一次战斗加载即热重载；离线干跑参考 `tests/test_combat.py` 的 FakeTask 写法，
   **每个保底分支配故意失败开关**（按键被吞、切换超时、阵亡、战斗检测失效等）。

**离线验证**：`.venv\Scripts\python.exe -m unittest tests.test_combat tests.test_combat_detection tests.test_combat_chars -v`
（53 项，不连真实窗口；`test_combat_chars.py` 覆盖四角色注册/输出轴/按键被吞/切换超时/战斗检测失效）；
入战/满弹药/满能量条/队伍头像与队伍识别的 FeatureSet 回归在 `tests/test_launcher_page.py`
（单一 `TaskTestCase` 类，含脱战/白天主世界/菜单页负样本与 UID 脱敏断言）。

## 首次实机校准（做完这几步才能继续扩日常）

1. 管理员启动 `start_gui.py`，任务配置里填 `Launcher Path`，先跑「启动游戏」：
   确认日志走通 启动器 → 点开始 → 客户端进程 → 标题页 →「已确认进入主世界（配置的 HUD 特征全部命中）」；
   任何一步失败都会保存截图 + 全量 OCR（`screenshots/` 与日志）并按失败处理。
   （2026-12-17 已提权实机跑通整链，含已运行接管与冷启动两条路径；无界面等价入口
   `.venv\Scripts\python.exe -m ok run_task LauncherTask -c config:config`，需管理员会话。）
2. 已完成：主世界整图 `ok_templates/main_world.png` 已在 `ok_templates/coco_annotations.json`
   标注 HUD 键位提示 `main_world_key_h` / `main_world_key_alt` / `main_world_key_tab`，
   经 `FeatureSet.generate_templates` 导出到 `assets/templates/`，并默认填进 `Main World Features`。
   以后新增/更换 HUD 特征仍走同一管线，整图入库前必须涂掉 UID/昵称等个人信息。
3. 第一个日常 `TodoDailyTask`（待办事项 → 城中漫游 → 领取可见奖励 → 退回主世界）已实现并有离线单测，
   2026-12-17 实机跑通：领取 1 项后按钮消失（数量减少判定成立）、待办事项页 ESC 需两次才回主世界
   （第一次 ESC 后 15s 内主世界 HUD 未命中，第二次才确认）；「前往/进行中」与列表滚动仍不处理。
   之后扩展「历练/作战范式」页签或「前往」类任务时，新页面同样先落夹具 + 回归，不要猜坐标。
4. 自动战斗框架只完成离线框架与干跑：入战模板与红黄闪光阈值来自 2026-12-16 公测 1080p 视频
   取证（视频经 B 站二压，实机阈值需放宽/微调）。实机启用前仍需（a）使用者确认 ACE 对战斗内
   合成输入的边界；（b）实机截图定标队伍头像栏 / 当前角色高亮 / 技能 CD / 切换槽，覆写
   `BaseCombatTask` 读屏扩展点并注册角色；（c）实机复核 `Combat Hotkey` 与闪光阈值。
   禁止猜坐标/键位凑启用。2026-12-17 实机满弹药帧已定标 `combat_player_ammo_full` 与
   `is_player_ammo_full()`，但同一帧上视频取证的 `combat_skill_e` / `combat_ultimate_q` 不命中，
   技能/大招图标、弹药的半满/空弹态仍待实机补帧校准。2026-12-17 实机满/半能量条帧也已定标
   `combat_player_energy_full` 与 `is_player_energy_full()`（满能量帧 1.000、视频满能量帧 0.758；
   半能量/空能量不命中），侦探轴据此门控强化长按 E；能量条中间百分比也仍待实机补帧校准。
    2026-12-17 已用实机 1080p 队伍轮盘帧标定四角色头像模板与四槽位比例、注册四角色并写入输出轴
    （`tasks/combat/chars/`），但资源条（弹药/势能/电锯速度等）、技能 CD、处决/化解提示与切换槽
    读屏仍未实机校准（`action_available()` 默认 False），切换角色后的当前位高亮/角标位置也待实机复核；
    启用 `AutoCombatTask` 前仍须确认 ACE 口径并补齐这些读屏验证。
5. 清体力 `StaminaTask`（历练开本）已实现并有离线单测 + 实机帧夹具，**整链未由脚本实机跑过**：
   跑一次确认 ① 点「历练」页签后落点是培养目标视图、点左侧「日常筹备」出关卡卡片；
   ② 点关卡「前往」后是进地图详情页（点「快速移动」）还是直接传送（两个分支都覆盖了）；
   ③ 走到沙漏边缘后「开启历练」提示出现的位置（小步步长默认 0.18s、最多 12 步，没出现原路后退找回）；
   ④ 点「进入历练」后「击败所有敌人」HUD 能识别。战斗/结算/「再来一次」循环与主动离开副本
   尚未实现——进入副本后任务即结束。

## 借鉴机制层与页面骨架（2026-12-17）

参考另外三个第三方白银之城 ok-script 项目（Xicheng-Z/ok-sp、yiboTvT/ok-spa、Els00Qan/ok-sp）
的实现思路，补了一套**可离线测试的安全机制 + 页面骨架**。只借鉴设计口径，不搬它们的坐标/模板
（那是各自实机取的，直接照搬违反本工程「不猜坐标」红线）。

**机制层（`tasks/framework/`，纯逻辑，不抓帧不点击）**：

- `evidence`：证据等级（PLANNED / OFFLINE / LIVE_PARTIAL / LIVE_VERIFIED）。只有实机验证过的等级
  才允许自动点击；一键日常编排器 `orchestrator` 把未取证模块标 `NOT_IMPLEMENTED` 且**不发输入**。
- `journal`：待核验操作写盘（`configs/daily-pending.json`，被 gitignore）。点可能改状态的按钮前
  `begin()`，只有画面证明回执才 `confirm()` 删除；证据不足 `mark_uncertain()` 保留。只要文件在，
  跨运行、跨模块一律拒绝新输入——**结果不明不重试，清除靠人工核对删文件**。
- `frame_gate`：拒绝把重复/过期帧当成两次独立回执。
- `reward_cycle`：`Snapshot → decision → verified` 三段式，回执必须是显式变化，不许用「计划值」
  推进状态。

**判定规则（纯逻辑）**：`estate_rules`（里程碑余额增量 / 普通收益「清零+增量一致+冷却开始」、
冷却跳过、单栏多 1 特例默认关）、`sign_rules`（签到 7 格有序单调 + 唯一可领、足迹五档只领最高亮档）、
`detective_rules`（双页签互斥 + 红点熄灭 + 经验增量自洽）。

**页面骨架**（`tasks/flow_modules*.py`）：地产收益 / 活动签到 / 漫游足迹 / 侦探行令 / 咖啡工坊 /
红藤秘弈 / 希尔伯特旅馆，全部**默认禁用**。坐标项（如 `Estate Income Point`）留空就拒绝点击；
`evidence=PLANNED` 保证编排器不会自动启用。判定规则有 19 个离线单测（`tests/test_borrowed.py`），
全量 `unittest discover` 373 个测试通过。

**要真正启用某模块**：确认 ACE 口径 → 实机截图补 `ok_templates/` 夹具 → 把坐标写进
`configs/<Task>.json`（不入库）→ 单独手跑验证 → 最后才调高证据等级/打开开关。这份骨架解决的
是「结构正确、回执可核、失败不重试」，不是「拿来即跑的日常」。

## 安全、隐私与工程守卫（2026-12-18）

- **输入守卫**（`tasks/input_guard.py` + `GameTaskBase`）：每次 `click` / `send_key` / `send_key_down`
  以及启动器 `pynput_slow_click` 前只读检查：任务已停止/暂停、窗口不在前台、窗口句柄/PID/客户区
  尺寸与绑定不一致、用户正按着 Ctrl/Alt/Shift/Win 或鼠标键。任一无法确认就拒绝输入并抛
  `TaskDisabledException`；`send_key_up` 不拦截，保证失焦/停止时能松开按键。
- **待核验账本** `ActionJournal` 已接入 `TodoDailyTask`（每次「领取」）、`MailDailyTask`（「领取全部」）与
  `StaminaTask`（「进入历练」消耗精力）：点击前写 `configs/daily-pending.json`，画面确认回执才删除；
  异常/超时/回执不明保留记录并阻止下一次运行。结果不明时人工核对到账后删除该文件；邮箱默认口径见上文。
- **启动链边界**：识别疑似僵尸 Shipping 进程（无可见窗口/无响应且 1 秒 CPU 增量 < 5ms，且已运行
  ≥30s）；`Clean Zombie Processes` 默认关，只报错提示，打开才结束进程。发现多个有效游戏窗口时直接停止；
  官方启动器找不到时用桌面 TapTap 快捷方式兜底（需已核对 `白银之城.url`）；`Manual Action Texts` 配置后
  登录/验证码/协议页等待人工处理（默认留空，不猜文案）。
- **隐私**：`GameTaskBase.screenshot` 保存前按比例遮住左下 UID/延迟、左上头像/昵称、右上账号区
  （识别帧不变）；失败取证的 OCR 文本用 `scrub_text` 清洗 UID 标签与 8 位以上长数字；
  `tools/check_hygiene.py` 扫描工作区与 git 历史（本地绝对路径 / `C:\Users` / UID / 大图白名单）。
- **识别兜底**：`find_feature` 先走 ok-script 原始匹配，未命中才用 `tasks/robust_vision.py` 的
  0.9–1.1 缩放金字塔 + 灰度 DoG 轮廓（逐像素 min 融合，不降阈值）；负例测试防止只有轮廓相似时误过。
- **WGC**：ok-script 3.0.13 把 WGC 可用性误绑到 20348；`config.py` 导入时安装 `tasks/wgc_compat.py`
  的 19041–20347 激活探针补丁（区间外 no-op）。
- **验证与 CI**：实机验证单模板见 `docs/validation.md`；`.github/workflows/test.yml` 在
  windows-latest + Python 3.12 上跑全量离线单测与隐私体检。

## 与 game_auto 的集成

game_auto（同级仓库，本机路径不入库）把本工程当 module 脚本：

- `games/silver_palace.py` 里 `module_script=ModuleScriptSpec(label="ok-sp")`，
  `module_mode` 默认 `enabled=False`、`task="LauncherTask"`；
- 本机 `app_config.apps.SilverPalace.module_mode` 填 `runtime_root` / `python_exe`（机器路径不入库）；
- 正式跑日常前必须先完成上面的「首次实机校准」，并把 `module_mode.task` 改成真正的日常任务。

## 许可与免责

仅用于个人学习与单机自动化研究。使用本工程导致的账号风险、封禁、数据异常由使用者自负。
