# ok-sp

《白银之城》（Silver Palace）的自动化脚本工程，基于 [ok-script](https://github.com/ok-oldking/ok-script) 构建（ok-script 3.0.13 / Python 3.12）。

> **2026-12-21 扩展功能（参考其他 ok-sp / ok-spa / silverpalace-auto 项目补齐；全部默认关闭、离线/合成帧验证，未实机取证）**：
> 日常（一键登录/小月卡、活动签到、漫游足迹礼盒、一键派遣、阶段计划、补活跃、邮件亮灰多状态、侦探行令周经验上限）、
> 历练增强（自选分类/副本/难度、预算/双倍/预留、多场续战、队列、周本重案回顾）、
> 活动（咖啡工坊、红藤秘弈、希尔伯特旅馆、皇家骑术竞技赛）、自动推进/跳过剧情、自动收集线索、
> 异常 5 秒重试/连续 5 次失败暂停通知、诊断包、预览 UID 遮挡。详见下方「2026-12-21 扩展功能」。
>
> **状态：启动链路 + 一条龙整链（2026-12-19 提权实机跑通：冷启动 → 待办 → 邮箱 → 城市地产 →
> 清体力副本自动战斗 → 回主世界 → 侦探行令 → 收尾；见下方「一条龙」与 `docs/validation.md`）。**
>
> **2026-12-20 提权实机复测（客户端 1.0.0.36，启动器版本目录 1.2.8.2416；详见下方「一条龙」）**：
> ① 冷启动轮启动器段全通过，但新版首启「正在编译着色器」5 分钟以上，把 `Title Screen Timeout`
> （300s）耗尽后误报「等待标题页超时」并连带禁用一条龙 → 已修（编译中暂停标题页计时 +
> `SHADER_COMPILE_MAX_SEC` 熔断，`ShaderCompileWaitTest`；修复后未再实机复现编译场景）；
> ② 游戏停在标题页时手跑「启动游戏」接管 → 23s 确认主世界；③ 主世界起一条龙：待办领取 1 项 →
> 邮箱「领取全部」（默认口径）→ 城市地产 +7223 与预览一致 → 进「实战锻炼」自动战斗 → **54s 后输入
> 守卫 `user_busy`（外部鼠标左键被按住）让位停止**（该停止已按使用者 2026-12-20 口径移除：外部键鼠
> 按住不再停止，只保留任务停止/失焦/窗口身份校验），「等回主世界 → 侦探行令 → 收尾」本轮
> 未执行，账本无残留。**本轮被测代码不含历练领奖闭环**（同机另一会话在运行期间并发接入），
> 当前工作区的一条龙整链仍需一次无中断的实机复测。
> 2026-12-20 后续改动：输入守卫删除 `user_busy`；失败页识别到「战斗失败」标题 + 下方「复苏」按钮后
> 直接点「复苏」（使用者确认不消耗道具），等回主世界后本轮不领奖并继续后续步骤（离线单测覆盖，
> **自动点击「复苏」路径尚未实机复测**）。
>
> **2026-12-20 补「历练领奖闭环」（离线夹具/单测通过，实机待验收）**：进入副本本身不扣精力，
> 通关后要回沙漏按 F「领取奖励」选 x1（消耗 30）/ x2（消耗 60）才真正扣精力。使用者 4 张
> 1919x1079 实机截图（`training_claim_world.png` 6m 徽记、`training_claim_prompt.png`「F 领取奖励」、
> `training_claim_dialog.png` 弹窗 120/240、`training_claim_success.png`「历练成功」「消耗：30」，
> 左下 UID/延迟已涂黑）接出 `TrainingClaimFlowMixin`（`tasks/training_claim.py`）+ 纯逻辑
> `tasks/training_rules.py`：回到主世界后找沙漏（徽记模板 `training_claim_marker` 或中央「Nm」距离文字，
> 找不到按 `Claim Scan Turn Pixels` 逐步转镜头，必要时对准/靠近）→ F → 核对弹窗与蓝底选中档位 →
> 写 ActionJournal → 点「领取奖励」→ 核验「历练成功」+「消耗：N」= 所选档位消耗 → 点「退出历练」；
> 不点「再来一次」。副本内只读 OCR「击败所有敌人：N/10」与倒计时写日志/失败取证。
> `main_world_key_tab` 模板收紧为 Tab 文字本体（(1835,1032,28,16)），修掉旧 47x27 键帽模板在
> `training_claim_prompt.png` 只到 0.689（<0.70）导致主世界被误拒的问题。**实机跑通前不要当成已验收能力。**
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
> 矩阵已回归，副本清单（5 个分类；2026-12-21 补全「行装整顿」后共 21 个副本：分类/名称/材料/体力/网格布局）见 `tasks/training_dungeons.py`；
> 点关卡「前往」后游戏自动切到地图并设好传送点，右侧显示所选关卡详情（消耗精力、可获得奖励、
> 「快速移动」），该页面夹具 `daily_training_map.png`（UID 已涂黑）与标记 OCR 已回归；
> 可配置关卡/刷本流程于 2026-12-21 按参考项目补齐（`TrainingFlowMixin` + `training_plan.py`，自选分类/副本/难度、
> 预算/倍率/预留、多场/队列/周本；**默认关闭、未实机取证**，见上方「2026-12-21 扩展功能」）。标题页与待办事项日常在 ACE 保护的游戏进程内，使用者已确认 ACE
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
> 2026-12-19 提权实机 1.0.0.31 两处启动/守卫修复：① `AutoStartGameTask` 同步调 `LauncherTask.run()`
> 时 LauncherTask 不在 onetime 队列（`_enabled=False` 常态），输入守卫误判 stopped 拒绝点启动器
> 「开始游戏」→ `delegated_task_run` 委派标记（守卫改看 `executor.current_task` + 委派上下文）；
> ② 「更新已完成，请重新启动游戏」弹窗文字先 OCR 到、按钮还在淡入时首次点击被吞（干等 180s 超时）
> → `_handle_update_restart_dialog` 先等 1.5s 稳定、点后每 20s 未重启就重新定位「确认」再点（最多
> 3 次，总预算 180s）。两处均有离线回归（`tests/test_input_guard.py`、`tests/test_launcher_safety.py`、
> `tests/test_launcher.py`）。
> 2026-12-19 提权实机接入「城市地产」收益（`tasks/estate.py` 的 `EstateFlowMixin` +
> `EstateDailyTask`，任务页隐藏；一条龙新增 `Run Estate` 开关，默认开、排在邮箱之后/清体力之前）：
> 主世界 ESC → ESC 菜单「地产」入口（OCR 文案「地产」约 (1332,584)，模板 `estate_menu_entry`
> 从 `esc_menu.png` 标注导出）直接进入城市地产页（无需经「城中动向」）→ 页面锚点「城市地产」
> 「里程碑」「计划阶段」模板全部命中 → 读右上两栏余额、收益面板两栏金额/速率、状态标签与里程碑
> 就绪度 → 可领取（`当前可领取`/`已达上限`）时点标签中心领取，点前写 ActionJournal，点后
> 按 `estate_rules.verified_income` 核对余额增量/金额清零/速率与里程碑不变/进入正冷却 → ESC×2
> 回主世界；冷却中直接跳过；里程碑就绪只记录不点（就绪态/回执未实机取证）。新增 1920x1080 实机
> 夹具 `ok_templates/estate_ready.png`（已达上限，余额 14,500/41,000、可领取 19,437/0、+9/+0 每分钟）、
> `estate_collectible.png`（冷却后当前可领取 77/0）、`estate_cooldown.png`（领取后 33,940/41,000、
> 04:04 后可领取、金额 5/0），左下 UID/延迟已涂黑；新增模板 `estate_title` / `estate_plan` /
> `estate_milestone` / `estate_menu_entry`。识别回归并入 `tests/test_launcher_page.py`，
> 逻辑/流程回归 `tests/test_estate.py`。
>
> 2026-12-19 **城市地产实机验证**（管理员 `run_task EstateDailyTask`）：① 18:41 主世界起完整一轮
> 42s：ESC→地产入口(1354,600)→约 10s 进城市地产页→读数「余额=(33940,41000) 可领取=(311,0)
> 速率=(9,0) 里程碑=(100,10000) 里程碑就绪=False 可领=True」→点「当前可领取」(357,113)→4s 后
> 核对通过「余额 (33940,41000)→(34251,41000)（+311 恰等于预览）冷却 297s」→ESC×2 确认回主世界，
> 待核验账本无残留；② 18:43 冷却中复跑：读数「可领取=(14,0) 冷却=186s」→跳过、不点击→ESC×2 回主世界；
> ③ 更早的「已达上限」状态（余额 14,500/41,000、预览 19,437→到上限 19,440）同样点击 (369,113)
> 成功领取进入冷却（手工探针取证）。
>
> 2026-12-19 **一条龙整链实机复测（含城市地产，19:10:39–19:15:42，303s）**：主世界起
> 待办领取 0 项 → 邮箱「领取全部」→ 城市地产读数「余额=(34458,41000) 可领取=(63,0)」→ 点
> 「当前可领取」(357,113) → 2s 内核验「余额 (34458,41000)→(34521,41000)（+63 恰等于预览）
> 冷却 299s」→ ESC×2 回主世界 → 历练副本 1 轮（进本、自动战斗、回主世界）→ 侦探行令
> 「纪事」「行录」均收取成功（行录弹出确认框后点「确认」，按钮消失即回执）→ 收尾确认主世界；
> 收尾日志「一条龙完成：待办领取 0 项；邮箱领取完成；城市地产普通收益已领取并核验；历练副本 1 轮；
> 侦探行令 纪事已收/行录已收」。`configs/daily-pending.json` 无残留。
> 当天实机暴露并修掉两处城市地产读屏问题：① 领取后金额归零时全屏 OCR/彩色 2x 常漏检「0」或把
> 右栏 0 读成 C（只有灰度 3x 稳定）→ 金额改成「全屏 OCR + 灰度 3x + 彩色 2x」三源投票，零值单源
> 可采信、非零必须多数票；② 可领取「67」被灰度 3x 误读成 64 导致回执失败 → 多数票取 67；同时
> 回执轮询在未通过时继续取新帧复核（不重复点击），`Allow Single Column Extra` 实机流程默认开
> （读基线到点击跨过 1 个速率 tick 时余额增量允许单栏恰好多 1，其余仍严格）。两次失败遗留的
> pending 均经人工核对「余额增量与预览一致、冷却已开始」后删除，不是脚本自动清除。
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
> 2026-12-20 使用者提供实机 1080p 队伍轮盘截图（`ok_templates/party_hud_firtho.png`，1919x1079，
 > 左下 UID/延迟已按 `party_hud.png` 同口径涂黑）：1 号侦探 / 2 号劳伦 / 3 号馨西亚二世（Cynthia II）/
 > 4 号法索（Firtho，斜角诊所医生），补 `char_firtho`（bbox (278,858,34,38)）与 `char_cynthia_ii`
 > （bbox (198,962,42,40)）头像模板，分别导出 `assets/templates/char_firtho_1919x1079_278_858.png` /
 > `char_cynthia_ii_1919x1079_198_962.png`，`characters.py` 注册的 6 个角色现在都已有模板；同帧
 > 1/2 号位仍命中 `char_detective`（0.930）/`char_lorin`（0.893），3/4 号位新模板自匹配 1.000；
 > 3 号位不误报阿芙（`char_afu` 0.649）、4 号位不误报考狄莱；旧四角色夹具 4 号槽位框内对 `char_firtho`
 > 最高 0.493（`main_world.png`）、3 号槽位框内对 `char_cynthia_ii` 最高 0.626（`party_hud.png`），
 > 阈值 0.70 下全不命中；离线回归见 `tests/test_launcher_page.py`。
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

## 2026-12-21 扩展功能（默认关闭、未实机取证）

参考其他 ok-sp / ok-spa / silverpalace-auto 项目补齐；离线测试通过，但页面坐标/文案/模板均未在本工程
实机校准。启用前按 `docs/validation.md` 的校准顺序补截图夹具并单独手跑；所有新功能默认关闭，不会
改变已实机验证的一条龙默认链路。

| 能力 | 模块 | 入口 / 开关（默认关闭） |
| --- | --- | --- |
| 阶段计划领取 | `tasks/stage_plan.py` + `stage_rules.py` | 一条龙 `Run Stage Plan` |
| 一键派遣（地产协助） | `tasks/dispatch.py` + `dispatch_rules.py` | 一条龙 `Run Estate Dispatch` |
| 活动签到 7 格 | `tasks/signin.py`（复用 `sign_rules`） | 一条龙 `Run Sign In` |
| 漫游足迹礼盒 20–100 | `tasks/roam.py`（复用 `sign_rules`） | 一条龙 `Run Roam Gifts` |
| 补活跃（峰值咖啡/绿色消耗品） | `tasks/active_boost.py` + `boost_rules.py` | 一条龙 `Run Active Boost` |
| 邮件「领取全部」亮灰多状态 | `tasks/mail.py` | `Verify Mail Button State`（一条龙配置页） |
| 侦探行令周经验上限守卫 | `tasks/detective_pass.py` | `Pass Weekly Cap Guard`（默认开，仅减少点击） |
| 一键登录 / 小月卡 | `tasks/entry_flow.py` 接入 `LauncherTask` | `启用一键登录` / `自动领取小月卡` |
| 历练增强（副本/难度/预算/倍率/预留/续战/队列/周本） | `tasks/training_plan.py`、`training_flow.py`、`stamina.py`、`training_claim.py` | 一条龙 `Run Stamina` + `Training Category/Dungeon/Difficulty/Multiplier/Max Runs/Stamina Budget/Reserve Stamina/Queue` |
| 咖啡工坊 | `tasks/coffee_flow.py` + `coffee_rules.py` + MIT `third_party/spcoffee/` | 一条龙 `Run Coffee Workshop` |
| 红藤秘弈 | `tasks/vine_flow.py` + `vine_rules.py` + MIT `tasks/vine/` | 一条龙 `Run Vine Gambit` |
| 希尔伯特旅馆 | `tasks/hotel.py` + `hotel_rules.py` | 一条龙 `启用希尔伯特旅馆` |
| 皇家骑术竞技赛 | `tasks/race.py` + `race_rules.py` | 任务页独立任务「皇家骑术竞技赛」`启用皇家骑术竞技赛`（无入口导航，需手动到赛前页） |
| 自动推进/跳过剧情 | `tasks/quest_flow.py` + `quest_rules.py` | 任务页触发区「自动推进剧情」（`_enabled=False` 默认） |
| 自动收集线索 | `tasks/clues_flow.py` + `clues_rules.py` | 任务页触发区「自动收集线索」（`_enabled=False` 默认） |
| 异常重试 / 暂停通知 | `tasks/resilience.py`、`tasks/notify.py` | 一条龙每步 `_step_resilient`：5s 重试、连续 5 次失败暂停+通知；`Retry Delay Seconds` / `Max Consecutive Failures` |
| 诊断包 | `tasks/diagnostics.py`、`tools/export_diagnostics.py` | `.venv\Scripts\python.exe tools\export_diagnostics.py --output <zip>`（脱敏，默认不含截图） |
| 预览 UID 遮挡 | `tasks/preview_privacy.py` | `config.py` 安装 `screenshot_processor`：预览/保存截图左下 UID 马赛克 +「UID 已隐藏」 |

- 一条龙 `Run Stamina` 兼容旧配置：分类/副本/难度/倍率/预算/预留/队列/续战全为默认时仍走已验证的
  `Max Dungeon Runs` 链路；任一项改用增强配置才进入 `TrainingFlowMixin.run_training_session()`。
- 参考项目许可：`third_party/spcoffee/`（Qian0318/sp-auto-coffee，MIT）与 `tasks/vine/`（Gloaming02/silverpalace-auto，MIT）
  保留了原 LICENSE 与来源说明；其他参考实现只借鉴行为/文案/流程，未拷贝代码或素材。
- 新增离线测试在各模块同名的 `tests/test_*.py`，以及 `tests/test_one_dragon_extended_20261221.py`、
  `tests/test_launcher_entry_20261221.py`。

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
├── tasks/training_claim.py    # TrainingClaimFlowMixin（回沙漏领奖：找提示→F→选档→核验→退出历练）
├── tasks/training_rules.py    # 历练进度/领奖弹窗/蓝底选中态/回执核验（纯逻辑）
├── tasks/mail.py              # MailClaimMixin + MailDailyTask（邮箱：ESC→邮件图标→领取全部→退回主世界）
├── tasks/detective_pass.py    # DetectivePassFlowMixin + DetectivePassDailyTask（侦探行令：纪事/行录各一次「一键收取」）
├── tasks/pass_rules.py        # 侦探行令顶部页签金环判定（纯逻辑 + 像素度量，夹具离线可测）
├── tasks/combat/              # 自动战斗框架（characters / character / char_registry / custom_team / base_task / auto_combat / hotkeys / flash_detector / flash_audio）
├── tasks/framework/           # 借鉴机制层（evidence / journal / frame_gate / orchestrator / reward_cycle / adapters，纯逻辑）
├── tasks/inspection.py        # 只读核验任务（整窗 OCR / 按模块巡检，不点击）
├── tasks/estate.py            # EstateFlowMixin + EstateDailyTask（城市地产：ESC→地产→读数→领取→回执→回主世界）
├── tasks/estate_rules.py      # 城市地产回执判定（余额增量/冷却/里程碑，纯逻辑）
├── tasks/sign_rules.py        # 签到 7 格状态机 + 漫游足迹五档判定（纯逻辑）
├── tasks/detective_rules.py   # 侦探行令页签/经验自洽判定（纯逻辑）
├── tasks/flow_base.py         # PageSkeletonTask：页面骨架统一管线（读数→规则→坐标点击→账本→回执核验）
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

> **2026-12-19 任务页整理 + 2026-12-20 月度任务**：任务页日常只保留「一条龙」主入口——待办/邮箱/城市地产/清体力/侦探行令
> 都是它的配置开关（`Run Todo Daily` / `Claim Mail` / `Run Estate` / `Run Stamina` / `Run Detective Pass`，
> 排在配置页最前）；**2026-12-20 晚新增「商城月度采购」并按使用者要求放在启动一条龙时检测执行**：
> 一条龙配置页最前新增 `Run Mall Monthly` 开关（默认开）——启动时先看 `configs/mall-monthly-state.json`，
> 本月尚未采购才自动走 ESC 商城 → 思绪兑换 → 思维砂砾 → 买满审视弹/解谜弹并记录月份，本月已购则只跳过；
> 限购每月 1 号刷新。任务页不再有独立月度/触发采购任务（`MallMonthlyTask` 退为隐藏调试壳）。
> 任务页显示手动区「一条龙」「启动游戏」+ 触发区「自动战斗」。
> 五个子流程独立任务壳（`TodoDailyTask` / `MailDailyTask` / `EstateDailyTask` / `StaminaTask` /
> `DetectivePassDailyTask`）、`AutoStartGameTask` 预钩子、两个只读巡检开发工具
> （`ScreenReadTask` / `DailyInspectionTask`）与 7 个未取证骨架页保留注册但 `visible=False`
> （需要时临时改回可见或走 MCP/诊断页）。框架「Develop」侧栏固定为 脚本/模板/诊断/插件，
> 任务不能原生挂进去；诊断页已有 OCR/截图开发工具。

| 任务 | 说明 |
| --- | --- |
| `LauncherTask`「启动游戏」 | 定位启动器 → 拉起 → 等界面 → 点开始 → 等客户端进程 → 点标题页 →（可选）主世界 HUD 确认 |
| `AutoStartGameTask`「自动拉起游戏」 | `enable_after_start`：任何任务前检查，游戏没开就调 `LauncherTask` |
| `MallMonthlyTask`「商城月度采购」 | **2026-12-20 新增（7 张截图取证；任务页隐藏的调试壳，实际由一条龙启动时 `Run Mall Monthly` 开关检测执行；限购每月 1 号刷新）**：`visible=False`，单独手跑无条件走流程、不读写月度状态；流程：主世界 ESC → ESC 菜单「商城」→ 商城页左侧「思绪兑换」→ 必须确认在「思维砂砾」页（按两页独有物品判定，共享商品名不参与）→ 只在思维碎片页时点顶部「思维砂砾」页签并复核 → 只买「审视弹」「解谜弹」并买满 → 核对余额≥消耗 → 点「确认」前写 ActionJournal（`mall_monthly`）→ 只认「已获得」浮层且数量=购买数量后 confirm → 关闭浮层 → 第二件 → ESC 回主世界；别的商品/页签/入口/减号/双箭头不点；细则见下文「商城月度采购」 |
| `OneDragonTask`「一条龙」 | **2026-12-18 新增 / 2026-12-19 加城市地产与侦探行令 / 2026-12-20 加历练领奖与失败页复苏、启动时商城月度检测（离线）**：先检测商城月度采购（`Run Mall Monthly`，默认开：`configs/mall-monthly-state.json` 的 `purchased_month` 等于当前月份则只跳过，否则自动买满审视弹/解谜弹并记录月份；失败不记、下次重试）→ 待办事项领取 → 邮箱「领取全部」→ 城市地产（ESC→地产，可领则点「当前可领取/已达上限」并核验余额增量/冷却，冷却或里程碑就绪跳过）→ 清体力进「实战锻炼」副本 → 副本内自动战斗 → 等回到主世界 → 回沙漏找「F 领取奖励」→ 弹窗选 x1/x2（默认 x1=30 精力）→ 写账本点「领取奖励」→ 核验「历练成功」+「消耗：N」→「退出历练」回主世界（不点「再来一次」；`Run Stamina` 内完成）→ 侦探行令「纪事」「行录」各点一次「一键收取」→ 收尾确认；`Run Mall Monthly` / `Run Todo Daily` / `Claim Mail` / `Run Estate` / `Run Stamina` / `Run Detective Pass` / `Max Dungeon Runs` / `Claim Reward Multiplier` 等可配；「战斗失败」页识别标题 + 下方「复苏」后直接点击（使用者 2026-12-20 确认不消耗道具，不写账本、本轮不领奖、等回主世界），继续后续轮次/步骤 |
| `TodoDailyTask`「待办事项日常」 | 主世界 ESC → 待办事项 → 城中漫游页签 → 领取可见的「领取」奖励 → ESC 退回主世界 →（默认）邮箱领取；不点「前往/进行中」、不滚动、不切页签 |
| `MailDailyTask`「邮箱领取日常」 | 主世界 ESC → 右上邮件图标 → 邮件页「领取全部」→ ESC 退回主世界；不删邮件、不单封领取、不滚动列表 |
| `EstateDailyTask`「城市地产收益」 | **2026-12-19 新增（实机取证，任务页隐藏，日常走一条龙 `Run Estate`）**：主世界 ESC → ESC 菜单「地产」入口 → 城市地产页（模板/OCR 锚点「城市地产」「里程碑」「计划阶段」全部命中）→ 读余额/可领取/速率/冷却/里程碑 → 可领取时点「当前可领取/已达上限」→ 按 `estate_rules.verified_income` 核对（金额清零、余额增量=预览、速率/里程碑不变、进入正冷却）→ ESC×2 回主世界；冷却中跳过；里程碑就绪只记录并跳过（未授权/未取证，不点） |
| `DetectivePassDailyTask`「侦探行令收取」 | **2026-12-19 新增（使用者实机取证）**：主世界 ESC → 侦探行令 → 顶部中间页签「纪事」→「一键收取」→ 点回「行录」→「一键收取」→ ESC 退回主世界；页签用金环判定（`Pass Tab Gold Threshold`），不点「解锁「真理的信标」」（付费）、不点单条领取、不滚动、不切子页签 |
| `StaminaTask`「清体力」 | 主世界 ESC → 待办事项 → 历练 → 日常筹备 → 实战锻炼「前往」→「快速移动」→ 走到沙漏边按 F「开启历练」→ 详情页「进入历练」→ 确认进入副本；只负责开启副本，战斗/回沙漏领奖/回主世界由一条龙接管 |
| `AutoCombatTask`「自动战斗」（trigger） | **默认关闭**（本机配置已启用）。触发任务按 0.1s 轮询：战斗检测（带 `Combat Exit Frames` 滞回）→ 认队伍角色（槽位头像记忆兜底）→ 当前角色 `perform()` 循环 → 退战/阵亡/超时/停止收尾；E/Q 盲发（`Assumed Actions` + 发键冷却）、F 处决仅在识别到 F 键帽 + 红白圆环提示时按（`action_available('execute')` 门控，不再盲发）、红黄闪光自动右键化解/Shift 闪避（`React to Flash`）；切人超时改为冷却回退当前角色输出；所有输入经输入守卫 |
| `ScreenReadTask`「当前画面 OCR（只读）」 | 开发者只读工具（任务页隐藏）：整窗 OCR，日志输出识别文字；**只读不点击**，零风险 |
| `DailyInspectionTask`「日常只读巡检」 | 开发者只读工具（任务页隐藏）：按模块识别当前页面文案，报告「观察到/未确认」；**明确观察到≠日常完成**，不点击 |
| `EstateIncomeTask` / `SignInFlowTask` / `RoamFootprintTask` | **页面骨架，默认禁用**。地产收益（骨架类名保留；实机流程在 `EstateDailyTask`，避免共用 `configs/<类名>.json`）/ 活动签到 / 漫游足迹礼盒；坐标走配置、留空拒绝点击、判定逻辑离线可测 |
| `DetectivePassTask` / `CoffeeWorkshopTask` / `ScarletGambitTask` / `HilbertHotelTask` | **页面骨架，默认禁用**。侦探行令 / 咖啡工坊 / 红藤秘弈 / 希尔伯特旅馆；同上的取证口径。注意侦探行令的**实机流程**在 `DetectivePassDailyTask`（`tasks/detective_pass.py`），骨架类名故意不同以免共用 `configs/<类名>.json` |

**配置分两层（2026-12-19 调整）**：安装路径属于「这台机器」，不属于「这个任务」，所以从
`LauncherTask` 搬到全局设置页「Game Install」（`tasks/game_env.py`，落 `configs/Game Install.json`）；
任务配置只留「怎么点、等多久、怎么算成功」。旧版写在 `configs/LauncherTask.json` 里的
`Launcher Path` / `Game Exe` 等会在启动时自动迁移（全局配置已存在则不覆盖）。

全局「Game Install」（设置页标签，所有任务共用）：

- **Install Root**：安装根目录（含 `Launcher.exe` 的那一层）。只填这一项就够，启动器路径按固定布局派生。
- **Launcher Path**：官方启动器 `Launcher.exe` 完整路径，留空 = `<Install Root>\Launcher.exe`。
  两者都留空时按 环境变量 `GAMEAUTO_SILVER_PALACE_LAUNCHER` → 注册表卸载项
  `...\Uninstall\SilverPalaceLauncherCN` 的 `InstallLocation` / `DisplayIcon` 自动定位。
  填了但文件不存在 → 直接报错，不再偷偷回退（避免「以为走了官方启动器」）。
- **Game Exe**：游戏本体进程名（不是路径），默认 `SilverPalaceClient-Win64-Shipping.exe`。换了 build
  才需要改；`SilverPalaceClient.exe`（UE 引导壳）、`SilverPalaceLauncherCN.exe`、
  `SilverPalaceMonitorCN.exe` 都不能当游戏进程。
- **Allow TapTap Shortcut**：默认开。官方启动器解析不到时，校验桌面 `白银之城.url` 并发送
  TapTap 启动请求（登录/验证码/更新仍手动完成）。显式配了启动器路径却打不开时不走这条路。
- **Clean Zombie Processes**：默认 `False`。检测到无可见窗口/无响应且 1 秒 CPU 增量 < 5ms 的旧
  客户端时，默认直接报错提示手动结束；打开后才强制结束该进程。

`LauncherTask`「启动游戏」的任务配置（GUI「任务配置」页可改，落 `configs/LauncherTask.json`）：

- **Start Button Texts**：`开始游戏/进入游戏/点击开始/启动游戏`，OCR 候选文案（字符间空格不敏感）。
  启动器按钮若是 `PLAY` 之类，必须补进来，否则只会干等到超时。
- **Title Screen Texts**：`CLICK TO START`，标题页文案（空格不敏感，实机 OCR 会识别成 `CLICKTOSTART`）。
- **Main World Features**：主世界 HUD 特征名，逗号分隔，默认
  `main_world_key_h,main_world_key_alt,main_world_key_tab`（来自 `ok_templates/main_world.png`，
  H/Alt/Tab 三个键位提示必须同时命中）。**留空 = 跳过主世界确认**，只保证进程已启动、标题页已点击。
- **Main World Threshold**：多特征同时命中的阈值（默认 0.70）。
- **Start Timeout**：从拉起启动器到客户端进程出现的**总预算**（默认 1200s）。原来的
  「等界面 180s + 等客户端 900s」两栏已合并成这一栏；内部仍按「启动器界面最多占前 180s」分段，
  其余留给热更下载与客户端启动。
- **Title Screen Timeout**：等标题页并点掉它的超时（默认 300s，热更重启会重置计时）。
- **Manual Action Texts / Manual Action Timeout**：默认留空 / 600s。填入实机登录/验证码/协议页的
  OCR 文案后，识别到这些页面会等待人工处理，而不是按普通超时失败；默认留空，不猜文案。

**侦探行令收取**（`tasks/detective_pass.py`，`DetectivePassFlowMixin` 子流程 + 独立任务
`DetectivePassDailyTask`，2026-12-19 使用者实机截图取证）：主世界 ESC → 点 ESC 菜单里的
「侦探行令」文案 → 确认侦探行令页（「侦探行令」+「一键收取」）→ 点顶部中间页签「纪事」→
点底部「一键收取」→ 点回顶部「行录」页签 → 点「一键收取」→ ESC 退回主世界。

- 入口按 OCR 文案点（ESC 菜单里本来就有「侦探行令」，同「待办事项」「城中大事」同一套识别）；
- 顶部页签没有文字，靠**选中项的金环**判定（夹具 `ok_templates/pass_tabs_chron.png` /
  `pass_tabs_track.png`，只裁顶部页签条，无 UID/昵称）：三个页签中心固定在 1919x1079 的
  `奖章(行录) x=0.4161`、`书页星(纪事) x=0.4630`、`纸笔 x=0.5120`，`y=0.0589`（`tasks/pass_rules.py`）；
  金环像素占比实测选中 0.2194/0.2296、未选中 0.0000/0.0145，阈值 `Pass Tab Gold Threshold`
  默认 0.08 且要求领先第二名 0.05，判不出就重试/失败取证，不猜；
- 「纪事」页再用左侧子页签（当日记事/本周纪事/本期纪事）交叉确认；金环说「行录」却还识别到
  子页签属于证据冲突，直接停；
- 每次「一键收取」都写 `ActionJournal`（`module_id=detective_pass`）：点击前写 pending，
  识别到确认框/结果提示/「已获得」浮层后清除；默认口径下「点击后仍停在侦探行令页」按幂等放行，
  打开 `Require Claim Confirmation` 则必须有回执，否则保留 pending 并失败；
- 只点两个页签和「一键收取」；**不点「解锁「真理的信标」」**（付费解锁）、不点单条领取、
  不滚动列表、不切 本周/本期 子页签；
- 顺序按使用者要求：这条流程需要「当日记事」的日常任务做完才可领，所以在一条龙里排在最后；
  先「纪事」拿到行令经验升等级，再切「行录」领等级奖励。

**商城月度采购**（`tasks/mall.py`，`MallFlowMixin` 子流程 + 隐藏调试壳 `MallMonthlyTask`；
2026-12-20 使用者 7 张实机截图取证；限购每月 1 号刷新）：
主世界 ESC → ESC 菜单「商城」→ 商城页左侧「思绪兑换」→ 确认在「思维砂砾」页 → 只买「审视弹」
和「解谜弹」并买满 → 每件核对「已获得」浮层 → ESC 回主世界。

- **一条龙启动时检测执行（2026-12-20 晚使用者要求「放在启动一条龙的时候检测执行」）**：
  一条龙配置页最前是 `Run Mall Monthly` 开关（默认开），`run()` 在确认主世界后最先执行
  `_run_mall_monthly_once()`：读 `configs/mall-monthly-state.json`（gitignore）的
  `purchased_month`；等于当前本地月份（`YYYY-MM`）就只打日志跳过，**不打开商城、不点击**；
  不同/缺失/损坏才走完整购买流程，成功后写当前月份并继续待办/邮箱/地产/清体力/行令；
  失败（含取证失败）不写月份，由下一次一条龙重新检测执行（仍受 ActionJournal pending 门控）。
  关闭 `Run Mall Monthly` 则一条龙完全不做商城步骤。当月想强制重跑需人工删除状态文件。
  独立 `MallMonthlyTask` 改为 `visible=False` 的调试壳（单独手跑不读写月度状态；任务页不再有
  独立月度/触发采购入口）。

- 截图与页面（`ok_templates/mall_esc_menu.png` / `mall_home.png` / `mall_thought_shards.png` /
  `mall_thought_gravel.png` / `mall_audit_dialog.png` / `mall_puzzle_dialog.png` /
  `mall_reward_audit.png`，仅左下 UID/延迟已涂黑，ESC 菜单另涂头像/昵称）：ESC 菜单「商城」→
  商城首页（`商城` + 左侧 当期特选/启幕珍赏/礼包中心/思绪兑换/哲石炼取）→ 思绪兑换页
  （`商城`/`思绪兑换` 标题 + 顶部 `思维碎片` / `思维砂砾` / `晶体兑取` 页签）→ 两个页签首排都有
  审视弹/解谜弹/演绎弹，但下方独有物品完全不同。游戏显示的是「**思维砂砾**」（使用者口述「思维沙砾」）。
- **页签判定只用两页独有物品**（`tasks/mall_rules.py`）：思维砂砾页 `GRAVEL_UNIQUE_ITEMS` 命中 ≥2 且
  思维碎片页 `SHARDS_UNIQUE_ITEMS` 命中 0 才判 gravel；反之判 shards；共享的审视弹/解谜弹/演绎弹
  不参与；两页同时命中或都不命中都返回未知，**不点击、不猜**，失败取证。已在思维砂砾页不点页签；
  在思维碎片页才点 OCR 的「思维砂砾」页签（最多点 2 次，点后重新按独有物品复核）；页面刚加载、
  暂时只识别到共享商品时轮询等独有物品出现（`_wait_thought_tab_state`）。
- **只买审视弹、解谜弹**，顺序按截图（审视弹 → 解谜弹）：只点这两张商品卡片（OCR 精确匹配名称，
  在内容区 `MALL_CARD_REGION` 内）；弹窗必须读到商品名与目标一致、`道具详情`、`兑换数量：N`、
  `限购:X/Y`、滑条右端最大值、消耗、右上余额、`取消`、`确认`，缺一项不猜；买满目标数量 =
  「限购 X/Y」的剩余数 X，且必须等于滑条最大值（读不清/不一致返回失败），从默认 1 开始用加号按钮
  逐次 +1；加号按钮用模板 `mall_quantity_plus` 定位（源图 `mall_puzzle_dialog.png` bbox
  (1268,621,40,40)，圆钮圆心约 (1288,641)，自匹配 1.000、审视弹弹窗 0.980、负例最高 0.327），
  每次点击后重新取帧核对 `兑换数量` 确实递增，最多 10 次；当前数量 > 上限或余额 < 消耗都不点确认。
  剩余可买为 0 时只点「取消」关闭、跳过该件、不写账本；**不点减号/双箭头/其它商品/其它页签/其它入口**。
- 每次「确认」前写 `ActionJournal`（`module_id="mall_monthly"`，`action_id="buy_audit"` /
  `"buy_puzzle"`），点击后必须识别到「已获得」浮层（顶部「已获得」+ 底部「点击空白区域关闭」同时命中，
  中间物品数量 == 购买数量）才 `confirm`；没浮层/数量不符/异常都 `mark_uncertain` 保留
  `configs/daily-pending.json` 并失败，不重复点击。点底部提示关闭浮层；若关闭后回到商城首页，
  下一件购买前重新走「思绪兑换 → 思维砂砾」复核。两件完成后 ESC 最多 4 次退回并确认主世界。
- 配置：`Run Mall Monthly`（一条龙配置页，默认开）与 `Main World Features` / `Main World Threshold` /
  `UI Timeout`（默认 15s）/ `Mall Purchase Timeout`（点确认后等「已获得」浮层，默认 8s），
  落 `configs/OneDragonTask.json`（调试壳落 `configs/MallMonthlyTask.json`）。
  离线单测 `tests/test_mall.py`（37 项：独有物品分类/OCR 解析/数量一致性/流程/账本/失败分支 +
  月度状态文件/一条龙检测按月只执行一次/失败不记账）+ `tests/test_one_dragon.py`（启动顺序与开关）+
  `tests/test_launcher_page.py` 的 mall 6 项夹具识别回归。**实机尚未验收**（仅截图/离线取证，未在游戏内
  点击购买）：提权实机全流程、加号模板实机命中、动态数量/余额 OCR、剩余为 0/已售罄/重跑状态与不同分辨率。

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
| `base_task.py` | `src/task/BaseCombatTask.py` | 角色加载、切人投票（入场/未挂 buff 辅助优先、主C buff 剩余最低、奶满槽锁 16s、辅助无入场连切上限 1）、`_perform_switch` 轮询确认、frozen-time 计时、热键（F 处决/右键走鼠标 click、长按动作键走 down→`combat_sleep` 轮询→up）、`react_to_flash()` 视觉闪光反应、`poll_flash()` 汇总视觉+声音提示音事件（共用冷却）、`[FLASH] 轮询诊断` 日志 |
| `auto_combat.py` | `src/task/AutoCombatTask.py` | `AutoCombatTask(BaseCombatTask, TriggerTask)` 主循环：战斗检测 → 加载角色 → `perform()` 循环 → 退战/阵亡/熔断/停用重置 |
| `flash_detector.py` | —（白银之城专属取证） | 红/黄光全屏十字闪光检测：HSV 颜色阈值（黄 H14-45、红 H>=165 品红/绯红）+ 排除 HUD 后 13px 横/竖带覆盖率/占比门槛（横竖两臂均需有证据 + 臂强度守卫）+ 相对上一帧突增过滤；黄光→右键化解，红光→Shift 闪避；`last_metrics`/`last_detection` 供诊断 |
| `flash_audio.py` | —（白银之城专属取证） | 红黄提示音 WASAPI 进程树回环采集（`ActivateAudioInterfaceAsync`+`PROCESS_LOOPBACK`，48kHz 单声道 float32，不写文件）→ `AudioCueDetector` 模板 NCC/可选频谱兜底 → `FlashAudioMonitor` 后台线程事件队列；不可用/非 Windows 优雅降级 |

**读屏扩展点**（实机校准后覆写 `BaseCombatTask` 方法，或在子类里覆写）：

- `in_combat()`：默认读任务配置 `Combat Features`（模板名逗号分隔，任一命中即战斗中；清空 = 永不触发）。
  默认特征来自视频取证：`combat_player_hp_bar` / `combat_player_hp_diamonds` / `combat_skill_e` /
  `combat_ultimate_q`（源图 `ok_templates/combat_hud.png`，阈值 0.70）。玩家血条/E/Q 消失即离战
  （144.0s 敌人血条已空但玩家血条/E/Q 仍在 = 仍算战斗，敌人血条不能单独当入战判据）；脱战帧
  `combat_out_of_combat.jpg` 与白天主世界 `main_world.png` 全部模板都不命中；
- `get_team_state()`：按 1080p 队伍轮盘比例（`PARTY_SLOT_BOXES`：顶部/左/底/右）匹配已注册角色头像，
  返回 `(in_team, current_index, count)`；当前位取「已命中头像、未力竭且自己的数字键角标
  `party_slot_badge_1..4` 未命中」的槽位（2026-12-19 实机当前位在左侧 2 号槽位、无角标）。
  `party_hud.png` 4 人全中、`main_world.png` 3 人（缺 4 号位）；菜单/历练页全部不命中（阈值 0.70）；
  头像模板未注册时返回 False。力竭槽位（`combat_party_exhausted.png`：1/4 号位灰暗头像 + 红色竖弧）
  由 `tasks/combat/party_state.py::slot_is_exhausted()` 只读识别，不选为切人目标；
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
- `find_execute_prompt()/is_execute_prompt_visible()`：处决提示只读读屏（2026-12-19 实机截图校准）。
  默认按配置 `Execute Prompt Feature`（默认 `combat_execute_prompt`，源图
  `ok_templates/combat_execute_prompt.png`，bbox `(929,604,29,29)`，阈值复用 `Combat Feature Threshold`）
  整帧做原匹配（`robust_fallback=False`，不做满屏多尺度兜底），再校验键帽外围红环 >=10% + 白弧 >=3%
  （`tasks/combat/execute_prompt.py`）。实机帧自匹配 1.0、两帧视频独立正样本 0.79/0.77；
  交互「F 开启历练」、行令 E 键帽、力竭/战斗/脱战/主世界/菜单/闪光帧均不命中；1280x720 与模糊帧仍命中。
  **2026-12-19 起已接入 `action_available('execute')` / `execute()` / `try_execute()` 门控**：识别到提示且不在发键
  冷却中才按 F；`Execute Prompt Feature` 留空或不识别到提示时永远不按 F；
 - `action_available(action, char)`：动作是否可用。**2026-12-18 起 E/Q 默认按配置
   `Assumed Actions`（现默认 `skill,ultimate`）盲发**——视为可用，发键后进入
   `Assumed Action Cooldown`（默认 0.5s）冷却，冷却期内返回 `False` 防止确认循环/角色轴连按；
   **2026-12-19 起 `execute` 取消盲发**：旧配置残留 `execute` 也会被忽略，只有 `is_execute_prompt_visible()`
   命中且发键冷却结束才返回 `True`（`try_execute()` 因而只在看到处决提示时按 F）；
   `parry`/`extra` 不在盲发名单（仍 `False`，化解只由闪光判定触发）；读屏校准后覆写本方法；
- `get_switch_gauge()`：当前角色切换槽 0~1（对应 ok-ww 协奏值）；默认 `0.0`；
- `press_switch(index)` / `send_action_key(action)` / `hold_action_key(action, duration)`：默认按全局配置
  `Combat Hotkey` 发键（`execute` 对应 F 处决；`right`/`middle` 等鼠标键走 `click(key=...)`，
  不会误发键盘方向键；`hold_action_key` 对键盘键走 `send_key(down_time=...)`，鼠标键退回点按）；
- `react_to_flash(frame=None)`：调用 `CombatFlashDetector` 逐帧检测红黄光，黄光按 `parry`（右键化解）、
  红光按 `dodge`（Shift 闪避）。视频实测黄光约 0.10s（3 帧）、红光约 0.13s（4 帧），需约 30fps 逐帧
  抓帧、首帧立即按键；检测器带相对上一帧的像素突增过滤，同一段闪光只触发首帧。
  **2026-12-18 起已实际接入**：`AutoCombatTask` 主循环每轮与 `BaseChar.sleep` → `combat_sleep`
  等待期间都按 ~30fps 调 `poll_flash()`（`next_frame()` 取新帧）；配置 `React to Flash` 默认开。
  长按 E（`hold_action_key`）改为 `send_key_down` → `combat_sleep` 轮询 → `send_key_up`，`_press_action`
  确认循环与 `_perform_switch` 等待也调 `poll_flash()`（修复长按/切人期间看不到闪光的轮询盲区）。
  2026-12-18 晚复核 1080p 实战视频后收紧检测阈值（黄 H14-45 / 红 H>=165，横竖两臂都要有证据，
  火焰/近景 VFX 误报清零，新增脱敏夹具与 11 项检测测试）；`flash_audio.py` 同步接入声音提示音
  通道（`React to Flash Audio` 默认开）。**2026-12-19 更新**：已从跨 4 段实战录像用迭代去变调
  对齐平均提取并随仓库提供黄/红主模板（`assets/sounds/flash_yellow.wav` / `flash_red.wav`，
  48kHz 单声道 float32 0.10s），`AudioCueDetector` 增加 `bandpass=(1500, 6000)` 与 17 档/色
  `pitch_ratios` 变体库，`BaseCombatTask` 按 16kHz / 0.16s 窗 / 0.02s hop / 阈值 0.45 接入；
  `docs/flash_audio_research_20261218.md` §7 的录像流式离线验证为黄 119/158（75.3%）、
  红 32/33（97.0%）、跨色 0，中位延迟黄 +0.115s / 红 +0.059s。**实机音频命中/误触/延迟尚未验收**；
  模板缺失时只告警一次并退回纯视觉，实机验收前可在配置里关掉 `React to Flash Audio` 先走纯视觉。

**默认安全边界**：`AutoCombatTask` 默认 `_enabled=False`（本机 `configs/AutoCombatTask.json` 为 true）；
`Combat Features` 清空不触发；`Assumed Actions` 留空 = 全部走 `action_available`（默认 False）。
2026-12-18 前默认只普攻；现按使用者要求盲发 E/Q、F 处决识别到提示才按，并接入闪光判定。`Combat Hotkey`
默认值：`Skill=e`、`Ultimate=q`、`Execute=f`（F 处决，兼交互/钩锁；仅处决提示出现时使用）、
`Dodge=lshift`（左 Shift）、`Parry=right`（鼠标右键化解）、`Lock=middle`（鼠标中键锁定，配置预留）、
`Switch Keys=1,2,3,4`；`Extra Key=r` 仍未取证仅占位。

**任务配置**（GUI「任务配置」页，落 `configs/AutoCombatTask.json`）：

- **Combat Features / Threshold**：战斗状态模板名（逗号分隔）与阈值，默认上述 4 个取证模板 / 0.70；
- **Combat Exit Frames**：入战滞回，已判定战斗中时连续多少帧未命中战斗特征才判定退出（默认 3）：
  单帧掉帧先取新帧复核，不再因掉血/状态变化打断整轮自动战斗；进入战斗仍是首帧命中即生效；
- **Switch Retry Cooldown**：切人确认超时/队伍暂失识别后保持当前角色输出并等待多少秒再尝试切人
  （默认 2；切人确认上限 `SWITCH_TIME_OUT=3.0s`，超时只记警告并退避，不再抛错结束整轮）；
  2026-12-19 实机追加：切人超时后按目标屏蔽 8s；OCR 看到「角色已经力竭」则本轮屏蔽该目标 300s，
  其余目标都力竭时保持当前角色普攻、不反复按切换键；
- **Ammo Full Feature**：主角满子弹（六格全亮）模板特征名，默认 `combat_player_ammo_full`；留空 = 不识别
  （`is_player_ammo_full()` 恒 False）；阈值复用 `Combat Feature Threshold`；
- **Energy Full Feature**：主角能量条（重力势能）满的模板特征名，默认 `combat_player_energy_full`；
  留空 = 不识别（`is_player_energy_full()` 恒 False）；阈值复用 `Combat Feature Threshold`；
- **Execute Prompt Feature**：处决提示读屏模板特征名，默认 `combat_execute_prompt`（F 键帽 + 红白圆环
  校验）；留空 = 不识别（`is_execute_prompt_visible()` 恒 False，也不会按 F）；阈值复用 `Combat Feature Threshold`；
- **Max Combat Seconds**：单轮自动战斗熔断上限，默认 600s（防止战斗检测失效时死循环）；
- **Use Ultimate**：是否释放终结技；**Switch to Healer before and after Combat**：战前/战后切奶妈；
- **Assumed Actions**：读屏未校准前盲发（视为可用）的动作，默认 `skill,ultimate`
  （E 技能 / Q 大招）；`execute`（F 处决）已改为处决提示读屏门控，写入也会被忽略；留空 = E/Q 也走
  `action_available`（当前恒 False）；
- **Assumed Action Cooldown**：同一动作两次按键的最小间隔秒，默认 `0.5`（盲发 E/Q 与处决 F 共用）；
- **React to Flash**：自动战斗期间逐帧检测红黄闪光（黄光右键化解、红光 Shift 闪避），默认开；
- **Flash Diagnostic Seconds**：`[FLASH] 轮询诊断` 日志间隔秒（默认 5，0 关闭），记录轮询帧数/命中数/
  音频命中/颜色像素峰值；
- **Flash Action Cooldown**：视觉与声音同一 kind 的最小反应间隔秒（默认 0.35），防同一段闪光重复按键；
- **React to Flash Audio**：是否启用声音提示音通道（默认开）；**Flash Audio Yellow/Red Template**：
  黄/红提示音参考 WAV 路径（默认 `assets/sounds/flash_yellow.wav` / `flash_red.wav`，支持绝对路径）；
  **Flash Audio Threshold**（默认 0.45，2026-12-19 视频去变调模板标定值）、**Flash Audio Cooldown**
  （默认 0.40s）。模板/采集不可用时告警一次并仅用视觉；声音识别模块与离线测试见
  `tasks/combat/flash_audio.py`、`tests/test_flash_audio.py`。

**写一条自定义轴**（与 ok-ww 工坊队伍包同形，公测 4 人队）：

1. 在 `tasks/combat/characters.py` 注册内置角色类与头像模板名（先完成模板管线与实机截图）；
2. 调 `tasks.combat.custom_team.create_custom_team([角色类A, 角色类B, 角色类C, 角色类D])` 在
   `configs/custom_teams/<A__B__C__D>/` 生成副本，改 `A/B/C/D.py` 的 `do_perform()`；
3. 角色类覆写 `do_perform()`（每个 `while` 必须有超时；用 `click_skill(time_out=...)` /
   `hold_skill(duration)`（长按 E）/ `click_ultimate()` / `try_execute()` / `execute()`（F 处决，均按处决提示门控）/
   `continues_normal_attack()` / `switch_next_char()`，不要裸发按键），
   需要强制/禁止切人时覆写 `get_switch_priority()`；
4. 保存后下一次战斗加载即热重载；离线干跑参考 `tests/test_combat.py` 的 FakeTask 写法，
   **每个保底分支配故意失败开关**（按键被吞、切换超时、阵亡、战斗检测失效等）。

**离线验证**：`.venv\Scripts\python.exe -m unittest tests.test_combat tests.test_combat_detection tests.test_combat_chars tests.test_flash_audio -v`
（不连真实窗口/不开真实音频设备；`test_combat_chars.py` 覆盖四角色注册/输出轴/按键被吞/切换超时/战斗检测失效；
`test_flash_audio.py` 覆盖 WASAPI 回环采集、模板/频谱检测与监控降级）；
入战/满弹药/满能量条/队伍头像与队伍识别的 FeatureSet 回归在 `tests/test_launcher_page.py`
（单一 `TaskTestCase` 类，含脱战/白天主世界/菜单页负样本与 UID 脱敏断言）。

## 一条龙（OneDragonTask，2026-12-18）

`tasks/one_dragon.py` 把已实机跑通的日常流程与自动战斗串成一个 `onetime` 任务；ok-script 的
onetime 任务在 `run()` 阻塞期间**不会调度 trigger 任务**，所以副本内战斗由任务自己调用
`BaseCombatTask.run_combat_round()`（与 `AutoCombatTask` 同一套认队/切人/闪光/E/Q/F 逻辑）。

流程：主世界 → 待办事项「城中漫游」领取 → 邮箱「领取全部」→（若 `Run Estate`）
ESC → ESC 菜单「地产」入口 → 城市地产页读余额/可领取/速率/冷却/里程碑 → 可领取时点
「当前可领取/已达上限」并核对回执 → ESC 回主世界（冷却中跳过；里程碑就绪只记录不点）
→（若 `Run Stamina`）ESC → 待办事项 → 历练 → 日常筹备 → 实战锻炼「前往」→「快速移动」→
走到沙漏边按 F「开启历练」→「进入历练」→ 副本内自动战斗 → 等回到主世界 → 回沙漏处找「F 领取奖励」
（必要时转镜头/对准/靠近）→ 弹窗核对并选档（默认 x1=消耗 30 精力）→ 写账本点「领取奖励」→
核验「历练成功」页与「消耗：30」→ 点「退出历练」回主世界（`Max Dungeon Runs` 轮；不点「再来一次」）
→（若 `Run Detective Pass`）ESC → 侦探行令 →「纪事」一键收取 →「行录」一键收取
→ 收尾确认主世界。

- 每轮回主世界后由 `TrainingClaimFlowMixin` 接领奖：找沙漏「F 领取奖励」（徽记模板/「Nm」距离文字，
  必要时转镜头、对准、W/S 小步靠近）→ 弹窗核对提示/两档选项/放弃奖励/底部领取奖励/右上精力 →
  `Claim Reward Multiplier` 选档并核对蓝底选中态（默认 1=消耗 30；2=消耗 60 双倍）→ 写账本点
  「领取奖励」→ 等「历练成功」结算页并核对「消耗：N」= 所选档位、领奖前精力足够 → 点「退出历练」
  回主世界；**不点「再来一次」**（消耗/语义未取证），多轮继续走原传送链路；
- 复用 `EstateFlowMixin` / `TodoDailyFlowMixin` / `StaminaFlowMixin` / `TrainingClaimFlowMixin` /
  `MailClaimMixin` / `DetectivePassFlowMixin`，进入副本/领奖/待办/邮箱/城市地产/侦探行令点击仍走 `ActionJournal`
  （`configs/daily-pending.json`）与输入守卫；
- 侦探行令排在最后：当日记事的任务项（登录游戏 1 次、消耗精力、累计盘币、施放技能）要靠前面的
  日常做完才能领；先领「纪事」拿到的行令经验会推等级，再切「行录」领等级奖励正好衔接；
- 进本前先调 `seed_team_memory()` 从主世界画面记一次队伍头像，战斗中头像变暗（实机劳伦
  0.48~0.59 不命中）时按槽位记忆恢复角色类，不回落通用 `BaseChar`；
- 副本失败页（实机 2026-12-18：「战斗失败」+ 底部「复苏」，ESC 无效）：2026-12-20 使用者确认「复苏」
  不消耗任何道具并授权直接点击。识别到「战斗失败」标题 + 其下方「复苏」按钮后直接点「复苏」，等
  `Revive Return Timeout`（默认 10s）回主世界；本轮不领奖、不写 ActionJournal，继续后续配置轮次/步骤。
  标题在但按钮找不到/点后超时仍保存截图 + 全量 OCR 如实失败、不盲点；文案可用 `Failure Page Text` /
  `Revive Button Text` 改；
- 副本内只读 OCR「击败所有敌人：N/10」与顶部倒计时写日志，失败取证附带进度；回主世界后只识别到
  「开启历练」而不是「领取奖励」= 本轮未通关，如实失败、不发送领奖输入；
- 任务配置（`configs/OneDragonTask.json`）：除 `Run Todo Daily` / `Claim Mail` / `Run Estate` /
  `Run Stamina` / `Run Detective Pass` / `Max Dungeon Runs` / `Fight In Dungeon` /
  `Dungeon Timeout` / `Failure Page Text` / `Revive Button Text` / `Revive Return Timeout` 外，
  领奖新增 `Claim Reward Multiplier`（默认 1=30 精力，2=60 双倍）、
  `Claim Locate Timeout`（默认 45s）、`Claim Scan Turn Pixels`（默认 260，转镜头灵敏度需实机校准）、
  `Claim Scan Max Turns`（默认 36）、`Claim Turn Settle Seconds`（默认 0.25）、`Claim Exit Timeout`（默认 30）；
  其余键复用日常（主世界特征、`UI Timeout`）、
  城市地产（`Estate Page Timeout` / `Estate Claim Timeout` / `Allow Single Column Extra`）、
  清体力（走位步长）、侦探行令（页签比例/金环阈值/入口与按钮文案）与自动战斗
  （`Combat Features`、`Combat Exit Frames`、`Assumed Actions`、`React to Flash` 等）的
  同名配置，默认值一致；
- 离线单测 `tests/test_one_dragon.py`、`tests/test_training_claim.py`、`tests/test_pass.py` 与
  `tests/test_estate.py`。**2026-12-20 领奖闭环只做了夹具/离线验证**：4 张实机截图入库 + `training_claim_marker`
  模板（源图 `training_claim_world.png`，独立正样本 `training_claim_prompt.png` 全帧搜索 0.98，旧夹具全不命中）
  + `tests/test_launcher_page.py` 识别回归 + `tests/test_training_claim.py` 流程/账本/失败分支回归；
  实机还需验收：相对鼠标位移（SendInput，输入守卫后发送）能否转动镜头、`Claim Scan Turn Pixels` 步长、
  弹窗 OCR/蓝底选中态实机稳定性、点击「领取奖励」后精力 120→90 与「消耗：30」回执、退出历练回主世界耗时。
- **2026-12-20 提权实机复测（1.0.0.36，管理员 `python -m ok run_task <task> -c config:config`）**：
  - 轮次 A（冷启动，`AutoStartGameTask` → `LauncherTask` → 一条龙）：08:16:28 拉起官方启动器
    （TapTap 快捷方式兜底解析到安装根）→ 08:16:30 接管启动器窗口（1296x736）→ 点「开始游戏」→
    08:16:59 客户端窗口出现（1920x1080）→ 切前台；随后「等待标题页」满 300s 超时，失败取证
    OCR 为「正在编译着色器,请耐心等待 / 80.46% / 版本号：1.0.0.36」——新版客户端首次启动整轮编译
    5 分钟以上（约 08:17:20 窗口可见 → 08:22:40 标题页）。预钩子失败把一条龙连带禁用，游戏留在
    编译页。修法见 AGENTS.md「运行环境」：`_handle_title_screen` 命中 `_shader_compiling()` 就把
    计时起点拉到当前，编译总时长超过 1800s 才熔断；`ShaderCompileWaitTest` 6 个用例 + 用当次失败
    取证截图做 OCR 命中回放（`正在编译着色器,请耐心等待` 0.99，框 (842,910)-(1077,929)）与标题页
    截图负例。**修复后的编译场景没有再实机复现**（着色器只编译一次）。
  - 轮次 B-1（游戏已停在标题页，手跑 `LauncherTask`）：08:32:46「游戏已在运行，直接接管窗口」→
    点 CLICKTOSTART (961,762) → 08:33:08「已确认进入主世界」，全程 23s。
  - 轮次 B-2（主世界起一条龙，08:33:23 → 08:37:04）：待办城中漫游领取 1 项 → 邮箱「领取全部」
    （无确认/浮层，默认口径）→ 城市地产读数余额 34521/41000、可领取 7223 → 点「当前可领取」→
    核验 34521 → 41744、冷却 299s → 历练「实战锻炼」前往 → 快速移动 → W 2 步 → F「开启历练」→
    「进入历练」→ 08:36:09 副本 HUD，自动战斗（切人/右键化解/EQ，入战 `combat check not in combat`
    偶发重进同 12-19）→ **08:37:03 输入守卫 `user_busy`：「用户正按着 Left mouse button」，让位、
    一条龙停止**（守卫用 `GetAsyncKeyState(VK_LBUTTON)`，脚本当时只发右键化解，左键来自外部；该
    `user_busy` 停止已按使用者 2026-12-20 口径移除）。
    「等回主世界 → 侦探行令 → 收尾确认」本轮未执行；`configs/daily-pending.json` 无残留。脚本停手后
    副本倒计时走完停在「战斗失败」页。
  - 「战斗失败」页「复苏」一次实机取证（使用者明确授权、仅此一次，见 AGENTS.md「反作弊」）：校验
    前台 = 游戏窗口、无按键/鼠标按住、区域 OCR 命中后点框中心 (959,989)@1080p 一次（Pynput 20 步
    平滑 + 悬停 0.35s + 按住 0.15s）→ **点击后 ≤3s 回到主世界**，落点在副本入口沙漏传送点旁，
    无确认弹窗、无可见消耗提示；**是否消耗道具未取证**。随后使用者确认「复苏」不消耗任何道具并
    授权自动点击（一条龙失败页直接点「复苏」并等回主世界，本轮不领奖）。
  - 提权包装的三个坑（一次性脚本层面，不在任务代码里）：PowerShell 5.1 把无 BOM UTF-8 的 `.ps1`
    按 GBK 解码，中文注释行末落单的高位字节会吞掉换行、把下一行代码并进注释（表现为什么都没跑、
    退出码还是 0）——包装脚本一律纯 ASCII；`python -m ok run_task <不存在的任务名>` 打印
    `Task not found` 后进程不退出，别拿它当探针；提权 cmd 的工作目录是 `System32`，在里面直接用
    onnxocr 会把优化模型缓存写到 `System32\cache\`（管理员所有），一次性脚本先 `cd` 到工程目录。
  - 说明：本轮运行期间同机另一会话正在并发接入「历练领奖闭环」（08:32 重生成模板，08:33~08:49 改
    `tasks/` 与 `OneDragonTask.json`），B-2 跑的是 08:33:21 那一刻的磁盘快照，不含领奖闭环；
    08:37:03 的左键来自外部，无法区分是使用者还是另一会话的操作。实机期间不要有两个会话同时
    操作这台机器的前台。
- **2026-12-19 提权实机复测（1.0.0.31，管理员/ok-script 标准 `run_task` 入口）**：
  - 轮次 A（冷启动，`AutoStartGameTask` → `LauncherTask` → 一条龙）：15:20:39 起 冷启动约 87s 进主世界
    → 待办城中漫游领取 1 项 → 邮箱「领取全部」（无可识别确认/浮层，默认口径）→ 历练「实战锻炼」
    进入副本（15:24:08）自动战斗 → 15:26:25 识别回主世界 → 侦探行令「纪事」金环确认 → 「一键收取」
    （行录等级提升 8→9，任务行变「已领取」、「一键收取」消失）；随后旧页面判据把「按钮消失」误判为
