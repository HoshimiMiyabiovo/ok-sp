# ok-sp

《白银之城》（Silver Palace）的自动化脚本工程，基于 [ok-script](https://github.com/ok-oldking/ok-script) 构建（ok-script 3.0.13 / Python 3.12）。

> **2026-12-21 扩展功能 & 2026-12-24/27 实机取证（均默认关闭/不勾选）**：
> 日常（一键登录/小月卡、活动签到、漫游足迹礼盒、一键派遣、阶段计划、每日发报、同谋赠礼、自动悬赏、补活跃、邮件亮灰多状态、侦探行令周经验上限）、
> 历练增强（自选分类/副本/难度、预算/双倍/预留、清空体力、多场续战、队列、周本重案回顾）、
> 活动（咖啡工坊、红藤秘弈、希尔伯特旅馆、皇家骑术竞技赛）、自动推进/跳过剧情、自动收集线索、
> 异常 5 秒重试/连续 5 次失败暂停通知、诊断包、预览 UID 遮挡。
> 其中 **2026-12-24 已提权实机取证 5 个页面**：活动签到（十四日推演多格同领）、漫游足迹礼盒（20 档及模板）、
> 咖啡工坊（导航至营业菜单）、红藤秘弈（导航至选关 0/8 及箭头模板）、希尔伯特旅馆（账号未解锁提示）；
> **2026-12-27 活动签到、漫游足迹礼盒已完成一条龙实机验收（evidence=LIVE_VERIFIED，校准常量并入默认配置）**，
> 阶段计划仅完成页面取证（判据待重做）；**2026-12-30 提权实机补验**：冷启动 149s 进主世界、地图「快速移动」点击→传送回主世界且不扣精力、同谋赠礼单次赠送闭环（evidence→`LIVE_PARTIAL`）；同早一条龙内补验邮箱默认口径（无回执放行，未出浮层）、城市地产「当前可领取」+10062 核验通过、侦探行令「纪事已收/行录无可收」跳过，并实机验证 `Require Claim Confirmation=true` 无回执时取证失败并写 `daily-pending.json`、带 pending 再跑被阻止；其余扩展页与完整局内/闭环仍待实机验收。
> 详见下方「2026-12-21 扩展功能」与 `docs/validation.md`。
>
> **2026-12-26 提权实机复测（管理员 ok-sp `.venv` `python -m ok run_task OneDragonTask -c config:config`，冷启动 11:31–11:41）**：
> 启动器（版本目录 1.2.8.2416）→ 标题页 → 小月卡领取 27 天 → 主世界；一条龙：商城月度已购跳过 → 待办 1 项 →
> 邮箱「领取全部」（无确认/浮层，默认口径）→ 城市地产余额 108358→121115/112000（+12757=预览，冷却 299s）→
> 增强历练（240/240 清空体力规划 8 场）第 1 轮自动战斗/回主世界/转镜头找到沙漏（转向 31 步、行走 17 步、39.7s）/「领取奖励」x1 消耗 30 核验/「再来一次」续战第 2 场均通过；
> 第 2 轮通关回主世界后转镜头卡在屏幕左缘徽记（`(272,442)`/`(268,452)`），2 次恢复额度耗尽于 `training_claim_prompt_not_found` 如实失败（未发领奖输入、无 pending 残留），侦探行令与收尾未执行。**待查**：`turn_camera_horizontal` 在第二轮同向 `mouse_event` 为何停在左缘（复盘：高沙漏贴近后徽记在头顶、距离消失被误判为走丢而后退；已改头顶接近逻辑：放宽横向容差、继续前推等提示、前推上限按受阻恢复，离线 39 项测试通过，实机待复测）；详见 `docs/validation.md`。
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
> **2026-12-21 模板/脱敏修正**：`main_world_key_h`/`main_world_key_alt` 收紧到键帽本体
> （旧框带场景背景：玩家站白墙前时 H 仅 0.637<0.70，判「未进主世界」300s 超时、一条龙被连坐停掉），
> 实拍 0.999/1.000；`MASK_REGIONS_1080P` 收窄为左下 UID 条 + 左上头像/昵称框
> (385,52,655,340)，不再把主世界 H/Alt 键位涂黑（详见 AGENTS.md「界面状态判定」）。
> 2026-12-14 全球公测当天建立，已逐步完成官方启动器拉起、主世界 HUD 确认、待办事项、邮箱、
> 城市地产、历练清体力与自动战斗、侦探行令、商城月度采购以及整合任务 `OneDragonTask`「一条龙」；
> 其余未取证页面严格遵循「先实机夹具再接入、宁缺毋滥」。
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
> 矩阵已回归，副本清单（5 个分类；2026-12-26 补齐后共 24 个副本：分类/名称/材料/体力/网格布局）见 `tasks/training_dungeons.py`；
> 点关卡「前往」后游戏自动切到地图并设好传送点，右侧显示所选关卡详情（消耗精力、可获得奖励、
> 「快速移动」），该页面夹具 `daily_training_map.png`（UID 已涂黑）与标记 OCR 已回归；
> 可配置关卡/刷本流程于 2026-12-21 按参考项目补齐（`TrainingFlowMixin` + `training_plan.py`，自选分类/副本/难度、
> 预算/倍率/预留、多场/队列/周本；**默认关闭、未实机取证**，见上方「2026-12-21 扩展功能」）。标题页与待办事项日常在 ACE 保护的游戏进程内，使用者已确认 ACE
> 口径并自担风险；（2026-12-17 已由提权脚本实机跑通整链，见下方条目）。
> 2026-12-16 新增自动战斗框架 `tasks/combat/`（仿 ok-ww：BaseChar / BaseCombatTask / AutoCombatTask /
> 自定义队伍包），**默认关闭**（`_enabled=False`）；现已校准 8 名内置角色头像、侦探 6 格子弹计数与满能量条、
> 处决提示 F 键帽+圆环以及红黄闪光视觉+提示音通道，E/Q 走盲发带冷却。首跑前请读「首次实机校准」。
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
> 2026-12-26 使用者提供实机 1080p 队伍轮盘截图（`ok_templates/party_hud_cinderella.png`，1918×1079，
> 左下 UID/延迟已按 `party_hud.png` 同口径涂黑）：1 号灰姑娘（Cinderella / 厄什栗，5★ 燃烧·直伤主C）/
> 2 号考狄莱（既有）/ 3 号馨西亚二世（既有）/ 4 号库拉蒂（Gratia，5★ 凝结·生存护盾），补
> `char_cinderella`（bbox (174,774,48,52)）与 `char_gratia`（bbox (278,858,36,38)）头像模板，分别导出
> `assets/templates/char_cinderella_1918x1079_174_774.png` / `char_gratia_1918x1079_278_858.png`；
> `characters.py` 注册的内置角色增至 8 名且全部有模板。源图自匹配 1.000，同帧 2/3 号位仍命中
> `char_cordelia` / `char_cynthia_ii`，1 号位不误报侦探、4 号位不误报法索（阈值 0.70）；四槽位
> `get_team_state()` 全中（当前位=1 号灰姑娘），`load_chars()` 得 Cinderella/Cordelia/CynthiaII/Gratia；
> 独立视频战斗帧 `combat_flash_fire_negative_n8_10515.jpg` 跨槽位命中（1 号库拉蒂 0.870 / 4 号灰姑娘 0.845），
> 720p 缩放与 3x3 模糊退化帧仍命中；其余旧夹具槽位框内最高 0.494（`title_screen.png`）不误报。
> 新增角色轴 `tasks/combat/chars/cinderella.py`（Q 进淬火 12s → E → 4 段普攻攒 120 热能 → 强化重击 →
> 烈焰灰烟追击 → 收尾二段 Q，严禁连按两次 Q）与 `tasks/combat/chars/gratia.py`（E 套盾 → Q 增伤 →
> 记 buff 交棒）；灰姑娘淬火/热能/烈焰灰烟与库拉蒂护盾/肌肉记忆读屏仍未校准，E/Q 继续走盲发带冷却；
> 离线回归见 `tests/test_launcher_page.py`（5 项）与 `tests/test_combat_chars.py`（27 项）。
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

## 2026-12-21 扩展功能（默认关闭；2026-12-24 取证 5 页入口，2026-12-27 签到/漫游实机验收）

参考其他 ok-sp / ok-spa / silverpalace-auto 项目补齐，全部默认不勾选/关闭，不改变已实机验证的
一条龙默认主链路。**2026-12-24 已提权实机取证**活动签到、漫游足迹礼盒、咖啡工坊（至营业菜单）、
红藤秘弈（至选关页 `0/8`）、希尔伯特旅馆（核查未解锁提示）；**2026-12-27 活动签到与漫游足迹礼盒
已通过一条龙提权实机验收（evidence=LIVE_VERIFIED，校准常量已并入默认配置）**，阶段计划只做了页面
取证（现有判据与实机不符，待重做）；其余页面与完整闭环启用前仍须按 `docs/validation.md` 校准验收。

| 能力 | 模块 | 入口 / 配置（默认关闭，均已中文化并兼容旧英文键） | 实机进度 |
| --- | --- | --- | --- |
| 阶段计划领取 | `tasks/stage_plan.py` + `stage_rules.py` | 一条龙 `实验性日常项目` → `阶段计划` | 离线测试；12-27 实机仅页面取证：可领取卡顶部 ✓、镜像「领取」、无红点、需平滑慢点，现有判据待重做 |
| 一键派遣（地产协助） | `tasks/dispatch.py` + `dispatch_rules.py` | 一条龙 `实验性日常项目` → `一键派遣` | 离线测试 |
| 活动签到 7 格 | `tasks/signin.py`（复用 `sign_rules`） | 一条龙 `实验性日常项目` → `活动签到` | 12-24 实机取证十四日推演多格同领；**12-27 一条龙实机验收（LIVE_VERIFIED，`SIGNIN_CALIBRATED_DEFAULTS` 已并入默认配置）**：F1 直达 / 左栏滚动找页签 / 入口回退前先回主世界 / 新道具展示页与「已获得」浮层 / 回主世界；剩余：展示页→浮层→回签到页整段未在一条龙连续走、非 1080p |
| 漫游足迹礼盒 20–100 | `tasks/roam.py`（复用 `sign_rules`） | 一条龙 `实验性日常项目` → `漫游足迹礼盒` | 12-24 实机取证 20 档及模板；**12-27 一条龙实机验收（LIVE_VERIFIED，`ROAM_CALIBRATED_DEFAULTS` 已并入默认配置）**：档位格/积分区放大 OCR 补读、格内数字归属、20 档领取与「已获得」浮层回执；剩余：40–100 跨档与更高积分读数待复核 |
| 每日发报 | `tasks/telegraph.py` + `telegraph_rules.py` | 一条龙 `实验性日常项目` → `每日发报` | 离线测试；**12-28 提权实机只读取证**：入口 = ESC 第二页（右缘翻页箭头需按住 Alt 显示光标慢点）→「发报」→ 发报页（收益预估 20000 / 待选讯息 2 条 / 4 个「＋」空栏 / 未完成版面选稿 / 阅览往期），首页色块与讯息卡合并已按实机 OCR 固化进默认值；拖拽/交付/领奖仍待实机（evidence 保持 PLANNED、默认关闭） |
| 同谋赠礼 | `tasks/partner_gift.py` + `partner_gift_rules.py` | 一条龙 `实验性日常项目` → `同谋赠礼` | 离线测试（12-26 补齐 8 名内置角色头像）；**12-28 提权实机只读取证**：ESC「同谋」→ 侧写页「赠礼」→ 未邀请确认框「确认」→ 事务所门口（Alt+慢点「对话」；F 只开互动动作）→ 会话「赠送礼物」→ 赠礼页（今日可接受 `3/3 (+0)` / 今日可赠送 12 / 2 个礼物格）；**2026-12-30 提权实机单次赠送闭环（evidence→`LIVE_PARTIAL`，默认仍关闭）**：侧写页「赠礼」OCR 不稳（实机点 (828,243)）→ 未邀请确认 → 事务所门口 Alt 慢点「对话」→「赠送礼物」→ 点第 1 格猫玩偶（+200 / 1/1）→「赠送」**无二次确认** → 回赠礼页：今日可接受 `3/3→2/3`、今日可赠送 `12→11`、默契 `111/500→311/500`（+200）、礼物格消失、无「已获得」浮层；实机红心在左上、品质条在底部，两格比例固化为 `LIVE_GIFT_SLOT_RATIOS`；夹具 `ok_templates/partner_gift_page.png` + `test_partner_gift`/`test_launcher_page` 回归；剩余：已邀请来访分支、其他角色/多时装、满好感、非默认策略/多份连送、非 1080p、任务内真实 ActionJournal 闭环 |
| 自动悬赏 | `tasks/bounty.py` + `bounty_rules.py` | 一条龙 `实验性日常项目` → `自动悬赏` | 离线测试 |
| 补活跃（峰值咖啡/绿色消耗品） | `tasks/active_boost.py` + `boost_rules.py` | 一条龙 `实验性日常项目` → `补活跃` | 离线测试 |
| 邮件「领取全部」亮灰多状态 | `tasks/mail.py` | 内部键 `Verify Mail Button State`（默认关；灰置前置判定始终生效） | 离线 + 实机灰置夹具（`daily_mail_gray.png`）测试 |
| 侦探行令周经验上限守卫 | `tasks/detective_pass.py` | 内部键 `Pass Weekly Cap Guard`（默认开，仅减少点击） | 离线测试 |
| 一键登录 / 小月卡 | `tasks/entry_flow.py` 接入 `LauncherTask` | 启动游戏 `启用一键登录` / `自动领取小月卡` | 离线测试 |
| 历练增强（副本/难度/预算/倍率/预留/清空/续战/队列/周本） | `tasks/training_plan.py`、`training_flow.py`、`stamina.py`、`training_claim.py` | 任务页 `历练清体力`（`StaminaTask`）中文面板，一条龙运行时自动读取 | 普通本开本实机通过；周本/难度/续战/领奖待实机验收 |
| 咖啡工坊 | `tasks/coffee_flow.py` + `coffee_rules.py` + MIT `third_party/spcoffee/` | 一条龙 `实验性活动项目` → `咖啡工坊`（细项归 `CoffeeWorkshopFlowTask`） | 12-24 导航/F 提示/营业菜单实机通过；局内制作与结算待验收 |
| 红藤秘弈 | `tasks/vine_flow.py` + `vine_rules.py` + MIT `tasks/vine/` | 一条龙 `实验性活动项目` → `红藤秘弈`（细项归 `ScarletGambitFlowTask`） | 12-24 导航/选关 `0/8` 与 `vine_role_next` 实机取证；牌桌与商店待验收 |
| 希尔伯特旅馆 | `tasks/hotel.py` + `hotel_rules.py` | 一条龙 `实验性活动项目` → `希尔伯特旅馆`（细项归 `HilbertHotelFlowTask`） | 12-24 实机核查账号「功能暂未解锁」；解锁后取证 |
| 皇家骑术竞技赛 | `tasks/race.py` + `race_rules.py` | 任务页手动任务「皇家骑术竞技赛」`启用皇家骑术竞技赛`（需手动到赛前页） | 离线测试 |
| 自动推进/跳过剧情 | `tasks/quest_flow.py` + `quest_rules.py` | 任务页触发区「自动推进剧情」（默认 `_enabled=False`） | 离线测试 |
| 自动收集线索 | `tasks/clues_flow.py` + `clues_rules.py` | 任务页触发区「自动收集线索」（默认 `_enabled=False`） | 离线测试 |
| 自动收集线索 | `tasks/clues_flow.py` + `clues_rules.py` | 任务页触发区「自动收集线索」（默认 `_enabled=False`） | 离线测试；**无实机模板/夹具**；12-29 实机主世界 HUD 右侧见鼠标右键「观察」，推测为观察/线索入口（未验证） |
| 地图快速传送 | `tasks/map_fast_travel.py` + `map_travel_rules.py` | 任务页触发区「地图快速传送」（默认 `_enabled=False`） | 离线测试；**12-29 提权实机只读**：M 开大地图（无「地图」标题，左上「探索度 N%」）、点活动图标出「快速移动」面板（夹具 `map_fast_travel_open_1229.png` / `map_fast_travel_panel_1229.png`）；**2026-12-30 提权实机补验（evidence→`LIVE_PARTIAL`，默认仍关闭）**：M 开大地图（临河区/探索度 5.35%）→ 点蓝色菱形「思维图钉」(1041,592) → 面板「快速移动」→ 点击 → 回主世界（任务距离 856m→34m），地图体力 133/240→134/240 自然恢复；点深色菱形活动图标 (1156,134) →「英雄的道路 / 消耗精力：30 / 快速移动」→ 点击 → 回主世界副本入口，地图体力 134→135 自然恢复，**快速移动不扣精力**（「消耗精力：30」是活动进入消耗）；地标文字不可点，必须点图标；`fast_travel_to_waypoint` 按名称匹配地标文字实机无效、自动选图标未做，触发任务自动点按钮尚未实机跑循环 |
| 异常重试 / 暂停通知 | `tasks/resilience.py`、`tasks/notify.py` | 一条龙每步 `_step_resilient`：5s 重试、连续 5 次失败暂停+通知 | 离线测试 |
| 诊断包 | `tasks/diagnostics.py`、`tools/export_diagnostics.py` | `.venv\Scripts\python.exe tools\export_diagnostics.py --output <zip>`（脱敏，默认不含截图） | 离线测试 |
| 预览 UID 遮挡 | `tasks/preview_privacy.py` | `config.py` 安装 `screenshot_processor`：预览/保存截图左下 UID 马赛克 +「UID 已隐藏」 | 真实 `to_pil_image` 离线验证 |

- 一条龙 `历练清体力` 兼容旧配置：未启用增强参数（非周本、不选难度、单倍、不清体力、1 场、预算/预留为 0、
  不续战、无队列）时仍走已验证的旧循环；启用任一增强参数则进入 `TrainingFlowMixin.run_training_session()`。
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
> 点启动器「开始游戏」发生在启动器窗口（Qt 应用）上；游戏进程内的标题页点击、日常一条龙（待办/邮箱/
> 城市地产/历练进本与领奖/侦探行令/商城月度采购）以及自动战斗输入均在 ACE 保护的客户端内，使用者已确认
> ACE 对合成输入/读图/OCR 的检测口径并自担风险（详见 `AGENTS.md`「反作弊（红线）」）。未授权页面接入前
> 仍须单独确认；自动战斗与常驻触发任务均默认关闭，严禁尝试绕过或暂停反作弊服务。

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
  交互已统一为 Pynput（后台 PostMessage 抓得了帧点不了游戏/启动器），等真实输入实例就绪后再点。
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
├── tasks/one_dragon.py        # OneDragonTask（一条龙主入口，主从读取历练/战斗/活动配置）
├── tasks/game_env.py          # 全局设置页「游戏安装」（兼容旧 Game Install）与迁移
├── tasks/ui_config.py         # 任务中文 UI 配置规范、主从配置桥接与旧 configs/*.json 迁移
├── tasks/task_ui.py           # 任务页图标/分组/副标题统一元数据
├── tasks/game_base.py         # 公共抓帧/输入基类：InputGuard、窗口指纹、ActionJournal 接线、隐私脱敏、模板兜底
├── tasks/input_guard.py       # 每次输入前的只读守卫（停止/前台/窗口身份；2026-12-20 已取消 user_busy）
├── tasks/privacy.py           # 保存截图身份区遮罩（左下 UID + 左上头像/昵称）+ OCR 脱敏
├── tasks/preview_privacy.py   # 预览/保存截图副本左下 UID 马赛克 +「UID 已隐藏」处理器
├── tasks/process_guard.py     # 僵尸客户端进程识别/清理（默认只报告，配置打开才结束）
├── tasks/taptap.py            # TapTap 桌面快捷方式校验与兜底启动
├── tasks/wgc_compat.py        # Windows 10 19041–20347 的 WGC 激活探针补丁
├── tasks/robust_vision.py     # 原始匹配优先的亮度/缩放稳健兜底
├── tasks/resilience.py        # 通用异常重试/连续失败暂停；tasks/notify.py 托盘/通知封装
├── tasks/diagnostics.py       # 脱敏诊断包打包逻辑（CLI 见 tools/export_diagnostics.py）
├── tasks/daily.py             # TodoDailyFlowMixin + TodoDailyTask（待办·城中漫游领取）
├── tasks/mail.py              # MailClaimMixin + MailDailyTask（邮箱「领取全部」+ 可选亮灰多状态）
├── tasks/mall.py              # MallFlowMixin + MallMonthlyTask（商城思维砂砾月度采购，规则见 mall_rules.py）
├── tasks/estate.py            # EstateFlowMixin + EstateDailyTask（城市地产收益，规则见 estate_rules.py）
├── tasks/detective_pass.py    # DetectivePassFlowMixin + DetectivePassDailyTask（侦探行令，规则见 pass_rules.py）
├── tasks/stamina.py           # StaminaTask（历练清体力：5 分类/周本开本 + 一条龙主从配置卡）
├── tasks/training_dungeons.py # 历练 5 分类 24 副本清单；training_plan.py / training_flow.py 增强计划与会话
├── tasks/training_claim.py    # TrainingClaimFlowMixin（回沙漏领奖/选档/核验/退出或续战，规则见 training_rules.py）
├── tasks/signin.py / roam.py / stage_plan.py / dispatch.py / active_boost.py / entry_flow.py # 扩展日常与登录/月卡
├── tasks/coffee_flow.py / vine_flow.py / hotel.py / race.py   # 活动流程与各自 *_rules.py
├── tasks/quest_flow.py / clues_flow.py                        # 常驻触发任务：自动推进剧情 / 自动收集线索
├── tasks/combat/              # 自动战斗框架（characters / chars / character / char_registry / custom_team / base_task / auto_combat / hotkeys / execute_prompt / ammo_state / flash_detector / flash_audio / cynthia_dial / hud_state）
├── tasks/nav/ + tasks/nav_task.py  # 手机副屏实时视觉导航（minimap_tracker / progress_store / auto_mark / server / lan_auth）与只读 VisualNavTask
├── tasks/map_travel_rules.py / tasks/map_fast_travel.py   # 大地图「快速移动」判定与自动确认（拦截未解锁/禁词）
├── tasks/foreground_guard.py  # force_foreground：常规置顶 → Alt 解锁 → AttachThreadInput → 最小化还原
├── tasks/reward_pages.py      # RewardPageMixin：新道具展示页 /「已获得」浮层统一处理
├── tasks/screenshot_retention.py  # 截图目录保留兜底（800MB 阈值 + 禁用 debug 启动清空）
├── tasks/detective_rules.py   # 侦探行令页签金环/回执判定（tasks/detective_pass.py 使用）
├── tasks/vine/                # MIT 移植红藤秘弈计分/决策策略（Gloaming02/silverpalace-auto：cards / informants / advise / score / market / strategy / es_solver）
├── third_party/spcoffee/      # MIT 移植咖啡工坊 SIFT 识别核心（Qian0318/sp-auto-coffee）
├── tasks/framework/           # 借鉴机制层（evidence / journal / frame_gate / orchestrator / reward_cycle / adapters）
├── tasks/inspection.py        # 只读核验任务（整窗 OCR / 按模块巡检，不点击）
├── tasks/flow_base.py         # PageSkeletonTask：页面骨架统一管线
├── tasks/flow_modules.py      # 地产/签到/漫游足迹页面骨架（默认禁用）
├── tasks/flow_modules_extra.py# 侦探行令/咖啡/红藤/旅馆页面骨架（默认禁用）
├── tests/                     # 全量离线单测与 ok_templates 识别回归
├── ok_templates/              # 整图 + coco_annotations.json（模板源，generate_templates 的输入）
├── assets/templates/          # generate_templates 生成的特征切片（运行时用）
├── assets/sounds/             # 红黄闪光提示音主模板（flash_yellow.wav / flash_red.wav）
├── ok_tasks/                  # 自定义脚本任务
├── tools/                     # check_hygiene.py（隐私体检）/ export_diagnostics.py（诊断包）/ record_process_audio.py（音频标定）/ start_nav.py（视觉导航服务端）/ vine_advise.py（红藤牌桌决策 CLI）
├── docs/validation.md         # 实机验证单模板与当前状态
├── .github/workflows/test.yml # CI：离线单测 + 隐私体检
├── logs/ screenshots/ cache/  # 运行时产物（不提交）
└── AGENTS.md                  # 长期约定（提权、交互、ACE、取证与测试）
```

## 任务与配置

> **任务页与主从中文配置结构（`tasks/ui_config.py`）**：
> - **手动任务区（4 项可见）**：`一条龙`（只保留 6 项中文布尔开关：`商城月度采购`/`待办事项`/`邮箱领取`/
>   `城市地产收益`/`历练清体力`/`侦探行令` + 2 项默认空多选列表：`实验性日常项目`/`实验性活动项目`）、
>   `历练清体力`（`StaminaTask`，独立配置分类/副本/倍率/清空体力/场次/预算/预留/队列与续战，一条龙运行时
>   自动读取；单跑仅开本）、`启动游戏`（`LauncherTask`，4 项中文配置）、`皇家骑术竞技赛`（`RoyalRaceFlowTask`，
>   无入口导航需手动到赛前页，默认开关关）。
> - **触发任务区（3 项可见，默认 `_enabled=False`）**：`自动战斗`（`AutoCombatTask`，5 项中文配置）、
>   `自动推进剧情`（`QuestFlowTask`）、`自动收集线索`（`CluesFlowTask`）。
> - **其余 24 项保留注册但 `visible=False`**：`AutoStartGameTask` 预钩子、5 个子流程调试壳（待办/邮箱/地产/行令/商城）、
>   2 个只读巡检工具（`ScreenReadTask`/`DailyInspectionTask`）、7 个骨架任务与 9 个 2026-12-21 新增流程壳
>   （活动配置由一条龙主从读取）。所有旧英文配置键与旧文件均在启动时幂等迁移且向后兼容。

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

**配置分两层（已中文化，旧英文文件启动时幂等迁移）**：安装路径与战斗热键属于「这台机器」，放全局设置页
「游戏安装」（`tasks/game_env.py`，落 `configs/游戏安装.json`，兼容旧 `Game Install.json`）与
「战斗按键」（`tasks/combat/hotkeys.py`，落 `configs/战斗按键.json`，兼容旧 `Combat Hotkey.json`）；
任务侧只保留精简中文选项，底层文案/模板/阈值键不再堆积在面板上（缺省回退默认常量，显式传旧英文键仍兼容）。

全局「游戏安装」（设置页标签，所有任务共用）：

- **游戏安装目录**（旧 `Install Root`）：安装根目录（含 `Launcher.exe` 的那一层）。只填这一项就够，启动器路径按固定布局派生。
- **官方启动器路径**（旧 `Launcher Path`）：官方启动器 `Launcher.exe` 完整路径，留空 = `<安装目录>\Launcher.exe`。
  两者都留空时按 环境变量 `GAMEAUTO_SILVER_PALACE_LAUNCHER` → 注册表卸载项
  `...\Uninstall\SilverPalaceLauncherCN` 的 `InstallLocation` / `DisplayIcon` 自动定位。
  填了但文件不存在 → 直接报错，不再偷偷回退（避免「以为走了官方启动器」）。
- **游戏进程名**（旧 `Game Exe`）：游戏本体进程名（不是路径），默认 `SilverPalaceClient-Win64-Shipping.exe`。换了 build
  才需要改；`SilverPalaceClient.exe`（UE 引导壳）、`SilverPalaceLauncherCN.exe`、
  `SilverPalaceMonitorCN.exe` 都不能当游戏进程。
- **允许 TapTap 快捷方式兜底**（旧 `Allow TapTap Shortcut`）：默认开。官方启动器解析不到时，校验桌面 `白银之城.url` 并发送
  TapTap 启动请求（登录/验证码/更新仍手动完成）。显式配了启动器路径却打不开时不走这条路。
- **自动清理残留进程**（旧 `Clean Zombie Processes`）：默认 `False`。检测到无可见窗口/无响应且 1 秒 CPU 增量 < 5ms 的旧
  客户端时，默认直接报错提示手动结束；打开后才强制结束该进程。

`LauncherTask`「启动游戏」的任务配置（GUI「任务配置」页，落 `configs/LauncherTask.json`）：

- **启动超时（秒）**（旧 `Start Timeout`）：从拉起启动器到客户端进程出现的**总预算**（默认 1200s；内部仍按启动器界面最多占前 180s 分段）。
- **标题页超时（秒）**（旧 `Title Screen Timeout`）：等标题页并点掉它的超时（默认 300s，热更重启会重置计时，着色器编译中暂停计时）。
- **启用一键登录** / **自动领取小月卡**：默认均关闭（未实机校准，见 `tasks/entry_flow.py`）。
- 底层内置默认（可经代码/旧配置覆盖）：`Start Button Texts`（`开始游戏/进入游戏/点击开始/启动游戏`）、
  `Title Screen Texts`（`CLICK TO START`）、`Main World Features`（缺省回退 `main_world_key_h,main_world_key_alt,main_world_key_tab`，
  显式设为空串 `""` 才跳过主世界确认；阈值默认 `0.70`）、`Manual Action Texts`（默认留空）。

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
- **2026-12-30 实机灰置态取证与灰置前置判定**：失败取证截图
  `screenshots/2026-12-30_07-21-28-763_mail_claim_unconfirmed_original.png`（脱敏入库
  `ok_templates/daily_mail_gray.png`，左下保留「UID 已隐藏」隐私标注）里邮件附件已领（绿色对勾）、
  左下「领取全部」灰置不可用。实测按钮底色采样区（实机 OCR 框 (332,969,94,28) 外扩）V>=140 亮像素
  占比 `0.000`、采样区最大 V=119；2026-12-17 亮起夹具 `daily_mail.png` 为 `0.807`。阈值
  `Mail Button Bright Value=140` / `Mail Button Lit Min Ratio=0.55` / `Mail Button Gray Max Ratio=0.25`
  维持实测落点、不改阈值凑结果。`_claim_all_mails` 现在**不依赖 `Verify Mail Button State` 是否开启**
  先做灰置前置判定：连续两帧稳定灰置直接按「已领完」跳过（不点击、不写 ActionJournal，严格回执模式
  也不再误报 `mail_claim_unconfirmed`）；开启 `Verify Mail Button State` 或 `Require Claim Confirmation`
  时非灰置须连续两帧稳定亮起才点击，未知/闪烁不点击并 `mail_button_state_unknown` 失败取证；
  两个开关都关（默认）时亮起/未知沿用原默认点击口径。离线回归 `tests/test_mail_states.py`、
  `tests/test_mail.py`、`tests/test_claim_guard.py` 与 `tests/test_launcher_page.py`（真 OCR+真像素）；
  **实机复测待做**。
- `TodoDailyTask` 的 `Claim Mail`（默认开）决定这一项日常要不要顺带做邮箱领取。
- `TodoDailyTask` / `MailDailyTask` / `StaminaTask` 已接入 `ActionJournal`（`configs/daily-pending.json`）：
  点击前写 pending，画面确认回执后才清除；回执不明或异常会保留 pending，下一次运行在 attach/输入前
  就被拦住。结果不明时人工核对后删除该文件才能继续。邮箱在默认口径下「点击后未弹结果但仍停在
  邮件页」按已领完/空邮件放行（领取全部幂等）；开启 `Require Claim Confirmation` 后无回执即失败并保留 pending
  （连续两帧灰置前置判定跳过的已领完状态除外）。

## 自动战斗框架（2026-12-16，仿 ok-ww，默认关闭）

`tasks/combat/` 按 ok-ww 的 `AutoCombatTask / BaseCombatTask / BaseChar / CharFactory / CustomCharLoader`
拆分，机制保留、游戏特定读屏收敛成扩展点：

| 模块 | 对应 ok-ww | 作用 |
| --- | --- | --- |
| `character.py` | `src/char/BaseChar.py` | `BaseChar`、`CharType`（主C/副C/奶）、`SwitchPriority`、默认有界输出轴、普攻/重击/技能/长按技能/大招/处决/额外动作/切人 API、切换槽与 buff/freeze 计时 |
| `char_registry.py` + `characters.py` | `src/char/CharFactory.py` | 角色注册与头像模板识别（阈值 0.70，8 个内置角色头像来自 `party_hud.png` / `party_hud_firtho.png` / `party_hud_cinderella.png`），`get_char_by_pos`，4 人齐后套自定义队伍类 |
| `chars/`（detective/lorin/afu/cordelia/cynthia_ii/firtho/cinderella/gratia） | — | 8 个内置角色输出轴：按 `docs/silver_palace_combat_rotations.md` 整理，有界循环，E/Q 盲发带冷却、F 处决提示门控、侦探长 E 仅满能量门控（Q 只接满能量长 E 之后 / 整窗没攒满才收尾）、灰姑娘淬火循环（禁连按两次 Q）、库拉蒂套盾后立刻交棒 |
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
  返回 `(in_team, current_index, count)`；当前位按槽位专属数字键角标 `party_slot_badge_1..4`
  （未命中或最低置信度消歧）判定（2026-12-19 实机已复核非 1 号位在场）。
  `party_hud.png` 4 人全中、`main_world.png` 3 人（缺 4 号位）、`party_hud_cinderella.png` 4 人全中
  （灰姑娘/考狄莱/馨西亚二世/库拉蒂，当前位=1 号灰姑娘）；菜单/历练页全部不命中（阈值 0.70）；
  （注：`tasks/combat/party_state.py` 力竭红弧判定已于 2026-12-21 从主链路摘除，仅保留模块代码与切人失败/「角色已经力竭」toast 屏蔽）；
- `char_box(index)`：第 index 个槽位的头像搜索框（按当前画面尺寸比例缩放；1080p 与 2K 同比例定标）；
- `is_player_ammo_full()` / `get_player_ammo_count()`：主角弹药（HUD 六格全亮模板 `combat_player_ammo_full` +
  `tasks/combat/ammo_state.py::count_bullets` 6 格亮格计数）；`Detective` 短按 E 在 0 弹时优先普攻补弹；
- `is_player_energy_full()`：主角能量条（重力势能）是否满（HUD 能量条全亮，满时 E 键上方出现 HOLD）；
  默认按配置 `Energy Full Feature`（默认 `combat_player_energy_full`，源图
  `ok_templates/combat_hud_energy_full.png`，阈值复用 `Combat Feature Threshold`）模板匹配，留空/未命中
  返回 `False`。`Detective` 轴在能量条满时直接发强化长按 E（`require_available=False`，不受盲发冷却与子弹数限制）；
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
- `press_switch(index)` / `send_action_key(action)` / `hold_action_key(action, duration)`：默认按全局设置页
  「战斗按键」（兼容旧 `Combat Hotkey`）发键（`execute` 对应 F 处决；`right`/`middle` 等鼠标键走 `click(key=...)`；
  `hold_action_key` 对键盘键走 `send_key_down → combat_sleep(duration)` 轮询闪光 `→ finally: send_key_up`，离线桩缺 down/up 时回退 `send_key(down_time=...)`，鼠标键退回点按）；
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

**默认安全边界与热键**：`AutoCombatTask` 默认 `_enabled=False`；显式将 `Combat Features` 置空不触发
（键缺省时回退默认 4 个取证模板）。全局设置页「战斗按键」（兼容旧 `Combat Hotkey`）默认暴露 6 项中文热键：
`战技按键=e`、`终结技按键=q`、`处决按键=f`、`闪避按键=lshift`、`化解按键=right`、`切人按键=1,2,3,4`
（中键锁定 `Lock Key=middle` 与 `Extra Key=r` 仅保留内部常量兜底）。

**任务配置**（GUI「任务配置」页，落 `configs/AutoCombatTask.json`，精简为 5 项中文配置）：

- **释放终结技（大招）**（旧 `Use Ultimate`，默认开）；
- **红黄闪光化解/闪避**（旧 `React to Flash`，默认开）及子项 **闪光提示音辅助**（旧 `React to Flash Audio`，默认开）；
- **战前战后切治疗**（旧 `Switch to Healer before and after Combat`，默认关）；
- **单轮最长战斗（秒）**（旧 `Max Combat Seconds`，默认 `600`）。

底层可覆盖参数（不在 GUI 面板堆砌，走 `BaseCombatTask` 默认常量并兼容旧配置/单测注入）：
`Combat Features`（默认 4 特征，阈值 `0.70`）、`Combat Exit Frames`（默认 **`12`**，旧默认 3）、
`Switch Retry Cooldown`（默认 `2.0s`）、`Ammo/Energy/Execute Prompt Feature`、
`Assumed Actions`（默认 `skill,ultimate`，强制忽略 `execute`）、`Assumed Action Cooldown`（`0.5s`）、
`Flash Diagnostic Seconds`（`5.0s`）、`Flash Action Cooldown`（`0.35s`）、
`Flash Audio Yellow/Red Template`（`assets/sounds/flash_yellow.wav` / `flash_red.wav`）、
`Flash Audio Threshold`（`0.45`）、`Flash Audio Cooldown`（`0.40s`）。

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
（不连真实窗口/不开真实音频设备；`test_combat_chars.py` 覆盖八角色注册/输出轴/按键被吞/切换超时/战斗检测失效；
`test_flash_audio.py` 覆盖 WASAPI 回环采集、模板/频谱检测与监控降级）；
入战/满弹药/满能量条/队伍头像与队伍识别的 FeatureSet 回归在 `tests/test_launcher_page.py`
（单一 `TaskTestCase` 类，含脱战/白天主世界/菜单页负样本与 UID 脱敏断言）。

## 一条龙（OneDragonTask，2026-12-18）

`tasks/one_dragon.py` 把已实机跑通的日常流程与自动战斗串成一个 `onetime` 任务；ok-script 的
onetime 任务在 `run()` 阻塞期间**不会调度 trigger 任务**，所以副本内战斗由任务自己调用
`BaseCombatTask.run_combat_round()`（与 `AutoCombatTask` 同一套认队/切人/闪光/E/Q/F 逻辑）。

流程（每步经 `_step_resilient` 弹性重试）：主世界 → 商城月度采购检测（当月未购才执行）→
待办事项「城中漫游」领取 →（可选：漫游足迹礼盒）→ 邮箱「领取全部」→（可选：活动签到）→
城市地产收益领取与核验 →（可选：一键派遣、阶段计划）→ 历练清体力（读取 `StaminaTask` 与
`AutoCombatTask` 配置：进本 → 自动战斗 → 等回主世界 → 回沙漏「F 领取奖励」并核验「历练成功」+「消耗：N」→
默认「退出历练」，开启「结算直接再来一次」时原地续战）→（可选：补活跃）→
侦探行令「纪事」「行录」一键收取（含周经验上限守卫）→（可选：咖啡工坊、红藤秘弈、希尔伯特旅馆）→ 收尾确认主世界。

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
- 任务配置（`configs/OneDragonTask.json`，精简中文 UI）：仅保留 6 项默认开启的步骤开关
  （`商城月度采购` / `待办事项` / `邮箱领取` / `城市地产收益` / `历练清体力` / `侦探行令`）与 2 项
  默认空多选列表（`实验性日常项目` / `实验性活动项目`）。历练副本/倍率/场次/预算/预留/队列/续战归
  `历练清体力`（`StaminaTask`），自动战斗细项归 `自动战斗`（`AutoCombatTask`），活动细项归各自
  任务配置，一条龙运行时通过 `tasks/ui_config.py` 自动读取；所有旧英文配置键仍向后兼容。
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
    页面离开并触发重试 → 已修（常驻锚点「真理的信标」只读确认页面仍在，且按钮消失视作收取回执）。
  - 轮次 B（主世界起全链，351s）：待办领取 0 项 → 邮箱 → 历练 1 轮 → 侦探行令纪事无可收/行录已收 → 主世界确认通过。

## 首次实机校准

1. 管理员启动 `start_gui.py`，在设置页「游戏安装」确认 `游戏安装目录` / `官方启动器路径`（留空则自动按注册表定位），
   先单独运行「启动游戏」：确认日志走通 启动器 → 点开始 → 客户端进程 → 标题页 →「已确认进入主世界（配置的 HUD 特征全部命中）」。
2. 在「历练清体力」卡片确认副本、倍率与场次，在「自动战斗」卡片确认开关与闪光/提示音选项；
   确认全局「战斗按键」与游戏内键位一致。
3. 手跑「一条龙」并观察首次完整链路（默认仅开启已实机验证/授权的 6 项主步骤，实验性日常/活动默认不勾选）；
   若需启用新页面，请先对照 `docs/validation.md` 的验证单记录两次只读识别与实机夹具。

## 安全、隐私与工程守卫

- **输入守卫**（`tasks/input_guard.py` + `GameTaskBase`）：每次 `click` / `send_key` / `send_key_down` /
  `mouse_down` / `move_mouse_relative` 以及 `pynput_slow_click` 前只读检查：任务未停止/未暂停、
  游戏窗口在前台、窗口句柄/PID/客户区尺寸与绑定一致（2026-12-20 已按使用者口径移除 `user_busy`
  外部键鼠按住检测）。任一项无法确认即抛 `TaskDisabledException`；`send_key_up` / `mouse_up` 不拦截。
- **待核验账本**（`tasks/framework/journal.py` → `configs/daily-pending.json`）：领取与消耗类点击前写
  pending，画面确认回执才清除；回执不明或异常保留记录并阻止下一次自动输入，需人工核对到账后删文件。
- **隐私脱敏**：保存的失败截图经 `tasks/privacy.py` 遮挡左下 UID/延迟与左上头像/昵称（2026-12-21 已收窄
  不再遮挡主世界 H/Alt 键），预览/保存副本另经 `tasks/preview_privacy.py` 对左下 UID 打码；OCR 日志与诊断包
  均做敏感信息脱敏；CI 运行 `tools/check_hygiene.py --history` 门禁。
- **识别与兼容**：`find_feature` 原匹配优先、未命中才走 `tasks/robust_vision.py` 兜底；`tasks/wgc_compat.py`
  修补 Win10 19041–20347 的 WGC 探针；`.github/workflows/test.yml` 在 Windows + Python 3.12 跑全量离线单测与隐私体检。

## 许可与免责

仅用于个人学习与单机自动化研究。使用本工程导致的账号风险、封禁、数据异常由使用者自负。
