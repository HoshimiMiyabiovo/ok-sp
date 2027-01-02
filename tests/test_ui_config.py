"""主从任务配置 UI 契约、sub_configs 联动、一条龙子任务读取与旧 JSON 迁移测试。"""

import importlib
import json
import re
import shutil
import sys
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ok import BaseTask
from ok.core.config_schema import build_config_fields

from config import config
from tasks.ui_config import (
    migrate_ui_configs,
)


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


def load_all_tasks():
    entries = list(config["onetime_tasks"]) + list(config["trigger_tasks"])
    result = []
    with mock.patch.object(BaseTask, "__init__", fake_base_init):
        for module_name, class_name in entries:
            cls = getattr(importlib.import_module(module_name), class_name)
            task = cls()
            task.config = dict(task.default_config)
            result.append((class_name, task))
    return dict(result)


class VisibleTaskSettingsContractTest(unittest.TestCase):
    """锁定所有任务页可见卡片与核心活动任务的 GUI 设置简洁、纯中文、无开发者内部噪音。"""

    def test_visible_tasks_have_concise_chinese_fields_and_human_descriptions(self):
        tasks = load_all_tasks()
        checked = [
            "OneDragonTask",
            "StaminaTask",
            "LauncherTask",
            "RoyalRaceFlowTask",
            "AutoCombatTask",
            "QuestFlowTask",
            "CluesFlowTask",
            "MapFastTravelTask",
            "VisualNavTask",
            "CoffeeWorkshopFlowTask",
            "ScarletGambitFlowTask",
            "HilbertHotelFlowTask",
            "DailyTelegraphTask",
            "PartnerGiftTask",
            "AutoBountyTask",
        ]
        forbidden_desc_tokens = (".json", "Mixin", "PLANNED", "ActionJournal", "offline")
        for cls_name in checked:
            task = tasks[cls_name]
            fields = build_config_fields(
                task.config,
                descriptions=task.config_description,
                config_types=task.config_type,
                defaults=task.default_config,
            )
            with self.subTest(task=cls_name):
                self.assertGreaterEqual(len(fields), 3)
                self.assertLessEqual(
                    len(fields), 9,
                    f"{cls_name} 默认可见配置项过多 ({len(fields)}): {[f['key'] for f in fields]}",
                )
                for field in fields:
                    key = field["key"]
                    desc = field["description"]
                    self.assertTrue(
                        re.search(r"[\u4e00-\u9fff]", key),
                        f"{cls_name} 可见配置键名不含中文: {key!r}",
                    )
                    self.assertTrue(desc, f"{cls_name}.{key} 缺少人话说明")
                    for bad in forbidden_desc_tokens:
                        self.assertNotIn(bad, desc, f"{cls_name}.{key} 说明含内部实现词 {bad!r}: {desc}")

    def test_stamina_sub_configs_switch_by_category_and_advanced_toggle(self):
        tasks = load_all_tasks()
        stamina = tasks["StaminaTask"]

        fields = build_config_fields(
            stamina.config, stamina.config_description, stamina.config_type, stamina.default_config)
        keys = [f["key"] for f in fields]
        self.assertIn("日常筹备副本", keys)
        self.assertNotIn("潜质探索副本", keys)
        self.assertNotIn("重案回顾副本", keys)
        self.assertIn("清空体力", keys)
        self.assertIn("最大场次", keys)
        self.assertIn("精力预算", keys)
        self.assertNotIn("多副本队列", keys)
        self.assertNotIn("结算直接再来一次", keys)

        stamina.config["清空体力"] = True
        fields_drain = build_config_fields(
            stamina.config, stamina.config_description, stamina.config_type, stamina.default_config)
        keys_drain = [f["key"] for f in fields_drain]
        self.assertIn("清空体力", keys_drain)
        self.assertNotIn("最大场次", keys_drain)
        self.assertNotIn("精力预算", keys_drain)
        self.assertIn("预留精力", keys_drain)

        stamina.config["清空体力"] = False
        stamina.config["历练分类"] = "重案回顾"
        stamina.config["高级选项"] = True
        fields_weekly = build_config_fields(
            stamina.config, stamina.config_description, stamina.config_type, stamina.default_config)
        keys_weekly = [f["key"] for f in fields_weekly]
        self.assertIn("重案回顾副本", keys_weekly)
        self.assertNotIn("日常筹备副本", keys_weekly)
        self.assertIn("多副本队列", keys_weekly)
        self.assertIn("结算直接再来一次", keys_weekly)

        stamina.config["历练分类"] = "培养目标"
        stamina.config["高级选项"] = False
        fields_goal = build_config_fields(
            stamina.config, stamina.config_description, stamina.config_type, stamina.default_config)
        keys_goal = [f["key"] for f in fields_goal]
        self.assertIn("培养目标材料范围", keys_goal)
        self.assertNotIn("日常筹备副本", keys_goal)
        self.assertNotIn("重案回顾副本", keys_goal)
        self.assertNotIn("无目标兜底副本", keys_goal)
        self.assertLessEqual(len(keys_goal), 9)

        stamina.config["高级选项"] = True
        fields_goal_adv = build_config_fields(
            stamina.config, stamina.config_description, stamina.config_type, stamina.default_config)
        keys_goal_adv = [f["key"] for f in fields_goal_adv]
        self.assertIn("无目标兜底副本", keys_goal_adv)
        self.assertIn("多副本队列", keys_goal_adv)

    def test_auto_combat_audio_sub_config_hides_when_flash_disabled(self):
        tasks = load_all_tasks()
        combat = tasks["AutoCombatTask"]
        keys_on = [
            f["key"] for f in build_config_fields(
                combat.config, combat.config_description, combat.config_type, combat.default_config)
        ]
        self.assertIn("闪光提示音辅助", keys_on)

        combat.config["红黄闪光化解/闪避"] = False
        keys_off = [
            f["key"] for f in build_config_fields(
                combat.config, combat.config_description, combat.config_type, combat.default_config)
        ]
        self.assertNotIn("闪光提示音辅助", keys_off)


class MasterSlaveConfigBridgeTest(unittest.TestCase):
    """验证一条龙运行时实时读取独立子任务配置，且允许单测显式覆写。"""

    def test_one_dragon_reads_stamina_and_combat_subtask_configs(self):
        tasks = load_all_tasks()
        one_dragon = tasks["OneDragonTask"]
        stamina = tasks["StaminaTask"]
        combat = tasks["AutoCombatTask"]

        stamina.config["历练分类"] = "潜质探索"
        stamina.config["潜质探索副本"] = "电激实验"
        stamina.config["领奖倍率"] = "双倍 (60精力)"
        stamina.config["清空体力"] = True
        stamina.config["最大场次"] = 3
        stamina.config["精力预算"] = 180
        stamina.config["预留精力"] = 30
        stamina.config["副本内自动战斗"] = False

        combat.config["释放终结技（大招）"] = False
        combat.config["红黄闪光化解/闪避"] = False
        combat.config["单轮最长战斗（秒）"] = 240

        one_dragon._executor = SimpleNamespace(
            onetime_tasks=[one_dragon, stamina],
            trigger_tasks=[combat],
        )
        stamina_overlay, combat_overlay = one_dragon._stamina_combat_overlays()
        self.assertEqual(stamina_overlay["Training Category"], "潜质探索")
        self.assertEqual(stamina_overlay["Training Dungeon"], "电激实验")
        self.assertEqual(stamina_overlay["Training Multiplier"], "double")
        self.assertEqual(stamina_overlay["Claim Reward Multiplier"], 2)
        self.assertTrue(stamina_overlay["Training Drain All"])
        self.assertEqual(stamina_overlay["Training Max Runs"], 3)
        self.assertEqual(stamina_overlay["Training Stamina Budget"], 180)
        self.assertEqual(stamina_overlay["Training Reserve Stamina"], 30)
        self.assertFalse(stamina_overlay["Fight In Dungeon"])
        self.assertFalse(stamina_overlay["Training Follow Goal"])

        stamina.config["历练分类"] = "培养目标"
        stamina.config["培养目标材料范围"] = "跳过周本"
        stamina.config["无目标兜底副本"] = "手法积累 / 英雄的道路"
        goal_overlay, _ = one_dragon._stamina_combat_overlays()
        self.assertTrue(goal_overlay["Training Follow Goal"])
        self.assertEqual(goal_overlay["Training Goal Scope"], "skip_weekly")
        self.assertEqual(goal_overlay["Training Goal Fallback"], "手法积累/英雄的道路")

        self.assertFalse(combat_overlay["Use Ultimate"])
        self.assertFalse(combat_overlay["React to Flash"])
        self.assertFalse(combat_overlay["React to Flash Audio"])
        self.assertEqual(combat_overlay["Max Combat Seconds"], 240)

    def test_one_dragon_reads_activity_subtask_configs(self):
        tasks = load_all_tasks()
        one_dragon = tasks["OneDragonTask"]
        coffee = tasks["CoffeeWorkshopFlowTask"]
        vine = tasks["ScarletGambitFlowTask"]
        hotel = tasks["HilbertHotelFlowTask"]

        coffee.config["营业模式"] = "峰值营业"
        coffee.config["结算处理"] = "领取奖励"
        coffee.config["领奖行程预算"] = 40
        coffee.config["空闲行程防溢出上限"] = 240
        vine.config["打牌策略"] = "E_s 策略"
        vine.config["满槽自动卖知情者换卡"] = True
        vine.config["库拉蒂主动弃牌追同族"] = True
        vine.config["领取奖励"] = True
        vine.config["最多领取份数"] = 4
        hotel.config["关卡"] = "摩登时代"
        hotel.config["难度"] = "IV"
        hotel.config["自动领取住宿激励"] = True
        hotel.config["激励预算"] = 120

        one_dragon._executor = SimpleNamespace(
            onetime_tasks=[one_dragon, coffee, vine, hotel],
            trigger_tasks=[],
        )
        c = one_dragon._coffee_overlay()
        self.assertEqual(c["Coffee Mode"], "peak")
        self.assertEqual(c["Coffee Claim Mode"], "claim")
        self.assertEqual(c["Coffee Claim Budget"], 40)
        self.assertEqual(c["Coffee Overflow Threshold"], 240)

        v = one_dragon._vine_overlay()
        self.assertEqual(v["Strategy"], "e_s")
        self.assertTrue(v["Allow Sell Knower"])
        self.assertTrue(v["Kurati Flush"])
        self.assertTrue(v["Claim Rewards"])
        self.assertEqual(v["Max Claim Count"], 4)

        h, _ = one_dragon._hotel_overlays()
        self.assertEqual(h["Hotel Level"], "摩登时代")
        self.assertEqual(h["Hotel Difficulty"], "IV")
        self.assertTrue(h["Hotel Claim Incentive"])
        self.assertEqual(h["Hotel Incentive Budget"], 120)

    def test_one_dragon_reads_new_daily_extension_subtask_configs(self):
        tasks = load_all_tasks()
        one_dragon = tasks["OneDragonTask"]
        telegraph = tasks["DailyTelegraphTask"]
        gift = tasks["PartnerGiftTask"]
        bounty = tasks["AutoBountyTask"]
        combat = tasks["AutoCombatTask"]

        telegraph.config["L形拖拽方向"] = "纵向优先"
        telegraph.config["交付后自动领奖"] = False
        telegraph.config["单栏拖拽重试次数"] = 3

        gift.config["目标角色"] = "劳伦,灰姑娘"
        gift.config["礼物筛选策略"] = "红心优先"
        gift.config["品质偏好"] = "金色优先"
        gift.config["每人每日赠送次数"] = 2

        bounty.config["允许悬赏类型"] = "巡街与讨伐"
        bounty.config["最高接取星级"] = 4
        bounty.config["最多完成轮数"] = 5
        combat.config["单轮最长战斗（秒）"] = 180

        one_dragon._executor = SimpleNamespace(
            onetime_tasks=[one_dragon, telegraph, gift, bounty],
            trigger_tasks=[combat],
        )
        t = one_dragon._telegraph_overlay()
        self.assertEqual(t["Telegraph Drag Mode"], "vertical_first")
        self.assertFalse(t["Telegraph Auto Claim"])
        self.assertEqual(t["Telegraph Drag Retries"], 3)

        g = one_dragon._partner_gift_overlay()
        self.assertEqual(g["Gift Target Partners"], "劳伦,灰姑娘")
        self.assertEqual(g["Gift Policy"], "favorite_first")
        self.assertEqual(g["Gift Rarity Mode"], "gold_first")
        self.assertEqual(g["Gift Max Per Partner"], 2)

        b, c = one_dragon._bounty_overlays()
        self.assertEqual(b["Bounty Category Mode"], "patrol_and_boss")
        self.assertEqual(b["Bounty Max Stars"], 4)
        self.assertEqual(b["Bounty Max Rounds"], 5)
        self.assertEqual(c["Max Combat Seconds"], 180)


class ConfigMigrationTest(unittest.TestCase):
    def setUp(self):
        self.tmp = ROOT / ".temp" / f"_tmp_ui_cfg_{uuid.uuid4().hex[:8]}"
        self.tmp.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_migrates_legacy_english_configs_and_is_idempotent(self):
        (self.tmp / "OneDragonTask.json").write_text(json.dumps({
            "Run Mall Monthly": False,
            "Run Todo Daily": True,
            "Claim Mail": False,
            "Run Estate": True,
            "Run Stamina": True,
            "Run Detective Pass": True,
            "Run Sign In": True,
            "Run Coffee Workshop": True,
            "Max Dungeon Runs": 3,
            "Training Category": "潜质探索",
            "Training Dungeon": "电激实验",
            "Training Multiplier": "double",
            "Training Stamina Budget": 180,
            "Fight In Dungeon": False,
            "Main World Features": "main_world_key_h",
            "Stage Plan Dot Offset X": 0.0789,
        }), encoding="utf-8")
        (self.tmp / "AutoCombatTask.json").write_text(json.dumps({
            "_enabled": True,
            "Use Ultimate": False,
            "React to Flash": True,
            "React to Flash Audio": False,
            "Max Combat Seconds": 300,
            "Combat Features": "combat_player_hp_bar",
        }), encoding="utf-8")
        (self.tmp / "LauncherTask.json").write_text(json.dumps({
            "Start Timeout": 900,
            "Title Screen Timeout": 180,
            "启用一键登录": True,
            "自动领取小月卡": False,
            "Start Button Texts": "开始游戏",
        }), encoding="utf-8")

        migrated = migrate_ui_configs(self.tmp)
        self.assertIn("OneDragonTask.json", migrated)
        self.assertIn("StaminaTask.json", migrated)
        self.assertIn("AutoCombatTask.json", migrated)
        self.assertIn("LauncherTask.json", migrated)

        od = json.loads((self.tmp / "OneDragonTask.json").read_text(encoding="utf-8"))
        self.assertEqual(od["商城月度采购"], False)
        self.assertEqual(od["邮箱领取"], False)
        self.assertEqual(od["城市地产派遣"], True)
        self.assertEqual(od["实验性日常项目"], ["活动签到"])
        self.assertEqual(od["实验性活动项目"], ["咖啡工坊"])
        self.assertNotIn("Stage Plan Dot Offset X", od)
        self.assertNotIn("Max Dungeon Runs", od)

        st = json.loads((self.tmp / "StaminaTask.json").read_text(encoding="utf-8"))
        self.assertEqual(st["历练分类"], "潜质探索")
        self.assertEqual(st["潜质探索副本"], "电激实验")
        self.assertEqual(st["领奖倍率"], "双倍 (60精力)")
        self.assertEqual(st["最大场次"], 3)
        self.assertEqual(st["精力预算"], 180)
        self.assertFalse(st["副本内自动战斗"])

        cb = json.loads((self.tmp / "AutoCombatTask.json").read_text(encoding="utf-8"))
        self.assertTrue(cb["_enabled"])
        self.assertFalse(cb["释放终结技（大招）"])
        self.assertFalse(cb["闪光提示音辅助"])
        self.assertEqual(cb["单轮最长战斗（秒）"], 300)
        self.assertNotIn("Combat Features", cb)

        lc = json.loads((self.tmp / "LauncherTask.json").read_text(encoding="utf-8"))
        self.assertEqual(lc["启动超时（秒）"], 900)
        self.assertEqual(lc["标题页超时（秒）"], 180)
        self.assertTrue(lc["启用一键登录"])
        self.assertNotIn("Start Button Texts", lc)

        # 幂等：再次迁移不应改写
        self.assertEqual(migrate_ui_configs(self.tmp), [])

    def test_stale_uncalibrated_defaults_are_reset_once(self):
        """校准常量并入默认配置后：旧 json 里仍等于旧默认值的键被删（下次加载按新默认值补齐），
        使用者改过的值不动；补齐后再迁移不再改写（幂等）。"""
        path = self.tmp / "SignInTask.json"
        path.write_text(json.dumps({
            "启用活动签到": False,
            "Sign Entry Open Key": "",                        # 旧默认值 → 删
            "Sign Entry Open Esc": False,                     # 旧默认值 → 删
            "Sign Page Title Texts": "活动签到,开幕签到,签到",   # 旧默认值 → 删
            "Sign Panel Tab Texts": "我的自定义页签",            # 使用者改过 → 保留
            "Sign Done Text": "已领取",
        }, ensure_ascii=False), encoding="utf-8")
        migrated = migrate_ui_configs(self.tmp)
        self.assertTrue(any(item.startswith("SignInTask.json") for item in migrated))
        data = json.loads(path.read_text(encoding="utf-8"))
        for key in ("Sign Entry Open Key", "Sign Entry Open Esc", "Sign Page Title Texts"):
            self.assertNotIn(key, data)
        self.assertEqual(data["Sign Panel Tab Texts"], "我的自定义页签")
        self.assertEqual(data["Sign Done Text"], "已领取")
        # 模拟 ok-script 下次加载：缺的键按新默认值补齐后再迁移，不应再改写
        from tasks.signin import SIGNIN_EXTRA_DEFAULTS
        for key in ("Sign Entry Open Key", "Sign Entry Open Esc", "Sign Page Title Texts"):
            data[key] = SIGNIN_EXTRA_DEFAULTS[key]
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(migrate_ui_configs(self.tmp), [])

    def test_promotes_legacy_experimental_dispatch_and_resets_stale_dispatch_region(self):
        od_path = self.tmp / "OneDragonTask.json"
        od_path.write_text(json.dumps({
            "商城月度采购": True,
            "待办事项": True,
            "邮箱领取": True,
            "城市地产收益": True,
            "历练清体力": True,
            "侦探行令": True,
            "实验性日常项目": ["活动签到", "一键派遣"],
            "实验性活动项目": [],
        }, ensure_ascii=False), encoding="utf-8")
        dp_path = self.tmp / "DispatchDailyTask.json"
        dp_path.write_text(json.dumps({
            "Dispatch Assist Entry Region": "0.5,0.0,1.0,0.5",
        }, ensure_ascii=False), encoding="utf-8")

        migrated = migrate_ui_configs(self.tmp)
        self.assertIn("OneDragonTask.json", migrated)
        self.assertTrue(any(item.startswith("DispatchDailyTask.json") for item in migrated))
        od = json.loads(od_path.read_text(encoding="utf-8"))
        self.assertEqual(od["城市地产派遣"], True)
        self.assertEqual(od["实验性日常项目"], ["活动签到"])
        dp = json.loads(dp_path.read_text(encoding="utf-8"))
        self.assertNotIn("Dispatch Assist Entry Region", dp)
        # 幂等
        self.assertEqual(migrate_ui_configs(self.tmp), [])

    def test_global_configs_are_pure_chinese_and_migrate_legacy_files(self):
        from tasks import game_env
        for option in config["global_configs"]:
            self.assertTrue(re.search(r"[\u4e00-\u9fff]", option.name), option.name)
            fields = build_config_fields(
                dict(option.default_config),
                descriptions=option.config_description,
                config_types=option.config_type,
                defaults=option.default_config,
            )
            self.assertGreaterEqual(len(fields), 5)
            self.assertLessEqual(len(fields), 6)
            for field in fields:
                self.assertTrue(re.search(r"[\u4e00-\u9fff]", field["key"]), field["key"])
                self.assertTrue(field["description"], field["key"])

        (self.tmp / "Game Install.json").write_text(json.dumps({
            "Install Root": r"D:\Game\SilverPalace",
            "Launcher Path": r"D:\Game\SilverPalace\Launcher.exe",
            "Game Exe": "SilverPalaceClient-Win64-Shipping.exe",
            "Allow TapTap Shortcut": False,
            "Clean Zombie Processes": True,
        }), encoding="utf-8")
        (self.tmp / "Combat Hotkey.json").write_text(json.dumps({
            "Skill Key": "r",
            "Ultimate Key": "q",
            "Execute Key": "f",
            "Dodge Key": "lshift",
            "Parry Key": "right",
            "Switch Keys": "1,2,3,4",
        }), encoding="utf-8")

        self.assertTrue(game_env.migrate_legacy_task_config(self.tmp))
        migrated = migrate_ui_configs(self.tmp)
        self.assertIn("战斗按键.json", migrated)

        gi = json.loads((self.tmp / "游戏安装.json").read_text(encoding="utf-8"))
        self.assertEqual(gi["游戏安装目录"], r"D:\Game\SilverPalace")
        self.assertEqual(gi["官方启动器路径"], r"D:\Game\SilverPalace\Launcher.exe")
        self.assertFalse(gi["允许 TapTap 快捷方式兜底"])
        self.assertTrue(gi["自动清理残留进程"])

        hk = json.loads((self.tmp / "战斗按键.json").read_text(encoding="utf-8"))
        self.assertEqual(hk["战技按键"], "r")
        self.assertNotIn("Extra Key", hk)
        self.assertNotIn("Lock Key", hk)


if __name__ == "__main__":
    unittest.main(verbosity=2)
