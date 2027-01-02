"""实机界面识别回归（启动器主页 / 标题页 / 主世界 HUD / ESC 菜单 / 待办事项 / 历练）。

- ok_templates/launcher_home.png：2026-12-15 实机启动器主页（1278x715，底部 53px 是任务栏）
- ok_templates/title_screen.png：2026-12-15 实机标题页（1919x1079）
- ok_templates/main_world.png：2026-12-15 实机主世界（1919x1079，左下角 UID/延迟已涂黑脱敏）
- ok_templates/esc_menu.png：2026-12-15 实机 ESC 菜单（1919x1079，左上头像/昵称、左下 UID/延迟已涂黑）
- ok_templates/daily_todo.png：2026-12-15 实机待办事项（1919x1079，左下 UID/延迟已涂黑）
- ok_templates/daily_training.png：2026-12-15 实机待办事项-历练页签（1919x1079，左下 UID/延迟已涂黑）
- ok_templates/daily_training_potential.png：2026-12-15 实机历练-潜质探索（同上已涂黑）
- ok_templates/daily_training_technique.png：2026-12-15 实机历练-手法积累（同上已涂黑）
- ok_templates/daily_training_core.png：2026-12-15 实机历练-重案回顾（同上已涂黑）
- ok_templates/daily_training_map.png：2026-12-15 实机副本详情地图页（历练点「前往」后自动切到地图并设好
  传送点，右侧显示所选关卡详情、「消耗精力」「快速移动」；同上已涂黑）
- ok_templates/title_screen_idle.png：2026-12-16 实机 1.0.0.28 标题页待唤醒态（1920x1080）：
  右侧菜单（公告/设置/登出/修复/退出）可见，但还没有 CLICK TO START
- ok_templates/update_restart_dialog.png：2026-12-16 实机 1.0.0.28 首次热更完成弹窗
  「提示 / 更新已完成，请重新启动游戏 / 确认」（1920x1080）
- ok_templates/daily_training_goal.png：2026-12-16 实机待办事项 → 点「历练」页签后的落点（1920x1080）
- ok_templates/daily_training_open_prompt.png：2026-12-16 实机快速移动回传送点、走到沙漏边缘的「F 开启历练」（1920x1080）
- ok_templates/daily_training_dialog.png：2026-12-16 实机按 F 弹出的「实战锻炼」详情页（1920x1080）
- ok_templates/daily_training_combat.png：2026-12-16 实机点「进入历练」后的副本内 HUD（1920x1080）
- ok_templates/combat_hud.png：2026-12-16 公测视频取证战斗 HUD（1920x1080，右上水印/左下 UID 已涂黑），
  模板特征 `combat_player_hp_bar` / `combat_player_hp_diamonds` / `combat_skill_e` /
  `combat_ultimate_q` 的源图（也是入战正样本）
- ok_templates/daily_mail.png：2026-12-17 实机邮箱页（1919x1079，左下 UID/延迟已涂黑）
- ok_templates/daily_mail_gray.png：2026-12-30 实机邮箱页失败取证截图（1920x1080，附件已领带绿色对勾、
  「领取全部」灰置不可用；左下 UID 区带隐私遮挡标注「UID 已隐藏」，左上昵称已涂黑）
- ok_templates/esc_menu_mail.png：2026-12-17 另一份实机 ESC 菜单（1919x1079，头像/昵称与
  UID/延迟已涂黑），与 esc_menu.png 一起交叉验证右上信封图标的比例位置
- ok_templates/combat_hud_full_ammo.png：2026-12-17 实机战斗 HUD 满弹药帧（1919x1079，主角（女侦探）
  六格弹药全亮；左下 UID/延迟已涂黑），模板特征 `combat_player_ammo_full` 的源图（也是入战正样本）
- ok_templates/combat_hud_energy_full.png：2026-12-17 实机战斗 HUD 满能量条帧（1917x1079，主角（女侦探）
  能量条全亮且 E 上方出现 HOLD、2/6 弹药；左下 UID/延迟已涂黑），模板特征 `combat_player_energy_full`
  的源图（也是入战正样本）
- ok_templates/combat_hud_energy_partial.png：2026-12-17 实机战斗 HUD 半能量条帧（1915x1079，能量条约 40%、
  4/6 弹药；左下 UID/延迟已涂黑）：`combat_player_energy_full` 与 `combat_player_ammo_full` 的负样本
- ok_templates/combat_out_of_combat.jpg：脱战对照帧（1920x1080，只剩左下 4 人轮盘）
- ok_templates/combat_party_exhausted.png：2026-12-19 实机战斗截图（1919x1079，左下 UID/延迟已涂黑）：
  1 号侦探 / 4 号考狄莱头像灰暗 + 右侧红色竖弧（力竭），2 号劳伦为当前位（无角标），
  3 号阿芙正常；顶部提示「角色已经力竭，无法继续战斗」，切到力竭角色会被拒绝
- ok_templates/party_hud_firtho.png：2026-12-20 实机 1080p 队伍轮盘（1919x1079，左下 UID/延迟已涂黑）：
  1 号侦探 / 2 号劳伦 / 3 号馨西亚二世 / 4 号法索，`char_firtho` (278,858,34,38) 与 `char_cynthia_ii` (198,962,42,40) 头像模板源图
 - ok_templates/combat_execute_prompt.png：2026-12-19 实机战斗截图（1919x1079，左下 UID/延迟已涂黑）：
   敌人可处决状态，画面中央 F 键帽 + 红/白圆环（处决提示）；模板特征 `combat_execute_prompt` 源图；
   公测视频帧 combat_flash_fire_negative_n8_10606/10515.jpg 也含同一处决提示，作为独立正样本
- ok_templates/combat_flash_*.jpg / combat_blue_ring_guide.jpg / combat_red_vfx_negative.jpg：
  红黄闪光取证帧（黄光/红光各 2 帧）、蓝光圈与红色 VFX 负样本（1920x1080）

用真实的 onnxocr / FeatureSet：开始按钮与标题页文案必须能被识别且点击点落在目标内，
主世界 HUD 特征必须全部命中，在启动器主页/标题页/ESC 菜单/待办事项/历练页上全部不命中；
历练四个分类页的关卡名/材料名只能命中本分类页（互斥矩阵，数据见 tasks/training_dungeons.py），
副本详情地图页例外：右侧标题就是所选关卡名（如「实战锻炼」），用「快速移动/消耗精力」等标记区分；
游戏内夹具里不能再 OCR 出 UID。
"""

import copy
import os
import re
import shutil
import sys
import tempfile
import time
from types import SimpleNamespace
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import cv2
import numpy as np
from ok.test.TaskTestCase import TaskTestCase

from config import config
from tasks import dispatch_rules, map_travel_rules, partner_gift_rules, training_rules
from tasks.combat.auto_combat import AutoCombatTask
from tasks.combat.base_task import COMBAT_HUD_E_KEY_FEATURE, DEFAULT_COMBAT_FEATURE_NAMES
from tasks.combat.character import CharType
from tasks.dispatch import DISPATCH_ASSIST_ENTRY_FEATURE, DispatchDailyTask
from tasks.launcher import LauncherTask
from tasks.estate import EstateDailyTask
from tasks.signin import SIGNIN_CALIBRATED_DEFAULTS, SignInFlowMixin
from tasks.mall import (
    CANCEL_TEXT, CONFIRM_TEXT, ITEM_DETAIL_TITLE_TEXT, MALL_PLUS_FEATURE,
    MallMonthlyTask, REWARD_CLOSE_HINT, REWARD_OVERLAY_TEXT, THOUGHT_EXCHANGE_TEXT,
    THOUGHT_GRAVEL_TEXT,
)
from tasks.mail import (
    CLAIM_ALL_TEXT, CLAIM_REWARD_CLOSE_HINT, CLAIM_REWARD_TEXT, MAIL_BUTTON_GRAY_MAX_RATIO,
    MAIL_BUTTON_LIT_MIN_RATIO, MAIL_BUTTON_STATE_GRAY, MAIL_BUTTON_STATE_LIT, MAIL_ICON_SIZE,
    MAIL_ICON_X, MAIL_ICON_Y, MAIL_TITLE_TEXT, REWARD_CLOSE_BLANK_X, REWARD_CLOSE_BLANK_Y,
    MailDailyTask, classify_mail_button_frame, mail_button_bright_ratio,
)
from tasks.stamina import (
    COMBAT_MARKER_TEXT,
    ENTER_DUNGEON_TEXT,
    OPEN_PROMPT_TEXT,
    TRAINING_CARD_TEXTS,
    TRAINING_CATEGORY_TEXT,
    TRAINING_DUNGEON_TEXT,
    StaminaTask,
)
from tasks.training_claim import (
    CLAIM_MARKER_FEATURE,
    CLAIM_PROMPT_TEXT,
    TrainingClaimFlowMixin,
)
from tasks.training_dungeons import TRAINING_CATEGORIES

FIXTURE = Path(ROOT) / "ok_templates" / "launcher_home.png"
# 实机截图里右下角金色「开始游戏」按钮的像素矩形 (x, y, w, h)，由亮色连通域量出
START_BUTTON_RECT = (984, 549, 242, 60)
# 2026-12-15 实机标题页整图（1919x1079），OCR 把宽字距的 CLICK TO START 识别成 CLICKTOSTART
TITLE_FIXTURE = Path(ROOT) / "ok_templates" / "title_screen.png"
TITLE_TEXT_RECT = (744, 742, 433, 39)
# 主世界 HUD 键位提示模板 (x, y, w, h)，与 ok_templates/coco_annotations.json 一致
MAIN_WORLD_FIXTURE = Path(ROOT) / "ok_templates" / "main_world.png"
# 2026-12-29 提权实机主世界（1920x1080，米色建筑背景；左下 UID/延迟已涂黑）：旧 30x31 H 模板
# 把背景一起裁进去，在这帧只有 0.67（<0.70）导致 LauncherTask 冷启动 entry_flow_timeout；
# 重切 H 文字本体 (326,44,22,23) / Alt 文字本体 (1814,94,50,23) 后自匹配 1.000。
MAIN_WORLD_BEIGE_FIXTURE = Path(ROOT) / "ok_templates" / "main_world_beige_1229.png"
MAIN_WORLD_FEATURES = {
    "main_world_key_h": (326, 44, 22, 23),
    "main_world_key_alt": (1814, 94, 50, 23),
    # 2026-12-20 收紧到 Tab 文字本体：旧 47x27 连半透明键帽底色一起裁，背景明暗不同时
    # 在 training_claim_prompt.png 上掉到 0.689（<0.70）；文字本体三帧独立主世界截图都 >=0.99
    "main_world_key_tab": (1835, 1032, 28, 16),
}
# 2026-12-29 提权实机 M 大地图（1920x1080，左下 UID/延迟已涂黑）：无「地图」标题，左上角
# 「公司分部 / 探索度 2.73%」；点击活动图标后右侧面板出现「电激实验 … 快速移动」。
MAP_FAST_TRAVEL_OPEN_FIXTURE = Path(ROOT) / "ok_templates" / "map_fast_travel_open_1229.png"
MAP_FAST_TRAVEL_PANEL_FIXTURE = Path(ROOT) / "ok_templates" / "map_fast_travel_panel_1229.png"
# 2026-12-30 提权实机（1920x1080，WGC）：同谋赠礼「赠送礼物」页（紫框猫玩偶带左上红心×1、
# 金框水晶球无红心×1；今日可接受 3/3 (+0)、今日可赠送 12、默契 111/500）；左下 UID/延迟已涂黑。
PARTNER_GIFT_FIXTURE = Path(ROOT) / "ok_templates" / "partner_gift_page.png"
# 2026-12-15 实机 ESC 菜单（1919x1079，头像/昵称与 UID/延迟已涂黑）：菜单页不算主世界
ESC_MENU_FIXTURE = Path(ROOT) / "ok_templates" / "esc_menu.png"
# 2026-12-15 实机待办事项（1919x1079，UID/延迟已涂黑）：日常页面也不算主世界
DAILY_TODO_FIXTURE = Path(ROOT) / "ok_templates" / "daily_todo.png"
# 2026-12-15 实机待办事项「历练」页签（1919x1079，UID/延迟已涂黑）：关卡选择页，也不算主世界
DAILY_TRAINING_FIXTURE = Path(ROOT) / "ok_templates" / "daily_training.png"
# 2026-12-15 实机「历练」三个分类页（1919x1079，UID/延迟已涂黑）
TRAINING_POTENTIAL_FIXTURE = Path(ROOT) / "ok_templates" / "daily_training_potential.png"
TRAINING_TECHNIQUE_FIXTURE = Path(ROOT) / "ok_templates" / "daily_training_technique.png"
TRAINING_CORE_FIXTURE = Path(ROOT) / "ok_templates" / "daily_training_core.png"
# 历练四个分类页对应的整图夹具（日常筹备沿用已有的 daily_training.png）
TRAINING_CATEGORY_FIXTURES = {
    "日常筹备": DAILY_TRAINING_FIXTURE,
    "潜质探索": TRAINING_POTENTIAL_FIXTURE,
    "手法积累": TRAINING_TECHNIQUE_FIXTURE,
    "重案回顾": TRAINING_CORE_FIXTURE,
}
# 2026-12-15 实机副本详情地图页（1919x1079，UID/延迟已涂黑）：点关卡「前往」后自动设好传送点
TRAINING_MAP_FIXTURE = Path(ROOT) / "ok_templates" / "daily_training_map.png"
# 2026-12-16 实机 1.0.0.28 标题页待唤醒态（1920x1080）：右侧菜单可见、无 CLICK TO START
TITLE_IDLE_FIXTURE = Path(ROOT) / "ok_templates" / "title_screen_idle.png"
# 2026-12-16 实机 1.0.0.28 首次热更完成弹窗（1920x1080）：提示 / 更新已完成，请重新启动游戏 / 确认
UPDATE_DIALOG_FIXTURE = Path(ROOT) / "ok_templates" / "update_restart_dialog.png"
# 实机弹窗「确认」文字框 (940,697)-(988,729)，OCR 中心 (964,713)
UPDATE_CONFIRM_RECT = (940, 697, 48, 32)
# 2026-12-16 公测视频取证战斗 HUD / 脱战 / 红黄闪光夹具（1920x1080，UID/水印已涂黑）
COMBAT_HUD_FIXTURE = Path(ROOT) / "ok_templates" / "combat_hud.png"
COMBAT_OUT_OF_COMBAT_FIXTURE = Path(ROOT) / "ok_templates" / "combat_out_of_combat.jpg"
COMBAT_EVIDENCE_FIXTURES = (
    COMBAT_HUD_FIXTURE,
    COMBAT_OUT_OF_COMBAT_FIXTURE,
    Path(ROOT) / "ok_templates" / "combat_flash_yellow_guide.jpg",
    Path(ROOT) / "ok_templates" / "combat_flash_red_guide.jpg",
    Path(ROOT) / "ok_templates" / "combat_flash_yellow_41s.jpg",
    Path(ROOT) / "ok_templates" / "combat_flash_red_41s.jpg",
    Path(ROOT) / "ok_templates" / "combat_blue_ring_guide.jpg",
    Path(ROOT) / "ok_templates" / "combat_red_vfx_negative.jpg",
)
COMBAT_POSITIVE_FIXTURES = (
    COMBAT_HUD_FIXTURE,
    Path(ROOT) / "ok_templates" / "combat_flash_yellow_guide.jpg",
    Path(ROOT) / "ok_templates" / "combat_flash_red_guide.jpg",
    Path(ROOT) / "ok_templates" / "combat_flash_yellow_41s.jpg",
    Path(ROOT) / "ok_templates" / "combat_flash_red_41s.jpg",
    Path(ROOT) / "ok_templates" / "combat_blue_ring_guide.jpg",
)
# 2026-12-16 清体力（StaminaTask）实机试跑帧（1920x1080，UID/延迟已涂黑）
TRAINING_GOAL_FIXTURE = Path(ROOT) / "ok_templates" / "daily_training_goal.png"
TRAINING_OPEN_PROMPT_FIXTURE = Path(ROOT) / "ok_templates" / "daily_training_open_prompt.png"
TRAINING_DIALOG_FIXTURE = Path(ROOT) / "ok_templates" / "daily_training_dialog.png"
TRAINING_COMBAT_FIXTURE = Path(ROOT) / "ok_templates" / "daily_training_combat.png"
# 2026-12-20 实机通关后回沙漏领奖四张（1919x1079，仅左下 UID/延迟已涂黑）：
# 主世界沙漏标记 6m → 走近「F 领取奖励」→ 弹窗 x1/x2 选档 →「历练成功」结算页
TRAINING_CLAIM_WORLD_FIXTURE = Path(ROOT) / "ok_templates" / "training_claim_world.png"
TRAINING_CLAIM_PROMPT_FIXTURE = Path(ROOT) / "ok_templates" / "training_claim_prompt.png"
TRAINING_CLAIM_DIALOG_FIXTURE = Path(ROOT) / "ok_templates" / "training_claim_dialog.png"
TRAINING_CLAIM_SUCCESS_FIXTURE = Path(ROOT) / "ok_templates" / "training_claim_success.png"
TRAINING_CLAIM_FIXTURES = (
    TRAINING_CLAIM_WORLD_FIXTURE, TRAINING_CLAIM_PROMPT_FIXTURE,
    TRAINING_CLAIM_DIALOG_FIXTURE, TRAINING_CLAIM_SUCCESS_FIXTURE,
)
# 沙漏上方的「历练」书页徽记模板矩形 (x, y, w, h)，与 ok_templates/coco_annotations.json 一致
TRAINING_CLAIM_MARKER_RECT = (934, 290, 39, 27)
# 2026-12-17 实机 1080p 四人队伍轮盘（侦探（女）/劳伦/阿芙/考狄莱；左下 UID/延迟已涂黑）
PARTY_HUD_FIXTURE = Path(ROOT) / "ok_templates" / "party_hud.png"
# 2026-12-19 实机战斗轮盘：4 号考狄莱力竭（头像灰度 + 红弧），1 号侦探只有红圈（头像彩色），
# 2 号劳伦当前位，3 号阿芙正常；顶部「角色已经力竭，无法继续战斗」提示；左下 UID/延迟已涂黑
PARTY_EXHAUSTED_FIXTURE = Path(ROOT) / "ok_templates" / "combat_party_exhausted.png"
# 2026-12-31 使用者实机截图（1919x1079，左下 UID/延迟已涂黑）：1 号侦探当前位、3 号槽位阵亡
# （头像灰度 + 右侧红弧、无数字角标）、2/4 号正常；2026-12-31 阵亡判据（灰度 + 红弧）正样本
PARTY_DOWNED_1231_FIXTURE = Path(ROOT) / "ok_templates" / "combat_party_downed_1231.png"
# 四个头像模板的源矩形 (x, y, w, h)，与 ok_templates/coco_annotations.json 一致
PARTY_HUD_CHAR_FEATURES = {
    "char_detective": (166, 772, 60, 60),
    "char_lorin": (96, 876, 40, 38),
    "char_afu": (194, 962, 52, 42),
    "char_cordelia": (284, 858, 34, 38),
}
PARTY_HUD_TEMPLATES = tuple(PARTY_HUD_CHAR_FEATURES)
PARTY_SLOT_BADGE_RECT = (97, 923, 26, 30)
# 2026-12-20 使用者实机 1080p 队伍轮盘（1 号侦探 / 2 号劳伦 / 3 号馨西亚二世 / 4 号法索；左下 UID/延迟已涂黑）：
# `char_firtho` / `char_cynthia_ii` 头像模板源图；bbox 与 ok_templates/coco_annotations.json 一致
PARTY_HUD_FIRTHO_FIXTURE = Path(ROOT) / "ok_templates" / "party_hud_firtho.png"
PARTY_HUD_FIRTHO_RECT = (278, 858, 34, 38)
PARTY_HUD_CYNTHIA_RECT = (198, 962, 42, 40)
# 2026-12-26 使用者实机 1080p 队伍轮盘（1 号灰姑娘 / 2 号考狄莱 / 3 号馨西亚二世 / 4 号库拉蒂；左下 UID/延迟已涂黑）：
# `char_cinderella` / `char_gratia` 头像模板源图；bbox 与 ok_templates/coco_annotations.json 一致
PARTY_HUD_CINDERELLA_FIXTURE = Path(ROOT) / "ok_templates" / "party_hud_cinderella.png"
PARTY_HUD_CINDERELLA_RECT = (174, 774, 48, 52)
PARTY_HUD_GRATIA_RECT = (278, 858, 36, 38)
# 独立正样本：公测实战视频帧（1920x1080，1 号库拉蒂非当前位 / 4 号灰姑娘当前位）
CINDERELLA_GRATIA_VIDEO_POSITIVE = Path(ROOT) / "ok_templates" / "combat_flash_fire_negative_n8_10515.jpg"
# 2026-12-17 实机战斗 HUD 满弹药帧（1919x1079，同一四人队：侦探（女）/劳伦/阿芙/考狄莱）
FULL_AMMO_HUD_FIXTURE = Path(ROOT) / "ok_templates" / "combat_hud_full_ammo.png"
FULL_AMMO_FEATURE = "combat_player_ammo_full"
# 满弹药模板矩形（六格全亮）(x, y, w, h)，与 ok_templates/coco_annotations.json 一致
FULL_AMMO_RECT = (800, 955, 109, 22)
# 2026-12-17 实机战斗 HUD 满能量条 / 半能量条帧（同一四人队：侦探（女）/劳伦/阿芙/考狄莱）
ENERGY_FULL_HUD_FIXTURE = Path(ROOT) / "ok_templates" / "combat_hud_energy_full.png"
ENERGY_PARTIAL_HUD_FIXTURE = Path(ROOT) / "ok_templates" / "combat_hud_energy_partial.png"
ENERGY_FULL_FEATURE = "combat_player_energy_full"
# 满能量模板矩形（能量条全亮）(x, y, w, h)，与 ok_templates/coco_annotations.json 一致
ENERGY_FULL_RECT = (786, 978, 346, 14)
# 2026-12-17 实机邮箱页（1919x1079，左下 UID/延迟已涂黑）：左上「邮件」标题、右下单封「领取」
MAIL_PAGE_FIXTURE = Path(ROOT) / "ok_templates" / "daily_mail.png"
# 2026-12-17 另一份实机 ESC 菜单（1919x1079，头像/昵称与 UID/延迟已涂黑）：
# 与 esc_menu.png 同一条图标行，用来交叉验证信封图标比例位置没漂
ESC_MENU_MAIL_FIXTURE = Path(ROOT) / "ok_templates" / "esc_menu_mail.png"
# 2026-12-17 实机「领取全部」后的「已获得」奖励浮层（1920x1080，左下 UID/延迟已涂黑）：
# 顶部「已获得」、奖励图标数量 60/10、底部「点击空白区域关闭」；浮层盖住邮件页
MAIL_REWARD_FIXTURE = Path(ROOT) / "ok_templates" / "daily_mail_reward.png"
MAIL_REWARD_FIXTURE_WIDTH = 1920
MAIL_REWARD_FIXTURE_HEIGHT = 1080
# 2026-12-30 实机邮箱页失败取证（1920x1080，附件已领、左下「领取全部」灰置；左下带「UID 已隐藏」标注）：
# 按钮底色采样区 V>=140 占比 0.000（亮起夹具 0.807）
MAIL_GRAY_FIXTURE = Path(ROOT) / "ok_templates" / "daily_mail_gray.png"
# 邮件页按钮文字框（实机 OCR 量出）：删除已读 (102,966)-(200,1000)、领取全部 (330,966)-(428,1000)
MAIL_DELETE_READ_RECT = (102, 966, 98, 34)
MAIL_CLAIM_ALL_RECT = (330, 966, 98, 34)
# ESC 菜单信封图标外框 (1395,302)-(1446,341)：两份独立实机截图完全一致
MAIL_ENVELOPE_RECT = (1395, 302, 51, 39)
# 相邻图标外框：左相机 (1323,308)-(1364,345)、右箱子 (1467,299)-(1526,341)
MAIL_NEIGHBOR_ICON_RECTS = ((1323, 308, 41, 37), (1467, 299, 59, 42))
# 2026-12-19 实机城市地产页（1920x1080，仅左下 UID/延迟已涂黑）：
# estate_ready 收益到上限（「已达上限」）、estate_collectible 冷却结束后（「当前可领取」）、
# estate_cooldown 刚领取后（「04:04后可领取收益」）
ESTATE_READY_FIXTURE = Path(ROOT) / "ok_templates" / "estate_ready.png"
ESTATE_COLLECTIBLE_FIXTURE = Path(ROOT) / "ok_templates" / "estate_collectible.png"
ESTATE_COOLDOWN_FIXTURE = Path(ROOT) / "ok_templates" / "estate_cooldown.png"
ESTATE_FIXTURES = (
    ESTATE_READY_FIXTURE, ESTATE_COLLECTIBLE_FIXTURE, ESTATE_COOLDOWN_FIXTURE,
)
# 城市地产页模板矩形 (x, y, w, h)，与 ok_templates/coco_annotations.json 一致
ESTATE_FEATURE_RECTS = {
    "estate_title": (40, 32, 184, 64),
    "estate_plan": (906, 126, 116, 46),
    "estate_milestone": (40, 240, 114, 46),
}
# ESC 菜单「地产」入口模板（来自 esc_menu.png）
ESTATE_MENU_ENTRY_FEATURE = "estate_menu_entry"
ESTATE_MENU_ENTRY_RECT = (1315, 526, 66, 90)
# 2026-12-20 使用者实机商城月度采购 7 张（1919x1079 / 1918x1078 / 1917x1079）：
# 仅左下 UID/延迟已涂黑；mall_esc_menu 另涂黑左上头像/昵称区。保存前必须保持脱敏。
MALL_ESC_MENU_FIXTURE = Path(ROOT) / "ok_templates" / "mall_esc_menu.png"
MALL_HOME_FIXTURE = Path(ROOT) / "ok_templates" / "mall_home.png"
MALL_THOUGHT_SHARDS_FIXTURE = Path(ROOT) / "ok_templates" / "mall_thought_shards.png"
MALL_THOUGHT_GRAVEL_FIXTURE = Path(ROOT) / "ok_templates" / "mall_thought_gravel.png"
MALL_AUDIT_DIALOG_FIXTURE = Path(ROOT) / "ok_templates" / "mall_audit_dialog.png"
MALL_PUZZLE_DIALOG_FIXTURE = Path(ROOT) / "ok_templates" / "mall_puzzle_dialog.png"
MALL_REWARD_AUDIT_FIXTURE = Path(ROOT) / "ok_templates" / "mall_reward_audit.png"
MALL_FIXTURES = (
    MALL_ESC_MENU_FIXTURE, MALL_HOME_FIXTURE, MALL_THOUGHT_SHARDS_FIXTURE,
    MALL_THOUGHT_GRAVEL_FIXTURE, MALL_AUDIT_DIALOG_FIXTURE, MALL_PUZZLE_DIALOG_FIXTURE,
    MALL_REWARD_AUDIT_FIXTURE,
)
# 脱敏区域（1920x1080 基准左上角/右下角）：左下 UID/延迟、ESC 菜单左上头像/昵称
MALL_PRIVACY_MASK_REGION = (0, 1038, 360, 1079)
MALL_ESC_AVATAR_MASK_REGION = (400, 145, 645, 320)
# 实机 OCR 框中心范围（1919x1079 基准）：商城入口、左侧思绪兑换、思维砂砾页签、加号、
# 取消/确认按钮、已获得浮层数量与关闭提示
MALL_MENU_ENTRY_RECT = (1075, 430, 1285, 500)
MALL_SIDEBAR_ENTRY_RECT = (94, 393, 200, 426)
MALL_GRAVEL_TAB_RECT = (569, 135, 672, 163)
MALL_QUANTITY_PLUS_RECT = (1268, 621, 1308, 661)
MALL_CONFIRM_RECT = (1101, 746, 1159, 781)
MALL_CANCEL_RECT = (758, 746, 816, 781)
MALL_REWARD_HINT_RECT = (864, 974, 1053, 1003)
# 2026-12-19 实机处决提示（F 键帽 + 红白圆环）：模板矩形 (x, y, w, h)，与 coco_annotations.json 一致
EXECUTE_PROMPT_FIXTURE = Path(ROOT) / "ok_templates" / "combat_execute_prompt.png"
EXECUTE_PROMPT_FEATURE = "combat_execute_prompt"
EXECUTE_PROMPT_RECT = (929, 604, 29, 29)
# 2026-12-28 实机：上面 4 个视频取证入战特征在实机战斗里会随切人/掉血/弹药/能量状态变化整段失效，
# 新增实机常驻的 E 键帽模板 combat_hud_e_key（源图 combat_hud_full_ammo.png，bbox (1188,973,26,26)）。
# 6 张实机战斗帧（满弹/满能量/半能量/副本/力竭/处决提示）原始匹配 0.953~1.000，
# 脱战/主世界/ESC 菜单/待办/交互提示帧全部不命中。
LIVE_COMBAT_HUD_FIXTURES = (
    FULL_AMMO_HUD_FIXTURE,
    ENERGY_FULL_HUD_FIXTURE,
    ENERGY_PARTIAL_HUD_FIXTURE,
    TRAINING_COMBAT_FIXTURE,
    PARTY_EXHAUSTED_FIXTURE,
    EXECUTE_PROMPT_FIXTURE,
)
# 公测视频里两帧独立正样本（1920x1080，原本只用于闪光负样本）：(夹具, 处决键帽左上角)
EXECUTE_PROMPT_VIDEO_POSITIVES = (
    (Path(ROOT) / "ok_templates" / "combat_flash_fire_negative_n8_10606.jpg", (771, 693)),
    (Path(ROOT) / "ok_templates" / "combat_flash_fire_negative_n8_10515.jpg", (868, 603)),
)
# 负样本：普通按键提示（「F 开启历练」/侦探行令 E 键帽）、力竭帧、战斗/脱战帧、闪光帧、主世界与菜单页
EXECUTE_PROMPT_NEGATIVE_FIXTURES = (
    PARTY_EXHAUSTED_FIXTURE,
    TRAINING_OPEN_PROMPT_FIXTURE,
    Path(ROOT) / "ok_templates" / "pass_tabs_chron.png",
    Path(ROOT) / "ok_templates" / "pass_tabs_track.png",
    FULL_AMMO_HUD_FIXTURE,
    ENERGY_FULL_HUD_FIXTURE,
    ENERGY_PARTIAL_HUD_FIXTURE,
    COMBAT_HUD_FIXTURE,
    TRAINING_COMBAT_FIXTURE,
    COMBAT_OUT_OF_COMBAT_FIXTURE,
    MAIN_WORLD_FIXTURE,
    ESC_MENU_FIXTURE,
    DAILY_TODO_FIXTURE,
    Path(ROOT) / "ok_templates" / "combat_flash_red_combat_nj10863.jpg",
    Path(ROOT) / "ok_templates" / "combat_flash_yellow_combat_nj1636.jpg",
)


class LauncherHomePageTest(TaskTestCase):
    task_class = LauncherTask
    config = copy.deepcopy(config)
    screenshot_dir = None
    config_dir = None

    @classmethod
    def setUpClass(cls):
        # ok-script 测试脚手架 init_ok() 会强制 config['debug']=True，而 Screenshot 初始化时的
        # 目录清理（ok/core/screenshot.py::_cleanup_folders）在「debug 且配置了 screenshots_folder」
        # 时会直接清空该文件夹 → 跑一次离线回归就把实机取证图 screenshots/ 全删了
        # （2026-12-27 12-20/12-25/12-26 的取证图均被单测清空）。
        # 测试必须把截图目录重定向到仓库内临时目录（.temp/ 已 gitignore），绝不能指向 screenshots/。
        cls.screenshot_dir = os.path.join(
            ROOT, ".temp", f"oksp_test_screenshots_{os.getpid()}_{time.time_ns()}")
        os.makedirs(cls.screenshot_dir, exist_ok=True)  # 自建目录，避开沙箱 mkdtemp 的 0700 坑
        # ok-script 的 Config 在 verify_config / __setitem__ 时会 save_file 落盘：本类用真实
        # executor 构造 AutoCombatTask 并改内部键，若不隔离就会把内部键写进本机
        # configs/AutoCombatTask.json（2026-12-27 审计复现）。配置目录同样重定向到 .temp。
        cls.config_dir = os.path.join(
            ROOT, ".temp", f"oksp_test_configs_{os.getpid()}_{time.time_ns()}")
        os.makedirs(cls.config_dir, exist_ok=True)
        cls.config = copy.deepcopy(config)
        cls.config["config_folder"] = cls.config_dir
        cls.config["screenshots_folder"] = cls.screenshot_dir
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            shutil.rmtree(cls.screenshot_dir, ignore_errors=True)
            shutil.rmtree(cls.config_dir, ignore_errors=True)

    def test_screenshots_folder_isolated_from_real_evidence(self):
        """单测的 debug 模式会清空配置的截图目录：必须指向 .temp 临时目录，不能碰仓库 screenshots/。"""
        from ok import og
        real = os.path.normcase(os.path.abspath(os.path.join(ROOT, "screenshots")))
        temp_root = os.path.normcase(os.path.abspath(os.path.join(ROOT, ".temp"))) + os.sep
        configured = [self.config.get("screenshots_folder"), og.config.get("screenshots_folder")]
        for value in configured:
            self.assertTrue(value, "测试必须显式配置临时截图目录")
            path = os.path.normcase(os.path.abspath(value))
            self.assertNotEqual(path, real, "测试截图目录不能指向真实取证目录 screenshots/")
            self.assertFalse(path.startswith(real + os.sep), "测试截图目录不能落在真实取证目录下")
            self.assertTrue(path.startswith(temp_root), f"测试截图目录必须落在 .temp 下: {value}")

    def test_config_folder_isolated_from_real_configs(self):
        """真任务配置会落盘：测试的 config_folder 必须指向 .temp 临时目录，不能改写本机 configs/。"""
        from ok import og
        from ok.util.config import Config
        real = os.path.normcase(os.path.abspath(os.path.join(ROOT, "configs")))
        temp_root = os.path.normcase(os.path.abspath(os.path.join(ROOT, ".temp"))) + os.sep
        configured = [self.config.get("config_folder"), og.config.get("config_folder"),
                      Config.config_folder]
        for value in configured:
            self.assertTrue(value, "测试必须显式配置临时配置目录")
            path = os.path.normcase(os.path.abspath(value))
            self.assertNotEqual(path, real, "测试配置目录不能指向真实本机配置 configs/")
            self.assertFalse(path.startswith(real + os.sep), "测试配置目录不能落在真实配置目录下")
            self.assertTrue(path.startswith(temp_root), f"测试配置目录必须落在 .temp 下: {value}")

    def test_start_button_found_inside_button_rect(self):
        self.set_image(str(FIXTURE))
        box = self.task._find_start_box()
        self.assertIsNotNone(box, "实机启动器主页应识别到「开始游戏」")
        self.assertEqual(box.name, "开始游戏")
        self.assertGreater(box.confidence, 0.9)
        center_x = box.x + box.width / 2
        center_y = box.y + box.height / 2
        x, y, w, h = START_BUTTON_RECT
        self.assertTrue(x <= center_x <= x + w, f"点击 x={center_x} 不在按钮 [{x}, {x + w}] 内")
        self.assertTrue(y <= center_y <= y + h, f"点击 y={center_y} 不在按钮 [{y}, {y + h}] 内")

    def test_home_page_not_taken_as_updating(self):
        self.set_image(str(FIXTURE))
        self.assertFalse(self.task._launcher_updating())

    def test_blank_frame_has_no_start_button(self):
        tmp_dir = os.path.join(ROOT, ".temp")
        os.makedirs(tmp_dir, exist_ok=True)
        fd, path = tempfile.mkstemp(dir=tmp_dir, suffix=".png")
        os.close(fd)
        self.addCleanup(os.remove, path)
        self.assertTrue(cv2.imwrite(path, np.zeros((715, 1278, 3), np.uint8)))
        self.set_image(path)
        self.assertIsNone(self.task._find_start_box())

    def test_title_screen_click_text_found_inside_text_rect(self):
        self.set_image(str(TITLE_FIXTURE))
        box = self.task._find_title_box()
        self.assertIsNotNone(box, "实机标题页应识别到 CLICK TO START")
        self.assertEqual(box.name, "CLICKTOSTART")
        self.assertGreater(box.confidence, 0.9)
        center_x = box.x + box.width / 2
        center_y = box.y + box.height / 2
        x, y, w, h = TITLE_TEXT_RECT
        self.assertTrue(x <= center_x <= x + w, f"点击 x={center_x} 不在标题文案 [{x}, {x + w}] 内")
        self.assertTrue(y <= center_y <= y + h, f"点击 y={center_y} 不在标题文案 [{y}, {y + h}] 内")

    def test_launcher_home_has_no_title_screen_text(self):
        self.set_image(str(FIXTURE))
        self.assertIsNone(self.task._find_title_box())

    def test_title_screen_has_no_start_button(self):
        self.set_image(str(TITLE_FIXTURE))
        self.assertIsNone(self.task._find_start_box())

    def test_main_world_hud_features_match(self):
        self.assertEqual(self.task._main_world_features(), list(MAIN_WORLD_FEATURES))
        for fixture in (MAIN_WORLD_FIXTURE, MAIN_WORLD_BEIGE_FIXTURE):
            self.set_image(str(fixture))
            for name, (x, y, w, h) in MAIN_WORLD_FEATURES.items():
                with self.subTest(fixture=fixture.name, feature=name):
                    box = self.task.find_one(name, threshold=0.70)
                    self.assertIsNotNone(box, f"主世界截图应命中 {name}")
                    self.assertGreaterEqual(box.confidence, 0.9)
                    center_x = box.x + box.width / 2
                    center_y = box.y + box.height / 2
                    self.assertTrue(x <= center_x <= x + w, f"{name} 命中 x={center_x} 不在 [{x}, {x + w}]")
                    self.assertTrue(y <= center_y <= y + h, f"{name} 命中 y={center_y} 不在 [{y}, {y + h}]")

    def test_main_world_features_absent_on_other_pages(self):
        for fixture in (FIXTURE, TITLE_FIXTURE, ESC_MENU_FIXTURE, DAILY_TODO_FIXTURE,
                        DAILY_TRAINING_FIXTURE, TRAINING_POTENTIAL_FIXTURE,
                        TRAINING_TECHNIQUE_FIXTURE, TRAINING_CORE_FIXTURE,
                        TRAINING_MAP_FIXTURE, ESC_MENU_MAIL_FIXTURE, MAIL_PAGE_FIXTURE,
                        MAP_FAST_TRAVEL_OPEN_FIXTURE, MAP_FAST_TRAVEL_PANEL_FIXTURE,
                        *MALL_FIXTURES):
            self.set_image(str(fixture))
            for name in MAIN_WORLD_FEATURES:
                with self.subTest(fixture=fixture.name, feature=name):
                    self.assertIsNone(self.task.find_one(name, threshold=0.70))

    def test_map_fast_travel_live_fixtures(self):
        # 2026-12-29 实机只读：无面板时靠左上角「探索度 N%」认大地图，不点击。
        self.set_image(str(MAP_FAST_TRAVEL_OPEN_FIXTURE))
        boxes = self.task.ocr(log=False)
        view = map_travel_rules.parse_map_panel(boxes, (1920, 1080))
        self.assertTrue(view.on_map)
        self.assertIsNone(view.fast_travel_box)
        self.assertEqual(map_travel_rules.decide_fast_travel(view).action, "idle")
        # 活动详情面板：右侧「快速移动」可识别、可决策为点击；2026-12-30 实机已确认点击后传送回主世界。
        self.set_image(str(MAP_FAST_TRAVEL_PANEL_FIXTURE))
        boxes = self.task.ocr(log=False)
        view = map_travel_rules.parse_map_panel(boxes, (1920, 1080))
        self.assertTrue(view.on_map)
        self.assertIsNotNone(view.fast_travel_box)
        self.assertEqual(view.fast_travel_box.name, "快速移动")
        decision = map_travel_rules.decide_fast_travel(view)
        self.assertEqual(decision.action, "click_fast_travel")
        box = decision.target_box
        center_x = box.x + box.width / 2
        center_y = box.y + box.height / 2
        self.assertTrue(1576 <= center_x <= 1676, f"快速移动 x={center_x}")
        self.assertTrue(971 <= center_y <= 1005, f"快速移动 y={center_y}")

    def test_partner_gift_page_fixture_ocr_and_live_slots(self):
        # 2026-12-30 提权实机赠送礼物页：OCR 可读、无 UID、3/3 次数不被 111/500 默契干扰。
        self.set_image(str(PARTNER_GIFT_FIXTURE))
        boxes = self.task.ocr(log=False) or []
        names = [box.name for box in boxes]
        joined = "".join(names)
        self.assertIn("赠送礼物", joined)
        self.assertIn("请选择要赠送的礼物", joined)
        self.assertIn("今日可赠送", joined)
        self.assertIn("可接受", joined)
        self.assertIn("默契等级", joined)
        self.assertFalse(any("UID" in (name or "").upper() for name in names), names)
        self.assertEqual(partner_gift_rules.parse_daily_gift_quota(names), (3, 3))
        frame = cv2.imread(str(PARTNER_GIFT_FIXTURE))
        self.assertIsNotNone(frame)
        height, width = frame.shape[:2]
        slots = []
        for idx, (x, y, w, h) in enumerate(partner_gift_rules.LIVE_GIFT_SLOT_RATIOS):
            slots.append(SimpleNamespace(
                name=f"slot_{idx + 1}", x=x * width, y=y * height,
                width=w * width, height=h * height,
            ))
        self.assertTrue(partner_gift_rules.detect_red_heart(frame, slots[0])[0])
        self.assertFalse(partner_gift_rules.detect_red_heart(frame, slots[1])[0])
        self.assertEqual(partner_gift_rules.detect_gift_rarity(frame, slots[0])[0],
                         partner_gift_rules.RARITY_PURPLE)
        self.assertEqual(partner_gift_rules.detect_gift_rarity(frame, slots[1])[0],
                         partner_gift_rules.RARITY_GOLD)

    def test_other_pages_are_not_launcher_home_or_title_screen(self):
        for fixture in (ESC_MENU_FIXTURE, DAILY_TODO_FIXTURE, DAILY_TRAINING_FIXTURE,
                        TRAINING_POTENTIAL_FIXTURE, TRAINING_TECHNIQUE_FIXTURE,
                        TRAINING_CORE_FIXTURE, TRAINING_MAP_FIXTURE, *MALL_FIXTURES):
            self.set_image(str(fixture))
            with self.subTest(fixture=fixture.name):
                self.assertIsNone(self.task._find_start_box())
                self.assertIsNone(self.task._find_title_box())

    def test_esc_menu_todo_entry_recognized(self):
        self.set_image(str(ESC_MENU_FIXTURE))
        boxes = self.task.ocr(match="待办事项")
        self.assertEqual(len(boxes), 1)
        box = boxes[0]
        center_x = box.x + box.width / 2
        center_y = box.y + box.height / 2
        # 实机 ESC 菜单里「待办事项」入口文字框 (518,470)-(596,492)
        self.assertTrue(500 <= center_x <= 610, f"入口 x={center_x} 不在按钮内")
        self.assertTrue(450 <= center_y <= 510, f"入口 y={center_y} 不在按钮内")

    def test_daily_todo_page_markers_recognized(self):
        self.set_image(str(DAILY_TODO_FIXTURE))
        self.assertTrue(self.task.ocr(match="待办事项"))
        self.assertTrue(self.task.ocr(match="城中漫游"))
        tabs = self.task.ocr(match="城中漫游")
        self.assertGreaterEqual(len(tabs), 2, "副标题与页签各有一处「城中漫游」")
        tab = max(tabs, key=lambda b: b.y)
        tab_x = tab.x + tab.width / 2
        tab_y = tab.y + tab.height / 2
        # 实机截图里页签文字框 (300,218)-(452,258)，左上副标题在 (106,60)-(208,93)
        self.assertTrue(240 <= tab_x <= 515, f"页签 x={tab_x} 不在页签上")
        self.assertTrue(200 <= tab_y <= 270, f"页签 y={tab_y} 不在页签上")
        claims = self.task.ocr(match="领取")
        self.assertTrue(claims)
        center_x = claims[0].x + claims[0].width / 2
        center_y = claims[0].y + claims[0].height / 2
        # 实机截图中首行已完成奖励的「领取」按钮文字框 (1502,338)-(1580,390)
        self.assertTrue(1480 <= center_x <= 1600, f"领取 x={center_x} 不在按钮内")
        self.assertTrue(320 <= center_y <= 410, f"领取 y={center_y} 不在按钮内")

    def test_training_page_markers_recognized(self):
        self.set_image(str(DAILY_TRAINING_FIXTURE))
        boxes = self.task.ocr()
        names = {box.name for box in boxes}
        for marker in ("待办事项", "历练", "培养目标", "240/240",
                       "日常筹备", "潜质探索", "手法积累", "重案回顾",
                       "实战锻炼", "动机分析", "资金筹集"):
            with self.subTest(marker=marker):
                self.assertIn(marker, names)
        go_buttons = [box for box in boxes if box.name == "前往"]
        self.assertGreaterEqual(len(go_buttons), 3, "日常筹备页签下三个关卡各有一个「前往」")
        for box in go_buttons[:3]:
            center_x = box.x + box.width / 2
            center_y = box.y + box.height / 2
            # 实机截图里三个「前往」按钮分布在 (838..1660, 437..481) 的卡片底部
            self.assertTrue(800 <= center_x <= 1700, f"前往 x={center_x} 不在卡片按钮列")
            self.assertTrue(410 <= center_y <= 510, f"前往 y={center_y} 不在卡片底部")

    def test_training_subpage_dungeons_recognized(self):
        for category, fixture in TRAINING_CATEGORY_FIXTURES.items():
            self.set_image(str(fixture))
            boxes = self.task.ocr()
            names = {box.name for box in boxes}
            info = TRAINING_CATEGORIES[category]
            for marker in ("待办事项", "历练", "240/240", category, info["material"]):
                with self.subTest(fixture=fixture.name, marker=marker):
                    self.assertIn(marker, names)
            # 2026-12-15 历史夹具 daily_training_core.png 仅含首个周本「永恒与瞬息」，不含后续补齐的「告别与焚毁」
            legacy_absent = {"告别与焚毁", "不灭的淬火链剑"}
            for dungeon in info["dungeons"]:
                for marker in (dungeon["name"], dungeon["subtitle"]):
                    if category == "重案回顾" and marker in legacy_absent:
                        continue
                    with self.subTest(fixture=fixture.name, marker=marker):
                        self.assertIn(marker, names)

    def test_training_subpage_go_buttons_and_stamina(self):
        # 潜质探索第 3 行的「腐化实验」被列表下沿裁切，截图里看不到它的体力与「前往」，
        # 所以可见按钮/体力数比清单少 1（列在期望里，不按清单长度推）
        expectations = (
            (TRAINING_POTENTIAL_FIXTURE, 6, "30", 6, (800, 1700, 410, 700)),
            (TRAINING_TECHNIQUE_FIXTURE, 6, "30", 6, (800, 1700, 410, 700)),
            (TRAINING_CORE_FIXTURE, 1, "60", 1, (600, 760, 800, 880)),
        )
        for fixture, go_count, stamina_text, stamina_count, area in expectations:
            self.set_image(str(fixture))
            boxes = self.task.ocr()
            go_buttons = [box for box in boxes if box.name == "前往"]
            stamina_boxes = [box for box in boxes if box.name == stamina_text]
            with self.subTest(fixture=fixture.name):
                self.assertEqual(len(go_buttons), go_count)
                self.assertEqual(len(stamina_boxes), stamina_count)
                left, right, top, bottom = area
                for box in go_buttons:
                    center_x = box.x + box.width / 2
                    center_y = box.y + box.height / 2
                    self.assertTrue(left <= center_x <= right,
                                    f"{fixture.name} 前往 x={center_x} 不在卡片按钮区")
                    self.assertTrue(top <= center_y <= bottom,
                                    f"{fixture.name} 前往 y={center_y} 不在卡片按钮区")

    def test_training_dungeon_markers_unique_to_their_category_page(self):
        # 左侧分类名（潜质探索等）在四个分类页都可见，不能当独有标记；
        # 用各分类独有的关卡名/材料名做全量互斥矩阵
        page_fixtures = {
            "launcher_home": FIXTURE,
            "title_screen": TITLE_FIXTURE,
            "main_world": MAIN_WORLD_FIXTURE,
            "esc_menu": ESC_MENU_FIXTURE,
            "daily_todo": DAILY_TODO_FIXTURE,
            "training_map": TRAINING_MAP_FIXTURE,
            **TRAINING_CATEGORY_FIXTURES,
        }
        markers = {
            category: [marker for dungeon in info["dungeons"]
                       for marker in (dungeon["name"], dungeon["subtitle"])]
            for category, info in TRAINING_CATEGORIES.items()
        }
        # 真实 UI 包含关系：副本详情地图页右侧标题是所选关卡名「实战锻炼」，
        # 该页没有它的材料名，也没有其他关卡；页面判定靠「快速移动/消耗精力」等地图页独有标记
        map_page_title_markers = {"实战锻炼"}
        # 2026-12-15 历史夹具 daily_training_core.png 仅含首个周本「永恒与瞬息」
        legacy_absent = {"告别与焚毁", "不灭的淬火链剑"}
        for page, fixture in page_fixtures.items():
            self.set_image(str(fixture))
            names = {box.name for box in self.task.ocr()}
            for category, category_markers in markers.items():
                for marker in category_markers:
                    if page == "重案回顾" and category == "重案回顾" and marker in legacy_absent:
                        continue
                    with self.subTest(page=page, category=category, marker=marker):
                        if page == category or page == "training_map" and marker in map_page_title_markers:
                            self.assertIn(marker, names)
                        else:
                            self.assertNotIn(marker, names)

    def test_training_map_page_markers_recognized(self):
        self.set_image(str(TRAINING_MAP_FIXTURE))
        boxes = self.task.ocr()
        names = {box.name for box in boxes}
        # 点关卡「前往」后自动切到地图并设好传送点：右侧面板是所选关卡详情 + 快速移动
        for keyword in ("实战锻炼", "莫戈街", "福荣区", "可获得奖励", "快速移动"):
            with self.subTest(keyword=keyword):
                self.assertTrue(any(keyword in (name or "") for name in names), names)
        # 实战锻炼在清单里是 30 体力，面板的「消耗精力」应一致
        self.assertTrue(any("消耗精力" in (name or "") and "30" in name for name in names), names)
        quick_move = [box for box in boxes if box.name == "快速移动"]
        self.assertEqual(len(quick_move), 1)
        center_x = quick_move[0].x + quick_move[0].width / 2
        center_y = quick_move[0].y + quick_move[0].height / 2
        # 实机截图里「快速移动」按钮文字框 (1579,974)-(1673,1002)，在右侧面板底部
        self.assertTrue(1500 <= center_x <= 1790, f"快速移动 x={center_x} 不在按钮内")
        self.assertTrue(940 <= center_y <= 1030, f"快速移动 y={center_y} 不在按钮内")

    def test_title_idle_fixture_has_menus_but_no_click_to_start(self):
        # 1.0.0.28 待唤醒态：右侧菜单（公告/设置/登出/修复/退出）可见，但没有 CLICK TO START
        self.set_image(str(TITLE_IDLE_FIXTURE))
        self.assertTrue(self.task._title_menus_visible())
        self.assertIsNone(self.task._find_title_box())
        self.assertIsNone(self.task._find_update_restart_dialog())

    def test_woken_title_screen_keeps_menus_and_click_to_start(self):
        self.set_image(str(TITLE_FIXTURE))
        self.assertTrue(self.task._title_menus_visible())
        self.assertIsNotNone(self.task._find_title_box())
        self.assertIsNone(self.task._find_update_restart_dialog())

    def test_update_restart_dialog_confirm_found_inside_button(self):
        self.set_image(str(UPDATE_DIALOG_FIXTURE))
        box = self.task._find_update_restart_dialog()
        self.assertIsNotNone(box, "实机更新完成弹窗应识别到「确认」")
        self.assertEqual(box.name, "确认")
        self.assertGreater(box.confidence, 0.9)
        center_x = box.x + box.width / 2
        center_y = box.y + box.height / 2
        x, y, w, h = UPDATE_CONFIRM_RECT
        self.assertTrue(x <= center_x <= x + w, f"确认中心 x={center_x} 不在按钮 [{x}, {x + w}] 内")
        self.assertTrue(y <= center_y <= y + h, f"确认中心 y={center_y} 不在按钮 [{y}, {y + h}] 内")
        self.assertIsNone(self.task._find_title_box())
        self.assertFalse(self.task._title_menus_visible())

    def test_update_restart_dialog_absent_on_other_fixtures(self):
        for fixture in (FIXTURE, TITLE_FIXTURE, TITLE_IDLE_FIXTURE, MAIN_WORLD_FIXTURE,
                        ESC_MENU_FIXTURE, DAILY_TODO_FIXTURE):
            self.set_image(str(fixture))
            with self.subTest(fixture=fixture.name):
                self.assertIsNone(self.task._find_update_restart_dialog())

    def test_title_menus_absent_on_non_title_fixtures(self):
        for fixture in (FIXTURE, MAIN_WORLD_FIXTURE, ESC_MENU_FIXTURE, DAILY_TODO_FIXTURE,
                        DAILY_TRAINING_FIXTURE, TRAINING_MAP_FIXTURE):
            self.set_image(str(fixture))
            with self.subTest(fixture=fixture.name):
                self.assertFalse(self.task._title_menus_visible())

    def test_new_title_and_dialog_fixtures_have_no_uid(self):
        for fixture in (TITLE_IDLE_FIXTURE, UPDATE_DIALOG_FIXTURE):
            self.set_image(str(fixture))
            names = [box.name for box in self.task.ocr()]
            with self.subTest(fixture=fixture.name):
                self.assertFalse(any("UID" in (name or "").upper() for name in names), names)

    def _stamina_task(self):
        # 清体力任务的识别方法挂在 StaminaTask 上；复用同一个已初始化的测试运行时
        from ok.test import ok
        task = StaminaTask(self.task.executor, None)
        task.feature_set = ok.feature_set
        task.after_init(executor=self.task.executor, scene=self.task.scene)
        return task

    def _claim_task(self):
        # 领奖识别方法在 TrainingClaimFlowMixin 上；与 StaminaTask 共用同一个已初始化运行时
        from ok.test import ok
        from tasks.game_base import GameTaskBase

        class _ClaimTask(TrainingClaimFlowMixin, GameTaskBase):
            pass

        task = _ClaimTask(self.task.executor, None)
        task.config = {}
        task.feature_set = ok.feature_set
        task.after_init(executor=ok.task_executor, scene=ok.task_executor.scene)
        return task

    def test_training_goal_page_recognized(self):
        self.set_image(str(TRAINING_GOAL_FIXTURE))
        task = self._stamina_task()
        self.assertTrue(task._is_training_page())
        boxes = task._find_boxes(TRAINING_CATEGORY_TEXT)
        self.assertEqual(len(boxes), 1, "培养目标视图左侧分类应只有一个「日常筹备」")
        center_x = boxes[0].x + boxes[0].width / 2
        center_y = boxes[0].y + boxes[0].height / 2
        # 实机左栏「日常筹备」文字框 (300,405)-(400,441)
        self.assertTrue(280 <= center_x <= 470, f"日常筹备 x={center_x} 不在左栏分类项内")
        self.assertTrue(390 <= center_y <= 460, f"日常筹备 y={center_y} 不在左栏分类项内")

    def test_training_tab_recognized_on_todo_page(self):
        # 待办事项页上「历练」页签 OCR 会带前缀（实机是「i历练」），包含匹配仍要能找到
        self.set_image(str(DAILY_TODO_FIXTURE))
        task = self._stamina_task()
        tabs = task._find_boxes_containing("历练")
        self.assertTrue(tabs)
        tab = max(tabs, key=lambda b: b.y)
        center_x = tab.x + tab.width / 2
        center_y = tab.y + tab.height / 2
        # 实机页签文字框 (614,222)-(714,256)
        self.assertTrue(560 <= center_x <= 770, f"历练页签 x={center_x} 不在页签上")
        self.assertTrue(200 <= center_y <= 290, f"历练页签 y={center_y} 不在页签上")

    def test_training_cards_and_go_button_recognized(self):
        self.set_image(str(DAILY_TRAINING_FIXTURE))
        task = self._stamina_task()
        for name in TRAINING_CARD_TEXTS:
            with self.subTest(card=name):
                self.assertTrue(task._find_boxes(name), name)
        cards = task._find_boxes(TRAINING_DUNGEON_TEXT)
        self.assertTrue(cards)
        go = task._find_card_go_button(cards[0])
        self.assertIsNotNone(go)
        center_x = go.x + go.width / 2
        center_y = go.y + go.height / 2
        # 实机「实战锻炼」卡片「前往」按钮文字框 (842,440)-(898,478)
        self.assertTrue(800 <= center_x <= 940, f"前往 x={center_x} 不在实战锻炼卡片按钮上")
        self.assertTrue(420 <= center_y <= 510, f"前往 y={center_y} 不在实战锻炼卡片按钮上")

    def test_open_prompt_recognized_on_world_frame(self):
        self.set_image(str(TRAINING_OPEN_PROMPT_FIXTURE))
        task = self._stamina_task()
        boxes = task._find_boxes(OPEN_PROMPT_TEXT)
        self.assertEqual(len(boxes), 1)
        center_x = boxes[0].x + boxes[0].width / 2
        center_y = boxes[0].y + boxes[0].height / 2
        # 实机「开启历练」文字框 (1050,550)-(1144,578)，左侧是 F 键提示 (940,554)
        self.assertTrue(1000 <= center_x <= 1200, f"开启历练 x={center_x} 不在提示位置")
        self.assertTrue(520 <= center_y <= 610, f"开启历练 y={center_y} 不在提示位置")
        for name in MAIN_WORLD_FEATURES:
            with self.subTest(feature=name):
                self.assertIsNotNone(self.task.find_one(name, threshold=0.70))

    def test_training_dialog_page_recognized(self):
        self.set_image(str(TRAINING_DIALOG_FIXTURE))
        task = self._stamina_task()
        self.assertTrue(task._is_dungeon_dialog())
        buttons = task._find_boxes(ENTER_DUNGEON_TEXT)
        self.assertEqual(len(buttons), 1)
        center_x = buttons[0].x + buttons[0].width / 2
        center_y = buttons[0].y + buttons[0].height / 2
        # 实机「进入历练」按钮文字框 (1618,971)-(1718,1005)
        self.assertTrue(1560 <= center_x <= 1780, f"进入历练 x={center_x} 不在按钮内")
        self.assertTrue(940 <= center_y <= 1030, f"进入历练 y={center_y} 不在按钮内")

    def test_training_combat_page_recognized(self):
        self.set_image(str(TRAINING_COMBAT_FIXTURE))
        task = self._stamina_task()
        boxes = task._find_boxes_containing(COMBAT_MARKER_TEXT)
        self.assertTrue(boxes)
        self.assertIn("0/10", boxes[0].name)

    def test_training_flow_pages_are_not_main_world(self):
        for fixture in (TRAINING_GOAL_FIXTURE, TRAINING_DIALOG_FIXTURE, TRAINING_COMBAT_FIXTURE):
            self.set_image(str(fixture))
            for name in MAIN_WORLD_FEATURES:
                with self.subTest(fixture=fixture.name, feature=name):
                    self.assertIsNone(self.task.find_one(name, threshold=0.70))

    def test_stamina_fixtures_have_uid_redacted(self):
        for fixture in (TRAINING_GOAL_FIXTURE, TRAINING_OPEN_PROMPT_FIXTURE,
                        TRAINING_DIALOG_FIXTURE, TRAINING_COMBAT_FIXTURE):
            self.set_image(str(fixture))
            names = [box.name for box in self.task.ocr()]
            with self.subTest(fixture=fixture.name):
                self.assertFalse(any("UID" in (name or "").upper() for name in names), names)

    def test_training_combat_progress_and_countdown_parsed(self):
        task = self._claim_task()
        self.set_image(str(TRAINING_COMBAT_FIXTURE))
        texts = [task._box_text(box) for box in task.ocr(log=False)]
        self.assertEqual(training_rules.parse_progress(texts), {"kills": 0, "total": 10})
        self.assertEqual(training_rules.parse_countdown(texts), 147)

    def test_training_claim_world_frames_keep_main_world_hud(self):
        for fixture in (TRAINING_CLAIM_WORLD_FIXTURE, TRAINING_CLAIM_PROMPT_FIXTURE):
            self.set_image(str(fixture))
            for name, (x, y, w, h) in MAIN_WORLD_FEATURES.items():
                with self.subTest(fixture=fixture.name, feature=name):
                    box = self.task.find_one(name, threshold=0.70)
                    self.assertIsNotNone(box, f"{fixture.name} 应命中主世界 {name}")
                    cx = box.x + box.width / 2
                    cy = box.y + box.height / 2
                    self.assertTrue(x <= cx <= x + w, f"{name} x={cx} 不在 [{x}, {x + w}]")
                    self.assertTrue(y <= cy <= y + h, f"{name} y={cy} 不在 [{y}, {y + h}]")
        for fixture in (TRAINING_CLAIM_DIALOG_FIXTURE, TRAINING_CLAIM_SUCCESS_FIXTURE):
            self.set_image(str(fixture))
            for name in MAIN_WORLD_FEATURES:
                with self.subTest(fixture=fixture.name, feature=name):
                    self.assertIsNone(self.task.find_one(name, threshold=0.70))

    def test_training_claim_marker_template_matches_world_and_prompt_frames(self):
        self.set_image(str(TRAINING_CLAIM_WORLD_FIXTURE))
        box = self.task.find_one(CLAIM_MARKER_FEATURE, threshold=0.70)
        self.assertIsNotNone(box, "沙漏徽记应命中 training_claim_world" )
        self.assertGreaterEqual(box.confidence, 0.9)
        x, y, w, h = TRAINING_CLAIM_MARKER_RECT
        self.assertTrue(x <= box.x + box.width / 2 <= x + w)
        self.assertTrue(y <= box.y + box.height / 2 <= y + h)
        # 独立正样本：走近后的「F 领取奖励」帧里徽记在画面中上方（位置随镜头移动，必须全帧搜）
        self.set_image(str(TRAINING_CLAIM_PROMPT_FIXTURE))
        boxes = self.task.find_feature(
            CLAIM_MARKER_FEATURE, x=0, y=0, to_x=1, to_y=1, threshold=0.70,
            robust_fallback=False)
        self.assertTrue(boxes, "走近帧应能全帧搜到沙漏徽记")
        best = max(boxes, key=lambda b: b.confidence)
        self.assertGreaterEqual(best.confidence, 0.9)
        self.assertTrue(900 <= best.x + best.width / 2 <= 1000, best)
        self.assertTrue(180 <= best.y + best.height / 2 <= 260, best)

    def test_training_claim_marker_absent_on_negative_fixtures(self):
        for fixture in (MAIN_WORLD_FIXTURE, TRAINING_OPEN_PROMPT_FIXTURE,
                        TRAINING_DIALOG_FIXTURE, TRAINING_COMBAT_FIXTURE,
                        TRAINING_CLAIM_DIALOG_FIXTURE, TRAINING_CLAIM_SUCCESS_FIXTURE,
                        ESC_MENU_FIXTURE, ESTATE_READY_FIXTURE):
            self.set_image(str(fixture))
            with self.subTest(fixture=fixture.name):
                self.assertIsNone(self.task.find_one(CLAIM_MARKER_FEATURE, threshold=0.70))

    def test_training_claim_prompt_and_marker_recognized(self):
        task = self._claim_task()
        self.set_image(str(TRAINING_CLAIM_PROMPT_FIXTURE))
        boxes = task.ocr(log=False)
        prompt = task._interaction_prompt(boxes, CLAIM_PROMPT_TEXT)
        self.assertIsNotNone(prompt, "走近帧应识别到「F 领取奖励」交互提示")
        cx = prompt.x + prompt.width / 2
        cy = prompt.y + prompt.height / 2
        self.assertTrue(1040 <= cx <= 1160, f"领取奖励 x={cx} 不在提示位置")
        self.assertTrue(520 <= cy <= 610, f"领取奖励 y={cy} 不在提示位置")
        self.assertIsNone(task._interaction_prompt(boxes, OPEN_PROMPT_TEXT))
        marker = task._find_claim_marker(task.frame, boxes)
        self.assertIsNotNone(marker, "走近帧应识别到沙漏徽记")
        # 模板未命中时仍能靠中央区域的「3m」距离文字兜底定位
        distance = [box for box in boxes if box.name == "3m"]
        self.assertEqual(len(distance), 1)
        self.assertIsNotNone(task._find_claim_marker(task.frame, distance))
        # 远一点的 6m 主世界帧：只有徽记/距离文字，没有「领取奖励」交互提示
        self.set_image(str(TRAINING_CLAIM_WORLD_FIXTURE))
        boxes = task.ocr(log=False)
        self.assertIsNone(task._interaction_prompt(boxes, CLAIM_PROMPT_TEXT))
        self.assertIsNotNone(task._find_claim_marker(task.frame, boxes))

    def test_training_claim_dialog_recognized_with_selected_first_option(self):
        task = self._claim_task()
        self.set_image(str(TRAINING_CLAIM_DIALOG_FIXTURE))
        boxes = task.ocr(log=False)
        view = task._parse_claim_dialog(boxes)
        self.assertIsNotNone(view, "领奖弹窗应完整识别（提示/两档选项/按钮/精力）")
        self.assertEqual(view["stamina"], (120, 240))
        self.assertEqual([(o["multiplier"], o["cost"]) for o in view["options"]],
                         [(1, 30), (2, 60)])
        self.assertEqual(view["selected"], 0)
        self.assertGreater(view["options"][0]["highlight"], 0.8)
        self.assertLess(view["options"][1]["highlight"], 0.05)
        confirm = view["confirm_box"]
        confirm_x = confirm.x + confirm.width / 2
        confirm_y = confirm.y + confirm.height / 2
        self.assertTrue(1070 <= confirm_x <= 1190, f"领取奖励按钮 x={confirm_x} 不在按钮内")
        self.assertTrue(730 <= confirm_y <= 795, f"领取奖励按钮 y={confirm_y} 不在按钮内")
        giveup = view["giveup_box"]
        giveup_x = giveup.x + giveup.width / 2
        giveup_y = giveup.y + giveup.height / 2
        self.assertTrue(730 <= giveup_x <= 850, f"放弃奖励按钮 x={giveup_x} 不在按钮内")
        self.assertTrue(735 <= giveup_y <= 790, f"放弃奖励按钮 y={giveup_y} 不在按钮内")
        # 弹窗页的「领取奖励」标题/按钮不能被当成主世界交互提示
        self.assertIsNone(task._interaction_prompt(boxes, CLAIM_PROMPT_TEXT))

    def test_training_claim_success_page_recognized(self):
        task = self._claim_task()
        self.set_image(str(TRAINING_CLAIM_SUCCESS_FIXTURE))
        boxes = task.ocr(log=False)
        texts = [task._box_text(box) for box in boxes]
        self.assertTrue(training_rules.is_training_success_page(texts))
        self.assertEqual(training_rules.parse_cost(texts), 30)
        exits = [box for box in boxes if box.name == "退出历练"]
        self.assertEqual(len(exits), 1)
        exit_x = exits[0].x + exits[0].width / 2
        exit_y = exits[0].y + exits[0].height / 2
        self.assertTrue(640 <= exit_x <= 770, f"退出历练 x={exit_x} 不在按钮内")
        self.assertTrue(960 <= exit_y <= 1020, f"退出历练 y={exit_y} 不在按钮内")
        repeat = [box for box in boxes if box.name == "再来一次"]
        self.assertEqual(len(repeat), 1)
        self.assertIsNone(task._interaction_prompt(boxes, CLAIM_PROMPT_TEXT))

    def test_training_claim_fixtures_have_uid_redacted(self):
        for fixture in TRAINING_CLAIM_FIXTURES:
            self.set_image(str(fixture))
            names = [box.name for box in self.task.ocr()]
            with self.subTest(fixture=fixture.name):
                self.assertFalse(any("UID" in (name or "").upper() for name in names), names)

    def test_game_fixtures_have_uid_redacted(self):
        for fixture in (MAIN_WORLD_FIXTURE, ESC_MENU_FIXTURE, DAILY_TODO_FIXTURE,
                        DAILY_TRAINING_FIXTURE, TRAINING_POTENTIAL_FIXTURE,
                        TRAINING_TECHNIQUE_FIXTURE, TRAINING_CORE_FIXTURE,
                        TRAINING_MAP_FIXTURE, ESC_MENU_MAIL_FIXTURE, MAIL_PAGE_FIXTURE,
                        MAIL_REWARD_FIXTURE, MAIL_GRAY_FIXTURE):
            self.set_image(str(fixture))
            names = [box.name for box in self.task.ocr()]
            # ok-script 失败取证截图左下带「UID 已隐藏」隐私遮挡标注（遮挡后画上去的），不算泄露
            leaked = [name for name in names
                      if "UID" in (name or "").upper() and "已隐藏" not in (name or "")]
            with self.subTest(fixture=fixture.name):
                self.assertFalse(leaked, names)

    def _mail_task(self):
        # 邮箱领取的识别方法挂在 MailDailyTask / MailClaimMixin 上；复用同一个已初始化的测试运行时
        from ok.test import ok
        task = MailDailyTask(self.task.executor, None)
        task.feature_set = ok.feature_set
        task.after_init(executor=ok.task_executor, scene=ok.task_executor.scene)
        return task

    def test_mail_page_recognized(self):
        self.set_image(str(MAIL_PAGE_FIXTURE))
        task = self._mail_task()
        self.assertTrue(task._is_mail_page())
        self.assertFalse(task._is_esc_menu())
        claim_all = task._mail_boxes(CLAIM_ALL_TEXT)
        self.assertEqual(len(claim_all), 1)
        center_x = claim_all[0].x + claim_all[0].width / 2
        center_y = claim_all[0].y + claim_all[0].height / 2
        x, y, w, h = MAIL_CLAIM_ALL_RECT
        self.assertTrue(x <= center_x <= x + w, f"领取全部 x={center_x} 不在按钮 [{x}, {x + w}] 内")
        self.assertTrue(y <= center_y <= y + h, f"领取全部 y={center_y} 不在按钮 [{y}, {y + h}] 内")
        delete_read = task._mail_boxes("删除已读")
        self.assertEqual(len(delete_read), 1)
        center_x = delete_read[0].x + delete_read[0].width / 2
        center_y = delete_read[0].y + delete_read[0].height / 2
        x, y, w, h = MAIL_DELETE_READ_RECT
        self.assertTrue(x <= center_x <= x + w, f"删除已读 x={center_x} 不在按钮 [{x}, {x + w}] 内")
        self.assertTrue(y <= center_y <= y + h, f"删除已读 y={center_y} 不在按钮 [{y}, {y + h}] 内")
        # 右下角单封「领取」与左下「领取全部」是两个不同文案，exact 匹配不能互相命中
        single = task._mail_boxes("领取")
        self.assertEqual(len(single), 1)
        self.assertGreater(single[0].x, 1200, "单封「领取」在右下角，不能被当左下的「领取全部」")
        self.assertEqual(len(task._mail_boxes(MAIL_TITLE_TEXT)), 1)

    def test_mail_gray_fixture_recognized_and_classified(self):
        # 2026-12-30 失败取证：真 OCR 仍识别「领取全部」文字框，真像素采样判灰置；亮起夹具判亮起
        self.set_image(str(MAIL_PAGE_FIXTURE))
        lit_task = self._mail_task()
        lit_boxes = lit_task._mail_boxes(CLAIM_ALL_TEXT)
        self.assertEqual(len(lit_boxes), 1)
        lit_frame = cv2.imdecode(np.fromfile(str(MAIL_PAGE_FIXTURE), dtype=np.uint8),
                                 cv2.IMREAD_COLOR)
        self.assertEqual(classify_mail_button_frame(lit_frame, lit_boxes[0]),
                         MAIL_BUTTON_STATE_LIT)
        self.assertGreaterEqual(mail_button_bright_ratio(lit_frame, lit_boxes[0]),
                                MAIL_BUTTON_LIT_MIN_RATIO)
        self.set_image(str(MAIL_GRAY_FIXTURE))
        task = self._mail_task()
        self.assertTrue(task._is_mail_page())
        gray_boxes = task._mail_boxes(CLAIM_ALL_TEXT)
        self.assertEqual(len(gray_boxes), 1)
        center_x = gray_boxes[0].x + gray_boxes[0].width / 2
        center_y = gray_boxes[0].y + gray_boxes[0].height / 2
        x, y, w, h = MAIL_CLAIM_ALL_RECT
        self.assertTrue(x <= center_x <= x + w, f"领取全部 x={center_x} 不在按钮 [{x}, {x + w}] 内")
        self.assertTrue(y <= center_y <= y + h, f"领取全部 y={center_y} 不在按钮 [{y}, {y + h}] 内")
        gray_frame = cv2.imdecode(np.fromfile(str(MAIL_GRAY_FIXTURE), dtype=np.uint8),
                                  cv2.IMREAD_COLOR)
        self.assertEqual(classify_mail_button_frame(gray_frame, gray_boxes[0]),
                         MAIL_BUTTON_STATE_GRAY)
        gray_ratio = mail_button_bright_ratio(gray_frame, gray_boxes[0])
        self.assertLess(gray_ratio, 0.05)
        self.assertLessEqual(gray_ratio, MAIL_BUTTON_GRAY_MAX_RATIO)

    def test_esc_menu_recognized_for_mail_icon(self):
        for fixture in (ESC_MENU_FIXTURE, ESC_MENU_MAIL_FIXTURE):
            self.set_image(str(fixture))
            task = self._mail_task()
            with self.subTest(fixture=fixture.name):
                self.assertTrue(task._is_esc_menu())
                self.assertFalse(task._is_mail_page())

    def test_mail_reward_overlay_recognized(self):
        # 2026-12-17 实机：点「领取全部」后弹「已获得」浮层，盖住邮件页（页面标记不再命中）
        self.set_image(str(MAIL_REWARD_FIXTURE))
        task = self._mail_task()
        self.assertFalse(task._is_mail_page())
        self.assertFalse(task._is_esc_menu())
        rewards = task._mail_boxes_containing(CLAIM_REWARD_TEXT)
        self.assertTrue(rewards, "奖励浮层应识别到「已获得」")
        hints = task._mail_boxes_containing(CLAIM_REWARD_CLOSE_HINT)
        self.assertTrue(hints, "奖励浮层应识别到底部「点击空白区域关闭」")
        # 兜底空白点落在奖励图标与底部提示之间的空白处，不压任何 OCR 文字框
        bx = REWARD_CLOSE_BLANK_X * MAIL_REWARD_FIXTURE_WIDTH
        by = REWARD_CLOSE_BLANK_Y * MAIL_REWARD_FIXTURE_HEIGHT
        for box in task.ocr():
            inside = box.x <= bx <= box.x + box.width and box.y <= by <= box.y + box.height
            self.assertFalse(inside, f"空白兜底点 ({bx:.0f},{by:.0f}) 压到文字框 {box.name!r}")

    def test_mail_icon_ratio_lands_on_envelope_glyph(self):
        # 邮件图标底色是会变的 3D 场景（不用模板），所以用比例点；这里在两份独立实机截图上
        # 断言比例框落在信封金色轮廓上、且不碰左右相邻的相机/箱子图标
        ex, ey, ew, eh = MAIL_ENVELOPE_RECT
        for fixture in (ESC_MENU_FIXTURE, ESC_MENU_MAIL_FIXTURE):
            image = cv2.imdecode(np.fromfile(str(fixture), dtype=np.uint8), cv2.IMREAD_COLOR)
            height, width = image.shape[:2]
            x1 = int((MAIL_ICON_X - MAIL_ICON_SIZE[0] / 2) * width)
            y1 = int((MAIL_ICON_Y - MAIL_ICON_SIZE[1] / 2) * height)
            x2 = int((MAIL_ICON_X + MAIL_ICON_SIZE[0] / 2) * width)
            y2 = int((MAIL_ICON_Y + MAIL_ICON_SIZE[1] / 2) * height)
            hsv = cv2.cvtColor(image[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
            gold = float((hsv[:, :, 2] > 150).mean())
            with self.subTest(fixture=fixture.name):
                self.assertGreater(gold, 0.20, f"点击框内金色像素过少（{gold:.2f}），图标比例可能漂了")
                center_x, center_y = (x1 + x2) / 2, (y1 + y2) / 2
                self.assertTrue(ex <= center_x <= ex + ew,
                                f"点击点 x={center_x} 不在信封外框 [{ex}, {ex + ew}] 内")
                self.assertTrue(ey <= center_y <= ey + eh,
                                f"点击点 y={center_y} 不在信封外框 [{ey}, {ey + eh}] 内")
                for nx, ny, nw, nh in MAIL_NEIGHBOR_ICON_RECTS:
                    # 图标行是横排的，只需保证点击框横向不碰到左右相邻的相机/箱子
                    self.assertFalse(x1 < nx + nw and nx < x2, "邮件图标点击框不能碰到相邻图标")

    def _estate_task(self):
        # 城市地产读屏挂在 EstateDailyTask / EstateFlowMixin 上；复用同一个已初始化的测试运行时
        from ok.test import ok
        task = EstateDailyTask(self.task.executor, None)
        task.feature_set = ok.feature_set
        task.after_init(executor=ok.task_executor, scene=ok.task_executor.scene)
        return task

    def test_estate_page_templates_match_positive_and_absent_elsewhere(self):
        for fixture in ESTATE_FIXTURES:
            self.set_image(str(fixture))
            for name, (x, y, w, h) in ESTATE_FEATURE_RECTS.items():
                with self.subTest(fixture=fixture.name, feature=name):
                    box = self.task.find_one(name, threshold=0.80)
                    self.assertIsNotNone(box, f"{fixture.name} 应命中 {name}")
                    self.assertGreaterEqual(box.confidence, 0.95)
                    center_x = box.x + box.width / 2
                    center_y = box.y + box.height / 2
                    self.assertTrue(x <= center_x <= x + w, f"{name} x={center_x} 不在 [{x}, {x + w}]")
                    self.assertTrue(y <= center_y <= y + h, f"{name} y={center_y} 不在 [{y}, {y + h}]")
        for fixture in (MAIN_WORLD_FIXTURE, ESC_MENU_FIXTURE, DAILY_TODO_FIXTURE,
                        DAILY_TRAINING_FIXTURE, MAIL_PAGE_FIXTURE, MAIL_REWARD_FIXTURE):
            self.set_image(str(fixture))
            for name in ESTATE_FEATURE_RECTS:
                with self.subTest(fixture=fixture.name, feature=name):
                    self.assertIsNone(self.task.find_one(name, threshold=0.70))

    def test_estate_menu_entry_template_matches_esc_menu_only(self):
        self.set_image(str(ESC_MENU_FIXTURE))
        box = self.task.find_one(ESTATE_MENU_ENTRY_FEATURE, threshold=0.80)
        self.assertIsNotNone(box, "ESC 菜单夹具应命中地产入口模板")
        self.assertGreaterEqual(box.confidence, 0.95)
        x, y, w, h = ESTATE_MENU_ENTRY_RECT
        center_x = box.x + box.width / 2
        center_y = box.y + box.height / 2
        self.assertTrue(x <= center_x <= x + w, f"入口 x={center_x} 不在 [{x}, {x + w}]")
        self.assertTrue(y <= center_y <= y + h, f"入口 y={center_y} 不在 [{y}, {y + h}]")
        for fixture in ESTATE_FIXTURES + (MAIN_WORLD_FIXTURE, DAILY_TODO_FIXTURE, MAIL_PAGE_FIXTURE):
            self.set_image(str(fixture))
            with self.subTest(fixture=fixture.name):
                self.assertIsNone(self.task.find_one(ESTATE_MENU_ENTRY_FEATURE, threshold=0.70))

    def test_estate_ready_page_recognized(self):
        self.set_image(str(ESTATE_READY_FIXTURE))
        task = self._estate_task()
        view = task._read_estate_view()
        self.assertIsNotNone(view, "estate_ready 应读出完整视图")
        self.assertEqual(view.page, "地产")
        self.assertEqual(view.balance, (14500, 41000))
        self.assertEqual(view.amount, (19437, 0))
        self.assertEqual(view.rate, (9, 0))
        self.assertEqual(view.milestone, (100, 10000))
        self.assertFalse(view.milestone_ready)
        self.assertTrue(view.available)
        self.assertIsNone(view.cooldown)

    def test_estate_collectible_page_recognized(self):
        self.set_image(str(ESTATE_COLLECTIBLE_FIXTURE))
        task = self._estate_task()
        view = task._read_estate_view()
        self.assertIsNotNone(view, "estate_collectible 应读出完整视图")
        self.assertEqual(view.balance, (33940, 41000))
        self.assertEqual(view.amount, (77, 0))
        self.assertEqual(view.rate, (9, 0))
        self.assertFalse(view.milestone_ready)
        self.assertTrue(view.available)
        self.assertIsNone(view.cooldown)

    def test_estate_cooldown_page_recognized(self):
        self.set_image(str(ESTATE_COOLDOWN_FIXTURE))
        task = self._estate_task()
        view = task._read_estate_view()
        self.assertIsNotNone(view, "estate_cooldown 应读出完整视图")
        self.assertEqual(view.balance, (33940, 41000))
        self.assertEqual(view.amount, (5, 0))
        self.assertEqual(view.rate, (9, 0))
        self.assertFalse(view.milestone_ready)
        self.assertFalse(view.available)
        self.assertEqual(view.cooldown, 244)

    def test_estate_view_absent_on_other_pages(self):
        for fixture in (MAIN_WORLD_FIXTURE, ESC_MENU_FIXTURE, DAILY_TODO_FIXTURE,
                        MAIL_PAGE_FIXTURE, MAIL_REWARD_FIXTURE):
            self.set_image(str(fixture))
            task = self._estate_task()
            with self.subTest(fixture=fixture.name):
                self.assertIsNone(task._read_estate_view())

    def test_estate_fixtures_have_uid_redacted(self):
        for fixture in ESTATE_FIXTURES:
            self.set_image(str(fixture))
            names = [box.name for box in self.task.ocr()]
            with self.subTest(fixture=fixture.name):
                self.assertFalse(any("UID" in (name or "").upper() for name in names), names)

    # ---------------- 商城月度采购（2026-12-20 实机夹具） ----------------

    def _mall_task(self):
        # 商城读屏挂在 MallMonthlyTask / MallFlowMixin 上；复用同一个已初始化的测试运行时
        from ok.test import ok
        task = MallMonthlyTask(self.task.executor, None)
        task.feature_set = ok.feature_set
        task.after_init(executor=ok.task_executor, scene=ok.task_executor.scene)
        return task

    @staticmethod
    def _center_in_rect(box, rect):
        x, y, w, h = rect
        cx = box.x + box.width / 2
        cy = box.y + box.height / 2
        return x <= cx <= x + w and y <= cy <= y + h

    def test_mall_fixtures_have_private_regions_redacted(self):
        for fixture in MALL_FIXTURES:
            self.set_image(str(fixture))
            boxes = self.task.ocr() or []
            names = [str(box.name or "") for box in boxes]
            height, width = self.task.frame.shape[:2]
            sx, sy = width / 1920.0, height / 1080.0
            bx1, by1, bx2, by2 = (v for v in (
                MALL_PRIVACY_MASK_REGION[0] * sx, MALL_PRIVACY_MASK_REGION[1] * sy,
                MALL_PRIVACY_MASK_REGION[2] * sx, MALL_PRIVACY_MASK_REGION[3] * sy))
            ax1, ay1, ax2, ay2 = (v for v in (
                MALL_ESC_AVATAR_MASK_REGION[0] * sx, MALL_ESC_AVATAR_MASK_REGION[1] * sy,
                MALL_ESC_AVATAR_MASK_REGION[2] * sx, MALL_ESC_AVATAR_MASK_REGION[3] * sy))
            with self.subTest(fixture=fixture.name):
                self.assertFalse(any("UID" in name.upper() for name in names), names)
                for box in boxes:
                    cx = box.x + box.width / 2
                    cy = box.y + box.height / 2
                    self.assertFalse(bx1 <= cx <= bx2 and by1 <= cy <= by2,
                                     f"左下脱敏区仍识别到文字 {box.name!r}")
                    if fixture == MALL_ESC_MENU_FIXTURE:
                        self.assertFalse(ax1 <= cx <= ax2 and ay1 <= cy <= ay2,
                                         f"头像/昵称脱敏区仍识别到文字 {box.name!r}")

    def test_mall_esc_menu_entry_and_home_shell_recognized(self):
        self.set_image(str(MALL_ESC_MENU_FIXTURE))
        task = self._mall_task()
        boxes = self.task.ocr() or []
        entry = task._find_mall_menu_entry_box(boxes, task.frame)
        self.assertIsNotNone(entry, "ESC 菜单实机夹具应识别到「商城」入口")
        self.assertEqual(task._mall_compact(entry), "商城")
        self.assertTrue(self._center_in_rect(entry, MALL_MENU_ENTRY_RECT),
                        f"商城入口中心不在按钮内: {entry}")
        self.assertFalse(task._is_mall_shell(boxes))
        self.set_image(str(MALL_HOME_FIXTURE))
        boxes = self.task.ocr() or []
        self.assertTrue(task._is_mall_shell(boxes), "商城首页应同时识别到商城/思绪兑换")
        self.assertFalse(task._is_thought_exchange_page(boxes))
        sidebar = task._find_thought_exchange_entry_box(boxes, task.frame)
        self.assertIsNotNone(sidebar, "商城页左侧应识别到「思绪兑换」入口")
        self.assertEqual(task._mall_compact(sidebar), THOUGHT_EXCHANGE_TEXT)
        self.assertTrue(self._center_in_rect(sidebar, MALL_SIDEBAR_ENTRY_RECT),
                        f"思绪兑换入口中心不在左栏内: {sidebar}")
        self.assertIsNone(task._find_mall_menu_entry_box(boxes, task.frame))

    def test_mall_thought_tabs_classified_by_unique_items_only(self):
        self.set_image(str(MALL_THOUGHT_SHARDS_FIXTURE))
        task = self._mall_task()
        boxes = self.task.ocr() or []
        self.assertTrue(task._is_thought_exchange_page(boxes))
        tab, gravel_hits, shards_hits = task._thought_tab_state(boxes)
        self.assertEqual(tab, "shards")
        self.assertEqual(gravel_hits, 0)
        self.assertGreaterEqual(shards_hits, 2)
        gravel_tab = task._find_thought_gravel_tab_box(boxes, task.frame)
        self.assertIsNotNone(gravel_tab, "思维碎片页应识别到「思维砂砾」页签文字")
        self.assertEqual(task._mall_compact(gravel_tab), THOUGHT_GRAVEL_TEXT)
        self.assertTrue(self._center_in_rect(gravel_tab, MALL_GRAVEL_TAB_RECT),
                        f"思维砂砾页签中心不在页签上: {gravel_tab}")
        self.set_image(str(MALL_THOUGHT_GRAVEL_FIXTURE))
        boxes = self.task.ocr() or []
        self.assertTrue(task._is_thought_exchange_page(boxes))
        tab, gravel_hits, shards_hits = task._thought_tab_state(boxes)
        self.assertEqual(tab, "gravel")
        self.assertGreaterEqual(gravel_hits, 2)
        self.assertEqual(shards_hits, 0)
        for name in ("审视弹", "解谜弹"):
            with self.subTest(item=name):
                item_box = task._find_item_box(boxes, name, task.frame)
                self.assertIsNotNone(item_box, f"思维砂砾页应识别到「{name}」商品卡片")
                cx = item_box.x + item_box.width / 2
                cy = item_box.y + item_box.height / 2
                self.assertTrue(330 <= cx <= 620 and 440 <= cy <= 490,
                                f"{name} 卡片中心异常: {item_box}")
        # 两张页面的独有物品不能串页：碎片页夹具里不应出现任何砂砾页独有物品，反之亦然
        self.assertIn("《万物研究》入门篇", [box.name for box in boxes])
        self.set_image(str(MALL_THOUGHT_SHARDS_FIXTURE))
        shards_boxes = self.task.ocr() or []
        self.assertNotIn("《万物研究》入门篇", [box.name for box in shards_boxes])
        self.assertIn("镜中你我之谜", [box.name for box in shards_boxes])

    def test_mall_dialogs_parse_quantity_limit_cost_and_balance(self):
        self.set_image(str(MALL_AUDIT_DIALOG_FIXTURE))
        task = self._mall_task()
        view = task._read_mall_dialog(task.frame)
        self.assertIsNotNone(view)
        self.assertTrue(view.complete, view)
        self.assertEqual(task._mall_compact(view.item_name), "审视弹")
        self.assertEqual(view.quantity, 5)
        self.assertEqual((view.limit_remaining, view.limit_total), (5, 5))
        self.assertEqual(view.slider_max, 5)
        self.assertEqual(view.cost, 300)
        self.assertEqual(view.balance, 1665)
        self.assertEqual(view.max_quantity, 5)
        self.assertEqual(task._mall_compact(view.confirm_box), CONFIRM_TEXT)
        self.assertEqual(task._mall_compact(view.cancel_box), CANCEL_TEXT)
        self.assertTrue(self._center_in_rect(view.confirm_box, MALL_CONFIRM_RECT))
        self.assertTrue(self._center_in_rect(view.cancel_box, MALL_CANCEL_RECT))
        self.assertTrue(any(task._mall_compact(box) == ITEM_DETAIL_TITLE_TEXT
                            for box in self.task.ocr() or []))
        self.set_image(str(MALL_PUZZLE_DIALOG_FIXTURE))
        view = task._read_mall_dialog(task.frame)
        self.assertIsNotNone(view)
        self.assertTrue(view.complete, view)
        self.assertEqual(task._mall_compact(view.item_name), "解谜弹")
        self.assertEqual(view.quantity, 1)
        self.assertEqual((view.limit_remaining, view.limit_total), (5, 5))
        self.assertEqual(view.slider_max, 5)
        self.assertEqual(view.cost, 60)
        self.assertEqual(view.balance, 1665)
        self.assertEqual(view.max_quantity, 5)
        self.set_image(str(MALL_THOUGHT_GRAVEL_FIXTURE))
        self.assertIsNone(task._read_mall_dialog(task.frame))

    def test_mall_plus_template_matches_both_dialogs_and_absent_elsewhere(self):
        for fixture in (MALL_PUZZLE_DIALOG_FIXTURE, MALL_AUDIT_DIALOG_FIXTURE):
            self.set_image(str(fixture))
            box = self.task.find_one(MALL_PLUS_FEATURE, threshold=0.80)
            with self.subTest(fixture=fixture.name):
                self.assertIsNotNone(box, f"{fixture.name} 应命中加号按钮模板")
                self.assertEqual(box.name, MALL_PLUS_FEATURE)
                self.assertTrue(self._center_in_rect(box, MALL_QUANTITY_PLUS_RECT),
                                f"加号按钮中心异常: {box}")
        for fixture in (MALL_ESC_MENU_FIXTURE, MALL_HOME_FIXTURE, MALL_THOUGHT_SHARDS_FIXTURE,
                        MALL_THOUGHT_GRAVEL_FIXTURE, MALL_REWARD_AUDIT_FIXTURE,
                        MAIN_WORLD_FIXTURE, ESC_MENU_FIXTURE):
            self.set_image(str(fixture))
            with self.subTest(fixture=fixture.name):
                self.assertIsNone(self.task.find_one(MALL_PLUS_FEATURE, threshold=0.80))

    def test_mall_reward_overlay_and_close_hint_recognized(self):
        self.set_image(str(MALL_REWARD_AUDIT_FIXTURE))
        task = self._mall_task()
        boxes = self.task.ocr() or []
        self.assertTrue(task._is_reward_overlay(boxes),
                        "已获得浮层需同时识别到已获得/点击空白区域关闭")
        self.assertTrue(any(REWARD_OVERLAY_TEXT == task._mall_compact(box)
                            for box in boxes))
        self.assertEqual(task._read_reward_count(boxes, task.frame), 5)
        hints = [box for box in boxes if REWARD_CLOSE_HINT in task._mall_compact(box)]
        self.assertEqual(len(hints), 1)
        self.assertTrue(self._center_in_rect(hints[0], MALL_REWARD_HINT_RECT),
                        f"关闭提示中心异常: {hints[0]}")
        for fixture in (MALL_ESC_MENU_FIXTURE, MALL_HOME_FIXTURE,
                        MALL_THOUGHT_SHARDS_FIXTURE, MALL_THOUGHT_GRAVEL_FIXTURE,
                        MALL_AUDIT_DIALOG_FIXTURE, MALL_PUZZLE_DIALOG_FIXTURE):
            self.set_image(str(fixture))
            with self.subTest(fixture=fixture.name):
                self.assertFalse(task._is_reward_overlay(self.task.ocr() or []))

    def _auto_combat_task(self):
        # 自动战斗入战模板读取挂在 AutoCombatTask / BaseCombatTask 上；复用同一个已初始化的测试运行时
        from ok.test import ok
        task = AutoCombatTask(self.task.executor, None)
        task.feature_set = ok.feature_set
        task.after_init(executor=ok.task_executor, scene=ok.task_executor.scene)
        # 固定用默认取证特征（配置目录已隔离到 .temp，这里的赋值只落盘到测试临时配置）
        task.config["Combat Features"] = ",".join(DEFAULT_COMBAT_FEATURE_NAMES)
        task.config["Combat Feature Threshold"] = 0.7
        task.config["Execute Prompt Feature"] = EXECUTE_PROMPT_FEATURE
        return task

    def test_combat_hud_features_match_combat_fixture(self):
        self.set_image(str(COMBAT_HUD_FIXTURE))
        task = self._auto_combat_task()
        for name in DEFAULT_COMBAT_FEATURE_NAMES:
            with self.subTest(feature=name):
                box = task.find_one(name, threshold=0.70)
                self.assertIsNotNone(box, f"战斗 HUD 夹具应命中 {name}")
                self.assertGreaterEqual(box.confidence, 0.80)
        self.assertTrue(task.in_combat())

    def test_live_combat_hud_fixtures_are_in_combat(self):
        """实机战斗 HUD 切人/掉血/满弹/满能量/力竭/处决提示状态都必须判战斗中（2026-12-28 停手回归）。"""
        for fixture in LIVE_COMBAT_HUD_FIXTURES:
            self.set_image(str(fixture))
            task = self._auto_combat_task()
            with self.subTest(fixture=fixture.name):
                box = task.find_one(COMBAT_HUD_E_KEY_FEATURE, threshold=0.70)
                self.assertIsNotNone(box, f"实机战斗帧应命中 E 键帽特征: {fixture.name}")
                self.assertGreaterEqual(box.confidence, 0.90)
                self.assertTrue(task.in_combat(), f"实机战斗帧应判定入战: {fixture.name}")

    def test_combat_evidence_frames_are_in_combat(self):
        # 四个红黄闪光帧与蓝光圈帧都是战斗态（玩家血条/菱形/E 图标任一命中即入战）
        for fixture in COMBAT_POSITIVE_FIXTURES:
            self.set_image(str(fixture))
            task = self._auto_combat_task()
            with self.subTest(fixture=fixture.name):
                self.assertTrue(task.in_combat(), f"战斗帧应判定入战: {fixture.name}")

    def test_combat_features_absent_on_out_of_combat_and_main_world(self):
        # main_world 是白天亮天空场景：不能数白像素，必须靠模板匹配全部拒绝
        for fixture in (COMBAT_OUT_OF_COMBAT_FIXTURE, MAIN_WORLD_FIXTURE):
            self.set_image(str(fixture))
            task = self._auto_combat_task()
            for name in DEFAULT_COMBAT_FEATURE_NAMES:
                with self.subTest(fixture=fixture.name, feature=name):
                    self.assertIsNone(task.find_one(name, threshold=0.70))
            with self.subTest(fixture=fixture.name):
                self.assertFalse(task.in_combat())

    def test_combat_e_key_absent_on_non_combat_pages(self):
        # E 键帽只在战斗 HUD 出现：ESC 菜单/待办/历练交互提示/沙漏领奖提示都不能判入战
        for fixture in (
            COMBAT_OUT_OF_COMBAT_FIXTURE, MAIN_WORLD_FIXTURE, ESC_MENU_FIXTURE, DAILY_TODO_FIXTURE,
            TRAINING_OPEN_PROMPT_FIXTURE, TRAINING_CLAIM_PROMPT_FIXTURE,
        ):
            self.set_image(str(fixture))
            task = self._auto_combat_task()
            with self.subTest(fixture=fixture.name):
                self.assertIsNone(task.find_one(COMBAT_HUD_E_KEY_FEATURE, threshold=0.70))
                self.assertFalse(task.in_combat())

    def test_combat_fixtures_have_uid_redacted(self):
        for fixture in COMBAT_EVIDENCE_FIXTURES:
            self.set_image(str(fixture))
            names = [box.name for box in self.task.ocr()]
            with self.subTest(fixture=fixture.name):
                self.assertFalse(any("UID" in (name or "").upper() for name in names), names)

    def _party_task(self):
        from tasks.combat import char_registry
        # 同进程先跑 tests.test_combat（clear_characters）时内置角色注册表可能为空：
        # 按产品首次加载路径重新注册内置角色，避免测试顺序依赖
        if not char_registry.character_names():
            char_registry._builtin_loaded = False
            char_registry.load_builtin_characters()
        task = self._auto_combat_task()
        task._slot_char_memory = ["char_detective", "char_lorin", "char_afu", "char_cordelia"]
        return task

    def test_exhausted_party_fixture_badge_and_team_state(self):
        # 2026-12-31：阵亡判据改为「头像灰度 + 外圈红弧」后，4 号考狄莱判阵亡（无数字角标），
        # 1 号侦探只有红色描边、头像仍是彩色 → 不算阵亡，角标 1 仍可见；当前位 = 2 号劳伦。
        self.set_image(str(PARTY_EXHAUSTED_FIXTURE))
        task = self._party_task()
        self.assertEqual(
            [task._slot_badge_visible_for(index, task.char_box(index)) for index in range(4)],
            [True, False, True, False],
            "数字角标模板：1/3 可见；2 号当前位无角标；4 号阵亡无角标",
        )
        self.assertEqual(task.get_downed_slots(), [3])
        in_team, current_index, count = task.get_team_state()
        self.assertTrue(in_team)
        self.assertEqual(current_index, 1)
        self.assertEqual(count, 4)
        self.assertTrue(task.load_chars())

    def test_downed_1231_fixture_team_state_and_down_detection(self):
        # 2026-12-31 使用者实机截图：3 号槽位头像变灰 + 右侧红弧、无数字角标 → 判阵亡；
        # 当前位是 1 号侦探（无角标），不能因为 3 号同样无角标就误判成当前位。
        self.set_image(str(PARTY_DOWNED_1231_FIXTURE))
        task = self._party_task()
        self.assertEqual(task.get_downed_slots(), [2])
        self.assertTrue(task.is_char_downed(2))
        self.assertFalse(task.is_char_downed(0))
        # 1 号当前位无角标、2 号角标可见、3 号阵亡无角标（4 号本帧角标模板仅 0.47 未达阈值，
        # 无角标候选为 0/3 号；3 号已按阵亡排除，再按角标最低置信度 0.36 对 0.47 判 0 号当前位）
        self.assertFalse(task._slot_badge_visible_for(0, task.char_box(0)))
        self.assertTrue(task._slot_badge_visible_for(1, task.char_box(1)))
        self.assertFalse(task._slot_badge_visible_for(2, task.char_box(2)))
        in_team, current_index, count = task.get_team_state()
        self.assertTrue(in_team)
        self.assertEqual(current_index, 0)
        self.assertEqual(count, 4)
        self.assertTrue(task.load_chars())

    def test_downed_1231_fixture_has_uid_redacted(self):
        self.set_image(str(PARTY_DOWNED_1231_FIXTURE))
        names = [box.name for box in self.task.ocr()]
        self.assertFalse(any("UID" in (name or "").upper() for name in names), names)

    def test_party_badge_digit_templates_and_current_detection(self):
        for fixture, expected_current in (
            (PARTY_HUD_FIXTURE, 0),
            (FULL_AMMO_HUD_FIXTURE, 0),
        ):
            self.set_image(str(fixture))
            task = self._party_task()
            with self.subTest(fixture=fixture.name):
                in_team, current_index, count = task.get_team_state()
                self.assertTrue(in_team)
                self.assertEqual(current_index, expected_current)
                self.assertEqual(count, 4)
                # 当前位 1 号无角标；2/3/4 号各自数字角标模板命中
                self.assertFalse(task._slot_badge_visible_for(0, task.char_box(0)))
                for index in (1, 2, 3):
                    self.assertTrue(
                        task._slot_badge_visible_for(index, task.char_box(index)),
                        f"{fixture.name} 槽位 {index} 数字角标应命中",
                    )

    def test_exhausted_fixture_has_uid_redacted(self):
        self.set_image(str(PARTY_EXHAUSTED_FIXTURE))
        names = [box.name for box in self.task.ocr()]
        self.assertFalse(any("UID" in (name or "").upper() for name in names), names)

    def test_firtho_and_cynthia_avatars_match_party_hud_firtho_fixture(self):
        self.set_image(str(PARTY_HUD_FIRTHO_FIXTURE))
        task = self._party_task()
        cases = (
            ("char_firtho", 3, PARTY_HUD_FIRTHO_RECT, "法索"),
            ("char_cynthia_ii", 2, PARTY_HUD_CYNTHIA_RECT, "馨西亚二世"),
        )
        for name, slot, (x, y, w, h), label in cases:
            with self.subTest(feature=name):
                box = task.find_one(name, box=task.char_box(slot), threshold=0.70)
                self.assertIsNotNone(box, f"2026-12-20 实机轮盘 {slot + 1} 号位应命中 {name}")
                self.assertEqual(box.name, name)
                self.assertGreaterEqual(box.confidence, 0.90)
                center_x = box.x + box.width / 2
                center_y = box.y + box.height / 2
                self.assertTrue(x <= center_x <= x + w, f"{label}命中 x={center_x} 不在 [{x}, {x + w}]")
                self.assertTrue(y <= center_y <= y + h, f"{label}命中 y={center_y} 不在 [{y}, {y + h}]")
        self.assertIsNotNone(task.find_one("char_detective", box=task.char_box(0), threshold=0.70))
        self.assertIsNotNone(task.find_one("char_lorin", box=task.char_box(1), threshold=0.70))
        self.assertIsNone(task.find_one("char_afu", box=task.char_box(2), threshold=0.70),
                          "3 号位馨西亚二世不应误报阿芙")
        self.assertIsNone(task.find_one("char_cordelia", box=task.char_box(3), threshold=0.70),
                          "4 号位法索不应误报考狄莱")

    def test_new_avatar_templates_absent_on_old_party_fixtures(self):
        cases = (("char_firtho", 3), ("char_cynthia_ii", 2))
        for fixture in (
            PARTY_HUD_FIXTURE, PARTY_EXHAUSTED_FIXTURE,
            FULL_AMMO_HUD_FIXTURE, ENERGY_FULL_HUD_FIXTURE, MAIN_WORLD_FIXTURE,
        ):
            self.set_image(str(fixture))
            task = self._party_task()
            for name, slot in cases:
                with self.subTest(fixture=fixture.name, feature=name):
                    self.assertIsNone(
                        task.find_one(name, box=task.char_box(slot), threshold=0.70),
                        f"{fixture.name} {slot + 1} 号槽位不应误报 {name}",
                    )

    def test_firtho_fixture_team_state_recognizes_all_four_slots(self):
        self.set_image(str(PARTY_HUD_FIRTHO_FIXTURE))
        task = self._party_task()
        task._slot_char_memory = [None] * 4
        in_team, current_index, count = task.get_team_state()
        self.assertTrue(in_team)
        self.assertEqual(current_index, 0)
        self.assertEqual(count, 4)
        self.assertEqual(
            task._slot_char_memory,
            ["char_detective", "char_lorin", "char_cynthia_ii", "char_firtho"],
            "2026-12-20 轮盘四槽位应分别认入侦探/劳伦/馨西亚二世/法索",
        )
        self.assertTrue(task.load_chars())
        self.assertEqual(type(task.chars[2]).__name__, "CynthiaII")
        self.assertEqual(task.chars[2].char_name, "char_cynthia_ii")
        self.assertEqual(type(task.chars[3]).__name__, "Firtho")
        self.assertEqual(task.chars[3].char_name, "char_firtho")

    def test_party_hud_firtho_fixture_has_uid_redacted(self):
        self.set_image(str(PARTY_HUD_FIRTHO_FIXTURE))
        names = [box.name for box in self.task.ocr()]
        self.assertFalse(any("UID" in (name or "").upper() for name in names), names)

    def test_cinderella_and_gratia_avatars_match_party_hud_cinderella_fixture(self):
        self.set_image(str(PARTY_HUD_CINDERELLA_FIXTURE))
        task = self._party_task()
        cases = (
            ("char_cinderella", 0, PARTY_HUD_CINDERELLA_RECT, "灰姑娘"),
            ("char_gratia", 3, PARTY_HUD_GRATIA_RECT, "库拉蒂"),
        )
        for name, slot, (x, y, w, h), label in cases:
            with self.subTest(feature=name):
                box = task.find_one(name, box=task.char_box(slot), threshold=0.70)
                self.assertIsNotNone(box, f"2026-12-26 实机轮盘 {slot + 1} 号位应命中 {name}")
                self.assertEqual(box.name, name)
                self.assertGreaterEqual(box.confidence, 0.90)
                center_x = box.x + box.width / 2
                center_y = box.y + box.height / 2
                self.assertTrue(x <= center_x <= x + w, f"{label}命中 x={center_x} 不在 [{x}, {x + w}]")
                self.assertTrue(y <= center_y <= y + h, f"{label}命中 y={center_y} 不在 [{y}, {y + h}]")
        self.assertIsNotNone(task.find_one("char_cordelia", box=task.char_box(1), threshold=0.70))
        self.assertIsNotNone(task.find_one("char_cynthia_ii", box=task.char_box(2), threshold=0.70))
        self.assertIsNone(task.find_one("char_detective", box=task.char_box(0), threshold=0.70),
                          "1 号位灰姑娘不应误报侦探")
        self.assertIsNone(task.find_one("char_firtho", box=task.char_box(3), threshold=0.70),
                          "4 号位库拉蒂不应误报法索")

    def test_cinderella_and_gratia_match_independent_combat_frame_and_degraded_variants(self):
        # 独立正样本：公测实战视频帧（1 号位非当前位=库拉蒂，4 号位当前位=灰姑娘），跨槽位/跨亮度仍命中
        self.set_image(str(CINDERELLA_GRATIA_VIDEO_POSITIVE))
        task = self._party_task()
        gratia_box = task.find_one("char_gratia", box=task.char_box(0), threshold=0.70)
        self.assertIsNotNone(gratia_box, "独立视频帧 1 号位应命中库拉蒂")
        self.assertGreaterEqual(gratia_box.confidence, 0.80)
        cind_box = task.find_one("char_cinderella", box=task.char_box(3), threshold=0.70)
        self.assertIsNotNone(cind_box, "独立视频帧 4 号位应命中灰姑娘")
        self.assertGreaterEqual(cind_box.confidence, 0.75)

        # 退化帧（720p 缩放 + 3x3 模糊）回归
        from ok import Box
        from tasks.combat.base_task import PARTY_SLOT_BOXES, PARTY_SLOT_REFERENCE_SIZE

        self.set_image(str(PARTY_HUD_CINDERELLA_FIXTURE))
        task = self._party_task()
        base = cv2.imread(str(PARTY_HUD_CINDERELLA_FIXTURE))
        rw, rh = PARTY_SLOT_REFERENCE_SIZE
        variants = (
            ("1280x720", cv2.resize(base, (1280, 720), interpolation=cv2.INTER_AREA)),
            ("blur3x3", cv2.GaussianBlur(base, (3, 3), 0)),
        )
        for label, image in variants:
            task.executor.feature_set.check_size(image)
            h, w = image.shape[:2]
            for name, slot in (("char_cinderella", 0), ("char_gratia", 3)):
                with self.subTest(variant=label, feature=name):
                    bx, by, bw, bh = PARTY_SLOT_BOXES[slot]
                    scaled_box = Box(
                        int(bx * w / rw),
                        int(by * h / rh),
                        int(bw * w / rw),
                        int(bh * h / rh),
                    )
                    box = task.find_one(name, box=scaled_box, frame=image, threshold=0.70)
                    self.assertIsNotNone(box, f"{label} 退化帧应命中 {name}")

    def test_cinderella_and_gratia_absent_on_other_party_fixtures(self):
        for fixture in (
            PARTY_HUD_FIXTURE, PARTY_HUD_FIRTHO_FIXTURE, PARTY_EXHAUSTED_FIXTURE,
            FULL_AMMO_HUD_FIXTURE, ENERGY_FULL_HUD_FIXTURE, MAIN_WORLD_FIXTURE, ESC_MENU_FIXTURE,
        ):
            self.set_image(str(fixture))
            task = self._party_task()
            for name in ("char_cinderella", "char_gratia"):
                for slot in range(4):
                    with self.subTest(fixture=fixture.name, feature=name, slot=slot):
                        self.assertIsNone(
                            task.find_one(name, box=task.char_box(slot), threshold=0.70),
                            f"{fixture.name} {slot + 1} 号槽位不应误报 {name}",
                        )

    def test_cinderella_fixture_team_state_recognizes_all_four_slots(self):
        self.set_image(str(PARTY_HUD_CINDERELLA_FIXTURE))
        task = self._party_task()
        task._slot_char_memory = [None] * 4
        in_team, current_index, count = task.get_team_state()
        self.assertTrue(in_team)
        self.assertEqual(current_index, 0)
        self.assertEqual(count, 4)
        self.assertEqual(
            task._slot_char_memory,
            ["char_cinderella", "char_cordelia", "char_cynthia_ii", "char_gratia"],
            "2026-12-26 轮盘四槽位应分别认入灰姑娘/考狄莱/馨西亚二世/库拉蒂",
        )
        self.assertTrue(task.load_chars())
        self.assertEqual(
            [type(char).__name__ for char in task.chars],
            ["Cinderella", "Cordelia", "CynthiaII", "Gratia"],
        )
        self.assertEqual(task.chars[0].char_type, CharType.MAIN_DPS)
        self.assertEqual(task.chars[3].char_type, CharType.HEALER)

    def test_party_hud_cinderella_fixture_has_uid_redacted(self):
        self.set_image(str(PARTY_HUD_CINDERELLA_FIXTURE))
        names = [box.name for box in self.task.ocr()]
        self.assertFalse(any("UID" in (name or "").upper() for name in names), names)

    def test_full_ammo_feature_matches_full_ammo_hud(self):
        self.set_image(str(FULL_AMMO_HUD_FIXTURE))
        task = self._auto_combat_task()
        box = task.find_one(FULL_AMMO_FEATURE, threshold=0.70)
        self.assertIsNotNone(box, "满弹药 HUD 帧应命中 combat_player_ammo_full")
        self.assertGreaterEqual(box.confidence, 0.95)
        x, y, w, h = FULL_AMMO_RECT
        center_x = box.x + box.width / 2
        center_y = box.y + box.height / 2
        self.assertTrue(x <= center_x <= x + w, f"满弹药命中 x={center_x} 不在 [{x}, {x + w}]")
        self.assertTrue(y <= center_y <= y + h, f"满弹药命中 y={center_y} 不在 [{y}, {y + h}]")
        self.assertTrue(task.is_player_ammo_full(), "满弹药帧 is_player_ammo_full 应为 True")
        self.assertTrue(task.in_combat(), "满弹药帧的血条/弹药菱形仍应判入战")

    def test_full_ammo_feature_matches_training_combat_frame(self):
        # 独立正样本：2026-12-16 清体力进入副本的 HUD 帧（1920x1080，另一背景/血量，六格弹药同样全亮）
        self.set_image(str(TRAINING_COMBAT_FIXTURE))
        task = self._auto_combat_task()
        box = task.find_one(FULL_AMMO_FEATURE, threshold=0.70)
        self.assertIsNotNone(box, "副本内 HUD 帧的六格满弹药也应命中 combat_player_ammo_full")
        self.assertGreaterEqual(box.confidence, 0.95)
        self.assertTrue(task.is_player_ammo_full())

    def test_full_ammo_feature_absent_on_partial_ammo_and_non_combat(self):
        # combat_hud.png 是视频里的 2/6 弹药（只有前两格亮），半能量帧是 4/6；脱战/主世界没有战斗 HUD
        for fixture in (
            COMBAT_HUD_FIXTURE,
            ENERGY_PARTIAL_HUD_FIXTURE,
            ENERGY_FULL_HUD_FIXTURE,
            COMBAT_OUT_OF_COMBAT_FIXTURE,
            MAIN_WORLD_FIXTURE,
        ):
            self.set_image(str(fixture))
            task = self._auto_combat_task()
            with self.subTest(fixture=fixture.name):
                self.assertIsNone(task.find_one(FULL_AMMO_FEATURE, threshold=0.70))
                self.assertFalse(task.is_player_ammo_full())

    def test_full_ammo_hud_fixture_has_uid_redacted(self):
        self.set_image(str(FULL_AMMO_HUD_FIXTURE))
        names = [box.name for box in self.task.ocr()]
        self.assertFalse(any("UID" in (name or "").upper() for name in names), names)

    def test_bullet_count_reads_lit_ammo_icons_in_hud_fixtures(self):
        # 2026-12-19 使用者口径：亮着的子弹图标数就是剩余子弹数；实机帧分别 6/6、2/6、4/6
        cases = (
            (FULL_AMMO_HUD_FIXTURE, 6),
            (TRAINING_COMBAT_FIXTURE, 6),
            (COMBAT_HUD_FIXTURE, 2),
            (ENERGY_FULL_HUD_FIXTURE, 2),
            (ENERGY_PARTIAL_HUD_FIXTURE, 4),
            (COMBAT_OUT_OF_COMBAT_FIXTURE, 0),
            (MAIN_WORLD_FIXTURE, 0),
        )
        for fixture, expected in cases:
            with self.subTest(fixture=fixture.name):
                self.set_image(str(fixture))
                task = self._auto_combat_task()
                self.assertEqual(task.get_player_ammo_count(), expected)

    def test_energy_full_feature_matches_energy_full_hud(self):
        self.set_image(str(ENERGY_FULL_HUD_FIXTURE))
        task = self._auto_combat_task()
        box = task.find_one(ENERGY_FULL_FEATURE, threshold=0.70)
        self.assertIsNotNone(box, "满能量条 HUD 帧应命中 combat_player_energy_full")
        self.assertGreaterEqual(box.confidence, 0.95)
        x, y, w, h = ENERGY_FULL_RECT
        center_x = box.x + box.width / 2
        center_y = box.y + box.height / 2
        self.assertTrue(x <= center_x <= x + w, f"满能量命中 x={center_x} 不在 [{x}, {x + w}]")
        self.assertTrue(y <= center_y <= y + h, f"满能量命中 y={center_y} 不在 [{y}, {y + h}]")
        self.assertTrue(task.is_player_energy_full(), "满能量条帧 is_player_energy_full 应为 True")
        self.assertTrue(task.in_combat(), "满能量条帧的血条/弹药菱形仍应判入战")
        self.assertFalse(task.is_player_ammo_full(), "满能量帧只有 2/6 弹药，不能当满弹药")

    def test_energy_full_feature_matches_video_full_energy_frame(self):
        # 独立正样本：公测视频帧 combat_hud.png（1920x1080）也是满能量条 + E 上方 HOLD，但只有 2/6 弹药
        self.set_image(str(COMBAT_HUD_FIXTURE))
        task = self._auto_combat_task()
        box = task.find_one(ENERGY_FULL_FEATURE, threshold=0.70)
        self.assertIsNotNone(box, "视频满能量帧也应命中 combat_player_energy_full")
        self.assertGreaterEqual(box.confidence, 0.70)
        self.assertTrue(task.is_player_energy_full())

    def test_execute_prompt_detected_on_live_fixture(self):
        self.set_image(str(EXECUTE_PROMPT_FIXTURE))
        task = self._auto_combat_task()
        box = task.find_execute_prompt()
        self.assertIsNotNone(box, "实机截图应识别到 F 键帽 + 红白圆环处决提示")
        self.assertEqual(box.name, EXECUTE_PROMPT_FEATURE)
        self.assertGreaterEqual(box.confidence, 0.95)
        x, y, w, h = EXECUTE_PROMPT_RECT
        center_x = box.x + box.width / 2
        center_y = box.y + box.height / 2
        self.assertTrue(x <= center_x <= x + w, f"处决提示命中 x={center_x} 不在 [{x}, {x + w}]")
        self.assertTrue(y <= center_y <= y + h, f"处决提示命中 y={center_y} 不在 [{y}, {y + h}]")
        self.assertTrue(task.is_execute_prompt_visible())

    def test_execute_prompt_detected_on_video_positive_frames(self):
        for fixture, (match_x, match_y) in EXECUTE_PROMPT_VIDEO_POSITIVES:
            self.set_image(str(fixture))
            task = self._auto_combat_task()
            with self.subTest(fixture=fixture.name):
                box = task.find_execute_prompt()
                self.assertIsNotNone(box, f"{fixture.name} 视频帧应识别到处决提示")
                self.assertGreaterEqual(box.confidence, 0.70)
                self.assertLessEqual(abs(box.x - match_x), 2, f"命中 x={box.x} 偏离 {match_x}")
                self.assertLessEqual(abs(box.y - match_y), 2, f"命中 y={box.y} 偏离 {match_y}")
                self.assertTrue(task.is_execute_prompt_visible())

    def test_execute_prompt_absent_on_negative_fixtures(self):
        for fixture in EXECUTE_PROMPT_NEGATIVE_FIXTURES:
            self.set_image(str(fixture))
            task = self._auto_combat_task()
            with self.subTest(fixture=fixture.name):
                self.assertIsNone(task.find_execute_prompt(), f"{fixture.name} 不应误报处决提示")
                self.assertFalse(task.is_execute_prompt_visible())

    def test_execute_prompt_recognized_on_scaled_and_blurred_frames(self):
        self.set_image(str(EXECUTE_PROMPT_FIXTURE))
        task = self._auto_combat_task()
        base = cv2.imread(str(EXECUTE_PROMPT_FIXTURE))
        variants = (
            ("1280x720", cv2.resize(base, (1280, 720), interpolation=cv2.INTER_AREA)),
            ("blur3x3", cv2.GaussianBlur(base, (3, 3), 0)),
        )
        for label, image in variants:
            with self.subTest(variant=label):
                task.executor.feature_set.check_size(image)
                box = task.find_execute_prompt(frame=image)
                self.assertIsNotNone(box, f"{label} 退化帧仍应识别到处决提示")
                self.assertGreaterEqual(box.confidence, 0.70)

    def test_execute_prompt_feature_config_and_robust_fallback_disabled(self):
        self.set_image(str(EXECUTE_PROMPT_FIXTURE))
        task = self._auto_combat_task()
        # 任务配置会持久化（测试配置目录已隔离到 .temp）：改值前仍登记恢复，保持用例间清洁
        original_feature = task.config.get("Execute Prompt Feature", EXECUTE_PROMPT_FEATURE)
        self.addCleanup(lambda: task.config.__setitem__("Execute Prompt Feature", original_feature))
        task.config["Execute Prompt Feature"] = ""
        self.assertFalse(task.is_execute_prompt_visible())
        # 未注册模板名保守返回 None；只告警一次，不打断战斗
        task.config["Execute Prompt Feature"] = "missing_execute_prompt"
        self.assertFalse(task.is_execute_prompt_visible())
        # 交互提示「F 开启历练」在开启稳健兜底时会以 0.79 命中，处决提示只走原匹配、不启用兜底
        self.set_image(str(TRAINING_OPEN_PROMPT_FIXTURE))
        task = self._auto_combat_task()
        self.assertEqual(
            task.find_feature(EXECUTE_PROMPT_FEATURE, x=0, y=0, to_x=1, to_y=1,
                              threshold=0.70, robust_fallback=False),
            [],
            "F 开启历练 交互提示不应通过处决键帽原匹配",
        )
        self.assertFalse(task.is_execute_prompt_visible())

    def test_execute_prompt_fixture_has_uid_redacted(self):
        self.set_image(str(EXECUTE_PROMPT_FIXTURE))
        names = [box.name for box in self.task.ocr()]
        self.assertFalse(any("UID" in (name or "").upper() for name in names), names)

    def test_execute_action_available_gated_by_real_prompt_detection(self):
        self.set_image(str(EXECUTE_PROMPT_FIXTURE))
        task = self._auto_combat_task()
        self.assertTrue(task.action_available("skill"))
        self.assertTrue(task.action_available("execute"), "实机处决提示帧应允许按 F")
        # 普通 F 交互提示（无红白圆环）不算处决提示：即使旧配置残留 execute 也不能放开按 F
        self.set_image(str(TRAINING_OPEN_PROMPT_FIXTURE))
        task = self._auto_combat_task()
        self.assertFalse(task.action_available("execute"), "「F 开启历练」不是处决提示，不应按 F")
        self.set_image(str(PARTY_EXHAUSTED_FIXTURE))
        task = self._auto_combat_task()
        self.assertFalse(task.action_available("execute"))

    # ---------------- 2026-12-24 实机骨架取证夹具（签到/漫游/咖啡/红藤/旅馆） ----------------

    def test_20261224_fixtures_have_uid_redacted(self):
        templates_dir = Path(ROOT) / "ok_templates"
        names_list = (
            "roam_locked.png", "roam_ready.png", "roam_checked.png",
            "signin_before.png", "signin_after.png",
            "city_trends.png", "universal_affairs.png",
            "coffee_map.png", "coffee_prompt.png", "coffee_menu.png",
            "vine_map.png", "vine_prompt.png", "vine_menu.png", "vine_stage_select.png",
            "hotel_locked_toast.png",
        )
        for fname in names_list:
            self.set_image(str(templates_dir / fname))
            names = [box.name for box in (self.task.ocr() or [])]
            with self.subTest(fixture=fname):
                self.assertFalse(any("UID" in (name or "").upper() for name in names), names)

    def test_roam_gift_templates_match_live_states_and_reject_negatives(self):
        templates_dir = Path(ROOT) / "ok_templates"
        self.set_image(str(templates_dir / "roam_ready.png"))
        r_box = self.task.find_one("roam_gift_ready", threshold=0.80,
                                   horizontal_variance=0.05, vertical_variance=0.45)
        self.assertIsNotNone(r_box, "roam_ready.png 应命中 roam_gift_ready")
        self.assertGreaterEqual(r_box.confidence, 0.95)
        self.assertIsNone(self.task.find_one("roam_gift_checked", threshold=0.80,
                                             horizontal_variance=0.05, vertical_variance=0.45))

        for checked_fixture in ("roam_checked.png", "hotel_locked_toast.png"):
            self.set_image(str(templates_dir / checked_fixture))
            with self.subTest(fixture=checked_fixture):
                c_box = self.task.find_one("roam_gift_checked", threshold=0.80,
                                           horizontal_variance=0.05, vertical_variance=0.45)
                self.assertIsNotNone(c_box, f"{checked_fixture} 应命中 roam_gift_checked")
                self.assertIsNone(self.task.find_one("roam_gift_ready", threshold=0.80,
                                                     horizontal_variance=0.05, vertical_variance=0.45))

        for neg_fixture in ("roam_locked.png", "signin_before.png", "coffee_menu.png"):
            self.set_image(str(templates_dir / neg_fixture))
            with self.subTest(fixture=neg_fixture):
                self.assertIsNone(self.task.find_one("roam_gift_ready", threshold=0.80,
                                                     horizontal_variance=0.05, vertical_variance=0.45))
                self.assertIsNone(self.task.find_one("roam_gift_checked", threshold=0.80,
                                                     horizontal_variance=0.05, vertical_variance=0.45))

        # 2026-12-27 提权实机：待办领「登录游戏 +20」后足迹 20、20 档礼盒已领取（1920x1080）。
        # 整窗 OCR 漏读最上方「100」档与不在时才读得到积分；页面读数靠档位格/积分区放大 OCR 补齐。
        self.set_image(str(templates_dir / "roam_checked_1227.png"))
        c1227 = self.task.find_one("roam_gift_checked", threshold=0.80,
                                   horizontal_variance=0.05, vertical_variance=0.45)
        self.assertIsNotNone(c1227, "roam_checked_1227.png 应命中 roam_gift_checked")
        self.assertGreaterEqual(c1227.confidence, 0.80)
        self.assertIsNone(self.task.find_one("roam_gift_ready", threshold=0.80,
                                             horizontal_variance=0.05, vertical_variance=0.45))
        names_1227 = [str(b.name or "").strip() for b in (self.task.ocr() or [])]
        self.assertNotIn("100", names_1227, "该夹具整窗 OCR 读不到「100」，正是放大 OCR 补读的场景")
        self.assertFalse(any("UID" in name.upper() for name in names_1227), names_1227)

        from tasks.roam import ROAM_EXTRA_DEFAULTS, RoamGiftFlowMixin

        class RoamProbe(RoamGiftFlowMixin):
            def __init__(probe, task):
                probe._task = task
                probe.config = dict(ROAM_EXTRA_DEFAULTS)
                probe.executor = task.executor
                probe.logs = []

            def log_info(probe, message, *args, **kwargs):
                probe.logs.append(str(message))

            def ocr(probe, *args, **kwargs):
                return probe._task.ocr(*args, **kwargs)

            def find_feature(probe, feature_name=None, **kwargs):
                return probe._task.find_feature(feature_name=feature_name, **kwargs)

            def _cfg_float(probe, key, default):
                value = probe.config.get(key)
                try:
                    return float(value)
                except (TypeError, ValueError):
                    return float(default)

        self.set_image(str(templates_dir / "roam_checked_1227.png"))
        view = RoamProbe(self.task)._roam_read_view()
        self.assertIsNotNone(view, "五档与积分应通过放大 OCR 补齐")
        self.assertEqual(view.page, "城中漫游")
        self.assertEqual(view.points, 20)
        self.assertEqual(view.ready_gifts, frozenset())
        self.assertEqual(view.checked_gifts, frozenset({20}))

    def test_signin_14day_fixtures_ocr_all_seven_status_bars(self):
        templates_dir = Path(ROOT) / "ok_templates"
        self.set_image(str(templates_dir / "signin_before.png"))
        before_names = [str(b.name or "").strip() for b in (self.task.ocr() or [])]
        self.assertIn("十四日推演", before_names)
        self.assertEqual(before_names.count("待领取"), 4)
        self.assertEqual(before_names.count("待签到"), 3)

        self.set_image(str(templates_dir / "signin_after.png"))
        after_names = [str(b.name or "").strip() for b in (self.task.ocr() or [])]
        self.assertIn("十四日推演", after_names)
        self.assertEqual(after_names.count("已领取"), 4)
        self.assertEqual(after_names.count("待签到"), 3)

        # 2026-12-26 左栏页签兜底：只认左栏区域 (0,0.08,0.20,0.95) 内唯一命中的页签文案，
        # 避免点到右上同名标题；before.png 左栏首字被 OCR 误读成「一四日推演」，校准文案含两变体。
        class PanelTabProbe(SignInFlowMixin):
            def __init__(probe, task, config):
                probe._task = task
                probe.config = config
                probe.executor = task.executor
                probe.logs = []

            def log_info(probe, message, *args, **kwargs):
                probe.logs.append(str(message))

            def ocr(probe, *args, **kwargs):
                return probe._task.ocr(*args, **kwargs)

        probe = PanelTabProbe(self.task, dict(SIGNIN_CALIBRATED_DEFAULTS))
        for fname in ("signin_before.png", "signin_after.png"):
            self.set_image(str(templates_dir / fname))
            box = probe._signin_find_panel_tab_box()
            with self.subTest(fixture=fname):
                self.assertIsNotNone(box, probe.logs)
                cx = (box.x + box.width / 2.0) / 1920.0
                cy = (box.y + box.height / 2.0) / 1080.0
                self.assertGreater(cx, 0.0)
                self.assertLess(cx, 0.20)
                self.assertGreater(cy, 0.08)
                self.assertLess(cy, 0.50)

    def test_20261227_signin_post_claim_pages_and_panel_other_tab(self):
        """2026-12-27 提权实机取证：新道具展示页 /「已获得」浮层 / 7 格全领 / 面板停在别的页签。"""
        from tasks.signin import SIGNIN_EXTRA_DEFAULTS

        templates_dir = Path(ROOT) / "ok_templates"
        fixtures = ("signin_reveal_new_item.png", "signin_reward_overlay.png", "signin_all_claimed.png",
                    "activity_panel_other_tab.png", "esc_menu_full.png")
        for fname in fixtures:
            self.set_image(str(templates_dir / fname))
            names = [str(b.name or "").upper() for b in (self.task.ocr() or [])]
            # ok-script 失败取证截图左下带「UID 已隐藏」标注（遮挡后画上去的），不算泄露
            leaked = [name for name in names
                      if ("UID" in name and "已隐藏" not in name) or re.search(r"\d{8,}", name)]
            with self.subTest(uid_redacted=fname):
                self.assertEqual(leaked, [], names)

        class SignInProbe(SignInFlowMixin):
            def __init__(probe, task, config):
                probe._task = task
                probe.config = dict(config)
                probe.executor = task.executor
                probe.logs = []
                probe.clicked = []

            def log_info(probe, message, *args, **kwargs):
                probe.logs.append(str(message))

            def ocr(probe, *args, **kwargs):
                return probe._task.ocr(*args, **kwargs)

            def _cfg_float(probe, key, default):
                value = probe.config.get(key)
                try:
                    return float(value)
                except (TypeError, ValueError):
                    return float(default)

            def _cfg_int(probe, key, default):
                return int(probe._cfg_float(key, default))

            def _cfg_bool(probe, key, default):
                value = probe.config.get(key)
                return bool(default) if value is None else bool(value)

            def _ensure_foreground(probe, *args, **kwargs):
                return None

            def click(probe, box, **kwargs):
                probe.clicked.append(str(getattr(box, "name", "")))
                return True

        probe = SignInProbe(self.task, SIGNIN_EXTRA_DEFAULTS)

        # 7 格全「已领取」（第 14 天领取后，左栏页签列表已滚动）：是签到页，无可点格
        self.set_image(str(templates_dir / "signin_all_claimed.png"))
        self.assertTrue(probe._signin_is_page(), probe.logs)
        view = probe._signin_read_view()
        self.assertEqual(view.states, ("已领取",) * 7)
        self.assertIsNone(view.claim_point)

        # 面板停在「成长叙事」页签：不是签到页，左栏视野里也没有「十四日推演」（要滚动才看得到）
        self.set_image(str(templates_dir / "activity_panel_other_tab.png"))
        self.assertFalse(probe._signin_is_page())
        self.assertIsNone(probe._signin_find_panel_tab_box(), "页签被标题栏遮住/在列表底部，不应命中")

        # 新道具展示页：领取后的中间页，识别「点击空白(自)处继续」并只点一次
        self.set_image(str(templates_dir / "signin_reveal_new_item.png"))
        self.assertFalse(probe._signin_is_page())
        probe._signin_read_view()
        dismissed = set()
        self.assertTrue(probe._signin_dismiss_post_claim_pages(dismissed))
        self.assertEqual(dismissed, {"reveal"})
        self.assertEqual(len(probe.clicked), 1)
        self.assertIn("处继续", probe.clicked[0])
        probe._signin_read_view()
        self.assertFalse(probe._signin_dismiss_post_claim_pages(dismissed), "同一种中间页只点一次")

        # 「已获得」浮层：标题 + 底部「点击空白区域关闭」同时命中才点
        self.set_image(str(templates_dir / "signin_reward_overlay.png"))
        self.assertFalse(probe._signin_is_page())
        probe._signin_read_view()
        probe.clicked.clear()
        self.assertTrue(probe._signin_dismiss_post_claim_pages(set()))
        self.assertEqual(probe.clicked, ["点击空白区域关闭"])

        # 签到页 / 别的活动页 / ESC 菜单上不得误触发中间页点击
        for fname in ("signin_all_claimed.png", "activity_panel_other_tab.png", "esc_menu_full.png"):
            self.set_image(str(templates_dir / fname))
            probe._signin_read_view()
            probe.clicked.clear()
            with self.subTest(no_dismiss=fname):
                self.assertFalse(probe._signin_dismiss_post_claim_pages(set()), probe.clicked)

        # ESC 菜单（2026-12-27 实机）：一条龙各流程用到的入口文案都在
        self.set_image(str(templates_dir / "esc_menu_full.png"))
        names = [str(b.name or "").strip() for b in (self.task.ocr() or [])]
        for entry in ("城中大事", "待办事项", "商城", "侦探行令", "地产", "阶段计划", "城中动向",
                      "同谋", "委托", "地图"):
            self.assertIn(entry, names)

    def test_coffee_menu_entry_detection_and_vine_role_next_template(self):
        from third_party.spcoffee.coffee_core import CoffeeAnalyzer, default_config, normalize_frame

        templates_dir = Path(ROOT) / "ok_templates"
        cfg = default_config()
        analyzer = CoffeeAnalyzer(cfg)
        for fname, expect_ok in (("coffee_menu.png", True),
                                 ("coffee_map.png", False),
                                 ("coffee_prompt.png", False),
                                 ("vine_menu.png", False)):
            img = cv2.imread(str(templates_dir / fname))
            obs = analyzer.detect_entry(normalize_frame(img, cfg.baseline, cfg.aspect_tolerance))
            with self.subTest(coffee_entry=fname):
                self.assertEqual(obs.title_ok and obs.button_ok, expect_ok, obs)

        self.set_image(str(templates_dir / "vine_menu.png"))
        v_box = self.task.find_one("vine_role_next", threshold=0.80)
        self.assertIsNotNone(v_box, "vine_menu.png 应命中 vine_role_next")
        self.assertGreaterEqual(v_box.confidence, 0.95)
        vine_names = [str(b.name or "").strip() for b in (self.task.ocr() or [])]
        self.assertTrue(any("0/8" in name for name in vine_names), vine_names)

        for neg_fixture in ("coffee_menu.png", "vine_stage_select.png", "roam_ready.png"):
            self.set_image(str(templates_dir / neg_fixture))
            with self.subTest(vine_neg=neg_fixture):
                self.assertIsNone(self.task.find_one("vine_role_next", threshold=0.80))

    def test_hotel_locked_toast_recognized(self):
        templates_dir = Path(ROOT) / "ok_templates"
        self.set_image(str(templates_dir / "hotel_locked_toast.png"))
        names = [str(b.name or "").strip() for b in (self.task.ocr() or [])]
        self.assertIn("功能暂未解锁", names)

    def test_training_goal_empty_fixture_and_coffee_balance_ocr(self):
        from tasks import coffee_rules, training_goal

        templates_dir = Path(ROOT) / "ok_templates"
        self.set_image(str(templates_dir / "daily_training_goal.png"))
        boxes = list(self.task.ocr() or [])
        img = cv2.imread(str(templates_dir / "daily_training_goal.png"))
        height, width = img.shape[:2]
        overview = training_goal.parse_goal_overview(boxes, (width, height))
        self.assertEqual(overview.state, "empty", overview)
        self.assertTrue(overview.empty_matched)
        top_right = [
            str(b.name or "").strip() for b in boxes
            if (b.x + b.width / 2.0) >= 0.75 * width and (b.y + b.height / 2.0) <= 0.15 * height
        ]
        self.assertEqual(training_rules.parse_stamina(top_right), (240, 240))

        for fname in ("city_trends.png", "coffee_menu.png"):
            self.set_image(str(templates_dir / fname))
            texts = [str(b.name or "").strip() for b in (self.task.ocr() or [])]
            balance = coffee_rules.parse_balance_points(texts)
            with self.subTest(coffee_balance_fixture=fname):
                self.assertEqual(balance, 300, texts)
                self.assertEqual(coffee_rules.should_skip_by_overflow(balance, 240), (False, ""))
                self.assertEqual(
                    coffee_rules.should_skip_by_overflow(balance, 300),
                    (True, "balance_within_threshold"),
                )

    def test_cynthia_dial_states_degraded_variants_and_negatives(self):
        templates_dir = Path(ROOT) / "ok_templates"
        task = self._auto_combat_task()
        cases = (
            ("cynthia_dial_outside.jpg", True, False, False),
            ("cynthia_dial_inside.jpg", True, True, False),
            ("cynthia_dial_full.jpg", True, True, True),
        )
        for fname, expect_present, expect_trigger, expect_full in cases:
            self.set_image(str(templates_dir / fname))
            state = task.find_cynthia_dial_state()
            with self.subTest(fixture=fname):
                self.assertEqual(state.present, expect_present, state)
                self.assertEqual(state.trigger, expect_trigger, state)
                self.assertEqual(state.full_ring, expect_full, state)
                if fname == "cynthia_dial_inside.jpg":
                    self.assertTrue(state.in_arc, state)
                    self.assertGreaterEqual(state.pointer_deg, 200.0)
                    self.assertLessEqual(state.pointer_deg, 250.0)
                if fname == "cynthia_dial_outside.jpg":
                    self.assertFalse(state.in_arc, state)
                    self.assertGreaterEqual(state.pointer_deg, 45.0)
                    self.assertLessEqual(state.pointer_deg, 75.0)

        # 退化帧（1280x720 缩放 + 3x3 模糊）回归
        for fname, expect_trigger, expect_full in (
            ("cynthia_dial_outside.jpg", False, False),
            ("cynthia_dial_inside.jpg", True, False),
            ("cynthia_dial_full.jpg", True, True),
        ):
            base = cv2.imread(str(templates_dir / fname))
            for label, image in (
                ("1280x720", cv2.resize(base, (1280, 720), interpolation=cv2.INTER_AREA)),
                ("blur3x3", cv2.GaussianBlur(base, (3, 3), 0)),
            ):
                task.executor.feature_set.check_size(image)
                state = task.find_cynthia_dial_state(frame=image)
                with self.subTest(fixture=fname, variant=label):
                    self.assertTrue(state.present, state)
                    self.assertEqual(state.trigger, expect_trigger, state)
                    self.assertEqual(state.full_ring, expect_full, state)

        # 负样本：普通战斗/主世界/菜单/处决提示等均不得误报猫耳轮盘
        for neg_fixture in (
            MAIN_WORLD_FIXTURE,
            ESC_MENU_FIXTURE,
            COMBAT_HUD_FIXTURE,
            EXECUTE_PROMPT_FIXTURE,
            PARTY_HUD_FIXTURE,
            PARTY_HUD_CINDERELLA_FIXTURE,
            TRAINING_OPEN_PROMPT_FIXTURE,
            COMBAT_OUT_OF_COMBAT_FIXTURE,
        ):
            self.set_image(str(neg_fixture))
            with self.subTest(neg_fixture=neg_fixture.name):
                state = task.find_cynthia_dial_state()
                self.assertFalse(state.present, state)
                self.assertFalse(state.trigger, state)

    # ---------------- 城市地产派遣（2027-01-01 实机 1080p 夹具回归） ----------------

    def _dispatch_task(self):
        from ok.test import ok
        task = DispatchDailyTask(self.task.executor, None)
        task.feature_set = ok.feature_set
        task.after_init(executor=ok.task_executor, scene=ok.task_executor.scene)
        return task

    def test_estate_assist_fixtures_have_uid_redacted(self):
        templates_dir = Path(ROOT) / "ok_templates"
        for fname in (
            "estate_assist_city.png",
            "estate_assist_overview_running.png",
            "estate_assist_overview_idle.png",
            "estate_assist_roster_empty.png",
            "estate_assist_roster_selected.png",
        ):
            self.set_image(str(templates_dir / fname))
            names = [str(box.name or "") for box in (self.task.ocr() or [])]
            with self.subTest(fixture=fname):
                self.assertFalse(any("UID" in name.upper() for name in names), names)
                self.assertFalse(any(re.search(r"(?<!\d)\d{8,}(?!\d)", name) for name in names), names)

    def test_estate_assist_entry_template_matches_city_pages_and_rejects_negatives(self):
        templates_dir = Path(ROOT) / "ok_templates"
        positives = (
            ESTATE_READY_FIXTURE,
            ESTATE_COLLECTIBLE_FIXTURE,
            ESTATE_COOLDOWN_FIXTURE,
            templates_dir / "estate_assist_city.png",
        )
        for fixture in positives:
            self.set_image(str(fixture))
            box = self.task.find_one(
                DISPATCH_ASSIST_ENTRY_FEATURE,
                horizontal_variance=0.05,
                vertical_variance=0.05,
                threshold=0.80,
            )
            with self.subTest(positive=fixture.name):
                self.assertIsNotNone(box, f"{fixture.name} 应命中 {DISPATCH_ASSIST_ENTRY_FEATURE}")
                self.assertGreaterEqual(box.confidence, 0.90)
                h, w = self.task.frame.shape[:2]
                cx = (box.x + box.width / 2.0) / w
                cy = (box.y + box.height / 2.0) / h
                self.assertGreaterEqual(cx, 0.92)
                self.assertTrue(0.12 <= cy <= 0.20, cy)

        # 退化帧（1280x720 缩放 + 3x3 模糊）回归
        base = cv2.imread(str(templates_dir / "estate_assist_city.png"))
        for label, image in (
            ("1280x720", cv2.resize(base, (1280, 720), interpolation=cv2.INTER_AREA)),
            ("blur3x3", cv2.GaussianBlur(base, (3, 3), 0)),
        ):
            self.task.executor.feature_set.check_size(image)
            box = self.task.find_one(
                DISPATCH_ASSIST_ENTRY_FEATURE,
                horizontal_variance=0.05,
                vertical_variance=0.05,
                threshold=0.80,
                frame=image,
            )
            with self.subTest(variant=label):
                self.assertIsNotNone(box, f"{label} 退化帧应命中 {DISPATCH_ASSIST_ENTRY_FEATURE}")

        # 负样本：总览页、选人页、主世界、菜单、邮件、待办均不误报
        for neg in (
            templates_dir / "estate_assist_overview_running.png",
            templates_dir / "estate_assist_overview_idle.png",
            templates_dir / "estate_assist_roster_empty.png",
            templates_dir / "estate_assist_roster_selected.png",
            MAIN_WORLD_FIXTURE,
            ESC_MENU_FIXTURE,
            DAILY_TODO_FIXTURE,
            MAIL_PAGE_FIXTURE,
        ):
            self.set_image(str(neg))
            with self.subTest(negative=neg.name):
                self.assertIsNone(
                    self.task.find_one(
                        DISPATCH_ASSIST_ENTRY_FEATURE,
                        horizontal_variance=0.05,
                        vertical_variance=0.05,
                        threshold=0.80,
                    )
                )

    def test_estate_assist_city_entry_overview_and_roster_real_recognition(self):
        templates_dir = Path(ROOT) / "ok_templates"
        task = self._dispatch_task()
        lbl = task._dispatch_labels()

        # 1. 城市地产页（底部含「购买率：90% 0/1」）：页面分类保持 estate_city，入口锁定右上角
        self.set_image(str(templates_dir / "estate_assist_city.png"))
        frame, items = task._dispatch_snapshot()
        self.assertEqual(dispatch_rules.classify_page(items, lbl), "estate_city")
        entry = task._dispatch_find_assist_entry_box(frame, items, lbl)
        self.assertIsNotNone(entry)
        self.assertGreater(entry.x, 1750)
        self.assertLess(entry.y, 250)
        # 无模板时，放大 OCR 也能精准读出右上「1/1」，绝不误点右下角「0/1」
        with mock.patch.object(task, "_dispatch_find_feature", return_value=None):
            zoomed_entry = task._dispatch_find_assist_entry_box(frame, items, lbl)
        self.assertIsNotNone(zoomed_entry)
        self.assertEqual(zoomed_entry.name, "1/1")
        self.assertLess(zoomed_entry.y, 300)

        # 2. 协助总览（运行态：已达到协助上限 1/1 + 11:56:08 + 召回）
        self.set_image(str(templates_dir / "estate_assist_overview_running.png"))
        frame, items = task._dispatch_snapshot()
        h, w = frame.shape[:2]
        self.assertEqual(dispatch_rules.classify_page(items, lbl), "assist_list")
        ov_running = dispatch_rules.parse_overview_state(items, lbl, width=w, height=h)
        self.assertEqual(ov_running.limit, (1, 1, True))
        self.assertEqual(ov_running.assist_buttons, ())
        self.assertEqual(len(ov_running.recall_boxes), 1)
        self.assertEqual(len(ov_running.timers), 1)

        # 3. 协助总览（空闲可派遣态：协助上限 0/1 + 滨河公园 + 右侧「协助」按钮）
        self.set_image(str(templates_dir / "estate_assist_overview_idle.png"))
        frame, items = task._dispatch_snapshot()
        h, w = frame.shape[:2]
        self.assertEqual(dispatch_rules.classify_page(items, lbl), "assist_list")
        ov_idle = dispatch_rules.parse_overview_state(items, lbl, width=w, height=h)
        self.assertEqual(ov_idle.limit, (0, 1, False))
        self.assertEqual(len(ov_idle.assist_buttons), 1)
        btn, landmark = ov_idle.assist_buttons[0]
        self.assertEqual(landmark, "滨河公园")
        self.assertGreater(btn.x, 1500, "必须点右侧行按钮，不能点左上角「协助」页签")
        self.assertGreater(btn.y, 250)

        # 4. 从 idle 到 running 的回执核验在真实 OCR 下通过
        self.set_image(str(templates_dir / "estate_assist_overview_running.png"))
        _, running_items = task._dispatch_snapshot()
        ok, detail = dispatch_rules.verify_overview_dispatch_receipt(
            ov_idle, running_items, lbl, target_landmark="滨河公园", width=w, height=h)
        self.assertTrue(ok, detail)

        # 5. 角色列表未选状态：9 名候选角色全读出，0 槽位已填，「开始协助」灰置
        self.set_image(str(templates_dir / "estate_assist_roster_empty.png"))
        f_empty, items_empty = task._dispatch_snapshot()
        h, w = f_empty.shape[:2]
        self.assertEqual(dispatch_rules.classify_page(items_empty, lbl), "assist_team")
        begin_empty, reason_empty = dispatch_rules.confirm_begin_box(items_empty, lbl)
        self.assertIsNotNone(begin_empty, reason_empty)
        self.assertEqual(dispatch_rules.classify_begin_button_frame(f_empty, begin_empty), "gray")
        self.assertEqual(dispatch_rules.count_filled_team_slots(f_empty), 0)
        cands = dispatch_rules.roster_card_candidates(items_empty, lbl, width=w, height=h)
        self.assertEqual(len(cands), 9)
        self.assertEqual([c.label for c in cands[:3]], ["厄什栗", "馨西亚二世", "库拉蒂"])

        # 6. 角色列表已选 2 人状态：2 槽位已填，第 2/3 张卡选中，按钮亮金
        self.set_image(str(templates_dir / "estate_assist_roster_selected.png"))
        f_sel, items_sel = task._dispatch_snapshot()
        self.assertEqual(dispatch_rules.classify_page(items_sel, lbl), "assist_team")
        begin_sel, reason_sel = dispatch_rules.confirm_begin_box(items_sel, lbl)
        self.assertIsNotNone(begin_sel, reason_sel)
        self.assertEqual(dispatch_rules.classify_begin_button_frame(f_sel, begin_sel), "lit")
        self.assertEqual(dispatch_rules.count_filled_team_slots(f_sel), 2)
        self.assertFalse(dispatch_rules.card_is_selected(f_sel, cands[0].rect))
        self.assertTrue(dispatch_rules.card_is_selected(f_sel, cands[1].rect))
        self.assertTrue(dispatch_rules.card_is_selected(f_sel, cands[2].rect))
