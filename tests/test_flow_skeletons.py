"""页面骨架（PageSkeletonTask + 7 个页面模块 + 编排器适配器）离线测试。

不连真实窗口/OCR：读屏用注入的假视图，点击/取帧/失败取证全打桩。
2026-12-19 完善骨架后锁住：
- 7 个骨架仍注册、默认禁用、visible=False、evidence=PLANNED、坐标默认空；
- 未接页面读数（默认）→ NOT_IMPLEMENTED 且不 attach/不点击；
- 已接线页面走完整管线：规则 decide → 配置坐标 → 账本 begin → 点击 → 新帧 → verify
  → confirm；回执失败/旧帧/读数缺失 → mark_uncertain + 保留 pending + 取证失败；
- 规则映射（estate/sign/roam/detective）复用 *_rules 纯函数；
- 编排器适配器：未取证被拒；授权后 LIVE 模块可驱动骨架；pending 全停。
"""

import importlib
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from ok import BaseTask, TaskDisabledException

from config import config
from tasks import detective_rules, estate_rules, sign_rules
from tasks.detective_pass import DetectivePassDailyTask
from tasks.flow_base import POINT_BOX_SIZE, PageSkeletonTask
from tasks.flow_modules import EstateIncomeTask, RoamFootprintTask, SignInFlowTask
from tasks.flow_modules_extra import (
    CoffeeWorkshopTask, DetectivePassTask, HilbertHotelTask, ScarletGambitTask,
)
from tasks.framework.adapters import SkeletonModuleAdapter, adapt_skeleton_tasks
from tasks.framework.evidence import EvidenceLevel, ModuleStatus
from tasks.framework.journal import PendingOperationError
from tasks.framework.orchestrator import DailyOrchestrator

SKELETON_CLASSES = (
    EstateIncomeTask, SignInFlowTask, RoamFootprintTask, DetectivePassTask,
    CoffeeWorkshopTask, ScarletGambitTask, HilbertHotelTask,
)
SKELETON_NAMES = {
    "城市地产收益（骨架）", "活动签到（骨架）", "漫游足迹礼盒（骨架）",
    "侦探行令（骨架）", "咖啡工坊（骨架）", "红藤秘弈（骨架）", "希尔伯特旅馆（骨架）",
}
POINT_KEYS = {
    EstateIncomeTask: ("Estate Milestone Point", "Estate Income Point"),
    SignInFlowTask: ("Sign Claim Point",),
    RoamFootprintTask: ("Roam Gift Point",),
    DetectivePassTask: ("Detective Claim Point",),
    CoffeeWorkshopTask: ("Coffee Counter Point",),
    ScarletGambitTask: ("Vine Table Point",),
    HilbertHotelTask: ("Hotel Hourglass Point",),
}


class FakeJournal:
    path = "memory"

    def __init__(self):
        self.pending = None
        self.calls = []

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
        self.calls.append(("begin", plan.module_id, plan.action_id, plan.target_key))
        return "token"

    def confirm(self, token, evidence=""):
        if token != "token" or not str(evidence).strip():
            raise PendingOperationError("回执不匹配或缺少证据")
        self.calls.append(("confirm", evidence))
        self.pending = None

    def mark_uncertain(self, token, reason):
        self.calls.append(("uncertain", reason))


class FakeExecutor:
    def __init__(self):
        self.check_enabled_calls = 0
        self.paused = False
        self.exit_event = SimpleNamespace(is_set=lambda: False)
        self._last_frame_time = 0.0
        self.current_task = None

    def check_enabled(self):
        self.check_enabled_calls += 1


class FakeSign(FakeJournal):
    pass


def wired(cls, config=None, journal=None):
    """绕过 BaseTask.__init__（它会拉起运行时），只保留被测方法用到的字段。"""
    task = cls.__new__(cls)
    task.config = dict(config or {})
    task._executor = FakeExecutor()
    task.logs = []
    task._claim_journal_override = journal or FakeJournal()
    task.log_info = lambda message, *a, **k: task.logs.append(str(message))
    task.log_debug = task.log_info
    task.log_warning = task.log_info
    task.log_error = task.log_info
    return task


def est_view(**overrides):
    values = dict(
        page="地产", balance=(1000, 2000), amount=(50, 100), rate=(1, 2),
        milestone=(300, 0), milestone_ready=True, available=True, cooldown=None,
    )
    values.update(overrides)
    return estate_rules.EstateView(**values)


def wire_running(task, before, after, *, returned_home=True, stamps=(1.0, 2.0)):
    """把骨架的 attach/取帧/点击/回执读数打桩，记录调用顺序。"""

    order = []
    task.page_unavailable_reason = ""
    views = iter([before, after])
    task.read_view = lambda: next(views)
    task._attach_game = lambda: order.append("attach")
    task._ensure_main_world = lambda *a, **k: order.append(("ensure_main_world", a, k))
    task._ensure_foreground = lambda: order.append("foreground")
    task._foreground_frame = lambda: order.append("frame")
    task._is_main_world = lambda: returned_home
    task._fresh_stamp = mock.Mock(side_effect=list(stamps))
    task._fail_with_evidence = mock.Mock(side_effect=TaskDisabledException("fail-evidence"))
    task.click = mock.Mock(side_effect=lambda box, after_sleep=0: order.append(("click", box, after_sleep)))
    task.box_of_screen = mock.Mock(
        side_effect=lambda x, y, width=0, height=0, name=None: SimpleNamespace(
            x=x, y=y, width=width, height=height, name=name))
    return order


class RegistrationAndSafetyDefaultsTest(unittest.TestCase):
    @staticmethod
    def fake_base_init(self, *args, **kwargs):
        self.default_config = {}
        self.config = {}
        self.config_description = {}
        self.info = {}
        self._enabled = False
        self.name = ""
        self.description = ""
        self.icon = None
        self.group_name = None
        self.visible = True
        self.logger = mock.Mock()

    def _build(self):
        with mock.patch.object(BaseTask, "__init__", self.fake_base_init):
            return [cls() for cls in SKELETON_CLASSES]

    def test_all_seven_registered_and_hidden_with_locked_defaults(self):
        registered = {(m, c) for m, c in config["onetime_tasks"]}
        for module_name, class_name in (
                ("tasks.flow_modules", "EstateIncomeTask"),
                ("tasks.flow_modules", "SignInFlowTask"),
                ("tasks.flow_modules", "RoamFootprintTask"),
                ("tasks.flow_modules_extra", "DetectivePassTask"),
                ("tasks.flow_modules_extra", "CoffeeWorkshopTask"),
                ("tasks.flow_modules_extra", "ScarletGambitTask"),
                ("tasks.flow_modules_extra", "HilbertHotelTask")):
            self.assertIn((module_name, class_name), registered)
            cls = getattr(importlib.import_module(module_name), class_name)
            self.assertTrue(issubclass(cls, PageSkeletonTask), class_name)

        tasks = self._build()
        self.assertEqual({t.name for t in tasks}, SKELETON_NAMES)
        for task in tasks:
            with self.subTest(task=task.name):
                self.assertEqual(task.evidence, EvidenceLevel.PLANNED)
                self.assertFalse(task.visible, "未取证骨架默认不在任务页显示")
                self.assertFalse(task.default_config[task.config_key], "默认禁用")
                self.assertEqual(task.group_name, "骨架")
                for key in POINT_KEYS[type(task)]:
                    self.assertEqual(task.default_config[key], "", f"{key} 默认留空")
                for key in ("Main World Features", "Main World Threshold", "UI Timeout",
                            "Claim Settle Seconds"):
                    self.assertIn(key, task.default_config)
                self.assertEqual(task.default_config["Main World Threshold"], 0.70)
                self.assertEqual(task.default_config["UI Timeout"], 15)
                self.assertIn(task.config_key, task.config_description)
                self.assertTrue(str(task.page_unavailable_reason).strip())

    def test_default_reader_is_unavailable_for_every_skeleton(self):
        for cls in SKELETON_CLASSES:
            task = wired(cls, {cls.config_key: True})
            task._attach_game = mock.Mock()
            task.click = mock.Mock()
            task.send_key = mock.Mock()
            with mock.patch("tasks.flow_base.is_admin", return_value=True):
                result = task.run_module()
            self.assertEqual(result.status, ModuleStatus.NOT_IMPLEMENTED, cls.__name__)
            self.assertIn("未实机取证", result.note)
            task._attach_game.assert_not_called()
            task.click.assert_not_called()
            task.send_key.assert_not_called()

    def test_disabled_skips_before_admin_and_reader(self):
        for cls in SKELETON_CLASSES:
            task = wired(cls, {})
            task._attach_game = mock.Mock()
            with mock.patch("tasks.flow_base.is_admin", return_value=True):
                result = task.run_module()
            self.assertEqual(result.status, ModuleStatus.SKIPPED, cls.__name__)
            task._attach_game.assert_not_called()

    def test_requires_admin(self):
        task = wired(EstateIncomeTask, {"启用城市地产": True})
        with mock.patch("tasks.flow_base.is_admin", return_value=False):
            with self.assertRaises(TaskDisabledException) as ctx:
                task.run_module()
        self.assertIn("管理员", str(ctx.exception))


class SkeletonPipelineTest(unittest.TestCase):
    def test_estate_milestone_pipeline_begin_click_verify_confirm(self):
        journal = FakeJournal()
        task = wired(EstateIncomeTask, {
            "启用城市地产": True,
            "Estate Milestone Point": "0.12, 0.45",
            "Estate Income Point": "0.37,0.11",
        }, journal=journal)
        before = est_view()
        after = est_view(balance=(1300, 2000), milestone_ready=False, milestone=(0, 0))
        order = wire_running(task, before, after)
        with mock.patch("tasks.flow_base.is_admin", return_value=True):
            result = task.run_module()

        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual((result.actions, result.verified_actions), (1, 1))
        self.assertTrue(result.returned_home)
        # 关键顺序：attach → 主世界确认 → 取帧 → 前台 → 点击 → 再取帧
        self.assertEqual(order[0], "attach")
        self.assertEqual(order[1][0], "ensure_main_world")
        self.assertEqual(order[2:4], ["frame", "foreground"])
        self.assertEqual(order[4][0], "click")
        self.assertEqual(order[5], "frame")
        # 点击点 / 账本 / 新鲜帧参数
        task.box_of_screen.assert_called_once_with(
            0.12, 0.45, width=POINT_BOX_SIZE, height=POINT_BOX_SIZE, name="estate_milestone")
        clicked_box = task.click.call_args.args[0]
        self.assertEqual(clicked_box.name, "estate_milestone")
        self.assertEqual(task.click.call_args.kwargs["after_sleep"], 0.8)
        self.assertEqual(journal.calls[0], ("begin", "estate", "milestone", "Estate Milestone Point"))
        self.assertEqual(journal.calls[1][0], "confirm")
        self.assertIsNone(journal.pending)
        self.assertEqual(task._fresh_stamp.call_args_list, [mock.call(), mock.call()])
        self.assertTrue(any("回执核验通过" in line for line in task.logs))

    def test_estate_income_uses_income_point_and_cooldown_receipt(self):
        journal = FakeJournal()
        task = wired(EstateIncomeTask, {
            "启用城市地产": True,
            "Estate Milestone Point": "0.12,0.45",
            "Estate Income Point": "0.37,0.11",
        }, journal=journal)
        before = est_view(milestone_ready=False)
        after = est_view(balance=(1050, 2100), amount=(0, 0), available=False,
                         milestone_ready=False, cooldown=60)
        wire_running(task, before, after)
        with mock.patch("tasks.flow_base.is_admin", return_value=True):
            result = task.run_module()
        self.assertEqual(result.status, ModuleStatus.COMPLETED)
        self.assertEqual(journal.calls[0], ("begin", "estate", "income", "Estate Income Point"))
        task.box_of_screen.assert_called_once_with(
            0.37, 0.11, width=POINT_BOX_SIZE, height=POINT_BOX_SIZE, name="estate_income")
        self.assertIsNone(journal.pending)

    def test_single_column_tolerance_switch_is_honored(self):
        before = est_view(milestone_ready=False)
        after = est_view(balance=(1051, 2100), amount=(0, 0), available=False,
                         milestone_ready=False, cooldown=60)
        task = wired(EstateIncomeTask, {"启用城市地产": True})
        self.assertFalse(task.verify(before, after, "income"))
        task.config["Allow Single Column Extra"] = True
        self.assertTrue(task.verify(before, after, "income"))

    def test_skip_and_unknown_decisions_do_not_click(self):
        task = wired(EstateIncomeTask, {"启用城市地产": True, "Estate Milestone Point": "0.1,0.2"})
        # 读数不完整 → 规则返回 unknown → UNCONFIRMED
        order = wire_running(task, est_view(balance=(None, 2000)), est_view())
        with mock.patch("tasks.flow_base.is_admin", return_value=True):
            result = task.run_module()
        self.assertEqual(result.status, ModuleStatus.UNCONFIRMED)
        task.click.assert_not_called()

        # 已领取（milestone_ready=False，available=False，无冷却）→ income? choose_action returns income
        # 用冷却中触发 skip
        task2 = wired(EstateIncomeTask, {"启用城市地产": True, "Estate Income Point": "0.3,0.4"})
        wire_running(task2, est_view(milestone_ready=False, available=False, cooldown=30), est_view())
        with mock.patch("tasks.flow_base.is_admin", return_value=True):
            result2 = task2.run_module()
        self.assertEqual(result2.status, ModuleStatus.SKIPPED)
        task2.click.assert_not_called()

    def test_missing_point_refuses_click_and_journal(self):
        journal = FakeJournal()
        task = wired(EstateIncomeTask, {"启用城市地产": True}, journal=journal)
        wire_running(task, est_view(), est_view())
        with mock.patch("tasks.flow_base.is_admin", return_value=True):
            result = task.run_module()
        self.assertEqual(result.status, ModuleStatus.NOT_IMPLEMENTED)
        self.assertIn("Estate Milestone Point", result.note)
        task.click.assert_not_called()
        self.assertEqual(journal.calls, [])

    def test_invalid_point_format_refuses_click(self):
        journal = FakeJournal()
        task = wired(EstateIncomeTask, {
            "启用城市地产": True, "Estate Milestone Point": "0.5;0.5",
        }, journal=journal)
        wire_running(task, est_view(), est_view())
        with mock.patch("tasks.flow_base.is_admin", return_value=True):
            result = task.run_module()
        self.assertEqual(result.status, ModuleStatus.NOT_IMPLEMENTED)
        task.click.assert_not_called()

    def test_verify_failure_keeps_pending_and_fails_with_evidence(self):
        journal = FakeJournal()
        task = wired(EstateIncomeTask, {
            "启用城市地产": True, "Estate Milestone Point": "0.1,0.2",
        }, journal=journal)
        before = est_view()
        after = est_view(balance=(1001, 2000), milestone_ready=False, milestone=(0, 0))
        wire_running(task, before, after)
        with mock.patch("tasks.flow_base.is_admin", return_value=True):
            with self.assertRaises(TaskDisabledException) as ctx:
                task.run_module()
        self.assertEqual(str(ctx.exception), "fail-evidence")
        task._fail_with_evidence.assert_called_once()
        self.assertEqual(task._fail_with_evidence.call_args.args[1], "estate_verify_failed")
        self.assertTrue(journal.has_pending(), "证据不足必须保留 pending 账本")
        self.assertEqual([c[0] for c in journal.calls], ["begin", "uncertain"])
        self.assertNotIn("confirm", [c[0] for c in journal.calls])

    def test_after_view_missing_keeps_pending(self):
        journal = FakeJournal()
        task = wired(SignInFlowTask, {"启用活动签到": True, "Sign Claim Point": "0.5,0.5"}, journal=journal)
        before = sign_rules.SignView(page="签到", states=(sign_rules.DONE, sign_rules.READY)
                                     + (sign_rules.WAIT,) * 5, claim_point=(0.5, 0.5))
        task.page_unavailable_reason = ""
        task.read_view = mock.Mock(side_effect=[before, None])
        task._attach_game = mock.Mock()
        task._ensure_main_world = mock.Mock()
        task._ensure_foreground = mock.Mock()
        task._foreground_frame = mock.Mock()
        task._is_main_world = mock.Mock(return_value=True)
        task._fresh_stamp = mock.Mock(side_effect=[1.0, 2.0])
        task._fail_with_evidence = mock.Mock(side_effect=TaskDisabledException("fail"))
        task.click = mock.Mock()
        task.box_of_screen = mock.Mock(return_value=SimpleNamespace(name="signin_claim"))
        with mock.patch("tasks.flow_base.is_admin", return_value=True):
            with self.assertRaises(TaskDisabledException):
                task.run_module()
        self.assertEqual(task._fail_with_evidence.call_args.args[1], "signin_unverified")
        self.assertTrue(journal.has_pending())

    def test_stale_after_frame_keeps_pending(self):
        journal = FakeJournal()
        task = wired(EstateIncomeTask, {
            "启用城市地产": True, "Estate Milestone Point": "0.1,0.2",
        }, journal=journal)
        wire_running(task, est_view(), est_view(), stamps=(5.0, 5.0))
        with mock.patch("tasks.flow_base.is_admin", return_value=True):
            with self.assertRaises(TaskDisabledException):
                task.run_module()
        self.assertEqual(task._fail_with_evidence.call_args.args[1], "estate_stale_frame")
        self.assertTrue(journal.has_pending())

    def test_pending_journal_blocks_before_attach_and_reader(self):
        journal = FakeJournal()
        journal.pending = "stale"
        task = wired(EstateIncomeTask, {
            "启用城市地产": True, "Estate Milestone Point": "0.1,0.2",
        }, journal=journal)
        task._attach_game = mock.Mock()
        task.read_view = mock.Mock()
        with mock.patch("tasks.flow_base.is_admin", return_value=True):
            with self.assertRaises(TaskDisabledException):
                task.run_module()
        task._attach_game.assert_not_called()
        task.read_view.assert_not_called()

    def test_manual_run_wrapper_returns_result_and_logs(self):
        task = wired(SignInFlowTask, {})  # 默认关闭
        with mock.patch("tasks.flow_base.is_admin", return_value=True):
            result = task.run()
        self.assertEqual(result.status, ModuleStatus.SKIPPED)
        self.assertTrue(any("骨架执行结果" in line for line in task.logs))

    def test_failed_state_read_counts_as_unconfirmed(self):
        task = wired(SignInFlowTask, {"启用活动签到": True, "Sign Claim Point": "0.5,0.5"})
        task.page_unavailable_reason = ""
        task.read_view = lambda: None
        task._attach_game = mock.Mock()
        task._ensure_main_world = mock.Mock()
        task._foreground_frame = mock.Mock()
        task._is_main_world = mock.Mock(return_value=True)
        task._fresh_stamp = mock.Mock(return_value=1.0)
        task.click = mock.Mock()
        with mock.patch("tasks.flow_base.is_admin", return_value=True):
            result = task.run_module()
        self.assertEqual(result.status, ModuleStatus.UNCONFIRMED)
        task.click.assert_not_called()


class RuleMappingTest(unittest.TestCase):
    def test_sign_mapping(self):
        task = wired(SignInFlowTask, {"启用活动签到": True})
        before = sign_rules.SignView(page="签到", states=(sign_rules.DONE, sign_rules.READY)
                                     + (sign_rules.WAIT,) * 5, claim_point=(0.5, 0.6))
        after = sign_rules.SignView(page="签到", states=(sign_rules.DONE, sign_rules.DONE)
                                    + (sign_rules.WAIT,) * 5)
        self.assertEqual(task.decide(before), "claim")
        self.assertEqual(task.point_key_for("claim"), "Sign Claim Point")
        self.assertTrue(task.verify(before, after, "claim"))
        self.assertFalse(task.verify(before, before, "claim"))

    def test_roam_mapping(self):
        task = wired(RoamFootprintTask, {"启用漫游足迹": True})
        before = sign_rules.RoamView(page="城中漫游", points=85, ready_gifts=frozenset({20, 40, 60}),
                                     gift_point=(0.8, 0.4))
        after = sign_rules.RoamView(page="城中漫游", points=85, ready_gifts=frozenset({20, 40}),
                                    checked_gifts=frozenset({60}))
        self.assertEqual(task.decide(before), "gift:60")
        self.assertEqual(task.point_key_for("gift:60"), "Roam Gift Point")
        self.assertIsNone(task.point_key_for("claim"))
        self.assertTrue(task.verify(before, after, "gift:60"))
        self.assertFalse(task.verify(before, after, "gift:100"))

    def test_detective_mapping(self):
        task = wired(DetectivePassTask, {"启用侦探行令": True})
        before = detective_rules.PassView(
            page="侦探行令", active="pass_tasks", layout_ok=True, dot=True, checked=True,
            claim_point=(0.7, 0.9), level=3, xp=100, weekly=500)
        after = detective_rules.PassView(
            page="侦探行令", active="pass_tasks", layout_ok=True, dot=False,
            claim_point=None, level=3, xp=200, weekly=600)
        self.assertEqual(task.decide(before), "claim")
        self.assertEqual(task.point_key_for("claim"), "Detective Claim Point")
        self.assertTrue(task.verify(before, after, "claim"))
        self.assertFalse(task.verify(before, before, "claim"))

    def test_placeholder_gameplay_modules_stay_unknown(self):
        for cls in (CoffeeWorkshopTask, ScarletGambitTask, HilbertHotelTask):
            task = wired(cls, {cls.config_key: True})
            self.assertEqual(task.decide(object()), "unknown", cls.__name__)
            self.assertFalse(task.verify(object(), object(), "claim"), cls.__name__)
            self.assertIsNone(task.point_key_for("claim"), cls.__name__)

    def test_detective_skeleton_class_differs_from_live_flow(self):
        self.assertIsNot(DetectivePassTask, DetectivePassDailyTask)


class OrchestratorAdapterTest(unittest.TestCase):
    def setUp(self):
        self.journal = FakeJournal()
        self.task = wired(EstateIncomeTask, {"启用城市地产": True})
        self.adapter = SkeletonModuleAdapter(self.task)
        self.context = SimpleNamespace(config={"启用城市地产": True, "自动执行授权": True},
                                       journal=self.journal)

    def test_adapter_exposes_module_attributes(self):
        self.assertEqual(self.adapter.module_id, "estate")
        self.assertEqual(self.adapter.title, "城市地产收益")
        self.assertEqual(self.adapter.order, 10)
        self.assertEqual(self.adapter.config_key, "启用城市地产")
        self.assertEqual(self.adapter.evidence, EvidenceLevel.PLANNED)
        adapted = adapt_skeleton_tasks([self.task])
        self.assertEqual(len(adapted), 1)
        self.assertIs(adapted[0].task, self.task)

    def test_planned_evidence_blocked_by_orchestrator_without_calling_task(self):
        self.task.run_module = mock.Mock()
        report = DailyOrchestrator([self.adapter], self.context).run()
        self.assertEqual(report["modules"][0].status, ModuleStatus.NOT_IMPLEMENTED)
        self.task.run_module.assert_not_called()

    def test_unauthorized_blocks_live_module(self):
        self.task.evidence = EvidenceLevel.LIVE_VERIFIED
        self.task.run_module = mock.Mock()
        self.context.config["自动执行授权"] = False
        report = DailyOrchestrator([self.adapter], self.context).run()
        self.assertEqual(report["modules"][0].status, ModuleStatus.NOT_AUTHORIZED)
        self.task.run_module.assert_not_called()

    def test_pending_blocks_before_running_module(self):
        self.task.evidence = EvidenceLevel.LIVE_VERIFIED
        self.task.run_module = mock.Mock()
        self.journal.pending = "existing"
        report = DailyOrchestrator([self.adapter], self.context).run()
        self.assertTrue(report["pending"])
        self.assertEqual(report["modules"][0].status, ModuleStatus.UNCERTAIN)
        self.task.run_module.assert_not_called()

    def test_live_module_driven_through_adapter(self):
        self.task.evidence = EvidenceLevel.LIVE_VERIFIED
        before = est_view()
        after = est_view(balance=(1300, 2000), milestone_ready=False, milestone=(0, 0))
        self.task.config.update({"Estate Milestone Point": "0.12,0.45"})
        wire_running(self.task, before, after)
        with mock.patch("tasks.flow_base.is_admin", return_value=True):
            report = DailyOrchestrator([self.adapter], self.context).run()
        self.assertEqual(report["status"], "completed")
        self.assertEqual(report["modules"][0].status, ModuleStatus.COMPLETED)
        self.assertEqual(report["modules"][0].actions, 1)
        self.assertIsNone(self.journal.pending)


if __name__ == "__main__":
    unittest.main(verbosity=2)
