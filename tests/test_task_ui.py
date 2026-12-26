"""任务页展示元数据离线测试：图标、分组、短副标题、分类配色与可见项。

对应 ok-script 3.0.13 的 TasksPage：任务没有 `icon` 时会退化成任务名首字（「启」「自」）
的占位图标，且列表副标题只有一行（约 17 个汉字）。这里锁定「每个注册任务都有图标、
分组、能在列表里放下的短副标题」，并校验自绘 SVG 与分类配色配置。
2026-12-19 起任务页只显示主入口（一条龙/启动游戏 + 自动战斗）；
2026-12-20 晚商城月度采购按使用者要求并入一条龙启动检测（配置页 `Run Mall Monthly` 开关），
独立任务壳隐藏，仅保留触发区「自动战斗」开关，
子流程调试壳、自动拉起预钩子与未取证骨架保持注册但 visible=False。
"""

import importlib
import re
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ok import BaseTask, TriggerTask
from ok.ui.qt.kit.icons import ICON_NAMES

from config import config
from tasks.task_ui import GROUP_ICONS, ICON_DIR, icon_source

# 列表一行约能放下 17 个汉字；按半角列宽算（CJK 2 列、其余 1 列）。
DESCRIPTION_MAX_COLUMNS = 34


def display_columns(text: str) -> int:
    return sum(1 if ord(char) < 128 else 2 for char in text)


def fake_base_init(self, *args, **kwargs):
    self.default_config = {}
    self.config = {}
    self.config_description = {}
    self.config_type = {}
    self.info = {}
    self._enabled = False
    self.name = ""
    self.description = ""
    self.icon = None
    self.group_name = None
    self.group_icon = None
    self.visible = True
    self.logger = mock.Mock()


def registered_tasks():
    entries = list(config["onetime_tasks"]) + list(config["trigger_tasks"])
    for module_name, class_name in entries:
        module = importlib.import_module(module_name)
        yield module_name, class_name, getattr(module, class_name)


class TaskUiMetadataTest(unittest.TestCase):
    def test_every_registered_task_has_icon_group_and_short_description(self):
        with mock.patch.object(BaseTask, "__init__", fake_base_init):
            tasks = [(module_name, class_name, cls()) for module_name, class_name, cls in registered_tasks()]
        self.assertGreaterEqual(len(tasks), 17)
        for module_name, class_name, task in tasks:
            with self.subTest(task=f"{module_name}.{class_name}"):
                self.assertTrue(task.name)
                self.assertTrue(task.description)
                self.assertNotIn("\n", task.description)
                self.assertLessEqual(
                    display_columns(task.description), DESCRIPTION_MAX_COLUMNS,
                    f"{task.description!r} 会在任务页列表里被省略号截断",
                )
                self.assertTrue(task.icon, "缺少 icon 会退化成任务名首字的占位图标")
                icon_path = Path(task.icon)
                if icon_path.is_file():
                    self.assertEqual(icon_path.parent, ICON_DIR)
                    self.assertEqual(icon_path.suffix.lower(), ".svg")
                else:
                    self.assertIn(task.icon, ICON_NAMES, "既不是自绘 SVG 文件也不是内置图标名")
                if class_name == "AutoCombatTask":
                    # TriggerTask 在「触发器」分区里独立显示，不强行塞进手动任务分组。
                    self.assertIsNone(task.group_name)
                else:
                    self.assertIn(task.group_name, GROUP_ICONS)
                    self.assertEqual(task.group_icon, GROUP_ICONS[task.group_name])

    def test_task_page_shows_only_primary_entries(self):
        with mock.patch.object(BaseTask, "__init__", fake_base_init):
            tasks = [(class_name, cls()) for _, class_name, cls in registered_tasks()]
        trigger_classes = {class_name for _, class_name in config["trigger_tasks"]}
        visible_onetime = sorted(
            task.name for class_name, task in tasks
            if class_name not in trigger_classes and task.visible
        )
        self.assertEqual(
            visible_onetime,
            sorted(["一条龙", "历练清体力", "启动游戏", "皇家骑术竞技赛"]),
        )
        visible_trigger = sorted(
            task.name for class_name, task in tasks
            if class_name in trigger_classes and task.visible
        )
        self.assertEqual(
            visible_trigger,
            sorted(["自动战斗", "自动推进剧情", "自动收集线索", "地图快速传送", "实时视觉导航"]),
        )
        hidden = sorted(
            task.name for class_name, task in tasks
            if class_name not in trigger_classes and not task.visible
        )
        self.assertEqual(hidden, sorted([
            "自动拉起游戏",
            "待办事项日常", "邮箱领取日常", "城市地产收益", "侦探行令收取",
            "商城月度采购",
            "当前画面 OCR（只读）", "日常只读巡检",
            "城市地产收益（骨架）", "活动签到（骨架）", "漫游足迹礼盒（骨架）",
            "侦探行令（骨架）", "咖啡工坊（骨架）", "红藤秘弈（骨架）", "希尔伯特旅馆（骨架）",
            "阶段计划奖励", "一键派遣", "补活跃", "活动签到", "漫游足迹礼盒",
            "每日发报", "同谋赠礼", "自动悬赏",
            "一键登录与小月卡", "咖啡工坊（流程）", "红藤秘弈", "希尔伯特旅馆",
        ]))
        trigger = dict(tasks)["AutoCombatTask"]
        self.assertTrue(trigger.visible)
        mall = dict(tasks)["MallMonthlyTask"]
        self.assertFalse(mall.visible, "商城月度采购已并入一条龙，独立壳只在调试/测试保留")
        self.assertNotIsInstance(mall, TriggerTask, "不应再作为独立触发任务常驻")

    def test_custom_svg_icons_are_valid(self):
        svgs = sorted(ICON_DIR.glob("*.svg"))
        self.assertGreaterEqual(len(svgs), 4)
        for path in svgs:
            with self.subTest(icon=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertLess(len(text), 1024, "图标保持极简线条，不塞大块路径")
                root = ET.fromstring(text)
                self.assertTrue(root.tag.endswith("svg"))
                self.assertEqual(root.attrib.get("viewBox"), "0 0 24 24")
                self.assertEqual(root.attrib.get("fill"), "none")
                self.assertIn("stroke=", text)
                self.assertNotIn("currentColor", text, "文件图标不会解析 currentColor，颜色由任务页统一着色")
                self.assertNotIn("C:\\Users", text)

    def test_icon_source_prefers_custom_file_then_bundled_name(self):
        self.assertEqual(icon_source("mail"), str(ICON_DIR / "mail.svg"))
        self.assertEqual(icon_source("bolt"), "bolt")

    def test_category_colors_and_icons_cover_groups_and_modes(self):
        colors = config["task_category_colors"]
        icons = config["task_category_icons"]
        required_keys = {"all", "onetime", "trigger"} | {f"group:{name}" for name in GROUP_ICONS}
        self.assertTrue(required_keys.issubset(colors), required_keys - set(colors))
        for key in required_keys:
            value = colors[key]
            self.assertEqual(set(value), {"light", "dark"}, key)
            for mode, color in value.items():
                self.assertRegex(color, r"^#[0-9A-Fa-f]{6}$", f"{key}/{mode}")
        for key in ("all", "onetime", "trigger"):
            self.assertIn(icons[key], ICON_NAMES)


if __name__ == "__main__":
    unittest.main()
