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
import sys
import tempfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import cv2
import numpy as np
from ok.test.TaskTestCase import TaskTestCase

from config import config
from tasks.combat.auto_combat import AutoCombatTask
from tasks.combat.base_task import DEFAULT_COMBAT_FEATURE_NAMES
from tasks.combat.character import CharType
from tasks.launcher import LauncherTask
from tasks.mail import (
    CLAIM_ALL_TEXT, CLAIM_REWARD_CLOSE_HINT, CLAIM_REWARD_TEXT, MAIL_ICON_SIZE, MAIL_ICON_X,
    MAIL_ICON_Y, MAIL_TITLE_TEXT, REWARD_CLOSE_BLANK_X, REWARD_CLOSE_BLANK_Y, MailDailyTask,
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
from tasks.training_dungeons import TRAINING_CATEGORIES

FIXTURE = Path(ROOT) / "ok_templates" / "launcher_home.png"
# 实机截图里右下角金色「开始游戏」按钮的像素矩形 (x, y, w, h)，由亮色连通域量出
START_BUTTON_RECT = (984, 549, 242, 60)
# 2026-12-15 实机标题页整图（1919x1079），OCR 把宽字距的 CLICK TO START 识别成 CLICKTOSTART
TITLE_FIXTURE = Path(ROOT) / "ok_templates" / "title_screen.png"
TITLE_TEXT_RECT = (744, 742, 433, 39)
# 主世界 HUD 键位提示模板 (x, y, w, h)，与 ok_templates/coco_annotations.json 一致
MAIN_WORLD_FIXTURE = Path(ROOT) / "ok_templates" / "main_world.png"
MAIN_WORLD_FEATURES = {
    "main_world_key_h": (322, 40, 30, 31),
    "main_world_key_alt": (1811, 91, 56, 29),
    "main_world_key_tab": (1820, 1025, 47, 27),
}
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
# 2026-12-17 实机 1080p 四人队伍轮盘（侦探（女）/劳伦/阿芙/考狄莱；左下 UID/延迟已涂黑）
PARTY_HUD_FIXTURE = Path(ROOT) / "ok_templates" / "party_hud.png"
# 四个头像模板的源矩形 (x, y, w, h)，与 ok_templates/coco_annotations.json 一致
PARTY_HUD_CHAR_FEATURES = {
    "char_detective": (166, 772, 60, 60),
    "char_lorin": (96, 876, 40, 38),
    "char_afu": (194, 962, 52, 42),
    "char_cordelia": (284, 858, 34, 38),
}
PARTY_HUD_TEMPLATES = tuple(PARTY_HUD_CHAR_FEATURES)
PARTY_SLOT_BADGE_RECT = (97, 923, 26, 30)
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
# 邮件页按钮文字框（实机 OCR 量出）：删除已读 (102,966)-(200,1000)、领取全部 (330,966)-(428,1000)
MAIL_DELETE_READ_RECT = (102, 966, 98, 34)
MAIL_CLAIM_ALL_RECT = (330, 966, 98, 34)
# ESC 菜单信封图标外框 (1395,302)-(1446,341)：两份独立实机截图完全一致
MAIL_ENVELOPE_RECT = (1395, 302, 51, 39)
# 相邻图标外框：左相机 (1323,308)-(1364,345)、右箱子 (1467,299)-(1526,341)
MAIL_NEIGHBOR_ICON_RECTS = ((1323, 308, 41, 37), (1467, 299, 59, 42))


class LauncherHomePageTest(TaskTestCase):
    task_class = LauncherTask
    config = copy.deepcopy(config)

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
        fd, path = tempfile.mkstemp(suffix=".png")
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
        self.set_image(str(MAIN_WORLD_FIXTURE))
        self.assertEqual(self.task._main_world_features(), list(MAIN_WORLD_FEATURES))
        for name, (x, y, w, h) in MAIN_WORLD_FEATURES.items():
            with self.subTest(feature=name):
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
                        TRAINING_MAP_FIXTURE, ESC_MENU_MAIL_FIXTURE, MAIL_PAGE_FIXTURE):
            self.set_image(str(fixture))
            for name in MAIN_WORLD_FEATURES:
                with self.subTest(fixture=fixture.name, feature=name):
                    self.assertIsNone(self.task.find_one(name, threshold=0.70))

    def test_other_pages_are_not_launcher_home_or_title_screen(self):
        for fixture in (ESC_MENU_FIXTURE, DAILY_TODO_FIXTURE, DAILY_TRAINING_FIXTURE,
                        TRAINING_POTENTIAL_FIXTURE, TRAINING_TECHNIQUE_FIXTURE,
                        TRAINING_CORE_FIXTURE, TRAINING_MAP_FIXTURE):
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
            for dungeon in info["dungeons"]:
                for marker in (dungeon["name"], dungeon["subtitle"]):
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
        for page, fixture in page_fixtures.items():
            self.set_image(str(fixture))
            names = {box.name for box in self.task.ocr()}
            for category, category_markers in markers.items():
                for marker in category_markers:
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

    def test_game_fixtures_have_uid_redacted(self):
        for fixture in (MAIN_WORLD_FIXTURE, ESC_MENU_FIXTURE, DAILY_TODO_FIXTURE,
                        DAILY_TRAINING_FIXTURE, TRAINING_POTENTIAL_FIXTURE,
                        TRAINING_TECHNIQUE_FIXTURE, TRAINING_CORE_FIXTURE,
                        TRAINING_MAP_FIXTURE, ESC_MENU_MAIL_FIXTURE, MAIL_PAGE_FIXTURE,
                        MAIL_REWARD_FIXTURE):
            self.set_image(str(fixture))
            names = [box.name for box in self.task.ocr()]
            with self.subTest(fixture=fixture.name):
                self.assertFalse(any("UID" in (name or "").upper() for name in names), names)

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

    def _auto_combat_task(self):
        # 自动战斗入战模板读取挂在 AutoCombatTask / BaseCombatTask 上；复用同一个已初始化的测试运行时
        from ok.test import ok
        task = AutoCombatTask(self.task.executor, None)
        task.feature_set = ok.feature_set
        task.after_init(executor=ok.task_executor, scene=ok.task_executor.scene)
        # 固定用默认取证特征，避免受本机运行时 configs/AutoCombatTask.json 影响
        task.config["Combat Features"] = ",".join(DEFAULT_COMBAT_FEATURE_NAMES)
        task.config["Combat Feature Threshold"] = 0.7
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

    def test_combat_fixtures_have_uid_redacted(self):
        for fixture in COMBAT_EVIDENCE_FIXTURES:
            self.set_image(str(fixture))
            names = [box.name for box in self.task.ocr()]
            with self.subTest(fixture=fixture.name):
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
        self.assertFalse(task.is_player_ammo_full(), "视频帧只有 2/6 弹药，不能当满弹药")

    def test_energy_full_feature_absent_on_partial_or_empty_energy_and_non_combat(self):
        # 半能量实机帧（约 40%）、空能量帧（满弹药帧/副本内 HUD 帧）、脱战/主世界都不算满能量
        for fixture in (
            ENERGY_PARTIAL_HUD_FIXTURE,
            FULL_AMMO_HUD_FIXTURE,
            TRAINING_COMBAT_FIXTURE,
            COMBAT_OUT_OF_COMBAT_FIXTURE,
            MAIN_WORLD_FIXTURE,
        ):
            self.set_image(str(fixture))
            task = self._auto_combat_task()
            with self.subTest(fixture=fixture.name):
                self.assertIsNone(task.find_one(ENERGY_FULL_FEATURE, threshold=0.70))
                self.assertFalse(task.is_player_energy_full())

    def test_energy_fixtures_have_uid_redacted(self):
        for fixture in (ENERGY_FULL_HUD_FIXTURE, ENERGY_PARTIAL_HUD_FIXTURE):
            self.set_image(str(fixture))
            names = [box.name for box in self.task.ocr()]
            with self.subTest(fixture=fixture.name):
                self.assertFalse(any("UID" in (name or "").upper() for name in names), names)

    def test_party_hud_avatar_features_match(self):
        self.set_image(str(PARTY_HUD_FIXTURE))
        for name, (x, y, w, h) in PARTY_HUD_CHAR_FEATURES.items():
            with self.subTest(feature=name):
                box = self.task.find_one(name, threshold=0.70)
                self.assertIsNotNone(box, f"四人队伍轮盘应命中 {name}")
                self.assertGreaterEqual(box.confidence, 0.95)
                center_x = box.x + box.width / 2
                center_y = box.y + box.height / 2
                self.assertTrue(x <= center_x <= x + w, f"{name} 命中 x={center_x} 不在 [{x}, {x + w}]")
                self.assertTrue(y <= center_y <= y + h, f"{name} 命中 y={center_y} 不在 [{y}, {y + h}]")
        badge = self.task.find_one("party_slot_badge", threshold=0.60)
        self.assertIsNotNone(badge, "轮盘槽位数字键角标应命中")
        self.assertGreaterEqual(badge.confidence, 0.95)
        bx, by, bw, bh = PARTY_SLOT_BADGE_RECT
        self.assertTrue(bx <= badge.x + badge.width / 2 <= bx + bw)
        self.assertTrue(by <= badge.y + badge.height / 2 <= by + bh)

    def test_party_hud_team_recognized(self):
        self.set_image(str(PARTY_HUD_FIXTURE))
        task = self._auto_combat_task()
        self.assertEqual(task.get_team_state(), (True, 0, 4))
        self.assertTrue(task.load_chars())
        self.assertEqual([char.char_name for char in task.chars], list(PARTY_HUD_TEMPLATES))
        self.assertEqual(
            [type(char).__name__ for char in task.chars],
            ["Detective", "Lorin", "Afu", "Cordelia"],
        )
        self.assertEqual(
            [char.char_type for char in task.chars],
            [CharType.MAIN_DPS, CharType.SUB_DPS, CharType.SUB_DPS, CharType.SUB_DPS],
        )
        self.assertEqual([char.index for char in task.chars], [0, 1, 2, 3])
        self.assertTrue(task.chars[0].is_current_char)
        self.assertFalse(any(char.is_current_char for char in task.chars[1:]))
        self.assertIs(task.get_current_char(), task.chars[0])

    def test_party_hud_team_recognized_on_other_frames(self):
        expectations = (
            (MAIN_WORLD_FIXTURE, (True, 0, 3), ["char_detective", "char_lorin", "char_afu"]),
            (TRAINING_OPEN_PROMPT_FIXTURE, (True, 0, 4), list(PARTY_HUD_TEMPLATES)),
            (FULL_AMMO_HUD_FIXTURE, (True, 0, 4), list(PARTY_HUD_TEMPLATES)),
        )
        for fixture, expected_state, expected_templates in expectations:
            self.set_image(str(fixture))
            task = self._auto_combat_task()
            with self.subTest(fixture=fixture.name):
                self.assertEqual(task.get_team_state(), expected_state)
                self.assertTrue(task.load_chars())
                self.assertEqual(
                    [char.char_name for char in task.chars[: expected_state[2]]],
                    expected_templates,
                )
                self.assertTrue(all(char is None for char in task.chars[expected_state[2]:]))

    def test_party_hud_team_absent_on_non_party_pages(self):
        fixtures = (
            FIXTURE, TITLE_FIXTURE, TITLE_IDLE_FIXTURE, UPDATE_DIALOG_FIXTURE,
            ESC_MENU_FIXTURE, DAILY_TODO_FIXTURE, DAILY_TRAINING_FIXTURE,
            TRAINING_POTENTIAL_FIXTURE, TRAINING_TECHNIQUE_FIXTURE,
            TRAINING_CORE_FIXTURE, TRAINING_MAP_FIXTURE, TRAINING_GOAL_FIXTURE,
            TRAINING_DIALOG_FIXTURE,
        )
        for fixture in fixtures:
            self.set_image(str(fixture))
            for name in PARTY_HUD_TEMPLATES:
                with self.subTest(fixture=fixture.name, feature=name):
                    self.assertIsNone(self.task.find_one(name, threshold=0.70))
            task = self._auto_combat_task()
            with self.subTest(fixture=fixture.name, state="team_state"):
                self.assertEqual(task.get_team_state(), (False, -1, 0))

    def test_party_hud_fixture_has_uid_redacted(self):
        self.set_image(str(PARTY_HUD_FIXTURE))
        names = [box.name for box in self.task.ocr()]
        self.assertFalse(any("UID" in (name or "").upper() for name in names), names)


if __name__ == "__main__":
    import unittest

    unittest.main(verbosity=2)
