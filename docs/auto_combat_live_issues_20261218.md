# 白银之城 ok-sp 一条龙实机测试问题记录（2026-12-18）

> **历史记录说明（2026-12-24 补注）**：本文记录 2026-12-18 当日的实机测试现场与当日修复快照。
> 后续已发生多项演进（以 `AGENTS.md` / `docs/validation.md` / 现行代码为准）：
> ① **2026-12-19**：处决提示读屏校准并取消 F 盲发（`DEFAULT_ASSUMED_ACTIONS="skill,ultimate"`）；
> 闪光提示音主模板经迭代去变调平均入库（`assets/sounds/flash_yellow.wav` / `flash_red.wav`，阈值改为 `0.45`，见 `docs/flash_audio_research_20261218.md` §7）；
> ② **2026-12-20**：移除输入守卫 `user_busy` 检查；通关回沙漏领奖（`tasks/training_claim.py`）与失败页自动点击「复苏」（`tasks/one_dragon.py`）接入；
> ③ **2026-12-21**：`Combat Exit Frames` 默认上调为 `12`；UI 配置全面中文化精简（`tasks/ui_config.py`，`AutoCombatTask` 改为 5 个中文键）。

本文记录 2026-12-18 两次提权实机测试（启动 → 领奖励 → 清体力进副本 → 自动战斗）的全部现象、
量化证据与未解决问题，供后续修复与复测使用。**本文不是实机验证通过单**；通过/未通过口径见
`docs/validation.md`。文中截图与抓帧因含账号 UID 已随临时目录清理，未入库；日志原文保留在
`logs/ok-script.log`（忽略提交）。

## 1. 结论摘要

| 环节 | 状态 | 说明 |
| --- | --- | --- |
| 启动游戏 `LauncherTask` | 通过 | 提权冷启动 93.7s：启动器「开始游戏」→ 客户端 1.0.0.31 资源校验 → 标题页 `CLICK TO START` → 主世界 HUD 全命中 |
| 待办领取 + 邮箱 `TodoDailyTask` | 通过（本次 0 项） | 80.7s；城中漫游 0 项（当天 07:30 另一轮已领 1 项）；邮箱点「领取全部」无确认框/无「已获得」浮层，按默认口径放行 |
| 清体力开本 `StaminaTask` | 通过 | 33.3s / 33.9s 两次进入「实战锻炼·一阶」 |
| 副本自动战斗 `AutoCombatTask` | **未通过** | 第一轮 6/10 后倒计时结束回主世界；第二轮（接入 E/Q/F 后）1/10 时全员力竭 → 弹出「战斗失败」页 |
| 副本结算 / 领奖 / 退出副本 | **未实现** | 无结算页模板与流程；失败页无处理；「领奖励」只跑过待办与邮箱 |
| E/Q/F 实际发键（2026-12-18 改动） | 已接入并实机发键 | 第二轮约 80s 内发出 80 次动作键（Q 32 / E 22 / F 26），无 pynput 可点击性报错 |
| 红黄闪光判定（2026-12-18 接入） | 已接入，**实机 0 命中** | 轮询与按键路径已接好、离线夹具全过；两轮实机均未记录到红/黄光命中 |
| 一条龙整合任务 | **不存在** | ok-sp 注册表没有 OneDragonTask；本次用临时提权驱动串起同进程任务并 keepalive 让 trigger 调度 |

## 2. 测试环境与方法

- 客户端：白银之城 PC 1.0.0.31（启动器版本目录 1.2.8.x），1920×1080，窗口化，WGC 截图。
- 进程权限：整条链提权（客户端/启动器为高完整性）；临时驱动通过自提权 `.bat`
  （`net session` 检测 + `Start-Process -Verb RunAs` 自我重启）以管理员身份运行 ok-sp 的
  `.venv` Python，直接调 `ok.OK(config)`、`headless_app.start_controller.do_start(task, exit_after=False)`
  并自行轮询任务状态。
- 为什么不走 `ok run_task`：`ok.wait_task()` 在任务完成后会 `set exit_event` 让整个 headless app 退出，
  `AutoCombatTask`（trigger，`configs/AutoCombatTask.json` 中 `_enabled: true`）来不及在任务期间战斗。
  持久驱动保持进程存活，任务结束后 executor 继续调度 trigger。
- 临时驱动只存在于 `.temp/`，测试完成已清理；日志观测打点记录在驱动日志中，未改仓库内流程逻辑。
- 两轮时间线：

  1. **第一轮（12:26–12:37）**：12:27 提权清理上一会话遗留僵尸；12:28:08–12:29:44 `LauncherTask` 成功；
     12:30:09–12:31:33 `TodoDailyTask` 成功；12:31:33–12:32:08 `StaminaTask` 成功；12:32:07–12:34:39
     `AutoCombatTask` trigger 战斗（仅普攻/重击/切人），击败 4/10→5/10→6/10 后倒计时归零回主世界。
  2. **第二轮（13:19–13:24，接入 E/Q/F + 闪光后的复测）**：游戏已在主世界，直接提权跑
     `StaminaTask`（33.9s 再次进本）+ 240s keepalive；13:19:47 进本，约 13:20:55 出现
     「角色已经力竭，无法继续战斗」，击败 1/10；13:21:08 弹出「战斗失败」页，`ESC` 无效；
     13:23:47 keepalive 结束；之后用提权输入脚本 `WM_CLOSE` 关游戏并结束残留的启动器进程（未点「复苏」）。

## 3. 问题清单

### 3.1【流程】没有一条龙任务，副本流程止于「进入副本」

- 现有注册任务只有 `LauncherTask` / `AutoStartGameTask` / `TodoDailyTask` / `MailDailyTask` /
  `StaminaTask` 与巡检/骨架任务（`config.py` `onetime_tasks`）。`tasks/framework/orchestrator.py`
  只是证据门控骨架，没有注册成一条龙任务；`StaminaTask` docstring 明确「进入副本后任务即结束」。
- 缺失页面与流程：
  - 副本内战斗结束后的**胜利结算 / 奖励领取 / 再来一次 / 主动离开副本**；
  - 副本超时或力竭后的**「战斗失败」页**：顶部标题「战斗失败」、提示「提升搭档阅历，可以提高整体
    战斗能力，对敌人造成更多伤害。」、四个圆形图标（角色阅历 / 动机 / 演绎 / 手法）、底部「复苏」按钮；
    `ESC` 在该页无效，当前没有任何识别或退出手段；
  - 清体力次数/精力消耗校验与循环（`StaminaTask` 只点一次「进入历练」）。
- 待办/邮箱领取类任务已接 `ActionJournal`（`configs/daily-pending.json`）并在 12-17/12-18 通过，
  但副本消耗/领奖没有 journal 覆盖；「战斗失败」页出现后若继续跑其他任务会卡在当前页。
- 「领奖励」现状：待办与邮箱流程跑通，但 12-18 当天 07:30 已领过 1 项待办，12:30 复跑为 0 项；
  12-17 的邮箱「已获得」浮层在本日复跑中未出现（已领空按默认口径放行）。**副本奖励领取从未成功走到**。

### 3.2【自动战斗】`in_combat()` 入战检测随血量/状态掉帧

- 默认 `Combat Features` 的 4 个模板来自 B 站二压 1080p 视频（`combat_player_hp_bar`、
  `combat_player_hp_diamonds`、`combat_skill_e`、`combat_ultimate_q`），实机 1920×1080 战斗帧
  离线核对（1280×720 抓帧放大后 TM_CCOEFF_NORMED）：
  - `combat_player_hp_bar`：稳定时 0.75–0.82（过 0.70），掉血/状态变化帧跌到 **0.50–0.69**
    （如 0.687、0.661、0.61、0.645）；回主世界后 ~0.51；
  - `combat_player_hp_diamonds`：满血帧 0.95–0.96，战斗中多数 **0.58–0.65**；
  - `combat_skill_e` 实机全程 **~0.40**、`combat_ultimate_q` **~0.65–0.76**（视频模板在实机不命中）；
  - any-of 判定在 HP 变化时四项同时低于 0.70 → `in_combat()` 瞬断。
- 第一轮日志出现 **8 次** `退出战斗: combat check not in combat`；黑盒表现是每轮只打出一两套
  动作就被迫退出重来，`load_chars()` 重置角色状态、重新认队伍。
- 附带：`check_combat()` 在切人确认循环里每次迭代都调用 `in_combat()`，单帧误判就抛
  `NotInCombatException` 结束整轮，缺失去抖（hysteresis / 连续 N 帧确认）机制。

### 3.3【自动战斗】战斗中/力竭状态的角色头像识别丢人

- 战斗内实测头像模板最高分（同一帧 4 槽位）：
  - `char_afu` 0.83–0.89（稳定命中）；
  - `char_cordelia` 0.70–0.94（多数命中，个别 0.70）；
  - `char_detective` 开局 0.30–0.48 不命中，随后回升到 0.76–0.92；
  - `char_lorin` 战斗全程 **0.48–0.59** 不命中，回主世界才恢复到 **0.87**（与角色力竭/变暗或
    受击状态相关）。
- 后果：槽位 0/1 经常回落成通用 `BaseChar`（日志 `加载队伍角色: BaseChar, BaseChar, Afu, Cordelia`
  或 `Detective, BaseChar, Afu, Cordelia`），通用类没有角色专属轴，输出更低；第一轮
  `could not find char` 日志 **33 次**。
- 当前位判定依赖 `party_slot_badge`「无角标=当前位」；角色切换后/力竭后角标与高亮变化尚未实机
  复核，`in_team()` 失败会进一步触发 3.4。

### 3.4【自动战斗】切人超时 / 队伍暂失识别导致状态机空转

- 第一轮统计：`switch_next_char end` 成功 9 次；`切换角色超时` **10 次**（10s 上限）；
  `not in team while switching` **3 次**；`战斗中未能识别队伍或读取角色，跳过本轮自动战斗` 1 次；
  第二轮出现 `switch_next_char end 4.889s` 与 13:21 前后反复进出的回合。
- `_perform_switch` 只在 `get_team_state()` 连续 5s 认不出队伍时抛错，或 10s 未确认目标位时超时；
  识别抖动的常见结果是「看到当前位仍是自己 → 反复按切人键+点左键直到超时」，期间几乎零输出。
- 每轮从 `run_auto_combat` 进入都会 `load_chars()` → `char.reset_state()`，并没有在战斗中
  增量维护角色状态/冷却，加剧切人环与输出空窗。

### 3.5【自动战斗】盲发 E/Q/F 后的新情况与能力缺口

- 2026-12-18 13:00 改动后，`action_available()` 对 `skill` / `ultimate` / `execute` 默认盲发，
  发键后 0.5s 冷却；第二轮实机确认真发键：**Q 32 次 / E 22 次 / F 26 次，共 80 次**，
  pynput 未报不可点击错误。
- 但**读屏仍是空的**：没有技能 CD、能量、处决提示的实机回读；盲发只能在固定冷却下「按了算」，
  无法确认游戏是否真的放出技能（例如 Q 能量不足、E 在 CD、F 空放/误触交互）。盲发 E 长按
  （`hold_skill`）期间角色站桩，反而可能多吃伤害；本轮结果 1/10 + 全体力竭比第一轮 6/10 更差，
  但变量（头像识别、`in_combat` 抖动、敌人差异）混杂，**不能据此下因果结论**。
- 仍缺的实机读屏（沿用 `docs/silver_palace_combat_rotations.md` 需求）：E/Q 图标可用态、
  大招能量/充能、处决提示、主角势能百分比、电锯速度、切换槽数值。
- `parry`/`extra` 仍为 False；`Cordelia` 轴里的特殊招架分支目前不可达。

### 3.6【闪光判定】已接入轮询，但实机 0 命中、阈值未实机校准

- 接入方式：`BaseCombatTask.react_to_flash()` / 新增 `poll_flash()`（`next_frame()` 取新帧 +
  检测 + 按键）；`AutoCombatTask.run_auto_combat` 每轮调用；`BaseChar.sleep()` → `combat_sleep()`
  在等待期间按 `FLASH_POLL_INTERVAL=0.033s` 轮询；`_perform_switch` 的 `next_frame` 等待也检测。
  命中时日志「检测到黄光 → 右键化解」/「检测到红光 → Shift 闪避」。
- 旧实现 `detect_combat_flash(frame=None)` 把 `task.frame` 当 callable 判断，而 ok-script 的
  `frame` 是 property（返回 ndarray），导致实机无参调用永远返回 None；本次已修。
- 检测性能：原实现每帧两次 `cvtColor` + numpy 掩码约 46ms（≈20fps）；改为一次 HSV +
  `cv2.inRange` + `cv2.reduce` 后约 **18–20ms/帧**，可撑 ~30fps 轮询（待机取帧开销另计）。
- 离线夹具（`tests/test_combat_detection.py`）7 项全部通过；但两轮实机 `[FLASH]` 命中 **0 次**。
  抓帧抽查：第二轮 13:20:59–13:21:05 出现全屏大范围金色/闪电 VFX，检测器给出
  `row_cov=0.537 / col_cov=0.618` 但 `row_frac=0.042 / col_frac=0.030`，低于黄光 0.12/0.10 的十字带
  占比门槛，正确未判闪光；未捕获到真正的红/黄十字闪光帧。**阈值来自二压视频，实机红黄光的
  实际颜色/亮度/时长/排除区仍需一次含红黄光攻击的战斗取证。**
- 未做：把闪光检测帧存证（目前命中只记日志不留帧，难以复盘误判/漏判）。

### 3.7【安全/工程】自动战斗输入未经过输入守卫

- `GameTaskBase`（`tasks/game_base.py`）在 `click` / `send_key` / `send_key_down` 前调用
  `_authorize_input()`：校验任务未停止/未暂停、游戏窗口前台、窗口句柄+PID+客户区尺寸未变、
  用户未按修饰键/鼠标键；AGENTS 要求所有游戏内输入走该守卫。
- 但 `BaseCombatTask` 直接继承 `ok.BaseTask`，`AutoCombatTask` 的点击/按键（普攻、E/Q/F、
  右键化解、Shift 闪避、切人键）**不经过 `_authorize_input`**；若用户中途切前台/按住修饰键，
  自动战斗仍会继续发输入。本次未改，需在 `BaseCombatTask` 接入同一守卫（或说明豁免并把守卫
  下沉到触发任务公共层），并补离线测试。

### 3.8【启动/收尾】验证轮次残留与客户端状态恢复

- 第一轮启动前发现上一会话（07:27 启动）遗留的 `SilverPalaceClient-Win64-Shipping.exe`
  僵尸进程（无窗口、CPU 增量 0、已运行约 5 小时），被 `AutoStartGameTask` 以
  `TaskDisabledException: 检测到疑似僵尸游戏进程` 拦截；提权结束该 PID 后才能重开。
  流程侧 `Clean Zombie Processes` 默认 False 只报错，属预期保护，但无人值守场景需要处理路径。
- 两轮测试结束后通过 `WM_CLOSE` 关闭游戏窗口，并结束残留的 `SilverPalaceLauncherCN.exe` /
  `SilverPalaceMonitorCN.exe`（启动链为提权进程，必须提权收尾）；否则下次启动可能再遇到僵尸
  或启动器抢前台。
- 说明：非提权 Python `psutil` / `tasklist` 在本机看不到提权进程，不能据此判断游戏未启动；
  需要提权侧确认。

### 3.9【集成】game_auto 侧仍停在「LauncherTask + 默认关闭」

- `games/silver_palace.py` 的 `module_mode` 默认 `enabled=False`、`task="LauncherTask"`、
  `close_game=False`；本机 `app_config` 并未把 `task` 改成 `TodoDailyTask`/`StaminaTask`。
- 没有 `daily_parser`/`daily_tool`，日报/每日进度卡不会出现白银之城条目，批次结论只看 runner。
- 本次验证走的是临时驱动直调 ok-sp，**未验证 GameAuto GUI/CLI 路径**。

## 4. 2026-12-18 13:00–13:25 已落地的改动（ok-sp，未提交）

- `tasks/combat/base_task.py`
  - 新配置：`Assumed Actions`（默认 `skill,ultimate,execute`）、`Assumed Action Cooldown`（默认 0.5s，
    下限 0.05s）、`React to Flash`（默认 True）；
  - `action_available()` 盲发 + 发键冷却；`send_action_key` / `hold_action_key` 记录
    `_blind_action_sent_at`；`reset_combat_state()` 清空冷却与闪光历史；
  - 修复 `detect_combat_flash()` 读取 `frame` property；新增 `_current_frame()` / `_grab_flash_frame()` /
    `poll_flash()` / `combat_sleep()`；`_perform_switch` 等待帧时也检测闪光；命中时打 info 日志。
- `tasks/combat/auto_combat.py`：主循环每轮 `poll_flash()`，配置说明/描述同步。
- `tasks/combat/character.py`：`BaseChar.sleep()` 改走 `task.combat_sleep()`。
- `tasks/combat/flash_detector.py`：一次 HSV + `cv2.inRange` + `cv2.reduce` 优化，语义与阈值不变。
- `tasks/combat/chars/*.py`、`tasks/combat/chars/__init__.py`、`AGENTS.md`、`README.md` 说明同步。
- 本机 `configs/AutoCombatTask.json`（gitignored）：`_enabled: true`，显式写入三个新键。
- 测试：`tests/test_combat.py` 新增 `BlindActionTest` 与 `FlashActionTest` 4 个用例（共 7 个新用例）。
  - `tests/test_combat.py tests.test_combat_chars tests.test_combat_detection`：60 tests OK；
  - 全量 `unittest discover -s tests -p "test_*.py"`：380 tests OK（skipped=1）；
  - `py_compile` 通过；环境未安装 ruff，未跑 lint。

## 5. 建议修复顺序与验收口径

1. **入战检测稳态化（P0）**：`in_combat()` 增加滞回（连续命中/连续丢失 N 帧才算切换，建议
   `check_combat()` 也容忍瞬时丢帧；或补实机满血/掉血/半血 HUD 模板，替换掉不命中的视频 E/Q
   模板）。验收：10 分钟副本战斗日志中 `combat check not in combat` 不再在满 HUD 画面出现；
   故意构造单帧缺模板用例，确认不退出。
2. **角色头像识别（P0）**：取战斗中/受击/力竭/非当前位的 1080p 实机帧（脱敏后）重标
   `char_detective/char_lorin/char_afu/char_cordelia` 与 `party_slot_badge`；若角色变暗是根因，
   加亮度归一化/灰度轮廓兜底（复用 `robust_vision`）而不是单纯降阈值。验收：战斗内四槽位
   连续识别 ≥95%；`could not find char` 为 0。
3. **切人/输出状态机（P0）**：把「队伍暂失识别」与「切人未确认」拆开退避（不要每轮 `load_chars`
   重置全部状态）；`switch_heuristic` 在连续两轮失败时回退「保持当前角色输出」而不是超时空转；
   给输出轴加最短站场时间与切人冷却。验收：单轮 2 分钟副本内切人超时 ≤1 次，输出时间占比可测。
4. **失败/结算页与副本循环（P0）**：用实机脱敏截图补 `战斗失败`（复苏/离开/图标）与胜利结算页
   模板/OCR；实现失败退出或「复苏」（**先与使用者确认是否会消耗道具**）、结算领奖「再来一次」
   与主动离开副本；把 `StaminaTask` 之后接成 `OneDragonTask` 或 `DungeonTask`，领取/消耗写
   `ActionJournal`。验收：失败与胜利两条路径都能回到主世界，奖励领取有回执。
5. **E/Q/F 读屏校准（P1）**：补实机 E/Q 图标可用态、能量/大招充能、处决提示模板，让
   `action_available()` 从「盲发+0.5s 冷却」切换为真实回读；未校准期间保留 `Assumed Actions`
   可配置和日志计数便于复盘。
6. **闪光判定实机校准（P1）**：打一场有红黄光攻击的副本/训练场，30fps 抓帧保存命中现场
   （脱敏），核对阈值/排除区/延迟；给 `react_to_flash` 命中时留一帧缩略图（含是否触发）以便
   复盘；确认右键/Shift 在实机确实被游戏接收。验收：实机日志出现黄光→右键化解、红光→Shift
   闪避，并在截图/后续帧看到反馈。
7. **输入守卫接入（P1）**：`BaseCombatTask` 复用 `GameTaskBase._authorize_input` 或在
   `AutoCombatTask` 覆写 click/send_key 包装检查；补「窗口失焦/任务停用/按住修饰键拒绝输入」
   离线用例。
8. **收尾与集成（P2）**：`AutoCombatTask`/任务失败时 `close_game` 策略；GameAuto 侧把
   `module_mode.task` 指向日常任务并在 GUI/CLI 路径复验；`daily_parser` 有数据源后再补卡片。

## 6. 复现指引（无本机路径依赖）

- 用管理员会话运行 ok-sp（GUI 或 `.venv\Scripts\python.exe -m ok run_task <Task> -c config:config`）。
- 只跑单任务时进程完成任务后即退出，trigger 战斗无法展开；需要持久化 headless（MCP 或自建
  驱动：`OK(config)` + `start_controller.do_start(task, exit_after=False)` + 轮询
  `task.running/task.enabled`，任务完成后保持进程存活并让 executor 继续调度 trigger）。
- 进入副本前确认 `configs/daily-pending.json` 不存在（否则任务在 attach/输入前拒绝）；确认无残留
  `SilverPalaceClient-Win64-Shipping.exe` 僵尸进程（提权侧检查）。
- 观察点：`logs/ok-script.log` 搜 `AutoCombatTask`、`combat check not in combat`、
  `切换角色超时`、`could not find char`、`检测到黄光/红光`；`configs/AutoCombatTask.json`
  在当日保持 `_enabled: true` 与 `Assumed Actions` / `React to Flash` 默认值（现行 UI 配置已中文化精简为 5 项中文键）。

## 7. 2026-12-18 下午落地修复（离线验证；尚未实机复测）

| 本文问题 | 落地内容 | 文件 |
| --- | --- | --- |
| 3.1 一条龙不存在 / 副本流程止于进本 | 新增 `OneDragonTask`：待办 → 邮箱 → 清体力进本 → 副本内驱动 `run_combat_round()` 自动战斗 → 等回主世界 → 收尾确认；复用 `TodoDailyFlowMixin`/`StaminaFlowMixin`/`MailClaimMixin`，进本前 `seed_team_memory()` 预读头像；失败页只识别取证并如实失败，不点「复苏」；`StaminaTask` 保留只开本 | `tasks/one_dragon.py`、`tasks/daily.py`、`tasks/stamina.py`、`config.py` |
| 3.2 入战检测掉帧 | `in_combat()` 加滞回：`Combat Exit Frames`（当日默认 3，2026-12-21 上调为默认 12），单帧未命中先 `next_frame()` 复核，连续 N 帧未命中才退出；`run_combat_round` 与 `check_combat()` 共用 | `tasks/combat/base_task.py` |
| 3.3 战斗头像丢人 | `_slot_char_memory` 槽位记忆 + `get_char_by_pos(..., fallback_name=)`；主世界可先预读；旧对象有效角色优先沿用 | `tasks/combat/base_task.py`、`char_registry.py` |
| 3.4 切人超时/暂失队伍 | `SWITCH_TIME_OUT=3.0s`；超时或长时间认不出队伍改为 `Switch Retry Cooldown`（默认 2s）冷却 + 保持当前角色输出，不再抛 `NotInCombatException` 结束整轮 | `tasks/combat/base_task.py` |
| 3.7 输入守卫缺失 | `BaseCombatTask` 改继承 `GameTaskBase`：click/send_key/send_key_down/mouse_down 走 `_authorize_input`，mouse_up/send_key_up 放行；trigger 入口补旧窗口失效重绑 | `tasks/combat/base_task.py`、`tasks/game_base.py` |
| 3.9 GameAuto 集成 | ok-sp 侧 `config.py` 已注册 `OneDragonTask`；GameAuto 侧同步把 `module_mode.task` 默认值改为 `OneDragonTask`（见 game_auto `games/silver_palace.py` 与 changelog） | 见 game_auto 仓库 |

**当日仍未解决 / 后续演进标注**：
- 整条链（一条龙、修复后的自动战斗、头像记忆）当日未复测；2026-12-19 已完成提权实机整链复测。
- 3.5 读屏：当日 E/Q/F 仍盲发；2026-12-19 已校准处决提示（`execute_prompt.py`）并取消 F 盲发，侦探 6 格子弹（`ammo_state.py`）与满能量条也已接入；E/Q CD 与切换槽数值仍待校准。
- 3.6 红黄闪光当日实机 0 命中（后续已优化阈值并入库提示音主模板，实机音频验收仍待补）。
- 3.8 僵尸进程默认只检测不自动清理（`自动清理残留进程` 默认关闭）；失败页自动点击「复苏」与通关回沙漏领奖已于 2026-12-20 接入（见文首补注）。
  「复苏」（是否消耗道具未取证）；失败后需人工退出副本。副本结算/领奖页从未到达，不做猜测点击。
- `daily_parser`（每日进度卡片）无日志源，仍未接入。

## 8. 2026-12-18 晚：1080p 实战视频复核、轮询盲区修复与声音识别接入（离线验证）

### 8.1 1080p 战斗视频复核与视觉闪光优化

新下载并逐帧复核 3 段 1080p 实战视频（均存档在 `.temp/videos/`，不入库）：

- `BV1njUazaEpL`（50 级侦探无伤单人勋章骑士，481s）：大量黄/红全屏十字闪光，另含 2 次真红闪；
- `BV1N8C1zaEAP`（战斗系统讲解，406s）：黄 18 / 红 5（360p 初筛口径），含火焰与近景误报帧；
- `BV1fkCRz5ECF`（灰姑娘实机战斗，65s）：火焰技能 VFX，旧检测器在 frame 1055 / t=35.17s 误报 yellow。

旧阈值在 1080p 全分辨率下的根因与修复：

1. **橙红火焰被当成红光**：旧 `red_h_max=8` 把 H≈2-5 的橙红火焰纳入红光；新阈值红光主分支
   `H>=165`（品红/绯红 165-179），`red_h_max=0`，红线颜色 `H<=8` 不再匹配；
2. **黄光/火光颜色分离**：新黄光 `H 14-45`（`yellow_s_max` 可配置，默认 255）；实测真黄光
   H 中位 17-20，火焰橙黄 H 中位 11-15；
3. **单臂 OR 误报**：旧黄光规则允许「横臂 OR 竖臂」通过——火焰竖柱（`row_cov=0.13`）、人脸
   近景高光、横向火线都能单臂过线；新规则要求横竖两臂都有证据 + 臂强度/十字强度守卫；
4. **亮场景远距红光漏检 / 红黄同时满足误判**：红 `total>=50k` 整体保留，亮场景远距红光
   （如 `BV1nj f10863`）用 `total>=8k & row_frac>=0.40 & col_frac>=0.05` 例外找回，且该帧
   以前被旧阈值判成 yellow（按成右键化解），新阈值正确返回 red。

离线全分辨率复核（组=闪光事件；T1 最后对黄光守卫做了一次微调，下表为微调前完整扫描口径）：

| 视频 | 旧阈值（组） | 新阈值（组） | 说明 |
| --- | --- | --- | --- |
| BV1njUazaEpL | 黄 75 / 红 7 | 黄 70 / 红 8 | 火焰阶段误报被丢弃，找回 499/761/852/938/1448 等低亮度真闪光；`f10863` 改判 red |
| BV1N8C1zaEAP | 黄 27 / 红 6 | 黄 19 / 红 4 | 清掉火焰/近景 `f9087/f10515/f10606` 等误报，找回 `f866/f1965/f2534/f3018/f7270` |
| BV1fkCRz5ECF | 黄 1 / 红 0 | 黄 0 / 红 0 | 火焰 VFX 误报清零 |

新增脱敏回归夹具（`ok_templates/`，已按 `mask_private_frame` 同口径涂黑 UID/延迟与 B 站水印）：
`combat_flash_yellow_combat_nj1636.jpg`、`combat_flash_yellow_combat_nj499.jpg`、
`combat_flash_yellow_combat_n8_2534.jpg`、`combat_flash_red_combat_nj10863.jpg`、
`combat_flash_red_combat_nj10455.jpg`、`combat_flash_fire_negative_bv1fk_1055.jpg`、
`combat_flash_fire_negative_n8_10515.jpg`、`combat_flash_fire_negative_n8_10606.jpg`、
`combat_flash_fire_negative_n8_9087.jpg`（来源视频/帧号/时间见 `tests/test_combat_detection.py` 注释）。
`CombatFlashDetector` 新增 `last_metrics`/`last_detection` 属性供诊断日志复用；`flash_detector.py`
离线测试 11 项全部通过。

已知边界：极低饱和「粉白红闪」变体、奖励界面金色光束仍可能与真闪光相似，静态阈值难完全区分，
后续若实机出现误判/漏判需继续补帧；本轮全分辨率组数为离线复核口径，最终微调后未再重扫全量。

### 8.2 闪光轮询盲区修复

- `BaseCombatTask.hold_action_key()` 以前用 `send_key(text, down_time=0.9~1.2)` 整段阻塞，角色长按 E
  期间完全看不到闪光；改为 `send_key_down(text)` → `combat_sleep(duration)`（~30fps 取帧检测）→
  `finally: send_key_up(text)`（异常/失焦也会松开按键）；离线桩无 down/up 时退回旧 `send_key`。
- `BaseChar._press_action()` 确认循环里 `next_frame()` 后补 `poll_flash(frame)` + 小睡 20ms；
- `BaseCombatTask._perform_switch()` 每轮循环先 `poll_flash()`，等待 `sleep` 改 `combat_sleep`。
- 主循环/角色 `sleep` 路径原本已有 `poll_flash()`，本轮补齐上述三处盲区。

### 8.3 实机诊断与防重复按键

- 新增配置 `Flash Diagnostic Seconds`（默认 5s，0 关闭）：周期输出 `[FLASH] 轮询诊断: ... 帧数/
  命中次数（含音频）/峰值 yellow_total/red_total`。2026-12-18 白天实机 0 命中无法区分「没遇到闪现」
  「轮询没跑」「阈值/画面不符」，下一次实机可直接据此定位；
- 新增配置 `Flash Action Cooldown`（默认 0.35s）：视觉与声音命中同一 kind 共享冷却，同一段闪光
  只按一次键；`reset_combat_state()` 清空冷却与计数。

### 8.4 声音识别接入与提示音取证

- 新增 `tasks/combat/flash_audio.py`（纯标准库 + numpy/comtypes/psutil，不写音频文件）：
  - `ProcessLoopbackCapture`：Windows `ActivateAudioInterfaceAsync` + `AUDIOCLIENT_ACTIVATION_PARAMS`
    （`PROCESS_LOOPBACK` + `INCLUDE_TARGET_PROCESS_TREE`）捕获目标游戏进程树输出音频，48kHz 单声道
    float32（可配 16k 下采样），不依赖系统默认输出设备；PID 支持 pid/hwnd/进程名/前台窗口；
  - `AudioCueDetector`：黄/红 WAV 模板 FFT 归一化互相关（逐 kind 阈值/冷却/同段锁存去重），
    无模板时可配频谱兜底（默认只产 `'cue'` 诊断事件，不冒充黄/红）；
  - `FlashAudioMonitor`：后台线程持续采集+检测，`poll_nowait()` 返回命中 kind 列表；不可用/
    非 Windows/旧 build/激活失败/PID 失败均写入 status/error 优雅降级；
- `BaseCombatTask` 在 `run_combat_round()` 启动监视器（`finally` 停止），`poll_flash()` 同时消费
  yellow/red 事件；黄→右键化解、红→Shift 闪避，与视觉共用冷却；配置 `React to Flash Audio`（默认开）、
  `Flash Audio Yellow/Red Template`（默认 `assets/sounds/flash_yellow.wav` / `flash_red.wav`）、
  `Flash Audio Threshold`（0.55）、`Flash Audio Cooldown`（0.40s）；无窗口/模板缺失/采集不可用只
  告警一次并退回纯视觉；
- **2026-12-18 当日视频音频取证结论（已被 2026-12-19 `docs/flash_audio_research_20261218.md` §7 推翻）**（当日 113 例黄/42 例红汇总）：
  1. B 站 1080p 视频中**分离不出稳定的「闪光前/同时」预警提示音模板**；跨事件平均波形相干度与
     控制窗无差别，BGM/解说/敌人音效污染严重；
  2. 黄光后 `+0.10~+0.20s` 的 5-14kHz 高频爆发是玩家右键化解成功的「打铁声」（晚于闪光 100-200ms），
     只能做化解成功确认，不能当预警触发；
  3. 红光与黄光有粗频段差异：红光闪光前/同时 700-3000Hz 偏高约 2.5~3.1dB、闪光后偏低频，黄光
     闪光后 8-14kHz 偏高约 8~9dB，但跨事件不稳定，不可直接做模板；
  4. 新找到红光大样本视频 `BV1tpmfzEESX`（38 次：22 黄/16 红）、`BV1XYUFz8EL5`（41 次：21 黄/20 红）
     及教学视频 `BV1KoUPzhEn9` / `BV1erCtzcEos`（后两者解说覆盖严重）；
- **下一步实机标定（必须）**：在谐振效应训练/战斗教学把 BGM/语音调低，用 WASAPI loopback 48kHz +
  30fps 帧号同步录制 ≥15 次黄光 + ≥15 次红光（可用新增工具
  `tools/record_process_audio.py --seconds 120 --out .temp/flash_calibration.wav`，管理员运行，
  同名 `.json` 记录起止 epoch，可与 `logs/ok-script.log` 的命中时间戳对齐；文件只存 `.temp/` 不入库），
  核对闪光前 `[-0.2,+0.05]s` 是否有稳定提示音；有则
  切出两个 0.05~0.4s 单声道 WAV 放到 `assets/sounds/flash_yellow.wav` / `flash_red.wav`（或配置里
  填绝对路径），再用实机复核阈值/误报；无则保留视觉为主，或把黄光 `+0.1s` 高频爆发仅作化解成功确认。
  **未提供模板前，声音通道不会触发按键**（`_start_flash_audio` 告警一次后退回纯视觉）。

### 8.5 验证结果与未完成项

- 全量离线测试：`.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v`
  → **455 项通过**（含 `test_flash_audio.py` 35 项、`test_combat_detection.py` 11 项、
  `FlashActionTest` 长按/确认/切人轮询/声音事件/监控启停/降级用例）；
- 真实设备探针（T2，本机 Win11 26200）：`ProcessLoopbackCapture` 对自身进程成功激活，48k/16k 均
  稳定产出 20ms 单声道 float32 块，stop 后线程退出；不存在进程名返回清晰错误不抛异常（但**未对
  游戏进程实测**，且未在低权限进程下验证提权游戏）；
- 仍未做：实机复测（视觉新阈值 + 诊断日志 + 轮询盲区修复）、声音模板实机录制标定、
  `docs/validation.md` 验证单更新（需实机复测后填写）；
- 当日既有未解决项说明（3.1 结算/领奖、3.5 F 处决与侦探资源读屏、3.8 失败页复苏已于 2026-12-19/20 落地，其余状态以 `docs/validation.md` 为准）。

