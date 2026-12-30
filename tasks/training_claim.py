"""实战锻炼（历练）通关后的领奖闭环：回沙漏 → F「领取奖励」→ 选 x1/x2 → 核验 → 退出历练。

实机取证（2026-12-20 使用者 4 张 1919x1079 截图；脱敏夹具与模板见 ok_templates/、assets/templates/）：
- training_claim_world.png：通关回到主世界，远处沙漏上方是「历练」书页徽记 + 距离「6m」；
- training_claim_prompt.png：走近到 3m 出现「F 领取奖励」交互提示；
- training_claim_dialog.png：「领取奖励」弹窗——可消耗精力领取对应奖励，请确认是否领取；
  x1「消耗 x30 获取奖励」（蓝底选中，默认）/ x2「消耗 x60 获取2倍奖励」；
  底部「放弃奖励」/「领取奖励」；右上角精力 120/240；
- training_claim_success.png：「历练成功」结算页——「获得」奖励、「消耗：30」、
  「退出历练」/「再来一次」。

流程（`_claim_training_reward(run_index, ...)`）：
1. 通关回主世界后，先用局部 ROI 核查当前视角有没有「F 领取奖励」提示；没看到就按
   `Claim Scan Turn Pixels` 逐步转镜头（最多 `Claim Scan Max Turns` 步）寻找 `training_claim_marker`
   书页徽记或中央「Nm」距离文字，找到后纠偏对准画面中央（`CLAIM_ALIGN_TOLERANCE_RATIO`）。
   **2026-12-27 加白光校验**：书页徽记模板命中必须同时在其正下方找到沙漏白色光晕（亮白低饱和
   横向亮斑），否则视为背景/任务同类图标忽略（12-27 实机 14:38 模板 0.912 的假目标下方没有白光）。
   **2026-12-27 第 3 轮失败复盘（17:47:56–17:48:40）**：19m 处书页徽记（模板 0.925）是真沙漏，下方有「19m」
   和沙漏白光，但远距时距离文字压在白光上 + 向上星芒细条，三者连成 103x68、宽高比 1.51 的块被 1.6 门槛否掉
   （日志误报「没有沙漏白光」；17:48:23 起改追画面中下方 7497px 石台受光面，原地转向 53 步、行走 0 步）。
   已修：`_find_claim_glow` 找不到白光且徽记下方读得到距离文字时，按文字底边切掉上方像素再找（切后
   103x42 / 2201px / 2.45）；一致性校验读到距离文字时以文字底边为界（不再用固定 3% 屏高），未读到距离
   文字才用 3% 屏高挡压在徽记底边的白墙。初始获取阶段仍只采信「template 命中且正下方白光校验通过」且
   通过一致性校验的候选（非头顶近距：白光中心在徽记正下方 ±6% 屏宽）；独立白光与自由距离文字在获取前
   一律忽略，不得打断整圈扫描（17:47:58 任务距离 15m、17:48:10 白墙/天空 20547px 等属此类）。
   整圈扫描仍无候选时才进入有界降级：再转最多 `CLAIM_DEGRADE_SCAN_TURNS` 步，只放宽到画面中央
   窄区、面积/宽度/长宽比更严且连续两帧一致的白斑；仍不采信自由距离文字、不点击。
   获取后才保留原有已验证行为：徽记移出视锥后白光仍在画面里就用白光框继续对准/逼近（source=glow），
   白光面积当近距代理；
2. 对准后按 W 小步靠近并监测距离/白光面积变化防停滞（卡住/走过头时后退或侧移恢复；近距 overhead
   阶段恢复不跳跃），直到出现「F 领取奖励」；走路中白光与徽记都从视野里消失 = 疑似已走过、
   沙漏在背后，按 `CLAIM_MAX_TURN_AROUNDS` 转身（半圈）找回，不再盲推/盲跳；
   若只识别到「F 开启历练」= 本轮未通关，直接失败取证；转满/超时仍找不到提示也失败取证；
3. 按 F 打开弹窗后，OCR 必须同时确认「可消耗精力」「请确认是否领取」「放弃奖励」
   与底部「领取奖励」按钮、选项与右上角精力「当前/上限」（支持普通本 x1/x2 与周本单档 x1=60），
   缺一项就重试到超时后失败；
4. 按 `Training Multiplier`（single/double/auto，兼容旧 `Claim Reward Multiplier`）选目标档位，并用
   `tasks.training_rules.option_highlight_scores` 的蓝底占比判定当前选中态：选错就点目标档位后
   复核；判不出选中态或复核失败直接失败，绝不在未确认档位时点「领取奖励」；
5. 点「领取奖励」前写 ActionJournal（module_id=stamina, action_id=claim_training_reward），
   点后等「历练成功」结算页并核对「消耗：N」等于所选档位消耗、领奖前精力足够；通过才 confirm，
   否则 mark_uncertain + 截图/OCR 如实失败，不重复点击；
6. 默认点「退出历练」回主世界（多轮由一条龙走原传送链路）；仅当显式开启 `repeat=True`
   （`StaminaTask`「结算直接再来一次」/ `Training Repeat In Place=True`，默认关闭）时调用
   `_repeat_training_success` 点「再来一次」原地续战。

只读进度：副本内 `_update_dungeon_progress()` 解析「击败所有敌人：N/10」与顶部倒计时，
写日志并进入失败取证说明本轮打没打通，不参与任何放宽判定。宿主类需提供 GameTaskBase 的
公共工具（`_foreground_frame/frame/ocr/click/send_key/_step_key/_fail_with_evidence/` 账本等），
OneDragonTask 满足（`_step_key` 来自 StaminaFlowMixin）。
"""

import re
import time

import cv2
from ok import Box

from tasks import training_dungeons, training_plan, training_rules
from tasks.stamina import APPROACH_STEP_SEC, APPROACH_STEPS, OPEN_PROMPT_TEXT

# 交互提示 / 弹窗 / 结算页 OCR 文案（实机 2026-12-20 截图）
CLAIM_PROMPT_TEXT = "领取奖励"
CLAIM_DIALOG_HINT_TEXTS = ("可消耗精力", "请确认是否领取")
CLAIM_GIVEUP_TEXT = "放弃奖励"
TRAINING_SUCCESS_TEXT = "历练成功"
EXIT_TRAINING_TEXT = "退出历练"
REPEAT_TRAINING_TEXT = "再来一次"
# 沙漏上方的「历练」书页徽记模板（源图 ok_templates/training_claim_world.png）
CLAIM_MARKER_FEATURE = "training_claim_marker"
CLAIM_MARKER_THRESHOLD = 0.70
# 距离文字「6m」「3m」「14m」：只在镜头朝向沙漏且未近到出提示时出现，用来兜底定位与闭环测距
DISTANCE_PATTERN = re.compile(r"^\s*(\d{1,2})\s*[mM]\s*$")
# 交互提示小区域 OCR（覆盖画面中下部 F 键帽 + 「领取奖励」/「开启历练」）
CLAIM_PROMPT_ROI = (0.35, 0.35, 0.85, 0.85)
# 距离文字兜底区域 OCR（仅在模板未命中时扫中央区域）
CLAIM_DISTANCE_ROI = (0.25, 0.10, 0.75, 0.65)
# 闭环对准与逼近参数
CLAIM_ALIGN_TOLERANCE_RATIO = 0.04  # 1080p 下 ±77px（旧值 0.10=±192px，14m 处会斜向走偏）
CLAIM_EDGE_MARKER_RATIO = 0.25      # 偏移 ≥25% 屏宽（离屏箭头标）时直接用整步 turn_px 快转
CLAIM_ALIGN_GAIN = 2.0              # 比例对准系数（鼠标单位/屏幕像素；兼顾常规 ~0.09 与放大 ~0.40 px/count 无震荡）
CLAIM_ALIGN_MIN_DX = 200            # 比例微调最小鼠标单位（受 turn_px 上限约束）
CLAIM_ALIGN_MAX_TURNS = 12          # 单轮对准最大转向次数（与 scan_turns 独立计数）
CLAIM_STALL_STEPS = 3               # 连续 N 步距离未缩短则判定受阻/走偏
CLAIM_RETREAT_STEPS = 2             # 恢复时小幅后退步数（不再盲退 12 步）
CLAIM_STRAFE_STEPS = 2              # 距离停滞恢复时小幅侧移步数（绕开 NPC/台阶）
CLAIM_POS_STALL_DX_RATIO = 0.0125   # 像素位移停滞阈值（1080p 下 ~24px）
CLAIM_POS_STALL_DY_RATIO = 0.0167   # 像素位移停滞阈值（1080p 下 ~18px）
CLAIM_JUMP_WALK_SEC = 0.45          # 翻越栏杆/花坛时前推跳跃持续秒数
CLAIM_JUMP_SETTLE_SEC = 0.25        # 跳跃落地后短暂稳定秒数
CLAIM_MAX_RECOVERY_CYCLES = 2       # 最多恢复重试轮数
CLAIM_LOST_SETTLE_SEC = 0.25        # 逼近时标记突然消失先等一帧确认提示是否弹出
# 高沙漏贴近后书页徽记会升到画面顶部/头顶，距离数字随之消失；此时放宽横向对准容差少转镜头。
# 注意：2026-12-27 实测 y<=0.25 屏高在 9m 外也会成立（14:38 假图标帧），所以 overhead
# 只用于放宽对准容差，不再当作「已到脚下」继续盲推；距离/接近改看沙漏白光面积，走丢看白光。
CLAIM_OVERHEAD_Y_RATIO = 0.25       # 徽记中心高于此屏高比例 → 放宽横向对准容差
CLAIM_OVERHEAD_ALIGN_TOL_RATIO = 0.08  # 头顶近距放宽横向对准容差（1920 下 ±154px），少转镜头
# 沙漏发光体（白色光晕）：世界里的发光体，只在面向沙漏时可见、越近越大。2026-12-27 用 4 张
# 实机帧（training_claim_world 6m / training_claim_prompt 3m / 14:38 假图标帧 / 14:55 8m 帧）实测：
# 亮白低饱和像素（V>=235,S<=45）连成的横向亮斑：6m 5280px(217x110)、8m 6993px(260x116)、
# 3m 25000px(551x199)；14:38 模板 0.912 的同类书页图标正下方没有任何白光（最大亮斑 1070px）。
# 因此「书页徽记模板命中 + 正下方有白光」才算真沙漏；没有白光的模板命中一律忽略。
CLAIM_GLOW_V_MIN = 235
CLAIM_GLOW_S_MAX = 45
CLAIM_GLOW_MIN_AREA_RATIO = 0.0008   # 1920x1080 ≈ 1660px
CLAIM_GLOW_MIN_WIDTH_RATIO = 0.05    # 1920 ≈ 96px
CLAIM_GLOW_MIN_ASPECT = 1.6          # 实测 1.97 / 2.24 / 2.77
CLAIM_GLOW_MAX_ASPECT = 3.0          # 独立白光兜底上限：挡住地面受光长条（14:25 地面白条 351x33=10.64）
CLAIM_GLOW_UNDER_X_RATIO = 0.16      # 徽记正下方横向范围 ±16% 屏宽
CLAIM_GLOW_UNDER_Y_START_RATIO = 0.01
CLAIM_GLOW_UNDER_Y_SPAN_RATIO = 0.45
CLAIM_GLOW_SEARCH_X = (0.08, 0.92)   # 没有模板/模板被否掉时独立找白光的画面区域
CLAIM_GLOW_SEARCH_Y = (0.20, 0.62)
CLAIM_GLOW_GROWTH_RATIO = 0.03       # 前进一步白光面积至少涨 3% 才算在靠近
# 2026-12-28 13:22 复盘：远距（17m）书页 (1048,458) 模板分 0.958、正下方 OCR「17m」底边 y≈515，
# 紧贴下方 10px 就是 92x47 / 1565px / 宽高比 1.96 的横向亮斑——只差面积 93px（<1658）、宽度 4px（<96）
# 被硬下限漏掉，导致追踪/降级全程找不到沙漏。当「高置信书页模板 + 正下方明确读到 Nm 距离文字 +
# 白光上沿在文字底边之下」三重证据同时在场时，放宽白光面积/宽度下限（长宽比与横向中线校验不变）。
CLAIM_LABEL_GLOW_MARKER_MIN_CONF = 0.85
CLAIM_LABEL_GLOW_MIN_AREA_RATIO = 0.00058   # 1920x1080 ≈ 1204px
CLAIM_LABEL_GLOW_MIN_WIDTH_RATIO = 0.042    # 1920 ≈ 81px
CLAIM_LABEL_GLOW_MAX_TOP_GAP_RATIO = 0.015  # 白光上沿在距离文字底边下方 0~1.5% 屏高内（13:22 为 10px=0.93%h）
# 2026-12-27 第 3 轮失败复盘（17:47:56–17:48:40）：19m 处书页徽记是真的沙漏（模板 0.925，下方有「19m」+ 白光），
# 但远距时距离文字压在白光上、白光带向上的星芒细条，三者连成一个 103x68、宽高比 1.51 的块，被 1.6 门槛否掉
# （日志误报成「没有沙漏白光」，其实 17:43:26 同一沙漏 13m 时还被采信过）。修法：读到距离文字时按文字底边
# 切掉上方像素再找白光（切后 103x42 / 2201px / 2.45），修复见 `_find_claim_glow`。同时把「初始获取」与「获取后
# 对准/逼近」分开：获取前只采信 template+glow 且通过一致性校验的候选（独立白光/自由距离文字不打断整圈扫描），
# 未知来源的独立白光（如 17:48 帧里 7497px 的石台受光面）在获取前不再被当成候选。
CLAIM_ACQUIRE_X_RATIO = 0.06          # 获取前：白光中心须在徽记正下方 ±6% 屏宽（屏心基线，6m 实测 0.5px、3m 23.5px）
CLAIM_ACQUIRE_X_RATIO_EDGE = 0.11     # 命中点贴屏缘时线性放宽上限 ±11% 屏宽（透视错位随离屏心距离增大；
                                      # 2026-12-27 19:36 第 4 轮：徽记 0.786w、白光偏 +141px 被固定 ±6% 误杀，
                                      # 见 _claim_acquire_x_tolerance）
CLAIM_ACQUIRE_TOP_GAP_RATIO = 0.03    # 未读到距离文字时：白光上沿须低于徽记底边 ≥3% 屏高（6m 83px、3m 110px）
CLAIM_ACQUIRE_LABEL_TOUCH_TOL_RATIO = 0.004  # 读到距离文字时以文字底边为界（容差 ±0.4% 屏高=4px；19m 实机 OCR 底边 480、切齐后白光上沿 481）
CLAIM_DEGRADE_SCAN_TURNS = 12         # 整圈（Claim Scan Max Turns）无候选后才允许的有界降级扫描步数
CLAIM_DEGRADE_GLOW_X = (0.36, 0.64)   # 降级 loose 检测只放宽到画面中央窄区（17:48 白桌在 0.59w 但长宽比 3.54 被拒）
CLAIM_DEGRADE_GLOW_Y = (0.28, 0.62)
CLAIM_DEGRADE_GLOW_MIN_AREA_RATIO = 0.0015  # 1920x1080 ≈ 3110px（6m 真沙漏 5280px）
CLAIM_DEGRADE_GLOW_MIN_WIDTH_RATIO = 0.07   # 1920 ≈ 134px（6m 217px）
CLAIM_DEGRADE_GLOW_MAX_ASPECT = 3.0   # 3m 真沙漏 2.77 / 8m 2.24 / 6m 1.97；17:48 失败帧白桌 3.54
CLAIM_DEGRADE_CONFIRM_POS_RATIO = 0.02  # 降级候选须连续两帧中心一致（≤2% 屏宽/高）
CLAIM_DEGRADE_CONFIRM_AREA_RATIO = 0.35  # 连续两帧面积变化 ≤35%（允许白光呼吸动画）
CLAIM_DEGRADE_CONFIRM_SEC = 0.15
# 2026-12-27 19:36 实机（一条龙第 4 轮）：远距回主世界时书页徽记模板没命中（只命中旁边墙上同类书页图标
# 且被一致性校验拒绝），但沙漏白光本身可见 → 整圈 36 步 + 窄区降级 12 步都找不到候选。实测该帧假书页
# 图标 (1490,286) 旁的真沙漏白光 (1650,327) 157x74、area=3197px、aspect=2.12、y=0.303h；16m 获取时
# 白光 1844px；6m/8m/3m 真沙漏 5280–25000px（模板+白光已验证）。17:48 失败帧里的假白斑：area 7169–20547px、
# aspect 1.50/3.54（白墙/白衣/天空）。因此远距获取只认：y 0.20–0.45、area 1500–5000、width 90–230、
# aspect 1.6–3.0，且**连续两帧位置/面积一致**；仍不采信自由距离文字。
# 2026-12-28 两次实机失败（13:22 / 14:25）复盘：纯白斑形状窗会把主城地面受光白条
# （14:25 地面 351x33，或 13:21 的 4863px 白斑）当 glow_far 采信，2 步就把 acquired 置 True，
# 整圈扫描被劫持，随后追着任务书页图标（与历练徽记同一张模板）来回对准直到 60s 超时。
# 修法：glow_far 必须同时要求画面里有一枚低阈值书页模板（阈值可降到 0.45 的"差一点命中"）
# 位于白斑正上方/近上方（19:36 实机锚点偏 7.3%w、在白斑上方 27px），纯白斑一律不置 acquired。
CLAIM_FAR_GLOW_AREA = (1500, 5000)
CLAIM_FAR_GLOW_WIDTH = (90, 230)
CLAIM_FAR_GLOW_ASPECT = (1.6, 3.0)
CLAIM_FAR_GLOW_Y = (0.20, 0.45)
CLAIM_FAR_GLOW_CONFIRM_SEC = 0.12
CLAIM_FAR_GLOW_CONFIRM_POS_RATIO = 0.02
CLAIM_FAR_GLOW_CONFIRM_AREA_RATIO = 0.35
CLAIM_FAR_MARKER_THRESHOLD = 0.45        # 锚点模板允许"差一点命中"（19:36 实机书页 0.933）
CLAIM_FAR_ANCHOR_X_RATIO = 0.12          # 锚点书页中心须在白斑中心 ±12% 屏宽内（与正常横向透视容差 6~11% 对齐，19:36 实机 7.3%w）
CLAIM_FAR_ANCHOR_MAX_ABOVE_RATIO = 0.30  # 锚点书页中心须在白斑上方 0~30% 屏高内（19:36 实机 27px）
CLAIM_FAR_ANCHOR_BELOW_RATIO = 0.05      # 允许锚点中心略低于白斑中心（容差）
CLAIM_MAX_ACQUIRE_RESETS = 3             # 追踪阶段因 acquire_invalid 清 acquired 的最大次数（防循环重置扫描预算）
CLAIM_INVALID_CONFIRM_FRAMES = 2         # 连续 N 帧追踪候选无效才清 acquired（单帧误识别不打断追踪）
CLAIM_MAX_TURN_AROUNDS = 2           # 走路中白光+徽记消失（疑似走过、在背后）时最多转身找回次数
# 2026-12-30 11:05 / 11:25 两次 training_claim_prompt_not_found 的待验证假设：书页徽记模板命中并已对准，
# 但角色虚化（半透明角色模型压在沙漏上）或距离过远时正下方白光被压暗/过小，被判「没有沙漏白光」后
# 当作背景图标转走。改为对准徽记后前推 2 步试探（镜头/角色位移后白光可能重新可见），
# 每轮定位最多试探 2 次（共 ≤4 步 W），仍然只认「模板+白光」或「F 领取奖励」提示，不盲点。
CLAIM_BLOCKED_PROBE_STEPS = 2
CLAIM_BLOCKED_PROBE_MAX = 2
CLAIM_BLOCKED_PROBE_ALIGN_MAX = 6
DEFAULT_CLAIM_MAX_WALK_STEPS = 24   # 闭环逼近单轮最大 W 步数（不低于 Max Approach Steps）
DEFAULT_CLAIM_MULTIPLIER = 1
# 2026-12-29 实机 5 轮：回到主世界后先撞上假书页/背景白光候选，3 次追踪失效重置 + 重扫已耗 ~50s；
# 12:38 那轮 60s 到点时刚把沙漏候选（10m, err=-78px）收进容差就被判超时；12:41 同一位置确认沙漏
# 在 4m 处（传送到位但被旧到达判定挡住）。放宽到 120s，给对齐/逼近留出余量。
DEFAULT_CLAIM_LOCATE_TIMEOUT = 120
DEFAULT_CLAIM_SCAN_TURN_PIXELS = 1800
DEFAULT_CLAIM_SCAN_MAX_TURNS = 36
DEFAULT_CLAIM_TURN_SETTLE_SEC = 0.25
DEFAULT_CLAIM_EXIT_TIMEOUT = 30
# 2026-12-27 提权实机（一条龙 6 场清空体力）：第 1 轮领奖 192→扣 30 后，第 2 轮弹窗读到 163/240，
# 高于账本预期 162（场景精力自然恢复 +1/约 70s）。参考实现按 +3 放行；向下不放宽（低于预期=额外消耗）。
DEFAULT_STAMINA_REGEN_TOLERANCE = 3
CLAIM_POLL_SEC = 0.8

TRAINING_CLAIM_DEFAULT_CONFIG = {
    "Claim Reward Multiplier": 1,
    "Claim Locate Timeout": DEFAULT_CLAIM_LOCATE_TIMEOUT,
    "Claim Scan Turn Pixels": DEFAULT_CLAIM_SCAN_TURN_PIXELS,
    "Claim Scan Max Turns": DEFAULT_CLAIM_SCAN_MAX_TURNS,
    "Claim Turn Settle Seconds": DEFAULT_CLAIM_TURN_SETTLE_SEC,
    "Claim Exit Timeout": DEFAULT_CLAIM_EXIT_TIMEOUT,
    "Claim Unstuck Jump": True,
    # 历练增强（预算/倍率/预留/续战/页面文案）：默认值保持旧行为。
    "Training Stamina Tolerance": DEFAULT_STAMINA_REGEN_TOLERANCE,
    "Training Repeat In Place": False,
    "Claim Prompt Text": CLAIM_PROMPT_TEXT,
    "Claim Dialog Hint Texts": ",".join(CLAIM_DIALOG_HINT_TEXTS),
    "Claim Giveup Text": CLAIM_GIVEUP_TEXT,
    "Training Success Text": TRAINING_SUCCESS_TEXT,
    "Exit Training Text": EXIT_TRAINING_TEXT,
    "Repeat Training Text": REPEAT_TRAINING_TEXT,
}

TRAINING_CLAIM_CONFIG_DESCRIPTION = {
    "Claim Reward Multiplier": (
        "通关后回沙漏「领取奖励」选哪档精力：1=消耗 x30 领奖励（默认，实机弹窗默认选中）；"
        "2=消耗 x60 领 2 倍奖励。选错档位会先点目标档位并复核选中态，判不出选中态/复核失败"
        "直接失败取证，不在未确认档位时点「领取奖励」"),
    "Claim Locate Timeout": "回到主世界后寻找沙漏「领取奖励」提示的总超时秒数（默认 120）",
    "Claim Scan Turn Pixels": (
        "寻找沙漏时每次横向转镜头的鼠标相对单位数（默认 1800；按半窗宽拆段、每段前归中/锚定并经 "
        "mouse_event 相对位移与输入守卫发送，实机灵敏度差异可按此键微调）"),
    "Claim Scan Max Turns": "寻找沙漏时扫描转镜头的最大步数（默认 36，覆盖一整圈；对准步数独立计数）",
    "Claim Turn Settle Seconds": "每次转镜头后的等待秒数（默认 0.25）",
    "Claim Exit Timeout": "点击「退出历练」后等待确认回到主世界的秒数（默认 30）",
    "Claim Unstuck Jump": "沙漏逼近检测到距离/位置停滞时，在后退与侧移后追加 W+Space 跳跃翻越栏杆/花坛（默认 True）",
    "Training Stamina Tolerance": (
        "领奖前后用场景精力核对时允许的**自然恢复向上容差**（默认 3；向下严格：场景低于预期"
        "视为额外消耗直接失败。2026-12-27 实机：多轮「再来一次」第 2 轮弹窗 163 高于预期 162）"),
    "Training Repeat In Place": (
        "领奖成功后是否点「再来一次」直接续战（默认 False=沿用旧链路：点「退出历练」回主世界再走"
        "传送链路；PLANNED：再来一次的消耗/语义未在本工程实机取证）"),
    "Claim Prompt Text": "主世界沙漏交互提示/领奖弹窗确认按钮文案（默认「领取奖励」）",
    "Claim Dialog Hint Texts": "领奖弹窗提示片段（逗号分隔，默认「可消耗精力,请确认是否领取」）",
    "Claim Giveup Text": "领奖弹窗放弃按钮文案（默认「放弃奖励」，只读确认存在、绝不点击）",
    "Training Success Text": "领奖成功结算页标题文案（默认「历练成功」）",
    "Exit Training Text": "结算页退出按钮文案（默认「退出历练」）",
    "Repeat Training Text": "结算页再来一次按钮文案（默认「再来一次」）",
}


class TrainingClaimFlowMixin:
    """历练领奖子流程：找沙漏「领取奖励」提示 → F → 选档 → 核验 → 退出历练。"""

    # ---------------- 小工具 ----------------

    @staticmethod
    def _box_text(box):
        return str(getattr(box, "name", box) or "").strip()

    @staticmethod
    def _box_center(box):
        return box.x + box.width / 2.0, box.y + box.height / 2.0

    def _frame_size(self):
        frame = getattr(self, "frame", None)
        if frame is None or getattr(frame, "ndim", 0) < 2:
            return None
        height, width = frame.shape[:2]
        if width <= 0 or height <= 0:
            return None
        return width, height

    def _claim_config_text(self, key, default):
        value = (getattr(self, "config", None) or {}).get(key)
        if value is None or not str(value).strip():
            return default
        return str(value).strip()

    def _claim_prompt_text(self):
        return self._claim_config_text("Claim Prompt Text", CLAIM_PROMPT_TEXT)

    def _claim_dialog_hints(self):
        raw = self._claim_config_text(
            "Claim Dialog Hint Texts", ",".join(CLAIM_DIALOG_HINT_TEXTS))
        return tuple(part.strip() for part in raw.replace("，", ",").split(",") if part.strip())

    def _claim_giveup_text(self):
        return self._claim_config_text("Claim Giveup Text", CLAIM_GIVEUP_TEXT)

    def _training_success_text(self):
        return self._claim_config_text("Training Success Text", TRAINING_SUCCESS_TEXT)

    def _exit_training_text(self):
        return self._claim_config_text("Exit Training Text", EXIT_TRAINING_TEXT)

    def _repeat_training_text(self):
        return self._claim_config_text("Repeat Training Text", REPEAT_TRAINING_TEXT)

    def _training_repeat_in_place(self):
        return self._cfg_bool("Training Repeat In Place", False)

    def _training_multiplier_mode(self):
        """倍率模式：Training Multiplier 优先；兼容旧键 Claim Reward Multiplier=2。"""
        config = getattr(self, "config", None) or {}
        raw = config.get("Training Multiplier")
        old_value = self._cfg_int("Claim Reward Multiplier", DEFAULT_CLAIM_MULTIPLIER)
        legacy = "double" if old_value == 2 else "single"
        if raw is None or not str(raw).strip():
            return legacy
        mode, error = training_plan.normalize_multiplier(raw)
        if error:
            self.log_info(
                "Training Multiplier=%r 非法（%s），按旧键 Claim Reward Multiplier=%d 处理"
                % (raw, error, old_value))
            return legacy
        if mode == "single" and old_value == 2:
            self.log_info("兼容旧配置 Claim Reward Multiplier=2：Training Multiplier 为默认 single 时按 double 处理")
            return "double"
        return mode

    def _claim_multiplier(self):
        """旧接口：把倍率模式映射成 1/2（auto 在弹窗处按场景余额决定，这里返回 1）。"""
        mode = self._training_multiplier_mode()
        return 2 if mode == "double" else 1

    def _training_claim_settings(self):
        config = getattr(self, "config", None) or {}
        category = training_plan.config_category(config)
        dungeon = training_plan.config_dungeon(config)
        budget = max(0, self._cfg_int("Training Stamina Budget", 0))
        return {
            "category": category,
            "dungeon": dungeon,
            "unit": training_dungeons.training_cost(category, dungeon),
            "weekly": training_dungeons.is_weekly(category),
            "mode": self._training_multiplier_mode(),
            "reserve": max(0, self._cfg_int("Training Reserve Stamina", 0)),
            # 旧链路（未由增强流程注入计划）下预算 0 视为不设上限，保持旧多轮行为。
            "budget_cap": budget if budget > 0 else None,
            "tolerance": max(0, self._cfg_int(
                "Training Stamina Tolerance", DEFAULT_STAMINA_REGEN_TOLERANCE)),
            "max_rounds": None,
        }

    def _init_training_ledger(self, stamina=None):
        """初始化本轮领奖账本（已存在则沿用，供增强流程注入计划）。"""
        ledger = getattr(self, "_training_ledger", None)
        if ledger is not None:
            return ledger
        settings = self._training_claim_settings()
        ledger = dict(settings)
        ledger.update({
            "spent": 0,
            "rounds_claimed": 0,
            "expected_stamina": None,
            "weekly_quota": getattr(self, "_training_weekly_quota", None),
            "weekly_trial": bool(getattr(self, "_training_weekly_trial", False)),
        })
        self._training_ledger = ledger
        return ledger

    def _reset_training_ledger(self):
        self._training_ledger = None

    def _interaction_prompt(self, boxes, text):
        """从 OCR 框里找「F + 文案」交互提示（实机：F 键帽在左、文案在右，画面中下部）。"""
        size = self._frame_size()
        if not boxes or size is None:
            return None
        width, height = size
        pattern = self._text_pattern(text)
        candidates = []
        for box in boxes:
            name = self._box_text(box)
            cx, cy = self._box_center(box)
            if pattern.match(name):
                if cy >= 0.35 * height and cx >= 0.40 * width:
                    candidates.append(box)
            elif self._text_pattern("F" + text).match(name) and cy >= 0.35 * height:
                # OCR 偶尔把键帽和文案合并成一个框（如「F领取奖励」）
                return box
        if not candidates:
            return None
        key_pattern = self._text_pattern("F")
        keycaps = [box for box in boxes if key_pattern.match(self._box_text(box))]
        for box in candidates:
            _, cy = self._box_center(box)
            for key in keycaps:
                _, key_cy = self._box_center(key)
                gap = box.x - (key.x + key.width)
                if abs(key_cy - cy) <= 0.05 * height and 0 < gap <= 0.15 * width:
                    return box
        return None

    @classmethod
    def _parse_distance_m(cls, box):
        match = DISTANCE_PATTERN.match(cls._box_text(box))
        if not match:
            return None
        try:
            return int(match.group(1))
        except (TypeError, ValueError):
            return None

    def _find_distance_box(self, boxes, frame, marker_box=None):
        """从 OCR 框提取中央区域「Nm」距离框；若给了 marker_box 则优先选其下方最近的框。"""
        if frame is None or getattr(frame, "ndim", 0) < 2:
            return None, None
        height, width = frame.shape[:2]
        if width <= 0 or height <= 0:
            return None, None
        candidates = []
        for box in boxes or []:
            dist = self._parse_distance_m(box)
            if dist is None:
                continue
            cx, cy = self._box_center(box)
            if marker_box is not None:
                mcx, _ = self._box_center(marker_box)
                mb = marker_box.y + marker_box.height
                if abs(cx - mcx) <= 0.08 * width and (mb - 0.02 * height) <= cy <= (mb + 0.12 * height):
                    candidates.append((abs(cx - mcx) + abs(cy - mb), box, dist))
            elif 0.25 * width <= cx <= 0.75 * width and 0.10 * height <= cy <= 0.65 * height:
                candidates.append((abs(cx - width / 2.0), box, dist))
        if not candidates:
            return None, None
        _, best_box, best_dist = min(candidates, key=lambda item: item[0])
        return best_box, best_dist

    def _read_distance_under_marker(self, frame, marker_box):
        """模板命中后只在徽记正下方小裁剪区做 OCR 读距离（避开全帧 OCR 开销与左侧任务距离干扰）。"""
        _, dist_m = self._read_distance_under_marker_detail(frame, marker_box)
        return dist_m

    def _read_distance_under_marker_detail(self, frame, marker_box):
        """在徽记正下方小裁剪区 OCR 读距离，返回 (distance_box, dist_m)；读不到返回 (None, None)。"""
        if frame is None or getattr(frame, "ndim", 0) < 2 or marker_box is None:
            return None, None
        height, width = frame.shape[:2]
        if width <= 0 or height <= 0:
            return None, None
        mcx, _ = self._box_center(marker_box)
        mb = marker_box.y + marker_box.height
        x1 = max(0.0, (mcx - 0.045 * width) / width)
        x2 = min(1.0, (mcx + 0.045 * width) / width)
        y1 = max(0.0, (mb - 0.01 * height) / height)
        y2 = min(1.0, (mb + 0.09 * height) / height)
        if x2 <= x1 or y2 <= y1:
            return None, None
        try:
            boxes = self.ocr(x=x1, y=y1, to_x=x2, to_y=y2, log=False) or []
        except Exception as exc:
            self.log_info(f"读取沙漏下方距离失败（忽略）: {exc}")
            return None, None
        return self._find_distance_box(boxes, frame, marker_box=marker_box)

    def _find_claim_marker_candidates(self, frame, threshold=None):
        """仅跑沙漏书页徽记全帧模板匹配（不触发 OCR），返回按置信度降序的全部命中。

        threshold 为空用正常阈值；glow_far 锚点校验传低阈值（CLAIM_FAR_MARKER_THRESHOLD）
        允许"差一点命中"的书页模板。
        """
        if frame is None or getattr(frame, "ndim", 0) < 2:
            return []
        threshold = CLAIM_MARKER_THRESHOLD if threshold is None else threshold
        try:
            matches = self.find_feature(
                CLAIM_MARKER_FEATURE, x=0, y=0, to_x=1, to_y=1,
                threshold=threshold, frame=frame, limit=8,
                robust_fallback=False)
        except Exception as exc:
            self.log_info(f"查找沙漏标记模板失败（继续扫描）: {exc}")
            return []
        if not matches:
            return []
        return sorted(matches, key=lambda box: getattr(box, "confidence", 0.0), reverse=True)

    def _find_claim_marker_template(self, frame):
        """仅取置信度最高的书页徽记模板命中（获取后对准/逼近与旧接口用）。"""
        matches = self._find_claim_marker_candidates(frame)
        return matches[0] if matches else None

    def _find_claim_glow(self, frame, marker_box=None):
        """在帧里找沙漏白色光晕（亮白低饱和的横向亮斑），返回 dict 或 None。

        给了 marker_box 时只认「徽记正下方」区域的光晕（校验模板是不是真沙漏）；
        不给时在画面中部独立找（徽记出视锥/被挡时的兜底，带 CLAIM_GLOW_MAX_ASPECT 上限，
        挡住地面受光长条）。dict 含 area/width/height/cx/cy/box，area 同时充当近距代理（越近越大）。

        2026-12-27 17:48 复盘（19m 实机帧 ok_templates/training_claim_far19m.png）：远距时「Nm」距离文字
        压在白光上、白光还带向上的星芒细条，三者连成一个 103x68、宽高比 1.51 的块，过不了 1.6 门槛，
        被误判成「没有沙漏白光」。修法：第一遍按原样找；找不到且徽记下方读得到距离文字时，按文字底边
        把上方像素切掉再找一遍（该帧切后 103x42 / 2201px / 宽高比 2.45，见 tests/test_training_claim.py）。
        """
        if marker_box is None:
            blobs = self._claim_glow_blobs(
                frame, None, max_aspect=CLAIM_GLOW_MAX_ASPECT)
            return max(blobs, key=lambda blob: blob["area"]) if blobs else None
        blobs = self._claim_glow_blobs(frame, marker_box)
        if not blobs:
            dist_box, _ = self._read_distance_under_marker_detail(frame, marker_box)
            if dist_box is not None:
                y_min = int(dist_box.y + dist_box.height)
                blobs = self._claim_glow_blobs(frame, marker_box, y_min=y_min)
        return max(blobs, key=lambda blob: blob["area"]) if blobs else None

    def _find_claim_glow_for_marker(self, frame, marker):
        """模板徽记正下方的白光：先按常规尺寸找，找不到且证据够强时按带距离文字的低门槛放宽。

        2026-12-28 13:22 复盘：17m 远距时 (1048,458) 模板 0.958 + 下方「17m」+ 紧贴下方 10px 的
        92x47/1565px/1.96 亮斑，只差 93px 面积与 4px 宽没过 1658px/96px 硬下限。放宽条件：
        模板分 ≥0.85、局部 OCR 读到 Nm 距离文字、且放宽后找到的白光上沿落在距离文字底边下方
        0~1.5% 屏高容差带内（不拉远处无关亮斑）。长宽比与横向中线校验仍由调用方一致性规则把关。
        """
        glow = self._find_claim_glow(frame, marker_box=marker)
        if glow is not None or frame is None or marker is None:
            return glow
        if float(getattr(marker, "confidence", 0.0) or 0.0) < CLAIM_LABEL_GLOW_MARKER_MIN_CONF:
            return None
        height = frame.shape[0] if getattr(frame, "ndim", 0) >= 2 else 0
        if height <= 0:
            return None
        dist_box, _ = self._read_distance_under_marker_detail(frame, marker)
        if dist_box is None:
            return None
        label_bottom = float(dist_box.y + dist_box.height)
        y_min = max(0, int(label_bottom))
        relaxed = self._claim_glow_blobs(
            frame, marker_box=marker, y_min=y_min,
            min_area_ratio=CLAIM_LABEL_GLOW_MIN_AREA_RATIO,
            min_width_ratio=CLAIM_LABEL_GLOW_MIN_WIDTH_RATIO)
        tol = height * CLAIM_ACQUIRE_LABEL_TOUCH_TOL_RATIO
        max_gap = height * CLAIM_LABEL_GLOW_MAX_TOP_GAP_RATIO
        near = []
        for blob in relaxed:
            top = float(blob["box"].y) if blob.get("box") is not None else label_bottom
            if label_bottom - tol <= top <= label_bottom + max_gap:
                near.append(blob)
        if near:
            best = max(near, key=lambda blob: blob["area"])
            self.log_info(
                f"远距候选按「高置信书页({float(marker.confidence):.2f})+距离文字({dist_box.name})」"
                f"放宽白光尺寸采信：area={best['area']}px, width={best['width']}, "
                f"top={best['box'].y}, label_bottom={label_bottom:.0f}")
            return best
        return None

    def _claim_glow_blobs(self, frame, marker_box=None, y_min=None,
                          min_area_ratio=None, min_width_ratio=None, max_aspect=None):
        """枚举帧里所有满足基础条件的沙漏白光斑（按面积降序）；见 _find_claim_glow。

        y_min 非空时只统计该像素行以下的白色像素（用于把压在白光上的距离文字/星芒切掉）；
        min_area_ratio / min_width_ratio 仅在「高置信徽记 + 距离文字」放宽分支传入。
        """
        if frame is None or getattr(frame, "ndim", 0) < 3:
            return []
        height, width = frame.shape[:2]
        if width < 200 or height < 120:
            return []
        try:
            hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
            mask = cv2.inRange(
                hsv, (0, 0, CLAIM_GLOW_V_MIN), (179, CLAIM_GLOW_S_MAX, 255))
            if y_min is not None:
                mask[:max(0, min(height, int(y_min))), :] = 0
            count, _labels, stats, centroids = cv2.connectedComponentsWithStats(mask, 8)
        except Exception as exc:
            self.log_info(f"沙漏白光检测失败（忽略）: {exc}")
            return []
        area_ratio = CLAIM_GLOW_MIN_AREA_RATIO if min_area_ratio is None else min_area_ratio
        width_ratio = CLAIM_GLOW_MIN_WIDTH_RATIO if min_width_ratio is None else min_width_ratio
        min_area = max(120, int(area_ratio * width * height))
        min_width = max(24, int(width_ratio * width))
        blobs = []
        for idx in range(1, count):
            area = int(stats[idx, cv2.CC_STAT_AREA])
            bw = int(stats[idx, cv2.CC_STAT_WIDTH])
            bh = int(stats[idx, cv2.CC_STAT_HEIGHT])
            if area < min_area or bw < min_width or bh <= 0:
                continue
            aspect = bw / float(bh)
            if aspect < CLAIM_GLOW_MIN_ASPECT:
                continue
            if max_aspect is not None and aspect > max_aspect:
                continue
            cx = float(centroids[idx][0])
            cy = float(centroids[idx][1])
            if marker_box is not None:
                mcx = marker_box.x + marker_box.width / 2.0
                mb = marker_box.y + marker_box.height
                if abs(cx - mcx) > CLAIM_GLOW_UNDER_X_RATIO * width:
                    continue
                if not (mb + CLAIM_GLOW_UNDER_Y_START_RATIO * height <= cy
                        <= mb + CLAIM_GLOW_UNDER_Y_SPAN_RATIO * height):
                    continue
            else:
                if not (CLAIM_GLOW_SEARCH_X[0] * width <= cx <= CLAIM_GLOW_SEARCH_X[1] * width
                        and CLAIM_GLOW_SEARCH_Y[0] * height <= cy
                        <= CLAIM_GLOW_SEARCH_Y[1] * height):
                    continue
            blobs.append({
                "area": area, "width": bw, "height": bh,
                "cx": cx, "cy": cy,
                "box": Box(
                    int(stats[idx, cv2.CC_STAT_LEFT]), int(stats[idx, cv2.CC_STAT_TOP]),
                    bw, bh, 1.0, "claim_glow"),
            })
        blobs.sort(key=lambda blob: blob["area"], reverse=True)
        return blobs

    def _find_claim_far_glow(self, frame):
        """远距获取：没有书页徽记模板时，从白光斑里挑符合远距形状/位置约束的候选。

        2026-12-27 19:36 实机签名为 (1650,327) 157x74 area=3197 aspect=2.12 y=0.303h；
        17:48 失败帧的假白斑（白墙/白衣/天空，area 7169–20547 / aspect 1.50 或 3.54）全部不满足。
        """
        if frame is None or getattr(frame, "ndim", 0) < 3:
            return None
        height, width = frame.shape[:2]
        for glow in self._claim_glow_blobs(frame, None):
            if not (CLAIM_FAR_GLOW_AREA[0] <= glow["area"] <= CLAIM_FAR_GLOW_AREA[1]):
                continue
            if not (CLAIM_FAR_GLOW_WIDTH[0] <= glow["width"] <= CLAIM_FAR_GLOW_WIDTH[1]):
                continue
            aspect = glow["width"] / float(max(1, glow["height"]))
            if not (CLAIM_FAR_GLOW_ASPECT[0] <= aspect <= CLAIM_FAR_GLOW_ASPECT[1]):
                continue
            cy_ratio = glow["cy"] / float(height)
            if not (CLAIM_FAR_GLOW_Y[0] <= cy_ratio <= CLAIM_FAR_GLOW_Y[1]):
                continue
            return glow
        return None

    def _claim_glow_marker_anchor(self, frame, glow):
        """白斑正上方/近上方是否有一枚书页徽记模板（含低阈值差一点命中）。

        2026-12-28：纯白斑不再作为远距获取候选；必须找到模板锚点。返回命中的 marker Box 或 None。
        几何参考 19:36 实机：书页图标 (1490,286) 中心 (1509.5,299.5)、沙漏白光中心 (1650,327)，
        横向偏 +140.5px=7.3%w、纵向在白斑上方 27.5px；14:25 失败帧任务书页 (706,432) 与
        地面白条 (1552,332) 横向偏 846px=44%w、且书页在白条下方 100px，必拒。
        """
        if frame is None or getattr(frame, "ndim", 0) < 2 or glow is None:
            return None
        height, width = frame.shape[:2]
        if width <= 0 or height <= 0:
            return None
        matches = self._find_claim_marker_candidates(
            frame, threshold=CLAIM_FAR_MARKER_THRESHOLD)
        for marker in matches:
            mcx, mcy = self._box_center(marker)
            if abs(mcx - glow["cx"]) > CLAIM_FAR_ANCHOR_X_RATIO * width:
                continue
            low = glow["cy"] - CLAIM_FAR_ANCHOR_MAX_ABOVE_RATIO * height
            high = glow["cy"] + CLAIM_FAR_ANCHOR_BELOW_RATIO * height
            if not (low <= mcy <= high):
                continue
            return marker
        return None

    def _confirm_claim_far_glow(self):
        """远距白光候选须连续两帧位置/面积一致 + 两帧正上方书页模板锚点位置一致才采信。

        2026-12-28：第一帧/第二帧都要求锚点（防止主城地面受光白条把 acquired 骗成 True），
        且两帧锚点中心偏移须 ≤2% 屏宽/高（防止拉郎配到无关固定书页图标）。
        """
        first = self._find_claim_far_glow(self.frame)
        if first is None:
            return None
        anchor1 = self._claim_glow_marker_anchor(self.frame, first)
        if anchor1 is None:
            self._log_claim_far_glow_unanchored(first)
            return None
        self._safe_sleep(CLAIM_FAR_GLOW_CONFIRM_SEC)
        self._foreground_frame()
        second = self._find_claim_far_glow(self.frame)
        if second is None:
            return None
        anchor2 = self._claim_glow_marker_anchor(self.frame, second)
        if anchor2 is None:
            self._log_claim_far_glow_unanchored(second)
            return None
        height, width = self.frame.shape[:2]
        if abs(second["cx"] - first["cx"]) > width * CLAIM_FAR_GLOW_CONFIRM_POS_RATIO:
            return None
        if abs(second["cy"] - first["cy"]) > height * CLAIM_FAR_GLOW_CONFIRM_POS_RATIO:
            return None
        bigger = max(first["area"], second["area"])
        smaller = min(first["area"], second["area"])
        if smaller < bigger * (1.0 - CLAIM_FAR_GLOW_CONFIRM_AREA_RATIO):
            return None
        a1x, a1y = self._box_center(anchor1)
        a2x, a2y = self._box_center(anchor2)
        if abs(a2x - a1x) > width * CLAIM_FAR_GLOW_CONFIRM_POS_RATIO:
            return None
        if abs(a2y - a1y) > height * CLAIM_FAR_GLOW_CONFIRM_POS_RATIO:
            return None
        return second

    def _log_claim_far_glow_unanchored(self, glow):
        """远距白斑缺少正上方书页模板锚点：同一位置只记一次，便于事后排查。"""
        key = (round(glow.get("cx", 0.0)), round(glow.get("cy", 0.0)), int(glow.get("area", 0)))
        if getattr(self, "_claim_far_glow_unanchored_key", None) == key:
            return
        self._claim_far_glow_unanchored_key = key
        self.log_info(
            "远距白光候选正上方没有书页模板锚点（纯白斑不采信，继续扫描）: "
            f"pos=({glow.get('cx', 0):.0f},{glow.get('cy', 0):.0f}), area={int(glow.get('area', 0))}px")

    @staticmethod
    def _claim_acquire_x_tolerance(mcx, width):
        """获取前「白光中心-徽记中线」容差：屏心 ±6% 线性放宽到屏缘 ±11% 屏宽。

        2026-12-27 19:36 第 4 轮复盘：斜视角下沙漏贴屏幕右缘（徽记 0.786w）时，头顶徽记与地面白光
        在透视投影下水平错开 +141px，固定 ±6% 把 template+glow 全齐的真候选当背景图标拒掉；而
        glow_far 形状窗（area≤5000）兜不住 6m+ 白光 5280px+ 的配对候选。错位是命中点位置的函数：
        t=|2·mcx/w−1|（0=屏心、1=屏缘），容差线性插值 6%→11%。屏心基线与 6m/3m 实测（0.5px/23.5px）
        不变；假图标没有正下方白光走不到本规则，17:48 白桌类假斑仍被「顶距/距离文字」门拦住。
        """
        if width <= 0:
            return CLAIM_ACQUIRE_X_RATIO
        t = abs(2.0 * float(mcx) / float(width) - 1.0)
        t = min(1.0, max(0.0, t))
        return CLAIM_ACQUIRE_X_RATIO + (CLAIM_ACQUIRE_X_RATIO_EDGE - CLAIM_ACQUIRE_X_RATIO) * t

    def _claim_candidate_consistent(self, frame, marker, glow):
        """获取前校验 template+glow 候选，返回 (ok, reason, dist_m)。

        2026-12-27 17:48 复盘：非头顶近距时要求：
        - 白光中心在徽记中线容差内（屏心 ±CLAIM_ACQUIRE_X_RATIO 屏宽，贴屏缘按
          `_claim_acquire_x_tolerance` 线性放宽到 ±CLAIM_ACQUIRE_X_RATIO_EDGE；19:36 帧徽记 0.786w、
          白光偏 +141px，旧固定 6% 会误杀）；
        - 读到距离文字时：以文字底边为界（白光上沿允许贴着文字底边，容差
          CLAIM_ACQUIRE_LABEL_TOUCH_TOL_RATIO；远距时白光与徽记的屏幕间距本来就会缩到 <3% 屏高，
          19m 实机：徽记底 451、距离文字 OCR 底边 480、切齐后白光上沿 481，旧版固定 3% 屏高 / +0.5% 屏高
          两条规则都会把真沙漏拒掉）；
        - 未读到距离文字时：白光上沿低于徽记底边 ≥CLAIM_ACQUIRE_TOP_GAP_RATIO 屏高（挡住压在徽记底边上的
          白墙/白衣，6m 83px、3m 110px）。
        头顶近距（mcy <= CLAIM_OVERHEAD_Y_RATIO 屏高，距离文字消失，12-27 17:46 实机）保留旧校验：
        只要模板命中且正下方有白光即采信。6m/3m 真实夹具与 19m 实机帧均通过（tests/test_training_claim.py）。
        """
        if frame is None or getattr(frame, "ndim", 0) < 2 or marker is None or glow is None:
            return False, "缺少徽记或白光", None
        height, width = frame.shape[:2]
        if width <= 0 or height <= 0:
            return False, "帧尺寸无效", None
        mcx, mcy = self._box_center(marker)
        marker_bottom = marker.y + marker.height
        glow_box = glow.get("box")
        glow_cx = float(glow.get("cx", 0.0))
        glow_top = float(glow_box.y) if glow_box is not None else None
        if mcy <= height * CLAIM_OVERHEAD_Y_RATIO:
            return True, "overhead（近距头顶、距离文字消失，沿用正下方白光校验）", None
        x_tol_ratio = self._claim_acquire_x_tolerance(mcx, width)
        if abs(glow_cx - mcx) > width * x_tol_ratio:
            return False, (
                "白光中心偏离徽记中线 %+.0fpx（>±%.1f%% 屏宽@%.2fw）"
                % (glow_cx - mcx, x_tol_ratio * 100,
                   min(1.0, max(0.0, mcx / float(width))))), None
        dist_box, dist_m = self._read_distance_under_marker_detail(frame, marker)
        if glow_top is not None:
            if dist_box is not None:
                label_bottom = dist_box.y + dist_box.height
                if glow_top < label_bottom - height * CLAIM_ACQUIRE_LABEL_TOUCH_TOL_RATIO:
                    return False, (
                        "白光上沿高于距离文字底边（top=%.0f, label_bottom=%.0f）"
                        % (glow_top, label_bottom)), None
            elif glow_top - marker_bottom < height * CLAIM_ACQUIRE_TOP_GAP_RATIO:
                return False, (
                    "白光上沿紧贴/高于徽记底边（gap=%+.0fpx，<%.0f%% 屏高，且未读到距离文字）"
                    % (glow_top - marker_bottom, CLAIM_ACQUIRE_TOP_GAP_RATIO * 100)), None
        if dist_m is not None:
            return True, "一致（距离文字 %dm）" % dist_m, dist_m
        return True, "一致（未读到距离文字）", None

    def _find_claim_degrade_glow(self, frame):
        """整圈扫描无候选后的有界降级：只认画面中央窄区、形状更严的独立白光（不认自由距离文字）。"""
        if frame is None or getattr(frame, "ndim", 0) < 2:
            return None
        height, width = frame.shape[:2]
        if width <= 0 or height <= 0:
            return None
        glow = self._find_claim_glow(frame, marker_box=None)
        if glow is None:
            return None
        if not (CLAIM_DEGRADE_GLOW_X[0] * width <= glow["cx"] <= CLAIM_DEGRADE_GLOW_X[1] * width):
            return None
        if not (CLAIM_DEGRADE_GLOW_Y[0] * height <= glow["cy"] <= CLAIM_DEGRADE_GLOW_Y[1] * height):
            return None
        if glow["area"] < CLAIM_DEGRADE_GLOW_MIN_AREA_RATIO * width * height:
            return None
        if glow["width"] < CLAIM_DEGRADE_GLOW_MIN_WIDTH_RATIO * width:
            return None
        if glow["width"] / float(max(1, glow["height"])) > CLAIM_DEGRADE_GLOW_MAX_ASPECT:
            return None
        return glow

    def _confirm_claim_degrade_candidate(self):
        """有界降级候选须连续两帧一致（位置/面积在容差内）才采信，避免单帧亮斑误检。"""
        first = self._find_claim_degrade_glow(self.frame)
        if first is None:
            return None
        self._safe_sleep(CLAIM_DEGRADE_CONFIRM_SEC)
        self._foreground_frame()
        second = self._find_claim_degrade_glow(self.frame)
        if second is None:
            return None
        height, width = self.frame.shape[:2]
        if abs(second["cx"] - first["cx"]) > width * CLAIM_DEGRADE_CONFIRM_POS_RATIO:
            return None
        if abs(second["cy"] - first["cy"]) > height * CLAIM_DEGRADE_CONFIRM_POS_RATIO:
            return None
        bigger = max(first["area"], second["area"])
        smaller = min(first["area"], second["area"])
        if smaller < bigger * (1.0 - CLAIM_DEGRADE_CONFIRM_AREA_RATIO):
            return None
        return second

    def _log_claim_marker_ignored(self, marker, reason=None):
        """模板命中但未通过白光/一致性校验：同一位置+原因只记一次，避免转镜头时刷屏。"""
        tag = (reason or "no_glow").split("（")[0]
        key = (round(marker.x), round(marker.y), tag)
        if getattr(self, "_claim_marker_ignored_key", None) == key:
            return
        self._claim_marker_ignored_key = key
        if reason is None:
            self.log_info(
                f"书页徽记模板命中但正下方没有沙漏白光（疑似背景/任务同类图标，忽略）: {marker}")
        else:
            self.log_info(
                f"书页徽记模板候选未通过获取一致性校验（{reason}，疑似背景/任务同类图标，继续扫描）: {marker}")

    def _find_claim_marker_detail(self, frame, boxes=None):
        """返回 (box, source, dist_m)；source 为 'template' / 'distance' / None。"""
        marker = self._find_claim_marker_template(frame)
        if marker is not None:
            _, dist_m = self._find_distance_box(boxes, frame, marker_box=marker)
            return marker, "template", dist_m
        dist_box, dist_m = self._find_distance_box(boxes, frame)
        if dist_box is not None:
            return dist_box, "distance", dist_m
        return None, None, None

    def _find_claim_marker(self, frame, boxes=None):
        """找沙漏上方的「历练」徽记（模板全帧搜索）或中央区域「Nm」距离文字。"""
        marker, _, _ = self._find_claim_marker_detail(frame, boxes)
        return marker

    def _pick_blocked_probe_marker(self, markers, frame):
        """从「模板命中但正下方白光未识别」的候选里挑最靠近屏心的一枚（同距优先高置信度）。"""
        candidates = [marker for marker in markers or [] if marker is not None]
        if not candidates:
            return None
        center = None
        if frame is not None and getattr(frame, "ndim", 0) >= 2:
            width = int(frame.shape[1])
            if width > 0:
                center = width / 2.0

        def sort_key(marker):
            cx, _ = self._box_center(marker)
            distance = abs(cx - center) if center is not None else 0.0
            confidence = float(getattr(marker, "confidence", 0.0) or 0.0)
            return distance, -confidence

        return min(candidates, key=sort_key)

    def _read_claim_world_info(self, need_distance=False, acquire=False):
        """取一帧并做局部 OCR/模板识别，返回 state/box/source/dist_m/glow（glow 可能为 None）。

        2026-12-27：书页徽记模板命中必须在其正下方找到沙漏白光才采信（没有白光的同类图标
        忽略）；模板没命中/被否掉时先用白光定位（徽记移出视锥但仍面向沙漏时靠它继续逼近），
        最后才退回中央「Nm」距离文字。交互提示 OCR 始终最先判。

        acquire=True（2026-12-27 第 3 轮失败复盘）：初始获取阶段只采信「template 命中 + 正下方白光 +
        一致性校验」（含高置信+距离文字的放宽白光）或带书页锚点的远距白光；独立白光与自由距离文字
        不打断整圈扫描。获取后（acquire=False，默认）：template 未过时先看独立白光 source=glow（不被
        假书页一票否决）；只有既无 template 又无独立白光、仅存在被拒书页时才返回 acquire_invalid=True。
        acquire=True 且整圈未采信时，若存在「模板命中但正下方白光未识别」的候选，额外返回
        blocked_marker（最靠近屏心者），供调用方对准后前推 2 步试探白光是否因遮挡/过小暂时不可见。
        """
        self._foreground_frame()
        px1, py1, px2, py2 = CLAIM_PROMPT_ROI
        prompt_boxes = self.ocr(x=px1, y=py1, to_x=px2, to_y=py2, log=False) or []
        prompt = self._interaction_prompt(prompt_boxes, self._claim_prompt_text())
        if prompt is not None:
            return {"state": "claim_prompt", "box": prompt, "source": "ocr",
                    "dist_m": None, "glow": None}
        open_prompt = self._interaction_prompt(prompt_boxes, OPEN_PROMPT_TEXT)
        if open_prompt is not None:
            return {"state": "open_prompt", "box": open_prompt, "source": "ocr",
                    "dist_m": None, "glow": None}
        frame = self.frame
        markers = self._find_claim_marker_candidates(frame)
        blocked_markers = []
        for marker in markers:
            glow = self._find_claim_glow_for_marker(frame, marker)
            if glow is None:
                self._log_claim_marker_ignored(marker)
                blocked_markers.append(marker)
                continue
            ok, reason, dist_m = self._claim_candidate_consistent(frame, marker, glow)
            if not ok:
                self._log_claim_marker_ignored(marker, reason)
                continue
            if not acquire and need_distance and dist_m is None:
                dist_m = self._read_distance_under_marker(frame, marker)
            return {"state": "marker", "box": marker, "source": "template",
                    "dist_m": dist_m, "glow": glow}
        had_rejected_marker = bool(markers)
        if acquire:
            far = self._confirm_claim_far_glow()
            if far is not None:
                return {"state": "marker", "box": far["box"], "source": "glow_far",
                        "dist_m": None, "glow": far}
            result = {"state": "none", "box": None, "source": None, "dist_m": None,
                      "glow": None}
            blocked = self._pick_blocked_probe_marker(blocked_markers, frame)
            if blocked is not None:
                result["blocked_marker"] = blocked
            return result
        # 追踪阶段（acquire=False）：徽记未通过校验时不做一票否决，先看独立白光是否在场；
        # 真沙漏白光清晰可见时不应被旁边一枚假书页打断（2026-12-28 复盘 P0-2）。
        glow = self._find_claim_glow(frame, marker_box=None)
        if glow is not None:
            dist_m = None
            if need_distance:
                dx1, dy1, dx2, dy2 = CLAIM_DISTANCE_ROI
                dist_boxes = self.ocr(x=dx1, y=dy1, to_x=dx2, to_y=dy2, log=False) or []
                _, dist_m = self._find_distance_box(dist_boxes, frame)
            return {"state": "marker", "box": glow["box"], "source": "glow",
                    "dist_m": dist_m, "glow": glow}
        if had_rejected_marker:
            # 有书页模板命中但全部不像真沙漏、且无独立白光时：自由距离文字多半属于该任务书页，
            # 不再读/追距离文字，直接交调用方做有界 acquire_invalid 处理。
            return {"state": "none", "box": None, "source": None, "dist_m": None,
                    "glow": None, "acquire_invalid": True}
        dx1, dy1, dx2, dy2 = CLAIM_DISTANCE_ROI
        dist_boxes = self.ocr(x=dx1, y=dy1, to_x=dx2, to_y=dy2, log=False) or []
        dist_box, dist_m = self._find_distance_box(dist_boxes, frame)
        if dist_box is not None:
            return {"state": "marker", "box": dist_box, "source": "distance",
                    "dist_m": dist_m, "glow": None}
        return {"state": "none", "box": None, "source": None, "dist_m": None, "glow": None}

    def _read_claim_world_state(self):
        """取一帧，返回 (state, box)：claim_prompt / open_prompt / marker / none。"""
        info = self._read_claim_world_info(need_distance=False)
        return info["state"], info["box"]

    # ---------------- 副本内只读进度 ----------------

    def _reset_dungeon_progress(self):
        self._dungeon_progress = {
            "kills": None, "total": None, "max_kills": 0, "countdown": None,
        }

    def _update_dungeon_progress(self):
        """只读解析副本内「击败所有敌人：N/10」和顶部倒计时；写日志/供失败取证。"""
        progress = getattr(self, "_dungeon_progress", None)
        if progress is None:
            self._reset_dungeon_progress()
            progress = self._dungeon_progress
        try:
            boxes = self.ocr(log=False) or []
        except Exception as exc:
            self.log_info(f"读取副本进度失败（忽略）: {exc}")
            return progress
        texts = [self._box_text(box) for box in boxes]
        parsed = training_rules.parse_progress(texts)
        countdown = training_rules.parse_countdown(texts)
        if parsed:
            changed = (progress.get("kills") != parsed["kills"]
                       or progress.get("total") != parsed["total"])
            progress["kills"] = parsed["kills"]
            progress["total"] = parsed["total"]
            progress["max_kills"] = max(int(progress.get("max_kills") or 0), parsed["kills"])
            if changed:
                self.log_info(
                    f"副本进度：击败所有敌人 {parsed['kills']}/{parsed['total']}"
                    + (f"，倒计时 {countdown // 60:02d}:{countdown % 60:02d}" if countdown is not None else ""))
        if countdown is not None:
            progress["countdown"] = countdown
        return progress

    def _dungeon_progress_text(self):
        progress = getattr(self, "_dungeon_progress", None) or {}
        parts = []
        if progress.get("kills") is not None:
            parts.append(
                f"击败所有敌人 {progress.get('max_kills', progress['kills'])}/{progress['total']}")
        if progress.get("countdown") is not None:
            seconds = int(progress["countdown"])
            parts.append(f"倒计时 {seconds // 60:02d}:{seconds % 60:02d}")
        return "，".join(parts) if parts else "未读到副本进度"

    # ---------------- 找沙漏 / 转镜头 ----------------

    def _turn_camera_step(self, dx):
        settle = self._cfg_float("Claim Turn Settle Seconds", DEFAULT_CLAIM_TURN_SETTLE_SEC)
        self._ensure_foreground()
        turn = getattr(self, "turn_camera_horizontal", None)
        sent = turn(int(dx)) if callable(turn) else self.move_mouse_relative(int(dx), 0)
        if not sent:
            self._fail_with_evidence(
                f"发送相对鼠标移动失败，无法转动镜头寻找「{CLAIM_PROMPT_TEXT}」提示",
                "training_claim_turn_failed")
        self._safe_sleep(settle)

    def _compute_align_dx(self, error, width, turn_px):
        """根据水平像素偏移计算本步相对转镜头的 dx（离屏边缘标记快转，近中线比例微调）。"""
        if abs(error) >= CLAIM_EDGE_MARKER_RATIO * width:
            return turn_px if error > 0 else -turn_px
        min_dx = min(CLAIM_ALIGN_MIN_DX, turn_px)
        dx = int(max(-turn_px, min(turn_px, error * CLAIM_ALIGN_GAIN)))
        if abs(dx) < min_dx:
            dx = min_dx if error > 0 else -min_dx
        return dx

    def _jump_forward(self, walk_sec=None):
        """遇栏杆/花坛等低矮障碍时前推 + 跳跃翻越（走输入守卫，finally 确保松开 W）。"""
        duration = CLAIM_JUMP_WALK_SEC if walk_sec is None else max(0.05, float(walk_sec))
        self._ensure_foreground()
        self.send_key_down("w")
        try:
            self.send_key("space", after_sleep=0.12)
            self._safe_sleep(duration)
        finally:
            self.send_key_up("w")
        self._safe_sleep(CLAIM_JUMP_SETTLE_SEC)

    def _recover_claim_approach(self, step_sec, stalled, recoveries, allow_jump=True):
        """逼近受阻/走偏后的小幅恢复：退 2 步，停滞时交替侧移并可选跳跃翻越栏杆/花坛。

        2026-12-27：overhead（徽记已在画面上方/贴近沙漏）阶段调用时传 allow_jump=False——
        14:55 实机头顶阶段恢复时“侧移+跳跃”把角色甩到 8m 外且后续转镜头失灵，近距不再跳。
        """
        for _ in range(CLAIM_RETREAT_STEPS):
            self._step_key("s", step_sec)
        strafe_key = None
        jumped = False
        if stalled:
            strafe_key = "d" if recoveries % 2 == 1 else "a"
            for _ in range(CLAIM_STRAFE_STEPS):
                self._step_key(strafe_key, step_sec)
            if allow_jump and self._cfg_bool("Claim Unstuck Jump", True):
                self._jump_forward()
                jumped = True
        self.log_info(
            f"沙漏逼近恢复第 {recoveries} 轮：后退 {CLAIM_RETREAT_STEPS} 步"
            + (f" + 侧移 {strafe_key.upper()} {CLAIM_STRAFE_STEPS} 步" if strafe_key else "")
            + (" + 跳跃翻越脱困" if jumped else "")
            + ("（近距不跳跃）" if stalled and not allow_jump else "")
            + "，重新对准")

    def _turn_around_look_back(self, dx, turns, max_turns):
        """转身找回背面的沙漏：按 dx 逐次转镜头并读取，读到非 none 立即返回 (info, 步数)。

        返回 (None, 步数) 表示转了 half 圈仍没看到提示/徽记/白光。步数受 max_turns 约束。
        """
        limit = max(1, min(int(turns), int(max_turns)))
        for used in range(1, limit + 1):
            self._turn_camera_step(dx)
            info = self._read_claim_world_info(need_distance=False)
            if info.get("state") != "none":
                return info, used
        return None, limit

    def _locate_claim_prompt(self, run_index):
        """回到主世界后闭环定位「F 领取奖励」：局部 OCR/模板 → 对准纠偏 → 测距逼近 → 受阻恢复。"""
        prompt_text = self._claim_prompt_text()
        timeout = max(1.0, self._cfg_float("Claim Locate Timeout", DEFAULT_CLAIM_LOCATE_TIMEOUT))
        started = time.time()
        deadline = started + timeout
        turn_px = max(20, self._cfg_int("Claim Scan Turn Pixels", DEFAULT_CLAIM_SCAN_TURN_PIXELS))
        max_scan_turns = max(1, self._cfg_int("Claim Scan Max Turns", DEFAULT_CLAIM_SCAN_MAX_TURNS))
        step_sec = self._cfg_float("Approach Step Seconds", APPROACH_STEP_SEC)
        max_steps = max(1, self._cfg_int("Max Approach Steps", APPROACH_STEPS))
        max_walk_steps = max(DEFAULT_CLAIM_MAX_WALK_STEPS, max_steps * 2)

        scan_turns = 0
        align_turns = 0
        total_turns = 0
        walk_steps = 0
        total_walks = 0
        walking = False
        lost_frames = 0
        last_dist = None
        last_marker_pos = None
        prev_glow_area = None
        stall_steps = 0
        recoveries = 0
        turn_arounds = 0
        overhead = False
        last_diag = "无标记"
        last_scan_dir = 1
        acquired = False
        acquired_source = None
        last_acquire_source = None
        invalid_streak = 0
        acquire_resets = 0
        degrade_mode = False
        degrade_turns = 0
        blocked_probe_attempts = 0
        blocked_probe_align_turns = 0
        self.log_info(
            "沙漏初始获取：只采信「书页徽记模板+正下方白光」且通过一致性校验（中线±%.0f%%屏宽/"
            "有距离文字时白光以文字底边为界、无距离文字时低于徽记≥%.0f%%屏高）的候选；独立白光与"
            "自由距离文字在获取前不打断整圈扫描（最多 %d 步）；整圈无候选后才进入最多 %d 步中央窄区"
            " loose 降级"
            % (CLAIM_ACQUIRE_X_RATIO * 100, CLAIM_ACQUIRE_TOP_GAP_RATIO * 100,
               max_scan_turns, CLAIM_DEGRADE_SCAN_TURNS))

        while time.time() < deadline:
            info = self._read_claim_world_info(need_distance=walking, acquire=not acquired)
            if acquired and info.get("acquire_invalid"):
                # 连续 N 帧追踪无效才清 acquired；总重置次数有上限，且不清 scan_turns/degrade_mode/
                # degrade_turns（全局扫描预算不被循环吃掉，防 2026-12-28 复盘的清零死循环）。
                invalid_streak += 1
                if (invalid_streak >= CLAIM_INVALID_CONFIRM_FRAMES
                        and acquire_resets < CLAIM_MAX_ACQUIRE_RESETS):
                    acquire_resets += 1
                    self.log_info(
                        "沙漏追踪候选连续未通过校验，清除已获取状态并回到严格获取"
                        f"（原获取来源={acquired_source or '?'}，第 {acquire_resets}/{CLAIM_MAX_ACQUIRE_RESETS} 次）")
                    acquired = False
                    acquired_source = None
                    invalid_streak = 0
                    align_turns = 0
                    walk_steps = 0
                    stall_steps = 0
                    last_dist = None
                    last_marker_pos = None
                    prev_glow_area = None
                    walking = False
                    lost_frames = 0
                    overhead = False
                    turn_arounds = 0
                    last_diag = "无标记"
                    continue
            else:
                invalid_streak = 0
            if not acquired and info["state"] == "none":
                blocked = info.get("blocked_marker")
                if (not degrade_mode
                        and blocked is not None
                        and blocked_probe_attempts < CLAIM_BLOCKED_PROBE_MAX):
                    size = self._frame_size()
                    if size is not None:
                        width, height = size
                        marker_cx, marker_cy = self._box_center(blocked)
                        error = marker_cx - width / 2.0
                        marker_overhead = marker_cy <= height * CLAIM_OVERHEAD_Y_RATIO
                        tol = width * (
                            CLAIM_OVERHEAD_ALIGN_TOL_RATIO if marker_overhead
                            else CLAIM_ALIGN_TOLERANCE_RATIO)
                        if abs(error) > tol:
                            if blocked_probe_align_turns < CLAIM_BLOCKED_PROBE_ALIGN_MAX:
                                dx = self._compute_align_dx(error, width, turn_px)
                                self._turn_camera_step(dx)
                                blocked_probe_align_turns += 1
                                total_turns += 1
                                last_scan_dir = 1 if error >= 0 else -1
                                continue
                            # 对准上限仍偏：消耗一次试探额度并回到正常扫描，避免原地死转
                            blocked_probe_align_turns = 0
                            blocked_probe_attempts += 1
                            self.log_info(
                                "书页徽记多次对准后仍偏离屏心（%.0fpx），放弃本次试探并继续扫描：%s"
                                % (error, blocked))
                        else:
                            blocked_probe_align_turns = 0
                            blocked_probe_attempts += 1
                            self.log_info(
                                "书页徽记已对准但正下方白光未识别（疑似角色虚化遮挡/过小）："
                                f"前推 {CLAIM_BLOCKED_PROBE_STEPS} 步试探"
                                f"（第 {blocked_probe_attempts}/{CLAIM_BLOCKED_PROBE_MAX} 次），"
                                f"err={error:+.0f}px")
                            for _ in range(CLAIM_BLOCKED_PROBE_STEPS):
                                self._step_key("w", step_sec)
                                total_walks += 1
                            continue
                if not degrade_mode and scan_turns >= max_scan_turns:
                    degrade_mode = True
                    self.log_info(
                        f"整圈扫描 {scan_turns} 步未获取到「书页徽记模板+正下方白光」候选，进入有界降级："
                        f"最多再转 {CLAIM_DEGRADE_SCAN_TURNS} 步，只放宽到画面中央窄区"
                        f"（x {CLAIM_DEGRADE_GLOW_X[0]:.2f}-{CLAIM_DEGRADE_GLOW_X[1]:.2f}, "
                        f"y {CLAIM_DEGRADE_GLOW_Y[0]:.2f}-{CLAIM_DEGRADE_GLOW_Y[1]:.2f}）内面积/宽度/"
                        "长宽比更严且连续两帧一致的白斑；仍不采信自由距离文字、不点击")
                if not degrade_mode:
                    dx = last_scan_dir * turn_px
                    self._turn_camera_step(dx)
                    scan_turns += 1
                    total_turns += 1
                    if scan_turns == 1 or scan_turns % 6 == 0:
                        self.log_info(
                            f"沙漏扫描({scan_turns}/{max_scan_turns}): dx={dx}, "
                            f"耗时 {time.time() - started:.1f}s")
                    continue
                glow = self._confirm_claim_degrade_candidate()
                if glow is None:
                    if degrade_turns >= CLAIM_DEGRADE_SCAN_TURNS:
                        self.log_info(
                            f"沙漏有界降级扫描 {degrade_turns} 步后仍无候选，停止扫描"
                            "（初始获取只认 template+正下方白光+一致性）")
                        break
                    dx = last_scan_dir * turn_px
                    self._turn_camera_step(dx)
                    degrade_turns += 1
                    total_turns += 1
                    if degrade_turns == 1 or degrade_turns % 4 == 0:
                        self.log_info(
                            f"沙漏降级扫描({degrade_turns}/{CLAIM_DEGRADE_SCAN_TURNS}): dx={dx}, "
                            f"耗时 {time.time() - started:.1f}s")
                    continue
                info = {"state": "marker", "box": glow["box"], "source": "glow_degrade",
                        "dist_m": None, "glow": glow}
                self.log_info(
                    f"有界降级命中画面中央 loose 白斑（连续两帧一致，glow={int(glow['area'])}px），"
                    "按沙漏候选进入对准/逼近")
            state = info["state"]
            box = info["box"]
            source = info["source"]
            dist_m = info["dist_m"]
            glow = info.get("glow")
            glow_area = int(glow["area"]) if glow else None

            if state == "claim_prompt":
                self.log_info(
                    f"识别到「{prompt_text}」交互提示（转向 {total_turns} 步，行走 {total_walks} 步，"
                    f"耗时 {time.time() - started:.1f}s）: {box}")
                return box
            if state == "open_prompt":
                self._fail_with_evidence(
                    f"第 {run_index} 轮回到主世界后，沙漏处只识别到「{OPEN_PROMPT_TEXT}」而不是"
                    f"「{prompt_text}」（最后读到的副本进度：{self._dungeon_progress_text()}）；"
                    "本轮未通关/不可领奖，未发送领奖输入",
                    "training_claim_not_cleared")
            if state == "marker":
                if not acquired:
                    acquired = True
                    acquired_source = source
                    last_acquire_source = source
                    acquired_steps = scan_turns
                    scan_turns = 0
                    self.log_info(
                        f"沙漏候选获取（source={source}, 初始扫描 {acquired_steps} 步, "
                        f"glow={glow_area if glow_area is not None else '?'}px, "
                        f"dist={dist_m if dist_m is not None else '?'}m）："
                        "之后才允许用徽记/白光/距离文字继续对准与逼近")
                lost_frames = 0
                size = self._frame_size()
                error = None
                if size is not None:
                    width, height = size
                    marker_cx, marker_cy = self._box_center(box)
                    error = marker_cx - width / 2.0
                    last_scan_dir = 1 if error >= 0 else -1
                    # 沙漏较高：贴近时书页徽记升到画面上方/头顶，此处只放宽横向容差少转镜头；
                    # 是否够近改看白光面积，不再把 overhead 当「已到脚下」盲推（12-27 实机）。
                    overhead = marker_cy <= height * CLAIM_OVERHEAD_Y_RATIO
                    tol = width * (
                        CLAIM_OVERHEAD_ALIGN_TOL_RATIO if overhead
                        else CLAIM_ALIGN_TOLERANCE_RATIO)
                    last_diag = (
                        f"src={source}, pos=({marker_cx:.0f},{marker_cy:.0f}), "
                        f"err={error:+.0f}px, dist={dist_m if dist_m is not None else '?'}m, "
                        f"glow={glow_area if glow_area is not None else '?'}px, "
                        f"recoveries={recoveries}"
                        + (", overhead" if overhead else "")
                    )
                    if abs(error) > tol:
                        if align_turns >= CLAIM_ALIGN_MAX_TURNS:
                            if recoveries >= CLAIM_MAX_RECOVERY_CYCLES:
                                self.log_info(f"沙漏对准耗尽且无恢复额度：{last_diag}")
                                break
                            recoveries += 1
                            self._recover_claim_approach(
                                step_sec, stalled=False, recoveries=recoveries)
                            align_turns = 0
                            walk_steps = 0
                            stall_steps = 0
                            last_dist = None
                            last_marker_pos = None
                            prev_glow_area = None
                            walking = False
                            overhead = False
                            continue
                        dx = self._compute_align_dx(error, width, turn_px)
                        self._turn_camera_step(dx)
                        align_turns += 1
                        total_turns += 1
                        if align_turns == 1 or align_turns % 3 == 0:
                            self.log_info(
                                f"沙漏对准({align_turns}/{CLAIM_ALIGN_MAX_TURNS}): "
                                f"{last_diag}, dx={dx}")
                        continue
                else:
                    last_diag = (
                        f"src={source}, dist={dist_m if dist_m is not None else '?'}m, "
                        f"recoveries={recoveries}"
                    )

                # 已对准：距离文字 > 白光面积 > 标记像素位移，任一在增长都算在靠近
                if dist_m is not None:
                    if last_dist is not None:
                        if dist_m < last_dist:
                            stall_steps = 0
                            align_turns = 0
                            last_dist = dist_m
                            last_marker_pos = None
                        else:
                            stall_steps += 1
                    else:
                        last_dist = dist_m
                elif glow_area is not None:
                    if walking and prev_glow_area is not None:
                        if glow_area > prev_glow_area * (1.0 + CLAIM_GLOW_GROWTH_RATIO):
                            stall_steps = 0
                            align_turns = 0
                        else:
                            stall_steps += 1
                    last_marker_pos = None
                elif walking and size is not None:
                    w_px, h_px = size
                    cur_pos = self._box_center(box)
                    if last_marker_pos is not None:
                        if (abs(cur_pos[0] - last_marker_pos[0]) < w_px * CLAIM_POS_STALL_DX_RATIO
                                and abs(cur_pos[1] - last_marker_pos[1]) < h_px * CLAIM_POS_STALL_DY_RATIO):
                            stall_steps += 1
                        else:
                            stall_steps = 0
                    last_marker_pos = cur_pos
                if glow_area is not None:
                    prev_glow_area = glow_area

                stalled = stall_steps >= CLAIM_STALL_STEPS
                if stalled or walk_steps >= max_walk_steps:
                    if recoveries >= CLAIM_MAX_RECOVERY_CYCLES:
                        self.log_info(
                            f"沙漏逼近停止（stalled={stalled}, walk_steps={walk_steps}）：{last_diag}")
                        break
                    recoveries += 1
                    # 近距(徽记已在画面上方)恢复不跳跃：12-27 14:55 实机跳跃把角色甩到 8m 外
                    self._recover_claim_approach(
                        step_sec, stalled=stalled, recoveries=recoveries,
                        allow_jump=not overhead)
                    align_turns = 0
                    walk_steps = 0
                    stall_steps = 0
                    last_dist = None
                    last_marker_pos = None
                    prev_glow_area = None
                    walking = False
                    overhead = False
                    continue

                prev_dist = dist_m
                self._step_key("w", step_sec)
                walk_steps += 1
                total_walks += 1
                walking = True
                if total_walks == 1 or total_walks % 4 == 0 or (
                    prev_dist is not None and last_dist == prev_dist and stall_steps > 0
                ):
                    self.log_info(
                        f"沙漏逼近 W #{total_walks}（本轮 {walk_steps}/{max_walk_steps}，"
                        f"停滞 {stall_steps}/{CLAIM_STALL_STEPS}）：{last_diag}")
                continue

            # state == "none"：交互提示、有效徽记、白光都没有（白光只在面向沙漏时可见）
            if walking and lost_frames == 0:
                # 刚靠近时标记可能短暂超出视锥或贴脸，先等一帧确认提示是否弹出
                lost_frames += 1
                self._safe_sleep(CLAIM_LOST_SETTLE_SEC)
                continue
            if walking and turn_arounds < CLAIM_MAX_TURN_AROUNDS:
                # 走路中白光+徽记一起消失 = 走过沙漏/沙漏在背后：转身半圈找回，不再盲推或跳跃
                turn_arounds += 1
                half_turns = max(1, max_scan_turns // 2)
                self.log_info(
                    f"沙漏白光/徽记从视野消失（疑似已走过、在背后）：转身 {half_turns} 步找回")
                found, used = self._turn_around_look_back(
                    last_scan_dir * turn_px, half_turns, max_scan_turns)
                total_turns += used
                walking = False
                overhead = False
                lost_frames = 0
                align_turns = 0
                walk_steps = 0
                stall_steps = 0
                last_dist = None
                last_marker_pos = None
                prev_glow_area = None
                if found is not None:
                    self.log_info(
                        f"转身 {used} 步后找回沙漏（state={found.get('state')}, "
                        f"source={found.get('source')}）")
                continue

            walking = False
            overhead = False
            lost_frames = 0
            prev_glow_area = None
            if degrade_mode:
                # 已进入过有界降级后，任何中途 acquire 失效/丢失都继续消耗降级步数，保证有界退出
                if degrade_turns >= CLAIM_DEGRADE_SCAN_TURNS:
                    self.log_info(
                        f"沙漏有界降级扫描 {degrade_turns} 步后仍无候选，停止扫描")
                    break
                dx = last_scan_dir * turn_px
                self._turn_camera_step(dx)
                degrade_turns += 1
                total_turns += 1
                continue
            if scan_turns >= max_scan_turns:
                # 让下一轮 while 顶部进入 degrade_mode（与上方 not acquired 分支一致）
                continue
            dx = last_scan_dir * turn_px
            self._turn_camera_step(dx)
            scan_turns += 1
            total_turns += 1
            if scan_turns == 1 or scan_turns % 6 == 0:
                self.log_info(
                    f"沙漏扫描({scan_turns}/{max_scan_turns}): dx={dx}, "
                    f"耗时 {time.time() - started:.1f}s")

        self._fail_with_evidence(
            f"第 {run_index} 轮回到主世界后，原地转向 {total_turns} 步、行走 {total_walks} 步仍未识别到"
            f"「{prompt_text}」交互提示（初始获取只认「书页徽记模板+正下方白光」一致候选或带书页锚点的"
            f"远距白光；本次实际获取来源：{last_acquire_source or '未获取'}；整圈 "
            f"{max_scan_turns} 步 + 有界降级 {degrade_turns} 步；追踪失效重置 {acquire_resets} 次；"
            f"最后定位：{last_diag}；"
            f"最后读到的副本进度：{self._dungeon_progress_text()}）；"
            "未发送领奖输入",
            "training_claim_prompt_not_found")

    # ---------------- 弹窗解析 / 选档 ----------------

    def _parse_claim_dialog(self, boxes):
        """解析领奖弹窗；提示/按钮/选项/精力任一读不清返回 None。

        普通副本要求两档选项（x1/x2）；重案回顾周本只有单档 x1（消耗 60，PLANNED：
        参考实现 bill() 注释与单档页面），因此周本允许且只允许 1 个 x1 选项。
        """
        boxes = list(boxes or [])
        if not boxes:
            return None
        hints = self._claim_dialog_hints()
        prompt_text = self._claim_prompt_text()
        giveup_text = self._claim_giveup_text()
        ledger = getattr(self, "_training_ledger", None)
        if isinstance(ledger, dict) and "weekly" in ledger:
            weekly = bool(ledger.get("weekly"))
        elif callable(getattr(self, "_training_is_weekly", None)):
            weekly = bool(self._training_is_weekly())
        else:
            weekly = training_dungeons.is_weekly(
                training_plan.config_category(getattr(self, "config", None)))
        texts = [self._box_text(box) for box in boxes]
        if not all(any(fragment in text for text in texts) for fragment in hints):
            return None
        giveup_pattern = self._text_pattern(giveup_text)
        giveups = [box for box in boxes if giveup_pattern.match(self._box_text(box))]
        if not giveups:
            return None
        hint_bottom = max(
            box.y + box.height for box in boxes
            if any(fragment in self._box_text(box) for fragment in hints))
        confirm_pattern = self._text_pattern(prompt_text)
        confirms = [
            box for box in boxes
            if confirm_pattern.match(self._box_text(box)) and box.y > hint_bottom
        ]
        if not confirms:
            return None
        confirm = max(confirms, key=lambda box: box.y + box.height)
        options = []
        for box in boxes:
            parsed = training_rules.parse_option(self._box_text(box))
            if parsed:
                options.append({"multiplier": parsed[0], "cost": parsed[1], "box": box})
        options.sort(key=lambda item: (item["box"].y, item["box"].x))
        if weekly:
            if len(options) != 1 or options[0]["multiplier"] != 1:
                return None
        elif len(options) < 2:
            return None
        size = self._frame_size()
        if size is None:
            return None
        width, height = size
        stamina_texts = []
        for box in boxes:
            cx, cy = self._box_center(box)
            if cx >= 0.75 * width and cy <= 0.15 * height:
                stamina_texts.append(self._box_text(box))
        stamina = training_rules.parse_stamina(stamina_texts)
        if stamina is None:
            return None
        scores = training_rules.option_highlight_scores(
            self.frame, [item["box"] for item in options])
        for item, score in zip(options, scores):
            item["highlight"] = score
        return {
            "confirm_box": confirm,
            "giveup_box": max(giveups, key=lambda box: box.y),
            "options": options,
            "stamina": stamina,
            "selected": training_rules.selected_option(scores),
        }

    def _wait_claim_dialog(self, timeout=None):
        deadline = time.time() + (self._ui_timeout() if timeout is None else timeout)
        while True:
            self._foreground_frame()
            boxes = self.ocr(log=False) or []
            view = self._parse_claim_dialog(boxes)
            if view is not None:
                return view
            if time.time() >= deadline:
                return None
            self._safe_sleep(CLAIM_POLL_SEC)

    def _press_claim_prompt(self, prompt_box):
        prompt_text = self._claim_prompt_text()
        hints = self._claim_dialog_hints()
        giveup_text = self._claim_giveup_text()
        self._ensure_foreground()
        self.log_info(f"按 F 交互「{prompt_text}」: {prompt_box}")
        self.send_key("f", after_sleep=1.5)
        view = self._wait_claim_dialog()
        if view is None:
            self._fail_with_evidence(
                f"按 F 后未识别到完整「{prompt_text}」弹窗（需同时识别到"
                f"「{'」「'.join(hints)}」、领奖选项、"
                f"「{giveup_text}」与底部「{prompt_text}」、右上角精力）",
                "training_claim_dialog_failed")
        scores = [round(item["highlight"], 3) for item in view["options"]]
        self.log_info(
            f"已打开「{prompt_text}」弹窗：精力 {view['stamina'][0]}/{view['stamina'][1]}，"
            f"选项={[(o['multiplier'], o['cost']) for o in view['options']]}，"
            f"蓝底占比={scores}，当前选中下标={view['selected']}")
        return view

    def _select_claim_option(self, view, multiplier=None):
        if multiplier is None:
            multiplier = self._claim_multiplier()
        desired_index = next(
            (index for index, item in enumerate(view["options"])
             if item["multiplier"] == multiplier), None)
        if desired_index is None:
            self._fail_with_evidence(
                f"领奖弹窗未出现目标档位 x{multiplier}（现有选项: "
                f"{[(o['multiplier'], o['cost']) for o in view['options']]}），未点击领取",
                "training_claim_option_missing")
        if view["selected"] == desired_index:
            return view
        if len(view["options"]) == 1 and desired_index == 0 and multiplier == 1:
            # 周本只有单档 x1，蓝底选中态可能偏暗（参考实现 bill() 注释）；单档无需切换。
            self.log_info("领奖弹窗只有单档 x1（周本），无需切换选中态")
            return view
        if view["selected"] < 0:
            self._fail_with_evidence(
                f"无法判定领奖弹窗当前选中档位（蓝底占比="
                f"{[round(o['highlight'], 3) for o in view['options']]}），为避免误扣精力未点击领取；"
                f"目标 x{multiplier}",
                "training_claim_option_unknown")
        option = view["options"][desired_index]
        self.log_info(
            f"当前选中 x{view['options'][view['selected']]['multiplier']}，改点目标档位 "
            f"x{multiplier}（消耗 x{option['cost']}）: {option['box']}")
        self._ensure_foreground()
        self.click(option["box"], after_sleep=1.0)
        # 点选档位本身不扣精力，但改选结果必须复核；复核失败绝不再点「领取奖励」
        self._foreground_frame()
        new_view = self._parse_claim_dialog(self.ocr(log=False) or [])
        if new_view is None or new_view["selected"] != desired_index:
            selected = None if new_view is None else new_view["selected"]
            scores = None if new_view is None else [round(o["highlight"], 3) for o in new_view["options"]]
            self._fail_with_evidence(
                f"点击档位 x{multiplier} 后选中态仍未确认（蓝底占比={scores}，selected={selected}），"
                "未点击领取",
                "training_claim_option_verify_failed")
        self.log_info(f"已改选目标档位 x{multiplier}（消耗 x{option['cost']}）并复核")
        return new_view

    def _confirm_claim_dialog(self, view, ledger=None):
        """领奖前核对场景精力/预算/预留/倍率/场次；任一不满足都失败取证、不点领取。"""
        ledger = ledger or self._init_training_ledger()
        prompt_text = self._claim_prompt_text()
        success_text = self._training_success_text()
        if ledger.get("weekly_trial"):
            self._fail_with_evidence(
                "重案回顾本周奖励次数已满（无奖励试炼），不领奖",
                "training_claim_weekly_trial")
        current, maximum = view["stamina"]
        max_rounds = ledger.get("max_rounds")
        if max_rounds is not None and ledger.get("rounds_claimed", 0) >= max_rounds:
            self._fail_with_evidence(
                "已达到本轮计划场次上限（%d 场），不再领奖" % max_rounds,
                "training_claim_rounds_exhausted")
        expected = ledger.get("expected_stamina")
        if expected is not None:
            ok, reason = training_plan.verify_scene_stamina(
                expected, current, tolerance=ledger.get("tolerance", 0))
            if not ok:
                self._fail_with_evidence(
                    "领奖前精力核对失败：%s（期望 %d，弹窗读数 %d/%d）"
                    % (reason, expected, current, maximum),
                    "training_claim_stamina_mismatch")
        if ledger.get("weekly"):
            quota = ledger.get("weekly_quota")
            if quota is None:
                self._fail_with_evidence(
                    "重案回顾未读到本周剩余奖励次数，不领奖",
                    "training_claim_weekly_quota_unknown")
            if quota <= 0:
                self._fail_with_evidence(
                    "重案回顾本周奖励次数已用完，不领奖",
                    "training_claim_weekly_quota_exhausted")
        remaining_budget = None
        if ledger.get("budget_cap") is not None:
            remaining_budget = max(0, ledger["budget_cap"] - ledger.get("spent", 0))
        multiplier, planned_cost, code, reason = training_plan.choose_claim_multiplier(
            ledger["mode"], unit=ledger["unit"], stamina=current,
            remaining_budget=remaining_budget, reserve=ledger.get("reserve", 0),
            weekly=ledger.get("weekly", False))
        if multiplier == 0:
            shot = {
                "insufficient_stamina": "training_claim_insufficient_stamina",
                "reserve_protected": "training_claim_reserve_protected",
                "budget_exhausted": "training_claim_budget_stopped",
                "weekly_double_unsupported": "training_claim_weekly_double_unsupported",
            }.get(code, "training_claim_plan_stopped")
            self._fail_with_evidence(
                "领奖判定停止（%s）：%s；未点击「%s」" % (code, reason, prompt_text), shot)
        view = self._select_claim_option(view, multiplier=multiplier)
        option = next(item for item in view["options"] if item["multiplier"] == multiplier)
        cost = int(option["cost"])
        if cost != planned_cost:
            self._fail_with_evidence(
                "领奖弹窗档位 x%d 消耗 x%d 与计划消耗 x%d 不一致，未点击「%s」"
                % (multiplier, cost, planned_cost, prompt_text),
                "training_claim_option_cost_mismatch")
        current, maximum = view["stamina"]
        if current < cost:
            self._fail_with_evidence(
                f"领奖弹窗精力不足（{current}/{maximum} < 消耗 x{cost}），未点击「{prompt_text}」",
                "training_claim_insufficient_stamina")
        button = view["confirm_box"]
        self._ensure_foreground()
        self.log_info(
            f"点击「{prompt_text}」确认领奖（x{multiplier}，消耗 x{cost} 精力，"
            f"当前精力 {current}/{maximum}）: {button}")
        single_cost = next(
            (int(item["cost"]) for item in view["options"] if int(item["multiplier"]) == 1), None)
        if multiplier == 2 and single_cost is not None:
            # 2026-12-29 实机 x2：结算页「消耗」仍显示基础档 30（游戏文案），但「获得」区出现
            # 「双倍」角标、场景精力实扣 60；x2 回执接受这两种证据（见 training_rules）。
            expected_effect = (
                f"点击后出现「{success_text}」结算页且「消耗：{cost}」"
                f"（或显示基础档「消耗：{single_cost}」且「获得」区出现「双倍」角标）"
                f"（领奖前精力 {current}/{maximum}）")
        else:
            expected_effect = (
                f"点击后出现「{success_text}」结算页且「消耗：{cost}」"
                f"（领奖前精力 {current}/{maximum}）")
        token = self._begin_claim(
            module_id="stamina",
            action_id="claim_training_reward",
            expected_page=prompt_text,
            target_key=f"{self._box_text(button)}@{round(button.x)},{round(button.y)}",
            expected_effect=expected_effect,
        )
        try:
            self.click(button, after_sleep=1.5)
        except Exception as exc:
            self._mark_claim_uncertain(token, f"点击「{prompt_text}」过程中抛出异常: {exc}")
            raise
        return token, multiplier, cost, (current, maximum)

    # ---------------- 回执核验 / 退出历练 ----------------

    def _wait_training_success(self, token, cost, stamina, run_index, base_cost=None):
        prompt_text = self._claim_prompt_text()
        success_text = self._training_success_text()
        exit_text = self._exit_training_text()
        deadline = time.time() + max(1, self._ui_timeout())
        success = False
        result_cost = None
        double_badges = 0
        while True:
            self._foreground_frame()
            texts = [self._box_text(box) for box in (self.ocr(log=False) or [])]
            if training_rules.is_training_success_page(texts, success_text, exit_text):
                success = True
                result_cost = training_rules.parse_cost(texts)
                if result_cost is not None:
                    double_badges = training_rules.count_double_badges(texts)
                    break
            if time.time() >= deadline:
                break
            self._safe_sleep(CLAIM_POLL_SEC)
        ok, reason = training_rules.verify_claim_receipt(
            success, result_cost, cost, stamina,
            double_badges=double_badges, base_cost=base_cost)
        if not ok:
            self._mark_claim_uncertain(
                token,
                f"第 {run_index} 轮领奖回执核验失败：{reason}"
                f"（选择消耗 x{cost}，领奖前精力 {stamina[0]}/{stamina[1]}）")
            self._fail_with_evidence(
                f"第 {run_index} 轮点击「{prompt_text}」后回执未通过：{reason}；"
                "已保留待核验记录，不重复点击领取",
                "training_claim_unverified")
        if result_cost == cost:
            evidence = (
                f"出现「{success_text}」结算页且识别到「消耗：{result_cost}」"
                f"=所选 x{cost}；领奖前精力 {stamina[0]}/{stamina[1]}")
        else:
            # 2026-12-29 实机 x2：结算页「消耗」显示基础档 30（游戏文案），以获得区「双倍」角标佐证
            evidence = (
                f"出现「{success_text}」结算页且识别到「消耗：{result_cost}」"
                f"（x2 结算页显示基础档消耗，所选档位 x{cost}）+「双倍」角标 {double_badges} 个；"
                f"领奖前精力 {stamina[0]}/{stamina[1]}")
        self._confirm_claim(token, evidence)
        self.log_info(f"第 {run_index} 轮领奖成功并核验：{evidence}")
        return int(cost)

    def _exit_training_success(self, run_index):
        success_text = self._training_success_text()
        exit_text = self._exit_training_text()
        repeat_text = self._repeat_training_text()
        self._foreground_frame()
        boxes = self._find_boxes(exit_text)
        if not boxes:
            self._fail_with_evidence(
                f"第 {run_index} 轮「{success_text}」结算页未识别到「{exit_text}」按钮；"
                f"不点未取证的「{repeat_text}」",
                "training_claim_exit_missing")
        button = max(boxes, key=lambda box: box.y)
        self._ensure_foreground()
        self.log_info(f"点击「{exit_text}」返回主世界: {button}")
        self.click(button, after_sleep=1.5)
        timeout = max(1, self._cfg_int("Claim Exit Timeout", DEFAULT_CLAIM_EXIT_TIMEOUT))
        if not self._wait_main_world(timeout):
            self._fail_with_evidence(
                f"第 {run_index} 轮点击「{exit_text}」后 {timeout}s 内未确认回到主世界",
                "training_claim_exit_failed")
        self.log_info(f"第 {run_index} 轮已退出历练并确认回到主世界")

    def _repeat_training_success(self, run_index):
        """结算页点「再来一次」直接续战（PLANNED：消耗/语义未在本工程实机取证，默认关闭）。"""
        success_text = self._training_success_text()
        repeat_text = self._repeat_training_text()
        self._foreground_frame()
        boxes = self._find_boxes(repeat_text)
        if not boxes:
            self._fail_with_evidence(
                f"第 {run_index} 轮「{success_text}」结算页未识别到「{repeat_text}」按钮，未续战",
                "training_claim_repeat_missing")
        button = max(boxes, key=lambda box: box.y)
        self._ensure_foreground()
        self.log_info("点击「%s」直接续战（PLANNED）: %s" % (repeat_text, button))
        self.click(button, after_sleep=1.5)
        wait_combat = getattr(self, "_wait_combat_started", None)
        started = bool(wait_combat()) if callable(wait_combat) else False
        if not started:
            self._fail_with_evidence(
                "第 %d 轮点击「%s」后未识别到副本内 HUD（PLANNED，需实机取证）"
                % (run_index, repeat_text),
                "training_claim_repeat_failed")
        self.log_info("第 %d 轮已通过「%s」进入下一场战斗" % (run_index, repeat_text))

    # ---------------- 主入口 ----------------

    def _claim_training_reward(self, run_index, repeat=False):
        """通关回主世界后领奖并退出/续战，返回本次领奖记录 dict；任何不确认都如实失败。

        repeat=True 时领奖成功页点「再来一次」直接续战（增强流程按计划启用；默认 False 走旧链路）。
        """
        ledger = self._init_training_ledger()
        prompt_box = self._locate_claim_prompt(run_index)
        view = self._press_claim_prompt(prompt_box)
        single_cost = next(
            (int(item["cost"]) for item in view["options"] if int(item["multiplier"]) == 1), None)
        token, multiplier, cost, stamina = self._confirm_claim_dialog(view, ledger=ledger)
        result_cost = self._wait_training_success(
            token, cost, stamina, run_index, base_cost=single_cost)
        # 领奖成功并核验后才记账；ActionJournal 已 confirm，预算/场次/下一场预期余额随之更新。
        ledger["spent"] = int(ledger.get("spent", 0)) + int(result_cost)
        ledger["rounds_claimed"] = int(ledger.get("rounds_claimed", 0)) + 1
        ledger["expected_stamina"] = int(stamina[0]) - int(result_cost)
        if ledger.get("weekly") and ledger.get("weekly_quota") is not None:
            ledger["weekly_quota"] = max(0, int(ledger["weekly_quota"]) - 1)
        if repeat:
            self._repeat_training_success(run_index)
        else:
            self._exit_training_success(run_index)
        return {
            "run": run_index,
            "multiplier": multiplier,
            "cost": result_cost,
            "stamina_before": stamina[0],
            "stamina_max": stamina[1],
        }
