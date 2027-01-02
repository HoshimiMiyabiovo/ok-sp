"""白银之城「一条龙」（OneDragonTask）离线测试：不连真实窗口，mock 子流程与识别。

覆盖：注册与默认配置、完整步骤顺序与开关、单轮/多轮副本、进本按钮序列复用、
副本结束回主世界、战斗回合驱动、超时/战斗失败页直接点「复苏」（不消耗道具）并跳过领奖。
"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests._tmp_dirs import make_test_tmp_dir  # noqa: E402
from ok import BaseTask, TaskDisabledException

from tasks.combat.base_task import BaseCombatTask
from tasks.daily import TodoDailyFlowMixin
from tasks.detective_pass import DetectivePassFlowMixin
from tasks.estate import EstateFlowMixin
from tasks.framework.journal import PendingOperationError
from tasks.mail import MailClaimMixin
from tasks.mall import MallFlowMixin
from tasks.one_dragon import (
    DEFAULT_REVIVE_RETURN_TIMEOUT,
    FAILURE_PAGE_TEXT,
    REVIVE_BUTTON_TEXT,
    OneDragonTask,
)
from tasks.stamina import StaminaFlowMixin
from tasks.training_claim import TrainingClaimFlowMixin


class FakeExecutor:
    def __init__(self):
        self.check_enabled_calls = 0

    def check_enabled(self):
        self.check_enabled_calls += 1


class FakeJournal:
    path = "memory"

    def __init__(self):
        self.pending = None

    def has_pending(self):
        return self.pending is not None

    def pending_message(self):
        return "存在未核验记录" if self.pending is not None else ""

    def assert_clear(self):
        if self.pending is not None:
            raise PendingOperationError("存在未核验记录")

    def begin(self, plan):
        self.assert_clear()
        self.pending = plan
        return "token"

    def confirm(self, token, evidence=""):
        self.pending = None

    def mark_uncertain(self, token, reason):
        pass


class FakeOneDragon(OneDragonTask):
    """绕过 BaseTask.__init__（它会拉起运行时），只保留被测方法要用的字段。"""

    def __init__(self, config=None):
        # 既有步骤测试默认关掉商城月度检测与城市地产派遣；需要验证时单独传 True。
        self.config = {"Run Mall Monthly": False, "Run Estate Dispatch": False}
        self.config.update(config or {})
        self._executor = FakeExecutor()
        self.logs = []
        self._claim_journal_override = FakeJournal()
        self._init_combat_state()
        self._todo_claimed = 0

    def log_info(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def log_debug(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def log_warning(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def log_error(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def has_log(self, fragment):
        return any(fragment in line for line in self.logs)


class RegistrationAndDefaultsTest(unittest.TestCase):
    def test_registered_in_config_onetime_tasks(self):
        source = (ROOT / "config.py").read_text(encoding="utf-8")
        self.assertIn('"tasks.one_dragon", "OneDragonTask"', source)
        from config import config
        self.assertIn(["tasks.one_dragon", "OneDragonTask"], config["onetime_tasks"])
        self.assertIn(["tasks.mall", "MallMonthlyTask"], config["onetime_tasks"])
        self.assertNotIn(["tasks.mall", "MallMonthlyTask"], config["trigger_tasks"])

    def test_inherits_all_verified_flows_and_combat(self):
        self.assertTrue(issubclass(OneDragonTask, BaseCombatTask))
        self.assertTrue(issubclass(OneDragonTask, TodoDailyFlowMixin))
        self.assertTrue(issubclass(OneDragonTask, StaminaFlowMixin))
        self.assertTrue(issubclass(OneDragonTask, MailClaimMixin))
        self.assertTrue(issubclass(OneDragonTask, DetectivePassFlowMixin))
        self.assertTrue(issubclass(OneDragonTask, EstateFlowMixin))
        self.assertTrue(issubclass(OneDragonTask, TrainingClaimFlowMixin))
        self.assertTrue(issubclass(OneDragonTask, MallFlowMixin))

    def test_default_config_covers_one_dragon_and_reused_flows(self):
        def fake_base_init(self, *args, **kwargs):
            self.default_config = {}
            self.config = {}
            self.config_description = {}
            self.info = {}
            self._enabled = False
            self.name = ""
            self.description = ""
            self.logger = mock.Mock()

        with mock.patch.object(BaseTask, "__init__", fake_base_init):
            task = OneDragonTask()
        expected_steps = [
            "商城月度采购", "待办事项", "邮箱领取", "城市地产收益", "城市地产派遣",
            "历练清体力", "侦探行令", "实验性日常项目", "实验性活动项目",
        ]
        self.assertEqual(list(task.default_config), expected_steps)
        for key in expected_steps[:7]:
            self.assertTrue(task.default_config[key], key)
            self.assertIn(key, task.config_description, key)
        self.assertEqual(task.default_config["实验性日常项目"], [])
        self.assertEqual(task.default_config["实验性活动项目"], [])
        self.assertEqual(task.config_type["实验性日常项目"]["type"], "multi_selection")
        self.assertEqual(task.config_type["实验性活动项目"]["type"], "multi_selection")
        self.assertEqual(task.name, "一条龙")
        self.assertIn("历练清体力", task.config_description["历练清体力"])
        self.assertIn("自动战斗", task.config_description["历练清体力"])
        self.assertIn("审视弹", task.config_description["商城月度采购"])
        # 主从拆分后，子模块底层参数不再堆进一条龙
        for removed in ("Combat Features", "Stage Plan Dot Offset X", "Hotel Card Point", "Max Dungeon Runs"):
            self.assertNotIn(removed, task.default_config)


class RunFlowTest(unittest.TestCase):
    def test_run_requires_admin(self):
        task = FakeOneDragon()
        with mock.patch("tasks.one_dragon.is_admin", return_value=False):
            with self.assertRaises(TaskDisabledException) as ctx:
                task.run()
        self.assertIn("管理员", str(ctx.exception))

    def test_run_order_all_steps(self):
        task = FakeOneDragon({"Run Mall Monthly": True, "Run Estate Dispatch": True})
        order = []

        def mark(name, result=None):
            def side_effect(*args, **kwargs):
                order.append(name)
                return result
            return mock.Mock(side_effect=side_effect)

        with mock.patch("tasks.one_dragon.is_admin", return_value=True), \
                mock.patch.object(task, "_assert_claim_journal_clear", mark("journal")), \
                mock.patch.object(task, "_attach_game", mark("attach")), \
                mock.patch.object(task, "_ensure_main_world", mark("main_world")) as ensure, \
                mock.patch.object(task, "_seed_team_memory", mark("seed")), \
                mock.patch.object(task, "_run_mall_monthly_once", mark("mall", "商城月度采购完成")) as mall, \
                mock.patch.object(task, "_open_todo_page", mark("todo_page")), \
                mock.patch.object(task, "_select_city_tab", mark("city_tab")), \
                mock.patch.object(task, "_claim_visible_rewards", mark("claim", 2)), \
                mock.patch.object(task, "_return_to_main_world", mark("back_home")), \
                mock.patch.object(task, "_claim_mail_rewards", mark("mail")), \
                mock.patch.object(task, "_claim_city_estate", mark("estate", "普通收益已领取并核验")), \
                mock.patch.object(task, "_claim_estate_dispatch", mark("dispatch", "已开始 12 小时协助")), \
                mock.patch.object(task, "_run_dungeon_round", mark("dungeon")) as dungeon, \
                mock.patch.object(task, "_claim_detective_pass", mark("pass", (True, False))):
            task.run()

        self.assertEqual(
            order,
            ["journal", "attach", "main_world", "seed", "mall", "todo_page", "city_tab",
             "claim", "back_home", "mail", "estate", "dispatch", "dungeon", "pass", "main_world"],
        )
        self.assertEqual(ensure.call_args_list, [
            mock.call("一条龙", "onedragon_not_main_world"),
            mock.call("一条龙收尾", "onedragon_return_main_world_failed"),
        ])
        dungeon.assert_called_once_with(1)
        mall.assert_called_once_with()
        self.assertEqual(task._todo_claimed, 2)
        self.assertTrue(task.has_log("商城月度采购完成"))
        self.assertTrue(task.has_log("待办领取 2 项"))
        self.assertTrue(task.has_log("邮箱领取完成"))
        self.assertTrue(task.has_log("城市地产普通收益已领取并核验"))
        self.assertTrue(task.has_log("城市地产派遣 已开始 12 小时协助"))
        self.assertTrue(task.has_log("历练副本 1 轮"))
        self.assertTrue(task.has_log("纪事已收"))
        self.assertTrue(task.has_log("一条龙完成"))

    def test_run_skips_disabled_steps(self):
        task = FakeOneDragon({
            "Run Todo Daily": False, "Claim Mail": False, "Run Estate": False,
            "Run Estate Dispatch": False, "Run Stamina": False, "Run Detective Pass": False,
        })
        with mock.patch("tasks.one_dragon.is_admin", return_value=True), \
                mock.patch.object(task, "_assert_claim_journal_clear"), \
                mock.patch.object(task, "_attach_game"), \
                mock.patch.object(task, "_ensure_main_world") as ensure, \
                mock.patch.object(task, "_seed_team_memory"), \
                mock.patch.object(task, "_open_todo_page") as todo, \
                mock.patch.object(task, "_claim_mail_rewards") as mail, \
                mock.patch.object(task, "_claim_city_estate") as estate, \
                mock.patch.object(task, "_claim_estate_dispatch") as dispatch, \
                mock.patch.object(task, "_run_dungeon_round") as dungeon, \
                mock.patch.object(task, "_claim_detective_pass") as detective_pass:
            task.run()
        todo.assert_not_called()
        mail.assert_not_called()
        estate.assert_not_called()
        dispatch.assert_not_called()
        dungeon.assert_not_called()
        detective_pass.assert_not_called()
        self.assertEqual(ensure.call_count, 2)
        self.assertTrue(task.has_log("未启用任何步骤"))

    def test_run_mall_monthly_detects_state_once_per_month(self):
        task = FakeOneDragon({
            "Run Mall Monthly": True, "Run Todo Daily": False, "Claim Mail": False,
            "Run Estate": False, "Run Stamina": False, "Run Detective Pass": False,
        })
        tmp = make_test_tmp_dir(self, "tmp_onedragon_")
        task.mall_state_path = str(tmp / "mall-state.json")
        with mock.patch("tasks.one_dragon.is_admin", return_value=True), \
                mock.patch.object(task, "_assert_claim_journal_clear"), \
                mock.patch.object(task, "_attach_game"), \
                mock.patch.object(task, "_ensure_main_world"), \
                mock.patch.object(task, "_seed_team_memory"), \
                mock.patch.object(task, "_purchase_monthly_mall",
                                  return_value="审视弹 x5（消耗 300）；解谜弹 x5（消耗 300）") as buy, \
                mock.patch("tasks.mall.current_month_key", return_value="2026-12"):
            task.run()
            self.assertEqual(buy.call_count, 1)
            self.assertTrue(task.has_log("商城月度采购完成"))
            task.run()
            self.assertEqual(buy.call_count, 1, "同月第二次一条龙只检测状态并跳过")
            self.assertTrue(task.has_log("商城月度采购 2026-12 已采购（跳过）"))

    def test_run_mall_monthly_switch_off_skips_check(self):
        task = FakeOneDragon({
            "Run Mall Monthly": False, "Run Todo Daily": False, "Claim Mail": False,
            "Run Estate": False, "Run Stamina": False, "Run Detective Pass": False,
        })
        with mock.patch("tasks.one_dragon.is_admin", return_value=True), \
                mock.patch.object(task, "_assert_claim_journal_clear"), \
                mock.patch.object(task, "_attach_game"), \
                mock.patch.object(task, "_ensure_main_world"), \
                mock.patch.object(task, "_seed_team_memory"), \
                mock.patch.object(task, "_run_mall_monthly_once") as mall:
            task.run()
        mall.assert_not_called()

    def test_run_repeats_dungeon_rounds(self):
        task = FakeOneDragon({
            "Run Todo Daily": False, "Claim Mail": False, "Run Estate": False,
            "Max Dungeon Runs": 2, "Run Detective Pass": False,
        })
        with mock.patch("tasks.one_dragon.is_admin", return_value=True), \
                mock.patch.object(task, "_assert_claim_journal_clear"), \
                mock.patch.object(task, "_attach_game"), \
                mock.patch.object(task, "_ensure_main_world"), \
                mock.patch.object(task, "_seed_team_memory"), \
                mock.patch.object(task, "_run_dungeon_round") as dungeon:
            task.run()
        self.assertEqual(dungeon.call_args_list, [mock.call(1), mock.call(2)])
        self.assertTrue(task.has_log("历练副本 2 轮"))

    def test_run_todo_step_order(self):
        task = FakeOneDragon()
        order = []
        with mock.patch.object(task, "_open_todo_page", side_effect=lambda: order.append("page")), \
                mock.patch.object(task, "_select_city_tab", side_effect=lambda: order.append("tab")), \
                mock.patch.object(task, "_claim_visible_rewards", side_effect=lambda: order.append("claim") or 3), \
                mock.patch.object(task, "_return_to_main_world", side_effect=lambda: order.append("back")):
            task._run_todo_step()
        self.assertEqual(order, ["page", "tab", "claim", "back"])
        self.assertEqual(task._todo_claimed, 3)
        self.assertTrue(task.has_log("本次领取 3 项"))

    def test_run_summary_reports_claim_cost(self):
        task = FakeOneDragon({
            "Run Todo Daily": False, "Claim Mail": False, "Run Estate": False,
            "Max Dungeon Runs": 2, "Run Detective Pass": False,
        })
        claims = [
            {"run": 1, "multiplier": 1, "cost": 30},
            {"run": 2, "multiplier": 2, "cost": 60},
        ]
        with mock.patch("tasks.one_dragon.is_admin", return_value=True), \
                mock.patch.object(task, "_assert_claim_journal_clear"), \
                mock.patch.object(task, "_attach_game"), \
                mock.patch.object(task, "_ensure_main_world"), \
                mock.patch.object(task, "_seed_team_memory"), \
                mock.patch.object(task, "_run_dungeon_round", side_effect=claims):
            task.run()
        self.assertTrue(task.has_log("历练副本 2 轮（领奖 2 次，共消耗精力 90）"))

    def test_run_summary_reports_revive_without_reward(self):
        task = FakeOneDragon({
            "Run Todo Daily": False, "Claim Mail": False, "Run Estate": False,
            "Max Dungeon Runs": 2, "Run Detective Pass": False,
        })
        results = [
            {"run": 1, "revived": True},
            {"run": 2, "multiplier": 1, "cost": 30},
        ]
        with mock.patch("tasks.one_dragon.is_admin", return_value=True), \
                mock.patch.object(task, "_assert_claim_journal_clear"), \
                mock.patch.object(task, "_attach_game"), \
                mock.patch.object(task, "_ensure_main_world"), \
                mock.patch.object(task, "_seed_team_memory"), \
                mock.patch.object(task, "_run_dungeon_round", side_effect=results):
            task.run()
        self.assertTrue(task.has_log(
            "历练副本 2 轮（领奖 1 次，共消耗精力 30，战斗失败复苏 1 次未领奖）"))

    def test_run_dungeon_round_reuses_stamina_flow_then_waits(self):
        task = FakeOneDragon()
        order = []
        claim = {"run": 2, "multiplier": 1, "cost": 30,
                 "stamina_before": 120, "stamina_max": 240}
        names = (
            "_reset_dungeon_progress", "_open_training_tab", "_select_training_category",
            "_open_dungeon_entry",
            "_approach_open_prompt", "_press_open_prompt", "_enter_dungeon",
        )
        patches = [mock.patch.object(task, name, side_effect=lambda n=name: order.append(n))
                   for name in names]
        patches.append(mock.patch.object(
            task, "_wait_dungeon_finished", side_effect=lambda idx: order.append(f"wait_{idx}")))
        patches.append(mock.patch.object(
            task, "_claim_training_reward",
            side_effect=lambda idx: order.append(f"claim_{idx}") or claim))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        result = task._run_dungeon_round(2)
        self.assertEqual(order, list(names) + ["wait_2", "claim_2"])
        self.assertEqual(result, claim)
        self.assertTrue(task.has_log("第 2 轮已进入副本"))
        self.assertTrue(task.has_log("第 2 轮领奖完成"))
        self.assertTrue(task.has_log("消耗 30 精力"))

    def test_seed_team_memory_logs_or_ignores_failure(self):
        task = FakeOneDragon()
        with mock.patch.object(task, "seed_team_memory", return_value=3):
            task._seed_team_memory()
        self.assertTrue(task.has_log("记住 3 个队伍头像"))
        task2 = FakeOneDragon()
        with mock.patch.object(task2, "seed_team_memory", side_effect=RuntimeError("boom")):
            task2._seed_team_memory()
        self.assertTrue(task2.has_log("预读队伍头像失败"))

    def test_run_dungeon_round_skips_reward_when_revived(self):
        task = FakeOneDragon()
        names = (
            "_reset_dungeon_progress", "_open_training_tab", "_select_training_category",
            "_open_dungeon_entry", "_approach_open_prompt", "_press_open_prompt",
            "_enter_dungeon",
        )
        for name in names:
            patch = mock.patch.object(task, name)
            patch.start()
            self.addCleanup(patch.stop)
        with mock.patch.object(task, "_wait_dungeon_finished", return_value="revived"), \
                mock.patch.object(task, "_claim_training_reward") as claim:
            result = task._run_dungeon_round(1)
        claim.assert_not_called()
        self.assertEqual(result, {"run": 1, "revived": True})
        self.assertTrue(task.has_log("本轮跳过领奖"))

    def test_ensure_main_world_forwards_explicit_screenshot_name(self):
        task = FakeOneDragon({"Main World Features": "main_world_key_h"})
        with mock.patch.object(task, "_wait_main_world", return_value=False), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._ensure_main_world("一条龙", "onedragon_not_main_world")
        self.assertIn("一条龙必须从主世界开始", str(ctx.exception))
        shot.assert_called_once_with("onedragon_not_main_world")


class DungeonFinishTest(unittest.TestCase):
    def test_returns_when_main_world_confirmed(self):
        task = FakeOneDragon()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_detect_failure_page", return_value=False), \
                mock.patch.object(task, "_is_main_world", return_value=True), \
                mock.patch.object(task, "run_combat_round") as combat:
            task._wait_dungeon_finished(1)
        combat.assert_not_called()
        self.assertTrue(task.has_log("第 1 轮副本结束，已回到主世界"))

    def test_defeat_page_revives_and_returns_revived(self):
        task = FakeOneDragon()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_detect_failure_page", return_value=True), \
                mock.patch.object(task, "_handle_defeat_page", return_value=True) as handle, \
                mock.patch.object(task, "_is_main_world") as main_world, \
                mock.patch.object(task, "run_combat_round") as combat:
            outcome = task._wait_dungeon_finished(1)
        self.assertEqual(outcome, "revived")
        handle.assert_called_once_with(1)
        main_world.assert_not_called()
        combat.assert_not_called()

    def test_drives_combat_round_while_in_combat(self):
        task = FakeOneDragon()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_detect_failure_page", return_value=False), \
                mock.patch.object(task, "_is_main_world", side_effect=[False, True]), \
                mock.patch.object(task, "in_combat", return_value=True), \
                mock.patch.object(task, "run_combat_round") as combat:
            task._wait_dungeon_finished(1)
        combat.assert_called_once_with(max_seconds=600.0)
        self.assertTrue(task.has_log("已回到主世界"))

    def test_waits_poll_interval_when_not_in_combat(self):
        task = FakeOneDragon()
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_detect_failure_page", return_value=False), \
                mock.patch.object(task, "_is_main_world", side_effect=[False, True]), \
                mock.patch.object(task, "in_combat", return_value=False), \
                mock.patch.object(task, "_safe_sleep") as sleep:
            task._wait_dungeon_finished(1)
        sleep.assert_called_once_with(0.5)

    def test_reads_progress_while_waiting_and_logs_it_on_return(self):
        task = FakeOneDragon()

        def fake_update():
            task._dungeon_progress = {"kills": 7, "total": 10, "max_kills": 7, "countdown": 12}

        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_detect_failure_page", return_value=False), \
                mock.patch.object(task, "_is_main_world", side_effect=[False, True]), \
                mock.patch.object(task, "in_combat", return_value=False), \
                mock.patch.object(task, "_safe_sleep"), \
                mock.patch.object(task, "_update_dungeon_progress", side_effect=fake_update) as upd:
            task._wait_dungeon_finished(1)
        # 轮询中更新一次 + 确认回到主世界后再刷新一次（防 run_combat_round 阻塞后的缓存陈旧）
        self.assertEqual(upd.call_count, 2)
        self.assertTrue(task.has_log("第 1 轮副本结束，已回到主世界"))
        self.assertTrue(task.has_log("击败所有敌人 7/10，倒计时 00:12"))

    def test_fight_disabled_only_waits(self):
        task = FakeOneDragon({"Fight In Dungeon": False})
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_detect_failure_page", return_value=False), \
                mock.patch.object(task, "_is_main_world", side_effect=[False, True]), \
                mock.patch.object(task, "in_combat", return_value=True), \
                mock.patch.object(task, "run_combat_round") as combat, \
                mock.patch.object(task, "_safe_sleep"):
            task._wait_dungeon_finished(1)
        combat.assert_not_called()

    def test_timeout_fails_with_evidence(self):
        task = FakeOneDragon({"Dungeon Timeout": 1})
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_detect_failure_page", return_value=False), \
                mock.patch.object(task, "_is_main_world", return_value=False), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]), \
                mock.patch("tasks.one_dragon.time.time", side_effect=[100.0, 102.0]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._wait_dungeon_finished(1)
        self.assertIn("超过 1s", str(ctx.exception))
        shot.assert_called_once_with("onedragon_dungeon_timeout")

    def test_failure_text_configurable_and_detector_uses_it(self):
        task = FakeOneDragon({"Failure Page Text": "自定义失败页"})
        self.assertEqual(task._failure_text(), "自定义失败页")
        with mock.patch.object(task, "_find_boxes_containing", return_value=[SimpleNamespace()]) as find:
            self.assertTrue(task._detect_failure_page())
        find.assert_called_once_with("自定义失败页")
        self.assertEqual(FakeOneDragon()._failure_text(), FAILURE_PAGE_TEXT)

    def test_combat_round_should_stop_uses_failure_detection(self):
        task = FakeOneDragon()
        with mock.patch.object(task, "_detect_failure_page", return_value=True):
            self.assertTrue(task.combat_round_should_stop())
        with mock.patch.object(task, "_detect_failure_page", return_value=False):
            self.assertFalse(task.combat_round_should_stop())


class ReviveTest(unittest.TestCase):
    @staticmethod
    def _box(name, x, y, width, height):
        return SimpleNamespace(name=name, x=x, y=y, width=width, height=height)

    def test_handle_defeat_page_clicks_revive_and_confirms_main_world(self):
        task = FakeOneDragon()
        title = self._box("战斗失败", 900, 228, 127, 30)
        revive = self._box("复苏", 928, 974, 62, 31)
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_find_boxes_containing", return_value=[title]) as find_title, \
                mock.patch.object(task, "_find_boxes", return_value=[revive]) as find_revive, \
                mock.patch.object(task, "slow_click_box") as slow_click, \
                mock.patch.object(task, "_wait_main_world", return_value=True) as wait, \
                mock.patch.object(task, "_begin_claim") as begin_claim:
            self.assertTrue(task._handle_defeat_page(1))
        find_title.assert_called_once_with(FAILURE_PAGE_TEXT)
        find_revive.assert_called_once_with(REVIVE_BUTTON_TEXT)
        slow_click.assert_called_once_with(revive, hold=0.15)
        wait.assert_called_once_with(DEFAULT_REVIVE_RETURN_TIMEOUT)
        begin_claim.assert_not_called()
        self.assertTrue(task.has_log("直接点击「复苏」（不消耗道具）"))
        self.assertTrue(task.has_log("本轮未通关、不领奖"))

    def test_find_revive_button_requires_button_below_title(self):
        task = FakeOneDragon()
        title = self._box("战斗失败", 900, 900, 120, 30)
        above = self._box("复苏", 928, 200, 60, 30)
        with mock.patch.object(task, "_find_boxes", return_value=[above]):
            self.assertIsNone(task._find_revive_button(title))
        below = self._box("复苏", 928, 974, 62, 31)
        with mock.patch.object(task, "_find_boxes", return_value=[above, below]):
            self.assertIs(task._find_revive_button(title), below)

    def test_handle_defeat_page_without_revive_button_fails_with_evidence(self):
        task = FakeOneDragon()
        title = self._box("战斗失败", 900, 228, 127, 30)
        with mock.patch.object(task, "_foreground_frame"), \
                mock.patch.object(task, "_find_boxes_containing", return_value=[title]), \
                mock.patch.object(task, "_find_boxes", return_value=[]), \
                mock.patch.object(task, "_safe_sleep"), \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]), \
                mock.patch.object(task, "click") as click, \
                mock.patch("tasks.one_dragon.time.time", side_effect=[0.0, 1.0, 4.0]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._handle_defeat_page(1)
        message = str(ctx.exception)
        self.assertIn("未识别到位于标题下方", message)
        self.assertIn("复苏", message)
        shot.assert_called_once_with("onedragon_dungeon_defeat_revive_missing")
        click.assert_not_called()

    def test_click_revive_times_out_waiting_for_main_world(self):
        task = FakeOneDragon({"Revive Return Timeout": 5})
        revive = self._box("复苏", 928, 974, 62, 31)
        with mock.patch.object(task, "slow_click_box") as slow_click, \
                mock.patch.object(task, "_wait_main_world", return_value=False) as wait, \
                mock.patch.object(task, "screenshot") as shot, \
                mock.patch.object(task, "ocr", return_value=[]):
            with self.assertRaises(TaskDisabledException) as ctx:
                task._click_revive_button(1, revive)
        self.assertIn("5s 内未确认回到主世界", str(ctx.exception))
        shot.assert_called_once_with("onedragon_dungeon_revive_failed")
        wait.assert_called_once_with(5)
        slow_click.assert_called_once_with(revive, hold=0.15)

    def test_mail_and_mall_close_reward_overlay_do_not_collide_in_mro(self):
        from tasks.mail import MailClaimMixin
        from tasks.mall import MallFlowMixin
        self.assertIs(OneDragonTask._close_reward_overlay, MailClaimMixin._close_reward_overlay)
        self.assertIs(
            OneDragonTask._close_mall_reward_overlay,
            MallFlowMixin._close_mall_reward_overlay,
        )

    def test_roam_and_signin_skeleton_hooks_do_not_collide_in_mro(self):
        from tasks.roam import RoamGiftFlowMixin, RoamGiftTask
        from tasks.signin import SignInFlowMixin, SignInTask
        bare = ("read_view", "decide", "verify", "point_key_for", "action_effect", "run_module")
        for mixin in (RoamGiftFlowMixin, SignInFlowMixin):
            for name in bare:
                self.assertNotIn(name, mixin.__dict__, f"{mixin.__name__}.{name}")
        for leaf in (RoamGiftTask, SignInTask):
            for name in bare:
                self.assertIn(name, leaf.__dict__, f"{leaf.__name__}.{name}")
        for name in bare:
            self.assertIsNone(getattr(OneDragonTask, name, None), name)


class DailyItemsTest(unittest.TestCase):
    """确认一条龙会结构化产出 DailyItems，供 GameAuto 进度卡逐项落库展示。"""

    def test_daily_items_recorded_for_full_run(self):
        task = FakeOneDragon({
            "Run Mall Monthly": True,
            "Run Todo Daily": True,
            "Claim Mail": True,
            "Run Estate": True,
            "Run Estate Dispatch": True,
            "Run Stamina": True,
            "Max Dungeon Runs": 1,
            "Run Detective Pass": True,
        })
        def _fake_mail():
            task._mail_claim_outcome = "gray"

        with mock.patch("tasks.one_dragon.is_admin", return_value=True), \
                mock.patch.object(task, "_assert_claim_journal_clear"), \
                mock.patch.object(task, "_attach_game"), \
                mock.patch.object(task, "_ensure_main_world"), \
                mock.patch.object(task, "_seed_team_memory"), \
                mock.patch.object(task, "_run_mall_monthly_once",
                                  return_value="商城月度采购 2027-01 已采购（跳过）"), \
                mock.patch.object(task, "_run_todo_step"), \
                mock.patch.object(task, "_claim_mail_rewards", side_effect=_fake_mail), \
                mock.patch.object(task, "_claim_city_estate",
                                  return_value="普通收益已领取并核验"), \
                mock.patch.object(task, "_claim_estate_dispatch",
                                  return_value="已开始 12 小时协助"), \
                mock.patch.object(task, "_run_dungeon_round",
                                  return_value={"run": 1, "multiplier": 1, "cost": 30}), \
                mock.patch.object(task, "_claim_detective_pass",
                                  return_value=(False, False)):
            task.run()

        items = {item["key"]: item for item in task.info["DailyItems"]}
        self.assertEqual(
            list(items.keys()),
            ["商城月度采购", "待办事项", "邮箱领取", "城市地产收益", "城市地产派遣", "历练清体力", "侦探行令"],
        )
        self.assertEqual(items["商城月度采购"]["status"], "already")
        self.assertEqual(items["待办事项"]["status"], "already")
        self.assertEqual(items["邮箱领取"]["status"], "already")
        self.assertEqual(items["城市地产收益"]["status"], "success")
        self.assertEqual(items["城市地产派遣"]["status"], "success")
        self.assertEqual(items["历练清体力"]["status"], "success")
        self.assertEqual(items["侦探行令"]["status"], "already")

    def test_daily_items_marks_stamina_pending_when_incomplete(self):
        task = FakeOneDragon({
            "Run Mall Monthly": False,
            "Run Todo Daily": False,
            "Claim Mail": False,
            "Run Estate": False,
            "Run Stamina": True,
            "Run Detective Pass": False,
        })
        session = {
            "claims": [],
            "revives": [],
            "rounds": 0,
            "skipped": True,
            "reason": "培养目标无可刷条目",
            "stamina_incomplete": True,
            "remaining_stamina": 240,
        }
        with mock.patch("tasks.one_dragon.is_admin", return_value=True), \
                mock.patch.object(task, "_assert_claim_journal_clear"), \
                mock.patch.object(task, "_attach_game"), \
                mock.patch.object(task, "_ensure_main_world"), \
                mock.patch.object(task, "_seed_team_memory"), \
                mock.patch.object(task, "_is_legacy_training_config", return_value=False), \
                mock.patch.object(task, "run_training_session", return_value=session):
            task.run()

        items = task.info["DailyItems"]
        self.assertEqual(len(items), 1)
        stamina = items[0]
        self.assertEqual(stamina["key"], "历练清体力")
        self.assertEqual(stamina["status"], "pending")
        self.assertEqual(stamina["current"], 240)
        self.assertIsNone(stamina["total"])
        self.assertIn("仍剩精力 240", stamina["message"])

    def test_daily_items_marks_failed_step_and_preserves_prior_items(self):
        task = FakeOneDragon({
            "Run Mall Monthly": True,
            "Run Todo Daily": False,
            "Claim Mail": True,
            "Run Estate": True,
            "Run Stamina": False,
            "Run Detective Pass": False,
        })
        with mock.patch("tasks.one_dragon.is_admin", return_value=True), \
                mock.patch.object(task, "_assert_claim_journal_clear"), \
                mock.patch.object(task, "_attach_game"), \
                mock.patch.object(task, "_ensure_main_world"), \
                mock.patch.object(task, "_seed_team_memory"), \
                mock.patch.object(task, "_run_mall_monthly_once",
                                  return_value="商城月度采购 2027-01 已采购（跳过）"), \
                mock.patch.object(task, "_claim_mail_rewards"), \
                mock.patch.object(task, "_claim_city_estate",
                                  side_effect=TaskDisabledException("地产页面未打开")), \
                mock.patch.object(task, "_step_resilient",
                                  side_effect=lambda _label, action: action()):
            with self.assertRaises(TaskDisabledException):
                task.run()

        items = {item["key"]: item for item in task.info["DailyItems"]}
        self.assertEqual(items["商城月度采购"]["status"], "already")
        self.assertEqual(items["邮箱领取"]["status"], "success")
        self.assertEqual(items["城市地产收益"]["status"], "failed")
        self.assertIn("地产页面未打开", items["城市地产收益"]["message"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
