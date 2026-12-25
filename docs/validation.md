# 实机验证单

新页面或新判定接入自动输入前，先用本表记录一次人工对照验证。**验证轮次只做手动操作和只读核对，
不开启自动输入**；任何错页、串行、误报或回执不明都阻止该功能通过。只读核验任务（`ScreenReadTask` /
`DailyInspectionTask`）可以直接用来取两次读数；自动任务必须先完成离线单测与夹具回归。

## 记录规则

1. 记录客户端版本、时区、客户区实际像素、显示缩放/DPI、窗口模式（窗口化/全屏/无边框）、
   截图后端（WGC/BitBlt_RenderFull/BitBlt）、游戏语言与 UI 缩放、HDR 状态。
2. 同一稳定页面间隔约 1 秒做两次只读识别，分别记录人工真值和两次读数；
   不一致、识别出未知或缺少对应状态模板时，结论只能是「未确认」，不能靠放宽阈值凑通过。
3. 缺少同档亮/暗/勾、启用/禁用等状态模板时，不能由进度满、红点或按钮文案单独推定已领取。
   领取/消耗回执不明时保留 `configs/daily-pending.json`，人工核对到账后再删除。
4. 截图/日志可能含 UID、昵称、聊天等个人信息：分享前必须用脱敏副本（`tasks/privacy.py` 的遮罩
   规则或手动涂黑），不要上传原始截图、完整日志和个人配置。
5. 是否支持非 1080p 分辨率按页面单独记录，必须用真实窗口渲染复查，不能用缩放截图冒充实机。

## 验证单模板

| 日期 | 客户端版本 | 时区 | 客户区像素 | 显示缩放/DPI | 窗口模式 | 截图后端 | 页面/状态 | 人工真值 | 第 1 次读数 | 第 2 次读数 | 差异与判断 | 结论 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 待填 | — | Asia/Shanghai | 1920×1080 | — | 窗口化 | WGC | — | — | — | — | — | 待验证 |

## 当前状态（以 README 与测试记录为准）

| 页面/能力 | 已有依据 | 还需补的验证 |
| --- | --- | --- |
| 启动链路（启动器→标题页→主世界） | 2026-12-17 提权实机跑通冷启动接管/已运行接管（README）；2026-12-19 提权冷启动再次跑通（1.0.0.31，更新弹窗点击被吞→settle+重试）；2026-12-20 提权实机 1.0.0.36：冷启动启动器段通过，「等待标题页」300s 被新版首启「正在编译着色器」（整轮 5 分钟以上，失败取证 OCR 0.99）耗尽后误报超时 → 已改为编译中暂停标题页计时 + 1800s 熔断；已运行接管（标题页 CLICK TO START → 主世界）23s 通过 | Win10 19041–20347 的 WGC 探针仍需实机反馈（离线单测已补）；**着色器修复后的编译场景未再实机复现**（只做了失败截图 OCR 命中回放 + 标题页负例），下次版本更新后的首次启动时验收 |
| 待办事项·城中漫游领取 | 2026-12-17 实机：领取 1 项后按钮消失；ESC 两次回主世界（README）；2026-12-19 实机领取 1 项 / 空列表 0 项两次 | 多奖励 / 不同分辨率下的第二次读数 |
| 邮箱·领取全部 | 2026-12-17 实机：已获得浮层→点空白关闭；已领完再点不弹浮层按默认口径继续（README）；2026-12-19 实机默认口径两次（无可识别确认/浮层）；**2026-12-25 提权实机（一条龙内）**：首轮有未领补偿邮件时点「领取全部」弹出「已获得」浮层并领完附件，但在关浮层时命中 `OneDragonTask` MRO 冲突（`MallFlowMixin._close_reward_overlay` 覆盖了 `MailClaimMixin._close_reward_overlay`，关浮层后误等回到商城页超时）→ 已将 `tasks/mall.py` 改为 `_close_mall_reward_overlay` / `_wait_mall_overlay_closed` 并在 `tests/test_one_dragon.py` 补 MRO 回归测试；次轮无未领邮件按默认口径顺利通过并退回主世界 | 修复后在一条龙内再次命中「已获得」浮层的实机复测；严格回执模式（Require Claim Confirmation=true）的实机验证 |
| 商城月度采购（一条龙启动检测 `商城月度采购` / 旧 `Run Mall Monthly`，默认开；独立壳隐藏；限购每月 1 号刷新） | 2026-12-20 使用者 7 张 1919×1079/1918×1078/1917×1079 实机截图脱敏入库：`mall_esc_menu.png`（ESC 菜单「商城」）、`mall_home.png`（商城/当期特选/左侧思绪兑换）、`mall_thought_shards.png`（思维碎片页：共享审视弹/解谜弹/演绎弹 + 独有镜中你我之谜等）、`mall_thought_gravel.png`（思维砂砾页：共享三弹 + 独有《万物研究》/书签/原液）、`mall_audit_dialog.png`（审视弹 兑换数量：5、消耗 300、限购 5/5、右上 1665）、`mall_puzzle_dialog.png`（解谜弹 数量 1、消耗 60、限购 5/5）、`mall_reward_audit.png`（已获得 数量 5、点击空白区域关闭）；模板 `mall_quantity_plus` bbox (1268,621,40,40) 自匹配 1.000、审视弹弹窗 0.980、全部负例 ≤0.327；页签按两页独有物品命中（≥2 且另一页 0 命中）判定，共享商品名不参与；**2026-12-20 晚按使用者要求「放在启动一条龙的时候检测执行」并入一条龙**：配置页最前 `商城月度采购` 开关（兼容旧 `Run Mall Monthly`，默认开），一条龙启动确认主世界后先按 `configs/mall-monthly-state.json` 的 `purchased_month` 检测，本月未购才走流程并记月份，本月已购只跳过（不打开商城）；失败不写月份、下次一条龙重试（整条入口仍受 pending 账本门控）；独立壳 `MallMonthlyTask` 退为 hidden 调试壳；离线 `tests/test_mall.py` 37 项（含状态文件/按月只执行一次/失败不记账）+ `tests/test_one_dragon.py` 启动顺序/开关 + `tests/test_launcher_page.py` mall 6 项识别回归 | **实机未验收**：提权实机全流程（ESC 商城→思绪兑换→确认思维砂砾→只买审视弹/解谜弹点到买满→ActionJournal→确认→已获得浮层数量=购买数→关闭→第二件→回主世界）；加号模板实机命中/点击后数量递增；第二次打开时限购/余额读数；剩余为 0/已售罄/重跑界面（目前只按 5/5 截图「限购:X/Y」语义实现为点取消不购买）；**一条龙启动检测实机验收**（开关、首次运行购买并写 state、同月第二次一条龙跳过不打开商城、跨月重跑、失败不写月份下次重试、pending 账本门控）；不同分辨率/UI 缩放/语言 |
| 清体力·开启副本（StaminaTask，任务页可见主从配置卡） | 2026-12-19 提权实机：一条龙内两次「历练→日常筹备→实战锻炼前往→快速移动→W 2 步→F 开启历练→进入历练→副本 HUD」跑通（第二次约 40s） | 不同关卡/体力的连续多轮与 0 精力边界 |
| 历练通关领奖（TrainingClaimFlowMixin / 一条龙 `历练清体力`） | 2026-12-20 使用者 4 张 1919×1079 实机截图脱敏入库：`training_claim_world.png`（沙漏徽记 6m）、`training_claim_prompt.png`（「F 领取奖励」、3m）、`training_claim_dialog.png`（x1/x2、120/240、放弃/领取奖励）、`training_claim_success.png`（历练成功、消耗：30、退出历练/再来一次）；模板 `training_claim_marker`（bbox (934,290,39,27)）自匹配 1.0、跨帧全帧搜索 0.98、旧夹具全不命中；`main_world_key_tab` 收紧为 (1835,1032,28,16)，prompt 帧 Tab 0.997（旧 0.689）；蓝底选中态 0.925/0.003；离线单测 `tests/test_training_claim.py` 覆盖规则/流程/账本/失败分支，`tests/test_launcher_page.py` 识别回归；**2026-12-25 提权实机（增强历练会话，清空体力+再来一次）**：历练页场景精力读数实机生效（`195/240`，规划 6 场），进「实战锻炼」完成自动战斗（音频/视觉黄光化解多次命中）并回到主世界；回主世界后模板命中左边缘离屏书页徽记 `< 📖`（初始 `(322,368)`），但连续发送 `SendInput(MOUSEEVENTF_MOVE, dx=-260)` 共 36 步（含 2 轮 `S` 后退恢复）未能将沙漏转入视野（徽记滑至椭圆左端 `(272,442)` 后完全停滞，行走 0 步，最终于 `training_claim_prompt_not_found` 失败取证，未发领奖输入、无 pending 残留） | **阻塞点待查**：实机验证 `SendInput(MOUSEEVENTF_MOVE)` 在白银之城（UE + ACE）中是否被忽略/限幅/需分小步或改用键位+视角复位方案；解决转镜头后再验收对准/W 靠近→F→弹窗 OCR/蓝底选中态→领取奖励→历练成功消耗 30/60→「退出历练」/「再来一次」续战与精力对账；x2(60) 分支、未通关只出现「开启历练」与 0 精力边界 |
| 城市地产收益（EstateDailyTask / 一条龙 `城市地产收益`） | 2026-12-19 提权实机（1920×1080，窗口化，WGC）：夹具 `estate_ready.png`（已达上限，14,500/41,000、19,437/0、+9/+0）、`estate_collectible.png`（当前可领取 77/0）、`estate_cooldown.png`（04:04 后可领取、5/0），左下 UID/延迟已涂黑；模板 `estate_title`/`estate_plan`/`estate_milestone`/`estate_menu_entry` 在三张夹具命中、其他页面全不命中；EstateDailyTask 实机：当前可领取 +311=预览、冷却 297s；冷却中 14/0、186s 跳过；一条龙内 19:12 领取 +63=预览、冷却 299s | 里程碑就绪态/「可获得奖励」点击与回执（账号当前未就绪，只跳过不点）；计划阶段红点；其他分辨率/UI 缩放/语言；`Allow Single Column Extra` 真实 +1 tick 触发证据；`当前可领取` 点击在非 1080p 下的点击框 |
| 只读巡检（ScreenReadTask / DailyInspectionTask） | 2026-12-17 实机跑通（17 个文字块 / 主世界四模块未确认，README） | 新页面按上表补夹具与两次读数 |
| 队伍头像识别（char_firtho / char_cynthia_ii） | 2026-12-20 使用者实机 1919×1079 队伍轮盘截图脱敏入库：`ok_templates/party_hud_firtho.png`（左下 UID/延迟已涂黑），1 号侦探 / 2 号劳伦 / 3 号馨西亚二世 / 4 号法索；4 号位 `char_firtho` bbox (278,858,34,38) 导出 `char_firtho_1919x1079_278_858.png`、3 号位 `char_cynthia_ii` bbox (198,962,42,40) 导出 `char_cynthia_ii_1919x1079_198_962.png`，源图自匹配 1.000；同帧 `char_detective` 0.930 / `char_lorin` 0.893，3 号位不误报阿芙、4 号位不误报考狄莱；旧夹具 4 号槽位框内对 `char_firtho` 最高 0.493（`main_world.png`）、3 号槽位框内对 `char_cynthia_ii` 最高 0.626（`party_hud.png`），均 <0.70；离线回归 `tests/test_launcher_page.py` | 实机战斗中头像变暗/切人后 `char_firtho` / `char_cynthia_ii` 命中率待复测 |
| 自动战斗框架 | 默认关闭；离线干跑 + 视频/实机帧夹具；2026-12-18 实机 E/Q/F 发键（80 次）；2026-12-19 一条龙内两轮副本自动战斗（进本→战斗→回主世界）均正常结束，切人/头像记忆/闪光轮询有日志；2026-12-19 20:41 实机截图取证处决提示：F 键帽 + 红/白圆环（`combat_execute_prompt.png`，UID/延迟已涂黑），与两帧视频独立正样本 `combat_flash_fire_negative_n8_10606/10515.jpg` 一起回归，交互 F/E 键帽与战斗/脱战/菜单帧负样本全不命中，已接入 `action_available('execute')` 门控（取消 F 盲发，默认 `Assumed Actions` 仅 `skill,ultimate`）；2026-12-21 力竭红弧判定（`party_state.py`）已从战斗主链路摘除、`Combat Exit Frames` 默认上调为 `12` | 入战 `combat check not in combat` 仍偶发（整轮重进，未中断任务）；闪光提示音主模板已入库（2026-12-19 视频去变调对齐平均；离线流式验证黄 119/158、红 32/33、跨色 0，中位延迟 +0.115s/+0.059s，见 `docs/flash_audio_research_20261218.md` §7），**实机音频命中/误触/延迟未验收**、真实录像负样本夹具与模板生成脚本未入库；E/Q 读屏与阈值校准；处决提示实机运行中命中/消失窗口与按 F 时机复测（当前仅截图+视频帧取证） |
| 一条龙（OneDragonTask） | 2026-12-19 提权实机：冷启动轮（AutoStart→Launcher→待办/邮箱/进本/战斗/回主世界/侦探行令纪事页收取）跑通；主世界起第二轮 351s 全链完成；**19:10:39–19:15:42（303s）含城市地产全链**：待办 0 → 邮箱 → 城市地产「当前可领取」+63=预览、冷却 299s → 副本 1 轮 → 侦探行令纪事/行录均收 → 主世界，收尾「一条龙完成：待办领取 0 项；邮箱领取完成；城市地产普通收益已领取并核验；历练副本 1 轮；侦探行令 纪事已收/行录已收」；2026-12-20 使用者确认「复苏」不消耗道具并授权直接点击，失败页自动点击路径已做离线单测（识别标题+下方按钮才点、点击后等回主世界、本轮不领奖、按钮缺失/超时如实失败）；**2026-12-25 经 GameAuto 提权实机复测两轮**：`SilverPalaceLauncher` 前置 + `LauncherTask` bootstrap（含小月卡自动领取 28 天并关闭回主世界）+ 商城月度跳过 + 待办领取 1 项 + 邮箱领取 + 城市地产领取核验（88410→105951，+17541=预览，冷却 299s）+ 增强历练读精力 `195/240` 与进本自动战斗通关均通过；首轮暴露并已修复 `MallFlowMixin`/`MailClaimMixin` 同名 `_close_reward_overlay` MRO 冲突；次轮止步于通关回主世界后沙漏转镜头对准失败（`SendInput` 相对位移 36 步未能转出离屏左边缘 `(272,442)`），后续领奖弹窗/续战/侦探行令本轮未跑到 | 历练领奖转镜头机制修复与完整领奖/续战/侦探行令整链复测；失败页自动点「复苏」实机验收；城市地产里程碑就绪分支；MRO 审计发现 `RoamGiftFlowMixin` 与 `SignInFlowMixin` 亦共享 `read_view`/`decide`/`verify`/`action_effect` 方法名（同时启用实验性日常前需拆开） |
| 侦探行令页签/收取 | 2026-12-19 实机：纪事页一键收取→升级动画 8→9、按钮消失；行录页一键收取→「已获得」浮层→点空白关闭；金环/子页签自洽 | 行录页无可收项跳过分支；`Require Claim Confirmation=true` 严格模式 |
| 页面骨架/一键日常编排 | 2026-12-19 统一 `PageSkeletonTask` 管线（读屏→规则→坐标→ActionJournal→FrameGate→回执）+ `SkeletonModuleAdapter`；26 个离线测试（`tests/test_flow_skeletons.py`）；2026-12-24 提权实机同步 5 个未取证页面最新状态（见下行），所有骨架仍保持 `PLANNED`/`visible=False`/默认关闭 | 各页面待接入 `read_view()` 后逐个手跑再上调 evidence |
| 活动签到（SignInTask / SignInFlowTask） | **2026-12-24 提权实机（1920×1080，窗口化，WGC）**：真实入口 `ESC → 城中大事 → 十四日推演`（08–14 共 7 格），点第 `08` 格后**一次领完 `08–11` 四格「待领取」→「已领取」**（`12–14` 保持「待签到」）；夹具 `ok_templates/signin_before.png` / `signin_after.png`（左下 UID/延迟已涂黑），7 格底部状态条 OCR 置信度 0.994–1.000；`sign_rules` 新增 `allow_multi_ready=True` 支持（默认 `False` 保留单格严格单测），`tasks/signin.py` 新增 `Sign Multi Ready` 与 `SIGNIN_CALIBRATED_DEFAULTS` | 将 `SIGNIN_CALIBRATED_DEFAULTS` 与实机状态条读数接入默认配置并手跑复核；非 1080p 与 `拾星入夜` 等其他活动页签区分 |
| 漫游足迹礼盒（RoamGiftTask / RoamFootprintTask） | **2026-12-24 提权实机（1920×1080，窗口化，WGC）**：领登录游戏（`0→20`）→ 20 档亮起（白亮圆环+红点）→ 领取变已领取（深蓝圆+白勾）；夹具 `ok_templates/roam_locked.png` / `roam_ready.png` / `roam_checked.png`（UID/延迟已涂黑）；导出模板 `roam_gift_ready` `(299,659,58,58)` 与 `roam_gift_checked` `(306,672,46,30)`，全夹具扫描正样本 1.000 / 独立 `hotel_locked_toast.png` 20 档已领命中 / 负样本 0 误报；灰度 2x 放大区域 OCR 识别积分 `0=0.985` / `20=1.000`，五档数字 crop `0.9999+`；`tasks/roam.py` 新增 `ROAM_CALIBRATED_DEFAULTS` | 接入 `roam_gift_ready`/`roam_gift_checked` 作为默认读数并做 40/60/80/100 多档跨档实机复核；红点微弱呼吸动画下模板阈值稳定性 |
| 咖啡工坊（CoffeeWorkshopFlowTask / 一条龙 `实验性活动项目→咖啡工坊`） | 2026-12-21 MIT `third_party/spcoffee` 识别核心 + 离线测试；**2026-12-24 提权实机（1920×1080，窗口化，WGC）**：导航 `ESC → 城中动向 → 万能事务 → 咖啡工坊 → 快速移动 → W 靠近 → [F] 咖啡工坊 → 营业菜单` 全程跑通；夹具 `ok_templates/city_trends.png` / `universal_affairs.png` / `coffee_map.png` / `coffee_prompt.png` / `coffee_menu.png`（UID/延迟已涂黑）；`coffee_rules.find_interaction_prompt` 实机验证排除漂浮招牌（`None`）并精确命中 `[F] 咖啡工坊`；`spcoffee` `CoffeeAnalyzer.detect_entry` 在 `coffee_menu.png` 实测 `title_matches=103, button_matches=75, title_ok=True, button_ok=True`（负样本全部 False） | 本账号仅解锁第 1 关 `入门指南`（`理论与实践` 锁定未花行程试玩），局内制作/评分/结算/跳过并退出/领奖回执待实机验收；`峰值营业` 页签未切换验证 |
| 红藤秘弈（ScarletGambitFlowTask / 一条龙 `实验性活动项目→红藤秘弈`） | 2026-12-21 MIT `tasks/vine/` 策略移植 + 离线测试；**2026-12-24 提权实机（1920×1080，窗口化，WGC）**：导航 `城中动向 → 万能事务 → 红藤秘弈 → 快速移动 → [F] 红藤秘弈 → 主菜单 → 挑战 → 难度说明 → 选关页` 跑通并发现 3 处关键实机差异：① 进度为 **`已通关 0/8`**（8 个包厢 `难度 I–VIII`，非假设 `0/3`）；② 牌图标边缘会被 OCR 粘连成 `|红藤秘弈`（`_find_vine_prompt` 已剥离前缀）；③ 首次打开带强制引导气泡且需点右上返回箭退出；夹具 `ok_templates/vine_map.png` / `vine_prompt.png` / `vine_menu.png` / `vine_stage_select.png`（UID/延迟已涂黑）；导出模板 `vine_role_next` `(1825,510,48,48)` 全夹具无误报 | 牌桌手牌 8/9/10 张几何与点数模板、商店 4 格/余额回执、印章使用、领奖份数调节与回执未实机开局验证；`Only Advise` 只读牌桌验证 |
| 希尔伯特旅馆（HilbertHotelFlowTask / 一条龙 `实验性活动项目→希尔伯特旅馆`） | 2026-12-21 `hotel_rules.py` + `hotel.py` 离线测试；**2026-12-24 提权实机核查（1920×1080，窗口化，WGC）**：待办「通关1次希尔伯特旅馆 → 前往」弹出 **`功能暂未解锁`**（夹具 `ok_templates/hotel_locked_toast.png`，UID/延迟已涂黑）；已核查 `城中动向 → 万能事务`（仅 4 张卡）、`待办 → 历练/假想实验/作战范式` 与 ESC 第 2 页均无入口 | 账号解锁后再采集登记入住/续订、选卡、门标/过门、战斗、住宿激励与退房离店 |
| 皇家骑术竞技赛（RoyalRaceFlowTask，独立可见任务） | 2026-12-21 `race_rules.py` + `race.py` 假 OCR/假帧测试 `test_race.py`；仅参考 Xicheng-Z 公开 README/TEST-RESULT 文案（白日大道教堂北区、两圈、重新挑战、25 行程） | 入口导航未实现（需手动到赛前页）；Race 开始/倒计时/终点/成绩/消耗/奖励/行程/货币标签默认空；`Race Green Bar Region` 与 `_race_vision_provider` 未配置时不按 Shift/A-D；实机赛道截图后校准 |
| 自动推进/跳过剧情与自动收集线索（QuestFlowTask / CluesFlowTask，触发任务） | 2026-12-21 `quest_rules.py`/`clues_rules.py` 纯逻辑 + `test_quest_flow.py`/`test_clues_flow.py` 合成帧/假 OCR；行为参考 ok-spa 任务文档与 Els00Qan quest.py（只读） | 无实机模板/夹具：推进提示金/白图标形状、字幕/选项区域、跳过确认框布局与风险文案、剧情梗概页按钮、16:9 线索标题/控件区域、线索图标颜色/形状启发式与 `S` 转镜头；默认 `_enabled=False`，误检风险在实机前先只读观察 |
| 基础设施（异常重试/暂停通知/诊断包/预览 UID 遮挡） | 2026-12-21 `test_resilience.py`/`test_diagnostics.py`/`test_preview_privacy.py` 离线 + 真实 ok.core.screenshot.Screenshot.to_pil_image 路径验证；config.py 已安装 screenshot_processor | 真机 GUI 通知（toast/托盘/任务栏闪烁）、overlay UID 画笔（未注册）、诊断包 CLI 对真实日志/配置的脱敏抽查、任务异常 5s 重试与连续 5 次失败暂停在实机任务中的行为 |
## 逐页最小检查项

- **主世界 HUD**：`main_world_key_h`、`main_world_key_alt`、`main_world_key_tab` 三个特征必须**同时**
  命中（阈值默认 0.70）；菜单/过场/加载页不得误判为主世界。
- **领取类按钮**：点击前记录 OCR 数量/状态，点击后必须观察到「领取」数量减少或对应状态模板变化；
  不消失就保留 pending 并失败取证，不重复点击。
- **消耗精力/资源**：点击前核对页面、按钮与消耗文案；进入副本必须确认副本内 HUD；
  结果不明时保留 pending，人工核对后再继续。通关领奖：弹窗必须同时确认提示/两档选项/放弃/领取奖励/右上精力，
  核对选中档位（蓝底占比）与「消耗：N」回执；只识别到「开启历练」或转满一圈找不到「领取奖励」时不得点确认。
- **商城月度采购**：必须先按两页独有物品确认「思维砂砾」页（共享的审视弹/解谜弹/演绎弹不能当判据；
  冲突/未知不点页签）；只买审视弹/解谜弹，买满数量=「限购:X/Y」剩余数=滑条右端最大值，读不清/不一致
  不猜；确认前核对余额≥消耗并写 ActionJournal；只认「已获得」浮层且中间数量=购买数量为回执，
  缺失/不符保留 pending 并失败、不重复点击；其它商品/页签/入口/减号/双箭头不点；限购每月 1 号刷新。
  启动检测：`商城月度采购`（一条龙配置最前，兼容旧 `Run Mall Monthly`，默认开）在确认主世界后最先执行
  `_run_mall_monthly_once()`；状态文件 `configs/mall-monthly-state.json` 的 `purchased_month` =
  当前月份则只跳过（不打开商城/不点击），否则走完整流程并在成功后写月份；失败不写、下次一条龙重试；
  关闭开关则一条龙不做商城步骤；同月重跑需人工删状态文件。
- **输入守卫**：每次输入前任务未停止、游戏窗口在前台、窗口句柄/PID/客户区尺寸未变；任何一项无法确认
  都拒绝输入。2026-12-20 起外部按住键盘按键/鼠标键不再阻止输入（只保留任务停止/失焦/窗口身份校验；
  实机 08:37:03 外部左键触发 `user_busy` 把正在战斗的一条龙停掉，按使用者口径移除）。
- **隐私**：保存的失败截图已按比例遮住身份区，OCR 日志 UID/长数字已替换；分享前仍需人工检查。
