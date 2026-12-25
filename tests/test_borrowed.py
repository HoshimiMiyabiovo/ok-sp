"""借鉴模块的纯逻辑测试：pending 记账 / 新帧门控 / 证据门控编排 / 回执判定。

全部离线，不连真实窗口、不依赖 ok-script 运行时。
临时目录用 os.makedirs（不带 mode）自建，避开沙箱 mkdtemp 的 0700 坑。
"""

import os
import shutil
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tasks.detective_rules import PassView, pass_decision, pass_verified
from tasks.estate_rules import (
    EstateView, choose_action, delta, should_skip, verified_income, verified_milestone,
)
from tasks.framework.evidence import (
    ActionPlan, EvidenceLevel, ModuleResult, ModuleStatus,
)
from tasks.framework.frame_gate import FrameGate, StaleFrameError
from tasks.framework.journal import ActionJournal, PendingOperationError
from tasks.framework.orchestrator import DailyOrchestrator
from tasks.framework.reward_cycle import Snapshot, Target
from tasks.sign_rules import (
    DONE, READY, WAIT, RoamView, SignView, roam_decision, roam_verified, sign_decision, sign_verified,
)


def make_tmpdir():
    path = os.path.join(tempfile.gettempdir(), f"oksp_borrowed_{os.getpid()}_{time.time_ns()}")
    os.makedirs(path)  # 不带 mode，继承父目录授权
    return path


def plan(action="income"):
    return ActionPlan("estate", f"a-{action}", "地产", action, "等新帧核验", mutating=True)


class JournalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_tmpdir()
        self.journal = ActionJournal(os.path.join(self.tmp, "pending.json"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_begin_gate_confirm(self):
        self.assertFalse(self.journal.has_pending())
        token = self.journal.begin(plan())
        self.assertTrue(self.journal.has_pending())
        with self.assertRaises(PendingOperationError):
            self.journal.begin(plan())  # 重复 begin 被拒
        self.journal.confirm(token, "余额增量核对一致")
        self.assertFalse(self.journal.has_pending())

    def test_confirm_requires_token_and_evidence(self):
        token = self.journal.begin(plan())
        with self.assertRaises(PendingOperationError):
            self.journal.confirm("wrong-token", "some evidence")
        with self.assertRaises(PendingOperationError):
            self.journal.confirm(token, "")  # 无证据不清
        self.assertTrue(self.journal.has_pending())

    def test_uncertain_keeps_record_across_instances(self):
        token = self.journal.begin(plan())
        self.journal.mark_uncertain(token, "结果不明，未重试")
        # 新实例（模拟下次运行）仍看到 pending
        again = ActionJournal(os.path.join(self.tmp, "pending.json"))
        self.assertTrue(again.has_pending())
        self.assertIn("结果不明", again.pending_message())
        with self.assertRaises(PendingOperationError):
            again.assert_clear()

    def test_corrupt_file_is_closed_gate(self):
        with open(self.journal.path, "w", encoding="utf-8") as handle:
            handle.write("not json")
        with self.assertRaises(PendingOperationError):
            self.journal.pending_message()


class FrameGateTest(unittest.TestCase):
    def test_rejects_repeated_and_stale(self):
        gate = FrameGate()
        self.assertEqual(gate.accept(100), 100)
        with self.assertRaises(StaleFrameError):
            gate.accept(100)  # 重复
        with self.assertRaises(StaleFrameError):
            gate.accept(99)   # 倒退
        self.assertEqual(gate.accept(101), 101)
        gate.reset()
        self.assertEqual(gate.accept(50), 50)  # 切页重置后可接受更小值


class EstateRulesTest(unittest.TestCase):
    def base(self, **overrides):
        values = dict(
            page="地产", balance=(1000, 2000), amount=(50, 100), rate=(1, 2),
            milestone=(300, 0), milestone_ready=True, available=True, cooldown=None,
        )
        values.update(overrides)
        return EstateView(**values)

    def test_delta_handles_unreadable(self):
        self.assertEqual(delta(self.base(), self.base(balance=(1050, 2100))), (50, 100))
        self.assertEqual(delta(self.base(), self.base(balance=(None, 2100))), (None, None))

    def test_skip_on_cooldown_and_incomplete(self):
        self.assertIn("冷却", should_skip(self.base(milestone_ready=False, cooldown=30)))
        self.assertIn("不完整", should_skip(self.base(balance=(None, 2000))))
        self.assertEqual(should_skip(self.base()), "")

    def test_choose_action(self):
        self.assertEqual(choose_action(self.base()), "milestone")
        self.assertEqual(choose_action(self.base(milestone_ready=False)), "income")
        self.assertIsNone(choose_action(self.base(milestone_ready=False, cooldown=20)))

    def test_verified_milestone(self):
        before = self.base()
        # 领取后里程碑预览变化（已领的不再显示可领奖励）、状态复位、余额增量对
        after = self.base(balance=(1300, 2000), milestone_ready=False, milestone=(0, 0))
        self.assertTrue(verified_milestone(before, after))
        # 预览没变（疑似没领到）不算
        self.assertFalse(verified_milestone(before, self.base(balance=(1300, 2000), milestone_ready=False)))
        # 增量不对不算
        self.assertFalse(verified_milestone(before, self.base(balance=(1301, 2000), milestone_ready=False, milestone=(0, 0))))

    def test_verified_income(self):
        before = self.base(milestone_ready=False)
        after = self.base(balance=(1050, 2100), amount=(0, 0), available=False,
                          milestone_ready=False, cooldown=60)
        self.assertTrue(verified_income(before, after))
        # 余额增量不符不算（关掉单栏容差）
        bad = self.base(balance=(1051, 2100), amount=(0, 0), available=False,
                        milestone_ready=False, cooldown=60)
        self.assertFalse(verified_income(before, bad))
        # 开关打开后单栏多 1 放行
        extra = self.base(balance=(1051, 2100), amount=(0, 0), available=False,
                          milestone_ready=False, cooldown=60)
        self.assertTrue(verified_income(before, extra, allow_single_column_extra=True))

    def test_verified_income_allows_bounded_preview_lag_overshoot(self):
        # 2026-12-21 实机：rate=+9/分钟，预览 16,588，点击后实际 +16,591（多 3）
        before = self.base(balance=(41744, 61000), amount=(16588, 0), rate=(9, 0),
                           milestone=(100, 10000), milestone_ready=False)
        after = self.base(balance=(58335, 61000), amount=(0, 0), rate=(9, 0),
                          milestone=(100, 10000), milestone_ready=False,
                          available=False, cooldown=299)
        self.assertFalse(verified_income(before, after))
        self.assertTrue(verified_income(before, after, allow_single_column_extra=True))
        # 多出超过该栏 1 分钟收益（9）不放行
        too_much = self.base(balance=(41744 + 16588 + 10, 61000), amount=(0, 0), rate=(9, 0),
                             milestone=(100, 10000), milestone_ready=False,
                             available=False, cooldown=299)
        self.assertFalse(verified_income(before, too_much, allow_single_column_extra=True))
        # 少于预览（少 1）不放行
        short = self.base(balance=(41744 + 16588 - 1, 61000), amount=(0, 0), rate=(9, 0),
                          milestone=(100, 10000), milestone_ready=False,
                          available=False, cooldown=299)
        self.assertFalse(verified_income(before, short, allow_single_column_extra=True))
        # 两栏都多出不放行
        two_cols = self.base(balance=(58335, 61002), amount=(0, 0), rate=(9, 0),
                             milestone=(100, 10000), milestone_ready=False,
                             available=False, cooldown=299)
        self.assertFalse(verified_income(before, two_cols, allow_single_column_extra=True))
        # 无收益速率栏多出不放行
        zero_rate = self.base(balance=(41744 + 16588 + 2, 61000), amount=(0, 0), rate=(0, 0),
                              milestone=(100, 10000), milestone_ready=False,
                              available=False, cooldown=299)
        before_zero = self.base(balance=(41744, 61000), amount=(16588, 0), rate=(0, 0),
                                milestone=(100, 10000), milestone_ready=False)
        self.assertFalse(verified_income(before_zero, zero_rate, allow_single_column_extra=True))


class SignRulesTest(unittest.TestCase):
    def test_sign_state_machine(self):
        # 01 已领、02 待领、03..07 待签 → 只认唯一待领取
        states = (DONE, READY) + (WAIT,) * 5
        view = SignView(page="签到", states=states, claim_point=(0.5, 0.6))
        self.assertEqual(sign_decision(view), "claim")
        # 两处待领 → unknown
        two = SignView(page="签到", states=(READY, READY) + (WAIT,) * 5, claim_point=(0.5, 0.6))
        self.assertEqual(sign_decision(two), "unknown")
        # 乱序（待签后出现已领）→ unknown
        disorder = SignView(page="签到", states=(WAIT, DONE) + (WAIT,) * 5, claim_point=(0.5, 0.6))
        self.assertEqual(sign_decision(disorder), "unknown")

    def test_sign_verified(self):
        before = SignView(page="签到", states=(DONE, READY) + (WAIT,) * 5)
        after = SignView(page="签到", states=(DONE, DONE) + (WAIT,) * 5)
        self.assertTrue(sign_verified(before, after))
        self.assertFalse(sign_verified(before, before))

    def test_sign_multi_ready_matches_live_14day_event(self):
        # 2026-12-24 实机「十四日推演」：08–11 同时待领取，点 08 一次全部变已领取
        before = SignView(page="签到", states=(READY,) * 4 + (WAIT,) * 3, claim_point=(0.56, 0.53))
        after = SignView(page="签到", states=(DONE,) * 4 + (WAIT,) * 3)
        self.assertEqual(sign_decision(before), "unknown")
        self.assertEqual(sign_decision(before, allow_multi_ready=True), "claim")
        self.assertFalse(sign_verified(before, after))
        self.assertTrue(sign_verified(before, after, allow_multi_ready=True))
        # 部分未领完（漏了 1 格）仍判 False
        partial = SignView(page="签到", states=(DONE,) * 3 + (READY,) + (WAIT,) * 3)
        self.assertFalse(sign_verified(before, partial, allow_multi_ready=True))

    def test_roam_gift(self):
        view = RoamView(page="城中漫游", points=85, ready_gifts=frozenset({20, 40, 60}),
                        gift_point=(0.8, 0.4))
        self.assertEqual(roam_decision(view), "gift:60")  # 只领最高亮档
        after = RoamView(page="城中漫游", points=85, ready_gifts=frozenset({20, 40}),
                         checked_gifts=frozenset({60}))
        self.assertTrue(roam_verified(view, after, "gift:60"))
        # 积分变了不算回执
        bad = RoamView(page="城中漫游", points=105, ready_gifts=frozenset({20, 40}),
                       checked_gifts=frozenset({60}))
        self.assertFalse(roam_verified(view, bad, "gift:60"))


class DetectiveRulesTest(unittest.TestCase):
    def test_pass_state(self):
        view = PassView(page="侦探行令", active="pass_tasks", layout_ok=True, dot=True,
                        checked=True, claim_point=(0.7, 0.9), level=3, xp=100, weekly=500)
        self.assertEqual(pass_decision(view), "claim")
        # 布局参照物缺位 → unknown，不给动作
        self.assertEqual(pass_decision(PassView(page="侦探行令", active="pass_tasks",
                                                 layout_ok=False, dot=True, checked=True)), "unknown")

    def test_pass_verified_gain(self):
        before = PassView(page="侦探行令", active="pass_tasks", layout_ok=True, dot=True,
                          claim_point=(0.7, 0.9), level=3, xp=100, weekly=500)
        after = PassView(page="侦探行令", active="pass_tasks", layout_ok=True, dot=False,
                         claim_point=None, level=3, xp=200, weekly=600)
        self.assertTrue(pass_verified(before, after))
        # 经验增量与周经验不符 → 不认
        bad = PassView(page="侦探行令", active="pass_tasks", layout_ok=True, dot=False,
                       claim_point=None, level=3, xp=200, weekly=650)
        self.assertFalse(pass_verified(before, bad))


class OrchestratorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_tmpdir()
        self.journal = ActionJournal(os.path.join(self.tmp, "pending.json"))
        self.context = SimpleNamespace(config={}, journal=self.journal)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def module(mid, evidence, status=ModuleStatus.COMPLETED, returned_home=True):
        class M:
            module_id = mid
            title = mid
            order = 10
            config_key = "启用" + mid

            def __init__(self):
                self.evidence = evidence

            def run(self, context, *, keep_menu=False):
                return ModuleResult(mid, status, title=mid, returned_home=returned_home)

        return M()

    def test_requires_authorization(self):
        self.context.config["启用estate"] = True  # 启用但未授权
        m = self.module("estate", EvidenceLevel.LIVE_VERIFIED)
        report = DailyOrchestrator([m], self.context).run()
        self.assertEqual(report["status"], "partial")
        self.assertEqual(report["modules"][0].status, ModuleStatus.NOT_AUTHORIZED)

    def test_blocks_unverified_module(self):
        self.context.config["自动执行授权"] = True
        self.context.config["启用estate"] = True
        m = self.module("estate", EvidenceLevel.PLANNED)  # 未取证
        report = DailyOrchestrator([m], self.context).run()
        self.assertEqual(report["modules"][0].status, ModuleStatus.NOT_IMPLEMENTED)

    def test_pending_stops_all(self):
        self.context.config["自动执行授权"] = True
        self.context.config["启用estate"] = True
        self.journal.begin(plan())
        m = self.module("estate", EvidenceLevel.LIVE_VERIFIED)
        report = DailyOrchestrator([m], self.context).run()
        self.assertTrue(report["pending"])
        self.assertEqual(report["modules"][0].status, ModuleStatus.UNCERTAIN)

    def test_uncertain_stops_following(self):
        self.context.config.update({"自动执行授权": True, "启用estate": True, "启用signin": True})
        first = self.module("estate", EvidenceLevel.LIVE_VERIFIED, status=ModuleStatus.UNCERTAIN)
        second = self.module("signin", EvidenceLevel.LIVE_VERIFIED)
        report = DailyOrchestrator([first, second], self.context).run()
        self.assertEqual(report["modules"][1].status, ModuleStatus.PENDING)


if __name__ == "__main__":
    unittest.main()
