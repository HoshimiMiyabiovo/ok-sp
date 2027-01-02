"""一条龙 2026-12-21 扩展功能接线测试（离线）：新开关默认关闭、步骤顺序、配置合并。"""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ok import BaseTask

from tasks.one_dragon import OneDragonTask


class FakeExecutor:
    def __init__(self):
        self.check_enabled_calls = 0

    def check_enabled(self):
        self.check_enabled_calls += 1


class FakeJournal:
    path = "memory"

    def has_pending(self):
        return False

    def pending_message(self):
        return ""

    def assert_clear(self):
        return None

    def begin(self, plan):
        return "token"

    def confirm(self, token, evidence=""):
        return None

    def mark_uncertain(self, token, reason):
        return None


class FakeOneDragon(OneDragonTask):
    def __init__(self, config=None):
        self.config = {}
        self.config.update(config or {})
        self._executor = FakeExecutor()
        self.logs = []
        self._claim_journal_override = FakeJournal()
        self._init_combat_state()
        self._todo_claimed = 0
        self._training_claims = []
        self._training_revives = []
        self.name = "一条龙"

    def log_info(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def log_debug(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def log_warning(self, message, *args, **kwargs):
        self.logs.append(str(message))

    def log_error(self, message, *args, **kwargs):
        self.logs.append(str(message))


NEW_SWITCHES = (
    "Run Roam Gifts", "Run Sign In", "Run Estate Dispatch", "Run Stage Plan",
    "Run Active Boost", "Run Coffee Workshop", "Run Vine Gambit", "启用希尔伯特旅馆",
)


class OneDragonDefaultsTest(unittest.TestCase):
    def test_new_switches_default_off_and_described(self):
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
        # 前 7 个已实机/已校准日常步骤排最前、默认开；其余实验性扩展项收进两个多选组、默认空
        self.assertEqual(
            list(task.default_config),
            ["商城月度采购", "待办事项", "邮箱领取", "城市地产收益", "城市地产派遣",
             "历练清体力", "侦探行令", "实验性日常项目", "实验性活动项目"],
        )
        self.assertEqual(task.default_config["实验性日常项目"], [])
        self.assertEqual(task.default_config["实验性活动项目"], [])
        self.assertEqual(
            task.config_type["实验性日常项目"]["options"],
            ["漫游足迹礼盒", "活动签到", "阶段计划", "每日发报", "同谋赠礼", "自动悬赏", "补活跃"],
        )
        self.assertEqual(
            task.config_type["实验性活动项目"]["options"],
            ["咖啡工坊", "红藤秘弈", "希尔伯特旅馆"],
        )
        for key in task.default_config:
            self.assertIn(key, task.config_description, key)
        # 咖啡补活跃回调已注入
        self.assertTrue(callable(getattr(task, "coffee_runner", None)))

    def test_inherits_new_flow_mixins(self):
        from tasks.active_boost import ActiveBoostFlowMixin
        from tasks.bounty import BountyFlowMixin
        from tasks.coffee_flow import CoffeeFlowMixin
        from tasks.dispatch import DispatchFlowMixin
        from tasks.hotel import HotelFlowMixin
        from tasks.partner_gift import PartnerGiftFlowMixin
        from tasks.resilience import ResilienceMixin
        from tasks.roam import RoamGiftFlowMixin
        from tasks.signin import SignInFlowMixin
        from tasks.stage_plan import StagePlanFlowMixin
        from tasks.telegraph import TelegraphFlowMixin
        from tasks.training_flow import TrainingFlowMixin
        from tasks.vine_flow import VineFlowMixin
        for mixin in (ResilienceMixin, ActiveBoostFlowMixin, CoffeeFlowMixin, DispatchFlowMixin,
                      HotelFlowMixin, RoamGiftFlowMixin, SignInFlowMixin, StagePlanFlowMixin,
                      TelegraphFlowMixin, PartnerGiftFlowMixin, BountyFlowMixin,
                      TrainingFlowMixin, VineFlowMixin):
            self.assertTrue(issubclass(OneDragonTask, mixin), mixin.__name__)


class OneDragonExtendedFlowTest(unittest.TestCase):
    def test_optional_steps_run_in_configured_order(self):
        task = FakeOneDragon({
            "Run Mall Monthly": False, "Run Todo Daily": False, "Claim Mail": False,
            "Run Estate": False, "Run Stamina": False, "Run Detective Pass": False,
            "Run Roam Gifts": True, "Run Sign In": True, "Run Estate Dispatch": True,
            "Run Stage Plan": True, "Run Daily Telegraph": True, "Run Partner Gift": True,
            "Run Auto Bounty": True, "Run Active Boost": True, "Run Coffee Workshop": True,
            "Run Vine Gambit": True, "启用希尔伯特旅馆": True,
        })
        order = []

        def mark(name, result=None):
            def side_effect(*args, **kwargs):
                order.append(name)
                return result
            return mock.Mock(side_effect=side_effect)

        with mock.patch("tasks.one_dragon.is_admin", return_value=True), \
                mock.patch.object(task, "_assert_claim_journal_clear", mark("journal")), \
                mock.patch.object(task, "_attach_game", mark("attach")), \
                mock.patch.object(task, "_ensure_main_world", mark("main_world")), \
                mock.patch.object(task, "_seed_team_memory", mark("seed")), \
                mock.patch.object(task, "run_roam_flow", mark("roam", SimpleNamespace(note="已领 40")), create=True), \
                mock.patch.object(task, "run_signin_flow", mark("signin", SimpleNamespace(note="已签到")), create=True), \
                mock.patch.object(task, "_claim_mail_rewards", mark("mail")) as mail, \
                mock.patch.object(task, "_claim_estate_dispatch", mark("dispatch", "已派遣")), \
                mock.patch.object(task, "_claim_stage_plan", mark("stage", "已处理 1 张")), \
                mock.patch.object(task, "_run_daily_telegraph", mark("telegraph", "已交付")), \
                mock.patch.object(task, "_run_partner_gift", mark("gift", "共送出 1 份")), \
                mock.patch.object(task, "_run_auto_bounty", mark("bounty", "执行 1 轮")), \
                mock.patch.object(task, "_run_active_boost", mark("boost", "已补活跃")), \
                mock.patch.object(task, "_run_coffee_workshop", mark("coffee", {"summary": "咖啡 1 局"})), \
                mock.patch.object(task, "_run_vine_gambit_step", mark("vine")), \
                mock.patch.object(task, "_run_hilbert_hotel", mark("hotel", "旅馆完成")):
            task.run()
        self.assertFalse(mail.called)
        self.assertEqual(
            order,
            ["journal", "attach", "main_world", "seed", "roam", "signin", "dispatch",
             "stage", "telegraph", "gift", "bounty", "boost", "coffee", "vine", "hotel", "main_world"],
        )
        joined = "；".join(task.logs)
        self.assertIn("漫游足迹礼盒 已领 40", joined)
        self.assertIn("活动签到 已签到", joined)
        self.assertIn("城市地产派遣 已派遣", joined)
        self.assertIn("阶段计划 已处理 1 张", joined)
        self.assertIn("每日发报 已交付", joined)
        self.assertIn("同谋赠礼 共送出 1 份", joined)
        self.assertIn("自动悬赏 执行 1 轮", joined)
        self.assertIn("补活跃 已补活跃", joined)
        self.assertIn("咖啡工坊 咖啡 1 局", joined)
        self.assertIn("红藤秘弈已执行", joined)
        self.assertIn("希尔伯特旅馆 旅馆完成", joined)

    def test_dispatch_and_active_boost_subtask_gates_forced_on(self):
        # 2026-12-27 实机/走读：子任务默认 Run Estate Dispatch / Run Active Boost=False，
        # 一条龙勾选后必须显式打开（且一条龙跑派遣时关掉 Dispatch Claim Income 避免重复领普通收益）。
        task = FakeOneDragon({
            "商城月度采购": False, "待办事项": False, "邮箱领取": False,
            "城市地产收益": False, "城市地产派遣": True,
            "历练清体力": False, "侦探行令": False,
            "实验性日常项目": ["补活跃"],
        })
        seen = {}

        def dispatch():
            seen["dispatch"] = task.config.get("Run Estate Dispatch")
            seen["claim_income"] = task.config.get("Dispatch Claim Income")
            return "暂无地标建筑，跳过"

        def boost():
            seen["boost"] = task.config.get("Run Active Boost")
            return "已补活跃"

        with mock.patch("tasks.one_dragon.is_admin", return_value=True), \
                mock.patch.object(task, "_assert_claim_journal_clear"), \
                mock.patch.object(task, "_attach_game"), \
                mock.patch.object(task, "_ensure_main_world"), \
                mock.patch.object(task, "_seed_team_memory"), \
                mock.patch.object(task, "_claim_estate_dispatch", side_effect=dispatch), \
                mock.patch.object(task, "_run_active_boost", side_effect=boost):
            task.run()
        self.assertIs(seen["dispatch"], True)
        self.assertIs(seen["claim_income"], False)
        self.assertIs(seen["boost"], True)
        joined = "；".join(task.logs)
        self.assertIn("城市地产派遣 暂无地标建筑，跳过", joined)
        self.assertIn("补活跃 已补活跃", joined)
        # 临时合并视图结束后恢复，不污染宿主配置
        self.assertNotIn("Run Estate Dispatch", task.config)
        self.assertNotIn("Dispatch Claim Income", task.config)
        self.assertNotIn("Run Active Boost", task.config)

    def test_enhanced_training_uses_session_instead_of_legacy_loop(self):
        task = FakeOneDragon({
            "Run Mall Monthly": False, "Run Todo Daily": False, "Claim Mail": False,
            "Run Estate": False, "Run Estate Dispatch": False, "Run Detective Pass": False,
            "Run Stamina": True, "Training Max Runs": 2, "Training Stamina Budget": 120,
            "Training Category": "日常筹备", "Training Dungeon": "实战锻炼",
        })
        session = {"ok": True, "skipped": False, "legacy": False, "claims": [{"cost": 30}],
                   "revives": [], "weekly_trial": False, "rounds": 1, "reason": ""}
        with mock.patch("tasks.one_dragon.is_admin", return_value=True), \
                mock.patch.object(task, "_assert_claim_journal_clear"), \
                mock.patch.object(task, "_attach_game"), \
                mock.patch.object(task, "_ensure_main_world"), \
                mock.patch.object(task, "_seed_team_memory"), \
                mock.patch.object(task, "_is_legacy_training_config", return_value=False), \
                mock.patch.object(task, "run_training_session", return_value=session) as run_session, \
                mock.patch.object(task, "_run_dungeon_round") as legacy:
            task.run()
        run_session.assert_called_once_with()
        legacy.assert_not_called()
        self.assertEqual(task._training_claims, [{"cost": 30}])
        self.assertTrue(any("历练副本 1 轮（领奖 1 次，共消耗精力 30）" in line for line in task.logs))

    def test_peak_coffee_boost_overrides_and_restores_coffee_config(self):
        task = FakeOneDragon({"Coffee Mode": "daily", "Max Coffee Rounds": 3,
                              "Claim Coffee Reward": False, "Coffee Claim Budget": 0,
                              "Coffee Overflow Threshold": 240})
        seen = {}

        def fake_run():
            for key in ("Coffee Mode", "Max Coffee Rounds", "Claim Coffee Reward",
                        "Coffee Claim Budget", "Coffee Overflow Threshold"):
                seen[key] = task.config.get(key)
            return {"summary": "peak"}

        with mock.patch.object(task, "_run_coffee_workshop", side_effect=fake_run):
            result = task._run_peak_coffee_for_boost(task, {"mode": "peak", "portions": 5, "leisure_points": 10})
        self.assertEqual(result, {"summary": "peak"})
        self.assertEqual(seen["Coffee Mode"], "peak")
        self.assertEqual(seen["Max Coffee Rounds"], 1)
        self.assertTrue(seen["Claim Coffee Reward"])
        self.assertEqual(seen["Coffee Claim Budget"], 10)
        self.assertEqual(seen["Coffee Overflow Threshold"], 0)
        self.assertEqual(task.config["Coffee Mode"], "daily")
        self.assertEqual(task.config["Max Coffee Rounds"], 3)
        self.assertFalse(task.config["Claim Coffee Reward"])
        self.assertEqual(task.config["Coffee Claim Budget"], 0)
        self.assertEqual(task.config["Coffee Overflow Threshold"], 240)
        self.assertNotIn("Coffee Leave At Settlement", task.config)

    def test_roam_and_signin_do_not_collide_via_mro_and_receive_calibrated_defaults(self):
        from tasks.roam import ROAM_CALIBRATED_DEFAULTS
        from tasks.signin import SIGNIN_CALIBRATED_DEFAULTS

        task = FakeOneDragon({
            "Run Mall Monthly": False, "Run Todo Daily": False, "Claim Mail": False,
            "Run Estate": False, "Run Estate Dispatch": False, "Run Stamina": False,
            "Run Detective Pass": False, "Run Roam Gifts": True, "Run Sign In": True,
        })
        seen_roam_cfg = {}
        seen_signin_cfg = {}

        def fake_roam_flow(respect_enable_flag=True):
            for k in ROAM_CALIBRATED_DEFAULTS:
                seen_roam_cfg[k] = task.config.get(k)
            return SimpleNamespace(note="roam-ok")

        def fake_signin_flow(respect_enable_flag=True):
            for k in SIGNIN_CALIBRATED_DEFAULTS:
                seen_signin_cfg[k] = task.config.get(k)
            return SimpleNamespace(note="signin-ok")

        with mock.patch("tasks.one_dragon.is_admin", return_value=True), \
                mock.patch.object(task, "_assert_claim_journal_clear"), \
                mock.patch.object(task, "_attach_game"), \
                mock.patch.object(task, "_ensure_main_world"), \
                mock.patch.object(task, "_seed_team_memory"), \
                mock.patch.object(task, "run_roam_flow", side_effect=fake_roam_flow), \
                mock.patch.object(task, "run_signin_flow", side_effect=fake_signin_flow):
            task.run()

        self.assertEqual(seen_roam_cfg, ROAM_CALIBRATED_DEFAULTS)
        self.assertEqual(seen_signin_cfg, SIGNIN_CALIBRATED_DEFAULTS)

        # 直接验证 run_signin_flow / run_roam_flow 各自调用带前缀方法而非互串
        from tasks.framework.evidence import ModuleStatus
        calls = []
        task2 = FakeOneDragon({
            "Sign Entry Texts": "城中大事", "Sign Ready Text": "待领取",
            "Sign Done Text": "已领取", "Sign Wait Text": "待签到",
            "Roam Ready Feature": "roam_gift_ready", "Roam Checked Feature": "roam_gift_checked",
        })
        with mock.patch("tasks.signin.is_admin", return_value=True), \
                mock.patch("tasks.roam.is_admin", return_value=True), \
                mock.patch.object(task2, "_assert_claim_journal_clear"), \
                mock.patch.object(task2, "_attach_game"), \
                mock.patch.object(task2, "_ensure_main_world"), \
                mock.patch.object(task2, "_signin_open_page"), \
                mock.patch.object(task2, "_roam_open_page"), \
                mock.patch.object(task2, "_signin_leave_to_main_world"), \
                mock.patch.object(task2, "_roam_leave_to_main_world"), \
                mock.patch.object(task2, "_foreground_frame"), \
                mock.patch.object(task2, "_signin_frame_stamp", return_value=1.0), \
                mock.patch.object(task2, "_roam_frame_stamp", return_value=2.0), \
                mock.patch.object(task2, "_signin_read_view", side_effect=lambda: (calls.append("signin"), None)[1]), \
                mock.patch.object(task2, "_roam_read_view", side_effect=lambda: (calls.append("roam"), None)[1]):
            r_sign = task2.run_signin_flow(respect_enable_flag=False)
            r_roam = task2.run_roam_flow(respect_enable_flag=False)
        self.assertEqual(r_sign.status, ModuleStatus.UNCONFIRMED)
        self.assertEqual(r_roam.status, ModuleStatus.UNCONFIRMED)
        self.assertEqual(calls, ["signin", "roam"])


if __name__ == "__main__":
    unittest.main()
